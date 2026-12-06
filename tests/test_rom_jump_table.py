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
STT_OBJECT, STT_FUNC, STT_SECTION = 1, 2, 3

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

@pytest.fixture(autouse=True, params=["python", "rust"])
def judge(request, monkeypatch):
    """Every case through both ROM linkers: rom/match.py's and the gateway's (`mips_rom.rs`), which the app's attempt
    workers use. Both must refuse the same wrong tables. The Rust one is skipped where the gateway isn't built."""
    if request.param == "python":
        yield
        return
    from decompnet.app import mcp_gateway
    from decompnet.rom.desktop_judge import RustJudge

    if not (program := mcp_gateway.built()):
        pytest.skip("the gateway isn't built (cargo build --release in gateway/)")
    monkeypatch.setenv("DECOMP_MCP_GATEWAY", str(program))
    rust = RustJudge()

    def linked(*args):
        result = rust.link(*args)
        assert result is not None, "the Rust linker declined the object"
        return result
    token = match.rom_linker.set(linked)
    try:
        yield
    finally:
        match.rom_linker.reset(token)
        rust.close()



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
    header = (ident + struct.pack(order + "HHIIIIIHHHHHH", 1, 8, 1, 0, 0, len(body), 0,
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
            code: list[int] = CODE, text_relocs: tuple[tuple[int, int], ...] = ((HI16_AT, match.R_MIPS_HI16),
                                                                              (LO16_AT, match.R_MIPS_LO16)),
            anonymous: bool = False, tail: tuple[int, ...] = ()) -> bytes:
    """A candidate object: the function of `code` and a `data_name` datum in .rodata holding `data`.

    The function's `%hi`/`%lo` pair points at the datum, and each `data_relocs` entry (offset, type, symbol name)
    is a relocation inside the datum, like a jump table's entries pointing at code. A local symbol names the
    datum and gives its size, as a compiler's `.L`-less object does. `anonymous`: no symbol names it, and the
    function's relocations are against .rodata itself, as a switch's `.L` table is; `tail`: words the object
    keeps after the datum, which the function doesn't use.
    """
    text = _words(code, order)
    rodata = _words(data, order)
    symtab, strtab = _symbols(order, [  # (the table's index 0 is ELF's null symbol)
        ("", 0, 0, STB_LOCAL, STT_SECTION, RODATA) if anonymous
        else (data_name, 0, len(rodata), STB_LOCAL, STT_OBJECT, RODATA),
        (NAME, 0, len(text), STB_GLOBAL, STT_FUNC, TEXT),
    ])
    rodata += _words(list(tail), order)
    indices = {data_name: 1, NAME: 2}
    text_rel = [(at, rtype, indices[data_name]) for at, rtype in text_relocs]
    data_rel = [(at, rtype, indices[sym]) for at, rtype, sym in data_relocs]
    return _elf(order, [
        (".text", SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, 0, text, 0, 0),
        (".rodata", SHT_PROGBITS, SHF_ALLOC, 0, rodata, 0, 0),
        (".symtab", SHT_SYMTAB, 0, 0, symtab, STRTAB, 2),
        (".strtab", SHT_STRTAB, 0, 0, strtab, 0, 0),
        (".rel.text", SHT_REL, 0, 0, _relocations(order, text_rel), SYMTAB, TEXT),
        (".rel.rodata", SHT_REL, 0, 0, _relocations(order, data_rel), SYMTAB, RODATA),
    ])


def _target(order: str, table: list[int], code: list[int] = CODE,
            text_relocs: tuple[tuple[int, int], ...] = ((HI16_AT, match.R_MIPS_HI16), (LO16_AT, match.R_MIPS_LO16)),
            gp: int = 0) -> tuple[match.RomTarget, dict[int, bytes]]:
    """The game at `VRAM`: its function (the same `code`, with the table's address filled in) and its table."""
    relocs = [(at, rtype, TABLE) for at, rtype in text_relocs]
    words = list(code)
    for off, rtype, dest in relocs:
        words[off // 4] = match._patch(words[off // 4], rtype, dest, gp)
    target = match.RomTarget(NAME, VRAM, _words(words, order), relocs, big_endian=(order == ">"), gp=gp)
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


@pytest.mark.parametrize("order", [">", "<"])
@pytest.mark.parametrize("wrong", [None, 2])
def test_a_table_with_no_symbol_ends_at_its_last_entry(order, wrong):
    """A switch's `.L` table has no symbol, so its extent ran on into whatever the object keeps after it, which
    isn't placed with it: the word after the table here is the object's own, and the game's differs. The table's
    entries are still all compared (#335 review)."""
    obj = _object(order, list(CASES), "table", [(at, match.R_MIPS_32, NAME) for at in ENTRIES], anonymous=True,
                  tail=(0x12345678,))
    cases = list(CASES)
    if wrong is not None:
        cases[wrong] = CASES[wrong - 1]
    target, image = _target(order, [VRAM + at for at in cases] + [0x0BADF00D])
    result = match.link(obj, NAME, target, _names(), _read(image))
    if wrong is None:
        assert result.exact, result.problems
    else:
        assert not result.exact and any("differs from the ROM" in p for p in result.problems), result.problems


@pytest.mark.parametrize("code, entries", [(FLAT_CODE, 1), (FLAT_CODE, 2), (CODE, 1)])
def test_a_pointer_with_no_rom_bytes_is_still_skipped(code, entries):
    """A pointer the game keeps in .bss (the candidate wrote an initialized static for it), or two loaded at
    their fixed address, are skipped where the ROM has no bytes, as before #335: only a table the code indexes,
    a switch's, is never .bss (#335 review)."""
    obj = _object(">", [0] * entries, "ptr", [(4 * i, match.R_MIPS_32, NAME) for i in range(entries)], code=code)
    target, image = _target(">", [VRAM] * entries, code=code)
    del image[TABLE]
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert result.exact, result.problems


@pytest.mark.parametrize("order", [">", "<"])
def test_a_table_of_addresses_loaded_at_a_fixed_address_is_compared_whole(order):
    """A load of a table's first entry still reads a table of addresses, which other code may index: its third
    entry here differs, and the `lw`'s width covers only the first (#335)."""
    obj = _object(order, [0x0, 0x4, 0x8, 0xC], "table", [(at, match.R_MIPS_32, NAME) for at in ENTRIES],
                  code=FLAT_CODE)
    target, image = _target(order, [VRAM, VRAM + 4, VRAM + 0xC, VRAM + 0xC], code=FLAT_CODE)
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert not result.exact and any("differs from the ROM" in p for p in result.problems), result.problems


@pytest.mark.parametrize("order", [">", "<"])
def test_a_table_indexed_with_subu_is_compared_whole(order):
    """`subu $at,$at,$a0` indexes a table as `addu` does (#335 review)."""
    code = list(CODE)
    code[1] = 0x00240823  # subu $at,$at,$a0
    obj = _object(order, [0x11, 0x22, 0x33, 0x44], "table", [], code=code)
    target, image = _target(order, [0x11, 0x99, 0x33, 0x44], code=code)
    result = match.link(obj, NAME, target, _names(), _read(image))
    assert not result.exact and any("differs from the ROM" in p for p in result.problems), result.problems


GP = TABLE + 0x100  # the game's $gp
GP_AT = 0x04  # the load whose low half holds the table's $gp-relative offset
# addu $at,$a0,$gp; lw $v0,%gp_rel(table)($at); jr $ra
GP_INDEXED = [0x009C0821, 0x8C220000, 0x03E00008, 0x00000000]
# lw $v0,%gp_rel(table)($gp): the datum itself, at its fixed address
GP_FIXED = [0x00000000, 0x8F820000, 0x03E00008, 0x00000000]


@pytest.mark.parametrize("order", [">", "<"])
@pytest.mark.parametrize("code, exact", [(GP_INDEXED, False), (GP_FIXED, True)])
def test_a_gp_relative_table_the_code_indexes_is_compared_whole(order, code, exact):
    """A small table in .sdata (a PS1 game's -G8) is indexed as `addu $at,$a0,$gp; lw $v0,%gp_rel(t)($at)`:
    any entry can be the one read, so its second word, which differs, is compared. A load from `$gp` itself reads
    the datum at its fixed address, and its width stands (#335 review)."""
    relocs = ((GP_AT, match.R_MIPS_GPREL16),)
    obj = _object(order, [0x11, 0x22, 0x33, 0x44], "table", [], code=code, text_relocs=relocs)
    target, image = _target(order, [0x11, 0x99, 0x33, 0x44], code=code, text_relocs=relocs, gp=GP)
    result = match.link(obj, NAME, target, _names(), _read(image))
    if exact:
        assert result.exact, result.problems
    else:
        assert not result.exact and any("differs from the ROM" in p for p in result.problems), result.problems


@pytest.mark.parametrize("order", [">", "<"])
@pytest.mark.parametrize("wrong", [None, 1, 3])
def test_a_table_the_disassembler_left_as_raw_numbers_is_compared_whole(order, wrong):
    """#312: a table that is tail data of an overlay has no symbol, so the ROM's `lui`/`lw` carry its address as
    plain numbers and the target has no relocation for them. The candidate's own pair still places its table
    there, and every entry is compared (#335), not just the first."""
    obj = _object(order, list(CASES), "table", [(at, match.R_MIPS_32, NAME) for at in ENTRIES])
    cases = list(CASES)
    if wrong is not None:
        cases[wrong] = CASES[wrong - 1]
    annotated, image = _target(order, [VRAM + at for at in cases])
    target = match.RomTarget(NAME, VRAM, annotated.code, [], big_endian=(order == ">"))
    result = match.link(obj, NAME, target, _names(), _read(image))
    if wrong is None:
        assert result.exact, result.problems
    else:
        assert not result.exact and any("differs from the ROM" in p for p in result.problems), result.problems
