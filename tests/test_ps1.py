"""PlayStation (consoles/ps1/): its program and discs, what's set aside as assembly, and Demo Quest PS1
(projects/demo-ps1) decompiled whole.

The demo is the Demo Quest game built the way PSY-Q-era games were: GCC 2.7.2 at -O2 -G8, its assembly through
maspsx (Sony's ASPSX) and GNU as. The program carries no symbols, so the last test does what an agent does: name the
addresses, declare the game's types, then write each function. Every one of them must match byte for byte.
"""

import json
import re
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from decompnet import consoles, toolchains
from decompnet.consoles.ps1 import exe
from decompnet.rom import RomError

from .test_overlays import _iso, _overlay

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "projects" / "demo-ps1"
GAME = ROOT / "projects" / "demo-n64" / "original"
PS1 = consoles.get("ps")
LOAD = 0x80010000
OVERLAY_AT = 0x80100000  # above the program, where a game would load one


def _exe(body: bytes = bytes(4096), load: int = LOAD, marker: bytes = b"Sony Computer Entertainment Inc. for Europe area") -> bytes:
    header = bytearray(exe.HEADER)
    header[:8] = exe.MAGIC
    struct.pack_into("<4I", header, exe.HEADER_FIELDS, load, 0, load, len(body))
    header[0x4C:0x4C + len(marker)] = marker
    return bytes(header) + body


def test_a_program_says_where_it_loads_and_its_disc_names_it():
    program, info = exe.read_exe(_exe() + b"padding after the program", "SLES_123.45")
    assert len(program) == exe.HEADER + 4096 and info["load"] == LOAD
    assert (info["title"], info["region"]) == ("SLES-12345", "Europe")
    assert exe.read_exe(_exe())[1]["region"] == "Europe"  # no name: the header's own words
    with pytest.raises(RomError, match="header"):
        exe.read_exe(_exe(load=0x00300000))  # past its 2 MiB, even as a physical address
    with pytest.raises(RomError, match="header"):
        exe.read_exe(_exe(load=0x1F000000))  # the expansion port, not its RAM


def _words(*ws) -> bytes:
    return b"".join(w.to_bytes(4, "little") for w in ws)


@pytest.mark.parametrize("form", [0x00000000, 0xA0000000], ids=["physical", "uncached"])
def test_a_header_with_physical_or_uncached_addresses_loads_in_the_cached_segment(form):
    """#6917: a game's header gave t_addr 0x00010000 and pc0 0x000863fc, physical addresses for the same RAM. Its
    load, entry and $gp are read as the code uses them (KSEG0), and its bytes stay as on the disc."""
    raw = bytearray(_exe(bytes(0x80000)))
    struct.pack_into("<3I", raw, exe.HEADER_FIELDS, form | 0x000763FC, form | 0x000E4090, form | 0x00010000)
    program, info = exe.read_exe(bytes(raw), "SLUS_000.01")
    assert (info["load"], info["entrypoint"], info["gp"]) == (0x80010000, 0x800763FC, 0x800E4090)
    assert program == bytes(raw)  # the header as it was: a rebuild makes the same bytes
    assert exe.header(program)[:3] == (0x800763FC, 0x800E4090, 0x80010000)
    struct.pack_into("<I", raw, exe.HEADER_FIELDS + 4, 0)  # no $gp stays none
    assert exe.read_exe(bytes(raw))[1]["gp"] == 0


def test_a_physical_header_splits_at_its_cached_addresses(tmp_path):
    """#6917: splat took the main segment's address from the header's raw words (0x10000); the console gives splat's
    config the cached segment's, and the code is placed and $gp found from the entry as the code uses it."""
    from decompnet.consoles.ps1 import _place_text

    function = _words(0x27BDFFE0, 0xAFBF0018, 0x0C000000, 0x00000000, 0x8FBF0018, 0x03E00008, 0x27BD0020)
    body = _words(0x3C1C800E, 0x279C4090) + function * 40  # lui gp, 0x800E; addiu gp, gp, 0x4090
    raw = bytearray(_exe(body, load=0x00010000))
    program = bytes(raw)
    (tmp_path / "game.exe").write_bytes(program)
    PS1.splat_create_config(["create_config", "game.exe"], tmp_path, lambda *_: None)
    import yaml

    config = next(tmp_path.glob("*.yaml"))
    main = next(s for s in yaml.safe_load(config.read_text())["segments"] if isinstance(s, dict) and s.get("name") == "main")
    assert main["vram"] == LOAD
    assert (tmp_path / "game.exe").read_bytes() == program  # the program as it was
    _place_text(config, program, log=lambda *_: None)  # the entry (offset 0x800) is in the code: nothing moves
    assert next(s for s in yaml.safe_load(config.read_text())["segments"]
                if isinstance(s, dict) and s.get("name") == "main")["vram"] == LOAD
    from decompnet.rom.split import Segment

    assert PS1.find_gp(program, program, [Segment("main", exe.HEADER, len(program), LOAD)]) == 0x800E4090


def test_a_ps1_disc_is_the_ps1s_and_a_ps2_disc_the_ps2s(tmp_path):
    ps1 = _iso({"SYSTEM.CNF": b"BOOT = cdrom:\\SLUS_000.01;1\r\nTCB = 4\r\n", "SLUS_000.01": _exe()})
    ps2 = _iso({"SYSTEM.CNF": b"BOOT2 = cdrom0:\\SLUS_200.00;1\r\n", "SLUS_200.00": b"\x7fELF"})
    no_cnf = _iso({"PSX.EXE": _exe()})
    assert consoles.identify(ps1) is PS1 and consoles.identify(no_cnf) is PS1
    assert consoles.identify(ps2) is consoles.get("ps2")
    (tmp_path / "game.bin").write_bytes(ps1)  # read in place, as a disc of 700 MB is
    assert consoles.identify(tmp_path / "game.bin") is PS1
    picked = PS1.read_game(tmp_path / "game.bin")
    assert picked.info["game_code"] == "SLUS-00001" and picked.data[:8] == exe.MAGIC
    assert consoles.identify(_exe()) is PS1


def test_an_overlay_on_the_disc_is_placed_in_the_ps1s_ram():
    disc = _iso({"SYSTEM.CNF": b"BOOT = cdrom:\\MAIN.EXE;1\r\n", "MAIN.EXE": _exe(),
                 "BATTLE.BIN": bytes(64) + _overlay(OVERLAY_AT + 0x40, 40), "MUSIC.VAB": bytes(range(256)) * 32})
    picked = PS1.read_game(disc)
    assert [(name, at) for name, _, at, _ in picked.overlays] == [("battle", OVERLAY_AT)]


def test_a_loader_on_the_disc_leads_to_the_program_it_loads():
    """A disc can boot a loader (a logo, then `cdrom:\\GAME\\MAIN.EXE`): its own code is a few functions, and the
    game is the program it loads. That one is imported, named as the disc boots it."""
    loader = _exe(b"cdrom:\\GAME.EXE;1\0".ljust(4096, b"\0"))
    game = _exe(bytes(range(256)) * 64)
    disc = _iso({"SYSTEM.CNF": b"BOOT = cdrom:\\SLES_123.45;1\r\n", "SLES_123.45": loader, "GAME.EXE": game})
    picked = PS1.read_game(disc)
    assert picked.data == game and picked.info["program"] == "GAME.EXE"
    assert picked.info["game_code"] == "SLES-12345"
    plain = _iso({"SYSTEM.CNF": b"BOOT = cdrom:\\SLES_123.45;1\r\n", "SLES_123.45": game})
    assert PS1.read_game(plain).data == game and "program" not in PS1.read_game(plain).info


def test_the_code_is_found_where_its_returns_and_frames_are(tmp_path):
    """splat takes the first run of 33 varied instructions it can read for the start of the code: on a program that
    is mostly a picture (16-bit pixels read as loads) it put the code in the picture, and found one function. When
    its guess doesn't hold the entry point, .text is the clusters of returns, frames and BIOS stubs."""
    from decompnet.consoles.ps1 import _place_text

    words = lambda *ws: b"".join(w.to_bytes(4, "little") for w in ws)  # noqa: E731
    picture = words(0x80008000, 0x6F726463, 0x10101010) * 400  # pixels, and a stray frame-like word or none
    function = words(0x27BDFFE0, 0xAFBF0018, 0x0C000000, 0x00000000, 0x8FBF0018, 0x03E00008, 0x27BD0020)
    code = function * 8 + words(0x240A00A0, 0x01400008, 0x24090039)  # functions, then a BIOS stub
    body = picture + code + words(0x80060028, 0x80062AA8) * 8  # and a jump table
    program = bytearray(_exe(body))
    lo = exe.HEADER + len(picture)
    struct.pack_into("<I", program, exe.HEADER_FIELDS, LOAD + len(picture) + 4 * 7)  # the entry: the 2nd function
    assert exe.text_range(bytes(program)) == (lo, lo + len(code))
    config = tmp_path / "game.yaml"
    config.write_text("segments:\n- {name: header, type: header, start: 0}\n"
                      "- name: main\n  type: code\n  start: 0x800\n  vram: 0x80010000\n  subsegments:\n"
                      "  - [0x800, rodata, '800']\n  - [0x900, c, main]\n  - [0xA00, data, A00]\n"
                      f"- [{len(program):#x}]\n")
    _place_text(config, bytes(program), log=lambda *_: None)
    import yaml

    subs = yaml.safe_load(config.read_text())["segments"][1]["subsegments"]
    assert subs == [[0x800, "rodata", "800"], [lo, "c", "main"], [lo + len(code), "rodata", f"{lo + len(code):X}"]]
    _place_text(config, bytes(program), log=lambda *_: None)  # a guess that holds the entry point stays
    assert yaml.safe_load(config.read_text())["segments"][1]["subsegments"] == subs


def test_bios_calls_and_unknown_gte_are_set_aside_as_assembly():
    def code(*words):
        return struct.pack(f"<{len(words)}I", *words)

    puts = code(0x240A00B0, 0x01400008, 0x2409003F, 0)  # li t2, 0xB0; jr t2; li t1, 0x3F (puts)
    assert "BIOS" in PS1.asm_reason(puts)
    gte = code(0x4A180001, 0x03E00008, 0)  # RTPS; jr ra; nop
    assert PS1.asm_reason(gte) is None  # a fixed C intrinsic implements RTPS
    assert "GTE" in PS1.asm_reason(code(0x4A000000, 0x03E00008, 0))
    plain = code(0x00851021, 0x03E00008, 0)  # addu v0, a0, a1; jr ra; nop
    assert PS1.asm_reason(plain) is None


# ------------------------------------------------------------------------------------------------- the demo

needs_demo = pytest.mark.skipif(any(toolchains.installed(t) is None for t in PS1.demo_tools)
                                or not (ROOT / "projects" / "zlib-n64" / "original").exists(),
                                reason="needs gcc-2.7.2-psx, maspsx, binutils-mips and zlib to build the PS1 demo")
FUNCTIONS = ["clamp_s32", "abs_s32", "player_take_damage", "rng_next", "count_alive_entities", "entity_update_physics",
             "entity_default_hp", "entity_spawn", "add_score", "lerp", "checksum_save", "entity_collides", "game_tick"]
GLOBALS = ["g_player", "g_entities", "g_score", "g_frame_count", "g_rng_state"]
SOFT_FLOAT = ["__subsf3", "__mulsf3", "__addsf3"]


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    from decompnet.app.engine import RomNetwork

    key = DEMO / "build" / "demo.json"
    if not key.exists():
        subprocess.run([sys.executable, str(DEMO / "build.py")], check=True)
    built = json.loads(key.read_text())
    work = tmp_path_factory.mktemp("ps1")
    net = RomNetwork(work / "app.db", work)
    slug = net.import_rom(DEMO / "build" / built["game"], confirmed=True, log=lambda *_: None)
    return net, slug, built["symbols"]


@needs_demo
@pytest.mark.parametrize("toolchain", [compiler.id for compiler in PS1.compilers])
def test_every_ps1_compiler_compiles_and_is_judged(demo, toolchain):
    """Each compiler the console lists builds a demo function through the app's compile path, and the judge scores
    it: a PS1 game can have been built with any of them, so none may be listed without a working toolchain."""
    if toolchains.installed(toolchain) is None:
        pytest.skip(f"needs {toolchain}")
    from decompnet.forks import csource

    net, slug, symbols = demo
    address = symbols["clamp_s32"]
    pid = net.project_row(slug)["id"]
    row = net.store.one("SELECT name FROM functions WHERE project_id=? AND vram=?", pid, address)
    assert row is not None, "the demo's clamp_s32 isn't a function at its symbol's address"
    source = csource.get((GAME / "game.c").read_text(), "clamp_s32").replace("clamp_s32(", f"{row['name']}(", 1)
    agent, _ = net.local_agent(f"compiler-{toolchain}")
    said = net.try_compiler(agent, slug, row["name"], toolchain, source=source)
    assert "doesn't compile" not in said, said
    assert "MATCHES" in said or "not a match" in said, said


def test_the_earliest_ps1_compiler_assembles_its_division_check(tmp_path):
    """ASPSX 2.08's division check is `tge`, a MIPS II instruction: the compiler's assembler must accept it, or a
    game built with GCC 2.5.7 can't compile any C that divides."""
    if toolchains.installed("gcc-2.5.7-psx") is None:
        pytest.skip("needs gcc-2.5.7-psx")
    from decompnet.compiler import compile_source
    from decompnet.project import compiler_config

    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": "gcc-2.5.7-psx"}})
    result = compile_source(cfg, "", "int divide(int a, int b) { return a / b; }\n")
    assert result.ok, result.log


@needs_demo
def test_the_demo_imports_with_gp_and_its_compiler(demo):
    net, slug, _ = demo
    ov = net.overview(slug)
    assert ov["platform"] == "ps" and ov["compiler"]["toolchain"] == "gcc-2.7.2-psx" and ov["functions"] > 60
    assert "-G8" in ov["compiler"]["flags"]
    assert "WITHOUT" in net.get_context(slug)  # the $gp-relative globals advice


@needs_demo
def test_every_game_function_matches(demo):
    net, slug, syms = demo
    _match_game_functions(net, slug, syms)


def _match_game_functions(net, slug, syms):
    from decompnet.forks import csource

    agent, _ = net.local_agent("ps1-agent")
    header = (GAME / "game.h").read_text()
    header = "\n".join(line for line in header.splitlines() if not line.startswith("#include")
                       and not re.match(r"typedef \w+( \w+)? [su]\d+;|typedef \w+ f\d+;", line))
    header = re.sub(r"^extern (s32|u32) (g_\w+);", r"\1 \2;", header, flags=re.M)  # small globals: no extern
    assert net.edit_context(agent, slug, "", header, "the game's types").startswith("✅")
    table = net.symbols(net.project_row(slug)["id"])
    for name in FUNCTIONS + GLOBALS + SOFT_FLOAT:
        current, offset = table.name_at(syms[name])
        if offset:  # inside a bigger data symbol (globals next to each other): name the address itself
            current = f"D_{syms[name]:08X}"
        if current != name:
            net.rename_symbol(agent, slug, current, name)
            table = net.symbols(net.project_row(slug)["id"])
    source = (GAME / "game.c").read_text()
    scores = {name: net.attempt(agent, name, csource.get(source, name), slug)["score"] for name in FUNCTIONS}
    assert all(score == 0 for score in scores.values()), scores


OTHER_COMPILERS = ["gcc-2.5.7-psx", "gcc-2.6.0-psx", "gcc-2.7.2-cdk", "gcc-2.8.0-psx",
                   "gcc-2.91.66-psx", "gcc-2.95.2-psx"]


@pytest.mark.parametrize("toolchain", OTHER_COMPILERS)
def test_other_ps1_compilers_rebuild_and_match_the_game(toolchain, tmp_path):
    """Each compiler's own linked PS1 demo is the target: compiler changes must still reach the byte judge."""
    from decompnet.app.engine import RomNetwork

    needed = (toolchain, "maspsx", "binutils-mips")
    if any(toolchains.installed(t) is None for t in needed) or not (ROOT / "projects/zlib-n64/original").exists():
        pytest.skip(f"needs {toolchain}, PS1 tools and the demo's pinned zlib source")
    build = DEMO / "build" / toolchain
    if not (build / "demo.json").exists():
        subprocess.run([sys.executable, str(DEMO / "build.py"), toolchain], check=True)
    built = json.loads((build / "demo.json").read_text())
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(build / built["game"], confirmed=True, toolchain=toolchain, log=lambda *_: None)
    assert net.overview(slug)["compiler"]["toolchain"] == toolchain
    _match_game_functions(net, slug, built["symbols"])
    exported = net.export_rom(slug, log=lambda *_: None)
    assert exported["identical"], exported.get("log") or exported.get("detail")


def test_ps1_gcc_variants_keep_their_assembler_profiles():
    profiles = {"gcc-2.5.7-psx": "2.08", "gcc-2.6.0-psx": "2.34", "gcc-2.7.2-cdk": "2.67",
                "gcc-2.8.0-psx": "2.77", "gcc-2.91.66-psx": "2.81", "gcc-2.95.2-psx": "2.86"}
    choices = {c.id for c in PS1.compilers}
    for tid, version in profiles.items():
        tc = toolchains.get(tid)
        assert tid in choices and tc.arch == "mipsel" and not tc.proprietary
        assert tc.cmd[7] == version
        assert tc.parts_for("linux-x86_64")[0]["sha256"]


@pytest.mark.parametrize("toolchain", [*OTHER_COMPILERS, "gcc-2.6.3-psx", "gcc-2.7.2-psx", "gcc-2.8.1-psx"])
def test_ps1_variants_compile_cpp_methods(toolchain, tmp_path):
    from decompnet.compiler import compile_source
    from decompnet.project import compiler_config

    if any(toolchains.installed(t) is None for t in (toolchain, "maspsx", "binutils-mips")):
        pytest.skip(f"needs {toolchain} and its assembler tools")
    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": toolchain}})
    result = compile_source(cfg, "class Item { public: int value; int get(); };", "int Item::get() { return value; }")
    assert result.ok and result.language == "c++", result.log
