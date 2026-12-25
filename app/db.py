import json
import logging
import shutil
import sqlite3
import threading
import time

from . import config, upgrade_backup
from .config import DATA_DIR
from .logging_setup import describe

_lock = threading.RLock()
log = logging.getLogger("db")

SCHEMA_VERSION = 2


class DBTooNew(Exception):
    pass
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS series (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS meetings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  title TEXT NOT NULL DEFAULT '',
  started_at REAL NOT NULL,
  ended_at REAL,
  duration REAL,
  language TEXT DEFAULT '',
  status TEXT NOT NULL DEFAULT 'live',
  audio_path TEXT,
  role TEXT DEFAULT '',
  max_spk INTEGER DEFAULT 0,
  notes TEXT DEFAULT '',
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS utterances (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  speaker_id INTEGER NOT NULL,
  start_time REAL NOT NULL,
  end_time REAL,
  ts REAL NOT NULL,
  lang TEXT DEFAULT '',
  text TEXT NOT NULL,
  translation TEXT DEFAULT '',
  corrected_text TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS speakers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT DEFAULT '',
  embedding BLOB,
  count INTEGER DEFAULT 1,
  language TEXT DEFAULT '',
  lang_votes TEXT DEFAULT '{}',
  role TEXT DEFAULT '',
  company TEXT DEFAULT '',
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS contexts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  type TEXT NOT NULL,
  path TEXT DEFAULT '',
  content_hash TEXT DEFAULT '',
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS context_chunks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  context_id INTEGER NOT NULL REFERENCES contexts(id) ON DELETE CASCADE,
  seq INTEGER NOT NULL,
  text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS meeting_contexts (
  meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  context_id INTEGER NOT NULL,
  name TEXT DEFAULT '',
  PRIMARY KEY (meeting_id, context_id)
);
CREATE TABLE IF NOT EXISTS meeting_participants (
  meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  speaker_id INTEGER NOT NULL,
  name TEXT DEFAULT '',
  PRIMARY KEY (meeting_id, speaker_id)
);
CREATE TABLE IF NOT EXISTS interventions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  utterance_id INTEGER,
  type TEXT NOT NULL,
  confidence REAL DEFAULT 0,
  urgency TEXT DEFAULT '',
  by_speaker TEXT DEFAULT '',
  question TEXT DEFAULT '',
  context TEXT DEFAULT '[]',
  suggested_answer TEXT DEFAULT '',
  answer_explain TEXT DEFAULT '',
  user_action TEXT DEFAULT '',
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS my_facts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER REFERENCES meetings(id) ON DELETE CASCADE,
  utterance_id INTEGER,
  kind TEXT DEFAULT 'commit',
  text TEXT NOT NULL,
  source_text TEXT DEFAULT '',
  due TEXT DEFAULT '',
  weight REAL DEFAULT 1.0,
  created_at REAL NOT NULL,
  expires_at REAL
);
CREATE TABLE IF NOT EXISTS near_misses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  utterance_id INTEGER,
  by_speaker TEXT DEFAULT '',
  text TEXT DEFAULT '',
  lane TEXT DEFAULT '',
  llm_type TEXT DEFAULT '',
  confidence REAL DEFAULT 0,
  why TEXT DEFAULT '',
  verdict TEXT,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS misses (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS audio_segments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  path TEXT NOT NULL,
  start_off REAL DEFAULT 0,
  duration REAL
);
CREATE TABLE IF NOT EXISTS meeting_anon_labels (
  meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  speaker_id INTEGER NOT NULL,
  n INTEGER NOT NULL,
  PRIMARY KEY (meeting_id, speaker_id)
);
CREATE TABLE IF NOT EXISTS trash (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  kind TEXT NOT NULL,
  ref_id INTEGER NOT NULL,
  label TEXT DEFAULT '',
  payload TEXT NOT NULL,
  files TEXT DEFAULT '[]',
  deleted_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS llm_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts REAL NOT NULL,
  meeting_id INTEGER,
  role TEXT NOT NULL,
  backend TEXT DEFAULT '',
  model TEXT DEFAULT '',
  tokens_in INTEGER DEFAULT 0,
  tokens_out INTEGER DEFAULT 0,
  tokens_cached INTEGER DEFAULT 0,
  latency_ms INTEGER DEFAULT 0,
  cost_usd REAL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_llm_calls_ts ON llm_calls(ts);
CREATE TABLE IF NOT EXISTS topics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
  start_ts REAL, end_ts REAL,
  title TEXT DEFAULT '',
  points TEXT DEFAULT '[]'
);
CREATE VIRTUAL TABLE IF NOT EXISTS utterances_fts USING fts5(
  text, translation, corrected_text, content='utterances', content_rowid='id',
  tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS utt_ai AFTER INSERT ON utterances BEGIN
  INSERT INTO utterances_fts(rowid, text, translation, corrected_text)
  VALUES (new.id, new.text, new.translation, new.corrected_text);
END;
CREATE TRIGGER IF NOT EXISTS utt_au AFTER UPDATE ON utterances BEGIN
  INSERT INTO utterances_fts(utterances_fts, rowid, text, translation, corrected_text)
  VALUES ('delete', old.id, old.text, old.translation, old.corrected_text);
  INSERT INTO utterances_fts(rowid, text, translation, corrected_text)
  VALUES (new.id, new.text, new.translation, new.corrected_text);
END;
CREATE TRIGGER IF NOT EXISTS utt_ad AFTER DELETE ON utterances BEGIN
  INSERT INTO utterances_fts(utterances_fts, rowid, text, translation, corrected_text)
  VALUES ('delete', old.id, old.text, old.translation, old.corrected_text);
END;
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
  text, content='context_chunks', content_rowid='id', tokenize='trigram'
);
CREATE TRIGGER IF NOT EXISTS chk_ai AFTER INSERT ON context_chunks BEGIN
  INSERT INTO chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS chk_ad AFTER DELETE ON context_chunks BEGIN
  INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
"""


def carry_on_if_damaged(step):
    """Data that was damaged before the upgrade must not stop the app at a step it
    can do without. On sound data an error is an error, and so is a file that is
    not a database at all."""
    try:
        step()
    except sqlite3.DatabaseError as error:
        damage = getattr(error, "sqlite_errorname", "").startswith(("SQLITE_CORRUPT", "SQLITE_CONSTRAINT"))
        if not (damage and upgrade_backup.data_is_damaged()):
            raise
        log.warning("db: a step was skipped on damaged data: %s", describe(error))


def conn():
    global _conn
    with _lock:
        if _conn is None:
            try:
                _open()
            except Exception:
                # A half-prepared connection must not be used by the next caller.
                if _conn is not None:
                    _conn.close()
                    _conn = None
                raise
        return _conn


def _open():
    global _conn
    # Nothing below may change an earlier version's data without a copy.
    upgrade_backup.require()
    if upgrade_backup.unusable:
        # Damaged too far to work with. It is not opened, so it stays as it is.
        raise sqlite3.DatabaseError("database disk image is malformed")
    # Settings first: they tell an upgrade from a new installation by
    # whether a database already exists.
    config.load()
    path = DATA_DIR / "database.sqlite"
    _conn = sqlite3.connect(path, check_same_thread=False)
    _conn.row_factory = sqlite3.Row
    _conn.execute("PRAGMA journal_mode=WAL")
    # Deleted rows are overwritten, so erased text is not left readable in the file.
    _conn.execute("PRAGMA secure_delete=ON")
    _conn.execute("PRAGMA foreign_keys=ON")
    uv = int(_conn.execute("PRAGMA user_version").fetchone()[0])
    if uv > SCHEMA_VERSION:
        _conn.close(); _conn = None
        raise DBTooNew(f"database schema v{uv} is newer than this app supports (v{SCHEMA_VERSION}); please update Deban")
    had_tables = _conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0] > 0
    if uv < SCHEMA_VERSION and had_tables:
        _snapshot_before_migration(path, uv)
    _conn.executescript(SCHEMA)
    cols = [r[1] for r in _conn.execute("PRAGMA table_info(meeting_contexts)")]
    if cols and "name" not in cols:
        _conn.executescript("""
            CREATE TABLE meeting_contexts_new (
              meeting_id INTEGER NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
              context_id INTEGER NOT NULL, name TEXT DEFAULT '',
              PRIMARY KEY (meeting_id, context_id));
            INSERT INTO meeting_contexts_new
              SELECT mc.meeting_id, mc.context_id, COALESCE(c.name, '')
              FROM meeting_contexts mc LEFT JOIN contexts c ON c.id = mc.context_id;
            DROP TABLE meeting_contexts;
            ALTER TABLE meeting_contexts_new RENAME TO meeting_contexts;
        """)
    for mig in ("ALTER TABLE meeting_participants ADD COLUMN name TEXT DEFAULT ''",
                "ALTER TABLE meetings ADD COLUMN max_spk INTEGER DEFAULT 0",
                "ALTER TABLE meetings ADD COLUMN summary TEXT DEFAULT '[]'",
                "ALTER TABLE meetings ADD COLUMN todos TEXT DEFAULT '[]'",
                "ALTER TABLE meetings ADD COLUMN decisions TEXT DEFAULT '[]'",
                "ALTER TABLE interventions ADD COLUMN latency_ms INTEGER DEFAULT 0",
                "ALTER TABLE interventions ADD COLUMN reply_guide TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN reply_guide_src TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN question_src TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN why_src TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN context_src TEXT DEFAULT '[]'",
                "ALTER TABLE interventions ADD COLUMN stance TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN replies TEXT DEFAULT '{}'",
                "ALTER TABLE topics ADD COLUMN title_src TEXT DEFAULT ''",
                "ALTER TABLE meetings ADD COLUMN prev_meeting_id INTEGER",
                "ALTER TABLE interventions ADD COLUMN facts TEXT DEFAULT '[]'",
                "ALTER TABLE my_facts ADD COLUMN used_at REAL",
                "ALTER TABLE my_facts ADD COLUMN people TEXT",
                "ALTER TABLE near_misses ADD COLUMN reason TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN verdict TEXT",
                "ALTER TABLE near_misses ADD COLUMN detail TEXT DEFAULT ''",
                "ALTER TABLE meetings ADD COLUMN starred INTEGER DEFAULT 0",
                "ALTER TABLE meetings ADD COLUMN memo TEXT DEFAULT ''",
                "ALTER TABLE meetings ADD COLUMN translate_on INTEGER DEFAULT 1",
                "ALTER TABLE meeting_contexts ADD COLUMN priority INTEGER DEFAULT 1",
                "ALTER TABLE meetings ADD COLUMN series_id INTEGER",
                "ALTER TABLE meetings ADD COLUMN series_digest TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN sources TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN why TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN lane TEXT DEFAULT ''",
                "ALTER TABLE speakers ADD COLUMN note TEXT DEFAULT ''",
                "ALTER TABLE speakers ADD COLUMN grp TEXT DEFAULT ''",
                "ALTER TABLE interventions ADD COLUMN ask_native TEXT DEFAULT ''"):
        try:
            _conn.execute(mig)
        except Exception:
            pass
    for t in ("meetings", "speakers", "contexts"):
        try:
            _conn.execute(f"ALTER TABLE {t} ADD COLUMN uuid TEXT")
        except Exception:
            pass
        # Each on its own: a step that fails on damaged data rolls back the whole
        # transaction, which must not take another step's work with it.
        _conn.commit()
        carry_on_if_damaged(lambda: _conn.execute(
            f"UPDATE {t} SET uuid = lower(hex(randomblob(16))) WHERE uuid IS NULL OR uuid = ''"))
        _conn.commit()
        carry_on_if_damaged(lambda: _conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{t}_uuid ON {t}(uuid)"))
    # The meeting list counts lines per meeting. Without this it reads every
    # line once for every meeting, holding the database for minutes with a
    # few hundred of them.
    carry_on_if_damaged(lambda: _conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_utterances_meeting ON utterances(meeting_id)"))
    if uv < SCHEMA_VERSION:
        _conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        if had_tables:
            log.info("db: schema migrated v%s → v%s", uv, SCHEMA_VERSION)
    _conn.commit()
    if uv < SCHEMA_VERSION and had_tables:
        prune_upgrade_backups()  # only once the upgrade has succeeded


def classify_error(e):
    if isinstance(e, upgrade_backup.BackupFailed):
        return "backup_failed"
    if isinstance(e, DBTooNew):
        return "db_too_new"
    if isinstance(e, sqlite3.Error) or "database" in str(e).lower() or "sqlite" in str(e).lower():
        return "db_error"
    return "generic"


def _snapshot_before_migration(path, from_version):
    bdir = DATA_DIR / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    dest = bdir / f"pre-migrate-v{from_version}-{time.strftime('%Y%m%d-%H%M%S')}.sqlite"
    try:
        src = sqlite3.connect(path)
        try:
            dst = sqlite3.connect(dest)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        log.info("db: snapshot before migration → %s", dest.name)
    except Exception:
        log.exception("db: pre-migration snapshot failed")


def user_version():
    return int(conn().execute("PRAGMA user_version").fetchone()[0])


_tx_depth = 0


class transaction:
    def __enter__(self):
        global _tx_depth
        _lock.acquire()
        if _tx_depth == 0:
            conn().execute("BEGIN")
        _tx_depth += 1
        return self

    def __exit__(self, et, ev, tb):
        global _tx_depth
        _tx_depth -= 1
        try:
            if _tx_depth == 0:
                if et is None:
                    conn().commit()
                else:
                    conn().rollback()
        finally:
            _lock.release()
        return False


def execute(sql, params=()):
    with _lock:
        cur = conn().execute(sql, params)
        if _tx_depth == 0:
            conn().commit()
        return cur


def query(sql, params=()):
    with _lock:
        return [dict(r) for r in conn().execute(sql, params).fetchall()]


def query_one(sql, params=()):
    rows = query(sql, params)
    return rows[0] if rows else None


def insert(table, data: dict) -> int:
    if table in ("meetings", "speakers", "contexts") and not data.get("uuid"):
        import uuid as _uuid
        data = {**data, "uuid": _uuid.uuid4().hex}
    keys = ",".join(data)
    ph = ",".join("?" * len(data))
    cur = execute(f"INSERT INTO {table} ({keys}) VALUES ({ph})", tuple(data.values()))
    return cur.lastrowid


def now():
    return time.time()


def _checkpoint(c):
    """Move the write-ahead log into the database and empty it: it holds the
    pages as they were before a delete. False if a reader was in the way."""
    return c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0


def _rebuild_search(c):
    # The search indexes keep the terms of deleted rows until rebuilt.
    for table in ("utterances_fts", "chunks_fts"):
        c.execute(f"INSERT INTO {table}({table}) VALUES ('rebuild')")
    c.commit()


_log_holds_erased = False


def scrub_deleted():
    """After something has been erased for good."""
    global _log_holds_erased
    with _lock:
        c = conn()
        c.commit()
        _rebuild_search(c)
        _log_holds_erased = not _checkpoint(c)
        if _log_holds_erased:
            log.info("db: write-ahead log still in use; emptied at the next cleanup")


def finish_scrub():
    """Empty the log if a reader was in the way the last time."""
    global _log_holds_erased
    with _lock:
        if _log_holds_erased:
            _log_holds_erased = not _checkpoint(conn())


def compact():
    """Rewrite the whole database without the data deleted in the past. Returns
    False, leaving the database as it was, if that is not possible now."""
    with _lock:
        c = conn()
        c.commit()
        size = sum(p.stat().st_size for p in DATA_DIR.glob("database.sqlite*"))
        free = shutil.disk_usage(DATA_DIR).free
        if free < 2 * size:  # VACUUM writes a second copy before replacing the first
            log.warning("db: not enough free space to compact (%d bytes needed, %d free)", 2 * size, free)
            return False
        try:
            _rebuild_search(c)
            c.execute("VACUUM")
            return _checkpoint(c)
        except sqlite3.Error as error:
            c.rollback()
            log.warning("db: could not compact: %s", describe(error))
            return False


def fts_escape(q: str) -> str:
    import re as _re
    q = _re.sub(r"[\x00-\x1f]", " ", q or "")
    terms = [t.replace('"', "") for t in q.split() if len(t.strip()) >= 3]
    return " OR ".join(f'"{t}"' for t in terms) if terms else ""


def fts_search(fts_table, q, limit=50, context_ids=None):
    """Row ids matching q. `context_ids` confines a chunk search to those documents,
    before the limit applies."""
    expr = fts_escape(q)
    within, only = "", ()
    if context_ids is not None:
        only = tuple(context_ids)
        within = f"context_id IN ({','.join('?' * len(only)) or 'NULL'})"
    if expr:
        try:
            scope = f" AND rowid IN (SELECT id FROM context_chunks WHERE {within})" if within else ""
            rows = query(f"SELECT rowid FROM {fts_table} WHERE {fts_table} MATCH ?{scope} LIMIT ?", (expr, *only, limit))
        except sqlite3.OperationalError:
            rows = []
        if rows:
            return [r["rowid"] for r in rows]
    src_table = {"utterances_fts": "utterances", "chunks_fts": "context_chunks"}[fts_table]
    col = "text" if src_table == "context_chunks" else "text || ' ' || translation || ' ' || corrected_text"
    like = f"%{q.strip()}%"
    scope = f" AND {within}" if within else ""
    return [r["id"] for r in query(f"SELECT id FROM {src_table} WHERE ({col}) LIKE ?{scope} LIMIT ?", (like, *only, limit))]


def to_json(v):
    return json.dumps(v, ensure_ascii=False)


BACKUP_KEEP = 10
UPGRADE_KEEP = 2
_backup_lock = threading.RLock()


def _periodic_backups():
    return sorted((DATA_DIR / "backups").glob("db-*.sqlite"))


def _upgrade_backups():
    """Copies made before a database upgrade, oldest first."""
    # The name ends with the time it was made; the version before it does not sort.
    return sorted((DATA_DIR / "backups").glob("pre-migrate-*.sqlite"), key=lambda p: p.stem[-15:])


def _cleanup_marker():
    return DATA_DIR / "backup-cleanup-agreed"


def backup_summary():
    def size(paths):
        total = 0
        for p in paths:
            try:
                total += p.stat().st_size
            except OSError:
                pass
        return {"count": len(paths), "bytes": total}

    return {"periodic": size(_periodic_backups()), "upgrade": size(_upgrade_backups()),
            "earlier": {"count": len(upgrade_backup.kept()), "bytes": upgrade_backup.size(),
                        "damaged": upgrade_backup.has_as_is_copy()},
            "upgrade_keep": UPGRADE_KEEP, "cleanup_agreed": _cleanup_marker().exists()}


def _remove(paths):
    failed = 0
    for p in paths:
        try:
            p.unlink(missing_ok=True)
        except OSError:
            failed += 1
    return failed


def prune_upgrade_backups():
    """Keep the newest pre-upgrade copies. Nothing is removed until the user has agreed once."""
    with _backup_lock:
        if not _cleanup_marker().exists():
            return 0
        return _remove(_upgrade_backups()[:-UPGRADE_KEEP])


def agree_to_backup_cleanup():
    with _backup_lock:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        _cleanup_marker().write_text("1")
        return prune_upgrade_backups()


def delete_backups():
    """Every automatic copy, because the user asked. Returns how many could not be removed."""
    with _backup_lock:
        return _remove([*_periodic_backups(), *_upgrade_backups()]) + upgrade_backup.remove()


def backup(reason="periodic"):
    import datetime as _dt
    import time as _t
    bdir = DATA_DIR / "backups"
    bdir.mkdir(parents=True, exist_ok=True)
    dest = bdir / f"db-{_dt.datetime.now():%Y%m%d-%H%M}.sqlite"
    with _backup_lock:
        if dest.exists():
            return dest
        src = sqlite3.connect(DATA_DIR / "database.sqlite")
        try:
            dst = sqlite3.connect(dest)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        _remove(_periodic_backups()[:-BACKUP_KEEP])
    return dest
