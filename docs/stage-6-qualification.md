# Stage 6 qualification — 0.6.0

## Implemented scope

- System and current-user manager enumeration over native systemd D-Bus;
  loaded units and installed unit files are merged by name, with independent
  runtime and persistent startup states. Services are the default view; all
  units, sockets, timers and mounts are available through filters.
- Search, deterministic sorting (unavailable numeric values last), resizable
  and reorderable columns, scope changes, explicit and periodic refresh,
  selection preservation within a manager and unavailable-manager reporting.
- Main PID, unit-wide memory and CPU delta (percent of one logical core), where
  counters and a matching activation/lifetime are available. Go to process
  navigates to Details using a cgroup-checked process identity.
- Explicitly confirmed start, stop, restart, reload, enable, disable and reset
  failed-state requests; optional interactive authorization is delegated to
  systemd's existing policy. No application elevation or new privileged helper.
- Read-only service properties, dependency relationships, installed configuration
  and drop-ins, and recent scoped journal output. Reads are performed on demand.

## Checks performed in the development container

| Check | Result |
|---|---|
| Native C helper and three shared adapters, including NVML fixture, compiled with `-Wall -Wextra -Werror` | Passed |
| Restricted process operations and clock conversion | 6/6 passed |
| Local network adapter | 1/1 passed |
| NVIDIA ABI fixture | 1/1 passed |
| Python source-contract tests | 9/9 passed |
| Declaration documentation checker | 680/680 recognized declarations documented |
| Python and XML parsing | Passed |
| Full Vala/Meson/GTK build and new Vala tests | Not run: required toolchain unavailable |
| Real system/user manager queries, job execution and Polkit | Not run: systemd is not PID 1 in this container; no real manager qualification |
| GTK template instantiation and interaction | Not run: toolchain unavailable |

The documentation checker checks recognized declarations, not exhaustive language
semantics or documentation quality. Native regression results do not establish
Vala compilation or systemd compatibility. No live host service was mutated.

## Limitations and follow-up

- Enumeration and resource reads are best effort and non-atomic. Each collection
  retains at most 5,000 units and queries at most 256 active services within a
  six-second accounting budget plus an in-flight property call. Large hosts may
  have only an alphabetical subset of active services sampled. Inactive,
  unsupported or unreadable counters are unavailable, never fabricated as zero.
- CPU rate requires comparable main-process observations, so some unit-wide CPU
  data is intentionally unavailable (e.g., services with no main PID or hidden
  procfs). Memory is the manager's cgroup accounting, not the sum of RSS. CPU can
  exceed 100% and is not normalized by total logical CPUs. Startup state is based
  on listed unit files; transient units and aliases may lack a file state.
- The current user manager is accessed through the session bus. No arbitrary
  other-user manager, remote host, or separate machine manager is accessed.
- Jobs use fail-on-conflict mode. The return value confirms queuing only, not job
  completion; the next scan displays observed state. There is no JobRemoved
  subscription, wait-for-completion workflow, automatic retry, or rollback.
  Enable/disable requests affect persistent files; they do not start or stop a
  service. If the subsequent daemon reload fails, the preceding file request is
  reported separately. Systemd's actual policy and unit restrictions prevail.
- Dependency inspection is for loaded units; unloaded units expose installed
  configuration instead. Configuration and logs are plain text, not an editor,
  dependency graph, continuous journal tail or historical activation selector.
  Output is limited to 256 KiB raw input (escaping can expand it), at most 100
  requested journal entries, and a 12-second inspection timeout. Permission
  failures are displayed; no elevated log/configuration access is attempted.
  Sensitive configuration or log data may be visible to the current user; it is
  not automatically persisted or logged by Processes. Clear-on-hide is not a
  secure erasure guarantee.
- Navigation to a service's main process is implemented. Reverse navigation from
  arbitrary processes to service units and explicit final-job result tracking
  are not implemented. Existing Stage 2–5 limitations remain applicable.

## Qualification on Debian 13

```sh
meson setup build --prefix=/usr
meson compile -C build
meson test -C build --print-errorlogs
```

Use a disposable VM with both system and current-user managers and an active
Polkit agent. Create test-only services and a timer with harmless commands; do
not operate on login, storage, networking or security services. Compare the
service list and persistent unit state against `systemctl list-units --all` and
`systemctl list-unit-files`, and repeat with `systemctl --user`. Verify resource
values against `systemctl show UNIT -p MainPID -p CPUUsageNSec -p MemoryCurrent`,
including first sample, inactive units, missing accounting and service restart.
Exercise scope changes during a slow scan, close/reopen the page, filter and sort,
open the inspector and switch rapidly between sections. Confirm a denied journal
read and bounded output without elevated access. Verify the main-PID navigation
with a live and an exited/restarted fixture. Test start/stop/restart/reload,
reset-failed, enable/disable and cancellation/denial of authorization on the
fixtures only. Check queued versus completed state and the separate reload-error
message. Confirm the page behaves safely with no systemd manager available.

References for the wire and behavior contracts:
- https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.systemd1.html
- https://www.freedesktop.org/software/systemd/man/latest/systemctl.html
- https://www.freedesktop.org/software/systemd/man/latest/journalctl.html
