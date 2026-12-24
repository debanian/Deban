"""Explanations in the user's own language (interface language != meeting language).

The AI provider is a stub, so nothing here says anything about the quality of a
translation or a reading; it checks what is asked, when the alert appears and
what is allowed to reach the screen.
"""
import json
import pathlib
import tempfile
import unittest

from test_data_layer import run

PRELUDE = """
import datetime, json
import httpx
from app import config, consent, db, explain
from app.events import bus
from app.pipeline import pipeline
from app.llm import _connection

SRC = "明日までに資料を確認します。"
RUBY = [["明日", "あした"], "までに", ["資料", "しりょう"], "を", ["確認", "かくにん"], "します。"]
ORIGINAL = {"type": "RESPOND", "confidence": 0.95, "urgency": "high", "by": "A", "question": "資料の確認はいつですか",
            "context_points": [], "stance": "neutral", "situation": "question", "reply_guide": "期限を伝える",
            "reply_src": SRC, "why": "名前を呼ばれた", "sources": {}}
EXTRA = {"ask_native": "对方问你什么时候能看完资料。", "reply_meaning": "明天之前我会看完资料。", "reply_ruby": RUBY}

requests, seen = [], []
reply = {"content": {**ORIGINAL, **EXTRA}, "mode": "stream"}
consent.acknowledge_ai("openai")
config.update({"my_names": ["デバン"], "src_lang": "ja"})

class Chunks(httpx.SyncByteStream):
    def __iter__(self):
        text = json.dumps(reply["content"], ensure_ascii=False)
        cut = text.index('"ask_native"') + len('"ask_native": "') if '"ask_native"' in text else len(text)
        for part in (text[:cut], text[cut:]):
            # What has been published when this part is about to be sent.
            seen.append([e["type"] for e in bus._history])
            if part:
                yield ("data: " + json.dumps({"choices": [{"delta": {"content": part}}]}) + "\\n\\n").encode()
        yield b"data: [DONE]\\n\\n"

def provider(request):
    body = json.loads(request.content)
    requests.append(body)
    if body.get("stream") and reply["mode"] == "stream":
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Chunks())
    if body.get("stream") and reply["mode"] == "reject":
        return httpx.Response(400, json={"error": "stream is not supported"})
    content = json.dumps(reply["content"], ensure_ascii=False)
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
pipeline.llm.connection = _connection({"provider": "openai", "model": "m", "api_key": "fixture-key"})
pipeline.llm._valid = True
mid = db.insert("meetings", {"started_at": 1, "created_at": 1})
pipeline.meeting_id, pipeline.state = mid, "recording"
uid = db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 1, "ts": 1, "text": "デバンさん、資料の確認はいつですか"})

def alert():
    pipeline.reasoning.reset_meeting()
    return pipeline.reasoning.evaluate(mid, uid, "デバンさん、資料の確認はいつですか", 0, [], [], lane="name")
def events(kind):
    return [e for e in bus._history if e["type"] == kind]
def row():
    r = db.query_one("SELECT ask_native, replies FROM interventions ORDER BY id DESC LIMIT 1")
    return [r["ask_native"], json.loads(r["replies"])["neutral"]]
"""


class Case(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(PRELUDE + code, pathlib.Path(data_dir))


class ActivationTests(Case):
    def test_only_when_the_interface_and_meeting_languages_differ(self):
        out = self.run_app("""
out = {}
for ui in ("zh", "zh-Hant", "ja", "en"):
    for meeting in ("ja", "zh", "en"):
        config.update({"ui_lang": ui, "src_lang": meeting})
        out[f"{ui}/{meeting}"] = explain.native_language()
print(json.dumps(out))
""")
        off = {"zh/zh", "zh-Hant/zh", "ja/ja", "en/en"}
        for key, value in out.items():
            self.assertEqual(value, None if key in off else key.split("/")[0], key)

    def test_same_language_requests_are_what_they_were(self):
        out = self.run_app("""
from app import localization
from app.engine.reasoning import _system_prompt
config.update({"ui_lang": "ja"})
ev = alert()
expected = localization.prompt(localization.localized_prompt("opportunity", _system_prompt("Japanese"), src="Japanese"))
body = requests[0]
print(json.dumps({"count": len(requests), "keys": sorted(body), "max_tokens": body["max_completion_tokens"],
                  "system_unchanged": body["messages"][0]["content"] == expected,
                  "ask": ev["ask_native"], "reply": ev["replies"]["neutral"], "updates": len(events("intervention_update"))}))
""")
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["keys"], ["max_completion_tokens", "messages", "model", "response_format"])
        self.assertEqual(out["max_tokens"], 700)
        self.assertTrue(out["system_unchanged"])
        # Extra fields a model volunteers are ignored.
        self.assertEqual(out["ask"], "")
        self.assertNotIn("meaning", out["reply"])
        self.assertNotIn("ruby", out["reply"])
        self.assertEqual(out["updates"], 0)


class AlertTests(Case):
    def test_the_alert_is_published_before_the_explanation_arrives(self):
        out = self.run_app("""
config.update({"ui_lang": "zh"})
alert()
first = events("intervention")[0]
update = events("intervention_update")[0]
print(json.dumps({"count": len(requests), "stream": requests[0].get("stream"), "seen": seen,
                  "at_first": [first["ask_native"], first["reply_src"], "meaning" in first["replies"]["neutral"]],
                  "update": [update["ask_native"], update["replies"]["neutral"]["meaning"], update["replies"]["neutral"]["ruby"]],
                  "row": row()[0], "alerts": len(events("intervention")),
                  "system": requests[0]["messages"][0]["content"]}))
""")
        self.assertEqual(out["count"], 1)
        self.assertTrue(out["stream"])
        self.assertEqual(out["seen"][0], [])
        self.assertIn("intervention", out["seen"][1])
        self.assertNotIn("intervention_update", out["seen"][1])
        self.assertEqual(out["alerts"], 1)
        self.assertEqual(out["at_first"], ["", "明日までに資料を確認します。", False])
        self.assertEqual(out["update"][0], "对方问你什么时候能看完资料。")
        self.assertEqual(out["update"][1], "明天之前我会看完资料。")
        self.assertEqual(out["update"][2], [["明日", "あした"], ["までに"], ["資料", "しりょう"], ["を"], ["確認", "かくにん"], ["します。"]])
        self.assertEqual(out["row"], "对方问你什么时候能看完资料。")
        system = out["system"]
        self.assertLess(system.index("reply_src"), system.index('"ask_native"'))
        self.assertLess(system.index('"ask_native"'), system.index('"reply_meaning"'))
        self.assertLess(system.index('"reply_meaning"'), system.index('"reply_ruby"'))
        self.assertIn("40 个日文字符", system)

    def test_servers_without_streaming_still_work_without_extra_requests_later(self):
        out = self.run_app("""
config.update({"ui_lang": "zh"})
results = []
for mode in ("ignore", "reject"):
    reply["mode"], pipeline.llm._no_stream = mode, None
    del requests[:]
    a, b = alert(), alert()
    results.append([[bool(r.get("stream")) for r in requests], events("intervention")[-1]["ask_native"] != "" or row()[0] != ""])
print(json.dumps(results))
""")
        self.assertEqual(out[0], [[True, True], True])
        # One rejected attempt, then the connection is remembered as non-streaming.
        self.assertEqual(out[1], [[True, False, False], True])

    def test_a_stream_that_breaks_after_the_alert_keeps_the_alert(self):
        out = self.run_app("""
config.update({"ui_lang": "zh"})
class Broken(Chunks):
    def __iter__(self):
        yield next(super().__iter__())
        raise httpx.ReadError("cut")
Chunks_ = Chunks
def broken(request):
    requests.append(json.loads(request.content))
    return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Broken())
pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(broken))
ev = alert()
print(json.dumps({"count": len(requests), "shown": bool(ev), "alerts": len(events("intervention"))}))
""")
        self.assertEqual(out, {"count": 1, "shown": True, "alerts": 1})

    def test_streams_of_the_other_request_formats_are_read(self):
        out = self.run_app("""
def sse(*events):
    return "".join("data: " + json.dumps(e) + "\\n\\n" for e in events).encode()
formats = {
    "anthropic": sse({"type": "message_start", "message": {"usage": {"input_tokens": 11}}},
                     {"type": "content_block_delta", "delta": {"type": "text_delta", "text": '{"a": 1, '}},
                     {"type": "content_block_delta", "delta": {"type": "text_delta", "text": '"ask_native": "x"}'}},
                     {"type": "message_delta", "usage": {"output_tokens": 7}}),
    "opencode_responses": sse({"type": "response.output_text.delta", "delta": '{"a": 1, '},
                              {"type": "response.output_text.delta", "delta": '"ask_native": "x"}'},
                              {"type": "response.completed", "response": {"usage": {"input_tokens": 11, "output_tokens": 7}}}),
}
out = {}
for name, payload in formats.items():
    consent.acknowledge_ai(name)
    pipeline.llm.connection = _connection({"provider": name, "model": "m", "api_key": "fixture-key"})
    pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=payload)))
    heads = []
    value = pipeline.llm.chat_json("s", "u", early=("ask_native", lambda head: heads.append(head) or True))
    used = db.query_one("SELECT tokens_in, tokens_out FROM llm_calls ORDER BY id DESC LIMIT 1")
    out[name] = [value, heads, used["tokens_in"], used["tokens_out"]]
print(json.dumps(out))
""")
        expected = [{"a": 1, "ask_native": "x"}, [{"a": 1}], 11, 7]
        self.assertEqual(out, {"anthropic": expected, "opencode_responses": expected})

    def test_other_attitudes_get_meaning_and_reading(self):
        out = self.run_app("""
config.update({"ui_lang": "en"})
ev = alert()
del requests[:]
reply["mode"] = "plain"
reply["content"] = {"positive": {"guide": "g", "src": SRC, "meaning": "I will check it by tomorrow.", "ruby": RUBY},
                    "negative": {"guide": "g", "src": "今日は難しいです。", "meaning": "Today is difficult.", "ruby": [["今日", "きょう"], "は難しい"]}}
replies = pipeline.reasoning.expand_stances(ev["iv_id"])
print(json.dumps({"count": len(requests), "positive": replies["positive"], "negative": replies["negative"],
                  "system": requests[0]["messages"][0]["content"]}))
""")
        self.assertEqual(out["count"], 1)
        self.assertEqual(out["positive"]["meaning"], "I will check it by tomorrow.")
        self.assertIn(["確認", "かくにん"], out["positive"]["ruby"])
        # The pieces do not add up to the sentence: no readings at all.
        self.assertNotIn("ruby", out["negative"])
        self.assertIn('"ruby"', out["system"])


class SummaryTests(Case):
    CODE = """
for i in range(3):
    db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 2 + i, "ts": 2 + i, "text": "資料を確認します"})
reply["mode"] = "plain"
item = {"text": "資料を確認する", "native": "确认资料", "uid": uid}
reply["content"] = {"summary": [item], "decisions": [item], "todos": [{**item, "owner": "me"}]}
result = pipeline._final_summary(mid, brief="")
body = requests[0]
print(json.dumps({"count": len(requests), "result": result, "stream": "stream" in body,
                  "max_tokens": body["max_completion_tokens"], "system": body["messages"][0]["content"]}))
"""

    def test_each_item_carries_its_native_version(self):
        out = self.run_app('config.update({"ui_lang": "zh"})\n' + self.CODE)
        self.assertEqual(out["count"], 1)
        self.assertFalse(out["stream"])
        self.assertEqual([group[0]["native"] for group in out["result"]], ["确认资料"] * 3)
        self.assertEqual(out["result"][0][0]["text"], "資料を確認する")
        self.assertEqual(out["max_tokens"], 5000)
        self.assertIn('"native"', out["system"])

    def test_same_language_summary_is_unchanged(self):
        out = self.run_app('config.update({"ui_lang": "ja"})\n' + self.CODE)
        self.assertEqual(out["max_tokens"], 2500)
        self.assertNotIn('"native"', out["system"])
        self.assertNotIn("native", out["result"][0][0])


class FuriganaTests(Case):
    def test_bad_readings_drop_the_whole_sentence(self):
        out = self.run_app("""
c = explain.clean_ruby
S = "佐藤さんに資料を送って行く"
good = [["佐藤", "さとう"], "さんに", ["資料", "しりょう"], "を", ["送って", "おくって"], ["行く", "いく"]]
print(json.dumps({
    "split": c(S, good),
    "names": c(S, good, ["佐藤"]),
    "not_the_same_text": c(S, good[:-1]),
    "changed_character": c(S, [["佐藤", "さとう"], "さんへ", ["資料", "しりょう"], "を送って行く"]),
    "latin_reading": c(S, [["佐藤", "Sato"], "さんに資料を送って行く"]),
    "html_reading": c(S, [["佐藤", "<img>"], "さんに資料を送って行く"]),
    "reading_on_kana": c(S, ["佐藤", ["さんに", "さんに"], "資料を送って行く"]),
    "kana_that_disagrees": c(S, ["佐藤さんに資料を", ["送って", "おくった"], "行く"]),
    "wrong_shape": c(S, {"佐藤": "さとう"}),
    "nested": c(S, [["佐藤", ["さとう"]], "さんに資料を送って行く"]),
    "nothing_annotated": c(S, [S]),
}))
""")
        self.assertEqual(out.pop("split"), [["佐藤", "さとう"], ["さんに"], ["資料", "しりょう"], ["を"],
                                            ["送", "おく"], ["って"], ["行", "い"], ["く"]])
        names = out.pop("names")
        self.assertEqual(names[0], ["佐藤"])
        self.assertEqual(names[2], ["資料", "しりょう"])
        self.assertEqual(set(out.values()), {None}, out)


if __name__ == "__main__":
    unittest.main()
