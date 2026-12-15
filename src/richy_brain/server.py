"""MCP server exposing the project brain to Claude Code (stdio transport)."""
from __future__ import annotations

import json

from mcp.server.fastmcp import FastMCP

from . import inbox, trace
from .index import Index, search_brains
from .scan import scan
from .store import Brain, project_root

mcp = FastMCP("richy-brain")


def _brain(scope: str, project_path: str | None) -> Brain:
    if scope == "global":
        return Brain.global_()
    if scope == "project":
        return Brain.for_project(project_path)
    raise ValueError("scope must be 'project' or 'global'")


def _reindex(brain: Brain) -> None:
    idx = Index(brain)
    try:
        idx.sync()
    finally:
        idx.close()


@mcp.tool()
def brain_status(project_path: str | None = None) -> str:
    """Show which memory files exist for this project and globally, with their sizes.
    project_path defaults to the current project."""
    out = {}
    for b in (Brain.for_project(project_path), Brain.global_()):
        out[b.scope] = {
            "dir": str(b.dir),
            "files": {p.name: f"{len(p.read_text(encoding='utf-8').splitlines())} lines" for p in b.files()},
        }
    return json.dumps(out, indent=2, ensure_ascii=False)


@mcp.tool()
def brain_scan_facts(project_path: str | None = None) -> str:
    """Collect objective facts about the repository (languages, config files, dependencies,
    naming styles, test layout, representative files, recent commit messages, dir tree).
    Use this as the starting point before analysing a codebase's style."""
    return json.dumps(scan(project_root(project_path)), indent=1, ensure_ascii=False)


@mcp.tool()
def brain_read(file: str = "core.md", scope: str = "global", project_path: str | None = None) -> str:
    """Read one memory file of the personal (global) brain in full, e.g. 'style.md'."""
    text = _brain(scope, project_path).read(file)
    return text if text is not None else f"(no {file} in {scope} brain)"


@mcp.tool()
def brain_write(file: str, content: str, scope: str = "global", project_path: str | None = None) -> str:
    """Create or overwrite a file of the personal (global) brain and re-index it.
    Files: core.md (short, loaded every session), principles.md, style.md, patterns.md,
    workflow.md, sources.md. Read the current file first: this replaces it."""
    b = _brain(scope, project_path)
    p = b.write(file, content)
    _reindex(b)
    return f"wrote {p}"


@mcp.tool()
def brain_remember(fact: str, topic: str = "general", scope: str = "global",
                   project_path: str | None = None) -> str:
    """Save one durable preference/convention/decision of the user (append to memories.md
    under `topic`). Phrase it so it applies to any project; mention the stack if it is
    stack-specific (e.g. 'NestJS: ...')."""
    b = _brain(scope, project_path)
    p = b.remember(fact, topic)
    _reindex(b)
    return f"remembered in {p}"


@mcp.tool()
def brain_search(query: str, k: int = 6, project_path: str | None = None) -> str:
    """Search the learned coding style and design principles (semantic + keyword).
    Use before writing code in an area, e.g. 'how to handle API errors', 'NestJS module layout',
    'money arithmetic'."""
    hits = search_brains([Brain.for_project(project_path), Brain.global_()], query, k)
    if not hits:
        return "No memories found. Run /brain-learn in a project to learn from it."
    return "\n\n---\n\n".join(
        f"[{h.scope}:{h.file} › {h.heading or '(top)'}] score={h.score}\n{h.text}" for h in hits
    )


@mcp.tool()
def brain_inbox_list() -> str:
    """Lessons proposed from earlier sessions (where the user corrected you or stated a
    preference), waiting for the user's approval. Show them to the user as a numbered list
    with their evidence and ask which to keep, reword or drop."""
    items = inbox.load()
    return json.dumps(items, indent=1, ensure_ascii=False) if items else "Inbox is empty."


@mcp.tool()
def brain_inbox_resolve(keep: list[str], drop: list[str]) -> str:
    """Apply the user's decision on inbox lessons by id: `keep` ones are saved to memories.md,
    `drop` ones are discarded. To keep a lesson with different wording, call brain_remember
    with the new wording and put its id in `drop`."""
    saved, unknown = inbox.resolve(keep, drop)
    _reindex(Brain.global_())
    msg = f"saved {len(saved)}, removed {len(set(keep) | set(drop)) - len(unknown)}"
    return msg + (f"; unknown ids: {unknown}" if unknown else "") + f"; {len(inbox.load())} left"


@mcp.tool()
def brain_loaded(session_id: str | None = None, full: bool = False, project_path: str | None = None) -> str:
    """What richy-brain put into a chat's context: at session start (sections, memories, detected
    stack, omitted sections) and for each prompt (principles added, or why none). Defaults to the
    latest session started in this project. full=True includes the exact injected text.
    Show the result to the user as is."""
    path = trace.find_session(session_id, project_path or str(project_root(project_path)))
    return trace.describe(path, full) if path else "No richy-brain record for this session yet."


def main():
    mcp.run()


if __name__ == "__main__":
    main()
