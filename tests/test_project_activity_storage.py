"""Notification delivery must not skip an event when project ID ranges differ."""
from concurrent.futures import ThreadPoolExecutor

import pytest

from decompnet.app import activity_index
from decompnet.app.engine.gui import GuiMixin
from decompnet.network import NetworkError
from tests import test_project_storage as base

scoped = base.scoped


def event(store, pid, eid, detail, kind='match', actor=1):
    with store.tx() as db:
        db.execute('INSERT INTO events VALUES(?,?,?,?,?,?)',(eid,pid,actor,kind,detail,eid))


def bind(net):
    net.events_after = GuiMixin.events_after.__get__(net)
    net.recent_events = GuiMixin.recent_events.__get__(net)


def test_global_cursor_preserves_legacy_and_delivers_later_smaller_source_ids(scoped):
    net, stores = scoped
    bind(net)
    event(stores[1],1,10,'older')
    event(stores[2],2,100,'initial')
    activity_index.bootstrap(net)
    assert net.events_after(None) == {'last':100,'events':[]}
    event(stores[2],2,101,'second project')
    first = net.events_after(100)
    assert len(first['events']) == 1 and first['events'][0]['detail'] == 'second project'
    event(stores[1],1,11,'late first project')
    second = net.events_after(first['last'])
    assert [row['detail'] for row in second['events']] == ['late first project']
    assert second['last'] > first['last']
    assert net.events_after(second['last'])['events'] == []
    assert net.recent_events(2)[0]['detail'] == 'late first project'


def test_repeated_and_concurrent_delivery_is_idempotent_and_does_not_copy_code(scoped):
    net, stores = scoped
    bind(net)
    activity_index.bootstrap(net)
    for pid in (1,2):event(stores[pid],pid,pid*10,'project '+str(pid))
    with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(lambda _:activity_index.sync(net),range(4)))
    rows = net.events_after(0)['events']
    assert {r['slug'] for r in rows} == {'first','second'} and len(rows) == 2
    assert net.store.one('SELECT COUNT(*) n FROM activity_events')['n'] == 2
    assert not net.store.one('SELECT 1 FROM functions')
    assert not net.store.one('SELECT 1 FROM attempts')
    with stores[1].tx(),pytest.raises(NetworkError,match='outside a project transaction'):
        activity_index.sync(net)


def test_initial_open_never_relabels_a_backlog_as_new_and_routine_ids_are_kept(scoped):
    net, stores = scoped
    bind(net)
    event(stores[1],1,900,'routine','compile')
    activity_index.bootstrap(net)
    assert net.events_after(None)['last'] == 900
    for i in range(activity_index.BATCH+2):event(stores[1],1,901+i,'old '+str(i))
    mark = net.events_after(None)['last']
    assert net.events_after(mark)['events'] == []
    event(stores[2],2,1,'new since open')
    assert net.events_after(mark)['events'][0]['detail'] == 'new since open'


def test_missing_index_is_reported_without_partial_activation(scoped):
    net, _ = scoped
    bind(net)
    with pytest.raises(NetworkError,match='has not been migrated'):net.events_after(None)


def test_bootstrap_rolls_back_duplicate_legacy_ids_and_does_not_publish_ready(scoped):
    import sqlite3
    net, stores = scoped
    event(stores[1],1,1,'first')
    event(stores[2],2,1,'inconsistent duplicate global ID')
    with pytest.raises(sqlite3.IntegrityError):activity_index.bootstrap(net)
    assert not net.store.one('SELECT 1 FROM settings WHERE key=?',activity_index.READY)
    assert not net.store.one("SELECT 1 FROM sqlite_master WHERE name='activity_events'")


def test_sync_reads_source_cursors_in_one_catalog_query(scoped,monkeypatch):
    net,_=scoped
    activity_index.bootstrap(net)
    original_one,original_all=net.store.one,net.store.all
    cursor_reads=[]
    def one(sql,*args):
        assert not sql.startswith('SELECT value FROM settings WHERE key=?'), 'No per-project cursor reads'
        return original_one(sql,*args)
    def all_rows(sql,*args):
        if sql.startswith('SELECT key,value FROM settings'):cursor_reads.append(sql)
        return original_all(sql,*args)
    monkeypatch.setattr(net.store,'one',one)
    monkeypatch.setattr(net.store,'all',all_rows)
    activity_index.sync(net)
    assert len(cursor_reads)==1


def test_idle_source_cursor_seeks_without_scanning_event_history(scoped):
    """An unchanged feed must not revisit every old claim in every project file."""
    net, stores = scoped
    bind(net)
    store = stores[1]
    with store.tx() as db:
        db.executemany('INSERT INTO events(project_id,kind,detail,created_at) VALUES(1,?,?,?)',
                       [('claim','old routine event',i) for i in range(20000)])
    activity_index.bootstrap(net)
    start = net.events_after(None)['last']
    reader = store._reader()
    steps = 0
    def count_steps():
        nonlocal steps
        steps += 100
        return 0
    reader.set_progress_handler(count_steps,100)
    try:
        assert net.events_after(start) == {'last':start,'events':[]}
    finally:
        reader.set_progress_handler(None,0)
    # The old project/time index visits 20,000 historical entries (>100,000 VM
    # operations). This budget includes catalog/identity checks routed to this file.
    assert steps < 1000
    event(store,1,20001,'new match')
    assert [r['detail'] for r in net.events_after(start)['events']] == ['new match']


def test_existing_event_database_gets_cursor_index_on_reopen(tmp_path):
    from decompnet.store import Store
    path = tmp_path/'existing.sqlite3'
    store = Store(path)
    with store.tx() as db:
        db.execute('DROP INDEX idx_events_project_id')
    store.conn.close()
    reopened = Store(path)
    try:
        columns = reopened.all('PRAGMA index_info(idx_events_project_id)')
        assert [row['name'] for row in columns] == ['project_id','id']
    finally:
        reopened.conn.close()


def test_a_poll_skips_project_databases_with_no_commit_since_it_caught_up(scoped, monkeypatch):
    """The window polls the feed all the time: a project database nothing was committed to is not asked again."""
    net, stores = scoped
    bind(net)
    activity_index.bootstrap(net)
    event(stores[1], 1, 10, 'first')
    event(stores[2], 2, 20, 'second')
    activity_index.sync(net, drain=True)
    if activity_index._stamp(stores[1]) is None:
        pytest.skip('no WAL index to read on this platform: every poll reads, as before')
    asked = []
    for pid, store in stores.items():
        original = store.one
        def one(sql, *args, original=original, pid=pid):
            if 'MAX(id)' in sql:
                asked.append(pid)
            return original(sql, *args)
        monkeypatch.setattr(store, 'one', one)
    activity_index.sync(net)
    activity_index.sync(net)
    assert asked == []
    event(stores[2], 2, 21, 'later')  # a commit to one database: only it is read again, and its event delivered
    activity_index.sync(net)
    assert 2 in asked and (stores[1] is stores[2] or 1 not in asked)
    assert [row['detail'] for row in net.events_after(0)['events']][-1] == 'later'


def test_a_poll_never_waits_for_another_delivery_or_the_catalog_writer(scoped):
    """The window polls the feed on the UI lane: a poll that queued behind another poll's delivery and then behind the
    catalog's writer (busy with seven Autopilots) held a lane worker 10-20 s, and the whole window waited with it."""
    import threading
    import time
    net, stores = scoped
    bind(net)
    activity_index.bootstrap(net)
    mark = net.events_after(None)['last']
    event(stores[1],1,5,'while busy')

    # Another thread is delivering: the poll answers at once from what is indexed.
    lock = net.__dict__.setdefault('_activity_delivery_lock',threading.RLock())
    held, release = threading.Event(), threading.Event()
    def deliverer():
        with lock:
            held.set()
            release.wait(10)
    other = threading.Thread(target=deliverer);other.start();held.wait(5)
    started = time.monotonic()
    assert net.events_after(mark)['events'] == []
    assert time.monotonic() - started < 2
    release.set();other.join()
    net.__dict__['_activity_sync_future'].result(10)  # the catch-up it started delivers once the lock is free
    assert [row['detail'] for row in net.events_after(mark)['events']] == ['while busy']
    mark = net.events_after(None)['last']
    event(stores[1],1,6,'writer busy')

    # The catalog's writer is busy: the poll writes nothing, waits for nothing, and a background thread delivers.
    held.clear();release.clear()
    def writer():
        with net.store.tx():
            held.set()
            release.wait(10)
    other = threading.Thread(target=writer);other.start();held.wait(5)
    started = time.monotonic()
    assert net.events_after(mark)['events'] == []
    assert time.monotonic() - started < 2
    release.set();other.join()
    net.__dict__['_activity_sync_future'].result(10)  # the catch-up off the request delivers once the writer is free
    assert [row['detail'] for row in net.events_after(mark)['events']] == ['writer busy']


def test_feed_polls_answer_from_the_index_while_a_slow_catch_up_runs(scoped, monkeypatch):
    import threading
    import time
    net, stores = scoped
    bind(net)
    activity_index.bootstrap(net)
    assert net.events_after(None)['events'] == []
    event(stores[1], 1, 10, 'arrives late')
    gate = threading.Event()
    real = activity_index.sync

    def slow(net, **options):
        gate.wait(5)
        return real(net, **options)
    monkeypatch.setattr(activity_index, 'sync', slow)
    monkeypatch.setattr(activity_index, 'SYNC_WAIT', 0.05)
    started = time.monotonic()
    assert net.events_after(0)['events'] == []  # answered from the index as it is
    assert net.recent_events(5) == []  # shares the catch-up already running
    assert time.monotonic() - started < 2
    gate.set()
    for _ in range(100):
        rows = net.events_after(0)['events']
        if rows:
            break
        time.sleep(0.02)
    assert [row['detail'] for row in rows] == ['arrives late']


def test_first_ask_waits_for_the_catch_up_so_a_backlog_is_never_new(scoped, monkeypatch):
    import threading
    net, stores = scoped
    bind(net)
    activity_index.bootstrap(net)
    event(stores[1], 1, 10, 'backlog')
    real = activity_index.sync
    delay = threading.Event()

    def slow(net, **options):
        delay.wait(0.3)
        return real(net, **options)
    monkeypatch.setattr(activity_index, 'sync', slow)
    monkeypatch.setattr(activity_index, 'SYNC_WAIT', 0.01)
    first = net.events_after(None)
    assert net.events_after(first['last'])['events'] == []
