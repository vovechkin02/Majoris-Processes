"""Private, bounded SQLite system history shared by the monitor and its readers."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
import time

from measurement_catalog import measurement_kind, weighted_eligible

try:
    from private_storage import validate_directory
except ModuleNotFoundError as error:
    if error.name != 'private_storage':
        raise
    # In the source checkout the shared module lives with App History.
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'history'))
    from private_storage import validate_directory

SYSTEM_DIRECTORY = Path('/var/lib/majoris-processes-system')
DATABASE = 'history.sqlite3'
TIERS = {5: 86400, 60: 7 * 86400, 900: 90 * 86400, 3600: 365 * 86400}
MAX_DATABASE_BYTES = 256 * 1024 * 1024
MAX_SERIES = 2048
MAX_LATEST_SERIES = 16384
LATEST_MAX_AGE = 3600
MAX_HEALTH_SERIES = 16384
MAX_EVENTS = 10000
MAX_QUERY_ROWS = 20000
SCHEMA_VERSION = 1
WEIGHTED_TIERS = (60, 900, 3600)
MAX_WEIGHTED_GAP = 300


def directory_for(scope: str) -> Path:
    """Resolve only the two supported history scopes; personal data is never shared."""
    if scope == 'system':
        return SYSTEM_DIRECTORY
    if scope != 'personal':
        raise ValueError('Unsupported system history scope')
    state = Path(os.environ.get('XDG_STATE_HOME') or Path.home() / '.local/state')
    if not state.is_absolute():
        raise ValueError('XDG_STATE_HOME must be absolute')
    return state / 'majoris-processes/system-history'


def private_directory(path: Path, write: bool) -> Path:
    """Validate personal parent and leaf, or the fixed DynamicUser state directory."""
    if path == SYSTEM_DIRECTORY:
        if write:
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = path.resolve(strict=True)
        validate_directory(path, write, system_reader=True)
        return path
    if path.name in ('system-history', 'exit-history'):
        # Validate the shared App History directory before creating or reading a child.
        validate_directory(path.parent, write)
    validate_directory(path, write)
    return path


def safe_file(path: Path, write: bool) -> None:
    """Reject links, shared files and nonregular databases before SQLite opens them."""
    if write:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            os.close(fd)
        except FileExistsError:
            pass
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077 or
            (info.st_uid != os.geteuid() and (write or os.geteuid() != 0))):
        raise PermissionError('Unsafe history file')


@contextmanager
def writer_lock(directory: Path):
    """Prevent two independent collectors from duplicating samples in one scope."""
    path = private_directory(directory, True) / 'collector.lock'
    safe_file(path, True)
    fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


@contextmanager
def connection(directory: Path, write: bool = False):
    """Open and close a private database; readers cannot create or migrate storage."""
    directory = private_directory(directory, write)
    path = directory / DATABASE
    safe_file(path, write)
    for suffix in ('-journal', '-wal', '-shm'):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists() or sidecar.is_symlink():
            safe_file(sidecar, False)
    database = sqlite3.connect(path.as_uri() + ('?mode=rw' if write else '?mode=ro'),
                               uri=True, timeout=5)
    database.row_factory = sqlite3.Row
    try:
        database.execute('PRAGMA trusted_schema=OFF')
        if write:
            database.execute('PRAGMA journal_mode=DELETE')
            page_size = database.execute('PRAGMA page_size').fetchone()[0]
            if database.execute('PRAGMA page_count').fetchone()[0] * page_size > MAX_DATABASE_BYTES:
                raise ValueError('System history database exceeds its size budget')
            database.execute(f'PRAGMA max_page_count={MAX_DATABASE_BYTES // page_size}')
            initialize(database)
            initialize_weighted(database)
        elif database.execute('PRAGMA user_version').fetchone()[0] != SCHEMA_VERSION:
            raise ValueError('Unsupported system history database version')
        yield database
    finally:
        database.close()


def initialize(database: sqlite3.Connection) -> None:
    """Create only the versioned system database, never the personal App History store."""
    version = database.execute('PRAGMA user_version').fetchone()[0]
    if version == SCHEMA_VERSION:
        return
    if version != 0 or database.execute('SELECT name FROM sqlite_master').fetchone():
        raise ValueError('Unsupported system history database version')
    database.executescript('''
        BEGIN;
        CREATE TABLE samples (
            tier INTEGER, bucket INTEGER, resource TEXT, identity TEXT,
            metric TEXT, unit TEXT, count INTEGER NOT NULL, total REAL NOT NULL,
            minimum REAL NOT NULL, maximum REAL NOT NULL,
            PRIMARY KEY(tier,bucket,resource,identity,metric,unit)
        ) WITHOUT ROWID;
        CREATE TABLE latest (
            resource TEXT, identity TEXT, metric TEXT, unit TEXT, value REAL,
            observed INTEGER NOT NULL,
            PRIMARY KEY(resource,identity,metric,unit)
        ) WITHOUT ROWID;
        CREATE TABLE events (
            id INTEGER PRIMARY KEY, observed INTEGER NOT NULL, resource TEXT NOT NULL,
            metric TEXT NOT NULL, state TEXT NOT NULL, value REAL, detail TEXT NOT NULL
        );
        CREATE TABLE alert_state (
            rule TEXT, resource TEXT, identity TEXT, since INTEGER, observed INTEGER,
            active INTEGER, value REAL,
            PRIMARY KEY(rule,resource,identity)
        ) WITHOUT ROWID;
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL) WITHOUT ROWID;
        PRAGMA user_version=1;
        COMMIT;
    ''')


def initialize_weighted(database: sqlite3.Connection) -> None:
    """Add optional aggregates without changing the established sample-table contract."""
    with database:
        database.execute("""
            CREATE TABLE IF NOT EXISTS weighted_samples (
                tier INTEGER, bucket INTEGER, resource TEXT, identity TEXT,
                metric TEXT, unit TEXT, count INTEGER NOT NULL,
                seconds INTEGER NOT NULL, integral REAL NOT NULL,
                minimum REAL NOT NULL, maximum REAL NOT NULL,
                PRIMARY KEY(tier,bucket,resource,identity,metric,unit)
            ) WITHOUT ROWID
        """)


def compatible_clock(previous_token: str, token: str, elapsed: int,
                     boot: str | None) -> bool:
    """Reject realtime jumps inconsistent with the production monotonic sample token."""
    if boot is None:
        return True
    prefix = boot + ':'
    if not previous_token.startswith(prefix) or not token.startswith(prefix):
        return False
    try:
        delta_us = int(token[len(prefix):]) - int(previous_token[len(prefix):])
    except ValueError:
        return False
    return delta_us > 0 and abs(delta_us / 1_000_000 - elapsed) <= 2


def record_weighted(database: sqlite3.Connection, values: list[tuple],
                    previous: int, observed: int, retention: dict[int, int],
                    interval: int) -> None:
    """Integrate the previous gauge only across consecutive bounded observations.

    Split covered time at bucket boundaries. Do not extrapolate counters, missing
    series or gaps. The result is a sample-and-hold estimate, not continuous data.
    """
    if not 0 < observed - previous <= min(MAX_WEIGHTED_GAP, max(15, interval * 3)):
        return
    current = {row[:4] for row in values}
    prior = database.execute('SELECT resource,identity,metric,unit,value FROM latest '
                             'WHERE observed=?', (previous,))
    for entry in prior:
        key = tuple(entry[:4])
        value = entry[4]
        if (key not in current or not weighted_eligible(key[0], key[2], key[3]) or not numeric(value)):
            continue
        for tier in WEIGHTED_TIERS:
            if tier not in retention:
                continue
            start = previous
            while start < observed:
                bucket = start - start % tier
                end = min(observed, bucket + tier)
                seconds = end - start
                database.execute("""
                    INSERT INTO weighted_samples VALUES (?,?,?,?,?,?,1,?,?,?,?)
                    ON CONFLICT(tier,bucket,resource,identity,metric,unit) DO UPDATE SET
                    count=count+1,seconds=seconds+excluded.seconds,
                    integral=integral+excluded.integral,
                    minimum=min(minimum,excluded.minimum),maximum=max(maximum,excluded.maximum)
                """, (tier, bucket, *key, seconds, value * seconds, value, value))
                start = end


def numeric(value: object) -> bool:
    """Accept finite measured values, retaining valid zero and signed gauges."""
    return (type(value) in (int, float) and abs(value) <= 1e30 and math.isfinite(value))


def normalize(rows: list[dict], limit: int = MAX_SERIES) -> list[tuple]:
    """Deduplicate series, limit cardinality and discard missing/nonfinite measurements."""
    result = {}
    for row in rows:
        key = tuple(row.get(field, '') for field in ('resource', 'identity', 'metric', 'unit'))
        if (not all(isinstance(part, str) and len(part) <= 1024 for part in key) or
                not key[0] or not key[2] or not numeric(row.get('value'))):
            continue
        if key not in result and len(result) >= limit:
            break
        result[key] = float(row['value'])
    return [(*key, value) for key, value in result.items()]


def prune(database: sqlite3.Connection, now: int, retention: dict[int, int]) -> None:
    """Expire each resolution independently and reclaim old fine buckets under pressure."""
    for tier, age in retention.items():
        database.execute('DELETE FROM samples WHERE tier=? AND bucket<?', (tier, now-age))
        database.execute('DELETE FROM weighted_samples WHERE tier=? AND bucket<?',
                         (tier, now-age))
    database.execute('DELETE FROM events WHERE observed<?', (now-retention[3600],))
    database.execute('DELETE FROM events WHERE id NOT IN '
                     '(SELECT id FROM events ORDER BY id DESC LIMIT ?)', (MAX_EVENTS,))
    database.execute('DELETE FROM alert_state WHERE observed<?', (now-86400,))
    page_size = database.execute('PRAGMA page_size').fetchone()[0]
    pages = database.execute('PRAGMA page_count').fetchone()[0]
    free = database.execute('PRAGMA freelist_count').fetchone()[0]
    if (pages - free) * page_size > MAX_DATABASE_BYTES * 0.8:
        # Old high-resolution data is sacrificed first; recent coarse data remains useful.
        for tier in retention:
            database.execute('DELETE FROM samples WHERE tier=? AND bucket IN '
                             '(SELECT DISTINCT bucket FROM samples WHERE tier=? '
                             'ORDER BY bucket LIMIT 256)', (tier, tier))
            database.execute('DELETE FROM weighted_samples WHERE tier=? AND bucket IN '
                             '(SELECT DISTINCT bucket FROM weighted_samples WHERE tier=? '
                             'ORDER BY bucket LIMIT 256)', (tier, tier))
            free = database.execute('PRAGMA freelist_count').fetchone()[0]
            if (pages - free) * page_size <= MAX_DATABASE_BYTES * 0.7:
                break


def record(database: sqlite3.Connection, rows: list[dict], observed: int, token: str,
           retention: dict[int, int], warning: str, rules: list[dict], interval: int,
           progress: dict[str, str] | None = None,
           observed_events: list[dict] | None = None, boot: str | None = None,
           health_rows: list[dict] | None = None) -> list:
    """Atomically retain aggregates, latest observations and alert transitions once per sample."""
    from health import evaluate

    values = normalize(rows)
    if len(values) == MAX_SERIES:
        warning += '; History series budget reached; coverage may be partial.'
    with database:
        # Serialize writers before reading the previous sample or alert state.
        database.execute('BEGIN IMMEDIATE')
        last = database.execute("SELECT value FROM metadata WHERE key='last_token'").fetchone()
        if last is not None and last[0] == token:
            return []
        prune(database, observed, retention)
        previous_boot = database.execute(
            "SELECT value FROM metadata WHERE key='last_boot'").fetchone()
        previous_time = database.execute(
            "SELECT value FROM metadata WHERE key='last_observed'").fetchone()
        discontinuity = ((boot is not None and previous_boot and previous_boot[0] != boot) or
                         (previous_time and observed < int(previous_time[0])))
        weighted_token = database.execute(
            "SELECT value FROM metadata WHERE key='weighted_last_token'").fetchone()
        horizon = database.execute(
            "SELECT value FROM metadata WHERE key='weighted_horizon'").fetchone()
        high_water = int(horizon[0]) if horizon else 0
        if (not discontinuity and previous_time and last and weighted_token and
                weighted_token[0] == last[0] and int(previous_time[0]) >= high_water and
                compatible_clock(last[0], token, observed - int(previous_time[0]), boot)):
            record_weighted(database, values, int(previous_time[0]), observed, retention, interval)
        database.execute("INSERT OR REPLACE INTO metadata VALUES ('weighted_last_token',?)",
                         (token,))
        database.execute("INSERT OR REPLACE INTO metadata VALUES ('weighted_horizon',?)",
                         (str(max(high_water, observed)),))
        if discontinuity:
            database.execute('DELETE FROM latest')
            database.execute('DELETE FROM alert_state')
        database.execute('DELETE FROM latest WHERE observed<?',
                         (observed - LATEST_MAX_AGE,))
        database.executemany('''
            INSERT INTO latest VALUES (?,?,?,?,?,?)
            ON CONFLICT(resource,identity,metric,unit) DO UPDATE SET
            value=excluded.value,observed=excluded.observed
            WHERE excluded.observed>=latest.observed
        ''', [(*row, observed) for row in values])
        database.execute('DELETE FROM latest WHERE (resource,identity,metric,unit) NOT IN '
                         '(SELECT resource,identity,metric,unit FROM latest '
                         'ORDER BY observed DESC,resource,identity,metric,unit LIMIT ?)',
                         (MAX_LATEST_SERIES,))
        for tier in retention:
            bucket = observed - observed % tier
            database.executemany('''
                INSERT INTO samples VALUES (?,?,?,?,?,?,1,?,?,?)
                ON CONFLICT(tier,bucket,resource,identity,metric,unit) DO UPDATE SET
                count=count+1,total=total+excluded.total,
                minimum=min(minimum,excluded.minimum),maximum=max(maximum,excluded.maximum)
            ''', [(tier, bucket, *row[:4], row[4], row[4], row[4]) for row in values])
        fingerprint = hashlib.sha256(json.dumps(rules, sort_keys=True).encode()).hexdigest()
        old_rules = database.execute("SELECT value FROM metadata WHERE key='health_rules'").fetchone()
        if old_rules is not None and old_rules[0] != fingerprint:
            # Never carry an old threshold episode into a newly edited rule configuration.
            database.execute('DELETE FROM alert_state')
        database.execute("INSERT OR REPLACE INTO metadata VALUES ('health_rules',?)", (fingerprint,))
        health_values = (values if health_rows is None else
                         normalize(rows + health_rows, MAX_HEALTH_SERIES))
        if len(health_values) == MAX_HEALTH_SERIES:
            warning += '; Health observation budget reached; coverage may be partial.'
        database.execute("INSERT OR REPLACE INTO metadata VALUES ('health_rule_metrics',?)",
                         (json.dumps({rule['id']: rule['metric'] for rule in rules},
                                     ensure_ascii=True),))
        events = evaluate(database, health_values, observed, rules, interval)
        external = list(observed_events or [])
        if boot is not None:
            prior = dict(database.execute("SELECT key,value FROM metadata WHERE key IN "
                                          "('last_observed','last_boot')").fetchall())
            if 'last_boot' in prior and 'last_observed' in prior:
                previous = int(prior['last_observed'])
                if prior['last_boot'] != boot:
                    external.append({'observed': observed, 'resource': 'monitor',
                                     'metric': 'Boot identity changed', 'state': 'observed',
                                     'value': None, 'detail': 'New boot observed; downtime unknown'})
                if observed - previous > max(interval * 3, 15):
                    external.append({'observed': observed, 'resource': 'monitor',
                                     'metric': 'Monitoring gap', 'state': 'observed',
                                     'value': observed - previous,
                                     'detail': 'Seconds between committed observations; not downtime'})
                elif observed < previous:
                    external.append({'observed': observed, 'resource': 'monitor',
                                     'metric': 'Clock moved backward', 'state': 'observed',
                                     'value': None, 'detail': 'Realtime order changed'})
            database.execute("INSERT OR REPLACE INTO metadata VALUES ('last_boot',?)", (boot,))
        for item in external[:256]:
            database.execute('INSERT INTO events(observed,resource,metric,state,value,detail) '
                             'VALUES (?,?,?,?,?,?)', tuple(item[key] for key in
                                 ('observed', 'resource', 'metric', 'state', 'value', 'detail')))
        database.execute('DELETE FROM events WHERE id NOT IN '
                         '(SELECT id FROM events ORDER BY id DESC LIMIT ?)', (MAX_EVENTS,))
        for key, value in (('last_token', token), ('last_observed', str(observed)),
                           ('warning', warning[:4096])):
            database.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)', (key, value))
        if progress is not None:
            database.executemany('INSERT OR REPLACE INTO metadata VALUES (?,?)',
                                 [('rotation:'+key, value) for key, value in progress.items()])
        return events


def incident_summary(database: sqlite3.Connection) -> list[dict]:
    """Summarize every retained active lifetime, independently of event-page truncation.

    The digest changes when any incident opens or closes, not when its value changes.
    Default live notification overlaps are separated for desktop duplicate suppression.
    """
    metadata = database.execute(
        "SELECT value FROM metadata WHERE key='health_rule_metrics'").fetchone()
    metrics = json.loads(metadata[0]) if metadata else {}
    groups = {}
    for rule, resource, identity in database.execute(
            'SELECT rule,resource,identity FROM alert_state WHERE active=1 '
            'ORDER BY rule,resource,identity'):
        name = metrics.get(rule, rule)
        category = 'other'
        if (rule, resource, name) == ('cpu-busy', 'cpu', 'Utilization'):
            category = 'cpu-pressure'
        elif (rule, resource, name) == ('memory-pressure', 'pressure:memory',
                                        'Full average (10 s)'):
            category = 'memory-pressure'
        if category not in groups:
            groups[category] = [hashlib.sha256(), 0, resource + ' · ' + name]
        group = groups[category]
        group[0].update(json.dumps([rule, resource, identity], ensure_ascii=True).encode())
        group[1] += 1
    return [{'category': category, 'digest': digest.hexdigest(), 'count': count,
             'example': example} for category, (digest, count, example) in sorted(groups.items())]


def comparison_keys(values: object) -> list[tuple[str, str, str, str]]:
    """Validate distinct exact series with a shared source unit before querying."""
    if not isinstance(values, (list, tuple)) or not 1 <= len(values) <= 4:
        raise ValueError('Select one to four exact history series')
    keys = []
    for value in values:
        if (not isinstance(value, (list, tuple)) or len(value) != 4 or
                any(not isinstance(part, str) or len(part) > 1024 or '\x00' in part
                    for part in value) or not value[0] or not value[1]):
            raise ValueError('Invalid comparison series identity')
        key = tuple(value)
        if key in keys or (keys and key[3] != keys[0][3]):
            raise ValueError('Comparison series must be distinct and use the same source unit')
        keys.append(key)
    return keys


def query(directory: Path, kind: str, since: int, tier: int, limit: int,
          search: str = '', series: tuple[str, str, str, str] | None = None,
          incidents: dict | None = None,
          comparison: list | None = None,
          time_weighted: bool = False) -> tuple[list[dict], str]:
    """Return bounded newest-first history, event or latest rows without opening a writer."""
    if tier not in TIERS or not 1 <= limit <= MAX_QUERY_ROWS or len(search) > 1024:
        raise ValueError('Invalid history query')
    if time_weighted and (kind != 'system-history' or tier not in WEIGHTED_TIERS):
        raise ValueError('Time-weighted history requires a 60, 900 or 3600 second tier')
    if series is not None and (kind not in ('system-history', 'system-availability') or
            len(series) != 4 or any(not isinstance(item, str) or len(item) > 1024
                                    for item in series)):
        raise ValueError('Invalid exact history series')
    keys = comparison_keys(comparison) if comparison is not None else []
    if keys and (series is not None or kind not in ('system-history', 'system-availability') or
                 limit < len(keys) or (kind == 'system-availability' and
                                       any(key[0] != 'monitor' for key in keys))):
        raise ValueError('Invalid history comparison query')
    if incidents is not None and kind != 'system-events':
        raise ValueError('Incident summaries require system-events')
    with connection(directory) as database:
        # Both the event page and active states must describe the same committed sample.
        if incidents is not None or keys:
            database.execute('BEGIN')
        warning = database.execute("SELECT value FROM metadata WHERE key='warning'").fetchone()
        if time_weighted and not database.execute(
                "SELECT name FROM sqlite_master WHERE name='weighted_samples'").fetchone():
            return [], 'No time-weighted observations retained yet; older history is unchanged.'
        if time_weighted:
            # Filter previously retained derived rows before applying query limits.
            # Ordinary history and existing valid weighted data remain unchanged.
            database.create_function('weighted_eligible', 3, weighted_eligible,
                                     deterministic=True)
        table = 'weighted_samples' if time_weighted else 'samples'
        average = ('integral/seconds AS value,seconds AS covered_seconds' if time_weighted
                   else 'total/count AS value')
        term = '%' + search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        where = "(resource LIKE ? ESCAPE '\\' OR metric LIKE ? ESCAPE '\\')"
        if kind in ('system-history', 'system-availability'):
            extra = " AND resource='monitor'" if kind == 'system-availability' else ''
            if time_weighted:
                extra += ' AND weighted_eligible(resource,metric,unit)'
            if series is not None:
                extra += ' AND resource=? AND metric=? AND identity=? AND unit=?'
            sql = ('SELECT resource,identity,metric,unit,bucket AS observed,tier,count, '
                   f'{average},minimum,maximum FROM {table} WHERE tier=? AND '
                   'bucket>=? AND ' + where + extra + ' ORDER BY bucket DESC,resource,metric LIMIT ?')
            args = (tier, since - since % tier, term, term, *(series or ()), limit+1)
        elif kind == 'system-events':
            sql = ('SELECT id,observed,resource,metric,state,value,detail FROM events '
                   'WHERE observed>=? AND ' + where + ' ORDER BY id DESC LIMIT ?')
            args = (since, term, term, limit+1)
        elif kind == 'metrics':
            sql = ('SELECT * FROM latest WHERE observed>=? AND ' + where +
                   ' ORDER BY resource,metric,identity,unit LIMIT ?')
            args = (int(time.time()) - LATEST_MAX_AGE, term, term, limit+1)
        else:
            raise ValueError('Unsupported history query')
        deadline = time.monotonic() + 5
        database.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
        comparison_notes = []
        if keys:
            # Each series receives a separate fair share of the total response budget.
            # A single read transaction protects against mixing committed generations.
            rows = []
            for index, key in enumerate(keys):
                capacity = limit // len(keys) + int(index < limit % len(keys))
                exact_sql = ('SELECT resource,identity,metric,unit,bucket AS observed,tier,count, '
                             f'{average},minimum,maximum FROM {table} WHERE tier=? AND '
                             'bucket>=? AND resource=? AND metric=? AND identity=? AND unit=? ' +
                             ('AND weighted_eligible(resource,metric,unit) ' if time_weighted else '') +
                             'ORDER BY bucket DESC LIMIT ?')
                exact = [dict(row) for row in database.execute(
                    exact_sql, (tier, since - since % tier, *key, capacity + 1))]
                if not exact:
                    comparison_notes.append(f'Series {index+1}: no retained buckets')
                elif len(exact) > capacity:
                    comparison_notes.append(f'Series {index+1}: bucket limit reached')
                rows.extend(exact[:capacity])
            rows.sort(key=lambda item: (-item['observed'], item['resource'], item['metric'],
                                       item['identity'], item['unit']))
        else:
            rows = [dict(row) for row in database.execute(sql, args)]
        if incidents is not None:
            incidents['active_incidents'] = incident_summary(database)
    note = ('Observed samples only; averages are sample-weighted, not time-weighted. '
            'Gaps and inaccessible resources are not zero. Parent workloads overlap children.')
    if time_weighted:
        note = ('Time-weighted sample-and-hold estimates; covered_seconds is observed interval '
                'coverage. Only classified gauges and rates are included; gaps, counters, '
                'isolated interval samples and unknown measurements are excluded.')
    if comparison_notes:
        note += ' ' + '; '.join(comparison_notes) + '.'
    if warning and warning[0]:
        note += ' Last sample: ' + warning[0]
    if kind == 'system-availability':
        note += ' Heartbeats demonstrate committed observations, not continuous uptime. '
        note += 'Host uptime is sampled; absent buckets cannot establish downtime.'
    if kind == 'metrics':
        now = int(time.time())
        note += ' Latest observations expire after one hour; inspect per-series age.'
        for row in rows:
            row['age_seconds'] = max(0, now - row['observed'])
            row['stale'] = row['age_seconds'] > 120
        if any(row['stale'] for row in rows):
            note += ' Some retained observations are older than 120 seconds.'
    if len(rows) > limit:
        note += ' Result limit reached; refine the query.'
    for row in rows[:limit]:
        if kind in ('system-history', 'system-availability', 'metrics'):
            row['measurement_kind'] = measurement_kind(row['resource'], row['metric'],
                                                       row['unit'])
        if kind in ('system-history', 'system-availability'):
            row['detail'] = time.strftime('%Y-%m-%d %H:%M:%S UTC',
                                         time.gmtime(row['observed'])) + (
                f" · {row['tier']}s bucket · {row['count']} observations")
            if time_weighted:
                row['detail'] += f" · {row['covered_seconds']}s covered"
        elif kind == 'system-events':
            row['detail'] = time.strftime('%Y-%m-%d %H:%M:%S UTC',
                                         time.gmtime(row['observed'])) + (
                f" · {row['state']} · {row['detail']}")
    return rows[:limit], note
