"""A compiler's constants that no segment maps are still compared with the game's.

A racing game keeps the float pool of some code in raw bytes before it, which no segment or loaded image maps. The
judge read nothing there, took that for .bss and compared nothing: 127.0f for the game's 128.0f scored 0, and
functions were saved as matched with invented constants. The bytes are loaded with the code, at its ROM-to-RAM offset.

The objects are assembled word by word (tests/test_rom_jump_table.py), so this needs no compiler; the games are
homemade bytes. The reader is the engine's own, so the mapping is the one the app judges with.
"""

import json
import struct
from types import SimpleNamespace

import pytest

from decompnet.app import constant_recheck
from decompnet.app.engine.core import Core
from decompnet.rom import match
from decompnet.rom.split import Segment
from decompnet.rom.symbols import Symbol, SymbolTable
from tests.test_rom_jump_table import (  # noqa: F401 (`judge` runs every case through both linkers)
    NAME,
    RODATA,
    SHF_ALLOC,
    SHF_EXECINSTR,
    SHT_PROGBITS,
    SHT_REL,
    SHT_STRTAB,
    SHT_SYMTAB,
    STB_GLOBAL,
    STB_LOCAL,
    STRTAB,
    STT_FUNC,
    STT_OBJECT,
    SYMTAB,
    TEXT,
    _elf,
    _relocations,
    _symbols,
    _words,
    judge,
)

RIGHT, WRONG = 0x43000000, 0x42FE0000  # 128.0f, 127.0f
# lui $at,%hi(x); lwc1 $f0,%lo(x)($at); jr $ra; nop
CODE = [0x3C010000, 0xC4200000, 0x03E00008, 0x00000000]
RELOCS = ((0, match.R_MIPS_HI16), (4, match.R_MIPS_LO16))

MAIN, MAIN_ROM = 0x80001000, 0x1000
OVERLAY, FIRST_ROM, SECOND_ROM = 0x80200000, 0x2000, 0x3000  # two overlays of one RAM slot
POOL = 0x40  # each code's constant, past the end of its segment
SEGMENTS = [Segment("main", MAIN_ROM, MAIN_ROM + 0x20, MAIN),
            Segment("first", FIRST_ROM, FIRST_ROM + 0x20, OVERLAY, "slot"),
            Segment("second", SECOND_ROM, SECOND_ROM + 0x20, OVERLAY, "slot")]


def _candidate(value: int, section: str = ".rodata") -> bytes:
    """A function loading a float of its own, kept in `section`."""
    text, data = _words(CODE, ">"), _words([value], ">")
    symtab, strtab = _symbols(">", [("x", 0, 4, STB_LOCAL, STT_OBJECT, RODATA),
                                    (NAME, 0, len(text), STB_GLOBAL, STT_FUNC, TEXT)])
    return _elf(">", [
        (".text", SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, 0, text, 0, 0),
        (section, SHT_PROGBITS, SHF_ALLOC, 0, data, 0, 0),
        (".symtab", SHT_SYMTAB, 0, 0, symtab, STRTAB, 2),
        (".strtab", SHT_STRTAB, 0, 0, strtab, 0, 0),
        (".rel.text", SHT_REL, 0, 0, _relocations(">", [(at, kind, 1) for at, kind in RELOCS]), SYMTAB, TEXT),
    ])


def _judge(obj: bytes, vram: int, rom_offset: int, address: int, rom_values: dict[int, int], segments=SEGMENTS):
    """Judge `obj` for the function at `vram` whose ROM code loads `address`, on a game holding `rom_values`."""
    words = list(CODE)
    for at, kind in RELOCS:
        words[at // 4] = match._patch(words[at // 4], kind, address, 0)
    rom = bytearray(0x4000)
    rom[rom_offset:rom_offset + 16] = _words(words, ">")
    for at, value in rom_values.items():
        rom[at:at + 4] = struct.pack(">I", value)
    net = object.__new__(Core)
    net._roms = {1: (bytes(rom), list(segments))}
    read = net.reader({"id": 1}, {"name": NAME, "vram": vram, "rom_offset": rom_offset})
    target = match.RomTarget(NAME, vram, bytes(rom[rom_offset:rom_offset + 16]),
                             [(at, kind, address) for at, kind in RELOCS], big_endian=True)
    return match.link(obj, NAME, target, SymbolTable([Symbol(NAME, vram, 16, "func")]), read)


@pytest.mark.parametrize("vram,rom", [(MAIN, MAIN_ROM), (OVERLAY, FIRST_ROM), (OVERLAY, SECOND_ROM)])
@pytest.mark.parametrize("section", [".rodata", ".rdata", ".lit4"])
def test_a_constant_no_segment_maps_is_compared_with_the_bytes_loaded_with_the_code(vram, rom, section):
    # each overlay's pool is its own: the other one's value at the same address must not decide
    values = {MAIN_ROM + POOL: RIGHT, FIRST_ROM + POOL: RIGHT, SECOND_ROM + POOL: RIGHT}
    for other in (FIRST_ROM, SECOND_ROM):
        if other != rom and vram == OVERLAY:
            values[other + POOL] = WRONG
    right = _judge(_candidate(RIGHT, section), vram, rom, vram + POOL, values)
    assert right.exact, right.problems
    wrong = _judge(_candidate(WRONG, section), vram, rom, vram + POOL, values)
    assert not wrong.exact and any("differs from the ROM" in p for p in wrong.problems), wrong.problems


def test_a_module_linked_without_its_kseg0_bit_reads_its_pool_at_the_bit():
    low = (MAIN + POOL) & 0x7FFFFFFF
    values = {MAIN_ROM + POOL: RIGHT}
    assert _judge(_candidate(RIGHT), MAIN, MAIN_ROM, low, values).exact
    assert not _judge(_candidate(WRONG), MAIN, MAIN_ROM, low, values).exact


def test_a_variable_in_bss_still_passes():
    result = _judge(_candidate(WRONG, ".data"), MAIN, MAIN_ROM, MAIN + 0x8000, {})
    assert result.exact, result.problems


@pytest.mark.parametrize("address", [
    MAIN + 0x8000,  # past the image
    MAIN + FIRST_ROM + 0x100 - MAIN_ROM,  # past code that loads elsewhere: an overlay's data copied on its own
])
def test_a_constant_outside_the_loaded_image_is_not_compared_with_other_bytes(address):
    """One game copies an overlay's data away from its code; the bytes at the code's offset are something else."""
    result = _judge(_candidate(RIGHT), MAIN, MAIN_ROM, address, {FIRST_ROM + 0x100: WRONG})
    assert result.exact, result.problems


def test_check_again_reopens_only_the_matches_whose_constants_are_wrong(monkeypatch):
    """Matches saved before the judge compared these constants: each is judged again, and the wrong ones open."""
    words = list(CODE)
    for at, kind in RELOCS:
        words[at // 4] = match._patch(words[at // 4], kind, MAIN + POOL, 0)
    code = _words(words, ">")
    rom = bytearray(0x4000)
    rom[MAIN_ROM:MAIN_ROM + 16] = code
    rom[MAIN_ROM + POOL:MAIN_ROM + POOL + 4] = struct.pack(">I", RIGHT)
    rows = [{"name": NAME, "vram": MAIN, "rom_offset": MAIN_ROM, "unit": None, "target": code,
             "matched_source": value, "relocs": json.dumps([(at, kind, MAIN + POOL) for at, kind in RELOCS])}
            for value in (RIGHT, WRONG)]
    rows[1]["name"] = "invented"
    reader = object.__new__(Core)
    reader._roms = {1: (bytes(rom), list(SEGMENTS))}

    def evaluate(fn, proj, obj, diagnostics):
        target = match.RomTarget(NAME, MAIN, code, [(at, kind, MAIN + POOL) for at, kind in RELOCS], big_endian=True)
        result = match.link(obj, NAME, target, SymbolTable([Symbol(NAME, MAIN, 16, "func")]), reader.reader(proj, fn))
        return result.candidate, result.exact, result.problems

    reopened = []
    net = SimpleNamespace(
        project_store=lambda pid: SimpleNamespace(all=lambda *a: rows), cfg=lambda proj: {"big_endian": True},
        reader=reader.reader, _context=lambda pid, unit: {"header": ""}, _evaluate=evaluate,
        _compile=lambda proj, header, source, fn: SimpleNamespace(ok=True, obj=_candidate(source)),
        _reopen=lambda proj, names, why: reopened.extend(names) or names)
    assert constant_recheck.run(net, {"id": 1}, lambda line: None) == 1
    assert reopened == ["invented"]
