"""Verify independent history comparisons, read-only targeting and bounded health coverage."""

import contextlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('system', 'cli')]
import commands
from advanced_accounting import proportional_memory
from health import collection_settings
from history_monitor import (collect_cycle, exact_health_paths, pss_history_rows,
                             targeted_workload_health)
from observations import Budget
from system_history import TIERS, connection, query, record
import system_main
from terminal_monitor import TerminalMonitor, VIEWS, target_arguments


class FinalInterfaceTests(unittest.TestCase):
    """Exercise shared provider contracts without altering the host or privileged state."""

    def test_comparison_fairness(self) -> None:
        """Fetch exact independent series even when one dominates the inventory page."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            keys = [(name, 'Utilization', 'boot', '%') for name in ('cpu:a', 'cpu:b')]
            with connection(path, write=True) as database:
                for index in range(8):
                    rows = [{'resource': 'cpu:a', 'metric': 'Utilization', 'identity': 'boot',
                             'unit': '%', 'value': index}]
                    if index == 0:
                        rows.append({**rows[0], 'resource': 'cpu:b', 'value': 42})
                    record(database, rows, 3600+index*60, str(index), TIERS, '', [], 30)
            broad, _ = query(path, 'system-history', 0, 60, 4)
            self.assertEqual({row['resource'] for row in broad}, {'cpu:a'})
            rows, warning = query(path, 'system-history', 0, 60, 4, comparison=keys)
            self.assertEqual([row['resource'] for row in rows], ['cpu:a', 'cpu:a', 'cpu:b'])
            self.assertIn('Series 1: bucket limit reached', warning)
            self.assertEqual(rows[-1]['value'], 42)
            _, warning = query(path, 'system-history', 0, 60, 4,
                               comparison=[keys[0], ('missing', 'Utilization', 'boot', '%')])
            self.assertIn('Series 2: no retained buckets', warning)
            for invalid in ([keys[0], keys[0]], [keys[0], ('cpu:b', 'Memory', 'boot', 'B')],
                            keys * 3, [['a', 'b', 'c']]):
                with self.assertRaises(ValueError):
                    query(path, 'system-history', 0, 60, 4, comparison=invalid)
            with self.assertRaises(ValueError):
                query(path, 'system-availability', 0, 60, 4, comparison=keys)

    def test_comparison_forwarding(self) -> None:
        """Use additive arguments without changing the legacy exact-series query."""
        value = json.dumps(['cpu', 'Utilization', 'boot', '%'])
        args = commands.parser().parse_args(['system-history', '--compare-series', value])
        with patch.object(commands, 'collect', return_value={'rows': [], 'warning': ''}) as helper, \
                patch.object(commands, 'render'):
            commands.execute(args)
        self.assertIn('--compare-series=' + value, helper.call_args.args[0])
        for arguments in (['metrics', '--compare-series', value],
                          ['system-history', '--compare-series', '{}'],
                          ['system-history', '--compare-series', value, '--series-resource', 'cpu']):
            with self.assertRaises(ValueError):
                system_main.collect(system_main.parser().parse_args(arguments))

    def test_terminal_targeting(self) -> None:
        """Stage target changes, preserve exact lifetimes and invalidate obsolete observations."""
        self.assertEqual(target_arguments('hardware-counters', 'pid 42 99'),
                         ['--perf-pid=42', '--perf-start-ticks=99'])
        self.assertEqual(target_arguments('hardware-counters', 'cpu 0'), ['--perf-cpu=0'])
        self.assertEqual(target_arguments('proportional-memory', 'uid 1000 group service limit 8'),
                         ['--pss-uid=1000', '--group-by=service', '--scan-limit=8'])
        for kind, text in (('hardware-counters', 'pid 42 0'), ('hardware-counters', 'cpu -1'),
                           ('hardware-counters', 'cgroup /a/../b'),
                           ('proportional-memory', 'uid 0 uid 1'),
                           ('proportional-memory', 'limit 5000'),
                           ('proportional-memory', '--yes true')):
            with self.assertRaises(ValueError):
                target_arguments(kind, text)
        monitor = TerminalMonitor(None, commands.select_rows, commands.format_value,
                                  commands.safe_text, 5)
        monitor.view = next(index for index, view in enumerate(VIEWS)
                            if view[2] == 'proportional-memory')
        monitor.sort = 0
        monitor.accept({'rows': [], 'warning': '', 'next_after': '42',
                        'coverage_incomplete': True, 'monotonic_us': time.monotonic_ns()//1000-5000000})
        self.assertGreaterEqual(monitor.sample_age, 5)
        self.assertIn('Partial coverage', monitor.status)
        with patch('terminal_monitor.time.monotonic', return_value=monitor.observed + 15):
            self.assertTrue(monitor.cell({'age_seconds': 110}, 'stale'))
            self.assertEqual(monitor.cell({'age_seconds': 110}, 'age_seconds'), 125)
        monitor.handle(ord('n'), [], 10)
        self.assertIn('--after=42', monitor.observation_arguments())
        revision = monitor.query_revision
        monitor.handle(ord('t'), [], 10)
        for key in 'uid 1000':
            monitor.handle(ord(key), [], 10)
        monitor.handle(10, [], 10)
        self.assertEqual(monitor.query_revision, revision+1)
        self.assertEqual(monitor.observation_arguments(), ['proportional-memory', '--pss-uid=1000'])
        monitor.handle(ord('t'), [], 10)
        monitor.handle(21, [], 10)
        monitor.handle(27, [], 10)
        self.assertEqual(monitor.observation_arguments(), ['proportional-memory', '--pss-uid=1000'])

    def test_pss_coverage(self) -> None:
        """Do not retain paginated or inaccessible observations as complete UID memory totals."""
        with tempfile.TemporaryDirectory() as directory:
            proc = Path(directory)
            for pid in (1, 2):
                entry = proc / str(pid)
                entry.mkdir()
                (entry / 'status').write_text('Uid:\t1000 1000 1000 1000\n')
                (entry / 'stat').write_text(f'{pid} (test) S ' + '0 ' * 18 + '99\n')
                (entry / 'smaps_rollup').write_text('Pss: 4 kB\n')
            page = {}
            rows = proportional_memory(proc, Budget(), uid_filter=1000, page=page)
            self.assertFalse(page['coverage_incomplete'])
            metrics = pss_history_rows({'rows': rows, **page}, 1000, 'boot')
            self.assertEqual({row['metric']: row['value'] for row in metrics}
                             ['Observed proportional memory'], 8192)
            rows = proportional_memory(proc, Budget(), uid_filter=1000, scan_limit=1, page=page)
            self.assertTrue(page['coverage_incomplete'])
            self.assertEqual(page['next_after'], '1')
            self.assertNotIn('Observed proportional memory', {row['metric'] for row in
                             pss_history_rows({'rows': rows, **page}, 1000, 'boot')})
            (proc / '2' / 'smaps_rollup').unlink()
            rows = proportional_memory(proc, Budget(), uid_filter=1000, page=page)
            self.assertTrue(page['coverage_incomplete'])
            self.assertEqual(rows[0]['unavailable_processes'], 1)

    def test_health_target_budget(self) -> None:
        """Prioritize four exact targets and reject wildcard, malformed and wrong-row substitutes."""
        rules = [{'resource': 'workload:/system.slice/' + name} for name in ('a', 'b', 'c', 'd', 'e')]
        rules.extend([{'resource': 'workload:/wild*'}, {'resource': 'workload:/a/../b'}])
        paths, limited = exact_health_paths(rules)
        self.assertTrue(limited)
        self.assertEqual(len(paths), 4)
        notes = []
        with patch('history_monitor.workload_rows') as transform:
            def fixture(arguments, kind, backend, timeout):
                """Return a mismatched cgroup that must never become a target observation."""
                return {'rows': [{'path': '/wrong', 'identity': 'boot'}]}
            self.assertEqual(targeted_workload_health(rules, fixture, Path('/helper'), notes), [])
            transform.assert_not_called()
        self.assertIn('limit reached', ' '.join(notes))

    def test_health_rotation_persists_and_wraps(self) -> None:
        """Advance the committed target cursor even on unavailable targets and reopen the store."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            config = path / 'alerts.json'
            resources = ['/target/' + str(index) for index in range(11)]
            rules = [{'id': f'rule-{index}', 'resource': 'workload:' + resource,
                      'metric': 'Memory', 'above': 100, 'recover': 80, 'seconds': 0}
                     for index, resource in enumerate(resources)]
            config.write_text(json.dumps({'rules': rules}))
            pages = []
            now = int(time.time()) - 120

            def fixture(arguments, kind, backend=None, timeout=None):
                """Return one exact target except for one consistently unavailable workload."""
                if kind == 'workloads' and arguments[-1].startswith('--path='):
                    target = arguments[-1].removeprefix('--path=')
                    pages[-1].append(target)
                    if target == resources[0]:
                        raise OSError('Fixture target unavailable')
                    return {'rows': [{'path': target, 'identity': 'boot:1:2',
                                      'memory.current': 200}], 'warning': ''}
                return {'rows': [], 'warning': ''}

            with patch.dict(os.environ, {'XDG_STATE_HOME': str(path / 'state')}), \
                    patch('history_monitor.link_observations', return_value=[]), \
                    patch('history_monitor.kernel_rows', return_value=[]), \
                    contextlib.redirect_stderr(io.StringIO()):
                for offset in (0, 30, 60):
                    pages.append([])
                    collect_cycle({'rows': [], 'warning': '',
                                   'observed_realtime_us': (now+offset)*1000000,
                                   'monotonic_us': offset+1}, fixture, Path('/workload'),
                                  Path('/system'), 'personal', 30, config)
            ordered = sorted(resources)
            self.assertEqual(pages, [ordered[:4], ordered[4:8], ordered[8:]+ordered[:1]])
            self.assertEqual(set().union(*map(set, pages)), set(resources))
            state = path / 'state/majoris-processes/system-history'
            with connection(state, write=False) as database:
                self.assertEqual(database.execute(
                    "SELECT value FROM metadata WHERE key='rotation:health-workload'"
                ).fetchone()[0], ordered[0])
            # Changed or removed cursor paths still produce a valid bounded page.
            self.assertEqual(exact_health_paths(rules[:3], '/missing'),
                             (sorted(resources[:3]), False))

    def test_history_cycle_targets(self) -> None:
        """Trigger and recover off-page workload alerts and sample PSS at the configured cadence."""
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            config = path / 'alerts.json'
            config.write_text(json.dumps({'collection': {'pss_history_uid': 1000,
                'pss_history_interval': 60, 'pss_history_scan_limit': 8}, 'rules': [
                {'id': 'target', 'resource': 'workload:/target', 'metric': 'Memory',
                 'above': 100, 'recover': 80, 'seconds': 60}]}))
            now = int(time.time()) - 120
            calls = []
            offset = 0

            def fixture(arguments, kind, backend=None, timeout=None):
                """Produce consistent off-page target and deliberately incomplete later PSS samples."""
                calls.append((offset, kind, list(arguments)))
                if kind == 'workloads':
                    target = '--path=/target' in arguments
                    return {'rows': [{'path': '/target' if target else '/other',
                                      'identity': 'boot:1:2',
                                      'memory.current': 200 if offset < 90 else 20}], 'warning': ''}
                if kind == 'proportional-memory':
                    return {'rows': [{'resource': 'uid:1000', 'pss_bytes': 1000,
                                      'observed_processes': 1, 'unavailable_processes': 0}],
                            'warning': '', 'coverage_incomplete': offset != 0,
                            'unavailable_identities': 0, 'next_after': None if offset == 0 else '12'}
                return {'rows': [], 'warning': ''}

            with patch.dict(os.environ, {'XDG_STATE_HOME': str(path / 'state')}), \
                    patch('history_monitor.link_observations', return_value=[]), \
                    patch('history_monitor.kernel_rows', return_value=[]), \
                    contextlib.redirect_stderr(io.StringIO()):
                events = []
                for offset in (0, 30, 60, 90):
                    events.extend(collect_cycle({'rows': [], 'warning': '',
                        'observed_realtime_us': (now+offset)*1000000, 'monotonic_us': offset+1},
                        fixture, Path('/workload'), Path('/system'), 'personal', 30, config))
            self.assertEqual([event['state'] for event in events], ['active', 'recovered'])
            self.assertEqual([stamp for stamp, kind, _ in calls if kind == 'proportional-memory'], [0, 60])
            self.assertEqual(sum('--path=/target' in args for _, _, args in calls), 4)
            rows, _ = query(path / 'state/majoris-processes/system-history', 'system-history',
                            now, 5, 100, 'Observed proportional memory')
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]['value'], 1000)
            self.assertIsNone(collection_settings({})['pss_history_uid'])
            for settings in ({'pss_history_uid': True}, {'pss_history_interval': 0},
                             {'pss_history_scan_limit': 4097}):
                with self.assertRaises(ValueError):
                    collection_settings(settings)

    def test_template_contract(self) -> None:
        """Verify retained mode and independent comparison controls are registered in XML and source."""
        page = ET.parse(ROOT / 'data/ui/system-observation-page.ui')
        self.assertTrue({'pin_series', 'plot_pins', 'clear_pins', 'pinned_label'} <=
                        {node.get('id') for node in page.iter('object')})
        self.assertIn('Retained Completed Processes', {node.text for node in page.iter('item')})
        source = (ROOT / 'src/gtk/system/system-observation-page.vala').read_text()
        self.assertIn('argv += "--retained"', source)
        self.assertIn('argv += "--compare-series=" + value', source)


if __name__ == '__main__':
    unittest.main()
