"""Background passes run in the permuter worker's process instead of the app's.

The app is one Python process whose threads share an interpreter lock with the event loop, the window's requests
and the agents' tool calls. The thread CPU report (thread_cpu.py) of a live app put its automatic passes at about
55% of the app's processor time: the twins full pass (another release's code, matched-source reuse, similar
functions, near-match repairs) and the CPU repair handoff after an agent releases a function. They read the
databases, compile and record attempts through the ordinary judge, and need nothing the app keeps in memory, so the
permuter worker (permuter_worker.py), which already owns a whole engine on the same databases, runs them.

The app keeps what the window and the agents see: the twins Job (its phase, counts, Stop and the user's "do it
now" promotion) and the job log of a repair handoff. The worker sends their progress once a second and the app
copies it onto them. When no worker can answer (DECOMP_MAINTENANCE_WORKER=0, a coordination engine without one, a
code update pausing it) the pass runs in the app as it always did.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from contextlib import contextmanager

from ..network import NetworkError

log = logging.getLogger("decompdecomp")
STATUS_SECONDS = 1.0


class Unavailable(Exception):
    """No worker can run the task: run it in the app instead."""


def enabled() -> bool:
    return os.environ.get("DECOMP_MAINTENANCE_WORKER", "").strip() != "0"


def donor_options(workers=0, maximum=False, compile_slots=0):
    """The user's CPU settings for a search of other games: parallel donor workers (0 = automatic), all-cores mode,
    and concurrent compiles shared by those workers (0 = automatic)."""
    if isinstance(workers, bool) or not isinstance(workers, int) or not 0 <= workers <= 256:
        raise NetworkError('Choose 1–256 parallel workers, or leave blank for automatic.')
    if not isinstance(maximum, bool):
        raise NetworkError('Maximum throughput must be true or false.')
    if isinstance(compile_slots, bool) or not isinstance(compile_slots, int) or not 0 <= compile_slots <= 256:
        raise NetworkError('Choose 1–256 concurrent compiles, or leave blank for automatic.')
    return workers, maximum, compile_slots


def worker_of(net):
    """The app's permuter worker, when background passes may run in it."""
    from .permuter_worker import PermuterWorker
    worker = getattr(net, "permuter", None)
    return worker if enabled() and isinstance(worker, PermuterWorker) else None


@contextmanager
def _isolated_worker(net):
    """A dedicated PermuterWorker subprocess with its own Python GIL for one heavy search, closed when done."""
    if worker_of(net) is None:
        yield None
        return
    from .permuter_worker import PermuterWorker
    worker = PermuterWorker(net)
    try:
        yield worker
    finally:
        worker.close()


def job_fields(job) -> dict:
    """A job's plain fields (what the window reads), without its events, callbacks or anything not JSON."""
    fields = {}
    for name, value in vars(job).items():
        if name.startswith("_") or isinstance(value, threading.Event) or callable(value):
            continue
        try:
            json.dumps(value)
        except (TypeError, ValueError):
            continue
        fields[name] = value
    return fields


def apply_fields(job, fields: dict) -> None:
    """Copy a worker's snapshot onto the app's job; the app's own events stay as they are."""
    previous = getattr(job, "progress", None)
    for name, value in fields.items():
        if not isinstance(getattr(job, name, None), threading.Event):
            setattr(job, name, value)
    if (callback := getattr(job, "cross_report", None)) and fields.get("progress") not in (None, previous):
        try:
            callback(fields["progress"])
        except Exception:
            log.exception("A cross-game progress callback failed")


# ------------------------------------------------------------------------------------------------- the app's side
def full_pass(twins, slug: str, job):
    """Twins._execute_full_pass in the worker, its progress mirrored onto `job`; Unavailable to run it here."""
    worker = worker_of(twins.net)
    if worker is None:
        raise Unavailable("no worker")
    from .cross_game_progress import report
    try:
        twins.order(slug, job)  # (seconds, this project only: starting agents wait for it, so it stays here)
    except Exception:
        job.ordered.set()
        raise
    report(job, "Preparing reusable-code search")
    try:
        result = worker.run_task("full_pass", {"slug": slug, "foreground": job.foreground.is_set(), "autopilot": job.autopilot},
                                 stop=job.stop, promote=job.foreground,
                                 on_status=lambda fields: apply_fields(job, fields))
        apply_fields(job, result)
    finally:
        job.ordered.set()
        if job.state == "running":
            job.state = "stopped" if job.stop.is_set() else "done"
        twins.net.cascades.wake()
    return job


def cross_game(net, slug, job, log_):
    """Run explicit donor search in its own subprocess (own GIL), keeping its progress and Stop in the app."""
    # Only the room host process has the in-memory room and peer state.
    use_worker = not net.links and slug not in net.rooms
    log_('Checking eligible donor candidates. Stop at any time; verified results are saved.')
    if use_worker:
        with _isolated_worker(net) as worker:
            if worker is not None:
                try:
                    result = _cross_game_in_worker(worker, slug, job, log_)
                    if discovery := result.pop('discovery', None):
                        pid, snapshot = discovery
                        snapshot['hints'] = {int(fid): hints for fid, hints in snapshot['hints'].items()}
                        if not hasattr(net.twins, '_shared_discovery'):
                            net.twins._shared_discovery = {}
                        net.twins._shared_discovery[pid] = snapshot
                except Unavailable:
                    result = _search_cross_game(net, slug, job)
            else:
                result = _search_cross_game(net, slug, job)
    else:
        result = _search_cross_game(net, slug, job)
    log_.check_cancel()
    log_(f"Search complete. {result['matched']} verified matches · "
         f"{result['improved']} partial improvements · {result['tried']} checks.")
    return result


WORKER_RESTARTS = 3


def _cross_game_in_worker(worker, slug, job, log_):
    """The worker's donor search, restarted when its process dies mid-pass.

    A crashed or recycled worker used to end the user's search with "The background worker stopped during a pass";
    verified results and rejected candidates are saved, so a restart carries on where it stopped. After repeated
    deaths the search runs in the app instead (Unavailable), so it never just stops."""
    for attempt in range(WORKER_RESTARTS + 1):
        try:
            payload = {"slug": slug, "workers": getattr(job, "donor_workers", 0),
                       "maximum": getattr(job, "donor_maximum", False),
                       "compile_slots": getattr(job, "donor_compile_slots", 0),
                       "donor_slug": getattr(job, "donor_slug", "")}
            return worker.run_task("cross_game", payload, stop=job.stop,
                                   on_status=lambda fields: apply_fields(job, fields))
        except NetworkError as error:
            if job.stop.is_set():
                return {"matched": 0, "improved": 0, "tried": 0}
            log.warning("cross-game search: worker failed (%s), attempt %d", error, attempt + 1)
            if attempt < WORKER_RESTARTS:
                log_("The background worker stopped; restarting the search where it left off.")
    raise Unavailable("the worker kept stopping")


def _search_cross_game(net, slug, job):
    from ..compile_sessions import session
    from . import free_candidates, named_donors, similar_phase
    from .cross_game_progress import report

    free_candidates.budget(job, seconds=float("inf"), attempts=float("inf"))
    job.cross_exhaustive = True
    job.cross_started = time.monotonic()
    job.cross_attempt_start = time.time()
    job.cross_seconds = 0
    job.partial_limit = float("inf")
    report(job, 'Reading saved transfer results')
    before = net.twins.cross_game_results(slug)['counts'].get('improved', 0)
    with session():
        matched = net.twins.across_games(slug, job)
        if not job.stop.is_set():
            report(job, 'Checking same-name verified source')
            matched += named_donors.run(net.twins, slug, job)
        if not job.stop.is_set():
            report(job, 'Checking similar verified source')
            matched += similar_phase.run(net.twins, slug, job)
    improved = net.twins.cross_game_results(slug)['counts'].get('improved', 0) - before
    report(job, 'Search stopped' if job.stop.is_set() else 'Donor search complete')
    return {'matched': matched, 'improved': improved, 'tried': job.cross_tried}


def library_sweep(net, job, log_):
    """library_sweep.run (identical code from other games, every game) in its own subprocess (own GIL), its
    progress and Stop in the app; in the app when no worker can take it or a room is open."""
    use_worker = not net.links and not net.rooms
    log_('Trying verified code from your other games on identical functions in every game. '
         'Stop at any time; verified matches are saved.')
    result = None
    if use_worker:
        with _isolated_worker(net) as worker:
            if worker is not None:
                payload = {"workers": getattr(job, "donor_workers", 0), "maximum": getattr(job, "donor_maximum", False),
                           "compile_slots": getattr(job, "donor_compile_slots", 0)}
                try:
                    result = worker.run_task("library_sweep", payload, stop=job.stop,
                                             on_status=lambda fields: apply_fields(job, fields))
                except Unavailable:
                    result = None
                except NetworkError as error:
                    if job.stop.is_set():
                        result = {"matched": 0, "tried": 0, "skipped": 0, "functions": 0, "games": [], "projects": 0}
                    else:
                        log.warning("identical-code sweep: worker failed (%s); running it in the app", error)
    if result is None:
        from . import library_sweep as sweep
        result = sweep.run(net, job)
    log_.check_cancel()
    log_(f"Done. {result['matched']} verified matches in {len(result['games'])} games · {result['tried']} compiled · "
         f"{result['skipped']} already tried · {result['functions']} functions had identical code elsewhere.")
    return result


def deep_run(net, slug: str, name: str, minutes, variants, log_, *, maximum_seconds=None, parallel_claims=None):
    """deep_permuter.run in the worker, its lines and progress written to `log_`; Unavailable to run it here."""
    worker = worker_of(net)
    if worker is None:
        raise Unavailable("no worker")
    stop = getattr(log_, "cancel_event", None) or threading.Event()

    def status(fields):
        if "line" in fields:
            log_(fields["line"])
        if "progress" in fields and hasattr(log_, "progress"):
            log_.progress(fields["progress"])

    payload = {"slug": slug, "name": name, "minutes": minutes, "variants": variants,
               "maximum_seconds": maximum_seconds, "parallel_claims": parallel_claims}
    watcher = None
    if not hasattr(log_, "cancel_event") and hasattr(log_, "check_cancel"):
        # A job log without an event: notice its Stop by asking it, as deep_permuter would.
        def watch():
            while not stop.is_set():
                try:
                    log_.check_cancel()
                except Exception:
                    stop.set()
                    return
                time.sleep(.2)
        watcher = threading.Thread(target=watch, daemon=True, name="repair-handoff-cancel")
        watcher.start()
    try:
        result = worker.run_task("deep_run", payload, stop=stop, on_status=status)
    finally:
        if watcher is not None:
            stop.set()
    if hasattr(log_, "check_cancel"):
        log_.check_cancel()  # (stopped: say so as the in-app run would)
    return result


# ---------------------------------------------------------------------------------------------- the worker's side
def _ticker(stop: threading.Event, done: threading.Event, send):
    def tick():
        while not done.wait(STATUS_SECONDS):
            send()
    thread = threading.Thread(target=tick, daemon=True, name="maintenance-task-status")
    thread.start()
    return thread


def _run_full_pass(net, payload, stop, promote, status):
    from ..repair_feedback import without_capture
    from . import maintenance
    from .twins import Job
    job = Job(autopilot=payload.get("autopilot") is True)
    job.stop = stop
    job.foreground = promote
    job.ordered.set()  # (the app ordered the claims before asking)
    if payload.get("foreground"):
        job.promote()
    done = threading.Event()
    _ticker(stop, done, lambda: status(job_fields(job)))
    try:
        with maintenance.foreground(job.foreground), maintenance.slot(stop) as ready:
            if ready:
                with without_capture(job.autopilot):
                    net.twins._execute_full_pass(payload["slug"], job)
            else:
                job.state = "stopped"
    finally:
        done.set()
    return job_fields(job)


def _run_cross_game(net, payload, stop, promote, status):
    from . import deep_lanes, maintenance
    from .twins import Job

    job = Job(stop=stop, foreground=promote)
    job.promote()
    job._parallel_donors = deep_lanes.enabled()
    job.donor_workers, job.donor_maximum, job.donor_compile_slots = donor_options(
        payload.get("workers", 0), bool(payload.get("maximum", False)), payload.get("compile_slots", 0))
    job.donor_slug = str(payload.get("donor_slug") or "").strip()
    done = threading.Event()
    _ticker(stop, done, lambda: status({"progress": job.progress}))
    try:
        with maintenance.foreground(job.foreground):
            slug = payload["slug"]
            result = _search_cross_game(net, slug, job)
            with net.progress.view():
                pid = net.project_row(slug)['id']
            if snapshot := getattr(net.twins, '_shared_discovery', {}).get(pid):
                result['discovery'] = (pid, snapshot)
        status({"progress": job.progress})
        return result
    finally:
        done.set()


def _run_library_sweep(net, payload, stop, promote, status):
    from . import deep_lanes, maintenance
    from . import library_sweep as sweep
    from .twins import Job

    job = Job(stop=stop, foreground=promote)
    job.promote()
    job._parallel_donors = deep_lanes.enabled()
    job.donor_workers, job.donor_maximum, job.donor_compile_slots = donor_options(
        payload.get("workers", 0), bool(payload.get("maximum", False)), payload.get("compile_slots", 0))
    job.donor_slug = str(payload.get("donor_slug") or "").strip()
    done = threading.Event()
    _ticker(stop, done, lambda: status(_sweep_fields(job)))
    try:
        with maintenance.foreground(job.foreground):
            result = sweep.run(net, job)
        status(_sweep_fields(job))
        return result
    finally:
        done.set()


def _sweep_fields(job):
    return {"progress": job.progress, **{name: getattr(job, name, 0) for name in
                                          ("cross_matched", "cross_tried", "cross_cached", "cross_indexed")}}


class _TaskLog:
    """What deep_permuter.run needs of a job log, sending its lines and progress to the app."""

    def __init__(self, stop, status, maximum_seconds, parallel_claims):
        self.cancel_event = stop
        self._status = status
        if maximum_seconds is not None:
            self.maximum_seconds = maximum_seconds
        if parallel_claims is not None:
            self.parallel_claims = parallel_claims

    def __call__(self, line):
        self.check_cancel()
        self._status({"line": str(line)})

    def progress(self, value):
        self.check_cancel()
        self._status({"progress": dict(value)})

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise RuntimeError("Cancelled")


def _run_deep(net, payload, stop, promote, status):
    from . import deep_permuter
    task_log = _TaskLog(stop, status, payload.get("maximum_seconds"), payload.get("parallel_claims"))
    result = deep_permuter.run(net, payload["slug"], payload["name"], payload["minutes"], payload["variants"], task_log)
    return json.loads(json.dumps(result, default=str))


TASKS = {"full_pass": _run_full_pass, "deep_run": _run_deep, "cross_game": _run_cross_game,
         "library_sweep": _run_library_sweep}


def run(net, kind, payload, stop, promote, status) -> dict:
    """Run one task in the worker: {"result": ...}, or {"error": message, "type": the error's kind}."""
    try:
        return {"result": TASKS[kind](net, payload, stop, promote, status)}
    except NetworkError as error:
        return {"error": str(error), "type": "NetworkError"}
    except Exception as error:
        if stop.is_set():
            return {"error": "Cancelled", "type": "Cancelled"}
        log.exception("maintenance task %s failed in the worker", kind)
        return {"error": f"{type(error).__name__}: {error}", "type": "Error"}
