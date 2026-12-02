#!/usr/bin/python3
"""Run the per-user collector and its bounded, versioned GUI command interface."""

import argparse
import csv
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import quote

from sampling import aggregate, sample, unit_usage
from pid_network import read_snapshot
from scope_accounting import collect_scopes, MAX_UNITS
from store import (PERIOD_CHOICES, RETENTION_CHOICES, configuration, connect, device_report,
                   private_directory, report, reset, set_retention, state_directory,
                   unit_report, write_interval)

UNIT = "majoris-processes-history.service"
INTERVAL_SECONDS = 5
CSV_HEADER = ("Application ID", "Name", "Observed CPU seconds", "Observed runtime seconds",
              "Average observed RSS bytes", "Peak observed RSS bytes", "Read bytes (observed)",
              "Write bytes (observed)", "Network received (observed app units)",
              "Network sent (observed app units)", "GPU engine seconds (observed)",
              "Estimated CPU package joules", "Last observed UTC epoch seconds",
              "Observed socket payload received", "Observed socket payload sent",
              "Estimated NVIDIA active-engine seconds")


def collector(directory: Path) -> int:
    """Sample while the user service is active, with one writer and clean shutdown."""
    private_directory(directory)
    descriptor = os.open(directory / "collector.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW,
                         0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        stopped = threading.Event()
        for signum in (signal.SIGTERM, signal.SIGINT):
            signal.signal(signum, lambda *_: stopped.set())
        with connect(directory) as db:
            generation = configuration(db)[1]
            cursor = 0
            previous = sample(after_pid=cursor)
            warned = False
            while not stopped.wait(INTERVAL_SECONDS):
                current = sample(after_pid=cursor,
                                 previous_units={scope.unit for scope in previous.scopes.values()})
                if current.coverage_limited and not warned:
                    print('App History process inventory is paged; accounting is partial.',
                          file=sys.stderr, flush=True)
                warned = current.coverage_limited
                if not write_interval(db, generation, current.wall, aggregate(previous, current),
                                      current.batteries, current.startups,
                                      unit_usage(previous, current)):
                    generation = configuration(db)[1]
                    # Rebaseline after observing the reset; no pre-reset interval survives.
                    cursor = 0
                    previous = sample(after_pid=cursor)
                elif current.coverage_limited:
                    # Two samples of the same page establish deltas; never bridge pages.
                    cursor = current.next_pid
                    previous = sample(after_pid=cursor)
                else:
                    previous = current
        return 0
    finally:
        os.close(descriptor)


def systemctl(*arguments: str) -> subprocess.CompletedProcess:
    """Use a fixed unit and argument vector with a bounded current-user bus request."""
    return subprocess.run(["/usr/bin/systemctl", "--user", "--no-pager", "--no-ask-password",
                           *arguments, UNIT], capture_output=True, text=True,
                          errors="replace", timeout=15, check=False)


def service_state() -> str:
    """Report manager state without treating an unavailable bus as disabled."""
    try:
        result = systemctl("show", "--property=LoadState,ActiveState,UnitFileState")
        if result.returncode == 0:
            values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
            return "/".join(values.get(key, "unknown") for key in
                            ("LoadState", "ActiveState", "UnitFileState"))
    except (OSError, subprocess.TimeoutExpired):
        pass
    return "manager unavailable"


def change_service(enabled: bool) -> None:
    """Apply explicit collection opt-in or opt-out using the systemd user manager."""
    result = systemctl("enable" if enabled else "disable", "--now")
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:2048] or "User service operation failed")


def wire_report(result: tuple, state: str) -> None:
    """Emit an escaped TSV protocol; null metrics use a single dash."""
    retention, last, truncated, rows = result
    print("\t".join(("history-v4", str(retention), str(last), str(int(truncated)),
                     quote(state, safe=""))))
    for row in rows:
        strings = [quote(value, safe="") for value in row[:2]]
        strings.extend("-" if value is None else str(value) for value in row[2:])
        print("\t".join(strings))


def json_report(result: tuple, state: str, days: int) -> None:
    """Expose the same bounded personal report with explicit metric provenance."""
    retention, last, truncated, rows = result
    fields = ('application_id', 'name', 'cpu_seconds', 'runtime_seconds',
              'average_rss_bytes', 'peak_rss_bytes', 'read_bytes', 'write_bytes',
              'gpu_engine_seconds', 'estimated_cpu_package_joules', 'last_seen',
              'unit_ip_received_bytes', 'unit_ip_sent_bytes', 'payload_received_bytes',
              'payload_sent_bytes', 'estimated_nvml_engine_seconds')
    print(json.dumps({
        'schema_version': 1, 'kind': 'app-history',
        'observed_realtime_us': time.time_ns() // 1000,
        'monotonic_us': time.monotonic_ns() // 1000,
        'warning': ('Personal sampled usage; RSS may include shared pages; '
                    'unit IP and socket payload are separate observations. '
                    'Energy and NVIDIA engine time are estimates.' +
                    (' Report row limit reached.' if truncated else '')),
        'retention_days': retention, 'period_days': days,
        'last_observed': last, 'collection_state': state, 'truncated': truncated,
        'rows': [dict(zip(fields, row)) for row in rows],
    }, ensure_ascii=True, allow_nan=False))


def unit_json_report(result: tuple, days: int) -> None:
    """Emit independent unit counters without changing the existing history wire schema."""
    retention, last, truncated, rows = result
    fields = ('unit', 'observed_application_id', 'observed_interval_seconds',
              'cpu_seconds', 'read_bytes', 'write_bytes', 'unit_ip_received_bytes',
              'unit_ip_sent_bytes')
    print(json.dumps({'schema_version': 1, 'kind': 'app-history',
        'observed_realtime_us': time.time_ns() // 1000,
        'monotonic_us': time.monotonic_ns() // 1000,
        'warning': ('Independent same-invocation systemd unit counters include short-lived '
                    'children where accounting is enabled. Never add to sampled App History. '
                    'Application identity may be unavailable; intervals are partial.' +
                    (' Report row limit reached.' if truncated else '')),
        'accounting_basis': 'systemd-unit', 'retention_days': retention,
        'period_days': days, 'last_observed': last, 'truncated': truncated,
        'rows': [dict(zip(fields, row)) for row in rows]}, ensure_ascii=True, allow_nan=False))


def unit_text_report(result: tuple) -> None:
    """Render a bounded human-readable unit report for the graphical history page."""
    _, _, truncated, rows = result
    print('Independent systemd application-unit counters, not additive to sampled App History.')
    print('Only same-invocation intervals are retained; child tasks may have exited unseen.\n')
    for unit, app, seconds, cpu, read, write, received, sent in rows:
        print(f'{unit} | observed application: {app or "Unavailable"}')
        print(f'  Observed intervals: {seconds:.1f} s | CPU: '
              f'{cpu if cpu is not None else "Unavailable"} s')
        for label, value in (('Read', read), ('Write', write), ('IP received', received),
                             ('IP sent', sent)):
            print(f'  {label}: {value if value is not None else "Unavailable"} B')
        print()
    if not rows:
        print('No retained application-unit observations.')
    if truncated:
        print('Report limited; choose a shorter period.')


def history_control_result(action: str) -> None:
    """Report an explicit history configuration operation in the common JSON envelope."""
    print(json.dumps({'schema_version': 1, 'kind': 'app-history-control',
                      'observed_realtime_us': time.time_ns() // 1000,
                      'monotonic_us': time.monotonic_ns() // 1000,
                      'warning': 'Refresh personal history to verify collection state.',
                      'rows': [{'action': action, 'status': 'request completed'}]}))


def safe_csv_text(value: str) -> str:
    """Neutralize formula-like spreadsheet cells without modifying the stored name."""
    return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value


def export_report(result: tuple) -> None:
    """Export the complete selected period or fail instead of silently truncating."""
    _, _, truncated, rows = result
    if truncated:
        raise ValueError("Report exceeds the export row limit; choose a shorter period")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(CSV_HEADER)
    for row in rows:
        writer.writerow([safe_csv_text(value) for value in row[:2]] + list(row[2:8])
                        + list(row[11:13]) + list(row[8:11]) + list(row[13:16]))


def device_text(result: tuple) -> None:
    """Present retained observations with clear units, source and coverage limits."""
    battery, startup, truncated = result
    print("Battery observations (UTC, latest observation per five-minute bucket)")
    print("Positive watts: charging; negative watts: discharging; —: unavailable.")
    for observed, name, status, charge, energy, power in battery:
        stamp = datetime.fromtimestamp(observed, timezone.utc).isoformat(timespec="seconds")
        print(f"{stamp} | {name} | {status} | charge {charge if charge is not None else '—'}%"
              f" | energy {energy if energy is not None else '—'} Wh"
              f" | power {power if power is not None else '—'} W")
    if not battery:
        print("No retained battery observations.")
    print("\nStartup observations (UTC, within 120 seconds of a graphical login)")
    print("Unit login-window counters, marked launches or inferred literal-command candidates; not readiness.")
    for observed, unit, source, cpu, read, write, *_, provenance in startup:
        stamp = datetime.fromtimestamp(observed, timezone.utc).isoformat(timespec="seconds")
        print(f"{stamp} | {unit} | CPU {cpu / 1e9 if cpu is not None else '—'} s"
              f" | read {read if read is not None else '—'} B"
              f" | write {write if write is not None else '—'} B | {source} | {provenance}")
    if not startup:
        print("No retained qualified startup observations.")
    if truncated:
        print("Report limited; choose a shorter period.")


def main(argv: list[str]) -> int:
    """Validate commands, dispatch one operation and report failures at the boundary."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("collect", "reset", "enable", "disable", "pid-network"):
        commands.add_parser(name)
    for name in ("report", "export", "devices", "startup-report", "battery-series"):
        commands.add_parser(name).add_argument("days", type=int, choices=PERIOD_CHOICES)
    commands.add_parser("report-json").add_argument("days", type=int, choices=PERIOD_CHOICES)
    for name in ("unit-report-json", "unit-report-text"):
        commands.add_parser(name).add_argument("days", type=int, choices=PERIOD_CHOICES)
    control = commands.add_parser("control-json")
    control.add_argument("action", choices=("enable", "disable", "reset", "retention"))
    control.add_argument("--days", type=int, choices=RETENTION_CHOICES)
    control.add_argument("--yes", required=True, action="store_true")
    commands.add_parser("scopes").add_argument("units", nargs="+")
    commands.add_parser("retention").add_argument("days", type=int, choices=RETENTION_CHOICES)
    options = parser.parse_args(argv)
    os.umask(0o077)
    directory = state_directory()
    try:
        if options.command == "pid-network":
            payload = read_snapshot()
            if payload is not None:
                print(f"payload-v1\t{payload.generation}\t{payload.time_us}")
                for (pid, start), (received, sent) in payload.rows.items():
                    print(f"{pid}\t{start}\t{received}\t{sent}")
            return 0
        if options.command == "scopes":
            if len(options.units) > MAX_UNITS:
                raise ValueError("Too many requested units")
            for scope in collect_scopes(set(options.units)).values():
                print("\t".join((quote(scope.path, safe=""), scope.invocation,
                                "-" if scope.received is None else str(scope.received),
                                "-" if scope.sent is None else str(scope.sent))))
            return 0
        if options.command == "control-json":
            if (options.action == "retention") != (options.days is not None):
                raise ValueError("Supply retention days only for a retention change")
            if options.action in ("enable", "disable"):
                change_service(options.action == "enable")
            else:
                with connect(directory) as db:
                    if options.action == "reset":
                        reset(db)
                    else:
                        set_retention(db, options.days, int(time.time()))
            history_control_result(options.action)
            return 0
        if options.command == "collect":
            return collector(directory)
        if options.command in ("enable", "disable"):
            change_service(options.command == "enable")
            return 0
        with connect(directory) as db:
            if options.command == "reset":
                reset(db)
            elif options.command == "retention":
                set_retention(db, options.days, int(time.time()))
            elif options.command == "report":
                wire_report(report(db, options.days), service_state())
            elif options.command == "report-json":
                json_report(report(db, options.days), service_state(), options.days)
            elif options.command == "unit-report-json":
                unit_json_report(unit_report(db, options.days), options.days)
            elif options.command == "unit-report-text":
                unit_text_report(unit_report(db, options.days))
            elif options.command == "export":
                export_report(report(db, options.days))
            elif options.command == "devices":
                device_text(device_report(db, options.days))
            elif options.command == "battery-series":
                battery, _, truncated = device_report(db, options.days)
                print("battery-v1\t" + str(int(truncated)))
                for observed, name, status, charge, energy, power in reversed(battery):
                    print("\t".join((str(observed), quote(name, safe=""),
                                      "-" if charge is None else str(charge),
                                      "-" if power is None else str(power))))
            elif options.command == "startup-report":
                _, startup, _ = device_report(db, options.days)
                for observed, unit, source, cpu, read, write, _, _, _, duration, provenance in startup:
                    print("\t".join((quote(unit, safe=""), quote(source, safe=""),
                                    str(observed), "-" if cpu is None else str(cpu),
                                    "-" if read is None or write is None else str(read + write),
                                    "-" if duration is None else str(duration), provenance)))
        return 0
    except (OSError, sqlite3.Error, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"Processes history: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
