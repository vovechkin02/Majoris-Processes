"""Qualify fair collection, private cross-process reuse and bounded continuation."""

import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
for component in ('cli', 'system', 'workloads', 'diagnostics'):
    sys.path.insert(0, str(ROOT / 'src' / component))

import commands
from diagnostics_main import search_page
from health import collection_settings
from history_monitor import host_rows, rotate, service_rows, storage_rows
from observations import Budget
import service_admin
from system_history import connection, record, TIERS
import workloads_main


class CollectionTests(unittest.TestCase):
    """Exercise provider selection and actual private storage without mutating the host."""

    def test_cgroup_pages(self) -> None:
        """Visit nested and similarly prefixed paths exactly once across small pages."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'cgroup.controllers').touch()
            for name in ('a/child', 'a-2', 'b/child/deep', 'z'):
                (root / name).mkdir(parents=True)
            expected, _ = workloads_main.scan(root, 'boot')
            found = []
            after = None
            with patch.object(workloads_main, 'ROOT', root), \
                    patch.object(workloads_main, 'boot_identity', return_value='boot'), \
                    patch.object(workloads_main.time, 'sleep'):
                for _ in range(20):
                    page = workloads_main.inventory('/', 2, after=after)
                    found.extend(row['path'] for row in page['rows'])
                    after = page['next_after']
                    if after is None:
                        break
            self.assertEqual(found, [row['path'] for row in expected])
            with self.assertRaises(ValueError):
                workloads_main.scan(root, 'boot', '/a', 2, '/b')
            with self.assertRaises(ValueError):
                workloads_main.scan(root, 'boot', '/', 2, '/a/../b')

    def test_service_pages(self) -> None:
        """Continue after exact names, including units whose details are inaccessible."""
        names = [f'worker-{index:03}.service' for index in range(170)]
        with patch.object(service_admin, 'invoke', return_value='\n'.join(names)), \
                patch.object(service_admin, 'unit_details', side_effect=lambda name, *_:
                             {} if name == names[5] else {'Id': name, 'LoadState': 'loaded'}):
            page = {}
            first = service_admin.inventory('service-details', False, Budget(), page=page)
            self.assertEqual(page['next_after'], names[127])
            second = service_admin.inventory('service-details', False, Budget(),
                                             after=page['next_after'], page=page)
            self.assertIsNone(page['next_after'])
            self.assertEqual([row['target'] for row in first + second],
                             [name for name in names if name != names[5]])

    def test_rotation(self) -> None:
        """Cover all 600 keys without repeats within a stable rotation."""
        items = [{'name': f'unit-{index:04}'} for index in range(600)]
        cursor = ''
        found = []
        for _ in range(5):
            page, cursor = rotate(items, lambda item: item['name'], 128, cursor)
            found.extend(page)
        self.assertEqual(found, items)
        self.assertEqual(cursor, '')

    def test_provider_rotation(self) -> None:
        """Keep host totals while rotating device, service and capacity observations."""
        progress = {}
        snapshot = {'rows': [{'resource': 'cpu', 'metric': 'Utilization', 'value': 5,
                              'unit': '%'}] + [
            {'resource': f'disk:{index}', 'metric': 'Utilization', 'value': 5, 'unit': '%'}
            for index in range(15)]}
        seen = set()
        cursor = ''
        for _ in range(5):
            selected = host_rows(snapshot, 'boot', 4, ['disk:*'], cursor, progress)
            self.assertIn('cpu', {row['resource'] for row in selected})
            seen.update(row['resource'] for row in selected)
            cursor = progress['host']
        self.assertEqual(len(seen), 16)
        services = {'rows': [{'scope': 'system', 'name': f'{index:02}.service',
                              'state': 'active'} for index in range(6)]}
        first = service_rows(services, 'boot', limit=3, progress=progress)
        second = service_rows(services, 'boot', limit=3, cursor=progress['service'])
        self.assertEqual(len({row['resource'] for row in first + second}), 6)
        storage = {'rows': [{'resource': f'mount:/{index}', 'metric': 'Inodes used',
                             'value': 10} for index in range(6)]}
        first = storage_rows(storage, 'boot', 3, progress=progress)
        second = storage_rows(storage, 'boot', 3, cursor=progress['storage'])
        self.assertEqual(len({row['resource'] for row in first + second}), 6)

    def test_configuration_and_atomic_progress(self) -> None:
        """Validate budgets and persist progress only when the sample is committed."""
        self.assertEqual(collection_settings({'workload_limit': 3})['workload_limit'], 3)
        for invalid in ({'workload_path': '/a/../b'}, {'host_limit': 481},
                        {'devices': []}, {'services': [1]}):
            with self.assertRaises(ValueError):
                collection_settings(invalid)
        with tempfile.TemporaryDirectory() as directory:
            with connection(Path(directory), write=True) as database:
                record(database, [], int(time.time()), 'token', TIERS, '', [], 30,
                       {'workload': '/a'})
                record(database, [], int(time.time()), 'token', TIERS, '', [], 30,
                       {'workload': '/b'})
                self.assertEqual(database.execute("SELECT value FROM metadata WHERE "
                                                  "key='rotation:workload'").fetchone()[0], '/a')

    def test_private_reuse(self) -> None:
        """Reuse a fresh same-context file and fall back on namespace mismatch or staleness."""
        with tempfile.TemporaryDirectory() as directory:
            with patch.dict(os.environ, {'XDG_STATE_HOME': directory}):
                path = commands.personal_cache('performance')
                path.parent.mkdir(mode=0o700, parents=True)
                snapshot = {'schema_version': 1, 'kind': 'performance', 'warning': '',
                            'rows': [], 'monotonic_us': time.monotonic_ns() // 1000,
                            'observed_realtime_us': time.time_ns() // 1000,
                            'shared_context': commands.shared_context()}
                commands.publish(path, snapshot)
                with patch.object(commands, 'collect', return_value={'live': True}) as live:
                    result = commands.shared_observation(['performance'], 'performance', 45)
                    self.assertEqual(result['source'], 'personal-monitor')
                    self.assertNotIn('shared_context', result)
                    live.assert_not_called()
                    with patch.object(commands, 'shared_context', return_value={}):
                        self.assertEqual(commands.shared_observation(
                            ['performance'], 'performance', 45), {'live': True})
                    snapshot['monotonic_us'] -= 90_000_000
                    commands.publish(path, snapshot)
                    self.assertEqual(commands.shared_observation(
                        ['performance'], 'performance', 45), {'live': True})
                    self.assertEqual(live.call_count, 2)

    def test_no_system_process_sharing(self) -> None:
        """Reject publication of a system-wide process cache before any collection."""
        with patch.object(commands, 'collect') as collect:
            with self.assertRaises(ValueError):
                commands.monitor(Path('/unused'), 30, once=True, history_scope='system',
                                 share_processes=True)
            collect.assert_not_called()

    def test_diagnostic_pages(self) -> None:
        """Exercise real procfs PID continuation and validate page arguments."""
        first = search_page('unlikely-processes-fixture-name', limit=1)
        if first['next_after'] is not None:
            second = search_page('unlikely-processes-fixture-name', first['next_after'], 1)
            if second['next_after'] is not None:
                self.assertGreater(second['next_after'], first['next_after'])
        with self.assertRaises(ValueError):
            search_page('test', -1)
        with self.assertRaises(ValueError):
            search_page('test', limit=5000)


if __name__ == '__main__':
    unittest.main()
