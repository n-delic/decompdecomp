"""#335: the judge compares a switch's whole jump table with the ROM, not only the one entry a load names.

A switch loads its table as `lui $at,%hi(jtbl); addu $at,$at,$idx; lw $t,%lo(jtbl)($at)`. The `lw` moves four
bytes, so the judge used to compare the table's first entry only. A candidate that sends a case to another body
compiles to the same code bytes (the bodies stay in source order) and only its table's entries move, so a table
with a wrong later entry could match while jumping to the wrong code at run time.

These objects are assembled here word by word, so the test needs no compiler and runs everywhere. `>` is a
big-endian game (N64) and `<` a little-endian one (PS1, PS2, PSP).
"""

import struct

import pytest

from decompnet.rom import match
from decompnet.rom.symbols import Symbol, SymbolTable

# a hand-made ELF: header, the sections' contents one after another, then the section headers
ELF_HEADER_BYTES, SECTION_HEADER_BYTES, SYMBOL_BYTES, RELOCATION_BYTES = 52, 40, 16, 8
SHT_PROGBITS, SHT_SYMTAB, SHT_STRTAB, SHT_REL = 1, 2, 3, 9
SHF_ALLOC, SHF_EXECINSTR = 2, 4
STB_LOCAL, STB_GLOBAL = 0, 1
STT_OBJECT, STT_FUNC = 1, 2

TEXT, RODATA, SYMTAB, STRTAB, REL_TEXT, REL_RODATA = 1, 2, 3, 4, 5, 6

NAME = "switch_pick"
VRAM = 0x80001000
TABLE = 0x80001800
CASES = (0x20, 0x2C, 0x38, 0x44)  # where each case body starts in the function
ENTRIES = (0x00, 0x04, 0x08, 0x0C)  # where the table's four entries sit inside it
HI16_AT, LO16_AT = 0x00, 0x08  # the words whose low halves hold the table's address

# lui $at,%hi(table); addu $at,$at,$a0; lw $v0,%lo(table)($at); jr $v0, then four case bodies
CODE = [
    0x3C010000, 0x00240821, 0x8C220000, 0x00400008, 0x00000000, 0x00000000, 0x00000000, 0x00000000,
    0x2402000B, 0x03E00008, 0x00000000,
    0x24020016, 0x03E00008, 0x00000000,
    0x24020021, 0x03E00008, 0x00000000,
    0x2402002C, 0x03E00008, 0x00000000,
]
# the same load at the fixed address the `lui` names: no index is added to `$at`
FLAT_CODE = [0x3C010000, 0x00000000, 0x8C220000, 0x03E00008, 0x00000000]


def _elf(order: str, sections: list[tuple[str, int, int, int, bytes, int, int]]) -> bytes:
    """A MIPS ELF in `order` with these sections: (name, type, flags, address, contents, link, info)."""
    names = b"\0" + b"".join(name.encode() + b"\0" for name, *_ in sections) + b".shstrtab\0"
    body = bytearray(ELF_HEADER_BYTES)
    headers, name_at = [bytes(SECTION_HEADER_BYTES)], 1
    for name, kind, flags, address, data, link, info in sections + [(".shstrtab", SHT_STRTAB, 0, 0, names, 0, 0)]:
        entry = SYMBOL_BYTES if kind == SHT_SYMTAB else (RELOCATION_BYTES if kind == SHT_REL else 0)
        headers.append(struct.pack(order + "10I", name_at, kind, flags, address, len(body), len(data), link, info,
                                   4, entry))
        body += data
        name_at += len(name) + 1
    ident = b"\x7fELF" + bytes([1, 1 if order == "<" else 2, 1]) + bytes(9)
    header = (ident + struct.pack(order + "HHIIIIIHHHHHH", 2, 8, 1, 0x80000400, 0, len(body), 0,
                                  ELF_HEADER_BYTES, 32, 0, SECTION_HEADER_BYTES, len(headers), len(headers) - 1))
    return bytes(header) + bytes(body[ELF_HEADER_BYTES:]) + b"".join(headers)


def _symbols(order: str, entries: list[tuple[str, int, int, int, int, int]]) -> tuple[bytes, bytes]:
    """(.symtab, .strtab) for (name, value, size, bind, type, section index); locals come first."""
    strings, table = bytearray(b"\0"), bytearray(SYMBOL_BYTES)
    for name, value, size, bind, kind, shndx in entries:
        table += struct.pack(order + "IIIBBH", len(strings), value, size, bind << 4 | kind, 0, shndx)
        strings += name.encode() + b"\0"
    return bytes(table), bytes(strings)


def _relocations(order: str, entries: list[tuple[int, int, int]]) -> bytes:
    """SHT_REL entries: (offset, type, symbol index)."""
    return b"".join(struct.pack(order + "II", off, symidx << 8 | rtype) for off, rtype, symidx in entries)


def _words(values: list[int], order: str) -> bytes:
    return b"".join(value.to_bytes(4, "little" if order == "<" else "big") for value in values)


def _object(order: str, data: list[int], data_name: str, data_relocs: list[tuple[int, int, str]],
            code: list[int] = CODE) -> bytes:
    """A candidate object: the function of `code` and a `data_name` datum in .rodata holding `data`.

    The function's `%hi`/`%lo` pair points at the datum, and each `data_relocs` entry (offset, type, symbol name)
    is a relocation inside the datum, like a jump table's entries pointing at code. A local symbol names the
    datum and gives its size, as a compiler's `.L`-less object does.
    """
    text = _words(code, order)
    rodata = _words(data, order)
    symtab, strtab = _symbols(order, [  # (the table's index 0 is ELF's null symbol)
        (data_name, 0, len(rodata), STB_LOCAL, STT_OBJECT, RODATA),
        (NAME, 0, len(text), STB_GLOBAL, STT_FUNC, TEXT),
    ])
    indices = {data_name: 1, NAME: 2}
    text_rel = [(HI16_AT, match.R_MIPS_HI16, indices[data_name]), (LO16_AT, match.R_MIPS_LO16, indices[data_name])]
    data_rel = [(at, rtype, indices[sym]) for at, rtype, sym in data_relocs]
    return _elf(order, [
        (".text", SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, 0, text, 0, 0),
        (".rodata", SHT_PROGBITS, SHF_ALLOC, 0, rodata, 0, 0),
        (".symtab", SHT_SYMTAB, 0, 0, symtab, STRTAB, 2),
        (".strtab", SHT_STRTAB, 0, 0, strtab, 0, 0),
        (".rel.text", SHT_REL, 0, 0, _relocations(order, text_rel), SYMTAB, TEXT),
        (".rel.rodata", SHT_REL, 0, 0, _relocations(order, data_rel), SYMTAB, RODATA),
    ])


def _target(order: str, table: list[int], code: list[int] = CODE) -> tuple[match.RomTarget, dict[int, bytes]]:
    """The game at `VRAM`: its function (the same `code`, with the table's address filled in) and its table."""
    relocs = [(HI16_AT, match.R_MIPS_HI16, TABLE), (LO16_AT, match.R_MIPS_LO16, TABLE)]
    words = list(code)
    for off, rtype, dest in relocs:
        words[off // 4] = match._patch(words[off // 4], rtype, dest)
    target = match.RomTarget(NAME, VRAM, _words(words, order), relocs, big_endian=(order == ">"))
    image = {VRAM: target.code, TABLE: _words(table, order)}
    return target, image


def _read(image: dict[int, bytes]):
    def read(addr: int, n: int) -> bytes | None:
        for base, data in image.items():
            if base <= addr and addr + n <= base + len(data):
                return data[addr - base:addr - base + n]
        return None
    return read


def _names(*extra: Symbol) -> SymbolTable:
    return SymbolTable([Symbol(NAME, VRAM, len(CODE) * 4, "func"), *extra])


def _jump_table(order: str, rom_cases: tuple[int, ...] = CASES) -> tuple[bytes, match.RomTarget, dict[int, bytes]]:
    """The candidate's table sends each case to `CASES`; the ROM's sends them to `rom_cases`.

    Either table's entries are addresses of the case bodies, so each is an R_MIPS_32 relocation against the
    function: the object holds the case offsets as addends, the game holds the addresses."""
    obj = _object(order, list(CASES), "table", [(at, match.R_MIPS_32, NAME) for at in ENTRIES])
    target, image = _target(order, [VRAM + at for at in rom_cases])
    return obj, target, image


@pytest.mark.parametrize("order", [">", "<"])
def test_the_right_jump_table_matches(order):
    obj, target, image = _jump_table(order)
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert result.exact, result.problems


@pytest.mark.parametrize("order", [">", "<"])
@pytest.mark.parametrize("wrong", [1, 2, 3])
def test_a_wrong_entry_after_the_first_is_refused(order, wrong):
    changed = list(CASES)
    changed[wrong] = CASES[wrong - 1]  # this case runs another body; the code is the same either way
    obj, target, image = _jump_table(order, tuple(changed))
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert not result.exact and any("differs from the ROM" in p for p in result.problems), result.problems


@pytest.mark.parametrize("order", [">", "<"])
def test_a_named_jump_table_with_a_wrong_entry_is_refused(order):
    """A named table (`jtbl_...`) is placed by its name, not by the ROM's code, and its whole extent is compared
    too: the second entry here sends a case to the wrong body (#335)."""
    obj = _object(order, list(CASES), "jtbl_80001800", [(at, match.R_MIPS_32, NAME) for at in ENTRIES])
    changed = list(CASES)
    changed[1] = CASES[2]
    target, image = _target(order, [VRAM + at for at in changed])
    named = _names(Symbol("jtbl_80001800", TABLE, 16, "jtbl"))
    result = match.link(obj, NAME, target, named, _read(image))
    assert not result.exact and any("differs from the ROM" in p for p in result.problems), result.problems


@pytest.mark.parametrize("order", [">", "<"])
def test_an_indexed_table_of_words_is_compared_whole(order):
    """An indexed table needn't hold addresses: the index still picks the entry that is read, so no width bounds
    the comparison (#335). The ROM's second word differs; the first, the one a `lw`'s width covers, is equal."""
    obj = _object(order, [0x11, 0x22, 0x33, 0x44], "table", [])
    target, image = _target(order, [0x11, 0x99, 0x33, 0x44])
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert not result.exact and any("differs from the ROM" in p for p in result.problems), result.problems


@pytest.mark.parametrize("order", [">", "<"])
def test_a_value_loaded_at_a_fixed_address_still_needs_its_width(order):
    """The width still limits data the code loads as a value at the fixed address its `lui` names: the word after
    it (another datum's, in this object's layout) needn't be the game's (#335)."""
    data = [0x0BADF00D, 0xCAFEBABE]
    obj = _object(order, data, "pair", [], code=FLAT_CODE)
    target, image = _target(order, [0x0BADF00D, 0x12345678], code=FLAT_CODE)
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert result.exact, result.problems


def test_a_table_at_an_unnamed_address_with_no_rom_bytes_is_a_problem():
    """A table placed where only the ROM's code points, with no bytes there (a gap), used to be skipped: that is
    the silent skip #335 removes for unnamed data, where nothing can say it is the game's .bss."""
    obj, target, image = _jump_table(">")
    del image[TABLE]  # the ROM has no bytes where its code points
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert not result.exact and any("no bytes at" in p for p in result.problems), result.problems


def test_an_unnamed_value_with_no_rom_bytes_is_still_skipped():
    """Only a table of addresses is a problem where the ROM has no bytes: a value the code loads there can be the
    game's .bss (an initialized static the candidate wrote for it), and stays as it was before #335."""
    obj = _object(">", [0x0BADF00D, 0xCAFEBABE], "pair", [], code=FLAT_CODE)
    target, image = _target(">", [0x0BADF00D, 0xCAFEBABE], code=FLAT_CODE)
    del image[TABLE]
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert result.exact, result.problems


def test_a_named_datum_with_no_rom_bytes_is_still_skipped():
    """A named datum can be the game's .bss, which is not in the ROM: it is still not compared, so a project keeps
    matching the code that uses it (#335)."""
    obj, target, image = _jump_table(">")
    del image[TABLE]
    # the candidate names its table the way the game names the .bss address
    obj = _object(">", [VRAM + at for at in CASES], "D_80001800", [])
    named = _names(Symbol("D_80001800", TABLE, 16, "bss"))
    result = match.link(obj, NAME, target, named, _read(image))
    assert result.exact, result.problems
