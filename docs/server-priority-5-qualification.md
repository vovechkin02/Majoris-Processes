# Server Priority 5 qualification — 0.17.0

## Scope

Added shared local service health and resource accounting, timer and pending job
inventory, inferred cgroup container/VM discovery, optional local Docker, Podman,
libvirt, containerd and machinectl adapters, confirmed unit and runtime controls,
and desktop/CLI integration. See [runtime administration](server-runtime-administration.md)
for usage, authorization, supported targets and explicit limitations.

## Executed checks

| Check | Result |
| --- | --- |
| Python unit and source-contract tests (6 new) | 99 passed |
| Native process and scheduling tests | 9 passed |
| Native network adapter | 1 passed |
| Native hardware adapter fixture tests | 6 passed |
| JavaScript desktop integration tests | 6 passed |
| Debian package contract fixtures | 4 passed |
| Total executed test cases | 125 passed |
| Declaration documentation checker | 2071/2071 |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Python, XML, UI, SVG, policy and JSON syntax | Passed |
| Live helper smoke checks | Four new observation commands returned valid snapshots with explicit unavailable-provider warnings |
| Unconfirmed manager reload | Rejected, exit 1 |

Python tests ran with ResourceWarning promoted to an error. New tests use
mocked command responses and temporary proc/cgroup fixtures; no real service or
container was stopped, restarted or reconfigured. Package contract tests use
synthetic package payloads and test registration inventories, not compiled
application packages.

## Not run

Vala, Meson, GTK4/libadwaita and GLib schema/resource build tools are unavailable.
The 31 full Meson registrations (29 in the headless profile), native Vala code,
GTK management dialog, actual split binary packages, installed authorization,
and live systemd/Docker/Podman/libvirt/containerd/machinectl operations remain
unqualified. No accessible live runtime was present. The installed systemctl
could list some local unit files but could not contact a running manager.

## Remaining scope

- Cgroup candidates are read-only and not verified runtime objects. Containerd
  and machinectl adapters are read-only; Docker/Podman and libvirt provide
  confirmed lifecycle controls, not provisioning. Rootless Docker contexts and
  other users' managers are not discovered.
- Runtime object accounting is cumulative and limited to available fields;
  verified VM-to-host-process association and complete container network
  attribution are not implemented. Workloads remains the detailed rate view.
- Unit details and timers are bounded and searched by unit name; timer time
  fields are raw native values. Manager reload is headless only. Unit and runtime
  state tokens are optimistic; commands may complete asynchronously or remain
  unconfirmed after a timeout. No automatic escalation, force VM reset or retry.
- GUI integration extends Advanced System rather than adding navigation pages.
  Live validation of actual runtime command compatibility remains required.
- Historical service restart incidents, persistent runtime history, terminal UI,
  scalability qualification and distribution license remain outstanding.

Debian native source package assembly and extraction passed; executable build
rules were preserved. This is not binary-package qualification.
