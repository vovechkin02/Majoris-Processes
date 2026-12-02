# Processes

Majoris Processes is the native task manager and system resource monitor being developed for Majoris OS.

**Version:** 0.39.0 — final reliability and release closure.
**Target:** Debian 13 (Trixie), GNOME/GTK4/libadwaita desktop or headless Linux server.
**Status:** The original 12 stages are implemented in source. The supplied post-Codex 0.38.0 checkout includes the personal history directory creation fix and adjusted GTK window-size test. Updated native build logs were not included; 0.39.0 requires native qualification. Server Priorities 1–7 add headless operation, workload management, advanced system observations, persistent system history, local runtime management and an interactive terminal monitor. See the [server foundation](docs/server-foundation.md), [workload management](docs/server-workloads.md), [advanced system observations](docs/server-system-observations.md), [system history](docs/server-history.md) and [runtime administration](docs/server-runtime-administration.md) and [current qualification report](docs/final-reliability-qualification.md). Native targets and live hardware and systemd operations require target-system qualification. See the current qualification report for executed test evidence; native qualification on Debian 13 remains outstanding. It is not production-qualified.
**License:** not yet specified by the repository owner; see [License](#license).

## Contents

- [Features](#features)
- [Requirements and dependencies](#requirements-and-dependencies)
- [Building and installing](#building-and-installing)
- [Quick start and usage](#quick-start-and-usage)
- [Architecture and source layout](#architecture-and-source-layout)
- [Security, resources and compatibility](#security-resources-and-compatibility)
- [Testing and release qualification](#testing-and-release-qualification)
- [Documentation and contribution](#documentation-and-contribution)
- [License](#license)

## Features

Processes provides a live process browser backed by Linux procfs and the existing
GTK navigation, window preferences, application identity, desktop entry and icon.

- Application groups, system/background categories, process tree, flat list, control groups, and services/scopes.
- Search by process name, PID, UID, user, desktop application ID, Debian package,
  executable or command.
- Current-user, active, selected, state, kernel-thread and UID filters; all displayed columns have sort choices; sortable sibling rows;
  resizable, reorderable and configurable columns; multiple selection.
- CPU utilization normalized across the host, resident memory, storage I/O rate,
  status, nice value, affinity and executable metadata. Unknown and partial metrics
  are labeled instead of displayed as zero. CPU and memory headers show host totals; disk, network and GPU headers show the busiest observed device/interface.
- Confirmed terminate, force-stop, suspend, resume and observed process-tree actions
  using Linux pidfds. Optional Polkit authorization is limited to those signals.
- Observed thread-group priority, affinity, I/O priority and idle scheduling control, subject to
  kernel permissions and non-atomic partial-failure semantics. Run new tasks without a shell, open executable directories and view
  process properties.

The Performance page provides selectable graphs for aggregate and per-logical-CPU
activity, memory composition, swap and paging, CPU/memory/I/O pressure, individual
block devices and network interfaces. It includes 1/2/5-second or custom 1–60-second sampling, pause, and 60/120/300-second
history, paired read/write and receive/send graphs on shared scales, CPU/kernel overlays,
resource previews and paged logical CPU graphs, numeric measurements, and dynamic discovery.
Stage 4 extends this page with DRM graphics devices, optional NVIDIA NVML telemetry,
compute accelerators, visible DRM engine utilization, hwmon and thermal sensors,
powercap energy domains, battery readings and CPU topology/cache/frequency details.
The Processes table includes DRM client GPU/accelerator activity and optional
resident-buffer columns. Driver and permission limitations apply; these are not
complete device-wide or uniquely owned memory statistics.

Details provides a flat, live process table with additional configurable identity,
scheduling, memory, I/O, security and command-line columns. Double-click a process
or choose Properties to inspect its threads, file descriptors, mapped regions,
proportional/private memory, sockets, credentials, namespaces, environment and
resource limits. Threads, descriptors, mapped regions, sockets and limits have sortable
structured tables; general, resource, security and diagnostics reports use field/value tables. Thread CPU rates require two observations of the same lifetime; the visible Threads section refreshes automatically.
Network endpoints use numeric IPv4/IPv6 addresses and decoded states. The General and
Resources sections expose ELF architecture, local Debian package ownership and observed
private clean/dirty memory. The limits section can open the existing confirmed soft-limit
editor. Inspection is bounded and performed off the GTK thread. The environment requires
an explicit reveal action.

Services presents system and current-user systemd units, including loaded and
file-only services, startup state, main PID, CPU rate and unit-wide memory where
available. Search, sort and filter by unit type. Inspect dependencies, configuration
and recent logs; request start, stop, restart, reload, enable, disable or failed-state
reset through systemd's own authorization policy. Navigate to a verified main
process in Details or from Processes/Details to an associated verified service.
The job tracker subscribes before submitting a job and reports its matching final result
when observed; timeouts and lost signals remain unconfirmed. Resource queries rotate
through large active lists. File-only dependency inspection shows declarations rather
than loading units.

Users lists visible process owners (including service accounts without login sessions), logind users and their local, remote, graphical and terminal sessions,
with expandable process rows, visible-process resource accounting, session properties,
and confirmed lock, activate, terminate and sign-out requests.

Workloads inspects the visible cgroup v2 hierarchy, including cumulative CPU, memory,
I/O, task, pressure and limit-event statistics. The shared headless and desktop provider
reports sampled rates and exact cgroup identities. Systemd-managed workloads support
confirmed resource property changes and freeze/thaw through the selected manager;
no raw cgroup files are written. See [workload management](docs/server-workloads.md).

Advanced System provides a searchable, cancelable observation table with network
connections and listening ports, visible network namespaces, protocol counters and
retransmission rates, CPU-socket and NUMA activity, memory commitment, huge page pools,
local mount inode usage, block-device relationships and RAID state. Optional read-only
NVIDIA utility queries expose supported MIG, ECC, recovery and PCIe observations.
The same page provides System History, System Events, Monitoring Availability,
Boot Diagnostics, Personal Health Rules and System Diagnostics views. Select a
retained history row and plot the exact resource, metric, lifetime and unit.
The chart uses sample averages and observed ranges; missing buckets remain blank.
Optional personal and system monitors retain sampled host, workload and service data
in private SQLite storage with four retention tiers and configurable health rules.
Committed heartbeats, observed boot changes, automatic service restart counters,
carrier observations and opt-in classified kernel warning events supplement the
existing health rules. Personal rules can be edited and validated in the desktop
interface. See [health completion](docs/health-completion-qualification.md).
Headless JSON/CSV and local Prometheus export require no graphical session or listener.
See [system history](docs/server-history.md) for activation, configuration and limits.
See [advanced system observations](docs/server-system-observations.md).

Startup Apps discovers effective XDG autostart entries and installed current-user
systemd services. Search, sort, inspect the configuration and command, open the
executable/configuration directory, add or edit desktop entries, remove user-local
entries, or change supported enablement states. System-wide desktop entries are
changed only through current-user overrides. The startup-impact rating uses qualified CPU and storage observations where both are available, otherwise explicitly labeled activation latency. Retained systemd activation durations and bounded, explicitly marked direct XDG process observations are available; they do not prove application readiness. Missing
publisher fields can show the installed executable package maintainer, explicitly labeled
as such rather than a verified software publisher.

App History provides optional persistent current-user resource accounting, including
CPU time, observed runtime, average and peak combined RSS, storage read/write totals,
visible DRM engine time, estimated CPU-package energy and last observed time. A
systemd user service samples independently of the window, stores daily UTC totals
in a private SQLite database, and retains records for exited applications and across
reboots. Search, sort, select a reporting period, change retention, reset or export
CSV. Collection is disabled until explicitly enabled; unobserved usage is not
backfilled.

File Systems lists mounts in the current namespace, filters pseudo file systems,
and displays total, used, free, available and usage columns. Known local filesystem
types are queried asynchronously while the page is mapped, with at most 128 automatic
queries per pass. Other file systems retain explicit on-demand measurement. Tooltips
show the last observation time; inaccessible measurements are not replaced with zero.
The page opens mount points in Files and hands identified block devices to Disks.
Priority 2 adds persistent appearance, default process grouping/filter, sampling and
chart preferences, independent process and administrative table layouts, theme-derived resource
heatmaps, SI/IEC display and network rate units, configurable notification thresholds,
and desktop shortcut presets plus a confirmed custom shortcut recorder. NetworkManager provides optional Wi-Fi and managed-device
metadata; EDAC adds memory module capacity/type/location and error counts when exposed.
CPU virtualization flags are reported as exposed processor features, not firmware status.
See [Priority 2 qualification](docs/priority-2-qualification.md) for limitations.

Priority 1 adds optional current-user application-unit IP counters, live estimated
CPU-package power, deduplicated observed GPU client aggregation, optional NVIDIA
process utilization and Intel i915 PMU engine telemetry. The extended pass adds
optional per-PID TCP/UDP socket payload accounting, NVIDIA memory observations
and sampled activity-time estimates, Xe PMU engine telemetry, battery graphs,
and additional generated-autostart accounting. These are conditional measurements,
not universal wire traffic or exact startup costs. See
[Extended Priority 1 qualification](docs/priority-1-extended-qualification.md).

Advanced diagnostics are available from the Processes and Details action menus:
search visible descriptors globally, sample thread wait channels and kernel stacks,
inspect observable file-lock relationships, capture two user-space stack snapshots,
and generate and export limited process/system reports. Select a crash by its exact
boot/PID/timestamp ID to inspect or retrieve the recorded core. Optional GDB with
Python support and systemd-coredump tools operate without privilege elevation.

Core generation and retrieval publish private files under
`$XDG_STATE_HOME/majoris-processes/diagnostics` (default `~/.local/state`), with at
most eight managed entries and a 512 MiB per-file limit. List Managed Dumps shows
IDs; Export Managed Dump uses a local file chooser and never overwrites an existing
file. Remove Managed Dump deletes only the selected managed copy, including
interrupted artifacts, not journal originals or exported copies. Treat all cores as
sensitive. Cancel sends a cooperative request and waits for cleanup; already-applied
side effects cannot be undone. Pidfds, pinned proc directories and a GDB post-attach
identity gate reduce but do not eliminate numeric PID races. Confirmed soft-limit
changes use the observed hard limit, which can itself change concurrently.
See [Priority 4 qualification](docs/priority-4-qualification.md).


Stage 11 adds compact CPU, memory, busiest-disk, busiest-interface and measured-GPU
graphs, opt-in background monitoring, sustained resource-pressure notifications,
command-line page/PID routes, D-Bus activation, desktop actions, and standard file
manager and disk application launch integration. An optional GNOME Shell 48
extension provides a panel graph, Ctrl+Shift+Esc and compact always-above behavior.
The separate Majoris Dock can consume the documented Monitor1 interface; its own
source has not been modified. See [Stage 11 qualification](docs/stage-11-qualification.md)
and [shell integration](integration/gnome-shell/README.md).

Priority 5 adds Switch to application, Window unresponsive status, and a confirmed
cooperative restart from the Processes and Details action menus. The enabled Shell
48 extension matches the selected PID and start ticks against current window owners.
Restart is limited to responsive, closable Wayland windows of one verified process
lifetime of an installed application (up to 16 windows); it requests normal close and waits up to ten seconds for the old
application to exit. It never sends a kill signal or replays a command line. Sleep
Inhibitors opens a read-only logind and GNOME session report. Files navigation uses
FileManager1, preferring a compatible running Majoris Files service. Disks navigation
uses the optional Navigation1 contract when available; otherwise it opens the storage
application without claiming to select a device. The reusable Dock graph binding
is exercised by the panel extension; installing it into the separate Majoris Dock
requires a host-side attachment. See [Priority 5 qualification](docs/priority-5-qualification.md)
and the [cross-application contract](integration/desktop-navigation.md).


## Requirements and dependencies

The intended platform is Debian 13; the minimum library versions are defined in
[`meson.build`](meson.build). The build requires Meson 1.3+, Ninja, a C compiler,
Vala (Debian 13's 0.56 series), GLib/GObject/GIO 2.80+, JSON-GLib 1.6+,
and, for the desktop profile, GTK 4.14+, libadwaita 1.5+,
GResource/GSettings build tools and Python 3. The optional history user service
requires the Python 3 standard-library SQLite module and systemd user manager at
runtime. No GNOME platform upgrade is required.

On Debian 13, install the development prerequisites:

```sh
sudo apt install build-essential meson ninja-build valac libglib2.0-dev libjson-glib-dev \
  libgtk-4-dev libadwaita-1-dev python3 desktop-file-utils gtk-update-icon-cache \
  xvfb xauth dbus-daemon polkitd pkexec
```

The Services page uses the system and session D-Bus connections to systemd.
`systemctl` and `journalctl` from the systemd package are required for configuration
and journal inspection. The current user must have appropriate journal access.
An absent manager is handled explicitly, including in containers and WSL. The Users
page requires systemd-logind on the system bus for user/session enumeration and
management; no additional privileged helper is installed.

NVIDIA NVML is optional and loaded at runtime from the installed driver. No
NVIDIA development package or device is required to build or run the application.
Polkit and an active graphical authentication agent are optional for authorized
signals. Local process management does not depend on them. GTK testing requires a display or Xvfb. A session D-Bus is needed for application
uniqueness and the GUI integration test. Majoris Theme controls the shared styling;
the application does not inject a custom stylesheet. Native GTK styling is used if
Majoris Theme is not installed.

## Building and installing

For a server without a graphical desktop, see the [headless build and package
instructions](docs/server-foundation.md). Configure with `-Ddesktop=false`; no
GTK/libadwaita development or runtime dependency is selected by that profile.
The optional system and personal monitors retain private resource history and are
never started automatically by installation. The `processes` command can query live
processes and performance, systemd services, login sessions and process properties
without requiring the service.

From the repository root:

```sh
meson setup build --prefix=/usr
meson compile -C build
meson test -C build --print-errorlogs
```

To run the uninstalled application, point GSettings at the compiled schema:

```sh
GSETTINGS_SCHEMA_DIR="$PWD/build/data" ./build/src/majoris-processes
```

Install into the system prefix or use a staging directory:

```sh
sudo meson install -C build
DESTDIR="$PWD/staging" meson install -C build
```

The history command and service are installed by Meson. An uninstalled GUI can
show the template but requires the installed helper at the configured prefix for
history operations. After installation, if the user manager has not refreshed its
unit inventory, run `systemctl --user daemon-reload`. No history collector is started or enabled by installation. The installed desktop
monitor autostart launcher exits without sampling unless background monitoring
was explicitly enabled. The shell extension must also be enabled separately.

Debian source packaging is now provided under `debian/`. Run the strict build and
staged-install gate, then build the binary package on Debian 13:

```sh
python3 -B tools/qualify_source.py /tmp/processes-source-evidence
python3 -B tools/qualify_release.py build-qualification
dpkg-buildpackage -us -uc -b
```

See [release engineering](docs/release-engineering.md) for Debian dependencies,
package checks, installation and target-system qualification. The
[live-build staging adapter](integration/live-build/README.md) accepts a verified
local package. No compiled `.deb` or ISO is included in this source release.

## Quick start and usage

For headless monitoring after installing the core and CLI packages:

```sh
processes list --format json
processes top --count 5 --interval 5
processes performance memory
processes services --format csv
processes connections --listening --format json
processes namespaces
processes protocols --search Retrans
processes numa --search HugePages
processes storage --search Inodes
processes accelerators --vendor
```

See the [headless command and security contract](docs/server-foundation.md) for
all commands, optional monitoring and the split packages.

Launch **Processes** from the desktop application menu, or run `majoris-processes`.
Select a page from the sidebar. Open **Settings** to choose the page displayed on
future window creation. Normal window dimensions are saved on close; when closing
maximized, the previously saved normal dimensions are retained. The next launch
restores the maximized state.

```sh
majoris-processes --help
majoris-processes --version
majoris-processes --page performance
majoris-processes --pid 1234
majoris-processes --compact
```

Use the Processes page to choose a grouping, filter and sort order. Expand groups
with the disclosure control. Select one or several rows, then choose End task or
another operation from the action menu. A selected application group targets its
currently represented processes; category headings are not action targets. Confirm
all signal actions. Authorization is opt-in for a permission-denied signal and only
works when the helper and policy have been installed into trusted system paths.

Open **Performance**, select a resource and then a measurement. Select CPU for
aggregate utilization or an individual CPU for per-core activity. Memory and Swap
show capacity, composition and paging counters; Pressure shows the kernel
Pressure Stall Information (PSI) metrics. Disk and Network resources are discovered
from the current Linux namespace. Select GPU, Accelerator, Sensor, Thermal, Power
or Battery resources where detected. NVIDIA NVML and DRM views may describe the
same device; do not add their values together. Measured power and estimated battery
runtime are labeled separately. Choose a refresh frequency and graph duration.
Pause freezes the last sample; resuming takes a fresh counter baseline. A first
rate sample, missing counter or reset appears as Unavailable rather than zero.

Open **Details** to search or sort individual process lifetimes. The Processes
menu's Go to Details action selects the matching lifetime, not merely the PID.
Double-click a row or choose Properties. Select a section and use Refresh to read
it again. For Environment, select Reveal environment only when appropriate; the
contents may contain credentials. Open Files lists descriptors rather than reading
the files themselves. Network displays matching visible socket records with decoded
numeric addresses; optional socket payload accounting is a separate provider.
Memory Maps includes bounded structured `maps` and `smaps` records. Values may be
absent because of kernel permissions or process exit. Limits offers confirmed
modification of supported soft limits. Open Diagnostics from the process menu for
stack sampling, lock inspection, crash records, core management and reports.

Open **Services** and select System or Current user. The default filter is Services;
choose All units, Sockets, Timers or Mounts for other systemd unit types. Select a row
and choose Properties to inspect general metadata, dependencies, configuration or
logs. Configuration and logs are read-only, bounded, and use the current user's
permissions. Select an operation and Apply to review and confirm the exact target;
interactive authorization is opt-in. Enable/disable changes persistent unit files,
not current running state. CPU is measured in percent of one logical core (and can
exceed 100%). A dash means no trustworthy measurement. Go to process is available
only for a validated main process lifetime and cgroup membership.

Open **Users** to browse login-manager users and sessions. Expand a user to show
its sessions and all its visible processes. Expand a session for its observed scope
subset. Search automatically expands matching groups; clear search to collapse them.
Select a user or session for Properties, or a process for Go to Details. Select an
operation and Apply to confirm the exact target; sign-out can terminate all sessions
and processes for a UID, including your own. CPU is host-normalized; RSS can double
count shared memory; an asterisk denotes partial visible-process counters. Network
shows observed socket payload where an administrator has enabled the optional
provider, otherwise qualifying application-unit IP traffic on aggregate rows.
The two sources have different meanings and are never summed. GPU shows the busiest observed device/engine after deduplicating clients,
not total device utilization.

Open **Startup Apps** to inspect login applications and current-user services.
Choose a source filter or sort by status, impact, CPU time or disk activity. Add
and Edit accept a desktop-entry Exec command; the editor checks the first executable
without executing the command. Existing desktop restrictions and D-Bus activation
settings remain in effect. Enable and Disable write a user-local override for
system-wide entries, without changing the system file. Remove deletes a user-local
file; if a lower-priority entry exists, it becomes effective again. Service enablement
requests use the user manager and do not start or stop running services. Properties
shows the measurement provenance, and Open location offers the executable or
configuration directory. Use Refresh after changes elsewhere or to collect a fresh
early-login observation. The impact labels (Low under 0.5 s, Medium under 2 s, High
otherwise) are based on activation latency, not a Windows-compatible CPU/disk score.
The optional history collector also retains qualified generated XDG autostart
unit CPU and I/O observations associated with a recent graphical login. These
are cumulative observations, not exact startup costs; unmatched entries remain
unavailable.

Open **App History** and choose **Enable collection** to start the current-user
collector. It continues while the user manager runs, even when Processes is closed.
Use Refresh to read the latest totals. Choose Today (UTC), 7, 30, 90 days or All
retained; the retention policy limits every period. Select 7, 30, 90 or 365 days and
Apply retention to remove expired buckets. Reset history clears all retained data,
while Disable collection stops future sampling without clearing existing data. Export
CSV writes the entire selected period (not the current search filter) to a local
file selected by the user. CPU and runtime are seconds; memory is observed RSS;
energy is a conditional CPU-package estimate in joules, not measured application
energy. Network columns show observed IP accounting from qualifying application
units; Socket Received and Socket Sent show separate observed TCP/UDP payload
bytes. Estimated NVIDIA Time is a conditional estimate, not cumulative DRM
engine time. Device history displays retained battery charge and signed-power
graphs, as well as the original battery and startup text reports. The last-used
timestamp is the last matched sample, not the last interactive window activation.

Command-line equivalent after installing under `/usr`:

```sh
systemctl --user enable --now majoris-processes-history.service
systemctl --user status majoris-processes-history.service
/usr/bin/python3 -B /usr/libexec/majoris-processes-history/history_main.py report 30
systemctl --user disable --now majoris-processes-history.service
```

### Interactive terminal monitor

Run `processes tui` in a local terminal or SSH session. See [terminal management](docs/server-terminal-management.md) for keys, filtering, scope, confirmation and limitations. The original noninteractive `top` command is unchanged by default.

### Advanced resource accounting

The Advanced System page and headless CLI expose on-demand proportional memory
by UID, completed processes from Linux v3 process accounting, and optional
one-second host hardware performance counters. The accelerator view also reads
NVIDIA NVLink status when vendor queries are enabled. No optional provider is
activated merely by installing Processes.

```sh
processes proportional-memory --format json
processes exit-accounting --format csv
processes hardware-counters
processes accelerators --vendor
processes scheduler PID START_TIME_TICKS batch --yes
```

The exit view reads the existing root-owned `/var/log/account/pacct` file, when
Linux process accounting is independently configured and readable. It includes
short-lived completed processes, but these records are not added to sampled App
History. Command names are truncated kernel names, not reliable app identities.
PSS reads `smaps_rollup` on demand and reports coverage. Hardware counters require
optional `linux-perf` and kernel access; unavailable values are not zero. Normal,
batch and idle scheduler changes require the existing lifetime and confirmation
guards. Real-time scheduling is intentionally not modified.

Marked direct autostart observations now include matching user-manager app
scopes. They are still limited to a recent unambiguous graphical login and the
first 15 seconds of a process lifetime; scope-to-session attribution is inferred.
See [advanced accounting qualification](docs/advanced-accounting-qualification.md).

### Optional socket payload provider

This provider is not launched by Processes and is not enabled automatically.
A system administrator may install the distribution BCC Python package (`python3-bpfcc`)
and compatible running-kernel headers, then explicitly run the installed collector
for a chosen non-root UID. For an installation under `/usr`:

```sh
sudo /usr/bin/python3 -I /usr/libexec/majoris-processes-accounting/socket_collector.py 1000
```

Replace `1000` with the intended local UID; stop with Ctrl+C. Alternatively, an
administrator who has reviewed the installed provider may opt in to a single
all-UID collector on the host:

```sh
sudo systemctl enable --now majoris-processes-socket-accounting.service
sudo systemctl disable --now majoris-processes-socket-accounting.service
```

The service runs as root to attach BCC probes; it does not offer any remote
listener or expose other users' counters to ordinary clients. System-wide and
manual per-UID collectors cannot run together. Mixed-credential processes are
excluded. All-UID collection is bounded and remains subject to missing probes,
process exits, credentials, map pressure and kernel compatibility. Review the
qualification report before enabling the service on production systems.
Do not run an
unreviewed source checkout as root. The provider requires working BCC kprobe support
and applicable kernel policy. It captures positive return lengths from generic TCP/UDP
socket send/receive operations, not packets, destinations, or contents. It excludes
nonconsuming peeks and kernel/I/O worker tasks. Shared sockets are attributed to the
executing process; asynchronous operations, bypass paths, probe misses, and short-lived
processes can be absent. No socket traffic is inferred from network namespaces.
A private, fresh snapshot under `/run/majoris-processes-network` is read by that UID
only. The GUI and history collector stay unprivileged. Systemd IP bytes remain
separate. See the extended qualification report before deploying the provider.

The database persists under `$XDG_STATE_HOME/majoris-processes` (default
`~/.local/state/majoris-processes`). No data are sent to external services. Reset
is logical deletion, not a forensic secure-erasure guarantee.

The stable application ID is `com.majoris.processes`. There is no installed public
library API. The application exposes the versioned read-only `Monitor1` session-bus
contract for resource graphs; see [shell integration](integration/gnome-shell/README.md).
Enable background monitoring in Settings to collect after the windows close and
across graphical logins. Resource notifications are a separate opt-in. Disable
background monitoring to stop collection when no compact window is mapped.
The optional GNOME extension is not enabled automatically.

## Architecture and source layout

| Path | Responsibility |
|---|---|
| `src/app/` | Entry point, application activation and version handling |
| `src/core/` | GTK-independent process management, shared snapshot coordination, resource sampling, systemd/logind adapters, XDG autostart and bounded history |
| `src/cli/` | Vala JSON snapshot executable and headless command/service lifecycle |
| `native/` | Focused Linux syscall bridge, signal helper, local address and NVML adapters |
| `src/gtk/` | Navigation, preferences, process browser, performance dashboard, service, session, startup, history and desktop monitoring |
| `integration/gnome-shell/` | Optional shell extension and reusable resource graph |
| `src/diagnostics/` | Unprivileged bounded diagnostic command |
| `src/system/` | Shared bounded advanced system and network observation providers |
| `src/history/` | Headless Python user collector, interval reduction, SQLite storage and CLI protocol |
| `data/` | XML UI template, resource manifest, schema, launcher and icon |
| `tests/` | Unit and integration verification |
| `tools/` | Source documentation checker |
| `docs/` | Architecture, implementation scope, engineering standards and qualification |

See [Architecture](docs/architecture.md) for ownership and compatibility contracts.
See [Development stages](docs/development-stages.md) for the implementation plan.

## Security, resources and compatibility

The graphical application runs as the logged-in user. It scans procfs without
privilege escalation and does not transmit process metadata. Only explicit opt-in
history collection persists application identifiers and aggregate resource counters. Command-line
text is limited to 8 KiB per process; process names and arguments are shown as plain
text. Each process browser runs one sampler while mapped. The Details inspector reads
only the chosen section, checks PID/start ticks before and after, limits individual
kernel records to 1 MiB and descriptor/thread walks to 4,096 entries, cancels stale
requests, and does not elevate privileges or persist inspection results. Environment
values are cleared on section changes and close, but manual clipboard copies are
outside the application's retention control.

Signal operations use a pidfd and verify the captured PID/start-time pair before
signaling; PID 1, the calling process and zero start ticks are rejected. The optional
installed `majoris-processes-action` helper accepts only four numeric signal tokens
and requires administrator authentication through its Polkit policy. Do not install
that policy with a helper residing in a user-writable directory. The GUI is never
relaunched as root. Priority, affinity and idle scheduling use numeric-PID syscalls
with before/after identity checks; the residual kernel API race is disclosed and these
operations never use the privileged helper. They visit the observed threads, checking
leader and thread lifetime before and after numeric operations. This is not atomic;
threads may exit or start during collection and earlier changes may survive a failure.

Grouped resident memory can double-count shared pages. Disk rates depend on access
to `/proc/PID/io`; first samples and inaccessible counters remain unavailable.
Application identification uses desktop entry and cgroup heuristics, not a claim of
complete compositor/window mapping. No privileged system daemon is installed.
The optional history collector persists application accounting. The desktop monitor
retains only in-memory host summaries and exports no process metadata. Performance
page collection is visible-page-only and does not run as root;
it retains at most 301 numeric sample frames over five minutes, with no persistent
telemetry in the Performance page itself. Device metrics use kernel namespace counters, which need not correspond
to the physical host when run inside a container or virtual machine. Local network
addresses are numeric and collected without DNS. Service mutations are fixed D-Bus methods against the observed manager owner;
there is no new privileged helper or arbitrary command execution. Service scans
use named properties (not bulk service environments), run only while visible,
and discard stale results. Journal/configuration reads are capped at 256 KiB raw
input and 12 seconds and do not elevate privileges. See [Stage 6 qualification](docs/stage-6-qualification.md)
for remaining service-specific constraints. Startup scans and writes run off the GTK
thread. Desktop files are bounded to 1 MiB, with up to 4,096 enumerated directory
entries; stale selections are checked by path, digest and ETag. Writes and removal
are restricted to user-local files, with no privileged helper or command execution.
The history collector is opt-in, same-UID and limited to 8,192 scanned PID entries
and 4,096 total fdinfo entries per sample. It stores no command lines or environment
variables. It uses private SQLite files, bounded reports and transaction-protected
reset generations. See [Stage 9 qualification](docs/stage-9-qualification.md) for
coverage boundaries and installed-service testing.
See [Stage 8 qualification](docs/stage-8-qualification.md) for startup accounting and
editing limitations. See [Stage 4 qualification](docs/stage-4-qualification.md) for current advanced telemetry limits.
See [Stage 3 qualification](docs/stage-3-qualification.md) for core performance limitations.
See [Stage 2 qualification](docs/stage-2-qualification.md) for limitations.

## Testing and release qualification

```sh
python3 tests/unit/test_source_contract.py
python3 -B tests/unit/test_history.py
python3 -B tests/unit/test_diagnostics.py
python3 -B tests/unit/test_advanced_diagnostics.py
node --test tests/unit/test_desktop_graph.mjs  # Optional Node.js test
python3 tools/check_documentation.py
meson test -C build --print-errorlogs
python3 -B tests/release/test_package_contract.py
python3 -B tests/benchmarks/history_accounting.py
```

The Meson tests register headless identity, sampling, grouping and rate cases, source
consistency and documentation checks, native helper tests against disposable child
processes, CLI execution, and GTK navigation, persistence and live-page integration. Stage 3 adds deterministic
performance fixtures, history retention, live sampling and cancellation, the native
address adapter, and performance-page selection. Stage 4 adds synthetic hardware
fixtures, DRM accounting and NVIDIA record tests, and a native fake-NVML ABI test. GUI tests
use an isolated memory settings backend and session D-Bus; if a display is unavailable,
Xvfb is used where installed. A skipped GUI test does not qualify a release.
Stage 6 adds unit merge, optional accounting and scope-specific argument fixtures,
and a Services template/navigation check. See [Stage 6 qualification](docs/stage-6-qualification.md)
for historical service results. Stage 7 adds login-list, lifetime, session-scope and
resource aggregation fixtures and a Users template/navigation check. See
[Stage 7 qualification](docs/stage-7-qualification.md) for historical results. Stage 8
adds temporary-directory autostart fixtures, activation measurement fixtures and a
Startup Apps template/navigation test. See [Stage 8 qualification](docs/stage-8-qualification.md)
for historical startup verification. Stage 9 adds real SQLite persistence, retention,
reset, counter and export tests, a Vala protocol test and history-page navigation.
See [Stage 9 qualification](docs/stage-9-qualification.md) for current verification
and outstanding qualification.
Stage 5 evidence remains in [its historical report](docs/stage-5-qualification.md).
Stage 4 evidence remains in [its historical report](docs/stage-4-qualification.md).
Stage 3 evidence remains in [its historical report](docs/stage-3-qualification.md).
Stage 2 evidence remains in [its historical report](docs/stage-2-qualification.md).
Stage 1 evidence remains in [its historical report](docs/stage-1-qualification.md).

## Documentation and contribution

Follow [Majoris Engineering Standards v1.8](docs/engineering-standards.md) and
[CONTRIBUTING.md](CONTRIBUTING.md). All original project source uses American English.

## License

The supplied initial repository did not include a license. The repository owner must
select a license and confirm copyright and maintainer metadata before publication
or distribution. `debian/copyright` records the absence of a license; it is not a grant. The new source and icon are
original to this implementation; no GNOME System Monitor source or assets were copied.

### Scalable collection and optional shared snapshots

Use `processes workloads --limit 64 --format json` or `processes service-details
--limit 64 --format json` and pass the returned `next_after` value with `--after`
to continue. The corresponding desktop views provide First page and Next page.
`processes find-files QUERY --after-pid PID --limit 256 --format json` continues a
bounded descriptor search. Native service rate accounting has its own
`--accounting-after` and `--accounting-limit` controls.

`processes performance --shared`, `processes list --shared` and `processes tui
--shared` optionally reuse fresh, private personal-monitor snapshots. Process
publication requires explicit `--share-processes` on the personal monitor.
Without a compatible cache, these clients collect live data. The system service
never publishes process inventories for other users. See the [collection guide](docs/scalable-collection-qualification.md)
for target settings, security boundaries and remaining limits.


### Workload and runtime management completion

The Workloads page provides a sortable, virtualized resource table for the current
cgroup page. Services link to observed control groups. Runtime queries remain opt-in.

```sh
processes tui --vendor
processes tui --user
processes inspect PID --start-time-ticks TICKS --section limits
processes nice PID TICKS VALUE --yes
processes affinity PID TICKS CPU-LIST --yes
processes diagnostic report --format json
processes diagnostic sample --pid PID --start-time-ticks TICKS
processes diagnostic dump-list
```

Press `i` for details and `m` to stage an action; Enter stages and `y` confirms.
See [management qualification](docs/management-completion-qualification.md),
[runtime administration](docs/server-runtime-administration.md) and
[terminal management](docs/server-terminal-management.md) for limitations and usage.


### Accounting reliability

`processes exit-accounting --retain --yes` incrementally imports readable Linux
v3 accounting records into a private, separate exit-history database. Query it
with `processes exit-accounting --retained --format json`. Optional recurring
collection: `systemctl --user enable --now majoris-processes-exit-history.timer`.
This requires an independently configured, readable kernel accounting file; it
does not enable accounting or elevate privileges. See the [qualification report](docs/accounting-reliability-qualification.md)
for supported rotation, retention and loss semantics. The latest metrics cache
retains each series for up to one hour with independent timestamps and staleness
indicators. Health checks evaluate visible device and service states before
history pagination. App History applies its process budget to eligible UIDs.


### Large-server collection and runtime monitoring

Connections, namespaces, runtime objects, and proportional memory support bounded
live continuation. Pass the returned `next_after` value as `--after` with the
same filters. Live inventories can change between requests.

```sh
processes connections --all-namespaces --limit 128 --format json
processes namespaces --limit 32 --format json
processes containers --vendor --runtime docker --limit 32 --format json
processes proportional-memory --pss-uid 1000 --group-by service --scan-limit 128 --format json
processes proportional-memory --cgroup /system.slice --group-by workload --format json
```

PSS pages report partial observed totals, not complete host totals. Application
PSS groups identify systemd application scopes, not desktop application IDs.
Use the personal Health Rules editor or administrator history configuration to
opt in to `collection.runtime_history`, select `runtime_adapter`, and set
`runtime_limit` (1–8). Runtime history is separate from generic cgroup history.
The history view can search `runtime:`. Namespace network measurements are
explicitly nonexclusive; do not sum them across containers.

The desktop Performance preference **Reuse personal monitor performance
snapshots** is disabled by default. Enable it only when the same-user personal
monitor is running. The desktop reads validated cached observations up to 45
seconds old and falls back to live collection. Process management, raw rate
baselines, and live alerts remain independent. See
[large-server qualification](docs/large-server-qualification.md).


### Interface and feature consistency

The Workloads page displays an expandable tree of observed cgroups on the current
page. Sort choices order siblings; absent ancestors are not synthesized as
management targets. System History can compare up to four returned series with
matching source units and resolutions. Exact single-series queries remain available.
Personal Health Rules supports staged add, edit and remove operations using typed
fields; the shared validator checks the complete configuration before confirmed
atomic saving. Advanced JSON editing remains available.

The process menu includes normal, batch and idle scheduling policy selection.
Terminal process properties support every public read-only inspection section:
press `i`, then `[` or `]` to change section. Tab also reaches System History,
Availability, Completed Processes, Retained Exits, Proportional Memory and Hardware
Counters. Select retained history scope, period and resolution at startup:

```sh
processes tui --history-scope personal --history-hours 168 --history-resolution 900
processes hardware-counters --perf-pid PID --perf-start-ticks TICKS --format json
processes hardware-counters --perf-cpu 0
processes hardware-counters --perf-cgroup /system.slice/example.service
```

The optional perf provider uses a one-second fixed-event sample and never elevates
privileges. Exact process and cgroup identities are revalidated after sampling.
Derived IPC and cache-miss percentages require unique, fully running event pairs
with a nonzero denominator. See [interface consistency qualification](docs/interface-consistency-qualification.md)
for implementation coverage and remaining target-environment checks.


### Final interface closure (0.28.0)

Advanced System includes **Retained Completed Processes** (read-only, using the
existing opt-in exit history database) and **Latest Retained Measurements**
(with per-series age and staleness). In System History, select a row and use
**Add selected series**. Search for other resources, add up to four distinct
same-unit series, then use **Plot comparison**. Each series is fetched by its
exact resource, metric, identity and unit from the selected history scope and
resolution. **All series** returns to the searchable inventory without losing
the staged identities. Switching scope or provider clears the selection.

In the terminal, use `t` in Proportional Memory or Hardware Counters to edit a
read-only target. Enter applies it; Ctrl+U clears the draft; Escape cancels.
PSS accepts `uid 1000 group service cgroup /system.slice limit 128` (combine
only the desired pairs) or `all`. Use `n`/`f` for the next/first PSS page.
Hardware counters accept `host`, `pid PID TICKS`, `cpu INDEX`, or
`cgroup PATH`. The same backend permissions and lifetime checks apply.
Latest Measurements shows retained freshness; the header distinguishes actual
snapshot age from time since a response. See the [history guide](docs/server-history.md)
for exact workload health rules and opt-in periodic PSS history.


### Headless administration (0.31.0)

Use `users --format json` and `startup --format json` to obtain exact target
and identity fields. Empty identities are not actionable. Explicitly confirmed
operations reuse the native logind and startup clients; they never launch an
entry's command line or request automatic authorization.

```sh
processes users --format json
processes session-control session:ID IDENTITY lock --yes
processes resource-limit PID START_TICKS nofile 1024 --yes
processes startup --format json
processes startup-control disable --target example.desktop --identity IDENTITY --yes
processes startup-control add --name Example --command-line /usr/bin/true --yes
processes app-history --days 30 --format json
processes app-history-control retention --days 90 --yes
processes health-config --format json
processes health-config-save ./alerts.json --yes
processes runtime-control NAMESPACE/TASK IDENTITY stop --runtime containerd --yes
```

History periods are 1, 7, 30, 90 or 0 (all retained). Collection enable/disable,
reset and retention changes require confirmation. History is personal, with
sampled usage and estimated energy labeled; socket payload and application-unit
IP remain distinct. The health save command reads a complete personal JSON
configuration (64 KiB maximum); `-` explicitly selects standard input. The
existing `health-config` JSON envelope contains the configuration JSON string
in `rows[0].value`. Preserve unrelated rules and settings when editing that
file. System-scope configuration remains administrator-managed.

The terminal now has 19 views. Use `m` on selected login rows, processes,
workloads, startup entries or personal health settings, Enter to stage, and `y`
to confirm. Resource limit syntax is `limit nofile 1024`; persistent workload
syntax is `set-persistent CPUWeight 100`. Startup rows support enable, disable,
remove and `edit "Name" "/usr/bin/true"` as applicable. Use `t` in App History
for `days 30`. Personal Health Rules accepts `save /absolute/path/to/alerts.json`
(the selected file is read on confirmation). Use the CLI to create startup
entries or change history collection/retention. Containerd stop requests only
SIGTERM for a verified running task, without deletion or forced fallback.


### Consumer and server accounting (0.32.0)

The App History page provides **Application unit history**, also available in the
terminal and via `processes app-history --unit-accounting --days 30 --format json`.
Same-invocation systemd CPU, I/O and IP counter deltas can include children that
exit between process samples. Unit counters overlap sampled application usage and
must never be added to it. Missing counters and unresolved owners remain explicit.

Startup candidates without launch markers require a unique effective XDG startup
entry with an exact literal executable and argument match during a recent local
login. Their inferred provenance is labeled; neither launch cause nor readiness
is proven. No command lines or environment contents are retained for this matching.

`processes proportional-memory --group-by desktop-application` matches installed
desktop IDs to canonical app scopes, or current-user GLib launcher metadata with
same-UID credential checks. Unmatched processes have an explicit unattributed group.
Other users' personal desktop files and environment are not inspected. This is
observed identity evidence, not an exhaustive desktop-application registry.

System History offers separate estimated time-weighted history at 60, 900 and
3600-second tiers, for consecutive matching gauge observations only. Existing
sample-weighted data is unchanged. For example:

```sh
processes system-history --time-weighted --resolution 60 --format json
processes tui --history-time-weighted --history-resolution 60
```

Weighted rows report covered seconds and use a previous-value hold between
observations; gaps, resets of clock continuity and incompatible lifetimes do not
contribute. Earlier retained samples are not retrospectively converted.

Optional periodic providers are configured using the existing validated health
configuration. The following is a collection fragment to merge into the existing
configuration (retain the existing rules and retention settings):

```json
{
  "collection": {
    "pss_history_uids": [1000, 1001],
    "pss_history_interval": 300,
    "pss_history_scan_limit": 1024,
    "perf_history": true,
    "perf_history_interval": 300,
    "workload_ip_history_paths": ["/system.slice/example.service"],
    "workload_ip_history_interval": 60
  }
}
```

PSS samples one configured UID per due cycle (maximum 16; the legacy single UID
setting remains accepted but is mutually exclusive with the list). Workload IP
history samples one exact unit per due cycle (maximum 16) and retains separate
IP totals and rates for matching cgroup and invocation identities. Hardware history
retains independent one-second host samples, coverage and supported ratios, not
continuous accumulated event totals. These options never enable kernel or systemd
accounting, change permissions or elevate privilege. See the
[accounting qualification](docs/consumer-server-accounting-qualification.md).


### Large-server and specialist compute (0.33.0)

Enable `Reuse personal monitor process snapshots` in Preferences to reuse a
validated, private process cache in Processes (all grouping modes) and Details.
Start the personal monitor with `--history-scope personal --share-processes`.
The 0.35.0 private presentation projection contains application identity,
scheduling, memory, I/O and deduplicated graphics/scope observations. The GTK
reader consumes one frozen generation in pages of up to 256 rows and 4 MiB,
with a 64 MiB aggregate transport budget, a 20,000-row desktop cap and a
45-second maximum age. The displayed source/validated counts and partial
aggregate indicators distinguish omitted lifetimes from measured zero.
Older private projections or invalid/stale page sequences fall back to live
collection. Cached observations are read-only: choose **Refresh live for actions**,
review the refreshed targets and repeat the action. **Resume shared observations**
returns to optional shared polling. Command arguments, environment values and
compositor observations are deliberately live-only; cached rates never become
live counter baselines.

```sh
processes list --shared-only --limit 128 --format json
processes list --shared-only --limit 128 --after-pid PID --snapshot-stamp STAMP --format json
processes numa --numa-pid PID --numa-start-ticks TICKS
processes accelerators --vendor
```

Use `next_after_pid` and `snapshot_stamp` from a successful list query. A new
cache generation rejects an old stamp rather than mixing inventories. A live
paged list does not guarantee a frozen inventory. The collector still performs
its normal bounded scan; pagination reduces output volume, not scan cost.

For existing permitted workloads, `workload-control PATH IDENTITY set --property
AllowedMemoryNodes --value 0-1 --yes` verifies the parent's effective node mask
before requesting the systemd setting and reports the observed effective mask
when available. The command must be entered on one shell line. Process NUMA
observations expose mapping policies and mapped pages, not unique memory.
Arbitrary remote process memory-policy changes and page migration are excluded.

Specialist scheduling accepts `rt-fifo:1` through `rt-fifo:10`, `rt-rr:1`
through `rt-rr:10`, or `rt-normal` in the existing confirmed `scheduler` command
and terminal editor. Promotion requires a non-root caller, matching task UID
fields, a finite hard RLIMIT_RTTIME no greater than one second, and existing
kernel permission. Reset-on-fork is requested. PID 1 and the caller are refused;
no escalation or automatic limit changes occur. Even low-priority real-time
scheduling can disrupt work. Thread changes are non-atomic and the CPU burst
limit is not a wall-clock deadline. Use only on controlled workloads and qualify
on the target kernel first. Deadline scheduling remains unsupported.

Optional NVIDIA queries retain explicitly reported per-link cumulative error and
payload-byte counters, not bandwidth rates. Intel VPU telemetry reads documented
optional driver fields for busy time, resident buffers and hardware frequencies.
Unsupported fields are omitted. See [specialist qualification](docs/specialist-compute-qualification.md).


### Accounting and monitoring correctness (0.34.0)

System History and latest measurements now expose `measurement_kind` in JSON
reports. The shared catalog distinguishes gauges, rates, cumulative counters,
interval counters, isolated interval samples, and unknown measurements. Weighted
history integrates only recognized gauges and rates in the established supported
units; unknown metrics and previously misclassified counter buckets are excluded
from weighted queries. Ordinary sample history and existing database schemas are
unchanged. Rates are still previous-value-hold estimates, not reconstructed exact
interval totals.

Exact sustained workload health checks prioritize impending observation deadlines
for pending and active incidents while reserving a circular discovery slot within
the existing four-target budget. The continuity window is unchanged. When the
estimated schedule or actual observations cannot meet that window, the collector
reports the coverage problem. Missing observations do not establish recovery or
continuous threshold violation. See [system history](docs/server-history.md) and
[qualification](docs/monitoring-correctness-qualification.md).

### Shared collection and enterprise scalability (0.35.0)

See [shared collection qualification](docs/enterprise-snapshots-qualification.md)
for the private projection, page-generation contract, live action boundary,
source benchmark results and outstanding native qualification.


### Specialist compute and administration closure (0.36.0)

GTK displays named scheduling policies and offers explicitly confirmed normal
restoration using the existing ownership-checked scheduler route. Real-time
promotion remains restricted to the confirmed headless command. Thread reports
append observed policy and priority to the existing lifetime fields. The NUMA
observation accepts exact PID and start ticks in GTK, CLI and terminal, reports
mapping coverage, and rejects changing effective masks. Workload control reports
requested and effective memory nodes separately. Two new terminal views expose
NUMA and Accelerator Health; `processes tui --vendor` opts into NVIDIA queries.

NVLink paired data payload rates require stable active link evidence, GPU UUID,
local PCI identity, driver version, remote PCI address and remote port. Missing
or inconsistent evidence and counter regression suppress rates; nominal bandwidth
is not measured throughput. Optional accelerator history retains numeric,
identity-validated Intel VPU measurements and NVLink payload observations using
the existing history database, with separate counter/rate semantics. AMD XDNA
firmware and device metadata are read when the bound driver exposes them; no
unsupported device utilization is inferred. See the
[qualification report](docs/specialist-closure-qualification.md).

### Accelerator accounting reliability (0.37.0)

NVLink throughput requires both valid transmit and receive counters at both
observations of a stable active link. Repeated fields are ambiguous even when
one value is malformed. Incomplete directions, missing active endpoints and
counter resets produce coverage warnings rather than partial rate pairs.
Available raw counters remain visible. Error counters are retained only with
verified endpoint identities; the vendor-health and optional accelerator
history collectors use the same boot-qualified series. See the
[qualification report](docs/accelerator-reliability-qualification.md).

### Extended specialist accounting (0.38.0)

Optional XDNA client allocation and busy-time observations, QAIC channel states
and Gaudi clock observations are available through the existing Accelerators
provider. Visible client sums are not device-wide memory totals or utilization.
Periodic hardware-counter history can rotate up to sixteen explicit host,
CPU, process-lifetime and cgroup targets, using the same fixed read-only perf
backend. See [specialist accounting qualification](docs/extended-specialist-accounting-qualification.md)
and [server history](docs/server-history.md) for configuration and limitations.

### Final reliability and release closure (0.39.0)

App History, personal System History and retained exit accounting validate the
same private application-owned storage directory. Existing unsafe permissions,
foreign ownership or symbolic links at that boundary are rejected without
repairing or redirecting existing storage. Cgroup hardware counters require an
explicit matching scope in the CSV output. Unsupported or ambiguous output is
reported as unavailable. See the [final reliability qualification](docs/final-reliability-qualification.md)
for executed checks and outstanding target-system qualification.
