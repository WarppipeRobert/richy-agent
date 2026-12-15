"""Cheap, deterministic facts about a repository, to ground the analyst agents.

No LLM here: just file stats, config files, dependency lists, naming styles and
representative files the analysts should read first.
"""
from __future__ import annotations

import json
import re
import subprocess
from collections import Counter
from pathlib import Path

SKIP_DIRS = {
    ".git", ".brain", "node_modules", ".venv", "venv", "__pycache__", "dist", "build",
    ".next", ".nuxt", "target", ".idea", ".vscode", "coverage", ".mypy_cache",
    ".pytest_cache", ".ruff_cache", "vendor", ".gradle", "Pods", ".dart_tool",
}
CODE_EXT = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".go", ".rs", ".java", ".kt", ".swift",
    ".rb", ".php", ".cs", ".cpp", ".c", ".h", ".vue", ".svelte", ".dart", ".scala", ".sql",
}
CONFIG_FILES = [
    "package.json", "tsconfig.json", "pyproject.toml", "setup.cfg", "requirements.txt",
    "go.mod", "Cargo.toml", "pom.xml", "build.gradle", "build.gradle.kts", "composer.json",
    "Gemfile", "pubspec.yaml", ".editorconfig", ".prettierrc", ".prettierrc.json",
    "prettier.config.js", ".eslintrc", ".eslintrc.json", ".eslintrc.js", "eslint.config.js",
    "eslint.config.mjs", "biome.json", "ruff.toml", ".ruff.toml", "mypy.ini", ".flake8",
    "Makefile", "Dockerfile", "docker-compose.yml", "compose.yaml", ".pre-commit-config.yaml",
    "CLAUDE.md", "AGENTS.md", "CONTRIBUTING.md", "README.md", "nx.json", "turbo.json",
    "pnpm-workspace.yaml", "vite.config.ts", "next.config.js", "next.config.mjs", "jest.config.js",
    "vitest.config.ts", "pytest.ini", "tox.ini",
]
TEST_HINT = re.compile(r"(^|/)(tests?|__tests__|spec)(/|$)|(_test|\.test|\.spec|_spec)\.\w+$|(^|/)test_\w+\.py$")


def _list_files(root: Path) -> list[Path]:
    try:
        out = subprocess.run(
            ["git", "-C", str(root), "ls-files", "--cached", "--others", "--exclude-standard"],
            capture_output=True, text=True, timeout=30,
        )
        if out.returncode == 0:
            files = [root / f for f in out.stdout.splitlines() if f]
            return [f for f in files if f.is_file() and not (set(f.relative_to(root).parts) & SKIP_DIRS)]
    except (OSError, subprocess.SubprocessError):
        pass
    result = []
    for p in root.rglob("*"):
        if p.is_file() and not (set(p.relative_to(root).parts) & SKIP_DIRS):
            result.append(p)
    return result


def _is_own_code(root: Path, rel_path: str) -> bool:
    """A path from git output that is existing source code outside vendored/build dirs."""
    p = Path(rel_path)
    return p.suffix in CODE_EXT and not (set(p.parts) & SKIP_DIRS) and (root / p).exists()


def _case_style(stem: str) -> str:
    if re.fullmatch(r"[a-z0-9]+(_[a-z0-9]+)+", stem):
        return "snake_case"
    if re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)+", stem):
        return "kebab-case"
    if re.fullmatch(r"[A-Z][a-zA-Z0-9]*", stem) and re.search(r"[a-z]", stem):
        return "PascalCase"
    if re.fullmatch(r"[a-z][a-zA-Z0-9]*", stem) and re.search(r"[A-Z]", stem):
        return "camelCase"
    return "lower/single-word"


def _deps(root: Path) -> dict:
    deps: dict = {}
    pkg = root / "package.json"
    if pkg.exists():
        try:
            data = json.loads(pkg.read_text(encoding="utf-8"))
            deps["npm"] = sorted(data.get("dependencies", {}))
            deps["npm_dev"] = sorted(data.get("devDependencies", {}))
            deps["npm_scripts"] = data.get("scripts", {})
        except (ValueError, OSError):
            pass
    pyproj = root / "pyproject.toml"
    if pyproj.exists():
        try:
            import tomllib
            data = tomllib.loads(pyproj.read_text(encoding="utf-8"))
            deps["python"] = data.get("project", {}).get("dependencies", [])
            deps["python_tools"] = sorted(data.get("tool", {}))
        except (ValueError, OSError, ImportError):
            pass
    req = root / "requirements.txt"
    if req.exists():
        deps["requirements.txt"] = [
            l.strip() for l in req.read_text(encoding="utf-8", errors="ignore").splitlines()
            if l.strip() and not l.startswith("#")
        ][:80]
    gomod = root / "go.mod"
    if gomod.exists():
        deps["go"] = re.findall(r"^\s*([\w./-]+\.[\w./-]+)\s+v", gomod.read_text(encoding="utf-8"), re.M)[:80]
    return deps


def _git(root: Path, *args: str) -> list[str]:
    try:
        out = subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True, timeout=30)
        return out.stdout.splitlines() if out.returncode == 0 else []
    except (OSError, subprocess.SubprocessError):
        return []


def scan(root: Path, max_files: int = 200_000) -> dict:
    root = root.resolve()
    files = _list_files(root)[:max_files]
    code = [f for f in files if f.suffix in CODE_EXT]
    rel = lambda p: str(p.relative_to(root))

    ext_lines: Counter = Counter()
    sizes: dict[Path, int] = {}
    for f in code:
        try:
            with f.open("rb") as fh:
                n = sum(1 for _ in fh)
        except OSError:
            continue
        ext_lines[f.suffix] += n
        sizes[f] = n

    top_dirs = Counter(f.relative_to(root).parts[0] for f in code if len(f.relative_to(root).parts) > 1)
    naming = Counter(_case_style(f.stem.split(".")[0]) for f in code)
    tests = [rel(f) for f in code if TEST_HINT.search(rel(f))]

    # Representative files: the most-changed recent code, then the biggest non-test files per top dir.
    churn = Counter(
        l for l in _git(root, "log", "-n", "300", "--name-only", "--pretty=format:")
        if l and _is_own_code(root, l)
    )
    representative = [f for f, _ in churn.most_common(12)]
    for d, _ in top_dirs.most_common(8):
        in_dir = sorted(
            (f for f in sizes if f.relative_to(root).parts[0] == d and not TEST_HINT.search(rel(f))),
            key=lambda f: -sizes[f],
        )
        for f in in_dir[:2]:
            if rel(f) not in representative:
                representative.append(rel(f))

    return {
        "project_name": root.name,
        "root": str(root),
        "file_count": len(files),
        "code_file_count": len(code),
        "lines_by_extension": dict(ext_lines.most_common(12)),
        "top_level_code_dirs": dict(top_dirs.most_common(15)),
        "file_naming_styles": dict(naming.most_common()),
        "config_files": [c for c in CONFIG_FILES if (root / c).exists()],
        "dependencies": _deps(root),
        "test_file_count": len(tests),
        "test_file_examples": tests[:10],
        "representative_files": representative[:25],
        "recent_commit_messages": _git(root, "log", "-n", "25", "--pretty=format:%s"),
        "tree": _tree(root, files),
    }


def _tree(root: Path, files: list[Path], depth: int = 3, limit: int = 150) -> list[str]:
    dirs = Counter()
    for f in files:
        parts = f.relative_to(root).parts[:-1]
        for i in range(1, min(len(parts), depth) + 1):
            dirs["/".join(parts[:i])] += 1
    return [f"{d}/ ({n} files)" for d, n in sorted(dirs.items())][:limit]
