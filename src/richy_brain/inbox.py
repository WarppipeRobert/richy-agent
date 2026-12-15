"""Lessons proposed by end-of-session reflection, waiting for the user's approval.

Stored as JSON (not .md) so nothing unapproved is indexed or injected into context.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
from contextlib import contextmanager
from datetime import date
from pathlib import Path

from .store import Brain

INBOX_FILE = "inbox.json"


def _path() -> Path:
    return Brain.global_().dir / INBOX_FILE


@contextmanager
def _locked():
    """Exclusive access: reflections of two sessions may finish at the same time."""
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p.with_suffix(".lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        items = json.loads(p.read_text(encoding="utf-8")) if p.exists() else []
        yield items
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(items, indent=1, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, p)


def load() -> list[dict]:
    p = _path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []


def add(lessons: list[dict], source: str) -> int:
    """Queue lessons ({fact, topic, evidence}); skip exact duplicates. Returns how many added."""
    added = 0
    with _locked() as items:
        known = {i["fact"].strip().lower() for i in items}
        for l in lessons:
            fact = str(l.get("fact", "")).strip()
            if not fact or fact.lower() in known:
                continue
            items.append({
                "id": hashlib.sha1(fact.encode()).hexdigest()[:8],
                "fact": fact,
                "topic": str(l.get("topic") or "general").strip(),
                "evidence": str(l.get("evidence") or "").strip()[:300],
                "source": source,
                "date": date.today().isoformat(),
            })
            known.add(fact.lower())
            added += 1
    return added


def resolve(keep: list[str], drop: list[str]) -> tuple[list[str], list[str]]:
    """Save kept lessons to memories.md and remove kept + dropped ones from the inbox.
    Returns (saved facts, unknown ids)."""
    saved, wanted = [], set(keep) | set(drop)
    brain = Brain.global_()
    with _locked() as items:
        found = {i["id"] for i in items}
        for i in items:
            if i["id"] in keep:
                brain.remember(i["fact"], i["topic"])
                saved.append(i["fact"])
        items[:] = [i for i in items if i["id"] not in wanted]
    return saved, sorted(wanted - found)
