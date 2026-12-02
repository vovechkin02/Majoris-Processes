"""Bounded, read-only Linux observation primitives shared by system providers."""

import os
from pathlib import Path
import time

MAX_READ_BYTES = 4 * 1024 * 1024


class Budget:
    """Track deadlines and incomplete coverage without turning missing data into zero."""

    def __init__(self, seconds: float = 8.0):
        """Start a monotonic observation deadline and an ordered warning inventory."""
        self.deadline = time.monotonic() + seconds
        self.warnings: set[str] = set()

    def available(self) -> bool:
        """Return whether collection can continue, recording deadline truncation."""
        if time.monotonic() >= self.deadline:
            self.warnings.add('Collection deadline reached; coverage is partial')
            return False
        return True

    def read(self, path: Path, maximum: int = MAX_READ_BYTES) -> str | None:
        """Read a bounded kernel record or return unavailable on access or size failure."""
        if not self.available():
            return None
        try:
            with path.open('rb') as stream:
                data = stream.read(maximum + 1)
            if len(data) <= maximum:
                return data.decode('utf-8', errors='replace')
            self.warnings.add('Oversized kernel records omitted')
        except OSError:
            pass
        return None

    def number(self, path: Path) -> int | None:
        """Read a nonnegative scalar without accepting an invalid or absent counter."""
        text = self.read(path, 4096)
        return unsigned(text.strip()) if text is not None else None


def unsigned(value: str) -> int | None:
    """Parse a bounded unsigned decimal kernel counter."""
    if value.isascii() and value.isdecimal() and len(value) <= 20:
        number = int(value)
        if number < 2**64:
            return number
    return None


def delta(before: int | None, after: int | None) -> int | None:
    """Return a monotonic counter difference, refusing resets and absent samples."""
    if before is None or after is None or after < before:
        return None
    return after - before


def entries(path: Path, budget: Budget, limit: int) -> list[Path]:
    """Enumerate a bounded directory without reading an unbounded list first."""
    result = []
    try:
        with os.scandir(path) as children:
            for child in children:
                if not budget.available() or len(result) >= limit:
                    budget.warnings.add('Directory inventory truncated')
                    break
                result.append(Path(child.path))
    except OSError:
        budget.warnings.add('Some inventory directories are inaccessible')
    return sorted(result)


def metric(resource: str, name: str, value: object, unit: str = '',
           detail: str = '') -> dict:
    """Construct the common scalar metric row with explicit units and provenance."""
    return {'resource': resource, 'metric': name, 'value': value,
            'unit': unit, 'detail': detail}
