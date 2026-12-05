"""app/process_names.py: children named `<py|rust>-<job>[-<project>]` through a hard link beside their executable."""

import os
import shutil
import subprocess
import sys

import pytest

from decompnet.app import process_names

pytestmark = pytest.mark.skipif(os.name == "nt", reason="Windows keeps its executables' own names")


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("DECOMP_PROCESS_NAMES", "1")


@pytest.fixture
def binary(tmp_path):
    folder = tmp_path / "bin"
    folder.mkdir()
    real = tmp_path / "real-python"
    real.write_bytes(b"one")
    (folder / "python").symlink_to(real)
    return folder / "python", real


def test_names_are_sanitized_and_short():
    assert process_names.name("py", "deep-permuter", "scooby-doo") == "py-deep-permuter-scooby-doo"
    assert process_names.name("rust", "deep_permute", "Some Game!!") == "rust-deep-permute-some-game"
    long = process_names.name("py", "deep-permuter", "a-very-long-project-slug-indeed")
    assert len(long) <= 32 and long.startswith("py-deep-permuter-a-very") and not long.endswith("-")
    assert process_names.name("py", "render-worker") == "py-render-worker"


def test_link_is_made_reused_and_refreshed(on, binary):
    python, real = binary
    path = process_names.python("deep-judge", "game", python)
    assert path == str(python.parent / "py-deep-judge-game")
    assert os.path.samefile(path, real)
    inode = os.stat(path).st_ino
    assert process_names.python("deep-judge", "game", python) == path and os.stat(path).st_ino == inode
    real.unlink()
    real.write_bytes(b"rebuilt")  # an updated interpreter is a new file: the name follows it
    assert process_names.python("deep-judge", "game", python) == path
    assert os.path.samefile(path, real)
    assert [p.name for p in python.parent.iterdir() if p.name.startswith(".")] == []


def test_copy_when_hard_links_fail(on, binary, monkeypatch):
    python, real = binary
    monkeypatch.setattr(os, "link", lambda *a: (_ for _ in ()).throw(OSError("cross-device")))
    path = process_names.rust(python, "mcp-gateway")
    assert path.endswith("rust-mcp-gateway") and open(path, "rb").read() == b"one"
    assert process_names.rust(python, "mcp-gateway") == path  # the copy is current: reused


def test_original_when_naming_is_impossible_or_off(binary, monkeypatch):
    python, _ = binary
    monkeypatch.setenv("DECOMP_PROCESS_NAMES", "0")
    assert process_names.python("x", None, python) == str(python)
    monkeypatch.setenv("DECOMP_PROCESS_NAMES", "1")
    monkeypatch.setattr(os, "link", lambda *a: (_ for _ in ()).throw(OSError()))
    monkeypatch.setattr(shutil, "copy2", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert process_names.python("x", None, python) == str(python)
    assert process_names.python("x", None, python.parent / "missing") == str(python.parent / "missing")


def test_bundled_app_is_left_alone(on, tmp_path):
    exe = tmp_path / "decompdecomp.app" / "Contents" / "MacOS" / "python"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"x")
    assert process_names.python("x", None, exe) == str(exe)


def test_render_worker_starts_through_the_named_interpreter(monkeypatch, tmp_path):
    from decompnet.app import render_worker

    seen = {}
    monkeypatch.setattr(render_worker.process_names, "python", lambda kind, slug=None: f"/named/py-{kind}")

    class Stop(Exception):
        pass

    def popen(argv, **kwargs):
        seen["argv"] = argv
        raise Stop

    monkeypatch.setattr(render_worker.subprocess, "Popen", popen)
    worker = render_worker._Worker.__new__(render_worker._Worker)
    worker.internal = tmp_path
    worker.net = type("Net", (), {"store": type("S", (), {"path": "db"})(), "workspace": tmp_path})()
    with pytest.raises(Stop):
        worker._start()
    assert seen["argv"][0] == "/named/py-render-worker"


def test_a_named_venv_python_keeps_the_venv(on):
    """The real thing: a link in the venv's bin still finds the venv's packages."""
    path = process_names.python("process-names-test")
    if path == sys.executable:
        pytest.skip("this environment's bin folder can't take a link")
    try:
        out = subprocess.run([path, "-c", "import decompnet, sys; print(sys.prefix)"], capture_output=True, text=True,
                             timeout=60)
        assert out.returncode == 0 and out.stdout.strip() == sys.prefix
    finally:
        os.unlink(path)
