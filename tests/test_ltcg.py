"""Link-time code generation (LTCG): games built with /GL and /LTCG, judged through a harness link.

A /GL object holds the compiler's intermediate code, so the project links each unit with a driver and stand-ins into
a DLL with /LTCG (the template's tools/ltcg.py, by Visual C++'s linker), and tools/dll2coff.py cuts the
unit's functions back out into the object objdiff compares, with an address mapping check objdiff doesn't make. The
unit tests here run dll2coff on a hand-made DLL; others build a harness-mode project by ninja with compilers, wine
and wibo that write down what they were given (how the build runs its tools); the end-to-end tests import the LTCG
build of the Xbox demo (projects/demo-xbox, `build.py ltcg`), where the linker passes arguments in registers, and
run only where Visual C++, wibo, Ghidra and objdiff are installed.
"""

import ast
import importlib.util
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from decompnet import toolchains, wine
from decompnet.app.engine import RomNetwork
from decompnet.consoles.pc import scratch as scratch_pe
from decompnet.consoles.pc.scratch import DIR32, REL32
from decompnet.forks import ltcg, objdiff

TOOLS = scratch_pe.TEMPLATE / "tools"
DEMO = Path(__file__).resolve().parent.parent / "projects" / "demo-xbox"


def _tool(name: str):
    sys.path.insert(0, str(TOOLS))
    spec = importlib.util.spec_from_file_location(f"template_{name}", TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod



dll2coff = _tool("dll2coff")
template_ltcg = _tool("ltcg")


BASE = 0x10000000
# Ours (the harness DLL): F1 reads g_a twice and calls F2; F2 reads a D_ global and switches through a jump table.
F1 = bytes.fromhex("a1 00200010" "03 05 00200010" "e8 10000000" "c3")  # call: 0x1000100b + 5 + 0x10 = 0x10001020
F2 = bytes.fromhex("8b 0d 04200010" "ff 24 85 30100010" "c3" "c3" "90" "2d100010" "2e100010")
RELOC_SITES = [0x1001, 0x1007, 0x1022, 0x1029, 0x1030, 0x1034]
MAP = """ Address         Publics by Value              Rva+Base       Lib:Object

 0001:00000000       ?F1@@YAHXZ                 10001000 f   a.obj
 0001:00000020       ?F2@@YAHH@Z                10001020 f   a.obj
 0002:00000000       ?g_a@@3HA                  10002000     a.obj
 0002:00000004       _D_00030004                10002004     a.obj
"""


def _pe(sections: list[tuple[str, int, bytes]], relocs: list[int]) -> bytes:
    """A minimal PE32 DLL at BASE: the fields dll2coff reads, the sections, and a base relocation table (`relocs`:
    the relocated words' addresses relative to BASE)."""
    pages: dict[int, list[int]] = {}
    for r in relocs:
        pages.setdefault(r & ~0xFFF, []).append(r & 0xFFF)
    table = b""
    for page, offs in sorted(pages.items()):
        entries = b"".join(struct.pack("<H", 0x3000 | o) for o in offs) + (b"\0\0" if len(offs) % 2 else b"")
        table += struct.pack("<II", page, 8 + len(entries)) + entries
    sections = [*sections, (".reloc", 0x1000 * (len(sections) + 1), table)]
    count = len(sections)
    head = bytearray(0x400)
    head[:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, 0x40)
    head[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", head, 0x44, 0x14C, count, 0, 0, 0, 0xE0, 0x2102)
    opt = 0x58
    struct.pack_into("<H", head, opt, 0x10B)
    struct.pack_into("<I", head, opt + 28, BASE)
    struct.pack_into("<I", head, opt + 56, 0x1000 * (count + 1))
    struct.pack_into("<I", head, opt + 92, 16)
    struct.pack_into("<II", head, opt + 96 + 5 * 8, sections[-1][1], len(table))
    body = bytearray()
    for i, (name, rva, data) in enumerate(sections):
        raw = 0x400 + len(body)
        struct.pack_into("<8sIIII", head, opt + 0xE0 + 40 * i, name.encode(), len(data), rva, 0x200, raw)
        body += data.ljust(0x200, b"\0")
    return bytes(head) + bytes(body)


def _dll() -> bytes:
    text = F1 + b"\xcc" * (0x20 - len(F1)) + F2 + b"\xcc" * 8
    return _pe([(".text", 0x1000, text), (".data", 0x2000, bytes(8))], RELOC_SITES)


def _project(tmp_path: Path, second_global: int = 0x30000) -> tuple[Path, dict]:
    """The original (its bytes and functions.json, as scratch_pe would write them) and the harness DLL and map."""
    f1 = bytes.fromhex("a1 00000300" "03 05") + struct.pack("<I", second_global) + bytes.fromhex("e8 10000000 c3")
    f2 = bytes.fromhex("8b 0d 04000300" "ff 24 85 30100100" "c3" "c3" "90" "2d100100" "2e100100")
    exe = (f1 + b"\xcc" * (0x20 - len(f1)) + f2).ljust(0x40, b"\xcc")  # F1 at 0x11000, F2 at 0x11020
    (tmp_path / "game.bin").write_bytes(exe)
    info = {"exe": str(tmp_path / "game.bin"), "sha1": __import__("hashlib").sha1(exe).hexdigest(), "units": {"u": [
        {"name": "?F1@@YAHXZ", "addr": 0x11000, "offset": 0, "size": len(f1), "relocs": [
            [1, DIR32, "_D_00030000", 0], [7, DIR32, f"_D_{second_global:08X}", 0], [12, REL32, "?F2@@YAHH@Z", 0]]},
        {"name": "?F2@@YAHH@Z", "addr": 0x11020, "offset": 0x20, "size": 0x18, "relocs": [
            [2, DIR32, "_D_00030004", 0], [9, DIR32, None, 0x10], [0x10, DIR32, None, 0x0D], [0x14, DIR32, None, 0x0E]]},
    ]}}
    (tmp_path / "functions.json").write_text(json.dumps(info))
    (tmp_path / "u.dll").write_bytes(_dll())
    (tmp_path / "u.map").write_text(MAP)
    src = tmp_path / "u.cpp"
    src.write_text("// FUNCTION: 0x11000\nint F1()\n{ return 0; }\n\n// FUNCTION: 0x11020\nint F2(int x)\n{ return x; }\n")
    return src, info


def _run_dll2coff(tmp_path: Path, src: Path) -> tuple[bytes, dict]:
    out = tmp_path / "u.obj"
    subprocess.run([sys.executable, str(TOOLS / "dll2coff.py"), str(tmp_path / "functions.json"), "u",
                    str(tmp_path / "u.dll"), str(tmp_path / "u.map"), str(out), str(src)], check=True, cwd=tmp_path)
    return out.read_bytes(), json.loads(out.with_suffix(".ltcg.json").read_text())


def _coff(data: bytes) -> tuple[list[tuple[int, list[tuple[int, int, int]]]], list[str]]:
    """(sections: (size, [(offset, symbol index, type)]), symbol names) of a COFF object."""
    count, sym_at, nsyms = struct.unpack_from("<HxxxxII", data, 2)
    strings = sym_at + 18 * nsyms
    names = []
    for i in range(nsyms):
        raw = data[sym_at + 18 * i:sym_at + 18 * i + 8]
        if raw[:4] == b"\0\0\0\0":
            off = strings + struct.unpack_from("<I", raw, 4)[0]
            names.append(data[off:data.index(b"\0", off)].decode())
        else:
            names.append(raw.rstrip(b"\0").decode())
    sections = []
    for i in range(count):
        size, raw, rel_at, _, nrel = struct.unpack_from("<IIIIH", data, 20 + 40 * i + 16)
        sections.append((size, [struct.unpack_from("<IIH", data, rel_at + 10 * k) for k in range(nrel)]))
    return sections, names



def test_functions_are_cut_from_the_dll_by_their_annotations_with_the_originals_layout(tmp_path):
    src, _ = _project(tmp_path)
    data, report = _run_dll2coff(tmp_path, src)
    sections, names = _coff(data)
    # one section per function, from its symbol to the next less the int3 padding; the jump table stays inside F2
    assert [s for s, _ in sections] == [len(F1), 0x18]
    f1 = [(off, names[i], t) for off, i, t in sections[0][1]]
    assert f1 == [(1, "?g_a@@3HA", DIR32), (7, "?g_a@@3HA", DIR32), (12, "?F2@@YAHH@Z", REL32)]
    f2 = [(off, names[i], t) for off, i, t in sections[1][1]]
    # the table's address and its entries are labels inside the function, named as tools/delink.py names them
    assert f2 == [(2, "_D_00030004", DIR32), (9, "$L00011030", DIR32), (0x10, "$L0001102D", DIR32),
                  (0x14, "$L0001102E", DIR32)]
    assert names[:2] == ["?F1@@YAHXZ", "?F2@@YAHH@Z"]  # the original's symbols, so objdiff pairs them
    assert report["functions"]["?F1@@YAHXZ"]["conflicts"] == [] and report["functions"]["?F1@@YAHXZ"]["pairs"] == 3
    assert report["functions"]["?F2@@YAHH@Z"]["conflicts"] == [] and report["problems"] == []


def test_a_split_global_fails_the_address_mapping_check_objdiff_would_pass(tmp_path):
    # the original reads two globals where ours reads one twice: same instructions, different meaning
    src, _ = _project(tmp_path, second_global=0x30008)
    _, report = _run_dll2coff(tmp_path, src)
    assert report["functions"]["?F1@@YAHXZ"]["conflicts"] == ["yours 0x10002000 <- orig 0x30000 and 0x30008"]
    base = tmp_path / "u.obj"
    found = objdiff.mapping_conflicts(base, "?F1@@YAHXZ")
    assert [m.describe() for m in found] == ["yours 0x10002000 <- orig 0x30000 and 0x30008"]
    assert objdiff.mapping_conflicts(base, "?F2@@YAHH@Z") == []


def test_swapped_globals_keep_the_mapping_but_fail_the_data_check(tmp_path):
    # F2's D_ global names 0x30008 where the original reads 0x30004: one reference each, so the mapping is fine
    src, _ = _project(tmp_path)
    (tmp_path / "u.map").write_text(MAP.replace("_D_00030004", "_D_00030008"))
    _, report = _run_dll2coff(tmp_path, src)
    f2 = report["functions"]["?F2@@YAHH@Z"]
    assert f2["conflicts"] == [] and f2["data_checked"] == 1
    assert f2["data"] == ["+0x2: yours refers to _D_00030008 (0x30008) where the original refers to 0x30004"]
    found = objdiff.mapping_conflicts(tmp_path / "u.obj", "?F2@@YAHH@Z")
    assert [type(m) for m in found] == [objdiff.DataConflict]
    d = objdiff.FunctionDiff("?F2@@YAHH@Z", 100.0, [], 0, {}, [], {}, literals=found)
    assert not d.matched and "names another original address" in d.literals_note()
    assert d.why_not().endswith("refers to other globals or callees than the original")


def test_a_unit_joins_harness_mode_once_its_driver_defines_harness_entry(tmp_path):
    h = tmp_path / "harness"
    h.mkdir()
    (h / "u.drv.cpp").write_text(ltcg.DRIVER.format(unit="u"))
    (h / "u.standins.cpp").write_text('// HARNESS-LINK: d3d8ltcg.lib /d2:"-inlT56"\n')
    (h / "u2.drv.cpp").write_text("")
    driver, extras = template_ltcg.harness_files("u", h)
    assert extras == [h / "u.standins.cpp"]
    assert not template_ltcg.has_entry(driver)  # the skeleton's entry is commented out
    driver.write_text('extern "C" __declspec(dllexport) void HarnessEntry(int *p)\n{\n}\n')
    assert template_ltcg.has_entry(driver)
    assert template_ltcg.link_flags([driver, *extras]) == ["d3d8ltcg.lib", "/d2:-inlT56"]


def test_an_ltcg_project_gets_the_setting_and_a_driver_per_game_unit(tmp_path):
    shutil.copytree(TOOLS, tmp_path / "tools")

    class Fn:
        def __init__(self, addr):
            self.addr = addr

    ltcg.prepare(tmp_path, {"text_00011000": [Fn(0x11000)], "text_001D0000": [Fn(0x1D0000)]}, library={0x1D0000})
    assert "\nLTCG = True\n" in (tmp_path / "tools" / "configure.py").read_text()
    assert (tmp_path / "harness" / "text_00011000.drv.cpp").read_text().startswith("// Harness driver for")
    assert not (tmp_path / "harness" / "text_001D0000.drv.cpp").exists()  # the XDK's own code is set aside
    assert "/GL" not in ltcg.XBOX_CL_FLAGS and "/Ob1" in ltcg.XBOX_CL_FLAGS


def test_harness_files_build_with_ob1_and_an_8_0sp1_unit_uses_its_siblings_librarian(tmp_path):
    """The harness's files compile with /Ob1 (the game's own inlining setting replaced), or LTCG inlines the unit's
    functions into HarnessEntry; and the msvc2005 pack's 8.0SP1 archive has no lib.exe, so support.lib is built by
    another build of the same Visual C++ in the pack."""
    assert template_ltcg._harness_flags(["/nologo", "/O2", "/Ob2", "/GL"]) == ["/nologo", "/O2", "/Ob1", "/GL"]
    assert template_ltcg._harness_flags(["/nologo", "/O1"]) == ["/nologo", "/O1", "/Ob1", "/GL"]
    # a per-file /Ob (file_flags.json) is the project's own setting for that unit and stays; only a unit without one
    # gets /Ob1 (review of #413)
    assert template_ltcg._harness_flags(["/nologo", "/O2"], ["/Ob0"]) == ["/nologo", "/O2", "/Ob0", "/GL"]
    assert template_ltcg._harness_flags(["/nologo", "/O2", "/Ob2"], ["/Ob2"]) == ["/nologo", "/O2", "/Ob2", "/GL"]
    assert template_ltcg._harness_flags(["/nologo", "/O2"], ["/Oy-"]) == ["/nologo", "/O2", "/Oy-", "/Ob1", "/GL"]
    assert template_ltcg._harness_flags(["-O2", "-GL"], ["-GL"]) == ["-O2", "/Ob1", "/GL"]  # (cl takes - for / too)
    assert template_ltcg._harness_flags(["/O2", " /GL"], ["-GL "]) == ["/O2", "/Ob1", "/GL"]  # (spaces, as /Ob's)
    root = tmp_path / "msvc2005"
    (root / "8.0SP1/Bin").mkdir(parents=True)
    (root / "8.0/Bin").mkdir(parents=True)
    (root / "9.0/Bin").mkdir(parents=True)
    cl = root / "8.0SP1/Bin/cl.exe"
    cl.write_bytes(b"")
    (root / "8.0/Bin/lib.exe").write_bytes(b"")
    (root / "9.0/Bin/lib.exe").write_bytes(b"")
    assert template_ltcg._librarian(str(cl)) == root / "8.0/Bin/lib.exe"
    (root / "8.0SP1/Bin/lib.exe").write_bytes(b"")  # beside the compiler: that one
    assert template_ltcg._librarian(str(cl)) == root / "8.0SP1/Bin/lib.exe"


def test_tools_brought_up_to_date_keep_a_projects_ltcg_setting(tmp_path):
    root = tmp_path / "p"
    shutil.copytree(TOOLS.parent, root)
    cfg = root / "tools" / "configure.py"
    cfg.write_text(cfg.read_text().replace("\nLTCG = False\n", "\nLTCG = True\n"))
    (root / "tools" / "ltcg.py").unlink()  # (a project made before the harness tools)
    (root / "config" / "v").mkdir(parents=True)
    assert "tools/ltcg.py" in scratch_pe.write_tools(root, "v")
    assert "\nLTCG = True\n" in cfg.read_text()


# ----------------------------------------------------------------- how the harness build runs its tools

# a driver that defines its entry: its unit is built in harness mode
ENTRY_DRIVER = 'extern "C" __declspec(dllexport) void HarnessEntry(void)\n{\n}\n'


def test_a_harness_compile_goes_through_the_files_runner_as_a_plain_units_does(tmp_path, monkeypatch):
    """The ltcg_cc rule runs tools/compile.py with the runner configure.py gives the unit's version, the words a plain
    unit's cl rule gets (--wrapper, --wine, nothing on Windows). It put wibo in front of cl.exe for every version,
    whatever runs it, so a file Visual C++ 2017 compiled could never build in harness mode. compile.py gives the file
    its compiler's DLL folders itself when it builds, and doesn't rename the object (--no-rename): the harness links
    it with a driver and stand-ins that name the unit's functions as the sources do, and dll2coff finds them so in
    the link's map."""
    monkeypatch.chdir(tmp_path)
    runners = {"old": ["--wrapper", "/tools/wibo"], "new": ["--wine"], "cross": ["--wrapper", "/tools/wibo"],
               "win": []}
    linkers = {**runners, "cross": ["--wine"]}  # (what runs the linker may differ: 2010's cl.exe under wibo, not it)
    compilers = {"old": "/msvc/7.1/Bin/cl.exe", "new": "/msvc2015/14.16/Bin/cl.exe",
                 "cross": "/msvc2005/9.0/Bin/x86_amd64/cl.exe", "win": "C:\\VS\\VC\\bin\\cl.exe"}
    (tmp_path / "include").mkdir()
    (tmp_path / "src/auto").mkdir(parents=True)
    (tmp_path / "harness").mkdir()
    for unit in ("plain", *runners):
        (tmp_path / f"src/auto/{unit}.cpp").write_text("int f(void) { return 1; }\n")
        (tmp_path / f"harness/{unit}.drv.cpp").write_text(ltcg.DRIVER.format(unit=unit))  # (its entry commented out)
    for unit in runners:
        (tmp_path / f"harness/{unit}.drv.cpp").write_text(ENTRY_DRIVER)

    # the unit's per-file flags as configure.py's file_flags.json gives them: one carries an /Ob of its own
    per_file = {"new": ["/Ob0"], "cross": ["/Oy-"]}

    def compiler_of(source):
        unit = Path(source).stem
        return compilers[unit], [f"/packs/{unit}/Include"], ["/nologo", "/c", "/O2", "/Ob2"], per_file.get(unit, []), \
            runners[unit], linkers[unit]

    text = io.StringIO()
    done, files = template_ltcg.write_rules(_tool("ninja_syntax").Writer(text), units=["plain", *runners],
                                             source_of=lambda unit: f"src/auto/{unit}.cpp", build=Path("build/v"),
                                             config=Path("config/v/functions.json"), compiler_of=compiler_of,
                                             py="'/py thon'", headers=["include/common.h"])
    written = re.sub(r" \$\n *", " ", text.getvalue())  # (the writer wraps its lines)
    assert re.search(r"^rule ltcg_cc\n  command = (.*)$", written, re.M)[1] == (
        "'/py thon' tools/compile.py $runner --config config/v/functions.json $includes --output $out "
        "--source $in --no-rename --compiler \"$cl\" -- $flags")
    builds = {obj: dict(re.findall(r"^  (\w+) = (.*)$", variables, re.M))
              for obj, variables in re.findall(r"^build (\S+): ltcg_cc .*\n((?:  .*\n)*)", written, re.M)}
    objects = [f"build/v/ltcg/{u}/{i:02d}_{u}{'_drv' if i else ''}.obj" for u in runners for i in (0, 1)]
    assert sorted(builds) == sorted(objects)
    for unit, runner in (("old", "--wrapper /tools/wibo"), ("new", "--wine"), ("cross", "--wrapper /tools/wibo"),
                         ("win", "")):
        for i in (0, 1):  # the unit's source, then its driver
            build = builds[f"build/v/ltcg/{unit}/{i:02d}_{unit}{'_drv' if i else ''}.obj"]
            assert (build["cl"], build["runner"]) == (compilers[unit], runner)
            # harness/ before the compiler's own header folders, for a stand-in's headers
            assert build["includes"] == f"--include harness --include /packs/{unit}/Include"
            # /GL for the link, and /Ob1 in place of the game's inlining: with /Ob2 LTCG inlines the unit's functions
            # into HarnessEntry and nothing of them is left to compare; a unit whose per-file flags say /Ob keeps it
            kept = {"new": "/nologo /c /O2 /Ob0 /GL", "cross": "/nologo /c /O2 /Oy- /Ob1 /GL"}
            assert build["flags"] == kept.get(unit, "/nologo /c /O2 /Ob1 /GL")
    # the link through what runs the linker, whatever runs the compiler
    def link_runner(unit):
        return re.search(rf"^build build/v/ltcg/{unit}/{unit}\.dll .*\n(?:  .*\n)*?  runner = ?(.*)$", written, re.M)[1]

    assert re.search(r"^rule ltcg_link\n  command = (.*)$", written, re.M)[1].startswith(
        "'/py thon' tools/ltcg.py link $out $map.link.txt $runner -- \"$link\" /nologo /DLL ")
    assert {u: link_runner(u) for u in runners} == {
        "old": "--wrapper /tools/wibo", "new": "--wine", "cross": "--wine", "win": ""}
    # the compile's own code among what makes an object out of date, as the cl rule has
    assert written.count("| include/common.h tools/compile.py\n") == 8
    assert re.search(r"^rule ltcg_support\n  command = (.*)$", written, re.M)[1] == (
        "'/py thon' tools/ltcg.py support $out --cl \"$cl\" --lib \"$lib\" $runner")
    [support] = re.findall(r"^build build/v/ltcg/support.lib: ltcg_support .*\n((?:  .*\n)*)", written, re.M)
    assert dict(re.findall(r"^  (\w+) = (.*)$", support, re.M)) == {  # one for every unit, by the first unit's
        "cl": compilers["old"], "lib": str(Path("/msvc/7.1/Bin/lib.exe")), "runner": "--wrapper /tools/wibo"}
    # (where that unit's linker runs through wine, so does the librarian, whatever runs cl.exe)
    again = io.StringIO()
    template_ltcg.write_rules(_tool("ninja_syntax").Writer(again), units=["cross"],
                              source_of=lambda unit: f"src/auto/{unit}.cpp", build=Path("build/v"),
                              config=Path("config/v/functions.json"), compiler_of=compiler_of, py="py", headers=[])
    assert "  runner = --wrapper /tools/wibo --lib-wine\n" in again.getvalue()
    assert done == {f"src/auto/{u}.cpp" for u in runners}  # (plain's driver defines no entry: a plain unit)
    assert files == sorted(f"harness/{u}.drv.cpp" for u in ("plain", *runners))


@pytest.mark.skipif(sys.platform == "win32", reason="Windows runs every Visual C++ itself")
def test_a_harness_build_runs_each_file_through_its_own_runner_with_its_compilers_dll_folders(tmp_path, monkeypatch):
    """A harness-mode project configured and built by ninja, with compilers, wine and wibo that write down what they
    were given and make what was asked of them: every file compiles as a plain unit's does (tools/compile.py). A
    file Visual C++ 2017 compiled runs through wine, never wibo (which can't run it), with its paths as wine reads
    them; a cross-hosted cl.exe gets the folder of its mspdb*.dll on WINEPATH, and so do the linker and the librarian
    beside it (none of the three starts without it); Visual C++ 7.1's files compile and link under wibo with
    nothing added, as 2008's linker and librarian run there; support.lib is built the same ways, by the first unit's
    Visual C++; and names.py renames a plain unit's object only."""
    from decompnet.forks.project import ForkProject

    root = tmp_path / "Project with spaces ü"
    shutil.copytree(TOOLS, root / "tools")
    harness = ("cross", "old", "new")  # (the cross first: the first unit's Visual C++ builds support.lib)
    for unit in (*harness, "plain"):
        (root / f"src/auto/{unit}.cpp").parent.mkdir(parents=True, exist_ok=True)
        (root / f"src/auto/{unit}.cpp").write_text("int f(void) { return 1; }\n")
    (root / "harness").mkdir()
    for unit in harness:
        (root / f"harness/{unit}.drv.cpp").write_text(ENTRY_DRIVER)
    config = root / "config/TEST/functions.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"exe": "orig/test.exe", "units": {u: {} for u in (*harness, "plain")}}))
    config.with_name("file_compilers.json").write_text(json.dumps({
        "src/auto/cross.cpp": "9.0", "src/auto/new.cpp": "14.16", "src/auto/old.cpp": "7.1",
        "src/auto/plain.cpp": "7.1"}))
    (root / "include").mkdir()
    cfg = root / "tools/configure.py"
    cfg.write_text(cfg.read_text().replace("\nLTCG = False\n", "\nLTCG = True\n"))
    # what the build's last steps do isn't this test's: each leaves a mark
    (root / "tools/names.py").write_text(
        'import os, sys\n'
        'open(os.environ["DECOMP_TEST_NAMES"], "a").write(sys.argv[2] + "\\n")\n')
    (root / "tools/dll2coff.py").write_text(
        'import sys\nfrom pathlib import Path\nout = Path(sys.argv[5])\n'
        'out.parent.mkdir(parents=True, exist_ok=True)\nout.write_text("cut from the DLL")\n'
        'out.with_suffix(".ltcg.json").write_text("{}")\n')
    # the packs as decompdecomp installs them, a folder each: the one a version is in says whether wine runs it
    packs = tmp_path / "Compiler & tools"
    for pack, version, folder in (("msvc", "7.1", "Bin"), ("msvc2015", "14.16", "Bin"),
                                  ("msvc2005", "9.0", "Bin/x86_amd64")):
        for exe in ("cl.exe", "link.exe", "lib.exe"):
            (packs / pack / version / folder / exe).parent.mkdir(parents=True, exist_ok=True)
            (packs / pack / version / folder / exe).write_text("")
        (packs / pack / version / "Include").mkdir()
    (packs / "msvc2015/14.16/Bin/mspdb140.dll").write_text("")  # beside 2017's tools: nothing to look for elsewhere
    (packs / "msvc2005/9.0/Bin/mspdb80.dll").write_text("")  # the parent bin: not beside the cross tools
    # wine and wibo write down what they were given, then make what was asked of the program they ran
    fakes, prefix = tmp_path / "fake runners", tmp_path / "prefix ü"
    fakes.mkdir()
    for name in ("wine", "wibo", "wineserver"):
        (fakes / name).write_text('#!/usr/bin/env python3\nimport os, sys\nfrom pathlib import Path\n'
                                  f'with open({str(root / "ran.txt")!r}, "a") as f:\n'
                                  '    f.write(repr([Path(sys.argv[0]).name, os.environ.get("WINEPREFIX"), '
                                  'os.environ.get("WINEPATH"), *sys.argv[1:]]) + "\\n")\n'
                                  'program = Path(sys.argv[1]).name.lower()\n'
                                  'if program == "cl.exe":\n'
                                  '    out = next(a[3:] for a in sys.argv if a.startswith("/Fo"))\n'
                                  'elif program in ("link.exe", "lib.exe"):\n'
                                  '    out = next(a[5:] for a in sys.argv if a.lower().startswith("/out:"))\n'
                                  '    if program == "link.exe":\n'
                                  '        Path(next(a[5:] for a in sys.argv if a.lower().startswith("/map:"))'
                                  '.replace("\\\\", "/")).write_text("")\n'
                                  'else:\n'
                                  '    sys.exit(0)  # (wineserver: only asked to stay)\n'
                                  'out = Path(out.replace("\\\\", "/"))\n'
                                  'out.parent.mkdir(parents=True, exist_ok=True)\n'
                                  'out.write_text("made by " + program)\n')
        (fakes / name).chmod(0o755)
    for name, value in {"DECOMPNET_WINE": str(fakes / "wine"), "DECOMPNET_WINE_PREFIX": str(prefix),
                        "DECOMPNET_WINE_PACKS": str(packs / "msvc2015"),
                        "DECOMP_TEST_NAMES": str(root / "names.txt")}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("WINEPATH", raising=False)
    cross = packs / "msvc2005/9.0"
    subprocess.run([sys.executable, str(cfg), "TEST", "--msvc", str(packs / "msvc"), "--msvc", str(packs / "msvc2005"),
                    "--msvc", str(packs / "msvc2015"), "--wibo", str(fakes / "wibo"), "--own",
                    f"9.0=wibo,{cross / 'Bin/x86_amd64/cl.exe'},{cross / 'Include'}"], cwd=root, check=True,
                   capture_output=True, timeout=30)
    ok, output = ForkProject(root).run(["ninja", "all_source"], log=lambda _: None, timeout=120)
    assert ok, output

    # each line of the record: [who ran it, the wine prefix, WINEPATH, the program, its switches, the source last]
    def tool(r):
        return Path(r[3]).name.lower()

    def args(r):
        return r[4:]

    def switch(r, start):  # what the switch names, as a path
        return next(a[len(start):].replace("\\", "/") for a in args(r) if a.lower().startswith(start))

    def compiled(part):  # the compiles whose object has `part` in its path, in the order of their objects
        return sorted((r for r in ran if tool(r) == "cl.exe" and part in switch(r, "/fo")),
                      key=lambda r: switch(r, "/fo"))

    def z(path):  # as wine reads it
        return "Z:" + str(path).replace("/", "\\")

    ran = [ast.literal_eval(line) for line in (root / "ran.txt").read_text().splitlines()]
    assert ["wineserver", str(prefix), None, "-p600"] in ran
    new = compiled("/ltcg/new/")
    assert len(new) == 2 and {r[0] for r in new} == {"wine"} and {r[1] for r in new} == {str(prefix)}
    # every path as wine reads it: Z:\ for the compiler's headers, relative ones with backslashes
    assert [a for a in args(new[0]) if a.startswith("/I")] == [
        "/Iinclude", "/Iharness", "/I" + z(packs / "msvc2015/14.16/Include")]
    assert [switch(r, "/fo") for r in new] == ["build/TEST/ltcg/new/00_new.obj", "build/TEST/ltcg/new/01_new_drv.obj"]
    assert [args(r)[-1] for r in new] == ["src\\auto\\new.cpp", "harness\\new.drv.cpp"]
    old = compiled("/ltcg/old/")
    # under wibo as before, and nothing added to the environment
    assert len(old) == 2 and {r[0] for r in old} == {"wibo"} and {r[2] for r in old} == {None}
    # (configure.py looks for CL.EXE first: a Mac's disk finds cl.exe by that name)
    assert {r[3].lower() for r in old} == {str(packs / "msvc/7.1/Bin/cl.exe").lower()}
    cross_ran = compiled("/ltcg/cross/")
    assert len(cross_ran) == 2 and {r[0] for r in cross_ran} == {"wibo"}
    assert {r[2] for r in cross_ran} == {z(packs / "msvc2005/9.0/Bin")}
    stubs = compiled("/ltcg/support/")
    assert len(stubs) == len(template_ltcg.CRT_STUBS) and {r[0] for r in stubs} == {"wibo"}  # the first unit's
    assert {r[2] for r in stubs} == {z(packs / "msvc2005/9.0/Bin")}
    assert {r[3].lower() for r in stubs} == {str(cross / "Bin/x86_amd64/cl.exe").lower()}
    [lib] = [r for r in ran if tool(r) == "lib.exe"]
    assert lib[:3] == ["wibo", None, z(packs / "msvc2005/9.0/Bin")]
    assert lib[3].lower() == str(cross / "Bin/x86_amd64/lib.exe").lower()
    links = {switch(r, "/out:").split("/")[-2]: r for r in ran if tool(r) == "link.exe"}
    assert {unit: (r[0], r[2]) for unit, r in links.items()} == {
        "cross": ("wibo", z(packs / "msvc2005/9.0/Bin")), "old": ("wibo", None), "new": ("wine", None)}
    assert (root / "build/TEST/src/auto/new.obj").read_text() == "cut from the DLL"
    [plain] = compiled("/src/auto/plain")
    assert plain[0] == "wibo" and plain[2] is None
    # (names.py ran for the plain unit's object alone: a harness object keeps the names the sources gave it)
    assert (root / "names.txt").read_text().splitlines() == ["build/TEST/src/auto/plain.obj"]


def test_on_windows_a_harness_builds_tools_get_their_dll_folders_on_the_path(tmp_path, monkeypatch):
    """Windows runs cl.exe, link.exe and lib.exe by itself, and looks for their DLLs on PATH, not WINEPATH (compile.py's
    _with_dll_dirs, told here it's Windows). A harness compile through compile.py, and the environment ltcg.py gives
    the linker and the librarian, have a cross-hosted copy's mspdb*.dll folder at the front of PATH; and the compile
    is the one program it runs: names.py's run isn't made."""
    compile_py = template_ltcg.compiler_runner
    # (the layout of test_kits.py's test_a_cross_hosted_cl_puts_its_mspdb_folder_and_common7_on_the_path)
    bin_, ide = tmp_path / "VC" / "bin", tmp_path / "Common7" / "IDE"
    (bin_ / "x86_amd64").mkdir(parents=True)
    ide.mkdir(parents=True)
    for exe in ("cl.exe", "link.exe", "lib.exe"):
        (bin_ / "x86_amd64" / exe).write_bytes(b"")
    (bin_ / "mspdb80.dll").write_bytes(b"")  # mspdb is in the parent bin, not beside the cross tools
    monkeypatch.setattr(compile_py, "_with_dll_dirs", partial(compile_py._with_dll_dirs, platform="win32"))
    ran = []

    def run(cmd, **kwargs):
        ran.append((cmd, kwargs.get("env")))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(compile_py, "subprocess", SimpleNamespace(run=run, DEVNULL=subprocess.DEVNULL))
    monkeypatch.chdir(tmp_path)
    cl, include = str(bin_ / "x86_amd64" / "cl.exe"), str(tmp_path / "VC/include")
    monkeypatch.setattr(sys, "argv", ["compile.py", "--compiler", cl, "--include", include, "--config", "unused.json",
                                      "--output", "build/o.obj", "--source", "f.c", "--no-rename", "--", "/c", "/GL"])
    assert compile_py.main() == 0
    path = f"{bin_};{ide};{os.environ.get('PATH', '')}"
    assert ran == [([cl, "/c", "/GL", "/Iinclude", f"/I{include}", "/Fobuild/o.obj", "f.c"],
                   {**os.environ, "PATH": path})]

    env = template_ltcg._env_for(str(bin_ / "x86_amd64" / "link.exe"), None)
    assert env == {**os.environ, "PATH": path}
    assert template_ltcg._env_for(str(bin_ / "x86_amd64" / "lib.exe"), None) == env
    (bin_ / "x86_amd64" / "mspdb80.dll").write_bytes(b"")  # beside the tools now: the build's own environment
    assert template_ltcg._env_for(str(bin_ / "x86_amd64" / "link.exe"), None) is None


@pytest.mark.skipif(sys.platform == "win32", reason="Windows runs every Visual C++ itself")
def test_where_the_packs_are_the_cross_cl_and_the_2017_cl_build_through_the_harness_rules(tmp_path, monkeypatch):
    """For real: tools/compile.py --no-rename, the ltcg_cc rule's command, compiles a file with /GL by the 2008
    x86_amd64 cross cl.exe under wibo, which can't load the mspdb80.dll of its parent bin unless that folder is on
    WINEPATH, and by Visual C++ 2017 through wine, which wibo can't run (the rule ran every compiler under wibo, with
    no folder added); each object then links through the same runner, and the cross copy's linker needs the folder as
    its compiler does. Skips without the packs, or without wine for the 2017 half."""
    monkeypatch.chdir(tmp_path)
    packs, made = toolchains.root(), False
    wibo = toolchains.path("wibo") / "wibo" if toolchains.installed("wibo") is not None else None
    wine_bin = wine.find() or shutil.which("wine")

    def compiled(name, cl: Path, include: Path, *runner: str) -> tuple[bool, str]:
        """Whether compile.py, run as the rule runs it, makes `name`.obj from `name`.c with `cl`, and what it said."""
        (tmp_path / f"{name}.c").write_text("int f(void) { return 0; }\n")
        (tmp_path / f"{name}.obj").unlink(missing_ok=True)
        done = subprocess.run([sys.executable, str(TOOLS / "compile.py"), *runner, "--compiler", str(cl), "--include",
                               str(include), "--config", "unused.json", "--output", f"{name}.obj",
                               "--source", f"{name}.c", "--no-rename", "--", "/c", "/GL"], cwd=tmp_path,
                              capture_output=True, text=True, errors="replace", timeout=300)
        return done.returncode == 0 and (tmp_path / f"{name}.obj").is_file(), done.stdout + done.stderr

    def linked(name, link: Path, **runner) -> int:
        """tools/ltcg.py's link step on `name`.obj: 0 when it made the DLL."""
        dll, mapf = f"{name}.dll", f"{name}.map"
        return template_ltcg.link(dll, f"{name}.link.txt",
                                  [str(link), *template_ltcg.LINK_FLAGS, f"/MAP:{mapf}", f"/OUT:{dll}", f"{name}.obj"],
                                  **runner)

    if wibo is not None and wibo.is_file():  # (a compiler of the user's own: configure.py's --own)
        cross = packs / "msvc2005/9.0"
        if (cross / "Bin/x86_amd64/cl.exe").is_file():
            made = True
            ok, said = compiled("x", cross / "Bin/x86_amd64/cl.exe", cross / "Include", "--wrapper", str(wibo))
            assert ok, said
            assert linked("x", cross / "Bin/x86_amd64/link.exe", wrapper=str(wibo)) == 0
    newer = packs / "msvc2015/14.16"
    if wine_bin and (newer / "Bin/cl.exe").is_file():
        made = True
        monkeypatch.setenv("DECOMPNET_WINE", wine_bin)
        monkeypatch.setenv("DECOMPNET_WINE_PREFIX", str(tmp_path / "prefix"))  # (the test's own: wine makes it)
        ok, said = compiled("f", newer / "Bin/cl.exe", newer / "Include", "--wine")
        assert ok, said
        assert linked("f", newer / "Bin/link.exe", wine=True) == 0
    if not made:
        pytest.skip("needs Visual C++ 2008's x86_amd64 cross compiler (the msvc2005 pack) with wibo, or Visual C++ "
                    "2017 (the msvc2015 pack) with wine")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows runs every Visual C++ itself")
def test_wibo_runs_the_linkers_of_visual_cpp_2002_to_2008_and_wine_the_rest(tmp_path, monkeypatch):
    """configure.py's linker_runner is a fixed list: a pack's 7.0 to 9.0SP1, the user's own copies of 13.x to 15.x and
    an XDK's go through wibo; 2010 (its cl.exe under wibo all the same), 2015 and newer, and a copy whose tools are
    64-bit programs (runner wine) go through wine; on Windows nothing runs them."""
    shutil.copytree(TOOLS, tmp_path / "p/tools")
    own = {"own-13.10.6030": "wibo", "own-14.0.50727": "wibo", "own-14.0.50727.762": "wibo", "own-15.0.30729": "wibo",
           "own-16.0.40219": "wibo", "own-19.44.35229": "wine", "own-15.0.21022-x64": "wine", "own-12.0.8804": "wibo",
           "xdk-3911": "wibo"}
    monkeypatch.chdir(tmp_path)  # (configure.py goes to its project's folder: back here at the end)
    monkeypatch.delenv("DECOMPNET_WINE_PACKS", raising=False)
    monkeypatch.setattr(sys, "argv", ["configure.py", "TEST", "--wibo", "/x/wibo",
                                      *(a for v, r in own.items() for a in ("--own", f"{v}={r},/x/cl.exe"))])
    monkeypatch.syspath_prepend(str(TOOLS))
    spec = importlib.util.spec_from_file_location("template_configure", tmp_path / "p/tools/configure.py")
    configure = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(configure)
    by_wibo = [*("7.0 7.1 8.0 8.0SP1 9.0 9.0SP1".split()), "own-13.10.6030", "own-14.0.50727", "own-14.0.50727.762",
               "own-15.0.30729", "xdk-3911"]
    by_wine = ["6.0", "10.0", "10.0SP1", "14.16", "own-12.0.8804", "own-16.0.40219", "own-19.44.35229",
               "own-15.0.21022-x64"]
    assert {v: configure.linker_runner(v) for v in (*by_wibo, *by_wine)} == {
        **dict.fromkeys(by_wibo, ["--wrapper", "/x/wibo"]), **dict.fromkeys(by_wine, ["--wine"])}
    assert configure.runner("10.0SP1") == ["--wrapper", "/x/wibo"]
    monkeypatch.setattr(sys, "platform", "win32")
    assert {tuple(configure.linker_runner(v)) for v in (*by_wibo, *by_wine)} == {()}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows runs every Visual C++ itself")
@pytest.mark.parametrize("version", ["7.0", "7.1", "8.0", "8.0SP1", "9.0", "9.0SP1", "10.0SP1"])
def test_each_packs_linker_makes_a_harness_dll_through_its_runner(tmp_path, monkeypatch, version):
    """For real, by the steps the build's rules run: support.lib, then a /GL unit, its driver and a function nothing
    defines, linked with /LTCG. wibo does it with no wine to be found for 2002 to 2008, so a later wibo that breaks one
    fails here, and where wine is, its DLL, map and messages are the same; 2010 SP1's goes through wine."""
    pack = "msvc" if version.startswith("7") else "msvc2005"
    if not _installed(pack, "wibo"):
        pytest.skip(f"needs Visual C++ {version} ({pack}) and wibo")
    by_wibo, wine_bin = version != "10.0SP1", wine.find()
    if not by_wibo and wine_bin is None:
        pytest.skip("2010's linker needs wine")
    bin_ = toolchains.path(pack) / version / "Bin"
    cl = str(next(p for p in (bin_ / "CL.EXE", bin_ / "cl.exe") if p.exists()))
    linker = str(next(p for p in (bin_ / "link.exe", bin_ / "LINK.EXE") if p.exists()))
    wibo = str(toolchains.binary("wibo"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "u.cpp").write_text("int g;\nint missing(int);\nint func_00401000(int a) { return a * 3 + g; }\n"
                                    "int func_00401010(int a) { return missing(a); }\n")
    (tmp_path / "drv.cpp").write_text(
        'int func_00401000(int);\nint func_00401010(int);\nextern "C" __declspec(dllexport) int HarnessEntry(int a)\n'
        "{\n    return func_00401000(a) + func_00401010(a);\n}\n")
    for name in ("u", "drv"):
        assert template_ltcg.compiler_runner.compile_file(cl, [], f"{name}.obj", f"{name}.cpp",
                                                          ["/nologo", "/c", "/O2", "/Ob1", "/GL"], wibo) == 0

    def made(by_wine: bool) -> tuple[bytes, str, str]:
        """(the DLL and the map without their timestamps, what the linker said) through wine or wibo."""
        if by_wine:
            monkeypatch.setenv("DECOMPNET_WINE", wine_bin)
        else:  # (none to be found, so asking for it would stop the build)
            monkeypatch.delenv("DECOMPNET_WINE", raising=False)
            monkeypatch.setattr(template_ltcg.compiler_runner, "wine_setup", lambda: pytest.fail("asked for wine"))
        template_ltcg.support(Path("support.lib"), cl, str(template_ltcg._librarian(cl)), wibo, lib_wine=by_wine)
        assert template_ltcg.link("u.dll", "link.txt", [linker, *template_ltcg.LINK_FLAGS, "/MAP:u.map", "/OUT:u.dll",
                                                        "u.obj", "drv.obj", "support.lib"],
                                  *([] if by_wine else [wibo]), wine=by_wine) == 0
        dll = bytearray((tmp_path / "u.dll").read_bytes())
        pe = struct.unpack_from("<I", dll, 60)[0]
        count, size = struct.unpack_from("<H", dll, pe + 6)[0], struct.unpack_from("<H", dll, pe + 20)[0]
        exports = struct.unpack_from("<I", dll, pe + 24 + 96)[0]
        dll[pe + 8:pe + 12] = bytes(4)
        for i in range(count):  # (the export directory has a timestamp of its own, now and then a second later)
            _, at, raw, offset = struct.unpack_from("<4I", dll, pe + 24 + size + 40 * i + 8)
            if at <= exports < at + raw:
                dll[exports - at + offset + 4:exports - at + offset + 8] = bytes(4)
        return (bytes(dll), re.sub(r"Timestamp is .*", "", (tmp_path / "u.map").read_text()),
                (tmp_path / "link.txt").read_text())

    if wine_bin is not None:
        reference = made(True)
    dll, mapf, said = made(False) if by_wibo else reference
    if wine_bin is not None:
        assert (dll, mapf, said) == reference
    assert "func_00401000" in mapf and "HarnessEntry" in mapf
    assert "?missing@@YAHH@Z" in template_ltcg.unresolved(said)


def test_the_librarian_runs_through_what_runs_the_compiler_unless_told_wine(tmp_path, monkeypatch):
    """`ltcg.py support` run by hand with --wine alone started lib.exe with nothing to run it (review of #443)."""
    monkeypatch.chdir(tmp_path)
    ran = []
    monkeypatch.setattr(template_ltcg.compiler_runner, "compile_file", lambda *_: 0)
    monkeypatch.setattr(template_ltcg.compiler_runner, "wine_setup", lambda: ("wine", {}))
    monkeypatch.setattr(template_ltcg, "_run", lambda cmd, env=None: ran.append(cmd[:cmd.index("/nologo")]))
    for how in ({"wine": True}, {"wrapper": "wibo", "lib_wine": True}, {"wrapper": "wibo"}, {}):
        template_ltcg.support(Path("out/support.lib"), "cl.exe", "lib.exe", **how)
    assert ran == [["wine", "lib.exe"], ["wine", "lib.exe"], ["wibo", "lib.exe"], ["lib.exe"]]


# A program for the detection: C takes `this` in ESI (LTCG's choice) and one stack argument (ret 4); A loads ESI and
# pushes before calling it; S is a __thiscall method that saves ESI.
CONV_CODE = {
    0x1000: bytes.fromhex("8b4604" "03442404" "c20400"),  # C: mov eax, [esi+4]; add eax, [esp+4]; ret 4
    0x1010: bytes.fromhex("be00200010" "6a05" "e8e4ffffff" "a104200010" "c3"),  # A: mov esi, D; push 5; call C
    0x1030: bytes.fromhex("56" "8bf1" "8b06" "5e" "c3"),  # S: push esi; mov esi, ecx; mov eax, [esi]; pop esi
    0x1040: bytes.fromhex("b900200010" "e8e6ffffff" "c3"),  # B: mov ecx, D; call S
}


def test_ltcg_is_detected_from_call_sites_that_load_registers_no_standard_convention_uses(tmp_path, monkeypatch):
    from decompnet.forks import convention

    text = bytearray(b"\xcc" * 0x60)
    for at, code in CONV_CODE.items():
        text[at - 0x1000:at - 0x1000 + len(code)] = code
    (tmp_path / "orig").mkdir()
    (tmp_path / "orig" / "game.exe").write_bytes(_pe([(".text", 0x1000, bytes(text)), (".data", 0x2000, bytes(8))], []))

    def fn(name, at, relocs):
        return {"name": name, "addr": BASE + at, "size": len(CONV_CODE[at]), "relocs": relocs}

    info = {"units": {"u": [fn("_func_10001010", 0x1010, [[1, DIR32, "_D_10002000", 0], [8, REL32, "_C", 0],
                                                          [13, DIR32, "_D_10002004", 0]]),
                            fn("_func_10001040", 0x1040, [[1, DIR32, "_D_10002000", 0], [6, REL32, "_S", 0]])],
                      "v": [fn("_C", 0x1000, []), fn("_S", 0x1030, [])]}}
    (tmp_path / "config" / "game").mkdir(parents=True)
    (tmp_path / "config" / "game" / "functions.json").write_text(json.dumps(info))
    prog = convention.load(tmp_path, {"version": "game", "game": {"path": "orig/game.exe"}})
    monkeypatch.setattr(convention, "MIN_CONFIRMED", 1)
    found = convention.detect(prog)
    # C (ESI, loaded by its caller) counts; S's ECX is __thiscall's own
    assert (found["ltcg"], found["confirmed"], found["sampled"]) == (True, 1, 2)
    assert "_C reads esi before writing it, and _func_10001010+0x7 sets it up: mov esi, 0x10002000" in found["examples"][0]
    assert convention.detect(prog, skip={BASE + 0x1000})["ltcg"] is False  # S alone: a plain program
    assert "register parameters of LTCG's choosing: esi" in "\n".join(convention.evidence(prog, BASE + 0x1000))


# ------------------------------------------------------------------------ the demo, built with /GL and /LTCG

ABS_S32 = "_abs_s32"  # a function of the demo whose argument the linker passes in EAX
DRIVER = """#include "common.h"

s32 func_{address:08X}(s32 v);
extern "C" __declspec(dllexport) s32 HarnessEntry(s32 v)
{{
    return func_{address:08X}(v) + 1;
}}
"""
ABS_C = """s32 func_{address:08X}(s32 v)
{{
    return v < 0 ? -v : v;
}}
"""


def _installed(*tools) -> bool:
    return all(toolchains.installed(t) is not None for t in tools)


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    """The demo built with /GL and /LTCG (build.py ltcg). Wine is hidden from it and from the project's builds: wibo
    runs Visual C++ 7.1's linker."""
    if not _installed("msvc", "objdiff-cli", "ghidra") or (sys.platform != "win32" and not _installed("wibo")):
        pytest.skip("the LTCG demo needs Visual C++ (msvc), wibo, Ghidra and objdiff")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(wine, "find", lambda: None)
        key = DEMO / "build" / "ltcg" / "demo.json"
        if not key.exists():
            subprocess.run([sys.executable, str(DEMO / "build.py"), "ltcg"], check=True)
        built = json.loads(key.read_text())
        yield DEMO / "build" / "ltcg" / built["game"], built["symbols"]


@pytest.fixture(scope="module")
def project(demo, tmp_path_factory):
    work = tmp_path_factory.mktemp("ltcg")
    net = RomNetwork(work / "app.db", work)
    said: list[str] = []
    slug = net.import_rom(demo[0], confirmed=True, log=said.append)
    return net, slug, said


def test_an_import_of_a_game_built_with_ltcg_detects_it_and_writes_the_harness_files(demo, project):
    net, slug, said = project
    assert any(line.startswith("link-time code generation? ") and ": link-time code generation\n" in line
               for line in said), said
    fp = net.forks.get(slug)[1]
    assert fp.manifest["ltcg"] is True and fp.manifest["ltcg_detected"]["ltcg"] is True
    assert "\nLTCG = True\n" in (fp.root / "tools" / "configure.py").read_text()
    assert "/Ob1" in (fp.root / "tools" / "configure.py").read_text()
    drivers = list((fp.root / "harness").glob("*.drv.cpp"))
    assert drivers and "HarnessEntry" in drivers[0].read_text()
    assert not template_ltcg.has_entry(drivers[0])  # (a unit builds in harness mode once its driver defines it)


def _function(net, slug, symbols, symbol):
    """(the function's name in the project, its unit, its address)."""
    address = symbols[symbol]
    pid = net.project_row(slug)["id"]
    name = next(r["name"] for r in net.store.all("SELECT name FROM functions WHERE project_id=?", pid)
                if f"{address:08X}" in r["name"].upper())
    fp = net.forks.get(slug)[1]
    info = json.loads((fp.root / "config" / "demoquest" / "functions.json").read_text())
    unit = next(u for u, fns in info["units"].items() if any(fn["addr"] == address for fn in fns))
    return name, unit, address


def test_a_function_with_a_register_convention_matches_through_the_harness_and_wrong_c_does_not(demo, project):
    net, slug, said = project
    name, unit, address = _function(net, slug, demo[1], ABS_S32)
    fp = net.forks.get(slug)[1]
    agent, _ = net.local_agent("ltcg-agent")
    net.claim(agent, slug, name)
    # without a driver the unit compiles alone (no /GL): the standard convention, not the game's
    # (not kept: the app builds the driver's change at the next compile, and this C matches with it)
    alone = net.forks.attempt(agent, slug, name, ABS_C.format(address=address), keep=False)
    assert not alone["matched"], alone["text"]
    # with a driver calling it, the link gives it the game's convention (the argument in EAX)
    (fp.root / "harness" / f"{unit}.drv.cpp").write_text(DRIVER.format(address=address))
    wrong = net.attempt(agent, name, ABS_C.format(address=address).replace("-v : v", "-v : v + 1"), slug)
    assert not wrong["matched"] and "BUILD ERROR" not in wrong["text"] and "% match" in wrong["text"], wrong["text"]
    right = net.attempt(agent, name, ABS_C.format(address=address), slug)
    assert right["matched"], right["text"]
    built = net.forks.work(slug)[1].unit(unit).base
    report = json.loads(built.with_suffix(".ltcg.json").read_text())
    assert report["functions"][name]["conflicts"] == [] and report["problems"] == []


@pytest.mark.skipif(sys.platform == "win32", reason="Windows runs the linker itself")
def test_xbox_and_pc_builds_are_given_wine_where_it_is_even_without_a_pack_that_needs_it(tmp_path, monkeypatch):
    """A 2010 game built with /GL links with Visual C++'s linker through wine (tools/ltcg.py): the PC, and the Xbox
    that inherits it, name wine in the build's environment wherever it is, though no installed pack needs it to
    compile. Only msvc/msvc2005's compilers run under wibo (their packs' `wine` is false), so on a
    computer with only those and no wine-runner pack, those harness links still find wine."""
    from decompnet import consoles

    monkeypatch.setattr(wine, "find", lambda: "/usr/bin/wine")
    monkeypatch.setenv("DECOMPNET_WINE_PREFIX", str(tmp_path))
    monkeypatch.setattr(toolchains, "installed", lambda tid: {} if tid in ("msvc", "msvc2005") else None)
    where = {"DECOMPNET_WINE": "/usr/bin/wine", "DECOMPNET_WINE_PREFIX": str(tmp_path)}
    assert consoles.get("xbox").build_env() == where
    assert consoles.get("pc").build_env() == where  # (not {}: 2010's /GL harness links need wine)
    # with Visual C++ 2017 installed (a pack wine runs): both get it, and which packs wine runs for configure.py
    monkeypatch.setattr(toolchains, "installed", lambda tid: {} if tid == "msvc2015" else None)
    packs = {**where, "DECOMPNET_WINE_PACKS": str(toolchains.path("msvc2015"))}
    assert consoles.get("xbox").build_env() == packs and consoles.get("pc").build_env() == packs


@pytest.fixture(scope="module")
def fresh(demo, tmp_path_factory):
    """Another import of the demo, whose driver nobody has written (the tests above write the first project's)."""
    work = tmp_path_factory.mktemp("ltcg-agent")
    net = RomNetwork(work / "app.db", work)
    return net, net.import_rom(demo[0], confirmed=True, log=lambda *_: None)


def test_an_agent_goes_from_the_brief_to_a_match_with_the_tools_it_has(demo, fresh):
    """Claim, read the convention in the brief, ask standins_for for a starting harness, write the driver with
    edit_file, and compile: the way an agent works an LTCG game's register-convention function."""
    from decompnet.app import tools

    net, slug = fresh
    name, unit, address = _function(net, slug, demo[1], ABS_S32)
    assert "standins_for" in tools.project_tools(net, slug)
    agent, _ = net.local_agent("ltcg-agent")
    brief = net.claim(agent, slug, name)
    assert "reads before writing: eax" in brief and "register parameters of LTCG's choosing: eax" in brief
    assert "called from" in brief and "builds plain, without /GL" in brief and "standins_for" in brief
    starting = tools.HANDLERS["standins_for"](net, agent, slug, name)
    assert f"harness/{unit}.drv.cpp" in starting and "func_%08X" % address in starting
    assert "func_%08X: reads before writing: eax" % address in starting
    alone = net.attempt(agent, name, ABS_C.format(address=address), slug)
    assert not alone["matched"]
    said = tools.HANDLERS["edit_file"](net, agent, slug, f"harness/{unit}.drv.cpp", "",
                                       DRIVER.format(address=address).replace('#include "common.h"\n', ""), "driver")
    assert not said.startswith("❌"), said
    assert "already goes through the harness" in net.get_function(name, slug, agent)
    right = net.attempt(agent, name, ABS_C.format(address=address), slug)
    assert right["matched"], right["text"]
    # the rebuild check puts the harness-made object back into the program, byte for byte
    from decompnet import consoles

    fp = net.forks.get(slug)[1]
    rebuilt = consoles.get("xbox").check_rebuild(fp, fp.manifest["version"])
    assert rebuilt["identical"] and "1 of them from C" in rebuilt["detail"], rebuilt
    # what the harness link left unresolved reaches the agent by kind (here a made-up report of the unit's link)
    built_unit = fp.unit(unit)
    side = built_unit.base.with_suffix(".ltcg.json")
    side.write_text(json.dumps({**json.loads(side.read_text()), "unresolved": ["_D_00013400", "_func_000113C0@8"]}))
    row = net.forks._fn(slug, name)
    text = "\n".join(net.forks._unresolved_lines(fp, net.forks._meta(row), row, built_unit,
                                                 "void f() { D_00013400 = 1; func_000113C0(); }"))
    assert "D_00013400 (data: may change this function's code under LTCG" in text
    assert "func_000113C0 (" in text and "standins_for" in text


def test_the_import_asks_whether_the_game_used_ltcg_through_the_consoles_options(tmp_path):
    from decompnet import consoles
    from decompnet.app import tools

    for kind in ("xbox", "pc"):
        asked = consoles.get(kind).describe()["import_options"]
        assert [o["id"] for o in asked] == ["ltcg"] and [c["value"] for c in asked[0]["choices"]] == ["auto", "on", "off"]
    xbox = consoles.get("xbox")

    seen = {}

    class Forks:
        def create_scratch(self, path, console, **kwargs):
            seen.update(kwargs)
            return "slug"

    net = type("Net", (), {"forks": Forks(), "saved_file": lambda self, data, name: tmp_path / name})()
    xbox.import_game(net, tmp_path / "default.xbe", options={"ltcg": "off", "nonsense": "1"})
    assert seen["options"] == {"ltcg": "off"}  # (answers to questions the console doesn't ask are dropped)
    consoles.get("pc").import_game(net, tmp_path / "game.exe", options={"ltcg": "on", "nonsense": "1"})
    assert seen["options"] == {"ltcg": "on"}
    assert "standins_for" in tools.tool_names(True, xbox, ltcg=True)
    assert "standins_for" not in tools.tool_names(True, xbox) and "standins_for" not in tools.tool_names(False)


def test_the_user_can_say_the_game_did_not_use_ltcg(demo, tmp_path):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    said: list[str] = []
    slug = net.import_rom(demo[0], confirmed=True, log=said.append, options={"ltcg": "off"})
    fp = net.forks.get(slug)[1]
    assert not fp.manifest.get("ltcg") and "LTCG = False" in (fp.root / "tools" / "configure.py").read_text()
    assert not any(line.startswith("link-time code generation? ") for line in said)  # (nothing to detect)
    assert not list((fp.root / "harness").glob("*.drv.cpp"))


# ------------------------------------------------------------------------ a PC program built with /GL and /LTCG

PC_VERSION = "8.0SP1"
PC_SOURCE = """int add(int a, int b) { return a + b; }
int mul(int a, int b) { return a * b; }
int (*keep[])(int, int) = { add, mul };
void start(void) { keep[0](1, 2); }
"""


def _pc_ltcg_ready() -> bool:
    from decompnet.forks import ghidra

    return (_installed("msvc2005", "objdiff-cli") and ghidra.available()
            and (sys.platform == "win32" or _installed("wibo")))


@pytest.fixture(scope="module")
def pc_ltcg(tmp_path_factory):
    """A PC program built with Visual C++ 2005 SP1's compiler /GL and its linker /LTCG, made here from our own C
    (no game data): two functions an address table takes (so the linker keeps them, with standard conventions) and
    start. wibo runs the linker, and wine is hidden from the project's build."""
    if not _pc_ltcg_ready():
        pytest.skip("the PC LTCG build needs Visual C++ 2005 (msvc2005), wibo, Ghidra and objdiff")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(wine, "find", lambda: None)
        work = tmp_path_factory.mktemp("pc-ltcg")
        (work / "game.c").write_text(PC_SOURCE)
        pack = toolchains.require("msvc2005") / PC_VERSION / "Bin"
        cl = next(p for p in (pack / "CL.EXE", pack / "cl.exe") if p.exists())
        link = next(p for p in (pack / "link.exe", pack / "LINK.EXE") if p.exists())
        runs = [] if sys.platform == "win32" else [str(toolchains.binary("wibo"))]
        done = subprocess.run([*runs, str(cl), "/nologo", "/c", "/O2", "/GL", "/GS-", "game.c"], cwd=work,
                              capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stdout + done.stderr
        done = subprocess.run([*runs, str(link), "/nologo", "/NODEFAULTLIB", "/ENTRY:start", "/SUBSYSTEM:CONSOLE",
                               "/FIXED", "/OPT:NOREF", "/LTCG", "/MAP:game.map", "/OUT:game.exe", "game.obj"],
                              cwd=work, capture_output=True, text=True, timeout=300)
        assert done.returncode == 0, done.stdout + done.stderr
        yield work / "game.exe", work / "game.map"


@pytest.fixture(scope="module")
def pc_project(pc_ltcg, tmp_path_factory):
    work = tmp_path_factory.mktemp("pc-ltcg-project")
    net = RomNetwork(work / "app.db", work)
    said: list[str] = []
    slug = net.import_rom(pc_ltcg[0], confirmed=True, log=said.append)
    return net, slug, said


def test_a_pc_game_built_with_gl_starts_in_harness_mode_and_its_function_matches(pc_ltcg, pc_project):
    """The Rich header says every compiled file was built with /GL: instead of refusing the game, the import starts it
    in harness mode (manifest ltcg, LTCG = True in configure.py, a driver skeleton per unit), and a function matches
    through its unit's harness link."""
    net, slug, said = pc_project
    fp = net.forks.get(slug)[1]
    assert fp.manifest["ltcg"] is True
    assert "\nLTCG = True\n" in (fp.root / "tools" / "configure.py").read_text()
    drivers = list((fp.root / "harness").glob("*.drv.cpp"))
    assert len(drivers) == 1 and "HarnessEntry" in drivers[0].read_text()
    assert not template_ltcg.has_entry(drivers[0])  # (the unit builds plain until its driver defines its entry)
    assert any("compiled files were built with whole-program optimisation (/GL): their functions match in harness "
               "mode (tools/ltcg.py)" in line for line in said)
    info = json.loads((fp.root / "config" / fp.manifest["version"] / "functions.json").read_text())
    name = next(f["name"] for f in info["units"]["game"] if f["addr"] == 0x401000)
    assert info["names"].get("func_00401000") == "add"
    agent, _ = net.local_agent("pc-ltcg-agent")
    net.claim(agent, slug, name)
    # the driver calls add as the original does (arguments on the stack) and takes its address as the original's
    # table does, so the linker emits it with the standard convention rather than choosing one from the call
    (fp.root / "harness" / "game.drv.cpp").write_text(
        '#include "common.h"\n\ns32 func_00401000(s32 a, s32 b);\n'
        'extern "C" __declspec(dllexport) void *keep_00401000 = reinterpret_cast<void *>(&func_00401000);\n\n'
        'extern "C" __declspec(dllexport) s32 HarnessEntry(s32 a, s32 b)\n{\n    return func_00401000(a, b);\n}\n',
        encoding="utf-8")
    res = net.attempt(agent, name, "s32 func_00401000(s32 a, s32 b) { return a + b; }\n", slug)
    assert res["matched"], res["text"]
    report = json.loads((net.forks.work(slug)[1].root / "build" / fp.manifest["version"] / "src" / "auto" / "game.ltcg.json").read_text())
    assert report["functions"][name]["conflicts"] == [] and report["problems"] == []
