"""Exercise bounded continuation, verified runtime history and private cache contracts."""

import json
from pathlib import Path
import sqlite3
from contextlib import closing
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src/system'), str(ROOT / 'src/cli')]

import commands
import connections
from advanced_accounting import proportional_memory
from health import collection_settings
from observations import Budget
import runtime_history
import runtime_inventory as runtime
from system_main import collect, parser


class LargeServerCollectionTests(unittest.TestCase):
    """Exercise the new read-only contracts and mock authorized mutations."""

    def test_socket_continuation(self) -> None:
        """Page sorted sockets with an opaque cursor and no duplicate records."""
        namespace = 'net:[123]'
        rows = [{'namespace': namespace, 'protocol': 'tcp', 'local': str(index),
                 'remote': '', 'state': 'Listening', 'uid': 1000, 'inode': index,
                 'owners': None} for index in range(1, 7)]
        page = {}
        seen = []
        cursor = None
        with patch.object(connections, 'identity', return_value=(namespace, 1)), \
                patch.object(connections, 'discover', return_value=({namespace: []}, [])), \
                patch.object(connections, 'read_namespace', return_value=rows):
            for _ in range(3):
                result = connections.inventory(Path('/fixture'), Budget(), 2,
                                               after=cursor, page=page)
                seen.extend(item['inode'] for item in result)
                cursor = page['next_after']
        self.assertEqual(seen, list(range(1, 7)))
        self.assertIsNone(cursor)
        with self.assertRaises(ValueError):
            connections.socket_cursor('[1,2]')

    def test_namespace_page(self) -> None:
        """Retain a namespace cursor even when filtering the visible inventory."""
        candidates = {f'net:[{index}]': [(Path(str(index)), 1)] for index in range(1, 4)}
        page = {}
        with patch.object(connections, 'discover', return_value=(candidates, [])):
            result = connections.namespace_inventory(Path('/fixture'), Budget(), limit=2, page=page)
        self.assertEqual([row['resource'] for row in result], ['net:[1]', 'net:[2]'])
        self.assertEqual(page['next_after'], 'net:[2]')

    def test_targeted_pss(self) -> None:
        """Preserve page coverage, numeric PID order and distinct cgroup scopes."""
        with tempfile.TemporaryDirectory() as temporary:
            proc = Path(temporary)
            for pid, uid, group in ((2, 1001, '/other'), (3, 1000, '/system.slice/a.service'),
                                    (12, 1000, '/system.slice/a.service/child'),
                                    (20, 1000, '/user.slice/app-test.scope')):
                entry = proc / str(pid)
                entry.mkdir()
                (entry / 'status').write_text(f'Uid:\t{uid} {uid} {uid} {uid}\n')
                (entry / 'stat').write_text(f'{pid} (fixture) S ' + '0 ' * 18 + '99\n')
                (entry / 'cgroup').write_text('0::' + group + '\n')
                (entry / 'smaps_rollup').write_text('Pss: 4 kB\n')
            page = {}
            first = proportional_memory(proc, Budget(), uid_filter=1000,
                                        group_by='service', cgroup='/system.slice',
                                        scan_limit=1, page=page)
            self.assertEqual(first[0]['resource'], 'service:/system.slice/a.service')
            self.assertEqual(page['next_after'], '3')
            second = proportional_memory(proc, Budget(), uid_filter=1000,
                                         group_by='service', cgroup='/system.slice',
                                         scan_limit=1, after=page['next_after'], page=page)
            self.assertEqual(second[0]['pss_bytes'], 4096)
            application = proportional_memory(proc, Budget(), group_by='application')
            self.assertEqual(application[0]['resource'], 'application-scope:/user.slice/app-test.scope')
            with self.assertRaises(ValueError):
                proportional_memory(proc, Budget(), cgroup='/a/../b')

    def test_runtime_pages(self) -> None:
        """Continue beyond the old first detail subset without repeating targets."""
        targets = [f'{index:064x}' for index in range(140)]
        page = {}
        with patch.object(runtime, 'cgroup_inventory', return_value=[]), \
                patch.object(runtime, 'adapter_targets', return_value=targets), \
                patch.object(runtime, 'runtime_row', side_effect=lambda adapter, target, *_:
                                  {'runtime': adapter, 'target': target}):
            first = runtime.inventory(Path('/proc'), Path('/sys'), Budget(), True,
                                      runtime_filter='docker', limit=128, page=page)
            second = runtime.inventory(Path('/proc'), Path('/sys'), Budget(), True,
                                       runtime_filter='docker', after=page['next_after'], page=page)
        self.assertEqual([item['target'] for item in first + second], targets)
        self.assertIsNone(page['next_after'])

    def test_runtime_rates(self) -> None:
        """Retain verified execution and cgroup identities and reject counter resets."""
        item = {'runtime': 'docker', 'target': 'target', 'identity': 'verified', 'pid': 10,
                'start_time_ticks': '20', 'started': 'start', 'cgroup': '/group',
                'accounting': {'group_identity': '1:2', 'memory.current': 100,
                               'cpu.stat': 'usage_usec 2000000'}}
        with closing(sqlite3.connect(':memory:')) as database:
            database.execute('CREATE TABLE latest (resource,identity,metric,unit,value,observed)')
            first = runtime_history.runtime_series({'rows': [item]}, 'boot', database, 100)
            database.executemany('INSERT INTO latest VALUES (?,?,?,?,?,100)',
                                 [(row['resource'], row['identity'], row['metric'], row['unit'],
                                   row['value']) for row in first])
            item['accounting']['cpu.stat'] = 'usage_usec 3000000'
            second = runtime_history.runtime_series({'rows': [item]}, 'boot', database, 102)
            self.assertEqual(next(row['value'] for row in second if row['metric'].endswith('rate')), 50)
            item['accounting']['group_identity'] = '1:3'
            self.assertFalse(any(row['metric'].endswith('rate') for row in
                                 runtime_history.runtime_series({'rows': [item]}, 'boot', database, 102)))
            item['accounting']['group_identity'] = '1:2'
            item['accounting']['cpu.stat'] = 'usage_usec 1'
            self.assertFalse(any(row['metric'].endswith('rate') for row in
                                 runtime_history.runtime_series({'rows': [item]}, 'boot', database, 102)))
        self.assertFalse(collection_settings({})['runtime_history'])
        with self.assertRaises(ValueError):
            collection_settings({'runtime_limit': 9})

    def test_containerd_actions(self) -> None:
        """Require a namespaced exact task and matching state before pause/resume."""
        values = {'target': 'demo/task', 'name': 'task', 'state': 'RUNNING', 'pid': 12,
                  'start_time_ticks': '99', 'cgroup': '/scope'}
        token = runtime.identity('containerd', values)
        with patch.object(runtime, 'inspect', return_value=values), \
                patch.object(runtime, 'invoke', return_value='') as invoke:
            runtime.control('containerd', 'demo/task', token, 'pause', Budget())
            self.assertEqual(invoke.call_args.args[0][-5:], ['--namespace', 'demo', 'tasks', 'pause', 'task'])
            with self.assertRaises(ValueError):
                runtime.control('containerd', 'demo/task', token, 'resume', Budget())
            with self.assertRaises(ValueError):
                runtime.control('containerd', 'demo/task', 'stale', 'pause', Budget())
        with self.assertRaises(ValueError):
            runtime.containerd_target('demo/--all')

    def test_machine_scope(self) -> None:
        """Freeze only a verified registered scope and refuse a broader machine slice."""
        values = {'machine_unit': 'machine-demo.scope', 'pid': 12,
                  'start_time_ticks': '99', 'target': 'demo'}
        group = '/machine.slice/machine-demo.scope'
        reply = f'Id=machine-demo.scope\nControlGroup={group}\nFreezerState=running\n'
        with patch.object(runtime, 'invoke', return_value=reply) as invoke, \
                patch.object(runtime, 'proc_group', return_value=(group, '99')):
            runtime.control_machine_scope(values, 'pause', Budget())
            self.assertEqual(invoke.call_args.args[0][-3:], ['freeze', '--', 'machine-demo.scope'])
        with patch.object(runtime, 'invoke', return_value=reply.replace(group, '/machine.slice')), \
                patch.object(runtime, 'proc_group', return_value=(group, '99')):
            with self.assertRaises(ValueError):
                runtime.control_machine_scope(values, 'pause', Budget())

    def test_cli_and_cache_only(self) -> None:
        """Forward targeting and reject cache misses without starting live collection."""
        with patch.object(commands, 'collect', return_value={}) as backend, \
                patch.object(commands, 'render'):
            commands.execute(commands.parser().parse_args(['proportional-memory', '--pss-uid', '1000',
                '--group-by', 'service', '--after', '22', '--scan-limit', '8']))
            for argument in ('--pss-uid=1000', '--group-by=service', '--after=22', '--scan-limit=8'):
                self.assertIn(argument, backend.call_args.args[0])
            with patch.object(commands, 'personal_cache', side_effect=ValueError('Unavailable')):
                backend.reset_mock()
                with self.assertRaises(ValueError):
                    commands.shared_observation(['performance'], 'performance', 45, cache_only=True)
                backend.assert_not_called()
        with self.assertRaises(ValueError):
            collect(parser().parse_args(['containers', '--runtime', 'docker']))


if __name__ == '__main__':
    unittest.main()
