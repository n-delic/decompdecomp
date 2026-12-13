"""Resettable card counters retain attribution, transcripts and lifetime billing records."""
import time

from ..history_changes import append_only
from ..metadata_rows import rows as metadata_rows


def results(net, slug, sessions):
    pid = net.project_row(slug)['id']
    boundaries = [(s.agent_name, int(s.options.get('_metrics', {}).get('attempt', 0))) for s in sessions]
    if not boundaries:
        return {}
    # Cache only measurement metadata. Appends consume the tail; corrections/deletions
    # rebuild it, using the same project revision contract as contributor summaries.
    import threading
    caches = net.__dict__.setdefault('_card_history', {})
    lock, cache = caches.setdefault(pid, (threading.RLock(), {}))
    transactional = getattr(net.project_store(pid)._local, 'in_tx', False)
    with lock:
        revision = net.project_store(pid).one('SELECT revision,rewritten FROM history_revisions WHERE project_id=?', pid)
        revision = tuple(revision) if revision else (0, 0)
        key = tuple(boundaries)
        old = None if transactional else cache.get('state')
        incremental = old is not None and old['key'] == key and append_only(net.project_store(pid), pid, old['revision'], revision, old['last'])
        if not incremental:
            old = {'key': key, 'revision': None, 'last': 0, 'best': {}, 'agents': {}}
        if old['revision'] != revision:
            limits = dict(boundaries)
            # Keep ordering and the full historical score baseline, but avoid one
            # SQLite/Python handoff per attempt under background CPU contention.
            rows = metadata_rows(net.project_store(pid),
                ('id','function_id','agent_id','score','compiled','created_at','n_insns'),
                'SELECT t.id,t.function_id,t.agent_id,t.score,t.compiled, '
                "CASE WHEN t.created_at IS NOT NULL THEN printf('%!.17g',t.created_at) END AS created_at,f.n_insns "
                'FROM main.functions f JOIN main.attempts t ON t.function_id=f.id '
                'WHERE f.project_id=? AND t.id>? ORDER BY t.function_id,t.id', pid, old['last'])
            from .project_labels import names
            labels = names(net, (r['agent_id'] for r in rows))
            rows = [dict(row) | {'agent':labels.get(row['agent_id'])} for row in rows]
            for r in rows:
                fid, score, name = r['function_id'], r['score'], r['agent']
                previous = old['best'].get(fid, r['n_insns'] * 100 if r['n_insns'] is not None else None)
                if name in limits and r['id'] > limits[name]:
                    counts = old['agents'].setdefault(name, {'compiles': 0, 'worked': set(),
                                                           'improved': set(), 'zero': set(), 'last_improvement': None})
                    counts['compiles'] += 1
                    counts['worked'].add(fid)
                    if r['compiled'] and score is not None:
                        if score == 0:
                            counts['zero'].add((fid, r['agent_id']))
                        if score >= 0 and previous is not None and score < previous:
                            counts['improved'].add(fid)
                            # JSON's default float rendering can round subsecond timestamps.
                            at = float(r['created_at']) if r['created_at'] is not None else None
                            if at is not None:
                                counts['last_improvement'] = max(counts['last_improvement'] or at, at)
                if r['compiled'] and score is not None:
                    old['best'][fid] = min(previous, score) if fid in old['best'] else score
                old['last'] = max(old['last'], r['id'])
            old['revision'] = revision
        if not transactional:
            cache['state'] = old
        # Match ownership can change without adding an attempt, so read it fresh.
        matched = {(r['id'], r['matched_agent_id']) for r in metadata_rows(
            net.project_store(pid), ('id','matched_agent_id'),
            "SELECT id,matched_agent_id FROM main.functions WHERE project_id=? AND status='matched'", pid)}
        board = {name: {'agent': name, 'compiles': c['compiles'], 'worked': len(c['worked']),
                        'improved': len(c['improved']), 'matched': len(c['zero'] & matched),
                        'last_improvement': c['last_improvement']} for name, c in old['agents'].items()}
    import json
    workers = {r['name']:r['id'] for r in net.store.all(
        'SELECT id,name FROM agents WHERE name IN (SELECT value FROM json_each(?))',
        json.dumps([s.agent_name for s in sessions]))}
    placeholders = ','.join('(?,?)' for _ in sessions)
    # A polishing helper improves no scores, so its card times its latest polish instead; a filing helper's
    # (app/filing_agents.py) counts the functions it filed in a folder the same way.
    counts = {r['agent_id']:(r['n'], r['last']) for r in net.project_store(pid).all(
        f'WITH boundary(agent_id,after_id) AS (VALUES {placeholders}) '
        'SELECT e.agent_id,COUNT(DISTINCT e.detail) n,MAX(e.created_at) last FROM events e JOIN boundary b ON b.agent_id=e.agent_id '
        "WHERE e.project_id=? AND e.kind IN ('readable','global_polished','source_folder') AND e.id>b.after_id GROUP BY e.agent_id",
        *(v for s in sessions for v in (workers.get(s.agent_name, -1), int(s.options.get('_metrics', {}).get('event', 0)))), pid)}
    polished = {name:counts[aid] for name, aid in workers.items() if aid in counts}
    pt_rows = net.project_store(pid).all(
        f'WITH boundary(agent_id,after_id) AS (VALUES {placeholders}) '
        'SELECT e.agent_id, e.kind, e.detail, e.created_at FROM events e JOIN boundary b ON b.agent_id=e.agent_id '
        "WHERE e.project_id=? AND e.kind IN ('playthrough_milestone','playthrough_run') AND e.id>b.after_id",
        *(v for s in sessions for v in (workers.get(s.agent_name, -1), int(s.options.get('_metrics', {}).get('event', 0)))), pid)
    pt_stats: dict[int, dict] = {}
    for r in pt_rows:
        st = pt_stats.setdefault(r['agent_id'], {'milestones': set(), 'runs': 0, 'furthest_vi': 0, 'last_milestone': None})
        detail = str(r['detail'] or '')
        if r['kind'] == 'playthrough_milestone':
            vi_part, _, mname = detail.partition(':')
            st['milestones'].add(mname or detail)
            if vi_part.isdigit():
                st['furthest_vi'] = max(st['furthest_vi'], int(vi_part))
            if r['created_at'] is not None:
                st['last_milestone'] = max(st['last_milestone'] or r['created_at'], r['created_at'])
        else:
            st['runs'] += 1
            if detail.isdigit():
                st['furthest_vi'] = max(st['furthest_vi'], int(detail))
    pt_by_name = {
        name: {
            'milestones': len(pt_stats[aid]['milestones']),
            'runs': pt_stats[aid]['runs'],
            'furthest_vi': pt_stats[aid]['furthest_vi'],
            'last_milestone': pt_stats[aid]['last_milestone'],
        }
        for name, aid in workers.items() if aid in pt_stats
    }
    for s in sessions:
        row = board.setdefault(s.agent_name, {'matched': 0, 'improved': 0, 'worked': 0, 'compiles': 0, 'last_improvement': None})
        row['polished'], row['last_polish'] = polished.get(s.agent_name, (0, None))
        pt = pt_by_name.get(s.agent_name)
        row['milestones'] = pt['milestones'] if pt else 0
        row['runs'] = pt['runs'] if pt else 0
        row['furthest_vi'] = pt['furthest_vi'] if pt else 0
        row['last_milestone'] = pt['last_milestone'] if pt else None
    return board


def lifetime_cost(manager, s, history_version=None, records=None):
    """Read one helper's billing evidence without computing project/card metrics."""
    from .. import agents
    from . import session_history
    from .agents import TOKEN_KINDS
    if records is None:
        history_version, records = session_history.records(manager.net, s.id, s.agent_name, project=s.slug)
    def history_costs(records=records, kind=s.kind):
        estimates = [agents.get(kind).estimate_cost(r["model"], {
            k: r[k + "_tokens"] for k in TOKEN_KINDS} | {"tokens": r["tokens"]}) for r in records if r["tokens"]]
        return estimates, sum(r['tokens'] for r in records), {r['id'] for r in records}
    saved_costs, recorded_tokens, session_ids = manager.net.project_store(s.slug).read_cache.get(
        ('helper-history-cost',s.id,s.agent_name,s.kind),history_version,history_costs)
    estimates = list(saved_costs)  # Active usage is live, never appended to the cached completed totals.
    if s.record and s.session_id not in session_ids and s.usage["tokens"]:
        active = manager.net.project_store(s.slug).one("SELECT model FROM helper_sessions WHERE id=?", s.session_id)
        model = active["model"] if active else s.model
        estimates.append(agents.get(s.kind).estimate_cost(model, s.usage))
    if s.record and s.session_id not in session_ids:
        recorded_tokens += s.usage["tokens"]
    cost = (sum(estimates) if estimates and all(x is not None for x in estimates)
                             and recorded_tokens == s.tokens else None)
    return cost


def reset(manager, sid):
    with manager._lock:
        s = manager.sessions.get(sid)
        if s is None:
            raise ValueError('This agent no longer exists. Refresh the agents list.')
        estimate = lifetime_cost(manager, s)
        missing = object()
        previous = s.options.get('_metrics', missing)
        s.options['_metrics'] = {
            'estimated_cost': estimate,
            'at': time.time(),
            'attempt': manager.net.project_store(s.slug).one('SELECT COALESCE(MAX(id),0) AS n FROM main.attempts')['n'],
            'event': manager.net.project_store(s.slug).one('SELECT COALESCE(MAX(id),0) AS n FROM events')['n'],
            'tokens': s.tokens, 'usd': s.usd, 'runs': s.runs, 'restarts': s.restarts,
        }
        # _save already persists options alongside helper state in one transaction.
        try:manager._save(s)
        except BaseException:
            if previous is missing:s.options.pop('_metrics', None)
            else:s.options['_metrics'] = previous
            raise
        manager._metrics_cache = {}
        return {'metrics_since':s.options['_metrics']['at'], 'metrics_after':s.options['_metrics']['attempt']}
