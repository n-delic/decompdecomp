"""A GBA near miss is judged under its other compiler, level and cse setting while the Deep Permuter searches."""
from types import SimpleNamespace

from decompnet.app import agbcc_probes, deep_profile_sweep, deep_profiles

OWN = {'toolchain': 'old_agbcc', 'flags': ['-mthumb-interwork', '-O2']}


def _search(limit=100):
    return SimpleNamespace(tested=0, limit=limit, check=lambda: None)


def test_the_other_compiler_the_lower_level_and_cse_skip_off():
    assert agbcc_probes.profiles(OWN) == [
        {'toolchain': 'agbcc', 'flags': ['-mthumb-interwork', '-O2']},
        {'toolchain': 'old_agbcc', 'flags': ['-mthumb-interwork', '-O1']},
        {'toolchain': 'old_agbcc', 'flags': ['-mthumb-interwork', '-O2', '-fno-cse-skip-blocks']}]
    # old_agbcc refuses agbcc's own switch
    assert agbcc_probes.profiles({'toolchain': 'agbcc', 'flags': '-O2 -fprologue-bugfix'})[0] == {
        'toolchain': 'old_agbcc', 'flags': ['-O2']}
    assert agbcc_probes.profiles({'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}) == []
    assert agbcc_probes.profiles(dict(OWN, cmd='custom')) == []


def test_only_a_near_miss_as_close_as_the_best_is_probed(monkeypatch):
    tried = []

    def probe(search, agent, proj, fn, source, profile):
        tried.append((source, profile['toolchain'], profile['flags'][-1]))
        return 0 if profile['flags'][-1] == '-O1' else None

    monkeypatch.setattr(deep_profiles, 'probe', probe)
    monkeypatch.setattr(deep_profile_sweep, '_ready', lambda tid: True)
    search = _search()

    def child(source, score, best=50):
        return agbcc_probes.probe_child(search, None, {}, {}, OWN, source, score, best)

    assert not child('far', 500, 900) and not child('worse', 55) and not child('exact', 0) and not child('no', None)
    assert tried == []
    assert child('near', 10)  # exact under -O1
    assert [t[1:] for t in tried] == [('agbcc', '-O2'), ('old_agbcc', '-O1')]
    del tried[:]
    assert not child('near', 10) and tried == []  # judged once
    for i in range(40):
        child(f'c{i}', 10)
    assert len(search.agbcc_children) == agbcc_probes.CHILDREN


def test_the_compile_allowance_is_respected(monkeypatch):
    monkeypatch.setattr(deep_profiles, 'probe', lambda *a: (_ for _ in ()).throw(AssertionError('spent')))
    monkeypatch.setattr(deep_profile_sweep, '_ready', lambda tid: True)
    assert not agbcc_probes.probe_child(_search(limit=0), None, {}, {}, OWN, 'x', 10, 50)
