import json

import pytest

from decompnet.app import agent_local_pass, agent_tokens, tools
from tests.test_claims import _game
from tests.test_rom import built  # noqa: F401


def test_pass_honors_explicit_disable_and_returns_selected_revision_without_recursive_tools(tmp_path,monkeypatch):
    net,pid=_game(tmp_path,[('f',10,'open')]);agent,_=net.local_agent('solver')
    source='int f(){return 1;}'
    with net.store.tx() as db:
        db.execute('UPDATE functions SET best_source=?,best_score=10',(source,))
        db.execute('UPDATE projects SET config=?',(json.dumps({'kind':'rom'}),))
    net.claim_row(agent,'game','f');fn=net._function('f','game')
    net._agent_outcomes={(agent.id,fn['id']):{'source':source,'score':10,'rows':[('i','li $v0,2','li $v0,1')]}}
    seen=[]
    def run(net,a,slug,function,revision,**kwargs):
        seen.append(kwargs)
        net._record(fn,a,5,'int f(){return 2;}',0)
        agent_tokens.outcome(net,a,fn,'int f(){return 2;}','score 5')
    monkeypatch.setattr(agent_local_pass.local_experiments,'run',run)
    text='score 10\nBudget: old; Candidate revision old.'
    agent_local_pass.configure(net,{'agent_local_enabled':False})
    assert agent_local_pass.after_tool(net,agent,'game','compile_patch',{'function':'f'},text)==text
    agent_local_pass.configure(net,{'agent_local_enabled':True,'agent_local_trials':2,'agent_local_seconds':3})
    result=agent_local_pass.after_tool(net,agent,'game','compile_patch',{'function':'f'},text)
    assert len(seen)==1 and seen[0]['max_trials']==2 and seen[0]['seconds']==3
    assert 'return 2' in result and 'selected an improvement' in result and 'Candidate revision old' not in result
    assert 'automatic agent local pass'==seen[0]['provenance_kind']
    assert agent_local_pass.after_tool(net,agent,'game','try_local_repairs',{'function':'f'},text)==text


def test_shared_dispatch_runs_pass_for_api_and_mcp_entry_points(monkeypatch):
    from decompnet.app import tool_policy

    monkeypatch.setattr(tool_policy, 'record', lambda *a, **kw: None)
    seen=[]
    monkeypatch.setitem(tools.HANDLERS,'project_info',lambda *a,**kw:'facts')
    monkeypatch.setattr(tools,'project_tools',lambda *a,**kw:['project_info'])
    monkeypatch.setattr(agent_local_pass,'submit',lambda *args:seen.append(args[3]) or args[-1](*args[:3]))
    from types import SimpleNamespace
    assert tools._dispatch(SimpleNamespace(),SimpleNamespace(id=1),'game','project_info',{})=='facts'
    assert seen==['project_info']


def test_generated_trials_share_the_stall_budget_and_skip_closed_or_wide_misses(tmp_path,monkeypatch):
    net,_=_game(tmp_path,[('f',10,'open')]);a,_=net.local_agent('solver')
    source='int f(){return 1;}'
    net.claim_row(a,'game','f');fn=net._function('f','game')
    net._agent_outcomes={(a.id,fn['id']):{'source':source,'score':1000}}
    agent_local_pass.configure(net,{'agent_local_enabled':True})
    def unexpected(*args,**kwargs):raise AssertionError('must not run a local search')
    monkeypatch.setattr(agent_local_pass.local_experiments,'run',unexpected)
    assert agent_local_pass.after_tool(net,a,'game','compile_and_diff',{'function':'f'},'score 1000')=='score 1000'
    net._agent_outcomes[a.id,fn['id']]['score']=1
    monkeypatch.setattr(net,'attempt_limit_note',lambda *args:'budget exhausted')
    assert agent_local_pass.after_tool(net,a,'game','compile_patch',{'function':'f'},'score 1')=='score 1'


def test_time_exhausted_during_baseline_does_not_submit_a_variant(tmp_path,monkeypatch):
    net,_=_game(tmp_path,[('f',10,'open')]);a,_=net.local_agent('solver');source='int f(){return 1;}'
    with net.store.tx() as db:db.execute('UPDATE functions SET best_source=?',(source,))
    net.claim_row(a,'game','f');_,revision=agent_tokens.candidate(net,a,'game','f')
    from types import SimpleNamespace
    times=iter([0,6])
    monkeypatch.setattr(agent_local_pass.local_experiments,'time',SimpleNamespace(monotonic=lambda:next(times)))
    monkeypatch.setattr(agent_local_pass.local_experiments.agent_evidence,'preflight',lambda *a:None)
    result=agent_local_pass.local_experiments.run(net,a,'game','f',revision,seconds=5)
    assert 'time budget reached' in result
    assert net.store.one('SELECT COUNT(*) AS n FROM attempts')['n']==0


def test_real_compile_submission_can_match_in_the_local_pass(tmp_path,monkeypatch,built):  # noqa: F811
    from decompnet.app.engine import RomNetwork

    from .test_app_engine import DAMAGE

    net=RomNetwork(tmp_path/'decomp.db',tmp_path)
    slug=net.import_rom(built,confirmed=True,log=lambda *_:None)
    monkeypatch.setattr(net.twins,'after_match',lambda *args:None)
    a,_=net.local_agent('solver');name='func_80000808'
    net.claim_row(a,slug,name)
    previous = DAMAGE.replace('= 60;', '= 62;')
    assert 'score 300' in tools.call(net, a, slug, 'compile_and_diff', {'function': name, 'source': previous})

    def proposals(net, agent, slug, fn, source, revision, requested):
        if 'target_constant' not in requested:
            return {}
        sources = [DAMAGE.replace('= 60;', f'= {value};') for value in (62, 63, 64, 60, 65)]
        return {'target_constant': sources}

    monkeypatch.setattr(agent_local_pass.local_experiments, '_available', proposals)
    agent_local_pass.configure(net, {'agent_local_seconds': 15})
    result=tools.call(net,a,slug,'compile_and_diff',{'function':name,'source':DAMAGE.replace('= 60;','= 61;')})
    assert 'Automatic local pass: 3 compile attempts' in result and 'MATCH! Saved by the normal judge' in result,result
    assert 'score 300' in result and 'Submission before the local pass:' in result
    attempts = net.store.all('SELECT source FROM attempts ORDER BY id')
    assert len(attempts) == 5 and sum(row['source'] == previous for row in attempts) == 1
    fn=net._function(name,slug)
    assert fn['status']=='matched' and fn['matched_source']==DAMAGE
    provenance=net.store.one('SELECT provenance FROM repair_attempt_provenance ORDER BY attempt_id DESC LIMIT 1')
    assert 'automatic agent local pass' in provenance['provenance'] and 'target_constant' in provenance['provenance']

    capture=net.store.one('SELECT status FROM repair_examples ORDER BY id DESC LIMIT 1')
    assert capture['status']=='implemented'


def test_optional_repair_failure_preserves_compile_reply(tmp_path, monkeypatch, caplog):
    net, _ = _game(tmp_path, [('f', 10, 'open')])
    agent, _ = net.local_agent('solver')
    source = 'int f(void){return 1;}'
    fn = net.claim_row(agent, 'game', 'f')
    net._record(fn, agent, 10, source, 0)
    net._agent_outcomes = {(agent.id, fn['id']): {'source': source, 'score': 10, 'rows': [('i','li $v0,2','li $v0,1')]}}
    agent_local_pass.configure(net, {'agent_local_enabled': True})

    def fail(*args, **kwargs):
        raise UnboundLocalError('test generator error')

    monkeypatch.setattr(agent_local_pass.local_experiments, 'run', fail)
    reply = agent_local_pass.after_tool(net, agent, 'game', 'compile_patch', {'function': 'f'}, 'score 10')
    assert reply.startswith('score 10\n')
    assert 'Your submission was judged' in reply
    assert 'test generator error' in caplog.text
    assert net._function('f', 'game')['best_score'] == 10


@pytest.mark.parametrize("best, previous_score, marker, scope, score, expected", [
    (None, None, 'i', 'build', 10, True),
    (60, 60, 'i', 'build', 10, True),
    (10, 10, 'i', 'build', 10, True),
    (10, 10, 'same', 'build', 10, False),
    (10, 10, 'i', 'different-build', 10, False),
    (10, 10, 'i', 'build', 20, False),
    (None, None, 'i', 'build', 100, False),
    (None, None, 'r', 'build', 100, True),
    (10, 10, 'i', 'build', 5, False),
    (10, 10, 'i', 'build', 0, False),
])
def test_promising_compiles_use_pre_submission_best_and_build_scope(best, previous_score, marker, scope, score, expected):
    old_rows = [('i', 'target', 'previous')]
    rows = old_rows if marker == 'same' else [(marker, 'target', 'new')]
    previous = {'score': previous_score, 'input_scope': 'build', 'rows': old_rows}
    measured = {'score': score, 'input_scope': scope, 'rows': rows}
    assert agent_local_pass.promising(best, previous, measured) is expected


def test_automatic_repairs_skip_a_stale_build_instead_of_recompiling(tmp_path, monkeypatch):
    net, _ = _game(tmp_path, [('f', 10, 'open')])
    agent, _ = net.local_agent('solver')
    source = 'int f(void){return 1;}'
    fn = net.claim_row(agent, 'game', 'f')
    net._record(fn, agent, 10, source, 0)
    _, revision = agent_tokens.candidate(net, agent, 'game', 'f')
    submission = {'source': source, 'score': 10, 'rows': [('i', 'target', 'candidate')], 'input_scope': 'old-build'}

    monkeypatch.setattr(agent_local_pass.local_experiments.agent_evidence, 'preflight',
                        lambda *args: pytest.fail('Automatic repair must not recompile the stale baseline'))
    monkeypatch.setattr(agent_local_pass.local_experiments, 'available',
                        lambda *args, **kwargs: pytest.fail('Automatic repair must not generate against stale inputs'))
    reply = agent_local_pass.local_experiments.run(net, agent, 'game', 'f', revision, submission=submission)
    assert 'Build inputs or candidate changed' in reply
    assert net.store.one('SELECT COUNT(*) AS n FROM attempts')['n'] == 1


def test_finishing_queue_uses_real_three_try_pass(tmp_path):
    from decompnet import toolchains
    from decompnet.app import automatic_assignment
    from tools.benchmark_agent_repairs import setup

    if not toolchains.installed('gcc-2.7.2-kmc'):
        pytest.skip('needs gcc-2.7.2-kmc')
    net = setup(tmp_path)
    agent, _ = net.local_agent('finisher')
    with net.store.tx() as db:
        db.execute("UPDATE functions SET best_score=700,best_source='int add_immediate(int x) { return 0; }' "
                   "WHERE name='add_immediate'")
    net.set_selection('bench', agent.name, {'strategy': 'finishing'})
    agent_local_pass.configure(net, {})
    assert 'add_immediate' in automatic_assignment.claim(net, agent, 'bench')
    reply = tools.call(net, agent, 'bench', 'compile_and_diff',
                       {'function': 'add_immediate', 'source': 'int add_immediate(int x) { return x + 61; }'})
    assert 'Automatic local pass:' in reply and 'MATCH! Saved by the normal judge' in reply
    assert net._function('add_immediate', 'bench')['status'] == 'matched'
