"""Verify independent payload and vendor estimates, storage migration and startup fallback."""

from dataclasses import replace
import os
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/history'))
from pid_network import interval, parse_snapshot
from nvml_history import estimated_seconds, parse_samples
from sampling import ProcessObservation, Snapshot, aggregate
from scope_accounting import ScopeObservation, cgroup_startup_counters
from store import connect, report, write_interval

GENERATION = 'a' * 32
NOW = 8640100


class PriorityAccountingTests(unittest.TestCase):
    """Exercise qualified source semantics without privileged tracing or a GPU."""

    def test_payload_lifetime_and_generation(self):
        """Use matching PID/start/generation only; reject duplicates and stale observations."""
        old = parse_snapshot(f'payload-v1\t{GENERATION}\t1000000\n42\t5\t100\t200\n', 1000000)
        new = parse_snapshot(f'payload-v1\t{GENERATION}\t2000000\n42\t5\t120\t230\n', 2000000)
        self.assertEqual(interval(old, new, 42, 5), (20, 30))
        self.assertIsNone(interval(old, new, 42, 6))
        self.assertIsNone(interval(old, replace(new, generation='b' * 32), 42, 5))
        self.assertIsNone(interval(new, new, 42, 5))
        with self.assertRaises(ValueError):
            parse_snapshot(f'payload-v1\t{GENERATION}\t1\n', 20_000_000)
        with self.assertRaises(ValueError):
            parse_snapshot(f'payload-v1\t{GENERATION}\t1\n42\t5\t1\t1\n42\t5\t2\t2', 1)

    def test_vendor_estimation(self):
        """Integrate adjacent supported engine percentages and never fill long gaps."""
        samples = parse_samples('gpu\t42\t1000000\t20\t99\t0\t-1\n'
                                'gpu\t42\t2000000\t40\t99\t0\t-1\n'
                                'gpu\t42\t6000000\t100\t99\t0\t-1\n', 0, 7000000)
        self.assertAlmostEqual(estimated_seconds(samples['gpu', 42], 0, 7000000), 0.3)
        self.assertIsNone(estimated_seconds(samples['gpu', 42], 3000000, 7000000))

    def test_persistence_and_source_separation(self):
        """Aggregate payload and vendor time separately, retaining null IP and DRM fields."""
        row = ProcessObservation(42, 5, '/bin/example', 'exe:example', 'Example', 10, 100, 0, 0)
        old = Snapshot(10, NOW, {42: row}, wall_us=1000000,
                       payload=parse_snapshot(f'payload-v1\t{GENERATION}\t1000000\n42\t5\t1\t2',
                                              1000000))
        new = Snapshot(11, NOW + 1, {42: replace(row, ticks=11)}, wall_us=2000000,
                       payload=parse_snapshot(f'payload-v1\t{GENERATION}\t2000000\n42\t5\t3\t7',
                                              2000000),
                       nvml={('gpu', 42): {1000001: (50, -1, -1), 2000000: (50, -1, -1)}})
        usage = aggregate(old, new)[0]
        self.assertEqual((usage.payload_received, usage.payload_sent), (2, 5))
        self.assertIsNone(usage.received)
        self.assertIsNone(usage.gpu)
        self.assertAlmostEqual(usage.nvml_seconds, 0.5, places=5)
        prior = os.umask(0o077)
        self.addCleanup(os.umask, prior)
        with tempfile.TemporaryDirectory() as directory, connect(Path(directory)) as db:
            self.assertTrue(write_interval(db, 0, NOW + 1, [usage]))
            retained = report(db, 1, NOW + 1)[3][0]
            self.assertEqual(retained[11:15], (None, None, 2, 5))
            self.assertAlmostEqual(retained[15], 0.5, places=5)

    def test_cgroup_startup_fallback(self):
        """Use bounded kernel counters only for qualified generated startup units."""
        scope = ScopeObservation('/app-example@autostart.service', GENERATION,
                                 'app-example@autostart.service', None, None, None,
                                 None, None, 100, '')
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = root / scope.path.lstrip('/')
            directory.mkdir()
            (directory / 'cpu.stat').write_text('usage_usec 250\nuser_usec 200\n')
            (directory / 'io.stat').write_text('8:0 rbytes=100 wbytes=20 rios=1 wios=1\n')
            observed = cgroup_startup_counters(scope, root)
            self.assertEqual((observed.cpu_ns, observed.read, observed.write), (250000, 100, 20))
            self.assertEqual(cgroup_startup_counters(replace(scope, unit='app-example.scope'),
                                                     root).cpu_ns, None)


if __name__ == '__main__':
    unittest.main()
