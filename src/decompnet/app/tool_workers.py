"""Run agents' heaviest tool calls in worker processes beside the app: function briefs and compile_and_diff.

The app is one Python process: every helper's tool call, Autopilot's bookkeeping, the page's polls and the background
jobs share one interpreter lock. In a busy home it ran at about 180% of one core with tool calls queueing behind each
other ("app is busy"). A get_function brief was 1-3 s of pure Python on a big function (cross-references, struct
layouts, lifetime hints, the game-wide caches behind them). A compile_and_diff spent about as much after its compile:
recording it, reading the result (allocation and stack evidence, search evidence, the rendered diff) and holding the
project's progress lock for its record, which helpers' releases then queued behind (a 14 s mean wait on the busiest
game).

Each worker opens the same home (like autopilot_worker.py's children) and runs the ordinary `get_function` and
`compile_and_diff` (tools._compile_one: the attempt and what the helper is told about it). What belongs to a helper's
session stays in the app: the tool's checks, budgets, claims and handshakes (tools._dispatch). What the work reads
from the app's memory travels with the request, and what it leaves there comes back with the reply, pickled, since
both sides are this code: the helper (Agent's fields), every memory kept per helper and function (AGENT_KEYED,
FUNCTION_KEYED: its last diff, the outcome of its last compile, baseline evidence, search evidence...) and a compile's
repair captures (repair_feedback's matches). A focused helper's compile stays in the app, whose focus state is per
helper. A match or an improvement a compile records is sent back as its own message, and the app does what follows it
(twins, cascades, the library), as for Autopilot's workers.

Saved folders stay the app's: a worker's engine is passive (Progress.passive, as the deep lanes' engines are) and its
writes are marked for the app's next sync. A worker keeps the game-wide caches warm per project and drops them when
the project's layout, names or settings change, as the app's own editing does. Work a worker can't do is done in the
app as before: no worker is running yet or free, it died or took too long, the project is in a room the app links, or
(for a compile) the project isn't a ROM project, whose build tree and build lock are the app's (forkengine.py).

A worker answers several requests at once, each on a thread of its own (a compile mostly waits for its compiler), and
takes compile slots from the app's broker (compiler.attach_slot_broker), as Autopilot's workers do. It scores with the
Python judge: the native judge's server is the app's, and every worker starting one would multiply the compilers.

Messages are JSON lines. App -> worker: {id, kind: "brief" | "compile_tool" | "compile", ...}. Worker -> app: {id, ok,
text, ...} or {id, ok: false, error, network}, and {kind: "match" | "improvement" | "effects", ...} with no id.
DECOMP_TOOL_WORKERS=N sets how many workers run (0: none, the app does all of it itself).
"""
from __future__ import annotations

import base64
import io
import itertools
import json
import logging
import os
import pickle
import queue
import subprocess
import sys
import threading
import time
from contextlib import nullcontext
from contextvars import ContextVar
from pathlib import Path

from ..hostenv import NO_WINDOW, stop_process_tree
from . import process_names

log = logging.getLogger("decompdecomp")

BRIEF_SECONDS = 120.0  # a brief that takes longer is built in the app, and its worker replaced
COMPILE_SECONDS = 900.0  # a compile waits for compile slots in a busy app; past this its worker is replaced
WAIT_SECONDS = 2.0  # how long a request waits for room in a worker before the app does it itself
START_SECONDS = 60.0  # how long a new worker may take to say it is ready
PER_WORKER = 8  # requests one worker runs at once
_HERE: ContextVar[bool] = ContextVar("tool_work_here", default=False)  # work that fell back stays in the app


class Unavailable(Exception):
    """No worker could answer: the caller does the work in the app."""


def size() -> int:
    """How many workers: DECOMP_TOOL_WORKERS, else a quarter of the processors (at least 2, at most 6)."""
    value = os.environ.get("DECOMP_TOOL_WORKERS", "").strip()
    if value:
        try:
            return max(0, int(value))
        except ValueError:
            pass
    return max(2, min(6, (os.cpu_count() or 4) // 4))


def pack(value) -> str:
    return base64.b64encode(pickle.dumps(value)).decode()


def unpack(text):
    return pickle.loads(base64.b64decode(text)) if text else None


class Worker:
    """One child process and the requests in flight in it, answered by id."""

    def __init__(self, process, on_message=None):
        self.process = process
        self.slug = None  # the project it last served: its caches are warm for that one
        self.waiting: dict[int, tuple[threading.Event, dict]] = {}
        self.lock = threading.Lock()
        self.dead = False
        self.on_message = on_message
        threading.Thread(target=self._read, daemon=True, name="tool-worker-replies").start()

    def _read(self):
        stream = self.process.stdout
        if isinstance(stream, io.RawIOBase):  # a pipe opened unbuffered: readline would read it a byte at a time
            stream = io.BufferedReader(stream, 1 << 16)
        try:
            for line in stream:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                if "id" not in message:
                    if self.on_message is not None:
                        self.on_message(message)
                    continue
                with self.lock:
                    entry = self.waiting.pop(message["id"], None)
                if entry is not None:
                    entry[1].update(message)
                    entry[0].set()
        except (OSError, ValueError):
            pass
        finally:
            self.dead = True
            with self.lock:
                waiting, self.waiting = self.waiting, {}
            for event, _ in waiting.values():
                event.set()

    def busy(self) -> int:
        with self.lock:
            return len(self.waiting)

    def ask(self, request: dict, timeout: float) -> dict:
        event, reply = threading.Event(), {}
        with self.lock:
            if self.dead:
                raise Unavailable("the worker ended")
            self.waiting[request["id"]] = (event, reply)
            try:
                self.process.stdin.write((json.dumps(request, default=str) + "\n").encode())
                self.process.stdin.flush()
            except (OSError, ValueError):
                self.waiting.pop(request["id"], None)
                raise Unavailable("the worker ended") from None
        if not event.wait(timeout) or not reply:
            with self.lock:
                self.waiting.pop(request["id"], None)
            raise Unavailable("no reply")
        return reply

    def close(self) -> None:
        self.dead = True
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
        self.workers: list[Worker] = []
        self.launched: set[Worker] = set()  # spawned, not ready yet: close() stops these too
        self.spawning = threading.Lock()  # held while a process is being spawned, so close() can't miss it
        self.starting = 0
        self.closed = False
        self.ids = itertools.count(1)
        self.answered = self.fell_back = 0
        self.effects: queue.Queue = queue.Queue()
        threading.Thread(target=self._apply_effects, daemon=True, name="tool-worker-effects").start()
        for _ in range(self.count):
            self._start()

    def _apply_effects(self):
        """What follows a worker's match or improvement, done in the app (autopilot_worker.handle)."""
        from .autopilot_worker import handle
        while True:
            message = self.effects.get()
            if message is None:
                return
            try:
                handle(self.net, {}, message)
            except Exception:  # noqa: BLE001 - one effect's failure must not stop the others
                log.exception("A tool worker's %s could not be applied", message.get("kind"))

    def _start(self) -> None:
        with self.lock:
            if self.closed:
                return
            self.starting += 1

        def start():
            worker = None
            try:
                with self.spawning:
                    with self.lock:
                        if self.closed:
                            self.starting -= 1
                            return
                    worker = Worker(self._spawn(self.net), self.effects.put)
                    with self.lock:
                        self.launched.add(worker)
                ready = worker.ask({"id": next(self.ids), "kind": "ready"}, START_SECONDS)
                if not ready.get("ok"):
                    raise Unavailable("not ready")
            except Exception:  # noqa: BLE001 - a worker that can't start leaves the work to the app
                if not self.closed:  # (closing the pool ends a starting worker: nothing went wrong)
                    log.warning("A tool worker could not start", exc_info=True)
                if worker is not None:
                    worker.close()
                    with self.lock:
                        self.launched.discard(worker)
                worker = None
            with self.lock:
                self.launched.discard(worker)
                self.starting -= 1
                if worker is not None and not self.closed:
                    self.workers.append(worker)
                    self.lock.notify_all()
                elif worker is not None:
                    worker.close()

        threading.Thread(target=start, daemon=True, name="tool-worker-start").start()

    def _take(self, slug: str) -> Worker:
        deadline = time.monotonic() + WAIT_SECONDS
        with self.lock:
            while True:
                free = [w for w in self.workers if not w.dead and w.busy() < PER_WORKER]
                if free:
                    # the worker that last served this project has its caches warm, else the least busy one
                    return min(free, key=lambda w: (w.slug != slug, w.busy()))
                left = deadline - time.monotonic()
                if self.closed or left <= 0 or (not self.starting and not self.workers):
                    raise Unavailable("no free worker")
                self.lock.wait(left)

    def _replace(self, worker: Worker) -> None:
        with self.lock:
            if worker not in self.workers:
                return
            self.workers.remove(worker)
        worker.close()
        self._start()

    def call(self, request: dict, timeout: float = BRIEF_SECONDS) -> dict:
        worker = self._take(request.get("slug", ""))
        request = {**request, "id": next(self.ids)}
        try:
            reply = worker.ask(request, timeout)
        except Unavailable:
            self._replace(worker)
            raise Unavailable("the worker did not answer") from None
        worker.slug = request.get("slug")
        with self.lock:
            self.lock.notify_all()
        return reply

    def close(self) -> None:
        """Stop every worker and wait for it to end, the ones still starting too: one left behind kept writing its
        log after the app had quit (Windows' portable smoke test, which stops the app right after it starts)."""
        with self.lock:
            self.closed = True
            self.lock.notify_all()
        with self.spawning:  # a spawn under way is in `launched` once this is free; none starts after `closed`
            with self.lock:
                workers, self.workers = [*self.workers, *self.launched], []
        self.effects.put(None)
        for worker in workers:
            worker.close()

    def status(self) -> dict:
        with self.lock:
            return {"workers": self.count, "running": len(self.workers), "starting": self.starting,
                    "in_flight": sum(w.busy() for w in self.workers),
                    "answered": self.answered, "done_in_app": self.fell_back}


def _agent(agent):
    return None if agent is None else [agent.id, agent.name, agent.owner, agent.trusted]


# What the work keeps in the app's memory, carried to the worker with a request and back with its reply: the entries
# for the request's helper and function. Keyed by (helper id, function id, ...): its last diff, the outcome of its last
# compile and the snapshots, alternatives, unchanged-diff streaks and local trials agent_tokens keeps, its baseline
# evidence, unchanged-output counts and compiler warnings (agent_evidence.py, keyed by its scope, which starts with
# both), the matching objective (guided_matching.py), the stale-revision notices and small-edit coaching it was given. Keyed by the function id (or a tuple that starts with
# it): saved rechecks and search evidence. A new memory that a compile or a brief keeps belongs in one of these lists
# (tests/test_tool_workers.py checks the modules that keep them).
AGENT_KEYED = ("_last_diffs", "_agent_outcomes", "_agent_selected", "_agent_snapshots", "_measured_agent_options",
               "_agent_alternatives", "_agent_unchanged", "_local_trial_observations", "_matching_objectives",
               "_baseline_evidence", "_baseline_failures", "_unchanged_output", "_raw_compiler_logs",
               "_warning_evidence", "_stale_notices", "_patch_coached")
FUNCTION_KEYED = ("_saved_rechecks", "_search_evidence")


def _locks(net):
    from .search_evidence import _POOL_LOCK
    return {"_last_diffs": net._last_diffs_lock, "_search_evidence": _POOL_LOCK}


def _matcher(agent, fn):
    def agent_keyed(key):
        return agent is not None and isinstance(key, tuple) and len(key) >= 2 and key[:2] == (agent.id, fn["id"])

    def function_keyed(key):
        return key == fn["id"] or (isinstance(key, tuple) and bool(key) and key[0] == fn["id"])
    return {**dict.fromkeys(AGENT_KEYED, agent_keyed), **dict.fromkeys(FUNCTION_KEYED, function_keyed)}


def _state(net, agent, fn) -> str:
    memory = {}
    locks = _locks(net)
    for name, matches in _matcher(agent, fn).items():
        held = net.__dict__.get(name)
        if held is None:
            continue
        with locks.get(name) or nullcontext():
            if isinstance(held, (set, frozenset)):
                # A copy first: most of these sets have no lock, and other threads change them meanwhile (an error
                # report: "Set changed size during iteration"). list() of a set is one step under the GIL.
                memory[name] = ("set", [key for key in list(held) if matches(key)])
            else:
                memory[name] = ("dict", [(key, value) for key, value in list(held.items()) if matches(key)])
    generation = getattr(net, "_generation", {}).get(fn["project_id"])
    return pack({"memory": memory, "generation": generation})


def _restore(net, agent, fn, packed) -> None:
    """Put the memory that came with a request or a reply in this process, in place of what it held for the helper
    and function."""
    state = unpack(packed) or {}
    memory = state.get("memory") or {}
    locks = _locks(net)
    for name, matches in _matcher(agent, fn).items():
        kind, entries = memory.get(name, (None, []))
        held = net.__dict__.get(name)
        if held is None:
            if not entries:
                continue
            held = net.__dict__[name] = set() if kind == "set" else {}
        with locks.get(name) or nullcontext():
            if isinstance(held, (set, frozenset)):
                held.difference_update([key for key in list(held) if matches(key)])  # (a copy: see _state)
                held.update(entries)
            else:
                for key in [key for key in list(held) if matches(key)]:
                    del held[key]
                held.update(entries)
    if state.get("generation") is not None:
        net.__dict__.setdefault("_generation", {})[fn["project_id"]] = state["generation"]


def _pool(net, slug):
    pool = getattr(net, "tool_workers", None)
    return None if pool is None or _HERE.get() or slug in getattr(net, "links", {}) else pool


def brief(net, function: str, slug: str, agent) -> str:
    """`net.get_function(function, slug, agent)`, built by a worker when one is free."""
    pool = _pool(net, slug)
    if pool is None:
        return net.get_function(function, slug, agent)
    fn = net._function(function, slug)
    request = {"kind": "brief", "function": function, "slug": slug, "agent": _agent(agent),
               "state": _state(net, agent, fn)}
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


def _remote(net, agent, slug, function, request) -> dict | None:
    """Run a compile request in a worker under the app's turn on the function; its reply, or None to do it here."""
    pool = _pool(net, slug)
    if pool is None or agent is None or net.fork_slug(slug) or not net.is_rom(net.project_row(slug, sync=False)):
        return None
    from . import focused_agents
    if focused_agents.scope(net, agent):  # a focused helper's assignment is the app's (focused_agents.py)
        return None
    fn = net._function(function, slug)
    # The checks and the helper's turn on this function are the app's; the worker takes its own turn there too.
    with net.attempt_turn(agent, fn):
        request = {**request, "function": function, "slug": slug, "agent": _agent(agent),
                   "state": _state(net, agent, fn)}
        try:
            reply = pool.call(request, COMPILE_SECONDS)
        except Unavailable:
            reply = None
        if reply is not None and reply.get("ok"):
            pool.answered += 1
            _restore(net, agent, fn, reply.get("state"))
            from ..repair_feedback import _MATCHES
            if (tracking := _MATCHES.get()) is not None and tracking[:2] == (slug, agent.id):
                tracking[2].extend(tuple(match) for match in reply.get("matches") or ())
            return reply
        if reply is not None and reply.get("network"):
            from ..network import NetworkError
            raise NetworkError(reply["error"])
    pool.fell_back += 1
    return None


def compile_tool(net, agent, slug: str, function: str, source: str, *repair) -> str:
    """tools._compile_one: an agent's compile_and_diff of one function and what it is told about it, in a worker when
    one is free. `repair`: its repair note, category, automation and suggested category."""
    reply = _remote(net, agent, slug, function, {"kind": "compile_tool", "source": source, "repair": list(repair)})
    if reply is not None:
        return reply["text"]
    from .tools import _compile_one
    token = _HERE.set(True)
    try:
        return _compile_one(net, agent, slug, function, source, *repair)
    finally:
        _HERE.reset(token)


def compile_and_diff(net, agent, function: str, source: str, slug: str, annotation=None, saved=None) -> str:
    """`net.compile_and_diff(agent, function, source, slug)` as an agent's compile tool runs it (the native judge's
    scope; `annotation`: repair_feedback.submission's category, note, automation and suggested category, whose saved
    repair examples go into `saved`), in a worker when one is free."""
    saved = [] if saved is None else saved
    reply = _remote(net, agent, slug, function, {"kind": "compile", "source": source,
                                                  "annotation": list(annotation) if annotation else None})
    if reply is not None:
        saved.extend(reply.get("saved") or ())
        return reply["text"]
    return _compile_here(net, agent, function, source, slug, annotation, saved)


def _compile_here(net, agent, function, source, slug, annotation, saved):
    from ..repair_feedback import submission
    from . import native_compile_and_diff
    fn = net._function(function, slug) if annotation else None
    with (submission(fn, agent.id, *annotation) if annotation else nullcontext([])) as ids, \
            native_compile_and_diff.scope():
        try:
            return net.compile_and_diff(agent, function, source, slug)
        finally:
            saved.extend(ids)


def _spawn(net):
    db = str(net.store.path)
    home = str(net.workspace)
    log_path = Path(home) / ".decomp" / "logs" / "tool-worker.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    command = [process_names.python("tools", ""), "-m", "decompnet.app.tool_workers", "--child", db, home]
    from .. import compiler
    endpoint = getattr(compiler._SLOTS, "_broker_endpoint", None)
    if endpoint:  # its compiles take the app's shared compile slots, not slots of its own
        host, port, token = endpoint
        command += ["--slots", f"{host}:{port}"]
        env["DECOMP_SLOTS_BROKER_TOKEN"] = token
    with log_path.open("ab") as errors:
        # (buffered: read unbuffered, a reply of a megabyte was read a byte at a time, seconds of the app's processor)
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, bufsize=1 << 16,
                                env=env, creationflags=NO_WINDOW, start_new_session=os.name != "nt")


# -- the worker's side --------------------------------------------------------------------------------------------

PROJECT_CACHES = ("_roms", "_syms", "_sym_override", "_xrefs", "_asm_names", "_ops", "_warmed", "_cmaps")


class Engine:
    """The worker's engine: the app's, passive about saved folders, its game-wide caches dropped when a project's
    layout or names change. `emit` sends a message with no id (a match's effects)."""

    def __init__(self, net, emit=None):
        self.net = net
        self.seen = {}
        self.fresh_lock = threading.Lock()
        if emit is not None:
            from .autopilot_worker import forward_effects
            forward_effects(net, emit)
        if getattr(net, "progress", None) is not None:
            net.progress.passive = True

    def _fresh(self, slug: str) -> None:
        net = self.net
        proj = net.project_row(slug, sync=False)
        store = net.project_store(proj["id"])
        now = (net._layout_key(proj), store.read_version("scope_symbols"), store.read_version("naming"), proj["config"])
        with self.fresh_lock:
            if self.seen.get(proj["id"]) == now:
                return
            if proj["id"] in self.seen:  # (what editing.py drops in the app after a split, a join or a rename)
                for cache in PROJECT_CACHES:
                    getattr(net, cache, {}).pop(proj["id"], None)
                net._headers = {key: value for key, value in getattr(net, "_headers", {}).items()
                                if key[0] != proj["id"]}
                try:
                    net.twins.forget(proj)
                except Exception:  # noqa: BLE001 - a twin cache that can't be dropped is rebuilt by its own key
                    pass
            self.seen[proj["id"]] = now

    def answer(self, request: dict) -> dict:
        from ..network import Agent, NetworkError
        kind = request.get("kind")
        if kind == "ready":
            return {"ok": True}
        if kind not in ("brief", "compile", "compile_tool"):
            return {"ok": False, "error": "unknown request"}
        net = self.net
        try:
            slug, function = request["slug"], request["function"]
            self._fresh(slug)
            agent = Agent(*request["agent"]) if request.get("agent") is not None else None
            fn = net._function(function, slug)
            _restore(net, agent, fn, request.get("state"))
            if kind == "brief":
                with net.progress.view():
                    return {"ok": True, "text": net.get_function(function, slug, agent)}
            from ..repair_feedback import track_matches
            saved = []
            with track_matches(slug, agent.id) as matches:
                if kind == "compile_tool":
                    from .tools import _compile_one
                    text = _compile_one(net, agent, slug, function, request["source"], *request.get("repair") or ())
                else:
                    text = _compile_here(net, agent, function, request["source"], slug, request.get("annotation"),
                                         saved)
            return {"ok": True, "text": text, "saved": saved, "matches": matches, "state": _state(net, agent, fn)}
        except NetworkError as error:
            return {"ok": False, "network": True, "error": str(error)}
        except Exception as error:  # noqa: BLE001 - said to the app, which does it itself
            log.exception("A %s failed in its worker", kind)
            return {"ok": False, "error": f"{type(error).__name__}: {error}"}


def child(db_path: str, home: str, slots: str | None = None) -> None:
    from . import build_info
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s [%(name)s pid=%(process)d %(threadName)s] %(message)s")
    log.info("Tool worker starting: %s", build_info.label())
    from .. import thread_cpu
    thread_cpu.start_worker("tools")
    if slots:
        from .. import compiler
        host, _, port = slots.rpartition(":")
        try:
            compiler.attach_slot_broker(host, int(port), os.environ.get("DECOMP_SLOTS_BROKER_TOKEN", ""))
        except Exception:  # noqa: BLE001 - its own admission then
            log.warning("Could not attach the compile-slot broker at %s", slots, exc_info=True)
    # the native judge's server is the app's (module docstring)
    os.environ["DECOMP_RUST_COMPILE_AND_DIFF"] = "0"
    from .engine import RomNetwork
    from .permuter_worker import follow_symbol_edits
    net = RomNetwork(db_path, Path(home))
    net.tool_child = True
    follow_symbol_edits(net)
    out = threading.Lock()

    def emit(message):
        with out:
            sys.stdout.write(json.dumps(message, default=str) + "\n")
            sys.stdout.flush()

    engine = Engine(net, emit)

    def run(request):
        emit({**engine.answer(request), "id": request.get("id")})

    for line in sys.stdin:
        try:
            request = json.loads(line)
        except ValueError:
            continue
        threading.Thread(target=run, args=(request,), daemon=True, name=f"tool-{request.get('kind')}").start()


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--child"]:
        child(args[1], args[2], args[4] if args[3:4] == ["--slots"] else None)
        sys.stdout.flush()
        os._exit(0)
