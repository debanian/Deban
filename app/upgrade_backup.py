"""Before 1.0.3 changes data an earlier version wrote, it keeps a copy.

Nothing is written to the original files until a copy has been made and checked:
they are copied byte for byte into a working folder, and SQLite works on those. The result stays in backups/ until the user deletes it; neither of the
automatic clean-ups of that folder matches its name.
"""
import hashlib
import shutil
import sqlite3
import threading
import time

from . import config
from .logging_setup import describe

PREFIX = "before-1.0.3-"
SMALL_FILES = ("config.json", "glossary.txt", "profile.yaml")
MARGIN = 100 * 1024 * 1024
TABLES = {"meeting": "meetings", "context": "contexts", "speaker": "speakers"}


class BackupFailed(Exception):
    """reason: "space" (need is in bytes), "copy", "check", or "busy" while it is being made."""

    def __init__(self, reason, need=0, detail=""):
        super().__init__(f"could not keep a copy of the earlier data ({reason})")
        self.reason, self.need, self.detail = reason, need, detail


failure = None  # what stopped the last attempt, until one succeeds
made = None     # the copy this run made
waiting = False  # the start-up still has to make it; nobody else may, meanwhile
_attempting = threading.Lock()


def _read_only(path):
    """Opens a database file without writing anything, not even beside it."""
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)


def _changed_by_this_version(db):
    return "ask_native" in [row[1] for row in db.execute("PRAGMA table_info(interventions)")]


def _counts(db):
    names = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
    return {name: db.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0] for (name,) in names}


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.digest()


def _nothing_to_keep(database):
    if not database.exists() or not database.stat().st_size:
        return True
    try:
        db = _read_only(database)
        try:
            return _changed_by_this_version(db)
        finally:
            db.close()
    except sqlite3.Error:
        return False  # in doubt it counts as an earlier version's


def needed():
    return not _nothing_to_keep(config.DATA_DIR / "database.sqlite")


def wait():
    """A large database takes longer to copy than the desktop apps wait for the
    local service, so the start-up makes the copy once the service answers."""
    global waiting
    waiting = config.hold_defaults = True


def keep():
    """Returns the folder made, or None when there was nothing to keep."""
    database = config.DATA_DIR / "database.sqlite"
    if _nothing_to_keep(database):
        return None
    parts = [p for p in (database, database.with_name(database.name + "-wal")) if p.exists()]
    backups = config.DATA_DIR / "backups"
    work = backups / ".before-upgrade-work"
    try:
        shutil.rmtree(work, ignore_errors=True)
        backups.mkdir(parents=True, exist_ok=True)
        # A working copy and the finished one.
        need = 2 * sum(p.stat().st_size for p in parts) + MARGIN
        if shutil.disk_usage(backups).free < need:
            raise BackupFailed("space", need)
        out = work / "kept"
        out.mkdir(parents=True)
        for part in parts:
            shutil.copyfile(part, work / part.name)
            if _digest(work / part.name) != _digest(part):
                raise BackupFailed("copy")
        source = sqlite3.connect(work / database.name)
        try:
            if _changed_by_this_version(source):
                return None  # the change was still only in the write-ahead log
            counts = _counts(source)
            if not counts:
                return None
            version = source.execute("PRAGMA user_version").fetchone()[0]
            source.execute("VACUUM INTO ?", (str(out / database.name),))
        finally:
            source.close()
        copy = _read_only(out / database.name)
        try:
            if (copy.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                    or copy.execute("PRAGMA user_version").fetchone()[0] != version
                    or _counts(copy) != counts):
                raise BackupFailed("check")
        finally:
            copy.close()
        for name in SMALL_FILES:
            if (config.DATA_DIR / name).exists():
                shutil.copyfile(config.DATA_DIR / name, out / name)
        stamp = PREFIX + time.strftime("%Y%m%d-%H%M%S")
        folder, again = backups / stamp, 1
        while folder.exists():
            again += 1
            folder = backups / f"{stamp}-{again}"
        out.rename(folder)
        return folder
    except sqlite3.Error as error:
        raise BackupFailed("check", detail=describe(error)) from error
    except OSError as error:
        raise BackupFailed("copy", detail=describe(error)) from error
    finally:
        shutil.rmtree(work, ignore_errors=True)


def attempt():
    """True when the data may be changed. Until then no setting is written."""
    global failure, made, waiting
    with _attempting:
        try:
            # Asked again before the data has been changed: one copy is enough.
            if not (made and made.is_dir()):
                made = keep()
        except Exception as error:
            if not isinstance(error, BackupFailed):
                error = BackupFailed("copy", detail=describe(error))
            failure, config.hold_defaults, waiting = error, True, False
            return False
        failure, config.hold_defaults, waiting = None, False, False
        return True


def require():
    """For whoever is about to open the database."""
    if failure:
        raise failure
    if waiting:
        raise BackupFailed("busy")
    if not attempt():
        raise failure


def report(logger):
    if failure:
        logger.error("could not keep a copy before upgrading (%s) %s", failure.reason, failure.detail)
    elif made:
        logger.info("kept a copy of the earlier data before upgrading")


# ---------- afterwards ----------

def kept():
    return sorted(p for p in (config.DATA_DIR / "backups").glob(PREFIX + "*") if p.is_dir())


def size():
    total = 0
    for folder in kept():
        for path in folder.iterdir():
            try:
                total += path.stat().st_size
            except OSError:
                pass
    return total


def remove():
    """Because the user asked. Returns how many could not be removed."""
    shutil.rmtree(config.DATA_DIR / "backups" / ".before-upgrade-work", ignore_errors=True)
    failed = 0
    for folder in kept():
        shutil.rmtree(folder, ignore_errors=True)
        failed += folder.exists()
    return failed


def holds(items):
    """Whether a kept copy still has any of these (kind, id) pairs."""
    for folder in kept():
        try:
            db = _read_only(folder / "database.sqlite")
            try:
                for kind, ref in items:
                    if (db.execute(f"SELECT 1 FROM {TABLES[kind]} WHERE id=?", (ref,)).fetchone()
                            or db.execute("SELECT 1 FROM trash WHERE kind=? AND ref_id=?", (kind, ref)).fetchone()):
                        return True
            finally:
                db.close()
        except sqlite3.Error:
            return True  # a copy that cannot be read may well have it
    return False
