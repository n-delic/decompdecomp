#!/usr/bin/env python3
"""Put the game's program back together from this project, and check it against your copy byte for byte.

    python tools/rebuild.py config/<version>/functions.json build/<version>      (or: ninja rebuild)

Every function's code goes back to its address in the program: what src/ compiles to (build/<version>/src/auto/
<unit>.obj) where that is the game's code once its relocations are filled in, else the function as tools/delink.py
cut it out of your copy (build/<version>/target/<unit>.obj), its relocations filled in again. Relocations are filled
in from the project's own symbols: every function's address (functions.json), data by the address in its name
(D_00402034), imports by their slot; a call the game's code makes through one of its thunks (a program Visual C++
linked incrementally starts with a `jmp` to each function, which it calls through; functions.json's "thunks") goes to
the thunk again, as the game's does. A constant the C has of its own (a string, a float) is used where your copy has
the same bytes, at the address the game's code reads it from. The rest of the program (its headers, data, imports
and resources) is your copy's: only the code is decompiled so far, and the program is rebuilt at the addresses the
game has, which is what lets it come out identical (a linker would have to place every object, library and resource
exactly as the original's did). The game's own DLLs (functions.json's "modules") are rebuilt the same way, each from
its own source files and against its own copy: at the address the project gives it, then moved back to its own by its
base relocations. Writes build/<version>/<program>.exe (and each DLL where it is in orig/; an Xbox game's default.xbe
beside it, out of the program decompdecomp made of it) and rebuild.json (which
functions came from C); exits with 1 when a program isn't your copy byte for byte. A 64-bit game (PE32+) is rebuilt
the same way, its relocations x64's. Standard library only. Made by decompdecomp.
"""

import importlib.util
import json
import re
import struct
import sys
from pathlib import Path

DIR32, REL32 = 0x06, 0x14  # (32-bit x86's)
# x64's: a 64-bit address, a 32-bit one, one relative to the image base (Visual C++'s tables, read through
# __ImageBase), and rip-relative ones (REL32, then REL32_1 to REL32_5: 1 to 5 bytes of the instruction after the 4)
ADDR64, ADDR32, ADDR32NB, REL32_64, REL32_64_LAST = 1, 2, 3, 4, 9
FUNCTION = 0x20  # a symbol's type when it's a function
XBE_MARK = 0x28  # where an Xbox game's view says where its XBE is (decompdecomp's consoles/xbox/scratch.py pe_view)
PADDING = b"\x90\xcc"  # what pads a function (Visual C++ 6's nops) or aligns the next one (the linker's int3)
EH_CODE = ".text$x"  # the section Visual C++ puts a function's exception handler and unwind funclets in
DATA_SYMBOL = re.compile(r"_?D_([0-9A-F]{8,16})")  # (_D_00402034 on 32-bit x86, D_140003000 on x64)
# an import's name that is a symbol's too: a C name, or Visual C++'s decorated one for a C++ function or method
# (?start@App@@QAEXXZ); any other goes by its DLL and index, as decompdecomp's analysis names them
IMPORT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\?\S+")
# symbols the C runtime defines as numbers, not places: __except_list is the thread's exception handler chain, fs:[0],
# which every function with C++ exception handling (/GX) reads and writes
ABSOLUTE = {"__except_list": 0}
PE32_PLUS = 0x20B  # a 64-bit program's optional header
SHOWN = 5  # functions a rebuild that differs names


def read_coff(obj: bytes) -> tuple[list[dict], list[tuple | None]]:
    """A COFF object's sections ({"name", "data" (None: uninitialised), "size", "relocs": [(offset, symbol index,
    type)]}) and symbols by index ((name, value, section number, type); None for an auxiliary record)."""
    _, count, _, table, nsyms, opt, _ = struct.unpack_from("<HHIIIHH", obj, 0)
    strings = table + 18 * nsyms
    symbols, k = [], 0
    while k < nsyms:
        raw, value, section, typ, _, aux = struct.unpack_from("<8sIhHBB", obj, table + 18 * k)
        if raw[:4] == b"\0\0\0\0":
            at = strings + struct.unpack_from("<I", raw, 4)[0]
            raw = obj[at:obj.index(b"\0", at)]
        symbols.append((raw.rstrip(b"\0").decode("latin-1"), value, section, typ))
        symbols.extend([None] * aux)
        k += 1 + aux
    sections = []
    for i in range(count):
        name, _, _, size, data, relocs, _, nrelocs, _, _ = struct.unpack_from("<8sIIIIIIHHI", obj, 20 + opt + 40 * i)
        sections.append({"name": name.rstrip(b"\0").decode("latin-1"), "size": size,
                         "data": obj[data:data + size] if data else None,
                         "relocs": [struct.unpack_from("<IIH", obj, relocs + 10 * r) for r in range(nrelocs)]})
    return sections, symbols


class Program:
    """Your copy of the game's program and the project's symbols for its addresses."""

    def __init__(self, info: dict, exe: bytes):
        self.exe = exe
        at = struct.unpack_from("<I", exe, 0x3C)[0]
        count, opt = struct.unpack_from("<H", exe, at + 6)[0], struct.unpack_from("<H", exe, at + 20)[0]
        self.x64 = struct.unpack_from("<H", exe, at + 24)[0] == PE32_PLUS
        base = struct.unpack_from("<Q" if self.x64 else "<I", exe, at + 24 + (24 if self.x64 else 28))[0]
        self.base = base
        self.sections = []  # (address, size in the file, offset in the file)
        for i in range(count):
            _, va, size, offset = struct.unpack_from("<IIII", exe, at + 24 + opt + 40 * i + 8)
            self.sections.append((base + va, size, offset))
        self.where = {fn["name"]: fn["addr"] for fns in info["units"].values() for fn in fns}
        self.where.update(self._imports(exe, at, base))
        self.where.setdefault("__ImageBase", base)
        # a function's address -> the thunks the game's code calls it through (functions.json's "thunks" has them the
        # other way about); a project made before the analysis found them has none
        self.thunk_of = {}
        for thunk, function in (info.get("thunks") or {}).items():
            self.thunk_of.setdefault(int(function, 16), []).append(int(thunk, 16))

    def offset(self, addr: int) -> int | None:
        return next((offset + addr - va for va, size, offset in self.sections if va <= addr < va + size), None)

    def read(self, addr: int, n: int) -> bytes:
        off = self.offset(addr)
        return b"" if off is None else self.exe[off:off + n]

    def _imports(self, exe: bytes, at: int, base: int) -> dict[str, int]:
        """__imp__<name> (x64: __imp_<name>) -> its import address table slot, as the project's analysis names them
        (decompdecomp's scratch._imports and import_symbol); a C++ name's (?start@App@@QAEXXZ, a method a DLL exports)
        is __imp_?start@App@@QAEXXZ on both, as the compiler refers to it. functions.json written before the analysis
        kept such a name says __imp__engine_3 for it: that stays as another name of its slot, so a project made then
        rebuilds until it's imported again."""

        def symbol(name: str) -> str:
            return f"__imp_{'_' if not self.x64 and not name.startswith('?') else ''}{name}"

        out, rva = {}, struct.unpack_from("<I", exe, at + 24 + (120 if self.x64 else 104))[0]
        width, form, ordinal = (8, "<Q", 1 << 63) if self.x64 else (4, "<I", 0x80000000)
        desc = base + rva
        while rva and len(d := self.read(desc, 20)) == 20 and d != bytes(20):
            lookup, _, _, name_rva, iat = struct.unpack("<IIIII", d)
            dll = self.read(base + name_rva, 64).split(b"\0", 1)[0].decode("latin-1")
            k = 0
            while len(e := self.read(base + (lookup or iat) + width * k, width)) == width and \
                    (value := struct.unpack(form, e)[0]):
                if value & ordinal:
                    name = f"{Path(dll).stem}_{value & 0xFFFF}"
                else:
                    name = self.read(base + (value & 0x7FFFFFFF) + 2, 256).split(b"\0", 1)[0].decode("latin-1")
                    if not IMPORT_NAME.fullmatch(name):
                        name = f"{Path(dll).stem}_{k}"
                slot = base + iat + width * k
                if name.startswith("?"):
                    out.setdefault(symbol(f"{Path(dll).stem}_{k}"), slot)  # (how functions.json named it before)
                out[symbol(name)] = slot
                k += 1
            desc += 20
        return out

    def address(self, name: str) -> int | None:
        """The address a symbol names: a function, data by its address, an import (as C declares it too:
        __imp__Sleep@4 is the slot of Sleep, __imp_?start@App@@QAEXXZ the slot of a method a DLL exports)."""
        if name in self.where:
            return self.where[name]
        if name in ABSOLUTE:
            return ABSOLUTE[name]
        if m := DATA_SYMBOL.fullmatch(name):
            return int(m.group(1), 16)
        return self.where.get(re.sub(r"@\d+$", "", name)) if name.startswith("__imp_") else None

    def kinds(self) -> tuple[int, ...]:
        """The relocations its code has."""
        return (ADDR64, ADDR32, ADDR32NB, *range(REL32_64, REL32_64_LAST + 1)) if self.x64 else (DIR32, REL32)

    def inline(self, code: bytes, off: int, kind: int) -> int:
        """What a relocation's place holds before it's filled in: the addend (8 bytes for a 64-bit address)."""
        return struct.unpack_from("<q" if self.x64 and kind == ADDR64 else "<i", code, off)[0]

    def fill(self, code: bytearray, at: int, off: int, kind: int, address: int) -> None:
        """A relocation at `off` of the code placed at `at`, filled in with the address it names."""
        if not self.x64:
            fill(code, at, off, kind, address)
        elif kind == ADDR64:
            struct.pack_into("<Q", code, off, address & 0xFFFFFFFFFFFFFFFF)
        else:
            value = address - self.base if kind == ADDR32NB else address if kind == ADDR32 else \
                address - (at + off + 4 + kind - REL32_64)
            struct.pack_into("<I", code, off, value & 0xFFFFFFFF)

    def relative(self, at: int, off: int, kind: int) -> int:
        """Where a relative relocation's value is counted from (its instruction's end), 0 for an absolute one; an
        address relative to the image base is counted from it."""
        if not self.x64:
            return at + off + 4 if kind == REL32 else 0
        return self.base if kind == ADDR32NB else at + off + 4 + kind - REL32_64 if kind >= REL32_64 else 0

    def reached(self, target: int, kind: int, at: int, off: int) -> int:
        """Where a call or jump to the function at `target` goes in the game's code, for the relocation of kind `kind`
        at `off` of the function placed at `at`: through one of its thunks when the game's instruction there goes so.
        A program Visual C++ linked incrementally (/INCREMENTAL, on with /DEBUG) starts its code with a `jmp` to each
        function and calls it through that; the analysis names such a call after the function, and it goes to the thunk
        again here, in the delinked function and in C's call alike, or neither would be the game's bytes. A call
        straight to the function is as it is. (Such a program takes a function's address through the table too:
        `push offset`, x64's `lea`. The analysis doesn't name those after the function yet, so none comes here.)"""
        thunks, end = self.thunk_of.get(target), self.relative(at, off, kind)
        if thunks and end:
            to = end + struct.unpack("<i", self.read(at + off, 4).ljust(4, b"\0"))[0]  # where the game's code goes
            if to in thunks:
                return to
        return target


def fill(code: bytearray, at: int, off: int, kind: int, address: int) -> None:
    """A relocation at `off` of the code placed at `at`, filled in with the address it names (32-bit x86's; a 64-bit
    program's: Program.fill)."""
    struct.pack_into("<I", code, off, (address - (at + off + 4) if kind == REL32 else address) & 0xFFFFFFFF)


def delinked(program: Program, obj: bytes) -> list[tuple[str, int, bytes]]:
    """The functions of a delinked object (a section each), placed back with their relocations: (name, address,
    code); an address of None: its symbol names no function of the project; code None: a relocation names nothing."""
    sections, symbols = read_coff(obj)
    owners = [next((s[0] for s in symbols if s and s[2] == i + 1 and not s[0].startswith("$")), "")
              for i in range(len(sections))]
    starts = [program.where.get(name) for name in owners]
    out = []
    for name, start, sec in zip(owners, starts, sections):
        code = bytearray(sec["data"] or b"")
        for off, index, kind in sec["relocs"] if start is not None else ():
            symbol, value, section, _ = symbols[index]
            target = (None if starts[section - 1] is None else starts[section - 1] + value) if section > 0 \
                else program.address(symbol)
            if target is None:
                code = None
                break
            if section == 0:
                target = program.reached(target, kind, start, off)  # (a call through a thunk: to the thunk again)
            program.fill(code, start, off, kind, target + program.inline(code, off, kind))
        out.append((name, start, None if code is None else bytes(code)))
    return out


def from_c(program: Program, obj: bytes, extents: dict[str, int]) -> dict[str, bytes]:
    """The functions of a compiled object that are the game's code, by name, each as its code goes at its address:
    the function's own bytes (the padding after it is the program's), its relocations filled in. `extents`: every
    function's size, by name."""
    sections, symbols = read_coff(obj)
    mine = {}  # name -> (section number, start, end): each function up to the next one in its section
    for i, sec in enumerate(sections):
        defined = sorted((s[1], s[0]) for s in symbols if s and s[2] == i + 1 and s[3] & FUNCTION)
        for k, (value, name) in enumerate(defined):
            # a second definition of a name never replaces the first, unless the first is in .text$x (a function's
            # exception handler and unwind funclets, which an older names.py gave the function's name): the
            # function's own code is the one compared
            if name in extents and (name not in mine or sections[mine[name][0] - 1]["name"] == EH_CODE != sec["name"]):
                mine[name] = (i + 1, value, defined[k + 1][0] if k + 1 < len(defined) else sec["size"])

    def placed(section: int, offset: int) -> int | None:
        """The address a place in one of the compiled functions goes to (a jump table's label, a function)."""
        return next((program.where[n] + offset - lo for n, (s, lo, hi) in mine.items()
                     if s == section and lo <= offset < hi), None)

    out = {}
    for name, (section, lo, hi) in mine.items():
        sec, at, size = sections[section - 1], program.where[name], extents[name]
        relocs = [r for r in sec["relocs"] if lo <= r[0] < hi]
        body = sec["data"][lo:hi]
        widths = [r[0] - lo + (8 if program.x64 and r[2] == ADDR64 else 4) for r in relocs]
        end = max([len(body.rstrip(PADDING)), *widths])
        if end > size or program.read(at + end, size - end).strip(PADDING):
            continue  # longer than the game's function, or shorter than its code
        code = bytearray(body[:end])
        for off, index, kind in relocs:
            symbol, value, where, _ = symbols[index]
            off -= lo
            if kind not in program.kinds():
                break
            inline = program.inline(code, off, kind)
            target = program.address(symbol)
            if target is None and where > 0:
                target = placed(where, value + inline)
                if target is None:  # its own constant: used where the game's code reads it, if the bytes are there
                    word = program.inline(program.read(at + off, 8).ljust(8, b"\0"), 0, kind)
                    target = word + program.relative(at, off, kind)
                    if not _same_constant(program, sections[where - 1], symbols, where, value + inline, target):
                        break
                program.fill(code, at, off, kind, target)
            elif target is None:
                break  # a symbol the program has no address for
            else:
                program.fill(code, at, off, kind, program.reached(target, kind, at, off) + inline)
        else:
            if bytes(code) == program.read(at, end):
                out[name] = bytes(code)
    return out


def _same_constant(program: Program, sec: dict, symbols: list, number: int, start: int, addr: int) -> bool:
    """Whether a constant of the compiled object (in section `sec`, number `number`, from `start` to the next symbol
    there) is the program's bytes at `addr`, its own relocations aside; uninitialised data can't say otherwise."""
    if sec["data"] is None:
        return True
    end = min([s[1] for s in symbols if s and s[2] == number and s[1] > start] + [sec["size"]])
    data = bytearray(sec["data"][start:end])
    game = bytearray(program.read(addr, len(data)).ljust(len(data), b"\0"))
    for off, _, kind in sec["relocs"]:
        for b in range(max(off, start), min(off + (8 if program.x64 and kind == ADDR64 else 4), end)):
            data[b - start] = game[b - start] = 0
    data = data.rstrip(b"\0")  # (what aligns the next constant)
    return bytes(game[:len(data)]) == bytes(data)


def _delink():
    """tools/delink.py, beside this: the project's programs and how a DLL is moved (rebase)."""
    spec = importlib.util.spec_from_file_location("delink", Path(__file__).with_name("delink.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rebuild(config: Path, build: Path, root: Path = Path(".")) -> dict:
    """Rebuild every program of the project (build/<program>.exe, and each DLL) and compare each with your copy:
    {"identical", "c" (the functions from C), "differ" (what doesn't come out as your copy's), "functions", "bytes"
    (of code), "size", "output"} for all of them (the output and size of the one the project was started from), and
    the same for each program, by its source files' folder ("" for the .exe), in "programs"."""
    info = json.loads((root / config).read_text(encoding="utf-8"))
    delink = _delink()
    each = {name: _rebuild_program(info, root, build, name, path, base, delink)
            for name, (path, _, base) in delink.programs(info).items()}
    first = next(iter(each.values()))  # (the program the project was started from: delink.programs)
    report = {"identical": all(r["identical"] for r in each.values()),
              **{key: sorted(n for r in each.values() for n in r[key]) for key in ("c", "differ")},
              **{key: sum(r[key] for r in each.values()) for key in ("functions", "bytes")},
              "size": first["size"], "output": first["output"], "programs": each}
    (root / build / "rebuild.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    return report


def _rebuild_program(info: dict, root: Path, build: Path, folder: str, path: str, base: int | None, delink) -> dict:
    """One program rebuilt from its source files (a DLL's: those in its folder) and compared with your copy of it."""
    original = (root / path).read_bytes()
    exe = original if base is None else delink.rebase(original, base)  # (at the address the project gives it)
    program = Program(info, exe)
    sizes = {fn["name"]: fn["size"] for fns in info["units"].values() for fn in fns}
    out, placed, differ, c = bytearray(exe), [], [], []
    for unit in (u for u in info["units"] if delink.module(u) == folder):
        target = root / build / "target" / f"{unit}.obj"
        if not target.is_file():
            differ.append(f"{unit} (no object: the build didn't make it)")
            continue
        compiled = root / build / "src" / "auto" / f"{unit}.obj"
        own = from_c(program, compiled.read_bytes(), sizes) if compiled.is_file() else {}
        for name, start, code in delinked(program, target.read_bytes()):
            if start is None:
                differ.append(f"{name} (not in functions.json)")
                continue
            if code is None:
                differ.append(f"{name} (refers to a symbol that names no address)")
                continue
            off = program.offset(start)
            if off is None:  # (not in the program's file: uninitialised, or another program's address)
                differ.append(f"{name} (not in {Path(path).name})")
                continue
            if code != program.read(start, len(code)):
                differ.append(name)
            out[off:off + len(code)] = code
            if name in own:
                out[off:off + len(own[name])] = own[name]
                c.append(name)
            placed.append((start, len(code), name))
    placed.sort()
    differ += [f"{b[2]} (overlaps {a[2]})" for a, b in zip(placed, placed[1:]) if b[0] < a[0] + a[1]]
    where = Path(path)
    output = root / build / (where.relative_to("orig") if where.parts[0] == "orig" else where.name)
    output.parent.mkdir(parents=True, exist_ok=True)
    if base is not None:  # back at its own address, as your copy is
        wide = "<Q" if program.x64 else "<I"
        out = bytearray(delink.rebase(bytes(out), struct.unpack_from(wide, original, _image_base_at(original))[0]))
    output.write_bytes(out)
    if out[XBE_MARK:XBE_MARK + 4] == b"XBEH":  # an Xbox game's program, made a Windows one: the XBE is inside it
        at, size = struct.unpack_from("<II", out, XBE_MARK + 4)
        output.with_name("default.xbe").write_bytes(out[at:at + size])
    return {"identical": not differ and out == original, "c": sorted(c),
            "differ": differ, "functions": len(placed), "bytes": sum(n for _, n, _ in placed), "size": len(out),
            "output": output.relative_to(root).as_posix()}


def _image_base_at(exe: bytes) -> int:
    """Where a program's header says the address it prefers (its optional header's image base)."""
    opt = struct.unpack_from("<I", exe, 0x3C)[0] + 24
    return opt + (24 if struct.unpack_from("<H", exe, opt)[0] == PE32_PLUS else 28)


def main() -> None:
    report = rebuild(Path(sys.argv[1]), Path(sys.argv[2]))
    if report["identical"]:
        programs = ", ".join(r["output"] for r in report["programs"].values())
        print(f"identical: {programs} {'is' if len(report['programs']) == 1 else 'are'} your copy byte for byte "
              f"({len(report['c']):,} of {report['functions']:,} functions from C)")
        return
    shown = ", ".join(report["differ"][:SHOWN]) + ("…" if len(report["differ"]) > SHOWN else "")
    sys.exit(f"not identical: {len(report['differ'])} functions differ from your copy: {shown}")


if __name__ == "__main__":
    main()
