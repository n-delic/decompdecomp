"""The Globals tab: a game's data symbols (variables, tables, strings), the way the Functions tab lists its code.

A ROM project's `symbols` table holds every name splat found or an agent gave: functions and data. The tab shows the
data ones, with the address-style name each started as (`D_800A4DFC`) beside the name it has now (`sDirectKey`), so
someone reading a function can look a variable up by either name. Project mode (a fork, a PC/GC/DS project) keeps its
data in the project's own files, not in this table: it answers `supported: false` with the reason, and ROADMAP.md
lists it.
"""
from __future__ import annotations

import json

KEYS = ["name", "address", "size", "kind", "preview", "original", "type", "type_source", "description", "polished"]


def globals_list(net, slug: str) -> dict:
    if net.fork_slug(slug):
        return {"supported": False, "keys": KEYS, "rows": [],
                "reason": "Globals are listed for ROM projects. This project keeps its data in its own source and "
                          "header files: search them from the function view."}
    proj = net._project(slug)
    rows = net.project_store(proj["id"]).all(
        "SELECT s.name, s.address, s.size, s.kind, s.preview, s.c_type, s.type_source, s.description, s.polished "
        "FROM symbols s WHERE s.project_id=? AND s.kind<>'func' "
        "AND NOT EXISTS (SELECT 1 FROM functions f WHERE f.project_id=s.project_id AND f.name=s.name) "
        "ORDER BY s.address, s.name", proj["id"])
    out = [[r["name"], r["address"], r["size"], r["kind"], r["preview"] or "", f"D_{r['address']:08X}",
            r["c_type"] or "", r["type_source"] or "", r["description"] or "", bool(r["polished"])] for r in rows]
    return {"supported": True, "keys": KEYS, "rows": out, "working": _working(net, proj), **_tried(net, proj),
            "named": sum(1 for r in out if r[0] != r[5]),
            "polished": sum(1 for r in out if r[9])}


def _tried(net, proj) -> dict:
    """`tried`: [address, releases] of the globals a polishing agent looked at and moved on from; `aside`: [address,
    reason] of those it found a reason it can't be polished (global_polish.release with set_aside)."""
    try:
        rows = net.project_store(proj["id"]).all(
            "SELECT address, attempts, aside, note FROM global_polish WHERE project_id=? AND (attempts>0 OR aside=1)",
            proj["id"])
    except Exception:  # no globals agent has run in this project yet: the table isn't there
        return {"tried": [], "aside": []}
    return {"tried": [[r["address"], r["attempts"]] for r in rows if not r["aside"]],
            "aside": [[r["address"], r["note"] or ""] for r in rows if r["aside"]]}


def _working(net, proj) -> list[list]:
    """[address, agent name] of the globals a polishing agent holds right now (a live claim in `global_polish`)."""
    import time
    store = net.project_store(proj["id"])
    try:
        held = store.all("SELECT address, agent_id FROM global_polish WHERE project_id=? AND agent_id IS NOT NULL "
                         "AND lease>?", proj["id"], time.time())
    except Exception:  # no globals agent has run in this project yet: the table isn't there
        return []
    if not held:
        return []
    ids = sorted({r["agent_id"] for r in held})
    names = {r["id"]: r["name"] for r in net.store.all(
        f"SELECT id,name FROM agents WHERE id IN ({','.join('?' * len(ids))})", *ids)}
    return [[r["address"], names.get(r["agent_id"], "an agent")] for r in held]


import re

from ..network import NetworkError

SOURCES = ("agent", "emulator", "user", "match", "sdk")
# A C type as it would be written in a declaration: qualifiers, a name, pointers, array sizes. No statements, no braces.
C_TYPE = re.compile(r"^(?:(?:const|volatile|unsigned|signed|struct|union|enum)\s+)*[A-Za-z_]\w*(?:\s*\*+)*(?:\s*\[\s*\w*\s*\])*$")
PLACEHOLDER_TYPES = frozenset({
    "M2C_UNK", "M2C_UNK8", "M2C_UNK16", "M2C_UNK32", "M2C_UNK64",
    "UNK_TYPE", "UNK_TYPE1", "UNK_TYPE2", "UNK_TYPE4", "UNK_TYPE8",
    "UNK_PTR", "UNK_RET", "UNK_ARGS", "UNK_FUN_PTR",
})
_PLACEHOLDER_TOKEN = re.compile(r"\b(?:M2C_UNK\w*|UNK_(?:TYPE\d*|PTR|RET|ARGS|FUN_PTR))\b")


def is_placeholder_type(c_type: str) -> bool:
    """True when `c_type` is (or contains) an m2c/decompiler placeholder like `M2C_UNK` or `UNK_TYPE`."""
    return bool(c_type and _PLACEHOLDER_TOKEN.search(c_type))


def resolve_global(store, project_id: int, name: str):
    """Find a data symbol row by hex address, current name, or original D_ name."""
    name = name.strip()
    row = None
    if re.fullmatch(r"(?:0[xX])?[0-9A-Fa-f]{8}", name):
        address = int(name, 16)
        row = store.one("SELECT name, address, size, kind, preview, c_type, type_source, description, polished "
                        "FROM symbols WHERE project_id=? AND address=? AND kind<>'func' ORDER BY name LIMIT 1",
                        project_id, address)
    if row is None:
        row = store.one("SELECT name, address, size, kind, preview, c_type, type_source, description, polished "
                        "FROM symbols WHERE project_id=? AND name=? AND kind<>'func'", project_id, name)
    if row is None and (m := re.fullmatch(r"D_([0-9A-Fa-f]{8})", name)):
        row = store.one("SELECT name, address, size, kind, preview, c_type, type_source, description, polished "
                        "FROM symbols WHERE project_id=? AND address=? AND kind<>'func' ORDER BY name LIMIT 1",
                        project_id, int(m.group(1), 16))
    return row


def set_type(net, slug: str, name: str, c_type: str, source: str = "agent") -> str:
    """Record the C type of a data symbol (`name`: its current name, its D_ name or a 0x address). An empty type
    clears it. Who said so is kept (`source`), so an agent's guess can be told from a type an emulator run saw."""
    c_type = " ".join(c_type.split())
    if source not in SOURCES:
        raise NetworkError(f"source must be one of {', '.join(SOURCES)}")
    if c_type and is_placeholder_type(c_type):
        raise NetworkError(
            f"`{c_type}` is an m2c placeholder, not a real C type: infer the actual type "
            "(like `s32`, `u8`, `f32`, `u8[16]`, `struct Actor *`) from its accesses or bytes."
        )
    if c_type and (len(c_type) > 80 or not C_TYPE.match(c_type)):
        raise NetworkError(f"`{c_type}` is not a C type: write it as in a declaration, like `s32`, `f32`, `u8[16]`, `struct Actor *`")
    if net.fork_slug(slug):
        raise NetworkError("Global types are recorded for ROM projects; this project's headers hold its types: use edit_file")
    proj = net._project(slug)
    store = net.project_store(proj["id"])
    row = resolve_global(store, proj["id"], name)
    if row is None:
        raise NetworkError(f"`{name}` is not a data symbol of this game: use a name or address from the Globals tab")
    with store.tx() as db:
        db.execute("UPDATE symbols SET c_type=?, type_source=? WHERE project_id=? AND address=? AND kind<>'func'",
                   (c_type or None, source if c_type else None, proj["id"], row["address"]))
    return (f"✅ {row['name']} (0x{row['address']:08X}) is now typed `{c_type}`" if c_type
            else f"✅ cleared the type of {row['name']}")


def set_description(net, slug: str, name: str, description: str, polished: bool | None = None) -> dict:
    """Record a plain-English description (and optionally polished status) for a data symbol."""
    if net.fork_slug(slug):
        raise NetworkError("Global descriptions are recorded for ROM projects.")
    proj = net._project(slug)
    store = net.project_store(proj["id"])
    row = resolve_global(store, proj["id"], name)
    if row is None:
        raise NetworkError(f"`{name}` is not a data symbol of this game: use a name or address from the Globals tab")
    text = " ".join((description or "").split())[:500]
    new_polished = int(bool(row["polished"] if polished is None else polished))
    with store.tx() as db:
        db.execute("UPDATE symbols SET description=?, polished=? WHERE project_id=? AND address=? AND kind<>'func'",
                   (text or None, new_polished, proj["id"], row["address"]))
        if polished is False and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='global_polish'"
        ).fetchone():
            db.execute(
                "UPDATE global_polish SET agent_id=NULL, lease=NULL, attempts=0 WHERE project_id=? AND address=?",
                (proj["id"], row["address"]),
            )
    return {"name": row["name"], "address": row["address"], "description": text, "polished": bool(new_polished)}


def global_users(net, slug: str, name: str) -> dict:
    """The functions that reference one data symbol, read from their stored relocations (no compile needed).

    A stored relocation is `[offset, type, target address]`: the absolute address the instruction was made to reach
    (the `lui`/`addiu` pair's %hi/%lo, a `jal`'s target), not a symbol name. A function uses the global when a
    target is its address (a direct use) or lands inside its bytes (an inside use: code indexing a table or a struct
    reaches a member, not the first byte). Most data has no recorded size, and the next symbol can be kilobytes away
    (an unnamed gap), so a global without one matches its exact address only. `references` counts both kinds, `inside` only the second."""
    if net.fork_slug(slug):
        raise NetworkError("Global users are listed for ROM projects; search this project's source files instead")
    proj = net._project(slug)
    store = net.project_store(proj["id"])
    sym = store.one("SELECT name, address, size FROM symbols WHERE project_id=? AND name=? AND kind<>'func'", proj["id"], name)
    if sym is None:
        raise NetworkError(f"`{name}` is not a data symbol of this game")
    low = sym["address"]
    high = low + (sym["size"] or 1)
    users = []
    for f in store.all("SELECT name, vram, status, relocs FROM functions WHERE project_id=?", proj["id"]):
        try:
            relocs = json.loads(f["relocs"] or "[]")
        except ValueError:
            continue
        direct = inside = 0
        for r in relocs:
            target = r[2] if len(r) > 2 and isinstance(r[2], int) else None
            if target is None or not low <= target < high:
                continue
            if target == low:
                direct += 1
            else:
                inside += 1
        if direct + inside:
            users.append({"name": f["name"], "address": f["vram"], "status": f["status"],
                          "references": direct + inside, "inside": inside})
    users.sort(key=lambda u: (u["address"] or 0, u["name"]))
    return {"name": sym["name"], "address": sym["address"], "users": users}
