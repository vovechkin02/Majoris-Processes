"""Test the headless presentation, execution and private cache boundaries."""

import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/cli'))
import commands


def snapshot(kind: str = 'performance') -> dict:
    """Return a deterministic, current protocol fixture with missing and zero metrics."""
    return {'schema_version': 1, 'kind': kind,
            'monotonic_us': time.monotonic_ns() // 1000,
            'observed_realtime_us': time.time_ns() // 1000, 'warning': '',
            'rows': [{'resource': 'cpu', 'metric': '=bad\x1b[31m', 'value': None},
                     {'resource': 'memory', 'metric': 'usage', 'value': 0}]}


class HeadlessTests(unittest.TestCase):
    """Exercise the client and monitor without relying on a real desktop or daemon."""

    def test_protocol_and_rendering(self) -> None:
        """Preserve unavailable counters and sanitize table and spreadsheet presentation."""
        fixture = snapshot()
        self.assertEqual(commands.decode(json.dumps(fixture).encode(), 'performance'), fixture)
        with self.assertRaises(ValueError):
            commands.decode(b'{"schema_version":2}')
        with self.assertRaises(ValueError):
            commands.decode(b'{"schema_version":NaN}')
        with self.assertRaises(ValueError):
            commands.decode(json.dumps(fixture).encode(), 'users')
        for fmt in ('json', 'csv', 'table'):
            stream = io.StringIO()
            commands.render(fixture, fmt, stream)
            output = stream.getvalue()
            if fmt == 'json':
                self.assertIsNone(json.loads(output)['rows'][0]['value'])
                self.assertEqual(json.loads(output)['rows'][1]['value'], 0)
            elif fmt == 'csv':
                self.assertIn("'=bad", output)
            else:
                self.assertNotIn('\x1b', output)
                self.assertIn('—', output)

    def test_private_cache(self) -> None:
        """Require private, regular output and reject stale or symlinked cached data."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'snapshot.json'
            fixture = snapshot()
            commands.publish(path, fixture)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            self.assertEqual(commands.read_cached(path, 90), fixture)
            fixture['monotonic_us'] -= 100_000_000
            commands.publish(path, fixture)
            with self.assertRaisesRegex(ValueError, 'stale'):
                commands.read_cached(path, 10)
            path.unlink()
            path.symlink_to(Path(directory) / 'missing')
            with self.assertRaises(PermissionError):
                commands.publish(path, snapshot())
            with self.assertRaises(OSError):
                commands.read_cached(path, 90)
            path.unlink()
            Path(directory).chmod(0o755)
            with self.assertRaises(PermissionError):
                commands.publish(path, snapshot())

    def test_backend_execution(self) -> None:
        """Collect a real child response and reject a failing or oversized protocol."""
        with tempfile.TemporaryDirectory() as directory:
            helper = Path(directory) / 'helper'
            fixture = snapshot()
            helper.write_text('#!/usr/bin/python3\nprint(' +
                              repr(json.dumps(fixture)) + ')\n')
            helper.chmod(0o700)
            self.assertEqual(commands.collect(['performance'], 'performance', helper), fixture)
            helper.write_text('#!/usr/bin/python3\nraise SystemExit(3)\n')
            with self.assertRaisesRegex(ValueError, 'status 3'):
                commands.collect(['performance'], 'performance', helper)
            helper.write_text('#!/usr/bin/python3\nprint("x" * 2048)\n')
            with patch.object(commands, 'MAX_BYTES', 128), self.assertRaises(ValueError):
                commands.collect(['performance'], 'performance', helper)
            helper.write_text('#!/usr/bin/python3\nimport time\ntime.sleep(60)\n')
            with patch.object(commands, 'TIMEOUT_SECONDS', 0.1), \
                    self.assertRaisesRegex(ValueError, 'budget'):
                commands.collect(['performance'], 'performance', helper)

    def test_monitor_once(self) -> None:
        """Use the same backend response for a read-only service snapshot."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'snapshot.json'
            fixture = snapshot()
            with patch.object(commands, 'collect', return_value=fixture) as collect:
                commands.monitor(path, 30, once=True)
                collect.assert_called_once_with(['performance'], 'performance')
            self.assertEqual(commands.read_cached(path, 90), fixture)

    def test_cli_arguments_and_filtering(self) -> None:
        """Require explicit signal confirmation and apply resource and user filters."""
        parser = commands.parser()
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(['signal', '42', '123', 'terminate'])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            parser.parse_args(['top', '--interval', '1'])
        with patch.object(commands, 'collect', return_value=snapshot()), \
                patch.object(commands, 'render') as render:
            commands.execute(parser.parse_args(['performance', 'memory', '--format', 'json']))
            result, fmt = render.call_args.args
            self.assertEqual(fmt, 'json')
            self.assertEqual([row['resource'] for row in result['rows']], ['memory'])
        args = parser.parse_args(['signal', '42', '123', 'terminate', '--yes'])
        with patch.object(commands, 'collect', return_value=snapshot('signal')) as collect, \
                patch.object(commands, 'render'):
            commands.execute(args)
            collect.assert_called_once_with(['signal', '42', '123', 'terminate', '--yes'],
                                            'signal')

    def test_package_boundaries(self) -> None:
        """Ensure headless packages and the service do not require the desktop package."""
        control = (ROOT / 'debian/control').read_text()
        for paragraph in control.split('\n\n')[2:]:
            self.assertNotIn('libgtk-4', paragraph)
            self.assertNotIn('libadwaita', paragraph)
        unit = (ROOT / 'data/majoris-processes-system-monitor.service.in').read_text()
        self.assertIn('DynamicUser=yes', unit)
        self.assertIn('CapabilityBoundingSet=\n', unit)
        self.assertIn('RuntimeDirectoryMode=0700', unit)
        self.assertIn('dh_installsystemd --no-enable --no-start',
                      (ROOT / 'debian/rules').read_text())


if __name__ == '__main__':
    unittest.main()
