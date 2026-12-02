"""Export a clean source ZIP with verified Unix file permissions."""

import argparse
import os
from pathlib import Path
import stat
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_ROOT = 'Majoris-Processes'
EXECUTABLE_SOURCES = ('debian/rules', 'src/system/system_main.py')
GENERATED_DIRECTORIES = {'.git', '__pycache__', '.pytest_cache', '.mypy_cache'}


def validate_source_modes(root: Path) -> None:
    """Reject a source export that stripped required executable permissions."""
    for name in EXECUTABLE_SOURCES:
        path = root / name
        mode = path.lstat().st_mode
        if not stat.S_ISREG(mode) or stat.S_IMODE(mode) != 0o755:
            raise ValueError(f'{name} must be a regular file with mode 0755')


def source_files(root: Path) -> list[Path]:
    """Enumerate source files without bytecode, build trees or redirected paths."""
    def fail(error: OSError) -> None:
        """Do not silently omit a directory that cannot be enumerated."""
        raise error

    files = []
    for directory, directories, names in os.walk(root, onerror=fail):
        parent = Path(directory)
        directories[:] = sorted(name for name in directories
                                if name not in GENERATED_DIRECTORIES and
                                not (parent == root and name.startswith('build')))
        for name in directories:
            if (parent / name).is_symlink():
                raise ValueError(f'Source directory is a symlink: {parent / name}')
        for name in names:
            path = parent / name
            if name in GENERATED_DIRECTORIES or path.suffix in ('.pyc', '.pyo'):
                continue
            mode = path.lstat().st_mode
            if not stat.S_ISREG(mode) or mode & (stat.S_ISUID | stat.S_ISGID):
                raise ValueError(f'Unsafe source file: {path}')
            files.append(path)
    return sorted(files)


def archive_source(root: Path, destination: Path) -> int:
    """Publish a new verified archive without replacing an existing destination.

    The checkout must be trusted and stable for the duration of the export.
    """
    root = root.resolve(strict=True)
    destination = destination.absolute()
    if destination.parent.resolve().is_relative_to(root):
        raise ValueError('Archive destination must be outside the source directory')
    validate_source_modes(root)
    files = source_files(root)
    expected = {f'{ARCHIVE_ROOT}/{path.relative_to(root).as_posix()}': path
                for path in files}
    with tempfile.NamedTemporaryFile(dir=destination.parent, suffix='.zip',
                                     delete=False) as temporary:
        staging = Path(temporary.name)
    try:
        with ZipFile(staging, 'w', compression=ZIP_DEFLATED, compresslevel=9) as archive:
            for name, path in expected.items():
                archive.write(path, name)
        with ZipFile(staging) as archive:
            if archive.testzip() is not None or sorted(archive.namelist()) != sorted(expected):
                raise ValueError('Source ZIP integrity or membership check failed')
            for entry in archive.infolist():
                mode = expected[entry.filename].stat().st_mode
                if entry.create_system != 3 or entry.external_attr >> 16 != mode:
                    raise ValueError(f'ZIP did not preserve Unix mode: {entry.filename}')
        staging.chmod(0o644)
        os.link(staging, destination)
    finally:
        staging.unlink(missing_ok=True)
    return len(files)


def main() -> int:
    """Export the current checkout using the validated source archive contract."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    args = parser.parse_args()
    try:
        count = archive_source(ROOT, args.destination)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Source export failed: {error}\n')
    print(f'Verified source ZIP: {count} files')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
