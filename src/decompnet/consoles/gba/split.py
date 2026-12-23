"""Split a Game Boy Advance ROM into functions with luvdis (MIT), and name what its own look misses.

luvdis follows the code from the entry point and guesses functions called from known code. Code nothing calls (or
reaches only through pointers) is found by a second pass: Thumb prologues (`push {..., lr}`) in what's still
unclaimed bytes are handed back to luvdis as function starts, until nothing new turns up (candidates.py).

The result is the ROM mode's shape: every function's bytes, its luvdis assembly, its processor mode (Thumb or ARM)
and the addresses its code refers to. The judge (`arch/arm.py`) compares a candidate with those bytes.
"""

from __future__ import annotations

import bisect
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import capstone

from ... import toolchains
from ...arch.arm import arm_b_dest, thumb_bl_dest
from ...limits import capped, killed_for_memory
from ...rom import RomError
from ...rom.split import Segment, SplitResult
from . import candidates

BASE = 0x08000000
LUVDis_SECONDS = 3600
SEARCH_SECONDS = 1800
# A later round is one bounded luvdis run: a few hundred starts at most, with its own time and memory cap. Each run
# disassembles the whole ROM again, so more candidates per run are not free; four rounds cap the whole search
# (SEARCH_SECONDS) and a failed run keeps what the rounds before it found (#187, #188).
BATCH_CANDIDATES = 128
BATCH_SECONDS = 300
BATCH_MEMORY = 2 << 30


@dataclass
class GbaFunction:
    """One function in the ROM: its code, luvdis's assembly of it, its mode and the addresses it refers to."""
    name: str
    vram: int
    rom: int
    code: bytes
    asm: str
    n_insns: int
    thumb: bool = True
    refs: list[tuple[int, int, int]] = field(default_factory=list)  # (offset, kind, address)
    asm_only: bool = False  # a known hand-written helper (libgcc's _call_via_rN)
    segment: str = "rom"

    @property
    def size(self) -> int:
        return len(self.code)


def _duration(seconds: float) -> str:
    if seconds >= LUVDis_SECONDS:
        return "an hour"
    return f"{round(seconds / 60)} minutes" if seconds >= 120 else f"{max(1, round(seconds))} seconds"


def _luvdis(rom: Path, workdir: Path, cfg_in: Path | None, *, timeout: float = LUVDis_SECONDS,
            memory: int | None = None) -> tuple[str, list[int]]:
    """Run luvdis (in its own pinned environment) on the ROM and return (assembly, function addresses)."""
    python = toolchains.venv_bin(toolchains.ensure("luvdis", log=lambda *_: None) / "venv", "python")
    out, cfg = workdir / "rom.s", workdir / "functions.cfg"
    args = [str(python), "-I", str(Path(__file__).with_name("luvdis_run.py")), "disasm", str(rom), "--min-calls", "1",
            "--min-length", "2", "-o", str(out), "-co", str(cfg)]
    if cfg_in is not None:
        args[5:5] = ["-c", str(cfg_in)]
    try:
        res = subprocess.run(capped(args, memory=memory), capture_output=True, text=True, timeout=timeout,
                             encoding="utf-8", errors="replace")
    except subprocess.TimeoutExpired:
        raise RomError(f"luvdis (the GBA disassembler) didn't finish within {_duration(timeout)} on this ROM and was "
                       "stopped") from None
    said = res.stderr or res.stdout
    if res.returncode != 0 or not out.exists():
        if "MemoryError" in said or killed_for_memory(res.returncode):
            raise RomError("luvdis (the GBA disassembler) ran out of memory on this ROM and was stopped")
        raise RomError("luvdis couldn't disassemble the ROM: " + said[-400:])
    found = sorted({int(m.group(1), 16) for m in re.finditer(r"^(?:[a-z_]+[ \t]+)?(0x[0-9A-Fa-f]+)",
                                                             cfg.read_text(encoding="utf-8"), re.M)})
    return out.read_text(encoding="utf-8"), found


def find_functions(rom_path: Path, workdir: Path, log=lambda *_: None,
                   budget: float = SEARCH_SECONDS) -> tuple[str, list[int]]:
    """(assembly, function addresses) for the ROM, with prologue hunting in what luvdis left as data. Each extra
    round is one bounded luvdis run; when one fails (memory, time) the functions found before it are kept. The
    rounds continue while candidates are untried and `budget` seconds remain (a 32 MiB ROM takes minutes a round)."""
    rom = rom_path.read_bytes()
    started = time.time()
    asm, found = _luvdis(rom_path, workdir, None)
    first_seconds = time.time() - started
    log(f"luvdis followed the code from the start: {len(found)} functions ({first_seconds:.0f}s)")
    # each later round disassembles the whole ROM again, so its time limit has to allow at least one pass (#188's
    # round 1 took 352s on a 32 MiB ROM: a fixed five minutes would fail every later round there)
    batch_seconds = max(BATCH_SECONDS, 2 * first_seconds)
    tried: set[int] = set()
    k = 0
    while True:
        remaining = budget - (time.time() - started)
        if remaining <= 0:
            log("stopping the search for more here: it has run half an hour (agents can split what's left)")
            break
        extra = [a for a in candidates.candidates(rom, found) if a not in found and a not in tried]
        if not extra:
            break
        batch = extra[:BATCH_CANDIDATES]
        log(f"round {k + 2}: {len(extra)} more function starts in code nothing calls directly"
            + (f", trying {len(batch)} of them" if len(batch) < len(extra) else ""))
        tried.update(batch)
        cfg = workdir / "candidates.cfg"
        cfg.write_text("".join(f"thumb_func 0x{a:X}\n" for a in sorted(set(found) | set(batch))), encoding="utf-8")
        timeout = max(1.0, min(budget - (time.time() - started), batch_seconds))
        try:
            asm2, found2 = _luvdis(rom_path, workdir, cfg, timeout=timeout, memory=BATCH_MEMORY)
        except RomError as error:
            log(f"round {k + 2} stopped: {error}; keeping the {len(found)} functions found so far "
                "(agents can split what's left)")
            break
        if set(found2) != set(found):
            asm, found = asm2, found2
        # an empty batch only means that batch was data: later batches may still hold functions
        k += 1
    return asm, found


def call_via(code: bytes) -> str | None:
    """libgcc's `_call_via_rN` thunks (`bx rN` and a nop): hand-written assembly no C compiles to."""
    if len(code) in (2, 4) and code[1] == 0x47 and code[0] & 0x87 == 0 and code[2:] in (b"", b"\xc0\x46", b"\0\0"):
        reg = (code[0] >> 3) & 0xF
        if reg < 13:  # `bx lr` alone is also an empty C function
            return f"_call_via_r{reg}"
    return None


_NAMED_CALL = re.compile(r"^(\s*bl\s+)sub_([0-9A-Fa-f]{7,8})\b")
_THUNK = re.compile(r"_call_via_(r\d+)(?:_[0-9A-Fa-f]+)?\Z")


def _holds_pool_address(lines: list[str], at: int, register: str) -> bool:
    """Whether the last write to `register` before line `at`, in its straight-line run, loaded a literal-pool word."""
    for line in reversed(lines[:at]):
        words = line.replace(",", " ").split()
        if not words:
            continue
        if words[0].endswith(":") or words[0] in ("bl", "b"):
            return False
        if len(words) > 1 and words[1] == register and not words[0].startswith(("str", "cmp", "push", "tst")):
            return words[0].startswith("ldr") and "@" in line and "=" in line.split("@", 1)[1]
    return False


_LABEL_CALL = re.compile(r"^(\s*bl\s+)_([0-9A-F]{8})\b", re.M)


def label_calls(asm: str) -> str:
    """`asm` with each `bl _ADDR` to a label outside it spelled `bl sub_ADDR`. luvdis writes the bare label where it
    found a call target but made no function there, and m2c drafted a call to that name, which no symbol table
    resolves: a draft that could never link, 10 points from a match with nothing else wrong. The function's own labels
    (a long jump written as `bl`) stay."""
    own = set(re.findall(r"^_([0-9A-F]{8}):", asm, re.M))
    return _LABEL_CALL.sub(lambda m: m[0] if m[2] in own else f"{m[1]}sub_{m[2]}", asm)


def thunk_calls(asm: str, name_at) -> str:
    """`asm` with each `bl sub_X` that calls a `_call_via_rN` thunk spelled by the thunk's name. luvdis names a call's
    target by its address, so m2c drafted a plain call (`sub_X();`, the pointer in the wrong register) where it writes
    the call through rN's pointer for `_call_via_rN`: near misses of a GBA game. A call through a register just
    loaded with a literal-pool address keeps its old spelling: m2c resolves that pointer and writes a direct call to
    the symbol, which links to the symbol and not the thunk. `name_at`: address -> (symbol, offset into it)."""
    lines = asm.split("\n")
    for k, line in enumerate(lines):
        call = _NAMED_CALL.match(line)
        if not call:
            continue
        name, offset = name_at(int(call[2], 16))
        thunk = None if offset else _THUNK.match(name or "")
        if thunk and not _holds_pool_address(lines, k, thunk[1]):
            lines[k] = f"{call[1]}_call_via_{thunk[1]}{line[call.end():]}"
    return "\n".join(lines)


def _asm_blocks(asm: str) -> dict[int, tuple[str, bool]]:
    """address -> (luvdis's assembly for that function, is Thumb)."""
    out: dict[int, tuple[str, bool]] = {}
    current, lines, thumb = None, [], True
    for line in asm.splitlines():
        m = re.match(r"\s*(thumb|arm|non_word_aligned_thumb)_func_start\s+\w*?([0-9A-F]{7,8})\b", line)
        if m:
            if current is not None:
                out[current] = ("\n".join(lines).rstrip() + "\n", thumb)
            current, lines, thumb = int(m.group(2), 16), [line], m.group(1) != "arm"
        elif current is not None:
            lines.append(line)
    if current is not None:
        out[current] = ("\n".join(lines).rstrip() + "\n", thumb)
    return out


def _refs(code: bytes, addr: int, literals: set[int], off: int, thumb: bool) -> list[tuple[int, int, int]]:
    """Calls and data pointers (literal-pool words holding RAM/ROM addresses) in a function."""
    out = []
    if not thumb:
        for at in range(0, len(code) - 3, 4):
            dest = arm_b_dest(code, at, addr + at)
            if dest is not None:
                word = int.from_bytes(code[at:at + 4], "little")
                out.append((at, 28 if word & (1 << 24) else 29, dest & ~1))
            if off + at in literals:
                value = int.from_bytes(code[at:at + 4], "little")
                if 0x02000000 <= value < 0x0A000000:
                    out.append((at, 2, value & ~1 if value & 1 and value >= BASE else value))
        return out
    at = 0
    while at + 4 <= len(code):
        if off + at in literals and at % 4 == 0:
            value = int.from_bytes(code[at:at + 4], "little")
            if 0x02000000 <= value < 0x0A000000:
                out.append((at, 2, value & ~1 if value & 1 and value >= BASE else value))
            at += 4
            continue
        dest = thumb_bl_dest(code, at, addr + at)
        if dest is not None:
            out.append((at, 10, dest & ~1))
            at += 4
            continue
        at += 2
    return out


def _word(rom: bytes, off: int) -> int:
    return int.from_bytes(rom[off:off + 4], "little")


_ARM_BX_LR = 0xE12FFF1E
_ARM_MOV_IP_SP = 0xE1A0C00D  # agbcc_arm's frame: `mov ip, sp` before the push


def arm_prologue(rom: bytes, off: int) -> bool:
    """Whether the words at `off` open an ARM function that saves its return address: `stmfd sp!, {..., lr}`,
    alone or after `mov ip, sp`. A push that takes pc too is only the frame after `mov ip, sp`: without it, it is
    data that looks like code (one of a GBA game's "functions" was)."""
    if off % 4 or not 0 <= off <= len(rom) - 8:
        return False
    if _word(rom, off) == _ARM_MOV_IP_SP:
        off += 4
    word = _word(rom, off)
    if word & 0xFFFF4000 != 0xE92D4000:
        return False
    return not word & 0x8000 or off >= 4 and _word(rom, off - 4) == _ARM_MOV_IP_SP


def _returns_by_ldm(word: int) -> bool:
    """`ldm` that loads pc as compilers return: from the stack it pops (`ldmfd sp!`), or from the frame pointer,
    taking sp back and leaving the base alone (`ldmea fp`)."""
    if word & 0xFE108000 != 0xE8108000:
        return False
    base, writes_back = (word >> 16) & 0xF, bool(word & 0x00200000)
    return base == 13 and writes_back or base == 11 and not writes_back and bool(word & 0x2000)


def arm_end(rom: bytes, off: int, limit: int) -> int | None:
    """The offset just past the ARM function at `off`, its literal pool included, or None when the words from there
    don't read as one: every word up to a return that no branch or jump table of its own reaches past has to be an
    ARM instruction (or a pool word the code loads)."""
    limit = min(limit, len(rom), off + 0x8000) & ~3
    # compiled ARM code opens with an unconditional instruction; Thumb code and data rarely read as one
    if off % 4 or not 0 <= off <= limit - 4 or _word(rom, off) >> 28 != 0xE:
        return None
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
    pool: set[int] = set()
    furthest, pos = off, off
    while pos < limit:
        if pos in pool:
            pos += 4
            continue
        word = _word(rom, pos)
        if word >> 28 == 0xF or not word or next(md.disasm(rom[pos:pos + 4], BASE + pos, 1), None) is None:
            return None
        if word & 0x0E000000 == 0x08000000 and ((word >> 16) & 0xF == 15 or not word & 0xFFFF):
            return None  # ldm/stm on pc, or of no registers: not an instruction anything runs
        always = word >> 28 == 0xE
        if word & 0x0F7F0000 == 0x051F0000:  # ldr rX, [pc, #imm]: a pool word
            at = pos + 8 + (word & 0xFFF) * (1 if word & 0x00800000 else -1)
            if pos < at <= limit - 4:
                pool.add(at & ~3)
        if word & 0x0F000000 == 0x0A000000:  # b: a branch inside the function (or, unconditional, a way out)
            target = pos + 8 + 4 * ((word & 0x7FFFFF) - (word & 0x800000))
            if off <= target < limit:
                furthest = max(furthest, target)
        returns = (word == _ARM_BX_LR
                   or _returns_by_ldm(word)
                   or word & 0x0FFFFFF0 == 0x012FFF10 and always and pos - 4 >= off  # ldm {.., lr} then bx lr/rN
                   and _word(rom, pos - 4) & 0x0E100000 == 0x08100000)
        if word & 0x0FFFFFF0 == 0x008FF100 or word & 0x0FFFFFF0 == 0x079FF100:  # add/ldr pc, pc, rX, lsl #2: a switch
            entry = pos + 8
            while word & 0x0FFFFFF0 == 0x079FF100 and entry <= limit - 4 and BASE + off <= _word(rom, entry) < BASE + limit:
                pool.add(entry)
                furthest = max(furthest, _word(rom, entry) - BASE)
                entry += 4
        pos += 4
        if (returns or always and word & 0x0F000000 == 0x0A000000) and pos > furthest:
            if not returns and furthest == off:
                return None  # a lone branch is a veneer or a table, not a function
            while pos in pool:
                pos += 4
            return pos
    return None


def arm_asm(code: bytes, addr: int, name: str) -> str:
    """A listing for ARM code (luvdis only reads Thumb) written as luvdis writes: the macro, labels where branches and
    loads go, and the pool words, so m2c reads it too."""
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_ARM)
    pool = _arm_literals(code)
    lines, labels = [], set()
    for off in range(0, len(code) - 3, 4):
        word = _word(code, off)
        ins = None if off in pool else next(md.disasm(code[off:off + 4], addr + off, 1), None)
        if ins is None:
            inside = off in pool and addr <= word < addr + len(code)  # a jump table's entry
            if inside:
                labels.add(word)
            lines.append(f".4byte _{word:08X}" if inside else f".4byte 0x{word:08X}")
            continue
        text = f"{ins.mnemonic} {ins.op_str}".strip()
        if word & 0x0E000000 == 0x0A000000:  # b, bl
            target = addr + off + 8 + 4 * ((word & 0x7FFFFF) - (word & 0x800000))
            if addr <= target < addr + len(code):
                labels.add(target)
                text = f"{ins.mnemonic} _{target:08X}"
            else:
                text = f"{ins.mnemonic} sub_{target:08X}"
        elif word & 0x0F7F0000 == 0x051F0000:  # ldr rX, [pc, #imm]
            at = off + 8 + (word & 0xFFF) * (1 if word & 0x00800000 else -1)
            if at in pool:
                labels.add(addr + at)
                text = f"{text.split(',')[0]}, _{addr + at:08X} @ =0x{_word(code, at):08X}"
        lines.append(text)
    out = [f"\tarm_func_start {name}", f"{name}: @ {addr:08X}"]
    for k, text in enumerate(lines):
        at = addr + 4 * k
        out.append(f"_{at:08X}: {text}" if at in labels and text.startswith(".") else
                   f"_{at:08X}:\n\t{text}" if at in labels else f"\t{text}")
    return "\n".join(out) + "\n"


def _arm_function(rom: bytes, off: int, end: int, name: str, segment: str = "rom") -> GbaFunction:
    addr, code = BASE + off, rom[off:end]
    refs = _refs(code, addr, {off + at for at in _arm_literals(code)}, off, False)
    return GbaFunction(name, addr, off, code, arm_asm(code, addr, name), max(1, len(code) // 4), False, refs, False,
                       segment)


def _arm_literals(code: bytes) -> set[int]:
    """Offsets of the pool and jump-table words in one ARM function's bytes."""
    out = set()
    for pos in range(0, len(code) - 3, 4):
        if pos in out:
            continue
        word = _word(code, pos)
        if word & 0x0F7F0000 == 0x051F0000:
            at = pos + 8 + (word & 0xFFF) * (1 if word & 0x00800000 else -1)
            if pos < at <= len(code) - 4:
                out.add(at & ~3)
        if word & 0x0FFFFFF0 == 0x079FF100:
            entry = pos + 8
            while entry <= len(code) - 4 and BASE <= _word(code, entry) < BASE + (32 << 20):
                out.add(entry)
                entry += 4
    return out


def arm_functions(rom: bytes, taken: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """(start, end) offsets of the ARM functions in what the Thumb functions (`taken`, sorted) left unclaimed:
    ARM prologues whose code reads as ARM up to its return."""
    out: list[tuple[int, int]] = []
    starts = [a for a, _ in taken]
    # the only words that can be `stmfd sp!, {..., lr}`: little-endian ?? ?? 2D E9
    for m in re.finditer(rb"(?=\x2d\xe9)", rom):
        off = m.start() - 2
        if off % 4 or off < 0 or not arm_prologue(rom, off):
            continue
        if off >= 4 and _word(rom, off - 4) == _ARM_MOV_IP_SP:
            off -= 4
        k = bisect.bisect_right(starts, off)
        if (k and off < taken[k - 1][1]) or (out and off < out[-1][1]):
            continue
        end = arm_end(rom, off, starts[k] if k < len(starts) else len(rom))
        if end is not None:
            out.append((off, end))
    return out


_MOV_PC_LR = b"\xf7\x46"


def thumb_end_before_arm(rom: bytes, start: int, end: int) -> int:
    """Where the Thumb function at `start` really ends when an ARM function lies inside what was taken for it: a stub
    that returns with `mov pc, lr` isn't read as returning, so it ran on into the ARM code after it (three of a GBA
    game's five ARM functions). Only an ARM function after such a return cuts it; elsewhere a `mov pc, lr` stays as
    it was, since treating it as a return everywhere left the code after other stubs in no function."""
    for off in range((start + 5) & ~3, end, 4):
        if not arm_prologue(rom, off) or arm_end(rom, off, len(rom)) is None:
            continue
        returned = rom.rfind(_MOV_PC_LR, start, off)
        if returned < 0 or returned % 2:
            continue
        # a branch of its own past that return: an early return, with more of this function after it
        md = candidates._md()
        if any((target := candidates._target(ins)) is not None and returned + BASE < target < off + BASE
               for ins in md.disasm(rom[start:returned], BASE + start)):
            continue
        return returned + 2 if rom[returned + 2:off] == b"\0\0" else off
    return end


def split(rom_path: Path, workdir: Path, log=print) -> list[GbaFunction]:
    """Every function in the ROM: its bytes (code and the literal pool it loads), assembly, mode and size."""
    rom = rom_path.read_bytes()
    big = len(rom) > 8 << 20
    log("finding the functions (luvdis, then a pass for code nothing calls)"
        + (f": a {len(rom) >> 20} MiB ROM takes several minutes" if big else ""))
    asm, found = find_functions(rom_path, workdir, log=log)
    blocks = _asm_blocks(asm)
    starts = sorted({a & ~1 for a in found if BASE <= (a & ~1) < BASE + len(rom)})
    literals = candidates.literal_words(rom, starts)
    ends = {start + BASE: end for start, end, _ in candidates.bodies(rom, starts, literals)}
    out = []
    names: set[str] = set()
    for k, addr in enumerate(starts):
        off = addr - BASE
        limit = (starts[k + 1] - BASE) if k + 1 < len(starts) else len(rom)
        end = min(ends.get(addr, limit), limit)
        while end + 4 <= limit and (end in literals or (end % 4 == 2 and end + 2 in literals and
                                                       rom[end:end + 2] in (b"\0\0", b"\xc0\x46"))):
            end += 2 if end % 4 == 2 and end not in literals else 4  # the literal pool after the code
        if end <= off:  # nothing decodes there (data something points at): a function of no bytes broke every save
            continue
        text, thumb = blocks.get(addr, (f"\tthumb_func_start sub_{addr:08X}\n", True))
        if (cut := thumb_end_before_arm(rom, off, end)) < end:
            end = cut
            text = _asm_upto(text, end - off)
        code = rom[off:end]
        helper = call_via(code)
        name = helper or f"sub_{addr:08X}"
        if name in names:  # a game can link a helper twice (two copies of _call_via_r3)
            name = f"{name}_{addr:08X}"
        names.add(name)
        out.append(GbaFunction(name, addr, off, code, text, max(1, len(code) // (2 if thumb else 4)), thumb,
                               _refs(code, addr, literals, off, thumb), helper is not None))
    arm = arm_functions(rom, [(f.rom, f.rom + len(f.code)) for f in out])
    if arm:
        out += [_arm_function(rom, a, b, f"sub_{BASE + a:08X}") for a, b in arm]
        out.sort(key=lambda f: f.vram)
        log(f"found {len(arm)} ARM functions (luvdis only reads Thumb)")
    log(f"found {len(out)} functions")
    return out


def split_result(rom_path: Path, workdir: Path, log=print) -> SplitResult:
    """The split in the shape every ROM console's import takes."""
    rom = rom_path.read_bytes()
    functions = split(rom_path, workdir, log=log)
    return SplitResult(functions, [], [Segment("rom", 0, len(rom), BASE)], {}, workdir / "functions.cfg", "", "", "gba",
                       0, rom_path.name)


def _stored_mode(row: dict) -> bool:
    """Whether a stored function row is Thumb (its meta, or the luvdis macro in its assembly)."""
    import json

    meta = json.loads(row.get("meta") or "{}")
    if "thumb" in meta:
        return bool(meta["thumb"])
    m = re.search(r"(thumb|arm|non_word_aligned_thumb)_func_start", row.get("asm") or "")
    return not m or m.group(1) != "arm"


def function_from_row(row) -> GbaFunction:
    """A stored function row as the splitter's function object, code and mode included."""
    import json

    row = dict(row)
    thumb = _stored_mode(row)
    refs = [tuple(r) for r in json.loads(row.get("relocs") or "[]")]
    return GbaFunction(row["name"], row["vram"], row.get("rom_offset") or 0, row.get("target") or b"",
                       row.get("asm") or "", row.get("n_insns") or max(1, len(row.get("target") or b"") // (2 if thumb else 4)),
                       thumb, refs, segment=row.get("unit") or "rom")


def parse_function(name: str, text: str, segment: str) -> GbaFunction:
    """A function from its stored luvdis assembly (the code lives in the row; this is for text-only callers)."""
    m = re.search(r"(thumb|arm|non_word_aligned_thumb)_func_start\s+\w*?([0-9A-F]{7,8})", text)
    vram, thumb = (int(m.group(2), 16), m.group(1) != "arm") if m else (BASE, True)
    return GbaFunction(name, vram, 0, b"", text, max(1, sum(1 for line in text.splitlines() if line.strip())),
                       thumb, [], segment=segment)


def _asm_upto(text: str, size: int) -> str:
    """luvdis's assembly of a Thumb function cut to its first `size` bytes (the listing as it was when they can't be
    told apart)."""
    head, tail = _asm_split(text, b"", size, True, "cut")
    return head + "\n" if tail.startswith("\tthumb_func_start cut\n") and "split from" not in tail else text


def _asm_split(text: str, code: bytes, off: int, thumb: bool, new_name: str) -> tuple[str, str]:
    """Split luvdis assembly at byte offset `off`, counting instructions and .byte/.word data.

    A second function reached only through a pointer is `.byte` rows luvdis never read as code, after the first one's
    `.4byte` pool: the pool counts four bytes a word, a row is cut where `off` falls inside it, and a part that is only
    bytes is written out as instructions."""
    lines = _rows_cut(text.splitlines(), code, off, thumb)
    consumed, cut = 0, None
    for i, line in enumerate(lines):
        stripped = re.sub(r"^_[0-9A-F]{8}:", "", line.strip()).strip()
        if not stripped or stripped.startswith(("@", "#", "/*")) or stripped.endswith(":") or "_func_start" in stripped:
            continue
        if stripped.startswith(".byte"):
            size = len(re.findall(r"0x[0-9A-Fa-f]{2}", stripped))
        elif stripped.startswith(".4byte"):
            size = 4
        elif stripped.startswith((".short", ".hword", ".2byte")):
            size = 2 * len(re.findall(r"0x[0-9A-Fa-f]+", stripped))
        elif stripped.startswith(".word"):
            size = 4 * len(re.findall(r"0x[0-9A-Fa-f]+", stripped))
        else:
            size = 2 if thumb and thumb_bl_dest(code, consumed, 0) is None else 4
        if consumed == off:
            cut = i
            break
        consumed += size
    if consumed != off or cut is None:
        head = text.rstrip()
        macro = "thumb_func_start" if thumb else "arm_func_start"
        return head, f"\t{macro} {new_name}\n@ split from {text.splitlines()[0].strip() if text else new_name}\n"
    head = "\n".join(lines[:cut]).rstrip()
    tail = "\n".join(lines[cut:])
    macro = "thumb_func_start" if thumb else "arm_func_start"
    if thumb and lines[cut].strip().startswith(".byte") and (read := _thumb_listing(code[off:])):
        return head, f"\t{macro} {new_name}\n{new_name}:\n{read}"
    return head, f"\t{macro} {new_name}\n{tail}"


def _rows_cut(lines: list[str], code: bytes, off: int, thumb: bool) -> list[str]:
    """`lines` with the `.byte` row that holds offset `off` written as two, so a cut can fall there."""
    consumed = 0
    for i, line in enumerate(lines):
        stripped = re.sub(r"^_[0-9A-F]{8}:", "", line.strip()).strip()
        if not stripped or stripped.startswith(("@", "#", "/*")) or stripped.endswith(":") or "_func_start" in stripped:
            continue
        if stripped.startswith(".byte"):
            values = re.findall(r"0x[0-9A-Fa-f]{2}", stripped)
            if consumed < off < consumed + len(values):
                head = line[:line.index(".byte")] + ".byte " + ", ".join(values[:off - consumed])
                return [*lines[:i], head, "\t.byte " + ", ".join(values[off - consumed:]), *lines[i + 1:]]
            size = len(values)
        elif stripped.startswith(".4byte") or stripped.startswith(".word"):
            size = 4
        elif stripped.startswith((".short", ".hword", ".2byte")):
            size = 2
        else:
            size = 2 if thumb and thumb_bl_dest(code, consumed, 0) is None else 4
        consumed += size
    return lines


def _thumb_listing(code: bytes) -> str | None:
    """A short Thumb function luvdis left as bytes, as instructions with labels, or None when it isn't one: every
    word to its last return decodes, has no literal pool or call, and is followed only by padding."""
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB)
    decoded, pos, targets, end = [], 0, set(), None
    for ins in md.disasm(code, 0):
        if ins.address != pos or ins.mnemonic in ("bl", "blx") or "[pc" in ins.op_str:
            return None
        if ins.mnemonic.startswith("b") and ins.mnemonic not in ("bx", "bic", "bics") and ins.op_str.startswith("#"):
            targets.add(int(ins.op_str[1:], 0))
        decoded.append((pos, f"{ins.mnemonic} {ins.op_str}".strip()))
        pos += ins.size
        returns = ins.mnemonic == "bx" or ins.mnemonic == "pop" and "pc" in ins.op_str
        if returns and all(t < pos for t in targets):
            end = pos
            break
    if end is None or code[end:].strip(b"\0") or any(t not in {at for at, _ in decoded} for t in targets):
        return None
    out = []
    for at, text in decoded:
        if at in targets:
            out.append(f".Lcut_{at:X}:")
        if text.startswith("b") and "#" in text and int(text.split("#")[1], 0) in targets:
            text = f"{text.split()[0]} .Lcut_{int(text.split('#')[1], 0):X}"
        out.append(f"\t{text}")
    return "\n".join(out)


def split_function(row, at: int, new_name: str) -> tuple[GbaFunction, GbaFunction]:
    """Cut a stored GBA function at `at`: a 2-byte Thumb boundary or a 4-byte ARM one."""
    row = dict(row)
    fn = function_from_row(row)
    off = at - fn.vram
    step = 2 if fn.thumb else 4
    if not 0 < off < len(fn.code) or off % step:
        raise ValueError(f"0x{at:08X} isn't an instruction boundary inside {fn.name}")
    code, refs = fn.code, fn.refs
    head_asm, tail_asm = _asm_split(fn.asm, code, off, fn.thumb, new_name)
    head_refs = [r for r in refs if r[0] < off]
    tail_refs = [(r[0] - off, r[1], r[2]) for r in refs if r[0] >= off]
    head = GbaFunction(fn.name, fn.vram, fn.rom, code[:off], head_asm, max(1, off // step), fn.thumb,
                       head_refs, fn.asm_only, fn.segment)
    tail = GbaFunction(new_name, at, fn.rom + off, code[off:], tail_asm, max(1, (len(code) - off) // step),
                       fn.thumb, tail_refs, False, fn.segment)
    return head, tail


def _return_end(rom: bytes, off: int, limit: int) -> int | None:
    """The offset just past the first return in Thumb code from `off` (a small function's real end)."""
    md = candidates._md()
    pos = off
    while pos < limit:
        ins = next(md.disasm(rom[pos:pos + 4], BASE + pos, 1), None)
        if ins is None:
            return None
        pos += ins.size
        if candidates._is_return(ins):
            return pos
    return None


def function_at(rom: bytes, addr: int, limit: int, name: str) -> GbaFunction | None:
    """A function the splitter missed at `addr`: ARM code that reads as one to its return, or a Thumb run to its
    return, with its literal pool."""
    off = addr - BASE
    if not BASE <= addr < BASE + len(rom):
        return None
    if arm_prologue(rom, off) or _word(rom, off) & 0xFFFF0000 != 0xE92D0000:  # (a push of pc without its frame)
        arm = arm_end(rom, off, limit - BASE)
    else:
        arm = None
    if arm is not None:
        return _arm_function(rom, off, arm, name)
    literals = candidates.literal_words(rom, [addr])
    body = next(candidates.bodies(rom, [addr], literals), None)
    if candidates.plausible_function(rom, off):
        end = _return_end(rom, off, min(limit - BASE, len(rom))) or (body[1] if body else None)
    else:
        end = body[1] if body else None
    if end is None:
        return None
    end = min(end, limit - BASE)
    while end + 4 <= limit - BASE and (end in literals or (end % 4 == 2 and end + 2 in literals and
                                                          rom[end:end + 2] in (b"\0\0", b"\xc0\x46"))):
        end += 2 if end % 4 == 2 and end not in literals else 4
    code = rom[off:end]
    helper = call_via(code)
    return GbaFunction(name if not helper else helper, addr, off, code, f"\tthumb_func_start {name}\n@ found by an agent\n",
                       max(1, len(code) // 2), True, _refs(code, addr, literals, off, True), helper is not None, "rom")


MAX_SAVED_GAP = 512


def join_saved_functions(rows: list[dict], start: int, end: int, read) -> GbaFunction:
    """Join saved pieces back into one GBA function, filling small gaps from the game's bytes.

    #6340: the saved layout is authoritative for the extent, and an older workspace's splits and gap registrations
    leave veneers, literal words or short stretches that a fresh analysis assigns to no function. They are the game's
    own bytes, so the judge is as strict as before. A larger gap is still refused."""
    import json

    rows = [dict(row) for row in rows]
    first = function_from_row(rows[0])
    step = 2 if first.thumb else 4
    pieces, refs, pos = [], [], start
    for row in rows:
        code = row.get("target") or b""
        addr = row["vram"]
        if addr > pos:
            gap = read(pos, addr - pos)
            if gap is None or len(gap) > MAX_SAVED_GAP:
                raise ValueError("the saved layout crosses a gap in this analysis")
            pieces.append(gap)
            pos = addr
        pieces.append(code)
        base = addr - start
        refs += [(int(o) + base, int(k), int(a)) for o, k, a in json.loads(row.get("relocs") or "[]")]
        pos = addr + len(code)
    if pos < end:
        gap = read(pos, end - pos)
        if gap is None or len(gap) > MAX_SAVED_GAP:
            raise ValueError("the saved layout crosses a gap in this analysis")
        pieces.append(gap)
    code = b"".join(pieces)[:end - start]
    asm = first.asm + "\n@ joined from saved pieces\n" + "\n".join(row.get("asm") or "" for row in rows[1:])
    return GbaFunction(first.name, start, first.rom, code, asm, max(1, len(code) // step), first.thumb, refs,
                       first.asm_only, first.segment)
