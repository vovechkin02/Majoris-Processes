# Stage 5 qualification — 0.5.0

## Scope

The Details page shares the existing live process browser and offers a flat list,
24 additional optional columns, extra numeric sort keys, and selection by process
lifetime when navigating from Processes. Both browsers expose Properties through
row activation and the action menu. Ten read-only inspection sections provide
identity, resources, threads, descriptors, maps/smaps, socket correlation,
credentials and namespaces, explicit environment disclosure, limits and basic
scheduler/cgroup diagnostics. All new UI layout is GTK XML or reused widgets;
there is no application stylesheet. The new native function only exposes
`sysconf(_SC_CLK_TCK)` to Vala.

## Verification

| Gate | Result |
|---|---|
| GCC `-std=gnu11 -Wall -Wextra -Werror` native helper and shared libraries | Passed |
| Native process-action regression and clock divisor tests | 6 passed |
| Network address adapter | 1 passed |
| NVIDIA fixture | 1 passed |
| Source contracts | 8 passed |
| Declaration documentation checker | Passed (see tool output) |
| Python and XML parsing | Passed |
| Vala/Meson build and headless Vala fixtures | Not run |
| GTK navigation, Details and properties UI runtime | Not run |
| Installed Polkit and physical hardware | Not run |

The container has GCC but lacks valac, Meson, GLib development metadata and GTK/
libadwaita development dependencies. Source checks do not substitute for a native
build. The Vala fixture tests lifetime validation, section isolation, socket inode
correlation, cancellation and reused PID rejection. The GUI test checks the real
Details page and its 40 columns, and corrects the inherited 13-column assertion
for the Stage 4 16-column table.

## Remaining boundaries

- Detailed information is a point-in-time, best-effort observation, not an atomic
  snapshot; access is limited to the invoking user's kernel permissions. No
  administrator inspection or resource-limit modification is added.
- The inspector presents selectable plain-text kernel records, not fully parsed
  sortable per-thread, descriptor, memory-region or connection tables. CPU time
  is converted to seconds in Properties; list columns retain explicit ticks.
- Proportional/private memory accounting is available on demand via smaps_rollup
  and smaps, not in the constantly refreshed table. USS is not separately derived.
- Network endpoints and states are shown in kernel format; bandwidth, per-process
  traffic accounting, exhaustive socket families and connection decoding remain
  outstanding. No claim is made for exclusive socket ownership.
- Global open-file search, stack sampling, wait-chain reconstruction, core dumps,
  crash reports and exported diagnostic reports remain Stage 10 work. Systemd unit
  and session resolution belong to their respective later stages. Package identity
  and executable architecture are not inferred from desktop IDs.
- Environment values require an explicit reveal; clearing the buffer is not a
  secure memory-erasure or clipboard-retention guarantee. No sensitive information
  is automatically logged, exported or persisted.
- Column visibility is session-local, and selection does not guarantee scrolling
  to the selected row. Stage 3/4 telemetry limitations remain as documented.

## Qualification on Debian 13

```sh
meson setup build
meson compile -C build
meson test -C build --print-errorlogs
```

Manually verify both browser pages, selection/navigation across process exit,
property windows opened from row activation, refreshing and switching all ten
sections, explicit environment consent and clearing, and responsive cancellation
on close. Use disposable processes to test behavior under denied access and rapid
process exit; never expose real secrets in screenshots or logs.
