"""The real local server with everything outside it stubbed, for consent_e2e.mjs.

No speech model, no audio device and no AI provider is touched. The data
directory must be an empty temporary one, given in MC_DATA_DIR.
"""
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

data = pathlib.Path(os.environ["MC_DATA_DIR"])
if data.exists() and any(data.iterdir()):
    sys.exit("MC_DATA_DIR must be empty")
data.mkdir(parents=True, exist_ok=True)

import httpx
import numpy as np
import uvicorn

import app.pipeline as meeting_pipeline
from app import config, db
from app.server import app, pipeline

# Someone who used Deban before: a saved AI connection and stored voiceprints.
config.ensure_dirs()
(data / "ai-connection.json").write_text(json.dumps(
    {"provider": "openai", "model": "example-model", "api_key": "fixture-key"}))
db.insert("speakers", {"name": "Sato", "count": 3, "created_at": db.now(),
                       "embedding": np.array([1.0, 0.0]).tobytes()})
np.save(data / "speakers" / "self.npy", np.array([0.0, 1.0, 5.0]))

counts = {"meetings_started": 0, "ai_requests": []}


def provider(request):
    counts["ai_requests"].append(request.content.decode())
    return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}],
                                     "content": [{"type": "text", "text": "OK"}]})


from app.llm import _connection

pipeline.llm._client = httpx.Client(transport=httpx.MockTransport(provider))
pipeline.llm.connection = _connection(json.loads((data / "ai-connection.json").read_text()))
pipeline.llm._valid = True
pipeline.speakers.reload()
pipeline.speakers._load_self()
pipeline.ready = True
pipeline.asr.engine = object()


class SilentDetector:
    def __init__(self, *args, **kwargs):
        pass

    def feed(self, samples):
        pass

    def flush(self):
        pass

    def speech_ratio(self, *args, **kwargs):
        return 0.0


# Speech detection is not under test, and loading its model can make the start
# request so slow on a busy machine that the browser gives up on the capture.
meeting_pipeline.ChannelVAD = SilentDetector
start = pipeline.start_meeting


def counted_start(*args, **kwargs):
    counts["meetings_started"] += 1
    return start(*args, **kwargs)


pipeline.start_meeting = counted_start
app.router.routes.insert(0, __import__("fastapi").routing.APIRoute("/__test", lambda: counts, methods=["GET"]))

from app import access

for name in ("E2E_CODE_SCRIPT", "E2E_CODE_BROWSER"):
    access.add_code(os.environ[name])

uvicorn.run(app, host="127.0.0.1", port=config.get("port"), log_level="warning", access_log=False,
            timeout_graceful_shutdown=1)
