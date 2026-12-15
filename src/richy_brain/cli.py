"""Small CLI for using the brain outside Claude Code: status, search, facts, reindex."""
from __future__ import annotations

import argparse
import json
import os

from .index import Index, search_brains
from .scan import scan
from .store import Brain, project_root


def main():
    ap = argparse.ArgumentParser(prog="richy-brain")
    ap.add_argument("--project", default=None, help="project path (default: cwd)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("facts")
    sub.add_parser("reindex")
    ld = sub.add_parser("loaded", help="what the hooks loaded into a chat")
    ld.add_argument("--session", default=None, help="session id (prefix ok); default: latest here")
    ld.add_argument("--full", action="store_true", help="include the exact injected text")
    s = sub.add_parser("search")
    s.add_argument("query")
    s.add_argument("-k", type=int, default=6)
    a = ap.parse_args()

    brains = [Brain.for_project(a.project), Brain.global_()]
    if a.cmd == "status":
        for b in brains:
            print(f"[{b.scope}] {b.dir}")
            for p in b.files():
                print(f"   {p.name}")
    elif a.cmd == "facts":
        print(json.dumps(scan(project_root(a.project)), indent=1, ensure_ascii=False))
    elif a.cmd == "reindex":
        for b in brains:
            if b.exists():
                idx = Index(b)
                print(f"[{b.scope}] re-indexed {idx.sync()} file(s)")
                idx.close()
    elif a.cmd == "loaded":
        from . import trace
        path = trace.find_session(a.session, a.project or os.getcwd())
        print(trace.describe(path, a.full) if path else "No richy-brain record yet.")
    elif a.cmd == "search":
        for h in search_brains(brains, a.query, a.k):
            print(f"\n[{h.scope}:{h.file} › {h.heading}] {h.score}\n{h.text}")


if __name__ == "__main__":
    main()
