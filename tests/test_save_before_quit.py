"""Quitting, or losing the app, writes what is only in memory before the process ends."""
import json
import os
import pathlib
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import wave

from test_erase import Case
from test_recording_saved_first import ENDED

ROOT = pathlib.Path(__file__).resolve().parent.parent

# The real main.py, with recognition replaced: no model is loaded here.
SERVICE = """
import sys, threading
sys.path.insert(0, sys.argv[1])
from app.pipeline import pipeline
def ready():
    pipeline.asr.engine = object()
    pipeline.ready, pipeline.asr_loading = True, False
pipeline.prepare_models = ready
pipeline.asr.transcribe = lambda audio, language=None: ("", "ja")
import main
main.main()
"""


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class ShutdownTests(Case):
    def test_a_running_meeting_is_written_and_left_for_the_next_start(self):
        out = self.run_app(ENDED + """
rows = []
for run in ("recording", "paused"):
    pipeline.quitting = False
    pipeline.llm = Connected()
    def recognise():
        while True:
            item = pipeline.transcribe_q.get()
            if item[0] is None:
                item[3].set()
                break
    threading.Thread(target=recognise, daemon=True).start()
    mid = recorded_meeting()
    pipeline.topic_buffer = [{"uid": 1, "ts": time.time(), "spk": 0, "text": "a", "zh": ""}]
    if run == "paused":
        pipeline.pause()
    began = time.monotonic()
    pipeline.shutdown()
    row = db.query_one("SELECT status, title FROM meetings WHERE id=?", (mid,))
    print_row = [row["status"], bool(row["title"]), "正常" in row["title"], saved(mid)[:2], time.monotonic() - began < 10,
                 pipeline.start_meeting()]
    rows.append(print_row)
print(json.dumps(rows))
""")
        self.assertEqual(out, [["live", True, False, [True, 4.0], True, None]] * 2)

    def test_an_earlier_meeting_still_being_summarized_is_waited_for_too(self):
        out = self.run_app(ENDED + """
pipeline.llm = Connected()
done = threading.Event()
def recognise():
    while True:
        item = pipeline.transcribe_q.get()
        if item[0] is None:
            done.wait()
            item[3].set()
threading.Thread(target=recognise, daemon=True).start()
first = recorded_meeting()
pipeline.end_meeting(by_user=True)
second = recorded_meeting()
quitting = threading.Thread(target=pipeline.shutdown)
quitting.start()
time.sleep(1)
waited = quitting.is_alive()  # the last lines of both are not recognised yet
done.set()
quitting.join(10)
print(json.dumps([waited, quitting.is_alive(), saved(first)[:2], saved(second)[:2]]))
""")
        self.assertEqual(out, [True, False, [True, 4.0], [True, 4.0]])


class ServiceTests(unittest.TestCase):
    """main.py as the desktop app runs it: a pipe, and nothing else to end it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = pathlib.Path(folder.name)
        self.port = free_port()
        (self.data / "config.json").write_text(json.dumps({"ui_lang": "zh"}), encoding="utf-8")

    def start(self, pipe=True):
        env = {**os.environ, "MC_DATA_DIR": str(self.data), "MC_PORT": str(self.port), "HOME": str(self.data),
               "PYTHONUTF8": "1", "MC_PARENT_PIPE": "1" if pipe else ""}
        env.pop("MC_DESKTOP_NATIVE_AUDIO", None)
        process = subprocess.Popen([sys.executable, "-c", SERVICE, str(ROOT)], env=env, cwd=ROOT,
                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (process.kill(), process.wait(), process.stdin and process.stdin.close()))
        return process

    def call(self, path, body=None, raw=None):
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                         headers={"Content-Type": "application/json",
                                                  "Origin": f"http://127.0.0.1:{self.port}"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def wait_status(self, want):
        end = time.monotonic() + 90
        while time.monotonic() < end:
            try:
                status = self.call("/api/status")
                if want(status):
                    return status
            except OSError:
                pass
            time.sleep(0.2)
        self.fail("the service did not get there")

    def record(self):
        self.wait_status(lambda s: s.get("ready"))
        mid = self.call("/api/meeting/start", {"consent": True, "record": True})["meeting_id"]
        second = (b"\x00\x10" * 2) * 8000  # half a second, two channels
        for _ in range(4):
            self.call(f"/api/meeting/{mid}/capture", raw=second)
        return mid

    def assert_recording(self, mid):
        with wave.open(str(self.data / "audio" / f"meeting-{mid}.wav")) as recording:
            self.assertEqual(recording.getnframes(), 32000)

    def test_a_quit_line_saves_and_exits(self):
        process = self.start()
        mid = self.record()
        process.stdin.write(b"quit\n")
        process.stdin.flush()
        self.assertEqual(process.wait(60), 0)
        self.assert_recording(mid)

    def test_a_closed_pipe_saves_and_exits_and_frees_the_data(self):
        process = self.start()
        mid = self.record()
        process.stdin.close()
        self.assertEqual(process.wait(60), 0)
        self.assert_recording(mid)
        process.stdin = None
        self.start()
        self.wait_status(lambda s: s.get("ready"))

    @unittest.skipIf(sys.platform == "win32", "Windows has no SIGTERM")
    def test_sigterm_saves_too(self):
        process = self.start()
        mid = self.record()
        process.send_signal(signal.SIGTERM)
        process.wait(60)
        self.assert_recording(mid)

    def test_the_next_run_says_it_is_waiting_instead_of_failing(self):
        first = self.start()
        self.wait_status(lambda s: s.get("ready"))
        old_port, self.port = self.port, free_port()
        second = self.start()
        status = self.wait_status(lambda s: s.get("waiting"))
        self.assertEqual(status["message"], "正在等上一次的录音保存完")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=10) as page:
            self.assertIn("正在等上一次的录音保存完", page.read().decode())
        first.stdin.close()
        first.wait(60)
        first.stdin = None
        self.wait_status(lambda s: s.get("ready"))
        second.stdin.close()
        self.assertEqual(second.wait(60), 0)


if __name__ == "__main__":
    unittest.main()
