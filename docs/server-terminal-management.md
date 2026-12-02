# Server Priority 6 — Interface and terminal management

## Usage

Install `majoris-processes-cli` and its existing core dependency, or build with
`-Ddesktop=false`. The interactive front end uses Python's standard curses binding
(no GTK dependency). The native snapshot executable remains the collector.

```sh
processes tui --interval 5
processes list --uid 1000 --state R --sort cpu_percent --descending --units iec
processes list --kernel yes --format json
processes top --sort socket_bytes_per_second --descending --count 3
```

The existing `top` command remains a noninteractive repeated snapshot command.
JSON and CSV retain raw values, even when table-unit preferences are supplied.

| Key | Behavior |
| --- | --- |
| Tab / Shift+Tab | Cycle Processes, Performance, Services, Users, Workloads, Connections, Containers / VMs, System Events |
| Up / Down / Page Up / Page Down | Navigate visible rows |
| `/` | Edit search; Enter ends editing; Escape exits editing |
| `c` | Clear search |
| `s` / `r` | Next sort key / reverse direction |
| Space | Pause/resume future collection |
| `u` / `b` | Toggle decimal/IEC size or network bits/bytes |
| `k` / `z` / `x` | Request terminate/suspend/resume for the selected process |
| `y` | Confirm the displayed exact PID and start ticks; any other key cancels |
| `q` / Escape | Quit |

Search supports a text substring and optional leading `uid:1000`, `state:Z`, and
`kernel:yes` or `kernel:no` qualifiers. State letters are case-sensitive. The
terminal process list uses host-normalized CPU values and does not combine socket
payload traffic with unit IP counters. Only visible fields are searched. The
terminal is local; an SSH session uses the remote host's own installed command.

The worker invokes the existing fixed local backends. Only one request is in
flight; switching views or quitting cancels a read and reaps its subprocess.
No terminal action requests additional credentials or elevates privileges. A
confirmed signal uses the existing native lifetime guard; an accepted signal is
not a guarantee that the target has exited. An already submitted mutation is not
claimed to be canceled when quitting. A displayed selection is not an authority
for other runtime management commands. Those remain available through the explicit
CLI commands introduced in previous priorities.

## Desktop changes

The sort list covers the 17 consumer and 43 Details columns. Sorting remains
within sibling groups. Unavailable measurements sort last in either direction;
network payload and unit IP rates are ordered separately. Identity ticks are
compared as integers. Affinity, context-switch pairs and other compound text
fields use textual ordering. The existing default filter settings remain stable;
additional state, kernel-thread and UID filters are per-view choices. `uid:1000`
can precede a text search, and existing exact cgroup navigation is unchanged.

Services, Users, Startup Apps, App History and File Systems expose visibility
menus using the existing persistent column layouts. The identity column cannot
be hidden. General, Resources, Security and Diagnostics process properties use
field/value tables; the explicit sensitive Environment view remains text-only.
Kernel memory fields in the property tables and explicit byte measurements in
Advanced System respect the byte-unit setting; original source units and raw
report data remain available. Workload and advanced-system routes remain visible
but report missing providers or unavailable cgroups rather than pretending that
an unsupported resource has zero usage. Existing capability-specific optional
vendor and manager controls remain scoped to their relevant views.

## Boundaries

The terminal frontend is intentionally a standard-library Python presentation
adapter to the already shipped Python CLI and native Vala collectors. It does
not implement a second procfs reader or any new privileged operation. It is not
a replacement for the full desktop properties and diagnostics experience. There
is no in-terminal service/container mutation UI or graphical history chart.
The visible columns adapt to terminal width; narrow displays omit trailing fields.
Search entry supports ASCII keyboard input; output is sanitized and Unicode
process names remain displayable subject to terminal width. Sorting large
inventories occurs only when data or presentation filters change; large-server
latency, overhead and coverage are Priority 7 qualification work.


## Management and diagnostics (0.22.0)

The terminal includes service details with verified identity tokens and retains
its service-performance view. Use `--user` to select the current-user manager
and `--vendor` to opt into runtime queries. Press `i` to view a record or exact
process lifetime, `m` to stage an action, Enter to review and `y` to submit.
Escape or a nonaffirmative confirmation key cancels. Process scheduling accepts
`nice VALUE`, `affinity CPU-LIST`, and `io-priority POLICY`. Workload management
accepts `freeze`, `thaw`, and `set PROPERTY VALUE` (runtime-only). Service and
runtime operations use the same allowlisted helpers as the one-shot CLI.

`processes nice PID TICKS VALUE --yes` and `processes affinity PID TICKS CPU-LIST
--yes` operate on observed threads with existing permission checks. Public
`diagnostic` supports `report`, `sample`, `wait`, `stacks`, `core`, `crashes`,
`crash-info`, `crash-dump`, `dump-list`, `dump-export`, and `dump-delete`.
Use `--pid` and `--start-time-ticks` for targeted reports and process diagnostics,
`--identifier` for exact crash or dump identifiers, and `--destination` for an
exclusive export. Debugger attachment, core creation, crash retrieval, export
and deletion require `--yes`. Attachment temporarily stops the target and
cores may contain sensitive data. Existing private quotas and current-user
restrictions apply. JSON/CSV preserve the report; table output escapes controls.


## Advanced read-only targets and freshness (0.28.0)

Press `t` in Proportional Memory or Hardware Counters. Edit a fixed target
expression; Enter commits, Ctrl+U clears the draft, Escape cancels without
changing the previous target. PSS accepts `all` or distinct pairs `uid UID`,
`group uid|workload|service|application`, `cgroup PATH`, and `limit COUNT`.
Use `n` and `f` to advance and reset a PSS page. Hardware counters accept `host`,
`pid PID TICKS`, `cpu INDEX`, or `cgroup PATH`. Quoted paths are parsed into
fixed argument vectors, never executed by a shell. Targets are kept during view
switches within a session; continuation resets when switching views or changing
the target. Existing provider validation and permissions apply. New target
requests invalidate old results, including in-flight collections. Unpause to
collect if the session is paused.

Latest Measurements exposes the private history scope chosen at startup and
per-series age/staleness fields. The observation header uses the backend's
monotonic snapshot time when available, otherwise time since the response.
For retained data the header describes the query, not the age of each stored
measurement; the row timestamp and age remain authoritative. Detailed records
remain available with `i`, including rows whose coverage metadata is not visible
in a narrow terminal. The query warning describes missing or bounded coverage.
