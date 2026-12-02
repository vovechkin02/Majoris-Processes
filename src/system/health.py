"""Configurable health rules with persistent hysteresis, coverage and counter events."""

import json
from pathlib import Path
import sqlite3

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


def collection_settings(values: object) -> dict:
    """Validate bounded history targets and budgets; glob filters affect history only."""
    defaults = {'workload_path': '/', 'workload_limit': 48, 'service_limit': 128,
                'host_limit': 480, 'storage_limit': 128, 'services': ['*'],
                'devices': ['*'], 'kernel_events': False, 'runtime_history': False,
                'runtime_adapter': 'docker', 'runtime_limit': 8,
                'pss_history_uid': None, 'pss_history_interval': 300,
                'pss_history_scan_limit': 1024}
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
    for key, minimum, maximum in (('pss_history_interval', 30, 3600),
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


def evaluate(database: sqlite3.Connection, values: list[tuple], observed: int,
             rules: list[dict], interval: int) -> list[dict]:
    """Evaluate observed values only; missing samples never resolve active incidents."""
    events = []
    states = 0
    # Boot and cgroup lifetime identities are part of every state key.
    for resource, identity, metric, _unit, value in values:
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
                    if (old and 0 < observed-old['observed'] <= max(interval*3, 15) and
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
