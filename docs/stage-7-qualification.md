# Stage 7 qualification — Users

Version 0.7.0 extends the supplied Stage 6 project. The Stage 7 scope is the
Users page, logind user/session discovery and management, visible process resource
accounting, properties, and navigation to the existing Details page.

## Verification in the implementation environment

| Check | Result |
|---|---|
| Native helper and adapters, GNU C11 with `-Wall -Wextra -Werror` | Passed |
| Native process action/clock tests | 6 passed |
| Network address adapter | 1 passed |
| Optional NVML ABI fixture | 1 passed |
| Python source contract tests | 10 passed |
| Python AST and XML syntax checks | Passed |
| GLib runtime parsing of new GVariant fixture literals | 5 passed (literal validation only) |
| Declaration documentation checker | Passed (793/793 checked declarations) |
| Meson, Vala and GTK compilation | Not run; development tools/headers absent |
| Vala model and GUI integration tests | Not run |
| Live logind or Polkit operations | Not run; PID 1 is supervisord, not systemd |

No real login or session was terminated or otherwise modified during verification.
The Vala tests exercise synthetic login-list and property dictionaries and process
samples; they require the target toolchain. No test success is inferred from source
inspection alone. Previous stage qualification limitations still apply.

## Known limits and design decisions

- `ListUsers` includes lingering users and users in transitional states; it is
  not an enumeration of every local account. Sessions are logind-visible only.
  Two list calls are not atomic. A session observed without a corresponding user
  produces a read-only synthetic parent until the next scan.
- Property reads are bounded to 4,096 list entries per reply, a six-second property
  budget plus one in-flight read, and two-second individual D-Bus deadlines.
  Unverified properties are reported and operations disabled when the timestamp
  is absent. A changed bus owner, path, UID, session ID or timestamp prevents an
  action during preflight. This does not make logind's D-Bus mutation atomic with
  preflight; a login lifetime can still change before the manager handles it.
- Session attribution requires the observed scope under the matching real UID
  slice and cgroup v2. Processes moved to the user manager, processes with a
  different real UID, other layouts, and invisible processes are not guessed.
  User totals include all observable real-UID processes, including those outside
  the session scopes. Session and user totals overlap. The same process can be
  shown in the user-wide list and the session subset by design.
- CPU and disk rates are first-sample unavailable. Missing procfs data and DRM
  coverage are explicit; partial metrics are marked when some visible processes
  have no valid counter. Hidden processes cannot be counted, even in a row with
  all visible readings present. RSS may double count shared pages. GPU is the
  maximum observed graphics client rate, not combined or device-wide utilization;
  network rate is unavailable until accurate per-process accounting is added.
- Lock and activate are session-specific requests, not guaranteed compositor
  state changes. Terminate session and sign out user can lose unsaved work;
  sign out user affects all sessions and processes managed by logind for that UID.
  Confirmation is mandatory, interactive authorization opt-in, and responses
  acknowledge requests rather than guaranteeing completed transitions.
- Properties are read-only snapshot data. The page uses a flat virtualized
  hierarchical presentation with an Expand/Collapse button and row activation,
  not a separate persistent process tree or remote management interface.

## Debian 13 verification

```sh
meson setup build --prefix=/usr
meson compile -C build
meson test -C build --print-errorlogs
```

In a disposable VM with logind, a desktop and a Polkit agent, create test-only
users and sessions (graphical, terminal and remote). Compare the list against
`loginctl list-users`, `loginctl list-sessions`, `loginctl show-user UID` and
`loginctl show-session ID`. Include lingering users, logout during refresh,
permission-restricted process entries, first sample and subsequent CPU/disk
rates, and session cgroups. Compare against procfs rather than adding overlapping
user and session totals. Verify search, sorting, expansion, property access and
Details navigation for live and exited process lifetimes. Switch away during
collection and verify stale results do not replace a newer snapshot. Test lock,
activate, termination and sign-out only on the disposable sessions/users, including
canceled or denied interactive authorization and session disappearance. Check
that logind absence results in a clear unavailable state rather than fabricated
empty measurements. Do not qualify destructive operations on a production session.

Protocol reference: https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html
