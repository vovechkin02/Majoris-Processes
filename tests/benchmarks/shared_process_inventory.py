"""Measure bounded frozen process-page encoding after one decoded cache read."""

import argparse
import json
import statistics
import time

from process_inventory import fixture
from commands import decode, shared_process_pages


def measure(count: int, rounds: int) -> tuple[int, int, int, float, float]:
    """Measure parse and ordered page transport, verifying coverage and terminal cursor."""
    rows = fixture(count)
    for row in rows:
        row.update(app_id='org.example.Worker.desktop', app_name='Worker',
                   executable='/usr/bin/worker', architecture='amd64', virtual_bytes=8192,
                   graphics_clients={})
    result = {'schema_version': 1, 'kind': 'processes', 'source': 'personal-monitor',
              'presentation_version': 1, 'monotonic_us': 9_000_000_000,
              'observed_realtime_us': 10_000_000_000, 'warning': '', 'candidates': count,
              'rows': list(reversed(rows))}
    payload = json.dumps(result).encode()
    durations = []
    maximum = 0
    page_count = 0
    for _ in range(rounds):
        started = time.perf_counter_ns()
        decoded = decode(payload, 'processes')
        previous = 0
        page_count = 0
        for encoded in shared_process_pages(decoded):
            maximum = max(maximum, len(encoded))
            page = json.loads(encoded)
            assert page['page_after_pid'] == previous
            assert page['snapshot_stamp'] == result['monotonic_us']
            assert page['coverage_incomplete'] == (count > 20000)
            for row in page['rows']:
                previous += 1
                assert row['pid'] == previous
            page_count += 1
        assert previous == min(count, 20000)
        assert page['next_after_pid'] is None
        durations.append((time.perf_counter_ns() - started) / 1e6)
    return len(payload), page_count, maximum, statistics.median(durations), max(durations)


def main() -> int:
    """Print deterministic synthetic measurements, not native GTK or kernel timings."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rounds', type=int, choices=range(3, 11), default=3)
    args = parser.parse_args()
    for count in (12000, 50000, 100000):
        source, pages, largest, median, maximum = measure(count, args.rounds)
        print(f'processes={count} displayed={min(count, 20000)} source_bytes={source} '
              f'pages={pages} max_page_bytes={largest} median_ms={median:.3f} max_ms={maximum:.3f}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
