# Priority 3 qualification — 0.11.4

## Scope

This release extends the supplied 0.11.3 Priority 2 source without changing existing
application IDs, settings keys, history schema or the restricted signal helper protocol.
The new functionality is implemented in Vala and focused native C operations.

| Area | Implementation and limits |
|---|---|
| Scheduling | Observed thread-group nice, affinity and normal/idle operations on a worker. A 32,768-entry bound and per-thread lifetime checks apply. Numeric-TID operations are not atomic; errors may leave partial changes. New threads may be missed. Other scheduling policies are not overridden. |
| Package metadata | Exact installed Debian path ownership and package-based process search. Cached, bounded, local dpkg queries reject ambiguous/diverted/shared ownership and do not assign host packages to a different mount namespace/root. Path ownership is not binary provenance. usrmerge aliases, unregistered executables and packages outside the dpkg database may remain unknown. |
| Publisher | Missing startup publisher metadata can show the installed executable's Debian maintainer, not a verified publisher. Desktop command wrappers may identify the wrapper package rather than the eventual application. |
| Architecture | ELF class, encoding and machine identifier from the executable header. Scripts and other non-ELF formats remain unavailable; interpreter execution may be represented by the interpreter's ELF. |
| Properties | Sortable thread, descriptor, mapping, network and limit records. Thread utilization uses successive manual refreshes. The General/Resources/Security/Environment/Diagnostics summaries remain text. USS is private clean plus private dirty, not a comprehensive huge-page estimate. File navigation verifies the descriptor and local root view. Limit changes reuse the existing confirmed editor for five supported soft limits. |
| Socket decoding | Numeric native-endian IPv4/IPv6 addresses and ports; decoded inet and Unix states. Ownership remains inode-correlated and subject to process permissions and snapshot races. No DNS, endpoint history or independent socket closure. |
| Service navigation | Current-user manager then system manager; validates PID/start ticks and cgroup membership. An enclosing system service may be selected if no user service is found. Scopes that are not services do not become fabricated service associations. |
| Service jobs | Private D-Bus connection subscribes before submission and waits up to 90 seconds after acceptance for exact job path removal. `done` is success; other results are explicit. Authorization/transport timeouts and missing signals remain uncertain, not silently retried. |
| Service accounting | Rotates up to 256 active units within the existing time budget; lifetime-matched baselines retained for up to 120 seconds, but unsampled measurements remain unavailable. |
| Dependencies | File-only units expose explicit `[Unit]` dependency declarations, including drop-ins shown by systemctl cat. This is not a complete effective dependency graph. Loaded units continue to use native manager properties. |

## Executed checks

The container is Debian 13 but does not provide valac, Meson or GTK/libadwaita
development headers. The full application and Vala fixtures could not be built or
executed here. This report distinguishes executed tests from unrun qualification.

| Check | Result |
|---|---:|
| Native process and metadata integration tests | 8/8 passed |
| Network adapter | 1/1 passed |
| NVIDIA/Intel adapter fixtures | 5/5 passed |
| History regression | 11/11 passed |
| Previous and extended accounting regression | 11/11 passed |
| Diagnostics regression | 7/7 passed |
| Source contract | 15/15 passed |
| Desktop graph model | 3/3 passed |
| Total executed tests | 61/61 passed |
| Native C compilation | GCC `-Wall -Wextra -Werror` passed |
| Python AST, XML, JSON and strict GSettings schema | Passed |
| Declaration documentation checker | 1564/1564 documented (coverage heuristic, not a semantic proof) |
| Full Vala/GTK compilation, Vala fixtures and GUI tests | Not run |
| Live systemd/Polkit job tracking, package UI and desktop navigation | Not run |

## Target qualification

Run the standard Meson build and test suite on Debian 13:

```sh
meson setup build
meson compile -C build
meson test -C build --print-errorlogs
```

Confirm the appended Details columns retain previous saved layouts, package queries
handle installed and absent packages, and the new property tables work with sorting,
thread refreshes, inaccessible descriptors, and canceled section switches. Exercise
service navigation and the job tracker against disposable user-manager units, including
fast success, failure, cancellation, alias names, manager disconnect and timeout. Verify
rotation on a large mock or disposable manager inventory and ensure no stale measurements
are presented as live. Confirm confirmation and permission behavior with the normal
user; do not run the GUI as root.

Remaining Priorities 4 and 5 and Stage 12 packaging/qualification are not part of this
pass. Earlier hardware, network and startup-accounting limitations remain applicable.
