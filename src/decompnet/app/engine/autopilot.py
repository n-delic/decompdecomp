"""Autopilot: every open function's machine draft through the judge, in the background, before agents spend a
token; and what happens when a function matches (its twins are tried).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from contextlib import nullcontext
from contextvars import ContextVar
from itertools import chain

from ... import compile_timing, compiler, m2cfix, scoring, seeds, toolchains
from ...candidate_work import trial
from ...network import Agent, NetworkError
from ...project import compiler_for, unknown_compiler_message
from ...repair_feedback import trial as repair_trial
from ...repair_feedback import without_capture
from ..draft_context import candidate_context
from ..purpose_work import Executor

_draft_pipeline=ContextVar('autopilot_draft_pipeline',default=False)

# Autopilots that compile at once, across every project: importing a hundred games started a hundred, three compiles
# each, all fighting for the same cores. The others wait their turn ("queued"), first come first served. Settings'
# "Projects whose Autopilot runs at once" changes it (autopilot_projects): a batch over every project
# (tools/autopilot_all.py --parallel 10) ran two at a time whatever it asked for.
MAX_RUNNING = 2
PROJECTS_LIMIT = 64  # the most the setting takes


class _Slots:
    """A semaphore whose size can change while Autopilots hold it: raising it lets queued ones start at once,
    lowering it lets the running ones finish and starts no more until fewer run."""

    def __init__(self, limit: int):
        self.limit, self.running = limit, 0
        self._changed = threading.Condition()

    def acquire(self, timeout: float) -> bool:
        with self._changed:
            if self._changed.wait_for(lambda: self.running < self.limit, timeout):
                self.running += 1
                return True
            return False

    def release(self) -> None:
        with self._changed:
            self.running -= 1
            self._changed.notify_all()

    def resize(self, limit: int) -> None:
        with self._changed:
            self.limit = limit
            self._changed.notify_all()


_slots = _Slots(MAX_RUNNING)


def running_limit(value) -> int:
    """The setting's value as a count: 1 to PROJECTS_LIMIT, MAX_RUNNING when it is missing or not a number."""
    try:
        return max(1, min(PROJECTS_LIMIT, int(value)))
    except (TypeError, ValueError):
        return MAX_RUNNING


def configure(settings: dict) -> None:
    _slots.resize(running_limit(settings.get("autopilot_projects", MAX_RUNNING)))
QUEUE_POLL_SECONDS = 0.5  # how often a queued one looks for a slot (and whether it was stopped meanwhile)


class AutopilotMixin:
    # Settings' "Autopilot" switch (server.py keeps it): off, nothing matches functions by itself, and that includes
    # the machine drafts' judging (drafts.py), which goes through the same _autopilot_one (#6919).
    autopilot_enabled = True

    def automatic_matching(self, slug: str) -> bool:
        """Whether background work may judge drafts and record matches in this project on its own: the Settings
        switch is on and the user didn't Stop this project's autopilot (Start lifts that)."""
        return bool(self.autopilot_enabled) and slug not in getattr(self, '_autopilot_stopped', ())

    @without_capture()
    def start_autopilot(self, slug: str, workers: int | None = None, *, foreground=False) -> dict:
        """Try every open function's machine draft (m2c, compilable form) through the judge, smallest first, in the
        background unless explicitly requested with foreground=True. Matches are saved before agents spend tokens; drafts that compile
        become the function's best attempt, so agents start from them. Agents and autopilot never collide: a
        function is held only while its draft compiles, and claimed ones are skipped."""
        with self.twins._lock:
            if slug in self.twins.manual_jobs:
                return self.autopilots.get(slug, {})
        stopped = getattr(self, '_autopilot_stopped', None)
        if stopped is not None:
            stopped.discard(slug)
        state = self.autopilots.get(slug)
        if state and state["state"] == "running":
            if foreground:
                state.setdefault('_foreground',threading.Event()).set()
                self.twins.promote(slug)
            return state
        # The stored row, without a saved-file sync: Autopilot judges with synchronize=False and the autosave keeps
        # saved files current, while a sync here held the click 11-43 s on a busy home (worse during a recheck).
        stored = self.project_row(slug, sync=False)
        if missing := self.project_missing(stored):
            raise NetworkError(missing)
        fork = self.fork_slug(slug)
        requested_workers = workers
        automatic_workers = 3 if workers is None else max(1, min(32, workers))
        # Manual ROM runs can use the machine's cores. Imported builds share build
        # directories and retain their existing two-worker safety ceiling.
        width = min(32, os.cpu_count() or 4) if workers is None else automatic_workers
        workers = automatic_workers
        if fork:width = min(width, 2)
        # #118: a project from another tool may name a compiler decompdecomp doesn't have. Say which and where to pick
        # one, rather than failing later as "m2c can't read this project's code" or the registry's list of ids.
        if not fork:
            tc = self.cfg(stored)["compiler"]["toolchain"]
            if not toolchains.known(tc):
                raise NetworkError(unknown_compiler_message(tc))
        # first the twins (identical code to something matched: every project), then machine drafts where m2c reads
        # the code and the project's headers are fit for them (ROM projects; games started from scratch)
        try:
            if fork:  # a GameCube, Wii or DS game started from scratch: its own build judges
                # Candidate preparation can build many units. It runs in the cancellable
                # coordinator after the start request has returned.
                ids = []
                try_one, workers = self.forks.autopilot_one, min(workers, 2)  # each try builds a file: fewer at once
            else:
                if not seeds.available():
                    raise NetworkError("autopilot's drafts need m2c, the draft decompiler: install it in Setup")
                proj = stored
                tc = self.cfg(proj)["compiler"]["toolchain"]
                if not seeds.m2c_target(tc):
                    raise NetworkError("m2c can't read this project's code (no draft decompiler for it yet)")
                ids = [r["id"] for r in self.project_store(proj['id']).all("SELECT id FROM functions WHERE project_id=? AND status='open' AND (size IS NULL OR size > 0) "
                                                       "ORDER BY n_insns, vram", proj["id"])]
                try_one = self._autopilot_one
            no_drafts = ""
        except NetworkError as e:
            ids, try_one, no_drafts = [], None, str(e)
        state = {"state": "running", "total": len(ids), "tried": 0, "matched": 0, "near": 0, "twins": 0,
                 "phase": "queued", "no_drafts": no_drafts, "started_at": time.time(), "stop": threading.Event(),
                 "_finished": threading.Event(), "_workers": requested_workers, "_fork": fork}
        state['_foreground']=threading.Event()
        if foreground:state['_foreground'].set()
        with self.twins._lock:
            current = self.autopilots.get(slug, {})
            if slug in self.twins.manual_jobs or current.get("state") == "running":
                return current
            self.autopilots[slug] = state
            threading.Thread(target=self._autopilot_run, args=(slug, ids, state, (workers, width), try_one),
                             daemon=True, name=f"autopilot-{slug}").start()
        self.cascades.resume(slug)
        return state

    def stop_autopilot(self, slug: str) -> None:
        if not hasattr(self, '_autopilot_stopped'):
            self._autopilot_stopped = set()
        self._autopilot_stopped.add(slug)  # the machine drafts stop judging too (automatic_matching)
        self.cascades.pause(slug)
        self.twins.stop(slug)
        with self.twins._lock:
            if state := self.autopilots.get(slug):
                state["_resume_after_search"] = False
                if state["state"] == "running":
                    state["stop"].set()

    def autopilot_status(self, slug: str) -> dict | None:
        state = self.autopilots.get(slug)
        if state:
            result={k:v for k,v in state.items() if k!='stop' and not k.startswith('_')}
            if state.get("_resume_after_search"):
                result["paused_for_search"] = True
            if timing:=state.get('_timings'):result['timings']=timing.snapshot()
            return result
        last = self.cfg(self._project(slug)).get("autopilot")  # the last run, from before the app restarted
        return {"state": "done", **last} if last else None

    def _autopilot_run(self, slug: str, ids: list[int], state: dict, workers: int, try_one=None) -> None:
        """One project's autopilot, once a slot is free (MAX_RUNNING): until then its phase is "queued". A run the
        user asked for in the foreground (or promoted to it while queued) doesn't wait behind background ones."""
        from .. import maintenance
        foreground = state.setdefault('_foreground', threading.Event())
        acquired = False
        while not state["stop"].is_set() and not foreground.is_set():
            if _slots.acquire(timeout=QUEUE_POLL_SECONDS):
                acquired = True
                break
        stopped_queued = state["stop"].is_set()
        try:
            # while it runs in the foreground, background work in the app yields to it (maintenance.priority)
            with maintenance.foreground(foreground), maintenance.priority(foreground):
                if not self._autopilot_in_worker(slug, [] if stopped_queued else ids, state, workers, try_one):
                    # stopped while queued: recorded as stopped
                    self._autopilot_work(slug, [] if stopped_queued else ids, state, workers, try_one)
        finally:
            if acquired:
                _slots.release()
            if state["state"] == "running":
                state["state"] = "stopped"
            if finished := state.get("_finished"):
                finished.set()

    def _autopilot_in_worker(self, slug, ids, state, workers, try_one) -> bool:
        """The run in a process of its own (autopilot_worker), when it can have one: the usual tries only (a caller's
        own try_one stays here), and not once stopped. False: it runs here."""
        from .. import autopilot_worker
        if state["stop"].is_set() or not autopilot_worker.wanted(self, slug):
            return False
        if try_one is not None and try_one != self._autopilot_one and try_one != self.forks.autopilot_one:
            return False
        try:
            autopilot_worker.run(self, slug, state, workers, ids=ids)
        except autopilot_worker.Unavailable as error:
            logging.getLogger("decompdecomp").warning("Autopilot for %s runs in the app: %s", slug, error)
            return False
        return True

    def _autopilot_work(self, slug, ids, state, workers, try_one):
        from .. import maintenance
        from ..autopilot_timing import Timings, database_reads
        timing=state['_timings']=Timings()
        automatic_workers, width = workers if isinstance(workers, tuple) else (workers, workers)
        background = threading.BoundedSemaphore(automatic_workers)
        agent, _ = self.local_agent("autopilot")
        proj = self._project(slug)
        try_one = try_one or self._autopilot_one
        if state.get('_fork') and not state['stop'].is_set():
            state['phase'] = 'preparing'
            state['candidate_units'] = 0
            def candidate_progress(message, completed=0):
                if message:
                    state['candidate_current'] = ('Compiling the next candidate' if message.startswith('Preparing C candidate:')
                                                  else message)
                state['candidate_units'] += completed
            try:
                ids = self.forks.autopilot_prepare(state['_fork'], all_units=True, stop=state['stop'],
                                                   progress=candidate_progress)
            except (NetworkError, OSError, ValueError) as error:
                if not state['stop'].is_set():
                    state['no_drafts'] = str(error)
                ids = [r['id'] for r in self.project_store(proj['id']).all(
                    "SELECT id FROM functions WHERE project_id=? AND status='open' ORDER BY n_insns, id", proj['id'])]
        state["phase"] = "twins"
        try:  # identical code first: free, and it takes those functions off the drafts' list
            if slug not in self.links and not state["stop"].is_set():  # (a room member's matches come from the host)
                from ..twins import Job
                job = self.twins.full_pass(slug, Job(autopilot=True), foreground_event=state['_foreground'], cancel=state['stop'])
                state["twins"] = job.matched
                state["matched"] += job.matched
        except Exception as e:
            logging.getLogger("decompdecomp").info("autopilot twins: %s", e)
        state["phase"] = "drafts"
        # One metadata read replaces a database round trip for every function.
        open_ids = {r['id'] for r in self.project_store(proj['id']).all(
            "SELECT id FROM functions WHERE project_id=? AND status='open'", proj['id'])}
        ids = [fid for fid in ids if fid in open_ids]
        state["total"] = len(ids)
        # What autopilot will still try, read by the automatic claim (Network._claim_plan, `machine_pending`): helpers
        # take those after everything else while it runs, so a model doesn't spend a claim on a function whose draft
        # the judge would match for free minutes later (both queues go smallest first: they met at the front).
        state["_pending"] = set(ids)

        def one(fid: int) -> None:
            if state["stop"].is_set():
                return
            acquired = False
            while not state['_foreground'].is_set() and not state['stop'].is_set():
                acquired = background.acquire(timeout=.05)
                if acquired:break
            if state['stop'].is_set():
                if acquired:background.release()
                return
            manual = state['_foreground'].is_set()
            try:
                from ...compile_sessions import session
                def check_stop():
                    if state['stop'].is_set():raise NetworkError('Autopilot stopped.')
                with without_capture(), database_reads(), maintenance.foreground(state['_foreground']), session(), compiler.cancellable(check_stop), \
                        compiler._SLOTS.capacity(width) if manual else nullcontext(), \
                        compiler.throughput_slots(manual):
                    outcome = try_one(agent, proj, fid)
            except Exception:  # one odd function must not stop the rest
                outcome = "fail"
            finally:
                if acquired:background.release()
            counter='repair_done' if state['phase']=='repairs' else 'tried'
            with queue_lock:
                state[counter] = state.get(counter,0)+1
                if outcome in ("match", "near"):
                    state[{"match": "matched", "near": "near"}[outcome]] += 1
                    if state['phase']=='repairs' and outcome=='match':
                        state['repair_matched']=state.get('repair_matched',0)+1

        from ..autopilot_claims import Batch
        from ..autopilot_claims import scope as claim_scope
        claim_batch=Batch()
        remaining = iter(ids)
        queue_lock = threading.Lock()
        def lane():
            from ... import m2c_sessions
            from ...compile_sessions import session
            from ..restore_effects import streaming
            from ..trial_bookkeeping import scope as bookkeeping
            # Keep bounded preparation/output caches private to this worker across
            # functions. Session.prepare rechecks exact include bytes on every use.
            with compile_timing.collect(timing,append=True), session(), m2c_sessions.scope(state['_foreground']), streaming(self), bookkeeping(), claim_scope(claim_batch):
                while not state['stop'].is_set():
                    with queue_lock:
                        fid = next(remaining, None)
                        state["_pending"].discard(fid)
                    if fid is None:return
                    token=_draft_pipeline.set(True)
                    try:one(fid)
                    finally:_draft_pipeline.reset(token)
                    from ..restore_effects import checkpoint
                    checkpoint()
        try:
            count = min(len(ids), max(automatic_workers, width))
            if count:
                with Executor(max_workers=count, purpose='Autopilot repair search', project=slug, stop=state['stop'].set) as pool:
                    list(pool.map(lambda _: lane(), range(count)))
                if not state['stop'].is_set() and self.is_rom(proj):
                    proj=self.project_store(proj['id']).one('SELECT * FROM projects WHERE id=?',proj['id'])
                    # Saved-source repair must not hold up the first machine draft
                    # of thousands of other functions. Re-read eligibility afterward.
                    repairs=[row['id'] for row in self.project_store(proj['id']).all(
                        "SELECT id FROM functions WHERE project_id=? AND status='open' AND best_source IS NOT NULL "
                        "AND id IN (SELECT value FROM json_each(?)) ORDER BY n_insns,vram",proj['id'],json.dumps(ids))]
                    state.update(phase='repairs',repair_total=len(repairs),repair_done=0)
                    state["_pending"] = set(repairs)  # (deterministic repairs of saved C come before a model too)
                    remaining=iter(repairs)
                    try_one=self._autopilot_repair_one
                    if repairs:
                        with Executor(max_workers=min(count,len(repairs)),purpose='Autopilot saved-source repair',
                                      project=slug,stop=state['stop'].set) as pool:
                            list(pool.map(lambda _: lane(),range(min(count,len(repairs)))))
        finally:
            state["_pending"] = set()
            state["state"] = "stopped" if state["stop"].is_set() else "done"
            state["finished_at"] = time.time()
            state['timings']=timing.snapshot()
            with self.project_store(proj['id']).tx() as db:
                cfg = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (proj["id"],)).fetchone()["config"])
                cfg["autopilot"] = {k: state.get(k) for k in ("total", "tried", "matched", "near", "twins", "started_at",
                                                              "finished_at", "no_drafts", "repair_total", "repair_done", "repair_matched", "timings")}
                db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))
            drafts = state["matched"] - state.get("twins", 0)
            if drafts:  # (twins announce their own)
                with self.project_store(proj['id']).tx() as db:
                    method='machine drafts and saved-source repairs' if state.get('repair_matched') else 'machine drafts'
                    self._event(db, proj["id"], agent.id, "autopilot",
                                f"{drafts} of {state['tried']} functions matched from {method}")

    def on_improvement(self, proj, function_id: int) -> None:
        from ..restore_effects import defer
        if proj is not None and not defer(self,proj,function_id,matched=False):
            self.cascades.notify(proj, function_id)

    def on_match(self, proj, function_id: int, agent: Agent | None = None, *, after: bool = True) -> None:
        """Its twins get its code, at once. (Not for the full twins pass's own matches while it runs: it tries
        those twins itself.) `after` False: a match an Autopilot worker forwarded while its own twins pass ran
        (autopilot_worker.forward_effects), which is indexed and passed on but not tried on its twins here."""
        if proj is None:
            return
        from ..restore_effects import defer
        if defer(self,proj,function_id,matched=True):return
        from .. import repair_mappings
        repair_mappings.harvest(self.twins, proj, function_id)
        self.twins.index_function(proj, function_id)
        if library := getattr(self, "match_library", None):
            library.capture(proj, function_id)
        self.cascades.notify(proj, function_id)
        if not after or agent is not None and agent.name == "autopilot" and self.twins._full_running(proj["slug"]):
            return
        self.twins.after_match(proj, function_id)
        if any(c["status"] in ("checking", "waiting") for c in self.cfg(proj).get("range_checks", [])):
            self.rangechecks.recheck(proj["slug"])  # a neighbour of a suggested range may have spoken

    @trial
    def try_quietly(self, agent, proj, fn, source: str, before_record=None, *, exact_only=False, synchronize=True) -> dict:
        """Judge a scoped candidate. Exact-only rechecks may supersede a claim after an exact save;
        ordinary autopilot attempts acquire their own short claim. {"matched", "score"}."""
        with self.progress.judging(proj["slug"], **({"synchronize":False} if not synchronize else {})) if hasattr(self, "progress") else nullcontext():
            return AutopilotMixin._try_quietly(self, agent, proj, fn, source, **({'before_record': before_record} if before_record is not None else {}), exact_only=exact_only)

    def _try_quietly(self, agent, proj, fn, source: str, before_record=None, *, exact_only=False) -> dict:
        from ...read_cache import ReadPending
        from ..boundary_repairs import blocked
        try:
            if fn["id"] in blocked(self, proj):
                raise NetworkError("Review this function boundary before starting a local search.")
        except ReadPending as error:
            raise NetworkError(str(error)) from error
        fn = self.project_store(proj['id']).one("SELECT * FROM functions WHERE id=?", fn["id"])
        if fn is None or fn["status"] != "open":
            raise NetworkError("This function is no longer open. Read the updated project before trying another draft.")
        before = fn["best_score"]
        if not exact_only:
            now = time.time()
            store = self.project_store(proj['id'])
            identities = {} if store is self.store else {
                'machine_ids': self._machine_agent_ids(), 'nonexclusive_ids': self._nonexclusive_agent_ids()}
            with store.tx() as db:
                self._expire_claims(db, **identities)
                fn = db.execute("SELECT * FROM functions WHERE id=?", (fn["id"],)).fetchone()
                if fn is None or fn["status"] != "open":
                    raise NetworkError("This function is no longer open. Claim another function.")
                if db.execute("SELECT 1 FROM claims WHERE function_id=?", (fn["id"],)).fetchone():
                    raise NetworkError(f"{fn['name']} is claimed")
                db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fn["id"], agent.id, now, now + 300))
        try:
            ctx = self._context(proj["id"], fn["unit"])
            if exact_only:
                from ..exact_match_inputs import capture
                exact_inputs = capture(self, proj, fn, ctx, source)
            result = self._compile(proj, ctx["header"], source, fn)
            if not result.ok:
                # the compiler's own words: without them a look-alike's miss could only say "it didn't build"
                return {"matched": False, "score": None, "text": result.log}
            cand, verdict, _ = self._evaluate(fn, proj, result.obj)
            if cand is None:
                return {"matched": False, "score": None}
            d = scoring.diff(self._target_obj(fn, proj), cand)
            if verdict is not None:
                d = scoring.DiffResult(0 if verdict else max(1, d.score), d.max_score, d.rows, verdict)
            if exact_only and not d.bytes_match:
                return {"matched":False,"score":d.score}
            self._record(fn, agent, d.score, source, ctx["version"], matched=d.bytes_match,
                         effective_settings=getattr(result, 'effective_settings', None),
                         before_record=before_record, **({"exact_inputs":exact_inputs} if exact_only else {}))
            if (link := self.links.get(proj["slug"])) is not None:
                if d.bytes_match:
                    from .. import deep_room, room_matches
                    evidence = room_matches.packet(self, proj["slug"], fn["name"], source)
                    sent = False
                    if not deep_room.offline(link):
                        try:
                            room_matches.send(link, agent, fn["name"], source, evidence=evidence)
                            sent = True
                        except NetworkError as error:
                            if not deep_room.unavailable(error):
                                raise
                            link.error = str(error)
                    if not sent:
                        room_matches.save(self, proj["slug"], 'client', agent, fn["name"], source, evidence,
                                          link.url + '/' + link.room)
                elif before is None or d.score < before:
                    threading.Thread(target=lambda: self._report(link, agent, fn["name"], source, d.score), daemon=True).start()
            from decomprepair.repair_localisation import bind

            from ...source_lines import mismatches
            locations=bind(source,mismatches(result.obj,fn['name'],d.rows,source,
                filename='func.cpp' if getattr(result,'language','c')=='c++' else 'func.c',arch=proj['arch']))
            from ..compiler_diagnostics import output_fingerprint
            return {"repair_locations":locations,"matched": d.bytes_match, "score": d.score, "max_score": d.max_score,
                    "output_fingerprint":output_fingerprint(result.obj),
                    "percent": d.percent, "rows": self._search_rows(fn,proj,result.obj,d.rows),
                    "candidate_target": cand.code.hex(),
                    "candidate_relocs": json.dumps([(r.offset, r.type, 0) for r in cand.relocs])}
        finally:
            if not exact_only:
                with self.project_store(proj['id']).tx() as db:
                    db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (fn["id"], agent.id))

    def _autopilot_one(self, agent, proj, fid: int, *, retry_draft=False) -> str:
        """match | near | far | fail | skip, for one function's draft. A draft autopilot already judged with the same
        header is skipped: autopilot tries a function again when its draft changed (the background drafter asks it
        to after the header or the compiler changed, app/drafts.py), not to judge the same C twice."""
        with self.progress.judging(proj["slug"], synchronize=False) if hasattr(self, "progress") else nullcontext():
            return AutopilotMixin._autopilot_one_work(self, agent, proj, fid, **({"retry_draft": True} if retry_draft else {}))

    def _autopilot_repair_one(self, agent, proj, fid):
        with self.progress.judging(proj['slug'],synchronize=False) if hasattr(self,'progress') else nullcontext():
            return self._autopilot_one_work(agent,proj,fid,repair_only=True)

    @without_capture()
    def _autopilot_one_work(self, agent, proj, fid: int, *, repair_only=False, retry_draft=False) -> str:
        now = time.time()
        store = self.project_store(proj['id'])
        from .. import autopilot_claims, draft_reports
        if _draft_pipeline.get() and not repair_only and not retry_draft:
            previous = draft_reports.read(self, fid, project_id=proj['id'])
            if previous.get('complete'):
                fn = store.one('SELECT * FROM functions WHERE id=?', fid)
                if fn is None or fn['status'] != 'open':
                    return 'skip'
                ctx = self._context(proj['id'], fn['unit'])
                plan, _, _ = self._draft_plan(fn, proj, ctx=ctx)
                data_asm = '\n'.join(self._jtbl_asm(proj, fn))
                inputs = draft_reports.key(plan, ctx['header'], data_asm, fn)
                if draft_reports.reusable(previous, inputs, compiler_for(self.cfg(proj), fn['vram'], fn)):
                    return 'skip'  # No candidate to judge, so there is no claim to acquire or release.
        identities = autopilot_claims.identities(self,store)
        with compile_timing.phase('claim_write'), store.tx() as db:
            autopilot_claims.expire(self,db,fid,identities)
            fn = db.execute("SELECT * FROM functions WHERE id=?", (fid,)).fetchone()
            if fn is None or fn["status"] != "open" or db.execute("SELECT 1 FROM claims WHERE function_id=?", (fid,)).fetchone():
                return "skip"
            db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fid, agent.id, now, now + 300))
        try:
            from ..return_repair_autopilot import run as return_repair
            if repair_only:
                if return_repair(self,agent,proj,fn):return 'match'
                from ..profile_probe_autopilot import run as profile_probe
                if profile_probe(self,agent,proj,fn):return 'match'
                from ..store_order_autopilot import run as store_order
                return 'match' if store_order(self,agent,proj,fn) else 'skip'
            if not _draft_pipeline.get() and return_repair(self, agent, proj, fn):
                return 'match'
            ctx = self._context(proj["id"], fn["unit"])
            plan, toolchain, context = self._draft_plan(fn, proj, ctx=ctx)
            own = compiler_for(self.cfg(proj), fn["vram"], fn)
            data_asm = "\n".join(self._jtbl_asm(proj, fn))
            from .. import initial_draft_repairs
            input_key = draft_reports.key(plan, ctx['header'], data_asm, fn)
            previous = draft_reports.read(self, fid, project_id=proj['id'])
            if not retry_draft and draft_reports.reusable(previous, input_key, own):
                return 'skip'
            target_asm = self._asm_text(fn, proj)
            # Eligibility is known before any generation. Reuse this exact captured
            # plan and assembly rather than calculating them again inside _seed_for.
            seed = self._seed_for(fn, proj, (plan, toolchain, context, data_asm, target_asm))
            if not seed:
                # Seed preparation may have just recorded a generation failure.
                # Reuse that receipt instead of immediately repeating failed m2c.
                previous = draft_reports.read(self, fid, project_id=proj['id'])
            data_key = hashlib.sha256((data_asm or '').encode()).hexdigest()
            report = {'key': input_key, 'seed_key':plan, 'data_key':data_key, 'repairs': draft_reports.repairs(), 'compiled': False, 'scored': False, 'matched': False, 'trials': 0, 'failures': []}
            from .briefs import DRAFT_NOTE
            prefix = DRAFT_NOTE+'\n'
            seed_row = self.project_store(proj['id']).one('SELECT seed_key FROM functions WHERE id=?',fid)
            if (seed and seed.startswith(prefix) and seed_row and seed_row['seed_key'] == plan
                    and previous.get('data_key',data_key) == data_key):
                draft = seed[len(prefix):].removeprefix(seeds.M2C_MACROS+'\n')
            elif (not retry_draft and previous.get('seed_key') == plan and previous.get('failures')
                    and previous.get('repairs') == draft_reports.repairs()):
                report['failures'] = previous['failures']
                draft = None
            else:
                try:
                    draft = seeds.generate_from_asm(target_asm, fn['name'], toolchain, context, data_asm,
                                                    valid=True, strict=True, timeout=20,
                                                    resolve=lambda symbol: self.symbols(proj['id']).resolve(symbol))
                except seeds.DraftError as error:
                    draft_reports.failure(report, 'generation', 'raw_m2c', error)
                    draft = None
            if not draft:
                report['complete'] = True
                draft_reports.save(self, fid, report, project_id=proj['id'], batch_complete=_draft_pipeline.get())
                return 'fail'
            # (its compiler named in it: the same draft is worth judging again with another compiler)
            note = f"/* machine draft (m2c) for {toolchain} {' '.join(own.get('flags', []))}, tried by autopilot */\n"
            def draft_candidates():
                yield 'raw_m2c', f"{note}{seeds.with_m2c_macros(draft)}\n"
                candidates = []
                from .. import draft_return_type, twin_drafts
                if twin_drafts.enabled(self.cfg(proj)):
                    # a close matched look-alike's C with this function's names (app/twin_drafts.py)
                    candidates += twin_drafts.candidates(self, proj, fn, ctx['header'])
                if draft_return_type.enabled(self.cfg(proj)):
                    from .. import call_evidence
                    try:  # what the callers show (app/call_evidence.py); the function's own exits decide when they can
                        callers = call_evidence.verdict(call_evidence.gather(self, proj, fn, ctx['header']))
                    except Exception:  # noqa: BLE001 - a witness; the draft stage goes on without it
                        callers = None
                    candidates += draft_return_type.candidates(draft, fn['name'], proj['arch'], target_asm, context,
                                                               lambda ctx_text: seeds.generate_from_asm(
                                                                   target_asm, fn['name'], toolchain, ctx_text, data_asm,
                                                                   valid=True, strict=False, timeout=20,
                                                                   resolve=lambda symbol: self.symbols(proj['id']).resolve(symbol)),
                                                               note, callers)
                from .. import call_hints
                if call_hints.enabled(self.cfg(proj)):
                    # recorded real calls of this function, when there are some (app/call_hints.py)
                    hinted = call_hints.saved(self, proj, fn)
                    for family, source in (call_hints.draft_candidates(draft, fn['name'], hinted) if hinted else []):
                        candidates.append((family, f"{note}{seeds.with_m2c_macros(source)}\n"))
                from ..loop_storage_shapes import variants as loop_shapes
                for family,source in loop_shapes(draft,fn['name'],ctx['header'],proj['arch'])[:2]:
                    candidates.append((family,f"{note}{seeds.with_m2c_macros(source)}\n"))
                if (seeds.m2c_target(toolchain) or "").startswith("mips"):
                    # next to m2c's own draft, the same with its usual mistakes undone (m2cfix.py): few lines change
                    refined = m2cfix.refine_draft(draft, fn["name"], target_asm)
                    if refined:
                        candidates.append(('refined_m2c', f"{note}{seeds.with_m2c_macros(refined)}\n"))
                from .. import draft_cleanup
                if draft_cleanup.enabled(self.cfg(proj)):
                    # judged beside the raw draft, which stays the stored seed (app/draft_cleanup.py)
                    for family, source in draft_cleanup.cleaned(draft, fn['name'], proj['arch'], target_asm, ctx['header']):
                        candidates.append((family, f"{note}{seeds.with_m2c_macros(source)}\n"))
                # m2c's untyped fields as members of a record per pointer: beat every other candidate on 13 of 60
                # drafts of one N64 game's matched functions, 2 of them exact
                from decomprepair import m2c_field_record_view
                for family, source in m2c_field_record_view.variants(draft, fn['name'])[:1]:
                    candidates.append((family, f"{note}{seeds.with_m2c_macros(source)}\n"))
                from ..capture_followup_repairs import callee_evidence
                from ..recent_capture_repairs import variants as captured_variants
                known_callees=callee_evidence(self,proj,fn,draft)
                for family,source in captured_variants(draft,fn['name'],'mips' if (seeds.m2c_target(toolchain) or '').startswith('mips') else '',target_asm,ctx['header'],known_callees):
                    if family in ('overlay_callee_alias','argument_home_slot','untouched_argument_forwarding'):
                        candidates.append((family,f"{note}{seeds.with_m2c_macros(source)}\n"))
                from .. import cheap_draft_repairs
                if cheap_draft_repairs.enabled(self.cfg(proj)):
                    # the families that matched drafts in seconds of search, now before an agent's turns (app/cheap_draft_repairs.py)
                    from .. import switch_tables
                    try:  # the target's jump tables, which gate the case-copy candidates
                        tables = switch_tables.read(self, proj, fn)
                    except Exception:  # noqa: BLE001 - a witness; the draft stage goes on without it
                        tables = []
                    for family, source in cheap_draft_repairs.variants(draft, fn['name'], proj['arch'], target_asm, ctx['header'],
                                                                       own.get('flags', []), tables):
                        candidates.append((family, f"{note}{seeds.with_m2c_macros(source)}\n"))
                for canonical in (False,True):
                    if array := m2cfix.stack_array(draft,fn['name'],canonical):
                        family = 'stack_array_indexed' if canonical else 'stack_array'
                        candidates.append((family, f"{note}{seeds.with_m2c_macros(array)}\n"))
                yield from candidates
            def local_candidates():
                # Lazy fallback: successful normal drafts never pay for another m2c invocation.
                # Imported projects use their file-context drafting route; forwarding their saved
                # declarations here remains planned (ROADMAP).
                if not fn['best_source']:
                    return
                roots = self._current_names(proj, seeds.asm_names(fn['asm'] or ''))
                alternative = candidate_context(ctx['header'], fn['best_source'], roots, fn['name'])
                if not alternative:
                    return
                try:
                    local = seeds.generate_from_asm(self._asm_text(fn, proj), fn['name'], toolchain,
                                                   alternative, data_asm, valid=True, strict=True,
                                                   resolve=lambda symbol: self.symbols(proj['id']).resolve(symbol))
                except seeds.DraftError:
                    return
                if not local:
                    return
                yield 'local_context_m2c', f"{note}{seeds.with_m2c_macros(local)}\n"
                if (seeds.m2c_target(toolchain) or '').startswith('mips'):
                    refined = m2cfix.refine_draft(local, fn['name'], fn['asm'] or '')
                    if refined and refined != local:
                        yield 'local_context_refined', f"{note}{seeds.with_m2c_macros(refined)}\n"

            def recovery_candidates():
                if report['compiled']:
                    return
                for index, (family, source) in enumerate(initial_draft_repairs.recovery_drafts(
                        draft, fn['name'], target_asm, proj['arch'], toolchain, context, data_asm, report)):
                    if report['compiled'] or index >= 6:
                        return
                    yield family, f"{note}{seeds.with_m2c_macros(source)}\n"

            def error_driven_candidates():
                if report['compiled']:
                    return
                from .. import compile_error_repair
                yield from compile_error_repair.candidates(lambda text: self._compile(proj, ctx['header'], text, fn),
                                                           f"{note}{seeds.with_m2c_macros(draft)}\n")

            from decomprepair.compiler_shape_repairs import machine_draft_copies
            from decomprepair.narrow_store_repairs import machine_drafts as narrow_drafts

            from .. import native_draft_judge
            from ..carrier_sequence_repairs import machine_drafts as carrier_drafts
            outcomes, seen = [], set()
            primary_stream = carrier_drafts(narrow_drafts(machine_draft_copies(chain(draft_candidates(), local_candidates()), fn['name'], ctx['header']), fn['name'], ctx['header'], proj['arch']), fn['name'], ctx['header'], proj['arch'])
            screened, primary_pulled, screened_seen = native_draft_judge.screen_stream(self, proj, fn, primary_stream)

            if screened is not None:
                seen.update(screened_seen)
                to_verify = []
                if screened['exact'] is not None:
                    to_verify.append(screened['exact'])
                    to_verify.extend(screened['declined'])
                else:
                    if screened['best'] is not None:
                        win_family, win_source, win_score = screened['best']
                        if fn['best_score'] is None or win_score < fn['best_score']:
                            to_verify.append((win_family, win_source))
                        else:
                            max_score = max(1, fn['n_insns'] or 0) * scoring.PENALTY_INSERTION
                            percent = max(0.0, 100.0 * (1.0 - win_score / max_score))
                            outcomes.append("near" if percent >= 90 else "far")
                    to_verify.extend(screened['declined'])
                    if screened['scored_count'] == 0 and not to_verify and primary_pulled:
                        to_verify.append(primary_pulled[0])
                report['trials'] += max(0, screened['trials'] - len(to_verify))
                if screened['scored_count'] > 0:
                    report['compiled'] = True
                    report['scored'] = True
                if not to_verify and screened['scored_count'] == 0:
                    outcomes.append("fail")

                def _tail():
                    for family, source in chain(recovery_candidates(), error_driven_candidates()):
                        if source in seen:
                            continue
                        seen.add(source)
                        yield family, source

                judge_iter = chain(to_verify, _tail())
            else:
                def _lazy_all():
                    for family, source in chain(primary_pulled, primary_stream, recovery_candidates(), error_driven_candidates()):
                        if source in seen:
                            continue
                        seen.add(source)
                        yield family, source

                judge_iter = _lazy_all()

            for family, source in judge_iter:
                result = self._compile(proj, ctx["header"], source, fn)
                report['trials'] += 1
                if not result.ok:
                    draft_reports.failure(report, 'compiler', family, result.log)
                else:
                    report['compiled'] = True
                    report['family'] = family
                    report['compiled_source'] = source
                from .judging import search_evaluation
                with search_evaluation():
                    cand, verdict, _ = self._evaluate(fn, proj, result.obj) if result.ok else (None, None, None)
                if cand is None:
                    if result.ok:
                        draft_reports.failure(report, 'link', family, 'Compiled C could not be evaluated against this target; review its symbols and data mapping.')
                    outcomes.append("fail")
                    continue
                with compile_timing.phase('scoring'):
                    if verdict is True:
                        # The full linker already proved exactness. Autopilot consumes
                        # no instruction rows; interactive evaluation still builds them.
                        d=scoring.DiffResult(0,max(1,fn['n_insns'] or 0)*scoring.PENALTY_INSERTION,[],True)
                        compile_timing.add('exact_score_skips',1)
                    else:
                        d = scoring.diff(self._target_obj(fn, proj), cand)
                        if verdict is not None:
                            d = scoring.DiffResult(max(1, d.score), d.max_score, d.rows, verdict)
                # Keep the generating path visible: an already automatic match need not be mistaken
                # for an unimplemented agent repair when this record is reviewed later.
                with compile_timing.phase('publication'), repair_trial({'kind': 'machine draft', 'family': family}):
                    self._record(fn, agent, d.score, source, ctx["version"], matched=d.bytes_match,
                                 effective_settings=getattr(result, 'effective_settings', None))
                report['scored'] = True
                report['matched'] = d.bytes_match
                report.pop('compiled_source', None)  # scored source is already retained in attempts
                outcomes.append("match" if d.bytes_match else "near" if d.percent >= 90 else "far")
                if d.bytes_match:
                    break
            report['complete'] = True
            draft_reports.save(self, fid, report, project_id=proj['id'], batch_complete=_draft_pipeline.get())
            if not _draft_pipeline.get():
                fresh = store.one('SELECT * FROM functions WHERE id=? AND project_id=?',fid,proj['id'])
                if fresh is not None and fresh['status'] == 'open' and fresh['best_source'] != fn['best_source'] and return_repair(self, agent, proj, fresh):
                    return 'match'
            return min(outcomes or ['fail'], key=("match", "near", "far", "skip", "fail").index)
        finally:
            with compile_timing.phase('claim_write'), self.project_store(proj['id']).tx() as db:
                db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (fid, agent.id))
