"""Derived UI caches invalidate on real inputs, not every poll or unrelated bookkeeping."""
import json
import logging
import os
from pathlib import Path

import pytest

from decompnet import claim_stalls
from decompnet.app.profile_hypotheses import captured
from decompnet.app.startup import StartupQueue
from decompnet.read_cache import ReadCache

from .test_app_server import app  # noqa: F401
from .test_claims import _game


def test_read_cache_single_result_version_and_transaction_rollback(tmp_path):
    net, _ = _game(tmp_path, [('f', 40, 'open')])
    store = net.store
    calls = []
    def read():
        calls.append(1)
        return store.one('SELECT name FROM functions WHERE id=1')['name']
    def get():
        return store.read_cache.get('name', store.read_version('inputs'), read)
    assert get() == get() == 'f' and len(calls) == 1
    with pytest.raises(ValueError):
        with store.tx() as db:
            db.execute("UPDATE functions SET name='uncommitted' WHERE id=1")
            assert get() == 'uncommitted'
            raise ValueError('rollback')
    assert get() == 'f'
    with store.tx() as db:
        db.execute("UPDATE functions SET name='saved' WHERE id=1")
    assert get() == 'saved'


def test_map_cache_skips_targets_until_actual_bytes_change(tmp_path):
    net, _ = _game(tmp_path, [('f', 40, 'open')])
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,root,arch,big_endian,config) VALUES('other',?,'ppc',1,'{}')", (str(tmp_path),))
        db.execute("UPDATE functions SET target=X'01020304' WHERE id=1")
        db.execute("INSERT INTO functions(project_id,name,target,size,n_insns) VALUES(2,'peer',X'01020304',4,1)")
    queries = []
    net.store._reader().set_trace_callback(queries.append)
    assert net.function_map('game')[0]['cross_project']
    count = lambda: sum('SELECT f.id,f.project_id,f.target' in q for q in queries)
    assert count() == 1
    assert net.function_map('other')[0]['cross_project'] and count() == 1
    net.function_map('game')
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE id=1")
    assert net.function_map('game')[0]['cross_project'] and count() == 1
    with net.store.tx() as db:
        db.execute("UPDATE functions SET target=X'05060708' WHERE project_id=2")
    assert not net.function_map('game')[0]['cross_project'] and count() == 2
    net.store._reader().set_trace_callback(None)


def test_captured_profiles_cache_extraction_across_flag_requests(tmp_path):
    net, _ = _game(tmp_path, [('f', 40, 'open')])
    def evidence(flags):
        return json.dumps({'before': {'source_sha256': 'same'}, 'after': {'source_sha256': 'same',
            'settings': {'compiler': {'toolchain': 'gcc-test', 'flags': flags}}}})
    with net.store.tx() as db:
        db.execute('INSERT INTO repair_examples(project_id,function_id,created_at,evidence) VALUES(1,1,0,?)', (evidence(['-O1']),))
    queries = []
    net.store._reader().set_trace_callback(queries.append)
    assert captured(net, {'id': 1}, {'toolchain': 'gcc-test', 'flags': ['-O2']}) == [['-O1']]
    assert captured(net, {'id': 1}, {'toolchain': 'gcc-test', 'flags': ['-O1']}) == []
    assert sum('FROM repair_profile_evidence' in q for q in queries) == 1
    with net.store.tx() as db:
        db.execute('UPDATE repair_examples SET evidence=?', (evidence(['-O3']),))
    assert captured(net, {'id': 1}, {'toolchain': 'gcc-test', 'flags': ['-O2']}) == [['-O3']]
    net.store._reader().set_trace_callback(None)


def test_repair_code_digest_reuses_bytes_and_detects_preserved_mtime(tmp_path, monkeypatch):
    file = tmp_path / 'rule.py'
    file.write_text('first')
    calls = []
    original = Path.read_bytes
    def counted(path):
        calls.append(path)
        return original(path)
    monkeypatch.setattr(Path, 'read_bytes', counted)
    first = claim_stalls.file_digest(file)
    assert claim_stalls.file_digest(file) == first and len(calls) == 1
    old = file.stat()
    file.write_text('other')
    os.utime(file, ns=(old.st_atime_ns, old.st_mtime_ns))
    assert claim_stalls.file_digest(file) != first and len(calls) == 2


def test_startup_staggers_work_yields_but_does_not_starve():
    now = [0.0]
    queue = StartupQueue(logging.getLogger('test'), clock=lambda: now[0])
    def wait(seconds):
        now[0] += seconds
        queue.touch()  # Continuous navigation may defer a task only up to the bound.
    queue.wait = wait
    seen = []
    queue.add('first', lambda: seen.append(now[0]))
    queue.add('second', lambda: seen.append(now[0]))
    queue.run()
    assert 9.9 <= seen[0] <= 10.1 and seen[1]-seen[0] >= 4.9
    queue.close()
    assert not queue.ready(0)


def test_read_cache_failure_is_not_cached():
    cache = ReadCache()
    with pytest.raises(ValueError):
        cache.get('key', 1, lambda: (_ for _ in ()).throw(ValueError()))
    assert cache.get('key', 1, lambda: 2) == 2


def test_compiler_get_returns_while_automatic_checks_are_still_running(app, monkeypatch):  # noqa: F811
    from threading import Event
    client, net, _ = app
    entered, release = Event(), Event()
    checks = []
    def answer(slug, check_now=False, *, display_only=False):
        if display_only:
            return {'display': True}
        checks.append(check_now)
        if not check_now:
            entered.set()
            assert release.wait(5)
        return {'explicit': check_now}
    monkeypatch.setattr(net, 'compiler_answer', answer)
    try:
        assert client.get('/api/compilermap?slug=game').json() == {'display': True}
        assert entered.wait(5)
        assert client.get('/api/compilermap?slug=game').json() == {'display': True}
        assert checks == [False]
        assert client.post('/api/compilermap', json={'slug': 'game'}, headers={'X-Decomp': '1'}).json() == {'explicit': True}
    finally:
        release.set()


def test_compiler_rows_reuse_metadata_across_source_edits(tmp_path):
    net, pid = _game(tmp_path, [('f', 40, 'open')])
    with net.store.tx() as db:
        db.execute('UPDATE functions SET vram=4096 WHERE id=1')
    proj = net.project_row('game')
    first = net.rangechecks._rows(proj)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_source='new candidate' WHERE id=1")
    assert net.rangechecks._rows(proj) is first
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE id=1")
    assert net.rangechecks._rows(proj)[0]['status'] == 'matched'
    query = 'SELECT id,name,vram,size,n_insns,status FROM functions WHERE project_id=? AND vram IS NOT NULL ORDER BY vram'
    assert any('COVERING INDEX idx_functions_compiler_rows' in r['detail'] for r in net.store.all('EXPLAIN QUERY PLAN '+query, pid))


def test_deferred_threads_have_explanations():
    from decompnet.app.thread_activity import purpose
    assert purpose('startup-maintenance')[0] == 'Startup maintenance'
    assert purpose('compiler-status-project')[0] == 'Compiler evidence'


@pytest.mark.parametrize('quick', [False, True])
def test_map_metadata_contention_returns_retryable_response_and_can_recover(app, monkeypatch, quick, caplog):  # noqa: F811
    from decompnet.app import view_snapshots
    from decompnet.read_cache import ReadPending
    client, _, _ = app
    def pending(*args, **kwargs):raise ReadPending('The project view is still being prepared. Try again shortly.')
    monkeypatch.setattr(view_snapshots, 'map_payload', pending)
    with caplog.at_level(logging.WARNING, logger='decompdecomp'):
        response = client.get('/api/map?slug=synthetic' + ('&quick=1' if quick else ''))
    assert response.status_code == 503
    assert response.headers['retry-after'] == '1'
    assert 'still being prepared' in response.json()['error']
    assert 'Function map metadata busy' in caplog.text
    monkeypatch.setattr(view_snapshots, 'map_payload', lambda *args, **kwargs: {'sig':'ready','keys':[],'rows':[]})
    assert client.get('/api/map?slug=synthetic').status_code == 200


def test_repair_implementation_snapshot_is_per_search_not_a_compiler_input_cache(monkeypatch):
    from decompnet import compile_sessions
    version = [1];calls = []
    def read():calls.append(version[0]);return [('repair.py',str(version[0]))]
    monkeypatch.setattr(claim_stalls, '_repair_rules', read)
    with compile_sessions.session():
        first = claim_stalls.repair_rules()
        first.append(('mutated','must not leak'))
        version[0] = 2
        assert claim_stalls.repair_rules() == [('repair.py','1')]
        assert calls == [1]
    with compile_sessions.session():
        assert claim_stalls.repair_rules() == [('repair.py','2')]
    version[0] = 3
    assert claim_stalls.repair_rules() == [('repair.py','3')]
    assert calls == [1,2,3]


def test_replaced_implementation_reader_invalidates_search_snapshot(monkeypatch):
    from decompnet import compile_sessions
    monkeypatch.setattr(claim_stalls, '_repair_rules', lambda:[('repair.py','old')])
    with compile_sessions.session():
        assert claim_stalls.repair_rules() == [('repair.py','old')]
        monkeypatch.setattr(claim_stalls, '_repair_rules', lambda:[('repair.py','new')])
        assert claim_stalls.repair_rules() == [('repair.py','new')]


def test_settings_reads_answer_metadata_contention_as_retryable(app, monkeypatch):  # noqa: F811
    """A crash report: ReadPending is a TimeoutError, so the Libraries panel's OSError handler answered it as a 400
    and the Settings page reported an error. Every route's `fail` now answers it as 503 with Retry-After."""
    from decompnet.app import sdk_library
    from decompnet.read_cache import ReadPending
    client, _, _ = app
    def pending(*args, **kwargs):raise ReadPending('Shared metadata is still being prepared. Try again shortly.')
    monkeypatch.setattr(sdk_library, 'state', pending)
    response = client.get('/api/sdk-library?slug=synthetic')
    assert response.status_code == 503
    assert response.headers['retry-after'] == '1'
    assert 'still being prepared' in response.json()['error']


def test_patient_reads_wait_out_another_threads_build_and_stop_when_asked(monkeypatch):
    """Background work asks again while another thread builds the entry it needs, instead of failing on the first
    bounded wait; the last ReadPending still reaches the caller, and a Stop ends the wait."""
    from decompnet import read_cache
    from decompnet.read_cache import ReadPending, patiently
    monkeypatch.setattr(read_cache, 'PATIENT_PAUSE', 0)
    calls = []
    def read():
        calls.append(1)
        if len(calls) < 3:raise ReadPending('Synthetic metadata is in flight')
        return 'rows'
    assert patiently(read) == 'rows' and len(calls) == 3
    def always():raise ReadPending('Synthetic metadata is in flight')
    with pytest.raises(ReadPending):
        patiently(always, attempts=2)
    def stop():raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError, match='cancelled'):
        patiently(always, check_cancel=stop)


def test_automatic_compiler_checks_wait_for_metadata_instead_of_logging_a_crash(app, monkeypatch, caplog):  # noqa: F811
    """A crash report: the automatic compiler checks read rows another thread was still building, and the
    ReadPending was logged as an error. They retry, then leave the checks to the panel's next look."""
    from threading import Event

    from decompnet import read_cache
    from decompnet.read_cache import ReadPending
    monkeypatch.setattr(read_cache, 'PATIENT_PAUSE', 0)
    monkeypatch.setattr(read_cache, 'PATIENT_ATTEMPTS', 2)
    client, net, _ = app
    done = Event()
    checks = []
    def answer(slug, check_now=False, *, display_only=False):
        if display_only:
            return {'display': True}
        checks.append(check_now)
        if len(checks) == 2:done.set()
        raise ReadPending('Synthetic metadata is in flight')
    monkeypatch.setattr(net, 'compiler_answer', answer)
    # (the module's app may have checked this project already: new inputs make the panel's look check again)
    project = net.store.one("SELECT id FROM projects WHERE slug='game'")
    kind = f"inputs:{project['id']}" if project else 'inputs'
    with net.project_store('game').tx() as db:
        db.execute('INSERT INTO read_revisions(kind,revision) VALUES(?,1) '
                   'ON CONFLICT(kind) DO UPDATE SET revision=revision+1', (kind,))
    with caplog.at_level(logging.INFO, logger='decompdecomp'):
        assert client.get('/api/compilermap?slug=game').json() == {'display': True}
        assert done.wait(5)
        for _ in range(100):
            if 'retrying later' in caplog.text:break
            __import__('time').sleep(0.05)
    assert checks == [False, False]
    assert 'retrying later' in caplog.text
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
