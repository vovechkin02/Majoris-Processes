# Priority 1 qualification — 0.11.1

Baseline: Stage 11 source archive. This supplement does not complete Stage 12.

| Requirement | Source implementation and boundary |
|---|---|
| Individual PID network traffic | Not implemented; namespace or unit totals must not be attributed to a PID. A separately qualified packet/socket accounting backend remains required. |
| Application and user network usage | Observed current-user systemd application-unit ingress/egress where IPAccounting is already enabled. Shared scope counters are deduplicated. Unobserved traffic is not zero. |
| Historical network usage | Versioned private SQLite migration and stable invocation/ownership deltas. No retroactive attribution. |
| Live application energy | Conditional CPU-package watts apportioned by observed CPU ticks relative to host busy ticks; not directly measured application power. |
| GPU aggregation | Deduplicated device/driver/client/engine observations; busiest valid observed engine rather than aggregate across devices. |
| Proprietary NVIDIA | Optional NVML process utilization, qualified by matching observed process lifetime and timestamp; no comprehensive proprietary memory or cumulative historical engine accounting. |
| Intel device activity | Optional i915 perf PMU busiest readable engine; permission and driver dependent, not universal Xe coverage or all-engine total. |
| Persistent startup measurement | Retained cumulative CPU/I/O observations for qualified generated XDG autostart units in a recent graphical-login window; not precise startup-only costs or full coverage of login applications. |
| Battery history | Five-minute observations while the optional collector is active; retained local report, not continuous monitoring when disabled or a graphical battery history timeline. |

No root requirement or new privileged helper is introduced. IP accounting is not
enabled automatically. The history collector remains opt-in; history retention
and reset apply to the additional tables. Version-one databases are migrated
transactionally; missing values remain absent.

## Verification in the development container

- Native process/action, network, NVIDIA and Intel adapters: compiled with GCC
  using `-Wall -Wextra -Werror`.
- Native process tests: 6 passed; local network-address test: 1 passed.
- Hardware ABI fixture and invalid Intel identity tests: 3 passed.
- History tests: 11 passed; unified accounting and migration tests: 7 passed.
- Diagnostics tests: 7 passed; source contracts: 14 passed.
- JavaScript desktop graph tests: 3 passed.
- Declaration documentation checker: 1285/1285 recognized declarations.
- Vala/Meson/GTK compilation and headless Vala/GUI tests: not run (toolchain absent).
- Real systemd IP accounting, graphical login, proprietary GPU and i915 hardware
  qualification: not run. Fixture tests do not establish driver interoperability.

## Target-environment checks

On Debian 13, configure and compile with the README build commands; run all Meson
tests, including the new shared-accounting and history-protocol cases. Verify
existing SQLite migration on a backup of the user's database. On a test system
with configured application-unit IP accounting, compare traffic deltas against
systemd's IPIngressBytes and IPEgressBytes, verify that shared-scope rows do not
multiply totals, and verify that individual process rows remain unavailable.
Verify negative cases with accounting disabled. Compare RAPL deltas and CPU-share
estimates without treating them as directly measured per-process power. Exercise
actual NVML and i915 hardware under ordinary user permissions and confirm absent
or reset counters remain unavailable. Verify startup and battery history across
collector restarts, retention and reset. Do not enable additional system-wide
privileges merely to make a measurement appear.
