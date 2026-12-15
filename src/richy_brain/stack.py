"""Which stacks a project uses, and which brain sections apply to it.

A section applies when its title names no known stack (e.g. "Universal",
"Domain: money & ledgers") or names at least one stack the project uses
("TypeORM / PostgreSQL" applies to a project using either).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .store import project_root

# Dependency name -> stack names it implies.
_DEP_STACKS = {
    "@nestjs/core": {"nestjs", "backend"}, "express": {"express", "backend"},
    "fastify": {"fastify", "backend"}, "koa": {"koa", "backend"}, "hono": {"hono", "backend"},
    "typeorm": {"typeorm", "backend"}, "prisma": {"prisma", "backend"},
    "@prisma/client": {"prisma", "backend"}, "sequelize": {"sequelize", "backend"},
    "drizzle-orm": {"drizzle", "backend"}, "mongoose": {"mongodb", "backend"},
    "mongodb": {"mongodb", "backend"}, "pg": {"postgresql", "backend"},
    "postgres": {"postgresql", "backend"}, "mysql2": {"mysql", "backend"},
    "ioredis": {"redis", "backend"}, "redis": {"redis", "backend"},
    "react": {"react", "frontend"}, "next": {"nextjs", "react", "frontend"},
    "vue": {"vue", "frontend"}, "nuxt": {"nuxt", "vue", "frontend"},
    "svelte": {"svelte", "frontend"}, "@angular/core": {"angular", "frontend"},
    "react-native": {"react-native", "react", "mobile"}, "expo": {"expo", "react", "mobile"},
    "electron": {"electron", "desktop"}, "tailwindcss": {"tailwind", "frontend"},
    "typescript": {"typescript"},
    # Python
    "fastapi": {"fastapi", "backend"}, "django": {"django", "backend"},
    "flask": {"flask", "backend"}, "sqlalchemy": {"sqlalchemy", "backend"},
    "psycopg": {"postgresql", "backend"}, "psycopg2": {"postgresql", "backend"},
    "celery": {"celery", "backend"}, "pydantic": {"pydantic"},
    # Go / Rust
    "github.com/gin-gonic/gin": {"gin", "backend"}, "github.com/labstack/echo": {"echo", "backend"},
    "github.com/gofiber/fiber": {"fiber", "backend"}, "gorm.io/gorm": {"gorm", "backend"},
    "actix-web": {"actix", "backend"}, "axum": {"axum", "backend"}, "sqlx": {"sqlx", "backend"},
}
_MANIFEST_LANG = {
    "tsconfig.json": "typescript", "package.json": "javascript", "pyproject.toml": "python",
    "requirements.txt": "python", "go.mod": "go", "Cargo.toml": "rust", "pubspec.yaml": "dart",
    "composer.json": "php", "Gemfile": "ruby", "pom.xml": "java", "build.gradle": "java",
    "build.gradle.kts": "kotlin",
}
# Every word a section title may use for a stack. Titles are matched on these only.
VOCAB = (
    {s for stacks in _DEP_STACKS.values() for s in stacks} | set(_MANIFEST_LANG.values())
    | {"node", "nodejs", "postgres", "next.js", "flutter"}
)
_ALIASES = {"postgres": "postgresql", "next.js": "nextjs", "nodejs": "node", "flutter": "dart",
            "node": "javascript"}


def _manifest_deps(d: Path) -> set[str]:
    deps: set[str] = set()
    pkg = d / "package.json"
    if pkg.exists():
        try:
            data = json.loads(pkg.read_text(encoding="utf-8"))
            for key in ("dependencies", "devDependencies", "peerDependencies"):
                deps |= set(data.get(key) or {})
        except (ValueError, OSError):
            pass
    for name in ("pyproject.toml", "requirements.txt", "go.mod", "Cargo.toml"):
        f = d / name
        if f.exists():
            try:
                text = f.read_text(encoding="utf-8", errors="ignore").lower()
            except OSError:
                continue
            deps |= {dep for dep in _DEP_STACKS if dep in text and re.search(
                rf"(^|[\s\"'/=\[]){re.escape(dep)}($|[\s\"'<>=~!\[;,@])", text, re.M)}
    return deps


def _stacks_in(dirs: set[Path]) -> set[str]:
    stacks: set[str] = set()
    for d in dirs:
        for manifest, lang in _MANIFEST_LANG.items():
            if (d / manifest).exists():
                stacks.add(lang)
        for dep in _manifest_deps(d):
            stacks |= _DEP_STACKS.get(dep, set())
    return stacks


def detect(cwd: str | Path | None) -> set[str]:
    """Stacks of the project at `cwd` (its dir and its git root). Empty if none recognised."""
    if not cwd:
        return set()
    here = Path(cwd).resolve()
    stacks = _stacks_in({here, project_root(here)})
    if not stacks and here.is_dir():
        # A folder grouping several projects (app/ + backend/): take its children's stacks.
        stacks = _stacks_in({c for c in here.iterdir() if c.is_dir() and not c.name.startswith(".")})
    if "typescript" in stacks:
        stacks.add("javascript")
    return stacks


def title_stacks(title: str) -> set[str]:
    words = re.findall(r"[a-z0-9][a-z0-9.\-]*", title.lower())
    return {_ALIASES.get(w, w) for w in words if w in VOCAB}


def applies(title: str, stacks: set[str]) -> bool:
    """Unknown project (no stacks detected): everything applies."""
    named = title_stacks(title)
    return not stacks or not named or bool(named & stacks)


def filter_markdown(text: str, stacks: set[str]) -> tuple[str, list[str]]:
    """Drop `##`/`###` sections whose title names only stacks the project doesn't use.
    Returns (filtered text, titles of dropped sections)."""
    out, dropped, skip_level = [], [], None
    for line in text.split("\n"):
        m = re.match(r"^(#{2,3}) (.*)", line)
        if m:
            level = len(m.group(1))
            if skip_level is not None and level <= skip_level:
                skip_level = None
            if skip_level is None and not applies(m.group(2), stacks):
                skip_level = level
                dropped.append(m.group(2).strip())
        if skip_level is None:
            out.append(line)
    return "\n".join(out), dropped


def filter_prefixed_bullets(text: str, stacks: set[str]) -> str:
    """Drop bullets written as "- NestJS: …" when the project doesn't use that stack."""
    return "\n".join(
        line for line in text.split("\n")
        if not (m := re.match(r"^\s*- ([^:]{1,40}): ", line)) or applies(m.group(1), stacks)
    )
