"""Exercise advanced system parsers, live socket identity and shared headless routing."""

import importlib.util
import os
from pathlib import Path
import socket
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src/system'))
from accelerators import parse_mig_listing, parse_nvidia_xml
from connections import endpoint, inventory, parse_sockets, parse_unix
from observations import Budget, delta
from performance import (counters, cpu_list, cpu_snapshot, memory_values, mount_capacity,
                         mount_metrics, mount_rows, storage_metrics, utilization)
from system_main import parser


class SystemObservationTests(unittest.TestCase):
    """Test observation contracts without privileged services or physical accelerators."""

    def test_socket_decoding(self) -> None:
        """Preserve address byte order, queues, listening state and creator UID."""
        ipv4 = '0100007F' if sys.byteorder == 'little' else '7F000001'
        ipv6 = '00000000000000000000000001000000' if sys.byteorder == 'little' else '0' * 31 + '1'
        self.assertEqual(endpoint(ipv4 + ':0016', False), '127.0.0.1:22')
        self.assertEqual(endpoint(ipv6 + ':01BB', True), '[::1]:443')
        text = f'header\n0: {ipv4}:0016 00000000:0000 0A 00000002:00000003 0:0 0 1000 0 123\n'
        row = parse_sockets(text, 'tcp', 'net:[1]')[0]
        self.assertEqual((row['state'], row['uid'], row['inode']), ('Listening', 1000, 123))
        self.assertEqual((row['tx_queue_bytes'], row['rx_queue_bytes']), (2, 3))
        self.assertIsNone(row['owners'])
        self.assertEqual(parse_sockets('header\nmalformed', 'tcp', 'net:[1]'), [])
        unix = parse_unix('header\n0: 2 0 00010000 0001 01 42 /path with spaces', 'net:[2]')
        self.assertEqual((unix[0]['state'], unix[0]['local']), ('Listening', '/path with spaces'))

    def test_live_listener_ownership(self) -> None:
        """Observe a disposable loopback listener and match its actual owning lifetime."""
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen()
            local = f'127.0.0.1:{listener.getsockname()[1]}'
            rows = inventory(Path('/proc'), Budget(), 4096, local, listening=True)
            matching = [row for row in rows if row['local'] == local and row['protocol'] == 'tcp']
            self.assertEqual(len(matching), 1)
            owners = matching[0]['owners'] or []
            self.assertTrue(any(owner['pid'] == os.getpid() and owner['start_time_ticks'] > 0
                                for owner in owners))

    def test_protocol_alignment_and_resets(self) -> None:
        """Reject malformed header pairs and decreasing counters rather than invent rates."""
        self.assertEqual(counters('Tcp: RetransSegs CurrEstab\nTcp: 7 2\nIp: Bad\nUdp: 1'),
                         {'Tcp.RetransSegs': 7, 'Tcp.CurrEstab': 2})
        self.assertIsNone(delta(7, 2))
        self.assertIsNone(delta(None, 0))
        self.assertEqual(delta(7, 7), 0)

    def test_numa_and_memory_units(self) -> None:
        """Use weighted per-node CPU times and distinguish huge page counts from bytes."""
        before, _ = cpu_snapshot('cpu0 1 0 0 9 0 0 0 0 99 0\ncpu1 2 0 0 8 0 0 0 0\n')
        after, _ = cpu_snapshot('cpu0 6 0 0 14 0 0 0 0 99 0\ncpu1 2 0 0 38 0 0 0 0\n')
        self.assertEqual(cpu_list('0-1,3,5-4,999999'), {0, 1, 3})
        self.assertEqual(utilization({0, 1}, before, after), 12.5)
        self.assertIsNone(utilization({0, 2}, before, after))
        self.assertIsNone(utilization({0}, after, before))
        self.assertEqual(memory_values('Node 0 MemTotal: 128 kB\nHugePages_Free: 3\n'),
                         {'MemTotal': (131072, 'bytes'), 'HugePages_Free': (3, 'pages')})

    def test_mount_identity_and_remote_exclusion(self) -> None:
        """Keep mount IDs, refuse stale identities and never probe remote capacity implicitly."""
        parsed = mount_rows('7 1 8:1 / /path\\040name rw - nfs host:/path rw')
        self.assertEqual(parsed, [('7', '8:1', '/path name', 'nfs', 'host:/path')])
        with patch('performance.mount_capacity') as measure:
            rows = mount_metrics(parsed[0], Path('/proc'), Budget())
            measure.assert_not_called()
            self.assertIsNone(rows[1]['value'])
        with self.assertRaises(OSError):
            mount_capacity('/', '99999999999', Path('/proc'), Budget())
        # The real root mount identity can be read without probing any remote path.
        mounts = mount_rows(Path('/proc/self/mountinfo').read_text())
        root = next(row for row in mounts if row[2] == '/')
        self.assertGreaterEqual(mount_capacity('/', root[0], Path('/proc'), Budget()).f_blocks, 0)

    def test_storage_topology(self) -> None:
        """Expose RAID degradation and device-mapper relationships from isolated sysfs."""
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / 'proc/self').mkdir(parents=True)
            (root / 'proc/self/mountinfo').write_text('')
            block = root / 'sys/class/block/md0'
            (block / 'md').mkdir(parents=True)
            (block / 'md/degraded').write_text('1\n')
            (block / 'slaves/sda').mkdir(parents=True)
            (block / 'holders/dm-0').mkdir(parents=True)
            rows = storage_metrics(root / 'proc', root / 'sys', Budget())
            observed = {(row['metric'], row['value']) for row in rows}
            self.assertTrue({('md/degraded', '1'), ('slaves', 'sda'), ('holders', 'dm-0')}
                            <= observed)

    def test_optional_nvidia_compute(self) -> None:
        """Decode only available health and partition fields; reject entity declarations."""
        xml = '''<!DOCTYPE nvidia_smi_log SYSTEM "nvsmi_device_v12.dtd">
<nvidia_smi_log><gpu id="0000:01:00.0"><uuid>GPU-a</uuid>
<ecc_errors><volatile><dram_correctable>0</dram_correctable>
<dram_uncorrectable>N/A</dram_uncorrectable></volatile></ecc_errors>
<mig_mode><current_mig>Enabled</current_mig></mig_mode>
<gpu_recovery_action>None</gpu_recovery_action></gpu></nvidia_smi_log>'''
        rows = parse_nvidia_xml(xml)
        values = {row['metric']: row['value'] for row in rows}
        self.assertEqual(values['Volatile DRAM correctable errors'], '0')
        self.assertNotIn('Volatile DRAM uncorrectable errors', values)
        self.assertEqual(values['MIG mode'], 'Enabled')
        self.assertEqual(parse_nvidia_xml('<!ENTITY a "bad">'), [])
        listing = parse_mig_listing('GPU 0: A100 (UUID: GPU-a)\n'
                                    '  MIG 1g.5gb Device 0: (UUID: MIG-b)\n')
        self.assertEqual(listing[0]['resource'], 'nvidia:MIG-b')
        self.assertEqual(listing[0]['detail'], 'Parent GPU-a')

    def test_shared_protocol_and_cli(self) -> None:
        """Exercise the real helper and headless dispatch without a GTK dependency."""
        spec = importlib.util.spec_from_file_location('commands', ROOT / 'src/cli/commands.py')
        commands = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(commands)
        helper = ROOT / 'src/system/system_main.py'
        result = commands.collect(['numa', '--search=Commit', '--limit', '10'], 'numa', helper)
        self.assertEqual(result['schema_version'], 1)
        self.assertTrue(any(row['metric'] == 'Committed_AS' for row in result['rows']))
        with patch.object(commands, 'SYSTEM_BACKEND', helper), \
                patch.object(commands, 'render') as render:
            commands.execute(commands.parser().parse_args(['connections', '--listening',
                                                          '--limit', '2', '--format', 'json']))
            result, output_format = render.call_args.args
            self.assertEqual(output_format, 'json')
            self.assertLessEqual(len(result['rows']), 2)
        with self.assertRaises(SystemExit):
            parser().parse_args(['connections', '--limit', '20001'])


if __name__ == '__main__':
    unittest.main()
