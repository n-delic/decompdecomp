"""A deep search's proposal workers belong to the pool, not to the threads the executor lends it."""
import threading

from decompnet.app import deep_proposals


class FakeWorker:
    made = []

    def __init__(self):
        self.closed = threading.Event()
        FakeWorker.made.append(self)

    def run(self, request, check):
        return {'choices': [], 'labels': {}}

    def close(self):
        self.closed.set()


def test_requests_from_many_threads_share_the_pools_workers(monkeypatch):
    FakeWorker.made = []
    monkeypatch.setattr(deep_proposals, 'Worker', FakeWorker)
    pool = deep_proposals.Pool(2)
    try:
        for _ in range(20):  # each on a thread of its own, as the executor's lent threads come and go
            thread = threading.Thread(target=pool.work, args=(b'{}', lambda: None))
            thread.start()
            thread.join()
        assert len(FakeWorker.made) == 1
    finally:
        pool.close()
    assert all(worker.closed.is_set() for worker in FakeWorker.made)


def test_idle_workers_close_after_the_idle_timeout_and_new_requests_start_fresh_ones(monkeypatch):
    """A lane whose functions go to the Rust search asks for no proposals: its generators must not stay up for the whole pass."""
    import time
    FakeWorker.made = []
    monkeypatch.setattr(deep_proposals, 'Worker', FakeWorker)
    pool = deep_proposals.Pool(2)
    try:
        pool.work(b'{}', lambda: None)
        assert len(pool.idle) == 1 and pool.reaper is not None  # started on demand, watched once idle
        assert pool.reap_idle(time.monotonic()) == 1  # not yet expired
        assert pool.reap_idle(time.monotonic() + pool.idle_seconds + 1) == 0
        assert FakeWorker.made[0].closed.is_set() and not pool.workers
        pool.work(b'{}', lambda: None)  # throughput unchanged: the next request starts one again
        assert len(FakeWorker.made) == 2
    finally:
        pool.close()
