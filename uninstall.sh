#!/usr/bin/env bash
# Remove richy-brain from Claude Code. Memory folders (.brain/, ~/.richy-brain) are kept.
set -uo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
for f in "$HERE"/claude/agents/*.md; do rm -f "$HOME/.claude/agents/$(basename "$f")"; done
rm -f "$HOME/.claude/skills/brain-init"; for s in "$HERE"/claude/skills/*/; do rm -f "$HOME/.claude/skills/$(basename "$s")"; done
CLAUDE_BIN="$(command -v claude || ls -d "$HOME"/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude 2>/dev/null | sort -V | tail -1)"
[ -n "$CLAUDE_BIN" ] && "$CLAUDE_BIN" mcp remove --scope user richy-brain
python3 - "$HOME/.claude/settings.json" "$HERE/.venv/bin" <<'PY'
import json, sys, pathlib
p, bin_dir = pathlib.Path(sys.argv[1]), sys.argv[2]
ours = {f"{bin_dir}/{e}" for e in ("richy-brain-hook", "richy-brain-prompt-hook", "richy-brain-reflect")}
if p.exists():
    d = json.loads(p.read_text())
    for event, groups in d.get("hooks", {}).items():
        d["hooks"][event] = [g for g in groups if not any(h.get("command") in ours for h in g.get("hooks", []))]
    allow = d.get("permissions", {}).get("allow", [])
    if "mcp__richy-brain" in allow: allow.remove("mcp__richy-brain")
    p.write_text(json.dumps(d, indent=2) + "\n")
PY
echo "Uninstalled."
