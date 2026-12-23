"""Run background permutation in a replaceable process, away from the GUI and agents.

The child opens the same project database and uses the ordinary Permuter and judge.
Only control and progress cross the private stdio pipe. A code edit restarts this
worker; the app stays up, and claims left by an interrupted turn are released.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import signal
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from .. import permuter_claims
from ..hostenv import NO_WINDOW, stop_process_tree
from ..network import NetworkError
from . import deep_memory, edition, process_names, workers

log = logging.getLogger("decompdecomp")
# Shared modules can be imported lazily after an update. Replace the child when
# these contracts change too, rather than mixing cached old and new definitions.
WATCHED = ("read_cache.py", "metadata_rows.py", "function_rows.py", "candidate_scope.py", "claim_stalls.py", "match_bundle.py", "network.py", "store.py", "compiler.py", "compiler_processes.py", "saved_compilation.py", "app/engine/judging.py", "limits.py",
           "app/wrapper_families.py", "app/repair_asm.py", "app/view_snapshots.py", "app/code_coverage.py", "app/progress.py", "app/saves.py", "app/permuter_worker.py", "thread_cpu.py", "permuter_claims.py", "app/permute.py", "app/local_claims.py", "app/permuter_initialization.py", "app/permuter_local.py",
           "app/snapshot_branch_repairs.py", "app/dispatch_specialization.py", "app/layout_frontiers.py", "app/targeted_debug_layout.py", "app/compiler_phase_repairs.py", "app/carrier_sequence_repairs.py", "app/record_layout_search.py", "app/compiler_phase_routing.py",
           "app/permuter_macro_effects.py", "app/inline_scheduling_repairs.py", "app/call_preparation_repairs.py", "app/repair_cleanup.py", "inline_helpers.py", "object_emission.py", "app/argument_mask_repairs.py", "app/store_result_repairs.py", "app/loop_weight_repairs.py", "app/local_flow.py",
           "indexed_record_repairs.py", "indexed_record_support.py",
           "app/target_memory_schedule_diff_repairs.py", "app/target_memory_schedule_repairs.py",
           "app/target_inline_storage_diff_repairs.py", "app/target_inline_storage_repairs.py",
           "app/target_guard_width_diff_repairs.py", "app/target_guard_width_repairs.py",
           "app/target_edge_diff_repairs.py", "app/target_edge_repairs.py",
           "app/target_schedule_diff_repairs.py", "app/target_schedule_repairs.py",
           "app/target_conversion_diff_repairs.py", "app/target_conversion_order_repairs.py", "passthrough_argument_repairs.py", "permuter_gen.py", "permuter_capture.py", "permuter_formatting.py", "app/maintenance_tasks.py", "app/library_sweep.py", "app/rust_permuter.py", "app/deep_memory.py")
POLL_SECONDS = 1
STOP_SECONDS = 5
STATUS_WAIT = 0.25  # how long a status read waits for the lock before it answers with the last status
IDLE_PROCESS_SECONDS = 30


def _lines(stream):
    """The child's output, line by line, until it ends or is closed under this thread: _stop_detached closes the pipe
    while the reader may still be in it (an error report: "I/O operation on closed file" from the reader thread)."""
    try:
        yield from stream
    except (OSError, ValueError):
        return


def empty_status(state):
    return {"state": state, "tried": 0, "variants": 0, "improved": 0, "matched": 0,
            "current": "", "started_at": time.time(), "repairs": 0, "threads": max(1, workers.WORKERS - 1)}


def _library() -> Path:
    import decomprepair

    return Path(decomprepair.__file__).resolve().parent


def revision() -> tuple:
    root = Path(__file__).resolve().parents[1]
    library = _library()
    from . import library_skew
    result = [('library', library_skew.installed_versions())]  # any upgrade replaces the child, not only a watched file's
    for name in sorted(WATCHED):
        # the permuter's rewrites live in decomprepair now: their names here are aliases, so watch the library's file
        path = library / Path(name).name if (library / Path(name).name).exists() else root / name
        try:
            stat = path.stat()
            result.append((name, stat.st_mtime_ns, stat.st_size))
        except OSError:
            result.append((name, None, None))
    return tuple(result)


class PermuterWorker:
    """The app-side handle. Only the child imports changed permuter code after startup."""

    def __init__(self, net):
        self.net = net
        self._process: subprocess.Popen | None = None
        self._draining: set[subprocess.Popen] = set()
        self._local = None  # in-app Permuter for Rust-eligible projects (avoids spawning py-permuter-worker)
        self._local_slugs: set[str] = set()
        self._promoting: set[str] = set()
        self._idle_since: float | None = None
        self._lock = threading.RLock()
        self._last_status = {}  # slug -> the last status read under the lock (status() without it)
        self._stopped_cond = threading.Condition(self._lock)
        self._update_mutex = threading.Lock()
        self._paused = False
        # The user's "pause background permuter" setting: searches the app starts itself wait (`_held`) and the ones it
        # started stop, so the CPU is free; searches the user started stay.
        self.background_paused = False
        self._held: set[str] = set()
        self._statuses: dict[str, dict] = {}
        self.jobs: dict[str, SimpleNamespace] = {}
        self._running: set[str] = set()
        self.explicit: set[str] = set()
        self._replies: dict[int, queue.Queue] = {}
        self._task_status: dict[int, object] = {}  # task ident -> the app-side callback for its progress
        self._next_id = 0
        self._settings: dict = {}
        self.max_insns = 400
        self.seconds = 60
        self.max_turns = 4
        self._revision = revision()
        self._closed = threading.Event()
        self._watch_started = False

    def _ensure_local(self):
        if self._local is None:
            from .permute import Permuter
            self._local = Permuter(self.net)
            self._local.configure(self._settings)
        return self._local

    def _use_rust_in_app(self, slug: str) -> bool:
        from .permute import rust_worker_eligible
        return rust_worker_eligible(self.net, slug)

    def configure(self, settings: dict) -> None:
        self._settings = dict(settings)
        self.max_insns = max(1, min(100000, int(settings.get("permuter_max_insns", 400))))
        self.seconds = max(1, min(3600, int(settings.get("permuter_seconds", 60))))
        self.max_turns = max(1, min(1000, int(settings.get("permuter_max_turns", 4))))
        with self._lock:
            if self._local is not None:
                self._local.configure(self._settings)
            if self._process is not None:
                self._send("configure", settings=self._settings)

    def _hold(self, agent, fn, *, count_turn=True, seconds=None) -> bool:
        """Permutation is nonexclusive; other parent-side checks retain ordinary leases."""
        return permuter_claims.hold(self.net, agent, fn, self.seconds if seconds is None else seconds,
                                 count_turn=count_turn)

    def _let_go(self, agent, fn) -> None:
        permuter_claims.release(self.net, agent, fn)

    def parent_threads(self, configured) -> int:
        """The app keeps one worker while the child owns the rest of the CPU budget."""
        total = workers.clamp(configured)
        return 1 if self._process is not None else total

    def status(self, slug: str) -> dict | None:
        """The project's permuter status. The project page asks on every refresh; while start, stop or a handoff holds
        the lock (spawning or messaging the worker), the last status answers instead of the page's request workers
        waiting: they waited 10-47 s, behind which every page of the app queued."""
        if not self._lock.acquire(timeout=STATUS_WAIT):
            last = self._last_status.get(slug)
            return None if last is None else dict(last)
        try:
            status = self._status(slug)
        finally:
            self._lock.release()
        if status is None:
            self._last_status.pop(slug, None)
        else:
            self._last_status[slug] = dict(status)
        return status

    def _status(self, slug: str) -> dict | None:
        if slug in self._local_slugs and self._local is not None:
            st = self._local.status(slug)
            if st is not None:
                if self._paused and slug in self._running:
                    return dict(st) | {"state": "update_wait"}
                return st
        if slug in self._statuses:
            return dict(self._statuses[slug])
        if slug in self.jobs:
            state = self.jobs[slug]
            return {name: getattr(state, name) for name in (
                "state", "tried", "variants", "improved", "matched", "current", "started_at", "repairs"
            )} | {"threads": workers.WORKERS}
        return None

    def start(self, slug: str, *, automatic=False):
        if slug in self.net.links:
            return None  # A room member receives its host's matches.
        with self._lock:
            if automatic and self.background_paused and slug not in self.explicit:
                self._held.add(slug)  # started again by set_background_paused(False)
                return None
            self._running.add(slug)
            if not automatic:
                self.explicit.add(slug)
            if self._paused:
                self._statuses[slug] = empty_status("update_wait")
                self.jobs[slug] = SimpleNamespace(state="update_wait")
                return self.jobs[slug]
            if self._use_rust_in_app(slug):
                if slug not in self._local_slugs and self._process is not None and self._process.poll() is None:
                    try:
                        self._send("stop", slug=slug)
                    except NetworkError:
                        pass
                local = self._ensure_local()
                self._local_slugs.add(slug)
                self._statuses.pop(slug, None)
                st = local.start(slug, automatic=automatic)
                if st is not None:
                    self.jobs[slug] = st
                return st
            self._local_slugs.discard(slug)
            self._idle_since = None
            self._ensure()
            self._statuses.setdefault(slug, empty_status("running"))
            self.jobs[slug] = SimpleNamespace(state="running")
            self._send("start", slug=slug)
            return self.jobs[slug]

    def set_background_paused(self, paused: bool) -> None:
        """Pause (or resume) the searches the app starts by itself, as the Settings checkbox does. Pausing stops each
        one that wasn't started by the user and remembers it; resuming starts those again."""
        with self._lock:
            self.background_paused = bool(paused)
            if paused:
                for slug in [s for s in self._running if s not in self.explicit]:
                    self._held.add(slug)
                    self.stop(slug)
                return
            held, self._held = self._held, set()
        for slug in held:
            self.start(slug, automatic=True)

    def stop(self, slug: str) -> None:
        with self._lock:
            self._running.discard(slug)
            self.explicit.discard(slug)
            self._promoting.discard(slug)
            if slug in self._local_slugs and self._local is not None:
                self._local.stop(slug)
            if self._process is not None and self._process.poll() is None:
                self._send("stop", slug=slug)
            elif slug not in self._local_slugs:
                if slug in self._statuses:
                    self._statuses[slug]["state"] = "stopped"
                if slug in self.jobs:
                    self.jobs[slug].state = "stopped"

    def repair_pass(self, slug: str, stop: threading.Event):
        """The cross-game pass waits for its result, while cancellation remains responsive."""
        if slug in self.net.links or stop.is_set():
            return SimpleNamespace(matched=0)
        while self._paused:
            if stop.wait(.1):
                return SimpleNamespace(matched=0)
            if self._closed.is_set():
                raise NetworkError("The permuter worker stopped. Run cross-game checks again.")
        with self._lock:
            self._idle_since = None
            self._ensure()
            self._next_id += 1
            ident = self._next_id
            reply = self._replies[ident] = queue.Queue(maxsize=1)
            from ..repair_feedback import capture_suppressed
            self._send("repair_pass", slug=slug, ident=ident, skip_capture=capture_suppressed())
        cancelled = False
        try:
            while not self._closed.is_set():
                try:
                    result = reply.get(timeout=.2)
                    if "error" in result:
                        raise NetworkError("The permuter worker failed. Check its log and run cross-game checks again.")
                    return SimpleNamespace(matched=result.get("matched", 0))
                except queue.Empty:
                    if stop.is_set() and not cancelled:
                        self._send("cancel", ident=ident)
                        cancelled = True
                    if self._process is None or self._process.poll() is not None:
                        raise NetworkError("The permuter worker stopped. Run cross-game checks again.")
            raise NetworkError("The permuter worker stopped. Run cross-game checks again.")
        finally:
            with self._lock:
                self._replies.pop(ident, None)

    def run_task(self, kind: str, payload: dict, *, stop: threading.Event, on_status=None,
                 promote: threading.Event | None = None):
        """A background pass in the child (maintenance_tasks.TASKS), waiting for its result.

        `on_status` gets the task's progress snapshots; `stop` cancels it there; `promote` (the user asked for it
        now) is passed on once set. Raises maintenance_tasks.Unavailable when the child can't take it (paused for a
        code update, or it can't start), so the caller runs it in the app."""
        from .maintenance_tasks import Unavailable
        if stop.is_set():
            return {}
        with self._lock:
            if self._paused or self._closed.is_set():
                raise Unavailable("the permuter worker is paused")
            self._idle_since = None
            try:
                self._ensure()
            except (OSError, NetworkError) as error:
                raise Unavailable(str(error)) from None
            self._next_id += 1
            ident = self._next_id
            reply = self._replies[ident] = queue.Queue(maxsize=1)
            if on_status is not None:
                self._task_status[ident] = on_status
            self._send("task", ident=ident, kind=kind, payload=payload)
        cancelled = promoted = False
        try:
            while not self._closed.is_set():
                try:
                    message = reply.get(timeout=.2)
                except queue.Empty:
                    if stop.is_set() and not cancelled:
                        self._send("cancel", ident=ident)
                        cancelled = True
                    if promote is not None and promote.is_set() and not promoted:
                        self._send("promote", ident=ident)
                        promoted = True
                    if self._process is None or self._process.poll() is not None:
                        raise NetworkError("The background worker stopped during a pass. It runs again with the next one.")
                    continue
                if "error" in message:
                    if message.get("type") == "Cancelled" or stop.is_set():
                        return {}
                    raise NetworkError(message["error"] if message.get("type") == "NetworkError" else
                                       "A background pass failed in its worker. Check permuter-worker.log; it runs again "
                                       "with the next pass.")
                return message.get("result") or {}
            raise NetworkError("The background worker stopped during a pass. It runs again with the next one.")
        finally:
            with self._lock:
                self._replies.pop(ident, None)
                self._task_status.pop(ident, None)

    def _ensure(self) -> None:
        while self._draining:
            self._stopped_cond.wait()
        if self._closed.is_set():
            raise NetworkError("The permuter worker stopped.")
        if self._process is not None and self._process.poll() is None:
            return
        self._release_claims()
        workers.configure(1)
        db = self.net.store.path
        home = str(self.net.workspace)
        log_path = Path(home) / ".decomp" / "logs" / "permuter-worker.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("ab") as errors:
            process = subprocess.Popen([process_names.python("permuter-worker"), "-m", "decompnet.app.permuter_worker", "--child", db, home],
                                       stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                                       bufsize=0, creationflags=NO_WINDOW, start_new_session=os.name != "nt")
        self._process = deep_memory.watch(process)
        self._idle_since = None
        if not self._watch_started:
            self._watch_started = True
            threading.Thread(target=self._watch, daemon=True, name="permuter-code-watch").start()
        threading.Thread(target=self._read, args=(process,), daemon=True, name="permuter-worker-output").start()
        self._send("configure", settings=self._settings)
        self._send("links", slugs=list(self.net.links))

    def _send(self, action: str, **payload) -> None:
        with self._lock:
            process = self._process
            if process is None or process.poll() is not None or process.stdin is None:
                raise NetworkError("The permuter worker stopped. Start it again from the project page.")
            try:
                process.stdin.write((json.dumps({"action": action, **payload}) + "\n").encode())
                process.stdin.flush()
            except OSError as error:
                raise NetworkError("The permuter worker stopped. Start it again from the project page.") from error

    def _read(self, process: subprocess.Popen) -> None:
        try:
            for line in _lines(process.stdout):
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                with self._lock:
                    if process is not self._process:
                        return
                    if message.get("kind") == "status":
                        self._statuses = {slug: value for slug, value in message["jobs"].items() if slug not in self._local_slugs}
                        child_jobs = {slug: SimpleNamespace(state=value["state"])
                                      for slug, value in self._statuses.items()}
                        local_jobs = {slug: self._local.jobs[slug] for slug in self._local_slugs
                                      if self._local is not None and slug in self._local.jobs}
                        self.jobs = {**child_jobs, **local_jobs}
                        child_running = {slug for slug, state in self._statuses.items()
                                         if state["state"] in ("running", "update_wait")}
                        local_running = {slug for slug, st in local_jobs.items()
                                         if st.state in ("running", "update_wait")}
                        self._running = child_running | local_running
                    elif message.get("kind") == "reply":
                        reply = self._replies.get(message.get("ident"))
                        if reply is not None:
                            reply.put_nowait(message)
                    callback = (self._task_status.get(message.get("ident"))
                                if message.get("kind") == "task_status" else None)
                if callback is not None:
                    try:
                        callback(message.get("fields") or {})  # (outside the lock: it may touch app state)
                    except Exception:
                        log.exception("A background pass's progress could not be shown")
        finally:
            with self._lock:
                if process is self._process:
                    self._process = None
                    self._release_claims()
                    for slug in self._running - self._local_slugs:
                        self._statuses.setdefault(slug, {})["state"] = "stopped"
                        self.jobs.setdefault(slug, SimpleNamespace()).state = "stopped"
                    workers.configure(self._settings.get("worker_threads"))

    def _release_claims(self) -> None:
        # An interrupted child cannot run Permuter._let_go. Only its local
        # permuter identity is cleared; agent and other background claims remain.
        # Skip projects currently running in-app on `self._local` so stopping or
        # restarting the child never drops an active Rust-lane claim.
        agent = self.net.store.one("SELECT id FROM agents WHERE name='permuter' AND origin='local'")
        if not agent:
            return
        local_pids = set()
        for slug in self._local_slugs & self._running:
            row = self.net.store.one("SELECT id FROM projects WHERE slug=?", slug)
            if row:
                local_pids.add(row["id"])
        files = getattr(self.net, "_project_files", None)
        if files is None:
            stores = self.net.project_stores()
        else:
            # Peeks: only a project the permuter holds claims in is opened (each restart opened all 302 of a home).
            stores = [(self.net.project_store(row["id"]), [row["id"]])
                      for row in self.net.store.all("SELECT id FROM projects ORDER BY id")
                      if row["id"] not in local_pids and self.net.peek_project(
                          row["id"], "SELECT 1 AS held FROM claims WHERE agent_id=? LIMIT 1", agent["id"])]
        for store, pids in stores:
            if pids and all(pid in local_pids for pid in pids):
                continue
            with store.tx() as db:
                if local_pids:
                    db.execute(
                        "DELETE FROM claims WHERE agent_id=? AND function_id NOT IN "
                        "(SELECT id FROM functions WHERE project_id IN ("
                        + ",".join("?" for _ in local_pids) + "))",
                        (agent["id"], *local_pids),
                    )
                else:
                    db.execute("DELETE FROM claims WHERE agent_id=?", (agent["id"],))

    def _stop_local(self) -> None:
        with self._lock:
            local = self._local
        if local is None:
            return
        for slug in list(local.jobs):
            local.stop(slug)
        for state in list(local.jobs.values()):
            thread = getattr(state, "thread", None)
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=STOP_SECONDS)

    def _restart(self) -> None:
        with self._update_mutex:
            with self._lock:
                if self._paused or self._closed.is_set() or revision() == self._revision:
                    return
                running = set(self._running) - self._local_slugs
            self._stop_process()
            with self._lock:
                self._statuses.clear()
                for slug in list(self.jobs):
                    if slug not in self._local_slugs:
                        self.jobs.pop(slug, None)
                if running:
                    self._ensure()
                    for slug in running:
                        if slug not in self.net.links:
                            self._send("start", slug=slug)

    @contextmanager
    def code_update(self):
        """Stop the child before its Python files change; restart it after the pull."""
        with self._update_mutex:
            with self._lock:
                if self._replies:
                    raise NetworkError("A cross-game repair pass is using the permuter. Try the update again shortly.")
                self._paused = True
                for slug in self._running:
                    if slug not in self._local_slugs:
                        self._statuses.setdefault(slug, {})["state"] = "update_wait"
                    self.jobs.setdefault(slug, SimpleNamespace()).state = "update_wait"
            try:
                self._stop_local()
                with self._lock:
                    for slug in self._running & self._local_slugs:
                        self.jobs[slug] = SimpleNamespace(state="update_wait")
                self._stop_process()
                yield
            finally:
                with self._lock:
                    self._revision = revision()
                    self._paused = False
                    if self._running and not self._closed.is_set():
                        child_slugs = []
                        for slug in list(self._running):
                            if slug in self.net.links:
                                continue
                            if self._use_rust_in_app(slug):
                                local = self._ensure_local()
                                self._local_slugs.add(slug)
                                self._statuses.pop(slug, None)
                                st = local.start(slug, automatic=slug not in self.explicit)
                                if st is not None:
                                    self.jobs[slug] = st
                            else:
                                self._local_slugs.discard(slug)
                                child_slugs.append(slug)
                        if child_slugs:
                            self._ensure()
                            for slug in child_slugs:
                                self._send("start", slug=slug)

    def _detach_process(self) -> subprocess.Popen | None:
        """Detach `self._process` under `self._lock` and mark it draining so `_ensure()` waits for it to exit."""
        process = self._process
        self._process = None
        self._idle_since = None
        if process is not None:
            self._draining.add(process)
        return process

    def _kill_process_group(self, process: subprocess.Popen, sig: int) -> None:
        if os.name == "nt":
            return
        pid = getattr(process, "pid", None)
        if not isinstance(pid, int) or pid <= 0:
            return
        try:
            if os.getpgid(pid) == pid and pid != os.getpgrp():
                os.killpg(pid, sig)
        except (ProcessLookupError, PermissionError, OSError):
            pass

    def _stop_detached(self, process: subprocess.Popen | None) -> None:
        if process is None:
            return
        try:
            if process.poll() is None and process.stdin is not None:
                process.stdin.write((json.dumps({"action": "shutdown"}) + "\n").encode())
                process.stdin.flush()
            process.wait(timeout=STOP_SECONDS)
        except (OSError, ValueError, subprocess.TimeoutExpired):
            if process.poll() is None:
                self._kill_process_group(process, signal.SIGTERM)
                stop_process_tree(process)
                self._kill_process_group(process, signal.SIGKILL)
        finally:
            for pipe in (getattr(process, "stdin", None), getattr(process, "stdout", None)):
                if pipe is not None:
                    try:
                        pipe.close()
                    except (OSError, ValueError):
                        pass
            with self._lock:
                try:
                    self._draining.discard(process)
                    self._release_claims()
                    if self._process is None and not self._draining:
                        workers.configure(self._settings.get("worker_threads"))
                finally:
                    self._stopped_cond.notify_all()

    def _stop_process(self) -> None:
        with self._lock:
            process = self._detach_process()
        self._stop_detached(process)

    def _promote_eligible(self) -> None:
        """Move child-hosted projects to the in-app Rust scheduler once `rust_worker_eligible` turns true.

        At startup `libdecomprepair_core` may still be building in the background (`native_library.repair_library`),
        so projects that started early land in `py-permuter-worker`. Once the library is ready, promote them to
        `self._local` and shut down `py-permuter-worker` if nothing else needs it.
        """
        if not self._update_mutex.acquire(blocking=False):
            return
        try:
            with self._lock:
                if self._process is None or self._paused or self._closed.is_set() or self._replies:
                    return
                child_slugs = sorted(self._running - self._local_slugs)
            if not child_slugs:
                return
            eligible = [slug for slug in child_slugs
                        if slug not in self.net.links and self._use_rust_in_app(slug)]
            if not eligible:
                return
            detached = None
            to_promote = []
            with self._lock:
                if self._process is None or self._paused or self._closed.is_set() or self._replies:
                    return
                still_eligible = [slug for slug in eligible
                                  if slug in self._running and slug not in self._local_slugs
                                  and slug not in self.net.links]
                if not still_eligible:
                    return
                remaining_child = (self._running - self._local_slugs) - set(still_eligible)
                if not remaining_child:
                    detached = self._detach_process()
                    self._promoting.update(still_eligible)
                    to_promote = still_eligible
                else:
                    local = self._ensure_local()
                    for slug in still_eligible:
                        try:
                            self._send("stop", slug=slug)
                        except NetworkError:
                            pass
                        self._local_slugs.add(slug)
                        self._statuses.pop(slug, None)
                        st = local.start(slug, automatic=slug not in self.explicit)
                        if st is not None:
                            self.jobs[slug] = st
                    log.info("promoted %s from py-permuter-worker to rust-deep-lanes", ", ".join(still_eligible))
                    return
            self._stop_detached(detached)
            with self._lock:
                ready = [slug for slug in to_promote if slug in self._promoting and slug not in self.net.links]
                self._promoting.difference_update(to_promote)
                if ready and not self._closed.is_set() and not self._paused:
                    local = self._ensure_local()
                    for slug in ready:
                        self._running.add(slug)
                        self._local_slugs.add(slug)
                        self._statuses.pop(slug, None)
                        st = local.start(slug, automatic=slug not in self.explicit)
                        if st is not None:
                            self.jobs[slug] = st
                    log.info("promoted %s from py-permuter-worker to rust-deep-lanes and stopped py-permuter-worker",
                             ", ".join(ready))
        finally:
            self._update_mutex.release()

    def _maybe_stop_idle(self) -> None:
        """Shut down `py-permuter-worker` once it has been idle (no child-hosted projects and no in-flight tasks)
        for `IDLE_PROCESS_SECONDS`, freeing its RSS and restoring the parent's worker thread budget."""
        if not self._update_mutex.acquire(blocking=False):
            return
        try:
            detached = None
            with self._lock:
                if self._process is None or self._paused or self._closed.is_set():
                    self._idle_since = None
                    return
                busy = bool(self._replies) or bool(self._running - self._local_slugs) or bool(self._promoting)
                if busy:
                    self._idle_since = None
                    return
                now = time.monotonic()
                if self._idle_since is None:
                    self._idle_since = now
                    return
                if now - self._idle_since < IDLE_PROCESS_SECONDS:
                    return
                detached = self._detach_process()
            log.info("stopping idle py-permuter-worker (no child-hosted projects or active tasks)")
            self._stop_detached(detached)
        finally:
            self._update_mutex.release()

    def _watch(self) -> None:
        state = {"links": None}
        while not self._closed.wait(POLL_SECONDS):
            try:
                self._watch_once(state)
            except Exception:  # noqa: BLE001 - one bad pass must not end the watch
                # An error report: one pass raised (a SystemError from CPython building a tuple) and the thread
                # ended, so the worker stopped getting links, promotions and its idle stop until the app restarted.
                log.exception("permuter watch pass failed; trying again on the next poll")

    def _watch_once(self, state: dict) -> None:
        if edition.DEV:
            current = revision()
            if current != self._revision:
                log.info("permuter code changed; replacing only its worker")
                self._restart()
                self._revision = revision()
        links = tuple(sorted(self.net.links))
        if links != state["links"]:
            state["links"] = links
            with self._lock:
                if self._process is not None:
                    try:
                        self._send("links", slugs=links)
                    except NetworkError:
                        pass
        self._promote_eligible()
        self._maybe_stop_idle()

    def close(self) -> None:
        self._closed.set()
        with self._lock:
            self._stopped_cond.notify_all()
        self._stop_local()
        self._stop_process()
        with self._lock:
            while self._draining:
                self._stopped_cond.wait()


def _worker_logging():
    """Keep stderr diagnostics attributable without touching the JSON stdout protocol."""
    from . import build_info
    logging.basicConfig(level=logging.INFO,
                        format='%(asctime)s %(levelname)s [%(name)s pid=%(process)d %(threadName)s] %(message)s',
                        stream=sys.stderr)
    def uncaught(kind, value, tb):
        if issubclass(kind, SystemExit):return
        log.error('Uncaught permuter worker error', exc_info=(kind, value, tb))
    sys.excepthook = uncaught
    threading.excepthook = lambda args: uncaught(args.exc_type, args.exc_value, args.exc_traceback)
    log.info('Permuter worker starting: %s', build_info.label())


def follow_symbol_edits(net) -> None:
    """Rebuild the worker engine's symbol caches once a project's names change in the app.

    The worker has an engine of its own, and a rename in the app drops only the app's cache. The worker then judged
    the renamed saved C against the old names, so the Deep Permuter stopped with "Resolve the addresses of
    <the new name>" until the worker was replaced."""
    read, seen = getattr(net, "symbols", None), {}
    if read is None:  # an engine with no symbol table has none to refresh
        return

    def symbols(project_id: int):
        store = net.project_store(project_id)
        # (read before the table is built, so a rename during the build is seen by the next call)
        now = (store.read_version("scope_symbols"), store.read_version("naming"))
        if seen.get(project_id) != now:
            seen[project_id] = now
            for cache in ("_syms", "_xrefs", "_asm_names"):
                getattr(net, cache, {}).pop(project_id, None)
        return read(project_id)

    net.symbols = symbols


def child(db_path: str, workspace: str) -> None:
    """Own one engine and its permuter; stdout carries only framed JSON replies."""
    from .engine import RomNetwork
    from .permute import Permuter

    _worker_logging()
    from .. import thread_cpu
    thread_cpu.start_worker('permuter')
    net = RomNetwork(db_path, Path(workspace))
    follow_symbol_edits(net)
    permuter = net.permuter = Permuter(net)
    output_lock = threading.Lock()
    repair_stops: dict[int, threading.Event] = {}
    repair_threads: dict[int, threading.Thread] = {}
    stopped = threading.Event()

    def emit(message):
        with output_lock:
            sys.stdout.write(json.dumps(message) + "\n")
            sys.stdout.flush()

    def snapshot():
        emit({"kind": "status", "jobs": {slug: permuter.status(slug) for slug in list(permuter.jobs)}})

    def heartbeat():
        while not stopped.wait(POLL_SECONDS):
            snapshot()

    threading.Thread(target=heartbeat, daemon=True, name="permuter-status").start()
    task_promotes: dict[int, threading.Event] = {}

    def task(ident, kind, payload, stop, promote):
        from . import maintenance_tasks
        try:
            outcome = maintenance_tasks.run(net, kind, payload, stop, promote,
                                            lambda fields: emit({"kind": "task_status", "ident": ident, "fields": fields}))
            emit({"kind": "reply", "ident": ident, **outcome})
        finally:
            repair_stops.pop(ident, None)
            repair_threads.pop(ident, None)
            task_promotes.pop(ident, None)

    def repair(ident, slug, stop, skip_capture):
        try:
            from ..repair_feedback import without_capture
            with without_capture(skip_capture):
                result = permuter.repair_pass(slug, stop)
            emit({"kind": "reply", "ident": ident, "matched": result.matched})
        except Exception:
            log.exception("permuter worker repair pass failed")
            emit({"kind": "reply", "ident": ident, "error": "repair failed"})
        finally:
            repair_stops.pop(ident, None)
            repair_threads.pop(ident, None)

    try:
        for line in sys.stdin:
            message = json.loads(line)
            action = message["action"]
            if action == "shutdown":
                break
            if action == "configure":
                settings = message["settings"]
                net.progress.matched_rechecks_paused = settings.get("saved_match_rechecks_paused", False)
                permuter.configure(settings)
                try:  # (background passes here keep the app's own CPU limit for maintenance work)
                    from . import maintenance
                    maintenance.configure_cpu(settings.get("maintenance_cpu_percent", 0))
                except ValueError:
                    pass
                workers.configure(max(1, workers.clamp(settings.get("worker_threads")) - 1))
            elif action == "links":
                linked = set(message["slugs"])
                for slug in linked:
                    permuter.stop(slug)
                net.links = {slug: object() for slug in linked}
            elif action == "start":
                permuter.start(message["slug"])
            elif action == "stop":
                permuter.stop(message["slug"])
            elif action == "repair_pass":
                ident = message["ident"]
                stop = repair_stops[ident] = threading.Event()
                thread = threading.Thread(target=repair, args=(ident, message["slug"], stop, message.get("skip_capture") is True), daemon=True)
                repair_threads[ident] = thread
                thread.start()
            elif action == "cancel":
                if stop := repair_stops.get(message["ident"]):
                    stop.set()
            elif action == "task":
                ident = message["ident"]
                stop = repair_stops[ident] = threading.Event()
                promote = task_promotes[ident] = threading.Event()
                thread = threading.Thread(target=task, args=(ident, message["kind"], message.get("payload") or {},
                                                             stop, promote),
                                          daemon=True, name=f"maintenance-{message['kind']}")
                repair_threads[ident] = thread
                thread.start()
            elif action == "promote":
                if promote := task_promotes.get(message["ident"]):
                    promote.set()
            snapshot()
    finally:
        stopped.set()
        for state in list(permuter.jobs.values()):
            state.stop.set()
        for stop in list(repair_stops.values()):
            stop.set()
        # Stop every owner first, then let sessions close their compiler workspaces.
        # Returning with daemon work alive races tempfile finalizers at interpreter exit.
        permuter.join()
        for thread in list(repair_threads.values()):
            thread.join()


if __name__ == "__main__" and len(sys.argv) == 4 and sys.argv[1] == "--child":
    child(sys.argv[2], sys.argv[3])
