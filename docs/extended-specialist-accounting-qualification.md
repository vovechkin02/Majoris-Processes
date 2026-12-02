# Extended specialist accounting (0.38.0)

## Scope

The existing optional accelerator adapter uses documented kernel interfaces, not
private ioctls or unverified sysfs field names. New observations use the common
metric contract and are exposed by the existing GTK, CLI and terminal provider.
No new dependency, privilege, service activation, database migration, protocol
version or additional design-pattern hierarchy is introduced.

## Accounting boundaries

- AMD XDNA: inspect at most 4,096 proc directory entries, 128 descriptors per
  process and 4,096 descriptors total, within a 1.5-second sub-budget of the
  existing provider deadline. Check process lifetime around each visible scan
  and bound device identity around collection. Deduplicate PCI/client IDs.
  Allocation sums are client-reported, may include shared memory, and are not
  physical memory usage. Busy time is an optional cumulative client counter,
  not a utilization percentage. Per-client rows are never retained because
  client IDs can be reused. No claim is made that every client is visible.
  The native DRM reader also recognizes the documented `amdxdna_accel_driver`
  driver name for existing accelerator (rather than graphics) utilization.
- QAIC: optional read-only DMA bridge channel states are categorical values;
  retain only observed and assigned channel counts, not averaged state codes
  or a claimed device utilization percentage.
- Habana: read supported Gaudi current/configured maximum clock values and
  optional device/firmware metadata. No writes or driver installation.
- Intel VPU: report incomplete numeric field coverage when the bound driver
  lacks optional measurements. All new device series use the existing
  boot-qualified identity contract and 128-series rotation. Population-dependent
  gauges are excluded from weighted integration.
- CPU counters: one explicit target per due cycle, up to sixteen distinct
  targets, ten retained series, six-second query timeout. Preserve host
  compatibility. Targeted series require consistent identity evidence from
  the backend. PID/start ticks/boot ID, cgroup path and CPU selection are explicit;
  persistent PID targets are skipped after a reboot. Process and cgroup
  lifetimes are checked around sampling. CPU topology and
  online evidence are checked before and after sampling where available.
  No extrapolation of interval counts, no automatic escalation. A failed
  observation advances the cursor. Configuration changes reset rotation via
  the existing configuration-signature mechanism.

## Upstream references

- AMD DRM client allocation ABI: https://www.kernel.org/doc/html/latest/accel/amdxdna/amdnpu.html
- Optional newer busy-time keys: https://lkml.iu.edu/2610.2/16608.html
- Qualcomm QAIC channel-state ABI: https://docs.kernel.org/7.0/admin-guide/abi-stable.html
  (`sysfs-driver-qaic`).
- Habana clock ABI: https://docs.kernel.org/next/admin-guide/abi-testing-files.html
  (`sysfs-driver-habanalabs`); clock semantics also described in
  https://docs.kernel.org/5.10/admin-guide/abi-testing.html.

The busy-time keys and other optional fields may not exist in Debian 13's
stock kernel. Newer interfaces are capability-detected rather than assumed.
Physical hardware and privileged perf qualification must be performed on the
target environment. Source fixtures do not establish device compatibility.

## Executed verification

The final source-only qualification ran as UID 65534 on Debian 13 and passed
all 268 executable cases: 234 Python cases (eight newly added), 11 native
process/scheduling cases, one native network case, six native hardware cases,
six JavaScript cases and ten package-contract cases. All 2,718 checked
handwritten declarations are documented. Native C compilation with warnings
as errors, static source syntax and test registration inventory, synthetic
process/history benchmarks and live collection benchmarks all passed.
There are 49 desktop and 47 headless Meson registrations. The additional
Vala DRM classification assertions are registered but not executed here.

Both full native qualification attempts stopped at unavailable Meson and
Vala tooling. Read-only live accelerator and hardware-counter commands
returned valid snapshots with explicit unavailable coverage (no matching
accelerator observations and no Linux perf utility). They did not exercise
physical accelerator or PMU hardware. The Debian native source package built
and extracted successfully before evidence logs were appended; the only
source-tree difference was Debian's omission of `.gitignore`. The source
package was unsigned, as expected for this local qualification.

Actual source-only gate report and logs, native preflight blocker logs,
read-only observations and source package build/extraction logs are retained
in `docs/qualification-evidence-0.38.0/`. Native desktop and headless builds,
installed binary packages, physical devices, live BCC and real-time scheduling,
representative enterprise server performance and Majoris OS integration
remain outstanding. Source qualification is not a production-release approval.
