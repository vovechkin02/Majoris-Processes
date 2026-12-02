"""Verify local administration routing, lifetime guards and runtime measurement provenance."""

from pathlib import Path
import socket
from types import SimpleNamespace
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src/cli'), str(ROOT / 'src/system')]
import commands
from observations import Budget
import runtime_inventory as runtime
from terminal_monitor import TerminalMonitor, management_request

VM = '12345678-1234-1234-1234-123456789abc'


class ManagementCompletionTests(unittest.TestCase):
    """Exercise new features without mutating real services or runtime workloads."""

    def test_diagnostic_routing(self) -> None:
        """Require exact process lifetimes and confirmation for disruptive diagnostics."""
        with patch.object(commands, 'collect', return_value={}) as collect, \
                patch.object(commands, 'render'):
            for arguments in (['diagnostic', 'stacks', '--pid', '12', '--start-time-ticks', '99'],
                              ['diagnostic', 'core', '--pid', '12', '--yes'],
                              ['diagnostic', 'dump-delete', '--yes'],
                              ['diagnostic', 'sample', '--pid', '12', '--start-time-ticks', '01']):
                with self.assertRaises(ValueError):
                    commands.execute(commands.parser().parse_args(arguments))
            collect.assert_not_called()
            commands.execute(commands.parser().parse_args(['diagnostic', 'sample', '--pid', '12',
                                                          '--start-time-ticks', '99']))
            self.assertEqual(collect.call_args.args[0][1:5], ['sample', '12', '99', '--json'])
            commands.execute(commands.parser().parse_args(['inspect', '12', '--start-time-ticks', '99']))
            self.assertEqual(collect.call_args.args[0], ['inspect', '12', 'general', '99'])
            commands.execute(commands.parser().parse_args(['nice', '12', '99', '10', '--yes']))
            self.assertEqual(collect.call_args.args[0], ['nice', '12', '99', '10', '--yes'])

    def test_live_diagnostic_protocol(self) -> None:
        """Run an actual bounded read-only report through the shared CLI decoder."""
        result = commands.collect([str(ROOT / 'src/diagnostics/diagnostics_main.py'),
                                   'report', '0', '0', '--json', '--', '', ''],
                                  'diagnostic', Path(sys.executable), timeout=25)
        self.assertIn('/proc/meminfo', result['rows'][0]['report'])

    def test_terminal_management(self) -> None:
        """Stage explicit exact-target requests; inferred runtime rows cannot be mutated."""
        process = {'pid': 12, 'start_time_ticks': '99'}
        service = {'target': 'demo.service', 'identity': 'token', 'manager': 'user'}
        workload = {'path': '/demo.service', 'unit': 'demo.service', 'identity': 'token'}
        machine = {'target': 'demo', 'runtime': 'nspawn', 'identity': 'token'}
        self.assertEqual(management_request(0, process, 'affinity 0-3')[0],
                         ['affinity', '12', '99', '0-3', '--yes'])
        self.assertIn('--user', management_request(2, service, 'restart')[0])
        self.assertIn('--value=/dev/sda 1M', management_request(4, workload,
                      'set IOReadBandwidthMax /dev/sda 1M')[0])
        self.assertIn('--runtime=nspawn', management_request(6, machine, 'stop')[0])
        for view, row, action in ((6, machine, 'start'), (6, {'target': 'demo'}, 'stop'),
                                  (0, {'pid': 12}, 'nice 5'), (4, workload, 'destroy')):
            with self.assertRaises(ValueError):
                management_request(view, row, action)
        monitor = TerminalMonitor(None, commands.select_rows, commands.format_value, commands.safe_text, 2)
        monitor.view = 2
        monitor.sort = 0
        monitor.accept({'rows': [service], 'warning': ''})
        rows = monitor.visible_rows()
        monitor.handle(ord('m'), rows, 10)
        for key in 'restart':
            monitor.handle(ord(key), rows, 10)
        self.assertFalse(monitor.handle(10, rows, 10))
        self.assertTrue(monitor.handle(ord('y'), rows, 10))
        self.assertEqual(monitor.pending_command[1], 'service-control')
        monitor.handle(ord('n'), rows, 10)
        self.assertIsNone(monitor.pending_command)

    def test_nspawn_identity_and_controls(self) -> None:
        """Authorize only registered nspawn containers with stable leader lifetimes."""
        text = ('Name=demo\nId=' + 'a' * 32 + '\nClass=container\nService=systemd-nspawn\n'
                'Leader=123\nTimestampMonotonic=456\nState=running\nUnit=machine-demo.scope\n')
        with patch.object(runtime, 'invoke', return_value=text) as invoke, \
                patch.object(runtime, 'proc_group', return_value=('/machine.slice/machine-demo.scope', '99')):
            values = runtime.inspect('nspawn', 'demo', Budget(), True)
            token = runtime.identity('nspawn', values)
            runtime.control('nspawn', 'demo', token, 'stop', Budget())
            self.assertEqual(invoke.call_args.args[0][-3:], ['poweroff', '--', 'demo'])
            with self.assertRaises(ValueError):
                runtime.control('nspawn', 'demo', 'stale', 'restart', Budget())
            with self.assertRaises(ValueError):
                runtime.control('nspawn', 'demo', token, 'pause', Budget())
            with self.assertRaises(ValueError):
                runtime.inspect('nspawn', '--host', Budget(), True)
        with patch.object(runtime, 'invoke', return_value=text.replace('systemd-nspawn', 'libvirt')):
            self.assertFalse(runtime.inspect('nspawn', 'demo', Budget()))

    def test_rootless_socket(self) -> None:
        """Reject symlink and public directory endpoints even when a socket exists."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = root / '1234'
            directory.mkdir(mode=0o700)
            endpoint = directory / 'docker.sock'
            with socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(endpoint))
                # The fixture runs as the sandbox UID; model the intended owner explicitly.
                real_lstat = Path.lstat

                def owned(path):
                    """Retain real file types and permissions while modeling a nonroot owner."""
                    info = real_lstat(path)
                    return SimpleNamespace(st_uid=1234, st_mode=info.st_mode)

                with patch.object(runtime.os, 'getuid', return_value=1234), \
                        patch.object(Path, 'lstat', owned):
                    self.assertEqual(runtime.rootless_socket(root), endpoint)
                    directory.chmod(0o755)
                    with self.assertRaises(ValueError):
                        runtime.rootless_socket(root)
                    directory.chmod(0o700)
                    endpoint.unlink()
                    endpoint.symlink_to('/run/docker.sock')
                    with self.assertRaises(ValueError):
                        runtime.rootless_socket(root)
                with patch.object(runtime.os, 'getuid', return_value=0):
                    with self.assertRaises(ValueError):
                        runtime.rootless_socket(root)
                with patch.object(runtime, 'rootless_socket', return_value=endpoint):
                    self.assertEqual(runtime.base('docker-rootless')[1], '--host=unix://' + str(endpoint))

    def test_vm_association_and_namespace_counters(self) -> None:
        """Associate a stable exact UUID and expose network scope without false exclusivity."""
        with tempfile.TemporaryDirectory() as temporary:
            proc = Path(temporary)
            directory = proc / '123'
            directory.mkdir()
            group = '/machine.slice/machine-qemu-demo.scope'
            (directory / 'stat').write_text('123 (qemu) S ' + '0 ' * 18 + '99\n')
            (directory / 'cgroup').write_text('0::' + group + '\n')
            (directory / 'exe').symlink_to('/usr/bin/qemu-system-x86_64')
            (directory / 'cmdline').write_bytes(b'qemu\0-uuid\0' + VM.encode() + b'\0')
            candidate = {'metric': 'VM candidate', 'cgroup': group, 'accounting': {'memory.current': 100},
                         'observed_processes': [{'pid': 123, 'start_time_ticks': '99'}]}
            result = runtime.vm_members(VM, [candidate], proc, Budget())
            self.assertEqual(result['host_process']['pid'], 123)
            self.assertFalse(runtime.vm_members(VM, [candidate, candidate], proc, Budget()))
            (directory / 'ns').mkdir()
            (directory / 'ns/net').touch()
            (directory / 'net').mkdir()
            (directory / 'net/dev').write_text('header\nheader\neth0: 10 0 0 0 0 0 0 0 20 0 0 0 0 0 0 0\n')
            result = runtime.network_namespace(123, '99', proc, Budget())
            self.assertEqual(result['namespace_network_counters']['eth0'], {'rx_bytes': 10, 'tx_bytes': 20})
            self.assertIn('may be shared', result['network_scope'])
            self.assertFalse(runtime.network_namespace(123, '98', proc, Budget()))


if __name__ == '__main__':
    unittest.main()
