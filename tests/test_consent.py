"""Consent and disclosure behaviour added in 1.0.3.

Every case runs in its own process against a temporary data directory. Audio
capture, speech models and AI providers are stubs: nothing is recorded, nothing
is downloaded and nothing leaves the machine.
"""
import json
import pathlib
import tempfile
import unittest

from test_data_layer import run


class Case(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.data = pathlib.Path(self._dir.name)

    def run_app(self, code, env=None):
        return run(code, self.data, env)


class RecordingDefaultTests(Case):
    READ = """
import json
from app import config
print(json.dumps({"record": config.get("record_audio")}))
"""

    def stored(self):
        return json.loads((self.data / "config.json").read_text())

    def test_new_installation_does_not_record(self):
        self.assertFalse(self.run_app(self.READ)["record"])
        # Still off on the second launch, when a database and settings exist.
        self.run_app('import json\nfrom app import db, config\nconfig.update({"ui_lang": "ja"})\ndb.conn()\nprint(json.dumps({}))')
        self.assertFalse(self.run_app(self.READ)["record"])

    def test_old_installation_without_the_setting_keeps_recording(self):
        (self.data / "config.json").write_text(json.dumps({"ui_lang": "ja", "src_lang": "en"}))
        self.assertTrue(self.run_app(self.READ)["record"])
        self.assertEqual(self.stored(), {"ui_lang": "ja", "src_lang": "en", "record_audio": True})

    def test_old_installation_with_only_a_database_keeps_recording(self):
        import sqlite3
        sqlite3.connect(self.data / "database.sqlite").close()
        self.assertTrue(self.run_app(self.READ)["record"])
        self.assertIs(self.stored()["record_audio"], True)

    def test_old_explicit_choice_is_not_changed(self):
        for choice in (False, True):
            with self.subTest(choice=choice), tempfile.TemporaryDirectory() as d:
                data = pathlib.Path(d)
                (data / "config.json").write_text(json.dumps({"record_audio": choice}))
                self.assertIs(run(self.READ, data)["record"], choice)

    def test_a_database_opened_first_is_still_a_new_installation(self):
        out = self.run_app("""
import json
from app import db
db.conn()
from app import config
print(json.dumps({"record": config.get("record_audio")}))
""")
        self.assertFalse(out["record"])


class MeetingStartTests(Case):
    PRELUDE = """
import json
from fastapi.testclient import TestClient
from app import server, consent

started, captured = [], []
class Capture:
    def start(self, mid): captured.append(mid)
    def stop(self, mid=None): pass
server.DESKTOP_NATIVE_AUDIO = True
server.desktop_capture = Capture()
server.pipeline.ready = True
server.pipeline.asr.engine = object()
server.pipeline.start_meeting = lambda *a, **k: (started.append(1), 7)[1]
client = TestClient(server.app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
"""

    def test_nothing_is_captured_until_the_user_confirms(self):
        out = self.run_app(self.PRELUDE + """
refused = [client.post("/api/meeting/start", json=body).json() for body in ({}, {"consent": False}, {"record": True, "mic": True})]
before = [len(started), len(captured)]
confirmed = client.post("/api/meeting/start", json={"consent": True}).json()
print(json.dumps({"refused": refused, "before": before, "confirmed": confirmed, "after": [len(started), len(captured)],
                  "still_asks": consent.recording_notice_needed()}))
""")
        self.assertEqual(out["refused"], [{"error": "consent_required"}] * 3)
        self.assertEqual(out["before"], [0, 0])
        self.assertEqual(out["confirmed"]["meeting_id"], 7)
        self.assertEqual(out["after"], [1, 1])
        self.assertTrue(out["still_asks"])

    def test_do_not_remind_again_is_remembered_and_reversible(self):
        out = self.run_app(self.PRELUDE + """
client.post("/api/consent", json={"recording_notice": False})
allowed = client.post("/api/meeting/start", json={}).json()
client.post("/api/consent", json={"recording_notice": True})
again = client.post("/api/meeting/start", json={}).json()
print(json.dumps({"allowed": allowed.get("meeting_id"), "again": again}))
""")
        self.assertEqual(out, {"allowed": 7, "again": {"error": "consent_required"}})

    def test_unreadable_consent_file_asks_again(self):
        (self.data / "consent.json").write_text("{broken")
        out = self.run_app("""
import json
from app import consent
print(json.dumps([consent.recording_notice_needed(), consent.voiceprint_status(), consent.voiceprint_allowed()]))
""")
        self.assertEqual(out, [True, "undecided", False])


class VoiceprintTests(Case):
    # A segment goes through the real pipeline with a fake model and recogniser.
    PRELUDE = """
import datetime, json
import numpy as np
from app import config, consent, db
from app.pipeline import pipeline

calls = []
def encode(audio):
    calls.append("extract")
    return np.array([1.0, 0.0])
pipeline.speakers._encode = encode
pipeline.speaker_recognition_ready = True
spoken = iter(["来週の予定を確認します", "では私から予算の状況を共有いたします"])
pipeline.asr.transcribe = lambda audio, language=None: (next(spoken), "ja")
mid = db.insert("meetings", {"started_at": 1, "created_at": 1})
pipeline.meeting_id, pipeline.meeting_started, pipeline.state = mid, datetime.datetime.now().timestamp(), "recording"
pipeline.cur_mic = True
audio = np.zeros(16000 * 4, dtype=np.float32)
def segment(channel):
    pipeline._process_segment(mid, channel, datetime.datetime.now(), audio)
def stored():
    return [[r["name"], r["embedding"].hex(), r["count"]] for r in db.query("SELECT * FROM speakers WHERE embedding IS NOT NULL ORDER BY id")]
"""

    def test_without_agreement_nothing_is_extracted_saved_or_compared(self):
        for choice in ("", "consent.set_voiceprint(False)"):
            with self.subTest(choice=choice or "undecided"), tempfile.TemporaryDirectory() as d:
                out = run(self.PRELUDE + choice + """
segment("sys")
segment("mic")
print(json.dumps({"calls": calls, "stored": stored(), "self": (config.DATA_DIR / "speakers" / "self.npy").exists(),
                  "utterances": [r["speaker_id"] for r in db.query("SELECT speaker_id FROM utterances ORDER BY id")]}))
""", pathlib.Path(d))
                self.assertEqual(out["calls"], [])
                self.assertEqual(out["stored"], [])
                self.assertFalse(out["self"])
                # Transcription still works, for both channels.
                self.assertEqual(out["utterances"], [0, -1])

    def test_agreement_enables_recognition(self):
        out = self.run_app(self.PRELUDE + """
consent.set_voiceprint(True)
segment("sys")
segment("mic")
print(json.dumps({"calls": len(calls), "stored": len(stored()), "self": (config.DATA_DIR / "speakers" / "self.npy").exists()}))
""")
        self.assertEqual(out, {"calls": 2, "stored": 1, "self": False})

    def test_old_voiceprints_are_kept_but_unused_until_agreed(self):
        out = self.run_app("""
import json
import numpy as np
from app import config, db
from app.speakers import SpeakerStore
config.ensure_dirs()
a = db.insert("speakers", {"name": "A", "embedding": np.array([1.0, 0.0]).tobytes(), "count": 4, "created_at": 1})
b = db.insert("speakers", {"name": "B", "embedding": np.array([0.0, 1.0]).tobytes(), "count": 2, "created_at": 1})
np.save(config.DATA_DIR / "speakers" / "self.npy", np.array([1.0, 0.0, 9.0]))
s = SpeakerStore()
e = np.array([1.0, 0.0])
uses = [list(s.match(e, 10.0)), s.best_named(e), s.similarity_to_known(e), s.similarity_to_self(e), s.centroid_of(a)]
s.learn(e, 10.0, b, False); s.unlearn(e, a); s.learn_self(e, 10.0)
untouched = [(r["embedding"], r["count"]) for r in db.query("SELECT * FROM speakers ORDER BY id")]
s.merge(a, b)
left = db.query("SELECT id, embedding, count FROM speakers")
try:
    s.embed(np.zeros(16000, dtype=np.float32)); extracted = True
except PermissionError:
    extracted = False
print(json.dumps({"uses": uses, "extracted": extracted,
                  "unchanged": untouched == [(np.array([1.0, 0.0]).tobytes(), 4), (np.array([0.0, 1.0]).tobytes(), 2)],
                  "merged_keeps_destination": len(left) == 1 and left[0]["embedding"] == np.array([0.0, 1.0]).tobytes(),
                  "self": s.self_n}))
""")
        self.assertEqual(out["uses"], [[0, False, False], None, 0.0, 0.0, None])
        self.assertFalse(out["extracted"])
        self.assertTrue(out["unchanged"])
        self.assertTrue(out["merged_keeps_destination"])
        self.assertEqual(out["self"], 9)

    def test_import_stores_voiceprints_only_after_agreement_and_own_print_can_be_deleted(self):
        out = self.run_app("""
import json, pathlib
import numpy as np
from fastapi.testclient import TestClient
from app import config, consent, db, exporter
from app.server import app, pipeline
config.ensure_dirs()
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
db.insert("speakers", {"name": "A", "embedding": np.array([1.0, 0.0]).tobytes(), "count": 4, "created_at": 1})
own = config.DATA_DIR / "speakers" / "self.npy"
np.save(own, np.array([1.0, 0.0, 9.0]))
archive = config.DATA_DIR / "a.deban"
exporter.export_archive(archive, include_voiceprints=True)
def load():
    db.execute("DELETE FROM speakers"); own.unlink(missing_ok=True)
    with archive.open("rb") as f:
        summary = client.post("/api/import?voiceprints=1", files={"file": ("a.deban", f)}).json()
    return [summary.get("voiceprints_skipped", False),
            db.query_one("SELECT COUNT(*) c FROM speakers WHERE embedding IS NOT NULL")["c"], own.exists()]
refused = load()
consent.set_voiceprint(True)
accepted = load()
pipeline.speakers._load_self()
client.delete("/api/me/voiceprint")
print(json.dumps({"refused": refused, "accepted": accepted, "deleted": [own.exists(), pipeline.speakers.self_info()["has_voice"]]}))
""")
        self.assertEqual(out["refused"], [True, 0, False])
        self.assertEqual(out["accepted"], [False, 1, True])
        self.assertEqual(out["deleted"], [False, False])


class AINoticeTests(Case):
    PRELUDE = """
import json
import httpx
from fastapi.testclient import TestClient
from app import consent
from app.llm import LLMUnavailable
from app.server import app, pipeline

sent = []
def provider(request):
    body = json.loads(request.content)
    sent.append([request.url.host, json.dumps(body, ensure_ascii=False)])
    if request.url.path.endswith("/messages"):
        return httpx.Response(200, json={"content": [{"type": "text", "text": "OK"}]})
    return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
def save(provider_id, base_url=""):
    return client.put("/api/ai/connection", json={"provider": provider_id, "model": "m", "api_key": "fixture-key", "base_url": base_url}).json()
def ask():
    try:
        pipeline.llm.chat("instructions", "MEETING-TEXT")
        return "sent"
    except LLMUnavailable as error:
        return str(error)
def leaked():
    return sum("MEETING-TEXT" in body for _, body in sent)
"""

    def test_meeting_text_waits_for_the_notice_for_each_provider(self):
        out = self.run_app(self.PRELUDE + """
save("openai")
state = client.get("/api/consent").json()["ai"]
first = [ask(), leaked(), pipeline.llm.available]
client.post("/api/consent/ai", json={"provider": "openai"})
second = [ask(), leaked(), pipeline.llm.available]
save("anthropic")
third = [ask(), leaked()]
client.post("/api/consent/ai", json={"provider": "anthropic"})
save("openai")
again = [ask(), client.get("/api/consent").json()["ai"]]
print(json.dumps({"state": state, "first": first, "second": second, "third": third, "again": again}))
""")
        self.assertEqual(out["state"], {"key": "openai", "name": "OpenAI", "provider": "openai",
                                        "base_url": "https://api.openai.com/v1"})
        self.assertEqual(out["first"], ["notice_required", 0, False])
        self.assertEqual(out["second"], ["sent", 1, True])
        self.assertEqual(out["third"], ["notice_required", 1])
        self.assertEqual(out["again"], ["sent", None])

    def test_connection_saved_before_this_version_is_held_back(self):
        (self.data / "ai-connection.json").write_text(json.dumps(
            {"provider": "deepseek", "model": "m", "api_key": "fixture-key"}))
        out = self.run_app(self.PRELUDE + """
import time
pipeline.llm.verify_saved()
before = {"ask": ask(), "tested": len(sent), "name": client.get("/api/consent").json()["ai"]["name"],
          "available": pipeline.llm.available}
client.post("/api/consent/ai", json={"provider": "deepseek"})
for _ in range(100):
    if pipeline.llm.available:
        break
    time.sleep(0.05)
print(json.dumps({"before": before, "after": [len(sent) >= 1, "Connection test." in sent[0][1], pipeline.llm.available, leaked()]}))
""")
        # Nothing at all goes out before the notice; the check runs once it is read.
        self.assertEqual(out["before"], {"ask": "notice_required", "tested": 0, "name": "DeepSeek", "available": False})
        self.assertEqual(out["after"], [True, True, True, 0])

    def test_server_on_this_computer_is_not_a_third_party(self):
        out = self.run_app(self.PRELUDE + """
results = []
for url in ("http://127.0.0.1:11434/v1", "http://localhost:1234/v1", "http://[::1]:8080/v1"):
    save("compatible", url)
    results.append([ask(), client.get("/api/consent").json()["ai"],
                    client.get("/api/consent/ai", params={"provider": "compatible", "base_url": url}).json()])
remote = client.get("/api/consent/ai", params={"provider": "compatible", "base_url": "https://llm.example.org/v1"}).json()
print(json.dumps({"local": results, "remote": remote}))
""")
        self.assertEqual(out["local"], [["sent", None, {"pending": False}]] * 3)
        self.assertEqual(out["remote"], {"pending": True, "key": "compatible:llm.example.org", "name": "llm.example.org"})

    def test_every_built_in_provider_has_a_name_to_show(self):
        out = self.run_app("""
import json
from app import consent
from app.llm import ENDPOINTS
print(json.dumps({p: consent.ai_service(p, url) for p, url in ENDPOINTS.items()}))
""")
        self.assertTrue(all(service and service["name"] for service in out.values()))
        self.assertEqual(len({out[p]["key"] for p in out if p.startswith("opencode")}), 1)
        self.assertNotEqual(out["kimi"]["key"], out["kimi_cn"]["key"])


if __name__ == "__main__":
    unittest.main()
