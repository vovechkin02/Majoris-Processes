# Workload and resource management

Version 0.14.0 extends the consumer/server foundation without requiring a GUI on
servers. The `majoris-processes-core` package installs the common, unprivileged
`majoris-processes-workloads` helper. Both `processes` and the desktop Workloads
page invoke that helper, with the same snapshot schema and validation rules.

## Monitoring

```sh
processes workloads --format json
processes workloads --path /system.slice --limit 512
processes workloads --path /system.slice/example.service --unit-ip --format json
processes users --format json
```

Use a specific subtree to inspect a large hierarchy. The desktop page provides a
subtree selector, a sortable virtualized workload table and a selectable detail report. It
collects on map, periodically while visible, and on explicit refresh. It preserves the selected path when possible and supports opening the corresponding process subtree. Processes also offers exact control-group and
nearest service/scope grouping. These are visible-process aggregates, not kernel
cgroup totals. The Users page and CLI include visible real-UID owners even when
logind does not report a login. Such rows have no logind management authority.

The workload provider reports cumulative CPU usage and throttling, quota and
weight, effective CPU and memory node lists, memory use/peak/limits/protections,
swap, memory OOM and limit events, task counts/limits, per-device I/O counters,
I/O weight and limits, CPU/memory/I/O pressure, populated/frozen state, controllers,
and direct PID membership. Optional `--unit-ip` reads the exact subtree-root unit's
systemd ingress/egress counters if already enabled; `--user` selects the user manager.
It never enables accounting. JSON retains nested per-device and pressure records;
CSV preserves their text representation. Null denotes unavailable, `max` unlimited.

CPU percent is per logical CPU (can exceed 100%). Rates use two observations with
the same boot/device/inode and path; counter resets or changed device membership
invalidate the rate. Parent counters include descendants; do not sum parents and
children. Direct PIDs are not recursive, and are capped at 512 per record with a
completeness flag. They are observations, not validated action targets. Each scan
has an eight-second traversal budget, a 4,096-group maximum, depth and pending-list
bounds, bounded file reads and a 32 MiB output budget. The desktop requests up to
512 groups. Limits and permission failures can reduce coverage. The current mount
and cgroup namespace may expose only a subset of the host.

## Confirmed resource controls

Obtain the **full path and exact identity** from `workloads --format json`. The
following commands illustrate the interface; substitute an observed workload you
are authorized to manage. Do not apply example values to production workloads
without reviewing their requirements.

```sh
processes workload-control PATH IDENTITY set --property CPUWeight --value 200 --yes
processes workload-control PATH IDENTITY set --property CPUQuota --value 150% --yes
processes workload-control PATH IDENTITY set --property MemoryMax --value 1073741824 --yes
processes workload-control PATH IDENTITY set --property IOReadBandwidthMax --value '/dev/sdb 10485760' --yes
processes workload-control PATH IDENTITY freeze --yes
processes workload-control PATH IDENTITY thaw --yes
```

Supported properties are CPUWeight, CPUQuota, MemoryMin, MemoryLow, MemoryHigh,
MemoryMax, MemorySwapMax, TasksMax, IOWeight, IOReadBandwidthMax, IOWriteBandwidthMax,
IOReadIOPSMax, IOWriteIOPSMax, AllowedCPUs and AllowedMemoryNodes. Byte values are
integers; memory/task limits and CPUQuota accept `infinity`. I/O limits require an
existing block device and a positive numeric rate. The kernel and manager may reject
unsupported controllers, properties or values. Changes are runtime-only by default;
`--persistent` requests persisted unit settings. `--authorize` allows systemd's
normal interactive authorization mechanism; no custom elevation helper is used.

The provider rejects root, selected protected top-level slices, init, user manager
and its own workload or ancestors. It verifies boot, directory identity and exact
systemd ControlGroup twice before submission. Unit actions are not inode-atomic;
there is a residual unit replacement race between validation and manager acceptance.
A successful response means systemd accepted the request, not that every effective
limit has been verified. Refresh and inspect the actual values. A timeout does not
prove a submitted request was rolled back. Arbitrary non-systemd cgroups are read-only.
No raw cgroup control files are written. Users need existing systemd authorization.

## I/O scheduling

```sh
processes io-priority PID START_TIME_TICKS 6 --yes
processes io-priority PID START_TIME_TICKS idle --yes
processes io-priority PID START_TIME_TICKS default --yes
```

The GTK process menu uses the same native operation. General process properties display the observed leader I/O class and level. Default, best effort 0–7 and
idle are supported; real-time I/O priority is excluded. The existing guarded
thread-group traversal validates the process and thread lifetime. Changes are
non-atomic, future threads may differ, and failures can leave earlier threads
modified. No privileges are added. Effective scheduling depends on the kernel
and block I/O scheduler.

## Engineering boundaries

| Decision | Intent and ownership |
|---|---|
| Shared workload adapter | Translates kernel files and fixed systemd calls to the common snapshot contract. CLI/GTK do not duplicate the collector. |
| Composition | Existing process and user models retain their own collection semantics. Workloads is a separate capability, not a subclass of process snapshots. |
| No generic command framework | A bounded, fixed command/property allowlist is safer than speculative command factories or direct cgroup writes. |
| Existing GObject signals | GTK selection and action callbacks are delivered on the main context; the page owns its read subprocess and stops it when hidden. Mutation requests are not automatically canceled or replayed. |

The helper has no persistent storage, background privilege, remote listener or
new mandatory dependency beyond Python. It runs under the caller's existing
permissions. Subsequent priorities will add historical collection, alerts, broader
service/runtime inventory and large-system qualification. Direct workload-to-service navigation and a sortable live multi-workload table
remain outstanding; unit names and existing service search provide manual correlation.


## Workload navigation (0.22.0)

Sort the bounded current page by path, CPU, memory, tasks or read/write rate.
Full paths identify parentage; unknown measurements sort last. Selection is
retained only for the same path and cgroup lifetime. View Service filters the
explicitly selected manager and selects an exact matching observed control group.
Go to Workload uses the service's observed control group. Services outside the
accounting rotation may not expose it. Navigation does not grant authorization.
