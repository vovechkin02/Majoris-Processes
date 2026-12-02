"""Verify the restricted signal protocol and native operations on disposable children."""

import ctypes
import errno
import os
import resource
import select
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


HELPER = ""
LIBRARY = ""


def read_stat(pid: int) -> list[str]:
    """Read fields starting at process state, accounting for parentheses in comm."""
    text = Path(f"/proc/{pid}/stat").read_text()
    return text[text.rindex(")") + 2 :].split()


def await_state(pid: int, stopped: bool) -> None:
    """Wait for a disposable child to reach or leave a stopped state."""
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        if (read_stat(pid)[0] == "T") == stopped:
            return
        time.sleep(0.01)
    raise AssertionError(f"PID {pid} did not reach expected stopped={stopped}")


class NativeActionTests(unittest.TestCase):
    """Exercise only child PIDs created and owned by the test process."""

    def setUp(self) -> None:
        """Start a child and establish its lifetime identity and library contracts."""
        self.child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        self.addCleanup(self.cleanup_child)
        self.pid = self.child.pid
        self.start = int(read_stat(self.pid)[19])
        self.native = ctypes.CDLL(LIBRARY)
        for name in ("processes_signal", "processes_set_nice", "processes_set_efficiency"):
            function = getattr(self.native, name)
            function.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_int]
            function.restype = ctypes.c_int
        self.native.processes_set_affinity.argtypes = [
            ctypes.c_int,
            ctypes.c_uint64,
            ctypes.c_char_p,
        ]
        self.native.processes_set_affinity.restype = ctypes.c_int

    def test_io_priority(self) -> None:
        """Apply a best-effort priority only to the owned disposable child."""
        function = self.native.processes_set_io_priority
        function.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_int, ctypes.c_int]
        function.restype = ctypes.c_int
        self.assertEqual(function(self.pid, self.start, 1, 0), errno.EINVAL)
        self.assertEqual(function(self.pid, self.start, 2, 8), errno.EINVAL)
        self.assertEqual(function(self.pid, self.start + 1, 2, 4), errno.ESRCH)
        result = function(self.pid, self.start, 2, 6)
        if result in (errno.ENOSYS, errno.EPERM, errno.EOPNOTSUPP):
            self.skipTest('Kernel or sandbox does not support I/O scheduling changes')
        self.assertEqual(result, 0)
        getter = self.native.processes_get_io_priority
        getter.argtypes = [ctypes.c_int, ctypes.c_uint64]
        getter.restype = ctypes.c_int
        self.assertEqual(getter(self.pid, self.start) >> 13, 2)
        self.assertEqual(getter(self.pid, self.start) & 7, 6)
        self.assertEqual(getter(self.pid, self.start + 1), -1)
        self.assertEqual(function(self.pid, self.start, 3, 0), 0)
        self.assertEqual(getter(self.pid, self.start) >> 13, 3)

    def test_non_realtime_scheduler(self) -> None:
        """Apply batch policy to a disposable child and reject stale or real-time requests."""
        function = self.native.processes_set_scheduler
        function.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_int]
        function.restype = ctypes.c_int
        self.assertEqual(function(self.pid, self.start, os.SCHED_FIFO), errno.EINVAL)
        self.assertEqual(function(self.pid, self.start + 1, os.SCHED_BATCH), errno.ESRCH)
        result = function(self.pid, self.start, os.SCHED_BATCH)
        if result in (errno.EPERM, errno.EACCES, errno.EOPNOTSUPP):
            self.skipTest('Kernel or sandbox denied batch scheduling')
        self.assertEqual(result, 0)
        self.assertEqual(os.sched_getscheduler(self.pid), os.SCHED_BATCH)
        self.assertEqual(function(self.pid, self.start, os.SCHED_OTHER), 0)

    def test_realtime_restrictions(self) -> None:
        """Check invalid priority, stale identity and harmless ordinary-policy restoration."""
        function = self.native.processes_set_realtime
        function.argtypes = [ctypes.c_int, ctypes.c_uint64, ctypes.c_int, ctypes.c_int]
        function.restype = ctypes.c_int
        self.assertEqual(function(self.pid, self.start, os.SCHED_FIFO, 11), errno.EINVAL)
        self.assertEqual(function(self.pid, self.start, os.SCHED_RR, 0), errno.EINVAL)
        if os.getuid() != 0:
            self.assertEqual(function(self.pid, self.start + 1, os.SCHED_RR, 1), errno.ESRCH)
        else:
            self.assertEqual(function(self.pid, self.start + 1, os.SCHED_RR, 1), errno.EPERM)
        _, hard = resource.prlimit(self.pid, resource.RLIMIT_RTTIME)
        if hard == resource.RLIM_INFINITY or hard > 1000000:
            self.assertEqual(function(self.pid, self.start, os.SCHED_RR, 1), errno.EPERM)
        self.assertEqual(function(1, 1, os.SCHED_FIFO, 1), errno.EPERM)
        self.assertEqual(function(self.pid, self.start, os.SCHED_OTHER, 0), 0)

    def test_clock_ticks(self) -> None:
        """Verify the accounting divisor against the host's POSIX clock rate."""
        self.native.processes_clock_ticks.restype = ctypes.c_long
        self.assertEqual(self.native.processes_clock_ticks(), os.sysconf("SC_CLK_TCK"))

    def cleanup_child(self) -> None:
        """Reap the child even after a failing assertion or suspension."""
        if self.child.poll() is None:
            self.child.kill()
        self.child.wait(timeout=5)

    def invoke_helper(self, pid: int, start: int, action: int) -> subprocess.CompletedProcess:
        """Invoke the unprivileged test helper using the real installed argument protocol."""
        return subprocess.run(
            [HELPER, str(pid), str(start), str(action)],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )

    def test_signal_lifecycle(self) -> None:
        """Suspend, resume and terminate exactly the child lifetime via pidfd."""
        self.assertEqual(self.invoke_helper(self.pid, self.start, 2).returncode, 0)
        await_state(self.pid, True)
        self.assertEqual(self.invoke_helper(self.pid, self.start, 3).returncode, 0)
        await_state(self.pid, False)
        self.assertEqual(self.invoke_helper(self.pid, self.start, 0).returncode, 0)
        self.assertEqual(self.child.wait(timeout=5), -15)

    def test_force_stop(self) -> None:
        """Force-stop a separate disposable child without involving a shell."""
        self.assertEqual(self.invoke_helper(self.pid, self.start, 1).returncode, 0)
        self.assertEqual(self.child.wait(timeout=5), -9)

    def test_rejected_targets(self) -> None:
        """Reject stale lifetimes, PID 1, invalid action tokens and invalid arguments."""
        self.assertNotEqual(self.invoke_helper(self.pid, self.start + 1, 1).returncode, 0)
        self.assertNotEqual(self.invoke_helper(1, 1, 1).returncode, 0)
        self.assertEqual(self.invoke_helper(self.pid, self.start, 4).returncode, 2)
        result = subprocess.run(
            [HELPER, "-1", str(self.start), "1"], capture_output=True, timeout=5
        )
        self.assertEqual(result.returncode, 2)
        self.assertIsNone(self.child.poll())
        self.assertEqual(self.native.processes_signal(self.pid, self.start + 1, 1), errno.ESRCH)

    def test_scheduling(self) -> None:
        """Apply a lower priority and valid affinity; reject malformed or stale requests."""
        current = os.getpriority(os.PRIO_PROCESS, self.pid)
        value = min(19, current + 1)
        self.assertEqual(self.native.processes_set_nice(self.pid, self.start, value), 0)
        self.assertEqual(os.getpriority(os.PRIO_PROCESS, self.pid), value)
        self.assertEqual(self.native.processes_set_nice(self.pid, self.start, 20), errno.EINVAL)
        self.assertEqual(
            self.native.processes_set_nice(self.pid, self.start + 1, value), errno.ESRCH
        )
        cpu = min(os.sched_getaffinity(self.pid))
        self.assertEqual(
            self.native.processes_set_affinity(self.pid, self.start, str(cpu).encode()), 0
        )
        self.assertEqual(os.sched_getaffinity(self.pid), {cpu})
        for malformed in (b"", b"1-0", b"-1", b"1,", b"8192", b"1,,2", b" 1"):
            with self.subTest(malformed=malformed):
                self.assertEqual(
                    self.native.processes_set_affinity(self.pid, self.start, malformed),
                    errno.EINVAL,
                )
        self.assertEqual(os.sched_getaffinity(self.pid), {cpu})

    def test_thread_group(self) -> None:
        """Apply scheduling to every observed thread of a stable disposable child."""
        code = ("import threading,time; "
                "[threading.Thread(target=time.sleep,args=(60,),daemon=True).start() "
                "for _ in range(3)]; print('ready',flush=True); time.sleep(60)")
        child = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE)
        try:
            self.assertIsNotNone(child.stdout)
            self.assertTrue(select.select([child.stdout], [], [], 5)[0])
            self.assertEqual(child.stdout.readline(), b"ready\n")
            task = Path(f"/proc/{child.pid}/task")
            tids = [int(item.name) for item in task.iterdir()]
            self.assertGreaterEqual(len(tids), 4)
            start = int(read_stat(child.pid)[19])
            value = min(19, max(os.getpriority(os.PRIO_PROCESS, tid) for tid in tids) + 1)
            self.assertEqual(self.native.processes_set_nice(child.pid, start, value), 0)
            self.assertTrue(all(os.getpriority(os.PRIO_PROCESS, tid) == value for tid in tids))
            cpu = min(os.sched_getaffinity(child.pid))
            self.assertEqual(self.native.processes_set_affinity(
                child.pid, start, str(cpu).encode()), 0)
            self.assertTrue(all(os.sched_getaffinity(tid) == {cpu} for tid in tids))
            self.assertEqual(self.native.processes_set_efficiency(child.pid, start, 1), 0)
            self.assertTrue(all(os.sched_getscheduler(tid) == os.SCHED_IDLE for tid in tids))
        finally:
            child.kill()
            child.wait(timeout=5)
            if child.stdout is not None:
                child.stdout.close()

    def test_metadata_decoders(self) -> None:
        """Decode native-endian socket words and ELF architecture without executing inputs."""
        libc = ctypes.CDLL(None)
        libc.free.argtypes = [ctypes.c_void_p]
        libc.free.restype = None
        endpoint = self.native.processes_socket_endpoint
        architecture = self.native.processes_executable_architecture
        for function in (endpoint, architecture):
            function.argtypes = [ctypes.c_char_p]
            function.restype = ctypes.c_void_p
        ipv4 = int.from_bytes(bytes([127, 0, 0, 1]), sys.byteorder)
        ipv6 = int.from_bytes(bytes([0, 0, 0, 1]), sys.byteorder)
        for field, expected in ((f"{ipv4:08X}:01BB", "127.0.0.1:443"),
                                (f"{'0'*24}{ipv6:08X}:0050", "[::1]:80")):
            pointer = endpoint(field.encode())
            self.assertTrue(pointer)
            try:
                self.assertEqual(ctypes.string_at(pointer).decode(), expected)
            finally:
                libc.free(pointer)
        self.assertFalse(endpoint(b"0100007F:ZZZZ"))
        self.assertFalse(endpoint(b"short"))
        with tempfile.TemporaryDirectory() as directory:
            binary = Path(directory) / "fixture"
            for endian, marker, machine, expected in (("little", 1, 62, "x86-64"),
                                                       ("big", 2, 183, "AArch64")):
                header = bytearray(20)
                header[:6] = b"\x7fELF" + bytes([2, marker])
                header[18:20] = machine.to_bytes(2, endian)
                binary.write_bytes(header)
                pointer = architecture(os.fsencode(binary))
                self.assertTrue(pointer)
                try:
                    self.assertIn(expected, ctypes.string_at(pointer).decode())
                finally:
                    libc.free(pointer)
            binary.write_bytes(b"not an ELF")
            self.assertFalse(architecture(os.fsencode(binary)))

    def test_efficiency(self) -> None:
        """Set idle scheduling and either restore normal or report a kernel permission denial."""
        self.assertEqual(self.native.processes_set_efficiency(self.pid, self.start, 1), 0)
        self.assertEqual(os.sched_getscheduler(self.pid), os.SCHED_IDLE)
        result = self.native.processes_set_efficiency(self.pid, self.start, 0)
        if result == 0:
            self.assertEqual(os.sched_getscheduler(self.pid), os.SCHED_OTHER)
        else:
            self.assertIn(result, (errno.EPERM, errno.EACCES))
            self.assertEqual(os.sched_getscheduler(self.pid), os.SCHED_IDLE)


if __name__ == "__main__":
    HELPER = sys.argv.pop(1)
    LIBRARY = sys.argv.pop(1)
    unittest.main()
