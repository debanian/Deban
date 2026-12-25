"""The desktop app's side of this process: being told to quit, and waiting for an
earlier run to finish writing.

The app keeps a pipe open to this process (MC_PARENT_PIPE). A line on it means the
app is quitting; the pipe closing means the app is gone, however it went."""
import html
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import localization

# After this long the window says that another Deban has the data, not that a save is running.
PATIENCE_SEC = 30

PAGE = """<!doctype html><meta charset="utf-8"><title>Deban</title>
<body style="font:15px -apple-system,'Segoe UI',sans-serif;display:flex;align-items:center;justify-content:center;height:90vh;margin:0;padding:0 40px;color:#334;text-align:center">
<p id="m">%s…</p>
<script>
setInterval(() => fetch('/api/status', {cache: 'no-store'}).then((r) => r.json()).then((s) => {
  if (!s.waiting) location.reload(); else document.getElementById('m').textContent = s.message
}).catch(() => {}), 1000)
</script>"""


def from_app():
    return os.environ.get("MC_PARENT_PIPE") == "1"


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


def when_told_to_quit(then):
    def watch():
        try:
            _wait_for_line_or_close()
        finally:
            then()
    threading.Thread(target=watch, daemon=True, name="shell-pipe").start()


def acquire_when_free(instance, port):
    """The app was killed and its service is still writing the recording it held, or
    another copy has this data. The window says which until the lock is free; the
    lock itself is not bent."""
    if instance.acquire():
        return
    began = time.monotonic()

    def message():
        return localization.message("waiting_for_save" if time.monotonic() - began < PATIENCE_SEC else "data_in_use")

    class Waiting(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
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

    server = ThreadingHTTPServer(("127.0.0.1", port), Waiting)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        while not instance.acquire():
            time.sleep(0.3)
    finally:
        server.shutdown()
        server.server_close()
