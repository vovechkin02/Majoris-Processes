# Shared collection and enterprise scalability qualification (0.35.0)

## Scope and compatibility

This release addresses the desktop cache response-size limitation identified in
0.33.0. It preserves the 0.34.0 accounting and health corrections, the regular
native list schema, private cache permissions and observation-context checks.
The personal publisher requests the additive `list-shared` native projection.
Only explicit personal process sharing publishes that projection; system scope
cannot publish process inventories. There are no new mandatory dependencies,
privileged helpers, services, or persistent database changes. Existing shared
cache configuration is opt-in and remains disabled by default in GTK.

## Snapshot contract

The existing `SharedProcesses` adapter consumes the installed CLI's internal
`list --shared-only --shared-pages --format json` transport. The CLI verifies
owner, mode, freshness, boot, credentials and namespaces using the existing cache
reader. It loads exactly one private snapshot, validates unique positive PIDs
and coverage, and sorts once. It emits newline-delimited JSON pages in ascending
PID order. Every page repeats the original generation and host metadata, source
row count, desktop row count, completeness, previous PID and next PID. The
terminal page has a null next PID. A truncated stream or nonzero helper exit
never publishes a partial transport. The adapter rejects mixed generations,
duplicate or reversed PIDs, inconsistent metadata, missing terminal pages,
unexpected extra pages and stale observations. The regular CLI continuation
accepts a positive signed 64-bit monotonic timestamp rather than a 32-bit
integer, and avoids sorting the already ordered filtered result a second time.

| Resource | Limit |
| --- | --- |
| Snapshot file | 64 MiB |
| Maximum age at publication to GTK | 45 seconds |
| Default transport page | 256 rows |
| Decoder maximum page rows | 512 |
| Maximum page bytes | 4 MiB |
| Maximum total transport | 64 MiB |
| Maximum desktop process rows | 20,000 |

The encoder reduces a page's row count if needed to fit its byte limit and
rejects an oversized single row or aggregate transport. The 20,000-row cap is
explicitly reported as an incomplete inventory when exceeded. Missing observed
PIDs also mark coverage incomplete. Empty valid inventories are not confused
with a failed cache read. The default single-document CLI output budget remains
4 MiB for shared-only observations. Old private cache projections, invalid
pages, or stale data fall back to live collection. The private publisher may
itself fail to publish an inventory beyond its existing file limit; the desktop
then falls back when the last successful observation expires.

## Desktop presentation and actions

The private projection carries application IDs/names and themed icons, process
state, executable/package/architecture, scheduling and affinity, CPU tick
counts, I/O and memory counters, per-process DRM memory, graphics client-engine
keys, accelerator metrics, NVIDIA memory and application-unit IP rates. Grouped
views use the original graphics client identities and scope paths, avoiding
per-PID duplication. The ordinary process list remains unchanged. Command
arguments, environment values, compositor window state and non-themed icons
remain live-only; the same-owner projection includes display metadata, not an
authorization token. The desktop shows cache age, stale state, source counts and
partial totals. Synthetic groups are marked partial when inventory coverage is
incomplete. Unchanged shared generations avoid a repeated model reconciliation.

Use the Processes preference to opt in for application, tree, flat, cgroup,
service and Details views. The action menu offers **Refresh live for actions**
and **Resume shared observations**. Attempting an action from a cached selection
requests a live scan; the original action is not replayed. The user reviews the
fresh selection and repeats the action, including normal confirmation and
kernel lifetime checks. Explicit live refresh bypasses the coordinator's short
reuse window. Process properties and detailed live inspection remain live-only.
Cached observations never enter the coordinator's live counter baselines.

## Engineering review

The existing adapter, coordinator, application grouping, resource-accounting and
CLI publisher remain the single sources of their respective responsibilities.
The private projection is an additive serialization contract; no new pattern
hierarchy or alternate management backend is introduced. The source
qualification gate checked 2,669 of 2,669 declarations for documentation.
The engineering standards require native compilation and execution before full
compliance can be established; those checks remain outstanding here.

## Executed qualification

The source qualification gate completed as ordinary user UID 65534 on the
available Debian 13 sandbox, with 245 executable tests passed:
211 Python unit/source-contract, 11 native process/action, 1 native network,
6 native hardware adapter, 6 JavaScript, and 10 package-contract tests.
Native C compilation with warnings as errors, source syntax, registration
inventory and all four benchmark checks passed. Six new Python regression tests
cover frozen paging of a 12,000-row inventory above 4 MiB, cap/empty coverage,
page/total byte limits, invalid identities, single-cache-read routing and 64-bit
continuation. The native coordinator fixture now includes multi-page decoding,
rejection of inconsistent sequences, extended metadata and deduplicated group
measurements. The native headless integration test checks private projection
and ordinary list separation. These new Vala/native-backend cases are registered
but could not be executed in this environment. Required Meson registrations:
47 desktop, 45 headless.

The new benchmark decodes one synthetic cache and encodes/validates all displayed
pages. Actual measurements from the source gate (three repetitions):

| Synthetic source rows | Displayed rows | Source bytes | Pages | Largest page (bytes) | Median (ms) |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 12,000 | 12,000 | 5,718,032 | 47 | 122,886 | 98.341 |
| 50,000 | 20,000 | 23,920,918 | 79 | 122,893 | 365.720 |
| 100,000 | 20,000 | 47,911,510 | 79 | 122,895 | 619.897 |

These are Python parse/encode/decode measurements, not native GTK rendering,
live kernel inventory latency, IPC throughput, or representative large-server
results. The 50,000- and 100,000-row cases are intentionally partial. The
initial kernel scan and whole-file validation cost remain; there is no
continuous shared collector IPC or immutable live kernel inventory. The
optional projection provides a larger set of display fields, not an exact
substitute for live process inspection. No claim of full native/production
qualification is made. Both desktop and headless native release gates were
attempted and blocked by unavailable Meson and Vala. Real GNOME interaction,
physical hardware, BCC, representative server benchmarks, binary package
installation/upgrade and external integration still require target testing.

Actual source qualification and build blocker logs are in
`qualification-evidence-0.35.0/`.
