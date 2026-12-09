"""The game's key structs at chosen frames, from the port and from the console, and the first one that differs.

A picture that doesn't match says a frame is wrong, never why; two logs of the game's own state say which frame, which
object and which field went another way first, which is where the port's bug is. A community port was found this way:
log the structs each frame and diff the logs.

Both sides already write their RAM as the game hands over a graphics task (the emulator's `frame_dumps`, the port's
PORT_FRAME_DUMPS; port/frame_compare.run_both), so a state log is those dumps read through a list of regions: a name, an
address (a symbol's, resolved by the caller), a size, how many there are in a row, and the fields to read. Fields come
from the project's recovered struct layouts (structs.py, the `guess_struct` tool) where the region is a global the code
reads, else the region is read as 32-bit words. The module reads bytes and text only: no ROM, emulator or project.

Log shape (JSON): {"regions": [Region.to_json()], "frames": {"600": {"player[0].+0x10": 12, ...}, ...}}, values the
field's raw unsigned bits, so two floats are equal only when their bits are (the judge's rule for bytes)."""
from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from ..network import NetworkError

RAM_MASK = 0x7FFFFF  # KSEG0 and KSEG1 addresses to an offset in the console's 8 MB of RAM
MAX_REGION_BYTES = 0x10000  # a region is a few structs, not a heap: a log of 100 frames of it stays small
MAX_FIELDS = 4000  # fields a log reads per frame
SHOWN = 200  # differences a result lists (the rest are counted)


@dataclass
class Field:
    name: str
    offset: int
    size: int  # 1, 2, 4 or 8 bytes
    kind: str = "u"  # "u", "s", "f" (decoded for display) or "p" (a pointer: where the port allocates may differ)

    def to_json(self) -> dict:
        return {"name": self.name, "offset": self.offset, "size": self.size, "kind": self.kind}


@dataclass
class Region:
    name: str
    address: int
    size: int  # bytes of one element
    count: int = 1
    fields: list[Field] = field(default_factory=list)  # none: read as words
    description: str = ""

    def __post_init__(self) -> None:
        if not self.fields:
            self.fields = [Field(f"+0x{o:X}", o, 4) for o in range(0, self.size - self.size % 4, 4)]

    def to_json(self) -> dict:
        out = {"name": self.name, "address": self.address, "size": self.size, "count": self.count,
               "fields": [f.to_json() for f in self.fields]}
        if self.description:
            out["description"] = self.description
        return out

    @staticmethod
    def from_json(data: dict) -> Region:
        return Region(data["name"], data["address"], data["size"], data.get("count", 1),
                      [Field(**f) for f in data.get("fields", [])], data.get("description", ""))


def layout_fields(layout) -> list[Field]:
    """A recovered struct layout's fields (structs.Layout: offset, size, "s"/"u"/"f"/"v" and a pointer's type), named by
    their offset like the C that `guess_struct` shows. A 16-byte vector is read as its four floats."""
    out: list[Field] = []
    for guess in layout.fields:
        if guess.size == 16:
            kind = "f" if guess.kind in ("v", "f") else "u"
            out += [Field(f"+0x{guess.offset + 4 * i:X}", guess.offset + 4 * i, 4, kind) for i in range(4)]
        elif guess.size in (1, 2, 4, 8):
            kind = "p" if guess.points_to is not None else guess.kind if guess.kind in ("s", "u", "f") else "u"
            out.append(Field(f"+0x{guess.offset:X}", guess.offset, guess.size, kind))
    return out


LINE = re.compile(r"^\s*([A-Za-z_][\w.]*)\s*(?:[:=@ ]\s*)?(\S+)\s+(\S+)(?:\s+(?:x\s*)?(\d+))?\s*$")


def parse_regions(text: str, resolve=None, layout_for=None, describe_for=None) -> list[Region]:
    """Regions from lines of `name address size [count]` (`player gPlayer 0x80 4`; `#` starts a comment; the address is
    hex or a symbol `resolve(name)` knows, the size may be left as `-` to take the layout's). `layout_for(address)` gives
    the recovered struct layout at that address, or None. `describe_for(address, where)` gives the plain-English
    description of the symbol at that address/name, or empty string. Raises NetworkError saying which line is wrong."""
    regions: list[Region] = []
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        m = LINE.match(line)
        if not m:
            raise NetworkError(f"Line {number} ({line!r}): write a name, an address or symbol, a size in bytes and, if there are "
                               "several in a row, how many: `player gPlayer 0x80 4`")
        name, where, size_text, count_text = m.groups()
        try:
            address = int(where, 16) if re.fullmatch(r"(0x)?[0-9A-Fa-f]{6,8}", where) else None
        except ValueError:
            address = None
        if address is None:
            address = resolve(where) if resolve else None
        if address is None:
            raise NetworkError(f"Line {number}: `{where}` is not an address and no symbol of the project has that name")
        layout = layout_for(address) if layout_for else None
        fields = layout_fields(layout) if layout else []
        try:
            size = (max(layout.size_seen(), 4) + 3 & ~3 if layout and size_text == "-" else int(size_text, 0))
        except ValueError:
            raise NetworkError(f"Line {number}: the size `{size_text}` is not a number of bytes (or `-` for the guessed struct's)") from None
        count = int(count_text) if count_text else 1
        if not 4 <= size <= MAX_REGION_BYTES or not 1 <= count <= 4096 or size * count > MAX_REGION_BYTES:
            raise NetworkError(f"Line {number}: a region is at most {MAX_REGION_BYTES:#x} bytes (size times count)")
        desc = " ".join(str(describe_for(address & 0xFFFFFFFF, where) or "").split()) if describe_for else ""
        regions.append(Region(name, address & 0xFFFFFFFF, size, count, [f for f in fields if f.offset + f.size <= size],
                              description=desc))
    names = [r.name for r in regions]
    if len(set(names)) != len(names):
        raise NetworkError("Two regions have the same name: give each its own")
    if sum(len(r.fields) * r.count for r in regions) > MAX_FIELDS:
        raise NetworkError(f"That reads more than {MAX_FIELDS} fields a frame: take fewer or smaller regions")
    return regions


def key(region: Region, index: int, f: Field) -> str:
    return f"{region.name}[{index}].{f.name}" if region.count > 1 else f"{region.name}.{f.name}"


def capture(mem: bytes, regions: list[Region]) -> dict[str, int]:
    """One frame's state from a RAM image: each field's raw unsigned bits. A field past the image is left out."""
    out: dict[str, int] = {}
    for r in regions:
        base = r.address & RAM_MASK
        for i in range(r.count):
            for f in r.fields:
                at = base + i * r.size + f.offset
                if at + f.size <= len(mem):
                    out[key(r, i, f)] = int.from_bytes(mem[at:at + f.size], "big")
    return out


def show(value: int, f: Field) -> str:
    """A value as the field's type reads it, with its hex when that isn't it."""
    bits = f.size * 8
    if f.kind == "f" and f.size in (4, 8):
        decoded = struct.unpack(">f" if f.size == 4 else ">d", value.to_bytes(f.size, "big"))[0]
        return f"{decoded:g} (0x{value:0{f.size * 2}X})"
    if f.kind == "s" and value >= 1 << (bits - 1):
        return f"{value - (1 << bits)} (0x{value:0{f.size * 2}X})"
    if f.kind == "p":
        return f"0x{value:08X}"
    return f"{value}" if value < 10 else f"{value} (0x{value:X})"


def write(path: Path, regions: list[Region], frames: dict[int, dict[str, int]]) -> None:
    path.write_text(json.dumps({"regions": [r.to_json() for r in regions],
                                "frames": {str(n): v for n, v in sorted(frames.items())}}), encoding="utf-8")


def read(path: Path) -> tuple[list[Region], dict[int, dict[str, int]]]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return ([Region.from_json(r) for r in data["regions"]], {int(n): v for n, v in data["frames"].items()})
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise NetworkError(f"{path} is not a state log: {e}") from None


def diff(regions: list[Region], console: dict[int, dict[str, int]], port: dict[int, dict[str, int]], *,
         pointers: bool = False, shown: int = SHOWN) -> dict:
    """The two logs compared frame by frame, over the frames both have. `pointers`: compare pointer fields too (where
    a port allocates differs from the console's, so they are skipped by default).
    {"frames": compared, "differing_frames": n, "differences": total, "first": the first difference or None,
     "list": up to `shown` of them in frame order, "by_region": {region: {"differences", "first_frame"}}, "only": frames one side lacks}.
    A difference: {"frame", "region", "index", "field", "offset", "address" (of the field), "console", "port" (as text),
    "console_raw", "port_raw"}."""
    where = {}
    for r in regions:
        for i in range(r.count):
            for f in r.fields:
                where[key(r, i, f)] = (r, i, f)
    common = sorted(set(console) & set(port))
    found: list[dict] = []
    total = 0
    differing = set()
    by_region: dict[str, dict] = {}
    for n in common:
        a, b = console[n], port[n]
        for k in where:
            r, i, f = where[k]
            if f.kind == "p" and not pointers:
                continue
            x, y = a.get(k), b.get(k)
            if x == y:
                continue
            total += 1
            differing.add(n)
            slot = by_region.setdefault(r.name, {"differences": 0, "first_frame": n,
                                                 **({"description": r.description} if r.description else {})})
            slot["differences"] += 1
            if len(found) < shown:
                entry = {"frame": n, "key": k, "region": r.name, "index": i, "field": f.name, "offset": i * r.size + f.offset,
                         "address": (r.address + i * r.size + f.offset) & 0xFFFFFFFF, "kind": f.kind,
                         "console": "-" if x is None else show(x, f), "port": "-" if y is None else show(y, f),
                         "console_raw": x, "port_raw": y}
                if r.description:
                    entry["description"] = r.description
                found.append(entry)
    return {"frames": len(common), "differing_frames": len(differing), "differences": total,
            "first": found[0] if found else None, "list": found, "by_region": by_region,
            "only": sorted(set(console) ^ set(port))[:50]}


def describe(difference: dict) -> str:
    """The first difference in a sentence."""
    d = difference
    desc = f" — {d['description']}" if d.get("description") else ""
    return (f"Frame {d['frame']}: {d['key']} (0x{d['address']:08X}{desc}) is {d['console']} on the console "
            f"and {d['port']} in the port")
