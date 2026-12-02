"""Verify shared scope accounting, qualified login observations and history migration."""

from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src/history"))
from direct_startup import collect_direct, startup_source
from device_history import batteries, graphical_login, startup_observations  # noqa: E402
from sampling import ProcessObservation, Snapshot, Usage, aggregate  # noqa: E402
from scope_accounting import parse_scopes, unit_for_path  # noqa: E402
from store import connect, device_report, report, reset, write_interval  # noqa: E402

UID = os.getuid()
UNIT = "app-example@autostart.service"
PATH = f"/user.slice/user-{UID}.slice/user@{UID}.service/app.slice/{UNIT}"
BOOT = "12345678-1234-1234-1234-123456789abc"
NOW = 8640100


def observation(**changes):
    """Return a deterministic canonical scope with enabled resource accounting."""
    text = f"""Id={UNIT}
ControlGroup={PATH}
InvocationID={'a' * 32}
IPAccounting=yes
IPIngressBytes=100
IPEgressBytes=200
CPUAccounting=yes
CPUUsageNSec=123000000
IOAccounting=yes
IOReadBytes=1000
IOWriteBytes=2000
InactiveExitTimestampMonotonic=1000000
SourcePath=/etc/xdg/autostart/example.desktop
"""
    return replace(parse_scopes(text, {UNIT}, UID)[PATH], **changes)


def snapshot(scope, elapsed=0, rows=None):
    """Return a sample with two processes sharing one application unit."""
    if rows is None:
        rows = [ProcessObservation(pid, 10, "/bin/example", "app:example", "Example",
                                   100 + elapsed, 1000, 0, 0, cgroup=PATH)
                for pid in (1, 2)]
    return Snapshot(100 + elapsed, NOW + elapsed, {row.pid: row for row in rows},
                    scopes={PATH: scope}, uid=UID)


class ScopeTests(unittest.TestCase):
    """Validate ownership, reset and conditional metric semantics."""

    def test_scope_validation(self):
        """Reject foreign scopes and missing accounting flags."""
        self.assertEqual(unit_for_path(PATH, UID), UNIT)
        self.assertIsNone(unit_for_path(PATH, UID + 1))
        self.assertIsNone(unit_for_path("/app-example.scope", UID))
        sample = observation()
        self.assertEqual((sample.received, sample.sent, sample.cpu_ns, sample.read),
                         (100, 200, 123000000, 1000))
        data = (f"Id={UNIT}\nControlGroup={PATH}\nInvocationID={'b' * 32}\n"
                "IPAccounting=no\nIPIngressBytes=0\nIPEgressBytes=0\n"
                "CPUUsageNSec=100\nIOReadBytes=0\n")
        unavailable = parse_scopes(data, {UNIT}, UID)[PATH]
        self.assertIsNone(unavailable.received)
        self.assertIsNone(unavailable.cpu_ns)
        self.assertIsNone(unavailable.read)
        self.assertEqual(parse_scopes(data, {"app-other.scope"}, UID), {})

    def test_shared_scope_counted_once(self):
        """Two processes sharing an app unit must not multiply network totals."""
        first = observation()
        rows = aggregate(snapshot(first), snapshot(replace(first, received=150, sent=300), 5))
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0].received, rows[0].sent), (50, 100))

    def test_scope_resolution_is_observation_local(self):
        """Re-resolve cached misses and paths when the next observation changes scope inventory."""
        first = observation()
        old = snapshot(first)
        new = snapshot(replace(first, received=150, sent=300), 5)
        missing = replace(old, scopes={})
        self.assertIsNone(aggregate(missing, new)[0].received)
        self.assertEqual(aggregate(old, new)[0].received, 50)
        self.assertIsNone(aggregate(old, replace(new, scopes={}))[0].received)
        self.assertEqual(aggregate(old, new)[0].received, 50)

    def test_reset_reuse_and_conflicting_owner(self):
        """Reject invocation reuse, decreasing counters and mixed app ownership."""
        first = observation()
        for changed in (replace(first, invocation="b" * 32, received=200),
                        replace(first, received=99, sent=199)):
            row = aggregate(snapshot(first), snapshot(changed, 5))[0]
            self.assertIsNone(row.received)
            self.assertIsNone(row.sent)
        new = snapshot(replace(first, received=150, sent=300), 5)
        new.processes[2] = replace(new.processes[2], app="app:other")
        rows = aggregate(snapshot(first), new)
        self.assertTrue(all(row.received is None for row in rows))

    def test_startup_window(self):
        """Only generated autostart invocations observed in the login window qualify."""
        first = observation()
        self.assertEqual(len(startup_observations({PATH: first}, BOOT, 900000, 2000000)), 1)
        self.assertEqual(startup_observations({PATH: first}, BOOT, 1100000, 2000000), [])
        self.assertEqual(startup_observations({PATH: first}, BOOT, 900000, 130000000), [])
        ordinary = replace(first, unit="app-example.scope", source="")
        self.assertEqual(startup_observations({PATH: ordinary}, BOOT, 900000, 2000000), [])

    def test_direct_startup(self):
        """Require explicit matching launch markers, scope, lifetime and time window."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            autostart = root / "autostart"
            autostart.mkdir()
            desktop = autostart / "app.desktop"
            desktop.write_text("[Desktop Entry]\nType=Application\n")
            pid = 42
            env = (f"DESKTOP_AUTOSTART_ID=fixture\0GIO_LAUNCHED_DESKTOP_FILE={desktop}\0"
                   f"GIO_LAUNCHED_DESKTOP_FILE_PID={pid}\0SECRET=ignored\0").encode()
            self.assertEqual(startup_source(env, pid, [autostart]), str(desktop))
            self.assertIsNone(startup_source(env, pid + 1, [autostart]))
            self.assertIsNone(startup_source(env.replace(b"DESKTOP_AUTOSTART_ID", b"OTHER"),
                                             pid, [autostart]))
            directory = root / str(pid)
            directory.mkdir()
            (directory / "environ").write_bytes(env)
            (directory / "stat").write_text("42 (fixture) S " + "0 " * 18 + "100 0")
            (directory / "exe").symlink_to("/bin/example")
            row = ProcessObservation(pid, 100, "/bin/example", "example", "Example", 20,
                                     4096, 512, 1024,
                                     cgroup=f"/user.slice/user-{UID}.slice/session-2.scope")
            observations = collect_direct({pid: row}, BOOT, 900000, 2000000, 2000000,
                                          100, UID, "2", root, [autostart])
            self.assertEqual(len(observations), 1)
            self.assertEqual((observations[0].cpu_ns, observations[0].duration_us),
                             (200000000, 1000000))
            self.assertEqual(observations[0].provenance, "direct-marked-observation")
            self.assertEqual(collect_direct({pid: row}, BOOT, 900000, 2000000, 2000000,
                                            100, UID, "3", root, [autostart]), [])
            scope_row = replace(row, cgroup=f"/user.slice/user-{UID}.slice/user@{UID}.service/app.slice/app-example.scope")
            scoped = collect_direct({pid: scope_row}, BOOT, 900000, 2000000, 2000000,
                                    100, UID, "2", root, [autostart])
            self.assertEqual(scoped[0].provenance, "direct-marked-app-scope")
            self.assertEqual(collect_direct({pid: row}, BOOT, 900000, 20000000, 20000000,
                                            100, UID, "2", root, [autostart]), [])

    def test_graphical_login(self):
        """Reject ambiguous graphical sessions and accept one recent verified session."""
        detail = (f"User={UID}\nType=wayland\nClass=user\nRemote=no\n"
                  "TimestampMonotonic=1000000\n")
        with patch("device_history.loginctl", side_effect=[f"2 {UID} user\n", detail]):
            self.assertEqual(graphical_login(UID, 2000000), 1000000)
        with patch("device_history.loginctl", side_effect=[f"2 {UID} a\n3 {UID} b\n",
                                                          detail, detail]):
            self.assertIsNone(graphical_login(UID, 2000000))


class StorageTests(unittest.TestCase):
    """Exercise battery capture and transactional schema upgrade using isolated state."""

    def setUp(self):
        """Prepare a private directory under the same umask as the collector."""
        previous = os.umask(0o077)
        self.addCleanup(os.umask, previous)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.directory = self.root / "state"

    def test_battery_and_retention(self):
        """Store latest observed battery state per bucket and erase it on reset."""
        path = self.root / "BAT0"
        path.mkdir()
        for key, value in {"type": "Battery", "status": "Discharging", "capacity": "80",
                           "energy_now": "40000000", "current_now": "1000000",
                           "voltage_now": "12000000"}.items():
            (path / key).write_text(value)
        sample = batteries(self.root)[0]
        self.assertEqual((sample.charge, sample.energy_wh, sample.power_w), (80, 40, -12))
        startup = startup_observations({PATH: observation(active_enter_us=1500000)},
                                       BOOT, 900000, 2000000)
        with connect(self.directory) as db:
            self.assertTrue(write_interval(db, 0, NOW, [], [sample], startup))
            self.assertTrue(write_interval(db, 0, NOW + 1, [], [replace(sample, charge=79)],
                                           startup))
            battery, records, truncated = device_report(db, 1, NOW + 1)
            self.assertEqual(len(battery), 1)
            self.assertEqual(battery[0][3], 79)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0][-2:], (500000, "unit-login-window"))
            self.assertFalse(truncated)
            reset(db)
            self.assertFalse(write_interval(db, 0, NOW + 1, [], [sample], startup))
            self.assertEqual(device_report(db, 1, NOW + 1), ([], [], False))

    def test_migrate_v1(self):
        """Upgrade a real previous-version database without losing data or null semantics."""
        self.directory.mkdir(mode=0o700)
        with closing(sqlite3.connect(self.directory / "history.sqlite3")) as db:
            db.executescript("""
                CREATE TABLE settings(id INTEGER PRIMARY KEY,retention INTEGER,
                    generation INTEGER,last_sample INTEGER);
                INSERT INTO settings VALUES(1,30,0,8640100);
                CREATE TABLE usage(day INTEGER,app TEXT,name TEXT,cpu REAL,runtime REAL,
                    rss_seconds REAL,rss_duration REAL,peak INTEGER,read_bytes REAL,
                    write_bytes REAL,gpu REAL,energy REAL,last_seen INTEGER,
                    PRIMARY KEY(day,app)) WITHOUT ROWID;
                INSERT INTO usage VALUES(100,'app:example','Example',2,5,1000,5,200,
                    NULL,NULL,NULL,NULL,8640100);
                PRAGMA user_version=1;
            """)
        with connect(self.directory) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 6)
            old = report(db, 1, NOW)[3][0]
            self.assertEqual(old[2], 2)
            self.assertEqual(old[11:13], (None, None))
            new = Usage("app:example", "Example", cpu=1, received=12, sent=0, last_seen=NOW)
            self.assertTrue(write_interval(db, 0, NOW, [new]))
            updated = report(db, 1, NOW)[3][0]
            self.assertEqual(updated[2], 3)
            self.assertEqual(updated[11:13], (12, 0))


if __name__ == "__main__":
    unittest.main()
