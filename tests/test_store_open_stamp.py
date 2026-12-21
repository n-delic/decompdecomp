"""Opening a database this code already set up skips the schema work (Store._attach_current).

Each Autopilot worker is a new process and its reuse pass opens every other game of the home: with the whole schema,
its migration checks, clean-up deletes and a checkpoint run at every open, under the writer gate, that was a sixth of
the pass's processor time on a home of 650 projects.
"""
import sqlite3

import pytest

from decompnet import store as storage
from decompnet.store import SCHEMA_STAMP, Store


def setups(monkeypatch):
    calls = []
    real = Store._initialize
    monkeypatch.setattr(Store, "_initialize", lambda self: (calls.append(self.path), real(self))[1])
    return calls


def test_a_second_open_does_not_set_the_schema_up_again(tmp_path, monkeypatch):
    path = tmp_path / "a.db"
    calls = setups(monkeypatch)
    first = Store(path)
    with first.tx() as db:
        db.execute("INSERT INTO settings VALUES('k','v')")
    first.conn.close()
    assert len(calls) == 1
    second = Store(path)
    assert len(calls) == 1
    # It is a writer like any other: writes, revisions and the log's watch all work.
    assert second.one("SELECT value FROM settings WHERE key='k'")["value"] == "v"
    with second.tx() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES('k','w')")
    assert second.one("SELECT value FROM settings WHERE key='k'")["value"] == "w"
    assert second.project_rows_tracked and second._wal_watch is not None
    assert second.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    second.conn.close()


def test_a_changed_schema_is_set_up_again(tmp_path, monkeypatch):
    """A database another version (or anything else) changed: SQLite's schema cookie moved, so the stamp is stale."""
    path = tmp_path / "a.db"
    Store(path).conn.close()
    raw = sqlite3.connect(path)
    raw.execute("DROP INDEX idx_functions_vram")
    raw.commit()
    raw.close()
    calls = setups(monkeypatch)
    again = Store(path)
    assert len(calls) == 1
    assert again.one("SELECT 1 AS found FROM sqlite_master WHERE name='idx_functions_vram'")
    again.conn.close()
    Store(path).conn.close()
    assert len(calls) == 1  # stamped again after the repair


def test_changed_code_sets_the_schema_up_again(tmp_path, monkeypatch):
    path = tmp_path / "a.db"
    Store(path).conn.close()
    calls = setups(monkeypatch)
    monkeypatch.setattr(storage, "_code_stamp", "another version")
    Store(path).conn.close()
    assert len(calls) == 1
    Store(path).conn.close()
    assert len(calls) == 1


def test_unreadable_code_and_databases_without_a_stamp_are_set_up(tmp_path, monkeypatch):
    path = tmp_path / "a.db"
    first = Store(path)
    with first.tx() as db:
        db.execute("DELETE FROM settings WHERE key=?", (SCHEMA_STAMP,))  # as a database an older app made
    first.conn.close()
    calls = setups(monkeypatch)
    Store(path).conn.close()
    assert len(calls) == 1
    monkeypatch.setattr(storage, "code_stamp", lambda: None)  # (source files that can't be read)
    Store(path).conn.close()
    assert len(calls) == 2


def test_a_database_in_memory_is_always_set_up(monkeypatch):
    calls = setups(monkeypatch)
    Store(storage.IN_MEMORY).conn.close()
    Store(storage.IN_MEMORY).conn.close()
    assert len(calls) == 2


def test_a_file_that_is_not_a_database_still_says_so(tmp_path):
    path = tmp_path / "a.db"
    path.write_bytes(b"not a database, " * 400)
    with pytest.raises((storage.CorruptDatabaseError, sqlite3.DatabaseError)):
        Store(path)


def test_a_large_leftover_log_is_still_emptied(tmp_path, monkeypatch):
    """A run that ended without emptying its write-ahead log: that open sets up in full, which empties it."""
    path = tmp_path / "a.db"
    Store(path).conn.close()
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA wal_autocheckpoint=0")
    raw.executemany("INSERT INTO settings(key, value) VALUES(?, ?)", [(str(i), "x" * 1000) for i in range(12000)])
    raw.commit()
    calls = setups(monkeypatch)
    wal = tmp_path / "a.db-wal"
    assert wal.stat().st_size > storage.WAL_LEFTOVER_BYTES
    again = Store(path)
    assert len(calls) == 1 and wal.stat().st_size < storage.WAL_LEFTOVER_BYTES // 2
    again.conn.close()
    raw.close()
