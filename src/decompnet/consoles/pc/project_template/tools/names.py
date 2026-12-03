#!/usr/bin/env python3
"""Give what src/ compiles to the original's symbol names, so C++ pairs with the game's functions in objdiff.

    python tools/names.py config/<version>/functions.json OBJECT

The game's functions and data are known by address: func_0041B470, D_0066DDA4. Written in C++, as a free function or
a class's method (`void Town::func_0041B470(int)`), MSVC mangles the name (`?func_0041B470@Town@@QAEXH@Z`); this
renames every symbol named func_<address> or D_<address>, as C or C++ spells it, to the name the original's object
gives it (`@func_0041B470@8`, `_D_0066DDA4`), in the object itself. What the compiler makes for a function and
names after it (its exception handler `__ehhandler$?func_0041B470@@YAXXZ`, unwind funclets, exception tables, a
local static `?s@?1??func_0041B470@@YAXXZ@4HA`) only holds the name, and keeps its own. A real name the project
gave one (functions.json's "names", kept by decompdecomp's rename_symbol or read from the game's debug information:
func_0041B470 -> UpdateTown, or a method's Town::Update) counts as its address too, written in C or C++. So is a
constructor's or destructor's (`CFoo::CFoo`, `CFoo::~CFoo`, which decompdecomp gives a function an agent writes as
one): `??0CFoo@@QAE@XZ` and `??1CFoo@@QAE@XZ` pair with it, and so do calls to them. Other names are left as they
are.
A 64-bit game's addresses have 9 digits or more (func_140001000), and its C names no underscore in front (x64
decorates none: `D_140003000`). Standard library only. Made by decompdecomp.
"""

import json
import re
import struct
import sys
from pathlib import Path

REF = re.compile(rb"(func|D)_([0-9A-Fa-f]{8,16})")


def x64(info: dict) -> bool:
    """Whether the project's programs are 64-bit (functions.json's "machine")."""
    return info.get("machine") == "x64"


def wanted(info: dict) -> dict[bytes, bytes]:
    """func_XXXXXXXX / D_XXXXXXXX (upper case address) -> the original's symbol."""
    out = {}
    for functions in info["units"].values():
        for fn in functions:
            out[f"func_{fn['addr']:08X}".encode()] = fn["name"].encode()
            for _, _, name, _ in fn["relocs"]:
                if name and name.lstrip("_").startswith("D_") and REF.fullmatch(name.lstrip("_").encode()):
                    out[name.lstrip("_").encode()] = name.encode()
    return out


def real_names(info: dict) -> dict[bytes, bytes]:
    """A real name the project gave (functions.json's "names": func_0041B470 -> UpdateTown) -> its address's key."""
    return {real.encode(): key.encode() for key, real in (info.get("names") or {}).items()}


def address_of(name: bytes, real: dict[bytes, bytes], wide: bool = False) -> bytes | None:
    """func_XXXXXXXX / D_XXXXXXXX (upper case address) a symbol stands for: by the address in its name, or by a real
    name, as C (`_UpdateTown`, `_UpdateTown@8`, `@UpdateTown@8`) or C++ (`?UpdateTown@@YAXH@Z`, a method's
    `?UpdateTown@Town@@QAEXH@Z`, named Town::UpdateTown or UpdateTown) spells it; a constructor or destructor by its C++ name (`??1CFoo@@QAE@XZ`:
    CFoo::~CFoo). `wide`: a 64-bit program's, whose C names are as they are (`UpdateTown`)."""
    if name.startswith((b".", b"$")):  # (a section's, and the compiler's own for a function: a 64-bit one's
        return None  # $pdata$func_140001000 and $unwind$func_140001000, its exception data)
    # The address counts only as the name itself, not anywhere in it: Visual C++ names what it makes for a function
    # after the function's own name (its exception handler __ehhandler$?func_00401000@@YAXXZ, an unwind funclet
    # __unwindfunclet$?func_00401000@@YAXXZ$0, a local static ?s@?1??func_00401000@@YAXXZ@4HA), and renamed to the
    # function's symbol they gave the object several definitions of it.
    if name[:3] in (b"??0", b"??1"):  # a constructor, a destructor: by its class, outer scopes first (A::CFoo::~CFoo)
        scopes = name[3:].split(b"@@", 1)[0].split(b"@")[::-1]
        own = scopes[-1]  # (a class named after an address: ??1func_004D9DD0@@QAE@XZ)
        word = b"::".join(scopes) + b"::" + b"~" * (name[2:3] == b"1") + scopes[-1]
        scopes = []
    elif name.startswith(b"?"):  # a method by its class too (Town::Update: debug information, a DLL's exports)
        word, _, rest = name[1:].partition(b"@")
        own = word
        scopes = [] if rest.startswith(b"@") else rest.split(b"@@", 1)[0].split(b"@")[::-1]
    else:
        own = word = (name[1:] if name[:1] in (b"_", b"@") and not wide else name).split(b"@", 1)[0]
        scopes = []
    # (C that names the function as its symbol is spelled, `_func_00401000`, is still that function: Visual C++ makes
    # it `__func_00401000` or `@_func_00401000@8`, so the address is the name once its leading underscores are off.
    # What the compiler makes for a function starts with a word of its own: __ehhandler$, __unwindfunclet$...)
    if m := REF.fullmatch(own.lstrip(b"_")):
        return m.group(1) + b"_" + m.group(2).upper()
    if not real:
        return None
    if scopes and (key := real.get(b"::".join([*scopes, word]))) is not None:
        return key
    return real.get(word)


def rename(data: bytes, names: dict[bytes, bytes], real: dict[bytes, bytes] | None = None, wide: bool = False) -> bytes:
    """The COFF object with its symbols renamed (new names go at the end of the string table). `wide`: a 64-bit
    program's (address_of)."""
    sym_at, count = struct.unpack_from("<II", data, 8)
    strings_at = sym_at + 18 * count
    strings = bytearray(data[strings_at:])
    table = bytearray(data[sym_at:strings_at])
    i = 0
    while i < count:
        at = 18 * i
        raw = table[at:at + 8]
        if raw[:4] == b"\0\0\0\0":
            off = struct.unpack_from("<I", raw, 4)[0]
            name = bytes(strings[off:strings.index(b"\0", off)])
        else:
            name = bytes(raw).rstrip(b"\0")
        key = address_of(name, real or {}, wide)
        if key is not None and name != names.get(key):
            new = names.get(key)
            if new is None and key.startswith(b"D_"):
                new = key if wide else b"_" + key  # data the original's code doesn't name
            if new is not None:
                if len(new) <= 8:
                    table[at:at + 8] = new.ljust(8, b"\0")
                else:
                    table[at:at + 8] = struct.pack("<II", 0, len(strings))
                    strings += new + b"\0"
        i += 1 + table[at + 17]  # its auxiliary records
    struct.pack_into("<I", strings, 0, len(strings))
    return data[:sym_at] + bytes(table) + bytes(strings)


def main() -> None:
    config, obj = Path(sys.argv[1]), Path(sys.argv[2])
    info = json.loads(config.read_text(encoding="utf-8"))
    data = obj.read_bytes()
    obj.write_bytes(rename(data, wanted(info), real_names(info), x64(info)))


if __name__ == "__main__":
    main()
