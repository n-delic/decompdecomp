"""Tests for native Rust screening in `machine-drafts` (`_autopilot_one_work`) and `drafts-under-other-profiles` (`profile_drafts`)."""
from __future__ import annotations

import types

import pytest

from decompnet import seeds
from decompnet.app import (
    deep_judge_plan,
    native_draft_judge,
    native_profile_judge,
    profile_drafts,
    rust_permuter,
)
from decompnet.app.engine import RomNetwork
from tests.test_consoles import _function
from tests.test_deep_judge_plan import _gateway, demo  # noqa: F401
from tests.test_loading import tiny_game


class FakeJudgeServer:
    """In-process stand-in for `rust_permuter.LaneServer` answering `judge_batch` / `judge_score` / `judge_evict`."""

    def __init__(self, handler):
        self.handler = handler
        self.batch_calls = []
        self.score_calls = []
        self.evicted = []

    def judge_batch(self, jobs, *, workers=4, timeout=300.0):
        self.batch_calls.append((list(jobs), workers))
        return [dict(self.handler(job), id=job['id']) for job in jobs]

    def judge_score(self, plan, source, *, detail=False, timeout=120.0):
        self.score_calls.append((plan, source, detail))
        return self.handler({'id': 0, 'plan': plan, 'source': source})

    def judge_evict(self, plans):
        self.evicted.extend(plans)


def _setup_tiny_draft(tmp_path, monkeypatch, *, best_score=None, extra_candidates=()):
    """A tiny ROM project with deterministic draft candidates and a mocked Python compiler/evaluator."""
    net = RomNetwork(tmp_path / 'db', tmp_path)
    proj = tiny_game(net)
    fn = net.store.one('SELECT * FROM functions LIMIT 1')
    if best_score is not None:
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_score=?, best_source='int prev(void) { return 0; }' WHERE id=?",
                       (best_score, fn['id']))
        fn = net.store.one('SELECT * FROM functions WHERE id=?', fn['id'])
    agent, _ = net.local_agent('autopilot')

    monkeypatch.setattr(net, '_draft_plan', lambda *a, **kw: ('plan-k', 'gcc-2.7.2-kmc', ''))
    monkeypatch.setattr(net, '_jtbl_asm', lambda *a: ())
    monkeypatch.setattr(net, '_asm_text', lambda *a: 'glabel f\n  jr $ra\n   nop\n')
    monkeypatch.setattr(net, '_seed_for', lambda *a, **kw: '')
    monkeypatch.setattr(seeds, 'generate_from_asm', lambda *a, **kw: f"void {fn['name']}(void) {{ /* base */ }}")
    monkeypatch.setattr('decompnet.app.twin_drafts.enabled', lambda cfg: False)
    monkeypatch.setattr('decompnet.app.draft_return_type.enabled', lambda cfg: False)
    monkeypatch.setattr('decompnet.app.call_hints.enabled', lambda cfg: False)
    monkeypatch.setattr('decompnet.app.draft_cleanup.enabled', lambda cfg: False)
    monkeypatch.setattr('decompnet.app.cheap_draft_repairs.enabled', lambda cfg: True)
    monkeypatch.setattr('decompnet.app.switch_tables.read', lambda *a, **kw: [])
    monkeypatch.setattr('decompnet.app.cheap_draft_repairs.variants', lambda *a, **kw: list(extra_candidates))
    monkeypatch.setattr('decompnet.app.loop_storage_shapes.variants', lambda *a, **kw: [])
    monkeypatch.setattr('decompnet.m2cfix.refine_draft', lambda *a, **kw: None)
    monkeypatch.setattr('decompnet.m2cfix.stack_array', lambda *a, **kw: None)
    monkeypatch.setattr('decomprepair.m2c_field_record_view.variants', lambda *a, **kw: [])
    monkeypatch.setattr('decompnet.app.capture_followup_repairs.callee_evidence', lambda *a, **kw: {})
    monkeypatch.setattr('decompnet.app.recent_capture_repairs.variants', lambda *a, **kw: [])
    monkeypatch.setattr('decomprepair.compiler_shape_repairs.machine_draft_copies', lambda c, *a, **kw: c)
    monkeypatch.setattr('decomprepair.narrow_store_repairs.machine_drafts', lambda c, *a, **kw: c)
    monkeypatch.setattr('decompnet.app.carrier_sequence_repairs.machine_drafts', lambda c, *a, **kw: c)
    monkeypatch.setattr('decompnet.app.initial_draft_repairs.recovery_drafts', lambda *a, **kw: [])
    monkeypatch.setattr('decompnet.app.compile_error_repair.candidates', lambda *a, **kw: [])
    monkeypatch.setattr('decompnet.app.return_repair_autopilot.run', lambda *a, **kw: False)
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda *a, **kw: 4)
    return net, proj, fn, agent


def test_screen_batches_candidates_and_authoritatively_judges_only_winner_and_declined(tmp_path, monkeypatch):
    extras = [
        ('cand_worse', 'void f(void) { /* score:400 */ }'),
        ('cand_best', 'void f(void) { /* score:120 */ }'),
        ('cand_fail', 'void f(void) { /* fail */ }'),
        ('cand_declined', 'void f(void) { /* decline */ }'),
    ]
    net, proj, fn, agent = _setup_tiny_draft(tmp_path, monkeypatch, extra_candidates=extras)
    stage_dir = tmp_path / 'ephemeral-stage'
    stage_dir.mkdir()
    plan_path = str(stage_dir / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage_dir))

    def handler(job):
        src = job['source']
        if 'score:400' in src:
            return {'result': 'scored', 'score': 400, 'exact': False}
        if 'score:120' in src:
            return {'result': 'scored', 'score': 120, 'exact': False}
        if 'fail' in src:
            return {'result': 'failed'}
        if 'decline' in src:
            return {'result': 'declined', 'why': 'test decline'}
        return {'result': 'scored', 'score': 300, 'exact': False}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    compiled = []
    recorded = []

    def fake_compile(p, header, source, f):
        compiled.append(source)
        return types.SimpleNamespace(ok=True, obj=b'obj', log='')

    def fake_eval(f, p, obj):
        return types.SimpleNamespace(code=b'\0\0\0\0', relocs=[]), False, ''

    def fake_diff(target, cand):
        src = compiled[-1]
        sc = 120 if 'score:120' in src else 250
        return types.SimpleNamespace(score=sc, max_score=1000, rows=[], bytes_match=False, percent=100.0 * (1 - sc / 1000))

    def fake_record(f, a, score, source, ctx_ver, matched=False, **kw):
        recorded.append((score, source, matched))

    monkeypatch.setattr(net, '_compile', fake_compile)
    monkeypatch.setattr(net, '_evaluate', fake_eval)
    monkeypatch.setattr(net, '_target_obj', lambda *a: object())
    monkeypatch.setattr('decompnet.scoring.diff', fake_diff)
    monkeypatch.setattr(net, '_record', fake_record)

    outcome = net._autopilot_one(agent, proj, fn['id'])
    assert outcome == 'far'
    # First candidate (`raw_m2c`) went to judge_score, and the remaining 4 went to one judge_batch call
    assert len(server.score_calls) == 1
    assert len(server.batch_calls) == 1
    assert len(server.batch_calls[0][0]) == 4
    # Only the best-scoring candidate + the declined candidate were compiled authoritatively in Python
    assert len(compiled) == 2
    assert 'score:120' in compiled[0]
    assert 'decline' in compiled[1]
    assert len(recorded) == 2
    # Plan evicted and stage dir cleaned up in finally:
    assert server.evicted == [plan_path]
    assert not stage_dir.exists()


def test_screen_hands_only_exact_winner_to_python_and_skips_misses(tmp_path, monkeypatch):
    extras = [
        ('cand_miss', 'void f(void) { /* miss */ }'),
        ('cand_exact', 'void f(void) { /* exact */ }'),
        ('cand_miss2', 'void f(void) { /* miss2 */ }'),
    ]
    net, proj, fn, agent = _setup_tiny_draft(tmp_path, monkeypatch, extra_candidates=extras)
    stage_dir = tmp_path / 'stage-exact'
    stage_dir.mkdir()
    plan_path = str(stage_dir / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage_dir))

    def handler(job):
        if 'exact' in job['source']:
            return {'result': 'scored', 'score': 0, 'exact': True}
        return {'result': 'scored', 'score': 200, 'exact': False}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    compiled = []
    recorded = []
    monkeypatch.setattr(net, '_compile', lambda p, h, src, f: compiled.append(src) or types.SimpleNamespace(ok=True, obj=b'o', log=''))
    monkeypatch.setattr(net, '_evaluate', lambda f, p, obj: (types.SimpleNamespace(code=b'\0', relocs=[]), True, ''))
    monkeypatch.setattr(net, '_record', lambda f, a, score, src, v, matched=False, **kw: recorded.append((score, src, matched)))

    outcome = net._autopilot_one(agent, proj, fn['id'])
    assert outcome == 'match'
    assert len(server.score_calls) == 1
    assert len(server.batch_calls) == 1
    assert len(compiled) == 1 and 'exact' in compiled[0]
    assert recorded and recorded[0][0] == 0 and recorded[0][2] is True
    assert server.evicted == [plan_path]
    assert not stage_dir.exists()


def test_screen_stream_skips_optional_repairs_when_raw_m2c_is_exact(tmp_path, monkeypatch):
    net, proj, fn, agent = _setup_tiny_draft(tmp_path, monkeypatch)
    monkeypatch.setattr('decompnet.app.cheap_draft_repairs.variants',
                        lambda *a, **kw: pytest.fail('optional repairs must not be generated when raw_m2c is exact'))
    stage_dir = tmp_path / 'stage-raw-exact'
    stage_dir.mkdir()
    plan_path = str(stage_dir / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage_dir))

    server = FakeJudgeServer(lambda job: {'result': 'scored', 'score': 0, 'exact': True})
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    compiled = []
    monkeypatch.setattr(net, '_compile', lambda p, h, src, f: compiled.append(src) or types.SimpleNamespace(ok=True, obj=b'o', log=''))
    monkeypatch.setattr(net, '_evaluate', lambda f, p, obj: (types.SimpleNamespace(code=b'\0', relocs=[]), True, ''))
    monkeypatch.setattr(net, '_record', lambda *a, **kw: None)

    outcome = net._autopilot_one(agent, proj, fn['id'])
    assert outcome == 'match'
    assert len(server.score_calls) == 1
    assert server.batch_calls == []
    assert len(compiled) == 1 and '/* base */' in compiled[0]
    assert server.evicted == [plan_path]
    assert not stage_dir.exists()


def test_screen_skips_python_compile_when_existing_best_score_is_not_beaten(tmp_path, monkeypatch):
    extras = [('cand_worse', 'void f(void) { /* worse */ }')]
    net, proj, fn, agent = _setup_tiny_draft(tmp_path, monkeypatch, best_score=50, extra_candidates=extras)
    stage_dir = tmp_path / 'stage-no-improve'
    stage_dir.mkdir()
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (str(stage_dir / 'plan.json'), stage_dir))

    server = FakeJudgeServer(lambda job: {'result': 'scored', 'score': 200, 'exact': False})
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)
    monkeypatch.setattr(net, '_compile', lambda *a, **kw: pytest.fail('must not compile in Python when no candidate improves'))

    outcome = net._autopilot_one(agent, proj, fn['id'])
    assert outcome in ('near', 'far')
    assert len(server.batch_calls) == 1
    assert not stage_dir.exists()


@pytest.mark.parametrize('env_val', ['off', '0', 'false', 'no'])
def test_env_flag_off_falls_back_cleanly_to_python(tmp_path, monkeypatch, env_val):
    extras = [('cand_a', 'void f(void) { /* a */ }')]
    net, proj, fn, agent = _setup_tiny_draft(tmp_path, monkeypatch, extra_candidates=extras)
    monkeypatch.setenv('DECOMP_RUST_DRAFT_JUDGE', env_val)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: pytest.fail('judge_server must not be called when disabled'))

    compiled = []
    monkeypatch.setattr(net, '_compile', lambda p, h, src, f: compiled.append(src) or types.SimpleNamespace(ok=False, obj=None, log='err'))
    outcome = net._autopilot_one(agent, proj, fn['id'])
    assert outcome == 'fail'
    assert len(compiled) == 2


def test_unavailable_judge_server_falls_back_cleanly_to_python(tmp_path, monkeypatch):
    extras = [('cand_a', 'void f(void) { /* a */ }')]
    net, proj, fn, agent = _setup_tiny_draft(tmp_path, monkeypatch, extra_candidates=extras)
    monkeypatch.delenv('DECOMP_RUST_DRAFT_JUDGE', raising=False)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: None)

    compiled = []
    monkeypatch.setattr(net, '_compile', lambda p, h, src, f: compiled.append(src) or types.SimpleNamespace(ok=False, obj=None, log='err'))
    outcome = net._autopilot_one(agent, proj, fn['id'])
    assert outcome == 'fail'
    assert len(compiled) == 2


def test_profile_drafts_prefetches_through_judge_batch_and_respects_env_flag(tmp_path, monkeypatch):
    net = RomNetwork(tmp_path / 'db', tmp_path)
    proj = tiny_game(net)
    fn = net.store.one('SELECT * FROM functions LIMIT 1')
    agent, _ = net.local_agent('autopilot')
    other = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O1'], 'matched': 5}

    stages = tmp_path / 'profile-stages'
    stages.mkdir()

    def fake_prepare(n, slug, name, profile=None):
        st = stages / (profile['flags'][-1] if profile else 'own')
        st.mkdir(exist_ok=True)
        return str(st / 'plan.json'), st

    def handler(job):
        if 'EXACT_BODY' in job['source']:
            return {'result': 'scored', 'score': 0, 'exact': True}
        return {'result': 'scored', 'score': 77, 'exact': False}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(deep_judge_plan, 'prepare', fake_prepare)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)
    monkeypatch.setattr(native_profile_judge, 'wanted', lambda n, slug: None)
    monkeypatch.setattr('decompnet.app.compiler_flags.known', lambda *a: None)
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda *a, **kw: 4)
    monkeypatch.setattr(profile_drafts, '_ready', lambda tc: True)
    monkeypatch.setattr(profile_drafts, 'supported', lambda n, p: True)
    monkeypatch.setattr(profile_drafts, 'texts', lambda n, p, f: [
        ('stored draft', f"void {f['name']}(void) {{ /* miss */ }}"),
        ('fresh draft', f"void {f['name']}(void) {{ /* miss2 */ }}"),
    ])

    python_judges = []
    monkeypatch.setattr(net, '_judge_with', lambda *a, **kw: python_judges.append(a) or (False, types.SimpleNamespace(score=77), ''))

    outcome = profile_drafts.run_one(net, agent, proj, fn, [other])
    assert outcome == 'tried'
    assert len(server.batch_calls) == 1
    assert len(server.batch_calls[0][0]) == 4  # both drafts, under the used profile and its own flags with -g
    assert python_judges == [], 'all misses were answered from judge_batch prefetch without calling Python _judge_with'
    assert server.evicted, 'plan was evicted when profile_session closed'
    assert not any(stages.iterdir()), 'stage directories were cleaned up on exit'

    # Now with DECOMP_RUST_DRAFT_JUDGE=off, native session is skipped and Python _judge_with runs
    other2 = {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-G0', '-mips3', '-O0'], 'matched': 5}
    monkeypatch.setenv('DECOMP_RUST_DRAFT_JUDGE', 'off')
    server.batch_calls.clear()
    outcome2 = profile_drafts.run_one(net, agent, proj, fn, [other2])
    assert outcome2 == 'tried'
    assert server.batch_calls == []
    assert len(python_judges) == 2


# ---- real N64 demo parity test ----------------------------------------------------------------------------------------------

def test_native_draft_screen_matches_python_judge_parity_on_demo_n64(demo, monkeypatch):  # noqa: F811
    net, slug, symbols = demo
    proj = net.project_row(slug)
    name, source = _function(net, slug, symbols, 'checksum_save')
    fn = net._function(name, slug)
    exe = _gateway()
    monkeypatch.setattr(rust_permuter, 'program', lambda: exe)
    monkeypatch.delenv('DECOMP_RUST_DRAFT_JUDGE', raising=False)
    monkeypatch.delenv('DECOMP_RUST_JUDGE', raising=False)

    candidates = [
        ('far_miss', source.replace('sum = 0x1234', 'sum = 0x9999').replace('(sum << 5) + sum', '(sum << 3) + sum')),
        ('near_miss', source.replace('sum = 0x1234', 'sum = 0x4321')),
        ('broken', 'int broken( {'),
        ('exact', source),
    ]

    # Screen with real rust-deep-lanes judge_batch
    screened = native_draft_judge.screen(net, proj, fn, candidates)
    assert screened is not None
    assert screened['exact'] == ('exact', source)
    assert screened['best'] is not None
    assert screened['best'][0] == 'near_miss'
    assert len(screened['failed']) == 1 and screened['failed'][0][0] == 'broken'
    assert screened['declined'] == []

    # Verify exact score parity on non-exact candidates against Python _judge_with
    own = net.cfg(proj)['compiler']
    py_scores = {}
    for family, text in candidates[:2]:
        exact, diff, _ = net._judge_with(proj, fn, own['toolchain'], list(own['flags']), text)
        assert not exact and diff is not None
        py_scores[family] = max(1, diff.score)
    assert screened['best'][2] == min(py_scores.values())
    assert screened['best'][0] == min(py_scores, key=py_scores.get)

    # Also verify without the exact candidate: winner is near_miss with exact Python score
    screened_misses = native_draft_judge.screen(net, proj, fn, candidates[:3])
    assert screened_misses is not None
    assert screened_misses['exact'] is None
    assert screened_misses['best'] == ('near_miss', candidates[1][1], py_scores['near_miss'])
    assert screened_misses['scored_count'] == 2
