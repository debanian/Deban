"""The text files about the user that are kept outside the database.

Earlier versions wrote them in the system's encoding (cp932 on Japanese Windows,
for example). They are written as UTF-8 now, and read as UTF-8 first.
"""
import locale
import os
import threading

_writing = threading.Lock()


class Unreadable(Exception):
    """The file is there and cannot be read. It is to be left as it is."""


def read(path):
    """The text of the file, or None when there is none."""
    try:
        data = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as error:
        raise Unreadable(str(path)) from error
    if b"\x00" not in data:  # UTF-16 or a damaged file; some encodings would "read" it
        for encoding in ("utf-8-sig", locale.getencoding()):
            try:
                return data.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                pass
    raise Unreadable(str(path))


def write(path, text):
    """Replace the file in one step, so that an interrupted write leaves the old one."""
    temporary = path.with_name(path.name + ".tmp")  # one a killed process left is reused next time
    with _writing:
        try:
            with open(temporary, "w", encoding="utf-8") as handle:
                handle.write(text)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, path)
        except BaseException:
            try:
                temporary.unlink(missing_ok=True)  # it holds the user's names and terms
            except OSError:
                pass  # the write's own failure is the one to report
            raise
