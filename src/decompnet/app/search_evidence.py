"""Bounded build-scoped search notes for agents: useful differences without full assembly replay."""
import hashlib
import json
import threading

from . import (
    agent_tokens,
    allocation_evidence,
    experiment_evidence,
    frame_plateau,
    permuter_focus,
    region_repairs,
    repair_ranking,
    trial_bookkeeping,
)

LIMIT = 64
_POOL_LOCK = threading.Lock()
HISTORY = 24  # source variants kept per function in the saved output history
# This process's copy of each function's saved history, newest last, while a search batches its writes (see
# _remember_fingerprint): (store, function id) -> {'scope', 'history'}.
_HISTORY = {}
_HISTORY_LOCK = threading.Lock()


def remember(net, agent, proj, fn, source, score, *, output=None):
    if score is None:
        return
    cache = net.__dict__.setdefault('_search_evidence',{})
    current = net.project_store(fn['project_id']).one('SELECT * FROM functions WHERE id=?',fn['id']) or fn
    key = (fn['id'],experiment_evidence.build_scope(net,proj,current))
    rows = permuter_focus.normalized(repair_ranking.evidence(net,fn['id'],agent.id))
    from ..repair_feedback import current_trial
    parent_hash = (current_trial() or {}).get('base_source_sha256')
    digest = hashlib.sha256(source.encode()).hexdigest()
    gap = frame_plateau.gap(rows, proj['arch'])
    entry = {'score': score, 'rows': rows, 'gap': gap,
             'frame_source': source if gap and len(source) <= 65536 else None,
             'kind': permuter_focus.classify(rows), 'allocation': allocation_evidence.diagnose(rows, proj['arch']),
             'output': output, 'family': (current_trial() or {}).get('family', 'manual')}
    if output and score > 0:
        _remember_fingerprint(net, current, key[1], digest, entry)
    with _POOL_LOCK:
        pool = cache.setdefault(key,{})
        parent = pool.get(parent_hash)
        entry['regional_progress'] = region_repairs.progress(parent['rows'], rows, proj['arch']) if parent else ''
        pool[digest] = entry
        while len(pool)>8:
            frames=[key for key,value in pool.items() if value['gap']]
            protected=min(frames,key=lambda key:(pool[key]['gap'],pool[key]['score'])) if frames else None
            best_hash=hashlib.sha256((current['best_source'] or '').encode()).hexdigest()
            oldest=next(key for key in pool if key not in {protected,best_hash})
            del pool[oldest]
        while len(cache)>LIMIT:
            del cache[next(iter(cache))]


def _remember_fingerprint(net, fn, scope, source_digest, entry):
    store = net.project_store(fn['project_id'])
    key = 'agent-output-history:' + str(fn['id'])
    record = [source_digest, entry['output'], entry['family']]
    if trial_bookkeeping.current() is not None:
        # A search remembers every candidate that missed. Reading the saved list, rewriting it and committing took
        # the project's single writer (and its cross-process gate) once per candidate: 11% of a lane's CPU on a
        # running 18-lane pass, and the 0.5 s writer waits in its log. The list is kept here and only its newest
        # state is queued, one row per function per batch.
        with _HISTORY_LOCK:
            held = _HISTORY.get((id(store), fn['id']))
            if held is None or held['scope'] != scope:
                row = store.one('SELECT value FROM settings WHERE key=?', key)
                saved = json.loads(row['value']) if row else {}
                held = _HISTORY[id(store), fn['id']] = {
                    'scope': scope, 'history': saved.get('history', []) if saved.get('scope') == scope else []}
                while len(_HISTORY) > 256:
                    del _HISTORY[next(iter(_HISTORY))]
            held['history'] = ([item for item in held['history'] if item[0] != source_digest] + [record])[-HISTORY:]
            value = json.dumps({'scope': scope, 'history': held['history']})
        trial_bookkeeping.count(store, 'INSERT OR REPLACE INTO settings VALUES(?,?)', (key, value), 1,
                                lambda old, new: new)
        return
    with store.tx() as db:
        row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
        saved = json.loads(row['value']) if row else {}
        history = saved.get('history', []) if saved.get('scope') == scope else []
        history = [item for item in history if item[0] != source_digest] + [record]
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',
                   (key, json.dumps({'scope': scope, 'history': history[-HISTORY:]})))


def forget_history(store, function_id):
    """Drop the output history this process holds for a function, so the next write reads the saved one again. Another writer (the
    Rust deep-permute process) keeps that row too, and a held copy written back whole would erase what it added."""
    with _HISTORY_LOCK:
        _HISTORY.pop((id(store), function_id), None)


def _saved_history(net, fn):
    row = net.project_store(fn['project_id']).one('SELECT value FROM settings WHERE key=?',
                                                   'agent-output-history:' + str(fn['id']))
    return json.loads(row['value']) if row else {}


def judged_sources(net, proj, fn):
    """Recent source digests with comparable judge results, including manual submissions."""
    scope = experiment_evidence.build_scope(net, proj, fn)
    saved = _saved_history(net, fn)
    result = {digest for digest, _, _ in saved['history']} if saved.get('scope') == scope else set()
    with _POOL_LOCK:
        result.update(getattr(net, '_search_evidence', {}).get((fn['id'], scope), {}))
    return result


def repeated_hint(net, proj, fn, source):
    saved = _saved_history(net, fn)
    if not saved or saved['scope'] != experiment_evidence.build_scope(net, proj, fn):
        return ''
    history = saved['history']
    digest = hashlib.sha256(source.encode()).hexdigest()
    current = next((output for key, output, _ in history if key == digest), None)
    siblings = [family for key, output, family in history if output == current and key != digest]
    if not siblings:
        return ''
    families = ', '.join(dict.fromkeys(siblings))[:150]
    return (f'{len(siblings)} other source variants produced the same measured function output on these inputs '
            f'({families}). Change the hypothesis before repeating those edits.')


def brief(net, proj, fn, source=None):
    """Only current-input evidence is shown. Retained alternatives are hints, not saved winners."""
    source = (fn['best_source'] or '') if source is None else source
    key = (fn['id'],experiment_evidence.build_scope(net,proj,fn))
    with _POOL_LOCK:
        pool = getattr(net,'_search_evidence',{}).get(key,{}).copy()
    current = pool.get(hashlib.sha256(source.encode()).hexdigest())
    from . import deep_handoff
    lines = [handoff] if (handoff := deep_handoff.brief(net, proj, fn, source)) else []
    repeat = repeated_hint(net, proj, fn, source) if source else ''
    if repeat:
        lines.append(repeat)
    scratch_hint = ''
    # Scores alone cannot identify repeated machine code. Use only measured output fingerprints.
    groups = {}
    for source_hash, trial in list(pool.items()):
        if trial.get('output'):
            groups.setdefault(trial['output'], []).append((source_hash, trial))
    repeated = [trials for trials in groups.values() if len(trials) > 1]
    if repeated and not repeat:
        trials = max(repeated, key=len)
        families = list(dict.fromkeys(t['family'] for _, t in trials))[:3]
        lines.append(f"Repeated compiler output: {len(trials)} source variants ({', '.join(families)}) "
                     "produced the same measured function fingerprint. Try a different repair shape; "
                     "this does not prove those families exhausted or validate linked data.")
    if current and source and permuter_focus.scheduling_only(current['rows']):
        from decomprepair.call_preparation_repairs import explanation
        header = (net._context(proj['id'],fn['unit']) or {'header':''})['header']
        if clue := explanation(source,fn['name'],header,proj['arch']):lines.append(clue)
    if current and permuter_focus.scheduling_only(current['rows']):
        lines.append('Only instruction order differs. Revisit earlier one-pass scopes and try bounded '
                     'argument-preparation/scheduling repairs before broad type or ABI changes.')
    if current:
        rows = [r for r in current['rows'] if len(r)==3 and r[0]!=' ']
        from ..candidate_scope import callees
        from ..diff_summary import advice
        from .model_replay_evidence import contract, matched_callers, probe, target_trace

        header = (net._context(proj['id'], fn['unit']) or {'header': ''})['header']
        if rows:
            if clue := target_trace(current['rows'], proj['arch']):
                lines.append(clue)
            nearby = callees(net, proj, fn, source, max_source_chars=8000)
            if clue := contract(source, header, current['rows'], nearby, name=fn['name'],
                                callers=matched_callers(net, proj, fn)):
                lines.append(clue)
            if clue := probe(current['rows'], proj['arch']):
                lines.append(clue)
        from .residual_trials import shared_fp_return_hint
        if hint := shared_fp_return_hint(source,fn['name'],header,current['rows'],proj['arch']):
            lines.append(hint)
        if hint := advice(current['rows']):lines.append(hint)
        clues = allocation_evidence.text(current['rows'],proj['arch'])
        if clues:lines.append(clues)
        if clue:=frame_plateau.brief(source,fn['name'],(net._context(proj['id'],fn['unit']) or {'header':''})['header'],current['rows'],proj['arch']):lines.append(clue)
        if allocation_evidence.diagnose(current['rows'],proj['arch'])['register_only']:
            from decomprepair.copy_lifetime_repairs import hint

            from .scratch_role_repairs import brief as scratch_brief
            scratch_hint = scratch_brief(source,fn['name'],(net._context(proj['id'],fn['unit']) or {'header':''})['header'],proj['arch'],current['rows'])
            if scratch_hint:lines.append(scratch_hint)
            else:
                from . import scratch_role_repairs
                if scratch_role_repairs.POINTER.search(source):
                    lines.append(scratch_role_repairs.explanation(source,fn['name'],(net._context(proj['id'],fn['unit']) or {'header':''})['header'],proj['arch']))
            if clue := hint(source,fn['name']):lines.append(clue)
        from . import allocation_search
        if clue := allocation_search.brief(net,proj,fn,source,current['rows']):lines.append(clue)
        if region := region_repairs.summary(current['rows'],proj['arch']):lines.append(region)
        if current.get('regional_progress'):lines.append(current['regional_progress'])
        plan=allocation_evidence.plan(current['rows'],proj['arch'])
        from decomprepair.copy_lifetime_repairs import FAMILIES, variants
        applicable = {family for family, _ in variants(source,fn['name'])}
        from . import parameter_carriers
        has_carriers=bool(parameter_carriers.variants(source,fn['name'],(net._context(proj['id'],fn['unit']) or {'header':''})['header'],proj['arch']))
        families = [family for family in plan['families'] if (family not in FAMILIES or family in applicable)
                    and (family != 'scratch_role_reuse' or scratch_hint)
                    and (family != 'parameter_carriers' or has_carriers)]
        next_family=(' Try '+families[0]+'.') if families else ''
        lines.append(f"Remaining mismatch: {plan['category'] or 'mixed'}; {len(rows)} displayed differences.{next_family}")
        lines.extend(f"  {r[0]} {str(r[1])[:80]} => {str(r[2])[:80]}" for r in rows[:4])
        from .repair_sequences import starting
        learned = starting(net,proj,fn,current['rows'])
        from . import repair_sequence_metrics, repair_sequences
        if measured := repair_sequence_metrics.brief(net,repair_sequences.profile(net,proj,fn),repair_sequences.focus(current['rows'],proj['arch'])):lines.append(measured)
        if learned:
            lines.append('Previously exact repair sequences start with: '+', '.join(learned[:2])+'. Use local variants when applicable; this is advisory.')
        alternatives = [v for v in pool.values() if v is not current and v['score']>0 and (v['score']<=max(1,current['score'])*1.25 or (current['score']>0 and frame_plateau.gap(v['rows'],proj['arch'])))]
        frames=sorted((v for v in alternatives if frame_plateau.gap(v['rows'],proj['arch'])),
                      key=lambda v:(frame_plateau.gap(v['rows'],proj['arch']),v['score']))
        if frames and frames[0].get('frame_source'):
            alternative=frames[0]
            alternative_source=alternative['frame_source']
            lines.append('Historical root SHA256 '+hashlib.sha256(alternative_source.encode()).hexdigest()[:20]+': '+frame_plateau.brief(alternative_source,fn['name'],(net._context(proj['id'],fn['unit']) or {'header':''})['header'],alternative['rows'],proj['arch']))
        if frames:
            lines.append('Retained body-correct alternative: score '+str(frames[0]['score'])+'; frame '+str(frame_plateau.gap(frames[0]['rows'],proj['arch']))+' bytes short. Inspect its historical source and try halfword_store_normalization; lower numeric score alone is not a better repair root.')
        if alternatives:
            lines.append('Recent tested alternatives (not adopted): '+', '.join(f"{v['kind'] or 'mixed'} score {v['score']} (frame {v.get('allocation',{}).get('candidate_frame','unknown')})" for v in alternatives[-2:]))
    if current is None and getattr(net,'is_rom',lambda _:False)(proj) and not net.fork_slug(proj['slug']):
        from . import allocation_search
        evidence = allocation_search.saved(net,proj,fn,source) or {}
        rows = evidence.get('rows',[])
        if rows and allocation_evidence.diagnose(rows,proj['arch'])['register_cycles']:
            lines.append(allocation_evidence.text(rows,proj['arch']))
            if clue := allocation_search.brief(net,proj,fn,source,rows):lines.append(clue)
    # (the project's own store: with a database per project the central one never holds this table, and a fresh
    # project's first claim failed with "no such table: repair_input_effects")
    rows = experiment_evidence.prepare(net, fn['project_id']).all('SELECT family,attempted,same_output,no_edit,improved,worse,failed FROM repair_input_effects WHERE function_id=? AND scope=? ORDER BY attempted DESC LIMIT 3',fn['id'],experiment_evidence.scope(net, proj, fn, source))
    if rows:
        lines.append('Current-input local trials: '+'; '.join(f"{r['family']}: {r['attempted']} proposals, {r['same_output']} identical output, {r['no_edit']} no edits, {r['worse']} worse, {r['failed']} failed, {r['improved']} improvements" for r in rows)+'. Unchanged source/build inputs need not repeat ineffective trials; a changed lifetime or declaration shape starts fresh evidence. These families remain available.')
    cached = net.project_store(fn['project_id']).all("SELECT family,COUNT(*) AS n FROM agent_family_targets WHERE function_id=? AND scope=? AND family IN ('compiled-miss','compiled-error') GROUP BY family", fn['id'], agent_tokens.target_scope(net,fn,''))
    if cached:
        lines.append('Previously tested candidates under current build inputs: '+', '.join(f"{r['n']} {r['family']}" for r in cached)+'. Local repairs skip these exact source hashes; change source/build inputs before retrying. This is not proof that a whole family is exhausted.')
    return '\n\nLocal search evidence:\n'+'\n'.join(lines)+'\nPage full evidence if needed.' if lines else ''
