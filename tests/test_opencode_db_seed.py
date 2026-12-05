"""Regression test: per-helper OPENCODE_DB inherits OpenCode 1.19+ account/credential rows without session history."""
import sqlite3
from pathlib import Path

from decompnet.agents.opencode import OPENCODE, _seed_legacy_database


def test_session_command_seeds_opencode_account_tables_only(tmp_path, monkeypatch):
    xdg_data = tmp_path / "xdg_data"
    main_db = xdg_data / "opencode" / "opencode.db"
    main_db.parent.mkdir(parents=True)

    conn = sqlite3.connect(str(main_db))
    conn.executescript(
        """
        CREATE TABLE migration(id TEXT PRIMARY KEY);
        CREATE TABLE account(id TEXT PRIMARY KEY, token TEXT NOT NULL, time_updated INTEGER NOT NULL);
        CREATE TABLE account_state(id INTEGER PRIMARY KEY, active_account_id TEXT REFERENCES account(id));
        CREATE TABLE session(id TEXT PRIMARY KEY, title TEXT NOT NULL);
        INSERT INTO migration VALUES ('m1');
        INSERT INTO account VALUES ('acct1', 'tok-initial', 1);
        INSERT INTO account_state VALUES (1, 'acct1');
        INSERT INTO session VALUES ('ses1', 'do-not-copy');
        """
    )
    conn.commit()
    conn.close()

    monkeypatch.setenv("XDG_DATA_HOME", str(xdg_data))
    monkeypatch.setattr(OPENCODE, "standalone", lambda exe: False)

    workdir = tmp_path / "helper"
    workdir.mkdir()
    _, env = OPENCODE.session_command("opencode", workdir, "http://127.0.0.1:1/mcp", "mcp-tok", "opencode-go/hy4-flash-free")

    helper_db = Path(env["OPENCODE_DB"])
    assert helper_db.is_file()
    dst = sqlite3.connect(str(helper_db))
    assert dst.execute("SELECT id, token FROM account").fetchall() == [("acct1", "tok-initial")]
    assert dst.execute("SELECT id, active_account_id FROM account_state").fetchall() == [(1, "acct1")]
    assert dst.execute("SELECT COUNT(*) FROM session").fetchone()[0] == 0
    dst.close()

    # Refreshed credentials in main_db propagate on the next session.
    conn = sqlite3.connect(str(main_db))
    conn.execute("UPDATE account SET token='tok-refreshed', time_updated=2 WHERE id='acct1'")
    conn.commit()
    conn.close()

    OPENCODE.session_command("opencode", workdir, "http://127.0.0.1:1/mcp", "mcp-tok", "opencode-go/hy4-flash-free")
    dst = sqlite3.connect(str(helper_db))
    assert dst.execute("SELECT token FROM account WHERE id='acct1'").fetchone() == ("tok-refreshed",)
    dst.close()

    with sqlite3.connect(helper_db) as dst:
        dst.execute("UPDATE account SET token='tok-helper', time_updated=3")
    OPENCODE.session_command("opencode", workdir, "http://127.0.0.1:1/mcp", "mcp-tok", "")
    with sqlite3.connect(helper_db) as dst:
        assert dst.execute("SELECT token FROM account").fetchone() == ("tok-helper",)


def test_legacy_seed_ignores_a_migrated_database(tmp_path):
    source = tmp_path / 'opencode.db'
    target = tmp_path / 'helper.db'
    with sqlite3.connect(source) as db:
        db.executescript("""
            CREATE TABLE account(id TEXT PRIMARY KEY);
            CREATE TABLE account_state(id INTEGER PRIMARY KEY, active_account_id TEXT);
            CREATE TABLE session(id TEXT PRIMARY KEY);
            CREATE TABLE session_v2(id TEXT PRIMARY KEY);
        """)
    _seed_legacy_database(source, target)
    assert not target.exists()
