"""Keep automatic workers from passing an unchanged failed candidate around indefinitely."""
import hashlib
import json
import os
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


# Shared generators and raw hardware readers outside *repairs.py also invalidate old searches.
_APP_RULE_FILES = (
    'trial_evidence.py', 'proposal_progress.py', 'repair_source_view.py', 'return_contract_evidence.py',
    'repair_localisation.py', 'imported_output.py', 'deep_repair_feedback.py', 'repair_sequence_lane.py',
    'branch_call_support.py', 'pointer_index_scope.py', 'first_difference.py', 'match_reconciliation.py',
    'minimized_recipes.py', 'rtl_value_trace.py', 'verified_unit_context.py', 'repair_promotion.py',
    'prototype_reuse.py', 'equal_value_flow.py', 'allocator_call_guards.py', 'initializer_clusters.py',
    'local_experiments.py', 'loop_liveness.py', 'local_flow.py', 'repair_selection.py', 'operand_focus.py',
    'repair_effects.py', 'repair_diversity.py', 'scan_donor_ranking.py', 'inert_pair_search.py',
    'lifetime_diagnostics.py', 'compiler_diagnostics.py', 'stack_layout.py', 'permuter_focus.py',
    'search_frontier.py', 'allocation_evidence.py', 'repair_sequences.py', 'repair_sequence_metrics.py',
    'expression_recipes.py', 'repair_tokens.py', 'matching_preflight.py', 'allocation_search.py', 'debug_pairs.py',
    'repair_ranking.py', 'repair_preflight.py', 'later_local_operations.py', 'later_local_phases.py',
    'lifetime_donor_ranking.py', 'residual_followups.py', 'constant_initializer_staging.py', 'integer_abi.py',
    'integer_repair_support.py', 'scalar_storage_reuse.py', 'loop_storage_shapes.py', 'loop_repair_lane.py',
    'repair_asm.py', 'deep_switch_loop.py', 'repair_cleanup.py', 'targeted_switch_labels.py',
    'record_lifetime_recovery.py', 'record_store_bundles.py', 'parameter_carriers.py', 'narrow_load_subtraction.py',
    'branch_tail_distribution.py', 'branch_frame_recovery.py', 'dispatch_specialization.py', 'layout_frontiers.py',
    'targeted_debug_layout.py', 'compiler_phase_routing.py', 'indexed_record_support.py',
)
_ROOT_RULE_FILES = (
    'inline_helpers.py', 'object_emission.py', 'permuter_gen.py', 'permuter_dependencies.py', 'permuter_capture.py',
)
_ARCH_RULE_FILES = (
    'mips_stack.py', 'mips_local_storage.py', 'mips_hazards.py', 'mips_source_recovery.py',
    'mips_materializations.py', 'mips_regions.py', 'mips_search.py', 'mips_live_return_address.py', 'mips_addresses.py',
)
_rules_cache_lock = threading.Lock()
# (root_dir, library_dir) -> (dir_stamps, resolved_paths, file_stamps, result)
_rules_cache: dict[tuple[str, str], tuple] = {}


def _dir_stamp(path: str):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_ctime_ns, st.st_ino)
    except OSError:
        return None


def _file_stamp(path: str):
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_ctime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def _scan_dir(path: str) -> tuple[set[str], list[str]]:
    names: set[str] = set()
    repairs: list[str] = []
    try:
        with os.scandir(path) as entries:
            for entry in entries:
                name = entry.name
                if entry.is_symlink() and not os.path.exists(entry.path):
                    continue
                names.add(name)
                if name.endswith('repairs.py'):
                    repairs.append(name)
    except OSError:
        pass
    return names, repairs


def _resolve_rule_paths(root_dir: str, app_dir: str, arch_dir: str, library_dir: str) -> tuple[tuple[str, str], ...]:
    _, app_repairs = _scan_dir(app_dir)
    library_names, library_repairs = _scan_dir(library_dir)
    # The pure repair families moved to the decomprepair library: a name no longer under app/ or arch/ is read
    # there, and the library's own families count like app/'s (same names, so fingerprints keep their keys).
    candidates: list[tuple[str, str]] = []
    seen_app: set[str] = set()
    for name in (*app_repairs, *_APP_RULE_FILES):
        if name not in seen_app:
            seen_app.add(name)
            candidates.append((name, os.path.join(app_dir, name)))
    for name in _ROOT_RULE_FILES:
        candidates.append((name, os.path.join(root_dir, name)))
    for name in _ARCH_RULE_FILES:
        candidates.append((name, os.path.join(arch_dir, name)))
    # a name in the library is read there (the app's file of that name, if any, is only an alias of it)
    resolved: set[tuple[str, str]] = {
        (name, os.path.join(library_dir, name)) if name in library_names else (name, path)
        for name, path in candidates
    }
    for name in library_repairs:
        resolved.add((name, os.path.join(library_dir, name)))
    return tuple(sorted(resolved, key=lambda item: (item[0], item[1])))


def _scan_repair_rules(root: Path, library: Path):
    root_dir = str(root)
    app_dir = os.path.join(root_dir, 'app')
    arch_dir = os.path.join(root_dir, 'arch')
    library_dir = str(library)
    cache_key = (root_dir, library_dir)
    dir_stamps = (_dir_stamp(app_dir), _dir_stamp(library_dir))
    with _rules_cache_lock:
        cached = _rules_cache.get(cache_key)
    if cached is not None and cached[0] == dir_stamps:
        resolved = cached[1]
    else:
        resolved = _resolve_rule_paths(root_dir, app_dir, arch_dir, library_dir)
    file_stamps = tuple(_file_stamp(path) for _, path in resolved)
    if cached is not None and cached[0] == dir_stamps and cached[2] == file_stamps:
        return list(cached[3])
    result = tuple(
        (name, 'unavailable' if stamp is None else _code_digest(Path(path), *stamp))
        for (name, path), stamp in zip(resolved, file_stamps, strict=True)
    )
    with _rules_cache_lock:
        if len(_rules_cache) >= 16 and cache_key not in _rules_cache:
            _rules_cache.clear()
        _rules_cache[cache_key] = (dir_stamps, resolved, file_stamps, result)
    return list(result)


def _repair_rules():
    import decomprepair
    return _scan_repair_rules(Path(__file__).parent, Path(decomprepair.__file__).parent)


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
    # The records first, the functions' rows only for a grant: every claim asked this, and reading each paused
    # function's whole row (code, sources) was one of a busy app's largest costs.
    records=store.all("SELECT f.id,s.value AS stall FROM functions f JOIN settings s ON s.key=? || f.id || ? "
                      "WHERE f.project_id=? AND f.status='open'",PREFIX,suffix,proj['id'])
    granted={r['id']:record for r in records if (record:=json.loads(r['stall'])).get('retry_grant')}
    if not granted:
        return []
    rows=store.all("SELECT * FROM functions WHERE project_id=? AND status='open' AND id IN (SELECT value FROM json_each(?))",
                   proj['id'],json.dumps(sorted(granted)))
    common=common_state(net,proj)
    return [f['id'] for f in rows if granted[f['id']].get('stamp')==signature(net,proj,f,common)]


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
