"""Deleting the files of erased items, only ever inside the current data folder.

The database keeps full paths. After the data folder has been copied or moved
by hand those still point at the old place, so a file is looked for by its name
in this data folder and nothing outside it is touched. Files that could not be
deleted are remembered, by path only, until the user has seen to them.
"""
import json
import logging
import os
import pathlib
import tempfile
import threading

from . import config
from .logging_setup import describe

log = logging.getLogger("erased_files")
_lock = threading.RLock()

# Why a file is still there.
FAILED = "failed"        # in this data folder, but deleting it failed
ELSEWHERE = "elsewhere"  # outside this data folder, so left alone
MISSING = "missing"      # recorded in another place and found in neither


def name_of(stored):
    """The file name of a stored path, which may come from another system."""
    return pathlib.PureWindowsPath(stored).name


def _same_folder(a, b):
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.realpath(a) == os.path.realpath(b)


def remove(folder, stored, in_use):
    """Delete the file behind a stored path, if it is this data folder's to delete.

    folder is "audio" or "contexts"; in_use holds the names (casefolded) of files
    other items still need. Returns None when there is nothing to tell the user,
    otherwise what was left behind.
    """
    name = name_of(stored)
    if not name or name == ".." or name.casefold() in in_use:
        return None

    def left(reason, path):
        return {"folder": folder, "stored": stored, "path": str(path), "reason": reason}

    here = config.DATA_DIR / folder / name
    if os.path.lexists(here):
        # Links resolved: a linked file, or a linked folder, leads outside.
        inside = config.DATA_DIR.resolve() / folder
        if here.is_symlink() or here.resolve().parent != inside:
            return left(ELSEWHERE, here)
        try:
            here.unlink()
        except FileNotFoundError:
            return None
        except OSError as e:
            log.warning("an erased %s file could not be deleted (%s)", folder, describe(e))
            return left(FAILED, here)
        return None
    old = pathlib.Path(stored)
    if os.path.lexists(old):
        return None if _same_folder(old.parent, here.parent) else left(ELSEWHERE, old)
    if _same_folder(old.parent, here.parent):
        return None  # recorded here and already gone
    return left(MISSING, old)


def _store():
    return config.DATA_DIR / "undeleted-files.json"


def _read():
    try:
        return json.loads(_store().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:
        log.warning("the list of undeleted files cannot be read (%s)", describe(e))
        return []


def _write(entries):
    if not entries:
        _store().unlink(missing_ok=True)
        return
    with tempfile.NamedTemporaryFile(mode="w", dir=config.DATA_DIR, encoding="utf-8", delete=False) as handle:
        json.dump(entries, handle, ensure_ascii=False)
    os.replace(handle.name, _store())


def record(entries):
    if not entries:
        return
    with _lock:
        known = {e["path"]: e for e in _read()}
        known.update({e["path"]: e for e in entries})
        _write(list(known.values()))


def _gone(entry):
    """Someone has removed it since. A missing file has no place to check."""
    return entry["reason"] != MISSING and not os.path.lexists(entry["path"])


def listing():
    with _lock:
        entries = _read()
        current = [e for e in entries if not _gone(e)]
        if current != entries:
            _write(current)
        return current


def retry(in_use):
    with _lock:
        results = [remove(e["folder"], e["stored"], in_use) for e in listing()]
        _write([r for r in results if r])
        return _read()


def dismiss():
    with _lock:
        _write([])


def count():
    with _lock:
        return len(_read())
