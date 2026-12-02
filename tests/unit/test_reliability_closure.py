"""Reproduce reliability defects in bounded socket pages, rates and health recovery."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('system', 'history', 'cli')]

import commands
import connections
from history_monitor import failed_recovery_candidates, service_rows
from observations import Budget, MAX_READ_BYTES
from pid_network import PayloadSnapshot
from runtime_history import runtime_series
from sampling import ProcessObservation, Snapshot, aggregate, completed_payload_lifetimes
from system_history import TIERS, connection, query, record
from system_main import collect, parser


class ReliabilityClosureTests(unittest.TestCase):
    """Exercise real provider and history paths without privileged host mutations."""

    def test_oversized_socket_table(self) -> None:
        """Page all records from a table larger than the former four-MiB read cap."""
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            net = proc / '123/net'
            net.mkdir(parents=True)
            count = 24000
            with (net / 'tcp').open('w') as stream:
                stream.write('header\n')
                for inode in range(count, 0, -1):
                    stream.write(f'0: 0100007F:0050 00000000:0000 0A 00000000:00000000 '
                                 f'00:00000000 00000000 1000 0 {inode} ' + '0 ' * 60 + '\n')
            self.assertGreater((net / 'tcp').stat().st_size, MAX_READ_BYTES)
            namespace = 'net:[123]'
            seen = []
            cursor = None
            with patch.object(connections, 'identity', return_value=(namespace, 1)), \
                    patch.object(connections, 'discover', return_value=(
                        {namespace: [(net.parent, 1)]}, [])):
                for _ in range(3):
                    page = {}
                    rows = connections.inventory(proc, Budget(15), 10000, after=cursor, page=page)
                    seen.extend(row['inode'] for row in rows)
                    cursor = page['next_after']
                self.assertEqual(seen, list(range(1, count + 1)))
                self.assertIsNone(cursor)

    def test_incomplete_socket_scan(self) -> None:
        """Do not advance an ordered cursor past an incompletely scanned table."""
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            net = proc / '123/net'
            net.mkdir(parents=True)
            (net / 'tcp').write_text('header\n' + 'x' * (connections.MAX_SOCKET_LINE + 1))
            namespace = 'net:[123]'
            with patch.object(connections, 'identity', return_value=(namespace, 1)), \
                    patch.object(connections, 'discover', return_value=(
                        {namespace: [(net.parent, 1)]}, [])):
                page = {}
                rows = connections.inventory(proc, Budget(), 10, page=page)
                self.assertEqual(rows, [])
                self.assertIsNone(page['next_after'])
                self.assertTrue(page['coverage_incomplete'])

    def test_component_continuity(self) -> None:
        """Reject changed device sets, hidden per-device resets and reused interface names."""
        item = {'runtime': 'docker', 'target': 'target', 'identity': 'verified', 'pid': 10,
                'start_time_ticks': '20', 'started': 'start', 'cgroup': '/group',
                'accounting': {'group_identity': '1:2',
                               'io.stat': '8:0 rbytes=100 wbytes=200\n8:16 rbytes=400 wbytes=500',
                               'io_device_identities': {'8:0': 'disk-a', '8:16': 'disk-b'}},
                'network_namespace': '1:2', 'namespace_network_counters': {
                    'eth0': {'rx_bytes': 100, 'tx_bytes': 200, 'interface_identity': 'if-a'}}}
        progress = {}
        with closing(sqlite3.connect(':memory:')) as database:
            database.execute('CREATE TABLE latest (resource,identity,metric,unit,value,observed)')
            first = runtime_series({'rows': [item]}, 'boot', database, 100, progress)
            self.assertFalse(any(row['metric'].endswith('rate') for row in first))
            item['accounting']['io.stat'] = '8:0 rbytes=110 wbytes=220\n8:16 rbytes=430 wbytes=540'
            item['namespace_network_counters']['eth0'].update(rx_bytes=120, tx_bytes=240)
            second = runtime_series({'rows': [item]}, 'boot', database, 102, progress)
            rates = {row['metric']: row['value'] for row in second if row['unit'] == 'B/s'}
            self.assertEqual(rates['Host read bytes rate'], 20)
            self.assertEqual(rates['Host write bytes rate'], 30)
            self.assertEqual(rates['Shared namespace 1:2 eth0 rx bytes rate'], 10)
            item['accounting']['io.stat'] = '8:0 rbytes=1 wbytes=1\n8:16 rbytes=100000 wbytes=100000'
            item['namespace_network_counters']['eth0']['interface_identity'] = 'if-b'
            third = runtime_series({'rows': [item]}, 'boot', database, 104, progress)
            self.assertFalse(any(row['unit'] == 'B/s' for row in third))
            item['accounting']['io.stat'] = '8:16 rbytes=200000 wbytes=200000'
            del item['namespace_network_counters']['eth0']['interface_identity']
            fourth = runtime_series({'rows': [item]}, 'boot', database, 106, progress)
            self.assertFalse(any(row['unit'] == 'B/s' for row in fourth))
            self.assertTrue(any(row['metric'] == 'Host read bytes' for row in fourth))

    def test_active_incident_reconciliation(self) -> None:
        """Track distinct active states outside the limited event page and remove recoveries."""
        rules = [{'id': 'custom-service', 'resource': 'service:*', 'metric': 'Failed',
                  'above': 1, 'recover': 0, 'seconds': 0}]
        rows = [{'resource': f'service:system:{name}.service', 'identity': 'boot',
                 'metric': 'Failed', 'unit': 'state', 'value': 1} for name in ('one', 'two')]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with connection(path, write=True) as database:
                record(database, rows, 100, 'one', TIERS, '', rules, 30, boot='boot')
                self.assertEqual(failed_recovery_candidates(database, 'boot', rules),
                                 {'one.service', 'two.service'})
                health = []
                service_rows({'rows': [{'name': 'one.service', 'scope': 'system',
                                        'state': 'inactive'}]}, 'boot',
                             failed_recovery_candidates(database, 'boot', rules), health=health)
                self.assertEqual(health[0]['value'], 0)
                unknown = []
                service_rows({'rows': [{'name': 'two.service', 'scope': 'system',
                                        'state': None}]}, 'boot', {'two.service'}, health=unknown)
                self.assertEqual(unknown, [])
            page = {}
            events, _ = query(path, 'system-events', 0, 60, 1, incidents=page)
            self.assertEqual(len(events), 1)
            self.assertEqual(page['active_incidents'][0]['count'], 2)
            before = page['active_incidents'][0]['digest']
            with connection(path, write=True) as database:
                record(database, health, 130, 'two', TIERS, '', rules, 30, boot='boot')
            query(path, 'system-events', 0, 60, 1, incidents=page)
            self.assertEqual(page['active_incidents'][0]['count'], 1)
            self.assertNotEqual(page['active_incidents'][0]['digest'], before)
            with connection(path, write=True) as database:
                record(database, [{**rows[1], 'value': 0}], 160, 'three', TIERS,
                       '', rules, 30, boot='boot')
            query(path, 'system-events', 0, 60, 1, incidents=page)
            self.assertEqual(page['active_incidents'], [])
            with patch('system_main.directory_for', return_value=path):
                result = collect(parser().parse_args(['system-events', '--include-incidents']))
                self.assertEqual(result['active_incidents'], [])

    def test_departed_payload(self) -> None:
        """Charge only known departed lifetimes, without CPU or memory estimates."""
        process = ProcessObservation(42, 99, '/test', 'app:test', 'Test', 100, 4096, 0, 0)
        before = Snapshot(100, 100, {42: process}, payload=PayloadSnapshot('a', 1000000, {(42, 99): (10, 20)}))
        after = Snapshot(105, 105, {}, payload=PayloadSnapshot('a', 6000000, {(42, 99): (30, 50)}),
                         completed_payload={(42, 99)})
        result = aggregate(before, after)[0]
        self.assertEqual((result.payload_received, result.payload_sent), (20, 30))
        self.assertEqual((result.cpu, result.runtime, result.rss_duration), (0, 0, 0))
        self.assertIsNone(result.energy)
        self.assertEqual(aggregate(before, replace(after, completed_payload=set())), [])
        self.assertEqual(aggregate(before, replace(after, processes={42: replace(process, start=100)})), [])
        self.assertEqual(aggregate(before, replace(after, payload=replace(after.payload, generation='b'))), [])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / '42').mkdir()
            self.assertEqual(completed_payload_lifetimes(root, after.payload), set())
            (root / '42').rmdir()
            self.assertEqual(completed_payload_lifetimes(root, after.payload), {(42, 99)})

    def test_incident_forwarding(self) -> None:
        """Forward the additive JSON incident option without modifying normal event queries."""
        args = commands.parser().parse_args(['system-events', '--include-incidents', '--format', 'json'])
        with patch.object(commands, 'collect', return_value={'rows': [], 'warning': ''}) as helper, \
                patch.object(commands, 'render'):
            commands.execute(args)
        self.assertIn('--include-incidents', helper.call_args.args[0])
        with self.assertRaises(ValueError):
            collect(parser().parse_args(['storage', '--include-incidents']))


if __name__ == '__main__':
    unittest.main()
