"""Sentences in the README and the changelog that had no test of their own."""
import pathlib
import tempfile
import unittest

from test_data_layer import run

# The real pipeline, with speech recognition and the speech detector replaced.
MEETING = """
import datetime, json, pathlib, time
import numpy as np
import app.pipeline as meeting_pipeline
from app import config, consent, db
from app.pipeline import SELF
from app.server import pipeline

class Detector:
    def __init__(self, channel, *a, **k):
        self.channel, self.heard, self.ratio = channel, [], 0.0
    def feed(self, samples):
        self.heard.append(float(np.abs(samples).max()))
    def flush(self): pass
    def speech_ratio(self, *a, **k):
        return self.ratio
meeting_pipeline.ChannelVAD = Detector

class Recognizer:
    engine, text, last_conf = object(), "", {}
    def set_glossary(self, *a): pass
    def transcribe(self, audio, language=None):
        return self.text, "ja"
pipeline.asr = Recognizer()
pipeline.ready = True
consent.set_voiceprint(False)
config.ensure_dirs()

def heard(channel, text, seconds=2.0):
    pipeline.asr.text = text
    pipeline._process_segment(pipeline.meeting_id, channel, datetime.datetime.now(),
                              np.zeros(int(16000 * seconds), np.float32))
"""


class OwnMicrophoneTests(unittest.TestCase):
    """“identify your own microphone channel”"""

    def in_meeting(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(MEETING + code, pathlib.Path(data_dir))

    def test_lines_from_the_microphone_are_yours_and_the_others_are_not(self):
        out = self.in_meeting("""
mid = pipeline.start_meeting(mic=True)
heard("sys", "来週の予定を確認させてください")
heard("mic", "はい、金曜日までに資料を送ります")
rows = db.query("SELECT speaker_id, text FROM utterances WHERE meeting_id=? ORDER BY id", (mid,))
print(json.dumps([[r["speaker_id"] == SELF, r["text"]] for r in rows]))
""")
        self.assertEqual(out, [[False, "来週の予定を確認させてください"], [True, "はい、金曜日までに資料を送ります"]])

    def test_the_second_channel_of_a_web_capture_is_the_microphone(self):
        out = self.in_meeting("""
mid = pipeline.start_meeting(mic=True)
frames = np.zeros((1600, 2), np.float32)
frames[:, 1] = 0.5
pipeline.receive_audio(mid, frames)
with_mic = [max(pipeline.vads[c].heard) for c in ("sys", "mic")]
pipeline.set_mic(False)
pipeline.receive_audio(mid, frames)
heard("mic", "これは記録されないはずの発言です")
print(json.dumps([with_mic, pipeline.vads["mic"].heard[-1], db.query_one("SELECT COUNT(*) n FROM utterances")["n"]]))
""")
        self.assertEqual(out, [[0.0, 0.5], 0.0, 0])

    def test_the_speakers_heard_by_your_microphone_are_not_counted_as_you(self):
        out = self.in_meeting("""
mid = pipeline.start_meeting(mic=True)
pipeline.vads["sys"].ratio = 0.9
heard("mic", "これはスピーカーから回り込んだ音です")
pipeline.vads["sys"].ratio = 0.0
heard("sys", "同じ内容が二度聞こえてはいけません")
heard("mic", "同じ内容が二度聞こえてはいけません")
rows = db.query("SELECT speaker_id FROM utterances WHERE meeting_id=?", (mid,))
print(json.dumps([r["speaker_id"] == SELF for r in rows]))
""")
        self.assertEqual(out, [False])


class HistoryTests(unittest.TestCase):
    """“edit or split transcript entries, add notes, play saved audio, and export …”"""

    def test_edits_splits_and_notes_reach_the_exports_and_the_recording_is_served(self):
        with tempfile.TemporaryDirectory() as data_dir:
            out = run(MEETING + """
import threading
from app import server
threading.Thread(target=pipeline._asr_worker, daemon=True).start()
mid = pipeline.start_meeting(mic=True, record=True)
pipeline.receive_audio(mid, np.zeros((16000 * 2, 2), np.float32))
heard("sys", "最初の発言はこのように聞こえました")
heard("sys", "前半の話題です後半の話題です", seconds=4.0)
pipeline.end_meeting()
for _ in range(200):
    if mid not in pipeline.archiving_ids:
        break
    time.sleep(0.05)
first, second = [r["id"] for r in db.query("SELECT id FROM utterances WHERE meeting_id=? ORDER BY id", (mid,))]
server.utterance_edit(first, server.EditIn(text="直した発言", translation="改过的发言"))
server.utterance_split(second, server.SplitIn(text1="前半の話題です", text2="後半の話題です", speaker_id2=SELF))
server.meeting_memo_set(mid, server.MemoIn(memo="宿題は金曜日まで"))
md = server.export_md(mid).body.decode()
srt = server.export_srt(mid).body.decode()
segments = server.audio_segments(mid)
audio = server.audio_seg(segments[0]["id"])
print(json.dumps({
    "md": [s in md for s in ("直した発言", "宿題は金曜日まで", "前半の話題です", "後半の話題です")],
    "old": "最初の発言はこのように聞こえました" in md + srt,
    "srt": [s in srt for s in ("直した発言", "改过的发言", "後半の話題です")],
    "cues": srt.count(" --> "),
    "segments": [len(segments), segments[0]["duration"]],
    "audio": pathlib.Path(audio.path).read_bytes()[:4].decode(),
    "memo": server.meeting_memo_get(mid)["memo"],
    "found": [r["meeting_id"] == mid for r in server.search("後半の話題")][:1],
}))
""", pathlib.Path(data_dir))
        self.assertEqual(out, {
            "md": [True, True, True, True], "old": False, "srt": [True, True, True], "cues": 3,
            "segments": [1, 2.0], "audio": "RIFF", "memo": "宿題は金曜日まで", "found": [True],
        })


class EmptiedFileRecoveryTests(unittest.TestCase):
    """CHANGELOG 1.0.3: “the archive is a zip file with `settings/glossary.txt` and
    `settings/profile.yaml`. Importing it does not overwrite the emptied files”."""

    def test_an_archive_holds_the_old_text_and_importing_leaves_emptied_files_empty(self):
        with tempfile.TemporaryDirectory() as data_dir:
            out = run("""
import json, zipfile
from app import config, exporter

config.ensure_dirs()
glossary, profile = config.DATA_DIR / "glossary.txt", config.DATA_DIR / "profile.yaml"
glossary.write_text("シングル・サインオン\\n", encoding="utf-8", newline="\\n")
profile.write_text("name: 佐藤\\n", encoding="utf-8", newline="\\n")
archive = config.DATA_DIR / "before.deban"
exporter.export_archive(archive)
with zipfile.ZipFile(archive) as z:
    inside = [z.read("settings/" + n).decode("utf-8") for n in ("glossary.txt", "profile.yaml")]

glossary.write_bytes(b"")
profile.write_bytes(b"")
errors = exporter.import_archive(archive)["errors"]
emptied = [glossary.stat().st_size, profile.stat().st_size]

glossary.unlink()
exporter.import_archive(archive)
print(json.dumps([inside, errors, emptied, glossary.read_text(encoding="utf-8")]))
""", pathlib.Path(data_dir))
        self.assertEqual(out, [["シングル・サインオン\n", "name: 佐藤\n"], [], [0, 0], "シングル・サインオン\n"])


class AIProtocolTests(unittest.TestCase):
    """Every listed provider, against its own request and reply format; “Remote URLs use HTTPS.”"""

    def test_an_answer_is_read_from_every_provider_and_remote_http_is_refused(self):
        with tempfile.TemporaryDirectory() as data_dir:
            out = run("""
import json
import httpx
from app import consent
from app.llm import ENDPOINTS, LLM, _connection

ANSWER = '{"out": "来週の予定"}'
def reply(request):
    if request.url.path.endswith("/messages"):
        return httpx.Response(200, json={"content": [{"type": "text", "text": ANSWER}]})
    if request.url.path.endswith("/responses"):
        return httpx.Response(200, json={"output": [{"type": "message", "content": [{"type": "output_text", "text": ANSWER}]}]})
    return httpx.Response(200, json={"choices": [{"message": {"content": ANSWER}}]})

llm = LLM()
llm._client = httpx.Client(transport=httpx.MockTransport(reply))
read = {}
for provider in (*ENDPOINTS, "compatible"):
    base = "https://ai.example.com/v1" if provider == "compatible" else ""
    llm.connection = _connection({"provider": provider, "model": "example", "api_key": "test-key", "base_url": base})
    llm._valid = True
    consent.acknowledge_ai(provider, llm.connection.base_url)
    read[provider] = llm.chat_json("system", "user")

refused = []
for url in ("http://ai.example.com/v1", "http://192.168.1.20:11434/v1", "http://127.0.0.1:11434/v1"):
    try:
        _connection({"provider": "compatible", "model": "example", "base_url": url, "api_key": "k"})
        refused.append(False)
    except ValueError:
        refused.append(True)
print(json.dumps([read, refused]))
""", pathlib.Path(data_dir))
        read, refused = out
        self.assertEqual(len(read), 12)
        self.assertEqual({p: a for p, a in read.items() if a != {"out": "来週の予定"}}, {})
        self.assertEqual(refused, [True, True, False])


if __name__ == "__main__":
    unittest.main()
