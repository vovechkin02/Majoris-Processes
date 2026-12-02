"""Collect bounded, current-user Linux counters for persistent application history."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import time

from device_history import (BatteryObservation, StartupObservation, batteries, graphical_session,
                            startup_observations)
from direct_startup import collect_direct
from nvml_history import estimated_seconds, read_samples
from pid_network import PayloadSnapshot, interval, read_snapshot
from scope_accounting import (MAX_UNITS, ScopeObservation, collect_scopes, generated_startup_units,
                              scope_for_path, unit_for_path)

MAX_PROCESSES = 8192
MAX_PID_DISCOVERY = 262144
MAX_FDS_PER_PROCESS = 128
MAX_FDS_TOTAL = 4096
MAX_TEXT = 65536
MAX_GAP_SECONDS = 30
MAX_IMAGE_BYTES = 1024
CLOCK_TICKS = os.sysconf("SC_CLK_TCK")
PAGE_SIZE = os.sysconf("SC_PAGE_SIZE")


@dataclass(frozen=True)
class ProcessObservation:
    """Identify one lifetime and image with cumulative observable counters."""

    pid: int
    start: int
    image: str
    app: str
    name: str
    ticks: int
    rss: int
    read: int | None
    write: int | None
    engines: dict[tuple[str, str, str, str], int] = field(default_factory=dict)
    cgroup: str = ""


@dataclass(frozen=True)
class Snapshot:
    """Hold one monotonic observation and its wall-clock reporting timestamp."""

    monotonic: float
    wall: int
    processes: dict[int, ProcessObservation]
    busy_ticks: int | None = None
    energy: dict[str, tuple[int, int]] = field(default_factory=dict)
    scopes: dict[str, ScopeObservation] = field(default_factory=dict)
    uid: int = field(default_factory=os.getuid)
    batteries: list[BatteryObservation] = field(default_factory=list)
    startups: list[StartupObservation] = field(default_factory=list)
    payload: PayloadSnapshot | None = None
    wall_us: int = 0
    nvml: dict[tuple[str, int], dict] = field(default_factory=dict)
    next_pid: int = 0
    coverage_limited: bool = False
    completed_payload: set[tuple[int, int]] = field(default_factory=set)


@dataclass
class Usage:
    """Accumulate interval usage; nullable counters are not fabricated as zero."""

    app: str
    name: str
    cpu: float = 0.0
    runtime: float = 0.0
    rss_seconds: float = 0.0
    rss_duration: float = 0.0
    peak: int = 0
    read: int | None = None
    write: int | None = None
    gpu: float | None = None
    energy: float | None = None
    last_seen: int = 0
    received: int | None = None
    sent: int | None = None
    payload_received: int | None = None
    payload_sent: int | None = None
    nvml_seconds: float | None = None


def text(path: Path) -> str:
    """Read only a bounded kernel text record, treating disappearance as unknown."""
    try:
        with path.open("rb") as stream:
            data = stream.read(MAX_TEXT + 1)
        if len(data) <= MAX_TEXT:
            return data.decode("utf-8", errors="replace")
    except OSError:
        pass
    return ""


def fields(value: str) -> dict[str, str]:
    """Index colon-delimited procfs records without accepting duplicate fields."""
    result = {}
    for line in value.splitlines():
        key, separator, content = line.partition(":")
        if separator and key not in result:
            result[key] = content.strip()
    return result


def counter(value: str) -> int | None:
    """Accept only nonnegative decimal values within SQLite's integer range."""
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        return None
    number = int(value)
    return number if number <= 2**63 - 1 else None


def stat_record(value: str, pid: int) -> tuple[int, int, int, int] | None:
    """Extract start ticks, CPU ticks, resident bytes and parent PID from stat."""
    first, last = value.find("("), value.rfind(")")
    if first < 1 or last <= first or value[:first].strip() != str(pid):
        return None
    parts = value[last + 1:].split()
    if len(parts) < 22:
        return None
    start, user, kernel, pages, parent = (
        counter(parts[index]) for index in (19, 11, 12, 21, 1)
    )
    if any(item is None for item in (start, user, kernel, pages, parent)):
        return None
    if user + kernel > 2**63 - 1 or pages > (2**63 - 1) // PAGE_SIZE:
        return None
    return start, user + kernel, pages * PAGE_SIZE, parent


def identity(cgroup: str, image: str) -> tuple[str, str]:
    """Group recognized application scopes; otherwise retain executable identity."""
    for segment in cgroup.split("/"):
        match = re.fullmatch(
            r"app-(?:(?:gnome|flatpak)-)?(.+?)(?:-[0-9a-fA-F]+\.scope|@[^/]+\.service)",
            segment,
        )
        if match:
            name = match[1].replace(r"\x2d", "-")
            if re.fullmatch(r"[A-Za-z0-9_.-]{1,255}", name):
                return "app:" + name, name
    return "exe:" + image, Path(image).name or image


def drm_engines(directory: Path, budget: list[int]) -> dict[tuple[str, str, str, str], int]:
    """Read identified DRM GPU clients with bounded descriptor inspection."""
    result = {}
    try:
        with os.scandir(directory / "fdinfo") as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_FDS_PER_PROCESS or budget[0] <= 0:
                    break
                budget[0] -= 1
                data = fields(text(Path(entry.path)))
                driver = data.get("drm-driver", "")
                device = data.get("drm-pdev", "")
                client = data.get("drm-client-id", "")
                if driver not in {"amdgpu", "i915", "xe", "nouveau", "nvidia-drm"}:
                    continue
                if not device or counter(client) is None:
                    continue
                for key, value in data.items():
                    if key.startswith("drm-engine-") and value.endswith(" ns"):
                        amount = counter(value[:-3].strip())
                        if amount is not None:
                            result[(driver, device, client, key)] = amount
    except OSError:
        pass
    return result


def read_process(directory: Path, uid: int, budget: list[int]) -> ProcessObservation | None:
    """Read same-UID process counters and reject PID or executable replacement."""
    pid = int(directory.name)
    status = fields(text(directory / "status"))
    uids = status.get("Uid", "").split()
    if len(uids) != 4 or any(value != str(uid) for value in uids):
        return None
    first = stat_record(text(directory / "stat"), pid)
    if first is None:
        return None
    try:
        image = os.readlink(directory / "exe")
        if not image.startswith("/") or len(image.encode("utf-8")) > MAX_IMAGE_BYTES:
            return None
        cgroup = next((line[3:] for line in text(directory / "cgroup").splitlines()
                       if line.startswith("0::")), "")
        app, name = identity(cgroup, image)
        io = fields(text(directory / "io"))
        engines = drm_engines(directory, budget)
        last = stat_record(text(directory / "stat"), pid)
        if last is None or first[0] != last[0] or os.readlink(directory / "exe") != image:
            return None
    except (OSError, UnicodeError):
        return None
    current_group = next((line[3:] for line in text(directory / "cgroup").splitlines()
                          if line.startswith("0::")), "")
    if current_group != cgroup or fields(text(directory / "status")).get(
            "Uid", "").split() != uids:
        return None
    return ProcessObservation(
        pid, last[0], image, app, name, first[1], first[2],
        counter(io.get("read_bytes", "")), counter(io.get("write_bytes", "")), engines, cgroup,
    )


def package_energy(root: Path) -> dict[str, tuple[int, int]]:
    """Read accessible top-level RAPL package domains, excluding subdomains."""
    result = {}
    try:
        for entry in sorted(root.glob("*:*"))[:64]:
            if entry.name.count(":") != 1 or not text(entry / "name").startswith("package-"):
                continue
            value = counter(text(entry / "energy_uj").strip())
            maximum = counter(text(entry / "max_energy_range_uj").strip())
            if value is not None and maximum is not None and 0 <= value < maximum:
                result[entry.name] = (value, maximum)
    except OSError:
        pass
    return result


def owned_candidates(root: Path, uid: int) -> tuple[list[int], bool]:
    """Apply the expensive sample budget only to eligible UID lifetimes."""
    candidates = []
    count = 0
    with os.scandir(root) as entries:
        for entry in entries:
            if not entry.name.isascii() or not entry.name.isdecimal():
                continue
            if count >= MAX_PID_DISCOVERY:
                return sorted(candidates), True
            count += 1
            pid = int(entry.name)
            if pid == os.getpid():
                continue
            # Procfs directories owned by other UIDs cannot be ordinary same-UID
            # processes. Read status for exact credential validation after this filter.
            try:
                if root == Path('/proc') and entry.stat(follow_symlinks=False).st_uid != uid:
                    continue
            except OSError:
                continue
            status = fields(text(Path(entry.path) / 'status'))
            if status.get('Uid', '').split() == [str(uid)] * 4:
                candidates.append(pid)
    return sorted(candidates), False


def completed_payload_lifetimes(root: Path, payload: PayloadSnapshot | None) -> set:
    """Identify retained provider lifetimes whose PID is absent, not merely off-page."""
    completed = set()
    if payload is not None:
        for pid, start in payload.rows:
            try:
                (root / str(pid)).stat()
            except FileNotFoundError:
                completed.add((pid, start))
            except OSError:
                continue
    return completed


def sample(root: Path = Path("/proc"), power: Path = Path("/sys/class/powercap"),
           uid: int | None = None, after_pid: int = 0,
           previous_units: set[str] | None = None) -> Snapshot:
    """Collect a bounded snapshot without root, command lines or environment data."""
    started = time.monotonic()
    wall_us = time.time_ns() // 1000
    wall = wall_us // 1_000_000
    uid = os.getuid() if uid is None else uid
    processes = {}
    budget = [MAX_FDS_TOTAL]
    candidates, limited = owned_candidates(root, uid)
    tail = [pid for pid in candidates if pid > after_pid]
    page = (tail or candidates)[:MAX_PROCESSES]
    next_pid = page[-1] if page and len(tail or candidates) > len(page) else 0
    for pid in page:
        row = read_process(root / str(pid), uid, budget)
        if row is not None:
            processes[row.pid] = row
    cpu = text(root / "stat").splitlines()
    busy = None
    if cpu and cpu[0].startswith("cpu "):
        values = [counter(item) for item in cpu[0].split()[1:9]]
        if len(values) == 8 and all(item is not None for item in values):
            busy = sum(values[index] for index in (0, 1, 2, 5, 6, 7))
    units = {unit for row in processes.values()
             if (unit := unit_for_path(row.cgroup, uid)) is not None}
    # Retain previous unit names for one more observation, even after the last
    # visible child has exited. The invocation token must still match.
    selected = set(sorted(units)[:MAX_UNITS])
    selected.update(sorted((previous_units or set()) - selected)[:MAX_UNITS - len(selected)])
    scopes = collect_scopes(selected, uid) if root == Path("/proc") else {}
    battery = batteries() if root == Path("/proc") else []
    startups = []
    if root == Path("/proc"):
        now_us = time.monotonic_ns() // 1000
        session = graphical_session(uid, now_us)
        if session is not None:
            session_id, login = session
            # A finished generated unit may still retain its accounting in the manager.
            generated = collect_scopes(generated_startup_units(), uid, startup_only=True)
            startup_candidates = {**scopes, **generated}
            now_us = time.monotonic_ns() // 1000
            boot = text(root / "sys/kernel/random/boot_id").strip()
            startups = startup_observations(startup_candidates, boot, login, now_us)
            direct = collect_direct(processes, boot, login, now_us,
                                    time.clock_gettime_ns(time.CLOCK_BOOTTIME) // 1000,
                                    CLOCK_TICKS, uid, session_id)
            known_sources = {row.source for row in startups}
            startups.extend(row for row in direct if row.source not in known_sources)
    payload = read_snapshot() if root == Path("/proc") else None
    return Snapshot(started, wall, processes, busy, package_energy(power), scopes, uid,
                    battery, startups, payload,
                    wall_us, read_samples(wall_us - 30_000_000, wall_us)
                    if root == Path("/proc") else {}, next_pid,
                    limited or len(candidates) > MAX_PROCESSES,
                    completed_payload_lifetimes(root, payload))


def delta(previous: int | None, current: int | None) -> int | None:
    """Subtract only available nondecreasing cumulative counters."""
    if previous is None or current is None or current < previous:
        return None
    return current - previous


def add_optional(first: int | float | None, second: int | float | None) -> int | float | None:
    """Sum observations while preserving unavailable when neither was measured."""
    if second is None:
        return first
    return second if first is None else first + second


def client_index(snapshot: Snapshot) -> dict:
    """Deduplicate shared engine counters and record all observed app owners."""
    result = {}
    for row in snapshot.processes.values():
        for key, amount in row.engines.items():
            entry = result.get(key)
            if entry is None:
                entry = (set(), set(), 0)
            owners, lifetimes, maximum = entry
            owners.add(row.app)
            lifetimes.add((row.pid, row.start, row.image, row.app))
            result[key] = (owners, lifetimes, max(maximum, amount))
    return result


def energy_delta(previous: Snapshot, current: Snapshot) -> float | None:
    """Return package joules only for unchanged readable domains without resets."""
    if not previous.energy or previous.energy.keys() != current.energy.keys():
        return None
    total = 0
    for key, (old, limit) in previous.energy.items():
        new, new_limit = current.energy[key]
        if new_limit != limit or new < old:
            return None
        total += new - old
    return total / 1_000_000


def scope_owners(snapshot: Snapshot) -> dict[str, set[str]]:
    """Identify all visible app owners of an observed application scope."""
    owners = {}
    if not snapshot.scopes:
        return owners
    # Cache only within this observation; the same path may be reused next sample.
    resolved: dict[str, ScopeObservation | None] = {}
    for row in snapshot.processes.values():
        if row.cgroup not in resolved:
            resolved[row.cgroup] = scope_for_path(
                row.cgroup, snapshot.scopes, snapshot.uid
            )
        scope = resolved[row.cgroup]
        if scope is not None:
            owners.setdefault(scope.path, set()).add(row.app)
    return owners


def account_network(previous: Snapshot, current: Snapshot, usage: dict[str, Usage]) -> None:
    """Charge one unit interval to one stable app owner, never to individual PIDs."""
    old_owners, new_owners = scope_owners(previous), scope_owners(current)
    for path, scope in current.scopes.items():
        old = previous.scopes.get(path)
        owners = new_owners.get(path, set())
        if (old is None or scope.invocation != old.invocation or len(owners) != 1
                or owners != old_owners.get(path) or previous.uid != current.uid):
            continue
        app = next(iter(owners))
        if not app.startswith("app:") or app not in usage:
            continue
        row = usage[app]
        row.received = add_optional(row.received, delta(old.received, scope.received))
        row.sent = add_optional(row.sent, delta(old.sent, scope.sent))


def unit_usage(previous: Snapshot, current: Snapshot) -> list[dict]:
    """Retain independent same-invocation unit deltas, including unseen child tasks.

    These counters overlap process samples and must never be added to them.
    Unit membership is authoritative for unit accounting, not exact desktop identity.
    """
    elapsed = current.monotonic - previous.monotonic
    if (not 0 < elapsed <= MAX_GAP_SECONDS or current.wall < previous.wall or
            current.uid != previous.uid):
        return []
    result = []
    old_owners, new_owners = scope_owners(previous), scope_owners(current)
    for path, scope in current.scopes.items():
        old = previous.scopes.get(path)
        if (old is None or scope.path != path or old.path != path or
                scope.invocation != old.invocation or
                scope.unit != old.unit or unit_for_path(path, current.uid) != scope.unit):
            continue
        owners = old_owners.get(path, set()) | new_owners.get(path, set())
        app = next(iter(owners)) if len(owners) == 1 else None
        if app is not None and not app.startswith('app:'):
            app = None
        cpu = delta(old.cpu_ns, scope.cpu_ns)
        values = {'cpu_seconds': None if cpu is None else cpu / 1e9,
                  'read_bytes': delta(old.read, scope.read),
                  'write_bytes': delta(old.write, scope.write),
                  'received_bytes': delta(old.received, scope.received),
                  'sent_bytes': delta(old.sent, scope.sent)}
        if any(value is not None for value in values.values()):
            result.append({'unit': scope.unit, 'app': app or '', 'seconds': elapsed,
                           **values})
    return result


def aggregate(previous: Snapshot, current: Snapshot) -> list[Usage]:
    """Account matched observations only; never backfill unseen lifetimes or gaps."""
    elapsed = current.monotonic - previous.monotonic
    if (not 0 < elapsed <= MAX_GAP_SECONDS or current.wall < previous.wall or
            previous.uid != current.uid):
        return []
    usage = {}
    resident = {}
    for row in current.processes.values():
        old = previous.processes.get(row.pid)
        if old is None or (old.start, old.image, old.app) != (row.start, row.image, row.app):
            continue
        ticks = delta(old.ticks, row.ticks)
        if ticks is None:
            continue
        item = usage.get(row.app)
        if item is None:
            item = Usage(row.app, row.name)
            usage[row.app] = item
        item.cpu += ticks / CLOCK_TICKS
        item.runtime = elapsed
        item.last_seen = current.wall
        resident[row.app] = resident.get(row.app, 0) + row.rss
        item.read = add_optional(item.read, delta(old.read, row.read))
        item.write = add_optional(item.write, delta(old.write, row.write))
        payload = interval(previous.payload, current.payload, row.pid, row.start)
        if payload is not None:
            item.payload_received = add_optional(item.payload_received, payload[0])
            item.payload_sent = add_optional(item.payload_sent, payload[1])
    for key, item in usage.items():
        item.rss_seconds = resident[key] * elapsed
        item.rss_duration = elapsed
        item.peak = resident[key]
    # Retained payload records can outlive their process. Charge only the known
    # previous app/lifetime and do not synthesize CPU, RSS, or execution time.
    for pid, old in previous.processes.items():
        if pid in current.processes or (pid, old.start) not in current.completed_payload:
            continue
        payload = interval(previous.payload, current.payload, pid, old.start)
        if payload is None or payload == (0, 0):
            continue
        item = usage.get(old.app)
        if item is None:
            item = Usage(old.app, old.name)
            usage[old.app] = item
        item.last_seen = current.wall
        item.payload_received = add_optional(item.payload_received, payload[0])
        item.payload_sent = add_optional(item.payload_sent, payload[1])
    old_clients = client_index(previous)
    for key, (owners, lifetimes, amount) in client_index(current).items():
        if key not in old_clients or len(owners) != 1:
            continue
        old_owners, old_lifetimes, old_amount = old_clients[key]
        app = next(iter(owners))
        if (owners == old_owners and app in usage and amount >= old_amount
                and lifetimes & old_lifetimes):
            item = usage[app]
            item.gpu = add_optional(item.gpu, (amount - old_amount) / 1e9)
    busy = delta(previous.busy_ticks, current.busy_ticks)
    joules = energy_delta(previous, current)
    observed = sum(item.cpu * CLOCK_TICKS for item in usage.values())
    if busy and joules is not None and observed <= busy:
        for item in usage.values():
            if item.runtime > 0:
                item.energy = joules * item.cpu * CLOCK_TICKS / busy
    # NVML reports sampled utilization, not exact cumulative engine time.
    wall_gap = current.wall_us - previous.wall_us
    if previous.wall_us and abs(wall_gap - elapsed * 1e6) <= 250_000:
        for (_, pid), samples in current.nvml.items():
            old, new = previous.processes.get(pid), current.processes.get(pid)
            if (old is None or new is None or new.app not in usage or
                    (old.start, old.image, old.app) != (new.start, new.image, new.app)):
                continue
            value = estimated_seconds(samples, previous.wall_us, current.wall_us)
            item = usage[new.app]
            item.nvml_seconds = add_optional(item.nvml_seconds, value)
    account_network(previous, current, usage)
    return list(usage.values())
