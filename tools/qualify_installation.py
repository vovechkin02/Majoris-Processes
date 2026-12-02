"""Check installed Processes packages in an isolated Debian qualification machine."""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from check_package import HEADLESS_PACKAGES, PACKAGE_PATHS, check_payload, version


def check_headless_links(root: Path) -> None:
    """Reject a graphical dependency on any shared headless ELF executable or library."""
    paths = ('usr/libexec/majoris-processes-snapshot',
             'usr/libexec/majoris-processes-action',
             'usr/libexec/majoris-processes-history/libprocesses-history-gpu.so')
    for relative in paths:
        result = subprocess.run(['readelf', '-d', str(root / relative)],
                                capture_output=True, text=True, check=True, timeout=15)
        libraries = re.findall(r'\(NEEDED\).*?\[(.*?)\]', result.stdout)
        if any(name.startswith(('libgtk', 'libadwaita', 'libgdk', 'libgnome-shell'))
               for name in libraries):
            raise ValueError(f'Graphical ELF dependency in {relative}: {libraries}')


def run(arguments: list[str], environment: dict[str, str]) -> str:
    """Execute one fixed installed smoke command with a bounded deadline."""
    result = subprocess.run(arguments, env=environment, capture_output=True,
                            text=True, check=True, timeout=180)
    return result.stdout


def main() -> int:
    """Require installed package versions, payload, and real display-free CLI results."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--headless', action='store_true',
                        help='Require all four non-desktop packages only')
    args = parser.parse_args()
    packages = HEADLESS_PACKAGES if args.headless else tuple(PACKAGE_PATHS)
    env = os.environ.copy()
    for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'):
        env.pop(name, None)
    try:
        if os.geteuid() == 0:
            raise ValueError('Run installed smoke checks as an ordinary user')
        expected = version()
        for package in packages:
            observed = run(['dpkg-query', '-W', '-f=${Status}\t${Version}', package], env)
            if observed != f'install ok installed\t{expected}':
                raise ValueError(f'Unexpected installed package state: {package}: {observed}')
        observed = run(['/usr/bin/processes', '--version'], env).strip()
        if observed != f'Processes {expected}':
            raise ValueError(f'Unexpected installed CLI version: {observed}')
        check_payload(Path('/'), packages)
        check_headless_links(Path('/'))
        for arguments, kind in ((['list'], 'processes'),
                                (['performance', 'memory'], 'performance'),
                                (['workloads'], 'workloads')):
            output = run(['/usr/bin/processes', *arguments, '--format', 'json'], env)
            result = json.loads(output)
            if (result.get('schema_version') != 1 or result.get('kind') != kind or
                    not isinstance(result.get('rows'), list) or not result['rows']):
                raise ValueError(f'No valid installed observation for {kind}')
        if not args.headless:
            observed = run(['/usr/bin/majoris-processes', '--version'], env).strip()
            if observed != f'Processes {expected}':
                raise ValueError(f'Unexpected installed desktop version: {observed}')
        print('Installed package, ELF and headless smoke checks passed.')
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'Installed qualification failed: {error}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
