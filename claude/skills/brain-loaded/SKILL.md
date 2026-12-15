---
name: brain-loaded
description: Show what richy-brain loaded into this chat (session-start memory and the principles added for each prompt, with the detected stack and omitted sections). Use when the user runs /brain-loaded or asks what memory/principles were loaded in this chat.
---

Call the `brain_loaded` MCP tool (pass `full: true` only if the user asks for the exact text).
Show its output to the user as is, in a code block, then add at most two lines in the user's
language pointing out anything notable (e.g. prompts where nothing was added and why).
Do not re-describe the memory from your own context: the tool's record is the source of truth.
