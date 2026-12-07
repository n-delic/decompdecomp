"""The debug inspector a browser port ships with (docs/PORTING.md, "The inspector"): an overlay a key opens over the game
(web/inspector.js) with a live table of chosen game variables and structs, and a viewer of the newest frame's display list.

What a community port found: a state inspector and a graphics-command viewer in the port itself made fixing its bugs
far quicker than guessing from the picture. So every browser export carries them, off until its key (F3 or the
backquote) is pressed, and a release export leaves them out (`debug_tools=False`: no `inspector.js`, no `inspector.json`).

The project keeps the list of what to watch (`watch`), one saved setting per project, the way the touch layout is kept:
- an entry is a name, an `address` (a number, or a project symbol's name, resolved when exported) and a `type`
  (`u8 s8 u16 s16 u32 s32 f32 ptr`), a `count` for an array (with its `stride`, default the type's size), and, for a
  struct, its `fields` ({name, offset, type}), which `fields_from_layout` takes from `guess_struct`'s layout (structs.py);
- `for_web(config, symbols)` is the self-contained `inspector.json` the page reads: the watch list with its addresses
  resolved, and the project's data symbols so a name can be typed in the overlay's box.
"""

from __future__ import annotations

import json
import re

from ...network import NetworkError

KEY = "port-inspector-watch:{}"
TYPES = {"u8": 1, "s8": 1, "u16": 2, "s16": 2, "u32": 4, "s32": 4, "f32": 4, "ptr": 4}
MAX_WATCH, MAX_FIELDS, MAX_COUNT, MAX_SYMBOLS = 64, 64, 256, 20000
KSEG0, RDRAM_END = 0x80000000, 0x80800000  # the game's addresses: RDRAM, 8 MB with the Expansion Pak


def default_config() -> dict:
    """Nothing watched: the overlay still shows the display list, and a symbol's name can be added in it."""
    return {"version": 1, "enabled": True, "watch": []}


def _address(value, symbols: dict[str, int]) -> int:
    if isinstance(value, str):
        text = value.strip()
        if text in symbols:
            return symbols[text]
        if re.fullmatch(r"(0x)?[0-9a-fA-F]{8}", text):
            value = int(text, 16)
        else:
            raise NetworkError(f"'{text}' isn't a symbol of this project or an address like 0x80123456")
    if isinstance(value, bool) or not isinstance(value, int) or not KSEG0 <= value < RDRAM_END:
        raise NetworkError("a watched address is inside the game's RAM (0x80000000 to 0x807FFFFF)")
    return value


def _type(value) -> str:
    if value not in TYPES:
        raise NetworkError(f"a watched type is one of: {', '.join(TYPES)}")
    return value


def _name(value, fallback: str) -> str:
    return re.sub(r"[^\w.\[\]+-]", "_", str(value or fallback))[:64] or fallback


def normalize(config, symbols: dict[str, int] | None = None) -> dict:
    """A watch list as the page takes it: addresses numbers (symbols looked up in `symbols`), types and sizes checked."""
    symbols = symbols or {}
    if config is None:
        return default_config()
    if not isinstance(config, dict):
        raise NetworkError("the inspector's settings are an object with a 'watch' list")
    watch = []
    for i, item in enumerate(config.get("watch") or []):
        if not isinstance(item, dict):
            raise NetworkError("every watched thing is an object with a name, an address and a type")
        if len(watch) >= MAX_WATCH:
            raise NetworkError(f"at most {MAX_WATCH} things are watched")
        kind = _type(item.get("type", "u32"))
        entry = {"name": _name(item.get("name") or item.get("address"), f"watch{i}"),
                 "address": _address(item.get("address"), symbols), "type": kind}
        count = item.get("count", 1)
        if not isinstance(count, int) or isinstance(count, bool) or not 1 <= count <= MAX_COUNT:
            raise NetworkError(f"a watched array has 1 to {MAX_COUNT} items")
        if count > 1:
            entry["count"] = count
        stride = item.get("stride")
        if stride is not None:
            if not isinstance(stride, int) or isinstance(stride, bool) or not 1 <= stride <= 0x10000:
                raise NetworkError("a watched array's stride is 1 to 65536 bytes")
            entry["stride"] = stride
        fields = []
        for f in item.get("fields") or []:
            if not isinstance(f, dict) or not isinstance(f.get("offset"), int) or isinstance(f.get("offset"), bool) \
                    or not 0 <= f["offset"] < 0x10000:
                raise NetworkError("every field of a watched struct has an offset (a number of bytes)")
            fields.append({"name": _name(f.get("name"), f"f{f['offset']:X}"), "offset": f["offset"],
                           "type": _type(f.get("type", "u32"))})
        if fields:
            entry["fields"] = fields[:MAX_FIELDS]
        watch.append(entry)
    return {"version": 1, "enabled": bool(config.get("enabled", True)), "watch": watch}


def fields_from_layout(layout) -> list[dict]:
    """`guess_struct`'s layout (structs.Layout) as watched fields: each guessed field's offset and a type from its size and
    kind (a pointer field is `ptr`; a size the table has no type for, such as a vector, is left out)."""
    out = []
    for f in sorted(layout.fields, key=lambda f: f.offset):
        if f.points_to is not None and f.size == 4:
            kind = "ptr"
        elif f.kind == "f" and f.size == 4:
            kind = "f32"
        else:
            kind = {("s", 1): "s8", ("u", 1): "u8", ("s", 2): "s16", ("u", 2): "u16", ("s", 4): "s32",
                    ("u", 4): "u32"}.get((f.kind, f.size))
        if kind and len(out) < MAX_FIELDS:
            out.append({"name": f"f{f.offset:X}", "offset": f.offset, "type": kind})
    return out


def read_saved(net, slug: str) -> dict | None:
    """The project's saved watch list, or None when none was ever saved."""
    project = net.project_row(slug, sync=False)
    row = net.project_store(project["id"]).one("SELECT value FROM settings WHERE key=?", KEY.format(project["id"]))
    if not row:
        return None
    try:
        return json.loads(row["value"])
    except ValueError:
        return None


def read(net, slug: str) -> dict:
    return read_saved(net, slug) or default_config()


def save(net, slug: str, config) -> dict:
    """Keep the project's watch list (checked; a symbol's name is resolved when it is exported, so it is kept as typed)."""
    normalize(config, project_symbols(net, slug))  # refuses what the page couldn't read
    clean = {"version": 1, "enabled": bool(config.get("enabled", True)), "watch": [
        {k: v for k, v in item.items() if k in ("name", "address", "type", "count", "stride", "fields")}
        for item in config.get("watch") or []]}
    project = net.project_row(slug, sync=False)
    with net.project_store(project["id"]).tx() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (KEY.format(project["id"]), json.dumps(clean)))
    return clean


def project_symbols(net, slug: str) -> dict[str, int]:
    """The project's names for addresses in RAM: its symbols and functions."""
    project = net.project_row(slug, sync=False)
    store = net.project_store(project["id"])
    out = {}
    for r in store.all("SELECT name, address FROM symbols WHERE project_id=? AND address IS NOT NULL", project["id"]):
        if KSEG0 <= r["address"] < RDRAM_END:
            out[r["name"]] = r["address"]
    return out


def for_web(config, symbols: dict[str, int] | None = None) -> dict:
    """The page's `inspector.json`: the watch list resolved, and the symbols (name, address) a player may add by name."""
    symbols = symbols or {}
    clean = normalize(config, symbols)
    names = sorted(symbols.items(), key=lambda kv: (kv[1], kv[0]))[:MAX_SYMBOLS]
    return {**clean, "symbols": [[n, a] for n, a in names]}
