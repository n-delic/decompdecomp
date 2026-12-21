"""What keeps the app quick with big games and many agents: reads beside writes, settings parsed once, polls that
don't take the writer's lock. Measured on a copy of the owner's database (GTA San Andreas, 12,627 functions, and three
more games); these tests need no compiler and no game."""

import json
import sqlite3
import threading
import time

from decompnet.app.engine import RomNetwork
from decompnet.app.engine import core as engine_core
from decompnet.store import WAL_LEFTOVER_BYTES, WAL_SIZE_LIMIT_BYTES, Store

GCC = {"toolchain": "ee-gcc-2.95.3", "flags": ["-O2", "-G8"]}


def tiny_game(net: RomNetwork, slug: str = "game", functions: int = 4) -> dict:
    """A ROM project in the database only: settings, a header and a few functions, no files."""
    config = {"kind": "rom", "platform": "ps2", "big_endian": False, "compiler": GCC, "rom": {"file": "game.rom"}}
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug, name, root, arch, config) VALUES(?,?,?,?,?)",
                         (slug, slug, "/nowhere", "mips", json.dumps(config))).lastrowid
        db.execute("INSERT INTO context_versions(project_id, version, header, created_at) VALUES(?,1,'',0)", (pid,))
        for i in range(functions):
            db.execute("INSERT INTO functions(project_id, name, size, n_insns, vram, target, relocs) "
                       "VALUES(?,?,?,?,?,?,?)", (pid, f"func_{i}", 16, 4, 0x100000 + 16 * i, bytes(16), "[]"))
    return net._project(slug)


def test_reads_go_on_while_a_write_waits(tmp_path):
    """16 agents on two games: every GUI request queued behind the one connection's lock. A read now runs on the
    thread's own connection and sees what was committed, while another thread holds a write open."""
    store = Store(tmp_path / "app.db")
    with store.tx() as db:
        db.execute("INSERT INTO settings(key, value) VALUES('a', '1')")
    writing, done = threading.Event(), threading.Event()

    def write():
        with store.tx() as db:
            db.execute("UPDATE settings SET value='2' WHERE key='a'")
            writing.set()
            done.wait(5)
    writer = threading.Thread(target=write)
    writer.start()
    writing.wait(5)
    seen = []
    reader = threading.Thread(target=lambda: seen.append(store.one("SELECT value FROM settings WHERE key='a'")["value"]))
    reader.start()
    reader.join(2)
    assert seen == ["1"]  # at once, and what was committed
    done.set()
    writer.join(5)
    assert store.one("SELECT value FROM settings WHERE key='a'")["value"] == "2"


def test_a_read_inside_a_transaction_sees_what_it_wrote(tmp_path):
    store = Store(tmp_path / "app.db")
    with store.tx() as db:
        db.execute("INSERT INTO settings(key, value) VALUES('b', 'new')")
        assert store.one("SELECT value FROM settings WHERE key='b'")["value"] == "new"


def test_an_in_memory_database_reads_what_it_wrote():
    store = Store(":memory:")
    with store.tx() as db:
        db.execute("INSERT INTO settings(key, value) VALUES('c', 'x')")
    assert [r["value"] for r in store.all("SELECT value FROM settings WHERE key='c'")] == ["x"]


def test_the_log_starts_empty_and_stays_small(tmp_path):
    """The owner's write-ahead log was 90 MB beside a 172 MB database: it never shrank. Opening the database moves
    what's in it into the database, and the log is cut back after checkpoints."""
    path = tmp_path / "app.db"
    Store(path)
    raw = sqlite3.connect(path)
    raw.execute("PRAGMA wal_autocheckpoint=0")  # what the last run left
    # (more than store.WAL_LEFTOVER_BYTES: a smaller log is left to SQLite's own checkpoints, so that opening a
    # database this code already set up stays cheap, Store._attach_current)
    raw.executemany("INSERT INTO settings(key, value) VALUES(?, ?)", [(str(i), "x" * 1000) for i in range(12000)])
    raw.commit()
    wal = tmp_path / "app.db-wal"
    before = wal.stat().st_size
    assert before > WAL_LEFTOVER_BYTES
    store = Store(path)
    # Schema/revision installation may append a few new metadata pages after truncation.
    assert wal.stat().st_size < before // 2
    assert store.conn.execute("PRAGMA journal_size_limit").fetchone()[0] == WAL_SIZE_LIMIT_BYTES
    assert store.one("SELECT COUNT(*) AS n FROM settings WHERE value LIKE 'x%'")["n"] == 12000
    raw.close()


def test_settings_are_parsed_once_per_version(tmp_path, monkeypatch):
    """GTA San Andreas's settings are 193 KB, and one request parsed them 4 to 12 times (a range check, 462)."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    proj = tiny_game(net)
    parsed = []
    real = json.loads
    monkeypatch.setattr(engine_core.json, "loads", lambda text, *a, **k: parsed.append(1) or real(text, *a, **k))
    first = net.cfg(proj)
    assert net.cfg(net._project("game")) is first and len(parsed) <= 1
    net._update_cfg("game", lambda cfg: cfg.__setitem__("instructions", "be brief"))
    assert net.cfg(net._project("game"))["instructions"] == "be brief" and "instructions" not in first


def test_the_live_feed_takes_the_writers_lock_only_when_a_claim_ran_out(tmp_path, monkeypatch):
    """The GUI asks for the live feed every second; each answer was a write transaction (claims that ran out),
    queued behind every agent's writes."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    proj = tiny_game(net)
    agent, _ = net.local_agent("helper")
    fid = net.store.one("SELECT id FROM functions WHERE project_id=? LIMIT 1", proj["id"])["id"]
    expired = []
    real = net._expire_claims
    monkeypatch.setattr(net, "_expire_claims", lambda db: expired.append(1) or real(db))
    with net.store.tx() as db:
        db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fid, agent.id, time.time(), time.time() + 600))
    assert len(net.live("game")["claims"]) == 1 and not expired
    with net.store.tx() as db:
        db.execute("UPDATE claims SET expires_at=?", (time.time() - 1,))
    assert net.live("game")["claims"] == [] and expired == [1]


def test_one_compiler_map_build_at_a_time_and_the_last_one_answers_meanwhile(tmp_path, monkeypatch):
    """Each match made GTA San Andreas's compiler map stale, and every brief and map request waiting rebuilt it at
    once (600-870 ms each). One build runs per project; meanwhile the last map answers at once."""
    from decompnet import compilermap

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    proj = tiny_game(net)
    builds, release = [], threading.Event()
    real = compilermap.build

    def slow_build(functions, big_endian):
        builds.append(1)
        if len(builds) > 1:
            release.wait(5)
        return real(functions, big_endian)
    monkeypatch.setattr(compilermap, "build", slow_build)
    first = net.compiler_map(proj)
    with net.store.tx() as db:  # a match
        db.execute("UPDATE functions SET status='matched', matched_at=? WHERE project_id=? AND name='func_0'",
                   (time.time(), proj["id"]))
    answers = []
    askers = [threading.Thread(target=lambda: answers.append(net.compiler_map(proj))) for _ in range(6)]
    for t in askers:
        t.start()
    for t in askers:
        t.join(2)
    assert len(answers) == 6 and all(a is first for a in answers)  # at once, while the new one builds
    release.set()
    deadline = time.time() + 5
    while net.compiler_map(proj) is first and time.time() < deadline:
        time.sleep(0.02)
    assert net.compiler_map(proj) is not first and len(builds) == 2
    assert net.compiler_map(proj, fresh=True) is net.compiler_map(proj)


def test_the_rom_map_comes_without_the_compiler_map(tmp_path, monkeypatch):
    """The map is drawn at once; the compiler map's colours come in a later request (GTA San Andreas: the map waited
    710-800 ms for the compiler map after any match)."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    tiny_game(net)
    monkeypatch.setattr(net, "compiler_map", lambda *a, **k: (_ for _ in ()).throw(AssertionError("built for the map")))
    rows = net.function_map("game")
    assert len(rows) == 4 and not any("cc" in r for r in rows)
    monkeypatch.undo()
    columns = net.map_columns("game")
    assert [c[0] for c in columns] == [r["vram"] for r in rows] and all(c[1].endswith("-G8") and not c[2] for c in columns)


def test_what_briefs_read_from_the_whole_game_is_built_once_per_layout(tmp_path, monkeypatch):
    """GTA San Andreas's first claim brief took 5.2 s: C++ classes 3 s, look-alikes 1.2 s, twins 0.7 s, built when
    the brief asked. They're built when the project opens, once (briefs asked meanwhile wait for that one build), and
    again only when a split or a cut changes the functions."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    proj = tiny_game(net)
    built, prints = [], []

    def slow_classes(p):
        time.sleep(0.2)
        built.append("classes")
    monkeypatch.setattr(net, "classes", slow_classes)
    real_prints = net.twins._rom_prints
    monkeypatch.setattr(net.twins, "_rom_prints", lambda p: prints.append(1) or real_prints(p))
    askers = [threading.Thread(target=net.warm_briefs, args=(proj,)) for _ in range(3)]
    for t in askers:
        t.start()
    for t in askers:
        t.join(5)
    net.warm_briefs(proj)
    net.twins.prints(proj)
    assert built == ["classes"] and prints == [1]
    with net.store.tx() as db:  # a split: one more function
        db.execute("INSERT INTO functions(project_id, name, size, n_insns, vram, target, relocs) "
                   "VALUES(?,'func_9',8,2,?,?,'[]')", (proj["id"], 0x100100, bytes(8)))
    net.warm_briefs(proj)
    assert built == ["classes", "classes"] and prints == [1, 1]


def test_the_project_list_and_page_count_from_indexes_not_every_functions_row(tmp_path, monkeypatch):
    """The project list (every 5 s, every project) and the project's page (every second) count a game's functions:
    those counts read every function's whole row, assembly and sources included (58 ms for a 28,900-function game,
    and seconds when the rows weren't in memory). Every query they make on functions and events reads an index alone."""
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    tiny_game(net)
    net.overview("game")  # Cold diagnostics decode target boundaries once; repeated polls use the snapshot.
    asked = []
    read = net.store._read
    monkeypatch.setattr(net.store, "_read", lambda sql, args, single: asked.append((sql, args)) or read(sql, args, single))
    net.summary("game")
    net.overview("game")
    net.map_signature("game")
    plans = {sql: [row[3] for row in net.store.conn.execute(f"EXPLAIN QUERY PLAN {sql}", args)]
             for sql, args in asked if (" functions" in sql or " events" in sql)
             and not sql.startswith("SELECT a.outcome")
             and "json_type(meta,'$.verified_assembly')" not in sql}  # donor detail reads names, not just counts
    assert plans  # Warm diagnostics, summary totals and map revisions no longer scan functions.
    assert not any("target" in sql and "FROM functions" in sql for sql, _ in asked)
    for sql, plan in plans.items():
        steps = [step for step in plan if " functions" in step or " events" in step or " f " in step]
        assert steps and all("COVERING INDEX" in step for step in steps), (f"SQLite {sqlite3.sqlite_version}", sql, plan)


def test_activity_changes_only_the_incremental_map_cursor(tmp_path):
    """Activity updates changed rows, without invalidating the full layout revision.

    Status, source quality and structural changes still invalidate the relevant
    map snapshot. The incremental cursor can include attempt/claim metadata.
    """
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    pid = tiny_game(net)["id"]
    fid = net.store.one("SELECT id FROM functions WHERE name='func_1'")["id"]
    sig = net.map_signature("game")
    with net.store.tx() as db:
        db.execute("INSERT INTO claims(function_id, agent_id, claimed_at, expires_at) VALUES(?, 1, 0, 1e12)", (fid,))
        db.execute("INSERT INTO attempts(function_id, agent_id, score, compiled, created_at) VALUES(?, 1, NULL, 0, 0)",
                   (fid,))
        db.execute("UPDATE functions SET attempts=attempts+1 WHERE id=?", (fid,))
    # Activity updates the incremental row cursor, leaving the full layout revision alone.
    updated = net.map_signature("game")
    assert updated != sig and updated.rsplit(".",1)[0] == sig.rsplit(".",1)[0]
    sig = updated
    for change in ("best_score=7", "status='matched', name='updateWorld', matched_at=5", "readable=1", "status='asm'"):
        with net.store.tx() as db:
            db.execute(f"UPDATE functions SET {change} WHERE id=?", (fid,))
        assert net.map_signature("game") != sig, change
        sig = net.map_signature("game")
    with net.store.tx() as db:
        db.execute("INSERT INTO functions(project_id, name, size, n_insns, vram) VALUES(?, 'new', 4, 1, 0)", (pid,))
    assert net.map_signature("game") != sig


def test_a_live_poll_that_couldnt_bring_every_attempt_says_so(tmp_path):
    """Without the attempts and claims in the map's signature, the page counts attempts from the live poll: a poll with
    more than it sends (a window minimised for a while) says so, and the page fetches the whole map again."""
    from decompnet.app.engine.gui import LIVE_ATTEMPTS

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    tiny_game(net)
    fid = net.store.one("SELECT id FROM functions WHERE name='func_1'")["id"]
    with net.store.tx() as db:
        db.executemany("INSERT INTO attempts(function_id, agent_id, score, compiled, created_at) VALUES(?, 1, NULL, 0, 0)",
                       [(fid,)] * (LIVE_ATTEMPTS + 1))
    assert net.live("game")["cut"]
    last = net.store.one("SELECT MAX(id) AS n FROM attempts")["n"]
    assert not net.live("game", 0, last - 3)["cut"]


def test_the_counts_marks_follow_meta_and_come_to_an_older_database_once(tmp_path):
    """The counts read meta's set_aside and gone from columns of their own (an index holds them on every SQLite): they
    follow every write of meta, an older database gets them for the functions it has, and a meta that isn't JSON
    (none is written so) keeps the app from starting no more than it did."""
    store = Store(tmp_path / "app.db")
    with store.tx() as db:
        db.execute("INSERT INTO functions(project_id, name, meta) VALUES(1, 'lib', '{\"set_aside\": \"the C runtime\"}')")
        db.execute("INSERT INTO functions(project_id, name, meta) VALUES(1, 'own', NULL)")
        db.execute("INSERT INTO functions(project_id, name, meta) VALUES(1, 'odd', '{not json')")
        db.execute("UPDATE functions SET meta=json_set(COALESCE(meta, '{}'), '$.gone', 1) WHERE name='own'")
    marks = lambda s: {r["name"]: (r["aside_mark"], r["gone_mark"]) for r in s.all("SELECT * FROM functions")}  # noqa: E731
    assert marks(store) == {"lib": ("the C runtime", None), "own": (None, "1"), "odd": (None, None)}
    # a database from before the marks: its functions get theirs when it opens
    for row in store.conn.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND (name LIKE 'view_%' OR name LIKE 'read_%' OR name LIKE 'map_change_%')").fetchall():
        store.conn.execute(f'DROP TRIGGER {row[0]}')
    # Remove modern read views too before simulating columns absent from an old file.
    for schema in ('main', 'temp'):
        for row in store.conn.execute(f"SELECT name FROM {schema}.sqlite_master WHERE type='view' AND name IN ('functions','packed_functions')").fetchall():
            store.conn.execute(f'DROP VIEW {schema}."{row[0]}"')
    store.conn.execute('DROP TABLE project_totals')
    store.conn.execute('DROP INDEX idx_functions_deep_ready')
    store.conn.executescript("DROP TRIGGER functions_marks_insert; DROP TRIGGER functions_marks_update; "
                             "DROP INDEX idx_functions_tally; ALTER TABLE functions DROP COLUMN aside_mark; "
                             "ALTER TABLE functions DROP COLUMN gone_mark")
    store.conn.close()
    assert marks(Store(tmp_path / "app.db")) == {"lib": ("the C runtime", None), "own": (None, "1"), "odd": (None, None)}


def test_live_feed_returns_recorded_score_change_without_source_payloads(tmp_path):
    net = RomNetwork(tmp_path / 'app.db', tmp_path)
    proj = tiny_game(net)
    fid = net.store.one('SELECT id FROM functions WHERE project_id=? LIMIT 1', proj['id'])['id']
    agent, _ = net.local_agent('helper')
    with net.store.tx() as db:
        db.execute('INSERT INTO attempts(function_id,agent_id,score,score_before,score_improved,compiled,source,created_at) VALUES(?,?,?,?,?,?,?,?)',
                   (fid,agent.id,95,100,1,1,'private source',time.time()))
        db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,created_at,via) VALUES(?,?,0,1,?,?)",
                   (fid,agent.id,time.time(),'saved_recheck'))
    attempt, recheck = net.live('game')['attempts']
    assert recheck['via'] == 'saved_recheck' and recheck['score'] == 0
    assert attempt['score_before'] == 100 and attempt['score'] == 95 and attempt['score_improved'] == 1
    assert 'source' not in attempt


def test_child_python_uses_this_checkout_after_changing_directory(tmp_path):
    """Export builds must test this tree even when the interpreter is editable to another worktree."""
    import subprocess
    import sys
    from pathlib import Path

    result = subprocess.run([sys.executable, '-c', 'import decompnet; print(decompnet.__file__)'],
                            cwd=tmp_path, capture_output=True, text=True, check=True)
    assert Path(result.stdout.strip()).resolve() == Path(__file__).resolve().parents[1] / 'src/decompnet/__init__.py'


def test_the_database_keeps_its_planner_statistics_up_to_date(tmp_path, monkeypatch):
    """Hundreds of projects grow the tables the planner chooses indexes for: it optimizes on opening, and the
    autosave asks it again hourly, never failing the autosave."""
    from decompnet.app import saves
    from decompnet.store import ANALYSIS_LIMIT

    store = Store(tmp_path / "app.db")
    assert store.conn.execute("PRAGMA analysis_limit").fetchone()[0] == ANALYSIS_LIMIT
    store.optimize()
    asked = []
    net = RomNetwork(tmp_path / "app2.db", tmp_path)
    monkeypatch.setattr(net.store, "optimize", lambda: asked.append(1) or (_ for _ in ()).throw(OSError("busy")))
    autosave = saves.Autosave(net)
    autosave.optimized -= saves.Autosave.OPTIMIZE_SECONDS + 1
    autosave.stop.wait = lambda seconds: autosave.stop.set()  # one pass
    autosave._loop()
    assert asked == [1]


def test_statistics_refresh_skips_while_another_writer_holds_the_database(tmp_path, monkeypatch):
    """A crash report: the hourly PRAGMA optimize failed with "database is locked" behind another process's write.
    Statistics are a nicety: it gives way, and the autosave asks again in a few minutes rather than an hour."""
    import sqlite3
    import threading

    from decompnet.app import saves

    store = Store(tmp_path / "app.db")
    with store.tx() as db:
        db.execute("CREATE TABLE grown(a INTEGER, b INTEGER)")
        db.execute("CREATE INDEX grown_a ON grown(a)")
        db.executemany("INSERT INTO grown VALUES(?,?)", [(i % 7, i) for i in range(5000)])
    store.one("SELECT * FROM grown WHERE a=3")
    other = sqlite3.connect(tmp_path / "app.db", isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    other.execute("INSERT INTO grown VALUES(1,1)")
    try:
        assert store.optimize() is False
    finally:
        other.execute("ROLLBACK")
        other.close()
    held, release = threading.Event(), threading.Event()
    def hold():
        with store.lock:
            held.set()
            release.wait(10)
    thread = threading.Thread(target=hold)
    thread.start()
    held.wait(10)
    try:
        assert store.optimize() is False
    finally:
        release.set()
        thread.join()
    assert store.optimize() is True
    assert store.conn.execute("PRAGMA busy_timeout").fetchone()[0] > 0
    net = RomNetwork(tmp_path / "app2.db", tmp_path)
    monkeypatch.setattr(net.store, "optimize", lambda: False)
    autosave = saves.Autosave(net)
    autosave.optimized -= saves.Autosave.OPTIMIZE_SECONDS + 1
    autosave.stop.wait = lambda seconds: autosave.stop.set()  # one pass
    autosave._loop()
    import time
    assert time.monotonic() - autosave.optimized > saves.Autosave.OPTIMIZE_SECONDS - saves.Autosave.OPTIMIZE_RETRY_SECONDS - 5


def test_autosave_waits_out_metadata_contention_without_reporting_an_error(tmp_path, monkeypatch, caplog):
    """A crash report: the autosave loop logged ReadPending (another thread still building a project's shared
    metadata) as an error, which reached the crash reports. It asks again on its next pass, two seconds later."""
    import logging

    from decompnet.app import saves
    from decompnet.read_cache import ReadPending

    net = RomNetwork(tmp_path / "app.db", tmp_path)
    autosave = saves.Autosave(net)
    def pending():raise ReadPending('Shared metadata is still being prepared. Try again shortly.')
    monkeypatch.setattr(autosave, "_reconcile", pending)
    autosave.stop.wait = lambda seconds: autosave.stop.set()  # one pass
    with caplog.at_level(logging.DEBUG, logger="decompdecomp"):
        autosave._loop()
    # (only this loop's records: other threads in the worker may log meanwhile)
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING and 'autosave' in r.getMessage()]
    assert 'wait for shared metadata' in caplog.text
