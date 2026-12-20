"""Compact global notification order, independent of each project's event ID range.

Migration seeds legacy IDs before workers start. Later delivery is idempotent and
advances a source cursor in the same catalog transaction as its indexed events.
Project history stays in its owning file; this index contains only feed metadata.
"""
import contextvars
import logging
import threading
from concurrent.futures import Future

from ..network import NetworkError
from ..store import in_transaction

READY = 'activity-index-ready'
PREFIX = 'activity-source:'
BATCH = 256
SCHEMA = '''CREATE TABLE IF NOT EXISTS activity_events(
 id INTEGER PRIMARY KEY AUTOINCREMENT,project_id INTEGER NOT NULL,source_id INTEGER NOT NULL,
 agent_id INTEGER,kind TEXT,detail TEXT,created_at REAL,UNIQUE(project_id,source_id));
 CREATE INDEX IF NOT EXISTS idx_activity_project ON activity_events(project_id,id);'''
COLUMNS = 'id,project_id,agent_id,kind,detail,created_at'
SYNC_WAIT = 0.5  # how long the feed's request waits for the catch-up before it answers from the index as it is
FIRST_ASK_WAIT = 300.0  # a window's first ask waits for the catch-up (events_after)


def bootstrap(net):
    """Migration/startup only, while workers are stopped; preserve legacy feed IDs."""
    if in_transaction():raise NetworkError('Activity migration must run outside another database transaction.')
    from .engine.gui import NOTIFY_KINDS
    with net.store.tx() as db:
        if db.execute('SELECT 1 FROM settings WHERE key=?',(READY,)).fetchone():return
        for sql in SCHEMA.split(';'):
            if sql.strip():db.execute(sql)
        maximum = 0
        for store,pids in net.project_stores():
            for pid in pids:
                last = store.one('SELECT COALESCE(MAX(id),0) n FROM events WHERE project_id=?',pid)['n']
                maximum = max(maximum,last)
                after = 0
                while True:
                    rows = store.all('SELECT '+COLUMNS+' FROM events WHERE project_id=? AND id>? AND id<=? ORDER BY id LIMIT 500',pid,after,last)
                    if not rows:break
                    for row in rows:
                        if row['kind'] in NOTIFY_KINDS:
                            db.execute('INSERT INTO activity_events VALUES(?,?,?,?,?,?,?)',
                                       (row['id'],pid,row['id'],row['agent_id'],row['kind'],row['detail'],row['created_at']))
                    after = rows[-1]['id']
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(PREFIX+str(pid),str(last)))
        # The old cursor may point at a routine event excluded from notifications.
        db.execute("DELETE FROM sqlite_sequence WHERE name='activity_events'")
        db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES('activity_events',?)",(maximum,))
        db.execute('INSERT INTO settings VALUES(?,?)',(READY,'1'))


def sync(net, *, drain=False, waiting=True):
    """Bound each project's incremental read; no project writer or payload scan.

    `waiting=False` (the window's polls): never queue. Every open window polls the feed every few seconds on the UI
    lane, which has four workers; each poll waited for the one before it (the delivery lock) and then for the
    catalog's writer, which a home with seven Autopilots holds for seconds at a time. Two polls held half the lane for
    10-20 s each, so the project list, the open game and this panel's own "Loading recent events" all queued behind
    them. A poll that would wait leaves delivery to one background thread and answers from what is indexed already:
    what it missed comes with the next poll."""
    if in_transaction():raise NetworkError('Global activity synchronization must run outside a project transaction.')
    if not net.store.one('SELECT 1 FROM settings WHERE key=?',READY):
        raise NetworkError('The global activity index has not been migrated. Finish database migration before opening this feed.')
    lock = net.__dict__.setdefault('_activity_delivery_lock',threading.RLock())
    if not lock.acquire(blocking=waiting):
        return  # another thread is delivering right now
    try:
        if not _deliver(net, drain=drain, waiting=waiting):
            _deliver_later(net)
    finally:
        lock.release()


def _deliver_later(net):
    """One background thread finishes a delivery a poll could not write without waiting."""
    guard = net.__dict__.setdefault('_activity_later_lock', threading.Lock())
    with guard:
        running = net.__dict__.get('_activity_later')
        if running is not None and running.is_alive():
            return
        def work():
            try:
                sync(net)
            except Exception:  # (the next poll tries again)
                import logging
                logging.getLogger(__name__).exception('Background activity delivery failed')
        thread = threading.Thread(target=work, name='activity-delivery', daemon=True)
        net.__dict__['_activity_later'] = thread
        thread.start()


def _deliver(net, *, drain, waiting):
    """sync()'s work, under its lock. False when it stopped because the catalog's writer was busy (`waiting=False`)."""
    from .engine.gui import NOTIFY_KINDS
    sources = []
    cursors = {row['key']:row['value'] for row in net.store.all(
        "SELECT key,value FROM settings WHERE key GLOB ?", PREFIX+'*')}
    # A project database with no commit since this process last caught up with it has nothing new: the window polls
    # this all the time, and a MAX(id) query per project per poll was ~100 s of the app's CPU in 20 minutes with
    # many projects. The stamp is SQLite's WAL index header (shared memory: any process's commit changes it),
    # taken before the reads, so a commit during them is seen next time. No stamp (Windows): always read.
    caught = net.__dict__.setdefault('_activity_caught_up', {})
    stamps = {}
    for store,pids in _sources(net, cursors):
        stamp = _stamp(store)
        mark = (stamp, tuple(pids), tuple(cursors.get(PREFIX+str(pid)) for pid in pids)) if stamp is not None else None
        if mark is not None and caught.get(id(store)) == mark:
            continue
        stamps[id(store)] = (store, pids, stamp)
        for pid in pids:
            key = PREFIX+str(pid)
            after = int(cursors.get(key,'0'))
            maximum = store.one('SELECT COALESCE(MAX(id),0) n FROM events WHERE project_id=?',pid)['n']
            sources.append([store,pid,key,after,maximum])
    def remember():
        """The stores whose every project is read up to its maximum: skipped until their next commit."""
        for ident,(store,pids,stamp) in stamps.items():
            mine = [source for source in sources if source[0] is store]
            if stamp is not None and all(source[3] >= source[4] for source in mine):
                caught[ident] = (stamp, tuple(pids), tuple(cursors.get(PREFIX+str(pid)) for pid in pids))
            else:
                caught.pop(ident, None)
    while True:
        pending,advances = [],[]
        for source in sources:
            store,pid,key,after,maximum = source
            if after >= maximum:continue
            rows = store.all('SELECT '+COLUMNS+' FROM events WHERE project_id=? AND id>? AND id<=? ORDER BY id LIMIT ?',pid,after,maximum,BATCH)
            if not rows:continue
            pending.extend(row for row in rows if row['kind'] in NOTIFY_KINDS)
            source[3] = rows[-1]['id']
            advances.append((key,str(source[3])))
        if not advances:
            remember()
            return True
        pending.sort(key=lambda row:(row['created_at'] or 0,row['project_id'],row['id']))
        with (net.store.tx() if waiting else net.store.try_tx()) as db:
            if db is None:  # the catalog's writer is busy: nothing written, nothing remembered as caught up
                return False
            db.executemany('INSERT OR IGNORE INTO activity_events(project_id,source_id,agent_id,kind,detail,created_at) VALUES(?,?,?,?,?,?)',
                           [(row['project_id'],row['id'],row['agent_id'],row['kind'],row['detail'],row['created_at']) for row in pending])
            db.executemany('INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET '
                           'value=CAST(MAX(CAST(value AS INTEGER),CAST(excluded.value AS INTEGER)) AS TEXT)',advances)
        for key,value in advances:  # (what the catalog holds now, as the next poll reads it)
            cursors[key] = str(max(int(value), int(cursors.get(key) or 0)))
        if not drain:
            remember()
            return True


def sync_soon(net, wait=None):
    """Catch the index up off the request's thread, waiting at most `wait` (SYNC_WAIT).

    The catch-up peeks every project of the home for new events: on a busy home that held the feed's request (and the
    page worker under it) for 30-65 s. One catch-up runs at a time and later asks share it; the request answers from
    the index as it is, which is a consistent list a few seconds behind, and the next poll sees the rest."""
    if in_transaction():raise NetworkError('Global activity synchronization must run outside a project transaction.')
    if not net.store.one('SELECT 1 FROM settings WHERE key=?',READY):
        raise NetworkError('The global activity index has not been migrated. Finish database migration before opening this feed.')
    guard = net.__dict__.setdefault('_activity_sync_guard', threading.Lock())
    with guard:
        future = net.__dict__.get('_activity_sync_future')
        if future is None or future.done():
            future = net.__dict__['_activity_sync_future'] = Future()
            context = contextvars.copy_context()
            threading.Thread(target=context.run, args=(_catch_up, net, future), name='activity-sync', daemon=True).start()
    try:
        future.result(timeout=SYNC_WAIT if wait is None else wait)
    except TimeoutError:
        pass  # still catching up: the index answers as it is


def _catch_up(net, future):
    try:
        sync(net, drain=True)
    except BaseException as error:
        logging.getLogger('decompdecomp').warning('Activity feed catch-up failed: %s', error,
                                                  exc_info=not isinstance(error, NetworkError))
        future.set_exception(error)
    else:
        future.set_result(None)


def _stamp(store):
    """(WAL index header, this process's commit count) of `store`, or None when it has none to read."""
    read = getattr(store, '_wal_stamp', None)
    stamp = read() if read is not None else None
    return None if stamp is None else (stamp, getattr(store, '_commit_seq', 0))


def _sources(net, cursors):
    """The stores the feed reads: every open project, and a closed one only when a peek finds events past its cursor.
    The window polls this, and listing project_stores() opened all 302 projects of a home."""
    files = getattr(net, '_project_files', None)
    if files is None:
        return net.project_stores()
    with files.lock:
        opened = set(files.opened)
    found = []
    for row in net.store.all('SELECT id FROM projects ORDER BY id'):
        pid = row['id']
        if pid not in opened:
            top = net.peek_project(pid, 'SELECT COALESCE(MAX(id),0) n FROM events WHERE project_id=?', pid)
            if not top or top['n'] <= int(cursors.get(PREFIX+str(pid), '0')):
                continue
        found.append((net.project_store(pid), [pid]))
    return found


def selected(net):
    # Projects have their own databases: asking each project_store() to find that out opened every project.
    return getattr(net, '_project_files', None) is not None or any(store is not net.store for store,_ in net.project_stores())


def _rows(net, after, last, limit, recent=False):
    from .engine.gui import MATCHER_ACTIVITY  # saved-progress judges' rechecks are not matcher news
    # Shared identity labels remain current, and removed projects leave the feed.
    direction = 'DESC' if recent else 'ASC'
    rows = net.store.all('SELECT e.id,e.project_id,e.kind,e.detail,e.created_at,a.name AS agent,p.slug,p.name AS project '
        'FROM activity_events e JOIN projects p ON p.id=e.project_id LEFT JOIN agents a ON a.id=e.agent_id '
        f"WHERE e.id>? AND e.id<=? AND {MATCHER_ACTIVITY} "
        f'ORDER BY e.id {direction} LIMIT ?',after,last,limit)
    titles = {}
    for pid in {row['project_id'] for row in rows}:
        # A peek: the feed's projects need not be opened to be named.
        current = (net.peek_project(pid, 'SELECT slug,name FROM projects WHERE id=?', pid)
                   if getattr(net, '_project_files', None) is not None
                   else net.project_store(pid).one('SELECT slug,name FROM projects WHERE id=?',pid))
        if current is None:raise NetworkError('A notification project is missing from its database. Restore a consistent backup.')
        titles[pid] = current
    return [{k:row[k] for k in ('id','kind','detail','created_at','agent')} |
            {'slug':titles[row['project_id']]['slug'],'project':titles[row['project_id']]['name']} for row in rows]


def events_after(net, after, limit):
    # A window's first ask sets where its notifications start: it waits for the whole catch-up, or events still on
    # their way into the index would later show as new ones. Its polls after that answer from the index as it is.
    sync_soon(net, wait=None if after is not None else FIRST_ASK_WAIT)
    row = net.store.one("SELECT seq FROM sqlite_sequence WHERE name='activity_events'")
    last = row['seq'] if row else 0
    if after is None:return {'last':last,'events':[]}
    rows = _rows(net,after,last,limit)
    return {'last':rows[-1]['id'] if len(rows)==limit else last,'events':rows}


def recent_events(net, limit):
    sync_soon(net)
    return _rows(net,0,9223372036854775807,limit,recent=True)
