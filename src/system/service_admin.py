"""Inspect local systemd managers and apply explicitly confirmed unit-file operations."""

import hashlib
import json
import re

from observations import Budget, unsigned
from runtime_commands import boot_id, invoke, properties

UNIT = re.compile(r'[A-Za-z0-9_:.@\\-]{1,240}\.(?:service|timer|socket|mount|scope|slice)\Z')
SERVICE_FIELDS = ('Id', 'LoadState', 'ActiveState', 'SubState', 'UnitFileState',
                  'InvocationID', 'FragmentPath', 'ControlGroup', 'MainPID', 'NRestarts',
                  'Result', 'ExecMainCode', 'ExecMainStatus', 'ActiveEnterTimestampMonotonic',
                  'InactiveExitTimestampMonotonic', 'CPUUsageNSec', 'MemoryCurrent',
                  'IOReadBytes', 'IOWriteBytes', 'IPIngressBytes', 'IPEgressBytes',
                  'TasksCurrent', 'TasksMax', 'CPUQuotaPerSecUSec', 'MemoryMax',
                  'IPAccounting', 'IOAccounting', 'NextElapseUSecRealtime',
                  'NextElapseUSecMonotonic', 'LastTriggerUSec', 'Triggers')
COUNTERS = ('MainPID', 'NRestarts', 'ExecMainCode', 'ExecMainStatus', 'CPUUsageNSec',
            'MemoryCurrent', 'IOReadBytes', 'IOWriteBytes', 'IPIngressBytes',
            'IPEgressBytes', 'TasksCurrent', 'TasksMax', 'MemoryMax')
ACTIONS = ('start', 'stop', 'restart', 'reload', 'reset-failed', 'enable', 'disable',
           'mask', 'unmask')


def valid_unit(unit: str) -> bool:
    """Reject options, patterns, paths and unsupported unit names."""
    return bool(UNIT.fullmatch(unit)) and not unit.startswith('-')


def command(user: bool, *arguments: str) -> list[str]:
    """Select only the local system or current user's manager without password prompts."""
    return ['/usr/bin/systemctl', '--no-pager', '--no-ask-password',
            *(['--user'] if user else []), *arguments]


def unit_details(unit: str, user: bool, budget: Budget, required: bool = False) -> dict:
    """Read allowlisted properties for an exact unit, without loading arbitrary paths."""
    if not valid_unit(unit):
        raise ValueError('Invalid exact unit name')
    result = invoke(command(user, 'show', '--property=' + ','.join(SERVICE_FIELDS), '--', unit),
                    budget, required=required)
    values = properties(result)
    if values.get('Id') != unit or values.get('LoadState') in (None, 'not-found'):
        if required:
            raise ValueError('Unit not found or alias changed; use the canonical unit ID')
        return {}
    return values


def identity(values: dict, user: bool) -> str:
    """Fingerprint the observed manager scope and unit state for optimistic validation."""
    fields = ('Id', 'InvocationID', 'FragmentPath', 'LoadState', 'ActiveState', 'UnitFileState')
    payload = [boot_id(), user, *(values.get(key) for key in fields)]
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()


def service_row(values: dict, user: bool) -> dict:
    """Expose service health and accounting, preserving absent and disabled counters."""
    row = {'resource': values['Id'], 'metric': 'User unit' if user else 'System unit',
           'value': values.get('ActiveState'), 'unit': '', 'detail': values.get('Result', ''),
           'target': values['Id'], 'identity': identity(values, user),
           'manager': 'user' if user else 'system'}
    for key in SERVICE_FIELDS:
        if key in COUNTERS:
            number = unsigned(values.get(key, ''))
            row[key] = number if number != 2**64 - 1 else None
        else:
            row[key] = values.get(key)
    if values.get('IPAccounting') != 'yes':
        row['IPIngressBytes'] = row['IPEgressBytes'] = None
    if values.get('IOAccounting') != 'yes':
        row['IOReadBytes'] = row['IOWriteBytes'] = None
    for key in ('TasksMax', 'MemoryMax'):
        if values.get(key) == 'infinity':
            row[key] = 'infinity'
    active = unsigned(values.get('ActiveEnterTimestampMonotonic', ''))
    started = unsigned(values.get('InactiveExitTimestampMonotonic', ''))
    row['activation_duration_us'] = (active - started if active and started and
                                     active >= started else None)
    return row


def inventory(kind: str, user: bool, budget: Budget, search: str = '',
              after: str | None = None, page: dict | None = None,
              limit: int = 128) -> list[dict]:
    """List pending jobs or inspect a bounded subset of loaded and installed units."""
    if kind == 'jobs':
        text = invoke(command(user, 'list-jobs', '--no-legend', '--full', '--plain'), budget)
        rows = []
        for line in (text or '').splitlines():
            fields = line.split()
            if len(fields) >= 4 and fields[0].isdigit() and valid_unit(fields[1]):
                rows.append({'resource': fields[1], 'metric': fields[2], 'value': fields[3],
                             'unit': '', 'detail': 'Job ' + fields[0], 'job_id': int(fields[0])})
        return rows
    suffix = '.timer' if kind == 'timers' else '.service'
    units = set()
    for verb in ('list-units', 'list-unit-files'):
        text = invoke(command(user, verb, '--all', '--no-legend', '--full', '--plain',
                              '--type=' + suffix[1:]), budget)
        for line in (text or '').splitlines():
            fields = line.split()
            if fields and valid_unit(fields[0]) and fields[0].endswith(suffix):
                units.add(fields[0])
    if search:
        units = {unit for unit in units if search.casefold() in unit.casefold()}
    if after is not None and not valid_unit(after):
        raise ValueError('Invalid unit continuation')
    units = sorted(unit for unit in units if after is None or unit > after)
    rows = []
    attempted = 0
    for unit in units[:min(128, limit)]:
        if not budget.available():
            break
        values = unit_details(unit, user, budget)
        if not budget.available():
            break
        attempted += 1
        if values:
            rows.append(service_row(values, user))
    if attempted < len(units):
        budget.warnings.add('Unit detail page incomplete; continue with next_after')
    if page is not None:
        page['next_after'] = units[attempted - 1] if 0 < attempted < len(units) else None
        page['attempted'] = attempted
        page['remaining_candidates'] = len(units) - attempted
    return rows


def control(unit: str, expected: str, action: str, user: bool, persistent: bool,
            budget: Budget) -> dict:
    """Perform an allowlisted unit action only after validating the observed identity."""
    if action not in ACTIONS or not valid_unit(unit):
        raise ValueError('Unsupported service action or target')
    if persistent and action not in ('enable', 'disable', 'mask', 'unmask'):
        raise ValueError('Persistence applies only to unit-file operations')
    values = unit_details(unit, user, budget, True)
    if identity(values, user) != expected:
        raise ValueError('Unit state changed; refresh before applying the operation')
    options = ['--runtime'] if not persistent and action in (
        'enable', 'disable', 'mask', 'unmask') else []
    invoke(command(user, action, *options, '--', unit), budget, required=True)
    return {'resource': unit, 'metric': action, 'value': 'Command completed', 'unit': '',
            'detail': 'Refresh to verify effective state; target validation is not atomic'}
