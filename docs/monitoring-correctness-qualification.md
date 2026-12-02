# Accounting and monitoring correctness qualification (0.34.0)

## Scope

This release addresses the history classification and sustained workload health
scheduling findings from the 0.33.0 audit. The original consumer and server
features, database schema, series identities, authorization boundaries and
packaging profiles are retained. No new mandatory dependencies or privileged
helpers are introduced.

| Finding | Correction |
| --- | --- |
| Cumulative runtime byte counters treated as gauges | Shared explicit provider/metric/unit classification, used at weighted recording and query time. |
| Previously retained invalid weighted counter buckets | Filtered in read-only weighted queries before limits, including individual series and comparisons. Ordinary sample history remains intact. |
| Sustained workload episodes miss observations under fixed rotation | Deadline-aware selection prioritizes pending and active sustained episodes from the committed current-boot rule state. |
| Overloaded monitoring schedules | Report estimated insufficient coverage, impending missed deadlines, actual missed continuity deadlines and unavailable configured measurements. |
| Risk of starving new or healthy targets | Reserve at least one circular discovery slot in the existing four-target per-cycle budget. Persist the discovery cursor and attempt timestamps atomically. |

The catalog distinguishes gauge, rate, cumulative-counter, interval-counter,
interval-sample and unknown measurements. Unknown measurements remain visible in
ordinary history and latest observations but cannot silently become weighted
gauges. The existing weighted-unit scope and previous-value-hold semantics are
preserved. Isolated hardware samples, cumulative counters and gaps are excluded.
Invalid legacy derived buckets are not physically deleted or retroactively
reconstructed. Existing valid weighted buckets and ordinary measurements are
preserved. JSON history and latest reports expose the additive `measurement_kind`
field without changing series keys or the database schema.

For more than four configured exact workload paths, up to three due sustained
incident deadlines are prioritized and the remaining capacity follows the fair
cursor. At most four exact checks are attempted per cycle. A previous failed
attempt is deprioritized when other threatened episodes have not been attempted.
The evaluator's continuity window remains unchanged. Expired pending episodes
cannot establish uninterrupted violation; active incidents require observed
recovery, verified replacement or existing expiry. Immediate and counter rules
retain circular coverage; wildcard rules still depend on rotating observations.
The scheduling policy estimates cycle spacing from the nominal interval and the
last committed sample spacing; it is not a hard real-time guarantee. Overload
may still prevent individual sustained episodes from activating. Neither
unobserved sustained conditions nor unobserved recovery are fabricated.

## Executed qualification

The source-only qualification gate ran as sandbox UID 0 and passed all 239
executed cases: 205 Python regression tests, 10 package-contract tests, six
JavaScript tests, 11 native action tests, one native network test and six native
hardware-fixture tests. Seven new Python tests cover classification, runtime and
legacy weighted counter filtering, independent comparisons, deadline priority,
fairness, boot and rule changes, actual continuity gaps, an end-to-end off-page
incident, recovery, and unavailable target handling. The declaration checker
reported 2,637 of 2,637 documented declarations. Native C compilation with
warnings treated as errors, syntax/inventory checks, synthetic benchmarks and
live read-only provider benchmarks passed. The required Meson registration
inventory contains 46 desktop and 44 headless registrations; these are not
counts of executed native Meson tests.

The gate's logs and structured report are in
`qualification-evidence-0.34.0/`. Full desktop and headless release qualification
was attempted, but both preflights stopped at missing Meson and Vala. The
archive includes those actual blocker logs. Source-level qualification is not
installed-system or hardware qualification.

## Remaining work

Priority 2 (shared collection and enterprise scalability), including GTK
cache pagination and grouped/Details snapshot field coverage, is unchanged.
Priority 3 (specialist compute and administration closure) is also unchanged.
Actual sustained workload coverage under representative production load, full
native builds, installed binary packages and upgrades, live BCC and hardware,
GNOME integration, external Majoris integration and owner-approved distribution
metadata still require target-system qualification. No production certification
is asserted.
