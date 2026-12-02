"""Qualify the compiled Vala snapshot backend without a display or session bus."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def run(backend: str, *arguments: str, success: bool = True,
        environment: dict | None = None) -> dict:
    """Run an isolated headless query and validate its versioned response."""
    env = os.environ.copy()
    for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'):
        env.pop(name, None)
    if environment is not None:
        env.update(environment)
    result = subprocess.run([backend, *arguments], env=env, capture_output=True,
                            text=True, timeout=120)
    if not success:
        assert result.returncode != 0, result.stdout
        return {}
    assert result.returncode == 0, result.stderr
    response = json.loads(result.stdout)
    assert response['schema_version'] == 1
    assert isinstance(response['rows'], list)
    return response


def startup_fixture(backend: str) -> None:
    """Check real XDG startup mutations in private fixture directories only."""
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        environment = {'XDG_CONFIG_HOME': str(root / 'config'),
                       'XDG_CONFIG_DIRS': str(root / 'system'),
                       'XDG_STATE_HOME': str(root / 'state')}
        run(backend, 'startup-control', '', '', 'add', 'Test', '/usr/bin/true',
            success=False, environment=environment)
        run(backend, 'startup-control', '', '', 'add', 'Test', '/usr/bin/true', '--yes',
            environment=environment)
        inventory = run(backend, 'startup', environment=environment)
        row = next(item for item in inventory['rows'] if item['name'] == 'Test' and
                   item['source'] == 'xdg')
        target = row['target']
        identity = row['identity']
        assert len(identity) == 64
        run(backend, 'startup-control', target, identity, 'disable', '', '', '--yes',
            environment=environment)
        run(backend, 'startup-control', target, identity, 'remove', '', '', '--yes',
            success=False, environment=environment)
        current = next(item for item in run(backend, 'startup', environment=environment)['rows']
                       if item['target'] == target)
        run(backend, 'startup-control', target, current['identity'], 'remove', '', '', '--yes',
            environment=environment)
        assert not (root / 'config/autostart' / target).exists()


def main() -> int:
    """Check real process and host data, explicit inspection and rejected mutation."""
    backend = sys.argv[1]
    processes = run(backend, 'list')
    own_pid = os.getpid()
    row = next(row for row in processes['rows'] if row['pid'] == own_pid)
    assert row['start_time_ticks'].isdigit()
    assert 'command' not in row and 'environment' not in row
    assert 'app_id' not in row
    shared = run(backend, 'list-shared')
    assert shared['presentation_version'] == 1
    cached = next(item for item in shared['rows'] if item['pid'] == own_pid)
    assert cached['start_time_ticks'] == row['start_time_ticks']
    assert cached['cpu_ticks'].isdigit()
    assert isinstance(cached['graphics_clients'], dict)
    assert all(key in cached for key in ('app_id', 'app_name', 'nice', 'virtual_bytes',
                                         'accelerator_percent', 'drm_local_bytes'))
    assert 'command' not in cached and 'environment' not in cached
    performance = run(backend, 'performance')
    assert any(row['resource'] == 'cpu' for row in performance['rows'])
    assert any(row['resource'] == 'memory' for row in performance['rows'])
    inspection = run(backend, 'inspect', str(own_pid), 'limits')
    assert inspection['rows'][0]['pid'] == own_pid
    run(backend, 'inspect', str(own_pid), 'environment', success=False)
    run(backend, 'inspect', str(own_pid), 'general', '0', success=False)
    run(backend, 'inspect', str(own_pid), 'limits', row['start_time_ticks'])
    run(backend, 'session-control', 'session:invalid', '0' * 64, 'terminate', '--yes', success=False)
    startup_fixture(backend)
    child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    try:
        with open(f'/proc/{child.pid}/stat', encoding='utf-8') as stream:
            start = stream.read().rsplit(')', 1)[1].split()[19]
        run(backend, 'nice', str(child.pid), start, '10', success=False)
        run(backend, 'nice', str(child.pid), '0', '10', '--yes', success=False)
        nice = max(10, os.getpriority(os.PRIO_PROCESS, child.pid))
        run(backend, 'nice', str(child.pid), start, str(nice), '--yes')
        assert os.getpriority(os.PRIO_PROCESS, child.pid) == nice
        cpu = min(os.sched_getaffinity(child.pid))
        run(backend, 'affinity', str(child.pid), start, str(cpu), '--yes')
        assert os.sched_getaffinity(child.pid) == {cpu}
        run(backend, 'signal', str(child.pid), '0', 'terminate', '--yes', success=False)
        run(backend, 'signal', str(child.pid), start, 'terminate', success=False)
        assert child.poll() is None
        result = run(backend, 'signal', str(child.pid), start, 'terminate', '--yes')
        assert result['rows'][0]['status'] == 'signal accepted'
        assert child.wait(timeout=5) == -15
    finally:
        if child.poll() is None:
            child.kill()
        child.wait()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
