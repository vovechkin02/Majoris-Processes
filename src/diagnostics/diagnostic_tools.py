"""Process lifetime guards and cancellable execution of trusted diagnostic tools."""

from contextlib import contextmanager
import os
from pathlib import Path
import resource
import select
import signal
import subprocess
import tempfile
import time

MAX_BYTES = 65536
CORE_LIMIT = 512 * 1024 * 1024
TEXT_FILE_LIMIT = 1024 * 1024
_cancel_requested = False


def request_cancel(signum: int, frame: object) -> None:
    """Record cancellation without interrupting subprocess creation or cleanup."""
    global _cancel_requested
    _cancel_requested = True


def check_cancel() -> None:
    """Raise at a safe checkpoint when the caller requested cancellation."""
    if _cancel_requested:
        raise RuntimeError("Diagnostic operation canceled; side effects may remain.")


def cap_child(file_limit: int = CORE_LIMIT) -> None:
    """Restrict permissions and file growth in the external tool process."""
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))


def stop_tool(child: subprocess.Popen) -> None:
    """Terminate the tool's process group, then reap the direct child."""
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    # Do not reap the group leader until after signaling its remaining members.
    # This keeps its numeric PID from being reused during group cleanup.
    time.sleep(0.2)
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    child.wait()


def run_tool(argv: list[str], timeout: int, cwd: str | None = None,
             *, file_limit: int = TEXT_FILE_LIMIT, output_limit: int = MAX_BYTES) -> str:
    """Run fixed arguments without a shell; cancel, time out and reap as a group."""
    check_cancel()
    with tempfile.TemporaryFile() as output:
        child = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
            cwd=cwd, start_new_session=True, preexec_fn=lambda: cap_child(file_limit),
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C", "HOME": "/",
                 "DEBUGINFOD_URLS": "", "SYSTEMD_COLORS": "0"},
        )
        deadline = time.monotonic() + timeout
        try:
            while True:
                check_cancel()
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise RuntimeError("Diagnostic tool exceeded its time limit")
                try:
                    child.wait(timeout=min(0.1, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
            check_cancel()
        except BaseException:
            if child.returncode is None:
                stop_tool(child)
            raise
        output.seek(0)
        text = output.read(output_limit + 1)
        message = text[:output_limit].decode("utf-8", "replace")
        if len(text) > output_limit:
            message += "\n[truncated]"
        if child.returncode:
            raise RuntimeError(message or f"Tool exited with status {child.returncode}")
        return message


def start_ticks(path: Path) -> int:
    """Read the start time from a pinned or ordinary proc directory."""
    with (path / "stat").open("rb") as stream:
        data = stream.read(16384)
    return int(data[data.rindex(b")") + 2:].split()[19])


class ProcessGuard:
    """Own a pidfd and proc directory descriptor for one observed process lifetime.

    Numeric-PID APIs still have a residual race; a pidfd does not reserve the PID.
    """

    def __init__(self, pid: int, ticks: int):
        """Acquire the descriptors and reject other-user and unsafe targets."""
        if pid <= 1 or pid in (os.getpid(), os.getppid()) or ticks < 0:
            raise ValueError("Invalid diagnostic target")
        self.pid = pid
        self.ticks = ticks
        self.path = Path(f"/proc/{pid}")
        self.pidfd = os.pidfd_open(pid)
        try:
            self.directory = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY |
                                     os.O_CLOEXEC | os.O_NOFOLLOW)
            try:
                if os.fstat(self.directory).st_uid != os.getuid():
                    raise PermissionError("Only other current-user processes are supported")
                self.check()
            except BaseException:
                os.close(self.directory)
                raise
        except BaseException:
            os.close(self.pidfd)
            raise

    def check(self) -> None:
        """Confirm the original task is alive and the numeric path still matches."""
        check_cancel()
        poller = select.poll()
        poller.register(self.pidfd, select.POLLIN)
        if poller.poll(0):
            raise ValueError("Process exited")
        pinned = Path(f"/proc/self/fd/{self.directory}")
        info = self.path.stat()
        original = os.fstat(self.directory)
        if ((info.st_dev, info.st_ino) != (original.st_dev, original.st_ino) or
                info.st_uid != os.getuid() or start_ticks(pinned) != self.ticks or
                start_ticks(self.path) != self.ticks or poller.poll(0)):
            raise ValueError("Process lifetime changed")

    def close(self) -> None:
        """Release both owned descriptors exactly once via the context manager."""
        os.close(self.directory)
        os.close(self.pidfd)


@contextmanager
def guarded_process(pid: int, ticks: int):
    """Hold the lifetime guard throughout a potentially intrusive operation."""
    guard = ProcessGuard(pid, ticks)
    try:
        yield guard
    finally:
        guard.close()


def debugger_arguments(pid: int, ticks: int, command: str) -> list[str]:
    """Build a fixed GDB request with a post-attach identity gate.

    No target-controlled commands, auto-loading, init scripts or symbol downloads.
    GDB Python support is required; a failed gate aborts the batch before inspection.
    """
    if command not in ("generate-core-file core", "thread apply all bt 32"):
        raise ValueError("Unsupported debugger operation")
    if pid <= 1 or ticks < 0:
        raise ValueError("Invalid debugger identity")
    gate = (
        "python import gdb; "
        f"p = {pid}; t = {ticks}; "
        "s = open('/proc/%d/stat' % p, 'rb').read(16384); "
        "ok = gdb.selected_inferior().pid == p and "
        "int(s[s.rindex(b')')+2:].split()[19]) == t; "
        "exec(\"if not ok: raise gdb.GdbError('Process lifetime changed after attach')\"); "
        f"gdb.execute({command!r})"
    )
    return ["/usr/bin/gdb", "-nx", "-nh", "-batch", "-iex", "set auto-load off",
            "-iex", "set debuginfod enabled off", "-iex", "set pagination off",
            "-iex", "set print frame-arguments none", "-p", str(pid),
            "-ex", gate, "-ex", "detach"]
