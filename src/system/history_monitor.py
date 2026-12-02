"""Translate shared snapshots into a bounded, private host-history collection cycle."""

from collections import Counter
from fnmatch import fnmatchcase
import hashlib
import json
import os
import re
from pathlib import Path
import sys

from health import configuration, continuity_window, matches, perf_history_target, workload_boot
from health_events import collect_journal, link_observations, restart_observations
from measurement_catalog import CUMULATIVE_COUNTER, GAUGE, RATE, measurement_kind
from observations import Budget, entries, unsigned
from performance import protocol_snapshot
from runtime_history import BASELINE_KEY, MAX_RUNTIME_SERIES, runtime_series
from system_history import MAX_SERIES, connection, directory_for, numeric, record

WORKLOAD_LIMIT = 48
MAX_HEALTH_WORKLOADS = 4
MAX_PSS_HISTORY_SERIES = 5
MAX_PERF_HISTORY_SERIES = 10
MAX_ACCELERATOR_HISTORY_SERIES = 128
MAX_WORKLOAD_IP_SERIES = 4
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
    """Build one bounded history series without retaining command lines."""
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
        if (resource.startswith('nvidia:') and type(value) in (str, int) and
                (item.get('unit') in ('errors', 'events', 'pages', 'rows'))):
            number = unsigned(str(value).strip())
            if number is not None:
                if ':nvlink:' in resource:
                    identity = item.get('device_identity')
                    if (isinstance(identity, str) and re.fullmatch(r'[0-9a-f]{64}', identity)
                            and item.get('unit') == 'events'):
                        result.append(row(resource, name, number, 'events', boot + ':' + identity))
                else:
                    result.append(row(resource, name, number, 'counter', boot))
        elif name.startswith('ras/') and name.endswith('_err_count') and isinstance(value, str):
            for line in value.splitlines():
                key, _, count = line.partition(':')
                if key.strip() in ('ce', 'ue'):
                    result.append(row(resource, name+' '+key.strip(), unsigned(count.strip()),
                                      'counter', boot))
    return result[:128]


def accelerator_history_rows(snapshot: dict, boot: str, cursor: str,
                             progress: dict, notes: list[str]) -> list[dict]:
    """Retain classified numeric accelerator measurements with verified device identities."""
    result = []
    for item in snapshot['rows']:
        resource, name, unit = (item.get(key) for key in ('resource', 'metric', 'unit'))
        identity, value = item.get('device_identity'), item.get('value')
        if (not all(isinstance(part, str) for part in (resource, name, unit, identity)) or
                not re.fullmatch(r'[0-9a-f]{64}', identity) or not numeric(value) or value < 0 or
                not (resource.startswith('accel:') or
                     resource.startswith('nvidia:') and ':nvlink:' in resource)):
            continue
        if measurement_kind(resource, name, unit) in (GAUGE, RATE, CUMULATIVE_COUNTER):
            result.append(row(resource, name, value, unit, boot + ':' + identity))
    selected, progress['accelerator-cursor'] = rotate(
        result, series_key, MAX_ACCELERATOR_HISTORY_SERIES, cursor)
    if len(result) > MAX_ACCELERATOR_HISTORY_SERIES:
        notes.append('Accelerator history rotates numeric series; coverage is partial')
    if not selected:
        notes.append('No identity-validated numeric accelerator history observations')
    return selected


def exact_health_targets(rules: list[dict]) -> list[str]:
    """Return validated exact workload targets, excluding wildcard rules."""
    paths = set()
    for rule in rules:
        resource = rule['resource']
        if not resource.startswith('workload:/') or resource.endswith('*'):
            continue
        path = resource.removeprefix('workload:')
        if ('\x00' not in path and len(path) <= 4096 and
                (path == '/' or all(part not in ('', '.', '..') for part in path[1:].split('/')))):
            paths.add(path)
    return sorted(paths)


def exact_health_paths(rules: list[dict], cursor: str = '') -> tuple[list[str], bool]:
    """Choose a circular page of exact workload targets after the persisted path."""
    ordered = exact_health_targets(rules)
    if len(ordered) <= MAX_HEALTH_WORKLOADS:
        return ordered, False
    # Wrap within the page so every cycle can use the full bounded budget.
    tail = [path for path in ordered if path > cursor]
    head = [path for path in ordered if path <= cursor]
    return (tail + head)[:MAX_HEALTH_WORKLOADS], True


def sustained_deadlines(database, rules: list[dict], boot: str, observed: int,
                        interval: int, notes: list[str] | None = None
                        ) -> dict[str, tuple[int, bool]]:
    """Find the earliest continuity deadline for each current pending or active target.

    Ignore obsolete configurations, other boots and stale pending episodes.
    Active incidents still need recovery observations even after a missed deadline.
    """
    fingerprint = hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()
    saved = database.execute("SELECT value FROM metadata WHERE key='health_rules'").fetchone()
    if saved is None or saved[0] != fingerprint:
        return {}
    paths = set(exact_health_targets(rules))
    applicable = {rule['id']: rule for rule in rules if not rule.get('counter') and
                  rule.get('seconds', 0) > 0 and
                  rule['resource'].removeprefix('workload:') in paths}
    deadlines = {}
    missed = set()
    for state in database.execute('SELECT rule,resource,identity,since,observed,active '
                                  "FROM alert_state WHERE resource LIKE 'workload:/%'"):
        rule = applicable.get(state['rule'])
        if (rule is None or rule['resource'] != state['resource'] or
                workload_boot(state['identity']) != boot or state['observed'] > observed or
                (not state['active'] and state['since'] is None)):
            continue
        deadline = state['observed'] + continuity_window(interval)
        path = state['resource'].removeprefix('workload:')
        if deadline < observed:
            missed.add(path)
            if not state['active']:
                continue
        candidate = (deadline, bool(state['active']))
        previous = deadlines.get(path)
        if previous is None or (candidate[0], not candidate[1]) < (previous[0], not previous[1]):
            deadlines[path] = candidate
    if missed and notes is not None:
        notes.append(f'Dedicated workload health continuity deadline missed for '
                     f'{len(missed)} pending or active targets; no unobserved recovery '
                     'or sustained condition is inferred')
    return deadlines


def schedule_health_targets(rules: list[dict], cursor: str, notes: list[str],
                            observed: int, interval: int, deadlines: dict,
                            attempts: dict, revisit: int) -> tuple[list[str], str]:
    """Reserve fair discovery while prioritizing impending sustained-rule deadlines."""
    ordered = exact_health_targets(rules)
    sustained = {rule['resource'].removeprefix('workload:') for rule in rules
                 if rule.get('seconds', 0) > 0 and not rule.get('counter')}
    window = continuity_window(interval)
    if sustained.intersection(ordered) and ((len(ordered) + MAX_HEALTH_WORKLOADS - 1) //
                                          MAX_HEALTH_WORKLOADS) * revisit > window:
        notes.append('Dedicated workload health schedule cannot guarantee consecutive '
                     f'observations: {len(ordered)} exact targets, {MAX_HEALTH_WORKLOADS} '
                     f'per cycle, {revisit}s estimated revisit cycle, {window}s continuity '
                     'window; sustained conditions require observed continuity')
    if len(ordered) <= MAX_HEALTH_WORKLOADS:
        return ordered, ''
    circular = [path for path in ordered if path > cursor] + [
        path for path in ordered if path <= cursor]
    rank = {path: index for index, path in enumerate(circular)}
    urgent = [path for path in circular if path in deadlines and
              deadlines[path][0] <= observed + revisit]
    # An unavailable target may retain its old active deadline. Put repeated failed
    # attempts behind targets not yet attempted since their latest observation.
    urgent.sort(key=lambda path: (attempts.get(path, 0) > deadlines[path][0] - window,
                                  deadlines[path][0], not deadlines[path][1], rank[path]))
    prioritized = urgent[:MAX_HEALTH_WORKLOADS - 1]
    fair = [path for path in circular if path not in prioritized][
        :MAX_HEALTH_WORKLOADS - len(prioritized)]
    selected = prioritized + fair
    if any(path not in selected for path in urgent):
        notes.append('Dedicated workload health deadline at risk: '
                     f'{sum(path not in selected for path in urgent)} pending or active '
                     'targets could not be scheduled; continuity is not assumed')
    return selected, fair[-1]


def targeted_workload_health(rules: list[dict], collect, backend: Path,
                             notes: list[str], cursor: str = '',
                             progress: dict | None = None, *, observed: int = 0,
                             interval: int = 30, deadlines: dict | None = None,
                             attempts: dict | None = None, revisit: int | None = None
                             ) -> list[dict]:
    """Sample a bounded deadline-aware page and persist attempt/fairness state."""
    exact = set(exact_health_targets(rules))
    attempts = {path: stamp for path, stamp in (attempts or {}).items()
                if path in exact and type(stamp) is int and
                0 <= stamp <= observed}
    paths, next_cursor = schedule_health_targets(rules, cursor, notes, observed, interval,
                                                 deadlines or {}, attempts, revisit or interval)
    if len(exact) > MAX_HEALTH_WORKLOADS:
        notes.append(f'Exact workload health target limit reached ({MAX_HEALTH_WORKLOADS}); '
                     'deadline-aware scheduling retains a fair discovery slot')
    if progress is not None:
        progress['health-workload'] = next_cursor
        for path in paths:
            attempts[path] = observed
        progress['health-attempts'] = json.dumps(attempts, sort_keys=True)
    result = []
    for path in paths:
        try:
            snapshot = collect(['workloads', '--limit', '1', '--path=' + path],
                               'workloads', backend, timeout=4)
            selected = [item for item in snapshot['rows'] if item.get('path') == path]
            if selected:
                measurements = workload_rows({'rows': selected}, 1)
                result.extend(measurements)
                expected = {rule['metric'] for rule in rules
                            if rule['resource'] == 'workload:' + path}
                available = {item['metric'] for item in measurements
                             if numeric(item['value'])}
                if expected - available:
                    notes.append('Targeted workload health metrics unavailable: ' + path)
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


def perf_history_rows(snapshot: dict, boot: str, resource: str = 'host') -> list[dict]:
    """Keep explicit one-second samples and coverage, not continuous event totals."""
    result = []
    allowed = {'cycles', 'instructions', 'cache-references', 'cache-misses'}
    candidates = [item for item in snapshot['rows'] if item.get('resource') == resource]
    identity = boot
    if resource != 'host':
        identities = {item.get('target_identity') for item in candidates
                      if isinstance(item.get('target_identity'), str)}
        if (len(identities) != 1 or not candidates or
                any(item.get('target_identity') not in identities for item in candidates)):
            return []
        evidence = next(iter(identities))
        if not re.fullmatch(r'[0-9a-f]{64}', evidence):
            return []
        identity = boot + ':' + evidence
    series = 'hardware:' + resource
    names = Counter(item['metric'] for item in candidates if isinstance(item.get('metric'), str))
    for item in candidates:
        name = item.get('metric')
        if (not isinstance(name, str) or names[name] != 1 or
                not numeric(item.get('value')) or item['value'] < 0):
            continue
        if name in allowed and item.get('unit') == 'events':
            coverage = item.get('coverage_percent')
            if not numeric(coverage) or not 0 < coverage <= 100:
                continue
            result.append(row(series, name + ' running coverage', coverage, '%', identity))
            if coverage == 100:
                result.append(row(series, name + ' (one-second sample)',
                                  item['value'], 'events', identity))
        elif (name, item.get('unit')) in (('Instructions per cycle', 'ratio'),
                                         ('Cache miss percentage', '%')):
            result.append(row(series, name, item['value'], item['unit'], identity))
    return result[:MAX_PERF_HISTORY_SERIES]


def workload_ip_history_rows(snapshot: dict, path: str, boot: str,
                             baselines: dict, max_gap: int) -> list[dict]:
    """Retain unit IP counters and rates only across verified cgroup/invocation lifetimes."""
    selected = [item for item in snapshot['rows'] if item.get('path') == path]
    if len(selected) != 1:
        baselines.pop(path, None)
        return []
    item = selected[0]
    group = item.get('identity')
    invocation = item.get('unit_ip_invocation')
    stamp = item.get('unit_ip_monotonic_us')
    if (not isinstance(group, str) or not group.startswith(boot + ':') or
            not isinstance(invocation, str) or not re.fullmatch(r'[0-9a-f]{32}', invocation)
            or invocation == '0' * 32 or type(stamp) is not int or stamp <= 0):
        baselines.pop(path, None)
        return []
    identity = group + ':' + invocation
    previous = baselines.get(path, {})
    current = {'identity': identity, 'stamp': stamp}
    elapsed = (stamp - previous.get('stamp', stamp)) / 1e6
    resource = 'workload-ip:' + path
    result = []
    for field, label in (('unit_ip_ingress_bytes', 'Received'),
                         ('unit_ip_egress_bytes', 'Sent')):
        value = item.get(field)
        if type(value) is not int or not 0 <= value < 2**64 - 1:
            continue
        current[field] = value
        result.append(row(resource, label + ' IP bytes', value, 'counter', identity))
        old = previous.get(field)
        if (previous.get('identity') == identity and 0 < elapsed <= max_gap and
                type(old) is int and 0 <= old <= value):
            result.append(row(resource, label + ' IP rate', (value - old) / elapsed,
                              'B/s', identity))
    baselines[path] = current
    return result


def collect_workload_ip(targets: dict, prior: dict, progress: dict, observed: int,
                        boot: str, collect, backend: Path, notes: list[str]) -> list[dict]:
    """Rotate one optional exact unit IP query per configured collection interval."""
    paths = targets['workload_ip_history_paths']
    last = int(prior.get('ip-observed') or 0)
    cadence = targets['workload_ip_history_interval']
    if not paths or (observed >= last and observed - last < cadence):
        return []
    cursor = int(prior.get('ip-cursor') or 0) % len(paths)
    path = paths[cursor]
    progress['ip-observed'] = str(observed)
    progress['ip-cursor'] = str((cursor + 1) % len(paths))
    baselines = json.loads(prior.get('ip-baselines') or '{}')
    baselines = {key: value for key, value in baselines.items() if key in paths}
    result = []
    arguments = ['workloads', '--path=' + path, '--limit', '1', '--unit-ip']
    uid = os.getuid()
    if path.startswith(f'/user.slice/user-{uid}.slice/user@{uid}.service/'):
        arguments.append('--user')
    try:
        snapshot = collect(arguments, 'workloads', backend, timeout=8)
        result = workload_ip_history_rows(snapshot, path, boot, baselines,
                                          min(3600, cadence * len(paths) * 3))
        if not result:
            notes.append('Exact workload IP history unavailable: ' + path)
    except (OSError, ValueError) as error:
        baselines.pop(path, None)
        notes.append('Exact workload IP history unavailable: ' + type(error).__name__)
    progress['ip-baselines'] = json.dumps(baselines, sort_keys=True)
    return result


def collect_cycle(performance: dict, collect, workload_backend: Path, system_backend: Path,
                  scope: str, interval: int, config: Path | None = None,
                  vendor_health: bool = False) -> list[dict]:
    """Reuse bounded snapshot providers, report partial coverage and persist one atomic cycle."""
    boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    observed = performance['observed_realtime_us']//1_000_000
    targets = {}
    retention, rules = configuration(config, targets)
    signature = hashlib.sha256(json.dumps([boot, targets], sort_keys=True).encode()).hexdigest()
    notes = [performance['warning'], 'History uses rotating pages; absent series are not zero. '
             'Health evaluates visible host, storage and service-state observations before history rotation; '
             'up to four exact workload rule targets use deadline-aware scheduling; paged observations '
             'still require consecutive samples.']
    with connection(directory_for(scope), write=True) as database:
        prior = {entry['key'].removeprefix('rotation:'): entry['value']
                 for entry in database.execute("SELECT key,value FROM metadata "
                                               "WHERE key LIKE 'rotation:%'")}
        if prior.get('signature') != signature:
            prior = {}
        previously_failed = failed_recovery_candidates(database, boot, rules)
        deadlines = sustained_deadlines(database, rules, boot, observed, interval, notes)
        last_observed = database.execute(
            "SELECT value FROM metadata WHERE key='last_observed'").fetchone()
        revisit = max(interval, observed - int(last_observed[0])) if last_observed else interval
    progress = {key: prior.get(key, '') for key in (
        'host', 'workload', 'service', 'storage', 'service-accounting', 'journal', 'runtime',
        'pss-observed', 'pss-cursor', 'perf-observed', 'perf-cursor', 'ip-observed', 'ip-cursor',
        'ip-baselines', 'health-workload', 'health-attempts', 'accelerator-observed',
        'accelerator-cursor', BASELINE_KEY)}
    progress['signature'] = signature
    health = targeted_workload_health(rules, collect, workload_backend, notes,
                                      prior.get('health-workload', ''), progress,
                                      observed=observed, interval=interval, deadlines=deadlines,
                                      attempts=json.loads(prior.get('health-attempts') or '{}'),
                                      revisit=revisit)
    host = host_rows(performance, boot, targets['host_limit'], targets['devices'],
                     prior.get('host', ''), progress, health)
    workloads = []
    services = []
    storage = []
    restarts = []
    uids = targets['pss_history_uids'] or ([] if targets['pss_history_uid'] is None else
                                          [targets['pss_history_uid']])
    # Reserve the maximum event and link series before choosing the rotating cgroup page.
    reserved = (2 + 133 + 128 + targets['service_limit'] * 4 + targets['storage_limit'] +
                targets['host_limit'] + (128 if vendor_health else 0) +
                (MAX_RUNTIME_SERIES if targets['runtime_history'] else 0) +
                (MAX_PSS_HISTORY_SERIES if uids else 0) +
                (MAX_PERF_HISTORY_SERIES if targets['perf_history'] else 0) +
                (MAX_ACCELERATOR_HISTORY_SERIES if targets['accelerator_history'] else 0) +
                (MAX_WORKLOAD_IP_SERIES if targets['workload_ip_history_paths'] else 0))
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
    accelerator_history = []
    last_accelerator = int(prior.get('accelerator-observed') or 0)
    accelerator_due = targets['accelerator_history'] and (
        observed < last_accelerator or
        observed - last_accelerator >= targets['accelerator_history_interval'])
    if vendor_health or accelerator_due:
        if accelerator_due:
            progress['accelerator-observed'] = str(observed)
        try:
            arguments = ['accelerators', '--limit', '4096']
            if vendor_health or targets['accelerator_history_vendor']:
                arguments.append('--vendor')
            result = collect(arguments, 'accelerators', system_backend, timeout=20)
            if vendor_health:
                vendor = accelerator_rows(result, boot)
            if accelerator_due:
                accelerator_history = accelerator_history_rows(
                    result, boot, prior.get('accelerator-cursor', ''), progress, notes)
            if result['warning']:
                notes.append('accelerators: ' + result['warning'])
        except (OSError, ValueError) as error:
            notes.append('Accelerator observations unavailable: ' + type(error).__name__)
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
    pss = []
    uid = None
    if uids:
        cursor = int(prior.get('pss-cursor') or 0) % len(uids)
        uid = uids[cursor]
    last_pss = int(prior.get('pss-observed') or 0)
    if uid is not None and (observed < last_pss or observed - last_pss >= targets['pss_history_interval']):
        progress['pss-observed'] = str(observed)
        progress['pss-cursor'] = str((cursor + 1) % len(uids))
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
    perf = []
    last_perf = int(prior.get('perf-observed') or 0)
    if targets['perf_history'] and (observed < last_perf or
            observed - last_perf >= targets['perf_history_interval']):
        progress['perf-observed'] = str(observed)
        selections = targets['perf_history_targets']
        cursor = int(prior.get('perf-cursor') or 0) % len(selections)
        progress['perf-cursor'] = str((cursor + 1) % len(selections))
        selection = selections[cursor]
        resource, arguments = perf_history_target(selection)
        if selection['kind'] == 'pid' and selection['boot_id'] != boot:
            notes.append('Hardware history unavailable for ' + resource +
                         ': configured process belongs to another boot')
        else:
            try:
                snapshot = collect(['hardware-counters', *arguments], 'hardware-counters',
                                   system_backend, timeout=6)
                perf = perf_history_rows(snapshot, boot, resource)
                notes.append('Hardware history: ' + snapshot['warning'])
                if not perf:
                    notes.append('Hardware history target unavailable or identity unverified: ' + resource)
            except (OSError, ValueError) as error:
                notes.append('Hardware history unavailable for ' + resource + ': ' + type(error).__name__)
        if len(selections) > 1:
            notes.append('Hardware history rotates one target per due cycle')
    ip = collect_workload_ip(targets, prior, progress, observed, boot, collect,
                             workload_backend, notes)
    rows = (heartbeat + pss + perf + ip + accelerator_history + kernel_rows(boot) + essential + restarts + links + services +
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
