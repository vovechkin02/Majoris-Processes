# Priority 5 qualification — 0.11.6

## Scope and limitations

Extends Priority 4. No schema keys, history schema, process column indices, application
identity or mandatory dependencies are changed. The existing optional GNOME 48
extension now exports `Windows1` and uses the same mapped graph binding available
to the separate Majoris Dock. This archive contains no Majoris Desktop Shell, Files
or Disks repository, so their host-side implementations are not changed.

| Area | Implementation and limits |
|---|---|
| Window association | Up to 2048 managed, non-remote windows, matched to sampled current-user PID and exact decimal start ticks. Shell window PID association is observational; X11 PIDs may be less reliable. Stale or unavailable observations are not interpreted as unresponsive. |
| Responsiveness | Passive Mutter `is-alive` property; marks affected individual and application group rows. No active ping or general application hang detection. |
| Activation | Selected current-user window lifetime (including an application group with one window-owning process), validated again in Shell. Multiple windows of that lifetime select the focused window or first observed window. Result reports request, not proven focus. |
| Restart | Explicit confirmation; single responsive, closable Wayland window of an installed app, excluding Processes. Normal close then bounded wait for old lifetime exit and Shell stopped state. Requests relaunch, not command-line replay or forced termination. Refuses ambiguous, still-running or unresponsive applications. Caller disconnect, session lock and extension unload suppress pending relaunch. An already delivered close is not reversible; observation/relaunch is not atomic. |
| Sleep inhibitors | Separate read-only logind and GNOME session records, bounded to 256 per provider, individual 1.5 s timeouts and a soft five-second GNOME detail budget. Lists sleep/idle, block/delay, owner and reason; PID/UID when provided. Partial/inaccessible results labeled. No lock modification. |
| Dock graph | Concrete mapped actor binding with settings subscription, bounded graph, cancellation and disposal. Used in panel extension and installable for host-side Majoris Dock use. Actual Dock integration still requires its repository and runtime validation. |
| Files | Standard FileManager1 preference for compatible running Majoris Files; registered manager or GTK folder fallback when unavailable. |
| Disks | Optional versioned ShowDevice client with current device identity verification and non-destructive generic launch fallback. The proposed receiver is not in this repository. |

Upstream implementation references: [Mutter 48 window properties](https://raw.githubusercontent.com/GNOME/mutter/48.0/src/core/window.c),
[GNOME Shell 48 activation](https://raw.githubusercontent.com/GNOME/gnome-shell/48.0/js/ui/main.js).

## Executed checks

| Check | Result |
|---|---:|
| Native process and metadata tests | 8/8 passed |
| Native hardware fixture tests | 5/5 passed |
| Network adapter test | 1/1 passed |
| History tests | 11/11 passed |
| Resource accounting tests | 11/11 passed |
| Diagnostics tests | 18/18 passed |
| Desktop graph model tests | 3/3 passed |
| Window identity and restart eligibility tests | 3/3 passed |
| Source contract tests | 16/16 passed |
| Total executed tests | 76/76 passed |
| Native C compilation | GCC `-Wall -Wextra -Werror` passed |
| Declaration documentation checker | 1658/1658 (heuristic; not semantic proof) |
| JavaScript, Python, XML and JSON syntax | Passed |
| Strict GSettings compilation | Not run; compiler unavailable, schema unchanged |
| Full Vala/GTK, GResource compilation and GUI tests | Not run |
| Live GNOME Shell, logind, Files/Disks and Dock qualification | Not run |

The environment lacks Vala, Meson, GTK/libadwaita development tooling, GJS and the
GSettings/GResource compilers. Node tests qualify pure window-model and graph logic,
not GNOME Shell object behavior. Two new Vala model tests cover observation matching
and logind formatting and remain unrun. Native and Python regressions do not qualify
the new GTK interface or D-Bus operations.

## Debian 13 target qualification

Run `meson setup build`, `meson compile -C build`, and
`meson test -C build --print-errorlogs`. Install the app, enable the optional extension,
and verify an installed disposable Wayland app can be activated and cooperatively
restarted with no unsaved work. Test a declined close, a multi-window app, a process
that stays alive, stale PID, caller exit, lock screen, extension disable and a missing
extension. Confirm no forced termination. Observe an independently hung test window
when Mutter detects it; verify it is not incorrectly identified from kernel state.
Inspect actual logind and GNOME inhibitors, including a disposable sleep delay lock;
confirm the viewer never removes it. Exercise the panel and Dock binding across host
mapping, metric changes and destruction, and test the actual separate Dock host.
Verify Files selection and folder opening with both the preferred and default provider,
then test Disks acceptance, unsupported provider fallback and stale device rejection.
Implement and test the receiver contracts in their owning repositories before declaring
full cross-application integration. Stage 12 packaging and release qualification remain
pending, including the owner license decision.
