"""Discover local container and VM workloads and authorize exact runtime operations."""

import hashlib
import json
import os
from pathlib import Path
import re
import stat
import socket
import time

from observations import Budget, entries, unsigned
from runtime_commands import boot_id, invoke, properties
from runtime_history import io_devices

CONTAINER_ID = re.compile(r'[0-9a-f]{64}\Z')
UUID = re.compile(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z')
CGROUP_ID = re.compile(r'(?:docker-|libpod-|cri-containerd-|crio-)?([0-9a-f]{64})(?:\.scope)?\Z')
CONTAINER_RUNTIMES = ('docker', 'podman', 'docker-rootless')
RUNTIMES = (*CONTAINER_RUNTIMES, 'libvirt-system', 'libvirt-session', 'nspawn', 'containerd')
MACHINE_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\Z')
ACTIONS = ('start', 'stop', 'restart', 'pause', 'resume')


def rootless_socket(runtime_root: Path = Path('/run/user')) -> Path:
    """Resolve only the calling user's conventional, owned local Docker socket."""
    uid = os.getuid()
    directory = runtime_root / str(uid)
    endpoint = directory / 'docker.sock'
    try:
        parent, info = directory.lstat(), endpoint.lstat()
        if (uid == 0 or parent.st_uid != uid or not stat.S_ISDIR(parent.st_mode) or
                parent.st_mode & 0o077 or info.st_uid != uid or not stat.S_ISSOCK(info.st_mode)):
            raise ValueError('Rootless Docker endpoint is not a private owned socket')
    except OSError as error:
        raise ValueError('Rootless Docker endpoint unavailable') from error
    return endpoint


def base(runtime: str) -> list[str]:
    """Choose a fixed local endpoint and never honor a remote runtime context."""
    if runtime == 'docker':
        return ['/usr/bin/docker', '--host=unix:///run/docker.sock']
    if runtime == 'docker-rootless':
        return ['/usr/bin/docker', '--host=unix://' + str(rootless_socket())]
    if runtime == 'containerd':
        return ['/usr/bin/ctr', '--address', '/run/containerd/containerd.sock']
    if runtime == 'nspawn':
        return ['/usr/bin/machinectl', '--no-pager', '--no-ask-password']
    if runtime == 'podman':
        return ['/usr/bin/podman', '--remote=false']
    if runtime in ('libvirt-system', 'libvirt-session'):
        return ['/usr/bin/virsh', '--connect', 'qemu:///' + runtime.split('-')[1]]
    raise ValueError('Unsupported local runtime')


def proc_group(proc: Path, pid: int, budget: Budget) -> tuple[str, str] | None:
    """Read a process lifetime and unified cgroup, rejecting PID reuse during collection."""
    directory = proc / str(pid)
    before = budget.read(directory / 'stat', 16384)
    text = budget.read(directory / 'cgroup', 16384)
    second_group = budget.read(directory / 'cgroup', 16384)
    after = budget.read(directory / 'stat', 16384)
    if before is None or after is None or text is None or text != second_group:
        return None
    first = before.rpartition(')')[2].split()
    last = after.rpartition(')')[2].split()
    if len(first) <= 19 or len(last) <= 19 or first[19] != last[19]:
        return None
    path = next((line[3:] for line in text.splitlines() if line.startswith('0::/')), '')
    if not path or '..' in path.split('/'):
        return None
    return path, first[19]


def block_identities(value: object, sysfs: Path, budget: Budget) -> dict[str, str]:
    """Capture visible block device identity, including disk sequence when available."""
    identities = {}
    for name in io_devices(value):
        if not budget.available():
            break
        path = sysfs / 'dev/block' / name
        try:
            resolved = path.resolve(strict=True)
            info = resolved.stat()
            sequence = budget.number(resolved / 'diskseq')
            if sequence is None and (resolved / 'partition').is_file():
                sequence = budget.number(resolved.parent / 'diskseq')
            if sequence is not None and path.resolve(strict=True) == resolved:
                identities[name] = f'{info.st_dev}:{info.st_ino}:{sequence}'
        except OSError:
            continue
    return identities


def group_metrics(path: str, sysfs: Path, budget: Budget) -> dict:
    """Read cumulative workload counters from a pinned cgroup directory, never write it."""
    parts = path.split('/')[1:]
    if not path.startswith('/') or not parts or any(p in ('', '.', '..') for p in parts):
        return {}
    fd = None
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    result = {}
    try:
        fd = os.open(sysfs / 'fs/cgroup', flags)
        for part in parts:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        info = os.fstat(fd)
        result['group_identity'] = f'{info.st_dev}:{info.st_ino}'
        for name in ('cpu.stat', 'cpu.max', 'memory.current', 'memory.max', 'memory.swap.current',
                     'pids.current', 'pids.max', 'io.stat', 'cpu.pressure', 'memory.pressure',
                     'io.pressure'):
            if not budget.available():
                break
            try:
                handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                with os.fdopen(handle, 'rb') as stream:
                    value = stream.read(65537)
                if len(value) <= 65536:
                    text = value.decode('ascii', errors='replace').strip()
                    if name == 'io.stat':
                        first = block_identities(text, sysfs, budget)
                        # Re-read the counter table after identifying the devices.
                        handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                                         dir_fd=fd)
                        with os.fdopen(handle, 'rb') as second:
                            latest = second.read(65537)
                        if len(latest) <= 65536:
                            text = latest.decode('ascii', errors='replace').strip()
                            last = block_identities(text, sysfs, budget)
                            result['io_device_identities'] = (last if first == last else {})
                        if io_devices(text) and len(result.get('io_device_identities', {})) != len(io_devices(text)):
                            budget.warnings.add('Some runtime storage identities unavailable; rates omitted')
                    result[name] = unsigned(text) if unsigned(text) is not None else text
            except OSError:
                continue
    except OSError:
        pass
    finally:
        if fd is not None:
            os.close(fd)
    return result


def cgroup_inventory(proc: Path, sysfs: Path, budget: Budget) -> list[dict]:
    """Infer candidate workloads from visible process cgroups, not from executable names."""
    groups = {}
    for directory in entries(proc, budget, 32768):
        if not budget.available():
            break
        if not directory.name.isdecimal():
            continue
        pid = int(directory.name)
        observed = proc_group(proc, pid, budget)
        if observed is None:
            continue
        path, ticks = observed
        parts = path.split('/')
        for index, part in enumerate(parts):
            match = CGROUP_ID.fullmatch(part)
            vm = part.startswith('machine-qemu') and part.endswith('.scope')
            machine = part.startswith('machine-') and part.endswith('.scope')
            if not (match or vm or machine):
                continue
            group = '/'.join(parts[:index + 1])
            if group not in groups:
                groups[group] = {'resource': group, 'metric': 'VM candidate' if vm else
                                 'Machine candidate' if machine else 'Container candidate',
                                 'value': 'Observed', 'unit': '',
                                 'detail': 'Inferred from cgroup; runtime identity not verified',
                                 'cgroup': group, 'observed_processes': [],
                                 'container_id': match[1] if match else None}
            members = groups[group]['observed_processes']
            if len(members) < 128:
                members.append({'pid': pid, 'start_time_ticks': ticks})
            break
    for row in groups.values():
        row['accounting'] = group_metrics(row['cgroup'], sysfs, budget)
    return list(groups.values())


def containerd_target(target: str) -> tuple[str, str]:
    """Validate a namespaced exact task identifier without accepting options or paths."""
    parts = target.split('/')
    if len(parts) != 2 or any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}',
                                              part) for part in parts):
        raise ValueError('Expected an exact containerd namespace/task identifier')
    return parts[0], parts[1]


def containerd_tasks(namespace: str, budget: Budget) -> dict:
    """Return visible tasks from the fixed local endpoint without reading task secrets."""
    containerd_target(namespace + '/placeholder')
    text = invoke(base('containerd') + ['--namespace', namespace, 'tasks', 'list'], budget)
    result = {}
    for line in (text or '').splitlines()[1:]:
        fields = line.split()
        if len(fields) < 3:
            continue
        try:
            containerd_target(namespace + '/' + fields[0])
        except ValueError:
            continue
        pid = unsigned(fields[1])
        if pid is not None:
            result[fields[0]] = (pid, fields[2])
    return result


def inspect_containerd(target: str, budget: Budget, required: bool = False) -> dict:
    """Bind a local task to a visible process lifetime and exact runtime state."""
    namespace, task = containerd_target(target)
    values = containerd_tasks(namespace, budget).get(task)
    if values and values[0] > 0:
        observed = proc_group(Path('/proc'), values[0], budget)
        if observed is not None:
            return {'target': target, 'name': task, 'state': values[1], 'pid': values[0],
                    'start_time_ticks': observed[1], 'cgroup': observed[0]}
    if required:
        raise ValueError('Verified containerd task lifetime unavailable')
    return {}


def inspect(runtime: str, target: str, budget: Budget, required: bool = False) -> dict:
    """Inspect only selected identity/state fields; never expose environment or secrets."""
    if runtime == 'containerd':
        return inspect_containerd(target, budget, required)
    if runtime in CONTAINER_RUNTIMES:
        if not CONTAINER_ID.fullmatch(target):
            raise ValueError('A full container ID is required')
        template = '{{json .Id}}\n{{json .Name}}\n{{json .State.Status}}\n' \
                   '{{json .State.Pid}}\n{{json .State.StartedAt}}'
        text = invoke(base(runtime) + ['inspect', '--type=container', '--format', template,
                                      '--', target], budget, required=required)
        try:
            actual, name, state, pid, started = [json.loads(line) for line in
                                                 (text or '').splitlines()]
            if actual != target or type(pid) is not int or pid < 0:
                raise ValueError('Runtime returned a different identity')
            return {'target': actual, 'name': str(name), 'state': str(state), 'pid': pid,
                    'started': str(started)}
        except (ValueError, TypeError):
            if required:
                raise ValueError('Invalid container inspection reply')
            return {}
    if runtime == 'nspawn':
        if not MACHINE_NAME.fullmatch(target):
            raise ValueError('Invalid exact machine name')
        fields = properties(invoke(base(runtime) + ['show', '--property=Name,Id,Class,Service,Leader,TimestampMonotonic,State,Unit',
                                                  '--', target], budget, required=required))
        pid = unsigned(fields.get('Leader', ''))
        if (fields.get('Name') != target or fields.get('Class') != 'container' or
                fields.get('Service') != 'systemd-nspawn' or not pid or
                not unsigned(fields.get('TimestampMonotonic', '')) or
                not re.fullmatch(r'[0-9a-f]{32}', fields.get('Id', '')) or
                fields.get('Id') == '0' * 32):
            if required:
                raise ValueError('Verified registered nspawn machine unavailable')
            return {}
        observed = proc_group(Path('/proc'), pid, budget)
        if not observed:
            if required:
                raise ValueError('Machine leader lifetime unavailable')
            return {}
        return {'target': target, 'name': target, 'state': fields.get('State'),
                'pid': pid, 'started': fields['TimestampMonotonic'], 'machine_id': fields['Id'],
                'machine_unit': fields.get('Unit'), 'start_time_ticks': observed[1]}
    if not UUID.fullmatch(target):
        raise ValueError('A canonical VM UUID is required')
    text = invoke(base(runtime) + ['dominfo', target], budget, required=required)
    values = dict(line.split(':', 1) for line in (text or '').splitlines() if ':' in line)
    values = {key.strip(): value.strip() for key, value in values.items()}
    if values.get('UUID') != target:
        if required:
            raise ValueError('VM identity unavailable or changed')
        return {}
    return {'target': target, 'name': values.get('Name', target),
            'state': values.get('State'), 'domain_id': values.get('Id'),
            'vcpus': values.get('CPU(s)'), 'cpu_time': values.get('CPU time'),
            'used_memory': values.get('Used memory'), 'max_memory': values.get('Max memory')}


def identity(runtime: str, values: dict) -> str:
    """Bind a lifecycle request to the runtime, exact object and observed execution state."""
    keys = ('target', 'state', 'pid', 'started', 'domain_id', 'machine_id', 'start_time_ticks', 'machine_unit', 'cgroup')
    return hashlib.sha256(json.dumps([boot_id(), runtime, *(values.get(k) for k in keys)]).encode()).hexdigest()


def vm_counters(runtime: str, target: str, budget: Budget) -> dict:
    """Read numeric libvirt counters without retaining disk paths or interface names."""
    text = invoke(base(runtime) + ['domstats', '--raw', '--cpu-total', '--balloon',
                                  '--block', '--interface', target], budget)
    counters = {}
    for line in (text or '').splitlines():
        key, sep, value = line.strip().partition('=')
        if not sep or not re.fullmatch(r'(?:cpu|balloon|block|net)\.[a-zA-Z0-9_.]+', key):
            continue
        number = unsigned(value)
        if number is not None and number != 2**64 - 1:
            counters[key] = number
    return counters


def vm_members(target: str, candidates: list[dict], proc: Path, budget: Budget) -> dict:
    """Associate only a visible QEMU process with an exact UUID and unchanged lifetime."""
    matches = []
    for candidate in candidates:
        if candidate.get('metric') != 'VM candidate':
            continue
        for member in candidate.get('observed_processes', []):
            if not budget.available():
                return {}
            pid = member['pid']
            before = proc_group(proc, pid, budget)
            if before is None or before[1] != member['start_time_ticks']:
                continue
            directory = proc / str(pid)
            try:
                executable = Path(os.readlink(directory / 'exe')).name
            except OSError:
                continue
            if not (executable.startswith('qemu-system-') or executable in ('qemu-kvm', 'kvm')):
                continue
            command = budget.read(directory / 'cmdline', 65536)
            if not command:
                continue
            arguments = command.split('\0')
            uuids = [arguments[index + 1] for index, value in enumerate(arguments[:-1])
                     if value == '-uuid']
            if uuids != [target] or proc_group(proc, pid, budget) != before:
                continue
            group = candidate['cgroup']
            if before[0] == group or before[0].startswith(group + '/'):
                matches.append((candidate, member))
    if len(matches) != 1:
        return {}
    candidate, member = matches[0]
    return {'cgroup': candidate['cgroup'], 'host_process': member,
            'host_cgroup_accounting': candidate['accounting'],
            'association': 'Observed QEMU executable, UUID argument and stable PID lifetime'}


def local_interface_identities(directory: Path, proc: Path, sysfs: Path, budget: Budget) -> dict:
    """Read interface identity only in the caller's verified network namespace."""
    try:
        if not (directory / 'ns/net').samefile(proc / 'self/ns/net'):
            return {}
    except OSError:
        return {}
    result = {}
    for path in entries(sysfs / 'class/net', budget, 256):
        try:
            index = socket.if_nametoindex(path.name)
            info = path.stat()
            link = budget.number(path / 'iflink')
            address = budget.read(path / 'address', 128)
            if (budget.number(path / 'ifindex') == index and link is not None and address and
                    socket.if_nametoindex(path.name) == index and path.stat().st_ino == info.st_ino):
                result[path.name] = f'{index}:{link}:{info.st_dev}:{info.st_ino}:{address.strip()}'
        except OSError:
            continue
    return result


def network_namespace(pid: int, ticks: str, proc: Path, budget: Budget,
                      sysfs: Path = Path('/sys')) -> dict:
    """Read namespace-wide counters without claiming exclusive container traffic."""
    directory = proc / str(pid)
    before = proc_group(proc, pid, budget)
    if before is None or before[1] != ticks:
        return {}
    try:
        namespace = (directory / 'ns/net').stat()
        first = local_interface_identities(directory, proc, sysfs, budget)
        text = budget.read(directory / 'net/dev', 65536)
        last = local_interface_identities(directory, proc, sysfs, budget)
        after = (directory / 'ns/net').stat()
        if text is None or (namespace.st_dev, namespace.st_ino) != (after.st_dev, after.st_ino):
            return {}
    except OSError:
        return {}
    counters = {}
    for line in text.splitlines()[2:]:
        name, sep, body = line.rpartition(':')
        parts = body.split()
        if not sep or len(parts) != 16:
            continue
        rx, tx = unsigned(parts[0]), unsigned(parts[8])
        if rx is not None and tx is not None:
            name = name.strip()
            counters[name] = {'rx_bytes': rx, 'tx_bytes': tx}
            if name in first and first[name] == last.get(name):
                counters[name]['interface_identity'] = first[name]
    if not counters or proc_group(proc, pid, budget) != before:
        return {}
    if any(name != 'lo' and 'interface_identity' not in value for name, value in counters.items()):
        budget.warnings.add('Some namespace interface identities unavailable; rates omitted')
    return {'network_namespace': f'{namespace.st_dev}:{namespace.st_ino}',
            'namespace_network_counters': counters,
            'network_scope': 'Namespace-wide cumulative counters; namespace may be shared'}


def adapter_targets(runtime: str, budget: Budget, after: str = '') -> list[str]:
    """Enumerate exact targets before spending the detail-query budget."""
    if runtime == 'containerd':
        text = invoke(base(runtime) + ['namespaces', 'list', '--quiet'], budget)
        targets = []
        namespaces = sorted({name for name in (text or '').splitlines()
                             if not after or name + '/' >= after.split('/', 1)[0] + '/'})
        if len(namespaces) > 256:
            budget.warnings.add('Containerd namespace discovery capped at 256')
        for namespace in namespaces[:256]:
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', namespace):
                continue
            if not budget.available():
                break
            targets.extend(namespace + '/' + task for task in containerd_tasks(namespace, budget)
                           if namespace + '/' + task > after)
            if len(targets) > 128:
                break
        return sorted(set(targets))[:129]
    if runtime == 'nspawn':
        text = invoke(base(runtime) + ['--no-legend', 'list'], budget)
        return sorted({line.split()[0] for line in (text or '').splitlines()
                       if line.split() and MACHINE_NAME.fullmatch(line.split()[0])})
    try:
        command = base(runtime)
    except ValueError:
        return []
    args = ['ps', '--all', '--quiet', '--no-trunc'] if runtime in CONTAINER_RUNTIMES else [
        'list', '--all', '--uuid']
    text = invoke(command + args, budget)
    pattern = CONTAINER_ID if runtime in CONTAINER_RUNTIMES else UUID
    return sorted({line.strip() for line in (text or '').splitlines()
                   if pattern.fullmatch(line.strip())})


def runtime_row(runtime: str, target: str, candidates: list[dict], proc: Path,
                sysfs: Path, budget: Budget) -> dict | None:
    """Build a verified runtime row and retain only stable associated counters."""
    try:
        values = inspect(runtime, target, budget)
    except ValueError:
        budget.warnings.add(f'{runtime} target became unavailable')
        return None
    if not values:
        if runtime in ('containerd', 'nspawn'):
            return {'resource': target, 'metric': runtime, 'value': 'Listed', 'unit': '',
                    'detail': 'Runtime-listed target; execution lifetime unavailable'}
        return None
    result = {'resource': values['name'], 'metric': runtime, 'value': values['state'],
              'unit': '', 'detail': target, 'runtime': runtime,
              'identity': identity(runtime, values), **values}
    if runtime.startswith('libvirt-'):
        result['accounting'] = vm_counters(runtime, target, budget)
        result.update(vm_members(target, candidates, proc, budget))
        if result.get('host_process'):
            member = result['host_process']
            before = proc_group(proc, member['pid'], budget)
            result['host_cgroup_accounting'] = group_metrics(result['cgroup'], sysfs, budget)
            if before is None or before[1] != member['start_time_ticks'] or (
                    proc_group(proc, member['pid'], budget) != before):
                return None
    else:
        pid = values.get('pid', 0)
        observed = proc_group(proc, pid, budget) if pid else None
        if observed and observed[1] == values.get('start_time_ticks', observed[1]):
            group, ticks = observed
            # A verified leader alone does not establish exclusive group ownership.
            parts = group.split('/')
            exact_group = None
            for index, part in enumerate(parts):
                match = CGROUP_ID.fullmatch(part)
                if runtime == 'nspawn':
                    matched = part == values.get('machine_unit') and part.startswith('machine-')
                else:
                    matched = match is not None and match[1] == target.split('/')[-1]
                if matched:
                    exact_group = '/'.join(parts[:index + 1])
                    break
            if exact_group:
                candidate = next((item for item in candidates
                                  if item['cgroup'] == exact_group), None)
                result['cgroup'] = exact_group
                result['accounting'] = group_metrics(exact_group, sysfs, budget)
                if proc_group(proc, pid, budget) != observed:
                    return None
                result['observed_processes'] = (candidate['observed_processes'] if candidate else
                                                [{'pid': pid, 'start_time_ticks': ticks}])
                result['start_time_ticks'] = ticks
                result.update(network_namespace(pid, ticks, proc, budget, sysfs))
            elif runtime == 'containerd':
                # Keep the observed task group as context, not exclusive accounting.
                result['cgroup'] = group
    # Verify the runtime still describes the same object after collecting counters.
    try:
        after = inspect(runtime, target, budget)
    except ValueError:
        return None
    if not after or identity(runtime, after) != result['identity']:
        budget.warnings.add('Some runtime identities changed during collection')
        return None
    result['detail'] += ' | ' + result['cgroup'] if result.get('cgroup') else ''
    return result


def inventory(proc: Path, sysfs: Path, budget: Budget, vendor: bool,
              *, runtime_filter: str | None = None, after: str | None = None,
              limit: int = 128, search: str = '', page: dict | None = None) -> list[dict]:
    """Page through visible candidates and verified runtime targets in stable order."""
    if runtime_filter is not None and runtime_filter not in RUNTIMES:
        raise ValueError('Unsupported runtime filter')
    if runtime_filter is not None and not vendor:
        raise ValueError('Runtime filtering requires --vendor')
    if after is not None and (len(after) > 8192 or '\x00' in after or '|' not in after):
        raise ValueError('Invalid runtime continuation')
    # Reserve runtime query time rather than letting the candidate scan consume it all.
    discovery = Budget(min(2.0, max(0.01, budget.deadline - time.monotonic()))) if vendor else budget
    candidates = cgroup_inventory(proc, sysfs, discovery)
    budget.warnings.update(discovery.warnings)
    result = []
    last = after or ''
    more = False
    page_limit = min(limit, 128)
    attempted = 0
    stages = ([] if runtime_filter else [('candidate', sorted(
        (item['cgroup'] for item in candidates)))])
    candidate_map = {item['cgroup']: item for item in candidates}
    # Stage ordering is lexical to keep continuation deterministic across invocations.
    adapters = sorted([runtime_filter] if runtime_filter else RUNTIMES) if vendor else []
    for adapter in ['candidate'] + adapters:
        if adapter == 'candidate':
            if not stages:
                continue
            targets = stages[0][1]
        else:
            if last and adapter < last.split('|', 1)[0]:
                continue
            if not budget.available():
                more = True
                break
            adapter_after = (after.split('|', 1)[1] if after and
                             after.split('|', 1)[0] == adapter else '')
            targets = adapter_targets(adapter, budget, adapter_after)
        for target in targets:
            key = adapter + '|' + target
            if key <= (after or ''):
                continue
            if attempted >= page_limit or not budget.available():
                more = True
                break
            attempted += 1
            last = key
            item = candidate_map[target] if adapter == 'candidate' else runtime_row(
                adapter, target, candidates, proc, sysfs, budget)
            if item is not None and (not search or search.casefold() in str(item).casefold()):
                result.append(item)
        if more:
            break
    if page is not None:
        page['next_after'] = last if more and last != (after or '') else None
        page['attempted'] = attempted
    if more:
        budget.warnings.add('Runtime page incomplete; continue from next_after when available')
    return result


def control_machine_scope(values: dict, action: str, budget: Budget) -> dict:
    """Freeze or thaw only the exact registered machine scope, never a broader slice."""
    unit = values.get('machine_unit', '')
    if not re.fullmatch(r'machine-[A-Za-z0-9_.\\-]+\.scope', unit):
        raise ValueError('Registered machine scope unavailable')
    command = ['/usr/bin/systemctl', '--system', '--no-pager', '--no-ask-password']
    fields = properties(invoke(command + ['show', '--property=Id,ControlGroup,FreezerState',
                                          '--', unit], budget, required=True))
    observed = proc_group(Path('/proc'), values['pid'], budget)
    group = fields.get('ControlGroup', '')
    expected = 'running' if action == 'pause' else 'frozen'
    if (fields.get('Id') != unit or fields.get('FreezerState') != expected or
            not group.startswith('/machine.slice/') or group.rsplit('/', 1)[-1] != unit or
            observed is None or observed[1] != values['start_time_ticks'] or
            not (observed[0] == group or observed[0].startswith(group + '/'))):
        raise ValueError('Exact machine freezer state or leader lifetime unavailable')
    invoke(command + ['freeze' if action == 'pause' else 'thaw', '--', unit],
           budget, required=True)
    return {'resource': values['target'], 'metric': action,
            'value': 'Runtime command completed', 'unit': '',
            'detail': 'Verified machine scope; refresh to verify final state'}


def control(runtime: str, target: str, expected: str, action: str, budget: Budget) -> dict:
    """Revalidate exact runtime state and request an explicitly confirmed lifecycle action."""
    if runtime not in RUNTIMES or action not in ACTIONS:
        raise ValueError('Unsupported runtime or lifecycle action')
    values = inspect(runtime, target, budget, required=True)
    if identity(runtime, values) != expected:
        raise ValueError('Runtime target changed; refresh before acting')
    if runtime == 'containerd':
        expected_state = {'stop': 'RUNNING', 'pause': 'RUNNING', 'resume': 'PAUSED'}.get(action)
        if expected_state is None or values['state'].upper() != expected_state:
            raise ValueError('Containerd supports graceful stop or pause of running and resume of paused tasks')
        namespace, task = containerd_target(target)
        operation = ['kill', '--signal', 'SIGTERM', task] if action == 'stop' else [action, task]
        invoke(base(runtime) + ['--namespace', namespace, 'tasks', *operation],
               budget, required=True)
        return {'resource': target, 'metric': action, 'value': 'Runtime command completed',
                'unit': '', 'detail': ('SIGTERM requested; no forced stop or task deletion; ' if action == 'stop' else '') +
                'Refresh to verify final state; validation is not atomic'}
    if runtime == 'nspawn':
        if action in ('pause', 'resume'):
            return control_machine_scope(values, action, budget)
        if action not in ('stop', 'restart'):
            raise ValueError('Registered nspawn supports poweroff, reboot and verified scope freezing')
        arguments = ['poweroff' if action == 'stop' else 'reboot', '--', target]
    elif runtime.startswith('libvirt-'):
        verbs = {'start': 'start', 'stop': 'shutdown', 'restart': 'reboot',
                 'pause': 'suspend', 'resume': 'resume'}
        arguments = [verbs[action], target]
    else:
        verb = 'unpause' if action == 'resume' else action
        # The runtime may force-stop after the explicitly documented grace period.
        options = ['--time', '10'] if action in ('stop', 'restart') else []
        arguments = [verb, *options, '--', target]
    invoke(base(runtime) + arguments, budget, required=True)
    return {'resource': target, 'metric': action, 'value': 'Runtime command completed',
            'unit': '', 'detail': 'Refresh to verify final state; validation is not atomic'}
