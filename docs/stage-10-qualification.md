# Stage 10 — Advanced diagnostics qualification

## Implemented scope

The Processes and Details action menus open a GTK XML diagnostic window for the
selected process lifetime or a system-wide request. The installed Python helper
uses procfs, the standard resource module, and optional GDB/coredumpctl tools.
It runs without elevation or shell evaluation. Read-only requests are bounded;
core and soft-limit operations require explicit GUI confirmation.

- Open-file search matches existing absolute paths by device and inode, otherwise
  uses literal substring matching against visible descriptor targets. Results
  include PID, start ticks, descriptor number, and escaped target text.
- Five thread observations at 250 ms intervals show waiting channels and available
  kernel stacks, not full user-space stack traces or an inferred lock graph.
- System and process reports omit environment and command line; selected output
  can be exported as private local text. Other kernel metadata may be sensitive.
- Recent crash records use optional coredumpctl list; crash details and extraction
  are not yet implemented.
- Optional GDB generates ELF core files in private temporary directories, capped
  at 512 MiB per file, with a 45-second debugger timeout. Failed output is removed.
  Successful dumps can contain secrets and require manual cleanup. The file magic
  check is not a full ELF integrity validator.
- Five supported soft resource limits preserve their hard limits. Kernel permission
  checks apply. Numeric PID operations retain a race between validation and use;
  neither GDB nor prlimit is an atomic pidfd operation.

## Executed checks

| Check | Result |
|---|---|
| Diagnostic Python unit/live-child tests | 7 passed |
| History tests | 11 passed |
| Source contracts | 13 passed |
| Native C compilation with warnings as errors | Passed |
| Process native regressions | 6 passed |
| Network adapter | 1 passed |
| NVIDIA ABI fixture | 1 passed |
| Declaration documentation checker | 1057/1057 |
| XML parsing and Python syntax | Passed |
| Vala/Meson/GTK build and GUI | Not run: tools unavailable |
| GResource and GSettings compiler validation | Not run: tools unavailable |
| Real GDB core generation and coredumpctl | Not run: tools unavailable |

## Target qualification

On Debian 13 install the README build dependencies, plus optional `gdb` and
`systemd-coredump` for live diagnostic tests. Run `meson setup build`,
`meson compile -C build`, `meson test -C build --print-errorlogs` and install the
project into the configured prefix before testing its helper integration.
Open both diagnostics entry points. Search a file held by a disposable child,
verify stale process failure, sample a blocked thread, export a report, inspect
crash records, change a disposable child's soft file-descriptor limit, and create
an ELF core of a disposable authorized target. Verify the target resumes, the
output is private, and the file is removable. Exercise missing tools, denied
ptrace, timeout, size limits and a process exiting during diagnostics. Do not
weaken host ptrace restrictions to make tests pass.

Remaining work: structured crash details and dump retrieval, user-space stack
sampling and deeper lock dependency analysis, improved cancellation, and an
explicit core destination/cleanup workflow. Existing Stage 1–9 native GUI and
hardware qualification remains outstanding.
