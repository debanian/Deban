from .. import config
from . import textstore


def _path():
    return config.DATA_DIR / "glossary.txt"


def _read():
    return [l.strip() for l in (textstore.read(_path()) or "").splitlines() if l.strip()]


def load():
    try:
        return _read()
    except textstore.Unreadable:
        return []


def unreadable():
    """The path of the file when it is there and cannot be read, else None."""
    try:
        _read()
    except textstore.Unreadable:
        return str(_path())
    return None


def save(terms):
    _read()  # a file that cannot be read is not written over
    clean = []
    for t in terms:
        t = t.strip()[:40]
        if t and t not in clean:
            clean.append(t)
    textstore.write(_path(), "\n".join(clean))
    return clean
