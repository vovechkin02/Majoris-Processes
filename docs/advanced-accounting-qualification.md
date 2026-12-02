# Advanced resource accounting — 0.23.0

## Scope and implementation

This release extends the supplied 0.22.0 baseline for the fourth supplemental
priority. It adds three advanced observation providers to GTK and CLI, marked
startup attribution for user-manager app scopes, an optional managed all-UID
socket provider, native non-real-time scheduling and NVIDIA NVLink status.
No existing App History schema or payload protocol is changed.

- Exit records: read existing Linux `acct_v3` records, including short-lived
  completed processes, from the fixed `/var/log/account/pacct` path. Validate
  the root-owned regular file, byte order, record version and bounded tail.
  Do not configure or activate accounting, and do not merge exit CPU totals
  with sampled application totals. Non-root readers are restricted to their UID.
- PSS: aggregate readable `smaps_rollup` records with identity revalidation,
  explicit observed/missing counts and a 4,096-process budget. Sampling is
  on demand, rather than adding expensive reads to every refresh.
- Hardware counters: optional fixed one-second `perf stat` observation of
  cycles, instructions, cache references and misses. Preserve running coverage.
- NVLink: optional read-only per-link reported speed/state; no traffic-rate
  estimate is fabricated. Existing accelerator health providers remain intact.
- Scheduler: normal, batch and idle policies use the existing native lifetime
  guard and confirmed operation path. Real-time targets and policies are rejected.
- Startup: exact launch metadata and a matching observed lifetime can qualify
  in current-user app scopes. The session association is inferred from the
  single recent graphical login, and is labeled accordingly.
- Socket accounting: optional root-managed all-UID BCC service, private UID
  snapshots, UID-keyed counters, mixed-credential exclusion and collector mode
  locking. The unit is not enabled or started at package installation. At most
  256 UID snapshots are published per cycle, with rotation for larger inventories.
  No remote listener, public per-process data or automatic privilege escalation.

Reference contracts: Linux `acct(5)` (https://man7.org/linux/man-pages/man5/acct.5.html),
`perf-stat(1)` (https://man7.org/linux/man-pages/man1/perf-stat.1.html), and
NVIDIA SMI documentation (https://docs.nvidia.com/deploy/nvidia-smi/index.html).

## Executed qualification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 136 passed (6 new) |
| Native process and scheduling tests | 10 passed (1 new) |
| Native network test | 1 passed |
| Native hardware ABI fixture tests | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package contract fixture tests | 4 passed |
| Total executable tests | 163 passed |
| Declaration documentation checker | 2308/2308 |
| Native C compilation (excluding BCC kernel program) | Passed with -Wall -Wextra -Werror |
| Configured accounting service syntax | Passed (systemd-analyze verify) |
| Live read-only proportional memory | Returned UID rows |
| Live exit and perf provider fallback | Correct unavailable-provider warnings |

Tests verify both accounting record byte orders, malformed records, UID filtering,
symlink rejection, PSS coverage, hardware counter and NVLink parsing, mixed UID
partitioning and stale owner rejection, command routing, marked app-scope startup
attribution, and batch scheduling on a disposable child. Package fixtures check
payload and unit configuration, not an actual installed package. Required Meson
registration inventory: 37 desktop and 35 headless.

## Outstanding qualification and scope limitations

Meson, Vala and GTK development tooling are unavailable here. Build both profiles
and run their Meson suites on the target Debian 13 system. The BCC program was
not compiled, attached or exercised on a live kernel; verify BCC compatibility,
credential separation, loss behavior, overhead, and managed service operation
before production deployment. No real process accounting file, perf utility or
NVIDIA hardware was available; fixture results do not qualify those providers.
Kernel exit records are event-produced but read on demand from an existing
accounting log, not subscribed to continuously by Processes. Rotated files,
non-v3 formats, persistent exit aggregation and exact application attribution
are not implemented. Older records can be omitted by log rotation or collection
budgets. Unmarked startup launches and exact readiness remain unimplemented.
PSS is a partial visible-process observation, not exact unique physical memory.
NVLink error/traffic counters and additional vendor-specific NPU adapters are
not implemented. Real-time scheduling and advanced NUMA policy editing remain
outside this implementation. Native operations remain non-atomic across threads.
Actual Debian binary installation and external ISO integration are unqualified.
The existing provisional maintainer and unresolved project licensing remain unchanged.
