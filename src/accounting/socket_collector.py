#!/usr/bin/python3
"""Run optional administrator-authorized TCP/UDP socket payload accounting for one UID or all visible UIDs."""

import argparse
import fcntl
import os
from pathlib import Path
import signal
import stat
import tempfile
import threading
import time
import uuid

ROOT = Path('/run/majoris-processes-network')
TICKS = os.sysconf('SC_CLK_TCK')
MAX_COMPLETED = 16384
COMPLETED_SECONDS = 30
PENDING_WARNING_SECONDS = 120


def start_ticks(pid: int) -> int | None:
    """Resolve the current process lifetime without trusting executable names."""
    try:
        with Path(f'/proc/{pid}/stat').open('r', encoding='utf-8', errors='replace') as stream:
            text = stream.read(8193)
        if len(text) > 8192:
            return None
        return int(text[text.rfind(')') + 1:].split()[19])
    except (OSError, ValueError, IndexError):
        return None


def publish(uid: int, generation: str, rows: list[tuple[int, int, int, int]]) -> None:
    """Atomically publish private counters in the root-controlled runtime directory."""
    fd, name = tempfile.mkstemp(dir=ROOT, prefix='.snapshot-')
    try:
        with os.fdopen(fd, 'w', encoding='ascii') as stream:
            context = (Path('/proc/sys/kernel/random/boot_id').read_text().strip(),
                       os.readlink('/proc/self/ns/pid'), os.readlink('/proc/self/ns/time'))
            header = ('payload-v2', generation, str(time.monotonic_ns() // 1000), *context)
            stream.write('\t'.join(header) + '\n')
            for row in sorted(rows):
                stream.write('\t'.join(map(str, row)) + '\n')
            stream.flush()
            os.fchmod(stream.fileno(), 0o400)
            os.fchown(stream.fileno(), uid, 0)
        os.replace(name, ROOT / str(uid))
    finally:
        Path(name).unlink(missing_ok=True)


def matching_owner(pid: int, uid: int, start: int) -> bool:
    """Require a stable process lifetime and matching real, effective, saved and filesystem UIDs."""
    if start_ticks(pid) != start:
        return False
    try:
        with Path(f'/proc/{pid}/status').open('r', encoding='utf-8') as stream:
            status = stream.read(65537)
        fields = next(line.split()[1:] for line in status.splitlines() if line.startswith('Uid:'))
        return fields == [str(uid)] * 4 and start_ticks(pid) == start
    except (OSError, StopIteration):
        return False


def owner_rows(totals, target: int | None) -> dict[int, list[tuple[int, int, int, int]]]:
    """Partition only validated live counters by their exact recorded UID."""
    rows = {}
    for key, value in list(totals.items()):
        uid = int(key.uid)
        start = key.start_ns * TICKS // 1_000_000_000
        if (not 0 <= uid < 2**32 - 1 or (target is not None and uid != target) or
                not matching_owner(key.pid, uid, start)):
            try:
                del totals[key]
            except KeyError:
                pass
            continue
        if start > 0 and max(value.received, value.sent) <= 2**63 - 1:
            rows.setdefault(uid, []).append((key.pid, start, value.received, value.sent))
    return rows


def retained_rows(rows: dict, previous: dict, now: float) -> dict:
    """Retain only previously validated counters for vanished, unreused lifetimes.

    Never publish unvalidated final bytes from an exited task. A live or reused PID
    invalidates its prior retained entry rather than treating it as completed.
    """
    current = {(owner, row[0], row[1]): (row, now) for owner, values in rows.items()
               for row in values}
    for key, (row, observed) in previous.items():
        if key in current or now - observed > COMPLETED_SECONDS:
            continue
        if not Path(f'/proc/{row[0]}').exists():
            current[key] = (row, observed)
    if len(current) > MAX_COMPLETED:
        current = dict(sorted(current.items(), key=lambda item: item[1][1],
                              reverse=True)[:MAX_COMPLETED])
    return current


def pending_age(program, now_ns: int) -> bool:
    """Detect potentially unmatched long-lived probes without deleting active calls."""
    return any(now_ns - int(value.entered_ns) > PENDING_WARNING_SECONDS * 10**9
               for _, value in program['pending'].items())


def clear_snapshots(target: int | None) -> None:
    """Remove old numeric publications only while holding the appropriate lock."""
    if target is not None:
        (ROOT / str(target)).unlink(missing_ok=True)
        return
    for path in ROOT.iterdir():
        if path.name.isascii() and path.name.isdecimal():
            path.unlink(missing_ok=True)


def collect(uid: int | None) -> None:
    """Attach both socket probes or fail closed; never enable tracing from the desktop."""
    from bcc import BPF

    ROOT.mkdir(mode=0o755, exist_ok=True)
    info = ROOT.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise PermissionError('Unsafe socket accounting directory')
    global_lock = os.open(ROOT / 'collector.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    lock = None
    published = set()
    try:
        fcntl.flock(global_lock, (fcntl.LOCK_EX if uid is None else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        if uid is not None:
            lock = os.open(ROOT / f'{uid}.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        clear_snapshots(uid)
        program = BPF(src_file=str(Path(__file__).with_name('socket_trace.c')),
                      cflags=['-DALL_UIDS=1' if uid is None else f'-DTARGET_UID={uid}'])
        for name, handler in (('sock_sendmsg', 'trace_send'),
                              ('sock_recvmsg', 'trace_receive')):
            program.attach_kprobe(event=name, fn_name=handler)
            program.attach_kretprobe(event=name, fn_name=handler + '_return', maxactive=4096)
        stop = threading.Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
        generation = uuid.uuid4().hex
        totals = program['totals']
        previous_loss = 0
        previous = {}
        cursor = 0
        age_warning = False
        next_age_check = 0.0
        while not stop.wait(1):
            loss = int(program['loss'][0].value)
            now = time.monotonic()
            aged = age_warning
            if now >= next_age_check:
                aged = pending_age(program, time.monotonic_ns())
                next_age_check = now + 10
            if loss != previous_loss or aged != age_warning:
                generation = uuid.uuid4().hex
                previous_loss = loss
                previous = {}
                clear_snapshots(uid)
                published.clear()
            if aged and not age_warning:
                print('Socket accounting: long-lived pending probes; coverage uncertain',
                      flush=True)
            age_warning = aged
            rows = owner_rows(totals, uid)
            previous = retained_rows(rows, previous, time.monotonic())
            rows = {}
            for (owner, _, _), (row, _) in previous.items():
                rows.setdefault(owner, []).append(row)
            if int(program['loss'][0].value) != loss:
                # Do not publish a snapshot assembled during a detected loss transition.
                clear_snapshots(uid)
                published.clear()
                continue
            if uid is not None:
                rows.setdefault(uid, [])
            # Limit per-cycle filesystem work. Rotate across larger UID inventories.
            selected = sorted(rows)
            if len(selected) > 256:
                offset = cursor % len(selected)
                cursor = offset + 256
                selected = (selected[offset:] + selected[:offset])[:256]
            for owner in selected:
                publish(owner, generation, rows[owner])
                published.add(owner)
            for owner in published - rows.keys():
                (ROOT / str(owner)).unlink(missing_ok=True)
            published.intersection_update(rows)
    finally:
        for owner in published:
            (ROOT / str(owner)).unlink(missing_ok=True)
        if lock is not None:
            os.close(lock)
        os.close(global_lock)


def main() -> int:
    """Require explicit root invocation and an ordinary numeric target UID."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('uid', type=int, nargs='?')
    parser.add_argument('--all-uids', action='store_true')
    args = parser.parse_args()
    if (os.geteuid() != 0 or args.all_uids == (args.uid is not None) or
            (args.uid is not None and not 0 < args.uid < 2**32 - 1)):
        parser.error('Run as root with either an explicit non-root UID or --all-uids')
    try:
        collect(args.uid)
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f'Socket accounting unavailable: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
