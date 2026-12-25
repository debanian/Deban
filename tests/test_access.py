"""Only the window or browser this run let in may use the local service."""
import json
import os
import pathlib
import re
import socket
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

from test_data_layer import PY, ROOT, run, service_python

PRELUDE = """
import json, re
from fastapi.routing import APIRoute, APIWebSocketRoute
from fastapi.testclient import TestClient
from starlette.routing import Mount
from starlette.websockets import WebSocketDisconnect
from app import access, config, db
from app.server import app, pipeline
config.ensure_dirs()
BASE = "http://127.0.0.1:8765"
anyone = TestClient(app, base_url=BASE, raise_server_exceptions=False)
ours = TestClient(app, base_url=BASE, headers={"Authorization": "Bearer " + access.token()})

def status(client, method, path, **kwargs):
    return client.request(method, path, **kwargs).status_code
"""

# What may be read without the token. Adding to this is a decision, not a detail.
OPEN_TO_ALL = {"/", "/open", "/health", "/icon-mark.png", "/assets"}


class GateTests(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(PRELUDE + code, pathlib.Path(data_dir))

    def test_every_route_refuses_a_request_without_the_token(self):
        out = self.run_app("""
reached = []
pipeline.start_meeting = lambda *a, **k: reached.append("start")
pipeline.end_meeting = lambda *a, **k: reached.append("end")
open_routes, accepted, checked = set(), [], 0
for route in app.routes:
    path = re.sub(r"\\{[^}]+\\}", "1", route.path) or "/"
    methods = sorted(getattr(route, "methods", None) or {"GET", "POST", "PUT", "DELETE", "PATCH"})
    if isinstance(route, APIWebSocketRoute):
        continue
    for method in methods:
        url = path + "/x" if isinstance(route, Mount) else path
        for headers in ({}, {"Authorization": "Bearer " + "x" * 43}, {"Cookie": "deban_token=" + access.token()}):
            checked += 1
            if status(anyone, method, url, headers=headers, json={"consent": True}) != 401:
                if method in ("GET", "HEAD"):
                    open_routes.add(route.path or "/")
                else:
                    accepted.append([method, url])
print(json.dumps({"open": sorted(open_routes), "accepted": accepted, "reached": reached, "checked": checked,
                  "start": status(anyone, "POST", "/api/meeting/start", json={"consent": True}),
                  "docs": [status(anyone, "GET", p) for p in ("/docs", "/redoc", "/openapi.json", "/nothing")]}))
""")
        self.assertEqual(set(out["open"]) - OPEN_TO_ALL, set())
        self.assertEqual((out["accepted"], out["reached"]), ([], []))
        self.assertGreater(out["checked"], 200)
        self.assertEqual((out["start"], out["docs"]), (401, [401, 401, 401, 401]))

    def test_the_public_prefix_leads_nowhere_else(self):
        # Raw requests: a browser or test client would tidy these paths first.
        out = self.run_app("""
import asyncio
db.insert("meetings", {"title": "PRIVATE", "started_at": 1, "created_at": 1, "status": "done"})

async def get(path):
    sent = []
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http",
             "path": path, "raw_path": path.encode(), "query_string": b"", "root_path": "",
             "headers": [(b"host", b"127.0.0.1:8765")], "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8765)}
    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}
    async def send(message):
        sent.append(message)
    try:
        await app(scope, receive, send)
    except Exception:
        return [path, "error", False]
    body = b"".join(m.get("body", b"") for m in sent)
    return [path, sent[0]["status"], b"PRIVATE" in body]

paths = ["/assets/../api/history", "/assets/../../api/history", "/assets/%2e%2e/api/history", "/assets//../api/meeting/1",
         "/assets/..\\..\\api\\history", "//api/history", "/./api/history", "/open/../api/history", "/health/../api/history"]
print(json.dumps([asyncio.run(get(p)) for p in paths]))
""")
        for path, status, leaked in out:
            with self.subTest(path=path):
                self.assertNotEqual(status, 200)
                self.assertFalse(leaked)

    def test_nothing_is_done_before_an_upload_is_refused(self):
        out = self.run_app("""
status_code = status(anyone, "POST", "/api/context", files={"file": ("a.txt", b"budget")})
print(json.dumps({"status": status_code, "documents": db.query_one("SELECT COUNT(*) n FROM contexts")["n"]}))
""")
        self.assertEqual(out, {"status": 401, "documents": 0})

    def test_websockets_need_the_token_too(self):
        out = self.run_app("""
async def echo(websocket):
    await websocket.accept()
    await websocket.send_text("hello")
    await websocket.close()
app.router.add_websocket_route("/ws-test", echo)
try:
    with anyone.websocket_connect("/ws-test") as socket:
        refused = socket.receive_text()
except WebSocketDisconnect as error:
    refused = error.code
with ours.websocket_connect("ws://127.0.0.1:8765/ws-test", headers={"host": "127.0.0.1:8765"}) as socket:
    allowed = socket.receive_text()
print(json.dumps({"refused": refused, "allowed": allowed}))
""")
        self.assertEqual(out, {"refused": 1008, "allowed": "hello"})

    def test_host_and_origin_are_checked_even_with_the_token(self):
        out = self.run_app("""
print(json.dumps([
    status(ours, "GET", "/api/status"),
    status(ours, "GET", "/api/status", headers={"Host": "attacker.example"}),
    status(ours, "GET", "/api/status", headers={"Origin": "http://attacker.example"}),
    status(ours, "GET", "/api/status", headers={"Origin": "null"}),
    status(ours, "POST", "/api/meeting/end", headers={"Sec-Fetch-Site": "cross-site"}),
    status(ours, "GET", "/api/status", headers={"Origin": BASE}),
]))
""")
        self.assertEqual(out, [200, 421, 403, 403, 403, 200])

    def test_the_health_check_says_nothing(self):
        out = self.run_app("""
r = anyone.get("/health")
print(json.dumps([r.status_code, r.text, sorted(h for h in r.headers if h.startswith("x-"))]))
""")
        self.assertEqual(out, [204, "", []])

    def test_the_shells_key_reads_one_thing_only(self):
        out = self.run_app("""
key = "k" * 43
access.set_shell_key(key)
shell = {"Authorization": "Deban-Shell " + key}
answer = anyone.get("/api/shell/status", headers=shell)
print(json.dumps({"fields": sorted(answer.json()), "status": [
    answer.status_code,
    status(ours, "GET", "/api/shell/status"),
    status(anyone, "GET", "/api/shell/status"),
    status(anyone, "GET", "/api/shell/status", headers={"Authorization": "Deban-Shell " + "x" * 43}),
    status(anyone, "GET", "/api/shell/status", headers={"Authorization": "Bearer " + key}),
    status(anyone, "POST", "/api/shell/status", headers=shell),
    status(anyone, "GET", "/api/status", headers=shell),
    status(anyone, "GET", "/api/export/missing", headers=shell),
]}))
""")
        self.assertEqual(out["status"], [200, 200, 401, 401, 401, 401, 401, 401])
        self.assertEqual(out["fields"], ["archiving", "state", "ui_lang"])

    def test_a_launch_code_works_once(self):
        out = self.run_app("""
code = access.add_code()
pages = [anyone.get("/open", params={"code": c}) for c in ("", "x" * 43, code, code)]
print(json.dumps({"given": [access.token() in p.text for p in pages], "status": [p.status_code for p in pages],
                  "cache": pages[2].headers["cache-control"], "length": len(access.token())}))
""")
        self.assertEqual(out["given"], [False, False, True, False])
        self.assertEqual(out["status"], [200] * 4)
        self.assertEqual(out["cache"], "no-store")
        self.assertGreaterEqual(out["length"], 43)  # 256 bits, URL-safe

    def test_signed_addresses_open_one_thing_for_a_while(self):
        out = self.run_app("""
(config.DATA_DIR / "audio" / "a.wav").write_bytes(b"RIFF")
(config.DATA_DIR / "audio" / "b.wav").write_bytes(b"RIFF")
for name in ("a", "b"):
    db.insert("meetings", {"started_at": 1, "created_at": 1, "status": "done",
                           "audio_path": str(config.DATA_DIR / "audio" / (name + ".wav"))})
def signed(url):
    return ours.post("/api/signed-url", json={"url": url}).json().get("url")
audio = signed("/api/audio/1")
export = signed("/api/export?voiceprints=0&filename=x.deban")
real = access.time.time
late = None
try:
    access.time.time = lambda: real() + access.SIGNED_SECONDS + 5
    late = status(anyone, "GET", audio)
finally:
    access.time.time = real
print(json.dumps({
    "works": status(anyone, "GET", audio), "other_recording": status(anyone, "GET", audio.replace("/audio/1", "/audio/2")),
    "other_method": status(anyone, "DELETE", audio), "late": late,
    "export": status(anyone, "GET", export),
    "export_changed": status(anyone, "GET", export.replace("voiceprints=0", "voiceprints=1")),
    "refused": [ours.post("/api/signed-url", json={"url": u}).status_code
                for u in ("/api/meeting/1", "/api/history", "/api/audio/1/../../history",
                          "http://attacker.example/api/audio/1", "//attacker.example/api/audio/1")],
    "unsigned_request_to_sign": status(anyone, "POST", "/api/signed-url", json={"url": "/api/audio/1"}),
}))
""")
        self.assertEqual((out["works"], out["export"]), (200, 200))
        self.assertEqual([out[k] for k in ("other_recording", "other_method", "late", "export_changed",
                                           "unsigned_request_to_sign")], [401] * 5)
        self.assertEqual(out["refused"], [400] * 5)


# The real start-up, with model downloads switched off.
START = "import app.models as m\ndef no(*a, **k): raise IOError('offline')\nm.ensure = no\nimport main\nmain.main()"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def fetch(url, token=None):
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request, timeout=5) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, ""


def token_in(page):
    found = re.search(r"setItem\('deban_token', \"([^\"]+)\"\)", page)
    return found.group(1) if found else None


class StartTests(unittest.TestCase):
    def folder(self):
        """A temporary folder removed last, after the process is gone and its output
        closed: Windows cannot delete a file that is open."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        return pathlib.Path(folder.name)

    def start(self, data, port, **env):
        out = open(data.parent / "output.txt", "w+", encoding="utf-8")
        self.addCleanup(out.close)
        python, env = service_python({**os.environ, "MC_DATA_DIR": str(data), "MC_PORT": str(port), **env})
        process = subprocess.Popen(
            [python, "-c", START], cwd=ROOT, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT, text=True,
            env=env)
        self.addCleanup(self.stop, process)
        return process, out

    def stop(self, process):
        if process.poll() is None:
            process.terminate()
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        if process.stdin and not process.stdin.closed:
            process.stdin.close()

    def wait(self, process, port, out):
        for _ in range(300):
            if process.poll() is not None:
                out.seek(0)
                self.fail(f"start-up failed: {out.read()[-2000:]}")
            try:
                if fetch(f"http://127.0.0.1:{port}/health")[0] == 204:
                    return
            except OSError:
                pass
            time.sleep(0.1)
        self.fail("the service did not start")

    def files_containing(self, folder, secrets):
        return sorted(str(p.relative_to(folder)) for p in folder.rglob("*")
                      if p.is_file() and any(s.encode() in p.read_bytes() for s in secrets))

    def test_the_desktop_shells_code_opens_the_window_and_nothing_is_written_down(self):
        d = self.folder()
        data, port = d / "data", free_port()
        code = "desktop-launch-code-" + os.urandom(16).hex()
        process, out = self.start(data, port, MC_OPEN_CODE_STDIN="1")
        instance = os.urandom(32).hex()
        process.stdin.write(code + "\n" + instance + "\n" + os.urandom(32).hex() + "\n")
        process.stdin.flush()
        self.wait(process, port, out)
        base = f"http://127.0.0.1:{port}"
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(base + "/health", timeout=5) as r:
            self.assertEqual(r.headers["X-Deban-Instance"], instance)
        self.assertEqual(fetch(f"{base}/api/history")[0], 401)
        token = token_in(fetch(f"{base}/open?code={code}")[1])
        self.assertEqual(fetch(f"{base}/api/history", token)[0], 200)
        self.assertIsNone(token_in(fetch(f"{base}/open?code={code}")[1]))
        if sys.platform != "win32":
            seen = subprocess.run(["ps", "eww", "-p", str(process.pid)], capture_output=True, text=True).stdout
            self.assertNotIn(code, seen)
            self.assertNotIn(token, seen)
        self.stop(process)
        self.assertEqual(self.files_containing(d, [token, code]), [])

    def test_without_a_terminal_the_link_goes_to_a_private_file(self):
        d = self.folder()
        data, port = d / "data", free_port()
        process, out = self.start(data, port)
        self.wait(process, port, out)
        link_file = data / "open-link.txt"
        for _ in range(100):  # written just after the port starts listening
            if link_file.exists() and link_file.read_text(encoding="utf-8").endswith("\n"):
                break
            time.sleep(0.05)
        link = link_file.read_text(encoding="utf-8").strip()
        self.assertTrue(link.startswith(f"http://127.0.0.1:{port}/open?code="))
        if sys.platform != "win32":
            self.assertEqual(stat.S_IMODE(link_file.stat().st_mode), 0o600)
        token = token_in(fetch(link)[1])
        self.assertEqual(fetch(f"http://127.0.0.1:{port}/api/history", token)[0], 200)
        code = link.rsplit("=", 1)[1]
        out.seek(0)
        printed = out.read()
        self.assertNotIn(code, printed)
        self.assertNotIn(token, printed)
        self.stop(process)
        if sys.platform != "win32":  # Windows ends the process without letting it tidy up
            self.assertFalse(link_file.exists())
            self.assertEqual(self.files_containing(d, [token, code]), [])

    def test_an_empty_launch_code_stops_the_start(self):
        d = self.folder()
        process, out = self.start(d / "data", free_port(), MC_OPEN_CODE_STDIN="1")
        process.stdin.close()
        self.assertNotEqual(process.wait(timeout=60), 0)


if __name__ == "__main__":
    unittest.main()
