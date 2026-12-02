#!/usr/bin/python3
"""Read bounded cgroup v2 snapshots and apply explicitly confirmed systemd controls."""

import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

ROOT = Path('/sys/fs/cgroup')
MAX_GROUPS = 4096
MAX_DEPTH = 64
MAX_READ_BYTES = 131072
MAX_CHILDREN = 16384
MAX_DIRECT_PIDS = 512
MAX_SNAPSHOT_BYTES = 32 * 1024 * 1024
SCAN_SECONDS = 8
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
UNIT_PATTERN = re.compile(r'[A-Za-z0-9_:.@\\-]+\.(?:service|scope|slice)\Z')
DEVICE_PATTERN = re.compile(r'/dev/[A-Za-z0-9_./+-]+\Z')
COUNTER_FILES = {
    'cpu.stat': ('usage_usec', 'user_usec', 'system_usec', 'nr_periods',
                 'nr_throttled', 'throttled_usec'),
    'memory.events': ('low', 'high', 'max', 'oom', 'oom_kill', 'oom_group_kill'),
    'pids.events': ('max',),
    'memory.swap.events': ('high', 'max', 'fail'),
    'memory.stat': ('anon', 'file', 'kernel', 'slab', 'sock', 'shmem', 'pgfault', 'pgmajfault'),
}
VALUE_FILES = (
    'cpu.weight', 'cpu.max', 'cpuset.cpus.effective', 'cpuset.mems.effective',
    'cpuset.cpus', 'cpuset.mems',
    'memory.current', 'memory.peak', 'memory.min', 'memory.low', 'memory.high',
    'memory.max', 'memory.swap.current', 'memory.swap.max', 'pids.current',
    'pids.max', 'io.weight', 'io.max', 'cgroup.events', 'cgroup.freeze',
    'cgroup.controllers', 'cgroup.type',
)


def read_text(directory: int, name: str) -> str | None:
    """Read one fixed kernel file relative to a pinned directory, without following links."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK,
                     dir_fd=directory)
        with os.fdopen(fd, 'rb') as stream:
            data = stream.read(MAX_READ_BYTES + 1)
        if len(data) > MAX_READ_BYTES:
            return None
        return data.decode('utf-8', errors='replace').strip()
    except OSError:
        return None


def number(value: str | None) -> int | str | None:
    """Preserve unlimited and unavailable values instead of converting either to zero."""
    if value == 'max':
        return value
    if value is not None and value.isascii() and value.isdecimal() and len(value) <= 20:
        return int(value)
    return None


def counters(text: str | None) -> dict:
    """Decode named integer counters independently of kernel field ordering."""
    result = {}
    for line in (text or '').splitlines():
        parts = line.split()
        if len(parts) == 2:
            result[parts[0]] = number(parts[1])
    return result


def pressure(text: str | None) -> dict:
    """Return finite PSI averages and cumulative stall time for each available class."""
    result = {}
    for line in (text or '').splitlines():
        parts = line.split()
        if not parts or parts[0] not in ('some', 'full'):
            continue
        for token in parts[1:]:
            key, sep, value = token.partition('=')
            if not sep:
                continue
            if key == 'total':
                result[f'{parts[0]}_{key}_us'] = number(value)
            elif key in ('avg10', 'avg60', 'avg300'):
                try:
                    average = float(value)
                except ValueError:
                    continue
                if 0 <= average <= 100:
                    result[f'{parts[0]}_{key}'] = average
    return result


def io_counters(text: str | None) -> dict | None:
    """Keep per-device I/O counters separate; totals describe the group hierarchy."""
    if text is None:
        return None
    result = {}
    for line in text.splitlines():
        parts = line.split()
        if not parts or not re.fullmatch(r'\d+:\d+', parts[0]):
            continue
        values = {}
        for token in parts[1:]:
            key, sep, value = token.partition('=')
            if sep and key in ('rbytes', 'wbytes', 'rios', 'wios', 'dbytes', 'dios'):
                values[key] = number(value)
        result[parts[0]] = values
    return result


def unit_name(path: str) -> str | None:
    """Identify only a unit at the exact cgroup boundary, never an arbitrary ancestor."""
    name = path.rsplit('/', 1)[-1]
    return name if UNIT_PATTERN.fullmatch(name) else None


def identity(directory: int, boot_id: str) -> str:
    """Bind observations to a boot and kernel cgroup directory identity."""
    info = os.fstat(directory)
    return f'{boot_id}:{info.st_dev}:{info.st_ino}'


def observe(directory: int, path: str, boot_id: str) -> dict:
    """Read cumulative workload counters and limits without changing kernel state."""
    row = {'path': path, 'parent': path.rpartition('/')[0] or '/',
           'identity': identity(directory, boot_id), 'unit': unit_name(path),
           'sample_monotonic_us': time.monotonic_ns() // 1000}
    for name in VALUE_FILES:
        value = read_text(directory, name)
        row[name] = (number(value) if name.startswith(('memory.', 'pids.'))
                     or name in ('cpu.weight', 'cgroup.freeze') else value)
    for name, keys in COUNTER_FILES.items():
        values = counters(read_text(directory, name))
        for key in keys:
            row[f'{name}.{key}'] = values.get(key)
    for resource in ('cpu', 'memory', 'io'):
        row[f'{resource}.pressure'] = pressure(read_text(directory, f'{resource}.pressure'))
    row['io.stat'] = io_counters(read_text(directory, 'io.stat'))
    events = counters(row['cgroup.events'])
    row['populated'] = events.get('populated')
    row['frozen'] = events.get('frozen')
    members = read_text(directory, 'cgroup.procs')
    pids = None if members is None else [int(pid) for pid in members.split()
                                         if pid.isascii() and pid.isdecimal() and len(pid) <= 10]
    row['direct_pids'] = None if pids is None else pids[:MAX_DIRECT_PIDS]
    row['direct_pids_complete'] = pids is not None and len(pids) <= MAX_DIRECT_PIDS
    return row


def open_group(root: Path, path: str) -> int:
    """Open a canonical absolute cgroup path beneath the fixed mount without symlink traversal."""
    parts = path.split('/')[1:]
    if (not path.startswith('/') or len(path) > 4096 or '\x00' in path
            or (path != '/' and any(part in ('', '.', '..') for part in parts))):
        raise ValueError('Expected a canonical absolute cgroup path')
    fd = os.open(root, DIRECTORY_FLAGS)
    try:
        if path != '/':
            for part in parts:
                child = os.open(part, DIRECTORY_FLAGS, dir_fd=fd)
                os.close(fd)
                fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def path_key(path: str) -> tuple:
    """Compare canonical paths in depth-first component order, not raw string order."""
    return tuple(path.strip('/').split('/')) if path != '/' else ()


def scan(root: Path, boot_id: str, prefix: str = '/', limit: int = MAX_GROUPS,
         after: str | None = None) -> tuple:
    """Walk a bounded hierarchy, retaining partial coverage and never following symlinks."""
    if not 1 <= limit <= MAX_GROUPS:
        raise ValueError('Invalid workload inventory limit')
    if after is not None:
        if (not after.startswith('/') or len(after) > 4096 or '\x00' in after or
                (after != '/' and any(part in ('', '.', '..')
                                      for part in after.split('/')[1:]))):
            raise ValueError('Invalid continuation path')
        if path_key(after)[:len(path_key(prefix))] != path_key(prefix):
            raise ValueError('Continuation is outside the selected hierarchy')
    cursor = path_key(after) if after is not None else None
    deadline = time.monotonic() + SCAN_SECONDS
    pending = [(prefix, 0)]
    rows = []
    incomplete = False
    output_bytes = 0
    while pending and len(rows) < limit and time.monotonic() < deadline:
        path, depth = pending.pop()
        key = path_key(path)
        # Ancestors of the cursor must still be traversed, but earlier subtrees can be skipped.
        if cursor is not None and key < cursor and cursor[:len(key)] != key:
            continue
        try:
            fd = open_group(root, path)
        except OSError:
            incomplete = True
            continue
        try:
            if cursor is None or key > cursor:
                row = observe(fd, path, boot_id)
                output_bytes += len(json.dumps(row, ensure_ascii=True)) + 512
                if output_bytes > MAX_SNAPSHOT_BYTES:
                    incomplete = True
                    break
                rows.append(row)
            if depth >= MAX_DEPTH:
                incomplete = True
                continue
            children = []
            with os.scandir(fd) as entries:
                for index, entry in enumerate(entries):
                    if index >= MAX_CHILDREN or time.monotonic() >= deadline:
                        incomplete = True
                        break
                    if entry.is_dir(follow_symlinks=False):
                        children.append(entry.name)
            remaining = MAX_CHILDREN - len(pending)
            if len(children) > remaining:
                incomplete = True
            pending.extend((path.rstrip('/') + '/' + child, depth + 1)
                           for child in reversed(sorted(children)[:max(0, remaining)]))
        except OSError:
            incomplete = True
        finally:
            os.close(fd)
    return rows, incomplete or bool(pending)


def delta(current: object, previous: object) -> int | None:
    """Reject missing and reset counters, including changes to observed device membership."""
    if type(current) is int and type(previous) is int and current >= previous:
        return current - previous
    return None


def rates(rows: list, previous: list) -> None:
    """Attach interval CPU and I/O rates only to matching cgroup lifetimes."""
    by_identity = {row['identity']: row for row in previous}
    for row in rows:
        row['cpu_percent_one_core'] = None
        row['read_bytes_per_second'] = None
        row['write_bytes_per_second'] = None
        row['read_iops'] = None
        row['write_iops'] = None
        row['cpu_quota_percent'] = None
        row['throttled_us_per_second'] = None
        old = by_identity.get(row['identity'])
        if old is None or old['path'] != row['path']:
            continue
        elapsed = row['sample_monotonic_us'] - old['sample_monotonic_us']
        if elapsed <= 0:
            continue
        cpu = delta(row['cpu.stat.usage_usec'], old['cpu.stat.usage_usec'])
        if cpu is not None:
            row['cpu_percent_one_core'] = cpu * 100 / elapsed
            quota = (row['cpu.max'] or '').split()
            if len(quota) == 2 and all(part.isdecimal() for part in quota):
                amount, period = map(int, quota)
                if amount > 0 and period > 0 and row['cpu.max'] == old['cpu.max']:
                    row['cpu_quota_percent'] = cpu * 100 * period / (elapsed * amount)
        throttled = delta(row['cpu.stat.throttled_usec'], old['cpu.stat.throttled_usec'])
        if throttled is not None:
            row['throttled_us_per_second'] = throttled * 1_000_000 / elapsed
        now_io, old_io = row['io.stat'], old['io.stat']
        if now_io is None or old_io is None or now_io.keys() != old_io.keys():
            continue
        for counter, name in (('rbytes', 'read_bytes_per_second'),
                              ('wbytes', 'write_bytes_per_second'),
                              ('rios', 'read_iops'), ('wios', 'write_iops')):
            values = [delta(now_io[key].get(counter), old_io[key].get(counter))
                      for key in now_io]
            if values and all(value is not None for value in values):
                row[name] = sum(values) * 1_000_000 / elapsed


def boot_identity() -> str:
    """Read the kernel boot identifier used in both monitoring and management."""
    return Path('/proc/sys/kernel/random/boot_id').read_text().strip()


def snapshot(kind: str, rows: list, warning: str = '') -> dict:
    """Publish the same versioned observation envelope as the headless Vala backend."""
    return {'schema_version': 1, 'kind': kind, 'rows': rows, 'warning': warning,
            'observed_realtime_us': time.time_ns() // 1000,
            'monotonic_us': time.monotonic_ns() // 1000}


def inventory(prefix: str, limit: int, unit_ip: bool = False, user: bool = False,
              after: str | None = None) -> dict:
    """Collect two comparable observations of the visible cgroup v2 hierarchy."""
    if not (ROOT / 'cgroup.controllers').is_file():
        raise ValueError('Unified cgroup v2 hierarchy is unavailable')
    boot_id = boot_identity()
    fd = open_group(ROOT, prefix)
    os.close(fd)
    first, partial_first = scan(ROOT, boot_id, prefix, limit, after)
    time.sleep(0.5)
    second, partial_second = scan(ROOT, boot_id, prefix, limit, after)
    rates(second, first)
    warning = ('Visible cgroups only; parent totals include descendants. CPU uses one-core '
               'percent; absent counters are null. Direct PID membership is not recursive.')
    if partial_first or partial_second:
        warning += ' Inventory incomplete; narrow the path or increase the limit.'
    if unit_ip and second and second[0]['path'] == prefix:
        try:
            unit_ip_counters(second[0], user)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            warning += ' Unit IP accounting unavailable: ' + str(error)[:1024]
    result = snapshot('workloads', second, warning)
    result['next_after'] = second[-1]['path'] if partial_second and second else None
    return result


def validate_setting(property_name: str, value: str) -> str:
    """Validate the fixed systemd property allowlist and canonical numeric value syntax."""
    weights = ('CPUWeight', 'IOWeight')
    sizes = ('MemoryMin', 'MemoryLow', 'MemoryHigh', 'MemoryMax', 'MemorySwapMax')
    bandwidth = ('IOReadBandwidthMax', 'IOWriteBandwidthMax', 'IOReadIOPSMax',
                 'IOWriteIOPSMax')
    if property_name in weights:
        if (not value.isascii() or not value.isdecimal() or len(value) > 5
                or not 1 <= int(value) <= 10000):
            raise ValueError('Weights must be between 1 and 10000')
    elif property_name == 'CPUQuota':
        if value != 'infinity' and (not re.fullmatch(r'[1-9][0-9]{0,5}%', value)
                                    or int(value[:-1]) > 819200):
            raise ValueError('CPUQuota must be a positive whole percentage or infinity')
    elif property_name in sizes or property_name == 'TasksMax':
        if value != 'infinity' and (not value.isascii() or not value.isdecimal()
                                    or len(value) > 19 or int(value) > 2**63 - 1
                                    or (property_name == 'TasksMax' and int(value) == 0)):
            raise ValueError('Enter a nonnegative byte count or task limit, or infinity')
    elif property_name in ('AllowedCPUs', 'AllowedMemoryNodes'):
        if not re.fullmatch(r'\d{1,5}(?:-\d{1,5})?(?:,\d{1,5}(?:-\d{1,5})?)*', value):
            raise ValueError('Enter a comma-separated CPU or node list')
        if len(value) > 1024:
            raise ValueError('CPU or node list exceeds the input budget')
        for item in value.split(','):
            bounds = [int(part) for part in item.split('-')]
            if max(bounds) > 65535 or bounds[0] > bounds[-1]:
                raise ValueError('Invalid CPU or node range')
    elif property_name in bandwidth:
        device, separator, amount = value.partition(' ')
        if (not separator or not DEVICE_PATTERN.fullmatch(device)
                or '..' in device.split('/') or not amount.isascii() or not amount.isdecimal()
                or len(amount) > 19 or not 0 < int(amount) <= 2**63 - 1):
            raise ValueError('Enter /dev/device followed by a positive bytes/s or IOPS limit')
        if not Path(device).is_block_device():
            raise ValueError('The selected path is not a block device')
    else:
        raise ValueError('Unsupported resource property')
    return f'{property_name}={value}'


def manager_command(user: bool, arguments: list[str], authorize: bool = False) -> str:
    """Invoke only systemd's fixed command with bounded output and native authorization."""
    command = ['/usr/bin/systemctl', '--no-pager', '--no-ask-password']
    if authorize:
        command.remove('--no-ask-password')
    if user:
        command.append('--user')
    result = subprocess.run(command + arguments, check=False, capture_output=True,
                            text=True, timeout=90 if authorize else 15,
                            env={**os.environ, 'LC_ALL': 'C'})
    if result.returncode:
        raise ValueError(result.stderr.strip()[:4096] or 'Systemd operation failed')
    if len(result.stdout) > MAX_READ_BYTES:
        raise ValueError('Systemd reply exceeds the output budget')
    return result.stdout.strip()


def unit_ip_counters(row: dict, user: bool) -> None:
    """Read one exact unit's cumulative IP counters without enabling accounting."""
    row['unit_ip_ingress_bytes'] = None
    row['unit_ip_egress_bytes'] = None
    row['unit_ip_invocation'] = None
    row['unit_ip_monotonic_us'] = None
    unit = row['unit']
    if unit is None or unit.startswith('-'):
        raise ValueError('Subtree root does not identify a unit')
    response = manager_command(user, ['show', '--property=ControlGroup',
                                       '--property=IPIngressBytes', '--property=IPEgressBytes',
                                       '--property=IPAccounting', '--property=InvocationID', '--', unit])
    values = dict(line.split('=', 1) for line in response.splitlines() if '=' in line)
    observed_us = time.monotonic_ns() // 1000
    if values.get('ControlGroup') != row['path']:
        raise ValueError('Unit does not match the observed cgroup')
    fd = open_group(ROOT, row['path'])
    try:
        if identity(fd, boot_identity()) != row['identity']:
            raise ValueError('Workload identity changed')
    finally:
        os.close(fd)
    if values.get('IPAccounting') != 'yes':
        raise ValueError('IP accounting is not enabled')
    invocation = values.get('InvocationID', '')
    if re.fullmatch(r'[0-9a-f]{32}', invocation) and invocation != '0' * 32:
        response = manager_command(user, ['show', '--property=ControlGroup',
                                           '--property=InvocationID', '--property=IPAccounting',
                                           '--', unit])
        after = dict(line.split('=', 1) for line in response.splitlines() if '=' in line)
        if (after.get('ControlGroup') != row['path'] or after.get('InvocationID') != invocation
                or after.get('IPAccounting') != 'yes'):
            raise ValueError('Unit accounting identity changed')
        fd = open_group(ROOT, row['path'])
        try:
            if identity(fd, boot_identity()) != row['identity']:
                raise ValueError('Workload identity changed')
        finally:
            os.close(fd)
        row['unit_ip_invocation'] = invocation
        row['unit_ip_monotonic_us'] = observed_us
    for key, field in (('IPIngressBytes', 'unit_ip_ingress_bytes'),
                       ('IPEgressBytes', 'unit_ip_egress_bytes')):
        value = number(values.get(key))
        if type(value) is int and 0 <= value < 2**64 - 1:
            row[field] = value


def verify_target(path: str, expected: str, user: bool) -> str:
    """Reject stale, root, ancestor and non-unit targets before any management request."""
    unit = unit_name(path)
    if (unit is None or unit.startswith('-') or unit in ('init.scope', 'system.slice',
            'user.slice', 'machine.slice', '-.slice', 'majoris-processes-system-monitor.service')
            or re.fullmatch(r'user(?:@|-)[0-9]+\.(?:service|slice)', unit)):
        raise ValueError('Select an individual manageable systemd workload')
    # Never freeze or constrain the manager, caller, or any ancestor of the caller.
    own = next((line[3:] for line in Path('/proc/self/cgroup').read_text().splitlines()
                if line.startswith('0::')), '')
    if not own or own == path or own.startswith(path + '/'):
        raise ValueError('Cannot modify the caller workload or its ancestors')
    fd = open_group(ROOT, path)
    try:
        if identity(fd, boot_identity()) != expected:
            raise ValueError('Workload identity changed; refresh the inventory')
    finally:
        os.close(fd)
    actual = manager_command(user, ['show', '--property=ControlGroup', '--value', '--', unit])
    if actual != path:
        raise ValueError('Selected path does not match the systemd manager unit')
    return unit


def numa_nodes(value: str) -> set[int]:
    """Parse a bounded kernel node list, refusing malformed or excessive ranges."""
    if not value or len(value) > 4096:
        raise ValueError('NUMA node mask unavailable or invalid')
    nodes = set()
    for token in value.split(','):
        if not re.fullmatch(r'[0-9]{1,5}(?:-[0-9]{1,5})?', token):
            raise ValueError('Invalid NUMA node mask')
        bounds = [int(part) for part in token.split('-')]
        if bounds[0] > bounds[-1] or bounds[-1] > 65535:
            raise ValueError('Invalid NUMA node range')
        nodes.update(range(bounds[0], bounds[-1] + 1))
    return nodes


def validate_numa_parent(path: str, value: str) -> None:
    """Reject node requests outside the observed parent's effective memory-node mask."""
    parent = path.rpartition('/')[0] or '/'
    fd = open_group(ROOT, parent)
    try:
        effective = read_text(fd, 'cpuset.mems.effective')
    finally:
        os.close(fd)
    if effective is None or not numa_nodes(value).issubset(numa_nodes(effective)):
        raise ValueError('Requested NUMA nodes are outside the parent effective mask or unavailable')


def control(args: argparse.Namespace) -> dict:
    """Apply allowlisted properties or freeze/thaw through the selected systemd manager."""
    if not args.yes:
        raise ValueError('Explicit confirmation is required')
    if args.action == 'set':
        if args.property is None or args.value is None:
            raise ValueError('A property and value are required')
        assignment = validate_setting(args.property, args.value)
        command = ['set-property']
        if not args.persistent:
            command.append('--runtime')
    else:
        if args.property is not None or args.value is not None or args.persistent:
            raise ValueError('Freeze and thaw do not accept property values or persistence')
        command = [args.action]
    unit = verify_target(args.path, args.identity, args.user)
    if args.action == 'set' and args.property == 'AllowedMemoryNodes':
        validate_numa_parent(args.path, args.value)
    # Revalidate immediately before the request. The manager does not accept an inode token.
    if verify_target(args.path, args.identity, args.user) != unit:
        raise ValueError('Workload identity changed')
    command += ['--', unit]
    if args.action == 'set':
        command.append(assignment)
    manager_command(args.user, command, args.authorize)
    row = {'path': args.path, 'unit': unit, 'action': args.action,
           'status': 'systemd accepted operation', 'persistent': args.persistent}
    if args.action == 'set' and args.property == 'AllowedMemoryNodes':
        row['requested_memory_nodes'] = args.value
        row['effective_memory_nodes'] = None
        row['memory_nodes_match'] = None
        try:
            fd = open_group(ROOT, args.path)
            try:
                if identity(fd, boot_identity()) == args.identity:
                    row['effective_memory_nodes'] = read_text(fd, 'cpuset.mems.effective')
                    if row['effective_memory_nodes']:
                        row['memory_nodes_match'] = (numa_nodes(args.value) ==
                                                     numa_nodes(row['effective_memory_nodes']))
            finally:
                os.close(fd)
        except (OSError, ValueError):
            # Systemd already accepted the request; do not imply rollback.
            pass
    return snapshot('workload-control', [row],
                    'Refresh to verify effective settings; manager requests are not inode-atomic.')


def parser() -> argparse.ArgumentParser:
    """Define identical workload operations for desktop and headless consumers."""
    root = argparse.ArgumentParser(description=__doc__)
    commands = root.add_subparsers(dest='command', required=True)
    listing = commands.add_parser('workloads')
    listing.add_argument('--path', default='/')
    listing.add_argument('--limit', type=int, default=MAX_GROUPS)
    listing.add_argument('--after', help='Continue after an observed cgroup path')
    listing.add_argument('--unit-ip', action='store_true')
    listing.add_argument('--user', action='store_true')
    action = commands.add_parser('workload-control')
    action.add_argument('path')
    action.add_argument('identity')
    action.add_argument('action', choices=('set', 'freeze', 'thaw'))
    action.add_argument('--property')
    action.add_argument('--value')
    action.add_argument('--user', action='store_true')
    action.add_argument('--persistent', action='store_true')
    action.add_argument('--authorize', action='store_true')
    action.add_argument('--yes', action='store_true', required=True)
    return root


def stop_read(signum: int, frame: object) -> None:
    """Unwind read collection and let subprocess.run reap its current child on SIGTERM."""
    raise InterruptedError('Workload collection canceled')


def main() -> int:
    """Report collection or management errors without executing arbitrary commands."""
    args = parser().parse_args()
    if args.command == 'workloads':
        signal.signal(signal.SIGTERM, stop_read)
    try:
        result = (inventory(args.path, args.limit, args.unit_ip, args.user, args.after)
                  if args.command == 'workloads'
                  else control(args))
        output = json.dumps(result, ensure_ascii=True, allow_nan=False)
        if len(output) > MAX_SNAPSHOT_BYTES:
            raise ValueError("Snapshot exceeds the output budget")
        print(output)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
