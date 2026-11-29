"""The Retroid Pocket export (port/wasm/retroid.py): the native build's game, its host compiled for 64-bit ARM Linux
with its own full-screen window, packed as a ROCKNIX / PortMaster port."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from decompnet import toolchains
from decompnet.port.wasm import export, retroid, workflows

KIT = Path(__file__).parents[1] / "src" / "decompnet" / "consoles" / "n64" / "port_wasm"


def test_the_retroid_pocket_is_an_export_kind():
    assert "retroid" in export.KINDS
    assert export.target_selection(["retroid", "web"]) == ["retroid", "web"]


def test_the_pack_is_a_ports_folder_with_its_launcher(tmp_path):
    program = tmp_path / "game"
    program.write_bytes(b"\x7fELF")
    dest = retroid.package(program, tmp_path / "out", "RALLY 64", "RALLY 64 Europe")
    files = sorted(str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file())
    assert files == ["README.txt", "ports/Rally64.sh", "ports/Rally64/game"]
    launch = (dest / "ports" / "Rally64.sh").read_text()
    assert os.access(dest / "ports" / "Rally64.sh", os.X_OK) and os.access(dest / "ports" / "Rally64" / "game", os.X_OK)
    assert launch.startswith("#!/bin/bash\n") and '/Rally64"' in launch
    assert "PORT_WINDOW=1" in launch and 'PORT_FULLSCREEN="${PORT_FULLSCREEN:-1}"' in launch
    assert 'PORT_SAVE="$DIR/game.eep"' in launch and "aarch64-linux-gnu/libSDL3.so.0" in launch
    readme = (dest / "README.txt").read_text()
    assert "RALLY 64 Europe" in readme and "ROCKNIX" in readme
    (dest / "stale").write_text("x")
    assert not (retroid.package(program, tmp_path / "out", "RALLY 64") / "stale").exists()


@pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")
def test_the_launcher_is_valid_bash_and_without_a_rom_says_so(tmp_path):
    program = tmp_path / "game"
    program.write_text("#!/bin/sh\nexit 9\n")
    dest = retroid.package(program, tmp_path / "out", 'Rally "64" $HOME `x`')
    launch = next((dest / "ports").glob("*.sh"))
    assert subprocess.run(["bash", "-n", str(launch)]).returncode == 0
    done = subprocess.run(["bash", str(launch)], capture_output=True, text=True,
                          env={"PATH": "/usr/bin:/bin", "HOME": str(tmp_path)})
    assert done.returncode == 1
    assert "No ROM" in next((dest / "ports").glob("*/play.log")).read_text()


def test_the_projects_rom_goes_in_the_port_and_the_steps_say_so(tmp_path):
    program, rom = tmp_path / "game", tmp_path / "rom.z64"
    program.write_bytes(b"\x7fELF")
    rom.write_bytes(b"\x80\x37\x12\x40" + bytes(60))
    dest = retroid.package(program, tmp_path / "out", "RALLY 64", rom_file=rom)
    assert (dest / "ports" / "Rally64" / "rom.z64").read_bytes() == rom.read_bytes()
    steps = retroid.instructions(dest, "RALLY 64")
    assert "roms/ports/" in steps[0] and steps[1] == "Your ROM is already in Rally64/ as rom.z64."
    assert "Put your ROM" in retroid.instructions(retroid.package(program, tmp_path / "bare", "RALLY 64"), "RALLY 64")[1]


def test_export_packs_the_projects_rom_and_returns_the_steps(tmp_path, monkeypatch):
    from decompnet.port.wasm import play
    repo, rom, program = tmp_path / "save", tmp_path / "rom.z64", tmp_path / "game"
    repo.mkdir()
    rom.write_bytes(b"\x80\x37\x12\x40" + bytes(60))
    program.write_bytes(b"\x7fELF")
    monkeypatch.setattr(play, "game", lambda net, slug: (repo, {"platform": "n64", "rom": {"title": "RALLY 64"}}, rom))
    monkeypatch.setattr(play, "inputs", lambda net, slug, log=print: {
        "leave_out": set(), "library_c": {}, "library_names": {}, "recomp": None, "function_headers": {}})
    monkeypatch.setattr(retroid, "build", lambda *a, **k: program)
    result = export.export(None, "rally", "retroid", log=lambda *a: None)
    assert "ports/Rally64/rom.z64" in result["files"] and "ports/Rally64.sh" in result["files"]
    assert any("Ports" in step for step in result["instructions"])


def test_the_build_compiles_the_native_host_for_arm64(tmp_path, monkeypatch):
    from decompnet.port.wasm import build as native
    repo = tmp_path / "save"
    out = repo / "port" / "wasm" / "build"
    (out / "c").mkdir(parents=True)
    (out / "c" / "game_0.c").write_text("")
    monkeypatch.setattr(native, "build", lambda *a, **k: None)
    monkeypatch.setattr(toolchains, "binary", lambda name: tmp_path / name)
    monkeypatch.setattr(toolchains, "ensure", lambda name, log=print: tmp_path / name)
    compiled, ran = [], []
    monkeypatch.setattr(native, "_parallel", lambda units, work, log, what, step: compiled.append(list(units)) or [])
    monkeypatch.setattr(native, "_run", lambda argv, *a, **k: ran.append(argv) or subprocess.CompletedProcess(argv, 0, "", ""))
    (out / "retroid").mkdir()
    (out / "retroid" / "game").write_bytes(b"\x7fELF")
    assert retroid.build(repo, log=lambda *a: None) == out / "retroid" / "game"
    names = {u.name for u in compiled[-1]}
    assert {"live.c", "sdl.c", "wasm-rt-mem-impl.c"} <= names and "mem32.c" not in names
    assert [str(a) for a in ran[-1]][2:4] == ["-target", "aarch64-linux-gnu.2.28"]


def test_the_workflow_builds_it_on_linux():
    name, text = workflows.workflow("retroid", "darwin", "Rally 64", "save", False)
    assert name == "export-retroid.yml" and "ubuntu" in text and "--kind retroid" in text


def test_the_host_compiles_for_arm64_linux(tmp_path):
    if toolchains.installed("zig") is None:
        pytest.skip("needs the pinned Zig and WABT")
    zig, wabt = toolchains.binary("zig"), toolchains.root() / "wabt"
    if not zig.is_file() or not (wabt / "include" / "wasm-rt.h").is_file():
        pytest.skip("needs the pinned Zig and WABT")
    rt = wabt / "share" / "wabt" / "wasm2c"
    env = {**os.environ, "ZIG_GLOBAL_CACHE_DIR": str(tmp_path / "zc"), "ZIG_LOCAL_CACHE_DIR": str(tmp_path / "zc")}
    for unit in (KIT / "live.c", KIT / "window" / "sdl.c", rt / "wasm-rt-mem-impl.c"):
        done = subprocess.run([str(zig), "cc", *retroid.TARGET, *retroid.FLAGS, "-I", str(wabt / "include"),
                               "-I", str(rt), "-c", str(unit), "-o", str(tmp_path / (unit.stem + ".o"))],
                              capture_output=True, text=True, env=env, timeout=300)
        assert done.returncode == 0, done.stderr
