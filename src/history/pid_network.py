"""Read optional socket payload observations without granting tracing privileges."""

from dataclasses import dataclass
import os
from pathlib import Path
import re
import stat
import time

ROOT = Path('/run/majoris-processes-network')
MAX_ROWS = 16384
MAX_BYTES = 2 * 1024 * 1024
MAX_AGE_US = 12_000_000


@dataclass(frozen=True)
class PayloadSnapshot:
    """Represent one provider generation and cumulative, lifetime-keyed payload counters."""

    generation: str
    time_us: int
    rows: dict[tuple[int, int], tuple[int, int]]


def parse_snapshot(text: str, now_us: int,
                   context: tuple[str, str, str] | None = None) -> PayloadSnapshot:
    """Reject malformed, duplicate, stale or oversized provider observations atomically."""
    if len(text) > MAX_BYTES:
        raise ValueError('Socket accounting snapshot is too large')
    lines = text.splitlines()
    if not lines or len(lines) > MAX_ROWS + 1:
        raise ValueError('Invalid socket accounting row count')
    header = lines[0].split('\t')
    if context is not None:
        if len(header) != 6 or header[0] != "payload-v2" or tuple(header[3:]) != context:
            raise ValueError("Socket accounting namespace or boot mismatch")
        header = ["payload-v1", *header[1:3]]
    if (len(header) != 3 or header[0] != 'payload-v1' or
            not re.fullmatch(r'[0-9a-f]{32}', header[1]) or
            not re.fullmatch(r'[0-9]{1,19}', header[2])):
        raise ValueError('Invalid socket accounting header')
    stamp = int(header[2])
    if not 0 <= now_us - stamp <= MAX_AGE_US:
        raise ValueError('Stale socket accounting snapshot')
    rows = {}
    for line in lines[1:]:
        fields = line.split('\t')
        if len(fields) != 4 or any(not re.fullmatch(r'[0-9]{1,19}', x) for x in fields):
            raise ValueError('Invalid socket accounting record')
        pid, start, received, sent = map(int, fields)
        if (not 0 < pid <= 2**31 - 1 or start <= 0 or
                max(start, received, sent) > 2**63 - 1 or (pid, start) in rows):
            raise ValueError('Invalid or duplicate socket lifetime')
        rows[pid, start] = received, sent
    return PayloadSnapshot(header[1], stamp, rows)


def read_snapshot(root: Path = ROOT) -> PayloadSnapshot | None:
    """Read only the current user's private bounded snapshot from a protected directory."""
    try:
        status = Path("/proc/self/status").read_text()
        namespace = next((line.split()[1:] for line in status.splitlines()
                          if line.startswith("NSpid:")), [])
        if len(namespace) != 1:
            return None
        directory = root.lstat()
        if not stat.S_ISDIR(directory.st_mode) or directory.st_uid != 0 or directory.st_mode & 0o022:
            return None
        fd = os.open(root / str(os.getuid()), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                    info.st_mode & 0o077 or info.st_size > MAX_BYTES):
                return None
            data = stream.read(MAX_BYTES + 1)
        context = (Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
                   os.readlink("/proc/self/ns/pid"), os.readlink("/proc/self/ns/time"))
        return parse_snapshot(data.decode('ascii'), time.monotonic_ns() // 1000, context)
    except (OSError, UnicodeError, ValueError):
        return None


def interval(old: PayloadSnapshot | None, new: PayloadSnapshot | None,
             pid: int, start: int) -> tuple[int, int] | None:
    """Return observed payload deltas only across fresh, matching provider lifetimes."""
    if (old is None or new is None or old.generation != new.generation or
            not 0 < new.time_us - old.time_us <= 30_000_000):
        return None
    before, after = old.rows.get((pid, start)), new.rows.get((pid, start))
    if before is None or after is None or any(b > a for b, a in zip(before, after)):
        return None
    return after[0] - before[0], after[1] - before[1]
