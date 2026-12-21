"""The ROM judge compares a candidate's own data (jump tables, strings, constants) with the game's: it reads them
through the loaded image when no code segment holds their address."""

from pathlib import Path

import yaml

from decompnet.app.engine import RomNetwork
from decompnet.rom import split

CONFIG = {"segments": [
    {"name": "header", "type": "header", "start": 0},
    {"name": "main", "type": "code", "start": 0x1050, "vram": 0x80000450,
     "subsegments": [[0x1050, "c", "main"], {"type": "bss", "vram": 0x80000850}]},
    {"name": "code_80000500", "type": "code", "start": 0x1100, "vram": 0x80000500,
     "subsegments": [[0x1100, "c", "code_80000500"]]},
    {"type": "bin", "start": 0x1200},
    [0x1400]]}


def test_a_code_segment_with_its_bss_loads_its_data_too():
    assert split.load_images(CONFIG) == [(0x1050, 0x80000450, 0x80000850)]
    assert split.load_images({"segments": [{"type": "code", "start": 0, "vram": 0x80000000}]}) == []


class _Engine:
    """The parts of the engine its ROM reader uses."""
    _roms: dict = {}

    def __init__(self, cfg):
        self._cfg = cfg

    def cfg(self, proj):
        return self._cfg

    def _rom(self, proj):
        return RomNetwork._rom(self, proj)


def test_the_judge_reads_data_after_the_code_and_nothing_in_bss(tmp_path: Path):
    """A racing game's code segments ended where its code did: the judge read no bytes for a candidate's jump table,
    skipped the check, and 19 switches matched with wrong case labels."""
    rom = bytes(range(256)) * 32
    (tmp_path / "rom.z64").write_bytes(rom)
    (tmp_path / "game.yaml").write_text(yaml.safe_dump(CONFIG))
    segs = [vars(s) for s in split.segments_from_config_data(CONFIG)]
    engine = _Engine({"segments": segs, "rom": {"file": "rom.z64"}})
    _Engine._roms = {}
    read = RomNetwork.reader(engine, {"id": 1, "root": str(tmp_path)})
    assert read(0x80000600, 4) == rom[0x1200:0x1204]  # data after the last code segment, in main's image
    assert read(0x80000460, 4) == rom[0x1060:0x1064]  # code reads as before
    assert read(0x80000900, 4) is None  # BSS: no bytes in the ROM


def _dispatch(table: int) -> bytes:
    """A switch's dispatch through `table` (lui at; addu at, at, v0; lw v0, %lo(at); jr v0; nop), then a return."""
    words = [0x3C010000 | (table + 0x8000) >> 16, 0x00220821, 0x8C220000 | table & 0xFFFF, 0x00400008, 0,
             0x03E00008, 0]
    return b"".join(w.to_bytes(4, "big") for w in words)


def _game(table_words, *, tail=True, next_vram=0x80300000):
    """A ROM whose code found later (code_80200000, ROM 0x1000) is followed by its data as a raw `bin`, the way the
    import writes it, with its jump table 0x40 into the data; then another code segment."""
    rom = bytearray(0x3000)
    code = _dispatch(0x80200140)
    rom[0x1000:0x1000 + len(code)] = code
    for i, w in enumerate(table_words):
        rom[0x1140 + 4 * i:0x1144 + 4 * i] = w.to_bytes(4, "big")
    segments = [{"name": "header", "type": "header", "start": 0},
                {"name": "code_80200000", "type": "code", "start": 0x1000, "vram": 0x80200000,
                 "subsegments": [[0x1000, "c", "code_80200000"]]},
                {"type": "bin", "start": 0x1100}]
    if tail:
        segments += [{"name": "code_80300000", "type": "code", "start": 0x2000, "vram": next_vram,
                      "subsegments": [[0x2000, "c", "code_80300000"]]}, {"type": "bin", "start": 0x2100}]
    return bytes(rom), {"segments": [*segments, [len(rom)]]}


def test_the_data_after_code_found_later_is_read_at_its_code_offset(tmp_path: Path):
    """An N64 racing game's later code had its 113 KB of data after it filed as raw bytes with no address: 345
    switches in 11 games had jump tables "not in a loaded part of the ROM", and the judge never checked them (five
    matches there had a wrong case). The switches prove the data is the code's: it is read at the code's offset."""
    cases = [0x80200014, 0x80200018, 0x80200014]
    rom, cfg = _game(cases)
    assert split.load_images(cfg) == []  # (without the ROM: what every older reader saw)
    assert split.load_images(cfg, rom) == [(0x1100, 0x80200100, 0x80201000)]
    (tmp_path / "rom.z64").write_bytes(rom)
    (tmp_path / "game.yaml").write_text(yaml.safe_dump(cfg))
    segs = [vars(s) for s in split.segments_from_config_data(cfg)]
    engine = _Engine({"segments": segs, "rom": {"file": "rom.z64"}})
    _Engine._roms = {}
    read = RomNetwork.reader(engine, {"id": 1, "root": str(tmp_path)})
    assert read(0x80200140, 12) == b"".join(w.to_bytes(4, "big") for w in cases)
    assert read(0x80201000, 4) is None  # past the raw bytes: unbacked, as before


def test_raw_bytes_the_switches_dont_prove_stay_unread():
    """Packed data, the ROM's tail (its assets) and bytes at another segment's addresses are never mapped: a wrong
    read would fail a right candidate where no bytes only skip the check."""
    rom, cfg = _game([0x12345678, 0x9ABCDEF0])  # a table that isn't one: packed bytes
    assert split.trailing_data(cfg, rom) == []
    rom, cfg = _game([0x12345678, 0x9ABCDEF0], tail=False)  # the ROM's end, and no table proves it
    assert split.trailing_data(cfg, rom) == []
    rom, cfg = _game([0x80200014, 0x80200018], next_vram=0x80200800)  # another segment's addresses
    assert split.trailing_data(cfg, rom) == []


def test_data_between_code_at_one_offset_is_read_when_any_switch_proves_it():
    """An N64 game's first code had no switch of its own, and its main code's .rodata (jump tables, float constants)
    sat between them: unread, so the judge accepted any float literal there."""
    def game(main_vram):
        rom = bytearray(0x3000)
        rom[0x1000:0x1008] = b"\x03\xe0\x00\x08\x00\x00\x00\x00"  # the first code: a return, no switch
        code = _dispatch(0x80200140)  # the later code's table lies in the data between the two
        rom[0x2000:0x2000 + len(code)] = code
        for i, w in enumerate([main_vram + 0x14, main_vram + 0x18]):
            rom[0x1140 + 4 * i:0x1144 + 4 * i] = w.to_bytes(4, "big")
        return bytes(rom), {"segments": [
            {"name": "boot", "type": "code", "start": 0x1000, "vram": 0x80200000}, {"type": "bin", "start": 0x1100},
            {"name": "main", "type": "code", "start": 0x2000, "vram": main_vram}, {"type": "bin", "start": 0x2100},
            [len(rom)]]}

    rom, cfg = game(0x80201000)  # the main code at the first code's offset: one linear load
    assert split.trailing_data(cfg, rom) == [(0x1100, 0x80200100, 0x80201000)]
    rom, cfg = game(0x80300000)  # another offset: another load, which proves nothing about the first's data
    assert split.trailing_data(cfg, rom) == []


def test_the_roms_tail_is_read_only_as_far_as_its_code_reaches():
    """An N64 shooter's last code had its .rodata in the raw bytes that run to the ROM's end (its assets
    follow): the judge read nothing for a switch's table there, so an exact switch scored 1 forever. The switches
    prove the tail is the code's; it is mapped up to the end of what the code references, never the assets."""
    rom, cfg = _game([0x80200014, 0x80200018, 0x80200014], tail=False)
    assert split.trailing_data(cfg, rom) == [(0x1100, 0x80200100, 0x8020014C)]


def test_the_roms_tail_stops_below_a_dispatch_through_bss():
    """An N64 bowling game's code also dispatched through .bss buffers past its data (a `lui`/`lw`/`jr` that reads
    a table filled at run time): the ROM's tail bytes there jump nowhere, and the whole tail was refused, so its float
    constants went unread and `float_literal_global` never proposed `1.0f` for a pool word. The tail is mapped up to
    that read, the data's end."""
    rom = bytearray(0x3000)
    code = _dispatch(0x80200140) + _dispatch(0x80200400)  # the real table, then one in .bss
    rom[0x1000:0x1000 + len(code)] = code
    for i, w in enumerate([0x80200014, 0x80200018]):
        rom[0x1140 + 4 * i:0x1144 + 4 * i] = w.to_bytes(4, "big")
    rom[0x1400:0x1404] = (0x12345678).to_bytes(4, "big")  # the tail's asset bytes at the .bss address
    cfg = {"segments": [{"name": "header", "type": "header", "start": 0},
                        {"name": "code_80200000", "type": "code", "start": 0x1000, "vram": 0x80200000},
                        {"type": "bin", "start": 0x1100}, [len(rom)]]}
    assert split.trailing_data(cfg, bytes(rom)) == [(0x1100, 0x80200100, 0x80200400)]
    rom[0x1140:0x1148] = bytes(8)  # no real table below it: nothing proves the tail is the code's
    assert split.trailing_data(cfg, bytes(rom)) == []


def _overlay(table_words, *, other_vram=None):
    """A ROM whose overlay (code_80200100, ROM 0x2100) keeps its jump table in the raw `bin` bytes right before its
    code, 0x40 below its first instruction, the way an N64 menu overlay links its .rodata ahead of its .text."""
    rom = bytearray(0x3000)
    code = _dispatch(0x802000C0)
    rom[0x2100:0x2100 + len(code)] = code
    for i, w in enumerate(table_words):
        rom[0x20C0 + 4 * i:0x20C4 + 4 * i] = w.to_bytes(4, "big")
    segments = [{"name": "header", "type": "header", "start": 0},
                {"name": "main", "type": "code", "start": 0x1000, "vram": 0x80000400,
                 "subsegments": [[0x1000, "c", "main"]]},
                {"type": "bin", "start": 0x1100},
                {"name": "code_80200100", "type": "code", "start": 0x2100, "vram": 0x80200100,
                 "subsegments": [[0x2100, "c", "code_80200100"]]},
                {"type": "bin", "start": 0x2200}]
    if other_vram is not None:  # another overlay loaded at the same addresses
        segments[2:2] = [{"name": "other", "type": "code", "start": 0x1100, "vram": other_vram,
                          "subsegments": [[0x1100, "c", "other"]]}, {"type": "bin", "start": 0x1180}]
    return bytes(rom), {"segments": [*segments, [len(rom)]]}


def test_an_overlays_rodata_before_its_code_is_read_at_its_offset(tmp_path: Path):
    """An N64 racing game's menu overlay keeps its jump tables in the bytes before its first function: the judge read
    nothing there, reported "the ROM has no bytes" for every switch, and a matched function in that overlay judged
    300 instead of 0. The switches prove those bytes are the overlay's: they are read from the lowest table up."""
    cases = [0x80200114, 0x80200118, 0x80200114]
    rom, cfg = _overlay(cases)
    assert split.leading_data(cfg, rom) == [(0x20C0, 0x802000C0, 0x80200100)]
    (tmp_path / "rom.z64").write_bytes(rom)
    (tmp_path / "game.yaml").write_text(yaml.safe_dump(cfg))
    segs = [vars(s) for s in split.segments_from_config_data(cfg)]
    engine = _Engine({"segments": segs, "rom": {"file": "rom.z64"}})
    _Engine._roms = {}
    read = RomNetwork.reader(engine, {"id": 1, "root": str(tmp_path)})
    assert read(0x802000C0, 12) == b"".join(w.to_bytes(4, "big") for w in cases)
    assert read(0x80200080, 4) is None  # below the lowest table: not proven, unread


def test_bytes_before_an_overlay_that_the_switches_dont_prove_stay_unread():
    """A table whose entries don't jump into the overlay, or one at addresses another overlay holds, is never read."""
    rom, cfg = _overlay([0x12345678, 0x9ABCDEF0])
    assert split.leading_data(cfg, rom) == []
    rom, cfg = _overlay([0x80200114, 0x80200118], other_vram=0x80200080)
    assert split.leading_data(cfg, rom) == []


def _overlay_run(table_words, *, second_vram=0x80200200):
    """A ROM whose loaded image is split into two code segments back to back (code_80200100 at ROM 0x2100, then
    code_80200200 at 0x2200), its .rodata in the raw `bin` before the first; only the second segment's switch reads
    a table there, 0x40 below the first instruction."""
    rom = bytearray(0x3000)
    rom[0x2100:0x2108] = b"\x03\xe0\x00\x08\x00\x00\x00\x00"  # the first segment: a return, no switch
    code = _dispatch(0x802000C0)
    rom[0x2200:0x2200 + len(code)] = code
    for i, w in enumerate(table_words):
        rom[0x20C0 + 4 * i:0x20C4 + 4 * i] = w.to_bytes(4, "big")
    segments = [{"name": "header", "type": "header", "start": 0},
                {"name": "main", "type": "code", "start": 0x1000, "vram": 0x80000400,
                 "subsegments": [[0x1000, "c", "main"]]},
                {"type": "bin", "start": 0x1100},
                {"name": "code_80200100", "type": "code", "start": 0x2100, "vram": 0x80200100,
                 "subsegments": [[0x2100, "c", "code_80200100"]]},
                {"name": "code_80200200", "type": "code", "start": 0x2200, "vram": second_vram,
                 "subsegments": [[0x2200, "c", "code_80200200"]]},
                {"type": "bin", "start": 0x2300}]
    return bytes(rom), {"segments": [*segments, [len(rom)]]}


def test_rodata_before_a_run_of_code_segments_is_read_for_a_later_segments_switch():
    """An N64 racing game's HUD code, eight code segments after the raw bytes that hold its jump tables, judged 1
    for an exact switch ("the ROM has no bytes at D_800CE058"): only the first segment's switches were looked at.
    The segments back to back at one offset are one loaded image, so a later one's switches prove the bytes too."""
    rom, cfg = _overlay_run([0x80200214, 0x80200218, 0x80200214])
    assert split.leading_data(cfg, rom) == [(0x20C0, 0x802000C0, 0x80200100)]
    # a table that jumps into another segment of the run, not its reader's, proves nothing
    rom, cfg = _overlay_run([0x80200104, 0x80200104])
    assert split.leading_data(cfg, rom) == []
    # a segment at another offset is another load: its switches say nothing about these bytes
    rom, cfg = _overlay_run([0x80300014, 0x80300018], second_vram=0x80300000)
    assert split.leading_data(cfg, rom) == []


def _slot_game(table_at=0x80200140):
    """Two cartridge banks loaded into one RAM slot (0x80200000), each code followed by its own raw `bin` data; the
    first bank's switch reads its table 0x40 into its data."""
    rom = bytearray(0x1600)
    code = _dispatch(table_at)
    rom[0x1000:0x1000 + len(code)] = code
    for i, w in enumerate([0x80200014, 0x80200018, 0x80200014]):
        rom[0x1140 + 4 * i:0x1144 + 4 * i] = w.to_bytes(4, "big")
    rom[0x1200:0x1208] = b"\x03\xe0\x00\x08\x00\x00\x00\x00"  # the second bank: a return, no switch
    rom[0x1340:0x1344] = b"\xde\xad\xbe\xef"  # its data at the same address as the first bank's table
    cfg = {"segments": [
        {"name": "header", "type": "header", "start": 0},
        {"name": "bank_00", "type": "code", "start": 0x1000, "vram": 0x80200000, "exclusive_ram_id": "slot",
         "subsegments": [[0x1000, "c", "bank_00"]]},
        {"type": "bin", "start": 0x1100},
        {"name": "bank_01", "type": "code", "start": 0x1200, "vram": 0x80200000, "exclusive_ram_id": "slot",
         "subsegments": [[0x1200, "c", "bank_01"]]},
        {"type": "bin", "start": 0x1300},
        {"name": "resident", "type": "code", "start": 0x1500, "vram": 0x80100000,
         "subsegments": [[0x1500, "c", "resident"]]},
        [len(rom)]]}
    return bytes(rom), cfg


def test_a_ram_slot_banks_data_is_read_for_its_own_functions_only(tmp_path: Path):
    """An N64 game loads its menus as raw cartridge banks into one RAM slot. Every bank has the same addresses, so
    `trailing_data` mapped none of their data, and a script interpreter whose switch was exact judged 1 forever
    ("the ROM has no bytes at D_80127D48"). The bank's switch proves its data; it is read for the bank's code alone,
    since another bank's function at the same address means that bank's bytes."""
    from decompnet.rom.verifier_link import own_slot_data

    rom, cfg = _slot_game()
    assert split.trailing_data(cfg, rom) == []
    assert split.slot_data(cfg, rom) == [(0x1000, 0x1100, 0x1100, 0x80200100, 0x80200200)]
    (tmp_path / "rom.z64").write_bytes(rom)
    (tmp_path / "game.yaml").write_text(yaml.safe_dump(cfg))
    segs = [vars(s) for s in split.segments_from_config_data(cfg)]
    engine = _Engine({"segments": segs, "rom": {"file": "rom.z64", "sha1": "0" * 40}})
    _Engine._roms = {}
    proj = {"id": 1, "root": str(tmp_path)}
    read = RomNetwork.reader(engine, proj, {"rom_offset": 0x1000})
    assert read(0x80200140, 12) == rom[0x1140:0x114C]
    other = RomNetwork.reader(engine, proj, {"rom_offset": 0x1200})
    assert other(0x80200140, 4) != rom[0x1140:0x1144]  # never the first bank's bytes
    assert own_slot_data(engine, proj, {"rom_offset": 0x1000}) == [(0x1100, 0x80200100, 0x80200200)]
    assert own_slot_data(engine, proj, {"rom_offset": 0x1200}) == []


def test_a_banks_raw_bytes_its_switches_dont_prove_stay_unread():
    rom, cfg = _slot_game()
    rom = rom[:0x1140] + (0x12345678).to_bytes(4, "big") + rom[0x1144:]  # a "table" entry outside the bank
    assert split.slot_data(cfg, rom) == []
    rom, cfg = _slot_game()
    cfg["segments"][5]["vram"] = 0x80200100  # a resident segment at the data's addresses: not the slot's
    assert split.slot_data(cfg, rom) == []


def _bounded_tail_switch(table_offset=0x1140):
    """A guarded switch builds the complete table base before adding its case offset."""
    rom = bytearray(0x3000)
    table = 0x80200000 + table_offset - 0x1000
    words = [
        0x2C430003, 0x1060000C, 0x00024080,  # three cases, scale the index in the branch delay slot
        0x3C010000 | (table + 0x8000) >> 16, 0x24210000 | table & 0xFFFF,
        0x00284821, 0x8D220000, 0x00400008, 0,  # add the full base, load, jump
    ]
    rom[0x1000:0x1000 + 4*len(words)] = b"".join(w.to_bytes(4, "big") for w in words)
    cases = b"".join(w.to_bytes(4, "big") for w in (0x80200024, 0x80200030, 0x80200038))
    rom[table_offset:min(table_offset + len(cases), len(rom))] = cases[:len(rom) - table_offset]
    cfg = {"segments": [
        {"name": "main", "type": "code", "start": 0x1000, "vram": 0x80200000,
         "subsegments": [[0x1000, "c", "dispatch"], [0x1080, "c", "neighbor"]]},
        {"type": "bin", "start": 0x1100}, [len(rom)],
    ]}
    return rom, cfg, cases


def test_the_judge_recovers_only_the_validated_tail_table_for_its_dispatch(tmp_path):
    from types import SimpleNamespace

    from decompnet.rom.verifier_link import PackReader

    rom, cfg, cases = _bounded_tail_switch()
    assert split.load_images(cfg, rom) == []
    table = 0x80200140
    assert split.validated_tail_tables(cfg, rom) == [(0x1000, 0x1080, 0x1140, table, table + 12)]

    (tmp_path / "rom.z64").write_bytes(rom)
    (tmp_path / "game.yaml").write_text(yaml.safe_dump(cfg))
    segs = [vars(s) for s in split.segments_from_config_data(cfg)]
    engine = _Engine({"segments": segs, "rom": {"file": "rom.z64", "sha1": "unused"}})
    _Engine._roms = {}
    proj = {"id": 1, "root": str(tmp_path)}
    function = {"rom_offset": 0x1000}
    read = RomNetwork.reader(engine, proj, function)
    assert read(table, 12) == cases
    assert read(table - 1, 1) is None
    assert read(table + 12, 1) is None
    assert read(table, 13) is None
    assert RomNetwork.reader(engine, proj, {"rom_offset": 0x1080})(table, 12) is None
    assert RomNetwork.reader(engine, proj)(table, 12) is None
    symbols = SimpleNamespace(by_name={}, by_addr={}, scopes={})
    assert PackReader(engine, proj, function).inputs(symbols)["slot_images"] == [(0x1140, table, table + 12)]
    assert PackReader(engine, proj, {"rom_offset": 0x1080}).inputs(symbols)["slot_images"] == []


def test_tail_table_recovery_rejects_unmapped_destinations_truncation_and_ambiguity():
    rom, cfg, _ = _bounded_tail_switch()
    rom[0x1148:0x114C] = (0x80200180).to_bytes(4, "big")
    assert split.validated_tail_tables(cfg, rom) == []

    rom, cfg, _ = _bounded_tail_switch(0x2FF8)
    assert split.validated_tail_tables(cfg, rom) == []

    rom, cfg, _ = _bounded_tail_switch()
    assert split.validated_tail_tables(cfg, rom, occupied=[(0x80200148, 0x80200149)]) == []
    cfg["segments"].insert(0, {"name": "other", "type": "code", "start": 0x800, "vram": 0x80200148})
    assert split.validated_tail_tables(cfg, rom) == []


def _split_overlay_switch():
    """A bank whose switch table lies past other code: bank, another module's code, raw bytes with the table."""
    rom, _, cases = _bounded_tail_switch()
    return rom, {"segments": [
        {"name": "bank", "type": "code", "start": 0x1000, "vram": 0x80200000, "exclusive_ram_id": "a"},
        {"name": "other", "type": "code", "start": 0x1100, "vram": 0x80400000},
        {"type": "bin", "start": 0x1120},
        {"name": "rival", "type": "code", "start": 0x1200, "vram": 0x80200100, "exclusive_ram_id": "b"},
        {"type": "bin", "start": 0x1300}, [len(rom)],
    ]}, cases


def test_the_judge_reads_a_banks_switch_table_past_the_code_after_the_bank(tmp_path):
    """An N64 racing game's overlay was imported as several segments, its .rodata after the last one, and a rival
    bank covers those addresses: every exact switch in the first segment judged 1 ("the ROM has no bytes")."""
    from types import SimpleNamespace

    from decompnet.rom.verifier_link import PackReader

    rom, cfg, cases = _split_overlay_switch()
    table = 0x80200140
    assert split.slot_data(cfg, rom) == [] and split.load_images(cfg, rom) == []
    assert split.bank_tables(cfg, rom) == [(0x1000, 0x1100, 0x1140, table, table + 12)]

    (tmp_path / "rom.z64").write_bytes(rom)
    (tmp_path / "game.yaml").write_text(yaml.safe_dump(cfg))
    segs = [vars(s) for s in split.segments_from_config_data(cfg)]
    engine = _Engine({"segments": segs, "rom": {"file": "rom.z64", "sha1": "unused"}})
    _Engine._roms = {}
    proj = {"id": 1, "root": str(tmp_path)}
    read = RomNetwork.reader(engine, proj, {"rom_offset": 0x1000})
    assert read(table, 12) == cases
    # the rival bank's functions still read their own bytes there, not this bank's table
    assert RomNetwork.reader(engine, proj, {"rom_offset": 0x1200})(table, 12) == bytes(rom[0x1240:0x124C])
    inputs = PackReader(engine, proj, {"rom_offset": 0x1000}).inputs(SimpleNamespace(by_name={}, by_addr={}, scopes={}))
    assert inputs["slot_images"] == [(0x1140, table, table + 12)]


def test_a_banks_table_is_mapped_only_when_every_entry_proves_it():
    rom, cfg, _ = _split_overlay_switch()
    rom[0x1148:0x114C] = (0x80200180).to_bytes(4, "big")  # an entry outside the bank
    assert split.bank_tables(cfg, rom) == []

    rom, cfg, _ = _split_overlay_switch()
    assert split.bank_tables(cfg, rom, occupied=[(0x80200148, 0x80200149)]) == []  # always-loaded memory
    cfg["segments"][1]["vram"] = 0x80200140  # code with no slot at the table's addresses
    assert split.bank_tables(cfg, rom) == []

    rom, cfg, _ = _split_overlay_switch()
    cfg["segments"][2] = {"name": "code", "type": "code", "start": 0x1120, "vram": 0x80500000}  # not raw bytes
    assert split.bank_tables(cfg, rom) == []

    rom, cfg, _ = _split_overlay_switch()
    del cfg["segments"][0]["exclusive_ram_id"]
    assert split.bank_tables(cfg, rom) == []
