"""Qualify persistent host history, alert transitions, privacy and shared export contracts."""

import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/system'))
sys.path.insert(0, str(ROOT / 'src/cli'))

import commands
from health import configuration
from history_monitor import (collect_cycle, host_rows, service_rows, storage_rows,
                             workload_rows)
from system_diagnostics import journal_summary
from system_history import (DATABASE, TIERS, connection, incident_summary, query, record,
                            writer_lock, private_directory)
from store import private_directory as app_directory

RULE = {'id': 'cpu', 'resource': 'cpu', 'metric': 'Utilization', 'above': 90,
        'recover': 70, 'seconds': 60}


def sample(value: float, identity: str = 'boot-a') -> dict:
    """Return one observed metric with a stable boot identity."""
    return {'resource': 'cpu', 'metric': 'Utilization', 'unit': '%', 'value': value,
            'identity': identity}


class SystemHistoryTests(unittest.TestCase):
    """Verify retained history using isolated databases and no administrative operations."""

    def setUp(self) -> None:
        """Create one private history directory and deterministic timestamp baseline."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.directory = Path(folder.name)
        self.now = 1_800_000_000

    def save(self, rows: list[dict], offset: int, token: str | None = None,
             rules: list[dict] | None = None, retention: dict | None = None) -> list:
        """Persist a complete sample in an independent, closed SQLite transaction."""
        with connection(self.directory, write=True) as database:
            return record(database, rows, self.now+offset, token or str(offset),
                          retention or TIERS, 'fixture coverage', rules or [], 30)

    def test_tiers_and_missing(self) -> None:
        """Aggregate observations once per sample with zeros, extrema and coverage counts."""
        self.save([sample(0), sample(0), sample(float('nan'))], 0)
        self.save([sample(50)], 30)
        self.save([sample(100)], 30)  # Duplicate token is ignored.
        self.save([sample(None)], 31)
        for tier in (60, 900, 3600):
            rows, warning = query(self.directory, 'system-history', self.now, tier, 20)
            self.assertEqual(len(rows), 1)
            self.assertEqual((rows[0]['count'], rows[0]['value'], rows[0]['minimum'],
                              rows[0]['maximum']), (2, 25, 0, 50))
            self.assertIn('fixture coverage', warning)
        latest, _ = query(self.directory, 'metrics', 0, 60, 20)
        self.assertEqual((latest[0]['value'], latest[0]['observed']), (50, self.now + 30))

    def test_expiration_and_identity(self) -> None:
        """Expire fine data independently and retain distinct boot/lifetime series."""
        self.save([sample(20)], 0)
        self.save([sample(40, 'boot-b')], 10)
        self.save([sample(50, 'boot-c')], 100, retention={5: 30, 60: 3600,
                                                        900: 3600, 3600: 86400})
        self.assertEqual(len(query(self.directory, 'system-history', 0, 5, 20)[0]), 1)
        self.assertEqual(len(query(self.directory, 'system-history', 0, 900, 20)[0]), 3)
        rows, note = query(self.directory, 'system-history', 0, 900, 1)
        self.assertEqual(len(rows), 1)
        self.assertIn('Result limit reached', note)
        self.assertEqual(query(self.directory, 'system-history', 0, 900, 20, '%')[0], [])

    def test_alert_lifecycle(self) -> None:
        """Persist sustained conditions, suppress duplicates and recover with hysteresis."""
        for offset, value in ((0, 95), (30, 95)):
            self.assertEqual(self.save([sample(value)], offset, rules=[RULE]), [])
        self.assertEqual(self.save([sample(95)], 60, rules=[RULE])[0]['state'], 'active')
        self.assertEqual(self.save([sample(85)], 90, rules=[RULE]), [])
        self.assertEqual(self.save([], 120, rules=[RULE]), [])
        self.assertEqual(self.save([sample(65)], 150, rules=[RULE])[0]['state'], 'recovered')
        self.assertEqual(self.save([sample(95)], 180, rules=[RULE]), [])
        self.assertEqual(self.save([sample(95)], 210, rules=[RULE]), [])
        self.assertEqual(self.save([sample(95)], 240, rules=[RULE])[0]['state'], 'active')
        rows, _ = query(self.directory, 'system-events', 0, 60, 20)
        self.assertEqual([row['state'] for row in rows], ['active', 'recovered', 'active'])

    def test_workload_replacement_ends_active_incidents(self) -> None:
        """End every old rule at a replaced path without claiming threshold recovery."""
        resource = 'workload:/system.slice/test.service'
        rules = [{**RULE, 'resource': 'workload:*', 'seconds': 0},
                 {**RULE, 'id': 'other', 'resource': resource, 'seconds': 0}]
        old = {**sample(95, 'boot-a:1:2'), 'resource': resource}
        self.assertEqual(len(self.save([old], 0, rules=rules)), 2)
        self.assertEqual(self.save([], 30, rules=rules), [])
        # An unrelated metric can prove replacement, but not the old rule's recovery.
        new = {**old, 'identity': 'boot-a:1:3', 'metric': 'Memory', 'value': 10}
        events = self.save([new], 60, rules=rules)
        self.assertEqual([event['state'] for event in events], ['ended', 'ended'])
        self.assertTrue(all(event['value'] is None for event in events))
        with connection(self.directory, write=False) as database:
            self.assertEqual(incident_summary(database), [])
            self.assertEqual(database.execute('SELECT count(*) FROM alert_state').fetchone()[0], 0)
        self.assertEqual(self.save([new], 90, rules=rules), [])
        rows, _ = query(self.directory, 'system-events', 0, 60, 20)
        self.assertTrue(any('recovery not observed' in row['detail'] for row in rows))

    def test_workload_ambiguous_lifetimes_and_counter_reset(self) -> None:
        """Withhold transitions for ambiguous paths and discard obsolete counter baselines."""
        resource = 'workload:/test.service'
        rules = [{**RULE, 'resource': resource, 'seconds': 0},
                 {'id': 'count', 'resource': resource, 'metric': 'Count', 'counter': True}]
        old = {**sample(95, 'boot-a:1:2'), 'resource': resource}
        count = {**old, 'metric': 'Count', 'value': 10}
        self.save([old, count], 0, rules=rules)
        new = {**old, 'identity': 'boot-a:1:3', 'value': 20}
        self.assertEqual(self.save([old, new], 30, rules=rules), [])
        self.assertEqual(self.save([{**old, 'identity': 'invalid'}], 60, rules=rules), [])
        self.assertEqual(self.save([{**new, 'identity': 'boot-b:1:3'}], 90, rules=rules), [])
        with connection(self.directory, write=False) as database:
            self.assertEqual(incident_summary(database)[0]['count'], 1)
        events = self.save([new, {**new, 'metric': 'Count', 'value': 200}], 120,
                           rules=rules)
        self.assertEqual([event['state'] for event in events], ['ended'])
        self.assertEqual(self.save([{**new, 'metric': 'Count', 'value': 203}], 150,
                                   rules=rules)[0]['value'], 3)
        with connection(self.directory, write=False) as database:
            self.assertEqual(incident_summary(database), [])

    def test_replaced_pending_workload_requires_new_duration(self) -> None:
        """Require a new sustained interval after a verified pending lifetime replacement."""
        rule = {**RULE, 'resource': 'workload:/test'}
        old = {**sample(95, 'boot-a:1:2'), 'resource': rule['resource']}
        new = {**old, 'identity': 'boot-a:1:3'}
        self.assertEqual(self.save([old], 0, rules=[rule]), [])
        self.assertEqual(self.save([old], 30, rules=[rule]), [])
        self.assertEqual(self.save([new], 60, rules=[rule]), [])
        self.assertEqual(self.save([new], 90, rules=[rule]), [])
        self.assertEqual(self.save([new], 120, rules=[rule])[0]['state'], 'active')
        with connection(self.directory, write=False) as database:
            identities = [row[0] for row in database.execute('SELECT identity FROM alert_state')]
        self.assertEqual(identities, ['boot-a:1:3'])

    def test_gap_reset_and_counter(self) -> None:
        """Reject stale sustained intervals, counter resets and cross-boot differences."""
        self.save([sample(95)], 0, rules=[RULE])
        self.assertEqual(self.save([sample(95)], 500, rules=[RULE]), [])
        counter = {'id': 'count', 'resource': 'cpu', 'metric': 'Utilization', 'counter': True}
        self.save([sample(10, 'boot-b')], 600, rules=[counter])
        self.assertEqual(self.save([sample(12, 'boot-b')], 630, rules=[counter])[0]['value'], 2)
        self.assertEqual(self.save([sample(1, 'boot-b')], 660, rules=[counter]), [])
        self.assertEqual(self.save([sample(99, 'boot-c')], 690, rules=[counter]), [])

    def test_private_storage_and_lock(self) -> None:
        """Reject shared or linked files, prevent simultaneous collectors and close readers."""
        personal = self.directory / 'majoris-processes' / 'system-history'
        with writer_lock(personal):
            self.assertEqual(personal.parent.stat().st_mode & 0o777, 0o700)
        self.save([sample(1)], 0)
        path = self.directory / DATABASE
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        with writer_lock(self.directory), self.assertRaises(BlockingIOError):
            with writer_lock(self.directory):
                self.fail('Second writer obtained the lock')
        path.chmod(0o644)
        with self.assertRaises(PermissionError):
            query(self.directory, 'metrics', 0, 60, 10)
        path.unlink()
        path.symlink_to(self.directory / 'other')
        with self.assertRaises(PermissionError):
            with connection(self.directory, write=True):
                self.fail('Accepted symlink database')

    def test_shared_personal_directory_validation(self) -> None:
        """Validate the same parent for every personal history writer and reader."""
        parent = self.directory / 'majoris-processes'
        system = parent / 'system-history'
        exits = parent / 'exit-history'
        with self.assertRaises(FileNotFoundError):
            private_directory(system, False)
        self.assertFalse(parent.exists())
        private_directory(system, True)
        app_directory(parent)
        private_directory(exits, True)
        for child in (system, exits):
            self.assertEqual(private_directory(child, False), child)
        parent.chmod(0o755)
        for child in (system, exits):
            for write in (False, True):
                with self.assertRaises(PermissionError):
                    private_directory(child, write)
        with self.assertRaises(PermissionError):
            app_directory(parent)
        self.assertEqual(parent.stat().st_mode & 0o777, 0o755)
        parent.chmod(0o700)
        target = parent.with_name('redirected')
        parent.rename(target)
        parent.symlink_to(target, target_is_directory=True)
        for child in (system, exits):
            for write in (False, True):
                with self.assertRaises(PermissionError):
                    private_directory(child, write)
        with self.assertRaises(PermissionError):
            app_directory(parent)
        self.assertTrue(parent.is_symlink())

    def test_personal_directory_owner_and_child_validation(self) -> None:
        """Reject foreign ownership and linked leaves without creating or repairing storage."""
        parent = self.directory / 'majoris-processes'
        parent.mkdir(mode=0o700)
        child = parent / 'system-history'
        with patch('private_storage.os.geteuid', return_value=os.geteuid() + 1):
            with self.assertRaises(PermissionError):
                private_directory(child, True)
            with self.assertRaises(PermissionError):
                app_directory(parent)
        self.assertFalse(child.exists())
        target = self.directory / 'target'
        target.mkdir(mode=0o700)
        child.symlink_to(target, target_is_directory=True)
        with self.assertRaises(PermissionError):
            private_directory(child, True)
        with self.assertRaises(PermissionError):
            private_directory(child, False)
        self.assertTrue(child.is_symlink())

    def test_configuration(self) -> None:
        """Reject invalid thresholds, duplicated IDs and impossible retention periods."""
        path = self.directory / 'rules.json'
        path.write_text(json.dumps({'rules': [RULE], 'retention_seconds': {'5': 60}}))
        self.assertEqual(configuration(path)[0][5], 60)
        for data in ({'rules': [RULE, RULE]}, {'retention_seconds': {'5': -1}},
                     {'rules': [{**RULE, 'recover': 100}]}):
            path.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                configuration(path)

    def test_provider_translation(self) -> None:
        """Preserve workload identities, pressure, service failure and safe capacity metrics."""
        snapshot = {'rows': [sample(15), {'resource': 'gpu:one', 'metric': 'Dedicated memory used',
                                         'value': 10, 'unit': 'B'},
                             {'resource': 'gpu:one', 'metric': 'Dedicated memory total',
                              'value': 20, 'unit': 'B'}]}
        self.assertIn(50, [row['value'] for row in host_rows(snapshot, 'boot')])
        workload = {'rows': [{'path': '/system.slice/test.service', 'identity': 'boot:1:2',
                              'memory.current': 200, 'cpu.pressure': {'some_avg10': 4}}]}
        rows = workload_rows(workload)
        self.assertTrue(any(row['value'] == 4 and row['identity'] == 'boot:1:2' for row in rows))
        services = {'rows': [{'name': 'test.service', 'scope': 'system', 'state': 'failed'}]}
        self.assertEqual(service_rows(services, 'boot')[0]['value'], 1)
        storage = {'rows': [{'resource': 'mount:/', 'metric': 'Capacity', 'value': 100},
                            {'resource': 'mount:/', 'metric': 'Available', 'value': 20}]}
        self.assertEqual(storage_rows(storage, 'boot')[0]['value'], 80)

    def test_complete_cycle(self) -> None:
        """Retain host, workload and service observations with partial provider coverage."""
        state = self.directory / 'state'
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        performance = {'rows': [sample(50)], 'warning': 'host fixture',
                       'observed_realtime_us': time.time_ns() // 1000,
                       'monotonic_us': time.monotonic_ns() // 1000}

        def fixture(arguments, kind, backend=None, timeout=None):
            """Provide deterministic native/cgroup snapshots and a failed storage provider."""
            if kind == 'workloads':
                return {'rows': [{'path': '/test.service', 'identity': boot+':1:2',
                                  'memory.current': 2048}], 'warning': ''}
            if kind == 'services':
                return {'rows': [{'scope': 'system', 'name': 'test.service',
                                  'state': 'failed'}], 'warning': ''}
            if kind == 'accelerators':
                return {'rows': [{'resource': 'nvidia:test', 'metric': 'Volatile double-bit ECC errors',
                                  'unit': 'errors', 'value': '3'}], 'warning': ''}
            raise ValueError('fixture missing storage provider')

        with patch.dict(os.environ, {'XDG_STATE_HOME': str(state)}):
            with contextlib.redirect_stderr(io.StringIO()):
                events = collect_cycle(performance, fixture, Path('/workload'),
                                       Path('/system'), 'personal', 30, vendor_health=True)
            self.assertEqual(events[0]['state'], 'active')
            path = state / 'majoris-processes/system-history'
            rows, warning = query(path, 'metrics', 0, 60, 2048)
            self.assertIn('storage unavailable', warning)
            values = {(row['resource'], row['metric']): row['value'] for row in rows}
            self.assertEqual(values['cpu', 'Utilization'], 50)
            self.assertEqual(values['workload:/test.service', 'Memory'], 2048)
            self.assertEqual(values['service:system:test.service', 'Failed'], 1)
            self.assertEqual(values['nvidia:test', 'Volatile double-bit ECC errors'], 3)

    def test_journal_privacy(self) -> None:
        """Classify kernel records without exporting their original message contents."""
        rows = journal_summary('{"MESSAGE":"Out of memory: secret-process"}\n'
                               '{"MESSAGE":"hardware error: private-host"}\ninvalid')
        self.assertNotIn('secret-process', str(rows))
        self.assertNotIn('private-host', str(rows))
        self.assertEqual({row['metric']: row['value'] for row in rows}['OOM-related records'], 1)

    def test_cli_export_and_query(self) -> None:
        """Use the installed protocol contract, escaped labels and private personal history."""
        self.save([sample(1)], 0)
        stream = io.StringIO()
        commands.render_metrics({'rows': [{'resource': 'a"b\\c\n', 'value': 1,
                                           'observed': self.now}], 'warning': ''}, stream)
        self.assertIn(r'a\"b\\c\n', stream.getvalue())
        with patch.object(commands, 'collect', return_value={'rows': [], 'warning': ''}) as collect:
            with contextlib.redirect_stdout(io.StringIO()):
                commands.execute(commands.parser().parse_args(
                    ['metrics', '--scope', 'system', '--format', 'prometheus']))
            self.assertIn('--scope', collect.call_args.args[0])
        # Run the real read-only helper against a personal database in an isolated XDG home.
        state = self.directory / 'state'
        path = state / 'majoris-processes/system-history'
        with connection(path, write=True) as database:
            record(database, [sample(20)], int(time.time()), 'live', TIERS, '', [], 30)
        env = dict(os.environ, XDG_STATE_HOME=str(state))
        output = subprocess.check_output([sys.executable, '-B', str(ROOT / 'src/system/system_main.py'),
                                          'system-history'], env=env, timeout=15)
        self.assertEqual(json.loads(output)['rows'][0]['value'], 20)


if __name__ == '__main__':
    unittest.main()
