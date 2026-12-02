"""Exercise release validation and ISO staging with a synthetic, non-runnable package."""

import json
import shutil
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from archive_source import EXECUTABLE_SOURCES, archive_source, validate_source_modes
from check_package import (APP_ID, CLI, EXECUTABLES, MONITOR_UNIT, PACKAGE_PATHS,
                           REQUIRED, SNAPSHOT, SYSTEM, SOCKET_UNIT, OPT_IN_UNITS,
                           check_activation_script, check_deb, check_payload, version)
from stage_iso import digest, stage
from qualify_release import require_results, verify_release_version
from qualify_source import run_step


class PackageContractTests(unittest.TestCase):
    """Check path consistency and refuse unsafe or conflicting artifacts."""

    def setUp(self) -> None:
        """Create fixture payload and configured service templates in an isolated root."""
        directory = tempfile.TemporaryDirectory(prefix="processes-release-test-")
        self.addCleanup(directory.cleanup)
        self.base = Path(directory.name)
        self.root = self.base / "payload"
        for name in REQUIRED:
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture, not executable code\n")
            if name in EXECUTABLES:
                path.chmod(0o755)
        templates = {
            f"usr/share/polkit-1/actions/{APP_ID}.signal.policy": (
                f"{APP_ID}.signal.policy.in", "@HELPER_PATH@", "/usr/libexec/majoris-processes-action"),
            f"usr/share/dbus-1/services/{APP_ID}.service": (
                f"{APP_ID}.service.in", "@APP_EXECUTABLE@", "/usr/bin/majoris-processes"),
            "usr/lib/systemd/user/majoris-processes-history.service": (
                "majoris-processes-history.service.in", "@HISTORY_HELPER@",
                "/usr/libexec/majoris-processes-history/history_main.py"),
            "usr/lib/systemd/system/majoris-processes-socket-accounting.service": (
                "majoris-processes-socket-accounting.service.in", "@ACCOUNTING_HELPER@",
                "/usr/libexec/majoris-processes-accounting/socket_collector.py"),
            MONITOR_UNIT: ("majoris-processes-system-monitor.service.in", "@CLI_PATH@",
                           "/usr/bin/processes"),
            "usr/lib/systemd/user/majoris-processes-personal-monitor.service": (
                "majoris-processes-personal-monitor.service.in", "@CLI_PATH@", "/usr/bin/processes"),
            "usr/lib/systemd/user/majoris-processes-exit-history.service": (
                "majoris-processes-exit-history.service.in", "@CLI_PATH@", "/usr/bin/processes"),
            "usr/lib/systemd/user/majoris-processes-exit-history.timer": (
                "majoris-processes-exit-history.timer", "", ""),
            "etc/xdg/autostart/majoris-processes-monitor.desktop": (
                "majoris-processes-monitor.desktop", "", ""),
        }
        for name, (template, placeholder, value) in templates.items():
            text = (ROOT / "data" / template).read_text()
            (self.root / name).write_text(text.replace(placeholder, value))
        (self.root / CLI).write_text(f"BACKEND = Path('/{SNAPSHOT}')\n"
                                     f"SYSTEM_BACKEND = Path('/{SYSTEM}/system_main.py')\n")
        for name in ("usr/share/man/man1/processes.1",
                     "usr/share/man/man1/majoris-processes.1",
                     "usr/share/doc/majoris-processes/copyright"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n")

    def make_deb(self, name: str = "majoris-processes", postinst: str | None = None) -> Path:
        """Create a single split package fixture without installing it."""
        payload = self.base / name
        paths = list(PACKAGE_PATHS[name])
        if name == "majoris-processes":
            paths.append("usr/share/man/man1/majoris-processes.1")
        if name == "majoris-processes-cli":
            paths.append("usr/share/man/man1/processes.1")
        for relative in paths:
            target = payload / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.root / relative, target)
        copyright_path = payload / f"usr/share/doc/{name}/copyright"
        copyright_path.parent.mkdir(parents=True, exist_ok=True)
        copyright_path.write_text("fixture\n")
        control = payload / "DEBIAN/control"
        control.parent.mkdir(exist_ok=True)
        control.write_text(f"Package: {name}\nVersion: {version()}\n"
                           "Architecture: amd64\nMaintainer: Test <test@localhost>\n"
                           "Depends: python3\nDescription: Non-runnable test fixture\n")
        if postinst is not None:
            script = control.parent / 'postinst'
            script.write_text(postinst)
            script.chmod(0o755)
        output = self.base / f"{name}.deb"
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(payload),
                        str(output)], check=True, capture_output=True, timeout=30)
        return output

    def test_payload_and_unsafe_mode(self) -> None:
        """Accept the complete contract, then reject missing and setuid files."""
        check_payload(self.root)
        helper = self.root / EXECUTABLES[1]
        for mode in (0o4755, 0o775, 0o757):
            helper.chmod(mode)
            with self.assertRaisesRegex(ValueError, "Unsafe payload"):
                check_payload(self.root)
        helper.unlink()
        with self.assertRaises(FileNotFoundError):
            check_payload(self.root)

    def test_policy_and_unit_mismatch(self) -> None:
        """Reject mismatched helper locations and permissive policy changes."""
        path = self.root / f"usr/share/polkit-1/actions/{APP_ID}.signal.policy"
        original = path.read_text()
        path.write_text(original.replace("auth_admin", "yes"))
        with self.assertRaisesRegex(ValueError, "Polkit defaults"):
            check_payload(self.root)
        path.write_text(original)
        unit = self.root / "usr/lib/systemd/user/majoris-processes-history.service"
        unit.write_text(unit.read_text().replace("NoNewPrivileges=yes", "NoNewPrivileges=no"))
        with self.assertRaisesRegex(ValueError, "restrictions"):
            check_payload(self.root)

    def test_effective_unit_restrictions(self) -> None:
        """Reject comments masquerading as restrictions and extra privileged commands."""
        path = self.root / SOCKET_UNIT
        original = path.read_text()
        for changed in (original.replace("NoNewPrivileges=yes", "# NoNewPrivileges=yes"),
                        original.replace("User=root", "User=root\nUser=nobody"),
                        original.replace("[Service]", "[Service]\nExecStartPre=/bin/true")):
            path.write_text(changed)
            with self.assertRaises(ValueError):
                check_payload(self.root)
        path.write_text(original)
        check_payload(self.root)

    def test_opt_in_activation(self) -> None:
        """Reject direct activation of every optional unit, including socket accounting."""
        for unit in OPT_IN_UNITS:
            for action in ("enable", "start", "restart", "preset", "try-restart"):
                with self.assertRaisesRegex(ValueError, "auto-start/enable"):
                    check_activation_script(f"deb-systemd-invoke '{action}' '{unit}';", "postinst")
            with self.assertRaises(ValueError):
                check_activation_script(f"systemctl start " + "\\\n" + unit, "postinst")
            check_activation_script(f"# systemctl start {unit}\n"
                                    f"systemctl disable {unit}\n"
                                    f"deb-systemd-helper was-enabled {unit}", "postinst")
        self.assertEqual(verify_release_version(), version())
        artifact = self.make_deb('majoris-processes-accounting',
                                 '#!/bin/sh\nsystemctl start majoris-processes-socket-accounting.service\n')
        with self.assertRaisesRegex(ValueError, 'auto-start/enable'):
            check_deb(artifact, 'amd64')

    def test_source_export_preserves_modes_and_excludes_generated_files(self) -> None:
        """Round-trip a clean archive and retain precisely the required executable modes."""
        source = self.base / 'source'
        source.mkdir()
        for name in EXECUTABLE_SOURCES:
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture\n')
            path.chmod(0o755)
        (source / 'README.md').write_text('fixture\n')
        for name in ('__pycache__/fixture.pyc', 'src/__pycache__/fixture.pyc',
                     'build-desktop/generated.c', 'fixture.pyo'):
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'generated')
        destination = self.base / 'source.zip'
        self.assertEqual(archive_source(source, destination), 3)
        with ZipFile(destination) as archive:
            self.assertIsNone(archive.testzip())
            for name in EXECUTABLE_SOURCES:
                entry = archive.getinfo('Majoris-Processes/' + name)
                self.assertEqual(entry.create_system, 3)
                self.assertEqual((entry.external_attr >> 16) & 0o777, 0o755)
            self.assertEqual(len(archive.namelist()), 3)
        with self.assertRaises(FileExistsError):
            archive_source(source, destination)

    def test_source_export_rejects_stripped_permissions(self) -> None:
        """Prevent publication when an exported checkout lost required Unix modes."""
        source = self.base / 'source'
        for name in EXECUTABLE_SOURCES:
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('fixture\n')
            path.chmod(0o644)
        destination = self.base / 'source.zip'
        with self.assertRaisesRegex(ValueError, 'mode 0755'):
            validate_source_modes(source)
        with self.assertRaises(ValueError):
            archive_source(source, destination)
        self.assertFalse(destination.exists())

    def test_source_gate_reports_nonpassing(self) -> None:
        """Never report a skipped suite or unavailable executable as successful evidence."""
        for name, code, expected in (
            ('skipped', 'print("Ran 1 test in 0.001s\\nOK (skipped=1)")', 'FAIL'),
            ('failed', 'raise SystemExit(1)', 'FAIL'),
            ('passed', 'print("Ran 1 test in 0.001s\\nOK")', 'PASS'),
        ):
            result = run_step(self.base, name, [sys.executable, '-c', code], tests=True)
            self.assertEqual(result['status'], expected)
        result = run_step(self.base, 'missing', [str(self.base / 'missing-executable')])
        self.assertEqual(result['status'], 'BLOCKED')

    def test_staging_rejects_symlinks(self) -> None:
        """Do not create files through redirected builder directories or destinations."""
        package = self.make_deb()
        builder = self.base / "iso"
        builder.mkdir()
        outside = self.base / "outside"
        outside.mkdir()
        config = builder / "config"
        config.symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            stage(package, builder, digest(package), "amd64")
        self.assertFalse((outside / "packages.chroot").exists())
        config.unlink()
        config.mkdir()
        target = config / "packages.chroot"
        target.mkdir()
        destination = target / f"majoris-processes_{version()}_amd64.deb"
        destination.symlink_to(outside / "absent.deb")
        with self.assertRaises(ValueError):
            stage(package, builder, digest(package), "amd64")
        self.assertEqual(list(target.iterdir()), [destination])
        self.assertFalse((outside / "absent.deb").exists())

    def test_release_gate_refuses_skips_and_missing_registrations(self) -> None:
        """Require exact registration and actual passing results, never just exit zero."""
        build = self.base / "build"
        info = build / "meson-info"
        logs = build / "meson-logs"
        info.mkdir(parents=True)
        logs.mkdir()
        names = json.loads((ROOT / "tests/release/required-tests.json").read_text())
        registry = info / "intro-tests.json"
        registry.write_text(json.dumps([{"name": name} for name in names]))
        result = logs / "testlog.json"
        records = [{"name": name, "result": "OK"} for name in names]
        result.write_text("\n".join(json.dumps(row) for row in records))
        require_results(build)
        records[0]["result"] = "SKIP"
        result.write_text("\n".join(json.dumps(row) for row in records))
        with self.assertRaisesRegex(ValueError, "nonpassing"):
            require_results(build)
        registry.write_text(json.dumps([{"name": name} for name in names[1:]]))
        with self.assertRaisesRegex(ValueError, "inventory mismatch"):
            require_results(build)
        headless = [name for name in names if name not in (
            "Command-line version and argument handling",
            "Window navigation and preference persistence")]
        registry.write_text(json.dumps([{"name": name} for name in headless]))
        result.write_text("\n".join(json.dumps({"name": name, "result": "OK"})
                                    for name in headless))
        require_results(build, headless=True)

    def test_archive_and_iso_staging(self) -> None:
        """Check package metadata, pinned staging, idempotence and conflict rejection."""
        package = self.make_deb()
        check_deb(package, "amd64")
        with self.assertRaisesRegex(ValueError, "Architecture"):
            check_deb(package, "arm64")
        builder = self.base / "iso"
        (builder / "config").mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            stage(package, builder, "0" * 64, "amd64")
        result = stage(package, builder, digest(package), "amd64")
        self.assertEqual(digest(result), digest(package))
        self.assertEqual(stage(package, builder, digest(package), "amd64"), result)
        for name in PACKAGE_PATHS:
            if name == "majoris-processes":
                continue
            artifact = self.make_deb(name)
            check_deb(artifact, "amd64")
            staged = stage(artifact, builder, digest(artifact), "amd64")
            self.assertEqual(digest(staged), digest(artifact))
        (result.parent / "majoris-processes_older_amd64.deb").touch()
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            stage(package, builder, digest(package), "amd64")


if __name__ == "__main__":
    unittest.main()
