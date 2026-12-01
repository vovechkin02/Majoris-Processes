"""Validate the native network address adapter against the current namespace."""

import ctypes
import ipaddress
from pathlib import Path
import sys
import unittest


LIBRARY = ""


class NetworkAddressTests(unittest.TestCase):
    """Verify numeric address records and ownership of the native result."""

    def test_numeric_addresses(self) -> None:
        """Every reported address is numeric and every interface exists locally."""
        native = ctypes.CDLL(LIBRARY)
        native.processes_network_addresses.restype = ctypes.c_void_p
        libc = ctypes.CDLL(None)
        libc.free.argtypes = [ctypes.c_void_p]
        libc.free.restype = None
        pointer = native.processes_network_addresses()
        self.assertTrue(pointer)
        try:
            text = ctypes.string_at(pointer).decode("utf-8", errors="replace")
            for line in text.splitlines():
                name, address = line.split("\t", 1)
                self.assertTrue(name)
                self.assertTrue((Path("/sys/class/net") / name).exists())
                ipaddress.ip_address(address.split("%", 1)[0])
        finally:
            libc.free(pointer)


if __name__ == "__main__":
    LIBRARY = sys.argv.pop(1)
    unittest.main()
