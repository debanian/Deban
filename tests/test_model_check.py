import contextlib
import functools
import hashlib
import io
import json
import os
import pathlib
import sys
import tempfile
import threading
import types
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import model_check  # noqa: E402

# Importing app.config picks the data directory; keep it away from a real one.
with mock.patch.dict(os.environ, {"MC_DATA_DIR": str(pathlib.Path(tempfile.gettempdir()) / "model-check-tests")}):
    from app import models  # noqa: E402

BODY = b"model bytes" * 100
REPO = "org/model"
KEY = f"{REPO}@rev"


class FakeServer(unittest.TestCase):
    """A local server whose path picks how it answers."""

    def setUp(self):
        self.requests = []
        self.posts = []
        self.issues = []
        self.release = release = threading.Event()
        test = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def reply(self, status, body=b"", headers=()):
                self.send_response(status)
                for name, value in headers:
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = self.path.split("?")[0]
                test.requests.append((path, self.headers.get("Range")))
                if path.startswith("/repos/"):
                    return self.reply(200, json.dumps(test.issues).encode())
                if path == "/missing":
                    return self.reply(404)
                if path == "/slow":
                    release.wait(10)
                    return
                if path == "/redirect":
                    return self.reply(307, headers=[("Location", "/ok")])
                if path == "/flaky" and [p for p, _ in test.requests].count(path) == 1:
                    return self.reply(503)
                if self.headers.get("Range") == "bytes=0-0" and path != "/norange":
                    return self.reply(206, BODY[:1], [("Content-Range", f"bytes 0-0/{len(BODY)}")])
                return self.reply(200, BODY)

            def do_POST(self):
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                test.posts.append((self.path, self.headers["Authorization"], payload))
                self.reply(201, json.dumps({"number": 7}).encode())

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.base = f"http://127.0.0.1:{self.server.server_port}"
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(release.set)
        self.patch(mock.patch.dict(os.environ, {"no_proxy": "127.0.0.1"}))
        quiet = contextlib.redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)

    def patch(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)


class UrlTests(FakeServer):
    def check(self, path, size=len(BODY), **kwargs):
        fake = types.SimpleNamespace(FILES={REPO: ("w.bin",)}, REVISIONS={REPO: "rev"},
                                     file_url=lambda repo, name: self.base + path)
        options = {"timeout": 0.5, "attempts": 2, "retry_delay": 0, **kwargs}
        return model_check.check_urls(fake, {KEY: {"w.bin": size}}, **options)

    def test_normal_file_passes_and_only_one_byte_is_asked_for(self):
        self.assertEqual(self.check("/ok"), [])
        self.assertEqual(self.requests, [("/ok", "bytes=0-0")])

    def test_redirect_is_followed_with_the_range(self):
        self.assertEqual(self.check("/redirect"), [])
        self.assertEqual(self.requests, [("/redirect", "bytes=0-0"), ("/ok", "bytes=0-0")])

    def test_server_that_ignores_range_is_judged_by_content_length(self):
        self.assertEqual(self.check("/norange"), [])

    def test_missing_file_fails_without_retrying(self):
        [problem] = self.check("/missing")
        self.assertIn("404", problem)
        self.assertIn(self.base + "/missing", problem)
        self.assertEqual(len(self.requests), 1)

    def test_size_mismatch_fails(self):
        [problem] = self.check("/ok", size=len(BODY) + 1)
        self.assertIn(f"size is {len(BODY)} bytes, expected {len(BODY) + 1}", problem)

    def test_timeout_fails_after_every_attempt(self):
        [problem] = self.check("/slow")
        self.assertIn("attempt 2 of 2", problem)
        self.assertIn("timed out", problem)

    def test_passing_server_error_is_retried(self):
        self.assertEqual(self.check("/flaky"), [])
        self.assertEqual(len(self.requests), 2)

    def test_command_exits_nonzero_and_writes_the_report(self):
        fake = types.SimpleNamespace(FILES={REPO: ("w.bin",)}, REVISIONS={REPO: "rev"},
                                     file_url=lambda repo, name: self.base + "/missing")
        self.patch(mock.patch.object(model_check, "load_models", lambda data_dir: fake))
        self.patch(mock.patch.object(model_check, "load_sizes", lambda: {KEY: {"w.bin": 1}}))
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stderr(io.StringIO()):
            report = pathlib.Path(directory) / "report.txt"
            self.assertEqual(model_check.main(["urls", "--report", str(report)]), 1)
            self.assertIn("org/model/w.bin: HTTP Error 404", report.read_text(encoding="utf-8"))


class DownloadTests(FakeServer):
    """verify_downloads() runs the program's real download code against the fake server."""

    def verify(self, path, size=len(BODY), digest=hashlib.sha256(BODY).hexdigest()):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.patch(mock.patch.object(models.config, "DATA_DIR", pathlib.Path(directory.name)))
        self.patch(mock.patch.multiple(models, SHA256={REPO: {"w.bin": digest}}, FILES={REPO: ("w.bin",)},
                                       REVISIONS={REPO: "rev"}, file_url=lambda repo, name: self.base + path))
        # models._fetch has a fixed 30 s timeout; shorten it for the test.
        self.patch(mock.patch.object(urllib.request, "urlopen",
                                     functools.partial(self.urlopen_with_short_timeout, urllib.request.urlopen)))
        return model_check.verify_downloads(models, {KEY: {"w.bin": size}})

    @staticmethod
    def urlopen_with_short_timeout(urlopen, request, timeout=None):
        return urlopen(request, timeout=0.5)

    def test_normal_download_passes(self):
        self.assertEqual(self.verify("/ok"), [])

    def test_missing_file_fails(self):
        [problem] = self.verify("/missing")
        self.assertIn("404", problem)

    def test_size_mismatch_fails(self):
        [problem] = self.verify("/ok", size=1)
        self.assertIn(f"size is {len(BODY)} bytes, expected 1", problem)

    def test_wrong_content_fails(self):
        [problem] = self.verify("/ok", digest="0" * 64)
        self.assertIn("integrity check failed", problem)

    def test_timeout_fails(self):
        [problem] = self.verify("/slow")
        self.assertIn("timed out", problem)


class IssueTests(FakeServer):
    def report(self):
        env = {"GITHUB_API_URL": self.base, "GITHUB_REPOSITORY": "o/r", "GITHUB_TOKEN": "t", "GITHUB_RUN_ID": "5"}
        return model_check.report_failure("- broken ```@someone", env)

    def test_opens_an_issue_when_none_is_open(self):
        self.issues = [{"number": 1, "title": "Something else"},
                       {"number": 2, "title": model_check.ISSUE_TITLE, "pull_request": {}}]
        self.assertEqual(self.report(), "opened issue #7")
        [(path, authorization, payload)] = self.posts
        self.assertEqual((path, authorization), ("/repos/o/r/issues", "Bearer t"))
        self.assertEqual(payload["title"], model_check.ISSUE_TITLE)
        self.assertEqual(payload["body"],
                         "```text\n- broken @someone\n```\n\nRun: https://github.com/o/r/actions/runs/5")

    def test_comments_on_the_open_issue_instead_of_opening_another(self):
        self.issues = [{"number": 3, "title": model_check.ISSUE_TITLE}]
        self.assertEqual(self.report(), "commented on issue #3")
        self.assertEqual([path for path, _, _ in self.posts], ["/repos/o/r/issues/3/comments"])


class ManifestTests(unittest.TestCase):
    def test_recorded_sizes_match_what_the_program_downloads(self):
        self.assertEqual(model_check.manifest_problems(models, model_check.load_sizes()), [])

    def test_changed_revision_or_file_list_is_reported(self):
        sizes = model_check.load_sizes()
        key = model_check.size_key(models, models.WHISPER)
        del sizes[key]["model.bin"]
        sizes[key]["extra.bin"] = 1
        sizes["gone/model@old"] = {}
        self.assertEqual(len(model_check.manifest_problems(models, sizes)), 3)
        with mock.patch.dict(models.REVISIONS, {models.ECAPA: "new"}):
            self.assertTrue(model_check.manifest_problems(models, model_check.load_sizes()))


if __name__ == "__main__":
    unittest.main()
