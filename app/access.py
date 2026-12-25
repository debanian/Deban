"""Who may use the local service: only the window or browser this run let in.

Listening on 127.0.0.1 keeps other computers out, but not other programs or
other accounts on this one. So every request needs a token made at start-up,
which is never written to disk, put on a command line or logged. A window or
browser receives it by opening a link with a one-time code. Downloads, players
and previews cannot send a header and use a signed address for one resource.

There is no way to turn this off. A program running under your own account can
still read the data folder itself; this does not change that.
"""
import hashlib
import hmac
import json
import re
import secrets
import threading
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, unquote

from starlette.responses import PlainTextResponse

_token = secrets.token_urlsafe(32)   # 256 bits
_signing_key = secrets.token_bytes(32)
_codes = []
_lock = threading.Lock()
_instance = ""
_shell_key = ""

CODE_MIN = 32               # characters; a shorter launch code is refused
SIGNED_SECONDS = 12 * 3600  # a long meeting's recording stays playable

# Readable without the token: the interface's own files, the page that hands the
# token over in exchange for a code, and a health check that says nothing.
PUBLIC_PATHS = frozenset({"/", "/open", "/health", "/icon-mark.png"})
PUBLIC_PREFIXES = ("/assets/",)
# All the desktop app may read with its own key: what decides whether it asks
# before quitting, and in which language.
SHELL_PATH = "/api/shell/status"
# The only addresses that can be signed.
SIGNABLE = re.compile(r"/api/(audio/\d+|audio_seg/\d+|context/\d+/(view|download)|export|export/\d+\.(md|srt))")


def token() -> str:
    return _token


def _same(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8", "replace"), b.encode("utf-8", "replace"))


def add_code(code=None) -> str:
    """A code that can be exchanged for the token once. None makes a new one."""
    if code is None:
        code = secrets.token_urlsafe(32)
    if len(code) < CODE_MIN:
        raise ValueError("launch code too short")
    with _lock:
        _codes.append(code)
    return code


def set_instance(value: str) -> None:
    """The value a desktop shell expects back from the health check.

    It opens nothing. It only tells the shell that whatever answers on the port
    is the service it started, before it sends the launch code there.
    """
    global _instance
    if len(value) < CODE_MIN:
        raise ValueError("instance value too short")
    _instance = value


def instance() -> str:
    return _instance


def set_shell_key(value: str) -> None:
    """Unlike the instance value, which anyone can read from the health check, this
    one is known only to the desktop app, and opens one address for reading."""
    global _shell_key
    if len(value) < CODE_MIN:
        raise ValueError("shell key too short")
    _shell_key = value


def redeem(code: str) -> bool:
    with _lock:
        for known in _codes:
            if _same(known, code):
                _codes.remove(known)
                return True
    return False


def open_page(code: str) -> str:
    """Stores the token in this browser's storage for this origin and moves on.

    replace() takes the address with the code out of the history.
    """
    give = f"localStorage.setItem('deban_token', {json.dumps(_token)});" if redeem(code) else ""
    return ("<!doctype html><meta charset='utf-8'><meta name='referrer' content='no-referrer'>"
            f"<script>{give}location.replace('/')</script>")


def _signature(path, pairs, expires):
    message = f"{path}?{urlencode(sorted(pairs))}|{expires}".encode()
    return hmac.new(_signing_key, message, hashlib.sha256).hexdigest()


def sign(url: str):
    """The same address with a time-limited signature, or None if it may not have one."""
    parts = urlsplit(url)
    path = unquote(parts.path)
    if parts.scheme or parts.netloc or not SIGNABLE.fullmatch(path):
        return None
    pairs = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "t"]
    expires = int(time.time()) + SIGNED_SECONDS
    query = urlencode(pairs + [("t", f"{expires}.{_signature(path, pairs, expires)}")])
    return f"{parts.path}?{query}"


def _signed(path, query: str) -> bool:
    if not SIGNABLE.fullmatch(path):
        return False
    pairs = parse_qsl(query, keep_blank_values=True)
    given = [v for k, v in pairs if k == "t"]
    if len(given) != 1:
        return False
    expires, _, signature = given[0].partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return _same(signature, _signature(path, [p for p in pairs if p[0] != "t"], int(expires)))


class Gate:
    """Refuses a request before anything else in the program sees it."""

    def __init__(self, app, hosts):
        self.app = app
        self.hosts = hosts

    def refusal(self, scope):
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        host = headers.get("host", "")
        if host not in self.hosts:
            return 421, "misdirected"
        origin = headers.get("origin")
        if origin is not None and origin != f"http://{host}":
            return 403, "cross-origin request rejected"
        method = scope.get("method", "GET")
        reading = method in ("GET", "HEAD")
        if not reading and headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
            return 403, "cross-origin request rejected"
        path = scope["path"]
        if reading and (path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)):
            return None
        scheme, _, value = headers.get("authorization", "").partition(" ")
        if scheme == "Bearer" and _same(value, _token):
            return None
        if reading and path == SHELL_PATH and scheme == "Deban-Shell" and _shell_key and _same(value, _shell_key):
            return None
        if reading and _signed(path, scope.get("query_string", b"").decode("latin-1")):
            return None
        return 401, "not authorised"

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            return await self.app(scope, receive, send)
        refused = self.refusal(scope)
        if refused is None:
            return await self.app(scope, receive, send)
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        status, text = refused
        await PlainTextResponse(text, status_code=status)(scope, receive, send)
