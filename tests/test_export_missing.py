"""A backup made after the data folder was moved or copied still holds the
recordings and documents, and says so when a file is really gone."""
import json
import os
import pathlib
import shutil
import tempfile
import unittest
import zipfile

from test_data_layer import run

# A meeting recorded in two parts, with one uploaded document.
SEED = """
import json, pathlib
from app import config, db
from app.context import files
config.ensure_dirs()
audio = config.DATA_DIR / "audio"
mid = db.insert("meetings", {"title": "budget", "started_at": 1, "created_at": 1, "status": "done",
                             "audio_path": str(audio / "meeting-1.wav")})
for part, name in enumerate(("meeting-1.wav", "meeting-1-p1.wav")):
    (audio / name).write_bytes(b"recording " + name.encode())
    db.insert("audio_segments", {"meeting_id": mid, "path": str(audio / name), "start_off": part})
(config.DATA_DIR / "note.txt").write_text("budget notes", encoding="utf-8")
doc = files.add_file(str(config.DATA_DIR / "note.txt"))
db.execute("INSERT INTO meeting_contexts (meeting_id, context_id, name) VALUES (?,?,?)", (mid, doc["id"], "note.txt"))
print(json.dumps({"doc": pathlib.Path(doc["path"]).name}))
"""

EXPORT = """
import json, pathlib
from fastapi.testclient import TestClient
from app import config, exporter
from app.server import app
refused = TestClient(app, base_url="http://127.0.0.1:8765").get("/api/export/missing").status_code
assert refused == 401, refused
asked = TestClient(app, base_url="http://127.0.0.1:8765",
                   headers={"Authorization": "Bearer " + __import__("app.access").access.token()}).get("/api/export/missing")
result = exporter.export_archive(pathlib.Path(%r))
print(json.dumps({"asked": asked.json(), "result": result}))
"""

IMPORT = """
import json, pathlib
from app import db, exporter
summaries = [exporter.import_archive(pathlib.Path(p)) for p in %r]
paths = [r["path"] for r in db.query("SELECT path FROM audio_segments ORDER BY id")]
paths += [r["path"] for r in db.query("SELECT path FROM contexts ORDER BY id") if r["path"]]
print(json.dumps({"summaries": summaries, "files": [pathlib.Path(p).read_text() for p in paths]}))
"""

NOTHING = {"recordings": 0, "documents": 0, "meetings": []}
EVERYTHING = ["recording meeting-1.wav", "recording meeting-1-p1.wav", "budget notes"]


class MovedFolderTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = pathlib.Path(temp.name)
        self.old, self.new = self.tmp / "old", self.tmp / "new"
        self.old.mkdir()
        self.doc = run(SEED, self.old)["doc"]

    def export(self, data, name="backup.deban"):
        archive = self.tmp / name
        out = run(EXPORT % str(archive), data)
        with zipfile.ZipFile(archive) as z:
            manifest = json.loads(z.read("manifest.json"))
            stored = sorted(n for n in z.namelist() if n.startswith(("recordings/", "contexts/files/")))
        self.assertEqual(manifest["missing"], out["result"]["missing"])
        self.assertEqual(out["asked"], out["result"]["missing"])
        return str(archive), manifest, stored

    def load(self, *archives, into="other"):
        (self.tmp / into).mkdir()
        return run(IMPORT % list(archives), self.tmp / into)

    def assert_complete(self, data):
        archive, manifest, stored = self.export(data)
        self.assertEqual(manifest["missing"], NOTHING)
        self.assertEqual(len(stored), 3, stored)
        out = self.load(archive)
        summary = out["summaries"][0]
        self.assertEqual(out["files"], EVERYTHING)
        self.assertEqual(summary["found"], {"meetings": 1, "recordings": 2, "contexts": 1})
        self.assertEqual(summary["archive"], summary["found"])
        self.assertFalse(summary["mismatch"])
        self.assertEqual(summary["missing"], NOTHING)

    def test_folder_moved(self):
        self.old.rename(self.new)
        self.assert_complete(self.new)

    def test_folder_copied_and_the_old_one_deleted(self):
        shutil.copytree(self.old, self.new)
        shutil.rmtree(self.old)
        self.assert_complete(self.new)

    def test_files_really_gone(self):
        self.old.rename(self.new)
        full, _, _ = self.export(self.new, "full.deban")
        (self.new / "audio" / "meeting-1-p1.wav").unlink()
        (self.new / "contexts" / self.doc).unlink()
        archive, manifest, stored = self.export(self.new)
        missing = {"recordings": 1, "documents": 1, "meetings": ["budget"]}
        self.assertEqual(manifest["missing"], missing)
        self.assertEqual(len(stored), 1, stored)

        summary = self.load(archive)["summaries"][0]
        self.assertEqual(summary["missing"], missing)
        self.assertEqual(summary["found"], {"meetings": 1, "recordings": 1, "contexts": 1})
        self.assertFalse(summary["mismatch"])  # it holds what it says it holds

        # A complete backup imported afterwards skips the meeting and adds no
        # recording to it, so it has to say that the numbers differ.
        again = self.load(archive, full, into="twice")["summaries"][1]
        self.assertEqual(again["skipped"], 1)
        self.assertEqual(again["found"], {"meetings": 1, "recordings": 1, "contexts": 0})
        self.assertTrue(again["mismatch"])

    def test_archive_that_holds_less_than_it_lists(self):
        archive, _, stored = self.export(self.old)
        short = self.tmp / "short.deban"
        with zipfile.ZipFile(archive) as src, zipfile.ZipFile(short, "w") as out:
            for n in src.namelist():
                if n != stored[-1]:
                    out.writestr(n, src.read(n))
        self.assertTrue(self.load(str(short))["summaries"][0]["mismatch"])

    def test_a_list_of_missing_files_that_cannot_be_read_does_not_stop_an_import(self):
        archive, manifest, _ = self.export(self.old)
        broken = ({"missing": {"recordings": "lots", "documents": 0, "meetings": []}},
                  {"missing": {"recordings": [1], "documents": 0, "meetings": []}},
                  {"missing": {"recordings": 1, "documents": 0, "meetings": 5}},
                  {"missing": {"recordings": float("inf")}}, {"missing": ["budget"]}, {"counts": [3]})
        for number, change in enumerate(broken):
            damaged = self.tmp / f"damaged-{number}.deban"
            with zipfile.ZipFile(archive) as src, zipfile.ZipFile(damaged, "w") as out:
                for n in src.namelist():
                    text = json.dumps({**manifest, **change}) if n == "manifest.json" else src.read(n)
                    out.writestr(n, text)
            summary = self.load(str(damaged), into=f"damaged-{number}")["summaries"][0]
            self.assertEqual((summary["meetings"], summary["errors"]), (1, []), change)
            self.assertEqual("missing" in summary, "missing" not in change, change)

    def test_a_missing_document_names_its_meeting_and_no_file(self):
        (self.old / "contexts" / self.doc).unlink()
        _, manifest, _ = self.export(self.old)
        self.assertEqual(manifest["missing"], {"recordings": 0, "documents": 1, "meetings": ["budget"]})
        self.assertNotIn("note", json.dumps(manifest["missing"]))
        self.assertNotIn(self.doc, json.dumps(manifest["missing"]))

    @unittest.skipIf(os.name == "nt", "symbolic links need extra rights on Windows")
    def test_finding_by_name_stays_in_the_data_folder(self):
        outside = self.tmp / "outside.wav"
        outside.write_bytes(b"not ours")
        self.old.rename(self.new)
        linked = self.new / "audio" / "meeting-1.wav"
        linked.unlink()
        linked.symlink_to(outside)
        _, manifest, stored = self.export(self.new)
        self.assertEqual(manifest["missing"]["recordings"], 1)
        self.assertEqual(len(stored), 2, stored)


if __name__ == "__main__":
    unittest.main()
