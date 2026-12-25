"""A meeting that ends by itself without a word is not reported as saved."""
import unittest

from test_erase import Case

# meeting_done is what the interface turns into "saved" or into the warning.
LISTEN = """
from app.events import bus
events, _ = bus.subscribe()

def done():
    while True:
        ev = events.get(timeout=10)
        if ev["type"] == "meeting_done":
            return ev["no_speech"]

def archiver():
    # Stands in for the recognition worker, which is not running here.
    while True:
        item = pipeline.transcribe_q.get()
        if item[0] is None:
            item[3].set()

import threading

def start():
    return client.post("/api/meeting/start", json={"consent": True}).json()["meeting_id"]

def say(mid):
    db.insert("utterances", {"meeting_id": mid, "speaker_id": 0, "start_time": 1.0, "ts": time.time(), "text": "おはようございます"})
"""


class NoSpeechTests(Case):
    def test_only_a_meeting_that_ended_by_itself_without_speech_is_flagged(self):
        out = self.run_app(LISTEN + """
threading.Thread(target=archiver, daemon=True).start()
result = {}
client.post(f"/api/meeting/{start()}/capture-ended")
result["lost_silent"] = done()
pipeline.end_meeting(expected_mid=start())
result["auto_silent"] = done()
start()
client.post("/api/meeting/end")
result["user_silent"] = done()
mid = start(); say(mid)
client.post(f"/api/meeting/{mid}/capture-ended")
result["lost_after_speech"] = done()
print(json.dumps(result))
""")
        self.assertEqual(out, {"lost_silent": True, "auto_silent": True,
                               "user_silent": False, "lost_after_speech": False})

    def test_a_line_still_being_recognised_counts_as_speech(self):
        out = self.run_app(LISTEN + """
mid = start()
client.post(f"/api/meeting/{mid}/capture-ended")
say(mid)  # recognised after the meeting ended, before the queue is drained
threading.Thread(target=archiver, daemon=True).start()
print(json.dumps(done()))
""")
        self.assertFalse(out)


if __name__ == "__main__":
    unittest.main()
