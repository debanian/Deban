"""Runs the interface's consent tests, so CI covers them without extra steps."""
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class InterfaceConsentTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js is required")
    def test_consent_flow_and_wording(self):
        result = subprocess.run([shutil.which("node"), "--test", "tests/ui_consent.test.mjs"],
                                cwd=ROOT, capture_output=True, text=True, encoding="utf-8", timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
