"""Retain bounded kernel exit records separately from sampled application history."""

from contextlib import closing
import hashlib
import os
from pathlib import Path
import sqlite3
import stat
import time

from advanced_accounting import ACCOUNT_FILE, exit_record
from observations import Budget, metric
from system_history import directory_for, private_directory, safe_file, writer_lock

DATABASE = 'exit-history.sqlite3'
MAX_RECORDS = 65536
MAX_BATCH = 4096
MAX_SOURCES = 128
MAX_ROTATIONS = 16
MAX_BYTES = 64 * 1024 * 1024
MAX_COPY_PREFIX = 4 * 1024 * 1024
EMPTY_PREFIX = bytes(32)


def sources(path: Path, budget: Budget) -> list[Path]:
    """Read numbered, uncompressed rename rotations before the current file."""
    result = []
    for index in range(MAX_ROTATIONS, 0, -1):
        candidate = path.with_name(f'{path.name}.{index}')
        if candidate.exists() or candidate.is_symlink():
            result.append(candidate)
    if path.with_name(f'{path.name}.{MAX_ROTATIONS + 1}').exists():
        budget.warnings.add('Older numbered rotations exceed the collection budget')
    if any(path.with_name(f'{path.name}.{index}.gz').exists()
           for index in range(1, MAX_ROTATIONS + 1)):
        budget.warnings.add('Compressed accounting rotations are not imported')
    result.append(path)
    return result


def digest(data: bytes) -> str:
    """Fingerprint one record to detect replaced or truncated files."""
    return hashlib.sha256(data).hexdigest()


def prefix_digest(stream, length: int, budget: Budget) -> bytes | None:
    """Verify a bounded copied prefix with the same incremental hash chain as ingestion."""
    if length > MAX_COPY_PREFIX:
        return None
    stream.seek(0)
    prefix = EMPTY_PREFIX
    for _ in range(length // 64):
        if not budget.available():
            return None
        data = stream.read(64)
        if len(data) != 64:
            return None
        prefix = hashlib.sha256(prefix + data).digest()
    return prefix


def initialize(database: sqlite3.Connection) -> None:
    """Create a private independent exit store, with no App History schema changes."""
    version = database.execute('PRAGMA user_version').fetchone()[0]
    if version == 1:
        return
    if version or database.execute('SELECT name FROM sqlite_master').fetchone():
        raise ValueError('Unsupported exit history database')
    database.executescript('''
        BEGIN;
        CREATE TABLE checkpoints (device INTEGER, inode INTEGER, offset INTEGER,
            first TEXT, anchor TEXT, prefix TEXT, observed INTEGER, PRIMARY KEY(device,inode));
        CREATE TABLE exits (id INTEGER PRIMARY KEY, uid INTEGER, pid INTEGER,
            started INTEGER, elapsed REAL, cpu REAL, status INTEGER, flags INTEGER,
            command TEXT, imported INTEGER);
        PRAGMA user_version=1;
        COMMIT;
    ''')


def consume(database: sqlite3.Connection, path: Path, budget: Budget,
            remaining: int, now: int) -> int:
    """Commit complete records and their source checkpoint in the caller's transaction."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        budget.warnings.add(f'Exit accounting source unavailable: {error.strerror}')
        return 0
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            budget.warnings.add('Untrusted process accounting source skipped')
            return 0
        end = info.st_size - info.st_size % 64
        if end == 0:
            return 0
        identity = (info.st_dev, info.st_ino)
        first = digest(stream.read(64))
        old = database.execute('SELECT offset,first,anchor,prefix FROM checkpoints '
                               'WHERE device=? AND inode=?', identity).fetchone()
        offset = 0
        prefix = EMPTY_PREFIX
        if old is not None and old[0] <= end and old[1] == first:
            stream.seek(old[0] - 64)
            if digest(stream.read(64)) == old[2]:
                offset = old[0]
                prefix = bytes.fromhex(old[3])
        if old is not None and offset == 0:
            budget.warnings.add('Accounting source truncated or replaced; new generation imported')
        if old is None and path.name != ACCOUNT_FILE.name:
            # A copied rotation may duplicate records consumed from the live file.
            candidates = database.execute(
                'SELECT offset,anchor,prefix FROM checkpoints WHERE first=? '
                'AND offset<=? ORDER BY offset DESC', (first, end)).fetchall()
            for previous, anchor, expected in candidates:
                stream.seek(previous - 64)
                if digest(stream.read(64)) != anchor:
                    continue
                verified = prefix_digest(stream, previous, budget)
                if verified is None:
                    budget.warnings.add('Ambiguous copied rotation exceeds verification budget')
                    return 0
                if verified.hex() == expected:
                    offset = previous
                    prefix = verified
                    database.execute(
                        'INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?,?,?,?)',
                        (*identity, offset, first, anchor, prefix.hex(), now))
                    budget.warnings.add('Verified copied rotation prefix skipped')
                    break
        stream.seek(offset)
        count = 0
        anchor = None
        while count < remaining and offset < end and budget.available():
            data = stream.read(64)
            try:
                record = exit_record(data)
            except ValueError:
                budget.warnings.add('Incomplete or unsupported exit record; checkpoint stopped')
                break
            if os.getuid() == 0 or record['uid'] == os.getuid():
                database.execute('INSERT INTO exits VALUES (NULL,?,?,?,?,?,?,?,?,?)', (
                    record['uid'], record['pid'], record['started_realtime_seconds'],
                    record['elapsed_seconds'], record['cpu_seconds'], record['exit_status'],
                    record['flags'], record['command'], now))
            offset += 64
            count += 1
            anchor = digest(data)
            prefix = hashlib.sha256(prefix + data).digest()
        if anchor is not None:
            database.execute('INSERT OR REPLACE INTO checkpoints VALUES (?,?,?,?,?,?,?)',
                             (*identity, offset, first, anchor, prefix.hex(), now))
        if offset < end:
            budget.warnings.add('Exit accounting backlog remains; run another collection cycle')
        if end != info.st_size:
            budget.warnings.add('Partial trailing accounting record deferred')
        return count


def refresh(directory: Path, budget: Budget, path: Path = ACCOUNT_FILE) -> None:
    """Incrementally consume bounded sources under one private writer lock."""
    directory = private_directory(directory, True)
    with writer_lock(directory):
        database_path = directory / DATABASE
        safe_file(database_path, True)
        journal = database_path.with_name(DATABASE + '-journal')
        if journal.exists() or journal.is_symlink():
            safe_file(journal, False)
        with closing(sqlite3.connect(database_path.as_uri() + '?mode=rw', uri=True,
                                     timeout=5)) as database:
            database.execute('PRAGMA trusted_schema=OFF')
            database.execute('PRAGMA journal_mode=DELETE')
            page_size = database.execute('PRAGMA page_size').fetchone()[0]
            database.execute(f'PRAGMA max_page_count={MAX_BYTES // page_size}')
            initialize(database)
            with database:
                database.execute('BEGIN IMMEDIATE')
                remaining = MAX_BATCH
                now = int(time.time())
                for source in sources(path, budget):
                    if not remaining or not budget.available():
                        break
                    remaining -= consume(database, source, budget, remaining, now)
                database.execute('DELETE FROM exits WHERE id NOT IN '
                                 '(SELECT id FROM exits ORDER BY id DESC LIMIT ?)',
                                 (MAX_RECORDS,))
                database.execute('DELETE FROM checkpoints WHERE (device,inode) NOT IN '
                                 '(SELECT device,inode FROM checkpoints ORDER BY observed DESC '
                                 'LIMIT ?)', (MAX_SOURCES,))


def retained(directory: Path, limit: int, search: str = '') -> list[dict]:
    """Read retained records without opening a writer or exposing other users' rows."""
    directory = private_directory(directory, False)
    path = directory / DATABASE
    safe_file(path, False)
    journal = path.with_name(DATABASE + '-journal')
    if journal.exists() or journal.is_symlink():
        safe_file(journal, False)
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)) as database:
        database.row_factory = sqlite3.Row
        database.execute('PRAGMA trusted_schema=OFF')
        if database.execute('PRAGMA user_version').fetchone()[0] != 1:
            raise ValueError('Unsupported exit history database')
        rows = database.execute('SELECT * FROM exits WHERE (?=0 OR uid=?) '
                                'AND instr(lower(command),lower(?))>0 ORDER BY id DESC LIMIT ?',
                                (os.getuid(), os.getuid(), search, limit))
        return [{**dict(item), **metric(f"uid:{item['uid']} pid:{item['pid']}",
                 item['command'], item['cpu'], 'seconds',
                 'Retained kernel exit record; not sampled App History')}
                for item in rows]


def personal_directory() -> Path:
    """Keep exit records in a separate private directory for the invoking UID."""
    return directory_for('personal').with_name('exit-history')
