"""Qualify the compiled Vala snapshot backend without a display or session bus."""

import json
import os
import subprocess
import sys


def run(backend: str, *arguments: str, success: bool = True) -> dict:
    """Run an isolated headless query and validate its versioned response."""
    env = os.environ.copy()
    for name in ('DISPLAY', 'WAYLAND_DISPLAY', 'DBUS_SESSION_BUS_ADDRESS'):
        env.pop(name, None)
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


def main() -> int:
    """Check real process and host data, explicit inspection and rejected mutation."""
    backend = sys.argv[1]
    processes = run(backend, 'list')
    own_pid = os.getpid()
    row = next(row for row in processes['rows'] if row['pid'] == own_pid)
    assert row['start_time_ticks'].isdigit()
    assert 'command' not in row and 'environment' not in row
    performance = run(backend, 'performance')
    assert any(row['resource'] == 'cpu' for row in performance['rows'])
    assert any(row['resource'] == 'memory' for row in performance['rows'])
    inspection = run(backend, 'inspect', str(own_pid), 'limits')
    assert inspection['rows'][0]['pid'] == own_pid
    run(backend, 'inspect', str(own_pid), 'environment', success=False)
    run(backend, 'inspect', str(own_pid), 'general', '0', success=False)
    run(backend, 'inspect', str(own_pid), 'limits', row['start_time_ticks'])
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
