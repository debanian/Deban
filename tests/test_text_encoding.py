"""The glossary and the profile: written as UTF-8, older files still read, nothing written over."""
import pathlib
import sys
import tempfile
import unittest

from test_data_layer import run

# What people type: Simplified Chinese, Japanese, and Chinese or Japanese mixed with English.
TERMS = ["数据库迁移预算评审", "稟議書の確認・髙橋さん", "Q3 roadmap 评审 / デプロイ手順"]
PROFILE = {"name": "髙橋 Ken 张伟", "role": "项目经理／プロジェクト担当",
           "expertise": ["数据库", "認証基盤", "API 设计"], "responsibilities": ["经费报销", "リリース判定"]}

PRELUDE = """
import json, locale, pathlib
from app import config
from app.context import glossary, profile, textstore
config.ensure_dirs()
G, P = config.DATA_DIR / "glossary.txt", config.DATA_DIR / "profile.yaml"
def system(encoding):
    locale.getencoding = lambda: encoding
def client():
    from fastapi.testclient import TestClient
    from app.server import app
    return TestClient(app, base_url="http://127.0.0.1:8765",
                      headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
def leftovers():
    return sorted(p.name for p in config.DATA_DIR.glob("*.tmp"))
"""


class Case(unittest.TestCase):
    def run_app(self, code, data_dir=None):
        with tempfile.TemporaryDirectory() as temporary:
            # PYTHONUTF8=0: the system's own encoding, as the desktop app has it.
            return run(PRELUDE + code, pathlib.Path(data_dir or temporary), env={"PYTHONUTF8": "0"})


class SaveAndReopenTests(Case):
    def test_what_is_saved_is_read_back_by_the_next_start(self):
        """Real on each system, without pretending: on Windows the system encoding is not UTF-8."""
        with tempfile.TemporaryDirectory() as data_dir:
            self.run_app(f"""
glossary.save({TERMS!r})
profile.save({PROFILE!r})
print(json.dumps(True))
""", data_dir)
            out = self.run_app("""
G.read_bytes().decode("utf-8"), P.read_bytes().decode("utf-8")
profile.save({"style": {"concise": 1}})  # a later partial save keeps the rest
p = profile.load()
print(json.dumps({"terms": glossary.load(), "profile": {k: p[k] for k in ("name", "role", "expertise", "responsibilities")},
                  "system": locale.getencoding(), "leftovers": leftovers()}))
""", data_dir)
        print(f"system encoding: {out['system']}", file=sys.stderr)
        self.assertEqual(out["terms"], TERMS)
        self.assertEqual(out["profile"], PROFILE)
        self.assertEqual(out["leftovers"], [])


class EarlierFileTests(Case):
    def test_files_in_the_system_encoding_are_read_unchanged_and_kept_on_the_next_save(self):
        cases = {"cp932": ["稟議書", "髙橋さん", "①デプロイ手順 (deploy)"],   # Japanese Windows
                 "cp936": ["数据库迁移", "预算评审 Q3"],                       # Chinese Windows
                 "cp1252": ["Müller", "résumé – review"]}                     # English Windows
        for encoding, terms in cases.items():
            with self.subTest(encoding=encoding):
                out = self.run_app(f"""
system({encoding!r})
terms = {terms!r}
old_terms = "\\r\\n".join(terms).encode({encoding!r})
old_profile = ("name: " + terms[0] + "\\r\\nexpertise:\\r\\n- " + terms[1] + "\\r\\n").encode({encoding!r})
G.write_bytes(old_terms); P.write_bytes(old_profile)
read = [glossary.load(), profile.load()["name"], profile.load()["expertise"]]
untouched = G.read_bytes() == old_terms and P.read_bytes() == old_profile
glossary.save(glossary.load() + ["新增 term"])
profile.save({{"role": "进行管理"}})
print(json.dumps({{"read": read, "untouched": untouched,
                  "after": [G.read_bytes().decode("utf-8").splitlines(), profile.load()["name"], profile.load()["expertise"]]}}))
""")
                self.assertEqual(out["read"], [terms, terms[0], [terms[1]]])
                self.assertTrue(out["untouched"])
                self.assertEqual(out["after"], [terms + ["新增 term"], terms[0], [terms[1]]])

    def test_a_utf8_file_with_a_byte_order_mark_is_read(self):
        out = self.run_app("""
system("cp932")
G.write_bytes("\\ufeff数据库\\nAPI".encode("utf-8"))
print(json.dumps(glossary.load()))
""")
        self.assertEqual(out, ["数据库", "API"])


class UnreadableTests(Case):
    def test_an_unreadable_file_is_reported_and_never_written_over(self):
        out = self.run_app("""
system("ascii")  # neither UTF-8 nor the system encoding reads these
bad = {G: b"\\xfd\\xfe\\xff", P: b"name: [never closed"}
for path, data in bad.items():
    path.write_bytes(data)
c = client()
class AI:
    available = True
    def chat_json(self, *a, **k): raise AssertionError("asked")
profile.expand_keywords(AI())
result = {"get": [c.get("/api/glossary").json(), c.get("/api/profile").json()["unreadable"]],
          "put": [c.put("/api/glossary", json=["x"]).status_code, c.put("/api/profile", json={"name": "x"}).status_code],
          "kept": [path.read_bytes() == data for path, data in bad.items()],
          "paths": [str(G), str(P)], "leftovers": leftovers()}
print(json.dumps(result))
""")
        glossary_path, profile_path = out["paths"]
        self.assertEqual(out["get"], [{"unreadable": glossary_path}, profile_path])
        self.assertEqual(out["put"], [409, 409])
        self.assertEqual(out["kept"], [True, True])
        self.assertEqual(out["leftovers"], [])

    def test_a_file_full_of_zero_bytes_is_not_taken_for_text(self):
        out = self.run_app("""
system("cp1252")
G.write_bytes("term".encode("utf-16"))
print(json.dumps([glossary.load(), glossary.unreadable() == str(G)]))
""")
        self.assertEqual(out, [[], True])

    def test_a_failed_write_leaves_no_copy_behind(self):
        """The temporary file holds the user's names and terms."""
        out = self.run_app("""
import os
glossary.save(["旧的术语"])
profile.save({"name": "原来的名字"})
def fail(*a):
    raise OSError("disk full")
def stop(*a):
    raise KeyboardInterrupt
left = []
for step, broken in (("fsync", fail), ("replace", fail), ("fsync", stop)):
    real = getattr(os, step)
    setattr(os, step, broken)
    for write in (lambda: glossary.save(["新的术语"]), lambda: profile.save({"name": "新的名字"})):
        try:
            write()
            left.append("no error")
        except (OSError, KeyboardInterrupt):
            left += leftovers()
    setattr(os, step, real)
print(json.dumps([left, glossary.load(), profile.load()["name"]]))
""")
        self.assertEqual(out, [[], ["旧的术语"], "原来的名字"])

    def test_a_write_cut_short_leaves_the_old_file(self):
        out = self.run_app("""
import os
real = os.fsync
glossary.save(["旧的术语"])
profile.save({"name": "原来的名字"})
before = [G.read_bytes(), P.read_bytes()]
def fail(*a):
    raise OSError("disk full")
os.fsync = fail
failed = 0
for write in (lambda: glossary.save(["新的"]), lambda: profile.save({"name": "新的"})):
    try:
        write()
    except OSError:
        failed += 1
kept = [G.read_bytes(), P.read_bytes()] == before
os.fsync = real
glossary.save(["新的"])
profile.save({"name": "新的"})
print(json.dumps([failed, kept, glossary.load(), profile.load()["name"], leftovers()]))
""")
        self.assertEqual(out, [2, True, ["新的"], "新的", []])


if __name__ == "__main__":
    unittest.main()
