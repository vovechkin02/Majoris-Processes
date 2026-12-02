"""Measure the actual CLI presentation path for desktop through large-server inventories."""

import argparse
from pathlib import Path
import statistics
import sys
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/cli'))
from commands import select_rows


def fixture(count: int) -> list[dict]:
    """Construct reproducible diverse process rows using the real snapshot fields."""
    return [{'pid': pid, 'start_time_ticks': str(pid * 13), 'uid': pid % 100,
             'user': f'user{pid % 100}', 'name': f'worker-{pid % 123}', 'state': 'S',
             'cpu_percent': None if pid % 7 == 0 else (pid * 13 % 1000) / 100,
             'resident_bytes': pid * 4096, 'disk_bytes_per_second': pid % 500,
             'socket_bytes_per_second': None, 'gpu_percent': None,
             'kernel_thread': False, 'cgroup': f'/system.slice/service{pid % 40}.service'}
            for pid in range(1, count + 1)]


def measure(count: int, rounds: int, query: str) -> tuple[float, float, int]:
    """Report sorting time and transient allocation, verifying result identity and ordering."""
    rows = fixture(count)
    expected = select_rows(rows, query, 'cpu_percent', True)
    times = []
    for _ in range(rounds):
        start = time.perf_counter_ns()
        result = select_rows(rows, query, 'cpu_percent', True)
        times.append((time.perf_counter_ns() - start) / 1e6)
        assert result == expected
    tracemalloc.start()
    result = select_rows(rows, query, 'cpu_percent', True)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert result == expected
    return statistics.median(times), max(times), peak


def main() -> int:
    """Run deterministic presentation benchmarks, not live process-sampling claims."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, default=7, choices=range(3, 31))
    args = parser.parse_args()
    for count in (500, 2000, 10000, 50000):
        for query in ('', 'uid:25 worker-'):
            median, maximum, peak = measure(count, args.rounds, query)
            print(f'processes={count} query={query or "all"!r} median_ms={median:.3f} '
                  f'max_ms={maximum:.3f} peak_bytes={peak}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
