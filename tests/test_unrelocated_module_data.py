"""A module linked without its KSEG0 bit (an N64 game's overlays address their switch tables at 0x00202810 while their
code runs at 0x8024xxxx): the judge reads the table through the code's own ROM delta and compares it byte for byte,
setting the bit only on entries that are the candidate's own code pointers."""

import struct

from decompnet.rom import split
from decompnet.rom.match import unrelocated_pointers

DISPATCH = [0x3C020000, 0x24422000, 0x00041880, 0x00621821, 0x8C620000, 0x00400008, 0x00000000, 0x03E00008,
            0x00000000, 0x03E00008, 0x00000000, 0x00000000, 0x00000000, 0x00000000, 0x00000000, 0x00000000]


def _game(entries=(0x101C, 0x1024)):
    rom = bytearray(0x3000)
    rom[0x1000:0x1040] = struct.pack(">16I", *DISPATCH)  # lui/addiu table 0x2000, addu, lw 0, jr
    rom[0x2000:0x2000 + 4 * len(entries)] = struct.pack(f">{len(entries)}I", *entries)
    cfg = {"segments": [{"name": "module", "type": "code", "start": 0x1000, "vram": 0x80001000},
                        {"type": "bin", "start": 0x1040}, [0x3000]]}
    return bytes(rom), cfg


def test_a_module_whose_switches_prove_it_maps_its_low_addresses():
    rom, cfg = _game()
    assert split.slot_data(cfg, rom) == [(0x1000, 0x1040, 0, 0, 0x3000)]


def test_no_mapping_without_proof():
    rom, cfg = _game(entries=(0x5000, 0x1024))  # an entry that doesn't jump into the module
    assert split.slot_data(cfg, rom) == []
    rom, cfg = _game(entries=(0x8000101C, 0x80001024))  # already relocated: nothing to undo
    assert split.slot_data(cfg, rom) == []


def test_only_the_candidates_code_pointers_are_relocated():
    stored = struct.pack(">3I", 0x0000101C, 0x00001024, 0x00000007)
    mine = struct.pack(">3I", 0x8000101C, 0x80001024, 0x00000007)
    assert unrelocated_pointers(stored, mine, {0, 4}, "big") == mine
    # a wrong entry stays wrong, and a word that isn't a code pointer is compared as stored
    wrong = struct.pack(">3I", 0x80001024, 0x8000101C, 0x80000007)
    assert unrelocated_pointers(stored, wrong, {0, 4}, "big") == stored
    assert unrelocated_pointers(stored, mine, {0}, "big")[4:8] == stored[4:8]


def test_a_module_linked_above_its_rom_offset_maps_from_its_first_byte():
    """A module linked at 0x00101000 whose code sits at ROM 0x1000 (its .rodata before the code, at ROM 0x2000 for
    0x00102000): link address 0 lies before the ROM, so the mapping starts at the ROM's first byte (an N64 game's
    script interpreter judged "the ROM has no bytes at D_00102058" with every instruction exact)."""
    rom = bytearray(0x3000)
    dispatch = [0x3C020010, *DISPATCH[1:]]  # lui 0x10: the table at 0x00102000
    rom[0x1000:0x1040] = struct.pack(">16I", *dispatch)
    rom[0x2000:0x2008] = struct.pack(">2I", 0x0010101C, 0x00101024)
    cfg = {"segments": [{"name": "module", "type": "code", "start": 0x1000, "vram": 0x80101000},
                        {"type": "bin", "start": 0x1040}, [0x3000]]}
    assert split.slot_data(cfg, bytes(rom)) == [(0x1000, 0x1040, 0, 0x100000, 0x103000)]
    # the same module whose table would sit before the ROM's first byte proves nothing
    rom[0x1000:0x1004] = struct.pack(">I", 0x3C020000)
    assert split.slot_data(cfg, bytes(rom)) == []
