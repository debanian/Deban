"""The recording is written before anything that can be slow, fail or be cut short."""
import unittest

from test_erase import Case

# A meeting with four seconds of recorded sound, ended while its summary request never returns.
ENDED = """
import pathlib
import threading
import numpy as np

asked = threading.Event()

def hang(*a, **k):
    asked.set()
    threading.Event().wait()

class Connected:
    available = True
    label = check_error = ""
    notice_pending = False
    def set_meeting_ctx(self, mid): pass
    chat_json = hang

def recorded_meeting(say=True):
    mid = client.post("/api/meeting/start", json={"consent": True, "record": True}).json()["meeting_id"]
    pipeline.recorder.feed("sys", np.full(16000 * 4, 0.1, dtype="float32"))
    if say:
        db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 1.0, "ts": time.time(), "text": "おはようございます"})
    return mid

def saved(mid):
    path = db.query_one("SELECT audio_path FROM meetings WHERE id=?", (mid,))["audio_path"]
    seg = db.query_one("SELECT path, duration FROM audio_segments WHERE meeting_id=?", (mid,)) or {}
    return [bool(path) and pathlib.Path(path).exists(), seg.get("duration"), client.get(f"/api/audio/{mid}").status_code]
"""


class RecordingSavedFirstTests(Case):
    def test_saved_while_the_last_line_is_unrecognised_and_the_summary_never_returns(self):
        out = self.run_app(ENDED + """
pipeline.llm = Connected()
mid = recorded_meeting()
pipeline.topic_buffer = [{"uid": 1, "ts": time.time(), "spk": 0, "text": "a", "zh": ""}]
pipeline.end_meeting(by_user=True)  # nothing drains the recognition queue yet
def written():
    for _ in range(100):
        if saved(mid)[1]:
            return saved(mid)
        time.sleep(0.05)
    return saved(mid)
before_recognition = written()
while True:
    item = pipeline.transcribe_q.get()
    if item[0] is None:
        item[3].set()
        break
asked.wait(10)
status = db.query_one("SELECT status FROM meetings WHERE id=?", (mid,))["status"]
print(json.dumps([before_recognition, asked.is_set(), status]))
""")
        self.assertEqual(out, [[True, 4.0, 200], True, "live"])

    def test_a_recording_without_a_line_is_kept_at_the_next_start(self):
        out = self.run_app(ENDED + """
mid = recorded_meeting(say=False)
pipeline.end_meeting(by_user=True)
for _ in range(100):
    if saved(mid)[1]:
        break
    time.sleep(0.05)
# The app is closed here, before the meeting is marked done, and opened again.
empty = db.insert("meetings", {"title": "", "started_at": time.time(), "created_at": time.time(), "status": "live", "language": "ja"})
for name in ("prepare_models", "_recover_orphans"):
    setattr(pipeline, name, lambda *a: None)
pipeline.state = "idle"
pipeline._boot()
rows = {r["id"]: r["status"] for r in db.query("SELECT id, status FROM meetings")}
print(json.dumps([rows.get(mid), saved(mid), empty in rows]))
""")
        self.assertEqual(out, ["done", [True, 4.0, 200], False])


if __name__ == "__main__":
    unittest.main()
