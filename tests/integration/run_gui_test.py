"""Run a GTK test with an isolated session bus and a display when available."""

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main(argv: list[str]) -> int:
    """Return the GUI test status, or 77 if no display can be provided."""
    command = [str(Path(argv[0]).resolve())]
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        xvfb = shutil.which("xvfb-run")
        if not xvfb or not shutil.which("xauth"):
            print("GUI test requires a display or xvfb-run and xauth", file=sys.stderr)
            return 77
        command = [xvfb, "-a", *command]
    dbus = shutil.which("dbus-run-session")
    if dbus:
        command = [dbus, "--", *command]
    elif not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
        print("GUI test requires a session D-Bus", file=sys.stderr)
        return 77
    with tempfile.TemporaryDirectory(prefix="processes-gui-") as directory:
        env = os.environ.copy()
        for key in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME"):
            path = Path(directory) / key.lower()
            path.mkdir()
            env[key] = str(path)
        return subprocess.run(command, env=env, timeout=35, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
