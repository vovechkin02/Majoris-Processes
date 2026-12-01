"""Validate a staged or installed Processes payload and its Debian package metadata."""

import argparse
import configparser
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
EXECUTABLES = ("usr/bin/majoris-processes", HELPER)
REQUIRED = (*EXECUTABLES,
            f"usr/share/applications/{APP_ID}.desktop",
            f"usr/share/glib-2.0/schemas/{APP_ID}.gschema.xml",
            f"usr/share/icons/hicolor/scalable/apps/{APP_ID}.svg",
            f"usr/share/polkit-1/actions/{APP_ID}.signal.policy",
            f"usr/share/dbus-1/services/{APP_ID}.service",
            "usr/lib/systemd/user/majoris-processes-history.service",
            "etc/xdg/autostart/majoris-processes-monitor.desktop",
            *(f"{HISTORY}/{name}" for name in (
                "device_history.py", "direct_startup.py", "history_main.py", "nvml_history.py", "pid_network.py",
                "sampling.py", "scope_accounting.py", "store.py", "libprocesses-history-gpu.so")),
            *(f"{DIAGNOSTICS}/{name}.py" for name in (
                "crash_records", "diagnostic_tools", "diagnostics_main", "dump_store", "wait_locks")),
            f"{ACCOUNTING}/socket_collector.py", f"{ACCOUNTING}/socket_trace.c",
            *(f"{SHELL}/{name}" for name in (
                "extension.js", "dock-graph.js", "graph.js", "graph-model.js", "metadata.json",
                "window-bridge.js", "window-model.js")))


def version() -> str:
    """Read the authoritative Debian release version without inferring it from filenames."""
    return subprocess.check_output(
        ["dpkg-parsechangelog", "-l", str(ROOT / "debian/changelog"), "-SVersion"],
        text=True, timeout=10
    ).strip()


def check_file(root: Path, relative: str) -> Path:
    """Require a regular, non-symlink, non-setuid, non-world-writable payload file."""
    path = root / relative
    mode = path.lstat().st_mode
    if not stat.S_ISREG(mode) or mode & (stat.S_ISUID | stat.S_ISGID | stat.S_IWOTH):
        raise ValueError(f"Unsafe payload file: {relative}")
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Payload escapes its root: {relative}")
    return path


def check_payload(root: Path) -> None:
    """Validate required files, executable modes and cross-component installed paths."""
    for relative in REQUIRED:
        path = check_file(root, relative)
        if relative in EXECUTABLES and not path.stat().st_mode & stat.S_IXUSR:
            raise ValueError(f"Not executable: {relative}")
    manuals = [root / "usr/share/man/man1/majoris-processes.1",
               root / "usr/share/man/man1/majoris-processes.1.gz"]
    if not any(path.is_file() for path in manuals):
        raise ValueError("Missing manual page")
    policy = ET.parse(root / f"usr/share/polkit-1/actions/{APP_ID}.signal.policy")
    annotation = policy.find(".//annotate[@key='org.freedesktop.policykit.exec.path']")
    if annotation is None or annotation.text != "/" + HELPER:
        raise ValueError("Polkit executable annotation does not match installed helper")
    defaults = policy.find(".//defaults")
    if defaults is None or [defaults.findtext(key) for key in (
            "allow_any", "allow_inactive", "allow_active")] != ["no", "no", "auth_admin"]:
        raise ValueError("Unexpected Polkit defaults")
    bus = configparser.ConfigParser(interpolation=None)
    bus.read(root / f"usr/share/dbus-1/services/{APP_ID}.service", encoding="utf-8")
    if (bus["D-BUS Service"]["Name"] != APP_ID or
            bus["D-BUS Service"]["Exec"] != '"/usr/bin/majoris-processes" --gapplication-service'):
        raise ValueError("D-Bus activation does not match installed executable")
    unit = (root / "usr/lib/systemd/user/majoris-processes-history.service").read_text()
    if f'ExecStart=/usr/bin/python3 -B "/{HISTORY}/history_main.py" collect' not in unit:
        raise ValueError("History unit command does not match installed helper")
    if "NoNewPrivileges=yes" not in unit or "UMask=0077" not in unit:
        raise ValueError("History unit lacks required restrictions")
    auto = (root / "etc/xdg/autostart/majoris-processes-monitor.desktop").read_text()
    if "Exec=majoris-processes --background\n" not in auto:
        raise ValueError("Unexpected background launch command")


def field(package: Path, name: str) -> str:
    """Read one package control field using dpkg-deb."""
    return subprocess.check_output(["dpkg-deb", "-f", str(package), name],
                                   text=True, timeout=15).strip()


def check_deb(package: Path, architecture: str) -> None:
    """Verify metadata and payload of a trusted local build without running its scripts."""
    for name, expected in (("Package", PACKAGE), ("Version", version()),
                           ("Architecture", architecture)):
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
                for member in contents:
                    name = Path(member.name)
                    if (name.is_absolute() or ".." in name.parts or
                            not (member.isfile() or member.isdir()) or
                            member.mode & (stat.S_ISUID | stat.S_ISGID | stat.S_IWOTH)):
                        raise ValueError(f"Unexpected package archive member: {member.name}")
        subprocess.run(["dpkg-deb", "-x", str(package), str(root)], check=True, timeout=60)
        check_payload(root)
        check_file(root, f"usr/share/doc/{PACKAGE}/copyright")
        control = root / "control"
        subprocess.run(["dpkg-deb", "-e", str(package), str(control)], check=True, timeout=30)
        for name in ("postinst", "preinst"):
            path = control / name
            if path.exists():
                script = path.read_text()
                # Reject active start/enable instructions for the opt-in user unit.
                for line in script.splitlines():
                    if ("majoris-processes-history.service" in line and
                            any(word in line.split() for word in ("enable", "start", "restart"))):
                        raise ValueError(f"Unexpected auto-start/enable in {name}")


def main() -> int:
    """Run one payload or package check and propagate all validation failures."""
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--root", type=Path)
    group.add_argument("--deb", type=Path)
    parser.add_argument("--architecture", default="amd64")
    args = parser.parse_args()
    try:
        if args.root is not None:
            check_payload(args.root.resolve())
        else:
            check_deb(args.deb.resolve(), args.architecture)
    except (OSError, ValueError, KeyError, ET.ParseError, subprocess.SubprocessError) as error:
        print(f"Package verification failed: {error}", file=sys.stderr)
        return 1
    print("Package payload contract passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
