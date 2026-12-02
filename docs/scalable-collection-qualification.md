# Scalable collection and shared monitoring — 0.20.0

## Implemented

- Workload inventory accepts a canonical `--after` path, scoped to the requested
  subtree. Paths are ordered by components, not raw string prefix. Both counter
  observations use the same cursor. `next_after` is null at the visible end.
  Service and timer detail inventories accept an exact unit-name cursor and return
  attempted/remaining candidate counts. These are live pages, not frozen inventories.
- History rotates cgroup pages, visible service states, native service accounting,
  optional device series and local mount/RAID series independently. Cursor progress
  shares the sample transaction and resets when the boot or target settings change.
  Native service accounting samples the same page twice for rates and exposes its
  last attempted unit. Host aggregate series are preferentially retained. Missing
  observations are not zero; threshold alerts require consecutive observations.
- First/Next controls are present on Workloads and advanced service/timer views.
  Grouped process row reconciliation retains compatible sibling identities and child
  models, with replacement when expandability changes or depth reaches 64. New
  snapshots still construct candidate trees. Service, user and workload periodic
  queries now back off after slow observations. Explicit refresh is unaffected.
- File descriptor searches have bounded PID continuation and explicit descriptor
  coverage warnings. The desktop text report advertises the headless continuation.
- Personal monitor snapshots can be reused by opt-in CLI and TUI clients. Files
  are 0600 in a 0700 owned directory, atomically replaced. Clients compare boot,
  effective credentials, group membership, capability fields and kernel namespace
  identities. They fall back to live observation on mismatch or staleness. Process
  snapshot publication is explicitly opt-in and forbidden in system scope. No
  socket, network listener, privilege grant or new dependency is added.

## Usage

```sh
processes workloads --limit 64 --format json
processes workloads --limit 64 --after /system.slice/example.service --format json
processes service-details --limit 32 --format json
processes service-details --limit 32 --after example.service --format json
processes services --accounting-limit 64 --accounting-after example.service --format json
processes find-files /var/log --limit 256 --format json
processes find-files /var/log --after-pid 1234 --limit 256 --format json
systemctl --user start majoris-processes-personal-monitor.service
processes performance --shared --shared-max-age 45
processes tui --shared
```

To publish process snapshots, use a personal service override adding
`--share-processes` to the existing `ExecStart`, or stop the personal service and
run `processes monitor --history-scope personal --share-processes` explicitly.
CLI `list --shared` and TUI `--shared` can then reuse process observations. Same-UID
snapshots are not a security boundary between mutually untrusted programs running
under that UID. The system history and explicit administrator cache commands remain
separate. No management operation uses the observation cache as authorization;
existing PID and target revalidation remains mandatory.

Configure the optional `collection` object in the existing `alerts.json` (personal
or administrator system configuration). For example:

```json
{
  "collection": {
    "workload_path": "/system.slice",
    "workload_limit": 32,
    "service_limit": 64,
    "host_limit": 400,
    "storage_limit": 96,
    "services": ["*.service"],
    "devices": ["disk:*", "network:*", "mount:*", "block:*"]
  }
}
```

The default caps are 48 workloads, 128 service states and accounting targets,
480 host series and 128 mount/RAID series. Smaller per-provider budgets are
allowed. Defaults were adjusted from 64 workloads and 512 host series so the
combined maximum fits the existing 2,048 numeric-series budget even with kernel
and optional accelerator counters. Device and service filters use case-sensitive
shell-style globs; aggregate CPU/memory/swap/pressure measurements are preferred
regardless of device filters. A smaller host budget can rotate even host gauges.
Rotating series may be sparse. Database retention and permissions are unchanged.

## Architecture and standards

No new speculative design-pattern layers were introduced. The existing Observer
contract (`ProcessRow.refreshed`) updates bound cells. Reconciliation owns only
presentation rows and their child stores; no strong reference to the page is
introduced. The CLI uses the existing snapshot protocol with optional additive
cursor/source metadata. SQLite metadata stores progress in the existing schema
without a migration. Prior public action and configuration identities remain
unchanged. Documented declaration coverage is checked by the repository tool.

## Executed qualification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 116 passed (8 new) |
| Native process and scheduling | 9 passed |
| Native network | 1 passed |
| Native hardware ABI fixtures | 6 passed |
| JavaScript desktop integration | 6 passed |
| Debian package contract fixtures | 4 passed |
| Total executed | 142 passed |
| Native C compilation | Passed with -Wall -Wextra -Werror |
| Declaration documentation checker | 2179/2179 |
| Live workload and diagnostic pagination smoke tests | Passed |

The new tests cover nested cgroup pages, out-of-scope cursors, 170 service
candidates including inaccessible records, 600-key rotation, host/device and
service/mount rotation, target validation, transactional duplicate-token handling,
cache reuse/fallback, rejection of system process publication and real procfs
PID continuation. Native C tests operate only on disposable child processes or
fixture libraries. Package tests use synthetic binary archives.

## Outstanding qualification and limitations

Meson, Vala and GTK development tools are unavailable in this environment. The
34 desktop and 32 headless test registrations, new grouped-reconciliation Vala
case, service pairing, GUI pagination and polling changes need target compilation
and runtime checks. No actual binary package, installed service or ISO was tested.

Cross-process reuse currently covers the CLI/TUI, not native desktop readers or
system-wide cross-user IPC. It is a latest-snapshot cache rather than a streaming
collector. Native service discovery, kernel directory/descriptor budgets and
runtime/network inventory limits still bound upstream coverage. Continuation
cannot guarantee completeness if inventories change, are inaccessible or exceed
provider discovery caps; descriptor limits within one PID remain explicit.
Historical device/service rotation only covers candidates exposed by the upstream
providers. No full large-server procfs or GTK benchmark was run. Authorization,
licensing and external Majoris integration blockers remain unchanged.
