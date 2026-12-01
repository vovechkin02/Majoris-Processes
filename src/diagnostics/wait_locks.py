"""Conservative file-lock relationships from a bounded Linux procfs snapshot."""

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class LockRecord:
    """One visible granted or blocked kernel file lock; PID may be unknown."""

    identifier: str
    depth: int
    kind: str
    mode: str
    pid: int
    inode: str
    region: str


def parse_locks(text: str) -> list[LockRecord]:
    """Recognize kernel lock records without treating malformed rows as edges."""
    records = []
    for line in text.splitlines():
        fields = line.split()
        if not fields or not re.fullmatch(r"[0-9]+:", fields[0]):
            continue
        identifier = fields.pop(0)
        depth = 0
        while fields and fields[0] == "->":
            depth += 1
            fields.pop(0)
        if len(fields) != 7 or not re.fullmatch(r"-?[0-9]+", fields[3]):
            continue
        if not re.fullmatch(r"[0-9a-fA-F]+:[0-9a-fA-F]+:[0-9]+", fields[4]):
            continue
        records.append(LockRecord(identifier, depth, fields[0], fields[2],
                                  int(fields[3]), fields[4], " ".join(fields[5:])))
    return records


def describe_locks(text: str, pid: int) -> str:
    """Report only explicitly nested blocked requests, including unknown owners."""
    records = parse_locks(text)
    parents = {}
    edges = []
    for record in records:
        if record.depth == 0:
            parents = {0: record}
            continue
        parent = parents.get(record.depth - 1)
        parents = {depth: value for depth, value in parents.items()
                   if depth < record.depth}
        if parent and parent.identifier == record.identifier and parent.inode == record.inode:
            edges.append((record, parent))
            parents[record.depth] = record
    lines = ["Observed kernel file-lock dependencies (point-in-time, visible namespace).",
             "PID -1 denotes an unknown owner; no general mutex/futex chain is inferred."]
    for record in records:
        if record.pid == pid:
            state = "blocked" if record.depth else "granted"
            lines.append(f"{state}: {record.kind} {record.mode} {record.inode} {record.region}")
    # Follow visible outgoing relationships; never traverse unknown owners or cycles.
    seen = {pid}
    pending = [pid]
    emitted = 0
    while pending and emitted < 128:
        current = pending.pop(0)
        for waiter, holder in edges:
            if waiter.pid != current or emitted >= 128:
                continue
            owner = str(holder.pid) if holder.pid > 0 else "unknown (-1)"
            lines.append(f"PID {waiter.pid} waits on PID {owner}: {waiter.kind} "
                         f"{waiter.inode} {waiter.region}")
            emitted += 1
            if holder.pid > 0 and holder.pid not in seen:
                seen.add(holder.pid)
                pending.append(holder.pid)
    if not emitted:
        lines.append("No explicit outgoing file-lock dependency observed.")
    for waiter, holder in edges:
        if holder.pid == pid and emitted < 128:
            lines.append(f"PID {waiter.pid} blocked behind selected PID {pid}: {waiter.inode}")
            emitted += 1
    if "[truncated]" in text or emitted >= 128:
        lines.append("Snapshot or relationship limit reached; results are incomplete.")
    return "\n".join(lines)
