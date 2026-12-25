"""“Restore Command shortcuts for cut, copy, paste, and select all.”

Builds tests/mac/menu_check.swift with the menu taken from native/mac/main.swift,
so it runs on macOS with the Swift compiler only.
"""
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "needs macOS and Swift")
class MacMenuTests(unittest.TestCase):
    def test_command_shortcuts_reach_the_focused_view_and_the_page(self):
        shell = (ROOT / "native/mac/main.swift").read_text(encoding="utf-8")
        start = shell.index("private func installMainMenu() {")
        menu = shell[start:shell.index("\n    }\n", start)].replace("private func", "func") + "\n}\n"
        with tempfile.TemporaryDirectory() as temporary:
            work = pathlib.Path(temporary)
            (work / "home").mkdir()
            (work / "menu.swift").write_text("import AppKit\n" + menu, encoding="utf-8")
            shutil.copy(ROOT / "tests/mac/menu_check.swift", work / "main.swift")
            build = subprocess.run(["swiftc", str(work / "menu.swift"), str(work / "main.swift"), "-o", str(work / "check")],
                                   capture_output=True, text=True, timeout=600)
            self.assertEqual(build.returncode, 0, build.stderr[-3000:])
            run = subprocess.run([str(work / "check")], capture_output=True, text=True, timeout=120,
                                 env={"CFFIXED_USER_HOME": str(work / "home"), "HOME": str(work / "home")})
            self.assertEqual(run.returncode, 0, run.stdout[-2000:] + run.stderr[-2000:])
            out = json.loads(run.stdout.strip().splitlines()[-1])
        self.assertEqual(out["actions"], ["cut", "copy", "paste", "selectAll"], out)
        self.assertEqual(out["selected in the page"], [0, 6], out)


if __name__ == "__main__":
    unittest.main()
