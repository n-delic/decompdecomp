"""Bounded post-match analysis and installed-rule verification of frozen captures."""
import json
import logging
import os
import threading
import time

from . import purpose_work, repair_replay

_SLOT = threading.BoundedSemaphore(1)
KEY = 'automatic_repair_analysis'
SCHEMA_MODULES = ('app/repair_outcomes.py', 'large_text_storage.py', 'payload_storage.py')
SCHEMA = '''CREATE TABLE IF NOT EXISTS repair_outcome_analysis(
 example_id INTEGER PRIMARY KEY REFERENCES repair_examples(id) ON DELETE CASCADE,
 state TEXT NOT NULL, report TEXT NOT NULL, updated_at REAL NOT NULL)'''


def prepare(feedback):
    from .. import schema_stamp
    if not schema_stamp.current(feedback.store, 'repair-outcomes', *SCHEMA_MODULES):
        with feedback.store.tx() as db:
            db.execute(SCHEMA)
            from ..large_text_storage import install
            install(db, ('repair_outcome_analysis',))
            db.execute(QUEUE)
            if 'verify_coverage' not in {row['name'] for row in db.execute('PRAGMA table_info(repair_analysis_queue)')}:
                db.execute('ALTER TABLE repair_analysis_queue ADD COLUMN verify_coverage INTEGER NOT NULL DEFAULT 0')
            db.execute('''CREATE TABLE IF NOT EXISTS repair_coverage_verdicts(
                attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE,
                failed_attempt_id INTEGER NOT NULL, failed_source_sha256 TEXT NOT NULL,
                family TEXT NOT NULL, verified_at REAL NOT NULL)''')
            db.execute('CREATE INDEX IF NOT EXISTS idx_repair_analysis_queue_order ON repair_analysis_queue(created_at,example_id)')
            schema_stamp.stamp(db, 'repair-outcomes', *SCHEMA_MODULES)
    pending=tuple(feedback.net.__dict__.get('_repair_analysis_pending',()))
    placeholders=','.join('?' for _ in pending) or '-1'
    # The two state fixes below only matter when a row is in that state: look first, and take the writer only then.
    if not (feedback.store.one('SELECT 1 FROM repair_outcome_analysis WHERE state=? AND example_id NOT IN ('+placeholders+') LIMIT 1',
                               'running',*pending)
            or feedback.store.one("SELECT 1 FROM repair_outcome_analysis WHERE state='interrupted' AND example_id IN "
                                  "(SELECT example_id FROM repair_analysis_queue) LIMIT 1")):
        return
    with feedback.store.tx() as db:
        db.execute('UPDATE repair_outcome_analysis SET state=?,report=?,updated_at=? WHERE state=? AND example_id NOT IN ('+placeholders+')',
                   ('interrupted',json.dumps({'skipped':'Analysis interrupted. Run manual replay to retry; selected source is unchanged.'}),time.time(),'running',*pending))
        db.execute("UPDATE repair_outcome_analysis SET state='pending',report='{}' WHERE state='interrupted' AND example_id IN (SELECT example_id FROM repair_analysis_queue)")


def enabled(feedback):
    row = feedback.net.store.one('SELECT value FROM settings WHERE key=?',KEY)
    return row is None or row['value']=='true'


def configure(feedback,value):
    if not isinstance(value,bool):raise ValueError('Automatic repair analysis must be true or false.')
    with feedback.net.store.tx() as db:
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(KEY,json.dumps(value)))
    # The next capture or analysis request resumes a paused queue.


def result(feedback,case_id,include_source=True):
    feedback = feedback.owner(case_id)
    prepare(feedback)
    row = feedback.store.one('SELECT * FROM repair_outcome_analysis WHERE example_id=?',case_id)
    if not row:return None
    report=json.loads(row['report'])
    if not include_source:
        # Compiler errors/dumps can quote source too. Summary exports retain only counts.
        minimized=report.get('minimization') or {}
        report={'summary':report.get('summary',{}),'minimization':{k:minimized[k] for k in
                ('edits','retained','reverted','exhausted','individual_checks') if k in minimized},
                'baseline_score':report.get('baseline_score'),'baseline_output_equivalent':report.get('baseline_output_equivalent'),
                'skipped':bool(report.get('skipped'))}
    return {'state':row['state'],'report':report}


def analyze(example):
    # Replay validates captured source/header hashes, installed toolchain and identical settings.
    # Four ablations plus two control compiles, no candidate-family search in the automatic pass.
    return repair_replay.replay(example,trials=4,seconds=20,minimize=True,diagnostics=True,ablation_only=True)


QUEUE = """CREATE TABLE IF NOT EXISTS repair_analysis_queue(
 example_id INTEGER PRIMARY KEY REFERENCES repair_examples(id) ON DELETE CASCADE,
 expected_hash TEXT, created_at REAL NOT NULL, verify_coverage INTEGER NOT NULL DEFAULT 0)"""


def _covered(feedback, example):
    from .repair_coverage import verify
    evidence = example['evidence']
    attempt_id = evidence['after']['attempt_id']
    if not attempt_id or example['status'] != 'new' or evidence['via'] != 'agent':
        return False
    family = verify(feedback, example)
    if not family:
        return False
    with feedback.store.tx() as db:
        before = evidence['before']
        # Preserve a capture if someone has reviewed or voted for it while verification ran.
        deleted = db.execute(
            "DELETE FROM repair_examples WHERE id=? AND attempt_id=? AND before_attempt_id=? "
            "AND status='new' AND review_note='' "
            "AND NOT EXISTS (SELECT 1 FROM repair_example_votes WHERE example_id=?)",
            (example['id'], attempt_id, before['attempt_id'], example['id'])).rowcount
        if deleted:
            db.execute('INSERT OR REPLACE INTO repair_coverage_verdicts VALUES(?,?,?,?,?)',
                       (attempt_id, before['attempt_id'], before['source_sha256'], family, time.time()))
            db.execute('DELETE FROM repair_analysis_queue WHERE example_id=?', (example['id'],))
            db.execute('DELETE FROM repair_outcome_analysis WHERE example_id=?', (example['id'],))
    return bool(deleted)


def backlog(feedback):
    totals = {}
    for service in feedback.services():
        prepare(service)
        for row in service.store.all('SELECT state,COUNT(*) count FROM repair_outcome_analysis GROUP BY state'):
            totals[row['state']] = totals.get(row['state'],0)+row['count']
    return totals


def resume(feedback):
    """One draining worker, with durable rows rather than one future per capture."""
    if os.environ.get('DECOMP_REPAIR_ANALYSIS')=='off' or not hasattr(feedback.net,'forks') or not enabled(feedback):return
    if not _SLOT.acquire(blocking=False):return
    root = feedback.root
    lock=feedback.net.__dict__.setdefault('_repair_analysis_lock',threading.Lock())
    pending=feedback.net.__dict__.setdefault('_repair_analysis_pending',set())
    def run():
        try:
            while enabled(root) and not getattr(root.net,'source_update_pending',False):
                from .purpose_work import checkpoint
                checkpoint()
                candidates = []
                for service in root.services(open_only=True):
                    prepare(service)
                    queued = service.store.one('SELECT * FROM repair_analysis_queue ORDER BY created_at,example_id LIMIT 1')
                    if queued:candidates.append((queued,service))
                if not candidates:break
                row,feedback = min(candidates,key=lambda item:(item[0]['created_at'],item[0]['example_id']))
                case_id=row['example_id']
                with lock:pending.add(case_id)
                try:
                    example=feedback.detail('',case_id)
                    if row['expected_hash'] and example['evidence']['after']['source_sha256']!=row['expected_hash']:
                        raise ValueError('Captured source changed; analysis skipped.')
                    with feedback.store.tx() as db:
                        db.execute('UPDATE repair_outcome_analysis SET state=?,updated_at=? WHERE example_id=?',('running',time.time(),case_id))
                    if row['verify_coverage']:
                        try:
                            if _covered(feedback, example):
                                with lock:pending.discard(case_id)
                                continue
                        except Exception:
                            logging.getLogger('decompdecomp').exception('Repair rule verification #%s', case_id)
                    report=analyze(example)
                    state='skipped' if report.get('skipped') else 'done'
                except Exception as error:
                    logging.getLogger('decompdecomp').warning('Repair outcome analysis #%s: %s',case_id,error)
                    state,report='failed',{'skipped':str(error)[:300]}
                with feedback.store.tx() as db:
                    db.execute('UPDATE repair_outcome_analysis SET state=?,report=?,updated_at=? WHERE example_id=?',
                               (state,json.dumps(report),time.time(),case_id))
                    db.execute('DELETE FROM repair_analysis_queue WHERE example_id=?',(case_id,))
                with lock:pending.discard(case_id)
        finally:
            with lock:pending.clear()
            _SLOT.release()
        # Close the empty-queue/enqueue race without allocating a future per capture.
        if enabled(root) and any(service.store.one('SELECT 1 FROM repair_analysis_queue LIMIT 1') for service in root.services(open_only=True)):
            resume(root)
    try:
        purpose_work.start('Repair outcome analysis', '', run)
    except Exception as error:
        _SLOT.release()
        logging.getLogger('decompdecomp').warning('Unable to schedule repair analysis: %s',error)


def schedule(feedback,case_id,expected_hash=None,verify_coverage=False):
    if os.environ.get('DECOMP_REPAIR_ANALYSIS')=='off' or not hasattr(feedback.net,'forks'):return
    feedback = feedback.owner(case_id)
    prepare(feedback)
    with feedback.store.tx() as db:
        # Enqueue inside the capture transaction: rollback removes the queue row too.
        old=db.execute('SELECT state FROM repair_outcome_analysis WHERE example_id=?',(case_id,)).fetchone()
        if not old:
            db.execute('INSERT OR IGNORE INTO repair_analysis_queue VALUES(?,?,?,?)',
                       (case_id,expected_hash,time.time(),int(verify_coverage)))
            db.execute('INSERT OR IGNORE INTO repair_outcome_analysis VALUES(?,?,?,?)',(case_id,'pending','{}',time.time()))
    feedback.store.after_commit(lambda:resume(feedback.root))
