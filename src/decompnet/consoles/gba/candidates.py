"""Function starts luvdis didn't reach in a GBA ROM.

Three kinds of evidence, each checked so that real functions aren't cut in two:
- Thumb prologues (`push {..., lr}`) right after a return or padding;
- leaf functions (no prologue) right after a return;
- code that words in the ROM point at with the Thumb bit set (callbacks, function tables).

A candidate is dropped when it's a literal-pool word a known function loads, alignment padding (`nop`), or still
inside the function before it: a branch of that function jumps to it or past it (code after an early return).

The first two kinds must sit in a region the first round's code reaches or points into, and a word found anywhere in
the ROM is only a callback if the code it points at starts with a real prologue. A 16-32 MiB cartridge is mostly
graphics and sound: without those checks, random data that happens to look like a return and a prologue supplied
thousands of starts, and luvdis emulated each one (#187, #188).
"""

from __future__ import annotations

import bisect
import re

import capstone

BASE = 0x08000000
# How far from a known function, or from code it refers to, a start may be and still count as its region. Real
# functions in a gap between two known ones begin within a few hundred bytes of one (the demo's leaf Thumb helpers
# are at most 0xD6 bytes past the function before them); data farther away is not code.
REGION = 0x200
# How many words of a callback table known code loads are followed. A table of code pointers ends at its first
# non-pointer anyway; the cap keeps a long run of pointer-shaped data from supplying thousands of starts.
TABLE_ENTRIES = 64


def _md(detail: bool = False) -> capstone.Cs:
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    md.detail = detail
    return md


def plausible_function(rom: bytes, off: int, limit: int = 0x800) -> bool:
    """Valid Thumb code from `off` to a return (`pop {..., pc}` or `bx`), as compilers emit it."""
    md = _md()
    pos, end = off, min(len(rom), off + limit)
    while pos < end:
        ins = next(md.disasm(rom[pos:pos + 4], BASE + pos, 1), None)
        if ins is None:
            return False
        if (ins.mnemonic == "pop" and "pc" in ins.op_str) or ins.mnemonic == "bx":
            return True
        pos += ins.size
    return False


def _is_return(ins) -> bool:
    return (ins.mnemonic == "pop" and "pc" in ins.op_str) or ins.mnemonic == "bx"


def _target(ins) -> int | None:
    if ins.mnemonic.startswith("b") and ins.mnemonic not in ("bl", "blx", "bx", "bic", "bics"):
        m = re.match(r"#(0x[0-9a-f]+)", ins.op_str)
        if m:
            return int(m.group(1), 16)
    return None


def _call_target(ins) -> int | None:
    """ROM offset of a branch or call's target (BL included): what known code jumps to is code."""
    if not ins.mnemonic.startswith("b") or ins.mnemonic in ("blx", "bx", "bic", "bics"):
        return None
    m = re.match(r"#(0x[0-9a-f]+)", ins.op_str)
    return int(m.group(1), 16) - BASE if m else None


def _literal_word(rom: bytes, ins) -> int | None:
    """The word a `ldr rX, [pc, #imm]` loads from its literal pool, if the pool word lies in the ROM."""
    if not (ins.mnemonic.startswith("ldr") and "[pc" in ins.op_str):
        return None
    m = re.search(r"#(0x[0-9a-f]+|\d+)", ins.op_str)
    at = ((ins.address + 4) & ~3) + (int(m.group(1), 0) if m else 0) - BASE
    if not 0 <= at <= len(rom) - 4:
        return None
    return int.from_bytes(rom[at:at + 4], "little")


def _literal_target(rom: bytes, ins) -> int | None:
    """ROM offset of the Thumb code address a `ldr rX, [pc, #imm]` loads, if that word points into the ROM."""
    word = _literal_word(rom, ins)
    return (word & ~1) - BASE if word is not None and word & 1 and BASE <= (word & ~1) < BASE + len(rom) else None


def _table_targets(rom: bytes, ins) -> list[int]:
    """ROM offsets of the Thumb code pointers in a callback table whose address known code loads.

    Code that reads callbacks loads the table itself (`ldr rX, [pc, #imm]` gives an even address, so it isn't a code
    pointer of its own) and then reads its entries. Follow those entries as pointers: stop at the first word that
    isn't a ROM address with the Thumb bit set, and after TABLE_ENTRIES of them, so graphics data next to a table
    isn't mistaken for callbacks."""
    word = _literal_word(rom, ins)
    if word is None or word & 1 or not BASE <= word < BASE + len(rom):
        return []
    out = []
    at = word - BASE
    for _ in range(TABLE_ENTRIES):
        if at > len(rom) - 4:
            break
        entry = int.from_bytes(rom[at:at + 4], "little")
        target = entry & ~1
        if not entry & 1 or not BASE <= target < BASE + len(rom):
            break
        out.append(target - BASE)
        at += 4
    return out


def _prologue(rom: bytes, off: int) -> bool:
    """A Thumb `push {..., lr}`: the first instruction of a function that has something to return from."""
    return off + 1 < len(rom) and ((rom[off] | rom[off + 1] << 8) & 0xFF00) == 0xB500


def bodies(rom: bytes, known: list[int], literals: set[int] | None = None):
    """(start offset, end offset, instructions) of each known function: it ends at the first return that none of its
    own earlier branches jumps past (later code with a gap is another function or data). Literal pools in the
    middle of a function (after an unconditional branch) are stepped over."""
    md = _md()
    literals = literal_words(rom, known) if literals is None else literals
    starts = sorted({(a & ~1) - BASE for a in known})
    for k, start in enumerate(starts):
        limit = min(len(rom), starts[k + 1] if k + 1 < len(starts) else start + 0x2000)
        body, furthest, pos = [], start, start
        while pos < limit:
            if pos in literals:
                pos += 2
                continue
            ins = next(md.disasm(rom[pos:pos + 4], BASE + pos, 1), None)
            if ins is None:
                break
            body.append(ins)
            pos += ins.size
            t = _target(ins)
            if t is not None:
                furthest = max(furthest, t - BASE)
            if _is_return(ins) and furthest <= ins.address - BASE:
                break
        end = (body[-1].address + body[-1].size - BASE) if body else start
        yield start, max(end, furthest), body


# How much of the ROM one capstone call reads in a whole-ROM sweep: capstone builds every instruction of a call before
# it hands out the first, and one call for a 16 MiB cartridge took over 4 GB (32 MiB is the largest).
SWEEP_BYTES = 1 << 16


def _sweep(rom: bytes, start: int):
    """(address, mnemonic, operands) of a linear Thumb sweep from offset `start`, data skipped, as one disassembly of
    the whole ROM gives them: each chunk reads one instruction past its end, and the next one begins where the last
    instruction taken ended. (Only a mnemonic's condition suffix can differ: an `it` block cut by a chunk's end loses it,
    and the GBA's processor has no `it`.)"""
    md = _md()
    md.skipdata = True
    pos = start
    while pos < len(rom):
        end = pos + SWEEP_BYTES
        chunk = rom[pos:end + 4]  # an instruction that starts before `end` is all here
        last = end + 4 >= len(rom)
        at = pos
        for address, size, mnemonic, op_str in md.disasm_lite(chunk, BASE + pos):
            if not last and address - BASE >= end:
                break
            yield address, mnemonic, op_str
            at = address - BASE + size
        if last or at == pos:
            return
        pos = at


def literal_words(rom: bytes, known: list[int]) -> set[int]:
    """ROM offsets of literal-pool words: every `ldr rX, [pc, #imm]` target in a linear Thumb sweep of the whole ROM
    (also through functions nobody found yet). Junk decoded from data only adds entries, which is the safe side."""
    out = set()
    for address, mnemonic, op_str in _sweep(rom, 0xC0):
        if mnemonic.startswith("ldr") and "[pc" in op_str:
            m = re.search(r"#(0x[0-9a-f]+|\d+)", op_str)
            at = ((address + 4) & ~3) + (int(m.group(1), 0) if m else 0) - BASE
            out.update((at, at + 2))
    return out


def branch_reach(rom: bytes, known: list[int], literals: set[int] | None = None) -> dict[int, int]:
    """Known function start -> end of its own code (see _bodies)."""
    return {start: end for start, end, _ in bodies(rom, known, literals)}


def _regions(rom: bytes, found) -> tuple[list[int], list[tuple[int, int]]]:
    """Where the first round's code is or points: each known function's body and the code it branches to or
    loads a pointer to, plus REGION bytes around them. Merged, as (starts, spans) for bisect."""
    spans = []
    for start, end, body in found:
        spans.append((max(0, start - REGION), min(len(rom), end + REGION)))
        for ins in body:
            for target in [_call_target(ins), _literal_target(rom, ins), *_table_targets(rom, ins)]:
                if target is not None and 0 <= target < len(rom):
                    spans.append((max(0, target - REGION), min(len(rom), target + REGION)))
    spans.sort()
    merged: list[tuple[int, int]] = []
    for low, high in spans:
        if merged and low <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], high))
        else:
            merged.append((low, high))
    return [low for low, _ in merged], merged


def candidates(rom: bytes, known: list[int]) -> list[int]:
    known_set = {a & ~1 for a in known}
    literals = literal_words(rom, known)
    found = list(bodies(rom, known, literals))
    reach = {start: end for start, end, _ in found}
    starts = sorted(reach)
    region_starts, regions = _regions(rom, found)

    def inside_known(off: int) -> bool:
        k = bisect.bisect_right(starts, off) - 1
        return k >= 0 and reach[starts[k]] > off

    def in_region(off: int) -> bool:
        k = bisect.bisect_right(region_starts, off) - 1
        return k >= 0 and regions[k][1] >= off

    out = set()
    for off in range(0xC0, len(rom) - 2, 2):
        if BASE + off in known_set or off in literals or inside_known(off) or not in_region(off):
            continue
        half = rom[off] | rom[off + 1] << 8
        if half in (0, 0x46C0):  # padding or nop
            continue
        prev = rom[off - 2] | rom[off - 1] << 8
        after_return = (prev & 0xFF87) == 0x4700 or (prev & 0xFF00) == 0xBD00
        after_padding = prev in (0, 0x46C0) and off >= 4 and (
            ((rom[off - 4] | rom[off - 3] << 8) & 0xFF87) == 0x4700 or (rom[off - 3] == 0xBD))
        prologue = (half & 0xFF00) == 0xB500
        if (prologue and (after_return or after_padding or prev == 0)) or after_return or after_padding:
            if plausible_function(rom, off):
                out.add(BASE + off)
    pointed = set()
    for _, _, body in found:  # whatever known code calls or points at is a function
        for ins in body:
            target = _call_target(ins)
            if target is not None:
                pointed.add(target)
            target = _literal_target(rom, ins)
            if target is not None:
                pointed.add(target)
            pointed.update(_table_targets(rom, ins))
            if ins.mnemonic == "bl":
                m = re.match(r"#(0x[0-9a-f]+)", ins.op_str)
                target = int(m.group(1), 16) - BASE if m else -1
                if 0xC0 <= target < len(rom) and BASE + target not in known_set and target not in literals \
                        and plausible_function(rom, target):
                    out.add(BASE + target)
    for off in range(0, len(rom) - 4, 4):  # pointers to Thumb code (low bit set)
        word = int.from_bytes(rom[off:off + 4], "little")
        target = (word & ~1) - BASE
        if word & 1 and 0xC0 <= target < len(rom) and BASE + target not in known_set and target not in literals \
                and not inside_known(target) and plausible_function(rom, target):
            # A pointer found in data only proves code when what it points at has a real prologue; otherwise a
            # random word in graphics that lands on a return-like pattern would add a function.
            if target in pointed or _prologue(rom, target):
                out.add(BASE + target)
    return sorted(out)
