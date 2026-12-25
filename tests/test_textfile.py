"""Uploaded text files: Japanese and Chinese encodings, and never storing garbled text."""
import pathlib
import tempfile
import unittest

from test_data_layer import run
from app.context import textfile

JAPANESE = [
    "来週の定例会議の資料です。予算は前年比で一割増を想定しています。",
    "会議資料",
    "第三四半期売上報告\n営業部長\n予算案承認事項",
    "マーケティング・キャンペーン",
    "出席: 渡邊 齋藤 濱田 廣瀬",
    "髙橋、﨑山①②㈱",
    "APIとSDKの接続はQAが金曜までに確認。",
    "Owner: 佐藤 (backend), 鈴木 (support). Ship on Friday.",
]
CHINESE = [
    "下周例会的资料。预算预计比去年增加一成，请大家确认。",
    "会议资料",
    "第三季度销售报告 营业部长 预算审批事项",
    "下週例會的資料。預算預計比去年增加一成，請大家確認。",
    "张鑫喆、王玥旻、赵翀、李婧",
    "螺栓 垫圈 法兰 轴承 齿轮 阀门 泵体 密封圈 滤芯 传感器",
    "请用API和SDK做对接，QA在周五前回归。",
    "Owner: 王磊 (backend), 张婷 (support). Ship on Friday.",
]


class DecodeTests(unittest.TestCase):
    def same(self, texts, encoding):
        for text in texts:
            with self.subTest(text=text, encoding=encoding):
                self.assertEqual(textfile.decode(text.encode(encoding)), text)

    def refused(self, data):
        with self.assertRaisesRegex(ValueError, textfile.UNREADABLE):
            textfile.decode(data)

    def test_japanese_shift_jis_is_not_read_as_chinese(self):
        self.same(JAPANESE, "cp932")

    def test_chinese_gb18030_is_not_read_as_japanese(self):
        self.same(CHINESE, "gb18030")

    def test_utf8_and_marked_utf16(self):
        for encoding in ("utf-8", "utf-8-sig", "utf-16"):
            self.same(JAPANESE + CHINESE, encoding)
        self.assertEqual(textfile.decode(b"\xfe\xff" + "会議".encode("utf-16-be")), "会議")

    def test_line_ends_are_the_same_on_both_systems(self):
        self.assertEqual(textfile.decode("一行目\r\n二行目\r三行目".encode("cp932")), "一行目\n二行目\n三行目")

    def test_other_encodings_are_refused_instead_of_garbled(self):
        for text, encoding in (
                ("本次會議決定：由王磊負責介面遷移，下週五前完成。", "cp950"),
                ("取締役会議事録。出席者全員の同意により、以下の議案を可決した。", "euc_jp"),
                ("다음 주 정기 회의 자료입니다. 예산은 작년보다 늘어날 것으로 예상합니다.", "cp949"),
                ("La réunion à côté du café est déjà clôturée.", "cp1252"),
                ("Die Maßnahmen für Büro Zürich prüfen und Änderungen öffnen.", "cp1252"),
                ("We’ll ship “v2” – Friday.", "cp1252")):
            with self.subTest(encoding=encoding, text=text):
                self.refused(text.encode(encoding))

    def test_damaged_or_binary_files_are_refused(self):
        self.refused("下周例会的资料。预算预计增加一成。".encode()[:-1])
        self.refused("来週の資料\n".encode("utf-16-le"))  # no byte order mark
        self.refused(b"\x00\x01\x02\x03")


class UploadTests(unittest.TestCase):
    def test_uploads_are_stored_readable_or_not_at_all(self):
        with tempfile.TemporaryDirectory() as d:
            out = run("""
import json
from fastapi.testclient import TestClient
from app import config, db
from app.context import files
from app.server import app
config.ensure_dirs()
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})
def up(name, data):
    return client.post("/api/context", files={"file": (name, data)}).json()
ja = up("ja.txt", "来週の会議の資料です。".encode("cp932"))
zh = up("zh.md", "# 下周例会\\n预算请大家确认。".encode("gb18030"))
bad = up("bad.txt", "La réunion à côté du café.".encode("cp1252"))
print(json.dumps({"ja": files.get_text(ja["id"]), "zh": files.get_text(zh["id"]), "bad": bad,
                  "views": [client.get(f"/api/context/{r['id']}/view").text for r in (ja, zh)],
                  "documents": db.query_one("SELECT COUNT(*) n FROM contexts")["n"],
                  "files": len(list((config.DATA_DIR / "contexts").iterdir()))}))
""", pathlib.Path(d))
        self.assertEqual(out["ja"], "来週の会議の資料です。")
        self.assertEqual(out["zh"], "# 下周例会\n预算请大家确认。")
        self.assertIn("来週の会議の資料です。", out["views"][0])
        self.assertIn("下周例会</h1>", out["views"][1])
        self.assertEqual(out["bad"], {"error": "unreadable_encoding"})
        self.assertEqual((out["documents"], out["files"]), (2, 2))


if __name__ == "__main__":
    unittest.main()
