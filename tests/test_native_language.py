"""Only text in the user's own language is shown as such; the rest is translated.

The AI provider is a stub. What a real model writes is not tested here, only what
the program accepts, what it asks for again and when.
"""
import json
import pathlib
import tempfile
import unittest

from test_data_layer import run

NAMES = ["佐々木", "林", "リン", "スミス", "スミスさん"]

CASES = {
    # Chinese sentences, including ones that carry a Japanese name or quote.
    "zh": {
        "对方问田中さん周五能不能发布。": True,
        "佐々木さん问你修复是否已经完成。": True,
        "对方问スミス周五能不能发布。": True,
        "对方问リンさん周五能不能发布。": True,
        "对方用「金曜日で大丈夫ですか」问你周五行不行。": True,
        "确认了发布会在周五举行。": True,
        "我同意，周五发布。": True,
        "好的，明天提交。": True,
        # Japanese, with and without kana.
        "資料を確認して、すぐご連絡します。": False,
        "田中さんに確認してください。": False,
        "来週金曜日出荷予定。": False,
        "金曜日出荷予定": False,
        "会議日程調整中。": False,
        "確認完了。": False,
        "資料提出。": False,
        "本日対応不可": False,
        "作業完了": False,
        "切替手配": False,
        # Could be either: not trusted.
        "全部同意。": False,
        "目的": False,
        # The other script.
        "我們確認後馬上回覆您。": False,
        "Friday is fine.": False,
        "": False,
    },
    "zh-Hant": {
        "我們確認後馬上回覆您。": True,
        "對方問你週五能否發布。": True,
        "對方問スミスさん週五能否發布。": True,
        "我们确认后马上回复您。": False,
        "確認完了。": False,
        "資料提出予定。": False,
        "会議の件": False,
    },
    "en": {
        "Friday is fine.": True,
        "Understood.": True,
        "Smith-san is being asked whether 金曜日 works.": True,
        "You are asked if 「金曜日で大丈夫ですか」 is all right for you.": True,
        "金曜日で大丈夫です。": False,
        "確認完了": False,
        "我们确认后回复。": False,
        "APIリリース": False,
    },
    "ja": {
        "金曜日で問題ありません。": True,
        "Friday is fine.": False,
        "周五可以。": False,
    },
}

PRELUDE = """
import datetime, json, threading, time
import httpx
from app import config, consent, db, explain, native_text
from app.events import bus
from app.pipeline import pipeline
from app.llm import _connection

SRC = "確認して、すぐご連絡します。"
ORIGINAL = {"type": "RESPOND", "confidence": 0.95, "urgency": "high", "by": "A", "question": "金曜日のリリースは大丈夫ですか",
            "context_points": [], "stance": "neutral", "situation": "question", "reply_guide": "確認してから答える",
            "reply_src": SRC, "why": "名前を呼ばれた", "sources": {}}
ZH = {"金曜日のリリースは大丈夫ですか": "对方问周五发布行不行。", SRC: "我确认一下，马上回复您。",
      "確認が必要です。": "需要确认。"}
answer = {"content": {**ORIGINAL, "ask_native": "金曜日のリリースを確認しています。", "reply_meaning": SRC}}
translations = dict(ZH)
asked, translated, at_translation = [], [], []

def provider(request):
    body = json.loads(request.content)
    user = body["messages"][-1]["content"]
    if user.startswith('{"items"'):
        items = json.loads(user)["items"]
        translated.append([i["text"] for i in items])
        at_translation.append([e["type"] for e in bus._history])
        content = {"items": [{"n": i["n"], "text": translations.get(i["text"], i["text"])} for i in items]}
    else:
        asked.append(body)
        content = answer["content"]
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content, ensure_ascii=False)}}]})

consent.acknowledge_ai("openai")
config.update({"ui_lang": "zh", "src_lang": "ja", "my_names": ["デバン"]})
pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
pipeline.llm.connection = _connection({"provider": "openai", "model": "m", "api_key": "fixture-key"})
pipeline.llm._valid = True
mid = db.insert("meetings", {"started_at": 1, "created_at": 1})
pipeline.meeting_id, pipeline.state = mid, "recording"
uid = db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 1, "ts": 1, "text": "デバンさん、大丈夫ですか"})

def settle():
    for thread in threading.enumerate():
        if thread.name in ("explain-translate", "summary-translate"):
            thread.join(20)
def alert():
    pipeline.reasoning.reset_meeting()
    ev = pipeline.reasoning.evaluate(mid, uid, "デバンさん、金曜日のリリースは大丈夫ですか", 0, [], [], lane="name")
    settle()
    return ev
def events(kind):
    return [e for e in bus._history if e["type"] == kind]
def row():
    r = db.query_one("SELECT ask_native, replies FROM interventions ORDER BY id DESC LIMIT 1")
    return r["ask_native"], json.loads(r["replies"])
"""


class Case(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(PRELUDE + code, pathlib.Path(data_dir))


class LanguageTests(Case):
    def test_what_counts_as_the_users_language(self):
        out = self.run_app(f"""
cases, names = json.loads({json.dumps(json.dumps(CASES))}), {NAMES!r}
print(json.dumps({{target: [t for t, want in items.items() if native_text.written_in(t, target, names) != want]
                  for target, items in cases.items()}}))
""")
        self.assertEqual(out, {target: [] for target in CASES})

    def test_glossary_words_do_not_turn_japanese_into_chinese(self):
        out = self.run_app("""
from app.context import glossary
# Not saved to the file: that is written in the system encoding on Windows.
glossary.load = lambda: ["には", "です", "は", "が", "します", "金曜日", "具体的", "オルカ基盤", "Orca", "サイロ"]
names = pipeline.reasoning._names()
japanese = ["具体的には今日中です", "具体的には明日中です。", "基本的には問題です"]
print(json.dumps({"passed": [t for t in japanese for target in ("zh", "zh-Hant")
                             if native_text.written_in(t, target, names)],
                  "names": [t for t in glossary.load() if t in names],
                  "one_kana": [t for t in ("資料は私的には無理",) if native_text.written_in(t, "zh", ["は"])]}))
""")
        self.assertEqual(out["passed"], [])
        self.assertEqual(out["names"], ["Orca", "サイロ"])
        self.assertEqual(out["one_kana"], [])

    def test_its_log_lines_keep_their_numbers(self):
        # A logger the formatter does not know has its arguments removed.
        out = self.run_app("""
from app.logging_setup import OWN_LOGGERS
print(json.dumps(native_text.log.name in OWN_LOGGERS))
""")
        self.assertTrue(out)


class AlertTests(Case):
    def test_an_explanation_in_the_wrong_language_is_translated_after_the_alert(self):
        out = self.run_app("""
ev = alert()
first = events("intervention")[0]
ask, replies = row()
print(json.dumps({"first": [first["ask_native"], first["replies"]["neutral"].get("meaning")],
                  "asked": len(asked), "translated": translated, "alert_was_out": "intervention" in at_translation[0],
                  "stored": [ask, replies["neutral"]["meaning"]],
                  "shown": [[e["ask_native"], e["replies"]["neutral"].get("meaning"), e.get("explaining")]
                            for e in events("intervention_update")]}))
""")
        self.assertEqual(out["first"], ["", None])
        self.assertEqual(out["asked"], 1)
        # One request for both; the Japanese explanation the model gave is what is translated.
        self.assertEqual(len(out["translated"]), 1)
        self.assertEqual(out["translated"][0], ["金曜日のリリースを確認しています。", "確認して、すぐご連絡します。"])
        self.assertTrue(out["alert_was_out"])
        # The stub returns the Japanese ask unchanged, so it stays empty; the reply is translated.
        self.assertEqual(out["stored"], ["", "我确认一下，马上回复您。"])

    def test_a_translation_in_the_wrong_language_is_not_shown(self):
        out = self.run_app("""
translations = {}
alert()
ask, replies = row()
update = events("intervention_update")[-1]
print(json.dumps({"ask": ask, "meaning": replies["neutral"].get("meaning"), "requests": len(translated),
                  "explaining": update.get("explaining")}))
""")
        self.assertEqual(out, {"ask": "", "meaning": None, "requests": 1, "explaining": False})

    def test_nothing_extra_when_the_explanation_is_right(self):
        out = self.run_app("""
answer["content"] = {**ORIGINAL, "ask_native": "对方问周五发布行不行。", "reply_meaning": "我确认一下，马上回复您。"}
alert()
print(json.dumps({"asked": len(asked), "translated": translated, "ask": row()[0]}))
""")
        self.assertEqual(out, {"asked": 1, "translated": [], "ask": "对方问周五发布行不行。"})

    def test_other_attitudes_are_translated_in_one_request(self):
        out = self.run_app("""
ev = alert()
del translated[:]
answer["content"] = {"positive": {"guide": "g", "src": SRC, "meaning": SRC},
                     "negative": {"guide": "g", "src": "確認が必要です。"}}
pipeline._expand_stances(mid, ev["iv_id"], uid)
replies = row()[1]
print(json.dumps({"translated": translated, "meanings": [replies[s].get("meaning") for s in ("positive", "negative", "neutral")]}))
""")
        self.assertEqual(out["translated"], [["確認して、すぐご連絡します。", "確認が必要です。"]])
        self.assertEqual(out["meanings"], ["我确认一下，马上回复您。", "需要确认。", "我确认一下，马上回复您。"])


class SummaryTests(Case):
    def test_the_summary_is_saved_first_and_translated_afterwards(self):
        out = self.run_app("""
points = [f"項目{n}を確認しました。" for n in range(1, 11)]
translations = {p: f"第{n}项已经确认。" for n, p in enumerate(points, 1)}
translations["資料を送ります。"] = "資料を送ります。"   # still Japanese: stays without
answer["content"] = {"summary": [{"text": p, "uid": None} for p in points],
                     "decisions": [{"text": points[0], "uid": None, "native": "第1项已经确认。"}],
                     "todos": [{"text": "資料を送ります。", "uid": None, "native": "資料を送ります。"}]}
for n in range(3):
    db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": n, "ts": n, "text": "確認しました"})
summary, todos, decisions = pipeline._final_summary(mid, brief="")
before = [x.get("native") for x in summary + decisions + todos]
db.execute("UPDATE meetings SET summary=?, decisions=?, todos=? WHERE id=?",
           (db.to_json(summary), db.to_json(decisions), db.to_json(todos), mid))
window, _ = bus.subscribe()
pipeline._translate_summary_later(mid)
settle()
published = []
while not window.empty():
    published.append(window.get()["type"])
saved = db.query_one("SELECT summary, decisions, todos FROM meetings WHERE id=?", (mid,))
print(json.dumps({"before": before, "batches": [len(b) for b in translated],
                  "after": {k: [x.get("native") for x in json.loads(saved[k])] for k in ("summary", "decisions", "todos")},
                  "updated": published.count("meeting_updated")}))
""")
        # Only what arrived in the user's language is there at first.
        self.assertEqual(out["before"], [None] * 10 + ["第1项已经确认。", None])
        self.assertEqual(out["batches"], [8, 3])
        self.assertEqual(out["after"]["summary"], [f"第{n}项已经确认。" for n in range(1, 11)])
        self.assertEqual(out["after"]["decisions"], ["第1项已经确认。"])
        self.assertEqual(out["after"]["todos"], [None])
        self.assertEqual(out["updated"], 2)


if __name__ == "__main__":
    unittest.main()
