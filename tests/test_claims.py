"""What Deban says about documents, logs, alerts and telemetry is what it does.

Every case runs in its own process against a temporary data directory; speech
recognition and the AI provider are stubs.
"""
import ast
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest

from test_data_layer import ROOT, run

# A meeting driven through every feature that talks to the AI provider.
FLOW = """
import datetime, io, json, sys, time
import httpx
import numpy as np
from fastapi.testclient import TestClient
from app import config, consent, db, memory
from app.context import files, profile
from app.llm import _connection
from app.server import app, pipeline

bodies = []
reply = {"mode": "ok"}
def provider(request):
    body = json.loads(request.content)
    bodies.append(json.dumps(body, ensure_ascii=False))
    system = body["messages"][0]["content"]
    if reply["mode"] == "garbage":
        content = "MODELSECRET is not json"
    elif reply["mode"] == "bad-values":
        content = json.dumps({"type": "MODELSECRET", "confidence": "MODELSECRET", "situation": "MODELSECRET"})
    elif reply["mode"] == "no-verdict":
        content = json.dumps({"MODELSECRET": "MODELSECRET"})
    else:
        content = json.dumps({
            "type": "RESPOND", "confidence": 0.9, "situation": "MODELSECRET", "by": "MODELSECRET", "question": "MODELSECRET",
            "reply_src": "MODELSECRET", "why": "MODELSECRET", "out": "MODELSECRET", "src": "MODELSECRET",
            "title": "MODELSECRET", "points": [{"text": "MODELSECRET", "uid": 1}], "summary": [{"text": "MODELSECRET"}],
            "todos": [{"text": "MODELSECRET", "owner": "me"}], "facts": [{"kind": "commit", "text": "MODELSECRET", "uid": 1}],
            "terms": ["MODELSECRET"], "rules": [{"desc": "MODELSECRET", "keywords": ["MODELSECRET"]}]})
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

config.update({"my_names": ["デバン"], "src_lang": "ja", "out_lang": "en", "self_name": "SELFSECRET"})
consent.acknowledge_ai("openai")
consent.set_voiceprint(False)
pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
pipeline.llm.connection = _connection({"provider": "openai", "model": "m", "api_key": "fixture-key"})
pipeline.llm._valid = True
pipeline.ready = True
pipeline.asr.engine = object()
client = TestClient(app, base_url="http://127.0.0.1:8765",
                    headers={"Authorization": "Bearer " + __import__("app.access").access.token()})

chosen = files.add_text("DOCNAMESECRET", "budget planning SELECTEDDOC details")
other = files.add_text("never picked", "budget planning UNSELECTEDDOC salary table")
earlier = files.add_text("会议简介 01-01", "budget planning OLDBRIEF from another meeting")
speaker = pipeline.speakers.create_placeholder("NAMESECRET")

def say(line, channel="sys"):
    pipeline.asr.transcribe = lambda audio, language=None: (line, "ja")
    pipeline._process_segment(pipeline.meeting_id, channel, datetime.datetime.now(), np.zeros(16000 * 4, dtype=np.float32))

def meeting(selected):
    profile.save({"name": "PROFILESECRET", "expertise": ["budget"], "keywords_ext": {}})
    mid = pipeline.start_meeting(context_ids=selected, brief="BRIEFSECRET budget planning", role="ROLESECRET",
                                 participants=[speaker])
    for line in ("デバンさん budget planning はいつ SPOKENSECRET ですか", "では budget planning の共有 SPOKENSECRET を続けます",
                 "最後に budget planning の宿題 SPOKENSECRET を確認します"):
        say(line)
    say("私が budget planning の資料 SPOKENSECRET を用意します", "mic")
    # Read back from the database: a translation worker may be draining the queue.
    buffer = [{"uid": u["id"], "ts": u["ts"], "spk": u["speaker_id"], "text": u["text"], "zh": ""}
              for u in db.query("SELECT * FROM utterances WHERE meeting_id=? ORDER BY id", (mid,))]
    uid = buffer[0]["uid"]
    pipeline._extract_meeting_terms(mid)
    ev = pipeline.reasoning.evaluate(mid, uid, "budget planning SPOKENSECRET", 0, ["#1 A: budget planning"], [], lane="name")
    if ev:
        pipeline.reasoning.expand_stances(ev["iv_id"])
    pipeline.reasoning.evaluate(mid, uid, "budget planning SPOKENSECRET", 0, [], [], lane="name_fuzzy")
    pipeline._summarize(mid, buffer)
    pipeline._summarize(mid, buffer)
    pipeline._refine_topics(mid)
    pipeline._final_summary(mid)
    memory.extract_from_meeting(mid, pipeline.llm, "Japanese")
    profile.expand_keywords(pipeline.llm)
    client.post(f"/api/meeting/{mid}/ask", json={"question": "budget planning QUESTIONSECRET?"})
    client.post(f"/api/utterance/{uid}/split", json={"text1": "budget", "text2": "planning", "speaker_id2": 0})
    client.post(f"/api/meeting/{mid}/rename", json={"title": "TITLESECRET"})
    pipeline.detach_speaker(0)
    anon = db.query_one("SELECT speaker_id s FROM utterances WHERE meeting_id=? AND speaker_id > 0", (mid,))
    if anon:
        pipeline.reassign_speaker(anon["s"], speaker)
    return mid

def finish():
    mid = pipeline.meeting_id
    pipeline.state, pipeline.meeting_id = "idle", None
    return mid
"""


class DocumentTests(unittest.TestCase):
    def run_app(self, code):
        with tempfile.TemporaryDirectory() as data_dir:
            return run(FLOW + code, pathlib.Path(data_dir))

    def test_only_selected_documents_reach_any_request(self):
        out = self.run_app("""
meeting([chosen["id"]])
print(json.dumps({"requests": len(bodies), "selected": sum("SELECTEDDOC" in b and "UNSELECTEDDOC" not in b for b in bodies),
                  "unselected": sum("UNSELECTEDDOC" in b for b in bodies), "old_brief": sum("OLDBRIEF" in b for b in bodies),
                  "brief": sum("BRIEFSECRET" in b for b in bodies)}))
""")
        self.assertGreater(out["requests"], 8)
        self.assertGreater(out["selected"], 0)
        self.assertEqual([out["unselected"], out["old_brief"]], [0, 0])
        self.assertGreater(out["brief"], 0)  # typed for this meeting, so it is selected

    def test_no_selection_sends_no_document(self):
        out = self.run_app("""
meeting([])
print(json.dumps({"requests": len(bodies),
                  "documents": sum(any(m in b for m in ("SELECTEDDOC", "UNSELECTEDDOC", "OLDBRIEF")) for b in bodies),
                  "without_meeting": files.retrieve("budget planning")}))
""")
        self.assertGreater(out["requests"], 8)
        self.assertEqual(out["documents"], 0)
        self.assertEqual(out["without_meeting"], [])

    def test_the_search_is_confined_before_its_limit(self):
        out = self.run_app("""
for i in range(40):
    files.add_text(f"noise {i}", f"budget planning number {i}")
late = files.add_text("late", "budget planning LATEDOC 予算")
mid = db.insert("meetings", {"started_at": 1, "created_at": 1})
db.insert("meeting_contexts", {"meeting_id": mid, "context_id": late["id"]})
print(json.dumps([[c["name"] for c in files.retrieve(q, meeting_id=mid)] for q in ("budget planning", "予算", "nothing-matches")]))
""")
        # Full-text search, the substring fallback for short queries, and no hit.
        self.assertEqual(out, [["late"], ["late"], []])


class LogTests(unittest.TestCase):
    SECRETS = ["SPOKENSECRET", "MODELSECRET", "NAMESECRET", "SELFSECRET", "ROLESECRET", "TITLESECRET",
               "DOCNAMESECRET", "BRIEFSECRET", "PROFILESECRET", "QUESTIONSECRET", "LIBRARYSECRET", "デバン", "budget"]

    def test_a_whole_meeting_and_its_failures_leave_no_content(self):
        with tempfile.TemporaryDirectory() as data_dir:
            data = pathlib.Path(data_dir)
            out = run("""
import io, sys
stderr = io.StringIO()
real, sys.stderr = sys.stderr, stderr
def crashed(kind, error, tb):
    import traceback
    traceback.print_exception(kind, error, tb, file=real)
sys.excepthook = crashed
from app.logging_setup import setup
setup()
sys.excepthook, report = crashed, sys.excepthook
""" + FLOW + """
import asyncio, logging, threading, warnings, urllib.request
import uvicorn

for worker in (pipeline._engine_worker, pipeline._translate_worker):
    threading.Thread(target=worker, daemon=True).start()
meeting([chosen["id"]])
for mode in ("ok", "garbage", "bad-values", "no-verdict"):
    reply["mode"] = mode
    mid = pipeline.meeting_id
    uid = db.query_one("SELECT id FROM utterances WHERE meeting_id=? ORDER BY id", (mid,))["id"]
    pipeline.engine_q.put((mid, uid, "SPOKENSECRET", 0, "name", time.time()))
    pipeline.translate_q.put((mid, uid, {"uid": uid, "text": "SPOKENSECRET", "spk": 0}, "ja"))
    try:
        pipeline.reasoning.evaluate(mid, uid, "SPOKENSECRET", 0, [], [], lane="topic_keyword")
        pipeline._summarize(mid, [{"uid": uid, "ts": 1, "spk": 0, "text": "SPOKENSECRET", "zh": ""}])
    except Exception:
        logging.getLogger("pipeline").exception("summary failed")
    time.sleep(0.5)

# A fault of the program's own, with what was said in its message.
def broken(*args, **kwargs):
    raise ValueError("SPOKENSECRET")
evaluate, pipeline.reasoning.evaluate = pipeline.reasoning.evaluate, broken
pipeline.engine_q.put((pipeline.meeting_id, uid, "SPOKENSECRET", 0, "name", time.time()))
time.sleep(0.5)
pipeline.reasoning.evaluate = evaluate

# Messages Deban does not write.
library = logging.getLogger("some.library")
library.warning("could not parse LIBRARYSECRET")
library.warning("value was %s", "LIBRARYSECRET")
warnings.warn("LIBRARYSECRET")
try:
    {}["LIBRARYSECRET"]
except KeyError:
    logging.getLogger("uvicorn.error").exception("Exception in LIBRARYSECRET")

def crash():
    raise ValueError("LIBRARYSECRET")
thread = threading.Thread(target=crash); thread.start(); thread.join()
try:
    crash()
except ValueError:
    report(*sys.exc_info())

async def failing():
    async def app_(scope, receive, send):
        if scope["type"] == "http":
            raise RuntimeError("LIBRARYSECRET")
    server = uvicorn.Server(uvicorn.Config(app_, host="127.0.0.1", port=0, log_level="warning", log_config=None, lifespan="off"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        await asyncio.to_thread(urllib.request.urlopen, f"http://127.0.0.1:{port}/", None, 5)
    except Exception:
        pass
    server.should_exit = True
    await task
asyncio.run(failing())
finish()
sys.stderr = real
print(json.dumps({"log": (config.DATA_DIR / "app.log").read_text(encoding="utf-8"), "stderr": stderr.getvalue()}))
""", data)
        for name, text in out.items():
            for secret in self.SECRETS:
                line = next((x for x in text.splitlines() if secret in x), "")
                self.assertNotIn(secret, text, f"{name}: {line}")
        log = out["log"]
        for kept in ("utt #", "candidate lane=name", "engine failed (lane=name): ValueError", "LLMUnavailable(no_usable_answer)", "KeyError",
                     "uncaught exception in a background thread", "RuntimeError", "message withheld"):
            self.assertIn(kept, log)

    def test_no_log_call_passes_content_or_exception_objects(self):
        unsafe = {"e", "ex", "error", "text", "wtext", "title", "question", "brief", "terms", "rules", "data",
                  "old_name", "new_name", "line", "prompt", "raw", "answer", "reply"}
        methods = {"debug", "info", "warning", "error", "exception", "critical"}
        allowed_wrappers = {"len", "describe", "int", "bool", "isinstance", "_for_log"}
        problems = []

        def look(node, where):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) in allowed_wrappers:
                return
            if isinstance(node, ast.Subscript) and getattr(node.slice, "value", None) in ("uid", "spk", "id"):
                return
            if isinstance(node, ast.Name) and node.id in unsafe:
                problems.append(f"{where}: {node.id}")
            if isinstance(node, ast.Subscript) and getattr(node.slice, "value", None) in ("text", "title", "name"):
                problems.append(f"{where}: [{node.slice.value!r}]")
            if isinstance(node, ast.Call) and getattr(node.func, "attr", None) in ("disp", "name", "dumps"):
                problems.append(f"{where}: {node.func.attr}()")
            for child in ast.iter_child_nodes(node):
                look(child, where)

        for path in [ROOT / "main.py", *sorted((ROOT / "app").rglob("*.py"))]:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in methods
                        and getattr(node.func.value, "id", None) in ("log", "_log", "logger")):
                    for argument in node.args:
                        look(argument, f"{path.name}:{node.lineno}")
        self.assertEqual(problems, [])
        self.assertIn("log_config=None", (ROOT / "main.py").read_text(encoding="utf-8"))

    def test_old_logs_are_removed_once(self):
        with tempfile.TemporaryDirectory() as data_dir, tempfile.TemporaryDirectory() as appdata:
            data = pathlib.Path(data_dir)
            shells = [pathlib.Path(appdata) / name / "logs" for name in ("Deban", "Deban-Desktop")]
            for shell in shells:
                shell.mkdir(parents=True)
            old = [data / "app.log", data / "app.log.1", data / "app.log.3",
                   *(shell / "backend.log" for shell in shells)]
            for path in old:
                path.write_text("SPOKENSECRET", encoding="utf-8")
            (data / "config.json").write_text("{}")
            code = """
import json
from app.logging_setup import remove_old_logs
remove_old_logs()
print(json.dumps({}))
"""
            run(code, data, {"MC_LAUNCHER": "windows-tauri", "LOCALAPPDATA": appdata})
            self.assertEqual([p.exists() for p in old[:3]], [False] * 3)
            self.assertEqual([p.read_text(encoding="utf-8") for p in old[3:]], ["", ""])  # emptied: the shell holds it open
            self.assertTrue((data / "config.json").exists())
            # Logs written from now on stay.
            (data / "app.log").write_text("new", encoding="utf-8")
            run(code, data)
            self.assertEqual((data / "app.log").read_text(encoding="utf-8"), "new")

    def test_the_folder_of_the_deban_released_before_november_2026_is_left_alone(self):
        for marker in ("account.json", "accounts"):
            with tempfile.TemporaryDirectory() as data_dir, tempfile.TemporaryDirectory() as appdata:
                other = pathlib.Path(appdata) / "Deban"
                (other / "logs").mkdir(parents=True)
                (other / marker).mkdir()
                (other / "logs" / "backend.log").write_text("theirs", encoding="utf-8")
                run("from app.logging_setup import remove_old_logs\nremove_old_logs()\nprint('{}')",
                    pathlib.Path(data_dir), {"MC_LAUNCHER": "windows-tauri", "LOCALAPPDATA": appdata})
                self.assertEqual((other / "logs" / "backend.log").read_text(encoding="utf-8"), "theirs")

    def test_a_second_launch_leaves_the_running_instance_alone(self):
        from app.instance import InstanceLock
        with tempfile.TemporaryDirectory() as data_dir:
            data = pathlib.Path(data_dir)
            (data / "app.log").write_text("belongs to the running one\n", encoding="utf-8")
            lock = InstanceLock(data)
            self.assertTrue(lock.acquire())
            try:
                import os
                result = subprocess.run([sys.executable, "main.py"], cwd=ROOT, capture_output=True, timeout=60,
                                        env={**os.environ, "MC_DATA_DIR": str(data)})
            finally:
                lock.release()
            self.assertEqual(result.returncode, 1)
            self.assertTrue((data / "app.log").read_text(encoding="utf-8").startswith("belongs to the running one\n"))
            self.assertFalse((data / "logs-cleared").exists())


class AlertRequestTests(unittest.TestCase):
    CODE = """
reply["mode"] = "ok"
from app.events import bus
def judged():
    del bodies[:]
    seen, _ = bus.subscribe()
    while not pipeline.engine_q.empty():
        pipeline.engine_q.get()
    pipeline.state, pipeline.meeting_id = "idle", None
    mid = pipeline.start_meeting()
    say("デバンさん budget planning はいつですか")
    queued = pipeline.engine_q.qsize()
    pre = 0
    while not seen.empty():
        pre += seen.get()["type"] == "intervention_pre"
    bus.unsubscribe(seen)
    uid = db.query_one("SELECT id FROM utterances WHERE meeting_id=?", (mid,))["id"]
    ev = pipeline.reasoning.evaluate(mid, uid, "デバンさん", 0, [], [], lane="name")
    return [queued, pre, sum("RESPOND" in b for b in bodies), bool(ev)]
types = ("respond", "consider", "contribute", "ask")
results = {}
for name, patch in {"master_off": {"alerts_enabled": False}, "every_type_off": {f"alert_{t}": False for t in types},
                    "one_left": {f"alert_{t}": t == "consider" for t in types}, "all_on": {}}.items():
    config.update({"alerts_enabled": True, **{f"alert_{t}": True for t in types}, **patch})
    results[name] = judged()
print(json.dumps(results))
"""

    def test_nothing_is_asked_when_no_alert_can_be_shown(self):
        with tempfile.TemporaryDirectory() as data_dir:
            out = run(FLOW + self.CODE, pathlib.Path(data_dir))
        self.assertEqual(out["master_off"], [0, 0, 0, False])
        self.assertEqual(out["every_type_off"], [0, 0, 0, False])
        for name in ("one_left", "all_on"):
            self.assertEqual(out[name][:3], [1, 1, 1], name)


class TelemetryTests(unittest.TestCase):
    def test_hugging_face_telemetry_is_off_before_the_library_loads(self):
        with tempfile.TemporaryDirectory() as data_dir:
            out = run("""
import json, os, sys
seen = []
class Spy:
    def find_spec(self, name, path=None, target=None):
        if name == "huggingface_hub":
            seen.append(os.environ.get("HF_HUB_DISABLE_TELEMETRY"))
sys.meta_path.insert(0, Spy())
assert "huggingface_hub" not in sys.modules
import main                       # what the desktop shells start
from app.server import pipeline
import faster_whisper, speechbrain.utils.fetching
from huggingface_hub import constants
print(json.dumps({"at_import": seen[:1], "effective": bool(constants.HF_HUB_DISABLE_TELEMETRY)}))
""", pathlib.Path(data_dir), {"HF_HUB_DISABLE_TELEMETRY": "0"})
        self.assertEqual(out, {"at_import": ["1"], "effective": True})


if __name__ == "__main__":
    unittest.main()
