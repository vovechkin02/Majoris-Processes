"""Qualify independent exit checkpoints, fair accounting and health coverage."""

import contextlib
import io
import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in
                ('system', 'history', 'accounting', 'cli')]
import commands
import exit_history
import sampling
from history_monitor import host_rows, service_rows, storage_rows
from observations import Budget
from socket_collector import retained_rows
from system_history import connection, query, record, TIERS


def binary(pid: int, uid: int = 1000) -> bytes:
    """Build a complete trusted-format fixture without enabling kernel accounting."""
    return struct.pack('<BBH6If8H16s', 0, 3, 0, 0, uid, 1000, pid, 1,
                       1700000000, 50.0, 100, 200, 0, 0, 0, 0, 0, 0, b'task')


class AccountingReliabilityTests(unittest.TestCase):
    """Exercise restart-safe retention and conservative partial-observation semantics."""

    def setUp(self) -> None:
        """Create isolated state and a fixture log readable under test permissions."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.path = self.root / 'pacct'
        self.state = self.root / 'exit-history'
        self.now = int(time.time())

    def refresh(self) -> Budget:
        """Simulate a trusted root-owned source even on unprivileged test runners."""
        budget = Budget(10)
        real_stat = os.fstat

        def trusted(fd: int):
            """Only override the accounting fixture's ownership, not SQLite files."""
            info = real_stat(fd)
            if os.readlink(f'/proc/self/fd/{fd}').startswith(str(self.path)):
                return type('Info', (), {'st_mode': info.st_mode, 'st_uid': 0,
                            'st_size': info.st_size, 'st_dev': info.st_dev,
                            'st_ino': info.st_ino})()
            return info

        with patch('exit_history.os.fstat', side_effect=trusted), \
                patch('exit_history.os.getuid', return_value=1000):
            exit_history.refresh(self.state, budget, self.path)
        return budget

    def records(self) -> list[int]:
        """Return retained fixture PIDs for the owning UID in chronological order."""
        with patch('exit_history.os.getuid', return_value=1000):
            return sorted(row['pid'] for row in exit_history.retained(self.state, 100))

    def test_append_rename_and_partial(self) -> None:
        """Advance checkpoints only over complete records and follow renamed inodes."""
        self.path.write_bytes(binary(1) + binary(2)[:10])
        self.refresh()
        self.assertEqual(self.records(), [1])
        with self.path.open('ab') as stream:
            stream.write(binary(2)[10:] + binary(3, 1001))
        self.refresh()
        self.refresh()
        self.path.rename(self.path.with_name('pacct.1'))
        self.path.write_bytes(binary(4))
        self.refresh()
        self.assertEqual(self.records(), [1, 2, 4])

    def test_copied_rotation(self) -> None:
        """Verify copied bytes before skipping a previously ingested prefix."""
        self.path.write_bytes(binary(1) + binary(2))
        self.refresh()
        with self.path.open('ab') as stream:
            stream.write(binary(3))
        shutil.copyfile(self.path, self.path.with_name('pacct.1'))
        self.path.write_bytes(binary(4))
        self.refresh()
        self.refresh()
        self.assertEqual(self.records(), [1, 2, 3, 4])

    def test_batch_checkpoint_and_retention(self) -> None:
        """Bound imported records per call and resume without duplication."""
        self.path.write_bytes(b''.join(binary(pid) for pid in range(1, 6)))
        with patch.object(exit_history, 'MAX_BATCH', 2), \
                patch.object(exit_history, 'MAX_RECORDS', 3):
            for _ in range(4):
                self.refresh()
        self.assertEqual(self.records(), [3, 4, 5])

    def test_metrics_rotation_and_boot(self) -> None:
        """Keep recent series across pages, expire them and clear old boot snapshots."""
        state = self.root / 'history'
        rows = [{'resource': name, 'metric': 'Usage', 'identity': 'boot',
                 'unit': '%', 'value': 10} for name in ('a', 'b')]
        with connection(state, write=True) as database:
            for offset, items in ((0, rows[:1]), (30, rows[1:])):
                record(database, items, self.now + offset, str(offset), TIERS, '', [],
                       30, boot='boot')
            latest, _ = query(state, 'metrics', 0, 60, 10)
            self.assertEqual({row['resource'] for row in latest}, {'a', 'b'})
            record(database, rows[1:], self.now + 3601, 'expire', TIERS, '', [], 30,
                   boot='boot')
            latest, _ = query(state, 'metrics', 0, 60, 10)
            self.assertEqual([row['resource'] for row in latest], ['b'])
            record(database, rows[:1], self.now + 3602, 'reboot', TIERS, '', [], 30,
                   boot='new-boot')
            self.assertEqual([row['resource'] for row in query(state, 'metrics', 0, 60, 10)[0]],
                             ['a'])

    def test_health_not_limited_by_history_page(self) -> None:
        """Observe sustained threshold conditions even when omitted from history pages."""
        state = self.root / 'history'
        rule = {'id': 'hot', 'resource': 'gpu:b', 'metric': 'Temperature',
                'above': 90, 'recover': 80, 'seconds': 60}
        snapshot = {'rows': [{'resource': name, 'metric': 'Temperature',
                              'value': 95, 'unit': 'C'} for name in ('gpu:a', 'gpu:b')]}
        with connection(state, write=True) as database:
            for offset in (0, 30, 60):
                health = []
                page = host_rows(snapshot, 'boot', 1, health=health)
                self.assertEqual(page[0]['resource'], 'gpu:a')
                events = record(database, page, self.now + offset, str(offset), TIERS,
                                '', [rule], 30, health_rows=health)
            self.assertEqual(events[0]['resource'], 'gpu:b')
            self.assertEqual(events[0]['state'], 'active')

    def test_health_service_and_storage(self) -> None:
        """Expose every visible health observation before bounded history selection."""
        health = []
        services = {'rows': [{'scope': 'system', 'name': f'{name}.service',
                              'state': 'failed'} for name in ('a', 'b')]}
        self.assertEqual(len(service_rows(services, 'boot', limit=1, health=health)), 1)
        storage = {'rows': [{'resource': 'mount:' + name, 'metric': 'Inodes used',
                             'value': 99} for name in ('a', 'b')]}
        self.assertEqual(len(storage_rows(storage, 'boot', limit=1, health=health)), 1)
        self.assertEqual(len(health), 4)

    def test_owned_process_budget(self) -> None:
        """Unrelated UIDs never consume the expensive per-user sampling budget."""
        proc = self.root / 'proc'
        proc.mkdir()
        for pid in range(10000, 10006):
            directory = proc / str(pid)
            directory.mkdir()
            uid = 1000 if pid >= 10004 else 2000
            (directory / 'status').write_text(f'Uid:\t{uid} {uid} {uid} {uid}\n')
        with patch.object(sampling, 'MAX_PROCESSES', 1), \
                patch.object(sampling, 'read_process', return_value=None) as read:
            snapshot = sampling.sample(proc, self.root / 'power', 1000)
            self.assertEqual(snapshot.next_pid, 10004)
            self.assertTrue(snapshot.coverage_limited)
            self.assertEqual(read.call_args.args[0].name, '10004')
            sampling.sample(proc, self.root / 'power', 1000, snapshot.next_pid)
            self.assertEqual(read.call_args.args[0].name, '10005')

    def test_completed_socket_retention(self) -> None:
        """Retain validated vanished counters briefly, not reused or live-mismatched PIDs."""
        previous = retained_rows({1000: [(42, 1, 10, 20)]}, {}, 100)
        with patch('socket_collector.Path.exists', return_value=False):
            self.assertEqual(retained_rows({}, previous, 110), previous)
            self.assertEqual(retained_rows({}, previous, 131), {})
        with patch('socket_collector.Path.exists', return_value=True):
            self.assertEqual(retained_rows({}, previous, 110), {})

    def test_export_and_cli(self) -> None:
        """Expose distinct per-series freshness and forward explicit retention flags."""
        stream = io.StringIO()
        result = {'rows': [{'resource': 'test', 'value': 2, 'observed': 100,
                            'stale': True}], 'warning': ''}
        commands.render_metrics(result, stream)
        self.assertIn('majoris_processes_series_timestamp_seconds{', stream.getvalue())
        self.assertIn('majoris_processes_observation_stale{', stream.getvalue())
        with patch.object(commands, 'collect', return_value={'rows': [], 'warning': ''}) as collect, \
                patch.object(commands, 'render'):
            commands.execute(commands.parser().parse_args(['exit-accounting', '--retain', '--yes']))
            self.assertIn('--retain', collect.call_args.args[0])
            self.assertIn('--yes', collect.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
