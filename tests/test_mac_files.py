"""Saving and choosing files in the Mac app: native/mac/Files.swift in a real web view.

Builds tests/mac/main.swift, so it runs on macOS with the Swift compiler only. No
panel is shown: the check answers the two questions the app puts to the user.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote

ROOT = pathlib.Path(__file__).resolve().parents[1]
NOTES = "会議 notes.md"

PAGE = """<!doctype html><meta charset="utf-8">
<a id="marked" href="/notes" download>marked</a>
<a id="plain" href="/subtitles">plain</a>
<a id="changed" href="/notes-changed" download>changed</a>
<a id="broken" href="/broken" download>broken</a>
<a id="missing" href="/missing" download>missing</a>
<a id="folder" href="/folder" download>folder</a>
<iframe id="frame" src="/inline"></iframe>
<input id="chooser" type="file" onchange="this.files[0].text().then((t) => { window.chosen = this.files[0].name + ': ' + t })">
"""


def attachment(name):
    return {"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"}


ROUTES = {
    "/": (200, "text/html; charset=utf-8", PAGE.encode(), {}),
    "/notes": (200, "text/markdown; charset=utf-8", b"first\n", attachment(NOTES)),
    "/notes-changed": (200, "text/markdown; charset=utf-8", b"second\n", attachment(NOTES)),
    "/zip": (200, "application/zip", b"archive", attachment("all.deban")),
    "/subtitles": (200, "text/plain; charset=utf-8", b"subtitles", attachment("plain.srt")),
    # The type has to fit the name, or WebKit suggests another and the older file is not at stake.
    "/broken": (200, "text/markdown; charset=utf-8", b"half", attachment(NOTES)),
    "/missing": (404, "text/plain", b"not found", {}),
    # With an extension: WebKit on macOS 15 adds one to a name without, and would miss the folder.
    "/folder": (200, "text/plain; charset=utf-8", b"a file", attachment("予算.txt")),
    "/inline": (200, "text/html; charset=utf-8", b"<body>shown, not saved</body>", {"Content-Disposition": "inline"}),
}


class Server(BaseHTTPRequestHandler):
    def do_GET(self):
        status, kind, body, headers = ROUTES.get(self.path, (404, "text/plain", b"", {}))
        self.send_response(status)
        self.send_header("Content-Type", kind)
        # The broken route promises more than it sends, then the connection closes.
        self.send_header("Content-Length", str(len(body) + (1000 if self.path == "/broken" else 0)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "needs macOS and Swift")
class MacFileTests(unittest.TestCase):
    def test_downloads_are_saved_where_chosen_and_the_file_chooser_opens(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with tempfile.TemporaryDirectory() as temporary:
            work = pathlib.Path(temporary)
            (work / "out").mkdir()
            (work / "home").mkdir()
            (work / "upload.txt").write_text("to upload", encoding="utf-8")
            build = subprocess.run(["swiftc", str(ROOT / "native/mac/Files.swift"), str(ROOT / "tests/mac/main.swift"),
                                    "-o", str(work / "check")], capture_output=True, text=True, timeout=600)
            self.assertEqual(build.returncode, 0, build.stderr[-3000:])
            run = subprocess.run([str(work / "check"), f"http://127.0.0.1:{server.server_port}/",
                                  str(work / "out"), str(work / "upload.txt")], capture_output=True, text=True,
                                 timeout=180, env={**os.environ, "CFFIXED_USER_HOME": str(work / "home")})
            self.assertEqual(run.returncode, 0, run.stdout[-2000:] + run.stderr[-2000:])
            out = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertEqual(out["marked"], "first\n")
        self.assertEqual(out["scripted"], "archive")
        self.assertEqual(out["unmarked"], "subtitles")
        self.assertEqual(out["replaced"], "second\n")
        self.assertEqual(out["after cancel"], "second\n")
        self.assertEqual(out["after a broken download"], "second\n")  # the older file survives
        # The last two are the cancelled download and the broken one, both over the same file.
        self.assertEqual(out["asked"][:6], [NOTES, "all.deban", "plain.srt", NOTES, NOTES, NOTES])
        self.assertEqual(out["folder"], "keep me")  # a folder is never replaced by a file
        self.assertEqual(out["files"], sorted(["all.deban", "plain.srt", "予算.txt", NOTES]))
        broken, missing, folder, *translated = out["reports"]
        self.assertEqual(broken[1], f"{NOTES}\n{missing[1]}")  # both could not be fetched; no name for an error page
        self.assertNotEqual(folder[1].split("\n")[-1], missing[1])
        self.assertTrue(folder[1].startswith("予算.txt\n"))
        self.assertEqual([title for title, _ in translated],
                         ["The file was not saved", "ファイルは保存されませんでした", "文件没有保存", "檔案沒有儲存"])
        for _, detail in translated:
            self.assertNotIn("404", detail)
        self.assertEqual(len({detail for _, detail in translated}), 4)
        self.assertEqual(out["tags"], ["ja", "zh", "zh-Hant", "zh-Hant", "en", "en"])
        self.assertEqual(out["chosen"], "upload.txt: to upload")
        self.assertEqual(out["shown in a frame"], "shown, not saved")
        self.assertTrue(out["still on the page"])


class MacShellWiringTests(unittest.TestCase):
    """The checks above are about Files.swift; this is that the app uses it and builds it."""

    def test_the_app_hands_files_to_it(self):
        shell = (ROOT / "native/mac/main.swift").read_text(encoding="utf-8")
        for line in ("webview.uiDelegate = files", "FilePanels.policy(for: navigationAction)",
                     "FilePanels.policy(for: navigationResponse)"):
            self.assertIn(line, shell)
        self.assertEqual(shell.count("download.delegate = files"), 2)
        self.assertIn("native/mac/Files.swift", (ROOT / "scripts/build-macos.sh").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
