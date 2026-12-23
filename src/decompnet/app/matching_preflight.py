"""Bounded current-toolchain flag checks before a long ROM search, cached by actual judge inputs."""
import hashlib
import json
import threading

from .. import compiler, toolchains
from ..network import NetworkError
from ..project import compiler_for
from . import debug_pairs, switch_tables, trial_bookkeeping
from .candidate_diagnostics import unresolved

MAX_PROFILES = 4
MAX_COMBINED = 3  # improving additions whose unions are probed


class PreflightStopped(Exception):
    pass


def run(net, proj, fn, log=lambda text: None, check=lambda: None, max_profiles=MAX_PROFILES, only_pairs=False):
    """Only one preflight per function; another worker can continue without duplicating probes."""
    locks = net.__dict__.setdefault('_matching_preflight_locks', {})
    lock = locks.setdefault(fn['id'], threading.Lock())
    if not lock.acquire(blocking=False):
        return {'tested': 0}
    try:
        with trial_bookkeeping.scope():
            return _run(net, proj, fn, log, check, max_profiles, only_pairs)
    finally:
        lock.release()


def _run(net, proj, fn, log, check, max_profiles, only_pairs=False):
    """Use installed profiles only; an applied winner is rejudged and scoped by the existing settings gate."""
    if max_profiles <= 0:
        return {'tested': 0}
    if (not hasattr(net, '_comparison_digest') or net.fork_slug(proj['slug']) or not net.is_rom(proj)
            or fn['status'] != 'open' or not fn['best_source']):
        return {'tested': 0}
    cfg = net.cfg(proj)
    own = compiler_for(cfg, fn['vram'], fn)
    if own.get('cmd') or not own.get('toolchain') or toolchains.installed(own['toolchain']) is None:
        return {'tested': 0}
    from .profile_hypotheses import captured, gcc_sqrt_probe, kmc_priorities, neighbours, prioritized
    from .repair_ranking import evidence, instruction_rows
    choices = [list(own['flags'])]
    # Debug labels can change old GCC assembler scheduling. A near match deserves
    # these cheap same-toolchain checks before broad optimization exploration.
    count = dict(fn).get('n_insns') or 0
    promising = count > 0 and fn['best_score'] is not None and fn['best_score'] <= count * 10
    debug = net.debug_flag_variants(own['toolchain'], list(own['flags'])) if promising and hasattr(net, 'debug_flag_variants') else []
    # However far the C is, a target with `-g`'s marks is judged with it: -g alone took saved drafts near 2000 most
    # of the way, so a score gate never let them near enough to pass it.
    if not promising and debug_pairs.wants_g(dict(fn).get('asm')) and (marked := debug_pairs.debug_flags(net, own)):
        debug = [marked]
    focused = []
    assembly = dict(fn).get('asm', '')
    if own['toolchain'] == 'gcc-2.7.2-kmc':
        rows = instruction_rows(evidence(net, fn['id'], None))
        focused = [list(flags) for flags in kmc_priorities(own, assembly, rows)]
    # A bare `sqrt.s` in the target where ours keeps GCC's NaN test: -ffast-math first, for every GCC (gcc_sqrt_probe).
    if 'sqrt.' in assembly and (sqrt_probe := gcc_sqrt_probe(own, assembly, instruction_rows(evidence(net, fn['id'], None)))):
        focused.insert(0, sqrt_probe)
    if own['toolchain'] == 'gcc-2.7.2-kmc':
        if promising and '-O1' in own['flags']:
            from .profile_hypotheses import kmc_variants
            paired_schedule = next((flags for flags in kmc_variants(own['toolchain'], own['flags'])
                                    if {'-fschedule-insns', '-fschedule-insns2'} <= set(flags)), None)
            if paired_schedule and paired_schedule not in focused:
                focused.append(paired_schedule)
    if dict(proj).get('arch') == 'mips':
        # The same compiler with the other floating-point register model, when the target's FP registers or the
        # diff's rows (only FP register rows) point to it (fp_fingerprints); its exact result is review-only below.
        from . import fp_fingerprints
        if fp := fp_fingerprints.probe(own, bytes(dict(fn).get('target') or b''), instruction_rows(evidence(net, fn['id'], None)),
                                       bool(dict(proj).get('big_endian', 1))):
            focused.insert(0, fp)
        # ... and with another scheduling setting when the diff is only the order of the same instructions
        from . import scheduler_fingerprints
        focused[:0] = scheduler_fingerprints.probes(own, instruction_rows(evidence(net, fn['id'], None)))
    for flags in focused+captured(net,proj,own)+debug+prioritized(proj, fn, own)+neighbours(net, proj, fn, own):
        if flags not in choices:choices.append(flags)
    # Other candidates retain the existing optimization-first exploration order.
    for flags in net.flag_variants(own['toolchain'], list(own['flags'])):
        if list(flags) not in choices:
            choices.append(list(flags))
    probes = [(flags, fn['best_source']) for flags in choices]
    if dict(proj).get('arch') == 'mips' and own['toolchain'].startswith('ido-'):
        from ..arch.mips_runtime import candidate
        if source := candidate(dict(fn).get('asm', ''), fn['name']):
            ranked = prioritized(proj, fn, own)
            probes.insert(1, (ranked[0] if ranked else list(own['flags']), source))
    from decomprepair import guarded_loop_repairs, halfword_store_scheduling, real_loop_unreduced, strided_table_loop
    context = net._context(proj['id'],fn['unit']) if hasattr(net,'_context') else None
    from .profile_hypotheses import float_sqrt_source
    sqrt_source = float_sqrt_source(own, dict(fn).get('asm') or '', fn['best_source'], fn['name'],
                                    context['header'] if context else '')
    if sqrt_source:
        probes.insert(1, (list(own['flags']), sqrt_source))
        if '-ffast-math' not in own['flags']:
            probes.insert(2, ([*own['flags'], '-ffast-math'], sqrt_source))
    paired = guarded_loop_repairs.probes(proj,fn,own,context['header'] if context else '')
    # A poll loop the target compiled without strength reduction: the profile alone ties while the source indexes
    # by element, so it is probed joined with the byte-offset, record-field and one-step spellings.
    rename = getattr(net, 'rename_tokens', None)  # the source names symbols as the project renamed them
    named = dict(fn) | {'asm': rename(proj, dict(fn).get('asm') or '') if rename else dict(fn).get('asm') or ''}
    paired = [*paired, *strided_table_loop.probes(proj, named, own, context['header'] if context else '')]
    # A table loop written with m2c's backward goto whose target holds the `lui $at; addu $at` table idiom: the real
    # do/while, the counter-compare guard and a pointer-local store, joined with the profile without strength
    # reduction (the real loop alone scored 4924 under the old profile, the profile alone nothing: one function 325 -> 255).
    paired = [*paired, *real_loop_unreduced.probes(proj, named, own, context['header'] if context else '')]
    # A diff of only address-split rows (the target builds a symbol's address in `$at`, ours splits it, or the reverse): the
    # profile with another small-data threshold, alone and with the small externs declared as arrays (small_data_fingerprints).
    if dict(proj).get('arch') == 'mips':
        from . import small_data_fingerprints
        paired = [*small_data_fingerprints.pairs(own, instruction_rows(evidence(net, fn['id'], None)), fn['best_source'],
                                                 fn['name'], context['header'] if context else '', dict(fn).get('asm') or ''),
                  *paired]
    # Preserve this tiny joint frontier independently of isolated source scores.
    probes[1:1] = [(list(flags),source) for flags,source in paired]
    if (own['toolchain'] == 'gcc-2.7.2-kmc' and '-fno-strength-reduce' in own['flags']):
        restored = [flags for flags in focused if '-fno-strength-reduce' not in flags]
        if restored:
            from decomprepair import pointer_walk_index_repairs
            indexed = pointer_walk_index_repairs.variants(fn['best_source'], fn['name'])
            if indexed:
                probes.insert(2, (restored[0], indexed[0][1]))
    if own['toolchain'] == 'gcc-2.7.2-kmc' and '-fno-strength-reduce' in own['flags']:
        # m2c's stepped induction variables written as the counter's multiples, judged with strength reduction back on
        # (one function went 244 -> exact: neither the source nor the profile alone changes the score).
        from decomprepair import stepped_induction_index
        probes[1:1] = [(list(flags), source) for flags, source in stepped_induction_index.probes(dict(proj), dict(fn), own)]
    # Keep the complete load/store hypothesis ahead of isolated scheduling probes.
    halfword = [(list(flags), source) for flags, source in halfword_store_scheduling.probes(dict(proj), dict(fn), own)]
    probes[1:1] = halfword
    # A source change that only matches together with -g (debug_pairs), for a saved C already near. `only_pairs` is the
    # autopilot's pass, which asks for those and the saved C's own score, not the whole flag sweep.
    pairs = debug_pairs.probes(net, proj, fn, own, context['header'] if context else '') if promising else []
    probes[1:1] = pairs
    if only_pairs:
        probes = probes[:1] + pairs
    probes = list(dict.fromkeys((tuple(flags),source) for flags,source in probes))
    probes = [(list(flags),source) for flags,source in probes]
    candidates = [(own['toolchain'], tuple(flags)) for flags, _ in probes]
    input_digest = net._comparison_digest(proj, fn, fn['best_source'], candidates)
    from .baseline_status import revision
    key = 'matching-preflight-v10:'+revision()+':'+input_digest+':'+hashlib.sha256(repr(probes).encode()).hexdigest()
    result = {'tested': 0, 'best': None, 'pending': 0}
    best_key = None
    relocation_source = None
    allowance = min(MAX_PROFILES, max_profiles)
    jump_probes = []
    store = net.project_store(proj['id'])
    baseline = None  # the saved C's score under its own flags
    improvers = []  # flag additions that each brought the saved C closer
    def ensure():
        if check() is False:
            raise PreflightStopped()
    try:
        with compiler.cancellable(ensure):
            for index, (flags, source) in enumerate(probes):
                probe_key = key+':probe:'+hashlib.sha256(repr((flags,source)).encode()).hexdigest()
                if (flags, source) in pairs:  # the same verdict whether the full sweep or the pairs alone asked
                    probe_key = ('debug-pair-v1:'+revision()+':'+
                                 net._comparison_digest(proj, fn, fn['best_source'], [(own['toolchain'], tuple(flags))])+':'+
                                 hashlib.sha256(repr((flags,source)).encode()).hexdigest())
                memo = ('reuse_trials', fn['id'], probe_key)
                feedback = trial_bookkeeping.lookup(store, memo)
                if feedback is None:
                    old = store.one('SELECT feedback FROM reuse_trials WHERE function_id=? AND signature=?', fn['id'], probe_key)
                    feedback = old['feedback'] if old else None
                if feedback is not None and named_since(net, proj, json.loads(feedback)):
                    feedback = None
                if feedback is not None:
                    item = json.loads(feedback)
                else:
                    if result['tested'] >= allowance:
                        result['pending'] += 1
                        continue
                    ensure()
                    exact, diff, problems = _judge(net, proj, fn, own['toolchain'], list(flags), source)
                    result['tested'] += 1
                    ensure()  # An interrupted in-flight profile remains retryable.
                    item = {'toolchain': own['toolchain'], 'flags': list(flags), 'source': source,
                            'score': None if diff is None else 0 if exact else max(1,diff.score),
                            'exact': bool(exact), 'link': unresolved([problems]), 'notified': False}
                    if index == 0 and diff is not None and not exact:
                        item['jump_profiles'] = switch_tables.relocation_profiles(net, proj, fn, own, problems)
                        if item['jump_profiles']:
                            item['jump_sources'] = [candidate for _, candidate in switch_tables.variants(
                                source, fn['name'], switch_tables.read(net, proj, fn))]
                    if (flags, source) in jump_probes:
                        item['clean_link'] = not problems
                    if index == 0 and not exact and own['toolchain'] == 'gcc-2.7.2-kmc':
                        rows = instruction_rows(getattr(diff, 'rows', []))
                        inferred = [list(flags) for flags in kmc_priorities(own, assembly, rows)]
                        if sqrt := gcc_sqrt_probe(own, assembly, rows):
                            inferred.insert(0, sqrt)
                            item['sqrt_probe'] = sqrt
                        item['inferred'] = inferred
                    if index == 0 and not exact and own['toolchain'] != 'gcc-2.7.2-kmc' and dict(proj).get('arch') == 'mips':
                        from . import fp_fingerprints
                        if fp := fp_fingerprints.probe(own, bytes(dict(fn).get('target') or b''),
                                                       instruction_rows(getattr(diff, 'rows', [])),
                                                       bool(dict(proj).get('big_endian', 1))):
                            item['inferred'] = [fp]
                        if sqrt := gcc_sqrt_probe(own, assembly, instruction_rows(getattr(diff, 'rows', []))):
                            item['inferred'] = [sqrt, *item.get('inferred', [])]
                            item['sqrt_probe'] = sqrt
                        # (and the same compiler with another scheduling setting, for a diff of only instruction order)
                        from . import scheduler_fingerprints
                        if scheduled := scheduler_fingerprints.probes(own, instruction_rows(getattr(diff, 'rows', []))):
                            item['inferred'] = [*item.get('inferred', []), *scheduled]
                    if index == 0 and not exact and diff is not None and dict(proj).get('arch') == 'mips':
                        from . import small_data_fingerprints
                        if combined := small_data_fingerprints.pairs(own, instruction_rows(getattr(diff, 'rows', [])), source,
                                                                     fn['name'], context['header'] if context else '',
                                                                     dict(fn).get('asm') or ''):
                            item['paired'] = [[list(flags), text] for flags, text in combined]
                    if index == 0 and item['link'] and dict(proj).get('arch') == 'mips':
                        from decomprepair.aligned_relocation_names import replacement
                        item['relocation_source'] = replacement(source, getattr(diff, 'rows', ()),
                                                              item['link']['symbols'],
                                                              context['header'] if context else '')
                    if item['link']:
                        from .helper_call_diagnostics import suggestions
                        for hint in suggestions(getattr(diff, 'rows', [])):log(hint)
                    feedback = json.dumps(item)
                    trial_bookkeeping.submit(store, [
                        ('INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,?,?,?)',
                         (fn['id'], probe_key, 'profile', 'completed bounded profile', feedback))],
                        memo=(memo, feedback))
                if index == 0 and item.get('inferred') and not only_pairs:
                    # Keep these trials when resuming a small budget, even if no live diff survives.
                    inferred = [(variant, source) for variant in item['inferred']]
                    lead = halfword + pairs
                    probes[1:] = lead + inferred + [probe for probe in probes[1:]
                                                    if probe not in lead and probe not in inferred]
                if index == 0 and item.get('paired') and not only_pairs:
                    joined = [(list(flags), text) for flags, text in item['paired']]
                    probes[1:] = joined + [probe for probe in probes[1:] if probe not in joined]
                if index == 0 and item.get('jump_profiles') and not only_pairs:
                    jump_probes = [(flags, source) for flags in item['jump_profiles']]
                    for child in item.get('jump_sources', ()):
                        jump_probes.extend((flags, child) for flags in [list(own['flags']), *item['jump_profiles']])
                    probes[1:] = jump_probes + [probe for probe in probes[1:] if probe not in jump_probes]
                if (flags, source) in jump_probes and item.get('clean_link') and item['score'] is not None:
                    old = result.get('jump_table_profile')
                    if old is None or item['score'] < old['score']:
                        result['jump_table_profile'] = item
                if index == 0 and item.get('relocation_source') and not only_pairs:
                    relocation_source = item['relocation_source']
                    probes.insert(1, (list(own['flags']), relocation_source))
                    result['link'] = item['link']
                    continue
                if source == relocation_source:
                    if not item.get('link') and item['score'] is not None:
                        result['relinked'] = {'source': source, 'baseline': fn['best_source'], 'digest': input_digest,
                                              'candidates': candidates}
                        result.pop('link', None)
                        result['best'] = item
                    break
                if source == fn['best_source'] and item['score'] is not None and not item.get('link'):
                    if index == 0:
                        baseline = item['score']
                    elif baseline is not None and item['score'] < baseline:
                        combine(probes, index, own['flags'], list(flags), source, improvers)
                if item.get('link'):
                    result['link'] = item['link']
                    if (set(item['link']['symbols']) <= {'sqrt', 'sqrtf'} and
                            (index == 0 and (item.get('sqrt_probe') or sqrt_source)
                             or source == sqrt_source and '-ffast-math' not in flags)):
                        # This probe may remove the compiler-generated reference itself.
                        continue
                    break
                if item['score'] is not None and (result['best'] is None or item['score'] < result['best']['score']):
                    result['best'] = item
                    best_key = probe_key
                if item['exact']:
                    result.pop('link', None)
                    result['pending'] = 0
                    break
    except PreflightStopped:
        return result
    if check() is False:
        return result
    result['cached'] = result['tested'] == 0
    # Commit the probe batch with its summary before publishing any verified outcome.
    trial_bookkeeping.submit(store, [
        ('INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,?,?,?)',
         (fn['id'], key, 'preflight', 'resumable compiler preflight', json.dumps(result)))], immediate=True)
    if result['pending']:
        log(f"Compiler preflight has {result['pending']} untested profiles remaining for this saved source/context; later passes resume them.")
    if relocated := result.get('jump_table_profile'):
        log('Jump-table relocation cleared with ' + ' '.join(relocated['flags']) +
            f" (linked score {relocated['score']:,}).")
    if result.get('link'):
        log(result['link']['message'])
    best = result.get('best')
    if (best and best['exact'] and best['flags'] == own['flags']
            and proj['slug'] not in getattr(net, 'links', {})):
        result['applied'] = recover_exact(net, proj, fn, input_digest, candidates, best['source'])
        if result['applied']:
            log('Rejudged C matched with the current settings: '+fn['name'])
    if best and not result.get('relinked') and not result.get('applied') and (best['flags'] != own['flags'] or best.get('source', fn['best_source']) != fn['best_source']) and best['score'] < (fn['best_score'] if fn['best_score'] is not None else float('inf')):
        fresh = net.project_row(proj['slug'])
        current = net._function(fn['name'], proj['slug'])
        # Another worker may have improved the C during probing. Never apply an old-source hypothesis.
        if (current['status'] == 'open' and current['best_source'] == fn['best_source']
                and net._comparison_digest(fresh,current,current['best_source'],candidates)==input_digest):
            from .fp_fingerprints import is_fp_variant
            from .scheduler_fingerprints import is_scheduler_variant
            from .small_data_fingerprints import is_small_data_variant
            # (KMC's scheduling variants are the older, proven route: kmc_variants)
            review_only = (('-ffast-math' in best['flags'] and '-ffast-math' not in own['flags'])
                           or is_fp_variant(own['flags'], best['flags'])
                           or is_small_data_variant(own['flags'], best['flags'])
                           or (own['toolchain'] != 'gcc-2.7.2-kmc' and is_scheduler_variant(own['flags'], best['flags'])))
            result['review_only'] = review_only and best['exact']
            if (best['exact'] and not review_only and net.auto_adjusts(fresh)
                    and best.get('source', fn['best_source']) == fn['best_source']):
                try:
                    net.apply_function_compiler(proj['slug'], fn['name'], best['toolchain'], best['flags'])
                    result['applied'] = True
                    log('Compiler preflight applied a reverified improvement to '+fn['name']+' only.')
                except NetworkError as error:
                    log('Compiler preflight left settings unchanged: '+str(error))
            else:
                if not best.get('notified'):
                    agent, _ = net.local_agent('autopilot')
                    try:
                        options = {'review_only': True} if review_only else {}
                        said = net.suggest(agent, proj['slug'], 'Compiler preflight found a rejudged improvement.',
                                    compiler=best['toolchain'], flags=' '.join(best['flags']), function=fn['name'],
                                    ranges=f"0x{fn['vram']:X}-0x{fn['vram']+fn['size']:X}", source=best.get('source', fn['best_source']), **options)
                    except NetworkError as error:
                        # A partial/stale hypothesis may fail the exact suggestion gate. It must not
                        # abort source search or apply settings without the normal revalidation.
                        if not str(error).startswith('not suggested:'):raise
                        said = str(error)
                        result['suggestion_rejected'] = said
                        log('Compiler preflight kept the working settings and will continue source search: '+str(error))
                        if not best['exact'] and (note := closer(net, agent, proj['slug'], fn['name'], best,
                                                                  fn['best_score'], best['score'])):
                            log(note)
                    if best['exact']:
                        result['applied'] = net._function(fn['name'],proj['slug'])['status']=='matched'
                        if not result['applied']:log(said)
                    if best_key:
                        best['notified']=review_only or not best['exact'] or bool(result.get('applied')) or not net.auto_adjusts(fresh)
                        with net.project_store(proj['id']).tx() as db:
                            db.execute('UPDATE reuse_trials SET feedback=? WHERE function_id=? AND signature=?',
                                       (json.dumps(best),fn['id'],best_key))
                log('Compiler preflight found a better source/profile hypothesis: '+' '.join(best['flags'])+
                    '. Partial results need review; exact results also respect automatic compiler settings.')
    return result


def _judge(net, proj, fn, toolchain, flags, source):
    """`net._judge_with`'s (exact, diff, problems) for one probe. Inside a deep search's native session (native_profile_judge) a miss
    comes from the gateway with its rows and link problems, so the lane process no longer compiles, links and scores every probe in
    Python; an exact result, a compile failure or anything the native judge declines is judged by the app exactly as before."""
    from . import native_profile_judge
    return native_profile_judge.judge_with(net, proj, fn, toolchain, flags, source)


def named_since(net, proj, item):
    """Whether a kept "not a known symbol" verdict names only symbols the project has now.

    Such a verdict was judged with an older symbol table (a permuter worker that missed a rename), while its cache key
    is made from the current one, so it was replayed on every later pass."""
    link, symbols = item.get('link'), getattr(net, 'symbols', None)
    if not link or symbols is None:
        return False
    table = symbols(proj['id'])
    return all(table.resolve(name) is not None for name in link['symbols'])


def combine(probes, index, own, flags, source, improvers):
    """Queue the union of this improving flag addition with each earlier, disjoint one, right after it.

    Two settings the game turned off together each only bring the saved C part of the way: a spawn loop of 136
    instructions (KMC gcc 2.7.2, -O2) went 5422 -> 3390 without strength reduction and -> 2059 with both scheduling
    passes off, and was exact only with all three flags, which no single-change variant tries. Only flags added to the
    function's own count (a replaced level or -G is not combined), at most MAX_COMBINED unions per function."""
    if flags[:len(own)] != list(own):
        return
    added = flags[len(own):]
    if not added:
        return
    for other in list(improvers):
        if set(added) & set(other):
            continue
        probe = ([*own, *other, *added], source)
        if len(improvers) <= MAX_COMBINED and probe not in probes:
            probes.insert(index + 1, probe)
    improvers.append(added)


def recover_exact(net, proj, fn, digest, candidates, candidate=None):
    """Confirm a saved winner through the normal judge using the current project inputs."""
    slug = proj['slug']
    fresh = net.project_row(slug)
    current = net._function(fn['name'], slug)
    source = fn['best_source']
    if (current['status'] != 'open' or current['best_source'] != source or
            net._comparison_digest(fresh, current, source, candidates) != digest):
        return False
    agent, _ = net.local_agent('autopilot')
    try:
        net.try_quietly(agent, fresh, current, candidate or source, synchronize=False, exact_only=True)
    except NetworkError:
        return False  # Claim, boundary or input state changed during revalidation.
    return net._function(fn['name'], slug)['status'] == 'matched'


CLOSER = 2  # a profile that scores the saved C at most 1/CLOSER of its own settings' score is worth telling the user


def closer(net, agent, slug, name, profile, before, after):
    """Tell the user, in words on the project page, that `name` comes much closer under another profile though not
    exactly: the exact-only gate (suggest refuses a compiler its C doesn't match with) kept that silent, and a
    library strcmp went from 130 to 10 under -fno-schedule-insns2 with nobody hearing of it. A words-only suggestion
    applies nothing; the same note again is the same suggestion. None when it isn't much closer."""
    from ..network import NetworkError
    if before is None or after is None or after <= 0 or after * CLOSER > before:
        return None
    settings = profile['toolchain'] + ' ' + ' '.join(profile['flags'])
    lead = f'{name} comes closer under {settings}:'
    if any(item.get('status') == 'open' and str(item.get('text', '')).startswith(lead)
           for item in net.cfg(net.project_row(slug)).get('suggestions', [])):
        return None  # (already on the project page: each pass would add it again)
    try:
        said = net.suggest(agent, slug, f'{lead} {before} → {after}, not exact yet. '
                                        'Its C still needs work under those settings before they can apply to it.')
    except NetworkError as error:
        return f'Closer profile not noted: {error}'
    return f'{name} closer under {settings}: {before} → {after}. {said}'

