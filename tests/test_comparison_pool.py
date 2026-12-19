"""The compiler comparison judges its profiles in worker processes while the app allows it (app/comparison_pool.py)."""
import threading
from concurrent.futures import ThreadPoolExecutor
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
    """What check_profiles asks of a pool: submit() returns a future, release() forgets it."""

    def __init__(self, size, answers, gate=None):
        self.size, self.answers, self.gate = size, answers, gate
        self.calls, self.released, self.lock = [], [], threading.Lock()
        self.executor = ThreadPoolExecutor(max_workers=size)

    def submit(self, slug, fn, toolchain, flags, source):
        def run():
            with self.lock:
                self.calls.append((slug, fn['name'], toolchain, tuple(flags), source))
            if self.gate:
                self.gate()
            return self.answers.get(flags[0])
        return self.executor.submit(run)

    def release(self, future):
        future.cancel()
        self.released.append(future)


def test_profiles_go_to_the_pool_in_order_and_a_missed_one_is_judged_in_the_app():
    pool = FakePool(3, {'0': (False, SimpleNamespace(percent=50.0), ''), '1': (True, SimpleNamespace(percent=100.0), ''), '2': None})
    net = SimpleNamespace(_judge_with=lambda proj, fn, tc, flags, source: (False, SimpleNamespace(percent=1.0), 'in-app'))
    profiles = [('cc', (str(i),)) for i in range(5)]
    results = list(check_profiles(net, {'slug': 's'}, {'name': 'f'}, profiles, 'C', lambda: None, pool=pool))
    assert [profile for profile, _ in results] == profiles
    assert [result[0] for _, result in results[:2]] == [False, True]
    assert results[2][1][2] == 'in-app'  # the pool had no answer for it
    assert sorted(call[3] for call in pool.calls) == [(str(i),) for i in range(5)]
    assert all(call[:3] == ('s', 'f', 'cc') and call[4] == 'C' for call in pool.calls)
    assert len(pool.released) == 5


def test_every_profile_is_queued_at_once_and_as_many_as_workers_run_together():
    barrier = threading.Barrier(3)
    pool = FakePool(3, {}, gate=lambda: barrier.wait(timeout=5))  # three at a time, or this times out
    profiles = [('cc', (str(i),)) for i in range(3)]
    net = SimpleNamespace(_judge_with=lambda *a: (False, SimpleNamespace(percent=1.0), 'in-app'))
    assert len(list(check_profiles(net, {'slug': 's'}, {'name': 'f'}, profiles, 'C', lambda: None, pool=pool))) == 3


def test_an_abandoned_function_stops_the_profiles_that_have_not_started():
    release = threading.Event()
    count = []

    def gate():
        count.append(1)
        if len(count) > 1:
            release.wait(5)  # the first profile answers; the second holds the only worker
    pool = FakePool(1, {}, gate=gate)
    net = SimpleNamespace(_judge_with=lambda *a: (False, None, ''))
    checks = check_profiles(net, {'slug': 's'}, {'name': 'f'}, [('cc', (str(i),)) for i in range(20)], 'C', lambda: None, pool=pool)
    next(checks)
    checks.close()
    release.set()
    pool.executor.shutdown(wait=True)
    assert len(pool.calls) <= 3


class Worker:
    asked = []

    def __init__(self, env):
        pass

    def ask(self, request):
        Worker.asked.append(request['compiler']['flags'])
        return {'score': 0 if request['compiler']['flags'] == ['-O2'] else 7, 'percent': 100.0 if request['compiler']['flags'] == ['-O2'] else 90.0}

    def close(self):
        pass


def test_a_profile_prefetched_is_judged_once_and_found_again(monkeypatch):
    monkeypatch.setattr(comparison_pool.judge_pool, 'Worker', Worker)
    Worker.asked = []
    pool = comparison_pool.Pool(2, home='/nowhere')
    fn = {'name': 'f', 'vram': 4096, 'target': b'\x00'}
    try:
        pool.prefetch('s', fn, [('cc', ('-O2',)), ('cc', ('-O1',))], 'C')
        first = pool.submit('s', fn, 'cc', ['-O2'], 'C')
        assert first.result(5)[0] is True and pool.submit('s', fn, 'cc', ('-O1',), 'C').result(5)[1].percent == 90.0
        assert sorted(map(tuple, Worker.asked)) == [('-O1',), ('-O2',)]
        pool.release(first)
        assert pool.submit('s', fn, 'cc', ['-O2'], 'C') is not first  # a released one is judged afresh
    finally:
        pool.close()


def test_rows_are_started_a_few_ahead_of_the_loop_that_reads_them():
    started = []
    seen = []
    for row in comparison_pool.ahead(iter(range(6)), started.append, depth=2):
        seen.append((row, list(started)))
    assert [row for row, _ in seen] == list(range(6))
    assert seen[0] == (0, [0, 1, 2]) and seen[3] == (3, [0, 1, 2, 3, 4, 5]) and started == list(range(6))


def test_a_start_that_fails_does_not_stop_the_rows():
    def start(row):
        raise RuntimeError(row)
    assert list(comparison_pool.ahead(iter(range(4)), start, depth=1)) == [0, 1, 2, 3]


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


def test_saves_are_batched_in_order_and_written_before_the_comparison_ends(monkeypatch):
    from decompnet.app import project_analysis_storage as storage
    written = []
    monkeypatch.setattr(storage, '_write_comparisons', lambda net, rows: written.append([(r[1], r[2], r[3]['v']) for r in rows]))
    net = object()
    with storage.deferred_saves(net):
        result = {'v': 1}
        storage.save_comparison(net, 1, 10, 'd1', result)
        result['v'] = 2  # edited after the save, as the apply step does
        storage.save_comparison(net, 1, 10, 'd2', result)
        assert not written or written[0][0] == (10, 'd1', 1)
    assert [row for batch in written for row in batch] == [(10, 'd1', 1), (10, 'd2', 2)]
    storage.save_comparison(net, 1, 11, 'd3', {'v': 3})  # no comparison running: written at once
    assert written[-1] == [(11, 'd3', 3)]


def test_a_save_that_fails_is_reported_when_the_comparison_ends(monkeypatch):
    from decompnet.app import project_analysis_storage as storage

    def broken(net, rows):
        raise RuntimeError('disk full')
    monkeypatch.setattr(storage, '_write_comparisons', broken)
    net = object()
    with pytest.raises(RuntimeError, match='disk full'):
        with storage.deferred_saves(net):
            storage.save_comparison(net, 1, 10, 'd', {'v': 1})
    assert id(net) not in storage._savers


def test_batched_saves_land_in_the_project_database(tmp_path):
    from decompnet.app import project_analysis_storage as storage
    from decompnet.store import Store
    store = Store(tmp_path / 'p.sqlite3')
    store.conn.execute('CREATE TABLE IF NOT EXISTS compiler_tests(function_id,input_digest,completed_at,result)')
    net = SimpleNamespace(project_store=lambda project: store, store=store)
    with storage.deferred_saves(net):
        for i in range(5):
            storage.save_comparison(net, 1, i, 'd', {'best': i})
    assert sorted(r['function_id'] for r in store.all('SELECT function_id FROM compiler_tests')) == [0, 1, 2, 3, 4]
