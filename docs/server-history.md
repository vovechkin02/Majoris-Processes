# Persistent system history and health monitoring

## Activation and access

The optional `majoris-processes-monitor` package installs two disabled services.
Choose the personal service on a consumer desktop, or the system service on a
server. Neither starts during installation. The existing user App History service
and database are unchanged.

```sh
systemctl --user enable --now majoris-processes-personal-monitor.service
processes system-history --search memory --since-hours 24 --resolution 60
processes system-events
processes metrics --format prometheus
systemctl --user disable --now majoris-processes-personal-monitor.service

sudo systemctl enable --now majoris-processes-system-monitor.service
sudo processes system-history --scope system --search workload --format csv
sudo processes system-events --scope system --since-hours 168
sudo processes metrics --scope system --format prometheus
sudo systemctl disable --now majoris-processes-system-monitor.service
```

The desktop Advanced System selector includes System History, System Events and
System Diagnostics. Select a history scope, period and resolution, then search by
resource or metric. The table shows sample means, coverage counts and extrema in
selected-row details. Personal history is the default. A restricted system database
is readable only by its owner or an authorized administrator; the GUI never
escalates privileges. A normal desktop user cannot read the system service's private
history. Use personal history or an authorized CLI export instead. Neither service
exposes a socket or HTTP endpoint. Exported metrics can be consumed by an existing
monitoring agent operating under appropriate authorization.

For a one-shot personal observation without installing a service:

```sh
processes monitor --history-scope personal --once
processes system-diagnostics --journal --format json
```

The optional vendor health query is enabled explicitly with `--vendor-health` on
`monitor` (or via a local service override). It uses the existing bounded NVIDIA
utility and sysfs provider. It is not required for ordinary host measurements.

## Storage and collection

The personal database is under `$XDG_STATE_HOME/majoris-processes/system-history`
(default `~/.local/state`). The system database is in systemd's private
`StateDirectory=majoris-processes-system` (`/var/lib/majoris-processes-system`).
Both directories are 0700 and database files 0600. The system monitor runs as a
DynamicUser without elevated capabilities. Only numeric resource observations,
resource identities, sample times and health transitions are retained, not command
lines, environment values, socket endpoints, raw journal messages or credentials.
Workload names and device identities can still be sensitive, so no shared read
access is granted automatically.

The monitor reuses the native performance snapshot and existing workload, service
and advanced-system providers. It records host CPU, memory, swap, PSI, disks,
interfaces, GPU/accelerator/power/battery gauges and supported hardware counters.
It retains visible cgroup CPU, memory, I/O, tasks, pressure, throttling and OOM
observations and sampled service failure state, CPU and memory. Mount pressure (capacity unavailable to unprivileged users, including reserved blocks), inodes,
RAID degradation, host OOM, EDAC and selected network counters are included.

Each cycle is serialized; an exclusive writer lock prevents duplicate collectors
within a scope. The existing private latest snapshot remains available. History
uses SQLite transactions, a separate versioned schema and four independently
aggregated resolutions:

| Bucket | Default retention |
| --- | --- |
| 5 seconds | 24 hours |
| 60 seconds | 7 days |
| 900 seconds | 90 days |
| 3600 seconds | 365 days |

Buckets retain count, sample sum, minimum and maximum. Means are sample-weighted,
not time-weighted. The default 30-second sampling interval does not produce a sample
in every five-second bucket. Workload identities include boot and cgroup identity;
host/device observations are separated by boot. Missing values are omitted, not
zero-filled. Parent cgroups overlap descendants and must not be summed. CPU quota,
GPU and device gauges retain their provider-specific units and semantics. Cumulative
counters in history are observations, not rates or sums of events.

The configured maximum budgets are 48 workloads, 128 service states, 480 host metrics, 128
mount/RAID metrics and 2048 total numeric series per cycle. The workload page
is automatically reduced to reserve capacity for restart, carrier and heartbeat
series (41 workloads at default budgets, or 33 with vendor health enabled). Workload, service
state, native service accounting, device and mount observations rotate through
visible candidates. Cursor progress is committed with history. See
[collection settings](scalable-collection-qualification.md). Collection can take longer than the
requested interval; observations within a cycle are staggered. Providers may be
unavailable and coverage is reported. The database has a 256 MiB SQLite page limit;
old fine buckets are evicted first when approaching the cap, so actual retention can
be shorter. Temporary rollback journals may require additional disk space. Retained
incidents are limited to 10,000. No separate daemon or external database is needed.

## Alerts

The system service reads `/etc/majoris-processes/alerts.json` if present; the personal
monitor reads `$XDG_CONFIG_HOME/majoris-processes/alerts.json` (default `~/.config`).
Use `--alert-config PATH` to select an alternative local file. Configuration is
validated on every collection cycle. If a config has no `rules` key, defaults apply;
an explicit `rules` array replaces defaults, and an empty array disables alerts.
Default thresholds are Majoris policy, not hardware safety guarantees. For example:

```json
{
  "retention_seconds": {"5": 86400, "60": 604800, "900": 7776000, "3600": 31536000},
  "rules": [
    {"id":"cpu-busy","resource":"cpu","metric":"Utilization","above":90,
     "recover":80,"seconds":120},
    {"id":"memory-low","resource":"memory","metric":"Available","below":536870912,
     "recover":1073741824,"seconds":60},
    {"id":"host-oom","resource":"host","metric":"OOM kills","counter":true}
  ]
}
```

Resource matching is exact or a trailing `*` prefix. Metrics match exactly. An
`above` or `below` rule uses an inclusive threshold, a distinct recovery threshold
and sustained duration. Gaps beyond three sample intervals reset pending durations;
missing observations never resolve active alerts. Counter rules emit only observed
increases within the same resource lifetime, with the first reading as baseline.
The database persists transitions and suppression across collector restarts. Events
are also written as escaped structured lines to the service's standard error/journal.
Counters can represent the same OOM incident at different cgroup hierarchy levels;
these are not unique incident counts. Default alerts cover CPU/memory/PSI/swap,
storage latency, mount capacity/inodes, RAID degradation, failed services, thermal
and GPU memory pressure, network errors, OOM, EDAC and supported GPU ECC counters.
Other rules can target collected metrics. Full systemd restart counters, active
notification delivery to external infrastructure, and exhaustive kernel error history
remain future work. Existing desktop notifications remain unchanged.

## Diagnostic reports

`system-diagnostics` includes kernel release, uptime, memory and pressure, PID/thread
and file-handle capacity, protocol/socket counters, storage and inode usage, RAID and
EDAC counters, and a bounded failed-service list. `--journal` optionally classifies
up to 200 visible current-boot kernel warning records into OOM, storage and hardware
categories; heuristic counts are not a complete incident log and original message
contents are never returned. No elevation is attempted. Unsupported or unreadable
observations remain unavailable. JSON and CSV are supported for reports.

## Architecture and qualification

`history_monitor.py` coordinates existing collector adapters; `system_history.py`
owns persistence and query contracts; `health.py` owns policy and state transitions;
`system_diagnostics.py` owns bounded reports. These are cohesive modules, not a new
parallel monitoring stack. The existing CLI and GTK observation table consume the
same helper contract. The persistence layer is a narrow facade; no artificial
GoF hierarchy or global service locator was introduced. See the current
[qualification report](server-priority-4-qualification.md).

## Historical monitoring and health completion (0.21.0)

In Advanced System, choose System History or Monitoring Availability, select a
row, and use **Plot selected series** to load exact retained buckets. The chart
keeps boot/lifetime identities and units separate, shows the sample mean with
minimum/maximum ranges, and never bridges missing buckets. Select a coarser
resolution for long intervals. All series returns to the broad search.

```sh
processes system-availability --since-hours 168 --resolution 900 --format json
processes system-history --series-resource cpu --series-metric Utilization \
    --series-identity BOOT_ID --series-unit % --format json
processes boot-diagnostics --format json
processes health-config --format json
```

Monitoring availability describes committed observations, not a continuous uptime
SLA. Host uptime is sampled. Observed boot changes and gaps longer than three
configured intervals are stored as events when a subsequent cycle commits.
Missing observations cannot distinguish power-off, monitoring suspension, access
failure or overload. Historical records predating this version have no heartbeat.

Default rules report observed increases in systemd NRestarts and sustained
carrier-unavailable states for administratively up non-loopback interfaces.
The restart counter can reset and is not an exhaustive crash-loop history.
Disconnected wireless interfaces may legitimately report no carrier. Visibility
and sparse sampling limit detection; missing observations are not recovery.
Existing explicit rule arrays are not overwritten with new defaults.

Set `collection.kernel_events` to `true` to enable classified kernel journal
warning retention. The collector uses only the most recent 200 visible current-
boot warnings, baselines on first observation, and commits hashed cursor progress
with events. If the cursor disappears it records a coverage warning and rebaselines
without replay. No raw messages are stored. Access restrictions are not relaxed.

Personal Health Rules is a validated JSON editor for the personal configuration
file. Saving requires confirmation; invalid JSON/rules do not replace the file.
System rules remain administrator-managed. The monitor loads changes on the next
cycle. Changing the rule set resets existing threshold/counter baselines. The
existing resource-notifications and background-monitoring opt-ins control desktop
notifications for newly retained personal incidents; CPU and memory-pressure
notices continue through the existing live engine. The personal monitor must be
running to produce persistent incidents. No historical notifications are replayed
on startup. The notification reader polls a bounded recent window; high event
volume can cause notifications to be summarized or missed.


### Retained incident reconciliation (0.27.0)

`processes system-events --include-incidents --format json` adds a compact
summary of all retained active threshold states from the same read transaction
as the event page. The digest covers rule, resource and lifetime. The desktop
updates its active summary when an incident recovers or is removed from retained
state, and withdraws it when no unsuppressed states remain. Informational
counter and kernel events are delivered separately. Missing measurements do not
prove recovery; unavailable history queries leave the previous notice unchanged.
Custom service failure rules can now retain inactive-service recovery candidates
when those services remain visible. No new system history authorization is added.


## Exact comparison, targeted health and optional PSS history (0.28.0)

Staged historical comparisons request up to four distinct exact series with
one source unit and one resolution. The single database read transaction gives
each selected series an independent fair share of the total row budget, so a
frequent series cannot exclude another series. Missing buckets are not filled;
missing selections and per-series truncation are reported. For example, using
the observed identity and metric names returned by a history query:

```sh
processes system-history --since-hours 24 --resolution 60 --limit 10000 \
  --compare-series '["cpu","Utilization","BOOT_ID","%"]' \
  --compare-series '["memory","Utilization","BOOT_ID","%"]' --format json
```

The existing single-series options remain unchanged. Comparison identities are
not patterns; searching the broad inventory and staging a row can be repeated
before loading a comparison. Availability comparisons are restricted to monitor
series. If the response or SQL deadline is exceeded, narrow the period or
choose a coarser resolution.

Health rules with exact `workload:/PATH` resources (no trailing wildcard)
receive dedicated cgroup observations independently of the rotating history page.
Up to four distinct canonical paths are sampled per committed cycle, with a
four-second deadline per helper call. Since 0.30.0, a persisted circular cursor
advances through all exact targets, including unavailable targets; the last page
wraps to use the remaining budget. At most four targets are still sampled every
cycle when four or fewer are configured. Larger sets receive a dedicated attempt
within `ceil(target_count / 4)` committed cycles, assuming a stable configuration.
Wildcard rules continue to use ordinary rotating observations. Only a returned
exact matching path is used; missing samples do not prove recovery. Sustained
thresholds still require consecutive observations no more than three configured
intervals (or 15 seconds, whichever is greater) apart. Large target sets and
slow cycles may exceed that continuity budget. No threshold is weakened to
force an alert, and the provider is not a real-time alert service.

When a single measured cgroup identity at a path proves same-boot replacement,
0.30.0 removes obsolete threshold and counter baselines for that path. Active
obsolete episodes produce an `ended` event with a null value and a replacement
detail, not a `recovered` event. Historical measurements and events are preserved.
Absent, malformed or conflicting observations cannot establish replacement;
conflicting or malformed workload observations are not evaluated for thresholds.
The existing active-incident summary automatically updates or withdraws the
corresponding desktop notification.

Optional periodic proportional-memory history is configured in the existing
personal `alerts.json` or administrator system-monitor configuration. Merge
these keys into `collection`; retain existing rules and collection preferences:

```json
{
  "collection": {
    "pss_history_uid": 1000,
    "pss_history_interval": 300,
    "pss_history_scan_limit": 1024
  }
}
```

The UID defaults to null (disabled). The interval is 30–3600 seconds and the
eligible-process budget is 1–4096 (default 1024). This adds at most one bounded
PSS query per due cycle, not a continuous sampling service. PSS history retains
observed process counts, unavailable counts, unclassified identities, and visible
scan coverage; the `Observed proportional memory` gauge is only stored when the
visible UID scan is complete and nonempty. A truncated page is never added to
another page to synthesize a point-in-time total. An empty or inaccessible scan
produces a warning rather than a zero gauge. The gauge is scoped to the observed
UID and boot; hidden processes or concurrent changes cannot be guaranteed absent.
The cycle timestamp is used consistently with other history measurements. The
existing database schema, retention and permissions are unchanged. Latest rows
keep their previous timestamps after incomplete cycles; inspect their age before
using them. PSS collection requires existing `smaps_rollup` access and may be
unavailable under the restricted system monitor. No new privileges are granted.


## Measurement semantics and sustained alert scheduling (0.34.0)

The history query envelope retains its existing schema version and series keys.
Each history or latest observation row additionally contains `measurement_kind`:
`gauge`, `rate`, `cumulative-counter`, `interval-counter`, `interval-sample`, or
`unknown`. The provider/metric/unit catalog in `measurement_catalog.py` is the
single classification contract; explicitly typed counter units are cumulative.
The weighted reader and writer use the same eligibility predicate, including
legacy runtime byte counters and dynamic namespace/interface series labels.
Only recognized gauges and rates in the previous weighted-unit scope are
integrated. Existing invalid derived buckets are filtered even for read-only
legacy databases and exact comparison queries before response limits apply.
Raw samples, latest values, identities and valid weighted buckets are preserved.

For exact workload targets, persisted alert state supplies continuity deadlines
for sustained pending and active episodes in the current boot and rule set.
The collector first selects up to three impending deadlines, then fills the
remaining four-query page from a circular cursor. This reserves at least one
fair discovery slot when the inventory exceeds the per-cycle budget. Repeated
failed attempts are deprioritized behind unattempted threatened episodes.
The cursor and attempt timestamps are committed atomically with the collection.
A missed pending deadline cannot establish continuous violation; an active
incident remains until observed recovery, replacement or existing expiry.
Immediate and counter rules still receive rotating observations. Wildcard rules
retain the existing rotating history coverage. The nominal cycle duration and
last observed cycle spacing inform the coverage warning; no real-time scheduling
guarantee is asserted. Overloaded schedules and missing rule measurements are
reported in the existing collection warning rather than relaxing the alert
continuity contract or expanding the privileged monitoring surface.


## Optional accelerator history (0.36.0)

In the existing personal or system monitor configuration, set:

```json
{"collection":{"accelerator_history":true,"accelerator_history_vendor":true,"accelerator_history_interval":300}}
```

Both opt-ins default to false. Vendor queries are not necessary for Intel VPU
sysfs observations; the vendor flag additionally permits NVIDIA utility calls.
The separate existing `--vendor-health` flag retains its health-counter behavior.
The scheduler reserves at most 128 rotating accelerator series per due cycle and
reuses an accelerator query if both optional collectors are due. Failed attempts
are recorded, not retried in a tight loop. Device evidence is bound to boot and
physical device/driver identity or link endpoints. Unknown or unclassified values
are omitted. Use `processes system-history --search nvlink` or `--search accel:`
with the intended history scope. In the desktop System History page, search and
pin the exact series. Time-weighted rates are sample-and-hold estimates across
covered intervals, not continuous traffic totals. Cumulative counts are excluded.


### NVLink identity consistency (0.37.0)

Both optional vendor-health and accelerator-history collection now retain
NVLink error counters using the same `events` unit and boot-qualified endpoint
identity. The existing history writer deduplicates identical series in a cycle.
Unverified raw errors are visible in live observations but are not persisted.
Older vendor-health records remain available under their original `counter`
unit and boot-only identity; they are not merged or retroactively relabeled.
Endpoint replacements begin separate series. Errors remain cumulative counters
and do not enter time-weighted history. Other vendor-health counters retain
their existing contracts.

## Extended specialist history (0.38.0)

When `perf_history` is enabled, the optional `perf_history_targets` list
replaces the default host selection. For example:

```json
{"collection":{"perf_history":true,"perf_history_interval":300,"perf_history_targets":[{"kind":"host"},{"kind":"cpu","cpu":2},{"kind":"pid","pid":1234,"start_ticks":"987654","boot_id":"11111111-2222-3333-4444-555555555555"},{"kind":"cgroup","path":"/system.slice/example.service"}]}}
```

Use the exact PID and start ticks from a live process observation and the
boot ID from `/proc/sys/kernel/random/boot_id`; this example is not a live
target. PID targets from a different boot are skipped. Each due cycle attempts one of at most sixteen distinct
targets in configured order. Failed attempts advance the cursor. The revisit
interval is at least the configured interval multiplied by target count, and
can be longer if monitoring is delayed. The existing ten-series reservation
and six-second helper timeout are retained. Host series remain compatible;
other targets are retained under `hardware:cpu:N`, `hardware:pid:PID:TICKS`
and `hardware:workload:PATH`, with boot-qualified target evidence. Process
selection explicitly stores the requested PID/start ticks and cgroup selection
stores the requested path in the private configuration/history. No process
command line is collected. The process must still have the same lifetime,
and cgroup/CPU evidence must remain unchanged across the sample. Kernel
permissions are unchanged. No automatic retargeting of a reused PID occurs.

XDNA client allocation sums and visible-client counts, QAIC observed channel
counts and Gaudi clocks join the optional accelerator rotation. XDNA client
IDs and client busy counters are live-only. The visible-client/channel gauges
are not eligible for time-weighted integration: coverage and population can
change. Missing readings are not zero. No universal driver availability or
physical utilization claim is made.

## Shared personal storage and targeted counter validation (0.39.0)

The `majoris-processes` state directory is the shared private boundary for App
History and the `system-history` and `exit-history` child directories. Existing
application-owned directories must be owned by the caller and have no group or
other permissions. The shared parent and each history leaf must be real
directories, not symlinks. Missing directories are created with mode 0700 by
writers; read-only System History and exit-history queries never create storage.
The XDG state base and its ancestors are not modified or required to be private.
The fixed systemd DynamicUser directory retains its existing resolved-path and
root-reader exception. Existing incorrectly configured personal directories
are rejected; no automatic chmod, chown, or data relocation is performed.

The fixed `perf stat -x ';'` aggregate CSV parser accepts known event rows with
an empty unit, numeric nonzero runtime and valid running percentage. Cgroup
rows must explicitly identify the requested group after the event field, before
the runtime and coverage fields. Absolute and nonnumeric relative labels are
accepted. Bare numeric relative labels are ambiguous with unscoped runtime and
are withheld. Host, single CPU and PID queries use the aggregate unscoped
layout, with targeting enforced by the invocation and existing lifetime checks.
Duplicate event occurrences and oversized output are rejected, even when an
otherwise valid counter is present. Missing or unsupported layouts produce
coverage warnings rather than a fabricated value or an incorrectly labeled row.
Live driver/version qualification remains necessary; fixtures are not live perf
captures.
