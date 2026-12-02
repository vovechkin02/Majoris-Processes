"""Configurable health rules with persistent hysteresis, coverage and counter events."""

import json
from pathlib import Path
import re
import sqlite3

from advanced_accounting import valid_perf_group
from system_history import TIERS, numeric

MAX_RULES = 64
MAX_ALERT_STATES = 8192
DEFAULT_RULES = [
    {'id': 'cpu-busy', 'resource': 'cpu', 'metric': 'Utilization', 'above': 90,
     'recover': 80, 'seconds': 120},
    {'id': 'memory-used', 'resource': 'memory', 'metric': 'Utilization', 'above': 95,
     'recover': 90, 'seconds': 60},
    {'id': 'memory-pressure', 'resource': 'pressure:memory', 'metric': 'Full stall',
     'above': 10, 'recover': 5, 'seconds': 60},
    {'id': 'swap-used', 'resource': 'swap', 'metric': 'Utilization', 'above': 95,
     'recover': 90, 'seconds': 60},
    {'id': 'disk-latency', 'resource': 'disk:*', 'metric': 'Average read/write completion',
     'above': 100, 'recover': 50, 'seconds': 120},
    {'id': 'filesystem-full', 'resource': 'mount:*', 'metric': 'Space used', 'above': 95,
     'recover': 90, 'seconds': 60},
    {'id': 'inode-full', 'resource': 'mount:*', 'metric': 'Inodes used', 'above': 95,
     'recover': 90, 'seconds': 60},
    {'id': 'raid-degraded', 'resource': 'block:*', 'metric': 'degraded', 'above': 1,
     'recover': 0, 'seconds': 0},
    {'id': 'service-failed', 'resource': 'service:*', 'metric': 'Failed', 'above': 1,
     'recover': 0, 'seconds': 0},
    {'id': 'gpu-hot', 'resource': 'gpu:*', 'metric': 'Temperature', 'above': 90,
     'recover': 80, 'seconds': 60},
    {'id': 'nvml-hot', 'resource': 'nvml:*', 'metric': 'Temperature', 'above': 90,
     'recover': 80, 'seconds': 60},
    {'id': 'gpu-memory', 'resource': 'gpu:*', 'metric': 'Memory utilization', 'above': 95,
     'recover': 90, 'seconds': 60},
    {'id': 'service-restarts', 'resource': 'service:*', 'metric': 'Automatic restarts',
     'counter': True},
    {'id': 'network-link', 'resource': 'network:*', 'metric': 'Carrier unavailable',
     'above': 1, 'recover': 0, 'seconds': 60},
    {'id': 'host-oom', 'resource': 'host', 'metric': 'OOM kills', 'counter': True},
    {'id': 'edac-uncorrected', 'resource': 'edac:*', 'metric': 'ue_count', 'counter': True},
    {'id': 'edac-corrected', 'resource': 'edac:*', 'metric': 'ce_count', 'counter': True},
    {'id': 'gpu-ecc', 'resource': 'nvidia:*', 'metric': 'Volatile double-bit ECC errors',
     'counter': True},
    {'id': 'gpu-sram', 'resource': 'nvidia:*', 'metric': 'Volatile SRAM uncorrectable errors',
     'counter': True},
    {'id': 'listen-drops', 'resource': 'protocols', 'metric': 'TcpExt.ListenDrops',
     'counter': True},
    {'id': 'oom', 'resource': 'workload:*', 'metric': 'OOM kills', 'counter': True},
    {'id': 'network-rx-errors', 'resource': 'network:*', 'metric': 'Receive errors',
     'above': 10, 'recover': 1, 'seconds': 60},
    {'id': 'network-tx-errors', 'resource': 'network:*', 'metric': 'Send errors',
     'above': 10, 'recover': 1, 'seconds': 60},
    {'id': 'thermal-hot', 'resource': 'thermal:*', 'metric': 'Temperature',
     'above': 95, 'recover': 85, 'seconds': 60},
    {'id': 'nvml-memory', 'resource': 'nvml:*', 'metric': 'Memory utilization',
     'above': 95, 'recover': 90, 'seconds': 60},
    {'id': 'memory-errors', 'resource': 'memory-module:*', 'metric': 'Uncorrected errors',
     'counter': True},
    {'id': 'throttle', 'resource': 'cpu*', 'metric': 'Core thermal throttle events',
     'counter': True},
]


def perf_history_target(target: object) -> tuple[str, list[str]]:
    """Validate one explicit retained counter target and construct fixed backend options."""
    if not isinstance(target, dict):
        raise ValueError('Invalid hardware history target')
    if target == {'kind': 'host'}:
        return 'host', []
    kind = target.get('kind')
    if kind == 'cpu' and set(target) == {'kind', 'cpu'}:
        cpu = target['cpu']
        if type(cpu) is int and 0 <= cpu <= 1048575:
            return f'cpu:{cpu}', ['--perf-cpu', str(cpu)]
    if kind == 'pid' and set(target) == {'kind', 'pid', 'start_ticks', 'boot_id'}:
        pid, ticks, boot = target['pid'], target['start_ticks'], target['boot_id']
        if (isinstance(boot, str) and
                re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', boot) and
                type(pid) is int and 0 < pid < 2**31 and isinstance(ticks, str) and
                ticks.isascii() and ticks.isdecimal() and len(ticks) <= 20 and
                0 < int(ticks) < 2**64 and str(int(ticks)) == ticks):
            return f'pid:{pid}:{ticks}', ['--perf-pid', str(pid), '--perf-start-ticks', ticks]
    if kind == 'cgroup' and set(target) == {'kind', 'path'}:
        path = target['path']
        if valid_perf_group(path) and len(path) <= 900:
            return 'workload:' + path, ['--perf-cgroup', path]
    raise ValueError('Invalid hardware history target')


def collection_settings(values: object) -> dict:
    """Validate bounded history targets and budgets; glob filters affect history only."""
    defaults = {'workload_path': '/', 'workload_limit': 48, 'service_limit': 128,
                'host_limit': 480, 'storage_limit': 128, 'services': ['*'],
                'devices': ['*'], 'kernel_events': False, 'runtime_history': False,
                'runtime_adapter': 'docker', 'runtime_limit': 8,
                'pss_history_uid': None, 'pss_history_interval': 300,
                'pss_history_scan_limit': 1024, 'pss_history_uids': [],
                'perf_history': False, 'perf_history_interval': 300,
                'perf_history_targets': [{'kind': 'host'}],
                'accelerator_history': False, 'accelerator_history_vendor': False,
                'accelerator_history_interval': 300,
                'workload_ip_history_paths': [], 'workload_ip_history_interval': 60}
    if not isinstance(values, dict) or set(values) - set(defaults):
        raise ValueError('Invalid collection configuration')
    result = {**defaults, **values}
    for key in ('workload_limit', 'service_limit', 'host_limit', 'storage_limit', 'runtime_limit'):
        if type(result[key]) is not int or not 1 <= result[key] <= defaults[key]:
            raise ValueError('Invalid collection budget: ' + key)
    if type(result['runtime_history']) is not bool or result['runtime_adapter'] not in (
            'docker', 'docker-rootless', 'podman', 'libvirt-system', 'libvirt-session',
            'nspawn', 'containerd'):
        raise ValueError('Invalid runtime history configuration')
    uid = result['pss_history_uid']
    if uid is not None and (type(uid) is not int or not 0 <= uid < 2**32 - 1):
        raise ValueError('Invalid PSS history UID')
    uids = result['pss_history_uids']
    if (not isinstance(uids, list) or len(uids) > 16 or
            any(type(item) is not int or not 0 <= item < 2**32 - 1 for item in uids) or
            len(set(uids)) != len(uids) or (uids and uid is not None)):
        raise ValueError('Specify up to 16 distinct PSS history UIDs or one legacy UID')
    paths = result['workload_ip_history_paths']
    if (not isinstance(paths, list) or len(paths) > 16 or
            any(not isinstance(path, str) or len(path) > 1000 or not path.startswith('/')
                or any(part in ('', '.', '..') for part in path.split('/')[1:])
                or '\x00' in path or not path.endswith(('.service', '.scope', '.slice'))
                for path in paths) or len(set(paths)) != len(paths)):
        raise ValueError('Specify up to 16 distinct exact systemd unit cgroup paths')
    if type(result['perf_history']) is not bool:
        raise ValueError('Invalid hardware history opt-in')
    perf_targets = result['perf_history_targets']
    if not isinstance(perf_targets, list) or not 1 <= len(perf_targets) <= 16:
        raise ValueError('Specify one to sixteen hardware history targets')
    resources = [perf_history_target(target)[0] for target in perf_targets]
    if len(set(resources)) != len(resources):
        raise ValueError('Hardware history targets must be distinct')
    if (type(result['accelerator_history']) is not bool or
            type(result['accelerator_history_vendor']) is not bool):
        raise ValueError('Invalid accelerator history opt-in')
    for key, minimum, maximum in (('accelerator_history_interval', 60, 3600),
                                  ('perf_history_interval', 60, 3600),
                                  ('workload_ip_history_interval', 30, 3600),
                                  ('pss_history_interval', 30, 3600),
                                  ('pss_history_scan_limit', 1, 4096)):
        if type(result[key]) is not int or not minimum <= result[key] <= maximum:
            raise ValueError('Invalid PSS history budget: ' + key)
    if type(result['kernel_events']) is not bool:
        raise ValueError('Invalid kernel event collection setting')
    path = result['workload_path']
    if (not isinstance(path, str) or not path.startswith('/') or len(path) > 4096 or
            '\x00' in path or (path != '/' and any(part in ('', '.', '..')
                                                 for part in path.split('/')[1:]))):
        raise ValueError('Invalid workload target path')
    for key in ('services', 'devices'):
        patterns = result[key]
        if (not isinstance(patterns, list) or not 1 <= len(patterns) <= 32 or
                any(not isinstance(pattern, str) or not 1 <= len(pattern) <= 256
                    or '\x00' in pattern for pattern in patterns)):
            raise ValueError('Invalid collection target patterns: ' + key)
    return result


def configuration(path: Path | None, collection: dict | None = None
                  ) -> tuple[dict[int, int], list[dict]]:
    """Load bounded administrator settings, validating all rules before use."""
    if path is None or not path.exists():
        if collection is not None:
            collection.update(collection_settings({}))
        return dict(TIERS), [dict(rule) for rule in DEFAULT_RULES]
    with path.open('rb') as stream:
        data = stream.read(65537)
    if len(data) > 65536:
        raise ValueError('Health configuration is too large')
    return validate_configuration(json.loads(data), collection)


def validate_configuration(config: object, collection: dict | None = None
                           ) -> tuple[dict[int, int], list[dict]]:
    """Validate an entire configuration before applying or saving any values."""
    if not isinstance(config, dict) or set(config) - {'retention_seconds', 'rules', 'collection'}:
        raise ValueError('Invalid health configuration')
    targets = collection_settings(config.get('collection', {}))
    if collection is not None:
        collection.update(targets)
    retention = dict(TIERS)
    periods = config.get('retention_seconds', {})
    if not isinstance(periods, dict):
        raise ValueError('Invalid retention configuration')
    for key, value in periods.items():
        if key not in map(str, TIERS) or type(value) is not int or not int(key) <= value <= 366*86400:
            raise ValueError('Invalid retention period')
        retention[int(key)] = value
    rules = config.get('rules', DEFAULT_RULES)
    if not isinstance(rules, list) or len(rules) > MAX_RULES:
        raise ValueError('Invalid health rules')
    seen = set()
    for rule in rules:
        if not isinstance(rule, dict) or not all(
                isinstance(rule.get(key), str) and 0 < len(rule[key]) <= 128
                for key in ('id', 'resource', 'metric')) or rule['id'] in seen:
            raise ValueError('Invalid or duplicate health rule')
        seen.add(rule['id'])
        if rule.get('counter') is True:
            if set(rule) != {'id', 'resource', 'metric', 'counter'}:
                raise ValueError('Invalid counter rule')
            continue
        if (set(rule) not in ({'id', 'resource', 'metric', 'above', 'recover', 'seconds'},
                             {'id', 'resource', 'metric', 'below', 'recover', 'seconds'}) or
                type(rule['seconds']) is not int or not 0 <= rule['seconds'] <= 86400 or
                not numeric(rule['recover'])):
            raise ValueError('Invalid threshold rule')
        above = 'above' in rule
        threshold = rule['above' if above else 'below']
        if (not numeric(threshold) or (above and rule['recover'] >= threshold) or
                (not above and rule['recover'] <= threshold)):
            raise ValueError('Recovery threshold must provide hysteresis')
    return retention, rules


def matches(pattern: str, resource: str) -> bool:
    """Match a literal resource or trailing-star prefix, not an arbitrary expression."""
    return resource.startswith(pattern[:-1]) if pattern.endswith('*') else resource == pattern


def workload_boot(identity: str) -> str | None:
    """Recognize the cgroup provider's boot, device and inode identity contract."""
    parts = identity.rsplit(':', 2)
    if len(parts) != 3 or not parts[0]:
        return None
    if any(not part.isascii() or not part.isdecimal() or len(part) > 20
           for part in parts[1:]):
        return None
    if (any(str(int(part)) != part or int(part) >= 2**64 for part in parts[1:]) or
            int(parts[2]) == 0):
        return None
    return parts[0]


def retire_replaced_workloads(database: sqlite3.Connection, values: list[tuple],
                              observed: int, rules: list[dict]
                              ) -> tuple[list[dict], set[str]]:
    """End superseded workload episodes without interpreting absence as recovery.

    Only a single valid observed lifetime at the same path and boot proves
    replacement. Conflicting observations cannot establish the current lifetime.
    """
    lifetimes = {}
    for resource, identity, _metric, _unit, _value in values:
        if resource.startswith('workload:/'):
            lifetimes.setdefault(resource, set()).add(identity)
    uncertain = {resource for resource, identities in lifetimes.items()
                 if len(identities) != 1 or any(workload_boot(identity) is None
                                                for identity in identities)}
    current = {resource: next(iter(identities))
               for resource, identities in lifetimes.items() if resource not in uncertain}
    if not current:
        return [], uncertain

    rules_by_id = {rule['id']: rule for rule in rules}
    events = []
    previous = database.execute(
        "SELECT rule,resource,identity,active FROM alert_state "
        "WHERE resource LIKE 'workload:/%' ORDER BY rule,resource,identity").fetchall()
    for rule_id, resource, identity, active in previous:
        replacement = current.get(resource)
        if (replacement is None or replacement == identity or
                workload_boot(identity) != workload_boot(replacement)):
            continue
        database.execute('DELETE FROM alert_state WHERE rule=? AND resource=? AND identity=?',
                         (rule_id, resource, identity))
        rule = rules_by_id.get(rule_id)
        if not active or rule is None:
            continue
        detail = (f'{rule_id}; Workload lifetime replaced: {identity} -> '
                  f'{replacement}; previous incident ended, recovery not observed')
        database.execute('INSERT INTO events(observed,resource,metric,state,value,detail) '
                         'VALUES (?,?,?,?,?,?)',
                         (observed, resource, rule['metric'], 'ended', None, detail))
        events.append({'resource': resource, 'metric': rule['metric'], 'state': 'ended',
                       'value': None, 'rule': rule_id})
    return events, uncertain


def continuity_window(interval: int) -> int:
    """Return the maximum accepted gap for consecutive threshold observations."""
    return max(interval * 3, 15)


def evaluate(database: sqlite3.Connection, values: list[tuple], observed: int,
             rules: list[dict], interval: int) -> list[dict]:
    """Evaluate observed values; retire only verified, superseded workload lifetimes."""
    events, uncertain = retire_replaced_workloads(database, values, observed, rules)
    states = 0
    # Boot and cgroup lifetime identities are part of every state key.
    for resource, identity, metric, _unit, value in values:
        if resource in uncertain:
            continue
        for rule in rules:
            if states >= MAX_ALERT_STATES:
                break
            if metric != rule['metric'] or not matches(rule['resource'], resource):
                continue
            states += 1
            key = (rule['id'], resource, identity)
            old = database.execute('SELECT since,observed,active,value FROM alert_state '
                                   'WHERE rule=? AND resource=? AND identity=?', key).fetchone()
            active = bool(old and old['active'])
            since = observed
            event = None
            if rule.get('counter'):
                if old and observed > old['observed'] and value > old['value']:
                    event = ('increase', value-old['value'], 'Observed counter increase')
            else:
                above = 'above' in rule
                bad = value >= rule['above'] if above else value <= rule['below']
                recovered = value <= rule['recover'] if above else value >= rule['recover']
                if active and recovered:
                    active = False
                    since = None
                    event = ('recovered', value, 'Recovery threshold observed')
                elif bad and not active:
                    if (old and 0 < observed-old['observed'] <= continuity_window(interval) and
                            old['since'] is not None):
                        since = old['since']
                    if observed-since >= rule['seconds']:
                        active = True
                        event = ('active', value, 'Sustained threshold observed')
                elif not active:
                    since = None
            database.execute('INSERT OR REPLACE INTO alert_state VALUES (?,?,?,?,?,?,?)',
                             (*key, since, observed, int(active), value))
            if event:
                state, event_value, detail = event
                database.execute('INSERT INTO events(observed,resource,metric,state,value,detail) '
                                 'VALUES (?,?,?,?,?,?)',
                                 (observed, resource, metric, state, event_value, rule['id']+'; '+detail))
                events.append({'resource': resource, 'metric': metric, 'state': state,
                               'value': event_value, 'rule': rule['id']})
    # Bound state even during frequent workload churn, retaining the most recent observations.
    database.execute('DELETE FROM alert_state WHERE (rule,resource,identity) NOT IN '
                     '(SELECT rule,resource,identity FROM alert_state ORDER BY observed DESC '
                     'LIMIT ?)', (MAX_ALERT_STATES,))
    return events
