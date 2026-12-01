"""Exercise optional NVIDIA queries against a deterministic ABI fixture."""

import ctypes
from pathlib import Path
import sys
import tempfile
import unittest


LIBRARY = ""


class NvmlAdapterTests(unittest.TestCase):
    """Validate stable serialization and optional metric handling."""

    def test_fixture(self) -> None:
        """Read one complete device twice and distinguish zero from absent data."""
        adapter = ctypes.CDLL(str(Path(LIBRARY).resolve()))
        adapter.processes_nvml_snapshot.restype = ctypes.c_void_p
        libc = ctypes.CDLL(None)
        libc.free.argtypes = [ctypes.c_void_p]
        libc.free.restype = None
        expected = [
            "GPU-fixture", "Fixture GPU", "37", "18", "4096", "8192", "-1",
            "25000", "-1", "-1", "-1", "-1", "0", "-1", "-1", "-1", "0000:03:02.1",
        ]
        for _ in range(2):
            pointer = adapter.processes_nvml_snapshot()
            self.assertTrue(pointer)
            try:
                text = ctypes.string_at(pointer).decode("utf-8")
                self.assertEqual(text.strip().split("\t"), expected)
            finally:
                libc.free(pointer)


    def test_process_fixture(self) -> None:
        """Retain fresh process samples, rejecting stale and invalid PIDs or metrics."""
        adapter = ctypes.CDLL(str(Path(LIBRARY).resolve()))
        adapter.processes_nvml_process_snapshot.argtypes = [ctypes.c_ulonglong]
        adapter.processes_nvml_process_snapshot.restype = ctypes.c_void_p
        libc = ctypes.CDLL(None)
        libc.free.argtypes = [ctypes.c_void_p]
        pointer = adapter.processes_nvml_process_snapshot(100)
        self.assertTrue(pointer)
        try:
            self.assertEqual(ctypes.string_at(pointer).decode().strip().split("\t"),
                             ["GPU-fixture", "42", "105", "23", "0", "-1", "16"])
        finally:
            libc.free(pointer)

    def test_memory_fixture(self) -> None:
        """Validate the v3 ABI, unavailable sentinel, and overlapping list observations."""
        adapter = ctypes.CDLL(str(Path(LIBRARY).resolve()))
        adapter.processes_nvml_memory_snapshot.restype = ctypes.c_void_p
        libc = ctypes.CDLL(None)
        libc.free.argtypes = [ctypes.c_void_p]
        pointer = adapter.processes_nvml_memory_snapshot()
        self.assertTrue(pointer)
        try:
            self.assertEqual(ctypes.string_at(pointer).decode().splitlines(),
                             ["GPU-fixture\t42\t0\t0\t4096"] * 2)
        finally:
            libc.free(pointer)

    def test_smbios_memory(self) -> None:
        """Decode capacity, configured speed, empty slots and malformed type 17 records."""
        adapter = ctypes.CDLL(str(Path(LIBRARY).resolve()))
        adapter.processes_smbios_memory.argtypes = [ctypes.c_char_p]
        adapter.processes_smbios_memory.restype = ctypes.c_void_p
        libc = ctypes.CDLL(None)
        libc.free.argtypes = [ctypes.c_void_p]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "raw"
            data = bytearray(34)
            data[0:4] = bytes((17, 34, 42, 0))
            data[12:14] = (8192).to_bytes(2, "little")
            data[16:19] = bytes((1, 2, 26))
            data[21:23] = (3200).to_bytes(2, "little")
            data[23] = 3
            data[26] = 4
            data[32:34] = (2666).to_bytes(2, "little")
            strings = b"DIMM0\0BANK0\0Vendor\0Part\0\0"
            path.write_bytes(data + strings)
            pointer = adapter.processes_smbios_memory(str(path).encode())
            self.assertTrue(pointer)
            try:
                fields = ctypes.string_at(pointer).decode().split("\t")
                self.assertEqual(fields, ["42", str(8 * 1024**3), "3200", "2666", "26",
                                          "DIMM0", "BANK0", "Vendor", "Part"])
            finally:
                libc.free(pointer)
            data[12:14] = b"\0\0"
            path.write_bytes(data + strings)
            pointer = adapter.processes_smbios_memory(str(path).encode())
            self.assertTrue(pointer)
            try:
                self.assertEqual(ctypes.string_at(pointer).decode().split("\t")[1], "0")
            finally:
                libc.free(pointer)
            path.write_bytes(data[:20])
            self.assertFalse(adapter.processes_smbios_memory(str(path).encode()))

    def test_xe_invalid_device(self) -> None:
        """Reject malformed PCI identities and absent PMUs without opening a render node."""
        adapter = ctypes.CDLL(str(Path(LIBRARY).resolve()))
        adapter.processes_xe_peak.argtypes = [ctypes.c_char_p]
        adapter.processes_xe_peak.restype = ctypes.c_double
        for value in (b"../xe", b"0000:00:02.X", b"", None, b"ffff:ff:ff.7"):
            self.assertEqual(adapter.processes_xe_peak(value), -1.0)

    def test_i915_invalid_device(self) -> None:
        """Reject invalid PCI identities without opening any PMU event."""
        adapter = ctypes.CDLL(str(Path(LIBRARY).resolve()))
        adapter.processes_i915_peak.argtypes = [ctypes.c_char_p]
        adapter.processes_i915_peak.restype = ctypes.c_double
        for value in (b"../i915", b"0000:00:02.X", b"", None):
            self.assertEqual(adapter.processes_i915_peak(value), -1.0)


if __name__ == "__main__":
    LIBRARY = sys.argv.pop(1)
    unittest.main()
