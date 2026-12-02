"""Verify large-inventory presentation, adaptive backoff and headless ELF checks."""

from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/cli'))
sys.path.insert(0, str(ROOT / 'tools'))
from commands import select_rows
from terminal_monitor import refresh_delay
from qualify_installation import check_headless_links


class ScalabilityTests(unittest.TestCase):
    """Check bounded presentation behavior without needing live server workloads."""

    def test_large_inventory(self) -> None:
        """Retain all 50,000 rows, with missing values last and no mutated input."""
        rows = [{'pid': pid, 'uid': pid % 10, 'name': f'worker-{pid}',
                 'cpu_percent': None if pid % 7 == 0 else pid}
                for pid in range(1, 50001)]
        for descending in (False, True):
            result = select_rows(rows, '', 'cpu_percent', descending)
            self.assertEqual(len(result), 50000)
            known = [row['cpu_percent'] for row in result if row['cpu_percent'] is not None]
            self.assertEqual(known, sorted(known, reverse=descending))
            self.assertTrue(all(row['cpu_percent'] is None for row in result[len(known):]))
        self.assertEqual(rows[0]['pid'], 1)
        filtered = select_rows(rows, 'uid:5 worker-', 'pid', False)
        self.assertEqual(len(filtered), 5000)
        self.assertEqual(select_rows([{}], '', 'pid', False), [])

    def test_refresh_backoff(self) -> None:
        """Honor the requested interval and cap the extra idle time under slow collection."""
        self.assertEqual(refresh_delay(5, 0.1), 5)
        self.assertEqual(refresh_delay(5, 8), 16)
        self.assertEqual(refresh_delay(5, 180), 60)
        self.assertEqual(refresh_delay(30, 2), 30)

    def test_headless_dependencies(self) -> None:
        """Accept GLib and reject direct GTK linkage in each headless ELF target."""
        good = subprocess.CompletedProcess([], 0, ' (NEEDED) Shared library: [libgio-2.0.so.0]')
        bad = subprocess.CompletedProcess([], 0, ' (NEEDED) Shared library: [libgtk-4.so.1]')
        with patch('qualify_installation.subprocess.run', return_value=good) as execute:
            check_headless_links(Path('/fixture'))
            self.assertEqual(execute.call_count, 3)
        with patch('qualify_installation.subprocess.run', return_value=bad):
            with self.assertRaisesRegex(ValueError, 'Graphical ELF dependency'):
                check_headless_links(Path('/fixture'))


if __name__ == '__main__':
    unittest.main()
