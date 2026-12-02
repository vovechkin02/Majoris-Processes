# Server Priority 1 — Shared monitoring and headless operation

## Scope and compatibility

Version 0.13.0 builds on the owner-provided, Codex-corrected 0.12.1 checkout. It
retains the desktop interface, existing application identifiers, settings,
optional personal history, action protocols and diagnostic features. It does not
replace the existing user history collector with a privileged system daemon.
The existing consumer feature specification still applies.

This priority establishes a headless source and package architecture. Subsequent
server priorities add workload controls, system-wide connections, retained host
history and alerts, container and virtual-machine adapters, an interactive terminal
interface, and large-system qualification. No placeholders for these are advertised
as working commands.

## Build profiles and package ownership

On Debian 13, the headless build requires Meson 1.3+, Ninja, a C compiler, Vala
0.56+, GLib/GIO/GObject 2.80+, JSON-GLib 1.6+ and Python 3. The full test inventory
also uses Node.js, D-Bus and Debian packaging tools. There is no GTK or libadwaita
requirement when `desktop=false`.

```sh
sudo apt install build-essential meson ninja-build valac libglib2.0-dev \
    libjson-glib-dev python3 nodejs dbus-daemon dpkg-dev debhelper
meson setup build-headless --prefix=/usr --libexecdir=libexec -Ddesktop=false
meson compile -C build-headless
meson test -C build-headless --print-errorlogs
python3 -B tools/qualify_release.py build-headless-qualification --headless
```

Build the headless-only Debian packages using the source build profile:

```sh
dpkg-buildpackage -us -uc -b -Ppkg.majoris-processes.headless
```

The default Meson profile builds the desktop and the headless components together;
add the existing GTK4/libadwaita and GUI test dependencies for that profile. The
package names are:

| Binary package | Contents and role |
|---|---|
| `majoris-processes-core` | Shared-source Vala snapshot executable, action helper, existing diagnostic/history helpers and Polkit policy |
| `majoris-processes` | GTK executable, desktop resources, user history unit and optional shell extension; depends on core |
| `majoris-processes-cli` | `processes` command and manual; depends on core |
| `majoris-processes-monitor` | Optional systemd system unit; depends on CLI |
| `majoris-processes-accounting` | Optional existing BCC socket accounting source; no service is auto-started |

The core and desktop targets compile the same GTK-independent Vala source list.
They do not install an unstable shared-library ABI. `Breaks/Replaces` handles files
moved out of older monolithic desktop packages. Personal settings and database paths
are unchanged. The GUI does not need the CLI or monitor package at runtime.

## Usage

Install the built core and CLI packages together on a headless host. The optional
system unit is a separate package. No display, session bus, GNOME Shell, GTK or
libadwaita is needed for local process and host performance queries.

```sh
processes --version
processes list --search nginx --format json
processes list --uid 0 --format csv
processes top --count 5 --interval 5 --limit 20
processes performance cpu --format json
processes performance memory
processes performance network --format csv
processes services --format json
processes services --user
processes users
processes inspect 1234 --section limits
```

`list` and `top` expose visible processes under the caller's credentials, with
host-normalized CPU utilization. The collector takes two observations to calculate
rates; process inventory may be partial where procfs is restricted. `services`
uses the system manager by default; `--user` requires an existing user bus.
`users` currently lists logind users and sessions, not all service accounts.
`inspect` validates the observed process lifetime and does not offer environment
inspection. Systemd mutations remain in the existing desktop application until
the server service-management priority.

For process actions, first obtain the PID and exact `start_time_ticks` from
`processes list --format json`. Then explicitly pass both values and `--yes`:

```sh
processes signal 1234 START_TICKS terminate --yes
```

The allowed actions are terminate, force, suspend and resume. Replace the example
PID and start ticks with the actual intended process lifetime. The kernel and the
existing pidfd/native helper enforce permissions and lifetime validation; there is
no automatic elevation or arbitrary command execution. A successful signal means
the kernel accepted the signal, not that the target has already exited.

The version-1 JSON envelope contains `schema_version`, `kind`, `monotonic_us`,
`observed_realtime_us`, `warning` and `rows`. Unknown measurements are null;
process start ticks are strings to avoid loss of 64-bit precision. Performance
rows carry resource identity, title, description, metric, unit and graph maximum.
Process lists deliberately omit command-line arguments and environment values.
CSV protects spreadsheet text fields against formula interpretation, and terminal
rendering escapes control characters. JSON retains the complete protocol rows.

## Optional system snapshot service

An administrator may explicitly install and enable the monitor:

```sh
sudo systemctl enable --now majoris-processes-system-monitor.service
sudo processes cached --format json
sudo systemctl disable --now majoris-processes-system-monitor.service
```

The unit is not enabled or started by package installation. A dynamic, unprivileged
systemd identity samples host performance every 30 seconds. The service publishes
a single private JSON snapshot under `/run/majoris-processes-system/`, replacing
it atomically. Since 0.16.0 the opt-in service also retains private host, service
and workload observations; see [system history](server-history.md). It does not collect
other users' process records, listen on a network socket, accept management requests or acquire privileges.
Cached access is restricted by the service directory's 0700 and file's 0600 modes;
ordinary users can collect their own live snapshot without the service. Cached data
is rejected if stale, malformed, unsafe or from a future monotonic timestamp.

The unit has an empty capability bounding set, no ambient capabilities,
`NoNewPrivileges`, protected kernel and system paths, private temporary files,
and explicit CPU, memory and task limits. Optional hardware telemetry can remain
unavailable under those credentials. The initial service performs a fresh pair of
observations each cycle, so its rates describe that observation interval, not the
entire period between published snapshots. Retained time-series history is now implemented. A long-lived cross-process collector/IPC
and finer access policy remain part of the scalability priority.

## Architecture and standards review

`SnapshotCoordinator` owns one `ProcfsReader` and one `PerformanceReader` per
application or CLI backend instance. The process list, Details and Users share
its completed process observations. Performance, compact monitoring and desktop
header summaries use the same coordinator; a lightweight consumer can reuse a
fresh full observation without forcing an expensive full hardware scan. Separate
full/lightweight baselines preserve compatible counter semantics.

Worker calls are serialized independently per resource family using cancellable
lock acquisition. Completed observations are reused for 250 ms, and rate baselines
older than 30 seconds are discarded. Only the collector mutates unpublished data;
consumers treat completed snapshots as immutable. The GTK page owns its original
cancellable/generation and publishes results on the main context. No global
Singleton, GTK dependency in the core, or speculative pattern hierarchy is added.
The coordinator is direct composition with a narrow collection facade; the existing
readers remain the Linux adapters. The CLI JSON encoder and Python presentation/
service lifecycle layer are separate from collection and process operations.

The Python layer uses the fixed installed Vala backend rather than implementing
another procfs parser. Its subprocess is isolated, deadline and output bounded,
and reaped on cancellation. The CLI and service do not require a privileged
broker. Further cross-process sharing and persistent history will require an
explicit, least-privilege IPC contract rather than arbitrary access to process data.

## Qualification

Run both full and headless `tools/qualify_release.py` profiles on Debian 13. The
full profile now requires 27 exact Meson registrations; the headless profile
requires 25, excluding only the two GTK application integration registrations.
The new tests exercise snapshot coordination, cancellation, native headless JSON
and disposable-child signals, Python presentation and service storage, and split
package staging. The native Vala tests require the target toolchain.

The owner reported that Codex compiled the previous checkout and applied fixes.
Those source changes were preserved; that earlier result is not evidence of a
successful build of 0.13.0. See `server-priority-1-qualification.md` for the checks
actually executed for this release. License and public distribution approval
remain owner decisions.
