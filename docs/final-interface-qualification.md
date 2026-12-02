# Final interface closure — 0.28.0

## Scope

This release implements the second closure priority from the 0.26.0 audit,
on the supplied 0.27.0 baseline. It retains the existing authorization,
monitoring, process-management, package and data-format boundaries.

| Requirement | Implementation |
| --- | --- |
| Retained exit history in GTK | Read-only retained-history provider, using the existing private database |
| Explicit historical comparison | Stage up to four exact series across inventory searches; fetch independently in one read transaction |
| Terminal PSS and hardware targets | Fixed read-only grammar, continuation, query revision and cancellation |
| Targeted workload health | Up to four exact canonical rule paths sampled before rotating history |
| Optional PSS history | One explicitly configured UID, bounded periodic observations and coverage series |
| Coverage and stale-data presentation | Latest Measurements in GTK/TUI, per-series age, query timestamps, continuation and incomplete-coverage messages |

The exact comparison query supports the existing selected period and resolution
with compatible source units, independent per-series row limits and explicit
missing-series warnings. The current single-series and automatically selected
visible-series comparisons remain available. The new GTK staging model retains
identities across broad inventory searches, but clears them on provider or
history-scope changes. A missing bucket is never interpolated. A serialized
response can still be truncated at the existing global output limit; narrow the
period or use a coarser resolution to recover more buckets.

The terminal keeps targeting state per view. The PSS continuation resets on
view or target change. A superseded asynchronous read cannot populate the new
query. Target grammar produces only fixed provider options; there is no shell
execution, elevation or new mutation. The latest-measurement table reports
per-series freshness, with age updated as time passes in the terminal. GTK
labels the age as of the query; refresh the page for a new age. A query timestamp
is not a retained resource observation timestamp.

Targeted workload health uses existing `workloads --limit 1 --path` paired
observations, with at most four lexical targets and a four-second timeout per
query. Explicit exact resource rules are eligible; trailing-star rules and
additional targets still depend on rotation. The health sample can activate and
recover off-page incidents without requiring every workload to be collected.
Missing observations are not recovery. Slow collection can still exceed the
existing sustained-rule timing requirements.

Periodic PSS retention is disabled unless `collection.pss_history_uid` is set.
It runs at the configured interval (default 300 seconds, range 30–3600) and
uses the configured eligible-process budget (default 1024, range 1–4096). A
complete, nonempty visible scan is required for the memory gauge. Missing PSS,
unclassified identities, truncated pages and deadlines withhold the memory
gauge and retain available coverage measurements instead. No pages are summed
across time to invent a total. The metric is a visible-process observation of
one UID within a boot, not an exact physical-memory total or assurance that
there are no hidden processes. Existing history retention applies; the last
valid gauge may remain in the latest table until expiry. No database migration,
new privilege, helper package or mandatory dependency is introduced.

## Executed qualification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 172 passed (7 new) |
| Native process and scheduling tests | 10 passed |
| Native network adapter test | 1 passed |
| Native hardware ABI fixtures | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package contract fixtures | 4 passed |
| Total executable tests | 199 passed |
| Declaration documentation checker | 2489/2489 |
| Native C compilation | Passed with -Wall -Wextra -Werror |
| Python AST, JSON, XML, UI and SVG syntax | Passed |
| Live read-only targeted PSS query | Returned rows, continuation and incomplete-coverage flag |

Seven focused regression cases cover exact comparison fairness, missing and
invalid selections, helper forwarding, fixed terminal target grammar and
query invalidation, time-aware terminal freshness, PSS coverage, exact workload
health target budgeting, off-page alert activation and recovery, cadence and
partial-memory exclusion in the retained store, and XML/source control
registration. One existing fixture now closes its in-memory SQLite connection;
the Python suite passed with ResourceWarning promoted to an error. Native tests
use disposable processes and ABI fixture libraries. Package-contract tests use
synthetic archives. Required Meson registration inventory: 42 desktop, 40
headless. The source checks do not prove native GTK behavior.

## Remaining qualification

Desktop and headless release qualification were attempted and both stopped
at missing Meson. Vala and GTK development tooling are unavailable, so the new
GTK controls and rendering integration have not been compiled or exercised.
Live BCC attachment, optional physical hardware counters, authorized runtime
mutations, installed binary packages and large-server performance remain
unqualified. The PSS history implementation is intentionally limited to one
UID; inaccessible processes can prevent a retained memory gauge. No new
system-wide health editor, arbitrary incompatible-unit chart overlays, or
full process-table shared IPC is introduced. Existing licensing, provisional
maintainer and external Majoris integration blockers remain. Complete the
native and production qualification priority on Debian 13 before release.

Debian native source package construction and extraction passed.
