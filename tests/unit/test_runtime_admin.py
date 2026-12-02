"""Verify local runtime inventory, bounded commands and optimistic administration guards."""

import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/system'))

from observations import Budget
import runtime_inventory as runtime
import service_admin as services
from system_main import collect, parser

CONTAINER = 'a' * 64
VM = '12345678-1234-1234-1234-123456789abc'


class RuntimeAdminTests(unittest.TestCase):
    """Exercise providers with controlled replies rather than managing host workloads."""

    def test_unit_inventory_and_accounting(self) -> None:
        """Retain zero, reject unknown counters and expose failure and timer fields."""
        values = {'Id': 'demo.service', 'LoadState': 'loaded', 'ActiveState': 'failed',
                  'NRestarts': '3', 'ExecMainStatus': '1', 'MemoryCurrent': '0',
                  'IPAccounting': 'no', 'IPIngressBytes': '5', 'IOAccounting': 'yes',
                  'IOReadBytes': '7', 'IOWriteBytes': str(2**64 - 1)}
        row = services.service_row(values, False)
        self.assertEqual(row['MemoryCurrent'], 0)
        self.assertEqual(row['NRestarts'], 3)
        self.assertIsNone(row['IPIngressBytes'])
        self.assertEqual(row['IOReadBytes'], 7)
        self.assertIsNone(row['IOWriteBytes'])
        self.assertEqual(row['manager'], 'system')
        self.assertNotEqual(row['identity'], services.identity(values, True))
        for unit in ('-a.service', '../a.service', '*.service', 'a.service --user'):
            self.assertFalse(services.valid_unit(unit))
        with patch.object(services, 'invoke', return_value='12 demo.service start running\n'):
            self.assertEqual(services.inventory('jobs', False, Budget())[0]['job_id'], 12)

    def test_service_controls(self) -> None:
        """Validate exact identity before mutating and default to runtime-only mask."""
        values = {'Id': 'demo.service', 'LoadState': 'loaded', 'ActiveState': 'inactive'}
        token = services.identity(values, False)
        with patch.object(services, 'unit_details', return_value=values), \
                patch.object(services, 'invoke', return_value='') as run:
            with self.assertRaises(ValueError):
                services.control('demo.service', 'stale', 'mask', False, False, Budget())
            run.assert_not_called()
            services.control('demo.service', token, 'mask', False, False, Budget())
            self.assertEqual(run.call_args.args[0][-4:],
                             ['mask', '--runtime', '--', 'demo.service'])
            services.control('demo.service', token, 'unmask', False, True, Budget())
            self.assertEqual(run.call_args.args[0][-3:], ['unmask', '--', 'demo.service'])
            with self.assertRaises(ValueError):
                services.control('demo.service', token, 'start', False, True, Budget())

    def test_exact_container_identity(self) -> None:
        """Do not manage short IDs, remote endpoints or changed container lifetimes."""
        data = '\n'.join(json.dumps(value) for value in
                         (CONTAINER, '/demo', 'running', 123, 'start-time'))
        with patch.object(runtime, 'invoke', return_value=data) as run:
            values = runtime.inspect('docker', CONTAINER, Budget(), True)
            self.assertEqual(values['pid'], 123)
            token = runtime.identity('docker', values)
            self.assertEqual(run.call_args.args[0][1], '--host=unix:///run/docker.sock')
            with self.assertRaises(ValueError):
                runtime.inspect('docker', 'abc', Budget(), True)
            with self.assertRaises(ValueError):
                runtime.control('docker', CONTAINER, 'stale', 'stop', Budget())
            runtime.control('docker', CONTAINER, token, 'restart', Budget())
            self.assertEqual(run.call_args.args[0][-5:],
                             ['restart', '--time', '10', '--', CONTAINER])
            self.assertNotEqual(token, runtime.identity('docker', {**values, 'pid': 124}))

    def test_vm_identity(self) -> None:
        """Map VM stop to graceful shutdown rather than destroy or force reset."""
        text = f'Id: 8\nName: demo\nUUID: {VM}\nState: running\nCPU(s): 4\n'
        with patch.object(runtime, 'invoke', return_value=text) as run:
            values = runtime.inspect('libvirt-system', VM, Budget(), True)
            token = runtime.identity('libvirt-system', values)
            runtime.control('libvirt-system', VM, token, 'stop', Budget())
            self.assertEqual(run.call_args.args[0],
                             ['/usr/bin/virsh', '--connect', 'qemu:///system', 'shutdown', VM])
            with self.assertRaises(ValueError):
                runtime.control('libvirt-system', VM, token, 'destroy', Budget())
        with patch.object(runtime, 'invoke', return_value='cpu.time=0\nnet.0.rx.bytes=99\n'
                          'block.0.path=/secret\nballoon.current=2048\n'):
            self.assertEqual(runtime.vm_counters('libvirt-system', VM, Budget()),
                             {'cpu.time': 0, 'net.0.rx.bytes': 99, 'balloon.current': 2048})

    def test_cgroup_discovery(self) -> None:
        """Associate observed process lifetimes with inferred read-only workload counters."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            proc = root / 'proc'
            sysfs = root / 'sys'
            group = '/system.slice/docker-' + CONTAINER + '.scope'
            directory = proc / '123'
            directory.mkdir(parents=True)
            (directory / 'stat').write_text('123 (a) S ' + '0 ' * 18 + '99\n')
            (directory / 'cgroup').write_text('0::' + group + '\n')
            counters = sysfs / 'fs/cgroup' / group.lstrip('/')
            counters.mkdir(parents=True)
            (counters / 'memory.current').write_text('4096\n')
            rows = runtime.inventory(proc, sysfs, Budget(), False)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['accounting']['memory.current'], 4096)
            self.assertEqual(rows[0]['observed_processes'][0]['start_time_ticks'], '99')
            self.assertNotIn('identity', rows[0])
            self.assertEqual(runtime.group_metrics('/../etc', sysfs, Budget()), {})

    def test_confirmation_and_cli(self) -> None:
        """Route read and mutation commands through the installed shared helper contract."""
        with self.assertRaises(ValueError):
            collect(parser().parse_args(['manager-reload']))
        spec = importlib.util.spec_from_file_location('commands', ROOT / 'src/cli/commands.py')
        commands = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(commands)
        with patch.object(commands, 'collect', return_value={}) as backend, \
                patch.object(commands, 'render'):
            commands.execute(commands.parser().parse_args(['containers', '--vendor']))
            self.assertIn('--vendor', backend.call_args.args[0])
            commands.execute(commands.parser().parse_args(['service-control', 'demo.service',
                                                          'token', 'mask', '--yes', '--user']))
            self.assertIn('--target=demo.service', backend.call_args.args[0])
            self.assertIn('--user', backend.call_args.args[0])
            self.assertIn('--yes', backend.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
