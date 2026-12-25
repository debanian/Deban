"""Quitting, or losing the app, writes what is only in memory before the process ends."""
import json
import os
import pathlib
import re
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
import wave

from test_data_layer import run, service_python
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


# A meeting ready to end, and a database that can be made to fail.
FAILING = ENDED + """
import sqlite3
def recognise():
    while True:
        item = pipeline.transcribe_q.get()
        if item[0] is None:
            item[3].set()
threading.Thread(target=recognise, daemon=True).start()
def broken(*args, **kwargs):
    raise sqlite3.OperationalError("database or disk is full")
def seconds(path):
    import wave
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()
def wav(mid, part=""):
    return config.DATA_DIR / "audio" / f"meeting-{mid}{part}.wav"
def settle():
    # An archive thread still printing its failure when the interpreter exits can crash it.
    for thread in threading.enumerate():
        if "_archive" in thread.name:
            thread.join(30)
"""


class FailureTests(Case):
    def test_the_recording_is_written_when_the_database_cannot_be_written(self):
        out = self.run_app(FAILING + """
mid = recorded_meeting()
db.execute, db.insert = broken, broken
pipeline.end_meeting(by_user=True)
pipeline.shutdown()
settle()
print(json.dumps(seconds(wav(mid))))
""")
        self.assertEqual(out, 4.0)

    def test_the_recording_is_written_and_replaces_nothing_when_the_database_cannot_be_read(self):
        out = self.run_app(FAILING + """
mid = recorded_meeting()
wav(mid).write_bytes(b"EARLIER")
db.query_one = broken
pipeline.end_meeting(by_user=True)
pipeline.shutdown()
settle()
print(json.dumps([wav(mid).read_bytes() == b"EARLIER", seconds(wav(mid, "-p1"))]))
""")
        self.assertEqual(out, [True, 4.0])

    def test_a_slow_write_is_waited_for_beyond_the_time_given_to_recognition(self):
        out = self.run_app(FAILING + """
pipeline.QUIT_WAIT_SEC = 0.1
write = pipeline.recorder.save_segment
def slow(*args, **kwargs):
    time.sleep(2)
    return write(*args, **kwargs)
pipeline.recorder.save_segment = slow
first = recorded_meeting()
pipeline.end_meeting(by_user=True)
second = recorded_meeting()
began = time.monotonic()
pipeline.shutdown()
took = time.monotonic() - began
settle()
print(json.dumps([seconds(wav(first)), seconds(wav(second)), took >= 1.5]))
""")
        self.assertEqual(out, [4.0, 4.0, True])


class DurationTests(Case):
    def test_an_ended_meeting_keeps_its_length_whatever_happens_next(self):
        out = self.run_app(ENDED + """
pipeline.llm = Connected()
def recognise():
    while True:
        item = pipeline.transcribe_q.get()
        if item[0] is None:
            item[3].set()
threading.Thread(target=recognise, daemon=True).start()
mid = recorded_meeting()
pipeline.live_since -= 100  # it has been running for 100 seconds
pipeline.topic_buffer = [{"uid": 1, "ts": time.time(), "spk": 0, "text": "a", "zh": ""}]
pipeline.end_meeting(by_user=True)
asked.wait(10)
length = lambda: db.query_one("SELECT duration FROM meetings WHERE id=?", (mid,))["duration"]
while_processing = length()
time.sleep(3)  # waiting for the AI is no part of the meeting
pipeline.shutdown()
after_quit = length()
for name in ("prepare_models", "_recover_orphans"):
    setattr(pipeline, name, lambda *a: None)
pipeline._boot()
row = db.query_one("SELECT status, duration, ended_at, started_at FROM meetings WHERE id=?", (mid,))
print(json.dumps([100 <= while_processing < 102, after_quit == while_processing, row["status"],
                  row["duration"] == while_processing, row["ended_at"] is not None]))
""")
        self.assertEqual(out, [True, True, "done", True, True])

    def test_a_meeting_cut_off_gets_a_length_even_with_a_title(self):
        out = self.run_app("""
started = time.time() - 500
mids = []
for title in ("", "名前を付けた会議"):
    mid = db.insert("meetings", {"title": title, "started_at": started, "created_at": started, "status": "live", "language": "ja"})
    db.insert("utterances", {"meeting_id": mid, "speaker_id": -1, "start_time": 1.0, "ts": started + 90, "text": "おはようございます"})
    mids.append(mid)
for name in ("prepare_models", "_recover_orphans"):
    setattr(pipeline, name, lambda *a: None)
pipeline._boot()
rows = [db.query_one("SELECT title, duration FROM meetings WHERE id=?", (m,)) for m in mids]
print(json.dumps([[round(r["duration"]) for r in rows], bool(rows[0]["title"]), rows[1]["title"]]))
""")
        self.assertEqual(out, [[90, 90], True, "名前を付けた会議"])


class ServiceTests(unittest.TestCase):
    """main.py as the desktop app runs it: a pipe, and nothing else to end it."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.data = pathlib.Path(folder.name)
        self.port = free_port()
        self.codes, self.tokens = {}, {}
        (self.data / "config.json").write_text(json.dumps({"ui_lang": "zh"}), encoding="utf-8")

    def start(self, pipe=True, as_shipped=False):
        env = {**os.environ, "MC_DATA_DIR": str(self.data), "MC_PORT": str(self.port), "HOME": str(self.data),
               "PYTHONUTF8": "1", "MC_PARENT_PIPE": "1" if pipe else "",
               "MC_OPEN_CODE_STDIN": "1"}
        env.pop("MC_DESKTOP_NATIVE_AUDIO", None)
        command = [str(ROOT / "main.py")] if as_shipped else ["-c", SERVICE, str(ROOT)]
        python, env = service_python(env)
        process = subprocess.Popen([python, *command], env=env, cwd=ROOT,
                                   stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: (process.kill(), process.wait(), process.stdin and process.stdin.close()))
        # What a desktop shell sends first, down the pipe it then keeps open.
        process.code, process.instance, key = (secrets.token_urlsafe(32) for _ in range(3))
        process.stdin.write(f"{process.code}\n{process.instance}\n{key}\n".encode())
        process.stdin.flush()
        self.codes[self.port] = process.code
        self.tokens.pop(self.port, None)  # every start has its own
        return process

    def open_link(self, code):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/open?code={code}", timeout=10) as page:
            return page.read().decode()

    def sign_in(self):
        """Exchange the launch code for the token, as the window does. The page
        shown while waiting does not take the code, so it is still good later."""
        if self.port not in self.tokens:
            found = re.search(r"setItem\('deban_token', \"([^\"]+)\"\)", self.open_link(self.codes[self.port]))
            if found:
                self.tokens[self.port] = found.group(1)
        return self.tokens.get(self.port)

    def call(self, path, body=None, raw=None):
        data = raw if raw is not None else None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data,
                                         headers={"Content-Type": "application/json",
                                                  "Origin": f"http://127.0.0.1:{self.port}",
                                                  "Authorization": f"Bearer {self.tokens.get(self.port)}"})
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def wait_status(self, want):
        end = time.monotonic() + 90
        while time.monotonic() < end:
            try:
                self.sign_in()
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

    def test_the_process_the_test_ends_is_the_service_itself(self):
        """As for the desktop app, or ending it would leave the service holding the data."""
        python, env = service_python(dict(os.environ))
        child = subprocess.Popen([python, "-c", "import os, fastapi; print(os.getpid())"],
                                 env=env, stdout=subprocess.PIPE, text=True)
        self.assertEqual(int(child.communicate(timeout=60)[0]), child.pid)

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

    def test_nothing_is_written_while_waiting_for_the_data(self):
        sys.path.insert(0, str(ROOT))
        from app.instance import InstanceLock
        holder = InstanceLock(self.data)  # another copy, perhaps an earlier version
        self.assertTrue(holder.acquire())
        self.addCleanup(holder.release)
        before = (self.data / "config.json").read_bytes()
        process = self.start(as_shipped=True)  # the stand-in above reads the settings on import
        self.wait_status(lambda s: s.get("waiting"))
        self.assertEqual((self.data / "config.json").read_bytes(), before)
        self.assertEqual(sorted(p.name for p in self.data.glob("*.json")), ["config.json"])
        process.stdin.close()
        self.assertEqual(process.wait(60), 0)

    def test_the_next_run_says_it_is_waiting_instead_of_failing(self):
        first = self.start()
        self.wait_status(lambda s: s.get("ready"))
        old_port, self.port = self.port, free_port()
        second = self.start()
        status = self.wait_status(lambda s: s.get("waiting"))
        self.assertEqual(status["message"], "正在等上一次的录音保存完…")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=10) as page:
            self.assertIn("正在等上一次的录音保存完", page.read().decode())
        # The shell's health check and the window's link work while waiting.
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=10) as health:
            self.assertEqual((health.status, health.headers["X-Deban-Instance"]), (204, second.instance))
        self.assertIn("正在等上一次的录音保存完", self.open_link(second.code))
        self.assertIsNone(self.sign_in())
        first.stdin.close()
        first.wait(60)
        first.stdin = None
        self.wait_status(lambda s: s.get("ready"))
        second.stdin.close()
        self.assertEqual(second.wait(60), 0)


class WaitingPageTests(unittest.TestCase):
    def test_it_is_up_at_once_when_looking_a_name_up_hangs(self):
        """On some Macs looking 127.0.0.1 up takes half a minute, and HTTPServer does it
        before it listens: until then the app could not show that it is waiting."""
        with tempfile.TemporaryDirectory() as data:
            out = run("""
import json, os, socket, threading, time, urllib.request
def hangs(*args):
    time.sleep(30)
socket.getfqdn = socket.gethostbyaddr = hangs
from app import shell
free = threading.Event()
class Held:
    calls = 0
    def acquire(self):
        self.calls += 1
        return self.calls > 1 and free.is_set()
os.environ["MC_PORT"] = "%d"
waiting = threading.Thread(target=shell.acquire_when_free, args=(Held(),), daemon=True)
opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
answered, began = None, time.monotonic()
waiting.start()
while answered is None and time.monotonic() - began < 1:
    try:
        with opener.open("http://127.0.0.1:%d/health", timeout=0.25) as response:
            answered = response.status
    except OSError:
        time.sleep(0.02)
free.set()
waiting.join(20)
print(json.dumps([answered, waiting.is_alive()]))
""" % ((free_port(),) * 2), pathlib.Path(data))
        self.assertEqual(out, [204, False])


if __name__ == "__main__":
    unittest.main()
