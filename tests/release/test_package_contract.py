"""Exercise release validation and ISO staging with a synthetic, non-runnable package."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from check_package import APP_ID, EXECUTABLES, REQUIRED, check_deb, check_payload, version
from stage_iso import digest, stage
from qualify_release import require_results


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
            "etc/xdg/autostart/majoris-processes-monitor.desktop": (
                "majoris-processes-monitor.desktop", "", ""),
        }
        for name, (template, placeholder, value) in templates.items():
            text = (ROOT / "data" / template).read_text()
            (self.root / name).write_text(text.replace(placeholder, value))
        for name in ("usr/share/man/man1/majoris-processes.1",
                     "usr/share/doc/majoris-processes/copyright"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n")

    def make_deb(self) -> Path:
        """Create a test-only Debian archive, not a compiled application package."""
        control = self.root / "DEBIAN/control"
        control.parent.mkdir(exist_ok=True)
        control.write_text(f"Package: majoris-processes\nVersion: {version()}\n"
                           "Architecture: amd64\nMaintainer: Test <test@localhost>\n"
                           "Description: Non-runnable test fixture\n")
        output = self.base / "fixture.deb"
        subprocess.run(["dpkg-deb", "--root-owner-group", "--build", str(self.root),
                        str(output)], check=True, capture_output=True, timeout=30)
        return output

    def test_payload_and_unsafe_mode(self) -> None:
        """Accept the complete contract, then reject missing and setuid files."""
        check_payload(self.root)
        helper = self.root / EXECUTABLES[1]
        helper.chmod(0o4755)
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
        (result.parent / "majoris-processes_older_amd64.deb").touch()
        with self.assertRaisesRegex(ValueError, "Conflicting"):
            stage(package, builder, digest(package), "amd64")


if __name__ == "__main__":
    unittest.main()
