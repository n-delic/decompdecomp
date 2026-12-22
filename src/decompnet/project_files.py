"""Strict catalog-to-project file registry and recoverable project publication."""
import json
import threading
import time
from collections import OrderedDict
from contextlib import closing, contextmanager
from pathlib import Path

from .project_migration import KEY as JOURNAL
from .project_migration import parse, save, state
from .store import CorruptDatabaseError, Store

PENDING = 'project-registration:'
# Most-recently-used project stores that retain warm reader pools & ReadCaches. A busy home works 10-20 projects at
# once (helpers, Autopilot, drafts, saves): with 8, each open trimmed projects in use, whose next reads rebuilt their
# readers and caches.
MAX_HOT_STORES = 24
# How often a cached lookup trims the cold stores. Trimming only when a new store opened meant that once a
# cross-project scan had opened every project, nothing was trimmed again: a home with 302 projects kept ~600 idle
# readers and their caches for good.
TRIM_EVERY_SECONDS = 30.0
# Rows peek() remembers: a few per project. A home with 299 projects peeked more distinct rows per sidebar refresh
# than 4,096, and a cyclic scan through more keys than an LRU holds misses every time: each peek then needed a reader.
MAX_PEEKED = 32768
# Read-only connections peek() keeps between calls. The sidebar peeks every project every 5 s, and each project an
# agent was working in had changed since the last time, so each refresh opened (functions registered, pragmas set)
# and closed a connection per busy game: 0.3-0.5 s each while the app was busy, most of /api/projects' 18 s.
# 32 was too few for a home with 299 projects: a scan through every project with an LRU smaller than the scan finds
# none of its connections kept, so every peek opened one (the app's thread-cpu report charged a third of its processor
# time to opening and closing them). Each reader holds 3 descriptors (the app raises its limit to 8,192) and a page
# cache that only grows to what its peeks read.
MAX_PEEK_READERS = 512
# Free readers kept for one project: the sidebar, the rooms check and a twins scan peek the same busy game at once,
# and with one kept the second thread's connection was closed on return, then opened again on the next peek.
PEEK_READERS_PER_PROJECT = 2
# A cold project's database is closed once nobody has asked for it this long, nothing is working in it, and no
# code still holds its Store. A donor search after each match read every compatible game and left all 302 of a
# home's projects open until the app quit: only the projects the user opens should stay open.
CLOSE_AFTER_SECONDS = 300.0


class Files:
    def __init__(self,net):
        self.net,self.catalog = net,net.store
        self.lock = threading.RLock()
        self.opened = OrderedDict()
        self.removed = set()
        self.slugs = {}  # slug -> id of an opened project: a slug never changes, and this was 88 reads a compile
        # Called once with each store as it first opens (network.py clears a dead permuter's leases there),
        # so startup needn't open every project's database to do it.
        self.on_open = []
        self._trimmed_at = time.monotonic()
        # Which code opened projects' stores (/api/debug/memory): idle projects must stay closed, and when they
        # don't, this names the scan that opened them.
        self.openers = {}
        self.used = {}  # project id -> when its store was last asked for
        self.closed = 0  # cold stores closed so far (/api/debug/memory)
        self.borrows = {}  # how borrowed() ended: closed, or why the store stayed open
        self._scopes = []  # borrowing(): the projects each scope's work opened
        self._peeked = OrderedDict()  # (project, sql, args, many) -> (file stamps, row or rows, monotonic read time)
        self._journal_kept = None  # (the journal row's text, parsed)
        self._peek_readers = OrderedDict()  # project id -> (path, [free _ThreadReader]), taken out while in use
        from .writer_gate import WriterGate
        self.publication = WriterGate(str(self.catalog.path)+'.project-publication')
        self.recover()

    def trim_idle(self, keep: int = MAX_HOT_STORES) -> int:
        """Trim idle reader pools and caches on least-recently-used open project stores."""
        keep = max(1, int(keep))
        with self.lock:
            excess = len(self.opened) - keep
            if excess <= 0:
                return 0
            victims = list(self.opened.values())[:excess]
        for store in victims:
            store.trim_idle()
        del victims, store
        self.close_cold(keep)
        from .memory_release import release
        release()  # what the trimmed readers and caches freed goes back to the system, not the allocator
        return excess

    def close_cold(self, keep: int = MAX_HOT_STORES, now: float | None = None) -> int:
        """Close the least-recently-used stores beyond `keep` that nobody asked for in CLOSE_AFTER_SECONDS, whose
        project is not active (viewed, an agent or a job working in it) and that no other code holds: a cache or a
        caller with the Store keeps it open, so nothing is ever left with a closed connection. Asking for the
        project again opens it again."""
        now = time.monotonic() if now is None else now
        with self.lock:
            candidates = list(self.opened)[:max(0, len(self.opened) - max(1, int(keep)))]
        closed, used = 0, getattr(self, 'used', {})
        kept = {'used': 0, 'active': 0, 'held': 0}  # why cold stores stayed open (/api/debug/memory)
        for pid in candidates:
            if now - used.get(pid, now) < CLOSE_AFTER_SECONDS:
                kept['used'] += 1
                continue
            why = self._close(pid)
            if why is None:closed += 1
            elif why in kept:kept[why] += 1
        self.kept = kept
        return closed

    def _close(self, pid: int, extra: int = 0) -> str | None:
        """Close one project's store unless it is active or other code holds it (`extra`: references the caller
        holds itself); None when closed, else why not."""
        import sys
        with self.lock:
            store = self.opened.get(pid)
            if store is None:return 'closed'
            slug = getattr(store, 'project_slug', None)
        policy = getattr(self.net, 'project_activity', None)
        try:
            if slug and policy is not None and policy.active(slug):return 'active'
        except Exception:  # advisory: when in doubt, keep it open
            return 'active'
        with self.lock:
            # One reference here, one from `opened` and the argument; any more is someone else's: a Store holds none to
            # itself. What it held was measured as it opened, before, and a thread sampler (thread_cpu, lane_watch) that
            # caught the opening keeps its frames for a moment: counted as the Store's own, they later hid a real holder,
            # and disconnecting a manual connection found the database closed under it (three error reports).
            if self.opened.get(pid) is not store or sys.getrefcount(store) > 3 + extra:
                return 'held'
            del self.opened[pid]
            self.used.pop(pid, None)
            self.slugs = {k: v for k, v in self.slugs.items() if v != pid}
            self.closed += 1
        try:
            store.close_readers()
            store.conn.close()
        except Exception:
            pass
        return None

    @contextmanager
    def borrowing(self):
        """Close what opens while background work runs (in any of its threads) once it ends, unless it is active or
        held: the reuse cascade after each match reads every compatible game, each step its own way."""
        opened = set()
        with self.lock:self._scopes.append(opened)
        try:
            yield
        finally:
            with self.lock:
                # By identity: two scopes' sets can be equal (both empty), and list.remove took another thread's,
                # which then failed its own (an error report: "list.remove(x): x not in list").
                self._scopes = [scope for scope in self._scopes if scope is not opened]
                gone = [pid for pid in opened if pid in self.opened]
            for pid in gone:
                why = self._close(pid) or 'closed'
                with self.lock:self.borrows[why] = self.borrows.get(why, 0) + 1

    @contextmanager
    def borrowed(self, pid: int):
        """Background work that reads another project (a donor search) closes it again afterwards if it was
        closed before: it ran after every match and kept all of a home's projects open."""
        with self.lock:
            was_open = pid in self.opened
        try:
            yield
        finally:
            if not was_open:
                why = self._close(pid) or 'closed'
                with self.lock:self.borrows[why] = self.borrows.get(why, 0) + 1

    def _journal(self):
        """The catalog's journal of project databases, parsed once per version of its row. Every peek of a closed
        project asks it: a brief's hints from other games peek each of 300 projects, and each read and parsed it."""
        row = self.catalog.cached_one('SELECT value FROM settings WHERE key=?', JOURNAL)
        text = None if row is None else row['value']
        kept = self._journal_kept
        if kept is not None and kept[0] == text:
            return kept[1]
        value = parse(row)
        self._journal_kept = (text, value)
        return value

    @staticmethod
    def _stamp(path):
        """A database's files as they are now: any commit changes them."""
        stamp = []
        for name in (Path(path), Path(str(path) + '-wal')):
            try:
                info = name.stat()
                stamp.append((info.st_mtime_ns, info.st_size))
            except FileNotFoundError:
                stamp.append(None)
        return stamp

    def _remembered(self, key, stamp):
        # Read without the lock (one dict lookup is atomic): every peek of every project asked for it, and under load
        # a thread holding it waited long for the interpreter to run it again, so the sidebar and the activity feed
        # queued 10 s and more behind one dict lookup.
        cached = self._peeked.get(key)
        if cached is not None and cached[0] == stamp:
            self._touch(key)
            return True, cached[1]
        return False, None

    def _recent(self, key, max_age):
        """A remembered value read under `max_age` seconds ago, whatever was written since (peek's max_age)."""
        cached = self._peeked.get(key)
        if cached is None or len(cached) < 3 or time.monotonic() - cached[2] >= max_age:
            return False, None
        self._touch(key)
        return True, cached[1]

    def _touch(self, key):
        # The recency move only takes the lock when it is free (see _remembered).
        if self.lock.acquire(blocking=False):
            try:
                if key in self._peeked:
                    self._peeked.move_to_end(key)
            finally:
                self.lock.release()

    def _open_store(self, pid):
        """The project's open Store or None, read without the lock (see _remembered): asked by every peek."""
        return None if pid in self.removed else self.opened.get(pid)

    def _remember(self, key, stamp, value):
        with self.lock:
            self._peeked[key] = (stamp, value, time.monotonic())
            while len(self._peeked) > MAX_PEEKED:
                self._peeked.popitem(last=False)

    def stamp_of(self, pid: int):
        """The stamp peek() keeps a project's rows by (its files' sizes and times): a caller that peeks every project
        compares these to know, without reading, whether a new round of peeks can answer anything different."""
        store = self._open_store(pid)
        if store is not None:
            return self._stamp(store.path)
        journal = self._journal()
        relative = journal['projects'].get(str(pid)) if journal and journal['phase'] == 'ready' else None
        return None if relative is None else self._stamp(self.path(pid, relative))

    def peek(self, pid: int, sql: str, *args, many: bool = False,
             remember: bool | None = None, max_age: float | None = None) -> dict | list[dict] | None:
        """One row from a project's database without opening its Store: an open project answers from its own,
        any other through a short-lived read-only connection, remembered until its files change.

        The sidebar's summaries and the rooms check at startup read one row of every project: with a Store each,
        a home with 302 projects kept all 302 open, with their readers and caches, from the first minute on.

        `many`: every row, remembered only with `remember` (a few small rows: never code). A brief's hints from
        other games ask each of 300 projects for a few rows, open or not; read afresh, that was ~1,000 reads a
        get_function in a busy home.
        `max_age`: a remembered answer read under that many seconds ago is returned even if the project was written
        since, without looking at its files. For lists that may lag a little: a function's donors from other games
        asked ~270 projects twice per brief, and in a busy home 301 of 370 project databases were written within 30
        minutes (claims, notes, counters), so the stamp almost never held and each find_similar read them all again
        (median 127 s), though only a dozen games a minute changed anything a donor list reads."""
        remember = not many if remember is None else remember
        if remember and max_age:
            hit, value = self._recent((pid, sql, args, many), max_age)
            if hit:
                return [dict(row) for row in value] if many else value
        store = self._open_store(pid)
        if store is not None:
            # An open project's rows are kept by its files' stamp too: its Store's cached_one keeps one row per reader,
            # so the sidebar's and a brief's rounds of several queries over every project never found theirs.
            stamp = self._stamp(store.path) if remember else [None]
            key = (pid, sql, args, many)
            if stamp[0] is not None:
                hit, value = self._remembered(key, stamp)
                if hit:
                    return [dict(row) for row in value] if many else value
            if many:
                value = [dict(row) for row in store.all(sql, *args)]
            else:
                row = store.one(sql, *args) if stamp[0] is not None else store.cached_one(sql, *args)
                value = None if row is None else dict(row)
            if stamp[0] is not None:
                self._remember(key, stamp, value)
            return [dict(row) for row in value] if many else value
        journal = self._journal()
        relative = journal['projects'].get(str(pid)) if journal and journal['phase'] == 'ready' else None
        if relative is None:
            if many:return [dict(row) for row in self.get(pid).all(sql, *args)]
            row = self.get(pid).cached_one(sql, *args)  # not published yet: get() says what is wrong
            return None if row is None else dict(row)
        path = self.path(pid, relative)
        stamp = self._stamp(path)
        if stamp[0] is None:
            raise ValueError('The project database is missing: ' + str(path) + '. Restore it from a consistent backup.')
        key = (pid, sql, args, many)
        if remember:
            hit, value = self._remembered(key, stamp)
            if hit:
                return [dict(row) for row in value] if many else value
        reader = self._peek_reader(pid, path)
        try:
            cursor = reader.conn.execute(sql, args)
            value = [dict(row) for row in cursor.fetchall()] if many else cursor.fetchone()
        except BaseException:
            reader.conn.close()
            raise
        self._return_peek_reader(pid, path, reader)
        if not many:
            value = None if value is None else dict(value)
        if remember:  # (many rows only when asked: those can carry code blobs)
            self._remember(key, stamp, value)
        return [dict(row) for row in value] if many else value

    def _peek_reader(self, pid, path):
        """A read-only connection to `pid`'s database for one peek, reused from an earlier one when there is one free.
        Outside a transaction each statement sees what is committed, so a kept connection reads current data."""
        stale = []
        with self.lock:
            kept = self._peek_readers.get(pid)
            reader = None
            if kept is not None and kept[0] != path:
                stale = self._peek_readers.pop(pid)[1]
            elif kept is not None:
                reader = kept[1].pop()
                if not kept[1]:
                    del self._peek_readers[pid]
        for gone in stale:
            gone.conn.close()
        if reader is not None:
            return reader
        from .header_storage import Codec
        from .store import _ThreadReader
        return _ThreadReader(path, Codec(), self.catalog.conn.repair_archive)

    def _peek_reader_count(self):
        return sum(len(free) for _, free in self._peek_readers.values())

    def _return_peek_reader(self, pid, path, reader):
        closing = []
        with self.lock:
            kept = self._peek_readers.get(pid)
            if pid in self.removed or (kept is not None and (kept[0] != path or len(kept[1]) >= PEEK_READERS_PER_PROJECT)):
                closing.append(reader)  # removed meanwhile, moved, or enough of its readers kept already
            else:
                if kept is None:
                    kept = self._peek_readers[pid] = (path, [])
                kept[1].append(reader)
                self._peek_readers.move_to_end(pid)
                count = self._peek_reader_count()
                while count > MAX_PEEK_READERS:
                    oldest = next(iter(self._peek_readers))
                    free = self._peek_readers[oldest][1]
                    closing.append(free.pop(0))
                    count -= 1
                    if not free:
                        del self._peek_readers[oldest]
        for gone in closing:
            gone.conn.close()

    def close_peek_readers(self, pid=None):
        with self.lock:
            pids = list(self._peek_readers) if pid is None else [pid]
            gone = [reader for each in pids if each in self._peek_readers for reader in self._peek_readers.pop(each)[1]]
        for reader in gone:
            reader.conn.close()

    def path(self,pid,relative):
        expected = f'project-databases/{pid}.sqlite3'
        if relative != expected:raise ValueError('Invalid project database location. Restore a consistent catalog backup.')
        path = Path(self.catalog.path).parent/relative
        if path.is_symlink() or path.parent.is_symlink():raise ValueError('Project database locations cannot be symbolic links.')
        return path

    @contextmanager
    def catalog_write(self):
        with self.catalog.tx() as db:
            previous = self.catalog._migration_admin
            self.catalog._migration_admin = True
            try:yield db
            finally:self.catalog._migration_admin = previous

    def get(self,project):
        store = self._get(project)
        now = time.monotonic()
        if now - self._trimmed_at >= TRIM_EVERY_SECONDS:
            self._trimmed_at = now
            if len(self.opened) > MAX_HOT_STORES:
                self.trim_idle(MAX_HOT_STORES)
        return store

    def _get(self,project):
        # An open project needs no catalog read: this is asked on nearly every request and tool call.
        # A removed project (_unpublish) is asked of the catalog again, which no longer has it.
        if type(project) is not int:
            with self.lock:
                known = self.slugs.get(project)
                cached = None if known is None or known in self.removed else self.opened.get(known)
                if cached is not None:
                    self.opened.move_to_end(known)
                    self.used[known] = time.monotonic()
            if cached is not None:return cached
        if type(project) is int:
            with self.lock:
                cached = None if project in self.removed else self.opened.get(project)
                if cached is not None:
                    self.opened.move_to_end(project)
                    self.used[project] = time.monotonic()
            if cached is not None:return cached
        row = self.catalog.one('SELECT id,slug FROM projects WHERE '+('id=?' if type(project) is int else 'slug=?'),project)
        if row is None:
            from .network import NetworkError
            raise NetworkError('This project is not in the catalog. Reopen an existing project or restore its database backup.')
        with self.lock:
            cached = self.opened.get(row['id'])
            if cached is not None:
                self.slugs[row['slug']] = row['id']
                self.opened.move_to_end(row['id'])
                self.used[row['id']] = time.monotonic()
        if cached is not None:return cached
        journal = state(self.catalog)
        relative = journal['projects'].get(str(row['id'])) if journal and journal['phase']=='ready' else None
        if relative is None:raise ValueError('Project database publication is incomplete. Finish the database upgrade before opening this project.')
        path = self.path(row['id'],relative)
        if not path.is_file():raise ValueError('The project database is missing: '+str(path)+'. Restore it from a consistent backup.')
        if not Path(str(path)+'.transcripts.sqlite3').is_file():
            raise ValueError('The project transcript database is missing. Restore it from a consistent backup.')
        # Do not hold the registry mutex while waiting for a SQLite writer.
        try:
            store = Store(path,project_namespace=row['id'],repair_archive=self.catalog.conn.repair_archive,require_existing=True)
        except CorruptDatabaseError as error:
            raise CorruptDatabaseError(path,project=row['slug']) from error
        store.project_slug = row['slug']
        if not store.one('SELECT 1 FROM projects WHERE id=? AND slug=?',row['id'],row['slug']):
            store.conn.close()
            raise ValueError('The project database belongs to a different project. Restore a consistent backup.')
        if store.one("SELECT 1 FROM settings WHERE key='project-storage-removed'"):
            store.conn.close()
            raise ValueError('This project database was removed. Restore a consistent backup.')
        with self.lock:
            existing = self.opened.setdefault(row['id'],store)
            self.opened.move_to_end(row['id'])
            self.slugs[row['slug']] = row['id']
            self.used[row['id']] = time.monotonic()
            if existing is store:
                for opened in self._scopes:opened.add(row['id'])
            needs_trim = len(self.opened) > MAX_HOT_STORES
        if existing is not store:store.conn.close()
        else:
            where = _opener()
            with self.lock:
                self.openers[where] = self.openers.get(where, 0) + 1
            for hook in list(self.on_open):
                try:hook(store)
                except Exception:  # housekeeping: opening the project must not fail on it
                    import logging
                    logging.getLogger(__name__).exception('Project store open hook failed')
        if needs_trim and time.monotonic() - self._trimmed_at >= TRIM_EVERY_SECONDS:
            # (at most every TRIM_EVERY_SECONDS, like get(): a scan opening projects one after another trimmed every
            # other open store, and returned memory to the system, at each open)
            self._trimmed_at = time.monotonic()
            self.trim_idle()
        return existing

    def _publish(self,pid,values,relative):
        with self.catalog_write() as db:
            if not db.execute('SELECT 1 FROM settings WHERE key=?',(PENDING+str(pid),)).fetchone():
                existing = db.execute('SELECT slug FROM projects WHERE id=?',(pid,)).fetchone()
                if existing and existing[0]==values[0] and state(self.catalog)['projects'].get(str(pid))==relative:return
                raise ValueError('Project registration journal is missing. Restore the catalog backup.')
            db.execute('INSERT INTO projects(id,slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?,?)',
                       (pid,*values))
            journal = state(self.catalog)
            journal['projects'][str(pid)] = relative
            save(self.catalog,journal)
            db.execute('DELETE FROM settings WHERE key=?',(PENDING+str(pid),))

    @contextmanager
    def create(self,values):
        with self.publication.hold():
            with self._create(values) as result:yield result

    @contextmanager
    def _create(self,values):
        from .shard_ids import bounds
        # Reserve a durable, never-reused identity without publishing an empty
        # project. The initial project transaction never holds a catalog writer.
        with self.catalog_write() as db:
            if db.execute('SELECT 1 FROM projects WHERE slug=?',(values[0],)).fetchone():
                raise ValueError('A project with this name already exists.')
            for row in db.execute('SELECT value FROM settings WHERE key LIKE ?',(PENDING+'%',)):
                if json.loads(row[0])['values'][0]==values[0]:raise ValueError('This project is already being registered.')
            floor = db.execute("SELECT value FROM settings WHERE key='project-id-floor'").fetchone()
            maximum = db.execute('SELECT COALESCE(MAX(id),0) FROM projects').fetchone()[0]
            pid = max(maximum,int(floor[0]) if floor else 0)+1
            bounds(pid)
            relative = f'project-databases/{pid}.sqlite3'
            db.execute("INSERT OR REPLACE INTO settings VALUES('project-id-floor',?)",(str(pid),))
            db.execute('INSERT INTO settings VALUES(?,?)',(PENDING+str(pid),json.dumps({'values':values,'path':relative})))
        path = self.path(pid,relative)
        path.parent.mkdir(exist_ok=True)
        store = Store(path,project_namespace=pid,repair_archive=self.catalog.conn.repair_archive)
        store.project_slug = values[0]
        from .app.transcript_storage import TranscriptStore
        from .app.transcripts import Transcripts
        transcript = TranscriptStore(str(path)+'.transcripts.sqlite3',repair_archive=self.catalog.conn.repair_archive)
        Transcripts(transcript,catalog=self.catalog,sessions=store)
        with transcript.tx() as db:db.execute("INSERT INTO settings VALUES('transcript-project-id',?)",(str(pid),))
        transcript.conn.close()
        committed = False
        try:
            with store.tx() as db:
                db.execute('INSERT INTO projects(id,slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?,?)',(pid,*values))
                yield db,pid
                db.execute("INSERT INTO settings VALUES('project-registration-ready','1')")
            committed = True
            self._publish(pid,values,relative)
            with self.lock:existing = self.opened.setdefault(pid,store)
            if existing is not store:store.conn.close()
        finally:
            if committed:
                with self.lock:published = self.opened.get(pid) is store
                if not published:store.conn.close()
            else:
                store.conn.close()
                with self.catalog_write() as db:db.execute('DELETE FROM settings WHERE key=?',(PENDING+str(pid),))
                # IDs never recycle, so no new project can reuse these sidecars.
                for base in (path,Path(str(path)+'.transcripts.sqlite3')):
                    for suffix in ('','-wal','-shm'):Path(str(base)+suffix).unlink(missing_ok=True)

    def recover(self):
        with self.publication.hold():self._recover()

    def _recover(self):
        # A process can die after committing a new file and before publication.
        # A ready receipt in that same transaction distinguishes it from an
        # interrupted import, whose initial operational rows rolled back.
        import sqlite3
        for row in self.catalog.all('SELECT key,value FROM settings WHERE key LIKE ?',(PENDING+'%')):
            pid = int(row['key'][len(PENDING):]);item = json.loads(row['value'])
            path = self.path(pid,item['path'])
            ready = False
            if path.is_file():
                with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
                    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='settings'").fetchone():
                        ready = bool(db.execute("SELECT 1 FROM settings WHERE key='project-registration-ready'").fetchone())
            if ready:
                with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
                    marker = db.execute("SELECT value FROM settings WHERE key='project-id-namespace'").fetchone()
                    project = db.execute('SELECT slug FROM projects WHERE id=?',(pid,)).fetchone()
                    if not marker or marker[0]!=str(pid) or not project or project[0]!=item['values'][0]:
                        raise ValueError('The pending project database identity is incorrect. Restore a consistent backup.')
                if not Path(str(path)+'.transcripts.sqlite3').is_file():raise ValueError('The new project transcript database is missing; restore it before recovery.')
                with closing(sqlite3.connect(Path(str(path)+'.transcripts.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)) as db:
                    marker = db.execute("SELECT value FROM settings WHERE key='transcript-project-id'").fetchone()
                    if not marker or marker[0]!=str(pid):raise ValueError('The pending transcript database identity is incorrect. Restore a consistent backup.')
                self._publish(pid,item['values'],item['path'])
            else:
                with self.catalog_write() as db:db.execute('DELETE FROM settings WHERE key=?',(row['key'],))
                for base in (path,Path(str(path)+'.transcripts.sqlite3')):
                    for suffix in ('','-wal','-shm'):Path(str(base)+suffix).unlink(missing_ok=True)

        for row in self.catalog.all("SELECT key,value FROM settings WHERE key LIKE 'project-removal:%'"):
            item = json.loads(row['value'])
            path = self.path(item['id'],item['path'])
            if path.is_file():
                store = Store(path,project_namespace=item['id'],repair_archive=self.catalog.conn.repair_archive,require_existing=True)
                try:self._mark_removed(store)
                finally:store.conn.close()
            self._unpublish(item['id'],item['path'])

    def _mark_removed(self,store):
        from .project_migration import _fence
        with store.tx():
            _fence(store)
            store.conn.execute("INSERT OR REPLACE INTO settings VALUES('project-storage-removed','1')")

    def _unpublish(self,pid,relative):
        with self.catalog_write() as db:
            journal = state(self.catalog)
            journal['projects'].pop(str(pid),None)
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('project-database-removed:'+str(pid),relative))
            db.execute('DELETE FROM projects WHERE id=?',(pid,))
            save(self.catalog,journal)
            db.execute('DELETE FROM settings WHERE key=?',('project-removal:'+str(pid),))
        with self.lock:
            self.removed.add(pid)
            removed_store = self.opened.pop(pid, None)
            self.slugs = {k: v for k, v in self.slugs.items() if v != pid}
        self.close_peek_readers(pid)
        if removed_store is not None:
            removed_store.trim_idle()

    def remove(self,project):
        store = self.get(project['id'])
        count = store.one('SELECT COUNT(*) n FROM functions')['n']
        relative = state(self.catalog)['projects'][str(project['id'])]
        with self.catalog_write() as db:
            db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',
                       ('project-removal:'+str(project['id']),json.dumps({'id':project['id'],'path':relative})))
        # Fence stale callbacks before unpublishing. Keep the removed files as a
        # recoverable tombstone; never unlink a WAL under another process.
        self._mark_removed(store)
        self._unpublish(project['id'],relative)
        return count


def _opener():
    """The app's own frames that asked for a project store, innermost last, without this module's and Network's
    lookup frames."""
    import traceback
    frames = [f for f in traceback.extract_stack(limit=24)[:-3]
              if 'decompnet' in f.filename and not f.filename.endswith(('project_files.py', 'network.py'))]
    return ' > '.join(f"{f.filename.rsplit('decompnet/', 1)[-1]}:{f.lineno}" for f in frames[-4:]) or 'network.py'

