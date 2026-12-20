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


def test_map_peer_revision_and_project_list_answer_from_their_last_peek(monkeypatch):
    """The function map's peer revision and the sidebar's project summaries peek every project; once one answer
    is kept, a slow peek no longer holds the request."""
    from types import SimpleNamespace

    from decompnet.app import view_snapshots as vs
    gate = threading.Event()
    calls = []

    def slow_peer_revision(net):
        calls.append(1)
        if len(calls) > 1:
            gate.wait(5)
        return ('rev', len(calls))
    monkeypatch.setattr(vs, 'peer_revision', slow_peer_revision)
    monkeypatch.setattr(vs, 'PEER_REVISION_SECONDS', 0)
    net = SimpleNamespace(_project_files=object(), store=SimpleNamespace(_local=SimpleNamespace()))
    assert vs.current_peer_revision(net) == ('rev', 1)
    started = time.monotonic()
    assert vs.current_peer_revision(net) == ('rev', 1)  # expired: the slow peek runs off the request
    assert time.monotonic() - started < 2
    assert len(calls) == 2
    gate.set()


def test_project_list_summaries_are_kept_between_polls():
    from decompnet.app.engine import gui
    peeks = []

    stamps = {1: 'unchanged'}

    class Fake:
        _project_files = type('F', (), {'stamp_of': lambda self, pid: stamps[pid]})()
        store = type('S', (), {'_local': threading.local(),
                               'all': lambda self, sql: [{'id': 1, 'slug': 'a', 'name': 'A'}]})()
        summary_batch = gui.GuiMixin.summary_batch if hasattr(gui, 'GuiMixin') else None

        def peek_project(self, pid, sql, *args):
            peeks.append(pid)
            return {'id': pid, 'slug': 'a', 'name': 'A'}
    if Fake.summary_batch is None:
        pytest.skip('summary_batch lives elsewhere')
    net = Fake()
    for _ in range(3):
        with net.summary_batch() as rows:
            assert rows == [{'id': 1, 'slug': 'a', 'name': 'A'}]
            rows[0]['name'] = 'changed by a caller'
    assert peeks == [1]  # kept while the files are unchanged, and a caller's edit never reaches the kept copy
    stamps[1] = 'committed'
    with net.summary_batch() as rows:
        assert rows[0]['name'] == 'A'
    assert peeks == [1, 1]  # a commit is read again


def test_latest_first_wait_gives_up_early_and_keeps_building():
    snapshots = view_snapshots.Snapshots()
    gate = threading.Event()
    started = time.monotonic()
    with pytest.raises(ReadPending):
        snapshots.latest('k', 1, lambda: gate.wait(5) and 'built', first_wait=0.05)
    assert time.monotonic() - started < 1
    gate.set()
    for _ in range(100):
        if 'k' not in snapshots.refreshing:
            break
        time.sleep(0.01)
    assert snapshots.latest('k', 1, lambda: 'unused', first_wait=0.05) == 'built'


def test_first_overview_answers_without_a_slow_piece_and_fills_it_in_later(tmp_path, monkeypatch):
    from decompnet.app.engine import RomNetwork, gui
    from tests.test_loading import tiny_game
    monkeypatch.setattr(gui, 'FIRST_VIEW_WAIT', 0.05)
    net = RomNetwork(tmp_path / 'first.db', tmp_path)
    tiny_game(net)
    gate = threading.Event()
    real = net.twins.cross_game_results

    def slow(slug, **kw):
        gate.wait(5)
        return real(slug, **kw)
    monkeypatch.setattr(net.twins, 'cross_game_results', slow)
    started = time.monotonic()
    with net.progress.view():
        first = net.overview('game')
    assert time.monotonic() - started < 2
    assert first['overview_pending'] and 'cross_game' not in first
    assert first['functions'] == 4
    gate.set()
    for _ in range(200):
        with net.progress.view():
            later = net.overview('game')
        if not later.get('overview_pending'):
            break
        time.sleep(0.02)
    assert not later.get('overview_pending') and 'cross_game' in later
    live, _ = net.live_overview('game')
    assert not live.get('overview_pending')


def test_peek_cache_hits_and_open_lookups_do_not_wait_for_the_files_lock(tmp_path):
    from decompnet.project_files import Files
    files = Files.__new__(Files)
    files.lock = threading.RLock()
    from collections import OrderedDict
    files._peeked = OrderedDict({('k',): ('stamp', {'n': 1})})
    files.opened = OrderedDict({7: 'store'})
    files.removed = set()
    held = threading.Event()
    release = threading.Event()

    def hold():
        with files.lock:
            held.set()
            release.wait(5)
    holder = threading.Thread(target=hold)
    holder.start()
    held.wait(2)
    try:
        started = time.monotonic()
        assert files._remembered(('k',), 'stamp') == (True, {'n': 1})
        assert files._open_store(7) == 'store' and files._open_store(8) is None
        assert time.monotonic() - started < 0.5
    finally:
        release.set()
        holder.join(2)


def test_the_first_maps_twin_check_gives_up_after_a_second_and_keeps_building(monkeypatch):
    """After a restart the first /api/map held a page worker 10 s for the peer revision and the twin check; it now
    answers "still being prepared" quickly (the route's 503 + Retry-After) while the build goes on."""
    from types import SimpleNamespace

    from decompnet.app import view_snapshots as vs
    from decompnet.read_cache import ReadPending
    gate = threading.Event()

    def slow_peer_revision(net):
        gate.wait(5)
        return ('rev', 1)
    monkeypatch.setattr(vs, 'peer_revision', slow_peer_revision)
    monkeypatch.setattr(vs, 'FIRST_MAP_WAIT', 0.05)
    net = SimpleNamespace(_project_files=object(), store=SimpleNamespace(_local=SimpleNamespace()))
    started = time.monotonic()
    try:
        vs.current_peer_revision(net)
        raise AssertionError('the first ask should not wait for the whole peek')
    except ReadPending:
        pass
    assert time.monotonic() - started < 2
    gate.set()
    for _ in range(200):
        try:
            assert vs.current_peer_revision(net) == ('rev', 1)
            break
        except ReadPending:
            time.sleep(.01)
    else:
        raise AssertionError('the background build never finished')
