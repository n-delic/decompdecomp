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
