"""Identify journal crash records without ambiguous PID-only retrieval."""

import json
import re

from diagnostic_tools import CORE_LIMIT, run_tool
from dump_store import dump_result, new_dump

MESSAGE = "MESSAGE_ID=fc2e22bc6ee647b6b90729ab34a250b1"
FIELDS = "_BOOT_ID,COREDUMP_PID,COREDUMP_TIMESTAMP,COREDUMP_COMM,COREDUMP_SIGNAL"
TOKEN = re.compile(r"([0-9a-f]{32}):([1-9][0-9]{0,9}):([1-9][0-9]{0,19})")


def journal_records(matches: list[str], count: int) -> list[dict]:
    """Read a bounded JSON-lines projection rather than journal memory payloads."""
    result = run_tool(["/usr/bin/journalctl", "--no-pager", "--quiet", "-o", "json",
                       f"--output-fields={FIELDS}", "-n", str(count), MESSAGE, *matches],
                      10, output_limit=512 * 1024)
    records = []
    for line in result.splitlines():
        record = json.loads(line)
        if not isinstance(record, dict):
            raise ValueError("Unexpected journal record")
        records.append(record)
    return records


def record_token(record: dict) -> str:
    """Return a selector only for a complete, syntactically valid record identity."""
    value = ":".join(str(record.get(key, "")) for key in
                     ("_BOOT_ID", "COREDUMP_PID", "COREDUMP_TIMESTAMP"))
    return value if TOKEN.fullmatch(value) else "unavailable"


def list_crashes() -> str:
    """List recent crash identities and limited display metadata."""
    lines = ["Crash ID (boot:PID:timestamp) | command | signal",
             "Copy an exact ID to Inspect Crash or Retrieve Crash Dump."]
    for record in journal_records([], 100):
        command = str(record.get("COREDUMP_COMM", "unavailable"))[:256]
        sig = str(record.get("COREDUMP_SIGNAL", "unavailable"))[:32]
        lines.append(f"{record_token(record)} | {command!r} | {sig!r}")
    if len(lines) == 2:
        lines.append("No visible crash records found.")
    return "\n".join(lines)


def exact_matches(identifier: str) -> list[str]:
    """Require exactly one visible matching crash before inspecting or retrieving it."""
    parsed = TOKEN.fullmatch(identifier)
    if not parsed:
        raise ValueError("Enter the exact crash ID from Recent Crash Reports")
    boot, pid, timestamp = parsed.groups()
    matches = [f"_BOOT_ID={boot}", f"COREDUMP_PID={pid}", f"COREDUMP_TIMESTAMP={timestamp}"]
    records = journal_records(matches, 2)
    if len(records) != 1 or record_token(records[0]) != identifier:
        raise ValueError("Crash record missing, inaccessible or ambiguous")
    return matches


def inspect_crash(identifier: str) -> str:
    """Read systemd's detailed crash metadata for one exact visible record."""
    matches = exact_matches(identifier)
    result = run_tool(["/usr/bin/coredumpctl", "--no-pager", "info", *matches], 15)
    exact_matches(identifier)
    return result


def retrieve_crash(identifier: str) -> str:
    """Retrieve an existing core into private managed storage without elevation."""
    matches = exact_matches(identifier)
    with new_dump() as directory:
        run_tool(["/usr/bin/coredumpctl", "--no-pager", "--output=core", "dump", *matches],
                 45, str(directory), file_limit=CORE_LIMIT)
        exact_matches(identifier)
    return dump_result(directory)
