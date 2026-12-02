"""Verify explicit administration, shared helper routing and personal history reporting."""

import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('cli', 'system', 'history')]
import commands
from observations import Budget
import runtime_inventory as runtime
from terminal_monitor import VIEWS, management_request, target_arguments


class HeadlessAdministrationTests(unittest.TestCase):
    """Exercise the public command surface without changing real sessions or workloads."""

    def test_confirmed_routes(self) -> None:
        """Require explicit confirmation and forward observed identity tokens unchanged."""
        with patch.object(commands, 'collect_admin', return_value={}) as collect, \
                patch.object(commands, 'render'):
            commands.execute(commands.parser().parse_args([
                'session-control', 'session:2', 'token', 'lock', '--yes']))
            self.assertEqual(collect.call_args.args[0],
                             ['session-control', 'session:2', 'token', 'lock', '--yes'])
            commands.execute(commands.parser().parse_args([
                'startup-control', 'add', '--name', 'Example', '--command-line',
                '/usr/bin/true', '--yes']))
            self.assertEqual(collect.call_args.args[0], ['startup-control', '', '', 'add',
                                                        'Example', '/usr/bin/true', '--yes'])
            with self.assertRaises(ValueError):
                commands.execute(commands.parser().parse_args([
                    'startup-control', 'remove', '--target', 'example.desktop', '--yes']))
            with self.assertRaises(ValueError):
                commands.execute(commands.parser().parse_args([
                    'app-history-control', 'retention', '--yes']))
            with self.assertRaises(SystemExit):
                commands.parser().parse_args(['session-control', 'session:2', 'token', 'lock'])

    def test_soft_limit(self) -> None:
        """Modify only the test-owned child's soft limit; reject stale process lifetimes."""
        with subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']) as child:
            try:
                ticks = Path(f'/proc/{child.pid}/stat').read_text().rsplit(')', 1)[1].split()[19]
                soft, hard = resource.prlimit(child.pid, resource.RLIMIT_NOFILE)
                value = min(soft, 64) if soft != resource.RLIM_INFINITY else 64
                original = commands.collect

                def local(arguments, kind, backend, **kwargs):
                    """Bind the installed helper route to the same source helper for this fixture."""
                    arguments = [str(ROOT / 'src/diagnostics/diagnostics_main.py'), *arguments[1:]]
                    return original(arguments, kind, backend, **kwargs)

                with patch.object(commands, 'collect', side_effect=local):
                    args = ['resource-limit', str(child.pid), ticks, 'nofile', str(value), '--yes']
                    result = commands.collect_admin(args, 'resource-limit')
                    self.assertEqual(result['kind'], 'resource-limit')
                    self.assertEqual(resource.prlimit(child.pid, resource.RLIMIT_NOFILE), (value, hard))
                    args[2] = str(int(ticks) + 1)
                    with self.assertRaises(ValueError):
                        commands.collect_admin(args, 'resource-limit')
                    self.assertEqual(resource.prlimit(child.pid, resource.RLIMIT_NOFILE), (value, hard))
            finally:
                child.terminate()

    def test_history_json(self) -> None:
        """Query and configure an isolated personal database through the actual helper."""
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {'XDG_STATE_HOME': directory}):
            helper = str(ROOT / 'src/history/history_main.py')
            result = commands.collect([helper, 'report-json', '7'], 'app-history', Path(sys.executable))
            self.assertEqual(result['period_days'], 7)
            self.assertEqual(result['rows'], [])
            result = commands.collect([helper, 'control-json', 'retention', '--days', '30', '--yes'],
                                      'app-history-control', Path(sys.executable))
            self.assertEqual(result['rows'][0]['action'], 'retention')
            result = commands.collect([helper, 'report-json', '7'], 'app-history', Path(sys.executable))
            self.assertEqual(result['retention_days'], 30)

    def test_health_save(self) -> None:
        """Use the existing validator, reject oversized inputs and preserve invalid saves."""
        with tempfile.TemporaryDirectory() as directory, \
                patch.dict(os.environ, {'XDG_CONFIG_HOME': directory}), \
                patch.object(commands, 'SYSTEM_BACKEND', ROOT / 'src/system/system_main.py'), \
                patch.object(commands, 'render'):
            path = Path(directory) / 'rules.json'
            path.write_text('{"rules": []}')
            args = commands.parser().parse_args(['health-config-save', str(path), '--yes'])
            commands.execute(args)
            saved = Path(directory) / 'majoris-processes/alerts.json'
            self.assertEqual(json.loads(saved.read_text())['rules'], [])
            path.write_text('{"rules": "invalid"}')
            with self.assertRaises(ValueError):
                commands.execute(args)
            self.assertEqual(json.loads(saved.read_text())['rules'], [])
            path.write_bytes(b' ' * 65537)
            with self.assertRaises(ValueError):
                commands.execute(args)

    def test_terminal_actions(self) -> None:
        """Stage selected login, resource, startup and persistent workload requests."""
        session = {'target': 'session:2', 'identity': 'token'}
        self.assertEqual(management_request(3, session, 'terminate')[0],
                         ['session-control', 'session:2', 'token', 'terminate', '--yes'])
        with self.assertRaises(ValueError):
            management_request(3, {'target': 'uid:1000'}, 'terminate-user')
        process = {'pid': 22, 'start_time_ticks': '90'}
        self.assertEqual(management_request(0, process, 'limit nofile 64')[1], 'resource-limit')
        workload = {'path': '/example.service', 'unit': 'example.service', 'identity': 'token'}
        self.assertIn('--persistent', management_request(4, workload, 'set-persistent CPUWeight 100')[0])
        startup = {'target': 'example.desktop', 'identity': 'token', 'source': 'xdg', 'user_local': True}
        self.assertEqual(management_request(17, startup, 'edit "Example app" "/usr/bin/true"')[0][-3:],
                         ['Example app', '/usr/bin/true', '--yes'])
        self.assertEqual(VIEWS[16][2], 'app-history')
        self.assertEqual(VIEWS[18][2], 'health-config')
        self.assertEqual(target_arguments('app-history', 'days 30'), ['30'])
        self.assertEqual(management_request(18, {'resource': 'personal'},
                                           'save /tmp/rules.json')[0],
                         ['health-config-save', '/tmp/rules.json', '--yes'])
        with self.assertRaises(ValueError):
            management_request(18, {'resource': 'personal'}, 'save -')

    def test_containerd_stop(self) -> None:
        """Request only SIGTERM for a verified running task, never force or recreate it."""
        values = {'target': 'demo/task', 'state': 'RUNNING', 'pid': 12,
                  'start_time_ticks': '99', 'cgroup': '/scope'}
        token = runtime.identity('containerd', values)
        with patch.object(runtime, 'inspect', return_value=values), \
                patch.object(runtime, 'invoke', return_value='') as invoke:
            result = runtime.control('containerd', 'demo/task', token, 'stop', Budget())
            self.assertEqual(invoke.call_args.args[0][-7:],
                             ['--namespace', 'demo', 'tasks', 'kill', '--signal', 'SIGTERM', 'task'])
            self.assertIn('no forced stop', result['detail'])
            with self.assertRaises(ValueError):
                runtime.control('containerd', 'demo/task', 'stale', 'stop', Budget())
            with self.assertRaises(ValueError):
                runtime.control('containerd', 'demo/task', token, 'restart', Budget())


if __name__ == '__main__':
    unittest.main()
