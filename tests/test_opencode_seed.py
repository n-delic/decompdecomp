"""The OpenCode helper's database is seeded from the user's without ever stopping the helper: on Windows a locked
`.seed` file (WinError 32) made every restart fail."""

import sqlite3
from contextlib import closing
from pathlib import Path

from decompnet.agents import opencode


def _user_db(tmp_path, monkeypatch):
    source = tmp_path / "user.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("CREATE TABLE account (id)")
        db.execute("INSERT INTO account VALUES (1)")
    monkeypatch.setenv("OPENCODE_DB", str(source))
    return opencode.Opencode()


def test_seed_copies_and_leaves_no_partial(tmp_path, monkeypatch):
    agent = _user_db(tmp_path, monkeypatch)
    work = tmp_path / "helper"
    work.mkdir()
    agent.seed_database(work / "opencode.db")
    with closing(sqlite3.connect(work / "opencode.db")) as db:
        assert db.execute("SELECT id FROM account").fetchall() == [(1,)]
    assert [p.name for p in work.iterdir()] == ["opencode.db"]


def test_locked_files_never_raise(tmp_path, monkeypatch):
    agent = _user_db(tmp_path, monkeypatch)
    work = tmp_path / "helper"
    work.mkdir()

    def locked(*_args, **_kwargs):
        raise PermissionError(32, "The process cannot access the file because it is being used by another process")

    monkeypatch.setattr(Path, "replace", locked)
    monkeypatch.setattr(Path, "unlink", locked)
    agent.seed_database(work / "opencode.db")  # starts empty instead of failing
    assert not (work / "opencode.db").exists()
