# Release engineering

## Build and package gates

Target Debian 13 with GNOME 48 or the headless profile. The intended version is 0.38.0. This is an
integrated Debian native source package (`3.0 (native)`), so its Debian version
matches Meson rather than adding a Debian revision suffix. The `debian/control`
maintainer contact is provisional and must be replaced by the owner before a
public release. The copyright file records the absent license; it is not a license
grant. Local build and testing do not establish redistribution rights.

```sh
sudo apt install build-essential dpkg-dev debhelper meson ninja-build valac \
  libglib2.0-dev libjson-glib-dev libgtk-4-dev libadwaita-1-dev python3 desktop-file-utils \
  gtk-update-icon-cache xvfb xauth dbus-daemon nodejs fakeroot lintian
python3 -B tools/qualify_release.py build-qualification
# Clean working tree with no previous package output or stale build directory:
dpkg-buildpackage -us -uc -b
python3 -B tools/check_package.py --deb ../majoris-processes_0.38.0_amd64.deb
lintian ../majoris-processes_0.38.0_amd64.changes
```

The qualification command builds the application, verifies all mandatory Meson
registration names and actual results, stages the installation in a temporary
`DESTDIR`, checks the required payload and runs the staged CLI. A missing tool,
skipped test, stale build directory, failed test or missing installed artifact
fails the gate. The Debian build's normal test step also checks the exact test
inventory and results; `DEB_BUILD_OPTIONS=nocheck` is permitted for development
only, not qualification. Meson supports additional platforms for development,
but Debian packaging tests require dpkg and Node.js. Do not claim complete
qualification based on the synthetic package tests or on a source-only archive.

For an installed smoke test in a disposable Debian 13 GNOME VM, after confirming
the package was built from trusted source and checking its metadata:

```sh
sudo apt install ../majoris-processes-core_0.38.0_amd64.deb \
    ../majoris-processes_0.38.0_amd64.deb
majoris-processes --version
python3 -B tools/check_package.py --root / --package majoris-processes-core \
    --package majoris-processes
python3 -B tests/integration/test_cli.py /usr/bin/majoris-processes 0.38.0
```

Run the application as an ordinary desktop user, open all eleven pages, verify
single-instance routing and test process actions against disposable child processes.
Check schema triggers, icon/desktop metadata and session-bus activation. Confirm the
history unit is not globally enabled, the shell extension is not automatically
enabled, and background monitoring and notifications default to off. Enable history
only in the test session, verify persisted observations, then disable it. Verify
upgrade from an earlier locally installed version, database compatibility, removal
and purge while retaining the user's private data. Before removing/upgrading, close
Processes and disable the history unit in each test user's session; see
`debian/README.Debian`. No package installation should elevate the GUI or set the
signal helper setuid. Use the target authorization agent to verify the Polkit flow.

The package set provides an executable, private helpers, manual pages, schemas,
desktop metadata, a user service, optional extension and policy. Debhelper 13's
user-unit processing is explicitly invoked with `--no-enable`, preserving opt-in
behavior. The Debian build and its generated maintainer scripts must be inspected
on the target system before approval. Reference: Debian debhelper 13.24.2
<https://sources.debian.org/src/debhelper/13.24.2/dh_installsystemduser>.

## Platform qualification matrix

| Area | Required evidence |
|---|---|
| Vala/GTK | Clean native build and exact test inventory, all tests passed |
| Desktop | Xvfb and real GNOME 48 session; actual window activation, restart, responsiveness and shortcut tests |
| Services/Users | Real systemd user/system manager, logind, Polkit job results and cancellation |
| GPU/NPU | Intel i915/Xe, AMD and NVIDIA on supported drivers; missing metrics on unsupported devices |
| Network | Optional BCC collector attach/detach and measured TCP/UDP fixture traffic; namespace and UID isolation |
| Diagnostics | GDB/coredumpctl with permitted disposable processes and bounded core-file validation |
| Installation | Binary package build, lintian review, install/upgrade/remove/purge and generated maintainer script inspection |
| ISO | Real builder integration, BIOS/UEFI boot, installed-system launch and desktop host integration |
| Distribution | Owner-confirmed copyright, license and maintainer identity |

## Performance evidence

Run `python3 -B tests/benchmarks/history_accounting.py` (default 4,096 synthetic
processes and 32 application scopes). The benchmark checks aggregate totals and
repeatability, measures median/minimum/maximum aggregation time and separately
records peak Python traced allocation. It does not measure live `/proc` I/O,
GTK rendering, actual kernel telemetry, total application memory or startup time.
No machine-specific timing threshold is used as an ordinary test gate.

For runtime qualification, measure large process lists, per-core preview graphs,
repeated page transitions, idle/background resource use, cancellation and bounded
history on the target desktop. Priority 7 adds a measured CLI presentation optimization and source-level Vala flat-model reconciliation. Native timing and memory evidence must still be collected on the target.

## ISO handoff

Use [the live-build staging instructions](../integration/live-build/README.md)
with a trusted, qualified binary package. Separate Desktop Shell, Files, Disks and
ISO builder repository changes require those repositories and target-system tests.

## Headless and split-package qualification

Use `python3 -B tools/qualify_release.py build-server-qualification --headless` to
verify 47 exact registrations without building the two GTK integration tests.
Build the headless packages with `dpkg-buildpackage -us -uc -b
-Ppkg.majoris-processes.headless` (as one shell command). Validate each `.deb` with
`tools/check_package.py --deb`; stage the core and desktop packages together for
a consumer ISO, or core and CLI for a headless installation. Install the optional
monitor/accounting packages only when needed. `--root / --package NAME` may be
repeated to validate the actual selected installed package set.

Verify upgrades from the monolithic desktop package, dependency resolution and
file ownership, no GTK dependencies for headless packages, no automatic monitor
activation, and a live private snapshot on a booted systemd host. See
[server foundation](server-foundation.md) for the architecture and commands.

### Priority 7 installation and scale gates

Use separate clean Debian 13 VMs (one without a desktop and one with GNOME 48).
Run both release profiles with distinct build directories. After validating each
actual binary package, install the expected package set in the disposable VM and
run `python3 -B tools/qualify_installation.py --headless` (headless) or omit the
flag (desktop). The complete matrix installs all profile packages, even optional
monitoring/accounting packages, but does not enable them. Run as a non-root user.
The gate checks exact installed versions, payloads, direct ELF dependencies, and
real installed display-free process, memory and workload observations. It does
not install, remove, enable units, or modify other processes. Check package
installation, upgrades and removal separately in the disposable VM.

Run `python3 -B tests/benchmarks/process_inventory.py` for the actual CLI
selection/sort path, and compile the optional native benchmark with
`meson compile -C build-server-qualification test-process-model-benchmark`, then
run `build-server-qualification/tests/test-process-model-benchmark`. Record RSS,
CPU use, time to first observation, collection coverage and UI responsiveness on
real desktop/server profiles separately. No timing threshold is assumed across
machines. See [Priority 7 qualification](server-priority-7-qualification.md).

## 0.38.0 production qualification sequence

Freeze features; fix only verified release blockers. Preserve evidence from clean
build directories. From an ordinary user on Debian 13:

```sh
python3 -B tools/qualify_source.py /tmp/processes-source-evidence
python3 -B tools/qualify_release.py build-desktop-qualification
python3 -B tools/qualify_release.py build-headless-qualification --headless
```

The source gate writes a separate JSON result and logs without installing the
application. A source PASS is not a production PASS. The native gate verifies
staged versions and helper observations; because the installed CLI uses absolute
paths, installed CLI routing is checked separately on a disposable installed
system. Use fresh source trees for the binary package builds, one desktop and
one headless. Check all produced `.deb` files (including the optional packages)
using `tools/check_package.py --deb`, inspect generated maintainer scripts, run
lintian on each `.changes`, then test normal install and previous-version upgrade
in disposable VMs. Preserve private user data and verify no optional service is
automatically activated. Direct activation screening is not a full shell audit.

After explicit administrator opt-in to the optional BCC service in a disposable
Debian 13 VM, run as each of two separate ordinary test users:

```sh
python3 -B tests/extended/qualify_socket_accounting.py --installed
```

Verify each user's own private snapshot, that cross-UID access is denied, correct
counter isolation with simultaneous loopback traffic, generation invalidation
on collector restart, no publication on failed attachment, behavior under
credential transitions and map pressure, and cleanup on service stop. Record
verifier diagnostics and CPU/RSS overhead under measured workload. The loopback
harness does not enable the collector, change privileges, or inspect another
UID's counters. Disable and stop the optional collector after testing. Never run
this qualification against an unapproved production host. Confirm the actual
systemd restrictions and executable configuration on the installed unit.

For real installed collection timings, run as an ordinary user:

```sh
python3 -B tests/benchmarks/live_collection.py --installed --rounds 5
```

Repeat under representative process/socket/cgroup inventories and record coverage,
continuation, collector latency, CPU/RSS and cancellation. Run the native model
benchmark and GNOME session interaction checks separately. Retain source-only,
synthetic, sandbox, installed, and large-server evidence as distinct categories.
The current source-only results are in
[accelerator accounting reliability qualification](accelerator-reliability-qualification.md).
The [0.29.0 production qualification](production-qualification.md) remains historical.

Create source exports from a trusted, stable checkout after running the source
qualification gate. The two required executable sources must retain mode 0755.
The exporter excludes Python bytecode, cache directories, Git metadata and root
build directories; it preserves regular-file Unix modes and checks ZIP integrity
and membership before publishing without replacing an existing archive.

```sh
chmod 755 debian/rules src/system/system_main.py
python3 -B tools/archive_source.py ../Majoris-Processes-0.38.0-ExtendedSpecialistAccounting.zip
```

Extract the archive with a Unix-mode-aware ZIP utility and rerun the source
qualification gate. A Windows ZIP export may strip executable mode metadata;
restore modes in the checkout and use the release exporter instead. Do not
include generated caches or native build output in a source release.
