"""The real local server with one made-up meeting and document, for access_e2e.mjs."""
import os
import pathlib
import sys
import wave

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

data = pathlib.Path(os.environ["MC_DATA_DIR"])
if data.exists() and any(data.iterdir()):
    sys.exit("MC_DATA_DIR must be empty")
data.mkdir(parents=True, exist_ok=True)

import uvicorn

from app import access, config, db
from app.context import files
from app.server import app, pipeline

config.ensure_dirs()
recording = data / "audio" / "meeting-1.wav"
with wave.open(str(recording), "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(b"\0\0" * 32000)
mid = db.insert("meetings", {"title": "Weekly sync", "started_at": db.now(), "created_at": db.now(),
                             "status": "done", "audio_path": str(recording)})
db.insert("audio_segments", {"meeting_id": mid, "path": str(recording), "start_off": 0, "duration": 2})
db.insert("utterances", {"meeting_id": mid, "speaker_id": -1, "start_time": 0, "ts": db.now(), "text": "made-up line"})
(data / "plan.txt").write_text("made-up budget plan", encoding="utf-8")
files.add_file(str(data / "plan.txt"), "plan.txt")
pipeline.ready = True
pipeline.asr.engine = object()

for name in ("E2E_CODE_SCRIPT", "E2E_CODE_BROWSER"):
    access.add_code(os.environ[name])

uvicorn.run(app, host="127.0.0.1", port=config.get("port"), log_level="warning", access_log=False,
            timeout_graceful_shutdown=1)
