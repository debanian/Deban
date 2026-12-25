"""Hurried requests ask the model to think less; what a provider refuses is left out.

The provider is a stub, so nothing here says whether a real model heeds it.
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
from app.llm import _connection

sent, refuse = [], {"fields": False, "all": False}
FIELDS = ("thinking", "reasoning_effort", "chat_template_kwargs")

def provider(request):
    body = json.loads(request.content)
    sent.append(body)
    if refuse["all"] or (refuse["fields"] and any(name in body for name in FIELDS)):
        return httpx.Response(400, json={"error": "unknown parameter"})
    if request.url.path.endswith("/messages"):
        return httpx.Response(200, json={"content": [{"type": "text", "text": "{}"}]})
    return httpx.Response(200, json={"choices": [{"message": {"content": "{}"}}]})

pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))

def use(provider_id, model="m", base_url="", **extra):
    if provider_id != "compatible":
        consent.acknowledge_ai(provider_id)
    pipeline.llm.connection = _connection({"provider": provider_id, "model": model, "api_key": "fixture-key",
                                           "base_url": base_url, **extra})
    pipeline.llm._valid = True

def added(role="opportunity", max_tokens=1400):
    before = len(sent)
    pipeline.llm.chat("system", "user", max_tokens, role=role)
    return [[{k: b[k] for k in FIELDS if k in b}, b.get("max_tokens", b.get("max_completion_tokens"))] for b in sent[before:]]

LOCAL = "http://127.0.0.1:1/v1"
"""

OFF = {"thinking": {"type": "disabled"}}
LOW = {"reasoning_effort": "low"}
BOTH = {"reasoning_effort": "low", "chat_template_kwargs": {"enable_thinking": False}}


class Case(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(PRELUDE + code, pathlib.Path(data_dir))


class ControlTests(Case):
    def test_each_provider_gets_what_its_documentation_gives(self):
        out = self.run_app("""
out = {}
for provider_id, model in (("anthropic", "m"), ("deepseek", "m"), ("gemini", "m"), ("kimi", "kimi-k3-x"), ("kimi_cn", "kimi-k2.6"),
                           ("kimi", "other"), ("openai", "m"), ("grok", "m"), ("openrouter", "m"), ("opencode_chat", "m"),
                           ("opencode_messages", "m")):
    use(provider_id, model)
    out[f"{provider_id} {model}"] = added()[0]
print(json.dumps(out))
""")
        self.assertEqual(out["anthropic m"], [OFF, 1400])
        self.assertEqual(out["deepseek m"], [OFF, 1400])
        self.assertEqual(out["gemini m"], [LOW, 4000])
        self.assertEqual(out["kimi kimi-k3-x"], [LOW, 4000])
        self.assertEqual(out["kimi_cn kimi-k2.6"], [OFF, 1400])
        for untouched in ("kimi other", "openai m", "grok m", "openrouter m", "opencode_chat m", "opencode_messages m"):
            self.assertEqual(out[untouched], [{}, 1400], untouched)

    def test_only_hurried_requests(self):
        out = self.run_app("""
use("anthropic")
print(json.dumps({role: added(role)[0][0] for role in ("opportunity", "answer", "translation", "summary", "memory", "classifier")}))
""")
        for role in ("opportunity", "answer", "translation"):
            self.assertEqual(out[role], OFF, role)
        for role in ("summary", "memory", "classifier"):
            self.assertEqual(out[role], {}, role)

    def test_an_own_server_is_asked_only_when_switched_on(self):
        out = self.run_app("""
use("compatible", base_url=LOCAL)
plain = added()[0]
use("compatible", base_url=LOCAL, less_thinking=True)
asked = added()[0]
use("openai", less_thinking=True)
print(json.dumps([plain, asked, added()[0], pipeline.llm.connection.less_thinking]))
""")
        self.assertEqual(out, [[{}, 1400], [BOTH, 4000], [{}, 1400], False])


class RefusalTests(Case):
    def test_left_out_after_a_400_and_for_the_rest_of_the_meeting(self):
        out = self.run_app("""
use("compatible", base_url=LOCAL, less_thinking=True)
refuse["fields"] = True
pipeline.meeting_id = 1
first, second = added(), added()
pipeline.meeting_id = 2
print(json.dumps([first, second, added()]))
""")
        self.assertEqual(out[0], [[BOTH, 4000], [{}, 1400]])
        self.assertEqual(out[1], [[{}, 1400]])
        self.assertEqual(out[2], [[BOTH, 4000], [{}, 1400]])

    def test_a_400_for_another_reason_is_still_an_error(self):
        out = self.run_app("""
use("compatible", base_url=LOCAL, less_thinking=True)
refuse["all"] = True
try:
    added()
    failed = None
except Exception as error:
    failed = str(error)
refuse["all"] = False
print(json.dumps([failed, added()[0]]))
""")
        self.assertEqual(out, ["http_400", [BOTH, 4000]])


if __name__ == "__main__":
    unittest.main()
