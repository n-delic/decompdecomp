"""The project page's requests do not hold its four request workers for minutes (the lane captures after a restart)."""
import asyncio
import threading
from types import SimpleNamespace

from decompnet import project
from decompnet.app import permuter_worker, source_assembly


def test_permuter_status_answers_with_the_last_one_while_its_lock_is_held(monkeypatch):
    monkeypatch.setattr(permuter_worker, 'STATUS_WAIT', 0.05)
    worker = permuter_worker.PermuterWorker.__new__(permuter_worker.PermuterWorker)
    worker._lock, worker._last_status = threading.RLock(), {}
    worker._local_slugs, worker._local, worker._paused, worker._running = set(), None, False, set()
    worker._statuses, worker.jobs = {'g': {'state': 'running', 'tried': 3}}, {}
    assert worker.status('g') == {'state': 'running', 'tried': 3}
    worker._statuses['g'] = {'state': 'running', 'tried': 9}
    held, release = threading.Event(), threading.Event()

    def hold():
        with worker._lock:
            held.set()
            release.wait(5)
    threading.Thread(target=hold).start()
    held.wait(5)
    try:
        assert worker.status('g') == {'state': 'running', 'tried': 3}  # the last one, without waiting
        assert worker.status('other') is None
    finally:
        release.set()
    assert worker.status('g') == {'state': 'running', 'tried': 9}


def test_assembly_checks_use_the_settings_they_are_given(monkeypatch):
    calls = []
    real = project.settings
    monkeypatch.setattr(source_assembly, 'settings', lambda text: calls.append(1) or real(text))
    proj = {'config': '{"rom": {"sha1": "x"}, "compiler": {"toolchain": "cc", "flags": []}}'}
    fn = {'meta': '{"verified_assembly": {"kind": "sdk", "verified": true, "fingerprint": "f"}}', 'status': 'asm',
          'vram': 1, 'size': 4, 'target': b'\0' * 4}
    cfg = real(proj['config'])
    for _ in range(5):
        source_assembly.detail(proj, fn, cfg)
    assert calls == []
    source_assembly.detail(proj, fn)
    assert calls


def test_identical_project_reads_share_the_one_in_flight(monkeypatch):
    from starlette.responses import JSONResponse

    from decompnet.app.routes import projects
    assert '/api/project' in projects.SHARED_READS

    async def run():
        shared_read = projects.shared_reads()
        started = []

        async def start():
            started.append(1)
            await asyncio.sleep(0.05)
            return JSONResponse({'n': len(started)})
        answers = await asyncio.gather(*(shared_read(('/api/project', ()), start) for _ in range(5)))
        assert len(started) == 1 and all(a.body == answers[0].body for a in answers)

        async def broken():
            await asyncio.sleep(0.01)
            raise ValueError('no project')
        results = await asyncio.gather(*(shared_read(('/api/project', ('x',)), broken) for _ in range(3)), return_exceptions=True)
        assert all(isinstance(r, ValueError) for r in results)
        await shared_read(('/api/project', ()), start)  # nothing left in flight: a new one starts
        assert len(started) == 2
    asyncio.run(run())


def test_cross_game_donors_are_read_without_opening_their_databases(monkeypatch):
    from decompnet.app import shared_reuse
    from decompnet.app.twins import Twins
    opened, peeked = [], []

    class Store:
        def all(self, sql, *args):
            if 'cross_game_attempts a' in sql:
                return [{'outcome': 'match', 'reason': '', 'created_at': 1, 'target': 'f',
                         'source_project_id': 2, 'source_function_id': 7}]
            return []
    store = Store()
    catalog = SimpleNamespace(all=lambda sql: [{'id': 1, 'slug': 'a', 'name': 'A'}, {'id': 2, 'slug': 'b', 'name': 'Game B'}])
    net = SimpleNamespace(project_row=lambda slug: {'id': 1, 'slug': 'a'}, store=catalog,
                          project_store=lambda pid: opened.append(pid) or store,
                          peek_project=lambda pid, sql, *args: peeked.append(pid) or {'name': 'donor_fn'})
    monkeypatch.setattr(shared_reuse, 'summary', lambda twins, proj: {})
    twins = Twins.__new__(Twins)
    twins.net = net
    result = twins.cross_game_results('a')
    assert set(opened) == {1} and peeked == [2]  # the donor is peeked once, never opened
    assert result['matches'][0] | {} == {'outcome': 'match', 'reason': '', 'created_at': 1, 'target': 'f',
                                         'source': 'donor_fn', 'game': 'Game B', 'source_slug': 'b'}
