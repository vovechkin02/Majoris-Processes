"""Exercise extended diagnostics with deterministic fixtures and disposable children."""

import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/diagnostics"))
import crash_records
import diagnostic_tools
import diagnostics_main
import dump_store
import wait_locks

BOOT = "1" * 32
CRASH_ID = f"{BOOT}:123:123456789"
CRASH_RECORD = {"_BOOT_ID": BOOT, "COREDUMP_PID": "123",
                "COREDUMP_TIMESTAMP": "123456789", "COREDUMP_COMM": "example"}


def fixture_core(path: Path) -> None:
    """Write a small synthetic ELF core header for storage and export tests."""
    data = bytearray(121)
    data[:7] = b"\x7fELF\x02\x01\x01"
    data[16:18] = b"\x04\x00"
    data[20:24] = (1).to_bytes(4, "little")
    data[32:40] = (64).to_bytes(8, "little")
    data[52:58] = b"\x40\x00\x38\x00\x01\x00"
    data[64:68] = (4).to_bytes(4, "little")
    data[72:80] = (120).to_bytes(8, "little")
    data[96:104] = (1).to_bytes(8, "little")
    path.write_bytes(data)
    path.chmod(0o600)


class DumpStoreTests(unittest.TestCase):
    """Verify private storage, publication, export and bounded cleanup."""

    def setUp(self):
        """Use a temporary state directory, never the real user's storage."""
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        env = patch.dict(os.environ, {"XDG_STATE_HOME": self.folder.name})
        env.start()
        self.addCleanup(env.stop)

    def create_dump(self):
        """Publish a deterministic artifact and return its managed identifier."""
        with dump_store.new_dump() as directory:
            fixture_core(directory / "core")
        return directory.name.replace("pending-", "dump-", 1)

    def test_export_delete(self):
        """Export a private copy and delete only the managed original."""
        identifier = self.create_dump()
        self.assertIn(identifier, dump_store.list_dumps())
        destination = Path(self.folder.name) / "export.core"
        dump_store.export_dump(identifier, str(destination))
        self.assertEqual(stat.S_IMODE(destination.stat().st_mode), 0o600)
        with self.assertRaises(FileExistsError):
            dump_store.export_dump(identifier, str(destination))
        dump_store.delete_dump(identifier)
        self.assertTrue(destination.exists())
        self.assertNotIn(identifier, dump_store.list_dumps())

    def test_invalid_output_cleanup(self):
        """Do not publish partial or non-core ELF files or leave pending artifacts."""
        with self.assertRaises(ValueError):
            with dump_store.new_dump() as directory:
                fixture_core(directory / "core")
                with (directory / "core").open("r+b") as stream:
                    stream.seek(16)
                    stream.write(b"\x02\x00")
        with self.assertRaisesRegex(ValueError, "Truncated ELF core segment"):
            with dump_store.new_dump() as directory:
                fixture_core(directory / "core")
                with (directory / "core").open("r+b") as stream:
                    stream.truncate(120)
        self.assertEqual(list(dump_store.store_root().glob("pending-*")), [])

    def test_path_restrictions(self):
        """Reject traversal, symlink destinations and nonprivate storage entries."""
        identifier = self.create_dump()
        with self.assertRaises(ValueError):
            dump_store.delete_dump("../../other")
        target = Path(self.folder.name) / "existing"
        target.write_text("preserve")
        link = Path(self.folder.name) / "alias"
        link.symlink_to(target)
        with self.assertRaises(FileExistsError):
            dump_store.export_dump(identifier, str(link))
        self.assertEqual(target.read_text(), "preserve")
        entry = dump_store.store_root() / identifier
        entry.chmod(0o755)
        with self.assertRaises(PermissionError):
            dump_store.delete_dump(identifier)

    def test_canceled_export(self):
        """A cancellation after writing data removes the incomplete external file."""
        identifier = self.create_dump()
        destination = Path(self.folder.name) / "cancel.core"
        with patch.object(dump_store, "check_cancel", side_effect=[None, None, RuntimeError("cancel")]):
            with self.assertRaises(RuntimeError):
                dump_store.export_dump(identifier, str(destination))
        self.assertFalse(destination.exists())
        self.assertIn(identifier, dump_store.list_dumps())

    def test_interrupted_entries_and_capacity(self):
        """List and remove pending artifacts and refuse production beyond the cap."""
        root = dump_store.store_root()
        pending = root / "pending-abcdefgh"
        pending.mkdir(mode=0o700)
        self.assertIn(pending.name, dump_store.list_dumps())
        with patch.object(dump_store, "MAX_DUMPS", 1):
            with self.assertRaises(RuntimeError):
                with dump_store.new_dump():
                    self.fail("Unexpected write")
        dump_store.delete_dump(pending.name)
        self.assertFalse(pending.exists())


class CrashAndLockTests(unittest.TestCase):
    """Validate exact crash selection and conservative wait relationships."""

    def test_crash_identity(self):
        """Match boot, PID and timestamp, rejecting missing and duplicate records."""
        with patch.object(crash_records, "journal_records", return_value=[CRASH_RECORD]):
            matches = crash_records.exact_matches(CRASH_ID)
            self.assertEqual(matches, [f"_BOOT_ID={BOOT}", "COREDUMP_PID=123",
                                       "COREDUMP_TIMESTAMP=123456789"])
            self.assertIn(CRASH_ID, crash_records.list_crashes())
            with self.assertRaises(ValueError):
                crash_records.exact_matches("123")
        for records in ([], [CRASH_RECORD, CRASH_RECORD]):
            with patch.object(crash_records, "journal_records", return_value=records):
                with self.assertRaises(ValueError):
                    crash_records.exact_matches(CRASH_ID)

    def test_crash_retrieval(self):
        """Use exact coredumpctl filters and publish only a private completed copy."""
        with tempfile.TemporaryDirectory() as folder:
            with patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
                with patch.object(crash_records, "journal_records", return_value=[CRASH_RECORD]):
                    with patch.object(crash_records, "run_tool") as tool:
                        def produce(argv, timeout, cwd, **kwargs):
                            """Emulate only a successful fixed core extraction."""
                            self.assertIn("--output=core", argv)
                            self.assertIn(f"_BOOT_ID={BOOT}", argv)
                            fixture_core(Path(cwd) / "core")
                            return ""
                        tool.side_effect = produce
                        self.assertIn("Managed dump ID:", crash_records.retrieve_crash(CRASH_ID))
                self.assertEqual(len(list(dump_store.store_root().glob("dump-*"))), 1)

    def test_lock_edges(self):
        """Only matching nested records form dependencies; unknown owners stay unknown."""
        text = ("1: POSIX ADVISORY WRITE 10 00:01:123 0 EOF\n"
                "1: -> POSIX ADVISORY WRITE 20 00:01:123 0 EOF\n"
                "1: -> -> POSIX ADVISORY WRITE 30 00:01:123 0 EOF\n"
                "2: OFDLCK ADVISORY WRITE -1 00:01:456 0 EOF\n"
                "2: -> POSIX ADVISORY WRITE 10 00:01:456 0 EOF\n"
                "2: -> POSIX ADVISORY WRITE 30 00:01:999 0 EOF\n")
        result = wait_locks.describe_locks(text, 30)
        self.assertIn("PID 30 waits on PID 20", result)
        self.assertIn("PID 20 waits on PID 10", result)
        self.assertIn("PID 10 waits on PID unknown (-1)", result)
        self.assertNotIn("999 0 EOF", "\n".join(
            line for line in result.splitlines() if "waits on" in line))


class LifetimeAndCancellationTests(unittest.TestCase):
    """Test pidfd validation, debugger construction and actual tool cancellation."""

    def test_guard_exit_and_debugger_gate(self):
        """A pinned task cannot pass validation after exit; gate precedes stack reads."""
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            ticks = diagnostic_tools.start_ticks(Path(f"/proc/{child.pid}"))
            with diagnostic_tools.guarded_process(child.pid, ticks) as guard:
                guard.check()
                args = diagnostic_tools.debugger_arguments(child.pid, ticks, "thread apply all bt 32")
                self.assertLess(args.index("set auto-load off"), args.index("-p"))
                self.assertIn("gdb.selected_inferior().pid", args[args.index("-ex") + 1])
                child.terminate()
                child.wait(timeout=5)
                with self.assertRaises(ValueError):
                    guard.check()
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()

    def test_user_stack_sampling(self):
        """Two debugger requests use the same validated process identity."""
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            ticks = diagnostic_tools.start_ticks(Path(f"/proc/{child.pid}"))
            with patch.object(diagnostics_main, "run_tool", return_value="frame #0") as tool:
                result = diagnostics_main.user_stacks(child.pid, ticks)
                self.assertEqual(tool.call_count, 2)
                self.assertIn("User-space sample 2", result)
        finally:
            child.terminate()
            child.wait(timeout=5)

    def test_cooperative_cancellation(self):
        """SIGTERM to the helper terminates and reaps its running external tool."""
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / "pid"
            module = str(Path(diagnostic_tools.__file__).parent)
            external = ("import os,time,pathlib; "
                        f"pathlib.Path({str(marker)!r}).write_text(str(os.getpid())); "
                        "time.sleep(30)")
            script = ("import sys,signal; "
                      f"sys.path.insert(0,{module!r}); "
                      "from diagnostic_tools import run_tool,request_cancel; "
                      "signal.signal(signal.SIGTERM,request_cancel); "
                      f"run_tool([sys.executable,'-c',{external!r}],30)")
            helper = subprocess.Popen([sys.executable, "-B", "-c", script],
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                deadline = time.monotonic() + 5
                while not marker.exists() or not marker.read_text():
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(0.02)
                tool_pid = int(marker.read_text())
                helper.send_signal(signal.SIGTERM)
                _, error = helper.communicate(timeout=5)
                self.assertIn(b"canceled", error)
                self.assertNotEqual(helper.returncode, 0)
                self.assertFalse(Path(f"/proc/{tool_pid}").exists())
            finally:
                if helper.poll() is None:
                    helper.terminate()
                    helper.communicate(timeout=5)


if __name__ == "__main__":
    unittest.main()
