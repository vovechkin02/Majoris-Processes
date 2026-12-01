"""Observe explicitly enabled systemd IP accounting for current-user application units."""

from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
import subprocess

MAX_UNITS = 32
MAX_OUTPUT_BYTES = 262144
UNIT = re.compile(r"app-[A-Za-z0-9_.@\\:-]{1,240}\.(?:scope|service)")
INVOCATION = re.compile(r"[0-9a-f]{32}")
PROPERTIES = ("Id", "ControlGroup", "InvocationID", "IPAccounting", "IPIngressBytes",
              "IPEgressBytes", "CPUAccounting", "IOAccounting", "CPUUsageNSec",
              "IOReadBytes", "IOWriteBytes",
              "InactiveExitTimestampMonotonic", "SourcePath", "ActiveEnterTimestampMonotonic")


@dataclass(frozen=True)
class ScopeObservation:
    """Keep unit identity and optional cumulative counters separate from process counters."""

    path: str
    invocation: str
    unit: str
    received: int | None
    sent: int | None
    cpu_ns: int | None
    read: int | None
    write: int | None
    activation_us: int | None
    source: str
    active_enter_us: int | None = None


def unit_for_path(path: str, uid: int) -> str | None:
    """Resolve an app unit only within the current user's manager cgroup hierarchy."""
    prefix = f"/user.slice/user-{uid}.slice/user@{uid}.service/"
    if not path.startswith(prefix):
        return None
    for part in path[len(prefix):].split("/"):
        if UNIT.fullmatch(part):
            return part
    return None


def number(value: str) -> int | None:
    """Reject unknown sentinel, negative and out-of-range SQLite counters."""
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        return None
    result = int(value)
    return result if result <= 2**63 - 1 else None


def parse_scopes(output: str, units: set[str], uid: int,
                 startup_only: bool = False) -> dict[str, ScopeObservation]:
    """Decode only requested canonical units and matching invocation identities."""
    result = {}
    for block in output.split("\n\n"):
        fields = dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
        unit = fields.get("Id", "")
        path = fields.get("ControlGroup", "")
        invocation = fields.get("InvocationID", "")
        retained_startup = (startup_only and path == "" and
                            unit.endswith("@autostart.service"))
        valid_path = unit_for_path(path, uid) == unit and path.endswith("/" + unit)
        if (unit not in units or not (valid_path or retained_startup)
                or not INVOCATION.fullmatch(invocation) or invocation == "0" * 32):
            continue
        ip = valid_path and not startup_only and fields.get("IPAccounting") == "yes"
        result[path or "startup:" + unit] = ScopeObservation(
            path, invocation, unit,
            number(fields.get("IPIngressBytes", "")) if ip else None,
            number(fields.get("IPEgressBytes", "")) if ip else None,
            number(fields.get("CPUUsageNSec", "")) if fields.get("CPUAccounting") == "yes"
            else None,
            number(fields.get("IOReadBytes", "")) if fields.get("IOAccounting") == "yes"
            else None,
            number(fields.get("IOWriteBytes", "")) if fields.get("IOAccounting") == "yes"
            else None,
            number(fields.get("InactiveExitTimestampMonotonic", "")),
            fields.get("SourcePath", ""),
            number(fields.get("ActiveEnterTimestampMonotonic", "")),
        )
    return result


def cgroup_startup_counters(scope: ScopeObservation,
                            root: Path = Path("/sys/fs/cgroup")) -> ScopeObservation:
    """Fill missing generated-autostart counters from its readable cgroup-v2 files."""
    if (not scope.unit.endswith("@autostart.service") and
            not (scope.source.startswith("/") and "/autostart/" in scope.source
                 and scope.source.endswith(".desktop"))):
        return scope
    relative = Path(scope.path.lstrip("/"))
    if ".." in relative.parts or not scope.path.startswith("/"):
        return scope
    directory = root / relative
    try:
        # Cgroup paths are kernel-owned; never accept a symlink outside the mount.
        if not directory.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
            return scope
        before = directory.stat()
        values = {}
        with (directory / "cpu.stat").open("r", encoding="ascii") as stream:
            data = stream.read(4097)
        if len(data) <= 4096:
            values = dict(line.split() for line in data.splitlines() if len(line.split()) == 2)
        cpu = number(values.get("usage_usec", ""))
        if cpu is not None and cpu > (2**63 - 1) // 1000:
            cpu = None
    except (OSError, ValueError, UnicodeError):
        return scope
    read = write = None
    try:
        with (directory / "io.stat").open("r", encoding="ascii") as stream:
            data = stream.read(65537)
        if len(data) <= 65536 and data.strip():
            read = write = 0
            for line in data.splitlines():
                fields = dict(item.split("=", 1) for item in line.split()[1:] if "=" in item)
                r, w = number(fields.get("rbytes", "")), number(fields.get("wbytes", ""))
                if r is None or w is None:
                    read = write = None
                    break
                read += r
                write += w
            if read is not None and max(read, write) > 2**63 - 1:
                read = write = None
    except (OSError, ValueError, UnicodeError):
        read = write = None
    try:
        after = directory.stat()
        if (before.st_dev, before.st_ino) != (after.st_dev, after.st_ino):
            return scope
    except OSError:
        return scope
    return replace(scope, cpu_ns=scope.cpu_ns if scope.cpu_ns is not None else
                   (cpu * 1000 if cpu is not None else None),
                   read=scope.read if scope.read is not None else read,
                   write=scope.write if scope.write is not None else write)


def generated_startup_units() -> set[str]:
    """Discover retained generated autostart units, including exited oneshots."""
    try:
        result = subprocess.run(
            ["/usr/bin/systemctl", "--user", "--no-pager", "--no-legend", "--plain",
             "list-units", "--all", "--type=service", "app-*@autostart.service"],
            capture_output=True, timeout=0.75, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return set()
    if result.returncode or len(result.stdout) > MAX_OUTPUT_BYTES:
        return set()
    units = {line.split()[0] for line in result.stdout.decode("utf-8", "replace").splitlines()
             if line.split() and UNIT.fullmatch(line.split()[0]) and
             line.split()[0].endswith("@autostart.service")}
    return set(sorted(units)[:MAX_UNITS])


def collect_scopes(units: set[str], uid: int | None = None,
                   startup_only: bool = False) -> dict[str, ScopeObservation]:
    """Query existing user units with fixed arguments, no activation or privilege changes."""
    uid = os.getuid() if uid is None else uid
    if uid != os.getuid():
        return {}
    selected = sorted(unit for unit in units if UNIT.fullmatch(unit))[:MAX_UNITS]
    if not selected:
        return {}
    try:
        result = subprocess.run(
            ["/usr/bin/systemctl", "--user", "--no-pager", "--no-ask-password", "show",
             "--all", "--property=" + ",".join(PROPERTIES), "--", *selected],
            capture_output=True, timeout=1.5, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return {}
    if len(result.stdout) > MAX_OUTPUT_BYTES:
        return {}
    observations = parse_scopes(result.stdout.decode("utf-8", "replace"), set(selected), uid, startup_only)
    return {path: cgroup_startup_counters(scope) for path, scope in observations.items()}


def scope_for_path(path: str, scopes: dict[str, ScopeObservation],
                   uid: int) -> ScopeObservation | None:
    """Match a process only to its actual ancestor application unit."""
    unit = unit_for_path(path, uid)
    if unit is None:
        return None
    for candidate, scope in scopes.items():
        if scope.path and scope.unit == unit and (path == candidate or path.startswith(candidate + "/")):
            return scope
    return None
