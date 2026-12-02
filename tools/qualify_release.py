"""Build, run mandatory tests, and verify staged installation on Debian 13."""

import argparse
import json
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from check_package import ROOT, HEADLESS_PACKAGES, PACKAGE_PATHS, check_payload, version
from qualify_installation import check_headless_links


def run(arguments: list[str], *, timeout: int = 900,
        env: dict[str, str] | None = None) -> None:
    """Run a release step without a shell; stop immediately on failure."""
    print("Running:", " ".join(arguments), flush=True)
    subprocess.run(arguments, cwd=ROOT, env=env, check=True, timeout=timeout)


def require_results(build: Path, headless: bool = False) -> None:
    """Require every exact mandatory test to be registered and to report OK once."""
    inventory = json.loads((ROOT / "tests/release/required-tests.json").read_text())
    if (not isinstance(inventory, list) or not inventory or
            any(not isinstance(name, str) or not name for name in inventory) or
            len(inventory) != len(set(inventory))):
        raise ValueError("Invalid required test inventory")
    required = set(inventory)
    if headless:
        required -= {"Command-line version and argument handling",
                     "Window navigation and preference persistence"}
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


def verify_release_version() -> str:
    """Require the source build version and Debian package version to agree."""
    observed = version()
    project = (ROOT / "meson.build").read_text(encoding="utf-8")
    declared = re.search(r"^\s*version:\s*'([^']+)'", project, re.MULTILINE)
    if declared is None or declared[1] != observed:
        raise ValueError("Meson and Debian release versions differ")
    return observed


def verify_observation(arguments: list[str], kind: str,
                       env: dict[str, str]) -> None:
    """Run a real staged helper and validate the versioned, nonempty observation."""
    output = subprocess.check_output(arguments, cwd=ROOT, env=env, timeout=120)
    data = json.loads(output)
    if (data.get("schema_version") != 1 or data.get("kind") != kind or
            not isinstance(data.get("rows"), list) or not data["rows"] or
            any(not isinstance(row, dict) for row in data["rows"])):
        raise ValueError(f"Invalid staged observation: {kind}")
    print(f"Staged {kind}: {len(data['rows'])} rows", flush=True)


def main() -> int:
    """Run a clean, unprivileged build and inspect the real staged payload."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="Build directory")
    parser.add_argument("--check-test-log", action="store_true",
                        help="Verify existing Meson registration and results only")
    parser.add_argument("--headless", action="store_true", help="Build without GTK")
    args = parser.parse_args()
    build = args.build.resolve()
    try:
        expected = verify_release_version()
        if args.check_test_log:
            require_results(build, args.headless)
            return 0
        if build.exists():
            raise ValueError("Choose a new build directory to avoid stale evidence")
        tools = ["meson", "ninja", "valac", "node", "dbus-run-session", "dpkg-deb",
                 "dpkg-parsechangelog", "readelf"]
        if not args.headless:
            tools += ["xvfb-run", "xauth"]
        missing = [name for name in tools if not shutil.which(name)]
        if missing:
            raise ValueError("Missing required qualification tools: " + ", ".join(missing))
        if os.geteuid() == 0:
            raise ValueError("Run native qualification as an ordinary user")
        run(["meson", "setup", str(build), "--prefix=/usr", "--libexecdir=libexec",
             "--sysconfdir=/etc", "--buildtype=release",
             "-Ddesktop=false" if args.headless else "-Ddesktop=true"])
        run(["meson", "compile", "-C", str(build)])
        run(["meson", "test", "-C", str(build), "--print-errorlogs"])
        require_results(build, args.headless)
        with tempfile.TemporaryDirectory(prefix="processes-install-") as directory:
            env = os.environ.copy()
            env["DESTDIR"] = directory
            run(["meson", "install", "-C", str(build), "--no-rebuild"], env=env)
            check_payload(Path(directory), HEADLESS_PACKAGES if args.headless else
                          tuple(PACKAGE_PATHS))
            check_headless_links(Path(directory))
            cli = Path(directory) / "usr/bin/processes"
            observed = subprocess.check_output([str(cli), "--version"], env=env,
                                               text=True, timeout=15).strip()
            if observed != f"Processes {expected}":
                raise ValueError(f"Unexpected staged CLI version: {observed}")
            # Invoke staged helper paths directly: the installed CLI intentionally
            # contains absolute /usr paths, so this does not test installed routing.
            helper_root = Path(directory) / "usr/libexec"
            verify_observation([str(helper_root / "majoris-processes-workloads"),
                                "workloads", "--limit", "1"], "workloads", env)
            verify_observation([str(helper_root / "majoris-processes-system/system_main.py"),
                                "numa", "--limit", "8"], "numa", env)
            run([sys.executable, str(ROOT / "tests/integration/test_headless_backend.py"),
                 str(Path(directory) / "usr/libexec/majoris-processes-snapshot")], env=env)
            if not args.headless:
                executable = Path(directory) / "usr/bin/majoris-processes"
                env["GSETTINGS_SCHEMA_DIR"] = str(build / "data")
                env["GSETTINGS_BACKEND"] = "memory"
                run([sys.executable, str(ROOT / "tests/integration/test_cli.py"),
                     str(executable), version()], env=env)
        print("Build, mandatory tests, staged installation and CLI passed.")
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"Release qualification failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
