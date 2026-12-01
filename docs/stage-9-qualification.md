# Stage 9 qualification — application history

## Implemented scope

The App History page has 12 resizable/reorderable columns, numeric sorting, search,
reporting periods, collection enable/disable, retention, confirmed reset and CSV
export. The current-user Python/SQLite collector is installed as an opt-in systemd
user unit. The Vala GUI uses a versioned command protocol off the GTK thread.

| Check | Result |
|---|---|
| Python history accounting, storage and CLI tests | 11/11 passed |
| Live isolated collector/CLI smoke test | Passed; collected, stopped, reopened and reported real data |
| Existing native process action tests | 6/6 passed |
| Native address adapter | 1/1 passed |
| Native NVIDIA ABI fixture | 1/1 passed |
| Native C compile with `-Wall -Wextra -Werror` | Passed |
| Source contract tests | 12/12 passed |
| Declaration documentation checker | 1017/1017 detected declarations documented |
| Python and XML syntax; GSettings schema dry run | Passed |
| Vala, GTK, Meson build | Not run — toolchain absent |
| Vala history protocol and GTK template tests | Not run — toolchain absent |
| Installed systemd user-service lifecycle | Not run — no reachable user manager |
| Physical GPU/RAPL attribution | Not run — hardware/driver qualification needed |

The smoke test invoked the collector directly with a temporary XDG state directory,
waited for one interval, terminated it with SIGTERM, and reopened the report. It did
not enable or change host services. The other tests use isolated fixtures. The
native regression commands were run with the existing test programs and disposable
children. Source checks do not substitute for a compiled Vala/GTK application.

## Known limitations

- Observed matched lifetimes only; processes that start and exit between samples,
  unavailable executables or same-UID processes hidden by kernel policy are missed.
  The collector does not attribute scripts to their script filename or reconstruct
  arbitrary desktop process groups outside supported application scopes.
- Memory uses combined sampled RSS; shared pages may be counted more than once.
  Disk and GPU totals are partial observations, not complete per-application totals.
- Per-process network history is unavailable; GPU engine seconds depend on supported
  fdinfo clients. Cross-user sharing may be invisible. NVIDIA proprietary-only
  per-process telemetry and universal NPU accounting are not added by this stage.
- CPU-package energy is an estimate derived from available package RAPL counters and
  host busy CPU ticks. It is not measured application energy or a total-energy score.
  Counter wraps/resets and unsupported hardware produce unavailable values.
- The user unit is opt-in and does not enable lingering; collection occurs only while
  it runs. Login-only CPU/disk startup impact measurement is not implemented here.
- Retention is calendar-day UTC, not rolling exact hours; intervals are assigned to
  the ending day. When stopped, expiration is enforced on next report or mutation.
- Report limit is 2,048 application identities, with explicit truncation. The GUI
  refuses truncated CSV export. The DB main-file page cap is not a guarantee on WAL
  size during concurrent activity. Logical reset is not a secure erasure guarantee.
- No native Vala compilation claim is made, including the existing Stage 1–8 sources.

## Target qualification (Debian 13)

1. Build with `meson setup build --prefix=/usr`, `meson compile -C build`, and
   `meson test -C build --print-errorlogs`. Run the GUI tests under an isolated
   D-Bus session and Xvfb or a native graphical session.
2. Install and verify the service unit/helper paths, schema and resources. Check
   that installation does not activate the collector. Use a disposable test user.
3. Enable collection from App History; start and close a resource-using application.
   Close Processes; verify that the user unit remains active and accumulates data.
   Reopen Processes and confirm exited apps remain represented. Reboot the test VM,
   log in, and verify old records and continued collection.
4. Validate sorting, period selection, retention persistence, CSV export/overwrite
   and cancellation of a report when leaving the page. Verify reset while the
   collector is active and confirm no pre-reset interval is resurrected. Disable
   collection and ensure data stay readable but no new samples are stored.
5. On real hardware, compare CPU and disk totals with controlled procfs deltas;
   check DRM client deduplication and RAPL behavior on accessible domains, including
   counter resets. Verify absent permissions and unsupported drivers display dashes.
6. Measure collector CPU, memory and I/O overhead on a representative gaming and
   desktop workload. Verify reporting and writer behavior with a large database.
