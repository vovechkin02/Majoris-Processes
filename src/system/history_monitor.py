"""Translate shared snapshots into a bounded, private host-history collection cycle."""

from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
import sys

from health import configuration, matches
from health_events import collect_journal, link_observations, restart_observations
from observations import Budget, entries, unsigned
from performance import protocol_snapshot
from runtime_history import BASELINE_KEY, MAX_RUNTIME_SERIES, runtime_series
from system_history import MAX_SERIES, connection, directory_for, numeric, record

WORKLOAD_LIMIT = 48
MAX_HEALTH_WORKLOADS = 4
MAX_PSS_HISTORY_SERIES = 5
HOST_LIMIT = 480
SERVICE_LIMIT = 128
STORAGE_LIMIT = 128
WORKLOAD_METRICS = {
    'cpu_percent_one_core': ('CPU utilization (one core)', '%'),
    'memory.current': ('Memory', 'B'),
    'memory.peak': ('Peak memory', 'B'),
    'memory.swap.current': ('Swap', 'B'),
    'read_bytes_per_second': ('Read', 'B/s'),
    'write_bytes_per_second': ('Write', 'B/s'),
    'pids.current': ('Tasks', 'count'),
    'cpu_quota_percent': ('CPU quota utilization', '%'),
    'throttled_us_per_second': ('CPU throttled time', 'us/s'),
    'memory.events.oom_kill': ('OOM kills', 'counter'),
}


def row(resource: str, name: str, value: object, unit: str, identity: str) -> dict:
    """Build one history series without retaining process identifiers or command lines."""
    return {'resource': resource, 'metric': name, 'value': value, 'unit': unit,
            'identity': identity}


def rotate(items: list[dict], key, limit: int, cursor: str = '') -> tuple[list[dict], str]:
    """Page deterministically through unique visible keys, wrapping on the next cycle."""
    ordered = sorted({key(item): item for item in items}.items())
    tail = [(name, item) for name, item in ordered if name > cursor]
    if not tail:
        tail = ordered
    selected = tail[:limit]
    return ([item for _, item in selected],
            selected[-1][0] if len(tail) > limit and selected else '')


def series_key(item: dict) -> str:
    """Keep metrics with distinct resources, names and units independently addressable."""
    return json.dumps([item['resource'], item['metric'], item['unit']], ensure_ascii=True)


def host_rows(snapshot: dict, boot: str, limit: int = HOST_LIMIT,
              patterns: list[str] | None = None, cursor: str = '',
              progress: dict | None = None, health: list[dict] | None = None) -> list[dict]:
    """Prioritize aggregate resources and selected device gauges over per-core inventories."""
    metrics = []
    for item in snapshot['rows']:
        resource = item.get('resource', '')
        name = item.get('metric', '')
        if not isinstance(resource, str) or not isinstance(name, str):
            continue
        if (resource in ('cpu', 'memory', 'swap') or resource.startswith((
                'pressure:', 'disk:', 'network:', 'gpu:', 'nvml:', 'npu:', 'thermal:',
                'sensor:', 'powercap:', 'memory-module:', 'battery:')) or
                name in ('Core thermal throttle events', 'Package thermal throttle events')):
            if numeric(item.get('value')):
                metrics.append(row(resource, name, item['value'], item.get('unit', ''), boot))
    # Always retain host aggregates before rotating device measurements.
    by_key = {(item['resource'], item['metric']): item['value'] for item in metrics}
    for resource in sorted({item['resource'] for item in metrics}):
        for used, total in (('Dedicated memory used', 'Dedicated memory total'),
                            ('Device memory used', 'Device memory total')):
            occupied, capacity = by_key.get((resource, used)), by_key.get((resource, total))
            if capacity and occupied is not None and 0 <= occupied <= capacity:
                metrics.append(row(resource, 'Memory utilization', occupied*100/capacity,
                                   '%', boot))
                break
    essential = [item for item in metrics if item['resource'] in ('cpu', 'memory', 'swap')
                 or item['resource'].startswith('pressure:')]
    essential_keys = {series_key(item) for item in essential}
    optional = [item for item in metrics if series_key(item) not in essential_keys and any(
        fnmatchcase(item['resource'], pattern) for pattern in (patterns or ['*']))]
    if health is not None:
        health.extend(essential + optional)
    # Preserve an optional slot even with small configured budgets.
    reserve = min(len(essential), max(0, limit - max(1, limit // 4))) if optional else limit
    fixed = sorted(essential, key=series_key)[:reserve]
    # Rotate all remaining series, including any host measurements that did not fit.
    fixed_keys = {series_key(item) for item in fixed}
    rotating = [item for item in essential + optional if series_key(item) not in fixed_keys]
    selected, next_cursor = rotate(rotating, series_key, limit - len(fixed), cursor)
    if progress is not None:
        progress['host'] = next_cursor
    return fixed + selected


def workload_rows(snapshot: dict, limit: int = WORKLOAD_LIMIT) -> list[dict]:
    """Keep cgroup lifetimes and their overlapping hierarchy explicit in stored metrics."""
    result = []
    for item in snapshot['rows'][:limit]:
        path, identity = item.get('path'), item.get('identity')
        if not isinstance(path, str) or not isinstance(identity, str):
            continue
        for field, (name, unit) in WORKLOAD_METRICS.items():
            result.append(row('workload:'+path, name, item.get(field), unit, identity))
        for kind in ('cpu', 'memory', 'io'):
            pressure = item.get(kind+'.pressure') or {}
            for state in ('some', 'full'):
                result.append(row('workload:'+path, f'{kind} {state} pressure (10s)',
                                  pressure.get(state+'_avg10'), '%', identity))
    return result


def failed_recovery_candidates(database, boot: str, rules: list[dict]) -> set[str]:
    """Keep inactive service observations for all applicable active failure thresholds."""
    applicable = {rule['id']: rule for rule in rules
                  if rule['metric'] == 'Failed' and not rule.get('counter')}
    prefix = 'service:system:'
    return {resource.removeprefix(prefix) for rule, resource in database.execute(
        'SELECT rule,resource FROM alert_state WHERE identity=? AND active=1', (boot,))
        if rule in applicable and resource.startswith(prefix) and
        matches(applicable[rule]['resource'], resource)}


def service_rows(snapshot: dict, boot: str, previously_failed: set[str] | None = None,
                 limit: int = SERVICE_LIMIT, patterns: list[str] | None = None,
                 cursor: str = '', progress: dict | None = None,
                 health: list[dict] | None = None) -> list[dict]:
    """Rotate visible active services and observe previously failed units for recovery."""
    previously_failed = previously_failed or set()
    records = [item for item in snapshot['rows'] if item.get('scope') == 'system' and
               isinstance(item.get('name'), str) and
               (item.get('state') in ('active', 'failed', 'activating', 'deactivating', 'reloading')
                or (item['name'] in previously_failed and item.get('state') in
                    ('inactive', 'maintenance'))) and any(
                   fnmatchcase(item['name'], pattern) for pattern in (patterns or ['*']))]
    if health is not None:
        health.extend(row('service:system:' + item['name'], 'Failed',
                          int(item['state'] == 'failed'), 'state', boot) for item in records)
    selected, next_cursor = rotate(records, lambda item: item['name'], limit, cursor)
    if progress is not None:
        progress['service'] = next_cursor
    result = []
    for item in selected:
        resource = 'service:system:' + item['name']
        result.append(row(resource, 'Failed', int(item['state'] == 'failed'), 'state', boot))
    # Native accounting is independently paged; retain each measured service in that page.
    measured = [item for item in records if numeric(item.get('cpu_percent_one_core'))
                or numeric(item.get('memory_bytes'))]
    for item in sorted(measured, key=lambda item: item['name'])[:limit]:
        resource = 'service:system:' + item['name']
        result.append(row(resource, 'CPU utilization (one core)',
                          item.get('cpu_percent_one_core'), '%', boot))
        result.append(row(resource, 'Memory', item.get('memory_bytes'), 'B', boot))
    return result


def storage_rows(snapshot: dict, boot: str, limit: int = STORAGE_LIMIT,
                 patterns: list[str] | None = None, cursor: str = '',
                 progress: dict | None = None, health: list[dict] | None = None) -> list[dict]:
    """Retain safe local capacity and RAID counters, omitting topology strings."""
    result = []
    capacities = {}
    for item in snapshot['rows']:
        resource, name, value = item['resource'], item['metric'], item.get('value')
        if resource.startswith('mount:'):
            if name in ('Capacity', 'Available') and numeric(value):
                capacities.setdefault(resource, {})[name] = value
            if name == 'Inodes used':
                result.append(row(resource, name, value, '%', boot))
        elif resource.startswith('block:') and name == 'md/degraded':
            if isinstance(value, str) and value.isascii() and value.isdecimal():
                result.append(row(resource, 'degraded', int(value), 'count', boot))
    for resource, values in capacities.items():
        total, free = values.get('Capacity'), values.get('Available')
        if total and free is not None and 0 <= free <= total:
            result.append(row(resource, 'Space used', 100*(total-free)/total, '%', boot))
    result = [item for item in result if any(fnmatchcase(item['resource'], pattern)
                                             for pattern in (patterns or ['*']))]
    if health is not None:
        health.extend(result)
    selected, next_cursor = rotate(result, series_key, limit, cursor)
    if progress is not None:
        progress['storage'] = next_cursor
    return selected


def kernel_rows(boot: str, proc: Path = Path('/proc'), sysfs: Path = Path('/sys')) -> list[dict]:
    """Collect small host event counters without accessing logs or other users' processes."""
    budget = Budget(1)
    result = []
    for line in (budget.read(proc / 'vmstat') or '').splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] == 'oom_kill':
            result.append(row('host', 'OOM kills', unsigned(fields[1]), 'counter', boot))
    for key, value in protocol_snapshot(proc, budget).items():
        if key in ('Tcp.RetransSegs', 'TcpExt.ListenDrops', 'TcpExt.ListenOverflows',
                   'Udp.InErrors'):
            result.append(row('protocols', key, value, 'counter', boot))
    for controller in entries(sysfs / 'devices/system/edac/mc', budget, 64):
        if not controller.name.startswith('mc'):
            continue
        for field in ('ce_count', 'ue_count'):
            result.append(row('edac:'+controller.name, field,
                              budget.number(controller / field), 'counter', boot))
    return result


def accelerator_rows(snapshot: dict, boot: str) -> list[dict]:
    """Retain supported numeric vendor health counters and omit arbitrary driver text."""
    result = []
    for item in snapshot['rows']:
        resource, name, value = item.get('resource'), item.get('metric'), item.get('value')
        if not isinstance(resource, str) or not isinstance(name, str):
            continue
        if (resource.startswith('nvidia:') and isinstance(value, str) and
                (item.get('unit') in ('errors', 'events', 'pages', 'rows'))):
            number = unsigned(value.strip())
            if number is not None:
                result.append(row(resource, name, number, 'counter', boot))
        elif name.startswith('ras/') and name.endswith('_err_count') and isinstance(value, str):
            for line in value.splitlines():
                key, _, count = line.partition(':')
                if key.strip() in ('ce', 'ue'):
                    result.append(row(resource, name+' '+key.strip(), unsigned(count.strip()),
                                      'counter', boot))
    return result[:128]


def exact_health_paths(rules: list[dict]) -> tuple[list[str], bool]:
    """Choose exact workload rule targets, not wildcard trees, with a fixed budget."""
    paths = set()
    for rule in rules:
        resource = rule['resource']
        if not resource.startswith('workload:/') or resource.endswith('*'):
            continue
        path = resource.removeprefix('workload:')
        if ('\x00' not in path and len(path) <= 4096 and
                (path == '/' or all(part not in ('', '.', '..') for part in path[1:].split('/')))):
            paths.add(path)
    ordered = sorted(paths)
    return ordered[:MAX_HEALTH_WORKLOADS], len(ordered) > MAX_HEALTH_WORKLOADS


def targeted_workload_health(rules: list[dict], collect, backend: Path,
                             notes: list[str]) -> list[dict]:
    """Sample exact rule targets every cycle independently of rotating history pages."""
    paths, limited = exact_health_paths(rules)
    if limited:
        notes.append('Exact workload health target limit reached (4); remaining rules use rotating observations')
    result = []
    for path in paths:
        try:
            snapshot = collect(['workloads', '--limit', '1', '--path=' + path],
                               'workloads', backend, timeout=4)
            selected = [item for item in snapshot['rows'] if item.get('path') == path]
            if selected:
                result.extend(workload_rows({'rows': selected}, 1))
            else:
                notes.append('Targeted workload health unavailable: ' + path)
        except (OSError, ValueError) as error:
            notes.append('Targeted workload health unavailable: ' + path + ' (' + type(error).__name__ + ')')
    return result


def pss_history_rows(snapshot: dict, uid: int, boot: str) -> list[dict]:
    """Keep observed PSS and coverage separate; never persist a truncated PID page as a total."""
    resource = f'uid:{uid}'
    matches = [item for item in snapshot['rows'] if item.get('resource') == resource]
    if len(matches) != 1:
        return []
    item = matches[0]
    observed = item.get('observed_processes')
    missing = item.get('unavailable_processes')
    unknown = snapshot.get('unavailable_identities')
    if any(type(value) is not int or value < 0 for value in (observed, missing, unknown)):
        return []
    coverage = (snapshot.get('coverage_incomplete') is False and snapshot.get('next_after') is None
                and missing == 0 and unknown == 0)
    result = [row(resource, 'PSS observed processes', observed, 'count', boot),
              row(resource, 'PSS unavailable processes', missing, 'count', boot),
              row(resource, 'PSS unclassified process identities', unknown, 'count', boot),
              row(resource, 'PSS complete visible scan', int(coverage), 'state', boot)]
    if coverage and observed > 0 and numeric(item.get('pss_bytes')) and item['pss_bytes'] >= 0:
        result.append(row(resource, 'Observed proportional memory', item['pss_bytes'], 'bytes', boot))
    return result


def collect_cycle(performance: dict, collect, workload_backend: Path, system_backend: Path,
                  scope: str, interval: int, config: Path | None = None,
                  vendor_health: bool = False) -> list[dict]:
    """Reuse bounded snapshot providers, report partial coverage and persist one atomic cycle."""
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    targets = {}
    retention, rules = configuration(config, targets)
    signature = hashlib.sha256(json.dumps([boot, targets], sort_keys=True).encode()).hexdigest()
    notes = [performance['warning'], 'History uses rotating pages; absent series are not zero. '
             'Health evaluates visible host, storage and service-state observations before history rotation; '
             'up to four exact workload rule targets are sampled separately; other paged observations '
             'still require consecutive samples.']
    with connection(directory_for(scope), write=True) as database:
        prior = {entry['key'].removeprefix('rotation:'): entry['value']
                 for entry in database.execute("SELECT key,value FROM metadata "
                                               "WHERE key LIKE 'rotation:%'")}
        if prior.get('signature') != signature:
            prior = {}
        previously_failed = failed_recovery_candidates(database, boot, rules)
    progress = {key: prior.get(key, '') for key in (
        'host', 'workload', 'service', 'storage', 'service-accounting', 'journal', 'runtime',
        'pss-observed', BASELINE_KEY)}
    progress['signature'] = signature
    health = targeted_workload_health(rules, collect, workload_backend, notes)
    host = host_rows(performance, boot, targets['host_limit'], targets['devices'],
                     prior.get('host', ''), progress, health)
    workloads = []
    services = []
    storage = []
    restarts = []
    # Reserve the maximum event and link series before choosing the rotating cgroup page.
    reserved = (2 + 133 + 128 + targets['service_limit'] * 4 + targets['storage_limit'] +
                targets['host_limit'] + (128 if vendor_health else 0) +
                (MAX_RUNTIME_SERIES if targets['runtime_history'] else 0) +
                (MAX_PSS_HISTORY_SERIES if targets['pss_history_uid'] is not None else 0))
    workload_limit = min(targets['workload_limit'],
                         max(1, (MAX_SERIES - reserved) // (len(WORKLOAD_METRICS) + 6)))
    workload_args = ['workloads', '--limit', str(workload_limit),
                     '--path', targets['workload_path']]
    if prior.get('workload'):
        workload_args.append('--after=' + prior['workload'])
    for arguments, kind, backend in (
            (workload_args, 'workloads', workload_backend),
            (['services', 'system', prior.get('service-accounting', ''),
              str(targets['service_limit'])], 'services', None),
            (['storage', '--limit', '4096'], 'storage', system_backend)):
        try:
            if backend is None:
                result = collect(arguments, kind, timeout=20)
            else:
                result = collect(arguments, kind, backend, timeout=20)
            if result['warning']:
                notes.append(kind + ': ' + result['warning'])
            if kind == 'workloads':
                workloads = workload_rows(result, workload_limit)
                progress['workload'] = result.get('next_after') or ''
                notes.append(f"Workload page: {len(result['rows'])} observed")
            elif kind == 'services':
                services = service_rows(result, boot, previously_failed, targets['service_limit'],
                                        targets['services'], prior.get('service', ''), progress, health)
                names = [item['resource'].removeprefix('service:system:') for item in services
                         if item['metric'] == 'Failed']
                restart_budget = Budget(3)
                restarts = restart_observations(names, boot, restart_budget)
                notes.extend(sorted(restart_budget.warnings))
                if isinstance(result.get('accounting_cursor'), str):
                    progress['service-accounting'] = result['accounting_cursor']
            else:
                storage = storage_rows(result, boot, targets['storage_limit'],
                                       targets['devices'], prior.get('storage', ''), progress, health)
        except (OSError, ValueError) as error:
            notes.append(f'{kind} unavailable: {type(error).__name__}')
    # Prioritize service failure and OOM signals over optional workload series at the cap.
    essential = [item for item in workloads if item['metric'] == 'OOM kills']
    remaining = [item for item in workloads if item['metric'] != 'OOM kills']
    vendor = []
    if vendor_health:
        try:
            result = collect(['accelerators', '--vendor'], 'accelerators', system_backend,
                             timeout=20)
            vendor = accelerator_rows(result, boot)
            if result['warning']:
                notes.append('accelerators: ' + result['warning'])
        except (OSError, ValueError) as error:
            notes.append('Accelerator health unavailable: ' + type(error).__name__)
    link_budget = Budget(1)
    links = [item for item in link_observations(Path('/sys'), link_budget, boot)
             if any(fnmatchcase(item['resource'], pattern) for pattern in targets['devices'])]
    notes.extend(sorted(link_budget.warnings))
    journal = []
    if targets['kernel_events']:
        journal, progress['journal'], warning = collect_journal(prior.get('journal', ''), boot,
                                                               Budget(3))
        notes.append(warning)
    # Keep the collector heartbeat ahead of the bounded optional series.
    uptime = Budget(1).read(Path('/proc/uptime'), 128)
    heartbeat = [row('monitor', 'Collector heartbeat', 1, 'state', boot)]
    if uptime:
        try:
            heartbeat.append(row('monitor', 'Host uptime', float(uptime.split()[0]), 's', boot))
        except (ValueError, IndexError):
            pass
    runtime_snapshot = None
    if targets['runtime_history']:
        arguments = ['containers', '--vendor', '--runtime=' + targets['runtime_adapter'],
                     '--limit', str(targets['runtime_limit'])]
        if prior.get('runtime'):
            arguments.append('--after=' + prior['runtime'])
        try:
            runtime_snapshot = collect(arguments, 'containers', system_backend, timeout=20)
            progress['runtime'] = runtime_snapshot.get('next_after') or ''
            notes.append(runtime_snapshot['warning'])
        except (OSError, ValueError) as error:
            notes.append('Runtime history unavailable: ' + type(error).__name__)
    observed = performance['observed_realtime_us']//1_000_000
    pss = []
    uid = targets['pss_history_uid']
    last_pss = int(prior.get('pss-observed') or 0)
    if uid is not None and (observed < last_pss or observed - last_pss >= targets['pss_history_interval']):
        progress['pss-observed'] = str(observed)
        try:
            snapshot = collect(['proportional-memory', '--pss-uid', str(uid),
                                '--scan-limit', str(targets['pss_history_scan_limit'])],
                               'proportional-memory', system_backend, timeout=10)
            pss = pss_history_rows(snapshot, uid, boot)
            notes.append('PSS history: ' + snapshot['warning'])
            if not any(item['metric'] == 'Observed proportional memory' for item in pss):
                notes.append('PSS history incomplete or unavailable; no memory total retained')
        except (OSError, ValueError) as error:
            notes.append('PSS history unavailable: ' + type(error).__name__)
    rows = (heartbeat + pss + kernel_rows(boot) + essential + restarts + links + services +
            storage + vendor + host)
    token = f"{boot}:{performance['monotonic_us']}"
    with connection(directory_for(scope), write=True) as database:
        if runtime_snapshot is not None:
            # Use the cycle timestamp consistently; never join different execution lifetimes.
            runtime_rows = runtime_series(runtime_snapshot, boot, database, observed, progress)
            rows.extend(runtime_rows)
        rows.extend(remaining)
        events = record(database, rows, observed, token, retention,
                        '; '.join(filter(None, notes)), rules, interval, progress, journal, boot,
                        health_rows=health)
    for event in events:
        # In service mode stdout is the journal; never emit arbitrary command lines.
        print('Processes health: ' + json.dumps(event, ensure_ascii=True),
              file=sys.stderr, flush=True)
    return events
