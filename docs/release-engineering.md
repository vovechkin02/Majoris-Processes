# Release engineering

## Build and package gates

Target Debian 13 with GNOME 48. The intended version is 0.12.1. This is an
integrated Debian native source package (`3.0 (native)`), so its Debian version
matches Meson rather than adding a Debian revision suffix. The `debian/control`
maintainer contact is provisional and must be replaced by the owner before a
public release. The copyright file records the absent license; it is not a license
grant. Local build and testing do not establish redistribution rights.

```sh
sudo apt install build-essential dpkg-dev debhelper meson ninja-build valac \
  libglib2.0-dev libgtk-4-dev libadwaita-1-dev python3 desktop-file-utils \
  gtk-update-icon-cache xvfb xauth dbus-daemon nodejs fakeroot lintian
python3 -B tools/qualify_release.py build-qualification
# Clean working tree with no previous package output or stale build directory:
dpkg-buildpackage -us -uc -b
python3 -B tools/check_package.py --deb ../majoris-processes_0.12.1_amd64.deb
lintian ../majoris-processes_0.12.1_amd64.changes
```

The qualification command builds the application, verifies all 24 exact Meson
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
sudo apt install ../majoris-processes_0.12.1_amd64.deb
majoris-processes --version
python3 -B tools/check_package.py --root /
python3 -B tests/integration/test_cli.py /usr/bin/majoris-processes 0.12.1
```

Run the application as an ordinary desktop user, open all nine pages, verify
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

The package provides an executable, private helpers, a manual page, schemas,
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
history on the target desktop. The new optimization is limited to the measured
Python accounting path. No unmeasured rewrite of Vala collection or GTK rendering
is included.

## ISO handoff

Use [the live-build staging instructions](../integration/live-build/README.md)
with a trusted, qualified binary package. Separate Desktop Shell, Files, Disks and
ISO builder repository changes require those repositories and target-system tests.
