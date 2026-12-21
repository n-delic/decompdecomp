"""The compiler comparison's best profile as a lead for drafts under other profiles (app/comparison_leads.py)."""
import json
from types import SimpleNamespace

from decompnet.app import comparison_leads, profile_drafts

KMC = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O2']}
O1 = ['gcc-2.7.2-kmc', ['-G0', '-mips3', '-O1']]


def result(before, best, profile=O1, **more):
    return json.dumps({'before': before, 'best': best, 'profile': profile, 'improved': best > before, 'exact_matches': 0,
                       'tested': 7, **more})


class Store:
    def __init__(self, results, sizes=None):
        self.results, self.sizes = results, sizes or {}

    def one(self, sql, fid):
        assert 'compiler_tests' in sql
        return {'result': self.results[fid]} if fid in self.results else None

    def all(self, sql, *args):
        if 'compiler_tests' in sql:
            assert "status='open'" in sql
            return [{'function_id': fid, 'result': text} for fid, text in self.results.items()]
        return [{'id': fid} for fid in sorted(self.sizes, key=self.sizes.get)]  # (smallest first, as the query orders)


def net(store):
    return SimpleNamespace(project_store=lambda pid: store)


PROJ = {'id': 1}


def fn(fid):
    return {'id': fid, 'name': f'func_{fid}'}


def test_far_c_that_gains_ten_points_under_another_profile_is_a_lead():
    found = comparison_leads.lead(net(Store({1: result(55.0, 81.5)})), PROJ, fn(1), KMC)
    assert found == {'profile': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O1']}, 'before': 55.0,
                     'best': 81.5, 'gain': 26.5}


def test_a_small_gain_is_no_lead():
    # (a draft follows whatever settings its shape suits: under ten points the comparison's best was right half the time)
    assert comparison_leads.lead(net(Store({1: result(70.5, 79.9)})), PROJ, fn(1), KMC) is None


def test_c_that_is_already_close_is_no_lead():
    assert comparison_leads.lead(net(Store({1: result(82.0, 96.0)})), PROJ, fn(1), KMC) is None


def test_an_exact_comparison_is_no_lead():
    assert comparison_leads.lead(net(Store({1: result(55.0, 100.0, exact_matches=1)})), PROJ, fn(1), KMC) is None


def test_the_functions_own_profile_is_no_lead():
    own = {'toolchain': O1[0], 'flags': ' '.join(O1[1])}
    assert comparison_leads.lead(net(Store({1: result(55.0, 81.5)})), PROJ, fn(1), own) is None


def test_no_comparison_or_one_that_cannot_be_read_is_no_lead():
    store = Store({2: 'not json', 3: json.dumps({'improved': True}), 4: json.dumps([1])})
    for fid in (1, 2, 3, 4):
        assert comparison_leads.lead(net(store), PROJ, fn(fid), KMC) is None

    def broken(pid):
        raise RuntimeError('no store')
    assert comparison_leads.lead(SimpleNamespace(project_store=broken), PROJ, fn(1), KMC) is None
    assert comparison_leads.gains(SimpleNamespace(project_store=broken), PROJ) == {}


def test_the_pass_looks_at_functions_with_a_lead_first_the_largest_gain_first(monkeypatch):
    monkeypatch.setattr('decompnet.app.boundary_repairs.blocked', lambda n, p: {5})
    store = Store({3: result(50.0, 62.0), 4: result(40.0, 85.0), 2: result(70.0, 72.0), 5: result(10.0, 90.0)},
                  sizes={1: 4, 2: 8, 3: 12, 4: 16, 5: 20, 6: 24})
    # (4 gains 45 points and 3 gains 12; 2's gain is too small to count; 5 is under a boundary review)
    assert profile_drafts.open_functions(net(store), PROJ) == [4, 3, 1, 2, 6]
