"""Verify history accounting, privacy, retention and the standalone CLI protocol."""

from contextlib import redirect_stdout
from dataclasses import replace
import csv
import io
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/history"))
from history_main import export_report, wire_report  # noqa: E402
from sampling import (CLOCK_TICKS, PAGE_SIZE, ProcessObservation, Snapshot, Usage,
                      aggregate, identity, read_process, stat_record)  # noqa: E402
from store import (DAY_SECONDS, configuration, connect, report, reset,  # noqa: E402
                   set_retention, write_interval)

GPU = ("amdgpu", "0000:00:01.0", "5", "drm-engine-gfx")
NOW = 100 * DAY_SECONDS + 100


def observation(pid=10, start=20, app="app:test", **changes) -> ProcessObservation:
    """Construct a deterministic process lifetime with known baseline counters."""
    row = ProcessObservation(pid, start, "/usr/bin/test", app, "Test", 100,
                             1000, 30, 40, {GPU: 1_000_000_000})
    return replace(row, **changes)


def snapshot(rows, elapsed=0, busy=100, energy=1_000_000) -> Snapshot:
    """Create a timestamped sample with one optional package energy domain."""
    return Snapshot(100 + elapsed, NOW + elapsed, {row.pid: row for row in rows},
                    busy, {"rapl:0": (energy, 100_000_000)})


class AccountingTests(unittest.TestCase):
    """Check identity matching and observed rather than extrapolated measurements."""

    def test_grouped_runtime_and_totals(self):
        """Aggregate CPU and RSS, but count one wall-time interval for a group."""
        first = observation()
        second = observation(pid=11)
        new_first = replace(first, ticks=100 + CLOCK_TICKS, rss=3000, read=130,
                            write=240, engines={GPU: 2_000_000_000})
        new_second = replace(second, ticks=100 + 2 * CLOCK_TICKS, rss=5000,
                             read=None, write=50, engines={GPU: 2_000_000_000})
        rows = aggregate(snapshot([first, second]),
                         snapshot([new_first, new_second], 5,
                                  busy=100 + 6 * CLOCK_TICKS, energy=3_000_000))
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertAlmostEqual(row.cpu, 3)
        self.assertEqual((row.runtime, row.peak, row.rss_seconds), (5, 8000, 40000))
        self.assertEqual((row.read, row.write, row.gpu), (100, 210, 1))
        self.assertAlmostEqual(row.energy, 1)

    def test_pid_reuse_exec_and_gaps(self):
        """Never charge old process counters to a new lifetime or image."""
        first = snapshot([observation()])
        for row in (observation(start=21), observation(image="/usr/bin/other"),
                    observation(app="app:other"), observation(ticks=99)):
            self.assertEqual(aggregate(first, snapshot([row], 5)), [])
        self.assertEqual(aggregate(first, snapshot([observation()], 31)), [])
        self.assertEqual(aggregate(first, snapshot([observation()], -1)), [])
        self.assertEqual(aggregate(first, snapshot([], 5)), [])

    def test_optional_and_shared_counters(self):
        """Reject reset counters, cross-app GPU sharing and package resets."""
        one, two = observation(), observation(pid=11, app="app:other")
        rows = aggregate(snapshot([one, two]), snapshot([
            replace(one, read=0, write=None, engines={GPU: 2_000_000_000}),
            replace(two, engines={GPU: 2_000_000_000}),
        ], 5, energy=0))
        self.assertIsNone(rows[0].read)
        self.assertIsNone(rows[0].write)
        self.assertTrue(all(row.gpu is None and row.energy is None for row in rows))

    def test_gpu_client_reuse(self):
        """A replaced GPU client cannot inherit engine time from a prior lifetime."""
        one = observation()
        survivor = observation(pid=12, engines={})
        rows = aggregate(snapshot([one, survivor]), snapshot([
            observation(pid=11, engines={GPU: 2_000_000_000}), survivor,
        ], 5))
        self.assertIsNone(rows[0].gpu)

    def test_proc_fixture(self):
        """Parse unusual comm, UID checks, executable identity and bounded counters."""
        parts = ["S"] + ["0"] * 21
        parts[1], parts[11], parts[12], parts[19], parts[21] = "1", "50", "10", "99", "3"
        stat = "10 (name ) with space) " + " ".join(parts)
        self.assertEqual(stat_record(stat, 10), (99, 60, 3 * PAGE_SIZE, 1))
        self.assertIsNone(stat_record(stat, 11))
        with tempfile.TemporaryDirectory() as root:
            directory = Path(root) / "10"
            directory.mkdir()
            (directory / "stat").write_text(stat)
            (directory / "status").write_text("Uid:\t1000\t1000\t1000\t1000\n")
            (directory / "exe").symlink_to("/usr/bin/test")
            (directory / "cgroup").write_text("0::/app-gnome-com.test.App-123.scope\n")
            (directory / "io").write_text("read_bytes: 10\nwrite_bytes: 0\n")
            row = read_process(directory, 1000, [0])
            self.assertEqual((row.app, row.read, row.write), ("app:com.test.App", 10, 0))
            self.assertIsNone(read_process(directory, 1001, [0]))
        self.assertEqual(identity("/user.slice", "/usr/bin/a"), ("exe:/usr/bin/a", "a"))


class StorageTests(unittest.TestCase):
    """Exercise actual SQLite transactions in isolated private state directories."""

    def setUp(self):
        """Create private storage with the same umask as the installed service."""
        previous = os.umask(0o077)
        self.addCleanup(os.umask, previous)
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name) / "history"

    def test_persistence_and_periods(self):
        """Persist exited application totals, weighted RSS and nullable measurements."""
        row = Usage("app:a", "A", cpu=2, runtime=5, rss_seconds=5000,
                    rss_duration=5, peak=1000, read=20, last_seen=NOW)
        later = NOW + DAY_SECONDS
        with connect(self.directory) as db:
            self.assertTrue(write_interval(db, 0, NOW, [row]))
            self.assertTrue(write_interval(db, 0, later, [replace(
                row, cpu=3, runtime=10, rss_seconds=20000, rss_duration=10,
                peak=2000, read=None, write=0, last_seen=later)]))
        with connect(self.directory) as db:
            current = report(db, 1, later)[3][0]
            combined = report(db, 7, later)[3][0]
            self.assertEqual(current[2:8], (3, 10, 2000, 2000, None, 0))
            self.assertAlmostEqual(combined[4], 25000 / 15)
            self.assertEqual(combined[2:4], (5, 15))
            self.assertEqual(combined[5:8], (2000, 20, 0))
            self.assertIsNone(combined[8])

    def test_reset_invalidates_writer(self):
        """Two real connections must not resurrect records after a concurrent reset."""
        row = Usage("app:a", "A", cpu=2, last_seen=NOW)
        with connect(self.directory) as writer, connect(self.directory) as reader:
            generation = configuration(writer)[1]
            self.assertTrue(write_interval(writer, generation, NOW, [row]))
            reset(reader)
            self.assertFalse(write_interval(writer, generation, NOW, [row]))
            self.assertEqual(report(reader, 0, NOW)[3], [])
            self.assertTrue(write_interval(writer, generation + 1, NOW, [row]))
            self.assertEqual(report(reader, 0, NOW)[3][0][2], 2)

    def test_retention_prunes_offline(self):
        """Shortening retention removes older buckets and subsequent reports prune."""
        row = Usage("app:a", "A", cpu=1, last_seen=NOW)
        with connect(self.directory) as db:
            write_interval(db, 0, NOW, [row])
            write_interval(db, 0, NOW + 8 * DAY_SECONDS, [row])
            set_retention(db, 7, NOW + 8 * DAY_SECONDS)
            self.assertEqual(db.execute("SELECT count(*) FROM usage").fetchone()[0], 1)
            self.assertEqual(report(db, 0, NOW + 16 * DAY_SECONDS)[3], [])
            self.assertEqual(db.execute("SELECT count(*) FROM usage").fetchone()[0], 0)
            with self.assertRaises(ValueError):
                set_retention(db, 1, NOW)

    def test_private_paths(self):
        """Refuse loose permissions and a symlink instead of opening its target."""
        self.directory.mkdir(mode=0o755)
        self.directory.chmod(0o755)
        with self.assertRaises(PermissionError), connect(self.directory):
            self.fail("Unsafe directory accepted")
        self.directory.chmod(0o700)
        target = Path(self.temp.name) / "unrelated"
        target.write_text("unchanged")
        (self.directory / "history.sqlite3").symlink_to(target)
        with self.assertRaises(PermissionError), connect(self.directory):
            self.fail("Symlink accepted")
        self.assertEqual(target.read_text(), "unchanged")

    def test_protocol_and_csv(self):
        """Encode delimiters, preserve nulls and prevent spreadsheet formulas."""
        row = ("app:a\t", "=1+1", 2.0, 5.0, 10.0, 20, None, 0, None, None, NOW, 42, 0, None, None, None)
        result = (30, NOW, False, [row])
        output = io.StringIO()
        with redirect_stdout(output):
            wire_report(result, "manager unavailable")
        lines = output.getvalue().splitlines()
        self.assertEqual(lines[0], f"history-v4\t30\t{NOW}\t0\tmanager%20unavailable")
        self.assertEqual(lines[1].split("\t")[0:2], ["app%3Aa%09", "%3D1%2B1"])
        self.assertEqual(lines[1].split("\t")[6:10], ["-", "0", "-", "-"])
        output = io.StringIO()
        with redirect_stdout(output):
            export_report(result)
        data = list(csv.reader(io.StringIO(output.getvalue())))
        self.assertEqual(len(data[0]), len(data[1]))
        self.assertEqual(data[1][1], "'=1+1")
        self.assertEqual(data[1][6:10], ["", "0", "42", "0"])
        with self.assertRaises(ValueError):
            export_report((30, NOW, True, [row]))

    def test_cli_isolated(self):
        """Run real command entry points with a temporary XDG state directory."""
        env = dict(os.environ, XDG_STATE_HOME=str(self.directory))
        command = [sys.executable, "-B", str(ROOT / "src/history/history_main.py")]
        result = subprocess.run(command + ["retention", "90"], env=env,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = subprocess.run(command + ["export", "30"], env=env,
                                capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Observed CPU seconds", result.stdout)
        with connect(self.directory / "majoris-processes") as db:
            self.assertEqual(configuration(db)[0], 90)
        self.assertEqual((self.directory / "majoris-processes").stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
