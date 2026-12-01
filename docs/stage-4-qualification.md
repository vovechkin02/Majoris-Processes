# Stage 4 qualification — advanced performance

Version 0.4.0. The Stage 3 archive is the baseline. This is source implementation
and partial native qualification, not a claim of complete native GUI or hardware
validation. The existing Stage 1–3 interfaces are preserved.

## Implemented and remaining scope

| Area | Implemented | Remaining qualification or scope |
|---|---|---|
| AMD GPU | DRM discovery, device busy/memory activity, VRAM/GTT, hwmon clocks, sensors, power and fan | Hardware validation and complete engine/vendor counters |
| Intel GPU | DRM discovery, i915/xe clock paths, visible DRM client engines and buffers | Direct total-device PMU/engine telemetry and additional memory regions |
| NVIDIA GPU | Optional NVML GPU/memory utilization, VRAM, clocks, temperatures, power, fan, encode/decode, PCIe | Real NVML hardware and driver versions; proprietary per-process accounting; UUID/PCI deduplication |
| GPU/accelerator client data | Bounded fdinfo parsing, per-process busiest client, optional local/system resident buffer columns, engine summaries | Non-PCI devices, inaccessible clients, renamed device nodes, complete memory regions, per-process vendor accounting |
| NPU | Accel discovery, Intel VPU busy-time delta, visible DRM engine metrics, optional sensors | Hardware/driver-specific memory, clocks and other vendor metrics |
| Thermal | Individual hwmon/thermal zones and hwmon maximum/critical thresholds | Negative temperatures are unavailable under the existing nonnegative metric model |
| Power | hwmon measured power/energy, powercap domain readings and average power | Wrap/reset intervals conservatively omitted; no whole-system total from overlapping domains |
| Battery | Charge, energy, power, voltage, cycle count, conditional time estimate | Charge-only power_supply devices without energy/power attributes; sleep inhibitors and persistent battery history |
| Hardware details | Observed CPU packages, cores and NUMA nodes, cache labels, frequency limits and throttle counts | DIMM inventory, virtualization status, complete PCI product names and hardware inventory |
| Energy attribution | Explicit measured domain/device readings and labeled runtime estimate | Per-application energy impact and history (Stage 9); no arbitrary attribution model |

Each metric depends on permissions and driver support. A missing metric is not a
zero. DRM client utilization is not whole-device load. Per-process memory sums
known client buffers, which may overlap across clients and processes; process group
GPU metrics intentionally remain unavailable. NVML and DRM entries may describe
the same physical NVIDIA GPU. Do not sum them. NPU resources appear only for
detected accelerator nodes. No external vendor tools are launched, no device
settings are written and no new privilege is requested. NVML calls run on the
collection worker, but a vendor call itself cannot be interrupted by GLib
cancellation; physical-device latency and repeated-scan overhead remain to be measured.

## References

Implementation uses documented Linux and NVIDIA interfaces, not copied upstream
application source:

- https://docs.kernel.org/gpu/drm-usage-stats.html
- https://docs.kernel.org/gpu/xe/xe_gt_freq.html
- https://docs.kernel.org/hwmon/sysfs-interface.html
- https://docs.kernel.org/power/powercap/powercap.html
- https://docs.kernel.org/next/admin-guide/abi-testing-files.html (intel_vpu busy-time ABI)
- https://docs.nvidia.com/deploy/nvml-api/latest/api/group__nvmlDeviceQueries.html

## Executed checks

| Check | Result |
|---|---|
| Native process helper | GCC warnings-as-errors; 5/5 regression tests passed |
| Native network adapter | GCC warnings-as-errors; 1/1 passed |
| Native NVML adapter and fake driver | GCC warnings-as-errors; 1/1 ABI fixture test passed (two repeated observations, missing and zero values) |
| Source contracts | 7/7 passed |
| Declaration checker | 483/483 detected declarations documented |
| Python and XML parsing | 7/7 Python and 7/7 XML files parsed |
| Vala/Meson/GTK compilation | Not run — development toolchain unavailable |
| Vala unit and GTK tests | Not run — require native build |
| Physical GPU/NPU/thermal/power validation | Not run |
| Installed Polkit authorization | Not run |

The documentation checker is syntactic coverage, not a Valadoc semantic check.
No real NVIDIA device is required by the fake-driver test; it is not hardware
qualification. The target gate remains mandatory.

## Target gate

On Debian 13 with the README prerequisites installed:

```sh
meson setup build --prefix=/usr
meson compile -C build
meson test -C build --print-errorlogs
GSETTINGS_SCHEMA_DIR="$PWD/build/data" ./build/src/majoris-processes
```

Verify resource discovery, selection and history under supported Intel, AMD and
NVIDIA graphics and Intel/AMD accelerators when available. Compare readings with
kernel files and vendor monitoring tools. Verify unsupported fields, missing drivers,
permissions, hotplug, process exit, duplicated descriptors, counter resets, pause,
resume, and navigation. Test thermal and power values against hardware telemetry.
Check responsiveness and CPU overhead on systems with large PID/FD counts. Confirm
that the fake NVML library remains test-only and is not installed. Fix any native
compiler or runtime issues before qualifying the release.
