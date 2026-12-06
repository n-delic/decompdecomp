"""Keep durable search keys and scores; oversized misses do not need full diffs."""
import hashlib
import json
from contextlib import contextmanager

from .. import compile_timing
from . import deep_cache, trial_bookkeeping

MAX_DETAIL_BYTES = 16 * 1024
SETTLED_BATCH = 500
ACTIVE_STATUSES = ('open', 'nosource')


_ABSENT = object()


class FunctionMisses:
    """One snapshot and one flush for a function, including its parallel paths, through the deep search cache
    (app/deep_cache.py, its own file). A stored diff is read only when a trial uses it."""

    def __init__(self, store, fid, check):
        self.store = store
        self.cache = deep_cache.for_store(store)
        self.fid = fid
        self.saved = {}
        self.pending = {}
        check()
        with compile_timing.phase('history_read'):
            for signature, outcome, feedback in self.cache.misses(fid):
                self.saved[signature] = (outcome, feedback)
        compile_timing.add('history_read_rows', len(self.saved))

    def get(self, key):
        queued = self.pending.get(key)
        if queued is not None:
            outcome, _, value = queued
            return outcome, value
        item = self.saved.get(key, _ABSENT)
        if item is _ABSENT:
            return None
        outcome, value = item
        if outcome != 'miss':
            return 'compile_failed', None
        if value is None:
            value = self.cache.get(self.fid, [key]).get(key, (None, None))[1]
            self.saved[key] = (outcome, value)
        return 'miss', value

    def forget(self, key):
        self.pending.pop(key, None)
        self.saved.pop(key, None)

    def record(self, key, outcome, reason, value):
        # Parallel paths only replace individual dictionary entries. Their owner
        # waits for every path before iterating the dictionary to flush it.
        self.pending[key] = (outcome, reason, value)

    def flush(self):
        if self.pending:
            self.cache.put([(self.fid, key, *row) for key, row in self.pending.items()], mode='miss')
            self.pending.clear()
        # The function's advisory evidence (counters in the project database) is written as the turn ends, as before.
        turn = trial_bookkeeping.current_turn()
        batch = turn.batch if turn is not None else trial_bookkeeping.current()
        if batch is not None:
            batch.flush(self.store)


@contextmanager
def function_turn(log, store, fid):
    log.check_cancel()
    misses = FunctionMisses(store, fid, log.check_cancel)
    previous_misses = getattr(log, 'miss_cache', None)
    previous_turn = getattr(log, 'advisory_turn', None)
    turn = trial_bookkeeping.Turn()
    log.miss_cache, log.advisory_turn = misses, turn
    maximum = getattr(getattr(log, 'compile_pool', None), 'maximum', False)
    with trial_bookkeeping.for_turn(turn), trial_bookkeeping.scope(maximum):
        try:
            yield misses
        finally:
            log.miss_cache, log.advisory_turn = previous_misses, previous_turn
            misses.flush()
            turn.batch.flush()  # The catalog may hold stats for a sharded project.


def signature(scope, source):
    return 'deep-v1:' + hashlib.sha256((scope + source).encode()).hexdigest()


def miss_feedback(store, fid, key, primed, *, read=False):
    cache = deep_cache.for_store(store)
    pending = cache.pending(fid, key)
    if pending is not None:
        return pending[1]
    slot = (fid, key)
    if slot in primed:
        return primed[slot]
    if read:
        found = cache.get(fid, [key]).get(key)
        return found[1] if found else None


def record_miss(store, fid, key, reason, value):
    deep_cache.for_store(store).record(fid, key, 'miss', reason, value)


def local_feedback(parent, rows, parent_focus, arch, best, score, output):
    """Keep full diffs for improvements and misses with a new repair lead.

    Scored candidates still expose their live rows to the current search. On
    replay, the scoped score is enough to skip compiling a routine miss.
    """
    from . import permuter_focus, search_frontier

    value = {'score': score, 'output': output}
    if not rows:
        return value
    close = best <= score <= best * 1.25
    changed_focus = permuter_focus.classify(rows) != parent_focus
    structure = best <= score <= best * 2 and search_frontier.structure_recovery(parent, rows, arch)
    masks = best <= score <= best * 4 and search_frontier.mask_recovery(parent, rows, arch)
    if score >= best and not (close or changed_focus or structure or masks):
        return score
    if (score < best or structure or masks
            or close and (changed_focus
                          or not parent
                          or search_frontier.mismatch_positions(parent) - search_frontier.mismatch_positions(rows)
                          or search_frontier.structure(rows) < search_frontier.structure(parent))
            or changed_focus and best <= score <= best * 4 and (
                search_frontier.pipeline_recovery(parent, rows, arch)
                or search_frontier.allocation_bridge(parent, rows, arch))):
        value['rows'] = rows
    return value


def feedback(value):
    if not isinstance(value,dict):return value
    packed=json.dumps(value,separators=(',',':'))
    if len(packed.encode())<=MAX_DETAIL_BYTES:return value
    # The output hash can guide same-output repairs without keeping assembly or C.
    # Missing local diff rows are advisory: an improving candidate is always rejudged.
    return {key:value[key] for key in ('score','output') if key in value}


def prune(store,log):
    from .maintenance import checkpoint
    cursor=-9223372036854775808;changed=0
    while True:
        log.check_cancel()
        # Read only a bounded page of row IDs first. Decode one feedback at a time;
        # the page may reference very large compressed legacy payloads.
        rows=store.all("SELECT rowid AS identity,function_id,signature FROM main.reuse_trials "
                       "WHERE rowid>? ORDER BY rowid LIMIT 128",cursor)
        if not rows:break
        for row in rows:
            log.check_cancel();cursor=row['identity']
            if not row['signature'].startswith('deep-v1:'):continue
            current=store.one('SELECT feedback FROM reuse_trials WHERE function_id=? AND signature=?',row['function_id'],row['signature'])
            if not current:continue
            try:value=json.loads(current['feedback'])
            except (TypeError,ValueError):continue
            compact=feedback(value)
            if compact==value:continue
            packed=json.dumps(compact,separators=(',',':'))
            with store.tx(wait=log.check_cancel) as db:
                # Never replace newer search feedback with an old read snapshot.
                changed+=db.execute('UPDATE reuse_trials SET feedback=? WHERE function_id=? AND signature=? AND '
                                    "CASE WHEN typeof(feedback)='blob' THEN lower(hex(feedback)) ELSE payload_digest(feedback) END=?",(packed,row['function_id'],row['signature'],hashlib.sha256(current['feedback'].encode()).hexdigest())).rowcount
            checkpoint()
        log.progress({'phase':'Reducing oversized search diagnostics','done':changed})
        checkpoint()
    return changed


def prune_settled(store, log):
    """Remove per-function search caches for functions that are already matched, set aside or removed: their rows of
    the project database and their trials in the deep search cache. Also removes the deep trials an older version kept
    in the project database (`deep-v1`, `deep-profile-v1`): they are the cache's now, and only cost compiles."""
    from .maintenance import checkpoint
    tables = {r['name'] for r in store.all("SELECT name FROM sqlite_master WHERE type='table'")}
    removed = {'reuse_trials': 0, 'repair_input_effects': 0, 'old_deep_trials': 0, 'deep_cache': 0}
    if 'functions' not in tables:
        return removed
    placeholders = ','.join('?' for _ in ACTIVE_STATUSES)
    for table, phase in (('reuse_trials', 'Pruning settled search trials'),
                         ('repair_input_effects', 'Pruning settled repair input effects')):
        if table not in tables:
            continue
        while True:
            log.check_cancel()
            with store.tx(wait=log.check_cancel) as db:
                count = db.execute(
                    f'DELETE FROM {table} WHERE rowid IN ('
                    f'  SELECT t.rowid FROM main.{table} t '
                    f'  WHERE NOT EXISTS ('
                    f'    SELECT 1 FROM main.functions f '
                    f'    WHERE f.id = t.function_id AND f.status IN ({placeholders})'
                    f'  ) LIMIT ?'
                    f')', (*ACTIVE_STATUSES, SETTLED_BATCH)).rowcount
            if not count:
                break
            removed[table] += count
            log.progress({'phase': phase, 'done': removed[table]})
            checkpoint()
    if 'reuse_trials' in tables:
        # One function at a time: the key's index leads with the function, so each delete reads only its rows.
        for row in store.all('SELECT DISTINCT function_id FROM main.reuse_trials'):
            while True:
                log.check_cancel()
                with store.tx(wait=log.check_cancel) as db:
                    count = db.execute(
                        'DELETE FROM reuse_trials WHERE rowid IN (SELECT rowid FROM main.reuse_trials WHERE function_id=? AND ('
                        + OLD_DEEP_SIGNATURES + ') LIMIT ?)', (row['function_id'], SETTLED_BATCH)).rowcount
                if not count:
                    break
                removed['old_deep_trials'] += count
                log.progress({'phase': 'Removing deep trials an older version kept in the project database',
                              'done': removed['old_deep_trials']})
                checkpoint()
    active = [r['id'] for r in store.all(f'SELECT id FROM main.functions WHERE status IN ({placeholders})',
                                         *ACTIVE_STATUSES)]
    log.progress({'phase': 'Pruning the deep search cache'})
    removed['deep_cache'] = deep_cache.for_store(store).prune(active)['trials']
    return removed


OLD_DEEP_SIGNATURES = ("(signature >= 'deep-v1:' AND signature < 'deep-v1;') OR "
                       "(signature >= 'deep-profile-v1:' AND signature < 'deep-profile-v1;')")
