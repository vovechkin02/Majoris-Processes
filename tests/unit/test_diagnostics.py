"""Exercise diagnostic behavior against disposable processes and isolated files."""

import os
from pathlib import Path
import resource
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src/diagnostics"))
import diagnostics_main as diagnostics


class DiagnosticsTests(unittest.TestCase):
    """Verify bounded reads, process identity, searches and limit operations."""

    def test_bounded_read(self):
        """Truncation is visible rather than silently losing data."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "data"
            path.write_text("abcdef")
            self.assertEqual(diagnostics.read_text(path, 3), "abc\n[truncated]")

    def test_identity(self):
        """A mismatched start time is rejected."""
        pid = os.getpid()
        ticks = diagnostics.start_ticks(Path("/proc") / str(pid))
        self.assertEqual(diagnostics.validate(pid, ticks).name, str(pid))
        with self.assertRaises(ValueError):
            diagnostics.validate(pid, ticks + 1)

    def test_open_file_identity(self):
        """An alias to the same inode finds an open descriptor."""
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "original"
            path.touch()
            alias = Path(folder) / "alias"
            os.link(path, alias)
            with path.open() as stream:
                result = diagnostics.search_files(str(alias))
                self.assertIn(f"/ {stream.fileno()} / {str(path)!r}", result)

    def test_sampling(self):
        """Thread observations contain five samples and do not claim lock chains."""
        pid = os.getpid()
        ticks = diagnostics.start_ticks(Path("/proc") / str(pid))
        result = diagnostics.sample_process(pid, ticks)
        self.assertIn("Sample 5", result)
        self.assertIn(f"TID {pid}", result)
        self.assertIn("not a reconstructed", result)

    def test_report(self):
        """Report excludes environment and command line paths."""
        pid = os.getpid()
        ticks = diagnostics.start_ticks(Path("/proc") / str(pid))
        result = diagnostics.report(pid, ticks)
        self.assertIn(f"/proc/{pid}/limits:", result)
        self.assertNotIn(f"/proc/{pid}/environ:", result)
        self.assertNotIn(f"/proc/{pid}/cmdline:", result)

    def test_limit(self):
        """Change a disposable child's soft limit without changing the hard limit."""
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            ticks = diagnostics.start_ticks(Path("/proc") / str(child.pid))
            soft, hard = resource.prlimit(child.pid, resource.RLIMIT_NOFILE)
            value = min(soft, 128) if soft != resource.RLIM_INFINITY else 128
            diagnostics.change_limit(child.pid, ticks, "nofile", value)
            self.assertEqual(resource.prlimit(child.pid, resource.RLIMIT_NOFILE),
                             (value, hard))
            stack, stack_hard = resource.prlimit(child.pid, resource.RLIMIT_STACK)
            target = min(stack, 1024 * 1024) if stack != resource.RLIM_INFINITY else 1024 * 1024
            diagnostics.change_limit(child.pid, ticks, "stack", target)
            self.assertEqual(resource.prlimit(child.pid, resource.RLIMIT_STACK),
                             (target, stack_hard))
            with self.assertRaises(ValueError):
                diagnostics.change_limit(child.pid, ticks + 1, "nofile", value)
            with self.assertRaises(ValueError):
                diagnostics.change_limit(child.pid, ticks, "invalid", value)
        finally:
            child.terminate()
            child.wait(timeout=5)

    def test_core_failure_cleanup(self):
        """A failed debugger leaves neither a partial core nor a private directory."""
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            ticks = diagnostics.start_ticks(Path("/proc") / str(child.pid))
            with tempfile.TemporaryDirectory() as folder:
                with patch.dict(os.environ, {"XDG_STATE_HOME": folder}):
                    with patch.object(diagnostics, "run_tool", side_effect=RuntimeError("failed")):
                        with self.assertRaises(RuntimeError):
                            diagnostics.core_dump(child.pid, ticks)
                    store = Path(folder) / "majoris-processes/diagnostics"
                    self.assertEqual(list(store.glob("pending-*")), [])
                    self.assertEqual(list(store.glob("dump-*")), [])
        finally:
            child.terminate()
            child.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()
