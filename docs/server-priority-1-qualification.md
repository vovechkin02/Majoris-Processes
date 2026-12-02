# Version 0.13.0 — Server Priority 1 qualification

## Baseline

The supplied `Majoris-Processes(1).zip` is the owner's Codex-corrected 0.12.1
checkout. Its corrections were preserved; the changes in this release are limited
to the server foundation, related GUI collector wiring, package/release tooling,
new tests and a test-fixture SQLite connection cleanup. No existing feature was
removed. The owner reported a successful earlier native build; the new native
code has not been compiled in this environment.

## Executed checks

| Check | Result |
|---|---|
| Python unit/source-contract suites (includes six new headless cases) | 64 passed |
| JavaScript desktop graph and window suites | 6 passed |
| Native process and metadata suites | 8 passed |
| Native network suite | 1 passed |
| Native hardware suites | 6 passed |
| Release and split-package fixture suites | 4 passed |
| Total executable test cases | 89 passed |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |
| Python suite with `ResourceWarning` treated as an error | 64 passed; previous migration-fixture connection closed |
| Declaration documentation checker | 1805/1805 |
| Python, XML/UI, SVG, JSON syntax | Passed |
| Debian source package assembly and extraction | Passed; executable `debian/rules` and changed sources preserved |
| Systemd system unit syntax | Verified with installed `true` substituted for the not-yet-installed command; manual-page lookup disabled |
| Full/headless mandatory registration inventory | 27/25 specified; synthetic gate fixtures passed, not compiled Meson test execution |

The six new Python cases exercise protocol validation, missing-versus-zero
semantics, terminal and CSV escaping, child time/output limits, private cache
publication/staleness, command validation/filtering and package boundaries.
Package fixtures construct and inspect non-runnable Debian archives for all five
package names and stage each independently using a digest-pinned ISO adapter.
Native regression tests use disposable children and optional vendor ABI fixtures.

## Unexecuted checks and release gates

The environment is Debian 13 but lacks `valac`, Meson, GLib development headers,
JSON-GLib development headers, and GTK/libadwaita development packages. The Debian
package mirror cannot be resolved. Consequently, neither the new Vala snapshot
coordinator test nor the compiled headless backend integration test, full Vala/GTK
build, compiled schemas/resources, real Debian binary package assembly,
installation/upgrade, or live systemd system-service qualification was run.

Before release:

1. Build both default and `-Ddesktop=false` Meson configurations on Debian 13.
2. Run the respective 27/25 registered tests without skips. Confirm native
   headless queries and disposable-child signal operations in a session with no
   graphical environment, and run the unchanged nine-page desktop integration test.
3. Build the split Debian binary packages in the default and headless source
   profiles. Verify file ownership, ELF dependencies, no graphical package pulled
   in for headless installations, migration from the previous monolithic package,
   generated maintainer scripts, and optional unit activation behavior.
4. On a disposable real systemd server, enable the optional unit explicitly,
   verify fresh private observations and denied access by unrelated users, test
   stop/restart, and confirm the unit remains off on a fresh installation.
5. Measure live collection and UI latency at server-scale process counts. The new
   cache coalesces observations within a process, not across separate executables;
   the service currently takes paired snapshots each cycle and retains only the
   latest host performance observation. No historical daemon, remote API, system-wide
   process inventory broker, workload administration, or TUI is claimed here.

Public redistribution still requires an owner-approved license, copyright and
maintainer metadata. External Desktop Shell, Files, Disks and ISO Builder changes
remain separate repository work.
