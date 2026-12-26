"""PC (Windows) from scratch: a project generated for the user's .exe from Ghidra's analysis, worked on like a fork.

Demo Quest PC (projects/demo-pc) is built like a PC game of its time: Visual C++ 6.0 /O2, linked at 0x400000 without
relocations, with __stdcall and __fastcall functions, a jump table and a hand-written assembly helper. Importing it
must find every function with its exact extent, and agents' C must be judged by the project's own build and objdiff.
Visual C++ is proprietary, so the end-to-end part runs only where `msvc` was installed with its license accepted.
"""

import ast
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from dataclasses import replace
from pathlib import Path

import pytest

from decompnet import consoles, kits, toolchains
from decompnet.consoles.pc import scratch as scratch_pe
from decompnet.forks import csource, ghidra
from decompnet.forks.project import ForkError, ForkProject, mark_ninja_stale
from decompnet.network import NetworkError
from tests.test_kits import make_vc

ROOT = Path(__file__).resolve().parent.parent
DEMO = ROOT / "projects" / "demo-pc"
EXE, MAP = DEMO / "build" / "demoquest.exe", DEMO / "build" / "symbols.map"
GAME = ROOT / "projects" / "demo-n64" / "original" / "game.c"

needs_tools = pytest.mark.skipif(
    any(toolchains.installed(t) is None for t in ("msvc", "objdiff-cli")) or not ghidra.available()
    or (sys.platform != "win32" and toolchains.get("wibo").supported and toolchains.installed("wibo") is None),
    reason="needs Visual C++ (msvc, proprietary), Ghidra and objdiff")


def test_decorated_names():
    assert scratch_pe.decorate("func_00401000", "__cdecl", 0, 2) == "_func_00401000"
    assert scratch_pe.decorate("func_00401000", "__stdcall", 0, 0) == "_func_00401000"  # Ghidra's default: nothing popped
    assert scratch_pe.decorate("func_00401000", "__stdcall", 8, 2) == "_func_00401000@8"
    assert scratch_pe.decorate("func_00401000", "__fastcall", 0, 2) == "@func_00401000@8"
    assert scratch_pe.decorate("func_00401000", "__fastcall", 4, 3) == "@func_00401000@12"
    assert scratch_pe.decorate("func_00401000", "__thiscall", 4, 2) == "@func_00401000@12"  # this, unused edx, one int


@pytest.mark.parametrize("version", ["6.0", "7.0", "7.1"])
@pytest.mark.skipif(toolchains.installed("msvc") is None
                    or (sys.platform != "win32" and toolchains.installed("wibo") is None),
                    reason="needs Visual C++ 6.0-7.1 (msvc, proprietary), and wibo off Windows")
def test_each_visual_cpp_of_the_pack_compiles_on_this_computer(tmp_path, version):
    """On Windows, Visual C++ 7.1 couldn't start: its archive has no C runtime (wibo brings its own on Linux and
    macOS), so Windows stopped cl.exe with "MSVCR71.dll was not found", a dialog on the desktop for every compile."""
    if sys.platform == "win32":  # a compiler that can't start fails the test, instead of waiting on Windows' dialog
        import ctypes

        ctypes.windll.kernel32.SetErrorMode(0x8003)  # SEM_FAILCRITICALERRORS | NOGPFAULTERRORBOX | NOOPENFILEERRORBOX
    folder = toolchains.path("msvc") / version
    cl = next(p for p in (folder / "Bin").iterdir() if p.name.lower() == "cl.exe")
    (tmp_path / "t.c").write_text("int add(int a, int b) { return a + b; }\n")
    wibo = [] if sys.platform == "win32" else [str(toolchains.binary("wibo"))]
    done = subprocess.run([*wibo, str(cl), "/nologo", "/c", f"/I{folder / 'Include'}", "t.c"], cwd=tmp_path,
                          capture_output=True, text=True, timeout=60)
    assert done.returncode == 0 and (tmp_path / "t.obj").exists(), done.stdout + done.stderr



def _template_project(tmp_path, monkeypatch, root: Path) -> tuple[Path, Path, Path]:
    """A PC template project of one unit (src/auto/sample.cpp) with a stand-in compiler that writes "object" and
    records its arguments, and a names.py that only checks it: (source, config, compiler root)."""
    tools = Path(scratch_pe.__file__).with_name("project_template") / "tools"
    shutil.copytree(tools, root / "tools")
    source = root / "src/auto/sample.cpp"
    source.parent.mkdir(parents=True)
    source.write_text("int sample(void) { return 1; }\n")
    config = root / "config/TEST/functions.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"exe": "orig/test.exe", "units": {"sample": {}}}))
    (root / "include").mkdir()
    compiler_root = tmp_path / "Compiler & tools $ ü"
    compiler = compiler_root / "6.0/Bin/CL.EXE"
    compiler.parent.mkdir(parents=True)
    (compiler_root / "6.0/Include").mkdir()
    monkeypatch.setenv("DECOMP_TEST_CL_ARGS", str(root / "compiler-args.txt"))
    monkeypatch.delenv("DECOMP_TEST_CL_FAIL", raising=False)
    if sys.platform == "win32":
        subprocess.run([sys.executable, str(Path(__file__).with_name("fake_clr_compiler.py")), str(compiler)],
                       check=True, capture_output=True, timeout=30)
    else:
        compiler.write_text('#!/usr/bin/env python3\nimport os, sys\nfrom pathlib import Path\n'
                            'Path(os.environ["DECOMP_TEST_CL_ARGS"]).write_text("\\n".join(sys.argv[1:]))\n'
                            'if os.environ.get("DECOMP_TEST_CL_FAIL") == "1": sys.exit(3)\n'
                            'out = Path(next(arg[3:] for arg in sys.argv if arg.startswith("/Fo")))\n'
                            'out.parent.mkdir(parents=True, exist_ok=True)\nout.write_text("object")\n')
        compiler.chmod(0o755)
    # Only command routing is under test: no fake object ever reaches the real judge.
    (root / "tools/names.py").write_text('import sys\nfrom pathlib import Path\n'
                                        'out = Path(sys.argv[2])\nassert out.read_text() == "object"\n'
                                        'out.with_suffix(".named").write_text("processed")\n')
    return source, config, compiler_root


def test_generated_pc_builds_quote_paths_and_only_process_successful_objects(tmp_path, monkeypatch):
    """The compiler and its includes may live in a Windows user folder with spaces or shell characters."""
    root = tmp_path / "Project with spaces ü"
    source, config, compiler_root = _template_project(tmp_path, monkeypatch, root)
    record = root / "compiler-args.txt"
    # every compiler pack: the build takes the one with its version (the 2005-2010 pack has no 6.0)
    newer = tmp_path / "newer pack"
    (newer / "10.0SP1" / "Bin").mkdir(parents=True)
    subprocess.run([sys.executable, str(root / "tools/configure.py"), "TEST", "--msvc", str(newer), "--msvc",
                    str(compiler_root)], check=True, capture_output=True, timeout=30)
    project = ForkProject(root)
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert ok, output
    obj = root / "build/TEST/src/auto/sample.obj"
    assert obj.with_suffix(".named").read_text() == "processed"
    args = record.read_text(encoding="utf-8-sig").splitlines()
    assert "/I" + str(compiler_root / "6.0/Include") in args and "/GX" in args
    obj.with_suffix(".named").unlink()
    obj.unlink()
    source.write_text("int sample(void) { return 2; }\n")  # also exercise configure.py's regeneration command
    monkeypatch.setenv("DECOMP_TEST_CL_FAIL", "1")
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert not ok and not obj.with_suffix(".named").exists(), output
    # a file of its own compiler (file_compilers.json): the build follows the map as it changes
    monkeypatch.delenv("DECOMP_TEST_CL_FAIL")
    shutil.copytree(compiler_root / "6.0", compiler_root / "7.1")
    compilers = config.with_name("file_compilers.json")
    compilers.write_text("{}\n")
    subprocess.run([sys.executable, str(root / "tools/configure.py"), "TEST", "--msvc", str(compiler_root)],
                   check=True, capture_output=True, timeout=30)
    scratch_pe.set_file_compiler(root, "TEST", "src/auto/sample.cpp", "MSVC/7.1", "MSVC/6.0")
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert ok, output
    assert "/I" + str(compiler_root / "7.1/Include") in record.read_text(encoding="utf-8-sig").splitlines()
    scratch_pe.set_file_compiler(root, "TEST", "src/auto/sample.cpp", "MSVC/9.9", "MSVC/6.0")
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert not ok and "Visual C++ 9.9 isn't in" in output, output


def test_set_file_compiler_rebuilds_even_within_same_clock_tick(tmp_path, monkeypatch):
    """#341: if file_compilers.json is written in the same coarse filesystem tick as build.ninja, ninja's
    `input > build.ninja` generator check skips configure.py unless build.ninja is marked older."""
    root = tmp_path / "project"
    _, config, compiler_root = _template_project(tmp_path, monkeypatch, root)
    shutil.copytree(compiler_root / "6.0", compiler_root / "7.1")
    config.with_name("file_compilers.json").write_text("{}\n")
    subprocess.run([sys.executable, str(root / "tools/configure.py"), "TEST", "--msvc", str(compiler_root)],
                   check=True, capture_output=True, timeout=30)
    project = ForkProject(root)
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert ok, output
    # Simulate build.ninja sharing (or ahead of) the tick when set_file_compiler writes file_compilers.json.
    future = time.time() + 2
    os.utime(root / "build.ninja", (future, future))
    scratch_pe.set_file_compiler(root, "TEST", "src/auto/sample.cpp", "MSVC/7.1", "MSVC/6.0")
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert ok, output
    args = (root / "compiler-args.txt").read_text(encoding="utf-8-sig").splitlines()
    assert "/I" + str(compiler_root / "7.1/Include") in args, args
    # Direct mark_ninja_stale check when build.ninja and file_compilers.json share the exact same ns timestamp.
    compilers = config.with_name("file_compilers.json")
    same = compilers.stat().st_mtime_ns
    os.utime(root / "build.ninja", ns=(same, same))
    mark_ninja_stale(root, compilers)
    assert (root / "build.ninja").stat().st_mtime_ns < same
    # A read-only or locked build.ninja skips backdating rather than failing set_file_compiler.
    future = time.time() + 2
    os.utime(root / "build.ninja", (future, future))
    utime_calls = []
    def locked_utime(*args, **kwargs):
        utime_calls.append(args)
        raise OSError("locked")
    monkeypatch.setattr(os, "utime", locked_utime)
    scratch_pe.set_file_compiler(root, "TEST", "src/auto/sample.cpp", "MSVC/6.0", "MSVC/6.0")
    assert utime_calls and json.loads(compilers.read_text(encoding="utf-8")) == {}


def test_a_32_bit_games_project_is_offered_32_bit_compilers_only(tmp_path, monkeypatch):
    """The 64-bit compiler (MSVC/14.16-x64) was offered to every PC project, in Settings and to try_compiler "all":
    a 32-bit game's files can't match with it. A project's target is its program's machine. The import's own list
    offered it too (review of #138), and building a 32-bit game's project with it made x64 objects: the drop zone's
    list keeps a compiler's target (home.js shows the program's own), and the import refuses another before it
    installs or analyses anything. (No compiler runs here: on Windows too.)"""
    from decompnet.consoles.pc import WindowsPC

    pc = consoles.get("pc")
    fp = type("FP", (), {"root": tmp_path, "manifest": {"version": "game"}})()
    (tmp_path / "orig").mkdir()
    assert pc.target(fp) == "x86"  # (no program yet: as every game started so far)
    for machine, target in ((0x14C, "x86"), (0x8664, "x64")):
        (tmp_path / "orig" / "game.exe").write_bytes(_windows_program(machine=machine, rich=[(0x105, 27027, 1)]))
        assert pc.target(fp) == target
        ids = [c.id for c in pc.project_compilers(fp)]
        assert ("MSVC/14.16-x64" in ids, "MSVC/14.16" in ids, "MSVC/6.0" in ids) == (
            (False, True, True) if target == "x86" else (True, False, False))
    assert all(c.target == ("x64" if c.id.endswith("-x64") else "x86") for c in WindowsPC.fixed_compilers)
    listed = {c["id"]: c["target"] for c in pc.describe()["compilers"]}
    assert listed["MSVC/14.16-x64"] == "x64" and listed["MSVC/14.16"] == listed["MSVC/6.0"] == "x86"
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))  # (none: refused before it looks)
    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(rich=[(0x105, 27027, 1)]))
    with pytest.raises(ForkError, match=r"2017 \(14\.16, 64-bit\) makes x64 code, and this game is an x86 program"):
        scratch_pe.create(tmp_path / "project", game, compiler="MSVC/14.16-x64", log=lambda *_: None)
    assert not (tmp_path / "project").exists()
    with pytest.raises(ForkError, match="comes in"):  # (its own, 32-bit: on to the pack it needs)
        scratch_pe.create(tmp_path / "project", game, compiler="MSVC/14.16", log=lambda *_: None)


def test_which_compilers_run_through_wine_is_each_packs_own(tmp_path):
    """wibo or wine is the pack's say (toolchains.toml `wine`, which the app's builds get as $DECOMPNET_WINE_PACKS:
    wine.build_env), not a version number: a pack of 2012 and 2013 may run under either. Without it (configure.py run
    by hand), 2015 and newer use wine. In the environment, never an argument: an older project's configure.py, run by
    its stored setup before its tools are brought up to date, refused --wine-pack (unrecognized arguments)."""
    root = tmp_path / "project"
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    for unit, version in (("a", "11.0"), ("b", "12.0"), ("c", "14.16")):
        (root / f"src/auto/{unit}.cpp").parent.mkdir(parents=True, exist_ok=True)
        (root / f"src/auto/{unit}.cpp").write_text("int f(void) { return 1; }\n")
    config = root / "config/TEST/functions.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"exe": "orig/test.exe", "units": {"a": {}, "b": {}, "c": {}}}))
    compilers = {"src/auto/b.cpp": "12.0", "src/auto/c.cpp": "14.16"}
    config.with_name("file_compilers.json").write_text(json.dumps(compilers))
    (root / "include").mkdir()
    by_wibo, by_wine = tmp_path / "msvc2012", tmp_path / "msvc2013"
    for pack, version in ((by_wibo, "11.0"), (by_wine, "12.0"), (by_wine, "14.16")):
        (pack / version / "Bin").mkdir(parents=True)
        (pack / version / "Include").mkdir()
        (pack / version / "Bin" / "cl.exe").write_text("")
    cfg = root / "tools" / "configure.py"
    cfg.write_text(cfg.read_text().replace('MSVC_VERSION = "6.0"', 'MSVC_VERSION = "11.0"'))

    def runners(packs: list[Path] | None) -> dict[str, str]:
        env = {k: v for k, v in os.environ.items() if k != "DECOMPNET_WINE_PACKS"}
        if packs is not None:
            env["DECOMPNET_WINE_PACKS"] = os.pathsep.join(str(p) for p in packs)
        subprocess.run([sys.executable, str(cfg), "TEST", "--msvc", str(by_wibo), "--msvc", str(by_wine), "--wibo",
                        "/x/wibo"], cwd=root, check=True, capture_output=True, timeout=30, env=env)
        text = (root / "build.ninja").read_text()
        return {unit: "wine" if re.search(r"runner = --wine\b", block) else "wibo" if "--wrapper /x/wibo" in block
                else "none" for unit, block in re.findall(r"build \S+/(\w)\.obj: cl .*?\n((?:  .*\n)*)", text)}

    if sys.platform == "win32":
        assert set(runners([by_wine]).values()) == {"none"}
        return
    assert runners([by_wine]) == {"a": "wibo", "b": "wine", "c": "wine"}
    assert runners(None) == {"a": "wibo", "b": "wibo", "c": "wine"}


@pytest.mark.skipif(sys.platform == "win32", reason="Windows runs every Visual C++ itself")
def test_visual_cpp_2017_files_build_through_wine_with_windows_paths(tmp_path, monkeypatch):
    """Visual C++ 2015 and newer go through wine (wibo can't run them), older ones through wibo, file by file. cl.exe
    reads /home/... as a switch, so every path it's given is Z:\\..., or relative with backslashes; wine runs in the
    app's prefix with its server kept for a while (wineserver -p600); the compiler's messages name the files as the
    build does. Wine is found when the file builds, not when the project is configured (review of #136): a project
    configured before the pack and wine were there, whose file is then switched to 14.16 (Settings, try_compiler:
    file_compilers.json and ninja, which configures again with the project's own arguments), builds it once they
    are, through what the app's build runner gives its builds (WindowsPC.build_env)."""
    from decompnet import wine as wine_py

    for name in ("DECOMPNET_WINE", "DECOMPNET_WINE_PREFIX"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    root = tmp_path / "Project with spaces ü"
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    for unit in ("old", "new"):
        (root / f"src/auto/{unit}.cpp").parent.mkdir(parents=True, exist_ok=True)
        (root / f"src/auto/{unit}.cpp").write_text("int f(void) { return 1; }\n")
    config = root / "config/TEST/functions.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"exe": "orig/test.exe", "units": {"old": {}, "new": {}}}))
    compilers = config.with_name("file_compilers.json")
    compilers.write_text("{}\n")
    (root / ".decomp.wtf.json").write_text(json.dumps({"created": "from scratch", "platform": "pc"}))
    (root / "include").mkdir()
    (root / "tools/names.py").write_text("")
    packs = tmp_path / "Compiler & tools"
    for version in ("6.0", "14.16"):
        (packs / version / "Bin").mkdir(parents=True)
        (packs / version / "Include").mkdir()
        (packs / version / "Bin" / "cl.exe").write_text("")
    sdk = tmp_path / "SDK ü" / "Include"  # (2017's headers are a toolchain of their own: its includes.txt says where)
    (packs / "14.16" / "includes.txt").write_text("../../SDK ü/Include\n", encoding="utf-8")
    sdk.mkdir(parents=True)
    record, fakes = root / "ran.txt", tmp_path / "fake wine"
    fakes.mkdir()
    # wine and wibo write what they were given (and wine its prefix), then the object where /Fo says
    runner = ('#!/usr/bin/env python3\nimport os, sys\nfrom pathlib import Path\n'
              f'with open({str(record)!r}, "a") as f: f.write(repr([Path(sys.argv[0]).name,'
              ' os.environ.get("WINEPREFIX"), *sys.argv[1:]]) + "\\n")\n'
              'out = next(a[3:] for a in sys.argv if a.startswith("/Fo")).replace("\\\\", "/")\n'
              'Path(out).parent.mkdir(parents=True, exist_ok=True)\nPath(out).write_text("object")\n'
              'print(sys.argv[-1] + "(1): warning C4100: a message naming the file")\n')
    for name in ("wine", "wibo", "wineserver"):
        (fakes / name).write_text(runner if name != "wineserver" else runner.split("out =")[0])
        (fakes / name).chmod(0o755)
    prefix = tmp_path / "prefix ü"
    monkeypatch.setattr(wine_py, "find", lambda: str(fakes / "wine"))
    monkeypatch.setattr(wine_py, "prefix", lambda: prefix)
    # configured before the 2017 pack is installed: nothing about wine (an older configure.py would refuse it)
    configure = [sys.executable, str(root / "tools/configure.py"), "TEST", "--msvc", str(packs), "--wibo",
                 str(fakes / "wibo")]
    subprocess.run(configure, cwd=root, check=True, capture_output=True, timeout=30)
    assert "--wine" not in (root / "build.ninja").read_text().split("rule cl", 1)[0]
    project = ForkProject(root)
    # what Settings and try_compiler do
    scratch_pe.set_file_compiler(root, "TEST", "src/auto/new.cpp", "MSVC/14.16", "MSVC/6.0")
    # with no wine to find, the build says how to get it (read when the file builds, not at configure)
    monkeypatch.setattr(wine_py, "find", lambda: None)
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert not ok and "has no wine" in output, output
    monkeypatch.setattr(wine_py, "find", lambda: str(fakes / "wine"))
    for tid in ("msvc2015", "winsdk-10.0.17763"):  # the pack is installed now
        (tmp_path / "toolchains" / tid).mkdir(parents=True)
        (tmp_path / "toolchains" / tid / toolchains.MANIFEST).write_text("{}")
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert ok, output
    import ast

    ran = [ast.literal_eval(line) for line in record.read_text(encoding="utf-8").splitlines()]
    # (configure.py looks for CL.EXE first: on a Mac's case-insensitive disk it finds cl.exe by that name)
    wibo = next(r for r in ran if r[0] == "wibo")
    assert wibo[1] is None and wibo[2].lower() == str(packs / "6.0/Bin/cl.exe").lower() and "src/auto/old.cpp" in wibo
    assert ["wineserver", str(prefix), "-p600"] in ran
    wine = next(r for r in ran if r[0] == "wine")
    assert wine[1] == str(prefix) and wine[2].lower() == str(packs / "14.16/Bin/cl.exe").lower()  # (a Unix path)
    z = "Z:" + str(packs / "14.16/Include").replace("/", "\\")
    assert {"/Iinclude", f"/I{z}", "/Fobuild\\TEST\\src\\auto\\new.obj", "src\\auto\\new.cpp"} <= set(wine), wine
    # the SDK's headers after the compiler's own (Visual C++'s sal.h wins), the project's before both
    z_sdk = "Z:" + str(sdk).replace("/", "\\")
    assert [a for a in wine if a.startswith("/I")] == ["/Iinclude", f"/I{z}", f"/I{z_sdk}"], wine
    assert [a for a in wibo[2:] if a.startswith("/I")] == ["/Iinclude", "/I" + str(packs / "6.0/Include")]  # (alone)
    assert "src/auto/new.cpp(1): warning C4100" in output and "src\\auto" not in output, output


@pytest.mark.skipif(sys.platform == "win32", reason="Windows runs every Visual C++ itself")
def test_a_headers_folder_that_isnt_there_is_named_at_configure(tmp_path):
    """A 2017 version whose includes.txt names an SDK folder that's gone (uninstalled) says so at configure."""
    root = tmp_path / "project"
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    (root / "src/auto").mkdir(parents=True)
    (root / "src/auto/new.cpp").write_text("int f(void) { return 1; }\n")
    (root / "config/TEST").mkdir(parents=True)
    (root / "config/TEST/functions.json").write_text(json.dumps({"exe": "orig/test.exe", "units": {"new": {}}}))
    (root / "config/TEST/file_compilers.json").write_text(json.dumps({"src/auto/new.cpp": "14.16"}))
    (root / "include").mkdir()
    packs = tmp_path / "packs"
    for version in ("6.0", "14.16"):
        (packs / version / "Bin").mkdir(parents=True)
        (packs / version / "Include").mkdir()
        (packs / version / "Bin" / "cl.exe").write_text("")
    (packs / "14.16" / "includes.txt").write_text("../../SDK/Include\n")
    done = subprocess.run([sys.executable, "tools/configure.py", "TEST", "--msvc", str(packs)], cwd=root,
                          capture_output=True, text=True, timeout=30)
    assert done.returncode and "Visual C++ 14.16's headers aren't where" in done.stderr, done.stderr


def test_a_pc_build_configures_again_only_when_its_files_change(tmp_path, monkeypatch):
    """Editing a source compiles it without writing build.ninja again (3 s of every compile on a game of 1,400
    units, the permuter's variants too); adding one runs configure, and the new file is built, even when nothing
    else changed; removing one does too (ninja stopped: the file was "needed by configure.facts, missing")."""
    root = tmp_path / "project"
    source, _, compiler_root = _template_project(tmp_path, monkeypatch, root)
    subprocess.run([sys.executable, str(root / "tools/configure.py"), "TEST", "--msvc", str(compiler_root)],
                   check=True, capture_output=True, timeout=30)
    project = ForkProject(root)
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert ok, output
    manifest = root / "build.ninja"
    written = manifest.stat().st_mtime_ns
    obj = root / "build/TEST/src/auto/sample.obj"
    obj.unlink()
    time.sleep(0.05)
    source.write_text("int sample(void) { return 2; }\n")
    ok, output = project.run(["ninja", "all_source"], log=lambda _: None, timeout=30)
    assert ok and obj.is_file(), output
    assert manifest.stat().st_mtime_ns == written, output
    # a built object is built, by ninja's dry run too (a run of builds asks it: ForkProject._no_work)
    assert project._no_work(["ninja"], ["build/TEST/src/auto/sample.obj"])
    (root / "src/auto/more.cpp").write_text("int more(void) { return 3; }\n")  # added alone
    ok, output = project.run(["ninja", "-j1", "all_source"], log=lambda _: None, timeout=30)
    assert ok, output
    assert manifest.stat().st_mtime_ns != written and (root / "build/TEST/src/auto/more.obj").is_file(), output
    written = manifest.stat().st_mtime_ns
    (root / "src/auto/more.cpp").unlink()  # removed alone
    ok, output = project.run(["ninja", "-j1", "all_source"], log=lambda _: None, timeout=30)
    assert ok and "more.obj" not in manifest.read_text(), output
    assert manifest.stat().st_mtime_ns != written


def _template_tool(name: str):
    import importlib.util

    path = Path(scratch_pe.__file__).with_name("project_template") / "tools" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"pc_template_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_compiler_without_sdk_headers_can_build_from_the_project_header(tmp_path, monkeypatch):
    """A copy with no SDK Include folders gives configure.py no --include for its files: compile.py still compiles
    them against the project's own include/, then renames the object's symbols."""
    compile_py = _template_tool("compile")
    (tmp_path / "sample.c").write_text("int sample(void) { return 0; }\n")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["compile.py", "--compiler", "cl.exe", "--config", "functions.json",
                                      "--source", "sample.c", "--output", "sample.obj", "--", "/c"])
    calls: list[list[str]] = []

    def run(command, **_kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(compile_py.subprocess, "run", run)
    assert compile_py.main() == 0
    assert len(calls) == 2
    assert calls[0] == ["cl.exe", "/c", "/Iinclude", "/Fosample.obj", "sample.c"]
    assert calls[1][1:] == [str(Path(compile_py.__file__).with_name("names.py")), "functions.json", "sample.obj"]


def test_a_real_name_stands_for_its_address_however_c_or_cpp_spells_it():
    names = _template_tool("names")
    real = names.real_names({"names": {"func_00401000": "UpdateTown", "D_00405000": "g_town"}})
    for sym in (b"?UpdateTown@@YAXH@Z", b"?UpdateTown@Town@@QAEXH@Z", b"_UpdateTown", b"_UpdateTown@8", b"@UpdateTown@8"):
        assert names.address_of(sym, real) == b"func_00401000", sym
    assert names.address_of(b"?g_town@@3HA", real) == names.address_of(b"_g_town", real) == b"D_00405000"
    assert names.address_of(b"_func_00402000@4", real) == b"func_00402000"  # an address still says it
    for other in (b"?UpdateTownHall@@YAXXZ", b"_memcpy", b"??0Town@@QAE@XZ", b".text"):
        assert names.address_of(other, real) is None, other
    # a method named with its class (a DLL exports start of two classes): Town::start is the class's, not Mill's
    real = names.real_names({"names": {"func_00401000": "Town::start", "func_00402000": "Game::UI::start"}})
    assert names.address_of(b"?start@Town@@QAEXXZ", real) == b"func_00401000"
    assert names.address_of(b"?start@UI@Game@@QAEXXZ", real) == b"func_00402000"
    assert names.address_of(b"?start@Mill@@QAEXXZ", real) is None


def test_a_constructor_or_destructor_stands_for_the_address_its_class_names():
    """A class's constructor and destructor are two functions at two addresses: named after the class (functions.json's
    "names": CFoo::CFoo, CFoo::~CFoo), each pairs with its own, and calls to it too, nested classes as well."""
    names = _template_tool("names")
    real = names.real_names({"names": {"func_00401000": "CFoo::CFoo", "func_00401020": "CFoo::~CFoo",
                                       "func_00401040": "Outer::Inner::Inner"}})
    assert names.address_of(b"??0CFoo@@QAE@XZ", real) == b"func_00401000"
    assert names.address_of(b"??1CFoo@@QAE@XZ", real) == names.address_of(b"??1CFoo@@UAE@XZ", real) == b"func_00401020"
    assert names.address_of(b"??0Inner@Outer@@QAE@XZ", real) == b"func_00401040"
    for other in (b"??0CBar@@QAE@XZ", b"??1Inner@Outer@@QAE@XZ", b"??_GCFoo@@UAEPAXI@Z", b"?CFoo@@YAXXZ"):
        assert names.address_of(other, real) is None, other
    assert names.address_of(b"??1func_004D9DD0@@QAE@XZ", {}) == b"func_004D9DD0"  # a class named after an address
    # in the object: the definition and a call to it from another function get the original's symbol
    obj = _coff([b"??0CFoo@@QAE@XZ", b"??1CFoo@@QAE@XZ", b"_func_00401060"])
    out = names.rename(obj, {b"func_00401000": b"_func_00401000", b"func_00401020": b"_func_00401020@4"}, real)
    assert _coff_names(out) == [b"_func_00401000", b"_func_00401020@4", b"_func_00401060"]


def test_what_the_compiler_makes_for_a_function_keeps_its_own_name():
    """Visual C++ names a function's exception handler, unwind funclets, exception tables and local statics after
    the function (`__ehhandler$?func_00401000@@YAXXZ`, `?s@?1??func_00401000@@YAXXZ@4HA`). names.py gave them all
    the function's symbol, so the object defined it several times: the rebuild took a funclet for the function, and
    diffs showed the static as the function. Only the function itself (and a datum itself) is renamed now."""
    names = _template_tool("names")
    own = [b"?func_00401000@@YAXXZ", b"?func_00401020@Town@@QAEXH@Z", b"?D_00405000@@3HA", b"_func_00401040",
           b"@func_00401060@8", b"_func_00401080@4", b"_D_00405004", b"?D_00405008@?1??func_00401000@@YAXXZ@4HA"]
    assert [names.address_of(sym, {}) for sym in own] == [
        b"func_00401000", b"func_00401020", b"D_00405000", b"func_00401040", b"func_00401060", b"func_00401080",
        b"D_00405004", b"D_00405008"]  # (the last: a local static the agent named after the datum it is)
    held = [b"__ehhandler$?func_00401000@@YAXXZ", b"__unwindfunclet$?func_00401000@@YAXXZ$0",
            b"__ehfuncinfo$?func_00401000@@YAXXZ", b"__catch$?func_00401000@@YAXXZ$0",
            b"__tryblocktable$?func_00401000@@YAXXZ", b"__unwindtable$?func_00401000@@YAXXZ",
            b"?s@?1??func_00401000@@YAXXZ@4HA", b"?$S1@?1??func_00401000@@YAXXZ@4IA",
            b"?s@?1??Load@D_00405000@@QAEXXZ@4HA", b"?Load@?$Holder@$1?D_00405000@@3HA@@QAEXXZ"]
    for sym in held:
        assert names.address_of(sym, {}) is None, sym
        assert names.address_of(sym, {b"UpdateTown": b"func_00401000"}) is None, sym
    assert names.address_of(b"D_140003000", {}, wide=True) == b"D_140003000"  # x64's C names: no underscore
    # C that names a function as its symbol is spelled (`int __fastcall _func_00401000(int, int)`, an agent copying
    # the row's name) is still that function, as before #345: Visual C++ adds its own underscore or @ to it
    spelled = [b"__func_00401000", b"@_func_00401000@8", b"__func_00401000@8", b"?_func_00401000@@YAXXZ", b"__D_00405000"]
    assert [names.address_of(sym, {}) for sym in spelled] == [b"func_00401000"] * 4 + [b"D_00405000"]
    assert names.address_of(b"_func_140001000", {}, wide=True) == b"func_140001000"
    assert names.address_of(b"func_140001000", {}, wide=True) == b"func_140001000"
    assert names.address_of(b"__ehhandler$?func_140001000@@YAXXZ", {}, wide=True) is None
    # in the object: the function gets the original's symbol, what the compiler made for it keeps its name
    obj = _coff([b"?func_00401000@@YAXXZ", *held[:7], b"?D_00405000@@3HA"])
    out = names.rename(obj, {b"func_00401000": b"_func_00401000"})
    assert _coff_names(out) == [b"_func_00401000", *held[:7], b"_D_00405000"]
    # a 64-bit function with try/catch, as Visual C++ 2017 names its parts: the catch block is a function of its own
    # in .text$x, ?catch$0@?0??..., which a real game's object had defined as the function's symbol a second time
    x64 = [b"__catch$?func_140001000@@YAXPEAX@Z$0", b"?catch$0@?0??func_140001000@@YAXPEAX@Z@4HA",
           b"$unwind$?func_140001000@@YAXPEAX@Z", b"$pdata$?func_140001000@@YAXPEAX@Z",
           b"$cppxdata$?func_140001000@@YAXPEAX@Z", b"$stateUnwindMap$?func_140001000@@YAXPEAX@Z",
           b"$tryMap$?func_140001000@@YAXPEAX@Z", b"$handlerMap$0$?func_140001000@@YAXPEAX@Z",
           b"$ip2state$?func_140001000@@YAXPEAX@Z", b"$unwind$?catch$0@?0??func_140001000@@YAXPEAX@Z@4HA"]
    out = names.rename(_coff([b"?func_140001000@@YAXPEAX@Z", *x64]), {b"func_140001000": b"func_140001000"},
                       wide=True)
    assert _coff_names(out) == [b"func_140001000", *x64]


# C++ of our own with what Visual C++ names after a function: a local object with a destructor (an unwind funclet),
# try/catch (a catch block), a static set up by a call (its guard), and a datum named by its address
EH_SOURCE = """\
struct Guard { int *p; Guard(int *q) : p(q) { ++*p; } ~Guard() { --*p; } };
extern void may_throw(int n);
int D_00405000;
int func_00401010(int n) { Guard g(&D_00405000); may_throw(n); return n + 1; }
int func_00401040(int n) { try { may_throw(n); } catch (int e) { return e; } return 0; }
int *func_00401080(int n) { static int s = n * D_00405000; return &s; }
"""
EH_COMPILERS = [("msvc", "6.0"), ("msvc", "7.0"), ("msvc", "7.1"), ("msvc2005", "8.0"), ("msvc2005", "8.0SP1"),
                ("msvc2005", "9.0"), ("msvc2005", "9.0SP1"), ("msvc2005", "10.0"), ("msvc2005", "10.0SP1"),
                ("msvc2015", "14.16"), ("msvc2015", "14.16-x64")]


@pytest.mark.parametrize(("pack", "version"), EH_COMPILERS)
def test_each_visual_cpp_has_only_the_function_itself_renamed(tmp_path, own_wine_prefix, pack, version):
    """What each Visual C++ really names after a function (its exception handler, unwind funclets, catch blocks,
    exception tables, a static and its guard) keeps its name, and the function and the datum get the original's,
    each defined once: names.py once gave them all the function's name. Compiled here from our own C++ with the
    flags a project uses (/GX, /EHsc from 2005 on); skips where the pack (or wibo, or wine for 2017) isn't."""
    from decompnet import wine

    if toolchains.installed(pack) is None:
        pytest.skip(f"needs Visual C++ {version} ({pack}, proprietary)")
    wide = version.endswith("-x64")
    if sys.platform == "win32":
        runs, env = [], None
    elif pack == "msvc2015":
        if not _wine_ready():
            pytest.skip("needs wine for Visual C++ 2017")
        runs, env = [wine.find()], wine.environment(wine.prepare(log=lambda *_: None))
    elif toolchains.installed("wibo") is None:
        pytest.skip("needs wibo")
    else:
        runs, env = [str(toolchains.binary("wibo"))], None
    folder = toolchains.path(pack) / version
    cl = next(p for p in (folder / "Bin").iterdir() if p.name.lower() == "cl.exe")
    (tmp_path / "eh.cpp").write_text(EH_SOURCE)
    eh = "/GX" if version in ("6.0", "7.0", "7.1") else "/EHsc"
    done = subprocess.run([*runs, str(cl), "/nologo", "/c", "/O2", eh, "eh.cpp"], cwd=tmp_path, env=env,
                          capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    assert done.returncode == 0 and (tmp_path / "eh.obj").exists(), done.stdout + done.stderr
    obj = (tmp_path / "eh.obj").read_bytes()
    names, rebuild = _template_tool("names"), _template_tool("rebuild")
    lead = "" if wide else "_"
    original = {b"func_00401010": f"{lead}func_00401010".encode(), b"func_00401040": f"{lead}func_00401040".encode(),
                b"func_00401080": f"{lead}func_00401080".encode(), b"D_00405000": f"{lead}D_00405000".encode()}
    renamed = names.rename(obj, original, wide=wide)
    before, after = _coff_names(obj), _coff_names(renamed)
    _, symbols = rebuild.read_coff(renamed)
    defined = [s[0].encode() for s in symbols if s and s[2] > 0]
    for target in original.values():  # each function and the datum: the original's name, defined once
        assert defined.count(target) == 1, (version, target, [n for n in before if target.lstrip(b"_") in n])
    made = [(b, a) for b, a in zip(before, after) if b != a]
    assert all(a in original.values() for _, a in made), (version, made)
    # what the compiler made for them holds their names and keeps it (and this compiler did make some)
    kept = [b for b, a in zip(before, after) if b == a and re.search(rb"func_004010[148]0|D_00405000", b)]
    assert kept, (version, before)


def test_the_rebuild_compares_a_functions_own_code_not_a_funclet_of_the_same_name():
    """An object names.py gave several definitions of one symbol (a function and its unwind funclet in .text$x):
    from_c kept the last one as the function, so a function with exception handling never rebuilt from its C."""
    rebuild = _template_tool("rebuild")
    code = bytes.fromhex("33c0c3").ljust(0x10, b"\xcc")  # xor eax, eax; ret
    program = rebuild.Program({"units": {"t": [{"name": "_func_00401000", "addr": TEXT, "relocs": []}]}},
                              _tiny_exe(code))
    funclet = bytes.fromhex("b801000000c3")  # mov eax, 1; ret: not the game's code
    for order in ([(".text", code[:3]), (".text$x", funclet)], [(".text$x", funclet), (".text", code[:3])]):
        obj = _coff_with_sections(order, [(b"_func_00401000", 0, 1, 0x20), (b"_func_00401000", 0, 2, 0x20)])
        assert rebuild.from_c(program, obj, {"_func_00401000": 0x10}) == {"_func_00401000": code[:3]}, order


def _coff_with_sections(sections: list[tuple[str, bytes]], symbols: list[tuple[bytes, int, int, int]]) -> bytes:
    """A 32-bit COFF object with these sections (name, code; no relocations) and symbols (name, value, section
    number, type; long names in the string table)."""
    at = 20 + 40 * len(sections)
    head, body = b"", b""
    for name, data in sections:
        head += struct.pack("<8sIIIIIIHHI", name.encode(), 0, 0, len(data), at + len(body), 0, 0, 0, 0, 0x60000020)
        body += data
    strings, table = bytearray(4), b""
    for name, value, section, typ in symbols:
        table += struct.pack("<II", 0, len(strings)) + struct.pack("<IhHBB", value, section, typ, 2, 0)
        strings += name + b"\0"
    struct.pack_into("<I", strings, 0, len(strings))
    return (struct.pack("<HHIIIHH", 0x14C, len(sections), 0, at + len(body), len(symbols), 0, 0) + head + body
            + table + bytes(strings))


def _coff(symbols: list[bytes]) -> bytes:
    """A COFF object with no sections, only these symbols (long names in the string table)."""
    strings, table = bytearray(4), b""
    for name in symbols:
        table += struct.pack("<II", 0, len(strings)) + struct.pack("<IhHBB", 0, 0, 0x20, 2, 0)
        strings += name + b"\0"
    struct.pack_into("<I", strings, 0, len(strings))
    return struct.pack("<HHIIIHH", 0x14C, 0, 0, 20, len(symbols), 0, 0) + table + bytes(strings)


def _coff_names(data: bytes) -> list[bytes]:
    at, count = struct.unpack_from("<II", data, 8)
    strings = data[at + 18 * count:]
    out = []
    for i in range(count):
        raw = data[at + 18 * i:at + 18 * i + 8]
        off = struct.unpack_from("<I", raw, 4)[0] if raw[:4] == b"\0\0\0\0" else None
        out.append(strings[off:strings.index(b"\0", off)] if off is not None else raw.rstrip(b"\0"))
    return out


def test_a_pc_symbol_is_renamed_by_its_address_in_functions_json(tmp_path):
    from decompnet.forks.project import ForkError

    conf = tmp_path / "config" / "v"
    conf.mkdir(parents=True)
    (conf / "functions.json").write_text(json.dumps(
        {"units": {"a": [{"name": "_func_00401000@8", "addr": 0x401000, "relocs": []}]}}, indent=1))
    fp, pc = ForkProject(tmp_path), consoles.get("pc")
    assert list(pc.rename_symbol(fp, "v", "_func_00401000@8", "UpdateTown")) == [conf / "functions.json"]
    assert pc.real_names(fp, "v") == {"_func_00401000@8": "UpdateTown"}  # by the report's name
    pc.rename_symbol(fp, "v", "UpdateTown", "Town_Update")  # again, by the name it has
    pc.rename_symbol(fp, "v", "D_00405000", "g_town")
    assert json.loads((conf / "functions.json").read_text())["names"] == {"D_00405000": "g_town",
                                                                         "func_00401000": "Town_Update"}
    for old, new in (("func_00409999", "Nowhere"), ("nothing", "Other"), ("D_00405004", "g_town")):
        with pytest.raises(ForkError):
            pc.rename_symbol(fp, "v", old, new)
    # however the source spells it: the report's decorated name, a method, not a longer address
    pattern = pc.rename_pattern("_func_00401000@8")
    assert re.sub(pattern, "T", "void Town::func_00401000(int); _func_00401000(); func_004010001();") == \
        "void Town::T(int); T(); func_004010001();"


def test_two_renames_at_once_both_reach_every_file(tmp_path, monkeypatch):
    """Eight polishing helpers renamed at once: each read the files before taking the project's lock and wrote them
    back after, undoing the renames made meanwhile in some files and not others, and an Xbox game's harness link lost
    six functions. Here both start while something else (a build) holds the project."""
    import threading

    from decompnet.app.engine import RomNetwork
    from decompnet.forks.project import Unit

    net = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    root = tmp_path / "ws" / "p"
    (root / "config" / "v").mkdir(parents=True)
    (root / "config" / "v" / "functions.json").write_text(json.dumps({"units": {"u": [
        {"name": "_func_00401000", "addr": 0x401000, "relocs": []},
        {"name": "_func_00401010", "addr": 0x401010, "relocs": []}]}}, indent=1))
    (root / "src" / "auto").mkdir(parents=True)
    source = root / "src" / "auto" / "u.cpp"
    source.write_text("int func_00401000(int x) { return x; }\nint func_00401010(int x) { return func_00401000(x); }\n")
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "origin": "scratch", "version": "v",
                                                  "platform": "pc", "ready": True}, "x")
    report = {"units": [{"name": "u", "functions": [{"name": n, "size": "8", "fuzzy_match_percent": 100.0}
                                                    for n in ("_func_00401000", "_func_00401010")]}]}
    monkeypatch.setattr(ForkProject, "report", lambda self: report)
    monkeypatch.setattr(ForkProject, "units", lambda self: [Unit("u", None, None, "src/auto/u.cpp", False, None)])
    monkeypatch.setattr(ForkProject, "setup_commands", lambda self, version: [])
    monkeypatch.setattr(ForkProject, "git", lambda self, *args: "")
    net.forks.sync("p", log=lambda *_: None)
    agent, _ = net.local_agent("claude-1")
    said = {}
    first = threading.Thread(target=lambda: said.update(a=net.rename_symbol(agent, "p", "_func_00401000", "Identity")))
    second = threading.Thread(target=lambda: said.update(b=net.rename_symbol(agent, "p", "_func_00401010", "Pass")))
    with net.forks._tree(net.project_row("p")).exclusive():  # a build holds the project while both start
        first.start()
        second.start()
        first.join(0.5)  # (they wait for it now; before, each read the files here)
    first.join(10)
    second.join(10)
    assert said["a"].startswith("✅") and said["b"].startswith("✅"), said
    assert source.read_text() == "int Identity(int x) { return x; }\nint Pass(int x) { return Identity(x); }\n"
    names = json.loads((root / "config" / "v" / "functions.json").read_text())["names"]
    assert names == {"func_00401000": "Identity", "func_00401010": "Pass"}


def test_new_build_tools_that_lose_a_match_are_taken_back(tmp_path, monkeypatch):
    """The template's tools reach every project at the next app start (WindowsPC.on_start). The rebuild check never
    looked at matches, and the sync after it reopened any matched function that scored lower with the new tools:
    its C stayed in git, but it showed as open again and agents could start rewriting C that was right. Now the
    matched functions are measured with the new tools, and one that drops takes them back and is named in the feed."""
    from decompnet.app.engine import RomNetwork
    from decompnet.forks.project import Unit

    net = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    root = tmp_path / "ws" / "p"
    (root / "config" / "v").mkdir(parents=True)
    (root / "config" / "v" / "functions.json").write_text(json.dumps({"units": {"u": [
        {"name": "_func_00401000", "addr": 0x401000, "relocs": []},
        {"name": "_func_00401010", "addr": 0x401010, "relocs": []}]}}, indent=1))
    (root / "tools").mkdir()
    names = root / "tools" / "names.py"
    names.write_text("old\n")
    (root / ".decomp.wtf.json").write_text(json.dumps({"version": "v"}))
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "origin": "scratch", "version": "v",
                                                  "platform": "pc", "ready": True}, "x")
    scores = {"old\n": (100.0, 50.0), "loses\n": (90.0, 100.0), "keeps\n": (100.0, 100.0)}

    def report(self):  # (what the tools in tools/names.py make of the two functions)
        return {"units": [{"name": "u", "functions": [
            {"name": name, "size": "8", "fuzzy_match_percent": score}
            for name, score in zip(("_func_00401000", "_func_00401010"), scores[names.read_text()])]}]}

    def git(self, *args):  # (undo's checkout puts back what HEAD has)
        if args[:2] == ("checkout", "HEAD"):
            names.write_text("old\n")
        return True, ""

    monkeypatch.setattr(ForkProject, "report", report)
    monkeypatch.setattr(ForkProject, "units", lambda self: [Unit("u", None, None, "src/auto/u.cpp", False, None)])
    monkeypatch.setattr(ForkProject, "setup_commands", lambda self, version: [])
    monkeypatch.setattr(ForkProject, "build_all", lambda self, log=None, failed=None: (True, ""))
    monkeypatch.setattr(ForkProject, "git", git)
    monkeypatch.setattr(type(consoles.get("pc")), "check_rebuild",
                        lambda self, fp, version, log=print: {"identical": True})
    net.forks.sync("p", log=lambda *_: None)

    def status() -> dict[str, str]:
        return {r["name"]: r["status"] for r in net.store.all("SELECT name, status FROM functions")}
    assert status() == {"_func_00401000": "matched", "_func_00401010": "open"}

    def tools(text):
        def step(fp):
            names.write_text(text)
            return "its build has the fixes"
        return step
    # a tools change that loses a match is taken back, the match stays, and the feed names it
    assert net.forks.reanalyse("p", tools("loses\n"), paths=("tools",), log=lambda *_: None, matches=True) is None
    assert names.read_text() == "old\n"
    assert status() == {"_func_00401000": "matched", "_func_00401010": "open"}
    said = net.store.all("SELECT detail FROM events WHERE kind='analysis' ORDER BY id")[-1]["detail"]
    assert "taken back" in said and "1 matched function no longer matched with it (_func_00401000)" in said, said
    # one that keeps every match is kept, and what it matches now is measured
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None,
                               matches=True) == "its build has the fixes"
    assert names.read_text() == "keeps\n"
    assert status() == {"_func_00401000": "matched", "_func_00401010": "matched"}


def _tools_project(tmp_path, monkeypatch):
    """A PC project of two units, u (_func_00401000) and w (_func_00402000), both matched, on a stand-in build: what
    its tools do is the text of tools/names.py, `state["broken"]` the units whose source doesn't compile (an agent's
    edit), `state["setup"]` whether its setup runs (True whatever is broken; "sources": not while a unit's source
    doesn't compile, naming each one, as `ninja prepare` does; False: never, naming nothing), `state["head"]` what
    HEAD's tools/names.py says, `state["runs"]` how many setup commands ran. "breaks" tools break w, "breaks u" u,
    "flaky" ones make objdiff fail, "crashes" ones crash configure, "hangs" ones are stopped out of time after naming
    what failed, "moves" ones name the objects from another folder (build/new/ for build/old/)."""
    from decompnet.app.engine import RomNetwork
    from decompnet.forks.objdiff import ObjdiffError
    from decompnet.forks.project import Unit

    net = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    root = tmp_path / "ws" / "p"
    (root / "config" / "v").mkdir(parents=True)
    (root / "config" / "v" / "functions.json").write_text(json.dumps({"units": {
        "u": [{"name": "_func_00401000", "addr": 0x401000, "relocs": []}],
        "w": [{"name": "_func_00402000", "addr": 0x402000, "relocs": []}]}}, indent=1))
    (root / "tools").mkdir()
    names = root / "tools" / "names.py"
    names.write_text("old\n")
    (root / ".decomp.wtf.json").write_text(json.dumps({"version": "v"}))
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "origin": "scratch", "version": "v",
                                                  "platform": "pc", "ready": True}, "x")
    state = {"broken": set(), "setup": True, "head": "old\n", "runs": 0}

    def broken() -> set[str]:
        text = names.read_text()
        return state["broken"] | ({"w"} if text == "breaks\n" else set()) | ({"u"} if text == "breaks u\n" else set())

    def build_all(self, log=None, failed=None):  # (-k 0: every unit it can, the ones that fail named)
        if failed is not None:
            failed.extend(sorted(broken()))
        return not broken(), ""

    def run(self, cmd, log=print, failed=None, stopped=None, **kw):
        state["runs"] += 1
        if cmd[:1] == ["configure"] and names.read_text() == "crashes\n":
            return False, "configure failed"
        if failed is not None and state["setup"] == "sources" and broken():
            folder = "build/new/" if names.read_text() == "moves\n" else "build/old/"
            # (ninja -k 0 names each unit's object whose source it left)
            failed.extend(f"{folder}{t}.obj" if t in ("u", "w") else t for t in sorted(broken()))
        if cmd[:1] == ["ninja"] and names.read_text() == "hangs\n":
            if stopped is not None:
                stopped.append(True)
            return False, "stopped: the build didn't finish"
        return state["setup"] is True or state["setup"] == "sources" and not broken(), ""

    def report(self):  # (a unit that didn't build has no object: objdiff scores its function 0)
        if names.read_text() == "flaky\n":
            raise ObjdiffError("objdiff stopped")
        return {"units": [{"name": unit, "functions": [{"name": fn, "size": "8",
                                                         "fuzzy_match_percent": 0.0 if unit in broken() else 100.0}]}
                          for unit, fn in (("u", "_func_00401000"), ("w", "_func_00402000"))]}

    def git(self, *args):  # (undo's checkout puts back what HEAD has; diff says whether names.py differs from it)
        if args[:2] == ("checkout", "HEAD"):
            names.write_text(state["head"])
        if args[:1] == ("diff",) and names.read_text() != state["head"]:
            return True, "tools/names.py"
        return True, ""

    monkeypatch.setattr(ForkProject, "report", report)
    monkeypatch.setattr(ForkProject, "units", lambda self: [Unit("u", None, None, "src/auto/u.cpp", False, None),
                                                            Unit("w", None, None, "src/auto/w.cpp", False, None)])
    monkeypatch.setattr(ForkProject, "failed_units",
                        lambda self, targets: {Path(t).name.removesuffix(".obj") for t in targets} & {"u", "w"})
    monkeypatch.setattr(ForkProject, "setup_commands", lambda self, version: [["configure"], ["ninja", "prepare"]])
    monkeypatch.setattr(ForkProject, "run", run)
    monkeypatch.setattr(ForkProject, "build_all", build_all)
    monkeypatch.setattr(ForkProject, "git", git)
    monkeypatch.setattr(type(consoles.get("pc")), "check_rebuild",
                        lambda self, fp, version, log=print: {"identical": True})
    net.forks.sync("p", log=lambda *_: None)
    assert _statuses(net) == {"_func_00401000": "matched", "_func_00402000": "matched"}

    def tools(text):
        def step(fp):
            names.write_text(text)
            return "its build has the fixes"
        return step
    return net, names, state, tools


def _statuses(net) -> dict[str, str]:
    return {r["name"]: r["status"] for r in net.store.all("SELECT name, status FROM functions")}


def _last_feed(net) -> str:
    return net.store.all("SELECT detail FROM events WHERE kind='analysis' ORDER BY id")[-1]["detail"]


def test_a_unit_that_did_not_build_before_new_tools_does_not_take_them_back(tmp_path, monkeypatch):
    """An agent left w's source mid-edit when the app started, so w doesn't build, with the new tools or without.
    The guard counted w's matched function as lost, took good tools back, blamed them in the feed, and the start
    recorded them as tried. A unit that didn't build before the tools isn't their doing: they're kept, and sync
    reopens w's function as any measure does while its source doesn't compile. A unit the tools break still takes
    them back, named."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    state["broken"] = {"w"}
    again: list[str] = []
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None, matches=True,
                               again=again) == "its build has the fixes"
    assert again == [] and names.read_text() == "keeps\n"
    assert _statuses(net) == {"_func_00401000": "matched", "_func_00402000": "open"}
    # w builds again (the agent fixed it), and tools that break it are what's taken back
    names.write_text("old\n")
    state["broken"] = set()
    net.forks.sync("p", log=lambda *_: None)
    assert net.forks.reanalyse("p", tools("breaks\n"), paths=("tools",), log=lambda *_: None, matches=True,
                               again=again) is None
    assert again == [] and names.read_text() == "old\n"
    assert "1 matched function no longer matched with it (_func_00402000)" in _last_feed(net), _last_feed(net)
    assert _statuses(net) == {"_func_00401000": "matched", "_func_00402000": "matched"}


def test_new_tools_objdiff_cannot_measure_are_taken_back_for_now(tmp_path, monkeypatch):
    """objdiff failing to measure the project with the new tools counted every match as lost: the feed named every
    matched function and the start recorded the tools as tried. Now the tools are taken back for now, the feed says
    objdiff couldn't measure, no match is touched, and the caller is told to try again."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    again: list[str] = []
    assert net.forks.reanalyse("p", tools("flaky\n"), paths=("tools",), log=lambda *_: None, matches=True,
                               again=again) is None
    assert again == ["objdiff couldn't measure the project"] and names.read_text() == "old\n"
    said = _last_feed(net)
    assert "taken back for now: objdiff couldn't measure the project" in said and "_func_" not in said, said
    assert _statuses(net) == {"_func_00401000": "matched", "_func_00402000": "matched"}


def test_new_tools_for_a_project_that_does_not_build_either_way_are_taken_back_for_now(tmp_path, monkeypatch):
    """A source that doesn't compile stops the project's setup (`ninja prepare`), with the new tools or without:
    the feed said the game "no longer built" with them, and the start recorded them as tried. Now it says the game
    doesn't build either way, and the caller is told to try again. Setup failing only with the tools is theirs."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    state["setup"] = False
    again: list[str] = []
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None, matches=True,
                               again=again) is None
    assert again == ["the project doesn't build"] and names.read_text() == "old\n"
    assert "doesn't build with it, and doesn't without it either" in _last_feed(net), _last_feed(net)
    assert _statuses(net) == {"_func_00401000": "matched", "_func_00402000": "matched"}


LEFT_ASIDE = "; 1 source file that didn't build before it still doesn't (src/auto/w.cpp): left aside"


def test_a_source_that_doesnt_compile_no_longer_takes_every_change_back(tmp_path, monkeypatch):
    """One source an agent left mid-edit stopped the project's setup (`ninja prepare` runs without -k), with a change
    or without it, so every analysis step and the build tools were taken back with "the game no longer built with
    it", whatever the change was, and the start recorded them as tried. Now the project is set up before the change
    and after it with the build going on past such sources: a change is taken back only for a unit that built before
    and doesn't with it, named in the feed and to an agent that proposed it; the sources that didn't build before
    still don't, and the feed says they were left aside. A change to a project that builds costs one build, and a
    step with nothing to change none."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    state["broken"], state["setup"] = {"w"}, "sources"
    again: list[str] = []
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None, matches=True,
                               again=again) == "its build has the fixes" + LEFT_ASIDE
    assert again == [] and names.read_text() == "keeps\n" and _last_feed(net) == "its build has the fixes" + LEFT_ASIDE
    # a step of the analysis (its config changes), with the same source still not compiling
    def found(fp):
        (fp.root / "config" / "v" / "found.txt").write_text("a function Ghidra hadn't found\n")
        return "1 more function found"
    assert net.forks.reanalyse("p", found, log=lambda *_: None) == "1 more function found" + LEFT_ASIDE
    # w builds again (the agent fixed it): a change that breaks it is the change's doing, and it's named
    state["broken"] = set()
    why: list[str] = []
    again = []
    assert net.forks.reanalyse("p", tools("breaks\n"), paths=("tools",), log=lambda *_: None,
                               again=again, why=why) is None
    assert again == [] and names.read_text() == "old\n"  # (the stand-in's HEAD)
    assert why == ["the game no longer built with it (src/auto/w.cpp no longer compiles)"]
    assert _last_feed(net) == ("a new analysis of the game (its build has the fixes) was taken back: the game no longer "
                               "built with it (src/auto/w.cpp no longer compiles)")
    # a build that fails where it did before, and for a unit more with the change: the change's doing too
    state["broken"] = {"w"}
    why, again = [], []
    assert net.forks.reanalyse("p", tools("breaks u\n"), paths=("tools",), log=lambda *_: None,
                               again=again, why=why) is None
    assert again == [] and why == ["the game no longer built with it (src/auto/u.cpp no longer compiles)"]
    # a configure crash (no target named) isn't masked by w failing before, and isn't blamed on "without it either"
    why, again = [], []
    assert net.forks.reanalyse("p", tools("crashes\n"), paths=("tools",), log=lambda *_: None,
                               again=again, why=why) is None
    assert again == [] and why == ["the game no longer built with it"]
    assert "taken back: the game no longer built with it" in _last_feed(net)
    # a broken file that isn't a unit in objdiff.json (a stray source in src/auto/): still left aside, named by target
    state["broken"] = {"build/v/src/auto/stray.obj"}
    names.write_text("old\n")
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None) == (
        "its build has the fixes; 1 build target that didn't build before it still doesn't "
        "(build/v/src/auto/stray.obj): left aside")
    assert names.read_text() == "keeps\n"  # (put back after the build without it)
    # w and the stray file: both named, each as what it is
    state["broken"] = {"w", "build/v/src/auto/stray.obj"}
    names.write_text("old\n")
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None) == (
        "its build has the fixes; 1 source file and 1 build target that didn't build before it still don't "
        "(src/auto/w.cpp, build/v/src/auto/stray.obj): left aside")
    # a project that builds: one setup (configure, ninja) for the change, none for a step with nothing to change
    state["broken"], state["runs"] = set(), 0
    names.write_text("old\n")
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None) == "its build has the fixes"
    assert state["runs"] == 2
    state["runs"] = 0
    assert net.forks.reanalyse("p", lambda fp: None, log=lambda *_: None) is None and state["runs"] == 0


def test_a_broken_source_excuses_a_change_only_where_the_build_says_so(tmp_path, monkeypatch):
    """What a change is excused for when a source doesn't compile, and what it isn't: a unit whose object moved to
    another folder with it is the same unit (compared by unit, not by target name); a setup stopped out of time names
    only what it got to, so it excuses nothing; no unit building at all checks nothing, so the change is taken back
    for now, to be tried again; and a setup that crashed without the change can't say what failed there, so what
    fails with it isn't counted against it (a change that mends the setup is kept)."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    state["broken"], state["setup"] = {"w"}, "sources"
    # w's object is build/old/w.obj without the change and build/new/w.obj with it: still w, still left aside
    assert net.forks.reanalyse("p", tools("moves\n"), paths=("tools",), log=lambda *_: None) == (
        "its build has the fixes" + LEFT_ASIDE)
    assert names.read_text() == "moves\n"
    # stopped out of time after naming w: what it didn't get to is unknown, so it's the change's doing
    names.write_text("old\n")
    why: list[str] = []
    again: list[str] = []
    assert net.forks.reanalyse("p", tools("hangs\n"), paths=("tools",), log=lambda *_: None, again=again,
                               why=why) is None
    assert why == ["the game no longer built with it"] and again == [] and names.read_text() == "old\n"
    # no unit builds, with the change or without it: nothing to check, so taken back for now
    state["broken"], why, again = {"u", "w"}, [], []
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None, matches=True,
                               again=again, why=why) is None
    assert again == ["the project doesn't build"] and names.read_text() == "old\n"
    assert why == ["the game doesn't build with it, and doesn't without it either, so that isn't its doing"]
    assert "taken back for now" in _last_feed(net)
    # configure crashes without the change (HEAD's tools), and with it only w fails: kept, w left aside, and the
    # feed doesn't say w failed before (that build never got that far)
    state["broken"], state["head"] = {"w"}, "crashes\n"
    names.write_text("crashes\n")
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None) == (
        "its build has the fixes; 1 source file doesn't build with it (src/auto/w.cpp): left aside, as the "
        "project's setup failed without it")
    assert names.read_text() == "keeps\n"


def test_a_build_stopped_without_the_change_excuses_nothing(tmp_path, monkeypatch):
    """A build without the change that was stopped for time or memory named only what it got to, so it can't say
    what failed before: a change whose build fails is taken back for now, to be tried again, never kept with what it
    broke called "left aside" (a busy machine's slow build excused tools that broke u and reopened u's match)."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    state["setup"], state["head"] = "sources", "hangs\n"
    for matches in (False, True):
        names.write_text("hangs\n")
        why: list[str] = []
        again: list[str] = []
        assert net.forks.reanalyse("p", tools("breaks u\n"), paths=("tools",), log=lambda *_: None, matches=matches,
                                   again=again, why=why) is None
        assert why == ["the game's build without it was stopped before its end (out of time or memory), so what "
                       "fails with it can't be told apart from what failed before"]
        assert again == ["the project's build was stopped"] and names.read_text() == "hangs\n"
        assert "taken back for now" in _last_feed(net)
        assert _statuses(net) == {"_func_00401000": "matched", "_func_00402000": "matched"}


def test_new_tools_that_mend_a_crashed_setup_still_keep_their_matches(tmp_path, monkeypatch):
    """A setup that crashed without the change excuses the units that fail with it, so a change that mends it can be
    kept; but a matched function it no longer builds is still counted: the match guard isn't excused by the crash."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    state["setup"], state["head"] = "sources", "crashes\n"
    names.write_text("crashes\n")
    why: list[str] = []
    assert net.forks.reanalyse("p", tools("breaks u\n"), paths=("tools",), log=lambda *_: None, matches=True,
                               why=why) is None
    assert why == ["1 matched function no longer matched with it (_func_00401000)"]
    assert names.read_text() == "crashes\n"
    assert _statuses(net) == {"_func_00401000": "matched", "_func_00402000": "matched"}


def test_a_rebuild_check_that_needs_every_source_waits_for_a_broken_one(tmp_path, monkeypatch):
    """A console whose rebuild check links the whole game (DS's `ninja rom`, GameCube's checksum) fails it while any
    source doesn't compile. A change whose build failed only where it did without it was then blamed for that ("no
    longer rebuilt byte for byte") and not tried again; now it's taken back for now, the reason said, and the
    rebuild the project shows stays what it was."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    pc = type(consoles.get("pc"))
    monkeypatch.setattr(pc, "partial_rebuild_check", False)
    monkeypatch.setattr(pc, "check_rebuild", lambda self, fp, version, log=print: (
        {"identical": not state["broken"], "detail": "identical" if not state["broken"] else "w.cpp:1: error"}))
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None) is not None
    shown_before = json.loads((names.parents[1] / ".decomp.wtf.json").read_text())["rebuild"]
    names.write_text("old\n")
    state["broken"], state["setup"] = {"w"}, "sources"
    why: list[str] = []
    again: list[str] = []
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None, why=why,
                               again=again) is None
    assert why == ["its rebuild can't be checked while src/auto/w.cpp doesn't build (as without it), so that isn't "
                   "its doing"]
    assert again == ["the project doesn't build"] and names.read_text() == "old\n"
    assert "taken back for now" in _last_feed(net)
    assert json.loads((names.parents[1] / ".decomp.wtf.json").read_text())["rebuild"] == shown_before
    # PC's check works with a broken source (it keeps the object it had): the same change is kept there
    monkeypatch.setattr(pc, "partial_rebuild_check", True)
    monkeypatch.setattr(pc, "check_rebuild", lambda self, fp, version, log=print: {"identical": True})
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None) == (
        "its build has the fixes" + LEFT_ASIDE)


def test_a_change_whose_second_build_is_stopped_is_taken_back(tmp_path, monkeypatch):
    """When the build with the change fails only where it did without it, the change is put back and built again
    for the checks; that build stopped out of time left the checks looking at a half-built project, and the change
    was kept on the first build's word."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    state["broken"], state["setup"] = {"w"}, "sources"
    run, ninjas = ForkProject.run, []

    def stops_the_second(self, cmd, log=print, failed=None, stopped=None, **kw):
        if cmd[:1] == ["ninja"] and names.read_text() == "keeps\n":
            ninjas.append(cmd)
            if len(ninjas) == 2:
                if stopped is not None:
                    stopped.append(True)
                return False, "stopped: the build didn't finish"
        return run(self, cmd, log=log, failed=failed, stopped=stopped, **kw)

    monkeypatch.setattr(ForkProject, "run", stops_the_second)
    assert net.forks.reanalyse("p", tools("keeps\n"), paths=("tools",), log=lambda *_: None) is None
    assert len(ninjas) == 2 and names.read_text() == "old\n"
    assert _last_feed(net).endswith("taken back: the game no longer built with it")


@pytest.mark.skipif(os.name == "nt", reason="a file's mode bits are POSIX's")
def test_a_change_put_back_after_the_build_without_it_keeps_its_files_modes(tmp_path, monkeypatch):
    """The step's files are taken away for the build without the change and put back after: git's checkout gives
    them HEAD's mode, so a tool the step made runnable came back without its x bit."""
    net, names, state, tools = _tools_project(tmp_path, monkeypatch)
    state["broken"], state["setup"] = {"w"}, "sources"
    names.chmod(0o644)
    git = ForkProject.git

    def checkout_gives_heads_mode(self, *args):
        out = git(self, *args)
        if args[:2] == ("checkout", "HEAD"):
            names.chmod(0o644)
        return out

    monkeypatch.setattr(ForkProject, "git", checkout_gives_heads_mode)
    step = tools("keeps\n")

    def runnable(fp):
        said = step(fp)
        names.chmod(0o755)
        return said

    assert net.forks.reanalyse("p", runnable, paths=("tools",), log=lambda *_: None) == (
        "its build has the fixes" + LEFT_ASIDE)
    assert names.read_text() == "keeps\n" and names.stat().st_mode & 0o777 == 0o755


def test_keep_going_adds_flag_for_ninja_and_make():
    """project.keep_going tells ninja -k 0 and make -k so one broken source doesn't stop the rest of setup; a command
    that already has one, or isn't ninja or make, stays as it is."""
    from decompnet.forks.project import keep_going

    assert keep_going(["ninja", "prepare"]) == ["ninja", "-k", "0", "prepare"]
    assert keep_going(["/tools/ninja", "-C", "sub", "all"]) == ["/tools/ninja", "-k", "0", "-C", "sub", "all"]
    assert keep_going(["ninja.exe", "prepare"]) == ["ninja.exe", "-k", "0", "prepare"]
    assert keep_going(["ninja", "-k", "0", "prepare"]) == ["ninja", "-k", "0", "prepare"]
    assert keep_going(["mingw32-make", "-j8"]) == ["mingw32-make", "-k", "-j8"]
    assert keep_going(["make.exe", "-k", "all"]) == ["make.exe", "-k", "all"]
    assert keep_going(["python", "configure.py"]) == ["python", "configure.py"] and keep_going([]) == []
    # (a flag already there, however it's spelled, isn't given twice)
    assert keep_going(["ninja", "-k0", "prepare"]) == ["ninja", "-k0", "prepare"]
    assert keep_going(["gmake", "--keep-going", "all"]) == ["gmake", "--keep-going", "all"]


def test_build_all_keeps_going_for_ninja_without_all_source_too(tmp_path, monkeypatch):
    """build_all says it goes on past sources that don't compile: a ninja project without dtk-template's all_source
    and a make.exe one did not (only `make`, `gmake` and `mingw32-make` by their exact name got -k)."""
    ran: list[list[str]] = []

    def run(self, cmd, log=print, failed=None, **kw):
        ran.append(cmd)
        return True, ""

    monkeypatch.setattr(ForkProject, "run", run)
    monkeypatch.setattr(ForkProject, "_all_source", lambda self: False)
    for make, want in (("ninja", ["-k", "0"]), ("make.exe", ["-k"])):
        monkeypatch.setattr(ForkProject, "objdiff_config",
                            lambda self, m=make: {"custom_make": m, "custom_args": ["x"]})
        ran.clear()
        ForkProject(tmp_path).build_all()
        assert ran[0][1:] == [*want, "x"], ran


@pytest.mark.parametrize(("reasons", "recorded"), [([], "new"), (["objdiff couldn't measure the project"], "old")])
def test_tools_taken_back_for_a_reason_not_theirs_are_tried_at_the_next_start(tmp_path, monkeypatch, reasons,
                                                                              recorded):
    """WindowsPC.on_start records the template's tools version once it has tried them, so they aren't tried again
    until they change: kept, or taken back for what they did. Taken back for a reason that isn't theirs
    (forkengine.reanalyse's `again`), the version isn't recorded, and the next start tries them again."""
    from decompnet.app.engine import RomNetwork
    from decompnet.consoles.pc import scratch

    net = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    root = tmp_path / "ws" / "p"
    (root / "orig").mkdir(parents=True)
    (root / "orig" / "v.exe").write_bytes(b"MZ")
    (root / ".decomp.wtf.json").write_text(json.dumps({"version": "v", "created": "from scratch",
                                                        "analysis": consoles.get("pc").ANALYSIS, "tools": "old"}))
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "origin": "scratch", "version": "v",
                                                  "platform": "pc", "ready": True}, "x")
    monkeypatch.setattr(scratch, "tools_version", lambda: "new")
    monkeypatch.setattr(scratch, "missing", lambda *args: None)
    asked = []

    def reanalyse(slug, step, paths=("config",), fix=False, log=print, matches=False, again=None):
        asked.append((paths, matches, again is not None))
        again.extend(reasons)
        return None
    monkeypatch.setattr(net.forks, "reanalyse", reanalyse)
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert asked == [(("tools",), True, True)]
    assert json.loads((root / ".decomp.wtf.json").read_text())["tools"] == recorded


def test_an_agents_constructor_and_destructor_name_the_functions_they_are(tmp_path, monkeypatch):
    """A Visual C++ game's small exception-using functions are often constructors and destructors, and a class's two
    are at two addresses: named after one address (func_004A8330::func_004A8330), only that one paired. Written as
    CFoo::CFoo for one function and CFoo::~CFoo for the other, each attempt gives its function that real name (here a
    stand-in build pairs a function by it, as tools/names.py does), committed with the match; an attempt undone takes
    its name back, and a name another function has is refused."""
    from decompnet.app import compile_tools
    from decompnet.app.engine import RomNetwork
    from decompnet.forks import objdiff
    from decompnet.forks.project import Unit
    from decompnet.network import NetworkError

    net = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    root = tmp_path / "ws" / "p"
    config = root / "config" / "v" / "functions.json"
    config.parent.mkdir(parents=True)
    functions = ["_func_00401000", "_func_00401020@4", "_func_00401040", "_func_00401060"]
    config.write_text(json.dumps({"units": {"u": [{"name": n, "addr": int(n[6:14], 16), "relocs": []}
                                                  for n in functions]}}, indent=1))
    (root / "src" / "auto").mkdir(parents=True)
    source = root / "src" / "auto" / "u.cpp"
    source.write_text("struct CFoo { CFoo(); ~CFoo(); int x; };\n"  # (edit_file puts classes in, before)
                      "struct CBar { CBar(); int x; };\nstruct CBaz { CBaz(); ~CBaz(); };\n")
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "origin": "scratch", "version": "v",
                                                  "platform": "pc", "ready": True}, "x")
    report = {"units": [{"name": "u", "functions": [{"name": n, "size": "8"} for n in functions]}]}
    unit = Unit("u", None, None, "src/auto/u.cpp", False, None)
    committed = []
    monkeypatch.setattr(ForkProject, "report", lambda self: report)
    monkeypatch.setattr(ForkProject, "units", lambda self: [unit])
    monkeypatch.setattr(ForkProject, "unit", lambda self, name: unit)
    monkeypatch.setattr(ForkProject, "linkable", lambda self: False)
    monkeypatch.setattr(ForkProject, "build_problem", lambda self: None)
    monkeypatch.setattr(ForkProject, "build_unit", lambda self, u, log=None: ("CBar::" not in source.read_text(), "C2059"))
    monkeypatch.setattr(ForkProject, "git", lambda self, *args: committed.append(args) or "")

    def diff(self, u, symbol):
        """What tools/names.py pairs: CFoo::~CFoo's code with the function functions.json names so."""
        given = json.loads(config.read_text()).get("names", {})
        scores = {n: 100.0 if (real := given.get(f"func_{n[6:14]}")) and csource.find(source.read_text(), real) else 50.0
                  for n in functions}
        return objdiff.FunctionDiff(symbol, scores[symbol], [], 8, scores, [], {})

    monkeypatch.setattr(ForkProject, "diff", diff)
    net.forks.sync("p", log=lambda *_: None)
    agent, _ = net.local_agent("claude-1")
    res = net.attempt(agent, "_func_00401000", "CFoo::CFoo() {\n    x = 0;\n}\n", "p")
    assert res["matched"], res["text"]
    assert ("add", "--", "src/auto/u.cpp", "config/v/functions.json") in committed  # the name goes with the match
    res = net.attempt(agent, "_func_00401020@4", "CFoo::~CFoo() {\n    x = 1;\n}\n", "p")
    assert res["matched"], res["text"]
    assert json.loads(config.read_text())["names"] == {"func_00401000": "CFoo::CFoo", "func_00401020": "CFoo::~CFoo"}
    text = source.read_text()
    assert "CFoo::CFoo() {" in text and "CFoo::~CFoo() {" in text
    # found by its new name at once, not from the next sync on (#393: the brief said to add the definition first)
    assert "CFoo::~CFoo() {" in compile_tools.brief(net, agent, "p", "_func_00401020@4")
    # again, as the function is named already: the same definition, no new name
    assert net.attempt(agent, "_func_00401020@4", "CFoo::~CFoo() {\n    x = 1; \n}\n", "p")["matched"]
    with pytest.raises(NetworkError, match="names another"):  # another function can't be CFoo's constructor
        net.attempt(agent, "_func_00401040", "CFoo::CFoo() {\n    x = 2;\n}\n", "p")
    res = net.attempt(agent, "_func_00401040", "CBar::CBar() {\n    x = 3;\n}\n", "p")
    assert "BUILD ERROR" in res["text"] and "func_00401040" not in json.loads(config.read_text())["names"]
    assert "CBar::CBar" not in source.read_text()
    # (two at once: which is the function?)
    with pytest.raises(NetworkError, match="complete definition"):
        net.attempt(agent, "_func_00401060", "CBaz::CBaz() {\n}\nCBaz::~CBaz() {\n}\n", "p")


def test_only_32_bit_x86_and_64_bit_x64_programs():
    assert not scratch_pe.is_pe(b"MZ" + bytes(0x3E))
    head = bytearray(0x200)
    head[:2], head[0x3C:0x40], head[0x80:0x84] = b"MZ", struct.pack("<I", 0x80), b"PE\0\0"
    struct.pack_into("<H", head, 0x84, 0x14C)
    struct.pack_into("<H", head, 0x98, 0x10B)
    assert scratch_pe.is_pe(bytes(head))
    struct.pack_into("<H", head, 0x84, 0x8664)  # x64, with a 32-bit program's optional header: no program at all
    assert not scratch_pe.is_pe(bytes(head))
    struct.pack_into("<H", head, 0x98, 0x20B)  # PE32+
    assert scratch_pe.is_pe(bytes(head))
    struct.pack_into("<H", head, 0x84, 0xAA64)  # 64-bit ARM
    assert not scratch_pe.is_pe(bytes(head))


def test_a_function_your_object_only_calls_is_not_in_your_build_not_a_match(monkeypatch):
    import json

    from decompnet.forks import objdiff

    # an object that calls F but doesn't define it (a unit whose definition went missing): objdiff lists the call's
    # undefined symbol under the function's name, with no size or code. The function's diff read 100% (its code
    # against nothing), the full report said not built, and every full measure reopened a function the next
    # compile "matched" again (63 times in 14 hours in one project)
    ins = [{"instruction": {"formatted": "mov eax, 1", "size": 5}}, {"instruction": {"formatted": "ret", "size": 1}}]
    left = {"symbols": [{"name": "?F@@YA_NXZ", "kind": "SYMBOL_FUNCTION", "size": "6", "instructions": ins}]}
    right = {"symbols": [{"name": "?F@@YA_NXZ", "kind": "SYMBOL_FUNCTION", "flags": {"global": True}},
                         {"name": "?G@@YAXXZ", "kind": "SYMBOL_FUNCTION", "size": "6", "instructions": ins}]}
    monkeypatch.setattr(objdiff, "_run", lambda *a, **k: json.dumps({"left": left, "right": right}))
    d = objdiff.diff(None, None, "?F@@YA_NXZ", cwd=Path("."))
    assert d.match_percent is None and not d.matched
    assert d.unit_scores["?F@@YA_NXZ"] is None
    # defined after its undefined copy: that's the one compared
    right["symbols"].append({"name": "?F@@YA_NXZ", "kind": "SYMBOL_FUNCTION", "size": "6", "match_percent": 100.0,
                             "instructions": ins})
    d = objdiff.diff(None, None, "?F@@YA_NXZ", cwd=Path("."))
    assert d.match_percent == 100.0 and d.matched


def _map(path: Path = MAP) -> dict[str, int]:
    """Symbol -> address of every function and variable, from the linker's map of the demo."""
    return {m.group(1): int(m.group(2), 16)
            for m in re.finditer(r"^\s+\S+\s+(\S+)\s+([0-9a-f]{8,16}) ", path.read_text(), re.M)}


def _addresses(path: Path = MAP) -> dict[str, str]:
    """The demo's C names -> the project's (func_<address>, D_<address>), from a build's map."""
    return {re.sub(r"^[_@]|@\d+$", "", s): (f"func_{a:08X}" if a < 0x402000 else f"D_{a:08X}")
            for s, a in _map(path).items() if not s.startswith("??") and s != "__fltused"}


def _by_address(path: Path = MAP):
    """The demo's C, written with the project's names."""
    rename = _addresses(path)
    pattern = re.compile(r"\b(" + "|".join(sorted(rename, key=len, reverse=True)) + r")\b")
    return lambda text: pattern.sub(lambda m: rename[m.group(1)], text)


DEMO_MATCHED = ("clamp_s32", "player_take_damage", "entity_default_hp", "settings_get", "mix_score")


def _demo_matched(net, slug: str, agent) -> list[str]:
    """The game's types in include/common.h and the demo's first functions matched (DEMO_MATCHED), as
    test_agents_match_functions makes them, for a test that counts on them: run alone (-k) or in another order, it
    makes them itself. What's done already is left alone: the types go in only when common.h hasn't them, and a
    function is attempted only when its row isn't matched, so in file order this changes nothing. Their rows' names
    (func_<address>, decorated), in DEMO_MATCHED's order."""
    syms, rename, sub = _map(), _addresses(), _by_address()
    common = Path(net.project_row(slug)["root"]) / "include" / "common.h"
    # (by its Player struct: a later rename, g_settings's, changes other lines of them)
    if "typedef struct Player {" not in common.read_text():
        header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
        header += "extern s32 g_settings[6];\n"
        assert net.forks.edit_file(agent, slug, "include/common.h", "", sub(header), "the game's types").startswith("✅")
    source = GAME.read_text() + (DEMO / "pcmain.c").read_text()
    matched = []
    for name in DEMO_MATCHED:
        decorated = next(s for s in syms if re.sub(r"^[_@]|@\d+$", "", s) == name)
        matched.append(decorated.replace(name, rename[name]))
        if net._function(matched[-1], slug)["status"] != "matched":
            res = net.attempt(agent, matched[-1], sub(csource.get(source, name)), slug)
            assert res["matched"], res["text"]
    return matched


@pytest.fixture(scope="module")
def pc(tmp_path_factory):
    from decompnet.app.engine import RomNetwork

    if not MAP.exists():  # (a build from before the map was symbols.map: its demoquest.map would name everything)
        subprocess.run([sys.executable, str(DEMO / "build.py")], check=True)
    work = tmp_path_factory.mktemp("pc")
    net = RomNetwork(work / "app.db", work)
    slug = net.import_rom(EXE, confirmed=True, log=lambda *_: None)
    return net, slug


@needs_tools
def test_every_function_is_found_with_its_extent(pc):
    net, slug = pc
    ov = net.overview(slug)
    assert ov["kind"] == "fork" and ov["origin"] == "scratch" and ov["platform"] == "pc" and ov["ready"]
    assert ov["rebuild"]["identical"]  # its code, put back together from the delinked functions, is the program's
    syms = {a: s for s, a in _map().items() if not s.startswith("??") and a < 0x402000}
    rows = net.store.all("SELECT name, size FROM functions WHERE project_id=?", net.project_row(slug)["id"])
    assert len(rows) == len(syms) == 19  # clamp_s32, which nothing calls, too: Ghidra misses it, the gap doesn't
    for name, size in ((r["name"], r["size"]) for r in rows):
        addr = int(re.search(r"func_([0-9A-F]{8})", name).group(1), 16)
        assert addr in syms
        assert name.startswith("@") == syms[addr].startswith("@") and name.endswith("@8") == syms[addr].endswith("@8")
    root = Path(net.project_row(slug)["root"])
    files = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True).stdout.split()
    assert files and not [f for f in files if f.startswith(("orig/", "build/"))]
    assert "config/demoquest/functions.json" in files and any(f.startswith("src/auto/") and f.endswith(".cpp") for f in files)


@needs_tools
def test_agents_match_functions(pc):
    net, slug = pc
    syms = _map()
    agent, _ = net.local_agent("pc-agent")
    rename = _addresses()
    sub = _by_address()
    source = GAME.read_text() + (DEMO / "pcmain.c").read_text()
    matched = _demo_matched(net, slug, agent)
    assert {n: net._function(n, slug)["status"] for n in matched} == {n: "matched" for n in matched}
    # C++: a class's method, whatever MSVC mangles its name to, pairs with the original's function
    abs_name = rename["abs_s32"]
    assert net.forks.edit_file(agent, slug, "include/common.h", "", f"struct Num {{ static s32 {abs_name}(s32 v); }};\n",
                               "a class").startswith("✅")
    res = net.attempt(agent, f"_{abs_name}", f"s32 Num::{abs_name}(s32 v) {{\n    return v < 0 ? -v : v;\n}}\n", slug)
    assert res["matched"], res["text"]
    # polishing: the comment saying what a function does goes into its file with it (an Xbox game's 18 polished
    # functions kept their definitions only), a new one replaces it, and a rewrite without one leaves it
    root = Path(net.project_row(slug)["root"])
    clamp = next(s for s in syms if re.sub(r"^[_@]|@\d+$", "", s) == "clamp_s32").replace("clamp_s32", rename["clamp_s32"])
    code = sub(csource.get(source, "clamp_s32")).strip() + "\n"
    file = next(p for p in (root / "src").rglob("*.c*") if csource.find(p.read_text(), rename["clamp_s32"]))

    def polish(comment: str) -> str:
        res = net.readability.submit(agent, slug, clamp, comment + code)
        assert "readable now" in res, res
        return file.read_text()

    text = polish("// Keeps v within lo and hi.\n")
    assert "// Keeps v within lo and hi.\n" + code.splitlines()[0] in text  # right above the definition
    text = polish("/* Clamps v to [lo, hi],\n   both ends included. */\n")
    assert "Keeps v within" not in text and text.count("both ends included. */\n" + code.splitlines()[0]) == 1
    code = code.replace("{", "{ /* the bounds are included */", 1)  # (other C than it has: a rewrite)
    text = polish("")
    assert "both ends included. */\n" + code.splitlines()[0] in text  # no comment sent: the file's stays
    with pytest.raises(NetworkError, match="Both bounds count"):  # not touching the definition, it wouldn't land
        net.readability.submit(agent, slug, clamp, "// Both bounds count.\n\n" + code.replace("the bounds", "bounds"))
    assert file.read_text() == text
    # only polishing's comments go in: a twin's note or an agent's scratch comment replaced a forked decomp's own
    res = net.attempt(agent, clamp, "// scratch\n" + code.replace("the bounds", "bounds"), slug)
    assert res["matched"], res["text"]
    text = file.read_text()
    assert "scratch" not in text and "both ends included. */\n" in text
    # real names: a __stdcall function and the global it reads renamed, both still match (an Xbox game's polishing
    # helpers were refused 31 renames); its row keeps the report's name and finds its code by the new one
    getter = next(s for s in syms if re.sub(r"^[_@]|@\d+$", "", s) == "settings_get")
    getter = getter.replace("settings_get", rename["settings_get"])
    assert net.rename_symbol(agent, slug, rename["g_settings"], "g_settings").startswith("✅")
    assert net.rename_symbol(agent, slug, getter, "settings_get").startswith("✅")
    texts = "".join(p.read_text() for p in (root / "src").rglob("*.c*")) + (root / "include" / "common.h").read_text()
    assert "settings_get(" in texts and rename["settings_get"] not in texts and rename["g_settings"] not in texts
    fn = net._function(getter, slug)
    assert fn["status"] == "matched" and json.loads(fn["meta"])["real"] == "settings_get"
    assert net._function("settings_get", slug)["id"] == fn["id"]
    # a renamed global is read by its new name (a helper that named one could no longer read_data it)
    assert net.forks.read_data(agent, slug, "g_settings", 24).startswith(f"g_settings = {rename['g_settings']} (")
    again = sub(csource.get(source, "settings_get")).replace(rename["settings_get"], "settings_get")
    res = net.attempt(agent, "settings_get", again.replace(rename["g_settings"], "g_settings"), slug)
    assert res["matched"], res["text"]
    other = f"_func_{syms['_entity_points']:08X}"
    wrong = net.attempt(agent, other, sub(csource.get(source, "entity_points")).replace("return 75;", "return 76;"),
                        slug)
    assert not wrong["matched"]
    net.release(agent, other, "", slug)
    root = Path(net.project_row(slug)["root"])
    assert "Match " in subprocess.run(["git", "log", "--oneline"], cwd=root, capture_output=True, text=True).stdout


@needs_tools
def test_the_project_rebuilds_the_whole_program_from_its_matched_c(pc, tmp_path):
    """The rebuildable export on PC is the project itself: `ninja rebuild` puts the whole .exe back together with
    every matched function from its C, the rebuild check says it's the user's copy byte for byte, and a fresh clone of
    the project, given the user's copy, builds the same."""
    net, slug = pc
    proj = net.project_row(slug)
    root, version = Path(proj["root"]), "demoquest"
    agent, _ = net.local_agent("pc-agent")
    clamp = next(s for s in _map() if re.sub(r"^[_@]|@\d+$", "", s) == "clamp_s32")
    res = net.attempt(agent, clamp.replace("clamp_s32", _addresses()["clamp_s32"]),
                      _by_address()(csource.get(GAME.read_text(), "clamp_s32")), slug)
    assert res["matched"], res["text"]
    matched = {r["name"] for r in net.store.all("SELECT name FROM functions WHERE project_id=? AND status='matched'",
                                                proj["id"])}
    result = net.forks.check_rom(slug, log=lambda *_: None)
    assert result["identical"] and result["what"] == "The game's program, rebuilt from the project,", result
    from_c = set(json.loads((root / "build" / version / "rebuild.json").read_text())["c"])
    assert matched and matched <= from_c, matched - from_c
    assert net.overview(slug)["rebuild"]["identical"]
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "-q", str(root), str(clone)], check=True)
    (clone / "orig").mkdir()
    shutil.copyfile(root / "orig" / f"{version}.exe", clone / "orig" / f"{version}.exe")
    fp = ForkProject(clone)
    for cmd in ([sys.executable, "tools/configure.py", version, *scratch_pe.tool_args()], ["ninja", "rebuild"]):
        ok, out = fp.run(cmd, log=lambda *_: None)
        assert ok, out
    assert (clone / "build" / version / f"{version}.exe").read_bytes() == (root / "orig" / f"{version}.exe").read_bytes()
    assert set(json.loads((clone / "build" / version / "rebuild.json").read_text())["c"]) == from_c


@needs_tools
def test_reanalyse_keeps_a_tools_change_when_an_unrelated_source_fails_to_compile(pc):
    """Repro on the demo game with the real compiler and ninja: a source with a compile error that has never built
    (no .obj) used to stop `ninja prepare` and take every tools or analysis step back. With -k 0 and before/after
    failure sets, the change is kept, the broken target is noted as left aside, and the game still rebuilds byte for
    byte."""
    net, slug = pc
    root = Path(net.project_row(slug)["root"])
    broken = root / "src" / "auto" / "broken_repro.cpp"
    broken.write_text("short D_00500000;\nchar D_00500000[1];\n", encoding="utf-8")
    names = root / "tools" / "names.py"
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True, check=True).stdout
    manifest = (root / ".decomp.wtf.json").read_bytes()  # (its rebuild record: the change's check writes it)
    try:
        def step(fp):
            text = names.read_text(encoding="utf-8")
            names.write_text(text + "\n# broken-source reanalyse check\n", encoding="utf-8")
            return "a comment in names.py"

        again: list[str] = []
        said = net.forks.reanalyse(slug, step, paths=("tools",), log=lambda *_: None, matches=True, again=again)
        assert said is not None and "a comment in names.py" in said and "left aside" in said, said
        assert "broken_repro.obj" in said and again == []
        assert "# broken-source reanalyse check" in names.read_text(encoding="utf-8")
        assert net.overview(slug)["rebuild"]["identical"]
    finally:  # (the module's project as it was: its commit taken back, the comment and the broken source gone)
        broken.unlink(missing_ok=True)
        subprocess.run(["git", "reset", "-q", "--soft", head.strip()], cwd=root, check=True)
        subprocess.run(["git", "checkout", "-q", head.strip(), "--", "tools/names.py"], cwd=root, check=True)
        (root / ".decomp.wtf.json").write_bytes(manifest)
        ForkProject(root).run([sys.executable, "tools/configure.py", "demoquest", *scratch_pe.tool_args()],
                              log=lambda *_: None)


NEWER = ["8.0SP1", "9.0", "9.0SP1", "10.0", "10.0SP1"]  # the msvc2005 pack


@pytest.mark.parametrize("version", NEWER)
@needs_tools
@pytest.mark.skipif(toolchains.installed("msvc2005") is None,
                    reason="needs Visual C++ 2005, 2008 and 2010 (msvc2005, proprietary)")
def test_a_game_of_2005_to_2010_builds_with_its_own_visual_cpp_and_matches(tmp_path, version):
    """Newer Windows games, phase C: Demo Quest built by each Visual C++ of 2005-2010 imports with that very build
    (its Rich header names it), the project compiles with it (/EHsc, its name for /GX), and agents' C matches."""
    from decompnet.app.engine import RomNetwork

    build = DEMO / "build" / version
    subprocess.run([sys.executable, str(DEMO / "build.py"), version], check=True, capture_output=True)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    said = []
    slug = net.import_rom(build / "demoquest.exe", confirmed=True, log=said.append)
    assert net.overview(slug)["rebuild"]["identical"]
    shown = consoles.compiler_name(f"MSVC/{version}")
    readme = (Path(net.project_row(slug)["root"]) / "README.md").read_text(encoding="utf-8")
    assert f"\nCompiler: {shown}. Change " in readme
    assert any(f": {shown}" in line and "closest" not in line for line in said), said
    configure = (Path(net.project_row(slug)["root"]) / "tools" / "configure.py").read_text()
    assert f'MSVC_VERSION = "{version}"' in configure and '"/EHsc"]' in configure
    syms = _map(build / "symbols.map")
    agent, _ = net.local_agent("pc-agent")
    sub = _by_address(build / "symbols.map")
    header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
    header += "extern s32 g_settings[6];\n"
    assert net.forks.edit_file(agent, slug, "include/common.h", "", sub(header), "the game's types").startswith("✅")
    source = GAME.read_text() + (DEMO / "pcmain.c").read_text()
    for name in ("clamp_s32", "entity_default_hp", "settings_get", "mix_score", "entity_points"):
        # by its address: inlined where they're called, some are found in the gaps between functions, without the
        # calling convention a call shows
        address = next(a for s, a in syms.items() if re.sub(r"^[_@]|@\d+$", "", s) == name)
        row = net.store.one("SELECT name FROM functions WHERE project_id=? AND name LIKE ?",
                            net.project_row(slug)["id"], f"%func_{address:08X}%")
        res = net.attempt(agent, row["name"], sub(csource.get(source, name)), slug)
        assert res["matched"], (name, res["text"])


@pytest.mark.parametrize(("built", "other"), [("10.0SP1", "10.0"), ("8.0", "8.0")])
@needs_tools
@pytest.mark.skipif(toolchains.installed("msvc2005") is None,
                    reason="needs Visual C++ 2005, 2008 and 2010 (msvc2005, proprietary)")
def test_a_file_of_a_newer_game_takes_any_installed_packs_visual_cpp(tmp_path, built, other):
    """A compiler per source file in a newer game: the map can name a version of either pack (2010 RTM from the
    2005-2010 pack, 7.1 from the other), and the build finds each in the pack that has it. 2005 RTM (#42) shares SP1's
    Rich build, so a game of it imports with SP1 and its files are switched to RTM this way."""
    from decompnet.app.engine import RomNetwork

    build = DEMO / "build" / built
    subprocess.run([sys.executable, str(DEMO / "build.py"), built], check=True, capture_output=True)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(build / "demoquest.exe", confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("pc-agent")
    root = Path(net.project_row(slug)["root"])
    syms, sub = _map(build / "symbols.map"), _by_address(build / "symbols.map")
    header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
    assert net.forks.edit_file(agent, slug, "include/common.h", "", sub(header + "extern s32 g_settings[6];\n"),
                               "the game's types").startswith("✅")
    named = lambda symbol: net.store.one("SELECT name FROM functions WHERE project_id=? AND name LIKE ?",
                                         net.project_row(slug)["id"], f"%func_{syms[symbol]:08X}%")["name"]
    adder = named("_add_score")
    whole = max(p.relative_to(root).as_posix() for p in (root / "src" / "auto").glob("*.cpp")
                if p.stem <= f"text_{syms['_add_score']:08X}")
    assert net.forks.split_file(agent, slug, whole, adder).startswith("✅")
    last = f"src/auto/text_{syms['_add_score']:08X}.cpp"
    said = net.forks.try_compiler(agent, slug, adder, f"MSVC/{other}", source=sub(csource.get(GAME.read_text(), "add_score")))
    assert f"{last} is built with MSVC/{other} from now on" in said, said
    assert scratch_pe.file_compilers(root, "demoquest") == {last: other}
    if built == "10.0SP1":  # 7.1, from the other pack, builds the file too, and compiles add_score otherwise (2005
        # RTM and 7.1 compile it alike): the file keeps its compiler
        stays = re.escape(f"stays with {consoles.compiler_name(f'MSVC/{other}')}: ")
        with pytest.raises(NetworkError, match=f"{stays}.* no longer match"):
            net.forks.set_file_compiler_by_hand(slug, last, "MSVC/7.1")
        assert scratch_pe.file_compilers(root, "demoquest") == {last: other}
    assert net._function(adder, slug)["status"] == "matched"


@needs_tools
def test_agents_divide_a_file_and_give_it_its_own_compiler(pc):
    """split_file on PC divides a source file (the rebuild still identical, every match holding), and each file can
    have its own Visual C++: chosen in Settings only when its matches hold (a file whose matched function Visual C++
    7.1 compiles otherwise stays with 6.0), switched by try_compiler when a function matches with another one. The
    judge, real names and Check again work on the files it made (AGENTS.md: every feature on the console)."""
    net, slug = pc
    agent, _ = net.local_agent("pc-agent")
    _demo_matched(net, slug, agent)  # (player_take_damage's match is what keeps 7.1 off the second file, below)
    root = Path(net.project_row(slug)["root"])
    syms = _map()
    assert net.forks.split_file(agent, slug, "src/auto/text_00401000.cpp",
                                f"_func_{syms['_clamp_s32']:08X}").startswith("✅ src/auto/text_00401000.cpp is divided")
    assert net.overview(slug)["rebuild"]["identical"]
    second = f"src/auto/text_{syms['_clamp_s32']:08X}.cpp"
    with pytest.raises(NetworkError, match=r"stays with Visual C\+\+ 6\.0: .* no longer match"):  # player_take_damage, in it
        net.forks.set_file_compiler_by_hand(slug, second, "MSVC/7.1")
    assert net.forks.split_file(agent, slug, second, f"_func_{syms['_entity_spawn']:08X}").startswith("✅")
    last = f"src/auto/text_{syms['_entity_spawn']:08X}.cpp"
    net.forks.set_file_compiler_by_hand(slug, last, "MSVC/7.1")  # (nothing in it matches yet)
    assert scratch_pe.file_compilers(root, "demoquest") == {last: "7.1"}
    info = net.forks.info(slug)
    assert "each source file can have its own compiler" in info
    # the agents are told of this 32-bit game's own compilers, and can't suggest the 64-bit one (review of #138)
    assert "MSVC/6.0" in info and "MSVC/14.16-x64" not in info
    with pytest.raises(NetworkError, match="no compiler 'MSVC/14.16-x64' for this game; its own: MSVC/6.0"):
        net.suggest(agent, slug, "built with 2017, 64-bit", compiler="MSVC/14.16-x64")
    adder = f"_func_{syms['_add_score']:08X}"
    sub = _by_address()
    said = net.forks.try_compiler(agent, slug, adder, "MSVC/6.0", source=sub(csource.get(GAME.read_text(), "add_score")))
    assert f"{last} is built with MSVC/6.0 from now on" in said, said
    assert scratch_pe.file_compilers(root, "demoquest") == {} and net._function(adder, slug)["status"] == "matched"
    log = subprocess.run(["git", "log", "--format=%s"], cwd=root, capture_output=True, text=True).stdout
    assert f"Build {last} with MSVC/6.0" in log and f"Split text_{syms['_clamp_s32']:08X}.cpp" in log
    # its function, in the file split off, takes a real name and still matches; Check again has nothing to bring
    assert net.rename_symbol(agent, slug, adder, "add_score").startswith("✅")
    assert net._function("add_score", slug)["status"] == "matched" and "add_score(" in (root / last).read_text()
    assert net.recheck(slug, log=lambda *_: None) == "nothing new"


def _wine_ready() -> bool:
    from decompnet import wine

    return toolchains.installed("msvc2015") is not None and wine.problem() is None


@pytest.fixture
def own_wine_prefix(tmp_path, monkeypatch):
    """A wine prefix of the test's own, its server stopped after: $DECOMPNET_WINE_PREFIX, which wine.prefix(), prepare,
    build_env and so the project's tools/compile.py follow (#146). Review of #138: three 2017 tests used the app's own
    (toolchains/.wine) and left a wineserver running in it. (conftest.py gives every test one all the same.)"""
    from decompnet import wine

    where = tmp_path / "wine prefix"
    monkeypatch.setenv("DECOMPNET_WINE_PREFIX", str(where))
    yield where
    wine.stop(where)


@needs_tools
@pytest.mark.skipif(not _wine_ready(), reason="needs Visual C++ 2017 (msvc2015, proprietary) and, off Windows, wine")
def test_a_file_builds_with_visual_cpp_2017_chosen_in_settings(tmp_path, own_wine_prefix):
    """Visual C++ 2017's 32-bit and 64-bit compilers as a file's compiler: chosen in Settings while nothing in the file
    matches (each builds the file: an x86 object, an x64 one), tried by try_compiler with a real score, and refused
    in Settings once a function of the file matches with another compiler. A 32-bit game is offered only 32-bit
    compilers: the 64-bit one is a 64-bit game's (Console.target). Off Windows they run through wine, in a prefix of
    the test's own that has no server yet (stopped after): the services the first wine program starts outlive it,
    and given the build's output pipe they held it, so the build never ended."""
    _settings_choose_visual_cpp_2017(tmp_path)


def _settings_choose_visual_cpp_2017(tmp_path):
    from decompnet.app.engine import RomNetwork
    from decompnet.consoles.pc import WindowsPC

    if not MAP.exists():
        subprocess.run([sys.executable, str(DEMO / "build.py")], check=True)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(EXE, confirmed=True, log=lambda *_: None)
    agent, _ = net.local_agent("pc-agent")
    root = Path(net.project_row(slug)["root"])
    syms, sub = _map(), _by_address()
    header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
    assert net.forks.edit_file(agent, slug, "include/common.h", "", sub(header + "extern s32 g_settings[6];\n"),
                               "the game's types").startswith("✅")
    assert net.forks.split_file(agent, slug, "src/auto/text_00401000.cpp",
                                f"_func_{syms['_entity_spawn']:08X}").startswith("✅")
    last = f"src/auto/text_{syms['_entity_spawn']:08X}.cpp"
    obj = root / "build" / "demoquest" / Path(last).with_suffix(".obj")
    assert "MSVC/14.16" in net.overview(slug)["compilers"] and "MSVC/14.16-x64" not in net.overview(slug)["compilers"]
    with pytest.raises(NetworkError, match="isn't one of this project's compilers"):
        net.forks.set_file_compiler_by_hand(slug, last, "MSVC/14.16-x64")
    adder = f"_func_{syms['_add_score']:08X}"
    with pytest.raises(NetworkError, match="isn't one of this project's compilers"):
        net.forks.try_compiler(agent, slug, adder, "MSVC/14.16-x64", source="int f(void) { return 0; }")
    for compiler, machine in (("MSVC/14.16-x64", 0x8664), ("MSVC/14.16", 0x14C), ("MSVC/6.0", 0x14C)):
        target = WindowsPC.target
        if compiler.endswith("-x64"):  # (a 64-bit game's project, as far as the compilers it's offered go)
            WindowsPC.target = lambda self, fp: "x64"
        try:
            net.forks.set_file_compiler_by_hand(slug, last, compiler)
        finally:
            WindowsPC.target = target
        assert scratch_pe.file_compilers(root, "demoquest") == ({} if compiler == "MSVC/6.0" else
                                                               {last: compiler.removeprefix("MSVC/")})
        assert struct.unpack_from("<H", obj.read_bytes())[0] == machine, compiler
    source = sub(csource.get(GAME.read_text(), "add_score"))
    said = net.forks.try_compiler(agent, slug, adder, "MSVC/14.16", source=source)  # (2017 compiles it otherwise)
    assert re.search(r"MSVC/14\.16: [\d.]+% match", said) and "stays with MSVC/6.0" in said, said
    assert net.attempt(agent, adder, source, slug)["matched"]
    with pytest.raises(NetworkError, match=r"stays with Visual C\+\+ 6\.0: .* no longer match"):
        net.forks.set_file_compiler_by_hand(slug, last, "MSVC/14.16")
    assert scratch_pe.file_compilers(root, "demoquest") == {} and net._function(adder, slug)["status"] == "matched"


@pytest.mark.skipif(not _wine_ready(), reason="needs Visual C++ 2017 (msvc2015, proprietary) and, off Windows, wine")
def test_a_file_built_with_visual_cpp_2017_reads_the_windows_headers_of_its_sdk(tmp_path, own_wine_prefix):
    """2017's Windows 10 SDK is a toolchain of its own (shared by the packs that use it): a project's file built with
    14.16 finds windows.h in it, through the folder's includes.txt, with the tools decompdecomp gives the build."""
    root = tmp_path / "project"
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    (root / "tools/names.py").write_text("")  # (only what the compiler made is under test)
    (root / "include").mkdir()
    source = root / "src/auto/text_00401000.cpp"
    source.parent.mkdir(parents=True)
    source.write_text("#include <windows.h>\n#include <stdio.h>\n"
                      "int f(char *s) { sprintf(s, \"%u\", GetTickCount()); return (int)GetCurrentThreadId(); }\n")
    config = root / "config/TEST/functions.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"exe": "orig/test.exe", "units": {"text_00401000": {}}}))
    config.with_name("file_compilers.json").write_text(json.dumps({"src/auto/text_00401000.cpp": "14.16"}))
    (root / ".decomp.wtf.json").write_text(json.dumps({"created": "from scratch", "platform": "pc"}))  # (its wine)
    subprocess.run([sys.executable, "tools/configure.py", "TEST", *scratch_pe.tool_args()], cwd=root, check=True,
                   capture_output=True, timeout=60)
    ok, output = ForkProject(root).run(["ninja", "all_source"], log=lambda _: None, timeout=300)
    assert ok, output
    obj = (root / "build/TEST/src/auto/text_00401000.obj").read_bytes()
    assert struct.unpack_from("<H", obj)[0] == 0x14C and b"__imp__GetTickCount@0" in obj


PROBE_2017 = """
int fill(int n) { char buf[64]; int i; for (i = 0; i < n && i < 64; i++) buf[i] = (char)i; return buf[n & 63]; }
int half(float x) { return (int)(x * 0.5f); }
int next_id(void);
int counter(void) { static int s = next_id(); return s; }
"""


@pytest.mark.skipif(not _wine_ready(), reason="needs Visual C++ 2017 (msvc2015, proprietary) and, off Windows, wine")
def test_a_2017_games_files_build_with_visual_studio_2017s_release_defaults(tmp_path, own_wine_prefix):
    """The flags a game started from scratch builds with (configure.py's CL_FLAGS, /EHsc from 2005 on) give 2017's
    cl what a Visual Studio 2017 release build has without saying: /GS (a buffer's function checks its cookie), /Gy
    (/O2's: each function a section of its own), SSE2 floating point (/arch:SSE2, the default since 2012: no x87 or
    _ftol) and /Zc:threadSafeInit (a function's static is set up once, guarded). The 2017 demo matches with them."""
    from decompnet import wine

    text = (Path(scratch_pe.__file__).with_name("project_template") / "tools" / "configure.py").read_text()
    flags = ast.literal_eval(re.search(r"^CL_FLAGS = (\[[^\]]*\])", text, re.M).group(1))
    flags = ["/EHsc" if f == "/GX" else f for f in flags]
    (tmp_path / "probe.cpp").write_text(PROBE_2017)
    cl = toolchains.path("msvc2015") / "14.16" / "Bin" / "cl.exe"
    runs = [] if sys.platform == "win32" else [wine.find()]
    env = None if sys.platform == "win32" else wine.environment(wine.prepare(log=lambda *_: None))
    done = subprocess.run([*runs, str(cl), *flags, "probe.cpp"], cwd=tmp_path, env=env, capture_output=True,
                          stdin=subprocess.DEVNULL, timeout=120)
    assert done.returncode == 0, done.stdout + done.stderr
    obj = (tmp_path / "probe.obj").read_bytes()
    sections = struct.unpack_from("<H", obj, 2)[0]
    names = [obj[20 + 40 * i:28 + 40 * i].rstrip(b"\0") for i in range(sections)]
    assert names.count(b".text$mn") >= 3  # /Gy
    assert b"__security_check_cookie" in obj and b"__security_cookie" in obj  # /GS
    assert b"\xf3\x0f\x59" in obj and b"\xf3\x0f\x2c" in obj and b"_ftol" not in obj  # mulss, cvttss2si: SSE2
    assert b"_Init_thread_header" in obj  # /Zc:threadSafeInit


@pytest.mark.skipif(not _wine_ready() or toolchains.installed("objdiff-cli") is None or not ghidra.available(),
                    reason="needs Visual C++ 2017 (msvc2015, proprietary), wine off Windows, Ghidra and objdiff")
def test_a_game_of_2017_imports_with_its_own_visual_cpp_and_all_of_it_matches(tmp_path, own_wine_prefix):
    """Games built with Visual C++ 2017: Demo Quest compiled and linked by 2017 (build.py 14.16) imports with 14.16,
    its very build, every function found (mix_score too, inlined everywhere and first in .text: nothing calls it), and
    rebuilds byte for byte. Split where game.c starts (2017 inlines what one file defines into its callers, as the
    original's two files didn't), every function but the hand-written _ftol matches from the demo's own C, each
    keeping its row through the split, and the program rebuilds from that C."""
    from decompnet.app.engine import RomNetwork

    build = DEMO / "build" / "14.16"
    subprocess.run([sys.executable, str(DEMO / "build.py"), "14.16"], check=True, capture_output=True)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    said = []
    slug = net.import_rom(build / "demoquest.exe", confirmed=True, log=said.append)
    assert any(line.endswith(": Visual C++ 2017 (14.16)") and "closest" not in line for line in said), said
    assert "it can match: decompdecomp builds with Visual C++ 2017 (14.16)" in said
    proj = net.project_row(slug)
    root = Path(proj["root"])
    configure = (root / "tools" / "configure.py").read_text()
    assert 'MSVC_VERSION = "14.16"' in configure and '"/EHsc"]' in configure
    syms = {s: a for s, a in _map(build / "symbols.map").items() if not s.startswith("$")}  # (2017's $LN labels)
    code = {a: re.sub(r"^[_@]|@\d+$", "", s) for s, a in syms.items() if 0x401000 <= a < 0x402000}
    rows = {r["name"]: r["id"] for r in net.store.all("SELECT name, id FROM functions WHERE project_id=?", proj["id"])}
    assert sorted(int(n[-8:], 16) for n in rows) == sorted(code) and len(rows) == 19
    assert net.overview(slug)["rebuild"]["identical"]
    agent, _ = net.local_agent("pc-agent")
    sub = _by_address(build / "symbols.map")
    header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
    header += "extern s32 g_settings[6];\nextern const char *g_level_names[4];\ns32 level_name_length(s32 level);\n"
    assert net.forks.edit_file(agent, slug, "include/common.h", "", sub(header), "the game's types").startswith("✅")
    first = f"_func_{syms['_abs_s32']:08X}"  # game.c's first function: pcmain.c's come before it
    assert net.forks.split_file(agent, slug, first, first).startswith("✅")
    after = {r["name"]: r["id"] for r in net.store.all("SELECT name, id FROM functions WHERE project_id=?", proj["id"])}
    assert after == rows  # the moved functions keep their rows (and names), as a split in a DLL's files does
    source = GAME.read_text() + (DEMO / "pcmain.c").read_text()
    for name in rows:
        if code[int(name[-8:], 16)] != "_ftol":  # (hand-written assembly: no C makes it)
            net.attempt(agent, name, sub(csource.get(source, code[int(name[-8:], 16)])), slug)
    left = net.store.all("SELECT name FROM functions WHERE project_id=? AND status != 'matched'", proj["id"])
    assert [code[int(r["name"][-8:], 16)] for r in left] == ["_ftol"]
    result = net.forks.check_rom(slug, log=lambda *_: None)
    assert result["identical"], result
    assert len(json.loads((root / "build" / "demoquest" / "rebuild.json").read_text())["c"]) == 18


X64_BUILD = DEMO / "build" / "14.16-x64"


def _x64_demo() -> Path:
    """Demo Quest built as a 64-bit game (build.py 14.16-x64), once."""
    if not (X64_BUILD / "demoquest.exe").exists():
        subprocess.run([sys.executable, str(DEMO / "build.py"), "14.16-x64"], check=True, capture_output=True)
    return X64_BUILD / "demoquest.exe"


def _x64_code(path: Path = X64_BUILD / "symbols.map") -> dict[int, str]:
    """The 64-bit demo's functions: address -> C name, from its map."""
    return {a: s for s, a in _map(path).items() if not s.startswith(("$", "?")) and 0x140001000 <= a < 0x140002000}


@pytest.mark.skipif(not _wine_ready(), reason="needs Visual C++ 2017 (msvc2015, proprietary) and, off Windows, wine")
def test_a_64_bit_game_imports_with_2017s_64_bit_compiler_and_all_of_it_matches(tmp_path):
    """64-bit games: Demo Quest compiled and linked by Visual C++ 2017's 64-bit compiler (build.py 14.16-x64) imports
    with it, every function found with its exact extent (.pdata has only the two that call others; the rest come from
    the code between them), named func_<address> with x64's 9-digit addresses, and rebuilds byte for byte. Split
    where game.c starts, every function matches from the demo's own C, and the program rebuilds from that C."""
    from decompnet.app.engine import RomNetwork

    exe = _x64_demo()
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    said = []
    slug = net.import_rom(exe, confirmed=True, log=said.append)
    assert any(line.startswith("the program: 64-bit (x64), built with Visual C++ 2017") for line in said), said
    assert "it can match: decompdecomp builds with Visual C++ 2017 (14.16, 64-bit)" in said
    proj = net.project_row(slug)
    root = Path(proj["root"])
    assert 'MSVC_VERSION = "14.16-x64"' in (root / "tools" / "configure.py").read_text()
    assert json.loads((root / "config" / "demoquest" / "functions.json").read_text())["machine"] == "x64"
    assert "x64 has one calling convention" in (root / "include" / "common.h").read_text()
    sources = [s.read_text() for s in (root / "src" / "auto").glob("*.cpp")]  # (found from .pdata)
    assert sources and all("listed in its .pdata" in s and "Ghidra" not in s for s in sources), sources[:2]
    assert "(.pdata)" in (root / "README.md").read_text()
    code = _x64_code()
    sizes = _x64_sizes()
    rows = {r["name"]: (r["id"], r["size"]) for r in net.store.all("SELECT name, id, size FROM functions WHERE "
                                                                  "project_id=?", proj["id"])}
    assert sorted(rows) == sorted(f"func_{a:08X}" for a in code) and len(rows) == 18  # (no _ftol: no x86)
    assert {name: size for name, (_, size) in rows.items()} == {f"func_{a:08X}": sizes[s] for a, s in code.items()}
    assert net.overview(slug)["rebuild"]["identical"]
    agent, _ = net.local_agent("pc-agent")
    sub = _by_address64()
    header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
    header += "extern s32 g_settings[6];\nextern const char *g_level_names[4];\ns32 level_name_length(s32 level);\n"
    assert net.forks.edit_file(agent, slug, "include/common.h", "", sub(header), "the game's types").startswith("✅")
    first = next(f"func_{a:08X}" for a, s in code.items() if s == "abs_s32")  # game.c's first function
    assert net.forks.split_file(agent, slug, first, first).startswith("✅")
    assert {r["name"]: r["id"] for r in net.store.all("SELECT name, id FROM functions WHERE project_id=?",
                                                      proj["id"])} == {n: i for n, (i, _) in rows.items()}
    source = GAME.read_text() + (DEMO / "pcmain.c").read_text()
    for name in sorted(rows):  # (in address order; one that inlines another matches once both are written)
        net.attempt(agent, name, sub(csource.get(source, code[int(name[5:], 16)])), slug)
    left = net.store.all("SELECT name FROM functions WHERE project_id=? AND status != 'matched'", proj["id"])
    assert [code[int(r["name"][5:], 16)] for r in left] == []
    result = net.forks.check_rom(slug, log=lambda *_: None)
    assert result["identical"], result
    assert len(json.loads((root / "build" / "demoquest" / "rebuild.json").read_text())["c"]) == 18


def _x64_sizes() -> dict[str, int]:
    """Each of the 64-bit demo's functions' size, as its compiler made it: its section in the objects."""
    rebuild = _template_tool("rebuild")
    out = {}
    for obj in ("pcmain.obj", "game.obj"):
        sections, symbols = rebuild.read_coff((X64_BUILD / obj).read_bytes())
        for k, sec in enumerate(sections):
            if sec["name"] == ".text$mn":
                out[next(s[0] for s in symbols if s and s[2] == k + 1 and s[3] & rebuild.FUNCTION)] = sec["size"]
    return out


def _by_address64():
    """The demo's C, written with the 64-bit project's names (func_140001000, D_140003000)."""
    rename = {s: (f"func_{a:08X}" if a < 0x140002000 else f"D_{a:08X}")
              for s, a in _map(X64_BUILD / "symbols.map").items()
              if not s.startswith(("$", "?", "_", "__")) and a >= 0x140001000}
    pattern = re.compile(r"\b(" + "|".join(sorted(rename, key=len, reverse=True)) + r")\b")
    return lambda text: pattern.sub(lambda m: rename[m.group(1)], text)


@pytest.mark.skipif(not _wine_ready() or not ghidra.available(),
                    reason="needs Visual C++ 2017 (msvc2015), wine off Windows, and Ghidra")
def test_ghidras_extents_agree_with_pdata_on_the_64_bit_demo():
    """A 64-bit program's extents come from its .pdata, and Ghidra only names functions; this keeps an eye on the
    two: every function Ghidra finds starts where the analysis has one, and ends where its code does (a function's
    jump table, which .pdata counts in, is data to Ghidra), and Ghidra's functions are a subset of the analysis's:
    on the demo, Ghidra finds only the functions that something calls (7 of 18); the rest are found between
    .pdata's."""
    exe = _x64_demo()
    pe = scratch_pe.read_pe(exe.read_bytes())
    rows = ghidra.functions(exe)
    md = scratch_pe.reader(pe)
    found = {f.addr: f for f in scratch_pe.analyse(pe, rows)}
    code_end = {a: scratch_pe._tables(md, pe, a, a + f.size, a + f.size)[0] for a, f in found.items()}
    differ = [(hex(r["entry"]), hex(r["end"]), hex(code_end.get(r["entry"], 0))) for r in rows
              if code_end.get(r["entry"]) != r["end"]]
    assert not differ, differ
    assert len(rows) < len(found) == 18
    assert {f.addr for f in found.values()} == set(_x64_code())


def _windows_program(machine=0x14C, rich=(), sections=(".text", ".rdata", ".data"), linker=(6, 0), stub=0x40):
    """A Windows program's headers, made by hand: the DOS header and `stub` bytes of DOS stub, a Rich header of
    (product id, build, count) entries XORed with its key, the PE header with the linker's version, the sections."""
    key = bytes([0x5A, 0x17, 0x3C, 0x91])
    head = bytearray(b"MZ" + bytes(0x3E + stub))
    if rich:
        plain = b"DanS" + bytes(12) + b"".join(struct.pack("<II", p << 16 | b, n) for p, b, n in rich)
        head += bytes(byte ^ key[i % 4] for i, byte in enumerate(plain)) + b"Rich" + key
    head += bytes(-len(head) % 8)
    struct.pack_into("<I", head, 0x3C, len(head))
    opt = bytearray(0xE0 if machine == 0x14C else 0xF0)
    struct.pack_into("<HBB", opt, 0, 0x10B if machine == 0x14C else 0x20B, *linker)
    head += b"PE\0\0" + struct.pack("<HHIIIHH", machine, len(sections), 0, 0, 0, len(opt), 0x102) + opt
    return bytes(head + b"".join(name.encode().ljust(8, b"\0") + bytes(32) for name in sections))


def test_the_import_names_the_visual_cpp_build_from_the_rich_header():
    """GitHub #12: a 2010 game said only "Ghidra found no functions". The Rich header says which Visual C++ and which
    update built it, and whether decompdecomp can build it too."""
    vc6 = scratch_pe.describe(_windows_program(rich=[(0x0A, 8047, 169), (0x0B, 8966, 148), (0x0B, 8447, 38),
                                                     (0x13, 8034, 23)]))
    # the C library's files come prebuilt by an older build: the game's is the newest that built a tenth of them
    assert (vc6.version, vc6.build, vc6.compiler) == ("6.0", 8966, "Visual C++ 6.0 SP5 (build 8966)")
    assert vc6.blockers() == vc6.cannot_match() == [] and vc6.pack_version == "6.0"
    vs2010 = scratch_pe.describe(_windows_program(rich=[(0xAB, 40219, 503), (0xAA, 40219, 171), (0x30, 9044, 121),
                                                        (0x9D, 40219, 1)]))
    assert vs2010.compiler == "Visual C++ 2010 SP1 (10.0, build 40219)" and vs2010.blockers() == []
    assert (vs2010.pack_version, vs2010.exact, vs2010.cannot_match()) == ("10.0SP1", True, [])
    # each update generates other code: the very build, else the closest of its version, said as such
    vs2008 = scratch_pe.describe(_windows_program(rich=[(0x83, 21022, 40), (0x84, 21022, 300), (0x91, 21022, 1)]))
    assert (vs2008.pack_version, vs2008.exact) == ("9.0", True)
    hotfix = scratch_pe.describe(_windows_program(rich=[(0x84, 30411, 300), (0x91, 30411, 1)]))
    assert (hotfix.pack_version, hotfix.exact) == ("9.0SP1", False)
    # 2005's RTM and SP1 are both build 50727: SP1 builds it
    assert scratch_pe.describe(_windows_program(rich=[(0x6E, 50727, 120)])).pack_version == "8.0SP1"
    vs2012 = scratch_pe.describe(_windows_program(rich=[(0xCF, 60610, 300), (0xCC, 60610, 1)]))
    assert vs2012.pack_version == "10.0SP1" and "no Visual C++ 2012 yet" in vs2012.cannot_match()[0]
    # a 2019 program with middleware built by 2015: the build that linked it compiled the game's own code
    vs2019 = scratch_pe.describe(_windows_program(rich=[(0x109, 30137, 658), (0x104, 24234, 556), (0x105, 24215, 395),
                                                        (0x102, 30137, 1)]))
    assert vs2019.compiler == "Visual C++ 2019 (14.2, build 30137)" and vs2019.blockers() == []
    vs2015 = scratch_pe.describe(_windows_program(rich=[(0x105, 24210, 694), (0x105, 23506, 2095), (0x102, 24210, 1)]))
    assert vs2015.compiler == "Visual C++ 2015 Update 3 (14.0, build 24210)" and vs2015.blockers() == []
    last = scratch_pe.describe(_windows_program(rich=[(0x105, 24245, 694), (0x102, 24245, 1)]))
    assert last.compiler == "Visual C++ 2015 Update 3 (14.0, build 24245)"
    moved = scratch_pe.describe(_windows_program(rich=[(0x0B, 8168, 10)], stub=0x80))  # a longer DOS stub
    assert (moved.version, moved.build) == ("6.0", 8168)


def test_a_game_builds_with_its_own_visual_cpp_or_the_nearest_the_packs_have_and_says_so():
    """2017 games build with 2017's 14.16 (its very build, 27027, or another 2017 update's closest). A version the packs
    don't have yet builds with the nearest one by year, never the 64-bit compiler: 2015 with 2017's (its own toolset's
    successor), 2019 and newer with 2017's, saying their code differs; 2012 and 2013 stay on 2010 SP1."""
    def game(product, build, linker=0x102):
        return scratch_pe.describe(_windows_program(rich=[(product, build, 300), (linker, build, 1)]))

    vs2017 = game(0x105, 27027)
    assert vs2017.compiler == "Visual C++ 2017 (14.1, build 27027)"
    assert (vs2017.pack_version, vs2017.exact, vs2017.blockers(), vs2017.cannot_match()) == ("14.16", True, [], [])
    update7 = game(0x105, 26428)  # 2017 version 15.7
    assert (update7.version, update7.pack_version, update7.exact, update7.cannot_match()) == \
        ("14.1", "14.16", False, [])
    vs2015 = game(0x105, 24210)
    assert (vs2015.version, vs2015.pack_version, vs2015.exact, vs2015.cannot_match()) == ("14.0", "14.16", False, [])
    # 2012 and 2013 are nearer 2010 than 2017: once 2017 is a pack, they must not fall back to 6.0
    for product, build, year in ((0xCF, 60610, "2012"), (0xE1, 40629, "2013")):
        older = game(product, build, linker=0xCC if year == "2012" else 0xDE)
        assert (older.pack_version, older.exact, older.blockers()) == ("10.0SP1", False, [])
        assert f"no Visual C++ {year} yet" in older.cannot_match()[0] and "2010 SP1" in older.cannot_match()[0]
        assert f"set up your own Visual C++ {year} copy with its 32-bit compiler in Setup" in older.cannot_match()[0]
    for build, year in ((30137, "2019"), (31937, "2022")):
        newer = game(0x105, build)
        assert (newer.pack_version, newer.exact, newer.blockers()) == ("14.16", False, [])
        assert f"Visual C++ {year}" in newer.cannot_match()[0] and "newer than" in newer.cannot_match()[0]
        assert "ROADMAP.md" in newer.cannot_match()[0]
        assert f"set up your own Visual C++ {year} copy with its 32-bit compiler in Setup" in newer.cannot_match()[0]
    assert all(not v.endswith("-x64") for v in scratch_pe.RICH_BUILDS.values())


def test_a_64_bit_game_builds_with_the_64_bit_compiler_the_packs_have_and_says_so():
    """An x64 program builds with an x64 compiler: 2017's 64-bit one, the packs' only one, its very build for a 2017
    game, the nearest for 2015 (without a word: the same toolset's previous version), 2019 and newer (newer than any
    64-bit one decompdecomp has), and 2010 or 2012, whose 32-bit compilers the packs have but not their 64-bit ones."""
    def game(product, build, linker=0x102):
        return scratch_pe.describe(_windows_program(machine=0x8664, rich=[(product, build, 300), (linker, build, 1)]))

    vs2017 = game(0x105, 27027)
    assert (vs2017.machine, vs2017.pack_version, vs2017.exact, vs2017.blockers(), vs2017.cannot_match()) == (
        "64-bit (x64)", "14.16-x64", True, [], [])
    vs2015 = game(0x105, 24210)
    assert (vs2015.pack_version, vs2015.exact, vs2015.cannot_match()) == ("14.16-x64", False, [])
    vs2019 = game(0x105, 30137)
    assert vs2019.pack_version == "14.16-x64"
    assert "newer than any 64-bit compiler decompdecomp" in vs2019.cannot_match()[0]
    assert "Visual C++ 2017 (14.1, build 27027), 64-bit" in vs2019.cannot_match()[0]
    vs2010 = game(0xAB, 40219, linker=0x9D)
    assert vs2010.pack_version == "14.16-x64" and not vs2010.exact
    assert "no 64-bit Visual C++ 2010 yet" in vs2010.cannot_match()[0]
    # (#278: the user's own copy with its 64-bit compiler builds either, with the nearest build of it they have)
    for older_or_newer, year in ((vs2010, "2010"), (vs2019, "2019")):
        assert f"set up your own Visual C++ {year} copy with its 64-bit compiler in Setup" in \
            older_or_newer.cannot_match()[0]
    unknown = scratch_pe.describe(_windows_program(machine=0x8664, linker=(1, 0)))  # (no Rich header, no MS linker)
    assert unknown.version is None and unknown.pack_version == "14.16-x64"
    # the files the Rich header counts build with the 64-bit compiler too (try_compiler's list of the program's)
    assert [row[0] for row in scratch_pe.program_compilers(_windows_program(
        machine=0x8664, rich=[(0x105, 27027, 300), (0x105, 24210, 20), (0x102, 27027, 1)]))] == [
        "MSVC/14.16-x64", "MSVC/14.16-x64"]


def test_the_import_says_when_it_builds_with_another_visual_cpp_than_the_games(tmp_path):
    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(rich=[(0x105, 27027, 300), (0x102, 27027, 1)]))
    info = scratch_pe.game_info(game)
    assert (info["compiler"], info["compiler_why"], info["cannot_match"]) == (
        "14.16", "it was built with Visual C++ 2017 (14.1, build 27027)", [])
    game.write_bytes(_windows_program(rich=[(0x105, 24210, 300), (0x102, 24210, 1)]))
    info = scratch_pe.game_info(game)
    assert info["compiler"] == "14.16" and info["compiler_why"] == (
        "it was built with Visual C++ 2015 Update 3 (14.0, build 24210); the closest the compiler packs have is")


def test_without_a_rich_header_the_linker_version_names_the_toolset():
    """A store's signature can take the Rich header's place (a 2008 game's has none): the linker's version still
    says which Visual C++ it was."""
    def built(linker):
        return scratch_pe.describe(_windows_program(linker=linker))

    assert built((8, 0)).compiler == "Visual C++ 2005 (8.0, by its linker's version)"
    assert built((8, 0)).build is None and built((8, 0)).pack_version == "8.0SP1"
    assert built((9, 0)).pack_version == "9.0SP1"  # the newest build of its version: the most games had it
    assert (built((7, 10)).version, built((7, 0)).version, built((10, 10)).version) == ("7.1", "7.0", "10.0")
    assert built((7, 10)).cannot_match() == [] and built((14, 29)).blockers() == []
    # 2017's linker (14.10 to 14.16) names 2017: the pack's 14.16, its newest build; 2019's (14.2x), the nearest
    assert (built((14, 16)).version, built((14, 16)).pack_version, built((14, 16)).exact) == ("14.1", "14.16", False)
    assert built((14, 29)).pack_version == "14.16" and "2019" in built((14, 29)).cannot_match()[0]
    unknown = built((1, 0))  # not a Microsoft linker's version
    assert unknown.version is None and unknown.pack_version == "6.0" and unknown.blockers() == []


def test_every_visual_cpp_the_import_picks_is_in_a_compiler_pack():
    """RICH_BUILDS names the folders the packs install (toolchains.toml `into`), one for each compiler the console
    lists, so a game's build always finds its compiler where the project looks."""
    from decompnet.consoles.pc import MSVC_VERSIONS

    picked = [*scratch_pe.RICH_BUILDS.values(), *scratch_pe.RICH_BUILDS_X64.values()]  # (32-bit games', 64-bit's)
    # every one but 2005 RTM, whose Rich build is SP1's: it's chosen by file (try_compiler, Settings)
    by_file = ["8.0"]
    assert sorted([*picked, *by_file]) == sorted(v.removeprefix("MSVC/") for v in MSVC_VERSIONS)
    assert {scratch_pe.compiler_pack(v) for v in [*picked, *by_file]} == set(scratch_pe.MSVC_PACKS)
    for version in by_file:  # each in its own folder of its pack
        assert any(part.get("into") == version for part in toolchains.get(scratch_pe.compiler_pack(version)).parts)
    with pytest.raises(ForkError, match="no Visual C\\+\\+ 5.0"):
        scratch_pe.compiler_pack("5.0")


def test_a_game_whose_visual_cpp_is_not_installed_says_which_pack_to_install(tmp_path, monkeypatch):
    """A 2008 game with only 6.0-7.1 installed: the import names the pack its compiler comes in, before Ghidra runs,
    instead of building with a compiler nothing can match with."""
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    (tmp_path / "toolchains" / "msvc" / "7.1").mkdir(parents=True)
    (tmp_path / "toolchains" / "msvc" / toolchains.MANIFEST).write_text("{}")
    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(rich=[(0x84, 30729, 300), (0x91, 30729, 1)], linker=(9, 0)))
    with pytest.raises(ForkError, match="Visual C\\+\\+ 2008 SP1 \\(9.0\\), which comes in Microsoft Visual C\\+\\+ 2005 \\(8.0\\), 2008"):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None)
    assert not (tmp_path / "project").exists()
    # every installed pack goes to the build, 6.0-7.1's last: an older project's configure.py keeps only the last
    (tmp_path / "toolchains" / "msvc2005").mkdir()
    (tmp_path / "toolchains" / "msvc2005" / toolchains.MANIFEST).write_text("{}")
    monkeypatch.setattr(toolchains, "get", lambda tid: type("T", (), {"supported": False})() if tid == "wibo"
                        else toolchains.registry()[tid])
    assert scratch_pe.tool_args() == ["--msvc", str(tmp_path / "toolchains" / "msvc2005"),
                                      "--msvc", str(tmp_path / "toolchains" / "msvc")]
    # 2017's pack goes to the build like the others, and nothing about wine does (review of #136): a project whose
    # configure.py is older than wine would refuse an argument it doesn't know (its setup then failing, reanalyse
    # marking its steps tried). Its builds get wine through their environment instead (WindowsPC.build_env), and
    # nothing is started for a project that never builds a 2017 file (no prefix made, no server)
    from decompnet import wine

    (tmp_path / "toolchains" / "msvc2015").mkdir()
    (tmp_path / "toolchains" / "msvc2015" / toolchains.MANIFEST).write_text("{}")
    assert "msvc2015" not in "".join(scratch_pe.tool_args())  # (its SDK isn't installed: it can't build)
    (tmp_path / "toolchains" / "winsdk-10.0.17763").mkdir()
    (tmp_path / "toolchains" / "winsdk-10.0.17763" / toolchains.MANIFEST).write_text("{}")
    monkeypatch.setattr(wine, "needed", lambda: True)
    monkeypatch.setattr(wine, "find", lambda: "/opt/wine/bin/wine")
    monkeypatch.setattr(wine, "prepare", lambda *a, **k: pytest.fail("tool_args must start no wine"))
    assert scratch_pe.tool_args() == ["--msvc", str(tmp_path / "toolchains" / "msvc2015"),
                                      "--msvc", str(tmp_path / "toolchains" / "msvc2005"),
                                      "--msvc", str(tmp_path / "toolchains" / "msvc")]
    # and which packs wine runs (configure.py's runner): in the environment too, never configure.py's arguments
    assert consoles.get("pc").build_env() == {"DECOMPNET_WINE": "/opt/wine/bin/wine",
                                              "DECOMPNET_WINE_PREFIX": str(wine.prefix()),
                                              "DECOMPNET_WINE_PACKS": str(tmp_path / "toolchains" / "msvc2015")}
    monkeypatch.setattr(wine, "find", lambda: None)
    assert consoles.get("pc").build_env() == {}  # (no wine: compile.py says how to get it)
    monkeypatch.setattr(wine, "find", lambda: "/opt/wine/bin/wine")
    monkeypatch.setattr(wine, "needed", lambda: False)  # Windows: its compilers run themselves, nothing is set
    assert consoles.get("pc").build_env() == {}


def test_own_compilers_alone_need_no_downloaded_pack(tmp_path, monkeypatch):
    """A user with only their own Visual C++ copy builds a game of its build: configure.py gets the copy's compiler
    and no --msvc (there is no pack to name), while no pack and no copy still asks for the pack."""
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    monkeypatch.setattr(toolchains, "get", lambda tid: type("T", (), {"supported": False})() if tid == "wibo"
                        else toolchains.registry()[tid])
    copy = make_vc(tmp_path, "19.44.35229.0", "VC/bin/Hostx64/x64")
    toolchains.install("visualcpp", folder=copy, accept_license=True, log=lambda *_: None)
    [own] = kits.compilers(("visualcpp",))
    args = scratch_pe.tool_args(("visualcpp",))
    assert "--msvc" not in args
    assert scratch_pe.own_versions(args) == {own.version} == {"own-19.44.35229-x64"}
    assert args == scratch_pe.own_compiler_args([own])
    assert args[0] == "--own" and args[1].startswith("own-19.44.35229-x64=wine,")
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "none"))
    with pytest.raises(ForkError) as e:
        scratch_pe.tool_args(("visualcpp",))
    assert str(e.value) == ("PC games are built with Microsoft Visual C++, which is proprietary: install it in Setup "
                            "(Visual C++) if you accept that, then try again")


def test_the_demos_2017_build_uses_a_checkouts_own_wine_prefix(tmp_path, monkeypatch):
    """projects/demo-pc/build.py runs Visual C++ 2017 through wine from a checkout: in the prefix the app run from a
    checkout uses (#146: toolchains/.wine-dev), never the installed app's .wine, whose quit (`wineserver -k`) would
    stop the build's compiles; one $DECOMPNET_WINE_PREFIX names (the tests') stays."""
    import importlib.util

    from decompnet import wine
    from decompnet.app import edition

    spec = importlib.util.spec_from_file_location("demo_pc_build", DEMO / "build.py")
    build = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "argv", ["build.py", "14.16"])
    spec.loader.exec_module(build)
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(edition, "DEV", True)
    monkeypatch.setattr(wine, "problem", lambda what="": None)
    monkeypatch.setattr(wine, "find", lambda: "/opt/wine/bin/wine")
    monkeypatch.setattr(wine, "prepare", lambda log=print, where=None: where or wine.prefix())  # (wineboot: not here)
    monkeypatch.delenv("DECOMPNET_WINE_PREFIX")
    assert build.runner("msvc2015")[1]["WINEPREFIX"] == str(toolchains.root() / ".wine-dev")
    monkeypatch.setenv("DECOMPNET_WINE_PREFIX", str(tmp_path / "theirs"))
    assert build.runner("msvc2015")[1]["WINEPREFIX"] == str(tmp_path / "theirs")


def test_the_demos_2017_build_needs_only_visual_cpp_2017(tmp_path, monkeypatch):
    """build.py 14.16 compiles and links with 2017's own cl.exe and link.exe through wine: a 2017-only setup (no
    `msvc` pack, no wibo) builds it (review of #138: it required 6.0's pack, whose linker it doesn't use). Without a
    compiler: what it runs, with every other toolchain missing."""
    import importlib.util

    spec = importlib.util.spec_from_file_location("demo_pc_build", DEMO / "build.py")
    build = importlib.util.module_from_spec(spec)
    monkeypatch.setattr(sys, "argv", ["build.py", "14.16"])
    spec.loader.exec_module(build)
    pack = tmp_path / "msvc2015"
    (pack / "14.16" / "Bin").mkdir(parents=True)
    (pack / "14.16" / "Bin" / "cl.exe").write_text("")

    def require(tid: str) -> Path:
        if tid != "msvc2015":
            raise toolchains.ToolchainError(f"{tid} isn't installed")
        return pack

    ran = []

    def run(argv, cwd=None, env=None):
        ran.append([str(a) for a in argv])
        (tmp_path / "out" / "demoquest.exe").write_bytes(b"MZ")

    monkeypatch.setattr(build.toolchains, "require", require)
    monkeypatch.setattr(build.toolchains, "binary", require)
    monkeypatch.setattr(build, "runner", lambda tid: (["wine"], {}) if tid == "msvc2015" else require(tid))
    monkeypatch.setattr(build, "run", run)
    monkeypatch.setattr(build, "write_key", lambda: None)
    shutil.copy(DEMO / "pcmain.c", tmp_path)
    monkeypatch.setattr(build, "HERE", tmp_path)  # (its build folder: never the checkout's)
    monkeypatch.setattr(build, "BUILD", tmp_path / "out")
    build.main()
    # (lower case: on a Mac's case-insensitive disk build.py finds cl.exe as CL.EXE, the name it looks for first)
    assert [[a.lower() for a in argv[:2]] for argv in ran] == [["wine", str(pack / "14.16/bin/cl.exe").lower()]] * 2 + \
        [["wine", str(pack / "14.16/bin/link.exe").lower()]]


def test_a_projects_first_build_has_its_consoles_build_environment(tmp_path, monkeypatch):
    """The import's first builds run before the project's manifest is written, so the build runner didn't know the
    project's console, and a 2017 game's first build had no wine settings (review of #138: it failed). The PC import
    names its console for them (ForkProject.run's platform); a project's manifest says it from then on. Without a
    compiler: what the runner gives a build, and what the import asks of it."""
    from decompnet.consoles.pc import WindowsPC

    monkeypatch.setattr(WindowsPC, "build_env", lambda self: {"DECOMP_TEST_BUILD_ENV": "pc's"})
    root = tmp_path / "project"
    root.mkdir()
    show = ["python", "-c", "import os; print('seen:', os.environ.get('DECOMP_TEST_BUILD_ENV', 'none'))"]

    def seen(**more) -> str:
        ok, output = ForkProject(root).run(show, log=lambda _: None, timeout=30, **more)
        assert ok, output
        return output.splitlines()[-1]

    assert seen() == "seen: none"  # (no manifest, no console named: nothing a console adds)
    assert seen(platform="pc") == "seen: pc's"
    (root / ".decomp.wtf.json").write_text(json.dumps({"created": "from scratch", "platform": "pc"}))
    assert seen() == "seen: pc's"
    asked = []
    monkeypatch.setattr(ForkProject, "run", lambda self, cmd, **k: (asked.append(k.get("platform")), (True, ""))[1])
    scratch_pe._run(["ninja", "prepare"], root, "the first build", log=lambda _: None)
    assert scratch_pe._header_compiles(root, "TEST", "text_00401000", log=lambda _: None)
    assert asked == ["pc", "pc"]  # (both builds the import runs before it writes the manifest)
    create = next(n for n in ast.walk(ast.parse(Path(scratch_pe.__file__).read_text(encoding="utf-8")))
                  if isinstance(n, ast.FunctionDef) and n.name == "create")
    calls = [c for c in ast.walk(create) if isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
             and c.func.id in ("_run", "_header_compiles")]
    named = [[*c.args[4:], *(k.value for k in c.keywords if k.arg == "platform")] for c in calls]
    assert len(calls) >= 3 and all(len(n) == 1 and isinstance(n[0], ast.Name) and n[0].id == "platform"
                                   for n in named), "create runs a first build without its console (platform)"


def test_a_project_with_older_tools_sets_up_with_wine_installed(tmp_path, monkeypatch):
    """The reverse of a project configured before wine (review of #136): one whose tools/configure.py is older than
    the 2017 pack (restored from a save, or opened before its tools were brought up to date) runs its setup with
    the current tool_args, which hold no argument it doesn't know, wine installed or not."""
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    for tid in ("msvc", "msvc2015", "winsdk-10.0.17763"):
        (tmp_path / "toolchains" / tid).mkdir(parents=True)
        (tmp_path / "toolchains" / tid / toolchains.MANIFEST).write_text("{}")
    monkeypatch.setattr(toolchains, "get", lambda tid: type("T", (), {"supported": False})() if tid == "wibo"
                        else toolchains.registry()[tid])
    from decompnet import wine

    monkeypatch.setattr(wine, "needed", lambda: True)
    monkeypatch.setattr(wine, "find", lambda: "/opt/wine/bin/wine")
    root = tmp_path / "project"
    (root / "tools").mkdir(parents=True)
    # the arguments the template's configure.py took before the 2017 pack; argparse refuses any other (exit 2)
    (root / "tools/configure.py").write_text("import argparse\np = argparse.ArgumentParser()\n"
                                             "p.add_argument('version')\np.add_argument('--msvc', action='append')\n"
                                             "p.add_argument('--wibo')\n"
                                             "p.parse_args()\n")
    (root / ".decomp.wtf.json").write_text(json.dumps({"created": "from scratch", "platform": "pc", "setup": [
        ["python", "tools/configure.py", "game", "--msvc", "/elsewhere"], ["ninja"]]}))
    first = ForkProject(root).setup_commands()[0]
    assert "/elsewhere" not in first and str(tmp_path / "toolchains" / "msvc2015") in first  # (this computer's tools)
    done = subprocess.run(first, cwd=root, capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr


def test_a_2017_game_without_its_sdk_or_wine_says_so_before_ghidra_runs(tmp_path, monkeypatch):
    """2017's compilers need the Windows 10 SDK (a toolchain of its own) and, off Windows, wine: the import says which
    is missing instead of failing at its first build."""
    from decompnet import wine

    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    (tmp_path / "toolchains" / "msvc2015" / "14.16").mkdir(parents=True)
    (tmp_path / "toolchains" / "msvc2015" / toolchains.MANIFEST).write_text("{}")
    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(rich=[(0x105, 27027, 300), (0x102, 27027, 1)], linker=(14, 16)))
    with pytest.raises(ForkError, match="Visual C\\+\\+ 2017 \\(14.16\\), which comes in Microsoft Visual C\\+\\+ 2017 \\(14.16\\)"):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None)
    (tmp_path / "toolchains" / "winsdk-10.0.17763").mkdir()
    (tmp_path / "toolchains" / "winsdk-10.0.17763" / toolchains.MANIFEST).write_text("{}")
    monkeypatch.setattr(wine, "needed", lambda: True)
    monkeypatch.setattr(wine, "problem", lambda what="": "wine isn't installed")
    with pytest.raises(ForkError, match="wine isn't installed"):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None)
    assert not (tmp_path / "project").exists()


@pytest.mark.parametrize("name, flags, rows, says", [
    # its code's section unnamed and marked as data, as a protector leaves it
    (b"", 0xC0000040, [(0x401000, 0x401007), (0x401008, 0x401010)],
     "Ghidra found 2 functions in this program, but its headers mark no code where they are: an unnamed section (at "
     "0x00401000). "),
    # marked as code, but Ghidra's one function is past what the loader maps
    (b".text", 0x60000020, [(0x401010, 0x401011)],
     "Ghidra found 1 function in this program, but none in code decompdecomp can read")])
def test_an_import_that_keeps_no_function_says_why_before_the_first_build(tmp_path, monkeypatch, name, flags, rows,
                                                                            says):
    """GitHub #408: an unpacked program whose headers didn't mark its code as code. Ghidra found its functions, analyse
    kept none of them, and the import went on with no source file until ninja refused the build.ninja: "expected path".
    It stops after the analysis now, says why, and leaves no project folder behind."""
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    (tmp_path / "toolchains" / "msvc" / "6.0").mkdir(parents=True)
    (tmp_path / "toolchains" / "msvc" / toolchains.MANIFEST).write_text("{}")
    monkeypatch.setattr(toolchains, "runtime_error", lambda tid: None)
    monkeypatch.setattr(scratch_pe, "ensure_ghidra", lambda log: None)
    monkeypatch.setattr(ghidra, "functions", lambda program, timeout=3600: [_row(*r) for r in rows])
    # push ebp; mov ebp, esp; xor eax, eax; pop ebp; ret; int3; and the same with inc eax
    program = bytearray(_tiny_exe(bytes.fromhex("558bec33c05dc3cc558bec33c0405dc3")))
    section = 0x40 + 24 + 0xE0  # (where its section's header is)
    struct.pack_into("<8s", program, section, name)
    struct.pack_into("<I", program, section + 36, flags)
    game = tmp_path / "game.exe"
    game.write_bytes(program)
    with pytest.raises(ForkError, match=re.escape(says)):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None, args=["--msvc", str(tmp_path)])
    assert not (tmp_path / "project").exists()


RICH_2008_HOTFIX = [(0x84, 30411, 300), (0x91, 30411, 1)]  # a 2008 hotfix build: its cl.exe runs under wibo
RICH_2019 = [(0x109, 30137, 658), (0x104, 24234, 556), (0x105, 24215, 395), (0x102, 30137, 1)]  # 2019's: wine runs it


def _own_copy_import(tmp_path, monkeypatch, files: dict[str, bytes],
                     *copies: tuple[str, str]) -> tuple[Path, list[str]]:
    """A game's files made by hand (its .exe and its DLLs: name -> a program's headers) and the user's Visual C++
    copies, set up in Setup (`copies`: c2.dll's version, where the compiler is in the copy): (its .exe, the import's
    configure.py arguments, as the app gives them). The import is stopped where it would install Ghidra
    (ensure_ghidra raises "Ghidra stops here"): a test sees its checks, and none of its analysis."""
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    for i, (build, layout) in enumerate(copies):
        toolchains.install("visualcpp", folder=make_vc(tmp_path / f"vc{i}", build, layout), accept_license=True,
                           log=lambda *_: None)
    for name, data in files.items():
        (tmp_path / name).write_bytes(data)

    def no_ghidra(log):
        raise ForkError("Ghidra stops here")

    monkeypatch.setattr(scratch_pe, "ensure_ghidra", no_ghidra)
    return tmp_path / "game.exe", ["--msvc", str(tmp_path / "msvc"),
                                   *scratch_pe.own_compiler_args(kits.compilers(("visualcpp",)))]


@pytest.mark.parametrize("machine, rich, copy, name", [
    (0x14C, RICH_2019, ("19.29.30137.0", "VC/bin"), "your Visual C++ 2019 (19.29.30137.0)"),  # 2019: wibo can't run it
    (0x8664, [(0x84, 30729, 300), (0x91, 30729, 1)], ("15.0.30729.1", "VC/bin/amd64"),
     "your Visual C++ 2008 SP1 (15.0.30729.1, 64-bit)")])  # 2008's, hosted by a 64-bit cl.exe, for a 64-bit game
def test_a_game_that_builds_with_an_own_copy_through_wine_needs_wine_before_ghidra_runs(
        tmp_path, monkeypatch, machine, rich, copy, name):
    """A copy of the user's own had none of a pack's checks (Setup only records its folder). Without wine the import
    ran Ghidra over the whole game for minutes, then stopped at its first cl.exe; with wine and no pack that needs it,
    nothing had made the app's prefix, and the first build's cl.exes all started wine on an empty one at once. Now
    wine's lack is said first, and the prefix is made once, before Ghidra is installed or run."""
    from decompnet import wine

    game, args = _own_copy_import(tmp_path, monkeypatch, {"game.exe": _windows_program(machine=machine, rich=rich)},
                                  copy)
    monkeypatch.setattr(wine, "needed", lambda: True)
    monkeypatch.setattr(wine, "find", lambda: None)
    lacks = (f"this game builds with {name}, which needs what this computer lacks: it runs through wine on Linux and "
             "macOS, and this computer has no wine. ")
    with pytest.raises(ForkError, match=re.escape(lacks) + "(?:On a Mac:|On Linux:)"):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None, args=args)
    assert not (tmp_path / "project").exists()
    made, said = [], []

    def prepare(log=print, where=None):  # (its line is indented, as a pack's install log has it)
        made.append(where)
        log("  preparing wine for the Windows compilers (once; up to a minute): its own prefix in /x")

    monkeypatch.setattr(wine, "problem", lambda what="": None)
    monkeypatch.setattr(wine, "prepare", prepare)
    with pytest.raises(ForkError, match="Ghidra stops here"):
        scratch_pe.create(tmp_path / "project", game, log=said.append, args=args)
    assert made == [None]  # the app's prefix, once
    assert "preparing wine for the Windows compilers (once; up to a minute): its own prefix in /x" in said  # unindented
    # (one wine can't make stops the import with the reason, as a pack's install does, not its first build)
    def cannot(log=print, where=None):
        raise RuntimeError("wine couldn't prepare its prefix in /x (wineboot exited with 1): out of disk")

    monkeypatch.setattr(wine, "prepare", cannot)
    with pytest.raises(ForkError, match=re.escape(f"this game builds with {name}, which runs through wine, and wine "
                                                  "couldn't prepare its prefix in /x (wineboot exited with 1): out of "
                                                  "disk")):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None, args=args)


def test_an_own_copy_wibo_runs_needs_no_wine_and_windows_needs_none(tmp_path, monkeypatch):
    """Only a copy that wine runs is asked for wine, and only off Windows, which runs the compilers itself."""
    from decompnet import wine

    game, args = _own_copy_import(tmp_path, monkeypatch, {"game.exe": _windows_program(rich=RICH_2008_HOTFIX)},
                                  ("15.0.30411.1", "VC/bin"), ("19.29.30137.0", "VC/bin"))
    monkeypatch.setattr(wine, "needed", lambda: True)
    monkeypatch.setattr(wine, "problem", lambda what="": pytest.fail("a copy wibo runs needs no wine"))
    monkeypatch.setattr(wine, "prepare", lambda *a, **k: pytest.fail("a copy wibo runs needs no prefix"))
    with pytest.raises(ForkError, match="Ghidra stops here"):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None, args=args)
    monkeypatch.setattr(wine, "needed", lambda: False)  # Windows
    monkeypatch.setattr(wine, "problem", lambda what="": pytest.fail("Windows runs the compilers themselves"))
    game.write_bytes(_windows_program(rich=RICH_2019))
    with pytest.raises(ForkError, match="Ghidra stops here"):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None, args=args)


def test_a_dll_that_builds_with_an_own_copy_through_wine_needs_wine_before_ghidra_runs(tmp_path, monkeypatch):
    """The files of a game's DLL build with a copy of the user's own when the user has the Visual C++ that built the
    DLL: one wine runs is asked for wine too, before Ghidra analyses the program or the DLL."""
    from decompnet import wine

    files = {"game.exe": _windows_program(rich=RICH_2008_HOTFIX), "engine.dll": _windows_program(rich=RICH_2019)}
    game, args = _own_copy_import(tmp_path, monkeypatch, files, ("15.0.30411.1", "VC/bin"), ("19.29.30137.0", "VC/bin"))
    monkeypatch.setattr(wine, "needed", lambda: True)
    monkeypatch.setattr(wine, "find", lambda: None)
    with pytest.raises(ForkError, match=re.escape(
            "the game's DLL engine.dll builds with your Visual C++ 2019 (19.29.30137.0), which needs what this "
            "computer lacks: it runs through wine on Linux and macOS, and this computer has no wine. ")):
        scratch_pe.create(tmp_path / "project", game, log=lambda *_: None, args=args)
    assert not (tmp_path / "project").exists()


def test_whole_program_optimisation_is_named_and_a_mostly_ltcg_game_builds_in_harness_mode(tmp_path, monkeypatch):
    """A game built mostly with /GL isn't refused: it starts in harness mode, as an Xbox LTCG game does (its units'
    drivers build with /GL and /LTCG). The user can say otherwise; a 64-bit game is still refused (the harness is
    32-bit x86 only)."""
    mostly = scratch_pe.describe(_windows_program(rich=[(0x60, 3077, 100), (0x64, 3077, 300)]))
    assert (mostly.whole_program, mostly.compiled) == (300, 400)
    assert mostly.harness() and mostly.blockers() == []
    harness_said = ("300 of its 400 compiled files were built with whole-program optimisation (/GL): their functions "
                    "match in harness mode (tools/ltcg.py), when their unit's driver in harness/ calls them")
    assert mostly.cannot_match() == [harness_said]
    assert "300 of its 400 compiled files with whole-program optimisation" in mostly.summary()
    assert mostly.blockers(False)[0] == (
        "300 of its 400 compiled files were built with whole-program optimisation (/GL and /LTCG): the linker made "
        "their code for the whole program at once, inlining across files, so no file's code can be matched on its own")
    assert mostly.cannot_match(False) == [
        "300 of its 400 compiled files were built with whole-program optimisation (/GL): their functions can't match"]
    assert not scratch_pe.describe(_windows_program(machine=0x8664, rich=[(0x60, 3077, 100), (0x64, 3077, 300)])
                                   ).harness()  # x64: the harness is 32-bit x86 only
    # only some files: harness mode too, the rest builds as today
    some = scratch_pe.describe(_windows_program(rich=[(0x60, 3077, 300), (0x64, 3077, 10)]))
    assert some.harness() and some.blockers() == []
    assert some.cannot_match() == [
        "10 of its 310 compiled files were built with whole-program optimisation (/GL): their functions match in "
        "harness mode (tools/ltcg.py), when their unit's driver in harness/ calls them"]
    assert some.cannot_match(False) == [
        "10 of its 310 compiled files were built with whole-program optimisation (/GL): their functions can't match"]
    assert "10 of its 310 compiled files with whole-program optimisation" in some.summary()
    # the user's choice ("on"/"off") overrides the Rich header's word
    none = scratch_pe.describe(_windows_program(rich=[(0x60, 3077, 300)]))
    assert not none.harness() and none.blockers() == [] and none.cannot_match() == []
    assert none.harness(True) and none.blockers(True) == [] and none.cannot_match(True) == []
    assert not none.harness(False)
    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(rich=[(0x60, 3077, 100), (0x64, 3077, 300)]))
    info = scratch_pe.game_info(game)
    assert info["ltcg"] is True and info["cannot_match"] == [harness_said]
    assert scratch_pe._whole_program_plan()(None, [])["manifest"] == {"ltcg": True}
    with pytest.raises(ForkError, match=re.escape("300 of its 400 compiled files were built with whole-program "
                                                  "optimisation (/GL and /LTCG)")):
        scratch_pe.game_info(game, False)
    assert scratch_pe.game_info(game, True)["ltcg"] is True
    game.write_bytes(_windows_program(rich=[(0x60, 3077, 300)]))
    assert scratch_pe.game_info(game)["ltcg"] is False
    assert scratch_pe.game_info(game, True)["ltcg"] is True
    # the console asks the question and passes the answer on as True/False (auto: None)
    pc = consoles.get("pc")
    seen = {}
    monkeypatch.setattr(scratch_pe, "create", lambda root, game, **kw: seen.update(kw) or {"platform": "pc"})
    monkeypatch.setattr(scratch_pe, "tool_args", lambda *a, **k: [])  # (the choice passed on, whatever is installed)
    for choice, want in (("auto", None), ("on", True), ("off", False), (None, None)):
        pc.create_project(tmp_path / "x", game, ltcg=choice)
        assert seen["ltcg"] is want


def test_the_imports_ltcg_choice_refuses_a_mostly_gl_game_when_told_off(tmp_path):
    from decompnet.app.engine import RomNetwork

    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(rich=[(0x60, 3077, 100), (0x64, 3077, 300)]))
    net = RomNetwork(tmp_path / "app.db", tmp_path / "work")
    with pytest.raises(ForkError, match=re.escape("300 of its 400 compiled files were built with whole-program "
                                                  "optimisation (/GL and /LTCG)")):
        net.import_rom(game, confirmed=True, log=lambda *_: None, options={"ltcg": "off"})
    assert not list((tmp_path / "work").glob("game*"))


@pytest.mark.parametrize("harness", [False, True])
def test_a_gl_dll_is_told_harness_mode_matches_it_only_in_a_harness_project(tmp_path, monkeypatch, harness):
    """A game with no /GL files of its own doesn't start in harness mode, and the import still said a DLL's /GL
    functions match in it, as nobody had answered its question (review of #413)."""
    from decompnet.forks import ghidra

    code = PUSH_FRAME + bytes.fromhex("5dc3")
    game, args = _own_copy_import(tmp_path, monkeypatch, {"game.exe": _tiny_exe(code), "engine.dll": _tiny_exe(code)},
                                  ("15.0.30411.1", "VC/bin"))
    built = scratch_pe.describe(_windows_program(rich=[(0x60, 3077, 300), (0x64, 3077, 10)]))
    dll = scratch_pe.read_pe((tmp_path / "engine.dll").read_bytes())
    monkeypatch.setattr(scratch_pe, "find_modules", lambda *_: (
        [scratch_pe.Module(tmp_path / "engine.dll", "engine.dll", "engine", dll, built, dll.image_base)], []))
    monkeypatch.setattr(scratch_pe, "ensure_ghidra", lambda log: None)
    monkeypatch.setattr(ghidra, "functions", lambda path: [_row(TEXT, TEXT + len(code))])
    said = []

    def log(line):
        said.append(line)
        if line.startswith("engine.dll: 1 functions"):
            raise ForkError("the DLL is read")  # (before the project is written)

    info = {**scratch_pe.game_info(game), "compiler": "own-15.0.30411", "ltcg": harness}
    with pytest.raises(ForkError, match="the DLL is read"):
        scratch_pe.create(tmp_path / "project", game, log=log, args=args, info=info)
    (why,) = [line for line in said if line.startswith("what can't match in engine.dll: ")]
    assert ("match in harness mode" in why) is harness and ("can't match" in why.split(": ", 1)[1]) is not harness


def test_a_program_for_another_processor_is_the_pcs_and_told_why_it_cant_start(tmp_path):
    """The drop refused every 64-bit .exe with "decompdecomp starts PC games from their 32-bit x86 .exe". x64 games
    start now; a program for another processor (64-bit ARM) is told why it can't."""
    from decompnet.forks.project import ForkError

    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(machine=0xAA64, rich=[(0x105, 27027, 300), (0x102, 27027, 1)]))
    assert consoles.identify(game).id == "pc"
    from decompnet.app.engine import RomNetwork

    net = RomNetwork(tmp_path / "app.db", tmp_path / "work")
    with pytest.raises(ForkError) as e:  # the import, before it installs or runs anything
        net.import_rom(game, confirmed=True, log=lambda *_: None)
    assert "64-bit ARM program" in str(e.value) and "32-bit x86 and 64-bit x64" in str(e.value)
    assert not list((tmp_path / "work").glob("game*"))
    game.write_bytes(_windows_program(machine=0x8664, rich=[(0xCF, 60610, 1204), (0xCC, 50727, 1)]))
    x64 = scratch_pe.describe(game.read_bytes())
    assert "64-bit (x64), built with Visual C++ 2012 Update 3 (11.0, build 60610)" in x64.summary()
    assert x64.blockers() == [] and x64.pack_version == "14.16-x64"
    game.write_bytes(_windows_program(rich=[(0x0B, 8966, 148)]))
    info = scratch_pe.game_info(game)
    assert info["compiler"] == "6.0" and info["cannot_match"] == []
    assert info["summary"] == ("32-bit x86, built with Visual C++ 6.0 SP5 (build 8966), no whole-program "
                               "optimisation, no DRM or packer found")


def test_drm_and_packers_are_named_never_unpacked():
    def wrapper(*sections):
        return scratch_pe.describe(_windows_program(sections=(".text", ".rdata", ".data", *sections)))

    steam = wrapper(".bind")
    assert steam.wrapper == "SteamStub (Steam's DRM)" and "never removes or gets around" in steam.blockers()[0]
    assert wrapper("stxt774", "stxt371").wrapper == "SafeDisc" and wrapper(".securom").wrapper == "SecuROM"
    upx = scratch_pe.describe(_windows_program(sections=("UPX0", "UPX1", ".rsrc")))
    assert upx.packed and "compressed with UPX" in upx.blockers()[0]
    denuvo = wrapper(".xtext", ".xpdata", ".srdata", ".tls", ".pdata", ".reloc", ".rsrc", ".idata")
    assert denuvo.wrapper == "Denuvo"
    # a 2002 game's thirteen sections, its exports' .edata among them, are no wrapper's
    plain = scratch_pe.describe(_windows_program(sections=(".text", "_rwcseg", ".rdata", ".exc", ".rsrc", ".data",
                                                           ".CRT", ".idata", ".tls", "_rwdseg", ".bss", ".edata",
                                                           ".reloc")))
    assert plain.wrapper is None and plain.blockers() == []


# Hand-made x86 code and programs (pieces of functions, the rebuild check): no compiler needed.
PUSH_FRAME = bytes.fromhex("558bec")  # push ebp; mov ebp, esp
CALL_0 = bytes.fromhex("e800000000")  # call (a function Ghidra took for one that never returns: throw)
EH_EPILOGUE = bytes.fromhex("8b4df45f8be55dc3")  # mov ecx, [ebp-0xc]; pop edi; mov esp, ebp; pop ebp; ret
FRAME_RET = PUSH_FRAME + bytes.fromhex("33c08be55dc3")  # ...; xor eax, eax; mov esp, ebp; pop ebp; ret
CATCH = bytes.fromhex("8b45ecc3")  # mov eax, [ebp-0x14]; ret: the frame's locals, after the function's return
UNWIND = bytes.fromhex("8d4df0e900000000")  # lea ecx, [ebp-0x10]; jmp <destructor>: a .text$x funclet


def test_a_piece_ghidra_cut_off_is_the_rest_of_the_function_before_it():
    from decompnet.arch import x86

    # a lone epilogue after a call Ghidra took for one that never returns: the code before runs on into it
    assert "runs on" in x86.piece(PUSH_FRAME + bytes.fromhex("6a00") + CALL_0, EH_EPILOGUE)
    assert "restores edi" in x86.piece(PUSH_FRAME + CALL_0, bytes.fromhex("5f5ec3"))  # pop edi; pop esi; ret
    # a catch block after the return of a function with an ebp frame
    assert "frame" in x86.piece(FRAME_RET, CATCH)
    # without a frame, a short jump from the code before says it continues there (push ebx; mov ebx, ecx; test eax,
    # eax; je +2; pop ebx; ret), then mov eax, [ebx+0x14]; pop ebx; ret
    assert "short jump" in x86.piece(bytes.fromhex("538bd985c074025bc3"), bytes.fromhex("8b43145bc3"))
    assert x86.piece(bytes.fromhex("538bd985c074005bc3"), bytes.fromhex("8b43145bc3")) is None  # (jumps within)


def test_whole_functions_and_exception_funclets_are_not_pieces():
    from decompnet.arch import x86

    assert x86.piece(FRAME_RET + b"\xcc\xcc", CATCH) is None  # padding ends a function
    assert x86.piece(FRAME_RET, PUSH_FRAME + bytes.fromhex("8b4508c3")) is None  # sets its frame before using it
    # MSVC's .text$x funclets use their parent's ebp without a frame, by design: each follows another, which ends
    # with a jmp and sets up no frame (the exception-handling stubs are set aside by their own rule)
    assert x86.piece(UNWIND, UNWIND) is None
    assert x86.piece(bytes.fromhex("b878563412e900000000"), UNWIND) is None  # mov eax, <FuncInfo>; jmp handler
    # a function setting its frame through __EH_prolog (mov eax, <handler>; call), or with enter
    assert x86.piece(FRAME_RET, bytes.fromhex("b878563412") + CALL_0 + bytes.fromhex("8b4508c3")) is None
    assert x86.piece(PUSH_FRAME + CALL_0, bytes.fromhex("c8800000608b450cc3")) is None
    # xor esi, esi only sets esi; a function saving what it restores is whole
    assert x86.piece(PUSH_FRAME + CALL_0, bytes.fromhex("33f68bc6c3")) is None
    assert x86.piece(PUSH_FRAME + CALL_0, bytes.fromhex("56be010000005ec3")) is None
    assert x86.piece(PUSH_FRAME + CALL_0 + b"\x8b", EH_EPILOGUE) is None  # code before ends mid-instruction: data
    # MSVC's alignment filler after a hand-written function (lea esp, [esp]; mov edi, edi) does nothing
    assert x86.piece(bytes.fromhex("578b7c2408eb6a"), bytes.fromhex("8da424000000008bff")) is None


TEXT = 0x401000


def _tiny_exe(code: bytes, data: bytes = b"", directories: dict[int, tuple[int, int]] | None = None) -> bytes:
    """A 32-bit Windows program whose .text (at 0x401000) is `code`, with .rdata (at 0x402000) `data` when given, and
    these data directories (number -> (address relative to the image base, size)): just what read_pe and delink.py
    read."""
    pe_at, opt_bytes, raw_at = 0x40, 0xE0, 0x200
    head = bytearray(raw_at)
    head[:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, pe_at)
    head[pe_at:pe_at + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", head, pe_at + 4, 0x14C, 2 if data else 1, 0, 0, 0, opt_bytes, 0x102)
    opt = pe_at + 24
    struct.pack_into("<H", head, opt, 0x10B)
    struct.pack_into("<I", head, opt + 16, TEXT - 0x400000)  # entry
    struct.pack_into("<I", head, opt + 28, 0x400000)  # image base
    struct.pack_into("<I", head, opt + 56, 0x3000 if data else 0x2000)  # image size
    for number, (rva, size) in (directories or {}).items():
        struct.pack_into("<II", head, opt + 96 + 8 * number, rva, size)
    struct.pack_into("<8sIIIIIIHHI", head, opt + opt_bytes, b".text", len(code), TEXT - 0x400000, len(code), raw_at,
                     0, 0, 0, 0, 0x60000020)
    if not data:
        return bytes(head) + code
    data_at = raw_at + -(-len(code) // raw_at) * raw_at  # (each section in its own 0x200 bytes of the file)
    struct.pack_into("<8sIIIIIIHHI", head, opt + opt_bytes + 40, b".rdata", len(data), 0x2000,
                     -(-len(data) // raw_at) * raw_at, data_at, 0, 0, 0, 0, 0x40000040)
    return bytes(head) + code.ljust(data_at - raw_at, b"\0") + data.ljust(-(-len(data) // raw_at) * raw_at, b"\0")


def _row(start: int, end: int) -> dict:
    return {"entry": start, "end": end, "name": f"FUN_{start:08x}", "source": "DEFAULT", "purge": 0,
            "convention": "__cdecl"}


# 0x401000 a function with a frame, cut by Ghidra at a call to 0x401020 (taken for one that never returns), holding
# its own piece's address (mov eax, 0x40100f); 0x40100f its epilogue; 0x401020 another function, which jumps to it
OWNER = PUSH_FRAME + bytes.fromhex("b80f104000") + bytes.fromhex("e813000000") + bytes.fromhex("6a00")
PROGRAM = (OWNER + EH_EPILOGUE).ljust(0x20, b"\x90") + PUSH_FRAME + bytes.fromhex("5dc3")
ROWS = [_row(0x401000, 0x40100F), _row(0x40100F, 0x401017), _row(0x401020, 0x401025)]


def test_a_piece_is_delinked_with_the_function_it_belongs_to():
    pe = scratch_pe.read_pe(_tiny_exe(PROGRAM))
    found = scratch_pe.analyse(pe, ROWS)
    assert [f.addr for f in found] == [0x401000, 0x40100F, 0x401020]
    functions, joined = scratch_pe.merge_pieces(pe, found, log=lambda *_: None)
    assert joined == {"_func_00401000": ["_func_0040100F"]}
    whole = functions[0]
    assert (whole.addr, whole.size) == (0x401000, 0x20)  # the epilogue and the padding after it
    # its piece's address is its own now (a label, as delink.py writes $L), the call still a relocation
    assert whole.relocs == [(4, scratch_pe.DIR32, None, 0xF), (9, scratch_pe.REL32, "_func_00401020", 0)]
    # matched functions stay as they are; so does a piece another function calls (Ghidra was right: a function)
    assert scratch_pe.merge_pieces(pe, found, keep={"_func_0040100F"}, log=lambda *_: None)[1] == {}
    called = (OWNER + EH_EPILOGUE).ljust(0x20, b"\x90") + bytes.fromhex("e8eaffffffc3")  # call 0x40100f; ret
    pe = scratch_pe.read_pe(_tiny_exe(called))
    assert scratch_pe.merge_pieces(pe, scratch_pe.analyse(pe, ROWS), log=lambda *_: None)[1] == {}
    # nor one another function jumps into: a linker that shares one tail between functions (link-time code
    # generation) leaves that jump naming the piece, a symbol the join would take away
    jumped = (OWNER + EH_EPILOGUE).ljust(0x20, b"\x90") + bytes.fromhex("e9eaffffff")  # jmp 0x40100f
    pe = scratch_pe.read_pe(_tiny_exe(jumped))
    assert scratch_pe.merge_pieces(pe, scratch_pe.analyse(pe, ROWS), log=lambda *_: None)[1] == {}


def test_a_catch_block_with_nothing_to_do_is_joined_to_its_function():
    """`catch (...) {}` in a Visual C++ 2017 program: its funclet is only `mov eax, <where the function goes on>;
    ret`, and the code it resumes at (the rest of the function, after its own return) followed it. Neither uses the
    function's frame before the other, so both stayed functions of their own that no C makes."""
    owner = PUSH_FRAME + bytes.fromhex("33c08be55dc3")  # ...; xor eax, eax; mov esp, ebp; pop ebp; ret
    catch = bytes.fromhex("b8") + struct.pack("<I", TEXT + len(owner) + 6) + b"\xc3"  # mov eax, <the next>; ret
    rest = bytes.fromhex("83c8ff") + EH_EPILOGUE  # or eax, -1; mov ecx, [ebp-0xc]; ...; pop ebp; ret
    pe = scratch_pe.read_pe(_tiny_exe(owner + catch + rest))
    rows = [_row(TEXT, TEXT + len(owner)), _row(TEXT + len(owner), TEXT + len(owner) + 6),
            _row(TEXT + len(owner) + 6, TEXT + len(owner) + 6 + len(rest))]
    functions, joined = scratch_pe.merge_pieces(pe, scratch_pe.analyse(pe, rows), log=lambda *_: None)
    assert [(f.addr, f.size) for f in functions] == [(TEXT, len(owner + catch + rest))], joined
    # a function that returns another's address (its own start, or code past what follows it) is no catch block
    for target in (TEXT, TEXT + len(owner) + 7):
        catch = bytes.fromhex("b8") + struct.pack("<I", target) + b"\xc3"
        pe = scratch_pe.read_pe(_tiny_exe(owner + catch + FRAME_RET))
        rows = [_row(TEXT, TEXT + len(owner)), _row(TEXT + len(owner), TEXT + len(owner) + 6),
                _row(TEXT + len(owner) + 6, TEXT + len(owner) + 6 + len(FRAME_RET))]
        assert len(scratch_pe.merge_pieces(pe, scratch_pe.analyse(pe, rows), log=lambda *_: None)[0]) == 3


def _built_by(exe: bytes, linker: tuple[int, int]) -> bytes:
    """The program with another linker version in its optional header: without a Rich header, what names its
    Visual C++ (describe)."""
    out = bytearray(exe)
    out[0x40 + 24 + 2:0x40 + 24 + 4] = bytes(linker)
    return bytes(out)


def test_the_int3_after_a_call_that_never_returns_is_its_functions_from_2015_on():
    """Visual C++ 2015 and newer put an int3 after a call that never returns (`throw`: _CxxThrowException), as part
    of the function; it read as the linker's padding, and a 2017 game's function that throws matched at 97%, one
    byte short. Older compilers leave none: there the int3 after such a call is padding."""
    thrower = PUSH_FRAME + bytes.fromhex("6a00 6a00 e8") + struct.pack("<i", 0x20 - 15)  # ...; call 0x401020
    code = (thrower + b"\xcc").ljust(0x20, b"\xcc") + FRAME_RET
    rows = [_row(TEXT, TEXT + len(thrower)), _row(TEXT + 0x20, TEXT + 0x20 + len(FRAME_RET))]
    for linker, size in (((14, 16), len(thrower) + 1), ((14, 0), len(thrower) + 1), ((10, 0), len(thrower))):
        found = scratch_pe.analyse(scratch_pe.read_pe(_built_by(_tiny_exe(code), linker)), rows)
        assert [(f.addr, f.size) for f in found] == [(TEXT, size), (TEXT + 0x20, len(FRAME_RET))], linker
    returns = (FRAME_RET + b"\xcc").ljust(0x20, b"\xcc") + FRAME_RET  # (a ret: the int3 after it is padding)
    found = scratch_pe.analyse(scratch_pe.read_pe(_built_by(_tiny_exe(returns), (14, 16))),
                               [_row(TEXT, TEXT + len(FRAME_RET)), _row(TEXT + 0x20, TEXT + 0x20 + len(FRAME_RET))])
    assert found[0].size == len(FRAME_RET)


def _importing(dlls: list[str]) -> bytes:
    """A program importing (nothing) from each of `dlls`: its import directory in its .text."""
    table = (len(dlls) + 1) * 20
    names, at = b"", table + 4  # (one zero entry, every DLL's import lookup table and address table)
    descriptors = b""
    for dll in dlls:
        descriptors += struct.pack("<IIIII", TEXT - 0x400000 + table, 0, 0, TEXT - 0x400000 + at + len(names),
                                   TEXT - 0x400000 + table)
        names += dll.encode() + b"\0"
    exe = bytearray(_tiny_exe(descriptors + bytes(20) + bytes(4) + names + FRAME_RET))
    struct.pack_into("<II", exe, 0x40 + 24 + scratch_pe.IMPORTS_AT, TEXT - 0x400000, table)
    return bytes(exe)


def test_a_program_importing_its_c_runtime_from_a_dll_is_named():
    """A 2017 game built with /MD (Visual Studio's release default) calls the C runtime through its imports (`call
    [__imp__strncpy]`): its project builds with /MD (configure_settings, next test)."""
    pe = scratch_pe.read_pe(_importing(["KERNEL32.dll", "VCRUNTIME140.dll", "api-ms-win-crt-string-l1-1-0.dll",
                                        "d3d9.dll"]))
    assert pe.dlls == ["KERNEL32.dll", "VCRUNTIME140.dll", "api-ms-win-crt-string-l1-1-0.dll", "d3d9.dll"]
    assert scratch_pe.dll_runtime(pe) == ["VCRUNTIME140.dll", "api-ms-win-crt-string-l1-1-0.dll"]
    assert scratch_pe.dll_runtime(scratch_pe.read_pe(_importing(["MSVCR71.dll", "msvcp140_1.dll", "msvcrt.dll"]))) == \
        ["MSVCR71.dll", "msvcp140_1.dll", "msvcrt.dll"]
    assert scratch_pe.dll_runtime(scratch_pe.read_pe(_importing(["KERNEL32.dll", "USER32.dll"]))) == []


def test_a_projects_flags_follow_its_compiler_and_how_it_takes_its_c_runtime():
    """What create writes into the project's tools/configure.py (configure_settings), read back as configure.py reads
    it: /MD for a 2015-and-newer game that imports its C runtime from DLLs, never for one with its own copy (/MT) or
    an older compiler's (msvcr71, older games: not yet), and /EHsc for /GX from 2005 on. Each change must find its
    line in the template, or the project would quietly build without it (review of #138: no test called create).
    The flags are the whole game's: a DLL of the game's built the other way is told (review of #138), not quietly
    built with its program's runtime."""
    template = (Path(scratch_pe.__file__).with_name("project_template") / "tools" / "configure.py").read_text()
    dll = scratch_pe.read_pe(_importing(["KERNEL32.dll", "VCRUNTIME140.dll", "api-ms-win-crt-string-l1-1-0.dll"]))
    own = scratch_pe.read_pe(_importing(["KERNEL32.dll", "USER32.dll"]))
    old = scratch_pe.read_pe(_importing(["KERNEL32.dll", "MSVCR71.dll"]))

    def settings(compiler: str, pe) -> tuple[str, list[str]]:
        said: list[str] = []
        text = scratch_pe.configure_settings(template, compiler, pe, log=said.append)
        version = re.search(r'^MSVC_VERSION = "([^"]*)"', text, re.M).group(1)
        flags = ast.literal_eval(re.search(r"^CL_FLAGS = (\[[^\]]*\])", text, re.M).group(1))
        assert (version, bool(said)) == (compiler, "/MD" in flags)  # (the log says so exactly when it builds so)
        return version, flags

    assert settings("14.16", dll)[1] == ["/nologo", "/c", "/O2", "/W3", "/EHsc", "/MD"]
    assert settings("14.16", own)[1] == ["/nologo", "/c", "/O2", "/W3", "/EHsc"]
    assert settings("7.1", old)[1] == ["/nologo", "/c", "/O2", "/W3", "/GX"]
    assert settings("10.0SP1", dll)[1] == ["/nologo", "/c", "/O2", "/W3", "/EHsc"]  # (2015 on only)
    assert settings("6.0", own) == ("6.0", ["/nologo", "/c", "/O2", "/W3", "/GX"])
    # a copy of the user's own (kits/visualcpp.py) is named by its cl.exe's version: 19.x is 2015 and newer, 15.0 is
    # 2008 (whose msvcr90 isn't yet), as the Rich header names them (rich_version)
    assert scratch_pe.builds_md(dll, "own-19.29.30137-x64")
    assert scratch_pe.builds_md(dll, "own-19.29.30137") and not scratch_pe.builds_md(dll, "own-15.0.30411")
    text = scratch_pe.configure_settings(template, "own-19.29.30137", dll, log=lambda _: None, ehsc=True)
    assert re.search(r'^CL_FLAGS = .*"/EHsc", "/MD"\]', text, re.M), text

    def module(pe, version: str, build: int) -> scratch_pe.Module:
        return scratch_pe.Module(Path("game.dll"), "bin/game.dll", "game", pe, scratch_pe.Build(scratch_pe.X86, version,
                                                                                               build), 0x10000000)

    def told(compiler: str, pe, *dlls) -> list[str]:
        said: list[str] = []
        scratch_pe.configure_settings(template, compiler, pe, log=said.append, modules=list(dlls))
        return [line for line in said if "bin/game.dll" in line]

    assert told("14.16", dll, module(dll, "14.1", 27027)) == []  # (built as the program: nothing to say)
    assert told("14.16", own, module(own, "10.0", 40219), module(dll, "10.0", 40219)) == []  # (/MD: 2015 on only)
    assert told("14.16", dll, module(own, "14.1", 27027)) == [
        "bin/game.dll takes its C runtime built in (/MT), unlike the program: its files build with /MD all the same (a "
        "project's flags are the whole game's), so its calls into the C runtime may not match (ROADMAP.md, Newer "
        "Windows games)"]
    assert "takes its C runtime from VCRUNTIME140.dll, api-ms-win-crt-string-l1-1-0.dll (/MD), unlike the program: " \
        "its files build without /MD" in told("14.16", own, module(dll, "14.1", 27027))[0]


def test_a_function_found_in_a_gap_keeps_its_last_instruction_whole():
    """A `ret 8` ends with a zero byte, which the gap's padding was stripped with: the byte belonged to no
    function, its function's object ended mid-instruction, and the piece after it was never next to it."""
    code = bytes.fromhex("c3") + bytes.fromhex("33c0c20800") + PUSH_FRAME + bytes.fromhex("5dc3")
    pe = scratch_pe.read_pe(_tiny_exe(code))
    found = scratch_pe.analyse(pe, [_row(0x401000, 0x401001), _row(0x401006, 0x40100B)])
    assert [(f.addr, f.size) for f in found] == [(0x401000, 1), (0x401001, 5), (0x401006, 5)]


def test_functions_nothing_calls_are_cut_at_the_int3s_between_them():
    """Visual C++ 2005 and later pad each function of a file to 16 bytes with int3. A run of functions inlined
    everywhere (nothing calls them, so Ghidra misses them) was one function in a 2010 build of the demo: 14
    functions found of 19, and none of the five in the gaps could match."""
    pad = lambda code: code + b"\xcc" * (-len(code) % 16)
    code = (pad(bytes.fromhex("8b442404c20800")) + pad(bytes.fromhex("8bc1c3")) + pad(bytes.fromhex("33c0c3"))
            + pad(bytes.fromhex("8b442404c3")))
    pe = scratch_pe.read_pe(_tiny_exe(code))
    found = scratch_pe.analyse(pe, [_row(0x401000, 0x401007), _row(0x401030, 0x401035)])
    assert [(f.addr, f.size) for f in found] == [(0x401000, 7), (0x401010, 3), (0x401020, 3), (0x401030, 5)]


def test_functions_before_the_first_one_ghidra_found_are_found_too():
    """Visual C++ 2017 inlined the demo's mix_score everywhere, and the linker put it first in .text: nothing calls
    it, and the gaps were only looked for after a function Ghidra found, so it was never a function."""
    pad = lambda code: code + b"\xcc" * (-len(code) % 16)
    code = pad(bytes.fromhex("8bc1c3")) + pad(bytes.fromhex("33c0c3")) + pad(bytes.fromhex("8b442404c3"))
    pe = scratch_pe.read_pe(_tiny_exe(code))
    found = scratch_pe.analyse(pe, [_row(0x401020, 0x401025)])
    assert [(f.addr, f.size) for f in found] == [(0x401000, 3), (0x401010, 3), (0x401020, 5)]
    pe = scratch_pe.read_pe(_tiny_exe(b"\xcc" * 16 + pad(bytes.fromhex("8b442404c3"))))  # padding only: nothing
    assert [f.addr for f in scratch_pe.analyse(pe, [_row(0x401010, 0x401015)])] == [0x401010]


def test_an_incrementally_linked_programs_thunk_table_is_no_function_before_the_first_one():
    """Visual C++ 6.0 links with /DEBUG incrementally: the code starts with a table of `jmp` thunks to the program's
    functions (Ghidra's thunks, left out). Looking for functions before the first one Ghidra found (2017's inlined
    mix_score) took the table for one, a source file of its own beside the ones the demo's PDB names (text_00401005,
    tests/test_pc_debug.py). A thunk Ghidra didn't mark, between two it did, is still the table's."""
    pad = lambda code: code + b"\xcc" * (-len(code) % 16)
    jmp = lambda at, to: b"\xe9" + struct.pack("<i", to - (at + 5))
    thunks = b"\xcc" * 5 + jmp(0x401005, 0x401020) + jmp(0x40100A, 0x401030) + jmp(0x40100F, 0x401020)
    code = thunks.ljust(0x20, b"\xcc") + pad(bytes.fromhex("8b442404c3")) + pad(bytes.fromhex("33c0c3"))
    pe = scratch_pe.read_pe(_tiny_exe(code))
    rows = [{**_row(0x401005, 0x40100A), "thunk": True}, {**_row(0x40100F, 0x401014), "thunk": True},
            _row(0x401020, 0x401025), _row(0x401030, 0x401033)]
    assert [(f.addr, f.size) for f in scratch_pe.analyse(pe, rows)] == [(0x401020, 5), (0x401030, 3)]


def test_only_a_leading_run_of_jmp_thunks_is_a_thunk_table():
    """Only a run of at least two `jmp` thunks from a section's start (padding between them) is a thunk table: a leaf
    before a thunk, the thunk, and a lone `jmp` at the start are functions, as before. A thunk Ghidra didn't mark
    after the last one it did is still the table's, though Ghidra lists it as a function."""
    pad = lambda code: code + b"\xcc" * (-len(code) % 16)
    jmp = lambda at, to: b"\xe9" + struct.pack("<i", to - (at + 5))
    leaf, function = pad(bytes.fromhex("8bc1c3")), pad(bytes.fromhex("8b442404c3"))
    thunk = lambda at, to: {**_row(at, at + 5), "thunk": True}
    cases = [  # (code at 0x401000, Ghidra's rows, the functions)
        (leaf + pad(jmp(0x401010, 0x401020)) + function, [thunk(0x401010, 0x401020), _row(0x401020, 0x401025)],
         [(0x401000, 3), (0x401010, 5), (0x401020, 5)]),
        (pad(jmp(0x401000, 0x401010)) + function, [thunk(0x401000, 0x401010), _row(0x401010, 0x401015)],
         [(0x401000, 5), (0x401010, 5)]),
        (pad(jmp(0x401000, 0x401020)) + pad(jmp(0x401010, 0x401030)) + function + pad(bytes.fromhex("33c0c3")),
         [thunk(0x401000, 0x401020), _row(0x401010, 0x401015), _row(0x401020, 0x401025), _row(0x401030, 0x401033)],
         [(0x401020, 5), (0x401030, 3)]),
    ]
    for code, rows, functions in cases:
        pe = scratch_pe.read_pe(_tiny_exe(code))
        assert [(f.addr, f.size) for f in scratch_pe.analyse(pe, rows)] == functions


def _incremental_program() -> tuple[bytes, list[dict]]:
    """A 32-bit program Visual C++ linked incrementally, and Ghidra's rows: its code starts with three `jmp` thunks (to
    f, to g, and into f's padding, which is no function's start), then f, g (which calls f through its thunk), h (which
    calls f itself) and i (which calls the third thunk)."""
    pad = lambda code: code + b"\xcc" * (-len(code) % 16)
    jmp = lambda at, to: b"\xe9" + struct.pack("<i", to - (at + 5))
    call = lambda at, to: b"\xe8" + struct.pack("<i", to - (at + 5))
    code = (jmp(TEXT, TEXT + 0x20) + jmp(TEXT + 5, TEXT + 0x30) + jmp(TEXT + 0xA, TEXT + 0x24)).ljust(0x20, b"\xcc")
    code += pad(bytes.fromhex("33c0c3"))
    code += pad(call(TEXT + 0x30, TEXT) + bytes.fromhex("33c0c3"))
    code += pad(call(TEXT + 0x40, TEXT + 0x20) + bytes.fromhex("33c0c3"))
    code += pad(call(TEXT + 0x50, TEXT + 0xA) + bytes.fromhex("33c0c3"))
    rows = [{**_row(TEXT + at, TEXT + at + 5), "thunk": True} for at in (0, 5, 0xA)]
    rows += [_row(TEXT + at, TEXT + at + size) for at, size in ((0x20, 3), (0x30, 8), (0x40, 8), (0x50, 8))]
    return code, rows


THUNKS = {"00401000": "00401020", "00401005": "00401030"}  # functions.json's "thunks" for it
CALLING_F = bytes.fromhex("e8") + bytes(4) + bytes.fromhex("33c0c3")  # as C compiles g and h: call f; xor eax, eax; ret


def _c_calling_f(root: Path, *units: str) -> None:
    """What src/ compiles to for the project's functions `units` (their objects beside the delinked ones): each calls
    f (`_func_00401020`)."""
    compiled = root / "build" / "game" / "src" / "auto"
    compiled.mkdir(parents=True, exist_ok=True)
    for unit in units:
        (compiled / f"{unit}.obj").write_bytes(_compiled(CALLING_F, unit.replace("text_", "_func_"),
                                                          [(1, 2, scratch_pe.REL32)], called="_func_00401020"))


def _rebuilt(root: Path) -> list[str]:
    """The project's rebuild check, which must come out the user's copy byte for byte: the functions it took from C."""
    result = scratch_pe.check_code(root, "game", log=lambda *_: None)
    assert result["identical"], result
    assert (root / "build" / "game" / "game.exe").read_bytes() == (root / "orig" / "game.exe").read_bytes()
    return json.loads((root / "build" / "game" / "rebuild.json").read_text())["c"]


def test_a_call_through_an_incrementally_linked_programs_thunk_is_named_after_the_function_it_reaches():
    """Visual C++'s /INCREMENTAL (on with /DEBUG): the program calls each function through a `jmp` to it at the start
    of its code. The call's relocation was named as data (`_D_00401000`, the thunk's address), so briefs and drafts
    showed every call as a call to data. It names the function now; one to a thunk that reaches no function of the
    project keeps the thunk's address, as it must to be the game's bytes."""
    code, rows = _incremental_program()
    pe = scratch_pe.read_pe(_tiny_exe(code))
    found = scratch_pe.analyse(pe, rows)
    assert [(f.name, f.relocs) for f in found] == [
        ("_func_00401020", []),
        ("_func_00401030", [(1, scratch_pe.REL32, "_func_00401020", 0)]),  # through f's thunk
        ("_func_00401040", [(1, scratch_pe.REL32, "_func_00401020", 0)]),  # to f itself
        ("_func_00401050", [(1, scratch_pe.REL32, "_D_0040100A", 0)])]  # a thunk into f's padding
    assert scratch_pe.thunk_calls({"": pe}, found) == THUNKS


def test_a_function_other_functions_call_through_a_thunk_is_no_piece_to_merge():
    """merge_pieces joins a piece that no other function calls. Their calls went through an incrementally linked
    program's thunks and were named as data, so it never saw them: a function they called, shaped like a piece (a
    lone epilogue after a call), was joined to the one before it. The call names the function now."""
    jmp = lambda at, to: b"\xe9" + struct.pack("<i", to - (at + 5))  # noqa: E731
    call = lambda at, to: b"\xe8" + struct.pack("<i", to - (at + 5))  # noqa: E731
    # the thunk table (to the piece-shaped function at 0x40101F, to the one that calls it at 0x401030), then OWNER's
    # shape from 0x401010, the function after it calling the first through its thunk
    owner = PUSH_FRAME + b"\xb8" + struct.pack("<I", TEXT + 0x1F) + bytes.fromhex("e8130000006a00")
    code = (jmp(TEXT, TEXT + 0x1F) + jmp(TEXT + 5, TEXT + 0x30)).ljust(0x10, b"\xcc")
    code += (owner + EH_EPILOGUE).ljust(0x20, b"\x90") + PUSH_FRAME + call(TEXT + 0x33, TEXT) + bytes.fromhex("5dc3")
    pe = scratch_pe.read_pe(_tiny_exe(code))
    rows = [_row(TEXT + 0x10, TEXT + 0x1F), _row(TEXT + 0x1F, TEXT + 0x27), _row(TEXT + 0x30, TEXT + 0x3A)]
    found = scratch_pe.analyse(pe, rows)
    assert found[2].relocs == [(4, scratch_pe.REL32, "_func_0040101F", 0)]
    assert scratch_pe.merge_pieces(pe, found, log=lambda *_: None)[1] == {}


def test_the_rebuild_sends_a_call_through_a_thunk_to_the_thunk_again_and_so_takes_c(tmp_path):
    """The rebuild fills a relocation in with the address its symbol names: C's `call _func_00401020` got the
    function's address where the game's code has its thunk's, so it never took the C of a function that calls another.
    functions.json says which thunk reaches which function ("thunks"): a call the game's code makes through it goes to
    the thunk again, from the delinked function and from C's alike. A function of the project analysed again (a cut, a
    join) names it as the others do."""
    code, rows = _incremental_program()
    root = _project(tmp_path, code, rows)
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    assert info["thunks"] == THUNKS
    assert _rebuilt(root) == []  # (the delinked functions: the game's bytes, the call through the thunk too)
    _c_calling_f(root, "text_00401030", "text_00401040")
    assert _rebuilt(root) == ["_func_00401030", "_func_00401040"]
    # g cut in two at its `xor`: the piece with the call is analysed again, and keeps naming f
    scratch_pe.cut_function(root, "game", "_func_00401030", TEXT + 0x35)
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert (units["text_00401030"][0]["size"], units["text_00401030"][0]["relocs"]) == (
        5, [[1, scratch_pe.REL32, "_func_00401020", 0]])
    _delink(root)
    assert _rebuilt(root) == ["_func_00401040"]  # (C's g is the whole function's, not the piece's)
    scratch_pe.join_functions(root, "game", "_func_00401030", "_func_00401035")
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert (units["text_00401030"][0]["size"], units["text_00401030"][0]["relocs"]) == (
        8, [[1, scratch_pe.REL32, "_func_00401020", 0]])  # g, as it was
    _delink(root)
    assert _rebuilt(root) == ["_func_00401030", "_func_00401040"]


def _aged(root: Path) -> None:
    """The project as an older decompdecomp made it: a call through a thunk named as data (the thunk's address), and
    nothing of thunks in its functions.json."""
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    info["units"]["text_00401030"][0]["relocs"] = [[1, scratch_pe.REL32, "_D_00401000", 0]]
    del info["thunks"]
    (root / "config" / "game" / "functions.json").write_text(json.dumps(info))
    _delink(root)


def test_a_project_made_before_names_calls_through_thunks_as_data_until_it_is_reimported(tmp_path):
    """A project an older decompdecomp made names a call through a thunk as data, and its functions.json says nothing
    of thunks. Its build tools, which put the program back together from that name, know none: so a function of it
    analysed again (a cut at start, a join, pieces merged) keeps that name, and it rebuilds as it did. A reimport
    analyses by today's rules: the calls are named after their functions and "thunks" is written, from which C that
    calls another function can be the game's code (a matched function keeps its own relocations, and its C is taken
    all the same)."""
    code, rows = _incremental_program()
    root = _project(tmp_path, code, rows)
    _aged(root)
    assert _rebuilt(root) == []
    _c_calling_f(root, "text_00401030", "text_00401040")
    assert _rebuilt(root) == ["_func_00401040"]  # (h calls f itself: its C was the game's code all along)
    other = _project(tmp_path / "cut", code, rows)
    _aged(other)
    scratch_pe.cut_function(other, "game", "_func_00401030", TEXT + 0x35)
    g = json.loads((other / "config" / "game" / "functions.json").read_text())["units"]["text_00401030"][0]
    assert (g["size"], g["relocs"]) == (5, [[1, scratch_pe.REL32, "_D_00401000", 0]])
    assert _rebuilt(other) == []
    # the reimport: a matched function keeps its relocations, the others get today's names, and the tools the thunks
    assert scratch_pe.reanalyse_program(root, "game", {"": rows}, keep={"_func_00401030"}) == (
        "4 functions (it had 4), 0 of them new or with another extent; its 1 matched functions kept")
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    assert info["thunks"] == THUNKS
    assert info["units"]["text_00401030"][0]["relocs"] == [[1, scratch_pe.REL32, "_D_00401000", 0]]
    _delink(root)
    assert _rebuilt(root) == ["_func_00401030", "_func_00401040"]
    assert scratch_pe.reanalyse_program(root, "game", {"": rows}) == (
        "4 functions (it had 4), 0 of them new or with another extent, 1 with other relocations; "
        "its 0 matched functions kept")
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    assert info["units"]["text_00401030"][0]["relocs"] == [[1, scratch_pe.REL32, "_func_00401020", 0]]
    _delink(root)
    assert _rebuilt(root) == ["_func_00401030", "_func_00401040"]
    assert scratch_pe.reanalyse_program(root, "game", {"": rows}) is None  # (once named: nothing changes again)


def test_a_call_through_either_of_two_thunks_that_reach_one_function_goes_to_that_thunk_again(tmp_path):
    """The analysis names a call through any thunk that reaches a function after the function, so the rebuild has to
    know them all: with two, each caller's call goes to the thunk the game's code called (knowing one alone made the
    other caller's delinked function differ from the user's copy), and both callers' C is the game's code."""
    jmp = lambda at, to: b"\xe9" + struct.pack("<i", to - (at + 5))
    call = lambda at, to: b"\xe8" + struct.pack("<i", to - (at + 5))
    pad = lambda code: code + b"\xcc" * (-len(code) % 16)
    body = bytes.fromhex("33c0c3")  # xor eax, eax; ret
    code = (jmp(TEXT, TEXT + 0x20) + jmp(TEXT + 5, TEXT + 0x20)).ljust(0x20, b"\xcc")
    code += pad(body) + pad(call(TEXT + 0x30, TEXT) + body) + pad(call(TEXT + 0x40, TEXT + 5) + body)
    rows = [{**_row(TEXT + at, TEXT + at + 5), "thunk": True} for at in (0, 5)]
    rows += [_row(TEXT + at, TEXT + at + n) for at, n in ((0x20, 3), (0x30, 8), (0x40, 8))]
    root = _project(tmp_path, code, rows)
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    assert info["thunks"] == {"00401000": "00401020", "00401005": "00401020"}
    assert _rebuilt(root) == []
    _c_calling_f(root, "text_00401030", "text_00401040")
    assert _rebuilt(root) == ["_func_00401030", "_func_00401040"]


def test_a_call_through_a_thunk_to_an_import_thunk_is_named_after_the_import_and_goes_through_the_table_again(
        tmp_path, monkeypatch):
    """An incrementally linked program calls its imports through its table too: the thunk jumps to the import thunk
    (jmp [__imp__Sleep]), a function of the project named after its import. A call through the table is named after
    that one, as a call straight to the import thunk is, and the rebuild sends it to the table's thunk again: with
    the import thunk's own address there, the function wasn't the user's copy."""
    slot = 0x401F00  # Sleep's slot in the import address table
    jmp = lambda at, to: b"\xe9" + struct.pack("<i", to - (at + 5))
    call = lambda at, to: b"\xe8" + struct.pack("<i", to - (at + 5))
    pad = lambda code: code + b"\xcc" * (-len(code) % 16)
    # the table (to f, to Sleep's import thunk), g (Sleep through the table), f, h (Sleep's thunk itself), i (f through
    # the table), the import thunk
    code = (jmp(TEXT, TEXT + 0x20) + jmp(TEXT + 5, TEXT + 0x50)).ljust(0x10, b"\xcc")
    code += pad(call(TEXT + 0x10, TEXT + 5) + b"\xc3") + pad(bytes.fromhex("33c0c3"))
    code += pad(call(TEXT + 0x30, TEXT + 0x50) + b"\xc3") + pad(call(TEXT + 0x40, TEXT) + bytes.fromhex("33c0c3"))
    code += bytes.fromhex("ff25") + struct.pack("<I", slot)
    rows = [{**_row(TEXT + at, TEXT + at + 5), "thunk": True} for at in (0, 5)]
    rows += [_row(TEXT + at, TEXT + at + size) for at, size in ((0x10, 6), (0x20, 3), (0x30, 6), (0x40, 8))]
    rows += [{**_row(TEXT + 0x50, TEXT + 0x56), "name": "Sleep", "thunk": True, "convention": "__stdcall", "purge": 4}]
    monkeypatch.setattr(scratch_pe, "_imports", lambda pe: {slot: "Sleep"})
    pe = scratch_pe.read_pe(_tiny_exe(code))
    found = scratch_pe.analyse(pe, rows)
    assert [(f.name, f.relocs) for f in found] == [
        ("_func_00401010", [(1, scratch_pe.REL32, "_Sleep@4", 0)]),  # Sleep, through the table
        ("_func_00401020", []),
        ("_func_00401030", [(1, scratch_pe.REL32, "_Sleep@4", 0)]),  # the import thunk itself
        ("_func_00401040", [(1, scratch_pe.REL32, "_func_00401020", 0)]),  # f, through the table
        ("_Sleep@4", [(2, scratch_pe.DIR32, "__imp__Sleep", 0)])]
    assert scratch_pe.thunk_calls({"": pe}, found) == {"00401000": "00401020", "00401005": "00401050"}
    root = _project(tmp_path, code, rows)
    rebuild = _template_tool("rebuild")  # (the tiny program has no import table: the rebuild reads the slot too)
    monkeypatch.setattr(rebuild.Program, "_imports", lambda self, exe, at, base: {"__imp__Sleep": slot})
    monkeypatch.setattr(scratch_pe, "_template_tool", lambda name: rebuild)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


def test_the_padding_the_linker_aligns_every_function_with_doesnt_end_a_source_file():
    """Visual C++ 2005 on aligns each function to 16 bytes with int3: a 2005 game got a source file for almost every
    function (19,028 for 20,863). More than that padding still ends a file, and so does int3 where the compiler pads
    its functions itself (6.0, with nops) and the linker's int3 is rare: an object's end."""
    def files(blocks: list[bytes]) -> list[list[int]]:
        pe = scratch_pe.read_pe(_tiny_exe(b"".join(blocks)))
        starts = [TEXT + sum(map(len, blocks[:k])) for k in range(len(blocks)) if blocks[k][:1] != b"\xcc"]
        found = scratch_pe.analyse(pe, [_row(a, a + len(FRAME_RET)) for a in starts])
        return [[f.addr - TEXT for f in fns] for fns in scratch_pe.units(found, pe).values()]
    aligned, padded = FRAME_RET.ljust(16, b"\xcc"), FRAME_RET.ljust(16, b"\x90")
    assert files([aligned] * 6) == [[0, 0x10, 0x20, 0x30, 0x40, 0x50]]
    assert files([aligned] * 3 + [b"\xcc" * 16] + [aligned] * 3) == [[0, 0x10, 0x20], [0x40, 0x50, 0x60]]
    assert files([padded] * 3 + [aligned] + [padded] * 2) == [[0, 0x10, 0x20, 0x30], [0x40, 0x50]]
    assert files([aligned] * 300) == [list(range(0, 0x1000, 0x10)), list(range(0x1000, 0x12C0, 0x10))]  # (4 KiB)


def _project(tmp_path: Path, program: bytes, rows: list[dict], unit_bytes: int = 0x1000,
             exe: bytes | None = None, module: str = "") -> Path:
    """A PC project's config and delinked objects for a hand-made program (`exe`: the program whole; else what
    _tiny_exe makes of `program`), as create writes them (no compiler). `module`: the program is a DLL the project was
    started from, its source files in this folder."""
    root = tmp_path / "proj"
    (root / "orig").mkdir(parents=True)
    exe = exe or _tiny_exe(program)
    file = f"orig/game.{'dll' if module else 'exe'}"
    (root / file).write_bytes(exe)
    pe = scratch_pe.read_pe(exe)
    groups = {}
    found = scratch_pe.analyse(pe, rows)
    for f in found:  # (one source file per function, to move pieces between them)
        groups[f"{module and module + '/'}text_{f.addr:08X}"] = [scratch_pe._entry(pe, f)]
    thunks = scratch_pe.thunk_calls({module: pe}, found)
    info = {"exe": file, "sha1": hashlib.sha1(exe).hexdigest(), "image_base": pe.image_base,
            **({"module": module} if module else {}), "units": groups, **({"thunks": thunks} if thunks else {})}
    (root / "config" / "game").mkdir(parents=True)
    (root / "config" / "game" / "functions.json").write_text(json.dumps(info))
    (root / "src" / "auto" / module).mkdir(parents=True)
    for unit in groups:
        (root / "src" / "auto" / f"{unit}.cpp").write_text('#include "common.h"\n')
    _delink(root)
    return root


def _delink(root: Path) -> None:
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    exe = (root / info["exe"]).read_bytes()
    out = root / "build" / "game" / "target"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    delink = _template_tool("delink")
    for unit, functions in info["units"].items():
        (out / f"{unit}.obj").parent.mkdir(exist_ok=True)
        (out / f"{unit}.obj").write_bytes(delink.coff(functions, exe))


def test_a_project_made_before_gets_its_pieces_joined_and_still_rebuilds(tmp_path):
    root = _project(tmp_path, PROGRAM, ROWS)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]
    # the piece is the first function of its source file: it moves to the file before only when that file keeps
    # other code, and holds no C for it
    assert scratch_pe.merge_project_pieces(root, "game", log=lambda *_: None) == {}
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    info["units"]["text_0040100F"].append(info["units"].pop("text_00401020")[0])
    (root / "config" / "game" / "functions.json").write_text(json.dumps(info))
    piece_file = root / "src" / "auto" / "text_0040100F.cpp"
    piece_file.write_text("void Obj::func_0040100F(void) {\n}\n")
    assert scratch_pe.merge_project_pieces(root, "game", log=lambda *_: None) == {}
    piece_file.write_text('#include "common.h"\n')
    joined = scratch_pe.merge_project_pieces(root, "game", log=lambda *_: None)
    assert joined == {"_func_00401000": ["_func_0040100F"]}
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert [[f["name"] for f in fns] for fns in units.values()] == [["_func_00401000"], ["_func_00401020"]]
    assert units["text_00401000"][0]["size"] == 0x20
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None) == {
        "identical": True, "detail": "identical: the whole program (549 bytes); its 2 functions (37 bytes of code), "
                                     "0 of them from C", "what": "The game's program, rebuilt from the project,"}
    assert (root / "build" / "game" / "game.exe").read_bytes() == (root / "orig" / "game.exe").read_bytes()


def test_the_rebuild_check_finds_a_function_delinked_wrong(tmp_path):
    root = _project(tmp_path, PROGRAM, ROWS)
    exe, target = (root / "orig" / "game.exe").read_bytes(), root / "build" / "game" / "target" / "text_00401000.obj"
    owner = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]["text_00401000"][0]
    coff = _template_tool("delink").coff
    target.write_bytes(coff([{**owner, "relocs": [[9, scratch_pe.REL32, "_func_0040100F", 0]]}], exe))  # wrong call
    result = scratch_pe.check_code(root, "game", log=lambda *_: None)
    assert result == {"identical": False,
                      "detail": "1 functions rebuilt from the delinked objects differ from your copy: _func_00401000"}
    target.write_bytes(coff([{**owner, "size": owner["size"] + 1}], exe))  # cut one byte too long
    result = scratch_pe.check_code(root, "game", log=lambda *_: None)
    assert not result["identical"] and "_func_0040100F (overlaps _func_00401000)" in result["detail"]


def _compiled(code: bytes, name: str, relocs: list[tuple[int, int, int]], data: bytes = b"", called: str = "",
              machine: int = 0x14C) -> bytes:
    """An object as Visual C++ compiles one: .text holding the function `name` (symbol 0), .data holding `data` (a
    string, $SG1: symbol 1), and the code's relocations as (offset, symbol, type); with `called`, a function the code
    calls (symbol 2, outside the object)."""
    text_at = 20 + 40 * 2
    rel_at = text_at + len(code)
    data_at = rel_at + 10 * len(relocs)
    table_at = data_at + len(data)
    strings = bytearray(4)
    table = b""
    symbols = [(name, 0, 1, 0x20, 2), ("$SG1", 0, 2, 0, 3)]
    if called:
        symbols.append((called, 0, 0, 0x20, 2))
    for sym, value, section, typ, cls in symbols:
        raw = sym.encode()
        field = raw.ljust(8, b"\0") if len(raw) <= 8 else struct.pack("<II", 0, len(strings))
        strings += b"" if len(raw) <= 8 else raw + b"\0"
        table += struct.pack("<8sIhHBB", field, value, section, typ, cls, 0)
    struct.pack_into("<I", strings, 0, len(strings))
    return (struct.pack("<HHIIIHH", machine, 2, 0, table_at, len(symbols), 0, 0)
            + struct.pack("<8sIIIIIIHHI", b".text", 0, 0, len(code), text_at, rel_at, 0, len(relocs), 0, 0x60500020)
            + struct.pack("<8sIIIIIIHHI", b".data", 0, 0, len(data), data_at, 0, 0, 0, 0, 0xC0300040)
            + code + b"".join(struct.pack("<IIH", *r) for r in relocs) + data + table + bytes(strings))


def test_the_project_rebuilds_the_program_with_each_function_from_its_c_where_that_is_the_games_code(tmp_path):
    """The rebuildable export on PC: tools/rebuild.py puts the whole program back together, each function from what
    src/ compiles to where that is the game's code once its relocations are filled in (its own string where the game
    has the same bytes), else from the function delinked from the user's copy; a best attempt that doesn't match, or
    calls another function, stays the game's bytes, and the program is the user's copy either way."""
    root = _project(tmp_path, PROGRAM, ROWS)
    exe, compiled = (root / "orig" / "game.exe").read_bytes(), root / "build" / "game" / "src" / "auto"
    compiled.mkdir(parents=True)
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    coff = _template_tool("delink").coff
    for unit, fns in info["units"].items():  # (C that compiles to each function: its own object, as delinked)
        (compiled / f"{unit}.obj").write_bytes(coff(fns, exe))

    def built() -> list[str]:
        result = scratch_pe.check_code(root, "game", log=lambda *_: None)
        assert result["identical"], result
        assert (root / "build" / "game" / "game.exe").read_bytes() == exe
        return json.loads((root / "build" / "game" / "rebuild.json").read_text())["c"]
    assert built() == ["_func_00401000", "_func_0040100F", "_func_00401020"]
    owner = info["units"]["text_00401000"][0]
    (compiled / "text_00401000.obj").write_bytes(coff([{**owner, "relocs": [[9, scratch_pe.REL32, "_func_0040100F", 0]]}],
                                                      exe))  # calls another function
    assert built() == ["_func_0040100F", "_func_00401020"]
    wrong = bytearray(exe)
    wrong[scratch_pe.read_pe(exe).offset(0x401020) + 1] ^= 1  # another instruction
    (compiled / "text_00401020.obj").write_bytes(coff(info["units"]["text_00401020"], bytes(wrong)))
    assert built() == ["_func_0040100F"]
    # a string of its own: used where the game's code reads it from, when the game has the same bytes there
    load = bytes.fromhex("b810104000c3")  # mov eax, 0x401010; ret
    program = load.ljust(0x10, b"\x90") + b"hi\0"
    root = _project(tmp_path / "string", program, [_row(0x401000, 0x401006)])
    exe, compiled = (root / "orig" / "game.exe").read_bytes(), root / "build" / "game" / "src" / "auto"
    compiled.mkdir(parents=True)
    code = bytes.fromhex("b800000000c3")
    (compiled / "text_00401000.obj").write_bytes(_compiled(code, "_func_00401000", [(1, 1, scratch_pe.DIR32)], b"hi\0"))
    assert built() == ["_func_00401000"]
    (compiled / "text_00401000.obj").write_bytes(_compiled(code, "_func_00401000", [(1, 1, scratch_pe.DIR32)], b"ho\0"))
    assert built() == []


def test_agents_join_two_functions_by_their_names(tmp_path):
    root = _project(tmp_path, PROGRAM, ROWS)
    with pytest.raises(ForkError, match="is matched"):
        scratch_pe.join_functions(root, "game", "_func_00401000", "_func_0040100F", keep={"_func_0040100F"})
    with pytest.raises(ForkError, match="would be left with no code"):  # (each was given a file of its own)
        scratch_pe.join_functions(root, "game", "_func_00401000", "_func_0040100F")
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    info["units"]["text_00401000"] += info["units"].pop("text_0040100F")
    (root / "config" / "game" / "functions.json").write_text(json.dumps(info))
    said = scratch_pe.join_functions(root, "game", "_func_0040100F", "_func_00401000")
    assert said == "_func_0040100F joined to _func_00401000"
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]
    with pytest.raises(ForkError, match="isn't one of the game's functions"):
        scratch_pe.join_functions(root, "game", "_func_0040100F", "_func_00401020")


def _one_file(root: Path) -> None:
    """The hand-made project's functions all in one source file, text_00401000."""
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    info["units"] = {"text_00401000": [fn for fns in info["units"].values() for fn in fns]}
    (root / "config" / "game" / "functions.json").write_text(json.dumps(info))
    for path in (root / "src" / "auto").glob("*.cpp"):
        if path.stem != "text_00401000":
            path.unlink()


def test_a_source_file_is_divided_at_a_function_and_keeps_its_compiler(tmp_path):
    """split_file on PC: the file's unit in functions.json ends where the function starts, and a new one, right after
    it, holds the rest, built with the file's compiler and its flags (/Oy-: the new file lost it, and its open
    functions that keep a frame couldn't match); the code still rebuilds byte for byte."""
    root = _project(tmp_path, PROGRAM, ROWS)
    _one_file(root)
    source, new = "src/auto/text_00401000.cpp", "src/auto/text_00401020.cpp"
    compilers = scratch_pe.compilers_file(root, "game")
    compilers.write_text(json.dumps({source: "7.1"}))
    flags = scratch_pe.flags_file(root, "game")
    flags.write_text(json.dumps({source: ["/Oy-"]}))
    for at, name, why in (("_func_00401000", new, "after its first"), ("_func_0040FFFF", new, "after its first"),
                          ("_func_00401020", "src/game/b.cpp", "src/auto/<name>.cpp"),
                          ("_func_00401020", source, "exists already")):
        with pytest.raises(ForkError, match=re.escape(why)):
            scratch_pe.split_unit(root, "game", source, at, name)
    with pytest.raises(ForkError, match="isn't one of the project's source files"):
        scratch_pe.split_unit(root, "game", "src/auto/nope.cpp", "_func_00401020", new)
    config = root / "config" / "game" / "functions.json"
    before = config.read_text()
    saved = scratch_pe.split_unit(root, "game", source, "_func_00401020", new)
    # (_split_source puts each of them back when the split fails or a match would stop holding)
    assert saved == {config: before, compilers: json.dumps({source: "7.1"}), flags: json.dumps({source: ["/Oy-"]})}
    units = json.loads(config.read_text())["units"]
    assert {u: [fn["name"] for fn in fns] for u, fns in units.items()} == {
        "text_00401000": ["_func_00401000", "_func_0040100F"], "text_00401020": ["_func_00401020"]}
    assert scratch_pe.file_compilers(root, "game") == {source: "7.1", new: "7.1"}
    assert scratch_pe.file_flags(root, "game") == {source: ["/Oy-"], new: ["/Oy-"]}
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


def test_a_source_file_with_no_flags_of_its_own_is_divided_with_none(tmp_path):
    """split_file on PC: a file built with the project's flags alone gives the new file none of its own either, and
    leaves file_flags.json alone (another file's flags stay as they were; a project without the file gets none)."""
    root = _project(tmp_path, PROGRAM, ROWS)
    _one_file(root)
    source, new = "src/auto/text_00401000.cpp", "src/auto/text_00401020.cpp"
    flags = scratch_pe.flags_file(root, "game")
    saved = scratch_pe.split_unit(root, "game", source, "_func_00401020", new)
    assert not flags.exists() and flags not in saved
    config = root / "config" / "game" / "functions.json"
    config.write_text(saved[config])  # (the split undone, as _split_source does)
    other = {"src/auto/text_00405000.cpp": ["/Oy-"]}
    flags.write_text(json.dumps(other))
    saved = scratch_pe.split_unit(root, "game", source, "_func_00401020", new)
    assert flags not in saved and scratch_pe.file_flags(root, "game") == other


# three functions of 0x30 bytes (enough to say whether they keep a frame: scratch.FRAME_MIN_BYTES), each keeping an
# ebp frame or not: push ebp; mov ebp, esp ... pop ebp; ret, or mov eax, [esp+4] ... ret
WITH_FRAME = PUSH_FRAME + b"\x90" * 0x2B + bytes.fromhex("5dc3")
NO_FRAME = bytes.fromhex("8b442404") + b"\x90" * 0x2B + b"\xc3"
THREE = [_row(0x401000, 0x401030), _row(0x401030, 0x401060), _row(0x401060, 0x401090)]


def _split_flags(tmp_path: Path, program: bytes, flags: dict, keep: set[str] = frozenset()) -> dict:
    """A one-file project of `program` (THREE's functions) with `flags` in file_flags.json, split at its second
    function: file_flags.json after."""
    root = _project(tmp_path, program, THREE)
    _one_file(root)
    scratch_pe.flags_file(root, "game").write_text(json.dumps(flags))
    scratch_pe.split_unit(root, "game", "src/auto/text_00401000.cpp", "_func_00401030", "src/auto/b.cpp", keep)
    return scratch_pe.file_flags(root, "game")


def test_a_file_split_off_gets_oy_as_its_own_functions_keep_a_frame(tmp_path):
    """Review of the split fix: /Oy- was given to a whole source file because enough of its functions keep a frame,
    and a tail split off it can keep none (another original file's functions); copied to it, /Oy- made them unable to
    match. The new file gets /Oy- as the functions moved say, its other flags as they were; a file without /Oy- whose
    tail keeps frames gives it to the new file; where nothing says, or a matched function moved, the source's flags."""
    source = "src/auto/text_00401000.cpp"
    frameless_tail = WITH_FRAME + NO_FRAME + NO_FRAME
    assert _split_flags(tmp_path / "a", frameless_tail, {source: ["/Oy-", "/O1"]}) == {
        source: ["/Oy-", "/O1"], "src/auto/b.cpp": ["/O1"]}
    assert _split_flags(tmp_path / "b", frameless_tail, {source: ["/Oy-"]}) == {source: ["/Oy-"]}  # (no line)
    # a matched function among them matches with the source's flags: they stay (the split checks it still matches)
    assert _split_flags(tmp_path / "c", frameless_tail, {source: ["/Oy-"]}, keep={"_func_00401060"}) == {
        source: ["/Oy-"], "src/auto/b.cpp": ["/Oy-"]}
    # a file built without /Oy- (it has matched code, set_frame_flags' `keep`) whose tail keeps frames
    assert _split_flags(tmp_path / "d", NO_FRAME + WITH_FRAME + WITH_FRAME, {}) == {"src/auto/b.cpp": ["/Oy-"]}
    # functions too small to say: the source's
    small = WITH_FRAME + (bytes.fromhex("8b442404c3") + b"\xcc" * 0x2B) * 2
    root = _project(tmp_path / "e", small, [THREE[0], _row(0x401030, 0x401035), _row(0x401060, 0x401065)])
    _one_file(root)
    scratch_pe.flags_file(root, "game").write_text(json.dumps({source: ["/Oy-"]}))
    scratch_pe.split_unit(root, "game", source, "_func_00401030", "src/auto/b.cpp")
    assert scratch_pe.file_flags(root, "game")["src/auto/b.cpp"] == ["/Oy-"]
    # the user's copy of the program not in the project: the source's
    root = _project(tmp_path / "f", frameless_tail, THREE)
    _one_file(root)
    (root / "orig" / "game.exe").unlink()
    scratch_pe.flags_file(root, "game").write_text(json.dumps({source: ["/Oy-"]}))
    scratch_pe.split_unit(root, "game", source, "_func_00401030", "src/auto/b.cpp")
    assert scratch_pe.file_flags(root, "game")["src/auto/b.cpp"] == ["/Oy-"]


def test_each_pc_source_file_can_have_its_own_visual_cpp(tmp_path):
    """file_compiler, set_file_compiler, file_ranges and set_own_compiler on a PC project: what try_compiler and the
    Settings panel's compiler per file stand on. A project whose configure.py reads no map has none."""
    root = _project(tmp_path, PROGRAM, ROWS)
    pc = consoles.get("pc")
    manifest = {"created": "from scratch", "platform": "pc", "version": "game", "compiler": "MSVC/6.0"}
    (root / ".decomp.wtf.json").write_text(json.dumps(manifest))
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    fp = ForkProject(root)
    first = "src/auto/text_00401000.cpp"
    assert pc.file_compiler(fp, first) is None  # (made before: no map)
    scratch_pe.compilers_file(root, "game").write_text("{}\n")
    assert pc.file_compiler(fp, first) == pc.file_compiler(fp, "") == "MSVC/6.0"
    assert pc.set_file_compiler(fp, first, "MSVC/7.1") == "config/game/file_compilers.json"
    assert pc.file_compiler(fp, first) == "MSVC/7.1" and pc.file_compiler(fp, "src/auto/text_0040100F.cpp") == "MSVC/6.0"
    assert pc.file_ranges(fp)[first] == [(0x401000, 0x40100F)]
    sources = sorted(pc.file_ranges(fp))
    changed = pc.set_own_compiler(fp, "MSVC/7.1", sources)
    assert changed == ["config/game/file_compilers.json", "tools/configure.py", ".decomp.wtf.json"]
    assert pc.file_compiler(fp, "") == "MSVC/7.1" and 'MSVC_VERSION = "7.1"' in (root / "tools/configure.py").read_text()
    assert scratch_pe.file_compilers(root, "game") == {s: "6.0" for s in sources if s != first}
    pc.set_file_compiler(fp, first, "MSVC/7.1")  # the project's own: no line
    assert first not in scratch_pe.file_compilers(root, "game")


# twelve steps of 0x10 bytes, each a function of 9 padded with nops. A project whose game's debug information named
# its files has them as APART_FILES says: game.cpp's at 0x401000 and 0x401040, lib.cpp's at 0x401010, 0x401030 and
# 0x401060 between and after them (the linker placed them there), and a file of the five neighbours from 0x401070;
# the code at 0x401020 and 0x401050 is in no file yet (the first analysis found no function there)
STEP = FRAME_RET.ljust(0x10, b"\x90")
APART = STEP * 12
APART_ROWS = [_row(TEXT + 0x10 * k, TEXT + 9 + 0x10 * k) for k in range(12)]
APART_FILES = {"game": (0x401000, 0x401040), "lib": (0x401010, 0x401030, 0x401060),
               "text_00401070": (0x401070, 0x401080, 0x401090, 0x4010A0, 0x4010B0)}


def _replace_json(path: Path, data) -> None:
    """Write a JSON file whole in one step: the app's indexer (a thread _registered starts) may be reading it."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


def _apart(root: Path) -> Path:
    """A PC project of APART (_project) with APART_FILES for its source files, and its objects delinked for them."""
    path = root / "config" / "game" / "functions.json"
    info = json.loads(path.read_text())
    one = {fns[0]["addr"]: fns[0] for fns in info["units"].values()}
    info["units"] = {unit: [one[addr] for addr in addrs] for unit, addrs in APART_FILES.items()}
    _replace_json(path, info)
    for unit in APART_FILES:
        (root / "src" / "auto" / f"{unit}.cpp").write_text('#include "common.h"\n')
    _delink(root)
    return root


def test_a_source_files_code_in_several_places_is_several_spans(tmp_path, monkeypatch):
    """Where the game's debug information names a source file's functions wherever the linker placed them, other
    files' between, the file's code is a span per stretch of it, not one from its first function to its last: the
    compiler set for an address range, _file_of and the compiler map go by where each file's code is (game.cpp's one
    span took lib.cpp's in, and its compiler with it). A file of neighbouring functions the linker pads stays one
    span; without the program to read the padding in, each is one."""
    from decompnet.app.forkengine import ForkEngine

    net, root = _registered(tmp_path, monkeypatch, APART, APART_ROWS)
    _apart(root)
    scratch_pe.compilers_file(root, "game").write_text("{}")
    pc = consoles.get("pc")
    fp = net.forks.get("p")[1]
    game, lib, whole = ("src/auto/game.cpp", "src/auto/lib.cpp", "src/auto/text_00401070.cpp")
    code = lambda *addrs: [(a, a + 0x10) for a in addrs]  # noqa: E731  (analyse takes each function's nops in)
    apart = {game: code(0x401000, 0x401040), lib: code(0x401010, 0x401030, 0x401060), whole: [(0x401070, 0x4010B9)]}
    assert pc.file_ranges(fp) == apart
    switched = []
    monkeypatch.setattr(ForkEngine, "set_file_compiler_by_hand",
                        lambda self, slug, source, compiler: switched.append(source))
    assert net.forks.set_compiler_ranges("p", [[0x401030, 0x401040]], "MSVC/7.1") == "1 source file built with Visual C++ .NET 2003 (7.1)."
    assert switched == [lib]
    assert net.filecompilers._file_of("p", 0x401030) == lib and net.filecompilers._file_of("p", 0x401020) is None
    assert sorted(net.filecompilers.build("p").of) == [0x401000, 0x401010, 0x401030, 0x401040, 0x401060, 0x401070]
    assert "3 source files, 0 of them with another compiler." in net.compiler_map_text("p")
    # the last file's functions as the linker pads them: 9 bytes each, 7 of nops before the next (APART's bytes)
    path = root / "config" / "game" / "functions.json"
    info = json.loads(path.read_text())
    for fn in info["units"]["text_00401070"]:
        fn["size"] = len(FRAME_RET)
    _replace_json(path, info)
    padded = [(0x401070 + 0x10 * k, 0x401070 + 0x10 * k + len(FRAME_RET)) for k in range(5)]
    assert pc.file_ranges(fp)[whole] == [(0x401070, 0x4010B9)]  # one file: the nops between are its linker's padding
    (root / "orig" / "game.exe").unlink()
    assert pc.file_ranges(fp) == {**apart, whole: padded}  # no copy to read them in: every gap ends a span


def test_a_small_function_of_another_file_between_two_functions_ends_a_span():
    """Six bytes of another file's code between two of game.cpp's functions, before an aligned start: by its size
    the gap could be the linker's padding (under 16 bytes, up to an aligned start), and units() reads what's in it."""
    F = scratch_pe.Function
    code = FRAME_RET + bytes.fromhex("ff2500000000") + b"\x90" + STEP * 4
    files = {"game": [F(0x401000, len(FRAME_RET), "_a"), F(0x401010, len(FRAME_RET), "_b")], "crt": [F(0x401009, 6, "_c")],
             "text_00401020": [F(0x401020 + 0x10 * k, len(FRAME_RET), f"_{k}") for k in range(4)]}
    spans = scratch_pe.unit_spans(files, {"": scratch_pe.read_pe(_tiny_exe(code))})
    assert spans == {"game": [(0x401000, 0x401009), (0x401010, 0x401019)], "crt": [(0x401009, 0x40100F)],
                     "text_00401020": [(0x401020, 0x401059)]}


# five functions in a row (STEP: one function and its padding each); Ghidra's rows for them, and what its Function
# ID matched (DecompWtfFunctions.java): two overloads of one method, an operator, a conflict, and a third overload
LIBRARY = STEP * 4 + FRAME_RET
LIBRARY_ROWS = [_row(0x401000 + 0x10 * k, 0x401000 + 0x10 * k + len(FRAME_RET)) for k in range(5)]
MATCHES = {0x401000: ("single", "?Get@CFoo@@QAEHXZ", "Visual Studio 2003 Release"),
           0x401010: ("same", "?Get@CFoo@@QAEHH@Z", "Visual Studio 2003 Debug, Visual Studio 2003 Release"),
           0x401020: ("single", "??4CFoo@@QAEAAV0@ABV0@@Z", ""),
           0x401030: ("different", "", "Visual Studio 2017 Release"),
           0x401040: ("single", "?Get@CFoo@@QAEHM@Z", "Visual Studio 2003 Release")}


def _matched(rows: list[dict]) -> list[dict]:
    """Ghidra's rows with what Function ID said about each of MATCHES."""
    return [{**r, **({"library_match": MATCHES[r["entry"]][0], "library": MATCHES[r["entry"]][1],
                      "library_from": MATCHES[r["entry"]][2]} if r["entry"] in MATCHES else {})} for r in rows]


def test_function_ids_matches_are_named_and_set_aside_as_library_code(tmp_path):
    """Ghidra's Function ID names the C runtime, MFC and ATL linked into a game, and decompdecomp dropped the names
    (an ANALYSIS name isn't the game's): each single match is named now where nothing named it before, and every
    match is set aside in set_aside.json with the library function in its reason. An operator (no real name pairs
    with it), a "same" match (one method name, of any class: the class is a guess) and a conflict (several names: a
    guess) are set aside without a name. Writing it again keeps the user's own entries and drops Function ID's old
    ones."""
    root = _project(tmp_path, LIBRARY, LIBRARY_ROWS)
    conf = root / "config" / "game"
    info = json.loads((conf / "functions.json").read_text())
    _replace_json(conf / "functions.json", {**info, "names": {"func_00401000": "UpdateTown"}})  # (its .map's)
    (conf / "set_aside.json").write_text(json.dumps({"ranges": [{"from": "0x401050", "to": "0x401060"}], "functions": {
        "0x00401050": "middleware the user named", "0x00401060": f"library code: gone, {scratch_pe.FUNCTION_ID_WHY}"}}))
    assert scratch_pe.name_library_functions(root, "game", _matched(LIBRARY_ROWS)) == (1, 5)
    assert json.loads((conf / "functions.json").read_text())["names"] == {
        "func_00401000": "UpdateTown", "func_00401040": "CFoo::Get"}
    why = scratch_pe.FUNCTION_ID_WHY
    assert json.loads((conf / "set_aside.json").read_text()) == {
        "ranges": [{"from": "0x401050", "to": "0x401060"}], "functions": {
            "0x00401000": f"library code: CFoo::Get (Visual Studio 2003 Release), {why}",
            "0x00401010": f"library code: one of several library functions named Get (Visual Studio 2003 Debug, "
                          f"Visual Studio 2003 Release), {why}",
            "0x00401020": f"library code: ??4CFoo@@QAEAAV0@ABV0@@Z, {why}",
            "0x00401030": f"library code: one of several library functions of the same code (Visual Studio 2017 "
                          f"Release), {why}",
            "0x00401040": f"library code: CFoo::Get (Visual Studio 2003 Release), {why}",
            "0x00401050": "middleware the user named"}}
    # again (a reimport): nothing new to name, the same set aside; with no match left, only the user's stay
    assert scratch_pe.name_library_functions(root, "game", _matched(LIBRARY_ROWS)) == (0, 5)
    assert scratch_pe.name_library_functions(root, "game", LIBRARY_ROWS) == (0, 0)
    assert json.loads((conf / "set_aside.json").read_text())["functions"] == {"0x00401050": "middleware the user named"}
    # a 64-bit program's C names aren't decorated (x64 has one calling convention); C++ names and templates are
    assert scratch_pe.library_name("_fpmath", x64=True) == "_fpmath"
    assert scratch_pe.library_name("__fpmath", x64=False) == "_fpmath"
    assert scratch_pe.library_name("_lstrlenA@4", x64=False) == "lstrlenA"
    assert scratch_pe.library_name("??$_Pop_heap@PAH@std@@YAXPAH0@Z", x64=False) is None
    assert scratch_pe.library_name("?push_back@?$vector@H@std@@QAEXABH@Z", x64=False) is None


def test_function_ids_entries_yield_to_the_users_for_an_address_however_its_written(tmp_path):
    """The user's entry for an address (0x401000, written without its zeros) is the only one there: Function ID's
    0x00401000 beside it made two entries for one function, and which one set it aside was the order of the keys.
    Ghidra's "6 - too many to list" names no library, so the reason names none either."""
    root = _project(tmp_path, LIBRARY, LIBRARY_ROWS)
    conf = root / "config" / "game"
    (conf / "set_aside.json").write_text(json.dumps({"functions": {"0x401000": "middleware the user named"}}))
    rows = [{**r, "library_match": "single", "library": "_strlen", "library_from": "6 - too many to list"}
            if r["entry"] == 0x401020 else r for r in _matched(LIBRARY_ROWS)]
    assert scratch_pe.name_library_functions(root, "game", rows) == (3, 4)
    listed = json.loads((conf / "set_aside.json").read_text())["functions"]
    assert listed["0x401000"] == "middleware the user named" and "0x00401000" not in listed
    assert listed["0x00401020"] == f"library code: strlen, {scratch_pe.FUNCTION_ID_WHY}"


def test_a_function_no_c_of_its_own_makes_keeps_its_reason_over_function_ids(tmp_path):
    """A match on an exception-handling stub or an import thunk (`generated`) stays as it is: set aside already, for
    what it is."""
    root = _project(tmp_path, LIBRARY, LIBRARY_ROWS)
    path = root / "config" / "game" / "functions.json"
    info = json.loads(path.read_text())
    info["units"]["text_00401000"][0]["generated"] = "an import thunk"
    _replace_json(path, info)
    assert scratch_pe.name_library_functions(root, "game", _matched(LIBRARY_ROWS)) == (1, 4)
    assert "0x00401000" not in json.loads((root / "config" / "game" / "set_aside.json").read_text())["functions"]


def test_library_code_marked_generated_after_the_import_keeps_only_its_own_reason(tmp_path):
    """#394's review: an Xbox import named and listed Function ID's matches (name_library_functions) before it set
    aside the XDK's library sections (`generated`), so they were in set_aside.json too until a reimport. Those
    entries go; the others, and the user's own on a generated function, stay."""
    root = _project(tmp_path, LIBRARY, LIBRARY_ROWS)
    conf = root / "config" / "game"
    assert scratch_pe.name_library_functions(root, "game", _matched(LIBRARY_ROWS)) == (2, 5)
    listed = json.loads((conf / "set_aside.json").read_text())
    listed["functions"]["0x00401020"] = "the user's own reason"
    (conf / "set_aside.json").write_text(json.dumps(listed))
    info = json.loads((conf / "functions.json").read_text())
    for fn in (fn for fns in info["units"].values() for fn in fns):
        if fn["addr"] in (0x401000, 0x401010, 0x401020):
            fn["generated"] = "the XDK's library code (its DSOUND section): Microsoft's, not the game's"
    _replace_json(conf / "functions.json", info)
    assert scratch_pe.unlist_generated(root, "game") == 2
    after = json.loads((conf / "set_aside.json").read_text())["functions"]
    assert sorted(after) == ["0x00401020", "0x00401030", "0x00401040"]
    assert after["0x00401020"] == "the user's own reason"
    assert scratch_pe.unlist_generated(root, "game") == 0
    # what a reimport writes: the same
    assert scratch_pe.name_library_functions(root, "game", _matched(LIBRARY_ROWS)) == (0, 2)
    assert json.loads((conf / "set_aside.json").read_text())["functions"] == after


def test_an_xbox_imports_library_sections_take_function_ids_entries_off_the_list(tmp_path, monkeypatch):
    """The Xbox import's order (#394's review): the PC import names and lists Function ID's matches, then
    set_aside_libraries marks the XDK's sections. Its functions there are listed no more."""
    from decompnet.consoles.xbox import scratch as xbox_scratch

    monkeypatch.setattr(xbox_scratch.kits, "folder", lambda kit: None)  # (no XDK of the user's own: sections only)
    monkeypatch.setattr(xbox_scratch.kits, "folders", lambda kit: [])
    root = _project(tmp_path, LIBRARY, LIBRARY_ROWS)
    scratch_pe.name_library_functions(root, "game", _matched(LIBRARY_ROWS))
    info = {"id": "game", "library_sections": [".text"], "libraries": [], "xdk_build": None}
    assert xbox_scratch.set_aside_libraries(root, info).startswith("5 functions are library code")
    assert "functions" not in json.loads((root / "config" / "game" / "set_aside.json").read_text())


def test_a_reimport_names_and_sets_aside_library_code_and_the_game_still_rebuilds(tmp_path, monkeypatch):
    """A project made before Function ID's matches were kept gets them by Reimport, though its functions are the
    same: the matches named (not over the user's own name), set aside for agents and progress while the project
    covers the game's own code, open for the whole program, and the game rebuilds byte for byte as before (a
    set-aside function builds from its delinked object, as every function without matching C does)."""
    net, root = _registered(tmp_path, monkeypatch, LIBRARY, LIBRARY_ROWS)
    fp = net.forks.get("p")[1]
    consoles.get("pc").rename_symbol(fp, "game", "_func_00401040", "MyGet")  # (the user's name)
    monkeypatch.setattr(scratch_pe, "ensure_ghidra", lambda log: None)
    monkeypatch.setattr(ghidra, "functions", lambda program, timeout=3600: _matched(LIBRARY_ROWS))
    said = net.forks.reimport("p", root / "orig" / "game.exe", log=lambda *_: None)
    assert said["said"] == ("5 functions are library code Ghidra's Function ID knows (Visual C++'s runtime, MFC, "
                            "ATL): set aside, 1 of them named after their library function")
    names = json.loads((root / "config" / "game" / "functions.json").read_text())["names"]
    assert names == {"func_00401000": "CFoo::Get", "func_00401040": "MyGet"}
    assert json.loads((root / ".decomp.wtf.json").read_text())["rebuild"]["identical"]
    statuses = {r["name"]: r["status"] for r in net.store.all("SELECT name, status FROM functions")}
    assert set(statuses.values()) == {"asm"} and net.summary("p")["set_aside"] == 5
    why = json.loads(net.store.one("SELECT meta FROM functions WHERE name='_func_00401000'")["meta"])["asm_code"]
    assert why == f"library code: CFoo::Get (Visual Studio 2003 Release), {scratch_pe.FUNCTION_ID_WHY}"
    net.forks.set_scope("p", "program", log=lambda *_: None)
    assert {r["status"] for r in net.store.all("SELECT status FROM functions")} == {"open"}
    assert net.forks.reimport("p", root / "orig" / "game.exe", log=lambda *_: None)["said"].startswith(
        "the new analysis changed nothing")


def test_a_reimport_puts_a_new_function_in_the_file_whose_code_is_around_it(tmp_path):
    """Reimport on a project whose files' functions the linker placed apart: a function the new analysis finds
    between two of lib.cpp's goes to lib.cpp (it went to game.cpp, whose span ran from its first function to its last
    over lib.cpp's), one between a function of game.cpp's and one of lib.cpp's gets a file of its own, and the game
    still rebuilds byte for byte."""
    root = _apart(_project(tmp_path, APART, APART_ROWS))
    assert scratch_pe.reanalyse_program(root, "game", {"": APART_ROWS}) == (
        "12 functions (it had 10), 2 of them new or with another extent, 1 new source files; its 0 matched functions kept")
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert {u: [fn["addr"] for fn in fns] for u, fns in units.items()} == {
        "game": [0x401000, 0x401040], "lib": [0x401010, 0x401020, 0x401030, 0x401060], "text_00401050": [0x401050],
        "text_00401070": [0x401070, 0x401080, 0x401090, 0x4010A0, 0x4010B0]}
    assert (root / "src" / "auto" / "text_00401050.cpp").is_file()
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


def test_a_reimport_reads_the_frames_of_the_source_files_it_adds(tmp_path):
    """A source file a Reimport makes (code no file held) built as the project does, with no flags read: its functions
    that keep a frame could never match, and a project at the newest analysis level has no start step left to repair
    it. It gets /Oy- as the import's files do (create), and only it: a file that was there, with no entry either,
    stays as it is."""
    root = _project(tmp_path, NO_FRAME * 2 + WITH_FRAME, THREE)
    new = [_row(0x401090 + k * 0x30, 0x4010C0 + k * 0x30) for k in range(3)]
    (root / "orig" / "game.exe").write_bytes(_tiny_exe(NO_FRAME * 2 + WITH_FRAME + WITH_FRAME * 3))
    said = scratch_pe.reanalyse_program(root, "game", {"": [*THREE, *new]})
    assert said.endswith(", 1 new source files, 1 of them built with /Oy- now, as their functions keep an ebp frame; "
                         "its 0 matched functions kept"), said
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert [u for u, fns in units.items() if len(fns) == 3] == ["text_00401090"]
    assert scratch_pe.file_flags(root, "game") == {"src/auto/text_00401090.cpp": ["/Oy-"]}
    assert scratch_pe.reanalyse_program(root, "game", {"": [*THREE, *new]}) is None  # (again: nothing changes)
    assert scratch_pe.file_flags(root, "game") == {"src/auto/text_00401090.cpp": ["/Oy-"]}


# a function that calls an import through its thunk, the thunks (RtlUnwind's, closesocket's), then a function that
# calls the second thunk; the import address table's slots are at the end of the code
SLOTS = {0x401F00: "RtlUnwind", 0x401F04: "closesocket"}
CALLS_THUNKS = (bytes.fromhex("e80b000000c3").ljust(0x10, b"\x90")  # call 0x401010; ret
                + bytes.fromhex("ff25001f4000") + bytes.fromhex("ff25041f4000").ljust(0xA, b"\x90")
                + bytes.fromhex("e8f1ffffffc3"))  # call 0x401016; ret


def test_import_thunks_are_functions_of_their_own_named_after_their_imports(monkeypatch):
    """Ghidra marks the linker's `jmp [__imp__Name]` thunks as thunks, which analyse used to leave out: their bytes
    went to the function before them, and calls to the second one were calls into its middle (_D_00401016)."""
    monkeypatch.setattr(scratch_pe, "_imports", lambda pe: dict(SLOTS))
    pe = scratch_pe.read_pe(_tiny_exe(CALLS_THUNKS))
    assert scratch_pe.import_thunk(pe, 0x401010) == "RtlUnwind" and scratch_pe.import_thunk(pe, 0x401000) is None
    rows = [_row(0x401000, 0x401006), {**_row(0x401010, 0x401016), "name": "RtlUnwind", "thunk": True,
                                        "convention": "__stdcall", "purge": 16},
            {**_row(0x401016, 0x40101C), "name": "closesocket", "thunk": True, "purge": 2147483647},
            _row(0x401020, 0x401026)]
    found = scratch_pe.analyse(pe, rows)
    assert [(f.name, f.size) for f in found] == [("_func_00401000", 0x10), ("_RtlUnwind@16", 6),
                                                 ("_closesocket", 0xA), ("_func_00401020", 6)]
    assert found[0].relocs == [(1, scratch_pe.REL32, "_RtlUnwind@16", 0)]
    assert found[1].relocs == [(2, scratch_pe.DIR32, "__imp__RtlUnwind", 0)]
    assert found[3].relocs == [(1, scratch_pe.REL32, "_closesocket", 0)]


def test_a_project_made_before_gets_its_import_thunks_cut_out_named_and_set_aside(tmp_path, monkeypatch):
    """The thunks a project made before took for one function (found in a gap) become functions of their own, the
    caller of the second calls it by name, functions.json sets them aside and names them as their imports (so C
    declaring `__stdcall RtlUnwind` pairs with them), and the code still rebuilds byte for byte."""
    monkeypatch.setattr(scratch_pe, "_imports", lambda pe: dict(SLOTS))
    rows = [_row(0x401000, 0x401006), _row(0x401020, 0x401026)]
    root = _project(tmp_path, CALLS_THUNKS, rows)
    config = root / "config" / "game" / "functions.json"
    before = config.read_text()
    units = json.loads(before)["units"]
    assert [(fns[0]["name"], fns[0]["size"]) for fns in units.values()][1] == ("_func_00401010", 0x10)
    assert units["text_00401020"][0]["relocs"] == [[1, scratch_pe.REL32, "_D_00401016", 0]]
    # a matched function calling into the run: its C names it as it is, so the run stays
    assert scratch_pe.name_import_thunks(root, "game", keep={"_func_00401020"}) == 0
    assert config.read_text() == before
    assert scratch_pe.name_import_thunks(root, "game") == 2
    info = json.loads(config.read_text())
    entries = {fn["name"]: fn for fns in info["units"].values() for fn in fns}
    assert {n: (fn["size"], fn.get("generated", "")[:41]) for n, fn in entries.items()} == {
        "_func_00401000": (0x10, ""), "_RtlUnwind": (6, "an import thunk the linker adds for calls"),
        "_closesocket": (0xA, "an import thunk the linker adds for calls"), "_func_00401020": (6, "")}
    assert entries["_func_00401000"]["relocs"] == [[1, scratch_pe.REL32, "_RtlUnwind", 0]]
    assert entries["_func_00401020"]["relocs"] == [[1, scratch_pe.REL32, "_closesocket", 0]]
    assert info["names"] == {"func_00401010": "RtlUnwind", "func_00401016": "closesocket"}
    names = _template_tool("names")
    assert names.address_of(b"_RtlUnwind@16", names.real_names(info)) == b"func_00401010"
    assert consoles.get("pc").generated_functions(ForkProject(root), "game")["_closesocket"].startswith("an import")
    _delink(root)
    rebuild = _template_tool("rebuild")  # (the tiny program has no import table: the rebuild reads SLOTS too)
    monkeypatch.setattr(rebuild.Program, "_imports", lambda self, exe, at, base: {
        f"__imp__{name}": slot for slot, name in SLOTS.items()})
    monkeypatch.setattr(scratch_pe, "_template_tool", lambda name: rebuild)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]
    assert scratch_pe.name_import_thunks(root, "game") == 0  # (done)


# a method a game's DLL exports (App::start), as the DLL's import table names it: Visual C++'s decorated name, as
# its 32-bit compiler spells it (its 64-bit compiler's spells the same method CPP_IMPORT64: `this` is 8 bytes there)
CPP_IMPORT = "?start@App@@QAEXXZ"
CPP_IMPORT64 = "?start@App@@QEAAXXZ"


def _import_table(rva: int, width: int, dll: str, names: list[str | int]) -> tuple[bytes, dict[str, int]]:
    """What a program imports from `dll`, as its import directory lies in a section the image maps at `rva`: a
    descriptor, a zero one, a lookup table and an address table (`width` bytes an entry), the DLL's name and each
    function's (a 2-byte hint, then its name). `names`: each function's name as the DLL exports it, or its ordinal.
    (The directory; each import's slot, by its name or ordinal, from the directory's start.)"""
    table = bytearray(40 + 2 * width * (len(names) + 1))
    lookup, iat = 40, 40 + width * (len(names) + 1)
    struct.pack_into("<IIIII", table, 0, rva + lookup, 0, 0, rva + len(table), rva + iat)
    table += dll.encode() + b"\0"
    ordinal, form = (1 << 63, "<Q") if width == 8 else (scratch_pe.BY_ORDINAL, "<I")
    slots = {}
    for k, name in enumerate(names):
        if isinstance(name, int):
            value = ordinal | name
        else:
            value, table = rva + len(table), table + b"\0\0" + name.encode() + b"\0"
        for at in (lookup, iat):
            struct.pack_into(form, table, at + width * k, value)
        slots[name] = iat + width * k
    return bytes(table), slots


def _cpp_importing(cpp: str = CPP_IMPORT) -> tuple[bytes, list[dict], dict[str, int]]:
    """A 32-bit program importing App::start (or `cpp`), Sleep and ordinal 12 from a game's engine.dll (_import_table
    in its .rdata): 0x401000 calls App::start through the import table and 0x401007 Sleep (`call dword ptr
    [__imp_...]`; ret), as code whose headers declare the class __declspec(dllimport) does, and 0x40100E is the
    linker's thunk for App::start (Ghidra's rows, the thunk marked as Ghidra marks one). (The program, the rows, each
    import's slot.)"""
    table, slots = _import_table(0x2000, 4, "engine.dll", [cpp, "Sleep", 12])
    slots = {n: TEXT + 0x1000 + s for n, s in slots.items()}
    code = b"".join(bytes.fromhex("ff15") + struct.pack("<I", slots[n]) + b"\xc3" for n in (cpp, "Sleep")) + \
        bytes.fromhex("ff25") + struct.pack("<I", slots[cpp])
    rows = [_row(TEXT, TEXT + 7), _row(TEXT + 7, TEXT + 14),
            {**_row(TEXT + 14, TEXT + 20), "name": cpp, "source": "IMPORTED", "thunk": True}]
    return _tiny_exe(code, table, {scratch_pe.IMPORTS: (0x2000, 40)}), rows, slots


def test_an_import_a_dll_exports_by_a_decorated_name_keeps_it_as_its_symbol():
    """A game's DLL exports C++ classes, and its .exe calls their methods through the import table where its headers
    declare them __declspec(dllimport). The import's name is Visual C++'s decorated one (?start@App@@QAEXXZ is
    App::start), which isn't a C identifier, so it went by its DLL and index (the slot was __imp__engine_0): nobody
    could tell which method was called. It's kept, spelled as the compiler spells it: one underscore after __imp_ on
    32-bit x86 too, as a decorated name has no leading underscore to double. A thunk for it is named as its import
    library names it; a C import's symbol and an ordinal's are as before."""
    exe, rows, slots = _cpp_importing()
    pe = scratch_pe.read_pe(exe)
    assert pe.imports == {slots[CPP_IMPORT]: CPP_IMPORT, slots["Sleep"]: "Sleep", slots[12]: "engine_12"} and \
        pe.dlls == ["engine.dll"]
    assert [scratch_pe.import_symbol(pe, n) for n in (CPP_IMPORT, "Sleep")] == [f"__imp_{CPP_IMPORT}", "__imp__Sleep"]
    found = scratch_pe.analyse(pe, rows)
    assert [(f.addr - TEXT, f.name) for f in found] == [(0, "_func_00401000"), (7, "_func_00401007"), (14, CPP_IMPORT)]
    assert [f.relocs for f in found] == [[(2, scratch_pe.DIR32, f"__imp_{CPP_IMPORT}", 0)],
                                         [(2, scratch_pe.DIR32, "__imp__Sleep", 0)],
                                         [(2, scratch_pe.DIR32, f"__imp_{CPP_IMPORT}", 0)]]


def test_a_thunk_for_a_cpp_import_is_set_aside_under_the_method_s_name_and_the_project_rebuilds(tmp_path):
    """The thunk is a function of its own, set aside as the linker's, with its import's name as its symbol; its real
    name is the method's, as tools/names.py reads a DLL's exports, so a call to the method (C++ written without
    dllimport) pairs with it. functions.json and the delinked object keep the decorated name whole, and the rebuild
    finds the slot for it, by the name the compiler refers to it by."""
    exe, rows, slots = _cpp_importing()
    root = _project(tmp_path, b"", rows, exe=exe)
    assert scratch_pe.name_import_thunks(root, "game") == 1
    config = root / "config" / "game" / "functions.json"
    info = json.loads(config.read_text())
    entries = {fn["name"]: fn for fns in info["units"].values() for fn in fns}
    assert entries[CPP_IMPORT]["generated"] == f"an import thunk the linker adds for calls to {CPP_IMPORT}, " \
        "a DLL's function: no C of its own makes it"
    assert entries[CPP_IMPORT]["relocs"] == [[2, scratch_pe.DIR32, f"__imp_{CPP_IMPORT}", 0]]
    assert info["names"] == {f"func_{TEXT + 14:08X}": "App::start"}
    names = _template_tool("names")
    thunk = f"func_{TEXT + 14:08X}".encode()
    assert names.address_of(CPP_IMPORT.encode(), names.real_names(info)) == thunk
    _delink(root)
    thunk_object = (root / "build" / "game" / "target" / f"text_{TEXT + 14:08X}.obj").read_bytes()
    assert f"__imp_{CPP_IMPORT}".encode() in thunk_object  # (COFF's string table keeps a long name whole)
    rebuild = _template_tool("rebuild")
    program = rebuild.Program(info, (root / "orig" / "game.exe").read_bytes())
    assert program.address(f"__imp_{CPP_IMPORT}") == slots[CPP_IMPORT]
    assert program.address("__imp__Sleep") == slots["Sleep"]
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


@pytest.mark.parametrize("cpp, real", [("??0App@@QAE@XZ", "App::App"), ("??1App@@UAE@XZ", "App::~App"),
                                       ("??4App@@QAEAAV0@ABV0@@Z", None)])
def test_a_thunk_for_a_cpp_constructor_gets_its_real_name_and_an_operators_none(tmp_path, cpp, real):
    """A class a DLL exports exports its constructor, its destructor and its operator= too. tools/names.py reads a
    constructor's decorated name as App::App and a destructor's as App::~App, so those are the thunk's real names,
    and a call to them pairs with it. An operator's has no real name to give (nor a template's): "names" gets none,
    not the decorated name (it isn't one), and a call to it pairs by its symbol, spelled as the thunk's is."""
    exe, rows, _ = _cpp_importing(cpp)
    root = _project(tmp_path, b"", rows, exe=exe)
    assert scratch_pe.name_import_thunks(root, "game") == 1
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    thunk = f"func_{TEXT + 14:08X}"
    assert info["names"] == ({thunk: real} if real else {})
    names = _template_tool("names")
    assert names.address_of(cpp.encode(), names.real_names(info)) == (thunk.encode() if real else None)
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


def test_a_project_made_before_still_rebuilds_and_a_caller_of_a_cpp_import_comes_from_c(tmp_path):
    """functions.json written before the analysis kept a C++ import's name says __imp__engine_0 for its slot, and
    names its thunk _engine_0. A project's tools reach it on their own (tools_version), so the new rebuild.py must
    still find the slot by the old name: else its rebuild check would break, and the tools be taken back at every
    start. What src/ compiles to names the import as the compiler does (__imp_?start@App@@QAEXXZ: a method declared
    __declspec(dllimport)), which the rebuild couldn't place before, so no function calling through it could come
    from C."""
    exe, rows, _ = _cpp_importing()
    root = _project(tmp_path, b"", rows, exe=exe)
    config = root / "config" / "game" / "functions.json"
    info = json.loads(config.read_text())
    # (engine.dll's first import: its slot and its thunk, as named then)
    old, new = "__imp__engine_0", f"__imp_{CPP_IMPORT}"
    for fns in info["units"].values():
        for fn in fns:
            fn["relocs"] = [[off, kind, old if name == new else name, addend]
                            for off, kind, name, addend in fn["relocs"]]
            fn["name"] = "_engine_0" if fn["name"] == CPP_IMPORT else fn["name"]
    info["names"] = {f"func_{TEXT + 14:08X}": "engine_0"}
    config.write_text(json.dumps(info))
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]
    # what a compile of 0x401000's file makes, as a stand-in for the compiler's object: the same code, naming the
    # import as a method declared __declspec(dllimport) makes the compiler name it
    caller = info["units"][f"text_{TEXT:08X}"][0]
    compiled = _template_tool("delink").coff([{**caller, "relocs": [[2, scratch_pe.DIR32, new, 0]]}],
                                             (root / "orig" / "game.exe").read_bytes())
    (root / "build" / "game" / "src" / "auto").mkdir(parents=True)
    (root / "build" / "game" / "src" / "auto" / f"text_{TEXT:08X}.obj").write_bytes(compiled)
    report = _template_tool("rebuild").rebuild(Path("config/game/functions.json"), Path("build/game"), root)
    assert report["identical"] and report["c"] == ["_func_00401000"], report["differ"]


def test_a_64_bit_program_keeps_a_cpp_imports_decorated_name_too():
    """The same on x64, where no C name has an underscore in front (and the compiler spells a method's decoration
    its own way: ?start@App@@QEAAXXZ): the import's slot is __imp_?start@App@@QEAAXXZ (a C import's __imp_Sleep), a
    thunk for it is ?start@App@@QEAAXXZ as its import library names it, and tools/rebuild.py finds the slot by the
    name the compiler refers to it by."""
    cpp = CPP_IMPORT64
    table, slots = _import_table(0x2000, 8, "engine.dll", ["Sleep", cpp])
    # (a rip-relative displacement from the instruction at `at` to an import's slot)
    slot = lambda at, name: struct.pack(  # noqa: E731
        "<i", X64_BASE + 0x2000 + slots[name] - (X64_BASE + 0x1000 + at + 6))
    code = bytes.fromhex("ff15") + slot(0, cpp) + b"\xc3"  # call qword ptr [App::start]; ret (7 bytes)
    code += bytes.fromhex("ff25") + slot(7, cpp)  # its thunk at 0x140001007: jmp qword ptr [__imp_?start@App@@QEAAXXZ]
    data = bytearray(0x100)
    data[:len(table)] = table
    struct.pack_into("<IIII", data, 0x80, 0x1000, 0x1007, 0x20A0, 0)  # .pdata: the caller (a thunk is a leaf: none)
    struct.pack_into("<BBBB", data, 0xA0, 0x01, 0, 0, 0)  # its unwind info: nothing to unwind
    exe = _tiny_exe64(code, bytes(data), {scratch_pe.IMPORTS: (0x2000, 40), scratch_pe.EXCEPTIONS: (0x2080, 12)})
    pe = scratch_pe.read_pe(exe)
    assert pe.imports == {X64_BASE + 0x2000 + slots["Sleep"]: "Sleep", X64_BASE + 0x2000 + slots[cpp]: cpp}
    assert [scratch_pe.import_symbol(pe, n) for n in ("Sleep", cpp)] == ["__imp_Sleep", f"__imp_{cpp}"]
    functions = scratch_pe.analyse(pe, [])
    assert [(f.addr - X64_BASE, f.name) for f in functions] == [(0x1000, "func_140001000"), (0x1007, cpp)]
    assert [f.relocs for f in functions] == [[(2, scratch_pe.REL32_64, f"__imp_{cpp}", 0)]] * 2
    program = _template_tool("rebuild").Program({"units": {}}, exe)
    assert program.address(f"__imp_{cpp}") == X64_BASE + 0x2000 + slots[cpp] and \
        program.address("__imp_Sleep") == X64_BASE + 0x2000 + slots["Sleep"]


def test_a_dlls_thunk_for_a_cpp_import_the_program_has_too_goes_by_its_address():
    """The .exe and a DLL both have a thunk for one C++ import, each analysed as the import's name: the later
    program's goes by its address, bare (a decorated name has no decoration to keep), and its calls with it."""
    F = scratch_pe.Function
    thunk, caller = F(0x10001000, 6, CPP_IMPORT), F(0x10001010, 9, "_func_10001010", [(1, 20, CPP_IMPORT, 0)])
    scratch_pe.own_symbols([thunk, caller], {CPP_IMPORT, "_func_00401000"})
    assert (thunk.name, caller.relocs) == ("func_10001000", [(1, 20, "func_10001000", 0)])


def test_only_the_frame_helpers_shapes_set_a_frame():
    from decompnet.arch import x86

    after_one = bytes.fromhex("6a0c") + CALL_0 + bytes.fromhex("59c3")  # push 0xc; call _lock; pop ecx; ret
    assert x86.piece(after_one, bytes.fromhex("8b75e4")) is None  # mov esi, [ebp-0x1c]: not this function's
    seh_prolog = bytes.fromhex("6a0c6888204000") + CALL_0 + bytes.fromhex("33dbc3")  # push 0xc; push <table>; call
    assert "frame" in x86.piece(seh_prolog, bytes.fromhex("ff7508c3"))  # push [ebp+8]; ...: its __finally
    eh_prolog3 = bytes.fromhex("6a04b8dd9b8d00") + CALL_0 + bytes.fromhex("c3")  # push 4; mov eax, <h>; call
    assert "frame" in x86.piece(eh_prolog3, CATCH)
    assert x86.piece(bytes.fromhex("53b8dd9b8d00") + CALL_0 + bytes.fromhex("5bc3"), CATCH) is None  # push ebx first


# a function with two jump tables, one right after the other: jmp [eax*4+T1]; jmp [eax*4+T2]; ret; ret; T1; T2
TWO_TABLES = (bytes.fromhex("ff2485") + struct.pack("<I", 0x401010) + bytes.fromhex("ff2485") + struct.pack("<I", 0x401018)
              + bytes.fromhex("c3c3") + struct.pack("<4I", 0x40100E, 0x40100F, 0x40100F, 0x40100E))


def test_a_jump_table_ends_where_the_next_one_starts(tmp_path):
    """Each entry of the second table was relocated twice (23 functions of a PC game): the code rebuilt from the
    objects had those entries doubled. Projects made before get the repeats dropped."""
    pe = scratch_pe.read_pe(_tiny_exe(TWO_TABLES))
    (fn,) = scratch_pe.analyse(pe, [_row(0x401000, 0x401010)])
    assert [r[0] for r in fn.relocs] == [3, 10, 16, 20, 24, 28]  # the tables' addresses, then four entries, once
    root = _project(tmp_path, TWO_TABLES, [_row(0x401000, 0x401010)])
    config = root / "config" / "game" / "functions.json"
    info = json.loads(config.read_text())
    entry = info["units"]["text_00401000"][0]
    entry["relocs"] += entry["relocs"][-2:]  # as analyse made them before
    config.write_text(json.dumps(info))
    _delink(root)
    assert not scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]
    assert scratch_pe.drop_repeated_relocations(root, "game") == 1
    assert scratch_pe.drop_repeated_relocations(root, "game") == 0
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


def test_a_far_call_is_not_taken_for_a_call_to_another_function(tmp_path):
    """Bytes Ghidra took for code in a 2005 PC game held `lcall 0x300:0`: analyse relocated its address as a near
    call's, and the code rebuilt from the objects had it changed, so the rebuild check could never pass."""
    far_call = PUSH_FRAME + bytes.fromhex("9a000000000003") + bytes.fromhex("e800100000") + bytes.fromhex("5dc3")
    pe = scratch_pe.read_pe(_tiny_exe(far_call))
    [fn] = scratch_pe.analyse(pe, [_row(0x401000, 0x401000 + len(far_call))])
    assert [r[0] for r in fn.relocs] == [11]  # the near call's target only
    root = _project(tmp_path, far_call, [_row(0x401000, 0x401000 + len(far_call))])
    config = root / "config" / "game" / "functions.json"
    info = json.loads(config.read_text())
    info["units"]["text_00401000"][0]["relocs"].insert(0, [6, scratch_pe.REL32, "_D_00000300", 0])  # as before
    config.write_text(json.dumps(info))
    _delink(root)
    assert not scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]
    assert scratch_pe.drop_far_call_relocations(root, "game") == 1
    assert scratch_pe.drop_far_call_relocations(root, "game") == 0
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


def test_a_project_made_before_gets_its_functions_last_instructions_whole(tmp_path):
    """Found in a gap, `jmp <next function>` (e9 0a 00 00 00) lost its zeros with the padding after it: the function
    was 2 bytes, and no C could match it. 465 functions of a PC game ended mid-instruction."""
    program = bytes.fromhex("c3") + bytes.fromhex("e90a000000") + b"\x90" * 10 + PUSH_FRAME + bytes.fromhex("5dc3")
    rows = [_row(0x401000, 0x401001), _row(0x401010, 0x401015)]
    root = _project(tmp_path, program, rows)
    config = root / "config" / "game" / "functions.json"
    info = json.loads(config.read_text())
    assert info["units"]["text_00401001"][0]["size"] == 15  # (as analyse makes it now)
    info["units"]["text_00401001"][0].update(size=2, relocs=[])  # as it made it before
    config.write_text(json.dumps(info))
    assert scratch_pe.complete_last_instructions(root, "game", keep={"_func_00401001"}) == 0
    assert scratch_pe.complete_last_instructions(root, "game") == 1
    entry = json.loads(config.read_text())["units"]["text_00401001"][0]
    assert entry["size"] == 15 and entry["relocs"] == [[1, scratch_pe.REL32, "_func_00401010", 0]]
    assert scratch_pe.complete_last_instructions(root, "game") == 0
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


# Exception-handling stubs (Visual C++'s .text$x): a 2000s Visual C++ 6.0 game's last 4,677 functions were stubs,
# the smallest of its 11,877, so agents were handed them first though no C of their own makes them.
CODE_AT = 0x401000
FRAME_FUNCTION = bytes.fromhex("55 8bec 8b4508 5d c3")  # push ebp; mov ebp, esp; mov eax, [ebp+8]; pop ebp; ret
LONE_EPILOGUE = bytes.fromhex("8b45f8 c9 c3")  # a piece Ghidra cut off a function: mov eax, [ebp-8]; leave; ret
EH_PROLOG = bytes.fromhex("b800204000 e800000000 51 c3")  # mov eax, <handler>; call __EH_prolog; push ecx; ret
# the C runtime's __SEH_prolog, which sets ebp with a lea: push <handler>; push fs:[0]; mov eax, [esp+0x10];
# mov [esp+0x10], ebp; lea ebp, [esp+0x10]; sub esp, eax; push ebx; push esi; push edi; mov eax, [ebp-8]
SEH_PROLOG = bytes.fromhex("6800104000 64ff3500000000 8b442410 896c2410 8d6c2410 2be0 53 56 57 8b45f8 c3")
EH_STUBS = [bytes.fromhex("8d4dec e900000000"),  # lea ecx, [ebp-0x14]; jmp <destructor>
            bytes.fromhex("b810204000 e900000000"),  # mov eax, <FuncInfo>; jmp __CxxFrameHandler
            bytes.fromhex("8b4df0 e900000000"),  # mov ecx, [ebp-0x10]; jmp <destructor> (new in progress)
            # an array's: push <destructor>; push 2; push 4; lea eax, [ebp-0x20]; push eax; call <iterator>; ret
            bytes.fromhex("6800104000 6a02 6a04 8d45e0 50 e800000000 c3"),
            bytes.fromhex("b900304000 e900000000"),  # mov ecx, <global>; jmp <destructor>
            # Visual C++ 2017's handler, which checks the function's /GS cookie first: mov edx, [esp+8]; lea eax,
            # [edx+0xc]; mov ecx, [edx-0x1c]; xor ecx, eax; call @__security_check_cookie@4; mov eax, <FuncInfo>; jmp
            bytes.fromhex("8b542408 8d420c 8b4ae4 33c8 e800000000 b810204000 e900000000")]


def _tiny_pe(functions: list[bytes]) -> tuple[bytes, list[tuple[int, int]]]:
    """A 32-bit Windows program whose .text holds `functions` one after another (at CODE_AT), and their (address,
    size): enough for read_pe."""
    code = b"".join(functions)
    pe_at, optional_bytes, file_align = 0x40, 0xE0, 0x200
    head = bytearray(file_align)
    head[:2], head[0x3C:0x40] = b"MZ", struct.pack("<I", pe_at)
    struct.pack_into("<4sHHIIIHH", head, pe_at, b"PE\0\0", 0x14C, 1, 0, 0, 0, optional_bytes, 0x10F)
    opt = pe_at + 0x18
    struct.pack_into("<H", head, opt, 0x10B)
    struct.pack_into("<I", head, opt + 16, CODE_AT - 0x400000)
    struct.pack_into("<I", head, opt + 28, 0x400000)
    struct.pack_into("<I", head, opt + 56, 0x1000 + len(code))
    struct.pack_into("<8sIIII", head, opt + optional_bytes, b".text", len(code), 0x1000, len(code), file_align)
    struct.pack_into("<I", head, opt + optional_bytes + 36, 0x60000020)
    extents, at = [], CODE_AT
    for fn in functions:
        extents.append((at, len(fn)))
        at += len(fn)
    return bytes(head) + code, extents


def test_exception_handling_stubs_are_found_only_where_the_linker_puts_them():
    """Stubs end the program's code (.text$x goes after all of .text). The same shapes in the main body are pieces
    Ghidra cut off real functions, and a real function building its frame through __EH_prolog isn't one."""
    main = [FRAME_FUNCTION, LONE_EPILOGUE] + [FRAME_FUNCTION] * (scratch_pe.EH_STUB_GAP + 1)
    data, extents = _tiny_pe(main + [SEH_PROLOG, EH_PROLOG] + EH_STUBS)
    found = scratch_pe.exception_stubs(scratch_pe.read_pe(data), extents)
    assert found == {addr for addr, _ in extents[-len(EH_STUBS):]}
    # without a handler, a few funclet shapes at the end are something else
    data, extents = _tiny_pe(main + [EH_STUBS[0], EH_STUBS[2]])
    assert scratch_pe.exception_stubs(scratch_pe.read_pe(data), extents) == set()
    # Visual C++ 2005 on: dynamic initializers follow the run (a 2000s game rebuilt with Visual C++ 2008 tools had 37,
    # a global's destructor among them), so the run must be long; a short one there is pieces of the main body
    initializers = [FRAME_FUNCTION] * 10 + [EH_STUBS[-1]] + [FRAME_FUNCTION] * 10
    stubs = EH_STUBS * (scratch_pe.EH_STUB_FOLLOWED_RUN // len(EH_STUBS) + 1)
    data, extents = _tiny_pe(main + stubs + initializers)
    found = scratch_pe.exception_stubs(scratch_pe.read_pe(data), extents)
    assert found == {addr for addr, _ in extents[len(main):len(main) + len(stubs)]}
    data, extents = _tiny_pe(main + EH_STUBS + initializers)
    assert scratch_pe.exception_stubs(scratch_pe.read_pe(data), extents) == set()


def _coff_sections(obj: bytes) -> list[tuple[str, bytes]]:
    """(name, raw bytes) of a COFF object's sections."""
    count, symbols_at, symbol_count = struct.unpack_from("<HxxxxII", obj, 2)
    strings = symbols_at + 18 * symbol_count
    out = []
    for i in range(count):
        name, size, raw = struct.unpack_from("<8s8xII", obj, 20 + 40 * i)
        name = name.rstrip(b"\0").decode()
        if name.startswith("/"):  # a long name, in the string table
            name = obj[strings + int(name[1:]):].split(b"\0", 1)[0].decode()
        out.append((name, obj[raw:raw + size]))
    return out


@pytest.mark.parametrize("version", ["6.0", "7.0", "7.1", "14.16"])
def test_the_stubs_visual_cpp_makes_are_found(tmp_path, version, own_wine_prefix):
    """What each Visual C++ of the packs makes with /GX (/EHsc from 2005 on) for functions with local objects to
    destroy: the functions stay, every stub of their .text$x is found (cut as Ghidra cuts them, after each jmp or
    ret). 2017's handlers check the cookie of a function with an array first (/GS)."""
    import capstone

    from decompnet import wine

    pack = scratch_pe.compiler_pack(version)
    if toolchains.installed(pack) is None or (sys.platform != "win32" and (
            toolchains.installed("wibo") is None if not toolchains.get(pack).wine else wine.problem() is not None)):
        runner = "wine" if toolchains.get(pack).wine else "wibo"
        pytest.skip(f"needs Visual C++ {version} ({pack}, proprietary) and {runner}")
    msvc = toolchains.path(pack) / version / "Bin"
    cl = next((p for p in (msvc / "CL.EXE", msvc / "cl.exe") if p.exists()), None)
    if cl is None:
        pytest.skip(f"the pack has no Visual C++ {version}")
    (tmp_path / "t.cpp").write_text("struct Obj { int v; Obj(); ~Obj(); };\nvoid use(Obj *o);\n"
                                    "int one(int x) { Obj a; use(&a); return x; }\n"
                                    "int two(int x) { Obj a; Obj b[3]; use(&a); use(b); Obj *p = new Obj; use(p); "
                                    "return x; }\n")
    env, runs = None, [str(toolchains.binary("wibo"))] if sys.platform != "win32" else []
    if toolchains.get(pack).wine and sys.platform != "win32":
        env, runs = wine.environment(wine.prepare(log=lambda *_: None)), [wine.find()]
    eh = "/GX" if pack == "msvc" else "/EHsc"
    subprocess.run([*runs, str(cl), "/nologo", "/c", eh, "/O2", "t.cpp"], cwd=tmp_path, check=True, env=env,
                   capture_output=True, stdin=subprocess.DEVNULL, timeout=120)
    sections = _coff_sections((tmp_path / "t.obj").read_bytes())
    functions = [raw for name, raw in sections if name in (".text", ".text$mn") and raw]
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
    stubs = []
    for raw in (raw for name, raw in sections if name == ".text$x"):
        start = 0
        for ins in md.disasm(raw, 0):
            if ins.mnemonic in ("jmp", "ret"):
                stubs.append(raw[start:ins.address + ins.size])
                start = ins.address + ins.size
    assert len(functions) == 2 and len(stubs) >= 4
    data, extents = _tiny_pe(functions + stubs)
    found = scratch_pe.exception_stubs(scratch_pe.read_pe(data), extents)
    assert found == {addr for addr, _ in extents[len(functions):]}


def _project_with_stubs(tmp_path, monkeypatch):
    """A PC project made before its import set stubs aside: a program whose code ends with stubs, its functions.json
    without `generated`, a manifest without `analysis`, measured once."""
    from decompnet.app.engine import RomNetwork
    from decompnet.forks.project import Unit

    net = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    root = tmp_path / "ws" / "p"
    data, extents = _tiny_pe([FRAME_FUNCTION] * 6 + EH_STUBS)
    (root / "orig").mkdir(parents=True)
    (root / "orig" / "v.exe").write_bytes(data)
    entries = [{"name": f"_func_{addr:08X}", "addr": addr, "offset": addr - CODE_AT + 0x200, "size": size,
                "relocs": []} for addr, size in extents]
    (root / "config" / "v").mkdir(parents=True)
    (root / "config" / "v" / "functions.json").write_text(json.dumps({"exe": "orig/v.exe", "units": {"u": entries}},
                                                                     indent=1))
    (root / "src" / "auto").mkdir(parents=True)
    (root / "src" / "auto" / "u.cpp").write_text('#include "common.h"\n')
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    (root / ".decomp.wtf.json").write_text(json.dumps({"created": "from scratch", "platform": "pc", "version": "v",
                                                       "tools": scratch_pe.tools_version()}))
    (root / ".gitignore").write_text("orig/\n")
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "-m", "start"]):
        subprocess.run(cmd, cwd=root, check=True, capture_output=True)
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "origin": "scratch", "version": "v",
                                                  "platform": "pc", "ready": True}, "x")
    report = {"units": [{"name": "u", "functions": [{"name": e["name"], "size": str(e["size"]),
                                                     "fuzzy_match_percent": 0.0} for e in entries]}]}
    monkeypatch.setattr(ForkProject, "report", lambda self: report)
    monkeypatch.setattr(ForkProject, "units", lambda self: [Unit("u", None, None, "src/auto/u.cpp", False, None)])
    monkeypatch.setattr(ForkProject, "setup_commands", lambda self, version: [])
    net.forks.sync("p", log=lambda *_: None)
    return net, root, [e["name"] for e in entries[-len(EH_STUBS):]]


def test_a_project_made_before_gets_its_stubs_set_aside_once(tmp_path, monkeypatch):
    """The plan's migration: at start, functions.json says which functions are stubs, measuring sets them aside with
    why, the project's feed says how many, and the next start leaves the project alone."""
    net, root, stubs = _project_with_stubs(tmp_path, monkeypatch)
    pid = net.project_row("p")["id"]
    assert net.store.one("SELECT COUNT(*) AS n FROM functions WHERE project_id=? AND status='open'", pid)["n"] == \
        6 + len(EH_STUBS)
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    info = json.loads((root / "config" / "v" / "functions.json").read_text())
    assert [fn["name"] for fn in info["units"]["u"] if fn.get("generated")] == stubs
    rows = {r["name"]: r for r in net.store.all("SELECT * FROM functions WHERE project_id=?", pid)}
    for name, row in rows.items():
        assert row["status"] == ("asm" if name in stubs else "open"), name
    from decompnet import network

    assert network.set_aside(rows[stubs[0]])["set_aside"] == scratch_pe.EH_STUB_WHY
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == consoles.get("pc").ANALYSIS
    said = net.store.one("SELECT detail FROM events WHERE project_id=? AND kind='analysis'", pid)["detail"]
    assert said.startswith(f"{len(EH_STUBS)} functions are exception-handling code")
    log = subprocess.run(["git", "log", "--oneline"], cwd=root, capture_output=True, text=True).stdout
    assert "Analyse the game again" in log and not subprocess.run(["git", "status", "--porcelain", "config"], cwd=root,
                                                                  capture_output=True, text=True).stdout.strip()
    # given back to the agents, a stub stays theirs: measuring again doesn't set it aside again
    net.reopen(stubs[0], "p")
    net.forks.sync("p", log=lambda *_: None)
    assert net._function(stubs[0], "p")["status"] == "open" and net._function(stubs[1], "p")["status"] == "asm"
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)  # (already done: nothing new in the feed)
    assert net.store.one("SELECT COUNT(*) AS n FROM events WHERE project_id=? AND kind='analysis'", pid)["n"] == 1


def test_a_project_made_before_is_told_once_that_reimport_names_its_library_code(tmp_path, monkeypatch):
    """Function ID's matches need Ghidra's analysis again (minutes a game), too long for the app's start: a project
    made before them gets one line in its feed saying Reimport does it, and its next start says nothing again. One a
    Reimport already gave them is told nothing."""
    from decompnet.consoles import pc

    net, root, _ = _project_with_stubs(tmp_path, monkeypatch)
    pid = net.project_row("p")["id"]
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    hints = "SELECT detail FROM events WHERE project_id=? AND kind='hint'"
    assert [r["detail"] for r in net.store.all(hints, pid)] == [pc.REIMPORT_FOR_LIBRARY]
    assert pc.REIMPORT_FOR_LIBRARY.startswith("Reimport to name and set aside library code")
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == consoles.get("pc").ANALYSIS
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert len(net.store.all(hints, pid)) == 1
    # Reimported (its set_aside.json has Function ID's entries) before the start that would have told it
    fp = net.forks.get("p")[1]
    fp.update_manifest(analysis=7)
    (root / "config" / "v" / "set_aside.json").write_text(json.dumps(
        {"functions": {"0x00401000": f"library code: strlen, {scratch_pe.FUNCTION_ID_WHY}"}}))
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert len(net.store.all(hints, pid)) == 1
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == consoles.get("pc").ANALYSIS


def test_a_project_without_the_program_in_it_waits_for_it(tmp_path, monkeypatch):
    net, root, stubs = _project_with_stubs(tmp_path, monkeypatch)
    (root / "orig" / "v.exe").unlink()
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert "analysis" not in json.loads((root / ".decomp.wtf.json").read_text())
    assert net._function(stubs[0], "p")["status"] == "open"


def _project_made_before(tmp_path, monkeypatch, level: int, tools: dict[str, str] | None = None,
                         head: tuple[bytes, list[dict]] = (PROGRAM, ROWS)):
    """A PC project as a decompdecomp of analysis `level` left it: a function with a lone epilogue Ghidra cut off
    (PROGRAM: `head`, its code and Ghidra's rows), a function with a frame, then Visual C++'s stubs; below 2 one
    function with a jump table's entries relocated twice, from 3 its stubs marked. Its build is the delinked objects,
    rebuilt for each check. `tools`: its tools/ files, as an older template made them (else its tools are the
    template's, and the manifest says so)."""
    from decompnet.app.engine import RomNetwork
    from decompnet.consoles.pc import WindowsPC
    from decompnet.forks.project import Unit

    framed = [FRAME_RET] * (scratch_pe.EH_STUB_GAP + 1)  # (the main body's end: no stub's shape in a row)
    program = head[0].ljust(0x30, b"\x90") + b"".join(framed + EH_STUBS)
    rows, at = list(head[1]), 0x401030
    for stub in framed + EH_STUBS:
        rows.append(_row(at, at + len(stub)))
        at += len(stub)
    net = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    root = tmp_path / "ws" / "p"
    (root / "orig").mkdir(parents=True)
    (root / "orig" / "game.exe").write_bytes(_tiny_exe(program))
    pe = scratch_pe.read_pe(_tiny_exe(program))
    entries = [scratch_pe._entry(pe, f) for f in scratch_pe.analyse(pe, rows)]
    if level < 2:
        entries[0]["relocs"].append(entries[0]["relocs"][0])
    if level >= 3:
        for fn in entries[-len(EH_STUBS):]:
            fn["generated"] = scratch_pe.EH_STUB_WHY
    (root / "config" / "game").mkdir(parents=True)
    (root / "config" / "game" / "functions.json").write_text(json.dumps({"exe": "orig/game.exe", "units": {"u": entries}}))
    (root / "src" / "auto").mkdir(parents=True)
    (root / "src" / "auto" / "u.cpp").write_text('#include "common.h"\n')
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    (root / ".decomp.wtf.json").write_text(json.dumps({"created": "from scratch", "platform": "pc", "version": "game",
                                                       "game": {"path": "orig/game.exe"},
                                                       **({} if tools else {"tools": scratch_pe.tools_version()}),
                                                       **({"analysis": level} if level > 1 else {})}))
    (root / ".gitignore").write_text("orig/\nbuild/\n")
    for name, text in (tools or {}).items():
        (root / "tools").mkdir(exist_ok=True)
        (root / "tools" / name).write_text(text)
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "-m", "start"]):
        subprocess.run(cmd, cwd=root, check=True, capture_output=True)
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "origin": "scratch", "version": "game",
                                                  "platform": "pc", "ready": True}, "x")

    def report(self):
        units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
        return {"units": [{"name": "u", "functions": [{"name": fn["name"], "size": str(fn["size"]),
                                                       "fuzzy_match_percent": 0.0} for fn in units["u"]]}]}
    monkeypatch.setattr(ForkProject, "report", report)
    monkeypatch.setattr(ForkProject, "units", lambda self: [Unit("u", None, None, "src/auto/u.cpp", False, None)])
    monkeypatch.setattr(ForkProject, "setup_commands", lambda self, version: [])
    monkeypatch.setattr(WindowsPC, "check_rebuild", lambda self, fp, version, log=print: (
        _delink(fp.root), scratch_pe.check_code(fp.root, version, log=log))[1])
    net.forks.sync("p", log=lambda *_: None)
    return net, root, [f"_func_{row['entry']:08X}" for row in rows[-len(EH_STUBS):]]


@pytest.mark.parametrize("level", [1, 3])
def test_a_project_made_before_is_brought_up_one_analysis_step_at_a_time(tmp_path, monkeypatch, level):
    """From a project made before PC projects had an analysis level (1) every step runs, each its own commit and
    feed line: the repairs, the stubs set aside, the pieces joined, its file of framed functions built with /Oy-, the
    rebuild identical after each. The joins never take a stub, though the first one reads the frame of the function
    before it, as a piece would; a project at 3 gets only the joins and the flags."""
    net, root, stubs = _project_made_before(tmp_path, monkeypatch, level)
    pid = net.project_row("p")["id"]
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    said = [r["detail"] for r in net.store.all("SELECT detail FROM events WHERE project_id=? AND kind='analysis' "
                                               "ORDER BY id", pid)]
    expected = ["1 functions had a jump table", f"{len(EH_STUBS)} functions are exception-handling code",
                "1 pieces of functions Ghidra cut off",
                "1 source files whose functions keep an ebp frame build with /Oy-"][0 if level == 1 else 2:]
    assert len(said) == len(expected) and all(s.startswith(e) for s, e in zip(said, expected)), said
    log = subprocess.run(["git", "log", "--format=%s"], cwd=root, capture_output=True, text=True).stdout
    assert log.count("Analyse the game again") == len(said)
    manifest = json.loads((root / ".decomp.wtf.json").read_text())
    assert manifest["analysis"] == consoles.get("pc").ANALYSIS and manifest["rebuild"]["identical"]
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]["u"]
    assert [fn["name"] for fn in units if fn.get("generated")] == stubs  # every stub still its own, and set aside
    assert "_func_0040100F" not in {fn["name"] for fn in units}  # the piece, joined
    assert {r["name"] for r in net.store.all("SELECT name FROM functions WHERE project_id=? AND status='asm'",
                                              pid)} == set(stubs)
    note = net.store.one("SELECT text FROM notes WHERE project_id=?", pid)["text"]
    assert note.startswith("decompdecomp joined _func_0040100F to this function")
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)  # (done: nothing new)
    assert net.store.one("SELECT COUNT(*) AS n FROM events WHERE project_id=? AND kind='analysis'", pid)["n"] == len(said)


def test_a_project_made_before_2017s_rules_gets_them_at_start(tmp_path, monkeypatch):
    """Review of #138: the rules 2017 brought reached new imports and Reimports only, as a project at analysis 6
    was done. Step 7 runs the stubs and the joins again: a `catch (...) {}` block a project made before kept as a
    function of its own is joined to its function, with a note, and the project is at the newest level. Step 9 then
    gives the file /Oy-: with the catch block joined its functions keep a frame, where step 6 read them apart."""
    owner = PUSH_FRAME + bytes.fromhex("33c08be55dc3")
    catch = bytes.fromhex("b8") + struct.pack("<I", TEXT + len(owner) + 6) + b"\xc3"  # mov eax, <the next>; ret
    rest = bytes.fromhex("83c8ff") + EH_EPILOGUE
    rows = [_row(TEXT, TEXT + len(owner)), _row(TEXT + len(owner), TEXT + len(owner) + 6),
            _row(TEXT + len(owner) + 6, TEXT + len(owner) + 6 + len(rest))]
    net, root, stubs = _project_made_before(tmp_path, monkeypatch, 6, head=(owner + catch + rest, rows))
    pid = net.project_row("p")["id"]
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    said = [r["detail"] for r in net.store.all("SELECT detail FROM events WHERE project_id=? AND kind='analysis' "
                                               "ORDER BY id", pid)]
    assert len(said) == 2 and said[0].startswith("2 more pieces of functions Ghidra cut off (a catch block") and \
        said[1].startswith("1 source files whose functions keep an ebp frame build with /Oy- now"), said
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]["u"]
    assert units[0]["addr"] == TEXT and units[1]["addr"] == 0x401030  # (the catch block and the rest: in the first)
    assert [fn["name"] for fn in units if fn.get("generated")] == stubs
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == consoles.get("pc").ANALYSIS
    assert net.store.one("SELECT text FROM notes WHERE project_id=?", pid)["text"].startswith("decompdecomp joined")


def _project_split_before_flags(tmp_path, monkeypatch, second: bytes = WITH_FRAME, platform: str = "pc",
                                matched: int | None = None):
    """A PC project one analysis step back (8: told about Reimport already) with two files: text_00401000 has /Oy-,
    and text_00401030 was split off it before #346 copied flags (its Split commit is in the project's history), so it
    has no entry in file_flags.json. Its function is `second` (WITH_FRAME by default); `matched` (an address) is its
    matched one."""
    from decompnet.app.engine import RomNetwork
    from decompnet.consoles.pc import WindowsPC
    from decompnet.forks.project import Unit

    root = _project(tmp_path / "ws", WITH_FRAME + second, THREE[:2])
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    scratch_pe.flags_file(root, "game").write_text(json.dumps({"src/auto/text_00401000.cpp": ["/Oy-"]}))
    (root / ".decomp.wtf.json").write_text(json.dumps({
        "created": "from scratch", "platform": platform, "version": "game", "game": {"path": "orig/game.exe"},
        "analysis": 8, "tools": scratch_pe.tools_version()}))
    (root / ".gitignore").write_text("orig/\nbuild/\n")
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "-m", "start"],
                ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "--allow-empty", "-m",
                 "Split text_00401000.cpp at _func_00401030: text_00401030.cpp"]):
        subprocess.run(cmd, cwd=root, check=True, capture_output=True)
    net = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")

    def report(self):
        units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
        return {"units": [{"name": u, "functions": [{"name": fn["name"], "size": str(fn["size"]),
                           "fuzzy_match_percent": 100.0 if fn["addr"] == matched else 0.0} for fn in fns]}
                          for u, fns in units.items()]}
    monkeypatch.setattr(ForkProject, "report", report)
    monkeypatch.setattr(ForkProject, "units", lambda self: [
        Unit("text_00401000", None, None, "src/auto/text_00401000.cpp", False, None),
        Unit("text_00401030", None, None, "src/auto/text_00401030.cpp", False, None)])
    monkeypatch.setattr(ForkProject, "setup_commands", lambda self, version: [])
    monkeypatch.setattr(WindowsPC, "check_rebuild", lambda self, fp, version, log=print: (
        _delink(fp.root), scratch_pe.check_code(fp.root, version, log=log))[1])
    net.forks._register("p", "P", "fork", root, {"kind": "fork", "origin": "scratch", "version": "game",
                                                  "platform": platform, "ready": True}, "x")
    net.forks.sync("p", log=lambda *_: None)
    names = {fn["addr"]: fn["name"] for fns in json.loads(
        (root / "config" / "game" / "functions.json").read_text())["units"].values() for fn in fns}
    return net, root, names


@pytest.mark.parametrize("platform", ["pc", "xbox"])
def test_a_file_split_off_before_the_flags_fix_gets_oy_at_start(tmp_path, monkeypatch, platform):
    """Step 9 of on_start repairs flags lost by splits before #346: a split-off file with no entry in file_flags.json
    whose functions keep a frame gets /Oy-, the manifest reaches analysis 9, the feed says how many, in one commit.
    Xbox projects inherit the same step."""
    net, root, _ = _project_split_before_flags(tmp_path, monkeypatch, platform=platform)
    console = consoles.get(platform)
    console.on_start(net, "p", log=lambda *_: None)
    assert scratch_pe.file_flags(root, "game") == {
        "src/auto/text_00401000.cpp": ["/Oy-"], "src/auto/text_00401030.cpp": ["/Oy-"]}
    manifest = json.loads((root / ".decomp.wtf.json").read_text())
    assert manifest["analysis"] == console.ANALYSIS == 9
    pid = net.project_row("p")["id"]
    said = net.store.one("SELECT detail FROM events WHERE project_id=? AND kind='analysis'", pid)["detail"]
    assert said.startswith("1 source files whose functions keep an ebp frame build with /Oy- now"), said
    log = subprocess.run(["git", "log", "--format=%s"], cwd=root, capture_output=True, text=True).stdout
    assert log.count("Analyse the game again") == 1


def test_a_project_that_has_neither_step_gets_reimport_line_then_the_flags(tmp_path, monkeypatch):
    """Step 8 is #394's line about Reimport and step 9 this repair: a project at 7 gets both at one start, the line
    first, and is left at the newest level. (Both read the manifest as the start began: written the other way round,
    the level would end at 8, and the next start would say the line and run the step again.)"""
    from decompnet.consoles import pc

    net, root, _ = _project_split_before_flags(tmp_path, monkeypatch)
    net.forks.get("p")[1].update_manifest(analysis=7)
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    pid = net.project_row("p")["id"]
    feed = "SELECT kind, detail FROM events WHERE project_id=? AND kind IN ('hint', 'analysis') ORDER BY id"
    rows = net.store.all(feed, pid)
    assert [(r["kind"], r["detail"]) for r in rows] == [
        ("hint", pc.REIMPORT_FOR_LIBRARY), ("analysis", "1 source files whose functions keep an ebp frame build with "
                                                   "/Oy- now (Visual C++ keeps the frame pointer), as the game's were")]
    assert scratch_pe.file_flags(root, "game") == {
        "src/auto/text_00401000.cpp": ["/Oy-"], "src/auto/text_00401030.cpp": ["/Oy-"]}
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == consoles.get("pc").ANALYSIS == 9
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert len(net.store.all(feed, pid)) == 2


def test_a_file_split_off_with_matched_code_keeps_its_flags(tmp_path, monkeypatch):
    """Step 9 leaves alone a split-off file with matched code: its C matches with the flags it has (search_flags
    gave it flags or it matched without /Oy-), so it gets no entry."""
    net, root, names = _project_split_before_flags(tmp_path, monkeypatch, matched=0x401030)
    assert net._function(names[0x401030], "p")["status"] == "matched"
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert scratch_pe.file_flags(root, "game") == {"src/auto/text_00401000.cpp": ["/Oy-"]}
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == consoles.get("pc").ANALYSIS
    pid = net.project_row("p")["id"]
    assert net.store.one("SELECT COUNT(*) AS n FROM events WHERE project_id=? AND kind='analysis'", pid)["n"] == 0


def test_a_file_split_off_that_keeps_no_frame_gets_no_flags(tmp_path, monkeypatch):
    """Step 9 gives nothing to a split-off file whose own functions keep no frame, though its source has /Oy-."""
    net, root, _ = _project_split_before_flags(tmp_path, monkeypatch, second=NO_FRAME)
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert scratch_pe.file_flags(root, "game") == {"src/auto/text_00401000.cpp": ["/Oy-"]}
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == consoles.get("pc").ANALYSIS


def test_the_split_flags_repair_waits_for_the_program(tmp_path, monkeypatch):
    """Without the user's copy of the program the step waits, as the other analysis steps do: analysis stays at 8."""
    net, root, _ = _project_split_before_flags(tmp_path, monkeypatch)
    (root / "orig" / "game.exe").unlink()
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert scratch_pe.file_flags(root, "game") == {"src/auto/text_00401000.cpp": ["/Oy-"]}
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == 8


def test_joins_that_break_the_rebuild_are_taken_back_without_notes(tmp_path, monkeypatch):
    from decompnet.consoles.pc import WindowsPC

    net, root, _ = _project_made_before(tmp_path, monkeypatch, 3)
    before = (root / "config" / "game" / "functions.json").read_text()
    monkeypatch.setattr(WindowsPC, "check_rebuild", lambda self, fp, version, log=print: {
        "identical": False, "detail": "1 functions rebuilt from the delinked objects differ from your copy"})
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    pid = net.project_row("p")["id"]
    said = net.store.one("SELECT detail FROM events WHERE project_id=? AND kind='analysis'", pid)["detail"]
    assert said.startswith("a new analysis of the game (1 pieces") and "was taken back" in said
    assert (root / "config" / "game" / "functions.json").read_text() == before
    assert net.store.one("SELECT COUNT(*) AS n FROM notes WHERE project_id=?", pid)["n"] == 0
    assert json.loads((root / ".decomp.wtf.json").read_text())["analysis"] == consoles.get("pc").ANALYSIS


def _older_tools() -> dict[str, str]:
    """The template's tools as a project made before names.py paired constructors and destructors (and before
    configure.py read each file's compiler) has them, with the game's compiler and a flag the user added."""
    tools = {p.name: p.read_text() for p in (Path(scratch_pe.__file__).with_name("project_template") / "tools").glob("*.py")}
    tools["names.py"] = tools["names.py"].replace("??0", "?? 0")
    tools["configure.py"] = (tools["configure.py"].replace('MSVC_VERSION = "6.0"', 'MSVC_VERSION = "7.1"')
                             .replace('"/GX"]', '"/GX", "/Gr"]').replace("file_compilers", "no_map"))
    del tools["compile.py"]  # (a project of 1.0.3 had none)
    return tools


def test_a_project_made_before_gets_the_newest_build_tools_once(tmp_path, monkeypatch):
    """A PC project keeps the tools/ it was made with, so a newer names.py (constructors and destructors) never
    reached it: at start it gets the template's, with its own compiler and flags, and the map of each file's
    compiler, in one commit and feed line, kept as the rebuild check stays identical; agents' sources stay."""
    net, root, _ = _project_made_before(tmp_path, monkeypatch, consoles.get("pc").ANALYSIS, tools=_older_tools())
    source = (root / "src" / "auto" / "u.cpp").read_text()
    pc = consoles.get("pc")
    pc.on_start(net, "p", log=lambda *_: None)
    template = Path(scratch_pe.__file__).with_name("project_template") / "tools"
    assert (root / "tools" / "names.py").read_text() == (template / "names.py").read_text()
    assert (root / "tools" / "compile.py").read_text() == (template / "compile.py").read_text()
    configure = (root / "tools" / "configure.py").read_text()
    assert 'MSVC_VERSION = "7.1"' in configure and '"/GX", "/Gr"]' in configure and "file_compilers.json" in configure
    assert scratch_pe.compilers_file(root, "game").read_text() == "{}\n"
    assert (root / "src" / "auto" / "u.cpp").read_text() == source
    pid = net.project_row("p")["id"]
    said = [r["detail"] for r in net.store.all("SELECT detail FROM events WHERE project_id=? AND kind='analysis'", pid)]
    assert said == ["its build has the fixes decompdecomp's has had since the project was made (tools/compile.py, "
                    "tools/configure.py, tools/names.py, config/game/file_compilers.json, "
                    "config/game/file_flags.json)"]
    log = subprocess.run(["git", "log", "--format=%s"], cwd=root, capture_output=True, text=True).stdout
    assert log.count("Analyse the game again") == 1
    assert not subprocess.run(["git", "status", "--porcelain", "tools", "config"], cwd=root, capture_output=True,
                              text=True).stdout.strip()
    manifest = json.loads((root / ".decomp.wtf.json").read_text())
    assert manifest["tools"] == scratch_pe.tools_version() and manifest["rebuild"]["identical"]
    assert pc.file_compiler(ForkProject(root), "src/auto/u.cpp") == "MSVC/6.0"  # (the manifest's: try_compiler works)
    pc.on_start(net, "p", log=lambda *_: None)  # (done: nothing new)
    assert net.store.one("SELECT COUNT(*) AS n FROM events WHERE project_id=? AND kind='analysis'", pid)["n"] == 1


def test_build_tools_that_break_the_rebuild_are_taken_back_and_not_tried_again(tmp_path, monkeypatch):
    from decompnet.consoles.pc import WindowsPC

    net, root, _ = _project_made_before(tmp_path, monkeypatch, consoles.get("pc").ANALYSIS, tools=_older_tools())
    before = {p.name: p.read_text() for p in (root / "tools").iterdir()}
    checks = iter([{"identical": True, "detail": "identical"}, {"identical": False, "detail": "1 functions differ"}])
    monkeypatch.setattr(WindowsPC, "check_rebuild", lambda self, fp, version, log=print: next(checks))
    fp = ForkProject(root)
    fp.update_manifest(rebuild=WindowsPC.check_rebuild(None, fp, "game"))
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)
    assert {p.name: p.read_text() for p in (root / "tools").iterdir()} == before
    assert not scratch_pe.compilers_file(root, "game").exists()
    pid = net.project_row("p")["id"]
    said = net.store.one("SELECT detail FROM events WHERE project_id=? AND kind='analysis'", pid)["detail"]
    assert said.startswith("a new analysis of the game (its build has the fixes") and "was taken back" in said
    assert json.loads((root / ".decomp.wtf.json").read_text())["tools"] == scratch_pe.tools_version()
    consoles.get("pc").on_start(net, "p", log=lambda *_: None)  # (tried for this version: not again)
    assert net.store.one("SELECT COUNT(*) AS n FROM events WHERE project_id=? AND kind='analysis'", pid)["n"] == 1


@needs_tools
def test_the_guess_for_the_demos_struct_is_the_struct_its_source_has(pc):
    """guess_struct reads Visual C++'s code: entity_update_physics's argument (on the stack) is the demo's Entity,
    field for field, from the functions that share it, as on MIPS (tests/test_structs.py). Two differences: the flags
    at +2 are only or'd and tested, which say nothing of their sign, and +0x18 (hp) is written only as an element of
    the global array, `[index + address]`, which isn't read as the array's type yet."""
    net, slug = pc
    syms = _map()
    name = next(s for s in syms if re.sub(r"^[_@]|@\d+$", "", s) == "entity_update_physics")
    name = name.replace("entity_update_physics", f"func_{syms[name]:08X}")
    text = net.guess_struct(slug, name, "arg0")
    guessed = {int(offset, 16): ctype for offset, ctype in re.findall(r"/\* 0x([0-9A-F]+) \*/ (\w+) unk_", text)}
    assert guessed == {0x00: "s16", 0x02: "s16", 0x04: "s32", 0x08: "s32", 0x0C: "s32", 0x10: "s32", 0x14: "s16",
                       0x16: "s16"}, text
    assert f"The same type: the global D_{syms['_g_entities']:08X}" in text  # the array entity_update's loop walks
    brief = net.get_function(name, slug)
    assert "### Likely struct layouts" in brief and f"- arg0: S_D_{syms['_g_entities']:08X}, +0x0 s16" in brief


def _registered(tmp_path, monkeypatch, program: bytes, rows: list[dict], slug: str = "p", net=None):
    """A hand-made PC project (_project: a source file per function) as the app has it: registered, measured from
    its functions.json (no compiler: nothing matches), its targets and rebuild check the delinked objects'."""
    from decompnet.app.engine import RomNetwork
    from decompnet.consoles.pc import WindowsPC
    from decompnet.forks.project import Unit

    root = _project(tmp_path / slug, program, rows)
    (root / "objdiff.json").write_text(json.dumps({"units": []}))
    (root / ".decomp.wtf.json").write_text(json.dumps({
        "created": "from scratch", "platform": "pc", "version": "game", "compiler": "MSVC/6.0",
        "game": {"path": "orig/game.exe", "sha1": hashlib.sha1(_tiny_exe(program)).hexdigest()},
        "analysis": consoles.get("pc").ANALYSIS, "tools": scratch_pe.tools_version()}))
    (root / ".gitignore").write_text("orig/\nbuild/\n")
    for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                ["git", "-c", "user.name=t", "-c", "user.email=t@t.invalid", "commit", "-q", "-m", "start"]):
        subprocess.run(cmd, cwd=root, check=True, capture_output=True)
    net = net or RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    net.forks._register(slug, slug.upper(), "fork", root, {"kind": "fork", "origin": "scratch", "version": "game",
                                                            "platform": "pc", "ready": True}, "x")

    def units(fp) -> dict:
        return json.loads((fp.root / "config" / "game" / "functions.json").read_text())["units"]
    monkeypatch.setattr(ForkProject, "report", lambda self: {"units": [
        {"name": u, "functions": [{"name": fn["name"], "size": str(fn["size"]), "fuzzy_match_percent": 0.0} for fn in fns]}
        for u, fns in units(self).items()]})
    unit = lambda self, u: Unit(u, self.root / "build" / "game" / "target" / f"{u}.obj", None,  # noqa: E731
                                f"src/auto/{u}.cpp", False, None)
    monkeypatch.setattr(ForkProject, "units", lambda self: [unit(self, u) for u in units(self)])
    monkeypatch.setattr(ForkProject, "unit", lambda self, u: unit(self, u) if u in units(self) else
                        (_ for _ in ()).throw(ForkError(f"no unit {u!r}")))
    monkeypatch.setattr(ForkProject, "setup_commands", lambda self, version: [])
    monkeypatch.setattr(WindowsPC, "check_rebuild", lambda self, fp, version, log=print: (
        _delink(fp.root), scratch_pe.check_code(fp.root, version, log=log))[1])
    net.forks.sync(slug, log=lambda *_: None)
    return net, root


# Ghidra took two functions for one (0x401000), and a function with data after its return for all code (0x401020)
MERGED = FRAME_RET * 2 + b"\x90" * 14 + FRAME_RET + bytes(range(1, 8)) + FRAME_RET
MERGED_ROWS = [_row(0x401000, 0x401012), _row(0x401020, 0x401030), _row(0x401030, 0x401039)]


def test_agents_of_two_models_end_a_function_where_it_really_ends(tmp_path, monkeypatch):
    """report_boundary on PC: three agents of two models say where a function ends; the rest becomes a function of
    its own (code: open to agents; data: set aside), checked by the rebuild, with a note; one that can't hold is
    refused and remembered."""
    net, root = _registered(tmp_path, monkeypatch, MERGED, MERGED_ROWS)
    say = lambda who, fn, end, why="a second function starts there: push ebp": net.request_boundary(  # noqa: E731
        net.local_agent(who)[0], "p", fn, end, why)
    for end in ("+0x30", "0x00401000", "hello"):
        with pytest.raises(NetworkError, match="an address inside it"):
            say("claude-opus-5-5-1", "_func_00401000", end)
    assert "1 of 3 agents" in say("opencode-beam-free-1", "_func_00401000", "+9")
    assert "1 of 2 models" in say("opencode-beam-free-2", "_func_00401000", "0x00401009")  # (the same address)
    said = say("claude-sonnet-5-5-1", "_func_00401000", "+9")
    assert said.startswith("With yours, 3 agents of 2 models agree: _func_00401000 ends at 0x00401009; the 23 bytes "
                           "after it are _func_00401009, a function of its own"), said
    rows = {r["name"]: r for r in net.store.all("SELECT * FROM functions WHERE project_id=?", net.project_row("p")["id"])}
    assert rows["_func_00401000"]["size"] == 9 and rows["_func_00401009"]["status"] == "open"
    assert json.loads((root / ".decomp.wtf.json").read_text())["rebuild"]["identical"]
    assert "decompdecomp cut it" in net.store.one("SELECT text FROM notes WHERE function_id=?",
                                                  rows["_func_00401000"]["id"])["text"]
    data = "data after its return: 01 02 03 04 isn't code"
    for who in ("opencode-beam-free-1", "opencode-beam-free-2", "claude-sonnet-5-5-1"):
        said = say(who, "_func_00401020", "+9", data)
    assert said.endswith("_func_00401029, set aside as not code. The game still builds byte for byte."), said
    tail = net._function("_func_00401029", "p")
    assert tail["status"] == "asm" and data in json.loads(tail["meta"])["asm_code"]
    for who in ("opencode-beam-free-1", "opencode-beam-free-2"):  # cutting off the padding Visual C++ puts there
        say(who, "_func_00401009", "+9", "nops")
    assert "refused: what follows 0x00401012 is padding" in say("claude-sonnet-5-5-1", "_func_00401009", "+9", "nops")
    assert "was tried, and refused" in say("claude-opus-5-5-1", "_func_00401009", "+9", "nops")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE name='_func_00401030'")
    with pytest.raises(NetworkError, match="its end is proven"):
        say("claude-opus-5-5-1", "_func_00401030", "+3")


def _indexed(net, slug: str = "p") -> None:
    """Wait for the background index a sync starts (start_indexing): it reads functions.json, which a test may be
    about to rewrite."""
    pid = net.project_row(slug)["id"]
    deadline = time.monotonic() + 30
    while pid in net.forks._indexing and time.monotonic() < deadline:
        time.sleep(0.01)


def test_an_unrelated_broken_source_keeps_a_join_and_a_refused_cut_names_its_source(tmp_path, monkeypatch):
    """An unrelated source that doesn't compile must not block an agent's join (propose_join); and when a boundary
    cut (report_boundary) breaks a unit that built before, the refusal tells the agent which source no longer
    compiles rather than saying the game no longer rebuilt byte for byte."""
    net, root = _registered(tmp_path, monkeypatch, PROGRAM, ROWS)
    _indexed(net)
    # put the two parts in one unit so joining them doesn't empty a file; text_00401020 is the unrelated broken source
    path = root / "config" / "game" / "functions.json"
    info = json.loads(path.read_text())
    info["units"]["text_00401000"].append(info["units"].pop("text_0040100F")[0])
    path.write_text(json.dumps(info))
    _delink(root)
    net.forks.sync("p", log=lambda *_: None)
    _indexed(net)
    broken = {"text_00401020"}

    def run(self, cmd, log=print, failed=None, **kw):
        assert cmd[:3] == ["ninja", "-k", "0"]
        if failed is not None:
            failed.extend(sorted(broken))
        return not broken, ""

    monkeypatch.setattr(ForkProject, "setup_commands", lambda self, version: [["ninja", "prepare"]])
    monkeypatch.setattr(ForkProject, "run", run)
    monkeypatch.setattr(ForkProject, "failed_units", lambda self, targets: set(targets))
    say = lambda who, a, b: net.forks.propose_join(  # noqa: E731
        net.local_agent(who)[0], "p", a, b, "epilogue cut off after a noreturn call")
    for who in ("opencode-beam-free-1", "opencode-beam-free-2"):
        assert "counted" in say(who, "_func_00401000", "_func_0040100F")
    said = say("claude-sonnet-5-5-1", "_func_00401000", "_func_0040100F")
    assert said.startswith("With yours, 3 agents of 2 models agree:") and "left aside" in said, said
    _indexed(net)
    # now a boundary cut that makes text_00401000 fail to compile: refused with the real reason, not "rebuilt byte
    # for byte"
    def breaks_first(self, cmd, log=print, failed=None, **kw):
        units = json.loads((self.root / "config" / "game" / "functions.json").read_text())["units"]
        cur = set(broken) | ({"text_00401000"} if len(units["text_00401000"]) > 1 else set())
        if failed is not None:
            failed.extend(sorted(cur))
        return not cur, ""

    monkeypatch.setattr(ForkProject, "run", breaks_first)
    for who in ("opencode-beam-free-1", "opencode-beam-free-2"):
        net.request_boundary(net.local_agent(who)[0], "p", "_func_00401000", "+15", "split again")
    refused = net.request_boundary(net.local_agent("claude-sonnet-5-5-1")[0], "p", "_func_00401000", "+15",
                                   "split again")
    real = "refused: the game no longer built with it (src/auto/text_00401000.cpp no longer compiles)."
    assert real in refused, refused


def _calls(at: int, target: int, count: int = 6) -> bytes:
    """A function at `at` with a frame that calls `target` `count` times: push ebp; mov ebp, esp; call...; pop; ret."""
    code = bytearray(PUSH_FRAME)
    for _ in range(count):
        code += b"\xe8" + struct.pack("<i", target - (at + len(code) + 5))
    return bytes(code + bytes.fromhex("5dc3"))


# the same function (it calls its neighbour six times) in two programs, at other addresses, calling other addresses
GAME_A = _calls(0x401000, 0x401030).ljust(0x30, b"\x90") + FRAME_RET
GAME_B = FRAME_RET.ljust(0x10, b"\x90") + _calls(0x401010, 0x401040).ljust(0x30, b"\x90") + FRAME_RET
ROWS_A = [_row(0x401000, 0x401023), _row(0x401030, 0x401039)]
ROWS_B = [_row(0x401000, 0x401009), _row(0x401010, 0x401033), _row(0x401040, 0x401049)]


def test_a_pc_projects_targets_have_twins_by_their_masked_code():
    """A PC project's targets are COFF objects, which twins read as nothing (pyelftools): no function of a PC game
    had a twin, in it or across games. Identical code with other addresses is one fingerprint; its relocations name
    what C writes (func_00401030, not _func_00401030)."""
    from decompnet.app import twins

    prints = []
    for program, rows in ((GAME_A, ROWS_A), (GAME_B, ROWS_B)):
        pe = scratch_pe.read_pe(_tiny_exe(program))
        entries = [scratch_pe._entry(pe, f) for f in scratch_pe.analyse(pe, rows)]
        prints.append(twins.object_prints(_template_tool("delink").coff(entries, _tiny_exe(program))))
    a, b = prints[0]["_func_00401000"], prints[1]["_func_00401010"]
    assert a.key == b.key and a.key != prints[1]["_func_00401000"].key
    assert (a.name, a.refs[0], b.refs[0]) == ("func_00401000", "func_00401030", "func_00401040")
    assert twins.renames(a, b, a.name, b.name) == {"func_00401000": "func_00401010", "func_00401030": "func_00401040"}


def test_code_matched_in_one_pc_game_is_tried_on_its_twin_in_another(tmp_path, monkeypatch):
    """Twins across your games, in project mode: a function matched in one PC project, identical in another (a C
    runtime both link), is tried there with that project's names; the judge decides. Only where both files are
    built with the same Visual C++."""
    from decompnet.app.forkengine import ForkEngine

    net, root_a = _registered(tmp_path, monkeypatch, GAME_A, ROWS_A, slug="a")
    _, root_b = _registered(tmp_path, monkeypatch, GAME_B, ROWS_B, slug="b", net=net)
    (root_a / "src" / "auto" / "text_00401000.cpp").write_text(
        '#include "common.h"\nvoid func_00401030(void);\n\nvoid func_00401000(void) {\n'
        + "    func_00401030();\n" * 6 + "}\n")
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE name='_func_00401000' AND project_id=?",
                   (net.project_row("a")["id"],))
    tried = []
    monkeypatch.setattr(ForkEngine, "attempt", lambda self, agent, slug, function, source, keep=True, **kw: (
        tried.append((slug, function, source)), {"matched": True, "score": 0})[1])
    scratch_pe.compilers_file(root_a, "game").write_text("{}")  # (both built with the project's own, 6.0)
    scratch_pe.compilers_file(root_b, "game").write_text(json.dumps({"src/auto/text_00401010.cpp": "7.1"}))
    assert net.twins.across_games("b") == 0 and not tried  # (another Visual C++ builds that file)
    scratch_pe.compilers_file(root_b, "game").write_text("{}")
    assert net.twins.across_games("b") == 1
    (slug, function, source), = tried
    assert (slug, function) == ("b", "_func_00401010")
    assert source.endswith("void func_00401040(void);\nvoid func_00401010(void) {\n" + "    func_00401040();\n" * 6 + "}\n")
    assert "identical to _func_00401000 in A (matched)" in source


FIVE = FRAME_RET.ljust(0x10, b"\x90") * 5  # five functions, a source file each (_project), 6.0 the project's compiler
FIVE_ROWS = [_row(0x401000 + 0x10 * k, 0x401009 + 0x10 * k) for k in range(5)]


def _file_compiler_project(tmp_path, monkeypatch, scores: dict[tuple[str, str], tuple[dict, dict]]):
    """A PC project of five files whose builds are `scores` ((file, compiler) -> its functions' match % with the
    file's own compiler and with that one), its Rich header naming 6.0 and 7.1, proven changes applying by
    themselves, and every file switch recorded instead of built."""
    from decompnet.app.forkengine import ForkEngine
    from decompnet.consoles.pc import WindowsPC

    net, root = _registered(tmp_path, monkeypatch, FIVE, FIVE_ROWS)
    scratch_pe.compilers_file(root, "game").write_text("{}")
    net.filecompilers.background = False
    net.set_auto_adjust("p", True)
    monkeypatch.setattr(WindowsPC, "program_compilers", lambda self, fp: [
        ("MSVC/6.0", 148, "Visual C++ 6.0 SP5 (build 8966)", True), ("MSVC/7.1", 30, "Visual C++ .NET 2003 (7.1, build 3077)", True)])
    monkeypatch.setattr(ForkEngine, "file_scores", lambda self, slug, source, compiler: scores.get(
        (source.removeprefix("src/auto/text_").removesuffix(".cpp"), compiler), ({}, {})))
    switched = []
    monkeypatch.setattr(ForkEngine, "set_compiler_ranges", lambda self, slug, ranges, compiler: switched.append(
        (ranges, compiler)) or "switched")
    return net, root, switched


def _only_with(name: str, compiler: str = "MSVC/7.1", own: float = 50.0) -> dict:
    return {(name[-8:], compiler): ({f"_func_{name[-8:]}": own}, {f"_func_{name[-8:]}": 100.0})}


def test_the_survey_confirms_another_visual_cpp_and_its_neighbouring_file_applies_it(tmp_path, monkeypatch):
    """The compiler map on PC: the Rich header's compilers, the survey building each file with them (a function that
    matches with 7.1 and not with its file's 6.0 confirms 7.1), the map's run becoming a suggestion, and the range
    check applying it once the next file confirms it too, stopping at a file whose match needs 6.0."""
    scores = {**_only_with("00401020"), **_only_with("00401030"),
              ("00401010", "MSVC/7.1"): ({"_func_00401010": 100.0}, {"_func_00401010": 60.0})}  # needs its 6.0
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, scores)
    text = net.compiler_map_text("p")
    assert "Visual C++ 6.0 SP5 (build 8966): 148 files; Visual C++ .NET 2003 (7.1, build 3077): 30 files" in text
    assert "not run yet" in text
    assert net.filecompilers.survey("p")["tried"] == 0  # (no C for any function yet: nothing to build)
    with net.store.tx() as db:  # agents' attempts
        db.execute("UPDATE functions SET best_source='int f(void);' WHERE project_id=?", (net.project_row("p")["id"],))
    # (only the first file's builds this time: the survey goes on where it stopped)
    assert net.filecompilers.survey("p", limit=3)["confirmed"] == 1
    survey = net.cfg(net.project_row("p"))["file_survey"]
    assert survey["confirmed"] == {"_func_00401020": "MSVC/7.1"}
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "confirmed" and check["origin"] == "src/auto/text_00401020.cpp"
    assert check["evidence"]["src/auto/text_00401010.cpp"] == "refuted"
    assert check["evidence"]["src/auto/text_00401030.cpp"] == "confirmed"
    assert switched == [([[0x401020, 0x401040]], "MSVC/7.1")]
    (suggestion,) = net.cfg(net.project_row("p"))["suggestions"]
    assert suggestion["status"] == "applied" and suggestion["ranges"] == [[0x401020, 0x401040]]
    text = net.compiler_map_text("p")
    assert "1 functions confirmed in 3 files" in text and "#1 0x401020-0x401030 Visual C++ .NET 2003 (7.1): confirmed by" in text
    answer = net.compiler_answer("p")
    assert answer["checks"][0]["status"] == "confirmed" and answer["survey"]["confirmed"] == 1


def test_a_functions_brief_says_when_the_map_says_its_file_looks_built_by_another_compiler(tmp_path, monkeypatch):
    """get_function's line from the compiler map: a file between two the survey confirmed built with 7.1 looks built
    by it too, and its functions' briefs say so (the map is asked at the span the function is in); one in a file the
    map doesn't doubt says nothing."""
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch,
                                                 {**_only_with("00401020"), **_only_with("00401040")})
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='int f(void);' WHERE project_id=?", (net.project_row("p")["id"],))
    assert net.filecompilers.survey("p")["confirmed"] == 2
    source = "src/auto/text_00401030.cpp"
    assert net.filecompilers.brief("p", net._function("_func_00401030", "p"), source) == [
        f"The compiler map says {source} looks built by Visual C++ .NET 2003 (7.1): if it won't match, "
        'try_compiler("_func_00401030", "MSVC/7.1").']
    assert net.filecompilers.brief("p", net._function("_func_00401000", "p"), "src/auto/text_00401000.cpp") == []


def test_a_file_with_code_in_two_places_is_not_its_own_neighbour_in_a_range_check():
    """A range check walks out from its file over the files around it (Console.file_ranges, a span per stretch of a
    file's code): the file's own other stretch is no neighbour confirming it, so game.cpp's judge confirmation and
    lib.cpp's neutral verdict leave the check waiting, not confirmed over lib.cpp."""
    from types import SimpleNamespace

    from decompnet.app.filecompilers import FileCompilers

    files = [(0x401000, 0x401010, "game.cpp", "MSVC/6.0"), (0x401010, 0x401020, "lib.cpp", "MSVC/6.0"),
             (0x401020, 0x401030, "game.cpp", "MSVC/6.0")]
    verdicts, done = {"game.cpp": "confirmed", "lib.cpp": "neutral"}, {}
    fake = SimpleNamespace(_files=lambda slug: files, verdict=lambda slug, source, tc: verdicts[source],
                           _wait=lambda slug, c, said: done.update(status="waiting"),
                           _save=lambda slug, c, said, *_: done.update(status=c["status"]),
                           _finish=lambda slug, c, status, start, end: done.update(status=status))
    check = {"origin": "game.cpp", "spans": [[0x401000, 0x401010]], "toolchain": "MSVC/7.1", "evidence": {},
             "tasks": []}
    FileCompilers._weigh(fake, "p", check)
    assert done == {"status": "waiting"}


def _map_files(confirmed: dict[str, str]):
    """A FileCompilers with game.cpp's code in two places, lib.cpp's between, and end.cpp after (Visual C++ 6.0 all),
    and the judge's confirmations `confirmed` ({function: compiler}) for its map."""
    from types import SimpleNamespace

    from decompnet.app.filecompilers import FileCompilers

    files = [(0x401000, 0x401010, "game.cpp", "MSVC/6.0"), (0x401010, 0x401020, "lib.cpp", "MSVC/6.0"),
             (0x401020, 0x401030, "game.cpp", "MSVC/6.0"), (0x401030, 0x401040, "end.cpp", "MSVC/6.0")]
    rows = {"game.cpp": [{"name": "_a", "vram": 0x401000, "status": "open"},
                         {"name": "_b", "vram": 0x401020, "status": "open"}],
            "lib.cpp": [{"name": "_l", "vram": 0x401010, "status": "open"}],
            "end.cpp": [{"name": "_e", "vram": 0x401030, "status": "open"}]}
    net = SimpleNamespace(project_row=lambda slug: {}, cfg=lambda proj: {"file_survey": {"confirmed": confirmed}})
    files_of = SimpleNamespace(net=net, _files=lambda slug: files, _rows_by_file=lambda proj: rows)
    files_of._items = lambda slug: FileCompilers._items(files_of, slug)
    files_of.build = lambda slug, items=None: FileCompilers.build(files_of, slug, items)
    return FileCompilers, files_of


def test_a_files_judge_evidence_is_where_its_function_is_not_at_each_of_its_stretches():
    """The compiler map takes the judge's evidence for a stretch of a file's code from the functions in it: game.cpp's
    7.1 confirmation is where _a is, not at its second stretch too, where with lib.cpp between them it made lib.cpp
    look built by 7.1 on evidence that was never its own."""
    FileCompilers, files_of = _map_files({"_a": "MSVC/7.1"})
    assert [said for *_, said in FileCompilers._items(files_of, "p")] == ["MSVC/7.1", None, None, None]
    assert files_of.build("p").of[0x401010][0] == "MSVC/6.0"


def test_a_run_of_the_map_counts_a_file_with_code_in_several_places_once():
    """A run of the map over both of game.cpp's stretches and lib.cpp's between is 2 source files, 1 of them confirmed
    by the judge (the map's own counts are of stretches: 3, and 2 confirmed)."""
    FileCompilers, files_of = _map_files({"_a": "MSVC/7.1", "_b": "MSVC/7.1"})
    ((run, files_in, sure),) = FileCompilers.elsewhere(files_of, "p")
    assert (run.start, run.end, run.label[0]) == (0x401000, 0x401030, "MSVC/7.1")
    assert (files_in, sure) == (2, 1) and (run.functions, run.confirmed) == (3, 2)


def test_a_function_suggests_its_compiler_for_its_own_stretch_of_its_file():
    """suggest(function=...) without ranges: the stretch of the function's file it's in, not every stretch of the
    file, which a confirmed check widened into one range over lib.cpp between them; a function in none of its file's
    code is refused, not suggested for the whole project."""
    from types import SimpleNamespace

    from decompnet.network import NetworkError

    FileCompilers, files_of = _map_files({})
    found = {"_b": {"vram": 0x401020}, "_x": {"vram": None}}
    files_of.net.forks = SimpleNamespace(_fn=lambda slug, name: found[name], _meta=lambda fn: {"source": "game.cpp"})
    assert FileCompilers._function_spans(files_of, "p", "_b") == [[0x401020, 0x401030]]
    with pytest.raises(NetworkError, match="_x isn't in any of game.cpp's code"):
        FileCompilers._function_spans(files_of, "p", "_x")


def test_a_range_check_starts_at_the_stretch_of_its_file_it_is_about():
    """A check on game.cpp's second stretch walks out from there: end.cpp after it confirms it, with game.cpp's own
    confirmation, though lib.cpp before it is unknown (from game.cpp's first stretch, the walk stopped at lib.cpp)."""
    from types import SimpleNamespace

    from decompnet.app.filecompilers import FileCompilers

    files = [(0x401000, 0x401010, "game.cpp", "MSVC/6.0"), (0x401010, 0x401020, "lib.cpp", "MSVC/6.0"),
             (0x401020, 0x401030, "game.cpp", "MSVC/6.0"), (0x401030, 0x401040, "end.cpp", "MSVC/6.0")]
    verdicts, done = {"game.cpp": "confirmed", "lib.cpp": "unknown", "end.cpp": "confirmed"}, {}
    fake = SimpleNamespace(_files=lambda slug: files, verdict=lambda slug, source, tc: verdicts[source],
                           _wait=lambda slug, c, said: done.update(status="waiting"),
                           _save=lambda slug, c, said, *_: done.update(status=c["status"]),
                           _finish=lambda slug, c, status, start, end: done.update(status=status, range=(start, end)))
    check = {"origin": "game.cpp", "spans": [[0x401020, 0x401030]], "toolchain": "MSVC/7.1", "evidence": {},
             "tasks": []}
    FileCompilers._weigh(fake, "p", check)
    assert done == {"status": "confirmed", "range": (0x401020, 0x401040)}


def test_a_program_whose_headers_are_cut_short_leaves_its_files_ranges_without_its_padding(tmp_path, monkeypatch):
    """file_ranges reads each program for the linker's padding; one too short to move to its base (rebase reads its
    headers with struct) is read as no copy: every gap ends a span, and no struct.error."""
    import struct

    root = _apart(_project(tmp_path, APART, APART_ROWS))
    monkeypatch.setattr(scratch_pe, "program", lambda *a: (_ for _ in ()).throw(struct.error("cut short")))
    code = lambda *addrs: [(a, a + 0x10) for a in addrs]  # noqa: E731
    assert scratch_pe.file_ranges(root, "game") == {
        "src/auto/game.cpp": code(0x401000, 0x401040), "src/auto/lib.cpp": code(0x401010, 0x401030, 0x401060),
        "src/auto/text_00401070.cpp": [(0x401070, 0x4010B9)]}


def test_a_suggested_file_compiler_both_neighbours_refute_is_a_quirk(tmp_path, monkeypatch):
    """An agent's suggestion for a file whose function matches with 7.1, between two files whose matches need 6.0:
    dismissed, with a note on the function to find C that matches with its file's compiler."""
    refutes = lambda name: {(name, "MSVC/7.1"): ({f"_func_{name}": 100.0}, {})}  # noqa: E731  (doesn't build with it)
    scores = {**_only_with("00401020"), **refutes("00401010"), **refutes("00401030")}
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, scores)
    agent = net.local_agent("claude-sonnet-5-5-1")[0]
    said = net.suggest(agent, "p", "7.1 built this file", compiler="MSVC/7.1", function="_func_00401020")
    assert said.startswith("Suggested. Range check #1 started")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "quirk" and not switched
    assert net.cfg(net.project_row("p"))["suggestions"][0]["status"] == "dismissed"
    note = net.store.one("SELECT text FROM notes WHERE function_id=?", net._function("_func_00401020", "p")["id"])
    assert "Range check #1" in note["text"] and "matches with Visual C++ .NET 2003 (7.1)" in note["text"]


def test_a_neighbouring_file_nobody_can_tell_yet_goes_to_an_agent(tmp_path, monkeypatch):
    """Where no file settles a check, the nearest file without evidence is the next agent's task (first in line, a
    note saying to try_compiler); a try_compiler that switches it confirms the check."""
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, _only_with("00401020"))
    agent = net.local_agent("claude-sonnet-5-5-1")[0]
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    # #260: an agent has to take it, so it waits (the app isn't checking anything); "checking" made the panel spin
    assert check["status"] == "waiting" and check["said"].startswith("waiting: _func_00401010 in src/auto/text_00401010")
    assert net.compiler_answer("p")["checking"] is False
    assert net.cfg(net.project_row("p"))["priority"] == ["_func_00401010"]
    note = net.store.one("SELECT text FROM notes WHERE function_id=?", net._function("_func_00401010", "p")["id"])
    assert 'try_compiler("_func_00401010", "MSVC/7.1")' in note["text"]
    net.filecompilers.tried("p", "src/auto/text_00401010.cpp", "MSVC/7.1")  # (what try_compiler's switch says)
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "confirmed" and switched == [([[0x401010, 0x401030]], "MSVC/7.1")]
    assert net.cfg(net.project_row("p"))["priority"] == []


def test_file_range_check_picks_smallest_function_and_skips_huge_ones(tmp_path, monkeypatch):
    """#418: a file range check stars the smallest open function within MAX_TASK_INSNS rather than an arbitrary huge
    one, and falls back to the other side when the nearest file only has huge open functions."""
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, _only_with("00401020"))
    with net.store.tx() as db:
        db.execute("UPDATE functions SET n_insns=1200 WHERE name='_func_00401010'")
        db.execute("UPDATE functions SET n_insns=30 WHERE name='_func_00401030'")
    agent = net.local_agent("claude-sonnet-5-5-1")[0]
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and net.cfg(net.project_row("p"))["priority"] == ["_func_00401030"]
    assert "_func_00401030" in check["said"]

    with net.store.tx() as db:
        db.execute("UPDATE functions SET n_insns=1200 WHERE name='_func_00401030'")
    net.set_priority("p", "_func_00401030", False)
    net._update_cfg("p", lambda cfg: cfg.update(file_checks=[], suggestions=[]))
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and net.cfg(net.project_row("p"))["priority"] == []
    assert "too large" in check["said"]

    with net.store.tx() as db:
        db.execute("UPDATE functions SET n_insns=NULL WHERE name IN ('_func_00401010', '_func_00401030')")
    net._update_cfg("p", lambda cfg: cfg.update(file_checks=[], suggestions=[]))
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and net.cfg(net.project_row("p"))["priority"] == []
    assert "too large" in check["said"]


def test_a_file_check_left_checking_does_not_spin_after_a_restart(tmp_path, monkeypatch):
    """#260: a PC project's check saved as "checking" by an older version kept the Settings panel saying "checking…"
    after a restart. A fresh network over the same database answers that it isn't checking, and saves it as waiting
    with a reason."""
    from decompnet.app.engine import RomNetwork

    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, {})
    stale = {"id": 1, "suggestion": None, "toolchain": "MSVC/7.1", "origin": "src/auto/text_00401020.cpp",
             "spans": [[0x401020, 0x401030]], "status": "checking", "evidence": {}, "tasks": [], "range": None, "t": 0}
    net._update_cfg("p", lambda cfg: cfg.__setitem__("file_checks", [stale]))
    restarted = RomNetwork(tmp_path / "decomp.db", tmp_path / "ws")
    restarted.filecompilers.background = False  # (the survey it starts has no C to build: done before the answer)
    assert restarted.compiler_answer("p")["checking"] is False
    (check,) = restarted.cfg(restarted.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and "restarted" in check["said"]


def test_a_file_check_whose_files_are_gone_waits_with_a_reason(tmp_path, monkeypatch):
    """#260: the early way out of a weigh (the suggested files are no longer in the project) used to leave the check
    as "checking" with no work behind it."""
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, {})
    stale = {"id": 1, "suggestion": None, "toolchain": "MSVC/7.1", "origin": "src/auto/gone.cpp",
             "spans": [[0x900000, 0x900010]], "status": "checking", "evidence": {}, "tasks": [], "range": None, "t": 0}
    net._update_cfg("p", lambda cfg: cfg.__setitem__("file_checks", [stale]))
    net.filecompilers.recheck("p")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and "not in the project" in check["said"]
    assert net.compiler_answer("p")["checking"] is False


def test_a_file_check_that_fails_to_weigh_waits_with_a_reason(tmp_path, monkeypatch):
    """#260: an exception in a weigh was logged and the check stayed "checking" forever."""
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, _only_with("00401020"))
    agent = net.local_agent("claude-sonnet-5-5-1")[0]
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")

    def fail(*args):
        raise RuntimeError("boom")
    monkeypatch.setattr(net.filecompilers, "_weigh", fail)
    net.filecompilers.recheck("p")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and check["said"].startswith("waiting: weighing it failed")


def test_project_mode_messages_name_check_again_and_try_compiler_not_a_match(tmp_path, monkeypatch):
    """#260 review: no match rechecks a file check in project mode. Only the panel's Check again now and an agent's
    try_compiler do, so a failed or restarted check must say so."""
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, _only_with("00401020"))
    agent = net.local_agent("claude-sonnet-5-5-1")[0]
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")

    def fail(*args):
        raise RuntimeError("boom")
    monkeypatch.setattr(net.filecompilers, "_weigh", fail)
    net.filecompilers.recheck("p")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and "next match" not in check["said"]
    assert "Check again now" in check["said"] and "try_compiler" in check["said"]

    stale = dict(check, id=2, status="checking", t=0)
    net._update_cfg("p", lambda cfg: cfg["file_checks"].append(stale))
    net.filecompilers.normalise("p")
    restarted = next(c for c in net.cfg(net.project_row("p"))["file_checks"] if c["id"] == 2)
    assert "restarted" in restarted["said"] and "next match" not in restarted["said"]
    assert "Check again now" in restarted["said"] and "try_compiler" in restarted["said"]


def test_a_file_check_that_fails_keeps_evidence_an_agent_added_while_it_ran(tmp_path, monkeypatch):
    """#260 review: a file check run that fails used to save its early copy over evidence try_compiler added while the
    run was waiting. Only the stored check's status and reason change now."""
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, _only_with("00401020"))
    agent = net.local_agent("claude-sonnet-5-5-1")[0]
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")

    def fail_after_a_try(slug, c):
        with monkeypatch.context() as patch:
            patch.setattr(net.filecompilers, "recheck", lambda *a, **k: None)  # (would wait on this run's own lock)
            net.filecompilers.tried("p", "src/auto/text_00401030.cpp", "MSVC/7.1")
        raise RuntimeError("boom")
    monkeypatch.setattr(net.filecompilers, "_weigh", fail_after_a_try)
    net.filecompilers.recheck("p")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["evidence"]["src/auto/text_00401030.cpp"] == "confirmed"
    assert check["status"] == "waiting" and check["said"].startswith("waiting: weighing it failed")


def test_a_new_file_check_is_not_said_to_have_restarted_before_its_recheck(tmp_path, monkeypatch):
    """#260 review: propose() saves a check as "checking" a moment before recheck() marks the project running. A
    normalise() between the two must not call the brand-new check a restart."""
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, _only_with("00401020"))
    monkeypatch.setattr(net.filecompilers, "recheck", lambda *a, **k: None)  # (the panel asks before the recheck starts)
    agent = net.local_agent("claude-sonnet-5-5-1")[0]
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "checking"
    assert net.filecompilers.normalise("p") == 0
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "checking" and "restarted" not in check.get("said", "")


def test_a_file_check_whose_run_cannot_start_undoes_its_working_mark(tmp_path, monkeypatch):
    """#260 review: threading.Thread.start() can fail ("can't start new thread"), and then the run's finally never
    gives the count back: working() stayed true and the panel said "checking…" forever."""
    import threading

    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, {})
    net._update_cfg("p", lambda cfg: cfg.__setitem__("file_checks", [
        {"id": 1, "suggestion": None, "toolchain": "MSVC/7.1", "origin": "src/auto/text_00401020.cpp",
         "spans": [[0x401020, 0x401030]], "status": "checking", "evidence": {}, "tasks": [], "range": None, "t": 0}]))
    net.filecompilers.background = True

    def cannot_start(_thread):
        raise RuntimeError("can't start new thread")
    monkeypatch.setattr(threading.Thread, "start", cannot_start)
    net.filecompilers.recheck("p")
    assert net.filecompilers.working("p") is False
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and "could not start" in check["said"]
    assert "Check again now" in check["said"] and "try_compiler" in check["said"]


def test_a_file_check_with_nothing_left_to_test_names_try_compiler_not_a_match(tmp_path, monkeypatch):
    """#260 review: in project mode no match rechecks a file check, so an unsettled one with no task left says what
    really moves it."""
    scores = {}
    for start in (0x401000, 0x401010, 0x401020, 0x401030, 0x401040):
        source, name = f"{start:08X}", f"_func_{start:08X}"
        scores[(source, "MSVC/7.1")] = ({name: 100.0}, {name: 100.0})  # matches with both: neutral
    net, root, switched = _file_compiler_project(tmp_path, monkeypatch, scores)
    agent = net.local_agent("claude-sonnet-5-5-1")[0]
    net.suggest(agent, "p", "7.1 built these", compiler="MSVC/7.1", ranges="0x401020-0x401030")
    (check,) = net.cfg(net.project_row("p"))["file_checks"]
    assert check["status"] == "waiting" and "try_compiler" in check["said"]
    assert "next matches" not in check["said"]


@needs_tools
def test_a_file_built_with_another_visual_cpp_keeps_its_own_and_says_which_matches_need_it(pc):
    """The survey's and range checks' evidence, built for real: the file holding player_take_damage (matched with
    6.0, otherwise with 7.1) built with 7.1 refutes 7.1 for it, and the file is its own compiler's again after."""
    net, slug = pc
    _demo_matched(net, slug, net.local_agent("pc-agent")[0])  # (player_take_damage matched)
    root = Path(net.project_row(slug)["root"])
    name = next(r["name"] for r in net.store.all("SELECT name FROM functions WHERE project_id=? AND status='matched'",
                                                 net.project_row(slug)["id"]) if f"{_map()['_player_take_damage']:08X}" in r["name"])
    meta = json.loads(net._function(name, slug)["meta"])
    source, name = meta["source"], meta["symbol"]  # (the report's name: the row's can have a ' after it)
    before = scratch_pe.file_compilers(root, "demoquest")
    mine, theirs = net.forks.file_scores(slug, source, "MSVC/7.1")
    assert mine[name] == 100 and theirs.get(name, 0) < 100
    assert net.filecompilers.verdict(slug, source, "MSVC/7.1") == "refuted"
    assert scratch_pe.file_compilers(root, "demoquest") == before
    assert net.forks.file_scores(slug, source, "MSVC/6.0")[0][name] == 100  # (built with its own again)
    # the demo's Rich header names 6.0 only, and the file built with 7.1 is 6.0's again: nothing else to try
    assert "the survey has no other compiler to try" in net.compiler_map_text(slug)


def test_a_pc_project_is_reimported_with_a_new_analysis_and_keeps_its_matches(tmp_path, monkeypatch):
    """Reimport for PC (Settings): Ghidra again, read by the newest rules; a function the old analysis merged is two
    now, each in the source file that held its code, the matched function keeps its extent whatever the new analysis
    says there, the code still rebuilds byte for byte; another program is refused."""
    net, root = _registered(tmp_path, monkeypatch, MERGED, MERGED_ROWS)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE name='_func_00401030'")
    rows = [_row(0x401000, 0x401009), _row(0x401009, 0x401012), _row(0x401020, 0x401030), _row(0x401030, 0x401033)]
    monkeypatch.setattr(ghidra, "functions", lambda program, timeout=3600: rows)
    with pytest.raises(NetworkError, match="isn't this project's program"):
        net.forks.reimport("p", ROOT / "README.md")
    # a Ghidra that isn't installed, or not usable (a Mac's without its decompiler: toolchains._unbuilt), is installed
    # first, as for an import: a reimport analysed with it, and named every function with no calling convention
    installed, ensure, ensured = toolchains.installed, toolchains.ensure, []
    monkeypatch.setattr(ghidra, "available", lambda: False)
    monkeypatch.setattr(ghidra, "java_home", lambda: None)
    # (each passes on whatever else it's given: installed() also takes vm= (#197), and the project's indexing thread
    # calls it so; a stand-in that didn't take it raised there, and pytest only warned)
    monkeypatch.setattr(toolchains, "installed",
                        lambda tid, *args, **kw: None if tid == "ghidra" else installed(tid, *args, **kw))
    monkeypatch.setattr(toolchains, "ensure",
                        lambda tid, *args, **kw: ensured.append(tid) if tid == "ghidra" else ensure(tid, *args, **kw))
    said = net.forks.reimport("p", root / "orig" / "game.exe", log=lambda *_: None)
    assert ensured == ["ghidra"]
    assert said["said"] == "4 functions (it had 3), 2 of them new or with another extent; its 1 matched functions kept"
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert {u: [(f["name"], f["size"]) for f in fns] for u, fns in units.items()} == {
        "text_00401000": [("_func_00401000", 9), ("_func_00401009", 0x17)], "text_00401020": [("_func_00401020", 0x10)],
        "text_00401030": [("_func_00401030", 9)]}
    assert json.loads((root / ".decomp.wtf.json").read_text())["rebuild"]["identical"]
    assert said["functions"] == 4 and "Analyse the game again" in subprocess.run(
        ["git", "log", "--format=%s"], cwd=root, capture_output=True, text=True).stdout
    assert net.forks.overview("p")["reimports"]
    assert net.forks.reimport("p", root / "orig" / "game.exe", log=lambda *_: None)["said"].startswith("the new analysis "
                                                                                                    "changed nothing")


def test_a_pc_projects_header_names_its_visual_cpp_not_codewarrior(tmp_path, monkeypatch):
    """The project header's compiler chip read "CodeWarrior MSVC/14.16": the GUI put CodeWarrior before any compiler
    id, from when every project started from scratch was a GameCube, Wii or DS one. The overview names it now, as
    Settings does: the compiler the project builds with now, else the one it was started with."""
    from decompnet.app.forkengine import ForkEngine

    net, root = _registered(tmp_path, monkeypatch, PROGRAM, ROWS)
    proj, _, cfg = net.forks.get("p")
    net.forks._save_cfg(proj, {**cfg, "compiler": "MSVC/14.16"})
    ov = net.overview("p")  # (a project made before file_compilers.json: Settings has no compiler for it)
    assert (ov["compiler_name"], ov["compiler_label"]) == ("MSVC/14.16", "Visual C++ 2017 (14.16)")
    scratch_pe.compilers_file(root, "game").write_text("{}")  # its own is .decomp.wtf.json's, 6.0, changed since
    ov = net.overview("p")
    assert ov["compiler_label"] == ov["compiler"]["name"] == "Visual C++ 6.0" and ov["compiler_name"] == "MSVC/14.16"
    monkeypatch.setattr(type(net), "project_missing", lambda self, proj: "its folder isn't there")
    ov = net.overview("p")  # (what the database knows, for a project whose folder is missing)
    assert ov["missing"] and ov["compiler_label"] == "Visual C++ 2017 (14.16)"
    # GameCube, Wii and DS projects keep what their header said: their consoles name their CodeWarriors so
    assert ForkEngine._compiler_label({"compiler": "GC/1.3.2"}, {}) == "CodeWarrior GC/1.3.2"
    assert ForkEngine._compiler_label({"compiler": "DS/2.0/sp1p5"}, {}) == "CodeWarrior for DS 2.0/sp1p5"
    assert ForkEngine._compiler_label({}, {}) == ""


def test_a_pc_projects_header_names_a_copy_of_the_users_own_by_its_visual_cpp_product(tmp_path, monkeypatch):
    """The header shows the kit's name for a copy (consoles.compiler_name), which named it by its compiler's file
    version: "your Visual C++ 14.0.50727.42" for a 2005. It says the product now, as Setup and the import do.
    (The copy is the kit's directly, not set up in a toolchains folder of this test's own: a registered project's
    indexer measures it with objdiff from the usual one.)"""
    copy = make_vc(tmp_path / "vc", "14.0.50727.42")
    monkeypatch.setattr(kits, "folders", lambda kid: [copy] if kid == "visualcpp" else [])
    net, root = _registered(tmp_path, monkeypatch, PROGRAM, ROWS)
    proj, _, cfg = net.forks.get("p")
    net.forks._save_cfg(proj, {**cfg, "compiler": "MSVC/own-14.0.50727"})
    said = "your Visual C++ 2005 (14.0.50727.42)"
    ov = net.overview("p")  # (a project made before file_compilers.json: the one it was started with)
    assert (ov["compiler_name"], ov["compiler_label"]) == ("MSVC/own-14.0.50727", said)
    scratch_pe.compilers_file(root, "game").write_text(json.dumps({"": "own-14.0.50727"}))  # the one Settings names
    ov = net.overview("p")
    assert ov["compiler_label"] == ov["compiler"]["name"] == said and "MSVC/own-14.0.50727" in ov["compilers"]


# ---------------------------------------------------------------------------------------------------- the game's DLLs
YEAR = 365 * 24 * 3600
BUILT = 1_017_000_000  # (2002: a build's time)


def _tiny_program(code: bytes, base: int, *, dll: bool = True, timestamp: int = BUILT, exports: dict | None = None,
                  relocs: tuple[int, ...] = (), stripped: bool = False) -> bytes:
    """A 32-bit Windows program (a DLL by default) whose .text, at base + 0x1000, is `code`; its export table
    (`exports`: offset in .text -> name, or a forwarder's "dll.name" as the value of a negative offset) and base
    relocations (`relocs`: offsets in .text of the addresses in it) in sections of their own."""
    text_rva, edata_rva, reloc_rva, raw = 0x1000, 0x2000, 0x3000, 0x200
    edata = bytearray(40)
    named = sorted((exports or {}).items(), key=lambda kv: kv[1])
    functions = edata_rva + 40
    names_at = functions + 4 * len(named)
    ordinals = names_at + 4 * len(named)
    strings = ordinals + 2 * len(named)
    struct.pack_into("<IIHHIIIIIII", edata, 0, 0, 0, 0, 0, 0, 1, len(named), len(named), functions, names_at, ordinals)
    table, pointers, numbers, text = bytearray(), bytearray(), bytearray(), bytearray()
    for k, (offset, name) in enumerate(named):
        name, forward = (name, None) if offset >= 0 else (name.split(".")[1], name)
        target = text_rva + offset if forward is None else strings + len(text)
        if forward is not None:
            text += forward.encode() + b"\0"
        table += struct.pack("<I", target)
        numbers += struct.pack("<H", k)
        pointers += struct.pack("<I", strings + len(text))
        text += name.encode() + b"\0"
    edata += table + pointers + numbers + text
    block = struct.pack("<II", text_rva, 8 + 2 * len(relocs) + 2 * (len(relocs) % 2)) + b"".join(
        struct.pack("<H", 0x3000 | r) for r in relocs) + b"\0\0" * (len(relocs) % 2)
    bodies = [code, bytes(edata), block]
    head = bytearray(raw)
    head[:2], head[0x3C:0x40] = b"MZ", struct.pack("<I", 0x40)
    flags = 0x0102 | (0x2000 if dll else 0) | (0x0001 if stripped else 0)
    struct.pack_into("<4sHHIIIHH", head, 0x40, b"PE\0\0", 0x14C, 3, timestamp, 0, 0, 0xE0, flags)
    opt = 0x58
    struct.pack_into("<H", head, opt, 0x10B)
    struct.pack_into("<I", head, opt + 16, text_rva)
    struct.pack_into("<I", head, opt + 28, base)
    struct.pack_into("<I", head, opt + 56, 0x4000)
    struct.pack_into("<II", head, opt + 96, edata_rva if named else 0, len(edata) if named else 0)
    struct.pack_into("<II", head, opt + 136, reloc_rva if relocs else 0, len(block) if relocs else 0)
    out, at = bytearray(), raw
    for k, (name, rva, body, kind) in enumerate(zip((b".text", b".edata", b".reloc"), (text_rva, edata_rva, reloc_rva),
                                                   bodies, (0x60000020, 0x40000040, 0x42000040))):
        size = -(-len(body) // raw) * raw
        struct.pack_into("<8sIIIIIIHHI", head, opt + 0xE0 + 40 * k, name, len(body), rva, size, at, 0, 0, 0, 0, kind)
        out += body.ljust(size, b"\0")
        at += size
    return bytes(head) + bytes(out)


# 0x10001000 reads the word at 0x10001010 (its own data: mov eax, [0x10001010]; ret), 0x10001010 returns the address
# of 0x10001000 (mov eax, 0x10001000; ret): both relocated, so moving the DLL changes both
DLL_CODE = bytes.fromhex("a110100010c3").ljust(0x10, b"\x90") + bytes.fromhex("b800100010c3").ljust(0x10, b"\x90")
DLL_RELOCS = (0x1, 0x11)


def _game_folder(tmp_path: Path) -> Path:
    """A game's folder: its program, two DLLs of its own that both want 0x10000000, and the others' DLLs games carry."""
    top = tmp_path / "game"
    (top / "data").mkdir(parents=True)
    exe = _tiny_program(bytes.fromhex("33c0c3"), 0x400000, dll=False)
    (top / "game.exe").write_bytes(exe)
    engine = _tiny_program(DLL_CODE, 0x10000000, exports={0: "_Engine_Init@4", 0x10: "Engine_Data"}, relocs=DLL_RELOCS)
    (top / "engine.dll").write_bytes(engine)
    (top / "data" / "logic.dll").write_bytes(_tiny_program(DLL_CODE, 0x10000000, exports={0: "Engine_Init"},
                                                           relocs=DLL_RELOCS))
    for name in ("msvcr71.dll", "d3d8.dll", "binkw32.dll", "avcodec-53.dll", "drvmgt.dll", "widescreen.asi"):
        (top / name).write_bytes(engine)
    (top / "patch.dll").write_bytes(_tiny_program(DLL_CODE, 0x10000000, relocs=DLL_RELOCS, timestamp=BUILT + 3 * YEAR))
    (top / "fixed.dll").write_bytes(_tiny_program(DLL_CODE, 0x10000000, stripped=True))
    (top / "notes.dll").write_bytes(b"not a program")
    for folder in ("launcher", ".cache", "a/b/c"):  # a program's own folder, a hidden one, one too deep: not looked in
        (top / folder).mkdir(parents=True)
        (top / folder / "hook.dll").write_bytes(engine)
    (top / "launcher" / "launcher.exe").write_bytes(exe)
    return top


def test_the_games_own_dlls_are_found_and_the_others_left_out_with_why(tmp_path):
    """#12: many games keep much of their code in DLLs of their own. The import takes those beside the .exe (its
    folder and two below), each at its own address unless the program or a DLL before it has that one; the C
    runtime, Windows' own names (a wrapper's ddraw.dll), middleware, copy protection, ASI plugins and DLLs built long
    after the program (a mod's) are left out, and the log says which and why."""
    top = _game_folder(tmp_path)
    main = scratch_pe.read_pe((top / "game.exe").read_bytes())
    found, left_out = scratch_pe.find_modules(top / "game.exe", main)
    assert [(m.rel, m.name, hex(m.pe.image_base), hex(m.preferred)) for m in found] == [
        ("engine.dll", "engine", "0x10000000", "0x10000000"), ("data/logic.dll", "logic", "0x10010000", "0x10000000")]
    assert dict(left_out) == {"avcodec-53.dll": scratch_pe.MIDDLEWARE, "binkw32.dll": scratch_pe.MIDDLEWARE,
                              "d3d8.dll": scratch_pe.STAND_IN,
                              "drvmgt.dll": scratch_pe.PROTECTION, "fixed.dll": scratch_pe.NO_ROOM,
                              "msvcr71.dll": scratch_pe.RUNTIME, "notes.dll": scratch_pe.NOT_PROGRAM,
                              "patch.dll": scratch_pe.LATER, "widescreen.asi": scratch_pe.PLUGIN}
    lines = scratch_pe.left_out_lines(left_out)
    assert len(lines) == 8 and any(line.startswith("left out, ASI plugins") and line.endswith("widescreen.asi")
                                   for line in lines)
    # moved as Windows moves it: every address its base relocations name, and its header's base
    logic = found[1].pe
    assert logic.read(0x10011000, 6) == bytes.fromhex("a110100110c3")
    assert logic.read(0x10011010, 6) == bytes.fromhex("b800100110c3")
    assert scratch_pe.rebase(logic.data, 0x10000000) == (top / "data" / "logic.dll").read_bytes()
    # the names it exports, as C names them
    assert scratch_pe.exports(found[0].pe) == {0x10001000: "Engine_Init", 0x10001010: "Engine_Data"}
    # its base relocation table lists the same fields, at the address the project gives it (rebase moves what they
    # hold, not where in the image they are): the DLL's functions refer to each other at that address
    assert found[0].pe.base_relocations == {0x10001001, 0x10001011}
    assert logic.base_relocations == {0x10011001, 0x10011011}
    rows = [_row(0x10011000, 0x10011006), _row(0x10011010, 0x10011016)]
    assert [f.relocs for f in scratch_pe.analyse(logic, rows)] == [
        [(1, scratch_pe.DIR32, "_func_10011010", 0)], [(1, scratch_pe.DIR32, "_func_10011000", 0)]]


# a function at 0x401000 that reads the word at 0x403000, compares eax with the number 0x00402000 (in the image),
# masks with 0x403000's address, and returns the address of a byte inside the function at 0x401020; its base
# relocation table lists the first, third and fourth of these fields (BY_TABLE_RELOCS: offsets in .text)
BY_TABLE = (bytes.fromhex("a100304000") + bytes.fromhex("3d00204000") + bytes.fromhex("2500304000")
            + bytes.fromhex("b821104000c3"))
BY_TABLE_RELOCS = (0x1, 0xB, 0x10)
BY_TABLE_ROWS = [_row(0x401000, 0x401015), _row(0x401020, 0x401023)]


def test_a_program_with_base_relocations_relocates_what_they_list_and_nothing_else(tmp_path):
    """Every DLL and most programs from Visual C++ 2010 on carry a base relocation table, the exact place of every
    absolute address in the image: a displacement or immediate gets a relocation exactly where the table lists it. A
    number that happens to fall in the image (cmp eax, 0x00402000) isn't one any more, so C that writes the number
    matches; an address the guess left out (a mask's, one inside another function's code) is one. Without a table (most
    games before then) the guess from the image's range stays. The game still rebuilds byte for byte."""
    pe = scratch_pe.read_pe(_tiny_program(BY_TABLE.ljust(0x20, b"\x90") + bytes.fromhex("33c0c3"), 0x400000,
                                          dll=False, relocs=BY_TABLE_RELOCS))
    assert pe.base_relocations == {0x401001, 0x40100B, 0x401010}
    found = scratch_pe.analyse(pe, BY_TABLE_ROWS)
    assert found[0].relocs == [(1, scratch_pe.DIR32, "_D_00403000", 0), (0xB, scratch_pe.DIR32, "_D_00403000", 0),
                               (0x10, scratch_pe.DIR32, "_D_00401021", 0)]
    guessed = scratch_pe.read_pe(_tiny_program(BY_TABLE.ljust(0x20, b"\x90") + bytes.fromhex("33c0c3"), 0x400000, dll=False))
    assert guessed.base_relocations is None
    assert scratch_pe.analyse(guessed, BY_TABLE_ROWS)[0].relocs == [(1, scratch_pe.DIR32, "_D_00403000", 0),
                                                                   (6, scratch_pe.DIR32, "_D_00402000", 0)]
    # a program that says it has no relocations though its table is there (/FIXED): the guess again
    stripped = _tiny_program(BY_TABLE.ljust(0x20, b"\x90") + bytes.fromhex("33c0c3"), 0x400000, dll=False,
                             relocs=BY_TABLE_RELOCS, stripped=True)
    assert scratch_pe.read_pe(stripped).base_relocations is None
    # the project of it: rebuilt from its objects, identical to the user's copy
    root = _project(tmp_path, BY_TABLE.ljust(0x20, b"\x90") + bytes.fromhex("33c0c3"), BY_TABLE_ROWS)
    (root / "orig" / "game.exe").write_bytes(pe.data)
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    info.update(sha1=hashlib.sha1(pe.data).hexdigest(),
                units={f"text_{f.addr:08X}": [scratch_pe._entry(pe, f)] for f in found})
    (root / "config" / "game" / "functions.json").write_text(json.dumps(info))
    _delink(root)
    assert scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


def test_a_project_made_before_gets_its_base_relocations_at_reimport(tmp_path):
    """A project made before decompdecomp read base relocation tables has the guessed relocations: Ghidra's functions
    are where they were, but Reimport gives each one that isn't matched the table's, and says so. A matched function
    keeps the ones its C matches with."""
    code = BY_TABLE.ljust(0x20, b"\x90") + bytes.fromhex("33c0c3")
    root = _project(tmp_path, code, BY_TABLE_ROWS)
    pe = scratch_pe.read_pe(_tiny_program(code, 0x400000, dll=False, relocs=BY_TABLE_RELOCS))
    guessed = scratch_pe.read_pe(_tiny_program(code, 0x400000, dll=False))
    (root / "orig" / "game.exe").write_bytes(pe.data)
    path = root / "config" / "game" / "functions.json"
    info = json.loads(path.read_text())
    info.update(sha1=hashlib.sha1(pe.data).hexdigest(), units={f"text_{f.addr:08X}": [scratch_pe._entry(pe, f)]
                                                               for f in scratch_pe.analyse(guessed, BY_TABLE_ROWS)})
    path.write_text(json.dumps(info))
    said = scratch_pe.reanalyse_program(root, "game", {"": BY_TABLE_ROWS})
    assert said is not None and "1 with other relocations" in said
    relocs = json.loads(path.read_text())["units"]["text_00401000"][0]["relocs"]
    assert [tuple(r) for r in relocs] == scratch_pe.analyse(pe, BY_TABLE_ROWS)[0].relocs
    # matched: the same project again, the guess kept
    path.write_text(json.dumps(info))
    name = info["units"]["text_00401000"][0]["name"]
    assert scratch_pe.reanalyse_program(root, "game", {"": BY_TABLE_ROWS}, keep={name}) is None
    was = info["units"]["text_00401000"][0]["relocs"]
    assert json.loads(path.read_text())["units"]["text_00401000"][0]["relocs"] == was


CUT_SHORT_SAYS = "decompdecomp can't start this program: its headers say more than the file holds"


def test_a_program_whose_headers_run_past_its_end_is_refused_with_a_sentence(tmp_path):
    """A download cut off or a damaged copy (php-src's 133-byte "tiny PE" was one such: its data directories run past
    its end) is refused with a ForkError that says so, not a Python struct.error."""
    whole = _tiny_exe(bytes.fromhex("33c0c3"))
    opt = 0x40 + 24
    directories, sections = opt + 96, opt + 0xE0
    count_too_big = bytearray(whole)
    struct.pack_into("<H", count_too_big, 0x40 + 6, 100)  # a section table of 100 sections, past the end
    optional_too_big = bytearray(whole)
    struct.pack_into("<H", optional_too_big, 0x40 + 20, 0xFFFF)  # an optional header longer than the file
    cuts = {"in its optional header": whole[:opt + 40], "in its data directory table": whole[:directories + 12],
            "in its section table": whole[:sections + 20], "a section count": bytes(count_too_big),
            "an optional header size": bytes(optional_too_big)}
    for what, data in cuts.items():
        game = tmp_path / "game.exe"
        game.write_bytes(data)
        with pytest.raises(ForkError, match=CUT_SHORT_SAYS):
            scratch_pe.game_info(game)
        with pytest.raises(ForkError, match=CUT_SHORT_SAYS):
            scratch_pe.read_pe(data)
        assert scratch_pe.describe(data).damaged, what
    assert not scratch_pe.describe(whole).damaged and scratch_pe.headers_fit(whole)


def test_a_data_directory_or_imports_past_the_end_read_as_none():
    """A directory outside the file reads as (0, 0), like a program without one; an import directory that points past
    the end (its section says more than the file holds) reads as no imports."""
    code = bytes.fromhex("33c0c3").ljust(0x10, b"\x90")
    data = bytearray(_tiny_exe(code))
    opt = 0x40 + 24
    struct.pack_into("<II", data, opt + 0xE0 + 8, 0x1000, 0x1000)  # .text: 0x1000 bytes, though the file has 0x10
    struct.pack_into("<II", data, opt + 96 + 8, 0x1800, 40)  # the import directory, in .text but past the file's end
    pe = scratch_pe.read_pe(bytes(data))
    assert pe.directory(scratch_pe.IMPORTS) == (0x1800, 40) and pe.imports == {} and pe.dlls == []
    assert pe.directory(60) == (0, 0)  # (the table's place is past the end of the file)
    struct.pack_into("<II", data, opt + 96 + 8, 0x7000, 40)  # outside any section
    assert scratch_pe.read_pe(bytes(data)).imports == {}


def test_a_dll_cut_short_is_left_out_and_the_game_still_imports(tmp_path):
    top = tmp_path / "game"
    top.mkdir()
    (top / "game.exe").write_bytes(_tiny_program(bytes.fromhex("33c0c3"), 0x400000, dll=False))
    engine = _tiny_program(DLL_CODE, 0x10000000, relocs=DLL_RELOCS)
    (top / "engine.dll").write_bytes(engine)
    (top / "logic.dll").write_bytes(engine[:0xC0])  # cut in its data directory table
    main = scratch_pe.read_pe((top / "game.exe").read_bytes())
    found, left_out = scratch_pe.find_modules(top / "game.exe", main)
    assert [m.rel for m in found] == ["engine.dll"] and left_out == [("logic.dll", scratch_pe.DAMAGED)]
    assert scratch_pe.left_out_lines(left_out) == [
        "left out, cut short or damaged: their headers say more than the file holds: logic.dll"]


def test_a_dlls_exports_are_named_as_c_and_cpp_write_them():
    for raw, name in (("Init", "Init"), ("_Init@4", "Init"), ("@Mix@8", "Mix"), ("?start@App@@QAEXXZ", "App::start"),
                      ("?start@UI@Game@@QAEXXZ", "Game::UI::start"), ("?init@@YAXXZ", "init"),
                      ("??0App@@QAE@XZ", None), ("?f@?$Vec@H@@QAEXXZ", None), ("Init@@", None)):
        assert scratch_pe.export_name(raw) == name, raw


def test_a_forwarded_export_is_another_dlls_code():
    dll = _tiny_program(DLL_CODE, 0x10000000, exports={0: "Init", -1: "kernel32.Sleep"})
    assert scratch_pe.exports(scratch_pe.read_pe(dll)) == {0x10001000: "Init"}


def test_a_folder_imports_its_biggest_program_decompdecomp_can_start(tmp_path):
    """Pointing at a game's folder: its .exe is the biggest program decompdecomp can start (a launcher or an
    uninstaller is smaller; a tool for another processor, 64-bit ARM, can't start), and the GUI knows a PC game's DLLs
    come with its path, not a dropped file."""
    top = _game_folder(tmp_path)
    (top / "setup.exe").write_bytes(_tiny_program(bytes.fromhex("c3"), 0x400000, dll=False)[:0x400])
    (top / "tool_arm64.exe").write_bytes(_windows_program(machine=0xAA64) + bytes(0x10000))
    assert consoles.game_in(top) == top / "game.exe"
    with pytest.raises(Exception, match="holds no game file"):
        consoles.game_in(top / "data")
    assert consoles.get("pc").describe()["games_in_folders"] and not consoles.get("n64").describe()["games_in_folders"]


def test_importing_a_folder_starts_from_its_program(tmp_path, monkeypatch):
    from decompnet.app.engine import RomNetwork

    top = _game_folder(tmp_path)
    started = []
    monkeypatch.setattr(type(consoles.get("pc")), "import_game", lambda self, net, file, **_: started.append(file) or "s")
    said = []
    net = RomNetwork(tmp_path / "app.db", tmp_path / "work")
    assert net.import_rom(top, confirmed=True, log=said.append) == "s"
    assert started == [top / "game.exe"] and said == ["the game's file in that folder: game.exe"]


def _project_with_dlls(tmp_path: Path) -> Path:
    """A PC project of the game folder's program and its two DLLs, as create writes it (no Ghidra, no compiler), and
    its objects delinked by the project's own tools/delink.py."""
    top = _game_folder(tmp_path)
    root = tmp_path / "proj"
    main = scratch_pe.read_pe((top / "game.exe").read_bytes())
    found, _ = scratch_pe.find_modules(top / "game.exe", main)
    (root / "orig" / "data").mkdir(parents=True)
    shutil.copy(top / "game.exe", root / "orig" / "game.exe")
    units = {"text_00401000": [scratch_pe._entry(main, f) for f in scratch_pe.analyse(main, [_row(0x401000, 0x401003)])]}
    modules = []
    for m in found:
        shutil.copy(m.path, root / "orig" / m.rel)
        base = m.pe.image_base
        fns = scratch_pe.analyse(m.pe, [_row(base + 0x1000, base + 0x1006), _row(base + 0x1010, base + 0x1016)])
        units[f"{m.name}/text_{base + 0x1000:08X}"] = [scratch_pe._entry(m.pe, f) for f in fns]
        modules.append({"name": m.name, "exe": f"orig/{m.rel}", "sha1": hashlib.sha1(m.path.read_bytes()).hexdigest(),
                        "image_base": base, "preferred_base": m.preferred})
    info = {"exe": "orig/game.exe", "sha1": hashlib.sha1((top / "game.exe").read_bytes()).hexdigest(),
            "image_base": 0x400000, "modules": modules, "units": units}
    (root / "config" / "game").mkdir(parents=True)
    (root / "config" / "game" / "functions.json").write_text(json.dumps(info))
    for unit in units:
        (root / "src" / "auto" / f"{unit}.cpp").parent.mkdir(parents=True, exist_ok=True)
        (root / "src" / "auto" / f"{unit}.cpp").write_text('#include "common.h"\n')
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    subprocess.run([sys.executable, "tools/delink.py", "config/game/functions.json", "build/game/target"], cwd=root,
                   check=True)
    return root


def test_a_projects_dlls_are_delinked_at_their_addresses_and_rebuild_byte_for_byte(tmp_path):
    """Each DLL's functions are cut out of it at the address the project gives it (the moved one moved by delink.py
    as by the import), refer to its own code and data by func_/D_<address> (no two programs share one), and the
    rebuild check puts each program's code back together against that program."""
    root = _project_with_dlls(tmp_path)
    info = json.loads((root / "config" / "game" / "functions.json").read_text())
    logic = info["units"]["logic/text_10011000"]
    assert [fn["name"] for fn in logic] == ["_func_10011000", "_func_10011010"]
    assert logic[0]["relocs"] == [[1, scratch_pe.DIR32, "_func_10011010", 0]]
    assert logic[1]["relocs"] == [[1, scratch_pe.DIR32, "_func_10011000", 0]]
    assert (root / "build" / "game" / "target" / "logic" / "text_10011000.obj").is_file()
    result = scratch_pe.check_code(root, "game", log=lambda *_: None)
    assert result["identical"], result
    assert result["detail"].endswith("by program: game.exe 1, engine.dll 2, logic.dll 2")
    # an object delinked from the DLL at its preferred address instead differs: the check reads each program
    coff = _template_tool("delink").coff
    moved = root / "build" / "game" / "target" / "logic" / "text_10011000.obj"
    moved.write_bytes(coff([{**logic[0], "relocs": []}], (root / "orig" / "data" / "logic.dll").read_bytes()))
    assert not scratch_pe.check_code(root, "game", log=lambda *_: None)["identical"]


def test_a_dlls_thunk_for_an_import_the_program_has_too_goes_by_its_address():
    """The .exe and a DLL both call RtlUnwind through a thunk of their own, each analysed as _RtlUnwind@16: one symbol
    for two addresses would rebuild every call to it at one of them (a Visual C++ 6.0 game with a DLL of its own). The
    later program's thunk goes by its address, and its calls with it."""
    F = scratch_pe.Function
    thunk, caller = F(0x10001000, 6, "_RtlUnwind@16"), F(0x10001010, 9, "_func_10001010", [(1, 20, "_RtlUnwind@16", 0)])
    taken = {"_RtlUnwind@16", "_func_00401000"}
    scratch_pe.own_symbols([thunk, caller], taken)
    assert (thunk.name, caller.relocs) == ("_func_10001000@16", [(1, 20, "_func_10001000@16", 0)])
    assert {"_func_10001000@16", "_func_10001010"} <= taken


def test_a_moved_dll_is_rebuilt_at_its_own_address_and_reanalysed_on_its_own(tmp_path):
    """`ninja rebuild` writes each DLL where orig/ has it, back at the address its header prefers, byte for byte the
    user's copy (the project moved it); Reimport analyses each program again by itself: a DLL's new analysis changes
    its functions only, and its new files stay in its folder."""
    root = _project_with_dlls(tmp_path)
    report = _template_tool("rebuild").rebuild(Path("config/game/functions.json"), Path("build/game"), root)
    assert report["identical"] and set(report["programs"]) == {"", "engine", "logic"}
    assert (root / "build" / "game" / "data" / "logic.dll").read_bytes() == (root / "orig" / "data" / "logic.dll").read_bytes()
    assert report["programs"]["logic"]["output"] == "build/game/data/logic.dll"
    before = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    base = 0x10010000
    # Ghidra took logic.dll's two functions for one this time
    said = scratch_pe.reanalyse_program(root, "game", {"logic": [_row(base + 0x1000, base + 0x1016)]})
    assert said == "4 functions (it had 5), 1 of them new or with another extent; its 0 matched functions kept"
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert {u: fns for u, fns in units.items() if not u.startswith("logic/")} == \
        {u: fns for u, fns in before.items() if not u.startswith("logic/")}
    assert [(fn["name"], fn["size"]) for fn in units["logic/text_10011000"]] == [("_func_10011000", 0x16)]
    assert scratch_pe.reanalyse_program(root, "game", {"engine": [_row(0x10001000, 0x10001006),
                                                                  _row(0x10001010, 0x10001016)]}) is None


def test_a_dlls_data_functions_and_files_are_its_own(tmp_path):
    """read_data and the diff's values read the program an address is in; joins stay within one program; a DLL's new
    source file stays in its folder; its classes come from its own RTTI (none here) without failing."""
    root = _project_with_dlls(tmp_path)
    manifest = {"version": "game", "game": {"path": "orig/game.exe"}}
    assert scratch_pe.data_bytes(root, manifest, 0x10011000, 6) == bytes.fromhex("a110100110c3")
    assert scratch_pe.data_bytes(root, manifest, 0x401000, 3) == bytes.fromhex("33c0c3")
    assert "a1 10 10 01 10 c3" in scratch_pe.read_data(root, manifest, "D_10011000", 8)
    with pytest.raises(ForkError, match="or its DLLs"):
        scratch_pe.read_data(root, manifest, "D_20000000", 8)
    # a pointer from a DLL into the .exe, or from the .exe into a DLL, is shown as one
    for program, at, target in (("data/logic.dll", 0x10011008, 0x401000), ("game.exe", 0x401008, 0x10011000)):
        copy = root / "orig" / program
        data = bytearray(copy.read_bytes())
        struct.pack_into("<I", data, 0x200 + 8, target)  # (in .text's padding: its file offset is 0x200)
        copy.write_bytes(bytes(data))
        said = scratch_pe.read_data(root, manifest, f"D_{at:08X}", 4)
        assert f"pointers in it: +0x0 -> 0x{target:08X}" in said, said
    with pytest.raises(ForkError, match="two programs"):
        scratch_pe.join_functions(root, "game", "_func_10001010", "_func_10011000")
    with pytest.raises(ForkError, match="src/auto/logic/"):
        scratch_pe.split_unit(root, "game", "src/auto/logic/text_10011000.cpp", "_func_10011010", "src/auto/b.cpp")
    scratch_pe.split_unit(root, "game", "src/auto/logic/text_10011000.cpp", "_func_10011010", "src/auto/logic/b.cpp")
    assert "logic/b" in json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert scratch_pe.mark_exception_stubs(root, "game") == 0
    from decompnet.consoles.pc import rtti

    assert rtti.for_project(root, manifest).by_vtable == {}
    (root / "orig" / "engine.dll").unlink()  # a DLL not in the project (yet): what reads every program waits
    assert scratch_pe.missing(root, "game") == ["orig/engine.dll"] and scratch_pe.mark_exception_stubs(root, "game") is None


def test_a_dll_changed_in_the_project_is_read_again_without_the_program_changing(tmp_path, monkeypatch):
    """The parsed programs were cached by the .exe's and functions.json's modification times alone, so a DLL rewritten
    in orig/ (the user put another copy of it in the project) went on being read as the old one, in the app until the
    .exe or functions.json changed or it restarted. Every program's file is in the key now, its DLLs' too: a changed
    one is parsed again, and nothing is while none did; a DLL gone is read for, and missed, as it was with nothing
    kept; and the DLLs read are the ones functions.json names now."""
    root = _project_with_dlls(tmp_path)
    manifest = {"version": "game", "game": {"path": "orig/game.exe"}}
    parsed, read_pe = [], scratch_pe.read_pe
    monkeypatch.setattr(scratch_pe, "read_pe", lambda data: parsed.append(1) or read_pe(data))
    loaded, functions_json = [], scratch_pe._functions_json
    monkeypatch.setattr(scratch_pe, "_functions_json", lambda path: loaded.append(1) or functions_json(path))
    exe, config = root / "orig" / "game.exe", root / "config" / "game" / "functions.json"
    engine, logic = root / "orig" / "engine.dll", root / "orig" / "data" / "logic.dll"
    old = time.time() - 60  # (a time nothing this test writes can land on, whatever its file system's clock reads)
    for path in (config, engine, logic):
        os.utime(path, (old, old))
    assert scratch_pe.data_bytes(root, manifest, 0x10011000, 6) == bytes.fromhex("a110100110c3")
    assert scratch_pe.data_bytes(root, manifest, 0x401000, 3) == bytes.fromhex("33c0c3")
    assert len(parsed) == 4  # the .exe and its two DLLs, once (the .exe twice: programs reads it too, as before)
    assert len(loaded) == 1  # (functions.json once: until it changes, the DLLs are the ones the key names)
    assert [Path(path) for path, _ in next(iter(scratch_pe._PROGRAMS))] == [exe, config, engine, logic]
    data = bytearray(logic.read_bytes())
    data[0x200] = 0x33  # the first byte of logic.dll's code at 0x10011000 (its file offset is 0x200)
    logic.write_bytes(bytes(data))
    assert scratch_pe.data_bytes(root, manifest, 0x10011000, 6) == bytes.fromhex("3310100110c3")
    assert "33 10 10 01 10 c3" in scratch_pe.read_data(root, manifest, "D_10011000", 8)
    assert len(parsed) == 8 and len(scratch_pe._PROGRAMS) == 1  # (parsed again, once)
    engine.unlink()
    assert scratch_pe.data_bytes(root, manifest, 0x10011000, 6) is None
    with pytest.raises(OSError):
        scratch_pe.read_data(root, manifest, "D_10011000", 8)
    assert len(parsed) == 10  # (each read the .exe, then looked for engine.dll and stopped: nothing is kept)
    info = json.loads(config.read_text())
    info["modules"] = [m for m in info["modules"] if m["name"] != "engine"]
    config.write_text(json.dumps(info))
    assert scratch_pe.data_bytes(root, manifest, 0x10011000, 6) == bytes.fromhex("3310100110c3")
    assert len(parsed) == 13  # (the .exe twice and logic.dll: what functions.json names now)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows' st_ctime is the file's creation time, which a rewrite "
                    "keeps; the time a file last changed, which nothing can set back, isn't in os.stat there")
def test_a_dll_copied_in_with_the_old_ones_modification_time_is_read_again(tmp_path):
    """A copy can keep its source's modification time (cp -p, rsync -t, a Finder copy), so a DLL put in orig/ in place
    of one with the same time and size went on being read as the old one. The key has the status-change time too,
    which every write moves and nothing sets back."""
    root = _project_with_dlls(tmp_path)
    manifest = {"version": "game", "game": {"path": "orig/game.exe"}}
    logic = root / "orig" / "data" / "logic.dll"
    assert scratch_pe.data_bytes(root, manifest, 0x10011000, 6) == bytes.fromhex("a110100110c3")
    before = logic.stat()
    data = bytearray(logic.read_bytes())
    data[0x200] = 0x33  # the first byte of logic.dll's code at 0x10011000 (its file offset is 0x200)
    logic.write_bytes(bytes(data))
    os.utime(logic, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert (logic.stat().st_mtime_ns, logic.stat().st_size) == (before.st_mtime_ns, before.st_size)
    assert scratch_pe.data_bytes(root, manifest, 0x10011000, 6) == bytes.fromhex("3310100110c3")


@needs_tools
@pytest.mark.skipif(toolchains.installed("msvc2005") is None, reason="the demo's DLL is built with Visual C++ 2010 SP1")
def test_a_game_folder_brings_its_dll_and_agents_match_the_dlls_functions(tmp_path):
    """Demo Quest with a DLL of its own (build.py dll), imported from its folder: the DLL is analysed at its own
    address (moved, as the program has that one), its exports name its functions, its files build with the Visual
    C++ that built it (2010 SP1; the program: 6.0), the rebuild check passes for each program, and an agent matches
    a DLL function written under the name the DLL exports it by."""
    from decompnet.app.engine import RomNetwork

    folder = DEMO / "build" / "dll"
    if not (folder / "demoquest.dll").exists():
        subprocess.run([sys.executable, str(DEMO / "build.py"), "dll"], check=True)
    said = []
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(folder, confirmed=True, log=said.append)
    ov = net.overview(slug)
    assert ov["ready"] and ov["rebuild"]["identical"], ov["rebuild"]
    assert re.search(r"by program: demoquest\.exe \d+, demoquest\.dll \d+$", ov["rebuild"]["detail"])
    assert any("the game's own DLLs beside demoquest.exe: demoquest.dll" in line for line in said)
    assert any("moved by its base relocations" in line for line in said)
    root = Path(net.project_row(slug)["root"])
    info = json.loads((root / "config" / "demoquest" / "functions.json").read_text())
    (dll,) = info["modules"]
    assert dll["preferred_base"] == 0x400000 and dll["image_base"] > 0x400000
    clamp = next(key for key, real in info["names"].items() if real == "clamp_s32")
    assert int(clamp[5:], 16) > dll["image_base"]
    dll_units = [unit for unit in info["units"] if int(unit[-8:], 16) >= dll["image_base"]]
    assert dll_units and all(unit.startswith("demoquest/") for unit in dll_units)
    assert scratch_pe.file_compilers(root, "demoquest") == {f"src/auto/{unit}.cpp": "10.0SP1" for unit in dll_units}
    agent, _ = net.local_agent("pc-agent")
    header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
    assert net.forks.edit_file(agent, slug, "include/common.h", "", header, "the game's types").startswith("✅")
    symbol = next(fn["name"] for fns in info["units"].values() for fn in fns if fn["name"].endswith(clamp))
    res = net.attempt(agent, symbol, csource.get(GAME.read_text(), "clamp_s32"), slug)
    assert res["matched"], res["text"]


def test_a_dll_is_told_by_its_header_and_its_folder_named_by_its_file(tmp_path):
    dll, exe = _tiny_program(DLL_CODE, 0x10000000), _tiny_program(DLL_CODE, 0x10000000, dll=False, stripped=True)
    assert scratch_pe.is_dll(dll) and not scratch_pe.is_dll(exe) and not scratch_pe.is_dll(b"not a program")
    pc = consoles.get("pc")
    assert (pc.upload_name(dll), pc.upload_name(exe)) == ("game.dll", "game.exe")
    # agents may not write in a folder named config or tools (forks/project.py): such a DLL's files were out of reach
    names = {f"{stem}.dll": scratch_pe.module_name(Path(f"{stem}.dll")) for stem in ("My-Engine 2", "config", "---")}
    assert names == {"My-Engine 2.dll": "my_engine_2", "config.dll": "config_", "---.dll": "dll"}
    for name in names.values():
        ForkProject(tmp_path).safe_path(f"src/auto/{name}/text_10001000.cpp", write=True)
    (tmp_path / "config.dll").write_bytes(dll)
    found, _ = scratch_pe.find_modules(tmp_path / "game.exe", scratch_pe.read_pe(_tiny_exe(b"\xc3")))
    assert [m.name for m in found] == ["config_"]  # (beside an .exe too)


def test_a_project_of_a_dll_rebuilds_it_and_reads_a_new_analysis_into_its_folder(tmp_path):
    dll = _tiny_program(DLL_CODE, 0x10000000, relocs=DLL_RELOCS)
    rows = [_row(0x10001000, 0x10001006), _row(0x10001010, 0x10001016)]
    root = _project(tmp_path, b"", rows[:1], exe=dll, module="engine")
    result = scratch_pe.check_code(root, "game", log=lambda *_: None)
    assert result["identical"], result
    assert (root / "build" / "game" / "game.dll").read_bytes() == dll
    assert json.loads((root / "build" / "game" / "rebuild.json").read_text())["output"] == "build/game/game.dll"
    assert scratch_pe.complete_last_instructions(root, "game") == 0
    # Ghidra took the two functions for one this time: they stay in the DLL's folder
    assert scratch_pe.reanalyse_program(root, "game", {"engine": [_row(0x10001000, 0x10001016)]})
    units = json.loads((root / "config" / "game" / "functions.json").read_text())["units"]
    assert units and all(unit.startswith("engine/") for unit in units)
    (root / "orig" / "game.dll").unlink()
    assert scratch_pe.missing(root, "game") == ["orig/game.dll"]
    # a project made before, or from an .exe, says no "module": its program is the one with no folder
    assert _template_tool("delink").programs({"exe": "orig/game.exe", "sha1": "x"}) == {"": ("orig/game.exe", "x", None)}


def test_a_dll_starts_a_project_of_its_own_alone_and_named_by_its_exports(tmp_path, monkeypatch):
    """A DLL picked itself was imported as the game's .exe, and again as a DLL beside it, with every other DLL of its
    folder. Without Ghidra or a compiler: the first build only cuts the functions out."""
    dll = _game_folder(tmp_path) / "engine.dll"
    tools = tmp_path / "toolchains"
    (tools / "6.0").mkdir(parents=True)
    monkeypatch.setattr(toolchains, "installed", lambda *_, **__: {})
    monkeypatch.setattr(toolchains, "path", lambda *_, **__: tools)
    monkeypatch.setattr(toolchains, "runtime_error", lambda *_: None)
    monkeypatch.setattr(scratch_pe, "ensure_ghidra", lambda log: None)
    analysed = []
    # (Ghidra gives an exported function its export's name)
    monkeypatch.setattr(ghidra, "functions", lambda program: analysed.append(program) or [
        {**_row(0x10001000, 0x10001006), "name": "Engine_Init", "source": "IMPORTED"}, _row(0x10001010, 0x10001016)])

    def build(cmd, root, *_):
        if cmd[0] == "ninja":
            subprocess.run([sys.executable, "tools/delink.py", "config/engine/functions.json", "build/engine/target"],
                           cwd=root, check=True)
            (root / "objdiff.json").write_text("{}")
    monkeypatch.setattr(scratch_pe, "_run", build)
    root, said = tmp_path / "project", []
    info = {**scratch_pe.game_info(dll), "compiler": "6.0"}
    scratch_pe.create(root, dll, info=info, args=["--msvc", str(tools)], log=said.append)
    assert analysed == [dll] and "engine.dll is a DLL: this project is for it alone, not for the programs beside it" in said
    config = json.loads((root / "config" / "engine" / "functions.json").read_text())
    assert (config["exe"], config["module"]) == ("orig/engine.dll", "engine") and "modules" not in config
    assert [p.name for p in (root / "orig").iterdir()] == ["engine.dll"]
    # as beside an .exe: the symbol by address, the export's name in "names" (once, with no engine_ in front)
    assert {u: [fn["name"] for fn in fns] for u, fns in config["units"].items()} == {
        "engine/text_10001000": ["_func_10001000", "_func_10001010"]}
    assert config["names"] == {"func_10001000": "Engine_Init", "func_10001010": "Engine_Data"}
    assert (root / "src" / "auto" / "engine" / "text_10001000.cpp").is_file()
    manifest = json.loads((root / ".decomp.wtf.json").read_text())
    assert manifest["game"]["path"] == "orig/engine.dll" and manifest["game"]["what"].endswith("(.dll)")
    assert manifest["rebuild"]["identical"]
    assert "`orig/engine.dll`" in (readme := (root / "README.md").read_text()) and ".exe" not in readme


@needs_tools
@pytest.mark.skipif(toolchains.installed("msvc2005") is None, reason="the demo's DLL is built with Visual C++ 2010 SP1")
def test_a_dll_imported_alone_matches_and_is_reimported_as_beside_its_program(tmp_path):
    """Demo Quest's DLL (build.py dll) picked itself, its .exe beside it: a project of the DLL alone, its functions
    named by its exports; an agent matches one written under its export's name, and Reimport keeps it all."""
    from decompnet.app.engine import RomNetwork

    dll = DEMO / "build" / "dll" / "demoquest.dll"
    if not dll.exists():
        subprocess.run([sys.executable, str(DEMO / "build.py"), "dll"], check=True)
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(dll, confirmed=True, log=lambda *_: None)
    root = Path(net.project_row(slug)["root"])
    path = root / "config" / "demoquest" / "functions.json"
    text = path.read_text()
    info = json.loads(text)
    assert (info["exe"], info["module"]) == ("orig/demoquest.dll", "demoquest") and "modules" not in info
    assert all(unit.startswith("demoquest/") for unit in info["units"])
    assert {"clamp_s32", "player_take_damage", "entity_default_hp"} <= set(info["names"].values())
    agent, _ = net.local_agent("pc-agent")
    header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
    assert net.forks.edit_file(agent, slug, "include/common.h", "", header, "the game's types").startswith("✅")
    clamp = next(key for key, real in info["names"].items() if real == "clamp_s32")
    symbol = next(fn["name"] for fns in info["units"].values() for fn in fns if fn["name"].endswith(clamp))
    res = net.attempt(agent, symbol, csource.get(GAME.read_text(), "clamp_s32"), slug)
    assert res["matched"], res["text"]
    result = net.forks.check_rom(slug, log=lambda *_: None)
    assert result["identical"], result
    built = json.loads((root / "build" / "demoquest" / "rebuild.json").read_text())
    assert built["output"] == "build/demoquest/demoquest.dll" and built["c"] == [symbol]
    assert net.forks.reimport(slug, dll, log=lambda *_: None)["said"].startswith("the new analysis changed nothing")
    assert path.read_text() == text


def _own_copies(tmp_path, monkeypatch, *builds):
    """The user's Visual C++ copies (homemade stand-ins), set up in Setup."""
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    for i, build in enumerate(builds):
        copy = make_vc(tmp_path / f"vc{i}", build)
        toolchains.install("visualcpp", folder=copy, accept_license=True, log=lambda *_: None)


def test_a_game_of_a_build_no_pack_has_builds_with_the_users_own_visual_cpp(tmp_path, monkeypatch):
    rich_2008 = [(0x84, 30411, 300), (0x91, 30411, 1)]  # a 2008 hotfix build: the packs have SP1 (30729) and RTM
    rich_2019 = [(0x109, 30137, 658), (0x104, 24234, 556), (0x105, 24215, 395), (0x102, 30137, 1)]
    plain = scratch_pe.describe(_windows_program(rich=rich_2008))
    assert plain.own is None and plain.pack_version == "9.0SP1"  # (no copy: today's)
    assert "newer than any decompdecomp has" in " ".join(scratch_pe.describe(_windows_program(rich=rich_2019)).cannot_match())
    _own_copies(tmp_path, monkeypatch, "15.0.30411.1", "15.0.21022.8", "19.29.30137.0")
    exact = scratch_pe.describe(_windows_program(rich=rich_2008))
    assert exact.own.version == "own-15.0.30411" and exact.pack_version == "own-15.0.30411"
    # its own build is the very one: the pack's nearest isn't used, and the game says so
    names = {c[0]: c for c in scratch_pe.program_compilers(_windows_program(rich=rich_2008))}
    assert names["MSVC/own-15.0.30411"][3] is True
    # and it matches as the packs' very build does (game_info's "exact": the import says "it can match"); another
    # build of the version, with the nearest copy, says "much of it" as a pack's nearest does
    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(rich=rich_2008))
    assert scratch_pe.game_info(game)["exact"]
    game.write_bytes(_windows_program(rich=[(0x84, 30500, 300), (0x91, 30500, 1)]))
    assert not scratch_pe.game_info(game)["exact"]
    # the newest 2019 build no pack has: in scope with a copy of its version, or with 2017's as the nearest
    new = scratch_pe.describe(_windows_program(rich=rich_2019))
    assert not new.blockers() and "2012 to 2015" not in " ".join(new.cannot_match())
    assert new.pack_version == "own-19.29.30137" and new.own.runner == "wine"
    # another build of the same version: the nearest copy, never another version's
    near = scratch_pe.describe(_windows_program(rich=[(0x84, 30500, 300), (0x91, 30500, 1)]))
    assert near.own.version == "own-15.0.30411"
    assert scratch_pe.describe(_windows_program(rich=[(0x0B, 8047, 100)])).own is None  # (no 6.0 copy)
    # the console lists the copies' compilers, so a file can be switched to one (try_compiler)
    ids = {c.id for c in consoles.get("pc").compilers}
    assert {"MSVC/own-15.0.30411", "MSVC/own-15.0.21022", "MSVC/own-19.29.30137", "MSVC/9.0"} <= ids


def test_the_import_names_a_copy_of_the_users_own_as_it_names_the_games_compiler(tmp_path, monkeypatch):
    """The import's sentence named one Visual C++ two ways: "it was built with Visual C++ 2008 (9.0, build 30411);
    your Visual C++ 15.0.30411.1 builds it". A copy says its product now, as the game's compiler does."""
    _own_copies(tmp_path, monkeypatch, "15.0.30411.1", "15.0.30729.1", "14.0.50727.42")
    game = tmp_path / "game.exe"

    def why(build, linker=(6, 0)):
        game.write_bytes(_windows_program(rich=[(0x84, build, 300), (0x91, build, 1)] if build else (), linker=linker))
        return scratch_pe.game_info(game)["compiler_why"]

    # a 2008 build the packs don't have: the copy of that very build, else the nearest of its copies
    assert why(30411) == ("it was built with Visual C++ 2008 (9.0, build 30411); your Visual C++ 2008 (15.0.30411.1) "
                          "builds it")
    assert why(30600) == ("it was built with Visual C++ 2008 (9.0, build 30600); the nearest of your copies is your "
                          "Visual C++ 2008 SP1 (15.0.30729.1)")
    # a 2005 game without a Rich header: its linker names the version, and the newest 2005 copy builds it
    assert why(None, linker=(8, 0)) == ("it was built with Visual C++ 2005 (8.0, by its linker's version); your newest "
                                        "copy of it, your Visual C++ 2005 (14.0.50727.42), builds it")


def test_a_2005_service_pack_copy_says_sp1_though_no_rich_header_can(tmp_path, monkeypatch):
    """A Rich header gives 2005's RTM and SP1 one build number (50727), so a game's compiler is named "Visual C++
    2005" and the import says no service pack. A copy's c2.dll has its revision (762 is SP1's): the copy says it."""
    _own_copies(tmp_path, monkeypatch, "14.0.50727.762")
    [own] = kits.compilers(("visualcpp",))
    assert own.name == "your Visual C++ 2005 SP1 (14.0.50727.762)"
    game = tmp_path / "game.exe"
    game.write_bytes(_windows_program(rich=[(0x6E, 50727, 300), (0x78, 50727, 1)]))
    assert scratch_pe.game_info(game)["compiler_why"] == "it was built with Visual C++ 2005 (8.0, build 50727)"
    game.write_bytes(_windows_program(linker=(8, 0)))
    assert scratch_pe.game_info(game)["compiler_why"] == ("it was built with Visual C++ 2005 (8.0, by its linker's "
                                                          "version); your newest copy of it, your Visual C++ 2005 "
                                                          "SP1 (14.0.50727.762), builds it")


def test_configure_names_each_of_two_own_copies_compilers_in_the_ninja_build(tmp_path):
    root = tmp_path / "project"
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    for unit in ("one", "two"):
        (root / "src/auto").mkdir(parents=True, exist_ok=True)
        (root / f"src/auto/{unit}.cpp").write_text("int f(void) { return 1; }\n")
    config = root / "config/TEST/functions.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"exe": "orig/test.exe", "units": {"one": {}, "two": {}}}))
    (root / "include").mkdir()
    a, b = make_vc(tmp_path / "a", "15.0.30411.1"), make_vc(tmp_path / "b", "16.0.30319.1")
    compilers = [c for copy in (a, b) for c in kits.get("visualcpp").compilers(copy)]
    config.with_name("file_compilers.json").write_text(json.dumps({"src/auto/one.cpp": compilers[0].version,
                                                                        "src/auto/two.cpp": compilers[1].version}))
    subprocess.run([sys.executable, str(root / "tools/configure.py"), "TEST",
                    *scratch_pe.own_compiler_args([replace(c, runner="none") for c in compilers])],
                   check=True, capture_output=True, timeout=30, cwd=root)
    ninja = (root / "build.ninja").read_text(encoding="utf-8")
    for c in compilers:
        assert str(c.exe) in ninja and str(c.includes[0]) in ninja
    # a version neither --own nor --msvc names says so without an empty "isn't in" list
    missing = subprocess.run([sys.executable, str(root / "tools/configure.py"), "TEST",
                              *scratch_pe.own_compiler_args([replace(compilers[0], runner="none")])],
                             capture_output=True, text=True, timeout=30, cwd=root)
    assert missing.returncode and (f"Visual C++ {compilers[1].version} isn't in any --msvc folder (none was given)"
                                   in missing.stderr)


@pytest.mark.parametrize("build, version", [
    ("12.0.8168.0", ("6.0", 8168)), ("13.0.9466.0", ("7.0", 9466)), ("13.10.3077.0", ("7.1", 3077)),
    ("14.0.50727.762", ("8.0", 50727)), ("15.0.30729.1", ("9.0", 30729)), ("16.0.40219.1", ("10.0", 40219)),
    ("17.0.61030.0", ("11.0", 61030)), ("18.0.40629.0", ("12.0", 40629)), ("19.0.24215.1", ("14.0", 24215)),
    ("19.16.27023.0", ("14.1", 27023)), ("19.29.30137.0", ("14.2", 30137)),
    ("9.0.2196.0", ("2.0", 2196)), ("10.0.5270.0", ("4.0", 5270)), ("10.10.6038.0", ("4.1", 6038)),
    ("10.20.6166.0", ("4.2", 6166)), ("11.0.7022.0", ("5.0", 7022))])
def test_a_copys_compiler_build_is_read_as_the_rich_header_reads_it(build, version):
    """c2.dll's file version is cl.exe's (the msvc packs' 6.0 to 2010 say 12.0 to 16.0): a copy matches a game's
    Rich header only as its Visual C++ version."""
    assert scratch_pe.rich_version(build) == version


@pytest.mark.parametrize("linker, version", [((2, 50), "2.0"), ((3, 0), "4.0"), ((4, 10), "4.1"), ((4, 20), "4.2"),
                                            ((5, 0), "5.0")])
def test_a_game_without_a_rich_header_names_old_visual_cpp_by_its_linker_and_takes_the_users_copy(
        tmp_path, monkeypatch, linker, version):
    """#137: a game built with Visual C++ 2.x to 5.0 has no Rich header; its linker's version says which. Without the
    user's copy the packs' 6.0 stands in and the message names the copy to set up; with it, that copy builds the game."""
    game = _windows_program(linker=linker)
    plain = scratch_pe.describe(game)
    assert (plain.version, plain.build, plain.own, plain.pack_version) == (version, None, None, "6.0")
    assert version in plain.cannot_match()[0] and plain.blockers() == []
    cl = {"2.0": "9.0.2196.0", "4.0": "10.0.5270.0", "4.1": "10.10.6038.0", "4.2": "10.20.6166.0", "5.0": "11.0.7022.0"}
    _own_copies(tmp_path, monkeypatch, "15.0.30729.1", cl[version], "12.0.8168.0")
    built = scratch_pe.describe(game)
    assert built.own is not None and built.own.build == cl[version] and built.own.runner == "wibo"
    assert built.cannot_match() == [] and built.pack_version == built.own.version
    path = tmp_path / "old.exe"
    path.write_bytes(game)
    why = scratch_pe.game_info(path)["compiler_why"]
    assert "your newest copy of it" in why and "by its linker's version" in why


# ---------------------------------------------------------------------------------------------------- 64-bit programs
X64_BASE = 0x140000000
X64_SWITCH = bytes.fromhex(  # the 64-bit demo's entity_points, at 0x140001000: a switch read through __ImageBase
    "83f906773d4863c1488d15f1efffff8b8c82481000004803caffe133c0c3b80a000000c3b819000000c3b832000000c3b8f4010000c3"
    "b801000000c3b84b000000c3b8ffffffffc31b1000001e100000241000002a10000030100000361000003c100000")


def _tiny_exe64(code: bytes, data: bytes = b"", directories: dict[int, tuple[int, int]] | None = None) -> bytes:
    """A 64-bit Windows program (PE32+) whose .text (at 0x140001000) is `code` and .rdata (at 0x140002000) `data`,
    with these data directories (number -> (address relative to the image base, size))."""
    pe_at, opt_bytes, raw = 0x40, 0xF0, 0x200
    data_at = raw + -(-len(code) // raw) * raw
    head = bytearray(raw)
    head[:2] = b"MZ"
    struct.pack_into("<I", head, 0x3C, pe_at)
    head[pe_at:pe_at + 4] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", head, pe_at + 4, 0x8664, 2, 0, 0, 0, opt_bytes, 0x22)
    opt = pe_at + 24
    struct.pack_into("<H", head, opt, 0x20B)
    struct.pack_into("<I", head, opt + 16, 0x1000)  # entry
    struct.pack_into("<Q", head, opt + 24, X64_BASE)
    struct.pack_into("<I", head, opt + 56, 0x3000)  # image size
    struct.pack_into("<I", head, opt + 108, 16)  # data directories
    for number, (rva, size) in (directories or {}).items():
        struct.pack_into("<II", head, opt + 112 + 8 * number, rva, size)
    struct.pack_into("<8sIIIIIIHHI", head, opt + opt_bytes, b".text", len(code), 0x1000, data_at - raw, raw, 0, 0, 0,
                     0, 0x60000020)
    struct.pack_into("<8sIIIIIIHHI", head, opt + opt_bytes + 40, b".rdata", len(data), 0x2000,
                     -(-len(data) // raw) * raw, data_at, 0, 0, 0, 0, 0x40000040)
    return bytes(head) + code.ljust(data_at - raw, b"\0") + data.ljust(-(-len(data) // raw) * raw, b"\0")


def _x64_program() -> bytes:
    """A small 64-bit program in the shapes x64 games have, its code at 0x140001000:
    - 0x1000 a switch (X64_SWITCH), a leaf function: no .pdata entry
    - 0x1070 a function in two parts, the second chained to the first (.pdata has an entry for each), with C++
      exception data (a FuncInfo) naming two funclets; it calls 0x1000 and stores 5 at 0x140002000
      (`mov dword ptr [rip + x], 5`: REL32_4)
    - 0x1090 and 0x1097 two leaf functions, one right after the other (nothing calls the second)
    - 0x10A0 an import thunk for KERNEL32's Sleep
    - 0x10B0 an unwind funclet (`lea rcx, [rdx+0x48]; jmp <a destructor>`), a leaf: no entry
    - 0x10C0 a catch funclet, which has an entry; it returns where the function goes on (0x1083)"""
    def rel(at: int, size: int, target: int) -> bytes:  # (what follows an instruction's opcode bytes at `at`)
        return struct.pack("<i", target - (at + size))

    t = X64_BASE
    owner = bytes.fromhex("4883ec28e8") + rel(t + 0x1074, 5, t + 0x1000)
    owner += bytes.fromhex("c705") + rel(t + 0x1079, 6, t + 0x2000 - 4) + struct.pack("<I", 5)
    owner += bytes.fromhex("4883c428c3")
    leaves = bytes.fromhex("8b05") + rel(t + 0x1090, 6, t + 0x2000) + b"\xc3" + bytes.fromhex("33c0c3")
    thunk = bytes.fromhex("ff25") + rel(t + 0x10A0, 6, t + 0x2120)
    unwind = bytes.fromhex("488d8a48000000e9") + rel(t + 0x10B7, 5, t + 0x1000)
    catch = bytes.fromhex("4889542410554883ec20488bea488d05") + rel(t + 0x10CD, 7, t + 0x1083)
    catch += bytes.fromhex("4883c4205dc3")
    code = bytearray(b"\xcc" * 0xDA)
    for at, part in ((0, X64_SWITCH), (0x70, owner), (0x90, leaves), (0xA0, thunk), (0xB0, unwind), (0xC0, catch)):
        code[at:at + len(part)] = part
    data = bytearray(0x200)
    put = lambda at, form, *values: struct.pack_into(form, data, at - 0x2000, *values)  # noqa: E731
    put(0x2010, "<BBBBBBxxII", 0x09, 4, 1, 0, 4, 0x42, 0x10A0, 0x2040)  # its unwind info: a handler, the FuncInfo
    put(0x2020, "<BBBBIII", 0x21, 0, 0, 0, 0x1070, 0x1079, 0x2010)  # the second part's: chained to the first
    put(0x2030, "<BBBB", 0x01, 0, 0, 0)  # the catch funclet's
    put(0x2040, "<IiIIIIIiII", 0x19930522, 1, 0x2070, 1, 0x2080, 0, 0, 0x40, 0, 1)  # FuncInfo
    put(0x2070, "<iI", -1, 0x10B0)  # its unwind map: the unwind funclet
    put(0x2080, "<iiiiI", 0, 0, 1, 1, 0x20A0)  # a try block with one catch
    put(0x20A0, "<IIiIi", 0x40, 0, 0, 0x10C0, 0x38)  # the catch: its funclet
    put(0x20C0, "<IIIII", 0x2100, 0, 0, 0x2140, 0x2120)  # KERNEL32.dll's imports: Sleep, and its ordinal 7
    for table in (0x2100, 0x2120):
        put(table, "<QQ", 0x2150, (1 << 63) | 7)
    data[0x140:0x14D] = b"KERNEL32.dll\0"
    data[0x152:0x158] = b"Sleep\0"
    put(0x2180, "<IIIIIIIII", 0x1070, 0x1079, 0x2010, 0x1079, 0x1088, 0x2020, 0x10C0, 0x10DA, 0x2030)  # .pdata
    return _tiny_exe64(bytes(code), bytes(data), {scratch_pe.IMPORTS: (0x20C0, 40),
                                                  scratch_pe.EXCEPTIONS: (0x2180, 36)})


def test_a_64_bit_programs_headers_and_imports_are_read():
    """PE32+: an 8-byte image base at 24 of the optional header, the data directories 16 bytes later than PE32's, and
    import tables of 8-byte entries (an ordinal's flag their top bit). The project's rebuild.py reads them alike."""
    pe = scratch_pe.read_pe(_x64_program())
    assert (pe.x64, pe.image_base, pe.entry) == (True, X64_BASE, X64_BASE + 0x1000)
    assert [(s.name, s.va, s.code) for s in pe.sections] == [(".text", X64_BASE + 0x1000, True),
                                                             (".rdata", X64_BASE + 0x2000, False)]
    assert pe.imports == {X64_BASE + 0x2120: "Sleep", X64_BASE + 0x2128: "KERNEL32_7"} and pe.dlls == ["KERNEL32.dll"]
    assert scratch_pe.describe(_x64_program()).machine == "64-bit (x64)"
    program = _template_tool("rebuild").Program({"units": {}}, _x64_program())
    assert (program.x64, program.base) == (True, X64_BASE)
    assert program.address("__imp_Sleep") == X64_BASE + 0x2120 and program.address("__ImageBase") == X64_BASE


def test_a_64_bit_programs_functions_are_its_pdata_and_the_code_between():
    """.pdata gives each function's extent (a function's second part, chained to its first, joined to it); the leaf
    functions it has no entry for are read between them, one after another; the funclets its C++ exception data
    names are set aside; an import thunk is named after its import. x64's relocations: rip-relative ones (REL32, and
    REL32_4 with an immediate after), __ImageBase and the jump table's addresses relative to it (ADDR32NB)."""
    pe = scratch_pe.read_pe(_x64_program())
    assert scratch_pe.pdata_extents(pe) == [(X64_BASE + 0x1070, X64_BASE + 0x1088),
                                            (X64_BASE + 0x10C0, X64_BASE + 0x10DA)]
    functions = scratch_pe.analyse(pe, [])
    assert [(f.addr - X64_BASE, f.size, f.name) for f in functions] == [
        (0x1000, 0x64, "func_140001000"), (0x1070, 0x18, "func_140001070"), (0x1090, 7, "func_140001090"),
        (0x1097, 3, "func_140001097"), (0x10A0, 6, "Sleep"), (0x10B0, 0xC, "func_1400010B0"),
        (0x10C0, 0x1A, "func_1400010C0")]
    by = {f.addr - X64_BASE: f.relocs for f in functions}
    assert by[0x1070] == [(5, scratch_pe.REL32_64, "func_140001000", 0),
                          (0xB, scratch_pe.REL32_64 + 4, "D_140002000", 0)]
    assert by[0x1090] == [(2, scratch_pe.REL32_64, "D_140002000", 0)]
    assert by[0x10A0] == [(2, scratch_pe.REL32_64, "__imp_Sleep", 0)]
    assert by[0x10C0] == [(0x10, scratch_pe.REL32_64, "D_140001083", 0)]  # (the middle of the function: by address)
    entries = [0x1B, 0x1E, 0x24, 0x2A, 0x30, 0x36, 0x3C]  # the switch's cases
    assert by[0x1000] == [(0xB, scratch_pe.REL32_64, "__ImageBase", 0), (0x12, scratch_pe.ADDR32NB, None, 0x48),
                          *((0x48 + 4 * k, scratch_pe.ADDR32NB, None, case) for k, case in enumerate(entries))]
    assert scratch_pe.funclets_x64(pe) == {X64_BASE + 0x10B0, X64_BASE + 0x10C0}
    assert scratch_pe.exception_stubs(pe, [(f.addr, f.size) for f in functions]) == {X64_BASE + 0x10B0,
                                                                                    X64_BASE + 0x10C0}
    # (Ghidra's pieces: there are none to join, .pdata says where each function ends)
    assert scratch_pe.merge_pieces(pe, functions, log=lambda *_: None) == (functions, {})


def test_an_indexed_operand_with_no_base_is_no_register():
    """A memory operand with an index and no base (`lea eax, [rcx*4 + 7]`, Visual C++ 2017's `x*4 + 7`) has no base
    register for capstone to name: it is no register, not a crash, and reads no table, in a function .pdata lists
    and in one the sweep finds. With a lea's address in rax and rax then used as an index only (`mov ecx, [rax*4]`),
    that address isn't read through: it stays a function's start, as an address taken and never read through does."""
    code = bytes.fromhex("8d048d07000000c3")  # lea eax, [rcx*4 + 7]; ret
    pdata = struct.pack("<III", 0x1000, 0x1000 + len(code), 0x2000)  # (its unwind information at 0x2000: no codes)
    pe = scratch_pe.read_pe(_tiny_exe64(code, bytes.fromhex("01000000") + pdata, {3: (0x2004, len(pdata))}))
    assert scratch_pe.pdata_extents(pe) == [(X64_BASE + 0x1000, X64_BASE + 0x1008)]
    assert [(f.addr - X64_BASE, f.size) for f in scratch_pe.analyse(pe, [])] == [(0x1000, 8)]
    pe = scratch_pe.read_pe(_tiny_exe64(code))  # (no .pdata: the sweep finds it)
    assert [(f.addr - X64_BASE, f.size) for f in scratch_pe.analyse(pe, [])] == [(0x1000, 8)]
    # lea rax, [rip + 9] (0x1010); mov ecx, [rax*4]; ret; int3; ret (at 0x1010)
    pe = scratch_pe.read_pe(_tiny_exe64(bytes.fromhex("488d05090000008b0c8500000000c3ccc3")))
    assert [(f.addr - X64_BASE, f.size) for f in scratch_pe.analyse(pe, [])] == [(0x1000, 0xF), (0x1010, 1)]


def test_the_64_bit_sweep_stops_where_the_loaded_code_ends():
    """Review of #209: the sweep between .pdata's functions ran to the end of .text in the file (SizeOfRawData,
    rounded up to the file alignment), so a prologue's bytes in that padding became a function the loader never maps.
    It stops at VirtualSize: .text 0x20 bytes of 0x200 in the file, a `sub rsp, 0x28; ret` at +0x20."""
    code = bytearray(0x200)
    code[:0x20] = bytes.fromhex("31c0c3").ljust(0x20, b"\xcc")  # xor eax, eax; ret
    code[0x20:0x25] = bytes.fromhex("4883ec28c3")
    exe = bytearray(_tiny_exe64(bytes(code)))
    text = 0x40 + 24 + 0xF0  # (its section header, after the PE header and PE32+'s optional header)
    struct.pack_into("<I", exe, text + 8, 0x20)  # VirtualSize
    pe = scratch_pe.read_pe(bytes(exe))
    assert [(s.vsize, s.size, s.loaded_size) for s in pe.sections[:1]] == [(0x20, 0x200, 0x20)]
    assert [(f.addr - X64_BASE, f.size) for f in scratch_pe.analyse(pe, [])] == [(0x1000, 3)]
    struct.pack_into("<I", exe, text + 8, 0)  # (no VirtualSize: the file's size, and the sweep reads all of it)
    pe = scratch_pe.read_pe(bytes(exe))
    assert pe.sections[0].loaded_size == 0x200
    assert [(f.addr - X64_BASE, f.size) for f in scratch_pe.analyse(pe, [])] == [(0x1000, 3), (0x1020, 5)]


def test_the_32_bit_sweep_stops_where_the_loaded_code_ends():
    """Review of #277: the 32-bit path ran to the end of .text in the file (SizeOfRawData, rounded up to the file
    alignment), so a prologue's bytes in that padding became a function the loader never maps. It stops at
    VirtualSize: .text 0x20 bytes of 0x200 in the file, a `push ebp; mov ebp, esp; pop ebp; ret` at +0x20."""
    code = bytearray(0x200)
    code[:0x20] = bytes.fromhex("31c0c3").ljust(0x20, b"\xcc")  # xor eax, eax; ret
    code[0x20:0x25] = bytes.fromhex("558bec5dc3")
    exe = bytearray(_tiny_exe(bytes(code)))
    text = 0x40 + 24 + 0xE0  # (its section header, after the PE header and PE32's optional header)
    struct.pack_into("<I", exe, text + 8, 0x20)  # VirtualSize
    pe = scratch_pe.read_pe(bytes(exe))
    assert [(s.vsize, s.size, s.loaded_size) for s in pe.sections[:1]] == [(0x20, 0x200, 0x20)]
    assert [(f.addr, f.size) for f in scratch_pe.analyse(pe, [_row(TEXT, TEXT + 3)])] == [(TEXT, 3)]
    struct.pack_into("<I", exe, text + 8, 0)  # (no VirtualSize: the file's size, and the sweep reads all of it)
    pe = scratch_pe.read_pe(bytes(exe))
    assert pe.sections[0].loaded_size == 0x200
    assert [(f.addr, f.size) for f in scratch_pe.analyse(pe, [_row(TEXT, TEXT + 3)])] == \
        [(TEXT, 3), (TEXT + 0x20, 5)]


def test_a_32_bit_ghidra_row_past_the_loaded_code_is_dropped():
    """Review of #302: the thunk table's scan, and the first row looked for before it, ran to the end of .text in the
    file, so `jmp`s in the padding past VirtualSize joined the table, and the padding read as code before the first
    function. Both stop at what the loader maps. A Ghidra row past the loaded end (a 5-byte `jmp` in the padding) was
    a one-byte function; it's dropped, as code the loader never maps. (With such rows dropped, neither bound changes
    what this finds: a table can only run past the loaded end when the loaded code is all thunks and padding, with no
    row left to look before. This test now pins the dropped row; the bounds stay, as on the 64-bit path.)"""
    code = bytearray(0x200)
    code[:0x10] = bytes.fromhex("e92b000000e926000000").ljust(0x10, b"\x90")  # two thunks to +0x30
    for at in range(0x10, 0x2E, 5):  # more of them in the file's padding, past what the loader maps
        code[at:at + 5] = b"\xe9" + struct.pack("<i", 0x30 - at - 5)
    code[0x30:0x33] = bytes.fromhex("31c0c3")  # xor eax, eax; ret
    exe = bytearray(_tiny_exe(bytes(code)))
    text = 0x40 + 24 + 0xE0  # (its section header, after the PE header and PE32's optional header)
    struct.pack_into("<I", exe, text + 8, 0x10)  # VirtualSize
    pe = scratch_pe.read_pe(bytes(exe))
    assert [(s.vsize, s.size, s.loaded_size) for s in pe.sections[:1]] == [(0x10, 0x200, 0x10)]
    assert scratch_pe.analyse(pe, [_row(TEXT + 0x1F, TEXT + 0x24)]) == []


@pytest.mark.parametrize("shape", ["rvas", "offsets", "a constant"])
def test_data_past_a_64_bit_functions_pdata_end_is_not_a_function(shape):
    """A function's .pdata entry can end before data its code reads (code a compiler other than Visual C++ made, or
    hand-written assembly): a table read through the address a lea took, its entries RVAs or offsets from the table
    (a switch), or a constant read through rip. The data isn't a function, and the leaf after it still is one; the
    callback whose address the function takes (lea rcx, [rip + it]) is a function too."""
    def rel(at: int, size: int, target: int) -> bytes:
        return struct.pack("<i", target - (at + size))

    t = X64_BASE
    code = bytes.fromhex("4883ec28488d0d") + rel(t + 0x1004, 7, t + 0x1040)  # sub rsp, 0x28; lea rcx, [callback]
    cases = (0x1000, 0x1004, 0x100B)  # (where its entries point: in the function)
    if shape == "rvas":  # lea rax, [rip + table]; mov eax, [rax + rdx*4]; add rsp, 0x28; ret
        end = 0x101A
        code += bytes.fromhex("488d05") + rel(t + 0x100B, 7, t + end) + bytes.fromhex("8b04904883c428c3")
        data = struct.pack("<3I", *cases)
    elif shape == "offsets":  # lea rcx, [rip + table]; movsxd rax, [rcx + rdx*4]; add rax, rcx; add rsp, 0x28; jmp rax
        end = 0x101F
        code += bytes.fromhex("488d0d") + rel(t + 0x100B, 7, t + end) + bytes.fromhex("486304914801c84883c428ffe0")
        data = struct.pack("<3i", *(c - end for c in cases))
    else:  # mov eax, [rip + constant]; add rsp, 0x28; ret
        end = 0x1016
        code += bytes.fromhex("8b05") + rel(t + 0x100B, 6, t + end) + bytes.fromhex("4883c428c3")
        data = struct.pack("<I", 0x12345678)
    assert len(code) == end - 0x1000
    code = (code + data).ljust(0x30, b"\xcc") + bytes.fromhex("33c0c3")  # 0x1030 a leaf nothing calls
    code = code.ljust(0x40, b"\xcc") + bytes.fromhex("b801000000c3")  # 0x1040 the callback
    unwind = bytes.fromhex("0104010004420000")  # (sub rsp, 0x28)
    pe = scratch_pe.read_pe(_tiny_exe64(code, unwind + struct.pack("<III", 0x1000, end, 0x2000), {3: (0x2008, 12)}))
    functions = scratch_pe.analyse(pe, [])
    assert [(f.addr - t, f.size) for f in functions] == [(0x1000, end - 0x1000), (0x1030, 3), (0x1040, 6)]


def test_a_constant_past_a_64_bit_leaf_with_no_pdata_is_not_a_function():
    """A leaf (no .pdata entry: the sweep finds it) that reads a constant just past its ret: the constant is data, as
    a .pdata function's is, and the function after it starts after it and its padding, not at the constant."""
    code = bytes.fromhex("8b0501000000c3") + struct.pack("<I", 0x12345678)  # mov eax, [rip + 1]; ret; the constant
    code = code.ljust(0x10, b"\xcc") + bytes.fromhex("33c0c3")  # 0x1010 a leaf nothing calls
    functions = scratch_pe.analyse(scratch_pe.read_pe(_tiny_exe64(code)), [])
    assert [(f.addr - X64_BASE, f.size) for f in functions] == [(0x1000, 7), (0x1010, 3)]


def test_a_64_bit_incrementally_linked_programs_thunk_table_is_no_function():
    """A 64-bit program linked incrementally starts its code with a table of `jmp rel32` thunks too: two thunks before
    two .pdata functions are two functions, not four, though Ghidra lists the entry point, one of the thunks."""
    t, jmp = X64_BASE, lambda at, to: b"\xe9" + struct.pack("<i", to - (at + 5))
    code = (jmp(t + 0x1000, t + 0x1010) + jmp(t + 0x1005, t + 0x1020)).ljust(0x10, b"\xcc")
    code += bytes.fromhex("4883ec2833c04883c428c3").ljust(0x10, b"\xcc")  # 0x1010: sub rsp, 0x28; xor eax, eax; ...
    code += bytes.fromhex("4883ec28b8010000004883c428c3")  # 0x1020: sub rsp, 0x28; mov eax, 1; add rsp, 0x28; ret
    unwind = bytes.fromhex("0104010004420000")  # (sub rsp, 0x28)
    pdata = struct.pack("<6I", 0x1010, 0x101B, 0x2000, 0x1020, 0x102E, 0x2000)
    pe = scratch_pe.read_pe(_tiny_exe64(code, unwind + pdata, {scratch_pe.EXCEPTIONS: (0x2008, 24)}))
    entry = {**_row(t + 0x1000, t + 0x1005), "name": "entry", "source": "IMPORTED"}  # (as Ghidra gives it)
    assert [(f.addr - t, f.size) for f in scratch_pe.analyse(pe, [entry])] == [(0x1010, 0xB), (0x1020, 0xE)]


def test_a_64_bit_call_through_an_incrementally_linked_programs_thunk_is_named_after_the_function_too():
    """x64's: a call through one of the thunk table's jumps is named after the function it reaches (its symbol as a
    64-bit program's), and the rebuild sends it to the thunk again, from the delinked function and from C's. A `lea`
    straight to a function (a callback's address) keeps naming that function. (An incrementally linked program takes
    the address through the table too; that is named as data, as before.)"""
    t = X64_BASE
    rel = lambda at, size, target: struct.pack("<i", target - (at + size))  # noqa: E731
    code = (b"\xe9" + rel(t + 0x1000, 5, t + 0x1010) + b"\xe9" + rel(t + 0x1005, 5, t + 0x1020)).ljust(0x10, b"\xcc")
    body_f = bytes.fromhex("4883ec2833c04883c428c3")  # 0x1010: sub rsp, 0x28; xor eax, eax; add rsp, 0x28; ret
    # 0x1020: sub rsp, 0x28; call f's thunk; add rsp, 0x28; ret
    body_g = bytes.fromhex("4883ec28e8") + rel(t + 0x1024, 5, t + 0x1000) + bytes.fromhex("4883c428c3")
    body_h = bytes.fromhex("488d0d") + rel(t + 0x1033, 4, t + 0x1010) + b"\xc3"  # 0x1030: lea rcx, [f]; ret (no .pdata)
    code += body_f.ljust(0x10, b"\xcc") + body_g.ljust(0x10, b"\xcc") + body_h
    unwind = bytes.fromhex("0104010004420000")  # (sub rsp, 0x28)
    pdata = struct.pack("<6I", 0x1010, 0x101B, 0x2000, 0x1020, 0x102E, 0x2000)
    exe = _tiny_exe64(code, unwind + pdata, {scratch_pe.EXCEPTIONS: (0x2008, 24)})
    pe = scratch_pe.read_pe(exe)
    functions = scratch_pe.analyse(pe, [])
    assert [(f.name, f.relocs) for f in functions] == [
        ("func_140001010", []),
        ("func_140001020", [(5, scratch_pe.REL32_64, "func_140001010", 0)]),  # through f's thunk
        ("func_140001030", [(3, scratch_pe.REL32_64, "func_140001010", 0)])]  # f's address
    thunks = {"140001000": "140001010", "140001005": "140001020"}
    assert scratch_pe.thunk_calls({"": pe}, functions) == thunks
    delink, rebuild = _template_tool("delink"), _template_tool("rebuild")
    info = {"machine": "x64", "units": {"text": [scratch_pe._entry(pe, f) for f in functions]}, "thunks": thunks}
    program = rebuild.Program(info, exe)
    placed = rebuild.delinked(program, delink.coff(info["units"]["text"], exe, "x64"))
    assert all(code == pe.read(at, len(code)) for _, at, code in placed)
    sizes = {f.name: f.size for f in functions}

    def compiled(body: bytes, name: str, off: int) -> bytes:  # as C compiles it, its call or lea of f to be filled in
        return _compiled(body[:off] + bytes(4) + body[off + 4:], name, [(off, 2, scratch_pe.REL32_64)],
                         called="func_140001010", machine=0x8664)

    assert rebuild.from_c(program, compiled(body_g, "func_140001020", 5), sizes) == {"func_140001020": body_g}
    assert rebuild.from_c(program, compiled(body_h, "func_140001030", 3), sizes) == {"func_140001030": body_h}
    del info["thunks"]  # (a project made before: C's call through the thunk isn't the game's bytes, as it wasn't)
    program = rebuild.Program(info, exe)
    assert rebuild.from_c(program, compiled(body_g, "func_140001020", 5), sizes) == {}
    assert rebuild.from_c(program, compiled(body_h, "func_140001030", 3), sizes) == {"func_140001030": body_h}


def test_a_load_through_image_base_into_its_own_register_keeps_its_relocation():
    """`mov rax, [rax + rcx*8 + 0x2000]` with __ImageBase in rax reads through it before writing rax: its
    displacement is relative to the image base (ADDR32NB)."""
    lea = bytes.fromhex("488d05") + struct.pack("<i", -0x1007)  # lea rax, [rip + __ImageBase]
    code = lea + bytes.fromhex("488b84c800200000c3")  # mov rax, [rax + rcx*8 + 0x2000]; ret
    (fn,) = scratch_pe.analyse(scratch_pe.read_pe(_tiny_exe64(code, bytes(0x10))), [])
    assert fn.relocs == [(3, scratch_pe.REL32_64, scratch_pe.IMAGE_BASE_SYMBOL, 0),
                         (11, scratch_pe.ADDR32NB, "D_140002000", 0)]


def test_a_64_bit_programs_functions_are_cut_out_as_amd64_objects_and_put_back(tmp_path):
    """tools/delink.py writes a 64-bit game's functions as AMD64 COFF objects (x64's relocation types, an 8-byte
    addend for a 64-bit address), and tools/rebuild.py puts each back from them byte for byte: rip-relative
    addresses from where their instruction ends, ADDR32NB ones relative to the image base."""
    exe = _x64_program()
    pe = scratch_pe.read_pe(exe)
    functions = [scratch_pe._entry(pe, f) for f in scratch_pe.analyse(pe, [])]
    delink, rebuild = _template_tool("delink"), _template_tool("rebuild")
    obj = delink.coff(functions, exe, "x64")
    assert struct.unpack_from("<H", obj)[0] == 0x8664
    info = {"machine": "x64", "units": {"text": functions}}
    program = rebuild.Program(info, exe)
    placed = rebuild.delinked(program, obj)
    assert [(name, at - X64_BASE) for name, at, _ in placed] == [(f["name"], f["addr"] - X64_BASE) for f in functions]
    assert all(code == pe.read(at, len(code)) for _, at, code in placed)
    # a 64-bit address in code (`mov rax, imm64`) keeps its 8 bytes
    code = bytearray(exe)
    mov = bytes.fromhex("48b8") + struct.pack("<Q", X64_BASE + 0x2000) + b"\xc3"
    offset = pe.offset(X64_BASE + 0x1090)
    code[offset:offset + len(mov)] = mov
    pe = scratch_pe.read_pe(bytes(code))
    leaf = next(f for f in scratch_pe.analyse(pe, []) if f.addr == X64_BASE + 0x1090)
    assert leaf.relocs == [(2, scratch_pe.ADDR64, "D_140002000", 0)]
    one = [scratch_pe._entry(pe, leaf)]
    placed = rebuild.delinked(rebuild.Program({"machine": "x64", "units": {"t": one}}, bytes(code)),
                              delink.coff(one, bytes(code), "x64"))
    assert placed[0][2] == pe.read(leaf.addr, leaf.size)


def test_a_64_bit_dll_is_moved_by_its_64_bit_base_relocations():
    """A 64-bit DLL another program has the address of is moved as Windows moves it: its base relocations are DIR64,
    8-byte addresses, and its header's image base is 8 bytes."""
    data = bytearray(0x200)
    struct.pack_into("<Q", data, 0, X64_BASE + 0x2100)  # a pointer
    struct.pack_into("<IIHH", data, 0x80, 0x2000, 12, 0xA000, 0)  # its base relocation: DIR64 at 0x2000 (and padding)
    exe = _tiny_exe64(b"\xc3", bytes(data), {scratch_pe.BASE_RELOCATIONS: (0x2080, 12)})
    moved = scratch_pe.rebase(exe, X64_BASE + 0x10000)
    pe = scratch_pe.read_pe(moved)
    assert pe.image_base == X64_BASE + 0x10000
    assert struct.unpack("<Q", pe.read(pe.image_base + 0x2000, 8))[0] == X64_BASE + 0x10000 + 0x2100


def test_a_64_bit_programs_absolute_addresses_are_its_base_relocations():
    """A 64-bit program's 64-bit absolute addresses (ADDR64) are where its base relocation table lists them (DIR64):
    one that is only a number in the image's range isn't relocated, so C that writes the number matches. Without a
    table the guess from the image's range stays."""
    code = b"".join(b"\x48\xb8" + struct.pack("<Q", value) for value in (X64_BASE + 0x2000, X64_BASE + 0x2008)) + b"\xc3"
    data = bytearray(0x200)
    struct.pack_into("<IIHH", data, 0, 0x1000, 12, 0xA002, 0)  # DIR64 at 0x1002 (and padding)
    pe = scratch_pe.read_pe(_tiny_exe64(code, bytes(data), {scratch_pe.BASE_RELOCATIONS: (0x2000, 12)}))
    assert pe.base_relocations == {X64_BASE + 0x1002}
    assert scratch_pe.analyse(pe, [])[0].relocs == [(2, scratch_pe.ADDR64, "D_140002000", 0)]
    # a block that says it runs past the table's size is broken: nothing past the table is read
    cut = bytearray(data)
    struct.pack_into("<IIHHHH", cut, 0, 0x1000, 16, 0xA002, 0xA00A, 0, 0)
    broken = scratch_pe.read_pe(_tiny_exe64(code, bytes(cut), {scratch_pe.BASE_RELOCATIONS: (0x2000, 12)}))
    assert broken.base_relocations == frozenset()
    guessed = scratch_pe.read_pe(_tiny_exe64(code))
    assert guessed.base_relocations is None
    assert scratch_pe.analyse(guessed, [])[0].relocs == [(2, scratch_pe.ADDR64, "D_140002000", 0),
                                                        (0xC, scratch_pe.ADDR64, "D_140002008", 0)]


def test_a_64_bit_programs_classes_come_from_its_rtti_and_code():
    """x64's RTTI: the Complete Object Locator's signature is 1 and its fields are RVAs (its own RVA last), a type
    descriptor's name is 16 bytes in, and the vtable's slots and the word before it are 8-byte pointers. A
    constructor takes the vtable's address with a lea and stores it (`lea rax, [rip + vtable]; mov [rcx], rax`), and
    the fields come from what its functions do through rcx, the first argument (`this`)."""
    from decompnet import classes, structs
    from decompnet.arch import x86_fields
    from decompnet.consoles.pc import rtti

    t = X64_BASE
    vtable = t + 0x2090
    ctor = bytes.fromhex("488d05") + struct.pack("<i", vtable - (t + 0x1007))
    ctor += bytes.fromhex("488901c7410805000000488bc1c3")
    method = bytes.fromhex("8b4108c3")  # mov eax, [rcx+8]; ret
    code = (ctor.ljust(0x20, b"\xcc") + method).ljust(0x30, b"\xcc")
    data = bytearray(0x100)
    put = lambda at, form, *values: struct.pack_into(form, data, at - 0x2000, *values)  # noqa: E731
    put(0x2000, "<QQ", t + 0x20F0, 0)  # the type descriptor: type_info's vtable, a spare word, its name
    data[0x10:0x1B] = b".?AVTown@@\0"
    put(0x2028, "<IIII", 0, 0, 1, 0x2038)  # the hierarchy: one class, its descriptors' RVAs
    put(0x2038, "<I", 0x2040)
    put(0x2040, "<IIiiiII", 0x2000, 0, 0, -1, 0, 0, 0x2028)
    put(0x2070, "<IIIIII", 1, 0, 0, 0x2000, 0x2028, 0x2070)  # the locator: signature 1, its own RVA last
    put(0x2088, "<QQ", t + 0x2070, t + 0x1020)  # the word before the vtable, its one slot
    pe = scratch_pe.read_pe(_tiny_exe64(code, bytes(data)))
    functions = scratch_pe.analyse(pe, [])
    assert [(f.addr - t, f.relocs) for f in functions] == [(0x1000, [(3, scratch_pe.REL32_64, "D_140002090", 0)]),
                                                           (0x1020, [])]
    found = rtti.recover(pe, {f.addr: f.name for f in functions}, {f.addr: f.relocs for f in functions})
    town = found.by_vtable[vtable]
    assert (found.names[vtable], town.slots, town.ctors, town.width) == ("Town", [t + 0x1020], {t + 0x1000}, 8)
    entries = [{"addr": f.addr, "size": f.size, "name": f.name, "relocs": f.relocs} for f in functions]
    rtti.read_code(scratch_pe.Programs([pe]), entries, found)
    assert {off: f.size for off, f in town.fields.items()} == {8: 4} and town.size_seen() == 0xC
    assert "+0x00: vtable pointer" in classes.describe(town, found, lambda a: found.labels.get(a, hex(a)))
    # the arguments after the first: rdx, r8, r9, and a pointer loaded through one is 8 bytes
    facts = x86_fields.read_facts(t, bytes.fromhex("488b4210 8b4004 c3".replace(" ", "")), [], wide=True)
    assert (((structs.ARGUMENT, 1), 0x10, 8, "") in facts.accesses and
            ((structs.FIELD, (structs.ARGUMENT, 1), 0x10), 4, 4, "") in facts.accesses)


@pytest.mark.skipif(not _wine_ready(), reason="needs Visual C++ 2017 (msvc2015, proprietary) and, off Windows, wine")
def test_the_features_agents_use_work_on_a_64_bit_game(tmp_path):
    """What agents do on a project, on the 64-bit demo, through the engine's own calls: real names for a function
    and a global (the function still matches, and read_data reads the global by its new name, its pointers 8
    bytes), polishing, search_flags, the struct behind the first argument (rcx), the classes listing, twins'
    fingerprints of the AMD64 objects, a reimport that keeps the matches, and a function's end reported by agents."""
    from decompnet.app import twins
    from decompnet.app.engine import RomNetwork

    exe = _x64_demo()
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    slug = net.import_rom(exe, confirmed=True, log=lambda *_: None)
    root = Path(net.project_row(slug)["root"])
    agent, _ = net.local_agent("pc-agent")
    sub = _by_address64()
    code = {s: a for a, s in _x64_code().items()}
    header = (GAME.parent / "game.h").read_text().split("#define NULL ((void *)0)", 1)[1].rsplit("#endif", 1)[0]
    header += "extern s32 g_settings[6];\nextern const char *g_level_names[4];\ns32 level_name_length(s32 level);\n"
    assert net.forks.edit_file(agent, slug, "include/common.h", "", sub(header), "the game's types").startswith("✅")
    source = GAME.read_text() + (DEMO / "pcmain.c").read_text()
    getter, clamp = f"func_{code['settings_get']:08X}", f"func_{code['clamp_s32']:08X}"
    for name, c_name in ((getter, "settings_get"), (clamp, "clamp_s32")):
        res = net.attempt(agent, name, sub(csource.get(source, c_name)), slug)
        assert res["matched"], res["text"]
    settings = f"D_{_map(X64_BUILD / 'symbols.map')['g_settings']:08X}"
    assert net.rename_symbol(agent, slug, settings, "g_settings").startswith("✅")
    assert net.rename_symbol(agent, slug, getter, "settings_get").startswith("✅")
    assert net._function("settings_get", slug)["status"] == "matched"
    assert net.forks.read_data(agent, slug, "g_settings", 24).startswith(f"g_settings = {settings} (")
    names = net.forks.read_data(agent, slug, f"D_{_map(X64_BUILD / 'symbols.map')['g_level_names']:08X}", 32)
    assert "pointers in it: +0x0 -> 0x1400020" in names and "+0x8 -> 0x1400020" in names  # (8-byte pointers)
    polished = sub(csource.get(source, "clamp_s32")).strip() + "\n"
    assert "readable now" in net.readability.submit(agent, slug, clamp, "// Keeps v within lo and hi.\n" + polished)
    assert "// Keeps v within lo and hi." in "".join(p.read_text() for p in (root / "src").rglob("*.cpp"))
    flags = net.forks.search_flags(agent, slug, f"func_{code['entity_points']:08X}",
                                   source=sub(csource.get(source, "entity_points")))
    assert "nothing to change" in flags and "other names than the original" not in flags, flags  # (labels: local)
    physics = f"func_{code['entity_update_physics']:08X}"
    assert "s32 unk_04" in net.guess_struct(slug, physics, "arg0")  # (rcx: arg0 and `this` both)
    assert net.forks.get_class(slug).startswith("No C++ classes found")  # (the demo is C: the program is read)
    prints = twins.object_prints((root / "build" / "demoquest" / "target" / "text_140001000.obj").read_bytes())
    assert len(prints) == 18 and prints[clamp].size == _x64_sizes()["clamp_s32"]
    said = net.forks.reimport(slug, root / "orig" / "demoquest.exe", log=lambda *_: None)
    assert said["said"].startswith("the new analysis changed nothing"), said
    assert net._function("settings_get", slug)["status"] == "matched"
    # start's switch table (entity_points inlined), after its code, reported as data by three agents of two models
    start = f"func_{code['start']:08X}"
    for who in ("opencode-beam-free-1", "opencode-beam-free-2", "claude-sonnet-5-5-1"):
        said = net.request_boundary(net.local_agent(who)[0], slug, start, "+0x178", "its jump table: data, no code")
    assert said.endswith("set aside as not code. The game still builds byte for byte."), said


LOW = 0x10000000  # a program's image base for the analysis tests below (an Xbox game's code sits this low too)


def _code(code: bytes) -> "scratch_pe.PE":
    """A program loaded at LOW whose .text (at LOW + 0x1000) is `code`, with the headers analyse reads (describe)."""
    exe = bytearray(_tiny_exe(code))
    struct.pack_into("<I", exe, 0x40 + 24 + 28, LOW)  # image base (_tiny_exe's PE header is at 0x40)
    return scratch_pe.read_pe(bytes(exe))


def test_a_cut_tail_call_is_kept_whole_and_a_flag_mask_isnt_taken_for_an_address():
    # F: `and edx, <an address inside G>` (a flag mask in a program loaded low, as Xbox games are), `push G` (a
    # callback: a real address), then a tail call into G, whose last byte Ghidra's function body leaves out
    f = bytes.fromhex("81e2 14100010" "68 10100010" "e9 00000000")
    g = bytes.fromhex("9090909090909090c3")
    rows = [{"entry": LOW + 0x1000, "end": LOW + 0x100F, "name": "", "source": "DEFAULT"},
            {"entry": LOW + 0x1010, "end": LOW + 0x1019, "name": "", "source": "DEFAULT"}]
    fn = scratch_pe.analyse(_code(f + g), rows)[0]
    assert fn.size == 0x10
    assert fn.relocs == [(7, scratch_pe.DIR32, "_func_10001010", 0), (12, scratch_pe.REL32, "_func_10001010", 0)]


def test_a_function_that_returns_midway_keeps_the_code_after_its_ret_and_one_ending_in_a_call_does_not():
    # F: `test eax, eax; jz past; ret; past: xor eax, eax; ret`: Ghidra's body ends at the first ret, but a jump
    # reaches past it. H: Ghidra ends it at a call that doesn't return; what follows isn't H's code
    f = bytes.fromhex("85c0" "7401" "c3" "33c0" "c3")
    h = bytes.fromhex("e8 00000000" "33c0" "c3")
    rows = [{"entry": LOW + 0x1000, "end": LOW + 0x1005, "name": "", "source": "DEFAULT"},
            {"entry": LOW + 0x1010, "end": LOW + 0x1015, "name": "", "source": "DEFAULT"}]
    found = scratch_pe.analyse(_code(f + b"\xcc" * (0x10 - len(f)) + h), rows)
    assert found[0].addr == LOW + 0x1000 and found[0].size >= 8  # the code after the ret is F's
    assert found[1].addr == LOW + 0x1010 and len(found) == 3  # after H's call: a function of its own (missed)


def test_two_jump_tables_and_a_byte_table_relocate_each_entry_once():
    # jmp [eax*4+T1] (3 cases), movzx eax, byte [ecx+B]; jmp [eax*4+T2] (2 cases): T1's scan runs on into T2,
    # whose entries are code addresses too; listed twice, objdiff decoded the byte table after them as code
    code = bytes.fromhex("ff2485 1a100010" "0fb681 2e100010" "ff2485 26100010" "c3c3c3c3c3")
    t1 = struct.pack("<3I", LOW + 0x1015, LOW + 0x1016, LOW + 0x1017)
    t2 = struct.pack("<2I", LOW + 0x1018, LOW + 0x1019)
    rows = [{"entry": LOW + 0x1000, "end": LOW + 0x1032, "name": "", "source": "DEFAULT"}]
    fn = scratch_pe.analyse(_code(code + t1 + t2 + bytes([0, 1, 1, 0]) + b"\xcc" * 4), rows)[0]
    assert [o for o, *_ in fn.relocs] == [3, 10, 17, 0x1A, 0x1E, 0x22, 0x26, 0x2A]  # the tables, each entry once
    assert fn.size == 0x32  # the byte table is the function's, the int3s after it aren't
    # B indexes T2 (2 cases), not both tables (5): the next function, starting with a byte below 5 but not below 2
    # (`add eax, eax`), was cut a byte in
    assert _one_switch(code + t1 + t2, 0x101A, bytes([0, 1]) + bytes.fromhex("03c0c3")) == [(LOW + 0x1000, 0x30),
                                                                                           (LOW + 0x1030, 0x3)]
    # one B = [0, 1, 2, 3, 4] indexing both T2 (5 cases), then T1 (3 cases): B ends at the larger count, not the last
    # table's (cut at its byte 3, B's last two bytes and the next function were a false function)
    code = bytes.fromhex("0fb681 3a100010" "ff2485 1a100010" "ff2485 2e100010" "c3c3c3c3c3")
    t2 = struct.pack("<5I", *range(LOW + 0x1015, LOW + 0x101A))
    t1 = struct.pack("<3I", *range(LOW + 0x1015, LOW + 0x1018))
    assert _one_switch(code + t2 + t1, 0x101A, bytes(range(5)) + bytes.fromhex("33c0c3")) == [(LOW + 0x1000, 0x3F),
                                                                                             (LOW + 0x103F, 0x3)]


def test_a_jumps_index_table_ends_at_its_first_byte_past_the_cases_and_a_lookup_table_runs_on():
    # F: movzx eax, byte [ecx+B]; jmp [eax*4+T] (2 cases); ret. B's bytes 0, 1, 0 index T; the code after them (G,
    # which only a vtable reaches: Ghidra has no row for it) starts with a byte past T's 2 cases
    f = bytes.fromhex("0fb681 17100010" "ff2485 0f100010" "c3") + struct.pack("<2I", LOW + 0x100E, LOW + 0x100E)
    g = bytes.fromhex("33c0" "c3")
    rows = [{"entry": LOW + 0x1000, "end": LOW + 0x100F, "name": "", "source": "DEFAULT"}]
    found = scratch_pe.analyse(_code(f + bytes([0, 1, 0]) + g + b"\xcc" * 3), rows)
    assert (found[0].size, found[1].addr) == (0x1A, LOW + 0x101A)  # G is a function of its own, not F's
    # a byte table F only looks values up in (its load isn't the jump's index) keeps its whole run, as before
    f = bytes.fromhex("0fb681 1c100010" "ba 01000000" "ff2495 14100010" "c3") + struct.pack("<2I", *[LOW + 0x1013] * 2)
    rows = [{"entry": LOW + 0x1000, "end": LOW + 0x1014, "name": "", "source": "DEFAULT"}]
    found = scratch_pe.analyse(_code(f + bytes([5, 6, *range(7, 21)])), rows)
    assert [(fn.addr, fn.size) for fn in found] == [(LOW + 0x1000, 0x2C)]


def _one_switch(f: bytes, end: int, after: bytes) -> list[tuple[int, int]]:
    rows = [{"entry": LOW + 0x1000, "end": LOW + end, "name": "", "source": "DEFAULT"}]
    return [(fn.addr, fn.size) for fn in scratch_pe.analyse(_code(f + after + b"\xcc" * 3), rows)]


def test_a_byte_table_indexes_a_jump_only_through_the_value_it_loads():
    """Which register a byte was loaded into isn't enough: the register may be overwritten before the jump, or the
    byte only compared, and the byte may be moved to another register first. The value is followed."""
    # movzx eax, byte [ecx+B]; mov eax, 1; jmp [eax*4+T]: eax isn't B's byte any more, so B is a lookup that runs on
    f = bytes.fromhex("0fb681 1c100010" "b8 01000000" "ff2485 14100010" "c3") + struct.pack("<2I", *[LOW + 0x1013] * 2)
    assert _one_switch(f, 0x1014, bytes([5, 6]) + bytes.fromhex("33c0c3")) == [(LOW + 0x1000, 0x21)]
    # cmp al, byte [ecx+B]; jmp [eax*4+T]: a compare loads nothing
    f = bytes.fromhex("3a81 16100010" "ff2485 0e100010" "c3") + struct.pack("<2I", *[LOW + 0x100D] * 2)
    assert _one_switch(f, 0x100E, bytes([5, 6]) + bytes.fromhex("33c0c3")) == [(LOW + 0x1000, 0x1B)]
    # movzx eax, byte [ecx+B]; mov ecx, eax; jmp [ecx*4+T]: B's byte indexes T from ecx, so B ends at its cases and
    # the code after it is a function of its own
    f = bytes.fromhex("0fb681 19100010" "8bc8" "ff248d 11100010" "c3") + struct.pack("<2I", *[LOW + 0x1010] * 2)
    assert _one_switch(f, 0x1011, bytes([0, 1]) + bytes.fromhex("33c0c3")) == [(LOW + 0x1000, 0x1B),
                                                                               (LOW + 0x101B, 0x3)]


def test_a_mask_equal_to_a_functions_start_is_a_number():
    f = bytes.fromhex("81e2 10100010" "c3").ljust(0x10, b"\xcc")  # and edx, <G's start>; ret
    rows = [{"entry": LOW + 0x1000, "end": LOW + 0x1007, "name": "", "source": "DEFAULT"},
            {"entry": LOW + 0x1010, "end": LOW + 0x1011, "name": "", "source": "DEFAULT"}]
    assert scratch_pe.analyse(_code(f + b"\xc3"), rows)[0].relocs == []


def test_a_purge_ghidra_couldnt_work_out_counts_as_none():
    assert scratch_pe.decorate("f", "__stdcall", 2147483647, 0) == "_f"
    assert scratch_pe.decorate("f", "__stdcall", 8, 2) == "_f@8"


def test_own_compiler_selection_never_crosses_targets(tmp_path, monkeypatch):
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    copy = make_vc(tmp_path, "19.29.30137.0", "VC/bin/Hostx64/x64")
    toolchains.install("visualcpp", folder=copy, accept_license=True, log=lambda *_: None)
    assert scratch_pe.own_copy("14.2", 30137, "x86") is None
    assert scratch_pe.own_copy("14.2", 30137, "x64").version == "own-19.29.30137-x64"
    assert scratch_pe.own_copy("14.2", 30137, "arm64") is None
    make_vc(tmp_path, "19.29.30136.0", "VC/bin/Hostx64/x86")
    assert scratch_pe.own_copy("14.2", 30137, "x86").version == "own-19.29.30136"
    assert scratch_pe.own_copy("14.2", None, "x64").version == "own-19.29.30137-x64"


def test_locate_prefers_an_x86_toolset_over_a_newer_x64_only_one(tmp_path, monkeypatch):
    """A Visual Studio root whose newest MSVC folder is x64-only (no Hostx86/x86) must not hide an older folder that
    has the x86 compiler: locate checks every candidate for an x86 compiler before accepting an x64-only one, so a
    32-bit game of the older toolset still reaches the user's own copy instead of falling back to the pack."""
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    root = tmp_path / "VS"
    make_vc(root, "19.38.33130.0", "Tools/MSVC/14.38.33130.0/bin/Hostx64/x64")  # newer, x64-only (sorts first)
    make_vc(root, "19.29.30133.0", "Tools/MSVC/14.29.30133.0/bin/Hostx86/x86")  # older, has the x86 compiler
    toolchains.install("visualcpp", folder=root, accept_license=True, log=lambda *_: None)
    own = scratch_pe.own_copy("14.2", 30133, "x86")
    assert own is not None and own.version == "own-19.29.30133"  # the x86 copy, not None (the x64-only hid it before)


def test_build_env_survives_an_unreadable_own_copy(tmp_path, monkeypatch):
    """wine.build_env scans the user's kits on every PC build step to see whether an own copy needs wine. A copy
    whose folder can't be read (wrong permissions, a dropped mount) must be skipped, not abort every build with a
    raw PermissionError -- including a pack-built project, which needs no own copy at all."""
    from decompnet import wine
    if not wine.needed():
        pytest.skip("Windows runs the compilers itself; build_env reads no kits")
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    copy = make_vc(tmp_path, "19.29.30133.0", "VC/bin/Hostx86/x86")
    toolchains.install("visualcpp", folder=copy, accept_license=True, log=lambda *_: None)
    monkeypatch.setattr(wine, "find", lambda: "/opt/wine/bin/wine")
    assert wine.build_env().get("DECOMPNET_WINE") == "/opt/wine/bin/wine"  # readable, the copy needs wine
    broken = copy.resolve() / "bin" / "Hostx86" / "x86"  # where cl.exe and c2.dll are
    iterdir = Path.iterdir

    def denied(self):  # (raised here, not left to chmod: root lists a folder whatever its mode)
        if self == broken:
            raise PermissionError(13, "Permission denied", str(self))
        return iterdir(self)

    monkeypatch.setattr(Path, "iterdir", denied)
    assert wine.build_env() == {}  # no wine packs installed and the only copy is unreadable: nothing to do


def test_x86_pack_does_not_hide_a_matching_own_x64_copy(tmp_path, monkeypatch):
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    copy = make_vc(tmp_path, "15.0.30729.1", "VC/bin/amd64")
    toolchains.install("visualcpp", folder=copy, accept_license=True, log=lambda *_: None)
    assert scratch_pe.own_copy("9.0", 30729, "x86") is None  # exact downloadable x86 build
    assert scratch_pe.own_copy("9.0", 30729, "x64").version == "own-15.0.30729-x64"


def test_a_64_bit_game_reaches_the_users_own_x64_copy(tmp_path, monkeypatch):
    """The review's high point: with #212's PE32+ import on main, a 64-bit program must reach the user's own x64
    Visual C++ copy through describe and program_compilers, not only through own_copy directly. A 2019 Rich build is
    newer than any 64-bit pack, so without the fix (the call sites passing the target) a 64-bit game gets own=None."""
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    copy = make_vc(tmp_path, "19.29.30137.0", "VC/bin/Hostx64/x64")
    toolchains.install("visualcpp", folder=copy, accept_license=True, log=lambda *_: None)
    data = _windows_program(machine=0x8664, rich=[(0x105, 30137, 300), (0x102, 30137, 1)])
    built = scratch_pe.describe(data)
    assert built.machine == scratch_pe.X64 and (built.version, built.build) == ("14.2", 30137)
    assert built.own is not None and built.own.version == "own-19.29.30137-x64"  # the x64 copy, not None
    # program_compilers marks the 2019 files buildable: no 64-bit pack has that build, so only the own x64 copy
    # can (installed is True because built.own is found). Before the fix, a 64-bit game got own=None here too.
    rows = scratch_pe.program_compilers(data)
    assert rows and all(installed for *_, installed in rows)


# --------------------------------------------------- copies that share a build number (Visual C++ 2005 RTM and SP1)
def test_builds_md_reads_a_copy_whose_id_names_its_revision():
    """A copy registered under a build number another copy took is named by its whole file version
    (own-14.0.50727.762): /MD is still decided by the product that version is, with and without -x64."""
    dll = scratch_pe.read_pe(_importing(["KERNEL32.dll", "VCRUNTIME140.dll", "api-ms-win-crt-string-l1-1-0.dll"]))
    assert scratch_pe.builds_md(dll, "own-19.29.30137.7")
    assert scratch_pe.builds_md(dll, "own-19.29.30137.7-x64")
    assert not scratch_pe.builds_md(dll, "own-15.0.30729.1")  # (2008: its msvcr90 isn't yet)


def test_set_own_compiler_writes_a_whole_build_id_whole(tmp_path):
    """A project switched to the copy whose id is its whole file version stores that id everywhere, as it does a
    three-number one."""
    root = _project(tmp_path, PROGRAM, ROWS)
    manifest = {"created": "from scratch", "platform": "pc", "version": "game", "compiler": "MSVC/6.0"}
    (root / ".decomp.wtf.json").write_text(json.dumps(manifest))
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    fp = ForkProject(root)
    pc = consoles.get("pc")
    sources = sorted(pc.file_ranges(fp))
    pc.set_own_compiler(fp, "MSVC/own-14.0.50727.762", sources)
    assert 'MSVC_VERSION = "own-14.0.50727.762"' in (root / "tools/configure.py").read_text()
    assert json.loads((root / ".decomp.wtf.json").read_text())["compiler"] == "MSVC/own-14.0.50727.762"
    assert pc.file_compiler(fp, "") == "MSVC/own-14.0.50727.762"


def test_configure_builds_a_file_with_the_second_of_two_copies_of_one_build_number(tmp_path, monkeypatch):
    """2005's RTM and SP1 are both 14.0.50727: the second copy's compiler is offered under its whole file version, and
    a file that names it builds with that copy's cl.exe. A file that named the first copy's before the second was set
    up builds with the first's still."""
    root = tmp_path / "project"
    shutil.copytree(Path(scratch_pe.__file__).with_name("project_template") / "tools", root / "tools")
    (root / "src/auto").mkdir(parents=True)
    (root / "src/auto/one.cpp").write_text("int f(void) { return 1; }\n")
    (root / "src/auto/two.cpp").write_text("int g(void) { return 2; }\n")
    config = root / "config/TEST/functions.json"
    config.parent.mkdir(parents=True)
    config.write_text(json.dumps({"exe": "orig/test.exe", "units": {"one": {}, "two": {}}}))
    (root / "include").mkdir()

    def built_with(one: str, two: str) -> list[str]:
        """The cl.exe build.ninja gives each file (its `cl =`: the --own arguments in it name every copy's)."""
        config.with_name("file_compilers.json").write_text(json.dumps({"src/auto/one.cpp": one, "src/auto/two.cpp": two}))
        own = [replace(c, runner="none") for c in kits.compilers(("visualcpp",))]
        subprocess.run([sys.executable, str(root / "tools/configure.py"), "TEST", *scratch_pe.own_compiler_args(own)],
                       check=True, capture_output=True, timeout=30, cwd=root)
        ninja = re.sub(r"\$\n\s*", "", (root / "build.ninja").read_text(encoding="utf-8"))  # (its long lines whole)
        return re.findall(r"^  cl = (.*)$", ninja, re.M)

    _own_copies(tmp_path, monkeypatch, "14.0.50727.42")
    rtm = str(tmp_path.resolve() / "vc0/VC/bin/cl.exe")
    assert built_with("own-14.0.50727", "own-14.0.50727") == [rtm, rtm]
    sp1 = make_vc(tmp_path / "sp1", "14.0.50727.762").resolve() / "bin/cl.exe"
    toolchains.install("visualcpp", folder=tmp_path / "sp1", accept_license=True, log=lambda *_: None)
    assert built_with("own-14.0.50727", "own-14.0.50727.762") == [rtm, str(sp1)]


def test_a_pack_compiler_is_named_by_its_product_and_version():
    """The packs' compilers are named as a game built with them is ("Visual C++ 2008 SP1", once "Visual C++ 9.0 SP1"),
    with the version their id has, and by every console that lists one: consoles.compiler_name takes the first
    console's entry (the Xbox's for 7.0 and 7.1), so two names for one id would show a different one by screen."""
    from decompnet.consoles.pc import MSVC_VERSIONS

    names = {"MSVC/6.0": "Visual C++ 6.0", "MSVC/7.0": "Visual C++ .NET 2002 (7.0)",
             "MSVC/7.1": "Visual C++ .NET 2003 (7.1)", "MSVC/8.0": "Visual C++ 2005 (8.0)",
             "MSVC/8.0SP1": "Visual C++ 2005 SP1 (8.0)", "MSVC/9.0": "Visual C++ 2008 (9.0)",
             "MSVC/9.0SP1": "Visual C++ 2008 SP1 (9.0)", "MSVC/10.0": "Visual C++ 2010 (10.0)",
             "MSVC/10.0SP1": "Visual C++ 2010 SP1 (10.0)", "MSVC/14.16": "Visual C++ 2017 (14.16)",
             "MSVC/14.16-x64": "Visual C++ 2017 (14.16, 64-bit)"}
    assert list(names) == MSVC_VERSIONS
    assert {cid: consoles.compiler_name(cid) for cid in names} == names
    for console in ("pc", "xbox"):
        listed = {c.id: c.name for c in consoles.get(console).compilers if c.id in names}
        assert listed and listed == {cid: names[cid] for cid in listed}, console
    described = dict(consoles.get("pc").packs)
    for cid, name in names.items():  # (what its pack is called names it so too: "2008 (9.0)", its SP1 or not)
        pack = scratch_pe.compiler_pack(cid.removeprefix("MSVC/"))
        short = name.removeprefix("Visual C++ ").replace(" SP1", "").replace(", 64-bit", "")
        assert short in toolchains.get(pack).name and short in described[pack], cid


def test_an_agent_can_suggest_a_compiler_by_its_id_its_name_or_its_version(tmp_path, monkeypatch):
    """suggest took "Visual C++ 7.1" when that was the compiler's name: its product's name is taken now, and its
    version alone still is."""
    net, _, _ = _file_compiler_project(tmp_path, monkeypatch, {})
    agent = net.local_agent("autopilot")[0]
    for asked in ("MSVC/7.1", "Visual C++ .NET 2003 (7.1)", " visual c++ 7.1"):
        net.suggest(agent, "p", f"asked as {asked}", compiler=asked)
    (suggestion,) = net.cfg(net.project_row("p"))["suggestions"]
    assert suggestion["toolchain"] == "MSVC/7.1"
    with pytest.raises(NetworkError, match="no compiler 'Visual C.. 7.2' for this game; its own: MSVC/6.0"):
        net.suggest(agent, "p", "no such one", compiler="Visual C++ 7.2")
    pc = consoles.get("pc")
    assert pc.compiler_asked("Visual C++ 9.0 SP1", pc.compilers) == "MSVC/9.0SP1"
    assert pc.compiler_asked("9.0 SP1", pc.compilers) is None
    assert pc.compiler_asked("not Visual C++ 7.1", pc.compilers) is None


@pytest.mark.parametrize("cid, name", [
    ("MSVC/own-15.0.30729", "your Visual C++ 2008 SP1 (15.0.30729)"),
    ("MSVC/own-14.0.50727.762", "your Visual C++ 2005 SP1 (14.0.50727.762)"),
    ("MSVC/own-19.16.27027-x64", "your Visual C++ 2017 (19.16.27027, 64-bit)"),
    ("MSVC/xdk-3911", "XDK 3911's Visual C++"),
    ("MSVC/xdk-", "MSVC/xdk-"),
    ("MSVC/own-7.0.1", "MSVC/own-7.0.1"),  # (no Visual C++ it could be)
    ("MSVC/9.9", "MSVC/9.9")])
def test_a_copy_that_isnt_set_up_is_named_from_its_id(cid, name):
    """A project can name a copy of the user's own that isn't set up here: errors said "MSVC/own-15.0.30729"."""
    assert consoles.compiler_name(cid) == name
