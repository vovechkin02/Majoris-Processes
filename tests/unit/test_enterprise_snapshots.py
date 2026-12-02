"""Verify bounded immutable process presentation and CLI continuation contracts."""

import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/cli'))
import commands


def inventory(count: int, candidates: int | None = None) -> dict:
    """Construct an unsorted cache fixture with realistic display metadata."""
    return {'schema_version': 1, 'kind': 'processes', 'source': 'personal-monitor',
            'presentation_version': 1, 'monotonic_us': 9_000_000_000,
            'observed_realtime_us': 10_000_000_000, 'warning': '',
            'candidates': count if candidates is None else candidates,
            'logical_cpus': 16, 'memory_total': 16 * 1024**3,
            'memory_available': 8 * 1024**3, 'host_cpu_percent': 2,
            'graphics_limited': False,
            'rows': [{'pid': pid, 'start_time_ticks': str(pid * 19),
                      'name': f'worker-{pid}', 'uid': 1000,
                      'app_id': 'org.example.Worker.desktop',
                      'app_name': 'Worker', 'cgroup': '/system.slice/example.service',
                      'cpu_percent': None, 'resident_bytes': 4096,
                      'executable': '/usr/bin/' + 'worker-' * 12,
                      'architecture': 'amd64', 'virtual_bytes': 8192,
                      'gpu_percent': 3, 'graphics_clients': {'0000:00:02.0/i915/1/render': 3}}
                     for pid in range(count, 0, -1)]}


class EnterpriseSnapshotTests(unittest.TestCase):
    """Exercise frozen inventory paging, explicit truncation and private projection routing."""

    def test_large_transport(self) -> None:
        """Reassemble a cache above the former 4 MiB whole-inventory limit."""
        result = inventory(12000)
        self.assertGreater(len(json.dumps(result)), 4 * 1024**2)
        pages = [json.loads(page) for page in commands.shared_process_pages(result)]
        rows = []
        previous = 0
        for index, page in enumerate(pages):
            self.assertEqual(page['snapshot_stamp'], result['monotonic_us'])
            self.assertEqual(page['page_after_pid'], previous)
            self.assertEqual(page['desktop_rows'], 12000)
            self.assertFalse(page['coverage_incomplete'])
            self.assertLessEqual(len(page['rows']), 256)
            self.assertLessEqual(len(json.dumps(page)), 4 * 1024**2)
            rows.extend(page['rows'])
            if index + 1 < len(pages):
                previous = page['next_after_pid']
                self.assertEqual(previous, page['rows'][-1]['pid'])
            else:
                self.assertIsNone(page['next_after_pid'])
        self.assertEqual(rows, list(reversed(result['rows'])))
        self.assertEqual(result['rows'][0]['pid'], 12000)

    def test_coverage_cap_and_empty(self) -> None:
        """Distinguish an omitted lifetime, a deliberate cap and an empty inventory."""
        result = inventory(9, 11)
        pages = [json.loads(page) for page in commands.shared_process_pages(result, 2, 5)]
        self.assertEqual([row['pid'] for page in pages for row in page['rows']], [1, 2, 3, 4, 5])
        self.assertTrue(all(page['coverage_incomplete'] for page in pages))
        self.assertEqual(pages[-1]['snapshot_rows'], 9)
        self.assertEqual(pages[-1]['desktop_rows'], 5)
        self.assertIsNone(pages[-1]['next_after_pid'])
        empty = json.loads(next(commands.shared_process_pages(inventory(0))))
        self.assertEqual(empty['rows'], [])
        self.assertFalse(empty['coverage_incomplete'])
        self.assertIsNone(empty['next_after_pid'])

    def test_byte_budget(self) -> None:
        """Shrink an oversized multi-row page, but reject an oversized single row."""
        result = inventory(3)
        for row in result['rows']:
            row['name'] = 'x' * (2 * 1024**2)
        pages = list(commands.shared_process_pages(result))
        self.assertEqual(len(pages), 3)
        self.assertTrue(all(len(page) <= 4 * 1024**2 for page in pages))
        result['rows'][0]['name'] = 'x' * (4 * 1024**2)
        with self.assertRaises(ValueError):
            list(commands.shared_process_pages(result))
        with patch.object(commands, 'MAX_BYTES', 1024):
            with self.assertRaises(ValueError):
                list(commands.shared_process_pages(inventory(10)))

    def test_invalid_identity_and_source(self) -> None:
        """Reject duplicate, noncanonical and untrusted identities before emitting pages."""
        for bad in (True, -1, 0, 2**31, '5', 2):
            result = inventory(2)
            result['rows'][1]['pid'] = bad
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                list(commands.shared_process_pages(result))
        result = inventory(2, 1)
        with self.assertRaises(ValueError):
            list(commands.shared_process_pages(result))
        result = inventory(2)
        result['source'] = 'live'
        with self.assertRaises(ValueError):
            list(commands.shared_process_pages(result))

    def test_single_private_cache_read(self) -> None:
        """Stream all pages after one context-checked read, without a live collection."""
        result = inventory(600)
        args = commands.parser().parse_args(['list', '--shared-only', '--shared-pages', '--format', 'json'])
        stream = io.StringIO()
        with patch.object(commands, 'shared_observation', return_value=result) as shared, \
                patch.object(commands, 'collect') as live, contextlib.redirect_stdout(stream):
            commands.execute(args)
        shared.assert_called_once_with(['list'], 'processes', 45, cache_only=True)
        live.assert_not_called()
        self.assertEqual(len(stream.getvalue().splitlines()), 3)
        for invalid in (['--search', 'worker'], ['--limit', '10'], ['--shared']):
            args = commands.parser().parse_args(['list', '--shared-only', '--shared-pages',
                                                '--format', 'json', *invalid])
            with patch.object(commands, 'shared_observation') as shared, self.assertRaises(ValueError):
                commands.execute(args)
            shared.assert_not_called()

    def test_long_uptime_and_ordered_continuation(self) -> None:
        """Accept long-running host generations and preserve exact PID continuation."""
        stamp = 9_000_000_000
        args = commands.parser().parse_args(['list', '--shared-only', '--limit', '2',
                                            '--after-pid', '2', '--snapshot-stamp', str(stamp)])
        self.assertEqual(args.snapshot_stamp, stamp)
        for value in ('0', '-1', str(2**63), '1e6'):
            with self.assertRaises(commands.argparse.ArgumentTypeError):
                commands.snapshot_stamp(value)
        result = inventory(6)
        result['rows'].reverse()
        expected = commands.process_page(result, 2, 2, stamp)
        self.assertEqual(commands.process_page(result, 2, 2, stamp, ordered=True), expected)
        self.assertEqual([row['pid'] for row in expected['rows']], [3, 4])
        self.assertIsNone(commands.process_page(result, 6, 2, stamp, ordered=True)['next_after_pid'])
        with self.assertRaises(ValueError):
            commands.process_page(result, 2, 2, stamp + 1, ordered=True)


if __name__ == '__main__':
    unittest.main()
