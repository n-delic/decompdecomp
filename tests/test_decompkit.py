"""Decompkit projects (forks/decompkit.py): a GNUmakefile gives each manifest unit its own object."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from decompnet.forks import decompkit


def _project(root: Path) -> Path:
    (root / "config/us").mkdir(parents=True)
    (root / "tools").mkdir()
    (root / "src/boot").mkdir(parents=True)
    (root / "config/decompkit.toml").write_text(
        '[units]\nmanifests = [\n  { path = "config/us/matching_units.tsv", pipeline = "ido" },\n'
        '  { path = "config/us/matching_asm_units.tsv", pipeline = "assembly" },\n]\n')
    (root / "config/us/matching_units.tsv").write_text(
        "# ROM_START\tSIZE\tSOURCE\tFLAGS\tSHA\n0x10\t0x4\tsrc/a.c\t-O2\tab\n0x20\t0x4\tsrc/../x.c\t-O2\tab\n")
    (root / "config/us/matching_asm_units.tsv").write_text("0x1000\t0x3C\tsrc/boot/entry.s\t-O2\tab\n")
    (root / "config/us/splat.yaml").write_text("options:\n  build_path: build/us\n")
    # a stand-in verifier: writes the object for the one source it's given, as the project's does
    (root / "tools/verify_matching_units.py").write_text(
        "import sys, pathlib\nsrc = pathlib.Path(sys.argv[sys.argv.index('--source') + 1])\n"
        "out = pathlib.Path('build/us/matching'); out.mkdir(parents=True, exist_ok=True)\n"
        "(out / (src.stem + '.o')).write_text('object of ' + str(src))\nsys.exit(1)  # (not matching yet)\n")
    (root / "Makefile").write_text("PYTHON ?= python3\nVENV_PYTHON := .venv/bin/python\nall: split\nsplit:\n\t@true\n")
    (root / "src/a.c").write_text("int a;\n")
    (root / "src/boot/entry.s").write_text("nop\n")
    return root


def test_a_decompkit_project_lists_its_manifest_sources_and_skips_unsafe_ones(tmp_path):
    root = _project(tmp_path)
    assert decompkit.detect(root)
    assert decompkit.sources(root) == ["src/a.c", "src/boot/entry.s"]
    assert not decompkit.linux_toolchain(root)
    (root / "tools/bootstrap_ido.sh").write_text('url="https://example.invalid/ido-5.3-recomp-linux.tar.gz"\n')
    assert decompkit.linux_toolchain(root)
    assert not decompkit.detect(tmp_path / "elsewhere")


def test_the_gnumakefile_never_replaces_the_repositorys_own(tmp_path):
    root = _project(tmp_path)
    (root / "GNUmakefile").write_text("include Makefile\n")
    assert not decompkit.prepare(root, log=lambda *_: None)
    assert (root / "GNUmakefile").read_text() == "include Makefile\n"


@pytest.mark.skipif(not (shutil.which("gmake") or shutil.which("make")), reason="needs make")
def test_each_unit_builds_its_own_object_where_objdiff_setup_looks_even_before_it_matches(tmp_path):
    root = _project(tmp_path)
    (root / ".git/info").mkdir(parents=True)
    assert decompkit.prepare(root, log=lambda *_: None)
    assert "/GNUmakefile" in (root / ".git/info/exclude").read_text()
    make = shutil.which("gmake") or shutil.which("make")
    done = subprocess.run([make, "PYTHON=python3", "build/us/src/a.o"], cwd=root, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert (root / "build/us/src/a.o").read_text() == "object of src/a.c"
    # (an assembly unit's splat segment is `boot/entry.s`, its source src/boot/entry.s.c: objdiff looks for entry.s.o)
    done = subprocess.run([make, "PYTHON=python3"], cwd=root, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert (root / "build/us/src/boot/entry.s.o").read_text() == "object of src/boot/entry.s"
    # a source that doesn't compile leaves no object, and its rule fails
    (root / "tools/verify_matching_units.py").write_text("import sys\nsys.exit(1)\n")
    (root / "src/a.c").write_text("int a = ;\n")
    done = subprocess.run([make, "PYTHON=python3", "build/us/src/a.o"], cwd=root, capture_output=True, text=True)
    assert done.returncode != 0 and not (root / "build/us/src/a.o").exists()


def test_the_build_vm_reads_its_mounts_and_mounts_the_projects_folder_writable(tmp_path, monkeypatch):
    from decompnet.forks import build_vm

    monkeypatch.setattr(build_vm.Path, "home", staticmethod(lambda: tmp_path))
    assert build_vm.mounts() == []
    config = tmp_path / ".colima" / build_vm.PROFILE / "colima.yaml"
    config.parent.mkdir(parents=True)
    config.write_text("cpu: 2\nmounts:\n  - location: /Users/x/Decomp\n    writable: true\nmountType: virtiofs\n")
    assert build_vm.mounts() == ["/Users/x/Decomp"]
    assert build_vm.covered(Path("/Users/x/Decomp/game"), build_vm.mounts())
    assert not build_vm.covered(Path("/Users/x/Other/game"), build_vm.mounts())
    args = build_vm.start_args(["/Users/x/Decomp"])
    assert "--vz-rosetta" in args and args[args.index("--mount") + 1] == "/Users/x/Decomp:w"


def test_a_build_that_never_gets_the_vm_keeps_the_users_docker(tmp_path, monkeypatch):
    from decompnet.forks import build_vm

    monkeypatch.setattr(build_vm, "wanted", lambda: False)
    assert build_vm.ensure(tmp_path) is None


def test_the_catalogue_names_functions_the_disassembly_knows_by_address(tmp_path):
    root = _project(tmp_path)
    (root / "config/decompkit.toml").write_text('[project]\nfunctions = "config/us/f.toml"\n'
                                                + (root / "config/decompkit.toml").read_text())
    (root / "config/us/f.toml").write_text('[[section]]\nfunctions = [\n  { name = "debug_write", vram = 0x80076068, size = 0x38 },\n]\n')
    assert decompkit.catalogue(root) == {"debug_write": 0x80076068}
