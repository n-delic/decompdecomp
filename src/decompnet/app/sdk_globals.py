"""Automatic catalog of known SDK globals (names, C types, sizes, descriptions, and polished status).

Populates well-known console SDK globals (like N64 libultra's `osTvType`, `__osRunningThread`, `__osViCurr`,
`__osContLastCmd`, `osViModeTable`, etc.) directly from per-console TOML catalogs (`Console.sdk_globals_table`)
so projects get accurate RAM documentation immediately and **Polish globals** agents don't spend tokens on SDK
internals.

Three deterministic matching paths:
- Case A (fixed addresses): hardware/boot-stub addresses listed in `[[fixed]]` (e.g. N64 `0x80000300`..`0x8000031C`).
- Case B (relocatable SDK globals): propagated with strict 1-to-1 unanimity from identified SDK functions' relocations
  (both from optional built-in `Console.sdk_global_relocs_table` TSVs and from local indexed SDK `.a`/`.o` archives
  via `sdk_assembly.extract_reloc_bindings`).
- Case C (already-named globals): any symbol already named after a catalog entry (from debug symbols, splat, or
  prior naming) gets its C type, size, description, and `polished=1` immediately.
"""

from __future__ import annotations

import json
import logging
import tomllib
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

from ..network import NetworkError
from ..rom.symbols import AUTO_NAME

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Entry:
    name: str
    c_type: str
    size: int
    library: str
    description: str
    address: int | None = None
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True)
class Catalog:
    fixed: dict[int, Entry]
    by_name: dict[str, Entry]
    relocs: dict[tuple[str, int], list[tuple[int, int, str]]]


_CACHE: dict[tuple[str, float, str, float], Catalog] = {}


def _load_relocs(path_str: str) -> dict[tuple[str, int], list[tuple[int, int, str]]]:
    if not path_str:
        return {}
    path = Path(path_str)
    if not path.is_file():
        return {}
    out: dict[tuple[str, int], list[tuple[int, int, str]]] = defaultdict(list)
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 5:
            continue
        fp, size_s, idx_s, addend_s, sym_name = parts[:5]
        try:
            out[(fp, int(size_s))].append((int(idx_s), int(addend_s), sym_name))
        except ValueError:
            continue
    return dict(out)


def load_catalog(console) -> Catalog | None:
    """Load and cache the console's SDK globals TOML catalog (and optional reloc TSV)."""
    table_path = getattr(console, "sdk_globals_table", "") or ""
    if not table_path:
        return None
    path = Path(table_path)
    if not path.is_file():
        return None
    relocs_path = getattr(console, "sdk_global_relocs_table", "") or ""
    rpath = Path(relocs_path) if relocs_path else None
    key = (
        str(path),
        path.stat().st_mtime,
        str(rpath) if rpath and rpath.is_file() else "",
        rpath.stat().st_mtime if rpath and rpath.is_file() else 0.0,
    )
    if cached := _CACHE.get(key):
        return cached

    data = tomllib.loads(path.read_text(encoding="utf-8"))
    fixed: dict[int, Entry] = {}
    by_name: dict[str, Entry] = {}

    for item in data.get("fixed") or []:
        entry = Entry(
            name=str(item["name"]),
            c_type=str(item["c_type"]),
            size=int(item.get("size") or 0),
            library=str(item.get("library") or "sdk"),
            description=str(item["description"]).strip(),
            address=int(item["address"]),
            aliases=tuple(str(a) for a in (item.get("aliases") or ())),
        )
        fixed[entry.address] = entry
        by_name[entry.name] = entry
        for alias in entry.aliases:
            by_name.setdefault(alias, entry)

    for name, item in (data.get("globals") or {}).items():
        entry = Entry(
            name=str(name),
            c_type=str(item["c_type"]),
            size=int(item.get("size") or 0),
            library=str(item.get("library") or "sdk"),
            description=str(item["description"]).strip(),
            aliases=tuple(str(a) for a in (item.get("aliases") or ())),
        )
        by_name[entry.name] = entry
        for alias in entry.aliases:
            by_name.setdefault(alias, entry)

    catalog = Catalog(fixed=fixed, by_name=by_name, relocs=_load_relocs(relocs_path))
    _CACHE[key] = catalog
    return catalog


def _votes_from_reloc_table(net, proj, catalog: Catalog, reloc_table: dict, valid_addrs: set[int]):
    """Collect (address, entry) votes by matching identified SDK function fingerprints against `reloc_table`."""
    if not reloc_table:
        return []
    from .sdk_identity import naming_prints

    prints = naming_prints(net, proj)
    if not prints:
        return []
    store = net.project_store(proj["id"])
    relocs_by_id = {
        r["id"]: r["relocs"]
        for r in store.all("SELECT id, relocs FROM functions WHERE project_id=? AND relocs IS NOT NULL", proj["id"])
    }
    votes: list[tuple[int, Entry]] = []
    for fn_id, p in prints.items():
        specs = reloc_table.get((p.key, p.size))
        if not specs:
            continue
        raw_relocs = relocs_by_id.get(fn_id)
        if not raw_relocs:
            continue
        try:
            fn_relocs = json.loads(raw_relocs)
        except ValueError:
            continue
        for reloc_index, addend, sym_name in specs:
            entry = catalog.by_name.get(sym_name)
            if entry is None or reloc_index < 0 or reloc_index >= len(fn_relocs):
                continue
            target = fn_relocs[reloc_index][2] if len(fn_relocs[reloc_index]) > 2 else None
            if not isinstance(target, int):
                continue
            addr = (target - addend) & 0xFFFFFFFF
            if addr in valid_addrs:
                votes.append((addr, entry))
    return votes


def _votes_from_local_sdk(net, proj, catalog: Catalog, valid_addrs: set[int]):
    """Collect (address, entry) votes from local indexed SDK `.a`/`.o` archives via relocation bindings."""
    from . import sdk_assembly

    store = net.project_store(proj["id"])
    rows = store.all(
        "SELECT id, name, vram, size, status, relocs, target, meta FROM functions "
        "WHERE project_id=? AND meta IS NOT NULL AND relocs IS NOT NULL",
        proj["id"],
    )
    votes: list[tuple[int, Entry]] = []
    for fn in rows:
        try:
            meta = json.loads(fn["meta"] or "{}")
        except ValueError:
            continue
        asm = meta.get("assembly_verification") or {}
        if asm.get("kind") != "sdk" or not asm.get("name") or not asm.get("corpus"):
            continue
        hint = {"names": [asm["name"]], "corpora": [asm["corpus"]]}
        for obj, name, _sig, _rec, _corpus in sdk_assembly.objects(net, hint):
            bindings = sdk_assembly.extract_reloc_bindings(net, proj, fn, obj, name)
            if not bindings:
                continue
            for sym_name, addr in bindings.items():
                entry = catalog.by_name.get(sym_name)
                if entry is not None and addr in valid_addrs:
                    votes.append((addr, entry))
            break
    return votes


def _resolve_unanimous(votes: list[tuple[int, Entry]]) -> dict[int, Entry]:
    """Keep only 1-to-1 unanimous (address <-> canonical SDK global name) pairs."""
    by_addr: dict[int, set[str]] = defaultdict(set)
    by_name: dict[str, set[int]] = defaultdict(set)
    entries: dict[str, Entry] = {}
    for addr, entry in votes:
        by_addr[addr].add(entry.name)
        by_name[entry.name].add(addr)
        entries[entry.name] = entry
    resolved: dict[int, Entry] = {}
    for addr, names in by_addr.items():
        if len(names) != 1:
            continue
        name = next(iter(names))
        if len(by_name[name]) == 1:
            resolved[addr] = entries[name]
    return resolved


def apply_project(
    net,
    slug: str,
    *,
    allow_rename: bool = True,
    reloc_table: dict[tuple[str, int], list[tuple[int, int, str]]] | None = None,
) -> dict:
    """Apply known SDK global names, types, sizes, descriptions, and polished flags to a ROM project."""
    if net.fork_slug(slug):
        return {"renamed": 0, "updated": 0, "matched": 0}
    proj = net._project(slug)
    if not net.is_rom(proj):
        return {"renamed": 0, "updated": 0, "matched": 0}
    catalog = load_catalog(net.console(proj))
    if catalog is None:
        return {"renamed": 0, "updated": 0, "matched": 0}

    store = net.project_store(proj["id"])
    rows = store.all(
        "SELECT s.name, s.address, s.size, s.kind, s.c_type, s.type_source, s.description, s.polished "
        "FROM symbols s WHERE s.project_id=? AND s.kind<>'func' AND s.kind<>'jtbl' "
        "AND NOT EXISTS (SELECT 1 FROM functions f WHERE f.project_id=s.project_id AND f.name=s.name)",
        proj["id"],
    )
    if not rows:
        return {"renamed": 0, "updated": 0, "matched": 0}

    by_addr = {r["address"]: r for r in rows}
    valid_addrs = set(by_addr)
    matched: dict[int, Entry] = {}

    # Case A: fixed hardware / boot-stub addresses
    for addr, entry in catalog.fixed.items():
        if addr in by_addr:
            matched[addr] = entry

    # Case C: already-named SDK globals
    for r in rows:
        if r["address"] not in matched and r["name"] in catalog.by_name:
            matched[r["address"]] = catalog.by_name[r["name"]]

    # Case B: relocatable SDK globals propagated from identified SDK functions (1-to-1 unanimous only)
    active_relocs = catalog.relocs if reloc_table is None else reloc_table
    votes = _votes_from_reloc_table(net, proj, catalog, active_relocs, valid_addrs)
    votes += _votes_from_local_sdk(net, proj, catalog, valid_addrs)
    for addr, entry in _resolve_unanimous(votes).items():
        matched.setdefault(addr, entry)

    if not matched:
        return {"renamed": 0, "updated": 0, "matched": 0}

    renamed = 0
    if allow_rename:
        taken = {r["name"] for r in store.all("SELECT name FROM symbols WHERE project_id=?", proj["id"])}
        taken |= {r["name"] for r in store.all("SELECT name FROM functions WHERE project_id=?", proj["id"])}
        pairs: list[tuple[str, str]] = []
        for addr, entry in sorted(matched.items()):
            cur = by_addr[addr]["name"]
            if cur == entry.name or not AUTO_NAME.match(cur):
                continue
            if entry.name in taken:
                continue
            taken.add(entry.name)
            pairs.append((cur, entry.name))
        if pairs:
            try:
                agent, _ = net.local_agent("sdk")
                net.rename_symbols(agent, slug, pairs, "Name known SDK globals")
                renamed = len(pairs)
            except NetworkError:
                log.debug("SDK global batch rename skipped on %s", slug, exc_info=True)
            except Exception:  # noqa: BLE001 - metadata stamping must never fail import/tab open
                log.warning("SDK global batch rename failed on %s", slug, exc_info=True)

    updated = 0
    with store.tx() as db:
        for addr, entry in matched.items():
            r = db.execute(
                "SELECT size, c_type, type_source, description, polished "
                "FROM symbols WHERE project_id=? AND address=? AND kind<>'func' LIMIT 1",
                (proj["id"], addr),
            ).fetchone()
            if r is None:
                continue
            if r["type_source"] in ("user", "emulator") and r["c_type"]:
                new_type, new_source = r["c_type"], r["type_source"]
            else:
                new_type, new_source = entry.c_type, "sdk"
            new_size = r["size"] or entry.size or 0
            new_desc = r["description"] if (r["polished"] and r["description"]) else entry.description
            new_polished = 1
            if (new_type, new_source, new_size, new_desc, new_polished) == (
                r["c_type"],
                r["type_source"],
                r["size"] or 0,
                r["description"],
                int(bool(r["polished"])),
            ):
                continue
            db.execute(
                "UPDATE symbols SET c_type=?, type_source=?, size=?, description=?, polished=? "
                "WHERE project_id=? AND address=? AND kind<>'func'",
                (new_type, new_source, new_size, new_desc, new_polished, proj["id"], addr),
            )
            updated += 1
    if updated:
        net._syms.pop(proj["id"], None)
    return {"renamed": renamed, "updated": updated, "matched": len(matched)}
