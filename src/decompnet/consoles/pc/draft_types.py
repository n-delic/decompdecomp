"""The project's own types for a PC game's Ghidra drafts (Console.draft_types, forkengine._draft).

Ghidra drafts each function of a delinked object knowing nothing of the game's structures, so a global struct reads as
raw offset arithmetic (`*(int *)(_D_00402034 + 0xc)`). Given the types agents wrote in include/ and the globals they
declared with them, Ghidra types those globals first and writes their fields by name (`D_00402034.life`).

Ghidra's C parser reads C, not C++, and stops at the first declaration it can't read: the headers (C++, with classes,
methods and Windows headers) are cut into the declarations it can read (typedefs, and structs, unions and enums with
data members only), one chunk each, so one it can't read loses only itself (DecompWtfExport parses each apart).
Visual C++ lays fields out at their natural alignment (no #pragma pack in what decompdecomp writes), so Ghidra packs
them the same way (packing 0).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .drafts import GHIDRA_HEADER

# between two declarations of the header given to Ghidra: DecompWtfExport parses each apart
CHUNK = "\n/* decompdecomp: next */\n"
PACKING = 0  # Ghidra's default: each field at its natural alignment, as Visual C++ (/Zp8) lays it out
_COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)
_DATA = re.compile(r"D_([0-9A-Fa-f]{8,16})")
_SOURCES = ("*.c", "*.cpp", "*.h", "*.hpp")


def _statements(text: str) -> list[str]:
    """The top-level statements of C/C++ text without its comments and preprocessor lines: each ends at a `;` outside
    braces. An `extern "C" {` block is opened up (its braces are only a wrapper)."""
    text = _COMMENTS.sub(" ", text)
    text = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    text = re.sub(r'extern\s+"C"\s*\{', " ", text)
    out, depth, start = [], 0, 0
    for i, ch in enumerate(text):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth = max(depth - 1, 0)
        elif ch == ";" and depth == 0:
            out.append(text[start:i + 1].strip())
            start = i + 1
    return [s.lstrip("}").strip() for s in out if s.lstrip("}").strip()]  # (an `extern "C"` block's closing brace)


def _readable(statement: str) -> str | None:
    """A statement as C that Ghidra's parser reads (a typedef, or a struct, union or enum with data members only; a
    class like that as a struct), or None."""
    s = re.sub(r"\s+", " ", statement).strip()
    if not re.match(r"(typedef|struct|union|enum|class)\b", s) or re.search(r"::|\btemplate\b|\boperator\b", s):
        return None
    head = s.split("{", 1)[0]
    if ":" in head and not s.startswith("enum"):
        return None  # a base class: the fields after it are at offsets C can't say
    if "(" in re.sub(r"\(\s*\*\s*\w*\s*\)\s*\([^()]*\)", "", s):
        return None  # a method, or a function type: only data, and pointers to functions
    s = re.sub(r"\b(public|private|protected)\s*:", "", s)
    s = re.sub(r"\b(virtual|static|mutable|inline)\b", "", s)
    if s.startswith("class"):
        s = "struct" + s[len("class"):]
    return s


def _defined(chunks: list[str]) -> set[str]:
    """The type names the chunks define: struct, union and enum tags and typedef names."""
    names = set()
    for c in chunks:
        if (m := re.match(r"(?:typedef\s+)?(?:struct|union|enum)\s+(\w+)", c)):
            names.add(m.group(1))
        if c.startswith("typedef") and (m := re.search(r"(\w+)\s*(?:\[[^\]]*\]\s*)*;\s*$", c)):
            names.add(m.group(1))
    return names


def _declaration(statement: str, wanted: set[str]) -> tuple[str, str] | None:
    """(the datum's name, its type as DecompWtfExport takes it: `T`, `T *` or `T[n]`) for a declaration of one of the
    `wanted` names (`extern struct Entity D_00402034[14];`), or None."""
    s = re.sub(r"\s+", " ", statement).strip().rstrip(";").strip()
    s = re.sub(r"^(extern|static|const|volatile)\s+|\b(struct|union|enum|const|volatile)\s+", "", s)
    s = re.sub(r"^(extern|static|const|volatile)\s+", "", s)
    m = re.fullmatch(r"(?P<type>\w+)\s*(?P<ptr>\*?)\s*(?P<name>\w+)\s*(?:\[\s*(?P<count>\d+)\s*\])?(?:\s*=.*)?", s)
    if m is None or m.group("name") not in wanted or (m.group("ptr") and m.group("count")):
        return None
    t = m.group("type")
    return m.group("name"), f"{t} *" if m.group("ptr") else f"{t}[{m.group('count')}]" if m.group("count") else t


def draft_types(fp) -> dict | None:
    """{"header", "data", "names", "packing"} for a PC project (Console.draft_types), or None when no global the
    project declares has a type of its own."""
    version = (fp.manifest or {}).get("version")
    try:
        info = json.loads((fp.root / "config" / str(version) / "functions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    x64 = info.get("machine") == "x64"  # (x64 decorates no name: D_140003000; x86 C names get an underscore)
    real = {v: k for k, v in (info.get("names") or {}).items() if k.startswith("D_")}  # real name -> D_<address>

    def files(folder: str) -> list[Path]:
        root = fp.root / folder
        return sorted({f for g in _SOURCES for f in root.rglob(g)}) if root.is_dir() else []

    headers = [f for f in files("include") if f.name != GHIDRA_HEADER]
    chunks, seen = [], set()
    for f in headers:
        for st in _statements(f.read_text(errors="replace", encoding="utf-8")):
            if (c := _readable(st)) and c not in seen:
                seen.add(c)
                chunks.append(c)
    types = _defined(chunks)
    if not types:
        return None
    data, names = {}, {}
    for f in headers + files("src"):
        for st in _statements(f.read_text(errors="replace", encoding="utf-8")):
            if "(" in st or "{" in st:
                continue
            found = _declaration(st, set(real) | {m.group(0) for m in _DATA.finditer(st)})
            if found is None:
                continue
            name, typ = found
            if re.split(r"[\s*\[]", typ, maxsplit=1)[0] not in types:
                continue  # a built-in type: Ghidra's own guess is as good
            datum = real.get(name, name)
            if not _DATA.fullmatch(datum):
                continue
            datum = "D_" + datum[2:].upper()
            symbol = datum if x64 else "_" + datum  # the symbol the target object (and Ghidra) gives it
            data.setdefault(symbol, typ)
            if name != datum:  # a global with a real name: the draft writes that name
                for spelling in (symbol, "_" + symbol):
                    names[spelling] = name
    if not data:
        return None
    return {"header": CHUNK.join(chunks) + "\n", "data": data, "names": names, "packing": PACKING}
