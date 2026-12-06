"""Keep automatic workers from passing an unchanged failed candidate around indefinitely."""
import hashlib
import json
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from functools import lru_cache, wraps
from pathlib import Path

VERSION = 'local-repairs-v21'
RELEASES = 3
PREFIX = 'agent-stall:'
_rule_snapshot = ContextVar('repair_rule_snapshot', default=None)
# Background threads have no session or snapshot, so each claim re-listed and re-stamped ~120 files (a live Deep
# Permuter run spent 39 of its 340 CPU seconds here). The stamp is advisory, so a few seconds old is fresh enough.
_RECENT_SECONDS = 5.0
_recent_lock = threading.Lock()
_recent = None  # (computed at, identity, rules)


@contextmanager
def rule_snapshot():
    """One foreground operation's advisory implementation stamp, never its game inputs or verdicts."""
    active = _rule_snapshot.get()
    if active is not None and active['owner'] == threading.get_ident():
        yield
        return
    token = _rule_snapshot.set({'owner': threading.get_ident()})
    try:yield
    finally:_rule_snapshot.reset(token)


def snapshot_rules(function):
    @wraps(function)
    def run(*args, **kwargs):
        with rule_snapshot():return function(*args, **kwargs)
    return run


def common_state(net, proj):
    # Kept as a cheap shared stamp; function-specific build dependencies are hashed below.
    return [VERSION,repair_rules()]


def repair_rules():
    """Fingerprint repair implementations once per search session, freshly between runs.

    Python does not reload these implementations during a search. This is advisory
    search-version evidence, never a compiler/header/target or match-verdict cache.
    """
    from .compile_sessions import current
    session = current()
    if session is None:
        active = _rule_snapshot.get()
        if active is None or active['owner'] != threading.get_ident():return _recent_rules()
        identity = (repair_rules, _repair_rules)
        snapshot = active.get('snapshot')
        if snapshot is None or snapshot[0] != identity:
            snapshot = active['snapshot'] = (identity, tuple(_repair_rules()))
        return list(snapshot[1])
    identity = (repair_rules, _repair_rules)
    snapshot = getattr(session, 'repair_implementations', None)
    if snapshot is None or snapshot[0] != identity:
        snapshot = session.repair_implementations = (identity, tuple(_repair_rules()))
    return list(snapshot[1])


def _recent_rules():
    """The implementation stamp for a caller with no session, reused for a few seconds (edits show within them)."""
    global _recent
    identity, now = (repair_rules, _repair_rules), time.monotonic()
    with _recent_lock:
        held = _recent
    if held is not None and held[1] == identity and 0 <= now - held[0] < _RECENT_SECONDS:
        return list(held[2])
    rules = _repair_rules()
    with _recent_lock:
        _recent = (now, identity, tuple(rules))
    return rules


def _repair_rules():
    app = Path(__file__).parent / 'app'
    # Shared generators and raw hardware readers outside *repairs.py also invalidate old searches.
    paths = sorted(set(app.glob('*repairs.py')) | {app / 'trial_evidence.py', app / 'proposal_progress.py', app / 'repair_source_view.py', app / 'return_contract_evidence.py', app / 'repair_localisation.py', app / 'imported_output.py', app / 'deep_repair_feedback.py', app / 'repair_sequence_lane.py', app / 'branch_call_support.py', app / 'pointer_index_scope.py', app / 'first_difference.py', app / 'match_reconciliation.py', app / 'minimized_recipes.py', app / 'rtl_value_trace.py', app / 'verified_unit_context.py', app / 'repair_promotion.py', app / 'prototype_reuse.py', app / 'equal_value_flow.py', app / 'allocator_call_guards.py', app / 'initializer_clusters.py', app / 'local_experiments.py', app / 'loop_liveness.py', app / 'local_flow.py', app / 'repair_selection.py', app / 'operand_focus.py', app / 'repair_effects.py', app / 'repair_diversity.py', app / 'scan_donor_ranking.py', app / 'inert_pair_search.py', app / 'lifetime_diagnostics.py', app / 'compiler_diagnostics.py', app / 'stack_layout.py', app / 'permuter_focus.py', app / 'search_frontier.py', app / 'allocation_evidence.py', app / 'repair_sequences.py', app / 'repair_sequence_metrics.py', app / 'expression_recipes.py', app / 'repair_tokens.py', app / 'matching_preflight.py', app / 'allocation_search.py', app / 'repair_ranking.py', app / 'repair_preflight.py', app / 'later_local_operations.py', app / 'later_local_phases.py', app / 'lifetime_donor_ranking.py', app / 'residual_followups.py', app / 'constant_initializer_staging.py', app / 'integer_abi.py', app / 'integer_repair_support.py', app / 'scalar_storage_reuse.py', app / 'loop_storage_shapes.py', app / 'loop_repair_lane.py', app / 'repair_asm.py'})
    paths += [app/'deep_switch_loop.py',app/'repair_cleanup.py',app/'targeted_switch_labels.py',Path(__file__).parent/'inline_helpers.py',Path(__file__).parent/'object_emission.py',app/'record_lifetime_recovery.py',app/'record_store_bundles.py',app/'parameter_carriers.py',app/'narrow_load_subtraction.py',
              Path(__file__).parent/'permuter_gen.py',Path(__file__).parent/'permuter_dependencies.py',
              Path(__file__).parent/'permuter_capture.py']
    paths += [app/'branch_tail_distribution.py',app/'branch_frame_recovery.py',app/'dispatch_specialization.py',app/'layout_frontiers.py',app/'targeted_debug_layout.py',app/'compiler_phase_routing.py',app/'indexed_record_support.py',Path(__file__).parent/'arch/mips_stack.py']
    paths += [Path(__file__).parent/'arch/mips_local_storage.py',Path(__file__).parent/'arch/mips_hazards.py',Path(__file__).parent/'arch/mips_source_recovery.py',Path(__file__).parent/'arch/mips_materializations.py',Path(__file__).parent/'arch/mips_regions.py',Path(__file__).parent/'arch/mips_search.py',Path(__file__).parent/'arch/mips_live_return_address.py',Path(__file__).parent/'arch/mips_addresses.py']
    # The pure repair families moved to the decomprepair library: a name no longer under app/ or arch/ is read
    # there, and the library's own families count like app/'s (same names, so fingerprints keep their keys).
    import decomprepair
    library = Path(decomprepair.__file__).parent
    # a name in the library is read there (the app's file of that name, if any, is only an alias of it)
    paths = [library / p.name if (library / p.name).exists() else p for p in paths]
    paths = sorted(set(paths) | set(library.glob('*repairs.py')), key=lambda p: p.name)
    return [(p.name,file_digest(p)) for p in paths]


def file_digest(path):
    try:
        stamp = path.stat()
        return _code_digest(path, stamp.st_mtime_ns, stamp.st_ctime_ns, stamp.st_size, stamp.st_ino)
    except OSError:
        return 'unavailable'


@lru_cache(maxsize=512)
def _code_digest(path, mtime, ctime, size, inode):
    # Only implementation files use this cache; game/header byte verification is unchanged.
    return hashlib.sha256(path.read_bytes()).hexdigest()


def signature(net, proj, fn, common=None, shared=None):
    from . import candidate_scope
    stamp = common if common is not None else common_state(net,proj)
    return hashlib.sha256(repr((stamp,candidate_scope.key(net,proj,fn,shared),json.loads(proj['config']).get('instructions'),fn['best_source'],fn['seed'])).encode()).hexdigest()


def released(net, fn, *, exhausted=False, agent=None):
    store = net.project_store(fn['project_id'])
    proj = store.one('SELECT * FROM projects WHERE id=?',fn['project_id'])
    current = store.one('SELECT * FROM functions WHERE id=?',fn['id'])
    # Repeated no-build releases also exhaust raw, source-free candidates.
    # Their target/context scope still invalidates on a new seed or saved C.
    if current['status'] != 'open':
        return
    stamp = signature(net,proj,current)
    from .pause_scope import identity
    key = PREFIX+str(fn['id'])+identity(net,proj,agent)[0]
    with store.tx() as db:
        row = db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        old = json.loads(row['value']) if row else {}
        history = old.get('history', {})
        if old.get('stamp'):
            history[old['stamp']] = old.get('count', 0)
        count = RELEASES if exhausted else history.get(stamp, 0)+1
        history[stamp] = count
        history = dict(list(history.items())[-32:])
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps({'stamp':stamp,'count':count,'history':history})))


def blocked(net, proj, agent=None):
    store = net.project_store(proj['id'])
    from . import candidate_quality, candidate_scope
    from .pause_scope import identity
    suffix=identity(net,proj,agent)[0]
    # Read small pause records first. Repeated workers of the same recorded model
    # need not reload every source/header or fingerprint every function again.
    records=store.all("SELECT f.id,s.value AS stall FROM functions f JOIN settings s ON s.key=? || f.id || ? "
                          "WHERE f.project_id=? AND f.status='open' ORDER BY f.id",PREFIX,suffix,proj['id'])
    possible=[]
    for record in records:
        old=json.loads(record['stall'])
        if max([old.get('count',0),*old.get('history',{}).values()])>=RELEASES:
            possible.append((record['id'],record['stall']))
    result=candidate_quality.blocked(net,proj)
    if not possible:
        return result
    common=common_state(net,proj)
    def calculate():
        rows=store.all("SELECT * FROM functions WHERE project_id=? AND status='open' "
                           'AND id IN (SELECT value FROM json_each(?)) ORDER BY id',
                           proj['id'],json.dumps([ident for ident,_ in possible]))
        saved={ident:json.loads(value) for ident,value in possible}
        shared=candidate_scope.batch_context(net,proj)
        out=[]
        for fn in rows:
            old=saved[fn['id']]
            stamp=signature(net,proj,fn,common,shared=shared)
            count=old.get('count',0) if old.get('stamp')==stamp else old.get('history',{}).get(stamp,0)
            if count>=RELEASES:
                out.append(fn['id'])
        return tuple(out)
    # Imported build files may change outside SQLite; always inspect those again.
    # ROM scheduling inputs are tracked by revision, while settings are keyed by
    # their actual records. No TTL can hide a new header/source, retry or model.
    if hasattr(store,'read_cache') and not net.fork_slug(proj['slug']):
        version=(store.read_version('inputs',proj['id']),proj['config'],tuple(possible),repr(common),getattr(net._context,'__func__',net._context))
        paused=store.read_cache.get(('model-paused-functions',proj['id'],suffix),version,calculate)
    else:
        paused=calculate()
    return list(dict.fromkeys([*result,*paused]))


def resume(net, fn, agent=None, *, single_turn=False, _stamp=None):
    """Explicit review resets one input; retry grants only one further unchanged release."""
    store = net.project_store(fn['project_id'])
    from .pause_scope import identity
    proj = store.one('SELECT * FROM projects WHERE id=?',fn['project_id'])
    # Retry already checked this stamp under the same Store lock; do not hash it twice.
    stamp = _stamp if _stamp is not None else signature(net,proj,fn)
    prefix=PREFIX+str(fn['id'])
    keys=([prefix+identity(net,proj,agent)[0]] if agent is not None else
          [r['key'] for r in store.all('SELECT key FROM settings WHERE key=? OR key LIKE ?',prefix,prefix+':%')] or [prefix])
    with store.tx() as db:
        for key in keys:
            row = db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
            old = json.loads(row['value']) if row else {}
            history = old.get('history',{})
            if old.get('stamp'):history[old['stamp']] = old.get('count',0)
            count=RELEASES-1 if single_turn else 0
            history[stamp] = count
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',
                       (key,json.dumps({'stamp':stamp,'count':count,'history':dict(list(history.items())[-32:]),'retry_grant':single_turn})))


def grants(net, proj, agent):
    """Explicit grants alone bypass this worker's recent-release cooldown for the same inputs."""
    store = net.project_store(proj['id'])
    from .pause_scope import identity
    suffix=identity(net,proj,agent)[0]
    rows=store.all("SELECT f.*,s.value AS stall FROM functions f JOIN settings s ON s.key=? || f.id || ? WHERE f.project_id=? AND f.status='open'",PREFIX,suffix,proj['id'])
    common=common_state(net,proj) if rows else None
    return [f['id'] for f in rows if (r:=json.loads(f['stall'])).get('retry_grant')
            and r.get('stamp')==signature(net,proj,f,common)]


def consume(net, proj, fn, agent, db):
    """Consume a fresh turn in the claim transaction, even if its worker subsequently crashes."""
    from .pause_scope import identity
    key=PREFIX+str(fn['id'])+identity(net,proj,agent)[0]
    row=db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
    if not row:return
    record=json.loads(row['value'])
    if not record.get('retry_grant') or record.get('stamp')!=signature(net,proj,fn):return
    record.update(count=RELEASES,retry_grant=False)
    record.setdefault('history',{})[record['stamp']]=RELEASES
    db.execute('UPDATE settings SET value=? WHERE key=?',(json.dumps(record),key))
