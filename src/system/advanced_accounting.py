"""Optional exit, proportional memory and hardware counter observations."""

import hashlib
import math
import os
import re
from pathlib import Path
import stat
import struct
import subprocess

try:
    from application_identity import (application_roots, installed_desktop_id,
                                      launcher_desktop_id)
except ModuleNotFoundError:
    # Source checkout only; installed providers carry the same module alongside them.
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'history'))
    from application_identity import (application_roots, installed_desktop_id,
                                      launcher_desktop_id)
from observations import Budget, entries, metric, unsigned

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


def numa_masks(status: str | None) -> dict[str, str]:
    """Extract effective CPU and memory-node lists without interpreting absent masks as empty."""
    result = {}
    for line in (status or '').splitlines():
        if line.startswith(('Mems_allowed_list:', 'Cpus_allowed_list:')):
            key, value = line.split(':', 1)
            if value.strip():
                result[key] = value.strip()
    return result


def process_numa(proc: Path, budget: Budget, pid: int, ticks: str) -> list[dict]:
    """Report observed node pages/bytes and mapping policies for an exact process."""
    if (not 0 < pid <= 2**31 - 1 or not ticks.isascii() or not ticks.isdecimal() or
            len(ticks) > 20 or not 0 < int(ticks) < 2**64 or str(int(ticks)) != ticks):
        raise ValueError('Invalid process NUMA lifetime')
    directory = proc / str(pid)
    before = process_identity(directory, budget)
    if before is None or before[1] != int(ticks):
        raise ValueError('Process lifetime unavailable or replaced')
    status = budget.read(directory / 'status', 65536)
    maps = budget.read(directory / 'numa_maps')
    after_status = budget.read(directory / 'status', 65536)
    if process_identity(directory, budget) != before:
        raise ValueError('Process lifetime changed during NUMA observation')
    resource = f'pid:{pid}:{ticks}'
    rows = []
    masks = numa_masks(status)
    if masks != numa_masks(after_status):
        budget.warnings.add('Effective NUMA or CPU mask changed during observation; placement omitted')
        return []
    for key, value in masks.items():
        rows.append(metric(resource, key, value, detail='Effective process status mask'))
    if 'Mems_allowed_list' not in masks:
        budget.warnings.add('Effective process memory-node mask unavailable')
    if maps is None:
        budget.warnings.add('NUMA mappings unavailable; no placement total reported')
        return rows
    nodes = {}
    policies = {}
    mappings = 0
    unknown_page_size = 0
    for line in maps.splitlines():
        if not budget.available():
            return rows
        fields = line.split()
        if len(fields) < 2:
            continue
        mappings += 1
        policy = fields[1]
        policies[policy] = policies.get(policy, 0) + 1
        sizes = [field.split('=', 1)[1] for field in fields
                 if field.startswith('kernelpagesize_kB=')]
        size = unsigned(sizes[0]) if len(sizes) == 1 else None
        if size is None or size == 0:
            unknown_page_size += 1
            size = None
        else:
            size *= 1024
        for field in fields[2:]:
            match = re.fullmatch(r'N(\d{1,6})=(\d{1,20})', field)
            if match:
                node, pages = int(match[1]), int(match[2])
                values = nodes.setdefault(node, [0, 0, True])
                values[0] += pages
                if size is None:
                    values[2] = False
                else:
                    values[1] += pages * size
    rows.append(metric(resource, 'Observed mappings', mappings, 'mappings'))
    rows.append(metric(resource, 'Mappings without known page size', unknown_page_size, 'mappings'))
    if unknown_page_size:
        budget.warnings.add('Some NUMA mapping page sizes are unavailable; affected byte totals omitted')
    for node, (pages, total, known) in sorted(nodes.items()):
        rows.append(metric(resource, f'Node {node} mapped pages', pages, 'pages'))
        if known:
            rows.append(metric(resource, f'Node {node} mapped bytes', total, 'bytes',
                               'Mapped pages; shared pages may appear in other processes'))
    for policy, count in sorted(policies.items()):
        rows.append(metric(resource, f'Mapping policy {policy}', count, 'mappings'))
    return rows


def proportional_memory(proc: Path, budget: Budget, *, uid_filter: int | None = None,
                        cgroup: str | None = None, group_by: str = 'uid',
                        after: str | None = None, scan_limit: int = MAX_PSS_PROCESSES,
                        page: dict | None = None) -> list[dict]:
    """Aggregate visible PSS by UID, reporting observed and unavailable process counts."""
    if group_by not in ('uid', 'workload', 'service', 'application', 'desktop-application'):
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
    desktop_ids = {}
    desktop_roots = {}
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
        marker = False
        if group_by == 'desktop-application':
            key = (uid, path)
            if key not in desktop_ids:
                if uid not in desktop_roots:
                    desktop_roots[uid] = application_roots(uid)
                desktop_ids[key] = installed_desktop_id(path or '', uid, desktop_roots[uid])
            desktop_id = desktop_ids[key]
            if desktop_id is None and budget.available():
                desktop_id = launcher_desktop_id(directory, int(directory.name), uid,
                                                 desktop_roots[uid])
                marker = desktop_id is not None
            resource = (f'desktop-application:{uid}:{desktop_id}' if desktop_id else
                        f'desktop-application:{uid}:unattributed')
        else:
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
                    path is not None and memory_group(directory, budget) != path) or (
                    marker and launcher_desktop_id(directory, int(directory.name), uid,
                                                   desktop_roots[uid]) != desktop_id):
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
    if group_by == 'desktop-application':
        budget.warnings.add('Desktop IDs match installed entries using observed scopes or '
                            'own-UID launcher markers; unmatched processes remain unattributed')
    return [{**metric(resource, 'Proportional memory', value if observed else None,
                       'bytes', f'{observed} observed; {missing} unavailable processes'),
             **({'uid': uid} if group_by == 'uid' else {}),
             'pss_bytes': value if observed else None,
             'observed_processes': observed, 'unavailable_processes': missing}
            for resource, (value, observed, missing, uid) in sorted(totals.items())]


def parse_perf(text: str, cgroup: str | None = None, *, process_scope: bool = False) -> list[dict]:
    """Decode fixed perf stat CSV events without fabricating unsupported counters."""
    rows = []
    seen = set()
    ambiguous = set()
    domains = set()
    for line in text.splitlines():
        fields = line.split(';')
        if len(fields) < 3:
            continue
        label = fields[2]
        userspace = label.endswith(':u')
        event = label.removesuffix(':u')
        if event not in PERF_EVENTS:
            continue
        if event in seen:
            ambiguous.add(event)
            continue
        seen.add(event)
        if userspace and (not process_scope or cgroup is not None):
            continue
        # Global aggregation with fixed event names has no leading CPU or PID field.
        # Cgroup output adds the group immediately after the event name. Never
        # interpret the unscoped layout as a cgroup measurement.
        runtime_index = 3
        if len(fields) < 5:
            continue
        if cgroup is not None:
            if len(fields) < 6 or fields[3] not in (cgroup, cgroup.lstrip('/')):
                continue
            # A bare numeric group label is indistinguishable from unscoped runtime.
            if fields[3].isascii() and fields[3].isdecimal():
                continue
            runtime_index = 4
        if fields[1] or not re.fullmatch(r'[0-9]+', fields[runtime_index]):
            continue
        if len(fields[runtime_index]) > 20 or int(fields[runtime_index]) == 0:
            continue
        try:
            value = float(fields[0])
            coverage = float(fields[runtime_index + 1])
        except (ValueError, IndexError):
            continue
        if not math.isfinite(value) or value < 0 or not 0 < coverage <= 100:
            continue
        domains.add(userspace)
        domain = ' user-space' if userspace else ''
        rows.append({**metric('host', event, value, 'events',
                              f'One-second{domain} perf stat; running coverage {coverage:g}%'),
                     'coverage_percent': coverage, '_userspace': userspace})
    if len(domains) > 1:
        return []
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


def valid_perf_group(path: object) -> bool:
    """Validate canonical cgroup names without consulting the current inventory."""
    return (isinstance(path, str) and 1 < len(path) <= 4096 and
            re.fullmatch(r'/[A-Za-z0-9_.@:/\\-]+', path) is not None and
            all(part not in ('', '.', '..') for part in path[1:].split('/')))


def perf_group_identity(sysfs: Path, path: str) -> tuple[int, int]:
    """Resolve only canonical existing cgroup v2 paths, excluding perf list syntax."""
    if not valid_perf_group(path):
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


def perf_cpu_identity(sysfs: Path, cpu: int) -> tuple[int, int, str]:
    """Identify an online logical CPU, including available topology evidence."""
    directory = sysfs / f'devices/system/cpu/cpu{cpu}'
    try:
        info = directory.stat()
        if not directory.is_dir():
            raise ValueError('Logical CPU unavailable')
        budget = Budget(0.2)
        online = budget.read(directory / 'online', 32)
        if (online is None and (directory / 'online').exists()) or (
                online is not None and online.strip() != '1'):
            raise ValueError('Logical CPU is offline')
        topology = [budget.read(directory / 'topology' / key, 128) or ''
                    for key in ('physical_package_id', 'core_id', 'die_id')]
        return info.st_dev, info.st_ino, ':'.join(topology)
    except OSError as error:
        raise ValueError('Logical CPU unavailable') from error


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
        return ['-a', '-C', str(cpu)], f'cpu:{cpu}', perf_cpu_identity(sysfs, cpu)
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
    if cpu is not None:
        try:
            if perf_cpu_identity(sysfs, cpu) != identity:
                raise ValueError('CPU identity changed')
        except ValueError:
            budget.warnings.add('Logical CPU changed during hardware sampling; discarded')
            return []
    if len(result.stderr) > 65536:
        budget.warnings.add('Hardware counter output exceeds the parsing budget; discarded')
        return []
    rows = (parse_perf(result.stderr.decode('ascii', 'replace'), cgroup,
                       process_scope=pid is not None) if result.returncode == 0 else [])
    if len(rows) != len(PERF_EVENTS):
        budget.warnings.add('Some hardware counters are unavailable, denied or have ambiguous output or scope')
    domain = 'user-space' if rows and rows[0]['_userspace'] else None
    for row in rows:
        del row['_userspace']
        row['resource'] = resource
    rows += derived_perf(rows)
    if identity is not None:
        scope = (resource, identity, domain) if domain else (resource, identity)
        evidence = hashlib.sha256(repr(scope).encode()).hexdigest()
        for row in rows:
            row['target_identity'] = evidence
    return rows
