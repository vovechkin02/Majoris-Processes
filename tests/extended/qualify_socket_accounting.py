"""Qualify an already enabled BCC payload provider using test-owned loopback traffic.

Run as an ordinary user in a disposable Debian 13 VM. This script does not
attach probes, activate units, elevate permissions or access other users' data.
"""

import argparse
import os
from pathlib import Path
import socket
import stat
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD_BYTES = 32768
WAIT_SECONDS = 20


def start_ticks() -> int:
    """Read the test process's own lifetime token."""
    text = Path('/proc/self/stat').read_text(encoding='utf-8')
    return int(text[text.rfind(')') + 1:].split()[19])


def tcp_payload(payload: bytes) -> None:
    """Send and receive a fixed payload within a single owned TCP connection."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.settimeout(5)
        listener.bind(('127.0.0.1', 0))
        listener.listen(1)
        with socket.create_connection(listener.getsockname(), timeout=5) as sender:
            receiver, _ = listener.accept()
            with receiver:
                receiver.settimeout(5)
                sender.sendall(payload)
                received = bytearray()
                while len(received) < len(payload):
                    chunk = receiver.recv(len(payload) - len(received))
                    if not chunk:
                        raise ValueError('Unexpected end of loopback TCP stream')
                    received.extend(chunk)
                if received != payload:
                    raise ValueError('Loopback TCP payload mismatch')


def udp_payload(payload: bytes) -> None:
    """Send and receive exactly one owned UDP datagram without truncation."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.settimeout(5)
        receiver.bind(('127.0.0.1', 0))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            if sender.sendto(payload, receiver.getsockname()) != len(payload):
                raise ValueError('Incomplete loopback UDP send')
            if receiver.recv(len(payload) + 1) != payload:
                raise ValueError('Loopback UDP payload mismatch')


def await_observation(read_snapshot, key: tuple[int, int], *, after_us: int = 0,
                      minimum: tuple[int, int] = (0, 0)):
    """Wait for fresh same-lifetime counters, never treating a missing record as zero."""
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        snapshot = read_snapshot()
        if snapshot is not None and snapshot.time_us > after_us:
            row = snapshot.rows.get(key)
            if row is not None and all(actual >= expected
                                       for actual, expected in zip(row, minimum)):
                return snapshot
        time.sleep(0.25)
    raise ValueError('No fresh expected accounting observation; inspect provider coverage')


def qualify(read_snapshot, snapshot_root: Path) -> None:
    """Verify private publication and exact TCP/UDP counter deltas in one generation."""
    key = (os.getpid(), start_ticks())
    tcp_payload(b'warmup')
    before = await_observation(read_snapshot, key, minimum=(6, 6))
    path = snapshot_root / str(os.getuid())
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
            stat.S_IMODE(info.st_mode) != 0o400):
        raise ValueError('Snapshot publication is not private to its intended UID')
    payload = b'x' * PAYLOAD_BYTES
    for name, operation in (('TCP', tcp_payload), ('UDP', udp_payload)):
        operation(payload)
        initial = before.rows[key]
        expected = tuple(value + PAYLOAD_BYTES for value in initial)
        after = await_observation(read_snapshot, key, after_us=before.time_us,
                                  minimum=expected)
        if after.generation != before.generation or after.rows[key] != expected:
            raise ValueError(f'{name}: loss transition or unexpected counter delta')
        print(f'{name}: {PAYLOAD_BYTES} received and sent bytes verified', flush=True)
        before = after


def main() -> int:
    """Exercise only the installed or source reader and an explicitly active provider."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--installed', action='store_true')
    args = parser.parse_args()
    if os.geteuid() == 0:
        parser.error('Run as an ordinary user in a disposable qualification VM')
    module_path = (Path('/usr/libexec/majoris-processes-history') if args.installed else
                   ROOT / 'src/history')
    sys.path.insert(0, str(module_path))
    from pid_network import ROOT as SNAPSHOT_ROOT, read_snapshot
    try:
        qualify(read_snapshot, SNAPSHOT_ROOT)
    except (OSError, ValueError) as error:
        print(f'Socket accounting qualification failed: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
