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
            and shutil.which("ld.lld") is not None)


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


@pytest.mark.parametrize("platform", ["n64", "ps2", "psp"])
def test_export_rebuilds_the_game(tmp_path, platform):
    if not _ready(platform):
        pytest.skip(f"needs the {platform} toolchain and binutils-mips")
    net, slug = _decompile(tmp_path, platform)
    out = net.export_rom(slug, log=lambda *_: None)
    assert out["identical"], out["log"]
    assert out["matched"] == len(matched(platform)) and not out["fallback"]
    tree = Path(out["path"])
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


def test_csource_without_removes_other_definitions_only():
    """#420: removing other functions from a batched source keeps declarations, pragma wrappers of the kept function,
    and calls/blocks inside the kept function's body."""
    source = (
        "int other(int x);\n"
        "int other(int x) {\n"
        "    return x + 1;\n"
        "}\n"
        "#pragma optimization_level 0\n"
        "int target(int x) {\n"
        "    while (other(x)) {\n"
        "        x--;\n"
        "    }\n"
        "    return x;\n"
        "}\n"
        "#pragma optimization_level reset\n"
        "int third(void) { return 0; }\n"
    )
    cleaned = csource.without(source, ["other", "third"])
    assert "int other(int x);" in cleaned
    assert "return x + 1;" not in cleaned
    assert "#pragma optimization_level 0\n" in cleaned
    assert "#pragma optimization_level reset\n" in cleaned
    assert "int third(void)" not in cleaned
    assert "int target(int x)" in cleaned
    assert "while (other(x))" in cleaned


def test_csource_without_leaves_pragmas_intact():
    """Removing a function strips only its definition and leaves every #pragma intact (including neighbour wrappers,
    GLOBAL_ASM stubs, and interleaved toggles such as scheduling on/off/reset)."""
    source = (
        "#pragma optimization_level 0\n"
        "int keep(void) { return 1; }\n"
        "#pragma optimization_level reset\n"
        "#pragma optimization_level 0\n"
        "int drop(void) { return 2; }\n"
        "#pragma optimization_level reset\n"
        '#pragma GLOBAL_ASM("asm/nonmatchings/main/next.s")\n'
        "\n"
        "#pragma optimization_level 0\n"
        "int after(void) { return 3; }\n"
        "#pragma optimization_level reset\n"
    )
    cleaned = csource.without(source, ["drop"])
    assert "int drop(void)" not in cleaned
    assert cleaned.count("#pragma optimization_level 0") == 3
    assert cleaned.count("#pragma optimization_level reset") == 3
    assert "int keep(void)" in cleaned
    assert "int after(void)" in cleaned
    assert '#pragma GLOBAL_ASM("asm/nonmatchings/main/next.s")' in cleaned

    unwrapped = (
        "#pragma optimization_level 0\n"
        "int keep(void) { return 1; }\n"
        "#pragma optimization_level reset\n"
        "int drop(void) { return 2; }\n"
        '#pragma GLOBAL_ASM("asm/nonmatchings/main/next.s")\n'
    )
    cleaned = csource.without(unwrapped, ["drop"])
    assert "int drop(void)" not in cleaned
    assert "#pragma optimization_level 0\nint keep(void) { return 1; }\n#pragma optimization_level reset\n" in cleaned
    assert '#pragma GLOBAL_ASM("asm/nonmatchings/main/next.s")' in cleaned

    blank_gap = (
        "int drop(void) { return 2; }\n"
        "\n"
        "#pragma optimization_level 0\n"
        "int after(void) { return 3; }\n"
        "#pragma optimization_level reset\n"
    )
    cleaned = csource.without(blank_gap, ["drop"])
    assert "int drop(void)" not in cleaned
    assert "#pragma optimization_level 0\nint after(void) { return 3; }\n#pragma optimization_level reset\n" in cleaned

    interleaved = (
        "#pragma scheduling on\n"
        "int drop(void) { return 1; }\n"
        "#pragma scheduling off\n"
        "int keep(void) { return 2; }\n"
        "#pragma scheduling reset\n"
    )
    assert csource.without(interleaved, ["drop"]) == (
        "#pragma scheduling on\n"
        "#pragma scheduling off\n"
        "int keep(void) { return 2; }\n"
        "#pragma scheduling reset\n"
    )


def test_csource_without_strips_removed_functions_leading_comment():
    """Removing a function from a batch must also strip its attached leading comment so it doesn't land on the next
    function, while leaving other functions' comments, blank-line-separated file headers, and #pragmas intact."""
    source = (
        "/* file header */\n"
        "\n"
        "/* first comment */\n"
        "int first(void) { return 1; }\n"
        "// second comment\n"
        "int second(void) { return 2; }\n"
    )
    only_second = csource.without(source, ["first"])
    assert "/* file header */" in only_second
    assert "first comment" not in only_second
    assert "int first(void)" not in only_second
    assert "// second comment\nint second(void) { return 2; }\n" in only_second

    only_first = csource.without(source, ["second"])
    assert "/* file header */" in only_first
    assert "second comment" not in only_first
    assert "int second(void)" not in only_first
    assert "/* first comment */\nint first(void) { return 1; }\n" in only_first

    wrapped = (
        "// keep comment\n"
        "#pragma optimization_level 0\n"
        "int keep(void) { return 1; }\n"
        "#pragma optimization_level reset\n"
        "#pragma optimization_level 0\n"
        "// drop comment\n"
        "int drop(void) { return 2; }\n"
        "#pragma optimization_level reset\n"
    )
    cleaned = csource.without(wrapped, ["drop"])
    assert "drop comment" not in cleaned
    assert "int drop(void)" not in cleaned
    assert (
        "// keep comment\n"
        "#pragma optimization_level 0\n"
        "int keep(void) { return 1; }\n"
        "#pragma optimization_level reset\n"
        "#pragma optimization_level 0\n"
        "#pragma optimization_level reset\n"
    ) == cleaned


def test_csource_without_keeps_shared_and_file_wide_pragmas():
    """Every #pragma stays intact when removing definitions: optimize/push wrappers, shared wrappers, and file-wide
    toggles all survive."""
    opt_wrapped = (
        '#pragma optimize("y", off)\n'
        "int keep(void) { return 1; }\n"
        '#pragma optimize("", on)\n'
        '#pragma optimize("y", off)\n'
        "int drop(void) { return 2; }\n"
        '#pragma optimize("", on)\n'
    )
    assert csource.without(opt_wrapped, ["drop"]) == (
        '#pragma optimize("y", off)\n'
        "int keep(void) { return 1; }\n"
        '#pragma optimize("", on)\n'
        '#pragma optimize("y", off)\n'
        '#pragma optimize("", on)\n'
    )

    sched_wrapped = (
        "#pragma cplusplus on\n"
        "#pragma push\n"
        "#pragma scheduling off\n"
        "int drop(void) { return 1; }\n"
        "#pragma pop\n"
        "#pragma push\n"
        "#pragma peephole off\n"
        "int keep(void) { return 2; }\n"
        "#pragma pop\n"
    )
    assert csource.without(sched_wrapped, ["drop"]) == (
        "#pragma cplusplus on\n"
        "#pragma push\n"
        "#pragma scheduling off\n"
        "#pragma pop\n"
        "#pragma push\n"
        "#pragma peephole off\n"
        "int keep(void) { return 2; }\n"
        "#pragma pop\n"
    )

    shared_opt = (
        "// applies to both\n"
        "#pragma optimization_level 0\n"
        "int drop(void) { return 1; }\n"
        "int keep(void) { return 2; }\n"
        "#pragma optimization_level reset\n"
    )
    assert csource.without(shared_opt, ["drop"]) == (
        "// applies to both\n"
        "#pragma optimization_level 0\n"
        "int keep(void) { return 2; }\n"
        "#pragma optimization_level reset\n"
    )
    assert csource.without(shared_opt, ["keep"]) == (
        "// applies to both\n"
        "#pragma optimization_level 0\n"
        "int drop(void) { return 1; }\n"
        "#pragma optimization_level reset\n"
    )
    assert csource.without(shared_opt, ["drop", "keep"]) == (
        "// applies to both\n"
        "#pragma optimization_level 0\n"
        "#pragma optimization_level reset\n"
    )

    file_wide = (
        "#pragma optimization_level 0\n"
        "int first(void) { return 1; }\n"
        "int second(void) { return 2; }\n"
    )
    assert csource.without(file_wide, ["first"]) == (
        "#pragma optimization_level 0\n"
        "int second(void) { return 2; }\n"
    )


def test_rom_attempt_many_strips_other_definitions(tmp_path, monkeypatch):
    """#420: batch compile_and_diff on a ROM project must judge and save each function with only its own definition,
    not the entire multi-function batch."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(DEMOS["n64"][0], confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("batcher")
    names = ["func_8000825C", "func_80008278", "func_80008298"]
    source = "\n".join(f"int {n}(void) {{ return {i}; }}" for i, n in enumerate(names))
    seen: list[tuple[str, str]] = []

    def fake_attempt(agent_, function, src, project=None):
        seen.append((function, src))
        return {"text": f"✅ MATCH! {function}", "score": 0, "matched": True}

    monkeypatch.setattr(net, "attempt", fake_attempt)
    out = net.attempt_many(agent, names, source, slug)
    assert out.startswith("3 of 3 matched.")
    assert [name for name, _ in seen] == names
    for name, src in seen:
        assert f"int {name}(void)" in src
        for other in names:
            if other != name:
                assert f"int {other}(void)" not in src


def _synthetic_rom_obj(funcs: list[tuple[str, bytes]]) -> bytes:
    """A big-endian MIPS ELF with one .text section defining `funcs` in order (no compiler needed)."""
    from .test_rom_jump_table import (
        SHF_ALLOC,
        SHF_EXECINSTR,
        SHT_PROGBITS,
        SHT_STRTAB,
        SHT_SYMTAB,
        STB_GLOBAL,
        STT_FUNC,
        _elf,
        _symbols,
    )

    code = bytearray()
    entries = []
    for name, body in funcs:
        entries.append((name, len(code), len(body), STB_GLOBAL, STT_FUNC, 1))
        code += body
    symtab, strtab = _symbols(">", entries)
    return _elf(">", [
        (".text", SHT_PROGBITS, SHF_ALLOC | SHF_EXECINSTR, 0, bytes(code), 0, 0),
        (".symtab", SHT_SYMTAB, 0, 0, symtab, 3, 1),
        (".strtab", SHT_STRTAB, 0, 0, strtab, 0, 0),
    ])


def test_export_rom_strips_extra_functions_from_matched_source(tmp_path, monkeypatch):
    """#420: a ROM project already matched with multi-function sources exports each matched function on its own (and
    doesn't leak auto-named symbols from stripped definitions into build.json)."""
    from types import SimpleNamespace

    from decompnet.rom import export, match
    from decompnet.rom.link import LinkResult

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(DEMOS["n64"][0], confirmed=True, log=lambda *_: None)
    pid = net.project_row(slug)["id"]
    a = net._function("func_8000825C", slug)
    b = net._function("func_80008278", slug)
    batched_a = "int func_8000825C(void) { return 1; }\nint func_80008278(void) { extern int D_80099990; return D_80099990; }\n"
    batched_b = "int func_8000825C(void) { return 1; }\nint func_80008278(void) { return 2; }\n"
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched', matched_source=? WHERE id=?", (batched_a, a["id"]))
        db.execute("UPDATE functions SET status='matched', matched_source=? WHERE id=?", (batched_b, b["id"]))

    def fake_compile(proj, header, source, row):
        defs = []
        for fn in (a, b):
            if f"int {fn['name']}(void)" in source:
                defs.append((fn["name"], fn["target"]))
        return SimpleNamespace(ok=bool(defs), obj=_synthetic_rom_obj(defs), language="c", log="")

    monkeypatch.setattr(net, "_compile", fake_compile)
    monkeypatch.setattr(match, "link", lambda obj, name, target, syms, read: LinkResult(object(), True, [], {}))
    real_run = subprocess.run

    def fake_run(argv, *args, **kwargs):
        if len(argv) >= 2 and argv[-1] == "build.py":
            return SimpleNamespace(returncode=0, stdout="identical\n", stderr="")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    out = net.export_rom(slug, log=lambda *_: None)
    assert out["identical"] and out["matched"] == 2 and not out["fallback"], out
    tree = Path(out["path"])
    src_a = (tree / "src" / "main" / "func_8000825C.c").read_text(encoding="utf-8")
    src_b = (tree / "src" / "main" / "func_80008278.c").read_text(encoding="utf-8")
    assert "func_8000825C" in src_a and "func_80008278" not in src_a
    assert "func_80008278" in src_b and "func_8000825C" not in src_b
    build_json = json.loads((tree / "build.json").read_text(encoding="utf-8"))
    assert "D_80099990" not in build_json["symbols"]
    assert pid is not None


def test_export_rom_falls_back_when_extra_functions_remain(tmp_path, monkeypatch):
    """#420: if a matched function's object still defines another function after stripping (e.g. a non-inlined
    helper), export keeps it as assembly instead of writing a multi-function .c that breaks the link."""
    from types import SimpleNamespace

    from decompnet.rom import export, match
    from decompnet.rom.link import LinkResult

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(DEMOS["n64"][0], confirmed=True, log=lambda *_: None)
    a = net._function("func_8000825C", slug)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched', matched_source=? WHERE id=?",
                   ("static int helper(void) { return 1; }\nint func_8000825C(void) { return helper(); }\n", a["id"]))

    def fake_compile(proj, header, source, row):
        if "static int helper" not in source:
            return SimpleNamespace(ok=False, obj=b"", language="c", log="undefined helper")
        return SimpleNamespace(ok=True, obj=_synthetic_rom_obj([("helper", b"\x03\xe0\x00\x08\x00\x00\x00\x00"),
                                                                (a["name"], a["target"])]), language="c", log="")

    monkeypatch.setattr(net, "_compile", fake_compile)
    monkeypatch.setattr(match, "link", lambda obj, name, target, syms, read: LinkResult(object(), True, [], {}))
    real_run = subprocess.run

    def fake_run(argv, *args, **kwargs):
        if len(argv) >= 2 and argv[-1] == "build.py":
            return SimpleNamespace(returncode=0, stdout="identical\n", stderr="")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(export.subprocess, "run", fake_run)
    out = net.export_rom(slug, log=lambda *_: None)
    assert out["matched"] == 0
    assert out["fallback"] == [("func_8000825C", "defines other functions too")]
    assert not (Path(out["path"]) / "src" / "main" / "func_8000825C.c").exists()
