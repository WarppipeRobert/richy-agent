import io
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from richy_brain import hook, prompt_hook, trace  # noqa: E402
from richy_brain.store import Brain  # noqa: E402

CORE = "# Core\n## Universal rules\n- a\n- b\n## Backend services\n- c\n## Per stack\n### NestJS\n- d\n"


def run_hook(module, payload):
    with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), \
            mock.patch("sys.stdout", new_callable=io.StringIO) as out, \
            unittest.TestCase().assertRaises(SystemExit):
        module.main()
    return out.getvalue()


class TraceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"RICHY_BRAIN_HOME": self.tmp.name, "RICHY_BRAIN_EMBED": "0"})
        self.env.start()
        Brain.global_().write("core.md", CORE)
        self.web = Path(self.tmp.name) / "web"
        self.web.mkdir()
        (self.web / "package.json").write_text(json.dumps({"dependencies": {"react": "19"}}))

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_records_exactly_what_was_injected_per_session(self):
        printed = run_hook(hook, {"session_id": "abc123", "cwd": str(self.web)})
        run_hook(prompt_hook, {"session_id": "abc123", "cwd": str(self.web), "prompt": "ok"})
        path = trace.find_session(cwd=str(self.web))
        self.assertEqual(path.stem, "abc123")
        entries = [json.loads(l) for l in path.read_text().splitlines()]
        self.assertEqual(entries[0]["injected"], printed.rstrip("\n"))
        self.assertEqual(entries[0]["omitted"], ["Backend services", "NestJS"])
        text = trace.describe(path)
        self.assertIn("detected stack: frontend, react", text)
        self.assertIn("Universal rules  (2 rules)", text)
        self.assertNotIn("NestJS  (", text)
        self.assertIn('Prompt: "ok"', text)
        self.assertIn("nothing added (prompt too short)", text)
        self.assertIn("│ - a", trace.describe(path, full=True))

    def test_session_lookup(self):
        run_hook(hook, {"session_id": "s-web", "cwd": str(self.web)})
        run_hook(hook, {"session_id": "s-other", "cwd": self.tmp.name})
        self.assertEqual(trace.find_session(cwd=str(self.web)).stem, "s-web")
        self.assertEqual(trace.find_session("s-ot").stem, "s-other")  # prefix
        self.assertIsNone(trace.find_session("nope"))

    def test_no_session_id_records_nothing(self):
        run_hook(hook, {"cwd": str(self.web)})
        self.assertIsNone(trace.find_session())


if __name__ == "__main__":
    unittest.main()
