# Server Priority 4 qualification — 0.16.0

## Scope

Implemented private persistent host, workload and service observation history,
four independent retention tiers, bounded SQLite storage, configurable threshold
and counter rules with durable incidents, expanded diagnostic reports and local
Prometheus export. The existing Advanced System page consumes the shared read-only
protocol. The optional system and personal monitor units remain disabled by default.
Existing personal application history and previous server functions are preserved.

## Executed checks

| Check | Result |
| --- | --- |
| Python unit and source-contract tests (including 10 new tests) | 93 passed |
| JavaScript desktop integration tests | 6 passed |
| Native process and scheduling tests | 9 passed |
| Native network adapter | 1 passed |
| Native hardware adapters and fixture | 6 passed |
| Debian payload and ISO staging fixture tests | 4 passed |
| Total executed test cases | 119 passed |
| Declaration documentation checker | 2030/2030 |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Python, XML, SVG and JSON syntax | Passed |
| Systemd unit syntax | Passed (`systemd-analyze verify`, executable placeholder) |
| Live diagnostic helper | Passed; 66 rows, systemd and kernel log coverage restricted |
| Debian source package construction/extraction | Passed; native source assembled and extracted, executable rules preserved |

The history fixtures verify deduplicated observations, independent retention,
missing values, boot/lifetime separation, sustained thresholds, hysteresis,
recovery, counter resets, privacy and exclusive writer locks, configuration,
provider translation, partial collection, vendor counters and escaped export.
The Python suite was run with `ResourceWarning` promoted to an error.

## Not run

Vala, Meson, GTK4/libadwaita development tools and GLib schema/resource tools
are unavailable in this container. No new Vala code was compiled. The full 30
Meson registrations (28 for the headless profile), GTK UI, actual Debian binary
packages, installed service activation and shutdown, DynamicUser ownership
migration and hardware telemetry require Debian 13 qualification. The unit syntax
check substituted a harmless executable to check the unit settings, not actual
monitor execution. Kernel journal and systemd access were unavailable here.

## Remaining limitations

- History is sampled, staggered and bounded, not complete time-weighted accounting.
- System history is private; a normal GUI user cannot read the system database.
  Personal monitoring is opt-in and separate. No privilege escalation or public
  network endpoint is introduced.
- Historical results are tables with sample counts, extrema and timestamps, not
  a dedicated graphical time-series chart. New alerts are persisted and logged;
  the existing desktop notification rules remain unchanged.
- Kernel diagnostics classify visible warning records on demand, not a complete
  retained kernel log. Service restart counters, exact storage/GPU fault tracking
  and link-failure notifications are not comprehensive. Hardware and permissions
  determine counter availability. Overlapping cgroups may observe the same OOM.
- Database retention is subject to the hard page limit; fine samples may expire
  earlier under pressure. The SQLite rollback journal can use additional space.
- Large-server sampling and incremental cross-process collection are reserved for
  scalability qualification. Container/VM lifecycle operations and terminal UI
  remain later priorities. The distribution license is still owner-defined.
