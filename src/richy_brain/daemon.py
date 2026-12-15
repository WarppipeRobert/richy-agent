"""Embedding daemon: keeps the model in memory so hooks and MCP servers can embed text in
milliseconds instead of loading a ~1 GB model (≈3 s) in every process.

Protocol over a unix socket, one request per connection:
    -> {"texts": ["...", ...]}\n
    <- {"dim": 768, "b64": "<float32 little-endian, row-major>"}\n
The daemon exits after IDLE_SECONDS without requests; clients restart it on demand.
"""
from __future__ import annotations

import base64
import fcntl
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

import numpy as np

IDLE_SECONDS = 20 * 60


def home() -> Path:
    return Path(os.environ.get("RICHY_BRAIN_HOME", Path.home() / ".richy-brain"))


def sock_path() -> Path:
    return home() / "embed.sock"


def embed_remote(texts: list[str], timeout: float) -> np.ndarray | None:
    """Embed through the daemon; None if it is not running or too slow."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            s.connect(str(sock_path()))
            s.sendall(json.dumps({"texts": texts}).encode() + b"\n")
            buf = b""
            while not buf.endswith(b"\n"):
                chunk = s.recv(1 << 20)
                if not chunk:
                    return None
                buf += chunk
        resp = json.loads(buf)
        vecs = np.frombuffer(base64.b64decode(resp["b64"]), dtype="<f4")
        return vecs.reshape(len(texts), resp["dim"])
    except (OSError, ValueError, KeyError):
        return None


def is_running() -> bool:
    """A daemon is listening (it may be busy: liveness is not the same as a quick answer)."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            s.connect(str(sock_path()))
        return True
    except OSError:
        return False


def ensure_running() -> None:
    """Start the daemon in the background if none is listening (the lock makes concurrent
    starts safe: extra copies exit immediately)."""
    if is_running():
        return
    home().mkdir(parents=True, exist_ok=True)
    with open(home() / "daemon.log", "ab") as log:  # the child keeps its own copy
        subprocess.Popen(
            [sys.executable, "-m", "richy_brain.daemon"],
            stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
        )


def serve(load_embedder: Callable[[], Callable[[list[str]], np.ndarray]],
          idle_seconds: float = IDLE_SECONDS) -> bool:
    """Take the lock, listen, *then* load the model: clients that connect during the slow
    load wait in the backlog instead of starting a second daemon."""
    home().mkdir(parents=True, exist_ok=True)
    lock = open(home() / "embed.lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        lock.close()
        return False  # another daemon owns the socket
    path = sock_path()
    path.unlink(missing_ok=True)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(str(path))
    os.chmod(path, 0o600)
    srv.listen(16)
    embed = load_embedder()
    srv.settimeout(5)
    last = time.monotonic()
    try:
        while time.monotonic() - last < idle_seconds:
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            last = time.monotonic()
            with conn:
                try:
                    conn.settimeout(10)
                    buf = b""
                    while not buf.endswith(b"\n"):
                        chunk = conn.recv(1 << 20)
                        if not chunk:
                            break
                        buf += chunk
                    vecs = np.asarray(embed(json.loads(buf)["texts"]), dtype="<f4")
                    conn.sendall(json.dumps({
                        "dim": int(vecs.shape[1]),
                        "b64": base64.b64encode(vecs.tobytes()).decode(),
                    }).encode() + b"\n")
                except BrokenPipeError:
                    pass  # the client gave up waiting (hooks have a short timeout)
                except (OSError, ValueError, KeyError) as e:
                    print(f"bad request: {e}", file=sys.stderr, flush=True)
    finally:
        srv.close()
        path.unlink(missing_ok=True)
        lock.close()
    return True


def main():
    from .index import _local_embed

    def load():
        _local_embed(["warm up"])
        return _local_embed

    if serve(load):
        print(f"{time.ctime()} daemon (pid {os.getpid()}) idle, exited", flush=True)


if __name__ == "__main__":
    main()
