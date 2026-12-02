#!/usr/bin/python3
"""Headless Processes command interface and optional local system snapshot publisher."""

import argparse
from contextlib import nullcontext
import csv
import json
import os
from pathlib import Path
import signal
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

BACKEND = Path('@SNAPSHOT_HELPER@')
VERSION = '@CLI_VERSION@'
WORKLOAD_BACKEND = Path('@WORKLOAD_HELPER@')
SYSTEM_BACKEND = Path('@SYSTEM_HELPER@')
SYSTEM_KINDS = ('connections', 'namespaces', 'protocols', 'numa', 'storage', 'accelerators',
                'system-history', 'system-events', 'system-diagnostics', 'metrics',
                'service-details', 'timers', 'jobs', 'containers', 'system-availability',
                'boot-diagnostics', 'health-config', 'exit-accounting', 'proportional-memory',
                'hardware-counters')
CACHE = Path('/run/majoris-processes-system/snapshot.json')
MAX_BYTES = 64 * 1024 * 1024
TIMEOUT_SECONDS = 120


def reject_constant(value: str) -> None:
    """Refuse nonstandard, nonfinite JSON numeric tokens."""
    raise ValueError(f'Invalid JSON numeric constant: {value}')


def decode(data: bytes, kind: str | None = None) -> dict:
    """Validate the version and shape before formatting or publishing a snapshot."""
    if len(data) > MAX_BYTES:
        raise ValueError('Snapshot exceeds the output budget')
    result = json.loads(data, parse_constant=reject_constant)
    if (not isinstance(result, dict) or result.get('schema_version') != 1
            or not isinstance(result.get('kind'), str)
            or not isinstance(result.get('observed_realtime_us'), int)
            or not isinstance(result.get('monotonic_us'), int)
            or not isinstance(result.get('warning'), str)
            or not isinstance(result.get('rows'), list)
            or any(not isinstance(row, dict) for row in result['rows'])):
        raise ValueError('Unsupported snapshot protocol')
    if kind is not None and result['kind'] != kind:
        raise ValueError('Unexpected snapshot kind')
    return result


def collect(arguments: list[str], kind: str, backend: Path = BACKEND,
            timeout: int | None = None, cancel=None) -> dict:
    """Execute the fixed native backend with a deadline and bounded captured output."""
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        # Disk-backed output avoids unbounded pipe buffering on large inventories.
        with subprocess.Popen([str(backend), *arguments], stdout=output,
                              stderr=errors, stdin=subprocess.DEVNULL,
                              start_new_session=True) as child:
            deadline = time.monotonic() + (TIMEOUT_SECONDS if timeout is None else timeout)
            try:
                while child.poll() is None:
                    if cancel is not None and cancel.is_set():
                        raise ValueError('Collection canceled')
                    if (time.monotonic() >= deadline or
                            os.fstat(output.fileno()).st_size > MAX_BYTES or
                            os.fstat(errors.fileno()).st_size > MAX_BYTES):
                        raise ValueError('Snapshot exceeded its time or output budget')
                    time.sleep(0.05)
            finally:
                if child.poll() is None:
                    # Only terminate the isolated process group created for this query.
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.wait()
            if child.returncode:
                errors.seek(0)
                message = errors.read(4096).decode('utf-8', errors='replace').strip()
                raise ValueError(message or f'Backend exited with status {child.returncode}')
        output.seek(0)
        return decode(output.read(MAX_BYTES + 1), kind)


def safe_text(value: object) -> str:
    """Escape control and format characters so process names cannot inject terminal commands."""
    if value is None:
        return '—'
    return ''.join(character if character.isprintable() else repr(character)[1:-1]
                   for character in str(value))


def select_rows(rows: list[dict], search: str, sort: str, descending: bool,
                uid_filter: int | None = None, state: str | None = None,
                kernel: str | None = None) -> list[dict]:
    """Search observed fields and sort raw values with unavailable values always last."""
    needle = search.strip()
    # TUI and CLI can qualify owner/state without relying on display strings.
    while needle.startswith(('uid:', 'state:', 'kernel:')):
        token, _, needle = needle.partition(' ')
        field, _, value = token.partition(':')
        if field == 'uid':
            if not value.isascii() or not value.isdecimal() or len(value) > 10:
                return []
            if uid_filter is not None and uid_filter != int(value):
                return []
            uid_filter = int(value)
        elif field == 'state':
            if len(value) != 1:
                return []
            if state is not None and state != value:
                return []
            state = value
        else:
            if value not in ('yes', 'no') or kernel not in (None, value):
                return []
            kernel = value
        needle = needle.strip()
    needle = needle.casefold()
    selected = [row for row in rows if (uid_filter is None or row.get('uid') == uid_filter)
                and (state is None or row.get('state') == state)
                and (kernel is None or row.get('kernel_thread') is (kernel == 'yes'))
                and ((not needle and bool(row)) or
                     any(needle in str(value).casefold() for value in row.values()))]
    known = []
    missing = []
    for row in selected:
        value = row.get(sort)
        (missing if value is None or value == '' else known).append(row)

    def key(row: dict) -> tuple:
        """Compare numeric observations numerically and text without case sensitivity."""
        value = row[sort]
        if type(value) in (int, float):
            return 0, value
        if sort == 'start_time_ticks' and isinstance(value, str) and value.isdecimal():
            return 0, int(value)
        return 1, str(value).casefold()

    return sorted(known, key=key, reverse=descending) + missing


def format_value(field: str, value: object, decimal: bool = False, bits: bool = False) -> object:
    """Format known byte quantities for human presentation; leave machine output untouched."""
    if type(value) not in (int, float) or value < 0:
        return value
    rate = field.endswith('_bytes_per_second')
    byte_value = field.endswith('_bytes') or field == 'memory.current' or rate
    if not byte_value:
        return value
    network = rate and ('socket' in field or 'network' in field)
    if network and bits:
        return f'{value * 8 / 1_000_000:.2f} Mb/s'
    base = 1000 if decimal else 1024
    units = ('B', 'kB', 'MB', 'GB', 'TB', 'PB') if decimal else (
        'B', 'KiB', 'MiB', 'GiB', 'TiB', 'PiB')
    index = 0
    while value >= base and index < len(units) - 1:
        value /= base
        index += 1
    return f'{value:.1f} {units[index]}' + ('/s' if rate else '')


def terminal(args: argparse.Namespace) -> None:
    """Start an interactive session only on a real terminal, using fixed local providers."""
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        raise ValueError('Terminal monitor requires an interactive terminal')
    import curses
    sys.path.insert(0, str(BACKEND.parent / 'majoris-processes-cli'))
    from terminal_monitor import TerminalMonitor

    def observe(arguments: list[str], kind: str, cancel) -> dict:
        """Route the terminal views to the same fixed backends as one-shot commands."""
        backend = (WORKLOAD_BACKEND if kind in ('workloads', 'workload-control') else SYSTEM_BACKEND
                   if kind in (*SYSTEM_KINDS, 'service-control', 'runtime-control') else BACKEND)
        if args.user and kind in ('service-details', 'workloads', 'workload-control'):
            arguments = [*arguments, '--user']
        if args.user and kind == 'services':
            arguments = ['services', 'user']
        if kind == 'containers' and args.vendor:
            arguments = [*arguments, '--vendor']
        if kind in ('system-history', 'system-events', 'system-availability', 'metrics'):
            arguments = [*arguments, '--scope', args.history_scope, '--since-hours',
                         str(args.history_hours), '--resolution', str(args.history_resolution)]
        if args.shared and kind in ('processes', 'performance'):
            return shared_observation(arguments, kind, args.shared_max_age, cancel)
        return collect(arguments, kind, backend, cancel=cancel)

    try:
        curses.wrapper(TerminalMonitor(observe, select_rows, format_value, safe_text,
                                       args.interval).run)
    except curses.error as error:
        raise ValueError('Terminal initialization or display failed') from error


def csv_text(value: object) -> object:
    """Protect spreadsheet imports of untrusted text while retaining numeric values."""
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value


def render(result: dict, output_format: str, stream=None,
           human_units: str | None = None, network_bits: bool = False) -> None:
    """Print lossless JSON, spreadsheet-safe CSV, or a bounded-width text table."""
    if stream is None:
        stream = sys.stdout
    if output_format == 'json':
        json.dump(result, stream, ensure_ascii=True, allow_nan=False)
        print(file=stream)
        return
    rows = result['rows']
    if result['warning']:
        print(safe_text(result['warning']), file=sys.stderr)
    if result.get('next_after') is not None:
        print('Continue after: ' + safe_text(result['next_after']), file=sys.stderr)
    if result.get('accounting_cursor'):
        print('Continue service accounting after: ' + safe_text(result['accounting_cursor']),
              file=sys.stderr)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    if output_format == 'csv':
        writer = csv.DictWriter(stream, fields, lineterminator='\n')
        if fields:
            writer.writeheader()
            writer.writerows({key: csv_text(value) for key, value in row.items()}
                             for row in rows)
        return
    if result['kind'] in ('inspection', 'diagnostic') and rows:
        # Preserve line breaks in explicitly requested inspection reports only.
        for line in rows[0]['report'].splitlines():
            print(safe_text(line), file=stream)
        return
    if not fields:
        print('No observations.', file=stream)
        return
    if human_units is not None or network_bits:
        rows = [{key: format_value(key, value, human_units == 'si', network_bits)
                 for key, value in row.items()} for row in rows]
    # Keep interactive SSH output useful; JSON and CSV retain all fields.
    display = {
        'connections': ('protocol', 'local', 'remote', 'state', 'uid', 'namespace', 'owners'),
        'processes': ('pid', 'user', 'name', 'state', 'cpu_percent', 'resident_bytes',
                      'disk_bytes_per_second', 'socket_bytes_per_second', 'gpu_percent',
                      'estimated_cpu_package_watts', 'threads'),
        'performance': ('resource', 'title', 'metric', 'value', 'unit'),
        'services': ('name', 'scope', 'state', 'startup', 'cpu_percent_one_core',
                     'memory_bytes'),
        'workloads': ('path', 'unit', 'cpu_percent_one_core', 'memory.current',
                      'read_bytes_per_second', 'write_bytes_per_second', 'pids.current',
                      'frozen', 'identity'),
        'containers': ('resource', 'metric', 'value', 'target', 'cgroup'),
        'service-details': ('resource', 'value', 'SubState', 'NRestarts', 'Result',
                            'TasksCurrent', 'MemoryCurrent', 'UnitFileState'),
        'timers': ('resource', 'value', 'NextElapseUSecRealtime', 'LastTriggerUSec', 'Triggers'),
        'jobs': ('job_id', 'resource', 'metric', 'value'),
        'users': ('uid', 'name', 'session', 'state', 'processes', 'cpu_percent',
                  'resident_bytes'),
    }
    selected = [key for key in display.get(result['kind'], fields) if key in fields]
    fields = selected or fields
    widths = {key: min(36, max(len(key), max(len(safe_text(row.get(key)))
                                             for row in rows))) for key in fields}
    print('  '.join(key[:widths[key]].ljust(widths[key]) for key in fields), file=stream)
    for row in rows:
        print('  '.join(safe_text(row.get(key))[:widths[key]].ljust(widths[key])
                        for key in fields), file=stream)


def render_metrics(result: dict, stream=None) -> None:
    """Export local numeric gauges in Prometheus text format without opening a listener."""
    if stream is None:
        stream = sys.stdout

    def escape(value: str) -> str:
        """Escape label characters according to the text exposition format."""
        value = ''.join(character if character == '\n' or ord(character) >= 32 else '\ufffd'
                        for character in value)
        return value.replace('\\', '\\\\').replace('\n', '\\n').replace('"', '\\"')

    print('# TYPE majoris_processes_observation gauge', file=stream)
    print('# TYPE majoris_processes_sample_timestamp_seconds gauge', file=stream)
    print('# TYPE majoris_processes_series_timestamp_seconds gauge', file=stream)
    print('# TYPE majoris_processes_observation_stale gauge', file=stream)
    for row in result['rows']:
        labels = ','.join(f'{name}="{escape(str(row.get(name, "")))}"'
                          for name in ('resource', 'identity', 'metric', 'unit'))
        value = row['value']
        if type(value) in (int, float):
            print(f'majoris_processes_observation{{{labels}}} {value}', file=stream)
            print(f'majoris_processes_series_timestamp_seconds{{{labels}}} '
                  f"{row['observed']}", file=stream)
            if 'stale' in row:
                print(f'majoris_processes_observation_stale{{{labels}}} '
                      f"{int(row['stale'])}", file=stream)
    if result['rows']:
        print('majoris_processes_sample_timestamp_seconds ' +
              str(max(row['observed'] for row in result['rows'])), file=stream)
    if result['warning']:
        print(safe_text(result['warning']), file=sys.stderr)


def publish(path: Path, result: dict) -> None:
    """Atomically replace a private, regular snapshot in an owned service directory."""
    directory = path.parent
    info = directory.stat(follow_symlinks=False)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_mode & 0o077):
        raise PermissionError('Snapshot directory must be owned and private')
    try:
        old = path.lstat()
        if (not stat.S_ISREG(old.st_mode) or old.st_uid != os.geteuid()
                or old.st_mode & 0o077 or old.st_nlink != 1):
            raise PermissionError('Unsafe snapshot destination')
    except FileNotFoundError:
        pass
    payload = json.dumps(result, ensure_ascii=True, allow_nan=False).encode('utf-8')
    if len(payload) > MAX_BYTES:
        raise ValueError('Snapshot exceeds the output budget')
    descriptor, temporary = tempfile.mkstemp(prefix='.snapshot-', dir=directory)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def read_cached(path: Path, max_age: int, kind: str = 'performance',
                same_owner: bool = False) -> dict:
    """Read a private cached snapshot without following symlinks; reject stale samples."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077
                or info.st_nlink != 1 or info.st_size > MAX_BYTES
                or (same_owner and info.st_uid != os.geteuid())):
            raise PermissionError('Unsafe cached snapshot')
        result = decode(stream.read(MAX_BYTES + 1), kind)
    elapsed = time.monotonic_ns() // 1000 - result['monotonic_us']
    if elapsed < 0 or elapsed > max_age * 1_000_000:
        raise ValueError('Cached snapshot is stale; query live performance instead')
    return result


def shared_context() -> dict:
    """Bind reusable observations to the current boot, credentials and kernel namespaces."""
    proc = Path('/proc/self')
    status = (proc / 'status').read_text()
    privileges = {line.split(':', 1)[0]: line.split(':', 1)[1].strip()
                  for line in status.splitlines() if line.startswith((
                      'CapEff:', 'CapPrm:', 'CapAmb:', 'Uid:', 'Gid:'))}
    namespaces = {name: os.readlink(proc / 'ns' / name)
                  for name in ('pid', 'net', 'mnt', 'user', 'cgroup')}
    try:
        namespaces['time'] = os.readlink(proc / 'ns/time')
    except FileNotFoundError:
        namespaces['time'] = None
    return {'boot': Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
            'uid': os.geteuid(), 'gid': os.getegid(), 'groups': sorted(os.getgroups()),
            'privileges': privileges, 'namespaces': namespaces}


def personal_cache(kind: str) -> Path:
    """Resolve only the two personal observation files in the existing state directory."""
    if kind not in ('performance', 'processes'):
        raise ValueError('Unsupported shared snapshot kind')
    state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
    if not state.is_absolute():
        raise ValueError('XDG_STATE_HOME must be absolute')
    return state / 'majoris-processes/system-history' / (
        'snapshot.json' if kind == 'performance' else 'processes.json')


def shared_observation(arguments: list[str], kind: str, max_age: int, cancel=None,
                       *, cache_only: bool = False) -> dict:
    """Reuse a matching private observation or fall back to the original live provider."""
    if cancel is not None and cancel.is_set():
        raise ValueError('Collection canceled')
    try:
        path = personal_cache(kind)
        directory = path.parent.lstat()
        if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
                or directory.st_mode & 0o077):
            raise PermissionError('Unsafe personal snapshot directory')
        result = read_cached(path, max_age, kind, same_owner=True)
        if result.get('shared_context') != shared_context():
            raise ValueError('Shared observation context changed')
        result.pop('shared_context', None)
        age = (time.monotonic_ns() // 1000 - result['monotonic_us']) / 1_000_000
        result['warning'] = '; '.join(filter(None, (result['warning'],
            f'Reused personal monitor observation ({age:.1f} seconds old)')))
        result['source'] = 'personal-monitor'
        return result
    except (OSError, ValueError):
        if cache_only:
            raise
        if cancel is not None and cancel.is_set():
            raise ValueError('Collection canceled')
        return collect(arguments, kind, cancel=cancel)


def monitor(path: Path, interval: int, once: bool = False,
            history_scope: str | None = None, config: Path | None = None,
            vendor_health: bool = False, share_processes: bool = False) -> None:
    """Publish host metrics and optionally retain bounded history without overlapping cycles."""
    if share_processes and history_scope != 'personal':
        raise ValueError('Process sharing requires the personal monitoring scope')
    lock = nullcontext()
    if history_scope:
        # The fixed installed module directory is not supplied by the caller.
        sys.path.insert(0, str(SYSTEM_BACKEND.parent))
        from history_monitor import collect_cycle
        from system_history import directory_for, writer_lock
        lock = writer_lock(directory_for(history_scope))
        if config is None and history_scope == 'personal':
            base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
            config = base / 'majoris-processes/alerts.json'
    with lock:
        while True:
            started = time.monotonic()
            snapshot = collect(['performance'], 'performance')
            if history_scope == 'personal':
                context = shared_context()
                publish(path, {**snapshot, 'shared_context': context})
                if share_processes:
                    try:
                        process_snapshot = collect(['list'], 'processes')
                        publish(personal_cache('processes'),
                                {**process_snapshot, 'shared_context': context})
                    except (OSError, ValueError) as error:
                        print('Personal process snapshot unavailable: ' + safe_text(error),
                              file=sys.stderr, flush=True)
                elif path == personal_cache('performance'):
                    # Remove a stale optional process snapshot when sharing is disabled.
                    personal_cache('processes').unlink(missing_ok=True)
            else:
                publish(path, snapshot)
            if history_scope:
                collect_cycle(snapshot, collect, WORKLOAD_BACKEND, SYSTEM_BACKEND,
                              history_scope, interval, config, vendor_health)
            if once:
                return
            elapsed = time.monotonic() - started
            time.sleep(max(1, interval - elapsed, min(60, elapsed)))


def positive(value: str) -> int:
    """Accept positive decimal command arguments only."""
    if not value.isascii() or not value.isdecimal() or not 0 < int(value) <= 2**31 - 1:
        raise argparse.ArgumentTypeError('Expected a positive decimal integer')
    return int(value)


def uid(value: str) -> int:
    """Accept the complete nonnegative Linux UID range."""
    if not value.isascii() or not value.isdecimal() or int(value) > 2**32 - 1:
        raise argparse.ArgumentTypeError('Expected a nonnegative Linux UID')
    return int(value)


def interval(value: str) -> int:
    """Bound refresh cadence to avoid accidental excessive background collection."""
    number = positive(value)
    if not 2 <= number <= 3600:
        raise argparse.ArgumentTypeError('Interval must be between 2 and 3600 seconds')
    return number


def parser() -> argparse.ArgumentParser:
    """Define the stable headless command surface without desktop activation."""
    root = argparse.ArgumentParser(prog='processes', description=__doc__)
    root.add_argument('--version', action='version', version=f'Processes {VERSION}')
    sub = root.add_subparsers(dest='command', required=True)
    for name in ('list', 'top', 'performance', 'services', 'users', 'inspect',
                 'signal', 'io-priority', 'nice', 'affinity', 'scheduler', 'cached'):
        command = sub.add_parser(name)
        command.add_argument('--format', choices=('table', 'json', 'csv'), default='table')
        if name in ('list', 'top', 'performance'):
            command.add_argument('--shared', action='store_true',
                                 help='Reuse a fresh personal-monitor snapshot if available')
            command.add_argument('--shared-max-age', type=positive, default=45)
        if name in ('list', 'top'):
            command.add_argument('--units', choices=('si', 'iec'))
            command.add_argument('--network-bits', action='store_true')
            command.add_argument('--uid', type=uid)
            command.add_argument('--search', default='')
            command.add_argument('--state', choices=tuple('RSDTtZXIP'))
            command.add_argument('--kernel', choices=('yes', 'no'))
            command.add_argument('--sort', choices=('pid', 'name', 'user', 'uid', 'state',
                'cpu_percent', 'resident_bytes', 'disk_bytes_per_second',
                'socket_bytes_per_second', 'gpu_percent', 'estimated_cpu_package_watts',
                'threads', 'parent_pid', 'start_time_ticks', 'cgroup'))
            command.add_argument('--descending', action='store_true')
        if name == 'top':
            command.add_argument('--interval', type=interval, default=5)
            command.add_argument('--count', type=positive, default=1)
            command.add_argument('--limit', type=positive, default=20)
        if name == 'performance':
            command.add_argument('--shared-only', action='store_true',
                                 help='Read a validated personal snapshot without live fallback')
            command.add_argument('resource', nargs='?', default='all')
        if name == 'services':
            command.add_argument('--user', action='store_true')
            command.add_argument('--accounting-after')
            command.add_argument('--accounting-limit', type=positive, default=256)
        if name == 'inspect':
            command.add_argument('pid', type=positive)
            command.add_argument('--section', default='general', choices=(
                'general', 'resources', 'threads', 'files', 'maps', 'network', 'security',
                'limits', 'diagnostics'))
        if name == 'inspect':
            command.add_argument('--start-time-ticks')
        if name == 'signal':
            command.add_argument('pid', type=positive)
            command.add_argument('start_time_ticks')
            command.add_argument('action', choices=('terminate', 'force', 'suspend', 'resume'))
            command.add_argument('--yes', action='store_true', required=True)
        if name == 'io-priority':
            command.add_argument('pid', type=positive)
            command.add_argument('start_time_ticks')
            command.add_argument('policy', choices=('default', 'idle', *map(str, range(8))))
            command.add_argument('--yes', action='store_true', required=True)
        if name in ('nice', 'affinity', 'scheduler'):
            command.add_argument('pid', type=positive)
            command.add_argument('start_time_ticks')
            command.add_argument('policy')
            command.add_argument('--yes', action='store_true', required=True)
        if name == 'cached':
            command.add_argument('--max-age', type=positive, default=90)
    find_files = sub.add_parser('find-files', help='Search visible process descriptors in pages')
    find_files.add_argument('query')
    find_files.add_argument('--after-pid', type=uid, default=0)
    find_files.add_argument('--limit', type=positive, default=4096)
    find_files.add_argument('--format', choices=('table', 'json', 'csv'), default='table')
    diagnostic = sub.add_parser('diagnostic', help='Run an explicitly selected local diagnostic')
    diagnostic.add_argument('operation', choices=('report', 'sample', 'wait', 'stacks',
        'core', 'crashes', 'crash-info', 'crash-dump', 'dump-list', 'dump-export', 'dump-delete'))
    diagnostic.add_argument('--pid', type=positive)
    diagnostic.add_argument('--start-time-ticks')
    diagnostic.add_argument('--identifier', default='')
    diagnostic.add_argument('--destination', default='')
    diagnostic.add_argument('--yes', action='store_true')
    diagnostic.add_argument('--format', choices=('table', 'json', 'csv'), default='table')
    tui = sub.add_parser('tui', help='Interactive local terminal monitor')
    tui.add_argument('--interval', type=interval, default=5)
    tui.add_argument('--shared', action='store_true')
    tui.add_argument('--user', action='store_true', help='Select current-user systemd manager')
    tui.add_argument('--vendor', action='store_true', help='Query verified local runtime adapters')
    tui.add_argument('--shared-max-age', type=positive, default=45)
    tui.add_argument('--history-scope', choices=('personal', 'system'), default='personal')
    tui.add_argument('--history-hours', type=positive, default=24)
    tui.add_argument('--history-resolution', type=int, choices=(5, 60, 900, 3600),
                     default=60)
    workloads = sub.add_parser('workloads', help='Inspect the visible cgroup v2 hierarchy')
    workloads.add_argument('--format', choices=('table', 'json', 'csv'), default='table')
    workloads.add_argument('--path', default='/')
    workloads.add_argument('--limit', type=positive, default=4096)
    workloads.add_argument('--after', help='Continue after a cgroup path')
    workloads.add_argument('--unit-ip', action='store_true')
    workloads.add_argument('--user', action='store_true')
    control = sub.add_parser('workload-control', help='Apply confirmed systemd resource controls')
    control.add_argument('path')
    control.add_argument('identity')
    control.add_argument('action', choices=('set', 'freeze', 'thaw'))
    control.add_argument('--property')
    control.add_argument('--value')
    control.add_argument('--user', action='store_true')
    control.add_argument('--persistent', action='store_true')
    control.add_argument('--authorize', action='store_true')
    control.add_argument('--yes', action='store_true', required=True)
    control.add_argument('--format', choices=('table', 'json', 'csv'), default='table')
    for name in SYSTEM_KINDS:
        command = sub.add_parser(name, help='Read advanced system observations')
        formats = ('table', 'json', 'csv', 'prometheus') if name == 'metrics' else (
            'table', 'json', 'csv')
        command.add_argument('--format', choices=formats,
                             default='prometheus' if name == 'metrics' else 'table')
        command.add_argument('--search', default='')
        command.add_argument('--limit', type=positive, default=4096)
        if name == 'connections':
            command.add_argument('--namespace')
            command.add_argument('--listening', action='store_true')
            command.add_argument('--all-namespaces', action='store_true')
        if name == 'exit-accounting':
            exit_mode = command.add_mutually_exclusive_group()
            exit_mode.add_argument('--retain', action='store_true')
            exit_mode.add_argument('--retained', action='store_true')
            command.add_argument('--yes', action='store_true')
        if name == 'containers':
            command.add_argument('--runtime', choices=('docker', 'docker-rootless', 'podman',
                'libvirt-system', 'libvirt-session', 'nspawn', 'containerd'))
        if name == 'hardware-counters':
            command.add_argument('--perf-pid', type=positive)
            command.add_argument('--perf-start-ticks')
            command.add_argument('--perf-cpu', type=int)
            command.add_argument('--perf-cgroup')
        if name == 'proportional-memory':
            command.add_argument('--pss-uid', type=uid)
            command.add_argument('--cgroup')
            command.add_argument('--group-by', choices=('uid', 'workload', 'service', 'application'),
                                 default='uid')
            command.add_argument('--scan-limit', type=positive, default=4096)
        if name in ('accelerators', 'containers'):
            command.add_argument('--vendor', action='store_true')
        if name in ('system-history', 'system-events', 'metrics', 'system-availability'):
            command.add_argument('--scope', choices=('personal', 'system'), default='personal')
            command.add_argument('--since-hours', type=positive, default=24)
            command.add_argument('--resolution', type=int, choices=(5, 60, 900, 3600), default=60)
        if name == 'system-events':
            command.add_argument('--include-incidents', action='store_true',
                                 help='Include active incident summary in JSON output')
        if name in ('system-history', 'system-availability'):
            command.add_argument('--compare-series', action='append')
            for field in ('resource', 'metric', 'identity', 'unit'):
                command.add_argument('--series-' + field)
        if name == 'system-diagnostics':
            command.add_argument('--journal', action='store_true')
        if name in ('service-details', 'timers', 'jobs'):
            command.add_argument('--user', action='store_true')
        if name in ('service-details', 'timers', 'connections', 'namespaces', 'containers',
                    'proportional-memory'):
            command.add_argument('--after', help='Continue from the returned next_after value')
    for name in ('service-control', 'runtime-control', 'manager-reload'):
        command = sub.add_parser(name, help='Perform an explicitly confirmed local operation')
        command.add_argument('--yes', action='store_true', required=True)
        command.add_argument('--format', choices=('table', 'json', 'csv'), default='table')
        if name != 'runtime-control':
            command.add_argument('--user', action='store_true')
        if name != 'manager-reload':
            command.add_argument('target')
            command.add_argument('identity')
            if name == 'service-control':
                command.add_argument('action', choices=('start', 'stop', 'restart', 'reload',
                    'reset-failed', 'enable', 'disable', 'mask', 'unmask'))
                command.add_argument('--persistent', action='store_true')
            else:
                command.add_argument('action', choices=('start', 'stop', 'restart', 'pause', 'resume'))
                command.add_argument('--runtime', required=True, choices=('docker', 'podman',
                    'libvirt-system', 'libvirt-session', 'docker-rootless', 'nspawn', 'containerd'))
    daemon = sub.add_parser('monitor', help='Publish a private host snapshot (service mode)')
    daemon.add_argument('--output', type=Path, default=CACHE)
    daemon.add_argument('--interval', type=interval, default=30)
    daemon.add_argument('--once', action='store_true')
    daemon.add_argument('--history-scope', choices=('personal', 'system'))
    daemon.add_argument('--alert-config', type=Path)
    daemon.add_argument('--vendor-health', action='store_true')
    daemon.add_argument('--share-processes', action='store_true',
                        help='Publish optional private personal process snapshots')
    return root


def valid_ticks(value: str) -> bool:
    """Accept only canonical, positive unsigned process lifetime tokens."""
    return (value.isascii() and value.isdecimal() and len(value) <= 20 and
            0 < int(value) <= 2**64 - 1 and str(int(value)) == value)


def execute(args: argparse.Namespace) -> None:
    """Route commands and apply presentation filters after native snapshot collection."""
    name = args.command
    if name == 'diagnostic':
        operation = args.operation
        process_required = operation in ('sample', 'wait', 'stacks', 'core')
        if process_required or args.pid is not None or args.start_time_ticks is not None:
            if not args.pid or not args.start_time_ticks or not valid_ticks(args.start_time_ticks):
                raise ValueError('Exact PID and start ticks are required')
            if operation not in ('report', 'sample', 'wait', 'stacks', 'core'):
                raise ValueError('This diagnostic does not accept a process target')
        if operation in ('stacks', 'core', 'crash-dump', 'dump-export', 'dump-delete') and not args.yes:
            raise ValueError('Explicit --yes confirmation required')
        identified = operation in ('crash-info', 'crash-dump', 'dump-export', 'dump-delete')
        if identified != bool(args.identifier) or (operation == 'dump-export') != bool(args.destination):
            raise ValueError('Supply the required exact identifier and export destination only')
        helper = BACKEND.parent / 'majoris-processes-diagnostics/diagnostics_main.py'
        arguments = [str(helper), operation, str(args.pid or 0), args.start_time_ticks or '0',
                     '--json', '--', args.identifier, args.destination]
        render(collect(arguments, 'diagnostic', Path(sys.executable)), args.format)
        return
    if name == 'find-files':
        helper = BACKEND.parent / 'majoris-processes-diagnostics/diagnostics_main.py'
        arguments = [str(helper), 'search-page', '0', '0', '--after-pid',
                     str(args.after_pid), '--limit', str(args.limit), '--', args.query]
        render(collect(arguments, 'find-files', Path(sys.executable), timeout=25), args.format)
        return
    if name == 'tui':
        terminal(args)
        return
    if name == 'monitor':
        if args.history_scope == 'personal' and args.output == CACHE:
            sys.path.insert(0, str(SYSTEM_BACKEND.parent))
            from system_history import directory_for, private_directory
            args.output = private_directory(directory_for('personal'), True) / 'snapshot.json'
        monitor(args.output, args.interval, args.once, args.history_scope,
                args.alert_config, args.vendor_health, args.share_processes)
        return
    if name in ('service-control', 'runtime-control', 'manager-reload'):
        arguments = [name, '--yes']
        for field in ('target', 'identity', 'action', 'runtime'):
            value = getattr(args, field, None)
            if value is not None:
                arguments.append(f'--{field}={value}')
        for flag in ('user', 'persistent'):
            if getattr(args, flag, False):
                arguments.append('--' + flag)
        render(collect(arguments, name, SYSTEM_BACKEND), args.format)
        return
    if name in SYSTEM_KINDS:
        arguments = [name, '--search=' + args.search, '--limit', str(args.limit)]
        if getattr(args, 'after', None) is not None:
            arguments.append('--after=' + args.after)
        for flag in ('listening', 'all_namespaces', 'vendor', 'journal', 'user',
                     'retain', 'retained', 'yes', 'include_incidents'):
            if getattr(args, flag, False):
                arguments.append('--' + flag.replace('_', '-'))
        if name in ('system-history', 'system-events', 'metrics', 'system-availability'):
            arguments += ['--scope', args.scope, '--since-hours', str(args.since_hours),
                          '--resolution', str(args.resolution)]
        for field in ('resource', 'metric', 'identity', 'unit'):
            value = getattr(args, 'series_' + field, None)
            if value is not None:
                arguments.append('--series-' + field + '=' + value)
        for series in getattr(args, 'compare_series', None) or []:
            arguments.append('--compare-series=' + series)
        for field in ('namespace', 'runtime', 'pss_uid', 'cgroup', 'group_by', 'scan_limit',
                      'perf_pid', 'perf_start_ticks', 'perf_cpu', 'perf_cgroup'):
            value = getattr(args, field, None)
            if value is not None:
                arguments.append('--' + field.replace('_', '-') + '=' + str(value))
        result = collect(arguments, name, SYSTEM_BACKEND)
        if name == 'exit-accounting' and getattr(args, 'retain', False) and args.format == 'json':
            if result['warning']:
                print(safe_text(result['warning']), file=sys.stderr)
        if args.format == 'prometheus':
            render_metrics(result)
        else:
            render(result, args.format)
        return
    if name == 'workloads':
        arguments = [name, '--path', args.path, '--limit', str(args.limit)]
        if args.after is not None:
            arguments.append('--after=' + args.after)
        if args.unit_ip:
            arguments.append('--unit-ip')
        if args.user:
            arguments.append('--user')
        render(collect(arguments, name, WORKLOAD_BACKEND), args.format)
        return
    if name == 'workload-control':
        arguments = [name, args.path, args.identity, args.action, '--yes']
        for key in ('property', 'value'):
            value = getattr(args, key)
            if value is not None:
                arguments.append(f'--{key}={value}')
        for flag in ('user', 'persistent', 'authorize'):
            if getattr(args, flag):
                arguments.append('--' + flag)
        render(collect(arguments, name, WORKLOAD_BACKEND), args.format)
        return
    if name == 'cached':
        render(read_cached(CACHE, args.max_age), args.format)
        return
    arguments = [name]
    kind = name
    if name in ('list', 'top'):
        arguments = ['list']
        kind = 'processes'
    elif name == 'services':
        arguments.append('user' if args.user else 'system')
        if args.accounting_after is not None or args.accounting_limit != 256:
            arguments += [args.accounting_after or '', str(args.accounting_limit)]
    elif name == 'inspect':
        arguments += [str(args.pid), args.section]
        if args.start_time_ticks is not None:
            if not valid_ticks(args.start_time_ticks):
                raise ValueError('Invalid process start ticks')
            arguments.append(args.start_time_ticks)
        kind = 'inspection'
    elif name in ('signal', 'io-priority', 'nice', 'affinity', 'scheduler'):
        if (not args.start_time_ticks.isascii() or not args.start_time_ticks.isdecimal()
                or len(args.start_time_ticks) > 20):
            raise ValueError('Invalid process start ticks')
        arguments += [str(args.pid), args.start_time_ticks,
                      args.action if name == 'signal' else args.policy, '--yes']
    count = args.count if name == 'top' else 1
    for index in range(count):
        started = time.monotonic()
        if getattr(args, 'shared_only', False):
            result = shared_observation(arguments, kind, args.shared_max_age, cache_only=True)
            if len(json.dumps(result, ensure_ascii=True)) > 4 * 1024 * 1024:
                raise ValueError('Shared performance snapshot exceeds desktop input budget')
        elif getattr(args, 'shared', False):
            result = shared_observation(arguments, kind, args.shared_max_age)
        else:
            result = collect(arguments, kind)
        if name in ('list', 'top'):
            sort = args.sort or ('cpu_percent' if name == 'top' else 'pid')
            rows = select_rows(result['rows'], args.search, sort,
                               args.descending or (name == 'top' and args.sort is None),
                               args.uid, args.state, args.kernel)
            if name == 'top':
                rows = rows[:args.limit]
            result['rows'] = rows
        if name == 'performance' and args.resource != 'all':
            result['rows'] = [row for row in result['rows']
                              if row['resource'] == args.resource or
                              row['resource'].startswith(args.resource + ':')]
            if not result['rows']:
                raise ValueError('Requested resource is not available')
        if name in ('list', 'top') and (args.units is not None or args.network_bits):
            render(result, args.format, human_units=args.units, network_bits=args.network_bits)
        else:
            render(result, args.format)
        if index + 1 < count:
            time.sleep(max(0, args.interval - (time.monotonic() - started)))


def main() -> int:
    """Report errors through exit status without automatically requesting privileges."""
    args = parser().parse_args()
    try:
        execute(args)
    except KeyboardInterrupt:
        return 130
    except BrokenPipeError:
        return 1
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError, sqlite3.Error) as error:
        print(f'Processes: {safe_text(error)}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
