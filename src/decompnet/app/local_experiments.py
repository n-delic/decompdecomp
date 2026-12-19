"""Applicable local families share one source snapshot, batch budget and ordinary judge."""
import functools
import hashlib
import json
import re
import time

from decomprepair import (
    address_association_repairs,
    branch_layout_repairs,
    call_initialization_repairs,
    callee_prototype_repairs,
    captured_repairs,
    copy_lifetime_repairs,
    debug_boundary_repairs,
    evidence_repairs,
    expression_repairs,
    focused_lifetime_repairs,
    independent_address_repairs,
    integer_lifetime_repairs,
    lifetime_repairs,
    load_pair_repairs,
    local_widening_repairs,
    local_width_repairs,
    loop_address_hoist_repairs,
    loop_counter_roles_repairs,
    masked_reuse_repairs,
    mmio_repairs,
    pattern_repairs,
    pointer_cast_repairs,
    register_repairs,
    register_reuse_repairs,
    store_address_repairs,
    switch_arm_store_repairs,
)

from ..network import NetworkError
from ..project import compiler_for
from . import (
    adaptive_repairs,
    agent_evidence,
    agent_targets,
    agent_tokens,
    draft_repairs,
    expression_recipes,
    float_literal_words,
    pointer_index_scope,
    prototype_reuse,
    repair_asm,
    repair_ranking,
    repair_sequences,
    stack_layout,
    stack_padding_repairs,
    switch_tables,
)
from .repair_generation import call as _generated

EXPERIMENTAL = ('experimental_bitfield_frame',)
COUNTER_ROLES = (loop_counter_roles_repairs.FRESH, loop_counter_roles_repairs.REASSIGN, loop_counter_roles_repairs.MERGE,
                 loop_counter_roles_repairs.SWAP)  # which loops share a counter variable (decomp-repair 0.5.163; goto loops and guarded counters 0.5.170)
FAMILIES = ('inferred_frame_reservation','frame_branch_tail_sequence','value_trace_bundle','verified_unit_helpers') + independent_address_repairs.FAMILIES + focused_lifetime_repairs.FAMILIES + (prototype_reuse.FAMILY, 'learned_expression', 'address_association', 'loop_address_hoist', *COUNTER_ROLES, switch_arm_store_repairs.FAMILY, 'call_initialization', *EXPERIMENTAL, 'masked_value_reuse', 'cfg_integer_lifetimes', 'table_slot_lifetime', 'unsigned_assignment_reuse', 'guard_forward_jump', 'constant_register_reuse', 'copy_register_reuse', 'last_shift_reuse', 'signedness','declaration_order','typed_temporary','branch_orientation','narrowing','source_lines',
            'address_temporary','operand_temporary','constant_local','comparison_load','stack_array','loop_induction',
            'parameter_width','value_lifetime','sum_shape','call_result_inline','comparison_reuse','integer_address_order','mmio_address','call_arity','struct_byte_offset','switch_call','paired_load_order','array_index_width','split_scalar_lifetime','pointer_before_store','store_address_lifetime','stack_padding','local_width','pointer_cast_inline',
            'local_widening','callee_parameter_width','callee_return_width','split_integer_lifetime','merge_integer_lifetimes','branch_call','goto_leaf','switch_layout') + ('mapped_spill_storage','mapped_register_lifetime','hazard_statement_lines','floating_initializer_order') + draft_repairs.AGENT_FAMILIES


def near_match_priority(rows, score, instructions, arch):
    if not rows or not isinstance(score, int) or score <= 0:
        return []
    from .allocation_evidence import plan
    from .permuter_focus import normalized

    changes = [row[0] for row in normalized(rows) if row[0] != ' ']
    if arch == 'mips' and 0 < len(changes) <= 2 and set(changes) == {'i'}:
        return ['target_constant']
    if score > max(100, (instructions or 0) * 5):
        return []
    return [family for family in plan(rows, arch)['families'] if family in FAMILIES and family not in EXPERIMENTAL]


def run(net, agent, slug, function, revision, families=None, max_trials=6, *, seconds=60, provenance_kind='agent batch', focused_only=False, anchor='', compare=False, submission=None):
    if isinstance(max_trials,bool) or not isinstance(max_trials,int) or not 1<=max_trials<=6:
        raise NetworkError('Use max_trials from 1 to 6.')
    if families is not None and (not isinstance(families,list) or not families or len(families)>len(FAMILIES)
                                 or any(f not in FAMILIES for f in families)):
        raise NetworkError('Choose supported local families: '+', '.join(FAMILIES))
    if compare:
        max_trials = min(max_trials, 3)
    requested = list(dict.fromkeys(families or [f for f in FAMILIES if f not in EXPERIMENTAL]))
    deadline=time.monotonic()+seconds
    fn = net._function(function,slug)
    with net.attempt_turn(agent,fn):
        source,actual = agent_tokens.candidate(net,agent,slug,function)
        if actual!=revision:
            raise agent_tokens.stale(net,agent,fn,revision,source,actual)
        if not isinstance(anchor, str) or len(anchor) > 4096 or (anchor and source.count(anchor) != 1):
            raise NetworkError('Use an exact, unique C anchor of at most 4096 characters in this candidate revision.')
        if submission is not None and not agent_evidence.current_submission(net, fn, source, submission):
            return 'Build inputs or candidate changed before automatic repairs.'
        checked = submission if submission is not None else agent_evidence.preflight(net,agent,slug,fn,source)
        if checked and checked.get('error'):
            return agent_evidence.blocked_message(checked, actual)
        if time.monotonic()>=deadline:
            return 'Local repair time budget reached during baseline checking; no variants submitted.'
        if checked and checked.get('exact'):
            from .tools import _compile
            return _compile(net,agent,slug,function,source)
        if checked and checked.get('score') is not None:
            if not hasattr(net, '_agent_outcomes'):
                net._agent_outcomes={}
            net._agent_outcomes[agent.id,fn['id']]=checked
        effect_scope = repair_ranking.effect_scope(net, fn, source)
        ineffective = repair_ranking.no_effect(net, fn, effect_scope)
        preferred = []
        if families is None and checked:
            preferred = near_match_priority(checked.get('rows'), checked.get('score'), fn['n_insns'],
                                            net._project(slug)['arch'])
            if not focused_only:
                preferred = [family for family in preferred if family not in ineffective]
        now = time.monotonic()
        discovery_deadline = now + max(0, (deadline - now) * 0.35)
        options = {}
        if submission is not None:
            from .search_evidence import judged_sources
            options['judged'] = judged_sources(net, net._project(slug), fn)
        pools = Pools()
        if preferred:
            pools = available(net, agent, slug, fn, source, revision, preferred,
                              deadline=now + (discovery_deadline - now) * 0.8, desired=max_trials, **options)
        if not focused_only and (anchor or not preferred or sum(map(len, pools.values())) < max_trials):
            extra = available(net, agent, slug, fn, source, revision,
                              [family for family in requested if family not in preferred],
                              deadline=discovery_deadline, desired=max_trials if families is not None else 0, **options)
            pools.update(extra)
            pools.incomplete = getattr(pools, 'incomplete', False) or getattr(extra, 'incomplete', False)
        from decomprepair.repair_localisation import order as local_order
        evidence = checked or getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id'])) or {}
        from .model_replay_evidence import touches_only

        for family,pool in pools.items():
            candidates = [(family,c) for c in pool if not anchor or touches_only(source, c, anchor)]
            pools[family] = [candidate for _,candidate in local_order(source,candidates,evidence.get('repair_locations'))]
        selected=[];seen=set()
        while len(selected)<max_trials and any(pools.values()):
            effective_left = any(pool for family, pool in pools.items() if family not in ineffective)
            for family, pool in pools.items():
                if pool and len(selected)<max_trials and (family not in ineffective or not effective_left):
                    candidate=pool.pop(0)
                    if candidate not in seen:
                        selected.append((family,candidate));seen.add(candidate)
        if not selected and getattr(pools,'incomplete',False):
            return 'Repair discovery paused at its generation budget; cached stages are retained for the next pass. No variants submitted; this is not exhaustion.'
        if not selected:
            explanation=''
            if families and 'scratch_role_reuse' in families:
                from .scratch_role_repairs import explanation as explain_scratch
                proj=net._project(slug)
                header=(net._context(proj['id'],fn['unit']) or {'header':''})['header']
                explanation=' '+explain_scratch(source,fn['name'],header,proj['arch'])
            from decomprepair import call_preparation_repairs
            if families and set(families).intersection(call_preparation_repairs.FAMILIES):
                proj=net._project(slug)
                header=(net._context(proj['id'],fn['unit']) or {'header':''})['header']
                explanation += ' '+call_preparation_repairs.explanation(source,fn['name'],header,proj['arch'])
            constraint = ' inside the supplied C anchor' if anchor else ''
            return f'No untried applicable local repairs{constraint}. Revision {actual}; no variants submitted.'+explanation
        scope=agent_tokens.target_scope(net,fn,revision)
        baseline=checked or getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        if baseline and baseline.get('source')!=source:
            baseline=None
        recipe_profile=repair_sequences.profile(net,net._project(slug),fn)
        policy_profile=adaptive_repairs.profile(net,net._project(slug),fn)
        from .permuter_focus import classify
        focus=classify((baseline or {}).get('rows') or [])
        if time.monotonic() >= deadline:return 'Local repair time budget reached during proposal generation; no variants submitted.'
        result=agent_tokens.variants(net,agent,slug,function,revision,[{'old':source,'new':s} for _,s in selected], 'local repairs',
                                     seconds=seconds,deadline=deadline,provenance_kind=provenance_kind,variant_families=[family for family,_ in selected],
                                     present_options=compare, submission=submission)
        observations=getattr(net,'_local_trial_observations',{}).get((agent.id,fn['id']),[])
        repair_ranking.remember(net, fn, effect_scope, baseline,
                                ((family, candidate, measured) for (family, candidate), measured in zip(selected, observations)))
        for (family,_), measured in zip(selected,observations):
            if measured and not measured.get('cached'):
                adaptive_repairs.record(net,policy_profile,focus,family,(baseline or {}).get('score'),
                                        measured.get('score'),measured.get('elapsed_ms',0))
                from .iterative_repairs import output_key
                repair_sequences.observe(net,recipe_profile,repair_sequences.focus((baseline or {}).get('rows'),net._project(slug)['arch']),[],family,
                    (baseline or {}).get('score'),measured.get('score'),output_key(baseline or {}),output_key(measured),
                    exact=bool(measured.get('matched') or measured.get('exact')),elapsed_ms=measured.get('elapsed_ms'))
        tried = [(fn['id'], scope, 'local:'+family, hashlib.sha256(candidate.encode()).hexdigest())
                 for (family, candidate), measured in zip(selected, observations)
                 if measured and measured.get('score') is not None]
        if tried:
            # Scored trials are already settled. Enter the project writer once for their history.
            with net.project_store(fn['project_id']).tx() as db:
                db.executemany('INSERT OR IGNORE INTO agent_family_targets VALUES(?,?,?,?)', tried)
        current=net._function(function,slug)
        if (current['status']=='matched' and current['best_source'] in [candidate for _,candidate in selected]
                and recipe_profile==repair_sequences.profile(net,net._project(slug),fn)):
            expression_recipes.learn(net,recipe_profile,source,current['best_source'])
        return 'Local families: '+', '.join(f'{i}: {f}' for i,(f,_) in enumerate(selected,1))+'\n'+result



def generation_signature(reader, net, proj, *args):
    try:
        return reader(net,proj,*args)
    except (KeyError,NetworkError):
        # Coordination-only projects can still describe known pools; this is never build evidence.
        return 'unavailable:'+hashlib.sha256(str(proj['config']).encode()).hexdigest()


class Pools(dict):
    incomplete = False


def available(net, agent, slug, fn, source, revision, requested, *, deadline=None, desired=0, judged=()):
    from . import repair_generation, rtl_value_trace, verified_unit_context
    proj = net._project(slug)
    ctx = net._context(proj['id'],fn['unit'])
    scope = (fn['id'], revision, agent_tokens.target_scope(net,fn,''),
             generation_signature(prototype_reuse.signature,net,proj,source), generation_signature(verified_unit_context.signature,net,proj,fn,source),
             repr(rtl_value_trace.saved(net,proj,fn,source,ctx['header'] if ctx else '')))
    durable_scope=agent_tokens.target_scope(net,fn,'')
    revision_scope=agent_tokens.target_scope(net,fn,revision)
    from decomprepair.repair_preflight import invalid_call
    tried=agent_tokens.Tried(net,fn,(durable_scope,revision_scope))  # (one read for every candidate of the pass)
    def unjudged(candidate):
        return not judged or hashlib.sha256(candidate.encode()).hexdigest() not in judged

    def eligible(family, candidate):
        return (candidate != source and unjudged(candidate) and not invalid_call(candidate, fn['name'])
                and not tried.compiled_before(candidate, durable_scope)
                and not tried.target_tried('local:' + family, candidate, revision_scope))

    with repair_generation.session(net, scope, deadline, requested, accept=eligible, goal=desired) as state:
        result = Pools(_available(net, agent, slug, fn, source, revision, requested, tried))
        if judged:
            for family, candidates in result.items():
                result[family] = [candidate for candidate in candidates if unjudged(candidate)]
        result.incomplete = state.incomplete
        result.generation_metrics = state.metrics
        return result


def _available(net, agent, slug, fn, source, revision, requested, tried=None):
    # Every proposal in this pass belongs to the same source/input snapshot.
    revision_scope=agent_tokens.target_scope(net,fn,revision)
    durable_scope=agent_tokens.target_scope(net,fn,'')
    if tried is None:
        tried=agent_tokens.Tried(net,fn,(durable_scope,revision_scope))
    proj=net._project(slug);cfg=json.loads(proj['config'])
    flags=compiler_for(cfg,fn['vram'], fn).get('flags',[]) if not net.fork_slug(slug) else []
    debug=any(re.fullmatch(r'-g[1-3]?',flag) for flag in flags)
    pools={family:[] for family in requested}

    @functools.cache
    def unit_header():
        if net.fork_slug(slug):
            return net.forks.permuter_header(slug, fn['name'])
        ctx = net._context(proj['id'], fn['unit'])
        return ctx['header'] if ctx else ''

    if independent_address_repairs.FAMILIES[0] in pools and net.is_rom(proj):
        header=(net._context(proj['id'],fn['unit']) or {'header':''})['header']
        for family,candidate in _generated(independent_address_repairs.variants, source,fn['name'],proj['arch'],repair_ranking.evidence(net,fn['id'],agent.id),header):
            pools[family].append(candidate)
    if pointer_index_scope.FAMILY in pools:
        ctx=net._context(proj['id'],fn['unit'])
        pools[pointer_index_scope.FAMILY]=[s for _,s in _generated(pointer_index_scope.variants, source,fn['name'],ctx['header'] if ctx else '')]
    if prototype_reuse.FAMILY in pools:
        pools[prototype_reuse.FAMILY]=[s for _,s in _generated(prototype_reuse.variants, net,proj,fn,source)]
    if 'verified_unit_helpers' in pools:
        from . import verified_unit_context
        pools['verified_unit_helpers']=[s for _,s in _generated(verified_unit_context.variants, net,proj,fn,source)]
    if 'value_trace_bundle' in pools:
        from . import rtl_value_trace, value_trace_repairs
        ctx=net._context(proj['id'],fn['unit'])
        header=ctx['header'] if ctx else ''
        trace,rows=rtl_value_trace.saved(net,proj,fn,source,header)
        pools['value_trace_bundle']=[s for _,s in _generated(value_trace_repairs.variants, source,fn['name'],trace,rows,header)]
    if 'learned_expression' in pools:
        pools['learned_expression']=_generated(expression_recipes.variants, net,repair_sequences.profile(net,proj,fn),source)
    for family in ('signedness','declaration_order'):
        if family not in pools:
            continue
        for target in agent_targets.valid_targets(source,family):
            if tried.target_tried(family,target['old'],revision_scope):
                continue
            for patch in agent_tokens.family_patches(family,target['old']):
                edited=agent_targets.replace_anchor(source,patch['old'],patch['new'])
                pools[family].append(edited)
    if any(f in pools for f in ('table_slot_lifetime','unsigned_assignment_reuse','guard_forward_jump')):
        ctx = net._context(proj['id'],fn['unit'])
        header = unit_header()
        for family,candidate in _generated(evidence_repairs.variants, source,fn['name'],header):
            if family in pools:
                pools[family].append(candidate)
    for family,candidate in _generated(pattern_repairs.variants, source,fn['name'],debug):
        if family in pools:
            pools[family].append(candidate)
    for family,candidate in _generated(register_repairs.variants, source,fn['name'],proj['arch']):
        if family in pools:
            pools[family].append(candidate)
    for family,candidate in _generated(captured_repairs.variants, source,fn['name']):
        if family in pools:
            pools[family].append(candidate)
    for family,candidate in _generated(lifetime_repairs.variants, source,fn['name']):
        if family in pools:
            pools[family].append(candidate)
    if debug_boundary_repairs.FAMILY in pools:
        ctx = net._context(proj['id'],fn['unit'])
        boundary_header = unit_header()
        for family, candidate in _generated(debug_boundary_repairs.variants, source, fn['name'], flags, boundary_header, limit=None):
            pools[family].append(candidate)
    if any(family in pools for family in copy_lifetime_repairs.FAMILIES):
        ctx = net._context(proj['id'],fn['unit'])
        copy_header = unit_header()
        for family, candidate in _generated(copy_lifetime_repairs.variants, source, fn['name'], copy_header):
            if family in pools:
                pools[family].append(candidate)
    for module in (address_association_repairs, loop_address_hoist_repairs, loop_counter_roles_repairs, switch_arm_store_repairs, call_initialization_repairs, masked_reuse_repairs, callee_prototype_repairs, integer_lifetime_repairs, branch_layout_repairs, register_reuse_repairs, focused_lifetime_repairs):
        for family, candidate in _generated(module.variants, source, fn['name']):
            if family in pools:
                pools[family].append(candidate)
    if 'experimental_bitfield_frame' in pools:
        pools['experimental_bitfield_frame'] = [s for _, s in stack_layout.experimental_variants(source,fn['name'])]
    if 'local_widening' in pools:
        pools['local_widening'] = _generated(local_widening_repairs.variants, source, fn['name'])
    if 'pointer_cast_inline' in pools:
        pools['pointer_cast_inline'] = _generated(pointer_cast_repairs.variants, source,fn['name'],proj['arch'])
    if 'local_width' in pools:
        pools['local_width'] = _generated(local_width_repairs.variants, source,fn['name'])
    if 'stack_padding' in pools:
        pools['stack_padding'] = _generated(stack_padding_repairs.variants, source,fn['name'])
        measured = getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        if measured and measured.get('source') == source:
            pools['stack_padding'] += stack_padding_repairs.grow(source,fn['name'],proj['arch'],measured.get('rows') or [])
    if 'spill_normalization' in pools and proj['arch'] == 'mips':
        from decomprepair import normalization_repairs
        measured = getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        if measured and measured.get('source') == source:
            pools['spill_normalization'] = normalization_repairs.frame_variants(source,fn['name'],measured.get('rows') or [])
    if any(family in pools for family in ('mapped_spill_storage','mapped_register_lifetime')):
        from . import targeted_storage_repairs
        measured=getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        if measured and measured.get('source')==source and measured.get('input_scope')==agent_evidence.build_key(net,fn)[0]:
            header=unit_header()
            for family,text in targeted_storage_repairs.variants(source,fn['name'],header,proj['arch'],measured.get('rows') or [],measured.get('repair_locations')):
                if family in pools:pools[family].append(text)
    from . import narrow_load_subtraction, parameter_carriers
    for generator in (parameter_carriers,narrow_load_subtraction):
        if generator.FAMILY in pools:
            pools[generator.FAMILY]=[s for _,s in _generated(generator.variants, source, fn['name'], unit_header(), proj['arch'])]
    if 'floating_initializer_order' in pools:
        from .allocation_search import floating_proposals
        measured = getattr(net, '_agent_outcomes', {}).get((agent.id, fn['id']))
        if (measured and measured.get('source') == source
                and measured.get('input_scope') == agent_evidence.build_key(net,fn)[0]):
            pools['floating_initializer_order'] = [text for _,text in floating_proposals(
                source, fn['name'], unit_header(), measured.get('rows') or [], proj['arch'])]
    if 'scalar_storage_reuse' in pools:
        from decomprepair import scalar_storage_reuse
        measured=getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        if measured and measured.get('source')==source and measured.get('input_scope')==agent_evidence.build_key(net,fn)[0]:
            header=unit_header()
            pools['scalar_storage_reuse']=[s for _,s in scalar_storage_reuse.variants(source,fn['name'],header,proj['arch'],measured.get('repair_locations'))]
    if any(family in pools for family in ('explicit_loop_backedge','row_number_staging')):
        from . import loop_storage_shapes
        measured=getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        if measured and measured.get('source')==source and measured.get('input_scope')==agent_evidence.build_key(net,fn)[0]:
            header=unit_header()
            for family in loop_storage_shapes.FAMILIES:
                if family in pools:
                    pools[family]=[s for tag,s in loop_storage_shapes.variants(source,fn['name'],header,proj['arch'],measured.get('repair_locations')) if tag==family]
    if 'hazard_statement_lines' in pools:
        from . import hazard_line_repairs
        measured=getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        if measured and measured.get('source')==source:
            header=unit_header()
            pools['hazard_statement_lines']=[s for _,s in hazard_line_repairs.variants(source,fn['name'],header,proj['arch'],measured.get('rows') or [])]
    if 'store_address_lifetime' in pools:
        pools['store_address_lifetime'] = _generated(store_address_repairs.variants, source,fn['name'],proj['arch'])
    if 'paired_load_order' in pools:
        pools['paired_load_order']=_generated(load_pair_repairs.variants, source,fn['name'])
    if 'mmio_address' in pools:
        pools['mmio_address'] = _generated(mmio_repairs.variants, source,fn['name'],proj['arch'])
    if 'narrowing' in pools:
        masks=lambda text:len(re.findall(r'&\s*0x(?:[fF]{4}|[fF]{2})\b',text))
        pools['narrowing'] += [s for s in _generated(expression_repairs.variants, source,fn['name'],proj['arch']) if masks(s)<masks(source)]
    if any(family in pools for family in ('inferred_frame_reservation','frame_branch_tail_sequence')):
        measured=getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        if measured and measured.get('source')==source:
            from . import branch_frame_recovery
            header=unit_header()
            for family,candidate in branch_frame_recovery.variants(source,fn['name'],header,proj['arch'],measured.get('rows') or []):
                if family in pools:pools[family].append(candidate)
    directly_generated = {parameter_carriers.FAMILY, narrow_load_subtraction.FAMILY}
    if set(pools).intersection(draft_repairs.AGENT_FAMILIES) - directly_generated:
        header=unit_header()
        labels={}
        for candidate in draft_repairs.variants(source,fn['name'],proj['arch'],repair_asm.current(net,proj,fn['asm'] or '',source),flags,labels,limit=None,header=header,tables=switch_tables.read(net,proj,fn),callees=draft_repairs.capture_followup_repairs.callee_evidence(net,proj,fn,source),entry_scope=draft_repairs.promoted_entry_repairs.scope(net,proj,fn),words=float_literal_words.read(net,proj,fn)):
            family=labels[candidate]
            if family in pools and family in draft_repairs.AGENT_FAMILIES:
                pools[family].append(candidate)
    from decomprepair.repair_preflight import invalid_call

    from .repair_generation import ACTIVE
    # Reuse the pass fingerprint instead of repeating header/rule reads per proposal.
    state=ACTIVE.get()
    validation_deadline=time.monotonic()+1 if state and state.deadline is not None else None
    filtered={f:[] for f in pools}
    for family,pool in pools.items():
        for candidate in dict.fromkeys(pool):
            if validation_deadline is not None and time.monotonic() >= validation_deadline:
                state.incomplete=True
                break
            if (candidate!=source and not invalid_call(candidate,fn['name'])
                and not tried.compiled_before(candidate,durable_scope)
                and not tried.target_tried('local:'+family,candidate,revision_scope)):
                filtered[family].append(candidate)
    pools=filtered
    ranked = repair_ranking.order(pools,repair_ranking.evidence(net,fn['id'],agent.id),arch=proj['arch'])
    if pools.get('floating_initializer_order'):
        ranked = ['floating_initializer_order', *(family for family in ranked if family != 'floating_initializer_order')]
    effect_scope=repair_ranking.effect_scope(net,fn,source)
    ranked=adaptive_repairs.order(net,proj,fn,repair_ranking.evidence(net,fn['id'],agent.id),ranked)
    ranked=repair_ranking.demote(net,fn,effect_scope,ranked)
    pools = {f:pools[f] for f in ranked}
    return pools


def summary(net, agent, slug, fn, source, revision, *, discover=True):
    """Report a current repair count. Candidate reads can use saved counts without generating proposals."""
    from ..forks.project import ForkError
    try:
        scope = agent_tokens.target_scope(net,fn,'')
        failure_key=agent_evidence.scope(net,agent,fn)+(hashlib.sha256(source.encode()).hexdigest(),)
        failure=getattr(net,'_baseline_failures',{}).get(failure_key)
        if failure:
            latest=net.project_store(fn['project_id']).one('SELECT MAX(id) AS id FROM attempts WHERE function_id=?',fn['id'])['id'] or 0
            if latest <= failure.get('after_attempt',0):
                return f'Remaining local repairs [{revision}]: baseline blocked. Fix C/build inputs or redraft before variants.'
        cache = getattr(net, '_remaining_repairs', {})
        prefix = (fn['id'], agent.id, revision, scope)
        unchecked = f'Use try_local_repairs to look for applicable repairs for revision {revision}.'
        # Reading C and its revision must stay cheap even if a single repair stage overruns its budget.
        if not discover and not any(key[:len(prefix)] == prefix for key in tuple(cache)):
            return unchecked
        count = net.project_store(fn['project_id']).one("SELECT COUNT(*) AS n FROM agent_family_targets WHERE function_id=? AND scope NOT LIKE 'repair-effect:%'",fn['id'])['n']
        measured = getattr(net,'_agent_outcomes',{}).get((agent.id,fn['id']))
        evidence = hashlib.sha256(repr((measured.get('score'),measured.get('rows')) if measured and measured.get('source')==source else None).encode()).hexdigest()
        from . import rtl_value_trace, verified_unit_context
        proj=net._project(slug);ctx=net._context(proj['id'],fn['unit'])
        trace_scope=hashlib.sha256(repr(rtl_value_trace.saved(net,proj,fn,source,ctx['header'] if ctx else '')).encode()).hexdigest()
        key = (*prefix, count, evidence, generation_signature(prototype_reuse.signature,net,proj,source),
               generation_signature(verified_unit_context.signature,net,proj,fn,source),trace_scope)
        cached = cache.get(key)
        if cached is None:
            if not discover:
                return unchecked
            net._remaining_repairs = cache
            pools = available(net,agent,slug,fn,source,revision,list(FAMILIES),deadline=time.monotonic()+1)
            counts = [(family,len(set(pool))) for family,pool in pools.items() if pool]
            total = len(set(candidate for pool in pools.values() for candidate in pool))
            cached = (total,counts,getattr(pools,"incomplete",False))
            if not cached[2]:
                cache[key] = cached
                while len(cache)>32:
                    del cache[next(iter(cache))]
        total,counts,incomplete = cached
        if incomplete:
            return f'Remaining local repairs [{revision}]: at least {total} known proposals; discovery paused at its generation budget. Cached stages resume on the next pass; this is not exhaustion.'
        if not total:
            return f'Remaining local repairs [{revision}]: 0. Do not retry unchanged families; inspect the diff or release with notes.'
        families = ', '.join(f'{family}={count}' for family,count in counts[:4])
        suffix = f'; {len(counts)-4} more families' if len(counts)>4 else ''
        return f'Remaining local repairs [{revision}]: {total} distinct proposals; {families}{suffix}. Use try_local_repairs to run up to six.'
    except (ForkError,NetworkError,OSError,KeyError):
        return 'Remaining local repairs: unavailable until build inputs are ready; this is not proof of exhaustion.'
