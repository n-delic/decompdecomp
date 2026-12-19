"""An agent's compile_and_diff of a ROM-mode function: a miss that doesn't improve the function is scored by the gateway's
native judge and recorded by the app; everything else goes to the app's judge (app/native_compile_and_diff.py)."""
from __future__ import annotations

import json

import pytest

from decompnet.app import deep_judge_plan, native_compile_and_diff, rust_permuter, tools
from tests.test_claims import _game
from tests.test_deep_judge_plan import demo  # noqa: F401 - the module-scoped N64 demo fixture
from tests.test_native_draft_judge import FakeJudgeServer

SOURCE = 'int f(void) {\n    return 1;\n}\n'


class AppJudged(Exception):
    """The app's own judge was asked."""


def _setup(tmp_path, monkeypatch, handler, *, best=100):
    net, _ = _game(tmp_path, [('f', 10, 'open')])
    agent, _ = net.local_agent('solver')
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?', (json.dumps(
            {'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}}),))
        db.execute('UPDATE functions SET best_source=?, best_score=? WHERE name=?', (SOURCE, best, 'f'))
        db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                   "VALUES(1,1,'',NULL,'',0,'')")
    net.claim_row(agent, 'game', 'f')
    stage = tmp_path / 'stage'
    stage.mkdir()
    plan = str(stage / 'plan.json')
    monkeypatch.setattr(deep_judge_plan, 'prepare', lambda n, slug, name, profile=None: (plan, stage))
    server = FakeJudgeServer(handler)
    monkeypatch.setattr(rust_permuter, 'judge_server', lambda exe=None: server)

    def app_judge(*a, **k):
        raise AppJudged()
    monkeypatch.setattr(net, '_attempt_compilation', app_judge)
    return net, agent, server, plan, stage


def _miss(score, rows=None, **extra):
    return lambda job: {'result': 'scored', 'score': score, 'exact': False, 'output': f'rs1:{score}',
                        'rows': rows or [[' ', 'addiu $sp, $sp, -8', 'addiu $sp, $sp, -8'],
                                         ['|', 'li $v0, 9', 'li $v0, 2']], 'problems': [], **extra}


def _compile(net, agent, source):
    return tools.call(net, agent, 'game', 'compile_and_diff', {'function': 'f', 'source': source})


def test_a_miss_that_does_not_improve_is_scored_natively_and_recorded(tmp_path, monkeypatch):
    net, agent, server, plan, stage = _setup(tmp_path, monkeypatch, _miss(120))
    source = SOURCE.replace('return 1', 'return 2')
    out = _compile(net, agent, source)
    assert 'score 120' in out and native_compile_and_diff.NOTE in out
    assert 'best so far 100' in out and 'li $v0, 2' in out
    assert 'Budget: 2/3 without improvement remaining' in out  # the move-on count, as for any compile
    fn = net._function('f', 'game')
    row = net.project_store('game').one('SELECT score,source,via FROM attempts WHERE function_id=? ORDER BY id DESC', fn['id'])
    assert (row['score'], row['source'], row['via']) == (120, source, 'agent')
    assert fn['best_score'] == 100  # a miss never replaces the best
    assert net._last_diffs[(agent.id, fn['id'])][0][1] == ('|', 'li $v0, 9', 'li $v0, 2')  # last_diff has its rows
    assert server.batch_calls[0][0][0]['detail'] is True
    assert server.evicted == [plan] and not stage.exists()


@pytest.mark.parametrize('reply', [
    {'result': 'scored', 'score': 40, 'exact': False, 'rows': [['|', 'a', 'b']], 'problems': []},  # improves the best
    {'result': 'scored', 'score': 0, 'exact': True, 'rows': [[' ', 'a', 'a']], 'problems': []},  # a match
    {'result': 'scored', 'score': 120, 'exact': False, 'rows': [['|', 'a', 'b']], 'problems': ['unresolved x']},
    {'result': 'scored', 'score': 5, 'exact': False, 'rows': [[' ', 'a', 'a']], 'problems': []},  # bytes differ, reads same
    {'result': 'failed'},  # the compiler's messages come from the app
    {'result': 'rejected'},
    {'result': 'declined', 'why': 'renamed function'},
    None,
])
def test_everything_but_a_plain_miss_goes_to_the_app(tmp_path, monkeypatch, reply):
    net, agent, server, plan, stage = _setup(tmp_path, monkeypatch, lambda job: reply, best=100 if reply is None or
                                             reply.get('score') != 5 else 1)
    with pytest.raises(Exception) as caught:
        _compile(net, agent, SOURCE.replace('return 1', 'return 3'))
    assert 'AppJudged' in repr(caught.value) or isinstance(caught.value, AppJudged)
    assert server.evicted == [plan] and not stage.exists()


def test_the_same_source_again_is_the_apps_repeat(tmp_path, monkeypatch):
    net, agent, server, *_ = _setup(tmp_path, monkeypatch, _miss(120))
    source = SOURCE.replace('return 1', 'return 2')
    _compile(net, agent, source)
    with pytest.raises(Exception) as caught:
        _compile(net, agent, source)
    assert 'AppJudged' in repr(caught.value) or isinstance(caught.value, AppJudged)
    assert len(server.batch_calls) == 1


def test_a_function_without_a_best_score_goes_to_the_app(tmp_path, monkeypatch):
    net, agent, server, *_ = _setup(tmp_path, monkeypatch, _miss(120), best=None)
    with pytest.raises(Exception):
        _compile(net, agent, SOURCE.replace('return 1', 'return 2'))
    assert server.batch_calls == []


def test_the_apps_own_attempts_are_never_screened(tmp_path, monkeypatch):
    """Autopilot, polishing and rechecks call net.attempt outside an agent's tool call."""
    net, agent, server, *_ = _setup(tmp_path, monkeypatch, _miss(120))
    with pytest.raises(AppJudged):
        net.compile_and_diff(agent, 'f', SOURCE.replace('return 1', 'return 2'), 'game')
    assert server.batch_calls == []


@pytest.mark.parametrize('variable', ['DECOMP_RUST_COMPILE_AND_DIFF', 'DECOMP_RUST_AGENT_JUDGE', 'DECOMP_RUST_JUDGE'])
def test_switched_off(tmp_path, monkeypatch, variable):
    net, agent, server, *_ = _setup(tmp_path, monkeypatch, _miss(120))
    monkeypatch.setenv(variable, 'off')
    with pytest.raises(Exception):
        _compile(net, agent, SOURCE.replace('return 1', 'return 2'))
    assert server.batch_calls == []


# ---- the real gateway and compiler on the N64 demo --------------------------------------------------------------------

def test_demo_miss_scores_as_the_apps_judge_scores_it(demo, monkeypatch):  # noqa: F811
    from tests.test_deep_judge_plan import _gateway, app_score
    monkeypatch.setenv('DECOMP_MCP_GATEWAY', str(_gateway()))
    net, slug, _ = demo
    agent, _ = net.local_agent('native-compile-and-diff')
    name = net.project_store(slug).one("SELECT name FROM functions WHERE status='open' ORDER BY n_insns DESC")['name']
    net.claim_row(agent, slug, name)
    first, second = (f'int {name}(int a) {{ return a + {i}; }}\n' for i in (3, 4))
    if rust_permuter.judge_server(rust_permuter.program()) is None:
        pytest.skip('the gateway cannot judge here (deep-lanes judge_score)')
    tools.call(net, agent, slug, 'compile_and_diff', {'function': name, 'source': first})  # sets the best
    out = tools.call(net, agent, slug, 'compile_and_diff', {'function': name, 'source': second})
    assert native_compile_and_diff.NOTE in out, out[:600]
    fn = net._function(name, slug)
    recorded = net.project_store(slug).one('SELECT score FROM attempts WHERE function_id=? AND source=?', fn['id'], second)
    assert recorded['score'] == app_score(net, slug, name, second)

