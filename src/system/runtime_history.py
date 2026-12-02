"""Translate verified local runtime observations into separate, bounded history series."""

import hashlib
import json
import re
import sqlite3

from observations import unsigned

MAX_RUNTIME_SERIES = 128
MAX_OBJECT_SERIES = 16
MAX_RATE_AGE = 3600
MAX_COMPONENTS = 64
MAX_BASELINES = 128
BASELINE_KEY = 'runtime-counters'


def history_identity(boot: str, item: dict) -> str | None:
    """Require a verified execution lifetime, independent of transient running state."""
    runtime = item.get('runtime', '')
    target = item.get('target')
    if not item.get('identity') or not isinstance(target, str):
        return None
    if runtime.startswith('libvirt-'):
        member = item.get('host_process', {})
        lifetime = (item.get('domain_id'), member.get('pid'), member.get('start_time_ticks'))
    else:
        lifetime = (item.get('pid'), item.get('start_time_ticks'),
                    item.get('started') or item.get('cgroup'))
    host = (item.get('host_cgroup_accounting', {}) if runtime.startswith('libvirt-')
            else item.get('accounting', {}))
    group_identity = host.get('group_identity')
    if not all(lifetime) or not item.get('cgroup') or not group_identity:
        return None
    return hashlib.sha256(json.dumps([boot, runtime, target, *lifetime,
                                      item['cgroup'], group_identity]).encode()).hexdigest()


def io_devices(value: object) -> dict[str, dict[str, int]]:
    """Parse complete per-device counters, refusing duplicates or ambiguous input."""
    if not isinstance(value, str):
        return {}
    devices = {}
    for line in value.splitlines():
        fields = line.split()
        if not fields or not re.fullmatch(r'\d+:\d+', fields[0]) or fields[0] in devices:
            return {}
        counters = {}
        for field in fields[1:]:
            key, _, text = field.partition('=')
            if key in ('rbytes', 'wbytes'):
                number = unsigned(text)
                if number is None or key in counters:
                    return {}
                counters[key] = number
        if counters.keys() != {'rbytes', 'wbytes'} or len(devices) >= MAX_COMPONENTS:
            return {}
        devices[fields[0]] = counters
    return devices


def io_totals(value: object) -> dict[str, int]:
    """Sum complete byte counters, preserving unknown if the device table is incomplete."""
    devices = io_devices(value)
    return {key: sum(row[key] for row in devices.values())
            for key in ('rbytes', 'wbytes')} if devices else {}


def component_rate(previous: dict, current: dict, observed: int) -> float | None:
    """Reject changed device sets, identity changes, resets and stale component baselines."""
    if not isinstance(previous, dict) or type(previous.get('observed')) is not int:
        return None
    old = previous.get('components')
    elapsed = observed - previous['observed']
    if not isinstance(old, dict) or old.keys() != current.keys() or not 0 < elapsed <= MAX_RATE_AGE:
        return None
    total = 0
    for key, (identity, value) in current.items():
        prior = old[key]
        if (not isinstance(prior, list) or len(prior) != 2 or prior[0] != identity or
                type(prior[1]) is not int or not 0 <= prior[1] <= value < 2**63):
            return None
        total += value - prior[1]
    return total / elapsed if current else None


def load_baselines(progress: dict | None, observed: int) -> dict:
    """Read bounded private rotation metadata; invalid or expired state starts fresh."""
    if progress is None:
        return {}
    try:
        values = json.loads(progress.get(BASELINE_KEY, '{}'))
    except (ValueError, TypeError):
        return {}
    if not isinstance(values, dict):
        return {}
    return {key: value for key, value in values.items() if isinstance(value, dict) and
            type(value.get('observed')) is int and 0 <= observed-value['observed'] <= MAX_RATE_AGE}


def rate_components(item: dict) -> dict:
    """Identify component counters only where the provider observed stable identities."""
    host = (item.get('host_cgroup_accounting', {}) if item['runtime'].startswith('libvirt-')
            else item.get('accounting', {}))
    devices = io_devices(host.get('io.stat'))
    identities = host.get('io_device_identities', {})
    result = {}
    if devices and all(isinstance(identities.get(key), str) and identities[key] for key in devices):
        for direction, field in (('read', 'rbytes'), ('write', 'wbytes')):
            result[f'Host {direction} bytes'] = {key: [identities[key], value[field]]
                                                for key, value in devices.items()}
    namespace = item.get('network_namespace')
    interfaces = item.get('namespace_network_counters', {})
    name = next((name for name in sorted(interfaces) if name != 'lo'), None)
    if namespace and name is not None:
        interface = interfaces[name]
        identity = interface.get('interface_identity')
        if isinstance(identity, str) and identity:
            for direction in ('rx', 'tx'):
                value = interface.get(direction + '_bytes')
                if type(value) is int and 0 <= value < 2**63:
                    result[f'Shared namespace {namespace} {name} {direction} bytes'] = {
                        name: [identity, value]}
    return result


def measurements(item: dict) -> list[tuple[str, object, str, float | None]]:
    """Separate guest metrics from verified host cgroup gauges and counters."""
    accounting = item.get('accounting', {})
    host = item.get('host_cgroup_accounting', {}) if item['runtime'].startswith('libvirt-') else accounting
    values = [('Host memory', host.get('memory.current'), 'B', None),
              ('Host tasks', host.get('pids.current'), 'count', None)]
    cpu = host.get('cpu.stat', '')
    if isinstance(cpu, str):
        for line in cpu.splitlines():
            key, _, text = line.partition(' ')
            if key == 'usage_usec':
                values.append(('Host CPU time', unsigned(text), 'us', 0.0001))
    io = io_totals(host.get('io.stat'))
    values.extend((('Host read bytes', io.get('rbytes'), 'B', None),
                   ('Host write bytes', io.get('wbytes'), 'B', None)))
    if item['runtime'].startswith('libvirt-'):
        values.append(('Guest CPU time', accounting.get('cpu.time'), 'ns', 0.0000001))
        memory = accounting.get('balloon.current')
        values.append(('Guest balloon', memory * 1024 if type(memory) is int else None, 'B', None))
        # Interface indices can be reused without restarting the guest. Keep those
        # counters in live runtime rows rather than deriving misleading historical rates.
    return values


def runtime_series(snapshot: dict, boot: str, database: sqlite3.Connection,
                   observed: int, progress: dict | None = None) -> list[dict]:
    """Generate gauges and rates only for comparable verified lifetime observations."""
    result = []
    baselines = load_baselines(progress, observed)
    for item in snapshot['rows']:
        identity = history_identity(boot, item)
        if identity is None:
            continue
        resource = 'runtime:' + item['runtime'] + ':' + item['target']
        start = len(result)
        values = measurements(item)
        components = rate_components(item)
        previous_components = {key: value for key, value in baselines.items()
                               if key.startswith(identity + ':')}
        # An observed missing component must break continuity, not revive an old baseline.
        for key in previous_components:
            baselines.pop(key, None)
        # A namespace can contain several workloads. Keep these metrics explicitly
        # nonexclusive and separate from guest and cgroup accounting.
        namespace = item.get('network_namespace')
        if namespace and item.get('namespace_network_counters'):
            interfaces = item['namespace_network_counters']
            # At most one named non-loopback interface per observation.
            name = next((name for name in sorted(interfaces) if name != 'lo'), None)
            if name is not None:
                for direction in ('rx', 'tx'):
                    values.append((f'Shared namespace {namespace} {name} {direction} bytes',
                                   interfaces[name].get(direction + '_bytes'), 'B', None))
        for name, value, unit, factor in values:
            if type(value) is not int or not 0 <= value < 2**63:
                continue
            if len(result) >= MAX_RUNTIME_SERIES - 1:
                break
            if len(result) - start >= MAX_OBJECT_SERIES - 1:
                break
            series = {'resource': resource, 'identity': identity, 'metric': name,
                      'unit': unit, 'value': value}
            result.append(series)
            if name in components:
                key = identity + ':' + name
                current = components[name]
                rate = component_rate(previous_components.get(key, {}), current, observed)
                baselines[key] = {'observed': observed, 'components': current}
                if rate is not None:
                    result.append({**series, 'metric': name + ' rate', 'unit': 'B/s',
                                   'value': rate})
            if factor is None or value > 2**53:
                continue
            previous = database.execute('SELECT value,observed FROM latest WHERE '
                                        'resource=? AND identity=? AND metric=? AND unit=?',
                                        (resource, identity, name, unit)).fetchone()
            if previous is None:
                continue
            seconds = observed - previous[1]
            if not 0 < seconds <= MAX_RATE_AGE or value < previous[0] or previous[0] > 2**53:
                continue
            rate_unit = '%' if unit in ('us', 'ns') else 'B/s'
            result.append({**series, 'metric': name + ' rate', 'unit': rate_unit,
                           'value': (value - previous[0]) * factor / seconds})
    if progress is not None:
        ordered = sorted(baselines.items(), key=lambda item: item[1]['observed'], reverse=True)
        progress[BASELINE_KEY] = json.dumps(dict(ordered[:MAX_BASELINES]), separators=(',', ':'))
    return result
