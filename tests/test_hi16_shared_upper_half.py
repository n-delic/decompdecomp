"""A `%hi` names only the upper half of an address, so the judge places a literal by its `%lo` (rom/match.py).

IDO loads a double literal's halves the other way round after a sum (`lwc1 $f8, 0x4C($at); mul.d; lwc1 $f9,
0x48($at)`): the assembler pairs the `lui` with the `%lo` that came first in its source (the high word, 0x48), while
the target's disassembly names the `lui` after the first `%lo` after it (0x4C). Before, the `lui` placed the
literal at 0x4C's address, the `%lo` of 0x48 then disagreed, and an exact source of an N64 menu function scored 300
("is used for two different ROM addresses")."""
import struct
from io import BytesIO

import pytest
from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

from decompnet import toolchains
from decompnet.compiler import compile_source
from decompnet.project import compiler_config
from decompnet.rom import match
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
    STT_SECTION,
    SYMTAB,
    TEXT,
    _elf,
    _relocations,
    _symbols,
    _words,
    judge,
)

POOL = 0x8017E270
SOURCE = '''typedef struct { short a; short b; } Pair;
extern Pair P[], Q[];
extern float Y[];
void f(void) {
    Y[0] = (float)P[0].a * 0.8 + 204.0;
    Y[1] = ((float)Q[0].a + (float)P[0].a) * 0.8 + 204.0;
}
'''
FLAGS = ['-g3', '-O1', '-mips1', '-G', '0', '-non_shared', '-Xcpluscomm', '-Wab,-r4300_mul', '-woff', '649,838,712']


def compiled(tmp_path):
    cfg = compiler_config(tmp_path, {'compiler': {'toolchain': 'ido-5.3', 'flags': FLAGS}})
    out = compile_source(cfg, '', SOURCE)
    assert out.ok, out.log
    elf = ELFFile(BytesIO(out.obj))
    start = next(s for s in elf.get_section_by_name('.symtab').iter_symbols() if s.name == 'f')
    text = elf.get_section(start['st_shndx']).data()
    refs = []  # (offset in f, type, literal-pool offset its own `%lo` names) of the pool's references
    for sec in elf.iter_sections():
        if not isinstance(sec, RelocationSection) or sec['sh_info'] != start['st_shndx']:
            continue
        symtab = elf.get_section(sec['sh_link'])
        for r in sec.iter_relocations():
            sym = symtab.get_symbol(r['r_info_sym'])
            if r['r_info_type'] not in (match.R_MIPS_HI16, match.R_MIPS_LO16) or sym['st_info']['type'] != 'STT_SECTION':
                continue
            if elf.get_section(sym['st_shndx']).name not in ('.rodata', '.rdata'):
                continue
            low = struct.unpack('>I', text[r['r_offset']:r['r_offset'] + 4])[0] & 0xFFFF
            refs.append((r['r_offset'] - start['st_value'], r['r_info_type'], low - (0x10000 if low & 0x8000 else 0)))
    return out.obj, start['st_size'], sorted(refs)


def read(addr, n):
    data = struct.pack('>4d', 0.8, 204.0, 0.8, 204.0)
    at = addr - POOL
    return data[at:at + n] if 0 <= at and at + n <= len(data) else None


@pytest.mark.skipif(toolchains.installed('ido-5.3') is None, reason='needs the pinned IDO 5.3 compiler')
def test_a_lui_named_after_the_low_word_does_not_misplace_the_double(tmp_path):
    obj, size, refs = compiled(tmp_path)
    lows = [(off, value) for off, kind, value in refs if kind == match.R_MIPS_LO16]
    # the shape this is about: a literal's low word (+4) loaded before its high word
    assert any(b == a + 4 and later < earlier for (earlier, a), (later, b) in
               ((x, y) for x in lows for y in lows)), refs
    # The target as the disassembler names it: each `%lo` its own address, each `lui` the first `%lo` after it.
    target = []
    for off, kind, value in refs:
        if kind == match.R_MIPS_HI16:
            value = next(v for o, v in lows if o > off)
        target.append((off, kind, POOL + value))
    result = match.link(obj, 'f', match.RomTarget('f', 0x80001000, bytes(size), target), SymbolTable(), read)
    assert not any('two different ROM addresses' in p for p in result.problems), result.problems
    assert not any('differs from the ROM' in p for p in result.problems), result.problems
    assert sorted(set(next(iter(result.placements.values())).values())) == [POOL + 4 * k for k in range(8)]


@pytest.mark.skipif(toolchains.installed('ido-5.3') is None, reason='needs the pinned IDO 5.3 compiler')
def test_a_low_half_that_names_another_upper_half_still_conflicts(tmp_path):
    obj, size, refs = compiled(tmp_path)
    lows = [(off, value) for off, kind, value in refs if kind == match.R_MIPS_LO16]
    # The same, but every `lui` names an address 64 KiB away: no `%lo` can agree with it, so it stays a problem.
    target = []
    for off, kind, value in refs:
        if kind == match.R_MIPS_HI16:
            value = next(v for o, v in lows if o > off) + 0x10000
        target.append((off, kind, POOL + value))
    result = match.link(obj, 'f', match.RomTarget('f', 0x80001000, bytes(size), target), SymbolTable(), read)
    assert result.problems


# The same shape without IDO, through both linkers: the app's judge is the Rust one, which did not get #7975 and
# refused eight exact matches of an N64 platformer.
LUI, HIGH, LOW = 0x3C010000, 0xC4290000, 0xC4280004  # lui $at; lwc1 $f9, 0($at); lwc1 $f8, 4($at)
DOUBLE = struct.pack('>d', 0.04)


def _double_after_sum(lui_names):
    code = _words([LUI, LOW, HIGH, 0x03E00008, 0], '>')
    relocs = ((0, match.R_MIPS_HI16), (4, match.R_MIPS_LO16), (8, match.R_MIPS_LO16))
    symtab, strtab = _symbols('>', [('', 0, 0, STB_LOCAL, STT_SECTION, RODATA),
                                    (NAME, 0, len(code), STB_GLOBAL, STT_FUNC, TEXT)])
    obj = _elf('>', [
        ('.text', SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, 0, code, 0, 0),
        ('.rodata', SHT_PROGBITS, SHF_ALLOC, 0, DOUBLE, 0, 0),
        ('.symtab', SHT_SYMTAB, 0, 0, symtab, STRTAB, 2),
        ('.strtab', SHT_STRTAB, 0, 0, strtab, 0, 0),
        ('.rel.text', SHT_REL, 0, 0, _relocations('>', [(at, kind, 1) for at, kind in relocs]), SYMTAB, TEXT),
    ])
    named = {0: lui_names, 4: POOL + 4, 8: POOL}
    words = [match._patch(word, kind, named[at], 0) for (at, kind), word in zip(relocs, (LUI, LOW, HIGH))]
    target = match.RomTarget(NAME, 0x80001000, _words([*words, 0x03E00008, 0], '>'),
                             [(at, kind, named[at]) for at, kind in relocs], big_endian=True)
    return match.link(obj, NAME, target, SymbolTable(), lambda at, n: DOUBLE[at - POOL:at - POOL + n] or None)


def test_both_linkers_place_a_double_by_its_low_halves():
    result = _double_after_sum(POOL + 4)  # the `lui` named after the `%lo` of the low word
    assert result.exact, result.problems
    assert not _double_after_sum(POOL + 0x10004).exact


def test_a_zero_low_word_does_not_drag_a_double_onto_other_zeros():
    """360.0/1024 has a zero low word. References to two zeroed globals voted the literal's base onto them, and the
    high word followed although the ROM there is not its bytes: an exact match of an N64 platformer reopened."""
    double = struct.pack('>d', 360 / 1024)
    relocs = ((0, match.R_MIPS_HI16), (4, match.R_MIPS_LO16), (8, match.R_MIPS_LO16))
    zeros = 0x800BC548
    # two globals at `zeros` and `zeros + 4` (the second loaded twice), before the literal
    others = [(0, match.R_MIPS_HI16, zeros), (4, match.R_MIPS_LO16, zeros),
              (8, match.R_MIPS_HI16, zeros + 4), (12, match.R_MIPS_LO16, zeros + 4),
              (16, match.R_MIPS_HI16, zeros + 4), (20, match.R_MIPS_LO16, zeros + 4)]
    globals_code = [match._patch(0x3C020000 if kind == match.R_MIPS_HI16 else 0x8C420000, kind, addr, 0)
                    for _, kind, addr in others]
    mine = _words([0x3C020000, 0x8C420000] * 3 + [LUI, HIGH, LOW, 0x03E00008, 0], '>')
    symtab, strtab = _symbols('>', [('', 0, 0, STB_LOCAL, STT_SECTION, RODATA),
                                    (NAME, 0, len(mine), STB_GLOBAL, STT_FUNC, TEXT),
                                    ('A', 0, 0, STB_GLOBAL, 0, 0), ('B', 0, 0, STB_GLOBAL, 0, 0)])
    rows = [(0, match.R_MIPS_HI16, 3), (4, match.R_MIPS_LO16, 3), (8, match.R_MIPS_HI16, 4),
            (12, match.R_MIPS_LO16, 4), (16, match.R_MIPS_HI16, 4), (20, match.R_MIPS_LO16, 4),
            *((24 + at, kind, 1) for at, kind in relocs)]
    obj = _elf('>', [
        ('.text', SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, 0, mine, 0, 0),
        ('.rodata', SHT_PROGBITS, SHF_ALLOC, 0, double, 0, 0),
        ('.symtab', SHT_SYMTAB, 0, 0, symtab, STRTAB, 2),
        ('.strtab', SHT_STRTAB, 0, 0, strtab, 0, 0),
        ('.rel.text', SHT_REL, 0, 0, _relocations('>', rows), SYMTAB, TEXT),
    ])
    words = [match._patch(word, kind, value, 0) for word, kind, value in
             ((LUI, match.R_MIPS_HI16, POOL), (HIGH, match.R_MIPS_LO16, POOL), (LOW, match.R_MIPS_LO16, POOL + 4))]
    # The disassembler names only the low word's load; the other two are left as plain numbers.
    target = match.RomTarget(NAME, 0x80001000, _words([*globals_code, *words, 0x03E00008, 0], '>'),
                             [*others, (32, match.R_MIPS_LO16, POOL + 4)], big_endian=True)
    symbols = SymbolTable()
    symbols.add(Symbol('A', zeros, 4, 'data'))
    symbols.add(Symbol('B', zeros + 4, 4, 'data'))

    def rom(addr, n):
        if zeros <= addr < zeros + 8:
            return bytes(n)
        return double[addr - POOL:addr - POOL + n] or None

    result = match.link(obj, NAME, target, symbols, rom)
    assert result.exact, result.problems
