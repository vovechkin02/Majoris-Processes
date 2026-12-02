"""Collect bounded health observations and sanitized journal classifications."""

import hashlib
import json
from pathlib import Path

from observations import Budget, entries, unsigned
from runtime_commands import invoke
from service_admin import command, valid_unit


def link_observations(sysfs: Path, budget: Budget, boot: str) -> list[dict]:
    """Observe carrier only for administratively up, non-loopback interfaces."""
    rows = []
    for interface in entries(sysfs / 'class/net', budget, 128):
        flags = budget.read(interface / 'flags', 64)
        try:
            up = flags is not None and int(flags.strip(), 16) & 1
        except ValueError:
            continue
        carrier = budget.number(interface / 'carrier')
        index = budget.number(interface / 'ifindex')
        if up and interface.name != 'lo' and carrier in (0, 1) and index is not None:
            rows.append({'resource': 'network:' + interface.name, 'metric': 'Carrier unavailable',
                         'value': 1-carrier, 'unit': 'state', 'identity': f'{boot}:{index}'})
    return rows


def restart_observations(names: list[str], boot: str, budget: Budget) -> list[dict]:
    """Batch exact loaded service queries; report automatic restart counters, not guesses."""
    names = [name for name in names if valid_unit(name) and name.endswith('.service')][:128]
    if not names:
        return []
    text = invoke(command(False, 'show', '--property=Id,LoadState,NRestarts', '--', *names),
                  budget)
    rows = []
    for block in (text or '').split('\n\n'):
        fields = dict(line.split('=', 1) for line in block.splitlines() if '=' in line)
        name = fields.get('Id')
        count = unsigned(fields.get('NRestarts', ''))
        if name in names and fields.get('LoadState') == 'loaded' and count is not None:
            rows.append({'resource': 'service:system:' + name, 'metric': 'Automatic restarts',
                         'value': count, 'unit': 'counter', 'identity': boot})
    return rows


def classify(message: str) -> str:
    """Return a fixed classification; never return raw journal content."""
    lowered = message.casefold()
    if any(word in lowered for word in ('out of memory', 'oom-kill', 'oom killer', 'oom_kill',
                                        'killed process')):
        return 'OOM warning'
    if any(word in lowered for word in ('i/o error', 'buffer i/o', 'filesystem error',
                                        'blk_update_request')):
        return 'Storage warning'
    if any(word in lowered for word in ('hardware error', 'machine check', 'edac', 'aer:')):
        return 'Hardware warning'
    return 'Kernel warning'


def journal_events(text: str, previous: str, boot: str) -> tuple[list[dict], str, str]:
    """Deduplicate a bounded current-boot tail by hashed cursor and disclose lost coverage."""
    records = []
    for line in text.splitlines()[-200:]:
        try:
            item = json.loads(line)
            cursor = item['__CURSOR']
            stamp = unsigned(item['__REALTIME_TIMESTAMP'])
            message = item.get('MESSAGE', '')
            if (not isinstance(cursor, str) or not 0 < len(cursor) <= 4096 or stamp is None
                    or item.get('_BOOT_ID') != boot.replace('-', '')
                    or not isinstance(message, str)):
                continue
        except (ValueError, TypeError, KeyError, AttributeError):
            continue
        key = hashlib.sha256(cursor.encode()).hexdigest()
        records.append((key, stamp//1_000_000, classify(message)))
    if not records:
        return [], previous, 'No visible kernel warnings; access may be restricted'
    keys = [item[0] for item in records]
    if previous and previous in keys:
        new = records[keys.index(previous)+1:]
        warning = ''
    elif previous:
        # A rotated or inaccessible tail cannot be replayed safely; rebaseline.
        new = []
        warning = 'Kernel warning cursor no longer visible; monitoring gap, tail rebaselined'
    else:
        new = []
        warning = 'Kernel warning collection baselined; earlier records are not replayed'
    return ([{'observed': stamp, 'resource': 'kernel journal', 'metric': category,
              'state': 'observed', 'value': 1, 'detail': 'Classified visible kernel warning'}
             for _, stamp, category in new], keys[-1], warning)


def collect_journal(previous: str, boot: str, budget: Budget) -> tuple[list[dict], str, str]:
    """Read only the visible current-boot warning tail without elevating access."""
    text = invoke(['/usr/bin/journalctl', '-k', '-b', '-p', 'warning', '-n', '200',
                   '--no-pager', '-o', 'json', '--output-fields=MESSAGE,_BOOT_ID'], budget)
    if text is None:
        return [], previous, 'Kernel warning collection unavailable or permission denied'
    return journal_events(text, previous, boot)
