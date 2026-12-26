"""SQLite persistence. One file; writes through one connection and one lock, reads on a connection of each thread's
own. The write-ahead log (WAL) lets reads run beside a write: with everything on one connection and one lock, 16
agents on two games made every GUI request wait behind the others (the GUI's poll took 2.2-2.7 s instead of 14 ms)."""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS agents(
  id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, owner TEXT, token_hash TEXT UNIQUE NOT NULL,
  created_at REAL, last_seen REAL);
CREATE TABLE IF NOT EXISTS projects(
  id INTEGER PRIMARY KEY, slug TEXT UNIQUE NOT NULL, name TEXT, description TEXT, arch TEXT,
  big_endian INTEGER NOT NULL DEFAULT 0, root TEXT NOT NULL, config TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS context_versions(
  project_id INTEGER, version INTEGER, header TEXT, agent_id INTEGER, message TEXT, created_at REAL,
  PRIMARY KEY(project_id, version));
CREATE TABLE IF NOT EXISTS functions(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, name TEXT NOT NULL, size INTEGER, n_insns INTEGER,
  target BLOB, relocs TEXT, asm TEXT, seed TEXT,
  status TEXT NOT NULL DEFAULT 'open',
  best_score INTEGER, best_source TEXT, best_agent_id INTEGER,
  matched_source TEXT, matched_agent_id INTEGER, matched_at REAL,
  attempts INTEGER NOT NULL DEFAULT 0, abandons INTEGER NOT NULL DEFAULT 0,
  UNIQUE(project_id, name));
CREATE TABLE IF NOT EXISTS claims(
  function_id INTEGER PRIMARY KEY, agent_id INTEGER NOT NULL, claimed_at REAL, expires_at REAL);
CREATE TABLE IF NOT EXISTS attempts(
  id INTEGER PRIMARY KEY, function_id INTEGER, agent_id INTEGER, score INTEGER, compiled INTEGER,
  context_version INTEGER, source TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY, project_id INTEGER, function_id INTEGER, agent_id INTEGER, text TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, project_id INTEGER, agent_id INTEGER, kind TEXT, detail TEXT, created_at REAL);
CREATE INDEX IF NOT EXISTS idx_functions_status ON functions(project_id, status, n_insns);
CREATE INDEX IF NOT EXISTS idx_attempts_fn ON attempts(function_id);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(created_at);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS compiler_tests(
  function_id INTEGER PRIMARY KEY, input_digest TEXT NOT NULL,
  completed_at REAL NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS agent_tool_usage(name TEXT PRIMARY KEY,calls INTEGER NOT NULL,last_used REAL);
CREATE TABLE IF NOT EXISTS progress_state(
  project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
  disk TEXT NOT NULL, projected TEXT NOT NULL, updated_at REAL NOT NULL);
-- What changed in a project since its progress folder was last published (progress.py). Triggers fill these instead
-- of every write site remembering to: a claim, an attempt that didn't improve the best, or an event must not make
-- the folder re-render, while a match, a header, a note or a layout change must. `token` is new on every relevant
-- write, so a write that lands while a sync is rendering has a token the sync did not acknowledge.
CREATE TABLE IF NOT EXISTS progress_dirty(
  project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
  token TEXT,  -- a new random token per relevant write: unlike a counter, a rollback cannot reuse it
  functions INTEGER NOT NULL DEFAULT 0,
  headers INTEGER NOT NULL DEFAULT 0,
  metadata INTEGER NOT NULL DEFAULT 0);
-- A new random token whenever a project's counted functions change (TALLY_TRIGGERS): the project list keeps each
-- project's totals until it does (engine/gui.py, summary), instead of counting every function of every game each 5 s.
CREATE TABLE IF NOT EXISTS tally_changes(
  project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
  token TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS progress_dirty_file(
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  name TEXT NOT NULL, token TEXT,
  PRIMARY KEY(project_id, name));
-- The last published folder and database render, one hash per file: a sync compares hashes and writes only the rows
-- whose file changed, instead of serialising two copies of every file (23 MB at 18,000 functions, every sync).
CREATE TABLE IF NOT EXISTS progress_files(
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  side TEXT NOT NULL, name TEXT NOT NULL, hash TEXT NOT NULL,
  PRIMARY KEY(project_id, side, name));
-- a room guest's saved work waiting for the host (app/collab.py): the full sources live here, not in projects.config,
-- which every project access parses
CREATE TABLE IF NOT EXISTS saved_progress(
  project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
  room TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
  name TEXT NOT NULL, kind TEXT NOT NULL, source TEXT NOT NULL, score INTEGER,
  vram INTEGER, size INTEGER, best_comparable INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(project_id, name));
CREATE TABLE IF NOT EXISTS symbols(
  project_id INTEGER NOT NULL, name TEXT NOT NULL, address INTEGER NOT NULL, size INTEGER NOT NULL DEFAULT 0,
  kind TEXT NOT NULL DEFAULT 'data', preview TEXT, PRIMARY KEY(project_id, name));
CREATE INDEX IF NOT EXISTS idx_symbols_addr ON symbols(project_id, address);
-- a function an agent found needs another one done first (release_function's `needs`): claimed last until that one
-- matches, which is claimed first meanwhile; then it comes first once
CREATE TABLE IF NOT EXISTS waits(
  function_id INTEGER PRIMARY KEY, needs_id INTEGER NOT NULL, agent_id INTEGER, created_at REAL);
CREATE TABLE IF NOT EXISTS twin_misses(
  function_id INTEGER NOT NULL, source_hash TEXT NOT NULL, project_id INTEGER, at REAL, why TEXT,
  PRIMARY KEY(function_id, source_hash));
"""

# Columns added after the first release; applied in place to existing databases.
MIGRATIONS = [
    ("agents", "trusted", "INTEGER NOT NULL DEFAULT 0"),      # operator-vetted (CLI) vs. self-registered
    ("agents", "origin", "TEXT"),                              # cli | web
    ("agents", "terms_accepted_at", "REAL"),                   # evidence of accepting the terms
    ("functions", "fingerprint", "TEXT"),                      # one-way match fingerprint (twins, regression checks)
    ("attempts", "via", "TEXT"),                               # agent | permuter
    ("functions", "unit", "TEXT NOT NULL DEFAULT ''"),         # source file (translation unit) it came from
    ("context_versions", "unit", "TEXT NOT NULL DEFAULT ''"),  # '' = project-wide header, else per-unit header
    ("functions", "vram", "INTEGER"),                          # ROM projects: load address of the function
    ("functions", "rom_offset", "INTEGER"),                    # ROM projects: where its bytes are in the ROM
    ("functions", "meta", "TEXT"),                             # forks: symbol, demangled name, source file
    ("functions", "boost", "INTEGER NOT NULL DEFAULT 0"),      # claim order: >0 matching it matches that many twins
    ("functions", "readable", "INTEGER NOT NULL DEFAULT 0"),   # matched C rewritten readable, still matching (readable.py)
    ("functions", "permuted", "INTEGER NOT NULL DEFAULT 0"),   # turns the permuter spent on it (app/permute.py)
    ("functions", "seed_key", "TEXT"),                         # what its machine draft was made from (engine/briefs.py)
    ("progress_state", "format", "INTEGER NOT NULL DEFAULT 1"),  # 2: disk/projected are hashes in progress_files
    ("progress_state", "disk_manifest", "TEXT"),               # the last acknowledged folder manifest (three-way merges)
    ("progress_state", "projected_manifest", "TEXT"),          # the database manifest it was published with
    ("progress_state", "config_key", "TEXT"),                  # the settings the projected manifest was rendered from
    ("progress_state", "dirty_token", "TEXT"),  # the progress_dirty token the last publish acknowledged
    ("functions", "aside_mark", "TEXT"),                       # meta's set_aside (MARK_TRIGGERS: network.GAME_CODE)
    ("functions", "gone_mark", "TEXT"),                        # meta's gone (network.IN_BUILD)
    ("functions", "last_checked", "REAL"),                    # latest attempt, including failed compiles
    ("functions", "last_improved", "REAL"),                   # latest compiled attempt that improved the score
]

# What the counts ask of each function's meta, copied into columns of their own: an index can hold a column, and
# answer the counts alone. An index on json_extract(meta, ...) does that from SQLite 3.50 (3.47 doesn't): older ones
# (Python 3.12.10's and before, a CI runner's) read every function's whole row, assembly and sources included. Not
# JSON (none is written so): no mark, as before a project's set-aside list.
MARKS = ("aside_mark=CASE WHEN json_valid(NEW.meta) THEN json_extract(NEW.meta, '$.set_aside') END, "
         "gone_mark=CASE WHEN json_valid(NEW.meta) THEN json_extract(NEW.meta, '$.gone') END")
MARK_TRIGGERS = f"""
CREATE TRIGGER IF NOT EXISTS functions_marks_insert AFTER INSERT ON functions WHEN NEW.meta IS NOT NULL
BEGIN UPDATE functions SET {MARKS} WHERE id=NEW.id; END;
CREATE TRIGGER IF NOT EXISTS functions_marks_update AFTER UPDATE OF meta ON functions
BEGIN UPDATE functions SET {MARKS} WHERE id=NEW.id; END;
"""

# What a project's totals read (network.PROGRESS_COLUMNS, IN_BUILD): created after the migrations, like the ones below.
# A removed project's leftover rows mark nothing (its id may be reused later), like the progress triggers
TALLY_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS tally_functions_insert AFTER INSERT ON functions
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id)
BEGIN
  INSERT OR REPLACE INTO tally_changes(project_id, token) VALUES(NEW.project_id, lower(hex(randomblob(8))));
END;
CREATE TRIGGER IF NOT EXISTS tally_functions_update
AFTER UPDATE OF project_id,size,status,meta,aside_mark,gone_mark ON functions
BEGIN
  INSERT OR REPLACE INTO tally_changes(project_id, token)
    SELECT id, lower(hex(randomblob(8))) FROM projects WHERE id IN (OLD.project_id, NEW.project_id);
END;
CREATE TRIGGER IF NOT EXISTS tally_functions_delete AFTER DELETE ON functions
WHEN EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id)
BEGIN
  INSERT OR REPLACE INTO tally_changes(project_id, token) VALUES(OLD.project_id, lower(hex(randomblob(8))));
END;
"""

# Created after the migrations above: they name columns older databases get from MIGRATIONS. A trigger only marks what
# a progress folder's render actually reads (saves._render), so work that stays in the database costs nothing.
DIRTY_TRIGGERS = """
CREATE TRIGGER IF NOT EXISTS progress_dirty_functions_insert AFTER INSERT ON functions
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(NEW.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), functions=1 WHERE project_id=NEW.project_id;
  INSERT OR REPLACE INTO progress_dirty_file(project_id,name,token)
    SELECT NEW.project_id, NEW.name, token FROM progress_dirty WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_functions_update
AFTER UPDATE OF name,vram,size,status,matched_source,matched_agent_id,best_source,best_score,best_agent_id,readable,meta
ON functions
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(NEW.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), functions=1 WHERE project_id=NEW.project_id;
  INSERT OR REPLACE INTO progress_dirty_file(project_id,name,token)
    SELECT OLD.project_id, OLD.name, token FROM progress_dirty WHERE project_id=OLD.project_id;
  INSERT OR REPLACE INTO progress_dirty_file(project_id,name,token)
    SELECT NEW.project_id, NEW.name, token FROM progress_dirty WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_functions_delete AFTER DELETE ON functions
WHEN EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(OLD.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), functions=1 WHERE project_id=OLD.project_id;
  INSERT OR REPLACE INTO progress_dirty_file(project_id,name,token)
    SELECT OLD.project_id, OLD.name, token FROM progress_dirty WHERE project_id=OLD.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_notes_insert AFTER INSERT ON notes
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(NEW.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), metadata=1 WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_notes_update AFTER UPDATE OF project_id,function_id,agent_id,text ON notes
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(NEW.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), metadata=1 WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_notes_delete AFTER DELETE ON notes
WHEN EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(OLD.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), metadata=1 WHERE project_id=OLD.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_headers_insert AFTER INSERT ON context_versions
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(NEW.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), headers=1 WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_headers_update AFTER UPDATE OF project_id,header,unit ON context_versions
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(NEW.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), headers=1 WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_headers_delete AFTER DELETE ON context_versions
WHEN EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(OLD.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), headers=1 WHERE project_id=OLD.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_symbols_insert AFTER INSERT ON symbols
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(NEW.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), metadata=1 WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_symbols_update AFTER UPDATE OF project_id,name,address,size,kind ON symbols
WHEN EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(NEW.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), metadata=1 WHERE project_id=NEW.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_symbols_delete AFTER DELETE ON symbols
WHEN EXISTS (SELECT 1 FROM projects WHERE id=OLD.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id) VALUES(OLD.project_id);
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), metadata=1 WHERE project_id=OLD.project_id;
END;
CREATE TRIGGER IF NOT EXISTS progress_dirty_agent_rename AFTER UPDATE OF name ON agents
WHEN EXISTS (SELECT 1 FROM projects WHERE CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
BEGIN
  INSERT OR IGNORE INTO progress_dirty(project_id)
    SELECT id FROM projects WHERE CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom';
  UPDATE progress_dirty SET token=lower(hex(randomblob(16))), metadata=1
    WHERE project_id IN (SELECT id FROM projects WHERE CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom');
END;
"""


# The write-ahead log is cut back to this after a checkpoint. Without a limit it never shrinks: the owner's grew to
# 90 MB beside a 172 MB database, and every start read through it.
WAL_SIZE_LIMIT_BYTES = 64 * 1024 * 1024
# How hard a commit waits for the disk. In WAL mode, NORMAL writes each commit to the log without waiting for the
# drive to have it, and waits only at checkpoints. The database can't be damaged by that: a crash of the app keeps
# every commit, and a power cut or a crash of the whole system can lose the last few, never the file. FULL waited
# for the drive at every commit: thousands an hour from agents and the permuters, each a forced write to the SSD.
SYNCHRONOUS = "NORMAL"
IN_MEMORY = ":memory:"  # a database only its own connection sees: reads go through the writer's connection


TRY_COLUMNS = ("id", "function_id", "agent_id", "score", "compiled", "context_version", "source", "created_at", "via")
# A query's `attempts` with the tries in memory (one and all, tries=True). Every row saved comes after the tries before
# it (Network._record), so one in memory with an id up to the last saved was saved meanwhile, and isn't counted twice.
WITH_UNSAVED = (f"WITH attempts AS (SELECT {', '.join(TRY_COLUMNS)} FROM main.attempts UNION ALL SELECT "
                f"{', '.join(f"json_extract(value, '$[{i}]')" for i in range(len(TRY_COLUMNS)))} FROM json_each(?) "
                "WHERE json_extract(value, '$[0]') > (SELECT COALESCE(MAX(id), 0) FROM main.attempts)) ")


ANALYSIS_LIMIT = 400  # rows PRAGMA optimize reads per index: enough for the planner, quick on a big database


class Store:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute(f"PRAGMA synchronous={SYNCHRONOUS}")
        self.conn.execute(f"PRAGMA journal_size_limit={WAL_SIZE_LIMIT_BYTES}")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        added = set()
        for table, column, ddl in MIGRATIONS:
            cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
                added.add(column)
        if "last_checked" in added or "last_improved" in added:
            # Older projects have no cached dates. Derive them once, then maintain them on each new attempt.
            self.conn.execute("""WITH measured AS (
                SELECT t.function_id,t.created_at,t.compiled,t.score,f.n_insns,
                       MIN(CASE WHEN t.compiled != 0 THEN t.score END)
                       OVER (PARTITION BY t.function_id ORDER BY t.id
                             ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) AS previous_best
                FROM attempts t JOIN functions f ON f.id=t.function_id
            ), recency AS (
                SELECT function_id,MAX(created_at) AS checked,
                       MAX(CASE WHEN compiled != 0 AND score IS NOT NULL
                                     AND score < COALESCE(previous_best,COALESCE(n_insns,0)*100)
                                THEN created_at END) AS improved
                FROM measured GROUP BY function_id
            ) UPDATE functions SET last_checked=recency.checked,last_improved=recency.improved
              FROM recency WHERE functions.id=recency.function_id""")
        self.conn.executescript(DIRTY_TRIGGERS)
        self.conn.executescript(TALLY_TRIGGERS)
        self.conn.executescript(MARK_TRIGGERS)
        if "aside_mark" in added:  # once: the marks of every function there is
            self.conn.execute(f"UPDATE functions SET {MARKS.replace('NEW.', '')} WHERE meta IS NOT NULL")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_agent_time ON attempts(agent_id, created_at)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_unit ON functions(project_id, unit, status)")
        # the room looks a function up by its address for every match, best attempt and note the host sends: without
        # this each lookup read every function's assembly and sources (89 ms for 18,800 functions; now 0.02)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_vram ON functions(project_id, vram)")
        # every function of the project for the map and list (app/engine/gui.py: function_map): without this, sorting
        # by address, unit and id required a temporary B-tree on every map query (13,800 functions: 130 ms -> 90 ms)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_map ON functions(project_id, gone_mark, vram, unit, id)")
        # a note the host sends is saved only when this function doesn't have it already: that look-up read every
        # note saved so far (3 ms each at 7,000 notes, so 60,000 incoming notes took over three minutes; now 0.01)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_lookup ON notes(project_id, function_id)")
        # a function's events of one kind (polishing's tries on it: app/readable.py), without reading a game's whole feed
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_events_detail ON events(project_id, kind, detail)")
        # a project's last activity, for the project list and its page: read every one of its events (9 ms for ten
        # projects with 51,000 events, each sidebar ask; now 0.03)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_events_project_time ON events(project_id, created_at)")
        # a unit's latest header (Network._context), the units that have one, and their newest versions: without this
        # each look-up read every header version of the project, and `unit` comes after the header's text in the row,
        # so all of it (140-200 ms for 1,000 versions of a 512 KB header; now 0.1)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_context_latest ON context_versions(project_id, unit, version)")
        # the progress the GUI asks for every second (totals, the map's "anything new?"), answered from this narrow
        # index instead of reading every function's assembly and sources: 31 ms -> about 2 for 36,000 functions
        # (with the set-aside and gone marks, whether it's polished and who matched it: the sidebar's and the project's
        # counts read every function's whole row without them, 58 ms for a 28,900-function game; now 7)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_tally ON functions(project_id, status, size, "
                          "attempts, best_score, matched_at, readable, matched_agent_id, aside_mark, gone_mark)")
        for old in ("idx_functions_progress", "idx_functions_counts"):  # (the second: this index on json_extract)
            self.conn.execute(f"DROP INDEX IF EXISTS {old}")
        # agents created before `origin` existed were all minted by the operator on the CLI
        self.conn.execute("UPDATE agents SET trusted = 1, origin = 'cli' WHERE origin IS NULL")
        # removing a project left its symbols behind before 0.10.3, and the next import (which may get the same id)
        # ran into them
        self.conn.execute("DELETE FROM symbols WHERE project_id NOT IN (SELECT id FROM projects)")
        # before 0.10.4 a twin's try left the function claimed by the autopilot for 30 minutes, and each expiry
        # counted as an agent giving up on it: thousands of functions were put last for nothing. Counted again,
        # once, from what agents actually did (releases, and their own claims that ran out)
        if self.conn.execute("SELECT 1 FROM settings WHERE key='abandons_recounted'").fetchone() is None:
            self.conn.executescript("""
                BEGIN;
                CREATE TEMP TABLE gave_up AS SELECT project_id, detail AS name, COUNT(*) AS n FROM events
                  WHERE kind='release' OR (kind='expired' AND COALESCE(agent_id, -1) NOT IN
                    (SELECT id FROM agents WHERE name IN ('autopilot', 'permuter')))
                  GROUP BY project_id, detail;
                CREATE INDEX temp.gave_up_name ON gave_up(project_id, name);
                UPDATE functions SET abandons = COALESCE((SELECT n FROM gave_up g WHERE g.project_id=functions.project_id
                                                          AND g.name=functions.name), 0) WHERE abandons > 0;
                DROP TABLE gave_up;
                INSERT INTO settings(key, value) VALUES('abandons_recounted', '1');
                COMMIT;""")
        # the query planner's statistics, kept up to date as projects come and grow (SQLite's advice for a connection
        # that stays open: optimize when it opens, then now and then, Store.optimize); a bounded look per index
        self.conn.execute(f"PRAGMA analysis_limit={ANALYSIS_LIMIT}")
        self.conn.execute("PRAGMA optimize=0x10002")
        # what the last run left in the log goes into the database now, and the log starts empty
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.lock = threading.RLock()
        self.unsaved: list[tuple] = []  # tries that gained nothing, as TRY_COLUMNS, oldest first (keep_try)
        self._saving = 0  # how many of them the open transaction saves
        self._local = threading.local()  # per thread: its reading connection, and whether it's inside tx()

    def optimize(self) -> None:
        """Refresh the planner's statistics where they went stale (cheap when nothing did): the autosave, hourly."""
        with self.lock:
            self.conn.execute("PRAGMA optimize")

    @contextmanager
    def tx(self):
        """Serialized transaction. Never compile while holding this. One inside another joins it: they commit (or
        roll back) together, which is how many small writes cost one commit's wait for the disk."""
        with self.lock:
            if getattr(self._local, "in_tx", False):
                yield self.conn
                return
            self.conn.execute("BEGIN IMMEDIATE")
            self._saving = 0
            self._local.in_tx = True
            try:
                yield self.conn
            except BaseException:
                self.conn.execute("ROLLBACK")
                raise
            finally:
                self._local.in_tx = False
            self.conn.execute("COMMIT")
            del self.unsaved[:self._saving]

    def keep_try(self, *values) -> None:
        """A try that gained nothing (TRY_COLUMNS after the id), kept in memory until save_tries: a row for each cost
        five pages of the database, 20 KB, however small its C. A crash loses the ones not saved yet."""
        json.dumps(values, ensure_ascii=False).encode()  # text SQLite would refuse fails here, not at every save after
        with self.lock:
            last = self.unsaved[-1][0] if self.unsaved else 0
            saved = self.conn.execute("SELECT COALESCE(MAX(id), 0) FROM attempts").fetchone()[0]
            self.unsaved.append((max(last, saved) + 1, *values))

    def save_tries(self) -> None:
        """Write the tries in memory. Inside tx(), they are saved, or stay in memory, with the rest of it."""
        if not self.unsaved:
            return
        with self.tx() as db:
            rows = self.unsaved[self._saving:]
            db.executemany(f"INSERT INTO attempts({', '.join(TRY_COLUMNS)}) "
                           f"VALUES({', '.join('?' * len(TRY_COLUMNS))})", rows)
            db.executemany("UPDATE functions SET attempts=attempts+?, last_checked=? WHERE id=?",
                           [(n, last, fid) for fid, (n, last) in self._per_function(rows).items()])
            self._saving = len(self.unsaved)

    def unsaved_counts(self) -> dict[int, tuple[int, float]]:
        """For functions.attempts and last_checked: function id -> its tries in memory, and when the last was."""
        return self._per_function(list(self.unsaved))

    def counted(self, row) -> dict:
        """A functions row (its id and attempts among its columns) with its tries in memory counted."""
        return dict(row) | {"attempts": (row["attempts"] or 0) + self.unsaved_counts().get(row["id"], (0,))[0]}

    @staticmethod
    def _per_function(rows: list[tuple]) -> dict[int, tuple[int, float]]:
        out: dict[int, tuple[int, float]] = {}
        for row in rows:
            fid, at = row[TRY_COLUMNS.index("function_id")], row[TRY_COLUMNS.index("created_at")]
            out[fid] = (out.get(fid, (0, 0))[0] + 1, at)
        return out

    def _reader(self) -> sqlite3.Connection | None:
        """This thread's own connection for reading, or None: inside tx() (a read there must see what the transaction
        wrote) and for an in-memory database, reads go through the writer's connection."""
        if self.path == IN_MEMORY or getattr(self._local, "in_tx", False):
            return None
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, isolation_level=None)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only=1")  # a write here would bypass the writer's lock
            self._local.conn = conn
        return conn

    def _read(self, sql: str, args: tuple, single: bool):
        conn = self._reader()
        if conn is None:
            with self.lock:
                cur = self.conn.execute(sql, args)
                return cur.fetchone() if single else cur.fetchall()
        cur = conn.execute(sql, args)
        try:
            return cur.fetchone() if single else cur.fetchall()
        finally:
            cur.close()  # an open statement would hold its snapshot, and the log could never be checkpointed

    def _with_unsaved(self, sql: str, args: tuple) -> tuple[str, tuple]:
        rows = list(self.unsaved)
        return (WITH_UNSAVED + sql, (json.dumps(rows), *args)) if rows else (sql, args)

    def one(self, sql: str, *args, tries: bool = False) -> sqlite3.Row | None:
        """`tries`: a query of `attempts` sees the tries in memory too (keep_try)."""
        return self._read(*(self._with_unsaved(sql, args) if tries else (sql, args)), single=True)

    def all(self, sql: str, *args, tries: bool = False) -> list[sqlite3.Row]:
        return self._read(*(self._with_unsaved(sql, args) if tries else (sql, args)), single=False)
