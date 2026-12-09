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
import re
import time

from ..network import GAME_CODE, NetworkError
from ..rom.symbols import AUTO_NAME
from . import global_types, globals_view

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
    "Loop: call claim_global() once at the start of the session to take the highest-priority global. Its brief lists "
    "its address, current name, type, any existing context.h declaration, nearby globals, byte preview, and the "
    "functions that reference it (with snippets from matched code). Inspect callers with get_function, read bytes "
    "with read_data, infer struct layouts with guess_struct, or inspect runtime writes with watch_in_emulator only "
    "when the brief isn't already enough. When you know what the variable holds, call polish_global(name, description, "
    "new_name=..., c_type=...): a global that still has an address name (`D_...`, `gUnknown_...`, etc.) MUST be given "
    "a human-readable `new_name` (renamed across all matched functions and refused if any match breaks), `c_type` "
    "records its real C type (like `s32`, `f32`, `u8[16]`, `struct Player` — required unless a real non-placeholder "
    "type is already recorded; m2c placeholders like `M2C_UNK` or `UNK_TYPE` are rejected), and `description` states "
    "in plain English what "
    "it stores, its units or key enum/flag values, and when it changes. By default, polish_global automatically claims "
    "and returns the next global so you don't need an extra claim_global() turn (pass `claim_next=false` on your last "
    "global of the session). If a global's purpose genuinely cannot be determined yet, call release_global(name, note) "
    "with what you found and move on; if you found a definite reason it can't be polished (padding, a never-read boot "
    "write, ...), release_global(name, note=<the reason>, set_aside=true) takes it out of the queue for good. If it is only one byte or field of a bigger global (the split cut an array or "
    "struct into D_ pieces), release it once with inside=<the bigger global's name> and container_size=<its real size "
    "in bytes>: every piece inside it leaves the queue, so don't release them one by one.\n"
    "Work up to {count} globals this session, then end; the app continues the queue. If claim_global says nothing is "
    "left, end the session."
)

SCHEMA = (
    "CREATE TABLE IF NOT EXISTS global_polish("
    "project_id INTEGER NOT NULL, address INTEGER NOT NULL, agent_id INTEGER, lease REAL, "
    "attempts INTEGER NOT NULL DEFAULT 0, note TEXT, aside INTEGER NOT NULL DEFAULT 0, "
    "PRIMARY KEY(project_id, address))"
)
# A global an agent found to be one piece of a bigger one (the splitter cut `backdropVerts`, a Vtx[4], into a dozen
# D_ bytes): `address` is the bigger global's, `size` how far it really reaches. Everything inside is no queue entry.
EXTENTS = (
    "CREATE TABLE IF NOT EXISTS global_polish_extent("
    "project_id INTEGER NOT NULL, address INTEGER NOT NULL, size INTEGER NOT NULL, PRIMARY KEY(project_id, address))"
)
SNIPPET_FUNCS = 4
SNIPPET_LINES = 6
NEIGHBOUR_SPAN = 0x40
NEIGHBOUR_LIMIT = 4  # up to 4 before and 4 after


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
            db.execute(EXTENTS)
            if not any(r[1] == "aside" for r in db.execute("PRAGMA table_info(global_polish)").fetchall()):
                # set aside: the agent found a reason this global can't be polished (note holds the reason)
                db.execute("ALTER TABLE global_polish ADD COLUMN aside INTEGER NOT NULL DEFAULT 0")
        store._global_polish_ready = True
    return store


def requeue_incomplete(net, proj) -> int:
    """Clear placeholder C types (like M2C_UNK) and unpolish incomplete legacy globals so they re-enter the queue."""
    store = _store(net, proj)
    changed = 0
    with store.tx() as db:
        rows = db.execute(
            "SELECT name, address, c_type, type_source, polished FROM symbols "
            "WHERE project_id=? AND kind<>'func' AND kind<>'jtbl' AND (polished=1 OR c_type IS NOT NULL)",
            (proj["id"],),
        ).fetchall()
        for r in rows:
            c_type = r["c_type"]
            type_source = r["type_source"]
            polished = int(bool(r["polished"]))
            new_c_type = c_type
            new_type_source = type_source
            if globals_view.is_placeholder_type(c_type or ""):
                new_c_type = None
                new_type_source = None
            new_polished = polished
            if polished and (
                AUTO_NAME.match(r["name"])
                or not new_c_type
                or globals_view.is_placeholder_type(new_c_type)
            ):
                new_polished = 0
            if (new_c_type, new_type_source, new_polished) != (c_type, type_source, polished):
                db.execute(
                    "UPDATE symbols SET c_type=?, type_source=?, polished=? "
                    "WHERE project_id=? AND address=? AND name=? AND kind<>'func' AND kind<>'jtbl'",
                    (new_c_type, new_type_source, new_polished, proj["id"], r["address"], r["name"]),
                )
                changed += 1
    return changed


def configure(net, slug, options, count):
    """A globals-polishing task needs a ROM project with referenced unpolished globals."""
    if options.get("task") != TASK:
        return options
    with net.progress.view():
        proj = _project(net, slug)
        requeue_incomplete(net, proj)
        from . import sdk_globals
        sdk_globals.apply_project(net, slug, allow_rename=True)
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
    inside = _inside_others(store, proj["id"])
    return [c for c in by_addr.values() if c["address"] not in inside]


# The N64 graphics types every game gets from its headers: a `Vtx[4]` is 64 bytes whatever the project's context says.
SDK_WIDTHS = {"Vtx": 16, "Gfx": 8, "Mtx": 64, "Vp": 16}


def _type_width(c_type: str) -> int | None:
    """Bytes a C type spans when its declaration alone says (`u8[16]`, `s32`, `Vtx[4]`); None for a struct it can't see."""
    if m := re.fullmatch(r"\s*(?:struct\s+)?(\w+)\s*\[\s*(\d+)\s*\]\s*", c_type or ""):
        if m.group(1) in SDK_WIDTHS:
            return SDK_WIDTHS[m.group(1)] * int(m.group(2))
    try:
        return global_types.declarations(f"extern {global_types.declaration_text(c_type, 'x')};").get("x", (None, None))[1]
    except Exception:  # noqa: BLE001 - a type the parser can't read just has no width
        return None


def _inside_others(store, project_id: int) -> set[int]:
    """Addresses that lie inside another global: its recorded C type is wider than the symbol's size, or an agent
    reported how far it reaches. The splitter often cuts one array or struct into many D_ pieces with a few bytes
    each; polishing the pieces releases every one of them (`Alias into backdropVerts`) and the queue serves the next."""
    reach: list[tuple[int, int]] = [
        (r["address"], r["address"] + r["size"]) for r in store.all(
            "SELECT address, size FROM global_polish_extent WHERE project_id=?", project_id)]
    for r in store.all("SELECT address, size, c_type FROM symbols WHERE project_id=? AND c_type IS NOT NULL "
                       "AND kind<>'func' AND kind<>'jtbl'", project_id):
        width = _type_width(r["c_type"])
        if width and width > (r["size"] or 0):
            reach.append((r["address"], r["address"] + width))
    if not reach:
        return set()
    reach.sort()
    starts = [start for start, _ in reach]
    out: set[int] = set()
    for r in store.all("SELECT address FROM symbols WHERE project_id=? AND kind<>'func' AND kind<>'jtbl'", project_id):
        at = r["address"]
        i = bisect.bisect_left(starts, at) - 1  # extents that start before it, nearest first
        while i >= 0 and starts[i] > at - 0x10000:
            if at < reach[i][1]:
                out.add(at)
                break
            i -= 1
    return out


def _count_relocs(rows, addrs: list[int], ends: list[int], exact: set[int]) -> dict[int, int]:
    counts: dict[int, int] = {}
    for row in rows:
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


def ref_counts(net, proj, candidates: list[dict], *, game_only: bool = False) -> dict[int, int]:
    """Number of distinct functions whose stored relocations reference each candidate global."""
    if not candidates:
        return {}
    addrs = [c["address"] for c in candidates]
    ends = [c["address"] + (c["size"] or 1) for c in candidates]
    exact = set(addrs)
    store = _store(net, proj)
    where = f"project_id=? AND relocs IS NOT NULL AND {GAME_CODE}" if game_only else "project_id=? AND relocs IS NOT NULL"
    return _count_relocs(store.all(f"SELECT relocs FROM functions WHERE {where}", proj["id"]), addrs, ends, exact)


MAX_ATTEMPTS = 3  # releases after which a global leaves the polishing queue


def queue(net, proj) -> list[int]:
    """Referenced unpolished global addresses, prioritizing game-code globals and unnamed (D_*) symbols first."""
    candidates = _candidates(net, proj)
    if not candidates:
        return []
    game_counts = ref_counts(net, proj, candidates, game_only=True)
    all_counts = ref_counts(net, proj, candidates, game_only=False)
    is_auto = {c["address"]: bool(AUTO_NAME.match(c["name"])) for c in candidates}
    referenced = [c["address"] for c in candidates if all_counts.get(c["address"], 0) > 0]
    if not referenced:
        return []
    rows = _store(net, proj).all("SELECT address, attempts, aside FROM global_polish WHERE project_id=?", proj["id"])
    attempts = {r["address"]: r["attempts"] for r in rows}
    aside = {r["address"] for r in rows if r["aside"]}
    referenced = [a for a in referenced if a not in aside]
    # A global released this many times has been looked at enough: more tries only re-spend tokens on the same notes
    # (one project's helpers released 25 globals 768 times). It stays in the Globals tab, unpolished.
    referenced = [a for a in referenced if attempts.get(a, 0) < MAX_ATTEMPTS]
    return sorted(
        referenced,
        key=lambda a: (
            attempts.get(a, 0),
            0 if game_counts.get(a, 0) > 0 else 1,
            0 if is_auto.get(a, False) else 1,
            -game_counts.get(a, 0),
            -all_counts.get(a, 0),
            a,
        ),
    )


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


def _context_declarations(net, proj, sym_name: str, orig_name: str) -> list[str]:
    """Lines in the shared context.h header that mention this global by current or D_ name."""
    try:
        row = net._context(proj["id"], "")
        header = (row["header"] if row is not None else "") or ""
    except Exception:  # noqa: BLE001 - best-effort brief enrichment
        return []
    if not header:
        return []
    needles = [n for n in dict.fromkeys((sym_name, orig_name)) if n]
    pat = re.compile(r"\b(?:" + "|".join(re.escape(n) for n in needles) + r")\b")
    out = []
    for line in header.splitlines():
        if pat.search(line):
            out.append(line.strip())
            if len(out) >= 4:
                break
    return out


def _nearby_globals(store, project_id: int, address: int) -> list[str]:
    """Up to 4 data symbols before and 4 after `address` within ±NEIGHBOUR_SPAN bytes."""
    before = list(reversed(store.all(
        "SELECT name, address, size, c_type, description, polished FROM symbols "
        "WHERE project_id=? AND kind<>'func' AND kind<>'jtbl' AND address>=? AND address<? "
        "ORDER BY address DESC LIMIT ?",
        project_id, max(0, address - NEIGHBOUR_SPAN), address, NEIGHBOUR_LIMIT,
    )))
    after = store.all(
        "SELECT name, address, size, c_type, description, polished FROM symbols "
        "WHERE project_id=? AND kind<>'func' AND kind<>'jtbl' AND address>? AND address<=? "
        "ORDER BY address ASC LIMIT ?",
        project_id, address, address + NEIGHBOUR_SPAN, NEIGHBOUR_LIMIT,
    )
    out = []
    for r in (*before, *after):
        delta = r["address"] - address
        meta = ", ".join(p for p in (r["c_type"] or "", f"{r['size']}B" if r["size"] else "") if p)
        meta_text = f" [{meta}]" if meta else ""
        desc = f": {r['description'][:100]}" if r["description"] else ""
        out.append(f"- 0x{r['address']:08X} ({delta:+d}) `{r['name']}`{meta_text}{desc}")
    return out


def _size_mismatch_warning(sym_size: int, c_type: str, name: str) -> str:
    """Warn if the recorded symbol size disagrees with the inferred byte width of `c_type`."""
    if not sym_size or not c_type:
        return ""
    try:
        decl = f"extern {global_types.declaration_text(c_type, name)};"
        parsed = global_types.declarations(decl)
    except Exception:  # noqa: BLE001 - best-effort check
        return ""
    width = parsed.get(name, (None, None))[1]
    if width is not None and width != sym_size:
        return (
            f"⚠️ Size note: recorded symbol size is {sym_size} bytes, but `{c_type}` is {width} bytes — "
            "double-check with set_global_type if this is an array or a narrower/wider type."
        )
    return ""


def _brief(net, proj, slug: str, row, left_count: int, note: str = "") -> str:
    orig = f"D_{row['address']:08X}"
    size_text = f"{row['size']} bytes" if row["size"] else "size unknown"
    lines = [f"Claimed {row['name']} (0x{row['address']:08X}; {row['kind']}, {size_text}; {left_count} globals left)."]
    if row["name"] != orig:
        lines.append(f"Address name: {orig}")
    if row["c_type"]:
        src = f" (from {row['type_source']})" if row["type_source"] else ""
        placeholder = " — m2c placeholder, replace with a real C type" if globals_view.is_placeholder_type(row["c_type"]) else ""
        lines.append(f"Current C type: `{row['c_type']}`{src}{placeholder}")
    if row["preview"]:
        lines.append(f"Bytes preview: {row['preview']}")
    if row["description"]:
        lines.append(f"Existing description: {row['description']}")
    if ctx_decls := _context_declarations(net, proj, row["name"], orig):
        lines.append("Existing context.h declaration:")
        lines.extend(f"  {d}" for d in ctx_decls)
    if nearby := _nearby_globals(_store(net, proj), proj["id"], row["address"]):
        lines.append("")
        lines.append(f"Nearby globals (±0x{NEIGHBOUR_SPAN:X} bytes):")
        lines.extend(nearby)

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


def polish(
    net,
    agent,
    slug: str,
    name: str,
    description: str,
    new_name: str = "",
    c_type: str = "",
    claim_next: bool = True,
) -> str:
    """Record a global's polished name, real C type, and plain-English description, marking it done.

    When called by a global-polishing agent with `claim_next=True` (the default), automatically claims and appends
    the next global's brief so the agent saves a round-trip per global.
    """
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
    sym_size = row["size"] or 0
    notes: list[str] = []

    new_name = (new_name or "").strip()
    final_name = new_name or current_name
    if AUTO_NAME.match(final_name):
        raise NetworkError(
            f"`{final_name}` is still an auto-generated address name: pass a human-readable `new_name` "
            "(for example `gPlayerHealth` or `gMenuCursor`) before marking this global polished, or call "
            "release_global if its purpose is not yet clear."
        )

    c_type = " ".join((c_type or "").split())
    final_type = c_type or (row["c_type"] or "")
    if not final_type or globals_view.is_placeholder_type(final_type):
        bad = f"`{final_type}` is an m2c placeholder" if final_type else "this global has no C type yet"
        raise NetworkError(
            f"Cannot mark `{final_name}` polished because {bad}, not a real C type: pass a real `c_type` "
            "(like `s32`, `u8`, `f32`, `u8[16]`, `struct Foo *`) inferred from its accesses or bytes, "
            "or call release_global if its type cannot be determined yet."
        )
    if c_type and (len(c_type) > 80 or not globals_view.C_TYPE.match(c_type)):
        raise NetworkError(
            f"`{c_type}` is not a C type: write it as in a declaration, like `s32`, `f32`, `u8[16]`, `struct Actor *`"
        )

    if new_name and new_name != current_name:
        rename_msg = net.rename_symbol(agent, slug, current_name, new_name, f"polish global: {desc[:120]}")
        current_name = new_name
        notes.append(rename_msg)

    if c_type:
        type_msg = globals_view.set_type(net, slug, current_name, c_type, source="agent")
        notes.append(type_msg)
        if warn := _size_mismatch_warning(sym_size, c_type, current_name):
            notes.append(warn)

    globals_view.set_description(net, slug, current_name, desc, polished=True)
    with store.tx() as db:
        db.execute("UPDATE global_polish SET agent_id=NULL, lease=NULL WHERE project_id=? AND address=?",
                   (proj["id"], address))
        net._event(db, proj["id"], agent.id if agent is not None else None, "global_polished", current_name)

    in_scope = agent is not None and scope(net, agent)
    if in_scope:
        counts = net.__dict__.setdefault("_session_diagnostic_compiles", {})
        counts[agent.id] = counts.get(agent.id, 0) + 1

    summary = f"✅ Polished {current_name} (0x{address:08X}): {desc}"
    if notes:
        summary += "\n" + "\n".join(notes)
    if in_scope:
        if claim_next:
            next_brief = claim(net, agent, slug)
            summary += "\n\n---\n" + next_brief
        else:
            summary += "\nclaim_global() for the next global."
    return summary


def release(net, agent, slug: str, name: str, note: str = "", inside: str = "", container_size: int = 0,
            set_aside: bool = False) -> str:
    """Release a global back to the queue with what was learned so far.

    `inside` names the bigger global this one is only a piece of (the splitter cut it up); with `container_size`, the
    bytes that bigger global really spans, every piece inside leaves the queue, not only this one.
    """
    proj = _project(net, slug)
    store = _store(net, proj)
    row = globals_view.resolve_global(store, proj["id"], name)
    if row is None:
        raise NetworkError(f"`{name}` is not a data symbol of this game.")
    if set_aside and not (note or "").strip():
        raise NetworkError("set_aside needs the reason in `note`: why this global can't be polished.")
    box = None
    if inside:
        box = globals_view.resolve_global(store, proj["id"], inside)
        if box is None or box["address"] >= row["address"]:
            raise NetworkError(f"`{inside}` isn't a global that starts before `{row['name']}`: pass the one it is part of.")
        try:
            size = int(container_size or 0)
        except (TypeError, ValueError):
            size = 0
        size = max(size, row["address"] + max(row["size"] or 0, 1) - box["address"])  # at least up to this piece
        if size > 0x10000:
            raise NetworkError("container_size is the byte size of the bigger global (at most 0x10000).")
        with store.tx() as db:
            old = db.execute("SELECT size FROM global_polish_extent WHERE project_id=? AND address=?",
                             (proj["id"], box["address"])).fetchone()
            db.execute("INSERT OR REPLACE INTO global_polish_extent VALUES(?,?,?)",
                       (proj["id"], box["address"], max(size, old["size"] if old else 0)))
        note = (note or "") or f"Part of {box['name']}."
    with store.tx() as db:
        db.execute(
            "UPDATE global_polish SET agent_id=NULL, lease=NULL, note=COALESCE(NULLIF(?, ''), note), "
            "attempts=attempts+1, aside=MAX(aside, ?) WHERE project_id=? AND address=? AND (agent_id=? OR agent_id IS NULL)",
            ((note or "")[:2000], int(bool(set_aside)), proj["id"], row["address"], agent.id),
        )
        # a session that only releases globals with notes did investigate them: the helper's stall check counts this
        net._event(db, proj["id"], agent.id if agent is not None else None, "global_released", row["name"])
    if box is not None:
        return (f"Released {row['name']} as part of {box['name']}: everything inside {box['name']}'s reach is out of the "
                "queue. claim_global() for the next global.")
    if set_aside:
        return f"Set aside {row['name']} (it leaves the queue, with your reason). claim_global() for the next global."
    return f"Released {row['name']}. claim_global() for the next global."


def prompt(net, session) -> str:
    from .agent_startup import project_facts
    title = project_facts(net, session.slug).get("title") or session.slug
    text = PROMPT.format(title=title, count=session.options.get("per_session", 12))
    if wish := net.instructions(session.slug):
        text += f"\nThe user's instructions for this project (they come first):\n{wish}\n"
    return text
