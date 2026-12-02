# Historical monitoring and system health — 0.21.0

## Scope

This release builds on 0.20.0 and adds selected-series charts, retained collector
heartbeats and sampled uptime, observed boot changes and monitoring-gap events,
automatic service restart counter observations, sustained carrier-unavailable
alerts, opt-in classified kernel warnings, personal health configuration editing,
new personal health notifications and systemd boot timing diagnostics. See the
[history guide](server-history.md) for usage, interpretation and authorization.

The existing SQLite schema, personal App History, system monitor authorization,
headless build profile and split packages are preserved. The configured workload
limit is an upper bound: the effective page is reduced to reserve room for new
health series within the existing 2,048-series cap. At default budgets it is 41
workloads, or 33 with vendor health enabled; pages continue rotating.

## Executed qualification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 124 passed (8 new) |
| Native process and scheduling tests | 9 passed |
| Native network adapter tests | 1 passed |
| Native hardware ABI fixtures | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package contract fixtures | 4 passed |
| Total executed tests | 150 passed |
| Declaration documentation checker | 2248/2248 |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Python, JSON, GTK XML and SVG syntax | Passed |
| GSettings schema compiler | Not run; executable unavailable |

The 8 new tests cover exact series identity and missing buckets, transactional
heartbeat and boot/gap events, journal privacy and cursor handling, administrative
link state, restart counters, private configuration validation and atomic writes,
boot timing and real helper/CLI routing. Native tests use disposable children and
fixture libraries. Package tests use synthetic payloads; they do not establish
binary package installation. The Meson inventory includes 35 desktop and 33
headless registrations, including the new test group.

## Outstanding checks and deliberate limitations

Meson, Vala and GTK development tooling are not available in this environment.
The new chart, editor and desktop notification reader have not been compiled or
run. Native binaries and installed monitoring services require Debian 13
qualification. Verify personal rule editing, plotting and notification delivery
with the user monitor running, then verify permissions and behavior on a disposable
headless server. Live systemd restart and carrier transitions and journal access
must be tested on an authorized target; no production services or interfaces were
modified. Do not claim production readiness from the fixture results.

Charts show one exact series at a time and at most 20,000 returned buckets; they
do not provide multi-resource overlays or calculate time-weighted utilization.
Heartbeats establish observed coverage, not uptime or a downtime SLA. The
journal collector is opt-in, current-boot, visible-tail based and does not retain
raw messages. It cannot recover overwritten, inaccessible or unobserved records.
Restart counters can reset; sparse observations can miss intervening changes.
Link alerts describe observed carrier on administratively up interfaces, not a
confirmed hardware failure. The editor uses validated JSON rather than a form per
rule; system settings and system history remain administrator-managed. Personal
notifications summarize recent retained events while the opted-in desktop monitor
is running; legacy live CPU/pressure rules remain separate. No new network listener,
privileged helper or mandatory dependency is introduced. Licensing and external
Majoris integration remain unchanged.

Debian native source package construction and extraction also passed.
