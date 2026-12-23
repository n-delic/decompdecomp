"""setup.py puts a new session's folder on a RAM disk when one is mounted (DD_RAM_SCRATCH), leaving /tmp/dd-HOLDER as a
symlink so every path keeps working, and removes both on stop; without a RAM disk the folder is made in place."""
import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "match-function" / "scripts"


@pytest.fixture
def setup(tmp_path, monkeypatch):
    import sys
    monkeypatch.syspath_prepend(str(SCRIPTS))
    spec = importlib.util.spec_from_file_location("setup_for_ram_scratch", SCRIPTS / "setup.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "setup_for_ram_scratch", module)
    spec.loader.exec_module(module)
    (tmp_path / "tmp").mkdir()
    monkeypatch.setattr(module, "TMP", tmp_path / "tmp")
    return module


def test_session_folder_is_on_the_ram_disk_behind_a_symlink(setup, tmp_path, monkeypatch):
    ram = tmp_path / "ram"
    ram.mkdir()
    monkeypatch.setattr(setup, "RAM_SCRATCH", ram)
    root = setup.session_dir("h1")
    setup.make_session_dir(root)
    assert root.is_symlink() and root.resolve() == (ram / "dd-h1").resolve()
    (root / "repo").mkdir()
    assert (ram / "dd-h1" / "repo").is_dir()
    setup.remove_session_dir(root)
    assert not root.exists() and not root.is_symlink() and not (ram / "dd-h1").exists()


def test_without_a_ram_disk_the_folder_is_made_in_place(setup, tmp_path, monkeypatch):
    monkeypatch.setattr(setup, "RAM_SCRATCH", tmp_path / "not-mounted")
    root = setup.session_dir("h2")
    setup.make_session_dir(root)
    assert root.is_dir() and not root.is_symlink()
    setup.remove_session_dir(root)
    assert not root.exists()


def test_a_symlink_left_by_an_ejected_ram_disk_is_replaced(setup, tmp_path, monkeypatch):
    ram = tmp_path / "ram"
    ram.mkdir()
    monkeypatch.setattr(setup, "RAM_SCRATCH", ram)
    root = setup.session_dir("h3")
    root.symlink_to(tmp_path / "gone", target_is_directory=True)
    setup.make_session_dir(root)
    assert root.is_symlink() and root.exists()
