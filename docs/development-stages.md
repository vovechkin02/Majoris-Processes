# Development stages

The application targets relevant feature parity with GNOME System Monitor, Windows 11
Task Manager and macOS Activity Monitor, using native Linux facilities. Stages 1 through 11 provide the foundation, process management, core and advanced performance dashboard, process details, service management, user/session management, startup application management, persistent application history, advanced diagnostics, and desktop integration.
The original stages are retained. The owner reports that the preceding checkout was compiled and corrected with Codex; new changes require separate qualification. See the current server extension below.

| Stage | Scope | Status |
|---|---|---|
| 1 | Vala/Meson foundation, XML UI, navigation, settings, models | Implemented; native qualification pending |
| 2 | Process enumeration, application grouping, sorting, filtering, actions and authorization | Implemented in source; native helper verified; Vala/GTK and Polkit qualification pending |
| 3 | CPU, memory, swap, disks, network and pressure graphs | Implemented in source; native address adapter verified; Vala/GTK qualification pending |
| 4 | GPU, NPU, thermal, power and detailed hardware statistics | Implemented in source with hardware-dependent gaps; native NVML fixture verified; Vala/GTK and hardware qualification pending |
| 5 | Details, process properties, threads, open files and memory maps | Implemented in source; Vala/GTK qualification pending |
| 6 | System and user services using systemd | Implemented in source; live systemd and Vala/GTK qualification pending |
| 7 | User sessions, resource aggregation and management | Implemented in source with accounting limitations; native regression checks passed; live logind and Vala/GTK qualification pending |
| 8 | XDG autostart, user services and startup impact | Implemented in source with limited activation-based accounting; native regression checks passed; Vala/GTK and live manager qualification pending |
| 9 | Background accounting, application history, energy history | Implemented with observed-only accounting; Python/SQLite tests passed; Vala/GTK and installed user-service qualification pending |
| 10 | Sampling, wait analysis, core dumps and diagnostics | Implemented in source with Linux permission and tooling limitations; Python tests passed; Vala/GTK and live debugger qualification pending |
| 11 | Dock, shortcuts, compact mode, Files and Disks integration | Implemented in Processes with optional shell extension; separate Dock wiring and live desktop qualification pending |
| 12 | Qualification, performance, Debian packaging and ISO integration | Packaging and qualification tooling implemented; actual native build, binary package, ISO and release gates pending |

Do not implement irrelevant proprietary services or represent unsupported measurements
as zero. The supplied GNOME System Monitor source may inform later Linux-specific
work; any actual copying must preserve applicable copyright and licensing terms.

## Supplemental work after Stage 11

Priority 1 (0.11.1) adds shared resource accounting, optional vendor telemetry,
retained battery observations and qualified startup counters. Full individual-PID
network accounting, exact startup-window measurement, and driver-wide qualification
remain outstanding. Stage 12 remains pending. See [Priority 1 qualification](priority-1-qualification.md).

Priority 1 extended accounting (0.11.2) implements optional process socket payload
tracing, separate history counters, NVIDIA memory and sampled engine estimates,
Xe PMU observation, generated-autostart cgroup fallback and battery history graphs.
Kernel tracing, hardware-dependent coverage, exact startup-window attribution and
Stage 12 qualification remain outstanding. See
[Extended Priority 1 qualification](priority-1-extended-qualification.md).

Priority 2 (0.11.3) adds paired performance series, paged resource and CPU previews,
metric-identity history, resource heatmaps, persistent display and sampling preferences,
independent Processes and Details layouts, local mount capacity refresh, optional
NetworkManager metadata, and EDAC module inventory. Vala/GTK and live provider
qualification are pending; hardware inventory and desktop-wide preference coverage
remain conditional. See [Priority 2 qualification](priority-2-qualification.md).

Priority 3 (0.11.4) adds observed thread-group scheduling, Debian package and maintainer
metadata, executable ELF architecture, structured property tables, decoded sockets,
reverse service navigation, exact job-result observation, rotating service accounting
and declared dependencies for unloaded units. Kernel races, package path ambiguity and
manager/GUI qualification remain limited. See [Priority 3 qualification](priority-3-qualification.md).

Priority 4 (0.11.5) adds gated user-space stack snapshots, explicit kernel file-lock
relationships, exact crash inspection and retrieval, private managed cores, local
export/deletion and cooperative diagnostic cancellation. Linux permissions, numeric
PID races and general user-space synchronization limitations remain. See
[Priority 4 qualification](priority-4-qualification.md).

Priority 5 (0.11.6) adds compositor window observation, activation and a conservative
cooperative restart, sleep inhibitor reporting, a mapped-actor Dock graph binding,
and Files/Disks navigation contracts. The separate Majoris Dock and Disks providers
must adopt the integration contracts; native and GNOME 48 qualification is pending.
See [Priority 5 qualification](priority-5-qualification.md).

## Stage 12 (0.12.0)

Adds local Debian packaging, strict Meson registration/result and installed payload checks,
ISO staging and measured history aggregation optimization. See the
[Stage 12 qualification report](stage-12-qualification.md) and
[release engineering guide](release-engineering.md). Earlier reports are historical.

## Supplemental feature completion (0.12.1)

See [current qualification](feature-completion-qualification.md) for the remaining
feature work and its explicitly scoped limitations. The twelve original stages and
previous qualification reports remain historical records.

## Consumer and server extension (0.13.0)

| Priority | Scope | Status |
|---|---|---|
| Server 1 | Shared monitoring architecture, CLI, system snapshot service and split packaging | Implemented in source; native qualification pending |
| Server 2 | Workload/cgroup controls and service-account accounting | Implemented in source; live qualification pending |
| Server 3 | System and network performance, NUMA, inode and accelerator telemetry | Implemented in source; live qualification pending |
| Server 4 | System-wide persistent history, alerts and diagnostics | Implemented; qualification pending |
| Server 5 | Expanded services, containers and virtual machines | Implemented; qualification pending |
| Server 6 | Interactive terminal and capability-aware interface | Implemented; qualification pending |
| Server 7 | Scalability and final qualification | Implemented; qualification pending |

See [server foundation](server-foundation.md) and the [qualification report](server-priority-1-qualification.md). Earlier stage reports describe their historical releases, not current missing stages.


## Server Priority 2 (0.14.0)

Workload inventory, systemd resource controls, service/cgroup grouping, non-login process owners and observed-thread I/O scheduling are implemented. Live manager qualification and remaining integration and scalability limitations are tracked in [server workload qualification](server-priority-2-qualification.md). Server Priority 3 is advanced system and network performance.

## Server Priority 3 (0.15.0)

Advanced System and the six read-only headless commands share network, NUMA, memory,
local inode, storage topology and accelerator health observations. See the
[observation contracts](server-system-observations.md) and
[qualification report](server-priority-3-qualification.md). Priority 4 adds persistent
system history, alerts and expanded diagnostics.

Server Priority 6 (0.18.0) extends the existing shared CLI with an interactive
terminal presentation and completes desktop sort choices, process filters and
administrative visibility controls. See [terminal management](server-terminal-management.md)
and [qualification](server-priority-6-qualification.md). Server Priority 7 is
scalability and final qualification.

## Server Priority 7 (0.19.0)

All seven server priorities have source implementations. Flat process views now reuse lifetime-keyed rows and bound cells; sampling backs off after costly reads. See [scalability and qualification](server-priority-7-qualification.md) for measured presentation benchmarks and outstanding native release gates.
