"""Persistent Rust worker client for `decomp-mcp-gateway similarity`.

Offloads MIPS opcode shape extraction, shingle indexing (`add`, `estimate`,
`query`, `best`), mnemonic ranking (`rank`), and Capstone disassembly
(`scoring._disassemble`) out of the Python process so background matched-source
reuse does not hold the GIL. Falls back cleanly to Python when the gateway is
absent, older than `similarity`, or `DECOMP_RUST_SIMILARITY=off`.
"""

from __future__ import annotations

import atexit
import json
import os
import subprocess
import threading
from collections import deque
from pathlib import Path

_DISABLED = ("0", "off", "false", "no")
_PROBE_CACHE: dict[tuple[str, int], str] = {}
_PROBE_LOCK = threading.Lock()


def enabled() -> bool:
    """Whether Rust similarity/disassembly offloading is permitted by env."""
    return os.environ.get("DECOMP_RUST_SIMILARITY", "").strip().lower() not in _DISABLED


def _gateway_exe() -> Path | None:
    if not enabled():
        return None
    from .app import mcp_gateway

    return mcp_gateway.program()


def _help(exe: Path) -> str:
    """The worker's `--help` (the commands it knows), once per build of the gateway; "" when it has none."""
    try:
        key = (str(exe), exe.stat().st_mtime_ns)
    except OSError:
        return ""
    with _PROBE_LOCK:
        cached = _PROBE_CACHE.get(key)
    if cached is not None:
        return cached
    text = ""
    try:
        proc = subprocess.run([str(exe), "similarity", "--help"], capture_output=True, text=True, timeout=5,
                              check=False)
        text = proc.stdout if proc.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        text = ""
    with _PROBE_LOCK:
        _PROBE_CACHE[key] = text
    return text


def _supports_similarity(exe: Path) -> bool:
    text = _help(exe)
    return "add_mips_batch" in text and "disassemble_batch" in text


def available() -> bool:
    """Whether a Rust `decomp-mcp-gateway similarity` worker is enabled and supported."""
    exe = _gateway_exe()
    return exe is not None and _supports_similarity(exe)


class _Worker:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[bytes] | None = None
        self._exe: Path | None = None
        self._epoch: int = 0
        self._pending_drops: deque[tuple[int, int]] = deque()

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._exe = None
        if proc is None:
            return
        try:
            if proc.stdin is not None and proc.poll() is None:
                proc.stdin.write(b'{"cmd":"shutdown"}\n')
                proc.stdin.flush()
                proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(timeout=1.0)
        except (OSError, subprocess.SubprocessError):
            try:
                proc.kill()
                proc.wait(timeout=1.0)
            except (OSError, subprocess.SubprocessError):
                pass
        if proc.stdout is not None:
            try:
                proc.stdout.close()
            except OSError:
                pass

    def _ensure_locked(self, exe: Path) -> bool:
        if self._proc is not None and self._proc.poll() is None and self._exe == exe:
            return True
        self._stop_locked()
        try:
            self._proc = subprocess.Popen(
                [str(exe), "similarity"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                bufsize=65536,
            )
            self._exe = exe
            self._epoch += 1
            return True
        except OSError:
            self._proc = None
            self._exe = None
            return False

    def _send_locked(self, payload: dict) -> dict | None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.stdout is None:
            return None
        try:
            raw = (json.dumps(payload, separators=(",", ":")) + "\n").encode("utf-8")
            proc.stdin.write(raw)
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                self._stop_locked()
                return None
            return json.loads(line)
        except (OSError, ValueError):
            self._stop_locked()
            return None

    def _drain_drops_locked(self) -> None:
        while self._pending_drops:
            epoch, index_id = self._pending_drops.popleft()
            if epoch == self._epoch and self._proc is not None and self._proc.poll() is None:
                self._send_locked({"cmd": "drop_index", "index": index_id})

    def queue_drop(self, epoch: int, index_id: int) -> None:
        # Lock-free append so weakref finalizers can never deadlock during GC.
        self._pending_drops.append((epoch, index_id))

    def request(self, payload: dict, *, require_epoch: int | None = None) -> tuple[dict | None, int]:
        exe = _gateway_exe()
        if exe is None or not _supports_similarity(exe):
            return None, self._epoch
        with self._lock:
            if not self._ensure_locked(exe):
                return None, self._epoch
            if require_epoch is not None and self._epoch != require_epoch:
                return None, self._epoch
            self._drain_drops_locked()
            reply = self._send_locked(payload)
            if reply is None and require_epoch is None:
                # One transparent restart retry for stateless commands.
                if self._ensure_locked(exe):
                    reply = self._send_locked(payload)
            if reply is not None and not reply.get("ok"):
                return None, self._epoch
            return reply, self._epoch

    def shutdown(self) -> None:
        with self._lock:
            self._stop_locked()


_WORKER = _Worker()
atexit.register(_WORKER.shutdown)


def create_index() -> tuple[int, int] | None:
    """Create a Rust-side shingle index, returning `(epoch, index_id)` or `None`."""
    reply, epoch = _WORKER.request({"cmd": "create_index"})
    if reply is None:
        return None
    return epoch, int(reply["index"])


def drop_index(epoch: int, index_id: int) -> None:
    _WORKER.queue_drop(epoch, index_id)


def add_batch(epoch: int, index_id: int, items: list[tuple[int, list[int]]]) -> bool:
    if not items:
        return True
    reply, _ = _WORKER.request(
        {"cmd": "add_batch", "index": index_id, "items": items},
        require_epoch=epoch,
    )
    return reply is not None


def add_mips_batch(epoch: int, index_id: int, big_endian: bool, items: list[tuple[int, str]]) -> bool:
    if not items:
        return True
    reply, _ = _WORKER.request(
        {"cmd": "add_mips_batch", "index": index_id, "big_endian": big_endian, "items": items},
        require_epoch=epoch,
    )
    return reply is not None


def estimate_batch(epoch: int, index_id: int, shapes: list[list[int]]) -> list[float] | None:
    if not shapes:
        return []
    reply, _ = _WORKER.request(
        {"cmd": "estimate_batch", "index": index_id, "shapes": shapes},
        require_epoch=epoch,
    )
    return reply["scores"] if reply is not None else None


def estimate_mips_batch(epoch: int, index_id: int, big_endian: bool, codes: list[str]) -> list[float] | None:
    if not codes:
        return []
    reply, _ = _WORKER.request(
        {"cmd": "estimate_mips_batch", "index": index_id, "big_endian": big_endian, "codes": codes},
        require_epoch=epoch,
    )
    return reply["scores"] if reply is not None else None


def query(
    epoch: int,
    index_id: int,
    shape: list[int],
    top: int,
    ratio: float,
    eligible: list[int] | None = None,
    with_scores: bool = False,
) -> list | None:
    payload: dict = {
        "cmd": "query",
        "index": index_id,
        "shape": shape,
        "top": top,
        "ratio": ratio,
        "with_scores": with_scores,
    }
    if eligible is not None:
        payload["eligible"] = eligible
    reply, _ = _WORKER.request(payload, require_epoch=epoch)
    if reply is None:
        return None
    return reply["hits"] if with_scores else reply["keys"]


def query_mips(
    epoch: int,
    index_id: int,
    code_hex: str,
    big_endian: bool,
    top: int,
    ratio: float,
    eligible: list[int] | None = None,
    with_scores: bool = False,
) -> list | None:
    payload: dict = {
        "cmd": "query_mips",
        "index": index_id,
        "code_hex": code_hex,
        "big_endian": big_endian,
        "top": top,
        "ratio": ratio,
        "with_scores": with_scores,
    }
    if eligible is not None:
        payload["eligible"] = eligible
    reply, _ = _WORKER.request(payload, require_epoch=epoch)
    if reply is None:
        return None
    return reply["hits"] if with_scores else reply["keys"]


def best(
    epoch: int,
    index_id: int,
    shape: list[int],
    candidates: int,
    ratio: float,
    eligible: list[int] | None = None,
) -> float | None:
    payload: dict = {
        "cmd": "best",
        "index": index_id,
        "shape": shape,
        "candidates": candidates,
        "ratio": ratio,
    }
    if eligible is not None:
        payload["eligible"] = eligible
    reply, _ = _WORKER.request(payload, require_epoch=epoch)
    return float(reply["score"]) if reply is not None else None


def best_mips(
    epoch: int,
    index_id: int,
    code_hex: str,
    big_endian: bool,
    candidates: int,
    ratio: float,
    eligible: list[int] | None = None,
) -> float | None:
    payload: dict = {
        "cmd": "best_mips",
        "index": index_id,
        "code_hex": code_hex,
        "big_endian": big_endian,
        "candidates": candidates,
        "ratio": ratio,
    }
    if eligible is not None:
        payload["eligible"] = eligible
    reply, _ = _WORKER.request(payload, require_epoch=epoch)
    return float(reply["score"]) if reply is not None else None


def rank(
    target: list[str],
    candidates: list[tuple[str, list[str]]],
    top: int,
    floor: float,
) -> list[tuple[str, float]] | None:
    reply, _ = _WORKER.request(
        {
            "cmd": "rank",
            "target": target,
            "candidates": candidates,
            "top": top,
            "floor": floor,
        }
    )
    if reply is None:
        return None
    return [(str(name), float(score)) for name, score in reply["ranked"]]


def disassemble_batch(items: list[dict]) -> list[list[dict]] | None:
    if not items:
        return []
    reply, _ = _WORKER.request({"cmd": "disassemble_batch", "items": items})
    return reply["results"] if reply is not None else None


def shutdown() -> None:
    _WORKER.shutdown()


def aligned_relocs(ops_a, ops_b, source, other) -> tuple[list[int], list[int]] | None:
    """`similar_matches._aligned_prints`'s pairing in the worker: the addresses of `source`'s relocations (a's
    (offset, kind, address)) and of `other`'s at the same place in aligned runs of three or more instructions.
    None when the worker can't answer (absent, or a gateway older than `aligned_relocs`)."""
    codes: dict = {}
    a = [codes.setdefault(op, len(codes)) for op in ops_a]  # difflib only compares, so any interning will do
    b = [codes.setdefault(op, len(codes)) for op in ops_b]
    reply, _ = _WORKER.request({"cmd": "aligned_relocs", "a": a, "b": b, "alphabet": len(codes),
                                "source": [list(r[:3]) for r in source], "other": [list(r[:3]) for r in other]})
    if reply is None:
        return None
    return reply["left"], reply["right"]


def donor_source(header_a: str, header_b: str, names: dict[str, str], a_name: str, source: str) -> str | None:
    """`twins._declared(header_a, header_b, names, a_name) + twins.apply(source, names)` in the worker, which
    keeps each header by digest so a trial sends only its C. None when the worker can't answer."""
    import hashlib

    exe = _gateway_exe()
    if exe is None or "donor_source" not in _help(exe):
        return None
    digests = {}
    for text in (header_a, header_b):
        digests[text] = hashlib.blake2b(text.encode("utf-8", "surrogatepass"), digest_size=16).hexdigest()
    payload = {"cmd": "donor_source", "header_a": digests[header_a], "header_b": digests[header_b],
               "names": list(names.items()), "a_name": a_name, "source": source}
    for _ in range(2):
        reply, _ = _WORKER.request(payload)
        if reply is not None:
            return reply["source"]
        for text, digest in digests.items():  # a new worker, or one that let the header go: send it again
            if _WORKER.request({"cmd": "put_header", "digest": digest, "text": text})[0] is None:
                return None
    return None
