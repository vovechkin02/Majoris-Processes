"""Optional exit, proportional memory and hardware counter observations."""

import math
import os
import re
from pathlib import Path
import stat
import struct
import subprocess

from observations import Budget, entries, metric

ACCOUNT_FILE = Path('/var/log/account/pacct')
MAX_EXIT_RECORDS = 65536
MAX_PSS_PROCESSES = 4096
PERF_EVENTS = ('cycles', 'instructions', 'cache-references', 'cache-misses')
PERF = Path('/usr/bin/perf')


def expand_counter(value: int) -> int:
    """Decode Linux accounting's 13-bit mantissa and base-eight exponent."""
    return (value & 8191) << (3 * (value >> 13))


def exit_record(data: bytes) -> dict:
    """Decode a Linux acct_v3 record, honoring the recorded byte order."""
    if len(data) != 64 or data[1] & 127 != 3:
        raise ValueError('Unsupported Linux process accounting record')
    order = '>' if data[1] & 128 else '<'
    (flags, _, _, status, uid, _, pid, _, started, elapsed, user, system, *_) = (
        struct.unpack(order + 'BBH6If8H16s', data))
    if not math.isfinite(elapsed) or elapsed < 0:
        raise ValueError('Invalid process accounting duration')
    # Linux v3 accounting uses the fixed USER_HZ accounting clock (100 on Debian).
    return {'uid': uid, 'pid': pid, 'started_realtime_seconds': started,
            'elapsed_seconds': elapsed / 100, 'cpu_seconds':
            (expand_counter(user) + expand_counter(system)) / 100,
            'exit_status': status, 'flags': flags,
            'command': data[48:].split(b'\0', 1)[0].decode('utf-8', 'replace')}


def exit_metrics(budget: Budget, path: Path = ACCOUNT_FILE) -> list[dict]:
    """Read a bounded tail of existing kernel exit records without enabling accounting."""
    result = []
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                raise ValueError('Untrusted process accounting file')
            end = info.st_size - info.st_size % 64
            start = max(0, end - MAX_EXIT_RECORDS * 64)
            if start or end != info.st_size:
                budget.warnings.add('Exit accounting tail is bounded; older or incomplete records omitted')
            stream.seek(start)
            for _ in range((end - start) // 64):
                if not budget.available():
                    break
                row = exit_record(stream.read(64))
                if os.getuid() != 0 and row['uid'] != os.getuid():
                    continue
                row.update(metric(f"uid:{row['uid']} pid:{row['pid']}", row['command'],
                                  row['cpu_seconds'], 'seconds',
                                  'Kernel exit accounting; separate from sampled history'))
                result.append(row)
    except (OSError, ValueError) as error:
        budget.warnings.add(f'Kernel exit accounting unavailable or unsupported: {error}')
        return []
    budget.warnings.add('Exit records are separate from sampled App History; command names are not app identities')
    return result[::-1]


def process_identity(directory: Path, budget: Budget) -> tuple[int, int] | None:
    """Read the real UID and process start time for a visible process lifetime."""
    status = budget.read(directory / 'status', 65536)
    record = budget.read(directory / 'stat', 8192)
    if status is None or record is None or ')' not in record:
        return None
    try:
        uid = int(next(line.split()[1] for line in status.splitlines() if line.startswith('Uid:')))
        return uid, int(record[record.rfind(')') + 1:].split()[19])
    except (StopIteration, ValueError, IndexError):
        return None


def memory_group(directory: Path, budget: Budget) -> str | None:
    """Read the canonical unified cgroup without following external group paths."""
    text = budget.read(directory / 'cgroup', 16384)
    path = next((line[3:] for line in (text or '').splitlines()
                 if line.startswith('0::/')), None)
    if path is None or len(path) > 4096 or any(part in ('.', '..')
                                               for part in path.split('/')):
        return None
    return path


def memory_resource(uid: int, path: str | None, group_by: str) -> str | None:
    """Group by observed UID, cgroup, service or systemd application scope."""
    if group_by == 'uid':
        return f'uid:{uid}'
    if path is None:
        return None
    if group_by == 'workload':
        return 'workload:' + path
    parts = path.split('/')
    for index in range(len(parts) - 1, 0, -1):
        part = parts[index]
        if group_by == 'service' and part.endswith('.service') and not part.startswith('user@'):
            return 'service:' + '/'.join(parts[:index + 1])
        if group_by == 'application' and part.startswith('app-') and part.endswith(('.scope', '.service')):
            return 'application-scope:' + '/'.join(parts[:index + 1])
    return None


def proportional_memory(proc: Path, budget: Budget, *, uid_filter: int | None = None,
                        cgroup: str | None = None, group_by: str = 'uid',
                        after: str | None = None, scan_limit: int = MAX_PSS_PROCESSES,
                        page: dict | None = None) -> list[dict]:
    """Aggregate visible PSS by UID, reporting observed and unavailable process counts."""
    if group_by not in ('uid', 'workload', 'service', 'application'):
        raise ValueError('Unsupported proportional-memory grouping')
    if not 1 <= scan_limit <= MAX_PSS_PROCESSES:
        raise ValueError('Invalid proportional-memory process budget')
    if after is not None and (not after.isascii() or not after.isdecimal() or
                              len(after) > 10 or int(after) > 2**31 - 1):
        raise ValueError('Invalid PID continuation')
    if cgroup is not None and (not cgroup.startswith('/') or len(cgroup) > 4096 or
            (cgroup != '/' and any(part in ('', '.', '..') for part in cgroup.split('/')[1:]))):
        raise ValueError('Invalid target cgroup')
    totals = {}
    count = 0
    last_pid = int(after or 0)
    directories = sorted((entry for entry in entries(proc, budget, 262144)
                          if entry.name.isascii() and entry.name.isdecimal() and
                          int(entry.name) > last_pid), key=lambda item: int(item.name))
    more = False
    unavailable_identities = 0
    for directory in directories:
        if count >= scan_limit or not budget.available():
            more = True
            break
        observed = process_identity(directory, budget)
        if observed is None:
            budget.warnings.add('Some process identities unavailable')
            unavailable_identities += 1
            last_pid = int(directory.name)
            continue
        uid, _ = observed
        if uid_filter is not None and uid != uid_filter:
            last_pid = int(directory.name)
            continue
        path = memory_group(directory, budget) if cgroup is not None or group_by != 'uid' else None
        if path is None and (cgroup is not None or group_by != 'uid'):
            unavailable_identities += 1
        if cgroup is not None and (path is None or not (
                cgroup == '/' or path == cgroup or path.startswith(cgroup + '/'))):
            last_pid = int(directory.name)
            continue
        resource = memory_resource(uid, path, group_by)
        if resource is None:
            last_pid = int(directory.name)
            continue
        count += 1
        last_pid = int(directory.name)
        row = totals.setdefault(resource, [0, 0, 0, uid])
        text = budget.read(directory / 'smaps_rollup', 65536)
        try:
            fields = next(line.split() for line in (text or '').splitlines()
                          if line.startswith('Pss:'))
            value = int(fields[1])
            if len(fields) != 3 or fields[2] != 'kB' or value < 0:
                raise ValueError('Invalid PSS')
            if process_identity(directory, budget) != observed or (
                    path is not None and memory_group(directory, budget) != path):
                raise ValueError('Process identity or group changed')
        except (StopIteration, ValueError, IndexError):
            row[2] += 1
            continue
        row[0] += value * 1024
        row[1] += 1
    incomplete = bool(more or after is not None or unavailable_identities or
                      any(warning in budget.warnings for warning in (
                          'Directory inventory truncated',
                          'Some inventory directories are inaccessible',
                          'Collection deadline reached; coverage is partial')) or
                      any(item[2] for item in totals.values()))
    if incomplete:
        budget.warnings.add('PSS coverage incomplete; observed totals only')
    if page is not None:
        page.update(next_after=str(last_pid) if more and last_pid > int(after or 0) else None,
                    scanned_processes=count, group_by=group_by,
                    unavailable_identities=unavailable_identities,
                    coverage_incomplete=incomplete)
    if more or after is not None:
        budget.warnings.add('PSS totals cover this PID page only; do not treat as host totals')
    if group_by == 'application':
        budget.warnings.add('Application groups use observed systemd app scopes, not desktop IDs')
    return [{**metric(resource, 'Proportional memory', value if observed else None,
                       'bytes', f'{observed} observed; {missing} unavailable processes'),
             **({'uid': uid} if group_by == 'uid' else {}),
             'pss_bytes': value if observed else None,
             'observed_processes': observed, 'unavailable_processes': missing}
            for resource, (value, observed, missing, uid) in sorted(totals.items())]


def parse_perf(text: str, cgroup: str | None = None) -> list[dict]:
    """Decode fixed perf stat CSV events without fabricating unsupported counters."""
    rows = []
    seen = set()
    ambiguous = set()
    for line in text.splitlines():
        fields = line.split(';')
        if len(fields) < 5 or fields[2] not in PERF_EVENTS:
            continue
        if fields[2] in seen:
            ambiguous.add(fields[2])
            continue
        seen.add(fields[2])
        coverage_index = 4
        if cgroup is not None and fields[3] in (cgroup, cgroup.lstrip('/')):
            coverage_index = 5
        try:
            value = float(fields[0])
            coverage = float(fields[coverage_index])
        except (ValueError, IndexError):
            continue
        if not math.isfinite(value) or value < 0 or not 0 < coverage <= 100:
            continue
        rows.append({**metric('host', fields[2], value, 'events',
                              f'One-second perf stat; running coverage {coverage:g}%'),
                     'coverage_percent': coverage})
    # Hybrid PMU or duplicated rows cannot be combined without their scope metadata.
    return [row for row in rows if row['metric'] not in ambiguous]


def derived_perf(rows: list[dict]) -> list[dict]:
    """Calculate ratios only from complete, fully running compatible event pairs."""
    values = {row['metric']: row['value'] for row in rows
              if row.get('coverage_percent') == 100}
    result = []
    for name, numerator, denominator, scale, unit in (
            ('Instructions per cycle', 'instructions', 'cycles', 1, 'ratio'),
            ('Cache miss percentage', 'cache-misses', 'cache-references', 100, '%')):
        if numerator not in values or not values.get(denominator):
            continue
        ratio = values[numerator] / values[denominator] * scale
        if math.isfinite(ratio) and (unit != '%' or ratio <= 100):
            result.append(metric(rows[0]['resource'], name, ratio, unit,
                                 'Derived from fully running counters in this sample'))
    return result


def perf_group_identity(sysfs: Path, path: str) -> tuple[int, int]:
    """Resolve only canonical existing cgroup v2 paths, excluding perf list syntax."""
    if (not path.startswith('/') or path == '/' or len(path) > 4096 or
            not re.fullmatch(r'/[A-Za-z0-9_.@:/\\-]+', path) or
            any(part in ('', '.', '..') for part in path[1:].split('/'))):
        raise ValueError('Expected a canonical non-root cgroup path without list syntax')
    root = sysfs / 'fs/cgroup'
    group = root / path[1:]
    if not (root / 'cgroup.controllers').is_file():
        raise ValueError('Unified cgroup hierarchy unavailable')
    try:
        if group.resolve(strict=True) != group or not group.is_dir():
            raise ValueError('Cgroup path is not an exact directory')
        info = group.stat()
        return info.st_dev, info.st_ino
    except OSError as error:
        raise ValueError('Cgroup unavailable') from error


def perf_target(proc: Path, sysfs: Path, budget: Budget, pid: int | None,
                ticks: str | None, cpu: int | None, cgroup: str | None = None
                ) -> tuple[list[str], str, tuple | None]:
    """Resolve a fixed host, process lifetime, logical CPU or cgroup target."""
    if cgroup is not None:
        if any(value is not None for value in (pid, ticks, cpu)):
            raise ValueError('Select only one hardware counter target')
        identity = perf_group_identity(sysfs, cgroup)
        return ['-a'], 'workload:' + cgroup, identity
    if pid is not None:
        if cpu is not None or not 0 < pid <= 2**31 - 1 or not ticks or (
                not ticks.isascii() or not ticks.isdecimal() or len(ticks) > 20 or
                not 0 < int(ticks) <= 2**64 - 1 or str(int(ticks)) != ticks):
            raise ValueError('Process counters require an exact PID and start ticks')
        identity = process_identity(proc / str(pid), budget)
        if identity is None or str(identity[1]) != ticks:
            raise ValueError('Process lifetime unavailable or changed')
        return ['-p', str(pid), '--no-inherit'], f'pid:{pid}:{ticks}', identity
    if ticks is not None:
        raise ValueError('Start ticks require a process target')
    if cpu is not None:
        if not 0 <= cpu <= 1048575 or not (sysfs / f'devices/system/cpu/cpu{cpu}').is_dir():
            raise ValueError('Logical CPU unavailable')
        return ['-a', '-C', str(cpu)], f'cpu:{cpu}', None
    return ['-a'], 'host', None


def hardware_counters(budget: Budget, *, proc: Path = Path('/proc'),
                      sysfs: Path = Path('/sys'), pid: int | None = None,
                      ticks: str | None = None, cpu: int | None = None,
                      cgroup: str | None = None) -> list[dict]:
    """Sample a selected target for one second without elevating permissions."""
    target, resource, identity = perf_target(proc, sysfs, budget, pid, ticks, cpu, cgroup)
    if not budget.available() or not PERF.is_file():
        budget.warnings.add('Optional Linux perf utility unavailable')
        return []
    group_args = ['-G', ','.join([cgroup[1:]] * len(PERF_EVENTS))] if cgroup else []
    try:
        result = subprocess.run([str(PERF), 'stat', *target, '-x', ';', '--no-big-num',
                                 '-e', ','.join(PERF_EVENTS), *group_args, '--timeout', '1000'],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
                                     'PERF_CONFIG': '/dev/null'}, timeout=4, check=False)
    except (OSError, subprocess.TimeoutExpired):
        budget.warnings.add('Hardware counter sample unavailable or timed out')
        return []
    if pid is not None and process_identity(proc / str(pid), budget) != identity:
        budget.warnings.add('Process lifetime changed during hardware sampling; discarded')
        return []
    if cgroup is not None:
        try:
            if perf_group_identity(sysfs, cgroup) != identity:
                raise ValueError('Cgroup identity changed')
        except ValueError:
            budget.warnings.add('Cgroup changed during hardware sampling; discarded')
            return []
    rows = (parse_perf(result.stderr[:65536].decode('ascii', 'replace'), cgroup)
            if result.returncode == 0 else [])
    if len(rows) != len(PERF_EVENTS):
        budget.warnings.add('Some hardware counters are unsupported or denied by kernel permissions')
    for row in rows:
        row['resource'] = resource
    return rows + derived_perf(rows)
