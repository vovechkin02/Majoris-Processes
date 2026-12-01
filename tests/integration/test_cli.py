"""Exercise the real executable without opening a display."""

import subprocess
import sys


def main(argv: list[str]) -> int:
    """Verify the version, help, and rejected command-line options."""
    executable, version = argv
    cases = (
        (["--version"], 0, f"Processes {version}"),
        (["--help"], 0, "--version"),
        (["--help"], 0, "--compact"),
        (["--page", "missing"], 2, "Unknown navigation page"),
        (["--pid", "-1"], 2, "PID must be"),
        (["--page", "details", "--compact"], 2, "Choose only one"),
        (["--not-a-processes-option"], None, "not-a-processes-option"),
    )
    for options, status, expected in cases:
        result = subprocess.run(
            [executable, *options], capture_output=True, text=True, timeout=10
        )
        output = result.stdout + result.stderr
        valid_status = result.returncode == status if status is not None else (
            result.returncode != 0
        )
        if not valid_status or expected not in output:
            print(f"{options}: exit={result.returncode}, output={output!r}")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
