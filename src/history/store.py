"""Maintain bounded, private SQLite history and consistent report snapshots."""

from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import stat
import time
from typing import Iterator

from device_history import BATTERY_BUCKET_SECONDS, BatteryObservation, StartupObservation
from sampling import Usage

DAY_SECONDS = 86400
RETENTION_DEFAULT = 30
RETENTION_CHOICES = (7, 30, 90, 365)
PERIOD_CHOICES = (1, 7, 30, 90, 0)
MAX_REPORT_ROWS = 2048
MAX_DATABASE_PAGES = 65536

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    retention INTEGER NOT NULL,
    generation INTEGER NOT NULL,
    last_sample INTEGER NOT NULL
);
INSERT OR IGNORE INTO settings VALUES (1, 30, 0, 0);
CREATE TABLE IF NOT EXISTS usage (
    day INTEGER NOT NULL,
    app TEXT NOT NULL,
    name TEXT NOT NULL,
    cpu REAL NOT NULL,
    runtime REAL NOT NULL,
    rss_seconds REAL NOT NULL,
    rss_duration REAL NOT NULL,
    peak INTEGER NOT NULL,
    read_bytes REAL,
    write_bytes REAL,
    gpu REAL,
    energy REAL,
    last_seen INTEGER NOT NULL,
    received REAL,
    sent REAL,
    PRIMARY KEY (day, app)
) WITHOUT ROWID;
"""
DEVICE_SCHEMA = """
CREATE TABLE IF NOT EXISTS battery_history (
    bucket INTEGER NOT NULL,
    name TEXT NOT NULL,
    observed INTEGER NOT NULL,
    status TEXT NOT NULL,
    charge INTEGER,
    energy_wh REAL,
    power_w REAL,
    PRIMARY KEY(bucket, name)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS startup_history (
    boot TEXT NOT NULL,
    login_us INTEGER NOT NULL,
    unit TEXT NOT NULL,
    invocation TEXT NOT NULL,
    source TEXT NOT NULL,
    observed INTEGER NOT NULL,
    cpu_ns INTEGER,
    read_bytes INTEGER,
    write_bytes INTEGER,
    PRIMARY KEY(boot, login_us, unit, invocation)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS startup_history_observed ON startup_history(observed);
"""
UPSERT = """
INSERT INTO usage (day,app,name,cpu,runtime,rss_seconds,rss_duration,peak,read_bytes,
                   write_bytes,gpu,energy,last_seen,received,sent,payload_received,payload_sent,nvml_seconds)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(day, app) DO UPDATE SET
    name = excluded.name,
    cpu = cpu + excluded.cpu,
    runtime = runtime + excluded.runtime,
    rss_seconds = rss_seconds + excluded.rss_seconds,
    rss_duration = rss_duration + excluded.rss_duration,
    peak = max(peak, excluded.peak),
    read_bytes = CASE WHEN read_bytes IS NULL AND excluded.read_bytes IS NULL
        THEN NULL ELSE coalesce(read_bytes, 0) + coalesce(excluded.read_bytes, 0) END,
    write_bytes = CASE WHEN write_bytes IS NULL AND excluded.write_bytes IS NULL
        THEN NULL ELSE coalesce(write_bytes, 0) + coalesce(excluded.write_bytes, 0) END,
    gpu = CASE WHEN gpu IS NULL AND excluded.gpu IS NULL
        THEN NULL ELSE coalesce(gpu, 0) + coalesce(excluded.gpu, 0) END,
    energy = CASE WHEN energy IS NULL AND excluded.energy IS NULL
        THEN NULL ELSE coalesce(energy, 0) + coalesce(excluded.energy, 0) END,
    received = CASE WHEN received IS NULL AND excluded.received IS NULL
        THEN NULL ELSE coalesce(received, 0) + coalesce(excluded.received, 0) END,
    sent = CASE WHEN sent IS NULL AND excluded.sent IS NULL
        THEN NULL ELSE coalesce(sent, 0) + coalesce(excluded.sent, 0) END,
    payload_received = CASE WHEN payload_received IS NULL AND excluded.payload_received IS NULL
        THEN NULL ELSE coalesce(payload_received, 0) + coalesce(excluded.payload_received, 0) END,
    payload_sent = CASE WHEN payload_sent IS NULL AND excluded.payload_sent IS NULL
        THEN NULL ELSE coalesce(payload_sent, 0) + coalesce(excluded.payload_sent, 0) END,
    nvml_seconds = CASE WHEN nvml_seconds IS NULL AND excluded.nvml_seconds IS NULL
        THEN NULL ELSE coalesce(nvml_seconds, 0) + coalesce(excluded.nvml_seconds, 0) END,
    last_seen = max(last_seen, excluded.last_seen)
"""


def state_directory() -> Path:
    """Resolve XDG state storage, ignoring invalid relative overrides."""
    configured = os.environ.get("XDG_STATE_HOME", "")
    root = Path(configured) if configured.startswith("/") else Path.home() / ".local/state"
    return root / "majoris-processes"


def private_directory(directory: Path) -> None:
    """Reject unsafe ownership, permissions and symlinked database components."""
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise PermissionError(f"History directory must be private: {directory}")
    for filename in ("history.sqlite3", "history.sqlite3-wal", "history.sqlite3-shm",
                     "history.sqlite3-journal", "collector.lock"):
        path = directory / filename
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_mode & 0o077 or info.st_nlink != 1):
            raise PermissionError(f"Unsafe history file: {path}")


@contextmanager
def connect(directory: Path) -> Iterator[sqlite3.Connection]:
    """Open a private, versioned database and always close its connection."""
    private_directory(directory)
    db = sqlite3.connect(directory / "history.sqlite3", timeout=5)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
        db.execute("PRAGMA secure_delete=ON")
        db.execute(f"PRAGMA max_page_count={MAX_DATABASE_PAGES}")
        with db:
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, 4, 5, 6):
                raise ValueError("Unsupported history database version")
            if version == 0:
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
            elif version == 1:
                db.execute("ALTER TABLE usage ADD COLUMN received REAL")
                db.execute("ALTER TABLE usage ADD COLUMN sent REAL")
            if version < 3:
                for statement in DEVICE_SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
            if version < 4:
                db.execute("ALTER TABLE usage ADD COLUMN payload_received REAL")
                db.execute("ALTER TABLE usage ADD COLUMN payload_sent REAL")
            if version < 5:
                db.execute("ALTER TABLE usage ADD COLUMN nvml_seconds REAL")
            if version < 6:
                db.execute("ALTER TABLE startup_history ADD COLUMN duration_us INTEGER")
                db.execute("ALTER TABLE startup_history ADD COLUMN provenance TEXT "
                           "NOT NULL DEFAULT 'unit-login-window'")
                db.execute("PRAGMA user_version=6")
        # Additive companion table: old v6 readers and writers retain their contract.
        with db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS unit_usage (
                    day INTEGER NOT NULL, unit TEXT NOT NULL, app TEXT NOT NULL,
                    seconds REAL NOT NULL, cpu_seconds REAL, read_bytes REAL,
                    write_bytes REAL, received_bytes REAL, sent_bytes REAL,
                    PRIMARY KEY(day,unit,app)
                ) WITHOUT ROWID
            """)
            db.execute("CREATE TABLE IF NOT EXISTS unit_usage_generation "
                       "(id INTEGER PRIMARY KEY CHECK(id=1), generation INTEGER NOT NULL)")
            generation = db.execute("SELECT generation FROM settings").fetchone()[0]
            old = db.execute("SELECT generation FROM unit_usage_generation WHERE id=1").fetchone()
            if old is None or old[0] != generation:
                db.execute("DELETE FROM unit_usage")
                db.execute("INSERT OR REPLACE INTO unit_usage_generation VALUES (1,?)",
                           (generation,))
        yield db
    finally:
        db.close()


def configuration(db: sqlite3.Connection) -> tuple[int, int, int]:
    """Return retention days, reset generation and latest successful sample timestamp."""
    return db.execute("SELECT retention,generation,last_sample FROM settings").fetchone()


def prune(db: sqlite3.Connection, now: int, retention: int) -> None:
    """Remove buckets outside the inclusive UTC calendar-day retention window."""
    cutoff = now // DAY_SECONDS - retention + 1
    db.execute("DELETE FROM usage WHERE day < ?", (cutoff,))
    db.execute("DELETE FROM unit_usage WHERE day < ?", (cutoff,))
    db.execute("DELETE FROM battery_history WHERE bucket < ?",
               (cutoff * DAY_SECONDS // BATTERY_BUCKET_SECONDS,))
    db.execute("DELETE FROM startup_history WHERE observed < ?", (cutoff * DAY_SECONDS,))


def write_interval(db: sqlite3.Connection, generation: int, now: int,
                   records: list[Usage], battery: list[BatteryObservation] | None = None,
                   startup: list[StartupObservation] | None = None,
                   units: list[dict] | None = None) -> bool:
    """Commit one interval atomically unless a reset invalidated its baseline."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        retention, current_generation, _ = configuration(db)
        if current_generation != generation:
            return False
        prune(db, now, retention)
        for row in records:
            db.execute(UPSERT, (now // DAY_SECONDS, row.app, row.name, row.cpu,
                               row.runtime, row.rss_seconds, row.rss_duration, row.peak,
                               row.read, row.write, row.gpu, row.energy, row.last_seen,
                               row.received, row.sent, row.payload_received, row.payload_sent,
                               row.nvml_seconds))
        for unit in units or []:
            db.execute("""
                INSERT INTO unit_usage VALUES (?,?,?,?,?,?,?,?,?)
                ON CONFLICT(day,unit,app) DO UPDATE SET
                    seconds=seconds+excluded.seconds,
                    cpu_seconds=CASE WHEN excluded.cpu_seconds IS NULL THEN cpu_seconds
                        ELSE coalesce(cpu_seconds,0)+excluded.cpu_seconds END,
                    read_bytes=CASE WHEN excluded.read_bytes IS NULL THEN read_bytes
                        ELSE coalesce(read_bytes,0)+excluded.read_bytes END,
                    write_bytes=CASE WHEN excluded.write_bytes IS NULL THEN write_bytes
                        ELSE coalesce(write_bytes,0)+excluded.write_bytes END,
                    received_bytes=CASE WHEN excluded.received_bytes IS NULL THEN received_bytes
                        ELSE coalesce(received_bytes,0)+excluded.received_bytes END,
                    sent_bytes=CASE WHEN excluded.sent_bytes IS NULL THEN sent_bytes
                        ELSE coalesce(sent_bytes,0)+excluded.sent_bytes END
            """, (now // DAY_SECONDS, *(unit[key] for key in (
                'unit', 'app', 'seconds', 'cpu_seconds', 'read_bytes', 'write_bytes',
                'received_bytes', 'sent_bytes'))))
        for row in battery or []:
            db.execute("""
                INSERT INTO battery_history VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(bucket,name) DO UPDATE SET observed=excluded.observed,
                    status=excluded.status,charge=excluded.charge,energy_wh=excluded.energy_wh,
                    power_w=excluded.power_w WHERE excluded.observed >= observed
            """, (now // BATTERY_BUCKET_SECONDS, row.name, now, row.status, row.charge,
                  row.energy_wh, row.power_w))
        for row in startup or []:
            db.execute("""
                INSERT INTO startup_history VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(boot,login_us,unit,invocation) DO UPDATE SET
                    observed=excluded.observed, source=excluded.source,
                    cpu_ns=excluded.cpu_ns, read_bytes=excluded.read_bytes,
                    write_bytes=excluded.write_bytes, duration_us=excluded.duration_us,
                    provenance=excluded.provenance
                WHERE excluded.observed >= observed
            """, (row.boot, row.login_us, row.unit, row.invocation, row.source, now,
                  row.cpu_ns, row.read, row.write, row.duration_us, row.provenance))
        db.execute("UPDATE settings SET last_sample=?", (now,))
    return True


def set_retention(db: sqlite3.Connection, days: int, now: int) -> None:
    """Persist an approved retention choice and immediately remove expired rows."""
    if days not in RETENTION_CHOICES:
        raise ValueError("Unsupported retention period")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE settings SET retention=?", (days,))
        prune(db, now, days)


def reset(db: sqlite3.Connection) -> None:
    """Clear retained records and invalidate the collector's pre-reset interval."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM usage")
        db.execute("DELETE FROM unit_usage")
        db.execute("DELETE FROM battery_history")
        db.execute("DELETE FROM startup_history")
        db.execute("UPDATE settings SET generation=generation+1,last_sample=0")
        db.execute("UPDATE unit_usage_generation SET generation=(SELECT generation FROM settings)")
    # A busy reader can defer checkpointing; this is not a secure-erasure promise.
    db.execute("PRAGMA wal_checkpoint(TRUNCATE)")


def unit_report(db: sqlite3.Connection, days: int, now: int | None = None) -> tuple:
    """Report separately retained application-unit observations within personal retention."""
    if days not in PERIOD_CHOICES:
        raise ValueError('Unsupported report period')
    now = int(time.time()) if now is None else now
    with db:
        db.execute('BEGIN IMMEDIATE')
        retention, _, last = configuration(db)
        prune(db, now, retention)
        cutoff = now // DAY_SECONDS - min(days or retention, retention) + 1
        rows = db.execute("""
            SELECT unit,app,sum(seconds),sum(cpu_seconds),sum(read_bytes),sum(write_bytes),
                   sum(received_bytes),sum(sent_bytes)
            FROM unit_usage WHERE day>=? GROUP BY unit,app
            ORDER BY unit,app LIMIT ?
        """, (cutoff, MAX_REPORT_ROWS + 1)).fetchall()
    return retention, last, len(rows) > MAX_REPORT_ROWS, rows[:MAX_REPORT_ROWS]


def report(db: sqlite3.Connection, days: int, now: int | None = None) -> tuple:
    """Read one consistent, limited report; expired records are excluded even offline."""
    if days not in PERIOD_CHOICES:
        raise ValueError("Unsupported report period")
    now = int(time.time()) if now is None else now
    with db:
        db.execute("BEGIN IMMEDIATE")
        retention, _, last = configuration(db)
        prune(db, now, retention)
        cutoff = now // DAY_SECONDS - min(days or retention, retention) + 1
        rows = db.execute("""
            SELECT app, max(name), sum(cpu), sum(runtime),
                sum(rss_seconds)/nullif(sum(rss_duration),0), max(peak),
                sum(read_bytes), sum(write_bytes), sum(gpu), sum(energy), max(last_seen),
                sum(received), sum(sent), sum(payload_received), sum(payload_sent), sum(nvml_seconds)
            FROM usage WHERE day BETWEEN ? AND ? GROUP BY app
            ORDER BY sum(cpu) DESC, app LIMIT ?
        """, (cutoff, now // DAY_SECONDS, MAX_REPORT_ROWS + 1)).fetchall()
    return retention, last, len(rows) > MAX_REPORT_ROWS, rows[:MAX_REPORT_ROWS]


def device_report(db: sqlite3.Connection, days: int, now: int | None = None) -> tuple:
    """Return bounded battery and startup reports from the same retained snapshot."""
    if days not in PERIOD_CHOICES:
        raise ValueError("Unsupported report period")
    now = int(time.time()) if now is None else now
    with db:
        db.execute("BEGIN IMMEDIATE")
        retention, _, _ = configuration(db)
        prune(db, now, retention)
        cutoff = (now // DAY_SECONDS - min(days or retention, retention) + 1) * DAY_SECONDS
        battery = db.execute("""
            SELECT observed,name,status,charge,energy_wh,power_w FROM battery_history
            WHERE observed BETWEEN ? AND ? ORDER BY observed DESC,name LIMIT ?
        """, (cutoff, now, MAX_REPORT_ROWS + 1)).fetchall()
        startup = db.execute("""
            SELECT observed,unit,source,cpu_ns,read_bytes,write_bytes,boot,login_us,invocation,
                   duration_us,provenance
            FROM startup_history WHERE observed BETWEEN ? AND ?
            ORDER BY observed DESC,unit LIMIT ?
        """, (cutoff, now, MAX_REPORT_ROWS + 1)).fetchall()
    return battery[:MAX_REPORT_ROWS], startup[:MAX_REPORT_ROWS], (
        len(battery) > MAX_REPORT_ROWS or len(startup) > MAX_REPORT_ROWS)
