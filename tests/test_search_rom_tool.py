"""search_rom: an instruction sequence or a byte pattern searched through the original game, read-only."""
import sqlite3

import pytest

from decompnet.agents.api import api_tool_schemas
from decompnet.app import rom_search, tool_policy, tools
from decompnet.network import NetworkError
from decompnet.rom.split import Segment

A = """glabel func_80001000
/* 1000 80001000 3C028004 */  lui         $v0, %hi(D_80045478)
/* 1004 80001004 24425478 */  addiu       $v0, $v0, 0x5478
/* 1008 80001008 03E00008 */  jr          $ra
/* 100C 8000100C 00000000 */   nop
"""
B = """glabel func_80001010
/* 1010 80001010 27BDFFE8 */  addiu       $sp, $sp, -0x18
/* 1014 80001014 3C038004 */  lui         $v1, %hi(D_80045478)
/* 1018 80001018 8C625478 */  lw          $v0, 0x5478($v1)
/* 101C 8000101C 03E00008 */  jr          $ra
/* 1020 80001020 27BD0018 */   addiu       $sp, $sp, 0x18
"""


class Store:
    def __init__(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("CREATE TABLE functions(id INTEGER PRIMARY KEY, project_id INT, name TEXT, vram INT, "
                        "rom_offset INT, size INT, status TEXT, asm TEXT)")
        for i, (name, vram, rom, size, status, asm) in enumerate(
                [("func_80001000", 0x80001000, 0x1000, 16, "open", A),
                 ("func_80001010", 0x80001010, 0x1010, 20, "matched", B)], 1):
            self.db.execute("INSERT INTO functions VALUES(?,?,?,?,?,?,?,?)", (i, 1, name, vram, rom, size, status, asm))

    def all(self, sql, *args):
        return self.db.execute(sql, args).fetchall()

    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()


class Net:
    def __init__(self):
        self.store = Store()
        rom = bytearray(0x2000)
        rom[0x1000:0x1008] = bytes.fromhex("3C0280042442")[:6] + b"\x54\x78"
        rom[0x1500:0x1504] = bytes.fromhex("3C028004")  # a word outside every function
        self.rom = bytes(rom)

    def _project(self, slug):
        return {"id": 1, "slug": slug}

    def project_store(self, project_id):
        return self.store

    def _rom(self, proj):
        return self.rom, [Segment("main", 0x1000, 0x1400, 0x80001000), Segment("ovl", 0x1400, 0x1800, 0x80090000, "ovl")]


def test_registered_for_rom_projects_only():
    assert 'search_rom' in tools.HANDLERS and 'search_rom' in tools.READ_ONLY and 'search_rom' in tools.QUICK_TOOLS
    assert 'search_rom' in tools.tool_names(False) and 'search_rom' not in tools.tool_names(True)
    assert 'search_rom' in tool_policy.PRESETS['investigation'][1]
    assert 'search_rom' in {t['function']['name'] for t in api_tool_schemas()}


def test_instruction_sequences_match_consecutive_instructions_across_functions():
    text = rom_search.run(Net(), None, "g", r"lui .*, %hi\(D_80045478\); (addiu|lw) ")
    assert text.startswith("2 place(s) in 2 function(s)")
    assert "func_80001000 at 0x80001000 (open)" in text
    assert "func_80001010 at 0x80001014 (matched)" in text and "8C625478" not in text and "lw          $v0" not in text
    assert "lw $v0, 0x5478($v1)" in text


def test_a_step_that_is_not_the_next_instruction_does_not_match():
    assert "0 place(s)" in rom_search.run(Net(), None, "g", "lui .*; jr ")
    assert "0 place(s)" in rom_search.run(Net(), None, "g", "addiu .*; lui .*", status="open")


def test_status_limits_the_functions_searched_and_limit_the_hits():
    assert rom_search.run(Net(), None, "g", "jr ", status="matched").startswith("1 place(s) in 1 function(s)")
    capped = rom_search.run(Net(), None, "g", "jr ", limit=1)
    assert capped.startswith("1+ place(s)") and "narrow the pattern" in capped


def test_bytes_are_found_in_data_too_and_say_where_they_load():
    text = rom_search.run(Net(), None, "g", "3C02???? 2442????", kind="bytes")
    assert text.startswith("1 place(s) in the ROM")
    assert "ROM 0x1000, loads at 0x80001000, inside func_80001000" in text
    text = rom_search.run(Net(), None, "g", "3C028004", kind="bytes")
    assert "ROM 0x1500, loads at 0x80090100 (overlay ovl)" in text and "inside" not in text.split("ROM 0x1500")[1]
    assert "ROM 0x1000" in text


def test_whole_words_are_found_only_at_word_boundaries():
    net = Net()
    net.rom = b"\x00" * 0x1001 + bytes.fromhex("3C028004") + b"\x00" * 0xFFB
    assert "0 place(s)" in rom_search.run(net, None, "g", "3C028004", kind="bytes")
    assert "1 place(s)" in rom_search.run(net, None, "g", "3C 02 80 04", kind="bytes")


def test_a_nibble_wildcard_and_bad_input():
    regex, length, words = rom_search.parse_bytes("0x3C?2 ?0")
    assert length == 3 and not words and regex.fullmatch(bytes.fromhex("3C0270")) and not regex.fullmatch(bytes.fromhex("3C0271"))
    for bad in ("", "3C0", "ZZ", "????", "00" * 65):
        with pytest.raises(NetworkError):
            rom_search.parse_bytes(bad)
    for bad in ("", " ; ", "a(", ";".join(["x"] * 13), "x" * 401):
        with pytest.raises(NetworkError):
            rom_search.parse_instructions(bad)
    with pytest.raises(NetworkError, match="kind"):
        rom_search.run(Net(), None, "g", "x", kind="text")
