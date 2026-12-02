# Version 0.15.0 — Server Priority 3 qualification

## Baseline and scope

The supplied 0.14.0 Server Priority 2 archive is the baseline. The new Advanced
System page and headless commands share the existing package and application
architecture, with a focused Python read-only provider. Previous desktop, CLI,
workload, history and process management behavior is retained. See
[observation contracts](server-system-observations.md) for commands, units,
collection limits and permission semantics.

## Executed checks

| Check | Result |
|---|---|
| Python unit and source-contract cases | 83 passed (8 new observation cases and 1 new source-contract case included) |
| Native process and scheduling cases | 9 passed |
| Native network address adapter | 1 passed |
| Native hardware adapter cases | 6 passed |
| JavaScript desktop integration cases | 6 passed |
| Debian package/release fixtures | 4 passed |
| Total executable regression cases | 109 passed |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Python resource-warning gate | Passed |
| Declaration documentation checker | 1977/1977 |
| Python, XML/UI, SVG and JSON syntax | Passed |
| Resource manifest path validation | Passed |
| Live advanced observations | All six helper modes returned valid JSON in this namespace; no accelerator hardware was available |
| Debian source package | Assembled and extracted; executable rules and system observation helper preserved |

The new tests verify numeric endpoint byte order, Unix socket path parsing, real
loopback listener ownership, counter reset handling, weighted CPU aggregation,
NUMA and huge page units, pinned mount identity, remote filesystem exclusion,
RAID/device-mapper relationships, optional NVIDIA fields and CLI dispatch. The
release fixtures validate synthetic 29 full-profile and 27 headless-profile
Meson registration and result inventories; these fixtures are not evidence of
running the compiled Meson suite.

## Outstanding target-system gates

Meson, valac, GTK and GSettings/GResource compilation tools are unavailable in the
current container. Compile and run both profiles on Debian 13, including the full
Meson suites, GTK template compilation and installed launch of all eleven pages.
Verify filter controls, cancellation on unmap, column selection, the installed
helper path, and the five actual split binary packages. The documentation checker
is conservative and does not prove complete engineering standards compliance.

Qualify network namespace coverage under hidepid and multi-user permissions,
large process/descriptor inventories, and namespace or socket lifetime races.
Validate NUMA observations on a multi-node server and inode monitoring on actual
local filesystems. Physically test optional NVIDIA MIG/ECC/PCIe telemetry on
supported drivers, and AMD/Intel/other accelerator attributes where exposed.
Optional vendor XML fields are not guaranteed across versions. Driver telemetry
and live GPU health events were not tested here. Persistent thermal history,
NVLink counters, system-wide event history and additional vendor providers remain
future work. Advanced observations are on demand rather than another continuously
running collection service. No system-wide privileged monitoring is added.

The existing source package maintainer and license limitations remain unchanged;
no public distribution license has been assigned.
