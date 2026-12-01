# Stage 12 qualification — 0.12.0

This release candidate is based on 0.11.6. No public application IDs, schema keys,
process column identities, D-Bus interfaces, history schema or existing functional
features are intentionally changed. It adds Debian packaging, strict release
verification, local live-build staging and a measured history optimization.

## Executed evidence

The execution environment is Debian 13.3, x86-64, Python 3.13.5 and Node 22.16.0.

| Check | Result |
|---|---|
| History accounting and persistence | 11/11 passed |
| Resource accounting and migrations | 8/8 passed (one new snapshot-local cache regression) |
| Extended payload and vendor accounting | 4/4 passed |
| Base diagnostics | 7/7 passed |
| Advanced diagnostics | 11/11 passed |
| Native process and metadata tests | 8/8 passed |
| Native network address adapter | 1/1 passed |
| Native hardware adapter fixtures | 5/5 passed |
| Desktop graph and window model | 6/6 passed |
| Source contracts | 16/16 passed |
| Release and package fixtures | 4/4 passed |
| Total individual executable tests | 81/81 passed |
| Native C compilation | GCC, `-std=gnu11 -Wall -Wextra -Werror -O2`, passed |
| Declaration documentation checker | 1685/1685 supported declarations |
| GLib strict schema compilation dry-run | Passed |
| Python, JavaScript, XML and JSON syntax | Passed |
| Resource manifest paths | Passed; GResource binary compilation not run |
| Debian metadata and native source archive | `dpkg-source -b` and extraction passed; executable rules preserved |
| Synthetic Debian archive and ISO staging | Passed; fixtures contain no runnable application |
| Complete Meson and Vala/GTK build | Not run: Meson, valac and development libraries absent |
| Real Debian binary package, lintian, install/upgrade/remove | Not run: required toolchain absent |
| Live systemd, GNOME Shell, debugger, BPF and hardware qualification | Not run |
| Actual Majoris ISO build and boot | Not run: builder repository and binary package unavailable |

The Debian native source package assembled into a `.dsc` and `.tar.xz` and
extracted successfully in an isolated directory. This verifies source-package
construction, not binary package construction.

The strict release runner was invoked and failed at its missing-Meson preflight,
as intended. `dpkg-checkbuilddeps` reports missing debhelper-compat, Meson, valac,
GLib/GTK/libadwaita development libraries, desktop-file-utils and the Debian nodejs
package (Node itself is available from a separate installation). Debian package
server DNS resolution failed. The four new release tests check the synthetic
payload, restrictive policy and unit contract, exact test gate behavior (including
skips and missing registrations), and local staging integrity. A fixture result
is not evidence of a successful production Meson or binary package build.

## Performance

Same-host synthetic fixture: 4,096 processes, 32 shared app scopes, 9 rounds per
invocation, no actual device I/O. Before and after each ran twice. Every timed
result matched its invocation's reference result and the expected CPU, disk and
network totals. Existing GPU and shared-scope tests also passed.

| Run | Median ms | Minimum ms | Maximum ms | Peak traced bytes |
|---|---:|---:|---:|---:|
| Baseline 1 | 27.705 | 24.852 | 29.255 | 1,023,296 |
| Baseline 2 | 24.507 | 23.230 | 30.837 | 1,023,296 |
| Optimized 1 | 7.746 | 7.557 | 8.556 | 1,023,296 |
| Optimized 2 | 8.078 | 7.632 | 8.387 | 1,023,296 |

The measured aggregation path improved by roughly threefold on this fixture.
Peak traced allocations did not change. This does not establish a whole-app
speedup or reduced idle memory. GTK rendering and live collector overhead
remain unmeasured. The benchmark is reproducible, but timing is informational
rather than a hardware-independent acceptance threshold.

## Standards and test review

- Existing 23 Meson test registrations are retained; one Debian release contract
  is added (24 mandatory registrations for release). No existing tests were removed,
  renamed, weakened or counted as passing simply because they were skipped.
- Native/Python/JavaScript tests were rerun without Meson. New release and benchmark
  tools use Python standard-library facilities, documented declarations, explicit
  error boundaries and temporary fixtures. No new runtime dependency or privilege
  is introduced by the optimization.
- Existing public identifiers and configuration remain stable. The GoF/source
  architecture review and limitations are documented in `architecture.md`.
- The documentation checker is conservative and does not prove exhaustive
  documentation semantics or all coding conventions. Existing Vala and GTK
  implementation, long source lines and runtime ownership require further
  qualification. No unsupported repository-wide rewrite is claimed.

## Release blockers

The owner must confirm copyright ownership, distribution license and maintainer
contact. `debian/copyright` and the provisional local maintainer are explicitly
not a public release decision. The actual Majoris ISO builder, Desktop Shell,
Files and Disks repositories were not provided; only the Processes-side integration
and ISO handoff are included. Complete the target-environment matrix in
[release engineering](release-engineering.md), including the exact Meson gate,
real package build and installed validation, before releasing this candidate.
