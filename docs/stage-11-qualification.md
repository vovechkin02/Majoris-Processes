# Stage 11 — Desktop integration qualification

## Implemented scope

- Single-instance `--page PAGE`, `--pid PID`, `--compact` and conditional
  `--background` routes, desktop actions and D-Bus activation metadata.
- Compact selectable 60-second performance graph; independent window lifecycle.
- Opt-in background monitoring at five-second intervals, including graphical login
  autostart. No persistent history is written by this monitor.
- Optional sustained CPU and full memory pressure notifications, with hysteresis
  and explicit notification settings. Missing observations are not zero.
- Read-only `Monitor1` session-bus export with stale-sample invalidation.
- Optional GNOME Shell 48 extension, global shortcut, panel graph and optional
  compact always-above state. The graph model is reusable by the separate Dock.
- FileManager1 executable/configuration reveal with default file manager fallback.
- Mounted file system listing, hidden-mount filter, selected capacity measurement,
  mount directory opening, and read-only storage application handoff from both
  File Systems and Performance.

## Executed checks

| Check | Result |
|---|---|
| JavaScript graph model tests | 3 passed (Node 22) |
| JavaScript module syntax | Passed |
| History Python tests | 11 passed |
| Diagnostics Python tests | 7 passed |
| Source contracts | 14 passed |
| Native C compilation with warnings as errors | Passed |
| Native process actions | 6 passed |
| Native network adapter | 1 passed |
| Native NVIDIA fixture | 1 passed |
| Declaration checker (Vala/Python/focused C) | 1185/1185 |
| XML, JSON and Python syntax | Passed |
| Vala/Meson/GTK compilation and tests | Not run: development tools unavailable |
| GSettings and GResource compiler checks | Not run: tools unavailable |
| Live GNOME Shell, D-Bus activation, notifications and Majoris app launches | Not run |

The source archive contains three new Vala model tests and additional CLI and GUI
integration tests; these are registered but unexecuted here. The documentation
checker is not a full semantic review and does not measure JavaScript JSDoc.
JavaScript declarations are documented in the extension sources. A package-server
DNS probe did not resolve in the container, so the missing native toolchain could
not be acquired here.

## Target qualification

Install the README build prerequisites on Debian 13, then run `meson setup build`,
`meson compile -C build`, `meson test -C build --print-errorlogs`, and install into
an appropriate prefix. Verify the installed schema, D-Bus service and desktop
launcher. Exercise CLI routes in an existing and a cold primary instance, a
missing PID, a process exiting before selection, and repeated compact activation.
Verify background monitoring remains off by default; enable it, close all windows,
query the Monitor1 interface, then disable it and check the process exits. Log out
and back in to verify the opt-in autostart behavior. Use disposable workload
fixtures and the alert model tests to exercise threshold and recovery behavior;
do not intentionally exhaust host memory. Verify notification activation opens
Performance. Verify File Systems with a local mount, hidden mounts and a remote
mount without automatic capacity I/O. Check default file manager selection/fallback
and actual Majoris Disks desktop identity and file/URI support.

Enable the optional GNOME Shell 48 extension on a test desktop. Check the shortcut,
menu actions, fresh/unavailable graphs, graph selection, enable/disable lifecycle,
background toggle, and compact always-above behavior. Check shortcut conflicts and
Wayland window identity. Verify release of the above state on extension disable.
Integrate the graph consumer into the separate Majoris Desktop Shell Dock repository
using the provided contract before claiming live Dock parity.

## Outstanding boundaries

- No Dock source was supplied or modified; the reference extension displays a
  panel graph, not a live Dock icon. Global shortcut and always-above features
  require the compatible extension or equivalent shell integration.
- Application activation and unresponsive-window detection require additional
  compositor/window association and are not implemented in this pass.
- Direct device navigation depends on the installed Majoris Disks desktop
  contract. If no file/URI support is declared, only the application is opened.
- File system capacity is measured for the selected mount on demand rather than
  continuously in every table row. Stacked mounts and missing devices are refused.
- No hardware validation or performance profiling of concurrent dashboard and
  background sampling has been performed. Earlier stage feature gaps remain.
