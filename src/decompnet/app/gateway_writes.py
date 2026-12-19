"""Writes the MCP gateway makes itself (gateway/src/writes.rs): which helpers it may serve them for, and what the app
does for each one it reports.

The gateway answers `add_note` and `upvote_repair_example` from the project's own database, in one transaction behind
this app's writer admission (writer_gate.py), with the rows and the reply the app's handlers give (tests/test_gateway_writes.py
compares them). Both tools change only rows in that database and nothing the app keeps in memory:
- `add_note`: a `notes` row (or the helper's session note, appended to) and a `note` event. The progress_dirty
  triggers mark the project for the autosave, which publishes the saved folder, as for a note this process wrote.
  Nothing reads notes from a cache. The one thing the app's call also did, telling a recheck that is running that a
  foreground call changed the project (`Progress.foreground_changed`, in tools._tool_foreground), is `applied` here.
- `upvote_repair_example`: a `repair_example_votes` row. Nothing but its readers' SQL counts votes.
- `report_candidate_issue`: one `candidate-quality:<id>` setting and the `investigation` event the dispatcher
  (`session_followups.investigation_completed`) adds afterwards; both are written in the gateway's transaction.
  Nothing is kept in memory (`candidate_quality.records` reads the setting each time).
- `release_function` of a function the helper no longer holds (a retry of a release that went through, or a claim
  that lapsed): the answer the app's receipts repeat, or "already released", with the findings noted, and the
  receipts the app writes for it.
- `release_function` of a held function: the database part (claim row, abandon count, findings, `note` and `release`
  events, the three receipts), when the app has published that the release passes the push-back rules
  (`releases`, below) or the helper asks with `move_on`. The rest is the app's, from a durable record the gateway
  writes in the same transaction (`gateway-release:<agent>:<function>:<lease>` in `settings`): the stall record, the
  candidate-quality capture, the review observation, the range check and the CPU repair job (`apply`). The record is
  deleted by whoever applies it, in the transaction of the db part of the effects, so it happens once whichever runs it
  (the report, the helper's next call, the routes' sweep after a restart). The reply says a CPU hand-off is queued
  without the job id, which the gateway can't know.
Not here, and why: the tools that change what the app keeps or does more than a row (release_function's push-back
and the claims of a helper with other calls running, share_knowledge's agreement and room sharing,
suggest, edit_context and rename_symbol, which publish files and drop caches, report_repair, report_data_region) stay with the app.
"""
from __future__ import annotations

import logging
import threading

log = logging.getLogger("decompdecomp")

# (gateway/src/writes.rs TOOLS)
PREFIX = "gateway-release:"
WRITE_TOOLS = ("add_note", "upvote_repair_example", "report_candidate_issue", "release_function", "release_and_continue")
RELEASES = ("release_function", "release_and_continue")


def _assigned_elsewhere(net, agent) -> bool:
    """A helper the app wraps every call of in an assignment of another kind (an asset, boundary, data, polish,
    playthrough, filing, port or dev-boot assignment, or a focused run)."""
    from . import (
        asset_agents,
        boundary_investigations,
        data_agents,
        dev_boot_agents,
        filing_agents,
        focused_agents,
        global_polish,
        playthrough_agents,
        port_agents,
    )
    return bool(asset_agents.scope(net, agent) or boundary_investigations.scope(net, agent) or data_agents.scope(net, agent)
                or global_polish.scope(net, agent) or playthrough_agents.scope(net, agent)
                or filing_agents.scope(net, agent)
                or port_agents.scope(net, agent) or dev_boot_agents.scope(net, agent)
                or focused_agents.scope(net, agent))


def writers(net, helpers: dict) -> list[int]:
    """The helpers whose plain writes the gateway may answer: those whose calls the app would run with nothing more
    than the handler. Anything the app wraps a call in for them is its to do: a focused run, an automatic assignment,
    an asset, boundary, data or port assignment, a session budget about to rotate the conversation."""
    from ..network import Agent
    from . import automatic_assignment, session_budget
    out = []
    for agent_id, slug in helpers.items():
        try:
            agent = Agent(int(agent_id), "", "", False)
            if _assigned_elsewhere(net, agent) or automatic_assignment.enabled(net, agent):
                continue
            budget = session_budget.current(net, agent, slug)
            if budget is not None and (budget.rotate or budget.waiting):
                continue
            out.append(int(agent_id))
        except Exception:  # (anything unexpected: the app answers this helper)
            continue
    return sorted(out)


# How far from its session's end an automatically assigned helper must be for the gateway to give its next assignment:
# the routes are up to a few seconds old, and its calls and replies meanwhile count towards the budget.
CONTINUE_CALLS = 5
CONTINUE_CHARS = 20000


def continuing(net, helpers: dict) -> list[int]:
    """The automatically assigned helpers whose release_and_continue the gateway may answer (gateway/src/writes.rs
    `assign`): a release of the one function it holds, then the next assignment, which automatic_assignment.after_tool
    would give, from the claim prepared for it (claim_ahead.py). Only while its session has room for another assignment
    by a margin (`available`, CONTINUE_CALLS, CONTINUE_CHARS) and no work-availability wait is cached: a session that
    ends, or a wait, is the app's to say."""
    from ..network import Agent
    from . import automatic_assignment, session_budget, work_availability
    out = []
    for agent_id, slug in helpers.items():
        try:
            agent = Agent(int(agent_id), "", "", False)
            if _assigned_elsewhere(net, agent) or not automatic_assignment.enabled(net, agent, slug):
                continue
            budget = session_budget.current(net, agent, slug)
            if budget is None or budget.rotate or budget.waiting or budget.calls + CONTINUE_CALLS >= budget.tool_limit:
                continue
            if not automatic_assignment.available(net, agent, slug, budget, completed=1, response=" " * CONTINUE_CHARS):
                continue
            if work_availability.cached(net, agent, slug):
                continue
            out.append(int(agent_id))
        except Exception:  # (anything unexpected: the app answers this helper)
            continue
    return sorted(out)


def applied(net, slug: str, name: str, write) -> None:
    """What the app does for a write the gateway made and reported (tool_reader.apply_report), beyond the
    transcript, session budget and usage every reported call gets."""
    if not isinstance(write, dict):
        return
    if (name in RELEASES or name == "compile_and_diff") and write.get("effect"):
        # the held function's side effects: now, off the thread that reads the gateway's reports (the helper's next call
        # settles them first if they are not done by then)
        threading.Thread(target=apply, args=(net, slug, str(write["effect"])), daemon=True, name="gateway-release-applied").start()
    if (name == "add_note" and write.get("kind") == "note") or (name in RELEASES and write.get("kind") == "release"):
        progress = getattr(net, "progress", None)
        # tools._tool_foreground: a note (and a release, which notes) is a foreground change a running recheck must read again. Reading the
        # recheck needs no lock; setting it takes the project's, which a long save may hold: that waits off the
        # thread that reads the gateway's reports.
        if progress is not None and slug in getattr(progress, "rechecking", {}):
            threading.Thread(target=progress.foreground_changed, args=(slug, str(write.get("function") or "")),
                             daemon=True, name="gateway-write-applied").start()


# -------------------------------------------------------------------------------------- release_function of a held claim


def releases(net, helpers: dict, writers: list[int]) -> dict:
    """What the gateway needs to release the functions these helpers hold without the app: per helper and function, the
    claim's progress as the release rules judge it and whether the release would pass the push-back (`ready`), with
    the facts it was judged on (the gateway rereads them in its transaction and declines when any moved).
    {helper: {function id: {claimed_at, compiles, last, best, insns, abandons, no_better, after, ready, exempt, plateau}}}
    (`exempt`: ready only because a boundary report waits for the user; the gateway reads that again)"""
    from ..network import MACHINE_AGENTS, Agent, large_plateau
    out: dict = {}
    for agent_id in writers:
        slug = helpers.get(agent_id) or helpers.get(str(agent_id))
        if not slug:
            continue
        try:
            store = net.project_store(slug)
            held = store.all(
                "SELECT f.id,f.project_id,f.name,f.n_insns,f.best_score,f.abandons FROM claims c JOIN functions f ON f.id=c.function_id "
                "JOIN projects p ON p.id=f.project_id WHERE c.agent_id=? AND p.slug=? AND f.status='open' LIMIT 4", agent_id, slug)
            if not held:
                continue
            name = (net.store.one("SELECT name FROM agents WHERE id=?", agent_id) or {"name": ""})["name"]
            agent = Agent(int(agent_id), name, None, False)
            if name in MACHINE_AGENTS:
                continue
            entries = {}
            for fn in held:
                progress = net.claim_progress(agent, fn)
                if progress is None:
                    continue
                last = store.one("SELECT MAX(id) AS last FROM attempts WHERE function_id=? AND agent_id=? AND created_at>=?",
                                 fn["id"], agent_id, progress["claimed_at"])["last"]
                rules = push_back_clear(store, agent, fn, progress)
                exempt = not rules and rom_exempt(net, fn)
                entries[str(fn["id"])] = {
                    "claimed_at": progress["claimed_at"], "compiles": progress["compiles"], "last": last,
                    "best": fn["best_score"], "insns": fn["n_insns"], "abandons": fn["abandons"],
                    "no_better": progress["no_better"], "after": progress["after"],
                    "ready": rules or exempt, "exempt": exempt,
                    "plateau": bool(large_plateau(fn) and progress["no_better"] >= progress["after"])}
            if entries:
                out[str(agent_id)] = entries
        except Exception:  # (anything unexpected: the app releases for this helper)
            continue
    return out


def push_back_clear(store, agent, fn, progress) -> bool:
    """Whether engine `_push_back` would let this release through, by the rules that need nothing but the database
    (compile count against the move-on number, the hand-off clock and its note, an earlier push-back after a compile).
    A function compiling can't help with (a ROM project's open boundary report, a fork's unit without a source file or twin in assembly) goes through
    whenever it is asked: `rom_exempt`."""
    n, streak, after = progress["compiles"], progress["no_better"], progress["after"]
    if n and streak >= after:
        return True
    if progress.get("handoff"):
        return True
    if progress.get("handoff_clock") and store.one(
            "SELECT 1 FROM notes WHERE function_id=? AND agent_id=? AND created_at >= ?", fn["id"], agent.id, progress["claimed_at"]):
        return True
    pushed = store.one("SELECT COUNT(*) AS n FROM events WHERE agent_id=? AND kind='release_pushed' AND detail=? AND created_at >= ?",
                       agent.id, fn["name"], progress["claimed_at"])["n"]
    return bool(n and pushed)


def rom_exempt(net, fn) -> bool:
    """A ROM project's function compiling can't help with (a boundary report waits for the user): `_push_back` lets its
    release through whenever it is asked, after the other rules. A fork's (`release_exempt`: its build and the twins) is published too: the gateway can't read those, so it
    trusts the route (a few seconds old at most) for them and reads everything in the database again."""
    try:
        slug = net.project_store(fn["project_id"]).one("SELECT slug FROM projects WHERE id=?", fn["project_id"])["slug"]
        if (fork := net.fork_slug(slug)):
            return bool(net.forks.release_exempt(fork, fn))
        return bool(net._rom_release_exempt(fn))
    except Exception:
        return False


_settling = set()
_settling_lock = threading.Lock()
_failures: dict = {}


def pending(net, slug: str, agent_id: int | None = None) -> list[str]:
    """The keys of the gateway's releases whose side effects the app hasn't applied (of one helper, or of all)."""
    start = PREFIX + (f"{int(agent_id)}:" if agent_id is not None else "")
    end = start[:-1] + chr(ord(start[-1]) + 1)
    try:
        return [r["key"] for r in net.project_store(slug).all("SELECT key FROM settings WHERE key>=? AND key<? ORDER BY key", start, end)]
    except Exception:
        return []


def settle(net, agent_id: int, slug: str) -> None:
    """Before any call of this helper that the app runs: the side effects of the releases the gateway made for it (its
    next claim reads the stall records and quality captures they write)."""
    for key in pending(net, slug, agent_id):
        apply(net, slug, key)


def sweep(net, slugs) -> None:
    """After a restart (or a report that was never read): effects nobody applied yet, in the background."""
    for slug in slugs:
        if pending(net, slug):
            with _settling_lock:
                if slug in _settling:
                    continue
                _settling.add(slug)
            threading.Thread(target=_sweep_one, args=(net, slug), daemon=True, name="gateway-release-sweep").start()


def _sweep_one(net, slug) -> None:
    try:
        for key in pending(net, slug):
            apply(net, slug, key)
    finally:
        with _settling_lock:
            _settling.discard(slug)


def apply(net, slug: str, key: str) -> bool:
    """The app's part of a release the gateway made, once: what `Network.release_function` does after its transaction.
    The record is deleted in the transaction of the database effects, so whoever gets there first applies it and a
    failure leaves it for the next try (three, then it is dropped and logged)."""
    import json

    from ..network import Agent
    store = net.project_store(slug)
    if key.startswith(PREFIX) and ":" + COMPILE_KEY in key[len(PREFIX):]:
        return _apply_compile(net, slug, key)
    effect = None
    try:
        with store.tx() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            if row is None:
                return False
            effect = json.loads(row["value"])
            db.execute("DELETE FROM settings WHERE key=?", (key,))
            fn = net._function(effect["function"], slug)
            agent = Agent(int(effect["agent_id"]), effect["agent_name"], None, False)
            progress = {"claimed_at": effect["claimed_at"], "compiles": effect["compiles"], "no_better": effect["no_better"],
                        "after": effect["after"]}
            from .. import candidate_quality, claim_stalls
            from . import agent_review
            claim_stalls.released(net, fn, agent=agent, exhausted=bool(progress["compiles"] and progress["no_better"] >= progress["after"]))
            candidate_quality.capture(net, fn, agent, effect["notes"], progress)
            agent_review.observe(net, fn, agent, effect["notes"], progress)
            if effect.get("assigned"):
                assigned(net, agent, slug)
    except Exception:
        log.exception("The side effects of a release the MCP gateway made could not be applied (%s)", key)
        _failures[key] = _failures.get(key, 0) + 1
        if _failures[key] >= 3:
            _failures.pop(key, None)
            try:
                with store.tx() as db:
                    db.execute("DELETE FROM settings WHERE key=?", (key,))
            except Exception:
                log.exception("The record of a release the MCP gateway made could not be dropped (%s)", key)
        return False
    _failures.pop(key, None)
    # what the app keeps in memory or runs in the background: not part of the transaction
    try:
        fn = net._function(effect["function"], slug)
        proj = net.project_store(fn["project_id"]).one("SELECT * FROM projects WHERE id=?", fn["project_id"])
        if getattr(net, "rangechecks", None) is not None and not net.fork_slug(slug):  # (a fork's release has none)
            net.rangechecks.gave_up(proj, fn)
        if effect.get("handoff"):
            from . import release_repairs
            release_repairs.handoff(net, slug, fn, plateau=bool(effect.get("plateau")))
    except Exception:
        log.exception("The background part of a release the MCP gateway made failed (%s)", key)
    return True


COMPILE_KEY = "!compile:"  # gateway_compiles.KEY
_compile_lock = threading.Lock()


def _apply_compile(net, slug: str, key: str) -> bool:
    """A compile_and_diff miss the gateway answered (gateway_compiles.apply), once. Not inside the writer's transaction:
    recording an attempt may compile (its steering evidence). One applier at a time in this process, and the record is
    deleted after the attempt is recorded, so a failure leaves it for the next try (three, then it is dropped)."""
    import json
    store = net.project_store(slug)
    with _compile_lock:
        row = store.one("SELECT value FROM settings WHERE key=?", key)
        if row is None:
            return False
        try:
            from . import gateway_compiles
            gateway_compiles.apply(net, slug, json.loads(row["value"]))
        except Exception:
            log.exception("A compile the MCP gateway answered could not be recorded (%s)", key)
            _failures[key] = _failures.get(key, 0) + 1
            if _failures[key] < 3:
                return False
            _failures.pop(key, None)
        with store.tx() as db:
            db.execute("DELETE FROM settings WHERE key=?", (key,))
    return True


def assigned(net, agent, slug) -> None:
    """What automatic_assignment.after_tool and the claim's work_availability.observe do in memory when a release
    hands over the next assignment, for one the gateway gave (release_and_continue): the session counts it, and the
    helper is no longer waiting for work."""
    from . import session_budget
    getattr(net, "_idle_claims", {}).pop((agent.id, slug), None)
    budget = session_budget.current(net, agent, slug)
    if budget is not None:
        budget.assignments += 1
        budget.waiting = False
