"""Capture bounded battery observations and qualified graphical-login startup counters."""

from dataclasses import dataclass
from pathlib import Path
import re
import subprocess

from scope_accounting import ScopeObservation, number

STARTUP_WINDOW_US = 120_000_000
BATTERY_BUCKET_SECONDS = 300
MAX_BATTERIES = 16


@dataclass(frozen=True)
class BatteryObservation:
    """Represent one measured battery state without interpolating between readings."""

    name: str
    status: str
    charge: int | None
    energy_wh: float | None
    power_w: float | None


@dataclass(frozen=True)
class StartupObservation:
    """Retain cumulative counters during a specific observed graphical login window."""

    boot: str
    login_us: int
    unit: str
    invocation: str
    source: str
    cpu_ns: int | None
    read: int | None
    write: int | None
    duration_us: int | None = None
    provenance: str = "unit-login-window"


def small_text(path: Path) -> str:
    """Read a bounded sysfs or procfs attribute without requiring privileges."""
    try:
        with path.open("rb") as stream:
            data = stream.read(4097)
        return data.decode("utf-8", "replace").strip() if len(data) <= 4096 else ""
    except OSError:
        return ""


def batteries(root: Path = Path("/sys/class/power_supply")) -> list[BatteryObservation]:
    """Read charge and available energy/power from present battery devices."""
    observations = []
    try:
        entries = sorted(root.iterdir())[:64]
    except OSError:
        return observations
    for entry in entries:
        if len(observations) >= MAX_BATTERIES:
            break
        if (small_text(entry / "type") != "Battery" or
                small_text(entry / "present") == "0"):
            continue
        status = small_text(entry / "status")
        if status not in {"Charging", "Discharging", "Full", "Not charging"}:
            status = "Unknown"
        charge = number(small_text(entry / "capacity"))
        if charge is not None and charge > 100:
            charge = None
        energy = number(small_text(entry / "energy_now"))
        power = number(small_text(entry / "power_now"))
        if power is None:
            current = number(small_text(entry / "current_now"))
            voltage = number(small_text(entry / "voltage_now"))
            if current is not None and voltage is not None:
                power = current * voltage / 1_000_000
        signed_power = None
        if power is not None and status in {"Charging", "Discharging"}:
            signed_power = power / 1_000_000 * (1 if status == "Charging" else -1)
        observations.append(BatteryObservation(entry.name, status, charge,
                                               None if energy is None else energy / 1_000_000,
                                               signed_power))
    return observations


def loginctl(*args: str) -> str:
    """Run a bounded, read-only login-manager query without a shell."""
    try:
        result = subprocess.run(["/usr/bin/loginctl", "--no-pager", *args],
                                capture_output=True, timeout=0.75, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    if result.returncode or len(result.stdout) > 32768:
        return ""
    return result.stdout.decode("utf-8", "replace")


def graphical_session(uid: int, now_us: int) -> tuple[str, int] | None:
    """Return one unambiguous recent local graphical login, not a guessed session."""
    candidates = []
    for line in loginctl("list-sessions", "--no-legend").splitlines():
        fields = line.split()
        if (len(fields) >= 2 and fields[1] == str(uid) and
                re.fullmatch(r"[A-Za-z0-9_-]{1,64}", fields[0])):
            candidates.append(fields[0])
    if len(candidates) > 4:
        return None
    starts = []
    for session in candidates:
        output = loginctl("show-session", session,
                          "--property=User,Type,Class,Remote,TimestampMonotonic")
        fields = dict(line.split("=", 1) for line in output.splitlines() if "=" in line)
        start = number(fields.get("TimestampMonotonic", ""))
        if (fields.get("User") == str(uid) and fields.get("Type") in {"wayland", "x11"}
                and fields.get("Class") == "user" and fields.get("Remote") == "no"
                and start is not None and 0 < start <= now_us):
            starts.append((session, start))
    if len(starts) != 1 or now_us - starts[0][1] > STARTUP_WINDOW_US:
        return None
    return starts[0]


def graphical_login(uid: int, now_us: int) -> int | None:
    """Return the start of the uniquely identified graphical session."""
    session = graphical_session(uid, now_us)
    return session[1] if session is not None else None


def startup_candidates(scopes: dict[str, ScopeObservation]) -> list[ScopeObservation]:
    """Select explicitly generated autostart services, not ordinary app launches."""
    return [scope for scope in scopes.values()
            if scope.unit.endswith("@autostart.service") or
            (scope.source.startswith("/") and "/autostart/" in scope.source
             and scope.source.endswith(".desktop"))]


def startup_observations(scopes: dict[str, ScopeObservation], boot: str,
                         login_us: int | None, now_us: int) -> list[StartupObservation]:
    """Keep only invocations begun and observed inside the declared login window."""
    if (not re.fullmatch(r"[0-9a-f-]{36}", boot) or login_us is None or
            not 0 <= now_us - login_us <= STARTUP_WINDOW_US):
        return []
    result = []
    for scope in startup_candidates(scopes):
        if (scope.activation_us is None or not login_us <= scope.activation_us <= now_us
                or all(value is None for value in (scope.cpu_ns, scope.read, scope.write))):
            continue
        duration = (scope.active_enter_us - scope.activation_us
                    if scope.active_enter_us is not None and
                    scope.activation_us <= scope.active_enter_us <= now_us else None)
        result.append(StartupObservation(boot, login_us, scope.unit, scope.invocation,
                                         scope.source, scope.cpu_ns, scope.read, scope.write,
                                         duration))
    return result
