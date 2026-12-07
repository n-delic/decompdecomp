"""Different models can work separate queues without changing claims already in progress."""
import json

import pytest

from decompnet.app.engine import RomNetwork
from decompnet.network import Network, NetworkError
from tests.test_claims import _game


@pytest.fixture
def net(tmp_path):
    net = RomNetwork(tmp_path / 'app.db', tmp_path)
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                         ('game', 'Game', 'mips', str(tmp_path), json.dumps({'kind': 'rom'}))).lastrowid
        # small: 90%, middle: 50%, large: unscored. All are synthetic bookkeeping rows.
        for name, n, score, attempts in [('small', 10, 100, 2), ('middle', 100, 5000, 1), ('large', 500, None, 0)]:
            db.execute('INSERT INTO functions(project_id,name,n_insns,size,best_score,attempts) VALUES(?,?,?,?,?,?)',
                       (pid, name, n, n * 4, score, attempts))
    return net


def test_models_get_independent_enforced_strategies(net):
    a, _ = net.local_agent('codex-expensive-1')
    b, _ = net.local_agent('codex-cheap-1')
    net.set_selection('game', a.name, {'strategy': 'hardest'})
    net.set_selection('game', b.name, {'strategy': 'closest'})
    assert net.claim_row(a, 'game', strategy='easiest')['name'] == 'large'
    assert net.claim_row(b, 'game')['name'] == 'small'
    assert net.selection('game', a.name)['strategy'] == 'hardest'


def test_threshold_is_strict_includes_unscored_and_never_falls_back(net):
    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'match_below': 50})
    assert net.claim_row(a, 'game')['name'] == 'large'
    b, _ = net.local_agent('b')
    net.set_selection('game', b.name, {'match_below': 50})
    assert net.claim_row(b, 'game') is None  # middle is exactly 50%; small is 90%
    assert 'below 50%' in net.nothing_to_claim(b, net.project_row('game'))
    with pytest.raises(NetworkError, match='outside this agent'):
        net.claim_row(b, 'game', function='small')


def test_untried_and_live_changes_preserve_current_claim(net):
    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'strategy': 'untried'})
    assert net.claim_row(a, 'game')['name'] == 'large'
    net.set_selection('game', a.name, {'strategy': 'closest', 'match_below': 80})
    assert net.claim_row(a, 'game')['name'] == 'large'
    net.release(a, 'large', '', 'game')
    assert net.claim_row(a, 'game')['name'] == 'middle'


def test_policies_survive_database_reopen_and_are_project_scoped(net, tmp_path):
    net.set_selection('game', 'a', {'strategy': 'hardest', 'match_below': 75})
    reopened = RomNetwork(tmp_path / 'app.db', tmp_path)
    assert reopened.selection('game', 'a') == {'strategy': 'hardest', 'match_below': 75.0}
    assert reopened.selection('other', 'a') == {}


@pytest.mark.parametrize('policy', [{'strategy': 'bogus'}, {'strategy': []}, {'match_below': -1},
                                    {'match_below': 101}, {'match_below': 'nan'}, {'match_below': 'bad'}, 'bad'])
def test_invalid_policies_leave_previous_choice_intact(net, policy):
    net.set_selection('game', 'a', {'strategy': 'hardest'})
    with pytest.raises(NetworkError):
        net.set_selection('game', 'a', policy)
    assert net.selection('game', 'a')['strategy'] == 'hardest'


def test_custom_queue_does_not_batch_neighbours_or_use_project_priority(net, monkeypatch):
    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'strategy': 'hardest', 'match_below': 60})
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?', (json.dumps({'kind': 'rom', 'priority': ['small']}),))
    monkeypatch.setattr(net, '_brief', lambda fn, *args, **kw: fn['name'])
    result=net.claim_many(a, 'game', 4)
    assert result.endswith('large') and 'Requested 4 functions; returned 1' in result
    assert net.store.one('SELECT COUNT(*) AS n FROM claims')['n'] == 1


def test_team_claim_transmits_the_workers_policy(net):
    from decompnet.app.collab import Link

    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'strategy': 'hardest', 'match_below': 60})
    link = object.__new__(Link)
    link.net, link.slug = net, 'game'
    requests = []
    link._req = lambda method, path, body: requests.append(body) or {'function': 'large'}
    assert link.claim(a, None, 'easiest') == ('large', '')
    assert requests[0]['selection'] == {'strategy': 'hardest', 'match_below': 60.0}


@pytest.mark.parametrize('kind', ['rom', 'fork'])
def test_shared_scheduler_works_for_rom_and_project_mode(net, kind):
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?', (json.dumps({'kind': kind}),))
    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'strategy': 'hardest'})
    assert net.claim_row(a, 'game')['name'] == 'large'


def test_try_cap_releases_at_boundary_and_is_independent_per_worker(net):
    a, _ = net.local_agent('a')
    b, _ = net.local_agent('b')
    net.set_selection('game', a.name, {'max_tries': 2})
    fn = net.claim_row(a, 'game', function='large')
    net.add_note(a, 'game', 'Keep the signed comparison.', 'large')
    net._record(fn, a, None, 'invalid C', 1, compiled=False)
    assert net.store.one('SELECT 1 FROM claims WHERE agent_id=?', a.id)
    net._record(fn, a, 400, 'improved C', 1)
    assert not net.store.one('SELECT 1 FROM claims WHERE agent_id=?', a.id)
    assert net._function('large', 'game')['best_source'] == 'improved C'
    assert net.store.one('SELECT COUNT(*) AS n FROM attempts WHERE function_id=?', fn['id'])['n'] == 2
    assert [row['text'] for row in net.store.all('SELECT text FROM notes')] == ['Keep the signed comparison.']
    assert 'Max tries reached (2/2)' in net.attempt_limit_note(a, 'large', 'game')
    with pytest.raises(NetworkError, match='Max tries reached'):
        net.attempt(a, 'large', 'another C candidate', 'game')
    assert net.claim_row(a, 'game')['name'] != 'large'
    assert net.claim_row(b, 'game', function='large')['name'] == 'large'


def test_last_allowed_try_can_match(net, monkeypatch):
    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'max_tries': 1})
    fn = net.claim_row(a, 'game', function='large')
    monkeypatch.setattr(net, 'on_match', lambda *args: None)
    net._record(fn, a, 0, 'matching C', 1, matched=True)
    assert net._function('large', 'game')['status'] == 'matched'
    assert not net.store.one('SELECT 1 FROM claims WHERE agent_id=?', a.id)


def test_try_cap_survives_restarts_and_can_be_increased(net, tmp_path):
    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'max_tries': 1})
    fn = net.claim_row(a, 'game', function='large')
    net._record(fn, a, 123, 'C', 1)
    reopened = RomNetwork(tmp_path / 'app.db', tmp_path)
    with pytest.raises(NetworkError, match='Max tries reached'):
        reopened.check_attempt_limit(a, reopened._function('large', 'game'))
    reopened.set_selection('game', a.name, {'max_tries': 2})
    reopened.check_attempt_limit(a, reopened._function('large', 'game'))


@pytest.mark.parametrize('value', [0, -1, 1.5, 'bad', 'nan', True, 10001])
def test_try_cap_requires_positive_integer(net, value):
    with pytest.raises(NetworkError, match='whole number'):
        net.set_selection('game', 'a', {'max_tries': value})


def test_project_attempts_cannot_bypass_cap(net, monkeypatch):
    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'max_tries': 1})
    fn = net.claim_row(a, 'game', function='large')
    net._record(fn, a, 123, 'C', 1)
    monkeypatch.setattr(net.forks, '_fn', lambda *args: net._function('large', 'game'))
    with pytest.raises(NetworkError, match='Max tries reached'):
        net.forks.attempt(a, 'game', 'large', 'new C')


def test_all_exhausted_functions_leave_no_work_for_that_worker(net):
    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'max_tries': 1})
    for name in ['small', 'middle', 'large']:
        net._record(net._function(name, 'game'), a, 123, 'C', 1)
    assert net.selection_remaining('game', a) == 0
    assert net.claim_row(a, 'game') is None
    net.set_selection('game', a.name, {})
    assert net.selection_remaining('game', a) == 3


def test_parallel_submissions_cannot_both_use_the_last_try(net, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    a, _ = net.local_agent('a')
    net.set_selection('game', a.name, {'max_tries': 1})
    fn = net.claim_row(a, 'game', function='large')
    entered, proceed = threading.Event(), threading.Event()
    compiled = []
    def candidate(*args):
        compiled.append(1)
        entered.set()
        assert proceed.wait(5)
        net._record(fn, a, 123, 'C', 1)
        return {'text': 'diff', 'score': 123, 'matched': False}
    monkeypatch.setattr(net, '_attempt_unlimited', candidate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(net.attempt, a, 'large', 'C', 'game')
        assert entered.wait(5)
        second = pool.submit(net.attempt, a, 'large', 'C2', 'game')
        proceed.set()
        assert first.result()['score'] == 123
        with pytest.raises(NetworkError, match='Max tries reached'):
            second.result()
    assert len(compiled) == 1


def test_explicit_strategy_overrides_sdk_deferral_but_automatic_preserves_it(net):
    with net.store.tx() as db:
        db.execute('UPDATE functions SET meta=? WHERE name=?',
                   (json.dumps({'naming': {'method': 'sdk_signature', 'name': 'sdkExample'}}), 'large'))
    automatic, _ = net.local_agent('automatic')
    explicit, _ = net.local_agent('explicit')
    assert net.claim_row(automatic, 'game', strategy='hardest')['name'] == 'middle'
    net.set_selection('game', explicit.name, {'strategy': 'hardest', 'max_tries': 10})
    assert net.claim_row(explicit, 'game')['name'] == 'large'


@pytest.mark.parametrize('kind', ['rom', 'fork'])
def test_least_tried_sorts_actual_attempt_counts(net, kind):
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?', (json.dumps({'kind': kind}),))
        db.execute("UPDATE functions SET attempts=9 WHERE name='large'")
    agent, _ = net.local_agent('least-worker')
    net.set_selection('game', agent.name, {'strategy': 'least_tried'})
    assert net.claim_row(agent, 'game')['name'] == 'middle'


def test_worker_stall_override_is_independent_persistent_and_resettable(net,tmp_path):
    from decompnet.network import move_on_brief
    a,_=net.local_agent('patient');b,_=net.local_agent('automatic')
    fn=net._function('large','game')
    net.set_selection('game',a.name,{'stall_compiles':30,'max_tries':80})
    assert net.stall_status(fn['id'],a.id)['after']==30
    assert net.stall_status(fn['id'],b.id)['after']==10
    assert 'move on after 30' in move_on_brief(fn,net.agent_stall_budget(fn,a))
    for _ in range(35):
        net._record(fn,a,100,'int large(){return 1;}',1)
    state=net.stall_status(fn['id'],a.id)
    assert state['no_better']>=30 and state['after']==30
    reopened=RomNetwork(tmp_path / 'app.db',tmp_path)
    assert reopened.selection('game',a.name)['stall_compiles']==30
    net._record(fn,a,90,'int large(){return 2;}',1)
    assert net.stall_status(fn['id'],a.id)['no_better']==0
    net.set_selection('game',a.name,{})
    assert net.stall_status(fn['id'],a.id)['after']==10


@pytest.mark.parametrize('value',[True,False,0,-1,1.5,1001,'invalid',float('inf'),float('nan')])
def test_stall_budget_validation(net,value):
    with pytest.raises(NetworkError,match='No-improvement'):
        net.set_selection('game','a',{'stall_compiles':value})


@pytest.mark.parametrize('kind', ['rom', 'fork'])
def test_oldest_checked_puts_never_checked_first(net, kind):
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?', (json.dumps({'kind':kind}),))
    first, _ = net.local_agent('first')
    with net.store.tx() as db:
        for fn, stamp in [(1, 200), (2, 100)]:
            db.execute('INSERT INTO attempts(function_id,agent_id,compiled,score,created_at) VALUES(?,?,0,NULL,?)',
                       (fn, first.id, stamp))
    a, _ = net.local_agent('oldest')
    net.set_selection('game', a.name, {'strategy':'oldest_checked'})
    assert net.claim_row(a, 'game')['name'] == 'large'
    b, _ = net.local_agent('oldest-2')
    net.set_selection('game', b.name, {'strategy':'oldest_checked'})
    assert net.claim_row(b, 'game')['name'] == 'middle'


@pytest.mark.parametrize('kind', ['rom', 'fork'])
def test_model_filter_uses_session_ids_across_workers_efforts_and_named_claims(net, tmp_path, kind):
    from decompnet.app.agents import SCHEMA
    with net.store.tx() as db:
        for statement in SCHEMA:
            db.execute(statement)
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?', (json.dumps({'kind':kind}),))
    old, _ = net.local_agent('old-worker')
    new, _ = net.local_agent('new-worker')
    with net.store.tx() as db:
        db.execute("INSERT INTO helpers(id,project,kind,model,name,label,state) VALUES(1,'game','codex','model-a#high',?,'new','stopped')", (new.name,))
        for model, start, end in [('model-a#low',10,20), ('model-b',21,30)]:
            db.execute("INSERT INTO helper_sessions(helper_id,project,kind,model,agent,started_at,ended_at) VALUES(2,'game','codex',?,?,?,?)", (model,old.name,start,end))
        for fn, stamp in [(1,15),(2,25)]:
            db.execute('INSERT INTO attempts(function_id,agent_id,compiled,score,created_at) VALUES(?,?,0,NULL,?)',(fn,old.id,stamp))
    net.set_selection('game',new.name,{'strategy':'oldest_checked','model_untried':True})
    with pytest.raises(NetworkError,match='already been checked'):
        net.claim_row(new,'game',function='small')
    assert net.selection_remaining('game',new) == 2
    assert net.claim_row(new,'game')['name'] == 'large'
    # Changing queue settings never replaces the current lease.
    assert net.claim_row(new,'game')['name'] == 'large'
    with net.store.tx() as db:
        db.execute('DELETE FROM claims')
        db.execute("UPDATE functions SET status='asm' WHERE id=3")
    assert net.claim_row(new,'game')['name'] == 'middle'  # checked only by model-b
    with net.store.tx() as db:
        db.execute('DELETE FROM claims')
        db.execute("UPDATE functions SET status='asm' WHERE id=2")
    assert net.claim_row(new,'game') is None  # never falls back to model-a's previous work


def test_model_filter_requires_explicit_identity(net):
    a, _ = net.local_agent('unknown')
    net.set_selection('game',a.name,{'model_untried':True})
    with pytest.raises(NetworkError,match='explicit model'):
        net.claim_row(a,'game')
    with pytest.raises(NetworkError):
        net.validate_selection({'model_untried':'yes'})


def test_assembly_metadata_policy_is_boolean_persisted_and_agent_scoped(net):
    net.set_selection('game', 'reader', {'assembly_metadata': False})
    assert net.selection('game', 'reader')['assembly_metadata'] is False
    assert 'assembly_metadata' not in net.selection('game', 'other')
    for value in ('false', 0, None):
        with pytest.raises(NetworkError, match='Assembly byte'):
            net.validate_selection({'assembly_metadata': value})


def test_startup_counts_equal_live_selection_and_recompute_after_claim(net):
    a, _ = net.local_agent('startup-worker')
    counts = net.selection_counts('game', a)
    assert counts['selected'] == net.selection_remaining('game', a, include_paused=True)
    assert counts['eligible'] == net.selection_remaining('game', a)
    assert counts['available'] == net.selection_remaining('game', a, available_only=True)
    assert net.claim_row(a, 'game') is not None
    assert net.selection_counts('game', a)['available'] == counts['available'] - 1


@pytest.mark.parametrize('policy', [{}, {'match_below':50}, {'max_tries':1}, {'model_untried':True}, {'only_after_deep_permuter':True}])
def test_combined_startup_selection_preserves_filters(net, monkeypatch, policy):
    from decompnet import claim_stalls
    a, _ = net.local_agent('combined-startup')
    from decompnet.app.agents import SCHEMA
    with net.store.tx() as db:
        for statement in SCHEMA:db.execute(statement)
        db.execute("INSERT INTO helpers(id,project,kind,model,name,label,state) VALUES(1,'game','codex','model-a',?,'new','stopped')", (a.name,))
    net.set_selection('game', a.name, policy)
    calls = []
    original = claim_stalls.blocked
    def counted(*args, **kwargs):
        calls.append(1)
        return original(*args, **kwargs)
    monkeypatch.setattr(claim_stalls, 'blocked', counted)
    counts = net.selection_counts('game', a)
    assert len(calls) == 1
    assert counts['selected'] == net.selection_remaining('game', a, include_paused=True)
    assert counts['eligible'] == net.selection_remaining('game', a)
    assert counts['available'] == net.selection_remaining('game', a, available_only=True)


@pytest.mark.parametrize('resume', ['expiry', 'grant', 'explicit'])
def test_startup_availability_honors_own_release_cooldown_and_its_exceptions(net, resume):
    import time

    from decompnet import claim_stalls
    from decompnet.network import SELF_RELEASE_WINDOW
    agent, _ = net.local_agent('cooldown-worker')
    other, _ = net.local_agent('other-worker')
    for name in ('small', 'middle', 'large'):
        assert net.claim_row(agent, 'game', function=name)
        net.release(agent, name, 'Synthetic attempt finished', 'game')
    assert net.claim_row(agent, 'game') is None
    counts = net.selection_counts('game', agent)
    assert counts['selected'] == counts['eligible'] == 3
    assert counts['available'] == net.selection_remaining('game', agent, available_only=True) == 0
    assert net.selection_counts('game', other)['available'] == 3
    if resume == 'expiry':
        with net.store.tx() as db:
            db.execute("UPDATE events SET created_at=? WHERE kind='release' AND agent_id=?",
                       (time.time() - SELF_RELEASE_WINDOW - 1, agent.id))
        assert net.selection_counts('game', agent)['available'] == 3
        assert net.selection_remaining('game', agent, available_only=True) == 3
        assert net.claim_row(agent, 'game') is not None
    elif resume == 'grant':
        fn = net._function('small', 'game')
        claim_stalls.resume(net, fn, agent, single_turn=True)
        assert net.selection_counts('game', agent)['available'] == 1
        assert net.selection_remaining('game', agent, available_only=True) == 1
        assert net.claim_row(agent, 'game')['id'] == fn['id']
    else:
        assert net.claim_row(agent, 'game', function='small')['name'] == 'small'


def test_nearest_takes_the_lowest_saved_score_and_a_size_cap_limits_the_pick(net):
    from decompnet.network import claim_size_cap
    a, _ = net.local_agent('claude-near')
    assert net.claim_row(a, 'game', strategy='nearest')['name'] == 'small'  # score 100 before 5000, unscored last
    net.release(a, 'small', '', 'game')
    b, _ = net.local_agent('claude-cap')
    with claim_size_cap(50):
        assert net.claim_row(b, 'game', strategy='hardest')['name'] == 'small'  # 'large' (500) is over the cap
    c, _ = net.local_agent('claude-none')
    with claim_size_cap(5):
        assert net.claim_row(c, 'game', strategy='random') is None
    with pytest.raises(NetworkError, match='max_insns'):
        with claim_size_cap('lots'):
            pass


def test_claim_function_passes_max_insns_to_the_queue(net):
    from decompnet.app import tools
    a, _ = net.local_agent('claude-tool')
    text = tools.call(net, a, 'game', 'claim_function', {'strategy': 'hardest', 'max_insns': 150})
    assert 'middle' in text and 'large' not in text.split('\n', 1)[0]


@pytest.mark.parametrize('value', [True, 1.5, 0, -1, 1_000_001])
def test_invalid_instruction_limits(value):
    with pytest.raises(NetworkError, match='Maximum instructions'):
        Network.validate_selection({'max_insns': value})


def test_per_call_cap_can_only_narrow_saved_cap(tmp_path):
    from decompnet.network import claim_size_cap

    net, _ = _game(tmp_path, [('small', 100, 'open'), ('medium', 300, 'open'), ('large', 700, 'open')])
    agent, _ = net.local_agent('worker')
    net.set_selection('game', agent.name, {'strategy': 'hardest', 'max_insns': 400})
    assert net.selection_counts('game', agent)['available'] == 2
    with claim_size_cap(200):
        assert net.claim_row(agent, 'game')['name'] == 'small'
    other, _ = net.local_agent('other')
    net.set_selection('game', other.name, {'strategy': 'hardest', 'max_insns': 400})
    with claim_size_cap(1000):
        assert net.claim_row(other, 'game')['name'] == 'medium'


def test_empty_one_off_size_filter_does_not_put_worker_to_sleep(net, monkeypatch):
    from decompnet.app import tools

    agent, _ = net.local_agent('a')
    monkeypatch.setattr(net, '_brief', lambda fn, *args, **kw: fn['name'])
    result = tools.call(net, agent, 'game', 'claim_function', {'max_insns': 1})
    assert 'Nothing to claim' in result and 'Work availability:' not in result
    assert tools.call(net, agent, 'game', 'claim_function', {'strategy': 'hardest'}) == 'large'


def test_only_after_deep_permuter_validation_and_fresh_db(net):
    a, _ = net.local_agent('deep-waiter')
    assert not net.selection('game', a.name).get('only_after_deep_permuter', False)
    for bad in ('yes', 1, 0, None):
        with pytest.raises(NetworkError, match='Deep Permuter'):
            net.validate_selection({'only_after_deep_permuter': bad})
    # Without the filter, claims work even when deep_permutation_passes does not exist.
    assert net.claim_row(a, 'game')['name'] == 'small'
    with net.store.tx() as db:
        db.execute('DELETE FROM claims')

    # With the filter enabled on a fresh DB (no deep_permutation_passes table), nothing crashes or claims.
    net.set_selection('game', a.name, {'only_after_deep_permuter': True})
    assert net.selection('game', a.name)['only_after_deep_permuter'] is True
    assert net.selection_counts('game', a) == {'selected': 0, 'eligible': 0, 'available': 0}
    assert net.selection_remaining('game', a) == 0
    assert net.claim_row(a, 'game') is None
    msg = net.claim(a, 'game')
    assert 'No open functions have finished the Deep Permuter yet' in msg
    why, _ = net.selection_wait_reason('game', a)
    assert 'Deep Permuter' in why
    with pytest.raises(NetworkError, match='not finished the Deep Permuter'):
        net.claim_row(a, 'game', function='small')


@pytest.mark.parametrize('kind', ['rom', 'fork'])
def test_only_after_deep_permuter_filters_by_completed_state(tmp_path, kind):
    from decompnet.app.deep_sweep import SCHEMA as DEEP_SCHEMA

    net, _ = _game(tmp_path, [
        ('no_row', 10, 'open'),
        ('is_pending', 20, 'open'),
        ('is_error', 30, 'open'),
        ('is_rotated', 40, 'open'),
        ('is_completed', 50, 'open'),
    ])
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=?', (json.dumps({'kind': kind}),))
        db.execute(DEEP_SCHEMA)
        ids = {r['name']: r['id'] for r in db.execute('SELECT id, name FROM functions').fetchall()}
        for name, state in [
            ('is_pending', 'pending'),
            ('is_error', 'error'),
            ('is_rotated', 'rotated'),
            ('is_completed', 'completed'),
        ]:
            db.execute(
                'INSERT INTO deep_permutation_passes(function_id,scope,state,minutes,max_variants) VALUES(?,?,?,?,?)',
                (ids[name], 'saved', state, 1, 100),
            )

    # Flag off: claims smallest open function regardless of deep_permutation_passes.
    off_agent, _ = net.local_agent('flag-off')
    net.set_selection('game', off_agent.name, {'only_after_deep_permuter': False})
    assert net.claim_row(off_agent, 'game')['name'] == 'no_row'
    with net.store.tx() as db:
        db.execute('DELETE FROM claims')

    # Flag on: skips no_row, pending, error, rotated and claims only completed.
    on_agent, _ = net.local_agent('flag-on')
    net.set_selection('game', on_agent.name, {'only_after_deep_permuter': True})
    assert net.selection_counts('game', on_agent) == {'selected': 1, 'eligible': 1, 'available': 1}
    assert net.selection_remaining('game', on_agent) == 1
    with pytest.raises(NetworkError, match='not finished the Deep Permuter'):
        net.claim_row(on_agent, 'game', function='is_pending')
    assert net.claim_row(on_agent, 'game')['name'] == 'is_completed'
    # Once the only completed function is held, another filtered worker gets None.
    other, _ = net.local_agent('flag-on-2')
    net.set_selection('game', other.name, {'only_after_deep_permuter': True})
    assert net.claim_row(other, 'game') is None
    assert '1 of 5 open functions have finished the Deep Permuter' in net.claim(other, 'game')
