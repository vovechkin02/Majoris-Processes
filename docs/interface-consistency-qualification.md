# Interface and feature consistency — 0.26.0

## Scope

The third completion priority builds on the supplied 0.25.0 source. All previous
provider APIs, installed paths, runtime authorization contracts, historical database
schemas and mandatory dependencies remain unchanged. New options are additive.

| Area | Implementation |
| --- | --- |
| Workloads | GtkTreeListModel and GtkTreeExpander for observed cgroup rows; nearest observed parent; sibling sorting; visible expansion and lifetime selection restoration |
| Historical comparison | Up to four returned compatible series with one unit and resolution, distinct line patterns, explicit gaps and a text legend; exact single-series queries retained |
| Health rules | Typed personal rule selector, add/edit/remove staging, threshold direction, recovery, duration and counter mode; existing full-config validation and confirmed atomic save |
| Notifications | One desktop publication/withdrawal boundary; suppression of overlapping default events while a matching live notice exists; live recovery withdrawal |
| Scheduler | Graphical normal, batch and idle selection using the existing native lifetime guard and non-atomic thread-group operation |
| Terminal | Six additional views (15 total), all nine inspection sections, cancelable exact-lifetime property requests, startup history scope/period/resolution |
| Hardware counters | Fixed one-second host, PID/lifetime, logical CPU or canonical cgroup scope; IPC and cache miss percentage from unique fully running event pairs |

No new elevated operation or background collector is introduced. Per-rule changes
are staged in a draft, not applied directly by widget callbacks; invalid drafts
cannot bypass the existing Python configuration validator. The existing manual
JSON editor is available in the Advanced JSON draft expander. Resource rule
matching remains literal or trailing-star prefix; metric names are exact.

Targeted perf queries use fixed arguments and existing kernel permissions. PID
and cgroup identity checks occur both before and after the sample, but cannot
make numeric PID or path selection atomic. Cgroup targeting requires a canonical
non-root path without comma/list expressions or symlinks. Incomplete, repeated
or unsupported event values cannot contribute to derived ratios. See the upstream
[perf-stat manual](https://man7.org/linux/man-pages/man1/perf-stat.1.html) for the
provider's target and CSV contracts.

## Executed qualification

| Check | Result |
| --- | --- |
| Python unit and source-contract tests | 159 passed (6 new) |
| Native process/scheduling tests | 10 passed |
| Native network test | 1 passed |
| Native hardware ABI fixture tests | 6 passed |
| JavaScript integration tests | 6 passed |
| Debian package-contract fixture tests | 4 passed |
| Total executed tests | 186 passed |
| Declaration documentation checker | 2436/2436 |
| Native C compilation | Passed with `-Wall -Wextra -Werror` |

The six new tests cover derived counter coverage and duplicate suppression,
process lifetime checks before and after sampling, exact CPU and cgroup target
validation (including traversal and symlink refusal), CLI routing, all terminal
inspection sections and cancellation state, and GTK XML/build registration.
Provider counter fixtures mock perf results; the package suite uses synthetic
binary packages. The existing PTY terminal test passed. The required Meson
registration inventory contains 40 desktop and 38 headless registrations; the
full compiled suites were not run.

## Outstanding qualification and design decisions

Vala, Meson, GTK development and GSettings compilation tools are unavailable in
this environment. The Vala changes have not been compiled or run. XML parsing
and source-contract checks are not GTK runtime validation. On Debian 13, build
both profiles and verify tree expansion and selection through live refreshes,
chart gaps and legend rendering, form creation/edit/removal and save/reload,
notification recovery and duplicate suppression, and scheduler selection on a
disposable child. Live perf is unavailable in this environment; verify each
scope and actual perf output/coverage on supported hardware, including hybrid
PMUs and permission denial. Previously outstanding BCC, runtime lifecycle,
installed binary package and ISO qualification remain outstanding.

The hierarchy contains only the current bounded page; sorting is among siblings,
not globally across pages. Expansion state is retained for currently visible
branches, not a persisted user tree layout. Historical comparison uses the
selected series plus the first compatible distinct series in the returned page
(up to four); it is not arbitrary multi-query overlay selection or mixed-unit
plotting. The raw single-series query remains useful for complete retained
series. Existing live notification thresholds and persistent rule evaluation
remain separate policies, with unified delivery rather than a new common alert
engine; overlapping distinct rules may still report separate incidents. System
health configuration remains administrator-managed. Terminal history is tabular,
not graphical, and advanced counter target selection is available in GTK and
the one-shot CLI rather than a separate terminal form. Hardware sampling is
on demand, not a continuous PMU history collector. No real-time/deadline
scheduler policies, remote fleet management, or other specialist features are
introduced. The declaration checker establishes documentation coverage, not full
standards compliance or production readiness.

Additional checks passed: Python/JSON/XML/UI/SVG syntax (92 files), live host
and logical-CPU requests correctly reporting unavailable perf, Debian native
source package construction and extraction (unsigned source package). ZIP
integrity was verified after packaging.
