import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from richy_brain.stack import applies, detect, filter_markdown, filter_prefixed_bullets  # noqa: E402
from richy_brain.store import chunk_markdown  # noqa: E402

CORE = """# How I code
## How I think (design)
- simplest design
## Backend services
- compare-and-set
## Per stack
### TypeScript
- strict
### NestJS
- thin controllers
### TypeORM / PostgreSQL
- plain entities
## Domain rules
### Money & ledgers
- decimal strings
"""


class StackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def project(self, name, files):
        d = self.root / name
        d.mkdir()
        for f, content in files.items():
            (d / f).write_text(content)
        return d

    def test_detect_nest_backend(self):
        d = self.project("api", {
            "package.json": json.dumps({"dependencies": {"@nestjs/core": "1", "typeorm": "1", "pg": "1"},
                                        "devDependencies": {"typescript": "5"}}),
            "tsconfig.json": "{}"})
        self.assertTrue({"nestjs", "typeorm", "postgresql", "typescript", "backend"} <= detect(d))
        self.assertNotIn("frontend", detect(d))

    def test_detect_python_and_frontend(self):
        py = self.project("py", {"pyproject.toml": '[project]\ndependencies = ["fastapi>=0.1", "pydantic"]\n'})
        self.assertTrue({"python", "fastapi", "backend"} <= detect(py))
        self.assertNotIn("flask", detect(py))
        web = self.project("web", {"package.json": json.dumps({"dependencies": {"next": "15", "react": "19"}}),
                                   "tsconfig.json": "{}"})
        self.assertTrue({"nextjs", "react", "frontend", "typescript"} <= detect(web))
        self.assertNotIn("backend", detect(web))

    def test_detect_folder_of_projects(self):
        group = self.root / "group"
        group.mkdir()
        (group / "app").mkdir()
        (group / "app" / "package.json").write_text(json.dumps({"dependencies": {"react": "19"}}))
        (group / "api").mkdir()
        (group / "api" / "requirements.txt").write_text("fastapi==0.1\n")
        self.assertTrue({"react", "frontend", "python", "fastapi", "backend"} <= detect(group))

    def test_applies(self):
        self.assertTrue(applies("Universal", {"react"}))
        self.assertTrue(applies("Domain: money & ledgers", {"react"}))
        self.assertTrue(applies("TypeORM / PostgreSQL", {"postgresql"}))
        self.assertFalse(applies("NestJS", {"react", "frontend"}))
        self.assertFalse(applies("Backend services", {"react", "frontend"}))
        self.assertTrue(applies("NestJS", set()))  # unknown project: keep everything

    def test_filter_core_for_frontend(self):
        text, dropped = filter_markdown(CORE, {"typescript", "react", "frontend"})
        self.assertEqual(dropped, ["Backend services", "NestJS", "TypeORM / PostgreSQL"])
        for kept in ("simplest design", "### TypeScript", "decimal strings", "## Per stack"):
            self.assertIn(kept, text)
        for gone in ("compare-and-set", "thin controllers", "plain entities"):
            self.assertNotIn(gone, text)

    def test_filter_prefixed_bullets(self):
        text = "## design\n- NestJS: thin controllers\n- Ask one question: at a time\n- Keep it simple"
        out = filter_prefixed_bullets(text, {"react", "frontend"})
        self.assertNotIn("thin controllers", out)
        self.assertIn("Ask one question", out)  # prefix names no stack: kept
        self.assertIn("Keep it simple", out)

    def test_chunks_know_their_section(self):
        chunks = chunk_markdown("s.md", "# S\n## NestJS\n### Thin controllers\nbody\n## Universal\n### Early return\nx\n")
        self.assertEqual([(c.section, c.heading) for c in chunks],
                         [("NestJS", "Thin controllers"), ("Universal", "Early return")])


if __name__ == "__main__":
    unittest.main()
