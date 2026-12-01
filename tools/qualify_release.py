"""Build, run mandatory tests, and verify staged installation on Debian 13."""

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from check_package import ROOT, check_payload, version


def run(arguments: list[str], *, timeout: int = 900,
        env: dict[str, str] | None = None) -> None:
    """Run a release step without a shell; stop immediately on failure."""
    print("Running:", " ".join(arguments), flush=True)
    subprocess.run(arguments, cwd=ROOT, env=env, check=True, timeout=timeout)


def require_results(build: Path) -> None:
    """Require every exact mandatory test to be registered and to report OK once."""
    required = set(json.loads((ROOT / "tests/release/required-tests.json").read_text()))
    registered = json.loads((build / "meson-info/intro-tests.json").read_text())
    names = [entry["name"] for entry in registered]
    if len(names) != len(set(names)) or set(names) != required:
        raise ValueError(f"Test inventory mismatch: missing={required - set(names)}, "
                         f"unexpected={set(names) - required}")
    results = {}
    for line in (build / "meson-logs/testlog.json").read_text().splitlines():
        entry = json.loads(line)
        name = entry["name"]
        # Meson may prefix the exact test name with its project/suite label.
        if (name.startswith("majoris-processes:") or
                name.startswith("majoris-processes / ")) and " / " in name:
            name = name.split(" / ", 1)[1]
        if name in results:
            raise ValueError(f"Duplicate test result: {name}")
        results[name] = entry["result"]
    if set(results) != required or any(value != "OK" for value in results.values()):
        raise ValueError(f"Incomplete or nonpassing test results: {results}")
    print(f"All {len(required)} required Meson test registrations passed.")


def main() -> int:
    """Run a clean, unprivileged build and inspect the real staged payload."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="Build directory")
    parser.add_argument("--check-test-log", action="store_true",
                        help="Verify existing Meson registration and results only")
    args = parser.parse_args()
    build = args.build.resolve()
    try:
        if args.check_test_log:
            require_results(build)
            return 0
        if build.exists():
            raise ValueError("Choose a new build directory to avoid stale evidence")
        for name in ("meson", "ninja", "valac", "node", "xvfb-run", "xauth",
                     "dbus-run-session", "dpkg-deb", "dpkg-parsechangelog"):
            if not shutil.which(name):
                raise ValueError(f"Missing required qualification tool: {name}")
        run(["meson", "setup", str(build), "--prefix=/usr", "--libexecdir=libexec",
             "--sysconfdir=/etc", "--buildtype=release"])
        run(["meson", "compile", "-C", str(build)])
        run(["meson", "test", "-C", str(build), "--print-errorlogs"])
        require_results(build)
        with tempfile.TemporaryDirectory(prefix="processes-install-") as directory:
            env = os.environ.copy()
            env["DESTDIR"] = directory
            run(["meson", "install", "-C", str(build), "--no-rebuild"], env=env)
            check_payload(Path(directory))
            executable = Path(directory) / "usr/bin/majoris-processes"
            env["GSETTINGS_SCHEMA_DIR"] = str(build / "data")
            env["GSETTINGS_BACKEND"] = "memory"
            run([sys.executable, str(ROOT / "tests/integration/test_cli.py"),
                 str(executable), version()], env=env)
        print("Build, mandatory tests, staged installation and CLI passed.")
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"Release qualification failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
