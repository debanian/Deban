"""Reply points that a model returns as a list are shown as text, not as a list.

The provider is a stub.
"""
import json
import pathlib
import tempfile
import unittest

from test_data_layer import run

PRELUDE = """
import json
import httpx
from app import config, consent, db
from app.pipeline import pipeline
from app.llm import _connection, LLMUnavailable

ALERT = {"type": "RESPOND", "confidence": 0.95, "urgency": "high", "by": "A", "question": "q", "context_points": [],
         "stance": "neutral", "situation": "question", "reply_src": "確認します。", "why": "w", "sources": {}}
answer = {}

def provider(request):
    content = json.dumps(answer["content"], ensure_ascii=False)
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

consent.acknowledge_ai("openai")
config.update({"my_names": ["デバン"], "src_lang": "ja", "ui_lang": "ja"})
pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
pipeline.llm.connection = _connection({"provider": "openai", "model": "m", "api_key": "fixture-key"})
pipeline.llm._valid = True
mid = db.insert("meetings", {"started_at": 1, "created_at": 1})
pipeline.meeting_id, pipeline.state = mid, "recording"
uid = db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 1, "ts": 1, "text": "デバンさん"})

def alert(lane="name", **fields):
    answer["content"] = {**ALERT, **fields}
    pipeline.reasoning.reset_meeting()
    try:
        ev = pipeline.reasoning.evaluate(mid, uid, "デバンさん、いつですか", 0, [], [], lane=lane)
    except LLMUnavailable as error:
        return ["failed", str(error)]
    if not ev:
        return None
    row = db.query_one("SELECT reply_guide, replies FROM interventions WHERE id=?", (ev["iv_id"],))
    assert ev["reply_guide"] == row["reply_guide"] == json.loads(row["replies"])["neutral"]["guide"]
    return row["reply_guide"]
"""


class Case(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(PRELUDE + code, pathlib.Path(data_dir))


class ReplyPointTests(Case):
    def test_text_and_lists(self):
        guides = {"text": "確認する。", "list": ["確認する。", "報告する。"], "mixed": ["", "確認する。", 3, None, {"a": 1}, "  "],
                  "bracket text": "['案A'] を確認する", "null": None}
        out = self.run_app(f"""
guides = json.loads({json.dumps(json.dumps(guides))})
print(json.dumps({{name: alert(reply_guide=value) for name, value in guides.items()}}))
""")
        self.assertEqual(out, {"text": "確認する。", "list": "確認する。 報告する。", "mixed": "確認する。",
                               "bracket text": "['案A'] を確認する", "null": ""})

    def test_an_empty_list_with_nothing_to_say_is_an_empty_reply(self):
        out = self.run_app("""
print(json.dumps({"nothing": alert(reply_guide=[], reply_src=""), "blanks": alert(reply_guide=["", " "], reply_src=""),
                  "sentence only": alert(reply_guide=[]),
                  "no alert": alert("user_rule", type="NONE", reply_guide=[], reply_src="", question="")}))
""")
        self.assertEqual(out["nothing"], ["failed", "no_usable_answer"])
        self.assertEqual(out["blanks"], ["failed", "no_usable_answer"])
        self.assertEqual(out["sentence only"], "")  # the suggested sentence is still worth showing
        self.assertIsNone(out["no alert"])  # "no alert needed" with empty fields is not a failure

    def test_the_question_and_the_sentence_too(self):
        out = self.run_app("""
out = {}
for name, value in (("list", ["はい。", "", 3, "確認します。"]), ("object", {"1": "はい。"})):
    alert(question=value, question_src=value, reply_src=value, reply_out=value, reply_guide="g")
    row = db.query_one("SELECT question, question_src, suggested_answer, answer_explain, replies FROM interventions ORDER BY id DESC LIMIT 1")
    reply = json.loads(row["replies"])["neutral"]
    out[name] = [row["question"], row["question_src"], row["suggested_answer"], row["answer_explain"], reply["src"], reply["out"]]
out["object points"] = alert(reply_guide={"1": "確認する。"})
print(json.dumps(out))
""")
        self.assertEqual(out["list"], ["はい。 確認します。"] * 6)
        self.assertEqual(out["object"], [""] * 6)
        self.assertEqual(out["object points"], "")

    def test_the_other_attitudes(self):
        out = self.run_app("""
answer["content"] = {**ALERT, "reply_guide": "g"}
ev = pipeline.reasoning.evaluate(mid, uid, "デバンさん、いつですか", 0, [], [], lane="name")
answer["content"] = {"positive": {"guide": ["賛成する。", "手伝う。"], "src": "はい。"},
                     "negative": {"guide": "['x'] ではない", "src": "難しいです。"}}
replies = pipeline.reasoning.expand_stances(ev["iv_id"])
print(json.dumps([replies["positive"]["guide"], replies["negative"]["guide"]]))
""")
        self.assertEqual(out, ["賛成する。 手伝う。", "['x'] ではない"])


if __name__ == "__main__":
    unittest.main()
