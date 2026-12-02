"""Exercise specialist observations and bounded, generation-aware process pagination."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('system', 'cli', 'history', 'workloads')]
import commands
from accelerators import intel_npu_metrics, parse_nvlink_counters
from advanced_accounting import process_numa
from observations import Budget
from system_main import collect, parser
import workloads_main


class SpecialistComputeTests(unittest.TestCase):
    """Validate measurement evidence, permissions and snapshot continuation semantics."""

    def test_snapshot_pages(self) -> None:
        """Page a frozen observation in PID order and refuse a replacement timestamp."""
        snapshot = {'monotonic_us': 99, 'rows': [{'pid': pid} for pid in (50, 3, 12, 4)]}
        first = commands.process_page(snapshot, 0, 2, None)
        self.assertEqual(first['next_after_pid'], 4)
        second = commands.process_page(snapshot, 4, 2, first['snapshot_stamp'])
        self.assertEqual([row['pid'] for row in first['rows'] + second['rows']],
                         [3, 4, 12, 50])
        self.assertIsNone(second['next_after_pid'])
        with self.assertRaises(ValueError):
            commands.process_page(snapshot, 4, 2, 98)

    def test_cache_only_route(self) -> None:
        """Do not fall back to live collection when a shared-only list is requested."""
        args = commands.parser().parse_args(['list', '--shared-only', '--limit', '2'])
        snapshot = {'kind': 'processes', 'warning': '', 'monotonic_us': 99,
                    'rows': [{'pid': 10}, {'pid': 11}, {'pid': 12}]}
        with patch.object(commands, 'shared_observation', return_value=snapshot) as read, \
                patch.object(commands, 'collect') as live, patch.object(commands, 'render') as render:
            commands.execute(args)
            self.assertTrue(read.call_args.kwargs['cache_only'])
            live.assert_not_called()
            self.assertEqual(render.call_args.args[0]['next_after_pid'], 11)

    def test_numa_identity_and_page_sizes(self) -> None:
        """Aggregate different mapping page sizes without inventing missing byte totals."""
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            target = proc / '42'
            target.mkdir()
            (target / 'stat').write_text('42 (fixture) S ' + '0 ' * 18 + '99')
            (target / 'status').write_text('Uid: 1000 1000 1000 1000\nMems_allowed_list: 0-2\n')
            (target / 'numa_maps').write_text(
                '0000 default N0=2 N1=1 kernelpagesize_kB=4\n'
                '1000 bind:0 N0=1 kernelpagesize_kB=2048\n'
                '2000 default N2=4\n')
            rows = process_numa(proc, Budget(), 42, '99')
            result = {row['metric']: row['value'] for row in rows}
            self.assertEqual(result['Node 0 mapped bytes'], 2105344)
            self.assertEqual(result['Node 2 mapped pages'], 4)
            self.assertNotIn('Node 2 mapped bytes', result)
            with self.assertRaises(ValueError):
                process_numa(proc, Budget(), 42, '100')

    def test_numa_routing(self) -> None:
        """Require both PID and lifetime and route through the existing NUMA provider."""
        with self.assertRaises(ValueError):
            collect(parser().parse_args(['numa', '--numa-pid', '42']))
        with patch('system_main.process_numa', return_value=[]) as provider:
            collect(parser().parse_args(['numa', '--numa-pid', '42', '--numa-start-ticks', '99']))
            self.assertEqual(provider.call_args.args[-2:], (42, '99'))

    def test_numa_parent_mask(self) -> None:
        """Refuse disallowed and unknown effective parent memory-node masks."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            parent = root / 'system.slice'
            parent.mkdir()
            mask = parent / 'cpuset.mems.effective'
            mask.write_text('0,2-3')
            with patch.object(workloads_main, 'ROOT', root):
                workloads_main.validate_numa_parent('/system.slice/test.service', '2-3')
                with self.assertRaises(ValueError):
                    workloads_main.validate_numa_parent('/system.slice/test.service', '1')
                mask.unlink()
                with self.assertRaises(ValueError):
                    workloads_main.validate_numa_parent('/system.slice/test.service', '2')

    def test_nvlink_counter_units(self) -> None:
        """Qualify cumulative data payload, skip unavailable counters and isolate link keys."""
        header = 'GPU 0: Test (UUID: GPU-abcd)\n'
        rows = parse_nvlink_counters(header + 'Link 0: Tx 12 KiB Rx 3 KiB\nLink 1: N/A', True)
        self.assertEqual([row['value'] for row in rows], [12288, 3072])
        self.assertTrue(all(row['unit'] == 'bytes' for row in rows))
        rows = parse_nvlink_counters(header + 'Link 0:\nReplay Errors: 7\nRecovery Errors: N/A', False)
        self.assertEqual([(row['metric'], row['value']) for row in rows], [('Replay Errors', 7)])

    def test_intel_npu_driver(self) -> None:
        """Use documented optional Intel fields only on the matching bound driver."""
        with tempfile.TemporaryDirectory() as directory:
            device = Path(directory) / 'device'
            device.mkdir()
            driver = Path(directory) / 'intel_vpu'
            driver.mkdir()
            (device / 'driver').symlink_to(driver)
            (device / 'npu_busy_time_us').write_text('42')
            (device / 'npu_memory_utilization').write_text('4096')
            result = intel_npu_metrics(device, 'accel:fixture', Budget())
            self.assertEqual([(row['value'], row['unit']) for row in result], [(42, 'us'), (4096, 'bytes')])
            (device / 'driver').unlink()
            self.assertEqual(intel_npu_metrics(device, 'accel:fixture', Budget()), [])


if __name__ == '__main__':
    unittest.main()
