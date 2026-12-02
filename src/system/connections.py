"""Visible network namespace inventory and read-only kernel socket accounting."""

from collections import defaultdict
import heapq
import json
import os
from pathlib import Path
import re
import socket
import sys
import time

from observations import Budget, entries, unsigned

MAX_PROCESSES = 65536
MAX_NAMESPACES = 256
MAX_DESCRIPTORS = 131072
MAX_SOCKET_ROWS = 20000
MAX_SOCKET_LINE = 8192
MAX_TABLE_BYTES = 128 * 1024 * 1024
PROTOCOLS = ('tcp', 'tcp6', 'udp', 'udp6', 'raw', 'raw6', 'unix')
MAX_OWNERS = 16
TCP_STATES = {'01': 'Established', '02': 'SYN sent', '03': 'SYN received',
              '04': 'FIN wait 1', '05': 'FIN wait 2', '06': 'Time wait',
              '07': 'Closed', '08': 'Close wait', '09': 'Last ACK',
              '0A': 'Listening', '0B': 'Closing', '0C': 'New SYN received'}


def identity(directory: Path, budget: Budget) -> tuple[str, int] | None:
    """Read the network namespace identity and process start ticks around a query."""
    text = budget.read(directory / 'stat', 16384)
    if text is None or ')' not in text:
        return None
    tail = text.rsplit(')', 1)[1].split()
    ticks = unsigned(tail[19]) if len(tail) > 19 else None
    try:
        namespace = os.readlink(directory / 'ns/net')
    except OSError:
        return None
    if ticks is None or not namespace.startswith('net:[') or not namespace.endswith(']'):
        return None
    return namespace, ticks


def endpoint(token: str, ipv6: bool) -> str:
    """Decode procfs host-order words into a numeric IPv4 or bracketed IPv6 endpoint."""
    address, port = token.split(':')
    raw = bytes.fromhex(address)
    if len(raw) != (16 if ipv6 else 4) or len(port) != 4:
        raise ValueError('Invalid socket endpoint')
    number = int(port, 16)
    if sys.byteorder == 'little':
        raw = b''.join(raw[index:index + 4][::-1] for index in range(0, len(raw), 4))
    host = socket.inet_ntop(socket.AF_INET6 if ipv6 else socket.AF_INET, raw)
    return f'[{host}]:{number}' if ipv6 else f'{host}:{number}'


def parse_sockets(text: str, protocol: str, namespace: str) -> list[dict]:
    """Parse TCP/UDP/raw socket rows; retain queues, UID and socket inode."""
    result = []
    for line in text.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 10:
            continue
        try:
            uid, inode = unsigned(fields[7]), unsigned(fields[9])
            if uid is None or inode is None:
                continue
            local = endpoint(fields[1], protocol.endswith('6'))
            remote = endpoint(fields[2], protocol.endswith('6'))
            tx, rx = (int(item, 16) for item in fields[4].split(':'))
            state = TCP_STATES.get(fields[3], fields[3])
            if protocol.startswith('udp'):
                state = 'Bound' if fields[3] == '07' else state
            elif protocol.startswith('raw'):
                state = 'Raw socket' if fields[3] == '07' else state
            result.append({'namespace': namespace, 'protocol': protocol,
                           'local': local, 'remote': remote, 'state': state,
                           'uid': uid, 'inode': inode, 'tx_queue_bytes': tx,
                           'rx_queue_bytes': rx, 'owners': None})
        except (ValueError, OSError):
            continue
    return result


def parse_unix(text: str, namespace: str) -> list[dict]:
    """Parse Unix domain sockets, preserving paths with spaces and unknown peers."""
    rows = []
    for line in text.splitlines()[1:]:
        fields = line.split(maxsplit=7)
        if len(fields) < 7:
            continue
        inode = unsigned(fields[6])
        try:
            listening = int(fields[3], 16) & 0x10000 != 0
        except ValueError:
            continue
        if inode is not None:
            rows.append({'namespace': namespace, 'protocol': 'unix',
                         'local': fields[7] if len(fields) == 8 else '', 'remote': None,
                         'state': 'Listening' if listening else {
                             '00': 'Free', '01': 'Unconnected', '02': 'Connecting',
                             '03': 'Connected', '04': 'Disconnecting'
                         }.get(fields[5], fields[5]),
                         'uid': None, 'inode': inode, 'owners': None,
                         'socket_type': fields[4]})
    return rows


def discover(proc: Path, budget: Budget, only: str | None = None,
             after_namespace: str | None = None) -> tuple[dict, list]:
    """Discover namespaces and verified representatives without entering namespaces."""
    namespaces = defaultdict(list)
    processes = []
    omitted = False
    # Establish the current namespace before a large discovery can exhaust its budget.
    self_identity = identity(proc / 'self', budget)
    if self_identity and (only is None or self_identity[0] == only) and (
            after_namespace is None or self_identity[0] >= after_namespace):
        namespaces[self_identity[0]].append((proc / 'self', self_identity[1]))
    for directory in entries(proc, budget, MAX_PROCESSES + 1024):
        if not budget.available():
            break
        if not directory.name.isascii() or not directory.name.isdecimal():
            continue
        observed = identity(directory, budget)
        if observed is None:
            budget.warnings.add('Some process namespaces are inaccessible or exited')
            continue
        namespace, ticks = observed
        if (only is not None and namespace != only) or (
                after_namespace is not None and namespace < after_namespace):
            continue
        if namespace not in namespaces and len(namespaces) >= MAX_NAMESPACES:
            omitted = True
            # Keep the lowest namespace keys so a later page cannot skip a smaller one.
            highest = max(namespaces)
            if namespace >= highest:
                continue
            del namespaces[highest]
            processes = [item for item in processes if item[1] != highest]
        if len(namespaces[namespace]) < 8:
            namespaces[namespace].append((directory, ticks))
        processes.append((directory, namespace, ticks))
    if omitted:
        budget.warnings.add('Network namespace inventory truncated')
    return namespaces, processes


def stream_table(path: Path, protocol: str, namespace: str, budget: Budget):
    """Yield complete bounded lines from a protocol table without loading it into memory."""
    with path.open('rb') as stream:
        consumed = 0
        header = stream.readline(MAX_SOCKET_LINE + 1)
        if len(header) > MAX_SOCKET_LINE:
            raise ValueError('Oversized socket table header')
        consumed += len(header)
        while budget.available():
            try:
                data = stream.readline(MAX_SOCKET_LINE + 1)
            except OSError as error:
                raise ValueError('Socket table interrupted during streaming') from error
            if not data:
                return
            consumed += len(data)
            if len(data) > MAX_SOCKET_LINE or consumed > MAX_TABLE_BYTES:
                raise ValueError('Socket table scan budget reached')
            text = '\n' + data.decode('utf-8', errors='replace')
            yield from (parse_unix(text, namespace) if protocol == 'unix'
                        else parse_sockets(text, protocol, namespace))
        raise ValueError('Socket table deadline reached')


def read_namespace(namespace: str, candidates: list, budget: Budget,
                   cursor: tuple | None = None, limit: int = MAX_SOCKET_ROWS + 1) -> list[dict]:
    """Select a bounded sorted page from streamed tables of a stable representative."""
    for directory, ticks in candidates:
        accessible = 0

        def candidates_after():
            """Scan all available tables before selecting the smallest remaining keys."""
            nonlocal accessible
            for protocol in PROTOCOLS:
                try:
                    for row in stream_table(directory / 'net' / protocol, protocol,
                                            namespace, budget):
                        if cursor is None or socket_key(row) > cursor:
                            yield row
                    accessible += 1
                except OSError:
                    budget.warnings.add('Some protocol tables are unavailable')

        try:
            rows = heapq.nsmallest(limit, candidates_after(), key=socket_key)
        except ValueError:
            # A prefix of an unordered table cannot establish a safe sorted cursor.
            budget.warnings.add('Socket page scan incomplete; retry or target a narrower namespace')
            return []
        if not budget.available():
            budget.warnings.add('Socket page scan incomplete; retry or target a narrower namespace')
            return []
        if accessible and identity(directory, budget) == (namespace, ticks):
            if accessible < len(PROTOCOLS):
                budget.warnings.add('Some protocol tables are unavailable')
            return rows
    budget.warnings.add('Some namespace socket tables are inaccessible')
    return []


def attach_owners(rows: list[dict], processes: list, budget: Budget) -> None:
    """Join visible descriptor owners by namespace and inode with lifetime checks."""
    wanted = {(row['namespace'], row['inode']) for row in rows if row['inode']}
    owners = defaultdict(list)
    relevant = {namespace for namespace, _ in wanted}
    remaining = MAX_DESCRIPTORS
    for directory, namespace, ticks in processes:
        if namespace not in relevant:
            continue
        if not budget.available() or remaining <= 0:
            budget.warnings.add('Socket owner scan truncated')
            break
        found = set()
        try:
            with os.scandir(directory / 'fd') as descriptors:
                for descriptor in descriptors:
                    if remaining <= 0 or not budget.available():
                        break
                    remaining -= 1
                    try:
                        target = os.readlink(descriptor.path)
                    except OSError:
                        continue
                    if target.startswith('socket:[') and target.endswith(']'):
                        inode = unsigned(target[8:-1])
                        if (namespace, inode) in wanted:
                            found.add(inode)
        except OSError:
            budget.warnings.add('Some socket owners are inaccessible')
        if found and identity(directory, budget) == (namespace, ticks):
            name = budget.read(directory / 'comm', 4096)
            group_text = budget.read(directory / 'cgroup', 16384)
            group = next((line[3:] for line in (group_text or '').splitlines()
                          if line.startswith('0::/')), None)
            if identity(directory, budget) != (namespace, ticks):
                continue
            owner = {'pid': int(directory.name), 'start_time_ticks': ticks,
                     'name': name.strip() if name else None, 'cgroup': group}
            for inode in found:
                matches = owners[(namespace, inode)]
                if len(matches) < MAX_OWNERS:
                    matches.append(owner)
                else:
                    budget.warnings.add('Shared socket owner lists truncated')
    for row in rows:
        row['owners'] = owners.get((row['namespace'], row['inode'])) or None


def socket_key(row: dict) -> tuple:
    """Order socket observations by namespace, protocol, endpoints and inode."""
    return (row['namespace'], row['protocol'], row['local'], row['remote'] or '',
            row['inode'], row['state'])


def socket_cursor(after: str | None) -> tuple | None:
    """Validate the opaque continuation before starting collection."""
    if after is None:
        return None
    if len(after) > 8192:
        raise ValueError('Socket continuation is too long')
    value = json.loads(after)
    if (not isinstance(value, list) or len(value) != 6 or
            any(not isinstance(value[index], str) for index in (0, 1, 2, 3, 5)) or
            type(value[4]) is not int or not 0 <= value[4] < 2**64):
        raise ValueError('Invalid socket continuation')
    return tuple(value)


def inventory(proc: Path, budget: Budget, limit: int, search: str = '',
              listening: bool = False, all_namespaces: bool = False,
              after: str | None = None, page: dict | None = None,
              namespace_filter: str | None = None) -> list[dict]:
    """Collect and filter visible sockets; expose explicit namespace and coverage limits."""
    cursor = socket_cursor(after)
    if namespace_filter is not None:
        if not re.fullmatch(r'net:\[[0-9]{1,20}\]', namespace_filter):
            raise ValueError('Invalid network namespace identity')
    current = identity(proc / 'self', budget)
    rows = []
    if namespace_filter is None and not all_namespaces and current is None:
        budget.warnings.add('Current network namespace unavailable')
        return []
    discovery = Budget(min(2.0, max(0.01, budget.deadline - time.monotonic())))
    only = namespace_filter or (current[0] if current and not all_namespaces else None)
    namespace_floor = cursor[0] if cursor else None
    if cursor and cursor[1] == '\uffff':
        namespace_floor += '\x00'
    namespaces, processes = discover(proc, discovery, only, namespace_floor)
    budget.warnings.update(discovery.warnings)
    capped = False
    # Select one namespace explicitly, or skip earlier namespaces on continuation.
    for namespace, candidates in sorted(namespaces.items()):
        if namespace_filter is not None and namespace != namespace_filter:
            continue
        if namespace_filter is None and not all_namespaces and (
                current is None or namespace != current[0]):
            continue
        if cursor is not None and namespace < cursor[0]:
            continue
        if not budget.available():
            capped = True
            break
        observed = read_namespace(namespace, candidates, budget, cursor,
                                  MAX_SOCKET_ROWS + 1 - len(rows))
        if 'Socket page scan incomplete; retry or target a narrower namespace' in budget.warnings:
            capped = True
            break
        rows.extend(row for row in observed if cursor is None or socket_key(row) > cursor)
        if len(rows) > MAX_SOCKET_ROWS:
            rows = sorted(rows, key=socket_key)[:MAX_SOCKET_ROWS + 1]
            budget.warnings.add('Socket inventory capped; continue from the last visible row')
            capped = True
            break
    rows.sort(key=socket_key)
    last_scanned = socket_key(rows[-1]) if rows else None
    if listening:
        rows = [row for row in rows if row['state'] == 'Listening' or
                (row['protocol'].startswith('udp') and row['state'] == 'Bound')]
    rows.sort(key=socket_key)
    # Search includes owner details; otherwise only the returned page needs the join.
    if search:
        attach_owners(rows, processes, budget)
        rows = [row for row in rows if search.casefold() in str(row).casefold()]
    else:
        attach_owners(rows[:limit], processes, budget)
    if page is not None:
        continuation = socket_key(rows[limit - 1]) if len(rows) > limit else (
            last_scanned if capped else None)
        if (continuation is None and not capped and namespaces and
                'Network namespace inventory truncated' in discovery.warnings):
            continuation = (max(namespaces), '\uffff', '', '', 0, '')
        page['next_after'] = json.dumps(continuation, ensure_ascii=True) if continuation else None
        if 'Socket page scan incomplete; retry or target a narrower namespace' in budget.warnings:
            page['coverage_incomplete'] = True
    if len(rows) > limit:
        budget.warnings.add('More visible socket rows; use next_after')
    budget.warnings.add('Socket owners are best-effort observations, not an atomic kernel snapshot')
    if not all_namespaces and namespace_filter is None:
        budget.warnings.add('Current network namespace only')
    return rows[:limit]


def namespace_inventory(proc: Path, budget: Budget, after: str | None = None,
                        limit: int = MAX_NAMESPACES, page: dict | None = None,
                        search: str = '') -> list[dict]:
    """List visible network namespaces and representative process counts."""
    if after is not None and not re.fullmatch(r'net:\[[0-9]{1,20}\]', after):
        raise ValueError('Invalid namespace continuation')
    namespaces, processes = discover(proc, budget, after_namespace=(after + '\x00') if after else None)
    counts = defaultdict(int)
    for _, namespace, _ in processes:
        counts[namespace] += 1
    rows = [{'resource': namespace, 'metric': 'Visible processes', 'value': counts[namespace],
             'unit': 'processes', 'detail': str(candidates[0][0].name)}
            for namespace, candidates in sorted(namespaces.items())]
    matching = [row for row in rows if not search or search.casefold() in str(row).casefold()]
    if page is not None:
        page['next_after'] = (matching[limit - 1]['resource'] if len(matching) > limit else
                              rows[-1]['resource'] if rows and 'Network namespace inventory truncated'
                              in budget.warnings else None)
    return matching[:limit]
