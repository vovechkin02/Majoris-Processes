"""Exercise cgroup inventory, identity, resource limits and headless control routing."""

import argparse
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/workloads'))
sys.path.insert(0, str(ROOT / 'src/cli'))
import workloads_main as workloads
import commands


class WorkloadTests(unittest.TestCase):
    """Use isolated directory fixtures and a mocked systemd manager, never host mutations."""

    def setUp(self) -> None:
        """Construct a small hierarchy with two named unit directories."""
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)
        self.unit = self.root / 'system.slice/example.service'
        self.unit.mkdir(parents=True)
        self.other = self.root / 'system.slice/other.service'
        self.other.mkdir()
        self.path = '/system.slice/example.service'
        (self.unit / 'cpu.stat').write_text('usage_usec 100\nnr_throttled 4\n')
        (self.unit / 'memory.current').write_text('4096\n')
        (self.unit / 'memory.max').write_text('max\n')
        (self.unit / 'io.stat').write_text('8:0 rbytes=10 wbytes=20 rios=1 wios=2\n')
        (self.unit / 'memory.pressure').write_text('some avg10=1.25 avg60=0 avg300=0 total=5\n')
        (self.unit / 'memory.events').write_text('oom 2\noom_kill 1\n')
        (self.unit / 'cgroup.events').write_text('populated 1\nfrozen 0\n')
        (self.unit / 'cgroup.procs').write_text('123\n124\n')

    def test_inventory(self) -> None:
        """Retain hierarchy, limits, OOM counters, PSI and nullable unsupported metrics."""
        rows, partial = workloads.scan(self.root, 'boot')
        self.assertFalse(partial)
        self.assertEqual(len(rows), 4)
        row = next(row for row in rows if row['path'] == self.path)
        self.assertEqual(row['parent'], '/system.slice')
        self.assertEqual(row['unit'], 'example.service')
        self.assertEqual(row['memory.current'], 4096)
        self.assertEqual(row['memory.max'], 'max')
        self.assertIsNone(row['memory.swap.current'])
        self.assertEqual(row['memory.events.oom_kill'], 1)
        self.assertEqual(row['memory.pressure']['some_avg10'], 1.25)
        self.assertEqual(row['direct_pids'], [123, 124])
        self.assertEqual(row['frozen'], 0)
        rows, partial = workloads.scan(self.root, 'boot', limit=2)
        self.assertTrue(partial)
        self.assertEqual(len(rows), 2)

    def test_rates_and_reset(self) -> None:
        """Use matched cgroup lifetimes and reject reset or changed-device counters."""
        old, _ = workloads.scan(self.root, 'boot', self.path)
        (self.unit / 'cpu.stat').write_text('usage_usec 500100\n')
        (self.unit / 'io.stat').write_text('8:0 rbytes=110 wbytes=220\n')
        new, _ = workloads.scan(self.root, 'boot', self.path)
        new[0]['sample_monotonic_us'] = old[0]['sample_monotonic_us'] + 1_000_000
        workloads.rates(new, old)
        self.assertEqual(new[0]['cpu_percent_one_core'], 50)
        self.assertEqual(new[0]['read_bytes_per_second'], 100)
        self.assertEqual(new[0]['write_bytes_per_second'], 200)
        new[0]['cpu.stat.usage_usec'] = 1
        new[0]['io.stat'] = {'8:1': {'rbytes': 10}}
        workloads.rates(new, old)
        self.assertIsNone(new[0]['cpu_percent_one_core'])
        self.assertIsNone(new[0]['read_bytes_per_second'])
        new[0]['identity'] = 'different'
        workloads.rates(new, old)
        self.assertIsNone(new[0]['cpu_percent_one_core'])

    def test_path_security(self) -> None:
        """Refuse traversal and symlinked directories or metric files."""
        (self.root / 'escape').symlink_to('/proc', target_is_directory=True)
        with self.assertRaises(OSError):
            workloads.open_group(self.root, '/escape')
        for path in ('/../proc', 'relative', '/system.slice//example.service'):
            with self.assertRaises(ValueError):
                workloads.open_group(self.root, path)
        (self.unit / 'memory.current').unlink()
        (self.unit / 'memory.current').symlink_to('/etc/passwd')
        rows, _ = workloads.scan(self.root, 'boot', self.path)
        self.assertIsNone(rows[0]['memory.current'])

    def test_limits(self) -> None:
        """Accept only supported, bounded resource settings and reject injection syntax."""
        for key, value in (('CPUWeight', '100'), ('CPUQuota', '150%'),
                           ('MemoryMax', '4096'), ('MemorySwapMax', 'infinity'),
                           ('TasksMax', '20'), ('AllowedCPUs', '0,2-4')):
            self.assertEqual(workloads.validate_setting(key, value), f'{key}={value}')
        for key, value in (('ExecStart', '/bin/sh'), ('CPUWeight', '0'),
                           ('CPUQuota', '0%'), ('TasksMax', '0'),
                           ('AllowedCPUs', '7-2'), ('MemoryMax', '1\nCPUWeight=1'),
                           ('IOReadBandwidthMax', '/dev/../etc/passwd 10')):
            with self.assertRaises(ValueError):
                workloads.validate_setting(key, value)

    def test_manager_contract(self) -> None:
        """Require confirmation and use runtime properties unless persistence is explicit."""
        args = argparse.Namespace(path=self.path, identity='boot:1:2', action='set',
                                  property='CPUWeight', value='200', user=False,
                                  persistent=False, authorize=False, yes=False)
        with patch.object(workloads, 'manager_command') as manager:
            with self.assertRaises(ValueError):
                workloads.control(args)
            manager.assert_not_called()
            args.yes = True
            with patch.object(workloads, 'verify_target', return_value='example.service'):
                result = workloads.control(args)
                self.assertEqual(result['kind'], 'workload-control')
                manager.assert_called_once_with(False, ['set-property', '--runtime', '--',
                                                        'example.service', 'CPUWeight=200'], False)
        with patch.object(workloads, 'verify_target', side_effect=ValueError('stale')):
            with patch.object(workloads, 'manager_command') as manager:
                with self.assertRaises(ValueError):
                    workloads.control(args)
                manager.assert_not_called()

    def test_target_identity(self) -> None:
        """Reject protected roots, stale directory identities and mismatched unit paths."""
        rows, _ = workloads.scan(self.root, 'boot', self.path)
        with (patch.object(workloads, 'ROOT', self.root),
              patch.object(workloads, 'boot_identity', return_value='boot'),
              patch.object(workloads, 'manager_command', return_value='/wrong') as manager):
            with self.assertRaises(ValueError):
                workloads.verify_target('/system.slice', 'bad', False)
            with self.assertRaises(ValueError):
                workloads.verify_target(self.path, 'bad', False)
            manager.assert_not_called()
            with self.assertRaisesRegex(ValueError, 'match'):
                workloads.verify_target(self.path, rows[0]['identity'], False)
            manager.return_value = self.path
            self.assertEqual(workloads.verify_target(self.path, rows[0]['identity'], False),
                             'example.service')

    def test_unit_ip(self) -> None:
        """Read exact unit IP counters only when enabled and lifetime-matched."""
        rows, _ = workloads.scan(self.root, 'boot', self.path)
        row = rows[0]
        response = (f'ControlGroup={self.path}\nIPAccounting=yes\n'
                    'IPIngressBytes=120\nIPEgressBytes=18446744073709551615')
        with (patch.object(workloads, 'ROOT', self.root),
              patch.object(workloads, 'boot_identity', return_value='boot'),
              patch.object(workloads, 'manager_command', return_value=response) as manager):
            workloads.unit_ip_counters(row, False)
            self.assertEqual(row['unit_ip_ingress_bytes'], 120)
            self.assertIsNone(row['unit_ip_egress_bytes'])
            manager.return_value = response.replace('IPAccounting=yes', 'IPAccounting=no')
            with self.assertRaises(ValueError):
                workloads.unit_ip_counters(row, False)
            self.assertIsNone(row['unit_ip_ingress_bytes'])

    def test_unit_ip_invocation_revalidation(self) -> None:
        """Expose history identity only after a second matching manager observation."""
        rows, _ = workloads.scan(self.root, 'boot', self.path)
        row = rows[0]
        response = (f'ControlGroup={self.path}\nIPAccounting=yes\n'
                    f'InvocationID={"a" * 32}\nIPIngressBytes=120\nIPEgressBytes=300')
        with (patch.object(workloads, 'ROOT', self.root),
              patch.object(workloads, 'boot_identity', return_value='boot'),
              patch.object(workloads, 'manager_command', return_value=response) as manager):
            workloads.unit_ip_counters(row, False)
            self.assertEqual(row['unit_ip_invocation'], 'a' * 32)
            self.assertGreater(row['unit_ip_monotonic_us'], 0)
            self.assertEqual(row['unit_ip_ingress_bytes'], 120)
            manager.side_effect = [response, response.replace('a' * 32, 'b' * 32)]
            with self.assertRaisesRegex(ValueError, 'identity changed'):
                workloads.unit_ip_counters(row, False)
            self.assertIsNone(row['unit_ip_invocation'])
            self.assertIsNone(row['unit_ip_ingress_bytes'])

    def test_freeze_and_persistence(self) -> None:
        """Freeze and thaw use exact manager commands; persistence is explicit for settings."""
        args = argparse.Namespace(path=self.path, identity='boot:1:2', action='freeze',
                                  property=None, value=None, user=True,
                                  persistent=False, authorize=True, yes=True)
        with (patch.object(workloads, 'verify_target', return_value='example.service'),
              patch.object(workloads, 'manager_command') as manager):
            workloads.control(args)
            manager.assert_called_once_with(True, ['freeze', '--', 'example.service'], True)
            manager.reset_mock()
            args.action = 'thaw'
            workloads.control(args)
            manager.assert_called_once_with(True, ['thaw', '--', 'example.service'], True)
            args.persistent = True
            with self.assertRaises(ValueError):
                workloads.control(args)
            manager.reset_mock()
            args.action = 'set'
            args.property = 'MemoryMax'
            args.value = '4096'
            workloads.control(args)
            manager.assert_called_once_with(True, ['set-property', '--', 'example.service',
                                                    'MemoryMax=4096'], True)

    def test_cli_routing(self) -> None:
        """Use the shared provider for the new headless inventory and management commands."""
        args = commands.parser().parse_args(['workloads', '--path', self.path, '--format', 'json'])
        with (patch.object(commands, 'collect', return_value=workloads.snapshot('workloads', []))
              as collect, contextlib.redirect_stdout(io.StringIO()) as stream):
            commands.execute(args)
            self.assertEqual(json.loads(stream.getvalue())['kind'], 'workloads')
            collect.assert_called_once_with(['workloads', '--path', self.path, '--limit', '4096'],
                                            'workloads', commands.WORKLOAD_BACKEND)


if __name__ == '__main__':
    unittest.main()
