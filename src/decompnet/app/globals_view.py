"""The Globals tab: a game's data symbols (variables, tables, strings), the way the Functions tab lists its code.

A ROM project's `symbols` table holds every name splat found or an agent gave: functions and data. The tab shows the
data ones, with the address-style name each started as (`D_800A4DFC`) beside the name it has now (`sDirectKey`), so
someone reading a function can look a variable up by either name. Project mode (a fork, a PC/GC/DS project) keeps its
data in the project's own files, not in this table: it answers `supported: false` with the reason, and ROADMAP.md
lists it.
"""
from __future__ import annotations

import bisect
import json
import struct
from pathlib import Path

KEYS = ["name", "address", "size", "kind", "preview", "original", "type", "type_source", "description", "polished"]
_GLOBALS_WHERE = (
    "FROM symbols s WHERE s.project_id=? AND s.kind<>'func' "
    "AND NOT EXISTS (SELECT 1 FROM functions f WHERE f.project_id=s.project_id AND f.name=s.name)"
)


def globals_count(net, proj) -> int:
    row = net.project_store(proj["id"]).one(f"SELECT COUNT(*) AS n {_GLOBALS_WHERE}", proj["id"])
    return int(row["n"]) if row else 0


def globals_list(net, slug: str) -> dict:
    if net.fork_slug(slug):
        return {"supported": False, "keys": KEYS, "rows": [],
                "reason": "Globals are listed for ROM projects. This project keeps its data in its own source and "
                          "header files: search them from the function view."}
    proj = net._project(slug)
    rows = net.project_store(proj["id"]).all(
        "SELECT s.name, s.address, s.size, s.kind, s.preview, s.c_type, s.type_source, s.description, s.polished "
        f"{_GLOBALS_WHERE} ORDER BY s.address, s.name", proj["id"])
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
from ..rom.symbols import address_name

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
    if row is None and name.startswith("D_") and (m := address_name(name)):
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
    data_users = _data_users(net, proj, store, low, high)
    return {"name": sym["name"], "address": sym["address"], "users": users, "data_users": data_users}


def _rom_segments(net, proj) -> tuple[bytes, list[tuple[int, int, int]], bool] | None:
    """Loaded ROM bytes, (vram, rom_start, rom_end) segments, and endianness, or None when unavailable."""
    cfg = net.cfg(proj) if hasattr(net, "cfg") else json.loads(proj["config"] or "{}")
    big_endian = bool(cfg.get("big_endian", True))
    try:
        if hasattr(net, "_rom"):
            rom, segs = net._rom(proj)
            spans = [(s.vram, s.rom_start, s.rom_end) for s in segs if s.vram and s.rom_end > s.rom_start]
            return rom, spans, big_endian
        rom_file = (cfg.get("rom") or {}).get("file")
        if not rom_file or not cfg.get("segments"):
            return None
        rom = (Path(proj["root"]) / rom_file).read_bytes()
        spans = [(s["vram"], s["rom_start"], s["rom_end"]) for s in cfg["segments"]
                 if s.get("vram") and (s.get("rom_end") or 0) > (s.get("rom_start") or 0)]
        return rom, spans, big_endian
    except Exception:  # noqa: BLE001 - missing ROM or stub project: data refs are optional
        return None


def _data_users(net, proj, store, low: int, high: int) -> list[dict]:
    """Other data globals whose ROM bytes contain a 32-bit pointer into `[low, high)` (e.g. string pointer tables
    and UI struct arrays pointing at `.rodata` strings)."""
    loaded = _rom_segments(net, proj)
    if loaded is None:
        return []
    rom, spans, big_endian = loaded
    fmt = ">I" if big_endian else "<I"
    fn_spans = sorted(
        (f["vram"], f["vram"] + f["size"])
        for f in store.all("SELECT vram, size FROM functions WHERE project_id=? AND vram IS NOT NULL AND size>0",
                           proj["id"])
    )
    fn_starts = [s for s, _ in fn_spans]

    def in_function(addr: int) -> bool:
        idx = bisect.bisect_right(fn_starts, addr) - 1
        return idx >= 0 and addr < fn_spans[idx][1]

    ptrs: list[tuple[int, int, int]] = []  # (seg_vram, ptr_vram, target)
    exact = high == low + 1
    needle = struct.pack(fmt, low) if exact and 0 <= low <= 0xFFFFFFFF else None
    for vram, r0, r1 in spans:
        chunk = rom[r0:r1]
        if needle is not None:
            pos = chunk.find(needle)
            while pos != -1:
                if pos % 4 == 0:
                    ptr_vram = vram + pos
                    if not in_function(ptr_vram):
                        ptrs.append((vram, ptr_vram, low))
                pos = chunk.find(needle, pos + 1)
        else:
            aligned = len(chunk) - (len(chunk) % 4)
            for idx, (val,) in enumerate(struct.iter_unpack(fmt, memoryview(chunk)[:aligned])):
                if low <= val < high:
                    ptr_vram = vram + idx * 4
                    if not in_function(ptr_vram):
                        ptrs.append((vram, ptr_vram, val))
    if not ptrs:
        return []

    syms = store.all(
        "SELECT name, address, size, c_type FROM symbols WHERE project_id=? AND kind<>'func' "
        "AND NOT EXISTS (SELECT 1 FROM functions f WHERE f.project_id=symbols.project_id AND f.name=symbols.name) "
        "ORDER BY address, name",
        proj["id"],
    )
    if not syms:
        return []
    # Deduplicate by address so bisect_right lands on a single canonical symbol per address.
    by_addr: list[dict] = []
    for s in syms:
        if not by_addr or by_addr[-1]["address"] != s["address"]:
            by_addr.append(dict(s))
    sym_addrs = [s["address"] for s in by_addr]

    grouped: dict[int, dict] = {}
    for seg_vram, ptr_vram, target in ptrs:
        idx = bisect.bisect_right(sym_addrs, ptr_vram) - 1
        if idx < 0:
            continue
        owner = by_addr[idx]
        if owner["address"] < seg_vram:
            continue
        entry = grouped.get(owner["address"])
        if entry is None:
            entry = {
                "name": owner["name"],
                "address": owner["address"],
                "type": owner["c_type"] or "",
                "offsets": [],
                "references": 0,
                "inside": 0,
            }
            grouped[owner["address"]] = entry
        entry["offsets"].append(ptr_vram - owner["address"])
        entry["references"] += 1
        if target != low:
            entry["inside"] += 1
    out = sorted(grouped.values(), key=lambda u: (u["address"], u["name"]))
    for u in out:
        u["offsets"] = sorted(set(u["offsets"]))[:8]
    return out
