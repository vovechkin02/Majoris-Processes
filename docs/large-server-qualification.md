# Large-server collection and runtime monitoring — 0.25.0

## Implementation

This release extends the supplied 0.24.0 baseline without changing the existing
sample database schema, snapshot version, default collection settings, runtime
permissions, or installed CLI paths. New collection options are opt-in.

| Area | Implementation |
| --- | --- |
| Network | Deterministic live socket and namespace continuation, exact namespace targeting, owner cgroup context |
| Runtime | Adapter and target continuation, explicit local adapter selection, identity revalidation after measurement |
| Proportional memory | UID and cgroup subtree filters, numeric PID continuation, UID/service/workload/application-scope groups |
| Runtime history | Optional rotating verified runtime execution/cgroup identities, host memory/tasks/CPU/I/O, distinct guest counters, namespace-qualified traffic |
| Desktop performance | Same-user private cache reuse, source and age indication, live fallback, no raw baseline or mutation reuse |
| Lifecycle | Containerd verified task pause/resume; nspawn exact registered scope freeze/thaw, in addition to existing graceful controls |

The Advanced System page has First/Next navigation and explicit namespace,
runtime, UID, cgroup and PSS grouping controls. The Performance preference is
disabled by default. The CLI returns `next_after` in JSON; text output prints
it to stderr. Repeat the original command with `--after` and unchanged filters.
Socket and runtime continuations are opaque strings; PSS continuation is a
numeric PID. For large PSS queries, use `--scan-limit` to constrain page cost;
process counts and PSS values refer to the page, not a complete host snapshot.
Groups named application-scope identify systemd app scopes and are not inferred
from executable names or matched to desktop IDs.

For runtime history, merge the following fields into the existing `collection`
object of the personal or administrator health configuration:

```json
{
  "runtime_history": true,
  "runtime_adapter": "docker",
  "runtime_limit": 8
}
```

The adapter is selected explicitly, and no vendor runtime commands run for
history unless enabled. Existing runtime authorization remains unchanged.
History uses a maximum of 128 runtime series per cycle, 16 per object and
8 inspected objects by default. Execution identity includes boot, runtime,
exact target, process lifetime and pinned cgroup device/inode. Rates compare
same-identity cumulative observations within one hour; missing, reset or
precision-unsafe counter deltas are not fabricated. Rates use the history
cycle timestamp, so slow/sparse runtime queries are approximate interval
averages. Guest CPU and memory measurements remain distinct from host cgroup
measurements. A bounded non-loopback namespace interface can contribute
explicitly shared network measurements; these can overlap with other runtime
rows and must not be summed as exclusive container traffic. Interface and
block-device membership changes can limit rate accuracy. Process cgroups on
socket owners are observed context, not authenticated socket ownership.

The GTK Performance adapter invokes the fixed installed CLI path with
`performance --shared-only --format json`. The CLI enforces existing private
file, owner, boot, credential and namespace checks. A stale, malformed or absent
cache falls back to live collection. Cache data never enters the coordinator's
raw rate baseline and does not authorize process actions. Repeated timestamps
are not appended as new graph samples. Enable the preference only when the
personal monitor is running. A cache with a different security context is
intentionally rejected. Process table reuse is not implemented because the
current flat headless schema lacks desktop grouping, raw process/graphics
measurements, and other native fields. No streaming IPC service is added.

Containerd controls require the fixed local socket, exact namespace/task,
visible stable PID lifetime and matching current task state. Only pause and
resume are exposed; there is no task creation, deletion, force kill or remote
endpoint. Registered nspawn pause/resume validates the exact machine scope,
leader lifetime and freezer state before systemctl freeze/thaw. Start of an
unregistered machine and arbitrary scope controls are intentionally absent.
The existing optimistic identity guard is not an atomic runtime transaction.
Upstream command references: https://github.com/containerd/containerd/blob/main/cmd/ctr/commands/tasks/pause.go
and https://www.freedesktop.org/software/systemd/man/257/systemctl.html.

## Qualification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 153 passed (8 new) |
| Native process and scheduling tests | 10 passed |
| Native network test | 1 passed |
| Native hardware ABI fixture tests | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package contract fixture tests | 4 passed |
| Total executed tests | 180 passed |
| Declaration documentation checker | 2378/2378 |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Python, JSON, XML, UI and SVG syntax | Passed |
| Live read-only connection and PSS smoke tests | Passed |

The additional Python tests cover socket and namespace continuation, UID and
cgroup-targeted PSS, continuation beyond 128 runtime targets, verified lifetime
and reset-safe rate behavior, containerd state/lifetime validation, nspawn scope
validation, CLI forwarding and cache-only failure. The existing native snapshot
coordinator suite includes a new Vala decoder case that has not been run.
The required registration inventory contains 39 desktop and 37 headless tests.
Package-contract fixtures check the payload and required registration inventory,
not installation or execution of the complete Meson suite.

## Remaining limits and verification

Meson, Vala, GTK and GSettings compilation tooling are unavailable here. Build
both Debian 13 profiles and run their complete suites; verify the new GUI
filters, cache reuse and cancellation, real runtime history and permitted
lifecycle operations on disposable workloads. Do not activate the optional
privileged BCC collector without its prior qualification. No live containerd,
nspawn, Docker, Podman or libvirt mutations were performed. No installed Debian
binary or ISO was qualified.

Live pages depend on bounded PID/namespace discovery, procfs read caps and
provider deadlines. They cannot guarantee exhaustive coverage of rapidly
changing, inaccessible or very large inventories. The runtime page limits
expensive details to 128 targets per invocation; containerd namespace discovery
is capped. PSS uses up to 4096 eligible processes per page and 262144 discovery
entries; missing/changed processes are not treated as zero. There is no frozen
snapshot across pages, persistent PSS history, exact desktop-application PSS
attribution, or proof of exclusive container network traffic. Runtime history
is page-based and only includes verifiable execution lifetimes; absent rows
or unavailable measurements remain unknown. No continuous per-runtime streaming
collector or separate runtime dashboard is added; existing System History
plots retained runtime metrics. Native process-table cross-process reuse and
full runtime provisioning remain outstanding or intentionally out of scope.

Debian source package construction and extraction passed (unsigned source package).
