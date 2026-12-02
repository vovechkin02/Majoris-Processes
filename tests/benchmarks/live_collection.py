"""Measure bounded read-only provider collection on the current Linux host."""

import argparse
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[2]


def sample(arguments: list[str], kind: str, limit: int, rounds: int) -> dict:
    """Measure wall time and report only coverage metadata, not process or socket details."""
    durations = []
    counts = []
    partial = 0
    for _ in range(rounds):
        start = time.perf_counter_ns()
        result = subprocess.run(arguments, capture_output=True, check=True, timeout=30)
        durations.append((time.perf_counter_ns() - start) / 1e6)
        data = json.loads(result.stdout)
        if (data.get('schema_version') != 1 or data.get('kind') != kind or
                not isinstance(data.get('rows'), list) or len(data['rows']) > limit):
            raise ValueError(f'Unexpected {kind} observation')
        counts.append(len(data['rows']))
        partial += bool(data.get('warning') or data.get('next_after') or
                        data.get('coverage_incomplete') or data.get('coverage_limited'))
    return {'provider': kind, 'median_ms': round(statistics.median(durations), 3),
            'max_ms': round(max(durations), 3), 'rows_min': min(counts),
            'rows_max': max(counts), 'warning_or_continuation_samples': partial,
            'samples': rounds, 'row_limit': limit}


def main() -> int:
    """Measure source providers or the installed CLI using the same bounded requests."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed', action='store_true')
    parser.add_argument('--rounds', type=int, choices=range(3, 11), default=3)
    args = parser.parse_args()
    system = [sys.executable, '-B', str(ROOT / 'src/system/system_main.py')]
    workload = [sys.executable, '-B', str(ROOT / 'src/workloads/workloads_main.py')]
    if args.installed:
        if os.geteuid() == 0:
            parser.error('Run installed benchmarks as an ordinary user')
        system = workload = ['/usr/bin/processes']
    for prefix, kind, limit, options in (
        (system, 'connections', 128, []),
        (workload, 'workloads', 64, []),
        (system, 'proportional-memory', 128,
         ['--pss-uid', str(os.getuid()), '--scan-limit', '128']),
    ):
        command = prefix + [kind, '--limit', str(limit), *options]
        if args.installed:
            command += ['--format', 'json']
        print(json.dumps(sample(command, kind, limit, args.rounds)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
