"""Exercise optional accounting observations without enabling privileged providers."""

import os
from collections import namedtuple
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('system', 'accounting', 'cli')]
from advanced_accounting import exit_record, exit_metrics, proportional_memory, parse_perf
from accelerators import parse_nvlink_status
from observations import Budget
from socket_collector import matching_owner, owner_rows, start_ticks, TICKS
import commands


class AdvancedAccountingTests(unittest.TestCase):
    """Verify exact binary decoding, permission boundaries and optional metric semantics."""

    def record(self, order: str = '<', uid: int = 1000) -> bytes:
        """Create an endian-qualified Linux accounting record with known counters."""
        return struct.pack(order + 'BBH6If8H16s', 0, 3 | (128 if order == '>' else 0),
                           0, 0, uid, 1000, 42, 1, 1700000000, 50.0,
                           100, 8192 + 25, 0, 0, 0, 0, 0, 0, b'short-task')

    def test_exit_decoding(self) -> None:
        """Decode both byte orders and refuse incompatible or incomplete records."""
        for order in ('<', '>'):
            row = exit_record(self.record(order))
            self.assertEqual((row['cpu_seconds'], row['elapsed_seconds'], row['command']),
                             (3.0, 0.5, 'short-task'))
        with self.assertRaises(ValueError):
            exit_record(self.record()[:-1])
        with self.assertRaises(ValueError):
            exit_record(bytes(64))

    def test_exit_permissions(self) -> None:
        """Refuse symlinks and expose only the caller's records to non-root readers."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'pacct'
            path.write_bytes(self.record(uid=1000) + self.record(uid=1001))
            info = path.stat()
            with patch('advanced_accounting.os.getuid', return_value=1000), \
                    patch('advanced_accounting.os.fstat', return_value=type('Info', (), {
                        'st_mode': info.st_mode, 'st_uid': 0, 'st_size': info.st_size})()):
                self.assertEqual([row['uid'] for row in exit_metrics(Budget(), path)], [1000])
            link = path.with_name('link')
            link.symlink_to(path)
            self.assertEqual(exit_metrics(Budget(), link), [])

    def test_pss(self) -> None:
        """Retain partial PSS totals and count inaccessible process measurements."""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for pid in (42, 43):
                path = root / str(pid)
                path.mkdir()
                (path / 'status').write_text('Uid:\t1000 1000 1000 1000\n')
                (path / 'stat').write_text(f'{pid} (fixture) S ' + '0 ' * 18 + '99')
            (root / '42' / 'smaps_rollup').write_text('Pss: 42 kB\n')
            row = proportional_memory(root, Budget())[0]
            self.assertEqual((row['pss_bytes'], row['observed_processes'],
                              row['unavailable_processes']), (43008, 1, 1))

    def test_optional_counters(self) -> None:
        """Keep valid counters and NVLink states distinct from absent traffic metrics."""
        rows = parse_perf('100;;cycles;1000000;99.5\n<not supported>;;instructions;0;0\n')
        self.assertEqual([(row['metric'], row['value']) for row in rows], [('cycles', 100.0)])
        rows = parse_nvlink_status('GPU 0: Test (UUID: GPU-abc)\n Link 0: 25.781 GB/s\n Link 1: <inactive>')
        self.assertEqual(len(rows), 2)
        self.assertIn('not traffic rate', rows[0]['detail'])

    def test_uid_partition(self) -> None:
        """Partition separate UID lifetimes and discard records with mismatched owners."""
        Key = namedtuple('Key', 'pid uid start_ns')
        Value = namedtuple('Value', 'received sent')
        rows = {Key(10, 1000, 2_000_000_000): Value(8, 9),
                Key(11, 1001, 3_000_000_000): Value(3, 4),
                Key(12, 1000, 4_000_000_000): Value(100, 200)}
        with patch('socket_collector.matching_owner', side_effect=lambda pid, *_: pid != 12):
            self.assertEqual(owner_rows(rows, None), {1000: [(10, 2 * TICKS, 8, 9)],
                                                    1001: [(11, 3 * TICKS, 3, 4)]})
            self.assertEqual(owner_rows(rows, 1000), {1000: [(10, 2 * TICKS, 8, 9)]})
        self.assertEqual(len(rows), 1)

    def test_owner_and_routing(self) -> None:
        """Validate live credentials and route exact lifetime scheduler requests."""
        start = start_ticks(os.getpid())
        self.assertTrue(matching_owner(os.getpid(), os.getuid(), start))
        self.assertFalse(matching_owner(os.getpid(), os.getuid(), start + 1))
        with patch.object(commands, 'collect', return_value={}) as collect, patch.object(commands, 'render'):
            commands.execute(commands.parser().parse_args(['scheduler', '42', '99', 'batch', '--yes']))
            self.assertEqual(collect.call_args.args[0], ['scheduler', '42', '99', 'batch', '--yes'])
            commands.execute(commands.parser().parse_args(['proportional-memory']))
            self.assertEqual(collect.call_args.args[0][0], 'proportional-memory')


if __name__ == '__main__':
    unittest.main()
