"""Interactive, local terminal presentation over the existing snapshot protocol."""

import curses
from concurrent.futures import ThreadPoolExecutor
import shlex
import threading
import time

VIEWS = (
    ('Processes', ('list',), 'processes',
     ('pid', 'user', 'name', 'state', 'cpu_percent', 'resident_bytes',
      'disk_bytes_per_second', 'socket_bytes_per_second', 'gpu_percent')),
    ('Performance', ('performance',), 'performance', ('resource', 'metric', 'value', 'unit')),
    ('Services', ('service-details',), 'service-details',
     ('resource', 'value', 'SubState', 'NRestarts', 'MemoryCurrent', 'TasksCurrent')),
    ('Users', ('users',), 'users', ('uid', 'name', 'session', 'state', 'processes', 'cpu_percent', 'resident_bytes')),
    ('Workloads', ('workloads',), 'workloads', ('path', 'cpu_percent_one_core', 'memory.current', 'pids.current', 'cpuset.mems.effective')),
    ('Connections', ('connections',), 'connections', ('protocol', 'local', 'remote', 'state', 'owners')),
    ('Containers / VMs', ('containers',), 'containers', ('resource', 'metric', 'value', 'target')),
    ('System Events', ('system-events',), 'system-events', ('resource', 'metric', 'value')),
    ('Service Performance', ('services', 'system'), 'services',
     ('name', 'state', 'startup', 'cpu_percent_one_core', 'memory_bytes')),
    ('System History', ('system-history',), 'system-history',
     ('observed', 'resource', 'metric', 'value', 'unit', 'count')),
    ('Availability', ('system-availability',), 'system-availability',
     ('observed', 'resource', 'metric', 'value', 'unit')),
    ('Completed Processes', ('exit-accounting',), 'exit-accounting',
     ('uid', 'pid', 'command', 'cpu_seconds', 'elapsed_seconds')),
    ('Retained Exits', ('exit-accounting', '--retained'), 'exit-accounting',
     ('uid', 'pid', 'command', 'cpu', 'elapsed')),
    ('Proportional Memory', ('proportional-memory',), 'proportional-memory',
     ('resource', 'pss_bytes', 'observed_processes', 'unavailable_processes')),
    ('Hardware Counters', ('hardware-counters',), 'hardware-counters',
     ('resource', 'metric', 'value', 'unit', 'detail')),
    ('Latest Measurements', ('metrics',), 'metrics',
     ('resource', 'metric', 'value', 'unit', 'age_seconds', 'stale')),
    ('App History', ('app-history', 'report-json', '7'), 'app-history',
     ('name', 'cpu_seconds', 'average_rss_bytes', 'read_bytes', 'write_bytes')),
    ('Startup Apps', ('startup',), 'startup', ('target', 'name', 'source', 'status', 'impact')),
    ('Personal Health Rules', ('health-config',), 'health-config', ('resource', 'metric', 'value')),
    ('Application Unit History', ('app-history', 'unit-report-json', '7'), 'app-history',
     ('unit', 'observed_application_id', 'cpu_seconds', 'read_bytes', 'write_bytes',
      'unit_ip_received_bytes', 'unit_ip_sent_bytes')),
    ('NUMA and Memory', ('numa',), 'numa', ('resource', 'metric', 'value', 'unit', 'detail')),
    ('Accelerator Health', ('accelerators',), 'accelerators',
     ('resource', 'metric', 'value', 'unit', 'detail')),
)
INSPECTION_SECTIONS = ('general', 'resources', 'threads', 'files', 'maps', 'network',
                       'security', 'limits', 'diagnostics')


def target_arguments(kind: str, text: str) -> list[str]:
    """Parse a fixed read-only target grammar, never shell commands or arbitrary flags."""
    if len(text) > 4096:
        raise ValueError('Target is too long')
    words = shlex.split(text)
    if kind == 'app-history':
        if len(words) == 2 and words[0] == 'days' and words[1] in ('0', '1', '7', '30', '90'):
            return [words[1]]
        raise ValueError('Use days 0, 1, 7, 30, or 90 (0 = all retained history)')
    if kind == 'numa':
        if words == ['host']:
            return []
        if len(words) == 3 and words[0] == 'pid':
            if row_identity({'pid': bounded_decimal(words[1], 1, 2**31 - 1),
                             'start_time_ticks': words[2]}) is not None:
                return ['--numa-pid=' + words[1], '--numa-start-ticks=' + words[2]]
        raise ValueError('Use host or pid PID TICKS')
    if kind == 'hardware-counters':
        if words == ['host']:
            return []
        if len(words) == 3 and words[0] == 'pid':
            if row_identity({'pid': bounded_decimal(words[1], 1, 2**31 - 1),
                             'start_time_ticks': words[2]}) is None:
                raise ValueError('Provide exact PID and observed start ticks')
            return ['--perf-pid=' + words[1], '--perf-start-ticks=' + words[2]]
        if len(words) == 2 and words[0] == 'cpu':
            bounded_decimal(words[1], 0, 1048575)
            return ['--perf-cpu=' + words[1]]
        if len(words) == 2 and words[0] == 'cgroup':
            validate_path(words[1])
            return ['--perf-cgroup=' + words[1]]
        raise ValueError('Use host, pid PID TICKS, cpu INDEX, or cgroup PATH')
    if kind != 'proportional-memory':
        raise ValueError('Target editing is unavailable in this view')
    if words == ['all']:
        return []
    if not words or len(words) % 2 or len(words) > 8:
        raise ValueError('Use uid UID, group GROUP, cgroup PATH, limit COUNT (combine pairs)')
    options = {'uid': '--pss-uid=', 'group': '--group-by=', 'cgroup': '--cgroup=',
               'limit': '--scan-limit='}
    used = set()
    result = []
    for key, value in zip(words[::2], words[1::2]):
        if key not in options or key in used:
            raise ValueError('Unknown or duplicate PSS target field')
        used.add(key)
        if key == 'uid':
            bounded_decimal(value, 0, 2**32 - 2)
        elif key == 'limit':
            bounded_decimal(value, 1, 4096)
        elif key == 'group' and value not in ('uid', 'workload', 'service', 'application', 'desktop-application'):
            raise ValueError('Unknown PSS grouping')
        elif key == 'cgroup':
            validate_path(value)
        result.append(options[key] + value)
    return result


def bounded_decimal(value: str, minimum: int, maximum: int) -> int:
    """Validate numeric input before conversion and preserve canonical decimal syntax."""
    if (not value.isascii() or not value.isdecimal() or len(value) > 20 or
            not minimum <= int(value) <= maximum or str(int(value)) != value):
        raise ValueError('Invalid numeric target')
    return int(value)


def validate_path(path: str) -> None:
    """Reject noncanonical cgroup paths before passing them to the existing provider."""
    if (not path.startswith('/') or len(path) > 4096 or '\x00' in path or
            (path != '/' and any(part in ('', '.', '..') for part in path[1:].split('/')))):
        raise ValueError('Expected a canonical cgroup path')


def row_identity(row: dict) -> tuple | None:
    """Return a validated process lifetime, never a PID alone."""
    pid, ticks = row.get('pid'), row.get('start_time_ticks')
    if (type(pid) is int and 0 < pid <= 2**31 - 1 and isinstance(ticks, str)
            and ticks.isascii() and ticks.isdecimal() and len(ticks) <= 20
            and 0 < int(ticks) <= 2**64 - 1 and str(int(ticks)) == ticks):
        return pid, ticks
    return None


def management_request(view: int, row: dict, text: str) -> tuple[list[str], str]:
    """Build a fixed backend request from a selected observation and allowlisted action."""
    words = text.strip().split(maxsplit=2)
    action = words[0] if words else ''
    if view == 0:
        target = row_identity(row)
        if target and action in ('nice', 'affinity', 'io-priority', 'scheduler') and len(words) == 2:
            return [action, str(target[0]), target[1], words[1], '--yes'], action
        if target and action == 'limit' and len(words) == 3:
            bounded_decimal(words[2], 0, 2**63 - 1)
            return ['resource-limit', str(target[0]), target[1], words[1], words[2], '--yes'], 'resource-limit'
    elif view == 3:
        target = row.get('target', '')
        identity = row.get('identity', '')
        allowed = ('terminate-user',) if target.startswith('uid:') else ('lock', 'activate', 'terminate')
        if (identity and target.startswith(('uid:', 'session:')) and action in allowed and len(words) == 1):
            return ['session-control', target, identity, action, '--yes'], 'session-control'
    elif view == 2:
        if (row.get('target') and row.get('identity') and row.get('manager') in ('system', 'user')
                and action in ('start', 'stop', 'restart', 'reload', 'reset-failed', 'enable',
                               'disable', 'mask', 'unmask') and len(words) == 1):
            arguments = ['service-control', '--target=' + row['target'],
                         '--identity=' + row['identity'], '--action=' + action, '--yes']
            if row['manager'] == 'user':
                arguments.append('--user')
            return arguments, 'service-control'
    elif view == 4:
        if row.get('path') and row.get('identity') and row.get('unit'):
            if action in ('freeze', 'thaw') and len(words) == 1:
                return ['workload-control', row['path'], row['identity'], action, '--yes'], 'workload-control'
            if action in ('set', 'set-persistent') and len(words) == 3:
                arguments = ['workload-control', row['path'], row['identity'], 'set', '--yes',
                             '--property=' + words[1], '--value=' + words[2]]
                if action == 'set-persistent':
                    arguments.append('--persistent')
                return arguments, 'workload-control'
    elif view == 6:
        if (row.get('target') and row.get('identity') and row.get('runtime') in
                ('docker', 'docker-rootless', 'podman', 'libvirt-system', 'libvirt-session', 'nspawn', 'containerd')
                and action in ('start', 'stop', 'restart', 'pause', 'resume') and len(words) == 1
                and (row['runtime'] != 'nspawn' or action in ('stop', 'restart', 'pause', 'resume'))
                and (row['runtime'] != 'containerd' or action in ('stop', 'pause', 'resume'))):
            return ['runtime-control', '--target=' + row['target'], '--identity=' + row['identity'],
                    '--runtime=' + row['runtime'], '--action=' + action, '--yes'], 'runtime-control'
    elif view == 17:
        if (action == 'edit' and row.get('source') == 'xdg' and row.get('target')
                and row.get('identity')):
            fields = shlex.split(text)
            if len(fields) == 3 and fields[1] and fields[2]:
                return ['startup-control', row['target'], row['identity'], action,
                        fields[1], fields[2], '--yes'], 'startup-control'
        if (row.get('target') and row.get('identity') and len(words) == 1 and
                (action in ('enable', 'disable') or
                 action == 'remove' and row.get('source') == 'xdg' and row.get('user_local') is True)):
            return ['startup-control', row['target'], row['identity'], action, '', '', '--yes'], 'startup-control'
    elif view == 18 and row.get('resource') == 'personal':
        fields = shlex.split(text)
        if len(fields) == 2 and fields[0] == 'save' and fields[1].startswith('/'):
            return ['health-config-save', fields[1], '--yes'], 'health-config-save'
    raise ValueError('Unsupported action or missing verified target; refresh and retry')


def refresh_delay(interval: int, elapsed: float) -> float:
    """Leave at least twice the collection duration idle, capped at 60 seconds."""
    return max(interval, min(60.0, 2.0 * max(0.0, elapsed)))


class TerminalMonitor:
    """Own one terminal session, one worker and a single in-flight backend request."""

    def __init__(self, collect, select_rows, format_value, safe_text, interval: int):
        """Inject the existing CLI backend and presentation functions."""
        self.collect = collect
        self.select_rows = select_rows
        self.format_value = format_value
        self.safe_text = safe_text
        self.interval = interval
        self.view = 0
        self.sort = 4
        self.descending = True
        self.search = ''
        self.editing = False
        self.paused = False
        self.decimal = False
        self.bits = False
        self.rows = []
        self.warning = ''
        self.status = 'Waiting for first observation'
        self.cursor = 0
        self.offset = 0
        self.pending_action = None
        self.pending_command = None
        self.command_target = None
        self.command_text = ''
        self.command_label = ''
        self.details_request = None
        self.inspection_section = 0
        self.inspection_target = None
        self.details_lines = None
        self.details_offset = 0
        self.stop = threading.Event()
        self.observed = 0.0
        self.sample_age = None
        self.targets = {}
        self.target_texts = {}
        self.target_draft = None
        self.query_revision = 0
        self.page_after = None
        self.next_after = None
        self.cache_key = None
        self.cached_rows = []

    def visible_rows(self) -> list[dict]:
        """Filter and sort using raw values, not formatted strings."""
        fields = VIEWS[self.view][3]
        key = (id(self.rows), self.view, self.search, self.sort, self.descending)
        if self.cache_key != key:
            self.cached_rows = self.select_rows(self.rows, self.search, fields[self.sort],
                                                self.descending)
            self.cache_key = key
        return self.cached_rows

    def selected(self, rows: list[dict]) -> dict | None:
        """Resolve the selected row only when present in the current view."""
        return rows[self.cursor] if 0 <= self.cursor < len(rows) else None

    def accept(self, result: dict) -> None:
        """Restore process selection by exact lifetime; never select a recycled PID."""
        old = self.selected(self.visible_rows())
        identity = row_identity(old) if old is not None and self.view == 0 else None
        self.rows = result['rows']
        self.cache_key = None
        self.warning = result['warning']
        self.observed = time.monotonic()
        stamp = result.get('monotonic_us')
        elapsed = self.observed - stamp / 1_000_000 if type(stamp) is int else None
        self.sample_age = elapsed if elapsed is not None and elapsed >= 0 else None
        self.next_after = result.get('next_after') if isinstance(result.get('next_after'), str) else None
        self.status = 'Updated'
        if self.next_after is not None:
            self.status += ' · More pages available'
        if result.get('coverage_incomplete') is True:
            self.status += ' · Partial coverage'
        rows = self.visible_rows()
        self.cursor = min(self.cursor, max(0, len(rows) - 1))
        if identity is not None:
            self.cursor = next((index for index, row in enumerate(rows)
                                if row_identity(row) == identity), 0)

    def invalidate_query(self) -> None:
        """Discard old observations when a target or continuation changes."""
        self.query_revision += 1
        self.rows = []
        self.cache_key = None
        self.warning = ''
        self.observed = 0.0
        self.sample_age = None
        self.next_after = None
        self.cursor = self.offset = 0
        self.status = 'Target changed; waiting for observation'

    def observation_arguments(self) -> list[str]:
        """Assemble a bounded read-only request for the selected target and page."""
        _, arguments, kind, _ = VIEWS[self.view]
        if kind == 'app-history' and kind in self.targets:
            return [*arguments[:-1], *self.targets[kind]]
        result = [*arguments, *self.targets.get(kind, [])]
        if kind == 'proportional-memory' and self.page_after is not None:
            result.append('--after=' + self.page_after)
        return result

    def handle(self, key: int, rows: list[dict], height: int) -> bool:
        """Handle keys without blocking on collection or accepting implicit confirmation."""
        if self.target_draft is not None:
            if key == 27:
                self.target_draft = None
            elif key in (10, 13):
                kind = VIEWS[self.view][2]
                try:
                    arguments = target_arguments(kind, self.target_draft)
                except ValueError as error:
                    self.status = str(error)
                    return False
                self.targets[kind] = arguments
                self.target_texts[kind] = self.target_draft
                self.target_draft = None
                self.page_after = None
                self.invalidate_query()
            elif key == 21:
                self.target_draft = ''
            elif key in (curses.KEY_BACKSPACE, 127, 8):
                self.target_draft = self.target_draft[:-1]
            elif 32 <= key < 127 and len(self.target_draft) < 4096:
                self.target_draft += chr(key)
            return False
        if self.details_lines is not None:
            if key in (27, ord('q')):
                self.details_lines = None
                self.details_request = None
                self.inspection_target = None
            elif key in (ord('['), ord(']')) and self.inspection_target is not None:
                self.inspection_section = (self.inspection_section +
                                           (1 if key == ord(']') else -1)) % len(INSPECTION_SECTIONS)
                self.request_inspection()
            elif key in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_PPAGE, curses.KEY_NPAGE):
                delta = {curses.KEY_UP: -1, curses.KEY_DOWN: 1,
                         curses.KEY_PPAGE: -height, curses.KEY_NPAGE: height}[key]
                self.details_offset = max(0, min(len(self.details_lines) - 1, self.details_offset + delta))
            return False
        if self.command_target is not None:
            if key == 27:
                self.command_target = None
            elif key in (10, 13):
                try:
                    self.pending_command = management_request(self.view, self.command_target, self.command_text)
                except ValueError as error:
                    self.status = str(error)
                self.command_target = None
            elif key in (curses.KEY_BACKSPACE, 127, 8):
                self.command_text = self.command_text[:-1]
            elif 32 <= key < 127 and len(self.command_text) < 4096:
                self.command_text += chr(key)
            return False
        if self.pending_command is not None:
            if key == ord('y'):
                return True
            self.pending_command = None
            self.status = 'Operation canceled'
            return False
        if self.pending_action is not None:
            if key == ord('y'):
                self.status = 'Submitting confirmed signal'
                return True
            self.pending_action = None
            self.status = 'Signal canceled'
            return False
        if self.editing:
            if key in (10, 13, 27):
                self.editing = False
            elif key in (curses.KEY_BACKSPACE, 127, 8):
                self.search = self.search[:-1]
            elif 32 <= key < 127 and len(self.search) < 256:
                self.search += chr(key)
            self.cursor = 0
            self.offset = 0
            return False
        if key in (ord('q'), 27):
            self.stop.set()
        elif key in (9, curses.KEY_BTAB):
            self.view = (self.view + (1 if key == 9 else -1)) % len(VIEWS)
            self.rows = []
            self.cache_key = None
            self.warning = ''
            self.observed = 0
            self.sample_age = None
            self.page_after = self.next_after = None
            self.sort = 0 if self.view else 4
            self.cursor = self.offset = 0
            self.status = 'Waiting for observation'
        elif key == ord('t') and VIEWS[self.view][2] in ('proportional-memory', 'hardware-counters', 'app-history', 'numa'):
            kind = VIEWS[self.view][2]
            self.target_draft = self.target_texts.get(kind, '')
        elif key == ord('n') and VIEWS[self.view][2] == 'proportional-memory' and self.next_after:
            self.page_after = self.next_after
            self.invalidate_query()
        elif key == ord('f') and VIEWS[self.view][2] == 'proportional-memory':
            self.page_after = None
            self.invalidate_query()
        elif key == ord('m') and self.view in (0, 2, 3, 4, 6, 17, 18):
            row = self.selected(rows)
            if row is not None:
                self.command_target = dict(row)
                self.command_label = str(row.get('target') or row.get('path') or row.get('pid') or row.get('resource') or '')
                self.command_text = ''
        elif key == ord('i'):
            row = self.selected(rows)
            if row is not None:
                identity = row_identity(row) if self.view == 0 else None
                if identity is not None:
                    self.inspection_target = identity
                    self.inspection_section = 0
                    self.request_inspection()
                else:
                    self.details_lines = [f'{key}: {value}' for key, value in row.items()]
                    self.details_offset = 0
        elif key == ord('/'):
            self.editing = True
        elif key == ord('c'):
            self.search = ''
            self.cursor = self.offset = 0
        elif key == ord('s'):
            self.sort = (self.sort + 1) % len(VIEWS[self.view][3])
            self.cursor = self.offset = 0
        elif key == ord('r'):
            self.descending = not self.descending
            self.cursor = self.offset = 0
        elif key == ord(' '):
            self.paused = not self.paused
        elif key == ord('u'):
            self.decimal = not self.decimal
        elif key == ord('b'):
            self.bits = not self.bits
        elif key in (curses.KEY_UP, curses.KEY_DOWN, curses.KEY_PPAGE, curses.KEY_NPAGE):
            delta = {curses.KEY_UP: -1, curses.KEY_DOWN: 1,
                     curses.KEY_PPAGE: -height, curses.KEY_NPAGE: height}[key]
            self.cursor = min(max(0, self.cursor + delta), max(0, len(rows) - 1))
        elif key in (ord('k'), ord('z'), ord('x')) and self.view == 0:
            row = self.selected(rows)
            identity = row_identity(row) if row is not None else None
            if identity is not None:
                action = {ord('k'): 'terminate', ord('z'): 'suspend', ord('x'): 'resume'}[key]
                self.pending_action = (*identity, action)
        return False

    def request_inspection(self) -> None:
        """Request another read-only section for the original selected lifetime."""
        pid, ticks = self.inspection_target
        section = INSPECTION_SECTIONS[self.inspection_section]
        self.details_request = ['inspect', str(pid), section, ticks]
        self.details_lines = [f'Loading {section} properties…']
        self.details_offset = 0
        self.status = 'Loading process properties'

    def cell(self, row: dict, field: str) -> object:
        """Format explicitly typed byte metrics while keeping their source unit visible."""
        if field in ('age_seconds', 'stale') and type(row.get('age_seconds')) is int and self.observed:
            age = row['age_seconds'] + max(0, int(time.monotonic() - self.observed))
            return age if field == 'age_seconds' else age > 120
        unit = row.get('unit')
        if field == 'value' and unit in ('B', 'bytes', 'B/s', 'bytes/s'):
            rate = unit.endswith('/s')
            network = str(row.get('resource', '')).startswith('network:')
            key = ('network' if network else 'storage') + (
                '_bytes_per_second' if rate else '_bytes')
            return self.format_value(key, row.get(field), self.decimal, self.bits)
        return self.format_value(field, row.get(field), self.decimal, self.bits)

    def draw(self, screen, rows: list[dict]) -> None:
        """Render a bounded viewport with sanitized text and no raw terminal escape input."""
        height, width = screen.getmaxyx()
        screen.erase()
        if height < 7 or width < 24:
            screen.refresh()
            return

        def line(y: int, text: str, attribute: int = 0) -> None:
            """Avoid the terminal's lower-right cell and tolerate a concurrent resize."""
            try:
                screen.addnstr(y, 0, self.safe_text(text), width - 1, attribute)
            except curses.error:
                pass

        if self.details_lines is not None:
            title = ('Process properties: ' + INSPECTION_SECTIONS[self.inspection_section] +
                     ' | [ ] sections' if self.inspection_target else 'Selected record')
            line(0, title + ' | Esc back | arrows scroll', curses.A_BOLD)
            for index, text in enumerate(self.details_lines[self.details_offset:self.details_offset + height - 2], 1):
                line(index, text)
            screen.refresh()
            return
        title, _, _, fields = VIEWS[self.view]
        elapsed = time.monotonic() - self.observed
        age = (f'{elapsed + self.sample_age:.0f}s observation age' if self.observed and
               self.sample_age is not None else f'{elapsed:.0f}s since response' if self.observed else 'No sample')
        if self.observed and self.sample_age is not None and elapsed + self.sample_age > 120:
            age += ' (stale)'
        line(0, f'Processes | {title} | {age} | {"Paused" if self.paused else "Live"}', curses.A_BOLD)
        line(1, f'Search: {self.search} | Sort: {fields[self.sort]} {"↓" if self.descending else "↑"}')
        kind = VIEWS[self.view][2]
        target = self.target_texts.get(kind, '')
        line(2, self.status + (' | Target: ' + target if target else '') +
             (' | ' + self.warning if self.warning else ''))
        available = height - 6
        self.cursor = min(self.cursor, max(0, len(rows) - 1))
        self.offset = max(0, min(self.offset, self.cursor))
        if self.cursor >= self.offset + available:
            self.offset = self.cursor - available + 1
        shown = fields[:max(1, (width - 1) // 9)]
        cell_width = max(1, (width - 1) // len(shown) - 1)
        line(3, ' '.join(field[:cell_width].ljust(cell_width) for field in shown), curses.A_BOLD)
        for position, row in enumerate(rows[self.offset:self.offset + available], self.offset):
            values = [self.safe_text(self.cell(row, field)) for field in shown]
            line(4 + position - self.offset,
                 ' '.join(value[:cell_width].ljust(cell_width) for value in values),
                 curses.A_REVERSE if position == self.cursor else 0)
        if self.target_draft is not None:
            hint = ('uid UID group GROUP cgroup PATH limit COUNT | all' if kind == 'proportional-memory'
                    else 'days 0/1/7/30/90' if kind == 'app-history'
                    else 'host | pid PID TICKS' if kind == 'numa'
                    else 'host | pid PID TICKS | cpu INDEX | cgroup PATH')
            line(height - 2, hint)
            line(height - 1, 'Target: ' + self.target_draft + ' (Enter applies; Ctrl+U clears; Esc cancels)')
            screen.refresh()
            return
        if self.command_target is not None:
            hints = {0: 'nice N | affinity CPU-LIST | io-priority POLICY | scheduler POLICY | limit NAME VALUE',
                     2: 'start/stop/restart/reload/reset-failed/enable/disable/mask/unmask',
                     3: 'lock/activate/terminate/terminate-user',
                     4: 'freeze/thaw | set or set-persistent PROPERTY VALUE',
                     6: 'start/stop/restart/pause/resume', 17: 'enable/disable/remove | edit "NAME" "COMMAND"',
                     18: 'save /absolute/path/to/rules.json'}
            line(2, 'Target: ' + self.command_label)
            line(height - 2, hints[self.view])
            line(height - 1, 'Action: ' + self.command_text + ' (Enter stages; Esc cancels)')
            screen.refresh()
            return
        if self.pending_command is not None:
            line(height - 2, 'Target: ' + self.command_label + ' | ' + self.command_text)
            line(height - 1, 'May interrupt workload (containers: 10s grace); y confirms, other cancels')
            screen.refresh()
            return
        elif self.pending_action is not None:
            pid, ticks, action = self.pending_action
            line(height - 2, f'{action} PID {pid} (start {ticks})? y confirms; other key cancels')
        else:
            line(height - 2, 'Tab views | / search | c clear | s sort | r reverse | Space pause | u/b units')
        if kind == 'proportional-memory':
            line(height - 1, 't target | n next page | f first page | i details | q quit')
        elif kind in ('hardware-counters', 'app-history', 'numa'):
            line(height - 1, 't target | i details | q quit')
        else:
            line(height - 1, '↑↓ PgUp/PgDn | i details | m manage | k/z/x signals | q quit')
        screen.refresh()

    def run(self, screen) -> None:
        """Refresh asynchronously and cancel an owned read on exit or view switch."""
        screen.keypad(True)
        screen.timeout(100)
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        future = None
        request = threading.Event()
        request_view = -1
        request_revision = -1
        action_pending = False
        details_pending = False
        next_sample = 0.0
        started = 0.0
        with ThreadPoolExecutor(max_workers=1) as worker:
            try:
                while not self.stop.is_set():
                    if future is not None and future.done():
                        try:
                            result = future.result()
                            if action_pending:
                                self.status = 'Operation accepted; refresh to verify effective state'
                                row = result['rows'][0] if result['rows'] else {}
                                if 'requested_memory_nodes' in row:
                                    effective = row.get('effective_memory_nodes')
                                    self.status = ('Requested nodes: ' + row['requested_memory_nodes'] +
                                                   ' | Effective nodes: ' + (effective or 'unavailable'))
                                    if row.get('memory_nodes_match') is False:
                                        self.status += ' | Effective mask differs from request'
                            elif (details_pending and request_view == self.view and not request.is_set()
                                  and self.inspection_target is not None and self.details_request is None):
                                self.details_lines = result['rows'][0]['report'].splitlines() if result['rows'] else ['No details']
                                self.details_offset = 0
                            elif (not details_pending and request_view == self.view and
                                  request_revision == self.query_revision and not request.is_set() and
                                  self.command_target is None and self.pending_command is None and
                                  self.pending_action is None):
                                self.accept(result)
                        except Exception as error:
                            if not request.is_set():
                                self.status = self.safe_text(error)
                                if details_pending and self.inspection_target is not None:
                                    self.details_lines = [self.status]
                        future = None
                        action_pending = False
                        details_pending = False
                        now = time.monotonic()
                        next_sample = (0.0 if request_view != self.view or
                                       request_revision != self.query_revision else
                                       now + refresh_delay(self.interval, now - started))
                    if future is None and self.details_request is not None:
                        request = threading.Event()
                        request_view = self.view
                        request_revision = self.query_revision
                        started = time.monotonic()
                        details_pending = True
                        future = worker.submit(self.collect, self.details_request, 'inspection', request)
                        self.details_request = None
                    if (future is None and not self.paused and self.pending_action is None
                            and self.pending_command is None and self.command_target is None
                            and self.details_lines is None and self.target_draft is None
                            and time.monotonic() >= next_sample):
                        request = threading.Event()
                        request_view = self.view
                        request_revision = self.query_revision
                        _, _, kind, _ = VIEWS[self.view]
                        started = time.monotonic()
                        future = worker.submit(self.collect, self.observation_arguments(), kind, request)
                    rows = self.visible_rows()
                    self.draw(screen, rows)
                    key = screen.getch()
                    if key == -1:
                        continue
                    old_view = self.view
                    old_revision = self.query_revision
                    old_inspection = (self.inspection_target, self.inspection_section)
                    confirmed = self.handle(key, rows, max(1, screen.getmaxyx()[0] - 6))
                    if (details_pending and future is not None and
                            old_inspection != (self.inspection_target, self.inspection_section)):
                        request.set()
                    if old_view != self.view or old_revision != self.query_revision:
                        if future is not None and not action_pending:
                            request.set()
                        self.details_request = None
                        next_sample = 0.0
                    if confirmed:
                        if future is not None:
                            self.status = 'Collection in progress; retry after it finishes'
                        else:
                            if self.pending_command is not None:
                                arguments, kind = self.pending_command
                            else:
                                pid, ticks, action = self.pending_action
                                arguments, kind = ['signal', str(pid), ticks, action, '--yes'], 'signal'
                            request = threading.Event()
                            action_pending = True
                            request_revision = self.query_revision
                            started = time.monotonic()
                            future = worker.submit(self.collect,
                                arguments, kind, request)
                        self.pending_action = None
                        self.pending_command = None
            finally:
                if not action_pending:
                    request.set()
