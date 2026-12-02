"""Run reproducible source-only qualification without claiming a native release pass."""

import argparse
import ast
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from archive_source import validate_source_modes
from qualify_release import verify_release_version

ROOT = Path(__file__).resolve().parents[1]


def validate_source() -> int:
    """Parse source documents and check the exact static Meson registration inventory."""
    validate_source_modes(ROOT)
    count = 0
    for directory in ('src', 'native', 'data', 'tests', 'tools', 'integration'):
        for path in sorted((ROOT / directory).rglob('*')):
            if not path.is_file():
                continue
            if path.suffix == '.py':
                ast.parse(path.read_text(encoding='utf-8'), filename=str(path))
            elif path.suffix == '.json':
                json.loads(path.read_text(encoding='utf-8'))
            elif path.suffix in ('.xml', '.ui', '.svg'):
                ET.parse(path)
            else:
                continue
            count += 1
    required = json.loads((ROOT / 'tests/release/required-tests.json').read_text())
    registrations = re.findall(r"\btest\('([^']+)'", (ROOT / 'tests/meson.build').read_text())
    if (len(registrations) != len(set(registrations)) or
            sorted(registrations) != sorted(required)):
        raise ValueError('Static registration inventory differs from release manifest')
    verify_release_version()
    return count


def run_step(directory: Path, name: str, arguments: list[str], *,
             environment: dict[str, str] | None = None, timeout: int = 180,
             tests: bool = False) -> dict:
    """Capture bounded trusted test output and distinguish failures, skips and blockers."""
    started = time.monotonic()
    log = directory / (name + '.log')
    state = 'PASS'
    count = None
    with log.open('w', encoding='utf-8') as stream:
        try:
            process = subprocess.run(arguments, cwd=ROOT, env=environment, stdout=stream,
                                     stderr=subprocess.STDOUT, timeout=timeout, check=False)
            if process.returncode:
                state = 'FAIL'
        except FileNotFoundError as error:
            stream.write(str(error) + '\n')
            state = 'BLOCKED'
        except (OSError, subprocess.TimeoutExpired) as error:
            stream.write(str(error) + '\n')
            state = 'FAIL'
    if tests and state == 'PASS':
        output = log.read_text(encoding='utf-8', errors='replace')
        python_count = re.search(r'^Ran (\d+) tests? in ', output, re.MULTILINE)
        node_count = re.search(r'^# tests (\d+)$', output, re.MULTILINE)
        match = python_count or node_count
        count = int(match[1]) if match else None
        if (not count or re.search(r'\bskipped=[1-9]\d*', output) or
                re.search(r'^# (?:skipped|todo|cancelled) [1-9]\d*$', output, re.MULTILINE) or
                'expected failures=' in output):
            state = 'FAIL'
    print(f'{name}: {state}', flush=True)
    return {'name': name, 'status': state, 'tests': count,
            'elapsed_seconds': round(time.monotonic() - started, 3), 'log': log.name}


def native_steps(directory: Path, build: Path) -> list[dict]:
    """Compile the actual focused C helpers and exercise only test-owned resources."""
    result = []
    compiler = shutil.which('cc')
    if compiler is None:
        return [{'name': 'native-c', 'status': 'BLOCKED', 'reason': 'cc unavailable'}]
    common = [compiler, '-std=gnu11', '-Wall', '-Wextra', '-Werror']
    artifacts = (
        ('process', ['-shared', '-fPIC', 'native/process-native.c'], 'process.so'),
        ('action', ['native/process-native.c', 'native/process-action-helper.c'], 'action'),
        ('network', ['-shared', '-fPIC', 'native/network-native.c'], 'network.so'),
        ('hardware', ['-shared', '-fPIC', 'native/intel-native.c', 'native/nvml-native.c',
                      'native/smbios-native.c', '-ldl'], 'hardware.so'),
        ('nvml-fixture', ['-shared', '-fPIC', 'tests/fixtures/nvml/fake-nvml.c'],
         'libnvidia-ml.so.1'),
    )
    for name, flags, output in artifacts:
        result.append(run_step(directory, 'compile-' + name,
                               common + flags + ['-o', str(build / output)]))
    if any(item['status'] != 'PASS' for item in result):
        return result
    environment = dict(os.environ, LD_LIBRARY_PATH=str(build))
    for name, arguments in (
        ('native-actions', ['test_native_actions.py', str(build / 'action'), str(build / 'process.so')]),
        ('native-network', ['test_network_addresses.py', str(build / 'network.so')]),
        ('native-hardware', ['test_nvml_adapter.py', str(build / 'hardware.so')]),
    ):
        result.append(run_step(directory, name, [sys.executable, '-B',
                               str(ROOT / 'tests/integration' / arguments[0]), *arguments[1:]],
                               environment=environment, tests=True))
    return result


def qualify(directory: Path) -> dict:
    """Produce an auditable source report in a new directory without installing anything."""
    directory.mkdir(parents=True, exist_ok=False)
    try:
        count = validate_source()
        steps = [{'name': 'source-syntax-and-inventory', 'status': 'PASS', 'files': count}]
    except (OSError, SyntaxError, ValueError, ET.ParseError, subprocess.SubprocessError) as error:
        steps = [{'name': 'source-syntax-and-inventory', 'status': 'FAIL', 'reason': str(error)}]
    environment = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
    python = [sys.executable, '-B', '-W', 'error::ResourceWarning']
    for name, arguments, tests in (
        ('python-unit', python + ['-m', 'unittest', 'discover', '-s', 'tests/unit', '-p', 'test_*.py'], True),
        ('declaration-documentation', python + ['tools/check_documentation.py', '.'], False),
        ('package-contract', python + ['tests/release/test_package_contract.py'], True),
        ('javascript', ['node', '--test', 'tests/unit/test_desktop_graph.mjs',
                       'tests/unit/test_window_model.mjs'], True),
    ):
        steps.append(run_step(directory, name, arguments, environment=environment, tests=tests))
    with tempfile.TemporaryDirectory(prefix='processes-source-qualification-') as temporary:
        steps.extend(native_steps(directory, Path(temporary)))
    for script in ('process_inventory.py', 'shared_process_inventory.py',
                   'history_accounting.py', 'live_collection.py'):
        steps.append(run_step(directory, 'benchmark-' + Path(script).stem,
                             python + ['tests/benchmarks/' + script], environment=environment))
    report = {
        'schema_version': 1,
        'scope': 'source-only',
        'platform': platform.system() + ' ' + platform.release(),
        'architecture': platform.machine(),
        'effective_uid': os.geteuid(),
        'steps': steps,
        'executed_tests': sum(item.get('tests') or 0 for item in steps),
        'source_passed': all(item['status'] == 'PASS' for item in steps),
        'production_qualified': False,
        'outstanding': ['desktop and headless native Meson qualification',
                        'installed packages and upgrade lifecycle', 'live BCC and hardware',
                        'large-server and GNOME session measurements', 'external integration',
                        'owner-approved distribution metadata'],
    }
    (directory / 'report.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main() -> int:
    """Run source checks; a success exit is never a production-release approval."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('evidence', type=Path, help='New directory for logs and report.json')
    args = parser.parse_args()
    try:
        result = qualify(args.evidence.resolve())
    except OSError as error:
        print(f'Source qualification failed: {error}', file=sys.stderr)
        return 1
    print(f"Executed test cases: {result['executed_tests']}; production qualification outstanding.")
    return 0 if result['source_passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
