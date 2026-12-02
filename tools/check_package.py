"""Validate a staged or installed Processes payload and its Debian package metadata."""

import argparse
import configparser
import re
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "majoris-processes"
APP_ID = "com.majoris.processes"
HELPER = "usr/libexec/majoris-processes-action"
HISTORY = "usr/libexec/majoris-processes-history"
DIAGNOSTICS = "usr/libexec/majoris-processes-diagnostics"
ACCOUNTING = "usr/libexec/majoris-processes-accounting"
SHELL = "usr/share/gnome-shell/extensions/processes-monitor@majoris.com"
SNAPSHOT = "usr/libexec/majoris-processes-snapshot"
CLI = "usr/bin/processes"
MONITOR_UNIT = "usr/lib/systemd/system/majoris-processes-system-monitor.service"
SOCKET_UNIT = "usr/lib/systemd/system/majoris-processes-socket-accounting.service"
USER_UNIT_PREFIX = "usr/lib/systemd/user/"
OPT_IN_UNITS = (
    "majoris-processes-history.service",
    "majoris-processes-system-monitor.service",
    "majoris-processes-personal-monitor.service",
    "majoris-processes-exit-history.service",
    "majoris-processes-exit-history.timer",
    "majoris-processes-socket-accounting.service",
)
SYSTEM = "usr/libexec/majoris-processes-system"
EXECUTABLES = ("usr/bin/majoris-processes", HELPER, SNAPSHOT, CLI,
               "usr/libexec/majoris-processes-workloads", f"{SYSTEM}/system_main.py")
PACKAGE_PATHS = {
    PACKAGE: (
        EXECUTABLES[0],
        f"usr/share/applications/{APP_ID}.desktop",
        f"usr/share/glib-2.0/schemas/{APP_ID}.gschema.xml",
        f"usr/share/icons/hicolor/scalable/apps/{APP_ID}.svg",
        f"usr/share/dbus-1/services/{APP_ID}.service",
        "usr/lib/systemd/user/majoris-processes-history.service",
        "etc/xdg/autostart/majoris-processes-monitor.desktop",
        *(f"{SHELL}/{name}" for name in (
            "extension.js", "dock-graph.js", "graph.js", "graph-model.js", "metadata.json",
            "window-bridge.js", "window-model.js")),
    ),
    "majoris-processes-core": (
        HELPER, SNAPSHOT, "usr/libexec/majoris-processes-workloads",
        *(f"{SYSTEM}/{name}.py" for name in (
            "accelerators", "advanced_accounting", "application_identity", "connections",
            "exit_history", "health", "health_config", "health_events",
            "history_monitor", "measurement_catalog", "observations", "private_storage",
            "performance", "runtime_commands", "runtime_history", "runtime_inventory", "service_admin",
            "system_diagnostics", "system_history", "system_main")),
        f"usr/share/polkit-1/actions/{APP_ID}.signal.policy",
        *(f"{HISTORY}/{name}" for name in (
            "application_identity.py", "device_history.py", "direct_startup.py", "history_main.py",
            "nvml_history.py", "pid_network.py", "private_storage.py", "sampling.py", "scope_accounting.py", "store.py",
            "libprocesses-history-gpu.so")),
        *(f"{DIAGNOSTICS}/{name}.py" for name in (
            "crash_records", "diagnostic_tools", "diagnostics_main", "dump_store", "wait_locks")),
    ),
    "majoris-processes-cli": (CLI, "usr/libexec/majoris-processes-cli/terminal_monitor.py"),
    "majoris-processes-monitor": (MONITOR_UNIT,
        "usr/lib/systemd/user/majoris-processes-personal-monitor.service",
        "usr/lib/systemd/user/majoris-processes-exit-history.service",
        "usr/lib/systemd/user/majoris-processes-exit-history.timer"),
    "majoris-processes-accounting": (
        f"{ACCOUNTING}/socket_collector.py", f"{ACCOUNTING}/socket_trace.c",
        SOCKET_UNIT),
}
REQUIRED = tuple(path for paths in PACKAGE_PATHS.values() for path in paths)
HEADLESS_PACKAGES = tuple(name for name in PACKAGE_PATHS if name != PACKAGE)


def version() -> str:
    """Read the authoritative Debian release version without inferring it from filenames."""
    return subprocess.check_output(
        ["dpkg-parsechangelog", "-l", str(ROOT / "debian/changelog"), "-SVersion"],
        text=True, timeout=10
    ).strip()


def check_file(root: Path, relative: str) -> Path:
    """Require a regular, non-symlink, non-setuid, non-group/world-writable payload file."""
    path = root / relative
    mode = path.lstat().st_mode
    if not stat.S_ISREG(mode) or mode & (stat.S_ISUID | stat.S_ISGID | stat.S_IWGRP | stat.S_IWOTH):
        raise ValueError(f"Unsafe payload file: {relative}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Payload escapes its root: {relative}")
    return path


def require_manual(root: Path, name: str) -> None:
    """Accept an installed regular manual page in either supported compression state."""
    base = f"usr/share/man/man1/{name}.1"
    for relative in (base, base + ".gz"):
        if (root / relative).exists():
            check_file(root, relative)
            return
    raise ValueError(f"Missing manual page: {name}")


def unit_settings(text: str) -> dict[str, dict[str, str]]:
    """Read the shipped single-assignment unit format without interpolation."""
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    parser.optionxform = str
    parser.read_string(text)
    if parser.defaults():
        raise ValueError("Unexpected default section in systemd unit")
    return {section: dict(parser[section]) for section in parser.sections()}


def check_unit(root: Path, relative: str, substitutions: dict[str, str]) -> None:
    """Compare every effective directive to the configured release source template.

    This is a package integrity check for our own single-assignment templates,
    not a general systemd unit parser or a check of live drop-ins.
    """
    name = Path(relative).name
    template = ROOT / "data" / (name if name.endswith(".timer") else name + ".in")
    expected = template.read_text(encoding="utf-8")
    for placeholder, value in substitutions.items():
        expected = expected.replace(placeholder, value)
    actual = (root / relative).read_text(encoding="utf-8")
    try:
        if unit_settings(actual) != unit_settings(expected):
            raise ValueError(f"Unit configuration or restrictions mismatch: {relative}")
    except configparser.Error as error:
        raise ValueError(f"Invalid unit configuration: {relative}: {error}") from error


def check_activation_script(script: str, name: str) -> None:
    """Flag direct opt-in unit activation, including quoted names and continuations.

    Shell is not evaluated. Indirect commands and generated maintainer-script
    behavior must still be reviewed in the disposable installation environment.
    """
    for line in script.replace("\\\n", " ").splitlines():
        if line.lstrip().startswith("#"):
            continue
        if (any(unit in line for unit in OPT_IN_UNITS) and
                re.search(r"(?<![\w-])(?:enable|start|restart|try-restart|preset|"
                          r"reload-or-restart)(?![\w-])", line)):
            raise ValueError(f"Unexpected auto-start/enable in {name}: {line.strip()}")


def check_payload(root: Path, packages: tuple[str, ...] = tuple(PACKAGE_PATHS)) -> None:
    """Validate a complete installation or a selected package payload."""
    for name in packages:
        for relative in PACKAGE_PATHS[name]:
            path = check_file(root, relative)
            if relative in EXECUTABLES and not path.stat().st_mode & stat.S_IXUSR:
                raise ValueError(f"Not executable: {relative}")
    if "majoris-processes-core" in packages:
        policy = ET.parse(root / f"usr/share/polkit-1/actions/{APP_ID}.signal.policy")
        annotation = policy.find(".//annotate[@key='org.freedesktop.policykit.exec.path']")
        if annotation is None or annotation.text != "/" + HELPER:
            raise ValueError("Polkit executable annotation does not match installed helper")
        defaults = policy.find(".//defaults")
        if defaults is None or [defaults.findtext(key) for key in (
                "allow_any", "allow_inactive", "allow_active")] != ["no", "no", "auth_admin"]:
            raise ValueError("Unexpected Polkit defaults")
    if PACKAGE in packages:
        require_manual(root, "majoris-processes")
        bus = configparser.ConfigParser(interpolation=None)
        bus.read(root / f"usr/share/dbus-1/services/{APP_ID}.service", encoding="utf-8")
        if (bus["D-BUS Service"]["Name"] != APP_ID or
                bus["D-BUS Service"]["Exec"] != '"/usr/bin/majoris-processes" --gapplication-service'):
            raise ValueError("D-Bus activation does not match installed executable")
        check_unit(root, USER_UNIT_PREFIX + "majoris-processes-history.service",
                   {"@HISTORY_HELPER@": f"/{HISTORY}/history_main.py"})
        auto = (root / "etc/xdg/autostart/majoris-processes-monitor.desktop").read_text()
        if "Exec=majoris-processes --background\n" not in auto:
            raise ValueError("Unexpected background launch command")
    if "majoris-processes-cli" in packages:
        require_manual(root, "processes")
        script = (root / CLI).read_text()
        if f"BACKEND = Path('/{SNAPSHOT}')" not in script:
            raise ValueError("CLI snapshot backend path mismatch")
        if f"SYSTEM_BACKEND = Path('/{SYSTEM}/system_main.py')" not in script:
            raise ValueError("CLI system observation backend path mismatch")
    if "majoris-processes-accounting" in packages:
        check_unit(root, SOCKET_UNIT,
                   {"@ACCOUNTING_HELPER@": f"/{ACCOUNTING}/socket_collector.py"})
    if "majoris-processes-monitor" in packages:
        substitutions = {"@CLI_PATH@": f"/{CLI}"}
        check_unit(root, MONITOR_UNIT, substitutions)
        check_unit(root, USER_UNIT_PREFIX + "majoris-processes-personal-monitor.service",
                   substitutions)
        check_unit(root, USER_UNIT_PREFIX + "majoris-processes-exit-history.service",
                   substitutions)
        check_unit(root, USER_UNIT_PREFIX + "majoris-processes-exit-history.timer", {})


def field(package: Path, name: str) -> str:
    """Read one package control field using dpkg-deb."""
    return subprocess.check_output(["dpkg-deb", "-f", str(package), name],
                                   text=True, timeout=15).strip()


def check_deb(package: Path, architecture: str) -> None:
    """Verify metadata and payload of a trusted local build without running its scripts."""
    package_name = field(package, "Package")
    if package_name not in PACKAGE_PATHS:
        raise ValueError(f"Unexpected package name: {package_name}")
    for name, expected in (("Version", version()), ("Architecture", architecture)):
        if field(package, name) != expected:
            raise ValueError(f"Unexpected package {name}; expected {expected}")
    with tempfile.TemporaryDirectory(prefix="processes-package-") as directory:
        root = Path(directory)
        # Inspect paths and types before extracting this locally built package.
        with tempfile.TemporaryFile() as archive:
            subprocess.run(["dpkg-deb", "--fsys-tarfile", str(package)],
                           stdout=archive, check=True, timeout=60)
            archive.seek(0)
            with tarfile.open(fileobj=archive, mode="r:") as contents:
                seen = set()
                for member in contents:
                    name = Path(member.name)
                    if name in seen:
                        raise ValueError(f"Duplicate package archive member: {member.name}")
                    seen.add(name)
                    if (name.is_absolute() or ".." in name.parts or
                            not (member.isfile() or member.isdir()) or
                            member.mode & (stat.S_ISUID | stat.S_ISGID | stat.S_IWGRP | stat.S_IWOTH)):
                        raise ValueError(f"Unexpected package archive member: {member.name}")
        subprocess.run(["dpkg-deb", "-x", str(package), str(root)], check=True, timeout=60)
        check_payload(root, (package_name,))
        for name, paths in PACKAGE_PATHS.items():
            if name != package_name and any((root / path).exists() for path in paths):
                raise ValueError(f"Payload overlaps package {name}")
        check_file(root, f"usr/share/doc/{package_name}/copyright")
        if package_name != PACKAGE:
            depends = field(package, "Depends").lower()
            if any(name in depends for name in ("libgtk-4", "libadwaita", "gnome-shell")):
                raise ValueError("Headless package depends on the graphical stack")
        control = root / "control"
        subprocess.run(["dpkg-deb", "-e", str(package), str(control)], check=True, timeout=30)
        for name in ("postinst", "preinst"):
            path = control / name
            if path.exists():
                script = path.read_text()
                check_activation_script(script, name)


def main() -> int:
    """Run one payload or package check and propagate all validation failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--root", type=Path)
    group.add_argument("--deb", type=Path)
    parser.add_argument("--architecture", default="amd64")
    parser.add_argument("--headless", action="store_true", help="Check the non-desktop installation")
    parser.add_argument("--package", action="append", choices=tuple(PACKAGE_PATHS),
                        help="Check only the selected installed package(s) with --root")
    args = parser.parse_args()
    if args.package and (args.deb is not None or args.headless):
        parser.error("--package requires --root without --headless")
    try:
        if args.root is not None:
            check_payload(args.root.resolve(), tuple(args.package) if args.package else
                          HEADLESS_PACKAGES if args.headless else tuple(PACKAGE_PATHS))
        else:
            check_deb(args.deb.resolve(), args.architecture)
    except (OSError, ValueError, KeyError, ET.ParseError, subprocess.SubprocessError) as error:
        print(f"Package verification failed: {error}", file=sys.stderr)
        return 1
    print("Package payload contract passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
