"""The first meeting does not wait for the speech detector to load: a browser gives up on it."""
import unittest

from test_erase import Case


class PreparationTests(Case):
    def test_meetings_cannot_start_until_the_speech_detector_is_loaded(self):
        out = self.run_app("""
pipeline.asr.engine = None
seen = []
def warmup():
    pipeline.asr.engine = object()
    seen.append(("warmup", pipeline.can_record))
pipeline.asr.warmup = warmup
meeting_pipeline.preload_vad = lambda: seen.append(("detector", pipeline.can_record))
consent.set_voiceprint(False)
pipeline.prepare_models()
for _ in range(100):
    if pipeline.can_record:
        break
    time.sleep(0.05)
print(json.dumps([seen, pipeline.can_record]))
""")
        self.assertEqual(out, [[["warmup", False], ["detector", False]], True])

    def test_preparing_loads_torch_so_the_first_meeting_does_not(self):
        out = self.run_app("""
import sys
from app import vad
before = "torch" in sys.modules
vad.preload()
print(json.dumps([before, "torch" in sys.modules, vad._silero_cls not in (None, False)]))
""")
        self.assertEqual(out, [False, True, True])


if __name__ == "__main__":
    unittest.main()
