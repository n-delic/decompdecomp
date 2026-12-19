"""Background scheduling changes stay local to maintenance, never foreground judging."""
import threading
import time
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from decompnet.app import maintenance, saves
from decompnet.app.agents import connection_retry_delay


@pytest.fixture(autouse=True)
def isolated_clocks(monkeypatch):
    # These tests fake sleeps/CPU clocks while earlier integration tests may still
    # have cleanup threads. Never replace functions on the shared stdlib module.
    from decompnet.app import twins
    # Fake monotonic clocks must not inherit an earlier test's real-time yield stamp.
    monkeypatch.setattr(maintenance._local,'yielded',float('-inf'),raising=False)
    for module in (maintenance, saves, twins):
        monkeypatch.setattr(module, 'time', SimpleNamespace(
            monotonic=time.monotonic, thread_time=time.thread_time,
            sleep=time.sleep, time=time.time))


def test_deep_autosave_checks_are_periodic_but_dirty_checks_continue(monkeypatch):
    clock=[10.0]
    monkeypatch.setattr(saves.time,'monotonic',lambda:clock[0])
    calls=[]
    net=SimpleNamespace(store=SimpleNamespace(all=lambda *_:[{'slug':'a','root':'','config':'{}'}]),
                        progress=SimpleNamespace(deferring=nullcontext, sync=lambda slug,**kw:calls.append(kw['force']) or True))
    net.project_store=lambda _:net.store
    auto=saves.Autosave(net)
    assert auto.run_once(force=False)==['a']
    clock[0]+=1
    auto.run_once(force=False)
    clock[0]+=14
    auto.run_once(force=False)
    auto.run_once()  # Explicit saves retain their immediate deep check.
    assert calls==[True,False,True,True]


def test_maintenance_slot_is_global_reentrant_and_queued_work_can_stop():
    entered=threading.Event();finished=threading.Event();stop=threading.Event()
    def waiting():
        entered.set()
        with maintenance.slot(stop) as ready:
            assert not ready
        finished.set()
    with maintenance.slot() as ready:
        assert ready
        with maintenance.slot() as nested:assert nested
        worker=threading.Thread(target=waiting)
        worker.start();assert entered.wait(1)
        stop.set();assert finished.wait(1)
    worker.join()


def test_maintenance_yield_is_bounded_and_foreground_is_not_delayed(monkeypatch):
    clock=[100.0];sleeps=[]
    monkeypatch.setattr(maintenance.time,'monotonic',lambda:clock[0])
    def sleep(seconds):
        sleeps.append(seconds);clock[0]+=seconds
    monkeypatch.setattr(maintenance.time,'sleep',sleep)
    maintenance.touch();maintenance.checkpoint()
    assert not sleeps
    with maintenance.slot():maintenance.checkpoint()
    assert sleeps and sum(sleeps)<=.22


def test_connection_backoff_caps_outage_retries_and_spreads_workers():
    assert [connection_retry_delay(n,0) for n in range(1,9)]==[5,10,20,40,80,160,300,300]
    assert connection_retry_delay(1000,30)==330
    assert connection_retry_delay(1,1)!=connection_retry_delay(1,2)


def test_reuse_full_passes_share_one_global_lane(monkeypatch):
    from decompnet.app.twins import Twins
    first=threading.Event();release=threading.Event();second=threading.Event()
    twin=Twins(SimpleNamespace())
    monkeypatch.setattr(twin, "order", lambda slug, job: job.ordered.set())
    def full(slug,job):
        if slug=='first':
            first.set();assert release.wait(2)
        else:second.set()
        return slug
    twin._lock=threading.RLock();twin.jobs={};twin.manual_jobs={}
    twin._execute_full_pass=full
    a=threading.Thread(target=lambda:twin.full_pass('first'))
    b=threading.Thread(target=lambda:twin.full_pass('second'))
    a.start();assert first.wait(1)
    b.start();assert not second.wait(.05)
    release.set();a.join(2);b.join(2)
    assert second.is_set()


def test_duplicate_reuse_waits_without_occupying_the_lane(monkeypatch):
    from contextlib import contextmanager

    from decompnet.app.twins import Job, Twins
    twin=Twins.__new__(Twins)
    twin._lock=threading.RLock();job=Job();twin.jobs={"game":job};twin.manual_jobs={}
    attempted=threading.Event();waiting=threading.Event();release=threading.Event()
    def wait_for_owner(_):
        waiting.set()
        assert release.wait(3)
    # Wait for the duplicate to observe its owner, rather than assuming that the
    # OS schedules the new thread within a fixed 50ms window.
    monkeypatch.setattr('decompnet.app.twins.time.sleep',wait_for_owner)
    @contextmanager
    def forbidden(*args):
        attempted.set()
        yield True
    monkeypatch.setattr(maintenance,'slot',forbidden)
    result=[]
    worker=threading.Thread(target=lambda:result.append(twin.full_pass('game')))
    worker.start()
    try:
        assert waiting.wait(2)
        assert not attempted.is_set()
        job.state='done'
    finally:
        release.set();worker.join(2)
    assert result==[job] and not attempted.is_set()


def test_cpu_budget_measures_cpu_not_io_and_is_shared_by_nested_slots(monkeypatch):
    wall, cpu, sleeps = [100.0], [0.0], []
    monkeypatch.setattr(maintenance, '_cpu_limit', 50)
    monkeypatch.setattr(maintenance.time, 'monotonic', lambda: wall[0])
    monkeypatch.setattr(maintenance.time, 'thread_time', lambda: cpu[0])
    monkeypatch.setattr(maintenance, '_last_ui', float('-inf'))
    def sleep(seconds):
        sleeps.append(seconds)
        wall[0] += seconds
    monkeypatch.setattr(maintenance.time, 'sleep', sleep)
    with maintenance.slot():
        # 100ms CPU in 100ms wall needs another 100ms wall at a 50% limit.
        cpu[0] += .1; wall[0] += .1
        with maintenance.slot():
            maintenance.checkpoint()
        assert .099 <= sum(sleeps) <= .112
        sleeps.clear()
        # Disk waits never create debt, and do not bank credit for the next burst.
        wall[0] += 10
        maintenance.checkpoint()
        assert sum(sleeps) < .01
        sleeps.clear()
        cpu[0] += .1; wall[0] += .1
        maintenance.checkpoint()
        assert sum(sleeps) >= .099
    sleeps.clear()
    cpu[0] += 1
    maintenance.checkpoint()
    assert not sleeps  # foreground work is never paced


def test_cpu_budget_changes_and_cancellation_take_effect_while_waiting(monkeypatch):
    import pytest
    wall, cpu = [100.0], [0.0]
    monkeypatch.setattr(maintenance, '_cpu_limit', 50)
    monkeypatch.setattr(maintenance.time, 'monotonic', lambda: wall[0])
    monkeypatch.setattr(maintenance.time, 'thread_time', lambda: cpu[0])
    stop = threading.Event()
    def sleep(seconds):
        wall[0] += seconds
        stop.set()
    monkeypatch.setattr(maintenance.time, 'sleep', sleep)
    with maintenance.slot(stop):
        cpu[0] += 1; wall[0] += 1
        with pytest.raises(maintenance.Cancelled):maintenance.checkpoint()
    maintenance.configure_cpu(0)
    for value in (-1, 101, 50.5, True, '50', None):
        with pytest.raises(ValueError):maintenance.configure_cpu(value)
    maintenance.configure_cpu(100)
    assert maintenance._cpu_limit == 100


def test_cpu_limit_can_be_removed_without_waiting_out_old_debt(monkeypatch):
    wall, cpu, sleeps = [100.0], [0.0], []
    monkeypatch.setattr(maintenance, '_cpu_limit', 1)
    monkeypatch.setattr(maintenance.time, 'monotonic', lambda: wall[0])
    monkeypatch.setattr(maintenance.time, 'thread_time', lambda: cpu[0])
    monkeypatch.setattr(maintenance, '_last_ui', float('-inf'))
    def sleep(seconds):
        sleeps.append(seconds);wall[0] += seconds
        maintenance.configure_cpu(0)
    monkeypatch.setattr(maintenance.time, 'sleep', sleep)
    with maintenance.slot():
        cpu[0] += 1;wall[0] += 1
        maintenance.checkpoint()
    assert sum(sleeps) < .1


def test_cpu_budget_accumulates_small_units(monkeypatch):
    wall, cpu, sleeps = [100.0], [0.0], []
    monkeypatch.setattr(maintenance, '_cpu_limit', 50)
    monkeypatch.setattr(maintenance.time, 'monotonic', lambda: wall[0])
    monkeypatch.setattr(maintenance.time, 'thread_time', lambda: cpu[0])
    def sleep(seconds):
        sleeps.append(seconds);wall[0] += seconds
    monkeypatch.setattr(maintenance.time, 'sleep', sleep)
    with maintenance.slot():
        for _ in range(100):
            wall[0] += .0001;cpu[0] += .0001
            maintenance._pace_cpu()
    assert .009 <= sum(sleeps) <= .011


def test_explicit_job_bypasses_busy_maintenance_lane_and_pacing(monkeypatch):
    from decompnet.app.support import Jobs
    entered=threading.Event()
    monkeypatch.setattr('decompnet.compiler.background_thread',lambda:(_ for _ in ()).throw(AssertionError('interactive job lowered priority')))
    monkeypatch.setattr(maintenance,'_pace_cpu',lambda:(_ for _ in ()).throw(AssertionError('interactive job throttled')))
    def work(log):
        with maintenance.slot(log.cancel_event) as ready:
            assert ready
            maintenance.checkpoint()
            entered.set()
    jobs=Jobs()
    with maintenance.slot():
        jid=jobs.start('clicked action',work)
        assert entered.wait(2),'Deliberate action waited for background maintenance'
    assert jobs.jobs[jid]['foreground']


def test_manual_cleanup_promotes_queued_retention_without_duplicate(monkeypatch):
    from decompnet.app import database_cleanup
    from decompnet.app.support import Jobs
    entered=threading.Event();finished=threading.Event();scopes=[]
    monkeypatch.setattr('decompnet.compiler.background_thread',lambda:None)
    def clean(net,value,log,*,projects=None):
        scopes.append(projects)
        entered.set()
        assert finished.wait(2)
        return {'messages':0}
    monkeypatch.setattr(database_cleanup,'run',clean)
    jobs=Jobs();value={'removed':True,'before':'2000-01-01','automatic':True}
    try:
        with maintenance.slot():
            # The automatic check clears active projects only; the Clean button means every project
            automatic=database_cleanup.start(None,jobs,value,foreground=False,projects={1})
            assert not entered.wait(.15)
            manual=database_cleanup.start(None,jobs,value)
            assert manual==automatic and len(jobs.jobs)==1
            assert entered.wait(2),'Manual cleanup stayed queued behind the lane'
            assert jobs.jobs[manual]['foreground']
    finally:finished.set()
    deadline=time.monotonic()+5
    while jobs.jobs[manual]['state']=='running' and time.monotonic()<deadline:time.sleep(.01)
    assert scopes==[None],'the Clean button only cleared the automatic check\'s projects'


def test_manual_cleanup_during_an_automatic_run_also_clears_idle_projects(monkeypatch):
    """Clicking Clean while the automatic check's cleanup (active projects only) is already deleting: once that run
    finishes, the same job runs again over every project rather than reporting a narrower cleanup as the user's."""
    from decompnet.app import database_cleanup
    from decompnet.app.support import Jobs
    entered=threading.Event();finished=threading.Event();scopes=[]
    monkeypatch.setattr('decompnet.compiler.background_thread',lambda:None)
    def clean(net,value,log,*,projects=None):
        scopes.append(projects)
        entered.set()
        assert finished.wait(5)
        return {'messages':0}
    monkeypatch.setattr(database_cleanup,'run',clean)
    jobs=Jobs();value={'removed':True,'before':'2000-01-01','automatic':True}
    automatic=database_cleanup.start(None,jobs,value,foreground=False,projects={1})
    assert entered.wait(2)
    assert database_cleanup.start(None,jobs,value)==automatic
    finished.set()
    deadline=time.monotonic()+5
    while jobs.jobs[automatic]['state']=='running' and time.monotonic()<deadline:time.sleep(.01)
    assert scopes==[{1},None]
    assert automatic not in database_cleanup._scopes


def test_manual_header_cleanup_starts_during_background_maintenance(monkeypatch):
    from decompnet.app import header_cleanup
    from decompnet.app.support import Jobs
    entered=threading.Event()
    monkeypatch.setattr(header_cleanup,'prune',lambda *args:entered.set())
    jobs=Jobs()
    with maintenance.slot():
        jid=header_cleanup.start(None,jobs,'headers')
        assert entered.wait(2)
    assert 'Waiting for the background maintenance lane' not in jobs.jobs[jid]['log']


def test_claim_order_does_not_wait_for_another_games_pass(monkeypatch):
    """Agents starting on one game waited (up to ORDER_WAIT, "Waiting for function ordering") while another game's
    reuse pass held the shared maintenance lane: the claim order is stored before queuing for it."""
    from types import SimpleNamespace

    from decompnet.app.twins import Twins
    twin=Twins.__new__(Twins)
    twin._lock=threading.RLock();twin.jobs={};twin.manual_jobs={}
    ordered=[]
    twin.net=SimpleNamespace(links={},recheck=lambda *a,**k:None)
    monkeypatch.setattr(twin,'set_aside_asm',lambda proj:ordered.append(proj) or 0)
    monkeypatch.setattr(twin,'update_boosts',lambda proj,pending=False:0)
    twin.net.project_row=lambda slug,**k:{'slug':slug}
    passed=[]
    monkeypatch.setattr(twin,'_execute_full_pass',lambda slug,job:passed.append(slug))
    holding=threading.Event();release=threading.Event()
    def other_game():
        with maintenance.slot():
            holding.set();release.wait(5)
    other=threading.Thread(target=other_game);other.start()
    try:
        assert holding.wait(2)
        job=twin.refresh('game')
        assert job.ordered.wait(2) and ordered==[{'slug':'game'}]
        assert not passed  # the rest of the pass still waits its turn
    finally:
        release.set();other.join(2)


def test_claim_order_after_an_update_does_not_wait_for_the_recheck(monkeypatch):
    """After an update, the project's recheck queued for the shared lane before the claim order was stored, so every
    agent start on a project the new version hadn't rechecked waited the whole ORDER_WAIT. The order comes first, and
    is stored again once the recheck (which can change the functions) has run."""
    from types import SimpleNamespace

    from decompnet.app.twins import Twins
    twin=Twins.__new__(Twins)
    twin._lock=threading.RLock();twin.jobs={};twin.manual_jobs={}
    steps=[]
    twin.net=SimpleNamespace(links={},project_row=lambda slug,**k:{'slug':slug},
                             recheck=lambda *a,**k:steps.append('recheck') or 'pieces joined')
    monkeypatch.setattr(twin,'set_aside_asm',lambda proj:steps.append('asm') or 0)
    monkeypatch.setattr(twin,'update_boosts',lambda proj,pending=False:steps.append(('boosts',pending)) or 0)
    monkeypatch.setattr(twin,'full_pass',lambda slug,job:steps.append('pass'))
    holding=threading.Event();release=threading.Event()
    def other_game():
        with maintenance.slot():
            holding.set();release.wait(5)
    other=threading.Thread(target=other_game);other.start()
    try:
        assert holding.wait(2)
        job=twin.refresh('game')
        assert job.ordered.wait(2) and steps==['asm',('boosts',True)]
    finally:
        release.set();other.join(2)
    deadline=time.time()+2
    while 'pass' not in steps and time.time()<deadline:
        time.sleep(0.01)
    assert steps==['asm',('boosts',True),'recheck',('boosts',True),'pass']


def test_claim_order_does_not_wait_for_saved_progress_sync(monkeypatch):
    """Agents waited ~47 s at "Waiting for function ordering" while the project's saved files were judged again:
    the order's project lookup synced saved progress first, queuing behind that verification. It reads the row as
    stored."""
    from types import SimpleNamespace

    from decompnet.app.twins import Job, Twins
    twin=Twins.__new__(Twins)
    asked=[]
    twin.net=SimpleNamespace(project_row=lambda slug,**k:asked.append(k) or {'slug':slug})
    monkeypatch.setattr(twin,'set_aside_asm',lambda proj:0)
    monkeypatch.setattr(twin,'update_boosts',lambda proj,pending=False:0)
    job=Job()
    twin.order('game',job)
    assert job.ordered.is_set() and asked==[{'sync':False}]


def test_existing_autopilot_pass_orders_before_waiting_for_the_lane(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    from decompnet.app.twins import Twins

    twins = Twins.__new__(Twins)
    twins._lock = threading.Lock()
    twins.jobs = {}; twins.manual_jobs = {}
    twins.net = SimpleNamespace(links={}, project_row=lambda slug, **kwargs: {"slug": slug})
    ordering = threading.Event()
    monkeypatch.setattr(twins, "set_aside_asm", lambda proj: 0)
    monkeypatch.setattr(twins, "update_boosts", lambda proj, pending: ordering.set())
    monkeypatch.setenv("DECOMP_MAINTENANCE_WORKER", "0")
    passed = []

    def execute(slug, job):
        passed.append(slug)
        job.state = "done"
        return job

    monkeypatch.setattr(twins, "_execute_full_pass", execute)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with maintenance.slot():
            future = pool.submit(twins.full_pass, "game")
            assert ordering.wait(2)
            job = twins.refresh("game")
            assert job.ordered.wait(2)
            assert not passed
        assert future.result(timeout=2) is job
    assert passed == ["game"]


def test_unchanged_twin_priorities_need_no_database_writer(tmp_path, monkeypatch):
    from decompnet.app.engine import RomNetwork
    from decompnet.app.twins import Print
    from tests.test_loading import tiny_game

    net = RomNetwork(tmp_path / "order.db", tmp_path)
    tiny_game(net, functions=2)
    proj = net.project_row("game", sync=False)
    store = net.project_store(proj["id"])
    ids = [row["id"] for row in store.all("SELECT id FROM functions ORDER BY id")]
    monkeypatch.setattr(net.twins, "prints", lambda proj: {fid: Print("same", [], 8) for fid in ids})
    assert net.twins.update_boosts(proj, pending=True) == 1
    assert [row["boost"] for row in store.all("SELECT boost FROM functions ORDER BY id")] == [1, -1]

    def unexpected_write():
        pytest.fail("Unchanged priorities queued for the database writer")

    monkeypatch.setattr(store, "tx", unexpected_write)
    assert net.twins.update_boosts(proj, pending=True) == 1


def test_background_work_yields_to_a_foreground_autopilot(monkeypatch):
    """While a priority run's event is set, a background thread gets PRIORITY_CPU_PERCENT of a core: each pause is
    bounded and what it owes carries over. Foreground threads, and every thread when no run is going, never wait."""
    from decompnet import compiler
    wall, cpu, sleeps = [100.0], [0.0], []
    monkeypatch.setattr(maintenance.time, 'monotonic', lambda: wall[0])
    monkeypatch.setattr(maintenance.time, 'thread_time', lambda: cpu[0])
    monkeypatch.setattr(maintenance._local, 'priority_sample', None, raising=False)
    def sleep(seconds):
        sleeps.append(seconds)
        wall[0] += seconds
    monkeypatch.setattr(maintenance.time, 'sleep', sleep)
    def busy(seconds):
        cpu[0] += seconds
        wall[0] += seconds
        maintenance.yield_to_priority()
    run = threading.Event()
    with compiler.scheduled_as(True):
        busy(0)
        busy(1)
        assert not sleeps  # no run takes priority
        with maintenance.priority(run):
            busy(0)
            busy(1)
            assert not sleeps  # a run still queued, not yet promoted to the foreground
            run.set()
            busy(0)
            busy(.01)
            # 10 ms of CPU is owed 90 ms of wall time
            assert .089 <= sum(sleeps) <= .091
            sleeps.clear()
            busy(1)  # owes 9 s: paid PRIORITY_PAUSE at a time
            assert sum(sleeps) == pytest.approx(maintenance.PRIORITY_PAUSE)
            sleeps.clear()
            for _ in range(5):
                maintenance.yield_to_priority()
            assert sum(sleeps) == pytest.approx(5 * maintenance.PRIORITY_PAUSE)
            sleeps.clear()
            with maintenance.foreground(run):
                busy(1)
            assert not sleeps  # the run's own threads never wait
            with compiler.scheduled_as(False):
                busy(1)
            assert not sleeps  # nor do threads that aren't background work (agents' requests)
        assert not maintenance._priority
        busy(1)
        assert not sleeps


def test_background_reads_wait_but_never_inside_a_write_transaction(tmp_path, monkeypatch):
    from decompnet.store import Store
    store = Store(tmp_path / 'p.db')
    calls = []
    monkeypatch.setattr(maintenance, 'yield_to_priority', lambda: calls.append(1))
    store.all('SELECT 1')
    assert not calls  # nothing to yield to: not even the call
    with maintenance.priority(threading.Event()):
        store.all('SELECT 1')
        assert calls == [1]
        with store.tx():
            store.all('SELECT 1')
        assert calls == [1]
