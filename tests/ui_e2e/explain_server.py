"""The real local server and pipeline with speech recognition and the AI stubbed,
for explain_e2e.mjs. MC_DATA_DIR must be an empty temporary directory; UI_LANG
and SRC_LANG choose the interface and meeting languages.
"""
import datetime
import json
import os
import pathlib
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

data = pathlib.Path(os.environ["MC_DATA_DIR"])
if data.exists() and any(data.iterdir()):
    sys.exit("MC_DATA_DIR must be empty")
data.mkdir(parents=True, exist_ok=True)

import httpx
import uvicorn
from fastapi.routing import APIRoute

from app import config, consent
from app.llm import _connection
from app.server import app, pipeline

UI, SRC = os.environ.get("UI_LANG", "zh"), os.environ.get("SRC_LANG", "ja")
config.update({"ui_lang": UI, "src_lang": SRC, "out_lang": "zh", "my_names": ["デバン", "Deban"],
               "translate_default": False})
consent.set_recording_notice(False)
consent.set_voiceprint(False)
consent.acknowledge_ai("openai")

# Invented sample content. These are not real model outputs.
MEETING = {
    "ja": {
        "lines": ["今週の進捗を共有します。", "新しい資料は金曜日が締め切りです。", "デバンさん、資料の確認はいつできますか。"],
        "question": "資料の確認はいつできるか", "why": "名前を呼ばれて質問された", "guide": "確認してから答えると伝える",
        "reply": "確認して、すぐご連絡します。",
        "ruby": [["確認", "かくにん"], "して、すぐご", ["連絡", "れんらく"], "します。"],
        "other": {"positive": "はい、確認して折り返します。", "negative": "すみません、確認してからお返事させてください。"},
        "summary": "新しい資料の締め切りは金曜日", "todo": "デバンが資料を確認する",
    },
    "en": {
        "lines": ["Let me share this week's progress.", "The new document is due on Friday.", "Deban, when can you review the document?"],
        "question": "When can the document be reviewed?", "why": "You were asked by name", "guide": "Say you will check and reply",
        "reply": "Let me check and get back to you shortly.", "ruby": [],
        "other": {"positive": "Sure, let me check and get back to you.", "negative": "Sorry, let me check before I answer."},
        "summary": "The new document is due on Friday", "todo": "Deban reviews the document",
    },
}[SRC]
NATIVE = {
    "zh": {"ask": "对方问你什么时候能看完这份资料。", "reply": "我确认一下，马上回复您。", "positive": "好的，我确认后回复您。",
           "negative": "抱歉，请让我确认后再答复。", "summary": "新资料周五截止", "todo": "由你确认资料"},
    "zh-Hant": {"ask": "對方問你什麼時候能看完這份資料。", "reply": "我確認一下，馬上回覆您。", "positive": "好的，我確認後回覆您。",
                "negative": "抱歉，請讓我確認後再答覆。", "summary": "新資料週五截止", "todo": "由你確認資料"},
    "en": {"ask": "You are asked when you can check the document.", "reply": "Let me check and get back to you shortly.",
           "positive": "Sure, let me check and get back to you.", "negative": "Sorry, let me check before I answer.",
           "summary": "The new document is due on Friday", "todo": "You check the document"},
    "ja": {"ask": "資料をいつ確認できるか聞かれています。", "reply": "確認して、すぐご連絡します。", "positive": "はい、確認して折り返します。",
           "negative": "すみません、確認してからお返事させてください。", "summary": "新しい資料の締め切りは金曜日", "todo": "資料を確認する"},
}[UI]
if os.environ.get("MARKUP"):
    # Still Chinese sentences: an explanation in another language is left out.
    NATIVE = {**NATIVE, "ask": "对方问你<b onclick=alert(1)>什么时候</b>能看完这份资料。",
              "reply": "我确认一下，马上回复您。<img src=x onerror=alert(1)>"}

counts = {"requests": [], "explanation_sent_at": None, "alert_sent_at": None}


def answer(system):
    """Which request this is, and what a model might say."""
    if "RESPOND" in system:
        content = {"type": "RESPOND", "confidence": 0.95, "urgency": "high", "by": "話者1", "question": MEETING["question"],
                   "context_points": [], "stance": "neutral", "situation": "question", "reply_guide": MEETING["guide"],
                   "reply_src": MEETING["reply"], "why": MEETING["why"], "sources": {}}
        if "ask_native" in system:
            content.update(ask_native=NATIVE["ask"], reply_meaning=NATIVE["reply"], reply_ruby=MEETING["ruby"])
        return "alert", content
    if '"positive"' in system:
        return "stances", {k: {"guide": MEETING["guide"], "src": MEETING["other"][k],
                               **({"meaning": NATIVE[k]} if '"meaning"' in system else {})} for k in ("positive", "negative")}
    if '"decisions"' in system:
        def item(text, key, **extra):
            return {"text": text, "uid": 1, **({"native": NATIVE[key]} if '"native"' in system else {}), **extra}
        return "summary", {"summary": [item(MEETING["summary"], "summary")], "decisions": [],
                           "todos": [item(MEETING["todo"], "todo", owner="me")]}
    return "other", {}


class Stream(httpx.SyncByteStream):
    def __init__(self, text):
        self.text = text

    def __iter__(self):
        cut = self.text.index('"ask_native"') + len('"ask_native": "') if '"ask_native"' in self.text else len(self.text)
        yield ("data: " + json.dumps({"choices": [{"delta": {"content": self.text[:cut]}}]}) + "\n\n").encode()
        counts["alert_sent_at"] = time.time()
        time.sleep(2.5)  # the explanation takes a while
        counts["explanation_sent_at"] = time.time()
        yield ("data: " + json.dumps({"choices": [{"delta": {"content": self.text[cut:]}}]}) + "\n\n").encode()
        yield b"data: [DONE]\n\n"


def provider(request):
    body = json.loads(request.content)
    system = body["messages"][0]["content"]
    kind, content = answer(system)
    counts["requests"].append([kind, bool(body.get("stream"))])
    text = json.dumps(content, ensure_ascii=False)
    if body.get("stream"):
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, stream=Stream(text))
    return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
pipeline.llm.connection = _connection({"provider": "openai", "model": "example-model", "api_key": "fixture-key"})
pipeline.llm._valid = True
pipeline.ready = True
pipeline.asr.engine = object()
for worker in (pipeline._asr_worker, pipeline._engine_worker):
    threading.Thread(target=worker, daemon=True).start()


def say():
    """One remote speaker says the three lines, ending with the user's name."""
    for line in MEETING["lines"]:
        pipeline.asr.transcribe = lambda audio, language=None, line=line: (line, SRC)
        pipeline._process_segment(pipeline.meeting_id, "sys", datetime.datetime.now(),
                                  __import__("numpy").zeros(16000 * 4, dtype="float32"))
    return {}


app.router.routes.insert(0, APIRoute("/__test/say", say, methods=["GET"]))
app.router.routes.insert(0, APIRoute("/__test", lambda: counts, methods=["GET"]))

from app import access

for name in ("E2E_CODE_SCRIPT", "E2E_CODE_BROWSER"):
    access.add_code(os.environ[name])

uvicorn.run(app, host="127.0.0.1", port=config.get("port"), log_level="warning", access_log=False,
            timeout_graceful_shutdown=1)
