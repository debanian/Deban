"""The copy kept before 1.0.3 changes data an earlier version wrote."""
import os
import pathlib
import subprocess
import tempfile
import unittest

from test_data_layer import PY, ROOT, run

# Data as an earlier version left it: its tables are today's without the columns
# added since, so the first open by this version alters them.
OLD = """
import json, sqlite3, time
from app import config, db, upgrade_backup
data = config.DATA_DIR
def connect():
    con = sqlite3.connect(data / "database.sqlite")
    con.execute("PRAGMA journal_mode=WAL")
    return con
def fill(con):
    now = time.time()
    con.executescript(db.SCHEMA)
    con.execute("PRAGMA user_version=2")
    con.execute("INSERT INTO speakers (id, name, created_at) VALUES (1, 'デバン', ?)", (now,))
    for mid, title in ((1, "定例会議"), (2, "採用面接")):
        con.execute("INSERT INTO meetings (id, title, started_at, created_at, status) VALUES (?,?,?,?,'done')",
                    (mid, title, now - 600, now))
        con.execute("INSERT INTO utterances (meeting_id, speaker_id, start_time, ts, text) VALUES (?,1,1.0,?,?)",
                    (mid, now, title + "の発言"))
    con.commit()
(data / "config.json").write_text('{"src_lang": "ja", "ui_lang": "zh"}', encoding="utf-8")
(data / "glossary.txt").write_text("デバン\\n", encoding="utf-8")

def columns(path, table="interventions"):
    con = sqlite3.connect(path)
    try:
        return [r[1] for r in con.execute(f"PRAGMA table_info({table})")]
    finally:
        con.close()

def said(path):
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT m.title, u.text FROM meetings m JOIN utterances u ON u.meeting_id = m.id "
                           "ORDER BY m.id").fetchall()
    finally:
        con.close()

def copies():
    return sorted(p.name for p in (data / "backups").glob("before-1.0.3-*"))
"""

SEEDED = OLD + """
con = connect(); fill(con); con.close()
"""

# The start-up as the app runs it, without the model or the background threads.
BOOT = """
import os, threading
upgrade_backup.wait()                # before anything reads the database, as main.py does
from fastapi.testclient import TestClient
from app.server import app, pipeline
client = TestClient(app, base_url="http://127.0.0.1:8765", raise_server_exceptions=False,
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
pipeline.prepare_models = lambda: None
import subprocess
subprocess.Popen = lambda args, **kw: None      # no file manager window while testing
os.startfile = lambda path: None
def boot():
    start, threading.Thread.start = threading.Thread.start, lambda self: None
    try:
        pipeline._boot_guarded()
    finally:
        threading.Thread.start = start
    return pipeline.boot_error
"""

# Old data with the first page of one table or index overwritten.
DAMAGED = SEEDED + """
name = %r
con = connect()
now = time.time()
con.execute("CREATE INDEX by_start ON utterances(start_time)")
con.executemany("INSERT INTO utterances (meeting_id, speaker_id, start_time, ts, text) VALUES (1,1,?,?,?)",
                [(i, now, "長い会議の発言" * 5) for i in range(400)])
con.commit()
page = con.execute("SELECT rootpage FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
size = con.execute("PRAGMA page_size").fetchone()[0]
con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
con.close()
raw = bytearray((data / "database.sqlite").read_bytes())
raw[(page - 1) * size:(page - 1) * size + 64] = bytes(64)
(data / "database.sqlite").write_bytes(raw)
""" + BOOT + """
error = boot()
folder = data / "backups" / copies()[0]
listed = client.get("/api/history")
identical = (folder / "database.sqlite").read_bytes() == bytes(raw)
upgrade_backup.made = None           # the next start looks again
upgrade_backup.attempt()
print(json.dumps({"error": error, "ready": pipeline.ready, "history": listed.status_code,
                  "kept": sorted(p.name for p in folder.iterdir()), "identical": identical,
                  "said": client.get("/api/backups").json()["earlier"]["damaged"], "again": len(copies())}))
"""

# The disk is full until `full` is cleared.
FULL_DISK = """
import shutil, types
real_usage, full = shutil.disk_usage, [True]
shutil.disk_usage = lambda p: types.SimpleNamespace(free=0) if full else real_usage(p)
"""


class UpgradeBackupTests(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(code, pathlib.Path(data_dir))

    def test_the_copy_is_made_before_anything_is_changed(self):
        out = self.run_app(SEEDED + """
before = said(data / "database.sqlite")
upgrade_backup.attempt()             # as the start-up does
db.query("SELECT 1 FROM meetings")   # the first open migrates
folder = data / "backups" / copies()[0]
print(json.dumps({
    "count": len(copies()), "files": sorted(p.name for p in folder.iterdir()),
    "old_shape": "ask_native" not in columns(folder / "database.sqlite"),
    "migrated": "ask_native" in columns(data / "database.sqlite"),
    "same": said(folder / "database.sqlite") == before and len(before) == 2,
    "settings_before": json.loads((folder / "config.json").read_text(encoding="utf-8")),
    "settings_after": json.loads((data / "config.json").read_text(encoding="utf-8")),
}))
""")
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["files"], ["config.json", "database.sqlite", "glossary.txt"])
        self.assertTrue(out["old_shape"] and out["migrated"] and out["same"])
        # Copied before this version wrote the old default down.
        self.assertNotIn("record_audio", out["settings_before"])
        self.assertTrue(out["settings_after"]["record_audio"])

    def test_the_meeting_index_is_added_after_the_copy_and_the_version_stays(self):
        out = self.run_app(SEEDED + """
def indexes(path):
    con = sqlite3.connect(path)
    try:
        return [r[1] for r in con.execute("PRAGMA index_list(utterances)")], con.execute("PRAGMA user_version").fetchone()[0]
    finally:
        con.close()
db.query("SELECT 1 FROM meetings")
plan = [r["detail"] for r in db.query("EXPLAIN QUERY PLAN SELECT COUNT(*) FROM utterances WHERE meeting_id=?", (1,))]
print(json.dumps({"now": indexes(data / "database.sqlite"), "copy": indexes(data / "backups" / copies()[0] / "database.sqlite"),
                  "plan": " ".join(plan)}))
""")
        self.assertIn("idx_utterances_meeting", out["now"][0])
        self.assertNotIn("idx_utterances_meeting", out["copy"][0])
        self.assertEqual([out["now"][1], out["copy"][1]], [2, 2])
        self.assertIn("idx_utterances_meeting", out["plan"])

    def test_what_is_still_in_the_write_ahead_log_is_copied(self):
        out = self.run_app(OLD + """
con = connect()
con.execute("PRAGMA wal_autocheckpoint=0")
fill(con)   # left open: nothing has reached the database file itself
log_size = (data / "database.sqlite-wal").stat().st_size
upgrade_backup.attempt()
folder = data / "backups" / copies()[0]
print(json.dumps({"log": log_size > 0, "said": said(folder / "database.sqlite")}))
""")
        self.assertTrue(out["log"])
        self.assertEqual([title for title, _ in out["said"]], ["定例会議", "採用面接"])

    def test_one_copy_only_and_none_for_a_new_installation(self):
        with tempfile.TemporaryDirectory() as data_dir:
            fresh = """
import json
from app import config, db
db.query("SELECT 1 FROM meetings")
print(json.dumps(sorted(p.name for p in (config.DATA_DIR / "backups").glob("*"))))
"""
            for _ in range(2):
                self.assertEqual(run(fresh, pathlib.Path(data_dir)), [])
        with tempfile.TemporaryDirectory() as data_dir:
            run(SEEDED + "db.query('SELECT 1 FROM meetings'); print('{}')", pathlib.Path(data_dir))
            again = run("""
import json
from app import config, db
db.query("SELECT 1 FROM meetings")
print(json.dumps(len(list((config.DATA_DIR / "backups").glob("before-1.0.3-*")))))
""", pathlib.Path(data_dir))
            self.assertEqual(again, 1)

    def test_a_failed_copy_changes_nothing_and_can_be_retried(self):
        out = self.run_app(FULL_DISK + SEEDED + """
import subprocess
opened = []
def keep_still():
    return {p.name: p.read_bytes() for p in data.iterdir() if p.is_file()}
before = keep_still()
upgrade_backup.attempt()
from fastapi.testclient import TestClient
from app.server import app, pipeline
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
started = []
pipeline.boot = lambda: started.append(1)
pipeline._boot_guarded()
error = client.get("/api/status").json()["boot_error"]
# What the page does as soon as it opens.
shown_language = client.post("/api/settings", json={"ui_lang": "ja"}).json()["ui_lang"]
client.post("/api/desktop/onboarding", json={})
still = client.post("/api/boot/retry").json()["boot_error"]
subprocess.Popen = lambda args, **kw: opened.append(args)
import os
os.startfile = opened.append
anyone = TestClient(app, base_url="http://127.0.0.1:8765")
refused = [anyone.post("/api/boot/retry").status_code, anyone.post("/api/boot/open-data-folder").status_code,
           len(opened)]
shown = client.post("/api/boot/open-data-folder").status_code
unchanged = keep_still() == before
left = sorted(p.name for p in (data / "backups").glob("*"))
full.clear()
retried = client.post("/api/boot/retry").json()["boot_error"]
print(json.dumps({
    "error": error, "shown_language": shown_language, "still": still["code"], "shown": shown, "opened": len(opened), "unchanged": unchanged,
    "left": left, "retried": retried, "started": len(started), "count": len(copies()),
    "known": list(pipeline.speakers.names.values()), "refused": refused,
    "after": client.post("/api/boot/open-data-folder").status_code,
}))
""")
        self.assertEqual([out["error"]["code"], out["error"]["reason"]], ["backup_failed", "space"])
        self.assertGreater(out["error"]["need"], 100 * 1024 * 1024)
        self.assertEqual(out["still"], "backup_failed")
        self.assertEqual(out["shown_language"], "ja")   # in this run only: the file is unchanged
        self.assertEqual([out["shown"], out["opened"], out["after"]], [200, 1, 404])
        self.assertEqual(out["refused"], [401, 401, 0])
        self.assertTrue(out["unchanged"])   # database, settings: byte for byte; nothing new beside them
        self.assertEqual(out["left"], [])
        self.assertIsNone(out["retried"])
        self.assertEqual([out["started"], out["count"], out["known"]], [1, 1, ["デバン"]])

    def test_the_start_up_keeps_old_logs_when_the_copy_fails(self):
        out = self.run_app(FULL_DISK + SEEDED + """
import main, uvicorn
(data / "app.log").write_text("earlier line\\n", encoding="utf-8")
before = (data / "database.sqlite").read_bytes()
def serve(*args, **kwargs):          # stands for the running service, until the start-up has ended
    from app.pipeline import pipeline
    for _ in range(600):
        if pipeline.boot_error:
            return
        time.sleep(0.05)
uvicorn.Server.run = lambda self: serve()
import socket
socket.socket.connect_ex = lambda self, address: 1
main.main()
log = (data / "app.log").read_text(encoding="utf-8")
print(json.dumps({"kept": log.startswith("earlier line"), "said": "could not keep a copy" in log,
                  "marker": (data / "logs-cleared").exists(),
                  "defaults": (data / "defaults.json").exists(),
                  "unchanged": (data / "database.sqlite").read_bytes() == before}))
""")
        self.assertEqual(out, {"kept": True, "said": True, "marker": False, "defaults": False, "unchanged": True})

    def test_the_service_answers_while_the_copy_is_made(self):
        out = self.run_app(SEEDED + """
import threading
real_keep, go = upgrade_backup.keep, threading.Event()
def slow_keep():
    go.wait(60)
    return real_keep()
upgrade_backup.keep = slow_keep
(data / "app.log").write_text("earlier line\\n", encoding="utf-8")
before = (data / "database.sqlite").read_bytes()
upgrade_backup.wait()                # as the start-up does when there is something to copy
from fastapi.testclient import TestClient
from app.server import app, pipeline
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
pipeline._boot = lambda: None
boot = threading.Thread(target=pipeline._boot_guarded)
boot.start()
while client.get("/api/status").json()["upgrading_since"] is None:
    time.sleep(0.05)
try:
    db.query("SELECT 1 FROM meetings")
    refused = None
except upgrade_backup.BackupFailed as error:
    refused = error.reason
during = {"untouched": (data / "database.sqlite").read_bytes() == before,
          "log": (data / "app.log").read_text(encoding="utf-8"), "record_audio": config.get("record_audio")}
go.set()
boot.join(60)
status = client.get("/api/status").json()
print(json.dumps({"refused": refused, "during": during, "since": status["upgrading_since"], "error": status["boot_error"],
                  "record_audio": config.get("record_audio"), "known": list(pipeline.speakers.names.values()),
                  "old_log": (data / "app.log").exists(), "marker": (data / "logs-cleared").exists(),
                  "count": len(copies())}))
""")
        self.assertEqual(out["refused"], "busy")
        self.assertEqual(out["during"], {"untouched": True, "log": "earlier line\n", "record_audio": False})
        self.assertEqual([out["since"], out["error"], out["record_audio"], out["known"]], [None, None, True, ["デバン"]])
        self.assertEqual([out["old_log"], out["marker"], out["count"]], [False, True, 1])

    def test_a_copy_cut_off_half_way_is_cleared_away_and_made_again(self):
        with tempfile.TemporaryDirectory() as data_dir:
            data = pathlib.Path(data_dir)
            run(SEEDED + "print('{}')", data)
            before = (data / "database.sqlite").read_bytes()
            # The process is killed once the database is in the working folder.
            killed = subprocess.run([PY, "-c", """
import os, shutil
from app import upgrade_backup
def die(*args):
    os.kill(os.getpid(), 9)
upgrade_backup._counts = die
upgrade_backup.attempt()
"""], cwd=ROOT, env={**os.environ, "MC_DATA_DIR": str(data)}, capture_output=True, timeout=60)
            self.assertNotEqual(killed.returncode, 0)
            self.assertEqual([p.name for p in (data / "backups").glob("*")], [".before-upgrade-work"])
            self.assertTrue(list((data / "backups" / ".before-upgrade-work").glob("database.sqlite*")))
            self.assertEqual((data / "database.sqlite").read_bytes(), before)
            out = run(OLD + """
upgrade_backup.attempt()
print(json.dumps({"left": sorted(p.name for p in (data / "backups").glob("*")),
                  "said": len(said(data / "backups" / copies()[0] / "database.sqlite"))}))
""", data)
            self.assertEqual([len(out["left"]), out["said"]], [1, 2])
            self.assertTrue(out["left"][0].startswith("before-1.0.3-"))

    def test_damaged_data_is_kept_byte_for_byte_and_the_app_starts(self):
        # The page a table or index starts on is overwritten.
        for name, history in (("by_start", 200), ("utterances", 500), ("speakers", 500)):
            with self.subTest(damaged=name):
                out = self.run_app(DAMAGED % name)
                self.assertEqual(out["error"], None, out)
                self.assertTrue(out["ready"])
                self.assertEqual(out["kept"], ["config.json", "copied-as-is", "database.sqlite", "glossary.txt"])
                self.assertTrue(out["identical"])
                self.assertTrue(out["said"])
                self.assertEqual(out["history"], history, out)
                self.assertEqual(out["again"], 1)   # one copy, however often it is looked at

    def test_data_the_app_cannot_work_with_is_not_opened(self):
        # The end of the file cut off, less than a page left, the list of tables
        # or the meetings unreadable.
        for case in ("tail", "half a page", "list of tables", "meetings"):
            with self.subTest(case):
                out = self.run_app(SEEDED + """
con = connect()
now = time.time()
con.executemany("INSERT INTO utterances (meeting_id, speaker_id, start_time, ts, text) VALUES (1,1,?,?,?)",
                [(i, now, "長い会議の発言" * 5) for i in range(400)])
con.commit()
page = con.execute("SELECT rootpage FROM sqlite_master WHERE name='meetings'").fetchone()[0]
size = con.execute("PRAGMA page_size").fetchone()[0]
con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
con.close()
database = data / "database.sqlite"
good = database.read_bytes()
at = (page - 1) * size
broken = {"tail": good[:len(good) * 7 // 10], "half a page": good[:size // 2],
          "list of tables": good[:100] + bytes(400) + good[500:],
          "meetings": good[:at] + bytes(64) + good[at + 64:]}[%r]
database.write_bytes(broken)
""" % case + BOOT + """
error = boot()
folder = data / "backups" / copies()[0]
print(json.dumps({"code": (error or {}).get("code"), "damaged": (error or {}).get("damaged"), "ready": pipeline.ready,
                  "shown": client.post("/api/boot/open-data-folder").status_code,
                  "unchanged": database.read_bytes() == broken,
                  "identical": (folder / "database.sqlite").read_bytes() == broken, "count": len(copies())}))
""")
                self.assertEqual(out, {"code": "db_error", "damaged": True, "ready": False, "shown": 200,
                                       "unchanged": True, "identical": True, "count": 1})

    def test_what_is_not_a_database_at_all_is_left_alone_and_said(self):
        out = self.run_app(OLD + BOOT + """
garbage = b"not a database at all " * 500
(data / "database.sqlite").write_bytes(garbage)
error = boot()
folder = data / "backups" / copies()[0]
print(json.dumps({"code": error["code"], "damaged": error.get("damaged"),
                  "shown": client.post("/api/boot/open-data-folder").status_code,
                  "unchanged": (data / "database.sqlite").read_bytes() == garbage,
                  "identical": (folder / "database.sqlite").read_bytes() == garbage}))
""")
        self.assertEqual(out, {"code": "db_error", "damaged": True, "shown": 200, "unchanged": True, "identical": True})

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0), "needs file permissions")
    def test_a_file_that_cannot_be_read_stops_on_the_failure_screen(self):
        out = self.run_app(SEEDED + BOOT + """
import os
database = data / "database.sqlite"
before = database.read_bytes()
database.chmod(0)
error = boot()
database.chmod(0o600)
print(json.dumps({"code": error["code"], "reason": error["reason"], "unchanged": database.read_bytes() == before,
                  "left": sorted(p.name for p in (data / "backups").glob("*"))}))
""")
        self.assertEqual(out, {"code": "backup_failed", "reason": "copy", "unchanged": True, "left": []})

    def test_trouble_with_the_disk_is_not_taken_for_damage(self):
        out = self.run_app(SEEDED + """
def full(db):
    error = sqlite3.OperationalError("database or disk is full")
    error.sqlite_errorname = "SQLITE_FULL"
    raise error
upgrade_backup._counts = full
ok = upgrade_backup.attempt()
print(json.dumps({"ok": ok, "reason": upgrade_backup.failure.reason, "damaged": upgrade_backup.data_is_damaged(),
                  "left": sorted(p.name for p in (data / "backups").glob("*"))}))
""")
        self.assertEqual(out, {"ok": False, "reason": "copy", "damaged": False, "left": []})

    def test_it_stays_until_the_user_deletes_it_and_erasing_says_so(self):
        out = self.run_app(SEEDED + """
from fastapi.testclient import TestClient
from app.server import app
from app import trash
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
held = lambda query="": client.get("/api/trash/in-earlier-copy?" + query).json()["held"]
client.get("/api/backups")
db.query("SELECT 1 FROM meetings")
later = db.insert("meetings", {"title": "after", "started_at": time.time(), "created_at": time.time(), "status": "done"})
trash.trash_meeting(later)
new_only = held("kind=meeting")
trash.trash_meeting(1)
tid = {r["ref_id"]: r["id"] for r in client.get("/api/trash").json()}
answers = [held(f"tid={tid[1]}"), held(f"tid={tid[later]}"), held("kind=meeting"), held("kind=context")]
client.post("/api/backups/keep-newest")
summary = client.get("/api/backups").json()["earlier"]
after = client.post("/api/backups/delete").json()
print(json.dumps({"new_only": new_only, "answers": answers, "summary": summary,
                  "after": after["earlier"], "failed": after["failed"], "left": copies(),
                  "held_after": held(f"tid={tid[1]}")}))
""")
        self.assertFalse(out["new_only"])
        self.assertEqual(out["answers"], [True, False, True, False])
        self.assertEqual(out["summary"]["count"], 1)
        self.assertGreater(out["summary"]["bytes"], 0)
        self.assertEqual([out["after"], out["failed"], out["left"]], [{"count": 0, "bytes": 0, "damaged": False}, 0, []])
        self.assertFalse(out["held_after"])


if __name__ == "__main__":
    unittest.main()
