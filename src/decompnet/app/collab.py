"""Private rooms: friends who each own the same game decompile it together.

The host's decompdecomp is the hub. It serves a small, separate HTTP app (the member workspace and /collab routes; never the private GUI or the
agents' MCP endpoint) that a quick tunnel makes reachable. A friend joins with the invite link *and their own copy of
the game*: the ROM's SHA-1 must equal the host's, checked on both sides. No ROM bytes or assembly ever cross the
wire. Each side reads the code from its own copy; what travels is the work: claims (so nobody does the same function
twice), C attempts, matches, names, struct/prototype edits, notes. The host re-compiles every attempt it accepts
against its own ROM, so a match always means the same thing.

Host side: `host_app()`. Guest side: `Link`, which RomNetwork consults for every collaborative action.
Projects that are git source trees (GameCube, Wii, DS, forks of public decomps) work the same way, with the host's
tree as the room's truth: see forkroom.py.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import weakref
from collections import defaultdict, deque
from pathlib import Path

import anyio
import httpx
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Route

from decompnet.hostenv import NO_WINDOW

from .. import toolchains
from ..network import Agent, NetworkError, hash_token
from . import forkroom, room_membership

NAME = re.compile(r"^[A-Za-z0-9_-]{1,24}$")
MAX_BODY = 2 * 1024 * 1024
ROOM_PORT = 6481  # where a room shared at an address of your own listens unless the host chose another
TUNNEL_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
# what the host answers someone it hasn't let in; the guest's screen says which (gui.py: the room's state)
WAITING = "waiting for the host to let you in"
NOT_MEMBER = "not a member of this room"
EVENTS_PAGE = 500  # events per answer; a guest that's behind asks again at once
LET_IN_WAIT = 30 * 60  # longest a git project's join waits to be let in: it needs the host's files before anything
LET_IN_EVERY = 3  # seconds between its looks
ROOM_QUIET = 15  # seconds without an answer from the host before the guest's screen says it's away
HEARTBEAT_EVERY = 5  # independent of importing matches or rebuilding a source project
HEARTBEAT_TIMEOUT = 10
logger = logging.getLogger("decompdecomp")


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def _check_name(name: str) -> None:
    """The host's rule too: a name it will refuse is caught before a join does any slow work."""
    if not NAME.match(name or ""):
        raise NetworkError("pick a name of up to 24 letters, digits, - or _")


# ---------------------------------------------------------------------------------------------- host

class Room:
    """Host-side state for one shared project."""

    def __init__(self, net, slug: str):
        self.net, self.slug = net, slug
        self.proj = net.project_row(slug)
        self.fork = bool(net.fork_slug(slug))  # a git source tree (forkroom.py)
        self._hits: dict[str, deque] = defaultdict(lambda: deque(maxlen=900))
        self._members: tuple[float, list] = (0.0, [])  # cached: every member polls, the list changes slowly
        self._drain_membership()
        from .room_reconcile import resume
        resume(self)

    @property
    def store(self):
        return self.net.project_store(self.proj['id'])

    def _drain_membership(self):
        room_membership.drain(self.net, self.store, self.proj['id'])

    def _credited(self, sql, *args, require_agent=False):
        """Read project rows and resolve their author labels from the shared registry."""
        rows = [dict(row) for row in self.store.all(sql, *args)]
        ids = sorted({row['agent_id'] for row in rows if row['agent_id'] is not None})
        names = {row['id']: row['name'] for row in self.net.store.all(
            'SELECT id,name FROM agents WHERE id IN (SELECT value FROM json_each(?))', json.dumps(ids))} if ids else {}
        for row in rows:
            row['agent'] = names.get(row.pop('agent_id'))
        return [row for row in rows if row['agent'] is not None] if require_agent else rows

    def _expire_claims(self):
        store = self.store
        own = None if store is self.net.store else self.net._machine_agent_ids()
        with store.tx() as db:
            self.net._expire_claims(db, machine_ids=own)

    @property
    def settings(self) -> dict:
        """visibility: private (an invite link is needed) or public (the room's address is enough); approve: the
        host lets each new member in."""
        c = self.cfg.get("collab") or {}
        return {"visibility": c.get("visibility", "private"), "approve": bool(c.get("approve", False))}

    def configure(self, visibility: str | None = None, approve: bool | None = None) -> dict:
        cfg = self.cfg
        c = cfg.setdefault("collab", {})
        if visibility is not None:
            if visibility not in ("private", "public"):
                raise NetworkError("visibility is private or public")
            c["visibility"] = visibility
        if approve is not None:
            c["approve"] = bool(approve)
        with self.store.tx() as db:
            db.execute("UPDATE projects SET config=? WHERE slug=?", (json.dumps(cfg), self.slug))
        return self.settings

    def pending(self) -> list[dict]:
        return [dict(r) for r in self.net.store.all(
            "SELECT name, created_at FROM agents WHERE origin=? AND owner IS NULL ORDER BY created_at", self.origin + ":pending")]

    def approve(self, name: str, ok: bool = True) -> None:
        store = self.store
        with self.net.store.tx() as db:
            row = db.execute("SELECT id FROM agents WHERE name=? AND origin=?", (name, self.origin + ":pending")).fetchone()
            if row is None:
                raise NetworkError(f"nobody called {name} is waiting")
            if ok:
                db.execute("UPDATE agents SET origin=? WHERE id=?", (self.origin, row["id"]))
                room_membership.enqueue(self.net, store, db, self.proj['id'], f'{name} joined')
            else:
                db.execute("UPDATE agents SET origin=?, token_hash=? WHERE id=?",
                           (self.origin + ":declined", "declined:" + secrets.token_hex(16), row["id"]))
        self._members = (0.0, [])
        self._drain_membership()

    @property
    def cfg(self) -> dict:
        return json.loads(self.net.project_row(self.slug)["config"])

    def open_invite(self, keep: bool = False, **where) -> str:
        """Open the room and return its invite code: a new one, or with `keep` the current one (the room reopening
        after the app restarted, so links people already have keep working). `where`: how it's shared
        (mode="tunnel" or mode="address" with address and port), remembered for reopening."""
        cfg = self.cfg
        old = cfg.get("collab") or {}
        code = old.get("code") if keep and old.get("code") else secrets.token_urlsafe(16)
        cfg["collab"] = {**old, **where, "invite": _hash(code), "code": code, "open": True,
                         "since": old.get("since") or time.time()}
        with self.store.tx() as db:
            db.execute("UPDATE projects SET config=? WHERE slug=?", (json.dumps(cfg), self.slug))
        return code

    def remove(self, name: str) -> None:
        """Take a member out of the room: their token stops working and their claims are freed."""
        store = self.store
        with self.net.store.tx() as db:
            row = db.execute("SELECT id FROM agents WHERE name=? AND origin=? AND owner IS NULL", (name, self.origin)).fetchone()
            if row is None:
                raise NetworkError(f"{name} isn't a member of this room")
            db.execute("UPDATE agents SET token_hash=? WHERE id=?", ("removed:" + secrets.token_hex(16), row["id"]))
            children = [row['id'] for row in db.execute('SELECT id FROM agents WHERE owner=? AND origin=?', (name, self.origin))]
            db.execute("UPDATE agents SET origin=? WHERE id=?", (self.origin + ":removed", row["id"]))
            room_membership.enqueue(self.net, store, db, self.proj['id'], f'{name} was removed from the room', children)
        self._members = (0.0, [])
        self._drain_membership()

    def close(self) -> None:
        cfg = self.cfg
        if "collab" in cfg:
            cfg["collab"]["open"] = False
            with self.store.tx() as db:
                db.execute("UPDATE projects SET config=? WHERE slug=?", (json.dumps(cfg), self.slug))

    def invite_ok(self, code: str) -> bool:
        c = self.cfg.get("collab") or {}
        if not c.get("open"):
            return False
        return c.get("visibility") == "public" or secrets.compare_digest(c.get("invite", ""), _hash(code or ""))

    @property
    def origin(self) -> str:
        return f"collab:{self.slug}"

    def members(self, *, refresh=True) -> list[dict]:
        at, cached = self._members
        if not refresh or time.time() - at < 3:
            return cached
        lock = self.__dict__.setdefault('_members_lock', threading.Lock())
        with lock:
            at, cached = self._members
            if time.time() - at < 3:
                return cached
            out = self._members_now()
            self._members = (time.time(), out)
            return out

    def _members_now(self) -> list[dict]:
        self._drain_membership()
        # in the order they joined: each member's colour on every computer's screen (agents.js: computerColour)
        rows = self.net.store.all("SELECT id, name, created_at, last_seen FROM agents WHERE origin=? AND owner IS NULL "
                                  "ORDER BY created_at, id", self.origin)
        if not rows:
            return []
        # Count distinct functions across a person's agents, not every improving
        # compile. Keep credit after another contributor improves or matches it.
        # Older/fork attempts lack the recorded verdict: compare their score with
        # the preceding project-wide history, never just that member's attempts.
        from .history_summary import summary as history_summary
        history = history_summary(self.store, self.proj['id'])['agents']
        improvements = {}
        children = self.net.store.all('SELECT id,name,owner FROM agents WHERE origin=? AND owner IS NOT NULL', self.origin)
        by_owner = {}
        for agent in children:
            by_owner.setdefault(agent['owner'], []).append(agent)
            improvements.setdefault(agent['owner'], set()).update(history.get(agent['id'], {}).get('verified_improved', ()))
        ids_json = json.dumps([a['id'] for a in children])
        matched_by_agent = {r['matched_agent_id']:r['n'] for r in self.store.all(
            'SELECT matched_agent_id,COUNT(*) AS n FROM functions WHERE project_id=? AND matched_agent_id IN '
            '(SELECT value FROM json_each(?)) GROUP BY matched_agent_id', self.proj['id'], ids_json)}
        working_by_agent = {}
        for claim in self.store.all('SELECT c.agent_id,f.name FROM claims c JOIN functions f ON f.id=c.function_id '
                                       'WHERE f.project_id=? AND c.agent_id IN (SELECT value FROM json_each(?))', self.proj['id'], ids_json):
            working_by_agent.setdefault(claim['agent_id'], []).append(claim['name'])
        out = []
        for r in rows:
            agents = by_owner.get(r['name'], [])
            matched = sum(matched_by_agent.get(a['id'], 0) for a in agents)
            working = [name for a in agents for name in working_by_agent.get(a['id'], ())]
            out.append({"name": r["name"], "joined": r["created_at"], "last_seen": r["last_seen"],
                        "online": bool(r["last_seen"]) and time.time() - r["last_seen"] < 30,
                        "agents": [a["name"].split(".", 1)[1] for a in agents], "matched": matched, "improved": len(improvements.get(r["name"], ())), "working": working})
        return out

    def join(self, name: str, sha1: str) -> tuple[str, str]:
        """New member: (token, the name they got; a taken name gets a number)."""
        _check_name(name)
        cfg = self.cfg
        want = forkroom.project_identity(cfg)
        if want and sha1 != want:
            what = (f"{cfg['rom']['title']}, {cfg['rom']['game_code']}" if not self.fork
                    else f"{self.proj['name']}, {cfg.get('version') or 'the same version'}")
            raise NetworkError("that isn't the same game: everyone in a room needs their own copy of exactly this "
                               f"game ({what}, same version)")
        token = "dn_" + secrets.token_urlsafe(24)
        waiting = self.settings["approve"]
        store = self.store
        # A room member who never connected cannot submit work without a child
        # identity. Preflight old direct credits outside the catalog writer;
        # the child/last_seen checks remain inside the identity transaction.
        checked = self.net.store.one(
            "SELECT id FROM agents WHERE lower(name)=lower(?) AND owner IS NULL AND last_seen IS NULL "
            "AND origin IN (?,?)", name, self.origin, self.origin+':pending') if store is not self.net.store else None
        credited = bool(checked and store.one('SELECT 1 FROM functions WHERE project_id=? AND matched_agent_id=? LIMIT 1',
                                             self.proj['id'], checked['id']))
        with self.net.store.tx() as db:
            # #80: a join that stopped after the host registered it (an import failed, or the app quit) left its
            # member behind with a token nobody kept. The next join with that name takes the empty member over
            # instead of becoming "name2". Only a member of this room that never connected and has no work of its
            # own is reused; a connected, removed or declined one keeps its place, and the name gets a number.
            reuse = db.execute(
                "SELECT id, name FROM agents WHERE lower(name)=lower(?) AND owner IS NULL AND last_seen IS NULL "
                "AND origin IN (?, ?)", (name, self.origin, self.origin + ":pending")).fetchone()
            if reuse is not None:
                has_work = db.execute("SELECT 1 FROM agents WHERE origin=? AND owner=?", (self.origin, reuse["name"])).fetchone()
                if not has_work:
                    if store is self.net.store:
                        has_work = db.execute("SELECT 1 FROM functions WHERE matched_agent_id=?", (reuse["id"],)).fetchone()
                    else:
                        has_work = not checked or checked['id'] != reuse['id'] or credited
                if has_work:
                    reuse = None
            base, n = name, 2
            if reuse is not None:
                name = reuse["name"]
            else:
                while db.execute("SELECT 1 FROM agents WHERE lower(name)=lower(?)", (name,)).fetchone():
                    name, n = f"{base}{n}", n + 1
            if reuse is not None:
                db.execute("UPDATE agents SET token_hash=?, created_at=?, origin=? WHERE id=?",
                           (hash_token(token), time.time(),
                            self.origin + (":pending" if waiting else ""), reuse["id"]))
            else:
                db.execute("INSERT INTO agents(name,owner,token_hash,created_at,trusted,origin) VALUES(?,?,?,?,1,?)",
                           (name, None, hash_token(token), time.time(), self.origin + (":pending" if waiting else "")))
            if waiting:
                room_membership.enqueue(self.net, store, db, self.proj['id'], f'{name} asks to join')
            else:
                room_membership.enqueue(self.net, store, db, self.proj['id'], f'{name} joined')
        self._members = (0.0, [])
        self._drain_membership()
        return token, name

    def member(self, request: Request) -> Agent:
        token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        try:
            agent = self.net.authenticate(token or None)
        except NetworkError:  # declined or taken out: their token was retired ("invalid API token" said nothing)
            raise NetworkError(NOT_MEMBER) from None
        row = self.net.store.one("SELECT origin, owner FROM agents WHERE id=?", agent.id)
        if row["origin"] == self.origin + ":pending":
            raise NetworkError(WAITING)
        if row["origin"] != self.origin or row["owner"] is not None:
            raise NetworkError(NOT_MEMBER)
        hits = self._hits[agent.name]
        now = time.time()
        hits.append(now)
        if len(hits) == hits.maxlen and now - hits[0] < 60:
            raise NetworkError("slow down")
        self._drain_membership()
        return agent

    def agent_for(self, member: Agent, label: str) -> Agent:
        """The host-side identity of one of a member's agents, e.g. alex.claude-1."""
        self._drain_membership()
        label = re.sub(r"[^A-Za-z0-9_-]", "", str(label or "agent"))[:24] or "agent"
        name = f"{member.name}.{label}"
        row = self.net.store.one("SELECT id, owner, origin FROM agents WHERE name=?", name)
        if row is not None and (row["owner"] != member.name or row["origin"] != self.origin):
            raise NetworkError("That worker name belongs to another connection. Join with a different member name.")
        if row is None:
            with self.net.store.tx() as db:
                db.execute("INSERT OR IGNORE INTO agents(name,owner,token_hash,created_at,trusted,origin) VALUES(?,?,?,?,1,?)",
                           (name, member.name, "remote:" + secrets.token_hex(16), time.time(), self.origin))
                row = db.execute('SELECT id,owner,origin FROM agents WHERE name=?', (name,)).fetchone()
            if row['owner'] != member.name or row['origin'] != self.origin:
                raise NetworkError('That worker name belongs to another connection. Join with a different member name.')
        return Agent(row["id"], name, member.name, True)

    def _events(self, e: int, fresh: bool) -> dict:
        """The events after the guest's cursor, a page at a time, and how many more wait (`behind`: the guest's
        "getting the host's work" counts it down). A guest that just joined (`fresh`) starts at the newest: the
        room's whole history landed in its feed and notifications as if it had all just happened."""
        self._drain_membership()
        pid, store = self.proj["id"], self.store
        if fresh:
            last = store.one("SELECT COALESCE(MAX(id), 0) AS m FROM events WHERE project_id=?", pid)["m"]
            return {"e": last, "events": [], "behind": 0}
        events = self._credited(
            "SELECT id,kind,detail,created_at,agent_id FROM events "
            "WHERE project_id=? AND id>? ORDER BY id LIMIT ?", pid, e, EVENTS_PAGE)
        last = events[-1]["id"] if events else e
        behind = store.one("SELECT COUNT(*) AS n FROM events WHERE project_id=? AND id>?", pid, last)["n"] \
            if len(events) == EVENTS_PAGE else 0
        return {"e": last, "events": events, "behind": behind}

    def state(self, e: int, a: int, ctx_version: int, member: Agent, fresh: bool = False) -> dict:
        """What changed since the guest's cursors: work product only, never ROM-derived data."""
        if self.fork:
            return self._fork_state(e, member, fresh)
        pid = self.proj["id"]
        net = self.net
        self._expire_claims()
        out: dict = self._events(e, fresh)
        events = out["events"]
        kinds = {ev["kind"] for ev in events}
        names = {ev["detail"] for ev in events if ev["kind"] in ("match",)}
        first = e == 0
        if first or fresh or names:
            narrowed = not (first or fresh)
            condition = " AND f.name IN (SELECT value FROM json_each(?))" if narrowed else ""
            rows = self._credited("SELECT f.name,f.vram,f.rom_offset,f.matched_source,f.matched_agent_id AS agent_id "
                                 "FROM functions f WHERE f.project_id=? AND f.status='matched'" + condition,
                                 pid, *([json.dumps(sorted(names))] if narrowed else []))
            out["matched"] = [dict(r) for r in rows]
        if first or fresh or names or kinds & {'compiler','context'}:
            cfg=net.cfg(net.project_row(self.slug))
            out['compiler_settings']={k:cfg.get(k,[] if k=='compiler_ranges' else {}) for k in ('compiler','compiler_ranges','function_compilers')}
            units=net._unit_contexts(pid)
            narrowed = bool(names) and not (first or fresh or kinds & {'compiler','context'})
            condition = " AND name IN (SELECT value FROM json_each(?))" if narrowed else ""
            context_rows = self.store.all('SELECT vram,rom_offset,name,unit FROM functions WHERE project_id=?' + condition,
                                         pid, *([json.dumps(sorted(names))] if narrowed else []))
            out['function_contexts']=[{'vram':r['vram'],'rom_offset':r['rom_offset'],'name':r['name'],'header':net._context(pid,r['unit'])['header']}
                                      for r in context_rows if r['unit'] and r['unit'] in units]
        # Capture the upper bound before reading updates: a concurrent insert must be
        # delivered next poll, never hidden by advancing the cursor after the query.
        upper = max(a, self.store.one("SELECT MAX(id) AS m FROM attempts")["m"] or 0)
        fields = "f.name,f.vram,f.rom_offset,f.best_score,f.best_source"
        if a == 0:
            best = self.store.all(f"SELECT {fields} FROM functions f WHERE f.project_id=? "
                                 "AND f.status='open' AND f.best_source IS NOT NULL",pid)
        else:
            best = self.store.all(f"SELECT {fields} FROM functions f WHERE f.id IN "
                                 "(SELECT function_id FROM attempts WHERE id>? AND id<=?) "
                                 "AND f.project_id=? AND f.status='open' AND f.best_source IS NOT NULL",a,upper,pid)
        out["best"] = [{"name": r["name"], "vram": r["vram"], "rom_offset":r['rom_offset'], "score": r["best_score"], "source": r["best_source"]} for r in best]
        out["a"] = upper
        if first or kinds & {"rename", "split"}:
            out["symbols"] = net.layout_symbols(pid)
        if first or fresh or kinds & {"rename", "split"}:
            # fresh: a guest sharing saved work asks for the layout without the room's whole history
            out["functions"] = [dict(r) for r in self.store.all(
                "SELECT name, vram, rom_offset, size FROM functions WHERE project_id=? ORDER BY vram", pid)]
        ctx = net._context(pid)
        if ctx["version"] != ctx_version:
            out["context"] = {"version": ctx["version"], "header": ctx["header"]}
        if first or kinds & {"note"}:
            out["notes"] = self._credited(
                "SELECT n.id,n.text,n.score_before,n.score_after,n.handoff_inputs,n.created_at,f.vram,n.agent_id "
                "FROM notes n LEFT JOIN functions f ON f.id=n.function_id WHERE n.project_id=? ORDER BY n.id", pid)
        out["claims"] = self._credited(
            "SELECT f.name,f.vram,c.agent_id FROM claims c JOIN functions f ON f.id=c.function_id "
            "WHERE f.project_id=?", pid, require_agent=True)
        out["members"] = self.members()
        return out

    def _fork_state(self, e: int, member: Agent, fresh: bool = False) -> dict:
        """A git project's room: events, matches (by name), claims and notes; the tree itself travels as bundles
        (GET /collab/bundle) when `head` moves."""
        pid = self.proj["id"]
        self._expire_claims()
        out: dict = self._events(e, fresh)
        events = out["events"]
        names = {ev["detail"] for ev in events if ev["kind"] == "match"}
        if e == 0 or fresh or names:
            rows = self._credited("SELECT name,matched_agent_id AS agent_id FROM functions "
                                 "WHERE project_id=? AND status='matched'", pid)
            out["matched"] = [dict(r) for r in rows if e == 0 or fresh or r["name"] in names]
        if e == 0 or any(ev["kind"] == "note" for ev in events):
            out["notes"] = self._credited(
                "SELECT n.id,n.text,n.score_before,n.score_after,n.handoff_inputs,n.created_at,f.name AS function,n.agent_id "
                "FROM notes n LEFT JOIN functions f ON f.id=n.function_id WHERE n.project_id=? ORDER BY n.id", pid)
        out["claims"] = self._credited(
            "SELECT f.name,f.vram,c.agent_id FROM claims c JOIN functions f ON f.id=c.function_id "
            "WHERE f.project_id=?", pid, require_agent=True)
        out["head"] = forkroom.head(Path(self.proj["root"]))
        out["branch"] = forkroom.branch(Path(self.proj["root"]))
        out["members"] = self.members()
        return out


def host_app(net, rooms: dict[str, Room], own_computers: bool = False, everything=None, share_room=None) -> Starlette:
    """The public side of a shared project, served through the tunnel. `own_computers`: also answer
    /collab/mine for computers signed in to this computer's own Tailscale account (only the server that listens
    on the network sets it: behind a tunnel every caller looks local, so a tunnel never lists anything).
    `everything()`: whether those computers may also see every project of this one, not only its open rooms;
    `share_room(slug)` opens a project's room for them and returns its link (a click on a project that isn't shared yet)."""

    def room_for(request: Request) -> Room:
        if getattr(net, "shutting_down", False):
            raise NetworkError("The host is shutting down. Reconnect after it restarts.")
        slug = request.query_params.get("room") or request.headers.get("x-room", "")
        if not slug and len(rooms) == 1:  # a public room's bare address
            slug = next(iter(rooms))
        room = rooms.get(slug)
        if room is None:
            raise NetworkError("this room is closed")
        return room

    async def body(request: Request) -> dict:
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_BODY:
                raise NetworkError("request too large")
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeError):
            raise NetworkError("invalid request") from None
        if not isinstance(data, dict):
            raise NetworkError("invalid request")
        return data

    def endpoint(fn, auth: bool = True):
        async def handler(request: Request):
            try:
                room = room_for(request)
                data = await body(request) if request.method == "POST" else dict(request.query_params)
                member = await anyio.to_thread.run_sync(room.member, request) if auth else None
                def perform():
                    policy = getattr(net, 'project_activity', None)
                    # Heartbeats keep membership alive; substantive client work owns activity.
                    if policy is not None and auth and fn is not whoami:policy.touch(room.slug)
                    return fn(room, member, data)
                result = await anyio.to_thread.run_sync(perform)
                return JSONResponse(result, headers={"Cache-Control": "no-store"})
            except NetworkError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
        return handler

    def hello(room, member, q):
        if not room.invite_ok(q.get("invite", "")):
            raise NetworkError("this invite link is no longer valid")
        cfg = room.cfg
        ov = net.overview(room.slug)
        if room.fork:
            return {"room": room.slug, **forkroom.hello(net, room.slug), "functions": ov["functions"],
                    "matched": ov["matched"], "members": len(room.members()), **room.settings}
        return {"room": room.slug, "kind": "rom", "title": cfg["rom"]["title"], "game_code": cfg["rom"]["game_code"],
                "region": cfg["rom"]["region"], "sha1": cfg["rom"]["sha1"], "compiler": cfg["compiler"],
                "functions": ov["functions"], "matched": ov["matched"], "members": len(room.members()),
                **room.settings}

    def join(room, member, d):
        if not room.invite_ok(str(d.get("invite", ""))):
            raise NetworkError("this invite link is no longer valid")
        token, name = room.join(str(d.get("name", "")), str(d.get("sha1", "")))
        return {"token": token, "room": room.slug, "name": name, "waiting": room.settings["approve"]}

    def whoami(room, member, q):
        from . import room_reconcile
        return {"name": member.name, "room": room.slug,
                "reconcile":room_reconcile.command(room, member, q.get("reconcile") == "1")}

    def state(room, member, q):
        return room.state(int(q.get("e") or 0), int(q.get("a") or 0), int(q.get("v") or 0), member, q.get("fresh") == "1")

    def reconcile(room, member, d):
        from .room_reconcile import exchange
        return exchange(room, member, d)

    def claim(room, member, d):
        agent = room.agent_for(member, d.get("agent"))
        if "selection" in d:
            net.set_selection(room.slug, agent.name, d["selection"])
        from ..permuter_claims import clear, nonexclusive
        if nonexclusive(agent):
            with room.store.tx() as db:clear(db)
            fn=net._function(str(d.get('function') or ''),room.slug)
            return {'function':fn['name'] if fn['status']=='open' else None,
                    'vram':fn['vram'], 'claim_token':''}
        from ..network import claim_size_cap
        with claim_size_cap(d.get("max_insns")):
            fn = net.claim_row(agent, room.slug, d.get("function") or None, str(d.get("strategy") or "easiest"))
        if fn is None:  # what's left and why, as the host's own agents hear it (functions this agent said no C makes,
            # its own releases; the user told when only verdicts are left): a guest got a bare "nothing left"
            return {"function": None, "vram": None, "claim_token": "",
                    "why": net.nothing_to_claim(agent, net._project(room.slug))}
        from ..release_receipts import current
        return {"function": fn["name"], "vram": fn["vram"], "claim_token": current(net, fn, agent)}

    def attempt(room, member, d):
        agent = room.agent_for(member, d.get("agent"))
        if room.fork:
            from ..permuter_claims import nonexclusive
            if nonexclusive(agent):
                res=net.forks.attempt(agent,room.slug,str(d.get('function','')),str(d.get('source','')),keep=False,background=True)
            else:
                res = net.attempt(agent, str(d.get("function", "")), str(d.get("source", "")), room.slug)
            return {"score": res["score"], "matched": res["matched"]}
        from .room_matches import verify
        return verify(net,room.slug,agent,str(d.get('function','')),str(d.get('source','')),d.get('evidence'))

    def best(room, member, d):
        """A member's attempt got better: kept as the function's best so far, as reported (no compile here: the host
        only spends its CPU on verifying matches)."""
        agent = room.agent_for(member, d.get("agent"))
        guard=None
        if not room.fork and d.get('evidence') is not None:
            from .deep_room import comparable
            if not comparable(net,room.slug,str(d.get('function','')),d['evidence']):
                return {'ok':False,'reason':'Saved score uses different build inputs; local candidate retained.'}
            def guard():
                if not comparable(net,room.slug,str(d.get('function','')),d['evidence']):
                    raise NetworkError('Build inputs changed before saving the improved candidate. Retry with fresh evidence.')
        net.apply_reported_best(room.slug, str(d.get("function", "")), int(d.get("score", 0)), str(d.get("source", ""))[:65536], agent, before_record=guard)
        return {"ok": True}

    def release(room, member, d):
        agent = room.agent_for(member, d.get("agent"))
        from ..permuter_claims import clear, nonexclusive
        if nonexclusive(agent):
            with room.store.tx() as db:clear(db)
            return {'text':'Permutation workers do not reserve functions.'}
        from ..agent_notes import validate_room_handoff
        from ..release_receipts import transport_release
        return {"text": transport_release(net, agent, str(d.get("function", "")), str(d.get("notes", "")), room.slug,
                                     bool(d.get("not_c")), claim_token=str(d.get("claim_token") or ""),
                                     room_evidence=validate_room_handoff(d.get("note_evidence")))}

    def context(room, member, d):
        agent = room.agent_for(member, d.get("agent"))
        return {"text": net.edit_context(agent, room.slug, str(d.get("old", "")), str(d.get("new", "")),
                                         str(d.get("message", "")), d.get("function") or None)}

    def rename(room, member, d):
        agent = room.agent_for(member, d.get("agent"))
        return {"text": net.rename_symbol(agent, room.slug, str(d.get("old", "")), str(d.get("new", "")),
                                          str(d.get("message", "")))}

    def split(room, member, d):
        agent = room.agent_for(member, d.get("agent"))
        return {"text": net.split_function(agent, room.slug, str(d.get("function", "")), str(d.get("at", "")),
                                           str(d.get("new_name", "")))}

    def note(room, member, d):
        """A note on a function; one on no function is knowledge for every agent, so it needs two models' agreement
        like any agent's (knowledge.py), a member's agents included."""
        agent = room.agent_for(member, d.get("agent"))
        if not d.get("function"):
            return {"text": net.knowledge.share(agent, room.slug, str(d.get("text", "")))}
        return {"text": net.add_note(agent, room.slug, str(d.get("text", "")), d["function"],
                                     score_before=d.get("score_before"), score_after=d.get("score_after"))}

    def edit(room, member, d):
        """A member's edit of a git project's file (a header, a new or shared source file): made and checked here."""
        if not room.fork:
            raise NetworkError("this room's project has no files to edit")
        agent = room.agent_for(member, d.get("agent"))
        return {"text": net.forks.edit_file(agent, room.slug, str(d.get("path", "")), str(d.get("old", "")),
                                            str(d.get("new", "")), str(d.get("message", "")))}

    def split_file(room, member, d):
        if not room.fork:
            raise NetworkError("this room's project has no files to split")
        agent = room.agent_for(member, d.get("agent"))
        return {"text": net.forks.split_file(agent, room.slug, str(d.get("path", "")), str(d.get("at", "")),
                                             str(d.get("new_name", "")), str(d.get("data", "")))}

    async def get_bundle(request: Request):
        """The host's commits a member doesn't have yet (a git bundle: tracked files only, never the game)."""
        try:
            room = room_for(request)
            await anyio.to_thread.run_sync(room.member, request)
            if not room.fork:
                raise NetworkError("this room's project isn't a git tree")
            data = await anyio.to_thread.run_sync(lambda: forkroom.bundle(Path(room.proj["root"]),
                                                                           request.query_params.get("have", "")))
        except NetworkError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return Response(data, media_type="application/octet-stream", status_code=200 if data else 204)

    def leave(room, member, d):
        children = [row['id'] for row in net.store.all('SELECT id FROM agents WHERE owner=? AND origin=?',
                                                     member.name, room.origin)]
        with room.store.tx() as db:
            db.execute("DELETE FROM claims WHERE agent_id IN (SELECT value FROM json_each(?)) AND "
                       "function_id IN (SELECT id FROM functions WHERE project_id=?)",
                       (json.dumps(children), room.proj['id']))
        return {"ok": True}

    def mine(request: Request):
        """The open rooms reachable at an address of this computer's, with their invites, for another computer of the
        same Tailscale account: the invite link they would otherwise be sent."""
        if not own_computers or not same_account(request.client.host if request.client else ""):
            return JSONResponse({"error": "this list is only for your own computers on the tailnet"}, status_code=403)
        found = []
        for room in list(rooms.values()):
            c = room.cfg.get("collab") or {}
            if not c.get("open") or c.get("mode") != "address" or not c.get("address"):
                continue
            code = "open" if c.get("visibility") == "public" else c.get("code", "")
            try:
                info = hello(room, None, {"invite": code})
            except NetworkError:
                continue
            found.append({k: info.get(k) for k in ("room", "kind", "title", "game_code", "region", "sha1",
                                                   "functions", "matched", "members")}
                         | row_facts(net, room.slug)
                         | {"address": c["address"].rstrip("/"), "invite": code, "shared": True})
        if everything and everything():
            listed = {item["room"] for item in found}
            found.extend(item for item in own_projects(net) if item["room"] not in listed)
        return JSONResponse({"rooms": found}, headers={"Cache-Control": "no-store"})

    def game(request: Request):
        """The room's game file, for another computer of the same Tailscale account: no need to find and pick a copy
        of a game you already have on one of your own computers. The same checks as /collab/mine, and the room has
        to be open at an address."""
        if not own_computers or not same_account(request.client.host if request.client else ""):
            return JSONResponse({"error": "the game is only copied to your own computers on the tailnet"}, status_code=403)
        try:
            room = room_for(request)
            if not (room.cfg.get("collab") or {}).get("open"):
                raise NetworkError("this room is closed")
            path = project_game(net, room.slug)
        except NetworkError as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        return FileResponse(path, filename=path.name, headers={"Cache-Control": "no-store"})

    def share(request: Request):
        """Open one of this computer's projects as a room for your own computers (a click on it in their sidebar)."""
        if (not own_computers or not everything or not everything() or share_room is None
                or not same_account(request.client.host if request.client else "")):
            return JSONResponse({"error": "this computer isn't sharing its projects with your other computers"}, status_code=403)
        slug = request.query_params.get("room", "")
        if not any(item["room"] == slug for item in own_projects(net)):
            return JSONResponse({"error": "no such project here, or it can't be shared"}, status_code=400)
        try:
            return JSONResponse({"link": share_room(slug)}, headers={"Cache-Control": "no-store"})
        except NetworkError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    async def share_endpoint(request: Request):
        return await anyio.to_thread.run_sync(share, request)

    async def game_endpoint(request: Request):
        return await anyio.to_thread.run_sync(game, request)

    async def mine_endpoint(request: Request):
        return await anyio.to_thread.run_sync(mine, request)

    routes = [
        Route("/collab/mine", mine_endpoint),
        Route("/collab/game", game_endpoint),
        Route("/collab/share", share_endpoint, methods=["POST"]),
        Route("/collab/hello", endpoint(hello, auth=False)),
        Route("/collab/join", endpoint(join, auth=False), methods=["POST"]),
        Route("/collab/state", endpoint(state)),
        Route("/collab/whoami", endpoint(whoami)),
        Route("/collab/reconcile", endpoint(reconcile), methods=["POST"]),
        Route("/collab/claim", endpoint(claim), methods=["POST"]),
        Route("/collab/attempt", endpoint(attempt), methods=["POST"]),
        Route("/collab/best", endpoint(best), methods=["POST"]),
        Route("/collab/release", endpoint(release), methods=["POST"]),
        Route("/collab/context", endpoint(context), methods=["POST"]),
        Route("/collab/rename", endpoint(rename), methods=["POST"]),
        Route("/collab/split", endpoint(split), methods=["POST"]),
        Route("/collab/note", endpoint(note), methods=["POST"]),
        Route("/collab/leave", endpoint(leave), methods=["POST"]),
        Route("/collab/edit", endpoint(edit), methods=["POST"]),
        Route("/collab/split_file", endpoint(split_file), methods=["POST"]),
        Route("/collab/bundle", get_bundle),
    ]
    from . import room_browser
    routes.extend(room_browser.routes(net, endpoint))
    return Starlette(routes=routes)


class Tunnel:
    """A Cloudflare quick tunnel (free, no account) to the collab server."""

    def __init__(self, port: int):
        self.port, self.proc, self.url = port, None, None

    def start(self, log=print, timeout: float = 45) -> str:
        if toolchains.installed("cloudflared") is None:
            toolchains.install("cloudflared", log=log)
        exe = toolchains.path("cloudflared") / "cloudflared"
        self.proc = subprocess.Popen([str(exe), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{self.port}"],
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                     errors="replace", creationflags=NO_WINDOW)
        found = threading.Event()

        def read():
            for line in self.proc.stderr:
                m = TUNNEL_URL.search(line)
                if m and not self.url:
                    self.url = m.group(0)
                    found.set()
        threading.Thread(target=read, daemon=True).start()
        if not found.wait(timeout):
            self.stop()
            raise RuntimeError("couldn't open a tunnel (is the internet reachable?)")
        log(f"tunnel open: {self.url}")
        return self.url

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
        self.proc, self.url = None, None


# --------------------------------------------------------------------------------------------- guest

def parse_invite(link: str) -> tuple[str, str]:
    """(base url, invite code) from a link like https://abc.trycloudflare.com/join/CODE#room=slug"""
    link = link.strip().rstrip("/")
    if re.match(r"^https?://[^/\s]+$", link):  # a public room's bare address
        return link, "open"
    m = re.match(r"^(https?://[^/\s]+(?::\d+)?)/join/([A-Za-z0-9_-]{4,})(?:#room=([\w-]+))?$", link)
    if not m:
        raise NetworkError("That isn't an invite link. Ask the room's host for theirs: it looks like "
                           "https://….trycloudflare.com/join/….")
    return m.group(1), m.group(2) + (f"#{m.group(3)}" if m.group(3) else "")


class Refused(NetworkError):
    """The host answered, and said no: not let in yet, taken out of the room, a claim someone else has."""


def _saved_progress_rows(candidates: list[dict], best_comparable: bool):
    """The queue's table rows: what to send for each candidate, and enough of its function to check the host's
    layout after a restart."""
    for candidate in candidates:
        if candidate.get("status") == "matched":
            kind, source, score = "match", candidate.get("matched_source"), None
        else:
            kind, source, score = "best", candidate.get("best_source"), candidate.get("best_score")
        if source is None:
            continue
        yield (candidate["name"], kind, source, score, candidate.get("vram"), candidate.get("size"),
               int(best_comparable))


def _saved_progress_candidate(row) -> dict:
    matched = row["kind"] == "match"
    return {"name": row["name"], "vram": row["vram"], "size": row["size"],
            "status": "matched" if matched else "open",
            "matched_source": row["source"] if matched else None,
            "best_score": None if matched else row["score"],
            "best_source": row["source"] if not matched else None}


def _drop_old_saved_progress(net, proj, db=None) -> None:
    """Remove the queue from projects.config (the old place for it), keeping its rows in the new table."""
    cfg = json.loads(proj["config"])
    link = cfg.get("link")
    if not link or "saved_progress" not in link:
        return
    link.pop("saved_progress", None)
    if db is not None:
        db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))
        return
    with net.project_store(proj["id"]).tx() as tx:
        tx.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))


def _queued_saved_progress(net, proj, info: dict, room: str, url: str) -> tuple[list[dict], bool] | None:
    """This project's waiting queue: its table rows, or a queue an older version kept in the link's config, moved
    into the table once here so an in-flight queue from before the update isn't lost. A queue for another room
    stays with that room (the old config queue was dropped the same way when the link changed)."""
    old = info.get("saved_progress")
    try:
        pid = proj["id"]
    except (KeyError, IndexError, TypeError):
        pid = None
    if pid is None:
        return (list(old["candidates"]), bool(old.get("best_comparable"))) if old and old.get("candidates") else None
    store = net.project_store(pid)
    rows = store.all("SELECT name, kind, source, score, vram, size, best_comparable, room, url FROM saved_progress "
                     "WHERE project_id=? ORDER BY name", pid)
    if rows and (rows[0]["room"] != room or rows[0]["url"] != url):
        with store.tx() as db:
            db.execute("DELETE FROM saved_progress WHERE project_id=?", (pid,))
        rows = []
    if rows:
        if old is not None:
            _drop_old_saved_progress(net, proj)
        return [_saved_progress_candidate(row) for row in rows], bool(rows[0]["best_comparable"])
    if old and old.get("candidates"):
        candidates = [dict(c) for c in old["candidates"]]
        best_comparable = bool(old.get("best_comparable"))
        with store.tx() as db:
            db.executemany("INSERT OR REPLACE INTO saved_progress(project_id,room,url,name,kind,source,score,vram,"
                           "size,best_comparable) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           [(pid, room, url, *row) for row in _saved_progress_rows(candidates, best_comparable)])
            _drop_old_saved_progress(net, proj, db)
        return candidates, best_comparable
    if old is not None:
        _drop_old_saved_progress(net, proj)
    return None


# A stopped room (RoomMixin.stop_room): its `link` settings, kept whole under another name (they hold the member's
# token, as `link` does), and its queue's rows, out of the table another room's link would clear.
PAUSED_LINK = "paused_link"


def _insert_queue(db, pid: int, rows) -> None:
    db.executemany("INSERT OR REPLACE INTO saved_progress(project_id,room,url,name,kind,source,score,vram,size,"
                   "best_comparable) VALUES(?,?,?,?,?,?,?,?,?,?)", [(pid, *row) for row in rows])


def paused_queue(db, pid: int) -> list[list]:
    row = db.execute("SELECT value FROM settings WHERE key=?", (f"paused-room-queue:{pid}",)).fetchone()
    return json.loads(row["value"]) if row else []


def _save_paused_queue(db, pid: int, rows) -> None:
    key = f"paused-room-queue:{pid}"
    if rows:
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key, json.dumps([list(row) for row in rows])))
    else:
        db.execute("DELETE FROM settings WHERE key=?", (key,))


def pause_queue(db, pid: int) -> None:
    rows = db.execute("SELECT room,url,name,kind,source,score,vram,size,best_comparable FROM saved_progress "
                      "WHERE project_id=? ORDER BY name", (pid,)).fetchall()
    _save_paused_queue(db, pid, [tuple(row) for row in rows])
    db.execute("DELETE FROM saved_progress WHERE project_id=?", (pid,))


def resume_queue(db, pid: int) -> None:
    # Any rows here are from a room joined and left since: mixed with these, _queued_saved_progress would drop them all.
    db.execute("DELETE FROM saved_progress WHERE project_id=?", (pid,))
    _insert_queue(db, pid, paused_queue(db, pid))
    _save_paused_queue(db, pid, [])


def _refuse_stopped(slug: str, cfg: dict, room: str) -> None:
    """Joining a stopped room again would make a second member and strand the stopped one's queue."""
    if (cfg.get(PAUSED_LINK) or {}).get("room") == room:
        raise NetworkError(f"this project's connection to that room is stopped: run `decomp room start {slug}` first")


class Link:
    """The guest's connection to a host's room."""

    def __init__(self, net, slug: str, url: str, room: str, token: str, member: str, client: httpx.Client | None = None):
        self.net, self.slug, self.url, self.room, self.token, self.member = net, slug, url.rstrip("/"), room, token, member
        self.client = client or httpx.Client(timeout=httpx.Timeout(60, connect=15))
        proj = net.project_row(slug)
        try:
            self.project_id = proj["id"]
        except (KeyError, IndexError, TypeError):
            self.project_id = None
        info = json.loads(proj["config"]).get("link") or {}
        # kept with the link: from 0 after every restart, the room's whole history came again, twice in the feed
        self.cursor = {"e": 0, "a": 0, "v": 0} | (info.get("cursor") or {})
        self.saved = dict(self.cursor)
        # A prior applied snapshot remains usable while reconnecting. Old clients persisted only cursors.
        self.cached = bool(info.get("cached") or any(self.cursor.values()))
        self.claims: list[dict] = []
        self.members: list[dict] = []
        self.error = ""
        self.refused = False  # the host's last answer to our sync was no (`error` says why)
        self.last_ok = 0.0
        self.last_contact = 0.0  # a heartbeat can answer while applying the host's work is still busy
        self.behind = 0  # events the host still has for us
        self.received = 0  # events caught up so far (with `behind`, how far "getting the host's work" is)
        self.synced = False  # caught up with the host since the app started
        self.saved_progress = _queued_saved_progress(net, proj, info, self.room, self.url)
        self._stop = threading.Event()
        self._paused = threading.Event()  # stopped but not left (RoomMixin.stop_room): nothing more reaches the host
        self._threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._saved_progress_lock = threading.RLock()
        self.fork = bool(net.fork_slug(slug))  # a git source tree: follows the host's commits (forkroom.py)
        self.head = info.get("head", "")

    # -- stopped, but not left (RoomMixin.stop_room)

    def pause(self) -> None:
        """Send nothing more, not even that this member left."""
        self._paused.set()
        self.stop()

    def _check_paused(self) -> None:
        if self._paused.is_set():  # (not Refused: whatever was being sent stays queued)
            raise NetworkError("this project's room is stopped")

    def finishing(self) -> bool:
        """Whether work that began before pause() may still be under way."""
        worker = getattr(self, "_reconcile_worker", None)
        return (self._lock.locked() or any(t.is_alive() for t in self._threads)
                or (worker is not None and worker.is_alive()))

    def _config_key(self, cfg: dict) -> str | None:
        """Where this link's settings are now. A write that finishes after the room was stopped follows them there;
        one that finishes after the project left, or joined another room, has nowhere to go."""
        if not self._paused.is_set():
            return "link" if "link" in cfg else None
        return next((key for key in (PAUSED_LINK, "link") if (cfg.get(key) or {}).get("token") == self.token), None)

    # -- transport

    def _req(self, method: str, path: str, data: dict | None = None) -> dict:
        self._check_paused()
        headers = {"authorization": f"Bearer {self.token}", "x-room": self.room}
        quick={'timeout':httpx.Timeout(5,connect=3)} if path in ('/collab/claim','/collab/release','/collab/best','/collab/leave') else {}
        try:
            if method == "GET":
                r = self.client.get(f"{self.url}{path}", params={**(data or {}), "room": self.room}, headers=headers, **quick)
            else:
                r = self.client.post(f"{self.url}{path}?room={self.room}", json=data or {}, headers=headers, **quick)
        except httpx.HTTPError as e:
            self.error = f"can't reach the host ({type(e).__name__})"
            raise NetworkError(f"the room's host isn't reachable right now: {self.error}") from None
        if r.status_code >= 500 or r.status_code in (408, 429):
            # A tunnel failure is not a rejection: saved-progress upload must retain this candidate for retry.
            self.error = f"host connection temporarily unavailable (HTTP {r.status_code})"
            raise NetworkError(f"{self.error}; try again when the connection recovers")
        out = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if r.status_code != 200:
            raise Refused(out.get("error") or f"host answered {r.status_code}")
        self.error, self.last_ok = "", time.time()
        return out

    def _raw(self, path: str, params: dict) -> bytes:
        self._check_paused()
        headers = {"authorization": f"Bearer {self.token}", "x-room": self.room}
        try:
            r = self.client.get(f"{self.url}{path}", params={**params, "room": self.room}, headers=headers,
                                timeout=httpx.Timeout(600, connect=15))
        except httpx.HTTPError as e:
            self.error = f"can't reach the host ({type(e).__name__})"
            raise NetworkError(f"the room's host isn't reachable right now: {self.error}") from None
        if r.status_code == 204:
            return b""
        if r.status_code != 200:
            raise NetworkError((r.json() if r.headers.get("content-type", "").startswith("application/json")
                                else {}).get("error") or f"host answered {r.status_code}")
        self.error, self.last_ok = "", time.time()
        return r.content

    # -- actions, called by RomNetwork for a linked project

    def claim(self, agent: Agent, function: str | None, strategy: str) -> tuple[str | None, str]:
        """(the function the host handed out, or None; and then why: what the host says is left, "" from a host
        that doesn't say)."""
        from ..network import CLAIM_SIZE_CAP
        selection = self.net.selection(self.slug, agent.name)
        payload = {"agent": agent.name, "function": function, "strategy": strategy, "selection": selection}
        if (cap := CLAIM_SIZE_CAP.get()) is not None:
            payload["max_insns"] = cap
        result = self._req("POST", "/collab/claim", payload)
        if result.get('function') and result.get('claim_token'):
            leases=self.__dict__.setdefault('_release_claim_tokens',{})
            leases[agent.id,result['function']]=result['claim_token']
        return result['function'], ("" if result['function'] else str(result.get('why') or ""))

    def attempt(self, agent: Agent, function: str, source: str) -> dict:
        if not self.fork:
            from .room_matches import send
            return send(self,agent,function,source)
        return self._req("POST", "/collab/attempt", {"agent": agent.name, "function": function, "source": source})

    def call(self, route: str, agent: Agent, /, **data) -> str:
        if route == '/collab/release':
            lease=getattr(self,'_release_claim_tokens',{}).get((agent.id,data.get('function')))
            if lease:data['claim_token']=lease
        return self._req("POST", route, {"agent": agent.name, **data}).get("text", "")

    # -- mirroring the host's work into the local project

    def sync(self) -> None:
        with self._lock:
            try:  # never synced: from the newest event, without the room's history (Room._events)
                st = self._req("GET", "/collab/state", self.cursor | ({"fresh": 1} if not self.cursor["e"] else {}))
            except Refused as e:  # not let in yet, or out: the screen says which (status)
                self.error, self.refused = str(e), True
                raise
            self.refused = False
            if not self.fork and not getattr(self,'_recovered_matches',False):
                from .room_matches import recover_client
                snapshot=st if not self.cursor['e'] else self._req('GET','/collab/state',self.cursor | {'fresh':1})
                recover_client(self,snapshot)
                for field in ('compiler_settings','function_contexts'):
                    if field in snapshot:st[field]=snapshot[field]
                self._recovered_matches=True
            self._check_paused()  # an answer that came after the room was stopped isn't applied
            self.apply(st)
            had_cache = self.cached
            self.cached = True
            self.behind = int(st.get("behind") or 0)
            self.received += len(st.get("events") or []) if self.behind or self.received else 0
            self.synced = self.synced or not self.behind
            if self.cursor != self.saved or not had_cache:
                self._save_cursor()
        with self._saved_progress_lock:
            saved_progress = self.saved_progress
            if saved_progress:
                candidates, best_comparable = saved_progress
                _share_saved_progress(
                    self.net, self.slug, self, candidates, fork=self.fork, best_comparable=best_comparable,
                    log=lambda line: logger.info("%s: %s", self.slug, line), sync_room=False,
                    forget=self._forget_saved_progress)
                # every candidate was sent, refused or skipped; a transport failure raised above and kept the rest
                self.saved_progress = None
                self._save_saved_progress()

        if not self.fork:
            from .room_matches import pump
            pump(self)
            from . import deep_room
            deep_room.pump(self)

    def _save_saved_progress(self) -> None:
        """Keep queued work in its own small table, not in projects.config (parsed on every project access): a guest
        restarted while waiting can still send it."""
        with self._lock:
            proj = self.net.project_row(self.slug)
            with self.net.project_store(self.slug).tx() as db:
                row = db.execute('SELECT config FROM projects WHERE id=?', (proj['id'],)).fetchone()
                cfg = json.loads(row['config']) if row else {}
                key = self._config_key(cfg)
                if key is None:
                    return
                rows = []
                if self.saved_progress:
                    candidates, best_comparable = self.saved_progress
                    rows = [(self.room, self.url, *row) for row in _saved_progress_rows(candidates, best_comparable)]
                if key == PAUSED_LINK:
                    _save_paused_queue(db, proj["id"], rows)
                else:
                    db.execute("DELETE FROM saved_progress WHERE project_id=?", (proj["id"],))
                    _insert_queue(db, proj["id"], rows)
                if cfg[key].pop("saved_progress", None) is not None:
                    db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))

    def _forget_saved_progress(self, name: str) -> None:
        """One queued candidate is done (sent, refused, or no longer applicable): drop just its row, so the rest
        still waits. A transport failure leaves it for the next sync."""
        with self._saved_progress_lock:
            pid = self.project_id if self.project_id is not None else self.net.project_row(self.slug)["id"]
            with self.net.project_store(self.slug).tx() as db:
                # only this room's: the project may have stopped it and joined another meanwhile
                db.execute("DELETE FROM saved_progress WHERE project_id=? AND name=? AND room=? AND url=?",
                           (pid, name, self.room, self.url))
                if self._paused.is_set():
                    cfg = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (pid,)).fetchone()["config"])
                    if self._config_key(cfg) == PAUSED_LINK:
                        _save_paused_queue(db, pid, [row for row in paused_queue(db, pid) if row[2] != name])
            if self.saved_progress:
                candidates, best_comparable = self.saved_progress
                left = [candidate for candidate in candidates if candidate["name"] != name]
                self.saved_progress = (left, best_comparable) if left else None

    def _save_cursor(self) -> None:
        proj = self.net.project_row(self.slug)
        cursor = dict(self.cursor)
        with self.net.project_store(self.slug).tx() as db:
            row = db.execute('SELECT config FROM projects WHERE id=?', (proj['id'],)).fetchone()
            cfg = json.loads(row['config']) if row else {}
            key = self._config_key(cfg)
            if key is not None:  # (left the room meanwhile: nothing to keep)
                cfg[key]["cursor"] = cursor
                cfg[key]["cached"] = self.cached
                db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))
            else:
                return
        self.saved = cursor

    def status(self) -> dict:
        """What the guest's screen says: waiting to be let in, out of the room, getting the host's work (how far),
        in the room, or the host is away."""
        last_contact = max(self.last_ok, self.last_contact)
        if self.refused:  # (out: declined, taken out, or the room closed; `error` says which)
            state = "waiting" if self.error == WAITING else "out"
        elif (self.error and not last_contact) or (last_contact and time.time() - last_contact >= ROOM_QUIET):
            state = "offline"  # (never answered yet and no error: just started, getting the host's work)
        else:
            state = "connected" if self.synced else "syncing"
        return {"state": state, "received": self.received, "behind": self.behind,
                "cached": getattr(self, "cached", False)}

    def apply(self, st: dict) -> None:
        if self.fork:
            return self._apply_fork(st)
        net, slug = self.net, self.slug
        proj = net.project_row(slug)
        pid = proj["id"]
        mine = f"{self.member}."
        if st.get("symbols") is not None or st.get("functions") is not None:
            net.apply_remote_layout(slug, st.get("functions") or [], st.get("symbols") or [])
        from .room_matches import sync_inputs
        sync_inputs(net,slug,st)
        if st.get("context"):
            net.apply_remote_context(slug, st["context"]["header"], st["context"]["version"])
            self.cursor["v"] = st["context"]["version"]
        _in_batches(net, st.get("matched") or [], lambda m: net.apply_remote_match(
            slug, m["vram"], m["matched_source"], m["agent"] or "host",rom_offset=m.get('rom_offset')), project=slug)
        _in_batches(net, st.get("best") or [], lambda b: net.apply_remote_best(slug, b["vram"], b["score"], b["source"],rom_offset=b.get('rom_offset')), project=slug)
        _in_batches(net, st.get("notes") or [], lambda n: net.apply_remote_note(
            slug, n["id"], n["vram"], n["text"], n["agent"] or "host", n["created_at"], n.get("score_before"), n.get("score_after"), n.get("handoff_inputs")), project=slug)
        for ev in st.get("events") or []:
            if ev["kind"] in ("match", "claim", "release", "context", "rename", "split", "collab", "polish", "readable") and not (ev["agent"] or "").startswith(mine):
                net.remote_event(pid, ev["kind"], ev["detail"], ev["agent"] or "host", ev["created_at"])
        self.claims = [c for c in st.get("claims") or [] if not (c["agent"] or "").startswith(mine)]
        self.members = st.get("members") or []
        self.cursor["e"], self.cursor["a"] = st.get("e", self.cursor["e"]), st.get("a", self.cursor["a"])

    def _apply_fork(self, st: dict) -> None:
        """A git project's room: follow the host's commits, then mirror matches, notes, events, claims."""
        net, slug = self.net, self.slug
        pid = net.project_row(slug)["id"]
        mine = f"{self.member}."
        if st.get("head") and st["head"] != self.head:
            self.pull(st.get("branch") or "")
        for m in st.get("matched") or []:
            net.apply_remote_match_named(slug, m["name"], m["agent"] or "host")
        for n in st.get("notes") or []:
            net.apply_remote_note_named(slug, n["function"], n["text"], n["agent"] or "host", n["created_at"], n.get("score_before"), n.get("score_after"), n.get("handoff_inputs"))
        for ev in st.get("events") or []:
            if ev["kind"] in ("match", "claim", "release", "context", "source", "split", "collab", "link", "polish",
                              "readable") \
                    and not (ev["agent"] or "").startswith(mine):
                net.remote_event(pid, ev["kind"], ev["detail"], ev["agent"] or "host", ev["created_at"])
        self.claims = [c for c in st.get("claims") or [] if not (c["agent"] or "").startswith(mine)]
        self.members = st.get("members") or []
        self.cursor["e"] = st.get("e", self.cursor["e"])

    def pull(self, ref: str) -> bool:
        """Bring the host's new commits into this tree (while no agent here is building in it), rebuild what
        changed and measure again. Returns whether anything came."""
        forks = self.net.forks
        proj, fp, _ = forks.get(self.slug)
        data = self._raw("/collab/bundle", {"have": self.head})
        self._check_paused()
        if data:
            with forks._tree(proj).exclusive():
                tip = forkroom.pull(fp.root, data, ref or forkroom.branch(fp.root))
                forks._build_all(proj, fp)
        else:
            tip = self._req("GET", "/collab/state", {"e": self.cursor["e"]}).get("head") or self.head
        self.head = tip
        forkroom.save_head(self.net, self.slug, tip)
        if data:
            forks.sync(self.slug, log=lambda *_: None)
        return bool(data)

    def run(self, every: float = 2.0) -> None:
        def heartbeat():
            problem = ""
            while not self._stop.is_set():
                try:
                    # whoami authenticates (refreshing the host's last_seen) without sending or applying work.
                    # Keep its result separate: a live connection must not erase a failed sync or a refusal.
                    r = self.client.get(f"{self.url}/collab/whoami", params={"room": self.room, "reconcile": "1"},
                                        headers={"authorization": f"Bearer {self.token}", "x-room": self.room},
                                        timeout=httpx.Timeout(HEARTBEAT_TIMEOUT, connect=5))
                    if r.status_code != 200:
                        raise NetworkError(f"host answered {r.status_code}")
                    self.last_contact = time.time()
                    from .project_activity import active
                    from .room_reconcile import launch
                    if active(self.net, self.slug):launch(self, r.json().get("reconcile"))
                except Exception as e:
                    current = type(e).__name__ if isinstance(e, httpx.HTTPError) else str(e)
                    if current != problem:
                        logger.warning("room %s heartbeat failed: %s; retrying", self.slug, current)
                    problem = current
                else:
                    if problem:
                        logger.info("room %s heartbeat recovered", self.slug)
                    problem = ""
                self._stop.wait(HEARTBEAT_EVERY)

        def loop():
            problem = ""
            while not self._stop.is_set():
                try:
                    from .project_activity import active
                    if not active(self.net, self.slug):
                        self._stop.wait(every)
                        continue
                    self.sync()
                except NetworkError as e:
                    if self._paused.is_set():
                        return
                    current = str(e)
                    if current != problem:
                        logger.warning("room %s sync failed: %s; retrying", self.slug, current)
                    problem = current
                except Exception as e:  # keep syncing; show the problem in the GUI
                    self.error = f"{type(e).__name__}: {e}"
                    if self.error != problem:
                        logger.exception("room %s couldn't apply the host's work; retrying", self.slug)
                    problem = self.error
                else:
                    if problem:
                        logger.info("room %s sync recovered", self.slug)
                    problem = ""
                self._stop.wait(0 if self.behind else every)  # catching up: the next page at once
        self._threads = [threading.Thread(target=heartbeat, daemon=True, name=f"room-heartbeat-{self.slug}"),
                         threading.Thread(target=loop, daemon=True, name=f"link-{self.slug}")]
        for thread in self._threads:
            thread.start()

    def stop(self) -> None:
        self._stop.set()


def _hello(http: httpx.Client, link: str) -> tuple[str, str, dict]:
    url, code = parse_invite(link)
    code = code.split("#", 1)[0]
    room_hint = link.split("#room=", 1)[1] if "#room=" in link else ""
    try:
        r = http.get(f"{url}/collab/hello", params={"invite": code, "room": room_hint})
    except httpx.HTTPError:
        raise NetworkError("can't reach that room: is the host's decompdecomp open and sharing?") from None
    hello = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200:
        raise NetworkError(hello.get("error", "the invite didn't work"))
    return url, code, hello


def _project_configs(net, slug=None):
    """Discover catalog slugs; operational configuration belongs to each project."""
    for row in net.store.all('SELECT slug, config FROM projects'):
        if slug is not None and row['slug'] != slug:
            continue
        store = net.project_store(row['slug'])
        current = row if store is net.store else store.one('SELECT slug,config FROM projects WHERE slug=?', row['slug'])
        if current is None:
            raise NetworkError(f"Project {row['slug']!r} is missing from its database. Restore it from backup.")
        yield current


def _linked_project(net, sha1: str | None, room: str):
    for p in _project_configs(net):
        cfg = json.loads(p["config"])
        if forkroom.project_identity(cfg) == sha1:
            if (cfg.get("link") or {}).get("room") == room:
                return p["slug"], cfg["link"]
            _refuse_stopped(p["slug"], cfg, room)
    return None, None


def _saved_progress(net, *, slug: str | None = None, identity: str | None = None,
                    room: str | None = None, url: str | None = None) -> list[dict]:
    candidates = []
    for project in _project_configs(net, slug):
        cfg = json.loads(project["config"])
        if identity is not None and forkroom.project_identity(cfg) != identity:
            continue
        linked = cfg.get("link") or cfg.get(PAUSED_LINK) or {}
        if room is not None and linked.get("room") is not None:
            linked_url = str(linked.get("url") or "").rstrip("/")
            if linked["room"] != room or (url is not None and linked_url != url.rstrip("/")):
                continue
        proj = net.project_row(project["slug"])
        candidates.extend(dict(row) for row in net.project_store(proj['id']).all(
            "SELECT f.name, f.vram, f.size, f.status, f.matched_source, f.best_score, f.best_source "
            "FROM functions f WHERE f.project_id=? AND "
            "((f.status='matched' AND f.matched_source IS NOT NULL) OR "
            "(f.status='open' AND f.best_score IS NOT NULL AND f.best_source IS NOT NULL))", proj["id"]))
    return candidates


def _join_progress(log, phase, **counts):
    """Publish a foreground snapshot without requiring every background sync logger to support it."""
    if hasattr(log, 'progress'):
        log.progress({'phase': phase, **counts})


def _share_saved_progress(net, slug: str, link: Link, candidates: list[dict], *, fork: bool,
                          best_comparable: bool = False, log, sync_room: bool = True,
                          forget=None) -> None:
    """Send stronger saved work to the host; matches are always rechecked there. A candidate the host refuses is
    dropped (and logged) on its own, so it can't wedge the ones after it; only a host we can't reach leaves the rest
    for the next sync."""
    if not candidates:
        return
    _join_progress(log, "Comparing your saved work with the host")
    log(f"Comparing {len(candidates)} saved functions with the host's existing results.")
    state = link._req("GET", "/collab/state", link.cursor | {"fresh": 1})
    matched_names = {row["name"] for row in state.get("matched", [])}
    host_functions = {(row["vram"],row['name']): row for row in state.get("functions", [])}
    host_best = {row["vram"]: row["score"] for row in state.get("best", [])}
    local_names = set()
    if fork:
        proj = net.project_row(slug)
        local_names = {row["name"] for row in net.project_store(proj['id']).all("SELECT name FROM functions WHERE project_id=?", proj["id"])}

    def done(candidate: dict) -> None:
        if forget is not None:
            forget(candidate["name"])

    transfers = []
    skipped = 0
    for candidate in candidates:
        if fork:
            function = candidate["name"]
            if candidate["status"] != "matched" or function in matched_names:
                done(candidate)
                continue
            if function not in local_names:
                skipped += 1
                done(candidate)
                continue
        else:
            host_fn = host_functions.get((candidate["vram"],candidate['name']))
            if host_fn is None or host_fn["size"] != candidate["size"] or host_fn["name"] != candidate["name"]:
                skipped += 1
                done(candidate)
                continue
            function = host_fn["name"]
            if candidate['name'] in matched_names:
                done(candidate)
                continue
        if candidate["status"] == "matched":
            transfers.append(("match", function, candidate["matched_source"], None, candidate))
        elif not fork and best_comparable and (host_best.get(candidate["vram"]) is None
                                               or candidate["best_score"] < host_best[candidate["vram"]]):
            transfers.append(("best", function, candidate["best_source"], candidate["best_score"], candidate))
        else:
            done(candidate)

    matches = best_attempts = 0
    if transfers:
        agent, _ = net.local_agent("saved-progress")
    total = len(transfers)
    log(f"Sending {total} saved functions to the host. Each is checked there before it counts.")
    for index, (kind, function, source, score, candidate) in enumerate(transfers, 1):
        _join_progress(log, "Host checking saved work", finished=index-1, total=total,
                       function=function, confirmed=matches, submitted=best_attempts)
        log(f"Host checking saved function {index} of {total}: {function}")
        try:
            if kind == "match":
                result = link.attempt(agent, function, source)
                if result.get("matched"):
                    matches += 1
                else:
                    log(f"Saved match for {function} wasn't confirmed by the host (score {result.get('score')}).")
            else:
                link.call("/collab/best", agent, function=function, source=source, score=score)
                best_attempts += 1
        except Refused as e:
            log(f"The host refused saved progress for {function}: {e}")
            done(candidate)
        except NetworkError as e:
            log(f"Couldn't send saved progress for {function}: {e}")
            raise
        else:
            done(candidate)
        _join_progress(log, "Host checking saved work", finished=index, total=total,
                       function=None, confirmed=matches, submitted=best_attempts)

    _join_progress(log, "Synchronizing the host's results")
    if sync_room:
        try:
            link.sync()
        except NetworkError as e:
            log(f"Couldn't sync the room after sending saved progress: {e}")
    if matches or best_attempts:
        log(f"The host confirmed {matches} saved match{'es' if matches != 1 else ''}; "
            f"submitted {best_attempts} better attempt{'s' if best_attempts != 1 else ''}.")
    if skipped:
        log(f"Skipped {skipped} saved result{'s' if skipped != 1 else ''} whose function layout or name differs.")


def reconnect(net, slug: str, link: str, log=print, client: httpx.Client | None = None, start: bool = True) -> str:
    """Guest: the host restarted and shared a new link. Reconnect this project as the same member if the host still
    knows us, or join again with the invite."""
    http = client or httpx.Client(timeout=httpx.Timeout(60, connect=15))
    _join_progress(log, "Connecting to the host")
    url, code, hello = _hello(http, link)
    proj = net.project_row(slug)
    cfg = json.loads(proj["config"])
    if forkroom.project_identity(cfg) != hello.get("sha1"):
        raise NetworkError(f"that link is for {hello['title']}, a different game than this project")
    _refuse_stopped(slug, cfg, hello["room"])
    info = dict(cfg.get("link") or {})
    if info.get("token"):
        r = http.get(f"{url}/collab/whoami", params={"room": hello["room"]},
                     headers={"authorization": f"Bearer {info['token']}", "x-room": hello["room"]})
        if r.status_code == 200:
            old = net.links.pop(slug, None)
            if old is not None:
                old.stop()
            net.link_project(slug, info | {"url": url, "room": hello["room"], "member": r.json()["name"]},
                             client=client, start=start)
            log(f"reconnected to {hello['title']} as {r.json()['name']}")
            return slug
    name = info.get("member") or "friend"
    r = http.post(f"{url}/collab/join?room={hello['room']}", json={"invite": code, "name": name, "sha1": hello["sha1"]})
    joined = r.json()
    if r.status_code != 200:
        raise NetworkError(joined.get("error", "couldn't join"))
    if joined["name"].lower() != name.lower():
        log(f"the name {name} was taken in this room: you're {joined['name']}")
    old = net.links.pop(slug, None)
    if old is not None:
        old.stop()
    net.link_project(slug, {"url": url, "room": hello["room"], "token": joined["token"], "member": joined["name"],
                            "host_title": hello["title"], "head": info.get("head", "")}, client=client, start=start)
    log(f"joined {hello['title']} again as {joined['name']}")
    return slug


def _in_batches(net, items: list, apply_one, size: int = 500, *, project: str) -> None:
    """What the host sent, a few hundred at a time: each batch is one commit, and the database isn't held for a whole
    room's worth at once. Failed project edits roll back together (the next sync does them again)."""
    if not items:
        return
    store = net.project_store(project)
    for at in range(0, len(items), size):
        batch = items[at:at + size]
        if store is not net.store:
            # Shared identities cannot be created inside a project transaction.
            # The legacy file retains its original all-or-nothing batch rollback.
            for name in sorted({item['agent'] or 'host' for item in batch if 'agent' in item}):
                net._remote_agent(name)
        try:
            with store.tx():
                for item in batch:
                    apply_one(item)
        except BaseException:
            net._remote_ids.clear()  # (a member made in the batch that was undone)
            raise


def project_game(net, slug: str) -> Path:
    """Use an existing project's local game; joining still verifies its identity with the host."""
    proj = net.project_row(slug)
    if proj is None:
        raise NetworkError("This project is no longer open. Open it again or choose a game file when joining.")
    cfg = json.loads(proj['config'])
    root = Path(proj['root'])
    if net.fork_slug(slug):
        _, fp, own = net.forks.get(slug)
        relative = fp.needs(own.get('version')).get('path')
    else:
        # `file` can be an analysis image (the game with donor overlay banks appended, or a flat image a split
        # made): the host's identity is the game the user picked, kept as `program` (`donor_analysis_base` in
        # older donor projects).
        rom_cfg = cfg.get('rom', {})
        relative = rom_cfg.get('program') or rom_cfg.get('donor_analysis_base') or rom_cfg.get('file')
    if relative and (root / relative).is_file():
        return root / relative
    if relative and net.fork_slug(slug) and (root / relative).is_dir():
        folder = root / relative
        candidates = [folder / 'sys' / 'main.dol'] + sorted(p for p in folder.iterdir() if p.is_file())[:32]
        identity = forkroom.project_identity(cfg)
        for candidate in candidates:
            if candidate.is_file() and identity and forkroom.game_identity(candidate) == identity:
                return candidate
    raise NetworkError("This project's original game file is no longer available. Restore its game copy, or use New project → Join a team's room to choose a file.")


def fetch_game(link: str, folder: Path, log=print, client: httpx.Client | None = None) -> Path:
    """Copy a room's game file from the host into `folder`, for a host that is another of your own computers (it
    refuses any other: /collab/game). Returns the file; joining still checks it is the host's game."""
    url, code = parse_invite(link)
    room = link.split("#room=", 1)[1] if "#room=" in link else ""
    http = client or httpx.Client(timeout=httpx.Timeout(60, connect=15))
    folder.mkdir(parents=True, exist_ok=True)
    try:
        with http.stream("GET", f"{url}/collab/game", params={"room": room}) as r:
            if r.status_code != 200:
                r.read()
                try:
                    why = r.json().get("error", "")
                except ValueError:
                    why = ""
                raise NetworkError(why or "that computer wouldn't send its game; pick your own copy of it instead")
            match = re.search(r'filename="?([^";]+)', r.headers.get("content-disposition", ""))
            dest = folder / (Path(match.group(1)).name if match else "game.bin")
            total, done, shown = int(r.headers.get("content-length") or 0), 0, 0.0
            with open(dest, "wb") as out:
                for chunk in r.iter_bytes(1 << 20):
                    getattr(log, "check_cancel", lambda: None)()
                    out.write(chunk)
                    done += len(chunk)
                    if time.time() - shown > 1:
                        shown = time.time()
                        _join_progress(log, "Copying the game from your other computer", done=done, total=total)
    except httpx.HTTPError:
        raise NetworkError("can't reach that computer: is its decompdecomp open and sharing the room?") from None
    return dest


def join_room(net, link: str, name: str, rom: bytes | Path, log=print, client: httpx.Client | None = None,
              start: bool = True) -> str:
    """Guest: check the invite, check the ROM is the same game, import it locally, join, link. Returns the slug.
    If this game is already linked to that room here, reconnect instead (no ROM needed). `rom`: the game's bytes or
    the file (a GameCube or Wii disc is gigabytes: never read whole)."""
    from .. import consoles

    http = client or httpx.Client(timeout=httpx.Timeout(60, connect=15))
    _join_progress(log, "Connecting to the host")
    url, code, hello = _hello(http, link)
    slug, _info = _linked_project(net, hello["sha1"], hello["room"])
    if slug:
        return reconnect(net, slug, link, log=log, client=client, start=start)
    if not rom:
        raise NetworkError("pick your own copy of the game to join")
    _check_name(name)  # the host would refuse it after the import: catch it before the slow split
    if hello.get("kind") == "fork":
        return _join_fork(net, http, url, code, hello, name, rom, log, client, start)
    if isinstance(rom, Path):
        rom = rom.read_bytes()
    _join_progress(log, "Checking your game matches the host")
    picked = consoles.identify(rom).read_game(rom)
    if picked.info["sha1"] != hello["sha1"]:
        raise NetworkError(f"this ROM isn't the same as the host's: the room is for {hello['title']} "
                           f"({hello['game_code']}, {hello['region']}), and every member needs their own copy of exactly that version")
    log(f"joining {hello['title']} ({hello['functions']} functions, {hello['matched']} matched)")
    # #80: import before joining, so a join the host refuses (a bad name) or a guest that quits while the game is
    # split never leaves a member behind on the host. An import that was already there stays if the join fails.
    before = {p["slug"] for p in net.store.all("SELECT slug FROM projects")}
    _join_progress(log, "Opening your local project")
    slug = net.import_rom(rom, toolchain=hello["compiler"]["toolchain"], flags=hello["compiler"]["flags"],
                          confirmed=True, log=log)
    try:
        # What travels is worked out before the join: a corrupt progress folder, an unknown compiler or a disk
        # error must not leave a member on the host and an imported project here (#80).
        candidates = _saved_progress(net, slug=slug)
        best_comparable = json.loads(net.project_row(slug)["config"]).get("compiler") == hello["compiler"]
        r = http.post(f"{url}/collab/join?room={hello['room']}", json={"invite": code, "name": name, "sha1": hello["sha1"]})
        joined = r.json()
        if r.status_code != 200:
            raise NetworkError(joined.get("error", "couldn't join"))
    except Exception:
        if slug not in before:  # the project was imported for this join and won't be linked now
            root = net.project_row(slug)["root"]
            net.remove_project(slug)
            shutil.rmtree(root, ignore_errors=True)
        raise
    if joined["name"].lower() != name.lower():
        log(f"the name {name} was taken in this room: you're {joined['name']}")
    # the imported project's saved work goes with us: the host rechecks every match before it counts
    room_link = net.link_project(slug, {"url": url, "room": hello["room"], "token": joined["token"],
                                        "member": joined["name"], "host_title": hello["title"]},
                                 client=client, start=False)
    if candidates:
        room_link.saved_progress = (candidates, best_comparable)
        room_link._save_saved_progress()
        if not joined.get("waiting"):
            try:
                _share_saved_progress(net, slug, room_link, candidates, fork=False,
                                      best_comparable=best_comparable, log=log, sync_room=False,
                                      forget=room_link._forget_saved_progress)
            except NetworkError as e:
                log(f"Couldn't send saved progress yet: {e}")
            else:
                room_link.saved_progress = None
                room_link._save_saved_progress()
                try:
                    room_link.sync()
                except NetworkError as e:
                    log(f"Couldn't sync the room after sending saved progress: {e}")
    _join_progress(log, "Finishing room setup")
    if start:
        room_link.run()
    log(f"linked as {joined['name']}: your agents now work with the room")
    return slug


def _join_fork(net, http: httpx.Client, url: str, code: str, hello: dict, name: str, game: bytes | Path, log,
               client: httpx.Client | None, start: bool) -> str:
    """Join a git project's room: the host's tree (forkroom.clone), the member's own copy of the game placed where
    the project wants it and built with the member's own tools, then linked."""
    import tempfile

    from .. import consoles

    _check_name(name)  # the host would refuse it after the download: catch it before any of the work
    if not shutil.which("git"):  # the tree comes as git history (forkroom.clone): Windows has no git of its own
        raise NetworkError("joining this room needs git: install it from https://git-scm.com, then join again")
    tmp = None
    if not isinstance(game, Path):
        tmp = tempfile.NamedTemporaryFile(prefix="decomp-join-", suffix=".game", delete=False)
        tmp.write(game)
        tmp.close()
        game = Path(tmp.name)
    try:
        if hello.get("sha1") and forkroom.game_identity(game) != hello["sha1"]:
            raise NetworkError(f"this isn't the same game as the host's: the room is for {hello['title']} "
                               f"({consoles.name(hello.get('platform'))}, "
                               f"{hello.get('version') or 'the same version'}), and every member needs their own copy of "
                               "exactly that version")
        candidates = _saved_progress(net, identity=hello.get("sha1"), room=hello["room"], url=url) \
            if hello.get("sha1") else []
        log(f"joining {hello['title']} ({hello['functions']} functions, {hello['matched']} matched)")
        r = http.post(f"{url}/collab/join?room={hello['room']}", json={"invite": code, "name": name, "sha1": hello.get("sha1") or ""})
        joined = r.json()
        if r.status_code != 200:
            raise NetworkError(joined.get("error", "couldn't join"))
        if joined["name"].lower() != name.lower():
            log(f"the name {name} was taken in this room: you're {joined['name']}")
        headers = {"authorization": f"Bearer {joined['token']}", "x-room": hello["room"]}
        if joined.get("waiting"):  # the host's files come only to members it let in
            log("waiting for the host to let you in")
            _join_progress(log, "Waiting for the host to approve your join")
            _wait_to_be_let_in(http, url, hello["room"], headers)

        def get_bundle(have: str) -> bytes:
            res = http.get(f"{url}/collab/bundle", params={"have": have, "room": hello["room"]}, headers=headers,
                           timeout=httpx.Timeout(600, connect=15))
            if res.status_code == 204:
                return b""
            if res.status_code != 200:
                raise NetworkError((res.json() if res.headers.get("content-type", "").startswith("application/json")
                                    else {}).get("error") or "the host couldn't send the project")
            return res.content

        slug = net.forks._free_slug(re.sub(r"[^a-z0-9]+", "-", hello["title"].lower()).strip("-")[:40] or "room")
        dest = net.workspace / slug
        try:
            _join_progress(log, "Receiving the host's project files")
            forkroom.clone(dest, hello, get_bundle, log=log)
            forkroom.register_member(net, slug, dest, hello, hello["title"])
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        info = {"url": url, "room": hello["room"], "token": joined["token"], "member": joined["name"],
                "host_title": hello["title"], "head": forkroom.head(dest)}
        room_link = net.link_project(slug, info, client=client, start=False)  # its agents wait for the room from the start
        _join_progress(log, "Building the room project locally")
        log("building the project with your copy of the game and your tools")
        net.forks.setup(slug, game, game.name if tmp is None else "", log=log, move=tmp is not None)
        if candidates:
            room_link.saved_progress = (candidates, False)
            room_link._save_saved_progress()
            try:
                _share_saved_progress(net, slug, room_link, candidates, fork=True, log=log, sync_room=False,
                                      forget=room_link._forget_saved_progress)
            except NetworkError as e:
                log(f"Couldn't send saved progress yet: {e}")
            else:
                room_link.saved_progress = None
                room_link._save_saved_progress()
                try:
                    room_link.sync()
                except NetworkError as e:
                    log(f"Couldn't sync the room after sending saved progress: {e}")
        if start:
            room_link.run()
        log(f"linked as {joined['name']}: your agents now work with the room")
        return slug
    finally:
        if tmp is not None:
            Path(tmp.name).unlink(missing_ok=True)


def _wait_to_be_let_in(http: httpx.Client, url: str, room: str, headers: dict) -> None:
    end = time.monotonic() + LET_IN_WAIT
    while time.monotonic() < end:
        try:
            r = http.get(f"{url}/collab/whoami", params={"room": room}, headers=headers)
        except httpx.HTTPError:  # the host's connection blinked: look again
            r = None
        if r is not None and r.status_code == 200:
            return
        error = (r.json() if r is not None and r.headers.get("content-type", "").startswith("application/json")
                 else {}).get("error", WAITING)
        if error != WAITING:
            raise NetworkError(f"the host didn't let you in ({error})")
        time.sleep(LET_IN_EVERY)
    raise NetworkError("the host hasn't let you in yet: join again once they have")


def cloudflared_available() -> bool:
    return toolchains.get("cloudflared").supported or bool(shutil.which("cloudflared"))


_addresses: tuple[float, list[dict]] = (0.0, [])


def local_addresses() -> list[dict]:
    """Addresses teammates might reach this computer at: the LAN address, and Tailscale's when it's installed."""
    global _addresses
    if time.time() - _addresses[0] < 600:
        return _addresses[1]
    _addresses = (time.time(), _local_addresses())
    return _addresses[1]


# Where the desktop installs put Tailscale's command: neither is on the PATH, so the app, which most people use, hid it.
TAILSCALE_PROGRAMS = ("/Applications/Tailscale.app/Contents/MacOS/Tailscale",
                      "~/Applications/Tailscale.app/Contents/MacOS/Tailscale",
                      "C:/Program Files/Tailscale/tailscale.exe", "C:/Program Files (x86)/Tailscale/tailscale.exe")


def tailscale_program() -> str | None:
    """Tailscale's command line: on the PATH, else where its macOS and Windows apps install it."""
    if found := shutil.which("tailscale"):
        return found
    for candidate in TAILSCALE_PROGRAMS:
        path = Path(candidate).expanduser()
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    return None


def tailscale_status() -> dict | None:
    """`tailscale status --json`, or None without a running Tailscale."""
    ts = tailscale_program()
    if not ts:
        return None
    try:
        res = subprocess.run([ts, "status", "--json"], capture_output=True, text=True, timeout=5,
                             encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        status = json.loads(res.stdout)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return status if isinstance(status, dict) else None


def tailscale_self() -> tuple[str, list[str]] | None:
    """(this computer's tailnet DNS name, its IPv4 tailnet addresses), or None without a running Tailscale."""
    if (status := tailscale_status()) is None:
        return None
    me = status.get("Self") or {}
    return (me.get("DNSName") or "").rstrip("."), [a for a in me.get("TailscaleIPs") or [] if "." in a]


def tailscale_owner() -> str | None:
    """The id of the Tailscale account this computer is signed in to (the same one `tailscale whois` reports for
    each of your other computers), or None when it isn't known."""
    me = ((tailscale_status() or {}).get("Self") or {})
    return str(me["UserID"]) if me.get("UserID") else None


_own_cache = weakref.WeakKeyDictionary()  # net -> (when, listing)
_own_lock = threading.Lock()
OWN_LIST_SECONDS = 30  # the list is asked every 30 s by each of your computers; with hundreds of projects it takes seconds


def own_projects(net) -> list[dict]:
    """own_listing, kept for 30 seconds."""
    with _own_lock:
        at, kept = _own_cache.get(net, (0.0, []))
        if time.time() - at < OWN_LIST_SECONDS:
            return kept
        kept = own_listing(net)
        _own_cache[net] = (time.time(), kept)
        return kept


# what a project's line in the project list shows (sidebar.js), so one on another computer looks the same there
ROW_FACTS = ("platform_short", "platform_name", "origin", "ready", "bytes", "matched_bytes", "set_aside", "set_aside_bytes")


def row_facts(net, slug: str, summary: dict | None = None) -> dict:
    try:
        summary = summary or net.summary(slug)
    except Exception:  # noqa: BLE001  (the project is still listed, without its console and progress)
        return {}
    return {k: summary[k] for k in ROW_FACTS if summary.get(k) is not None}


def own_listing(net) -> list[dict]:
    """Every project of this computer that another of your computers could join, as /collab/mine lists them:
    {"room" (the project's slug), "kind", "title", "game_code", "region", "sha1", "functions", "matched", "members",
    "address": None, "invite": None, "shared": False}. Projects that are themselves joined to someone's room, can't be
    read, or are source trees not built yet are left out."""
    found = []
    with net.summary_batch() as projects:
        for p in projects:
            try:
                s = net.summary(p["slug"])
                cfg = json.loads((net.peek_project(p["id"], "SELECT config FROM projects WHERE id=?", p["id"]) or {}).get("config") or "{}")
            except Exception:  # noqa: BLE001  (one project that can't be read doesn't hide the others)
                continue
            if (s.get("room") == "guest" or s.get("broken") or s.get("missing") or s.get("progress_error")
                    or (s.get("kind") == "fork" and not s.get("ready")) or not s.get("functions")):
                continue
            rom = s.get("rom") or {}
            found.append({"room": s["slug"], "kind": s.get("kind") or "rom", "title": s["title"],
                          "game_code": rom.get("game_code") or "", "region": rom.get("region") or "",
                          "sha1": forkroom.project_identity(cfg), "functions": s["functions"], "matched": s["matched"],
                          "members": 0, "address": None, "invite": None, "shared": False} | row_facts(net, s["slug"], s))
    return found


def request_share(address: str, room: str, client: httpx.Client | None = None) -> str:
    """Ask another of your computers (its tailnet name or address, as `address`) to share one of its projects, and
    return the invite link it made."""
    http = client or httpx.Client(timeout=httpx.Timeout(60, connect=15))
    try:
        r = http.post(f"{address}/collab/share", params={"room": room})
    except httpx.HTTPError:
        raise NetworkError("can't reach that computer: is its decompdecomp open and sharing its projects with your computers?") from None
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code != 200 or not data.get("link"):
        raise NetworkError(data.get("error") or "that computer wouldn't share the project")
    return data["link"]


_accounts: dict[str, tuple[float, bool]] = {}


def same_account(ip: str) -> bool:
    """Whether `ip` is another computer signed in to this computer's own Tailscale account: it must be a tailnet
    address, and `tailscale whois` must name the account this computer is signed in to. Cached for a minute."""
    import ipaddress

    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if not (addr in ipaddress.ip_network("100.64.0.0/10") or addr in ipaddress.ip_network("fd7a:115c:a1e0::/48")):
        return False
    at, known = _accounts.get(ip, (0.0, False))
    if time.time() - at < 60:
        return known
    ts, owner, ok = tailscale_program(), tailscale_owner(), False
    if ts and owner:
        try:
            res = subprocess.run([ts, "whois", "--json", ip], capture_output=True, text=True, timeout=5,
                                 encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
            who = (json.loads(res.stdout).get("UserProfile") or {}).get("ID")
            ok = who is not None and str(who) == owner
        except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
            ok = False
    _accounts[ip] = (time.time(), ok)
    return ok


def _local_addresses() -> list[dict]:
    import socket

    out = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 9))  # no packet is sent: this only picks the outgoing interface
            ip = sock.getsockname()[0]
        if not ip.startswith("127."):
            out.append({"label": "this network (LAN)", "address": f"http://{ip}:6481"})
    except OSError:
        pass
    if (me := tailscale_self()) is not None:
        name, ips = me
        if name or ips:
            out.append({"label": "Tailscale (your tailnet)", "address": f"http://{name or ips[0]}:6481"})
    return out
