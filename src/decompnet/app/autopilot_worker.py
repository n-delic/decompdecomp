"""Run one project's Autopilot in a process of its own, beside the app.

Autopilot's per-function work is mostly Python (drafts, diffs, repairs, database reads): on a fork-mode N64 game a
function needed about a second of it. In the app's process every Autopilot, agent request and background job shares
one interpreter lock, so ten Autopilots at once ran little faster than one. Here each run gets an interpreter of its
own: the child opens the same home and runs the ordinary `_autopilot_work`, so the judge, claims and records are the
ones the app uses.

What stays in the app: starting, the queue (MAX_RUNNING), Stop, the foreground promotion, the run's status (mirrored
from the child's snapshots) and what happens after a match. The child forwards each match and improvement, and the
batched indexing of a pass's matches (restore_effects), so twins, cascades, the match library and range checks run
in the app as before, never in a process that ends with its run. The child judges without syncing the saved folder
(as the permuter's worker does): the app's autosave writes it.

Messages are JSON lines. App -> child (stdin): start {slug, workers, foreground, settings}, then stop and foreground.
Child -> app (stdout): status {fields, pending?, taken?}, match, improvement, effects, done {fields}.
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

STATUS_SECONDS = 0.5  # how often the child sends its counters
STOP_SECONDS = 30  # how long a stopped child may take to finish its current functions before it is ended
# the state the child mirrors: what autopilot_status shows (no "_" fields, no "stop" event, not "state" until done)
PRIVATE = ("stop", "state")


class Unavailable(Exception):
    """The child could not start: the run goes ahead in the app."""


def wanted(net, slug: str) -> bool:
    """Whether this run goes to a worker process. Not in a room member's project (its matches come from the host and
    the room's link lives in the app), not inside a worker, and not when turned off (DECOMP_AUTOPILOT_PROCESS=0, or
    Settings' autopilot_processes)."""
    if os.environ.get("DECOMP_AUTOPILOT_PROCESS", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    if getattr(net, "autopilot_child", False) or slug in getattr(net, "links", {}):
        return False
    settings = getattr(getattr(net, "permuter", None), "_settings", None) or {}
    return bool(settings.get("autopilot_processes", True))


def _settings(net) -> dict:
    return dict(getattr(getattr(net, "permuter", None), "_settings", None) or {})


def _spawn(net, slug: str):
    db = str(net.store.path)
    home = str(net.workspace)
    log_path = Path(home) / ".decomp" / "logs" / "autopilot-worker.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    command = [process_names.python("autopilot", slug), "-m", "decompnet.app.autopilot_worker", "--child", db, home]
    from .. import compiler
    endpoint = getattr(compiler._SLOTS, "_broker_endpoint", None)
    if endpoint:  # the child's compiles take the app's shared compile slots (the gateway's broker), not slots of its own
        host, port, token = endpoint
        command += ["--slots", f"{host}:{port}"]
        env["DECOMP_SLOTS_BROKER_TOKEN"] = token
    with log_path.open("ab") as errors:
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, bufsize=0,
                                env=env, creationflags=NO_WINDOW, start_new_session=os.name != "nt")


def run(net, slug: str, state: dict, workers, *, ids=(), spawn=None) -> None:
    """Run `slug`'s Autopilot in a child process, mirroring its progress into `state` until it ends. Raises
    Unavailable when the child can't start, before anything ran."""
    try:
        net.local_agent("autopilot")  # its record exists before workers look for it (core.local_agent)
    except Exception:  # noqa: BLE001 - the worker makes it then
        log.debug("could not prepare the autopilot agent", exc_info=True)
    try:
        process = (spawn or _spawn)(net, slug)
    except OSError as error:
        raise Unavailable(str(error)) from None
    automatic, width = workers if isinstance(workers, tuple) else (workers, workers)

    def send(action, **payload):
        try:
            process.stdin.write((json.dumps({"action": action, **payload}) + "\n").encode())
            process.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    if not send("start", slug=slug, workers=[automatic, width], foreground=state["_foreground"].is_set(),
                ids=list(ids), fork=state.get("_fork"), no_drafts=state.get("no_drafts") or "",
                settings=_settings(net)):
        _end(process)
        raise Unavailable("the Autopilot worker closed before it started")
    done = threading.Event()
    reader = threading.Thread(target=_read, args=(net, process, state, done), daemon=True,
                              name=f"autopilot-worker-{slug}")
    reader.start()
    told_stop = told_foreground = False
    stopped_at = None
    try:
        while not done.wait(0.1):
            if state["_foreground"].is_set() and not told_foreground:
                told_foreground = send("foreground")
            if state["stop"].is_set() and not told_stop:
                told_stop = True
                send("stop")
                stopped_at = time.monotonic()
            if stopped_at is not None and time.monotonic() - stopped_at > STOP_SECONDS:
                log.warning("autopilot worker for %s did not stop in %ss; ending it", slug, STOP_SECONDS)
                break
            if process.poll() is not None and not reader.is_alive():
                break
    finally:
        _end(process)
        reader.join(5)
        if state.get("state") == "running":
            state["state"] = "stopped"
            if not state["stop"].is_set():
                state["no_drafts"] = state.get("no_drafts") or (
                    "Autopilot's worker process stopped unexpectedly: see .decomp/logs/autopilot-worker.log")
            state.setdefault("finished_at", time.time())
        state["_pending"] = set()


def _end(process) -> None:
    try:
        if process.stdin:
            process.stdin.close()
    except OSError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        stop_process_tree(process)
    except Exception:  # noqa: BLE001 - a fake or already reaped process
        pass


def _read(net, process, state: dict, done: threading.Event) -> None:
    try:
        for line in process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            try:
                if handle(net, state, message):
                    return
            except Exception:  # noqa: BLE001 - one message must not end the run's mirror
                log.exception("autopilot worker message %s could not be handled", message.get("kind"))
    finally:
        done.set()


def handle(net, state: dict, message: dict) -> bool:
    """Apply one child message to the app's state; True when the run ended."""
    kind = message.get("kind")
    if kind in ("status", "done"):
        fields = {k: v for k, v in (message.get("fields") or {}).items() if k not in PRIVATE and not k.startswith("_")}
        state.update(fields)
        if "pending" in message:
            state["_pending"] = set(message["pending"])
        for fid in message.get("taken") or ():
            state.get("_pending", set()).discard(fid)
        if kind == "done":
            state["_pending"] = set()
            state["state"] = message.get("state") or "done"
            return True
    elif kind in ("match", "improvement", "effects"):
        pid = message["pid"]
        proj = net.project_store(pid).one("SELECT * FROM projects WHERE id=?", pid)
        if proj is None:
            return False
        if kind == "match":
            # Another task may still be building the shared metadata the match's follow-ups read (an error report
            # logged ReadPending here as a failure): wait it out, the follow-ups are safe to run again.
            from ..read_cache import patiently
            patiently(lambda: net.on_match(proj, message["fid"], None, after=message.get("after", True)),
                      what="the shared metadata a match's follow-ups read")
        elif kind == "improvement":
            from ..read_cache import patiently
            patiently(lambda: net.on_improvement(proj, message["fid"]), what="the shared metadata an improvement reads")
        else:
            from . import restore_effects
            restore_effects._queue(net, pid, {"slug": proj["slug"], "matched": set(message.get("matched") or ()),
                                             "improved": set(message.get("improved") or ()), "incremental": True})
    return False


# ---- the child -------------------------------------------------------------------------------------------------


def configure(net, settings: dict) -> None:
    """The app's settings that Autopilot's work reads (server.py sets them on the app's engine)."""
    from . import maintenance, workers
    from .agent_local_pass import configure as configure_local_repairs
    try:
        maintenance.configure_cpu(settings.get("maintenance_cpu_percent", 0))
    except ValueError:
        pass
    workers.configure(settings.get("worker_threads"))
    net.autopilot_enabled = bool(settings.get("autopilot", True))
    net.auto_compiler = lambda: bool(settings.get("auto_compiler", True))
    configure_local_repairs(net, settings)


def forward_effects(net, emit) -> None:
    """Send what follows a match to the app instead of doing it here (see the module docstring)."""
    from . import restore_effects

    def on_match(proj, function_id, agent=None, *, after=True):
        if proj is None or restore_effects.defer(net, proj, function_id, matched=True):
            return
        running = agent is not None and agent.name == "autopilot" and net.twins._full_running(proj["slug"])
        emit({"kind": "match", "pid": proj["id"], "fid": function_id, "after": after and not running})

    def on_improvement(proj, function_id):
        if proj is not None and not restore_effects.defer(net, proj, function_id, matched=False):
            emit({"kind": "improvement", "pid": proj["id"], "fid": function_id})

    def queue(_net, pid, pending):
        emit({"kind": "effects", "pid": pid, "matched": sorted(pending["matched"]),
              "improved": sorted(pending["improved"])})

    net.on_match = on_match
    net.on_improvement = on_improvement
    restore_effects._queue = queue
    progress = getattr(net, "progress", None)
    if progress is not None:
        # The saved folders are the app's, as for the deep lanes' engines: a child that also synced them on every
        # project lookup checked a folder the app's autosave was writing, and a run over a 1,500-function game ended
        # at its first lookup with "decompdecomp.json changed during saved verification". What the child writes is
        # marked for the app's next sync (progress_dirty).
        progress.passive = True
        judging = progress.judging

        def quiet(slug, *, synchronize=True, publish=True):
            return judging(slug, synchronize=False, publish=False)

        progress.judging = quiet


def serve(net, start: dict, lines, emit) -> dict:
    """Run the started Autopilot here, reading stop/foreground from `lines` and sending status through `emit`."""
    from . import maintenance
    slug = start["slug"]
    configure(net, start.get("settings") or {})
    forward_effects(net, emit)
    state = {"state": "running", "total": 0, "tried": 0, "matched": 0, "near": 0, "twins": 0, "phase": "queued",
             "no_drafts": start.get("no_drafts") or "", "started_at": time.time(), "stop": threading.Event(), "_foreground": threading.Event(),
             "_finished": threading.Event(), "_workers": None, "_fork": None, "_pending": set()}
    if start.get("foreground"):
        state["_foreground"].set()
    net.autopilots[slug] = state

    def control():
        for line in lines:
            try:
                action = json.loads(line).get("action")
            except (ValueError, AttributeError):
                continue
            if action == "stop":
                state["stop"].set()
            elif action == "foreground":
                state["_foreground"].set()
        state["stop"].set()  # the app went away: end with it

    threading.Thread(target=control, daemon=True, name="autopilot-control").start()
    # what start_autopilot chose in the app: the functions to try (none when drafts can't be made there)
    ids, state["_fork"] = list(start.get("ids") or ()), start.get("fork")
    try_one = net.forks.autopilot_one if state["_fork"] else None
    finished = threading.Event()
    sent = {"pending": None, "set": set()}

    def snapshot(kind="status"):
        fields = {k: v for k, v in state.items() if k not in PRIVATE and not k.startswith("_")}
        message = {"kind": kind, "fields": fields}
        pending = state.get("_pending")
        if pending is not sent["pending"]:  # a new phase's list: sent whole once
            sent["pending"], sent["set"] = pending, set(pending or ())
            message["pending"] = sorted(sent["set"])
        elif pending is not None:
            now = set(pending)
            if taken := sent["set"] - now:
                message["taken"] = sorted(taken)
            sent["set"] = now
        if kind == "done":
            message["state"] = state["state"]
        emit(message)

    def heartbeat():
        while not finished.wait(STATUS_SECONDS):
            snapshot()

    threading.Thread(target=heartbeat, daemon=True, name="autopilot-status").start()
    try:
        with maintenance.foreground(state["_foreground"]), maintenance.priority(state["_foreground"]):
            net._autopilot_work(slug, ids, state, tuple(start.get("workers") or (3, 3)), try_one)
    except Exception:  # noqa: BLE001 - said as a stopped run, the log has why
        log.exception("Autopilot for %s failed in its worker", slug)
        state["state"] = "stopped"
    finally:
        finished.set()
    snapshot("done")
    return state


def _child_logging():
    from . import build_info
    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(levelname)s [%(name)s pid=%(process)d %(threadName)s] %(message)s",
                        stream=sys.stderr)
    log.info("Autopilot worker starting: %s", build_info.label())


def child(db_path: str, home: str, slots: str | None = None) -> None:
    _child_logging()
    # The app's collector settings (gc_tuning.py): with Python's defaults a worker holding 1-4 GB spent up to half of
    # its CPU walking that heap.
    from . import gc_tuning
    gc_tuning.install(log)
    from .. import thread_cpu
    thread_cpu.start_worker("autopilot")
    if slots:
        from .. import compiler
        host, _, port = slots.rpartition(":")
        try:
            compiler.attach_slot_broker(host, int(port), os.environ.get("DECOMP_SLOTS_BROKER_TOKEN", ""))
        except Exception:  # noqa: BLE001 - its own admission then, as the app falls back to
            log.warning("Could not attach the compile-slot broker at %s", slots, exc_info=True)
    stdin = sys.stdin
    start = json.loads(stdin.readline() or "{}")
    if start.get("action") != "start":
        return
    from .engine import RomNetwork
    from .permuter_worker import follow_symbol_edits
    net = RomNetwork(db_path, Path(home))
    net.autopilot_child = True
    follow_symbol_edits(net)
    lock = threading.Lock()

    def emit(message):
        with lock:
            sys.stdout.write(json.dumps(message, default=str) + "\n")
            sys.stdout.flush()

    serve(net, start, stdin, emit)


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--child"]:
        slots = args[args.index("--slots") + 1] if "--slots" in args else None
        child(args[1], args[2], slots)
        sys.stdout.flush()
        os._exit(0)  # the engine's background threads end with the run
