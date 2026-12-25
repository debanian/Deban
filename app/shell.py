"""The desktop app's side of this process: being told to quit, and waiting for an
earlier run to finish writing.

The app keeps a pipe open to this process (MC_PARENT_PIPE). A line on it means the
app is quitting; the pipe closing means the app is gone, however it went."""
import html
import json
import os
import socketserver
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import access, config, localization

# After this long the window also says to quit another Deban, in case one has the data.
PATIENCE_SEC = 30

PAGE = """<!doctype html><meta charset="utf-8"><title>Deban</title>
<body style="font:15px -apple-system,'Segoe UI',sans-serif;display:flex;align-items:center;justify-content:center;height:90vh;margin:0;padding:0 40px;color:#334;text-align:center">
<p id="m">%s</p>
<script>
// The service that takes over refuses this question (no token here), so any answer
// that is not "still waiting" means: load the same address again.
setInterval(() => fetch('/api/status', {cache: 'no-store'}).then((r) => r.ok ? r.json() : {}).then((s) => {
  if (!s.waiting) location.reload(); else document.getElementById('m').textContent = s.message
}).catch(() => {}), 1000)
</script>"""


def from_app():
    return os.environ.get("MC_PARENT_PIPE") == "1"


def read_line():
    """One line the app sent. Read from the pipe itself, a byte at a time: what
    follows may be the word to quit, and a buffered reader would swallow it."""
    line = bytearray()
    while True:
        byte = os.read(0, 1)
        if not byte or byte == b"\n":
            return line.decode("ascii", "replace").strip()
        line += byte


def _wait_for_line_or_close():
    if sys.platform == "win32":
        # A thread blocked reading the pipe can stall the loading of DLLs, so look instead.
        import ctypes
        import msvcrt
        from ctypes import wintypes
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(0))
        waiting = wintypes.DWORD()
        while ctypes.windll.kernel32.PeekNamedPipe(handle, None, 0, None, ctypes.byref(waiting), None) and not waiting.value:
            time.sleep(0.2)
    else:
        os.read(0, 16)  # not sys.stdin: a thread inside its lock can abort the exit


def _language():
    # Not config.load(): that can write, and nothing here holds the data yet.
    try:
        chosen = json.loads((config.DATA_DIR / "config.json").read_bytes()).get("ui_lang")
    except (OSError, ValueError, AttributeError):
        chosen = None
    return chosen or config._system_lang() or "en"


def when_told_to_quit(then):
    def watch():
        try:
            _wait_for_line_or_close()
        finally:
            then()
    threading.Thread(target=watch, daemon=True, name="shell-pipe").start()


class _WaitingServer(ThreadingHTTPServer):
    """HTTPServer looks the address it bound up by name before it listens. On some
    Macs that takes half a minute, and until then the app cannot show that it is
    waiting. Nothing here needs the name."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def acquire_when_free(instance):
    """The app was killed and its service is still writing the recording it held, or
    another copy has this data. The window says which until the lock is free; the
    lock itself is not bent."""
    if instance.acquire():
        return
    port = int(os.environ.get("MC_PORT") or config.DEFAULTS["port"])
    began = time.monotonic()

    def message():
        key = "waiting_for_save" if time.monotonic() - began < PATIENCE_SEC else "data_in_use"
        return localization.message(key, _language())

    class Waiting(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == "/health":
                # The app's start-up check, answered as the service itself would.
                self.send_response(204)
                if access.instance():
                    self.send_header("X-Deban-Instance", access.instance())
                self.end_headers()
                return
            if self.path.startswith("/api/status"):
                body, kind = json.dumps({"waiting": True, "message": message()}), "application/json"
            else:
                body, kind = PAGE % html.escape(message()), "text/html"
            body = body.encode()
            self.send_response(200)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

    server = _WaitingServer(("127.0.0.1", port), Waiting)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        while not instance.acquire():
            time.sleep(0.3)
    finally:
        server.shutdown()
        server.server_close()
