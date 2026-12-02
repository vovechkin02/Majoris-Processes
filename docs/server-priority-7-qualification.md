# Server Priority 7 qualification — 0.19.0

## Changes

- Reuse exact lifetime-keyed flat process rows, update only bound cell widgets and
  splice the changed middle of the stable GTK list. Recycled PIDs receive new
  rows. Selection remains lifetime-based. Grouped models still rebuild.
- Memoize ancestor attribution, deduplicate package paths before lookup and
  bound the reader's UID-name cache. Report validated PID coverage and descriptor
  budget limits. No claims of complete visibility beyond kernel permissions.
- Leave idle time after expensive automatic desktop, terminal and host-monitor
  reads. Explicit desktop refresh remains available; terminal action confirmation
  and cancellation are preserved. Slow configured desktop refreshes can retain
  compatible rate baselines for up to 120 seconds.
- Avoid unnecessary empty-query string conversion and partition sort keys in
  one pass. Retain raw numeric ordering and missing-value semantics.
- Reject group/world-writable package payloads and explicit activation of any
  opt-in monitor in package scripts. Check direct ELF dependencies on the actual
  staged headless executables/library and add an installed-package smoke gate.

## Executed checks

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 108 passed |
| Native process and scheduling tests | 9 passed |
| Native network adapter | 1 passed |
| Native hardware ABI fixtures | 6 passed |
| JavaScript desktop integration | 6 passed |
| Debian package contract fixtures | 4 passed |
| Total executed tests | 134 passed |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Declaration documentation checker | 2146/2146 |
| Python/JSON/XML/SVG and JavaScript syntax checks | Passed |
| Debian source package assembly and extraction | Passed |

The package checks use synthetic binary package fixtures, not compiled packages.
The Python tests exercise the real CLI selection path with 50,000 synthetic rows,
missing values, exact UID filtering, adaptive delay, and mocked ELF dependency
checks. The terminal fixture still runs in a real pseudo-terminal. No live
administrative actions were performed except tests on disposable child processes.

## Performance evidence

Actual `select_rows` path on deterministic synthetic inventories, nine rounds,
median milliseconds; compared with the exact supplied 0.18.0 source. Results are
machine-specific and are not measures of procfs collection or GTK rendering.
Both implementations produced identical results for the tested queries.

| Processes | Baseline, unfiltered | Current, unfiltered | Speedup |
| ---: | ---: | ---: | ---: |
| 500 | 0.321 | 0.117 | 2.76x |
| 2,000 | 1.201 | 0.537 | 2.23x |
| 10,000 | 8.420 | 4.045 | 2.08x |
| 50,000 | 44.800 | 25.810 | 1.74x |

Filtered 50,000-row median: 3.148 ms before, 3.118 ms after. The separate
seven-round benchmark measured 4,171,576 bytes of transient traced Python
allocation for unfiltered 50,000-row sorting (excludes the fixture rows).
The native model benchmark is included but has not been compiled or run.

## Release and security review

The existing systemd and Polkit boundaries remain unchanged: no privileged GUI,
no new helper, no automatic service activation or network listener, and no
unvalidated PID action. Flat rows are retained only by lifetime identity;
GTK signals have bound-cell ownership and weak references. Package checks cover
unsafe file modes, exact payload paths and direct ELF links. Full transitive
linkage, generated maintainer scripts, runtime authorization and install/upgrade/
remove/purge require actual binary packages and disposable Debian test systems.
The distribution license and maintainer identity still require owner approval.

## Not run and remaining limitations

Both clean profile qualification commands were attempted and stopped at the
missing Meson tool. Vala, GLib development tools, GTK4/libadwaita and other
Debian build dependencies are also missing. DNS lookup for the package mirror
returned no address. The 33 full and 31 headless Meson registrations have not
been executed through Meson. Their exact test inventories were tested with
synthetic logs, not actual passing Meson results. The two new Vala cases (flat
reconciliation and deep ancestry), full desktop build, compiled headless
backend, actual ELF checks and native model benchmark remain unrun.

Grouped hierarchies and transient flat sort models are still rebuilt; scroll
stability when the sorted order changes is not guaranteed. Current per-user
history, service and diagnostic collection caps remain bounded; additional
pagination/fair sampling, cross-process snapshot reuse and adaptive collection
across every provider are not completed. Actual 10,000/50,000-process host,
NUMA, large-CPU, GPU, runtime and UI performance qualification remains necessary.
Binary package construction, installed systemd services, live GNOME and ISO boot
are not qualified. The application remains a release candidate.
