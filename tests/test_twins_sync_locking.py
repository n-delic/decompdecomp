"""Shared fingerprint indexing must not wait on another thread's progress synchronization."""
import json
import threading
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from decompnet.app.engine import RomNetwork


@pytest.mark.parametrize('kind', ['rom', 'fork'])
def test_source_matches_reuse_target_prints_without_progress_sync(monkeypatch, kind):
    from decompnet.app import twins
    from decompnet.read_cache import ReadCache

    clock = [1000.]
    monkeypatch.setattr('decompnet.read_cache.time.monotonic', lambda: clock[0])
    monkeypatch.setattr(twins.time, 'sleep', lambda _: None)
    monkeypatch.setattr('decompnet.app.workers.lower_priority', lambda: None)
    monkeypatch.setattr('decompnet.app.maintenance.slot', lambda: nullcontext())
    class InlineThread:
        def __init__(self, *, target, **kwargs):self.target = target
        def start(self):self.target()
    monkeypatch.setattr(twins.threading, 'Thread', InlineThread)
    store = SimpleNamespace(_local=threading.local(), read_cache=ReadCache(), read_version=lambda *a: 1)
    net = SimpleNamespace(store=store, links={}, cfg=lambda proj: {'kind':kind},
                          fork_slug=lambda *a: pytest.fail('A source-only match looked up and synchronized its project'))
    net.project_store = lambda _: net.store
    worker = twins.Twins(net)
    proj = {'id':1, 'slug':'example'}
    builds = []
    def build(proj):
        builds.append(proj['id'])
        return {1:twins.Print('same-target', [], 4)}
    monkeypatch.setattr(worker, '_fork_prints', build)
    monkeypatch.setattr(worker, '_rom_prints', build)
    batches = []
    def pairs(proj, batch):
        batches.append(set(batch))
        assert worker.prints(proj)[1].key == 'same-target'
        return []
    monkeypatch.setattr(worker, 'pairs', pairs)
    worker.prints(proj)  # target fingerprints were already read before these source-only matches
    for fid in (1,2,3):worker.after_match(proj, fid)
    assert builds == [1]
    assert batches == [{1},{2},{3}]
    # Layout/target invalidations still force a refresh, and imported targets retain their bounded expiry.
    worker.forget(proj)
    worker.prints(proj)
    assert builds == [1,1]
    clock[0] += twins.FORK_PRINTS_TTL + 1
    worker.prints(proj)
    assert len(builds) == (3 if kind == 'fork' else 2)


def test_rom_index_does_not_sync_progress_while_holding_shared_index_lock(tmp_path, monkeypatch):
    net = RomNetwork(tmp_path / 'db.sqlite', tmp_path)
    cfg = {'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}}
    with net.store.tx() as db:
        db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                   ('game', 'Example', 'mips', str(tmp_path), json.dumps(cfg)))
    proj = net.store.one('SELECT * FROM projects WHERE slug=?', 'game')
    monkeypatch.setattr(net.twins, '_rom_prints', lambda _: {})
    finished, errors = threading.Event(), []
    def index():
        try:
            net.twins.index_project(proj)
        except BaseException as error:
            errors.append(error)
        finally:
            finished.set()
    worker = threading.Thread(target=index, daemon=True)
    try:
        # A concurrent progress restore holds this while it verifies code. Its next successful
        # match also needs the shared index, so the index must not acquire this lock in reverse.
        with net.progress._project_lock('game'):
            worker.start()
            assert finished.wait(2), 'fingerprint indexing waited for project synchronization'
    finally:
        worker.join(timeout=3)
    assert not errors


def test_reuse_progress_is_published_without_a_manual_job_callback():
    from decompnet.app.cross_game_progress import report
    from decompnet.app.twins import Job

    job = Job()
    report(job, 'Checking identical code', function='current_function', done=3, total=12)
    assert job.progress['function'] == 'current_function'
    assert job.progress['done'] == 3 and job.progress['total'] == 12
    snapshots = []
    job.cross_report = snapshots.append
    report(job, 'Compiling candidate', function='next_function')
    assert snapshots[-1] == job.progress
    assert job.progress['done'] is None and job.progress['total'] is None


def test_local_reuse_pass_reports_active_function_and_counts_skipped_candidates(tmp_path, monkeypatch):
    from decompnet.app.twins import Job

    net = RomNetwork(tmp_path / 'reuse.sqlite', tmp_path)
    cfg = {'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}}
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                         ('reuse', 'Example', 'mips', str(tmp_path), json.dumps(cfg))).lastrowid
        fid = db.execute("INSERT INTO functions(project_id,name,status,size,n_insns,vram) VALUES(?,?,'open',4,1,4096)",
                         (pid, 'current_function')).lastrowid
    job = Job()
    snapshots = []
    job.cross_report = snapshots.append
    monkeypatch.setattr(net.twins, 'pairs', lambda *args: [(fid, fid)])
    monkeypatch.setattr(net.twins, 'known_miss', lambda *args: False)
    def trial(*args):
        assert job.progress['function'] == 'current_function'
        assert job.progress['done'] == 0 and job.progress['total'] == 1
        return 'skip'
    monkeypatch.setattr(net.twins, 'try_pair', trial)
    net.twins.run('reuse', job, workers=1)
    assert job.progress['done'] == job.progress['total'] == 1
    assert job.progress['function'] == ''
    assert job.tried == 0  # processed includes skipped candidates; compiled attempts stay separate


def test_batched_twin_indexing_chunks_writes_and_skips_unchanged(tmp_path, monkeypatch):
    from decompnet.app import twins

    net = RomNetwork(tmp_path / 'batch.sqlite', tmp_path)
    cfg = {'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}}
    fids = []
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                         ('batch', 'Example', 'mips', str(tmp_path), json.dumps(cfg))).lastrowid
        for i in range(5):
            fid = db.execute(
                "INSERT INTO functions(project_id,name,status,size,n_insns,vram,matched_source,matched_at) "
                "VALUES(?,?,'matched',16,4,?,?,?)",
                (pid, f'fn_{i}', 0x80001000 + i * 16, f'void fn_{i}(void) {{}}', 100.0 + i),
            ).lastrowid
            fids.append(fid)
    proj = net.store.one('SELECT * FROM projects WHERE id=?', pid)
    prints = {fid: twins.Print(f'fp-{fid}', [], 16) for fid in fids}
    monkeypatch.setattr(net.twins, '_rom_prints', lambda _: prints)

    store = net.project_store(pid)
    real_tx = store.tx
    tx_calls = 0

    def counting_tx(*args, **kwargs):
        nonlocal tx_calls
        tx_calls += 1
        return real_tx(*args, **kwargs)

    monkeypatch.setattr(store, 'tx', counting_tx)

    # Batched indexing of 5 functions with batch_size=2 uses 3 write transactions (not 5).
    written = net.twins.index_functions(proj, fids, batch_size=2)
    assert written == 5
    assert tx_calls == 3
    rows = store.all('SELECT function_id, fingerprint FROM cross_game_index WHERE project_id=? ORDER BY function_id', pid)
    assert [(r['function_id'], r['fingerprint']) for r in rows] == [(fid, f'fp-{fid}') for fid in fids]

    # Re-indexing already up-to-date functions acquires zero write transactions.
    tx_calls = 0
    assert net.twins.index_functions(proj, fids) == 0
    net.twins.index_function(proj, fids[0])
    assert tx_calls == 0

    # index_project after clearing in-memory stamp rewrites no index row when DB index is current: it only saves
    # its stamp, once, so the next start needn't even open the project (project_files.close_cold).
    net.twins._index_stamps.pop(pid, None)
    assert net.twins.index_project(proj) == 5
    assert tx_calls == 1
    net.twins._index_stamps.pop(pid, None)
    tx_calls = 0
    assert net.twins.index_project(proj) == 5
    assert tx_calls == 0

    # Reopening one function deletes only that entry; repeating the delete is a no-op.
    with real_tx() as db:
        db.execute("UPDATE functions SET status='open', matched_source=NULL WHERE id=?", (fids[0],))
    tx_calls = 0
    assert net.twins.index_functions(proj, fids) == 1
    assert tx_calls == 1
    assert store.one('SELECT 1 FROM cross_game_index WHERE function_id=?', fids[0]) is None

    tx_calls = 0
    net.twins.index_function(proj, fids[0])
    assert tx_calls == 0


def _after_match_worker(monkeypatch, pairs):
    from decompnet.app import twins

    sleeps = []
    monkeypatch.setattr(twins.time, 'sleep', sleeps.append)
    monkeypatch.setattr('decompnet.app.workers.lower_priority', lambda: None)
    monkeypatch.setattr('decompnet.app.maintenance.slot', lambda: nullcontext())
    monkeypatch.setattr('decompnet.app.maintenance.checkpoint', lambda: None)
    monkeypatch.setattr('decompnet.app.similar_matches.after_match', lambda *a: 0)
    class InlineThread:
        def __init__(self, *, target, **kwargs):self.target = target
        def start(self):self.target()
    monkeypatch.setattr(twins.threading, 'Thread', InlineThread)
    net = SimpleNamespace(links={}, store=SimpleNamespace(_local=threading.local()))
    worker = twins.Twins(net)
    monkeypatch.setattr(worker, 'pairs', pairs)
    return worker, sleeps


def test_a_failed_after_match_batch_is_tried_again(monkeypatch):
    """A same-game twin with identical bytes waited hours for the next full pass: its donor's after-match batch failed
    once (a timed-out shared wait for the fingerprints) and was dropped."""
    from decompnet.app import twins

    batches = []
    def pairs(proj, batch):
        batches.append(set(batch))
        if len(batches) == 1:
            raise TimeoutError('Shared metadata wait timed out: key=twin-prints')
        return []
    worker, sleeps = _after_match_worker(monkeypatch, pairs)
    worker.after_match({'id': 1, 'slug': 'game'}, 7)
    assert batches == [{7}, {7}]
    assert sleeps[1] == twins.AFTER_MATCH_BACKOFF  # a pause before the retry
    assert 1 not in worker._busy and not worker._queue.get(1)


def test_an_after_match_batch_that_keeps_failing_is_left_for_the_full_pass(monkeypatch):
    from decompnet.app import twins

    batches = []
    def pairs(proj, batch):
        batches.append(set(batch))
        raise TimeoutError('Shared metadata wait timed out')
    worker, _ = _after_match_worker(monkeypatch, pairs)
    worker.after_match({'id': 1, 'slug': 'game'}, 7)
    assert len(batches) == twins.AFTER_MATCH_RETRIES + 1
    assert 1 not in worker._busy and not worker._queue.get(1)
