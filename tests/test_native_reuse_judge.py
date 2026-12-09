"""Tests for native Rust reuse screening (`similar_matches`, `partial_reuse`, `free_candidates`)."""
from __future__ import annotations

import pytest

from decompnet.app import (
    deep_judge_plan,
    free_candidates,
    native_reuse_judge,
    partial_reuse,
    rust_permuter,
)
from decompnet.app import (
    similar_matches as sm,
)
from decompnet.app.twins import Job, Print
from tests.test_consoles import _function
from tests.test_deep_judge_plan import _gateway, demo  # noqa: F401
from tests.test_native_draft_judge import FakeJudgeServer
from tests.test_partial_reuse import judge as partial_judge
from tests.test_partial_reuse import prepare as prepare_partial
from tests.test_similar_matches import pair as pair_fixture
from tests.test_twins_across_games import copy_project

pair = pair_fixture


def test_enabled_respects_env_toggles(monkeypatch):
    monkeypatch.delenv('DECOMP_RUST_REUSE_JUDGE', raising=False)
    monkeypatch.delenv('DECOMP_RUST_JUDGE', raising=False)
    assert native_reuse_judge.enabled() is True
    for off in ('0', 'off', 'false', 'no', 'OFF', 'False'):
        monkeypatch.setenv('DECOMP_RUST_REUSE_JUDGE', off)
        assert native_reuse_judge.enabled() is False
    monkeypatch.delenv('DECOMP_RUST_REUSE_JUDGE', raising=False)
    monkeypatch.setenv('DECOMP_RUST_JUDGE', 'off')
    assert native_reuse_judge.enabled() is False


def test_session_always_evicts_plan_and_removes_stage_on_error(pair, tmp_path, monkeypatch):
    proj = pair._project('destination')
    fn = pair._function('new', 'destination')
    stage = tmp_path / 'reuse-stage'
    stage.mkdir()
    plan_path = str(stage / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage))

    class FailingServer(FakeJudgeServer):
        def judge_batch(self, jobs, *, workers=4, timeout=300.0):
            raise RuntimeError('rpc boom')

    server = FailingServer(lambda job: {'result': 'scored', 'score': 10, 'exact': False})
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    with native_reuse_judge.session(pair, proj, fn) as native:
        assert native is not None
        assert native.score_batch(['int new(int x) { return x; }']) is None

    assert server.evicted == [plan_path]
    assert not stage.exists()


def test_similar_matches_screens_misses_and_failures_natively_and_preserves_cache(pair, tmp_path, monkeypatch):
    # Give destination a saved best_score=100 so a score=300 miss is non-improving and < REPAIR_PERCENT.
    with pair.store.tx() as db:
        db.execute("UPDATE functions SET best_score=100, best_source='int new(int x) { return x; }' WHERE id=2")

    stage = tmp_path / 'sm-stage'
    stage.mkdir()
    plan_path = str(stage / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage))
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda *a, **kw: 4)

    def handler(job):
        src = job['source']
        if '+ 61' in src:
            return {'result': 'scored', 'score': 0, 'exact': True}
        return {'result': 'scored', 'score': 400, 'exact': False}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    py_calls = []

    def py_attempt(agent, proj, a, b, source, **kwargs):
        py_calls.append(source)
        if '+ 61' in source:
            with pair.store.tx() as db:
                db.execute("UPDATE functions SET status='matched', matched_source=? WHERE id=?", (source, b['id']))
            return 'match', ''
        return 'miss', 'score 400'

    monkeypatch.setattr(pair.twins, '_attempt_twin', py_attempt)
    job = Job()
    assert sm.run(pair.twins, 'destination', job) == 1
    # Batch screening ran once in Rust; only the exact match (+ 61) reached Python _attempt_twin!
    assert len(server.batch_calls) == 1
    assert len(server.batch_calls[0][0]) >= 2
    assert len(py_calls) == 1 and '+ 61' in py_calls[0]
    assert job.cross_matched == 1
    # First miss was recorded in reuse_trials without calling Python _attempt_twin; match also recorded in reuse_trials
    misses = pair.store.all("SELECT outcome, reason FROM reuse_trials WHERE function_id=2 AND outcome='miss'")
    assert len(misses) == 1 and misses[0]['reason'] == 'score 400'
    matches = pair.store.all("SELECT outcome FROM reuse_trials WHERE function_id=2 AND outcome='match'")
    assert len(matches) == 1
    # Plan evicted and stage cleaned up
    assert server.evicted == [plan_path]
    assert not stage.exists()


def test_similar_matches_native_miss_and_compile_failure_dedup_on_rerun(pair, tmp_path, monkeypatch):
    with pair.store.tx() as db:
        db.execute("UPDATE functions SET best_score=50, best_source='int new(int x) { return x; }' WHERE id=2")

    stage = tmp_path / 'sm-dedup-stage'
    stage.mkdir()
    plan_path = str(stage / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage))
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda *a, **kw: 4)

    def handler(job):
        if '+ 61' in job['source']:
            return {'result': 'failed'}
        return {'result': 'scored', 'score': 350, 'exact': False}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)
    monkeypatch.setattr(pair.twins, '_attempt_twin', lambda *a, **kw: pytest.fail('must not call Python for misses/failures'))

    assert sm.run(pair.twins, 'destination', Job()) == 0
    assert len(server.batch_calls) == 1
    trials = pair.store.all('SELECT outcome, reason FROM reuse_trials WHERE function_id=2 ORDER BY reason')
    assert len(trials) >= 2
    assert any(r['reason'] == "it didn't build" for r in trials)
    assert any(r['reason'] == 'score 350' for r in trials)
    # Rerun must hit reuse_trials cache and make zero new Rust or Python compiles
    server.batch_calls.clear()
    assert sm.run(pair.twins, 'destination', Job()) == 0
    assert server.batch_calls == []


def test_similar_matches_opt_out_falls_back_to_python(pair, tmp_path, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_REUSE_JUDGE', 'off')
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: pytest.fail('must not touch Rust judge when opted out'))
    calls = []
    monkeypatch.setattr(pair.twins, '_attempt_twin', lambda *a, **kw: (calls.append(a[4]) or 'miss', 'score 200'))
    assert sm.run(pair.twins, 'destination', Job()) == 0
    assert len(calls) >= 2


def test_partial_reuse_batches_donors_per_target_and_skips_python_for_misses(pair, tmp_path, monkeypatch):
    prepare_partial(pair)
    # Add two more partial donors with the same fingerprint so 3 donors target function #2 in one batch.
    with pair.store.tx() as db:
        db.execute("INSERT INTO functions(id,project_id,name,size,n_insns,target,relocs,vram,unit,status,best_source,best_score) "
                   "SELECT 3,1,'old_fail',size,n_insns,target,relocs,vram,unit,'open','int old_fail(int x) { return x + 11; }',5 FROM functions WHERE id=1")
        db.execute("INSERT INTO functions(id,project_id,name,size,n_insns,target,relocs,vram,unit,status,best_source,best_score) "
                   "SELECT 4,1,'old_worse',size,n_insns,target,relocs,vram,unit,'open','int old_worse(int x) { return x + 22; }',15 FROM functions WHERE id=1")

    monkeypatch.setattr(pair.twins, 'prints', lambda p: {
        fid: Print('same-key', [], 32) for fid in ([1, 3, 4] if p['id'] == 1 else [2])
    })

    stage = tmp_path / 'pr-stage'
    stage.mkdir()
    plan_path = str(stage / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage))
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda *a, **kw: 4)

    def handler(job):
        src = job['source']
        if '+ 59' in src:
            return {'result': 'scored', 'score': 20, 'exact': False}  # beats best_score=100
        if '+ 11' in src:
            return {'result': 'failed'}
        return {'result': 'scored', 'score': 150, 'exact': False}  # worse than best_score=100

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    py_calls = []
    monkeypatch.setattr(pair, 'try_quietly', partial_judge(pair, py_calls, 20))

    assert pair.twins.across_games('destination', Job()) == 0
    # All 3 donors were screened in ONE judge_batch call!
    assert len(server.batch_calls) == 1
    assert len(server.batch_calls[0][0]) == 3
    # Only the winning improving donor (+ 59) was sent to authoritative Python try_quietly!
    assert len(py_calls) == 1 and '+ 59' in py_calls[0]
    target = pair._function('new', 'destination')
    assert target['best_score'] == 20 and target['status'] == 'open'
    assert pair.twins.cross_game_results('destination')['counts'] == {'improved': 1, 'miss': 2}
    assert server.evicted == [plan_path]
    assert not stage.exists()

    # Rerun must skip all 3 via reuse_trials with 0 compiles
    server.batch_calls.clear()
    assert pair.twins.across_games('destination', Job()) == 0
    assert server.batch_calls == []
    assert len(py_calls) == 1


def test_free_candidates_batches_templates_and_skips_python_for_misses(pair, tmp_path, monkeypatch):
    with pair.store.tx() as db:
        db.execute("UPDATE functions SET best_score=100, best_source='int new(int x) { return x; }' WHERE id=2")

    stage = tmp_path / 'fc-stage'
    stage.mkdir()
    plan_path = str(stage / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage))
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda *a, **kw: 4)
    monkeypatch.setattr('decompnet.arch.mips_templates.candidates', lambda *a, **kw: [
        'int new(int x) { return 0; }',
        'int new(int x) { return 1; }',
        'int new(int x) { return x + 61; }',
    ])

    def handler(job):
        if '+ 61' in job['source']:
            return {'result': 'scored', 'score': 0, 'exact': True}
        if 'return 1;' in job['source']:
            return {'result': 'failed'}
        return {'result': 'scored', 'score': 250, 'exact': False}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    py_calls = []

    def fake_try(agent, proj, fn, source):
        py_calls.append(source)
        matched = '+ 61' in source
        if matched:
            pair._record(fn, agent, 0, source, 1, matched=True)
        return {'matched': matched, 'score': 0 if matched else 250}

    monkeypatch.setattr(pair, 'try_quietly', fake_try)
    assert free_candidates.run(pair.twins, 'destination', Job()) == 1
    assert len(server.batch_calls) == 1
    assert len(server.batch_calls[0][0]) == 3
    assert len(py_calls) == 1 and '+ 61' in py_calls[0]
    assert server.evicted == [plan_path]
    assert not stage.exists()


# ---- real N64 demo parity tests (KMC GCC + rust-deep-lanes) -----------------------------------------------------------------


def _setup_demo_partial_pair(net, slug, fn_name, source, dest_slug, *, best_source_dest):
    copy_project(net, slug, dest_slug)
    agent, _ = net.local_agent('worker')
    dest_proj = net._project(dest_slug)
    dest_fn = net._function(fn_name, dest_slug)
    net.try_quietly(agent, dest_proj, dest_fn, best_source_dest)
    dest_fn = net._function(fn_name, dest_slug)
    src_proj = net._project(slug)
    src_fn = net._function(fn_name, slug)
    # Create 4 unfinished partial donors in source project with identical target bytes
    donor_variants = [
        source.replace('sum = 0x1234', 'sum = 0x4321'),  # near miss (improves over stub)
        source.replace('sum = 0x1234', 'sum = 0x9999').replace('(sum << 5) + sum', '(sum << 3) + sum'),
        'int broken_syntax( {',  # compile failure
        source.replace('sum = 0x1234', 'sum = 0x7777').replace('sum ^= 0x5A5A', 'sum ^= 0x1111'),
    ]
    donor_ids = []
    with net.project_store(src_proj['id']).tx() as db:
        db.execute("UPDATE functions SET status='open', matched_source=NULL, best_source=?, best_score=10 WHERE id=?",
                   (donor_variants[0], src_fn['id']))
        donor_ids.append(src_fn['id'])
        for idx, body in enumerate(donor_variants[1:], start=1):
            new_name = f'{fn_name}_donor_{idx}'
            body_renamed = body.replace(fn_name, new_name) if fn_name in body else body
            cur = db.execute(
                'INSERT INTO functions(project_id,name,size,n_insns,target,relocs,vram,rom_offset,unit,status,best_source,best_score) '
                'SELECT project_id,?,size,n_insns,target,relocs,vram,rom_offset,unit,\'open\',?,? FROM functions WHERE id=?',
                (new_name, body_renamed, 10 + idx * 5, src_fn['id']),
            )
            donor_ids.append(cur.lastrowid)
    return src_proj, dest_proj, dest_fn, donor_ids


def test_real_kmc_partial_reuse_parity_on_demo_n64(demo, monkeypatch):  # noqa: F811
    net, slug, symbols = demo
    name, source = _function(net, slug, symbols, 'checksum_save')
    exe = _gateway()
    monkeypatch.setattr(rust_permuter, 'program', lambda: exe)
    stub = f'unsigned int {name}(const unsigned char *data, int len) {{ return 0; }}'

    # Baseline: Python only (DECOMP_RUST_REUSE_JUDGE=off)
    src_proj, py_dest, py_fn, _ = _setup_demo_partial_pair(net, slug, name, source, 'dest-py', best_source_dest=stub)
    monkeypatch.setenv('DECOMP_RUST_REUSE_JUDGE', 'off')
    py_mine = net.twins.prints(py_dest)
    py_wanted = {py_mine[py_fn['id']].key: [py_fn['id']]}
    py_calls = []
    orig_try = net.try_quietly
    monkeypatch.setattr(net, 'try_quietly', lambda *a, **kw: (py_calls.append(a[3]), orig_try(*a, **kw))[1])
    assert partial_reuse.run(net.twins, py_dest, py_wanted, py_mine, Job(), projects=[src_proj]) == 0
    py_after = net._function(name, 'dest-py')
    py_trials = net.project_store(py_dest['id']).all('SELECT outcome FROM reuse_trials WHERE function_id=?', py_fn['id'])

    # Native Rust screening (DECOMP_RUST_REUSE_JUDGE=on)
    copy_project(net, slug, 'dest-rust')
    agent, _ = net.local_agent('worker')
    rust_dest = net._project('dest-rust')
    rust_fn = net._function(name, 'dest-rust')
    orig_try(agent, rust_dest, rust_fn, stub)
    rust_fn = net._function(name, 'dest-rust')
    monkeypatch.delenv('DECOMP_RUST_REUSE_JUDGE', raising=False)
    monkeypatch.delenv('DECOMP_RUST_JUDGE', raising=False)
    rust_mine = net.twins.prints(rust_dest)
    rust_wanted = {rust_mine[rust_fn['id']].key: [rust_fn['id']]}
    rust_calls = []
    monkeypatch.setattr(net, 'try_quietly', lambda *a, **kw: (rust_calls.append(a[3]), orig_try(*a, **kw))[1])
    assert partial_reuse.run(net.twins, rust_dest, rust_wanted, rust_mine, Job(), projects=[src_proj]) == 0
    rust_after = net._function(name, 'dest-rust')
    rust_trials = net.project_store(rust_dest['id']).all('SELECT outcome FROM reuse_trials WHERE function_id=?', rust_fn['id'])

    # Exact parity on final best_score and total trials recorded
    assert rust_after['best_score'] == py_after['best_score']
    assert rust_after['best_score'] < rust_fn['best_score']
    assert len(rust_trials) == len(py_trials) == 4
    # Python compiled all 4; Rust screened all 4 in parallel and only sent the 1 winning improvement to try_quietly!
    assert len(py_calls) == 4
    assert len(rust_calls) == 1

    # Rerun skips all 4 cached trials with 0 Python calls
    rust_calls.clear()
    assert partial_reuse.run(net.twins, rust_dest, rust_wanted, rust_mine, Job(), projects=[src_proj]) == 0
    assert rust_calls == []


def test_real_kmc_native_reuse_session_score_parity_on_demo_n64(demo, monkeypatch):  # noqa: F811
    net, slug, symbols = demo
    proj = net.project_row(slug)
    name, source = _function(net, slug, symbols, 'checksum_save')
    fn = net._function(name, slug)
    exe = _gateway()
    monkeypatch.setattr(rust_permuter, 'program', lambda: exe)
    monkeypatch.delenv('DECOMP_RUST_REUSE_JUDGE', raising=False)
    monkeypatch.delenv('DECOMP_RUST_JUDGE', raising=False)

    candidates = [
        source,  # exact match
        source.replace('sum = 0x1234', 'sum = 0x4321'),  # near miss
        source.replace('sum = 0x1234', 'sum = 0x9999').replace('(sum << 5) + sum', '(sum << 3) + sum'),  # far miss
        'int broken_syntax( {',  # compile failure
    ]
    with native_reuse_judge.session(net, proj, fn) as native:
        assert native is not None
        replies = native.score_batch(candidates, detail=False)
    assert replies is not None and len(replies) == 4

    own = net.cfg(proj)['compiler']
    for cand, reply in zip(candidates, replies):
        status, sc = native_reuse_judge.classify_reply(reply)
        exact, diff, _ = net._judge_with(proj, fn, own['toolchain'], list(own['flags']), cand)
        if exact:
            assert status == 'exact' and sc == 0
        elif diff is None:
            assert status == 'failed' and sc is None
        else:
            assert status == 'scored' and sc == max(1, diff.score)
