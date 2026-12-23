"""A deep pass that climbs under another compiler profile, when the function's code points to one that fits better.

Other profiles used to be exact-only probes: each candidate was compiled with them, and only an exact match counted.
When the C also has to change, the right profile scores the current C better but every step toward the match is
judged under the function's own settings, where it looks no better, so the search never moved toward it. Three N64
functions whose stack frame is made after their arithmetic were 120-155 points off under their game's compiler and
10 or exact under another installed one at its own flags, with the C unchanged.

After the local repairs, the profiles that compiler_fingerprints ranks best for the function (and its own
compiler's flag variants) are measured on the current C. When one scores strictly better than the function's own
settings, a bounded greedy search runs under it: the same proposals the local repairs use (draft_repairs) and the
library's random rewrites, each judged with the judge's linked verdict under that profile, keeping a best of its own.
A near-match also gets a short best-child chain of the repairs under the profiles its matched neighbours and the
project's other functions use, whether or not the C scores better there as it stands (explore_usual).
An exact result goes through deep_profiles.probe, which rechecks the source/profile pair and suggests the setting:
nothing here changes a function's settings or records a score under its own profile.
"""
from __future__ import annotations

import hashlib
import random
import re
import time
from collections import Counter

PROFILES_MEASURED = 6  # profiles measured on the current C before choosing one to climb under
CLIMB_SHARE = 4  # at most this fraction of the remaining compile allowance (1/4) goes to the climb
CLIMB_MAX = 400  # ... and never more than this many compiles
RANDOM_PER_ROUND = 24  # random rewrites tried after each round of local proposals
CHAIN_SHARE = 2  # a floating-point profile's repair chain may use at most this fraction (1/2) of the climb's compiles
SIBLING_IDO = {'ido-5.3': 'ido-7.1', 'ido-7.1': 'ido-5.3'}
CHAIN_STEPS = 4  # ... in at most this many steps of best-child greedy search
CHAIN_CHILDREN = 100  # ... judging at most this many children a step
USUAL_NEIGHBOUR = 1  # profiles of matched neighbours given a repair chain although the current C scores worse there
USUAL_COMMON = 2  # ... and the project's most used per-function profiles
USUAL_LOOKALIKE = 1  # ... and, before both, the profile of a matched look-alike built otherwise
LOOKALIKE_SIMILARITY = .9  # how alike (find_similar's measure) a matched function must be for its profile to count
USUAL_COMPILES = 2 * CHAIN_CHILDREN  # compiles one such chain may spend
OPENED_FIRST = 24  # children with fewer one-shot fences that a chain under another compiler judges before anything else
ONE_SHOT = re.compile(r'\bwhile\s*\(\s*0\s*\)')
FP_FIRST = ('float_literal', 'double_literal', 'operand_order')  # families whose names say they fix FP constants/operands


def lead(search, agent, proj, fn, source, own_score, *, check=None):
    """(profile, score) to climb under: the measured profile that scores the current C best, when strictly better
    than `own_score` (the function's own settings); else the best-scoring profile whose habits agree with the code
    strictly more than the function's own settings do (compiler_fingerprints), even though the current C, tuned to
    the own settings, scores worse there. None when neither.

    The second case is a library built with scheduling off inside a scheduled game: its saved C (a strcmp) was 130
    off under the game's settings and 890 off with scheduling off, written in the order the scheduler had made, while
    plain C was exact with scheduling off. Only ever climbing toward better scores never went there."""
    from ..project import compiler_for
    from . import compiler_fingerprints, profile_hypotheses, repair_ranking
    check = check or search.check
    cfg = search.net.cfg(proj)
    own = compiler_for(cfg, fn['vram'], fn)
    floor = compiler_fingerprints.own_agreement(proj, fn, own)
    best = closer = None
    ranked = compiler_fingerprints.ranked(search.net, proj, cfg, fn, own, limit=PROFILES_MEASURED)
    if proj['arch'] == 'mips':
        rows = repair_ranking.instruction_rows(repair_ranking.evidence(search.net, fn['id'], getattr(agent, 'id', None)))
        from . import fp_fingerprints
        big_endian = bool(proj['big_endian']) if 'big_endian' in proj.keys() else True
        for flags in (profile_hypotheses.kmc_cse_address_probe(own, rows), profile_hypotheses.kmc_cse_hoist_probe(own, rows),
                      profile_hypotheses.kmc_cse_skip_probe(own, rows),
                      profile_hypotheses.kmc_expensive_probe(own, rows),
                      profile_hypotheses.kmc_strength_reduce_probe(own, rows),
                      fp_fingerprints.probe(own, bytes(fn['target']) if 'target' in fn.keys() and fn['target'] else b'',
                                            rows, big_endian)):
            if not flags:
                continue
            profile = dict(own, flags=flags)
            # Keep the same total profile allowance. This lead has source-diff evidence.
            ranked = [(floor, profile), *((agree, p) for agree, p in ranked
                                          if p['toolchain'] != own['toolchain'] or p['flags'] != flags)][:PROFILES_MEASURED]
    for agree, profile in ranked:
        check()
        if search.tested >= search.limit:
            break
        score = _judge(search, proj, fn, profile, source)
        if score is None:
            continue
        if score == 0:
            return profile, score
        search.log(f"Profile {profile['toolchain']} {' '.join(profile['flags'])} on the current C: score {score}")
        if score < own_score and (best is None or score < best[1]):
            best = (profile, score)
        if floor is not None and agree is not None and agree > floor and (closer is None or score < closer[1]):
            closer = (profile, score)
    # The jump threader off, under the closest profile so far: one KMC state routine was exact under -O1 only with it,
    # its single differing row a branch the threader sent past a later test of the same value.
    lead_profile = best[0] if best else own
    if (proj['arch'] == 'mips' and lead_profile['toolchain'] == 'gcc-2.7.2-kmc'
            and not any(flag in lead_profile['flags'] for flag in ('-fno-thread-jumps', '-fthread-jumps'))
            and search.tested < search.limit):
        check()
        flags = lead_profile['flags']  # (a project's settings may spell them as one string)
        flags = flags.split() if isinstance(flags, str) else list(flags)
        profile = dict(lead_profile, flags=[*flags, '-fno-thread-jumps'])
        score = _judge(search, proj, fn, profile, source)
        if score == 0:
            return profile, score
        if score is not None and score < (best[1] if best else own_score):
            search.log(f"Profile {profile['toolchain']} {' '.join(profile['flags'])} on the current C: score {score}")
            best = (profile, score)
    if search.tested < search.limit:
        check()
        profile = neighbour_profile(search.net, proj, cfg, fn, [own, *(p for _, p in ranked)])
        if profile is not None:
            score = _judge(search, proj, fn, profile, source)
            if score == 0:
                search.log(f"Nearby matches suggested an exact {profile['toolchain']} profile.")
                return profile, score
    if best is None and closer is not None:
        search.log(f"Its code looks built with {closer[0]['toolchain']} {' '.join(closer[0]['flags'])} rather than its "
                   'own settings: climbing under it too, though the current C scores worse there.')
    return best or closer


def neighbour_profile(net, proj, cfg, fn, tested):
    """Try one other profile backed by two exact matches near this function in its unit."""
    from ..project import compiler_for

    if not hasattr(net, 'project_store') or fn['vram'] is None or 'cmd' in cfg['compiler']:
        return None
    vram = fn['vram']
    neighbours = net.project_store(proj['id']).all(
        "SELECT name,rom_offset,vram FROM functions WHERE project_id=? AND unit=? AND status='matched' "
        "AND best_score=0 AND id<>? AND vram BETWEEN ? AND ? ORDER BY ABS(vram - ?), id LIMIT 8",
        proj['id'], fn['unit'], fn['id'], vram-16384, vram+16384, vram,
    )

    def key(profile):
        flags = profile['flags']
        return profile['toolchain'], tuple(flags.split() if isinstance(flags, str) else flags)

    excluded = {key(profile) for profile in tested}
    counts = Counter(key(compiler_for(cfg, row['vram'], row)) for row in neighbours)
    for (toolchain, flags), votes in counts.most_common():
        if votes >= 2 and (toolchain, flags) not in excluded:
            return {'toolchain': toolchain, 'flags': list(flags)}
    return None


def lookalike_profiles(net, proj, cfg, fn, mine) -> list[tuple]:
    """The profiles of the matched functions most like `fn` (at least LOOKALIKE_SIMILARITY), where they differ from
    its own, closest first.

    A sound-command push of an N64 game (KMC GCC 2.7.2, like every neighbour by address) sat at 205 through 29 attempts
    and 106 automatic trials; its 96%-similar look-alike in the same unit was matched under a per-function SN GCC
    2.7.2 profile, and under that profile the push was 35, then exact with one rule. Neither neighbours nor the
    project's common profiles named it."""
    from ..project import compiler_for
    from .profile_probe import key

    if not hasattr(net, 'similar') or 'target' not in fn.keys() or fn['target'] is None:
        return []
    out = []
    for row, alike in net.similar(proj, fn, top=5):
        if row['status'] != 'matched' or alike < LOOKALIKE_SIMILARITY:
            continue
        profile = compiler_for(cfg, row['vram'], row)
        if profile.get('cmd') or not profile.get('toolchain'):
            continue
        if (found := key(profile)) != mine and found not in out:
            out.append(found)
    return out


def usual_profiles(net, proj, cfg, fn, own) -> list[dict]:
    """The profiles other matched functions were built with, other than the function's own: a matched look-alike's
    (lookalike_profiles), the one most of its matched neighbours use (at least two), then the project's most used
    per-function profiles."""
    from .profile_detection import neighbours
    from .profile_probe import COMMON_MIN, key

    mine = key(own)
    try:
        alike = lookalike_profiles(net, proj, cfg, fn, mine)[:USUAL_LOOKALIKE]
    except Exception:  # noqa: BLE001 - one more lead: without the project's code index there is none
        alike = []
    votes, _ = neighbours(net, proj, cfg, fn)
    near = [k for k, n in votes.most_common() if n >= 2 and k != mine and k not in alike][:USUAL_NEIGHBOUR]
    used = Counter(key(p) for p in (cfg.get('function_compilers') or {}).values() if p.get('toolchain'))
    common = [k for k, n in used.most_common()
              if n >= COMMON_MIN and k != mine and k not in near and k not in alike][:USUAL_COMMON]
    return [{'toolchain': toolchain, 'flags': list(flags)} for toolchain, flags in alike + near + common]


def sibling_ido(cfg, own) -> dict | None:
    """The other IDO release at the function's own flags, when the project builds anything with it: 5.3 for 7.1, 7.1 for 5.3."""
    from .profile_probe import key
    toolchain, flags = key(own)
    sibling = SIBLING_IDO.get(toolchain)
    used = [cfg.get('compiler') or {}, *(cfg.get('compiler_ranges') or []), *(cfg.get('function_compilers') or {}).values()]
    if sibling is None or not any(p.get('toolchain') == sibling for p in used):
        return None
    return {'toolchain': sibling, 'flags': list(flags)}


def explore_usual(search, agent, proj, fn, source, own_score, *, check) -> bool:
    """A short repair chain of a near-match under each of the profiles matched functions use, even where the C as it
    stands scores worse than under its own. True when one was exact (handed to deep_profiles.probe).

    A random-range helper of an N64 game was 15 under the project's KMC GCC and 25 under the SN profile most of its
    matched functions use, so no climb ever went there: exact there two repairs later (callee_arity_trim 15, then
    default_into_then 0), while the same two under KMC stopped at a reload register no C can choose.

    The chain starts from the closer of the saved C and its plain form (profile_probe.plain_form) under another
    compiler: a text drawer of an N64 game was 115 under the profile it needed, 60 with its fences opened there. From
    the first the whole budget went on one step (passthrough_argument, 55); from the second that same repair was
    exact on the fourth compile.

    A target with a mark of `-g` (debug_pairs.wants_g) gets a chain under the function's own settings with -g first,
    however far off the C is, unless it scores worse there: -g alone can change nothing (776 with and without it on one
    N64 function) and be what three ordinary repairs need to be exact.

    A function built with one IDO release gets a chain under the other, however far off the C is (sibling_ido): the two differ in
    ways that no draft shows until its loops are right. An N64 triangle-strip sender's draft was 2020 under 7.1 and 2040
    under 5.3, and four library rules took it to 0 there and to 1605 under 7.1; it stayed open for 44 attempts.

    Before them, a target ending in the dead epilogue of an infinite loop is judged once behind its matched predecessors
    under the profile those were matched with, when it isn't the function's own (predecessor_units.profiled)."""
    from ..project import compiler_for
    from . import debug_pairs, deep_profiles, predecessor_units, profile_probe
    from .profile_detection import NEAR_MAX

    if not own_score:
        return False
    try:
        cfg = search.net.cfg(proj)
        own = compiler_for(cfg, fn['vram'], fn)
        if own.get('cmd'):
            return False
        units = predecessor_units.profiled(search.net, proj, fn, source, dict(fn).get('asm'))
        flags = debug_pairs.debug_flags(search.net, own) if debug_pairs.wants_g(dict(fn).get('asm')) else None
        debug = {'toolchain': own['toolchain'], 'flags': flags} if flags else None
        profiles = [debug] if debug else []
        if own_score <= NEAR_MAX:
            profiles += [p for p in usual_profiles(search.net, proj, cfg, fn, own) if p != debug]
        sibling = sibling_ido(cfg, own)
        if sibling in profiles:
            profiles.remove(sibling)  # (once, without the near-match's limit)
        if sibling:
            profiles.append(sibling)
        header = search.net._context(proj['id'], fn['unit'])['header'] if profiles else ''
    except Exception:  # noqa: BLE001 - this is one more lead: without the project's records there is none
        return False
    for text, profile in units:
        check()
        if search.tested >= search.limit:
            break
        if deep_profiles.probe(search, agent, proj, fn, text, profile) == 0:
            return True
    plain = profile_probe.plain_form(source, fn['name'], header) if profiles else None
    for profile in profiles:
        check()
        key = profile['toolchain'] + ' ' + ' '.join(profile['flags'])
        budget = min(USUAL_COMPILES, max(0, search.limit - search.tested) // CLIMB_SHARE)
        if budget <= 0:
            break
        if key in search.profile_bests:
            continue  # (the climb already searched under it)
        start, score = source, _judge(search, proj, fn, profile, source)
        if score != 0 and plain and profile['toolchain'] != own['toolchain'] and search.tested < search.limit:
            check()
            opened = _judge(search, proj, fn, profile, plain)
            if opened is not None and (score is None or opened < score):
                start, score = plain, opened
        if score is None or profile is not sibling and score > (own_score if profile is debug else NEAR_MAX):
            continue
        best_source, best = start, score
        if score:
            search.log(f'Repair chain under {key}, '
                       f"{'whose marks the target shows' if profile is debug else 'the other IDO release' if profile is sibling else 'which matched functions use'}, from score {score}.")
            best_source, best, _ = repair_chain(search, agent, proj, fn, start, score, profile, budget, check,
                                                header, key,
                                                opened_first=profile['toolchain'] != own['toolchain'])
        search.profile_bests[key] = (best, best_source)
        if best == 0:
            deep_profiles.probe(search, agent, proj, fn, best_source, profile)
            return True
    return False


def explore_usual_first(search, agent, proj, fn, source, baseline) -> bool:
    """`explore_usual` as one of the first moves of a search the Rust engine takes over, in a quarter of the remaining
    time. The Rust search takes over before the Python passes that hold `explore`, so until this ran here no near-match was
    repaired under the profiles the project's matched functions use."""
    now = time.monotonic()
    deadline = now + max(0, search.deadline - now) / CLIMB_SHARE

    def check():
        search.check()
        if time.monotonic() >= deadline:
            raise _ProfileTimeElapsed

    try:
        return explore_usual(search, agent, proj, fn, source, baseline, check=check)
    except _ProfileTimeElapsed:
        search.log('Alternate compiler profile time share reached; continuing with the current settings.')
        return False


def _judge(search, proj, fn, profile, source, *, require_clean=False):
    from ..network import NetworkError
    from ..toolchains import ToolchainError
    search.tested += 1
    search.report()
    if not require_clean:  # (a miss scored in Rust when the Rust search takes fn; link problems are the app judge's to report)
        from . import native_profile_judge
        if (native := native_profile_judge.score(search.net, fn, profile, source)) is not None:
            return native
    try:
        exact, diff, problems = search.net._judge_with(proj, fn, profile['toolchain'], profile['flags'], source)
    except (ToolchainError, NetworkError):
        return None  # (a profile this machine can't run, e.g. one needing a runner not prepared: skipped)
    if diff is None or (require_clean and problems):
        return None
    return 0 if exact else max(1, diff.score)


def proposal_options(search, proj, fn, source, header):
    """What the repair families are given besides the source: the jump tables, the callees' matched C, the opening
    scope and the words of the function's float constants, as the Deep Permuter's local lane and prove_chain give them.

    The climb used to give the families the header alone: float_literal_global and double_literal_global need the words
    (the value the C cannot show), so a climb under a floating-point profile never proposed the literal that, with the
    profile, made four N64 functions exact (a replay from their saved bests under -mfp32 stalled at 10 and 40 with
    no literal proposed; with the words the same families reached 0). A search with no project store (a fake, a
    fork project) gets the header alone."""
    options = dict(limit=None, header=header)
    try:
        net = search.net
        if net.fork_slug(proj['slug']):
            return options
        from . import draft_repairs, float_literal_words, switch_tables
        found = dict(tables=switch_tables.read(net, proj, fn),
                     callees=draft_repairs.capture_followup_repairs.callee_evidence(net, proj, fn, source),
                     entry_scope=draft_repairs.promoted_entry_repairs.scope(net, proj, fn),
                     words=float_literal_words.read(net, proj, fn))
    except Exception:  # noqa: BLE001 - context only widens the proposals: without it the climb goes on as before
        return options
    return {**options, **found}


def fp_variant(search, proj, fn, profile) -> bool:
    """True when `profile` is the function's own settings with only the floating-point register model flipped."""
    try:
        from ..project import compiler_for
        from .fp_fingerprints import is_fp_variant
        own = compiler_for(search.net.cfg(proj), fn['vram'], fn)
        return own['toolchain'] == profile['toolchain'] and is_fp_variant(own['flags'], profile['flags'])
    except Exception:  # noqa: BLE001 - not knowing the function's settings is not being an FP variant
        return False


def level_variant(search, proj, fn, profile) -> bool:
    """True when `profile` is the function's own settings at another -O level."""
    try:
        from ..arch.mips_profile_evidence import words_of
        from ..project import compiler_for
        from . import opt_levels
        own = compiler_for(search.net.cfg(proj), fn['vram'], fn)
        if own['toolchain'] != profile['toolchain']:
            return False
        row = dict(fn)
        words = words_of(bytes(row.get('target') or b''), bool(dict(proj).get('big_endian', True)))
        shown = opt_levels.ido_isa(own['toolchain'], own['flags'], words)
        return list(profile['flags']) in [*([shown] if shown else []), *opt_levels.variants(own['toolchain'], shown or own['flags'])]
    except Exception:  # noqa: BLE001 - not knowing the function's settings is not being a level variant
        return False


def interleave_by_family(options: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Round-robin `(family, child)` across distinct families (preserving first-seen family order and within-family
    order) so one high-volume family cannot consume the whole climb allowance before 1-child families are judged."""
    buckets: dict[str, list[tuple[str, str]]] = {}
    for family, child in options:
        buckets.setdefault(family, []).append((family, child))
    out: list[tuple[str, str]] = []
    round_idx = 0
    while True:
        added = False
        for items in buckets.values():
            if round_idx < len(items):
                out.append(items[round_idx])
                added = True
        if not added:
            break
        round_idx += 1
    return out


def _fp_first(options):
    """[(family, child)] with the FP-constant and operand families first and each tier interleaved round-robin across
    families: a step judges them in batches until one improves, and a 1-child structural family must not sit behind a
    thousand children of one broad family."""
    fp = [item for item in options if any(word in item[0] for word in FP_FIRST)]
    rest = [item for item in options if not any(word in item[0] for word in FP_FIRST)]
    return interleave_by_family(fp) + interleave_by_family(rest)


def _proposals(search, args, options, check):
    """Proposals for `repair_chain` / `climb`: answered directly by `rust-deep-lanes` when available so an
    alternate-profile climb during `prepass_only` never spawns `py-deep-proposals` Python workers; otherwise
    falls back to the compile pool's proposal pool or in-process `draft_repairs.variants`."""
    from . import draft_repairs, rust_generate
    if (rust := rust_generate.draft_proposals(args, options, check)) is not None:
        return rust
    pool = getattr(search, 'compile_pool', None)
    if pool is not None:
        texts, labels, _ = pool.proposal_pool().generate(args, options, check)
        return texts, labels
    labels = {}
    try:
        texts = draft_repairs.variants(*args, labels, **options)
    except Exception:  # noqa: BLE001 - a family's bug on an edited source must not end the search
        texts = []
    return texts, labels


def opened_children(source, options):
    """The (family, child) pairs of `options` with fewer `do { } while (0)` fences than `source`, each child once."""
    fences = len(ONE_SHOT.findall(source))
    opened = {}
    for family, child in options if fences else ():
        if len(ONE_SHOT.findall(child)) < fences:
            opened.setdefault(child, family)
    return [(family, child) for child, family in opened.items()]


def repair_chain(search, agent, proj, fn, source, score, profile, budget, check, header, key, *, opened_first=False):
    """Best-child greedy chain of the registered repair families, judged under `profile` (the flipped floating-point
    profile): what prove_chain does from a saved best, inside the climb. A match under the flipped profile alone is
    what profile_detection records; this is for the functions whose source also needs a repair there (float literals
    written inline, a commutative swap) which neither the profile nor the repair reaches alone: four N64 functions
    of one game were 70, 75 and 60 under -mfp64, 45, 40 and 30 under -mfp32 and exact under -mfp32 with the repair.

    `opened_first` (the profile is another compiler's): the source's children with a one-shot fence opened are judged
    before the chain. A search put the fences there for the own compiler, and opening one alone is often worse, so only a
    child that opens it and makes its partner edit is exact. An N64 allocator's (fence_unwrap_slide, 225 -> 0) came
    161st of the chain's children, close to the end of its budget; judged first it is exact on the 14th compile.

    Each step judges the children (in batches of CHAIN_CHILDREN, FP families first) and keeps the best one that beats the
    current score, up to CHAIN_STEPS steps and `budget` compiles. Returns (best source, best score, compiles spent).
    The profile is only the judging profile of this search: nothing here changes the function's settings."""
    from . import repair_asm
    from .prove_chain import chain
    spent = [0]
    known = {source: score}
    args_for = lambda text: (text, fn['name'], proj['arch'],  # noqa: E731
                             repair_asm.current(search.net, proj, fn['asm'] or '', text), profile['flags'])

    generated = {}

    def generate(text):
        if text not in generated:
            options = proposal_options(search, proj, fn, text, header)
            texts, labels = _proposals(search, args_for(text), options, check)
            generated[text] = _fp_first([(labels.get(child, 'unlabelled'), child) for child in texts])
        return generated[text]

    def judge(sources):
        scores, done = [], False
        from . import native_profile_judge
        # the children the budget allows, judged at once; the loop below walks them in order and stops at the first exact, as before
        native_profile_judge.prefetch(search.net, fn, [(profile, text) for text in sources[:max(0, budget - spent[0])] if text not in known])
        for text in sources:
            if text in known:
                scores.append(known[text])
                continue
            if done or spent[0] >= budget or search.tested >= search.limit:
                scores.append(None)
                continue
            check()
            spent[0] += 1
            known[text] = result = _judge(search, proj, fn, profile, text)
            scores.append(result)
            done = result == 0  # (an exact child ends the step: the rest need no compile)
        return scores

    def limit():
        check()
        if spent[0] >= budget:
            raise TimeoutError  # (chain's own signal for "out of time": its budget is compiles here)

    if opened_first:
        # (their scores stay in `known`: the chain below judges none of them twice)
        opened = opened_children(source, generate(source))[:OPENED_FIRST]
        if 0 in (scores := judge([child for _, child in opened])):
            family, exact = opened[scores.index(0)]
            search.log(f'Under {key}: 0 ({family}; a fence opened)')
            return exact, 0, spent[0]

    batch_size = min(budget, max(CHAIN_CHILDREN, 160)) if budget > CHAIN_CHILDREN else max(1, budget)
    final, best, taken, notes = chain(source, generate, judge, None, CHAIN_STEPS, batch_size, limit)
    for family, result, scored, offered in taken:
        search.log(f'Under {key}: {result} ({family}; {scored} of {offered} children judged)')
    return final, best if best is not None else score, spent[0]


def climb(search, agent, proj, fn, source, profile, score, seed=0, *, require_clean=False, check=None, chain=False):
    """Greedy search under `profile` from `source` (scoring `score` there). 0 when an exact pair was found and handed
    to deep_profiles.probe; else the best score reached under the profile (its C kept in search.profile_bests).
    `chain`: a best-child repair chain first, as a flipped floating-point profile or another -O level always gets."""
    from decomprepair.permuter import mutate

    from . import deep_profiles, repair_asm
    check = check or search.check
    if score == 0:
        # (the current C already matches under it: recheck and suggest the pair the ordinary way)
        search.profile_bests[profile['toolchain'] + ' ' + ' '.join(profile['flags'])] = (0, source)
        deep_profiles.probe(search, agent, proj, fn, source, profile)
        return 0
    budget = min(CLIMB_MAX, max(0, (search.limit - search.tested) // CLIMB_SHARE))
    if budget <= 0:
        return score
    header = search.net._context(proj['id'], fn['unit'])['header']
    key = profile['toolchain'] + ' ' + ' '.join(profile['flags'])
    search.log(f'Climbing under {key} from score {score} (at most {budget} compiles).')
    rng = random.Random(f"{fn['id']}-{key}-{seed}")
    seen = {hashlib.sha256(source.encode()).hexdigest()}
    best_source, best = source, score
    spent = 0
    if chain or fp_variant(search, proj, fn, profile) or level_variant(search, proj, fn, profile):
        # (the flipped floating-point profile, or another -O level: the source may need a repair under it too: a
        # best-child chain first)
        best_source, best, spent = repair_chain(search, agent, proj, fn, source, score, profile,
                                                max(1, budget // CHAIN_SHARE), check, header, key)
        seen.add(hashlib.sha256(best_source.encode()).hexdigest())
        if best == 0:
            search.profile_bests[key] = (0, best_source)
            deep_profiles.probe(search, agent, proj, fn, best_source, profile)
            return 0
    while spent < budget:
        improved = False
        args = (best_source, fn['name'], proj['arch'], repair_asm.current(search.net, proj, fn['asm'] or '', best_source),
                profile['flags'])
        options = proposal_options(search, proj, fn, best_source, header)
        proposals, labels = _proposals(search, args, options, check)
        proposals = [child for _, child in _fp_first(
            [(labels.get(child, f'unlabelled_{idx}'), child) for idx, child in enumerate(proposals)]
        )]
        for _ in range(RANDOM_PER_ROUND):
            text = mutate(best_source, rng, header=header)
            if text:
                proposals.append(text)
        for text in proposals:
            digest = hashlib.sha256(text.encode()).hexdigest()
            if digest in seen:
                continue
            seen.add(digest)
            if spent >= budget or search.tested >= search.limit:
                break
            check()
            spent += 1
            candidate = _judge(search, proj, fn, profile, text, require_clean=require_clean)
            if candidate is None or candidate >= best:
                continue
            best_source, best = text, candidate
            improved = True
            search.log(f'Under {key}: {candidate}' + (f" ({labels.get(text)})" if labels.get(text) else ''))
            if candidate == 0:
                # (the exact pair is rechecked and suggested the ordinary way; never applied here)
                search.profile_bests[key] = (0, best_source)
                deep_profiles.probe(search, agent, proj, fn, best_source, profile)
                return 0
            break
        if not improved:
            break
    search.profile_bests[key] = (best, best_source)
    search.log(f'Under {key}: best {best} after {spent} compiles.')
    from .matching_preflight import closer
    if note := closer(search.net, agent, proj['slug'], fn['name'], profile,
                       fn['best_score'] if 'best_score' in fn.keys() else None, best):
        search.log(note)
    return best


def climb_from_draft(search, agent, proj, fn, profile, current, check) -> bool:
    """The m2c draft, repaired under `profile` by the best-child chain, when `profile` is another compiler's than the
    function's own. True when it was exact (handed to deep_profiles.probe).

    The saved C is tuned to the function's own compiler, and the profile the code's habits point to can score it far
    worse than the draft: one function was 320 under the right build from its saved C (another program, no repair made
    it exact) and 1490 from its draft, which two library repairs (narrow_widening, named_sum_difference) made exact. The
    first-improvement climb never reached it; the chain always starts from the draft here. A best the first climb kept for
    the profile stays when it is closer."""
    from ..project import compiler_for
    seed = fn['seed'] if 'seed' in fn.keys() else None
    if not seed or search.tested >= search.limit:
        return False
    try:
        from .function_names import canonical_source
        own = compiler_for(search.net.cfg(proj), fn['vram'], fn)
        draft = canonical_source(fn, seed)
    except Exception:  # noqa: BLE001 - one more lead: without the project's records there is none
        return False
    flags = lambda f: tuple(f.split() if isinstance(f, str) else f)  # noqa: E731
    if not draft or draft == current or (own['toolchain'] == profile['toolchain'] and flags(own['flags']) == flags(profile['flags'])):
        return False
    check()
    score = _judge(search, proj, fn, profile, draft)
    if score is None:
        return False
    key = profile['toolchain'] + ' ' + ' '.join(profile['flags'])
    kept = search.profile_bests.get(key)
    search.log(f'Its machine draft under {key}: score {score}; repairing it there.')
    result = climb(search, agent, proj, fn, draft, profile, score, seed=1, check=check, chain=True)
    if kept is not None and kept[0] <= search.profile_bests.get(key, (result,))[0]:
        search.profile_bests[key] = kept
    return result == 0


class _ProfileTimeElapsed(Exception):
    """The alternate-profile window ended while time remains for the main search."""


def explore_level(search, agent, proj, fn, leads) -> bool:
    """Repair under the -O level the profile probe found clearly closer: `leads` is [(profile, C, its score there)],
    one level, closest text first. Within the same share of the pass's time as `explore`; True when one was exact.
    The profile may be another compiler's (profile_probe.CLIMB_FAMILIES), which gets the repair chain as a level does."""
    now = time.monotonic()
    deadline = now + max(0, search.deadline - now) / CLIMB_SHARE

    def check():
        search.check()
        if time.monotonic() >= deadline:
            raise _ProfileTimeElapsed

    try:
        for profile, source, score in leads:
            check()
            if climb(search, agent, proj, fn, source, profile, score, check=check, chain=True) == 0:
                return True
    except _ProfileTimeElapsed:
        search.log('Optimisation level time share reached; continuing with the current settings.')
    return False


def kept_attempt_lead(search, proj, fn, *, check=None):
    """`(profile, source, score)` from a closer other-profile attempt already recorded for `fn` (`profile_attempts`),
    re-judged on current build inputs; None when none exists or it cannot be judged."""
    if search.tested >= search.limit:
        return None
    try:
        from . import profile_attempts
        net = getattr(search, 'net', None)
        if net is None or not hasattr(net, 'project_store'):
            return None
        kept = profile_attempts.closer(net, proj, fn)
    except Exception:  # noqa: BLE001 - optional stored diagnostic lead; unit stubs may have no SQLite tables
        return None
    if not kept or not kept.get('source') or not kept.get('toolchain'):
        return None
    if check is not None:
        check()
    flags = kept['flags']
    profile = {'toolchain': kept['toolchain'], 'flags': flags.split() if isinstance(flags, str) else list(flags)}
    score = _judge(search, proj, fn, profile, kept['source'])
    if score is None:
        return None
    return profile, kept['source'], score


def explore(search, agent, proj, fn, baseline, clean_profile=None):
    """Give alternate profiles a quarter of the remaining time and return whether one matched."""
    now = time.monotonic()
    deadline = now + max(0, search.deadline - now) / CLIMB_SHARE

    def check():
        search.check()
        if time.monotonic() >= deadline:
            raise _ProfileTimeElapsed

    try:
        check()
        if clean_profile:
            source = clean_profile['source']
            profile = {key: clean_profile[key] for key in ('toolchain', 'flags')}
            found = profile, clean_profile['score']
        else:
            source = fn['best_source']
            kept = kept_attempt_lead(search, proj, fn, check=check)
            if kept is not None and kept[2] == 0:
                search.check()
                return climb(search, agent, proj, fn, kept[1], kept[0], 0, check=check) == 0
            from .profile_detection import detected, settings
            # (the profile compiler detection found for this C, already measured on it: climbed under first)
            if (finding := detected(getattr(search, 'net', None), proj, fn)) is not None:
                search.log(f"Climbing under the detected compiler profile {settings(finding['profile'])}.")
                found = finding['profile'], finding['score']
            else:
                found = lead(search, agent, proj, fn, source, baseline, check=check)
            if kept is not None and kept[2] < baseline and (found is None or kept[2] < found[1]):
                source = kept[1]
                found = kept[0], kept[2]
                search.log(
                    f"Climbing from closer saved profile attempt ({kept[0]['toolchain']} "
                    f"{' '.join(kept[0]['flags'])}: score {kept[2]})."
                )
        if found is not None:
            if found[1] == 0:
                search.check()
            else:
                check()
            if climb(search, agent, proj, fn, source, *found, require_clean=bool(clean_profile), check=check) == 0:
                return True
            if not clean_profile and climb_from_draft(search, agent, proj, fn, found[0], source, check):
                return True
        if not clean_profile:
            return explore_usual(search, agent, proj, fn, source, baseline, check=check)
    except _ProfileTimeElapsed:
        search.log('Alternate compiler profile time share reached; continuing with the current settings.')
    return False
