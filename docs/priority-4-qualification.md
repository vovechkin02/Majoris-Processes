# Priority 4 qualification — 0.11.5

## Scope

Extends the supplied Priority 3 source without changing application identity,
settings, history schema, existing process actions or diagnostic operation indices.
The existing Python diagnostic adapter is retained; no new mandatory dependency or
privileged helper is added.

| Area | Implementation and limits |
|---|---|
| User-space sampling | Two GDB snapshots, 32 frames per thread, up to 128 observed threads, 15 seconds per invocation. GDB must support Python and attach must be permitted. Frames omit argument values; symbols and source information may be absent. Intrusive sampling temporarily stops the target. Threads created after enumeration may escape the count check; output and execution limits still apply. |
| Wait analysis | Bounded `/proc/locks` blocked-request nesting plus existing wait-channel/kernel-stack samples. Reports explicit outgoing relationships and blocked dependents, bounded traversal, unknown OFD owners and truncation. Not a universal mutex, futex, deadlock or wait-chain reconstruction. Relationships are point-in-time PID observations, not validated identities for every participant. |
| Crash inspection | Journal metadata projected into an exact boot/PID/timestamp selector, requiring one visible record before and after `coredumpctl info`. Missing records, permissions and duplicate selectors fail explicitly. Crash IDs are copied from the list into the selected operation. Journal rotation and changes can make a selection unavailable. |
| Existing crash retrieval | Same exact selector, `coredumpctl dump` into private pending storage; no modification of journal originals. Requires systemd-coredump and a retained accessible file. |
| Core storage | Private XDG state directory, advisory operation lock, maximum eight managed completed/pending artifacts, 512 MiB per file. Validates ELF type, ordinary program table and file-backed segment bounds before publication. Extended program numbering is rejected. Validation is structural, not a proof of all debugger content. |
| Export and cleanup | Native GTK Save chooser; private exclusive creation without overwrite, cancellation cleanup, deletion only of validated managed entries. Interrupted pending entries can be listed and removed. Existing Stage 10 temporary cores remain the user's responsibility. No secure erasure guarantee. |
| Cancellation | GTK async helper communication and SIGTERM; helper checks cancellation during enumeration, subprocess waits and file copying. External tools receive group termination then forced termination if needed; direct child is reaped. Side effects already completed cannot be undone. Filesystem or kernel stalls, abrupt host/GUI termination and forcibly killed tools cannot guarantee immediate cleanup. |
| Lifetime safety | Pidfd liveness, pinned proc directory and numeric path/owner/start-time checks before and after intrusive operations. GDB's post-attach identity gate and action execute in one debugger Python command. Attach itself and numeric prlimit retain a residual race; a concurrent hard-limit change also cannot be made atomic. |

Upstream interface references: [coredumpctl(1)](https://www.freedesktop.org/software/systemd/man/latest/coredumpctl.html),
[systemd-coredump(8)](https://www.freedesktop.org/software/systemd/man/latest/systemd-coredump.html).

## Executed checks

| Check | Result |
|---|---:|
| Extended diagnostics tests | 11/11 passed |
| Stage 10 diagnostics regression | 7/7 passed |
| Native process and metadata tests | 8/8 passed |
| Native hardware adapter fixtures | 5/5 passed |
| Network adapter | 1/1 passed |
| History regression | 11/11 passed |
| Resource accounting regressions | 11/11 passed |
| Source contract | 15/15 passed |
| Desktop graph model | 3/3 passed |
| Total executed tests | 72/72 passed |
| Native C compilation | GCC `-Wall -Wextra -Werror` passed |
| Declaration documentation checker | 1627/1627 documented (heuristic, not semantic proof) |
| Strict GSettings schema validation | Passed |
| Python AST, XML and JSON syntax | Passed |
| Vala/GTK, GDB, live crash retrieval and GUI tests | Not run |

The container lacks Vala, Meson, GTK/libadwaita development tooling, GDB and
coredumpctl. Synthetic ELF and crash fixtures qualify the storage and selector
logic, not real debugger output or systemd integration. The cancellation test uses
an actual disposable external subprocess. Previous target-specific qualification
remains outstanding.

## Target qualification

Run `meson setup build`, `meson compile -C build` and
`meson test -C build --print-errorlogs` under Debian 13. Install optional GDB with
Python support and systemd-coredump. Use disposable current-user processes and test
ptrace-permitted and denied sampling, process exit, cancellation during attach and
dump generation, a real ELF dump, exact crash selection across boots, unavailable
stored cores, and local export/delete. Verify no unrelated process is modified,
that the target resumes after interrupted debugging, and that cleanup does not
remove systemd originals or user exports. Verify cancellation/close and GTK control
state on the target desktop. Do not elevate the GUI or weaken ptrace restrictions.

Priority 5 desktop integration completion and Stage 12 qualification and packaging
are outside this pass.
