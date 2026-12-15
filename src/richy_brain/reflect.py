"""SessionEnd hook: look back at the finished session and propose durable lessons (where the user
corrected Claude, rejected an approach or stated a preference) into the inbox for approval.

The hook returns at once; the analysis runs detached with `claude -p` (no tools, no MCP, hooks
silenced by RICHY_BRAIN_CHILD) so ending a session is never slowed down.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import inbox
from .daemon import home
from .prompt_hook import CHILD_ENV
from .store import CORE_FILE, MEMORIES_FILE, Brain

MIN_USER_MESSAGES = 2
MAX_EXCERPT_CHARS = 60_000
MAX_LESSONS = 5
_NOISE = re.compile(
    r"<(system-reminder|ide_opened_file|ide_selection|command-message|command-args|"
    r"local-command-stdout|local-command-caveat)>.*?</\1>",
    re.S,
)

PROMPT = """You are reviewing a finished coding session between a user and an AI coding assistant.
Find DURABLE LESSONS about how this user wants software designed, written and worked on, so the
assistant does better in every future project.

Good lessons come from moments where the user:
- corrected the assistant or rejected its approach ("không, làm thế này…", "don't …"),
- stated a preference or rule about code, design, testing, git, tools or communication,
- approved a non-obvious choice the assistant should repeat.

Rules:
- Only lessons that will still matter in OTHER projects. Generalise wording ("in this repo use
  X service" is not a lesson; "route all balance changes through one ledger service" is).
  Prefix stack-specific ones with the stack, e.g. "NestJS: …".
- Ground every lesson in the user's own words; never infer preferences from what the
  assistant did unprompted.
- Skip one-off task details, and anything already known (listed below), even if re-worded.
- At most {max_lessons}. Zero is a fine answer: most sessions teach nothing new.
- Write `fact` as one imperative sentence in the language the user writes in.

Already known:
<known>
{known}
</known>

Session (USER messages in full, ASSISTANT text abridged, tool calls omitted):
<session>
{excerpt}
</session>

Reply with ONLY a JSON array, no prose:
[{{"fact": "...", "topic": "design|style|patterns|workflow|communication", "evidence": "<short quote of the user's words>"}}]"""


def _text_blocks(content) -> list[str]:
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    return []


def excerpt(transcript: Path) -> tuple[str, int]:
    """Readable dialogue from a Claude Code JSONL transcript. Returns (text, user message count)."""
    lines, users = [], 0
    for raw in transcript.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        kind = d.get("type")
        if kind not in ("user", "assistant") or d.get("isMeta") or d.get("isSidechain"):
            continue
        msg = d.get("message")
        text = "\n".join(_text_blocks(msg.get("content") if isinstance(msg, dict) else None))
        text = _NOISE.sub("", text).strip()
        if not text:
            continue  # tool results, thinking, tool calls
        if kind == "user":
            users += 1
            lines.append(f"USER: {text[:3000]}")
        else:
            lines.append(f"ASSISTANT: {text[:600]}{'…' if len(text) > 600 else ''}")
    out = "\n\n".join(lines)
    return out[-MAX_EXCERPT_CHARS:], users


def _known() -> str:
    b = Brain.global_()
    parts = [b.read(CORE_FILE) or "", b.read(MEMORIES_FILE) or ""]
    parts += [f"- {i['fact']}" for i in inbox.load()]
    return "\n".join(p for p in parts if p.strip())[:20_000] or "(nothing yet)"


def claude_bin() -> str | None:
    found = shutil.which("claude")
    if found:
        return found
    cands = glob.glob(os.path.expanduser(
        "~/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude"))
    key = lambda p: [int(x) for x in re.findall(r"\d+", p.split("claude-code-")[1].split("/")[0])]
    return max(cands, key=key) if cands else None


def parse_lessons(output: str) -> list[dict]:
    m = re.search(r"\[.*\]", output, re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return []
    return [d for d in data if isinstance(d, dict) and d.get("fact")][:MAX_LESSONS]


def _log(msg: str) -> None:
    home().mkdir(parents=True, exist_ok=True)
    with open(home() / "reflect.log", "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%F %T')} {msg}\n")


def _seen(transcript: Path, users: int | None = None) -> int:
    """User-message count already reflected on for this transcript (resumed sessions end
    several times); with `users`, record it."""
    p = home() / "reflect-state.json"
    state = json.loads(p.read_text()) if p.exists() else {}
    if users is not None:
        state[str(transcript)] = users
        p.write_text(json.dumps(state))
    return state.get(str(transcript), 0)


def run(transcript: Path, project: str) -> None:
    text, users = excerpt(transcript)
    if users < MIN_USER_MESSAGES:
        _log(f"skip {transcript.name}: {users} user message(s)")
        return
    if users <= _seen(transcript):
        _log(f"skip {transcript.name}: nothing new since last reflection")
        return
    exe = claude_bin()
    if not exe:
        _log("skip: claude CLI not found")
        return
    prompt = PROMPT.format(max_lessons=MAX_LESSONS, known=_known(), excerpt=text)
    model = os.environ.get("RICHY_BRAIN_REFLECT_MODEL", "sonnet")
    home().mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [exe, "-p", "--model", model, "--tools", "", "--strict-mcp-config",
         "--no-session-persistence", "--output-format", "text"],
        input=prompt, capture_output=True, text=True, timeout=600,
        env={**os.environ, CHILD_ENV: "1"}, cwd=home(),
    )
    if proc.returncode != 0:
        _log(f"claude failed ({proc.returncode}): {proc.stderr[-500:]}")
        return
    _seen(transcript, users)
    lessons = parse_lessons(proc.stdout)
    added = inbox.add(lessons, source=f"{project} · {transcript.stem[:8]}")
    _log(f"{transcript.name}: {users} user msgs, {len(lessons)} proposed, {added} queued")


def main():
    """Hook entry: hand the work to a detached process and return immediately."""
    if os.environ.get(CHILD_ENV):
        sys.exit(0)
    try:
        payload = json.load(sys.stdin)
        transcript = payload.get("transcript_path")
        if transcript and Path(transcript).exists():
            project = Path(payload.get("cwd") or ".").name
            home().mkdir(parents=True, exist_ok=True)
            with open(home() / "reflect.log", "ab") as log:  # the child keeps its own copy
                subprocess.Popen(
                    [sys.executable, "-m", "richy_brain.reflect", transcript, project],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                )
    except Exception as e:  # noqa: BLE001 - never block session end
        print(f"(richy-brain reflect error: {e})", file=sys.stderr)
    sys.exit(0)


if __name__ == "__main__":
    try:
        run(Path(sys.argv[1]), sys.argv[2])
    except Exception as e:  # noqa: BLE001
        _log(f"error: {e!r}")
