# Processes

Majoris Processes is the native task manager and system resource monitor being developed for Majoris OS.

**Version:** 0.12.1 — supplemental feature-completion release candidate.
**Target:** Debian 13 (Trixie), GNOME, GTK4/libadwaita.
**Status:** All development stages have source implementations. This release extends hardware inventory, startup observations and interface management. See the [0.12.1 qualification report](docs/feature-completion-qualification.md) for current evidence and remaining limitations. Full Vala/GTK build, real binary package and ISO qualification remain pending.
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

- Application groups, system/background categories, process tree and flat list.
- Search by process name, PID, UID, user, desktop application ID, Debian package,
  executable or command.
- Current-user, active-process and selected-process filters; sortable sibling rows;
  resizable, reorderable and configurable columns; multiple selection.
- CPU utilization normalized across the host, resident memory, storage I/O rate,
  status, nice value, affinity and executable metadata. Unknown and partial metrics
  are labeled instead of displayed as zero. CPU and memory headers show host totals; disk, network and GPU headers show the busiest observed device/interface.
- Confirmed terminate, force-stop, suspend, resume and observed process-tree actions
  using Linux pidfds. Optional Polkit authorization is limited to those signals.
- Observed thread-group priority, affinity and idle scheduling control, subject to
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
structured tables. Thread CPU rates require two observations of the same lifetime; the visible Threads section refreshes automatically.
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

Users lists logind users and their local, remote, graphical and terminal sessions,
with expandable process rows, visible-process resource accounting, session properties,
and confirmed lock, activate, terminate and sign-out requests.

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
Vala (Debian 13's 0.56 series), GLib/GObject/GIO 2.80+, GTK 4.14+, libadwaita 1.5+,
GResource/GSettings build tools and Python 3. The optional history user service
requires the Python 3 standard-library SQLite module and systemd user manager at
runtime. No GNOME platform upgrade is required.

On Debian 13, install the development prerequisites:

```sh
sudo apt install build-essential meson ninja-build valac libglib2.0-dev \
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
python3 -B tools/qualify_release.py build-qualification
dpkg-buildpackage -us -uc -b
```

See [release engineering](docs/release-engineering.md) for Debian dependencies,
package checks, installation and target-system qualification. The
[live-build staging adapter](integration/live-build/README.md) accepts a verified
local package. No compiled `.deb` or ISO is included in this source release.

## Quick start and usage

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

### Optional socket payload provider

This provider is not launched by Processes and is not enabled automatically.
A system administrator may install the distribution BCC Python package (`python3-bpfcc`)
and compatible running-kernel headers, then explicitly run the installed collector
for a chosen non-root UID. For an installation under `/usr`:

```sh
sudo /usr/bin/python3 -I /usr/libexec/majoris-processes-accounting/socket_collector.py 1000
```

Replace `1000` with the intended local UID; stop with Ctrl+C. Do not run an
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
| `src/core/` | GTK-independent process management, resource sampling, systemd/logind adapters, XDG autostart and bounded history |
| `native/` | Focused Linux syscall bridge, signal helper, local address and NVML adapters |
| `src/gtk/` | Navigation, preferences, process browser, performance dashboard, service, session, startup, history and desktop monitoring |
| `integration/gnome-shell/` | Optional shell extension and reusable resource graph |
| `src/diagnostics/` | Unprivileged bounded diagnostic command |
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
