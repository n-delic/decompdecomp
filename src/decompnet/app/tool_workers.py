"""Build agents' function briefs in worker processes beside the app.

The app is one Python process: every helper's tool call, Autopilot's bookkeeping, the page's polls and the background
jobs share one interpreter lock. In a busy home it ran at about 180% of one core with tool calls queueing behind each
other ("app is busy"), and a get_function brief, 1-3 s of pure Python on a big function (cross-references, struct
layouts, lifetime hints, the game-wide caches behind them), was the largest single tool cost.

A brief only reads the project, so it can be built anywhere the project's database is: each worker opens the same
home (like autopilot_worker.py's children) and runs the ordinary `get_function`. Everything that belongs to a helper's
session stays in the app: the tool's checks, budgets, claims, what it showed last, and the text around the brief
(agent_tokens). What the brief reads from the app's memory travels with the request: the helper (Agent's fields) and its last diff.

A worker keeps the game-wide caches warm per project and drops them when the project's layout or names change (a split,
a join, a rename in the app), as the app's own editing does. Saved folders stay the app's: a worker reads the database
as it is (Progress.view) and never syncs. Anything a worker can't do (it isn't running yet, it died, it took too long,
the project is in a room the app links) is built in the app as before: the brief's text never depends on where it ran.

Messages are JSON lines, one request in flight per worker. App -> worker: {kind: "brief", function, slug, agent,
last_diff}. Worker -> app: {ok: true, text} or {ok: false, error, network}. DECOMP_TOOL_WORKERS=N sets how many workers
run (0: none, the app builds every brief itself).
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

from ..hostenv import NO_WINDOW, stop_process_tree
from . import process_names

log = logging.getLogger("decompdecomp")

REQUEST_SECONDS = 120.0  # a brief that takes longer is built in the app, and its worker replaced
WAIT_SECONDS = 2.0  # how long a request waits for a free worker before the app builds it itself
START_SECONDS = 60.0  # how long a new worker may take to say it is ready


class Unavailable(Exception):
    """No worker could answer: the caller builds it in the app."""


def size() -> int:
    """How many workers: DECOMP_TOOL_WORKERS, else a quarter of the processors (at least 2, at most 6)."""
    value = os.environ.get("DECOMP_TOOL_WORKERS", "").strip()
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            pass
    return max(2, min(6, (os.cpu_count() or 4) // 4))


class Worker:
    def __init__(self, process):
        self.process = process
        self.slug = None  # the project it last served: its caches are warm for that one

    def alive(self) -> bool:
        return self.process.poll() is None

    def ask(self, request: dict, timeout: float) -> dict:
        reply = {}

        def read():
            line = self.process.stdout.readline()
            if line:
                reply.update(json.loads(line))

        self.process.stdin.write((json.dumps(request, default=str) + "\n").encode())
        self.process.stdin.flush()
        reader = threading.Thread(target=read, daemon=True, name="tool-worker-reply")
        reader.start()
        reader.join(timeout)
        if reader.is_alive() or not reply:
            raise Unavailable("no reply")
        return reply

    def close(self) -> None:
        try:
            self.process.stdin.close()
        except OSError:
            pass
        stop_process_tree(self.process)


class Pool:
    """Up to `count` workers, started in the background. `spawn(net)` starts one (tests give their own)."""

    def __init__(self, net, count: int | None = None, spawn=None):
        self.net = net
        self.count = size() if count is None else count
        self._spawn = spawn or _spawn
        self.lock = threading.Condition()
        self.idle: list[Worker] = []
        self.starting = 0
        self.closed = False
        self.answered = self.fell_back = 0
        for _ in range(self.count):
            self._start()

    def _start(self) -> None:
        with self.lock:
            if self.closed:
                return
            self.starting += 1

        def start():
            worker = None
            try:
                worker = Worker(self._spawn(self.net))
                ready = worker.ask({"kind": "ready"}, START_SECONDS)
                if not ready.get("ok"):
                    raise Unavailable("not ready")
            except Exception:  # noqa: BLE001 - a worker that can't start leaves the work to the app
                log.warning("A tool worker could not start", exc_info=True)
                if worker is not None:
                    worker.close()
                worker = None
            with self.lock:
                self.starting -= 1
                if worker is not None and not self.closed:
                    self.idle.append(worker)
                    self.lock.notify_all()
                elif worker is not None:
                    worker.close()

        threading.Thread(target=start, daemon=True, name="tool-worker-start").start()

    def _take(self, slug: str) -> Worker:
        deadline = time.monotonic() + WAIT_SECONDS
        with self.lock:
            while not self.idle:
                left = deadline - time.monotonic()
                if self.closed or left <= 0 or (not self.starting and not self.idle and self.count == 0):
                    raise Unavailable("no free worker")
                self.lock.wait(left)
            # the worker that last served this project has its caches warm
            worker = next((w for w in self.idle if w.slug == slug), None) or self.idle[0]
            self.idle.remove(worker)
            return worker

    def _give_back(self, worker: Worker) -> None:
        with self.lock:
            if self.closed:
                worker.close()
                return
            self.idle.append(worker)
            self.lock.notify_all()

    def call(self, request: dict) -> dict:
        worker = self._take(request.get("slug", ""))
        try:
            reply = worker.ask(request, REQUEST_SECONDS)
        except (Unavailable, OSError, ValueError):
            worker.close()
            self._start()  # (its replacement)
            raise Unavailable("the worker did not answer") from None
        worker.slug = request.get("slug")
        self._give_back(worker)
        return reply

    def close(self) -> None:
        with self.lock:
            self.closed = True
            workers, self.idle = self.idle, []
            self.lock.notify_all()
        for worker in workers:
            worker.close()

    def status(self) -> dict:
        with self.lock:
            return {"workers": self.count, "idle": len(self.idle), "starting": self.starting,
                    "answered": self.answered, "built_in_app": self.fell_back}


def brief(net, function: str, slug: str, agent) -> str:
    """`net.get_function(function, slug, agent)`, built by a worker when one is free."""
    pool = getattr(net, "tool_workers", None)
    if pool is None or slug in getattr(net, "links", {}):
        return net.get_function(function, slug, agent)
    fn = net._function(function, slug)
    kept = net._last_diffs.get((agent.id, fn["id"])) if agent is not None else None
    request = {"kind": "brief", "function": function, "slug": slug, "last_diff": kept,
               "agent": None if agent is None else [agent.id, agent.name, agent.owner, agent.trusted]}
    try:
        reply = pool.call(request)
    except Unavailable:
        reply = None
    if reply is not None and reply.get("ok"):
        pool.answered += 1
        return reply["text"]
    if reply is not None and reply.get("network"):  # the same refusal the app would give (a removed function, say)
        from ..network import NetworkError
        raise NetworkError(reply["error"])
    pool.fell_back += 1
    return net.get_function(function, slug, agent)


def _spawn(net):
    db = str(net.store.path)
    home = str(net.workspace)
    log_path = Path(home) / ".decomp" / "logs" / "tool-worker.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    command = [process_names.python("tools", ""), "-m", "decompnet.app.tool_workers", "--child", db, home]
    with log_path.open("ab") as errors:
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, bufsize=0,
                                env=dict(os.environ), creationflags=NO_WINDOW, start_new_session=os.name != "nt")


# -- the worker's side --------------------------------------------------------------------------------------------

PROJECT_CACHES = ("_roms", "_syms", "_sym_override", "_xrefs", "_asm_names", "_ops", "_warmed", "_cmaps")


def _rows(value):
    """A diff's rows as the app keeps them (tuples), back from JSON's lists."""
    return [tuple(row) if isinstance(row, list) else row for row in value]


class Engine:
    """The worker's engine: the app's, reading the database as it is, its game-wide caches dropped when a project's
    layout or names change."""

    def __init__(self, net):
        self.net = net
        self.seen = {}

    def _fresh(self, slug: str) -> None:
        net = self.net
        proj = net.project_row(slug, sync=False)
        store = net.project_store(proj["id"])
        now = (net._layout_key(proj), store.read_version("scope_symbols"), store.read_version("naming"), proj["config"])
        if self.seen.get(proj["id"]) == now:
            return
        if proj["id"] in self.seen:  # (what editing.py drops in the app after a split, a join or a rename)
            for cache in PROJECT_CACHES:
                getattr(net, cache, {}).pop(proj["id"], None)
            net._headers = {key: value for key, value in getattr(net, "_headers", {}).items() if key[0] != proj["id"]}
            try:
                net.twins.forget(proj)
            except Exception:  # noqa: BLE001 - a twin cache that can't be dropped is rebuilt by its own key
                pass
        self.seen[proj["id"]] = now

    def answer(self, request: dict) -> dict:
        from ..network import NetworkError
        if request.get("kind") == "ready":
            return {"ok": True}
        if request.get("kind") != "brief":
            return {"ok": False, "error": "unknown request"}
        net = self.net
        try:
            with net.progress.view():
                slug = request["slug"]
                self._fresh(slug)
                from ..network import Agent
                agent = Agent(*request["agent"]) if request.get("agent") is not None else None
                if agent is not None:
                    fn = net._function(request["function"], slug)
                    key = (agent.id, fn["id"])
                    if request.get("last_diff"):
                        rows, legend = request["last_diff"]
                        net._last_diffs[key] = (_rows(rows), legend)
                    else:
                        net._last_diffs.pop(key, None)
                return {"ok": True, "text": net.get_function(request["function"], slug, agent)}
        except NetworkError as error:
            return {"ok": False, "network": True, "error": str(error)}
        except Exception as error:  # noqa: BLE001 - said to the app, which builds it itself
            log.exception("A brief failed in its worker")
            return {"ok": False, "error": f"{type(error).__name__}: {error}"}


def child(db_path: str, home: str) -> None:
    from . import build_info
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s [%(name)s pid=%(process)d %(threadName)s] %(message)s")
    log.info("Tool worker starting: %s", build_info.label())
    from .. import thread_cpu
    thread_cpu.start_worker("tools")
    from .engine import RomNetwork
    from .permuter_worker import follow_symbol_edits
    net = RomNetwork(db_path, Path(home))
    net.tool_child = True
    follow_symbol_edits(net)
    engine = Engine(net)
    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        sys.stdout.write(json.dumps(engine.answer(request), default=str) + "\n")
        sys.stdout.flush()


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--child"]:
        child(args[1], args[2])
        sys.stdout.flush()
        os._exit(0)
