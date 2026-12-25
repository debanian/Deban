"""Erasing for good: nothing of it may be left in the database, its log or a new backup."""
import os
import pathlib
import subprocess
import tempfile
import unittest

from test_data_layer import PY, ROOT, run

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
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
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

def usage(mid):
    db.insert("llm_calls", {"ts": db.now(), "meeting_id": mid, "role": "opportunity"})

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
doc = upload("ZZDOCNAME.md", "budget planning ZZDOCTEXT paragraph")
db.insert("context_chunks", {"context_id": doc, "seq": 1, "text": "budget planning 龘麤鱻"})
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
db.insert("llm_calls", {"ts": 1, "meeting_id": 1, "role": "opportunity"})   # recorded on this computer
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
        # A brief without a meeting may have come with an import: it stays.
        self.assertEqual(sorted(out["library"]), ["my notes", "会议简介 01-02 03:04"])
        self.assertEqual(out["recently_deleted"], [])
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


class PeriodicTests(Case):
    def test_the_periodic_pass_only_works_when_there_is_something_and_no_meeting(self):
        out = self.run_app("""
import threading
scrubs, real = [], db.scrub_deleted
db.scrub_deleted = lambda: (scrubs.append(1), real())
pipeline._clear_expired()
nothing = len(scrubs)
doc = upload("a.txt", "expired")
client.delete(f"/api/context/{doc}")
db.execute("UPDATE trash SET deleted_at=0")
pipeline.start_meeting()
worker = threading.Thread(target=pipeline._clear_expired, kwargs={"wait": 0.05}, daemon=True)
worker.start()
time.sleep(0.5)
during = [len(scrubs), len(trash.list_items())]
finish()
worker.join(5)
print(json.dumps([nothing, during, [len(scrubs), len(trash.list_items())]]))
""")
        self.assertEqual(out, [0, [0, 1], [1, 0]])


# A follow-up pair made on "another computer", with ids that will not fit here.
EXPORT = """
from app import exporter
db.conn().execute("PRAGMA foreign_keys=ON")
for i in range(7):
    db.execute("DELETE FROM contexts WHERE id=?", (upload(f"pad{i}.txt", f"padding {i}"),))
db.insert("meetings", {"title": "pad", "started_at": 1, "created_at": 1})
db.conn().execute("UPDATE sqlite_sequence SET seq=500 WHERE name IN ('meetings', 'utterances')")
db.conn().commit()
db.execute("DELETE FROM meetings WHERE title='pad'")
doc = upload("ZZDOCNAME.txt", "budget planning ZZDOCTEXT paragraph")
pipeline.start_meeting(context_ids=[doc])
first = pipeline.meeting_id
uid = say(first, -1, "budget planning ZZSAID1")
alert(first, doc, uid)
finish()
db.execute("UPDATE meetings SET title='ZZTITLE1', summary=? WHERE id=?", (db.to_json([{"text": "ZZSUMMARY1"}]), first))
pipeline.start_meeting(context_ids=[doc], prev_meeting_id=first)
second = pipeline.meeting_id
db.execute("UPDATE meetings SET title='follow-up' WHERE id=?", (second,))
alert(second, doc, uid)
finish()
exporter.export_archive(data / "move.deban")
print(json.dumps({"archive": str(data / "move.deban"), "doc": doc, "first": first}))
"""

# The new computer already has meetings and documents, so nothing keeps its number.
HERE = """
from app import exporter
for i in range(3):
    upload(f"mine{i}.txt", f"my own document {i}")
    db.insert("meetings", {"title": f"mine{i}", "started_at": 1, "created_at": 1, "status": "done"})
exporter.import_archive(ARCHIVE)

def ids():
    one = lambda sql: (db.query_one(sql) or {}).get("id")
    return (one("SELECT id FROM meetings WHERE title='ZZTITLE1'"), one("SELECT id FROM meetings WHERE title='follow-up'"),
            one("SELECT id FROM contexts WHERE name='ZZDOCNAME.txt'"))
def entries():
    rows = db.query("SELECT sources FROM interventions WHERE meeting_id=?", (ids()[1],))
    s = json.loads(rows[0]["sources"])
    return [[m["id"] for m in s["materials"]], [u["mid"] for u in s["utterances"]]]
def erase_items(meeting=None, document=None):
    if meeting is not None:
        client.delete(f"/api/meeting/{meeting}")
        client.delete("/api/trash?kind=meeting")
    if document is not None:
        client.delete(f"/api/context/{document}")
        client.delete("/api/trash?kind=context")

def as_an_earlier_version_imported_it():
    db.execute("UPDATE interventions SET sources=?", (db.to_json(
        {"materials": [{"id": OLD_DOC, "name": "ZZDOCNAME.txt", "snippet": "budget planning ZZDOCTEXT paragraph"}],
         "utterances": [{"uid": 501, "mid": OLD_FIRST, "text": "budget planning ZZSAID1"}]}),))
"""
LEFT = {m: m.encode() for m in ("ZZDOCTEXT", "ZZDOCNAME", "ZZSAID1", "ZZTITLE1", "ZZSUMMARY1")}


class ImportTests(unittest.TestCase):
    def move(self, code):
        with tempfile.TemporaryDirectory() as there, tempfile.TemporaryDirectory() as here:
            made = run(PRELUDE + EXPORT, pathlib.Path(there))
            setup = f"ARCHIVE, OLD_DOC, OLD_FIRST = {made['archive']!r}, {made['doc']}, {made['first']}\n"
            return run(PRELUDE + setup + HERE + code, pathlib.Path(here))

    def test_an_import_is_renumbered_and_survives_the_first_start(self):
        out = self.move("""
first, second, doc = ids()
before = entries()
erase.clean_up_after_earlier_versions()
print(json.dumps({"ids": [first, doc], "old": [OLD_FIRST, OLD_DOC], "before": before, "after": entries(),
                  "linked": db.query_one("SELECT prev_meeting_id p FROM meetings WHERE id=?", (second,))["p"] == first}))
""")
        first, doc = out["ids"]
        self.assertNotEqual(out["ids"], out["old"])
        self.assertEqual(out["before"], [[doc], [first]])
        self.assertEqual(out["after"], out["before"])
        self.assertTrue(out["linked"])

    def test_erasing_imported_items_leaves_nothing_of_them(self):
        out = self.move(f"""
first, second, doc = ids()
db.execute("UPDATE utterances SET text='edited since the alert' WHERE meeting_id=?", (first,))
erase_items(first, doc)
print(json.dumps({{"entries": entries(), "found": found({{m: m.encode() for m in {tuple(LEFT)!r}}})}}))
""")
        self.assertEqual(out, {"entries": [[], []], "found": []})

    def test_after_an_old_import_the_first_start_keeps_every_source(self):
        out = self.move("""
as_an_earlier_version_imported_it()
erase.clean_up_after_earlier_versions()
print(json.dumps([entries(), [OLD_DOC], [OLD_FIRST]]))
""")
        self.assertEqual(out[0], [out[1], out[2]])

    def test_after_an_old_import_erasing_the_items_still_removes_their_words(self):
        out = self.move(f"""
as_an_earlier_version_imported_it()
first, second, doc = ids()
erase_items(first, doc)
print(json.dumps({{"entries": entries(), "found": found({{m: m.encode() for m in {tuple(LEFT)!r}}})}}))
""")
        self.assertEqual(out, {"entries": [[], []], "found": []})

    def test_an_unrelated_item_with_the_old_number_takes_nothing_with_it(self):
        out = self.move("""
as_an_earlier_version_imported_it()
# Something unrelated here happens to carry the numbers the other computer used.
db.insert("meetings", {"id": OLD_FIRST, "title": "unrelated", "started_at": 1, "created_at": 1, "status": "done"})
unrelated_uid = say(OLD_FIRST, -1, "nothing to do with it")
if not db.query_one("SELECT 1 x FROM contexts WHERE id=?", (OLD_DOC,)):
    db.insert("contexts", {"id": OLD_DOC, "name": "unrelated", "type": "text", "created_at": 1})
assert OLD_DOC != ids()[2] and OLD_FIRST != ids()[0]
erase_items(OLD_FIRST, OLD_DOC)
print(json.dumps([entries(), [OLD_DOC], [OLD_FIRST]]))
""")
        self.assertEqual(out[0], [out[1], out[2]])


# Ends the process partway through the one-off rewrite, as quitting would.
KILL_DURING = """
import os, sys
for i in range(3000):
    db.conn().execute("INSERT INTO utterances (meeting_id, speaker_id, start_time, ts, text) VALUES (1, -1, ?, 1, ?)", (i, f"line {i} " * 20))
db.conn().commit()
step = sys.argv[1] if len(sys.argv) > 1 else STEP
def watch(statement):
    if statement.startswith(step):
        db.conn().set_progress_handler(lambda: os._exit(9), 200)
db.conn().set_trace_callback(watch)
print(json.dumps("started"), flush=True)
erase.clean_up_after_earlier_versions()
os._exit(0)   # not reached: the handler ends the process first
"""


class InterruptTests(unittest.TestCase):
    def test_quitting_during_the_rewrite_loses_nothing(self):
        for step in ("INSERT INTO utterances_fts", "VACUUM"):
            with self.subTest(step=step), tempfile.TemporaryDirectory() as data_dir:
                code = PRELUDE + """
db.execute("INSERT INTO meetings (id, title, started_at, created_at, status) VALUES (1, 'kept', 1, 1, 'done')")
""" + f"STEP = {step!r}\n" + KILL_DURING
                killed = subprocess.run([PY, "-c", code], cwd=ROOT, env={**os.environ, "MC_DATA_DIR": data_dir},
                                        capture_output=True, text=True, timeout=120)
                self.assertEqual(killed.returncode, 9, killed.stderr[-800:])
                out = run(PRELUDE + """
marker = (data / "erased-data-cleared").exists()
sound = db.query_one("PRAGMA integrity_check")["integrity_check"]
count = db.query_one("SELECT COUNT(*) c FROM utterances")["c"]
again = erase.clean_up_after_earlier_versions()
found_again = db.query_one("SELECT COUNT(*) c FROM utterances_fts WHERE utterances_fts MATCH 'line'")["c"]
print(json.dumps([marker, sound, count, again, found_again]))
""", pathlib.Path(data_dir))
                self.assertEqual(out, [False, "ok", 3000, True, 3000])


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
