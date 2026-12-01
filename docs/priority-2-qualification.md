# Priority 2 qualification — 0.11.3

## Implementation scope

| Area | Source implementation |
|---|---|
| Performance dashboard | Paired disk and network throughput, CPU/kernel overlay, shared scales, line/area preferences, paged resource and per-core preview graphs |
| Historical presentation | Stable name/unit metric identities, reused layouts, restart boundaries, missing-value gaps |
| Process visualization | Theme-derived intensity for CPU, memory, disk, network, GPU, and estimated power; explicit relative scale descriptions |
| Preferences | Appearance, process defaults, refresh intervals, graph history/style, previews, paired graphs, heatmaps, units, CPU normalization, resume confirmation, notification thresholds, local mount sampling, shortcut presets |
| Column persistence | Independent Processes and Details visibility, order, and widths |
| File systems | Total, used, free, available, graphical usage, periodic asynchronous known-local capacity, explicit remote measurement, last observation timestamps |
| Network | Optional read-only NetworkManager metadata, Wi-Fi SSID/strength/bitrate/frequency, modem and tunnel classifications |
| Hardware | CPU-exposed virtualization flags; EDAC-reported memory modules, capacity, type, location, and error counters |

## Executed checks

- Python diagnostic, history, and accounting regression tests: 29 passed.
- Python source-contract tests: 15 passed, including the new schema/UI/source registration check.
- Native process action tests: 6 passed.
- Native network adapter test: 1 passed.
- Native optional GPU adapter tests: 5 passed.
- JavaScript desktop graph tests: 3 passed.
- Total: 59 executed test cases passed.
- Native adapters and test helper: GCC GNU11 with `-Wall -Wextra -Werror` passed.
- Strict GSettings schema compilation dry run: passed using GLib's installed schema compiler.
- Declaration documentation checker: 1479/1479 (checker coverage, not an independent semantic documentation audit).
- Python and XML parsing, GResource manifest path validation, archive integrity: passed.

## Not run

The environment does not contain `valac`, Meson, or the GTK4/libadwaita development
packages. Debian package repository DNS resolution was unavailable. The complete
application and new Vala tests were not compiled or executed. The source-level
checks do not establish GTK template loading or application runtime correctness.
No physical hardware, live NetworkManager service, compositor, or installed
D-Bus/Polkit qualification was performed. GResource XML paths were validated; a
native GResource compilation was not run.

On Debian 13, use the documented installation prerequisites and run:

```sh
meson setup build
meson compile -C build
meson test -C build --print-errorlogs
```

The new focused tests are registered within the existing performance, desktop
model and GUI test targets: metric identity changes, restart boundaries, SSID
escaping, EDAC module capacity, local/remote mount classification, capacity
availability, paired-axis scaling and separate column layouts. Verify the
new settings controls, graph legends, preview grid, dark/light mode, heatmap
contrast and local/remote measurement behavior on the actual desktop.

## Outstanding boundaries

- The preview grid is paged (12 graphs per page) rather than an unbounded full-device
  grid. It retains the existing device selector instead of introducing a second
  competing selection mechanism.
- The graph style is line or filled area using theme colors; arbitrary custom chart
  palettes are intentionally not introduced. Persisted column layouts are limited
  to Processes and Details, not all administrative tables. Display unit preferences
  cover the main process, performance, user, history and file system views; specialized
  property reports, compact monitor, service and startup tables retain their existing
  units. Raw history and exported accounting are unchanged.
- Shortcut configuration supports two presets and Disabled; external custom accelerator
  arrays are preserved, not editable in the GUI. Actual shortcut behavior depends on
  the shell extension. Destructive and privileged actions retain confirmation; only
  unprivileged resume confirmation is configurable.
- Automatic mount queries are bounded and local-type-only. A kernel call can still
  block despite cancellation, so remote/unknown types are not automatically queried.
  Capacity data is a last-observed value, not a claim of instantaneous availability.
- NetworkManager classification depends on visible, manager-owned devices and active
  connections. It cannot identify every unmanaged VPN/tunnel, and cached metadata can
  lag by up to approximately 15 seconds. Kernel rate counters remain independent.
- EDAC inventory is not a complete SMBIOS DIMM/slot/speed inventory; systems without
  EDAC support may provide no modules. CPU flags do not establish virtualization
  availability in firmware or whether a hypervisor is enabled.
- Priority 1 accounting limitations, Priorities 3–5, Debian packaging, and Stage 12
  qualification remain outstanding. No license decision or separate repository
  integration was made in this pass.
