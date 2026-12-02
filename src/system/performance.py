"""Advanced Linux protocol, NUMA, memory and storage observations."""

from collections import defaultdict
import os
from pathlib import Path
import re
import time

from observations import Budget, delta, entries, metric, unsigned

LOCAL_TYPES = frozenset(('ext2', 'ext3', 'ext4', 'xfs', 'btrfs', 'f2fs', 'vfat',
                         'exfat', 'ntfs3', 'jfs', 'nilfs2', 'reiserfs', 'bcachefs',
                         'tmpfs', 'hugetlbfs'))
MEMORY_FIELDS = ('MemTotal', 'MemFree', 'MemAvailable', 'Committed_AS', 'CommitLimit',
                 'HugePages_Total', 'HugePages_Free', 'HugePages_Rsvd', 'HugePages_Surp',
                 'Hugepagesize', 'Hugetlb', 'AnonHugePages', 'ShmemHugePages',
                 'ShmemPmdMapped', 'FileHugePages', 'FilePmdMapped')


def counters(text: str) -> dict[str, int]:
    """Parse aligned Linux protocol header/value records without guessing absent fields."""
    result = {}
    lines = text.splitlines()
    for header, values in zip(lines[::2], lines[1::2]):
        keys, numbers = header.split(), values.split()
        if not keys or not numbers or keys[0] != numbers[0] or len(keys) != len(numbers):
            continue
        for key, value in zip(keys[1:], numbers[1:]):
            number = unsigned(value)
            if number is not None:
                result[keys[0].rstrip(':') + '.' + key] = number
    return result


def protocol_snapshot(proc: Path, budget: Budget) -> dict[str, int]:
    """Read protocol counters within the current network namespace."""
    result = {}
    for name in ('snmp', 'netstat'):
        text = budget.read(proc / 'self/net' / name)
        if text is not None:
            result.update(counters(text))
    for name in ('snmp6', 'sockstat', 'sockstat6'):
        text = budget.read(proc / 'self/net' / name)
        for line in (text or '').splitlines():
            fields = line.split()
            if name == 'snmp6' and len(fields) == 2:
                value = unsigned(fields[1])
                if value is not None:
                    result['IPv6.' + fields[0]] = value
            elif name.startswith('sockstat') and fields:
                for key, value in zip(fields[1::2], fields[2::2]):
                    number = unsigned(value)
                    if number is not None:
                        result['Sockets.' + fields[0].rstrip(':') + '.' + key] = number
    return result


def protocol_metrics(proc: Path, sysfs: Path, budget: Budget) -> list[dict]:
    """Report protocol totals, socket gauges, retransmit rates and interface topology."""
    before = protocol_snapshot(proc, budget)
    started = time.monotonic()
    time.sleep(0.25)
    after = protocol_snapshot(proc, budget)
    elapsed = time.monotonic() - started
    rows = []
    for key, value in sorted(after.items()):
        gauge = (key.startswith('Sockets.') or key == 'Tcp.CurrEstab' or
                 key in ('Ip.Forwarding', 'Ip.DefaultTTL', 'Tcp.RtoAlgorithm',
                         'Tcp.RtoMin', 'Tcp.RtoMax', 'Tcp.MaxConn'))
        rows.append(metric('protocols', key, value, 'gauge' if gauge else 'counter',
                           'Current network namespace'))
        if key in ('Tcp.RetransSegs', 'Tcp.InSegs', 'Tcp.OutSegs', 'Udp.InErrors',
                   'Ip.InDiscards', 'Ip.OutDiscards', 'TcpExt.ListenDrops',
                   'TcpExt.ListenOverflows'):
            change = delta(before.get(key), value)
            rows.append(metric('protocols', key + ' rate',
                               change / elapsed if change is not None else None, '/s'))
    for device in entries(sysfs / 'class/net', budget, 4096):
        resource = 'interface:' + device.name
        for field in ('ifindex', 'iflink', 'mtu', 'carrier', 'operstate', 'address'):
            text = budget.read(device / field, 4096)
            rows.append(metric(resource, field, text.strip() if text else None))
        for related in entries(device, budget, 512):
            if related.name == 'master' or related.name.startswith(('lower_', 'upper_')):
                try:
                    target = os.readlink(related)
                    rows.append(metric(resource, related.name, Path(target).name))
                except OSError:
                    continue
        for name, path in (('bridge', device / 'bridge'), ('bond', device / 'bonding'),
                           ('VLAN', proc / 'net/vlan' / device.name)):
            if path.exists():
                rows.append(metric(resource, 'Topology type', name))
        vlan = budget.read(proc / 'net/vlan' / device.name, 4096)
        if vlan:
            match = re.search(r'VID:\s*(\d+)', vlan)
            if match:
                rows.append(metric(resource, 'VLAN ID', int(match.group(1))))
    return rows


def memory_values(text: str) -> dict[str, tuple[int, str]]:
    """Parse host and node meminfo, converting kB to bytes and keeping page counts."""
    result = {}
    for line in text.splitlines():
        name, separator, content = line.partition(':')
        fields = content.split()
        if not separator or not fields:
            continue
        value = unsigned(fields[0])
        if value is None:
            continue
        key = name.split()[-1]
        if len(fields) == 2 and fields[1] == 'kB':
            result[key] = (value * 1024, 'bytes')
        elif len(fields) == 1:
            result[key] = (value, 'pages' if key.startswith('HugePages_') else 'count')
    return result


def cpu_list(text: str) -> set[int]:
    """Decode a bounded Linux CPU-list range without expanding malicious input."""
    result = set()
    for token in text.strip().split(','):
        start, _, end = token.partition('-')
        first, last = unsigned(start), unsigned(end or start)
        if first is None or last is None or not first <= last < 65536:
            continue
        result.update(range(first, last + 1))
    return result


def cpu_snapshot(text: str) -> tuple[dict, dict]:
    """Parse CPU times excluding guest double counting and global activity counters."""
    cpus, events = {}, {}
    for line in text.splitlines():
        fields = line.split()
        if not fields:
            continue
        name = fields[0]
        if name.startswith('cpu') and name[3:].isdecimal() and len(fields) >= 9:
            values = [unsigned(value) for value in fields[1:9]]
            if all(value is not None for value in values):
                cpus[int(name[3:])] = (sum(values), values[3] + values[4])
        elif name in ('intr', 'ctxt', 'processes', 'softirq') and len(fields) > 1:
            events[name] = unsigned(fields[1])
    return cpus, events


def utilization(cpus: set[int], before: dict, after: dict) -> float | None:
    """Calculate weighted utilization over matched CPUs, rejecting topology changes."""
    total, idle = 0, 0
    if not cpus:
        return None
    for cpu in cpus:
        if cpu not in before or cpu not in after:
            return None
        elapsed = delta(before[cpu][0], after[cpu][0])
        unused = delta(before[cpu][1], after[cpu][1])
        if elapsed is None or unused is None or unused > elapsed:
            return None
        total += elapsed
        idle += unused
    return 100.0 * (total - idle) / total if total else None


def memory_metrics(proc: Path, sysfs: Path, budget: Budget) -> list[dict]:
    """Expose commitment, huge pages, NUMA locality and socket CPU activity."""
    first, events_before = cpu_snapshot(budget.read(proc / 'stat') or '')
    started = time.monotonic()
    time.sleep(0.25)
    second, events_after = cpu_snapshot(budget.read(proc / 'stat') or '')
    elapsed = time.monotonic() - started
    host = memory_values(budget.read(proc / 'meminfo') or '')
    rows = [metric('memory', key, *host.get(key, (None, ''))) for key in MEMORY_FIELDS]
    committed, limit = host.get('Committed_AS'), host.get('CommitLimit')
    rows.append(metric('memory', 'Commit utilization',
                       100 * committed[0] / limit[0] if committed and limit and limit[0]
                       else None, '%'))
    for key, value in events_after.items():
        change = delta(events_before.get(key), value)
        rows.append(metric('cpu', key + ' rate', change / elapsed if change is not None
                           else None, '/s'))
    for node in entries(sysfs / 'devices/system/node', budget, 4096):
        if not re.fullmatch(r'node\d+', node.name):
            continue
        resource = 'numa:' + node.name
        cpus = cpu_list(budget.read(node / 'cpulist', 65536) or '')
        rows.append(metric(resource, 'Logical CPUs', len(cpus)))
        rows.append(metric(resource, 'CPU utilization', utilization(cpus, first, second), '%'))
        for key, (value, unit) in memory_values(budget.read(node / 'meminfo') or '').items():
            rows.append(metric(resource, key, value, unit))
        for line in (budget.read(node / 'numastat') or '').splitlines():
            fields = line.split()
            if len(fields) == 2:
                rows.append(metric(resource, fields[0], unsigned(fields[1]), 'pages'))
        for pool in entries(node / 'hugepages', budget, 64):
            for key in ('nr_hugepages', 'free_hugepages', 'surplus_hugepages'):
                rows.append(metric(resource + ':' + pool.name, key,
                                   budget.number(pool / key), 'pages'))
    sockets = defaultdict(set)
    for cpu in second:
        package = budget.number(sysfs / f'devices/system/cpu/cpu{cpu}/topology/physical_package_id')
        if package is not None:
            sockets[package].add(cpu)
    for package, cpus in sorted(sockets.items()):
        rows.append(metric(f'socket:{package}', 'CPU utilization',
                           utilization(cpus, first, second), '%'))
    for pool in entries(sysfs / 'kernel/mm/hugepages', budget, 64):
        for key in ('nr_hugepages', 'free_hugepages', 'resv_hugepages', 'surplus_hugepages'):
            rows.append(metric('hugepages:' + pool.name, key, budget.number(pool / key), 'pages'))
    for key in ('enabled', 'defrag', 'shmem_enabled', 'hpage_pmd_size'):
        text = budget.read(sysfs / 'kernel/mm/transparent_hugepage' / key, 4096)
        if text is not None:
            rows.append(metric('transparent-hugepages', key, text.strip()))
    for line in (budget.read(proc / 'vmstat') or '').splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0].startswith(('thp_', 'numa_', 'compact_')):
            rows.append(metric('vmstat', fields[0], unsigned(fields[1]), 'counter'))
    return rows


def mount_rows(text: str) -> list[tuple[str, str, str, str, str]]:
    """Extract mount identity, device, path, type and source from mountinfo."""
    rows = []
    for line in text.splitlines():
        left, separator, right = line.partition(' - ')
        fields, extra = left.split(), right.split()
        if not separator or len(fields) < 6 or len(extra) < 2:
            continue
        path = re.sub(r'\\(040|011|012|134)', lambda match: chr(int(match[1], 8)), fields[4])
        if path.startswith('/'):
            rows.append((fields[0], fields[2], path, extra[0], extra[1]))
    return rows


def mount_capacity(path: str, mount_id: str, proc: Path, budget: Budget):
    """Measure a pinned mount only if its descriptor still identifies the expected mount."""
    descriptor = os.open(path, os.O_PATH | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        info = budget.read(proc / 'self/fdinfo' / str(descriptor), 4096) or ''
        match = re.search(r'^mnt_id:\s*(\d+)$', info, re.MULTILINE)
        if match is None or match[1] != mount_id:
            raise OSError('Mount identity changed or is obscured')
        return os.fstatvfs(descriptor)
    finally:
        os.close(descriptor)


def mount_metrics(mount: tuple, proc: Path, budget: Budget) -> list[dict]:
    """Return capacity for one validated local mount or explicit unavailable status."""
    mount_id, device, path, kind, source = mount
    resource = 'mount:' + path
    detail = f'{kind} · {source} · {device} · mount {mount_id}'
    rows = [metric(resource, 'File system', kind, detail=detail)]
    if kind not in LOCAL_TYPES:
        rows.append(metric(resource, 'Inodes used', None, '%', 'Not probed automatically'))
        return rows
    try:
        info = mount_capacity(path, mount_id, proc, budget)
    except OSError:
        rows.append(metric(resource, 'Inodes used', None, '%', 'Unavailable'))
        return rows
    for key, value in (('Inodes total', info.f_files), ('Inodes free', info.f_ffree),
                       ('Inodes available', info.f_favail)):
        rows.append(metric(resource, key, value if info.f_files else None, 'inodes', detail))
    used = (100 * (info.f_files - info.f_ffree) / info.f_files
            if 0 <= info.f_ffree <= info.f_files and info.f_files else None)
    rows.append(metric(resource, 'Inodes used', used, '%', detail))
    for key, count in (('Capacity', info.f_blocks), ('Available', info.f_bavail)):
        rows.append(metric(resource, key, count * info.f_frsize, 'bytes', detail))
    return rows


def storage_metrics(proc: Path, sysfs: Path, budget: Budget) -> list[dict]:
    """Measure local inode capacity and inspect block, mapper and RAID relationships."""
    mounts = mount_rows(budget.read(proc / 'self/mountinfo') or '')
    measured = {}
    for mount in mounts[:2048]:
        if not budget.available():
            break
        measured[mount] = mount_metrics(mount, proc, budget)
    # A mount may have changed while statvfs ran. Drop its measurements rather than relabel.
    current = set(mount_rows(budget.read(proc / 'self/mountinfo') or ''))
    rows = [row for mount, values in measured.items() if mount in current for row in values]
    if set(mounts) != current or len(mounts) > 2048:
        budget.warnings.add('Mount inventory changed or was truncated')
    for device in entries(sysfs / 'class/block', budget, 4096):
        resource = 'block:' + device.name
        for key in ('dev', 'ro', 'removable', 'partition', 'dm/name', 'dm/uuid',
                    'md/level', 'md/array_state', 'md/degraded', 'md/raid_disks',
                    'md/sync_action', 'md/sync_completed', 'device/state', 'device/model'):
            value = budget.read(device / key, 4096)
            if value is not None:
                rows.append(metric(resource, key, value.strip()))
        for relation in ('slaves', 'holders'):
            for child in entries(device / relation, budget, 512):
                rows.append(metric(resource, relation, child.name))
        if (device / 'partition').exists():
            try:
                rows.append(metric(resource, 'Parent device', device.resolve().parent.name))
            except OSError:
                pass
    return rows
