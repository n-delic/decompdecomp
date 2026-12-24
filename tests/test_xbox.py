"""The original Xbox (consoles/xbox/): an XBE read, made a Windows program at the same addresses (pe_view) that the PC
path takes as it is, the same game from its disc image, kernel calls named and matched, and the XDK's library
sections set aside. On the demo game (projects/demo-xbox), so it skips without Visual C++ (the `msvc` pack); the
import also needs Ghidra. tests/test_consoles.py runs the demo through every console's path besides."""

import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from decompnet import consoles, toolchains
from decompnet.app.engine import RomNetwork
from decompnet.consoles.pc import scratch as pc
from decompnet.consoles.xbox import XBOX, xdvdfs
from decompnet.consoles.xbox import scratch as xbox
from decompnet.forks.project import ForkError, ForkProject
from tests.test_kits import make_xdk

DEMO = Path(__file__).resolve().parent.parent / "projects" / "demo-xbox"
KERNEL_CALL = """extern "C" __declspec(dllimport) long __stdcall NtClose(void *handle);

s32 {name}(void *handle) {{
    return NtClose(handle);
}}
"""


def _installed(*tools) -> bool:
    return all(toolchains.installed(t) is not None for t in tools)


@pytest.fixture(scope="module")
def demo():
    if not _installed("msvc", "wibo"):
        pytest.skip("the Xbox demo is built with Visual C++ 7.1 (the msvc pack) through wibo")
    key = DEMO / "build" / "demo.json"
    if not key.exists():
        subprocess.run([sys.executable, str(DEMO / "build.py")], check=True)
    built = json.loads(key.read_text())
    return DEMO / "build" / built["game"], built["symbols"]


def _xiso(xbe: bytes) -> bytes:
    """An XISO holding only default.xbe (the filesystem from byte 0: its descriptor at sector 32, the root at 33)."""
    S = xdvdfs.SECTOR
    name = b"default.xbe"
    root = struct.pack("<HHIIBB", 0, 0, 34, len(xbe), 0x80, len(name)) + name
    img = bytearray(34 * S + len(xbe))
    img[32 * S:32 * S + 20] = xdvdfs.MAGIC
    struct.pack_into("<II", img, 32 * S + 0x14, 33, len(root))
    img[33 * S:33 * S + len(root)] = root
    img[34 * S:] = xbe
    return bytes(img)


def test_an_xbe_reads_and_its_pe_view_is_the_same_program(demo, monkeypatch):
    monkeypatch.setattr(xbox.sys, "platform", "linux")  # (on Windows an XDK's own 7.1 may be chosen: below)
    game, symbols = demo
    data = game.read_bytes()
    xbe = xbox.read_xbe(data)
    assert (xbe.title, xbe.title_code, xbe.keys, xbox.xdk_build(xbe)) == ("Demo Quest", "DQ-001", "retail", 5849)
    assert xbe.entry == symbols["_start"] and xbe.kernel_thunk == symbols["_xboxkrnl_thunks"]
    pe = pc.read_pe(xbox.pe_view(data))
    assert pe.entry == xbe.entry and pe.image_base < xbe.base  # (the PE's own headers below: nothing moves)
    for s in xbe.sections:  # every section's bytes at its own address, code where the XBE has code
        assert pe.read(s.va, s.size) == data[s.offset:s.offset + s.size]
        assert pe.section_at(s.va).code == s.code
    assert pe.imports == {symbols["_xboxkrnl_thunks"]: "NtClose"}
    assert xbox.game_info(game)["compiler"] == "7.1"


def test_a_disc_image_is_the_same_game(demo, tmp_path):
    game, _ = demo
    disc = tmp_path / "game.iso"
    disc.write_bytes(_xiso(game.read_bytes()))
    assert consoles.identify(disc) is XBOX and consoles.identify(game) is XBOX
    assert XBOX.identity(disc) == XBOX.identity(game)
    assert XBOX.upload_name(game.read_bytes()) == "default.xbe" and XBOX.upload_name(disc.read_bytes()) == "game.iso"
    # a saved project's program is made again from either, and only from the same game
    sha1 = XBOX.identity(game)
    dest = tmp_path / "orig" / "demoquest.exe"
    assert XBOX.prepare_fork_game(disc, dest, sha1) and hashlib.sha1(dest.read_bytes()).hexdigest() == sha1
    with pytest.raises(ForkError, match="isn't this project's game"):
        XBOX.prepare_fork_game(game, dest, "0" * 40)


def test_a_damaged_xbe_says_which_field(demo):
    data = bytearray(demo[0].read_bytes())
    struct.pack_into("<I", data, 0x120, 0x7FFF0000)  # the section headers' address, far outside the file
    with pytest.raises(ForkError, match="section headers"):
        xbox.read_xbe(bytes(data))


def test_a_damaged_xbe_or_its_disc_has_no_identity(tmp_path):
    """Without the demo (CI): an XBE whose entry point doesn't decode, and a disc image holding it, are no game
    rooms can tell (None, as for any file that isn't an Xbox game), not an error."""
    data = xbox.MAGIC + bytes(xbox.HEAD_BYTES)
    assert xbox.is_xbe(data[:xbox.HEAD_BYTES])
    xbe, disc = tmp_path / "default.xbe", tmp_path / "game.iso"
    xbe.write_bytes(data)
    disc.write_bytes(_xiso(data))
    assert consoles.identify(disc) is XBOX
    assert XBOX.identity(xbe) is None and XBOX.identity(disc) is None


def _tiny_xbe(code: bytes, vsize: int) -> bytes:
    """An XBE (retail keys) whose one section, .text at 0x11000, is `code`, `vsize` bytes of it mapped: the headers
    at the base address 0x10000 (the section headers at 0x10180, its name at 0x101C0, the certificate at 0x10200),
    the section from 0x1000 in the file. Its kernel thunk table is empty, at 0x11100."""
    base, text, headers = 0x10000, 0x11000, 0x1000
    head = bytearray(headers)
    head[:4] = xbox.MAGIC
    struct.pack_into("<8I", head, 0x104, base, headers, text + len(code) - base, xbox.IMAGE_HEADER, 0, base + 0x200, 1,
                     base + 0x180)
    struct.pack_into("<I", head, 0x128, text ^ xbox.KEYS["retail"][0])  # the entry point
    struct.pack_into("<I", head, 0x158, text + 0x100 ^ xbox.KEYS["retail"][1])  # the kernel thunk table
    struct.pack_into("<9I", head, 0x180, xbox.EXECUTABLE, text, vsize, headers, len(code), base + 0x1C0, 0, 0, 0)
    head[0x1C0:0x1C6] = b".text\0"
    return bytes(head) + code


def test_an_xbes_sweep_stops_where_its_loaded_code_ends():
    """Review of #302: the view writes each section's VirtualSize as at least its bytes in the file (its SHA-1 is the
    game's identity, so it can't say less), so the PC path's bound at the loaded code didn't apply to XBEs. read_pe
    reads the XBE's own VirtualSize from the XBE inside the view: .text 0x20 bytes of 0x200 in the file, a
    `push ebp; mov ebp, esp; pop ebp; ret` at +0x20, which the loader never maps. The view's bytes are as they were."""
    code = bytearray(0x200)
    code[:0x20] = bytes.fromhex("31c0c3").ljust(0x20, b"\xcc")  # xor eax, eax; ret
    code[0x20:0x25] = bytes.fromhex("558bec5dc3")
    data = _tiny_xbe(bytes(code), 0x20)
    view = xbox.pe_view(data)
    assert hashlib.sha1(view).hexdigest() == "c52045a9d3b6519e6f62e8b15faa83fffa2277de"  # (as on main)
    pe = pc.read_pe(view)
    text = pe.section_at(0x11000)
    assert (text.va, text.vsize, text.size, text.loaded_size) == (0x11000, 0x20, 0x200, 0x20)
    assert pe.section_at(0x11020) is text  # (still in the section: only what the sweep reads stops)
    rows = [{"entry": 0x11000, "end": 0x11003, "name": "FUN_00011000", "source": "DEFAULT", "purge": 0,
             "convention": "__cdecl"}]
    assert [(f.addr, f.size) for f in pc.analyse(pe, rows)] == [(0x11000, 3)]
    data = _tiny_xbe(bytes(code), 0)  # (no VirtualSize: the file's size, and the sweep reads all of it)
    pe = pc.read_pe(xbox.pe_view(data))
    assert pe.section_at(0x11000).loaded_size == 0x200
    assert [(f.addr, f.size) for f in pc.analyse(pe, rows)] == [(0x11000, 3), (0x11020, 5)]


def test_the_xdks_library_sections_are_set_aside(demo, tmp_path):
    xbe = xbox.read_xbe(demo[0].read_bytes())
    assert xbox.library_sections(xbe) == set()
    xbe.sections[0].name = "DSOUND"  # (the demo's .text, as if the XDK's DirectSound had linked it)
    assert xbox.library_sections(xbe) == {"DSOUND"}
    xbe.sections[2].name = "XAPILIB"  # named after a library of the version table, but data: not code
    assert xbox.library_sections(xbe) == {"DSOUND"}
    xbe.sections[0].name = "BINK32A"  # RAD's Bink video, licensed middleware, in sections of its own
    assert xbox.library_sections(xbe) == {"BINK32A"}


@pytest.mark.parametrize("build, compiler", [(5849, "7.1"), (5933, "7.1"), (4627, "7.0"), (3911, "7.0")])
def test_the_xdk_build_names_the_compiler(demo, tmp_path, build, compiler, monkeypatch):
    monkeypatch.setattr(xbox.sys, "platform", "linux")  # (on Windows an XDK's own 7.1 may be chosen: below)
    data = bytearray(demo[0].read_bytes())
    libs = xbox._u32(data, 0x164) - xbox.BASE
    for i in range(xbox._u32(data, 0x160)):  # every library of the version table from that XDK
        struct.pack_into("<H", data, libs + 16 * i + 12, build)
    game = tmp_path / "default.xbe"
    game.write_bytes(data)
    info = xbox.game_info(game)
    assert info["compiler"] == compiler and str(build) in info["compiler_why"]


@pytest.fixture(scope="module")
def project(demo, tmp_path_factory):
    if not _installed("objdiff-cli", "ghidra"):
        pytest.skip("an Xbox import needs objdiff and Ghidra")
    work = tmp_path_factory.mktemp("xbox")
    net = RomNetwork(work / "app.db", work)
    return net, net.import_rom(demo[0], confirmed=True, log=lambda *_: None)


def test_a_kernel_call_is_an_import_and_c_calling_it_matches(demo, project):
    _, symbols = demo
    net, slug = project
    pid = net.project_row(slug)["id"]
    address = f"{symbols['_close_handle']:08X}"  # (a project's functions go by their address)
    name = next(r["name"] for r in net.store.all("SELECT name FROM functions WHERE project_id=?", pid)
                if address in r["name"].upper())
    fp = net.forks.get(slug)[1]
    info = json.loads((fp.root / "config" / "demoquest" / "functions.json").read_text())
    entry = next(fn for fns in info["units"].values() for fn in fns if fn["name"] == name)
    assert [r[2] for r in entry["relocs"]] == ["__imp__NtClose"]
    agent, _ = net.local_agent("xbox-agent")
    net.claim(agent, slug, name)
    res = net.attempt(agent, name, KERNEL_CALL.format(name=name.lstrip("_")), slug)
    assert res["matched"], res["text"]


def test_search_flags_tries_named_visual_cpp_71_flags_on_a_file(demo, project):
    """An Xbox game's files build through the PC's project, with flags of their own: search_flags takes the flags
    Visual C++ 7.1 takes (/G7 is 7.1's), refuses the others, and keeps the one that matches."""
    _, symbols = demo
    net, slug = project
    xbox = consoles.get("xbox")
    address = f"{next(a for s, a in symbols.items() if 'mix_score' in s):08X}"
    name = next(r["name"] for r in net.store.all("SELECT name FROM functions WHERE project_id=?",
                                                 net.project_row(slug)["id"]) if address in r["name"].upper())
    _, fp, _ = net.forks.get(slug)
    source = fp.unit(net._function(name, slug)["unit"]).source
    # (its C name without what the row's convention added: Ghidra may have taken it for __fastcall, @func_X@8, or
    # missed it, and the import found it as __cdecl code, _func_X)
    code = f"int __fastcall {name.lstrip('_@').split('@')[0]}(int a, int b) {{\n    return (a * 31) ^ (b >> 3);\n}}\n"
    agent, _ = net.local_agent("xbox-agent")
    xbox.set_file_flags(fp, source, ["/Od"])
    with pytest.raises(Exception, match=r"isn't taken by Visual C\+\+ \.NET 2003 \(7\.1\) for x86"):
        net.search_flags(agent, slug, name, source=code, flags="/hotpatch")
    said = net.search_flags(agent, slug, name, source=code, flags="/G7")
    assert "none matches" in said and xbox.file_flags(fp, source) == ["/Od"], said
    said = net.search_flags(agent, slug, name, source=code, flags="/O2")
    assert "is built with them from now on" in said and xbox.file_flags(fp, source) == ["/O2"], said


def test_the_rebuild_gives_back_the_xbe(demo, project):
    net, slug = project
    assert net.forks.check_rom(slug, log=lambda *_: None)["identical"]
    rebuilt = net.forks.get(slug)[1].root / "build" / "demoquest" / "default.xbe"
    assert rebuilt.read_bytes() == demo[0].read_bytes()  # (your copy's XBE, byte for byte, its code from the C)


def test_an_early_game_builds_with_its_own_xdks_compiler(demo, tmp_path, monkeypatch):
    """Before XDK 5233 each XDK shipped a Visual C++ 7.0 build of its own (13.00.9254 in 3911, not the pack's 9466):
    with the user's XDK of that build set up, the game builds with it."""
    data = bytearray(demo[0].read_bytes())
    libs = xbox._u32(data, 0x164) - xbox.BASE
    for i in range(xbox._u32(data, 0x160)):
        struct.pack_into("<H", data, libs + 16 * i + 12, 3911)
    game = tmp_path / "default.xbe"
    game.write_bytes(data)
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    for build in (4361, 3911):  # (two XDKs set up: the game's is the one picked, whichever was added first)
        toolchains.install("xdk", folder=make_xdk(tmp_path / f"xdk{build}", build), accept_license=True,
                           log=lambda *_: None)
    info = xbox.game_info(game)
    assert info["compiler"] == "xdk-3911" and "XDK 3911" in info["compiler_why"] and info["xdk_build"] == 3911
    assert {c.id for c in consoles.get("xbox").compilers} >= {"MSVC/xdk-3911", "MSVC/xdk-4361"}
    toolchains.remove_local("xdk", (tmp_path / "xdk3911" / "xbox").resolve())
    info = xbox.game_info(game)  # no copy of the game's XDK: the nearest the pack has, and what to set up
    assert info["compiler"] == "7.0" and "XDK 3911 in Setup" in info["compiler_why"]


def test_only_visual_cpp_71_builds_with_arch_sse():
    assert "/arch:SSE" in xbox.cl_flags("7.1")
    assert "/arch:SSE" not in xbox.cl_flags("7.0") and "/arch:SSE" not in xbox.cl_flags("xdk-3911")


def test_on_windows_a_71_game_builds_with_the_xdks_own_copy_of_71(demo, tmp_path, monkeypatch):
    """The msvc pack's 7.1 cl.exe doesn't start on Windows itself (its runtime, MSVCR71.dll, isn't in the pack; wibo
    has it built in on Linux): every first build of an Xbox game failed there. The XDK's copy of the same build has
    the runtime beside it, so on Windows the game builds with it, with 7.1's flags; without one, the import says why
    the build will fail and what to set up."""
    monkeypatch.setattr(xbox.sys, "platform", "win32")
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(tmp_path / "toolchains"))
    info = xbox.game_info(demo[0])
    assert info["compiler"] == "7.1" and "MSVCR71.dll" in info["compiler_why"]  # (no XDK set up yet)
    toolchains.install("xdk", folder=make_xdk(tmp_path / "xdk5849", 5849, "13.10.3077.0"), accept_license=True,
                       log=lambda *_: None)
    info = xbox.game_info(demo[0])
    assert info["compiler"] == "xdk-5849" and "your XDK's own copy" in info["compiler_why"]
    assert "/arch:SSE" in xbox.cl_flags("xdk-5849")
    monkeypatch.setattr(xbox.sys, "platform", "linux")
    assert xbox.game_info(demo[0])["compiler"] == "7.1"  # (the pack's, through wibo, elsewhere)


def test_an_xbox_imports_first_builds_name_the_xbox(tmp_path, monkeypatch):
    """An Xbox game's import is the PC's (pc.create(platform="xbox")), and its first builds run before the manifest
    says the console: each names the Xbox, so they get its build environment (wine for link-time code generation,
    which the PC's gives only when a pack needs it), not the PC's. Without a compiler: what the import asks of them."""
    root = tmp_path / "project"
    root.mkdir()
    asked = []
    monkeypatch.setattr(ForkProject, "run", lambda self, cmd, **k: (asked.append(k.get("platform")), (True, ""))[1])
    pc._run(["ninja", "prepare"], root, "the first build", log=lambda _: None, platform="xbox")
    assert pc._header_compiles(root, "TEST", "text_00401000", log=lambda _: None, platform="xbox")
    assert asked == ["xbox", "xbox"]
