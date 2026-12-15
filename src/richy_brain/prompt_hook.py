"""UserPromptSubmit hook: find the learned principles relevant to what the user just asked and
add them to Claude's context, so it does not depend on Claude remembering to call brain_search.

Fast by design: embeddings come from the shared daemon; if it is not ready yet the hook starts it
and adds nothing this time rather than making the user wait. Never blocks the prompt.
"""
from __future__ import annotations

import json
import os
import sys

from . import trace
from .index import search_brains
from .stack import applies, detect
from .store import CORE_FILE, MEMORIES_FILE, Brain

CHILD_ENV = "RICHY_BRAIN_CHILD"  # set in our own `claude -p` runs: hooks must stay quiet there
MIN_PROMPT_CHARS = 15
# On Hit.rel (cosine minus hub score). Calibrated on the learned brain with Qwen3: right
# principles scored ≥ 0.14, unrelated requests ≤ 0.09.
MIN_REL = float(os.environ.get("RICHY_BRAIN_MIN_REL", "0.12"))
# A hit must also stand out from this prompt's average: chatty prompts ("ok làm tiếp đi")
# score every entry alike, task prompts lift the right ones by 0.1+ above the mean.
MIN_LIFT = float(os.environ.get("RICHY_BRAIN_MIN_LIFT", "0.10"))
MAX_HITS = 3
MAX_CHARS = 3000
QUERY_CHARS = 500  # the request's intent is up front; embedding cost grows with length
# Already injected at session start, or bookkeeping: never worth repeating per prompt.
SKIP_FILES = {CORE_FILE, MEMORIES_FILE, "sources.md"}


def relevant_context(prompt: str, cwd: str | None = None) -> str:
    return find_relevant(prompt, cwd)[0]


def find_relevant(prompt: str, cwd: str | None = None) -> tuple[str, str]:
    """(text to inject, reason when it is empty)."""
    prompt = prompt.strip()
    if prompt.startswith("/"):
        return "", "slash command"
    if len(prompt) < MIN_PROMPT_CHARS:
        return "", "prompt too short"
    # Every chunk (k is just "all"): the fused ranking mixes in keyword matches, and the mean
    # below must be over the whole brain.
    hits = search_brains([Brain.global_()], prompt[:QUERY_CHARS], k=100_000, wait=False)
    hits = [h for h in hits if h.file not in SKIP_FILES and h.rel is not None]
    if not hits:
        return "", "embedding daemon starting or index rebuilding (next prompts will be searched)"
    mean = sum(h.rel for h in hits) / len(hits)
    stacks = detect(cwd)
    hits = [
        h for h in hits
        if h.rel >= MIN_REL and h.rel - mean >= MIN_LIFT
        and applies(h.section, stacks) and applies(h.heading, stacks)
    ]
    hits = sorted(hits, key=lambda h: -h.rel)[:MAX_HITS]
    if not hits:
        return "", "no principle relevant enough"
    body, used = [], 0
    for h in hits:
        block = f"### {h.heading or '(untitled)'}  _({h.file})_\n{h.text}"
        if used + len(block) > MAX_CHARS:
            break
        body.append(block)
        used += len(block)
    return (
        "## richy-brain: learned principles relevant to this request\n"
        "Follow them unless this project's own code or docs do otherwise.\n\n" + "\n\n".join(body)
    ), ""


def main():
    if os.environ.get(CHILD_ENV):
        sys.exit(0)
    try:
        payload = json.load(sys.stdin)
        prompt = payload.get("prompt", "")
        out, reason = find_relevant(prompt, payload.get("cwd"))
        if out:
            print(out)
        trace.record(payload.get("session_id"), payload.get("cwd"), "UserPromptSubmit", out,
                     prompt=" ".join(prompt.split())[:120], reason=reason)
    except Exception as e:  # noqa: BLE001 - never block the user's prompt
        print(f"(richy-brain prompt hook error: {e})", file=sys.stderr)
    sys.exit(0)


if __name__ == "__main__":
    main()
