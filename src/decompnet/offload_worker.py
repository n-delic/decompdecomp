"""The Deep Permuter's offload worker: deep searches of single functions, asked for over HTTP.

    DECOMP_OFFLOAD_TOKEN=... decomp offload-worker [--port 8080] [--data DIR]

The app (app/cloud_offload.py) sends a share of its Deep Permuter queue here, so the CPU cost runs on a rented machine. It
is a plain HTTP server in a container (packaging/offload/), so any provider that runs containers can host it: Google
Cloud Run, Cloudflare Containers, Fly.io, AWS, a VPS, or a spare computer. docs/PERMUTER_OFFLOAD.md says how.

Each search runs on a scratch project built from the project's verification pack (hosted_pack.py), with the app's own
deep search (deep_permuter.run), so the worker needs no copy of the game: the pack holds what the judge needs. The
worker's answer is only a proposal: the app judges the returned C again with its own judge before it counts.

Requests (every one needs `Authorization: Bearer <token>`):
- GET  /health                 -> {"app": "decompdecomp-offload", "version", "toolchains": [...]}
- HEAD /v1/packs/<sha256>      -> 200 when this instance has the pack, 404 when not
- PUT  /v1/packs/<sha256>      body: the pack; refused when the body's SHA-256 is not <sha256>
- POST /v1/search-with-pack: one line of the search's JSON, then the pack's bytes (X-Search-Length: that line's
  length with its newline), for an instance that answered 409
- POST /v1/search  {"pack": sha256, "function": name, "source": C, "score": int, "minutes": int, "variants": int,
                                  "options": {all_repairs, compiler_profiles, threads_per_function, ...}}
       -> {"function", "matched", "starting_score", "best_score", "source" (only when better), "tested", "reason"}
          409 {"error": "pack missing"} when this instance lacks the pack: serverless instances come and go, so the
          app uploads it again and repeats the request.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import sys
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

log = logging.getLogger("decompdecomp")

APP = "decompdecomp-offload"
MAX_PACK_BYTES = 2 * 1024 * 1024 * 1024  # a large PS2 game's pack is a few hundred MB
MAX_REQUEST_BYTES = 32 * 1024 * 1024  # a search brings the previous chunk's history
MAX_MINUTES = 60  # Cloud Run and most serverless hosts end a request after an hour
SHA = re.compile(r"[0-9a-f]{64}")


class Worker:
    """The packs this instance holds and the searches it runs on them."""

    def __init__(self, data: Path, token: str):
        if len(token) < 16:
            raise ValueError("Set DECOMP_OFFLOAD_TOKEN to a secret of at least 16 characters: "
                             "anyone who can reach the worker could otherwise spend your money")
        self.data, self.token = Path(data), token
        self.packs = self.data / "packs"
        self.cache = self.data / "scratch"
        self.packs.mkdir(parents=True, exist_ok=True)
        self._nets: dict[str, tuple] = {}
        self._lock = threading.Lock()

    def authorized(self, header: str | None) -> bool:
        given = (header or "").removeprefix("Bearer ").strip()
        return hmac.compare_digest(given.encode(), self.token.encode())

    def pack_path(self, sha: str) -> Path:
        if not SHA.fullmatch(sha):
            raise ValueError("a pack is named by its SHA-256, 64 lowercase hex digits")
        return self.packs / f"{sha}.sqlite3"

    def store_pack(self, sha: str, stream, length: int) -> None:
        path = self.pack_path(sha)
        if length > MAX_PACK_BYTES:
            raise ValueError("the pack is larger than this worker accepts")
        part = path.with_name(f"{path.name}.{threading.get_ident()}.part")
        digest = hashlib.sha256()
        left = length
        with open(part, "wb") as out:
            while left:
                block = stream.read(min(left, 1 << 20))
                if not block:
                    break
                digest.update(block)
                out.write(block)
                left -= len(block)
        if left or digest.hexdigest() != sha:
            part.unlink(missing_ok=True)
            raise ValueError("the pack arrived incomplete or its SHA-256 differs from its name")
        part.replace(path)

    def net(self, sha: str):
        """The scratch project built from a pack, built once per pack."""
        path = self.pack_path(sha)
        if not path.is_file():
            return None
        with self._lock:
            if sha not in self._nets:
                from .hosted_pack import scratch
                self._nets[sha] = scratch(path, self.cache)
            return self._nets[sha]

    def search(self, request: dict, cancel: threading.Event | None = None) -> tuple[int, dict]:
        sha = str(request.get("pack") or "")
        opened = self.net(sha)
        if opened is None:
            return 409, {"error": "pack missing"}
        net, slug = opened
        name = str(request.get("function") or "")
        source = request.get("source")
        score = request.get("score")
        minutes = min(int(request.get("minutes") or 10), MAX_MINUTES)
        variants = int(request.get("variants") or 500)
        if not name or not isinstance(source, str) or not source.strip() or not isinstance(score, int):
            return 400, {"error": "a search needs function, source (the saved C) and score (its saved score)"}
        fn = net._function(name, slug)
        # The scratch project starts with every function open and unscored: give this one the app's saved attempt,
        # which the search judges again before it starts from it.
        # The pack carries what the judge needs, not the disassembly the search reads (its advice and repairs run
        # text checks on it: without it every search failed at once), so the app sends that too.
        asm = request.get("asm") if isinstance(request.get("asm"), str) else None
        with net.project_store(fn["project_id"]).tx() as db:
            db.execute("UPDATE functions SET status='open', best_source=?, best_score=?, asm=COALESCE(?, asm) WHERE id=?",
                       (source, score, asm, fn["id"]))
        from .app import deep_cache, deep_permuter
        cache = deep_cache.for_store(net.project_store(fn["project_id"]))
        resumed = load_history(cache, fn["id"], request.get("history"))
        started = time.monotonic()
        search_log = _Log(minutes, cancel)
        try:
            result = deep_permuter.run(net, slug, name, minutes, variants, search_log, **search_options(request.get("options")))
        except RuntimeError:
            if search_log.cancel_event.is_set():
                return 499, {"error": "the caller went away"}
            raise
        current = net._function(name, slug)
        best = current["best_score"]
        reply = {"function": name, "starting_score": score, "best_score": best,
                 "matched": bool(result.get("matched")) if isinstance(result, dict) else False,
                 "tested": int(result.get("tested") or 0) if isinstance(result, dict) else 0,
                 "reason": str(result.get("reason") or "") if isinstance(result, dict) else "",
                 "seconds": round(time.monotonic() - started, 1), "resumed": resumed}
        if isinstance(result, dict) and result.get("reason") == TIME_LIMIT and not reply["matched"]:
            # Cut off by this request's time, not finished: what it compiled goes back, so the next chunk (on any
            # instance) answers those from the cache and goes on where this one stopped.
            reply["history"] = save_history(cache, fn["id"])
        if best is not None and best < score and current["best_source"]:
            reply["source"] = current["best_source"]
        return 200, reply


TIME_LIMIT = "Time limit reached"  # deep_permuter's reason for a search its time ended
MAX_HISTORY_BYTES = 24 * 1024 * 1024  # under Cloud Run's 32 MiB response limit


def save_history(cache, fid: int) -> str | None:
    """The function's compiled candidates (the deep search's cache rows), compressed for the next chunk; None
    when too large to send, and the next chunk then compiles them again (slower, never wrong)."""
    cache.flush()
    rows = cache.misses(fid)
    missing = [signature for signature, _, feedback in rows if feedback is None]
    texts = cache.get(fid, missing) if missing else {}
    rows = [[signature, outcome, feedback if feedback is not None else (texts.get(signature) or (None, None))[1]]
            for signature, outcome, feedback in rows]
    data = base64.b64encode(zlib.compress(json.dumps(rows).encode(), 6)).decode()
    return data if len(data) <= MAX_HISTORY_BYTES else None


def load_history(cache, fid: int, data) -> int:
    """Put a previous chunk's rows into this instance's cache; how many."""
    if not isinstance(data, str) or not data:
        return 0
    rows = json.loads(zlib.decompress(base64.b64decode(data)))
    cache.put([(fid, signature, outcome, "", feedback) for signature, outcome, feedback in rows])
    return len(rows)


OPTIONS = {"all_repairs": bool, "rank_candidates": bool, "maximum_throughput": bool,
           "compiler_profiles": (1, 16), "threads_per_function": (1, 256), "compile_slots": (0, 256)}


def search_options(given) -> dict:
    """The Deep Permuter's own options for one search (the app sends the ones set in its Deep Permuter card), each
    checked here: a worker runs on someone's bill, so an unknown or out-of-range one is dropped, never passed on.
    The request's minutes still bound every search, all-repairs ones too (_Log.maximum_seconds)."""
    chosen = {}
    for key, kind in OPTIONS.items():
        value = (given or {}).get(key) if isinstance(given, dict) else None
        if kind is bool:
            if isinstance(value, bool):
                chosen[key] = value
        elif isinstance(value, int) and not isinstance(value, bool) and kind[0] <= value <= kind[1]:
            chosen[key] = value
    return chosen


class _Log:
    """What deep_permuter.run needs of a job log, writing to this process's own log."""

    def __init__(self, minutes: int, cancel: threading.Event | None = None):
        self.cancel_event = cancel or threading.Event()
        self.maximum_seconds = minutes * 60

    def __call__(self, line):
        log.info("%s", line)

    def progress(self, value):
        pass

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise RuntimeError("Cancelled")


HUNG_GRACE = 15 * 60  # past a search's own time limit: judging and handing back its history never take this long


class Idle:
    """When the worker last had something to do: a worker on a rented machine (a spot VM) exits once it has been
    idle this long, and the machine's start script then powers it off, so a run's end stops the bill.

    A search that outlives its time limit by HUNG_GRACE is hung, not working: one froze a worker mid-run with three
    searches open, and since they never ended it never counted as idle and its VM billed for eleven hours."""

    def __init__(self):
        self.lock = threading.Lock()
        self.searches: dict[int, float] = {}  # each running search's latest expected end
        self.last = time.monotonic()

    @property
    def searching(self) -> int:
        return len(self.searches)

    def touch(self) -> None:
        with self.lock:
            self.last = time.monotonic()

    def begin(self, seconds: float = 3600) -> int:
        with self.lock:
            self.last = time.monotonic()
            key = id(object()) ^ int(self.last * 1e6)
            self.searches[key] = self.last + seconds + HUNG_GRACE
            return key

    def end(self, key: int | None = None) -> None:
        with self.lock:
            if key in self.searches:
                del self.searches[key]
            elif key is None and self.searches:
                self.searches.pop(next(iter(self.searches)))
            self.last = time.monotonic()

    def hung(self) -> bool:
        with self.lock:
            now = time.monotonic()
            return any(now > due for due in self.searches.values())

    def idle_for(self) -> float:
        with self.lock:
            return 0.0 if self.searches else time.monotonic() - self.last


HEARTBEAT = Path("/tmp/offload-heartbeat")  # the spot VM's start script reads its age from outside this process


def stop_when_idle(server, idle: Idle, minutes: float, every: float = 10.0, exit=os._exit, heartbeat: Path | None = None) -> None:
    while True:
        time.sleep(every)
        if heartbeat is not None:
            try:
                heartbeat.touch()
            except OSError:
                pass  # (a full scratch folder must not end the watchdog)
        if idle.hung():
            # Its threads never return, so a clean shutdown would wait on them forever: leave now, and the start
            # script powers the machine off.
            log.error("A search ran %s minutes past its time limit: the worker is stuck, stopping", HUNG_GRACE // 60)
            import faulthandler
            import sys
            faulthandler.dump_traceback(file=sys.stderr, all_threads=True)  # where it hung, for the VM's log
            exit(3)
            return
        if idle.idle_for() >= minutes * 60:
            log.info("Idle for %s minutes: stopping", minutes)
            server.shutdown()
            return


def watch_caller(connection, cancel: threading.Event, done: threading.Event, every: float = 1.0) -> None:
    """Set `cancel` once the caller closes its connection: a stopped run closes them, and the search should stop
    with it instead of running (and billing) to its time limit."""
    import select
    import socket
    while not done.wait(every):
        try:
            readable, _, _ = select.select([connection], [], [], 0)
            if readable and connection.recv(1, socket.MSG_PEEK) == b"":
                cancel.set()
                return
        except (OSError, ValueError):
            cancel.set()
            return


def handler(worker: Worker, idle: Idle | None = None):
    idle = idle or Idle()

    class Handler(BaseHTTPRequestHandler):
        server_version = APP

        def parse_request(self):
            idle.touch()
            return super().parse_request()

        def log_message(self, fmt, *args):  # the access log, without query strings or headers
            log.info("%s %s", self.command, self.path.split("?")[0])

        def _reply(self, status: int, body: dict | None = None):
            data = json.dumps(body).encode() if body is not None else b""
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)

        def _guard(self) -> bool:
            if not worker.authorized(self.headers.get("Authorization")):
                self._reply(401, {"error": "a valid token is needed (Authorization: Bearer ...)"})
                return False
            return True

        def _sha(self) -> str | None:
            match = re.fullmatch(r"/v1/packs/([0-9a-f]{64})", self.path)
            if not match:
                self._reply(404, {"error": "no such address"})
                return None
            return match.group(1)

        def do_GET(self):
            if not self._guard():
                return
            if self.path != "/health":
                return self._reply(404, {"error": "no such address"})
            from . import __version__, toolchains
            from .hosted_judge import _installed
            installed = sorted(t for t in toolchains.registry() if _installed(toolchains, t))
            self._reply(200, {"app": APP, "version": __version__, "toolchains": installed})

        def do_HEAD(self):
            if not self._guard() or (sha := self._sha()) is None:
                return
            self._reply(200 if worker.pack_path(sha).is_file() else 404)

        def do_PUT(self):
            if not self._guard() or (sha := self._sha()) is None:
                return
            try:
                worker.store_pack(sha, self.rfile, int(self.headers.get("Content-Length") or 0))
            except ValueError as error:
                return self._reply(400, {"error": str(error)})
            self._reply(200, {"stored": sha})

        def _search(self, request: dict):
            cancel, done = threading.Event(), threading.Event()
            threading.Thread(target=watch_caller, args=(self.connection, cancel, done), daemon=True).start()
            minutes = min(int(request.get("minutes") or 10), MAX_MINUTES) if str(request.get("minutes") or "").isdigit() else MAX_MINUTES
            key = idle.begin(minutes * 60)
            try:
                return worker.search(request, cancel)
            finally:
                idle.end(key)
                done.set()

        def do_POST(self):
            if not self._guard():
                return
            length = int(self.headers.get("Content-Length") or 0)
            if self.path == "/v1/search-with-pack":
                # A serverless host sends each request to any instance, so an upload and the search after it can land
                # on different ones: this request brings the pack, one line of JSON (the search), then its bytes.
                try:
                    line = self.rfile.readline(MAX_REQUEST_BYTES)
                    if len(line) != int(self.headers.get("X-Search-Length") or -1):
                        raise ValueError("X-Search-Length must be the length of the search's line, newline included")
                    request = json.loads(line)
                    worker.store_pack(str(request.get("pack") or ""), self.rfile, length - len(line))
                    status, body = self._search(request)
                except (ValueError, TypeError) as error:
                    status, body = 400, {"error": str(error)}
                except Exception as error:
                    log.exception("search failed")
                    status, body = 500, {"error": f"{type(error).__name__}: {error}"}
                return self._reply(status, body)
            if self.path != "/v1/search":
                return self._reply(404, {"error": "no such address"})
            if length > MAX_REQUEST_BYTES:
                return self._reply(413, {"error": "the request is too large"})
            try:
                request = json.loads(self.rfile.read(length) or b"{}")
            except ValueError as error:
                return self._reply(400, {"error": str(error)})
            try:
                status, body = self._search(request)
            except Exception as error:  # this search only; the worker keeps serving
                log.exception("search failed")
                status, body = 500, {"error": f"{type(error).__name__}: {error}"}
            self._reply(status, body)

    return Handler


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="decomp offload-worker")
    ap.add_argument("--port", type=int, default=int(os.environ.get("PORT") or 8080),
                    help="the port to listen on (default: $PORT, which Cloud Run and others set, else 8080)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--data", default=os.environ.get("DECOMP_OFFLOAD_DATA") or "/tmp/decomp-offload",
                    help="where packs and scratch projects go")
    ap.add_argument("--idle-minutes", type=float, default=float(os.environ.get("DECOMP_OFFLOAD_IDLE_MINUTES") or 0),
                    help="exit after this many minutes with no request and no search running (a spot VM's start "
                         "script then powers the machine off); default $DECOMP_OFFLOAD_IDLE_MINUTES, 0: never")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(message)s")
    worker = Worker(Path(args.data), os.environ.get("DECOMP_OFFLOAD_TOKEN", ""))
    idle = Idle()
    import faulthandler
    import signal
    faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)  # `docker kill -s USR1 offload`
    server = ThreadingHTTPServer((args.host, args.port), handler(worker, idle))
    log.info("decompdecomp offload worker on port %d", args.port)
    if args.idle_minutes > 0:
        threading.Thread(target=stop_when_idle, args=(server, idle, args.idle_minutes),
                         kwargs={"heartbeat": HEARTBEAT}, daemon=True).start()
    server.serve_forever()
    server.server_close()
    return 0
