"""Constants in a file the game's own loader copies to RAM are compared, wherever the split put the code.

A platformer copies each scene's file to one address with an indexed DMA loader. The import had merged several of those
files into one segment at another address, so their float constants were mapped nowhere: the judge took them for .bss
and compared nothing, and C with any constant matched. The loader and its table say where each file goes.

The game is homemade: the loader of tests/test_n64_indexed_dma_directory.py and objects assembled word by word.
"""

import json
import struct
from types import SimpleNamespace

import pytest

from decompnet.app import constant_recheck
from decompnet.app.engine.core import Core
from decompnet.rom import match
from decompnet.rom.symbols import Symbol, SymbolTable
from tests.test_n64_indexed_dma_directory import fixture
from tests.test_rom_constant_pool import CODE, RELOCS, RIGHT, WRONG, _candidate
from tests.test_rom_jump_table import NAME, _words, judge  # noqa: F401 (`judge` runs every case through both linkers)

FIRST, SECOND = 0x2000, 0x2400  # two files the loader copies to one address
LOADED = 0x80110100
CONSTANT = LOADED + 0x100  # in the first file at 0x2100, in the second at 0x2500
SPLIT = 0x80300000  # where the split put both files, in one segment: the wrong address
FUNCTION = FIRST + 0x40


def _game(tmp_path):
    image, _, banks = fixture()
    assert [bank.start for bank in banks[:2]] == [FIRST, SECOND]
    words = list(CODE)
    for at, kind in RELOCS:
        words[at // 4] = match._patch(words[at // 4], kind, CONSTANT, 0)
    code = _words(words, ">")
    image[FUNCTION:FUNCTION + len(code)] = code
    struct.pack_into(">I", image, FIRST + 0x100, RIGHT)
    struct.pack_into(">I", image, SECOND + 0x100, WRONG)
    (tmp_path / "rom.z64").write_bytes(image)
    segments = [{"name": "main", "rom_start": 0, "rom_end": 0x1000, "vram": 0x80000400, "exclusive_ram_id": ""},
                {"name": "scenes", "rom_start": FIRST, "rom_end": 0x3000, "vram": SPLIT, "exclusive_ram_id": ""}]
    (tmp_path / "game.yaml").write_text(json.dumps({"options": {"target_path": "rom.z64"}, "segments": [
        {"name": s["name"], "type": "code", "start": s["rom_start"], "vram": s["vram"]} for s in segments
    ] + [[len(image)]]}))
    cfg = {"platform": "n64", "big_endian": True, "segments": segments, "rom": {"file": "rom.z64", "sha1": "0"}}
    net = object.__new__(Core)
    net.cfg = lambda proj: cfg
    net._roms = {}
    proj = {"id": 1, "root": str(tmp_path)}
    fn = {"name": NAME, "vram": SPLIT + FUNCTION - FIRST, "rom_offset": FUNCTION, "unit": None, "target": code,
          "relocs": json.dumps([(at, kind, CONSTANT) for at, kind in RELOCS])}
    return net, proj, fn


def _link(net, proj, fn, value):
    target = match.RomTarget(NAME, fn["vram"], fn["target"], json.loads(fn["relocs"]), big_endian=True)
    return match.link(_candidate(value), NAME, target, SymbolTable([Symbol(NAME, fn["vram"], 16, "func")]),
                      net.reader(proj, fn))


def test_a_constant_is_compared_with_the_file_the_loader_copies_there(tmp_path):
    net, proj, fn = _game(tmp_path)
    right = _link(net, proj, fn, RIGHT)
    assert right.exact, right.problems
    wrong = _link(net, proj, fn, WRONG)  # (the other file's value at the same address)
    assert not wrong.exact and any("differs from the ROM" in p for p in wrong.problems), wrong.problems


@pytest.mark.parametrize("saved,reopens", [(RIGHT, []), (WRONG, [NAME])])
def test_check_again_judges_a_match_whose_constant_only_the_loader_maps(tmp_path, saved, reopens):
    net, proj, fn = _game(tmp_path)
    reopened = []

    def evaluate(fn, proj, obj, diagnostics):
        result = _link(net, proj, fn, saved)
        return result.candidate, result.exact, result.problems

    rows = [fn | {"matched_source": "C"}]
    stub = SimpleNamespace(
        project_store=lambda pid: SimpleNamespace(all=lambda *a: rows), cfg=net.cfg, reader=net.reader,
        _rom=net._rom, _context=lambda pid, unit: {"header": ""}, _evaluate=evaluate,
        _compile=lambda *a: SimpleNamespace(ok=True, obj=b""),
        _reopen=lambda proj, names, why: reopened.extend(names) or names)
    constant_recheck.run(stub, proj, lambda line: None)
    assert reopened == reopens
