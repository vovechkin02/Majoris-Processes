"""Verify explicit history semantics and deadline-aware workload alert scheduling."""

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/system'))
from health import continuity_window
from history_monitor import (collect_cycle, schedule_health_targets,
                             sustained_deadlines, targeted_workload_health)
from measurement_catalog import (CUMULATIVE_COUNTER, GAUGE, INTERVAL_COUNTER,
                                 INTERVAL_SAMPLE, RATE, UNKNOWN, measurement_kind,
                                 weighted_eligible)
from system_history import TIERS, connection, query, record

BOOT = 'fixture-boot'
IDENTITY = BOOT + ':1:2'


def rules_for(count: int, duration: int = 90) -> list[dict]:
    """Build independently addressable sustained workload threshold rules."""
    return [{'id': f'workload-{index:02}', 'resource': f'workload:/target/{index:02}',
             'metric': 'Memory', 'above': 100, 'recover': 80, 'seconds': duration}
            for index in range(count)]


def memory_row(resource: str, value: int, identity: str = IDENTITY) -> dict:
    """Build a measured cgroup gauge for the chosen lifetime."""
    return {'resource': resource, 'identity': identity, 'metric': 'Memory',
            'unit': 'B', 'value': value}


class MonitoringCorrectnessTests(unittest.TestCase):
    """Exercise weighted storage compatibility and bounded scheduling behavior."""

    def test_explicit_measurement_kinds(self) -> None:
        """Distinguish equally dimensioned values according to provider semantics."""
        cases = (
            ('runtime:docker:x', 'Host memory', 'B', GAUGE, True),
            ('runtime:docker:x', 'Host read bytes', 'B', CUMULATIVE_COUNTER, False),
            ('runtime:docker:x', 'Host write bytes rate', 'B/s', RATE, True),
            ('runtime:docker:x', 'Guest CPU time', 'ns', CUMULATIVE_COUNTER, False),
            ('runtime:docker:x', 'Shared namespace net:[1] eth0 rx bytes', 'B',
             CUMULATIVE_COUNTER, False),
            ('runtime:docker:x', 'Shared namespace net:[1] eth0 rx bytes rate', 'B/s',
             RATE, True),
            ('network:eth0', 'Total received', 'B', CUMULATIVE_COUNTER, False),
            ('network:eth0', 'Receive', 'B/s', RATE, True),
            ('workload-ip:/x.service', 'Received IP bytes', 'counter', CUMULATIVE_COUNTER, False),
            ('workload:/x', 'OOM kills', 'counter', CUMULATIVE_COUNTER, False),
            ('uid:1000', 'Observed proportional memory', 'bytes', GAUGE, True),
            ('hardware:host', 'cycles (one-second sample)', 'events', INTERVAL_COUNTER, False),
            ('hardware:host', 'Instructions per cycle', 'ratio', INTERVAL_SAMPLE, False),
            ('powercap:0', 'Energy counter', 'J', CUMULATIVE_COUNTER, False),
            ('battery:BAT0', 'Energy remaining', 'Wh', GAUGE, True),
            ('sensor:energy', 'Reading', 'J', CUMULATIVE_COUNTER, False),
            ('nvidia:GPU-a:nvlink:1', 'Tx payload bytes', 'bytes', CUMULATIVE_COUNTER, False),
            ('nvidia:GPU-a:nvlink:1', 'CRC errors', 'events', CUMULATIVE_COUNTER, False),
            ('accel:0000:00:01.0', 'NPU busy time', 'us', CUMULATIVE_COUNTER, False),
            ('accel:0000:00:01.0', 'NPU resident buffer bytes', 'bytes', GAUGE, True),
            ('cpu0', 'Core thermal throttle events', '', CUMULATIVE_COUNTER, False),
            ('cpu', 'Utilization', '%', RATE, True),
            ('future:device', 'Memory', 'B', UNKNOWN, False),
            ('runtime:docker:x', 'Future byte counter', 'B', UNKNOWN, False),
        )
        for resource, name, unit, kind, weighted in cases:
            with self.subTest(resource=resource, metric=name):
                self.assertEqual(measurement_kind(resource, name, unit), kind)
                self.assertEqual(weighted_eligible(resource, name, unit), weighted)

    def test_weighted_runtime_and_legacy_filter(self) -> None:
        """Exclude new and previously misclassified derived counter rows before limits."""
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            resource = 'runtime:docker:example'
            series = [(name, unit) for name, unit in (
                ('Host memory', 'B'), ('Host read bytes', 'B'),
                ('Host write bytes', 'B'), ('Host read bytes rate', 'B/s'),
                ('Shared namespace net:[1] eth0 rx bytes', 'B'),
                ('Shared namespace net:[1] eth0 rx bytes rate', 'B/s'),
                ('Future bytes', 'B'))]
            with connection(directory, write=True) as database:
                for stamp, factor in ((3600, 1), (3630, 10)):
                    rows = [{'resource': resource, 'identity': BOOT, 'metric': name,
                             'unit': unit, 'value': (4096 if name == 'Host memory' else
                                                    100 * factor)}
                            for name, unit in series]
                    record(database, rows, stamp, f'{BOOT}:{stamp*1000000}', TIERS,
                           '', [], 30, boot=BOOT)
                weighted_names = {item[0] for item in database.execute(
                    'SELECT DISTINCT metric FROM weighted_samples')}
                self.assertEqual(weighted_names, {'Host memory', 'Host read bytes rate',
                                                  'Shared namespace net:[1] eth0 rx bytes rate'})
                # Simulate old 0.33.0 derived rows, including newer buckets that would
                # otherwise consume the query limit ahead of valid observations.
                for stamp in (3660, 3720, 3780):
                    database.execute('INSERT INTO weighted_samples VALUES (?,?,?,?,?,?,1,?,?,?,?)',
                                     (60, stamp, resource, BOOT, 'Host read bytes', 'B',
                                      30, 3000, 100, 100))
                database.commit()
            weighted, _ = query(directory, 'system-history', 3600, 60, 1,
                                time_weighted=True)
            self.assertEqual(weighted[0]['metric'], 'Host memory')
            self.assertEqual(weighted[0]['value'], 4096)
            self.assertEqual(weighted[0]['measurement_kind'], GAUGE)
            counter_key = (resource, 'Host read bytes', BOOT, 'B')
            gauge_key = (resource, 'Host memory', BOOT, 'B')
            self.assertEqual(query(directory, 'system-history', 3600, 60, 20,
                                   series=counter_key, time_weighted=True)[0], [])
            comparison, warning = query(directory, 'system-history', 3600, 60, 20,
                                        comparison=[counter_key, gauge_key], time_weighted=True)
            self.assertEqual([item['metric'] for item in comparison], ['Host memory'])
            self.assertIn('Series 1: no retained buckets', warning)
            ordinary, _ = query(directory, 'system-history', 3600, 60, 20)
            self.assertEqual({item['metric'] for item in ordinary}, {name for name, _ in series})
            self.assertEqual(next(item for item in ordinary if item['metric'] == 'Host read bytes')
                             ['measurement_kind'], CUMULATIVE_COUNTER)
            with connection(directory) as database:
                self.assertEqual(database.execute('SELECT count(*) FROM weighted_samples '
                                                  'WHERE metric=?', ('Host read bytes',))
                                 .fetchone()[0], 3)

    def test_deadline_priority_and_fairness(self) -> None:
        """Prioritize threatened episodes while visiting every configured target."""
        rules = rules_for(16)
        notes = []
        selected, cursor = schedule_health_targets(rules, '/target/03', notes, 1060, 30,
                                                   {'/target/00': (1090, False),
                                                    '/target/01': (1090, True)}, {}, 30)
        self.assertEqual(selected[:2], ['/target/01', '/target/00'])
        self.assertEqual(selected[2:], ['/target/04', '/target/05'])
        self.assertEqual(cursor, '/target/05')
        self.assertTrue(any('cannot guarantee consecutive observations' in note for note in notes))
        # In an overloaded schedule with permanently urgent active episodes, the
        # reserved discovery slot must still visit every other target.
        visited = set()
        cursor = ''
        for cycle in range(16):
            notes = []
            selected, cursor = schedule_health_targets(
                rules, cursor, notes, 2000 + cycle * 30, 30,
                {f'/target/{index:02}': (1990, True) for index in range(4)}, {}, 30)
            visited.update(selected)
            self.assertEqual(len(set(selected)), 4)
        self.assertEqual(visited, {f'/target/{index:02}' for index in range(16)})
        self.assertTrue(any('deadline at risk' in note for note in notes))

    def test_deadline_recovery_and_configuration(self) -> None:
        """Use only current-rule, current-boot pending or active state for prioritization."""
        rules = rules_for(2, 60)
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            with connection(directory, write=True) as database:
                record(database, [memory_row(rules[0]['resource'], 200)], 1000, 'one',
                       TIERS, '', rules, 30, boot=BOOT)
                self.assertEqual(sustained_deadlines(database, rules, BOOT, 1060, 30),
                                 {'/target/00': (1090, False)})
                record(database, [memory_row(rules[0]['resource'], 200)], 1060, 'two',
                       TIERS, '', rules, 30, boot=BOOT)
                self.assertEqual(sustained_deadlines(database, rules, BOOT, 1090, 30),
                                 {'/target/00': (1150, True)})
                self.assertEqual(sustained_deadlines(database, rules, 'other-boot', 1090, 30), {})
                self.assertEqual(sustained_deadlines(database, rules_for(2, 120), BOOT,
                                                     1090, 30), {})
                notes = []
                self.assertEqual(sustained_deadlines(database, rules, BOOT, 1200, 30, notes),
                                 {'/target/00': (1150, True)})
                self.assertTrue(any('deadline missed' in note for note in notes))
                events = record(database, [memory_row(rules[0]['resource'], 60)], 1200, 'three',
                                TIERS, '', rules, 30, boot=BOOT)
                self.assertEqual([item['state'] for item in events], ['recovered'])
                self.assertEqual(sustained_deadlines(database, rules, BOOT, 1230, 30), {})

    def test_gap_does_not_activate(self) -> None:
        """Do not treat sparse repeated high values as a continuously high condition."""
        rules = rules_for(1, 90)
        with tempfile.TemporaryDirectory() as folder:
            with connection(Path(folder), write=True) as database:
                for stamp in (1000, 1120, 1240, 1360):
                    events = record(database, [memory_row(rules[0]['resource'], 200)],
                                    stamp, str(stamp), TIERS, '', rules, 30, boot=BOOT)
                    self.assertFalse(events)
                self.assertEqual(continuity_window(30), 90)
                notes = []
                self.assertEqual(sustained_deadlines(database, rules, BOOT, 1480, 30, notes), {})
                self.assertTrue(any('deadline missed' in note for note in notes))
                schedule_health_targets(rules, '', notes, 1480, 30, {}, {}, 120)
                self.assertTrue(any('cannot guarantee' in note for note in notes))

    def test_monitor_cycle_persists_deadlines(self) -> None:
        """Reopen committed state each cycle and recover a prioritized off-page incident."""
        rules = rules_for(16, 90)
        boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            config = directory / 'alerts.json'
            config.write_text(json.dumps({'rules': rules}))
            calls = []
            high = True

            def fixture(arguments, kind, backend=None, timeout=None):
                """Expose one high target and healthy peers, all with valid lifetimes."""
                if kind == 'workloads' and arguments[-1].startswith('--path='):
                    path = arguments[-1].removeprefix('--path=')
                    calls[-1].append(path)
                    value = 200 if path == '/target/00' and high else 60
                    return {'rows': [{'path': path, 'identity': boot + ':1:2',
                                      'memory.current': value}], 'warning': ''}
                return {'rows': [], 'warning': ''}

            all_events = []
            with patch.dict(os.environ, {'XDG_STATE_HOME': str(directory / 'state')}), \
                    patch('history_monitor.kernel_rows', return_value=[]), \
                    patch('history_monitor.link_observations', return_value=[]), \
                    contextlib.redirect_stderr(io.StringIO()):
                for cycle in range(8):
                    calls.append([])
                    stamp = 3600 + cycle * 30
                    high = cycle < 5
                    events = collect_cycle({'rows': [], 'warning': '',
                                            'observed_realtime_us': stamp * 1000000,
                                            'monotonic_us': stamp * 1000000}, fixture,
                                           Path('/workload'), Path('/system'), 'personal',
                                           30, config)
                    all_events.extend(events)
            self.assertIn('/target/00', calls[2])
            self.assertEqual([item['state'] for item in all_events
                              if item['resource'] == 'workload:/target/00'],
                             ['active', 'recovered'])
            self.assertTrue(all(len(page) == 4 for page in calls))
            with connection(directory / 'state/majoris-processes/system-history') as database:
                attempts = json.loads(database.execute("SELECT value FROM metadata "
                    "WHERE key='rotation:health-attempts'").fetchone()[0])
                self.assertEqual(set(attempts), {f'/target/{index:02}' for index in range(16)})
                warning = database.execute("SELECT value FROM metadata WHERE key='warning'")
                self.assertIn('cannot guarantee consecutive observations', warning.fetchone()[0])

    def test_unavailable_target_does_not_block_discovery(self) -> None:
        """Retain failed-attempt evidence and disclose missing configured metrics."""
        rules = rules_for(6)
        progress = {}
        notes = []
        calls = []

        def fixture(arguments, kind, backend, timeout):
            """Return no valid measurement for the first target and a missing metric for peers."""
            path = arguments[-1].removeprefix('--path=')
            calls.append(path)
            if path == '/target/00':
                raise OSError('unavailable')
            return {'rows': [{'path': path, 'identity': IDENTITY}], 'warning': ''}

        targeted_workload_health(rules, fixture, Path('/helper'), notes, progress=progress,
                                 observed=1090, deadlines={'/target/00': (1090, True)})
        self.assertEqual(len(calls), 4)
        self.assertIn('/target/00', calls)
        self.assertIn('/target/00', json.loads(progress['health-attempts']))
        self.assertTrue(any('health unavailable' in note for note in notes))
        self.assertTrue(any('health metrics unavailable' in note for note in notes))


if __name__ == '__main__':
    unittest.main()
