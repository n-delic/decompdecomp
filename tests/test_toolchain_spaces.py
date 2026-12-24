"""Toolchains in a folder with a space in its path, as a Mac's are (~/Library/Application Support/decompnet), and a
Windows user's whose name has one: what puts their paths in a command line unquoted gets them by a path without one.
The compilers here are empty files; the real ones run in tests/test_gc.py and tests/test_ps2.py."""

import os
import sys
from pathlib import Path

import pytest

from decompnet import toolchains, wsl
from decompnet.consoles.gc_wii import scratch
from decompnet.project import compiler_config


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A Mac's home with everything installed: its toolchains' folder."""
    if sys.platform == "win32":
        pytest.skip("only a Mac gets a link, and Windows may refuse one")
    root = tmp_path / "Library" / "Application Support" / "decompnet" / "toolchains"
    for file in ("dtk/dtk", "gc-wii-binutils/powerpc-eabi-as", "mwcc/GC/1.3.2/mwcceppc.exe", "objdiff-cli/objdiff-cli",
                 "sjiswrap/sjiswrap.exe", "wibo/wibo", "ee-gcc-2.95.2/bin/ee-gcc.exe", "ee-gcc-2.95.3/bin/ee-gcc.exe"):
        (root / file).parent.mkdir(parents=True, exist_ok=True)
        (root / file).touch()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("DECOMPNET_TOOLCHAINS", str(root))
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(toolchains, "current_platform", lambda: "macos-arm64")
    monkeypatch.setattr(toolchains, "installed", lambda *a, **k: {})
    monkeypatch.setattr(toolchains, "ensure", lambda tid, log=print: root / tid)
    monkeypatch.setattr(toolchains, "require", lambda tid, *a, **k: root / tid)
    return root


def test_gamecube_projects_get_tool_paths_without_a_space(mac):
    args = scratch.tool_args()
    given = dict(zip(args[::2], args[1::2]))
    assert not [p for p in given.values() if " " in p]
    assert {flag: Path(p).resolve() for flag, p in given.items()} == {flag: (mac / p).resolve() for flag, p in {
        "--dtk": "dtk/dtk", "--binutils": "gc-wii-binutils", "--compilers": "mwcc",
        "--objdiff": "objdiff-cli/objdiff-cli", "--sjiswrap": "sjiswrap/sjiswrap.exe", "--wrapper": "wibo/wibo"}.items()}


@pytest.mark.parametrize("version", ["2.95.2", "2.95.3"])
def test_sn_ee_gcc_finds_its_programs_by_a_path_without_a_space(mac, tmp_path, version):
    cmd = compiler_config(tmp_path, {"compiler": {"toolchain": f"ee-gcc-{version}"}}).cmd
    prefix = next(a.split("=", 1)[1] for a in cmd if a.startswith("GCC_EXEC_PREFIX="))
    programs = cmd[cmd.index("-B") + 1]
    assert " " not in prefix + programs
    assert programs == f"{prefix}ee/{version}/"
    assert os.path.samefile(prefix.removesuffix("lib/gcc-lib/"), mac / f"ee-gcc-{version}")


def test_a_link_is_kept_per_folder_and_made_again(mac, tmp_path):
    link, other = toolchains.spaceless(mac), toolchains.spaceless(mac / "dtk")
    assert toolchains.spaceless(mac) == link != other
    link.unlink()
    assert toolchains.spaceless(mac) == link and link.samefile(mac)


def test_a_folder_that_needs_no_link_is_itself(mac, tmp_path, monkeypatch):
    assert toolchains.spaceless(tmp_path) == tmp_path
    monkeypatch.setattr(sys, "platform", "linux")
    assert toolchains.spaceless(mac) == mac
    assert not (tmp_path / "Library" / "Caches").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' short names")
def test_windows_gives_a_folder_by_its_short_name(tmp_path):
    folder = tmp_path / "tool chains"
    folder.mkdir()
    short = toolchains.spaceless(folder)
    assert short.samefile(folder)
    if short == folder:
        pytest.skip("this drive keeps no short names")
    assert " " not in str(short)


def test_a_compiler_in_wsl_keeps_its_linux_path(tmp_path, monkeypatch):
    """On Windows SN's compilers run in WSL: the folder's Windows name means nothing there."""
    monkeypatch.setattr(toolchains.Toolchain, "via_vm", False)
    monkeypatch.setattr(toolchains.Toolchain, "via_wsl", True)
    monkeypatch.setattr(toolchains, "runtime_dirs", lambda _: (tmp_path / "a pack", tmp_path / "wibo"))
    monkeypatch.setattr(toolchains, "spaceless", lambda _: pytest.fail("a Windows path for a compiler in WSL"))
    monkeypatch.setattr(wsl, "status", lambda: (True, ""))
    monkeypatch.setattr(wsl, "prepare_tools", lambda _: ("/opt/pack", "/opt/wibo"))
    cmd = compiler_config(tmp_path, {"compiler": {"toolchain": "ee-gcc-2.95.3"}}).cmd
    assert cmd[:2] == ["/opt/wibo/wibo", "/opt/pack/bin/ee-gcc.exe"]
