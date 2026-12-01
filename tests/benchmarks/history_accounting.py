"""Measure deterministic history aggregation without live hardware or database I/O."""

import argparse
from dataclasses import replace
from pathlib import Path
import statistics
import sys
import time
import tracemalloc

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/history"))
from sampling import CLOCK_TICKS, ProcessObservation, Snapshot, aggregate
from scope_accounting import ScopeObservation


def fixture(count: int) -> tuple[Snapshot, Snapshot]:
    """Build two matched samples with shared application scopes and GPU clients."""
    uid = 1000
    prefix = f"/user.slice/user-{uid}.slice/user@{uid}.service/app.slice/"
    scopes = {}
    previous = {}
    current = {}
    for index in range(count):
        group = index % 32
        name = f"app-test{group}.scope"
        path = prefix + name
        if path not in scopes:
            scopes[path] = ScopeObservation(path, "a" * 32, name, 100, 200,
                                            None, None, None, None, "")
        pid = index + 100
        engine = ("amdgpu", "0000:00:01.0", str(group), "drm-engine-gfx")
        row = ProcessObservation(pid, pid, "/usr/bin/test", f"app:test{group}",
                                 name, 100, 4096, 100, 200, {engine: 100}, path)
        previous[pid] = row
        current[pid] = replace(row, ticks=100 + CLOCK_TICKS, read=200,
                               write=300, engines={engine: 200})
    updated = {key: replace(value, received=200, sent=400)
               for key, value in scopes.items()}
    return (Snapshot(100, 100, previous, scopes=scopes, uid=uid),
            Snapshot(105, 105, current, scopes=updated, uid=uid))


def main() -> int:
    """Report median and range, peak traced bytes, and validate deterministic totals."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--processes", type=int, default=4096, choices=range(32, 8193),
                        metavar="32..8192")
    parser.add_argument("--rounds", type=int, default=9, choices=range(3, 31),
                        metavar="3..30")
    args = parser.parse_args()
    previous, current = fixture(args.processes)
    expected = aggregate(previous, current)
    assert len(expected) == 32
    assert sum(row.cpu for row in expected) == args.processes
    assert sum(row.read for row in expected) == args.processes * 100
    assert sum(row.received for row in expected) == 3200
    times = []
    for _ in range(args.rounds):
        start = time.perf_counter_ns()
        result = aggregate(previous, current)
        times.append((time.perf_counter_ns() - start) / 1e6)
        assert result == expected
    tracemalloc.start()
    result = aggregate(previous, current)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert result == expected
    print(f"processes={args.processes} rounds={args.rounds} "
          f"median_ms={statistics.median(times):.3f} "
          f"min_ms={min(times):.3f} max_ms={max(times):.3f} peak_bytes={peak}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
