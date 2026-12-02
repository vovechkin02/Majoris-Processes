# Workload, runtime and terminal management — 0.22.0

## Scope

This release implements the third supplemental priority on the supplied 0.21.0
baseline. It adds a virtualized, sortable workload page, observed service/cgroup
navigation, verified local rootless Docker and registered nspawn adapters,
best-effort QEMU host association and namespace-scoped network counters,
interactive terminal details and management, lifetime-bound scheduling and a
public diagnostic interface. It preserves existing desktop and headless profiles,
package ownership, authorization policies and private diagnostic storage.

## Executed qualification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 130 passed (6 new) |
| Native process and scheduling tests | 9 passed |
| Native network test | 1 passed |
| Native hardware ABI tests | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package contract fixture tests | 4 passed |
| Total executable tests | 156 passed |
| Declaration documentation checker | 2284/2284 |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Python AST, JSON, XML, UI and SVG syntax | Passed |

The new tests exercise exact process inspection and scheduling command routing,
explicit diagnostic confirmation, live read-only diagnostic JSON decoding,
terminal action staging and cancellation, registered nspawn identity and stale
operation rejection, private rootless socket validation, QEMU UUID association,
and network namespace measurement provenance. Runtime mutation tests use mock
replies, not actual host services or containers. The native regression tests
use disposable children and fixture libraries. Debian package tests use synthetic
payloads. The required Meson registration inventory contains 36 desktop and 34
headless registrations; the package fixtures verify those counts, not the
execution of the complete Meson suite.

## Outstanding verification and decisions

Meson, Vala and the target GTK development stack are unavailable in this
container. Compile both profiles on Debian 13 and run the complete Meson tests.
The compiled-headless test now includes exact inspection and disposable-child
nice and affinity operations. No real systemd, Docker, rootless Docker, nspawn,
Podman or libvirt mutation has been performed. No installed Debian binary or
ISO has been qualified. The sortable workload table displays full paths in
hierarchy order; it is not an expandable tree widget, and resource sorting is
limited to the current page. Service links require observed cgroup data, which
may be absent outside the service accounting rotation. The rootless endpoint
is intentionally conventional and local, with no endpoint override. Registered
nspawn machines support graceful poweroff and reboot only; other nspawn and
containerd management remains outside this pass. VM association is evidence
from visible QEMU processes, not an authenticated PID mapping. Namespace network
counters can include other workloads and are cumulative; continuous per-runtime
rates and graphs are outstanding. Terminal management is runtime-only for
workload and unit-file changes, and process details use the general inspection
section; other sections remain available through CLI. Existing numeric PID and
runtime validation races remain non-atomic and permission dependent.
