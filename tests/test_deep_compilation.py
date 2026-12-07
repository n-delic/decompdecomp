"""Compile-ahead is bounded, cancellable and never owns judging or publication."""
import threading
import time
from concurrent.futures import CancelledError, ThreadPoolExecutor
from types import MethodType

import pytest

from decompnet import compile_sessions, compile_sharing, compiler
from decompnet.app import (
    deep_compilation,
    deep_permuter,
    experiment_evidence,
    permute,
    repair_ranking,
    search_history,
    trial_bookkeeping,
)
from decompnet.network import Network
from tests.test_deep_permuter import Log
from tests.test_permute import AGENT, FakeNet


def setup(monkeypatch, limit=20):
    monkeypatch.setattr(compiler, 'concurrency_limit', lambda:4)
    net = FakeNet();net._compile_ahead_local = threading.local()
    net.compiled_ahead = MethodType(Network.compiled_ahead, net)
    net._attempt_compilation = MethodType(Network._attempt_compilation, net)
    net._compile_snapshot = Network._compile_snapshot
    net.keep_diff = lambda *args:None
    search = deep_permuter.Search(net, 1, limit, Log(), net.function())
    search.compile_pool = deep_compilation.Pool()
    return net, search


def test_independent_compiles_overlap_while_judging_stays_ordered(monkeypatch):
    net, search = setup(monkeypatch, limit=8)
    barrier = threading.Barrier(4);calls = [];judged = []
    def compile_(proj, header, source, fn):
        calls.append((source, threading.current_thread().name))
        barrier.wait(5)
        return compiler.CompileResult(True, source.encode(), '')
    net._compile = compile_
    def score(self, agent, proj, fn, source, best, fork):
        result = net._attempt_compilation(proj, net._context(1,'')['header'], source, fn)
        assert result.obj == source.encode()
        judged.append(source)
        return 40
    monkeypatch.setattr(permute.Permuter, '_score_work', score)
    sources = ['int f(){return '+str(i)+';}' for i in range(8)]
    def chunks():yield sources
    try:
        for source in search._stream_variants(chunks(), AGENT, net.project_row('game'), net.function(), None):
            assert search._score(AGENT, net.project_row('game'), net.function(), source, 40, None) == 40
        assert judged == sources
        assert len(calls) == 8 and all(name.startswith('deep-compile') for _,name in calls)
        assert search.tested == 8
    finally:search.compile_pool.close()
    assert all(not t.is_alive() for t in search.compile_pool.workers)


def test_discarded_running_compiles_consume_allowance_and_cancel(monkeypatch):
    net, search = setup(monkeypatch, limit=3)
    started = threading.Barrier(4);ended = []
    def compile_(*args):
        started.wait(5)
        try:
            while True:
                compiler._CANCEL_CHECK.get()()
                time.sleep(.01)
        finally:ended.append(1)
    net._compile = compile_
    sources = ['int f(){return '+str(i)+';}' for i in range(8)]
    try:
        with deep_compilation.chunk(search, AGENT, net.project_row('game'), net.function(), sources, None):
            started.wait(5)
            assert len(search._ahead) == 3
            deep_compilation.discard(search)
            assert search.tested == 3 and not search._ahead
        assert search.tested == 3
    finally:search.compile_pool.close()
    assert len(ended) == 3


def test_changed_inputs_never_use_queued_object(monkeypatch):
    net, search = setup(monkeypatch, limit=1)
    net._compile = lambda *a:compiler.CompileResult(True,b'old object','')
    source = 'int f(){return 7;}'
    try:
        with deep_compilation.chunk(search, AGENT, net.project_row('game'), net.function(), [source], None):
            search._ahead_current = search._ahead[source]
            with net.store.tx() as db:db.execute("UPDATE projects SET config=json_set(config,'$.compiler.flags','-O1')")
            with pytest.raises(deep_permuter.SearchLimit, match='Inputs changed'):
                search._score_work(AGENT, net.project_row('game'), net.function(), source, 40, None)
    finally:search.compile_pool.close()


def test_imported_and_multi_profile_searches_do_not_speculate(monkeypatch):
    net, search = setup(monkeypatch)
    net._compile = lambda *a:pytest.fail('unexpected speculative build')
    try:
        with deep_compilation.chunk(search, AGENT, net.project_row('game'), net.function(), ['x'], 'imported'):pass
        search.compiler_profiles = [1,2]
        with deep_compilation.chunk(search, AGENT, net.project_row('game'), net.function(), ['x'], None):pass
        assert not search.compile_pool.workers
    finally:search.compile_pool.close()


def test_shared_completed_objects_are_bounded_independent_and_not_failures():
    group = compile_sharing.Group();calls = []
    def build():
        calls.append(1);return compiler.CompileResult(True,b'object','')
    first = group.run('key', build, None);first.obj = b'caller changed'
    assert group.run('key', build, None).obj == b'object' and len(calls) == 1
    for i in range(200):group.run(i, build, None)
    assert len(group.completed) <= 128 and group.bytes <= 32*1024*1024
    failures = []
    def failed():failures.append(1);return compiler.CompileResult(False,None,'retryable')
    group.run('failed', failed, None);group.run('failed', failed, None)
    assert len(failures) == 2


def test_shared_identical_inflight_build_runs_once_and_follower_can_cancel():
    group = compile_sharing.Group();started = threading.Event();release = threading.Event();calls = []
    def build():
        calls.append(1);started.set();assert release.wait(5)
        return compiler.CompileResult(True,b'object','')
    def canceled():raise CancelledError()
    with ThreadPoolExecutor(3) as pool:
        owner = pool.submit(group.run, 'key', build, None)
        assert started.wait(5)
        follower = pool.submit(group.run, 'key', build, None)
        with pytest.raises(CancelledError):group.run('key', build, canceled)
        release.set()
        assert owner.result().obj == follower.result().obj == b'object'
    assert calls == [1]


def test_canceled_owner_does_not_poison_other_lane():
    group = compile_sharing.Group();started = threading.Event();release = threading.Event()
    def canceled_owner():
        started.set();assert release.wait(5);raise CancelledError()
    with ThreadPoolExecutor(2) as pool:
        owner = pool.submit(group.run, 'key', canceled_owner, None)
        assert started.wait(5)
        follower = pool.submit(group.run, 'key', lambda:compiler.CompileResult(True,b'retry',''), None)
        release.set()
        with pytest.raises(CancelledError):owner.result()
        assert follower.result().obj == b'retry'


def test_baseline_evidence_shared_once_and_invalidated(monkeypatch):
    net, first = setup(monkeypatch)
    second = deep_permuter.Search(net,1,20,Log(),net.function());second.compile_pool = first.compile_pool
    calls = []
    def build(search):
        calls.append(1);search.starting_score=search.best=40;search.baseline_measured=True
        search.winner_source=net.function()['best_source'];search.winner_diff=([('r','target','candidate')],'text')
        search.winner_jump_tables = [{'table':100,'case':1,'target':20,'candidate':10}]
        return 40,1
    args = (AGENT,net.project_row('game'),net.function(),None,None)
    try:
        assert deep_compilation.baseline(first,*args,lambda:build(first)) == (40,1)
        assert deep_compilation.baseline(second,*args,lambda:build(second)) == (40,0)
        assert len(calls)==1 and second.baseline_measured and second.best==40
        second.winner_diff[0].clear()
        assert first.winner_diff[0]
        assert second.winner_jump_tables == first.winner_jump_tables
        second.winner_jump_tables.clear()
        assert first.winner_jump_tables
        with net.store.tx() as db:db.execute("UPDATE projects SET config=json_set(config,'$.compiler.flags','-O1')")
        deep_compilation.baseline(second,AGENT,net.project_row('game'),net.function(),None,None,lambda:build(second))
        assert len(calls)==2
    finally:first.compile_pool.close()


def test_rank_diagnosis_is_only_computed_once(monkeypatch):
    from decompnet.app import allocation_evidence
    original = allocation_evidence.diagnose;calls = []
    def diagnose(rows):calls.append(1);return original(rows)
    monkeypatch.setattr(allocation_evidence,'diagnose',diagnose)
    repair_ranking.order(['signedness','local_storage'],[('r','move $v0, $a0','move $v0, $a1')])
    assert len(calls)==1


def test_compact_random_effects_skip_line_diff_but_retain_counts(monkeypatch):
    net = FakeNet()
    monkeypatch.setattr(experiment_evidence,'edits',lambda *a:pytest.fail('expensive source diff'))
    experiment_evidence.record(net,net.function(),'scope','family','before','after',40,50,'same','same',1,compact=True)
    row = net.store.one('SELECT * FROM repair_input_effects')
    assert row['attempted']==1 and row['same_output']==1 and row['worse']==1 and row['no_edit']==0


def test_group_keys_still_come_from_full_compiler_input_capture(monkeypatch, tmp_path):
    calls = []
    def build(cfg,work,root,source,ext):
        calls.append(source);return compiler.CompileResult(True,source.encode(),'')
    monkeypatch.setattr(compiler,'_compile_as',build)
    cfg = compiler.CompilerConfig(['synthetic-cc'],sandbox='none',identity=('search',))
    group = compile_sharing.Group()
    for header in ('typedef int T;','typedef int T;','typedef long T;'):
        with compile_sessions.session(), compile_sharing.group(group), compiler.cancellable(lambda:None):
            assert compiler.compile_source(cfg,header,'T f(){return 1;}').ok
    assert len(calls)==2


@pytest.mark.parametrize('score,exact,baseline,compact', [(80,False,False,True),(10,False,False,False),(80,True,False,False),(80,False,True,False)])
def test_only_ordinary_random_misses_defer_detailed_diagnostics(monkeypatch, score, exact, baseline, compact):
    from decompnet import scoring
    from decompnet.elfobj import FunctionObj
    from decompnet.repair_feedback import trial
    net = FakeNet();fn=net.function();proj=net.project_row('game')
    target=FunctionObj('f','mips',True,bytes.fromhex('03e0000800000000'))
    net._compile=lambda *a:compiler.CompileResult(True,b'object','')
    evaluated=[];locations=[];physical=[]
    net._evaluate=lambda *a:evaluated.append(1) or (target,exact,[])
    table_rows = [{'table':100,'case':1,'target':20,'candidate':10}]
    net._candidate_checks = lambda *args: {'jump_tables':table_rows}
    net._target_obj=lambda *a:target
    net.keep_diff=lambda *a:None
    net._record=lambda *a,**kw:None
    net._search_rows=lambda *a:physical.append(1) or a[-1]
    monkeypatch.setattr(scoring,'diff',lambda *a:scoring.DiffResult(score,100,[],False))
    monkeypatch.setattr('decompnet.source_lines.mismatches',lambda *a,**kw:locations.append(1) or {'available':False})
    search=permute.Permuter(net)
    source=fn['best_source'] if baseline else 'int f(){return 123;}'
    with trial({'kind':'random rewrite','family':'random'}):search._score_work(AGENT,proj,fn,source,40,None)
    assert search._compact_trial is compact
    assert bool(locations) is not compact and bool(physical) is not compact
    assert len(evaluated) == (1 if compact else 2)
    assert search._trial_jump_tables == (table_rows if not compact and not exact else ())


def test_admission_is_bounded_across_lanes_without_partial_window_deadlock(monkeypatch):
    monkeypatch.setattr(compiler,'concurrency_limit',lambda:2)
    pool=deep_compilation.Pool();lock=threading.Lock();active=[0];maximum=[0]
    def lane():
        tickets=[deep_compilation.Ticket(str(i),(),lambda:None,lambda:None) for i in range(4)]
        with pool.window(tickets,lambda:None):
            with lock:
                active[0]+=4;maximum[0]=max(maximum[0],active[0])
            time.sleep(.01)
            with lock:active[0]-=4
            for ticket in tickets:ticket.future.set_result(None)  # the compiles end
    try:
        with ThreadPoolExecutor(8) as lanes:
            futures=[lanes.submit(lane) for _ in range(8)]
            for future in futures:future.result(timeout=5)
        assert maximum[0]==4 and active[0]==0
    finally:pool.close()


def test_a_lane_judging_finished_compiles_does_not_hold_the_capacity(monkeypatch):
    """Permits return as each compile ends: one lane judging its chunk one candidate at a time must not keep
    every other lane (and the idle compilers) waiting until it has judged them all."""
    monkeypatch.setattr(compiler,'concurrency_limit',lambda:2)
    pool=deep_compilation.Pool()
    judging=threading.Event();admitted=threading.Event()
    def slow_lane():
        tickets=[deep_compilation.Ticket(str(i),(),lambda:None,lambda:None) for i in range(4)]
        with pool.window(tickets,lambda:None):
            for ticket in tickets:ticket.future.set_result(None)
            judging.set()
            assert admitted.wait(5)  # still inside its window, judging
    def other_lane():
        assert judging.wait(5)
        tickets=[deep_compilation.Ticket(str(i),(),lambda:None,lambda:None) for i in range(4)]
        with pool.window(tickets,lambda:None):
            admitted.set()
            for ticket in tickets:ticket.cancel()
    try:
        with ThreadPoolExecutor(2) as lanes:
            for future in [lanes.submit(slow_lane),lanes.submit(other_lane)]:future.result(timeout=5)
        for _ in range(4):assert pool.capacity.acquire(timeout=1)  # every permit came back
    finally:pool.close()


def test_queued_deadline_reports_normal_search_limit(monkeypatch):
    net, search=setup(monkeypatch,limit=1)
    search.deadline=time.monotonic()-1
    net._compile=lambda *a:pytest.fail('expired job')
    try:
        with pytest.raises(deep_permuter.SearchLimit,match='Time limit'):
            with deep_compilation.chunk(search,AGENT,net.project_row('game'),net.function(),['int f(){return 3;}'],None):
                search._ahead['int f(){return 3;}'].future.result(timeout=5)
    finally:search.compile_pool.close()


def test_unrelated_input_revision_does_not_discard_valid_compilation(monkeypatch):
    net, search=setup(monkeypatch,limit=1)
    net._compile=lambda *a:compiler.CompileResult(True,b'queued object','')
    # Use the ordinary handoff, but isolate it from link diagnostics for this guard test.
    def score(self,agent,proj,fn,source,best,fork):
        return net._attempt_compilation(proj,net._context(1,'')['header'],source,fn).obj
    monkeypatch.setattr(permute.Permuter,'_score_work',score)
    source='int f(){return 3;}'
    try:
        with deep_compilation.chunk(search,AGENT,net.project_row('game'),net.function(),[source],None):
            search._ahead_current=search._ahead[source]
            with net.store.tx() as db:
                db.execute("INSERT INTO functions(project_id,name,best_source,best_score) VALUES(1,'other','int other(){return 2;}',10)")
            assert search._score_work(AGENT,net.project_row('game'),net.function(),source,40,None)==b'queued object'
    finally:search.compile_pool.close()


def test_ticket_invocations_preserve_pool_totals_and_are_not_candidate_counts(monkeypatch):
    from decompnet import compile_timing
    monkeypatch.setattr(compiler,'concurrency_limit',lambda:2)
    pool=deep_compilation.Pool()
    def run():
        compile_timing.add('invocations',2)
        return 'compiled'
    ticket=deep_compilation.Ticket('key',None,run,lambda:None)
    try:
        pool.submit(ticket)
        assert ticket.future.result(timeout=5)=='compiled'
        assert ticket.compile_counts.values['invocations']==2
        assert pool.metrics.snapshot()['pool_compiler_invocations']==2
    finally:pool.close()


def test_consumed_ticket_plus_lane_retry_invocations_are_both_measured(monkeypatch):
    from decompnet import compile_timing
    net,search=setup(monkeypatch,limit=2)
    def compile_(proj,header,source,fn):
        compile_timing.add('invocations',3)
        return compiler.CompileResult(True,source.encode(),'')
    net._compile=compile_
    def score(self,agent,proj,fn,source,best,fork):
        net._attempt_compilation(proj,net._context(1,'')['header'],source,fn)
        compile_timing.add('invocations',2)  # A synchronous retry after consuming compile-ahead.
        return 0
    monkeypatch.setattr(permute.Permuter,'_score_work',score)
    try:
        for source in search._stream_variants((chunk for chunk in [['int f(){return 7;}']]),AGENT,net.project_row('game'),net.function(),None):
            search._score(AGENT,net.project_row('game'),net.function(),source,40,None)
        counts=search.efficiency.snapshot()['families']
        assert sum(c.get('compiler_invocations',0) for c in counts.values())==5
        assert search.compile_pool.metrics.snapshot()['pool_compiler_invocations']==3
    finally:search.compile_pool.close()


def test_local_lookahead_overlaps_compiles_and_primes_history(monkeypatch):
    from decompnet.app.deep_lookahead import Window
    net,search=setup(monkeypatch,limit=4)
    barrier=threading.Barrier(3);primed=[]
    original=search._prime_trials
    def prime(*args):primed.append(list(args[3]));return original(*args)
    monkeypatch.setattr(search,'_prime_trials',prime)
    def compile_(*args):
        barrier.wait(4)
        return compiler.CompileResult(True,b'object','')
    net._compile=compile_
    sources=['int f(){return 7;}','int f(){return 8;}']
    try:
        with Window(search,AGENT,net.project_row('game'),net.function(),None) as window:
            window.ensure(sources)
            barrier.wait(4)
            for ticket in search._ahead.values():ticket.counted=True;ticket.future.result(3)
        assert primed==[sources]
    finally:search.compile_pool.close()


def test_pending_miss_keeps_speculation_from_recompiling(monkeypatch):
    net, search = setup(monkeypatch)
    fn, proj = net.function(), net.project_row('game')
    source = 'int f(void){return 99;}'
    search.best = 40
    try:
        search._prime_trials(AGENT, proj, fn, [source], None)
        scope = search._primed_scopes[search._recent_key(proj, fn, source, None)]
        key = search_history.signature(scope, source)
        with trial_bookkeeping.scope():
            search_history.record_miss(net.store, fn['id'], key, 'measured in this turn', '42')
            with deep_compilation.chunk(search, AGENT, proj, fn, [source], None):
                assert not search._ahead
    finally:
        search.compile_pool.close()


def test_recent_identity_cache_preserves_keys_and_invalidates_every_capture(monkeypatch):
    net,search=setup(monkeypatch)
    proj=net.project_row('game');fn=net.function();source='int f(){return 7;}'
    try:
        first=search._recent_key(proj,fn,source,None)
        assert first is not None and search._recent_key(proj,fn,source,None)==first
        assert len(search._recent_keys)==1
        monkeypatch.setenv('SYNTHETIC_DEEP_ENV','changed')
        assert search._recent_key(proj,fn,source,None)!=first
        before=search._recent_key(proj,fn,source,None)
        assert search._recent_key(proj,{**dict(fn),'name':'renamed'},source,None)!=before
        with net.store.tx() as db:db.execute("UPDATE projects SET config=json_set(config,'$.compiler.flags','-O1')")
        assert search._recent_key(net.project_row('game'),fn,source,None)!=before
        for index in range(80):search._recent_key(net.project_row('game'),fn,f'int f(){{return {index};}}',None)
        assert len(search._recent_keys)<=64
    finally:search.compile_pool.close()


def test_compile_runs_are_labelled_by_what_asked_for_them():
    from decompnet import compile_timing, repair_feedback
    assert compile_timing.run_origin() == 'runs_direct_untagged'
    for kind, name in [('deep local repair', 'runs_direct_local'), ('random rewrite', 'runs_direct_random'),
                       ('deterministic draft repair', 'runs_direct_draft'), ('something new', 'runs_direct_other')]:
        with repair_feedback.trial({'kind': kind}):
            assert compile_timing.run_origin() == name
    token = compile_timing.ORIGIN.set('batch')
    try:
        with repair_feedback.trial({'kind': 'deep local repair'}):
            assert compile_timing.run_origin() == 'runs_batch'  # (a worker's compile is named by the worker)
    finally:
        compile_timing.ORIGIN.reset(token)
    assert all(name in compile_timing.RUN_ORIGINS for name in ('runs_ticket', 'runs_batch', 'runs_direct_local'))
    assert [deep_compilation._bucket('group', n) for n in (1, 2, 3, 4, 5, 8)] == [
        'group_1', 'group_2', 'group_3_4', 'group_3_4', 'group_5_8', 'group_5_8']


def pool_with_fake_batches(monkeypatch):
    """A lane's pool whose compile just records how the tickets were grouped."""
    monkeypatch.setattr(compiler, 'concurrency_limit', lambda: 4)
    pool = deep_compilation.Pool(4, remote=False)
    groups = []
    class Net:
        def _compile_batch(self, proj, header, sources, fn):
            groups.append(len(sources))
            return [compiler.CompileResult(True, s.encode(), '') for s in sources]
    net = Net()
    def ticket(index, key=('f',)):
        item = deep_compilation.Ticket(('key', index), None, lambda: compiler.CompileResult(True, b'alone', ''), lambda: None)
        item.batch = (key, net, {}, '', {})
        item.batch_source = f'candidate {index}'
        return item
    return pool, groups, ticket


def test_a_window_submitted_as_a_group_compiles_in_one_run(monkeypatch):
    pool, groups, ticket = pool_with_fake_batches(monkeypatch)
    try:
        tickets = [ticket(i) for i in range(6)]
        pool.submit_group(tickets)
        assert [item.future.result(timeout=5).obj for item in tickets] == [f'candidate {i}'.encode() for i in range(6)]
    finally:
        pool.close()
    assert groups == [6]  # not six runs, and not the idle workers taking one each


def test_a_group_is_split_at_the_batch_limit_and_a_cancelled_ticket_is_skipped(monkeypatch):
    pool, groups, ticket = pool_with_fake_batches(monkeypatch)
    try:
        tickets = [ticket(i) for i in range(11)]
        assert tickets[3].cancel()
        pool.submit_group(tickets)
        done = [item for item in tickets if not item.future.cancelled()]
        for item in done:item.future.result(timeout=5)
    finally:
        pool.close()
    assert sum(groups) == 10 and max(groups) <= pool.batching and len(done) == 10


def test_candidates_that_cannot_share_a_run_are_taken_one_each_by_the_workers(monkeypatch):
    pool, groups, ticket = pool_with_fake_batches(monkeypatch)
    pool.unbatchable.add(('f',))
    try:
        tickets = [ticket(i) for i in range(5)]
        pool.submit_group(tickets)
        assert [item.future.result(timeout=5).obj for item in tickets] == [b'alone'] * 5
    finally:
        pool.close()
    assert groups == []  # (no batch run)


def test_candidates_a_batch_cannot_take_are_compiled_alone_by_the_lanes_workers(monkeypatch):
    pool, groups, ticket = pool_with_fake_batches(monkeypatch)
    threads = []
    class Net:
        def _compile_batch(self, proj, header, sources, fn):
            groups.append(len(sources))
            return [None if i % 2 else compiler.CompileResult(True, s.encode(), '') for i, s in enumerate(sources)]
    net = Net()
    def alone():
        threads.append(threading.current_thread().name)
        time.sleep(.05)
        return compiler.CompileResult(True, b'alone', '')
    tickets = []
    for i in range(7):
        item = ticket(i);item.batch = (('f',), net, {}, '', {});item.run = alone
        tickets.append(item)
    try:
        pool.submit_group(tickets)
        results = [item.future.result(timeout=5).obj for item in tickets]
    finally:
        pool.close()
    assert results == [b'candidate 0', b'alone', b'candidate 2', b'alone', b'candidate 4', b'alone', b'candidate 6']
    assert groups == [7] and len(set(threads)) > 1  # (three candidates compiled alone, on more than one worker)


def test_ready_exact_can_pass_a_slow_candidate_and_keep_it_eligible():
    from types import SimpleNamespace

    from decompnet.app.deep_lookahead import Window

    def ticket():
        return deep_compilation.Ticket(None, None, None, None)

    head, exact, miss = ticket(), ticket(), ticket()
    assert head.future.set_running_or_notify_cancel()
    exact.batch_judgment = SimpleNamespace(clean=True, diff=SimpleNamespace(bytes_match=True))
    exact.future.set_result(None)
    miss.future.set_result(None)
    search = SimpleNamespace(_ahead={'slow': head, 'winner': exact, 'miss': miss})
    window = Window(search, None, None, None, None)
    assert window.ready_exact('slow', {'slow', 'winner', 'miss'}) == 'winner'
    assert window.started_siblings({'slow', 'miss'}) == ['slow', 'miss']
    head.future.set_result(None)
    assert window.ready_exact('slow', {'slow', 'miss'}) == 'slow'


def test_batch_judge_compares_identical_objects_once():
    from types import SimpleNamespace

    diff = SimpleNamespace(bytes_match=False)
    calls = []

    def judge(fn, proj, objects):
        calls.append(objects)
        return 'scope', [('candidate', diff, True)] * len(objects)

    tickets = [deep_compilation.Ticket(None, None, None, None) for _ in range(3)]
    for ticket in tickets:
        ticket.random_rewrite = True
    results = [SimpleNamespace(ok=True, obj=obj) for obj in (b'one', b'two', b'one')]
    net = SimpleNamespace(_judge_random_batch=judge)
    deep_compilation.Pool(1)._judge_random_batch(tickets, results, net, None, None)
    assert calls == [[b'one', b'two']]
    assert [ticket.batch_judgment.compiled for ticket in tickets] == results
