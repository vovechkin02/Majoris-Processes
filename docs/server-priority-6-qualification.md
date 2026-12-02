# Server Priority 6 qualification — 0.18.0

## Scope

Interactive curses terminal presentation, CLI process filters and sort choices,
desktop sort/filter expansion, persistent administrative visibility controls,
structured property reports, explicit resource-unit presentation and unavailable
provider notices. Existing desktop and headless package boundaries are preserved.
See [terminal management](server-terminal-management.md) for limitations and keys.

## Executed checks

| Check | Result |
| --- | --- |
| Python unit and source-contract tests (six new terminal cases) | 105 passed |
| Native process and scheduling tests | 9 passed |
| Native network adapter | 1 passed |
| Native hardware fixture tests | 6 passed |
| JavaScript desktop integration | 6 passed |
| Debian package contract fixtures | 4 passed |
| Total executed tests | 131 passed |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Declaration documentation checker | 2118/2118 |
| Python syntax and XML/SVG/JSON parsing | Passed |
| Debian source package assembly and extraction | Passed |

The terminal tests cover raw numeric sorting, missing values, qualified search,
unit rendering, exact lifetime confirmation, navigation and cache invalidation,
backend cancellation, redirected input refusal, and curses initialization and
quit in a real pseudo-terminal with a fixture backend. No live processes were
signaled by the terminal test. Native process-action tests use disposable child
processes. Package checks use synthetic package payloads, not compiled packages.

## Not run / remaining scope

Vala, Meson, GLib resource/schema compilers and GTK4/libadwaita development tools
are unavailable in this container. The 32 full Meson registrations (30 in the
headless profile) have not been run through Meson. New Vala sort/filter and
structured-record fixtures are included but not executed; actual GTK column
menus, live terminal/native backend operation, binary packages and installed
system service and runtime operations remain unqualified. Full GUI and terminal
scalability and memory/latency measurements belong to Priority 7. General
capability-aware navigation retains stable routes instead of hiding unavailable
providers; some diagnostic and workload report values retain raw units by design.
The owner has not supplied distribution licensing approval.
