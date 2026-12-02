"""Resolve conservative desktop-entry evidence without executing desktop commands."""

import configparser
import os
from pathlib import Path
import re
import stat

MAX_ENTRY_BYTES = 65536
MAX_AUTOSTART_ENTRIES = 256


def desktop_entry(path: Path) -> dict[str, str] | None:
    """Read a bounded regular desktop entry; reject malformed or hidden entries."""
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        with os.fdopen(descriptor, 'rb') as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                return None
            data = stream.read(MAX_ENTRY_BYTES + 1)
        if len(data) > MAX_ENTRY_BYTES:
            return None
        parser = configparser.ConfigParser(interpolation=None, strict=True)
        parser.optionxform = str
        parser.read_string(data.decode('utf-8'))
        entry = dict(parser['Desktop Entry'])
        if entry.get('Type') == 'Application' and entry.get('Hidden') != 'true':
            return entry
    except (OSError, UnicodeError, KeyError, configparser.Error, ValueError):
        return None
    return None


def scope_desktop_id(path: str, uid: int) -> str | None:
    """Recognize a desktop ID encoded in the owner's systemd application unit."""
    prefix = f'/user.slice/user-{uid}.slice/user@{uid}.service/'
    if not path.startswith(prefix):
        return None
    for part in path[len(prefix):].split('/'):
        match = re.fullmatch(
            r'app-(?:(?:gnome|flatpak)-)?(.+?)(?:-[0-9a-fA-F]+\.scope|@[^/]+\.service)',
            part,
        )
        if match:
            name = match[1].replace(r'\x2d', '-')
            if re.fullmatch(r'[A-Za-z0-9_.-]{1,247}', name) and name not in ('.', '..'):
                return name + '.desktop'
    return None


def application_roots(uid: int) -> list[Path]:
    """Use personal XDG roots only for the caller, never another user's home."""
    roots = []
    if uid == os.getuid():
        home = os.environ.get('XDG_DATA_HOME') or str(Path.home() / '.local/share')
        if home.startswith('/'):
            roots.append(Path(home) / 'applications')
        roots.append(Path.home() / '.local/share/flatpak/exports/share/applications')
        values = os.environ.get('XDG_DATA_DIRS') or '/usr/local/share:/usr/share'
        roots.extend(Path(value) / 'applications' for value in values.split(':')
                     if value.startswith('/'))
    else:
        roots.extend((Path('/usr/local/share/applications'), Path('/usr/share/applications')))
    roots.append(Path('/var/lib/flatpak/exports/share/applications'))
    return list(dict.fromkeys(roots))[:32]


def installed_desktop_id(path: str, uid: int, roots: list[Path]) -> str | None:
    """Match a scope ID to an effective installed entry; never guess from executable name."""
    desktop_id = scope_desktop_id(path, uid)
    if desktop_id is None:
        return None
    for root in roots:
        candidate = root / desktop_id
        if candidate.exists() or candidate.is_symlink():
            return desktop_id if desktop_entry(candidate) is not None else None
    return None


def autostart_executables(roots: list[Path]) -> dict[tuple[str, tuple[str, ...]], list[str]]:
    """Index unique eligible literal absolute executables in effective XDG startup entries."""
    result = {}
    seen = set()
    desktop = set(os.environ.get('XDG_CURRENT_DESKTOP', '').split(':')) - {''}
    for root in roots[:32]:
        try:
            with os.scandir(root) as children:
                for child in children:
                    if not child.name.endswith('.desktop') or child.name in seen:
                        continue
                    if len(seen) >= MAX_AUTOSTART_ENTRIES:
                        # Ambiguity cannot be resolved with an incomplete inventory.
                        return {}
                    seen.add(child.name)
                    path = Path(child.path)
                    entry = desktop_entry(path)
                    if (entry is None or entry.get('X-GNOME-Autostart-enabled') == 'false'
                            or entry.get('DBusActivatable') == 'true'
                            or entry.get('AutostartCondition') or entry.get('TryExec')):
                        continue
                    if entry.get('OnlyShowIn') and not desktop.intersection(
                            entry['OnlyShowIn'].split(';')):
                        continue
                    if entry.get('NotShowIn') and (not desktop or desktop.intersection(
                            entry['NotShowIn'].split(';'))):
                        continue
                    arguments = entry.get('Exec', '').split()
                    if (not arguments or not re.fullmatch(r'/[A-Za-z0-9_./+:-]+', arguments[0])
                            or any(not re.fullmatch(r'[A-Za-z0-9_./+=:@,-]+', argument)
                                   for argument in arguments[1:])):
                        continue
                    key = (os.path.realpath(arguments[0]), tuple(arguments[1:]))
                    result.setdefault(key, []).append(str(path))
        except FileNotFoundError:
            continue
        except OSError:
            return {}
    return result


def caller_owned(directory: Path, uid: int) -> bool:
    """Require caller ownership and all four matching Linux UID credentials."""
    if uid != os.getuid():
        return False
    try:
        if directory.stat().st_uid != uid:
            return False
        with (directory / 'status').open('rb') as stream:
            data = stream.read(MAX_ENTRY_BYTES + 1)
        if len(data) > MAX_ENTRY_BYTES:
            return False
        fields = [line.split()[1:] for line in data.splitlines() if line.startswith(b'Uid:')]
        return fields == [[str(uid).encode()] * 4]
    except OSError:
        return False


def launcher_desktop_id(directory: Path, pid: int, uid: int, roots: list[Path]) -> str | None:
    """Match only caller-owned launch metadata against an effective installed entry.

    Launcher metadata is self-asserted evidence, not an authorization credential.
    Never retain unrelated environment values or inspect another user's environment.
    """
    if not caller_owned(directory, uid):
        return None
    try:
        with (directory / 'environ').open('rb') as stream:
            data = stream.read(MAX_ENTRY_BYTES + 1)
        if len(data) > MAX_ENTRY_BYTES:
            return None
        values = {}
        for field in data.split(b'\0'):
            key, separator, value = field.partition(b'=')
            if separator and key in (b'GIO_LAUNCHED_DESKTOP_FILE',
                                     b'GIO_LAUNCHED_DESKTOP_FILE_PID'):
                if key in values:
                    return None
                values[key] = value
        if values.get(b'GIO_LAUNCHED_DESKTOP_FILE_PID') != str(pid).encode():
            return None
        path = Path(values.get(b'GIO_LAUNCHED_DESKTOP_FILE', b'').decode('utf-8'))
        if not path.is_absolute() or not re.fullmatch(r'[A-Za-z0-9_.-]{1,247}\.desktop', path.name):
            return None
        for root in roots:
            candidate = root / path.name
            if candidate.exists() or candidate.is_symlink():
                if candidate == path and desktop_entry(candidate) and caller_owned(directory, uid):
                    return path.name
                return None
    except (OSError, UnicodeError, ValueError):
        return None
    return None
