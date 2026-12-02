"""Account for explicitly marked direct XDG launches within a bounded startup window."""

import os
from pathlib import Path
import re

from application_identity import autostart_executables, caller_owned
from device_history import StartupObservation, STARTUP_WINDOW_US
from scope_accounting import unit_for_path

OBSERVATION_WINDOW_US = 15_000_000
MAX_CANDIDATES = 32
MAX_ENV_BYTES = 65_536


def startup_source(environment: bytes, pid: int, roots: list[Path]) -> str | None:
    """Accept only explicit autostart metadata and the matching GLib launcher PID."""
    if len(environment) > MAX_ENV_BYTES:
        return None
    allowed = {b"DESKTOP_AUTOSTART_ID", b"GIO_LAUNCHED_DESKTOP_FILE",
               b"GIO_LAUNCHED_DESKTOP_FILE_PID"}
    fields = {}
    for token in environment.split(b"\0"):
        key, separator, value = token.partition(b"=")
        if separator and key in allowed:
            if key in fields:
                return None
            fields[key] = value
    if (not fields.get(b"DESKTOP_AUTOSTART_ID") or
            fields.get(b"GIO_LAUNCHED_DESKTOP_FILE_PID") != str(pid).encode()):
        return None
    try:
        raw = fields.get(b"GIO_LAUNCHED_DESKTOP_FILE", b"").decode("utf-8", "strict")
    except UnicodeError:
        return None
    if len(raw) > 1024 or "\n" in raw or "\t" in raw:
        return None
    path = Path(raw)
    if not path.is_absolute() or path.suffix != ".desktop" or path.parent not in roots:
        return None
    # A lower-priority entry hidden by an override cannot qualify.
    for root in roots:
        candidate = root / path.name
        if candidate.is_file():
            return str(path) if candidate == path else None
    return None


def configuration_roots() -> list[Path]:
    """Return XDG autostart locations in desktop-entry precedence order."""
    home = os.environ.get("XDG_CONFIG_HOME", "")
    user = Path(home) if home.startswith("/") else Path.home() / ".config"
    directories = os.environ.get("XDG_CONFIG_DIRS", "") or "/etc/xdg"
    return [user / "autostart"] + [Path(value) / "autostart"
                                  for value in directories.split(":") if value.startswith("/")]


def collect_direct(processes: dict, boot: str, login_us: int, now_us: int,
                   boot_us: int, clock_ticks: int, uid: int, session_id: str,
                   root: Path = Path("/proc"),
                   roots: list[Path] | None = None) -> list[StartupObservation]:
    """Retain marked launches or unique literal command candidates, never readiness."""
    if (not re.fullmatch(r"[0-9a-f-]{36}", boot) or clock_ticks <= 0 or
            not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", session_id) or
            not 0 <= now_us - login_us <= STARTUP_WINDOW_US):
        return []
    roots = configuration_roots() if roots is None else roots
    result = []
    inferred = None
    candidates = 0
    for pid, process in processes.items():
        # Match the login slice or an explicitly marked user-manager application scope.
        prefix = f"/user.slice/user-{uid}.slice/"
        if not process.cgroup.startswith(prefix):
            continue
        relative = process.cgroup[len(prefix):]
        scope = f"session-{session_id}.scope"
        session_match = relative == scope or relative.startswith(scope + "/")
        unit = unit_for_path(process.cgroup, uid)
        manager_scope = unit is not None and unit.endswith(".scope")
        if not session_match and not manager_scope:
            continue
        age_us = boot_us - process.start * 1_000_000 // clock_ticks
        if not 0 <= age_us <= OBSERVATION_WINDOW_US or now_us - age_us < login_us:
            continue
        candidates += 1
        if candidates > MAX_CANDIDATES:
            break
        directory = root / str(pid)
        try:
            if directory.stat().st_uid != uid:
                continue
            try:
                with (directory / "environ").open("rb") as stream:
                    source = startup_source(stream.read(MAX_ENV_BYTES + 1), pid, roots)
            except OSError:
                source = None
            marked = source is not None
            if not marked:
                if not caller_owned(directory, uid):
                    continue
                # Match only a unique effective entry with a literal executable.
                # This is evidence of a candidate launch, not proof of autostart.
                if inferred is None:
                    inferred = autostart_executables(roots)
                with (directory / "cmdline").open("rb") as stream:
                    command = stream.read(MAX_ENV_BYTES + 1)
                if len(command) > MAX_ENV_BYTES or not command.endswith(b"\0"):
                    continue
                try:
                    argv = command[:-1].decode("utf-8", "strict").split("\0")
                except UnicodeError:
                    continue
                matches = inferred.get((os.path.realpath(process.image), tuple(argv[1:])), [])
                if len(matches) != 1 or not session_match:
                    continue
                source = matches[0]
            with (directory / "stat").open("r", encoding="utf-8", errors="replace") as stream:
                stat = stream.read(8192)
            closing = stat.rfind(")")
            fields = stat[closing + 1:].split()
            if (closing < 0 or len(fields) < 20 or fields[19] != str(process.start) or
                    os.readlink(directory / "exe") != process.image or
                    directory.stat().st_uid != uid):
                continue
            if not marked:
                with (directory / "cmdline").open("rb") as stream:
                    if stream.read(MAX_ENV_BYTES + 1) != command:
                        continue
                if not caller_owned(directory, uid):
                    continue
        except OSError:
            continue
        result.append(StartupObservation(boot, login_us, "direct:" + Path(source).name,
                                         f"{pid}:{process.start}", source,
                                         process.ticks * 1_000_000_000 // clock_ticks,
                                         process.read, process.write, age_us,
                                         ("direct-marked-app-scope" if manager_scope else
                                          "direct-marked-observation") if marked else
                                         "direct-executable-candidate"))
    # Do not conflate two direct launches or claim that their resource totals are complete.
    counts = {}
    for observation in result:
        counts[observation.source] = counts.get(observation.source, 0) + 1
    return [observation for observation in result if counts[observation.source] == 1]
