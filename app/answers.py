"""Reading a model's answer, in which any field may be missing or of any type.

Nothing here raises. What cannot be used is left out, and the log says which
field it was and what type it had, never what it said.
"""
import logging
import math

log = logging.getLogger("answers")


def left_out(field, value):
    if value is not None:  # a missing field has nothing to leave out
        log.info("AI answer: %s of type %s left out", field, type(value).__name__)


def strings(data, field):
    """The strings of a list, or the one string given; an object counts by its "text"."""
    value = data.get(field)
    if isinstance(value, str) or isinstance(value, dict) and isinstance(value.get("text"), str):
        value = [value]
    if not isinstance(value, list):
        left_out(field, value)
        return []
    out = []
    for item in value:
        read = item.get("text") if isinstance(item, dict) else item
        if not isinstance(read, str):
            left_out(field + "[]", item)
        elif read.strip():
            out.append(read.strip())
    return out


def text(data, field):
    """A string field; a list of points is joined, anything else counts as nothing."""
    value = data.get(field)
    return value if isinstance(value, str) else " ".join(strings(data, field))


def mapping(value, field):
    if isinstance(value, dict):
        return value
    left_out(field, value)
    return {}


def listed(data, field):
    value = data.get(field)
    if isinstance(value, list):
        return value
    left_out(field, value)
    return []


def entries(data, field):
    """A list of entries; a lone sentence or object is a list of one."""
    value = data.get(field)
    return [value] if isinstance(value, (str, dict)) else listed(data, field)


def entry(value, field):
    """One entry as an object. A bare sentence is an entry with only its text,
    marked "bare": nothing says where it came from."""
    if isinstance(value, (str, list)):
        return {"text": value, "bare": True}
    return mapping(value, field)


def number(data, field):
    """A finite number, or None when the model gave none that can be read."""
    value = data.get(field)
    try:
        read = float(value)
    except (TypeError, ValueError, OverflowError):
        read = math.nan
    if math.isfinite(read) and not isinstance(value, bool):
        return read
    left_out(field, value)
    return None
