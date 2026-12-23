"""Rooms your own computers are sharing, for the Join dialog's "My computers" list (docs/FEATURES.md, "Share with
your own computers").

A computer that shares a room at its tailnet address answers /collab/mine (collab.host_app) for any computer signed in
to the same Tailscale account, with the room and its invite. This module asks each of this computer's online peers, so
the Join dialog can offer "Game, on studio" instead of an invite link to paste. The game still has to be this
computer's own copy of exactly the host's, checked when joining, so nothing about the game travels.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import collab, forkroom, lend

ROOM_PORT = collab.ROOM_PORT
PROBE_SECONDS = 10.0  # a computer with hundreds of projects takes a few seconds to list them (the host caches them)


def ask(address: str) -> list[dict] | None:
    """The rooms the computer at `address` shares with its own account's computers: [] when it shares none,
    None when it didn't answer (decompdecomp isn't open there, or is a version without this)."""
    try:
        reply = httpx.get(f"http://{address}:{ROOM_PORT}/collab/mine", timeout=PROBE_SECONDS)
        if reply.status_code == 403:
            return []  # it answers, but isn't showing its projects to this computer (another account)
        rooms = reply.json().get("rooms") if reply.status_code == 200 else None
        if rooms is None:
            return None
    except (httpx.HTTPError, ValueError, AttributeError):
        return None
    return [r for r in rooms or [] if isinstance(r, dict) and r.get("room")
            and (r.get("shared") is False or (r.get("invite") and r.get("address")))]


def local_games(net) -> dict[str, dict]:
    """sha1 -> {"slug", "rooms": {room: slug of the project joined to it}} for this computer's projects, read
    without opening any project that isn't open already (a game this computer has is joined without choosing a file)."""
    found: dict[str, dict] = {}
    for row in net.store.all("SELECT id, slug FROM projects"):
        cfg = net.peek_project(row["id"], "SELECT config FROM projects WHERE id=?", row["id"])
        cfg = json.loads(cfg["config"]) if cfg else {}
        if sha1 := forkroom.project_identity(cfg):
            item = found.setdefault(sha1, {"slug": row["slug"], "rooms": {}})
            if room := (cfg.get("link") or {}).get("room"):
                item["rooms"][room] = row["slug"]
    return found


def suggested_name(self_name: str) -> str:
    """This computer's tailnet name as a member name (letters, digits, - and _, at most 24)."""
    return re.sub(r"[^A-Za-z0-9_-]", "-", self_name.split(".")[0])[:24].strip("-")


def mine(net, status: dict | None = None, ask=ask) -> dict:
    """{"tailscale": whether Tailscale answered, "name": a member name for this computer, "computers": [{"name",
    "rooms": [{"room", "title", "game_code", "kind", "functions", "matched", "shared", "link" (None until the host shares it: collab.request_share), "have", "joined", "project"}]}]} for
    each online computer of this Tailscale account that shares a room. `have` is this computer's own project of
    that game (its copy is used, so no file is asked for); `joined`: this computer is already in that room."""
    status = collab.tailscale_status() if status is None else status
    if status is None:
        return {"tailscale": False, "name": "", "computers": [], "quiet": []}
    found = lend.own_computers(status)
    games = local_games(net) if found else {}
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(found)))) as pool:
        answers = list(pool.map(lambda computer: ask(computer["address"]), found))
    computers, quiet = [], []
    for computer, rooms in zip(found, answers):
        out = []
        for r in rooms or []:
            mine_ = games.get(r.get("sha1") or "")
            out.append({k: r.get(k) for k in ("room", "title", "game_code", "region", "kind", "functions", "matched")}
                       | {"shared": bool(r.get("invite")), "computer_address": computer["address"],
                          "link": f"{r['address']}/join/{r['invite']}#room={r['room']}" if r.get("invite") else None,
                          "have": mine_["slug"] if mine_ else None,
                          "joined": bool(mine_ and r["room"] in mine_["rooms"]),
                          "project": mine_["rooms"].get(r["room"]) if mine_ else None})
        if out:
            computers.append({"name": computer["name"], "rooms": out})
        else:  # said in the sidebar, so a computer that doesn't show up is explained
            quiet.append({"name": computer["name"], "answered": rooms is not None})
    computers.sort(key=lambda c: c["name"])
    return {"tailscale": True, "name": suggested_name(((status.get("Self") or {}).get("DNSName") or "").rstrip(".")),
            "computers": computers, "quiet": sorted(quiet, key=lambda c: c["name"])}
