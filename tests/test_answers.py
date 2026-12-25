"""Every field the program reads from a model's answer, given in every wrong shape.

The provider is a stub.
"""
import pathlib
import tempfile
import unittest

from test_data_layer import run

PRELUDE = """
import json, logging, threading, time
import httpx
from app import answers, config, consent, db
from app.events import bus
from app.pipeline import pipeline
from app.llm import _connection, LLMUnavailable
from app.logging_setup import OWN_LOGGERS

MISSING = object()
SHAPES = {"missing": MISSING, "null": None, "number": 5, "text": "abc", "list": ["M1", 3, None, "#1", {"a": "b"}],
          "object": {"1": "x"}, "empty text": "", "empty list": [], "empty object": {}, "flag": True}
ALERT = {"type": "RESPOND", "confidence": 0.95, "urgency": "high", "by": "A", "question": "q", "question_src": "q",
         "context_points": ["c"], "context_points_src": ["c"], "stance": "neutral", "situation": "question", "reply_guide": "g",
         "reply_guide_src": "g", "reply_src": "確認します。", "reply_out": "o", "why": "w", "why_src": "w",
         "sources": {"materials": [], "utterances": [1]}}
answer = {}

def provider(request):
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answer["content"], ensure_ascii=False)}}]})

consent.acknowledge_ai("openai")
config.update({"my_names": ["デバン"], "src_lang": "ja", "ui_lang": "ja"})
pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
pipeline.llm.connection = _connection({"provider": "openai", "model": "m", "api_key": "fixture-key"})
pipeline.llm._valid = True
mid = db.insert("meetings", {"started_at": 1, "created_at": 1})
pipeline.meeting_id, pipeline.state = mid, "recording"
uid = db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 1, "ts": 1, "text": "デバンさん"})

def shaped(fields, name, value):
    out = {k: v for k, v in fields.items() if k != name}
    if value is not MISSING:
        out[name] = value
    return out

def alert(content, lane="name"):
    answer["content"] = content
    pipeline.reasoning.reset_meeting()
    return pipeline.reasoning.evaluate(mid, uid, "デバンさん、いつですか", 0, [], [], lane=lane)

def shown(ev):
    row = db.query_one("SELECT * FROM interventions WHERE id=?", (ev["iv_id"],))
    return json.dumps([row[k] for k in row], ensure_ascii=False) + json.dumps(ev, ensure_ascii=False)
"""


class Case(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(PRELUDE + code, pathlib.Path(data_dir))


class AlertFieldTests(Case):
    def test_a_wrong_field_is_left_out_and_the_card_still_comes(self):
        out = self.run_app("""
bad = []
cases = [(None, name) for name in ALERT] + [("sources", "materials"), ("sources", "utterances")]
for parent, name in cases:
    for lane in ("name", "question+keyword"):
        for shape, value in SHAPES.items():
            content = shaped(ALERT, name, value) if parent is None else {**ALERT, parent: shaped(ALERT[parent], name, value)}
            label = f"{lane} {name} {shape}"
            try:
                ev = alert(content, lane)
            except Exception as error:
                bad.append(f"{label}: {type(error).__name__}")
                continue
            # Without a verdict or a confidence a topic trigger does not interrupt.
            quiet = lane != "name" and parent is None and (name == "type" or (name == "confidence" and shape != "number"))
            if quiet:
                if ev:
                    bad.append(f"{label}: a card for a topic without verdict or confidence")
            elif not ev:
                bad.append(f"{label}: no card")
            elif any(mark in shown(ev) for mark in ("['", "{'", "[object")):
                bad.append(f"{label}: a list or object reached the card")
print(json.dumps(bad))
""")
        self.assertEqual(out, [])

    def test_what_still_counts_as_no_answer_and_as_no(self):
        out = self.run_app("""
def outcome(content, lane="question+keyword"):
    try:
        ev = alert(content, lane)
    except LLMUnavailable:
        return "failed"
    return ev["kind"] if ev else "none"
bare = {"confidence": 0.9, "why": "w"}
print(json.dumps({"no": outcome({**ALERT, "type": "NONE"}), "lower case no": outcome({**ALERT, "type": "none"}),
                  "nothing but remarks": outcome(bare)}))
""")
        self.assertEqual(out, {"no": "none", "lower case no": "none", "nothing but remarks": "failed"})

    def test_no_verdict_interrupts_only_someone_spoken_to(self):
        out = self.run_app("""
def outcome(content, lane):
    ev = alert(content, lane)
    return ev["kind"] if ev else "none"
no_type = {"question": "q", "reply_src": "はい。", "confidence": 0.99, "situation": "problem"}
out = {lane: outcome(no_type, lane) for lane in ("name", "name_fuzzy", "user_rule", "topic_keyword", "problem", "question+keyword", "scan")}
out["logged"] = [[r["lane"], r["reason"]] for r in db.query("SELECT lane, reason FROM near_misses ORDER BY id")]
unsure = {**ALERT, "type": "CONSIDER", "confidence": "normal"}
out["unsure"] = [outcome(unsure, "name_fuzzy"), outcome(unsure, "question+keyword")]
print(json.dumps(out))
""")
        self.assertEqual([out[k] for k in ("name", "name_fuzzy", "user_rule")], ["RESPOND", "CONSIDER", "RESPOND"])
        self.assertEqual([out[k] for k in ("topic_keyword", "problem", "question+keyword", "scan")], ["none"] * 4)
        self.assertEqual(out["logged"], [[lane, "no_verdict"] for lane in ("topic_keyword", "problem", "question+keyword", "scan")])
        self.assertEqual(out["unsure"], ["CONSIDER", "none"])

    def test_one_bad_entry_costs_only_itself(self):
        out = self.run_app("""
ev = alert({**ALERT, "context_points": ["a", 3, "b", None, {"x": 1}], "sources": {"materials": "M1", "utterances": ["x", uid, 9999]}})
print(json.dumps([ev["context"], [u["uid"] for u in ev["sources"]["utterances"]] if isinstance(ev["sources"], dict) else
                  [u["uid"] for u in json.loads(ev["sources"])["utterances"]]]))
""")
        self.assertEqual(out, [["a", "b"], [1]])

    def test_the_other_attitudes(self):
        out = self.run_app("""
bad = []
for shape, value in SHAPES.items():
    for name in ("positive", None):
        ev = alert(ALERT)
        good = {"guide": "g", "src": "はい。"}
        answer["content"] = {"positive": value, "negative": good} if name else {"positive": {**good, "guide": value}, "negative": good}
        if value is MISSING:
            answer["content"] = {"negative": good}
        try:
            replies = pipeline.reasoning.expand_stances(ev["iv_id"])
            if "negative" not in replies:
                bad.append(f"{name} {shape}: the good one was lost")
        except Exception as error:
            bad.append(f"{name} {shape}: {type(error).__name__}")
print(json.dumps(bad))
""")
        self.assertEqual(out, [])


# Made-up bad answers: no recorded one had a wrong type in these fields.
MORE = """
from app import memory, native_text
from app.context import profile
base = db.insert("utterances", {"meeting_id": mid, "speaker_id": -1, "start_time": 2, "ts": 2, "text": "金曜日までに私が資料を確認しておきます"})
third = db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 3, "ts": 3, "text": "分かりました、お願いします"})
"""


class OtherAnswerTests(Case):
    def run_more(self, code):
        return self.run_app(MORE + code)

    def test_a_bad_line_of_the_summary_costs_only_itself(self):
        out = self.run_more("""
answer["content"] = {"summary": ["plain", {"text": "良い", "uid": uid, "owner": ["田村", "林"]}, 5, None,
                                 {"text": ["一つ", 3, "二つ"], "uid": "x"}, {"text": {"1": "x"}}, {"text": None}],
                     "decisions": "not a list",
                     "todos": [{"text": "資料を作る", "owner": {"a": 1}, "src": ["a"]}, ["nested"], {"owner": "林"}]}
summary, todos, decisions = pipeline._final_summary(mid)
answer["content"] = ["not", "an", "object"]
print(json.dumps([[i["text"] for i in summary], summary[1].get("owner"), [(i["text"], i.get("owner"), i.get("src")) for i in todos],
                  [i["text"] for i in decisions], pipeline._final_summary(mid)]))
""")
        self.assertEqual(out, [["plain", "良い", "一つ 二つ"], "田村 林", [["資料を作る", None, "a"], ["nested", None, None]],
                               ["not a list"], [[], [], []]])

    def test_bare_sentences_in_the_summary_are_kept_without_a_source(self):
        out = self.run_more("""
result = []
for content in ({f: ["会議メモを送る", " ", "業者に連絡する"] for f in ("summary", "todos", "decisions")},
                {f: "来週までに資料をまとめる。" for f in ("summary", "todos", "decisions")},
                {f: {"text": "一件だけ", "uid": uid} for f in ("summary", "todos", "decisions")}):
    answer["content"] = content
    result.append([[(i["text"], i["uid"] == uid, i["uid"] is None) for i in part] for part in pipeline._final_summary(mid)])
print(json.dumps(result))
""")
        listed = [["会議メモを送る", False, True], ["業者に連絡する", False, True]]
        paragraph = [["来週までに資料をまとめる。", False, True]]
        single = [["一件だけ", True, False]]
        self.assertEqual(out, [[listed] * 3, [paragraph] * 3, [single] * 3])

    def test_a_bare_todo_is_not_remembered(self):
        out = self.run_more("""
answer["content"] = {"todos": ["田村が見積書を送る", {"text": "田村が会場を予約する", "uid": uid}]}
todos = pipeline._final_summary(mid)[1]
answer["content"] = {"facts": []}
memory.extract_from_meeting(mid, pipeline.llm, "Japanese", todos=todos, self_names=["田村"])
print(json.dumps([len(todos), [r["text"] for r in db.query("SELECT text FROM my_facts")]]))
""")
        self.assertEqual(out, [2, ["田村が会場を予約する"]])

    def test_text_in_another_shape_is_still_read(self):
        out = self.run_more("""
from app import answers
topics = []
for points in ("一段の要約", {"text": "一件"}):
    answer["content"] = {"title": "t", "points": points}
    pipeline._summarize(mid, [{"uid": uid, "ts": 1, "spk": 0, "text": "a", "zh": ""}], last_topic=0)
    topics.append([p["text"] for p in json.loads(db.query_one("SELECT points FROM topics ORDER BY id DESC LIMIT 1")["points"])])
answer["content"] = {"items": ["第一项的译文", "第二项的译文"]}
in_order = native_text.translate(pipeline.llm, ["一つ目", "二つ目"], "zh")
answer["content"] = {"items": ["只有一条"]}
short = native_text.translate(pipeline.llm, ["一つ目", "二つ目"], "zh")
print(json.dumps([topics, answers.text({"f": [{"text": "a"}, "b"]}, "f"), answers.strings({"f": {"text": "c"}}, "f"), in_order, short]))
""")
        self.assertEqual(out, [[["一段の要約"], ["一件"]], "a b", ["c"], ["第一项的译文", "第二项的译文"], ["", ""]])

    def test_live_topics(self):
        out = self.run_more("""
answer["content"] = {"title": ["予定", "確認"], "points": ["一つ", 3, None, {"text": ["二つ"], "uid": uid}, {"x": 1}],
                     "noise": "x", "fixes": ["bad", {"id": "x"}], "merge_with_prev": "false"}
pipeline._summarize(mid, [{"uid": uid, "ts": 1, "spk": 0, "text": "a", "zh": ""}])
row = db.query_one("SELECT title, points FROM topics ORDER BY id DESC LIMIT 1")
answer["content"] = ["x"]
pipeline._summarize(mid, [{"uid": uid, "ts": 1, "spk": 0, "text": "a", "zh": ""}])
print(json.dumps([row["title"], [p["text"] for p in json.loads(row["points"])], db.query_one("SELECT COUNT(*) n FROM topics")["n"]]))
""")
        self.assertEqual(out, ["予定 確認", ["一つ", "二つ"], 1])

    def test_memory_terms_translations_and_keywords(self):
        out = self.run_more("""
answer["content"] = {"facts": ["bad", {"text": ["資料を", "確認する"], "uid": base, "kind": None, "due": {"a": 1}}, {"text": "x", "uid": "y"}]}
memory.extract_from_meeting(mid, pipeline.llm, "Japanese")
facts = [r["text"] for r in db.query("SELECT text FROM my_facts")]
pipeline.cur_brief = "brief"
answer["content"] = {"terms": ["Orca", 3, {"a": 1}], "rules": ["bad", {"desc": ["値段"], "keywords": "見積もり"}, {"desc": "x", "keywords": None}]}
pipeline._extract_meeting_terms(mid)
answer["content"] = {"items": ["bad", {"n": "x", "text": "好的"}, {"n": 2, "text": ["需要", "确认吗"]}, {"n": 9, "text": "好的"}]}
translated = native_text.translate(pipeline.llm, ["a", "b"], "zh")
answer["content"] = ["x"]
profile.save({"expertise": ["release"]})
profile.expand_keywords(pipeline.llm)
print(json.dumps([facts, pipeline.meeting_terms, pipeline.meeting_rules, translated]))
""")
        self.assertEqual(out, [["資料を 確認する"], ["Orca"], [{"desc": "値段", "keywords": ["見積もり"]}], ["", "需要 确认吗"]])


class LogTests(Case):
    def test_the_log_names_the_field_and_the_type_only(self):
        out = self.run_app("""
lines = []
class Keep(logging.Handler):
    def emit(self, record):
        lines.append(record.getMessage())
answers.log.addHandler(Keep())
answers.log.setLevel(logging.INFO)
answers.text({"why": {"SECRET": "SECRET"}}, "why")
answers.strings({"context_points": ["SECRET", 7]}, "context_points")
answers.number({"confidence": "SECRET"}, "confidence")
answers.text({}, "why_src")
print(json.dumps([lines, "answers" in OWN_LOGGERS]))
""")
        self.assertEqual(out, [["AI answer: why of type dict left out", "AI answer: context_points[] of type int left out",
                                "AI answer: confidence of type str left out"], True])


class FaultTests(Case):
    def test_a_fault_of_the_program_is_not_called_a_slow_model(self):
        out = self.run_app("""
sent = []
publish = bus.publish
def record(event, store=True):
    sent.append(event)
    publish(event, store)
bus.publish = record
def broken(*a, **k):
    raise TypeError("x")
pipeline.reasoning.evaluate = broken
threading.Thread(target=pipeline._engine_worker, daemon=True).start()
for lane in ("name", "question+keyword", "question+keyword"):
    pipeline.engine_q.put((mid, uid, "t", 0, lane, time.time()))
for _ in range(500):
    if len(sent) >= 2 and pipeline.engine_q.empty():
        break
    time.sleep(0.01)
time.sleep(0.2)
print(json.dumps([[e["type"], e["reason"]] for e in sent if e["type"] in ("intervention_cancel", "alert_missed")]))
""")
        self.assertEqual(out, [["intervention_cancel", "internal"], ["alert_missed", "internal"]])


if __name__ == "__main__":
    unittest.main()
