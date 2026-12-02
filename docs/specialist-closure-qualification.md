# Specialist compute and administration closure (0.36.0)

## Scope and compatibility

This release extends the existing scheduler, NUMA observation, accelerator
provider, terminal monitor and system history. It retains the 0.35.0 shared
snapshot contract and the 0.34.0 measurement catalog and health scheduling.
No new mandatory dependencies, privileged helpers, database migrations or
services are introduced. Existing adapter and provider responsibilities are
preserved; no additional design-pattern hierarchy is required.

## Scheduler and NUMA

The desktop displays named scheduler policies and the live thread report includes
observed policy and real-time priority when readable. Explicitly confirmed
normal restoration uses the existing lifetime- and ownership-checked native
real-time scheduler entry point. Cached targets still require a live refresh.
The operation may affect ordinary threads too and is not atomic across threads.
Real-time promotion remains restricted to the headless command with its existing
priority, credential and resource-limit guards. Deadline scheduling and remote
process memory-policy mutation or page migration are not introduced.

The NUMA observation supports a PID/start-ticks pair in GTK, CLI and terminal.
It reports requested process identity, effective CPU/memory-node masks and the
coverage of observed mappings. Changed masks or lifetimes invalidate the
observation; unknown mapping page sizes are not converted into invented byte
counts. Workload inventory includes requested and effective cpuset masks.
Confirmed workload memory-node changes report requested and observed effective
nodes, including mismatch or unavailable readback. A successful systemd request
is not evidence that the effective nodes match the request.

## Accelerator observations

The optional NVIDIA provider uses read-only `nvidia-smi nvlink` payload, status
and remote-link queries, plus GPU UUID, PCI address and driver version. The
paired payload measurements use monotonic command midpoints and a bounded
interval (0.2 to 8 seconds), under the existing overall provider budget. A rate
requires stable active topology, local UUID/PCI/driver and remote PCI/port
identity, unambiguous counters for both directions and no regression. Changed,
missing, duplicated or unsupported evidence suppresses rates. Raw available
counters may still be reported. Rates are estimates over the sample interval,
not nominal bandwidth or proof of continuous transfer. A reset or rebind hidden
between observations cannot always be detected. Physical hardware and driver
format compatibility require live qualification.

Intel VPU numeric measurements are qualified against the bound sysfs device and
driver identity. The AMD XDNA extension exposes model, device type and firmware
metadata where the driver supplies those attributes. It does not invent host
utilization or memory counters. Generic DRM per-client observations remain
unchanged. References for the interfaces are the NVIDIA System Management
Interface documentation (https://docs.nvidia.com/deploy/nvidia-smi/index.html)
and Linux AMD XDNA driver documentation (https://docs.kernel.org/accel/amdxdna/amdnpu.html).

## Optional accelerator history and interfaces

The collection configuration accepts `accelerator_history` (default false),
`accelerator_history_vendor` (default false), and `accelerator_history_interval`
(60 to 3600 seconds, default 300). History keeps at most 128 classified numeric
accelerator series per due cycle, rotates the series cursor and records explicit
coverage warnings. Only identity-qualified numeric measurements are retained;
series identities include the boot ID. The existing database and retention
bounds remain in effect. Vendor history requires explicit vendor collection
opt-in (or existing vendor health collection). Queries use bounded inventories;
large or unavailable devices can leave gaps. Counter values remain cumulative;
only catalog-approved gauges and rates enter weighted history. Periodic samples
are not continuous event accounting.

GTK exposes NUMA process targeting through the existing target inputs and
accelerator rates through the existing observation and history views. The CLI
uses its existing NUMA and accelerator commands. The terminal now has 22 views,
including NUMA and Memory and Accelerator Health; `t` selects a host or exact
PID lifetime for NUMA, and `processes tui --vendor` permits optional vendor
queries. No privileged accounting service is automatically enabled.

## Executed qualification

The source gate passed as ordinary user UID 65534: 254 executable tests (220
Python, 11 native process/action, 1 native network, 6 native hardware adapter,
6 JavaScript and 10 package-contract cases). Native C builds with warnings as
errors, source syntax and registration inventory, all four benchmark suites and
2,691 of 2,691 declaration documentation checks passed. Nine new Python cases
cover endpoint changes and reset, malformed/duplicate counters, paired query
orchestration, history classification and rotation, AMD metadata and identity,
configuration and terminal targets, NUMA masks and mapping coverage, periodic
history, and workload readback. Existing Vala fixtures also contain new scheduler
inspection assertions, which have not been executed here.

Required native registration inventory: 48 desktop and 46 headless. Both full
native qualification attempts stopped at missing Meson and Vala. GSettings
compilation, real GTK behavior, actual privileged real-time activation and
restoration, live systemd/Polkit changes, physical GPU/NPU/NVLink measurements,
BCC attachment, binary installation and upgrades, representative large-server
performance and external Majoris OS integration remain outstanding. The
previous owner-reported Codex verification applied to an earlier checkout.
Source gate results do not establish production qualification or full standards
compliance. Owner-approved distribution license and maintainer metadata remain
required. Actual evidence is in `qualification-evidence-0.36.0/`.
