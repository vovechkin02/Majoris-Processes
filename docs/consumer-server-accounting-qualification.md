# Consumer and server accounting qualification — 0.32.0

## Scope

This release extends the 0.31.0 headless administration baseline. It preserves
sampled application history, the existing sample-weighted system-history query,
management authorization, and desktop/headless packaging. Companion SQLite
accounting tables are additive and share the existing database retention and
size limits; do not run an older collector concurrently with the new version.
No new mandatory dependencies or privileged helpers are introduced.

## Implementation and measurement boundaries

- Startup: uniquely matching effective XDG autostart entries with exact literal
  executable and argument evidence can be labeled as inferred candidates during
  a recent graphical login. This does not prove launch causality, capture every
  unmarked launch, or measure application readiness.
- Desktop PSS: installed desktop IDs are associated with canonical application
  scopes or validated same-UID GLib launcher metadata. Unattributed processes
  remain explicit. Foreign-user personal desktop entries and environments are
  not inspected; this is not exhaustive application identity resolution.
- Short-lived activity: independent application-unit CPU, I/O and IP history
  retains deltas for matching systemd invocations, including children that exit
  between process samples. At most 32 selected units are inspected per sample;
  unseen units and missing counters cannot be reconstructed. An associated app
  identifier reflects observed ownership evidence, not proof of exclusivity.
  Never add unit totals to overlapping process-sampled history.
- Multi-UID PSS: the optional configuration accepts at most 16 distinct UIDs;
  one UID is selected per due cycle. Only complete memory totals are retained,
  with coverage indicators for incomplete or inaccessible observations.
- Weighted history: a separate previous-value-hold estimate for consecutive
  matching gauge observations at 60, 900 and 3600 second tiers. Covered time is
  split at bucket boundaries. Clock discontinuities, missing series, long gaps
  and cumulative counters do not contribute. Existing retained data is not
  backfilled and irregular sampling is not continuous measurement.
- Hardware: optional independent one-second host counter observations at a
  configured interval, with running coverage. Partial measurements do not
  become complete event totals. This is not continuous hardware accounting.
- Workload network: at most 16 configured exact paths, one per due cycle;
  cumulative IP bytes and interval rates require matching invocation and cgroup
  identities and valid counter continuity. Units without sufficient evidence
  are unavailable, not zero. Socket payload, systemd IP and namespace counters
  remain separate; exclusive network attribution is not guaranteed.

The optional periodic providers are disabled by default and never activate
kernel accounting or change systemd permissions. See the README for configuration.

## Executed qualification

The source-only gate ran as UID 65534 and passed all 224 executable cases:
191 Python, 10 package-contract, six JavaScript, ten native action, one native
network and six native hardware fixture tests. Nine cases were added relative to
0.31.0. The declaration checker covered 2,586 of 2,586 declarations. Native C
compilation with warnings as errors, static syntax/inventory checks, synthetic
benchmarks and live read-only provider benchmarks passed. The gate's exact
outputs are retained in `qualification-evidence-0.32.0/`.

After the full gate, legacy cumulative disk/network byte metrics were explicitly
excluded from the weighted gauge calculation. The existing weighted regression
was extended to exercise this case, and the eight-case accounting completion
suite passed again; see `accounting-final-regression.log` in the evidence directory.
The required Meson inventory is 44 desktop and 42 headless registrations, not
native execution results.

## Outstanding production checks

Meson and Vala are unavailable in the qualification environment. Full desktop
and headless builds, GTK template/runtime behavior, installed binary packages,
live systemd application accounting, real perf and BCC attachment, physical
accelerators, and large-server and external integration qualification remain
outstanding. Fixtures verify counter semantics, identity validation and provider
failure handling; they are not evidence of live server or hardware coverage.
Distribution metadata still requires owner approval. This source release is not
production-qualified.
