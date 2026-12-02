# Headless administration qualification — 0.31.0

## Scope

Priority 2 extends the supplied 0.30.0 release, including the earlier Codex fixes.
The existing desktop and headless backends remain shared. No new mandatory
packages, privileged services, schema migrations or shell execution paths were
introduced.

| Requirement | Implementation |
| --- | --- |
| Login administration | Native logind client; boot/owner/object/lifetime token; confirmed lock, activate, session termination and user-wide termination |
| Soft resource limits | Existing diagnostic guard and finite soft-limit operation; current-user processes only |
| Persistent terminal workload settings | Separate `set-persistent` action using existing systemd property validation |
| App History | Existing personal store, JSON/CSV/table reports, period selection, confirmed opt-in/out, retention and reset commands |
| Startup inventory and management | Native catalog, XDG add/edit/remove and enable/disable; user-service enablement |
| Health configuration | Existing validated atomic save; bounded file or stdin in CLI; explicit file import in terminal |
| Containerd lifecycle | Verified running task SIGTERM request; no forced fallback, deletion or recreation |

The terminal provides 19 observation views. Startup creation and App History
collection settings are available through one-shot CLI commands rather than
terminal forms. Terminal health import reads the named file on confirmation.
Configuration changes use the same last-writer-wins contract as the graphical
editor. Native tokens are optimistic checks, not authorization credentials.
Numeric PID resource-limit changes and runtime requests remain non-atomic;
concurrent hard-limit modifications or PID reuse can race the kernel operation.
No arbitrary system-wide startup writes or automatic authorization are allowed.
Containerd start/restart of stopped or deleted tasks is outside this adapter's
verified live-task contract. No other users' systemd managers are added.

## Executed checks

The source gate was run as UID 65534, with six new Python regression cases:
command confirmation and routing, disposable child soft-limit change and stale
PID rejection, isolated personal history reporting/retention, bounded validated
health configuration saves, terminal action construction and period selection,
and verified containerd SIGTERM routing. The fixture tests do not mutate real
login sessions or container tasks.

- Python unit/source contracts: 182 passed.
- Native C process, network and hardware fixtures: 17 passed.
- JavaScript tests: 6 passed.
- Package contracts: 10 passed.
- Total: 215 executable tests passed.
- Declaration documentation: 2552/2552 checked declarations.
- Source syntax, release version, static registration inventory and native C
  builds with warnings as errors passed.
- The static test inventory contains 43 desktop and 41 headless registrations.

See `qualification-evidence-0.31.0/` for actual source-gate results. The new
native integration checks exercise private XDG startup fixtures and rejected
stale login targets when the native backend is built. They were not executed
here: Meson, Vala and GTK development tooling are unavailable. Full compiled
headless and desktop suites, live logind mutations, real systemd user startup
changes, real containerd operations, BCC attachment, binary packaging and
installed-system qualification remain outstanding. No current native build
success is implied by the previous owner-reported Codex verification.
