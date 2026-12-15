"""Daemon, per-prompt recall, inbox and end-of-session reflection."""
import json
import os
import re
import sys
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from richy_brain import daemon, inbox, reflect  # noqa: E402
from richy_brain.index import Index, search_brains  # noqa: E402
from richy_brain.hook import build_context  # noqa: E402
from richy_brain.prompt_hook import relevant_context  # noqa: E402
from richy_brain.store import Brain  # noqa: E402

DIM = 256


def fake_embed(texts):
    """Bag-of-words hashing: texts sharing words get a high cosine."""
    out = np.zeros((len(texts), DIM), dtype=np.float32)
    for i, t in enumerate(texts):
        for w in re.findall(r"\w+", t.lower()):
            out[i, hash(w) % DIM] += 1
    return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-12)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {
            "RICHY_BRAIN_HOME": self.tmp.name, "RICHY_BRAIN_EMBED": "1",
            "RICHY_BRAIN_DAEMON": "1", "RICHY_BRAIN_MODEL": "fake",
        })
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def start_daemon(self):
        t = threading.Thread(target=daemon.serve, args=(lambda: fake_embed, 3), daemon=True)
        t.start()
        for _ in range(100):
            if daemon.embed_remote(["ping"], timeout=0.2) is not None:
                return t
            time.sleep(0.02)
        self.fail("daemon did not start")


class DaemonTest(Base):
    def test_roundtrip_and_idle_exit(self):
        t = self.start_daemon()
        v = daemon.embed_remote(["hello world", "other"], timeout=2)
        np.testing.assert_allclose(v, fake_embed(["hello world", "other"]), rtol=1e-6)
        t.join(timeout=10)  # idle timeout 3 s (+ accept poll)
        self.assertFalse(t.is_alive())
        self.assertFalse(daemon.sock_path().exists())

    def test_absent_daemon_returns_none_fast(self):
        start = time.monotonic()
        self.assertIsNone(daemon.embed_remote(["x"], timeout=1))
        self.assertLess(time.monotonic() - start, 0.5)


class PromptHookTest(Base):
    def setUp(self):
        super().setUp()
        g = Brain.global_()
        g.write("patterns.md", "# Patterns\n\n## Universal\n"
                "### Error handling\nRaise typed business exceptions with an error code; map them "
                "to JSON error responses in one place.\n\n"
                "### Background jobs\nRun recurring jobs with a cron scheduler, never a sleep loop.\n")
        g.write("core.md", "# Core\n### Error handling core\nerror handling error codes\n")

    def build_index(self):
        with mock.patch("richy_brain.index._embed", side_effect=lambda t, wait=True: fake_embed(t)):
            search_brains([Brain.global_()], "warm up")

    def indexed_files(self):
        idx = Index(Brain.global_())
        try:
            return idx.db.execute("SELECT count(*) FROM files").fetchone()[0]
        finally:
            idx.close()

    def test_injects_only_relevant_non_core_sections(self):
        self.start_daemon()
        self.build_index()
        out = relevant_context("how should error handling and error codes work in this API?")
        self.assertIn("### Error handling", out)
        self.assertNotIn("Background jobs", out)   # below similarity threshold
        self.assertNotIn("core.md", out)           # already injected at session start

    def test_skips_short_and_slash_prompts(self):
        self.start_daemon()
        self.assertEqual(relevant_context("ok"), "")
        self.assertEqual(relevant_context("/brain-learn please learn this project"), "")

    def test_stale_index_is_rebuilt_in_background_not_in_the_hook(self):
        self.start_daemon()
        src = str(Path(__file__).resolve().parents[1] / "src")
        with mock.patch.dict(os.environ, {"PYTHONPATH": src}):
            t = time.monotonic()
            self.assertEqual(relevant_context("how should error handling work here?"), "")
            self.assertLess(time.monotonic() - t, 2)  # returned at once
            for _ in range(100):  # the detached reindex embeds through the daemon
                if self.indexed_files() == 2:
                    break
                time.sleep(0.1)
            self.assertEqual(self.indexed_files(), 2)
        q = "how should error handling and error codes work in this API?"
        self.assertIn("### Error handling", relevant_context(q))

    def test_no_daemon_adds_nothing_and_does_not_wait(self):
        self.build_index()
        with mock.patch.object(daemon, "ensure_running") as start:
            t = time.monotonic()
            self.assertEqual(relevant_context("how should error handling work here?"), "")
            self.assertLess(time.monotonic() - t, 3)
            start.assert_called()


class InboxTest(Base):
    def test_add_dedupes_and_resolve_saves_kept(self):
        n = inbox.add([{"fact": "Ask one small question at a time", "topic": "communication",
                        "evidence": "hỏi mình từng câu hỏi nhỏ"},
                       {"fact": "ask one small question at a time"},  # duplicate
                       {"fact": "Prefer early returns", "topic": "style"}], source="mid-api")
        self.assertEqual(n, 2)
        ids = [i["id"] for i in inbox.load()]
        saved, unknown = inbox.resolve(keep=[ids[0]], drop=[ids[1], "nope"])
        self.assertEqual((saved, unknown), (["Ask one small question at a time"], ["nope"]))
        self.assertEqual(inbox.load(), [])
        self.assertIn("one small question", Brain.global_().read("memories.md"))

    def test_session_start_mentions_pending(self):
        inbox.add([{"fact": "Prefer early returns"}], source="x")
        self.assertIn("1 lesson(s)", build_context(self.tmp.name))


def write_transcript(path: Path, user_msgs: list[str]) -> None:
    rows = [{"type": "user", "isMeta": True, "message": {"content": "meta noise"}}]
    for m in user_msgs:
        rows.append({"type": "user", "message": {"content": [
            {"type": "text", "text": f"<ide_opened_file>x.ts</ide_opened_file>{m}"}]}})
        rows.append({"type": "assistant", "message": {"content": [
            {"type": "thinking", "thinking": "secret"}, {"type": "text", "text": "Sure. " * 200}]}})
        rows.append({"type": "user", "message": {"content": [
            {"type": "tool_result", "content": "huge output"}]}})
    path.write_text("\n".join(json.dumps(r) for r in rows))


class ReflectTest(Base):
    def test_excerpt_keeps_dialogue_only(self):
        t = Path(self.tmp.name) / "s.jsonl"
        write_transcript(t, ["không, hỏi từng câu một", "ok"])
        text, users = reflect.excerpt(t)
        self.assertEqual(users, 2)
        self.assertIn("USER: không, hỏi từng câu một", text)
        for noise in ("meta noise", "secret", "huge output", "ide_opened_file"):
            self.assertNotIn(noise, text)
        self.assertIn("…", text)  # assistant text abridged

    def test_parse_lessons_tolerates_prose(self):
        out = 'Here you go:\n[{"fact": "A"}, {"nope": 1}, {"fact": "B", "topic": "style"}]\n'
        self.assertEqual([l["fact"] for l in reflect.parse_lessons(out)], ["A", "B"])
        self.assertEqual(reflect.parse_lessons("no lessons"), [])

    def test_run_queues_lessons_once_per_new_content(self):
        bindir = Path(self.tmp.name) / "bin"
        bindir.mkdir()
        fake = bindir / "claude"
        calls = Path(self.tmp.name) / "calls"
        fake.write_text(
            "#!/bin/sh\n"
            f'[ "$RICHY_BRAIN_CHILD" = 1 ] || exit 3\n'
            f"cat > /dev/null; echo x >> {calls}\n"
            "echo '[{\"fact\": \"Ask one small question at a time\", \"topic\": \"communication\"}]'\n")
        fake.chmod(0o755)
        t = Path(self.tmp.name) / "s.jsonl"
        write_transcript(t, ["một", "hai"])
        with mock.patch.dict(os.environ, {"PATH": f"{bindir}:{os.environ['PATH']}"}):
            reflect.run(t, "mid-api")
            reflect.run(t, "mid-api")  # nothing new: no second LLM call
            write_transcript(t, ["một", "hai", "ba"])
            reflect.run(t, "mid-api")  # new message: runs, duplicate lesson not re-queued
        self.assertEqual(len(calls.read_text().split()), 2)
        items = inbox.load()
        self.assertEqual([i["fact"] for i in items], ["Ask one small question at a time"])
        self.assertTrue(items[0]["source"].startswith("mid-api"))

    def test_hooks_are_silent_inside_reflection_child(self):
        with mock.patch.dict(os.environ, {"RICHY_BRAIN_CHILD": "1"}), \
                mock.patch("sys.stdin"), self.assertRaises(SystemExit) as e:
            reflect.main()
        self.assertEqual(e.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
