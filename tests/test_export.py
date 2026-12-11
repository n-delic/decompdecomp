"""Exported projects rebuild the game byte for byte: the base for ports and mods.

For each homemade demo (N64, PlayStation 2, PSP), match the game's functions the way an agent would,
export the project, build it, then build it again from a clean tree (as from a fresh clone: only the sources and
your own copy of the game), and check that nothing made from the game would be committed.
"""

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import yaml
from elftools.elf.elffile import ELFFile

from decompnet import toolchains
from decompnet.app.engine import RomNetwork
from decompnet.forks import csource

ROOT = Path(__file__).resolve().parent.parent
GAME = ROOT / "projects" / "demo-n64" / "original"
FUNCTIONS = ["clamp_s32", "abs_s32", "player_take_damage", "rng_next", "count_alive_entities", "entity_update_physics",
             "entity_default_hp", "entity_spawn", "add_score", "lerp", "checksum_save", "entity_collides", "game_tick"]
DEMOS = {
    "n64": (ROOT / "src/decompnet/app/static/demo/demo-quest-64.z64", ROOT / "projects/demo-rom/build/demo-quest-64.elf",
            "gcc-2.7.2-kmc", ROOT / "projects/demo-rom/build.py"),
    "ps2": (ROOT / "projects/demo-ps2/build/SLUS_999.99", ROOT / "projects/demo-ps2/build/demoq_ps2.elf",
            "ee-gcc-2.96", ROOT / "projects/demo-ps2/build.py"),
    "psp": (ROOT / "projects/demo-psp/build/BOOT.BIN", ROOT / "projects/demo-psp/build/demoq_psp.elf",
            "psp-gcc-1.3.1", ROOT / "projects/demo-psp/build.py"),
}


def _ready(platform: str) -> bool:
    _, _, tc, _ = DEMOS[platform]
    return (toolchains.installed(tc) is not None and toolchains.installed("binutils-mips") is not None
            and shutil.which("ld.lld") is not None and shutil.which("llvm-objcopy") is not None)


# the demo's C that doesn't match on a platform as it is: PSP GCC schedules entity_spawn's call of entity_default_hp
# as the same file let it, which a function compiled alone can't see
NEAR_MISSES = {"psp": {"entity_spawn"}}


def _decompile(tmp: Path, platform: str, skip: tuple[str, ...] = ()):
    game, elf, _, build = DEMOS[platform]
    if not elf.exists() or not game.exists():
        subprocess.run([sys.executable, str(build)], check=True)
    net = RomNetwork(tmp / "app.db", tmp)
    slug = net.import_rom(game, confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("agent")
    syms = {s.name: s["st_value"] for s in ELFFile(open(elf, "rb")).get_section_by_name(".symtab").iter_symbols()}
    pid = net.project_row(slug)["id"]
    for name in FUNCTIONS:  # functions the splitter merged into the one before (after one that never returns)
        row = net.store.one("SELECT name, vram FROM functions WHERE project_id=? AND vram<=? AND vram+size>?",
                            pid, syms[name], syms[name])
        if row and row["vram"] != syms[name]:
            net.split_function(agent, slug, row["name"], f"0x{syms[name]:08X}", name)
    header = "\n".join(l for l in (GAME / "game.h").read_text().splitlines()
                       if not l.startswith("#include") and not re.match(r"typedef \w+( \w+)? [su]\d+;|typedef \w+ f\d+;", l))
    if platform != "n64":  # small globals are $gp-relative: tentative definitions, not extern
        header = re.sub(r"^extern (s32|u32) (g_\w+);", r"\1 \2;", header, flags=re.M)
    if platform == "psp":  # (consoles/psp/guides/psp.md: GCC found abs_s32 const in the game's file)
        header += "\ns32 abs_s32(s32 v) __attribute__((const));\n"
    assert net.edit_context(agent, slug, "", header, "the game's types").startswith("✅")
    table = net.symbols(pid)
    for name in FUNCTIONS + ["g_player", "g_entities", "g_score", "g_frame_count", "g_rng_state",
                             "__subsf3", "__mulsf3", "__addsf3", "__muldi3"]:
        if name in syms:
            current, offset = table.name_at(syms[name])
            if offset:
                current = f"D_{syms[name]:08X}"
            if current != name:
                net.rename_symbol(agent, slug, current, name)
                table = net.symbols(pid)
    source = (GAME / "game.c").read_text()
    for name in matched(platform, skip):
        assert net.attempt(agent, name, csource.get(source, name), slug)["matched"], name
    return net, slug


def matched(platform: str, skip: tuple[str, ...] = ()) -> list[str]:
    return [f for f in FUNCTIONS if f not in NEAR_MISSES.get(platform, ()) and f not in skip]


def test_export_uses_empty_header_for_missing_context():
    from decompnet.rom.export import _export_headers

    class Network:
        def _contexts(self, project_id, units):
            assert project_id == 7 and units == {'', 'level'}
            return {'': None, 'level': {'header': 'typedef int Level;'}}

    assert _export_headers(Network(), 7, {'level'}) == {'': '', 'level': 'typedef int Level;'}


def test_export_rejudges_a_saved_match_with_an_extra_function(tmp_path, monkeypatch):
    if not _ready('n64'):
        pytest.skip('needs the N64 compiler and binutils')
    from decompnet.app import mcp_gateway

    if program := mcp_gateway.built():
        monkeypatch.setenv('DECOMP_MCP_GATEWAY', str(program))
    net, slug = _decompile(tmp_path, 'n64', skip=('abs_s32',))
    agent, _ = net.local_agent('extra-function-test')
    body = csource.get((GAME / 'game.c').read_text(), 'abs_s32')
    source = body + '\ns32 unrelated_export_helper(s32 x) { return x + 7; }\n'
    assert net.attempt(agent, 'abs_s32', source, slug)['matched']
    out = net.export_rom(slug, log=lambda *_: None)
    assert out['identical'] and out['matched'] == len(matched('n64')) and not out['fallback']
    tree = Path(out['path'])
    manifest = json.loads((tree / 'build.json').read_text())
    fn = next(f for f in manifest['functions'] if f['name'] == 'abs_s32')
    assert fn['entry_only'] and 'unrelated_export_helper' in (tree / fn['c']).read_text()
    # An edited candidate must be recompiled and compared again; the stored target is never a fallback.
    src = tree / fn['c']
    text = src.read_text()
    assert '-v : v' in text
    src.write_text(text.replace('-v : v', '-v : v + 1'))
    result = subprocess.run([sys.executable, 'build.py', 'check', 'abs_s32'], cwd=tree, capture_output=True, text=True)
    assert result.returncode != 0


@pytest.mark.parametrize("platform", ["n64", "ps2", "psp"])
def test_export_rebuilds_the_game(tmp_path, platform):
    if not _ready(platform):
        pytest.skip(f"needs the {platform} toolchain and binutils-mips")
    net, slug = _decompile(tmp_path, platform)
    if platform == "n64":
        # Unnamed cartridge data segments receive hexadecimal names that can start with a digit. The generated
        # linker symbols must still parse; exercise the same case on the homemade demo's raw header segment.
        config = next(Path(net._project(slug)["root"]).glob("*.yaml"))
        contents = yaml.safe_load(config.read_text())
        contents["segments"][0]["name"] = "123"
        config.write_text(yaml.safe_dump(contents, sort_keys=False))
        # Startup code may refer to an import-time alias that is absent from the current symbol table.
        # The alias still has a fixed address in the original splat symbol file.
        with (Path(net._project(slug)["root"]) / "symbol_addrs.txt").open("a") as stream:
            stream.write("\nstartup_alias = 0x80000400; // type:func\n")
    events = []

    def log(_):
        pass

    log.progress = events.append
    out = net.export_rom(slug, log=log)
    assert out["identical"], out["log"]
    assert [event["step"] for event in events] == sorted(event["step"] for event in events)
    counts = [event for event in events if event["step"] == 4 and "total" in event]
    assert counts and counts[-1]["total"] > counts[-1]["done"] > 0
    assert out["matched"] == len(matched(platform)) and not out["fallback"]
    tree = Path(out["path"])
    readme = (tree / "README.md").read_text()
    assert "https://github.com/RetroReversing/decompdecomp" in readme
    assert "https://www.retroreversing.com/ai-assisted-n64-decompilation" in readme
    if platform == "n64":
        assert json.loads((tree / "build.json").read_text())["symbols"]["startup_alias"] == 0x80000400
    assert len(list((tree / "src").glob("*/*.c"))) == len(matched(platform))
    # the functions still in assembly are assembled a run at a time (a PSP game with its modules has 48,000), and
    # `build.py targets` gives each its own object, where objdiff.json looks for it
    runs = list((tree / "build" / "asm" / "runs").glob("*/*.o"))
    assert 0 < len(runs) < out["functions"] - out["matched"]
    assert subprocess.run([sys.executable, "build.py", "targets"], cwd=tree, capture_output=True).returncode == 0
    assert all((tree / u["target_path"]).exists() for u in json.loads((tree / "objdiff.json").read_text())["units"])

    # a fresh clone: no assembly, assets or build output, only the sources and your copy of the game
    for generated in ("asm", "assets", "build"):
        shutil.rmtree(tree / generated, ignore_errors=True)
    res = subprocess.run([sys.executable, "build.py"], cwd=tree, capture_output=True, text=True)
    assert "identical" in res.stdout, res.stdout + res.stderr

    # nothing made from the game would be committed
    if shutil.which("git"):
        subprocess.run(["git", "init", "-q"], cwd=tree, check=True)
        subprocess.run(["git", "add", "-A"], cwd=tree, check=True)
        files = subprocess.run(["git", "ls-files", "--cached"], cwd=tree, capture_output=True, text=True).stdout.split()
        assert not [f for f in files if f.startswith(("asm/", "assets/", "build/", "baserom"))], files
        assert "build.py" in files and "build.json" in files


def test_branches_into_another_function_and_data_named_by_its_address_link(tmp_path):
    """What a PSP game's export met (a CodeWarrior game with debug symbols, 270 functions matched): hand-written
    assembly that branches into another function (its SDK's deflate routine, cut in pieces), and a twin's C naming
    data by its address (D_088EA738) where the symbol has another name. Neither linked. On the PSP demo: a function
    split between a branch and its target, and a match that names g_entities by its address."""
    if not _ready("psp"):
        pytest.skip("needs the psp toolchain and binutils-mips")
    net, slug = _decompile(tmp_path, "psp", skip=("count_alive_entities",))
    agent, _ = net.local_agent("agent")
    pid = net.project_row(slug)["id"]
    entities = net.symbols(pid).resolve("g_entities")
    source = csource.get((GAME / "game.c").read_text(), "count_alive_entities").replace("g_entities", f"D_{entities:08X}")
    source = f"extern Entity D_{entities:08X}[MAX_ENTITIES];\n{source}"
    assert net.attempt(agent, "count_alive_entities", source, slug)["matched"]
    branch = re.compile(r"/\* \w+ ([0-9A-F]{8}) [0-9A-F]{8} \*/\s+b\w*\s.*\.L([0-9A-F]{8})")
    for fn in net.store.all("SELECT name, vram, size, asm FROM functions WHERE project_id=? AND status='open' "
                            "ORDER BY vram", pid):
        at = next((int(b, 16) + 8 for b, t in branch.findall(fn["asm"]) if int(t, 16) > int(b, 16) + 8), None)
        if at is not None and at < fn["vram"] + fn["size"]:
            assert net.split_function(agent, slug, fn["name"], f"0x{at:08X}").startswith("✅")
            break
    else:
        pytest.fail("no function of the demo branches forward")
    out = net.export_rom(slug, log=lambda *_: None)
    assert out["identical"], out["log"]


def test_check_records_a_function_written_outside(tmp_path):
    if not _ready("n64"):
        pytest.skip("needs the n64 toolchain and binutils-mips")
    net, slug = _decompile(tmp_path, "n64")
    tree = Path(net.export_rom(slug, log=lambda *_: None)["path"])
    py = lambda *a: subprocess.run([sys.executable, "build.py", *a], cwd=tree, capture_output=True, text=True)
    (tree / "src" / "main" / "lerp.c").unlink()  # back to assembly
    assert "identical" in py().stdout
    (tree / "src" / "main" / "lerp.c").write_text('#include "common.h"\n\nf32 lerp(f32 a, f32 b, f32 t) {\n    return a;\n}\n')
    assert "differs" in py().stdout
    assert py("check", "lerp").returncode == 1
    (tree / "src" / "main" / "lerp.c").write_text('#include "common.h"\n\n' + csource.get((GAME / "game.c").read_text(), "lerp"))
    assert py("check", "lerp").returncode == 0
    assert "identical" in py().stdout


def test_eight_byte_data_is_exported_as_the_words_it_is():
    """GNU as aligns a .double to 8 bytes from the start of its file, and a data file can start 4 bytes past such an
    address (a PSP game's module: every double in its .data was assembled 4 bytes late, and the export differed)."""
    from decompnet.arch.mips import raw_doubles
    from decompnet.consoles import get

    line = "    /* E6F30 08E27B00 AE0AA9BECFDE5A3F */ .double 0.00164003646445169292\n"
    assert raw_doubles(line, False) == "    /* E6F30 08E27B00 AE0AA9BECFDE5A3F */ .word 0xBEA90AAE, 0x3F5ADECF\n"
    assert get("psp").export_asm(line) == raw_doubles(line, False)
    big = "    /* 1F30 80027B00 3F5ADECFBEA90AAE */ .dword 0x3F5ADECFBEA90AAE\n"
    assert get("n64").export_asm(big) == "    /* 1F30 80027B00 3F5ADECFBEA90AAE */ .word 0x3F5ADECF, 0xBEA90AAE\n"
    assert raw_doubles("    /* 1F30 80027B00 3F800000 */ .float 1.0\n", True).endswith(".float 1.0\n")


def test_an_agents_own_include_of_context_h_names_the_exports_header():
    """#4: the judge offers the shared header as context.h; the export calls it common.h, so a matched function that
    included context.h itself didn't build in the export."""
    from decompnet.rom.export import exported_source

    text = exported_source("", "common_ovl.h", '#include "context.h"\n\nint f(void) { return 1; }')
    assert text == '#include "common_ovl.h"\n\n#include "common_ovl.h"\n\nint f(void) { return 1; }\n'
    assert "context.h" not in exported_source("", "common.h", '  # include "context.h"\nint g;')


def test_generated_address_references_link_across_objects(tmp_path):
    """Raw-data references and split local branch targets keep their encoded addresses; unknown names still fail."""
    import runpy

    if toolchains.installed("binutils-mips") is None:
        pytest.skip("needs pinned MIPS binutils")
    # Importing export_build normally reads a build.json next to its own source, so execute a private copy instead.
    from decompnet.rom import export

    shutil.copyfile(Path(export.__file__).with_name("export_build.py"), tmp_path / "build.py")
    config = {"image": "baserom.z64", "symbols": {}, "assembly": [{"obj": "first.o"}], "functions": [
        {"name": "first", "rom": 0, "vram": 0x80000000},
        {"name": "second", "rom": 16, "vram": 0x80000010}], "segments": [
        {"name": "code", "kind": "code", "start": 0, "end": 24, "vram": 0x80000000,
         "pieces": [], "bss": []}]}
    (tmp_path / "build.json").write_text(json.dumps(config))
    (tmp_path / "baserom.z64").write_bytes(bytes(24))
    sources = {
        "first": ".text\n.set noreorder\n.globl first\nfirst:\n"
                 "lui $8, %hi(D_80001000)\nlw $8, %lo(D_80001000)($8)\nb .L80000010\nnop\n",
        "second": ".text\n.set noreorder\n.globl second\nsecond:\n.L80000010:\njr $31\nnop\n"}
    assembler = str(toolchains.binary("binutils-mips").parent / "mips-ps2-decompals-as")
    linker = str(toolchains.binary("binutils-mips").parent / "mips-ps2-decompals-ld")
    for name, source in sources.items():
        (tmp_path / f"{name}.s").write_text(source)
        subprocess.run([assembler, "-EB", "-mips2", "-no-pad-sections", "-o", f"{name}.o", f"{name}.s"],
                       cwd=tmp_path, check=True, capture_output=True)
    script = runpy.run_path(str(tmp_path / "build.py"))
    text = script["linker_script"]({"second": "second.o"},
                                      [(0x80000000, 0, "first.o"), (0x80000010, 16, "second.o")], [])
    (tmp_path / "game.ld").write_text(text)
    linked = subprocess.run([linker, "-EB", "-T", "game.ld", "-o", "game.elf", "first.o", "second.o"],
                            cwd=tmp_path, capture_output=True, text=True)
    assert linked.returncode == 0, linked.stderr
    symbols = {s.name: s["st_value"] for s in ELFFile(open(tmp_path / "game.elf", "rb"))
               .get_section_by_name(".symtab").iter_symbols()}
    assert symbols["D_80001000"] == 0x80001000
    assert symbols[".L80000010"] == 0x80000010
    (tmp_path / "first.s").write_text(sources["first"].replace("D_80001000", "unknown_data"))
    subprocess.run([assembler, "-EB", "-mips2", "-no-pad-sections", "-o", "first.o", "first.s"],
                   cwd=tmp_path, check=True, capture_output=True)
    text = script["linker_script"]({"second": "second.o"},
                                      [(0x80000000, 0, "first.o"), (0x80000010, 16, "second.o")], [])
    (tmp_path / "game.ld").write_text(text)
    linked = subprocess.run([linker, "-EB", "-T", "game.ld", "-o", "game.elf", "first.o", "second.o"],
                            cwd=tmp_path, capture_output=True, text=True)
    assert linked.returncode != 0 and "unknown_data" in linked.stderr


def test_export_split_uses_bss_boundaries_when_a_sized_symbol_crosses_them(tmp_path):
    from decompnet.rom.export import _export_segments

    config = {
        'options': {'platform': 'n64', 'basename': 'demo', 'target_path': 'demo.z64',
                    'base_path': '.', 'create_bss_pads': True},
        'segments': [
            {'name': 'code', 'type': 'code', 'start': 0, 'vram': 0x80000000, 'bss_size': 0x10,
             'subsegments': [[0, 'asm', 'text'], {'type': 'bss', 'vram': 0x80000008}]},
            [8],
        ],
    }
    (tmp_path/'demo.z64').write_bytes(bytes.fromhex('03e0000800000000'))  # jr $ra, nop
    (tmp_path/'symbol_addrs.txt').write_text(
        'entry = 0x80000000; // type:func size:0x8\n'
        'overlapping = 0x80000010; // type:func size:0x10\n', encoding='utf-8')
    exported = _export_segments(config, [{'vram': 0x80000000, 'size': 8}])
    (tmp_path/'splat.yaml').write_text(yaml.safe_dump(exported), encoding='utf-8')

    result = subprocess.run([sys.executable, '-m', 'splat', 'split', 'splat.yaml'], cwd=tmp_path,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert config['options']['create_bss_pads'] is True
    assert exported['segments'] == config['segments']


def test_export_moves_data_boundary_past_known_function_tail():
    from decompnet.rom.export import _export_segments

    config = {'segments': [{'type': 'code', 'start': 0x100, 'vram': 0x80000000,
                            'subsegments': [[0x100, 'c', 'code'], [0x118, 'data', 'data'],
                                            {'type': 'bss', 'vram': 0x80000100}]}, [0x140]]}
    result = _export_segments(config, [{'vram': 0x80000010, 'size': 12}])
    assert result['segments'][0]['subsegments'][1][0] == 0x11c
    assert config['segments'][0]['subsegments'][1][0] == 0x118  # the project's config stays unchanged
    assert _export_segments(config, [{'vram': 0x80000010, 'size': 8}])['segments'] == config['segments']


@pytest.mark.parametrize('status', ['matched', 'open', 'asm', None])
def test_export_removes_source_cuts_inside_a_known_function(status):
    from decompnet.rom.export import _export_segments

    config = {'segments':[{'type':'code','start':0x100,'vram':0x80000000,
                           'subsegments':[[0x100,'c','first'],[0x104,'c','inside'],[0x120,'c','next']]}, [0x140]]}
    first = {'name':'first','vram':0x80000000,'rom_offset':0x100,'size':0x20,'status':status}
    result = _export_segments(config, [first])
    assert result['segments'][0]['subsegments'] == [[0x100,'c','first'],[0x120,'c','next']]
    assert len(config['segments'][0]['subsegments']) == 3
    other = {'name':'inside','vram':0x80000004,'rom_offset':0x104,'size':4,'status':'open'}
    assert _export_segments(config, [first, other])['segments'][0]['subsegments'] == config['segments'][0]['subsegments']


def test_export_anchors_both_entries_sharing_a_return():
    from decompnet.rom.export import _export_segments

    config = {'segments': [{'type': 'code', 'start': 0x100, 'vram': 0x80000000,
                            'subsegments': [[0x100, 'c', 'code'], [0x108, 'c', 'delay']]}, [0x140]]}
    rows = [{'name': 'first', 'rom_offset': 0x100, 'vram': 0x80000000, 'size': 8, 'status': 'open'},
            {'name': 'shared', 'rom_offset': 0x104, 'vram': 0x80000004, 'size': 8, 'status': 'open'}]
    subs = _export_segments(config, rows)['segments'][0]['subsegments']
    assert [(part[0], part[1]) for part in subs] == [(0x100, 'c'), (0x104, 'c'), (0x10c, 'c')]
    assert config['segments'][0]['subsegments'][1][0] == 0x108


def test_export_split_uses_its_generated_symbol_file():
    from decompnet.rom.export import _export_segments

    config = {'options': {'symbol_addrs_path': ['custom/game-symbols.txt']}, 'segments': [[0]]}
    result = _export_segments(config, [])
    assert result['options']['symbol_addrs_path'] == ['symbol_addrs.txt']
    assert config['options']['symbol_addrs_path'] == ['custom/game-symbols.txt']


def test_export_refuses_to_consume_an_entire_data_segment():
    from decompnet.rom.export import ExportError, _export_segments

    config = {'segments': [{'type': 'code', 'start': 0x100, 'vram': 0x80000000,
                            'subsegments': [[0x100, 'c', 'code'], {'start': 0x118, 'type': 'data'}]}, [0x11c]]}
    with pytest.raises(ExportError, match='review its boundaries'):
        _export_segments(config, [{'vram': 0x80000010, 'size': 12}])


def test_export_requires_a_single_constant_pool_base():
    from decompnet.rom.export import _section_bases
    assert _section_bases({'.rodata': {0: 0x80001008, 8: 0x80001010}}) == ({'.rodata': 0x80001008}, None)
    assert "isn't laid out" in _section_bases({'.rodata': {0: 0x80001000, 8: 0x80001018}})[1]
    assert _section_bases({}) == ({}, None)


def test_export_detects_extra_function_definitions():
    from decompnet.rom.export import _single_definition
    from tests.mips_elf_fixture import linked_object
    obj = linked_object('target', 0x80001000, bytes(8))
    assert _single_definition(obj, 'target')
    assert not _single_definition(obj, 'other')


def test_export_preserves_judged_constant_address_despite_object_alignment(tmp_path):
    import runpy

    if toolchains.installed("binutils-mips") is None:
        pytest.skip("needs binutils-mips")
    compiler_dir = toolchains.binary("binutils-mips").parent
    source = ".set noreorder\n.text\n.globl target\ntarget:\nlui $8, %hi(value)\nlw $2, %lo(value)($8)\njr $ra\nnop\n.section .rodata\n.balign 16\n.globl value\nvalue: .word 0x12345678\n"
    (tmp_path / "target.s").write_text(source)
    (tmp_path / "target.c").write_text("/* selected C, object assembled for this linker test */")
    (tmp_path / "original.bin").write_bytes(bytes(16))
    config = {"image": "original.bin", "functions": [{"name": "target", "c": "target.c", "own": {".rodata": 0x80001008}}],
              "segments": [{"name": "code", "kind": "code", "start": 0, "end": 16, "vram": 0x80000000,
                            "pieces": [], "bss": []}], "symbols": {}}
    (tmp_path / "build.json").write_text(json.dumps(config))
    shutil.copyfile(ROOT / "src/decompnet/rom/export_build.py", tmp_path / "build.py")
    script = runpy.run_path(str(tmp_path / "build.py"))
    subprocess.run([str(compiler_dir / "mips-ps2-decompals-as"), "-EB", "-mips2", "-o", "target.o", "target.s"],
                   cwd=tmp_path, capture_output=True, check=True)
    (tmp_path / "game.ld").write_text(script["linker_script"]({"target": "target.o"}, [(0x80000000, 0, "target.o")], []))
    subprocess.run([str(compiler_dir / "mips-ps2-decompals-ld"), "-EB", "-T", "game.ld", "-o", "game.elf", "target.o"],
                   cwd=tmp_path, capture_output=True, check=True)
    with (tmp_path / "game.elf").open('rb') as stream:
        elf = ELFFile(stream)
        symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
        assert symbols['value'] == 0x80001008
        assert elf.get_section_by_name('.code').data()[4:8] == bytes.fromhex('8D021008')
    # A saved candidate can define a neighbouring function too: it must not be exported into one slot.
    from decompnet.rom.export import _single_definition
    extra = source.replace("target:\n", ".type target, @function\ntarget:\n").replace(
        ".section .rodata", ".size target, .-target\n.section .rodata")
    extra += ".text\n.globl neighbour\n.type neighbour, @function\nneighbour:\njr $ra\nnop\n.size neighbour, .-neighbour\n"
    (tmp_path / "extra.s").write_text(extra)
    subprocess.run([str(compiler_dir / "mips-ps2-decompals-as"), "-EB", "-mips2", "-o", "extra.o", "extra.s"],
                   cwd=tmp_path, capture_output=True, check=True)
    assert not _single_definition((tmp_path / "extra.o").read_bytes(), "target")



@pytest.mark.parametrize('symbol',['target__4Mathi','_ZN4Math6targetEi'])
def test_cpp_single_definition_uses_judge_symbol_mapping(symbol):
    from decompnet.rom.export import _single_definition
    from tests.mips_elf_fixture import linked_object
    obj=linked_object(symbol,0x80001000,bytes(8))
    assert _single_definition(obj,'target')
    assert not _single_definition(obj,'unrelated')


def test_cpp_single_definition_ignores_stale_mangled_mdebug_entry(monkeypatch):
    from decompnet import elfobj
    from decompnet.rom.export import _single_definition
    from tests.mips_elf_fixture import linked_object
    obj=linked_object('target__FifT2',0x80001000,bytes(8))
    # Simulate MIPS .mdebug retaining the mangled name at the same (section, offset, size)
    # after unmangle() rewrites .strtab to the game name.
    monkeypatch.setattr(elfobj,'metadata_functions',lambda elf:{'target__FifT2':(1,0x80001000,8)})
    assert _single_definition(obj,'target')
    assert not _single_definition(obj,'unrelated')
    # A second hidden function at a distinct span in .mdebug must still be rejected.
    monkeypatch.setattr(elfobj,'metadata_functions',lambda elf:{'target__FifT2':(1,0x80001000,8),'helper':(1,0x80001008,8)})
    assert not _single_definition(obj,'target')


def test_cpp_overloads_are_not_hidden_by_export_name_mapping():
    import struct
    from io import BytesIO

    from decompnet.rom.export import _single_definition
    from tests.mips_elf_fixture import linked_object
    first,second='target__4Mathi','target__4Mathf'
    obj=bytearray(linked_object(first+'\0'+second,0x80001000,bytes(16)))
    elf=ELFFile(BytesIO(obj));symtab=elf.get_section_by_name('.symtab')
    symbols=bytearray(symtab.data())
    struct.pack_into('>I',symbols,16+8,8)  # first body occupies half the text section
    symbols+=struct.pack('>IIIBBH',len(first)+2,0x80001008,8,0x12,0,1)
    new_offset=len(obj);obj+=symbols
    section=elf['e_shoff']+2*elf['e_shentsize']  # point symtab at the extended table
    struct.pack_into('>II',obj,section+16,new_offset,len(symbols))
    assert not _single_definition(bytes(obj),'target')


def test_exported_build_reports_a_silent_linker_kill():
    import ast
    from types import SimpleNamespace

    from decompnet.rom import export

    # Exercise the generated script's real process-reporting functions without
    # importing its project-specific manifest or requiring a compiler in CI.
    tree=ast.parse(Path(export.__file__).with_name('export_build.py').read_text())
    functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in {'run','fail'}]
    scope={'sys':sys,'subprocess':SimpleNamespace(run=lambda *a,**k:SimpleNamespace(returncode=-9,stdout='',stderr='')),
           'ROOT':Path('.')}
    exec(compile(ast.Module(body=functions,type_ignores=[]),'export-build-test','exec'),scope)
    with pytest.raises(SystemExit,match='exited with -9'):
        scope['run'](['ld','-EB'])


@pytest.mark.parametrize('remote', [False, True])
def test_default_repository_is_rebuildable_and_reopens_all_progress(tmp_path, remote, monkeypatch):
    if not _ready('n64'):
        pytest.skip('needs the N64 toolchain and binutils-mips')
    from decompnet.app import repository_setup, saves
    from tests.test_repository_progress import git
    (tmp_path/'original-app').mkdir()
    net, slug = _decompile(tmp_path/'original-app', 'n64')
    before = net.overview(slug)['matched']
    state = repository_setup.run(net, slug, 'init', '', lambda *_: None)
    root = Path(state['root'])
    assert root.name == 'source' and state['rebuildable']
    git(root, 'config', 'user.name', 'Test')
    git(root, 'config', 'user.email', 'test@example.invalid')
    repository_setup.run(net, slug, 'checkpoint', '', lambda *_: None)
    tracked = git(root, 'ls-files').splitlines()
    assert {'build.py', 'build.json', 'splat.yaml', 'progress/decompdecomp.json'} <= set(tracked)
    assert not any(name.startswith(('baserom', 'asm/', 'assets/', 'build/')) for name in tracked)
    clone = tmp_path/'clone'
    git(tmp_path, 'clone', '-q', str(root), str(clone))
    build = json.loads((clone/'build.json').read_text())
    shutil.copyfile(root/build['image'], clone/build['image'])
    built = subprocess.run([sys.executable, 'build.py'], cwd=clone, capture_output=True, text=True)
    assert built.returncode == 0, built.stdout+built.stderr
    assert 'identical' in built.stdout
    reopened = RomNetwork(tmp_path/'reopened.db', tmp_path/'reopened')
    messages = []
    if remote:
        def local_clone(source, into, log):
            git(tmp_path, 'clone', '-q', str(root), str(into))
            return into
        monkeypatch.setattr(saves, 'fetch', local_clone)
    restored = saves.restore(reopened, 'https://example.invalid/game.git' if remote else str(clone), DEMOS['n64'][0], log=messages.append)
    assert reopened.overview(restored['slug'])['matched'] >= before, (restored, messages)
    restored_root = saves.build_checkout(saves.default_folder(reopened, restored['slug']))
    assert restored_root and (restored_root/'build.py').is_file()
    assert (restored_root/'.git').exists()
    assert git(restored_root, 'rev-parse', 'HEAD') == git(root, 'rev-parse', 'HEAD')


@pytest.mark.parametrize("platform", ["n64", "ps1", "ps2", "psp"])
@pytest.mark.parametrize("kind,mnemonic", [(16, "bltzal"), (17, "bgezal"), (18, "bltzall"), (19, "bgezall")])
def test_export_preserves_link_branches_with_ra_as_raw_words(platform, kind, mnemonic):
    from decompnet.consoles import get

    console = get(platform)
    order = "big" if console.big_endian else "little"
    word = (1 << 26) | (31 << 21) | (kind << 16) | 0xFFFE
    encoded = word.to_bytes(4, order).hex().upper()
    prefix = f"/* 000000 80001000 {encoded} */ "
    line = f"{prefix}{mnemonic} $ra, target\n"
    expected = f"{prefix}.word 0x{word:08X}\n"
    assert console.export_asm(line) == expected
    assert console.export_asm(expected) == expected
    valid = word & ~(31 << 21) | (4 << 21)
    valid_prefix = f"/* 000000 80001000 {valid.to_bytes(4, order).hex().upper()} */ "
    valid_line = f"{valid_prefix}{mnemonic} $a0, target\n"
    assert console.export_asm(valid_line) == valid_line


@pytest.mark.parametrize("platform", ["n64", "ps1", "ps2", "psp"])
def test_exported_ra_link_words_assemble_byte_exactly(tmp_path, platform):
    from decompnet.consoles import get

    if toolchains.installed("binutils-mips") is None:
        pytest.skip("needs pinned MIPS binutils")
    console = get(platform)
    order = "big" if console.big_endian else "little"
    words = [(1 << 26) | (31 << 21) | (kind << 16) | 0xFFFE for kind in (16, 17, 18, 19)]
    source = ".text\n.set noreorder\n" + "".join(
        f"/* {index * 4:06X} {0x80001000 + index * 4:08X} {word.to_bytes(4, order).hex()} */ "
        f"{mnemonic} $ra, target\n"
        for index, (word, mnemonic) in enumerate(zip(words, ("bltzal", "bgezal", "bltzall", "bgezall"))))
    (tmp_path / "raw.s").write_text(console.export_asm(source))
    assembler = toolchains.binary("binutils-mips").parent / "mips-ps2-decompals-as"
    subprocess.run([str(assembler), "-EB" if console.big_endian else "-EL", "-mips2",
                    "-no-pad-sections", "-o", "raw.o", "raw.s"], cwd=tmp_path, check=True, capture_output=True)
    with (tmp_path / "raw.o").open("rb") as obj:
        assert ELFFile(obj).get_section_by_name(".text").data() == b"".join(
            word.to_bytes(4, order) for word in words)


@pytest.mark.parametrize("platform", ["n64", "ps1", "ps2", "psp"])
def test_export_keeps_same_register_jalr_bytes(tmp_path, platform):
    from decompnet.consoles import get

    console = get(platform)
    order = "big" if console.big_endian else "little"
    words = (9, (4 << 21) | (4 << 11) | 9, (4 << 21) | (31 << 11) | 9)
    lines = [
        f"/* {i*4:06X} {0x80001000+i*4:08X} {word.to_bytes(4, order).hex()} */ jalr {args}"
        for i, (word, args) in enumerate(zip(words, ("$zero, $zero", "$a0, $a0", "$ra, $a0")))
    ]
    output = console.export_asm("\n".join(lines) + "\n")
    assert [line.split("*/ ")[1] for line in output.splitlines()] == [
        ".word 0x00000009", ".word 0x00802009", "jalr $ra, $a0"
    ]
    if toolchains.installed("binutils-mips") is None:
        return
    source = tmp_path / "raw.s"
    source.write_text(".text\n.set noreorder\n" + output)
    assembler = toolchains.binary("binutils-mips").parent / "mips-ps2-decompals-as"
    subprocess.run([str(assembler), "-EB" if console.big_endian else "-EL", "-mips2",
                    "-no-pad-sections", "-o", "raw.o", source.name], cwd=tmp_path, check=True, capture_output=True)
    with (tmp_path / "raw.o").open("rb") as obj:
        assert ELFFile(obj).get_section_by_name(".text").data() == b"".join(word.to_bytes(4, order) for word in words)


@pytest.mark.parametrize("mnemonic,word", [("movz", 0x0000000A), ("movn", 0x0200000B)])
def test_n64_export_preserves_words_that_decode_as_conditional_moves(mnemonic, word):
    from decompnet.consoles import get

    prefix = f"/* 000000 80001000 {word:08X} */ "
    assert get("n64").export_asm(f"{prefix}{mnemonic} $zero, $zero, $s0\n") == f"{prefix}.word 0x{word:08X}\n"



def test_assembly_naming_an_address_outside_the_game_links():
    """A game's data held the word 0x8C000000; splat named it func_8C000000 in the data's assembly without
    defining it, and the rebuildable export's link stopped on the undefined reference."""
    from decompnet.rom import export

    text = ".word func_8C000000\n.word D_80001000\nglabel D_80001000\n.word .L80001234\n"
    found = export._auto_addresses([text], {"D_80001000"})
    assert found["func_8C000000"] == 0x8C000000 and "D_80001000" not in found


def test_export_preserves_bss_extent_when_text_owns_its_labels(tmp_path):
    from decompnet.rom.export import remove_shadowed_bss

    data = tmp_path / 'asm' / 'data'
    text = tmp_path / 'asm' / 'nonmatchings'
    data.mkdir(parents=True)
    text.mkdir()
    (text / 'unit.s').write_text('dlabel target_label\n    nop\n    nop\n')
    bss = data / 'layout.bss.s'
    bss.write_text(
        'nonmatching target_label, 4\ndlabel target_label\n    .space 4\nenddlabel target_label\n'
        'glabel entry\n    .space 16\nenddlabel entry\n'
        'dlabel real_data\n    .space 8\nenddlabel real_data\n'
    )
    remove_shadowed_bss(tmp_path, [{'name': 'entry'}])
    assert bss.read_text() == '    .space 4\n    .space 16\ndlabel real_data\n    .space 8\nenddlabel real_data\n'


def test_export_symbols_use_rom_scopes_for_overlapping_banks():
    from decompnet.rom.export import ExportError, _symbol_lines

    class Symbols:
        by_name = {}

    class Network:
        def symbols(self, project):
            return Symbols()

    base=0x80001000
    rows=[dict(name='first',vram=base,size=8,rom_offset=0x100),
          dict(name='second',vram=base,size=12,rom_offset=0x200)]
    banks=[dict(name='bank_a',type='code',start=0x100,end=0x140,vram=base,exclusive_ram_id='slot'),
           dict(name='bank_b',type='code',start=0x200,end=0x240,vram=base,exclusive_ram_id='slot')]
    assert _symbol_lines(Network(),{'id':1},rows,segments=banks)==[
        'first = 0x80001000; // type:func size:0x8 rom:0x100 segment:bank_a',
        'second = 0x80001000; // type:func size:0xC rom:0x200 segment:bank_b',
    ]
    banks[0].pop('exclusive_ram_id')
    with pytest.raises(ExportError, match='first.*ROM offset 0x100.*Review its ROM-to-memory mapping'):
        _symbol_lines(Network(),{'id':1},rows,segments=banks)


def test_export_uses_the_current_function_address_when_a_stale_symbol_has_the_same_name():
    from types import SimpleNamespace

    from decompnet.rom.export import _symbol_lines

    stale = SimpleNamespace(name='moved_function', address=0x80002000)
    other = SimpleNamespace(name='other_data', address=0x80003000)
    class Symbols:
        by_name = {stale.name: stale, other.name: other}
        def name_at(self, address):
            return (next(s.name for s in self.by_name.values() if s.address == address),)
    class Network:
        def symbols(self, project):
            return Symbols()

    rows = [dict(name='moved_function', vram=0x80001000, rom_offset=0x100, size=8)]
    assert _symbol_lines(Network(), {'id': 1}, rows) == [
        'moved_function = 0x80001000; // type:func size:0x8', 'other_data = 0x80003000;']


def test_export_gap_objects_are_scoped_to_their_rom_bank(tmp_path):
    import runpy

    from decompnet.rom import export

    shutil.copyfile(Path(export.__file__).with_name('export_build.py'), tmp_path/'build.py')
    config={'image':'base.z64','as_flags':[], 'segments':[
        dict(name='first',kind='code',start=0,end=4,vram=0x80001000,pieces=[]),
        dict(name='second',kind='code',start=4,end=8,vram=0x80001000,pieces=[]),
    ]}
    (tmp_path/'build.json').write_text(json.dumps(config))
    (tmp_path/'base.z64').write_bytes(b'ABCDEFGH')
    script=runpy.run_path(str(tmp_path/'build.py'))
    fn=script['fill_gaps']
    fn.__globals__['run']=lambda command: None
    fn.__globals__['binutils']=lambda tool: tool
    gaps=fn([])
    assert gaps==[(0,0x80001000,'build/gaps/00000000_80001000.o'),
                  (4,0x80001000,'build/gaps/00000004_80001000.o')]
    assert '65, 66, 67, 68' in (tmp_path/'build/gaps/00000000_80001000.s').read_text()
    assert '69, 70, 71, 72' in (tmp_path/'build/gaps/00000004_80001000.s').read_text()


def test_overlapping_banks_link_to_separate_rom_offsets(tmp_path):
    import runpy

    from decompnet.rom import export

    if toolchains.installed('binutils-mips') is None:
        pytest.skip('needs pinned MIPS binutils')
    shutil.copyfile(Path(export.__file__).with_name('export_build.py'), tmp_path/'build.py')
    base=0x80001000
    functions=[dict(name='first',vram=base,rom=0),dict(name='second',vram=base,rom=8)]
    segments=[dict(name='bank_a',kind='code',start=0,end=8,vram=base,pieces=[],bss=[]),
              dict(name='bank_b',kind='code',start=8,end=16,vram=base,pieces=[],bss=[])]
    (tmp_path/'build.json').write_text(json.dumps(dict(image='base.z64',symbols={},functions=functions,segments=segments)))
    original=bytes.fromhex('03e0000824020001 03e0000824020002')
    (tmp_path/'base.z64').write_bytes(original)
    assembler=toolchains.binary('binutils-mips').parent/'mips-ps2-decompals-as'
    linker=toolchains.binary('binutils-mips').parent/'mips-ps2-decompals-ld'
    objcopy=toolchains.binary('binutils-mips').parent/'mips-ps2-decompals-objcopy'
    for name,value in [('first',1),('second',2)]:
        (tmp_path/f'{name}.s').write_text(f'.text\n.set noreorder\n.globl {name}\n{name}:\njr $31\nli $2,{value}\n')
        subprocess.run([str(assembler),'-EB','-mips2','-no-pad-sections','-o',f'{name}.o',f'{name}.s'],
                       cwd=tmp_path,check=True,capture_output=True)
    script=runpy.run_path(str(tmp_path/'build.py'))
    placed=[(base,0,'first.o'),(base,8,'second.o')]
    (tmp_path/'game.ld').write_text(script['linker_script']({'first':'first.o','second':'second.o'},placed,[]))
    subprocess.run([str(linker),'-EB','--no-check-sections','-T','game.ld','-o','game.elf','first.o','second.o'],
                   cwd=tmp_path,check=True,capture_output=True)
    subprocess.run([str(objcopy),'-O','binary','game.elf','game.z64'],cwd=tmp_path,check=True,capture_output=True)
    assert (tmp_path/'game.z64').read_bytes()==original


@pytest.mark.parametrize('scope', ['code_80001000', 'program_80001000', 'program_80001000_2',
                                   'code_80001000_A15F0'])
@pytest.mark.parametrize('kind', ['jtbl', 'D'])
def test_scoped_local_jump_table_can_be_referenced_from_another_object(tmp_path, scope, kind):
    import runpy

    from decompnet.rom import export

    if toolchains.installed('binutils-mips') is None:
        pytest.skip('needs pinned MIPS binutils')
    shutil.copyfile(Path(export.__file__).with_name('export_build.py'), tmp_path/'build.py')
    base = 0x80001000
    functions = [dict(name='first',vram=base,rom=0), dict(name='second',vram=base+8,rom=8)]
    segments = [dict(name='bank',kind='code',start=0,end=16,vram=base,pieces=[],bss=[])]
    (tmp_path/'build.json').write_text(json.dumps(dict(image='base.z64',symbols={},functions=functions,segments=segments)))
    (tmp_path/'base.z64').write_bytes(bytes(16))
    assembler = toolchains.binary('binutils-mips').parent/'mips-ps2-decompals-as'
    linker = toolchains.binary('binutils-mips').parent/'mips-ps2-decompals-ld'
    label = f'{kind}_80001000_{scope}'
    (tmp_path/'first.s').write_text(f'.text\n.set noreorder\n.globl first\nfirst:\n{label}:\njr $31\nnop\n')
    (tmp_path/'second.s').write_text(f'.text\n.set noreorder\n.globl second\nsecond:\nlui $2,%hi({label})\n'
                                    f'addiu $2,$2,%lo({label})\n')
    for name in ('first','second'):
        subprocess.run([str(assembler),'-EB','-mips2','-no-pad-sections','-o',f'{name}.o',f'{name}.s'],
                       cwd=tmp_path,check=True,capture_output=True)
    script = runpy.run_path(str(tmp_path/'build.py'))
    placed = [(base,0,'first.o'), (base+8,8,'second.o')]
    text = script['linker_script']({'first':'first.o','second':'second.o'},placed,[])
    assert f'PROVIDE("{label}" = 0x80001000);' in text
    (tmp_path/'game.ld').write_text(text)
    subprocess.run([str(linker),'-EB','-T','game.ld','-o','game.elf','first.o','second.o'],
                   cwd=tmp_path,check=True,capture_output=True)


def test_export_keeps_fallthrough_entries_separate():
    from decompnet.rom.export import _fallthrough_entries, _symbol_lines

    class Console:
        def boundary_reason(self, target):
            return 'falls through' if target == b'prefix' else None

    class Network:
        def symbols(self, project):
            return type('Symbols', (), {'by_name': {}})()

    rows = [dict(name='prefix', vram=0x80001000, rom_offset=0x100, size=4, target=b'prefix'),
            dict(name='entry', vram=0x80001004, rom_offset=0x104, size=8, target=b'return'),
            dict(name='other_bank', vram=0x8000100C, rom_offset=0x200, size=4, target=b'prefix')]
    unsized = _fallthrough_entries(rows, Console())
    assert unsized == {'prefix'}
    assert _symbol_lines(Network(), {'id': 1}, rows, unsized=unsized) == [
        'prefix = 0x80001000; // type:func',
        'entry = 0x80001004; // type:func size:0x8',
        'other_bank = 0x8000100C; // type:func size:0x4',
    ]


def test_unresolved_scoped_automatic_names_keep_their_address():
    from decompnet.rom.export import _auto_addresses

    text = 'lui $at, %hi(D_80028D68_code_80027AF0)\n.word func_80123400_code_80120000'
    assert _auto_addresses([text], set()) == {
        'D_80028D68_code_80027AF0': 0x80028D68,
        'func_80123400_code_80120000': 0x80123400,
    }
    assert _auto_addresses([text], {'D_80028D68_code_80027AF0'}) == {
        'func_80123400_code_80120000': 0x80123400,
    }
    assert _auto_addresses(['jal func_8026E0B4_\n.word func_8026A964_'], set()) == {
        'func_8026E0B4_': 0x8026E0B4, 'func_8026A964_': 0x8026A964,
    }
    assert _auto_addresses(['%hi(D_800A8130_code_8009B340_987A0)'], set()) == {
        'D_800A8130_code_8009B340_987A0': 0x800A8130,
    }


def test_nonmatching_data_block_is_not_an_entry_function():
    from decompnet.rom.export import _starts_with_data_label

    assert _starts_with_data_label('nonmatching func_80001000\n\ndlabel func_80001000\n.word 1\n', 'func_80001000')
    assert not _starts_with_data_label('nonmatching func_80001000\n\nglabel func_80001000\njr $ra\n', 'func_80001000')
    assert not _starts_with_data_label('dlabel other\n', 'func_80001000')


def test_export_resplits_a_known_entry_swallowed_by_splat(tmp_path):
    from decompnet.rom.export import _resplit_unemitted

    asm = tmp_path/'asm/nonmatchings/bank'
    asm.mkdir(parents=True)
    (asm/'first.s').write_text('glabel first\n/* 0 80001000 03E00008 */ jr $ra\n'
                               'alabel second\n/* 8 80001008 03E00008 */ jr $ra\n')
    image = bytes.fromhex('03e00008 00000000 03e00008 00000000')
    rows = [dict(name='first',vram=0x80001000,rom_offset=0,size=8,target=image[:8]),
            dict(name='second',vram=0x80001008,rom_offset=8,size=8,target=image[8:])]
    config = {'segments':[dict(name='bank',type='code',start=0,vram=0x80001000,
                               subsegments=[[0,'c','bank']]), [len(image)]]}
    cuts, present = _resplit_unemitted(config,tmp_path,rows,image)
    assert cuts == ['second']
    assert (0x80001000,0) in present
    assert config['segments'][0]['subsegments'] == [[0,'c','bank'], [8,'c','bank_export_8']]
    assert not _resplit_unemitted(config,tmp_path,rows,image)[0]
    config['segments'][0]['subsegments'].pop()
    rows[0]['size'] = 12  # shared or overlapping entries need boundary review
    assert not _resplit_unemitted(config,tmp_path,rows,image)[0]


def test_nonmatching_data_uses_the_assembly_preamble(tmp_path):
    import runpy

    from decompnet.rom import export

    shutil.copyfile(Path(export.__file__).with_name('export_build.py'), tmp_path/'build.py')
    entry = {'kind':'asm', 'src':'asm/nonmatchings/bank/data.s', 'obj':'build/asm/data.o', 'wrap':True}
    (tmp_path/'build.json').write_text(json.dumps({'assembly':[entry], 'functions':[], 'asm_preamble':'# preamble\n'}))
    script = runpy.run_path(str(tmp_path/'build.py'))
    objects, _, _ = script['objects']()
    assert objects == [('asm', 'build/wrap/build/asm/data.s', entry['obj'])]
    assert (tmp_path/objects[0][1]).read_text() == '# preamble\n.include "asm/nonmatchings/bank/data.s"\n'


def test_export_removes_foreign_bank_labels_only(tmp_path):
    from decompnet.rom.export import remove_foreign_bank_labels

    folder = tmp_path/'asm'/'nonmatchings'
    folder.mkdir(parents=True)
    source = folder/'bank.s'
    source.write_text('nonmatching entry\nalabel entry\n/* 000200 80001000 00000000 */ .word 0\n'
                      'nonmatching real\nglabel real\n/* 000204 80001004 03E00008 */ jr $ra\n')
    remove_foreign_bank_labels(tmp_path, [dict(name='entry', rom_offset=0x100),
                                          dict(name='real', rom_offset=0x204)])
    assert source.read_text() == ('/* 000200 80001000 00000000 */ .word 0\n'
                                  'nonmatching real\nglabel real\n/* 000204 80001004 03E00008 */ jr $ra\n')


def test_export_removes_a_foreign_entrys_matching_endlabel(tmp_path):
    from decompnet.rom.export import remove_foreign_bank_labels

    folder = tmp_path/'asm'/'nonmatchings'
    folder.mkdir(parents=True)
    source = folder/'bank.s'
    source.write_text('glabel foreign\n/* 000200 80001000 00000000 */ .word 0\nendlabel foreign\n'
                      'glabel own\n/* 000204 80001004 03E00008 */ jr $ra\nendlabel own\n')
    remove_foreign_bank_labels(tmp_path, [dict(name='foreign', rom_offset=0x100),
                                          dict(name='own', rom_offset=0x204)])
    assert source.read_text() == ('/* 000200 80001000 00000000 */ .word 0\n'
                                  'glabel own\n/* 000204 80001004 03E00008 */ jr $ra\nendlabel own\n')


def test_export_keeps_scoped_local_labels_only_in_their_rom_bank(tmp_path):
    from decompnet.rom.export import remove_foreign_bank_labels

    folder = tmp_path/'asm'/'nonmatchings'
    folder.mkdir(parents=True)
    source = folder/'bank.s'
    source.write_text('nonmatching .L80001004_code_80001000\nalabel .L80001004_code_80001000\n'
                      '/* 000204 80001004 00000000 */ .word 0\n'
                      'nonmatching .L80001004_code_80001000\nalabel .L80001004_code_80001000\n'
                      '/* 000104 80001004 00000000 */ .word 0\n')
    segments = [dict(type='code', name='code_80001000', start=0x100, end=0x110, vram=0x80001000)]
    remove_foreign_bank_labels(tmp_path, [], segments)
    assert source.read_text() == ('/* 000204 80001004 00000000 */ .word 0\n'
                                  'nonmatching .L80001004_code_80001000\nalabel .L80001004_code_80001000\n'
                                  '/* 000104 80001004 00000000 */ .word 0\n')


def test_export_removes_shadowed_data_labels_but_keeps_original_bytes(tmp_path):
    from decompnet.rom.export import remove_shadowed_bss

    data = tmp_path/'asm'/'data'
    text = tmp_path/'asm'/'nonmatchings'
    data.mkdir(parents=True)
    text.mkdir()
    (text/'unit.s').write_text('glabel entry\n    nop\n')
    source = data/'layout.data.s'
    source.write_text('nonmatching entry\nalabel entry\n    .word 7\ndlabel other\n    .word 9\n')
    remove_shadowed_bss(tmp_path, [{'name': 'entry'}])
    assert source.read_text() == '    .word 7\ndlabel other\n    .word 9\n'


@pytest.mark.parametrize("platform", ["n64", "ps1", "ps2", "psp"])
def test_export_keeps_backward_delay_slot_address_high(platform):
    """A loop's delay-slot HI16 uses the LO16 at its backwards branch target."""
    from decompnet.consoles import get

    console = get(platform)
    order = 'big' if console.big_endian else 'little'
    words = [0x8c22e79c, 0x1440fffe, 0x3c01800c]
    instructions = [
        'lw $v0, %lo(D_80057698 + (0x67104 & 0xFFFF))($at)',
        'bnez $v0, target',
        'lui $at, %hi(D_80057698 + 0x67104)',
    ]
    text = ''.join(f'/* {i * 4:06X} {0x80001000 + i * 4:08X} '
                   f'{word.to_bytes(4, order).hex()} */ {instruction}\n'
                   for i, (word, instruction) in enumerate(zip(words, instructions)))
    result = console.export_asm(text)
    assert '.word 0x3C01800C' in result
    assert console.export_asm(result) == result
    assert 'lui $at, %hi(D_80057698 + 0x67104)' in console.export_asm(text.replace('0x67104 &', '0x67105 &'))
    forward = text.replace(words[1].to_bytes(4, order).hex(), (0x14400001).to_bytes(4, order).hex())
    assert 'lui $at, %hi(D_80057698 + 0x67104)' in console.export_asm(forward)


def test_foreign_scoped_local_labels_are_not_exported_twice(tmp_path):
    from decompnet.rom.export import remove_foreign_bank_labels

    root = tmp_path / 'asm' / 'nonmatchings'
    foreign = root / 'code_80002000' / 'foreign.s'
    foreign.parent.mkdir(parents=True)
    foreign.write_text('nonmatching .L80001010_code_80001000\nalabel .L80001010_code_80001000\n/* 200 80001010 00000000 */ .word 0\n')
    own = root / 'code_80001000' / 'own.s'
    own.parent.mkdir(parents=True)
    own.write_text('nonmatching .L80001010_code_80001000\nalabel .L80001010_code_80001000\n/* 100 80001010 00000000 */ .word 0\n')
    remove_foreign_bank_labels(tmp_path, [])
    assert '.L80001010_code_80001000' not in foreign.read_text()
    assert 'alabel .L80001010_code_80001000' in own.read_text()
    assert '.word 0' in foreign.read_text()


@pytest.mark.parametrize(('platform', 'endian'), [('n64', 'big'), ('ps2', 'little'), ('ps1', 'little')])
def test_export_preserves_large_mips_relocation_addends(tmp_path, platform, endian):
    from decompnet.consoles import get

    if toolchains.installed('binutils-mips') is None:
        pytest.skip('needs pinned MIPS binutils')
    source = ('.text\n.set noreorder\n.globl entry\nentry:\n'
              'lui $22, %hi(D_800DD880 + 0x5A604)\n'
              'addiu $22, $22, %lo(D_800DD880 + (0x5A604 & 0xFFFF))\n')
    fixed = get(platform).export_asm(source)
    assert '%lo(D_800DD880 + 0x5A604)' in fixed
    (tmp_path/'entry.s').write_text(fixed)
    (tmp_path/'game.ld').write_text('D_800DD880 = 0x800DD880;\nSECTIONS { . = 0x80000000; .text : { *(.text) } }\n')
    tools = toolchains.binary('binutils-mips').parent
    flag = '-EB' if endian == 'big' else '-EL'
    subprocess.run([str(tools/'mips-ps2-decompals-as'), flag, '-mips2', '-o', 'entry.o', 'entry.s'],
                   cwd=tmp_path, check=True, capture_output=True)
    subprocess.run([str(tools/'mips-ps2-decompals-ld'), flag, '-T', 'game.ld', '-o', 'game.elf', 'entry.o'],
                   cwd=tmp_path, check=True, capture_output=True)
    with (tmp_path/'game.elf').open('rb') as stream:
        data = ELFFile(stream).get_section_by_name('.text').data()
    assert int.from_bytes(data[:4], endian) == 0x3C168013
    assert int.from_bytes(data[4:8], endian) == 0x26D67E84


def test_generated_resplit_cleanup_waits_for_directory_changes(tmp_path, monkeypatch):
    import errno

    from decompnet.rom import generated_cleanup as export

    folder = tmp_path / 'asm'
    folder.mkdir()
    (folder / 'new.s').write_text('generated')
    remove = export.shutil.rmtree
    attempts = []
    messages = []

    def changing(path):
        attempts.append(path)
        if len(attempts) == 1:
            raise OSError(errno.ENOTEMPTY, 'directory changed')
        remove(path)

    monkeypatch.setattr(export.shutil, 'rmtree', changing)
    monkeypatch.setattr(export.time, 'sleep', lambda _: None)
    export.clear_generated(folder, messages.append)
    assert len(attempts) == 2
    assert not folder.exists()
    assert len(messages) == 1


def test_generated_resplit_cleanup_stays_cancellable(tmp_path, monkeypatch):
    import errno

    from decompnet.rom import generated_cleanup as export

    class Log:
        checks = 0

        def __call__(self, _message):
            pass

        def check_cancel(self):
            self.checks += 1
            if self.checks == 2:
                raise RuntimeError('cancelled')

    def changing(_path):
        raise OSError(errno.ENOTEMPTY, 'directory changed')

    monkeypatch.setattr(export.shutil, 'rmtree', changing)
    monkeypatch.setattr(export.time, 'sleep', lambda _: None)
    with pytest.raises(RuntimeError, match='cancelled'):
        export.clear_generated(tmp_path / 'asm', Log())
