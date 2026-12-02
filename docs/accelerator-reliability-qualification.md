# Accelerator accounting reliability (0.37.0)

## Scope and design

The release fixes the three reproduced 0.36.0 NVLink accounting defects. The
existing optional NVIDIA adapter continues to translate bounded read-only
vendor output into the common metric contract. It uses the existing collection
deadline, command limits and physical endpoint evidence. No new dependency,
privileged operation, database schema, protocol version or design-pattern
hierarchy is introduced. Desktop and headless clients consume the same
provider rows and coverage warnings.

## Corrections

- Counter occurrence tracking is independent of validity. Repeated fields
  invalidate that direction or error metric, including overflow, unsupported
  units and unavailable values. Unrelated valid counters remain visible.
  The field budget fails closed instead of accepting late duplicates.
- Both valid transmit and receive values are required in both samples before
  publishing either rate. Changed endpoint identities, missing directions,
  entirely missing active links and counter regressions produce coverage
  warnings. Rates are not fabricated from incomplete pairs. Raw observations
  remain separate from measured throughput.
- Optional error queries are bracketed by the same active endpoint evidence
  as payload observations. Error history can qualify independently when the
  payload command is unsupported. Missing or changed endpoint evidence leaves
  raw observations available without qualifying them for retention.
- The legacy vendor-health collector and the newer accelerator-history
  collector use the same boot-qualified endpoint identity and `events` unit
  for NVLink errors. The existing writer deduplicates identical series within
  a collection cycle. Previous boot-only `counter` history remains intact;
  no historical records are migrated, merged or relabeled. Queries pinned to
  the legacy series must select the new series for future NVLink errors.
  Cumulative errors are excluded from weighted gauge/rate history.

## Regression coverage

Six additional Python cases cover malformed duplicates in either order,
missing directions and entire active links, duplicate direct rate inputs,
error retention across endpoint replacement, error retention without payload
support, and actual temporary-database persistence with both collectors enabled.
The database regression checks that each cycle records one observation, each
replacement has a separate identity, and no weighted error series is created.
Existing specialist cases continue to cover valid pairs, zero observed rate,
resets, identity changes, bounds, configuration and the optional providers.

## Qualification boundaries

Source tests and simulated driver queries are not physical NVLink qualification.
The existing time and output budgets can prevent complete sampling. A reset or
replacement hidden entirely between identity observations cannot always be
identified. Error counter availability differs between driver versions and
hardware. Full native compilation, installed package checks, live BCC,
systemd/Polkit, real-time scheduling, physical accelerators, enterprise server
benchmarks and external Majoris OS integration require the target environment.
The owner's earlier Codex verification concerns an earlier checkout. No
approved distribution license or maintainer metadata is inferred.

## Executed qualification

The source gate passed on Debian 13 as ordinary user UID 65534: 260 executable
cases (226 Python, 11 native process/action, 1 native network, 6 native hardware,
6 JavaScript and 10 package-contract cases). Native C compilation with warnings
as errors, 2,699/2,699 declaration documentation checks, source syntax and exact
registration inventory, and all four benchmark suites passed. The required
native registration inventory is unchanged: 48 desktop and 46 headless.
Both complete native release gates stopped at missing Meson and Vala. The
actual source gate results and native preflight logs are in
`qualification-evidence-0.37.0/`. A source PASS does not establish complete
native compilation, hardware compatibility or production approval.

Debian native source package construction and extraction passed; the three
modified implementation and regression-test files matched byte for byte after
extraction. The distribution license and maintainer details still require
owner approval; no binary package installation or upgrade was performed.
