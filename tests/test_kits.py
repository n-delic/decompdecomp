"""The kits connector (kits/): compilers and SDKs users bring. Every kit says what Setup shows, is a local
toolchain nothing downloads, and gives its folder, build and compilers through the connector; nothing outside kits/
and the consoles that take a kit names one. The XDK kit on a homemade folder (no Microsoft file: empty stand-ins and
the version record a library carries)."""

import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from decompnet import consoles, kits, toolchains
from decompnet.consoles.pc import scratch as pc

SRC = Path(__file__).resolve().parent.parent / "src" / "decompnet"


@pytest.mark.parametrize("kit", kits.KITS, ids=[k.id for k in kits.KITS])
def test_every_kit_says_what_setup_shows_and_is_a_local_toolchain(kit):
    assert kit.id and kit.name and kit.platform and kit.description and kit.files
    tc = toolchains.get(kit.id)
    assert tc.supported == (not kit.hosts or toolchains.current_platform() in kit.hosts)
    assert tc.local and tc.local_files == list(kit.files) and not tc.parts  # (nothing to download)
    assert all(re.fullmatch(r"[0-9a-f]{64}", h) for h in kit.known)
    assert any(kit.id in c.kits for c in consoles.CONSOLES), "a kit no console takes"


def test_only_kits_and_their_consoles_name_a_kit():
    takers = {f"consoles/{type(c).__module__.split('.')[2]}/" for c in consoles.CONSOLES if c.kits} | {"consoles/xbox/"}
    for path in SRC.rglob("*.py"):
        rel = path.relative_to(SRC).as_posix()
        if rel.startswith("kits/") or any(rel.startswith(t) for t in takers):
            continue
        text = path.read_text(encoding="utf-8")
        for kit in kits.KITS:
            assert f'"{kit.id}"' not in text and f"'{kit.id}'" not in text, f"{rel} names the kit {kit.id}"


def version_resource(version: str) -> bytes:
    """A stand-in for a program's version resource: just the VS_VERSIONINFO key and its VS_FIXEDFILEINFO."""
    a, b, c, d = (int(p) for p in version.split("."))
    return (b"\0" * 6 + "VS_VERSION_INFO".encode("utf-16-le") + b"\0\0\0\0" +
            struct.pack("<IIIII", 0xFEEF04BD, 0x10000, a << 16 | b, c << 16 | d, 0))


def make_xdk(top: Path, build: int, compiler: str = "7.0.9254.0") -> Path:
    """An XDK-shaped folder: top/xbox with its headers, a library carrying the XDK's version record, a compiler."""
    root = top / "xbox"
    for rel in ("include/XTL.h", "bin/vc7/CL.Exe"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(b"")
    (root / "bin/vc7/C2.Dll").write_bytes(version_resource(compiler))
    (root / "lib").mkdir(exist_ok=True)
    (root / "lib" / "xapilib.lib").write_bytes(b"!<arch>\n" + b"XAPILIB\0" + struct.pack("<4H", 1, 0, build, 0x4001))
    return root


def make_vc(top: Path, c2: str, layout: str = "VC/bin") -> Path:
    """A Visual C++ folder made by hand: an empty cl.exe, a c2.dll that is only its version resource, an include
    folder. `layout` is where the compiler is inside `top`; the copy returned is the folder above its bin."""
    bin_ = top / layout
    bin_.mkdir(parents=True)
    (bin_ / "cl.exe").write_bytes(b"")
    (bin_ / "c2.dll").write_bytes(version_resource(c2))
    base = bin_
    while base.name.lower() != "bin":
        base = base.parent
    base = base.parent
    (base / "include").mkdir(exist_ok=True)
    return base


@pytest.fixture
def xdk(tmp_path):
    make_xdk(tmp_path / "XDK", 3911)
    return tmp_path


def test_a_kit_is_set_up_from_the_users_folder_and_never_copied(xdk, tmp_path, monkeypatch):
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    with pytest.raises(toolchains.ToolchainError, match="proprietary"):
        toolchains.install("xdk", folder=xdk, log=lambda *_: None)
    assert kits.folder("xdk") is None
    found = toolchains.install("xdk", folder=xdk, accept_license=True, log=lambda *_: None)
    assert found == (xdk / "XDK" / "xbox").resolve() == kits.folder("xdk")  # (found inside the folder picked)
    assert not any(p.suffix.lower() in (".h", ".lib", ".exe", ".dll") for p in (tmp_path / "toolchains").rglob("*"))
    row = next(r for r in toolchains.status() if r["id"] == "xdk")
    assert row["installed"] and "doesn't know" in row["verified"]  # (an empty c2.dll is no build it knows)


def test_the_xdk_kit_gives_its_build_and_compiler_to_the_build(xdk):
    kit, folder = kits.get("xdk"), xdk / "XDK" / "xbox"
    assert kit.build(folder) == "3911"
    [own] = kit.compilers(folder)
    assert own.version == "xdk-3911" and own.exe.name == "CL.Exe" and own.includes == (folder / "include",)
    assert own.build == "7.0.9254.0" and "7.0.9254.0" in own.name
    args = pc.own_compiler_args([own])
    assert pc.own_versions(["--msvc", "x", *args]) == {"xdk-3911"}
    assert args[1] == f"xdk-3911=wibo,{own.exe},{folder / 'include'}"  # (what tools/configure.py --own reads)


def _setup(monkeypatch, tmp_path):
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))


def test_a_kit_has_several_copies_each_checked_listed_and_removable(tmp_path, monkeypatch):
    _setup(monkeypatch, tmp_path)
    a, b = make_xdk(tmp_path / "a", 3911), make_xdk(tmp_path / "b", 4361, "7.0.9500.0")

    def install(folder):
        return toolchains.install("xdk", folder=folder, accept_license=True, log=lambda *_: None)

    install(a)
    install(b)
    install(a)  # (the same copy again: still one)
    assert kits.folders("xdk") == [a.resolve(), b.resolve()] and kits.folder("xdk") == a.resolve()
    with pytest.raises(toolchains.ToolchainError, match="doesn't look like"):
        install(tmp_path / "empty")
    assert len(kits.folders("xdk")) == 2  # (a refused copy changes nothing)
    row = next(r for r in toolchains.status() if r["id"] == "xdk")
    assert [c["build"] for c in row["copies"]] == ["3911", "4361"] and row["folder"] == str(a.resolve())
    assert {c.version for c in kits.compilers(["xdk"])} == {"xdk-3911", "xdk-4361"}  # (one compiler per copy)
    toolchains.remove_local("xdk", a.resolve())
    assert kits.folders("xdk") == [b.resolve()]
    with pytest.raises(toolchains.ToolchainError, match="isn't one of your copies"):
        toolchains.remove_local("xdk", a.resolve())
    toolchains.remove_local("xdk", b.resolve())
    assert kits.folders("xdk") == [] and toolchains.installed("xdk") is None


def test_a_manifest_from_before_several_copies_still_reads(tmp_path, monkeypatch):
    _setup(monkeypatch, tmp_path)
    a = make_xdk(tmp_path / "a", 3911)
    toolchains.install("xdk", folder=a, accept_license=True, log=lambda *_: None)
    manifest = toolchains.path("xdk", False) / toolchains.MANIFEST
    old = json.loads(manifest.read_text(encoding="utf-8"))
    del old["folders"]
    manifest.write_text(json.dumps(old), encoding="utf-8")
    assert kits.folders("xdk") == [a.resolve()]
    toolchains.install("xdk", folder=make_xdk(tmp_path / "b", 4361), accept_license=True, log=lambda *_: None)
    assert len(kits.folders("xdk")) == 2  # (the old copy kept, the new one added)


def test_the_version_comes_from_the_version_resource(tmp_path):
    f = tmp_path / "c2.dll"
    f.write_bytes(b"MZ" + bytes(100) + version_resource("13.10.3077.0") + bytes(50))
    assert kits.file_version(f) == "13.10.3077.0"
    f.write_bytes(b"MZ" + bytes(100))
    assert kits.file_version(f) == "" and kits.file_version(tmp_path / "none.dll") == ""


@pytest.mark.parametrize("layout,c2,runner", [
    ("VC98/Bin", "12.0.8168.0", "wibo"), ("VC/bin", "16.0.40219.1", "wibo"),
    ("VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86", "19.16.27023.0", "wine")])
def test_visual_cpp_is_recognised_in_its_layouts_and_run_by_the_right_runner(tmp_path, layout, c2, runner):
    top = tmp_path / "vs"
    copy = make_vc(top, c2, layout)
    kit = kits.get("visualcpp")
    for given in (copy, top):  # (the compiler's folder, or the Visual Studio folder above it)
        assert kit.locate(given) == copy.resolve()
    [own] = kit.compilers(copy.resolve())
    assert own.runner == runner and own.build == c2 and kit.build(copy) == c2
    assert own.version == "own-" + ".".join(c2.split(".")[:3]) and own.includes[0] == copy.resolve() / "include"
    assert kit.locate(tmp_path / "nothing") is None


@pytest.mark.parametrize("layout,c2,runner", [
    ("VC/bin/x86_amd64", "15.0.30729.1", "wibo"),  # 2008 x64 cross: a 32-bit-hosted cl.exe wibo runs
    ("VC/bin/amd64", "15.0.30729.1", "wine"),  # 2008 x64 native: a 64-bit-hosted cl.exe needs wine
    ("VC/Tools/MSVC/14.16.27023/bin/Hostx64/x64", "19.16.27023.0", "wine"),  # 2017 native x64
    ("VC/Tools/MSVC/14.16.27023/bin/Hostx86/x64", "19.16.27023.0", "wine")])  # 2017 cross (32-bit host) but 2015+
def test_visual_cpp_x64_runner_follows_the_host_not_the_target(tmp_path, layout, c2, runner):
    copy = make_vc(tmp_path / "vs", c2, layout)
    [own] = kits.get("visualcpp").compilers(copy.resolve())
    assert own.version.endswith("-x64") and own.runner == runner and own.build == c2


@pytest.mark.parametrize("here", ["linux", "win32"])
def test_an_x64_only_copy_is_offered_and_verified_on_any_platform(tmp_path, monkeypatch, here):
    """#281: a 2005-2013 copy whose only 64-bit compiler is the native one (bin/amd64) must still
    yield an own-...-x64 compiler, and verify() must never give a runner/platform ("wibo can't run") reason.
    compilers() and verify() don't branch on the platform, so a Windows user is not refused either."""
    monkeypatch.setattr("sys.platform", here)
    copy = make_vc(tmp_path / "vs", "15.0.30729.1", "VC/bin/amd64")
    kit = kits.get("visualcpp")
    x64 = [c for c in kit.compilers(copy.resolve()) if c.version.endswith("-x64")]
    assert len(x64) == 1 and x64[0].build == "15.0.30729.1"  # offered, not refused
    assert kit.verify(copy.resolve()) == "Visual C++ 2008 SP1 (15.0.30729.1)"  # no platform/runner reason


@pytest.mark.parametrize("here", ["linux", "win32"])
def test_setup_says_when_a_copy_has_no_64_bit_compiler(tmp_path, monkeypatch, here):
    """#278: the reporter's 2005 copy has VC/bin/cl.exe but no x86_amd64 or amd64 folder, so a 64-bit game builds
    with the 2017 pack's compiler. Setup says so when the copy is added, the same on every platform."""
    monkeypatch.setattr("sys.platform", here)
    kit = kits.get("visualcpp")
    x86_only = make_vc(tmp_path / "vs2005", "14.0.50727.42", "VC/bin")
    said = kit.verify(x86_only)
    assert said.startswith("Visual C++ 2005 (14.0.50727.42); it has no 64-bit compiler")
    assert "64-bit games can't use it" in said
    assert "bin/x86_amd64" in said and "wibo" not in said and "wine" not in said
    for x64 in ("VC/bin/x86_amd64", "VC/bin/amd64"):  # (the same copy with its x64 compilers: nothing to say)
        both = make_vc(tmp_path / x64.replace("/", "-"), "14.0.50727.42", "VC/bin")
        make_vc(both.parent, "14.0.50727.42", x64)
        assert kit.verify(both) == "Visual C++ 2005 (14.0.50727.42)"
    unread = make_vc(tmp_path / "vs2005-unread", "14.0.50727.42", "VC/bin")  # (an x64 c2.dll with no version:
    (unread / "bin" / "x86_amd64").mkdir()  # compilers() can't read it, so no 64-bit compiler, and Setup says why)
    (unread / "bin" / "x86_amd64" / "cl.exe").write_bytes(b"")
    (unread / "bin" / "x86_amd64" / "c2.dll").write_bytes(b"")
    assert not any(c.version.endswith("-x64") for c in kit.compilers(unread))
    said = kit.verify(unread)
    assert "its 64-bit compiler (bin/x86_amd64) has a c2.dll with no version resource" in said
    assert "64-bit games can't use it" in said
    vc6 = make_vc(tmp_path / "vs6", "12.0.8168.0", "VC98/bin")  # (before 2005 Microsoft had no 64-bit compiler)
    assert kit.verify(vc6) == "Visual C++ 6.0 (12.0.8168.0)"


@pytest.mark.parametrize("layout,c2,version,product", [
    ("MSVC20/BIN", "9.0.2196.0", "own-9.0.2196", "Visual C++ 2.0"),  # 2.0 (c2.dll 9.x is 2.0's, as 9.0 is 2008's)
    ("VC98/bin", "12.0.8168.0", "own-12.0.8168", "Visual C++ 6.0"),  # 6.0
    ("VC/bin", "14.0.50727.42", "own-14.0.50727", "Visual C++ 2005"),  # 2005, its 32-bit compiler
    ("VC/bin/x86_amd64", "14.0.50727.42", "own-14.0.50727-x64", "Visual C++ 2005"),  # 2005, its 64-bit one
    ("VC/bin", "14.0.50727.762", "own-14.0.50727", "Visual C++ 2005 SP1"),  # 2005 SP1: its revision says so
    ("VC/bin", "14.0.50727.4035", "own-14.0.50727", "Visual C++ 2005 SP1"),  # a hotfix of SP1: a later revision
    ("VC/bin", "15.0.30729.1", "own-15.0.30729", "Visual C++ 2008 SP1"),  # 2008 SP1
    ("VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86", "19.16.27023.0", "own-19.16.27023", "Visual C++ 2017")])  # 2017
def test_a_copy_of_the_users_own_is_named_by_its_visual_cpp_product(tmp_path, layout, c2, version, product):
    """A copy given in Setup was named by its code generator's file version ("your Visual C++ 14.0.50727.42", "your
    Visual C++ 15.0.21022.8"): nobody calls a 2005 "14.0", and beside the import's "Visual C++ 2005 (8.0, build
    50727)" it read as another compiler, or as if only newer ones were found (a user listing their 2005, 2008 and
    2017 copies read the list as "only modern compilers"). It is named as the import names a game's compiler, with
    its exact build; and 2005's service pack, which no Rich header tells from its RTM, by the copy's own revision
    (a hotfix of SP1 has a later revision than 762, and is SP1 too).
    The id stays, as projects' manifests and tools/configure.py --own store it."""
    copy = make_vc(tmp_path / "vs", c2, layout)
    [own] = kits.get("visualcpp").compilers(copy)
    assert own.version == version and own.build == c2
    assert own.name == f"your {product} ({c2}{', 64-bit' if version.endswith('-x64') else ''})"
    assert kits.get("visualcpp").verify(copy).startswith(f"{product} ({c2})")  # Setup's sentence for the copy


def _pc_compile_module():
    import importlib.util

    from decompnet import consoles
    path = Path(consoles.__file__).parent / "pc" / "project_template" / "tools" / "compile.py"
    spec = importlib.util.spec_from_file_location("pc_compile_for_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_a_cross_hosted_cl_puts_its_mspdb_folder_and_common7_on_the_path(tmp_path):
    mod = _pc_compile_module()
    bin_ = tmp_path / "VC" / "bin"
    (bin_ / "x86_amd64").mkdir(parents=True)
    (bin_ / "x86_amd64" / "cl.exe").write_bytes(b"")
    (bin_ / "mspdb80.dll").write_bytes(b"")  # mspdb is in the parent bin, not beside the cross cl.exe
    (tmp_path / "Common7" / "IDE").mkdir(parents=True)
    dirs = mod._dll_dirs(str(bin_ / "x86_amd64" / "cl.exe"))
    assert str(bin_) in dirs and str(tmp_path / "Common7" / "IDE") in dirs
    (bin_ / "x86_amd64" / "mspdb80.dll").write_bytes(b"")  # now beside cl.exe: nothing to add
    assert mod._dll_dirs(str(bin_ / "x86_amd64" / "cl.exe")) == []


def test_a_cross_hosted_cl_gets_its_dll_folders_on_path_on_windows_and_winepath_elsewhere():
    """On Windows cl.exe runs by itself (configure.py's runner) and Windows finds its DLLs on PATH, not WINEPATH: a
    2005-2013 x86_amd64 cross compiler's mspdb*.dll in the parent bin needs that folder at the front of PATH."""
    mod = _pc_compile_module()
    dirs = [r"C:\VS9\VC\bin", r"C:\VS9\Common7\IDE"]
    env = mod._with_dll_dirs({"PATH": r"C:\Windows\system32", "OTHER": "kept"}, dirs, "win32")
    assert env == {"PATH": r"C:\VS9\VC\bin;C:\VS9\Common7\IDE;C:\Windows\system32", "OTHER": "kept"}
    assert mod._with_dll_dirs({}, dirs, "win32") == {"PATH": r"C:\VS9\VC\bin;C:\VS9\Common7\IDE"}
    dirs = ["/vs9/VC/bin", "/vs9/Common7/IDE"]
    env = mod._with_dll_dirs({"PATH": "/usr/bin", "WINEPATH": r"C:\x"}, dirs, "darwin")
    assert env == {"PATH": "/usr/bin", "WINEPATH": r"Z:\vs9\VC\bin;Z:\vs9\Common7\IDE;C:\x"}


def test_the_installed_vc9_cross_cl_finds_its_mspdb_in_the_parent_bin():
    cross = toolchains.root() / "msvc2005/9.0/Bin/x86_amd64/cl.exe"
    if not cross.exists():
        pytest.skip("the Visual C++ 2008 (VC9) x86_amd64 cross copy isn't installed")
    dirs = _pc_compile_module()._dll_dirs(str(cross))
    assert str(cross.parent.parent) in dirs  # .../9.0/Bin holds mspdb80.dll


def test_a_pre_2015_x64_cross_compiles(tmp_path):
    """End-to-end: a 2005-2013 x86_amd64 cross cl.exe is 32-bit-hosted; with its mspdb*.dll dir on WINEPATH (not the
    unix PATH) it compiles under both wibo and wine. The fix is the WINEPATH wiring -- with the same dirs on the unix
    PATH the compile fails. Point DECOMPNET_MSVC2005_X64_TEST at a VC 2005/2008 copy's version root to run this on a
    copy installed elsewhere."""
    root = Path(os.environ.get("DECOMPNET_MSVC2005_X64_TEST")
                or toolchains.root() / "msvc2005/9.0")
    cross = root / "Bin" / "x86_amd64" / "cl.exe"
    wibo = toolchains.path("wibo") / "wibo"
    if not cross.exists():
        pytest.skip("no Visual C++ 2005-2013 x86_amd64 cross cl.exe (set DECOMPNET_MSVC2005_X64_TEST)")

    mod = _pc_compile_module()
    dirs = mod._dll_dirs(str(cross))
    assert dirs, "the cross cl.exe's mspdb*.dll is in its parent bin, so _dll_dirs should add a directory"
    winepath = mod._winepath_from_dirs(dirs)
    (tmp_path / "f.c").write_text("int f(void){ return 0; }\n")

    def made_object(runner, extra_env):
        for stale in tmp_path.glob("*.obj"):
            stale.unlink()
        env = {**os.environ, "WINEDEBUG": "-all", "WINEPATH": "", **extra_env}
        # cl.exe reads a leading-slash absolute path as a switch, so run in tmp_path with plain filenames
        subprocess.run([str(runner), str(cross), "/c", "/Fof.obj", "f.c"],
                       cwd=tmp_path, env=env, capture_output=True, text=True, timeout=180)
        obj = tmp_path / "f.obj"
        return obj.exists() and obj.stat().st_size > 0

    ran = False
    if wibo.exists():
        ran = True
        assert made_object(wibo, {"WINEPATH": winepath}), "the x86_amd64 cross should compile under wibo with WINEPATH"
        # necessary: the same dirs on the unix PATH (not WINEPATH) must not be found
        assert not made_object(wibo, {"PATH": os.pathsep.join([*dirs, os.environ.get("PATH", "")])}), \
            "mspdb*.dll on the unix PATH should not be found -- it must be on WINEPATH"
    wine = os.environ.get("DECOMPNET_WINE") or shutil.which("wine")
    prefix = os.environ.get("DECOMPNET_WINE_PREFIX") or str(toolchains.root() / ".wine")
    if wine and Path(prefix).is_dir():
        ran = True
        assert made_object(wine, {"WINEPATH": winepath, "WINEPREFIX": prefix}), \
            "the x86_amd64 cross should compile under wine with WINEPATH"
    if not ran:
        pytest.skip("neither wibo nor a wine prefix is available to run the cross")


def test_a_2017_copy_finds_the_windows_sdk_beside_it_and_says_when_it_cant(tmp_path):
    kit = kits.get("visualcpp")
    copy = make_vc(tmp_path / "vs" / "VC" / "Tools" / "MSVC" / "14.16.27023", "19.16.27023.0", "bin/Hostx86/x86")
    assert "no Windows SDK" in kit.verify(copy)
    inc = tmp_path / "vs" / "VC" / "Windows Kits" / "10" / "Include" / "10.0.17763.0"
    for sub in ("ucrt", "um", "shared"):
        (inc / sub).mkdir(parents=True)
    [own] = kit.compilers(copy)
    assert own.includes[1:] == (inc / "ucrt", inc / "um", inc / "shared")
    said = kit.verify(copy)  # (only Hostx86/x86: Setup also says it has no 64-bit compiler)
    assert said.startswith("Visual C++ 2017 (19.16.27023.0); it has no 64-bit compiler") and "Windows SDK" not in said


def test_setup_lists_every_kit_a_console_takes():
    """The Compilers & tools page shows what /api/state sends: the compilers, the tools and the consoles' packs and
    kits (app/engine TOOLS). A kit missing from it can't be set up at all."""
    from decompnet.app.engine import TOOLS

    assert {kid for c in consoles.CONSOLES for kid in c.kits} <= set(TOOLS)


def test_visualcpp_reads_old_32_bit_copies_from_their_folders_and_refuses_16_bit_ones(tmp_path):
    """#137: Visual C++ 2.x (MSVC20), 4.x (MSDEV) and 5.0 (DevStudio/VC) keep cl.exe and c2 in a bin folder; the
    version is c2.dll's, else c2.exe's. 1.x (cl 8.x) is 16-bit."""
    kit = kits.get("visualcpp")
    two = make_vc(tmp_path / "a", "9.0.2196.0", "MSVC20/BIN")
    four = make_vc(tmp_path / "b", "10.20.6166.0", "MSDEV/BIN")
    five = make_vc(tmp_path / "c", "11.0.7022.0", "DevStudio/VC/BIN")
    for copy, build in ((two, "9.0.2196.0"), (four, "10.20.6166.0"), (five, "11.0.7022.0")):
        assert kit.locate(copy.parent) == copy.resolve()  # (the product's folder: MSVC20, MSDEV, DevStudio)
        [own] = kit.compilers(copy)
        assert own.build == build and own.runner == "wibo" and own.includes == (copy / "include",)
    exe = make_vc(tmp_path / "d", "9.0.2196.0", "MSVC20/BIN")
    (exe / "BIN" / "c2.dll").rename(exe / "BIN" / "c2.exe")
    assert kit.build(exe) == "9.0.2196.0"
    sixteen = make_vc(tmp_path / "e", "8.0.2000.0", "MSVC/BIN")
    assert kit.compilers(sixteen) == [] and "16-bit" in kit.verify(sixteen)


# ---- the PS3 SDK kit, and a kit's compiler in ROM mode (stand-ins: a shell script is the "compiler")

STAMP = b"4.1.1 (SDK270, $Rev: 3019 $)"
FAKE_GCC = (b"#!/bin/sh\n# " + STAMP + b"\nwhile [ $# -gt 0 ]; do [ \"$1\" = -o ] && out=$2; args=\"$args $1\"; shift; done\n"
            b"echo \"ran from $0:$args\" > \"$out\"\n")


def make_ps3sdk(top: Path, *, host: str = "linux", stamp: bytes = STAMP) -> Path:
    """An SDK-shaped folder: top/cell with a stand-in PPU GCC for the host (a script that records how it was run),
    the SDK's header folders and Sony's intrinsics header a free pack lacks."""
    root = top / "cell"
    exe = root / ("host-linux/ppu/bin/ppu-lv2-gcc" if host == "linux" else "host-win32/ppu/bin/ppu-lv2-gcc.exe")
    exe.parent.mkdir(parents=True)
    exe.write_bytes(FAKE_GCC.replace(STAMP, stamp))
    exe.chmod(0o755)
    (root / "target/ppu/include/sys").mkdir(parents=True)
    (root / "target/ppu/include/sys/process.h").write_text("#define FROM_SDK 1\n")
    (root / "target/common/include").mkdir(parents=True)
    (root / "target/common/include/vmx2spu.h").write_text("")
    return root


@pytest.mark.parametrize("here", ["linux", "darwin", "win32"])
def test_the_ps3_sdk_is_recognised_by_its_compiler_in_any_layout(tmp_path, monkeypatch, here):
    from decompnet.kits import ps3sdk

    kit = kits.get("ps3sdk")
    linux, win = make_ps3sdk(tmp_path / "l"), make_ps3sdk(tmp_path / "w", host="win")
    monkeypatch.setattr(ps3sdk.sys, "platform", here)  # (CI on macOS: a Linux host's copy said no build)
    for top, copy in ((tmp_path / "l", linux), (tmp_path / "w", win)):
        assert kit.locate(top) == kit.locate(copy) == copy.resolve()  # (the folder above, or the SDK itself)
        assert kit.build(copy) == "SDK270" and kit.verify(copy) == "PlayStation 3 SDK SDK270"
    assert kit.locate(tmp_path / "nothing") is None
    [own] = kit.compilers(win)  # (a Windows host: wibo runs it)
    assert own.version == "ps3sdk-270" and own.runner == "wibo" and own.build == "SDK270" and own.root == win
    assert own.includes == (win / "target/ppu/include", win / "target/common/include") and own.args == ("-c",)


@pytest.mark.skipif(sys.platform != "linux", reason="the stand-in compiler is a script of the Linux host")
def test_a_rom_project_compiles_through_a_kit_compiler_from_the_users_copy(tmp_path, monkeypatch):
    from decompnet.compiler import compile_source
    from decompnet.project import compiler_config

    _setup(monkeypatch, tmp_path)
    sdk = make_ps3sdk(tmp_path / "sdk")
    ps3 = consoles.get("ps3")
    assert "ps3sdk-270" not in [c.id for c in ps3.compilers] and not toolchains.known("ps3sdk-270")
    toolchains.install("ps3sdk", folder=sdk, accept_license=True, log=lambda *_: None)
    # the console lists it with its own, and the registry knows it without installing anything
    assert [c.id for c in ps3.compilers][-1] == "ps3sdk-270" and toolchains.known("ps3sdk-270")
    assert toolchains.installed("ps3sdk-270") and toolchains.get("ps3sdk-270").flags == ["-O2"]
    assert ps3.default_flags("ps3sdk-270", 0) == ["-O2", "-falign-functions=4"]
    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": "ps3sdk-270", "flags": ["-O1"]}})
    assert str(sdk.resolve()) in cfg.ro_paths  # (the copy is read in the sandbox, never copied)
    result = compile_source(cfg, "int x;", "int f(void) { return 1; }")
    assert result.ok, result.log
    ran = result.obj.decode()
    assert f"ran from {sdk.resolve()}/host-linux/ppu/bin/ppu-lv2-gcc:" in ran
    assert " -c -O1 " in ran and f"-I{sdk.resolve()}/target/ppu/include" in ran
    assert not any(p.suffix in (".h", ".o") for p in (tmp_path / "toolchains").rglob("*"))
    toolchains.remove_local("ps3sdk", sdk.resolve())  # (the copy is forgotten: so is its compiler)
    assert not toolchains.known("ps3sdk-270") and toolchains.installed("ps3sdk-270") is None
    with pytest.raises(toolchains.ToolchainError, match="isn't one decompdecomp has"):
        compiler_config(tmp_path, {"compiler": {"toolchain": "ps3sdk-270"}})


def test_a_ps3_game_takes_the_sdk_copy_whose_stamp_is_its_own_else_the_free_compiler_and_says_why(tmp_path, monkeypatch):
    from decompnet.consoles.ps3 import elf
    from tests.test_ps3 import program

    _setup(monkeypatch, tmp_path)
    ps3 = consoles.get("ps3")
    for top, stamp in (("a", STAMP), ("b", b"4.1.1 (SDK360, $Rev: 3455 $)")):
        toolchains.install("ps3sdk", folder=make_ps3sdk(tmp_path / top, host="win", stamp=stamp), accept_license=True,
                           log=lambda *_: None)
    assert {c.id for c in ps3.compilers} >= {"ps3sdk-270", "ps3sdk-360"}  # (two copies, both listed)

    def info_of(stamp: bytes) -> dict:
        return elf.read_elf(program(sections=True, comment=b"GCC: (GNU) " + stamp + b"\0"))[1]

    info = info_of(b"4.1.1 (SDK360, $Rev: 3455 $)")
    assert info["sdk"] == "SDK360" and info["compiler_guess"] == "PS3-GCC-4"
    assert ps3.default_compiler(info, "") == "ps3sdk-360" and "your SDK copy" in info["compiler_why"]
    assert info_of(b"4.1.1 (CELL 4.1.2.7, RTTI, $Rev: 1830 $)")["sdk"] == "CELL 4.1.2.7"
    info = info_of(b"4.1.1 (SDK420, $Rev: 3547 $)")  # (a generation the user has no copy of)
    assert ps3.default_compiler(info, "") == "ps3dev-gcc"
    assert "SDK420" in info["compiler_why"] and "Setup" in info["compiler_why"]
    assert ps3.default_compiler({"compiler_guess": "PS3DEV"}, "") == "ps3dev-gcc"  # (no stamp: as before)


# ---- your own compiler (kits/owncompiler.py): another build of a pack's compiler, run as that pack runs; a kit per
# console, in its group in Setup

def _own(folder: Path, program: str, data: bytes) -> Path:
    (folder / program).parent.mkdir(parents=True, exist_ok=True)
    (folder / program).write_bytes(data)
    return folder


def _add(kid: str, folder: Path) -> None:
    toolchains.install(kid, folder=folder, accept_license=True, log=lambda *_: None)


def test_your_own_compiler_is_a_card_per_console_and_runs_like_the_pack_its_version_names(tmp_path, monkeypatch):
    _setup(monkeypatch, tmp_path)
    ids = lambda cid: [c.id for c in consoles.get(cid).compilers if "-own-" in c.id]  # noqa: E731
    own = {c.id: c.kits[0] for c in consoles.CONSOLES if c.kits and c.kits[0].startswith("own-")}
    assert set(own) == {"n64", "ps", "ps2", "psp", "gba"}
    # each console's card sits in its packs' group in Setup (the platform its packs say)
    for cid, kid in own.items():
        mine = {toolchains.get(c.id).platform for c in consoles.get(cid).fixed_compilers}
        assert {kits.get(kid).platform} == mine and kits.get(kid).files
    for name, program, data in (("mw", "mwccps2.exe", b"MetroWerks 3.0.1"), ("psp", "mwccpsp.exe", b"3.0.1"),
                                ("gcc", "gcc", b"gcc version 2.7.2")):
        _own(tmp_path / name, program, data)
    with pytest.raises(toolchains.ToolchainError, match="mwccps2.exe"):  # (no PS2 compiler there: says what it wants)
        _add(own["ps2"], tmp_path / "psp")
    _add(own["ps2"], tmp_path / "mw")
    _add(own["psp"], tmp_path / "psp")
    _add(own["n64"], tmp_path / "gcc")
    _add(own["ps"], tmp_path / "gcc")  # (one GCC 2.7.2 folder, set up for both consoles)
    own_n64 = ids("n64")[0]
    assert own_n64 not in {r["id"] for r in toolchains.status()}
    # the CodeWarrior PS2 whose version its program names
    [mw] = ids("ps2")
    assert mw.startswith("mwcps2-3.0.1-own-") and toolchains.known(mw)  # (its id: what the PS2's flags go by)
    assert toolchains.get(mw).flags == toolchains.get("mwcps2-3.0.1").flags
    assert kits.get(own["ps2"]).build(tmp_path / "mw") == f"runs like {toolchains.get('mwcps2-3.0.1').name}"
    assert len(ids("psp")) == 1  # (eleven builds of CodeWarrior PSP run alike: one compiler)
    # KMC's way on the N64, PSY-Q's on the PS1, each console its own
    assert [c.split("-own-")[0] for c in ids("n64")] == ["gcc-2.7.2-kmc"]
    assert len(ids("ps")) == 2 and all("-psx-own-" in c for c in ids("ps")) and not ids("gba")
    # a PSP GCC 1.3.1 holds psp/bin/gcc too, the program 1.7.1 runs: the version its folder names decides, not each
    # program on its own
    psp = _own(_own(tmp_path / "psp131", "bin/psp-gcc", b"psp-gcc 1.3.1"), "psp/bin/gcc", b"gcc")
    assert [c.like for c in kits.get(own["psp"]).compilers(psp)] == ["psp-gcc-1.3.1"]


def test_user_supplied_n64_compiler_is_in_picker_state(tmp_path, monkeypatch):
    from starlette.testclient import TestClient

    from decompnet.app import window
    from decompnet.app.engine import RomNetwork
    from decompnet.app.server import build

    _setup(monkeypatch, tmp_path)
    _add('own-n64', _own(tmp_path / 'compiler', 'gcc', b'gcc version 2.7.2'))
    own = next(c for c in consoles.get('n64').compilers if '-own-' in c.id)
    home = tmp_path / '.decomp'
    home.mkdir()
    net = RomNetwork(home / 'test.db', tmp_path)
    mcp, _, security, _ = build(net, home, 6503, 'picker-secret')
    client = TestClient(mcp.streamable_http_app(transport_security=security, host='127.0.0.1'),
                        base_url='http://127.0.0.1:6503',
                        headers={'User-Agent': window.TOKEN_AGENT + 'picker-secret'})
    state = client.get('/api/state').json()
    assert own.id not in {t['id'] for t in state['toolchains']}
    row = next(t for t in state['compiler_choices'] if t['id'] == own.id)
    n64 = next(c for c in state['consoles'] if c['id'] == 'n64')
    assert row['kind'] == 'compiler' and row['installed'] and row['supported']
    assert 'your copy' in row['name'] and not row['use']  # (the picker said "your own copy" twice)
    assert own.id in {c['id'] for c in n64['compilers']}


@pytest.mark.parametrize('kit_id,folder', [
    ('visualcpp', lambda root: make_vc(root, '9.0.30729.0')),
    ('xdk', lambda root: make_xdk(root, 3911)),
])
def test_pc_and_xbox_kit_compilers_are_in_picker_state(tmp_path, monkeypatch, kit_id, folder):
    from starlette.testclient import TestClient

    from decompnet.app import window
    from decompnet.app.engine import RomNetwork
    from decompnet.app.server import build

    _setup(monkeypatch, tmp_path)
    toolchains.install(kit_id, folder=folder(tmp_path / kit_id), accept_license=True, log=lambda *_: None)
    console = consoles.get('pc' if kit_id == 'visualcpp' else 'xbox')
    own = next(c for c in console.kit_compilers())
    home = tmp_path / '.decomp'
    home.mkdir()
    net = RomNetwork(home / 'test.db', tmp_path)
    mcp, _, security, _ = build(net, home, 6503, 'picker-secret')
    client = TestClient(mcp.streamable_http_app(transport_security=security, host='127.0.0.1'),
                        base_url='http://127.0.0.1:6503',
                        headers={'User-Agent': window.TOKEN_AGENT + 'picker-secret'})
    state = client.get('/api/state').json()
    row = next(t for t in state['compiler_choices'] if t['id'] == own.id)
    assert row['name'] == own.name and not row['use']


@pytest.mark.parametrize("build,text", [("sn-n64-272-0001", b"2.7.2.SN32.3.7 Build 0001"),
                                        ("sn-n64-272-0006", b"cygnus-2.7.2-970404 SN32.3.7.0006 0x0001")])
def test_a_copy_of_an_sn64_build_runs_like_that_build(tmp_path, build, text):
    """#198: the two SN64 2.7.2 builds run alike and their ids name no dotted version, so a copy of build 0006 was
    offered as 0001 (the first). Each is told by how its cc1n64.exe writes its build (`version_mark`); "0x0001", in
    both, names neither."""
    folder = _own(tmp_path / "sn", "cc1n64.exe", b"MZ..." + text + b"...")
    assert [c.like for c in kits.get("own-n64").compilers(folder)] == [build]


@pytest.mark.parametrize("build,text", [("sn-n64-272-0004", b"cygnus-2.7.2-970404 SN32.3.7.0004"),
                                        ("sn-n64-281", b"2.8.1 SN32 BUILD 4.0.0010")])
@pytest.mark.parametrize("host", ["linux-x86_64", "windows-x86_64"])
def test_the_generic_n64_kit_never_calls_another_sn64_build_0001(tmp_path, monkeypatch, build, text, host):
    """#198: a folder of SN64 2.8.1 or 2.7.2 build 0004, added as "your own N64 compiler", was labelled build 0001.
    It is the build its program names; where that profile doesn't run, or for a build nobody here knows, it runs like
    0001 and says so."""
    monkeypatch.setattr(toolchains, "current_platform", lambda: host)
    kit, first = kits.get("own-n64"), toolchains.get("sn-n64-272-0001").name
    [own] = kit.compilers(_own(tmp_path / "sn", "cc1n64.exe", b"MZ..." + text + b"..."))
    if host == "linux-x86_64":
        assert own.like == build and own.name.startswith(toolchains.get(build).name + ", your copy")
        assert own.flags == tuple(toolchains.get(build).flags)
    else:
        assert own.like == "sn-n64-272-0001"
        assert own.name.startswith(f"{toolchains.get(build).name}, run like {first}, your copy")
    [own] = kit.compilers(_own(tmp_path / "new", "cc1n64.exe", b"MZ...2.7.2 SN32.3.7.0009"))
    assert own.like == "sn-n64-272-0001" and own.name.startswith(f"unknown build, run like {first}")


def test_own_n64_gnu_compiler_gets_its_matching_guide(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(kits, 'own_compiler', lambda _: SimpleNamespace(like='gcc-2.8.1-pm'))
    assert consoles.get('n64').up_front_guide('gcc-2.8.1-pm-own-12345678') == 'gcc-variants'


@pytest.mark.parametrize("pack", ["gcc-2.7.2-kmc", "gcc-2.7.2-psx", "ee-gcc-2.96", "mwcps2-2.3.3", "ido-5.3", "agbcc"])
def test_your_copy_of_a_packs_compiler_builds_the_same_object_from_your_folder(tmp_path, monkeypatch, pack):
    """A copy of the pack's own folder, set up as your own compiler, builds byte for byte what the pack does, through
    the pack's whole command (the PS1's maspsx and assembler, wibo for CodeWarrior), read where it is."""
    import shutil

    from decompnet.compiler import compile_source
    from decompnet.project import compiler_config

    if toolchains.installed(pack) is None:
        pytest.skip(f"needs the {pack} pack")
    if toolchains.get(pack).via_vm:  # (a Mac's copy of a Linux pack is its archives, unpacked in the VM: no program)
        pytest.skip(f"{pack} runs in the local Linux VM here: its folder holds no compiler to copy")
    real = toolchains.require(pack).parent
    scratch = tmp_path / "toolchains"
    scratch.mkdir()
    for entry in real.iterdir():  # (the packs it needs besides, as installed; nothing of them is changed)
        (scratch / entry.name).symlink_to(entry)
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(scratch))
    mine = tmp_path / "my compiler"
    shutil.copytree(toolchains.require(pack), mine, symlinks=True)
    console = next(c for c in consoles.CONSOLES if any(x.id == pack for x in getattr(c, "fixed_compilers", ())))
    _add(console.kits[0], mine)
    own = next(c for c in kits.compilers(console.kits) if c.like == pack)
    assert own.version in [c.id for c in console.compilers]
    flags = toolchains.get(pack).flags
    body = "int add(int a, int b) { return a + b * 3; }"
    built = [compile_source(compiler_config(tmp_path, {"compiler": {"toolchain": t, "flags": flags}}), "", body)
             for t in (pack, own.version)]
    assert all(r.ok for r in built), [r.log for r in built]
    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": own.version, "flags": flags}})
    assert any(str(mine.resolve()) in a for a in cfg.cmd) and str(mine.resolve()) in cfg.ro_paths
    assert _code(built[0].obj) == _code(built[1].obj)


def _code(obj: bytes) -> dict:
    """An object's code and data, and its symbols' names: what a match is judged on. (Not the whole file: without a
    sandbox, CI's, each compile's folder has a name of its own, which GCC writes into the object.)"""
    from io import BytesIO

    from elftools.elf.elffile import ELFFile

    elf = ELFFile(BytesIO(obj))
    out = {s.name: s.data() for s in elf.iter_sections() if s.name in (".text", ".data", ".rodata", ".sdata")}
    out["symbols"] = sorted(s.name for s in elf.get_section_by_name(".symtab").iter_symbols()
                            if s["st_info"]["type"] in ("STT_FUNC", "STT_OBJECT"))
    return out


def test_each_installed_pack_is_known_as_itself():
    """A pack's own folder, read as your own copy, runs like that pack alone: its version is read as a whole number
    ("2.96" isn't "3.2"), and from a program's version record (CodeWarrior PS2 3.0.1.145). The PS1's two GCC 2.7.2s
    are one version run two ways: a copy of either is offered as both."""
    from decompnet.kits import owncompiler

    paired = ({"gcc-2.7.2-psx", "gcc-2.7.2-cdk-psx"},
              {"gcc-2.8.1-pm", "gcc-2.8.1-pm-sn-as"})
    checked = 0
    for kit in owncompiler.OWN_COMPILERS:
        for pack in owncompiler.packs(kit.platform):
            if toolchains.installed(pack) is None or toolchains.get(pack).via_vm:
                continue  # (a pack run in the local Linux VM keeps only its archives here: no program to read)
            got = [c.like for c in kit.compilers(toolchains.require(pack))]
            assert got == [pack] or any(pack in pair and set(got) == pair for pair in paired), (pack, got)
            checked += 1
    if not checked:
        pytest.skip("needs a ROM console's compiler pack")


@pytest.mark.parametrize("layout", [
    "VC/bin/amd64", "VC/bin/x86_amd64",
    "VC/Tools/MSVC/14.44/bin/Hostx64/x64", "VC/Tools/MSVC/14.44/bin/Hostx86/x64",
])
def test_an_x64_only_copy_is_discovered_without_an_x86_compiler(tmp_path, layout):
    copy = make_vc(tmp_path / "vs", "19.44.35229.0", layout)
    kit = kits.get("visualcpp")
    assert kit.locate(copy) == copy.resolve()
    assert kit.locate(tmp_path / "vs") == copy.resolve()
    [own] = kit.compilers(copy)
    assert own.version == "own-19.44.35229-x64" and own.runner == "wine"
    assert own.exe == tmp_path / "vs" / layout / "cl.exe"
    assert own.build == kit.build(copy) == "19.44.35229.0"


def test_one_registered_copy_keeps_both_targets_and_reads_their_own_builds(tmp_path, monkeypatch):
    _setup(monkeypatch, tmp_path)
    copy = make_vc(tmp_path / "vs", "19.16.27054.0", "VC/bin/Hostx64/x86")
    make_vc(tmp_path / "vs", "19.16.27055.0", "VC/bin/Hostx64/x64")
    toolchains.install("visualcpp", folder=copy, accept_license=True, log=lambda *_: None)
    own = kits.compilers(("visualcpp",))
    assert {c.version for c in own} == {"own-19.16.27054", "own-19.16.27055-x64"}
    choices = {c.id: c.target for c in consoles.get("pc").compilers}
    assert choices["MSVC/own-19.16.27054"] == "x86"
    assert choices["MSVC/own-19.16.27055-x64"] == "x64"
    assert all(c.runner == "wine" for c in own)


def test_a_2005_to_2013_copy_with_both_x64_compilers_takes_the_cross_one_wibo_runs(tmp_path):
    """A copy with bin/amd64 (a 64-bit cl.exe, which needs wine) and bin/x86_amd64 (a 32-bit cross compiler, which
    wibo runs) gives one x64 compiler: the cross one. 2015's both need wine, so it keeps bin/amd64."""
    copy = make_vc(tmp_path / "2008", "15.0.30729.1", "VC/bin/amd64")
    make_vc(tmp_path / "2008", "15.0.30729.1", "VC/bin/x86_amd64")
    [own] = kits.get("visualcpp").compilers(copy)
    assert own.version == "own-15.0.30729-x64" and own.runner == "wibo"
    assert own.exe == tmp_path / "2008" / "VC" / "bin" / "x86_amd64" / "cl.exe"
    copy = make_vc(tmp_path / "2015", "19.0.24215.1", "VC/bin/amd64")
    make_vc(tmp_path / "2015", "19.0.24215.1", "VC/bin/x86_amd64")
    [own] = kits.get("visualcpp").compilers(copy)
    assert own.runner == "wine" and own.exe == tmp_path / "2015" / "VC" / "bin" / "amd64" / "cl.exe"
    for blank, kept in (("x86_amd64", "amd64"), ("amd64", "x86_amd64")):  # (a c2.dll with no version: the other one)
        copy = make_vc(tmp_path / blank, "15.0.30729.1", "VC/bin/amd64")
        make_vc(tmp_path / blank, "15.0.30729.1", "VC/bin/x86_amd64")
        (copy / "bin" / blank / "c2.dll").write_bytes(b"")
        [own] = kits.get("visualcpp").compilers(copy)
        assert own.exe == copy / "bin" / kept / "cl.exe" and own.runner == ("wine" if kept == "amd64" else "wibo")
        # (an x64-only copy: its build and Setup's line read the folder compilers() takes)
        assert kits.get("visualcpp").build(copy) == "15.0.30729.1"
        assert kits.get("visualcpp").verify(copy).startswith("Visual C++ 2008 SP1 (15.0.30729.1)")


@pytest.mark.parametrize("blank,kept,x86,build,product", [
    # (2015 and 2017, each with its 32-bit compiler or as an x64-only copy: the whole one beside the version-less one
    # is the copy's compiler, and Setup gives the copy's build)
    ("VC/bin/amd64", "VC/bin/x86_amd64", "VC/bin", "19.0.24215.1", "Visual C++ 2015 Update 3.1"),
    ("VC/Tools/MSVC/14.16.27023/bin/Hostx64/x64", "VC/Tools/MSVC/14.16.27023/bin/Hostx86/x64",
     "VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86", "19.16.27023.0", "Visual C++ 2017")])
@pytest.mark.parametrize("x86_compiler", [True, False])
def test_a_copy_passes_over_a_version_less_compiler_for_a_whole_one_beside_it(tmp_path, blank, kept, x86, build,
                                                                             product, x86_compiler):
    """#349's note says a c2.dll with no version resource is a broken or partly copied install. When the copy has a
    whole compiler beside it, that is the one used: the copy gives its target, and Setup gives its build, where before
    it offered nothing for the target and told the user to install the copy again."""
    top = tmp_path / "vs"
    if x86_compiler:  # (a copy with its 32-bit compiler too, or an x64-only one; its folder first: VC/bin holds both)
        make_vc(top, build, x86)
    copy = make_vc(top, build, kept)
    make_vc(top, build, blank)
    (top / blank / "c2.dll").write_bytes(b"")
    kit = kits.get("visualcpp")
    x64 = [c for c in kit.compilers(copy) if c.version.endswith("-x64")]
    assert [c.exe for c in x64] == [top / kept / "cl.exe"] and all(c.runner == "wine" for c in x64)
    if x86_compiler:
        assert [c.exe for c in kit.compilers(copy) if not c.version.endswith("-x64")] == [top / x86 / "cl.exe"]
    assert kit.build(copy) == build
    said = kit.verify(copy)
    assert said.startswith(f"{product} ({build})") and "no version resource" not in said


def test_a_2017_copy_with_a_version_less_x86_compiler_uses_the_other_x86_one(tmp_path):
    """The same where both folders are 32-bit ones (Hostx86/x86 version-less, Hostx64/x86 whole): the copy still gives
    a 32-bit compiler, and Setup gives its build."""
    top = tmp_path / "vs"
    copy = make_vc(top, "19.16.27023.0", "VC/Tools/MSVC/14.16.27023/bin/Hostx64/x86")
    make_vc(top, "19.16.27023.0", "VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86")
    (top / "VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86/c2.dll").write_bytes(b"")
    kit = kits.get("visualcpp")
    [own] = kit.compilers(copy)
    assert own.exe == top / "VC/Tools/MSVC/14.16.27023/bin/Hostx64/x86/cl.exe" and own.runner == "wine"
    assert kit.build(copy) == "19.16.27023.0" and "no version resource" not in kit.verify(copy)


def test_a_copy_whose_x86_compiler_has_no_version_names_its_build_from_the_x64_one(tmp_path):
    """A 2017 copy whose 32-bit compiler is the version-less one still names its build from the 64-bit one: 64-bit
    games can use it, and Setup says which build the copy is."""
    top = tmp_path / "vs"
    copy = make_vc(top, "19.16.27023.0", "VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86")
    make_vc(top, "19.16.27023.0", "VC/Tools/MSVC/14.16.27023/bin/Hostx64/x64")
    (top / "VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86/c2.dll").write_bytes(b"")
    kit = kits.get("visualcpp")
    assert kit.build(copy) == "19.16.27023.0"
    assert all(c.version.endswith("-x64") for c in kit.compilers(copy))
    said = kit.verify(copy)
    assert said.startswith("Visual C++ 2017 (19.16.27023.0)") and "no version resource" not in said


def test_a_copy_whose_only_x64_compilers_have_no_version_names_the_first_folder(tmp_path):
    """With no whole folder anywhere the copy is still found and added, gives no 64-bit compiler, and Setup names the
    first folder, as #349 left it."""
    top = tmp_path / "vs"
    copy = make_vc(top, "19.0.24215.1", "VC/bin")
    for layout in ("VC/bin/amd64", "VC/bin/x86_amd64"):
        make_vc(top, "19.0.24215.1", layout)
        (top / layout / "c2.dll").write_bytes(b"")
    kit = kits.get("visualcpp")
    assert not any(c.version.endswith("-x64") for c in kit.compilers(copy))
    said = kit.verify(copy)
    assert said.startswith("Visual C++ 2015 Update 3.1 (19.0.24215.1)")
    assert "its 64-bit compiler (bin/amd64) has a c2.dll with no version resource" in said


def test_an_x64_only_copy_whose_compilers_have_no_version_says_it_cant_tell(tmp_path):
    """An x64-only copy has no 32-bit build to name it by: with nothing whole to read, Setup says it can't tell which
    build the copy is, as #349 left it."""
    top = tmp_path / "vs"
    copy = make_vc(top, "19.16.27023.0", "VC/bin/amd64")
    make_vc(top, "19.16.27023.0", "VC/bin/x86_amd64")
    for layout in ("VC/bin/amd64", "VC/bin/x86_amd64"):
        (top / layout / "c2.dll").write_bytes(b"")
    kit = kits.get("visualcpp")
    assert kit.compilers(copy) == [] and kit.build(copy) is None
    assert kit.verify(copy) == "its c2.dll has no version resource: decompdecomp can't tell which build it is"


def test_locate_takes_a_toolset_with_a_whole_compiler_over_a_version_less_one(tmp_path):
    """locate takes a Visual Studio's newest toolset, but one whose only compiler has no version resource gives a copy
    with nothing to read: a whole toolset beside it is taken instead, and Setup names the newest one to add."""
    vs = tmp_path / "vs"
    versionless = make_vc(vs, "19.29.30133.0", "VC/Tools/MSVC/14.29.30133/bin/Hostx86/x86")
    whole = make_vc(vs, "19.16.27023.0", "VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86")
    (vs / "VC/Tools/MSVC/14.29.30133/bin/Hostx86/x86/c2.dll").write_bytes(b"")
    kit = kits.get("visualcpp")
    assert kit.locate(vs) == whole.resolve() and kit.locate(versionless) == versionless.resolve()
    # (an x64-only newest toolset is passed over too, for one whose x64 compiler is whole: build() and compilers() read
    # that one, where the version-less one would give the copy nothing)
    only = tmp_path / "x64"
    make_vc(only, "19.16.27023.0", "VC/Tools/MSVC/14.16.27023/bin/Hostx64/x64")
    make_vc(only, "19.29.30133.0", "VC/Tools/MSVC/14.29.30133/bin/Hostx64/x64")
    (only / "VC/Tools/MSVC/14.29.30133/bin/Hostx64/x64/c2.dll").write_bytes(b"")
    assert kit.locate(only).name == "14.16.27023"


def test_setup_names_the_other_toolsets_of_a_visual_studio(tmp_path, monkeypatch):
    """locate takes a Visual Studio's newest toolset: one with 14.16 (v141) beside 14.29 gives 14.29 alone, so Setup
    says how to add the other, and stops saying it once that one is a copy too."""
    _setup(monkeypatch, tmp_path)
    vs = tmp_path / "vs"
    new = make_vc(vs, "19.29.30133.0", "VC/Tools/MSVC/14.29.30133/bin/Hostx86/x86")
    old = make_vc(vs, "19.16.27023.0", "VC/Tools/MSVC/14.16.27023/bin/Hostx86/x86")
    kit = kits.get("visualcpp")
    assert kit.locate(vs) == new.resolve() and kit.locate(old) == old.resolve()
    said = kit.verify(new.resolve())
    assert "also has the 14.16.27023 toolset: a copy is one toolset" in said and "VC/Tools/MSVC/<version>" in said
    assert "also has the 14.29.30133 toolset" in kit.verify(old.resolve())
    for picked in (vs, old):
        toolchains.install("visualcpp", folder=picked, accept_license=True, log=lambda *_: None)
    assert "toolset" not in kit.verify(new.resolve()) and "toolset" not in kit.verify(old.resolve())
    older = make_vc(tmp_path / "vs2008", "15.0.30729.1", "VC/bin")  # (one copy per Visual Studio until 2017)
    assert kit.other_toolsets(older.resolve()) == []


def test_the_2017_cross_finds_mspdbcore_when_only_the_pdb_server_is_beside_cl(tmp_path):
    """Review of #236: mspdbsrv.exe is the server cl spawns, not the DLL it loads, so a Hostx86/x64 folder holding
    only the server (the 2017 copy that showed C1356) must still send the search on to the sibling Hostx86/x86's mspdbcore.dll."""
    mod = _pc_compile_module()
    host = tmp_path / "bin" / "Hostx86"
    (host / "x64").mkdir(parents=True)
    (host / "x86").mkdir()
    (host / "x64" / "cl.exe").write_bytes(b"")
    (host / "x64" / "mspdbsrv.exe").write_bytes(b"")
    (host / "x86" / "mspdbcore.dll").write_bytes(b"")
    assert str(host / "x86") in mod._dll_dirs(str(host / "x64" / "cl.exe"))


def test_kits_compilers_skips_an_unreadable_copy_and_keeps_the_rest(tmp_path, monkeypatch):
    """Review of #236: a copy whose file can't be read raises OSError out of its kit's compilers(); kits.compilers
    catches it per copy and carries on, so one unreadable copy never hides a readable copy later in the scan."""
    good = make_vc(tmp_path / "vc", "15.0.30729.1", "VC/bin/amd64")

    class Unreadable:
        def compilers(self, at, taken=None):
            raise PermissionError(13, "Permission denied", "lib/xapilib.lib")

    real_get = kits.get
    monkeypatch.setattr(kits, "folders",
                        lambda kid: {"xdk": [tmp_path / "bad"], "visualcpp": [good.resolve()]}.get(kid, []))
    monkeypatch.setattr(kits, "get", lambda kid: Unreadable() if kid == "xdk" else real_get(kid))
    out = kits.compilers([k.id for k in kits.KITS])
    assert any(c.version == "own-15.0.30729-x64" for c in out)  # the readable copy survived the unreadable one


def test_build_env_keeps_wine_for_a_readable_copy_despite_an_unreadable_sibling(tmp_path, monkeypatch):
    """Review of #236: one registered copy with a file that can't be read must not drop the wine environment a
    readable own copy needs -- kits.compilers skips the unreadable copy, not the whole scan, so build_env still
    returns the wine env rather than {}."""
    from decompnet import wine

    good = make_vc(tmp_path / "vc", "15.0.30729.1", "VC/bin/amd64")  # a native-x64 own copy -> runner "wine"
    bad = tmp_path / "xdk"
    (bad / "include").mkdir(parents=True)
    (bad / "include" / "xtl.h").write_bytes(b"")
    (bad / "bin" / "vc71").mkdir(parents=True)
    (bad / "bin" / "vc71" / "cl.exe").write_bytes(b"")
    (bad / "lib").mkdir()
    unreadable = bad.resolve() / "lib" / "xapilib.lib"
    unreadable.write_bytes(b"XAPILIB\0" + b"\0" * 16)
    read_bytes = Path.read_bytes

    def denied(self):  # (raised here, not left to chmod: root reads a file whatever its mode)
        if self == unreadable:
            raise PermissionError(13, "Permission denied", str(self))
        return read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", denied)
    with pytest.raises(PermissionError):
        kits.get("xdk").compilers(bad.resolve())  # the copy does stop its own kit's scan

    places = {"visualcpp": [good.resolve()], "xdk": [bad.resolve()]}
    monkeypatch.setattr(kits, "folders", lambda kid: places.get(kid, []))
    monkeypatch.setattr(wine, "needed", lambda: True)
    monkeypatch.setattr(wine, "find", lambda: "/opt/wine/bin/wine")
    monkeypatch.setattr(toolchains, "registry", lambda: {})
    env = wine.build_env()
    assert env.get("DECOMPNET_WINE") == "/opt/wine/bin/wine"  # the good copy's wine survived the unreadable sibling


# ---------------------------------------------------------- copies that share a build number (Visual C++ 2005 RTM/SP1)
def _vc_copy(top: Path, build: str) -> Path:
    """A copy with an x86 and an x64 compiler, both of `build`."""
    copy = make_vc(top, build, "VC/bin")
    make_vc(top, build, "VC/bin/x86_amd64")
    return copy


def _install_visualcpp(*folders) -> None:
    for folder in folders:
        toolchains.install("visualcpp", folder=folder, accept_license=True, log=lambda *_: None)


def test_two_2005_copies_that_share_a_build_number_are_both_offered(tmp_path, monkeypatch):
    """2005's RTM and SP1 are both 14.0.50727: the id names the whole file version for the second copy, so both are
    listed, each with its own cl.exe, and the first copy keeps today's id."""
    _setup(monkeypatch, tmp_path)
    rtm = _vc_copy(tmp_path / "rtm", "14.0.50727.42")
    sp1 = _vc_copy(tmp_path / "sp1", "14.0.50727.762")
    _install_visualcpp(rtm, sp1)
    own = {c.version: c for c in kits.compilers(("visualcpp",))}
    assert set(own) == {"own-14.0.50727", "own-14.0.50727-x64", "own-14.0.50727.762", "own-14.0.50727.762-x64"}
    assert own["own-14.0.50727"].exe == rtm / "bin/cl.exe"
    assert own["own-14.0.50727.762"].exe == sp1 / "bin/cl.exe"
    assert own["own-14.0.50727-x64"].exe == rtm / "bin/x86_amd64/cl.exe"
    assert own["own-14.0.50727.762-x64"].exe == sp1 / "bin/x86_amd64/cl.exe"
    assert own["own-14.0.50727.762"].name.endswith("(14.0.50727.762)")  # (and the name still says SP1's build)
    ids = {c.id for c in consoles.get("pc").compilers}
    assert {"MSVC/own-14.0.50727", "MSVC/own-14.0.50727.762", "MSVC/own-14.0.50727-x64",
            "MSVC/own-14.0.50727.762-x64"} <= ids
    assert pc.own_versions(pc.own_compiler_args(own.values())) == set(own)  # (configure.py is told all four)


def test_the_copy_registered_second_under_a_build_number_names_itself_whole(tmp_path, monkeypatch):
    """The order decides which copy keeps the three-number id: SP1 first, the same way round."""
    _setup(monkeypatch, tmp_path)
    rtm = _vc_copy(tmp_path / "rtm", "14.0.50727.42")
    sp1 = _vc_copy(tmp_path / "sp1", "14.0.50727.762")
    _install_visualcpp(sp1, rtm)
    own = {c.version: c for c in kits.compilers(("visualcpp",))}
    assert set(own) == {"own-14.0.50727", "own-14.0.50727-x64", "own-14.0.50727.42", "own-14.0.50727.42-x64"}
    assert own["own-14.0.50727"].exe == sp1 / "bin/cl.exe"
    assert own["own-14.0.50727.42"].exe == rtm / "bin/cl.exe"


def test_one_copy_alone_keeps_the_three_number_id(tmp_path, monkeypatch):
    _setup(monkeypatch, tmp_path)
    copy = _vc_copy(tmp_path / "vs", "14.0.50727.762")
    _install_visualcpp(copy)
    assert {c.version for c in kits.compilers(("visualcpp",))} == {"own-14.0.50727", "own-14.0.50727-x64"}
    assert {c.version for c in kits.get("visualcpp").compilers(copy)} == {"own-14.0.50727", "own-14.0.50727-x64"}


def test_one_build_in_two_folders_still_gives_one_compiler_per_target(tmp_path, monkeypatch):
    """The same build set up twice is one compiler, the first copy's: no id changes for it."""
    _setup(monkeypatch, tmp_path)
    a = _vc_copy(tmp_path / "a", "19.16.27054.0")
    b = _vc_copy(tmp_path / "b", "19.16.27054.0")
    _install_visualcpp(a, b)
    own = {c.version: c for c in kits.compilers(("visualcpp",))}
    assert set(own) == {"own-19.16.27054", "own-19.16.27054-x64"}
    assert own["own-19.16.27054"].exe == a / "bin/cl.exe"


def test_removing_the_first_copy_gives_the_second_todays_id_again(tmp_path, monkeypatch):
    _setup(monkeypatch, tmp_path)
    rtm = _vc_copy(tmp_path / "rtm", "14.0.50727.42")
    sp1 = _vc_copy(tmp_path / "sp1", "14.0.50727.762")
    _install_visualcpp(rtm, sp1)
    toolchains.remove_local("visualcpp", rtm.resolve())
    assert {c.version for c in kits.compilers(("visualcpp",))} == {"own-14.0.50727", "own-14.0.50727-x64"}
