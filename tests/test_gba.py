"""Game Boy Advance: the cartridge header, and the demo ROM's blank logo and valid checksum.

The header is what tells a GBA cartridge from anything else: an ARM branch at 0, the fixed 0x96 at 0xB2 and the
complement checksum at 0xBD over the title, game code, maker code and version. The tests below use synthetic
headers of that shape (no game's bytes) and the demo, which is built from the CC0 Demo Quest code and zlib.
"""

from __future__ import annotations

import json
import re
import struct
import subprocess
import sys
import time
from io import BytesIO
from pathlib import Path

import pytest
from elftools.elf.elffile import ELFFile

from decompnet import consoles, toolchains
from decompnet.app import repair_asm
from decompnet.app.engine import RomNetwork
from decompnet.compiler import compile_source
from decompnet.consoles.gba import GBA, candidates, header
from decompnet.consoles.gba import split as gba_split
from decompnet.elfobj import _function_symbols
from decompnet.forks import csource
from decompnet.project import compiler_config
from decompnet.rom import RomError
from decompnet.rom.split import Segment, SplitResult

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "projects" / "demo-gba"
ROM = DEMO / "build" / "demoquest.gba"
ELF = DEMO / "build" / "demoq_gba.elf"
GAME = ROOT / "projects" / "demo-n64" / "original"
DEMO_SRC = ROOT / "projects" / "demo-rom" / "src"
ZLIB = ROOT / "projects" / "zlib-n64" / "original"
ZLIB_UNITS = ["adler32", "compress", "crc32", "deflate", "inflate", "infblock", "infcodes", "inffast", "inftrees",
              "infutil", "trees", "uncompr", "zutil"]
LOGO_BYTES = header.LOGO_END - header.LOGO_START
DEMO_MISSING = [tool for tool in ("agbcc", "arm-gnu") if toolchains.installed(tool) is None]
DEMO_MISSING += [] if ZLIB.exists() else ["zlib (projects/zlib-n64/prepare.py)"]
MILESTONE_MISSING = DEMO_MISSING + ([] if toolchains.installed("luvdis") else ["luvdis"])


def _entry_branch(target: int = header.BASE + 0xC0) -> bytes:
    """The ARM `b` at 0 that lands at `target`, as the header writes it."""
    offset = (target - (header.BASE + 8)) >> 2
    return struct.pack("<I", 0xEA000000 | (offset & 0xFFFFFF))


def _header(*, title: bytes = b"TEST GAME", code: bytes = b"ATGE", version: int = 3,
            entry: int = header.BASE + 0xC0, fixed: int = 0x96, valid_checksum: bool = True) -> bytes:
    """A real-shaped GBA header and some body after it, with a blank logo (never Nintendo's)."""
    data = bytearray(0x200)
    data[0:4] = _entry_branch(entry)
    data[header.TITLE_START:header.TITLE_END] = title.ljust(12, b"\0")[:12]
    data[header.CODE_START:header.CODE_END] = code
    data[header.MAKER_START:header.MAKER_END] = b"00"
    data[header.FIXED_START] = fixed
    data[header.VERSION] = version
    data[header.CHECKSUM] = header.checksum(data) if valid_checksum else 0
    return bytes(data)


def test_a_gba_rom_is_told_by_its_header_and_nothing_else_is(tmp_path):
    rom = tmp_path / "game.gba"
    rom.write_bytes(_header() + bytes(0x100))
    assert consoles.identify(rom) is GBA
    picked = GBA.read_game(rom)
    assert picked.platform == "gba" and picked.filename == "rom.gba" and not picked.big_endian
    info = picked.info
    assert (info["title"], info["game_code"], info["region"], info["version"]) == \
        ("TEST GAME", "ATGE", "North America", 3)
    assert info["entrypoint"] == header.BASE and info["startup"] == header.BASE + 0xC0
    assert info["size"] == 0x300 and info["compiler_guess"] == "AGBCC" and info["gp"] == 0


def test_a_header_that_does_not_check_out_is_not_a_gba_rom():
    good = _header()
    assert GBA.sniff(good, b"game.gba")
    broken = bytearray(good)
    broken[header.CHECKSUM] ^= 1  # the complement checksum no longer agrees
    assert not GBA.sniff(bytes(broken), b"game.gba")
    broken = bytearray(good)
    broken[header.FIXED_START] = 0  # the fixed 0x96 the boot check wants
    assert not GBA.sniff(bytes(broken), b"game.gba")
    broken = bytearray(good)
    broken[0:4] = struct.pack("<I", 0xEB00002E)  # a `bl`, not the unconditional `b` at 0
    assert not GBA.sniff(bytes(broken), b"game.gba")
    assert not GBA.sniff(good[:header.HEADER_BYTES - 1], b"game.gba")  # too short to hold the header
    assert not GBA.sniff(bytes(0x200), b"game.gba")  # not a cartridge at all
    with pytest.raises(RomError, match="Game Boy Advance"):
        GBA.read_game(bytes(0x200))


def test_the_checksum_follows_the_title_and_version():
    one = _header(title=b"FIRST GAME", code=b"ATGE", version=0)
    two = _header(title=b"SECOND GAME", code=b"ATGE", version=1)
    assert one[header.CHECKSUM] != two[header.CHECKSUM]
    assert all(GBA.sniff(value, b"game.gba") for value in (one, two))
    # a title changed without its checksum is refused
    changed = bytearray(one)
    changed[header.TITLE_START] ^= 0x20
    assert not GBA.sniff(bytes(changed), b"game.gba")


def test_gba_candidates_ignore_prologue_shaped_data_far_from_the_code():
    """#187, #188: a cartridge's graphics and sound are mostly bytes that decode as returns and prologues. Only
    starts in the region the first round's code reaches (or points into) may be functions; far data stays data."""
    rom = bytearray(0x10000)
    rom[0xC0:0xC4] = bytes.fromhex("00b500bd")  # the known function: push {lr}; pop {pc}
    rom[0xFE:0x100] = b"\0\0"  # padding, so the prologue after it starts a function
    rom[0x100:0x104] = bytes.fromhex("10b500bd")  # push {r4, lr}; pop {pc}
    rom[0x140:0x144] = bytes.fromhex("00bd7047")  # a return, then a leaf `bx lr`
    for off in range(0x4000, 0x8000, 0x20):  # prologue-shaped data far from any known code
        rom[off - 2:off] = b"\0\0"
        rom[off:off + 4] = bytes.fromhex("10b500bd")
    found = candidates.candidates(bytes(rom), [header.BASE + 0xC0])
    assert header.BASE + 0x100 in found
    assert header.BASE + 0x142 in found
    assert not any(address >= header.BASE + 0x4000 for address in found), \
        [hex(address) for address in found if address >= header.BASE + 0x4000]


def test_gba_candidates_keep_leaf_callbacks_in_a_table_known_code_loads():
    """A callback table's address is even, so the literal load alone doesn't look like a code pointer. Its entries
    are the pointers: a distant `movs r0, #1; bx lr` callback must stay a candidate even without a prologue."""
    rom = bytearray(0x5000)
    # Known function: ldr r0, [pc, #4]; ldr r0, [r0]; bx lr; nop, then the table's address as its literal.
    rom[0xC0:0xC8] = bytes.fromhex("014800687047c046")
    rom[0xC8:0xCC] = (header.BASE + 0x1000).to_bytes(4, "little")
    rom[0x1000:0x1004] = (header.BASE + 0x4001).to_bytes(4, "little")
    rom[0x4000:0x4004] = bytes.fromhex("01207047")  # movs r0, #1; bx lr (a leaf callback)
    found = candidates.candidates(bytes(rom), [header.BASE + 0xC0])
    assert header.BASE + 0x4000 in found


def test_gba_split_leaves_out_a_start_in_another_functions_literal_pool(tmp_path, monkeypatch):
    """#297: luvdis named a literal-pool word (here the halfword after the word) as a function. bodies() steps over
    literal words, so the start had no code, and split() stored a size-0 function that could not be saved or claimed."""
    rom = bytearray(0x400)
    rom[0xC0:0xC4] = bytes.fromhex("0f487047")  # ldr r0, [pc, #60] (the word at 0x100); bx lr
    rom[0x100:0x104] = (0x12345678).to_bytes(4, "little")
    rom[0x104:0x108] = bytes.fromhex("00b500bd")  # push {lr}; pop {pc}
    game = tmp_path / "game.gba"
    game.write_bytes(rom)
    monkeypatch.setattr(gba_split, "find_functions", lambda *args, **kwargs: (
        "asm", [header.BASE + 0xC0, header.BASE + 0x102, header.BASE + 0x104]))
    found = gba_split.split(game, tmp_path, log=lambda *_: None)
    assert all(function.size > 0 for function in found), [(function.name, function.size) for function in found]
    assert header.BASE + 0x102 not in {function.vram for function in found}


def test_the_import_never_stores_a_function_with_no_bytes(tmp_path, monkeypatch):
    """#297: whatever a console's splitter hands back, a start with no bytes has no target to judge. It is left out
    before its symbol or row is written, so no console or later save has to carry it."""
    rom = bytearray(_header())
    rom[0xC0:0xC4] = bytes.fromhex("00b500bd")
    rom[0x100:0x104] = bytes.fromhex("10b500bd")
    game = tmp_path / "game.gba"
    game.write_bytes(rom)
    real = gba_split.GbaFunction("real", header.BASE + 0xC0, 0xC0, bytes(rom[0xC0:0xC4]),
                                 "\tthumb_func_start real\n", 2, True, [], False, "rom")
    empty = gba_split.GbaFunction("empty", header.BASE + 0x100, 0x100, b"", "", 1, True, [], False, "rom")
    result = SplitResult([empty, real], [], [Segment("rom", 0, len(rom), header.BASE)], {},
                         tmp_path / "functions.cfg", "", "", "gba", 0, "")
    monkeypatch.setattr(GBA, "split_game", lambda *args, **kwargs: result)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    said: list[str] = []
    slug = net.import_rom(game, confirmed=True, log=said.append)
    rows = net.store.all("SELECT name, size FROM functions WHERE project_id=?", net._project(slug)["id"])
    assert [(row["name"], row["size"]) for row in rows] == [("real", 4)]
    assert any("empty" in line and "no bytes" in line for line in said), said


def test_the_gba_tools_are_pinned_free_builds():
    agbcc, luvdis = toolchains.get("agbcc"), toolchains.get("luvdis")
    assert agbcc.license == "GPL-2.0" and not agbcc.proprietary and agbcc.requires == ["arm-gnu"]
    assert all(part["sha256"] for part in agbcc.parts)
    assert luvdis.license == "MIT" and luvdis.commit and not luvdis.proprietary


@pytest.mark.parametrize("reason", [
    "luvdis (the GBA disassembler) ran out of memory on this ROM and was stopped",
    "luvdis (the GBA disassembler) didn't finish within 5 minutes on this ROM and was stopped",
])
def test_gba_round_2_keeps_the_first_round_when_luvdis_stops(tmp_path, monkeypatch, reason):
    """#187, #188: a later round that runs out of memory or time isn't the import's end: the functions the first
    round found are kept, and the log says what happened and what to do next."""
    rom = tmp_path / "game.gba"
    rom.write_bytes(bytes(0x400))

    def luvdis(rom_path, workdir, cfg_in, **kwargs):
        if cfg_in is None:
            return "the first round\n", [header.BASE + 0xC0]
        raise RomError(reason)

    monkeypatch.setattr(gba_split, "_luvdis", luvdis)
    monkeypatch.setattr(gba_split.candidates, "candidates",
                        lambda rom_bytes, known: [header.BASE + 0xC0, header.BASE + 0x100])
    said: list[str] = []
    asm, found = gba_split.find_functions(rom, tmp_path, log=said.append)
    assert (asm, found) == ("the first round\n", [header.BASE + 0xC0])
    logged = "\n".join(said)
    assert reason in logged
    assert "keeping the 1 functions found so far" in logged
    assert "Please report" not in logged


def test_gba_round_2_timeout_follows_the_first_pass(tmp_path, monkeypatch):
    """#188: on a ROM where the first pass takes most of five minutes, every later pass needs at least that long:
    the round-2 limit follows round 1's time instead of a fixed BATCH_SECONDS."""
    rom = tmp_path / "game.gba"
    rom.write_bytes(bytes(0x400))
    monkeypatch.setattr(gba_split, "BATCH_SECONDS", 0.2)
    timeouts: list[float] = []

    def luvdis(rom_path, workdir, cfg_in, **kwargs):
        if cfg_in is None:
            time.sleep(0.3)
            return "the first round\n", [header.BASE + 0xC0]
        timeouts.append(kwargs["timeout"])
        raise RomError("stop the test here")

    monkeypatch.setattr(gba_split, "_luvdis", luvdis)
    monkeypatch.setattr(gba_split.candidates, "candidates",
                        lambda rom_bytes, known: [header.BASE + 0xC0, header.BASE + 0x100])
    gba_split.find_functions(rom, tmp_path, log=lambda *_: None)
    assert timeouts and timeouts[0] >= 0.6 and timeouts[0] > gba_split.BATCH_SECONDS


def test_gba_round_2_tries_later_batches_after_an_empty_one(tmp_path, monkeypatch):
    """#188: one batch of data must not end the search when another batch is untried; a later one may hold code."""
    rom = tmp_path / "game.gba"
    rom.write_bytes(bytes(0x400))
    monkeypatch.setattr(gba_split, "BATCH_CANDIDATES", 2)
    calls: list[str] = []

    def luvdis(rom_path, workdir, cfg_in, **kwargs):
        if cfg_in is None:
            return "the first round\n", [header.BASE + 0xC0]
        calls.append(cfg_in.read_text(encoding="utf-8"))
        if len(calls) == 1:
            return "the first round\n", [header.BASE + 0xC0]  # this batch was data
        return "a later round\n", [header.BASE + 0xC0, header.BASE + 0x100]

    monkeypatch.setattr(gba_split, "_luvdis", luvdis)
    monkeypatch.setattr(gba_split.candidates, "candidates", lambda rom_bytes, known: [
        header.BASE + 0xC0, header.BASE + 0x100, header.BASE + 0x102,
        header.BASE + 0x104, header.BASE + 0x106,
    ])
    asm, found = gba_split.find_functions(rom, tmp_path, log=lambda *_: None)
    assert len(calls) == 2
    assert (asm, found) == ("a later round\n", [header.BASE + 0xC0, header.BASE + 0x100])


@pytest.mark.skipif(MILESTONE_MISSING, reason="needs " + ", ".join(MILESTONE_MISSING))
def test_a_big_rom_keeps_round_two_bounded_and_keeps_round_one_functions(tmp_path, monkeypatch):
    """#188: 16 MiB of padding that decodes as a prologue every 0x400 bytes must not become 16 MiB of candidates.
    The first round's functions stay, and the second round finishes instead of spending an hour on data."""
    _build_demo()
    demo = ROM.read_bytes()
    size = 16 << 20
    data = bytearray(size)
    data[:len(demo)] = demo
    for off in range(len(demo) + 0x1000, size - 4, 0x400):
        data[off - 2:off] = b"\0\0"  # padding, then a real-looking prologue and return
        data[off:off + 4] = bytes.fromhex("10b500bd")
    big = tmp_path / "big.gba"
    big.write_bytes(data)

    first_asm, first = gba_split._luvdis(big, tmp_path, None)
    extra = candidates.candidates(bytes(data), first)
    assert len(extra) < 500, f"{len(extra)} candidates for data that isn't code"

    real = gba_split._luvdis

    def cached(rom_path, workdir, cfg_in, **kwargs):
        return (first_asm, first) if cfg_in is None else real(rom_path, workdir, cfg_in, **kwargs)

    monkeypatch.setattr(gba_split, "_luvdis", cached)
    said: list[str] = []
    asm, found = gba_split.find_functions(big, tmp_path, log=said.append)
    assert set(first) <= set(found) and len(found) >= len(first)
    assert any(line.startswith("round 2:") for line in said), said


@pytest.mark.skipif(toolchains.installed("luvdis") is None, reason="needs luvdis")
def test_gba_luvdis_survives_data_that_decodes_as_stack_adjustments(tmp_path):
    """#187: `add sp, #508` halves of graphics data doubled luvdis's emulated stack each time until MemoryError.
    A bounded stack makes the run finish quickly, and the memory cap keeps a regression from filling the machine."""
    rom = bytearray(0x1000)
    rom[0xC0:0xC0 + 2 * 80] = bytes.fromhex("7fb0") * 80  # add sp, #508
    rom[0xC0 + 2 * 80:0xC0 + 2 * 80 + 2] = bytes.fromhex("00bd")  # pop {pc}
    game = tmp_path / "stack.gba"
    game.write_bytes(rom)
    functions = tmp_path / "provided.cfg"
    functions.write_text("thumb_func 0x080000C0\n", encoding="utf-8")
    asm, found = gba_split._luvdis(game, tmp_path, functions, timeout=60, memory=512 << 20)
    assert header.BASE + 0xC0 in found and asm


def test_gba_luvdis_memory_errors_and_timeouts_become_a_sentence(tmp_path, monkeypatch):
    """#187: a MemoryError in luvdis's traceback and a run stopped for time say what happened, instead of handing
    the traceback to the user."""
    monkeypatch.setattr(gba_split.toolchains, "ensure", lambda *args, **kwargs: tmp_path)
    monkeypatch.setattr(gba_split.toolchains, "venv_bin", lambda venv, name: tmp_path / name)
    monkeypatch.setattr(gba_split.subprocess, "run", lambda *args, **kwargs: subprocess.CompletedProcess(
        args[0], 1, "", "Traceback ...\nMemoryError"))
    with pytest.raises(RomError, match="ran out of memory"):
        gba_split._luvdis(tmp_path / "game.gba", tmp_path, None)

    def stopped(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1)

    monkeypatch.setattr(gba_split.subprocess, "run", stopped)
    with pytest.raises(RomError, match="didn't finish within 5 minutes"):
        gba_split._luvdis(tmp_path / "game.gba", tmp_path, None, timeout=300)


@pytest.mark.skipif(DEMO_MISSING, reason="needs agbcc, the Arm GNU toolchain"
                                        + ("" if ZLIB.exists() else " and zlib (projects/zlib-n64/prepare.py)"))
def test_the_demo_rom_has_a_blank_logo_and_a_valid_header():
    """The demo is the only game in this repository: its logo is zeros (Nintendo's never is), and its header's
    checksum is the one its title and version give."""
    if not ROM.exists():
        subprocess.run([sys.executable, str(DEMO / "build.py")], check=True, capture_output=True, text=True,
                       timeout=900)
    rom = ROM.read_bytes()
    assert len(rom) >= header.HEADER_BYTES
    assert rom[header.LOGO_START:header.LOGO_END] == bytes(LOGO_BYTES)
    assert rom[header.CHECKSUM] == header.checksum(rom)
    assert GBA.sniff(rom, ROM) and consoles.identify(ROM) is GBA
    assert header.branch_target(rom) == header.BASE + 0xC0
    info = GBA.read_game(ROM).info
    assert (info["title"], info["game_code"]) == ("DEMOQUEST", "ADQE")
    assert (DEMO / "build" / "demo.json").exists()


# ---------------------------------------------------------------------------------------------- the demo through the engine

def _build_demo() -> None:
    if not ROM.exists() or not ELF.exists():
        subprocess.run([sys.executable, str(DEMO / "build.py")], check=True, capture_output=True, text=True,
                       timeout=900)


def _demo_functions() -> dict[str, int]:
    """The demo's real functions, from the symbols its build kept beside the stripped ROM."""
    with open(ELF, "rb") as f:
        return {s.name: s["st_value"] & ~1 for s in ELFFile(f).get_section_by_name(".symtab").iter_symbols()
                if s["st_info"]["type"] == "STT_FUNC" and s["st_value"]}


def _body(text: str, name: str, named: list[str]) -> str | None:
    """One function's definition only: csource can run past a K&R definition into the next function."""
    body = csource.get(text, name)
    if body is None:
        return None
    for other in named:
        if other == name:
            continue
        span = csource.find(body, other)
        if span is not None and span[0] > 0:
            body = body[:span[0]]
    return body


def _demo_symbols() -> dict[str, int]:
    return json.loads((DEMO / "build" / "demo.json").read_text())["symbols"]


def _no_preprocessor(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not re.match(r"\s*#\s*(?:include|pragma)\b", line))


def _game_context() -> str:
    """Game Quest's types and prototypes, without the typedefs the project's header already has."""
    text = _no_preprocessor((GAME / "game.h").read_text())
    return "\n".join(line for line in text.splitlines()
                     if not re.match(r"typedef (signed|unsigned) (char|short|int) (s8|u8|s16|u16|s32|u32);", line)
                     and not re.match(r"typedef float f32;", line) and not line.strip().startswith("#define NULL"))


def _name_demo(net, slug: str) -> None:
    """Give every function and datum of the demo its real name, as an agent works out names in a decomp."""
    proj = net.project_row(slug)
    real, symbols, table = _demo_functions(), _demo_symbols(), net.symbols(proj["id"])
    pairs = []
    for name, value in symbols.items():
        addr = value & ~1 if name in real else value
        if addr < 0x02000000 or not re.fullmatch(r"[A-Za-z_]\w*", name) or (name.startswith("__") and name not in real):
            continue
        current, offset = table.name_at(addr)
        if offset or current == name:
            continue
        row = net.store.one("SELECT 1 FROM functions WHERE project_id=? AND vram=?", proj["id"], addr)
        if name in real and row is None:
            continue  # the splitter didn't find it (B3's split/add can add it)
        pairs.append((current, name))
    if pairs:
        said = net.rename_symbols(net.local_agent("gba-names")[0], slug, pairs, "the demo's names")
        assert said.startswith("✅"), said


@pytest.fixture(scope="module")
def gba_project(tmp_path_factory):
    if MILESTONE_MISSING:
        pytest.skip("needs " + ", ".join(MILESTONE_MISSING))
    _build_demo()
    work = tmp_path_factory.mktemp("gba-project")
    net = RomNetwork(work / "app.db", work)
    slug = net.import_rom(ROM, confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("gba-import")
    said = net.edit_context(agent, slug, "", _game_context(), "the demo's types")
    assert said.startswith("✅"), said
    _name_demo(net, slug)
    return net, slug


def test_the_demo_imports_and_its_functions_are_found(gba_project):
    net, slug = gba_project
    proj = net.project_row(slug)
    real = _demo_functions()
    symbols = _demo_symbols()
    rows = {r["vram"]: r for r in net.store.all("SELECT name, vram, status, meta FROM functions WHERE project_id=? "
                                               "ORDER BY vram", proj["id"])}
    found = set(real.values()) & set(rows)
    assert net.overview(slug)["platform"] == "gba"
    assert net.overview(slug)["compiler"]["toolchain"] == "agbcc"
    assert len(real) >= 120 and len(rows) >= 110
    assert len(found) >= 110 and not (set(rows) - set(real.values()))
    for name in ("abs_s32", "game_tick", "entity_spawn", "player_take_damage", "count_alive_entities"):
        assert real[name] in rows, name
    assert all(json.loads(row["meta"] or "{}").get("thumb") is True for row in rows.values())
    assert all(name in symbols and (symbols[name] & ~1) == addr for name, addr in real.items())


def _game_function(net, slug: str, name: str) -> tuple[str, str]:
    """(the project's name of a demo function, its real C with that name)."""
    proj = net.project_row(slug)
    addr = _demo_functions()[name]
    row = net.store.one("SELECT name FROM functions WHERE project_id=? AND vram=?", proj["id"], addr)
    assert row is not None, f"{name} wasn't found by the splitter"
    body = _body((GAME / "game.c").read_text(), name, list(_demo_functions()))
    assert body is not None, name
    return row["name"], re.sub(rf"\b{re.escape(name)}\b", row["name"], body)


def test_a_few_demo_functions_match_and_wrong_c_does_not(gba_project):
    net, slug = gba_project
    agent, _ = net.local_agent("gba-attempts")
    name, source = _game_function(net, slug, "abs_s32")
    wrong = source.replace("return v < 0 ? -v : v;", "return v < 0 ? -v : v + 1;")
    assert wrong != source
    result = net.attempt(agent, name, wrong, slug)
    assert not result["matched"] and result["score"] not in (None, 0), result["text"]
    net.release(agent, name, "", slug)
    for function in ("abs_s32", "game_tick", "entity_spawn", "player_take_damage"):
        name, source = _game_function(net, slug, function)
        result = net.attempt(agent, name, source, slug)
        assert result["matched"] and result["score"] == 0, (function, result["text"])


def _bodies(names: list[str]) -> dict[str, tuple[Path, str]]:
    """Each function's C and the file it lives in, from the demo's own sources."""
    paths = [GAME / "game.c", DEMO_SRC / "main.c", DEMO_SRC / "libc.c", DEMO / "gbart.c"]
    paths += [ZLIB / f"{unit}.c" for unit in ZLIB_UNITS]
    found: dict[str, tuple[Path, str]] = {}
    for path in paths:
        text = _no_preprocessor(path.read_text())
        for name in names:
            if name not in found and (body := _body(text, name, names)):
                found[name] = (path, body)
    return found


def test_the_repair_lanes_read_the_demos_thunk_calls_by_name(gba_project):
    net, slug = gba_project
    proj = net.project_row(slug)
    row = net.store.one("SELECT * FROM functions WHERE project_id=? AND name='inflateEnd'", proj["id"])
    stored = row["asm"]
    thunks = repair_asm.renames(net, proj, stored)
    (old, new), = thunks.items()
    assert old.startswith("sub_") and new == "_call_via_r2"
    read = repair_asm.current(net, proj, stored, "int inflateEnd(void *z) { return 0; }")
    assert f"bl {new}" in read and old not in read
    # a draft saved before still calls the address name, and keeps it
    assert repair_asm.current(net, proj, stored, f"void inflateEnd(void) {{ {old}(); }}") == stored
    assert net.store.one("SELECT asm FROM functions WHERE id=?", row["id"])["asm"] == stored


def test_splits_and_adds_fix_the_merged_and_missed_demo_functions(gba_project):
    """The same split/add/boundary calls agents and the GUI use, on the functions luvdis got wrong."""
    net, slug = gba_project
    proj = net.project_row(slug)
    agent, _ = net.local_agent("gba-editor")
    # exit's row runs on into clamp_s32: cut the real clamp_s32 out as a function of its own.
    said = net.split_function(agent, slug, "exit", "0x80004E0", "clamp_s32")
    assert said.startswith("✅ split:"), said
    # The rest are functions luvdis never started; add each after its neighbour (or before the first row).
    # An address outside any function is added against any open function; _call_via_r1 is asm (never matched).
    anchor = "_call_via_r1"
    for name, addr in (("_call_via_r0", 0x800013C), ("zError", 0x80054A8), ("rng_next", 0x800052C),
                       ("lerp", 0x800068C), ("deflate_stored", 0x8001504), ("inflate_blocks", 0x80022F4)):
        said = net.split_function(agent, slug, anchor, f"0x{addr:08X}", name)
        assert said.startswith("✅ new function"), (name, said)
    # A boundary report is the agents' other editor: its 2-byte check must accept this Tail and the user can dismiss it.
    said = net.request_boundary(agent, slug, "deflateInit2_", "0x8000B9E", "the literal pool after the function")
    assert said.startswith("Reported:"), said
    items = net.cfg(net.project_row(slug)).get("boundaries", [])
    rid = max(r["id"] for r in items if r["status"] == "open" and r["function"] == "deflateInit2_")
    net.resolve_boundary(slug, rid, False)
    assert net.store.one("SELECT 1 FROM functions WHERE project_id=? AND name='clamp_s32'", proj["id"])
    assert net.store.one("SELECT 1 FROM functions WHERE project_id=? AND name='zError'", proj["id"])


def test_all_demo_functions_with_their_own_c(gba_project):
    """The real measure: every function the splitter found and the demo has C for is submitted as its own C.

    It is not expected to be every function yet: the splitter merges a few functions into their neighbour (B3's
    split/add), and a few zlib functions need declarations this first header doesn't have. The counts are printed so
    a change that loses matches is visible."""
    net, slug = gba_project
    proj = net.project_row(slug)
    agent, _ = net.local_agent("gba-all")
    real = _demo_functions()
    rows = {r["vram"]: r for r in net.store.all("SELECT name, vram, status FROM functions WHERE project_id=?",
                                                proj["id"])}
    bodies = _bodies(list(real))
    main_prefix = """
typedef unsigned long uLong;
int compress(unsigned char *dest, uLong *destLen, const unsigned char *source, uLong sourceLen);
int uncompress(unsigned char *dest, uLong *destLen, const unsigned char *source, uLong sourceLen);
uLong crc32(uLong crc, const unsigned char *buf, unsigned int len);
uLong adler32(uLong adler, const unsigned char *buf, unsigned int len);
const char *zlibVersion(void);
extern const char save_magic[];
extern unsigned char save_buffer[512];
extern unsigned char packed_buffer[640];
extern volatile u32 debug_crc;
extern volatile s32 debug_status;
void save_game(void);
s32 load_game(void);
"""
    libc_prefix = """
typedef unsigned int size_t;
extern char heap[];
extern size_t heap_used;
extern int errno;
void *malloc(size_t n); void *memset(void *dst, int c, size_t n);
void *calloc(size_t count, size_t size); void free(void *p);
void *memcpy(void *dst, const void *src, size_t n); int memcmp(const void *a, const void *b, size_t n);
size_t strlen(const char *s); char *strcpy(char *dst, const char *src); void exit(int code);
"""
    gbart_prefix = """
typedef union { float f; int i; } bits;
unsigned int udivmod(unsigned int n, unsigned int d, unsigned int *rem);
"""
    prefixes = {DEMO_SRC / "main.c": main_prefix, DEMO_SRC / "libc.c": libc_prefix, DEMO / "gbart.c": gbart_prefix}
    matched, failed, found = [], [], 0
    for name, addr in sorted(real.items(), key=lambda kv: kv[1]):
        row = net.store.one("SELECT name, vram, status FROM functions WHERE project_id=? AND vram=?", proj["id"], addr)
        if row is None:
            failed.append((name, "not found by the splitter"))
            continue
        found += 1
        if name not in bodies:
            failed.append((name, "no C source (hand-written assembly helper)"))
            continue
        source_path, body = bodies[name]
        if source_path in prefixes:
            source = prefixes[source_path] + "\n" + body
        elif source_path.parent == ZLIB:
            header = _no_preprocessor((ROOT / "projects" / "zlib-n64" / "units" / f"{source_path.stem}.h").read_text())
            source = header + "\n" + body
        else:
            source = body
        source = re.sub(rf"\b{re.escape(name)}\b", row["name"], source)
        if row["status"] == "matched":
            matched.append(name)
            continue
        try:
            result = net.attempt(agent, row["name"], source, slug)
        except Exception as error:  # noqa: BLE001  a measurement: record why, keep going
            failed.append((name, f"attempt failed: {error}"))
            try:
                net.release(agent, row["name"], "", slug)
            except Exception:  # noqa: BLE001  (a rejection before a claim)
                pass
            continue
        if result.get("matched"):
            matched.append(name)
        else:
            failed.append((name, " | ".join((result.get("text") or "").splitlines()[:2])[:300]))
            try:
                net.release(agent, row["name"], "", slug)
            except Exception:  # noqa: BLE001  (the attempt already released it)
                pass
    not_found = sum(1 for _, why in failed if why == "not found by the splitter")
    no_source = sum(1 for _, why in failed if why.startswith("no C source"))
    found_failed = len(failed) - not_found - no_source
    print(f"\nGBA demo: {len(real)} real functions, {len(rows)} found by the splitter, {not_found} not found, "
          f"{no_source} hand-written (no C), {found - no_source} with C submitted: {len(matched)} matched, "
          f"{found_failed} not")
    for name, why in failed:
        print(f"  {name}: {why}")
    assert len(matched) >= 90
    assert len(matched) + found_failed + no_source + not_found == len(real)


@pytest.mark.skipif(toolchains.installed("agbcc") is None or toolchains.installed("arm-gnu") is None,
                    reason="needs agbcc (agbcc_arm) and the Arm GNU toolchain")
def test_the_arm_judge_matches_arm_code_too(tmp_path):
    """The demo's C is Thumb, but the judge handles ARM code: compile a small function with agbcc_arm, assemble it
    with the pinned Arm GNU as, and link it against its own bytes."""
    from decompnet.arch import arm
    from decompnet.rom.symbols import SymbolTable

    agbcc, armgnu = toolchains.require("agbcc"), toolchains.require("arm-gnu") / "bin"
    (tmp_path / "arm.c").write_text("int add(int a, int b) { return a + b; }\n", encoding="utf-8")
    runs = [
        [str(armgnu / "arm-none-eabi-cpp"), "-nostdinc", "-undef", "-I", str(agbcc / "include"), "arm.c", "-o", "arm.i"],
        [str(agbcc / "bin" / "agbcc_arm"), "-O2", "arm.i", "-o", "arm.s"],
        [str(armgnu / "arm-none-eabi-as"), "-mcpu=arm7tdmi", "-o", "arm.o", "arm.s"],
    ]
    for argv in runs:
        result = subprocess.run(argv, cwd=tmp_path, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr
    with open(tmp_path / "arm.o", "rb") as f:
        elf = ELFFile(f)
        code = elf.get_section_by_name(".text").data()
    target = arm.ArmTarget("add", header.BASE, code, thumb=False)
    result = arm.link((tmp_path / "arm.o").read_bytes(), "add", target, SymbolTable(), lambda *_: None)
    assert result.exact, result.problems


def test_the_export_rebuilds_the_demo(gba_project):
    """The export is the judge here: matched C and luvdis assembly must rebuild the demo byte for byte."""
    net, slug = gba_project
    result = net.export_rom(slug, log=lambda *_: None)
    print(f"export: identical={result['identical']} matched={result['matched']} functions={result['functions']}")
    assert result["identical"], result.get("log")
    assert result["matched"] >= 70
    assert not any("no longer matches" in why for _, why in result.get("fallback", []))


@pytest.mark.skipif(MILESTONE_MISSING, reason="needs " + ", ".join(MILESTONE_MISSING))
def test_the_compiler_comparison_finds_and_applies_the_demos_flags(tmp_path):
    """Right C under the wrong project flags: the comparison finds the flags that match and applies them, and every
    variant it tries is one agbcc builds with."""
    _build_demo()
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(ROM, confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("gba-flags")
    said = net.edit_context(agent, slug, "", _game_context(), "the demo's types")
    assert said.startswith("✅"), said
    _name_demo(net, slug)
    net._update_cfg(slug, lambda c: c["compiler"].__setitem__("flags", ["-mthumb-interwork", "-O1"]))
    for function in ("entity_spawn", "player_take_damage", "count_alive_entities", "game_tick"):
        name, source = _game_function(net, slug, function)
        matched = net.attempt(agent, name, source, slug)["matched"]
        net.release(agent, name, "", slug)
        if not matched:
            break
    assert not matched, "every sample matches at -O1 too"
    assert "MATCHES with" in net.search_flags(agent, slug, name, source=source)
    result = net.run_compiler_comparison(slug, log=lambda *_: None, function=name, apply_matches=True)
    ranked = result["comparison"]["ranked"]
    assert result["applied_count"] == 1, result
    assert all(r["percent"] is not None for r in ranked), [r for r in ranked if r["percent"] is None]
    assert net._function(name, slug)["status"] == "matched"


def test_the_permuter_uses_the_gcc_weights_for_agbcc():
    from decompnet.app.permute import weight_family

    for toolchain in ("agbcc", "old_agbcc"):
        assert weight_family({"compiler": {"toolchain": toolchain}}, None, False) == "gcc"


def _gba_build(tmp_path, build: dict):
    """The exported tree's build.py, loaded from a folder holding `build` as its build.json."""
    import importlib.util
    import shutil

    from decompnet.consoles.gba import export as gba_export

    (tmp_path / "build.json").write_text(json.dumps(build))
    shutil.copyfile(Path(gba_export.__file__).with_name("export_build.py"), tmp_path / "build.py")
    spec = importlib.util.spec_from_file_location("gba_build_under_test", tmp_path / "build.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif(toolchains.installed("arm-gnu") is None, reason="needs arm-gnu")
def test_the_export_links_code_that_reaches_into_other_pieces(tmp_path):
    """Hand-written code loads a literal pool that lies past the next function's start (or in a "function" the split
    saw inside the pool): its piece didn't assemble ("invalid offset, value too big"). Behind that, a `bl` to another
    piece's label got a veneer, and names only the C used (a call under another name, a D_ pointer to Thumb code)
    were undefined or lost the Thumb bit."""
    original = """.syntax unified
.thumb
    ldr r0, pool
    bl inner
    bx lr
    .align 2, 0
    movs r0, #0
    bx lr
pool: .4byte 0x03000A24
inner: bx lr
    .align 2, 0
    push {lr}
    bl callee
    ldr r0, ref
    pop {pc}
    .align 2, 0
ref: .4byte 0x08000025
    bx lr
    .align 2, 0
    bx lr
    .align 2, 0
callee = . - 4
"""
    pieces = {
        "sub_08000000": "sub_08000000:\n    ldr r0, sub_0800000C @ =0x03000A24\n    bl _08000010\n    bx lr\n    .align 2, 0\n",
        "sub_08000008": "    .global sub_08000008\nsub_08000008:\n    movs r0, #0\n    bx lr\nsub_0800000C:\n"
                        "    .4byte 0x03000A24\n_08000010:\n    bx lr\n    .align 2, 0\n",
        "sub_08000024": "    bx lr\n    .align 2, 0\n",
        "_call_via_r1": "    bx lr\n    .align 2, 0\n",
    }
    c_object = """.syntax unified
.thumb
    .global sub_08000014
    .thumb_func
sub_08000014:
    push {lr}
    bl sub_08000028
    ldr r0, ref
    pop {pc}
    .align 2, 0
ref: .4byte D_08000024
"""
    addrs = {"sub_08000000": 0, "sub_08000008": 8, "sub_08000014": 0x14, "sub_08000024": 0x24, "_call_via_r1": 0x28}
    module = _gba_build(tmp_path, {"image": "baserom.gba", "output": "build/game.gba", "base": header.BASE,
                                   "symbols": {}, "functions": [
                                       {"name": n, "addr": header.BASE + a, "size": 4, "thumb": True}
                                       for n, a in addrs.items()]})
    (tmp_path / "asm").mkdir()
    (tmp_path / "build").mkdir()
    assemble = lambda src, obj: module.run([module.arm("as"), *module.AS_FLAGS, "-o", obj, src])
    (tmp_path / "build" / "original.s").write_text(original)
    assemble("build/original.s", "build/original.o")
    module.run([module.arm("ld"), "-Ttext", hex(header.BASE), "-e", hex(header.BASE), "-o", "build/original.elf",
                "build/original.o"])
    module.run([module.arm("objcopy"), "-O", "binary", "build/original.elf", "baserom.gba"])
    listed = []
    for name, body in pieces.items():
        src, at = f"asm/{name}.s", header.BASE + addrs[name]
        body = module.far_pool_loads(body, at, {n: header.BASE + a for n, a in addrs.items()})
        (tmp_path / src).write_text(".syntax unified\n.text\n.thumb\n" + body)
        assemble(src, f"asm/{name}.o")
        listed.append({"addr": at, "src": src, "name": name, "obj": f"asm/{name}.o"})
    (tmp_path / "asm" / "pieces.json").write_text(json.dumps(listed))
    (tmp_path / "build" / "c.s").write_text(c_object)
    assemble("build/c.s", "build/c.o")
    module.setup = lambda: None
    module.build_objects = lambda: (listed, {"sub_08000014": "build/c.o"})
    assert module.build()


def test_the_export_builds_each_function_with_its_own_compiler(tmp_path):
    """The GBA export compiled every function with the game's compiler; one matched with another compiler (its
    address range's, or its own verified profile) didn't rebuild."""
    from decompnet.consoles.gba import export as gba_export

    game = {"toolchain": "agbcc", "flags": ["-O2"]}
    build = {"compiler": game, "compiler_ranges": [{"start": 0x08000400, "end": 0x08000500, "toolchain": "agbcc",
                                                    "flags": ["-O1"]}],
             "function_compilers": {"own": {"function": "own", "vram": 0x08000600, "toolchain": "agbcc", "flags": ["-O0"]}},
             "functions": []}
    module = _gba_build(tmp_path, build)
    module.compiler_config = lambda root, cfg: cfg["compiler"]
    flags = lambda name, addr: module.own_config({"name": name, "addr": addr}, {})["flags"]
    assert flags("plain", 0x08000100) == ["-O2"]
    assert flags("ranged", 0x08000410) == ["-O1"]
    assert flags("own", 0x08000600) == ["-O0"]
    # and the export writes what the build needs to know that
    source = Path(gba_export.__file__).read_text()
    assert '"compiler_ranges"' in source and '"function_compilers"' in source


def test_agbcc_has_a_mac_build_from_the_same_source_agents_read():
    """pret releases agbcc for Linux only, so a GBA project on a Mac said "agbcc has no build for this computer
    yet": the Mac builds the pinned source instead."""
    tc = toolchains.get("agbcc")
    (mac,), (source,) = tc.parts_for("macos-arm64"), toolchains.get("agbcc-source").parts
    assert mac["build"] == "agbcc"
    assert (mac["url"], mac["sha256"]) == (source["url"], source["sha256"])
    assert toolchains.get(tc.requires[0]).parts_for("macos-arm64")


@pytest.mark.skipif(sys.platform == "win32", reason="the fake compiler is a shell script")
def test_a_mac_agbcc_build_that_crashes_on_a_bad_source_is_not_installed(tmp_path):
    fake = tmp_path / "agbcc"
    fake.write_text('#!/bin/sh\ncase "$2" in *good.i) echo "f:" > "$4";; *) kill -SEGV $$;; esac\n')
    fake.chmod(0o755)
    with pytest.raises(toolchains.ToolchainError, match="compile errors"):
        toolchains._check_agbcc(fake, tmp_path)


@pytest.mark.skipif(bool(MILESTONE_MISSING), reason="needs " + ", ".join(MILESTONE_MISSING))
def test_a_function_old_agbcc_built_gets_its_own_range_and_rebuilds(tmp_path):
    """Nintendo's sound and flash code, and some early games, were built with old_agbcc. The demo is all agbcc, so a
    copy of it gets one function's old_agbcc code in place of agbcc's: the map's survey finds it, a compiler range
    holds it, and the export builds each side with its own compiler."""
    _build_demo()
    (tmp_path / "scratch").mkdir()
    first = RomNetwork(tmp_path / "scratch" / "app.db", tmp_path / "scratch")
    slug = first.import_rom(ROM, confirmed=True, log=lambda *_: None)
    assert first.edit_context(first.local_agent("gba-old")[0], slug, "", _game_context(), "the demo's types").startswith("✅")
    _name_demo(first, slug)
    name, source = _game_function(first, slug, "checksum_save")
    proj = first.project_row(slug)
    row = first.store.one("SELECT * FROM functions WHERE project_id=? AND name=?", proj["id"], name)
    old = {**proj, "config": json.dumps({**first.cfg(proj), "compiler": {"toolchain": "old_agbcc",
                                                                         "flags": ["-mthumb-interwork", "-O2"]}})}
    built = first._compile(old, first._context(proj["id"], row["unit"])["header"], source, row)
    assert built.ok, built.log
    elf = ELFFile(BytesIO(built.obj))
    shndx, offset, size = _function_symbols(elf)[name]
    code = elf.get_section(shndx).data()[offset & ~1:(offset & ~1) + size]
    assert size == row["size"] and code != row["target"]  # position-independent, and the two compilers differ
    rom = bytearray(ROM.read_bytes())
    rom[row["vram"] - header.BASE:row["vram"] - header.BASE + size] = code
    patched = tmp_path / "old.gba"
    patched.write_bytes(rom)

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(patched, confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("gba-old")
    assert net.edit_context(agent, slug, "", _game_context(), "the demo's types").startswith("✅")
    _name_demo(net, slug)
    name, source = _game_function(net, slug, "checksum_save")
    assert not net.attempt(agent, name, source, slug)["matched"]
    net.release(agent, name, "", slug)
    assert net.try_compiler(agent, slug, name, "old_agbcc", source=source, structured=True)["exact"]
    assert "The game builds with agbcc" in net.compiler_map_text(slug)
    assert "score     0  -mthumb-interwork -O2" in net.search_flags(agent, slug, name, "old_agbcc", source)
    survey = net.survey_compilers(slug, all_installed=True, function=name)
    assert survey["confirmed"] == 1, survey
    net.set_compiler_ranges(slug, [[row["vram"], row["vram"] + size]], "old_agbcc")
    result = net.attempt(agent, name, source, slug)
    assert result["matched"], result["text"]
    assert [p["toolchain"] for p in net.compiler_answer(slug, display_only=True)["parts"]] == ["old_agbcc"]
    exported = net.export_rom(slug, log=lambda *_: None)
    assert exported["identical"] and exported["matched"] == 1, exported.get("log")


def test_old_agbcc_is_agbccs_older_build_from_the_same_install():
    old, new = toolchains.get("old_agbcc"), toolchains.get("agbcc")
    assert old.runtime_from == "agbcc" and old.parts == new.parts and old.supported == new.supported
    assert toolchains.path("old_agbcc") == toolchains.path("agbcc")
    assert "{tc}/bin/old_agbcc" in old.cmd[2] and "{tc}/bin/agbcc" not in old.cmd[2]
    assert [c.id for c in GBA.compilers] == ["agbcc", "old_agbcc", "agbcc_arm", "agbcp"]


def test_agbcc_arm_is_agbccs_arm_compiler_from_the_same_install():
    arm, thumb = toolchains.get("agbcc_arm"), toolchains.get("agbcc")
    assert arm.runtime_from == "agbcc" and arm.parts == thumb.parts and arm.supported == thumb.supported
    assert '"{tc}/bin/agbcc_arm" -quiet ' in arm.cmd[2] and "{tc}/bin/agbcc\"" not in arm.cmd[2]


def _arm_words(*words: int) -> bytes:
    return b"".join(w.to_bytes(4, "little") for w in words)


def test_arm_functions_are_found_by_their_prologue_and_read_to_their_return():
    """luvdis only reads Thumb, so ARM functions (what agbcc_arm builds) were never found."""
    frame = _arm_words(0xE1A0C00D, 0xE92DD800, 0xE59F0008,  # mov ip, sp; stmfd {fp,ip,lr,pc}; ldr r0, [pc, #8]
                       0xE24CB004, 0xE89B6800, 0xE12FFF1E, 0x03001234)  # sub; ldmea fp, {fp,sp,lr}; bx lr; pool
    plain = _arm_words(0xE92D4010, 0xE3A00001, 0xE8BD4010, 0xE12FFF1E)  # push {r4,lr}; mov; pop; bx lr
    rom = bytes(0x10) + frame + plain + bytes(0x20)
    found = gba_split.arm_functions(rom, [])
    assert found == [(0x10, 0x10 + len(frame)), (0x10 + len(frame), 0x10 + len(frame) + len(plain))]
    assert gba_split.arm_functions(rom, [(0, len(rom))]) == []  # inside a Thumb function: left alone
    # a function added by an agent: ARM when it reads as ARM, a leaf without a push included
    leaf = bytes(0x10) + _arm_words(0xE0800001, 0xE12FFF1E)  # add r0, r0, r1; bx lr
    added = gba_split.function_at(leaf, header.BASE + 0x10, header.BASE + len(leaf), "leaf")
    assert not added.thumb and added.code == leaf[0x10:] and "arm_func_start leaf" in added.asm
    # listed with labels and pool words, as m2c reads them
    listing = gba_split.arm_asm(frame, header.BASE + 0x10, "frame")
    assert "ldr r0, _08000028 @ =0x03001234" in listing and "_08000028: .4byte 0x03001234" in listing
    thumb = bytes(0x10) + bytes.fromhex("10b5012010bd0000")  # push {r4, lr}; movs r0, #1; pop {r4, pc}
    assert gba_split.function_at(thumb, header.BASE + 0x10, header.BASE + len(thumb), "t").thumb


def test_data_shaped_like_an_arm_push_is_no_function():
    """A GBA game's data held `push {..., pc}` with no frame, then `ldmdb` on a register: read as a function."""
    garbage = _arm_words(0xE92DE92C, 0xE92FE92E, 0xE911D0AF, 0xE91BE92A)
    rom = bytes(0x10) + garbage + bytes(0x20)
    assert gba_split.arm_functions(rom, []) == []
    assert gba_split.function_at(rom, header.BASE + 0x10, header.BASE + len(rom), "f") is None \
        or gba_split.function_at(rom, header.BASE + 0x10, header.BASE + len(rom), "f").thumb
    frame = _arm_words(0xE1A0C00D, 0xE92DD800, 0xE24CB004, 0xE89BA800)  # ... ldmea fp, {fp, sp, pc}: compiled
    assert gba_split.arm_functions(bytes(0x10) + frame, []) == [(0x10, 0x10 + len(frame))]


def test_hand_written_arm_is_assembly_not_an_open_function():
    # push {r4, lr}; ldr r0, [r5] (r5 is the caller's and never set); pop {r4, lr}; bx lr
    live_in = _arm_words(0xE92D4010, 0xE5950000, 0xE8BD4010, 0xE12FFF1E)
    assert "reads r5" in GBA.asm_reason(live_in)
    # push {r4-r11, lr}; ldm r0, {r1-r8}: more registers at once than a compiler's block copy
    blit = _arm_words(0xE92D4FF0, 0xE89001FE, 0xE8BD4FF0, 0xE12FFF1E)
    assert "8 registers" in GBA.asm_reason(blit)
    # push {r4, lr}; mov r4, r0; ldm r4, {r0-r3}: what agbcc_arm writes
    compiled = _arm_words(0xE92D4010, 0xE1A04000, 0xE894000F, 0xE8BD4010, 0xE12FFF1E)
    assert GBA.asm_reason(compiled) is None
    assert GBA.asm_reason(bytes.fromhex("10b5012010bd")) is None  # Thumb isn't read as ARM


def test_a_thumb_stub_before_an_arm_function_ends_at_its_mov_pc_lr():
    """One ran on into the ARM function after it, which then was never found."""
    arm = _arm_words(0xE92D4010, 0xE8BD4010, 0xE12FFF1E)  # push {r4, lr}; pop {r4, lr}; bx lr
    rom = bytes(0xC0) + bytes.fromhex("0120f746") + arm  # movs r0, #1; mov pc, lr
    assert gba_split.thumb_end_before_arm(rom, 0xC0, len(rom)) == 0xC4
    assert gba_split.arm_functions(rom, [(0xC0, 0xC4)]) == [(0xC4, len(rom))]
    padded = bytes(0xC0) + bytes.fromhex("0120f7460000") + bytes(2) + arm  # a literal word before the ARM code
    assert gba_split.thumb_end_before_arm(padded, 0xC0, len(padded)) == 0xC8
    # an early return (`beq` past it) and a `mov pc, lr` before Thumb code leave the function as it was
    early = bytes(0xC0) + bytes.fromhex("00d0f7460120f746") + arm
    assert gba_split.thumb_end_before_arm(early, 0xC0, 0xC8) == 0xC8
    plain = bytes(0xC0) + bytes.fromhex("f7460120f746")
    assert gba_split.thumb_end_before_arm(plain, 0xC0, len(plain)) == len(plain)


def test_the_literal_pool_sweep_in_chunks_reads_what_one_disassembly_reads(monkeypatch):
    """One capstone call over a whole cartridge took over 4 GB; in chunks it has to find the same pool words, 4-byte
    instructions that straddle a chunk's end included."""
    import random

    rom = random.Random(188).randbytes(0x8000)
    rom = rom[:0x1000] + bytes.fromhex("dff80c00") * 0x400 + rom[0x2000:] + b"\x01"  # `ldr.w r0, [pc, #0xc]`
    md = candidates._md()
    md.skipdata = True
    # (not the mnemonics: an `it` block, which random data holds and a GBA game's code can't, suffixes what follows)
    whole = [(i.address, i.op_str) for i in md.disasm(rom[0xC0:], header.BASE + 0xC0)]
    words = candidates.literal_words(rom, [])
    assert words
    for size in (2, 6, 1022, len(rom)):
        monkeypatch.setattr(candidates, "SWEEP_BYTES", size)
        assert [(address, op_str) for address, _, op_str in candidates._sweep(rom, 0xC0)] == whole, size
        assert candidates.literal_words(rom, []) == words, size


def test_a_split_gives_each_run_of_arm_functions_an_agbcc_arm_range():
    def fn(vram, thumb):
        return gba_split.GbaFunction("f", vram, 0, bytes(8), "", 2, thumb)

    functions = [fn(0x100, True), fn(0x108, False), fn(0x110, False), fn(0x118, True), fn(0x120, False)]
    ranges = GBA.initial_compiler_ranges(functions, {"toolchain": "agbcc", "flags": ["-O2"]})
    assert [(r["start"], r["end"], r["toolchain"]) for r in ranges] == [(0x108, 0x118, "agbcc_arm"),
                                                                       (0x120, 0x128, "agbcc_arm")]
    assert GBA.initial_compiler_ranges(functions, {"toolchain": "own-gba", "flags": []}) == []


_ARM_C = ("void {name}(int *out, int n)\n{{\n    int i;\n    for (i = 0; i < n; i++)\n"
          "        out[i] = i * {factor} + 0x12345678;\n}}\n")


@pytest.mark.skipif(bool(MILESTONE_MISSING), reason="needs " + ", ".join(MILESTONE_MISSING))
def test_an_arm_function_is_split_matched_with_agbcc_arm_and_rebuilds(tmp_path):
    """The demo is all Thumb, so a copy of it gets two ARM functions from agbcc_arm after its end: the split finds
    them, agbcc can't match one and agbcc_arm does, and the export rebuilds with one in C and one still assembly."""
    _build_demo()
    flags = ["-mthumb-interwork", "-O2"]
    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": "agbcc_arm", "flags": flags}})
    rom = bytearray(ROM.read_bytes())
    rom += bytes(-len(rom) % 4)
    at = []
    for name, factor in (("arm_fill", 7), ("arm_other", 11)):
        built = compile_source(cfg, "", _ARM_C.format(name=name, factor=factor), trusted=True)
        assert built.ok, built.log
        elf = ELFFile(BytesIO(built.obj))
        shndx, offset, size = _function_symbols(elf)[name]
        at.append((header.BASE + len(rom), size))
        rom += elf.get_section(shndx).data()[offset:offset + size]
    leaf = header.BASE + len(rom)  # add r0, r0, r1; bx lr: nothing saved, so no prologue to find it by
    rom += _arm_words(0xE0800001, 0xE12FFF1E)
    patched = tmp_path / "arm.gba"
    patched.write_bytes(rom)

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(patched, confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("gba-arm")
    proj = net.project_row(slug)
    rows = [net.store.one("SELECT * FROM functions WHERE project_id=? AND vram=?", proj["id"], vram) for vram, _ in at]
    assert [(r["size"], json.loads(r["meta"])["thumb"], r["status"]) for r in rows] == \
        [(size, False, "open") for _, size in at]
    name = rows[0]["name"]
    source = _ARM_C.format(name=name, factor=7)
    # agbcc only makes Thumb: the import gave the ARM functions (next to each other here) a range of their own
    assert [(r["start"], r["end"], r["toolchain"]) for r in net.cfg(net.project_row(slug))["compiler_ranges"]] == \
        [(at[0][0], at[1][0] + at[1][1], "agbcc_arm")]
    assert net.try_compiler(agent, slug, name, "agbcc", source=source, structured=True)["exact"] is False
    assert "score     0  -mthumb-interwork -O2" in net.search_flags(agent, slug, name, "agbcc_arm", source)
    variants = net.flag_variants("agbcc_arm", flags)
    assert [*flags, "-fomit-frame-pointer"] in variants
    for variant in variants:  # none that agbcc_arm refuses
        one = compiler_config(tmp_path, {"compiler": {"toolchain": "agbcc_arm", "flags": variant}})
        built = compile_source(one, "", _ARM_C.format(name="arm_fill", factor=7), trusted=True)
        assert built.ok, (variant, built.log)
    assert net.redraft(slug, name, "extern int unused;").count(name) >= 1
    result = net.attempt(agent, name, source, slug)
    assert result["matched"], result["text"]
    # one the split couldn't see, added by an agent: read as ARM, with a range of its own too
    assert net.split_function(agent, slug, rows[1]["name"], hex(leaf), "arm_leaf").startswith("✅ new function")
    assert [r["toolchain"] for r in net.cfg(net.project_row(slug))["compiler_ranges"]] == ["agbcc_arm"] * 2
    added = net.store.one("SELECT meta,target FROM functions WHERE name='arm_leaf'")
    assert json.loads(added["meta"]) == {"thumb": False} and added["target"] == bytes(rom[leaf - header.BASE:])
    exported = net.export_rom(slug, log=lambda *_: None)
    assert exported["identical"] and exported["matched"] == 1, (exported.get("log"), exported.get("fallback"))


def test_the_gba_compiler_map_goes_by_matches_not_mips_habits():
    from decompnet import arch, compilermap

    assert arch.COMPILER_MAP in GBA.features and arch.CODE_HABITS not in GBA.features
    game, old = ("agbcc", ("-O2",)), ("old_agbcc", ("-O2",))
    code = bytes(range(64))
    found = compilermap.build([(0x08000000 + n * 64, 64, code, game, n != 1, old if n == 1 else None)
                               for n in range(3)], big_endian=False, habits=False)
    assert not found.never and not found.contradicted
    assert found.examples[compilermap.kind(old)] == 1 and found.examples[compilermap.kind(game)] == 2


def test_draft_assembly_names_calls_through_a_register_by_their_thunk():
    thunks = {0x08001000: "_call_via_r1", 0x08001004: "_call_via_r2_0000"}

    def name_at(address):
        return (thunks[address], 0) if address in thunks else ("sub_08000F00", address - 0x08000F00)

    asm = ("f:\n\tldr r1, [r0, #0x20]\n\tcmp r1, #0x00\n\tbeq _0800000C\n\tbl sub_08001000\n_0800000C:\n"
           "\tbl sub_08001004\n\tbl sub_08000F10\n")
    assert gba_split.thunk_calls(asm, name_at) == asm.replace("sub_08001000", "_call_via_r1").replace(
        "sub_08001004", "_call_via_r2")
    # a pointer just loaded from the pool: m2c would resolve it and call the symbol directly, so the call stays
    stored = ("f:\n\tldr r1, _08000010 @ =0x08009A11\n\tstr r1, [r0, #0x20]\n\tbl sub_08001000\n"
              "_08000010: .4byte sub_08009A10\n")
    assert consoles.get("gba").draft_call_names(stored, name_at) == stored
    assert consoles.get("n64").draft_call_names(asm, name_at) == asm


def test_draft_assembly_names_a_call_to_a_bare_label_as_a_function():
    asm = ("f:\n\tbl _0801FFA4\n\tbl _08000010\n_08000010:\n\tb _08000010\n")
    wanted = asm.replace("bl _0801FFA4", "bl sub_0801FFA4")
    assert consoles.get("gba").draft_call_names(asm, lambda address: ("D_0", 4)) == wanted


def test_a_saved_layout_joins_over_small_non_zero_gaps():
    # #6340: an older workspace's extents span veneers and short stretches a fresh analysis assigns to nothing.
    rows = [{"name": "f", "vram": 0x08000100, "target": b"\x70\x47", "relocs": "[]", "n_insns": 1},
            {"name": "g", "vram": 0x08000106, "target": b"\x70\x47", "relocs": "[]", "n_insns": 1}]
    read = lambda address, n: b"\x12\x34" * (n // 2)
    joined = gba_split.join_saved_functions(rows, 0x08000100, 0x0800010A, read)
    assert joined.code == b"\x70\x47\x12\x34\x12\x34\x70\x47\x12\x34"
    with pytest.raises(ValueError):
        gba_split.join_saved_functions(rows, 0x08000100, 0x08000108 + gba_split.MAX_SAVED_GAP + 2, read)
