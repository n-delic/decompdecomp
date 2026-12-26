"""Autopilot: every open function's machine draft through the judge, in the background, before agents spend a
token; and what happens when a function matches (its twins are tried).
"""

from __future__ import annotations

import json
import logging
import threading
import time

from ... import scoring, seeds, toolchains
from ...network import Agent, NetworkError
from ...project import compiler_for, unknown_compiler_message

# Autopilots that compile at once, across every project: importing a hundred games started a hundred, three compiles
# each, all fighting for the same cores. The others wait their turn ("queued"), first come first served.
MAX_RUNNING = 2
_slots = threading.Semaphore(MAX_RUNNING)
QUEUE_POLL_SECONDS = 0.5  # how often a queued one looks for a slot (and whether it was stopped meanwhile)


class AutopilotMixin:
    def start_autopilot(self, slug: str, workers: int = 3) -> dict:
        """Try every open function's machine draft (m2c, compilable form) through the judge, smallest first, in the
        background. Whatever already matches is saved before any agent spends a token on it; drafts that compile
        become the function's best attempt, so agents start from them. Agents and autopilot never collide: a
        function is held only while its draft compiles, and claimed ones are skipped."""
        state = self.autopilots.get(slug)
        if state and state["state"] == "running":
            return state
        if missing := self.project_missing(self._project(slug)):
            raise NetworkError(missing)
        fork = self.fork_slug(slug)
        # #118: a project from another tool may name a compiler decompdecomp doesn't have. Say which and where to pick
        # one, rather than failing later as "m2c can't read this project's code" or the registry's list of ids.
        if not fork:
            tc = self.cfg(self._project(slug))["compiler"]["toolchain"]
            if not toolchains.known(tc):
                raise NetworkError(unknown_compiler_message(tc))
        # first the twins (identical code to something matched: every project), then machine drafts where m2c reads
        # the code and the project's headers are fit for them (ROM projects; games started from scratch)
        try:
            if fork:  # a GameCube, Wii or DS game started from scratch: its own build judges
                ids = self.forks.autopilot_prepare(fork)
                try_one, workers = self.forks.autopilot_one, min(workers, 2)  # each try builds a file: fewer at once
            else:
                proj = self._project(slug)
                console = self.console(proj)
                if console.draft_provider:
                    if not console.drafts_ready():
                        raise NetworkError(console.draft_help())
                elif not seeds.available():
                    raise NetworkError("autopilot's drafts need m2c, the draft decompiler: install it in Setup")
                tc = self.cfg(proj)["compiler"]["toolchain"]
                if not console.draft_provider and not seeds.m2c_target(tc):
                    raise NetworkError("m2c can't read this project's code (no draft decompiler for it yet)")
                ids = [r["id"] for r in self.store.all(
                    "SELECT id FROM functions WHERE project_id=? AND status='open' "
                    "AND (size IS NULL OR size > 0) ORDER BY n_insns, vram", proj["id"])]
                try_one = self._autopilot_one
            no_drafts = ""
        except NetworkError as e:
            ids, try_one, no_drafts = [], None, str(e)
        state = {"state": "running", "total": len(ids), "tried": 0, "matched": 0, "near": 0, "failed": 0, "twins": 0,
                 "phase": "queued", "no_drafts": no_drafts, "started_at": time.time(), "stop": threading.Event()}
        self.autopilots[slug] = state
        threading.Thread(target=self._autopilot_run, args=(slug, ids, state, workers, try_one),
                         daemon=True, name=f"autopilot-{slug}").start()
        return state

    def stop_autopilot(self, slug: str) -> None:
        if (state := self.autopilots.get(slug)) and state["state"] == "running":
            state["stop"].set()

    def autopilot_status(self, slug: str) -> dict | None:
        state = self.autopilots.get(slug)
        if state:
            return {k: v for k, v in state.items() if k != "stop"}
        last = self.cfg(self._project(slug)).get("autopilot")  # the last run, from before the app restarted
        return {"state": "done", **last} if last else None

    def _autopilot_run(self, slug: str, ids: list[int], state: dict, workers: int, try_one=None) -> None:
        """One project's autopilot, once a slot is free (MAX_RUNNING): until then its phase is "queued"."""
        while not _slots.acquire(timeout=QUEUE_POLL_SECONDS):
            if state["stop"].is_set():
                break
        else:
            try:
                self._autopilot_work(slug, ids, state, workers, try_one)
            finally:
                _slots.release()
            return
        self._autopilot_work(slug, [], state, workers, try_one)  # stopped while queued: recorded as stopped

    def _autopilot_work(self, slug: str, ids: list[int], state: dict, workers: int, try_one=None) -> None:
        from concurrent.futures import ThreadPoolExecutor

        agent, _ = self.local_agent("autopilot")
        proj = self._project(slug)
        try_one = try_one or self._autopilot_one
        state["phase"] = "twins"
        try:  # identical code first: free, and it takes those functions off the drafts' list
            if slug not in self.links and not state["stop"].is_set():  # (a room member's matches come from the host)
                job = self.twins.full_pass(slug)
                state["twins"] = job.matched
                state["matched"] += job.matched
        except Exception as e:
            logging.getLogger("decompdecomp").info("autopilot twins: %s", e)
        state["phase"] = "drafts"
        ids = [fid for fid in ids if (r := self.store.one("SELECT status FROM functions WHERE id=?", fid)) and r["status"] == "open"]
        state["total"] = len(ids)

        def one(fid: int) -> None:
            if state["stop"].is_set():
                return
            try:
                outcome = try_one(agent, proj, fid)
            except Exception as error:  # one odd function must not stop the rest; keep the reason visible
                logging.getLogger("decompdecomp").info("autopilot draft %s failed: %s", fid, error)
                state["error"] = str(error)[:1000]
                outcome = "fail"
            state["tried"] += 1
            state["failed"] += outcome == "fail"
            if outcome in ("match", "near"):
                state[{"match": "matched", "near": "near"}[outcome]] += 1

        try:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                list(pool.map(one, ids))
        finally:
            state["state"] = "stopped" if state["stop"].is_set() else "done"
            state["finished_at"] = time.time()
            with self.store.tx() as db:
                cfg = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (proj["id"],)).fetchone()["config"])
                cfg["autopilot"] = {k: state.get(k) for k in ("total", "tried", "matched", "near", "twins", "started_at",
                                                              "finished_at", "no_drafts", "drafted", "compiled", "failed", "error")}
                db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))
            drafts = state["matched"] - state.get("twins", 0)
            if drafts:  # (twins announce their own)
                with self.store.tx() as db:
                    self._event(db, proj["id"], agent.id, "autopilot",
                                f"{drafts} of {state['tried']} functions matched from machine drafts")

    def on_match(self, proj, function_id: int, agent: Agent | None = None) -> None:
        """Its twins get its code, at once. (Not for the full twins pass's own matches while it runs: it tries
        those twins itself.)"""
        if proj is None:
            return
        if self.progress.applying:
            return  # importing authoritative progress must not start new work before all its headers are loaded
        if agent is not None and agent.name == "autopilot" and self.twins._full_running(proj["slug"]):
            return
        self.twins.after_match(proj, function_id)
        if any(c["status"] in ("checking", "waiting") for c in self.cfg(proj).get("range_checks", [])):
            self.rangechecks.recheck(proj["slug"])  # a neighbour of a suggested range may have spoken

    def try_quietly(self, agent, proj, fn, source: str) -> dict:
        """Judge one candidate for a function nobody holds (autopilot's tries): held only while it compiles,
        recorded as an attempt like any other. {"matched", "score"}."""
        with self.progress.judging(proj["slug"]):
            return self._try_quietly(agent, proj, fn, source)

    def _try_quietly(self, agent, proj, fn, source: str) -> dict:
        fn = self.store.one("SELECT * FROM functions WHERE id=?", fn["id"])
        if fn is None or fn["status"] != "open":
            raise NetworkError("This function is no longer open. Read the updated project before trying another draft.")
        now = time.time()
        with self.store.tx() as db:
            self._expire_claims(db)
            if db.execute("SELECT 1 FROM claims WHERE function_id=?", (fn["id"],)).fetchone():
                raise NetworkError(f"{fn['name']} is claimed")
            db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fn["id"], agent.id, now, now + 300))
        try:
            ctx = self._context(proj["id"], fn["unit"])
            result = self._compile(proj, ctx["header"], source, fn)
            if not result.ok:
                return {"matched": False, "score": None}
            cand, verdict, _ = self._evaluate(fn, proj, result.obj)
            if cand is None:
                return {"matched": False, "score": None}
            d = scoring.diff(self._target_obj(fn, proj), cand)
            if verdict is not None:
                d = scoring.DiffResult(0 if verdict else max(1, d.score), d.max_score, d.rows, verdict)
            self._record(fn, agent, d.score, source, ctx["version"], matched=d.bytes_match)
            return {"matched": d.bytes_match, "score": d.score}
        finally:
            with self.store.tx() as db:
                db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (fn["id"], agent.id))

    def _autopilot_one(self, agent, proj, fid: int) -> str:
        """match | near | far | fail | skip, for one function's draft. A draft autopilot already judged with the same
        header is skipped: autopilot tries a function again when its draft changed (the background drafter asks it
        to after the header or the compiler changed, app/drafts.py), not to judge the same C twice."""
        now = time.time()
        with self.store.tx() as db:
            self._expire_claims(db)
            fn = db.execute("SELECT * FROM functions WHERE id=?", (fid,)).fetchone()
            if fn is None or fn["status"] != "open" or db.execute("SELECT 1 FROM claims WHERE function_id=?", (fid,)).fetchone():
                return "skip"
            lease = 600 if self.console(proj).draft_provider else 300
            db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fid, agent.id, now, now + lease))
        try:
            console = self.console(proj)
            ctx = self._context(proj["id"], fn["unit"])
            state = self.autopilots.get(proj["slug"], {})
            for candidate in console.exact_rom_drafts(fn, ctx["header"]):
                state["drafted"] = state.get("drafted", 0) + 1
                source = "/* instruction-shape draft, tried by autopilot */\n" + candidate
                with self.progress.judging(proj["slug"]):
                    outcome = self._autopilot_source(agent, proj, fn, ctx, source)
                if outcome == "match":
                    return outcome
            self._seed_for(fn, proj)  # the readable draft, for the agents that come after
            with self.progress.judging(proj["slug"]):
                ctx = self._context(proj["id"], fn["unit"])
                _, toolchain, context = self._draft_plan(fn, proj, ctx=ctx)
                own = compiler_for(self.cfg(proj), fn["vram"])
                data_asm = "\n".join(self._jtbl_asm(proj, fn)) if "jtbl_" in (fn["asm"] or "") else None
                console = self.console(proj)
                draft = (console.machine_draft(self, proj, fn, context, valid=True) if console.draft_provider else
                         seeds.generate_from_asm(self._asm_text(fn, proj), fn["name"], toolchain, context, data_asm, valid=True))
                if not draft:
                    return "fail"
                # (its compiler named in it: the same draft is worth judging again with another compiler)
                provider = console.draft_provider or "m2c"
                macros = "" if console.draft_provider else seeds.M2C_MACROS
                source = (f"/* machine draft ({provider}) for {toolchain} {' '.join(own.get('flags', []))}, tried by autopilot */\n"
                          f"{macros}\n{draft}\n")
                state = self.autopilots.get(proj["slug"], {})
                state["drafted"] = state.get("drafted", 0) + 1
                return self._autopilot_source(agent, proj, fn, ctx, source)

        finally:
            with self.store.tx() as db:
                db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (fid, agent.id))

    def _autopilot_source(self, agent, proj, fn, ctx, source):
        """Compile, link and record one candidate, retaining the judge's independent relocation verdict."""
        state = self.autopilots.get(proj["slug"], {})
        if self.store.one("SELECT 1 FROM attempts WHERE function_id=? AND agent_id=? AND context_version=? "
                          "AND source=?", fn["id"], agent.id, ctx["version"], source):
            return "skip"
        result = self._compile(proj, ctx["header"], source, fn)
        if not result.ok:
            state["error"] = result.log[-1000:]
            return "fail"
        state["compiled"] = state.get("compiled", 0) + 1
        cand, verdict, _ = self._evaluate(fn, proj, result.obj)
        if cand is None:
            return "fail"
        d = scoring.diff(self._target_obj(fn, proj), cand)
        if verdict is not None:
            d = scoring.DiffResult(0 if verdict else max(1, d.score), d.max_score, d.rows, verdict)
        self._record(fn, agent, d.score, source, ctx["version"], matched=d.bytes_match)
        return "match" if d.bytes_match else "near" if d.percent >= 90 else "far"
