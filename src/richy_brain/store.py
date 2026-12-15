"""Where memories live and how markdown files are read, written and chunked.

Layout:
    <repo>/.brain/            per-project memory (commit it to git if you like)
        core.md               short summary injected at every session start
        architecture.md, style.md, patterns.md, tooling.md, memories.md, ...
        .index.sqlite         search index (gitignored, rebuilt automatically)
    ~/.richy-brain/global/    personal style shared by every project (same layout)
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from pathlib import Path

BRAIN_DIRNAME = ".brain"
INDEX_NAME = ".index.sqlite"
CORE_FILE = "core.md"
MEMORIES_FILE = "memories.md"
_SAFE_NAME = re.compile(r"^[a-z0-9][a-z0-9_\-]*\.md$")


def global_root() -> Path:
    return Path(os.environ.get("RICHY_BRAIN_HOME", Path.home() / ".richy-brain")) / "global"


def project_root(start: str | os.PathLike | None = None) -> Path:
    """Git toplevel of `start` (or CLAUDE_PROJECT_DIR / cwd), else the directory itself."""
    start = Path(start or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    try:
        out = subprocess.run(
            ["git", "-C", str(start), "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=5,
        )
        if out.returncode == 0 and out.stdout.strip():
            return Path(out.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        pass
    return start


@dataclass(frozen=True)
class Brain:
    """One memory directory: a project's `.brain/` or the global one."""
    dir: Path
    scope: str  # "project" | "global"

    @classmethod
    def for_project(cls, start=None) -> "Brain":
        return cls(project_root(start) / BRAIN_DIRNAME, "project")

    @classmethod
    def global_(cls) -> "Brain":
        return cls(global_root(), "global")

    @property
    def index_path(self) -> Path:
        return self.dir / INDEX_NAME

    def exists(self) -> bool:
        return self.dir.is_dir() and any(self.dir.glob("*.md"))

    def files(self) -> list[Path]:
        return sorted(self.dir.glob("*.md")) if self.dir.is_dir() else []

    def path(self, name: str) -> Path:
        if not _SAFE_NAME.match(name):
            raise ValueError(f"invalid memory file name {name!r}: use lowercase like 'style.md'")
        return self.dir / name

    def read(self, name: str) -> str | None:
        p = self.path(name)
        return p.read_text(encoding="utf-8") if p.exists() else None

    def write(self, name: str, content: str) -> Path:
        p = self.path(name)
        self._ensure_dir()
        p.write_text(content.rstrip() + "\n", encoding="utf-8")
        return p

    def remember(self, fact: str, topic: str = "general") -> Path:
        """Append a dated bullet under a `## topic` heading in memories.md."""
        p = self.path(MEMORIES_FILE)
        self._ensure_dir()
        text = p.read_text(encoding="utf-8") if p.exists() else "# Memories\n"
        heading = f"## {topic.strip() or 'general'}"
        bullet = f"- {fact.strip()} _(added {date.today().isoformat()})_"
        lines = text.rstrip("\n").split("\n")
        if heading in lines:
            i = lines.index(heading) + 1
            while i < len(lines) and not lines[i].startswith("## "):
                i += 1
            while i > 0 and not lines[i - 1].strip():
                i -= 1
            lines.insert(i, bullet)
        else:
            lines += ["", heading, bullet]
        p.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return p

    def _ensure_dir(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        gi = self.dir / ".gitignore"
        if not gi.exists():
            gi.write_text(f"{INDEX_NAME}*\n.reindex.lock\n", encoding="utf-8")


@dataclass(frozen=True)
class Chunk:
    file: str
    heading: str
    text: str
    section: str = ""  # the enclosing `##` heading, e.g. "NestJS" or "Universal"


def chunk_markdown(file: str, text: str, max_chars: int = 1200) -> list[Chunk]:
    """Split by headings, then by paragraph when a section is too long."""
    chunks: list[Chunk] = []
    heading, section, buf = "", "", []

    def flush():
        body = "\n".join(buf).strip()
        if not body:
            return
        paras, cur = body.split("\n\n"), ""
        for para in paras:
            if cur and len(cur) + len(para) > max_chars:
                chunks.append(Chunk(file, heading, cur.strip(), section))
                cur = ""
            cur += para + "\n\n"
        if cur.strip():
            chunks.append(Chunk(file, heading, cur.strip(), section))

    for line in text.split("\n"):
        if re.match(r"^#{1,4} ", line):
            flush()
            heading, buf = line.lstrip("#").strip(), []
            if line.startswith("## "):
                section = heading
        else:
            buf.append(line)
    flush()
    return chunks
