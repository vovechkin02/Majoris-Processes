# Architecture

## Advanced system observations (0.15.0)

The desktop `SystemObservationPage` and headless `processes` command consume one
versioned JSON protocol emitted by `src/system/system_main.py`. The Python provider
is a read-only, GTK-independent component in the existing core package. Python is
already mandatory for the CLI, history and workload providers; no second GUI or
mandatory monitoring daemon is introduced. The new provider supplements rather than
replaces the existing fast Vala performance sampling and process-specific inspector.

| Design | Participants and rationale |
|---|---|
| Adapter | `connections`, `performance` and `accelerators` translate kernel and optional vendor records to explicit metric rows or socket observations. Unsupported counters remain absent or null. No upstream API types leak into presentation. |
| Composition | `system_main.collect` selects the requested read-only observation, owns its budget and produces the stable protocol. The CLI owns formatting; GTK owns its bounded rows and selected report. |
| Framework lifecycle | GTK map/unmap and signal handlers own request cancellation and visibility. A generation token rejects superseded results. No parallel global event bus or speculative Strategy hierarchy is added. |

The helper uses fixed procfs/sysfs roots, bounded reads, a monotonic collection budget
and a hard alarm. It never enters network namespaces or changes system configuration.
Socket owners are joined by namespace and inode, validating process start ticks before
publishing the result; socket-table/descriptor races remain possible. Local filesystem
capacity is checked using a pinned descriptor and matching mount ID. Optional vendor
queries use fixed read-only arguments with bounded output, a deadline and child cleanup.
The GTK page cancels its child when hidden or superseded. No existing persisted schema,
core history database, process-action authorization path or desktop package ABI is changed.
See [system observation contracts](server-system-observations.md) and the fixture tests.

## Workload accounting and management (0.14.0)

The desktop Workloads page and headless CLI use the same installed Python workload
provider (`src/workloads/workloads_main.py`). It adapts the cgroup v2 filesystem and
systemd's command interface to the existing versioned snapshot envelope. Python is
used at this process boundary for descriptor-relative filesystem traversal, strict
input validation and JSON compatibility; the existing Vala process models are not
duplicated. See [workload management](server-workloads.md) for ownership, permission,
performance and failure contracts.


## Shared monitoring and headless boundaries (0.13.0)

The [server foundation](server-foundation.md) documents the application-owned
`SnapshotCoordinator`, read-only published observations, independent collection
locks, CLI JSON protocol, optional private system snapshot service and package
ownership. The desktop and headless executable share the same GTK-independent
source list. The existing desktop lifecycle remains intact; the system snapshot
service does not replace or elevate personal history collection.

## Application and process-management boundaries

`main()` delegates to `Processes.Application`, which owns the GApplication lifecycle.
The application creates a `MainWindow` only when no active window exists. The window
owns the injected `GLib.Settings` object and navigates the XML-defined stack.
`GtkStackSidebar` uses the actual stack selection model. The default-page dropdown
derives its choices from the same stack. Existing settings keys and IDs are preserved.

The window creates `ProcessPage`, which owns demand, publication lifecycle and action dialogs. Shared collection is owned by `SnapshotCoordinator`.
`ProcfsReader` owns the procfs access and `ApplicationCatalog`; neither depends on GTK.
`ProcessIdentity` and `ProcessRecord` retain their original contracts. `ProcessSample`
adds measured counters, metadata and explicit unavailable states. `ProcessSnapshot`
calculates elapsed-time storage rates and CPU deltas only for matching lifetimes.
`ProcessViewModel` transforms a published snapshot into filtered, sorted `ProcessRow`
trees. `ProcessTable` adapts these to a GTK `TreeListModel` and `ColumnView`; selection
and expansion are restored by lifetime/group keys rather than numeric row indices.

The native operations module bridges the Linux pidfd, affinity and scheduling syscalls.
The focused helper executable validates a strict PID/start-time/signal-token protocol.
Only signals are eligible for elevation. There is no privileged service accepting
arbitrary commands, no shell interpretation and no root GUI.

## Data semantics and performance

- A scan samples `/proc/stat`, `/proc/meminfo` and visible PID directories. A second
  stat read rejects changed identities. A process exiting or inaccessible during
  collection does not invalidate other observations. Negative metric values indicate
  missing data. The collector does not retain process argument histories.
- CPU is normalized to aggregate host ticks, not a single logical core. The first scan
  cannot report a rate. Host idle includes I/O wait. Resident memory is RSS; group
  totals can count shared pages more than once. Disk rate is read/write bytes from
  `/proc/PID/io`, not logical read/write system-call bytes. Partial group totals are
  lower bounds of the observed counters only.
- Application recognition prefers known systemd application scopes, then unambiguous
  desktop executable names and same-UID ancestry. It is heuristic and does not assert
  window ownership. Application groups are keyed by UID plus desktop ID. System
  classification uses UID below 1000 or nobody (65534), a Debian convention.
- Hierarchy rejects parents observed later than children; equal start times require
  lower parent PIDs as a conservative tie-break. Sorting is sibling-local and iterative.
  Search/scope filters apply to actual processes; unmatched parents are not displayed.
- The sampler runs at a two-second interval only while the page is mapped. One worker per page can run at a time; process-family collection is serialized and fresh observations shared by the coordinator. Cancellation is checked between PIDs; procfs and NSS reads are
  synchronous on that worker and may finish before cancellation can take effect.
  Desktop entry and UID caches are scoped to the reader lifetime. Published snapshots
  are no longer mutated by the worker. A scan generation prevents stale publication.
- GTK rendering uses recycling factories. The model is rebuilt on each successful scan;
  selected lifetimes and visible expansion state are restored. Model-rebuild cost,
  scroll continuity and large-process-count behavior require GTK qualification.

## Ownership and authorization

GTK owns the template children; the Vala child fields borrow them. `MainWindow` holds
settings and explicitly disconnects its external settings handler on disposal.
`ProcessPage` removes its timer and cancels scans on unmap. In-flight worker and idle
closures temporarily retain the page until the result can be discarded or published.
Action groups use weak page references; the table factory closures do not own the table.
Confirmation dialogs retain their frozen targets until they close. Closing or hiding
the page stops subsequent batch targets; an already issued operation may finish.

`ProcessActions` collects deduplicated observed descendants in child-first order.
Newly forked children after confirmation are not included. The native bridge opens a
pidfd, checks observed start ticks and signals only that kernel reference. Stale PIDs
fail closed; no unsafe numeric-PID signal fallback exists. PID 1 and the caller are
protected. Local permission denial can trigger the fixed installed helper only if the
user explicitly selected authorization; the policy requires an active administrator.
Numeric-PID priority, affinity and scheduler changes are intentionally unprivileged and
validate the lifetime before and after the operation. Linux lacks pidfd equivalents for
those calls, so a residual PID/TID-reuse race remains. Nice, affinity and efficiency
visit the observed thread group on a worker, with a bound of 32,768 thread entries.
They validate leader and thread start ticks before and after each operation. Failure
may leave earlier threads changed; there is no unsafe rollback or claim of atomicity.
New threads may escape the observation. Idle scheduling may not be reversible by
an unprivileged caller due to kernel permission rules; failure is reported.

## Pattern review

| Design | Participants | Rationale and contract | Verification |
|---|---|---|---|
| Observer | `Gtk.Stack`, `Gtk.DropDown`, `GLib.Settings`, `MainWindow`, `ProcessPage` | Native GObject notifications coordinate UI state, with explicit settings disconnection. Delivery is on the main context. | GTK integration pending |
| Adapter | `ProcfsReader`, `ApplicationCatalog`, `ProcessSample`, `ProcessSnapshot` | Linux procfs and desktop metadata become stable domain observations, with missing counters represented explicitly; worker owns collection, not the GTK client. | Vala sampling tests pending |
| Adapter | `ProcessTable`, `ProcessViewModel`, GTK tree and column models | Translates domain rows into recycling GTK presentation while preserving hierarchy and selection. | GTK integration pending |
| Direct composition | `ProcessIdentity`, `ProcessRecord`, `ProcessSample`, `ProcessRow` | Domain records and explicit tree children; no general-purpose composite interface needed. | Vala model tests pending |
| Narrow operation facade | `ProcessActions`, native bridge, restricted helper | Centralizes allowlisted signals, lifetime targets, authorization and results. No arbitrary privileged command surface. | Native helper tests passed; Polkit pending |
| Framework lifecycle | `Application`, `MainWindow`, GApplication | GApplication provides single-instance registration; no custom Singleton or global service locator. | GTK integration pending |

There is no speculative provider hierarchy. Later independently variable hardware
providers can introduce explicit capability contracts when they are implemented.

## Stable interfaces

| Surface | Contract |
|---|---|
| Application and desktop ID | `com.majoris.processes` |
| Executable | `majoris-processes` |
| Schema path | `/com/majoris/processes/` |
| Resource prefix | `/com/majoris/processes` |
| `default-page` | Existing string choice; `processes` by default |
| `window-width`, `window-height` | Existing bounded logical pixels |
| `window-maximized` | Existing boolean, false by default |
| Helper | Installed libexec `majoris-processes-action PID START_TICKS ACTION` |
| Signal tokens | `0` terminate, `1` force-stop, `2` suspend, `3` resume |
| Polkit action | `com.majoris.processes.signal`; active admin authentication only |

The helper protocol is internal to this application. The helper must be installed in
root-owned, non-user-writable directories before its authorization policy is deployed.
No public Vala library, public GIR, custom D-Bus interface or telemetry store exists.

## Bounded engineering exception

The Linux syscall bridge uses libc/POSIX integer and pointer types where they match
kernel and libc contracts. The helper does not require GTK, GLib or GObject and has no
runtime library dependency beyond libc. This deliberately keeps the privileged
executable small and independently testable. The Vala-facing contracts use GLib types;
libc-allocated user-name strings are released by GLib's compatible system allocator on
Debian. Native documentation is checked conservatively in addition to the Vala/Python
checks. Full compiler, generated-C and GTK validation remains a release gate.


## Stage 3: Core performance dashboard

`PerformanceReader` owns procfs/sysfs paths and collects a complete observation on
one worker thread. It has no GTK dependency and accepts fixture roots and an
explicit monotonic timestamp. `PerformanceSnapshot` indexes ordered resources by
stable identity. `PerformanceResource` defines a fixed metric order within each
resource kind, retaining unavailable values in their positions. Counters are
signed 64-bit integers with -1 as the missing sentinel; rates and percentages use
double precision. The published snapshot is not modified after worker publication.

`PerformancePage` owns the worker request, timer, baseline, snapshot and history.
Only the mapped page samples; unmap and refresh changes cancel the request,
remove the timer and discard the baseline. Generation validation prevents old
results from replacing current data; no second worker starts until the prior
worker has completed. Main-context callbacks own all GTK access. On resume the
first rate observation is unavailable. Pausing freezes the current graph. History
uses monotonic sample timestamps, retains at most 301 frames within 300 seconds,
and copies only numeric arrays and device IDs. Long collection gaps and missing
measurements are not drawn as continuous activity.

The graph is a `Gtk.DrawingArea` using the theme foreground color with separate
line and grid opacity, rather than hardcoded Majoris colors. GTK XML owns the
static controls and layout. The selected metric and axis labels and the numeric
resource details remain accessible as native GTK text. A single selected metric
is drawn at a time. Percentages have a fixed 0–100 scale; other units autoscale
to the observed maximum within the selected time range.

`native/network-native.c` is a narrow libc adapter for `getifaddrs` and numeric
`getnameinfo`, with a 1 MiB output limit and caller ownership. The Vala binding
copies the resulting display text without DNS, network requests or privilege.
This source is linked to the GUI and its tests, not the privileged signal helper.

### Pattern applicability and boundaries

| Problem | Decision | Ownership and verification |
|---|---|---|
| Collection must not block GTK | Direct worker/immutable-publication idiom, not GoF Command or Proxy | Page owns cancellable and generation; sampler fixtures and GUI integration cover the boundary |
| Present a changing device selection | Native GObject/GTK Observer idiom | Widget signals are owned by the widget tree; page suppresses intermediate model notifications |
| Read local IP addresses through libc | Adapter at the native/Vala boundary | Bounded allocated text transfers to Vala; native integration test validates address syntax and frees the result |
| Render different resource measurements | Shared data model and direct selection, no speculative Strategy hierarchy | Stable resource identities and metric order; snapshot and history tests verify missing/reset semantics |

The existing application ID, schema keys, page identifiers, native process action
protocol and installation paths remain unchanged. Stage 3 adds no daemon, schema
migration, privilege policy or public API. Refresh and history selection are
window-local controls. Detailed hardware inventory, GPU/NPU, thermal and power
providers remain Stage 4; per-process accounting remains separate from the host
performance measurements.

## Stage 4: Advanced performance telemetry

`HardwareReader` composes optional Linux sysfs and DRM collection with the existing
`PerformanceReader` worker. It adds resources through the same immutable snapshot
and chart pipeline. No new GTK styling, daemon, privileged action, or schema key is
introduced. Device-wide readings are distinguished from visible client readings.

| Responsibility | Source and contract |
|---|---|
| GPU discovery | DRM card nodes, PCI identity and driver, AMD busy/VRAM/GTT and optional clocks/sensors |
| NVIDIA | `nvml-native.c` loads `libnvidia-ml.so.1` on demand; stable UUID and optional fields; frees the library and shuts down after each scan |
| Accelerator discovery | DRM accel nodes, Intel VPU busy time where available, optional device sensors |
| DRM client accounting | `DrmReader`, `DrmObservation`, `DrmEngine` and `ObservedEngine`; deduplicate descriptors by PCI/driver/client, verify process lifetime before publication and before computing rates |
| Thermal and power | hwmon, thermal zones, powercap and power_supply; convert Linux ABI units once at the provider boundary |
| CPU hardware | Existing CPU resources gain topology, frequency limits, cache descriptions, thermal throttle counters and NUMA inventory |

The native NVML adapter translates an optional external API into an internal bounded
record format. This is an Adapter: Vala does not import the proprietary ABI, and the
provider preserves error semantics by reporting missing fields as unavailable. The
Linux providers use cohesive direct collection functions rather than speculative
Strategy or Factory classes. Engine summaries are ordinary numeric aggregators, not
GoF Composite objects. Existing GObject/GTK notification and ownership boundaries
are retained. Native ABI structures and function signatures follow NVIDIA's public
NVML interface; the fake library verifies the limited ABI used here.

The DRM reader checks up to 32,768 descriptors per collection and 2,048 per process,
reads only standard DRM/accelerator device paths, and limits fdinfo reads to 64 KiB.
It checks cancellation between descriptors. A shared DRM client is observed once in
host engine summaries, but may appear in multiple process rows. Process percentages
report the busiest visible client engine, normalized for declared capacity; engine
views show both busiest client and the sum of valid visible clients, not total GPU
utilization. A sum above 100% is discarded. Counter decreases and process lifetime
changes yield gaps rather than spurious rates. No privileges are requested to read
inaccessible processes. Powercap domains can overlap; no global sum is reported.
The battery estimate uses measured energy divided by measured power while charging
or discharging. No per-process energy attribution is fabricated.

See [Stage 4 qualification](stage-4-qualification.md) for limitations and test gates.

## Stage 5: Process details and read-only inspection

`ProcessPage` and `ProcessTable` are composed into both the Processes and Details
hosts. The latter chooses the flat grouping, PID sort and 40 available columns
(16 inherited and 24 additional). It uses the existing selection, filtering,
operation and scan contracts; no separate privileged backend is introduced. The
Processes page's `inspect_requested` signal transfers a `ProcessIdentity` to the
Details page, which resolves it against the next published snapshot. A reused PID
must not be selected in place of the requested lifetime.

`ProcessSample` stores inexpensive fields from already-read stat/status/io files.
The collector does not enumerate threads, read environments or parse smaps for
all processes on every refresh. `ProcessInspector` is independent of GTK and uses
an injectable procfs root. The transient `ProcessProperties` window owns a
single asynchronous worker request, cancels it on section changes and unmap, and
publishes only uncanceled results for the visible section on the GTK main context.
It retains an immutable PID/start-ticks identity, verifies before and after
collection, and discards the entire result if the lifetime is no longer valid.
The check is not an atomic kernel snapshot; individual resources may change
within the same lifetime. Thread records and descriptor links can disappear
between reads. No target path is executed or followed to read ordinary file
contents. Kernel permission errors remain visible; no inspection is elevated.

Each procfs text entry is limited to 1 MiB of source bytes, including a one-byte
truncation probe. Control characters are escaped or normalized, and strings are
converted to valid UTF-8. Descriptor and thread directory enumeration is bounded
to 4,096 entries. Environment reads require explicit user consent on each section
selection; values are not logged, exported or persisted, and the displayed buffer
is cleared when navigating away or unmapping the window. This is not a secure
memory-erasure guarantee. Socket inspection correlates descriptor inode strings
with matching entries in the target's network namespace, rather than presenting
namespace-wide data as process ownership. Entries may be shared or disappear;
results are not traffic accounting. The native `processes_clock_ticks` adapter
provides the system accounting divisor for CPU time and elapsed-time presentation.

### Design pattern decision

| Intent | Participants and contract | Rationale and verification |
|---|---|---|
| Observer (native GObject signal) | `ProcessPage.inspect_requested` publishes the selected lifetime; `MainWindow` subscribes with a weak owner and routes it to Details. Delivery on the GTK context. | Reuses GObject rather than introducing an event bus. The publisher owns its signal; its closure does not own the window. Navigation and live Details tests exercise the composed pages. |
| Direct composition (no additional GoF pattern) | `ProcessProperties` calls `ProcessInspector` on a worker; the latter reads bounded Linux procfs fields and returns text or errors. | A second backend is not required, so no artificial strategy, factory or proxy. Fixture tests cover lifetime and section isolation. |

See [Stage 5 qualification](stage-5-qualification.md) for limitations and checks.


## Stage 6: Systemd service management

`ServiceRecord` and `ServiceSnapshot` represent point-in-time observations on one
manager. Runtime units (`ListUnits`) and installed files (`ListUnitFiles`) are
merged by unit name and manager scope. Missing values are explicit; installed
but unloaded units are not labeled stopped. Service accounting reads only named
D-Bus properties, avoiding bulk service environment disclosure. Memory is unit-wide
`MemoryCurrent`; CPU is the delta of `CPUUsageNSec` per monotonic interval in
percent of one logical processor. The rate requires matching manager owner,
main PID, start timestamp and procfs process lifetime, and nondecreasing counters.
Cgroup membership plus two procfs identity observations and a subsequent manager
PID/start timestamp check protect the navigation join. Permission or namespace
mismatches leave navigation unavailable. The scan caps retained units at 5,000,
accounting at 256 active services and about six seconds plus a single in-flight
property call. A manager-scoped cursor rotates through the sorted list. Retained
counter baselines expire after 120 seconds and are used only for lifetime-validated
rate calculation; skipped rows do not display stale values as current measurements.
The scan is best effort, not a transactional manager snapshot.

| Design decision | Participants and contract |
|---|---|
| Adapter | `SystemdClient` adapts the distinct systemd manager/property protocols to `ServiceSnapshot` and explicit mutations. Selection of system/session bus is centralized. The manager unique owner is retained and compared on mutation; calls never auto-start a missing manager. Errors propagate to the page. |
| Composition | `ServicePage` owns `ServiceTable`, which borrows the GTK view and retains its selection; immutable snapshots are passed to the table. The page owns the worker request and visible-page timer. No singleton, generic manager framework or interface-per-class is necessary. |
| Observer (framework idiom) | GTK/GObject signals deliver selection/navigation events on the GTK context; `MainWindow` handles `inspect_requested` through its weak window reference. Child widgets and connections are owned by the window. Workers publish via a main-context idle; generations and cancellation reject stale scans. |
| Output boundary | `ServiceOutput` runs absolute, fixed systemctl/journalctl argv with no shell, no pager and no privilege escalation. It caps raw output, escapes controls, cancels/reaps the subprocess and does not persist output. `ServiceProperties` owns its timeout and selected-section cancellation. |

Mutations use `StartUnit`, `StopUnit`, `RestartUnit`, `ReloadUnit`,
`ResetFailedUnit`, `EnableUnitFiles`, `DisableUnitFiles` and manager `Reload`.
The page freezes target, scope and operation at confirmation, disallows competing
mutations, and dispatches the request on a worker. Systemd's existing Polkit
policy is authoritative; only explicit interactive authorization sets the D-Bus
message flag. Job mode `fail` avoids replacing a conflicting pending job. A returned
job path confirms submission only. Priority 3 opens a private message-bus connection,
registers for `JobRemoved` before `Subscribe` and mutation, and dispatches the worker
thread's private main context until the exact returned path is observed or the 90-second
completion budget expires. A `done` result confirms successful job completion, other
results are reported explicitly, and an uncertain outcome is not retried. The connection
is closed and its subscription removed in all paths. Persistent file changes use no force,
and a reload failure is reported separately from the preceding file change.
The operation is not canceled or rolled back merely because the page unmaps.
Read-only configuration/log commands follow the current named unit and journal
scope, not a pinned historical manager or activation. No installed identifiers,
configuration keys or external application APIs are changed.

Verification: deterministic GVariant fixtures cover loaded/file-only merge,
missing and zero counters, CPU rate and lifetime resets, and scoped argument
construction. Source checks and GUI navigation cover template and build wiring.
Real manager, authorization, mutation and GUI qualification must be run on a
Debian 13 systemd desktop using disposable services. See the stage report.

## Stage 7: User and session management

`LogindClient` adapts the system bus login1 manager, translating its typed list and
property replies to `UserSnapshot` and `UserRecord`. It is an Adapter, not a new
service or proxy with elevated permissions. Unique bus ownership, object paths,
UID/session identity and monotonic timestamps are checked before confirmed
management operations. Method selection is a closed allowlist; separate Command
classes would add no useful behavior because there is no queue or undo. Native
logind policy and optional interactive authorization control access. Requests
are not retried automatically or reported as completed session transitions.

`UserSnapshot.account` consumes one published `ProcessSnapshot`, using the existing
procfs scan and rate calculation. It accounts for real UID and exact matching
cgroup-v2 user slice/session scope. User totals include all visible processes
with that UID; session totals are overlapping subsets, not additive categories.
CPU and disk require matched lifetime deltas. RSS can count shared pages multiple
times. GPU is the maximum visible client measurement (no additive GPU claim).
Network is unavailable. A successful scan with no visible members can report zero
processes; no scan or an unknown session scope yields an unavailable count. Missing
counters remain unavailable and partial available metrics are marked. No cross-user
privilege escalation or persistent collection is added.

`UserPage` owns the sampler, cancellable, generation token, timer and one in-flight
confirmed operation. Workers perform bus/procfs I/O, publish via the main context,
and cannot overwrite a later generation. Unmapping removes polling, cancels reads
and clears the snapshot; an already submitted action is not canceled or retried.
`UserTable` presents virtualized GTK columns and expansion/selection keyed by login
lifetime and process identity. MainWindow observes the page's navigation signal
using the existing weak-window pattern. Native GTK/GObject signals serve the
Observer intent without an additional event bus. The headless core has no GTK
imports. The existing application ID, schema keys and installation paths remain
unchanged. Tests cover typed input, lifetime validation, scope attribution, partial
accounting and real template navigation; live qualification is separate.

## Stage 8: Startup applications

`StartupPage` owns the GTK lifecycle, one cancellable scan at a time, selection
controls and confirmed mutations. `StartupTable` owns the virtualized row model,
source filters and sorting. They consume `StartupSnapshot` and `StartupRecord`
without directly parsing files or calling systemd. `StartupCatalog` coordinates
independent XDG and systemd inventory sources, preserving XDG data if the optional
user manager fails. It delegates mutations to `AutostartStore` or `SystemdClient`;
no generic backend hierarchy is needed because the sources have intentionally
unequal editing capabilities. The existing systemd and logind adapters are reused.

`AutostartStore` resolves desktop filenames in XDG config precedence order,
including hidden masks, and reads regular UTF-8 files with a bounded stream and
ETag verification. A malformed higher-priority entry masks lower-priority files
rather than silently enabling them. The user is the sole mutation authority:
new filenames are UUID-based, system-wide entries are copied into user-local
overrides, existing keys/comments/translations are retained, and no command is
executed. Existing files require a matching digest/ETag before replacement;
new files are staged and moved without overwrite. User-local symlink destinations
and symlink autostart directories are refused. Removal checks the effective file
before deleting; like ordinary local file managers, this is not an atomic
compare-and-delete operation against an adversarial same-user process.

`SystemdClient.collect_startup` merges loaded and installed user services, reads
named properties only, and associates generated autostart units with exact
`SourcePath` matches. It does not infer login association from a unit name alone.
Direct startup target dependencies and verified activation timestamps qualify
latency observations. CPU and disk are available only for cumulative unit counters
observed during the first 120 seconds of a matching graphical session or for an
active/exited task-free oneshot. Normal long-running service totals outside that
window are not startup measurements. Logind validates the current session ID,
real UID, graphical type and monotonic start timestamp where available. These
measurements describe systemd activation, not application-ready time or causality.
See the qualification report for limits and the deferred persistent collector.

| Design | Participants and contract |
|---|---|
| Adapter (GoF) | `AutostartStore` translates GLib KeyFile/GIO and XDG precedence into `StartupRecord` and user-only editing operations. `SystemdClient` adapts native manager states and counters; `LogindClient` adapts session identity. None exposes raw D-Bus or KeyFile objects to presentation. |
| Observer (GoF) | GTK/GObject notifications on `StartupTable.selection` and widgets trigger main-context view updates. The page owns subscriptions; widget lifetime bounds the observers. Workers only publish complete snapshots through the main context, and canceled scans cannot replace new page state. |
| Idiomatic composition | `StartupCatalog` combines two distinct capability contracts; service records cannot be passed to desktop edits. The existing manager is selected by scope. No speculative strategy or singleton hierarchy is introduced. |

No public library API, GSettings schema change, privileged helper, background
service or new mandatory dependency is introduced. Existing page identifier
`startup-apps` is retained. The application owns the page, the page owns the
snapshot and scan cancellation, and a confirmed mutation completes independently
of visibility; no uncertain mutation is retried. Unit tests cover XDG precedence,
mutations confined to temporary paths, stale selection and measurement semantics.
The GTK test checks the page template and navigation; live integration requires
Debian 13 qualification.

## Stage 9: persistent application history

The optional systemd user unit `majoris-processes-history.service` owns a separate,
nonprivileged collection lifecycle. Installation does not enable it; explicit opt-in
starts it and enables future user-manager activations. Disabling stops collection
without deleting records. This is not a system-wide collector, and it does not enable
logind lingering. It can continue if the user manager is otherwise kept alive.

The Python 3 standard-library service under `src/history/` is a bounded exception
to the otherwise Vala application implementation. Python provides SQLite, file
locking, portable test fixtures and a small, headless process without GTK or a new
native library dependency. The sampler is independent from the GUI's live reader:
it intentionally limits itself to current-user lifetime counters, never reads command
lines or environments, and does not perform general hardware or application metadata
collection. `sampling.py` owns observations and interval reduction, `store.py` owns
transactions and retention, and `history_main.py` owns CLI dispatch and service
lifecycle. The GUI does not query SQLite directly; `HistoryClient` translates the
bounded, versioned escaped TSV command response to `HistoryReport`/`HistoryRecord`.
This is a focused Adapter over the CLI protocol, not a general service locator or
new dependency framework. The `HistoryPage` owns its worker and cancellable reads;
GTK data are created on the main context. The `HistoryTable` owns column factories
and local filtering/sorting. There is no custom event bus or speculative Strategy.

### Accounting and persistence contract

- Identity is PID, start ticks, executable path and application scope identity;
  only consecutive matching observations contribute deltas. Scope names identify
  grouped applications; otherwise full executable paths are used. These are not a
  complete desktop-entry or package attribution catalog. Counter regressions,
  ambiguous identity and intervals over 30 seconds are not charged.
- CPU is observed process CPU time; runtime is elapsed observed wall time once per
  application group, not a sum over child processes. Memory is elapsed-weighted
  sampled combined RSS and its observed peak; shared pages may be double counted.
  The collector does not reconstruct short-lived or unobserved processes.
- Storage totals sum visible nondecreasing `read_bytes`/`write_bytes` deltas. Missing
  counters remain NULL when no observations exist; known totals can be partial.
  DRM engine counters are deduplicated by driver/device/client/engine, attributed
  only when observed ownership is unambiguous and a client lifetime overlaps.
  GPU time sums visible engine busy time, not elapsed application runtime.
- Optional CPU-package energy estimates allocate observed top-level RAPL joules by
  application CPU ticks divided by host busy ticks. This includes package baseline
  energy and is not measured per-application energy, GPU energy or total system
  power. A missing domain, changed range, regression, or inconsistent CPU delta
  yields no estimate. Per-process network accounting is not available.
- The database is `majoris-processes/history.sqlite3` under `$XDG_STATE_HOME`
  (default `~/.local/state`); the owner-only directory and files are checked for
  ownership, type and restrictive permissions. Only identities, aggregate resource
  counters and timestamps are persisted. The user service and GUI must share the
  same XDG state environment. There is no network transmission.
- SQLite schema version 1 uses daily UTC buckets, with intervals assigned to their
  end day; no historical interpolation is attempted. A transaction serializes each
  sample, retention change and reset. Reset advances a generation so an in-flight
  sample from before reset cannot reinsert deleted records. The writer uses a file
  lock; the database limits its main file to 65,536 pages, report results to 2,048
  applications, and prunes expired buckets during sampling and reports. Reset and
  retention are logical deletion, not guaranteed forensic erasure of filesystem
  backups or all SQLite/WAL blocks. Disabled collection has no scheduled pruning
  until a subsequent report, retention change or re-enable.
- The `history-v1` header includes retention, last successful sample, truncation and
  service state. Names and IDs are percent escaped; `-` means unavailable, not zero.
  The CSV export preserves missing values and neutralizes formula-like strings.
  An over-limit report is labeled truncated and cannot be exported silently.

Verification: `tests/unit/test_history.py` uses real temporary SQLite databases and
fixtures for counters, ownership, retention, concurrent reset generation and export;
`test-history-models.vala` verifies the wire parser, and the GUI integration suite
checks the 12-column template. Full installed lifecycle and physical hardware
qualification remain pending (see the Stage 9 report).

## Diagnostics boundary (Stage 10 and Priority 4)

`DiagnosticsWindow` owns one `GSubprocess` until asynchronous communication and
reaping complete. It sends SIGTERM on cancellation or active-window closure and
blocks normal closure until cleanup completes. The GTK main context owns widget
updates. The Python helper handles cancellation at safe checkpoints; `run_tool`
uses a separate process group, fixed arguments, a sanitized environment, a file
size cap and a deadline. On interruption it signals and reaps its child. A canceled
operation cannot promise to undo already-completed side effects. Parent or host
termination without cooperative cleanup can leave pending artifacts.

The Python modules are separated by responsibility: `diagnostics_main.py` is the
CLI dispatcher and procfs report adapter; `diagnostic_tools.py` owns subprocess
lifecycle and `ProcessGuard`; `wait_locks.py` interprets explicit kernel file-lock
records; `crash_records.py` adapts journal and coredumpctl selectors; `dump_store.py`
owns storage, validation, export and deletion. Python standard-library resource,
signal, pidfd and file APIs avoid a new native binding. These are cohesive modules
and platform adapters, not an artificial GoF pattern hierarchy.

`ProcessGuard` owns a pidfd and proc-directory descriptor for intrusive operations.
It checks liveness, owner, start time and proc-directory identity before and after
numeric-PID operations. GDB additionally checks the selected inferior and proc
start time inside the same Python command that invokes sampling or core generation.
This reduces stale-PID effects without promising atomic numeric-PID attach or
prlimit. GDB auto-loading, init scripts and symbol downloads are disabled. The
helper never runs a shell or requests elevated privileges.

Crash identity is boot ID, recorded PID and recorded timestamp, requiring exactly
one visible journal record before and after inspection/retrieval. Live process
identity is never substituted for a crash identifier. `/proc/locks` yields only
explicit kernel blocked-request nesting, not general userspace synchronization.

`dump_store` serializes managed operations using a private flock. A pending directory
becomes a completed entry only after tool success and bounded ELF program-table and
segment validation. A private state directory retains no more than eight managed
entries, each below 512 MiB. Exports use exclusive file creation and remove partial
output on cooperative cancellation; deletion is restricted to validated managed
identifiers. No systemd-owned core or arbitrary user path is deleted. Existing
Stage 10 temporary core files are not automatically imported or removed.

## Stage 11 desktop integration

`Application` owns the single-instance command routes, a shared `DesktopMonitor`,
GSettings subscriptions, one optional background application hold, and a read-only
session bus registration. Closing the last window does not stop an explicitly
enabled background consumer. A mapped `CompactWindow` acquires a sampling lease
and disconnects before releasing it on unmap. A generation token and cancellable
prevent superseded results from updating the graph or sending notifications.
The desktop sampler reuses `PerformanceReader` in device-only hardware mode,
avoiding the expensive per-process DRM descriptor walk and other advanced
hardware inventory. The normal Performance page retains its own original sampler.
It can overlap desktop sampling while visible; target profiling is still needed.

`DesktopSummary` reduces resource metrics to bounded host-level values. Maxima
are used for disk activity and GPU utilization rather than sums across overlapping
devices. Network is the busiest observed non-loopback interface's total receive
plus send rate, not aggregate traffic. The exported timestamp uses the host
monotonic clock, and samples older than 20 seconds are invalidated. All five
measurements are stored together for selection without re-sampling. Alerts need
three consecutive threshold observations, reset on collection failure or long gaps,
and rearm on recovery. Background monitoring, alerts and compositor above-window
behavior default to off.

| Design decision | Participants and contract |
|---|---|
| Observer (native GObject signal) | `DesktopMonitor.changed` delivers on the GTK context; `CompactWindow` subscribes only while mapped and releases its lease before unmapping. The app owns the monitor; the monitor has a weak application reference. |
| Adapter | `DesktopLauncher` adapts FileManager1, GIO desktop launch and declared file/URI support. Failed selection falls back to a parent directory; unsupported device routing opens the disk application with an explicit limitation. |
| Direct composition | `DesktopSummary` and `ResourceAlert` are focused concrete policies without speculative factories or strategy hierarchies. The shell graph model and actor are separate composition units. |
| Process boundary | `Monitor1.GetSnapshot` is read-only, versioned, non-activating for the reference client, and returns only aggregate measurements. No process identities, paths, actions or privileged operations are exported. |

`MountRecord` parses the local mount namespace's mountinfo and decodes only known
kernel escapes. Capacity probes are user-initiated, asynchronous GIO requests;
selection changes cancel and invalidate outstanding results. Mount identity is
checked around operations, but path-based operations cannot eliminate a mount
replacement race. Stacked mounts are refused conservatively. Remote or stalled
kernel I/O may not honor cancellation promptly. No mount modifications or disk
administration are performed by Processes.

The optional GNOME Shell extension is a real panel consumer and reusable graph
actor. The Majoris Dock is a separate component; its integration must consume the
contract and own its actor lifecycle. It is not automatically patched. Shell-only
keyboard bindings and above-window actions are opt-in through enabling the
extension and appropriate settings. See [shell integration](../integration/gnome-shell/README.md)
for the wire signature and integration instructions. See [Stage 11 qualification](stage-11-qualification.md)
for executed checks and target qualification.

## Priority 1: unified resource accounting

The process snapshot owns the interval state. `PackageEnergy` converts only matching
nondecreasing top-level package counters to watts. The live CPU-share estimate is
computed from matched process CPU deltas and host busy ticks; unobserved CPU work
is not redistributed to visible applications. `GraphicsUsage` deduplicates DRM
client/engine identities and rejects sums exceeding capacity. It returns the busiest
observed engine, not a total across devices. NVML per-PID utilization samples are
qualified against process identity, PID namespace evidence and the preceding
completed scan. The separate i915 PMU native adapter measures the busiest readable
engine, with bounded event count and sampling duration; no privileges are changed.

`scope_accounting.py` adapts systemd user-manager unit properties into a bounded
observation contract shared by the live reader and persistent collector. Only
current-user application units with enabled IP accounting and valid invocation
identities contribute; no per-PID assignment is made. Ambiguous application
ownership is rejected; aggregation deduplicates scope paths. History intervals
require stable attribution and monotonic counters. Unit totals are not a substitute
for individual socket or packet measurements.

The private SQLite schema migrates existing version-one databases transactionally
to version three, with separate network counters, five-minute battery buckets
and qualified generated autostart-unit observations. The collector retains
startup data only for an invocation in the early window of a uniquely identified
graphical login with accounting enabled; its cumulative CPU/I/O totals are not
exact startup costs. Reset and retention apply to these records. Collection
remains opt-in. The GUI reads bounded reports through the existing helper,
including backward-compatible history report parsing.

Design review: the native telemetry and systemd adapters translate external ABI
and unit-property contracts into application observations (Adapter intent). The
snapshot and history store retain their existing ownership and lifecycle boundaries;
no new generic provider hierarchy or shared mutable singleton is introduced.
Counter fixtures exercise reset, deduplication, ownership and migration; actual
GPU and systemd runtime compatibility remains a target-platform qualification.

## Extended accounting (0.11.2)

The optional `src/accounting/socket_collector.py` owns BCC probe attachment and
a single root-controlled per-UID publication lifecycle. It does not run as a GUI
child, grant privileges, modify IP accounting policy, or publish packet contents.
The current-user `pid_network.py` adapter validates snapshot size, ownership,
namespace, boot identity, age, generation and unique PID/start identities.
`PayloadNetworkReader` adapts the validated wire format to the existing
`ProcessSnapshot`; `NetworkUsage` separately aggregates lifetime-keyed payload
observations and invocation-keyed application-unit IP observations. They are
not interchangeable strategies because they measure different quantities. No
additional pattern hierarchy is needed. Native adapters and GTK views use
existing framework lifecycles. The optional native NVIDIA library is reused by
the independent history collector, avoiding duplicate ABI implementations.
The estimate integrates only adjacent supported driver samples inside matched
process intervals; historical estimated NVIDIA time is separate from observed
DRM time.

SQLite v5 upgrades prior schemas transactionally and retains nullable fields for
IP bytes, socket payload bytes and estimated NVIDIA activity separately. The
version-four report protocol preserves compatibility with older report versions
in the GUI parser. Device history exposes a bounded battery-series report; the
GTK XML chart owns only retained observations and breaks lines across missing
buckets. No persistent data are transmitted externally.

The Xe native adapter enumerates actual hardware engine instances through the
read-only DRM query and accepts only the documented PMU format. It measures
paired active/total ticks with valid nonmultiplexed samples. NVIDIA memory
observations are deduplicated conservatively per physical GPU; overlapping
compute and graphics lists and MIG observations are not blindly added. No
platform-specific interface is simulated. See the extended qualification report
for the supported observation boundaries and unrun tests.

## Performance dashboard and preferences (0.11.3)

`PerformancePage` owns the existing sampler, one main chart and a bounded grid of
at most twelve preview charts. `PerformanceChart` draws a primary line (optionally
filled) and a dashed secondary line only for selected compatible units and axis
limits. Both series use the same monotonic domain and maximum. Restart boundaries,
missing values and sample gaps break paths. `HistoryLayout` shares compatible metric
identities between adjacent frames; charts resolve names and units rather than
assuming optional hardware measurements always occupy the same index. The existing
301-frame, five-minute retention bound is unchanged.

`MainWindow` injects its `Settings` into the relevant pages. GTK/Adwaita properties
use native bindings where the types match. `ProcessPage` and `PerformancePage` own
weak external preference subscriptions and disconnect them on disposal. Process
and Details layouts use separate GSettings string arrays (`index:width:visible`),
with stable existing column indices, bounded widths, duplicate rejection and
unknown-column tolerance. They are restored at construction and saved on unmap.
Grouping/filter preferences define defaults; selection-only is intentionally not
persisted as a default. Global color-scheme changes use `Adw.StyleManager`.

`ResourceCell` composes a label and themed drawing overlay; no custom stylesheet or
hardcoded accent is introduced. CPU shading is normalized to host CPU (even when
text is per-core), memory to total RAM, GPU to observed engine utilization. Disk,
network, and estimated power are relative to the current scan's highest observed
comparable process/unit values. Socket payload and IP-byte rates use separate
scales. Aggregated groups may saturate the intensity; the actual text is not
clamped. Missing observations have no shading. Display conversion does not modify
stored counter units or CSV accounting fields.

`NetworkMetadataReader` is an Adapter: it translates NetworkManager's typed D-Bus
objects into `NetworkMetadata`, separate from kernel counters. The owner is the
unique D-Bus name captured at collection time, no service autostart or writes are
requested, and calls are cancellable, individually timed and bounded by a soft
one-second collection deadline. Cache refresh is at most every fifteen seconds;
metadata can be stale within that interval. Optional failures leave procfs and
sysfs counters intact. The desktop-only sampler and synthetic filesystem fixtures
skip manager discovery. Device classifications and Wi-Fi details follow the
[NetworkManager D-Bus device types](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/nm-dbus-types.html)
and [wireless interface](https://networkmanager.pages.freedesktop.org/NetworkManager/NetworkManager/gdbus-org.freedesktop.NetworkManager.Device.Wireless.html).
The adapter is not a new Strategy hierarchy: there is one optional manager source
and existing kernel counters retain independent semantics.

`FileSystemsPage` uses one automatic asynchronous GIO batch while mapped, every
fifteen seconds when no query is in flight. It restricts automatic measurements
to an allowlist of known local filesystem types and a 128-mount budget, revalidates
mount identity, preserves last valid observations for matching mount IDs and
exposes their time. One explicitly requested query can run independently after
canceling the automatic batch; further explicit requests wait for completion.
Cancellation suppresses stale publication but cannot guarantee interruption of
an underlying kernel filesystem call. Remote, FUSE, overlay and unknown types
remain on demand. A local filesystem can reside on a network-backed block device.
`MountRecord` retains capacity data and distinguishes missing attributes, free
space and GIO-reported available space. The page never performs mount operations.

No pattern framework is introduced: the chart and cell widgets use composition,
GTK factories and native property/event mechanisms. Sampling workers retain
ownership of their collectors; GTK callbacks and retained chart frames belong to
the main context. Verification targets include the existing performance and
mount-model tests and a focused GUI layout/pairing test. No performance or GUI
runtime claim is made without the native toolchain.

## Priority 3: process and service management

| Decision | Participants and ownership | Contract |
|---|---|---|
| Adapter | `PackageCatalog`, `ProcfsReader`, `ProcessInspector`, `StartupCatalog` | Adapts installed dpkg database path ownership, never executable content authentication. Batch up to 64 exact safe paths, cache up to 60 seconds, reject ambiguous or foreign mount/root views. Maintainer is explicitly labeled; local subprocess I/O is bounded and canceled on the worker. |
| Adapter | `Native.executable_architecture`, `Native.socket_endpoint` | Fixed-size native ELF and procfs endpoint decoders, no execution, DNS or privileges; callers own returned strings. |
| Composition | `InspectionTable`, `InspectionRecord`, `InspectionView`, `ProcessProperties` | The inspector reads only the selected section and validates identity; a structured report model converts bounded kernel records on the worker, then GTK consumes them. Sorting copies row references into a presentation store, leaving the previous thread observation available for interval rates. |
| Observer | `SystemdClient.track_job`, native D-Bus signals | Private worker context and bus connection, exact job object-path correlation and bounded wait. No global event bus or additional privilege. |
| Adapter / navigation | `SystemdClient.service_for_process`, `ProcessPage.service_requested`, `MainWindow`, `ServicePage` | `GetUnitByPID` plus verified service cgroup and process identity; user manager tried first for own processes, then system manager. The page focuses only the same manager owner and canonical unit name. |

`ServiceOutput` extracts explicit `[Unit]` dependency declarations for file-only units
without changing manager state. These are not merged or manager-resolved edges. The
bounded rotation keeps prior observations separate from current presentation and
retains no service accounting baselines across manager-owner changes.

No additional dependency, privilege helper, schema key, public API or serialized history
format was introduced. New Details columns are appended to preserve existing numeric
layout indices. User-space stack traces, detailed crash inspection and desktop window
activation remain in later priorities. Native tests cover stable multithreaded scheduling,
IPv4/IPv6 decoding and little/big-endian ELF fixtures; Vala and live manager qualification
remain unrun.

## Priority 5: desktop integration completion

| Decision | Participants and ownership | Contract |
|---|---|---|
| Adapter | `WindowClient`, `WindowBridge`, `ProcessPage` | Optional session D-Bus `Windows1` contract. Sampling worker matches PID/start ticks before publishing; GUI actions send only an explicit selected lifetime. Shell owns window and application lookup; the primary Processes bus owner is checked before mutation. No additional privilege or command execution contract. |
| Observer/composition | `DockGraphBinding`, `ResourceGraph`, `GraphModel`, shell host actor | Binding owns one graph, map/destroy/settings subscriptions and one cancellable read while mapped. Shell panel is a concrete consumer. The Dock host owns its actor and calls `destroy` when detached. The existing `Monitor1` wire format and graph freshness rules are unchanged. |
| Adapter | `SleepInhibitors`, `InhibitorWindow` | Read-only, typed logind and GNOME session methods, per-call timeout and bounded record/deadline budget. No inhibitor removal or privilege elevation. GTK presents plain text; records from different providers remain separate. |
| Adapter | `DesktopLauncher`, `MountRecord`, Files/Disks consumers | Fixed FileManager1 operations and a proposed Navigation1 device selection contract. Local block identity is validated; receiver must revalidate. Absent interface permits explicit fallback; errors and ambiguous timeouts are not retried. |

Window status is passive compositor liveness, not a claim that every application
thread is responsive. The Shell's process identity lookup is bounded by the number
of managed windows and uses exact decimal stat ticks. X11 identity is less reliable
than Wayland; restart is restricted to Wayland. A restart is a non-atomic,
cooperative sequence, not a forced termination: the extension requests normal close,
then checks that the old lifetime ended and the Shell application has no windows and
is stopped before requesting activation of the installed application. The operation
has a ten-second deadline, watches the requesting bus connection and stops on extension
unload or session lock. Already requested window close cannot be undone. No process
command line, environment or arbitrary launch command is accepted. Same-session
D-Bus caller validation is not a sandbox against other code executing as the same UID.
No new settings or history schema are introduced. Node tests verify identity parsing
and eligibility; Vala fixtures verify observation propagation and logind formatting.
Live Shell, activation and restart semantics require qualification.

## Stage 12 release boundaries and pattern review

The application, native helper, collector and shell interfaces retain their existing
ownership and stable IDs. Packaging creates no new privileged daemon. The release
checker validates filesystem contracts and invokes existing tests; it is not a new
runtime service or a generic plugin framework.

| Design | Participants and justification | Verification and remaining risk |
|---|---|---|
| Observer (framework idiom) | GObject settings notifications and GTK subscriptions notify mapped pages and desktop monitor; their owners disconnect at disposal. Shell graph binding subscribes only while mapped. No duplicate event bus. | Existing GUI and graph tests; GTK lifecycle qualification outstanding. |
| Adapter (integration boundary) | Native operations, NVML/DRM readers, NetworkManager, systemd/logind and desktop clients translate external APIs into process/resource records and explicit unavailable states. Clients do not need vendor protocols. | Native fixtures and Python tests passed; Vala and live integration pending. |
| Composition | Application owns lifecycle and delegates page collection, storage and native operations to cohesive components; Python history service keeps persistence separate from foreground presentation. | Source review and existing regression tests; no new inheritance hierarchy. |
| Direct algorithms | PID identity checks, counter differences and simple enums are not artificial GoF State, Command or Singleton instances. | Preserve behavior; do not introduce pattern scaffolding merely for naming. |

History aggregation now reuses scope resolution only for identical cgroup paths
within a single snapshot. No lookup survives into a later snapshot, when ownership
or invocation identity can change. `Usage` and DRM client sets are allocated only
for new keys rather than every observed process. Existing metric semantics,
iteration order, missing counters and SQLite schema are unchanged. The measured
synthetic fixture and regression coverage are recorded in the qualification report.

The engineering audit is source-based and bounded: declaration coverage is the
existing conservative checker, not a complete parser or proof of meaningful
comments, ownership, formatting or all 23 pattern constraints. Existing large
presentation modules, some historic overlength lines, Vala compile validity and
runtime lifecycle checks remain review items. A wholesale cosmetic refactor was
avoided without a verified native baseline.

## 0.12.1 completion changes

- `HardwareReader` combines an NVML observation with the matching DRM PCI identity.
  `PerformanceResource.merge_metrics` preserves the primary observation and fills
  unavailable identical-unit metrics; incompatible units remain separate. Unmatched
  devices retain their original IDs. The focused SMBIOS native adapter parses only
  readable kernel type 17 records, not physical memory, and does not expose serials.
- `ColumnLayout` composes GTK column identity and GSettings persistence for the
  administrative tables. The owning page saves on unmap; the view is borrowed.
  No Singleton, extra event bus or speculative factory is introduced.
- The existing desktop monitor's Observer signal and acquire/release contract now
  serves mapped process browsers; the owning page disconnects before release.
  Busiest-device summaries deliberately avoid summing overlapping traffic or engines.
- The history collector's direct startup adapter is opt-in via the existing service.
  It reads only bounded launch markers of recent current-user session processes,
  discards other environment fields and stores no environment payload. Markers are
  self-reported metadata, not a trusted proof of launch provenance. A matching
  lifetime and explicit XDG source are required. The 15-second interval is a
  sampling window, not a readiness detector. Schema v6 adds nullable duration and
  provenance to existing startup observations in one transaction.
- The existing GTK and GLib signal/lifecycle contracts handle shortcut recording
  and the visible Threads refresh. These are idiomatic framework observers rather
  than additional GoF object hierarchies. Existing compatibility names are retained.

### Server Priority 4: persistent host history

The optional personal and system monitor services share the CLI snapshot loop and
existing native resource collectors. `src/system/history_monitor.py` adapts scalar
observations to `system_history.py`, the bounded SQLite persistence facade, and
`health.py`, the rule evaluator. The GTK-independent `system_main.py` provides
read-only history/event/diagnostic queries for both clients. See
[system history architecture and limits](server-history.md). The service retains
private data only; it cannot perform privileged management and has no listener.

### Server Priority 5: local runtime administration

See [local service and runtime administration](server-runtime-administration.md)
for the shared helper boundary, optional runtime adapters, optimistic identity
checks, permission and operation contracts, and bounded collection semantics.

### Server Priority 6: terminal and table presentation

`src/cli/terminal_monitor.py` composes the existing CLI snapshot collector,
selection/filter and unit-formatting functions. This is an idiomatic presentation
adapter, not a new monitoring backend or an additional service. The CLI owns
backend path selection and the worker owns one cancellable subprocess; only the
terminal thread touches curses. The terminal restores process selections by the
observed PID/start-tick pair and freezes the explicit action target when asking
for confirmation. The backend independently validates the lifetime. The terminal
keeps a sorted row cache keyed by observation and presentation state. It never
changes the versioned raw JSON or CSV units. The added `kernel_thread` boolean is
an additive snapshot field, derived from PF_KTHREAD, not from executable names.

The GTK administrative visibility menus compose the existing `ColumnLayout`
with native GObject property binding (Observer idiom). GTK owns the widgets and
bindings; the page owns the layout and existing unmap save operation. Stable
column indexes and schema keys are unchanged. The core `ProcessViewModel`
continues to be GTK-independent and defines stable consumer/advanced sort keys.
Structured property tables reuse `InspectionTable` and preserve original report
values. No extra pattern hierarchy, remote listener or privilege boundary is
introduced. See [terminal management](server-terminal-management.md) and
[qualification](server-priority-6-qualification.md).

### Server Priority 7 — lifetime-keyed presentation and collection budgets

`ProcessViewModel.reconcile_flat` retains real `ProcessRow` instances by PID and
start ticks. Matching nodes receive the newly published immutable sample, then
emit the GObject `refreshed` signal on the GTK context. The GTK factory subscribes
only while a cell is bound and disconnects on unbind; weak references avoid a
row-to-widget lifetime cycle. This is the native Observer pattern: the source is
the presentation row, subscribers are bound column cells, and `ProcessTable`
owns the flat store. Structural changes splice the changed middle only, leaving
matching prefix/suffix rows intact. Grouped trees still rebuild; the transient
sorted flat view is also still constructed each refresh. No user selection or
process action is keyed by PID alone. Samples are not mutated after publication.

`ApplicationCatalog` memoizes resolved ancestor chains for one observation,
including negative results, preserving same-UID and parent-lifetime checks. Its
UID name cache is bounded; no persistent identity or command metadata is reused
across lifetimes. Package resolution deduplicates executable paths before the
existing bounded batch, retaining namespace/executable revalidation. The
sampler counts numeric candidates and surfaces descriptor-budget limits instead
of claiming full graphics coverage. The desktop timer, terminal worker and host
monitor leave additional idle time after expensive collection; no extra worker
or privilege boundary is introduced. The terminal caches sorted presentation
only within an observation. No custom pattern framework is required.

## Scalable collection extensions (0.20.0)

See [scalable collection qualification](scalable-collection-qualification.md).
Private optional same-context CLI/TUI snapshot reuse extends the current
in-process coordinator without introducing a privileged daemon. History owns
its durable cursor state in the same transaction as observations. Workload and
unit providers expose live continuation, not a stable remote cursor service.
Grouped row reconciliation extends the existing GObject Observer mechanism;
GTK child-store identity is retained only while the expandability contract holds.

## Historical monitoring and health completion (0.21.0)

The existing snapshot protocol adds availability and boot observations and exact
series filtering. SQLite uses the existing samples, events and metadata tables: the
heartbeat and uptime are distinct numeric series, boot/gap/classified warnings are
events, and journal progress and rule fingerprints commit with the sample. No schema
migration or new privileged service is required. Historical charts own a bounded
selected-series presentation and do not modify the collectors or resource values.
The personal rule editor submits bounded JSON to the same validation contract used
by the monitor; a same-directory atomic replacement avoids partial writes. The
notification reader is a separate dormant presentation component owned by the
existing desktop monitor. It observes committed personal events using the existing
background and resource-notification preferences and leaves legacy CPU/pressure
notifications with their existing owner. These responsibilities require no new
speculative GoF patterns or external service dependencies.


## Workload, runtime and terminal management (0.22.0)

The workload summary is an immutable page projection; the page owns the JSON
inventory and selection and virtualizes summary rows. Navigation uses observed
service control groups and mutations retain exact lifetime guards. The terminal
presentation adapter converts a fixed action grammar into existing provider
argument vectors; it never executes shell text. The diagnostic helper retains
its GTK text protocol and adds an opt-in versioned JSON envelope. Runtime
identity and accounting remain separate; namespace and host cgroup counters do
not imply exclusive ownership. Existing Observer and adapter boundaries remain;
no new pattern hierarchy or mandatory dependency is introduced.


## Advanced resource accounting (0.23.0)

The Advanced System observation facade dispatches on-demand exit records, PSS
aggregation and fixed hardware-counter queries to `advanced_accounting.py`.
These are independent read-only observations, not new always-on collectors.
The Linux v3 accounting decoder validates record length, version and endian
marker before interpreting a bounded root-owned file. PSS rows carry UID and
coverage, with lifetime checks surrounding `smaps_rollup`; they do not replace
existing fast RSS monitoring. The optional perf adapter uses fixed arguments,
a bounded duration and explicit running-coverage metadata. The existing vendor
adapter adds read-only NVLink status by GPU UUID. Status and nominal link speed
are not measured traffic throughput.

The native scheduling adapter extends the existing thread-group operation
path to normal, batch and idle policies and refuses real-time targets. No new
privileged helper or pattern abstraction is required. The optional BCC provider
extends its lifetime key with UID and validates matching credentials before
publishing private per-UID snapshots. A shared/exclusive collector lock prevents
manual per-UID mode and managed all-UID mode from overlapping. The service has
explicit administrator opt-in and retains the existing payload snapshot format;
no public aggregate or network endpoint is introduced.

Explicit direct-startup markers may now qualify within a current user's app
scope as well as the graphical session scope. Separate provenance makes the
weaker session attribution visible. Unmarked startup and readiness are not
inferred. See `advanced-accounting-qualification.md` for scope and test evidence.


## Accounting reliability (0.24.0)

The exit-history store consumes trusted accounting files through a checkpointed
reader. Its independent SQLite transaction retains record data and offsets
atomically; it deliberately does not merge cumulative exit counters with
sampled application deltas. The optional user timer invokes the same CLI path
and operates with existing filesystem permissions. The system history writer
keeps a bounded latest observation per series and evaluates visible health
observations separately from the retained rotating history page. No missing
measurement is treated as zero or evidence of continuous resource availability.
The personal process collector pages eligible UID lifetimes and pairs samples
before rotating. The socket provider validates matching credentials and operation
direction on return, removes pending entries at thread exit and rotates its
provider generation on detected losses. Only previously validated counters may
be retained briefly after a process disappears. See the current qualification
report for remaining limitations.


## Large-server collection and runtime monitoring (0.25.0)

The observation facade retains the existing JSON envelope and adds optional
`next_after` metadata for sockets, namespaces, runtime targets and PSS PID
pages. Continuation is live, not a frozen server snapshot. The runtime adapter
centralizes exact local endpoint selection and post-measurement identity
validation. Targeted PSS groups are projections of visible process identity and
unified cgroups; no new persistent process cache is introduced. Runtime history
is an opt-in projection of verified runtime execution and pinned cgroup
identities into the existing SQLite series store, with bounded rate derivation.
Namespace traffic is explicitly shared rather than attributed exclusively.
The GTK Performance cache adapter reuses the existing CLI same-owner,
credential and namespace validation contract. Cached measurements are
presentation-only; the live coordinator owns raw counter baselines and actions.
The desktop uses the existing settings and worker/cancellation mechanisms,
not a second observer or a new privileged daemon. The adapter is an idiomatic
protocol adapter; no speculative GoF hierarchy or new dependency was added.


## Interface and feature consistency (0.26.0)

The workload presentation builds an observed-page tree from canonical paths,
retaining expansion and selection by path and cgroup identity. `WorkloadSummary`
owns observed child rows; GtkTreeListModel and GtkTreeExpander present that
hierarchy. No synthetic parent receives an administrative identity. Sibling
sorting does not change the query's page boundaries. This is a concrete tree
presentation over the existing domain contract, not a speculative Composite API.

`HistoryChart` retains a bounded set of exact resource/lifetime/metric/unit series
from the already returned history page. Equal source units and resolutions share
one axis, line patterns distinguish series without hard-coded theme colors, and
gaps remain disconnected. The existing exact single-series query is unchanged.
`HealthRuleEditor` stages typed edits in the existing personal JSON draft, preserving
all other configuration fields and rejecting edits against a changed draft. It
uses GTK signals and the existing shared validator and atomic save operation;
no alternative configuration store or privileges are introduced.

`HistoryNotifications` is the shared delivery boundary for live desktop notices
and newly retained events. Existing live preferences and persistent rule policy
remain distinct. Overlapping default notifications are suppressed only while a
matching live notice is present. The terminal's existing provider adapter adds
views without changing original view indexes or management request grammar.
Property-section reads bind to the original selected lifetime and cancel
superseded requests. The fixed perf adapter validates its target and uses the
existing observation protocol; it does not execute user-supplied commands.
No new pattern hierarchy or dependency is needed.

## Correctness and reliability closure (0.27.0)

Network inventory selects the smallest bounded page from streamed protocol
records, preserving the existing sorted continuation contract. An interrupted
unordered scan cannot establish a safe next cursor; no partial namespace page
is returned in that case. Discovery and owner limits remain independent.

Runtime counter continuity is component-specific. The existing private history
rotation metadata retains bounded device/interface baselines alongside the
committed cycle, without changing database schema or public history metric
names. Disk identity evidence includes the kernel disk sequence and sysfs
identity. Network interface identity is collected only in the caller's verified
namespace. Raw cumulative observations remain distinct from rates; unidentified,
changed or reset components cannot produce new rate observations.

The persistent notification reader reconciles a stable summary notification
against the complete retained active-state set, independent of the newest event
page. The backend groups exact rule/resource/lifetime keys and returns a compact
fingerprint and count. Counter increases and kernel observations remain separate
informational notifications. Recovery candidates are selected from the current
applicable service rules, not a fixed default rule ID. The existing shared
notification delivery boundary and private database authorization remain intact.

Application history may charge a validated payload delta for a departed PID to
its previously observed application identity, only when the exact old lifetime
is present in both payload observations and the PID is observed absent rather
than merely off-page. No CPU, runtime, memory or energy usage is extrapolated.
No new GoF participants, mandatory dependencies or privileged operations are
introduced. See `reliability-closure-qualification.md` for scope and evidence.


## Final interface closure (0.28.0)

The observation page stages exact series identities independently of its current
inventory. Comparison retrieval uses the existing private database connection
and one read transaction with a bounded independent allocation per selected
series. Only compatible source units and a common tier are compared. The
HistoryChart retains its existing rendering and missing-bucket semantics. The
terminal uses fixed target grammar and query revisions to reject superseded
asynchronous reads; it shares the existing provider authorization rather than
adding management pathways. Targeted workload health is a bounded pre-rotation
observation using the existing paired cgroup provider. Optional UID PSS history
shares the monitor cycle and metadata transaction; incomplete totals are omitted
rather than joined across unrelated pages. No new database schema, privilege,
mandatory dependency, or speculative design-pattern layer is introduced.

## Production qualification closure (0.29.0)

Feature interfaces and runtime ownership remain unchanged. Source qualification
coordinates existing checks and captures evidence; it is not a runtime service
or a new facade over monitoring providers. Package validation uses the trusted
release templates as the authority for expected unit directives. ISO staging
validates a private temporary copy before an atomic non-replacing publication.
These are direct, cohesive release-tool operations; no additional GoF pattern
participants are warranted. The existing provider adapters, command facade and
GObject signals retain their contracts and lifecycle owners. The optional
loopback qualification harness uses the existing private payload reader and
requires administrator-controlled attachment independently of the test. See
`production-qualification.md` for executed evidence and blocked target gates.


## Post-Codex reliability corrections (0.30.0)

The existing history transaction owns alert lifetime reconciliation and collection
progress. `health.py` retires obsolete workload rule state only when a unique,
valid measured cgroup identity demonstrates same-boot replacement at the exact
resource path. It records ended episodes rather than recovery, removes pending
and counter baselines, and leaves conflicting/absent observations unresolved.
The retained incident summary already reconciles desktop notification lifetimes;
no duplicate notification engine or schema migration is needed.

`history_monitor.py` uses the existing atomic rotation metadata for a circular
exact-target cursor. The budget remains four helper calls per cycle, including
failed requests. A stable target set receives fair service without increasing
privileges, timeouts or collection limits. Sustained rules retain their existing
consecutive-observation contract. No new GoF pattern is applicable: these are
bounded policies within existing modules, not interchangeable backends.

The source gate checks required executable source modes. `archive_source.py`
provides a standalone exporter using standard ZIP and filesystem APIs, verifies
member names and Unix mode metadata, excludes known generated content, and
publishes only a verified archive to a new destination. It assumes a trusted,
stable source checkout, not an adversarial concurrent writer. Public symbols,
installed payload paths, database schema and CLI arguments are unchanged;
`ended` is an additive system-event state.


## Headless administrative parity (0.31.0)

The native snapshot dispatcher remains the facade for logind and startup
operations. The existing `LogindClient`, `StartupCatalog` and `AutostartStore`
own discovery, revalidation and mutation; the new dispatcher supplies opaque
SHA-256 observation tokens bound to the local boot and observed source identity.
No separate privileged service, new D-Bus interface or alternative file editor
is introduced. Tokens are optimistic concurrency checks, not authorization
credentials. The logind action client rechecks object path and lifetime against
the same unique bus owner. No interactive authorization flag is set. Startup
operations revalidate current source and state and retain existing optimistic
file mutation limitations.

The Python CLI's `collect_admin` routes the shared native and existing diagnostic,
history and health configuration helpers. Input is a bounded file descriptor,
not a shell expression. The new JSON history format is additive to the GTK TSV
protocol; no schema changes. Terminal command staging continues to require a
selected observation, explicit operation and separate confirmation. Containerd
stop uses the existing local runtime adapter and state/lifetime guard. No new
GoF abstraction is justified: these changes extend existing provider adapters
and the facade's supported operations, preserving ownership and error contracts.


## Consumer and server accounting completion (0.32.0)

The existing systemd adapter now retains a bounded set of previous application
unit names alongside current candidates. `sampling.unit_usage()` produces
independent same-invocation interval deltas with observed owner evidence; the
personal store commits them atomically with sampled usage. The original
history-v4 wire report and usage table remain unchanged. The companion
`unit_usage` table shares retention, reset and the existing database page cap.
The reset generation also guards companion data if an older tool resets the
original table. Mixed-version collectors are not a supported deployment mode.

`application_identity.py` is one shared source installed alongside each of the
existing history and system providers. It adapts desktop-entry files and launch
metadata to bounded desktop ID and literal-command evidence. In a source tree,
the system provider resolves the shared source relative to its module. Installed
providers resolve their local identical copy. Matching does not authorize any
operation or launch commands. Other users' environments and personal XDG roots
are not read; unidentified processes remain explicit. Unmarked startup candidates
are conservative inferences, separated from existing explicit markers and unit
observations. No environment or command-line contents are persisted by this path.

The system history writer adds `weighted_samples`, a companion table with
covered seconds, integral and extrema. Consecutive matching series use bounded
previous-value hold estimates, split at coarse bucket boundaries. Monotonic
sample token checks, boot boundaries, the high-water mark, missing rows and
bounded gap rules prevent inventing covered time. Previous sample aggregates and
protocols are not rewritten. Retention and the original database size cap also
apply to the companion. No conversion of pre-upgrade aggregates is performed.

PSS, hardware and workload IP history reuse existing provider adapters and the
committed rotation metadata. One UID and one exact unit per due cadence bound
optional work. Hardware counts remain one-second samples with running coverage;
workload IP rates use the manager invocation and cgroup lifetime plus the actual
monotonic observation interval. Reset/replacement/missing counters rebaseline.
Provider requests are read-only, without automatic authorization or enablement.

These changes extend existing adapter and facade boundaries; no new GoF class
hierarchy or duplicated management backend is needed. GTK delegates to the same
helpers and uses declarative controls. See the qualification report for tests and
remaining native, performance and live provider qualification.


## Shared process presentation and specialist providers (0.33.0)

`SharedProcesses` is a narrow adapter from the existing owner/namespace-bound
personal cache JSON to `ProcessSnapshot`. It is deliberately presentation-only:
`ProcessPage` selects it only for the opt-in flat consumer view, otherwise calls
its existing `SnapshotCoordinator`. The adapter does not enter coordinator rate
baselines or administrative actions. No additional shared daemon, singleton or
IPC framework is required. Additive envelope metadata preserves schema v1.
`process_page` provides deterministic bounded output from the current snapshot;
a supplied timestamp must match the cached observation. This does not freeze
live process discovery or reduce kernel scanning work.

The specialist native scheduling entry point uses the existing guarded thread
operation path, with additional UID and finite real-time CPU burst checks. It
never invokes the authorization helper. NUMA observation is read-only for exact
process lifetimes; systemd workload node settings additionally verify the parent
effective mask and read back the target's effective mask. These are independent
kernel controls, not arbitrary remote memory-policy injection. The accelerator
adapter uses fixed read-only NVIDIA commands and optional driver-bound Intel VPU
sysfs fields. Cumulative traffic is never presented as a rate. Existing provider
selection remains a small fixed dispatch rather than a speculative GoF hierarchy.


## Historical measurement and health scheduling correctness (0.34.0)

`measurement_catalog.py` owns the explicit provider/metric/unit semantics used
by the existing history facade. It is a fixed table and a bounded set of
provider-specific label recognizers, not a new polymorphic provider hierarchy.
`system_history.py` applies the same classification to integration and retained
query filtering, using a connection-local SQLite predicate for existing derived
rows. This requires no database migration or privilege changes. Unknown metric
contracts remain visible in ordinary history but are not integrated as gauges.

`history_monitor.py` schedules exact workload observations using persisted
current-boot alert state, a shared continuity-window policy from `health.py`,
and the existing atomic rotation metadata. Deadline selection is a deterministic
bounded scheduling policy; direct functions are sufficient because there is no
requirement for interchangeable scheduling algorithms. The reserved discovery
slot prevents indefinite starvation, but overload can prevent sustained alert
activation. The evaluator continues to reject excessive gaps and does not infer
recovery from absence. Qualification covers legacy row filtering, incompatible
measurement kinds, scheduling fairness, overload, configuration changes and
end-to-end pending/active/recovered transitions.

## Final reliability closure (0.39.0)

The personal history stores use one private-directory validation function in
`history/private_storage.py`. The System History and exit-history adapters
validate the shared application-owned parent before opening their own private
leaf. The system service keeps its distinct fixed DynamicUser path. Meson
installs the same shared module with each existing helper. The perf adapter
requires explicit matching cgroup output before attaching its verified target
identity. These corrections retain the existing persistence and Adapter
boundaries without introducing new classes, services, or schema migrations.
See [final reliability qualification](final-reliability-qualification.md).
