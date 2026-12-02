# Accounting correctness and monitoring reliability — 0.24.0

## Scope

This release builds on the audited 0.23.0 source. It retains the existing
consumer and server interfaces and the split Debian packages.

- Exit history is a separate private SQLite store with a transactional source
  offset and record import. It consumes at most 4,096 records per invocation,
  retains 65,536 records and 128 source checkpoints, and limits the database to
  64 MiB. Source files must be regular, root-owned and not group/world writable.
  Non-root callers only import records for their real UID. No kernel process
  accounting configuration is changed. A partial trailing record is deferred.
- Numbered, uncompressed rename rotations (up to 16) retain their inode-based
  checkpoint. A copied rotation can reuse a fully verified matching prefix
  of at most 4 MiB. Ambiguous large copied prefixes are skipped with a warning.
  Expired checkpoints, removed or compressed logs and indistinguishable copied
  content limit coverage; arbitrary log rewriting is not supported. Unsupported
  records stop that source's checkpoint rather than guessing a record boundary.
- `processes exit-accounting --retain --yes` explicitly imports records;
  `processes exit-accounting --retained` reads them without modifying the store.
  The optional `majoris-processes-exit-history.timer` user unit runs after boot
  and 30 seconds after completion. It is not enabled or started by installation.
  It requires existing permissions on the accounting logs. A server administrator
  may run the import periodically using their existing authorization. Exit
  records remain separate from sampled App History: their command names do not
  establish application/service identity, and cumulative totals must not be
  added to sampled deltas.
- The history writer upserts latest observations by exact series, with a one-hour
  maximum age and 16,384-series limit. A new observed boot or backward clock
  clears the latest cache and alert state. The existing schema is unchanged.
  JSON/CSV provide per-series age and staleness (over 120 seconds). Prometheus
  output retains the existing newest-sample gauge and adds labeled timestamps
  and stale gauges. Measurements may be unavailable, stale, or paged; export is
  not a promise of a complete simultaneous inventory.
- Health evaluation receives the visible host, device, storage and service-state
  observations before rotating history budgets truncate them. A separate
  16,384-series health input limit and the existing alert-state cap remain.
  Expensive provider observations (including custom workload thresholds) are
  still paged. Thresholds require sufficiently consecutive observations; gaps
  do not establish sustained conditions or resolve active incidents.
- Personal App History performs bounded UID-qualified discovery before applying
  the 8,192-process collection budget. Discovery has a 262,144 PID cap. When
  required, pairs of observations cover successive pages and never calculate
  deltas across unmatched lifetimes. Collection can still miss short-lived
  processes or inventories beyond the discovery cap. RSS/energy/application
  coverage remains sampled and partial during paging.
- The optional BCC collector validates real/effective/saved/filesystem UID at
  entry and return, checks the credential pointer, operation direction and
  process lifetime, records overwritten pending invocations and cleans pending
  entries at thread exit. It flags long-lived pending operations and rotates
  the provider generation and clears publications when losses are detected.
  Previously validated counters for vanished PIDs may remain in private UID
  snapshots for up to 30 seconds, with a 16,384-row total bound. Reused or live
  mismatched PIDs are not retained. This does not recover previously unpublished
  final network bytes and does not add persistent per-UID network history.
  Missed kernel return probes cannot all be detected; the root service remains
  optional and requires live verifier, attachment, loss and credential-transition
  qualification. Long-lived blocking calls may cause conservative coverage warnings.

## Executed qualification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 145 passed, including 9 new tests |
| Native process and scheduling tests | 10 passed |
| Native network tests | 1 passed |
| Native hardware ABI fixture tests | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package contract fixture tests | 4 passed |
| Total executed tests | 172 passed |
| Declaration documentation checker | 2338/2338 |
| Native C compilation (excluding BCC) | Passed with -Wall -Wextra -Werror |
| Python, JSON, XML/UI and SVG parsing | Passed |
| Changed service/timer syntax (configured fixture paths) | Passed |

The nine new tests exercise complete-record checkpoint advancement, rename and
copy rotation, UID filtering, retention bounds, latest metrics across pages and
boot changes, threshold evaluation outside the history page, service and storage
health inputs, eligible PID paging, safe retention of previously validated socket
rows and command/metrics output contracts. The existing tests run independently
with Python resource warnings promoted to errors. Package fixtures are synthetic,
not installed binaries. The new test is registered for both Meson profiles.

## Outstanding qualification

Meson, Vala, GTK development tools, glib-compile-schemas and BCC are unavailable
in this environment. Compile both target profiles under Debian 13, run the full
Meson suites, verify the installed timer, and test the BCC program with a
supported kernel (including missed-return saturation, mixed credentials,
PID/TID reuse, exit-before-publication and blocking socket operations). Confirm
that the service's restricted filesystem configuration allows the required
tracefs and BPF operations without unrelated writes. Actual installed package,
ISO, real hardware and large-server performance qualification remain outstanding.
