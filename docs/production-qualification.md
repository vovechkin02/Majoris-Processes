# Final engineering and production qualification — 0.29.0

## Release status

This is a **source release candidate, not a production-qualified binary release**.
Feature development is frozen. Priority 3 from the 0.26.0 audit is a qualification
and hardening pass on 0.28.0. No new mandatory dependencies, privilege elevation,
public protocol, database schema, or user-facing feature changes were introduced.
Only this repository was available; no receiving Majoris Shell, Files, Disks, or
ISO builder checkout was changed. The owner must approve the distribution license,
copyright holder, and maintainer address before a public release.

## Implemented engineering work

- `tools/qualify_source.py` provides a reproducible, non-installing source gate,
  with separate logs, a versioned JSON report, test counts, and explicit failed
  or blocked states. Its success is never production approval. It parses Python,
  JSON and XML, compares static Meson registrations to the mandatory inventory,
  checks source/package version agreement, exercises the actual C helpers and
  runs the existing suites and benchmarks. Skips fail the source gate.
- `tools/check_package.py` now compares shipped unit directives against the
  configured source templates, rather than accepting a restriction appearing
  anywhere in text (including comments). Duplicate archive paths are rejected.
  Static activation screening includes the privileged socket accounting unit,
  quoted activation verbs and continued lines. It is a conservative screen, not
  proof of arbitrary shell behavior or live systemd drop-ins.
- `tools/stage_iso.py` checks the hash and metadata of the copied bytes before
  publishing the package through a non-replacing atomic link. It rejects
  redirected configuration/package directories, dangling or conflicting package
  paths, and cleans up temporary copies. Use a trusted, exclusively managed
  builder directory; this is not a sandbox for a hostile concurrent writer.
- `tools/qualify_release.py` checks Meson/Debian version agreement, duplicate
  mandatory registrations, the staged CLI version, and real staged workload and
  system observation helpers. It reports missing tools before building and
  requires an ordinary user for the native build gate. The existing log-only
  Debian test gate remains available. Installed CLI routing is tested separately
  through `tools/qualify_installation.py`, which also checks executable versions.
- `tests/benchmarks/live_collection.py` measures the read-only network, workload,
  and targeted PSS providers with row limits and coverage summaries. It does
  not emit raw socket or process details. The `--installed` mode exercises actual
  installed CLI routing. `tests/extended/qualify_socket_accounting.py` exercises
  test-owned loopback TCP and UDP payloads and checks the private snapshot, exact
  process lifetime, fresh generation, and observed deltas. It does not enable
  or attach the privileged service, and is intentionally not a mandatory Meson
  test on hosts without an explicitly enabled provider.

## Executed checks

The source gate was run as an ordinary user (UID 65534) in a Debian 13 sandbox.
Evidence and reproduction logs are in [qualification-evidence](qualification-evidence/).

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 172 passed |
| Native process/scheduling tests | 10 passed |
| Native network test | 1 passed |
| Native hardware ABI fixture tests | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package-contract fixtures | 8 passed (4 additional cases) |
| Total executable tests | 203 passed; no skips |
| Declaration documentation checker | 2514/2514 |
| Native C helpers and NVML fixture | Compiled with `-Wall -Wextra -Werror` |
| Static source syntax and exact test manifest | 97 parsed files, 42 desktop / 40 headless registrations |
| Systemd unit syntax | Passed with temporary configured executable paths and man-page lookup disabled |
| Read-only provider measurements | Passed, with coverage limitations reported |
| Native source package construction and extraction | Passed; extracted file contents match the constructed source |

The package regression fixtures include unsafe/duplicate unit directives,
explicit activation of the socket-accounting package, symlink redirection,
atomic staging cleanup and fail/skip/block qualification handling. The test
log contains deliberate failure-state examples from the qualification-tool
fixture; the enclosing eight-case suite passed. The C tests use disposable
children and a fake NVIDIA ABI library, not physical hardware. The source gate
is not a replacement for the complete compiled Meson suites. The registration
counts are unchanged; new cases extend the existing package-contract group.

### Performance observations

These are measured results on this sandbox only, not portable thresholds or
large-server production results. Synthetic presentation uses the real CLI
selection/sort routine; history aggregation uses the real application accounting
routine with deterministic paired records. Peak values are traced Python
allocations, not whole-process RSS.

| Workload | Median | Peak traced allocation |
| --- | ---: | ---: |
| Sort 500 process rows | 0.116 ms | 18,752 bytes |
| Sort 2,000 process rows | 0.530 ms | 74,176 bytes |
| Sort 10,000 process rows | 3.542 ms | 747,368 bytes |
| Sort 50,000 process rows | 28.989 ms | 4,171,576 bytes |
| Filter/sort 50,000 rows | 7.501 ms | 18,811 bytes |
| Aggregate 4,096 paired process observations | 8.353 ms | 1,023,296 bytes |

| Live read-only provider (three runs) | Median | Returned rows | Warning/continuation samples |
| --- | ---: | ---: | ---: |
| Connections, limit 128 | 683.031 ms | 49 | 3/3 |
| Workloads, limit 64 | 1193.485 ms | 1 | 3/3 |
| Targeted PSS, scan limit 128 | 775.742 ms | 1 | 0/3 |

The sandbox has a restricted kernel/procfs/cgroup inventory. These timings do
not establish behavior on a large production server, and a warning or
continuation is not full coverage. No timing gate was invented for a machine
that has not been benchmarked.

## Security and standards review

The package and staging corrections close concrete release-tooling gaps without
changing process or workload mutation authorization. The optional socket provider
is still root-operated only after explicit administrator activation. Its BPF
entry/return credential and lifetime checks, private UID publication and loss
handling were reviewed at source level. No verifier result, real probe behavior,
credential-transition isolation, or kernel overhead is claimed. The new harness
provides a reproducible test of observable TCP/UDP byte deltas; it does not
establish all isolation or loss properties. Use the two-UID and lifecycle checks
in [release engineering](release-engineering.md) before enabling it in production.

The existing source-level Facade (CLI/provider dispatch), adapters (procfs,
systemd and runtime providers), and GObject Observer relationships are retained.
Release verification and staging use direct functions with explicit inputs and
ownership; there is no independently varying implementation requiring another
GoF class hierarchy. New functions and tests have declaration-adjacent docstrings.
The checker verifies documentation presence, not every requirement of v1.8;
full formatting, ownership, cancellation, generated-C and ABI reviews must be
completed against the actual toolchain. No unrelated repository-wide formatting
or public symbol rename was performed.

## Blocked or not executed

| Gate | Status and reason |
| --- | --- |
| Desktop native Meson build and complete tests | Blocked: Meson, Vala and development dependencies missing |
| Headless native Meson build and complete tests | Blocked: Meson, Vala and development dependencies missing |
| Dependency installation | Attempted apt index update; Debian mirror DNS resolution failed |
| Desktop and headless binary package build | Build dependency preflight failed; no `.deb` produced |
| Lintian and binary install/upgrade/remove/purge | Not run; no binary packages, missing debhelper/lintian |
| GSettings compilation and GTK templates | Not run; GLib/GTK development tools missing |
| BCC attachment, verifier and live loopback counter gate | Not run; BCC absent, no authorized qualification service |
| Physical GPU/NPU, perf and runtime daemon actions | Not run; fixtures only |
| Large-server native collection, UI responsiveness and real GNOME 48 session | Not run; target environments required |
| Shell, Files, Disks and ISO end-to-end integration | Not run; receiving repositories and built image required |
| Public distribution approval | Blocked on owner-approved license, copyright and maintainer |

Both strict release gates were invoked and failed preflight. `dpkg-checkbuilddeps`
reported missing packages in both profiles. Do not replace these failures with
successful source-only evidence. No monitoring service was enabled, no real
runtime or workload mutation was attempted and no binary package was installed.

## Target handoff

Follow [release engineering](release-engineering.md), including the clean native
builds, exact mandatory results, binary package inspection, disposable-VM
installation and upgrade, optional BCC isolation checks, and real ISO integration.
Use [desktop-navigation](../integration/desktop-navigation.md) for the receiving
Files/Disks contracts and [live-build](../integration/live-build/README.md) for
hash-verified package staging. Fix only proven defects during the feature freeze;
re-run both native gates and source checks after each correction. Release only
when the full matrix passes and the owner approves distribution metadata.
