"""Per-session record of what the hooks put into Claude's context, so the user can check what a
chat was given (`/brain-loaded`, `richy-brain loaded`). One JSON-lines file per session.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

from .daemon import home

KEEP_SESSIONS = 200


def _dir() -> Path:
    return home() / "sessions"


def record(session_id: str | None, cwd: str | None, event: str, injected: str, **extra) -> None:
    """Append one hook run. `injected` is exactly the text the hook printed ("" = nothing)."""
    if not session_id:
        return
    d = _dir()
    d.mkdir(parents=True, exist_ok=True)
    entry = {"time": time.strftime("%F %T"), "event": event, "cwd": cwd or "", "injected": injected, **extra}
    with open(d / f"{session_id}.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    old = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime)[:-KEEP_SESSIONS]
    for p in old:
        p.unlink(missing_ok=True)


def _entries(p: Path) -> list[dict]:
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def find_session(session_id: str | None = None, cwd: str | None = None) -> Path | None:
    """The given session, else the latest session started in `cwd` (or below it), else the latest."""
    d = _dir()
    if not d.is_dir():
        return None
    if session_id:
        matches = sorted(d.glob(f"{session_id}*.jsonl"))
        return matches[0] if matches else None
    files = sorted(d.glob("*.jsonl"), key=lambda p: p.stat().st_mtime, reverse=True)
    if cwd:
        root = str(Path(cwd).resolve())
        for p in files:
            first = _entries(p)[:1]
            if first and (first[0]["cwd"] == root or first[0]["cwd"].startswith(root + "/")):
                return p
    return files[0] if files else None


def _outline(text: str) -> list[str]:
    """Headings of the injected text with how many rules each carries."""
    out, current, count = [], None, 0
    for line in text.split("\n") + ["## (end)"]:
        if m := re.match(r"^(#{2,3}) (.*)", line):
            if current is not None:
                out.append(f"{current}  ({count} rules)" if count else current)
            indent = "  " * (len(m.group(1)) - 2)
            current, count = f"{indent}{m.group(2).split('  _(')[0].strip()}", 0
        elif line.lstrip().startswith("- "):
            count += 1
    return [o for o in out if o.strip() != "(end)"]


def describe(path: Path, full: bool = False) -> str:
    entries = _entries(path)
    lines = [f"Session {path.stem}  ·  {entries[0]['cwd'] if entries else ''}"]
    for e in entries:
        injected = e["injected"]
        if e["event"] == "SessionStart":
            lines.append(f"\n[{e['time']}] Session start: {len(injected):,} chars loaded")
            if e.get("stacks"):
                lines.append(f"  detected stack: {', '.join(e['stacks'])}")
            if e.get("omitted"):
                lines.append(f"  omitted (other stacks): {', '.join(e['omitted'])}")
            lines += [f"  {o}" for o in _outline(injected) if not o.startswith("Learned coding")]
        else:
            lines.append(f"\n[{e['time']}] Prompt: \"{e.get('prompt', '')}\"")
            heads = re.findall(r"^### (.*?)  _\((.*?)\)_$", injected, re.M)
            if heads:
                lines += [f"  + {h}  ({f})" for h, f in heads]
            else:
                lines.append(f"  nothing added ({e.get('reason', 'no relevant principle')})")
        if full and injected:
            lines += ["  ┌" + "─" * 60] + [f"  │ {l}" for l in injected.split("\n")] + ["  └" + "─" * 60]
    return "\n".join(lines)
