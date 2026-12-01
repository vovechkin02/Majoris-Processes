"""Stage an explicitly verified local Processes package into a live-build tree."""

import argparse
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys

from check_package import check_deb, version


def digest(path: Path) -> str:
    """Compute SHA-256 incrementally without reading the complete package into memory."""
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def stage(package: Path, builder: Path, expected: str, architecture: str) -> Path:
    """Verify and copy one build artifact, refusing conflicting staged versions."""
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("Provide the trusted lowercase SHA-256 of the built package")
    if not (builder / "config").is_dir():
        raise ValueError("Not a configured live-build tree: config directory missing")
    if digest(package) != expected:
        raise ValueError("Package SHA-256 does not match the trusted build digest")
    check_deb(package, architecture)
    target = builder / "config/packages.chroot"
    target.mkdir(exist_ok=True)
    if not target.resolve().is_relative_to(builder.resolve()):
        raise ValueError("Package directory escapes the live-build tree")
    destination = target / f"majoris-processes_{version()}_{architecture}.deb"
    for other in target.glob("majoris-processes_*.deb"):
        if other != destination or other.is_symlink() or digest(other) != expected:
            raise ValueError(f"Conflicting staged package: {other}")
    if not destination.exists():
        try:
            with package.open("rb") as source, destination.open("xb") as output:
                shutil.copyfileobj(source, output)
            if digest(destination) != expected:
                raise ValueError("Staged package changed during copy")
        except FileExistsError:
            raise ValueError("Destination appeared during staging") from None
        except (OSError, ValueError):
            destination.unlink(missing_ok=True)
            raise
    return destination


def main() -> int:
    """Stage only the requested, hash-pinned artifact; never execute the ISO build."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("builder", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--architecture", default="amd64")
    args = parser.parse_args()
    try:
        result = stage(args.package.resolve(), args.builder.resolve(), args.sha256,
                       args.architecture)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"ISO staging failed: {error}", file=sys.stderr)
        return 1
    print(f"Staged {result}; run the existing live-build workflow separately.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
