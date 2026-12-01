# Stage 8 qualification — Startup Apps

Version 0.8.0 extends the supplied Stage 7 source. It adds effective XDG autostart
inventory, user-local desktop editing and enablement, current-user systemd service
inventory and persistent unit-file enablement, and activation-based startup
measurements. No real startup entry or service was changed during verification.

## Verification in the implementation environment

| Check | Result |
|---|---|
| Native helper and adapters, GNU C11 with `-Wall -Wextra -Werror` | Passed |
| Native process action and clock checks | 6 passed |
| Network address adapter | 1 passed |
| NVIDIA ABI fixture | 1 passed |
| Python source-contract tests | 11 passed |
| Python AST and XML parsing | Passed |
| Declaration documentation checker | 904/904 checked declarations |
| New GVariant fixture literals using GLib runtime | 3 parsed; literal validation only |
| Local GIO stale ETag primitive | Stale replacement rejected, original preserved; not a Vala integration test |
| Vala/Meson/GTK compilation | Not run; required compiler and headers unavailable |
| Vala model and GTK integration tests | Not run |
| Live systemd/logind integration | Not run; PID 1 is supervisord |

Earlier qualification limitations remain. The Vala fixtures are registered in Meson
but were not executed; the source checks do not establish runtime correctness.

## Scope and known limitations

- Effective desktop files follow `$XDG_CONFIG_HOME/autostart` then
  `$XDG_CONFIG_DIRS/autostart` in order. Higher-priority hidden or unreadable
  files mask lower-priority entries. `OnlyShowIn`, `NotShowIn`, `TryExec`, `Hidden`
  and the GNOME enable flag are evaluated. Conditional desktop-specific launch
  rules are identified as desktop-dependent, not executed or guaranteed.
- Desktop editing uses a raw Desktop Entry `Exec` field. First-token executable
  validation and opening the executable directory are best effort, not a full
  desktop-entry grammar validator. An existing D-Bus activation key, localized
  names, conditional flags, comments and other keys are preserved. Localized names
  can take precedence over the edited base name. The publisher field is populated
  only from an explicit `X-Majoris-Publisher` key; package-maintainer attribution
  remains outstanding. No publisher is guessed.
- A system-wide desktop file is never modified by the app. Disabling or editing
  creates a full user-local override; deleting that override reveals a lower
  entry if present. A minimal Hidden-only override without a command must be
  removed to restore its original entry, or edited before enabling. User-local
  symlinks and a symlink autostart directory are not writable. A changed file
  digest/ETag invalidates the selected target; GIO rejects stale replacements.
  Creation uses a private temporary file and a non-overwriting move. Removal and
  parent-directory checks retain the ordinary same-user filesystem race; they
  are not a privileged security boundary. No entry is executed by Processes.
- User services include installed non-generated, non-transient units even when
  not attached to login targets, so an enabled unit-file state does not prove
  it starts at login. Only persistent enabled/disabled states can be toggled.
  The manager owner and unit-file state are checked before sending the request;
  service state may still race after preflight. Static, masked, generated and
  runtime-only services are not changed from this page. User service command
  and detailed configuration may be unavailable for unloaded units. Unit editing
  is not provided here. Service activation/deactivation remains in Services.
- Generated XDG service measurements require exact effective source-path
  matching. Other services need a direct default/graphical/autostart-target
  dependency. The systemd property budget is six seconds plus one in-flight
  two-second call, with at most 256 loaded unit queries; partial coverage is
  explicitly reported. Scope is current user only; no other users or system
  services are altered.
- Startup impact rates observed systemd activation latency: Low below 0.5 s,
  Medium below 2 s, High otherwise. This is not application-ready time or an
  equivalent of the Windows CPU/disk impact score. Activation timestamps are
  checked for changes between reads. If the graphical session ID and UID can be
  validated, starts within its first 120 seconds are labeled accordingly.
  CPU/disk are cumulative unit counters observed while still within that window,
  or for a completed active/exited, task-free oneshot unit. These are not exclusive
  startup-phase CPU and I/O measurements, and do not prove the login caused the
  activation. Absent or incompatible counters remain unknown; zero is meaningful.
  Most long-running applications will lack retrospective CPU/disk startup figures.
  A dedicated persistent login recorder and complete per-app startup attribution
  are not implemented; Stage 9's background accounting can extend this.
- Refresh occurs on page entry or explicit request, not through a permanent timer.
  No new persistent telemetry, automatic launch, or external integration is added.

## Debian 13 verification

```sh
meson setup build --prefix=/usr
meson compile -C build
meson test -C build --print-errorlogs
```

In a disposable GNOME/Majoris session, create temporary XDG desktop entries using
an isolated config home and verify precedence, Hidden masks, desktop filtering,
TryExec, GNOME flags, malformed input and stale-file conflicts. Verify add/edit,
enable/disable, remove, fallback restoration, configuration/executable location and
no system-wide file changes. Exercise symlink refusal and cancel confirmation.
Compare current-user service states with `systemctl --user list-unit-files` and
`systemctl --user list-units`. Use disposable units to verify enable/disable,
manager reload, unavailable manager and stale state; do not change host services.
Compare activation timestamps and optional accounting to `systemctl --user show`
and inspect generated units' `SourcePath`. Test during and after the early login
window, task-free oneshots, missing data and changed timestamps. Check that a
long-running service's later lifetime totals are not shown as startup consumption.
Verify navigation, selection, sorting, unavailable labels and cancellation while
leaving the page. Run the full Stage 1–7 regression suite in the same environment.

References:

- https://specifications.freedesktop.org/autostart/latest/
- https://specifications.freedesktop.org/desktop-entry/latest-single/
- https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.systemd1.html
- https://www.freedesktop.org/software/systemd/man/latest/systemd-xdg-autostart-generator.html
