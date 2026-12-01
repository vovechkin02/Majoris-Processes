# Processes desktop-shell integration

The optional extension is installed into the configured shared GNOME Shell
extensions directory. It is not enabled by installation. It targets GNOME Shell
48 (Debian 13); other versions are not advertised. After installing Processes and
its GSettings schema, log out and back in if necessary, then run:

```sh
gnome-extensions enable processes-monitor@majoris.com
```

The extension registers Ctrl+Shift+Esc in normal shell mode, a panel graph with
resource selection, navigation actions, a background-monitoring switch, and the
optional above-window behavior for the compact monitor. A conflicting shortcut
may require changing `open-processes-shortcut` in `com.majoris.processes`. The
extension can be disabled independently of Processes. The background monitor
remains enabled until the user changes its preference.

## Majoris Dock integration contract

Processes exports the following read-only session D-Bus interface while its primary
instance is registered. The shell must not activate Processes merely to read metrics.

- Destination: `com.majoris.processes`
- Path: `/com/majoris/processes/Monitor`
- Interface: `com.majoris.processes.Monitor1`
- Method: `GetSnapshot`, no input arguments, result `(xddddd)`
- Result order: monotonic timestamp in microseconds; CPU percent; memory percent;
  busiest disk active percent; busiest non-loopback interface receive plus send
  bytes per second; busiest measured GPU percent. `-1` is unavailable. Timestamp
  zero means no fresh sample; reject samples older than 20 seconds.

`graph.js` exports `ResourceGraph`, `METRICS` and asynchronous `readSnapshot`.
`graph-model.js` contains the pure bounded graph model. The Majoris Dock can import
these modules or adapt them to its own actor lifecycle. Instantiate one graph per
visible indicator, insert its `actor` into the Processes Dock item, call `select`
with the chosen metric index, and feed `append(timestamp, values)` at five-second
intervals. Reuse a single bus request if both a Dock indicator and a panel indicator
are present. Use `NO_AUTO_START`, cancel outstanding reads when unmapping or
unloading, and destroy graph actors and timers on teardown. The panel extension
serves as a concrete reference consumer. It does not modify or monkey-patch the
Majoris Dock; that repository must connect its own item lifecycle and theme.

The installed desktop actions are `processes`, `performance`, `details`, and
`compact`. They match GApplication actions, with executable fallback routes.
The global shortcut and always-above behavior are compositor features, not GTK
window hints. If the compositor does not identify the compact window reliably,
leave it normally managed. No X11-only workaround or elevated service is needed.

The extension and its schema integration require live GNOME 48 qualification.
The Node test covers the pure graph model, not the shell actor or Mutter APIs.

## Priority 5 window integration

The enabled extension exports a second interface on the existing `org.gnome.Shell`
session-bus owner at `/com/majoris/processes/Windows`:

| Method | Input | Output |
|---|---|---|
| `ListWindows` | None | `a(isss)` — PID, decimal start ticks, Shell application ID, `responsive` / `unresponsive` / `unknown` |
| `Activate` | `is` — PID, start ticks | `s` — activation request result |
| `Restart` | `is` — PID, start ticks | `s` — cooperative close/relaunch request result |

Actions are accepted only from the current `com.majoris.processes` bus owner, in an
unlocked session, against a matching window lifetime. The same-user bus is not an
isolation boundary. Restart supports one responsive and closable Wayland window of
an installed desktop application, excludes Processes itself, requests normal close,
waits at most ten seconds for the old process and Shell app to stop, and then requests
activation. It does not force close, restore arguments, or guarantee relaunch success.
A disconnected caller, disabled extension or locked session cancels pending relaunch;
close requests already delivered cannot be undone. Passive Mutter `is-alive` status
can be stale and does not guarantee application responsiveness. X11 window PIDs may
not be trustworthy. No active ping loop is introduced.

## Attaching the graph to the Majoris Dock

`dock-graph.js` now contains a concrete `DockGraphBinding` used by the panel itself.
In the separate Majoris Desktop Shell repository, import the installed or vendored
module with its `graph.js` and `graph-model.js` siblings and attach it to the existing
Processes item graph container (not to all Dock items):

```js
import {DockGraphBinding} from './processes/dock-graph.js';

// In the Processes Dock item's creation lifecycle:
const binding = new DockGraphBinding(graphContainer, processesSettings);
// In the item's detach or destruction lifecycle:
binding.destroy();
```

`graphContainer` must be an owned St/Clutter actor supporting `add_child`, `mapped`
and `destroy`; `processesSettings` must be a Gio.Settings for `com.majoris.processes`.
Each binding polls only while mapped, cancels a pending request on unmap, honors the
shared metric setting, retains bounded history and never auto-starts Processes.
Use the existing shell background monitoring preference to maintain telemetry while
the main application is closed. If both the panel and Dock graph are shown, each
binding currently owns a separate five-second read; the underlying app sampler is
shared. The actual Dock layout and theme must be integrated in its own repository.
Do not patch GNOME's private Dash internals or use an extension-level global overlay.
