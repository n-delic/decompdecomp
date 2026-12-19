"""The project page's slow overview reads answer from their last value while a refresh runs off the request's thread,
and opening a project only takes the writer when there is a lease to clear."""
import threading
import time

import pytest

from decompnet.app import view_snapshots
from decompnet.read_cache import ReadPending


def test_latest_builds_once_then_serves_last_answer_while_refreshing(monkeypatch):
    snapshots = view_snapshots.Snapshots()
    gate = threading.Event()
    calls = []

    def build(value):
        def run():
            calls.append(value)
            if value == 'slow':
                gate.wait(5)
            return value
        return run

    assert snapshots.latest('k', 1, build('first')) == 'first'
    assert snapshots.latest('k', 1, build('unused')) == 'first'  # fresh: no rebuild
    started = time.monotonic()
    assert snapshots.latest('k', 2, build('slow'), wait=0.05) == 'first'  # version moved: last answer, not a wait
    assert time.monotonic() - started < 1
    assert snapshots.latest('k', 2, build('second'), wait=0.05) == 'first'  # one refresh at a time
    gate.set()
    for _ in range(100):
        if 'k' not in snapshots.refreshing:
            break
        time.sleep(0.01)
    assert snapshots.latest('k', 2, build('unused')) == 'slow'
    assert calls == ['first', 'slow']


def test_latest_keeps_the_last_answer_when_a_refresh_fails_and_reports_a_first_failure():
    snapshots = view_snapshots.Snapshots()
    assert snapshots.latest('k', 1, lambda: 'kept') == 'kept'

    def broken():
        raise RuntimeError('database busy')
    assert snapshots.latest('k', 2, broken) == 'kept'
    with pytest.raises(RuntimeError):
        snapshots.latest('other', 1, broken)


def test_latest_first_build_that_overruns_is_pending(monkeypatch):
    monkeypatch.setattr(view_snapshots, 'SNAPSHOT_WAIT_SECONDS', 0.05)
    snapshots = view_snapshots.Snapshots()
    gate = threading.Event()
    with pytest.raises(ReadPending):
        snapshots.latest('k', 1, lambda: gate.wait(5) and 'late')
    gate.set()


def test_opening_a_project_with_no_leases_takes_no_writer(tmp_path):
    from decompnet.network import Network
    net = Network(tmp_path / 'decomp.db', project_databases=True)
    try:
        if net._project_files is None:
            pytest.skip('this home keeps projects in the catalog')
        hook = net._project_files.on_open[-1]

        class Store:
            def __init__(self, held):
                self.held, self.writes = held, 0
            def all(self, sql, *args):
                return [{'agent_id': agent} for agent in self.held]
            def tx(self):
                self.writes += 1
                raise AssertionError('no write expected')

        idle = Store([12345])
        hook(idle)
        assert idle.writes == 0
        held = Store([12345, 7])
        with pytest.raises(AssertionError, match='no write expected'):
            hook(held, frozenset({7}))  # a lease of the app's own permuter is still cleared
        assert held.writes == 1
    finally:
        net.store.conn.close()
