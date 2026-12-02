# Correctness and reliability closure — 0.27.0

## Implemented

This release addresses the six issues in the 0.26.0 feature audit, without
expanding the administration scope or adding mandatory dependencies.

| Issue | Correction |
| --- | --- |
| Oversized socket tables | Bounded streaming and selection of the smallest remaining sorted keys |
| Storage rate discontinuity | Complete per-device counters and disk-sequence/sysfs identity evidence |
| Interface discontinuity | Verified local namespace interface identity, checked around counter reads |
| Persistent health recovery | Full retained active-state reconciliation independent of event pagination |
| Custom service recovery | All applicable active failure rule identifiers, with visible known state |
| Departed process payload | Exact previous lifetime and observed missing PID, no invented resource usage |

The socket provider preserves the existing opaque continuation format. It uses
at most 20,001 selected rows, a maximum 8 KiB line, a 128 MiB per-table scan
budget and the existing deadline. Tables are rescanned for each sorted page.
An interrupted scan cannot establish a correct sorted prefix: it returns a
coverage warning and `coverage_incomplete` rather than silently advancing past
unseen records. Discovery and owner-lookup limits remain independent. Live
inventory changes and inaccessible tables remain possible. The current
implementation is not a frozen kernel snapshot or a guarantee of complete
coverage above the scan or deadline budget.

Storage rates require matching complete device inventories, stable device
identities and nondecreasing individual counters. Baselines use up to 128
metric entries, 64 devices per metric and one hour of age; they are retained
in the existing rotation metadata and commit with the history sample. Disk
sequence and sysfs identity are best-effort evidence, not physical hardware
certification. Interface rates require a stable interface index, link index,
sysfs inode and address in the caller's verified namespace. Foreign namespaces
retain raw cumulative counters only. No `setns`, external program or new
capability is introduced. Existing historical rate rows are unchanged; older
latest rows retain their own timestamps until expiry. No rate is fabricated
where continuity cannot be established.

The event response optionally includes a compact digest and count of all
retained active states, grouped for default live-notice suppression. The
stable active summary notification is updated as individual states change and
withdrawn when none remain; informational events use a separate notification
ID. This is a summary, not one desktop notification per individual rule.
The reader reconciles on successful polling, including restart, and does not
replay old informational events. It never interprets a missing history response
as recovery. Bounded state retention and rule changes can remove incidents
without proving that the underlying condition recovered. Workload health
sampling and the informational event page remain bounded.

Payload deltas for a departed process are associated with its previously
observed application only when the previous and current payload snapshots
contain the exact lifetime in the same provider generation and the PID is
observed absent. Off-page live PIDs, reused PIDs, stale snapshots and resets do
not qualify. Attribution uses the last observed application image; an
unobserved image change before exit cannot be reconstructed. This does not
recover bytes never published by the collector. The kernel exit database,
App History database and wire protocols remain unchanged. The payload-only
row does not accrue CPU, runtime, RSS, I/O, GPU or energy estimates.

## Verification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 165 passed (6 new) |
| Native process and scheduling tests | 10 passed |
| Native network adapter test | 1 passed |
| Native hardware ABI fixtures | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package contract fixtures | 4 passed |
| Total executed tests | 192 passed |
| Declaration documentation checker | 2457/2457 |
| Native C compilation | Passed with -Wall -Wextra -Werror |
| Python AST, JSON, XML, UI and SVG syntax | Passed |
| Live read-only socket query | Returned rows and continuation |

The oversized table regression exercises a real file containing 24,000 socket
records, larger than the previous 4 MiB limit, and retrieves every record across
three sorted pages. Other fixtures verify incomplete scans, storage device
replacement, individual counter resets, same-name interface replacement,
custom service recovery including unknown states, retained incident reconciliation
outside the event page, departed-process payload coverage and helper forwarding.
Native tests use disposable processes and hardware ABI fixtures. Package-contract
tests use synthetic binary archives. Required registration inventory: 41 desktop
and 39 headless.

## Remaining qualification

Both desktop and headless qualification attempts stopped at missing Meson.
Vala/GTK development tooling is unavailable; the notification reader has not
been compiled or run. Live hardware identity transitions, BCC attachment,
privileged runtime operations, installed binary packages and large-server
performance remain unqualified. The kernel/provider limitations and license,
maintainer and external integration blockers from earlier reports remain.
No source changes are made for unrelated feature expansion. Before release,
compile both profiles, run complete native suites, and verify notification
recovery and restart in a real desktop session. The existing private database
and authorization boundaries are preserved. Documentation coverage does not
alone certify complete engineering standards compliance.

Debian native source package construction and extraction passed.
