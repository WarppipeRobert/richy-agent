---
name: brain-learn
description: Learn the coding style, design thinking and working habits of the current project (all of its code, whoever wrote it) with parallel analyst subagents, and merge them into their personal brain (~/.richy-brain/global) so every future project follows them. Writes nothing into the project. Use when the user runs /brain-learn, or asks to "learn my style / how I code / how I think from this project".
---

# brain-learn: learn coding style and design thinking from this project

The personal brain is markdown in `~/.richy-brain/global/`, served by the `richy-brain` MCP
server (`brain_*` tools, default scope `global`). It holds the style the user wants applied
everywhere, not facts about any one repository: every project learned from adds evidence to the
same principles. Learn from all of a project's code, whoever wrote it.

| file | holds |
|---|---|
| `core.md` | ≤ 100 lines, injected into every session in every project |
| `principles.md` | design thinking & architecture principles |
| `style.md` | code style, grouped by universal → language → stack |
| `patterns.md` | reusable solutions to recurring problems |
| `workflow.md` | testing, quality gates, git, migrations, tooling habits |
| `sources.md` | which projects were learned, when, stack, user's commit share |
| `memories.md` | facts the user taught by hand: highest priority, **never edit it here** |

**Never write anything inside the project** (no `.brain/`, no project files).

## 1. Gather facts

- `brain_scan_facts` for the current project; keep the JSON.
- Read the project's own rule files if present (`CLAUDE.md`, `AGENTS.md`, `CODING_RULE*.md`,
  `CONTRIBUTING.md`): rules written down by the team are the strongest evidence of intent.
- `brain_read` each global file (`sources.md` first) so you know what is already learned.
  If this project is already in `sources.md`, this is a refresh: update rather than duplicate.

## 2. Fan out the analysts (in parallel)

Launch in **one message**, giving each the facts JSON, the paths of the project's rule files and
any focus the user asked for:

| subagent_type | returns candidates for |
|---|---|
| `brain-architect` | `principles.md` |
| `brain-stylist` | `style.md` |
| `brain-patterns` | `patterns.md` |
| `brain-toolsmith` | `workflow.md` |

## 3. Vet the candidates

- Spot-check 2–3 evidence refs per analyst with Read/Grep; drop wrong ones.
- Drop candidates that are generic (true of all good code, e.g. "use meaningful names"), that
  only make sense in this repo, or that are weak and seen in one place only.
- Re-word anything still project-specific into a transferable rule.

## 4. Merge into the global files

For each of the four files, merge the vetted candidates into its current content and save the
whole file with `brain_write`. Entry format, one `###` per entry so search finds it alone:

```markdown
# Style

## Universal
### Early return over nesting
Return early on invalid state; keep the happy path unindented.
Why: …
_seen: mid-api (strong) · shop-app (strong)_

## TypeScript
### Money as string
…

## NestJS
…
```

Section order: `Universal`, then `Backend services` / `Frontend` / `Mobile` (concerns of that
kind of project in any language), then one `##` per language or stack, then domains (e.g.
`## Domain: money & ledgers`).

Section titles drive filtering: each session only loads the sections whose title names a stack
the current project uses (detected from its manifests), plus every section whose title names no
stack. So:
- `Universal` means *any* project, including a frontend, a CLI or a script. A rule about
  databases, transactions, workers or migrations is **not** universal: put it under
  `## Backend services`. One learned from a backend-only history is backend until a project of
  another kind confirms it.
- Name stacks exactly as words: `TypeScript`, `NestJS`, `TypeORM`, `PostgreSQL`, `React`,
  `Next.js`, `React Native`, `Python`, `FastAPI`, `Go`. Give each stack its own section: a title
  combining several (`TypeORM / PostgreSQL`) loads whenever the project uses *any* of them, so
  ORM rules would reach a SQLAlchemy + PostgreSQL project.
- Domains (`Domain: …`) name no stack, so they always load: keep them stack-neutral.

Merge rules:
- **Same principle already there** → keep one entry, sharpen the wording if the new evidence
  helps, append this project to its `_seen:` line.
- **New** → add under the right section with `_seen: <project> (strong|weak)_`.
- **Contradicts an existing entry** → do not overwrite. Keep both under one entry titled
  `### ⚖ <topic>` stating each variant and its projects, and ask the user about it in step 6.
- Entries contradicted by `memories.md` lose: the user's explicit words win.
- Keep each file readable: ≤ ~250 lines. When it grows, drop the weakest single-project entries.

Then update `sources.md` (one row per project: name, date, stack, commit share, one-line note).

## 5. Rewrite core.md

`core.md` is what is never forgotten, so make it the learned style at a glance (≤ 100 lines):

```markdown
# How I code — core
_Learned from: <projects> · updated YYYY-MM-DD_

## How I think (design)
5–10 principles from principles.md: the reasoning that shapes every project.

## Universal rules
8–15 style/pattern/workflow rules that apply in any kind of project and language.

## Backend services
Rules for any backend (DB, transactions, workers, migrations). Add `## Frontend` /
`## Mobile` likewise once learned from such projects.

## Per stack
### TypeScript
### NestJS
3–8 most important rules each, one `###` per stack so each is filtered on its own.
Only stacks learned so far.

## Domain rules
### Money & ledgers
Only when learned (e.g. finance, realtime, blockchain).

## Deeper memory
principles.md · style.md · patterns.md · workflow.md · memories.md, via `brain_search`.
```

Prefer entries seen in several projects, and `strong`. Carry the most important
`memories.md` points in, worded the same.

## 6. Report

In the user's language, briefly: what was new, what got confirmed by a second project, any
`⚖` conflicts to decide (ask them directly), and what you dropped as project-specific. Remind
them they can correct you any time with "nhớ: …" (saved via `brain_remember`).
