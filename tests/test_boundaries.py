"""Guards for two statements made about the product.

1. The only places Deban connects to are the ones in the network inventory.
2. No prompt asks a model to judge anyone's emotion.

A failure here means the statement changed: update the privacy wording and get
it reviewed, do not just extend the list.
"""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
URL = re.compile(r"https?://([A-Za-z0-9.\-\[\]{}:]+)")

# Model downloads and the AI providers the user can choose.
BACKEND_HOSTS = {
    "huggingface.co", "api.openai.com", "api.anthropic.com", "generativelanguage.googleapis.com",
    "api.x.ai", "api.moonshot.ai", "api.moonshot.cn", "api.deepseek.com", "openrouter.ai", "opencode.ai",
}
# Links the user has to click, plus placeholders and the loopback server.
INTERFACE_HOSTS = {"deban.app", "github.com", "127.0.0.1"}


def hosts(*patterns):
    found = set()
    for pattern in patterns:
        for path in ROOT.glob(pattern):
            for host in URL.findall(path.read_text(encoding="utf-8")):
                host = host.split(":")[0]
                if not host.startswith("{"):
                    found.add(host)
    return found


class BoundaryTests(unittest.TestCase):
    def test_backend_contacts_only_listed_hosts(self):
        self.assertEqual(hosts("app/**/*.py", "main.py") - {"127.0.0.1"}, BACKEND_HOSTS)

    def test_interface_loads_nothing_from_outside(self):
        found = hosts("ui/index.html", "ui/src/**/*.js", "ui/src/**/*.jsx", "ui/src/**/*.css", "src-tauri/splash/*.html")
        self.assertLessEqual(found, INTERFACE_HOSTS | {"www.w3.org"})
        for name in ("ui/index.html", "src-tauri/splash/index.html", "ui/src/styles.css"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertNotRegex(text, r"""(src|href)=["']https?:|url\(["']?https?:|@import\s+["']?https?:""", name)

    def test_no_prompt_judges_emotion(self):
        words = re.compile(r"emotion|sentiment|\bmood\b|\bfeelings?\b|情绪|情緒|感情|気持ち|心情", re.IGNORECASE)
        for name in ("app/localization.py", "app/pipeline.py", "app/engine/reasoning.py", "app/engine/rules.py",
                     "app/memory.py", "app/context/profile.py", "app/server.py", "app/llm.py", "app/explain.py"):
            self.assertIsNone(words.search((ROOT / name).read_text(encoding="utf-8")), name)


if __name__ == "__main__":
    unittest.main()
