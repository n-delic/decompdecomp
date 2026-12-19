"""An agent's `compile_and_diff` miss answered by the MCP gateway in Rust (gateway/src/compiles.rs), without the app.

Agents spent most of their time waiting on compile_and_diff: in a busy app a miss waited 14 s (median) for the app's
interpreter, although the native judge scores it in milliseconds and the work after it is bookkeeping and advice.
For a plain miss on a function the helper holds, the gateway now compiles, links and scores the candidate itself from
a judge plan the app prepared (deep_judge_plan.prepare: the same plan the native screening uses), writes a durable
record of the attempt and extends the claim in one transaction, and answers. The app records the attempt from that
record (`apply`), as `native_compile_and_diff._record` does for one its screening answers.

What the app does here:
- `Plans`: keeps a judge plan for each function a helper the gateway may write for holds (`releases` of the routes:
  gateway_writes.writers and .continuing), made on a thread of its own, with the facts it was made from (`stamp`): the
  project's read revisions that move when its inputs, names, targets, symbols, headers or per-function compilers
  change, and digests of its settings and of the function's row. The gateway reads them again at the call and leaves
  any compile whose stamp moved to the app.
- `routes`: {helper: {function id: {plan, name, stamp, aliases, ttl, max_bytes}}} for the gateway.
- `apply`: the record, once (gateway_writes.apply calls it for a `gateway-release:<agent>:!compile:` key, so the
  existing pending/settle/sweep machinery runs it before any later call of the helper the app answers).

What stays with the app (the gateway declines, nothing written): a compile that improves, ties or matches, a compile
error or link problem, a repeat of a source already compiled, a near-match, a claim at its move-on number or past its
hand-off clock, a function whose plan is stale, a helper with anything else owed, and any call with a repair note or
category. The quick reply says what it leaves out (warnings, the C lines, repair hints).
"""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
import threading
from pathlib import Path

log = logging.getLogger("decompdecomp")

KEY = "!compile:"  # after gateway_writes.PREFIX + "<agent>:": sorts before a release's function id
# The read revisions a plan depends on (store.py _track_reads): any change leaves the next compiles to the app until a
# new plan is made. Only what a plan is made from: the project-wide `inputs` and `compiler_rows` move with every score
# and status in the project (239 and 33 times in 30 s on a project with 15 helpers), which left every compile stale.
REVISIONS = ("naming", "targets", "scope_symbols", "scope_context", "audit_layout")
# The project config's bookkeeping, which no plan reads and which changes all the time: a compiler suggestion, a range
# check, the autopilot's state. Other functions' compiler profiles are left out too (`plan_config`).
BOOKKEEPING = ("suggestions", "range_checks", "compiler_survey", "autopilot", "measures", "legal", "spend",
               "progress_revision", "knowledge_auto", "auto_repository_sync", "auto_push", "folder_owner",
               "boundaries", "collab", "export", "project_layout", "score_commits", "unverified_function_compilers")
REFRESH_SECONDS = 1.0
MAX_PLANS = 64


def _sha(data) -> str:
    if data is None:
        return ""
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(bytes(data)).hexdigest()


def plan_config(text: str | None, vram) -> str:
    """The project config as a plan reads it, for one function: without its bookkeeping, and with only the compiler
    profiles of this function's address. Sorted, compact JSON that serde_json writes alike (gateway/src/compiles.rs
    `plan_config`), with every float (a time or a score, which no plan reads, and which the two write differently) as
    null."""
    cfg = json.loads(text or "{}")
    if not isinstance(cfg, dict):
        return text or ""
    for key in BOOKKEEPING:
        cfg.pop(key, None)
    profiles = cfg.get("function_compilers")
    if isinstance(profiles, dict):
        cfg["function_compilers"] = {k: v for k, v in profiles.items() if isinstance(v, dict) and v.get("vram") == vram}
    return json.dumps(_no_floats(cfg), sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _no_floats(value):
    if isinstance(value, float):
        return None
    if isinstance(value, dict):
        return {k: _no_floats(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_no_floats(v) for v in value]
    return value


def stamp(net, proj_id: int, fn_id: int) -> dict | None:
    """What a plan was made from, as the gateway reads it again (gateway/src/compiles.rs `stamp`)."""
    store = net.project_store(proj_id)
    fn = store.one("SELECT id,name,vram,size,unit,target,relocs,meta,status FROM functions WHERE id=?", fn_id)
    proj = store.one("SELECT config FROM projects WHERE id=?", proj_id)
    if fn is None or proj is None:
        return None
    revisions = {}
    for kind in REVISIONS:
        key = f"{kind}:{proj_id}"
        row = store.one("SELECT revision FROM read_revisions WHERE kind=?", key)
        revisions[key] = row["revision"] if row else 0
    row = store.one("SELECT revision FROM read_revisions WHERE kind='targets'")
    revisions["targets"] = row["revision"] if row else 0
    return {"revisions": revisions, "config": _sha(plan_config(proj["config"], fn["vram"])),
            "function": _sha(json.dumps([fn["name"], fn["vram"], fn["size"], fn["unit"] or "", _sha(fn["target"]),
                                         fn["relocs"] or "", fn["meta"] or ""]))}


def aliases(fn) -> list[str]:
    """function_names.canonical_source's: a source naming one is rewritten before judging, which the app does."""
    meta = json.loads(fn["meta"] or "{}")
    naming = meta.get("naming") or {}
    out = {naming.get("original_name"), naming.get("previous_name")}
    if fn["vram"] is not None:
        out.add(f"func_{fn['vram']:08X}")
    out.discard(None)
    out.discard(fn["name"])
    return sorted(out)


class Plans:
    """The judge plans of held functions, made and dropped on a thread of its own (preparing one stages headers)."""

    def __init__(self, net):
        self.net = net
        self.lock = threading.Lock()
        self.wanted: dict = {}  # (agent, function id) -> slug
        self.plans: dict = {}  # (agent, function id) -> {plan, stage, name, stamp, aliases, max_bytes, project}
        self.failed: dict = {}  # (agent, function id) -> the stamp a plan could not be made for
        self.thread = None
        self.stop = threading.Event()

    def want(self, held: dict) -> None:
        with self.lock:
            self.wanted = dict(held)
            if self.thread is None:
                self.thread = threading.Thread(target=self._run, daemon=True, name="gateway-compile-plans")
                self.thread.start()

    def routes(self) -> dict:
        out: dict = {}
        with self.lock:
            for (agent, fn_id), entry in self.plans.items():
                if (agent, fn_id) in self.wanted:
                    out.setdefault(str(agent), {})[str(fn_id)] = {
                        "plan": entry["plan"], "name": entry["name"], "stamp": entry["stamp"],
                        "aliases": entry["aliases"], "max_bytes": entry["max_bytes"], "ttl": self.net.claim_ttl}
        return out

    def _run(self) -> None:
        while not self.stop.wait(REFRESH_SECONDS):
            try:
                self.refresh()
            except Exception:
                log.exception("The gateway's compile plans could not be refreshed")

    def refresh(self) -> None:
        with self.lock:
            wanted = dict(self.wanted)
            gone = [key for key in self.plans if key not in wanted]
            dropped = [self.plans.pop(key) for key in gone]
        for entry in dropped:
            shutil.rmtree(entry["stage"], ignore_errors=True)
        for key, slug in list(wanted.items())[:MAX_PLANS]:
            try:
                self._keep(key, slug)
            except Exception:
                log.exception("No gateway compile plan for helper %s's function %s", *key)

    def _keep(self, key, slug) -> None:
        from . import deep_judge_plan, native_agent_judge
        agent, fn_id = key
        net = self.net
        store = net.project_store(slug)
        fn = store.one("SELECT * FROM functions WHERE id=?", fn_id)
        if fn is None:
            return
        proj = store.one("SELECT * FROM projects WHERE id=?", fn["project_id"])
        current = stamp(net, fn["project_id"], fn_id)
        with self.lock:
            entry = self.plans.get(key)
            if (entry and entry["stamp"] == current) or self.failed.get(key) == current:
                return
        from ..network import Agent
        name = (net.store.one("SELECT name FROM agents WHERE id=?", agent) or {"name": ""})["name"]
        limited = net.attempt_limit(Agent(agent, name, None, False), fn)[0] is not None  # (its tries are the app's to count)
        if (current is None or limited or not native_agent_judge.enabled()
                or not native_agent_judge._eligible_project(net, proj)):
            with self.lock:
                self.failed[key] = current
            return
        prepared = deep_judge_plan.prepare(net, slug, fn["name"])
        if prepared is None:
            with self.lock:
                self.failed[key] = current
            return
        plan, stage = prepared
        made = stamp(net, fn["project_id"], fn_id)
        if made != current:  # (changed while it was made: the next round makes it again)
            shutil.rmtree(stage, ignore_errors=True)
            return
        max_bytes = json.loads(Path(plan).read_text(encoding="utf-8")).get("max_bytes") or 0
        with self.lock:
            old = self.plans.get(key)
            self.plans[key] = {"plan": plan, "stage": str(stage), "name": fn["name"], "stamp": current,
                               "aliases": aliases(fn), "max_bytes": int(max_bytes)}
            self.failed.pop(key, None)
        if old:
            shutil.rmtree(old["stage"], ignore_errors=True)


def plans(net) -> Plans:
    existing = net.__dict__.get("_gateway_compile_plans")
    if existing is not None:
        return existing
    import atexit
    keeper = net.__dict__.setdefault("_gateway_compile_plans", Plans(net))
    atexit.register(drop_stages, net)  # (each plan's staged headers, in the temporary folder)
    return keeper


def routes(net, helpers: dict, releases: dict) -> dict:
    """The plans of the held functions the routes' `releases` name (the gateway joins the two)."""
    held = {}
    for agent, functions in releases.items():
        slug = helpers.get(str(agent)) or helpers.get(agent)
        if slug:
            for fn_id, facts in functions.items():
                if facts.get("best") is not None:
                    held[(int(agent), int(fn_id))] = slug
    keeper = plans(net)
    keeper.want(held)
    return keeper.routes()


def apply(net, slug: str, effect: dict) -> None:
    """The app's part of a miss the gateway answered: the attempt, recorded as native_compile_and_diff._record records
    one (net._record with the diff rows), the diff kept for last_diff, and the candidate's revision remembered for
    compile_patch. Called inside the transaction that deletes the record (gateway_writes.apply)."""
    from .. import scoring
    from ..network import Agent, Network
    from .agent_tokens import candidate
    fn = net._function(effect["function"], slug)
    agent = Agent(int(effect["agent_id"]), effect["agent_name"], None, False)
    store = net.project_store(fn["project_id"])
    proj = store.one("SELECT * FROM projects WHERE id=?", fn["project_id"])
    rows = [tuple(row) for row in effect["rows"]]
    cfg, invocation = Network._invocation(proj, fn)
    settings = {"compiler": cfg["compiler"], "effective_command": list(invocation.cmd), "language": "unknown",
                "settings_source": "native judge plan (gateway)"}
    net._record(fn, agent, int(effect["score"]), effect["source"], int(effect["context_version"]),
                effective_settings=settings, mismatch_rows=rows)
    net.keep_diff(agent.id, fn["id"], rows, scoring.LEGEND)
    try:
        candidate(net, agent, slug, fn["name"])  # (the revision compile_patch reads, from the attempt just recorded)
    except Exception:
        log.exception("The candidate of a miss the MCP gateway answered could not be remembered")


def drop_stages(net) -> None:
    keeper = net.__dict__.get("_gateway_compile_plans")
    if keeper is None:
        return
    keeper.stop.set()
    with keeper.lock:
        for entry in keeper.plans.values():
            shutil.rmtree(entry["stage"], ignore_errors=True)
        keeper.plans.clear()

