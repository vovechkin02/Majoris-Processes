#!/usr/bin/python3
"""Advanced system observations and confirmed local administration for both clients."""

import argparse
import json
from pathlib import Path
import signal
import sqlite3
import sys
import time

from accelerators import accelerator_metrics
from advanced_accounting import exit_metrics, hardware_counters, proportional_memory, process_numa
from exit_history import personal_directory, refresh, retained
from connections import inventory, namespace_inventory, MAX_SOCKET_ROWS
from observations import Budget
from performance import memory_metrics, protocol_metrics, storage_metrics
from system_diagnostics import boot_report, report
import health_config
import runtime_inventory
import service_admin
from runtime_commands import invoke
from system_history import TIERS, directory_for, query

MAX_METRIC_ROWS = 20000
MAX_OUTPUT_BYTES = 16 * 1024 * 1024


def bounded_limit(value: str) -> int:
    """Validate the shared response row limit before any collection starts."""
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= MAX_SOCKET_ROWS:
        raise argparse.ArgumentTypeError('Limit must be between 1 and 20000')
    return int(value)


def parser() -> argparse.ArgumentParser:
    """Declare fixed observations and explicitly confirmed local administration."""
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument('kind', choices=('connections', 'namespaces', 'protocols', 'numa',
                                       'storage', 'accelerators', 'system-history', 'system-events',
                                       'system-diagnostics', 'metrics', 'service-details', 'timers', 'jobs',
                                       'containers', 'service-control', 'runtime-control',
                                       'manager-reload', 'system-availability', 'boot-diagnostics',
                                       'health-config', 'health-config-save', 'exit-accounting',
                                       'proportional-memory', 'hardware-counters'))
    root.add_argument('--limit', type=bounded_limit, default=4096)
    root.add_argument('--after', help='Continue a paged inventory')
    root.add_argument('--namespace', help='Exact visible network namespace')
    root.add_argument('--pss-uid', type=int)
    root.add_argument('--numa-pid', type=int)
    root.add_argument('--numa-start-ticks')
    root.add_argument('--perf-pid', type=int)
    root.add_argument('--perf-start-ticks')
    root.add_argument('--perf-cpu', type=int)
    root.add_argument('--perf-cgroup')
    root.add_argument('--cgroup')
    root.add_argument('--group-by', choices=('uid', 'workload', 'service', 'application', 'desktop-application'),
                      default='uid')
    root.add_argument('--scan-limit', type=bounded_limit, default=4096)
    root.add_argument('--search', default='')
    root.add_argument('--listening', action='store_true')
    root.add_argument('--all-namespaces', action='store_true')
    root.add_argument('--vendor', action='store_true')
    root.add_argument('--scope', choices=('personal', 'system'), default='personal')
    root.add_argument('--since-hours', type=int, default=24)
    root.add_argument('--resolution', type=int, choices=tuple(TIERS), default=60)
    root.add_argument('--journal', action='store_true')
    root.add_argument('--include-incidents', action='store_true')
    for field in ('resource', 'metric', 'identity', 'unit'):
        root.add_argument('--series-' + field)
    root.add_argument('--time-weighted', action='store_true')
    root.add_argument('--compare-series', action='append', help='Exact JSON array: resource, metric, identity, unit')
    root.add_argument('--user', action='store_true')
    root.add_argument('--runtime', choices=runtime_inventory.RUNTIMES)
    root.add_argument('--target')
    root.add_argument('--identity')
    root.add_argument('--action')
    root.add_argument('--persistent', action='store_true')
    exit_mode = root.add_mutually_exclusive_group()
    exit_mode.add_argument('--retain', action='store_true')
    exit_mode.add_argument('--retained', action='store_true')
    root.add_argument('--yes', action='store_true')
    return root


def collect(args: argparse.Namespace, proc: Path = Path('/proc'),
            sysfs: Path = Path('/sys')) -> dict:
    """Collect one bounded snapshot or perform one confirmed local administration request."""
    budget = Budget(45 if args.kind in ('service-control', 'runtime-control',
                                        'manager-reload') else 8)
    page = {}
    if args.time_weighted and args.kind != 'system-history':
        raise ValueError('Time-weighted mode requires system-history')
    if args.include_incidents and args.kind != 'system-events':
        raise ValueError('Incident summaries require system-events')
    series_fields = tuple(getattr(args, 'series_' + key) for key in
                          ('resource', 'metric', 'identity', 'unit'))
    series = series_fields if any(value is not None for value in series_fields) else None
    if series is not None and (any(value is None for value in series) or
            args.kind not in ('system-history', 'system-availability')):
        raise ValueError('An exact history series requires resource, metric, identity and unit')
    comparison = None
    if args.compare_series is not None:
        if (series is not None or args.kind not in ('system-history', 'system-availability') or
                len(args.compare_series) > 4 or any(len(value) > 32768 for value in args.compare_series)):
            raise ValueError('Invalid history comparison selection')
        comparison = [json.loads(value) for value in args.compare_series]
    if args.after is not None and args.kind not in ('service-details', 'timers', 'connections', 'namespaces',
                                                     'containers', 'proportional-memory'):
        raise ValueError('Continuation is not supported for this provider')
    if args.namespace is not None and args.kind != 'connections':
        raise ValueError('Namespace selection requires connections')
    if args.kind != 'proportional-memory' and (args.pss_uid is not None or
            args.cgroup is not None or args.group_by != 'uid' or args.scan_limit != 4096):
        raise ValueError('PSS targeting options require proportional-memory')
    if args.pss_uid is not None and not 0 <= args.pss_uid < 2**32 - 1:
        raise ValueError('Invalid PSS UID')
    if args.runtime is not None and args.kind not in ('containers', 'runtime-control'):
        raise ValueError('Runtime selection requires containers or runtime-control')
    if (args.retain or args.retained) and args.kind != 'exit-accounting':
        raise ValueError('Exit retention flags require exit-accounting')
    if args.kind != 'hardware-counters' and any(value is not None for value in
            (args.perf_pid, args.perf_start_ticks, args.perf_cpu, args.perf_cgroup)):
        raise ValueError('Hardware targeting requires hardware-counters')
    if (args.numa_pid is not None or args.numa_start_ticks is not None) and (
            args.kind != 'numa' or args.numa_pid is None or args.numa_start_ticks is None):
        raise ValueError('Process NUMA observations require PID and exact start ticks')
    if args.kind == 'connections':
        rows = inventory(proc, budget, args.limit, args.search, args.listening,
                         args.all_namespaces, args.after, page, args.namespace)
    elif args.kind == 'namespaces':
        rows = namespace_inventory(proc, budget, args.after, args.limit, page, args.search)
    elif args.kind == 'protocols':
        rows = protocol_metrics(proc, sysfs, budget)
    elif args.kind == 'numa':
        rows = (process_numa(proc, budget, args.numa_pid, args.numa_start_ticks)
                if args.numa_pid is not None else memory_metrics(proc, sysfs, budget))
    elif args.kind == 'storage':
        rows = storage_metrics(proc, sysfs, budget)
    elif args.kind == 'accelerators':
        rows = accelerator_metrics(sysfs, budget, args.vendor, proc)
    elif args.kind == 'exit-accounting':
        if args.retain:
            if not args.yes:
                raise ValueError('Explicit confirmation is required to retain exit records')
            refresh(personal_directory(), budget)
        if args.retain or args.retained:
            rows = retained(personal_directory(), args.limit, args.search)
            budget.warnings.add('Retained exit records are separate from sampled App History')
        else:
            rows = exit_metrics(budget)
    elif args.kind == 'proportional-memory':
        rows = proportional_memory(proc, budget, uid_filter=args.pss_uid,
                                   cgroup=args.cgroup, group_by=args.group_by,
                                   after=args.after, scan_limit=min(args.scan_limit, args.limit, 4096),
                                   page=page)
    elif args.kind == 'hardware-counters':
        rows = hardware_counters(budget, proc=proc, sysfs=sysfs, pid=args.perf_pid,
                                 ticks=args.perf_start_ticks, cpu=args.perf_cpu,
                                 cgroup=args.perf_cgroup)
    elif args.kind == 'boot-diagnostics':
        rows = boot_report(budget)
    elif args.kind in ('health-config', 'health-config-save'):
        if args.scope != 'personal':
            raise ValueError('Only personal health configuration is supported')
        path = health_config.personal_path()
        if args.kind == 'health-config-save':
            if not args.yes:
                raise ValueError('Explicit confirmation is required')
            config = health_config.save(path, sys.stdin.buffer.read(65537))
        else:
            config = health_config.load(path)
        rows = [{'resource': 'personal', 'metric': 'Health configuration',
                 'value': json.dumps(config, indent=2, ensure_ascii=True), 'unit': '',
                 'detail': 'Applies on the next monitor collection cycle'}]
    elif args.kind == 'system-diagnostics':
        rows = report(proc, sysfs, budget, args.journal)
    elif args.kind in ('service-details', 'timers', 'jobs'):
        rows = service_admin.inventory(args.kind, args.user, budget, args.search,
                                       args.after, page, args.limit)
    elif args.kind == 'containers':
        rows = runtime_inventory.inventory(proc, sysfs, budget, args.vendor,
                                           runtime_filter=args.runtime, after=args.after,
                                           limit=args.limit, search=args.search, page=page)
    elif args.kind in ('service-control', 'runtime-control', 'manager-reload'):
        if not args.yes:
            raise ValueError('Explicit confirmation is required')
        if args.kind == 'manager-reload':
            invoke(service_admin.command(args.user, 'daemon-reload'), budget, required=True)
            rows = [{'resource': 'user' if args.user else 'system', 'metric': 'daemon-reload',
                     'value': 'Command completed', 'unit': '', 'detail': 'Refresh unit inventory'}]
        elif not all((args.target, args.identity, args.action)):
            raise ValueError('Target, observed identity and action are required')
        elif args.kind == 'service-control':
            rows = [service_admin.control(args.target, args.identity, args.action, args.user,
                                          args.persistent, budget)]
        else:
            rows = [runtime_inventory.control(args.runtime, args.target, args.identity,
                                              args.action, budget)]
    else:
        if not 1 <= args.since_hours <= 366*24:
            raise ValueError('History period must be between 1 and 8784 hours')
        rows, warning = query(directory_for(args.scope), args.kind,
                              int(time.time()) - args.since_hours*3600,
                              args.resolution, args.limit, '' if series is not None else args.search, series,
                              page if args.include_incidents else None, comparison, args.time_weighted)
        budget.warnings.add(warning)
    if args.kind not in ('connections', 'namespaces', 'containers', 'system-history', 'system-events', 'metrics',
                         'system-availability', 'health-config', 'health-config-save') and args.search and not (
                             args.kind == 'exit-accounting' and (args.retain or args.retained)):
        rows = [row for row in rows if args.search.casefold() in str(row).casefold()]
    if len(rows) > min(args.limit, MAX_METRIC_ROWS):
        budget.warnings.add('Result limit reached; narrow the search or increase --limit')
        rows = rows[:min(args.limit, MAX_METRIC_ROWS)]
    if not rows:
        budget.warnings.add('No matching observations or provider unavailable')
    if page.get('next_after') is not None:
        budget.warnings.add('More observations available; current page only')
    return {'schema_version': 1, 'kind': args.kind,
            'observed_realtime_us': time.time_ns() // 1000,
            'monotonic_us': time.monotonic_ns() // 1000,
            'warning': '; '.join(sorted(budget.warnings)), 'rows': rows, **page}


def cancel(signum: int, _frame) -> None:
    """Unwind active queries on termination, including optional vendor child cleanup."""
    raise SystemExit(128 + signum)


def encode(result: dict) -> str:
    """Keep serialized output bounded even when escaped device text is unusually large."""
    payload = json.dumps(result, ensure_ascii=True, allow_nan=False)
    while len(payload) > MAX_OUTPUT_BYTES and result['rows']:
        result['rows'] = result['rows'][:len(result['rows']) // 2]
        result['warning'] += '; Serialized output budget reached; use a smaller page limit'
        if 'next_after' in result:
            result['next_after'] = None
        result['coverage_incomplete'] = True
        payload = json.dumps(result, ensure_ascii=True, allow_nan=False)
    return payload


def main() -> int:
    """Emit machine-readable data with explicit error status and no privilege escalation."""
    args = parser().parse_args()
    if len(args.search) > 1024:
        parser().error('Search exceeds 1024 characters')
    signal.signal(signal.SIGTERM, cancel)
    signal.signal(signal.SIGALRM, cancel)
    signal.alarm(55 if args.kind in ('service-control', 'runtime-control',
                                     'manager-reload') else 15)
    try:
        print(encode(collect(args)))
    except (OSError, ValueError, sqlite3.Error) as error:
        print(f'System observation failed: {error!r}', file=sys.stderr)
        return 1
    finally:
        signal.alarm(0)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
