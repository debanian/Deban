"""Reading a model's answer, in which any field may be missing or of any type.

Nothing here raises. What cannot be used is left out, and the log says which
field it was and what type it had, never what it said.
"""
import logging
import math

log = logging.getLogger("answers")


def _left_out(field, value):
    if value is not None:  # a missing field has nothing to leave out
        log.info("AI answer: %s of type %s left out", field, type(value).__name__)


def strings(data, field):
    """The strings of a list, or the one string given."""
    value = data.get(field)
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        _left_out(field, value)
        return []
    for item in value:
        if not isinstance(item, str):
            _left_out(field + "[]", item)
    return [item.strip() for item in value if isinstance(item, str) and item.strip()]


def text(data, field):
    """A string field; a list of points is joined, anything else counts as nothing."""
    value = data.get(field)
    return value if isinstance(value, str) else " ".join(strings(data, field))


def mapping(value, field):
    if isinstance(value, dict):
        return value
    _left_out(field, value)
    return {}


def listed(data, field):
    value = data.get(field)
    if isinstance(value, list):
        return value
    _left_out(field, value)
    return []


def number(data, field):
    """A finite number, or None when the model gave none that can be read."""
    value = data.get(field)
    try:
        read = float(value)
    except (TypeError, ValueError, OverflowError):
        read = math.nan
    if math.isfinite(read) and not isinstance(value, bool):
        return read
    _left_out(field, value)
    return None
