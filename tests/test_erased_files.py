"""Erasing deletes files in this data folder only, wherever the database says they were.

Each case where another folder exists checks that nothing in it changed.
"""
import ast
import hashlib
import os
import pathlib
import shutil
import tempfile
import unittest

from test_data_layer import ROOT, run

# Every place outside erased_files that removes a file, none of them by a path
# read from the database. A new one has to be looked at and added here.
OTHER_DELETIONS = {
    ("consent.py", "_save"),                  # its own temporary file
    ("db.py", "_remove"),                     # files listed from backups/
    ("llm.py", "save"),                       # its own temporary file
    ("llm.py", "clear"),                      # ai-connection.json
    ("logging_setup.py", "remove_old_logs"),  # app.log*
    ("models.py", "ensure"),                  # downloaded model files
    ("server.py", "context_upload"),          # the upload's temporary file
    ("server.py", "import_archive"),          # the upload's temporary file
    ("speakers.py", "forget_self"),           # speakers/self.npy
    ("textstore.py", "write"),                # its own temporary file, when the write fails
    ("upgrade_backup.py", "keep"),            # its own working folder
    ("upgrade_backup.py", "remove"),          # that folder, and copies listed from backups/
}

# A recorded meeting (two parts) and an uploaded document, both in Recently deleted.
SEED = """
import json, pathlib
from app import config, db, trash
from app.context import files
config.ensure_dirs()
audio = config.DATA_DIR / "audio"
mid = db.insert("meetings", {"title": "t", "started_at": 1, "created_at": 1, "status": "done",
                             "audio_path": str(audio / "meeting-1.wav")})
for part, name in enumerate(("meeting-1.wav", "meeting-1-p1.wav")):
    (audio / name).write_bytes(b"recording " + name.encode())
    db.insert("audio_segments", {"meeting_id": mid, "path": str(audio / name), "start_off": part})
(config.DATA_DIR / "note.txt").write_text("budget notes", encoding="utf-8")
doc = files.add_file(str(config.DATA_DIR / "note.txt"))
(config.DATA_DIR / "note.txt").unlink()
trash.trash_meeting(mid)
trash.trash_context(doc["id"])
print(json.dumps({"doc": pathlib.Path(doc["path"]).name}))
"""

APP = """
import json, os, pathlib, sys
from fastapi.testclient import TestClient
from app import config, db, erased_files, trash
from app.context import files
from app.server import app, pipeline
config.ensure_dirs()
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})

def erase_all():
    left = []
    for kind in ("meeting", "context"):
        left += client.delete(f"/api/trash?kind={kind}").json()["undeleted"]
    return [[e["reason"], pathlib.Path(e["path"]).name] for e in left]

def state():
    return {"trash": len(client.get("/api/trash").json()),
            "listed": [e["reason"] for e in client.get("/api/trash/undeleted").json()["files"]],
            "banner": client.get("/api/status").json()["undeleted"]}
"""
ERASE = APP + "print(json.dumps({'left': erase_all(), **state()}))"


def snapshot(folder):
    """Every file under a folder, links recorded as links."""
    out = {}
    for path in sorted(folder.rglob("*")):
        if path.name.startswith("database.sqlite") or path.is_dir() and not path.is_symlink():
            continue
        out[str(path.relative_to(folder))] = ("link" if path.is_symlink()
                                              else hashlib.sha256(path.read_bytes()).hexdigest())
    return out


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = pathlib.Path(self.tmp.name).resolve()
        self.first, self.second = root / "first", root / "second"
        self.first.mkdir()
        self.doc = run(SEED, self.first)["doc"]
        self.names = ["audio/meeting-1.wav", "audio/meeting-1-p1.wav", f"contexts/{self.doc}"]

    def present(self, folder):
        return [n for n in self.names if os.path.lexists(folder / n)]

    def copy(self):
        shutil.copytree(self.first, self.second)
        return snapshot(self.first)

    def link(self, link, target):
        try:
            link.symlink_to(target, target_is_directory=target.is_dir())
        except OSError:
            self.skipTest("symbolic links are not available")


class FolderTests(Case):
    def test_moved_data_folder(self):
        shutil.move(self.first, self.second)
        out = run(ERASE, self.second)
        self.assertEqual((out["left"], out["trash"], out["banner"]), ([], 0, 0))
        self.assertEqual(self.present(self.second), [])
        self.assertFalse(self.first.exists())

    def test_copied_data_folder_leaves_the_original(self):
        before = self.copy()
        out = run(ERASE, self.second)
        self.assertEqual((out["left"], out["banner"]), ([], 0))
        self.assertEqual(self.present(self.second), [])
        self.assertEqual(snapshot(self.first), before)

    def test_linked_folders_lead_outside_and_are_left_alone(self):
        before = self.copy()
        shutil.rmtree(self.second / "audio")
        self.link(self.second / "audio", self.first / "audio")
        (self.second / "contexts" / self.doc).unlink()
        self.link(self.second / "contexts" / self.doc, self.first / "contexts" / self.doc)
        out = run(ERASE, self.second)
        self.assertEqual(sorted(out["left"]), sorted([["elsewhere", pathlib.Path(n).name] for n in self.names]))
        self.assertEqual(out["banner"], 3)
        self.assertEqual(snapshot(self.first), before)
        self.assertEqual(self.present(self.second), self.names)  # not even the link is removed

    def test_a_data_folder_reached_through_a_link_is_the_data_folder(self):
        self.link(self.second, self.first)
        out = run(ERASE, self.second)
        self.assertEqual(out["left"], [])
        self.assertEqual(self.present(self.first), [])

    def test_dot_dot_in_a_stored_path_does_not_lead_outside(self):
        before = self.copy()
        out = run(APP + f"""
detour = str(config.DATA_DIR / "audio" / ".." / ".." / "first" / "audio" / "meeting-1.wav")
db.execute("UPDATE trash SET files=? WHERE kind='meeting'", (json.dumps([detour]),))
print(json.dumps({{'left': erase_all()}}))
""", self.second)
        self.assertEqual(out["left"], [])
        self.assertFalse((self.second / "audio" / "meeting-1.wav").exists())
        self.assertEqual(snapshot(self.first), before)

    def test_files_of_the_same_name_only_the_one_here_is_deleted(self):
        self.copy()
        for name in self.names:
            (self.first / name).write_bytes(b"something else under the same name")
        before = snapshot(self.first)
        out = run(ERASE, self.second)
        self.assertEqual(out["left"], [])
        self.assertEqual(self.present(self.second), [])
        self.assertEqual(snapshot(self.first), before)

    def test_a_file_found_by_name_that_something_else_uses_is_kept(self):
        before = self.copy()
        out = run(APP + """
mid = db.insert("meetings", {"title": "kept", "started_at": 2, "created_at": 2, "status": "done",
                             "audio_path": str(config.DATA_DIR / "audio" / "meeting-1.wav")})
(config.DATA_DIR / "same.txt").write_text("budget notes", encoding="utf-8")
files.add_file(str(config.DATA_DIR / "same.txt"))   # the same document again, same file name
print(json.dumps({'left': erase_all(), **state()}))
""", self.second)
        self.assertEqual((out["left"], out["banner"]), ([], 0))
        self.assertEqual(self.present(self.second), ["audio/meeting-1.wav", f"contexts/{self.doc}"])
        self.assertEqual(snapshot(self.first), before)

    @unittest.skipIf(getattr(os, "geteuid", lambda: 1)() == 0, "root can delete anything")
    def test_a_file_that_is_in_use_is_reported_and_can_be_retried(self):
        before = self.copy()
        out = run(APP + """
target = config.DATA_DIR / "audio" / "meeting-1.wav"
held = open(target, "rb")                       # Windows refuses to delete an open file
os.chmod(target.parent, 0o500)                  # elsewhere, a read-only folder refuses
try:
    left = erase_all()
    during = state()
    stored = (config.DATA_DIR / "undeleted-files.json").read_text(encoding="utf-8")
finally:
    held.close()
    os.chmod(target.parent, 0o700)
retried = client.post("/api/trash/undeleted/retry").json()["files"]
print(json.dumps({"left": left, "during": during, "stored": stored, "retried": retried, "after": state()}))
""", self.second)
        self.assertIn(["failed", "meeting-1.wav"], out["left"])
        self.assertEqual(out["during"]["trash"], 0)  # the records themselves are erased
        self.assertEqual(out["during"]["banner"], len(out["left"]))
        self.assertNotIn('"t"', out["stored"])  # only paths are remembered, no titles
        self.assertEqual((out["retried"], out["after"]["banner"]), ([], 0))
        self.assertEqual(self.present(self.second), [])
        self.assertEqual(snapshot(self.first), before)


class DeletionCallTests(unittest.TestCase):
    def test_only_erased_files_deletes_by_a_stored_path(self):
        found = set()
        for source in (ROOT / "app").rglob("*.py"):
            if source.name == "erased_files.py":
                continue

            def walk(node, function, name=source.name):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    function = node.name
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    owner = getattr(node.func.value, "id", "")
                    if node.func.attr in ("unlink", "rmdir", "rmtree") or (owner == "os" and node.func.attr == "remove"):
                        found.add((name, function))
                for child in ast.iter_child_nodes(node):
                    walk(child, function)

            walk(ast.parse(source.read_text(encoding="utf-8")), "")
        self.assertEqual(found, OTHER_DELETIONS)


class ReportingTests(Case):
    def test_recorded_elsewhere_and_not_here_is_reported_but_not_touched(self):
        before = self.copy()
        shutil.rmtree(self.second / "audio")
        (self.second / "audio").mkdir()
        out = run(APP + "print(json.dumps({'left': erase_all(), **state()}))", self.second)
        self.assertEqual(sorted(out["left"]), [["elsewhere", "meeting-1-p1.wav"], ["elsewhere", "meeting-1.wav"]])
        self.assertEqual(snapshot(self.first), before)
        # Removed by hand later: the list clears itself. A retry never deletes outside.
        again = run(APP + "print(json.dumps(client.post('/api/trash/undeleted/retry').json()))", self.second)
        self.assertEqual(len(again["files"]), 2)
        self.assertEqual(snapshot(self.first), before)
        shutil.rmtree(self.first / "audio")
        cleared = run(APP + "print(json.dumps(state()))", self.second)
        self.assertEqual((cleared["listed"], cleared["banner"]), ([], 0))

    def test_recorded_elsewhere_and_found_nowhere_is_reported_until_noted(self):
        shutil.move(self.first, self.second)
        (self.second / "audio" / "meeting-1.wav").unlink()
        out = run(APP + """
left = erase_all()
before = state()
client.delete("/api/trash/undeleted")
print(json.dumps({"left": left, "before": before, "after": state()}))
""", self.second)
        self.assertEqual(out["left"], [["missing", "meeting-1.wav"]])
        self.assertEqual(out["before"]["listed"], ["missing"])
        self.assertEqual((out["after"]["listed"], out["after"]["banner"]), ([], 0))

    def test_files_already_gone_from_here_are_not_mentioned(self):
        for name in self.names:
            (self.first / name).unlink()
        out = run(ERASE, self.first)
        self.assertEqual((out["left"], out["trash"], out["banner"]), ([], 0, 0))

    def test_the_automatic_purge_remembers_what_it_could_not_delete(self):
        before = self.copy()
        shutil.rmtree(self.second / "audio")
        (self.second / "audio").mkdir()
        out = run(APP + """
db.execute("UPDATE trash SET deleted_at = 0")
pipeline._clear_expired()
print(json.dumps(state()))
""", self.second)
        self.assertEqual((out["trash"], out["listed"], out["banner"]), (0, ["elsewhere", "elsewhere"], 2))
        self.assertEqual(snapshot(self.first), before)


if __name__ == "__main__":
    unittest.main()
