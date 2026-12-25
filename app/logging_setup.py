"""The log holds ids, lengths, counts and timings: never meeting text, speaker
names or anything a model returned.

Deban's own log calls are written that way. The formatter covers what they do
not control: exception messages, which often quote the data that caused them,
and messages from other libraries.
"""
import logging
import logging.handlers
import os
import pathlib
import re
import sys
import threading
import traceback

from .config import DATA_DIR

# Loggers whose messages Deban writes itself.
OWN_LOGGERS = {"answers", "asr", "audio", "consent", "context", "db", "engine", "exporter", "llm", "main", "memory",
               "models", "native", "pipeline", "recorder", "server", "speakers", "trash", "vad"}


def describe(error):
    """What can be said about an exception without quoting it."""
    name = type(error).__name__
    if name == "LLMUnavailable":
        return f"{name}({error})"  # one of a fixed set of codes such as http_429
    if isinstance(error, OSError) and error.errno is not None:
        return f"{name}(errno={error.errno})"
    code = getattr(error, "sqlite_errorname", None) or getattr(error, "code", None)
    if isinstance(code, int) or (isinstance(code, str) and re.fullmatch(r"[A-Z0-9_]{1,60}", code)):
        return f"{name}({code})"
    return name


def _where(filename):
    return "/".join(pathlib.PurePath(filename).parts[-2:])


def safe_traceback(error):
    """Types and code locations of an exception chain, without messages or paths."""
    lines, seen = [], set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        lines.append(describe(error))
        lines += [f"  at {_where(f.filename)}:{f.lineno} in {f.name}" for f in traceback.extract_tb(error.__traceback__)]
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
        if error is not None:
            lines.append("caused by:")
    return "\n".join(lines)


class ContentFreeFormatter(logging.Formatter):
    def format(self, record):
        record = logging.makeLogRecord(record.__dict__)  # other handlers keep theirs
        if record.name.split(".")[0] not in OWN_LOGGERS:
            # A library's template is fixed text; its arguments and ready-made
            # messages may quote anything.
            record.msg = str(record.msg) if record.args else f"message withheld ({len(str(record.msg))} characters)"
            record.args = None
        record.exc_text = record.stack_info = None
        return super().format(record)

    def formatException(self, exc_info):
        return safe_traceback(exc_info[1])


def _log_uncaught():
    """Uncaught exceptions would otherwise print their message to stderr."""
    log = logging.getLogger("main")

    def report(where, error):
        log.critical("uncaught exception in %s", where, exc_info=(type(error), error, error.__traceback__))

    sys.excepthook = lambda kind, error, tb: report("main thread", error.with_traceback(tb))
    threading.excepthook = lambda args: args.exc_value is not None and report(
        "a background thread", args.exc_value.with_traceback(args.exc_traceback))
    sys.unraisablehook = lambda args: args.exc_value is not None and report("cleanup", args.exc_value)


def _backend_log_dirs():
    """Where the Windows desktop shell keeps, and used to keep, the output of this process."""
    if os.environ.get("MC_LAUNCHER") != "windows-tauri":
        return []
    base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
    if not base:
        return []
    base = pathlib.Path(base)
    dirs = [base / "Deban-Desktop" / "logs"]
    # Earlier builds wrote into Deban. Leave it alone when the Deban released
    # before November 2026 lives there too: those are its files.
    other = base / "Deban"
    if not (other / "account.json").exists() and not (other / "accounts").exists():
        dirs.append(other / "logs")
    return dirs


def remove_old_logs():
    """Once, on the first start of 1.0.3: earlier logs quote meetings."""
    marker = DATA_DIR / "logs-cleared"
    if marker.exists():
        return
    # This process may be writing one already (the copy of earlier data is made
    # after logging starts): let go of it; it is opened again at the next line.
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.FileHandler):
            handler.close()
    try:
        for path in DATA_DIR.glob("app.log*"):
            path.unlink(missing_ok=True)
        for shell in _backend_log_dirs():
            # The shell holds this file open for appending: empty it, don't delete it.
            for path in shell.glob("backend.log*"):
                with open(path, "w", encoding="utf-8"):
                    pass
        marker.write_text("1.0.3", encoding="utf-8")
    except OSError:
        # No marker, so the next start tries again.
        print("Deban could not remove an old log file", file=sys.stderr)


def setup():
    root = logging.getLogger()
    if root.handlers:
        return logging.getLogger("main")
    root.setLevel(logging.INFO)
    fmt = ContentFreeFormatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(DATA_DIR / "app.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)
    logging.getLogger("uvicorn.access").disabled = True
    for noisy in ("httpx", "httpcore"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    logging.captureWarnings(True)
    _log_uncaught()
    return logging.getLogger("main")
