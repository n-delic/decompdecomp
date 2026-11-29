import types

import pytest

from decompnet.app import maintenance_tasks, similar_phase
from decompnet.network import NetworkError


def job(**fields):
    return types.SimpleNamespace(**fields)


def test_automatic_width_is_unchanged():
    assert similar_phase.donor_width(job(), 100, 8, 7) == 7
    assert similar_phase.donor_width(job(), 3, 8, 7) == 3


def test_requested_workers_override_compile_limit_but_not_targets():
    assert similar_phase.donor_width(job(donor_workers=32), 100, 8, 7) == 32
    assert similar_phase.donor_width(job(donor_workers=32), 10, 8, 7) == 10


def test_maximum_uses_the_deep_lane_width():
    from decompnet.app import deep_throughput

    wanted = deep_throughput.lanes(True)
    assert similar_phase.donor_width(job(donor_maximum=True), 10_000, 8, 7) == wanted
    assert similar_phase.donor_width(job(donor_maximum=True, donor_workers=5), 10_000, 8, 7) == 5


def test_lane_compile_slots():
    assert similar_phase.lane_slots(job(), 6) == 6
    assert similar_phase.lane_slots(job(donor_maximum=True), 6) == 0
    assert similar_phase.lane_slots(job(donor_maximum=True, donor_compile_slots=64), 6) == 64
    assert similar_phase.lane_slots(job(donor_compile_slots=48), 6) == 48


def test_donor_options_validate():
    assert maintenance_tasks.donor_options(0, False) == (0, False, 0)
    assert maintenance_tasks.donor_options(12, True, 96) == (12, True, 96)
    for bad in (-1, 257, "4", True, 1.5):
        with pytest.raises(NetworkError):
            maintenance_tasks.donor_options(bad, False)
        with pytest.raises(NetworkError):
            maintenance_tasks.donor_options(0, False, bad)
    with pytest.raises(NetworkError):
        maintenance_tasks.donor_options(1, "yes")


def test_fanout_runs_trials_at_once_but_keeps_one_function_in_order():
    import threading
    import time

    from decompnet.app.cross_fanout import Fanout, count

    stop = threading.Event()
    run = job(stop=stop, cross_exhaustive=True, donor_workers=4, cross_tried=0)
    active, peak, order, lock = [0], [0], [], threading.Lock()

    def trial(fid, n):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(.05)
        with lock:
            active[0] -= 1
            order.append((fid, n))
        count(run, cross_tried=1)
        return 1 if n == 0 else 0

    with Fanout(run, purpose='test fan-out') as fanout:
        assert fanout.width == 4
        for n in range(3):
            for fid in range(4):
                fanout.submit(fid, lambda fid=fid, n=n: trial(fid, n))
    assert fanout.matched == 4
    assert run.cross_tried == 12
    assert peak[0] > 1
    for fid in range(4):
        assert [n for f, n in order if f == fid] == [0, 1, 2]


def test_fanout_is_inline_for_automatic_passes_and_raises_trial_errors():
    import threading

    from decompnet.app.cross_fanout import Fanout

    automatic = job(stop=threading.Event())
    with Fanout(automatic, purpose='test fan-out') as fanout:
        assert fanout.width == 1
        fanout.submit(1, lambda: threading.current_thread() is threading.main_thread())
    assert fanout.matched == 1

    manual = job(stop=threading.Event(), cross_exhaustive=True, donor_workers=3)

    def broken():
        raise NetworkError('compile failed')
    with pytest.raises(NetworkError):
        with Fanout(manual, purpose='test fan-out') as fanout:
            fanout.submit(1, broken)


def test_fanout_batches_and_flushes_async_db_writes():
    import threading
    from contextlib import contextmanager

    from decompnet.app.cross_fanout import Fanout

    batches = []

    class FakeDB:
        def executemany(self, sql, rows):
            batches.append((sql.split()[2], list(rows)))

    class FakeStore:
        @contextmanager
        def tx(self):
            yield FakeDB()

    store = FakeStore()
    run = job(stop=threading.Event(), cross_exhaustive=True, donor_workers=4)
    with Fanout(run, purpose='test async writes') as fanout:
        for i in range(10):
            fanout.submit(i, lambda i=i: (fanout.record_attempt(
                store, (1, i, 2, i, 'miss', 'why', 0.0), (i, 'h', 1, 0.0, 'why')), 0)[1])
    attempts = [row for table, rows in batches if 'cross_game_attempts' in table for row in rows]
    misses = [row for table, rows in batches if 'twin_misses' in table for row in rows]
    assert len(attempts) == 10
    assert len(misses) == 10
