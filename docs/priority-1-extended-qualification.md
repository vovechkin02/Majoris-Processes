# Extended Priority 1 qualification — 0.11.2

Baseline: `Majoris-Processes-0.11.1-Priority1(1).zip`. The supplied engineering
standard v1.8 remains authoritative. Stage 12 is not included.

## Implementation and boundaries

| Remaining requirement | Implementation | Qualification boundary |
|---|---|---|
| PID TCP/UDP network accounting | Optional administrator-run BCC collector, cumulative positive socket payload returns keyed by process lifetime | Not wire bytes; misses bypass paths, asynchronous kernel/I/O worker activity, probe losses and unseen short-lived processes. Kernel attachment not tested. |
| Application/user network aggregation | Unique lifetime-keyed socket rates in Processes and Users; separate unit-IP fallback | Current UID only unless administrator runs a provider for another UID; no aggregation of unlike sources or claim of complete coverage. |
| Historical network | Separate payload ingress/egress in schema v5, history columns and CSV | Matching snapshots only; no retroactive or exited-process attribution. |
| NVIDIA process memory | NVML compute and graphics v3 running-process queries, lifetime recheck, conservative per-device deduplication | Driver permission and ABI availability; MIG sub-instance overlap not assumed disjoint. Not combined with DRM buffer memory. |
| NVIDIA historical engines | Adjacent timestamped SM, encode and decode utilization estimates in separate database field and GUI column | Not exact cumulative GPU time; gaps and unknown samples excluded, clock changes rejected. |
| Intel Xe device activity | Read-only DRM hardware-engine query and paired active/total PMU events | Requires driver exposing the documented format and readable perf events. Busiest observed engine, not summed device utilization. |
| Startup CPU and disk | Additional generated-unit discovery and cgroup v2 fallback for readable CPU/IO counters | Cumulative within the graphical login window; not exact startup-duration accounting. Non-systemd or unidentifiable launches remain unavailable. |
| Battery history | Selectable battery charge and signed-power graphs, actual timestamps and gaps, bounded report | Retention/collection must be enabled; no interpolated missing buckets. |

## Engineering decisions

- The optional BCC program uses kernel types and macros instead of GLib types;
  BCC-specific syntax is a bounded language exception. No privileged GUI action,
  automatic service activation, dependency on proprietary headers, or permission
  broadening is introduced. The administrator must explicitly start the installed
  tracing provider. It publishes only byte counters, not payload contents,
  endpoints or commands. The UID-owned snapshot is telemetry, never authorization
  evidence. PID namespace, time namespace and boot identity are validated.
- Map exhaustion invalidates the publication generation. Kretprobe misses may
  not be individually detectable, so all payload statistics are partial
  observations. A stopped or stale provider yields unavailable values.
- Systemd IP accounting continues unchanged. Socket bytes are a different
  measurement, with independent history columns and explicit live source labels.
- The Python collector reuses the native NVIDIA adapter through a private
  installed shared object. No exact activity duration is invented from a single
  utilization sample. All estimated NVIDIA time remains separate from DRM time.
- The Xe UAPI and NVIDIA ABI are based on public interface documentation:
  https://docs.nvidia.com/deploy/nvml-api/latest/api/structnvmlProcessInfo__t.html
  and https://www.kernel.org/doc/html/latest/gpu/driver-uapi.html. Xe PMU formats
  are checked against the exposed sysfs metadata before opening events.
- Startup detection stays conservative; it does not rewrite existing desktop
  entries or enable global accounting. Explicitly retained generated unit
  observations are accepted only with valid invocation identity and activation
  time. Storage I/O may include stacked devices; these are observed cgroup totals.
- No license decision was made on behalf of the repository owner.

## Checks executed in the container

| Check | Result |
|---|---|
| Native process operation regression | 6 passed |
| Native address adapter | 1 passed |
| Native hardware ABI fixture / invalid-device checks | 5 passed |
| New payload, startup and vendor accounting tests | 4 passed |
| History regression | 11 passed |
| Previous resource-accounting regression | 7 passed |
| Diagnostics regression | 7 passed |
| Source contract regression | 14 passed |
| Desktop graph-model regression | 3 passed |
| Total executed tests | 58 passed |
| Native application adapters and helper (GCC, warnings as errors) | Passed |
| Python and XML syntax | Passed |
| Declaration documentation checker | 1358/1358 recognized declarations |
| Vala/GTK/Meson compilation and native GUI tests | Not run: development tools unavailable |
| BCC compilation, attachment and traffic integration | Not run: BCC unavailable |
| Physical NVIDIA, Xe, i915 and live systemd qualification | Not run |

## Required target checks

Build and run the full Meson test suite on Debian 13. Test the installed helper
and GUI protocol with a backup copy of a v1/v2/v3 database. Verify the history
service retains old data and labels socket and IP measurements separately.
Verify a known TCP and UDP transfer using a disposable same-UID process in a
controlled test environment; compare observed payload returns, test stale
snapshots, PID reuse, provider restarts, inaccessible data, and zero versus
unavailable. Test BCC probe attachment and overhead on the actual target kernel
before enabling it in production. Do not broaden kernel or Polkit permissions
merely to force a reading. Exercise NVIDIA memory and timestamped history with
actual hardware and Xe on supported drivers; compare engine ratios against
independent tooling. Test multiple batteries, missing values, signed power,
retention and startup records from both running and exited generated units.

Full relevant Priority 1 coverage is not claimed. Exact application launch
intervals for every XDG startup mechanism, complete packet/payload attribution,
and comprehensive driver-specific GPU accounting remain limitations.
