"""What the user is told when the AI model is too slow or returns nothing.

The provider is a stub.
"""
import pathlib
import tempfile
import unittest

from test_data_layer import run

PRELUDE = """
import json, threading, time
import httpx
from app import config, consent, db
from app.events import bus
from app.pipeline import pipeline
from app.llm import _connection

VERDICT = {"type": "NONE", "confidence": 0.9, "urgency": "low", "by": "A", "question": "", "context_points": [],
           "stance": "neutral", "situation": "other", "reply_guide": "", "reply_src": "", "why": "", "sources": {}}
answer = {"mode": "empty"}

def provider(request):
    if answer["mode"] == "timeout":
        raise httpx.ReadTimeout("slow")
    content = {"empty": "", "cut": '{"type": "RESP', "object": "{}", "array": "[]", "none": json.dumps(VERDICT)}[answer["mode"]]
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

consent.acknowledge_ai("openai")
config.update({"my_names": ["デバン"], "src_lang": "ja", "ui_lang": "ja"})
pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
pipeline.llm.connection = _connection({"provider": "openai", "model": "m", "api_key": "fixture-key"})
pipeline.llm._valid = True
mid = db.insert("meetings", {"started_at": 1, "created_at": 1})
pipeline.meeting_id, pipeline.state = mid, "recording"
uid = db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 1, "ts": 1, "text": "デバンさん"})
threading.Thread(target=pipeline._engine_worker, daemon=True).start()

sent = []
publish = bus.publish
def record(event, store=True):
    sent.append(event)
    publish(event, store)
bus.publish = record

def judge(lane, mode, queued=0):
    answer["mode"] = mode
    before = len(sent)
    pipeline.engine_q.put((mid, uid, "デバンさん、いつですか", 0, lane, time.time() - queued))
    # A marker behind it: the queue is taken in order by the one worker.
    for _ in range(500):
        if pipeline.engine_q.empty():
            break
        time.sleep(0.01)
    time.sleep(0.3)
    return [e for e in sent[before:] if e["type"] in ("intervention_cancel", "alert_missed")]
"""


class Case(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(PRELUDE + code, pathlib.Path(data_dir))


class NameCallTests(Case):
    def test_an_empty_or_unreadable_answer_is_a_failure_not_a_no(self):
        out = self.run_app("""
out = {mode: judge("name", mode) for mode in ("empty", "cut", "object", "array", "timeout")}
# A name call alerts whatever the model says, so a real "no" is tried on an alert rule.
out["none"] = judge("user_rule", "none")
print(json.dumps(out))
""")
        for mode in ("empty", "cut", "object", "array", "timeout"):
            self.assertEqual([(e["type"], e["reason"]) for e in out[mode]], [("intervention_cancel", "error")], mode)
        self.assertEqual([(e["type"], e["reason"]) for e in out["none"]], [("intervention_cancel", "none")])


class OtherAlertTests(Case):
    def test_said_once_in_a_meeting(self):
        out = self.run_app("""
first = judge("question+keyword", "empty")
again = judge("question+keyword", "timeout")
mid = pipeline.meeting_id = db.insert("meetings", {"started_at": 2, "created_at": 2})
next_meeting = judge("question+keyword", "timeout")
print(json.dumps([first, again, next_meeting]))
""")
        self.assertEqual([[e["type"] for e in part] for part in out], [["alert_missed"], [], ["alert_missed"]])

    def test_an_answer_that_no_alert_is_needed_says_nothing(self):
        out = self.run_app("""
print(json.dumps(judge("question+keyword", "none")))
""")
        self.assertEqual(out, [])

    def test_a_candidate_that_waited_too_long_is_said_too(self):
        out = self.run_app("""
print(json.dumps(judge("question+keyword", "none", queued=60)))
""")
        self.assertEqual([e["type"] for e in out], ["alert_missed"])


class ConnectionCheckTests(Case):
    def test_the_reason_of_a_failed_check_is_kept_until_it_passes(self):
        out = self.run_app("""
out = []
for mode in ("timeout", "empty", "none"):
    answer["mode"] = mode
    pipeline.llm.verify_saved()
    state = [e for e in sent if e["type"] == "state"][-1]
    out.append([pipeline.llm.available, state["llm_error"], pipeline.llm.settings().get("check_error"),
                pipeline.snapshot()["llm_error"]])
print(json.dumps(out))
""")
        self.assertEqual(out, [[False, "timeout", "timeout", "timeout"],
                               [False, "empty_response", "empty_response", "empty_response"],
                               [True, "", None, ""]])


if __name__ == "__main__":
    unittest.main()
