"""Strict catalog-to-project file registry and recoverable project publication."""
import json
import threading
import time
from collections import OrderedDict
from contextlib import closing, contextmanager
from pathlib import Path

from .project_migration import save, state
from .store import CorruptDatabaseError, Store

PENDING = 'project-registration:'
MAX_HOT_STORES = 8  # most-recently-used project stores that retain warm reader pools & ReadCaches
# How often a cached lookup trims the cold stores. Trimming only when a new store opened meant that once a
# cross-project scan had opened every project, nothing was trimmed again: a home with 302 projects kept ~600 idle
# readers and their caches for good.
TRIM_EVERY_SECONDS = 30.0
MAX_PEEKED = 4096  # rows peek() remembers: a few per project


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
        self._peeked = OrderedDict()  # (project, sql, args) -> (file stamps, row)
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
        return len(victims)

    def peek(self, pid: int, sql: str, *args) -> dict | None:
        """One row from a project's database without opening its Store: an open project answers from its own,
        any other through a short-lived read-only connection, remembered until its files change.

        The sidebar's summaries and the rooms check at startup read one row of every project: with a Store each,
        a home with 302 projects kept all 302 open, with their readers and caches, from the first minute on."""
        with self.lock:
            store = None if pid in self.removed else self.opened.get(pid)
        if store is not None:
            row = store.cached_one(sql, *args)
            return None if row is None else dict(row)
        journal = state(self.catalog)
        relative = journal['projects'].get(str(pid)) if journal and journal['phase'] == 'ready' else None
        if relative is None:
            row = self.get(pid).cached_one(sql, *args)  # not published yet: get() says what is wrong
            return None if row is None else dict(row)
        path = self.path(pid, relative)
        stamp = []
        for name in (path, Path(str(path) + '-wal')):
            try:
                info = name.stat()
                stamp.append((info.st_mtime_ns, info.st_size))
            except FileNotFoundError:
                stamp.append(None)
        if stamp[0] is None:
            raise ValueError('The project database is missing: ' + str(path) + '. Restore it from a consistent backup.')
        key = (pid, sql, args)
        with self.lock:
            cached = self._peeked.get(key)
            if cached is not None and cached[0] == stamp:
                self._peeked.move_to_end(key)
                return cached[1]
        from .header_storage import Codec
        from .store import _ThreadReader
        reader = _ThreadReader(path, Codec(), self.catalog.conn.repair_archive)
        try:
            row = reader.conn.execute(sql, args).fetchone()
        finally:
            reader.conn.close()
        value = None if row is None else dict(row)
        with self.lock:
            self._peeked[key] = (stamp, value)
            while len(self._peeked) > MAX_PEEKED:
                self._peeked.popitem(last=False)
        return value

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
            if cached is not None:return cached
        if type(project) is int:
            with self.lock:
                cached = None if project in self.removed else self.opened.get(project)
                if cached is not None:
                    self.opened.move_to_end(project)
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
        if needs_trim:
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

