#!/usr/bin/python3
"""Run optional administrator-authorized TCP/UDP socket payload accounting for one UID."""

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


def start_ticks(pid: int) -> int | None:
    """Resolve the current process lifetime without trusting executable names."""
    try:
        text = Path(f'/proc/{pid}/stat').read_text()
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


def collect(uid: int) -> None:
    """Attach both socket probes or fail closed; never enable tracing from the desktop."""
    from bcc import BPF

    ROOT.mkdir(mode=0o755, exist_ok=True)
    info = ROOT.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise PermissionError('Unsafe socket accounting directory')
    lock = os.open(ROOT / f'{uid}.lock', os.O_CREAT | os.O_NOFOLLOW | os.O_RDWR, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        (ROOT / str(uid)).unlink(missing_ok=True)
        program = BPF(src_file=str(Path(__file__).with_name('socket_trace.c')),
                      cflags=[f'-DTARGET_UID={uid}'])
        for name, handler in (('sock_sendmsg', 'trace_send'),
                              ('sock_recvmsg', 'trace_receive')):
            program.attach_kprobe(event=name, fn_name=handler)
            program.attach_kretprobe(event=name, fn_name='trace_return', maxactive=4096)
        stop = threading.Event()
        for signum in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signum, lambda *_: stop.set())
        generation = uuid.uuid4().hex
        totals = program['totals']
        previous_loss = 0
        while not stop.wait(1):
            loss = int(program['loss'][0].value)
            if loss != previous_loss:
                generation = uuid.uuid4().hex
                previous_loss = loss
            rows = []
            for key, value in totals.items():
                start = key.start_ns * TICKS // 1_000_000_000
                if start_ticks(key.pid) != start:
                    try:
                        del totals[key]
                    except KeyError:
                        pass
                    continue
                if start > 0 and max(value.received, value.sent) <= 2**63 - 1:
                    rows.append((key.pid, start, value.received, value.sent))
            publish(uid, generation, rows)
    finally:
        if "program" in locals():
            (ROOT / str(uid)).unlink(missing_ok=True)
        os.close(lock)


def main() -> int:
    """Require explicit root invocation and an ordinary numeric target UID."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('uid', type=int)
    args = parser.parse_args()
    if os.geteuid() != 0 or not 0 < args.uid < 2**32 - 1:
        parser.error('Run as root with an explicit non-root UID')
    try:
        collect(args.uid)
    except (ImportError, OSError, RuntimeError, ValueError) as error:
        parser.exit(1, f'Socket accounting unavailable: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
