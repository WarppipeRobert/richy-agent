#!/usr/bin/env bash
# Install richy-brain into Claude Code (user scope):
#   1. Python venv with the MCP server + hook
#   2. symlink the analyst subagents and the /brain-init skill into ~/.claude
#   3. register the MCP server, add the SessionStart hook (settings.json is backed up)
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
VENV="$HERE/.venv"
CLAUDE_DIR="$HOME/.claude"

echo "==> Python environment"
if [ ! -x "$VENV/bin/python" ]; then
  if python3 -m venv "$VENV" 2>/dev/null; then :
  elif command -v uv >/dev/null; then rm -rf "$VENV"; uv venv -q "$VENV"
  else
    rm -rf "$VENV"
    echo "Cannot create a venv. Install one of:"
    echo "   sudo apt install python3.12-venv"
    echo "   curl -LsSf https://astral.sh/uv/install.sh | sh"
    exit 1
  fi
fi
if [ -x "$VENV/bin/pip" ]; then "$VENV/bin/pip" install -q -e "$HERE"
else uv pip install -q --python "$VENV/bin/python" -e "$HERE"; fi

echo "==> Downloading the embedding model (one time, ~1.1 GB)"
"$VENV/bin/python" -c "from richy_brain.index import _local_embed; _local_embed(['xin chào'])" >/dev/null

echo "==> Subagents and skill -> $CLAUDE_DIR"
mkdir -p "$CLAUDE_DIR/agents" "$CLAUDE_DIR/skills"
for f in "$HERE"/claude/agents/*.md; do ln -sfn "$f" "$CLAUDE_DIR/agents/$(basename "$f")"; done
rm -f "$CLAUDE_DIR/skills/brain-init"  # replaced by brain-learn
for s in "$HERE"/claude/skills/*/; do ln -sfn "${s%/}" "$CLAUDE_DIR/skills/$(basename "$s")"; done

echo "==> MCP server"
CLAUDE_BIN="$(command -v claude || ls -d "$HOME"/.vscode/extensions/anthropic.claude-code-*/resources/native-binary/claude 2>/dev/null | sort -V | tail -1 || true)"
if [ -n "$CLAUDE_BIN" ]; then
  "$CLAUDE_BIN" mcp remove --scope user richy-brain >/dev/null 2>&1 || true
  "$CLAUDE_BIN" mcp add --scope user richy-brain -- "$VENV/bin/richy-brain-server"
else
  echo "claude CLI not found. Run manually:"
  echo "   claude mcp add --scope user richy-brain -- $VENV/bin/richy-brain-server"
fi

echo "==> Hooks: SessionStart (load memory), UserPromptSubmit (relevant principles), SessionEnd (reflect)"
SETTINGS="$CLAUDE_DIR/settings.json"
[ -f "$SETTINGS" ] && cp "$SETTINGS" "$SETTINGS.bak.$(date +%Y%m%d%H%M%S)"
"$VENV/bin/python" - "$SETTINGS" "$VENV/bin" <<'PY'
import json, sys, pathlib
path, bin_dir = pathlib.Path(sys.argv[1]), sys.argv[2]
data = json.loads(path.read_text()) if path.exists() else {}
for event, exe, timeout in [
    ("SessionStart", "richy-brain-hook", 15),
    ("UserPromptSubmit", "richy-brain-prompt-hook", 10),
    ("SessionEnd", "richy-brain-reflect", 10),
]:
    cmd = f"{bin_dir}/{exe}"
    groups = data.setdefault("hooks", {}).setdefault(event, [])
    if not any(h.get("command") == cmd for g in groups for h in g.get("hooks", [])):
        groups.append({"hooks": [{"type": "command", "command": cmd, "timeout": timeout}]})
perms = data.setdefault("permissions", {}).setdefault("allow", [])
if "mcp__richy-brain" not in perms:
    perms.append("mcp__richy-brain")
path.write_text(json.dumps(data, indent=2) + "\n")
PY

echo
echo "Done. Restart Claude Code, open any project and run:  /brain-learn"
