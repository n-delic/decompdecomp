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
from decompnet.rom.symbols import SymbolTable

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
