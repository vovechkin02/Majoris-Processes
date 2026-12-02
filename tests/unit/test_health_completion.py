"""Verify retained availability, event privacy, exact history and personal rule edits."""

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
for component in ('system', 'cli'):
    sys.path.insert(0, str(ROOT / 'src' / component))

import commands
from health import DEFAULT_RULES
from health_config import load, save
from health_events import journal_events, link_observations, restart_observations
from observations import Budget
from system_diagnostics import boot_report
from system_history import connection, query, record, TIERS


class HealthCompletionTests(unittest.TestCase):
    """Exercise persistent records and read-only providers using deterministic fixtures."""

    def test_availability_and_atomic_events(self) -> None:
        """Keep heartbeat gaps and boot changes explicit, with no duplicate token events."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            now = int(time.time()) - 1000
            with connection(path, write=True) as database:
                for offset, boot in ((0, 'a'), (30, 'a'), (400, 'b'), (400, 'b')):
                    rows = [{'resource': 'monitor', 'metric': 'Collector heartbeat', 'unit': 'state',
                             'identity': boot, 'value': 1}]
                    record(database, rows, now+offset, str(offset), TIERS, '', [], 30,
                           observed_events=[{'observed': now+offset, 'resource': 'kernel journal',
                                             'metric': 'Storage warning', 'state': 'observed',
                                             'value': 1, 'detail': 'Classified'}] if offset == 400 else [],
                           boot=boot)
            rows, note = query(path, 'system-availability', 0, 5, 20)
            self.assertEqual(len(rows), 3)
            self.assertIn('not continuous uptime', note)
            events, _ = query(path, 'system-events', 0, 60, 20)
            self.assertEqual({event['metric'] for event in events},
                             {'Monitoring gap', 'Boot identity changed', 'Storage warning'})
            self.assertEqual(len(events), 3)
            self.assertEqual(next(event['value'] for event in events
                                  if event['metric'] == 'Monitoring gap'), 370)

    def test_exact_series(self) -> None:
        """Select one resource/metric/lifetime/unit and preserve absent buckets."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with connection(path, write=True) as database:
                for offset, boot in ((0, 'a'), (120, 'a'), (180, 'b')):
                    rows = [{'resource': 'memory', 'metric': 'Utilization', 'identity': boot,
                             'value': 20, 'unit': '%'}, {'resource': 'memory', 'metric': 'Used',
                             'identity': boot, 'value': 100, 'unit': 'B'}]
                    record(database, rows, 3600+offset, str(offset), TIERS, '', [], 30)
            rows, _ = query(path, 'system-history', 0, 60, 20,
                            series=('memory', 'Utilization', 'a', '%'))
            self.assertEqual([row['observed'] for row in rows], [3720, 3600])
            self.assertEqual([row['count'] for row in rows], [1, 1])

    def test_journal_cursor(self) -> None:
        """Baseline without replay, classify new records and detect a lost cursor."""
        def item(cursor: str, message: str) -> str:
            """Build a journal JSON line without requiring a running journal."""
            return json.dumps({'__CURSOR': cursor, '__REALTIME_TIMESTAMP': '123000000',
                               '_BOOT_ID': 'boot', 'MESSAGE': message})

        first = item('first', 'warning secret')
        events, cursor, _ = journal_events(first, '', 'boot')
        self.assertFalse(events)
        text = first + '\n' + item('second', 'out of memory: private process')
        events, newest, _ = journal_events(text, cursor, 'boot')
        self.assertEqual([event['metric'] for event in events], ['OOM warning'])
        self.assertNotIn('private process', str(events))
        self.assertFalse(journal_events(text, newest, 'boot')[0])
        self.assertIn('gap', journal_events(text, 'lost', 'boot')[2])
        self.assertFalse(journal_events(text, cursor, 'other')[0])

    def test_link_state(self) -> None:
        """Ignore administratively down and unknown-carrier interfaces."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name, flags, carrier, index in (('eth0', '0x1', '0', '2'),
                                                ('eth1', '0x0', '0', '3'),
                                                ('lo', '0x1', '1', '1'),
                                                ('eth2', '0x1', '', '4'),
                                                ('eth3', '0x1', '1', '5')):
                interface = root / 'class/net' / name
                interface.mkdir(parents=True)
                for field, value in (('flags', flags), ('carrier', carrier), ('ifindex', index)):
                    (interface / field).write_text(value)
            rows = link_observations(root, Budget(), 'boot')
            self.assertEqual({row['resource']: row['value'] for row in rows},
                             {'network:eth0': 1, 'network:eth3': 0})

    def test_restart_counter(self) -> None:
        """Accept only exact loaded service names and generate counter-increase events."""
        with patch('health_events.invoke', return_value='Id=a.service\nLoadState=loaded\n'
                   'NRestarts=3\n\nId=b.service\nLoadState=not-found\nNRestarts=9\n'):
            rows = restart_observations(['a.service', 'b.service'], 'boot', Budget())
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['value'], 3)
        rule = next(rule for rule in DEFAULT_RULES if rule['id'] == 'service-restarts')
        with tempfile.TemporaryDirectory() as directory:
            with connection(Path(directory), write=True) as database:
                record(database, [{**rows[0], 'value': 1}], 100, 'a', TIERS, '', [rule], 30)
                events = record(database, rows, 130, 'b', TIERS, '', [rule], 30)
                self.assertEqual(events[0]['value'], 2)
                self.assertFalse(record(database, [{**rows[0], 'value': 0}], 160, 'c',
                                        TIERS, '', [rule], 30))

    def test_personal_config(self) -> None:
        """Reject invalid edits and symlinks without modifying the prior configuration."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'majoris-processes/alerts.json'
            defaults = load(path)
            self.assertFalse(defaults['collection']['kernel_events'])
            saved = save(path, b'{"rules":[],"collection":{"kernel_events":true}}')
            self.assertTrue(saved['collection']['kernel_events'])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            original = path.read_bytes()
            for invalid in (b'{"rules":"invalid"}', b'{"collection":{"kernel_events":1}}',
                            b'x' * 65537):
                with self.assertRaises(ValueError):
                    save(path, invalid)
                self.assertEqual(path.read_bytes(), original)
            path.unlink()
            path.symlink_to(Path(directory) / 'other')
            with self.assertRaises(PermissionError):
                save(path, b'{}')

    def test_boot_report(self) -> None:
        """Keep timing and valid unit activation records with explicit parallelism context."""
        with patch('runtime_commands.invoke', side_effect=['Startup finished in 1s',
                                                           '2s a.service\n1s invalid\n']):
            rows = boot_report(Budget())
        self.assertEqual([row['metric'] for row in rows], ['Startup timing', 'Activation duration'])
        self.assertIn('parallel', rows[1]['detail'])

    def test_helper_and_cli_routes(self) -> None:
        """Verify real helper edits, confirmation and CLI exact-series argument forwarding."""
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, XDG_CONFIG_HOME=directory)
            helper = [sys.executable, '-B', str(ROOT / 'src/system/system_main.py')]
            result = subprocess.run(helper+['health-config-save'], input=b'{}', env=env,
                                    capture_output=True, timeout=15)
            self.assertNotEqual(result.returncode, 0)
            output = subprocess.check_output(helper+['health-config-save', '--yes'],
                                             input=b'{"rules":[]}', env=env, timeout=15)
            self.assertEqual(json.loads(json.loads(output)['rows'][0]['value'])['rules'], [])
        args = commands.parser().parse_args(['system-history', '--series-resource', 'cpu',
                                            '--series-metric', 'Utilization', '--series-identity',
                                            'boot', '--series-unit', '%', '--format', 'json'])
        with patch.object(commands, 'collect', return_value={'rows': [], 'warning': ''}) as collect, \
                patch.object(commands, 'render'):
            commands.execute(args)
        self.assertIn('--series-resource=cpu', collect.call_args.args[0])
        self.assertIn('--series-unit=%', collect.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
