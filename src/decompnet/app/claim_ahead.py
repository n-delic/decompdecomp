"""Each helper's next claim, prepared before it asks, so the MCP gateway can hand it over at once.

claim_function is 12% of helpers' calls, and the app answered every one: a helper finishing a function waited for
the busy app to pick its next one and write the receipt. Here the app does that ahead, in the background, for each
helper it started: it picks the function the helper's own claim would get (the same query, filters and model routing
as Network.claim_row, read from a snapshot; no claim is written) and writes its receipt (claim_state.brief). The
routes carry them to the gateway (tool_reader.routes, "prepared"), which gives one to the helper's next plain
claim_function() and then sends the app claim_function(function=<that one>) in the background, so the app records
the claim with every check it makes (gateway/src/main.rs). Two helpers are never prepared the same function; if the
app refuses the recorded claim (someone took the function meanwhile), the helper hears so at the top of its next
reply, with the function the app gave it instead.

A batch (claim_function(count=N), what helpers are told to ask for) is prepared too: the first function and the
small neighbours Network.claim_many would add, read one at a time with the same query, for each count up to four
(MAX_BATCH).
The gateway records it as claim_function(function="first, second, ..."), which claims the first by name and picks
its neighbours as any batch does; a neighbour taken meanwhile makes the app's answer differ, and the helper hears.

An automatically assigned helper's next claim is prepared too, and release_and_continue hands it over: the gateway
releases the held function and claims the next in one transaction (gateway_writes.continuing, gateway/src/writes.rs).

Left to the app, which picks then: a helper working on a focus, a function named, a strategy the helper chose, a
fork or room project, a function only a retry grant opens, a function a routing comparison measures alone.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time

from ..network import NetworkError
from ..read_cache import ReadPending
from .agent_tokens import queued
from .engine.common import BATCH_INSNS

log = logging.getLogger(__name__)

# How often the preparer looks, and how long a prepared claim may be given (its receipt reads the saved candidate).
PREPARE_SECONDS = 2.0
KEEP_SECONDS = 90.0
# What a prepared receipt says in place of the token: the token comes from the claim, recorded after it's given.
PENDING_TOKEN = "claim_token: (being recorded; get_claims() gives it in a moment)"


class Ahead:
    """The prepared claims: helper id -> {slug, function_id, function, text, at}."""

    def __init__(self, net, helpers):
        self.net, self.helpers = net, helpers  # helpers(): {agent_id: slug} of the helpers the app started
        self.prepared: dict[int, dict] = {}
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.unreadable: set[tuple[int, str]] = set()  # (helper, project) said once: see tick

    def routes(self) -> dict:
        with self.lock:
            return {str(agent): dict(entry) for agent, entry in self.prepared.items()}

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="claims-ahead").start()

    def stop(self) -> None:
        self.stopping.set()

    def _run(self) -> None:
        while not self.stopping.wait(PREPARE_SECONDS):
            try:
                self.tick()
            except Exception:  # the gateway then leaves claims to the app; try again next time
                log.exception("Preparing claims failed")

    def tick(self) -> None:
        helpers = dict(self.helpers())
        with self.lock:
            for agent in [a for a in self.prepared if a not in helpers]:
                del self.prepared[agent]
        for agent_id, slug in helpers.items():
            with self.lock:
                entry = self.prepared.get(agent_id)
            if entry and entry["slug"] == slug and time.time() - entry["at"] < KEEP_SECONDS and self._free(entry):
                continue
            with self.lock:
                taken = {fid for a, e in self.prepared.items() if a != agent_id and e["slug"] == slug
                         for fid in (e["function_id"], *map(int, e.get("members", {})))}
            try:
                fresh = prepare(self.net, agent_id, slug, taken)
            except NetworkError as error:
                # One helper's project gone (removed while it still ran, as when a game is imported again): this
                # helper is left to the app. It used to end the whole round, every two seconds, so no other helper
                # had a claim prepared either, and the log filled with the same traceback.
                if (agent_id, slug) not in self.unreadable:
                    self.unreadable.add((agent_id, slug))
                    log.info("Not preparing claims for helper %s: %s", agent_id, error)
                fresh = None
            except ReadPending:
                # A shared read another thread is still building (the SDK prints, read_cache): this helper is left
                # to the app until the next round. It ended the whole round with a logged traceback before.
                fresh = None
            with self.lock:
                if fresh is None:
                    self.prepared.pop(agent_id, None)
                else:
                    self.prepared[agent_id] = fresh

    def _free(self, entry) -> bool:
        """Still open, free and as it was when its receipt was written (no new attempt or best C since), and so is
        each function its batches add."""
        store = self.net.project_store(entry["slug"])
        stamps = {str(entry["function_id"]): entry["stamp"], **entry.get("members", {})}
        rows = store.all("SELECT id,attempts,best_score FROM functions WHERE id IN (SELECT value FROM json_each(?)) "
                         "AND status='open' AND id NOT IN (SELECT function_id FROM claims WHERE expires_at>?)",
                         json.dumps([int(f) for f in stamps]), time.time())
        return {str(r["id"]): [r["attempts"], r["best_score"]] for r in rows} == stamps


def prepare(net, agent_id: int, slug: str, taken=()) -> dict | None:
    """The claim a plain claim_function() by this helper would get now, with its receipt, or None to leave it to
    the app (see the module docstring)."""
    from .. import claim_stalls
    from ..network import Agent
    from . import automatic_assignment
    from .agent_proposals import pending_boundary
    from .data_regions import blocked as data_blocked
    if agent_id in getattr(net, "_agent_focus", {}) or net.fork_slug(slug) or net._link(slug) is not None:
        return None
    row = net.store.one("SELECT id,name,owner,trusted FROM agents WHERE id=?", agent_id)
    if row is None:
        return None
    agent = Agent(row["id"], row["name"], row["owner"], bool(row["trusted"]))
    # An automatically assigned helper's next claim is the one automatic_assignment.claim takes (count 1), handed over
    # by release_and_continue (gateway_writes.continuing), never by claim_function, which it doesn't have.
    automatic = automatic_assignment.enabled(net, agent, slug)
    proj = net._project(slug)
    order = json.loads(proj["config"] or "{}").get("claim_order") or ""
    from ..network import CLAIM_ORDERS
    strategy = order if order in CLAIM_ORDERS else "easiest"
    # (Network.claim_row's: stalls, data regions and boundary changes waiting for the user)
    blocked = sorted(set(claim_stalls.blocked(net, proj, agent)) | set(data_blocked(net, proj))
                     | set(pending_boundary(net, proj)) | set(taken))
    grants = claim_stalls.grants(net, proj, agent)
    store = net.project_store(proj["id"])
    now = time.time()
    plan = net._claim_plan(store, proj, agent, strategy, now, blocked=blocked, retry_grants=grants,
                           sdk=net.sdk_functions(proj), batch_from=None)
    read = lambda sql, args: store._read(sql, args, single=True)  # noqa: E731
    fn = net._claim_pick(read, *plan)
    if fn is None or fn["id"] in grants or fn["id"] in blocked:
        return None
    text = receipt(net, fn, agent)
    entry = {"slug": slug, "function_id": fn["id"], "function": fn["name"], "text": text, "at": now,
             "stamp": [fn["attempts"], fn["best_score"]], "batches": {}, "members": {}}
    if automatic:
        # (the gateway claims it itself: a function a routing comparison would start measuring is the app's)
        if fn["id"] in (plan[1].get("routing_trial") or {}).get("arms", {}):
            return None
        return entry | {"automatic": True}
    from ..routing_experiment import exclusive
    if exclusive(net, proj, fn["id"], agent.id):
        return entry  # (one function measured alone: a batch is the app's)
    more = neighbours(net, store, proj, agent, strategy, fn, blocked, grants, MAX_BATCH - 1, read)
    if more is None:
        return entry
    for count in range(2, MAX_BATCH + 1):
        rows = [fn, *more[:count - 1]]
        if fn["n_insns"] > BATCH_INSNS or len(rows) == 1:
            reason = (f"it exceeds the {BATCH_INSNS}-instruction batch limit" if fn["n_insns"] > BATCH_INSNS
                      else "no other eligible small functions in this file passed the queue filters")
            said = (f"Requested {count} functions; returned 1 because {reason}. Work on the held function before "
                    "claiming again.\n\n" + text)
        else:
            # (Network.claim_many's batch, then claim_packet's queue, as the helper would get them)
            names = [row["name"] for row in rows]
            head = (f"## CLAIMED {len(rows)} small functions: {', '.join(names)}\n"
                    f"Write all of them, then judge them in one call: compile_and_diff(function=\"{', '.join(names)}\", "
                    f"source=<all {len(rows)} definitions>). Each is judged on its own and saved as soon as it matches; "
                    "then fix what's left (one at a time is fine). release_function any you can't do.")
            said = queued("\n\n---\n\n".join([head, text, *(receipt(net, row, agent) for row in rows[1:])]))
        entry["batches"][str(count)] = {"functions": [row["name"] for row in rows], "text": said}
    entry["members"] = {str(row["id"]): [row["attempts"], row["best_score"]] for row in more}
    return entry


# The largest batch prepared: helpers are told to ask for claim_function(count=4). Up to 6 (Network.claim_many)
# would hold two more neighbours away from the other helpers' prepared claims; larger counts are the app's.
MAX_BATCH = 4


def receipt(net, fn, agent) -> str:
    from .claim_state import brief
    return re.sub(r"(?m)^claim_token: .*$", PENDING_TOKEN, brief(net, fn, agent, "CLAIMED"), count=1)


def neighbours(net, store, proj, agent, strategy, first, blocked, grants, n, read) -> list | None:
    """The small functions a batch from `first` would add, in order, as Network._batch_more picks them (the same
    query, one at a time), without claiming them: those already picked are left out as the claims would leave them.
    None when one is a function only a retry grant opens (the app's)."""
    if first["n_insns"] > BATCH_INSNS:
        return []
    sdk = net.sdk_functions(proj)
    deferred = list(sdk) if first["id"] not in sdk else []
    picked = []
    for _ in range(n):
        left_out = sorted(set(blocked) | {first["id"]} | {row["id"] for row in picked})
        plan = net._claim_plan(store, proj, agent, strategy, time.time(), blocked=left_out, retry_grants=grants,
                               sdk=sdk, batch_from={"unit": first["unit"] or "", "limit": BATCH_INSNS,
                                                    "deferred": deferred})
        row = net._claim_pick(read, *plan)
        if row is None or row["id"] in deferred:
            break
        if row["id"] in grants:
            return None
        deferred.append(row["id"])
        picked.append(row)
    return picked
