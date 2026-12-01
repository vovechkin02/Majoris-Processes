"""Private bounded core storage, explicit export and managed-file cleanup."""

from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import stat
import tempfile

from diagnostic_tools import CORE_LIMIT, check_cancel

MAX_DUMPS = 8
IDENTIFIER = re.compile(r"(?:dump|pending)-[a-zA-Z0-9_]{8}")


def store_root() -> Path:
    """Create a private local state directory; reject unsafe existing paths."""
    state = os.environ.get("XDG_STATE_HOME")
    base = Path(state) if state and Path(state).is_absolute() else Path.home() / ".local/state"
    root = base / "majoris-processes" / "diagnostics"
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    validate_directory(root)
    return root


def validate_directory(path: Path) -> None:
    """Reject symlinks, foreign ownership and group/world access."""
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or
            info.st_mode & 0o077):
        raise PermissionError("Diagnostic storage is not a private directory")


@contextmanager
def locked_store():
    """Serialize production and cleanup without waiting on another window."""
    root = store_root()
    descriptor = os.open(root / ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW |
                         os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(descriptor)
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                info.st_mode & 0o077 or info.st_nlink != 1):
            raise PermissionError("Unsafe diagnostic storage lock")
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError("Another dump operation is active") from error
        yield root
    finally:
        os.close(descriptor)


def managed_entries(root: Path):
    """Enumerate only recognized dump directories, including interrupted writes."""
    for entry in root.iterdir():
        if IDENTIFIER.fullmatch(entry.name):
            yield entry


def resolve_entry(root: Path, identifier: str) -> Path:
    """Resolve a managed identifier without accepting absolute paths or traversal."""
    if not IDENTIFIER.fullmatch(identifier):
        raise ValueError("Enter a managed dump ID from List Managed Dumps")
    path = root / identifier
    validate_directory(path)
    return path


def validate_elf(stream, size: int) -> None:
    """Reject non-core or truncated ELF program tables and file-backed segments."""
    header = stream.read(64)
    if (header[:4] != b"\x7fELF" or header[4] not in (1, 2) or
            header[5] not in (1, 2) or header[6] != 1):
        raise ValueError("Output is not an ELF core file")
    order = "little" if header[5] == 1 else "big"
    is_64 = header[4] == 2
    header_size = 64 if is_64 else 52
    program_size = 56 if is_64 else 32
    offset = int.from_bytes(header[32:40] if is_64 else header[28:32], order)
    sizes = header[52:58] if is_64 else header[40:46]
    if (int.from_bytes(header[16:18], order) != 4 or
            int.from_bytes(header[20:24], order) != 1 or
            int.from_bytes(sizes[:2], order) != header_size or
            int.from_bytes(sizes[2:4], order) != program_size):
        raise ValueError("Output is not a supported ELF core file")
    count = int.from_bytes(sizes[4:6], order)
    if not 0 < count < 65535 or offset < header_size or offset + count * program_size > size:
        raise ValueError("Invalid or unsupported ELF program table")
    stream.seek(offset)
    for _ in range(count):
        check_cancel()
        entry = stream.read(program_size)
        start = int.from_bytes(entry[8:16] if is_64 else entry[4:8], order)
        length = int.from_bytes(entry[32:40] if is_64 else entry[16:20], order)
        if length and start + length > size:
            raise ValueError("Truncated ELF core segment")


@contextmanager
def open_core(path: Path):
    """Open a private regular core without following a symlink or hard link."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    with os.fdopen(descriptor, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or
                info.st_mode & 0o077 or info.st_nlink != 1 or
                not 64 <= info.st_size < CORE_LIMIT):
            raise ValueError("Unsafe, empty or oversized core file")
        validate_elf(stream, info.st_size)
        stream.seek(0)
        yield stream, info


def remove_entry(path: Path) -> None:
    """Remove only the known output file and its now-empty private directory."""
    validate_directory(path)
    (path / "core").unlink(missing_ok=True)
    path.rmdir()


@contextmanager
def new_dump():
    """Create a private pending directory and publish only a successful ELF core."""
    with locked_store() as root:
        if sum(1 for _ in managed_entries(root)) >= MAX_DUMPS:
            raise RuntimeError("Managed dump limit reached; remove an existing dump first")
        directory = Path(tempfile.mkdtemp(prefix="pending-", dir=root))
        try:
            yield directory
            check_cancel()
            with open_core(directory / "core"):
                # The context verifies type, privacy and ELF bounds before publication.
                pass
            final = root / directory.name.replace("pending-", "dump-", 1)
            if final.exists() or final.is_symlink():
                raise RuntimeError("Managed dump ID already exists")
            directory.rename(final)
        except BaseException:
            remove_entry(directory)
            raise


def dump_result(directory: Path) -> str:
    """Return the published identifier and path, not raw memory contents."""
    final = directory.with_name(directory.name.replace("pending-", "dump-", 1))
    return (f"Managed dump ID: {final.name}\nPrivate core file: {final / 'core'}\n"
            "Contains sensitive memory. Export or remove it through Diagnostics.")


def list_dumps() -> str:
    """List managed artifacts, including incomplete files left by abrupt termination."""
    with locked_store() as root:
        lines = [f"Managed storage: {root}", f"Up to {MAX_DUMPS} dumps; 512 MiB per file."]
        for entry in sorted(managed_entries(root)):
            check_cancel()
            try:
                validate_directory(entry)
                info = (entry / "core").lstat()
                if not stat.S_ISREG(info.st_mode):
                    raise ValueError("Not a regular file")
                state = "incomplete" if entry.name.startswith("pending-") else "stored"
                lines.append(f"{entry.name} | {state} | {info.st_size:,} bytes")
            except (OSError, ValueError):
                lines.append(f"{entry.name} | unavailable or incomplete")
        return "\n".join(lines)


def delete_dump(identifier: str) -> str:
    """Remove one managed file, never a systemd original or external export."""
    with locked_store() as root:
        remove_entry(resolve_entry(root, identifier))
    return f"Removed {identifier}. External copies and journal originals are unchanged."


def export_dump(identifier: str, destination: str) -> str:
    """Copy a completed core into a new private file, without overwriting anything."""
    path = Path(destination)
    if not path.is_absolute() or not identifier.startswith("dump-"):
        raise ValueError("Select a completed dump and an absolute local destination")
    with locked_store() as root:
        source = resolve_entry(root, identifier) / "core"
        with open_core(source) as (stream, info):
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                                 os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
            created = os.fstat(descriptor)
            try:
                with os.fdopen(descriptor, "wb") as output:
                    remaining = info.st_size
                    while remaining:
                        check_cancel()
                        block = stream.read(min(1024 * 1024, remaining))
                        if not block:
                            raise RuntimeError("Managed core changed during export")
                        output.write(block)
                        remaining -= len(block)
                    check_cancel()
                    output.flush()
                    os.fsync(output.fileno())
                    check_cancel()
            except BaseException:
                try:
                    current = path.lstat()
                    if (current.st_dev, current.st_ino) == (created.st_dev, created.st_ino):
                        path.unlink()
                except FileNotFoundError:
                    pass
                raise
    return f"Private core exported to {path}. Managed original retained."
