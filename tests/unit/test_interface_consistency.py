"""Verify targeted counter contracts and terminal/desktop interface registration."""

from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'src' / name) for name in ('system', 'cli')]
import commands
from advanced_accounting import derived_perf, hardware_counters, parse_perf, perf_target
from observations import Budget
from terminal_monitor import INSPECTION_SECTIONS, TerminalMonitor, VIEWS
import system_main

COUNTERS = ('100;;cycles;1000000;100\n200;;instructions;1000000;100\n'
            '80;;cache-references;1000000;100\n20;;cache-misses;1000000;100\n')


class InterfaceConsistencyTests(unittest.TestCase):
    """Exercise target selection, missing data, terminal identity and template wiring."""

    def test_derived_counter_coverage(self) -> None:
        """Calculate ratios only for unique, fully running nonzero counter pairs."""
        rows = parse_perf(COUNTERS)
        self.assertEqual({row['metric']: row['value'] for row in derived_perf(rows)},
                         {'Instructions per cycle': 2, 'Cache miss percentage': 25})
        self.assertEqual(len(derived_perf(parse_perf(COUNTERS.replace('100;;cycles',
                                                                      '0;;cycles')))), 1)
        self.assertEqual(len(derived_perf(parse_perf(COUNTERS.replace('100\n200',
                                                                      '95\n200')))), 1)
        self.assertNotIn('cycles', {row['metric'] for row in
                                    parse_perf(COUNTERS + '99;;cycles;1000000;100\n')})
        userspace = COUNTERS.replace(';1000000;', ':u;1000000;')
        rows = parse_perf(userspace, process_scope=True)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all('user-space' in row['detail'] for row in rows))
        self.assertEqual(len(derived_perf(rows)), 2)
        self.assertEqual(parse_perf(userspace), [])
        self.assertEqual(parse_perf(userspace.replace('instructions:u', 'instructions'),
                                    process_scope=True), [])

    def test_process_target_and_revalidation(self) -> None:
        """Bind process counters to exact start ticks and discard a changed lifetime."""
        with patch('advanced_accounting.process_identity', return_value=(1000, 99)), \
                patch('advanced_accounting.PERF', Path(__file__)):
            with patch('advanced_accounting.subprocess.run', return_value=
                       subprocess.CompletedProcess([], 0, b'', COUNTERS.encode())) as run:
                rows = hardware_counters(Budget(), pid=42, ticks='99')
                self.assertEqual(len(rows), 6)
                self.assertEqual(rows[0]['resource'], 'pid:42:99')
                self.assertIn('--no-inherit', run.call_args.args[0])
            with self.assertRaises(ValueError):
                hardware_counters(Budget(), pid=42, ticks='098')
        with patch('advanced_accounting.process_identity', side_effect=[(1000, 99),
                                                                        (1000, 100)]), \
                patch('advanced_accounting.PERF', Path(__file__)), \
                patch('advanced_accounting.subprocess.run', return_value=
                      subprocess.CompletedProcess([], 0, b'', COUNTERS.encode())):
            budget = Budget()
            self.assertEqual(hardware_counters(budget, pid=42, ticks='99'), [])
            self.assertIn('changed', ' '.join(budget.warnings))

    def test_cpu_and_group_targets(self) -> None:
        """Reject conflicting targets, traversal, symlinks, and perf list expressions."""
        with tempfile.TemporaryDirectory() as directory:
            sysfs = Path(directory)
            cpu = sysfs / 'devices/system/cpu/cpu3'
            cpu.mkdir(parents=True)
            group = sysfs / 'fs/cgroup/system.slice/demo.service'
            group.mkdir(parents=True)
            (sysfs / 'fs/cgroup/cgroup.controllers').touch()
            (group.parent / 'alias.service').symlink_to(group, target_is_directory=True)
            self.assertEqual(perf_target(Path('/proc'), sysfs, Budget(), None, None, 3)[0],
                             ['-a', '-C', '3'])
            for invalid in ('/system.slice/../demo', '/system.slice/demo,host',
                            '/system.slice/alias.service', '/', '/missing'):
                with self.assertRaises(ValueError):
                    perf_target(Path('/proc'), sysfs, Budget(), None, None, None, invalid)
            with self.assertRaises(ValueError):
                perf_target(Path('/proc'), sysfs, Budget(), 42, '99', 3)
            with patch('advanced_accounting.PERF', Path(__file__)), \
                    patch('advanced_accounting.subprocess.run', return_value=
                          subprocess.CompletedProcess([], 0, b'', COUNTERS.replace(
                              ';1000000;', ';system.slice/demo.service;1000000;').encode())) as run:
                rows = hardware_counters(Budget(), sysfs=sysfs,
                                         cgroup='/system.slice/demo.service')
                arguments = run.call_args.args[0]
                self.assertEqual(arguments[arguments.index('-G') + 1],
                                 ','.join(['system.slice/demo.service'] * 4))
                self.assertEqual(rows[0]['resource'], 'workload:/system.slice/demo.service')

    def test_cgroup_counter_scope(self) -> None:
        """Require the exact scoped layout, with or without the leading path slash."""
        group = '/system.slice/demo.service'
        for name in (group, group[1:]):
            text = COUNTERS.replace(';1000000;', f';{name};1000000;')
            self.assertEqual(len(parse_perf(text, group)), 4)
            self.assertEqual(len(derived_perf(parse_perf(text, group))), 2)
            self.assertEqual(parse_perf(text), [])
        for text in (COUNTERS, COUNTERS.replace(';1000000;', ';42;1000000;'),
                     COUNTERS.replace(';1000000;', ';other.service;1000000;'),
                     COUNTERS.replace(';1000000;', f';{group};invalid;'),
                     COUNTERS.replace(';1000000;', f';{group};0;')):
            self.assertEqual(parse_perf(text, group), [])
        scoped = COUNTERS.replace(';1000000;', f';{group};1000000;')
        self.assertNotIn('cycles', {row['metric'] for row in
                                    parse_perf(scoped + COUNTERS.splitlines()[0] + '\n', group)})
        self.assertEqual(len(parse_perf(scoped.replace(';100\n', ';100.00;;\n'), group)), 4)
        self.assertEqual(parse_perf('100;;cycles;123;50;20;;\n', '/123'), [])
        self.assertEqual(len(parse_perf('100;;cycles;/123;1000000;100\n', '/123')), 1)
        self.assertNotIn('cycles', {row['metric'] for row in
                                    parse_perf(scoped + 'bad;;cycles\n', group)})

    def test_cgroup_counter_identity_requires_scope(self) -> None:
        """Do not attach a verified workload identity to unscoped or oversized output."""
        group = '/system.slice/demo.service'
        for output in (COUNTERS.encode(), COUNTERS.encode() + b' ' * 65536):
            budget = Budget()
            with patch('advanced_accounting.PERF', Path(__file__)), \
                    patch('advanced_accounting.perf_group_identity', return_value=(1, 2)), \
                    patch('advanced_accounting.subprocess.run', return_value=
                          subprocess.CompletedProcess([], 0, b'', output)):
                self.assertEqual(hardware_counters(budget, cgroup=group), [])
                self.assertTrue(budget.warnings)

    def test_cli_forwarding(self) -> None:
        """Preserve fixed option forwarding and reject targeting unrelated providers."""
        args = commands.parser().parse_args(['hardware-counters', '--perf-pid', '42',
                                             '--perf-start-ticks', '99'])
        with patch.object(commands, 'collect', return_value={'rows': [], 'warning': ''}) as collect, \
                patch.object(commands, 'render'):
            commands.execute(args)
        self.assertIn('--perf-pid=42', collect.call_args.args[0])
        self.assertIn('--perf-start-ticks=99', collect.call_args.args[0])
        with self.assertRaises(ValueError):
            system_main.collect(system_main.parser().parse_args(['storage', '--perf-cpu', '0']))

    def test_terminal_sections(self) -> None:
        """Cycle all property sections against one lifetime and clear pending reads on escape."""
        monitor = TerminalMonitor(None, commands.select_rows, commands.format_value,
                                  commands.safe_text, 5)
        monitor.accept({'rows': [{'pid': 42, 'start_time_ticks': '99'}], 'warning': ''})
        rows = monitor.visible_rows()
        monitor.handle(ord('i'), rows, 10)
        for section in INSPECTION_SECTIONS:
            self.assertEqual(monitor.details_request, ['inspect', '42', section, '99'])
            monitor.handle(ord(']'), rows, 10)
        monitor.handle(27, rows, 10)
        self.assertIsNone(monitor.details_request)
        self.assertIsNone(monitor.inspection_target)
        kinds = {item[2] for item in VIEWS}
        self.assertTrue({'system-history', 'system-availability', 'exit-accounting',
                         'proportional-memory', 'hardware-counters'} <= kinds)

    def test_desktop_template_contract(self) -> None:
        """Check XML registration and use of the existing scheduler and health save paths."""
        editor = ET.parse(ROOT / 'data/ui/health-rule-editor.ui')
        controls = {node.get('id') for node in editor.iter('object')}
        self.assertTrue({'rules', 'rule_id', 'resource', 'metric', 'mode', 'threshold',
                         'recovery', 'duration', 'stage_button', 'remove_button'} <= controls)
        self.assertIn('ui/health-rule-editor.ui',
                      (ROOT / 'data/processes.gresource.xml').read_text())
        self.assertIn('gtk/system/health-rule-editor.vala',
                      (ROOT / 'src/meson.build').read_text())
        page = ET.parse(ROOT / 'data/ui/system-observation-page.ui')
        self.assertTrue({'compare_series', 'rule_host', 'perf_scope', 'perf_target', 'perf_ticks'} <=
                        {node.get('id') for node in page.iter('object')})
        process = (ROOT / 'src/gtk/processes/process-page.vala').read_text()
        self.assertIn('Native.set_scheduler (identity.pid, identity.start_time_ticks', process)
        workloads = (ROOT / 'src/gtk/workloads/workload-page.vala').read_text()
        self.assertIn('new Gtk.TreeListModel', workloads)
        self.assertIn('new Gtk.TreeExpander', workloads)


if __name__ == '__main__':
    unittest.main()
