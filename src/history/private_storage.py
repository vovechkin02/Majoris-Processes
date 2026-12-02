"""Validate the application-owned directory boundary shared by personal history stores."""

import os
from pathlib import Path
import stat


def validate_directory(directory: Path, write: bool, *, system_reader: bool = False) -> None:
    """Require private directory ownership without following its final symlink.

    Only the fixed system service storage may permit an administrative reader
    with a different effective UID. Never repair an existing directory's mode.
    """
    try:
        info = directory.lstat()
    except FileNotFoundError:
        if not write:
            raise
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = directory.lstat()
    if (not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077 or
            (info.st_uid != os.geteuid() and not (system_reader and not write and
                                                 os.geteuid() == 0))):
        raise PermissionError(f'History directory must be private and owned by the caller: {directory}')
