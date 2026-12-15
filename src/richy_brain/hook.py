"""SessionStart hook: print the project's and the global core.md so Claude starts every
session already knowing the project's conventions. Stdout of a SessionStart hook is
added to Claude's context. Must never fail loudly: a broken hook must not block a session.
"""
from __future__ import annotations

import json
import os
import sys

from . import inbox, trace
from .prompt_hook import CHILD_ENV
from .stack import detect, filter_markdown, filter_prefixed_bullets
from .store import CORE_FILE, MEMORIES_FILE, Brain

MAX_CHARS = 12_000  # keep the injected context small


def _read(brain: Brain, name: str) -> str | None:
    text = brain.read(name) if brain.dir.is_dir() else None
    return text.strip() if text and text.strip() else None


def _memories(brain: Brain) -> str | None:
    """memories.md without its top-level '# Memories' title."""
    text = _read(brain, MEMORIES_FILE)
    if text and text.startswith("# "):
        text = text.split("\n", 1)[1].strip() if "\n" in text else ""
    return text or None


def build_context(cwd: str | None) -> str:
    project, glob = Brain.for_project(cwd), Brain.global_()
    parts = []
    if g := _read(glob, CORE_FILE):
        stacks = detect(cwd)
        g, dropped = filter_markdown(g, stacks)
        scope = (
            f"Detected stack: {', '.join(sorted(stacks))}. Omitted sections for other stacks: "
            f"{', '.join(dropped)} (find them with `brain_search` if they turn out to apply).\n\n"
            if dropped else ""
        )
        parts.append(
            f"## Learned coding style and design thinking (from the user's projects; {glob.dir})\n\n"
            "Apply these unless the current project's own code or docs clearly do otherwise.\n"
            f"{scope}\n{g}"
        )
    if p := _read(project, CORE_FILE):
        others = [f.name for f in project.files() if f.name != CORE_FILE]
        parts.append(
            f"## Project brain ({project.dir})\n\n{p}\n\n"
            f"Details in: {', '.join(others) or '-'}. Use the `brain_search` / `brain_read` tools "
            "for specifics before writing code in an area."
        )
    # Facts the user taught by hand. Placed after the core files so that, if the total is
    # too long, truncation cuts memories rather than the core rules.
    if m := _memories(project):
        parts.append(f"## Project memories (taught by the user, follow them)\n\n{m}")
    if m := _memories(glob):
        m = filter_prefixed_bullets(m, detect(cwd))
        parts.append(f"## Personal memories for every project (taught by the user, follow them)\n\n{m}")
    if pending := len(inbox.load()):
        parts.append(
            f"{pending} lesson(s) learned from earlier sessions are waiting for the user's "
            "approval. At the end of your first reply, mention it in one short line in the "
            "user's language (e.g. 'Có N bài học mới chờ duyệt, nói \"duyệt bài học\" để xem'). "
            "When they ask, use brain_inbox_list and brain_inbox_resolve."
        )
    if not parts:
        return (
            "No coding style learned yet (~/.richy-brain/global is empty). Suggest running "
            "/brain-learn in a well-built project to learn its coding style and design thinking."
        )
    parts.append(
        "Use `brain_search` for the detailed principles/patterns before writing code in an "
        "area. When the user states a preference or corrects you, save it with `brain_remember`."
    )
    text = "\n\n".join(parts)
    return text[:MAX_CHARS] + ("\n…(truncated)" if len(text) > MAX_CHARS else "")


def main():
    if os.environ.get(CHILD_ENV):
        sys.exit(0)
    try:
        payload = json.load(sys.stdin) if not sys.stdin.isatty() else {}
    except ValueError:
        payload = {}
    try:
        cwd = payload.get("cwd")
        out = build_context(cwd)
        text = "# richy-brain memory\n\n" + out if out else ""
        if text:
            print(text)
        stacks = detect(cwd)
        core = _read(Brain.global_(), CORE_FILE) or ""
        trace.record(payload.get("session_id"), cwd, "SessionStart", text,
                     stacks=sorted(stacks - {"javascript"}), omitted=filter_markdown(core, stacks)[1])
    except Exception as e:  # noqa: BLE001 - never block the session
        print(f"(richy-brain hook error: {e})", file=sys.stderr)
    sys.exit(0)


if __name__ == "__main__":
    main()
