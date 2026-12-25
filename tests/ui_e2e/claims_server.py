"""The real local server for claims_e2e.mjs: no speech model, audio device or AI.

It starts with one finished meeting that has a participant, a selected document
and a 30 second recording. MC_DATA_DIR must be an empty temporary directory.
"""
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

import app.pipeline as meeting_pipeline
from app import access, config, consent, db
from app.context import files
from app.server import app, pipeline

for name in ("E2E_CODE_SCRIPT", "E2E_CODE_BROWSER"):
    access.add_code(os.environ[name])

config.ensure_dirs()
consent.set_voiceprint(False)
consent.set_recording_notice(False)

notes = data / "notes.txt"
notes.write_text("budget planning notes", encoding="utf-8")
document = files.add_file(str(notes), "Budget notes.txt")["id"]
person = db.insert("speakers", {"name": "Sato", "count": 1, "created_at": db.now()})
meeting = db.insert("meetings", {"title": "Planning", "started_at": db.now() - 3600, "created_at": db.now(),
                                 "status": "done", "duration": 30})
db.insert("meeting_participants", {"meeting_id": meeting, "speaker_id": person, "name": ""})
db.insert("meeting_contexts", {"meeting_id": meeting, "context_id": document, "name": "Budget notes.txt", "priority": 2})
for offset, text in ((2.0, "最初の発言です"), (11.0, "予算の話を始めます"), (21.0, "次回は金曜日です")):
    db.insert("utterances", {"meeting_id": meeting, "speaker_id": person, "start_time": offset,
                             "end_time": offset + 5, "ts": db.now() - 3600 + offset, "text": text})
audio = data / "audio" / "seed.wav"
audio.parent.mkdir(exist_ok=True)
with wave.open(str(audio), "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(16000)
    w.writeframes(bytes(16000 * 2 * 30))
db.insert("audio_segments", {"meeting_id": meeting, "path": str(audio), "start_off": 0, "duration": 30})
db.execute("UPDATE meetings SET audio_path=? WHERE id=?", (str(audio), meeting))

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


meeting_pipeline.ChannelVAD = SilentDetector

uvicorn.run(app, host="127.0.0.1", port=config.get("port"), log_level="warning", access_log=False,
            timeout_graceful_shutdown=1)
