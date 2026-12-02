"""Regression coverage for specialist telemetry evidence and administration interfaces."""

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('system', 'cli', 'history', 'workloads')]
from accelerators import (accelerator_metrics, nvlink_topology, nvlink_rates,
                          parse_nvlink_counters, sample_nvlink)
from advanced_accounting import process_numa
from health import collection_settings
from history_monitor import (accelerator_history_rows, accelerator_rows, collect_cycle,
                             MAX_ACCELERATOR_HISTORY_SERIES)
from measurement_catalog import measurement_kind, weighted_eligible
from observations import Budget
from system_history import query
from terminal_monitor import VIEWS, target_arguments
import workloads_main

HEADER = 'GPU 0: Test (UUID: GPU-abcd)\n'
STATUS = HEADER + 'Link 0: 25.781 GB/s\nLink 1: <inactive>'
PEERS = HEADER + 'Link 0: Remote Device 00000000:DC:00.0: Link 15'
DEVICES = 'GPU-abcd, 00000000:01:00.0, 570.12'
RESOURCE = 'nvidia:GPU-abcd:nvlink:0'


class SpecialistClosureTests(unittest.TestCase):
    """Check bounded specialist observations without real-time promotion or hardware."""

    def test_nvlink_rate_identity_and_reset(self) -> None:
        """Reject changed endpoints, inactive links, counter resets and invalid intervals."""
        topology = nvlink_topology(STATUS, PEERS, DEVICES)
        self.assertEqual(list(topology), [RESOURCE])
        before = parse_nvlink_counters(HEADER + 'Link 0: Data Tx: 10 KiB Data Rx: 20 KiB', True)
        after = parse_nvlink_counters(HEADER + 'Link 0: Data Tx: 12 KiB Data Rx: 20 KiB', True)
        rates = nvlink_rates(before, after, topology, topology, 0.5)
        self.assertEqual([(row['metric'], row['value']) for row in rates],
                         [('Tx payload bytes rate', 4096), ('Rx payload bytes rate', 0)])
        self.assertTrue(all(row['device_identity'] == topology[RESOURCE] for row in rates))
        changed = nvlink_topology(STATUS, PEERS.replace('Link 15', 'Link 16'), DEVICES)
        self.assertEqual(nvlink_rates(before, after, topology, changed, 0.5), [])
        self.assertEqual(nvlink_rates(after, before, topology, topology, 0.5), [])
        self.assertEqual(nvlink_rates(before, after, topology, topology, 0), [])
        self.assertEqual(nvlink_topology(STATUS, PEERS, ''), {})
        self.assertEqual(nvlink_topology(STATUS + '\nLink 0: 25.781 GB/s', PEERS, DEVICES), {})

    def test_nvlink_counter_ambiguity(self) -> None:
        """Do not accept ambiguous repeated directions or unknown GPU headers."""
        rows = parse_nvlink_counters(HEADER + 'Link 0: Data Tx: 12 KiB Tx 14 KiB\n'
                                    'GPU 1: unknown\nLink 0: Rx 42 KiB', True)
        self.assertEqual(rows, [])
        rows = parse_nvlink_counters(HEADER + 'Link 0: Tx 18446744073709551615 KiB', True)
        self.assertEqual(rows, [])

    def test_nvlink_query_pair(self) -> None:
        """Exercise real parser orchestration with fixed read-only vendor query fixtures."""
        before = HEADER + 'Link 0: Data Tx: 12 KiB Data Rx: 8 KiB'
        after = HEADER + 'Link 0: Data Tx: 14 KiB Data Rx: 9 KiB'
        replies = [STATUS, PEERS, DEVICES, before, after, STATUS, PEERS, DEVICES]
        with patch('accelerators.vendor_query', side_effect=replies) as query:
            rows = sample_nvlink(Budget())
        self.assertEqual(query.call_count, 8)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(row.get('device_identity') for row in rows))
        self.assertTrue(all(row['value'] > 0 for row in rows if row['unit'] == 'B/s'))
        with patch('accelerators.vendor_query', side_effect=[STATUS, None, DEVICES, before]):
            rows = sample_nvlink(Budget())
        self.assertEqual(len(rows), 2)
        self.assertTrue(all('device_identity' not in row for row in rows))

    def test_invalid_duplicate_counters(self) -> None:
        """Reject malformed repeated fields in either order, preserving unrelated counters."""
        for invalid in ('18446744073709551615 KiB', 'N/A', '-1 KiB', '12 MB'):
            for fields in (f'Tx {invalid} Tx 14 KiB', f'Tx 14 KiB Tx {invalid}'):
                with self.subTest(fields=fields):
                    budget = Budget()
                    rows = parse_nvlink_counters(
                        HEADER + 'Link 0: ' + fields + ' Rx 2 KiB', True, budget)
                    self.assertEqual([(row['metric'], row['value']) for row in rows],
                                     [('Rx payload bytes', 2048)])
                    self.assertTrue(any('duplicate' in note for note in budget.warnings))
        for invalid in ('18446744073709551616', 'N/A', '-1'):
            rows = parse_nvlink_counters(
                HEADER + f'Link 0:\nCRC Errors: {invalid}\nCRC Errors: 7\n'
                'Replay Errors: 2', False)
            self.assertEqual([(row['metric'], row['value']) for row in rows],
                             [('Replay Errors', 2)])

    def test_incomplete_direction_and_link_coverage(self) -> None:
        """Withhold rates for missing directions and warn about entirely missing links."""
        before = HEADER + 'Link 0: Tx 12 KiB'
        after = HEADER + 'Link 0: Tx 14 KiB'
        budget = Budget()
        with patch('accelerators.vendor_query', side_effect=[
                STATUS, PEERS, DEVICES, before, after, STATUS, PEERS, DEVICES]):
            rows = sample_nvlink(budget)
        self.assertEqual([row['metric'] for row in rows], ['Tx payload bytes'])
        self.assertTrue(rows[0]['device_identity'])
        self.assertTrue(any('coverage incomplete' in note for note in budget.warnings))
        # One fully measured link does not hide a second active but unmeasured link.
        status = STATUS.replace('<inactive>', '25.781 GB/s')
        peers = PEERS + '\nLink 1: Remote Device 00000000:DD:00.0: Link 2'
        budget = Budget()
        with patch('accelerators.vendor_query', side_effect=[
                status, peers, DEVICES, before + ' Rx 3 KiB', after + ' Rx 4 KiB',
                status, peers, DEVICES]):
            rows = sample_nvlink(budget)
        self.assertEqual(len([row for row in rows if row['unit'] == 'B/s']), 2)
        self.assertTrue(any('coverage incomplete' in note for note in budget.warnings))

    def test_rate_rejects_direct_duplicate_observations(self) -> None:
        """Do not resolve ambiguous direct rate inputs by the last dictionary entry."""
        topology = nvlink_topology(STATUS, PEERS, DEVICES)
        before = parse_nvlink_counters(HEADER + 'Link 0: Tx 1 KiB Rx 2 KiB', True)
        after = parse_nvlink_counters(HEADER + 'Link 0: Tx 2 KiB Rx 3 KiB', True)
        self.assertEqual(nvlink_rates(before + [before[0]], after,
                                     topology, topology, 1), [])
        self.assertEqual(nvlink_rates(before, after + [after[1]],
                                     topology, topology, 1), [])

    def test_error_history_endpoint_identity(self) -> None:
        """Retain errors in both collectors only for a topology-qualified endpoint."""
        errors = HEADER + 'Link 0:\nCRC Errors: 7'
        payload = HEADER + 'Link 0: Tx 12 KiB Rx 8 KiB'
        identities = []
        for peers in (PEERS, PEERS.replace('Link 15', 'Link 16')):
            budget = Budget()
            with patch('accelerators.vendor_query', side_effect=[
                    STATUS, peers, DEVICES, errors, payload, payload,
                    STATUS, peers, DEVICES]):
                rows = sample_nvlink(budget, include_errors=True)
            snapshot = {'rows': rows}
            retained = accelerator_history_rows(snapshot, 'boot', '', {}, [])
            error = next(row for row in retained if row['metric'] == 'CRC Errors')
            self.assertEqual(error['value'], 7)
            self.assertEqual(error['unit'], 'events')
            self.assertEqual(accelerator_rows(snapshot, 'boot'), [error])
            self.assertFalse(weighted_eligible(RESOURCE, error['metric'], error['unit']))
            identities.append(error['identity'])
        self.assertNotEqual(*identities)
        budget = Budget()
        with patch('accelerators.vendor_query', side_effect=[
                STATUS, PEERS, DEVICES, errors, payload, payload,
                STATUS, PEERS.replace('Link 15', 'Link 16'), DEVICES]):
            rows = sample_nvlink(budget, include_errors=True)
        self.assertTrue(any(row['metric'] == 'CRC Errors' for row in rows))
        self.assertEqual(accelerator_history_rows({'rows': rows}, 'boot', '', {}, []), [])
        self.assertEqual(accelerator_rows({'rows': rows}, 'boot'), [])

    def test_error_history_without_payload_support(self) -> None:
        """Qualify independent error observations when the payload command is unavailable."""
        errors = HEADER + 'Link 0:\nCRC Errors: 7'
        budget = Budget()
        with patch('accelerators.vendor_query', side_effect=[
                STATUS, PEERS, DEVICES, errors, None, STATUS, PEERS, DEVICES]):
            rows = sample_nvlink(budget, include_errors=True)
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['device_identity'])
        self.assertTrue(any('payload counters unavailable' in note for note in budget.warnings))
        self.assertEqual(len(accelerator_history_rows({'rows': rows}, 'boot', '', {}, [])), 1)

    def test_error_history_persisted_without_duplicate_samples(self) -> None:
        """Both enabled collectors share one series and keep replacement lifetimes separate."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / 'health.json'
            config.write_text(json.dumps({'collection': {'accelerator_history': True,
                'accelerator_history_vendor': True, 'accelerator_history_interval': 60},
                'rules': []}))
            now = int(time.time()) // 60 * 60
            observations = iter([('a' * 64, 7), ('b' * 64, 2)])

            def observe(arguments, kind, backend=None, timeout=None):
                """Supply one qualified error observation per vendor collection."""
                if kind == 'accelerators':
                    identity, value = next(observations)
                    return {'warning': '', 'rows': [{'resource': RESOURCE,
                        'metric': 'CRC Errors', 'unit': 'events', 'value': value,
                        'device_identity': identity}]}
                return {'warning': '', 'rows': []}

            with patch.dict(os.environ, {'XDG_STATE_HOME': str(root / 'state')}), \
                    patch('history_monitor.kernel_rows', return_value=[]), \
                    patch('history_monitor.link_observations', return_value=[]), \
                    contextlib.redirect_stderr(io.StringIO()):
                for offset in (0, 60):
                    collect_cycle({'rows': [], 'warning': '', 'monotonic_us': offset*1000000+1,
                                   'observed_realtime_us': (now+offset)*1000000}, observe,
                                  Path('/workloads'), Path('/system'), 'personal', 60,
                                  config, vendor_health=True)
            database = root / 'state/majoris-processes/system-history'
            retained, _ = query(database, 'system-history', now, 5, 100, 'CRC Errors')
            self.assertEqual(len(retained), 2)
            self.assertEqual({row['value'] for row in retained}, {7, 2})
            self.assertEqual(len({row['identity'] for row in retained}), 2)
            self.assertTrue(all(row['count'] == 1 for row in retained))
            weighted, _ = query(database, 'system-history', now, 60, 100, 'CRC Errors',
                                time_weighted=True)
            self.assertEqual(weighted, [])

    def test_accelerator_history_rotation_and_types(self) -> None:
        """Retain exact identities, rotate the bounded page and classify rate versus counters."""
        rows = [{'resource': f'accel:{index:04d}', 'metric': 'NPU resident buffer bytes',
                 'value': index, 'unit': 'bytes', 'device_identity': 'a' * 64}
                for index in range(130)]
        rows.append({**rows[0], 'resource': 'accel:missing', 'device_identity': ''})
        progress, notes = {}, []
        first = accelerator_history_rows({'rows': rows}, 'boot', '', progress, notes)
        self.assertEqual(len(first), MAX_ACCELERATOR_HISTORY_SERIES)
        self.assertTrue(notes)
        second = accelerator_history_rows({'rows': rows}, 'boot',
                                          progress['accelerator-cursor'], progress, notes)
        self.assertEqual(len(second), 2)
        self.assertTrue(all(row['identity'] == 'boot:' + 'a' * 64 for row in first + second))
        self.assertEqual(measurement_kind(RESOURCE, 'Tx payload bytes rate', 'B/s'), 'rate')
        self.assertTrue(weighted_eligible(RESOURCE, 'Tx payload bytes rate', 'B/s'))
        self.assertFalse(weighted_eligible(RESOURCE, 'Tx payload bytes', 'bytes'))
        self.assertFalse(weighted_eligible('accel:0', 'NPU busy time', 'us'))

    def test_driver_identity_and_amd_metadata(self) -> None:
        """Bind NPU rows to a physical device and driver; do not invent AMD utilization."""
        with tempfile.TemporaryDirectory() as directory:
            sysfs = Path(directory)
            item = sysfs / 'class/accel/accel0'
            item.mkdir(parents=True)
            device = sysfs / '0000:01:00.0'
            device.mkdir()
            (item / 'device').symlink_to(device)
            driver = sysfs / 'amdxdna'
            driver.mkdir()
            (device / 'driver').symlink_to(driver)
            (device / 'vbnv').write_text('RyzenAI-npu1\n')
            (device / 'fw_version').write_text('1.2.3.4\n')
            rows = accelerator_metrics(sysfs, Budget(), False)
            self.assertEqual({row['metric'] for row in rows}, {'NPU model', 'NPU firmware version'})
            self.assertTrue(all(len(row['device_identity']) == 64 for row in rows))
            with patch('accelerators.accelerator_identity', side_effect=['a', 'b']):
                self.assertEqual(accelerator_metrics(sysfs, Budget(), False), [])

    def test_history_configuration_and_terminal_targets(self) -> None:
        """Keep new periodic providers disabled by default and require exact NUMA targets."""
        self.assertFalse(collection_settings({})['accelerator_history'])
        self.assertFalse(collection_settings({})['accelerator_history_vendor'])
        for invalid in ({'accelerator_history': 1}, {'accelerator_history_vendor': 'yes'},
                        {'accelerator_history_interval': 59}):
            with self.assertRaises(ValueError):
                collection_settings(invalid)
        self.assertEqual(target_arguments('numa', 'host'), [])
        self.assertEqual(target_arguments('numa', 'pid 42 99'),
                         ['--numa-pid=42', '--numa-start-ticks=99'])
        for invalid in ('pid 42', 'pid 42 0', 'pid 42 99 --yes', 'cpu 4'):
            with self.assertRaises(ValueError):
                target_arguments('numa', invalid)
        self.assertEqual([entry[2] for entry in VIEWS[-2:]], ['numa', 'accelerators'])

    def test_numa_mask_changes_and_page_size_coverage(self) -> None:
        """Omit placement when effective masks change; preserve partial page-size evidence."""
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            target = proc / '42'
            target.mkdir()
            (target / 'stat').write_text('42 (fixture) S ' + '0 ' * 18 + '99')
            (target / 'status').write_text('Uid: 1000 1000 1000 1000\nMems_allowed_list: 0-2\n')
            (target / 'numa_maps').write_text('0000 default N0=2 kernelpagesize_kB=4\n'
                                             '1000 bind:1 N1=2 kernelpagesize_kB=0\n')
            budget = Budget()
            rows = process_numa(proc, budget, 42, '99')
            metrics = {row['metric']: row['value'] for row in rows}
            self.assertEqual(metrics['Observed mappings'], 2)
            self.assertEqual(metrics['Mappings without known page size'], 1)
            self.assertNotIn('Node 1 mapped bytes', metrics)
            with patch('advanced_accounting.numa_masks', side_effect=[{'Mems_allowed_list': '0'},
                                                                     {'Mems_allowed_list': '1'}]):
                self.assertEqual(process_numa(proc, budget, 42, '99'), [])


    def test_periodic_accelerator_history(self) -> None:
        """Persist periodic accelerator observations once per due interval with vendor opt-in."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / 'health.json'
            config.write_text(json.dumps({'collection': {'accelerator_history': True,
                'accelerator_history_vendor': True, 'accelerator_history_interval': 60}, 'rules': []}))
            now = int(time.time())
            seen = []

            def observe(arguments, kind, backend=None, timeout=None):
                """Return a known accelerator rate and otherwise empty provider pages."""
                if kind == 'accelerators':
                    seen.append(arguments)
                    return {'warning': '', 'rows': [{'resource': RESOURCE,
                        'metric': 'Tx payload bytes rate', 'value': 1024, 'unit': 'B/s',
                        'device_identity': 'a' * 64}]}
                return {'warning': '', 'rows': []}

            with patch.dict(os.environ, {'XDG_STATE_HOME': str(root / 'state')}), \
                    patch('history_monitor.kernel_rows', return_value=[]), \
                    patch('history_monitor.link_observations', return_value=[]), \
                    contextlib.redirect_stderr(io.StringIO()):
                for offset in (0, 30, 60):
                    collect_cycle({'rows': [], 'warning': '', 'monotonic_us': offset*1000000+1,
                                   'observed_realtime_us': (now+offset)*1000000}, observe,
                                  Path('/workloads'), Path('/system'), 'personal', 30, config)
            self.assertEqual(seen, [['accelerators', '--limit', '4096', '--vendor']] * 2)
            retained, _ = query(root / 'state/majoris-processes/system-history',
                                'system-history', now, 5, 100, 'Tx payload bytes rate')
            self.assertEqual(len(retained), 2)
            self.assertTrue(all(item['value'] == 1024 for item in retained))

    def test_numa_workload_readback(self) -> None:
        """Distinguish manager acceptance from an effective mask that differs from the request."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            parent = root / 'system.slice'
            target = parent / 'test.service'
            target.mkdir(parents=True)
            (parent / 'cpuset.mems.effective').write_text('0-2')
            (target / 'cpuset.mems.effective').write_text('0')
            (target / 'cpuset.mems').write_text('0-1')
            fd = workloads_main.open_group(root, '/system.slice/test.service')
            try:
                identity = workloads_main.identity(fd, 'boot')
                observation = workloads_main.observe(fd, '/system.slice/test.service', 'boot')
            finally:
                os.close(fd)
            self.assertEqual(observation['cpuset.mems'], '0-1')
            self.assertEqual(observation['cpuset.mems.effective'], '0')
            args = workloads_main.parser().parse_args(['workload-control', '/system.slice/test.service',
                identity, 'set', '--property=AllowedMemoryNodes', '--value=0-1', '--yes'])
            with patch.object(workloads_main, 'ROOT', root), \
                    patch.object(workloads_main, 'boot_identity', return_value='boot'), \
                    patch.object(workloads_main, 'verify_target', return_value='test.service'), \
                    patch.object(workloads_main, 'manager_command') as manager:
                result = workloads_main.control(args)['rows'][0]
                manager.assert_called_once()
            self.assertEqual(result['requested_memory_nodes'], '0-1')
            self.assertEqual(result['effective_memory_nodes'], '0')
            self.assertFalse(result['memory_nodes_match'])


if __name__ == '__main__':
    unittest.main()
