"""Compressed project analysis details. The operational rows publish their content references."""
import json
import threading
import time
from pathlib import Path

from ..payload_storage import digest, pack, unpack
from .transcript_storage import TranscriptStore

SUFFIX = '.analysis.sqlite3'
ROM_PREFIX = 'rom-explorer:'
_open_lock = threading.Lock()


class AnalysisStore(TranscriptStore):
    def _initialize(self):
        super()._initialize()
        self.conn.execute('CREATE TABLE IF NOT EXISTS analysis_payloads('
                          'hash TEXT PRIMARY KEY,payload BLOB NOT NULL)')


def sidecar(store, *, create=False):
    with _open_lock:
        opened = getattr(store, '_analysis_store', None)
        path = Path(store.path + SUFFIX)
        if opened is None and (create or path.is_file()):
            opened = store._analysis_store = AnalysisStore(path, repair_archive=store.conn.repair_archive)
        return opened


def _save(store, value):
    # The project writer is held by the caller. Commit the immutable detail
    # before its reference, so rollback or interruption can only leave an orphan.
    text = json.dumps(value, separators=(',', ':'))
    key = digest(text)
    archive = sidecar(store, create=True)
    if not archive.one('SELECT 1 FROM analysis_payloads WHERE hash=?', key):
        blob = pack(text)
        with archive.tx() as db:
            db.execute('INSERT OR IGNORE INTO analysis_payloads VALUES(?,?)', (key, blob))
    return key


def load(store, key):
    if archive := sidecar(store):
        row = archive.one('SELECT payload FROM analysis_payloads WHERE hash=?', key)
        if row:
            return json.loads(unpack(key, row['payload']))
    return None


def comparison_summary(store, result):
    if not result.get('ranked'):
        return result
    ranked = result['ranked']
    summary = {key: value for key, value in result.items() if key != 'ranked'}
    summary['ranked_ref'] = _save(store, ranked)
    # Compiler verification can use the compact evidence even if the detailed
    # table has to be regenerated.
    summary['exact_profiles'] = [[row['toolchain'], row['flags']] for row in ranked
                                 if row.get('exact') and 'toolchain' in row and 'flags' in row]
    return summary


def save_comparison(net, project, function, input_digest, result):
    store = net.project_store(project)
    with store.tx() as db:
        saved = result if store is net.store else comparison_summary(store, result)
        db.execute('INSERT OR REPLACE INTO compiler_tests VALUES(?,?,?,?)',
                   (function, input_digest, time.time(), json.dumps(saved)))


def comparison(store, row):
    result = json.loads(row['result'])
    reference = result.pop('ranked_ref', None)
    if reference:
        ranked = load(store, reference)
        if ranked is None:
            # Compaction might have retired a reference this read raced with.
            latest = store.one('SELECT * FROM compiler_tests WHERE function_id=?', row['function_id'])
            if latest and latest['result'] != row['result']:
                row = latest
                result = json.loads(row['result'])
                reference = result.pop('ranked_ref', None)
                ranked = load(store, reference) if reference else result.get('ranked')
        result['ranked'] = ranked if ranked is not None else []
    result.pop('exact_profiles', None)
    return row, result


def rom_metadata(store, state):
    report = state.get('report')
    if not report:
        return state
    return {key: value for key, value in state.items() if key != 'report'} | {
        'report_image': report['image_hash'],
        'report_ref': _save(store, report),
    }


def migrate(store, log):
    """Move legacy rankings and ROM maps during the cancellable compaction job."""
    from .maintenance import checkpoint

    cursor = None
    moved = 0
    while True:
        log.check_cancel()
        where, args = ('', ()) if cursor is None else ('WHERE function_id>?', (cursor,))
        with store.tx(wait=log.check_cancel) as db:
            rows = db.execute(f'SELECT function_id,result FROM compiler_tests {where} '
                              'ORDER BY function_id LIMIT 32', args).fetchall()
            if not rows:
                break
            for row in rows:
                try:
                    result = json.loads(row['result'])
                except ValueError:
                    continue
                if isinstance(result, dict) and result.get('ranked'):
                    db.execute('UPDATE compiler_tests SET result=? WHERE function_id=?',
                               (json.dumps(comparison_summary(store, result)), row['function_id']))
                    moved += 1
            cursor = rows[-1]['function_id']
        log.progress({'phase': 'Moving compiler comparison rankings', 'done': moved, 'total': None})
        checkpoint()
    log.check_cancel()
    log.progress({'phase': 'Moving ROM Explorer reports'})
    with store.tx(wait=log.check_cancel) as db:
        for row in db.execute("SELECT key,value FROM settings WHERE key GLOB 'rom-explorer:*'").fetchall():
            try:
                state = json.loads(row['value'])
            except ValueError:
                continue
            if isinstance(state, dict) and state.get('report'):
                db.execute('UPDATE settings SET value=? WHERE key=?',
                           (json.dumps(rom_metadata(store, state)), row['key']))
    _collect(store, log)


def _collect(store, log):
    if not (archive := sidecar(store)):
        return
    log.check_cancel()
    with store.tx(wait=log.check_cancel) as db:
        references = [row[0] for row in db.execute(
            "SELECT json_extract(result,'$.ranked_ref') FROM compiler_tests WHERE json_valid(result) "
            "UNION SELECT json_extract(value,'$.report_ref') FROM settings "
            "WHERE key GLOB 'rom-explorer:*' AND json_valid(value)") if row[0]]
        with archive.tx(wait=log.check_cancel) as target:
            target.execute('DELETE FROM analysis_payloads WHERE hash NOT IN '
                           '(SELECT value FROM json_each(?))', (json.dumps(references),))
