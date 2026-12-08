"""Shiftability check (app/shiftability_check.py, rom/export_build.py shift mode, consoles/n64/crc.py)."""
from __future__ import annotations

import importlib.util
import json
import shutil
import struct
from pathlib import Path

import pytest

from decompnet.app import shiftability_check
from decompnet.consoles import get as get_console
from decompnet.consoles.n64 import crc as n64_crc
from decompnet.network import NetworkError
from decompnet.rom import export as rom_export


def _load_export_build(tmp_path: Path, build_json: dict):
    (tmp_path / "build.json").write_text(json.dumps(build_json), encoding="utf-8")
    script = tmp_path / "build.py"
    shutil.copyfile(Path(rom_export.__file__).with_name("export_build.py"), script)
    spec = importlib.util.spec_from_file_location("test_shift_export_build", script)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_n64_crc_recomputes_header_checksums():
    # Minimal 0x101000-byte big-endian N64 image with deterministic payload
    image = bytearray(0x101000)
    image[0:4] = b"\x80\x37\x12\x40"
    for off in range(0x1000, 0x1040, 4):
        struct.pack_into(">I", image, off, 0x24020000 + off)
    fixed = n64_crc.fix_checksum(bytes(image))
    c1, c2 = struct.unpack_from(">II", fixed, 0x10)
    assert (c1, c2) != (0, 0)
    assert n64_crc.compute_checksum(fixed) == (c1, c2)
    assert n64_crc.fix_checksum(fixed) == fixed

    # Changing a word inside 0x1000..0x101000 changes the checksum
    mutated = bytearray(fixed)
    struct.pack_into(">I", mutated, 0x1004, 0xDEADBEEF)
    refixed = n64_crc.fix_checksum(bytes(mutated))
    assert refixed[0x10:0x18] != fixed[0x10:0x18]
    assert get_console("n64").fix_rom_checksum(bytes(mutated)) == refixed


def test_parse_shift_spec(tmp_path):
    mod = _load_export_build(tmp_path, {"image": "baserom.z64", "segments": [], "functions": [], "symbols": {}})
    assert mod.parse_shift_spec("text=0x1000,bss=20,rom=0x2000") == {"text": 0x1000, "bss": 32, "rom": 0x2000}
    assert mod.parse_shift_spec("data=0,rodata=16") == {"rodata": 16}
    assert mod.parse_shift_spec("") == {}
    with pytest.raises(ValueError):
        mod.parse_shift_spec("unknown=16")
    with pytest.raises(ValueError):
        mod.parse_shift_spec("text=-16")
    with pytest.raises(ValueError):
        mod.parse_shift_spec("text")


def test_linker_script_shifts_sections_and_tracks_pinned(tmp_path, monkeypatch):
    image = tmp_path / "baserom.z64"
    image.write_bytes(b"\0" * 0x20000)
    (tmp_path / "asm" / "data").mkdir(parents=True)
    (tmp_path / "asm" / "nonmatchings").mkdir(parents=True)
    for rel in ("build/src/fn1.o", "build/asm/data/d1.o", "build/asm/data/b1.o", "build/raw_tail.o"):
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"")

    fake_b = {
        "image": "baserom.z64",
        "segments": [
            {"name": "header", "kind": "raw", "start": 0x0, "end": 0x1000, "objects": ["build/header.o"]},
            {
                "name": "main",
                "kind": "code",
                "start": 0x1000,
                "end": 0x5000,
                "vram": 0x80000400,
                "bss_vram": 0x80004400,
                "bss_size": 0x800,
                "pieces": [{"vram": 0x80002400, "obj": "build/asm/data/d1.o"}],
                "bss": [{"vram": 0x80004400, "obj": "build/asm/data/b1.o"}],
            },
            {"name": "tail", "kind": "raw", "start": 0x5000, "end": 0x6000, "objects": ["build/raw_tail.o"]},
        ],
        "functions": [{"name": "fn1", "vram": 0x80000400, "c": "src/fn1.c", "own": {".rodata": 0x80002400}}],
        "symbols": {"pinned_sym": 0x80001000},
        "assembly": [],
        "data": [],
    }
    mod = _load_export_build(tmp_path, fake_b)
    monkeypatch.setattr(mod, "c_source", lambda fn: fn.get("c"))
    monkeypatch.setattr(mod, "segment_addresses", lambda: {})
    monkeypatch.setattr(mod, "_piece_kind", lambda obj: "data")

    # Skip ELF scanning on empty stub objects by monkeypatching elftools inside linker_script
    class _EmptyElf:
        def __init__(self, _stream):
            pass

        def get_section_by_name(self, _name):
            return None

    import elftools.elf.elffile as elffile_mod
    monkeypatch.setattr(elffile_mod, "ELFFile", _EmptyElf)

    provides = {"fn1": "build/src/fn1.o"}
    placed = [(0x80000400, 0x1000, "build/src/fn1.o")]

    info_text: dict = {}
    ld_text = mod.linker_script(provides, placed, [], shift={"text": 0x1000}, shift_info=info_text)
    assert ". = 0x1000; build/src/fn1.o(.text)" in ld_text
    assert ". = 0x3000; build/asm/data/d1.o(.text .data .rodata .sdata .rdata)" in ld_text
    assert ".main_bss 0x80005400 (NOLOAD)" in ld_text
    assert ".tail 0x6000 : AT(0x6000)" in ld_text
    assert ".own_0 0x80003400 (NOLOAD)" in ld_text
    assert "main_ROM_END = 0x6000;" in ld_text
    assert "main_BSS_START = 0x80005400;" in ld_text
    assert info_text["rom_growth"] == 0x1000
    assert info_text["pinned_count"] == 1
    assert info_text["pinned"][0]["name"] == "pinned_sym"

    # BSS-only shift moves BSS VRAM without growing ROM offsets
    info_bss: dict = {}
    ld_bss = mod.linker_script(provides, placed, [], shift={"bss": 0x1000}, shift_info=info_bss)
    assert ". = 0x0; build/src/fn1.o(.text)" in ld_bss
    assert ".main_bss 0x80005400 (NOLOAD)" in ld_bss
    assert ".tail 0x5000 : AT(0x5000)" in ld_bss
    assert info_bss["rom_growth"] == 0

    # ROM-offset shift leaves main code VRAM/AT untouched and shifts downstream ROM segments
    info_rom: dict = {}
    ld_rom = mod.linker_script(provides, placed, [], shift={"rom": 0x2000}, shift_info=info_rom)
    assert ".main 0x80000400 : AT(0x1000)" in ld_rom
    assert ". = 0x0; build/src/fn1.o(.text)" in ld_rom
    assert ".tail 0x7000 : AT(0x7000)" in ld_rom
    assert "tail_ROM_START = 0x7000;" in ld_rom
    assert info_rom["rom_growth"] == 0x2000
    assert info_rom["rom_segments_shifted"] == 1

    # Bisection shift_after only shifts items at or after the boundary VRAM
    fn2 = tmp_path / "build/src/fn2.o"
    fn2.write_bytes(b"")
    placed2 = [(0x80000400, 0x1000, "build/src/fn1.o"), (0x80000800, 0x1400, "build/src/fn2.o")]
    info_after: dict = {}
    ld_after = mod.linker_script(
        provides, placed2, [], shift={"text": 0x1000}, shift_info=info_after, shift_after=0x80000800
    )
    assert ". = 0x0; build/src/fn1.o(.text)" in ld_after
    assert ". = 0x1400; build/src/fn2.o(.text)" in ld_after
    assert info_after["candidates"] == [0x80000400, 0x80000800]


def test_normalize_sections_and_delta():
    assert shiftability_check.normalize_sections("bss, text, bss, rom, port_data") == ["text", "bss", "rom", "port_data"]
    assert shiftability_check.normalize_sections(None) == ["text", "data", "rodata", "bss", "rom"]
    assert shiftability_check.normalize_delta("0x1004") == 0x1010
    with pytest.raises(NetworkError):
        shiftability_check.normalize_sections("nope")
    with pytest.raises(NetworkError):
        shiftability_check.normalize_delta(8)


def test_classify_probe_outcomes():
    passed = shiftability_check.classify_probe(
        "text", 0x1000, [{"task": 600, "image": 1, "differ_pct": 0.0, "near_pct": 0.0}]
    )
    assert passed["status"] == "passed" and passed["passed"] is True

    differs = shiftability_check.classify_probe(
        "data", 0x1000, [{"task": 600, "image": 1, "differ_pct": 12.5, "near_pct": 5.0, "file": "data_f.png"}]
    )
    assert differs["status"] == "differs" and differs["passed"] is False
    assert differs["differ"] == 1 and differs["differing"][0]["file"] == "data_f.png"

    stalled = shiftability_check.classify_probe(
        "bss", 0x1000, [{"task": 600, "missing": "shifted"}, {"task": 601, "missing": "shifted"}]
    )
    assert stalled["status"] == "stalled" and stalled["passed"] is False

    link_err = shiftability_check.classify_probe("rodata", 0x1000, [], build_error="relocation truncated")
    assert link_err["status"] == "link_failed" and "relocation" in link_err["detail"]


def test_summary_and_image_path(tmp_path: Path):
    assert shiftability_check.summary(tmp_path) is None
    path = shiftability_check.results_file(tmp_path)
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({
        "at": 123,
        "settings": {"delta": 4096, "sections": ["text", "bss"], "tasks": 2000, "input": "", "tolerance": 3},
        "probes": [
            {"section": "text", "delta": 4096, "status": "passed", "passed": True, "detail": "ok"},
            {"section": "bss", "delta": 4096, "status": "stalled", "passed": False, "detail": "stalled"},
        ],
    }), encoding="utf-8")
    s = shiftability_check.summary(tmp_path)
    assert s is not None and s["total"] == 2 and s["passed"] == 1 and s["failed"] == 1

    img = shiftability_check.folder(tmp_path) / "text_frame000600.png"
    img.write_bytes(b"png")
    assert shiftability_check.image_path(tmp_path, "text_frame000600.png") == img
    assert shiftability_check.image_path(tmp_path, "../escape.png") is None
    assert shiftability_check.image_path(tmp_path, "bad.txt") is None


def test_fault_resolution_and_bisection():
    errors = ["Core Error: invalid instruction at PC=80002410", "TLB miss at 0x80001420"]
    addrs = shiftability_check.extract_fault_addresses(errors)
    assert addrs == [0x80002410, 0x80001420]

    functions = [(0x80000400, 0x100, "boot_main"), (0x80001400, 0x80, "dma_load")]
    resolved = shiftability_check.resolve_symbol(0x80002410, functions, delta=0x1000)
    assert resolved == {"name": "dma_load", "vram": "0x80001400", "offset": "+0x10", "raw": "0x80002410"}

    stalled = shiftability_check.classify_probe(
        "text", 0x1000, [{"task": 600, "missing": "shifted"}],
        info={"pinned_count": 1, "pinned": [{"name": "dma_load", "address": "0x80001400", "kind": "symbol"}]},
        emulator_info={"vis": 12, "timed_out": False, "errors": errors},
        functions=functions,
    )
    assert stalled["status"] == "stalled"
    assert "dma_load" in stalled["detail"]
    assert stalled["pinned"][0]["is_function"] is True
    assert stalled["emulator"]["faults"][0]["name"] == "dma_load"

    # Binary search finds the exact culprit boundary where shifting at/after it stops failing
    candidates = [0x80000400 + i * 0x100 for i in range(16)]
    culprit = candidates[11]
    found = shiftability_check.bisect_boundary(candidates, lambda v: v > culprit, max_steps=8)
    assert found is not None
    assert found["vram"] == culprit
    assert found["first_safe_vram"] == candidates[12]
    assert found["exact"] is True
    assert found["steps"] <= 5


def test_wasm_port_data_shift_helpers_and_classification():
    from decompnet.port.wasm import build as wasm_build

    assert wasm_build.build_folder() == "build"
    assert wasm_build.build_folder(byte_order=True) == wasm_build.BYTE_ORDER_FOLDER
    assert wasm_build.build_folder(data_shift=0x1000) == wasm_build.SHIFT_FOLDER

    base_flags = wasm_build.link_flags(0)
    assert f"--global-base={wasm_build.DEFAULT_GLOBAL_BASE}" in base_flags
    shifted_flags = wasm_build.link_flags(0x1004)
    assert f"--global-base={wasm_build.DEFAULT_GLOBAL_BASE + 0x1010}" in shifted_flags

    passed = shiftability_check.classify_probe(
        "port_data", 0x1000, [{"task": 600, "image": 1, "differ_pct": 0.0, "near_pct": 0.0}]
    )
    assert passed["status"] == "passed" and passed["passed"] is True
    assert "global-base" in passed["detail"]

    stalled = shiftability_check.classify_probe(
        "port_data", 0x1000, [{"task": 600, "missing": "port"}, {"task": 601, "missing": "port"}]
    )
    assert stalled["status"] == "stalled" and stalled["passed"] is False
    assert "Shifted port build" in stalled["detail"]
