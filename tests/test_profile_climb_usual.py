"""A near-match repaired under the profiles matched functions use: from its plain form too, and before the Rust search.

A text drawer of an N64 game stood at 60 for days under KMC GCC, its call short of one argument and two one-shot fences
in it. Under the SN GCC 2.7.2 build 61 of the project's functions use, the saved C was 115 and its plain form 60, and
passthrough_argument on the plain form was exact on the fourth compile. No search tried it: the Rust search's first
moves return before profile_climb.explore, and from the saved C the chain's budget was gone after one step (55)."""
import pytest

from decompnet.app import deep_permuter, profile_climb

from .test_profile_climb_fp_chain import FN, PROJ, Search, setup
from .test_rust_permuter import Log, net  # noqa: F401  (net: the fixture)

OTHER = {'toolchain': 'other', 'flags': ['-O2']}


def usual(monkeypatch, profiles, plain):
    monkeypatch.setattr(profile_climb, 'usual_profiles', lambda *a: [dict(p) for p in profiles])
    monkeypatch.setattr('decompnet.app.profile_probe.plain_form', lambda source, name, header: plain)


def explore(search, own_score=60):
    return profile_climb.explore_usual(search, None, PROJ, FN, 'A', own_score, check=lambda: None)


def test_the_chain_starts_from_the_plain_form_when_it_is_closer(monkeypatch):
    _, probed = setup(monkeypatch, {'P': [('passthrough_argument', 'P1')], 'A': [('noise', 'A1')]})
    usual(monkeypatch, [OTHER], 'P')
    search = Search({'A': 115, 'P': 60, 'P1': 0, 'A1': 55})
    assert explore(search) is True
    assert probed == [('P1', OTHER)]
    assert 'A1' not in [source for _, source in search.judged]


def test_the_saved_c_is_kept_when_its_plain_form_is_no_closer(monkeypatch):
    _, probed = setup(monkeypatch, {'A': [('call_arity', 'A1')], 'P': [('noise', 'P1')]})
    usual(monkeypatch, [OTHER], 'P')
    search = Search({'A': 25, 'P': 25, 'A1': 0})
    assert explore(search) is True
    assert probed == [('A1', OTHER)]


def test_the_plain_form_is_only_judged_under_another_compiler(monkeypatch):
    setup(monkeypatch, {})
    usual(monkeypatch, [{'toolchain': 'sn', 'flags': ['-O1']}], 'P')
    search = Search({'A': 80, 'P': 0})
    assert explore(search) is False
    assert 'P' not in [source for _, source in search.judged]


DEBUG = {'toolchain': 'sn', 'flags': ['-G0', '-O2', '-mfp64', '-g']}


def test_a_target_with_marks_of_g_gets_a_chain_with_it_however_far_the_c_is(monkeypatch):
    # 776 with and without -g; the repairs that make it exact only pay off with it
    _, probed = setup(monkeypatch, {'A': [('branch_orientation', 'B')], 'B': [('frame_gap_scaffold', 'C')]})
    usual(monkeypatch, [OTHER], None)
    monkeypatch.setattr('decompnet.app.debug_pairs.wants_g', lambda asm: True)
    monkeypatch.setattr('decompnet.app.debug_pairs.debug_flags', lambda *a: list(DEBUG['flags']))
    search = Search({'A': 776, 'B': 246, 'C': 0})
    assert explore(search, 776) is True
    assert probed == [('C', DEBUG)]
    assert all(list(flags) == DEBUG['flags'] for flags, _ in search.judged)


def test_no_chain_with_g_where_the_c_scores_worse_with_it(monkeypatch):
    setup(monkeypatch, {'A': [('branch_orientation', 'B')]})
    usual(monkeypatch, [OTHER], None)
    monkeypatch.setattr('decompnet.app.debug_pairs.wants_g', lambda asm: True)
    monkeypatch.setattr('decompnet.app.debug_pairs.debug_flags', lambda *a: list(DEBUG['flags']))
    search = Search({'A': 776, 'B': 0})
    assert explore(search, 700) is False
    assert [source for _, source in search.judged] == ['A']  # (measured once; the usual profiles are a near-match's)


def test_the_units_behind_its_predecessors_are_judged_under_their_profile_first(monkeypatch):
    setup(monkeypatch, {})
    usual(monkeypatch, [OTHER], None)
    monkeypatch.setattr('decompnet.app.predecessor_units.profiled', lambda *a: [('near', OTHER), ('file', OTHER)])
    probed = []
    monkeypatch.setattr('decompnet.app.deep_profiles.probe',
                        lambda search, agent, proj, fn, source, profile: probed.append((source, profile)) or (
                            0 if source == 'file' else None))
    search = Search({'A': 100})
    assert explore(search, 100) is True
    assert probed == [('near', OTHER), ('file', OTHER)] and not search.judged


def test_the_first_moves_share_of_the_time_ends_the_chain_not_the_search(monkeypatch):
    setup(monkeypatch, {})
    usual(monkeypatch, [OTHER], None)
    search = Search({'A': 80})
    search.deadline = 0  # (nothing left: the share is over at once)
    assert profile_climb.explore_usual_first(search, None, PROJ, FN, 'A', 60) is False
    assert any('time share' in line for line in search.logs)


@pytest.mark.parametrize('exact', [False, True])
def test_the_rust_searchs_first_moves_include_the_usual_profiles(net, monkeypatch, exact):  # noqa: F811
    from decompnet.app import deep_profile_sweep, native_profile_judge, profile_probe
    monkeypatch.setattr(net, 'cfg', lambda proj: {'compiler': {'toolchain': 'ido-5.3', 'flags': ['-O2']}})
    monkeypatch.setattr(deep_permuter.Search, '_compiler_preflight', lambda self, proj, fn, state, deadline: {'tested': 0})
    monkeypatch.setattr(deep_profile_sweep, 'run', lambda *a, **k: False)
    monkeypatch.setattr(profile_probe, 'run', lambda *a, **k: False)
    monkeypatch.setattr(native_profile_judge, 'score', lambda net_, fn_, prof, src: fn_['best_score'])
    for name in ('repair_relocated_source', 'better_saved_baseline', 'repair_saved_drafts', 'draft_restart_pass'):
        monkeypatch.setattr(deep_permuter.Search, name, lambda self, a, p, f, s, b: b)
    monkeypatch.setattr(deep_permuter.Search, 'mined_rule_pass', lambda self, a, p, f, b, fk: b)
    asked = []
    monkeypatch.setattr(profile_climb, 'explore_usual',
                        lambda search, agent, proj, fn, source, baseline, *, check: asked.append((fn['name'], baseline)) or exact)
    result = deep_permuter._run(net, 'game', 'f0', 2, 100, Log(), 1, prepass_only=True)
    assert asked == [('f0', net._function('f0', 'game')['best_score'])]
    if exact:  # its suggestion waits for review: the Rust search has nothing left to look for
        assert 'prepass' not in result and result['reason'] == deep_permuter.PROFILE_LEAD
    else:
        assert result['prepass'] is True


FENCED = 'do { a = b; } while (0); c = d;'


def crowd(count):
    """One child of each of `count` families that keeps the fence; the first improves a little."""
    return [(f'family_{k}', f'{FENCED} /* {k} */') for k in range(count)]


def fenced_search(monkeypatch, children, scores, own, profile=OTHER):
    given, probed = setup(monkeypatch, {FENCED: children})
    monkeypatch.setattr('decompnet.project.compiler_for', lambda cfg, vram, fn: {'toolchain': own, 'flags': ['-O2']})
    usual(monkeypatch, [profile], None)
    search = Search({FENCED: 225, f'{FENCED} /* 0 */': 220, **scores}, limit=800)
    found = profile_climb.explore_usual(search, None, PROJ, FN, FENCED, 160, check=lambda: None)
    return found, probed, search, given


def test_children_that_open_a_fence_are_judged_first_under_another_compiler(monkeypatch):
    # an N64 allocator: 160 under its own build, 225 under the one it needed, where opening the fence and moving its
    # statement was exact: 161st in the chain's order there, past what a smaller compile allowance reaches
    children = [*crowd(300), ('fence_open', 'a = b; c = d;'), ('fence_unwrap_slide', 'c = d; a = b;')]
    found, probed, search, given = fenced_search(monkeypatch, children, {'c = d; a = b;': 0, 'a = b; c = d;': 435}, own='sn')
    assert found is True
    assert probed == [('c = d; a = b;', OTHER)]
    assert len(search.judged) == 3  # the saved C and the two that open the fence
    assert len(given) == 1


def test_an_opened_fence_that_is_not_exact_costs_nothing_twice(monkeypatch):
    children = [*crowd(3), ('fence_open', 'a = b; c = d;')]
    found, _, search, _ = fenced_search(monkeypatch, children, {'a = b; c = d;': 435}, own='sn')
    assert found is False
    judged = [source for _, source in search.judged]
    assert judged.count('a = b; c = d;') == 1
    assert search.profile_bests['other -O2'][0] == 220  # the chain went on as before


def test_the_functions_own_compiler_keeps_the_order(monkeypatch):
    children = [*crowd(3), ('fence_open', 'a = b; c = d;')]
    profile = {'toolchain': 'sn', 'flags': ['-O1']}
    _, _, search, _ = fenced_search(monkeypatch, children, {'a = b; c = d;': 435}, own='sn', profile=profile)
    assert search.judged[1][1] == f'{FENCED} /* 0 */'


def test_the_draft_is_repaired_under_the_profile_the_code_points_to(monkeypatch):
    """From the saved C the climb under the right build stalled at 320; the m2c draft, 1490 there, is two repairs from exact."""
    _, probed = setup(monkeypatch, {'D': [('narrow_widening', 'D1')], 'D1': [('named_sum_difference', 'D2')]})
    monkeypatch.setattr('decompnet.app.function_names.canonical_source', lambda fn, source: source)
    search = Search({'A': 320, 'D': 1490, 'D1': 775, 'D2': 0})
    fn = dict(FN, seed='D')
    assert profile_climb.climb_from_draft(search, None, PROJ, fn, FLIPPED_OTHER, 'A', lambda: None) is True
    assert probed == [('D2', FLIPPED_OTHER)]


def test_the_draft_is_left_alone_under_the_functions_own_profile_or_without_one(monkeypatch):
    setup(monkeypatch, {})
    monkeypatch.setattr('decompnet.app.function_names.canonical_source', lambda fn, source: source)
    search = Search({'D': 10})
    own = {'toolchain': 'sn', 'flags': ['-G0', '-O2', '-mfp64']}
    assert profile_climb.climb_from_draft(search, None, PROJ, dict(FN, seed='D'), own, 'A', lambda: None) is False
    assert profile_climb.climb_from_draft(search, None, PROJ, dict(FN, seed=None), OTHER, 'A', lambda: None) is False
    assert profile_climb.climb_from_draft(search, None, PROJ, dict(FN, seed='A'), OTHER, 'A', lambda: None) is False
    assert search.judged == []


FLIPPED_OTHER = {'toolchain': 'other', 'flags': ['-O2']}


def ido_search(monkeypatch, used, own_score):
    _, probed = setup(monkeypatch, {'A': [('batch_count', 'B')], 'B': [('packet', 'C')]})
    usual(monkeypatch, [], None)
    monkeypatch.setattr('decompnet.project.compiler_for', lambda cfg, vram, fn: {'toolchain': 'ido-7.1', 'flags': ['-O2']})
    search = Search({'A': 2040, 'B': 80, 'C': 0}, limit=800)
    monkeypatch.setattr(search.net, 'cfg', lambda proj: {'compiler': {'toolchain': 'ido-7.1', 'flags': ['-O2']}, 'function_compilers': used})
    return explore(search, own_score), probed, search


def test_a_far_draft_gets_a_chain_under_the_other_ido_release(monkeypatch):
    # 2020 under its own 7.1 and 2040 under 5.3, where the library's rules took it to 0
    found, probed, _ = ido_search(monkeypatch, {'0x100': {'toolchain': 'ido-5.3', 'flags': ['-O1']}}, 2020)
    assert found is True
    assert probed == [('C', {'toolchain': 'ido-5.3', 'flags': ['-O2']})]


def test_the_other_ido_release_is_left_alone_where_the_project_never_uses_it(monkeypatch):
    found, _, search = ido_search(monkeypatch, {}, 2020)
    assert found is False and not search.judged
