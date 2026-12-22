"""Apply a project's waiting compiler suggestions in a process of its own, beside the app.

"Accept waiting suggestions" rechecks each suggestion's exact C with its compiler and saves the result. That is about
0.2 s of work in a quiet home, but in a busy app it took about a minute a suggestion (a real run: 17 suggestions in
17 minutes): the app is one Python process, and the batch shared its interpreter lock with every agent's tool call,
Autopilot, the twins, the drafts and the page's polls, so each of its few hundred small steps waited for a turn.
Here the batch gets an interpreter of its own: the child opens the same home (as autopilot_worker.py's children do)
and runs the ordinary `function_profile_suggestions.accept_all`, so the checks, claims, judge and records are the ones
the app uses.

What stays in the app: the job (its Stop, its log and progress card, which are mirrored from the child's messages) and
what follows a match (twins, cascades, the match library, which the child forwards as autopilot_worker.py's does). The
child judges without syncing the saved folders; what it writes is marked for the app's next autosave. When the child
can't start, or the project is one the app must handle itself, the batch runs in the app as before.

Messages are JSON lines. App -> child (stdin): start {slug, settings}, then stop. Child -> app (stdout): log {line},
progress {value}, result {value}, cancelled, error {message, network}, and autopilot_worker.py's match, improvement
and effects.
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

from ..hostenv import NO_WINDOW
from ..network import NetworkError
from . import autopilot_worker, process_names

log = logging.getLogger("decompdecomp")

STOP_SECONDS = 120  # how long a stopped child may take to finish the suggestion it is on before it is ended
START_SECONDS = 60  # how long the child may take to open the home and say it is ready
LOG_FILE = "suggestion-worker.log"


class Unavailable(Exception):
    """The child could not start: the batch goes ahead in the app."""


def wanted(net, slug: str) -> bool:
    """Whether this batch goes to a worker process. Not inside a worker, not in a room member's project (the room's
    link lives in the app), not in a fork (its build tree and lock are the app's), and not when turned off
    (DECOMP_SUGGESTION_PROCESS=0)."""
    if os.environ.get("DECOMP_SUGGESTION_PROCESS", "1").strip().lower() in ("0", "false", "no", "off"):
        return False
    if getattr(net, "suggestion_child", False) or getattr(net, "autopilot_child", False):
        return False
    if slug in getattr(net, "links", {}):
        return False
    fork = getattr(net, "fork_slug", None)
    return not (fork is not None and fork(slug))


def _spawn(net, slug: str):
    db = str(net.store.path)
    home = str(net.workspace)
    log_path = Path(home) / ".decomp" / "logs" / LOG_FILE
    log_path.parent.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    command = [process_names.python("suggestions", slug), "-m", "decompnet.app.suggestion_worker", "--child", db, home]
    from .. import compiler
    endpoint = getattr(compiler._SLOTS, "_broker_endpoint", None)
    if endpoint:  # its compiles take the app's shared compile slots (the gateway's broker), not slots of its own
        host, port, token = endpoint
        command += ["--slots", f"{host}:{port}"]
        env["DECOMP_SLOTS_BROKER_TOKEN"] = token
    with log_path.open("ab") as errors:
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, bufsize=0,
                                env=env, creationflags=NO_WINDOW, start_new_session=os.name != "nt")


def accept_all(net, slug: str, job_log, *, spawn=None) -> dict:
    """`function_profile_suggestions.accept_all`, in a worker process when one can run it and in the app otherwise."""
    from . import function_profile_suggestions
    if not wanted(net, slug):
        return function_profile_suggestions.accept_all(net, slug, job_log)
    try:
        return run(net, slug, job_log, spawn=spawn)
    except Unavailable as error:
        log.warning("the suggestion worker could not start (%s); applying the suggestions in the app", error)
        return function_profile_suggestions.accept_all(net, slug, job_log)


def run(net, slug: str, job_log, *, spawn=None) -> dict:
    """Run the batch in a child process, mirroring its log and progress into `job_log` until it ends. Raises
    Unavailable when the child can't start, before anything ran."""
    job_log.check_cancel()
    try:
        process = (spawn or _spawn)(net, slug)
    except OSError as error:
        raise Unavailable(str(error)) from None
    outcome: dict = {}
    done = threading.Event()
    started = threading.Event()

    def send(action, **payload):
        try:
            process.stdin.write((json.dumps({"action": action, **payload}) + "\n").encode())
            process.stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    if not send("start", slug=slug, settings=autopilot_worker._settings(net)):
        autopilot_worker._end(process)
        raise Unavailable("the suggestion worker closed before it started")
    reader = threading.Thread(target=_read, args=(net, process, job_log, outcome, started, done), daemon=True,
                              name=f"suggestion-worker-{slug}")
    reader.start()
    cancelled = None
    stopped_at = None
    began = time.monotonic()
    try:
        while not done.wait(0.1):
            if cancelled is None:
                try:
                    job_log.check_cancel()
                except BaseException as error:  # noqa: BLE001 - the job's own cancellation, raised again below
                    cancelled = error
                    send("stop")
                    stopped_at = time.monotonic()
            elif time.monotonic() - stopped_at > STOP_SECONDS:
                log.warning("the suggestion worker for %s did not stop in %ss; ending it", slug, STOP_SECONDS)
                break
            if not started.is_set() and time.monotonic() - began > START_SECONDS and process.poll() is None:
                autopilot_worker._end(process)
                reader.join(5)
                raise Unavailable(f"the suggestion worker was not ready after {START_SECONDS} s")
            if process.poll() is not None and not reader.is_alive():
                break
    finally:
        autopilot_worker._end(process)
        reader.join(5)
    if cancelled is not None:
        raise cancelled
    if "error" in outcome:
        message, network = outcome["error"]
        raise (NetworkError if network else RuntimeError)(message)
    if "cancelled" in outcome:
        job_log.check_cancel()
        raise RuntimeError("The suggestions were stopped. Those already applied are saved.")
    if "result" not in outcome:
        if not started.is_set():
            raise Unavailable("the suggestion worker stopped before it started")
        raise NetworkError("The suggestion worker stopped before it finished (see .decomp/logs/" + LOG_FILE
                           + "). The suggestions it applied are saved; accept the rest again.")
    return outcome["result"]


def _read(net, process, job_log, outcome: dict, started: threading.Event, done: threading.Event) -> None:
    try:
        for line in process.stdout:
            try:
                message = json.loads(line)
            except ValueError:
                continue
            started.set()
            try:
                handle(net, job_log, outcome, message)
            except Exception:  # noqa: BLE001 - one message must not end the batch's mirror
                log.exception("suggestion worker message %s could not be handled", message.get("kind"))
    finally:
        done.set()


def handle(net, job_log, outcome: dict, message: dict) -> None:
    """Apply one child message to the app's job and state."""
    kind = message.get("kind")
    if kind == "log":
        try:
            job_log(message.get("line", ""))
        except RuntimeError:
            pass  # a cancelled job: the loop in run() sends the stop
    elif kind == "progress":
        try:
            job_log.progress(message.get("value") or {})
        except RuntimeError:
            pass  # a cancelled job, as for a log line
    elif kind == "result":
        outcome["result"] = message.get("value")
    elif kind == "cancelled":
        outcome["cancelled"] = True
    elif kind == "error":
        outcome["error"] = (message.get("message") or "The suggestion worker failed.", bool(message.get("network")))
    elif kind in ("match", "improvement", "effects"):
        autopilot_worker.handle(net, {}, message)


# ---- the child -------------------------------------------------------------------------------------------------


class ChildLog:
    """What `accept_all` gets in the child as its job log: lines and progress go to the app, Stop is the app's."""

    def __init__(self, emit, stop: threading.Event):
        self._emit = emit
        self.cancel_event = stop

    def __call__(self, line):
        self._emit({"kind": "log", "line": str(line)})

    def progress(self, value):
        self._emit({"kind": "progress", "value": dict(value)})

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise RuntimeError("The suggestions were stopped. Those already applied are saved.")


def serve(net, start: dict, lines, emit) -> None:
    """Run the batch here, reading Stop from `lines` and sending everything else through `emit`."""
    from .. import toolchains
    from . import function_profile_suggestions
    stop = threading.Event()

    def control():
        for line in lines:
            try:
                action = json.loads(line).get("action")
            except (ValueError, AttributeError):
                continue
            if action == "stop":
                stop.set()
        stop.set()  # the app went away: end with it

    threading.Thread(target=control, daemon=True, name="suggestion-control").start()
    autopilot_worker.configure(net, start.get("settings") or {})
    autopilot_worker.forward_effects(net, emit)
    emit({"kind": "log", "line": "Checking waiting suggestions in a worker process."})
    try:
        result = function_profile_suggestions.accept_all(net, start["slug"], ChildLog(emit, stop))
    except (NetworkError, toolchains.ToolchainError, OSError) as error:
        emit({"kind": "error", "message": str(error), "network": True})
    except RuntimeError as error:
        if stop.is_set():
            emit({"kind": "cancelled"})
        else:
            log.exception("the suggestion worker failed")
            emit({"kind": "error", "message": str(error), "network": False})
    except Exception as error:  # noqa: BLE001 - said to the job, the worker's log has why
        log.exception("the suggestion worker failed")
        emit({"kind": "error", "message": f"{type(error).__name__}: {error}", "network": False})
    else:
        emit({"kind": "result", "value": result})


def child(db_path: str, home: str, slots: str | None = None) -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s [%(name)s pid=%(process)d %(threadName)s] %(message)s")
    from .. import thread_cpu
    thread_cpu.start_worker("suggestions")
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
    net.suggestion_child = True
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
