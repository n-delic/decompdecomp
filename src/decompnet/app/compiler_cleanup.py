"""Consolidate rare ROM compiler profiles only after exact byte verification."""
from __future__ import annotations

import copy
import json
from collections import Counter
from concurrent.futures import as_completed

from .. import toolchains
from ..network import NetworkError
from ..project import compiler_for, function_compiler_key

REPAIR_MAX_SCORE = 200
REPAIR_CANDIDATE_LIMIT = 12
OUTLIER_MAX_GROUP = 5


def profile(config):
    return config['toolchain'], tuple(config.get('flags') or [])


def replace_range(config, start, end, target):
    """Override just this function, retaining the settings on either side."""
    kept = []
    for item in config.get('compiler_ranges', []):
        for low, high in ((item['start'], min(item['end'], start)), (max(item['start'], end), item['end'])):
            if low < high:
                kept.append(dict(item, start=low, end=high))
    if target != profile(config['compiler']):
        kept.append({'start': start, 'end': end, 'toolchain': target[0], 'flags': list(target[1])})
    config['compiler_ranges'] = sorted(kept, key=lambda item: item['start'])


def move_function(config, fn, end, target):
    """Give one function `target`. Its own saved setting wins over any range, so that is what changes
    when it has one (dropped when the range or default underneath already says `target`)."""
    profiles = config.get('function_compilers') or {}
    row = dict(fn)
    offset, address = row.get('rom_offset'), row['vram']
    keys = [function_compiler_key(row), str(offset)] if offset is not None else [
        key for key, value in profiles.items() if value.get('function') == row.get('name')]
    keys = [key for key in keys if key in profiles and profiles[key].get('vram') == address]
    if not keys:
        replace_range(config, address, end, target)
        return
    rest = {key: value for key, value in profiles.items() if key not in keys}
    if profile(compiler_for({**config, 'function_compilers': rest}, address, row)) != target:
        rest[keys[0]] = {**profiles[keys[0]], 'toolchain': target[0], 'flags': list(target[1])}
    config['function_compilers'] = rest


def compact_compiler_config(config, rows):
    """Drop redundant function overrides and merge adjacent ranges without changing any function's compiler.

    - A `function_compilers` entry is dropped when every matching row in `rows` already resolves to the same
      profile via `compiler_ranges` or the project default.
    - Default-matching `compiler_ranges` are dropped.
    - Consecutive `compiler_ranges` with the same profile are merged when either directly adjacent or separated
      only by a gap containing no non-`asm` functions (preserving every `open` and `matched` function's compiler).
    """
    default = profile(config['compiler'])
    # 1. Compact compiler_ranges first so redundant function_compilers see the clean ranges underneath.
    raw_ranges = [dict(r) for r in sorted(config.get('compiler_ranges', []), key=lambda r: r['start'])
                  if profile(r) != default]
    non_asm_vrams = sorted({fn['vram'] for fn in rows if fn.get('vram') is not None and fn.get('status') != 'asm'})
    compact = []
    for item in raw_ranges:
        if compact and profile(compact[-1]) == profile(item):
            gap_lo, gap_hi = compact[-1]['end'], item['start']
            if gap_lo >= gap_hi or not any(gap_lo <= v < gap_hi for v in non_asm_vrams):
                compact[-1]['end'] = max(compact[-1]['end'], item['end'])
                continue
        compact.append(item)
    config['compiler_ranges'] = compact

    # 2. Drop function_compilers entries that duplicate the range/default underneath.
    overrides = config.get('function_compilers')
    if overrides:
        kept = dict(overrides)
        for key, entry in list(overrides.items()):
            vram = entry.get('vram')
            if vram is None:
                continue
            matched_rows = [
                fn for fn in rows
                if fn.get('vram') == vram and (
                    (fn.get('rom_offset') is not None and key in (function_compiler_key(fn), str(fn.get('rom_offset'))))
                    or (fn.get('rom_offset') is None and entry.get('function') == fn.get('name'))
                )
            ]
            if not matched_rows:
                continue
            without = {k: v for k, v in kept.items() if k != key}
            trial = {**config, 'function_compilers': without}
            entry_prof = profile(entry)
            if all(profile(compiler_for(trial, fn['vram'], fn)) == entry_prof for fn in matched_rows):
                kept = without
        config['function_compilers'] = kept


def _neighbour_profiles(rows, current, fn):
    """Return distinct profiles of the nearest non-`asm` neighbours before and after `fn`, most frequent first."""
    vram = fn.get('vram')
    if vram is None:
        return []
    own = current.get(fn['id'])
    before = None
    after = None
    for row in rows:
        if row['id'] == fn['id'] or row.get('status') == 'asm' or row.get('vram') is None:
            continue
        rv = row['vram']
        if rv < vram:
            before = current.get(row['id'])
        elif rv > vram:
            after = current.get(row['id'])
            break
    cands = [p for p in (before, after) if p is not None and p != own]
    if not cands:
        return []
    counts = Counter(cands)
    return [p for p, _ in counts.most_common()]


def _try_local_repair(net, proj, fn, target, diff, check_cancel, limit=REPAIR_CANDIDATE_LIMIT):
    """Try a fast bounded local `decomprepair` pass (zero AI tokens) to match `fn` under `target`.

    Returns `(repaired_source, family, trials)` on an exact byte-identical match, or `(None, '', trials)`.
    """
    if diff is None or not (0 < getattr(diff, 'score', 0) <= REPAIR_MAX_SCORE):
        return None, '', 0
    source = fn.get('matched_source')
    if not source:
        return None, '', 0
    try:
        from decomprepair import registry

        from . import library_registry
    except Exception:
        return None, '', 0
    context = net._context(proj['id'], fn.get('unit')) if hasattr(net, '_context') else None
    header = context['header'] if context else ''
    arch = (proj['arch'] if 'arch' in proj.keys() else None) or 'mips'
    ctx = library_registry.draft_context(
        source=source,
        name=fn['name'],
        header=header,
        arch=arch,
        asm=fn.get('asm') or '',
        flags=target[1],
    )
    seen = {source}
    candidates = []
    for repair in library_registry.runnable('local', arch):
        check_cancel()
        try:
            args = repair.arguments(ctx)
            items = registry.run(repair.module, **args) or []
        except Exception:
            continue
        for family, cand in items:
            if not cand or cand in seen:
                continue
            seen.add(cand)
            candidates.append((family, cand))
            if len(candidates) >= limit:
                break
        if len(candidates) >= limit:
            break
    trials = 0
    for family, cand in candidates:
        check_cancel()
        trials += 1
        try:
            ok, _, _ = net._judge_with(proj, fn, target[0], list(target[1]), cand)
        except (NetworkError, toolchains.ToolchainError, OSError):
            continue
        if ok:
            return cand, family, trials
    return None, '', trials


def _chosen(selected):
    if (not isinstance(selected, dict) or not isinstance(selected.get('toolchain'), str)
            or not isinstance(selected.get('flags'), list) or not all(isinstance(flag, str) for flag in selected['flags'])):
        raise NetworkError('Choose a compiler profile from the current list.')
    return profile(selected)


def _pair(config, counts, source_profile, target_profile):
    """The profile to move matches from and the one to move them to (none given: the project default)."""
    source = _chosen(source_profile)
    target = profile(config['compiler']) if target_profile is None else _chosen(target_profile)
    if source == profile(config['compiler']) or source not in counts:
        raise NetworkError('That non-default compiler profile is no longer in use. Refresh the list.')
    if source == target:
        raise NetworkError('Choose a different compiler profile to compare against.')
    if toolchains.installed(target[0]) is None:
        raise NetworkError('Install the project default compiler before comparing this profile.' if target_profile is None
                           else 'Install the compiler you are comparing against first.')
    return source, target


def compare(net, slug, source_profile, target_profile=None, log=print):
    """Read-only: which of one profile's matches are also byte-identical with another profile."""
    net._rom_only(slug, 'comparing compiler profiles')
    check_cancel = getattr(log, 'check_cancel', lambda: None)
    report = getattr(log, 'progress', lambda value: None)
    report({'phase': 'Reading project metadata'})
    with net.progress.view():
        proj = net._project(slug)
    config = net.cfg(proj)
    store = net.project_store(proj['id'])
    rows = [dict(r) for r in store.all('SELECT * FROM functions WHERE project_id=? AND vram IS NOT NULL ORDER BY vram', proj['id'])]
    addresses = Counter(fn['vram'] for fn in rows)
    current = {fn['id']: profile(compiler_for(config, fn['vram'], fn)) for fn in rows}
    source, target = _pair(config, set(current.values()), source_profile, target_profile)
    group = [fn for fn in rows if current[fn['id']] == source and fn['status'] == 'matched']
    claimed = {r['function_id'] for r in store.all('SELECT function_id FROM claims')}
    state = {'total': len(group), 'checked': 0, 'passed': 0, 'failed': 0, 'matches': [], 'failures': []}

    def publish(phase='Comparing matches'):
        report({**state, 'matches': list(state['matches']), 'failures': list(state['failures']), 'phase': phase})

    def record(name, reason='', category=None):
        state['function'] = name
        state['checked'] += 1
        state['failed' if reason else 'passed'] += 1
        if reason:
            state['failures'].append({'function': name, 'reason': reason, **({'category': category} if category else {})})
        else:
            state['matches'].append(name)
        publish()
        if state['checked'] % 25 == 0 or state['checked'] == state['total']:
            log(f"{state['checked']}/{state['total']} checked: {state['passed']} can move, {state['failed']} cannot.")

    def check(fn):
        check_cancel()
        try:
            ok, diff, _ = net._judge_with(proj, fn, target[0], list(target[1]), fn['matched_source'])
        except (NetworkError, toolchains.ToolchainError, OSError) as error:
            return fn, str(error)[:300]
        return fn, '' if ok else 'Does not compile or compare.' if diff is None else f'Different bytes (score {diff.score}).'

    publish()
    log(f"Comparing {len(group)} matches against {target[0]} {' '.join(target[1])}. No settings will change.")
    with net._pool.group('Compiler profile comparison', slug) as pool:
        pending = []
        try:
            for fn in group:
                if not fn['matched_source']:
                    record(fn['name'], 'No saved C is available.', 'no_source')
                elif addresses[fn['vram']] != 1:
                    record(fn['name'], 'Shares its address with another overlay.', 'overlay')
                elif fn['id'] in claimed:
                    record(fn['name'], 'Claimed right now.', 'busy')
                else:
                    pending.append(pool.submit(check, fn))
            for future in as_completed(pending):
                check_cancel()
                fn, reason = future.result()
                record(fn['name'], reason)
        finally:
            for future in pending:
                future.cancel()
    log('Comparison finished. Settings and matches are unchanged.')
    return state


# Why a function that isn't matched stays on its profile in a cleanup (the count alone used to say "busy or shared-address"
# when most were assembly set aside or still open).
SKIP_REASONS = {
    'asm': 'Set aside as hand-written assembly: no C to recompile under another profile.',
    'open': 'Not matched yet: there is no matched C to recompile.',
}


def cleanup(net, slug, log=print, source_profile=None, target_profile=None, shrink=False, repair=False):
    """Find the fewest compiler profiles that keep every match byte-identical.

    Fewest profiles is a set-cover problem, so this is a greedy search: profiles are tried for
    elimination from the least used up. A profile goes only when *every* function that uses it
    can move to a profile that stays, and each moved match is judged byte for byte on its own C.
    With `shrink=True`, functions that already fit a more-used profile (or default) still move even
    when holdouts keep the source profile alive. With `repair=True`, functions whose verbatim C
    fails with a close score also try a fast bounded local `decomprepair` pass (zero AI tokens)
    before giving up."""
    net._rom_only(slug, 'compiler profile cleanup')
    check_cancel = getattr(log, 'check_cancel', lambda: None)
    # Serialize with drafts and progress imports; read-only UI remains responsive.
    with net.progress.judging(slug):
        proj = net._project(slug)
        config = net.cfg(proj)
        proposed = copy.deepcopy(config)
        rows = [dict(r) for r in net.project_store(proj['id']).all('SELECT * FROM functions WHERE project_id=? AND vram IS NOT NULL ORDER BY vram', proj['id'])]
        addresses = Counter(fn['vram'] for fn in rows)
        starts = sorted(addresses)
        current = {fn['id']: profile(compiler_for(config, fn['vram'], fn)) for fn in rows}
        counts = Counter(current.values())
        default = profile(config['compiler'])
        overrides_before = len(config.get('function_compilers') or {})
        partial = source_profile is not None
        if partial:
            selected, destination = _pair(config, counts, source_profile, target_profile)
            sources = [selected]
            members = sum(1 for fn in rows if current[fn['id']] == selected and fn['status'] == 'matched')
        else:
            sources = sorted((p for p in counts if p != default), key=lambda p: (counts[p], p))
        changed, tested, skipped, proven = [], 0, 0, {}
        repaired_sources: dict[int, str] = {}
        repaired_count = 0
        skipped_ids = set()

        skipped_reasons: dict[int, dict] = {}

        def why_not(fn):
            """The reason a function can't be tried under another profile, or '' when it can."""
            if fn['status'] == 'asm' and (json.loads(fn['meta'] or '{}').get('verified_assembly') or {}).get('kind') == 'sdk':
                return 'SDK library code, set aside: a port replaces it, so there is no C to recompile.'
            if fn['status'] != 'matched':
                return SKIP_REASONS.get(fn['status'], f"Not matched ({fn['status']}): there is no matched C to recompile.")
            if not fn['matched_source']:
                return 'Matched without saved C, so it cannot be recompiled under another profile.'
            if addresses[fn['vram']] != 1:
                return 'Shares its address with a function in another overlay; a range would move both.'
            if net.project_store(proj['id']).one('SELECT 1 FROM claims WHERE function_id=?', fn['id']):
                return 'Claimed by an agent right now.'
            return ''

        def movable(fn):
            reason = why_not(fn)
            if reason and fn['id'] not in skipped_reasons:
                source = current[fn['id']]
                kind = 'SDK' if reason.startswith('SDK') else fn['status']
                skipped_reasons[fn['id']] = {'function': fn['name'], 'status': kind, 'reason': reason,
                                             'profile': f'{source[0]} {" ".join(source[1])}'.strip()}
            return not reason

        def fits(fn, target):
            """Return `(ok, repaired_source, family)`."""
            nonlocal tested
            key = (fn['id'], target)
            if key not in proven:
                check_cancel()
                log(f'{fn["name"]} — {target[0]} {" ".join(target[1])}')
                ok, diff, _ = net._judge_with(proj, fn, target[0], list(target[1]), fn['matched_source'])
                tested += 1
                if ok:
                    proven[key] = (True, None, '')
                elif repair:
                    cand, family, extra = _try_local_repair(net, proj, fn, target, diff, check_cancel)
                    tested += extra
                    if cand is not None:
                        log(f'{fn["name"]} — matched under {target[0]} {" ".join(target[1])} via local repair ({family})')
                        proven[key] = (True, cand, family)
                    else:
                        proven[key] = (False, None, '')
                else:
                    proven[key] = (False, None, '')
            return proven[key]

        def move(fn, target, repaired_src=None, family=''):
            nonlocal repaired_count
            end = min([fn['vram'] + max(1, fn['size'])] + [v for v in starts if v > fn['vram']])
            move_function(proposed, fn, end, target)
            entry = {'function': fn['name'], 'from': list(current[fn['id']]), 'to': list(target)}
            if repaired_src is not None:
                repaired_sources[fn['id']] = repaired_src
                repaired_count += 1
                entry['repaired'] = True
                if family:
                    entry['family'] = family
            changed.append(entry)
            current[fn['id']] = target

        log(f'Looking for the fewest compiler profiles: {len(sources)} non-default profiles to try removing, least used first.')
        for number, source in enumerate(sources, 1):
            check_cancel()
            group = [fn for fn in rows if current[fn['id']] == source]
            if not group:
                continue
            live = Counter(current.values())
            base_targets = [destination] if partial else [default] + sorted(
                (p for p in live if p not in (source, default)), key=lambda p: (-live[p], p))
            base_targets = [t for t in base_targets if toolchains.installed(t[0]) is not None]
            label = f'{source[0]} {" ".join(source[1])}'
            blocked = [fn for fn in group if not movable(fn)]
            skipped_ids.update(fn['id'] for fn in blocked)
            if blocked and not partial and not shrink:
                reasons = Counter(skipped_reasons[fn['id']]['reason'] for fn in blocked)
                log(f'Profile {number}/{len(sources)} ({label}) stays: {len(blocked)} of its {len(group)} functions cannot move: '
                    + '; '.join(f'{n} × {r}' for r, n in reasons.most_common()))
                continue
            plan = []
            holdouts = len(blocked)
            for fn in group:
                if fn in blocked:
                    continue
                if partial:
                    fn_targets = base_targets
                else:
                    neighbours = [p for p in _neighbour_profiles(rows, current, fn) if p in base_targets]
                    fn_targets = neighbours + [t for t in base_targets if t not in neighbours]
                hit = None
                for t in fn_targets:
                    ok, rsrc, fam = fits(fn, t)
                    if ok:
                        hit = (t, rsrc, fam)
                        break
                if hit is None:
                    holdouts += 1
                    if not partial and not shrink:
                        plan = None
                        break
                else:
                    plan.append((fn, hit[0], hit[1], hit[2]))
            if plan is None:
                log(f'Profile {number}/{len(sources)} ({label}) stays: one of its matches needs it.')
                continue
            if not partial and shrink and holdouts > 0:
                # Only move functions toward strictly more-used profiles (or default) when shrinking.
                plan = [item for item in plan if item[1] == default or live[item[1]] > live[source]]
            for fn, target, rsrc, fam in plan:
                move(fn, target, rsrc, fam)
            if plan and holdouts == 0:
                log(f'Profile {number}/{len(sources)} ({label}) removed: {len(plan)} functions moved.')
            elif plan:
                log(f'Profile {number}/{len(sources)} ({label}) shrunk: {len(plan)} functions moved, {holdouts} remain.')
            elif not partial:
                log(f'Profile {number}/{len(sources)} ({label}) stays: {holdouts} holdout(s).')
        skipped = len(skipped_ids)
        check_cancel()
        compact_compiler_config(proposed, rows)
        overrides_after = len(proposed.get('function_compilers') or {})
        config_changed = (
            changed
            or proposed.get('compiler_ranges', []) != config.get('compiler_ranges', [])
            or (proposed.get('function_compilers') or {}) != (config.get('function_compilers') or {})
        )
        if config_changed:
            # Recheck every affected match and reject concurrent changes before the atomic commit.
            net._apply_compiler_config(proj, proposed, log=log, replacement_sources=repaired_sources or None)
            with net.project_store(proj['id']).tx() as db:
                extra = f' ({repaired_count} via local repair)' if repaired_count else ''
                net._event(db, proj['id'], None, 'compiler',
                           f'Compiler cleanup moved {len(changed)} functions{extra} so fewer compiler profiles are needed; all affected matches verified.')
        after = {profile(compiler_for(proposed, fn['vram'], fn)) for fn in rows}
        log(f'Cleanup complete: {len(changed)} functions moved ({repaired_count} repaired); '
            f'{len(counts)} → {len(after)} used profiles; '
            f'{len(config.get("compiler_ranges", []))} → {len(proposed.get("compiler_ranges", []))} ranges; '
            f'{overrides_before} → {overrides_after} overrides.')
        unchanged = (members - len(changed) - skipped if partial else
                     sum(1 for fn in rows if fn['status'] == 'matched' and profile(compiler_for(config, fn['vram'], fn)) != default) - len(changed) - skipped)
        return {
            'changed': changed,
            'repaired': repaired_count,
            'tested': tested,
            'skipped': skipped,
            'skipped_functions': sorted((skipped_reasons[i] for i in skipped_ids), key=lambda r: r['function']),
            'profiles_before': len(counts),
            'profiles_after': len(after),
            'ranges_before': len(config.get('compiler_ranges', [])),
            'ranges_after': len(proposed.get('compiler_ranges', [])),
            'overrides_before': overrides_before,
            'overrides_after': overrides_after,
            'unchanged': max(0, unchanged),
        }


def outliers(net, slug, max_group=OUTLIER_MAX_GROUP):
    """List rare non-default compiler profiles (1..`max_group` functions) with their surrounding neighbours' profile."""
    net._rom_only(slug, 'listing outlier compiler profiles')
    with net.progress.view():
        proj = net._project(slug)
    config = net.cfg(proj)
    store = net.project_store(proj['id'])
    rows = [dict(r) for r in store.all('SELECT id, name, vram, rom_offset, size, status FROM functions WHERE project_id=? AND vram IS NOT NULL ORDER BY vram', proj['id'])]
    addresses = Counter(fn['vram'] for fn in rows)
    current = {fn['id']: profile(compiler_for(config, fn['vram'], fn)) for fn in rows}
    counts = Counter(current.values())
    default = profile(config['compiler'])
    groups = []
    for prof, cnt in sorted(counts.items(), key=lambda item: (item[1], item[0])):
        if prof == default or cnt > max_group:
            continue
        members = [fn for fn in rows if current[fn['id']] == prof]
        items = []
        for fn in members:
            if addresses[fn['vram']] != 1:
                continue
            neighbours = [p for p in _neighbour_profiles(rows, current, fn)
                          if p == default or counts[p] > cnt]
            target = neighbours[0] if neighbours else default
            items.append({
                'name': fn['name'],
                'vram': fn['vram'],
                'status': fn['status'],
                'target': {'toolchain': target[0], 'flags': list(target[1])},
            })
        if items:
            groups.append({
                'profile': {'toolchain': prof[0], 'flags': list(prof[1])},
                'count': len(items),
                'functions': items,
            })
    return {'groups': groups, 'max_group': max_group}


def rematch_outliers(net, slug, source_profile=None, functions=None, log=print):
    """Move selected outlier functions to their surrounding neighbours' profile (or project default)
    and reopen any that no longer match verbatim so agents can rematch them under the real compiler.

    Previous matched C is preserved in `best_source` and rescored under the new profile; a note is
    added to each reopened function explaining why it was reopened."""
    net._rom_only(slug, 'rematching outlier compiler profiles')
    check_cancel = getattr(log, 'check_cancel', lambda: None)
    with net.progress.judging(slug):
        proj = net._project(slug)
        config = net.cfg(proj)
        proposed = copy.deepcopy(config)
        store = net.project_store(proj['id'])
        rows = [dict(r) for r in store.all('SELECT * FROM functions WHERE project_id=? AND vram IS NOT NULL ORDER BY vram', proj['id'])]
        addresses = Counter(fn['vram'] for fn in rows)
        starts = sorted(addresses)
        current = {fn['id']: profile(compiler_for(config, fn['vram'], fn)) for fn in rows}
        counts = Counter(current.values())
        default = profile(config['compiler'])
        claimed = {r['function_id'] for r in store.all('SELECT function_id FROM claims')}

        if source_profile is not None:
            chosen = _chosen(source_profile)
            if chosen == default or chosen not in counts:
                raise NetworkError('That non-default compiler profile is no longer in use. Refresh the list.')
            selected = [fn for fn in rows if current[fn['id']] == chosen]
        elif functions:
            wanted = set(functions)
            selected = [fn for fn in rows if fn['name'] in wanted and current[fn['id']] != default]
        else:
            raise NetworkError('Choose an outlier compiler profile or functions to rematch.')

        moved = []
        skipped = 0
        for fn in selected:
            check_cancel()
            if fn['id'] in claimed or addresses[fn['vram']] != 1 or fn['status'] == 'asm':
                skipped += 1
                continue
            src_prof = current[fn['id']]
            neighbours = [p for p in _neighbour_profiles(rows, current, fn)
                          if (p == default or counts[p] > counts[src_prof]) and toolchains.installed(p[0]) is not None]
            target = neighbours[0] if neighbours else default
            if toolchains.installed(target[0]) is None:
                raise NetworkError(f'Install {target[0]} before moving {fn["name"]}.')
            end = min([fn['vram'] + max(1, fn['size'])] + [v for v in starts if v > fn['vram']])
            move_function(proposed, fn, end, target)
            moved.append((fn, src_prof, target))
            current[fn['id']] = target

        if not moved:
            log('No eligible outlier functions to move.')
            return {'moved': [], 'reopened': [], 'skipped': skipped}

        compact_compiler_config(proposed, rows)
        log(f'Moving {len(moved)} outlier function(s) to their surrounding compiler profile...')
        reopened = net._apply_compiler_config(proj, proposed, reopen=True, log=log)
        reopened_set = set(reopened)
        with store.tx() as db:
            for fn, src_prof, target in moved:
                if fn['name'] in reopened_set:
                    old_label = f'{src_prof[0]} {" ".join(src_prof[1])}'.strip()
                    new_label = f'{target[0]} {" ".join(target[1])}'.strip()
                    db.execute(
                        'INSERT INTO notes(function_id, agent_id, text) VALUES(?, NULL, ?)',
                        (fn['id'], f'Reopened from outlier profile ({old_label}) to rematch under surrounding profile ({new_label}). Previous C is kept in best_source.'),
                    )
            net._event(db, proj['id'], None, 'compiler',
                       f'Moved {len(moved)} outlier function(s) to surrounding compiler profile ({len(reopened)} reopened for rematch).')
        log(f'Done: {len(moved)} moved, {len(reopened)} reopened for rematch, {skipped} skipped.')
        return {
            'moved': [{'function': fn['name'], 'from': list(src), 'to': list(dst)} for fn, src, dst in moved],
            'reopened': reopened,
            'skipped': skipped,
        }
