"""Durable compiler experiments with a separate SQLite writer per project."""
import json
import threading
from pathlib import Path

from ..large_text_storage import install
from ..store import IN_MEMORY
from .transcript_storage import TranscriptStore

SUFFIX = '.compiler-trials.sqlite3'
TABLE = 'compiler_trial_evidence'
PENDING = 'compiler-trial-payload-cleanup'
_open_lock = threading.Lock()


def path(store):
    return Path(store.path + SUFFIX)


def legacy_table(store):
    return store.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", TABLE)


def install_table(db, *, legacy=False):
    project = ' REFERENCES projects(id) ON DELETE CASCADE' if legacy else ''
    function = ' REFERENCES functions(id) ON DELETE CASCADE' if legacy else ''
    db.execute(f'CREATE TABLE IF NOT EXISTS {TABLE}('
               f'id TEXT PRIMARY KEY,project_id INTEGER NOT NULL{project},'
               f'function_id INTEGER NOT NULL{function},agent_id INTEGER NOT NULL,'
               'record TEXT NOT NULL,created_at REAL NOT NULL)')
    install(db, (TABLE,))


class TrialStore(TranscriptStore):
    def _initialize(self):
        super()._initialize()
        install_table(self.conn)
        self.conn.execute(f'CREATE INDEX IF NOT EXISTS compiler_trials_function '
                          f'ON {TABLE}(project_id,function_id,created_at)')


def sidecar(store, *, create=False):
    with _open_lock:
        opened = getattr(store, '_compiler_trial_store', None)
        if opened is None and (create or path(store).is_file()):
            opened = store._compiler_trial_store = TrialStore(
                IN_MEMORY if store.path == IN_MEMORY else path(store),
                repair_archive=store.conn.repair_archive)
        return opened


def rows(store, pid, *, function=None, trial_ids=None, newest=None):
    conditions, args = ['project_id=?'], [pid]
    if function is not None:
        conditions.append('function_id=?')
        args.append(function)
    if trial_ids is not None:
        conditions.append('id IN (SELECT value FROM json_each(?))')
        args.append(json.dumps(sorted(trial_ids)))
    query = f'SELECT id,function_id,record,created_at FROM {TABLE} WHERE ' + ' AND '.join(conditions)
    query += ' ORDER BY created_at DESC,id DESC'
    if newest is not None:
        query += ' LIMIT ?'
        args.append(newest)
    # Read the source first so a batch that moves between the two reads can
    # appear twice, but cannot disappear from both snapshots.
    found = {row['id']: row for row in store.all(query, *args)} if legacy_table(store) else {}
    if archive := sidecar(store):
        found.update((row['id'], row) for row in archive.all(query, *args))
    ordered = sorted(found.values(), key=lambda row: (row['created_at'], row['id']), reverse=True)
    return ordered[:newest]


def migrate(store, log):
    """Copy compressed bytes in restartable batches before reclaiming legacy payloads."""
    from ..payload_links import collect, indexed, release
    from .maintenance import checkpoint

    moved = 0
    if legacy_table(store) and store.one(f'SELECT 1 FROM main.{TABLE} LIMIT 1'):
        target = sidecar(store, create=True)
        while True:
            log.check_cancel()
            log.progress({'phase': 'Moving saved compiler experiments', 'done': moved, 'total': None})
            with store.tx(wait=log.check_cancel) as db:
                # Bounded by row count and compressed bytes. A large individual
                # payload still advances the migration on its own.
                batch = db.execute(f"SELECT t.rowid, COALESCE(s.stored_bytes,length(CAST(t.record AS BLOB))) AS size "
                                   f"FROM main.{TABLE} t LEFT JOIN payload_sizes s "
                                   "ON s.hash=CASE WHEN typeof(t.record)='blob' THEN lower(hex(t.record)) END "
                                   "ORDER BY t.rowid LIMIT 64").fetchall()
                if not batch:
                    break
                selected, size = [], 0
                for row in batch:
                    if selected and size + row['size'] > 4 * 1024 * 1024:
                        break
                    selected.append(row)
                    size += row['size']
                hashes = []
                with target.tx(wait=log.check_cancel) as archive:
                    for item in selected:
                        row = db.execute(f'SELECT * FROM main.{TABLE} WHERE rowid=?',
                                         (item['rowid'],)).fetchone()
                        inserted = archive.execute(
                            f'INSERT OR IGNORE INTO {TABLE} VALUES(?,?,?,?,?,?)', tuple(row)).rowcount
                        if isinstance(row['record'], bytes):
                            key = row['record'].hex()
                            hashes.append(key)
                            if inserted:
                                blob = db.execute('SELECT hash,payload,raw_bytes FROM text_payloads WHERE hash=?',
                                                  (key,)).fetchone()
                                if blob is None:
                                    raise ValueError('A saved compiler experiment is missing its payload. Restore a database backup.')
                                archive.execute('INSERT OR IGNORE INTO text_payloads VALUES(?,?,?)', tuple(blob))
                # The destination commits first. Replaying after an interruption
                # keeps IDs stable and will only remove rows already copied.
                db.executemany(f'DELETE FROM {TABLE} WHERE rowid=?', ((row['rowid'],) for row in selected))
                if hashes and not indexed(db):
                    db.execute('INSERT OR IGNORE INTO settings VALUES(?,?)', (PENDING, '1'))
                else:
                    release(db, hashes)
                moved += len(selected)
            checkpoint()
    if store.one('SELECT 1 FROM settings WHERE key=?', PENDING):
        collect(store, log)
        with store.tx(wait=log.check_cancel) as db:
            db.execute('DELETE FROM settings WHERE key=?', (PENDING,))
    return moved
