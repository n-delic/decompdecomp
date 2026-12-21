"""Progress-folder renders in processes of their own.

Publishing a project's work to its progress folder (progress.py `_publish_changes`) renders the files from the
database: every function's C and the manifest (saves._render, saves._render_partial). On v-rally that is about half a
second of pure Python per publish, most of it encoding the manifest, and it ran on a thread of the app under its one
interpreter lock, so tool calls, the window and saves elsewhere waited for it. Every publish renders, partial ones
too (the manifest is always rebuilt).

Incremental renders (`full=False`, the hot path during matching) are handled directly in Rust by
`decomp-mcp-gateway render-saves` (read-only SQLite + zlib `text_payloads`/`header_blobs` decompression), producing
byte-for-byte identical `.c`, `.h`, and `decompdecomp.json` output without ever spawning a Python worker process.
`DECOMP_RUST_RENDER_WORKER=off` (`0`/`false`/`no`) opts out.

When a request is `full=True`, a fork project, or hits an edge case Rust declines (`{"ok": false, "fallback": true}`),
the render falls back to a lazily spawned `py-render-worker` Python subprocess (`render_worker_child.py`) that opens
the same databases read-only (`store.ATTACH_ONLY`) and shuts down automatically after `IDLE_SECONDS` of idleness so
normal matching keeps zero `py-render-worker` processes alive.

DECOMP_RENDER_WORKERS=0 turns them off; any other number is how many Python fallback workers may run (two by default).
"""
from __future__ import annotations

import hashlib
import itertools
import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path

from ..hostenv import NO_WINDOW
from . import frontend_reload, mcp_gateway, process_names

log = logging.getLogger("decompdecomp")
WORKERS = 2
LIMIT_SECONDS = 120.0  # a render that takes longer is done here instead (and the worker replaced)
START_SECONDS = 60.0
IDLE_SECONDS = 30.0  # shut down idle py-render-worker fallback processes to reclaim RSS
WORKER_SOURCE = Path(__file__).with_name("render_worker_child.py")
_DISABLED = ("0", "off", "false", "no")
_PROBE_CACHE: dict[tuple[str, int], bool] = {}
_PROBE_LOCK = threading.Lock()


class Unavailable(Exception):
    """No worker answered: render in this process instead."""


def count() -> int:
    raw = os.environ.get("DECOMP_RENDER_WORKERS", "").strip()
    if not raw:
        return WORKERS
    try:
        return max(0, int(raw))
    except ValueError:
        return WORKERS


def rust_enabled() -> bool:
    """Whether Rust incremental save rendering (`decomp-mcp-gateway render-saves`) is enabled."""
    return os.environ.get("DECOMP_RUST_RENDER_WORKER", "").strip().lower() not in _DISABLED


def _supports_render_saves(exe: Path) -> bool:
    try:
        key = (str(exe), exe.stat().st_mtime_ns)
    except OSError:
        return False
    with _PROBE_LOCK:
        cached = _PROBE_CACHE.get(key)
    if cached is not None:
        return cached
    ok = False
    try:
        proc = subprocess.run(
            [str(exe), "render-saves", "--help"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
            creationflags=NO_WINDOW,
        )
        ok = proc.returncode == 0 and "render_partial" in proc.stdout
    except (OSError, subprocess.SubprocessError):
        ok = False
    with _PROBE_LOCK:
        _PROBE_CACHE[key] = ok
    return ok


def _gateway_exe() -> Path | None:
    if not rust_enabled():
        return None
    exe = mcp_gateway.program()
    if exe is None or not _supports_render_saves(exe):
        return None
    return exe


class _RustWorker:
    """Persistent `decomp-mcp-gateway render-saves` process; one request at a time."""

    def __init__(self, db_path: str, internal: Path):
        self.db_path = db_path
        self.internal = Path(internal)
        self.process: subprocess.Popen | None = None
        self.exe: Path | None = None
        self.lock = threading.Lock()

    def _start_locked(self, exe: Path) -> subprocess.Popen:
        log_path = self.internal / "logs" / "render-saves-rust.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("ab") as errors:
            return subprocess.Popen(
                [str(exe), "render-saves", self.db_path],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=errors,
                bufsize=1 << 20,
                creationflags=NO_WINDOW,
            )

    def ask(self, request: dict) -> dict | None:
        exe = _gateway_exe()
        if exe is None:
            return None
        with self.lock:
            if self.process is None or self.process.poll() is not None or self.exe != exe:
                self._stop_locked()
                try:
                    self.process = self._start_locked(exe)
                    self.exe = exe
                except OSError:
                    return None
            process = self.process
            answer: list[bytes] = []
            try:
                process.stdin.write((json.dumps(request) + "\n").encode())
                process.stdin.flush()
            except OSError:
                self._stop_locked()
                return None
            reader = threading.Thread(
                target=lambda: answer.append(process.stdout.readline()),
                daemon=True,
                name="render-saves-rust-reply",
            )
            reader.start()
            reader.join(LIMIT_SECONDS)
            if not answer or not answer[0]:
                self._stop_locked()
                return None
            try:
                return json.loads(answer[0])
            except ValueError:
                self._stop_locked()
                return None

    def _stop_locked(self) -> None:
        process, self.process = self.process, None
        self.exe = None
        if process is not None and process.poll() is None:
            try:
                if process.stdin is not None:
                    process.stdin.write(b'{"cmd":"shutdown"}\n')
                    process.stdin.flush()
                    process.stdin.close()
                process.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait()

    def stop(self) -> None:
        with self.lock:
            self._stop_locked()


class _Worker:
    """One Python fallback render process; lazily spawned, one request at a time, reaped when idle."""

    def __init__(self, net, internal: Path, number: int):
        self.net, self.internal, self.number = net, Path(internal), number
        self.process: subprocess.Popen | None = None
        self.revision = None
        self.lock = threading.Lock()  # held for a whole request: one at a time
        self.last_used = 0.0
        self._idle_timer: threading.Timer | None = None

    def _start(self) -> subprocess.Popen:
        log_path = self.internal / "logs" / "render-worker.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("ab") as errors:
            process = subprocess.Popen(
                [process_names.python("render-worker"), str(WORKER_SOURCE), str(self.net.store.path), str(self.net.workspace)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, bufsize=1 << 20,
                creationflags=NO_WINDOW)
        ready: list[bytes] = []
        reader = threading.Thread(target=lambda: ready.append(process.stdout.readline()), daemon=True,
                                  name=f"render-worker-start-{self.number}")
        reader.start()
        reader.join(START_SECONDS)
        if not ready or ready[0].strip() != b"READY":
            process.kill()
            process.wait()
            raise Unavailable(f"the render worker didn't start ({ready[0][:200] if ready else 'no answer'!r})")
        return process

    def _cancel_idle_timer(self) -> None:
        timer, self._idle_timer = self._idle_timer, None
        if timer is not None:
            timer.cancel()

    def _arm_idle_timer(self) -> None:
        self._cancel_idle_timer()
        delay = IDLE_SECONDS
        if delay <= 0 or self.process is None or self.process.poll() is not None:
            return
        timer = threading.Timer(delay, self._reap_idle)
        timer.daemon = True
        timer.name = f"render-worker-idle-{self.number}"
        self._idle_timer = timer
        timer.start()

    def _reap_idle(self) -> None:
        if not self.lock.acquire(blocking=False):
            return
        try:
            if (
                self.process is not None
                and self.process.poll() is None
                and IDLE_SECONDS > 0
                and time.monotonic() - self.last_used >= IDLE_SECONDS
            ):
                self._stop()
        finally:
            self.lock.release()

    def ask(self, request: dict, source_revision) -> dict:
        with self.lock:
            self._cancel_idle_timer()
            # Read the revision after waiting: a queued save can outlive a source update.
            revision = source_revision()
            if self.process is None or self.process.poll() is not None or self.revision != revision:
                self._stop()
                try:
                    self.process = self._start()
                except OSError as error:
                    raise Unavailable(f"the render worker couldn't start: {error}") from None
                self.revision = revision
            process = self.process
            answer: list[bytes] = []
            try:
                process.stdin.write((json.dumps(request) + "\n").encode())
                process.stdin.flush()
            except OSError as error:
                self.process = None
                raise Unavailable(f"the render worker ended: {error}") from None
            reader = threading.Thread(target=lambda: answer.append(process.stdout.readline()), daemon=True,
                                      name=f"render-worker-reply-{self.number}")
            reader.start()
            reader.join(LIMIT_SECONDS)
            if not answer or not answer[0]:
                process.kill()  # (hung or ended: the next request starts another)
                self.process = None
                raise Unavailable("the render worker didn't answer in time" if not answer else "the render worker ended")
            self.last_used = time.monotonic()
            self._arm_idle_timer()
            return json.loads(answer[0])

    def _stop(self) -> None:
        self._cancel_idle_timer()
        process, self.process = self.process, None
        if process is not None and process.poll() is None:
            try:
                process.stdin.close()
                process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                process.kill()
                process.wait()

    def stop(self) -> None:
        with self.lock:
            self._stop()


class Renderers:
    """The app's side: render(...) in a worker, raising Unavailable when the app should render itself."""

    def __init__(self, net, internal: Path, workers: int):
        self.workers = [_Worker(net, internal, n) for n in range(workers)]
        self.rust_worker = _RustWorker(str(net.store.path), internal)
        self.ids = itertools.count(1)
        self.served = self.fallbacks = 0
        self.rust_served = self.rust_fallbacks = 0
        self.busy_seconds = 0.0
        self.watch_source = frontend_reload.enabled()
        self.update_generation = 0

    def reload_code(self) -> None:
        """New renders replace their worker once its current request has finished."""
        self.update_generation += 1

    def _source_revision(self) -> tuple[int, bytes | None]:
        digest = None
        if self.watch_source:
            try:
                digest = hashlib.sha256(WORKER_SOURCE.read_bytes()).digest()
            except OSError:  # an editor may briefly remove the file while replacing it
                raise Unavailable("the render worker source isn't available") from None
        return self.update_generation, digest

    def _pick(self) -> _Worker:
        # The first idle one, else the first (its lock queues the request).
        for worker in self.workers:
            if not worker.lock.locked():
                return worker
        return self.workers[0]

    def render(self, slug: str, folder: Path, *, full: bool, names=(), headers: bool = False, readme_key=None):
        """(files, counts) as saves._render / _render_partial return them (write_readme=False)."""
        from ..network import NetworkError
        req_id = next(self.ids)
        names_list = list(names)
        began = time.monotonic()

        # The Rust render lists every match with its C and no `build` (render_saves.rs): in a full repository, whose
        # save keeps no copy of a match the build holds (build_copies.py), each of its saves dropped every such mark.
        # Every progress commit then saw ~2,000 matches' C missing and wrote it back under the project's lock, and the
        # next save removed it again. Those saves render in Python until the Rust one lists build copies (ROADMAP.md).
        from . import build_copies
        if not full and rust_enabled() and build_copies.root_of(folder) is None:
            rust_req = {
                "cmd": "render_partial",
                "id": req_id,
                "slug": slug,
                "folder": str(folder),
                "names": names_list,
                "headers": bool(headers),
            }
            rust_reply = self.rust_worker.ask(rust_req)
            if rust_reply is not None and rust_reply.get("ok"):
                self.served += 1
                self.rust_served += 1
                self.busy_seconds += time.monotonic() - began
                return rust_reply["files"], rust_reply["counts"]
            if rust_reply is not None:
                self.rust_fallbacks += 1

        request = {"id": req_id, "slug": slug, "folder": str(folder), "full": full, "names": names_list,
                   "headers": headers, "readme_key": list(readme_key) if readme_key is not None else None}
        try:
            reply = self._pick().ask(request, self._source_revision)
        except Unavailable:
            self.fallbacks += 1
            raise
        if not reply.get("ok"):
            kind, message = reply.get("type", ""), reply.get("message", "")
            if kind == "NetworkError":
                raise NetworkError(message)
            if kind == "OSError":
                raise OSError(message)
            if kind == "UnicodeError":
                raise UnicodeError(message)
            if kind == "JSONDecodeError":
                raise json.JSONDecodeError(message, "", 0)
            self.fallbacks += 1
            raise Unavailable(f"{kind}: {message}")  # (anything else: the app's own render reports it)
        self.served += 1
        self.busy_seconds += time.monotonic() - began
        return reply["files"], reply["counts"]

    def stop(self) -> None:
        self.rust_worker.stop()
        for worker in self.workers:
            worker.stop()


def start(net, internal: Path) -> Renderers | None:
    workers = count()
    return Renderers(net, internal, workers) if workers else None
