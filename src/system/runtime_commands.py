"""Bounded local runtime command execution shared by inventory and administration."""

import os
from pathlib import Path
import subprocess
import tempfile
import time

from observations import Budget

MAX_REPLY_BYTES = 4 * 1024 * 1024


def invoke(command: list[str], budget: Budget, *, required: bool = False) -> str | None:
    """Run a fixed absolute executable with no shell, bounded output and no input prompts."""
    if not budget.available() or not Path(command[0]).is_file():
        if required:
            raise ValueError('Local runtime executable unavailable')
        budget.warnings.add(f'{Path(command[0]).name} unavailable or query incomplete')
        return None
    # Do not inherit remote endpoint overrides or plugin-selection environment variables.
    environment = {key: value for key, value in os.environ.items() if key in (
        'HOME', 'USER', 'LOGNAME', 'XDG_RUNTIME_DIR', 'XDG_CONFIG_HOME',
        'XDG_DATA_HOME', 'DBUS_SESSION_BUS_ADDRESS', 'DBUS_SYSTEM_BUS_ADDRESS')}
    environment.update({'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'SYSTEMD_COLORS': '0'})
    with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as errors:
        try:
            with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=output,
                                  stderr=errors, env=environment) as child:
                try:
                    while child.poll() is None:
                        if (not budget.available() or
                                os.fstat(output.fileno()).st_size > MAX_REPLY_BYTES or
                                os.fstat(errors.fileno()).st_size > MAX_REPLY_BYTES):
                            raise ValueError('Runtime command exceeded its collection budget')
                        time.sleep(0.025)
                finally:
                    if child.poll() is None:
                        child.kill()
                        child.wait()
                if child.returncode:
                    errors.seek(0)
                    raise ValueError(errors.read(1024).decode('utf-8', errors='replace').strip()
                                     or f'Runtime command failed ({child.returncode})')
                output.seek(0)
                data = output.read(MAX_REPLY_BYTES + 1)
                if len(data) > MAX_REPLY_BYTES:
                    raise ValueError('Runtime reply exceeds the output budget')
                return data.decode('utf-8', errors='replace')
        except (OSError, ValueError) as error:
            if required:
                raise ValueError(str(error)) from error
            budget.warnings.add(f'{Path(command[0]).name} unavailable or query incomplete')
            return None


def properties(text: str | None) -> dict[str, str]:
    """Decode systemctl-style key/value records without interpreting escape sequences."""
    return dict(line.split('=', 1) for line in (text or '').splitlines() if '=' in line)


def boot_id() -> str:
    """Include the local boot identity in optimistic target tokens."""
    try:
        return Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except OSError:
        return ''
