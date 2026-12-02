"""Bounded system health reports; raw journal messages are never retained or exported."""

import json
import os
from pathlib import Path
import signal
import subprocess
import tempfile
import time

from observations import Budget, entries, metric, unsigned
from performance import memory_values, protocol_snapshot, storage_metrics

JOURNAL_LIMIT = 2 * 1024 * 1024


def tool_output(argv: list[str]) -> str:
    """Run a fixed read-only command with bounded output, timeout and child cleanup."""
    with tempfile.TemporaryFile() as output:
        with subprocess.Popen(argv, stdout=output, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, start_new_session=True) as child:
            deadline = time.monotonic() + 3
            try:
                while child.poll() is None:
                    if time.monotonic() >= deadline or os.fstat(output.fileno()).st_size > JOURNAL_LIMIT:
                        raise ValueError('Diagnostic tool exceeded its budget')
                    time.sleep(0.05)
                if child.returncode or os.fstat(output.fileno()).st_size > JOURNAL_LIMIT:
                    raise ValueError('Diagnostic tool failed or exceeded its output budget')
                output.seek(0)
                return output.read(JOURNAL_LIMIT).decode('utf-8', errors='replace')
            finally:
                if child.poll() is None:
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    child.wait()


def journal_summary(text: str) -> list[dict]:
    """Classify visible warning records without exposing potentially sensitive log text."""
    counts = {'Visible warning records': 0, 'OOM-related records': 0,
              'Storage error records': 0, 'Hardware error records': 0}
    for line in text.splitlines()[:200]:
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                continue
        except ValueError:
            continue
        counts['Visible warning records'] += 1
        message = record.get('MESSAGE', '')
        if not isinstance(message, str):
            continue
        lowered = message.casefold()
        if any(word in lowered for word in ('out of memory', 'oom-kill', 'oom killer',
                                             'killed process', 'oom_kill')):
            counts['OOM-related records'] += 1
        if any(word in lowered for word in ('i/o error', 'buffer i/o', 'filesystem error',
                                             'blk_update_request')):
            counts['Storage error records'] += 1
        if any(word in lowered for word in ('hardware error', 'machine check', 'edac', 'aer:')):
            counts['Hardware error records'] += 1
    return [metric('kernel journal', name, count, 'records',
                   'Heuristic counts among up to 200 visible current-boot warning records; '
                   'not a complete incident count') for name, count in counts.items()]


def report(proc: Path, sysfs: Path, budget: Budget, journal: bool = False) -> list[dict]:
    """Collect resource saturation, failed units and optionally classified kernel events."""
    rows = []
    for filename, label in (('sys/kernel/osrelease', 'Kernel release'), ('uptime', 'Uptime record'),
                            ('loadavg', 'Load and runnable tasks')):
        text = budget.read(proc / filename, 4096)
        rows.append(metric('host', label, text.strip() if text else None))
    for key, (value, unit) in memory_values(budget.read(proc / 'meminfo') or '').items():
        if key in ('MemTotal', 'MemAvailable', 'SwapTotal', 'SwapFree', 'Committed_AS',
                   'CommitLimit', 'HugePages_Total', 'HugePages_Free'):
            rows.append(metric('memory', key, value, unit))
    for kind in ('cpu', 'memory', 'io'):
        text = budget.read(proc / 'pressure' / kind, 4096)
        rows.append(metric('pressure:'+kind, 'Pressure', text.strip() if text else None))
    for filename, label in (('sys/kernel/pid_max', 'PID limit'),
                            ('sys/kernel/threads-max', 'Thread limit'),
                            ('sys/fs/file-max', 'File handle limit')):
        rows.append(metric('capacity', label, budget.number(proc / filename), 'count'))
    file_nr = (budget.read(proc / 'sys/fs/file-nr', 4096) or '').split()
    rows.append(metric('capacity', 'Allocated file handles',
                       unsigned(file_nr[0]) if file_nr else None, 'count'))
    for line in (budget.read(proc / 'vmstat') or '').splitlines():
        fields = line.split()
        if len(fields) == 2 and fields[0] in ('oom_kill', 'pgmajfault', 'pswpin', 'pswpout'):
            rows.append(metric('vmstat', fields[0], unsigned(fields[1]), 'counter',
                               'Since boot, not an event log'))
    for key, value in protocol_snapshot(proc, budget).items():
        if key.startswith('Sockets.') or key in ('Tcp.RetransSegs', 'TcpExt.ListenDrops',
                                                  'TcpExt.ListenOverflows', 'Udp.InErrors'):
            rows.append(metric('network', key, value, 'count', 'Current network namespace'))
    for item in storage_metrics(proc, sysfs, budget):
        if item['metric'] in ('Inodes used', 'Capacity', 'Available', 'md/degraded',
                              'md/array_state', 'device/state'):
            rows.append(item)
    for controller in entries(sysfs / 'devices/system/edac/mc', budget, 128):
        if not controller.name.startswith('mc'):
            continue
        for name in ('ce_count', 'ue_count'):
            rows.append(metric('EDAC:'+controller.name, name, budget.number(controller/name),
                               'counter', 'Controller counter; may reset'))
    if budget.available():
        try:
            text = tool_output(['/usr/bin/systemctl', 'list-units', '--failed', '--no-legend',
                                '--plain', '--no-pager', '--full', '--type=service'])
            for line in text.splitlines()[:256]:
                name = line.split()[0] if line.split() else ''
                if name.endswith('.service'):
                    rows.append(metric('services', 'Failed unit', name, detail='Observed now'))
            if not text.strip():
                rows.append(metric('services', 'Failed units', 0, 'count'))
        except (OSError, ValueError):
            budget.warnings.add('Systemd failure inventory unavailable')
    if journal and budget.available():
        try:
            text = tool_output(['/usr/bin/journalctl', '-k', '-b', '-p', 'warning', '-n',
                                '200', '--no-pager', '-o', 'json', '--output-fields=MESSAGE'])
            if text.strip():
                rows.extend(journal_summary(text))
            else:
                budget.warnings.add('No visible kernel warning records; access may be restricted')
        except (OSError, ValueError):
            budget.warnings.add('Kernel journal unavailable or permission denied')
    return rows


def boot_report(budget: Budget) -> list[dict]:
    """Return visible systemd boot timing and bounded unit activation observations."""
    from runtime_commands import invoke
    from service_admin import valid_unit

    rows = []
    summary = invoke(['/usr/bin/systemd-analyze', 'time'], budget)
    if summary:
        rows.append(metric('boot', 'Startup timing', summary.strip()[:2048], '',
                           'Systemd reported boot timing; firmware may be unavailable'))
    blame = invoke(['/usr/bin/systemd-analyze', 'blame', '--no-pager'], budget)
    for line in (blame or '').splitlines()[:256]:
        fields = line.strip().rsplit(None, 1)
        if len(fields) == 2 and valid_unit(fields[1]):
            rows.append(metric(fields[1], 'Activation duration', fields[0], '',
                               'Systemd blame; units can activate in parallel'))
    if not rows:
        budget.warnings.add('Boot timing unavailable; systemd boot may be incomplete')
    return rows
