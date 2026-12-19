"""The compiler comparison judges its profiles in worker processes while the app allows it (app/comparison_pool.py)."""
import threading
from types import SimpleNamespace

import pytest

from decompnet import hosted_judge
from decompnet.app import comparison_pool
from decompnet.app.compiler_profiles import check_profiles


def test_a_workers_reply_becomes_the_in_app_judges_answer():
    assert comparison_pool.answer({'score': 0, 'percent': 100.0, 'detail': 'byte-identical'})[0] is True
    matched, diff, log = comparison_pool.answer({'score': 340, 'percent': 87.5, 'detail': 'x'})
    assert (matched, diff.percent, log) == (False, 87.5, 'x')
    assert comparison_pool.answer({'score': None, 'detail': 'no compile'}) == (False, None, 'no compile')


@pytest.mark.parametrize('reply', [None, {'error': 'boom'}, {'detail': 'no score'}, {'score': 12}])
def test_a_reply_that_cannot_be_used_is_judged_in_the_app_instead(reply):
    assert comparison_pool.answer(reply) is None


def test_the_worker_counts_come_from_the_environment(monkeypatch):
    monkeypatch.setenv('DECOMP_COMPARISON_WORKERS', '3')
    assert comparison_pool.size() == 3
    monkeypatch.setenv('DECOMP_COMPARISON_WORKERS', '0')
    assert comparison_pool.size() == 0
    monkeypatch.delenv('DECOMP_COMPARISON_WORKERS')
    assert 2 <= comparison_pool.size() <= comparison_pool.MAX_WORKERS


def test_leases_share_one_pool_and_the_last_one_ends_it(monkeypatch):
    made = []

    class Fake:
        def __init__(self, count, home=None):
            self.size, self.closed = count, False
            made.append(self)

        def close(self):
            self.closed = True

    monkeypatch.setattr(comparison_pool, 'Pool', Fake)
    monkeypatch.setattr(comparison_pool, '_enabled', True)
    monkeypatch.setenv('DECOMP_COMPARISON_WORKERS', '2')
    with comparison_pool.lease() as first:
        with comparison_pool.lease() as second:
            assert first is second is comparison_pool.current()
        assert not made[0].closed
    assert len(made) == 1 and made[0].closed and comparison_pool.current() is None


def test_without_the_app_enabling_it_there_is_no_pool(monkeypatch):
    monkeypatch.setattr(comparison_pool, '_enabled', False)
    with comparison_pool.lease() as pool:
        assert pool is None and comparison_pool.current() is None


class FakePool:
    size = 3

    def __init__(self, answers):
        self.answers, self.calls, self.lock = answers, [], threading.Lock()

    def judge(self, slug, fn, toolchain, flags, source):
        with self.lock:
            self.calls.append((slug, fn['name'], toolchain, tuple(flags), source))
        return self.answers.get(flags[0])


def test_profiles_go_to_the_pool_in_order_and_a_missed_one_is_judged_in_the_app():
    pool = FakePool({'0': (False, SimpleNamespace(percent=50.0), ''), '1': (True, SimpleNamespace(percent=100.0), ''), '2': None})
    net = SimpleNamespace(_judge_with=lambda proj, fn, tc, flags, source: (False, SimpleNamespace(percent=1.0), 'in-app'))
    profiles = [('cc', (str(i),)) for i in range(5)]
    results = list(check_profiles(net, {'slug': 's'}, {'name': 'f'}, profiles, 'C', lambda: None, pool=pool))
    assert [profile for profile, _ in results] == profiles
    assert [result[0] for _, result in results[:2]] == [False, True]
    assert results[2][1][2] == 'in-app'  # the pool had no answer for it
    assert sorted(call[3] for call in pool.calls) == [(str(i),) for i in range(5)]
    assert all(call[:3] == ('s', 'f', 'cc') and call[4] == 'C' for call in pool.calls)


def test_the_pool_keeps_as_many_profiles_in_flight_as_it_has_workers():
    pool = FakePool({})
    barrier = threading.Barrier(3)

    def judge(self, slug, fn, toolchain, flags, source):
        barrier.wait(timeout=5)  # three in flight at once, or this times out
        return False, SimpleNamespace(percent=1.0), ''

    pool.judge = judge.__get__(pool)
    profiles = [('cc', (str(i),)) for i in range(3)]
    assert len(list(check_profiles(SimpleNamespace(), {'slug': 's'}, {'name': 'f'}, profiles, 'C', lambda: None, pool=pool))) == 3


def test_the_hosted_judge_reports_the_match_percentage(monkeypatch):
    from decompnet.network import Network
    row = {'name': 'f', 'vram': 4096, 'target': b'\x00\x01', 'unit': ''}
    store = SimpleNamespace(all=lambda *a: [row])
    diff = SimpleNamespace(score=250, percent=75.0, rows=None)
    net = SimpleNamespace(cfg=lambda proj: {}, project_store=lambda pid: store,
                          _judge_with=lambda *a, **k: (False, diff, 'log'))
    monkeypatch.setattr(Network, '_project', lambda net, slug: {'id': 1})
    request = {'slug': 's', 'function': {'name': 'f', 'vram': 4096, 'target': '0001'},
               'compiler': {'toolchain': 'cc', 'flags': ['-O2']}, 'source': 'int f(void){return 0;}'}
    assert hosted_judge.judge(net, request)['percent'] == 75.0
    net._judge_with = lambda *a, **k: (True, SimpleNamespace(score=0, percent=100.0, rows=None), '')
    reply = hosted_judge.judge(net, request)
    assert (reply['score'], reply['percent']) == (0, 100.0)
