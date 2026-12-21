"""SQLite persistence. One file; writes through one connection and one lock, reads on connections each Store keeps
in a small pool and lends to a thread for one read. The write-ahead log (WAL) lets reads run beside a write: with
everything on one connection and one lock, 16 agents on two games made every GUI request wait behind the others
(the GUI's poll took 2.2-2.7 s instead of 14 ms)."""

from __future__ import annotations

import hashlib
import itertools
import logging
import os
import sqlite3
import sys
import threading
import time
import weakref
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path
from time import thread_time

from .app import maintenance
from .read_cache import ReadCache


class CorruptDatabaseError(sqlite3.DatabaseError):
    """An actionable failure which never removes or silently replaces damaged data."""
    def __init__(self, path, *, project=None):
        self.path = str(path)
        label = f"Project {project!r}" if project else 'decompdecomp'
        super().__init__(f"{label} cannot open a damaged SQLite database: {self.path}. "
                         "Keep this file and its -wal and -shm files together. "
                         "Restore a verified recovery or a consistent backup before reopening; do not delete the database.")


def corrupt_database(error):
    return (getattr(error, 'sqlite_errorcode', 0) & 255) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)

_transactions = threading.local()
# The revisions read during one tool call (Store.versions_held): (store, kind) -> (the store's commit count, revision).
_held_versions: ContextVar[dict | None] = ContextVar("held_versions", default=None)
_commits = itertools.count(1)


def in_transaction() -> bool:
    """Whether this thread holds a write transaction on any application Store.

    Long file synchronization must not run inside another project's transaction:
    acquiring a second project's locks there can invert the lock order. This is a
    transaction fence only; project/database selection remains explicit.
    """
    return bool(getattr(_transactions, 'depth', 0))


SCHEMA = """
CREATE TABLE IF NOT EXISTS variant_games(id TEXT PRIMARY KEY, primary_project TEXT NOT NULL, title TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS game_variants(
 game TEXT NOT NULL, variant TEXT NOT NULL, project TEXT NOT NULL UNIQUE, label TEXT NOT NULL,
 PRIMARY KEY(game,variant));
CREATE TABLE IF NOT EXISTS logical_functions(id TEXT PRIMARY KEY, game TEXT NOT NULL, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS variant_bindings(
 game TEXT NOT NULL, logical TEXT NOT NULL, variant TEXT NOT NULL, function_id INTEGER NOT NULL,
 relation TEXT NOT NULL, defines TEXT NOT NULL, override_source TEXT NOT NULL, target_hash TEXT NOT NULL,
 PRIMARY KEY(logical,variant,function_id));
CREATE TABLE IF NOT EXISTS variant_sources(
 logical TEXT NOT NULL, revision TEXT PRIMARY KEY, source TEXT NOT NULL, header TEXT NOT NULL,
 proofs TEXT NOT NULL, owner TEXT NOT NULL, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS variant_source_latest ON variant_sources(logical,created_at);
CREATE TABLE IF NOT EXISTS variant_edit_locks(game TEXT PRIMARY KEY, token TEXT NOT NULL, owner TEXT NOT NULL, process_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS variant_jobs(
 id TEXT PRIMARY KEY, game TEXT NOT NULL, project TEXT NOT NULL, state TEXT NOT NULL,
 progress TEXT NOT NULL, result TEXT, error TEXT, created_at REAL NOT NULL, runtime_id TEXT);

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
CREATE TABLE IF NOT EXISTS agent_selection(
  project TEXT NOT NULL, agent TEXT NOT NULL, policy TEXT NOT NULL, PRIMARY KEY(project, agent));
CREATE TABLE IF NOT EXISTS claims(
  function_id INTEGER PRIMARY KEY, agent_id INTEGER NOT NULL, claimed_at REAL, expires_at REAL);
CREATE TABLE IF NOT EXISTS claim_routing_samples(
  project_id INTEGER NOT NULL, function_id INTEGER NOT NULL, agent_id INTEGER NOT NULL,
  claimed_at REAL NOT NULL, profile TEXT NOT NULL, band TEXT NOT NULL,
  tested INTEGER NOT NULL DEFAULT 0, won INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY(function_id,agent_id,claimed_at));
CREATE INDEX IF NOT EXISTS idx_claim_routing_recent ON claim_routing_samples(project_id,claimed_at DESC);
CREATE TRIGGER IF NOT EXISTS claim_routing_function_delete AFTER DELETE ON functions BEGIN
  DELETE FROM claim_routing_samples WHERE function_id=OLD.id;
END;
CREATE TABLE IF NOT EXISTS matching_focus(
 function_id INTEGER PRIMARY KEY, focus TEXT NOT NULL, inputs TEXT NOT NULL, context_version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS claim_routing_focus(
 function_id INTEGER NOT NULL, agent_id INTEGER NOT NULL, claimed_at REAL NOT NULL, focus TEXT NOT NULL,
 inputs TEXT NOT NULL, context_version INTEGER NOT NULL,
 PRIMARY KEY(function_id,agent_id,claimed_at));
CREATE TRIGGER IF NOT EXISTS drop_claim_routing_focus AFTER DELETE ON claim_routing_samples BEGIN
 DELETE FROM claim_routing_focus WHERE function_id=OLD.function_id AND agent_id=OLD.agent_id AND claimed_at=OLD.claimed_at;
END;
CREATE TRIGGER IF NOT EXISTS drop_matching_focus_on_edit AFTER UPDATE OF best_source,target,relocs,unit,vram ON functions
 WHEN OLD.best_source IS NOT NEW.best_source OR OLD.target IS NOT NEW.target OR OLD.relocs IS NOT NEW.relocs
 OR OLD.unit IS NOT NEW.unit OR OLD.vram IS NOT NEW.vram BEGIN
 DELETE FROM matching_focus WHERE function_id=OLD.id;
END;
CREATE TRIGGER IF NOT EXISTS drop_matching_focus_on_delete AFTER DELETE ON functions BEGIN
 DELETE FROM matching_focus WHERE function_id=OLD.id;
END;
CREATE TABLE IF NOT EXISTS claim_routing_experiments(
  project_id INTEGER NOT NULL, run TEXT NOT NULL, function_id INTEGER NOT NULL, agent_id INTEGER NOT NULL,
  claimed_at REAL NOT NULL, arm TEXT NOT NULL, budget_key TEXT NOT NULL,
  profile TEXT NOT NULL, band TEXT NOT NULL, won INTEGER NOT NULL DEFAULT 0, ended_at REAL,
  PRIMARY KEY(project_id,run,function_id));
CREATE INDEX IF NOT EXISTS idx_routing_experiment_lease ON claim_routing_experiments(function_id,agent_id,claimed_at);
CREATE TRIGGER IF NOT EXISTS claim_routing_experiment_end AFTER DELETE ON claims BEGIN
  UPDATE claim_routing_experiments SET ended_at=(julianday('now')-2440587.5)*86400.0,
    won=COALESCE((SELECT won FROM claim_routing_samples WHERE function_id=OLD.function_id
                  AND agent_id=OLD.agent_id AND claimed_at=OLD.claimed_at),0)
  WHERE function_id=OLD.function_id AND agent_id=OLD.agent_id AND claimed_at=OLD.claimed_at AND ended_at IS NULL;
END;
CREATE TABLE IF NOT EXISTS attempts(
  id INTEGER PRIMARY KEY, function_id INTEGER, agent_id INTEGER, score INTEGER, compiled INTEGER,
  context_version INTEGER, source TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS reimport_attempt_history(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, function_name TEXT NOT NULL,
  rom_offset INTEGER, vram INTEGER, target_sha256 TEXT, attempt_id INTEGER NOT NULL,
  archived_at REAL NOT NULL, context_sha256 TEXT, score INTEGER, compiled INTEGER,
  attempted_at REAL, agent_id INTEGER, source_available INTEGER NOT NULL, record_sha256 TEXT NOT NULL, record BLOB NOT NULL,
  kind TEXT NOT NULL DEFAULT 'attempt');
CREATE INDEX IF NOT EXISTS idx_reimport_attempt_project ON reimport_attempt_history(project_id, id);
CREATE TABLE IF NOT EXISTS reimport_context_history(
  project_id INTEGER NOT NULL, digest TEXT NOT NULL, header BLOB NOT NULL,
  PRIMARY KEY(project_id, digest));
CREATE TABLE IF NOT EXISTS matching_milestones(
 function_id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, scope TEXT NOT NULL, kind TEXT NOT NULL,
 target_index INTEGER NOT NULL, source_digest TEXT NOT NULL, recorded_at REAL NOT NULL);
CREATE TRIGGER IF NOT EXISTS delete_matching_milestone AFTER DELETE ON functions BEGIN
 DELETE FROM matching_milestones WHERE function_id=OLD.id;
END;
CREATE TABLE IF NOT EXISTS attempt_hints(
  attempt_id INTEGER PRIMARY KEY, function_id INTEGER NOT NULL, summary TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS idx_attempt_hints_fn ON attempt_hints(function_id,attempt_id);
CREATE TABLE IF NOT EXISTS agent_variant_runs(
  id INTEGER PRIMARY KEY, function_id INTEGER NOT NULL, family TEXT NOT NULL,
  revision TEXT NOT NULL, trials INTEGER NOT NULL, best_score INTEGER, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_agent_variant_fn ON agent_variant_runs(function_id,id);
CREATE TABLE IF NOT EXISTS pairings(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, secret_hash TEXT NOT NULL, token TEXT,
  project TEXT, state TEXT NOT NULL DEFAULT 'pending', agent_id INTEGER,
  created_at REAL NOT NULL, decided_at REAL);
CREATE TABLE IF NOT EXISTS agent_family_targets(
  function_id INTEGER NOT NULL, scope TEXT NOT NULL, family TEXT NOT NULL,
  target_hash TEXT NOT NULL, PRIMARY KEY(function_id,scope,family,target_hash));
CREATE TABLE IF NOT EXISTS notes(
  id INTEGER PRIMARY KEY, project_id INTEGER, function_id INTEGER, agent_id INTEGER, text TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS score_commit_baselines(
 project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 function_id INTEGER NOT NULL REFERENCES functions(id) ON DELETE CASCADE,
 score INTEGER, PRIMARY KEY(project_id,function_id));
CREATE TABLE IF NOT EXISTS auto_match_commits(
 id TEXT PRIMARY KEY, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 function_id INTEGER NOT NULL REFERENCES functions(id) ON DELETE CASCADE,
 attempt_id INTEGER NOT NULL UNIQUE, agent_id INTEGER, created_at REAL NOT NULL, notes_after REAL NOT NULL,
 snapshot TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', commit_sha TEXT, error TEXT,
 retry_at REAL NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS idx_auto_match_pending ON auto_match_commits(project_id,state);
CREATE TABLE IF NOT EXISTS polish_failures(
    project_id INTEGER NOT NULL, function_id INTEGER NOT NULL, input_key TEXT NOT NULL,
    candidate_key TEXT NOT NULL, result TEXT NOT NULL, created_at REAL NOT NULL, cacheable INTEGER NOT NULL,
    PRIMARY KEY(project_id,function_id,input_key,candidate_key));
CREATE TABLE IF NOT EXISTS polish_patterns(
    project_id INTEGER NOT NULL, function_id INTEGER NOT NULL, shape TEXT NOT NULL,
    plan TEXT NOT NULL, created_at REAL NOT NULL,
    PRIMARY KEY(project_id,function_id,shape));
CREATE INDEX IF NOT EXISTS polish_pattern_shape ON polish_patterns(project_id,shape);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, project_id INTEGER, agent_id INTEGER, kind TEXT, detail TEXT, created_at REAL);
CREATE INDEX IF NOT EXISTS idx_functions_status ON functions(project_id, status, n_insns);
CREATE INDEX IF NOT EXISTS idx_attempts_fn ON attempts(function_id);
CREATE INDEX IF NOT EXISTS idx_attempts_worker ON attempts(function_id,agent_id);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(created_at);
CREATE INDEX IF NOT EXISTS idx_events_kind_id ON events(kind,id);
-- Session completion counts one agent's recent matches, not every historical match.
CREATE INDEX IF NOT EXISTS idx_events_agent_matches ON events(agent_id,created_at) WHERE kind='match';
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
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
CREATE TABLE IF NOT EXISTS reuse_trials(
  function_id INTEGER NOT NULL, signature TEXT NOT NULL, outcome TEXT NOT NULL, reason TEXT NOT NULL,
  PRIMARY KEY(function_id, signature));
CREATE TABLE IF NOT EXISTS repair_cursors(project_id INTEGER PRIMARY KEY, function_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS iterative_runs(
    id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, attempts INTEGER NOT NULL, matched INTEGER NOT NULL,
    bytes INTEGER NOT NULL, seconds REAL NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS repair_frontiers(
    function_id INTEGER PRIMARY KEY REFERENCES functions(id) ON DELETE CASCADE, context TEXT NOT NULL, state TEXT NOT NULL);


CREATE TABLE IF NOT EXISTS repair_origins(
  function_id INTEGER NOT NULL, source_hash TEXT NOT NULL, source_function_id INTEGER NOT NULL,
  source_stamp TEXT NOT NULL, target_stamp TEXT NOT NULL, names TEXT NOT NULL,
  PRIMARY KEY(function_id,source_hash,source_function_id));
CREATE TABLE IF NOT EXISTS repaired_pairs(
  function_id INTEGER NOT NULL, source_function_id INTEGER NOT NULL, source_stamp TEXT NOT NULL,
  target_stamp TEXT NOT NULL, PRIMARY KEY(function_id,source_function_id));
CREATE TABLE IF NOT EXISTS reuse_cursors(project_id INTEGER PRIMARY KEY, function_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS cross_game_index(
  function_id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, fingerprint TEXT NOT NULL,
  compiler TEXT NOT NULL, size INTEGER NOT NULL, matched_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_cross_game_fingerprint ON cross_game_index(fingerprint, compiler);
CREATE TABLE IF NOT EXISTS library_transfers(
 id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL,function_id INTEGER NOT NULL,
 source_game TEXT NOT NULL,source_name TEXT NOT NULL,source_slug TEXT NOT NULL DEFAULT '',outcome TEXT NOT NULL,reason TEXT,created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_library_transfers_project ON library_transfers(project_id,created_at);
CREATE TABLE IF NOT EXISTS cross_game_attempts(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, function_id INTEGER NOT NULL,
  source_project_id INTEGER NOT NULL, source_function_id INTEGER NOT NULL,
  outcome TEXT NOT NULL, reason TEXT, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_cross_game_attempts_project ON cross_game_attempts(project_id, created_at);
CREATE TABLE IF NOT EXISTS sdk_shapes(
 corpus TEXT NOT NULL, arch TEXT NOT NULL, big_endian INTEGER NOT NULL,
 name TEXT NOT NULL, fingerprint TEXT NOT NULL, size INTEGER NOT NULL, ops TEXT NOT NULL,
 PRIMARY KEY(corpus,arch,big_endian,name,fingerprint));
CREATE INDEX IF NOT EXISTS idx_sdk_shapes_size ON sdk_shapes(arch,big_endian,size);
CREATE TABLE IF NOT EXISTS sdk_sources(
  corpus TEXT NOT NULL, name TEXT NOT NULL, arch TEXT NOT NULL, big_endian INTEGER NOT NULL,
  source TEXT NOT NULL, header TEXT NOT NULL, compiler TEXT NOT NULL,
  PRIMARY KEY(corpus,name,arch,big_endian));
CREATE TABLE IF NOT EXISTS free_match_attempts(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, function_id INTEGER NOT NULL,
  strategy TEXT NOT NULL, outcome TEXT NOT NULL, reason TEXT, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS reuse_runs(
  id INTEGER PRIMARY KEY, project_id INTEGER NOT NULL, attempts INTEGER NOT NULL, matched INTEGER NOT NULL,
  bytes INTEGER NOT NULL, seconds REAL NOT NULL, created_at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_reuse_runs_project ON reuse_runs(project_id,id);
CREATE TABLE IF NOT EXISTS sdk_signatures(
  id INTEGER PRIMARY KEY, corpus TEXT NOT NULL, arch TEXT NOT NULL, big_endian INTEGER NOT NULL,
  name TEXT NOT NULL, fingerprint TEXT NOT NULL, size INTEGER NOT NULL,
  UNIQUE(corpus, arch, big_endian, name, fingerprint));
CREATE INDEX IF NOT EXISTS idx_sdk_signatures_fingerprint ON sdk_signatures(arch, big_endian, fingerprint);
CREATE TABLE IF NOT EXISTS compiler_tests(
  function_id INTEGER PRIMARY KEY, input_digest TEXT NOT NULL,
  completed_at REAL NOT NULL, result TEXT NOT NULL);
"""

# Columns added after the first release; applied in place to existing databases.
MIGRATIONS = [
    ("reimport_attempt_history", "kind", "TEXT NOT NULL DEFAULT 'attempt'"),
    ("attempts", "score_before", "INTEGER"),
    ("attempts", "score_improved", "INTEGER"),
    ("notes", "session_id", "INTEGER"),
    ("attempts", "handoff_inputs", "TEXT"),
    ("attempts", "steering", "TEXT"),                          # steering.py: a dead-looking variant's tag, as JSON
    ("attempts", "diff_digest", "TEXT"),                       # network.diff_digest: same score, different diff
    ("notes", "handoff_inputs", "TEXT"),
    ("notes", "score_before", "INTEGER"),
    ("notes", "score_after", "INTEGER"),
    ("reuse_trials", "feedback", "TEXT NOT NULL DEFAULT '{}'"),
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
    ("functions", "unpolished_source", "TEXT"),                  # saved matching C before its first accepted polish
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
    ("functions", "description", "TEXT"),                     # what it does, from its polished C's comment (readable.py)
    ("functions", "source_folder", "TEXT"),                   # folder under src/ the ROM export writes its C to (app/source_folders.py)
    ("functions", "description_source", "TEXT"),              # who wrote it: "agent" (readable.py), "sdk" (sdk_functions.py)
    ("symbols", "c_type", "TEXT"),                            # a data symbol's C type, once known (app/globals_view.py)
    ("symbols", "type_source", "TEXT"),                       # who said so: "agent", "emulator", ...
    ("symbols", "description", "TEXT"),                       # plain-English meaning of a data symbol (app/global_polish.py)
    ("symbols", "polished", "INTEGER NOT NULL DEFAULT 0"),    # data symbol reviewed, named/typed and described (app/global_polish.py)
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

# Created after the migrations above: they name columns older databases get from MIGRATIONS. A trigger only marks what
# a progress folder's render actually reads (saves._render), so work that stays in the database costs nothing.
# The update triggers also check the value changed: `UPDATE OF col` fires on any write to col, so a write of the same
# value, or of a functions.meta key the render doesn't read (only saves.SET_ASIDE_META's), re-rendered and rewrote a
# 27 MB manifest identical but for its stamp. DIRTY_UPDATE_TRIGGERS older databases have are replaced (_initialize).
DIRTY_META_KEYS = ("asm_code", "not_c", "asm_twin", "verified_assembly")  # = saves.SET_ASIDE_META (a test checks)
DIRTY_UPDATE_TRIGGERS = ("progress_dirty_functions_update", "progress_dirty_notes_update",
                         "progress_dirty_headers_update", "progress_dirty_symbols_update", "progress_dirty_agent_rename")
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
WHEN (OLD.name IS NOT NEW.name OR OLD.vram IS NOT NEW.vram OR OLD.size IS NOT NEW.size OR OLD.status IS NOT NEW.status
      OR OLD.matched_source IS NOT NEW.matched_source OR OLD.matched_agent_id IS NOT NEW.matched_agent_id
      OR OLD.best_source IS NOT NEW.best_source OR OLD.best_score IS NOT NEW.best_score
      OR OLD.best_agent_id IS NOT NEW.best_agent_id OR OLD.readable IS NOT NEW.readable
      OR (OLD.meta IS NOT NEW.meta AND CASE WHEN json_valid(COALESCE(OLD.meta,'{}')) AND json_valid(COALESCE(NEW.meta,'{}'))
          THEN json_extract(COALESCE(OLD.meta,'{}'),'$.asm_code') IS NOT json_extract(COALESCE(NEW.meta,'{}'),'$.asm_code')
            OR json_extract(COALESCE(OLD.meta,'{}'),'$.not_c') IS NOT json_extract(COALESCE(NEW.meta,'{}'),'$.not_c')
            OR json_extract(COALESCE(OLD.meta,'{}'),'$.asm_twin') IS NOT json_extract(COALESCE(NEW.meta,'{}'),'$.asm_twin')
            OR json_extract(COALESCE(OLD.meta,'{}'),'$.verified_assembly') IS NOT json_extract(COALESCE(NEW.meta,'{}'),'$.verified_assembly')
          ELSE 1 END))
 AND EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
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
WHEN (OLD.project_id IS NOT NEW.project_id OR OLD.function_id IS NOT NEW.function_id OR OLD.agent_id IS NOT NEW.agent_id
      OR OLD.text IS NOT NEW.text)
 AND EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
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
WHEN (OLD.project_id IS NOT NEW.project_id OR OLD.header IS NOT NEW.header OR OLD.unit IS NOT NEW.unit)
 AND EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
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
WHEN (OLD.project_id IS NOT NEW.project_id OR OLD.name IS NOT NEW.name OR OLD.address IS NOT NEW.address
      OR OLD.size IS NOT NEW.size OR OLD.kind IS NOT NEW.kind)
 AND EXISTS (SELECT 1 FROM projects WHERE id=NEW.project_id AND CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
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
WHEN OLD.name IS NOT NEW.name
 AND EXISTS (SELECT 1 FROM projects WHERE CASE WHEN json_valid(config) THEN json_extract(config,'$.kind') END='rom')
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
# Set only by a process that reads what the app keeps (app/tool_reader.py): it opens existing files as they are, with no
# schema upgrade, checkpoint or ANALYZE and without the writer gate, so starting it never makes the app's writers wait.
ATTACH_ONLY = False
IN_MEMORY = ":memory:"  # a database only its own connection sees: reads go through the writer's connection
# Every connection: WAL makes synchronous=NORMAL durable against app crashes (only an OS crash or power loss can
# drop the last commits, never corrupt), sorts and temporary indexes stay in memory, and pages are read through a
# memory map instead of being copied into each connection's own 2 MB cache.
# 64 MiB mmap per connection: covers hot B-tree pages while avoiding 256 MiB x 30+ project DBs
# accumulating 7.5+ GB of resident mapped pages across long multi-project sessions on macOS.
MMAP_SIZE_BYTES = 64 * 1024 * 1024
CONNECTION_PRAGMAS = ("PRAGMA synchronous=NORMAL", "PRAGMA temp_store=MEMORY", f"PRAGMA mmap_size={MMAP_SIZE_BYTES}")
WRITER_CACHE_KIB = 32 * 1024
# A project's writer: a home keeps several open, each filling its cache up to this, and reads go through the memory
# map anyway. 32 MiB each was ~700 MB of a running app's 3.9 GB with 22 projects open.
PROJECT_WRITER_CACHE_KIB = 8 * 1024
# Readers share the OS page cache through mmap_size=256MB, so a 2 MiB private page cache per idle reader
# avoids multiplying tens of megabytes across dozens of open project databases in multi-project sessions.
READER_CACHE_KIB = 2 * 1024
# Idle reading connections each Store keeps. Busier moments open more and close them when done: one connection
# per thread for ever left ~2,700 open, each with a cold cache and its functions registered again. But a new
# connection also parses the whole database schema before its first query, and a deep-search lane with many
# compile threads kept going past eight at once: sampled on a running 32-lane pass, that schema parsing
# (sqlite3InitOne) was a fifth of a lane's CPU. 32 covers a full burst while bounding per-project RSS.
READERS_KEPT = 32
# Prepared statements each connection keeps (Python's default is 128): the app's distinct queries outnumber that.
STATEMENT_CACHE = 512
# Bounds the statistics PRAGMA optimize gathers per index at startup (SQLite's suggested value): a project
# that was never analyzed is analyzed approximately in milliseconds, not by reading every row.
ANALYSIS_LIMIT = 400
# Tables smaller than this keep no statistics: measured near-empty (a new project, a table that fills during the
# session), the planner would scan them for the whole session even after they grow. Without statistics SQLite
# assumes a large table and uses its indexes, as it always has.
STATISTICS_MIN_ROWS = 10_000


def tune(conn, cache_kib):
    for pragma in CONNECTION_PRAGMAS + (f"PRAGMA cache_size=-{cache_kib}",):
        sqlite3.Connection.execute(conn, pragma).close()


class _ThreadReader:
    """Close a worker's SQLite reader when thread-local storage is released.

    SQLite connections contain cycles; dropping the last thread-local reference
    alone can leave their WAL/database descriptors open until cyclic GC runs.
    """
    def __init__(self,path,header_codec,repair_archive=None):
        from .payload_storage import Connection
        self.conn=sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw' if str(path)!=':memory:' else path,uri=str(path)!=':memory:',isolation_level=None,check_same_thread=False,factory=Connection,cached_statements=STATEMENT_CACHE)
        try:
            self.conn.row_factory=sqlite3.Row
            if repair_archive is not None:
                self.conn.repair_archive = repair_archive
                from .repair_archive import register
                register(self.conn)
            header_codec.register(self.conn)
            tune(self.conn, READER_CACHE_KIB)
            self.conn.execute("PRAGMA query_only=1").close()
        except BaseException:
            self.conn.close()
            raise

    def __del__(self):
        # A daemon may have owned the connection's Python lock when finalization
        # stopped it permanently. Waiting for that lock now deadlocks process exit.
        # These are query-only readers; normal worker teardown still closes them.
        if sys.is_finalizing():return
        # Only its owning thread reads this connection. Allow finalization from
        # another thread too, if the Store itself is collected after workers exit.
        # A finalizer never waits (#6919): if another thread holds the connection,
        # it closes itself when it is collected.
        lock=getattr(self.conn,'call_lock',None)
        if lock is None or not lock.acquire(blocking=False):return
        try:self.conn.close()
        except Exception:pass
        finally:lock.release()


# A write-ahead log this large was left by a run that ended without emptying it (SQLite empties it on its own past
# about 4 MB): such a database is set up in full, which moves the log into the database, as every open used to.
WAL_LEFTOVER_BYTES = 8 * 1024 * 1024
SCHEMA_STAMP = 'schema-stamp:store'  # (settings, beside schema_stamp.py's) which code set this database's schema up last, and its schema cookie then
_code_stamp = None


def code_stamp() -> str | None:
    """A digest of the code that can change a database's schema: this package's own modules (the schema, its
    migrations and every `install` they call live here). None when the source can't be read: every open sets up."""
    global _code_stamp
    if _code_stamp is None:
        import hashlib
        digest = hashlib.sha256()
        try:
            for file in sorted(Path(__file__).parent.glob('*.py')):
                digest.update(file.name.encode())
                digest.update(file.read_bytes())
            _code_stamp = digest.hexdigest()[:32]
        except OSError:
            _code_stamp = ''
    return _code_stamp or None


class Store:
    project_slug = None  # set on a project's own database, for diagnostics (db_diagnostics)

    def __init__(self, path: str | Path, *, repair_archive=None, project_namespace=None, stable_ids=False, require_existing=False):
        self.path = str(path)
        self.require_existing = require_existing
        self.repair_archive = repair_archive
        self.project_namespace, self.stable_ids = project_namespace,stable_ids
        self._readers = []  # idle reading connections, the most recently used last
        self._readers_lock = threading.Lock()
        if project_namespace is not None:
            from .shard_ids import bounds
            bounds(project_namespace)
            if repair_archive is None:raise ValueError('Project storage requires the existing shared repair archive.')
        from .writer_gate import WriterGate
        self.writer_gate=WriterGate(self.path)
        try:
            if ATTACH_ONLY and self.path != IN_MEMORY and Path(self.path).is_file():
                self._attach()
            elif not self._attach_current():
                with self.writer_gate.hold():
                    self._initialize()
                    self._mark_current()
        except BaseException as error:
            if hasattr(self,'conn'):self.conn.close()
            if isinstance(error, sqlite3.DatabaseError) and corrupt_database(error):
                raise CorruptDatabaseError(self.path) from error
            raise

    def _answer_migration_admin(self):
        """The SQL function that says whether a migration is writing. It keeps no reference to this Store, nor may any
        other callback the Store holds: project_files counts references to know whether anyone still uses a project's
        database before it closes it."""
        store = weakref.ref(self)
        self.conn.create_function('storage_migration_admin', 0,
                                  lambda: int(getattr(store(), '_migration_admin', False)))

    def _attach(self):
        """Open a database the app has already set up (ATTACH_ONLY): its connection functions, none of its DDL."""
        from .payload_storage import Connection
        self.conn = sqlite3.connect(Path(self.path).resolve().as_uri()+'?mode=rw', uri=True, check_same_thread=False,
                                    isolation_level=None, factory=Connection, cached_statements=STATEMENT_CACHE)
        self.conn.row_factory = sqlite3.Row
        self._migration_admin = False
        self._answer_migration_admin()
        if self.repair_archive is not None:
            self.conn.repair_archive = self.repair_archive
            from .repair_archive import register
            register(self.conn)
        if self.project_namespace is not None:
            marker = sqlite3.Connection.execute(self.conn,"SELECT value FROM settings WHERE key='project-id-namespace'").fetchone()
            if not marker or marker[0]!=str(self.project_namespace):
                raise ValueError('The project database identity is missing or incorrect. Restore a consistent backup.')
        from .shard_ids import bind
        bind(self.conn,self.project_namespace,self.stable_ids)
        from .header_storage import Codec
        self.header_codec = Codec()
        self.header_codec.register(self.conn)
        self.conn.execute("PRAGMA foreign_keys=ON")
        tune(self.conn, READER_CACHE_KIB)
        self._local = local = threading.local()
        self.read_cache = ReadCache(lambda: getattr(local, 'in_tx', False))  # (not `self`: see _answer_migration_admin)
        self._slow_queries = {}
        self._last_writer = None  # (where, when) the last write transaction ended: named by a writer that waited
        self._wal_watch = None  # a reader process never checkpoints (ATTACH_ONLY)
        self.project_rows_tracked = False  # (a database an older app made may lack the revision's triggers)
        self.lock = threading.RLock()

    def _schema_cookie(self):
        return sqlite3.Connection.execute(self.conn, "PRAGMA schema_version").fetchone()[0]

    def _attach_current(self) -> bool:
        """Open a database whose schema this same code has already set up, without setting it up again.

        Setting up runs the whole schema, every migration check, some clean-up deletes and a checkpoint, under the
        database's writer gate: 15-40 ms for a project, against 3.5 for the connection alone. One Autopilot worker
        opens every other game of the home as a donor, and each worker is a new process: on a home of 650 projects
        that was a sixth of the processor time of its reuse pass, and a wait at the gate of every database another
        worker was writing. The stamp names the code and the database's schema cookie, which SQLite changes with
        every schema change: a database another version touched, or one whose tables changed since, is set up."""
        stamp = code_stamp()
        if stamp is None or self.path == IN_MEMORY or not Path(self.path).is_file():
            return False
        try:
            if Path(self.path + '-wal').stat().st_size > WAL_LEFTOVER_BYTES:
                return False
        except OSError:
            pass
        try:
            self._attach()
            row = sqlite3.Connection.execute(self.conn, "SELECT value FROM settings WHERE key=?", (SCHEMA_STAMP,)).fetchone()
            current = bool(row) and row[0] == f"{stamp}:{self._schema_cookie()}"
        except (sqlite3.DatabaseError, ValueError):  # not set up at all, or not this project's: _initialize says which
            current = False
        if not current:
            if hasattr(self, 'conn'):
                self.conn.close()
                del self.conn
            return False
        # What a writing process has that a reader (ATTACH_ONLY) doesn't.
        self.conn.execute(f"PRAGMA journal_size_limit={WAL_SIZE_LIMIT_BYTES}").close()
        tune(self.conn, WRITER_CACHE_KIB if self.project_namespace is None else PROJECT_WRITER_CACHE_KIB)
        self.project_rows_tracked = True
        from .db_diagnostics import WalWatch
        self._wal_watch = WalWatch(self.path)
        return True

    def _mark_current(self):
        stamp = code_stamp()
        if stamp is None or self.path == IN_MEMORY:
            return
        try:
            self.conn.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (SCHEMA_STAMP, f"{stamp}:{self._schema_cookie()}"))
        except sqlite3.DatabaseError:  # (a read-only file: it is set up at each open, as before)
            pass

    def _initialize(self):
        from .payload_storage import Connection
        location = Path(self.path).resolve().as_uri()+'?mode=rw' if self.require_existing else self.path
        self.conn = sqlite3.connect(location, uri=self.require_existing, check_same_thread=False, isolation_level=None,factory=Connection,cached_statements=STATEMENT_CACHE)
        self.conn.row_factory = sqlite3.Row
        self._migration_admin = False
        self._answer_migration_admin()
        if self.repair_archive is not None:
            self.conn.repair_archive = self.repair_archive
            from .repair_archive import register
            register(self.conn)
        from .shard_ids import bind
        if self.require_existing and self.project_namespace is not None:
            try:marker = sqlite3.Connection.execute(self.conn,"SELECT value FROM settings WHERE key='project-id-namespace'").fetchone()
            except sqlite3.DatabaseError as error:
                if corrupt_database(error):raise
                raise ValueError('The project database is incomplete. Restore a consistent backup.') from error
            if not marker or marker[0]!=str(self.project_namespace):raise ValueError('The project database identity is missing or incorrect. Restore a consistent backup.')
        bind(self.conn,self.project_namespace,self.stable_ids)
        from .header_storage import Codec
        self.header_codec = Codec()
        self.header_codec.register(self.conn)
        if not self.require_existing and self.project_namespace is not None:
            if self.conn.execute("PRAGMA page_count").fetchone()[0] == 0:
                self.conn.execute("PRAGMA auto_vacuum=INCREMENTAL").close()
        self.conn.execute("PRAGMA journal_mode=WAL").close()  # see transcript_storage: an open one blocks SAVEPOINT
        self.conn.execute(f"PRAGMA journal_size_limit={WAL_SIZE_LIMIT_BYTES}")
        self.conn.execute("PRAGMA foreign_keys=ON")
        tune(self.conn, WRITER_CACHE_KIB if self.project_namespace is None else PROJECT_WRITER_CACHE_KIB)
        self.conn.executescript(SCHEMA)
        added = set()
        for table, column, ddl in MIGRATIONS:
            cols = {r[1] for r in self.conn.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")
                added.add(column)
        from .header_storage import install as install_headers
        install_headers(self.conn)
        from .payload_storage import install as install_payloads
        install_payloads(self.conn)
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
        dirty = (DIRTY_TRIGGERS.replace("ON context_versions", "ON context_history")
                 .replace("project_id,header,unit", "project_id,header_hash,unit")
                 .replace("OLD.header IS NOT NEW.header", "OLD.header_hash IS NOT NEW.header_hash"))
        # An older database's update triggers fire on writes of the same value: replace them in one transaction, so
        # no write between the drop and the create goes unmarked.
        stale = [row[0] for row in sqlite3.Connection.execute(self.conn,
                 "SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name IN (%s)" % ",".join("?" * len(DIRTY_UPDATE_TRIGGERS)),
                 DIRTY_UPDATE_TRIGGERS).fetchall() if "IS NOT NEW." not in (row[1] or "")]
        if stale:
            dirty = ("BEGIN IMMEDIATE;" + "".join(f"DROP TRIGGER IF EXISTS {name};" for name in stale) + dirty + "COMMIT;")
        self.conn.executescript(dirty)
        self.conn.executescript(MARK_TRIGGERS)
        if "aside_mark" in added:  # once: the marks of every function there is
            self.conn.execute(f"UPDATE functions SET {MARKS.replace('NEW.', '')} WHERE meta IS NOT NULL")
        # Project-local revisions invalidate cached contributor history in constant time, including
        # restores and score corrections that do not append a new attempt.
        self.conn.executescript("""
            CREATE TABLE IF NOT EXISTS history_revisions(project_id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, rewritten INTEGER NOT NULL);
            CREATE TRIGGER IF NOT EXISTS history_attempt_insert AFTER INSERT ON attempts BEGIN
                INSERT INTO history_revisions SELECT project_id,1,(NEW.id < (SELECT MAX(id) FROM attempts))
                FROM functions WHERE id=NEW.function_id
                ON CONFLICT(project_id) DO UPDATE SET revision=revision+1,
                    rewritten=rewritten+(NEW.id < (SELECT MAX(id) FROM attempts));
            END;
            CREATE TRIGGER IF NOT EXISTS history_attempt_delete AFTER DELETE ON attempts BEGIN
                INSERT INTO history_revisions SELECT project_id,1,1 FROM functions WHERE id=OLD.function_id
                ON CONFLICT(project_id) DO UPDATE SET revision=revision+1,rewritten=rewritten+1;
            END;
            CREATE TRIGGER IF NOT EXISTS history_attempt_update AFTER UPDATE OF
                function_id,agent_id,score,compiled,score_improved,created_at ON attempts
                WHEN OLD.function_id IS NOT NEW.function_id OR OLD.agent_id IS NOT NEW.agent_id
                OR OLD.score IS NOT NEW.score OR OLD.compiled IS NOT NEW.compiled
                OR OLD.score_improved IS NOT NEW.score_improved OR OLD.created_at IS NOT NEW.created_at BEGIN
                INSERT INTO history_revisions SELECT project_id,1,1 FROM functions WHERE id IN (OLD.function_id,NEW.function_id)
                ON CONFLICT(project_id) DO UPDATE SET revision=revision+1,rewritten=rewritten+1;
            END;
            CREATE TRIGGER IF NOT EXISTS history_function_update AFTER UPDATE OF n_insns,project_id ON functions
                WHEN OLD.n_insns IS NOT NEW.n_insns OR OLD.project_id IS NOT NEW.project_id BEGIN
                INSERT INTO history_revisions VALUES(OLD.project_id,1,1)
                ON CONFLICT(project_id) DO UPDATE SET revision=revision+1,rewritten=rewritten+1;
                INSERT INTO history_revisions VALUES(NEW.project_id,1,1)
                ON CONFLICT(project_id) DO UPDATE SET revision=revision+1,rewritten=rewritten+1;
            END;
            CREATE TRIGGER IF NOT EXISTS history_function_insert AFTER INSERT ON functions BEGIN
                INSERT INTO history_revisions VALUES(NEW.project_id,1,1)
                ON CONFLICT(project_id) DO UPDATE SET revision=revision+1,rewritten=rewritten+1;
            END;
            CREATE TRIGGER IF NOT EXISTS history_function_delete AFTER DELETE ON functions BEGIN
                INSERT INTO history_revisions VALUES(OLD.project_id,1,1)
                ON CONFLICT(project_id) DO UPDATE SET revision=revision+1,rewritten=rewritten+1;
            END;
        """)
        # Map recency needs scores/timestamps, never saved C. Cover the window query so opening
        # a project does not read hundreds of MB of historical source from attempt table pages.
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_history ON "
                          "attempts(function_id,id,agent_id,compiled,score,score_improved,created_at)")
        self.conn.execute("DROP INDEX IF EXISTS idx_attempts_recency")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_agent_time ON attempts(agent_id, created_at)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_unit ON functions(project_id, unit, status)")
        # the room looks a function up by its address for every match, best attempt and note the host sends: without
        # this each lookup read every function's assembly and sources (89 ms for 18,800 functions; now 0.02)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_vram ON functions(project_id, vram)")
        # a note the host sends is saved only when this function doesn't have it already: that look-up read every
        # note saved so far (3 ms each at 7,000 notes, so 60,000 incoming notes took over three minutes; now 0.01)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_agent_time ON attempts(agent_id,created_at)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_lookup ON notes(project_id, function_id)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_page ON notes(function_id,created_at DESC,id DESC)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_notes_session ON notes(function_id,agent_id,session_id)")
        # a function's events of one kind (polishing's tries on it: app/readable.py), without reading a game's whole feed
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_events_detail ON events(project_id, kind, detail)")
        # a project's last activity, for the project list and its page: read every one of its events (9 ms for ten
        # projects with 51,000 events, each sidebar ask; now 0.03)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_events_project_time ON events(project_id, created_at)")
        # Incremental notification polls seek by source ID, not timestamp. The time
        # index makes MAX(id) scan every historical event on each poll.
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_events_project_id ON events(project_id,id)")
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
        self.conn.execute("DELETE FROM cross_game_index WHERE project_id NOT IN (SELECT id FROM projects)")
        self.conn.execute("DELETE FROM library_transfers WHERE project_id NOT IN (SELECT id FROM projects)")
        # In a partition, other projects live in the catalog and their absence
        # from this database says nothing about whether the donor still exists.
        self.conn.execute("DELETE FROM cross_game_attempts WHERE project_id NOT IN (SELECT id FROM projects)"
                          + (" OR source_project_id NOT IN (SELECT id FROM projects)" if self.project_namespace is None else ""))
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
        from .project_views import install as install_views
        install_views(self.conn)
        # what the last run left in the log goes into the database now, and the log starts empty
        # This pragma returns a row. Leaving its cursor active can make the
        # savepoint below fail until Python happens to collect the cursor.
        self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()
        self.conn.execute("CREATE TABLE IF NOT EXISTS read_revisions(kind TEXT PRIMARY KEY, revision INTEGER NOT NULL)")
        # per thread: the reading connection it borrowed, and whether it's inside tx()
        self._local = local = threading.local()
        self.read_cache = ReadCache(lambda: getattr(local, 'in_tx', False))  # (not `self`: see _answer_migration_admin)
        for table, columns in (
                ('functions', 'target,relocs,asm,seed,name,unit,vram,n_insns,size,status,best_source,best_score,matched_source,meta,project_id,gone_mark,aside_mark'),
                ('projects', 'config,arch,big_endian,root'), ('symbols', None), ('context_versions', None)):
            self._track_reads(table, 'inputs', columns)
        self._track_reads('functions', 'targets', 'target,status,project_id,gone_mark,aside_mark',
            "OLD.target IS NOT NEW.target OR OLD.project_id IS NOT NEW.project_id OR "
            "OLD.gone_mark IS NOT NEW.gone_mark OR OLD.aside_mark IS NOT NEW.aside_mark OR "
            "(OLD.status='asm') != (NEW.status='asm')")
        self._track_reads('projects', 'targets', 'arch,big_endian')
        self._track_reads('functions', 'compiler_rows', 'name,vram,size,n_insns,status,project_id')
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_deep_ready ON "
                          "functions(project_id,status,gone_mark,(best_source IS NOT NULL),best_score)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_compiler_rows ON "
                          "functions(project_id,vram,id,name,size,n_insns,status)")
        self.conn.execute("CREATE TABLE IF NOT EXISTS read_snapshots(key TEXT PRIMARY KEY, version TEXT NOT NULL, value TEXT NOT NULL)")
        self.conn.execute('SAVEPOINT fingerprint_trigger_upgrade')
        try:
            # Replace the older broad config/preview triggers when upgrading an existing database.
            for table in ('functions', 'projects', 'symbols'):
                for event in ('insert', 'delete', 'update'):
                    self.conn.execute(f'DROP TRIGGER IF EXISTS read_fingerprints_{table}_{event}')
            self._track_reads('functions', 'fingerprints', 'target,relocs,status,project_id',
                "OLD.target IS NOT NEW.target OR OLD.relocs IS NOT NEW.relocs OR OLD.project_id IS NOT NEW.project_id OR "
                "(OLD.status='asm') != (NEW.status='asm')")
            self._track_reads('projects', 'fingerprints', 'arch,big_endian,config',
                "OLD.arch IS NOT NEW.arch OR OLD.big_endian IS NOT NEW.big_endian OR "
                "json_extract(OLD.config,'$.big_endian') IS NOT json_extract(NEW.config,'$.big_endian') OR "
                "json_extract(OLD.config,'$.kind') IS NOT json_extract(NEW.config,'$.kind')")
            self._track_reads('symbols', 'fingerprints', 'name,address,size,kind,project_id')
        except BaseException:
            self.conn.execute('ROLLBACK TO fingerprint_trigger_upgrade')
            self.conn.execute('RELEASE fingerprint_trigger_upgrade')
            raise
        else:
            self.conn.execute('RELEASE fingerprint_trigger_upgrade')
        self._track_reads('symbols', 'scope_symbols', 'name,address,size,kind,project_id')
        self._track_reads('context_versions', 'scope_context')
        self._track_reads('cross_game_index', 'reuse_index')
        self._track_reads('functions', 'matched_evidence', 'name,status,matched_source,project_id')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_cross_game_compiler_size ON cross_game_index(compiler,size,project_id,fingerprint,function_id)')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_functions_matched_id ON functions(status,id)')
        # SDK inventory is global, unlike the project-owned tables tracked above.
        for event in ('INSERT', 'UPDATE', 'DELETE'):
            self.conn.execute(f"CREATE TRIGGER IF NOT EXISTS read_sdk_inventory_{event} AFTER {event} ON sdk_signatures "
                              "BEGIN INSERT INTO read_revisions VALUES('sdk_names',1) "
                              "ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END")
        # Speculative lease cleanup reads shared names/owners, not token or usage
        # history. A durable revision also observes writes from another process.
        for event in ('INSERT', 'DELETE', 'UPDATE'):
            clause = 'UPDATE OF id,name,owner' if event == 'UPDATE' else event
            when = 'WHEN OLD.id IS NOT NEW.id OR OLD.name IS NOT NEW.name OR OLD.owner IS NOT NEW.owner' if event == 'UPDATE' else ''
            self.conn.execute(f"CREATE TRIGGER IF NOT EXISTS read_lease_identities_agents_{event.lower()} AFTER {clause} ON agents {when} "
                              "BEGIN INSERT INTO read_revisions VALUES('lease_identities',1) "
                              "ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END")
        # An edit of a row's name or owner, apart from rows coming and going: the permuter registers an agent for each run
        # (about one a second) and old ones are removed, so `lease_identities` moves all the time; the identities are
        # then kept up to date row by row, and only an edit has every row read again (Network._nonexclusive_agent_ids).
        self.conn.execute("CREATE TRIGGER IF NOT EXISTS read_lease_identity_edits_agents AFTER UPDATE OF id,name,owner ON agents "
                          "WHEN OLD.id IS NOT NEW.id OR OLD.name IS NOT NEW.name OR OLD.owner IS NOT NEW.owner "
                          "BEGIN INSERT INTO read_revisions VALUES('lease_identity_edits',1) "
                          "ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END")
        self._track_reads('projects', 'project_list', 'slug,name,root,config,arch,big_endian')
        self._track_reads('projects', 'project_rows')  # any column: Network._project caches whole rows
        self.project_rows_tracked = True
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_baseline ON attempts(function_id,score,id)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_attempts_context ON attempts(context_version,function_id)")
        from .history_changes import install as install_history_changes
        install_history_changes(self.conn)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_history ON functions(project_id,id,n_insns)")
        self._track_reads('functions', 'naming', 'name,meta,project_id')
        from .map_changes import install as install_map_changes
        install_map_changes(self.conn)
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_context_latest ON context_history(project_id,unit,version DESC)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_named_scan ON functions(project_id,status,id,name)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_functions_room_credit ON functions(project_id,matched_agent_id)")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_agents_origin_owner ON agents(origin,owner)")
        self._track_reads('functions', 'audit_layout', 'name,vram,rom_offset,size,project_id')
        # What the overview's status breakdown and libultra report read (app/engine/gui.py overview), besides the SDK
        # signatures (sdk_names) and the settings.
        self._track_reads('functions', 'assembly_report', 'name,status,size,meta,target,relocs,vram,unit,project_id')
        self._slow_queries = {}
        self._last_writer = None  # (where, when) the last write transaction ended: named by a writer that waited
        from .db_diagnostics import WalWatch
        self._wal_watch = None if self.path == IN_MEMORY else WalWatch(self.path)
        from .large_text_storage import install as install_large_text
        install_large_text(self.conn)
        from .shard_ids import remember
        remember(self.conn)
        from .polish_names import install as install_polish_names
        install_polish_names(self.conn)
        self._optimize()
        self.lock = threading.RLock()

    def _optimize(self):
        """Statistics for the query planner, gathered once when the process opens the database: no project
        database had any (never ANALYZEd), so SQLite guessed at every index. Bounded by ANALYSIS_LIMIT, and
        never a reason not to open: a busy or read-only file just keeps its old statistics."""
        try:
            self.conn.execute(f"PRAGMA analysis_limit={ANALYSIS_LIMIT}").close()
            self.conn.execute("PRAGMA optimize=0x10002").close()
            if sqlite3.Connection.execute(self.conn, "SELECT 1 FROM sqlite_master WHERE name='sqlite_stat1'").fetchone():
                cursor = sqlite3.Connection.execute(self.conn, "DELETE FROM sqlite_stat1 WHERE CAST(stat AS INTEGER) < ?",
                                                    (STATISTICS_MIN_ROWS,))
                if cursor.rowcount:
                    sqlite3.Connection.execute(self.conn, "ANALYZE sqlite_schema").close()  # reload what is left
        except sqlite3.OperationalError as error:
            logging.getLogger('decompdecomp').info('Database statistics not updated: %s', error)

    def _track_reads(self, table, kind, columns=None, condition=None):
        """Internal schema names only. Revisions commit/roll back with their source changes."""
        if table == "context_versions":
            table = "context_history"
        for event in ('INSERT', 'DELETE', 'UPDATE'):
            clause = f'UPDATE OF {columns}' if event == 'UPDATE' and columns else event
            if event == 'UPDATE' and columns and condition is None:
                condition_sql = ' OR '.join(f'OLD.{c} IS NOT NEW.{c}' for c in columns.split(','))
            else:
                condition_sql = condition if event == 'UPDATE' else None
            when = f'WHEN {condition_sql}' if condition_sql else ''
            records = ('NEW', 'OLD') if event == 'UPDATE' else (('NEW',) if event == 'INSERT' else ('OLD',))
            def project(record):
                if table == 'projects':
                    return f'{record}.id'
                if table == 'deep_permutation_passes':
                    return f'(SELECT project_id FROM functions WHERE id={record}.function_id)'
                return f'{record}.project_id'
            affected = ' UNION '.join(f'SELECT {project(r)} AS pid' for r in records)
            self.conn.execute(f"CREATE TRIGGER IF NOT EXISTS read_{kind}_{table}_{event.lower()} AFTER {clause} ON {table} {when} "
                f"BEGIN INSERT INTO read_revisions VALUES('{kind}',1) "
                "ON CONFLICT(kind) DO UPDATE SET revision=revision+1; "
                f"INSERT INTO read_revisions SELECT '{kind}:' || pid,1 FROM ({affected}) WHERE pid IS NOT NULL "
                "ON CONFLICT(kind) DO UPDATE SET revision=revision+1; END")

    def _wal_stamp(self):
        """The WAL index header SQLite keeps at the start of the -shm file (its change counter, frame count and
        salts), or None. Every connection's commit changes it, in this process or another: it is shared memory."""
        if self.path == IN_MEMORY or not hasattr(os, 'pread'):
            # Windows has no pread. The -shm file was opened and then dropped on every call there, until a long
            # restore ran out of files ("[Errno 24] Too many open files").
            return None
        fd = getattr(self, '_shm_fd', None)
        try:
            if fd is None:
                fd = self._shm_fd = os.open(self.path + '-shm', os.O_RDONLY)
            header = os.pread(fd, 48, 0)
        except OSError:
            if fd is not None:
                os.close(fd)
            self._shm_fd = None
            return None
        return header if len(header) == 48 else None

    def _snapshot_version(self, key):
        """read_revisions from one whole-table read, kept until any commit changes the WAL index or this process
        commits: a deep search asked about 24 revisions per candidate, each a query through the shared connection
        lock, for numbers that change only on a write."""
        stamp = self._wal_stamp()
        if stamp is None:
            return None
        commits = getattr(self, '_commit_seq', 0)
        kept = getattr(self, '_revision_snapshot', None)
        if kept is None or kept[0] != (commits, stamp):
            revisions = {row['kind']: row['revision'] for row in self.all('SELECT kind,revision FROM read_revisions')}
            kept = self._revision_snapshot = ((commits, stamp), revisions)  # (stamp taken before the read)
        return kept[1].get(key, 0)

    def read_version(self, kind, project=None):
        key = kind if project is None else f'{kind}:{project}'
        held = _held_versions.get()
        if getattr(self._local, 'in_tx', False):
            row = self.one('SELECT revision FROM read_revisions WHERE kind=?', key)
            return row['revision'] if row else 0
        if held is None:
            found = self._snapshot_version(key)
            if found is not None:
                return found
            row = self.one('SELECT revision FROM read_revisions WHERE kind=?', key)
            return row['revision'] if row else 0
        commits = getattr(self, '_commit_seq', 0)  # (taken before the read: a commit meanwhile makes it stale)
        kept = held.get((id(self), key))
        if kept is not None and kept[0] == commits:
            return kept[1]
        revision = self._snapshot_version(key)
        if revision is None:
            row = self.one('SELECT revision FROM read_revisions WHERE kind=?', key)
            revision = row['revision'] if row else 0
        held[(id(self), key)] = (commits, revision)
        return revision

    def held_one(self, sql: str, *args):
        """one(), read once per tool call (versions_held) until this process commits a write; inside a transaction
        or outside a call, always read. For rows a call asks for again and again: its function, project and claim."""
        held = _held_versions.get()
        if held is None or getattr(self._local, 'in_tx', False):
            return self.one(sql, *args)
        commits = getattr(self, '_commit_seq', 0)
        key = (id(self), sql, args)
        kept = held.get(key)
        if kept is not None and kept[0] == commits:
            return kept[1]
        row = self.one(sql, *args)
        held[key] = (commits, row)
        return row

    @staticmethod
    @contextmanager
    def versions_held():
        """Within one tool call, each revision is read once until this process commits a write.

        A compile asked read_revisions 91 times (of its 290 reads), about 3 ms each on a busy machine, for numbers
        that change only when something is written. Any commit through a Store of this process starts the reading
        afresh, so the call sees its own writes and other helpers' at once; another process's write (the permuter's
        child) is seen from the next call, as if it came just after this one."""
        if _held_versions.get() is not None:
            yield
            return
        token = _held_versions.set({})
        try:
            yield
        finally:
            _held_versions.reset(token)

    def optimize(self) -> bool:
        """Refresh the planner's statistics where they went stale (cheap when nothing did): the autosave, hourly.

        Returns False, having done nothing, when another writer holds the database: PRAGMA optimize may write
        (ANALYZE), and a crash report showed it failing with "database is locked" behind a long write. Statistics
        are a nicety, so it never queues behind real work; the caller asks again a little later."""
        with self.writer_gate.hold(blocking=False) as admitted:
            if not admitted or not self.lock.acquire(blocking=False):return False
            try:
                cursor=self.conn.execute('PRAGMA busy_timeout')
                timeout=cursor.fetchone()[0];cursor.close()
                self.conn.execute('PRAGMA busy_timeout=0').close()
                try:self.conn.execute("PRAGMA optimize").close()
                except sqlite3.OperationalError as error:
                    if getattr(error,'sqlite_errorcode',0) & 255 not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):raise
                    return False
                finally:self.conn.execute(f'PRAGMA busy_timeout={timeout}').close()
                return True
            finally:self.lock.release()

    @contextmanager
    def try_tx(self):
        """Optional bookkeeping never queues behind a local or remote writer."""
        callbacks=[]
        with self.writer_gate.hold(blocking=False) as admitted:
            if not admitted:
                yield None
                return
            if not self.lock.acquire(blocking=False):
                yield None
                return
            try:
                cursor=self.conn.execute('PRAGMA busy_timeout')
                timeout=cursor.fetchone()[0];cursor.close()
                self.conn.execute('PRAGMA busy_timeout=0').close()
                try:
                    with ExitStack() as stack:
                        try:db=stack.enter_context(self._transaction(callbacks))
                        except sqlite3.OperationalError as error:
                            if getattr(error,'sqlite_errorcode',0) & 255 != sqlite3.SQLITE_BUSY:raise
                            yield None
                            return
                        yield db
                finally:self.conn.execute(f'PRAGMA busy_timeout={timeout}').close()
            finally:self.lock.release()
        for callback in callbacks:callback()

    @contextmanager
    def tx(self, *, wait=None):
        """Wait outside SQLite for cooperating writers, then execute the body exactly once.

        wait can report/cancel acquisition. Raw external SQLite writers retain their
        configured busy timeout; transaction bodies and commits are never replayed.
        """
        callbacks=[]
        from .db_diagnostics import caller
        queued=(time.monotonic(),caller(1))
        with self.writer_gate.hold(wait=wait):
            with self._transaction(callbacks,wait=wait,queued=queued) as db:
                yield db
        for callback in callbacks:callback()

    @contextmanager
    def _transaction(self,callbacks,*,wait=None,queued=None):
        from . import db_diagnostics
        from .request_timing import timed_lock
        deadline = None
        while True:
            busy=False
            with timed_lock(self.lock,'write_lock_wait'):
                if getattr(self._local, "in_tx", False):
                    yield self.conn
                    return
                cursor=self.conn.execute('PRAGMA busy_timeout')
                timeout=cursor.fetchone()[0];cursor.close()
                if wait is None and deadline is None:
                    deadline=time.monotonic()+timeout/1000
                # Another process (including the permuter child) can own SQLite's
                # writer. Do not pin our local writer mutex for the full busy timeout.
                interval=100 if wait is not None else min(timeout,100,max(0,int((deadline-time.monotonic())*1000)))
                self.conn.execute(f'PRAGMA busy_timeout={interval}').close()
                try:
                    self.conn.execute("BEGIN IMMEDIATE")
                except sqlite3.OperationalError as error:
                    code=getattr(error,'sqlite_errorcode',0) & 255
                    if code not in (sqlite3.SQLITE_BUSY,sqlite3.SQLITE_LOCKED):raise
                    if wait is None and (code!=sqlite3.SQLITE_BUSY or time.monotonic()>=deadline):raise
                    busy=True
                    busy_error=error
                finally:
                    self.conn.execute(f'PRAGMA busy_timeout={timeout}').close()
                if not busy:
                    began = time.monotonic()
                    began_cpu = thread_time()
                    where = queued[1] if queued else db_diagnostics.caller(1)
                    if queued:
                        last = self._last_writer
                        db_diagnostics.write_waited(began-queued[0], where,
                                                    last[0] if last and last[1] >= queued[0] else None,
                                                    self.project_slug)
                    self._local.in_tx = True
                    self._local.after_commit = []
                    _transactions.depth = getattr(_transactions, 'depth', 0) + 1
                    try:
                        yield self.conn
                        self.conn.execute("COMMIT")
                        self._commit_seq = next(_commits)  # (read_version's held revisions are stale now)
                    except BaseException:
                        if self.conn.in_transaction:self.conn.execute("ROLLBACK")
                        self._local.after_commit = []
                        raise
                    finally:
                        self._local.in_tx = False
                        _transactions.depth -= 1
                        ended = time.monotonic()
                        self._last_writer = (where, ended)
                        db_diagnostics.long_write(ended-began, where, thread_cpu=thread_time()-began_cpu)
                    callbacks.extend(self._local.after_commit)
                    self._local.after_commit = []
                    if self._wal_watch is not None:
                        callbacks.append(lambda: self._wal_watch.check(self.conn, self.lock))
            if not busy:break
            # No transaction or process-local writer lock is held while reporting/cancelling.
            if wait is not None:
                wait()
                delay=.05
            else:
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    raise busy_error
                delay=min(.05,remaining)
            time.sleep(delay)

    def after_commit(self, callback):
        """Publish external derived evidence only after its enclosing write succeeds."""
        if getattr(self._local, 'in_tx', False):
            self._local.after_commit.append(callback)
        else:
            callback()

    def _reader(self) -> sqlite3.Connection | None:
        """A connection for reading, borrowed by this thread until _release_reader(), or None: inside tx() (a read
        there must see what the transaction wrote) and for an in-memory database, reads go through the writer's
        connection. A read made while the thread already has one (a SQL function reading again) shares it."""
        if self.path == IN_MEMORY or getattr(self._local, "in_tx", False):
            return None
        reader = getattr(self._local, "reader", None)
        if reader is None:
            with self._readers_lock:
                reader = self._readers.pop() if self._readers else None
            if reader is None:
                reader = _ThreadReader(self.path,self.header_codec,self.conn.repair_archive)
            self._local.reader = reader
        self._local.readers = getattr(self._local, "readers", 0) + 1
        # Shared, not copied: detail_tables is an immutable set that connections only ever replace.
        reader.conn.detail_tables=self.conn.detail_tables
        return reader.conn

    def _release_reader(self):
        """Give the borrowed connection back when the thread's outermost read ends."""
        self._local.readers -= 1
        if self._local.readers:
            return
        reader = self._local.reader
        self._local.reader = None
        with self._readers_lock:
            if len(self._readers) < READERS_KEPT:
                self._readers.append(reader)
                return
        reader.conn.close()

    def close_readers(self):
        """Close the idle reading connections (the writer's is closed by its owner)."""
        with self._readers_lock:
            readers, self._readers = self._readers, []
        for reader in readers:
            reader.conn.close()

    def trim_idle(self):
        """Release idle readers, cached query results and SQLite page cache without disrupting active callers."""
        self.close_readers()
        if hasattr(self, 'read_cache'):
            self.read_cache.clear_idle()
        from .app import history_summary
        history_summary.clear_store(self)
        if not getattr(getattr(self, '_local', None), 'in_tx', False):
            if self.lock.acquire(blocking=False):
                try:
                    from .payload_storage import raw
                    raw(self.conn, 'PRAGMA shrink_memory').close()
                except sqlite3.Error:
                    pass
                finally:
                    self.lock.release()

    def _read(self, sql: str, args: tuple, single: bool, *, consume=None):
        if maintenance._priority and not getattr(self._local, 'in_tx', False):
            # Background work waits its share here while a foreground Autopilot runs (maintenance.yield_to_priority),
            # never inside a write transaction, whose lock the run would then wait for.
            maintenance.yield_to_priority()
        started = time.monotonic()
        # Two CPU clock reads per query; finer per-phase clocks materially tax fast reads.
        started_cpu = thread_time()
        self._local.read_phases = {}  # durations only: request_timing.sql_read adds them up
        self._local.read_via = 'reader'
        try:
            if consume is not None:
                return self._read_rows(sql, args, single, consume)
            return self._read_rows(sql, args, single)
        finally:
            elapsed = time.monotonic() - started
            cpu_elapsed = thread_time() - started_cpu
            from .request_timing import sql_read
            phases = self._local.read_phases
            sql_read(elapsed, phases)
            if elapsed >= 0.25:
                # Never log bindings or SQL text: either can contain private source or credentials.
                key = hashlib.sha256(sql.encode()).hexdigest()[:12]
                if started - self._slow_queries.get(key, float('-inf')) >= 60:
                    if len(self._slow_queries) >= 128:
                        self._slow_queries.clear()
                    self._slow_queries[key] = started
                    caller = sys._getframe(2)
                    logging.getLogger('decompdecomp').warning(
                        'Slow database read %.3fs [%s] at %s:%s (%s) connection=%.3fs lock_wait=%.3fs execute=%.3fs fetch=%.3fs via=%s %s thread_cpu=%.3fs', elapsed, key,
                        Path(caller.f_code.co_filename).name, caller.f_lineno, caller.f_code.co_name,
                        *(phases.get(k, 0) for k in ('connection', 'lock_wait', 'execute', 'fetch')),
                        self._local.read_via, self._plan_shape(sql, args), cpu_elapsed)

    def _read_rows(self, sql: str, args: tuple, single: bool, consume=None):
        started = time.perf_counter()
        phases = self._local.read_phases
        try:
            conn = self._reader()
        finally:
            phases['connection'] = time.perf_counter() - started
        if conn is not None and getattr(self._local, "readers", 0):
            try:
                return self._query(conn, sql, args, single, consume)
            finally:
                self._release_reader()
        return self._query(conn, sql, args, single, consume)

    def _query(self, conn, sql, args, single, consume):
        phases = self._local.read_phases
        def query(connection):
            executing = time.perf_counter()
            try:
                cur = connection.execute(sql, args)
            finally:
                # Failed reads can spend the entire SQLite busy timeout here.
                phases['execute'] = time.perf_counter() - executing
            fetching = time.perf_counter()
            try:
                if consume is not None:
                    return consume(cur)
                return cur.fetchone() if single else cur.fetchall()
            finally:
                cur.close()
                phases['fetch'] = time.perf_counter() - fetching
        if conn is None:
            # Reads inside a transaction (or of an in-memory database) share the writer's connection and its lock.
            self._local.read_via = 'writer-transaction' if getattr(self._local, 'in_tx', False) else 'writer'
            waiting = time.perf_counter()
            with self.lock:
                phases['lock_wait'] = time.perf_counter() - waiting
                return query(self.conn)
        return query(conn)

    def _plan_shape(self, sql, args):
        """The slow read's query plan as counts (db_diagnostics.plan_shape), read on a reading connection."""
        from .db_diagnostics import plan_shape
        if self.path == IN_MEMORY or getattr(self._local, 'in_tx', False):
            with self.lock:
                return plan_shape(self.conn, sql, args)
        conn = self._reader()
        try:
            return plan_shape(conn, sql, args)
        finally:
            self._release_reader()

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        return self._read(sql, args, single=True)

    def cached_one(self, sql: str, *args) -> sqlite3.Row | None:
        """Reuse one row per reader while its committed SQLite database is unchanged."""
        conn = self._reader()
        if conn is None:
            return self.one(sql, *args)
        try:
            reader = self._local.reader
            from .payload_storage import raw
            cursor = raw(conn, 'PRAGMA data_version')
            try:
                version = cursor.fetchone()[0]
            finally:
                cursor.close()
            # SQLite's version is only comparable on the same connection. Check it
            # before loading the row so a concurrent commit invalidates the next read.
            key = (version, sql, args)
            cached = getattr(reader, 'cached_row', None)
            if cached is not None and cached[0] == key:
                return cached[1]
            row = self.one(sql, *args)
            reader.cached_row = (key, row)
            return row
        finally:
            self._release_reader()

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        return self._read(sql, args, single=False)

    def scan(self, sql, consume, *args):
        """Consume a query's rows before releasing its reader, without a temporary result list."""
        return self._read(sql, args, single=False, consume=consume)
