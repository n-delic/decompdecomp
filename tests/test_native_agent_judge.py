"""Tests for native Rust screening in ROM-mode agent compile tools (`compile_variants`, `try_local_repairs`,
`score_permutations`, and `prove_chain`)."""
from __future__ import annotations

import json

import pytest

from decompnet.app import (
    agent_evidence,
    agent_tokens,
    deep_judge_plan,
    judge_pool,
    native_agent_judge,
    prove_chain,
    rust_permuter,
    score_permutations,
    tools,
)
from tests.test_claims import _game
from tests.test_consoles import _function
from tests.test_deep_judge_plan import _gateway, demo  # noqa: F401
from tests.test_native_draft_judge import FakeJudgeServer

# ---- unit tests for select_for_python --------------------------------------------------------------------------------------

def test_select_for_python_skips_non_improving_misses_and_picks_only_winner_or_errors():
    replies = [
        {'result': 'scored', 'score': 120, 'exact': False, 'rows': [], 'problems': []},
        {'result': 'scored', 'score': 100, 'exact': False, 'rows': [], 'problems': []},
        {'result': 'scored', 'score': 150, 'exact': False, 'rows': [], 'problems': []},
    ]
    assert native_agent_judge.select_for_python(replies, base_score=100, saved_best=100) == set()

    # Best improving candidate (lowest score) is selected when multiple improve
    replies_imp = [
        {'result': 'scored', 'score': 80, 'exact': False, 'rows': [], 'problems': []},
        {'result': 'scored', 'score': 40, 'exact': False, 'rows': [], 'problems': []},
        {'result': 'scored', 'score': 120, 'exact': False, 'rows': [], 'problems': []},
    ]
    assert native_agent_judge.select_for_python(replies_imp, base_score=100, saved_best=100) == {1}

    # Exact match takes precedence over improving misses; only the FIRST exact match is selected
    replies_exact = [
        {'result': 'scored', 'score': 40, 'exact': False, 'rows': [], 'problems': []},
        {'result': 'scored', 'score': 0, 'exact': True, 'rows': [], 'problems': []},
        {'result': 'scored', 'score': 0, 'exact': True, 'rows': [], 'problems': []},
    ]
    assert native_agent_judge.select_for_python(replies_exact, base_score=100, saved_best=100) == {1}

    # Failed, rejected, declined, None, and link-problem replies always route to Python for diagnostics
    replies_err = [
        {'result': 'scored', 'score': 120, 'exact': False, 'rows': [], 'problems': []},
        {'result': 'failed'},
        {'result': 'declined', 'why': 'unsupported'},
        {'result': 'scored', 'score': 110, 'exact': False, 'rows': [], 'problems': ['unresolved sym']},
        None,
    ]
    assert native_agent_judge.select_for_python(replies_err, base_score=100, saved_best=100) == {1, 2, 3, 4}


# ---- unit tests for compile_variants / agent_tokens.variants ---------------------------------------------------------------

def _setup_rom_variants(tmp_path, monkeypatch, *, start_score=100):
    net, _ = _game(tmp_path, [('f', 10, 'open')])
    agent, _ = net.local_agent('solver')
    source = 'int f(void) {\n    return 1;\n}\n'
    with net.store.tx() as db:
        db.execute(
            'UPDATE projects SET config=?',
            (json.dumps({'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}}),),
        )
        db.execute('UPDATE functions SET best_source=?, best_score=? WHERE name=?', (source, start_score, 'f'))
    net.claim_row(agent, 'game', 'f')
    fn = net._function('f', 'game')
    net._record(fn, agent, start_score, source, 1)
    monkeypatch.setattr(agent_evidence, 'preflight', lambda *a: None)
    monkeypatch.setattr(agent_evidence, 'baseline', lambda *a: {'source': source, 'score': start_score, 'rows': [('i', 'li $v0, 9', 'li $v0, 1')], 'verified': True})
    monkeypatch.setattr(agent_evidence, 'build_key', lambda *a: ('scope-1', 'h', 0))
    monkeypatch.setattr('decompnet.app.deep_throughput.width', lambda *a, **kw: 4)
    _, rev = agent_tokens.candidate(net, agent, 'game', 'f')
    return net, agent, fn, source, rev


def test_compile_variants_skips_python_on_all_non_improving_misses(tmp_path, monkeypatch):
    net, agent, fn, source, rev = _setup_rom_variants(tmp_path, monkeypatch, start_score=100)
    stage_dir = tmp_path / 'stage-variants-miss'
    stage_dir.mkdir()
    plan_path = str(stage_dir / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage_dir))

    def handler(job):
        score = 120 if 'return 2' in job['source'] else 110
        return {'result': 'scored', 'score': score, 'exact': False, 'output': f'rs1:{score}',
                'rows': [['i', 'li $v0, 9', f'li $v0, {score}']], 'problems': []}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)
    monkeypatch.setattr(tools, '_compile', lambda *a, **kw: pytest.fail('must not call Python _compile on non-improving misses'))

    out = tools.call(net, agent, 'game', 'compile_variants', {
        'function': 'f',
        'revision': rev,
        'patches': [
            {'old': 'return 1;', 'new': 'return 2;'},
            {'old': 'return 1;', 'new': 'return 3;'},
        ],
    })
    assert len(server.batch_calls) == 1
    assert len(server.batch_calls[0][0]) == 2
    assert all(job.get('detail') is True for job in server.batch_calls[0][0])
    assert 'last submitted variant 2' in out
    assert 'score 120' in out and 'score 110' in out
    assert 'starting candidate retained' in out
    assert server.evicted == [plan_path]
    assert not stage_dir.exists()


def test_compile_variants_sends_only_improving_winner_and_compile_errors_to_python(tmp_path, monkeypatch):
    net, agent, fn, source, rev = _setup_rom_variants(tmp_path, monkeypatch, start_score=100)
    stage_dir = tmp_path / 'stage-variants-mix'
    stage_dir.mkdir()
    plan_path = str(stage_dir / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage_dir))

    def handler(job):
        src = job['source']
        if 'return 2' in src:
            return {'result': 'scored', 'score': 130, 'exact': False, 'output': 'rs1:130',
                    'rows': [['i', 'li $v0, 9', 'li $v0, 2']], 'problems': []}
        if 'return 3' in src:
            return {'result': 'scored', 'score': 40, 'exact': False, 'output': 'rs1:40',
                    'rows': [['i', 'li $v0, 9', 'li $v0, 3']], 'problems': []}
        if 'syntax_err' in src:
            return {'result': 'failed'}
        return {'result': 'scored', 'score': 150, 'exact': False, 'output': 'rs1:150',
                'rows': [['i', 'li $v0, 9', 'li $v0, 4']], 'problems': []}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    compiled = []

    def fake_compile(net_, agent_, slug_, fn_name, src):
        compiled.append(src)
        if 'syntax_err' in src:
            net_._agent_outcomes = getattr(net_, '_agent_outcomes', {})
            net_._agent_outcomes[agent_.id, fn['id']] = {'source': src, 'score': None, 'rows': None}
            return '❌ COMPILE ERROR\nfunc.c:2: parse error before syntax_err'
        net_._record(fn, agent_, 40, src, 1)
        net_._agent_outcomes = getattr(net_, '_agent_outcomes', {})
        net_._agent_outcomes[agent_.id, fn['id']] = {
            'source': src, 'score': 40, 'rows': [('i', 'li $v0, 9', 'li $v0, 3')],
            'warnings': '', 'input_scope': 'scope-1',
        }
        return 'score 40'

    monkeypatch.setattr(tools, '_compile', fake_compile)

    out = tools.call(net, agent, 'game', 'compile_variants', {
        'function': 'f',
        'revision': rev,
        'patches': [
            {'old': 'return 1;', 'new': 'return 2;'},
            {'old': 'return 1;', 'new': 'return 3;'},
            {'old': 'return 1;', 'new': 'syntax_err;'},
            {'old': 'return 1;', 'new': 'return 4;'},
        ],
    })
    assert len(server.batch_calls) == 1
    assert len(compiled) == 2
    assert 'return 3;' in compiled[0]
    assert 'syntax_err;' in compiled[1]
    assert 'parse error before syntax_err' in out
    assert 'best scored variant 2' in out
    assert server.evicted == [plan_path]
    assert not stage_dir.exists()


@pytest.mark.parametrize('env_val', ['off', '0', 'false', 'no'])
def test_env_flag_off_disables_native_agent_judge_cleanly(tmp_path, monkeypatch, env_val):
    net, agent, fn, source, rev = _setup_rom_variants(tmp_path, monkeypatch, start_score=100)
    monkeypatch.setenv('DECOMP_RUST_AGENT_JUDGE', env_val)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: pytest.fail('judge_server must not be called when disabled'))

    compiled = []

    def fake_compile(net_, agent_, slug_, fn_name, src):
        compiled.append(src)
        net_._record(fn, agent_, 120, src, 1)
        net_._agent_outcomes = getattr(net_, '_agent_outcomes', {})
        net_._agent_outcomes[agent_.id, fn['id']] = {'source': src, 'score': 120, 'rows': []}
        return 'score 120'

    monkeypatch.setattr(tools, '_compile', fake_compile)
    out = tools.call(net, agent, 'game', 'compile_variants', {
        'function': 'f',
        'revision': rev,
        'patches': [{'old': 'return 1;', 'new': 'return 2;'}],
    })
    assert len(compiled) == 1
    assert 'last submitted variant 1' in out


# ---- unit tests for score_permutations and prove_chain ---------------------------------------------------------------------

def test_score_permutations_uses_native_judge_batch_without_spawning_judge_pool(tmp_path, monkeypatch):
    net, agent, fn, source, rev = _setup_rom_variants(tmp_path, monkeypatch, start_score=100)
    src = 'void f(void) {\n    a = 1;\n    b = 2;\n    c = 3;\n}\n'
    with net.store.tx() as db:
        db.execute('UPDATE functions SET best_source=?, best_score=100 WHERE id=?', (src, fn['id']))
    net._record(fn, agent, 100, src, 1)
    _, rev = agent_tokens.candidate(net, agent, 'game', 'f')

    stage_dir = tmp_path / 'stage-score-perm'
    stage_dir.mkdir()
    plan_path = str(stage_dir / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage_dir))

    def handler(job):
        if job['source'].index('c = 3;') < job['source'].index('a = 1;'):
            return {'result': 'scored', 'score': 20, 'exact': False}
        return {'result': 'scored', 'score': 110, 'exact': False}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)
    monkeypatch.setattr(judge_pool, 'JudgePool', lambda *a, **kw: pytest.fail('JudgePool must not spawn when native judge handles all candidates'))

    compiled = []
    monkeypatch.setattr(tools, '_compile', lambda net_, agent_, slug_, fn_name, cand: compiled.append(cand) or 'recorded score 20')

    out = score_permutations.run(net, agent, 'game', 'f', rev, statements=['a = 1;', 'b = 2;', 'c = 3;'])
    assert len(server.batch_calls) == 1
    assert len(server.batch_calls[0][0]) == 5
    assert all(not job.get('detail') for job in server.batch_calls[0][0])
    assert len(compiled) == 1
    assert 'Best 20' in out and 'recorded score 20' in out
    assert server.evicted == [plan_path]
    assert not stage_dir.exists()


def test_prove_chain_uses_native_judge_batch_without_spawning_judge_pool(tmp_path, monkeypatch):
    net, agent, fn, source, rev = _setup_rom_variants(tmp_path, monkeypatch, start_score=100)
    stage_dir = tmp_path / 'stage-prove-chain'
    stage_dir.mkdir()
    plan_path = str(stage_dir / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan_path, stage_dir))

    def handler(job):
        if 'return 2;' in job['source']:
            return {'result': 'scored', 'score': 0, 'exact': True}
        return {'result': 'scored', 'score': 100, 'exact': False}

    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)
    monkeypatch.setattr(judge_pool, 'JudgePool', lambda *a, **kw: pytest.fail('JudgePool must not spawn when native judge handles all candidates'))
    monkeypatch.setattr(prove_chain, 'generator', lambda *a, **kw: (lambda s: [('fam_a', s.replace('return 1;', 'return 2;'))]))

    compiled = []
    monkeypatch.setattr(tools, '_compile', lambda net_, agent_, slug_, fn_name, cand: compiled.append(cand) or 'MATCH!')

    out = prove_chain.run(net, agent, 'game', 'f', rev, families=['fam_a'], steps=2, children=4, max_judged=10)
    assert len(server.batch_calls) >= 2
    assert len(compiled) == 1 and 'return 2;' in compiled[0]
    assert 'Final 0' in out and 'MATCH!' in out
    assert server.evicted == [plan_path]
    assert not stage_dir.exists()


# ---- real N64 demo (KMC GCC) parity tests ----------------------------------------------------------------------------------

def test_compile_variants_and_score_permutations_parity_on_demo_n64(demo, monkeypatch):  # noqa: F811
    net, slug, symbols = demo
    name, exact = _function(net, slug, symbols, 'checksum_save')
    exe = rust_permuter.program() or _gateway()
    monkeypatch.setattr(rust_permuter, 'program', lambda: exe)
    monkeypatch.delenv('DECOMP_RUST_AGENT_JUDGE', raising=False)
    monkeypatch.delenv('DECOMP_RUST_JUDGE', raising=False)

    start_source = exact.replace('sum = 0x1234', 'sum = 0x4321')
    agent, _ = net.local_agent('parity-agent')
    net.claim_row(agent, slug, name)
    fn = net._function(name, slug)
    # Record a starting attempt so baseline is verified
    tools._compile(net, agent, slug, name, start_source)
    fn = net._function(name, slug)
    start_score = fn['best_score']
    assert start_score is not None and start_score > 0
    _, rev = agent_tokens.candidate(net, agent, slug, name)

    # 1. Screen non-improving misses + worse candidates via compile_variants (native vs Python)
    miss_patches = [
        {'old': 'sum = 0x4321', 'new': 'sum = 0x5555'},
        {'old': 'sum = 0x4321', 'new': 'sum = 0x6666'},
        {'old': '(sum << 5) + sum', 'new': '(sum << 3) + sum'},
    ]
    out_native = tools.call(net, agent, slug, 'compile_variants', {
        'function': name, 'revision': rev, 'patches': miss_patches,
    })
    obs_native = [o['score'] for o in net._local_trial_observations[agent.id, fn['id']]]

    monkeypatch.setenv('DECOMP_RUST_AGENT_JUDGE', 'off')
    out_python = tools.call(net, agent, slug, 'compile_variants', {
        'function': name, 'revision': rev, 'patches': miss_patches,
    })
    obs_python = [o['score'] for o in net._local_trial_observations[agent.id, fn['id']]]

    assert obs_native == obs_python
    assert 'starting candidate retained' in out_native and 'starting candidate retained' in out_python
    assert 'last submitted variant 3' in out_native and 'last submitted variant 3' in out_python

    # 2. score_permutations on patches (native Rust vs Python)
    monkeypatch.delenv('DECOMP_RUST_AGENT_JUDGE', raising=False)
    perm_patches = [
        {'old': 'sum = 0x4321', 'new': 'sum = 0x5555'},
        {'old': '(sum << 5) + sum', 'new': '(sum << 3) + sum'},
    ]
    perm_native = score_permutations.run(net, agent, slug, name, rev, patches=perm_patches)
    assert 'Judged 3 of 3 candidates' in perm_native
    assert 'nothing saved' in perm_native

    # Verify exact match through compile_variants still matches authoritatively
    out_match = tools.call(net, agent, slug, 'compile_variants', {
        'function': name,
        'revision': rev,
        'patches': [
            {'old': 'sum = 0x4321', 'new': 'sum = 0x5555'},
            {'old': 'sum = 0x4321', 'new': 'sum = 0x1234'},
        ],
    })
    assert 'MATCH! verified by normal judge' in out_match
    assert net._function(name, slug)['status'] == 'matched'
