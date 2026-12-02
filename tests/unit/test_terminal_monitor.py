"""Exercise terminal navigation, lifetime confirmation, unit formatting and cancellation."""

import curses
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/cli'))
import commands
from terminal_monitor import TerminalMonitor, row_identity


def row(pid: int, ticks: str, cpu: float | None, state: str = 'S') -> dict:
    """Create a visible process observation with raw resource fields."""
    return {'pid': pid, 'start_time_ticks': ticks, 'uid': 1000, 'user': 'example',
            'name': 'worker', 'cpu_percent': cpu, 'state': state, 'kernel_thread': False}


def monitor() -> TerminalMonitor:
    """Create a terminal controller without starting a worker or curses session."""
    return TerminalMonitor(None, commands.select_rows, commands.format_value,
                           commands.safe_text, 2)


class TerminalTests(unittest.TestCase):
    """Verify terminal behavior independently of the compiled native backend."""

    def test_filters_and_units(self) -> None:
        """Sort numeric values before missing data and retain machine-unit semantics."""
        rows = [row(1, '100', None), row(2, '101', 2), row(3, '102', 12, 'Z')]
        for descending, expected in ((True, [3, 2, 1]), (False, [2, 3, 1])):
            result = commands.select_rows(rows, '', 'cpu_percent', descending)
            self.assertEqual([item['pid'] for item in result], expected)
        self.assertEqual(commands.select_rows(rows, 'uid:1000 state:Z', 'pid', False),
                         [rows[2]])
        self.assertFalse(commands.select_rows(rows, 'uid:bad', 'pid', False))
        self.assertEqual(commands.format_value('resident_bytes', 1024), '1.0 KiB')
        self.assertEqual(commands.format_value('resident_bytes', 1000, True), '1.0 kB')
        self.assertEqual(commands.format_value('socket_bytes_per_second', 125000,
                                               False, True), '1.00 Mb/s')
        self.assertIsNone(commands.format_value('resident_bytes', None))

    def test_identity_and_confirmation(self) -> None:
        """Require exact start ticks and an explicit affirmative key for signals."""
        view = monitor()
        view.accept({'rows': [row(42, '100', 2)], 'warning': ''})
        rows = view.visible_rows()
        self.assertFalse(view.handle(ord('k'), rows, 10))
        self.assertEqual(view.pending_action, (42, '100', 'terminate'))
        self.assertFalse(view.handle(ord('n'), rows, 10))
        self.assertIsNone(view.pending_action)
        view.handle(ord('z'), rows, 10)
        self.assertTrue(view.handle(ord('y'), rows, 10))
        self.assertEqual(view.pending_action, (42, '100', 'suspend'))
        for invalid in ('0', '01', '-1', '999999999999999999999'):
            self.assertIsNone(row_identity(row(42, invalid, 2)))

    def test_navigation_selection_and_cache(self) -> None:
        """Preserve lifetime selection, cancel search editing and avoid repeated sorting."""
        view = monitor()
        view.accept({'rows': [row(42, '100', 2), row(43, '101', 4)], 'warning': ''})
        rows = view.visible_rows()
        self.assertIs(rows, view.visible_rows())
        view.handle(curses.KEY_DOWN, rows, 10)
        view.accept({'rows': [row(42, '100', 5), row(43, '101', 2)], 'warning': ''})
        self.assertEqual(view.selected(view.visible_rows())['pid'], 42)
        view.handle(ord('/'), view.visible_rows(), 10)
        view.handle(ord('w'), view.visible_rows(), 10)
        view.handle(10, view.visible_rows(), 10)
        self.assertEqual(view.search, 'w')
        view.handle(9, view.visible_rows(), 10)
        self.assertEqual(view.view, 1)
        self.assertFalse(view.rows)
        self.assertEqual(view.sort, 0)

    def test_backend_cancel(self) -> None:
        """Cancel and reap an isolated backend without waiting for its normal deadline."""
        with tempfile.TemporaryDirectory() as directory:
            backend = Path(directory) / 'helper'
            backend.write_text('#!/usr/bin/python3\nimport time\ntime.sleep(60)\n')
            backend.chmod(0o700)
            cancel = threading.Event()
            cancel.set()
            start = time.monotonic()
            with self.assertRaisesRegex(ValueError, 'canceled'):
                commands.collect([], 'processes', backend, cancel=cancel)
            self.assertLess(time.monotonic() - start, 3)

    def test_noninteractive_refusal(self) -> None:
        """Refuse terminal mode on redirected input instead of emitting escape sequences."""
        with patch.object(sys.stdin, 'isatty', return_value=False):
            with self.assertRaisesRegex(ValueError, 'interactive terminal'):
                commands.execute(commands.parser().parse_args(['tui']))

    def test_terminal_session(self) -> None:
        """Exercise actual curses initialization, view switching and clean quit on a PTY."""
        code = '''import curses, sys
from terminal_monitor import TerminalMonitor
import commands

def observe(arguments, kind, cancel):
    return {'rows': [], 'warning': 'fixture observation'}

curses.wrapper(TerminalMonitor(observe, commands.select_rows, commands.format_value,
                               commands.safe_text, 2).run)
'''
        master, slave = pty.openpty()
        env = dict(os.environ, TERM='xterm', PYTHONPATH=str(ROOT / 'src/cli'),
                   PYTHONDONTWRITEBYTECODE='1')
        child = subprocess.Popen([sys.executable, '-c', code], stdin=slave,
                                 stdout=slave, stderr=slave, env=env)
        os.close(slave)
        captured = bytearray()
        try:
            deadline = time.monotonic() + 5
            while b'Processes' not in captured and time.monotonic() < deadline:
                if select.select([master], [], [], 0.1)[0]:
                    captured.extend(os.read(master, 65536))
            self.assertIn(b'Processes', captured)
            os.write(master, b'\tq')
            self.assertEqual(child.wait(timeout=5), 0)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
            os.close(master)


if __name__ == '__main__':
    unittest.main()
