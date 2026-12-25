import pathlib
import tempfile
import unittest

from test_data_layer import run

# Real database files in a temporary data directory: four copies made before an
# upgrade, two periodic ones and a file of the user's own.
SEED = """
import json, pathlib
from app import config, db
backups = config.DATA_DIR / "backups"
db.conn()
backups.mkdir(parents=True, exist_ok=True)
for name in ("pre-migrate-v0-20260101-000000", "pre-migrate-v1-20260301-000000",
             "pre-migrate-v10-20260201-000000", "pre-migrate-v2-20260401-000000",
             "db-20260501-0000", "db-20260502-0000"):
    (backups / (name + ".sqlite")).write_bytes(b"x" * 100)
(backups / "my-own-copy.sqlite").write_bytes(b"mine")

def names():
    return sorted(p.name for p in backups.iterdir())

def upgrade():
    db.conn().execute("PRAGMA user_version = 1")
    db.conn().commit()
    db._conn.close()
    db._conn = None
    db.conn()
"""

NEWEST = ["pre-migrate-v1-20260301-000000.sqlite", "pre-migrate-v2-20260401-000000.sqlite"]


class BackupTests(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(SEED + code, pathlib.Path(data_dir))

    def test_nothing_is_removed_before_the_user_agrees(self):
        out = self.run_app("""
before = names()
upgrade()
db.prune_upgrade_backups()
added = sorted(set(names()) - set(before))
print(json.dumps({"kept": set(before) <= set(names()), "added": added, "summary": db.backup_summary()}))
""")
        self.assertTrue(out["kept"])
        self.assertEqual(len(out["added"]), 1)  # the copy made before this upgrade
        self.assertEqual(out["summary"]["upgrade"]["count"], 5)
        self.assertFalse(out["summary"]["cleanup_agreed"])

    def test_agreeing_keeps_the_newest_two_and_later_upgrades_stay_at_two(self):
        out = self.run_app("""
from fastapi.testclient import TestClient
from app.server import app
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
start = client.get("/api/backups").json()
after = client.post("/api/backups/keep-newest").json()
kept = names()
upgrade()
print(json.dumps({"start": start, "after": after, "kept": kept, "later": names()}))
""")
        self.assertEqual(out["start"]["upgrade"], {"count": 4, "bytes": 400})
        self.assertEqual(out["start"]["periodic"], {"count": 2, "bytes": 200})
        self.assertEqual([out["after"]["upgrade"]["count"], out["after"]["failed"]], [2, 0])
        self.assertTrue(out["after"]["cleanup_agreed"])
        # By the time they were made, not by name: v10 is older than v1 here.
        self.assertEqual([n for n in out["kept"] if n.startswith("pre-")], NEWEST)
        later = [n for n in out["later"] if n.startswith("pre-")]
        self.assertEqual(len(later), 2)
        self.assertIn(NEWEST[1], later)
        self.assertNotIn(NEWEST[0], later)

    def test_delete_removes_only_the_automatic_copies(self):
        out = self.run_app("""
from fastapi.testclient import TestClient
from app.server import app
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
after = client.post("/api/backups/delete").json()
print(json.dumps({"after": after, "left": names(), "database": (config.DATA_DIR / "database.sqlite").exists()}))
""")
        self.assertEqual(out["left"], ["my-own-copy.sqlite"])
        self.assertTrue(out["database"])
        self.assertEqual([out["after"]["periodic"]["count"], out["after"]["upgrade"]["count"], out["after"]["failed"]], [0, 0, 0])
        self.assertFalse(out["after"]["cleanup_agreed"])  # deleting is not agreeing to automatic removal

    def test_the_periodic_copies_still_rotate(self):
        out = self.run_app("""
for i in range(15):
    (backups / f"db-20250101-{i:04d}.sqlite").write_bytes(b"x")
db.backup()
print(json.dumps([db.backup_summary()["periodic"]["count"], db.backup_summary()["upgrade"]["count"]]))
""")
        self.assertEqual(out, [10, 4])


if __name__ == "__main__":
    unittest.main()
