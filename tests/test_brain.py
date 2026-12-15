import json
import os
import subprocess
import sys
import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ["RICHY_BRAIN_EMBED"] = "0"  # keyword-only search: no model download in tests
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from richy_brain.hook import build_context  # noqa: E402
from richy_brain.index import search_brains  # noqa: E402
from richy_brain.scan import scan  # noqa: E402
from richy_brain.store import Brain, chunk_markdown  # noqa: E402


def make_repo(root: Path) -> None:
    (root / "src" / "api").mkdir(parents=True)
    (root / "tests").mkdir()
    (root / "src" / "api" / "user_routes.py").write_text("def get_user():\n    return 1\n")
    (root / "src" / "api" / "order_service.py").write_text("class OrderService:\n    pass\n")
    (root / "tests" / "test_user_routes.py").write_text("def test_get_user():\n    assert 1\n")
    (root / "pyproject.toml").write_text('[project]\nname="x"\ndependencies=["fastapi"]\n[tool.ruff]\n')
    (root / "node_modules").mkdir()
    (root / "node_modules" / "junk.js").write_text("x")
    git = ["git", "-C", str(root), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(root), "config", "user.email", "t@t"], check=True)
    subprocess.run([*git, "add", "-A"], check=True)
    subprocess.run([*git, "commit", "-qm", "feat: initial"], check=True)


class BrainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name) / "repo"
        self.root.mkdir()
        os.environ["RICHY_BRAIN_HOME"] = str(Path(self.tmp.name) / "home")
        make_repo(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_project_brain_found_from_subdir(self):
        b = Brain.for_project(self.root / "src" / "api")
        self.assertEqual(b.dir, self.root.resolve() / ".brain")

    def test_rejects_path_traversal(self):
        with self.assertRaises(ValueError):
            Brain.for_project(self.root).write("../evil.md", "x")

    def test_remember_groups_by_topic(self):
        b = Brain.for_project(self.root)
        b.remember("Use pathlib, not os.path", "style")
        b.remember("Errors are raised as AppError", "errors")
        b.remember("Max 40 lines per function", "style")
        text = b.read("memories.md")
        style = text.split("## style")[1].split("## errors")[0]
        self.assertIn("pathlib", style)
        self.assertIn("40 lines", style)
        self.assertTrue((b.dir / ".gitignore").exists())

    def test_chunking_splits_by_heading(self):
        chunks = chunk_markdown("a.md", "# A\nintro\n## B\nbody b\n## C\nbody c\n")
        self.assertEqual([c.heading for c in chunks], ["A", "B", "C"])

    def test_search_reindexes_on_change(self):
        b = Brain.for_project(self.root)
        b.write("patterns.md", "# Patterns\n## Errors\nRaise AppError from services.\n")
        Brain.global_().write("core.md", "# Me\n## Style\nPrefer early returns.\n")
        hits = search_brains([b, Brain.global_()], "AppError")
        self.assertEqual((hits[0].scope, hits[0].heading), ("project", "Errors"))

        b.write("patterns.md", "# Patterns\n## Errors\nReturn Result objects instead.\n")
        self.assertEqual(search_brains([b], "AppError"), [])
        self.assertTrue(search_brains([b], "Result"))
        self.assertEqual(search_brains([Brain.global_()], "early returns")[0].scope, "global")

    def test_older_code_does_not_wipe_newer_index(self):
        from richy_brain import index as index_mod
        b = Brain.for_project(self.root)
        b.write("style.md", "# Style\n## Universal\n### Early return\nReturn early.\n")
        self.assertTrue(search_brains([b], "early"))
        with unittest.mock.patch.object(index_mod, "INDEX_VERSION", "1"):
            idx = index_mod.Index(b)
            self.assertTrue(idx.read_only)
            b.write("style.md", "# Style\n## Universal\n### Changed\nx\n")
            self.assertEqual(idx.sync(), 0)
            idx.close()
        self.assertTrue(search_brains([b], "Changed"))  # current code re-syncs normally

    def test_scan_facts(self):
        facts = scan(self.root)
        self.assertEqual(facts["code_file_count"], 3)  # node_modules skipped
        self.assertIn("pyproject.toml", facts["config_files"])
        self.assertEqual(facts["dependencies"]["python"], ["fastapi"])
        self.assertIn("ruff", facts["dependencies"]["python_tools"])
        self.assertEqual(facts["file_naming_styles"]["snake_case"], 3)
        self.assertEqual(facts["test_file_count"], 1)
        self.assertEqual(facts["recent_commit_messages"], ["feat: initial"])
        self.assertEqual(facts["project_name"], "repo")
        self.assertNotIn("node_modules/junk.js", facts["representative_files"])
        json.dumps(facts)

    def test_hook_context(self):
        self.assertIn("/brain-learn", build_context(str(self.root)))  # nothing learned yet
        Brain.for_project(self.root).write("core.md", "# Core\n- Golden rule X\n")
        Brain.global_().write("core.md", "# Me\n- Personal rule Y\n")
        ctx = build_context(str(self.root / "src"))
        self.assertIn("Golden rule X", ctx)
        self.assertIn("Personal rule Y", ctx)

    def test_hook_loads_memories_without_core(self):
        Brain.for_project(self.root).remember("Always validate with zod", "validation")
        Brain.global_().remember("Comments in English", "style")
        ctx = build_context(str(self.root))
        self.assertIn("Always validate with zod", ctx)
        self.assertIn("Comments in English", ctx)
        self.assertNotIn("/brain-learn", ctx)  # memories exist: no "learn first" hint
        self.assertNotIn("# Memories", ctx)

    def test_hook_truncates_memories_before_core(self):
        Brain.for_project(self.root).write("core.md", "# Core\n- Golden rule X\n")
        b = Brain.for_project(self.root)
        for i in range(400):
            b.remember(f"filler fact number {i} " + "x" * 40, "bulk")
        ctx = build_context(str(self.root))
        self.assertIn("Golden rule X", ctx)
        self.assertTrue(ctx.endswith("…(truncated)"))


if __name__ == "__main__":
    unittest.main()
