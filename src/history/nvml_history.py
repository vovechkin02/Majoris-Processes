"""Estimate NVIDIA active-engine seconds from bounded timestamped driver observations."""

import ctypes
from pathlib import Path

MAX_ROWS = 4096
MAX_GAP_US = 2_000_000


def parse_samples(text: str, start_us: int, end_us: int) -> dict[tuple[str, int], dict]:
    """Decode unique, bounded vendor samples without treating unknown percentages as zero."""
    result = {}
    for line in text.splitlines()[:MAX_ROWS]:
        fields = line.split('\t')
        if len(fields) != 7 or not fields[0] or '/' in fields[0]:
            continue
        try:
            pid, stamp, compute, _, encode, decode = map(int, fields[1:])
        except ValueError:
            continue
        if not 0 < pid < 2**31 or not start_us <= stamp <= end_us:
            continue
        if any(value < -1 or value > 100 for value in (compute, encode, decode)):
            continue
        samples = result.setdefault((fields[0], pid), {})
        values = (compute, encode, decode)
        if stamp in samples and samples[stamp] != values:
            samples[stamp] = (-1, -1, -1)
        else:
            samples[stamp] = values
    return result


def read_samples(start_us: int, end_us: int) -> dict[tuple[str, int], dict]:
    """Load the optional installed native adapter, never invoking proprietary commands."""
    path = Path(__file__).with_name('libprocesses-history-gpu.so')
    if not path.is_file():
        return {}
    try:
        library = ctypes.CDLL(str(path))
        query = library.processes_nvml_process_snapshot
        query.argtypes = [ctypes.c_ulonglong]
        query.restype = ctypes.c_void_p
        free = ctypes.CDLL(None).free
        free.argtypes = [ctypes.c_void_p]
        free.restype = None
        pointer = query(max(0, start_us - 1))
        if not pointer:
            return {}
        try:
            text = ctypes.string_at(pointer).decode('ascii', errors='replace')
        finally:
            free(pointer)
    except (OSError, AttributeError):
        return {}
    return parse_samples(text, start_us, end_us)


def estimated_seconds(samples: dict, start_us: int, end_us: int) -> float | None:
    """Integrate adjacent samples only inside the interval, without filling missing gaps."""
    previous = None
    total = None
    for stamp, values in sorted(samples.items()):
        if not start_us <= stamp <= end_us:
            continue
        if previous is not None:
            old_stamp, old_values = previous
            elapsed = stamp - old_stamp
            if 0 < elapsed <= MAX_GAP_US:
                for old, new in zip(old_values, values):
                    if old >= 0 and new >= 0:
                        total = (total or 0.0) + (old + new) * elapsed / 200_000_000
        previous = stamp, values
    return total
