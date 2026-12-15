"""Hybrid search over a Brain's markdown: local embeddings + SQLite FTS5, fused by rank.

The index is a cache: it is rebuilt incrementally from the .md files whenever they change,
so the markdown stays the single source of truth.
"""
from __future__ import annotations

import fcntl
import os
import sqlite3
import subprocess
import sys
import time
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .store import Brain, chunk_markdown

# Multilingual, ~1.1 GB, CPU via ONNX. On our benchmark (Vietnamese requests vs. English
# principles) it separated relevant from irrelevant best of the fastembed models we tried
# (paraphrase-multilingual-mpnet, multilingual-e5-large). ~120 ms per query inside the daemon.
DEFAULT_MODEL = "Qwen/Qwen3-Embedding-0.6B-Q"

# Some models expect different prefixes for queries and for documents.
_QUERY_PREFIX = {
    "Qwen/Qwen3-Embedding-0.6B-Q":
        "Instruct: Given a coding request, retrieve the coding guidelines that apply to it\nQuery: ",
    "intfloat/multilingual-e5-large": "query: ",
}
_DOC_PREFIX = {"intfloat/multilingual-e5-large": "passage: "}


def _query_text(q: str) -> str:
    return _QUERY_PREFIX.get(_model_name(), "") + q


def _doc_text(d: str) -> str:
    return _DOC_PREFIX.get(_model_name(), "") + d


def _model_name() -> str:
    return os.environ.get("RICHY_BRAIN_MODEL", DEFAULT_MODEL) if _embeddings_enabled() else "none"


def _embeddings_enabled() -> bool:
    return os.environ.get("RICHY_BRAIN_EMBED", "1") != "0"


@lru_cache(maxsize=1)
def _embedder():
    from fastembed import TextEmbedding  # heavy import, load lazily
    from .daemon import home
    # Not fastembed's default (/tmp), which is wiped at reboot: a 1 GB re-download then.
    return TextEmbedding(_model_name(), cache_dir=str(home() / "models"))


def _normalize(vecs: np.ndarray) -> np.ndarray:
    vecs = np.asarray(vecs, dtype=np.float32)
    return vecs / np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-12)


def _local_embed(texts: list[str]) -> np.ndarray:
    """Embed in this process (loads the model: ~3 s, ~2 GB RAM). Used by the daemon."""
    return _normalize(np.array(list(_embedder().embed(texts))))


def _embed(texts: list[str], wait: bool = True) -> np.ndarray | None:
    """Embed through the shared daemon, starting it if needed.
    wait=False (hooks): return None at once if the daemon is not ready, never load the model.
    wait=True (MCP server, CLI): wait for the daemon, fall back to a local model."""
    if not _embeddings_enabled():
        return None
    if os.environ.get("RICHY_BRAIN_DAEMON", "1") == "0":
        return _local_embed(texts) if wait else None
    from . import daemon
    vecs = daemon.embed_remote(texts, timeout=60 if wait else 3)
    if vecs is None:
        daemon.ensure_running()
        if not wait:
            return None
        vecs = daemon.embed_remote(texts, timeout=120)
    return _normalize(vecs) if vecs is not None else _local_embed(texts)


# Generic coding requests. A chunk's mean similarity to them is its "hub" score: short, generic
# entries ("write clean code") resemble every request, and a Vietnamese query resembles
# anything mentioning Vietnamese. Ranking by similarity minus hub score (hubness correction)
# put the right principle first on every case of our benchmark, where raw cosine did not.
HUB_PROBES = [
    "sửa lỗi hiển thị trên trang chủ", "thêm field mới vào form đăng ký", "viết hàm tính tổng đơn hàng",
    "tối ưu query chậm", "refactor service user cho gọn", "thêm endpoint lấy danh sách sản phẩm",
    "fix bug login không được", "viết script import csv", "giải thích đoạn code này",
    "thêm cache cho api", "cập nhật thư viện lên bản mới", "đổi tên biến cho rõ nghĩa",
    "add pagination to the orders list", "fix the failing test", "write a cron job",
    "add a new column", "rename this function", "review this pull request",
    "add logging to payment flow", "set up docker for the project", "thêm validate cho input",
    "tạo module notification mới", "gửi email khi đăng ký xong", "xử lý upload ảnh",
]
INDEX_VERSION = "3"  # bump when the stored data changes shape: forces a rebuild


@dataclass
class Hit:
    scope: str
    file: str
    heading: str
    text: str
    score: float
    sim: float | None = None  # cosine similarity to the query, when embeddings were used
    rel: float | None = None  # sim minus the chunk's hub score: what relevance filters use
    section: str = ""


class Index:
    def __init__(self, brain: Brain):
        self.brain = brain
        brain.dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(brain.index_path)
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS files(name TEXT PRIMARY KEY, mtime REAL, size INTEGER);
            CREATE TABLE IF NOT EXISTS chunks(
                id INTEGER PRIMARY KEY, file TEXT, heading TEXT, text TEXT, vec BLOB, hub REAL,
                section TEXT);
            CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(
                heading, text, content='chunks', content_rowid='id', tokenize='unicode61');
            CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
            """
        )
        # Vectors from another model, or data of an older layout: rebuild everything.
        tag = f"{_model_name()}|v{INDEX_VERSION}"
        row = self.db.execute("SELECT value FROM meta WHERE key='model'").fetchone()
        stored_model, _, stored_v = (row[0] if row else "").partition("|v")
        # A process still running older code (e.g. a long-lived MCP server) must not wipe an
        # index built by newer code: it only reads it.
        self.read_only = stored_model == _model_name() and stored_v.isdigit() and int(stored_v) > int(INDEX_VERSION)
        if not self.read_only and (row is None or row[0] != tag):
            self.db.executescript(
                "DROP TABLE IF EXISTS fts; DROP TABLE IF EXISTS chunks; DELETE FROM files;"
                "CREATE TABLE chunks(id INTEGER PRIMARY KEY, file TEXT, heading TEXT, text TEXT,"
                " vec BLOB, hub REAL, section TEXT);"
                "CREATE VIRTUAL TABLE fts USING fts5(heading, text, content='chunks',"
                " content_rowid='id', tokenize='unicode61');"
            )
            self.db.execute("INSERT OR REPLACE INTO meta VALUES('model', ?)", (tag,))
            self.db.commit()

    def close(self):
        self.db.close()

    def sync(self, wait: bool = True) -> int:
        """Re-index changed/new files, drop deleted ones. Returns number of files re-indexed.
        wait=False (hooks) never embeds documents, which can take minutes: it hands the work to
        a background process and leaves the index as it is, so no chunk is ever stored without
        its vector."""
        if self.read_only:
            return 0
        on_disk = {p.name: p for p in self.brain.files()}
        known = {n: (m, s) for n, m, s in self.db.execute("SELECT name, mtime, size FROM files")}
        changed = [
            p for n, p in on_disk.items()
            if known.get(n) != (p.stat().st_mtime, p.stat().st_size)
        ]
        if not wait and _embeddings_enabled() and (changed or set(known) - set(on_disk)):
            reindex_in_background(self.brain)
            return 0
        prepared = []
        probes = self._probes() if changed and _embeddings_enabled() else None
        for p in changed:
            chunks = chunk_markdown(p.name, p.read_text(encoding="utf-8"))
            vecs, hubs = [None] * len(chunks), [None] * len(chunks)
            if chunks and probes is not None:
                texts = [_doc_text(f"{c.heading}\n{c.text}") for c in chunks]
                # Small batches keep each daemon request short.
                vecs = np.vstack([_embed(texts[i:i + 16]) for i in range(0, len(texts), 16)])
                hubs = (vecs @ probes.T).mean(axis=1).tolist()
            prepared.append((p, chunks, vecs, hubs))
        for name in set(known) - set(on_disk):
            self._drop(name)
        for p, chunks, vecs, hubs in prepared:
            self._drop(p.name)
            for c, v, hub in zip(chunks, vecs, hubs):
                cur = self.db.execute(
                    "INSERT INTO chunks(file, heading, text, vec, hub, section) VALUES (?,?,?,?,?,?)",
                    (c.file, c.heading, c.text, None if v is None else v.tobytes(), hub, c.section),
                )
                self.db.execute(
                    "INSERT INTO fts(rowid, heading, text) VALUES (?,?,?)",
                    (cur.lastrowid, c.heading, c.text),
                )
            st = p.stat()
            self.db.execute(
                "INSERT OR REPLACE INTO files VALUES (?,?,?)", (p.name, st.st_mtime, st.st_size)
            )
        self.db.commit()
        return len(changed)

    def _probes(self) -> np.ndarray:
        """Embeddings of HUB_PROBES, cached in the index (they depend only on the model)."""
        row = self.db.execute("SELECT value FROM meta WHERE key='probes'").fetchone()
        if row:
            return np.frombuffer(bytes.fromhex(row[0]), dtype=np.float32).reshape(len(HUB_PROBES), -1)
        probes = _embed([_query_text(p) for p in HUB_PROBES])
        self.db.execute("INSERT OR REPLACE INTO meta VALUES('probes', ?)", (probes.tobytes().hex(),))
        return probes

    def _drop(self, name: str):
        for (cid, heading, text) in self.db.execute(
            "SELECT id, heading, text FROM chunks WHERE file=?", (name,)
        ).fetchall():
            self.db.execute(
                "INSERT INTO fts(fts, rowid, heading, text) VALUES('delete', ?, ?, ?)",
                (cid, heading, text),
            )
        self.db.execute("DELETE FROM chunks WHERE file=?", (name,))
        self.db.execute("DELETE FROM files WHERE name=?", (name,))

    def search(self, query: str, k: int = 6, wait: bool = True) -> list[Hit]:
        rows = {
            cid: (f, h, t, v, hub, sec)
            for cid, f, h, t, v, hub, sec in self.db.execute(
                "SELECT id, file, heading, text, vec, hub, section FROM chunks")
        }
        if not rows:
            return []
        ranked_lists: list[list[int]] = []

        # Keyword ranking (BM25). Quote each term so user text can't break FTS syntax.
        terms = [t for t in query.replace('"', " ").split() if t]
        if terms:
            fts_q = " OR ".join(f'"{t}"' for t in terms)
            ranked_lists.append([
                r[0] for r in self.db.execute(
                    "SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY bm25(fts) LIMIT 30", (fts_q,)
                )
            ])

        # Semantic ranking (cosine).
        sim_of: dict[int, float] = {}
        rel_of: dict[int, float] = {}
        with_vec = [(cid, r[3]) for cid, r in rows.items() if r[3] is not None]
        q = _embed([_query_text(query)], wait) if with_vec else None
        if q is not None:
            ids = [cid for cid, _ in with_vec]
            mat = np.frombuffer(b"".join(v for _, v in with_vec), dtype=np.float32)
            sims = mat.reshape(len(ids), -1) @ q[0]
            rels = sims - np.array([rows[cid][4] or 0.0 for cid in ids], dtype=np.float32)
            sim_of = {cid: float(s) for cid, s in zip(ids, sims)}
            rel_of = {cid: float(r) for cid, r in zip(ids, rels)}
            ranked_lists.append([ids[i] for i in np.argsort(-rels)[:30]])

        # Reciprocal rank fusion.
        scores: dict[int, float] = {}
        for lst in ranked_lists:
            for rank, cid in enumerate(lst):
                scores[cid] = scores.get(cid, 0.0) + 1.0 / (60 + rank)
        best = sorted(scores.items(), key=lambda kv: -kv[1])[:k]
        return [
            Hit(self.brain.scope, rows[cid][0], rows[cid][1], rows[cid][2], round(s, 4),
                round(sim_of[cid], 3) if cid in sim_of else None,
                round(rel_of[cid], 3) if cid in rel_of else None,
                rows[cid][5] or "")
            for cid, s in best
        ]


def reindex_in_background(brain: Brain) -> None:
    """Start `python -m richy_brain.index <dir>` detached; it exits at once if one is running."""
    brain.dir.mkdir(parents=True, exist_ok=True)
    with open(brain.dir.parent / "reindex.log", "ab") as log:  # the child keeps its own copy
        subprocess.Popen(
            [sys.executable, "-m", "richy_brain.index", str(brain.dir), brain.scope],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
        )


def _reindex_main(directory: str, scope: str) -> None:
    brain = Brain(Path(directory), scope)
    with open(brain.dir / ".reindex.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return  # another reindex is already running
        idx = Index(brain)
        try:
            t = time.time()
            n = idx.sync(wait=True)
            print(f"{time.ctime()} re-indexed {n} file(s) in {brain.dir} in {time.time() - t:.0f}s", flush=True)
        finally:
            idx.close()


def search_brains(brains: list[Brain], query: str, k: int = 6, wait: bool = True) -> list[Hit]:
    hits: list[Hit] = []
    for b in brains:
        if not b.exists():
            continue
        idx = Index(b)
        try:
            idx.sync(wait)
            hits += idx.search(query, k, wait)
        finally:
            idx.close()
    return sorted(hits, key=lambda h: -h.score)[:k]


if __name__ == "__main__":
    _reindex_main(sys.argv[1], sys.argv[2])
