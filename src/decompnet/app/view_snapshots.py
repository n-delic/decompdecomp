"""Bounded, per-engine view snapshots; no source code or game bytes are retained here."""
import contextvars
import hashlib
import json
import logging
import sys
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor

from ..read_cache import ReadPending

SNAPSHOT_WAIT_SECONDS = 10
LATEST_WAIT_SECONDS = 0.5  # how long a request waits for a refresh before it takes the last answer
LATEST_REFRESHERS = 4  # (2 queued every project's first builds behind each other after a restart)
BUSY_LOG_SECONDS = 60


def _owner_stack(thread_id):
    """App frame names only: never locals, source lines or absolute paths."""
    frame = sys._current_frames().get(thread_id)
    names = []
    try:
        for _ in range(32):
            if frame is None or len(names) == 8:break
            code = frame.f_code
            path = code.co_filename.replace('\\', '/')
            if '/decompnet/' in path:
                names.append(path.rsplit('/', 1)[-1][:64] + ':' + code.co_name[:64] + ':' + str(frame.f_lineno))
            frame = frame.f_back
        return ' > '.join(names) or 'unavailable'
    finally:
        del frame


class MapPayload(dict):
    """A cached immutable-by-convention map has a unique wire-cache identity."""
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.wire_key = object()


MAX_MAPS = 8  # most-recently-viewed project function maps kept for incremental patching


class Snapshots:
    def __init__(self, limit=100_000):
        self.limit = limit
        self.lock = threading.Lock()
        self.ready = OrderedDict()
        self.pending = {}
        self.maps = OrderedDict()
        self.map_locks = {}
        self.map_owners = {}
        self.busy_logged = {}
        self.latest_values = OrderedDict()  # key -> (version, expires, value): latest()'s last answers
        self.refreshing = {}  # key -> the Future of the refresh running for it
        self._refresher = None

    def busy(self, kind, owner):
        """One bounded diagnostic per owner/lane per minute; keep the original timeout."""
        thread_id, started, phase = owner or (None, None, 'unknown')
        now = time.monotonic()
        with self.lock:
            key = kind, thread_id
            if now - self.busy_logged.get(key, float('-inf')) < BUSY_LOG_SECONDS:return
            if len(self.busy_logged) >= 64:self.busy_logged.pop(next(iter(self.busy_logged)))
            self.busy_logged[key] = now
        age = max(0, now-started) if started is not None else 0
        logging.getLogger('decompdecomp').warning(
            'Project view preparation busy lane=%s phase=%s owner_age=%.3fs owner_stack=%s',
            kind, phase, age, _owner_stack(thread_id))

    def map_phase(self, pid, phase):
        with self.lock:
            thread_id, started, _ = self.map_owners[pid]
            self.map_owners[pid] = thread_id, started, phase

    def get(self, key, build, weight=lambda value: 1, ttl=30):
        with self.lock:
            item = self.ready.get(key)
            if item and item[0] > time.monotonic():
                self.ready.move_to_end(key)
                return item[1]
            future = self.pending.get(key)
            owner = future is None
            if owner:
                future = self.pending[key] = Future()
                future.builder_thread = threading.get_ident()
                future.builder_started = time.monotonic()
        if not owner:
            if future.builder_thread == threading.get_ident():
                raise RuntimeError('A project snapshot cannot wait for its own builder.')
            try:
                return future.result(timeout=SNAPSHOT_WAIT_SECONDS)
            except TimeoutError:
                if future.done() and isinstance(future.exception(), TimeoutError):
                    raise future.exception()  # Preserve a builder's own timeout.
                self.busy('snapshot', (future.builder_thread, future.builder_started, 'building snapshot'))
                raise ReadPending('The project view is still being prepared. Try again shortly.') from None
        try:
            value = build()
            cost = max(1, weight(value))
            with self.lock:
                if cost <= self.limit:
                    self.ready[key] = (time.monotonic() + ttl, value, cost)
                    while sum(v[2] for v in self.ready.values()) > self.limit or len(self.ready) > 64:
                        self.ready.popitem(last=False)
            future.set_result(value)
            return value
        except BaseException as error:
            future.set_exception(error)
            raise
        finally:
            with self.lock:
                self.pending.pop(key, None)


    def latest(self, key, version, build, ttl=5, wait=LATEST_WAIT_SECONDS, first_wait=None):
        """The last answer for key, refreshed off the request's thread when version moves or ttl passes.

        The project page's overview pieces (the helper match count, code coverage, cross-game results) are plain
        reads, but on a busy home they waited 5-15 s for the database while agents wrote, and held the four page
        workers so the whole window stalled. A request waits up to `wait` for a fresh answer and otherwise gets the
        last one; only the first request for a key, with nothing to show, waits for its build: up to `first_wait`
        (SNAPSHOT_WAIT_SECONDS by default), then ReadPending while the build goes on."""
        now = time.monotonic()
        with self.lock:
            entry = self.latest_values.get(key)
            if entry is not None:
                self.latest_values.move_to_end(key)
                if entry[0] == version and entry[1] > now:
                    return entry[2]
            future = self.refreshing.get(key)
            if future is None:
                future = self.refreshing[key] = Future()
                if self._refresher is None:
                    self._refresher = ThreadPoolExecutor(LATEST_REFRESHERS, thread_name_prefix='overview-refresh')
                refresher = self._refresher
            else:
                refresher = None
        if refresher is not None:
            refresher.submit(contextvars.copy_context().run, self._refresh, key, version, build, ttl, future)
        try:
            return future.result(timeout=wait if entry is not None else
                                 SNAPSHOT_WAIT_SECONDS if first_wait is None else first_wait)
        except TimeoutError:
            if entry is not None:
                return entry[2]
            raise ReadPending('The project view is still being prepared. Try again shortly.') from None
        except Exception:
            if entry is not None:
                return entry[2]  # keep showing the last answer; the next request tries again
            raise

    def _refresh(self, key, version, build, ttl, future):
        try:
            value = build()
        except BaseException as error:
            with self.lock:
                self.refreshing.pop(key, None)
            future.set_exception(error)
            return
        with self.lock:
            self.latest_values[key] = (version, time.monotonic() + ttl, value)
            self.latest_values.move_to_end(key)
            while len(self.latest_values) > 256:
                self.latest_values.popitem(last=False)
            self.refreshing.pop(key, None)
        future.set_result(value)


def cache(net):
    # Atomic setdefault keeps one cache when the first requests arrive together.
    existing = net.__dict__.get('_view_snapshots')
    return existing if existing is not None else net.__dict__.setdefault('_view_snapshots', Snapshots())


def peer_revision(net):
    projects = net.store.all('SELECT id FROM projects ORDER BY id')
    if getattr(net, '_project_files', None) is None:
        if all(net.project_store(row['id']) is net.store for row in projects):
            return net.store.read_version('targets')
        return tuple((row['id'], net.project_store(row['id']).read_version('targets')) for row in projects)
    # Peeked, not opened: every refresh of the viewed project's function map opened all 302 of a home's
    # projects to read this one number, and kept them from ever going cold (project_files.close_cold).
    def targets(pid):
        row = net.peek_project(pid, "SELECT revision FROM read_revisions WHERE kind='targets'")
        return row['revision'] if row else 0
    return tuple((row['id'], targets(row['id'])) for row in projects)


PEER_REVISION_SECONDS = 10


# The first map after a restart waited the full SNAPSHOT_WAIT_SECONDS (10 s) for the twin check and held a page worker
# meanwhile. It now gives up after a second: /api/map answers 503 + Retry-After (the window keeps its quick map) while
# the check goes on in the background, and a later ask gets it.
FIRST_MAP_WAIT = 1.0


def current_peer_revision(net):
    """peer_revision, read at most every PEER_REVISION_SECONDS and off the request's thread (Snapshots.latest).

    It peeks every project of the home (about 300), and each function map build asked it again: on a busy home that
    held a page worker for 10 s. Another game's new functions reach the map's twin marks a few seconds later."""
    if getattr(net, '_project_files', None) is None or getattr(net.store._local, 'in_tx', False):
        return peer_revision(net)
    return cache(net).latest(('peer-revision',), 0, lambda: peer_revision(net), ttl=PEER_REVISION_SECONDS,
                             first_wait=FIRST_MAP_WAIT)


def cross_project_ids(net, proj):
    revision = current_peer_revision(net)
    home = net.project_store(proj['id'])
    if home is not net.store:
        # Kept per revision (peeked: peer_revision), in memory and in the project: each refresh of the function map
        # opened every game to hash its functions, and kept all of a home's projects open.
        from contextlib import nullcontext
        borrowing = getattr(net, 'borrowing_projects', nullcontext)
        key = ('map-peers-of', proj['id'], proj['arch'], proj['big_endian'])
        def saved():
            with borrowing():
                return frozenset(persistent(home, key, revision, lambda: sorted(split_peers(net, proj, revision))))
        if getattr(home._local, 'in_tx', False):
            return home.read_cache.get(key, revision, saved)
        # When another game changed, the peers are hashed again (10 s on a busy home): the map keeps its last
        # twin marks meanwhile instead of holding a page worker.
        return cache(net).latest(('map-peers-of', proj['id']), revision,
                                 lambda: home.read_cache.get(key, revision, saved), ttl=3600, first_wait=FIRST_MAP_WAIT)
    def build():
        rows = net.store.all('SELECT f.id,f.project_id,f.target FROM functions f JOIN projects p ON p.id=f.project_id '
                             'WHERE p.arch=? AND p.big_endian=? AND f.gone_mark IS NULL AND length(f.target)>0',
                             proj['arch'], proj['big_endian'])
        owners = {}
        for row in rows:
            owners.setdefault(row['target'], set()).add(row['project_id'])
        return frozenset(row['id'] for row in rows if len(owners[row['target']]) > 1)
    def persisted():
        return frozenset(persistent(net.store, ('map-peers', proj['arch'], proj['big_endian']), revision,
                                    lambda: list(build())))
    return net.store.read_cache.get(('map-peers', proj['arch'], proj['big_endian']), revision, persisted)


PEER_TARGETS = 'SELECT id,target FROM functions WHERE project_id=? AND gone_mark IS NULL AND length(target)>0'
MAX_PEER_DIGEST_BYTES = 64 << 20  # every function of a home of 367 games (762,000) is about 6 MB


def _digest(target):
    return int.from_bytes(hashlib.sha256(target).digest()[:8], 'little')


def peer_digests(net, pid, revision):
    """The code digests of another project's functions, kept per targets revision for the whole app.

    They were kept in each project's own store, which `borrowing` closes again: so whenever any game's code changed
    (a reimport, a split, an agent's boundary call), the next function map opened every project of the processor, 236
    of a home's 299, installed their views and hashed all their functions, for ten to fifteen minutes. Now only the
    games whose code changed are read again, through a read-only peek that never opens a store."""
    cache = net.__dict__.setdefault('_map_peer_digests', OrderedDict())
    lock = net.__dict__.setdefault('_map_peer_digests_lock', threading.Lock())
    if revision is not None:
        with lock:
            hit = cache.get(pid)
            if hit is not None and hit[0] == revision:
                cache.move_to_end(pid)
                return hit[1]
    from array import array
    digests = array('Q', sorted({_digest(row['target']) for row in net.peek_project_rows(pid, PEER_TARGETS, pid)}))
    if revision is not None:
        with lock:
            cache[pid] = (revision, digests)
            cache.move_to_end(pid)
            total = sum(len(item[1]) * item[1].itemsize for item in cache.values())
            while len(cache) > 1 and total > MAX_PEER_DIGEST_BYTES:
                _, (_, gone) = cache.popitem(last=False)
                total -= len(gone) * gone.itemsize
    return digests


def split_peers(net, proj, revision=None):
    """Functions of `proj` whose code another project of the same processor also has. `revision` is peer_revision's
    per-project targets revisions; without it every peer is read again."""
    revisions = dict(revision) if isinstance(revision, tuple) else {}
    own = {row['id']: _digest(row['target'])
           for row in net.project_store(proj['id']).all(PEER_TARGETS, proj['id'])}
    wanted, shared = set(own.values()), set()
    # The catalog knows every project's processor: a game of another one is never read at all.
    for project in net.store.all('SELECT id FROM projects WHERE arch IS ? AND big_endian IS ? AND id<>? ORDER BY id',
                                 proj['arch'], proj['big_endian'], proj['id']):
        if not wanted:
            break
        found = wanted.intersection(peer_digests(net, project['id'], revisions.get(project['id'])))
        shared |= found
        wanted -= found
    return frozenset(fid for fid, value in own.items() if value in shared)


def map_payload(net, slug, since=None, delta=False, *, quick=False):
    if quick:
        # First paint reads this project's function metadata only. Never seed the
        # complete/delta caches with rows whose optional annotations are pending.
        rows = net.function_map(slug, quick=True)
        keys = list(rows[0]) if rows else []
        return MapPayload(sig=net.map_signature(slug) + '.quick', keys=keys,
                          rows=[[r[k] for k in keys] for r in rows], annotations_pending=True)
    store = net.project_store(slug)
    sig = net.map_signature(slug)
    if since == sig:
        return {'sig':sig, 'same':True}
    snapshots = cache(net)
    # A direct SQL/transactional caller must never publish a snapshot that could roll back.
    transactional = getattr(store._local, 'in_tx', False)
    if transactional:
        rows = net.function_map(slug)
    else:
        freshness = store.one("SELECT COALESCE(h.revision,0),COALESCE(h.rewritten,0),COALESCE(t.attempts,0) "
                                  "FROM projects p LEFT JOIN history_revisions h ON h.project_id=p.id "
                                  "LEFT JOIN project_totals t ON t.project_id=p.id WHERE p.slug=?",slug)
        claims = store.all("SELECT c.function_id,c.agent_id,c.expires_at FROM claims c JOIN functions f ON f.id=c.function_id "
                                "JOIN projects p ON p.id=f.project_id WHERE p.slug=? ORDER BY c.function_id",slug)
        link = net.links.get(slug)
        from .function_searches import active
        fingerprint = (tuple(freshness),tuple(tuple(c) for c in claims),repr(link.claims) if link else '',active(net,slug))
        rows = snapshots.get(('map',slug,sig,fingerprint),lambda:incremental_map(net, slug),weight=len)
    keys = list(rows[0]) if rows else []
    def arrays():
        return MapPayload(sig=sig,keys=keys,rows=[[r[k] for k in keys] for r in rows])
    full = arrays() if transactional else snapshots.get(('map-arrays',slug,sig,fingerprint), arrays, weight=lambda value:len(rows))
    if delta and since:
        with snapshots.lock:
            previous = next((value for key,value in reversed(snapshots.ready.items()) if key[:3] == ('map',slug,since)),None)
        if previous:
            old = previous[1]
            # Structural changes need a full layout; ordinary status/score changes replace only their rows.
            if len(old) == len(rows) and all(a['name']==b['name'] and a['vram']==b['vram'] and a['unit']==b['unit']
                                             and a['size']==b['size'] for a,b in zip(old,rows)):
                changed = [[i, full['rows'][i]] for i,(a,b) in enumerate(zip(old,rows)) if a != b]
                if len(changed) < len(rows) // 2:
                    return {'sig':sig,'base':since,'keys':keys,'delta':changed}
    return full


def persistent(store, key, version, build):
    """Private, revision-checked derived metadata survives a restart; uncommitted reads never publish."""
    if getattr(store._local, 'in_tx', False):
        return build()
    key, version = json.dumps(key), json.dumps(version)
    row = store.one('SELECT value FROM read_snapshots WHERE key=? AND version=?', key, version)
    if row:
        try:
            return json.loads(row['value'])
        except ValueError:
            pass
    value = build()
    with store.tx() as db:
        db.execute('INSERT INTO read_snapshots VALUES(?,?,?) ON CONFLICT(key) DO UPDATE '
                   'SET version=excluded.version,value=excluded.value', (key, version, json.dumps(value)))
    return value


def incremental_map(net, slug):
    """Patch changed function rows, retaining full rebuilds for layout or shared evidence changes."""
    from .function_searches import active
    snapshots = cache(net)
    proj = net._project(slug)
    pid = proj['id']
    store = net.project_store(pid)
    with snapshots.lock:
        lock = snapshots.map_locks.setdefault(pid, threading.Lock())
    if not lock.acquire(timeout=SNAPSHOT_WAIT_SECONDS):
        with snapshots.lock:owner = snapshots.map_owners.get(pid)
        snapshots.busy('map', owner)
        raise ReadPending('The function map is still being prepared. Try again shortly.')
    with snapshots.lock:
        snapshots.map_owners[pid] = threading.get_ident(), time.monotonic(), 'reading revisions'
    try:
        revision = store.one('SELECT revision FROM map_clock WHERE id=1')['revision']
        snapshots.map_phase(pid, 'reading shared state')
        shared = (current_peer_revision(net), store.read_version('fingerprints', pid),
                  store.read_version('naming', pid), store.read_version('sdk_names'), proj['config'],
                  repr(net.links[slug].claims) if slug in net.links else '',
                  active(net,slug))
        old = snapshots.maps.get(pid)
        rows = None
        if old and old[0] == shared:
            snapshots.map_phase(pid, 'reading changed functions')
            ids = [r['function_id'] for r in store.all(
                'SELECT function_id FROM map_changes WHERE project_id=? AND revision>?', pid, old[1])]
            positions = {r['id']: i for i, r in enumerate(old[2]) if 'id' in r}
            if len(positions) == len(old[2]) and len(ids) < max(1, len(old[2]) // 2):
                snapshots.map_phase(pid, 'building changed rows')
                changed = net.function_map(slug, function_ids=ids) if ids else []
                structural = ('name', 'vram', 'size', 'unit')
                if len(changed) == len(ids) and all(r['id'] in positions and all(
                    r[k] == old[2][positions[r['id']]][k] for k in structural) for r in changed):
                    rows = list(old[2])
                    for row in changed:
                        rows[positions[row['id']]] = row
        if rows is None:
            snapshots.map_phase(pid, 'building full map')
            rows = net.function_map(slug)
        snapshots.map_phase(pid, 'publishing snapshot')
        with snapshots.lock:
            snapshots.maps[pid] = (shared, revision, rows)
            snapshots.maps.move_to_end(pid)
            while len(snapshots.maps) > MAX_MAPS:
                snapshots.maps.popitem(last=False)
        return rows
    finally:
        with snapshots.lock:snapshots.map_owners.pop(pid, None)
        lock.release()
