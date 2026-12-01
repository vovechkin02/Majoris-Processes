# Supplemental feature completion — 0.12.1

This release extends the audited 0.12.0 candidate. All original stage implementations,
existing release gates, and established application identifiers are retained.

## Changes and boundaries

| Area | Implementation and limits |
|---|---|
| Physical GPU identity | Optional NVML v3 PCI query matches the exact Linux PCI function to the existing DRM resource. Unavailable/mismatched identity remains separate rather than guessing. Same-name, same-unit missing readings can be filled; differing units remain separately labeled. Driver-specific utilization semantics and complete hardware engine coverage remain conditional. |
| Firmware and memory | Readable raw SMBIOS type 17 records expose populated and empty slots, capacity, type code, rated/configured speed, locator, manufacturer and part. EDAC remains independent because a reliable cross-provider DIMM identity is not guaranteed. Firmware tables may be inaccessible; no elevated access to `/dev/mem` is attempted. The optional system model resource excludes serials and UUIDs. |
| Accelerator and battery | Optional device-memory counters, hardware-monitor frequency and power limit; separate charging/discharging power, voltage-current fallback and energy-based health. Driver-dependent counters remain unavailable if not provided. Application energy remains a CPU-package estimate. |
| Startup | CPU/disk observed-cost rating uses local thresholds: high at 1 CPU-second or 3 MiB I/O; medium at 0.3 CPU-seconds or 300 KiB. Otherwise low when both counters are available. Missing resource inputs use separately labeled activation latency if available. Ratings are not an exact Windows startup-impact equivalent. Retain reported systemd activation duration and explicitly marked direct process observations, using a 15-second age window for the latter. The collector requires an unambiguous graphical login, exact session scope and launch PID, matching current XDG entry and checked lifetime. No environment values other than required launch metadata are retained. Launch metadata is self-reported, not verified provenance. Child processes, missing markers, final counters, readiness and launches between samples can remain unobserved. |
| History migration | Schema 6 adds nullable duration and provenance to startup records. Existing history, timestamps and resource counters are preserved. The retained-startup wire report appends two optional fields; the UI accepts both old and new records. |
| Processes headers | Uses the existing desktop sampler when either process browser is visible. Displays peak disk active time, busiest non-loopback interface throughput and busiest measured GPU, not additive totals. Collection stops when the final consumer releases it unless background monitoring is explicitly enabled. |
| Administrative layouts | Five independent GSettings array keys cover Services, Users, Startup Apps, App History and File Systems. Stable original indices, bounded widths and duplicate/invalid entries are handled. Pages save on unmap; existing process layout keys remain unchanged. Services, Startup Apps and compact monitoring honor memory/network units where applicable; specialized diagnostic text remains in kernel/report units. |
| Custom shortcut | Local modified accelerator recording and explicit Apply; the existing setting and optional compositor integration are reused. A conflicting or reserved compositor binding may not be available; no global shortcut success is inferred. |
| Properties and limits | Visible Threads section refreshes every two seconds without overlapping requests, retaining columns and sort controls for periodic updates. Additional Linux soft-limit names are allowlisted (15 total); mandatory confirmation, kernel permission checks and preservation of the observed hard limit remain. Numeric-PID operations retain their documented race. Other report sections retain existing structured or plain-text formats. |
| Multi-window restart | Up to 16 responsive, closable Wayland windows of one exact process lifetime and installed application. Requires all observed application windows to match; rejects mixed process owners, ambiguous windows and the manager itself. Requests cooperative close only, then validates old lifetime exit and stopped state. Does not implement forced or cross-process restart. |

### ABI and source references

The NVML PCI structure layout follows the public NVML v3 API (`nvmlPciInfo_t`):
<https://docs.nvidia.com/deploy/archive/R550/nvml-api/structnvmlPciInfo__t.html>.
The SMBIOS type 17 layout follows the DMTF SMBIOS specification (Memory Device).
The memory parser has a fixed 4 KiB input budget, validates record type and length,
and does not invoke dmidecode, acquire privileges, or expose serial identifiers.

## Qualification evidence

Executed directly in the available Debian container, without Meson:

| Check | Result |
|---|---|
| History storage and interval accounting | 11 passed |
| Resource accounting and migration | 9 passed |
| Extended network and GPU accounting | 4 passed |
| Base diagnostics | 7 passed |
| Advanced diagnostics | 11 passed |
| Native process operations | 8 passed |
| Native network adapter | 1 passed |
| Native hardware adapters, PCI identity and SMBIOS | 6 passed |
| Desktop graph and window model | 6 passed |
| Source contracts | 16 passed |
| Synthetic release and package contracts | 4 passed |
| Total individual tests | 83 passed |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Debian source package assembly and extraction | Passed; executable rules preserved |
| Declaration documentation checker | 1728/1728 supported declarations |
| Python, XML, JSON, JavaScript and resource manifest syntax/path checks | Passed |
| Vala/GTK build and compiled Vala/GUI tests | Not run: toolchain absent |
| GSettings and GResource binary compilation | Not run: compiler tools absent |
| Live NVML/DRM, SMBIOS on real firmware, eBPF, systemd and Shell | Not run |
| Real binary package installation and ISO boot | Not run |

The synthetic package tests exercise release gate fixtures and do not constitute
execution of all 24 registered Meson tests. The Vala fixtures cover GPU merging,
startup ratings and administrative layout restoration, but remain unexecuted.
The declaration checker confirms supported declaration coverage, not full
semantic documentation compliance or compilation.

## Remaining scope and release blockers

No claim of exhaustive feature parity is made. Complete event-driven accounting for
short-lived processes, exact application readiness or unmarked startup launches,
comprehensive per-application GPU/peripheral energy, session attribution for
manager-owned processes without reliable session identifiers, complete vendor GPU/NPU
telemetry and arbitrary user-space wait chains are not solved by this pass.
The existing optional socket accounting backend and its limitations are unchanged.
Comprehensive SMBIOS enumeration requires readable firmware records; exact
firmware virtualization state is not inferred from CPU flags. Diagnostic report
unit conversion and additional structured report presentation remain limited.
The separate Majoris Dock, Files, Disks and ISO Builder repositories were not provided.
Distribution license, copyright and maintainer confirmation remain owner decisions.
The full native release and target-system qualification matrix remains mandatory.
