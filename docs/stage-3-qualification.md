# Stage 3 qualification — Core performance

Version 0.3.0. Target: Debian 13, GTK 4.14+, libadwaita 1.5+, GLib 2.80+, Vala 0.56+.
Implementation status and execution evidence are separate. No native GUI release
qualification is claimed.

## Implemented scope

| Area | Source implementation |
|---|---|
| CPU | Aggregate and individual logical CPU utilization; user/nice, kernel/interrupt, idle, I/O wait and steal; load averages, uptime, task counts, context switches, model and per-core frequency when available |
| Memory | Total, available, used, free, page cache, buffers, slab, shared and locked memory; anonymous pages, swap cache, page fault and major fault rates |
| Swap | Total, free, used, swap-in/out rate, individual swap devices, Zswap and ZRAM statistics when exposed |
| Disk | Whole-device selection, read/write rates, IOPS, active time, average read/write completion, outstanding requests, cumulative I/O, capacity and rotational/model metadata |
| Network | Individual interface rates, packets, errors, drops, cumulative traffic, link state, speed, numeric addresses, MAC, available wireless link quality |
| Pressure | CPU, memory and I/O PSI some/full interval stalls and 10/60/300-second averages; undefined system CPU full is unavailable |
| Dashboard | Dynamic device and measurement selection, single selected history graph, 60/120/300-second spans, 1/2/5-second collection, pause/resume and numeric details |

## Counter contracts and limitations

- CPU percentages exclude guest and guest-nice columns because Linux already
  includes them in user/nice. Utilization excludes idle and I/O wait. A reset of
  any required counter invalidates the CPU observation. Linux I/O wait can regress;
  it is not silently clamped to produce a plausible CPU value.
- Memory used is total minus MemAvailable, not total minus MemFree. Memory
  composition fields overlap and must not be summed into a fake partition.
  Zero configured swap is real; its utilization ratio is undefined.
- Swap I/O uses the kernel page size. Disk sector counts always use 512-byte
  accounting sectors. Disk latency is read/write completion time per operation,
  not a hardware benchmark or a guarantee of individual request latency.
- Partitions are excluded when sysfs identifies them. Logical and physical devices
  can both be observed, so no host aggregate is fabricated. Disk sequence and
  network interface index are included in identities when available. Missing
  sysfs identity information limits replacement detection; counter regression and
  absent-device samples still invalidate deltas.
- Network throughput is interface-level, not per-process. IP addresses are local
  numeric addresses, not public addresses; no DNS or external service is used.
  SSID, detailed wireless/radio information, VPN classification and NetworkManager
  integration are not yet implemented. Hardware topology, caches, temperatures,
  power, GPU and NPU remain Stage 4. Disk mount integration remains later work.
- PSI availability depends on kernel configuration and namespace access. Its
  values measure stalled time rather than macOS's proprietary memory-pressure
  algorithm. Missing files and fields remain unavailable.
- Time series are in-memory only and collected only while Performance is mapped.
  A single graph is selectable per resource/metric; simultaneous multi-series and
  per-core grid layouts are not provided. Graph scaling and layout require visual
  qualification with Majoris Theme. Refresh controls are not persistent.

## Executed checks

| Check | Result |
|---|---|
| Source contract tests | 6/6 passed |
| Existing native helper/action regression | GCC warnings-as-errors build; 5/5 tests passed |
| Native network adapter | GCC warnings-as-errors build; 1/1 test passed |
| Declaration documentation checker | 392/392 detected declarations documented |
| XML syntax | 7/7 files parsed |
| Python syntax | 6/6 files parsed |
| Vala and GTK compilation | Not run — required toolchain/development packages unavailable |
| Performance fixture/history/live Vala tests | Not run — require Vala compilation |
| GTK navigation, live performance, and visual qualification | Not run — require GTK/Vala development environment |
| Installed Polkit authorization | Not run — requires installed policy and authentication agent |

The current Debian container has GCC and Ninja but lacks `valac`, Meson, the GTK4
and libadwaita development packages and GLib development metadata. Package
repository hostname resolution was unavailable. The native tests are not evidence
that the Vala/GTK application compiles. The source documentation checker detects
explicit declarations; it is not a complete semantic Valadoc compiler.

## Target environment gate

On Debian 13 with the README dependencies installed:

```sh
meson setup build --prefix=/usr
meson compile -C build
meson test -C build --print-errorlogs
GSETTINGS_SCHEMA_DIR="$PWD/build/data" ./build/src/majoris-processes
```

Verify the fixture rate calculations, history retention and missing-device gaps;
select CPU cores, memory, swap, disk and network devices in the GUI; change refresh
rate and graph duration; pause/resume; repeatedly navigate to and from Performance;
remove a disposable device; verify light/dark Majoris Theme rendering and compare
measurements against `/proc` and `/sys`. Do not run destructive operations against
unrelated processes or devices. Fix any actual compiler or runtime issues before
claiming full Stage 3 qualification.
