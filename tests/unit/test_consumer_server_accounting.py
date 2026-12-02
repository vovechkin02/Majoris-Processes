"""Verify bounded attribution, independent accounting and historical coverage."""

from dataclasses import replace
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('history', 'system', 'cli')]
from application_identity import installed_desktop_id, launcher_desktop_id
from advanced_accounting import proportional_memory
from direct_startup import collect_direct
from health import collection_settings
from history_monitor import collect_cycle, perf_history_rows, workload_ip_history_rows
from observations import Budget
from sampling import ProcessObservation, Snapshot, unit_usage
from scope_accounting import ScopeObservation
from store import connect, configuration, reset, unit_report, write_interval
from system_history import TIERS, connection, query, record
import commands

UID = os.getuid()
BOOT = '12345678-1234-1234-1234-123456789abc'
UNIT = 'app-gnome-org.example.App-42.scope'
CGROUP = f'/user.slice/user-{UID}.slice/user@{UID}.service/app.slice/{UNIT}'


class AccountingCompletionTests(unittest.TestCase):
    """Exercise attribution and retention against isolated files and simulated providers."""

    def test_desktop_grouping(self) -> None:
        """Match effective desktop IDs, validate launcher PID and retain unmatched PSS."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            apps = root / 'applications'
            apps.mkdir()
            entry = apps / 'org.example.App.desktop'
            entry.write_text('[Desktop Entry]\nType=Application\nExec=/bin/true\n')
            proc = root / 'proc'
            proc.mkdir()
            for pid in (42, 43, 44):
                directory = proc / str(pid)
                directory.mkdir()
                (directory / 'status').write_text('Uid: ' + ' '.join([str(UID)] * 4))
                (directory / 'stat').write_text(f'{pid} (fixture) S ' + '0 ' * 18 + '99')
                (directory / 'cgroup').write_text('0::' + (CGROUP if pid == 42 else '/user.slice'))
                (directory / 'smaps_rollup').write_text('Pss: 10 kB\n')
                (directory / 'environ').write_bytes(
                    f'GIO_LAUNCHED_DESKTOP_FILE={entry}\0GIO_LAUNCHED_DESKTOP_FILE_PID=43\0'
                    .encode())
            self.assertEqual(installed_desktop_id(CGROUP, UID, [apps]), entry.name)
            self.assertIsNone(launcher_desktop_id(proc / '44', 44, UID, [apps]))
            self.assertIsNone(launcher_desktop_id(proc / '43', 43, UID + 1, [apps]))
            (proc / '44' / 'status').write_text(f'Uid: {UID} {UID+1} {UID} {UID}')
            self.assertIsNone(launcher_desktop_id(proc / '44', 43, UID, [apps]))
            (proc / '44' / 'status').write_text('Uid: ' + ' '.join([str(UID)] * 4))
            with patch('advanced_accounting.application_roots', return_value=[apps]):
                rows = proportional_memory(proc, Budget(), group_by='desktop-application')
            totals = {row['resource']: row['pss_bytes'] for row in rows}
            self.assertEqual(totals, {f'desktop-application:{UID}:{entry.name}': 20480,
                                      f'desktop-application:{UID}:unattributed': 10240})
            override = root / 'override'
            override.mkdir()
            (override / entry.name).write_text('[Desktop Entry]\nType=Application\nHidden=true\n')
            self.assertIsNone(installed_desktop_id(CGROUP, UID, [override, apps]))

    def test_unmarked_startup_candidate(self) -> None:
        """Require exact literal arguments, unique eligible startup entry and current lifetime."""
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            apps = root / 'autostart'
            apps.mkdir()
            entry = apps / 'example.desktop'
            entry.write_text('[Desktop Entry]\nType=Application\nExec=/bin/true --fixture\n')
            directory = root / '42'
            directory.mkdir()
            (directory / 'stat').write_text('42 (fixture) S ' + '0 ' * 18 + '100 0')
            (directory / 'exe').symlink_to('/bin/true')
            (directory / 'status').write_text('Uid: ' + ' '.join([str(UID)] * 4))
            (directory / 'environ').write_bytes(b'OTHER=secret\0')
            (directory / 'cmdline').write_bytes(b'/bin/true\0--fixture\0')
            process = ProcessObservation(42, 100, '/bin/true', 'exe:/bin/true', 'true',
                                         20, 4096, 10, 20,
                                         cgroup=f'/user.slice/user-{UID}.slice/session-2.scope')
            args = ({42: process}, BOOT, 900000, 2000000, 2000000, 100, UID, '2', root, [apps])
            result = collect_direct(*args)
            self.assertEqual(len(result), 1)
            self.assertEqual(result[0].provenance, 'direct-executable-candidate')
            (apps / 'duplicate.desktop').write_text(entry.read_text())
            self.assertEqual(collect_direct(*args), [])
            (apps / 'duplicate.desktop').unlink()
            (directory / 'cmdline').write_bytes(b'/bin/true\0--different\0')
            self.assertEqual(collect_direct(*args), [])

    def test_unit_history(self) -> None:
        """Retain same-invocation child activity after exits without altering sampled history."""
        scope = ScopeObservation(CGROUP, 'a' * 32, UNIT, 100, 200, 1_000_000_000,
                                 1000, 2000, 100, '')
        process = ProcessObservation(42, 1, '/bin/true', 'app:org.example.App', 'Example',
                                     10, 0, None, None, cgroup=CGROUP)
        now = int(time.time())
        old = Snapshot(10, now-5, {42: process}, scopes={CGROUP: scope}, uid=UID)
        current_scope = replace(scope, cpu_ns=2_000_000_000, read=1020, received=150)
        new = Snapshot(15, now, {}, scopes={CGROUP: current_scope}, uid=UID)
        units = unit_usage(old, new)
        self.assertEqual(len(units), 1)
        self.assertEqual((units[0]['cpu_seconds'], units[0]['received_bytes']), (1, 50))
        self.assertEqual(unit_usage(old, replace(new, scopes={CGROUP:
                         replace(current_scope, invocation='b'*32)})), [])
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'XDG_STATE_HOME': folder}):
            path = Path(folder) / 'majoris-processes'
            old_umask = os.umask(0o077)
            try:
                with connect(path) as database:
                    generation = configuration(database)[1]
                    self.assertTrue(write_interval(database, generation, now, [], units=units))
                    self.assertEqual(database.execute('SELECT count(*) FROM usage').fetchone()[0], 0)
                    self.assertEqual(unit_report(database, 7)[3][0][3], 1)
                # The real helper retains the established JSON kind and a distinct basis.
                helper = ROOT / 'src/history/history_main.py'
                result = commands.collect([str(helper), 'unit-report-json', '7'],
                                          'app-history', Path(sys.executable))
                self.assertEqual(result['accounting_basis'], 'systemd-unit')
                self.assertEqual(result['rows'][0]['unit_ip_received_bytes'], 50)
                output = subprocess.check_output(
                    [sys.executable, '-B', str(helper), 'unit-report-text', '7'], text=True)
                self.assertIn(UNIT, output)
                self.assertIn('not additive to sampled App History', output)
                with connect(path) as database:
                    reset(database)
                    self.assertEqual(unit_report(database, 7)[3], [])
            finally:
                os.umask(old_umask)

    def test_weighted_buckets(self) -> None:
        """Split actual covered intervals, exclude gaps and keep sample averages intact."""
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            metric = {'resource': 'cpu', 'metric': 'Utilization', 'identity': BOOT, 'unit': '%'}
            with connection(directory, write=True) as database:
                for stamp, value in ((3610, 10), (3630, 50), (3670, 90), (3900, 5), (3910, None)):
                    record(database, [{**metric, 'value': value},
                                      {**metric, 'resource': 'network:eth0',
                                       'metric': 'Total received', 'unit': 'B',
                                       'value': stamp}], stamp,
                           f'{BOOT}:{stamp*1000000}', TIERS, '', [], 30, boot=BOOT)
            rows, _ = query(directory, 'system-history', 3600, 60, 20, time_weighted=True)
            self.assertEqual([(item['observed'], item['covered_seconds'], item['value'])
                              for item in rows], [(3660, 10, 50), (3600, 50, 34)])
            rows, _ = query(directory, 'system-history', 3600, 60, 20)
            self.assertEqual(next(item for item in rows if item['observed'] == 3600
                                  and item['resource'] == 'cpu')['value'], 30)
            rows, _ = query(directory, 'system-history', 3600, 60, 20, time_weighted=True,
                            comparison=[('cpu', 'Utilization', BOOT, '%')])
            self.assertEqual(len(rows), 2)
            with self.assertRaises(ValueError):
                query(directory, 'system-history', 0, 5, 20, time_weighted=True)

    def test_weighted_clock_rollback(self) -> None:
        """Reject realtime jumps and never count already covered wall time again."""
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)
            row = {'resource': 'memory', 'metric': 'Utilization', 'identity': BOOT,
                   'unit': '%', 'value': 10}
            with connection(directory, write=True) as database:
                for wall, mono in ((3600, 1), (3620, 21), (3610, 31), (3620, 41),
                                   (3630, 51), (3650, 52)):
                    record(database, [row], wall, f'{BOOT}:{mono*1000000}', TIERS,
                           '', [], 30, boot=BOOT)
            rows, _ = query(directory, 'system-history', 3600, 60, 10, time_weighted=True)
            self.assertEqual(sum(item['covered_seconds'] for item in rows), 30)

    def test_multi_uid_and_perf_history(self) -> None:
        """Rotate UIDs across committed cycles and retain only supported perf coverage."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            config = path / 'alerts.json'
            config.write_text(json.dumps({'collection': {'pss_history_uids': [1000, 1001],
                'pss_history_interval': 30, 'perf_history': True, 'perf_history_interval': 60},
                'rules': []}))
            seen = []
            now = int(time.time()) - 120

            def collect(arguments, kind, backend=None, timeout=None):
                """Provide deterministic optional observations and empty unrelated providers."""
                if kind == 'proportional-memory':
                    uid = int(arguments[arguments.index('--pss-uid') + 1])
                    seen.append(uid)
                    return {'warning': '', 'rows': [{'resource': f'uid:{uid}',
                            'observed_processes': 1, 'unavailable_processes': 0, 'pss_bytes': 1000}],
                            'coverage_incomplete': False, 'unavailable_identities': 0,
                            'next_after': None}
                if kind == 'hardware-counters':
                    seen.append('perf')
                    return {'warning': '', 'rows': [{'resource': 'host', 'metric': 'cycles',
                            'value': 500, 'unit': 'events', 'coverage_percent': 50},
                            {'resource': 'host', 'metric': 'instructions', 'value': 200,
                             'unit': 'events', 'coverage_percent': 100}]}
                return {'rows': [], 'warning': ''}

            with patch.dict(os.environ, {'XDG_STATE_HOME': str(path / 'state')}), \
                    patch('history_monitor.kernel_rows', return_value=[]), \
                    patch('history_monitor.link_observations', return_value=[]), \
                    contextlib.redirect_stderr(io.StringIO()):
                for offset in (0, 30, 60):
                    collect_cycle({'rows': [], 'warning': '', 'monotonic_us': offset*1000000+1,
                                   'observed_realtime_us': (now+offset)*1000000}, collect,
                                  Path('/workloads'), Path('/system'), 'personal', 30, config)
            self.assertEqual(seen, [1000, 'perf', 1001, 1000, 'perf'])
            rows, _ = query(path / 'state/majoris-processes/system-history', 'system-history',
                            now, 5, 100, 'Observed proportional memory')
            self.assertEqual({item['resource'] for item in rows}, {'uid:1000', 'uid:1001'})
            rows, _ = query(path / 'state/majoris-processes/system-history', 'system-history',
                            now, 5, 100, 'hardware:host')
            self.assertIn('cycles running coverage', {row['metric'] for row in rows})
            self.assertNotIn('cycles (one-second sample)', {row['metric'] for row in rows})
            self.assertIn('instructions (one-second sample)', {row['metric'] for row in rows})
            for invalid in ({'pss_history_uids': [1, 1]}, {'pss_history_uids': [True]},
                            {'pss_history_uid': 1, 'pss_history_uids': [2]},
                            {'perf_history': 1}, {'workload_ip_history_paths': ['/a/../x.service']}):
                with self.assertRaises(ValueError):
                    collection_settings(invalid)

    def test_workload_ip_lifetime(self) -> None:
        """Retain independent IP directions; reject resets and replacement invocation rates."""
        path = '/system.slice/example.service'
        baselines = {}
        item = {'path': path, 'identity': BOOT + ':1:2', 'unit_ip_invocation': 'a'*32,
                'unit_ip_monotonic_us': 1000000, 'unit_ip_ingress_bytes': 100,
                'unit_ip_egress_bytes': 200}
        def observe() -> dict:
            """Index each actual observation by its metric for clear assertions."""
            return {row['metric']: row['value'] for row in workload_ip_history_rows(
                {'rows': [item]}, path, BOOT, baselines, 60)}
        self.assertNotIn('Received IP rate', observe())
        item.update(unit_ip_monotonic_us=3000000, unit_ip_ingress_bytes=300,
                    unit_ip_egress_bytes=199)
        self.assertEqual(observe()['Received IP rate'], 100)
        item.update(unit_ip_monotonic_us=5000000, unit_ip_invocation='b'*32)
        self.assertNotIn('Received IP rate', observe())
        item['unit_ip_invocation'] = None
        self.assertEqual(observe(), {})
        self.assertEqual(baselines, {})

    def test_cli_routes(self) -> None:
        """Forward the additive report basis, weighting and desktop grouping options."""
        with patch.object(commands, 'collect_admin', return_value={}) as helper, \
                patch.object(commands, 'render'):
            commands.execute(commands.parser().parse_args(['app-history', '--unit-accounting']))
            self.assertEqual(helper.call_args.args[0], ['app-history', 'unit-report-json', '7'])
        with patch.object(commands, 'collect', return_value={}) as helper, \
                patch.object(commands, 'render'):
            commands.execute(commands.parser().parse_args(['system-history', '--time-weighted']))
            self.assertIn('--time-weighted', helper.call_args.args[0])
            commands.execute(commands.parser().parse_args([
                'proportional-memory', '--group-by', 'desktop-application']))
            self.assertIn('--group-by=desktop-application', helper.call_args.args[0])


if __name__ == '__main__':
    unittest.main()
