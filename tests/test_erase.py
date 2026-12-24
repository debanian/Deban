"""Erasing for good: nothing of it may be left in the database, its log or a new backup."""
import pathlib
import tempfile
import unittest

from test_data_layer import run

# Real code paths as far as they go without audio or a model: meetings are
# started by the pipeline, so digests and saved briefs have their real shape.
PRELUDE = """
import io, json, sqlite3, time
import numpy as np
from fastapi.testclient import TestClient
import app.pipeline as meeting_pipeline
from app import config, consent, db, erase, models, trash
from app.context import files
from app.server import app, pipeline

class NoDetector:
    def __init__(self, *a, **k): pass
    def feed(self, samples): pass
    def flush(self): pass
meeting_pipeline.ChannelVAD = NoDetector
pipeline.ready = True
pipeline.asr.engine = object()
client = TestClient(app, base_url="http://127.0.0.1:8765")
config.ensure_dirs()
data = config.DATA_DIR
VOICE = np.arange(5000.0, 5192.0).tobytes()

def upload(name, text):
    return client.post("/api/context", files={"file": (name, text.encode())}).json()["id"]

def finish():
    mid = pipeline.meeting_id
    pipeline.state, pipeline.meeting_id = "idle", None
    db.execute("UPDATE meetings SET status='done', ended_at=? WHERE id=?", (time.time(), mid))
    return mid

def say(mid, speaker, text):
    return db.insert("utterances", {"meeting_id": mid, "speaker_id": speaker, "start_time": 1, "ts": time.time(), "text": text})

def alert(mid, doc, uid):
    pipeline.reasoning._last_chunks = files.retrieve("budget planning", meeting_id=pipeline.meeting_id or mid)
    sources = pipeline.reasoning._resolve_sources({"sources": {"materials": ["M1"], "utterances": [uid]}}, mid)
    db.insert("interventions", {"meeting_id": mid, "type": "RESPOND", "sources": db.to_json(sources), "created_at": db.now()})
    return sources

def found(markers):
    for old in (data / "backups").glob("db-*"):
        old.unlink()   # a backup made within the same minute would be reused
    paths = [data / "database.sqlite", data / "database.sqlite-wal", db.backup()]
    blob = b"".join(p.read_bytes() for p in paths if p.exists())
    return sorted(name for name, marker in markers.items() if marker in blob)

def names(sql):
    return [r["name"] for r in db.query(sql)]
"""

TWO_MEETINGS = """
person = db.insert("speakers", {"name": "ZZPERSON", "count": 1, "created_at": db.now(), "embedding": VOICE})
pipeline.speakers.reload()
doc = upload("ZZDOCNAME.md", "budget planning ZZDOCTEXT paragraph 龘麤鱻")
pipeline.start_meeting(context_ids=[doc], brief="ZZBRIEF1 budget planning", participants=[person])
first = pipeline.meeting_id
uid = say(first, person, "budget planning ZZSAID1 line 靐齉爩")
quoted = alert(first, doc, uid)
finish()
db.execute("UPDATE meetings SET title='ZZTITLE1', memo='ZZMEMO1', summary=? WHERE id=?",
           (db.to_json([{"text": "ZZSUMMARY1"}]), first))
db.execute("INSERT INTO my_facts (meeting_id, kind, text, created_at) VALUES (?, 'commit', 'ZZFACT1', 1)", (first,))
pipeline.start_meeting(context_ids=[doc], brief="KEEPBRIEF2 budget planning", prev_meeting_id=first)
second = pipeline.meeting_id
say(second, -1, "budget planning KEEPSAID2")
alert(second, doc, uid)
finish()
MARKERS = {m: m.encode() for m in ("ZZPERSON", "ZZDOCNAME", "ZZDOCTEXT", "ZZBRIEF1", "ZZSAID1", "ZZTITLE1", "ZZMEMO1", "ZZSUMMARY1", "ZZFACT1")}
MARKERS["VOICE"] = VOICE[64:512]
# The search indexes keep three-character pieces, not whole strings.
MARKERS.update({"PIECE_OF_DOCUMENT": "龘麤鱻".encode(), "PIECE_OF_SPEECH": "靐齉爩".encode()})
"""


class Case(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(PRELUDE + code, pathlib.Path(data_dir))


class EraseTests(Case):
    def test_nothing_of_erased_items_is_left_in_the_files(self):
        out = self.run_app(TWO_MEETINGS + """
digest = db.query_one("SELECT series_digest d FROM meetings WHERE id=?", (second,))["d"]
before = found(MARKERS)
client.delete(f"/api/meeting/{first}")
client.delete(f"/api/context/{doc}")
client.delete(f"/api/speaker/{person}")
for kind in ("meeting", "context", "speaker"):
    client.delete(f"/api/trash?kind={kind}")
print(json.dumps({"quoted": quoted, "digest": digest, "before": before, "after": found(MARKERS),
                  "kept": found({"KEEPBRIEF2": b"KEEPBRIEF2", "KEEPSAID2": b"KEEPSAID2"}),
                  "library": names("SELECT name FROM contexts"), "trash": len(client.get("/api/trash").json())}))
""")
        # The copies really were there, in the shapes the program writes them.
        self.assertIn("ZZTITLE1", out["digest"])
        self.assertTrue(out["quoted"]["materials"] and out["quoted"]["utterances"])
        self.assertEqual(len(out["before"]), 12)
        self.assertEqual(out["after"], [])
        self.assertEqual(out["kept"], ["KEEPBRIEF2", "KEEPSAID2"])
        self.assertEqual(len(out["library"]), 1)  # the second meeting's own brief
        self.assertEqual(out["trash"], 0)

    def test_items_waiting_in_recently_deleted_are_cleaned_too(self):
        out = self.run_app(TWO_MEETINGS + """
client.delete(f"/api/meeting/{second}")          # the follow-up waits in Recently deleted
client.delete(f"/api/context/{doc}")
client.delete(f"/api/meeting/{first}")
items = {(i["kind"], i["ref_id"]): i["id"] for i in client.get("/api/trash").json()}
client.delete(f"/api/trash/{items[('meeting', first)]}")
client.delete(f"/api/trash/{items[('context', doc)]}")
client.delete(f"/api/speaker/{person}")
client.delete("/api/trash?kind=speaker")
client.post(f"/api/trash/{items[('meeting', second)]}/restore")
row = db.query_one("SELECT series_digest, prev_meeting_id FROM meetings WHERE id=?", (second,))
print(json.dumps({"after": found(MARKERS), "row": row,
                  "links": db.query_one("SELECT COUNT(*) c FROM meeting_contexts WHERE meeting_id=?", (second,))["c"]}))
""")
        self.assertEqual(out["after"], [])
        self.assertEqual(out["row"], {"series_digest": "", "prev_meeting_id": None})
        self.assertEqual(out["links"], 1)  # its own brief; the erased document is gone

    def test_a_brief_that_another_meeting_uses_is_kept(self):
        out = self.run_app("""
pipeline.start_meeting(brief="SHARED budget planning")
first = finish()
pipeline.start_meeting(brief="SHARED budget planning")   # the same text is stored once
second = finish()
client.delete(f"/api/meeting/{first}")
client.delete("/api/trash?kind=meeting")
kept = len(names("SELECT name FROM contexts"))
client.delete(f"/api/meeting/{second}")
client.delete("/api/trash?kind=meeting")
print(json.dumps([kept, len(names("SELECT name FROM contexts")), found({"SHARED": b"SHARED"})]))
""")
        self.assertEqual(out, [1, 0, []])

    def test_erasing_does_not_delete_the_same_document_uploaded_again(self):
        out = self.run_app("""
old = upload("plan.txt", "the same content")
client.delete(f"/api/context/{old}")
new = upload("plan.txt", "the same content")
client.delete("/api/trash?kind=context")
path = pathlib.Path(db.query_one("SELECT path FROM contexts WHERE id=?", (new,))["path"])
first = path.exists()
client.delete(f"/api/context/{new}")
client.delete("/api/trash?kind=context")
print(json.dumps([new != old, first, path.exists()]))
""".replace("pathlib.Path", "__import__('pathlib').Path"))
        self.assertEqual(out, [True, True, False])

    def test_restoring_a_meeting_brings_back_commitments_and_missed_alerts(self):
        out = self.run_app("""
pipeline.start_meeting()
mid = pipeline.meeting_id
uid = say(mid, -1, "I will send it")
finish()
db.execute("INSERT INTO my_facts (meeting_id, utterance_id, kind, text, created_at) VALUES (?, ?, 'commit', 'send it', 1)", (mid, uid))
db.insert("near_misses", {"meeting_id": mid, "utterance_id": uid, "text": "missed", "created_at": 1})
def counts():
    return [db.query_one(f"SELECT COUNT(*) c FROM {t}")["c"] for t in ("my_facts", "near_misses")]
client.delete(f"/api/meeting/{mid}")
gone = counts()
item = client.get("/api/trash").json()[0]["id"]
result = client.post(f"/api/trash/{item}/restore").json()
print(json.dumps([gone, result.get("ok"), counts()]))
""")
        self.assertEqual(out, [[0, 0], True, [1, 1]])


# What a database written by an earlier version can hold.
OLD_DATA = """
db.conn().execute("PRAGMA secure_delete=OFF")
for i in range(40):
    db.insert("contexts", {"name": f"gone {i}", "type": "text", "created_at": 1})
    db.execute("INSERT INTO context_chunks (context_id, seq, text) VALUES (last_insert_rowid(), 0, ?)", ("ZZOLDFREE " * 60,))
db.execute("DELETE FROM contexts")
db.execute("INSERT INTO meetings (id, title, started_at, created_at, status) VALUES (1, 'kept', 1, 1, 'done')")
db.execute("UPDATE meetings SET prev_meeting_id=99, series_digest='Previous meeting: ZZORPHAN' WHERE id=1")
db.execute("INSERT INTO meeting_contexts (meeting_id, context_id, name) VALUES (1, 98, 'ZZLINK')")
db.insert("interventions", {"meeting_id": 1, "type": "RESPOND", "created_at": 1, "sources": db.to_json(
    {"materials": [{"id": 97, "name": "ZZSOURCE"}], "utterances": [{"uid": 5, "mid": 99, "text": "ZZQUOTE"}]})})
brief = db.insert("contexts", {"name": "会议简介 01-02 03:04", "type": "text", "created_at": 1})
own = db.insert("contexts", {"name": "my notes", "type": "text", "created_at": 1})
MARKERS = {m: m.encode() for m in ("ZZOLDFREE", "ZZORPHAN", "ZZLINK", "ZZSOURCE", "ZZQUOTE")}
"""


class UpgradeTests(Case):
    def test_the_first_start_clears_what_earlier_erasing_left(self):
        out = self.run_app(OLD_DATA + """
before = found(MARKERS)
done = erase.clean_up_after_earlier_versions()
print(json.dumps({"before": before, "done": done, "after": found(MARKERS), "library": names("SELECT name FROM contexts"),
                  "recently_deleted": [i["label"] for i in trash.list_items()],
                  "marker": (data / "erased-data-cleared").exists(), "again": erase.clean_up_after_earlier_versions()}))
""")
        self.assertEqual(len(out["before"]), 5)
        self.assertTrue(out["done"])
        self.assertEqual(out["after"], [])
        self.assertEqual(out["library"], ["my notes"])
        # The orphaned brief can still be recovered for 30 days.
        self.assertEqual(out["recently_deleted"], ["会议简介 01-02 03:04"])
        self.assertTrue(out["marker"] and out["again"])

    def test_without_room_to_compact_it_is_tried_again_later(self):
        out = self.run_app(OLD_DATA + """
import collections, shutil
usage = shutil.disk_usage
shutil.disk_usage = lambda path: collections.namedtuple("U", "total used free")(1, 1, 0)
first = [erase.clean_up_after_earlier_versions(), (data / "erased-data-cleared").exists()]
sound = db.query_one("PRAGMA integrity_check")
shutil.disk_usage = usage
second = [erase.clean_up_after_earlier_versions(), found(MARKERS)]
print(json.dumps([first, sound, second]))
""")
        self.assertEqual(out, [[False, False], {"integrity_check": "ok"}, [True, []]])


class SpeakerModelTests(Case):
    def test_the_speaker_model_is_fetched_only_after_agreeing(self):
        out = self.run_app("""
loads = []
pipeline.speakers.load_model = lambda: loads.append(1)
def prepare():
    pipeline.prepare_models()
    time.sleep(0.5)
consent.set_voiceprint(False)
prepare()
declined = [len(loads), models.ECAPA in client.get("/api/models/status").json()["ready"]]
client.post("/api/consent", json={"voiceprint": True})
time.sleep(0.5)
print(json.dumps([declined, [len(loads), models.ECAPA in client.get("/api/models/status").json()["ready"]]]))
""")
        self.assertEqual(out, [[0, False], [1, True]])


if __name__ == "__main__":
    unittest.main()
