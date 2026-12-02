"""Check optional accelerator observations and targeted hardware history without hardware."""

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
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('system', 'history', 'cli', 'workloads')]
from accelerators import accelerator_metrics, xdna_client, xdna_client_metrics
from advanced_accounting import hardware_counters
from health import collection_settings, perf_history_target
from history_monitor import accelerator_history_rows, collect_cycle, perf_history_rows
from measurement_catalog import measurement_kind, weighted_eligible
from observations import Budget
from system_history import query

PCI = '0000:01:00.0'
BOOT = '11111111-2222-3333-4444-555555555555'
XDNA = (f'drm-driver: amdxdna_accel_driver\ndrm-pdev: {PCI}\ndrm-client-id: 7\n'
        'amdxdna_accel_driver-heap-alloc: 60 KiB\n'
        'amdxdna_accel_driver-internal-alloc: 100 KiB\n'
        'amdxdna_accel_driver-external-alloc: 0\n'
        'drm-total-memory: 160 KiB\ndrm-shared-memory: 0\n'
        'drm-engine-npu: 12345 ns\n')
PERF = b'100;;cycles;1000000;100\n200;;instructions;1000000;100\n'


class ExtendedSpecialistTests(unittest.TestCase):
    """Exercise documented optional interfaces and safe retained target rotation."""

    def test_xdna_client_fields(self) -> None:
        """Decode units and optional busy time without accepting malformed identity fields."""
        key, values = xdna_client(XDNA, {PCI})
        self.assertEqual(key, (PCI, '7'))
        self.assertEqual(values['XDNA heap allocation'], (61440, 'bytes'))
        self.assertEqual(values['XDNA client busy time'], (12345, 'ns'))
        self.assertEqual(values['XDNA external allocation'], (0, 'bytes'))
        self.assertIsNone(xdna_client(XDNA + 'drm-client-id: 8\n', {PCI}))
        self.assertIsNone(xdna_client(XDNA, {'0000:02:00.0'}))
        self.assertIsNone(xdna_client(XDNA.replace('amdxdna_accel_driver\n', 'amdgpu\n', 1), {PCI}))
        _, values = xdna_client(XDNA.replace('60 KiB', '18446744073709551615 KiB'), {PCI})
        self.assertNotIn('XDNA heap allocation', values)
        _, values = xdna_client(XDNA.replace('drm-engine-npu', 'drm-engine-amdxdna_accel_driver'), {PCI})
        self.assertIn('XDNA client busy time', values)
        _, values = xdna_client(XDNA + 'drm-engine-amdxdna_accel_driver: 1 ns\n', {PCI})
        self.assertNotIn('XDNA client busy time', values)

    def test_visible_client_deduplication(self) -> None:
        """Do not sum duplicated descriptors or fabricate missing client allocation fields."""
        with tempfile.TemporaryDirectory() as folder:
            proc = Path(folder)
            for pid in (20, 21):
                directory = proc / str(pid)
                (directory / 'fdinfo').mkdir(parents=True)
                (directory / 'status').write_text('Uid: 1000 1000 1000 1000\n')
                (directory / 'stat').write_text(f'{pid} (fixture) S ' + '0 ' * 18 + '99')
                (directory / 'fdinfo/3').write_text(XDNA)
            (proc / '21/fdinfo/4').write_text(XDNA.replace('drm-client-id: 7', 'drm-client-id: 8')
                                            .replace('drm-shared-memory: 0\n', ''))
            budget = Budget()
            rows = xdna_client_metrics(proc, {PCI}, budget)[PCI]
            totals = {item['metric']: item['value'] for item in rows
                      if item['resource'] == 'accel:' + PCI}
            self.assertEqual(totals['XDNA observed clients'], 2)
            self.assertEqual(totals['XDNA heap allocation (visible client sum)'], 122880)
            self.assertNotIn('XDNA client shared allocation (visible client sum)', totals)
            self.assertIn('coverage incomplete', ' '.join(budget.warnings))
            self.assertEqual(len([item for item in rows if item['metric'] == 'XDNA client busy time']), 2)
            with patch('accelerators.process_identity', side_effect=[(1000, 99), (1000, 100),
                                                                    (1000, 99), (1000, 100)]):
                self.assertEqual(xdna_client_metrics(proc, {PCI}, Budget()), {})

    def test_optional_vendor_inventory(self) -> None:
        """Retain read-only QAIC and Gaudi observations only for verified devices."""
        with tempfile.TemporaryDirectory() as folder:
            sysfs = Path(folder)
            for index, driver in enumerate(('qaic', 'habanalabs')):
                item = sysfs / f'class/accel/accel{index}'
                item.mkdir(parents=True)
                device = sysfs / f'0000:0{index + 1}:00.0'
                device.mkdir()
                binding = sysfs / driver
                binding.mkdir()
                (device / 'driver').symlink_to(binding)
                (item / 'device').symlink_to(device)
                if driver == 'qaic':
                    (item / 'dbc0_state').write_text('1\n')
                    (item / 'dbc1_state').write_text('IDLE\n')
                    (item / 'dbc2_state').write_text('99\n')
                else:
                    (device / 'clk_cur_freq_mhz').write_text('900\n')
                    (device / 'clk_max_freq_mhz').write_text('1200\n')
            budget = Budget()
            rows = accelerator_metrics(sysfs, budget, False)
            data = {item['metric']: item['value'] for item in rows}
            self.assertEqual(data['QAIC observed assigned channels'], 1)
            self.assertEqual(data['QAIC observed channels'], 2)
            self.assertNotIn('dbc2 state', data)
            self.assertEqual(data['Gaudi current clock'], 900)
            retained = accelerator_history_rows({'rows': rows}, 'boot', '', {}, [])
            self.assertEqual(len(retained), 4)
            self.assertTrue(all(item['identity'].startswith('boot:') for item in retained))
            self.assertFalse(weighted_eligible('accel:device', 'QAIC observed channels', 'count'))
            self.assertTrue(weighted_eligible('accel:device', 'Gaudi current clock', 'MHz'))

    def test_xdna_retention_scope(self) -> None:
        """Retain only identity-qualified device observations, not reusable client IDs."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            device = root / PCI
            device.mkdir()
            driver = root / 'amdxdna'
            driver.mkdir()
            (device / 'driver').symlink_to(driver)
            item = root / 'class/accel/accel0'
            item.mkdir(parents=True)
            (item / 'device').symlink_to(device)
            proc = root / 'proc'
            target = proc / '42'
            (target / 'fdinfo').mkdir(parents=True)
            (target / 'status').write_text('Uid: 1000 1000 1000 1000\n')
            (target / 'stat').write_text('42 (fixture) S ' + '0 ' * 18 + '99')
            (target / 'fdinfo/3').write_text(XDNA)
            rows = accelerator_metrics(root, Budget(), False, proc)
            retained = accelerator_history_rows({'rows': rows}, 'boot', '', {}, [])
            self.assertEqual(len(retained), 6)
            self.assertTrue(all(item['resource'] == 'accel:' + PCI for item in retained))
            self.assertTrue(all(not weighted_eligible(item['resource'], item['metric'], item['unit'])
                                for item in retained))
            self.assertEqual(measurement_kind('accel:' + PCI, 'XDNA client busy time', 'ns'),
                             'cumulative-counter')
            with patch('accelerators.accelerator_identity', side_effect=['a', 'a', 'b']):
                self.assertEqual(accelerator_metrics(root, Budget(), False, proc), [])

    def test_perf_target_validation(self) -> None:
        """Reject malformed, duplicate and unbounded targets before scheduling work."""
        self.assertEqual(collection_settings({})['perf_history_targets'], [{'kind': 'host'}])
        self.assertFalse(collection_settings({})['perf_history'])
        self.assertEqual(perf_history_target({'kind': 'pid', 'pid': 42, 'start_ticks': '99',
                                              'boot_id': BOOT}),
                         ('pid:42:99', ['--perf-pid', '42', '--perf-start-ticks', '99']))
        for targets in ([], [{'kind': 'host'}] * 17, [{'kind': 'host'}] * 2,
                        [{'kind': 'cpu', 'cpu': True}],
                        [{'kind': 'pid', 'pid': 42, 'start_ticks': '099', 'boot_id': BOOT}],
                        [{'kind': 'pid', 'pid': 42, 'start_ticks': '99'}],
                        [{'kind': 'pid', 'pid': 42, 'start_ticks': '99', 'boot_id': 'bad'}],
                        [{'kind': 'cgroup', 'path': '/foo,bar'}],
                        [{'kind': 'cgroup', 'path': '/foo/../bar'}],
                        [{'kind': 'host', 'command': 'true'}]):
            with self.assertRaises(ValueError):
                collection_settings({'perf_history_targets': targets})

    def test_perf_target_identity(self) -> None:
        """Refuse mixed identities, changed logical CPUs and ambiguous duplicate events."""
        with tempfile.TemporaryDirectory() as folder:
            sysfs = Path(folder)
            cpu = sysfs / 'devices/system/cpu/cpu2'
            cpu.mkdir(parents=True)
            (cpu / 'online').write_text('1')
            with patch('advanced_accounting.PERF', Path(__file__)), \
                    patch('advanced_accounting.subprocess.run', return_value=
                          subprocess.CompletedProcess([], 0, b'', PERF)):
                rows = hardware_counters(Budget(), sysfs=sysfs, cpu=2)
                retained = perf_history_rows({'rows': rows}, 'boot', 'cpu:2')
                self.assertEqual(len(retained), 5)
                self.assertTrue(all(item['resource'] == 'hardware:cpu:2' for item in retained))
                self.assertTrue(all(not weighted_eligible(item['resource'], item['metric'], item['unit'])
                                    for item in retained))
                rows[0]['target_identity'] = 'b' * 64
                self.assertEqual(perf_history_rows({'rows': rows}, 'boot', 'cpu:2'), [])
            with patch('advanced_accounting.PERF', Path(__file__)), \
                    patch('advanced_accounting.perf_cpu_identity', side_effect=[(1, 2, 'a'), (1, 3, 'a')]), \
                    patch('advanced_accounting.subprocess.run', return_value=
                          subprocess.CompletedProcess([], 0, b'', PERF)):
                self.assertEqual(hardware_counters(Budget(), sysfs=sysfs, cpu=2), [])
            host = {'resource': 'host', 'metric': 'cycles', 'value': 100, 'unit': 'events',
                    'coverage_percent': 100}
            self.assertEqual(perf_history_rows({'rows': [host, host]}, 'boot'), [])

    def test_periodic_target_rotation(self) -> None:
        """Rotate after failed attempts and keep new cgroup lifetimes in separate series."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / 'health.json'
            config.write_text(json.dumps({'collection': {'perf_history': True,
                'perf_history_interval': 60, 'perf_history_targets': [{'kind': 'cpu', 'cpu': 2},
                    {'kind': 'cgroup', 'path': '/system.slice/test.service'}]}, 'rules': []}))
            seen = []
            now = int(time.time()) - 240

            def collect(arguments, kind, backend=None, timeout=None):
                """Return one unavailable CPU and two distinct observed workload lifetimes."""
                if kind != 'hardware-counters':
                    return {'warning': '', 'rows': []}
                seen.append(arguments)
                if '--perf-cpu' in arguments:
                    raise ValueError('CPU unavailable')
                identity = 'a' * 64 if len(seen) == 2 else 'b' * 64
                return {'warning': '', 'rows': [{'resource': 'workload:/system.slice/test.service',
                        'target_identity': identity, 'metric': 'cycles', 'unit': 'events',
                        'value': 50, 'coverage_percent': 100}]}

            with patch.dict(os.environ, {'XDG_STATE_HOME': str(root / 'state')}), \
                    patch('history_monitor.kernel_rows', return_value=[]), \
                    patch('history_monitor.link_observations', return_value=[]), \
                    contextlib.redirect_stderr(io.StringIO()):
                for offset in (0, 30, 60, 120, 180):
                    collect_cycle({'rows': [], 'warning': '', 'monotonic_us': offset * 1000000 + 1,
                                   'observed_realtime_us': (now + offset) * 1000000}, collect,
                                  Path('/workloads'), Path('/system'), 'personal', 30, config)
            self.assertEqual([args[1] for args in seen], ['--perf-cpu', '--perf-cgroup'] * 2)
            rows, _ = query(root / 'state/majoris-processes/system-history', 'system-history',
                            now, 5, 100, 'hardware:workload:')
            self.assertEqual(len({item['identity'] for item in rows}), 2)
            self.assertEqual(len(rows), 4)

    def test_persistent_process_boot_boundary(self) -> None:
        """Do not sample an explicitly configured process from a previous boot."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            config = root / 'health.json'
            boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
            obsolete = BOOT if boot != BOOT else '22222222-2222-3333-4444-555555555555'
            config.write_text(json.dumps({'collection': {'perf_history': True,
                'perf_history_targets': [{'kind': 'pid', 'pid': 42, 'start_ticks': '99',
                                           'boot_id': obsolete}]}, 'rules': []}))
            seen = []

            def collect(arguments, kind, backend=None, timeout=None):
                """Record hardware calls without invoking any live management operation."""
                if kind == 'hardware-counters':
                    seen.append(arguments)
                return {'warning': '', 'rows': []}

            now = int(time.time())
            with patch.dict(os.environ, {'XDG_STATE_HOME': str(root / 'state')}), \
                    patch('history_monitor.kernel_rows', return_value=[]), \
                    patch('history_monitor.link_observations', return_value=[]), \
                    contextlib.redirect_stderr(io.StringIO()):
                collect_cycle({'rows': [], 'warning': '', 'monotonic_us': 1,
                               'observed_realtime_us': now * 1000000}, collect,
                              Path('/workloads'), Path('/system'), 'personal', 30, config)
            self.assertEqual(seen, [])


if __name__ == '__main__':
    unittest.main()
