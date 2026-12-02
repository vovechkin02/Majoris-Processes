# Version 0.14.0 — Server Priority 2 qualification

## Baseline and scope

The supplied Server Priority 1 (0.13.0) archive is the baseline, including the
owner's earlier Codex fixes. Workload collection and controls are shared between
the headless CLI and a new tenth desktop navigation destination. No previous
consumer feature was intentionally removed. See [workload management](server-workloads.md)
for semantics, usage, limits and authorization.

## Executed checks

| Check | Result |
|---|---|
| Python history/accounting/diagnostics/headless/source/workload cases | 74 passed |
| New cgroup workload fixture cases (included above) | 9 passed |
| Native process and metadata cases, including I/O priority | 9 passed |
| Native network adapter | 1 passed |
| Native hardware adapter cases | 6 passed |
| JavaScript desktop integration cases | 6 passed |
| Debian package/release fixtures | 4 passed |
| Total executed cases | 100 passed |
| Native compilation | Passed with `-Wall -Wextra -Werror` |
| Python resource warning gate | Passed |
| Declaration documentation checker | 1885/1885 |
| Strict GSettings schema dry run | Passed |
| Python, XML/UI, SVG and JSON syntax | Passed |
| Live headless workload inventory | Passed in the current cgroup namespace; no mutations |
| Debian source package assembly/extraction | Passed; executable rules and workload source preserved |

The package gate fixtures verify 28 full-profile and 26 headless-profile mandatory
Meson registrations. They are not evidence of compiled Meson suite execution.
The native I/O priority test applied best-effort level 6 and idle to a disposable
child, read the resulting class/level, and verified invalid/stale requests.
Workload controls are tested with a mocked manager, not by modifying host units.

## Target-system gates

The container lacks Meson, Vala and GTK/GLib/JSON-GLib development packages.
Compile both desktop and headless profiles on Debian 13 and run the full applicable
Meson suites. Verify the installed workload helper path and JSON communication,
all ten pages, cgroup grouping and exact subtree navigation, non-login user rows,
periodic Workloads refresh and GTK dialog behavior. Build and install actual split
binary packages; verify no GTK dependency in the headless profile. Test systemd
resource controls only on disposable units in a real systemd environment: CPU and
I/O weights/quotas, memory and task limits, controller restrictions, freeze/thaw,
manager scoping, native authorization denial and persistence/rollback behavior.

The desktop Workloads browser currently uses a searchable selector and detailed
report rather than a sortable live hierarchy table. Direct workload-to-service
navigation remains manual; process subtree navigation is implemented. Unit IP
counters are optional, one exact subtree-root unit at a time, and require existing
systemd IP accounting. Cgroup inventories are bounded and namespace-limited;
full server-scale coverage and performance must be qualified. Arbitrary delegated
non-systemd cgroups are read-only. Systemd mutations and thread-group numeric ID
operations are not atomic, and real-time I/O scheduling is excluded. Per-user
kernel pressure is inspectable via workload slices rather than a dedicated Users
column. Persistent workload history and the remaining expanded server capabilities
are deferred to subsequent priorities. No public distribution license has been assigned.
