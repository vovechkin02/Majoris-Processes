# Local service and runtime administration

Server Priority 5 extends the existing Advanced System page and GTK-independent
`majoris-processes-system` helper. No graphical dependencies are added to the
core, and all runtime tools are optional. Existing Services operations and
workload resource management remain available.

## Usage

```sh
processes service-details --search nginx --format json
processes service-details --user --format json
processes timers --format json
processes jobs --format json
processes containers --format json
processes containers --vendor --format json
```

Service health includes restart count, exit status, activation duration when
available, cgroup, CPU time, memory, task counts, I/O and IP accounting. IP and
I/O counters are only shown when the corresponding accounting is enabled.
Timer fields are the native systemd timestamp strings (not normalized wall-clock
values); job rows reflect the momentary manager queue. Searches on service and
timer inventory are applied to unit names before detail queries. Only the local
system manager and current user manager are supported.

`containers` initially discovers read-only candidates from visible process cgroup
membership. The optional `--vendor` flag (separate opt-in checkbox in the GUI)
queries installed local Docker, Podman, libvirt system/session, machinectl and
containerd tools. Docker uses the system Unix socket, Podman uses its local
store, and libvirt uses explicit local QEMU URIs. No remote context selection,
credential retrieval or daemon installation is performed. Inferred and verified
rows remain separate to retain provenance. Matching verified full container IDs
can carry the inferred group's CPU, memory, I/O, task and pressure counters;
libvirt optionally reports numeric CPU, balloon, block and interface counters.
These are cumulative observations, not normalized utilization rates. Containerd
and machinectl observations are read-only. Runtime-specific network accounting,
complete VM-to-host-process mapping and container rootless Docker endpoints are
not implemented. See Workloads for measured cgroup rates and resource controls.

## Management

Select a verified row in Advanced System and press Manage, or use the CLI. Copy
the complete `target` and `identity` fields from JSON inventory; the text table
may truncate values. Do not reuse identities after a state change.

```sh
processes service-control UNIT IDENTITY mask --yes
processes service-control UNIT IDENTITY unmask --persistent --yes
processes manager-reload --user --yes
processes runtime-control TARGET IDENTITY pause --runtime podman --yes
```

Unit-file changes default to runtime-only; use `--persistent` explicitly for
persistent enable, disable, mask and unmask. Start/stop/restart/reload/reset-failed
use the native manager, and daemon-reload is a separate confirmed CLI request.
Docker/Podman start, stop, restart, pause and resume use full container IDs;
stop/restart have a ten-second grace period and the runtime can force-stop the
container afterward. Libvirt start, shutdown, reboot, suspend and resume use VM
UUIDs. No container removal, VM destruction, forced VM reset, runtime installation,
privilege escalation or provisioning is provided.

The caller's existing systemd/runtime authorization is authoritative. Runtime
socket access may itself confer substantial host privileges; do not grant such
access merely to enable monitoring. Queries avoid secrets, environment values,
command lines, disk paths and interface names from runtime inspection. Process
membership and target identities are optimistic checks, not atomic authorization
or transaction boundaries. A completed command is not necessarily a completed
shutdown/reboot; refresh state. A timeout may leave a submitted operation running;
never automatically retry. GUI mutations cannot be canceled as if rolled back.

## Architecture and verification

`runtime_commands.py` owns the fixed executable, local endpoint, subprocess
lifetime and output/deadline boundary. `service_admin.py` translates systemd
unit and job records, validates exact identifiers and dispatches an allowlist.
`runtime_inventory.py` adapts independently varying runtime interfaces to the
existing versioned observation envelope. The adapters are simple functions
selected by a closed runtime vocabulary; no speculative GoF class hierarchy is
needed. The existing Advanced System table and CLI consume the same protocol.
The read-only cgroup candidate path uses pinned directories and selected kernel
files, and does not launch a full workload scan per candidate. The existing
Workloads collector remains the source of detailed rate calculations and controls.
No changes to the existing systemd service client contract or personal history
schema are required. Snapshot collection is bounded (128 detailed units or runtime
objects per adapter, 32,768 proc entries, up to 128 retained member IDs per group,
8-second observation budget). Results can be incomplete on large systems or when
permissions deny access; missing measurements remain unavailable.

The new unit tests use controlled runtime replies and temporary proc/cgroup
fixtures, not real service changes. Native runtime and desktop verification must
be completed on a Debian 13 host with the applicable optional runtimes installed.


## Runtime management completion (0.22.0)

`containers --vendor --format json` additionally checks the calling nonroot
user's conventional `/run/user/UID/docker.sock` when its directory is private
and owned, and the endpoint is an owned Unix socket (not a symlink). Use the
`docker-rootless` runtime name. Remote endpoint overrides are not honored.
The `nspawn` adapter requires an exact registered name, container class, nspawn
service, machine ID, registration time and readable stable leader lifetime.
Supported operations are graceful `stop` (poweroff) and `restart` (reboot).
Unregistered machine start, forced termination and pause/resume are unsupported.
Use returned target and identity tokens; actions are optimistic, not atomic.

Container and machine rows may include observed process members and network
namespace byte counters. These counters are cumulative and namespace-wide,
not exclusive workload attribution. VM rows can associate a visible QEMU
executable with an exact `-uuid` argument and a stable PID/cgroup, without
returning the command line. Host cgroup and guest accounting are separate.
Association is best-effort evidence, not proof of privileged runtime ownership.
Containerd remains read-only. Continuous per-runtime graphs are not included.


### Runtime counter continuity (0.27.0)

Storage byte rates require the same complete device inventory and disk lifetime
evidence across the two retained observations. An individual device reset
invalidates the aggregate rate even if the total increases. Network byte rates
require a matching interface identity observed on both sides of the counter read
in the collector's own network namespace. Foreign namespaces and unidentifiable
interfaces retain cumulative counters only. No namespace entry or additional
permissions are requested. The remaining shared-namespace attribution caveat
still applies. Existing retained historical rates are not rewritten.


## Headless administration parity (0.31.0)

The containerd adapter supports a graceful `stop` request for a verified running
namespaced task. It sends SIGTERM to the task's init process, not to an arbitrary
host PID, through the existing local `ctr` endpoint. It does not wait for exit,
force-stop, delete or create a task. Pause/resume remain available. The earlier
0.22.0 read-only containerd and nspawn freezer limitations describe that older
release, not the current capability set.
