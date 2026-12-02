"""Read and atomically replace only the caller's validated personal health configuration."""

import json
import os
from pathlib import Path
import stat
import tempfile

from health import configuration, validate_configuration


def personal_path() -> Path:
    """Resolve the same personal configuration path used by the monitor."""
    base = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    if not base.is_absolute():
        raise ValueError('XDG_CONFIG_HOME must be absolute')
    return base / 'majoris-processes/alerts.json'


def check_path(path: Path) -> None:
    """Reject symlinks, shared writable files and foreign-owned configuration directories."""
    if path.parent.exists() or path.parent.is_symlink():
        directory = path.parent.lstat()
        if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != os.geteuid()
                or directory.st_mode & 0o022):
            raise PermissionError('Unsafe personal configuration directory')
    if path.exists() or path.is_symlink():
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_nlink != 1 or info.st_mode & 0o022):
            raise PermissionError('Unsafe personal health configuration')


def load(path: Path) -> dict:
    """Return the complete effective configuration including default rules and budgets."""
    check_path(path)
    targets = {}
    retention, rules = configuration(path, targets)
    return {'retention_seconds': {str(key): value for key, value in retention.items()},
            'rules': rules, 'collection': targets}


def save(path: Path, data: bytes) -> dict:
    """Validate bounded JSON before replacing the personal file with a private atomic write."""
    if len(data) > 65536:
        raise ValueError('Health configuration is too large')
    config = json.loads(data)
    validate_configuration(config)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    check_path(path)
    payload = json.dumps(config, indent=2, ensure_ascii=True, allow_nan=False) + '\n'
    if len(payload.encode()) > 65536:
        raise ValueError('Formatted health configuration is too large')
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                         prefix='.alerts-', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return load(path)
