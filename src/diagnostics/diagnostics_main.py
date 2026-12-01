"""Bounded, unprivileged Linux diagnostic commands for the desktop client."""

import argparse
import os
from pathlib import Path
import resource
import signal
import subprocess
import sys
import time

from crash_records import inspect_crash, list_crashes, retrieve_crash
from diagnostic_tools import (CORE_LIMIT, MAX_BYTES, check_cancel, debugger_arguments,
                              guarded_process, request_cancel, run_tool, start_ticks)
from dump_store import delete_dump, dump_result, export_dump, list_dumps, new_dump
from wait_locks import describe_locks

PROC = Path("/proc")
MAX_PROCESSES = 4096
MAX_DESCRIPTORS = 4096
MAX_RESULTS = 512
MAX_THREADS = 128
LIMITS = {"nofile": resource.RLIMIT_NOFILE, "core": resource.RLIMIT_CORE,
          "fsize": resource.RLIMIT_FSIZE, "cpu": resource.RLIMIT_CPU,
          "as": resource.RLIMIT_AS, "stack": resource.RLIMIT_STACK,
          "data": resource.RLIMIT_DATA, "rss": resource.RLIMIT_RSS,
          "nproc": resource.RLIMIT_NPROC, "memlock": resource.RLIMIT_MEMLOCK,
          "msgqueue": resource.RLIMIT_MSGQUEUE, "sigpending": resource.RLIMIT_SIGPENDING,
          "nice": resource.RLIMIT_NICE, "rtprio": resource.RLIMIT_RTPRIO,
          "rttime": resource.RLIMIT_RTTIME}


def read_text(path: Path, size: int = MAX_BYTES) -> str:
    """Read bounded kernel text and visibly mark truncation."""
    with path.open("rb") as stream:
        data = stream.read(size + 1)
    return data[:size].decode("utf-8", "replace") + (
        "\n[truncated]" if len(data) > size else ""
    )


def observed(path: Path, size: int = MAX_BYTES) -> str:
    """Represent missing or denied kernel information explicitly."""
    try:
        return read_text(path, size).strip()
    except OSError:
        return "[unavailable]"


def validate(pid: int, ticks: int) -> Path:
    """Reject invalid or recycled process identities before using a target."""
    if pid <= 0 or ticks < 0:
        raise ValueError("Invalid process identity")
    check_cancel()
    path = PROC / str(pid)
    if start_ticks(path) != ticks:
        raise ValueError("Process lifetime changed")
    return path


def numeric_entries(path: Path, limit: int):
    """Yield a bounded number of numeric directory entries without sorting all entries."""
    count = 0
    with os.scandir(path) as entries:
        for entry in entries:
            check_cancel()
            if entry.name.isascii() and entry.name.isdecimal():
                if count >= limit:
                    break
                count += 1
                yield Path(entry.path)


def search_files(query: str) -> str:
    """Find visible descriptors by exact file identity or literal target substring."""
    if not query or len(query) > 4096:
        raise ValueError("Enter a file path or descriptor target fragment")
    target = None
    if query.startswith("/"):
        try:
            info = os.stat(query)
            target = (info.st_dev, info.st_ino)
        except OSError:
            pass
    results = ["PID / start ticks / descriptor / target"]
    denied = 0
    scanned = 0
    deadline = time.monotonic() + 10
    for process in numeric_entries(PROC, MAX_PROCESSES):
        if time.monotonic() >= deadline or len(results) > MAX_RESULTS:
            break
        scanned += 1
        matches = []
        try:
            ticks = start_ticks(process)
            for fd in numeric_entries(process / "fd", MAX_DESCRIPTORS):
                if time.monotonic() >= deadline or len(matches) + len(results) > MAX_RESULTS:
                    break
                try:
                    link = os.readlink(fd)
                    if target is not None:
                        info = fd.stat()
                        match = (info.st_dev, info.st_ino) == target
                    else:
                        match = query in link
                    if match:
                        matches.append(f"{process.name} / {ticks} / {fd.name} / {link!r}")
                except OSError:
                    continue
            if start_ticks(process) == ticks:
                results.extend(matches)
        except (OSError, ValueError, IndexError):
            denied += 1
    results.append(f"Scanned {scanned} processes; {denied} inaccessible or exited.")
    results.append("Visible descriptors only; time, process, descriptor and result caps apply.")
    return "\n".join(results)


def sample_process(pid: int, ticks: int) -> str:
    """Observe thread wait channels and available kernel stacks over five intervals."""
    lines = ["Five point-in-time thread samples; kernel stacks may require permissions.",
             "Wait channels are not a reconstructed lock dependency chain."]
    for index in range(5):
        path = validate(pid, ticks)
        lines.append(f"\nSample {index + 1}")
        for thread in numeric_entries(path / "task", MAX_THREADS):
            channel = observed(thread / "wchan", 256)
            stack = observed(thread / "stack", 1024)
            lines.append(f"TID {thread.name}: {channel}\n{stack}")
        validate(pid, ticks)
        if index != 4:
            time.sleep(0.25)
    return "\n".join(lines)


def report(pid: int = 0, ticks: int = 0) -> str:
    """Collect a limited report without environment, arguments, or file contents."""
    paths = [PROC / name for name in ("version", "uptime", "loadavg", "meminfo",
                                     "pressure/cpu", "pressure/memory", "pressure/io")]
    if pid:
        path = validate(pid, ticks)
        paths.extend(path / name for name in ("status", "schedstat", "io", "limits",
                                              "wchan", "cgroup"))
    parts = []
    for path in paths:
        check_cancel()
        parts.append(f"{path}:\n{observed(path, 16384)}")
    output = "\n\n".join(parts)
    if pid:
        validate(pid, ticks)
    return output


def change_limit(pid: int, ticks: int, name: str, value: int) -> str:
    """Change only a soft limit under ordinary kernel permissions."""
    if name not in LIMITS or value < 0 or value > 2**63 - 1:
        raise ValueError("Invalid resource limit")
    with guarded_process(pid, ticks) as guard:
        _, hard = resource.prlimit(pid, LIMITS[name])
        if hard != resource.RLIM_INFINITY and value > hard:
            raise ValueError("Soft limit exceeds hard limit")
        guard.check()
        resource.prlimit(pid, LIMITS[name], (value, hard))
        guard.check()
    return f"Soft {name} limit set to {value}; hard limit preserved."


def core_dump(pid: int, ticks: int) -> str:
    """Generate and publish a private ELF core only after lifetime validation."""
    with guarded_process(pid, ticks) as guard:
        with new_dump() as directory:
            guard.check()
            run_tool(debugger_arguments(pid, ticks, "generate-core-file core"),
                     45, str(directory), file_limit=CORE_LIMIT)
            guard.check()
        return dump_result(directory)


def user_stacks(pid: int, ticks: int) -> str:
    """Take two bounded debugger backtraces, detaching between observations."""
    lines = ["Two user-space stack observations; debug symbols and ptrace access vary.",
             "Frame arguments suppressed; attaching temporarily stops the target."]
    with guarded_process(pid, ticks) as guard:
        for index in range(2):
            guard.check()
            if len(list(numeric_entries(guard.path / "task", MAX_THREADS + 1))) > MAX_THREADS:
                raise ValueError("Target exceeds the debugger thread limit")
            result = run_tool(debugger_arguments(pid, ticks, "thread apply all bt 32"), 15)
            guard.check()
            lines.append(f"\nUser-space sample {index + 1}\n{result}")
            if index == 0:
                time.sleep(0.25)
    return "\n".join(lines)


def wait_analysis(pid: int, ticks: int) -> str:
    """Combine thread observations with explicit kernel file-lock dependencies."""
    validate(pid, ticks)
    lock_text = observed(PROC / "locks", 512 * 1024)
    if lock_text == "[unavailable]":
        result = "Kernel file-lock snapshot unavailable."
    else:
        result = describe_locks(lock_text, pid)
    validate(pid, ticks)
    return result + "\n\n" + sample_process(pid, ticks)


def timeout_handler(signum: int, frame: object) -> None:
    """Interrupt stalled read-only collection with an explicit failure."""
    raise RuntimeError("Diagnostic collection exceeded its time limit")


def main() -> int:
    """Dispatch validated, fixed operations; report failures without stack traces."""
    parser = argparse.ArgumentParser()
    parser.add_argument("operation", choices=("search", "sample", "report", "crashes",
                                              "core", "limit", "stacks", "wait", "crash-info",
                                              "crash-dump", "dump-list", "dump-export",
                                              "dump-delete"))
    parser.add_argument("pid", type=int)
    parser.add_argument("ticks", type=int)
    parser.add_argument("argument", nargs="?", default="")
    parser.add_argument("destination", nargs="?", default="")
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, request_cancel)
    signal.signal(signal.SIGINT, request_cancel)
    if args.operation in ("search", "sample", "report", "wait"):
        signal.signal(signal.SIGALRM, timeout_handler)
        signal.alarm(20)
    try:
        if args.operation == "search":
            result = search_files(args.argument)
        elif args.operation == "sample":
            result = sample_process(args.pid, args.ticks)
        elif args.operation == "report":
            result = report(args.pid, args.ticks)
        elif args.operation == "crashes":
            result = list_crashes()
        elif args.operation == "core":
            result = core_dump(args.pid, args.ticks)
        elif args.operation == "limit":
            name, value = args.argument.split("=", 1)
            result = change_limit(args.pid, args.ticks, name, int(value))
        elif args.operation == "stacks":
            result = user_stacks(args.pid, args.ticks)
        elif args.operation == "wait":
            result = wait_analysis(args.pid, args.ticks)
        elif args.operation == "crash-info":
            result = inspect_crash(args.argument)
        elif args.operation == "crash-dump":
            result = retrieve_crash(args.argument)
        elif args.operation == "dump-list":
            result = list_dumps()
        elif args.operation == "dump-export":
            result = export_dump(args.argument, args.destination)
        else:
            result = delete_dump(args.argument)
        check_cancel()
        print(result)
        return 0
    except (OSError, ValueError, IndexError, RuntimeError, subprocess.SubprocessError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
