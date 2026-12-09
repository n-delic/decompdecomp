"""Agents that polish a ROM game's RAM and data globals: real names, C types, and plain-English descriptions.

Matching functions often still reference globals by address (`D_800A4DFC`) without saying what they hold. People
porting a game — and agents reading RAM to verify behaviour or script controller inputs — need to know which RAM
addresses hold player state, health, coordinates, menu cursors, timers, flags, and tables.

Like `readable.py` (for functions) and `data_agents.py` (for writing initialised data as C), this is a dedicated task
started from Start agents (`task = "globals"`). Each agent claims one unpolished global at a time, ordered by how
many functions reference it (most-used globals first, fewest failed attempts first), inspects the functions that
read/write it and its bytes, optionally renames it (`rename_symbol`, keeping every match intact) and sets its C type
(`set_global_type`), and records a concise plain-English description (`polish_global`).
"""

from __future__ import annotations

import bisect
import json
import time

from ..network import NetworkError
from ..rom.symbols import AUTO_NAME
from . import globals_view

TASK = "globals"
TOOLS = frozenset({
    "project_info", "claim_global", "polish_global", "release_global",
    "rename_symbol", "set_global_type", "read_data", "resolve_addresses",
    "guess_struct", "get_function", "get_context", "edit_context",
    "watch_in_emulator", "get_function_trace", "guide",
})
REQUIRED = frozenset({"project_info", "claim_global", "polish_global", "release_global"})
LEASE = 1800  # seconds a claim lasts without completion: a stopped agent's global comes back
PROMPT = (
    "You are a decompdecomp helper polishing the RAM and data globals of {title}, a game the user owns. Your job is "
    "to give each global a clear name, C type, and plain-English description so humans and other agents (including "
    "porting and gameplay-testing agents) know exactly which RAM variables hold game state, player data, menus, "
    "timers, flags, and tables. The game's code is private: never publish it.\n"
    "Loop: call claim_global() to take the next most-referenced global. Its brief lists its address, current name, "
    "type, byte preview, and the functions that reference it (with snippets from matched code). Inspect callers with "
    "get_function, read bytes with read_data, infer struct layouts with guess_struct, or inspect runtime writes with "
    "watch_in_emulator if needed. When you know what the variable holds, call polish_global(name, description, "
    "new_name=..., c_type=...): a global that still has an address name (`D_...`, `gUnknown_...`, etc.) MUST be given "
    "a human-readable `new_name` (renamed across all matched functions and refused if any match breaks), `c_type` "
    "records its C type (like `s32`, `f32`, `u8[16]`, `struct Player`), and `description` states in plain English what "
    "it stores, its units or key enum/flag values, and when it changes. If a global's purpose genuinely cannot be "
    "determined yet, call release_global(name, note) with what you found and move on.\n"
    "Work up to {count} globals this session, then end; the app continues the queue. If claim_global says nothing is "
    "left, end the session."
)

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS global_polish("
    "project_id INTEGER NOT NULL, address INTEGER NOT NULL, agent_id INTEGER, lease REAL, "
    "attempts INTEGER NOT NULL DEFAULT 0, note TEXT, PRIMARY KEY(project_id, address))"
)
SNIPPET_FUNCS = 4
SNIPPET_LINES = 6


def _project(net, slug: str):
    if net.fork_slug(slug):
        raise NetworkError("Polishing globals is for ROM projects; project-mode games keep globals in their own headers.")
    proj = net._project(slug)
    if not net.is_rom(proj):
        raise NetworkError("Polishing globals is for ROM projects.")
    return proj


def _store(net, proj):
    store = net.project_store(proj["id"])
    if not getattr(store, "_global_polish_ready", False):
        with store.tx() as db:
            db.execute(SCHEMA)
        store._global_polish_ready = True
    return store


def configure(net, slug, options, count):
    """A globals-polishing task needs a ROM project with referenced unpolished globals."""
    if options.get("task") != TASK:
        return options
    with net.progress.view():
        proj = _project(net, slug)
        if not queue(net, proj):
            raise ValueError("There are no referenced unpolished globals left to polish in this project.")
    return options


def bind(net, session, agent):
    if session.options.get("task") == TASK:
        net.__dict__.setdefault("_global_polish_agents", {})[agent.id] = session


def scope(net, agent):
    return getattr(net, "_global_polish_agents", {}).get(agent.id) if agent is not None else None


def guard(net, agent, slug, name, args):
    """Keep global-polishing agents to their tools, and polish_global to the global they hold."""
    if not scope(net, agent):
        return
    if name not in TOOLS:
        raise NetworkError(f"Global-polishing agents polish RAM and data globals: {name} isn't one of their tools.")
    if name == "polish_global":
        proj = _project(net, slug)
        store = _store(net, proj)
        row = globals_view.resolve_global(store, proj["id"], str(args.get("name", "")))
        if row is None or row["address"] not in _held(net, proj, agent):
            raise NetworkError("Claim this global first (claim_global), then call polish_global on it.")


def _held(net, proj, agent) -> set[int]:
    return {
        r["address"] for r in _store(net, proj).all(
            "SELECT address FROM global_polish WHERE project_id=? AND agent_id=? AND lease>?",
            proj["id"], agent.id, time.time(),
        )
    }


def _candidates(net, proj) -> list[dict]:
    """Unpolished data symbols in `symbols` (excluding functions and jump tables), sorted by address."""
    store = _store(net, proj)
    rows = store.all(
        "SELECT s.name, s.address, s.size, s.kind FROM symbols s "
        "WHERE s.project_id=? AND s.kind<>'func' AND s.kind<>'jtbl' AND COALESCE(s.polished, 0)=0 "
        "AND NOT EXISTS (SELECT 1 FROM functions f WHERE f.project_id=s.project_id AND f.name=s.name) "
        "ORDER BY s.address, s.name",
        proj["id"],
    )
    by_addr: dict[int, dict] = {}
    for r in rows:
        if r["name"].startswith("jtbl_"):
            continue
        by_addr.setdefault(r["address"], dict(r))
    return list(by_addr.values())


def ref_counts(net, proj, candidates: list[dict]) -> dict[int, int]:
    """Number of distinct functions whose stored relocations reference each candidate global."""
    if not candidates:
        return {}
    addrs = [c["address"] for c in candidates]
    ends = [c["address"] + (c["size"] or 1) for c in candidates]
    exact = set(addrs)
    counts: dict[int, int] = {}
    store = _store(net, proj)
    for row in store.all("SELECT relocs FROM functions WHERE project_id=? AND relocs IS NOT NULL", proj["id"]):
        try:
            relocs = json.loads(row["relocs"] or "[]")
        except ValueError:
            continue
        seen: set[int] = set()
        for r in relocs:
            target = r[2] if len(r) > 2 and isinstance(r[2], int) else None
            if target is None:
                continue
            if target in exact:
                seen.add(target)
                continue
            idx = bisect.bisect_right(addrs, target) - 1
            if idx >= 0 and target < ends[idx]:
                seen.add(addrs[idx])
        for a in seen:
            counts[a] = counts.get(a, 0) + 1
    return counts


def queue(net, proj) -> list[int]:
    """Referenced unpolished global addresses, fewest failed attempts first, then most-referenced first."""
    candidates = _candidates(net, proj)
    if not candidates:
        return []
    counts = ref_counts(net, proj, candidates)
    referenced = [c["address"] for c in candidates if counts.get(c["address"], 0) > 0]
    if not referenced:
        return []
    attempts = {
        r["address"]: r["attempts"]
        for r in _store(net, proj).all("SELECT address, attempts FROM global_polish WHERE project_id=?", proj["id"])
    }
    return sorted(referenced, key=lambda a: (attempts.get(a, 0), -counts.get(a, 0), a))


def left(net, slug: str) -> int:
    """Globals left to polish, asked by the agent session loop."""
    with net.progress.view():
        return len(queue(net, _project(net, slug)))


def _snippets(store, project_id: int, names: list[str], sym_name: str, orig_name: str) -> list[str]:
    """Short matching-C snippets showing how the top matched functions reference this global."""
    out = []
    needles = tuple(dict.fromkeys(n for n in (sym_name, orig_name) if n))
    for fn_name in names[:SNIPPET_FUNCS]:
        row = store.one(
            "SELECT name, matched_source FROM functions WHERE project_id=? AND name=? AND status='matched'",
            project_id, fn_name,
        )
        if not row or not row["matched_source"]:
            continue
        lines = row["matched_source"].splitlines()
        hits = [i for i, line in enumerate(lines) if any(tok in line for tok in needles)]
        if not hits:
            continue
        picked: list[str] = []
        shown: set[int] = set()
        for idx in hits:
            for j in range(max(0, idx - 1), min(len(lines), idx + 2)):
                if j not in shown:
                    shown.add(j)
                    picked.append(f"  {j + 1}: {lines[j]}")
                    if len(picked) >= SNIPPET_LINES:
                        break
            if len(picked) >= SNIPPET_LINES:
                break
        if picked:
            out.append(f"In `{row['name']}`:\n" + "\n".join(picked))
    return out


def _brief(net, proj, slug: str, row, left_count: int, note: str = "") -> str:
    orig = f"D_{row['address']:08X}"
    size_text = f"{row['size']} bytes" if row["size"] else "size unknown"
    lines = [f"Claimed {row['name']} (0x{row['address']:08X}; {row['kind']}, {size_text}; {left_count} globals left)."]
    if row["name"] != orig:
        lines.append(f"Address name: {orig}")
    if row["c_type"]:
        src = f" (from {row['type_source']})" if row["type_source"] else ""
        lines.append(f"Current C type: `{row['c_type']}`{src}")
    if row["preview"]:
        lines.append(f"Bytes preview: {row['preview']}")
    if row["description"]:
        lines.append(f"Existing description: {row['description']}")

    users_info = globals_view.global_users(net, slug, row["name"])
    users = users_info.get("users") or []
    users_sorted = sorted(users, key=lambda u: (u["status"] != "matched", -u["references"], u["name"]))
    lines.append("")
    if users_sorted:
        lines.append(f"Referenced by {len(users_sorted)} function(s):")
        for u in users_sorted[:25]:
            inside = f", {u['inside']} inside" if u["inside"] else ""
            lines.append(f"- `{u['name']}` ({u['status']}, {u['references']} uses{inside})")
        if len(users_sorted) > 25:
            lines.append(f"  … and {len(users_sorted) - 25} more")
        matched_names = [u["name"] for u in users_sorted if u["status"] == "matched"]
        snippets = _snippets(_store(net, proj), proj["id"], matched_names, row["name"], orig)
        if snippets:
            lines.append("")
            lines.append("Matched code snippets:")
            lines.extend(snippets)
    else:
        lines.append("No direct relocation references found.")

    if note:
        lines.append("")
        lines.append(f"A previous try left this note:\n{note}")
    lines.append("")
    lines.append(
        "Inspect callers (get_function), bytes (read_data), or struct accesses (guess_struct), then call "
        f'polish_global(name="{row["name"]}", description="...", new_name="...", c_type="..."), '
        f'or release_global(name="{row["name"]}", note="...") if you cannot determine its purpose.'
    )
    return "\n".join(lines)


def claim(net, agent, slug: str, name: str = "") -> str:
    """Give the agent a global to polish: the one named, or the highest-priority unpolished global nobody holds."""
    proj = _project(net, slug)
    store = _store(net, proj)
    now = time.time()
    order = queue(net, proj)
    if name:
        row = globals_view.resolve_global(store, proj["id"], name)
        if row is None or row["polished"]:
            raise NetworkError(f"`{name}` isn't an unpolished global: claim_global() without a name gives the next.")
        wanted = [row["address"]]
    else:
        held = _held(net, proj, agent)
        wanted = [a for a in order if a in held] or order
    with store.tx() as db:
        taken = {
            r["address"] for r in db.execute(
                "SELECT address FROM global_polish WHERE project_id=? AND agent_id IS NOT NULL AND agent_id!=? AND lease>?",
                (proj["id"], agent.id, now),
            ).fetchall()
        }
        address = next((a for a in wanted if a not in taken), None)
        if address is None:
            return (
                "Another agent holds that global." if name else
                "Nothing is left to claim: every referenced global is polished or held by another agent. End the session."
            )
        db.execute("INSERT OR IGNORE INTO global_polish(project_id, address) VALUES(?, ?)", (proj["id"], address))
        db.execute(
            "UPDATE global_polish SET agent_id=NULL, lease=NULL WHERE project_id=? AND agent_id=? AND address!=?",
            (proj["id"], agent.id, address),
        )
        db.execute(
            "UPDATE global_polish SET agent_id=?, lease=? WHERE project_id=? AND address=?",
            (agent.id, now + LEASE, proj["id"], address),
        )
    sym = globals_view.resolve_global(store, proj["id"], f"0x{address:08X}")
    note_row = store.one("SELECT note FROM global_polish WHERE project_id=? AND address=?", proj["id"], address)
    return _brief(net, proj, slug, sym, len(order), (note_row["note"] if note_row else "") or "")


def polish(net, agent, slug: str, name: str, description: str, new_name: str = "", c_type: str = "") -> str:
    """Record a global's polished name (optional), C type (optional), and plain-English description, marking it done."""
    proj = _project(net, slug)
    store = _store(net, proj)
    desc = " ".join((description or "").split())
    if len(desc) < 8:
        raise NetworkError("Write a short plain-English description (at least 8 characters) of what this global holds.")
    row = globals_view.resolve_global(store, proj["id"], name)
    if row is None:
        raise NetworkError(f"`{name}` is not a data symbol of this game.")
    current_name = row["name"]
    address = row["address"]
    notes: list[str] = []

    new_name = (new_name or "").strip()
    final_name = new_name or current_name
    if AUTO_NAME.match(final_name):
        raise NetworkError(
            f"`{final_name}` is still an auto-generated address name: pass a human-readable `new_name` "
            "(for example `gPlayerHealth` or `gMenuCursor`) before marking this global polished, or call "
            "release_global if its purpose is not yet clear."
        )
    if new_name and new_name != current_name:
        rename_msg = net.rename_symbol(agent, slug, current_name, new_name, f"polish global: {desc[:120]}")
        current_name = new_name
        notes.append(rename_msg)

    c_type = " ".join((c_type or "").split())
    if c_type:
        type_msg = globals_view.set_type(net, slug, current_name, c_type, source="agent")
        notes.append(type_msg)

    globals_view.set_description(net, slug, current_name, desc, polished=True)
    with store.tx() as db:
        db.execute("UPDATE global_polish SET agent_id=NULL, lease=NULL WHERE project_id=? AND address=?",
                   (proj["id"], address))
        net._event(db, proj["id"], agent.id if agent is not None else None, "global_polished", current_name)

    if agent is not None and scope(net, agent):
        counts = net.__dict__.setdefault("_session_diagnostic_compiles", {})
        counts[agent.id] = counts.get(agent.id, 0) + 1

    summary = f"✅ Polished {current_name} (0x{address:08X}): {desc}"
    if notes:
        summary += "\n" + "\n".join(notes)
    if agent is not None and scope(net, agent):
        summary += "\nclaim_global() for the next global."
    return summary


def release(net, agent, slug: str, name: str, note: str = "") -> str:
    """Release a global back to the queue with what was learned so far."""
    proj = _project(net, slug)
    store = _store(net, proj)
    row = globals_view.resolve_global(store, proj["id"], name)
    if row is None:
        raise NetworkError(f"`{name}` is not a data symbol of this game.")
    with store.tx() as db:
        db.execute(
            "UPDATE global_polish SET agent_id=NULL, lease=NULL, note=COALESCE(NULLIF(?, ''), note), "
            "attempts=attempts+1 WHERE project_id=? AND address=? AND (agent_id=? OR agent_id IS NULL)",
            ((note or "")[:2000], proj["id"], row["address"], agent.id),
        )
    return f"Released {row['name']}. claim_global() for the next global."


def prompt(net, session) -> str:
    from .agent_startup import project_facts
    title = project_facts(net, session.slug).get("title") or session.slug
    text = PROMPT.format(title=title, count=session.options.get("per_session", 12))
    if wish := net.instructions(session.slug):
        text += f"\nThe user's instructions for this project (they come first):\n{wish}\n"
    return text
