"""Compressed immutable text payloads with stable attempt IDs and lazy SQL detail views.

Physical tables retain metadata, foreign keys and INSERT/lastrowid semantics. Store connections
route reads through detail views; maintenance uses explicit main.table names to inspect raw storage.
Old rows remain readable until an explicit, bounded backfill packs them.
"""
import functools
import hashlib
import json
import re
import sqlite3
import sys
import threading
import zlib
from collections import OrderedDict

_cache=OrderedDict()
_cache_bytes=0
_verified=OrderedDict()
_cache_lock=threading.Lock()
# Decompressed text kept for repeat reads, bounded by its size: a few 80-MiB progress manifests must
# not turn the cache into GiBs, and the old 32-text cache missed on nearly every read of a busy game.
CACHE_BYTES=64*1024*1024
CACHED_TEXT_BYTES=4*1024*1024
# Payloads whose SHA-256 this process has already checked, by (hash, compressed length, CRC-32). Hashing
# the whole text on every read held the GIL inside SQLite's steps; zlib's own Adler-32 still catches a
# damaged stream on each read, and a different (even valid) payload under a hash has another CRC-32, so
# it is checked again and still fails closed.
VERIFIED_PAYLOADS=16384


def unpack(digest, payload):
    global _cache_bytes
    if payload is None:raise ValueError('Missing database payload; restore a database backup.')
    key=(digest,len(payload),zlib.crc32(payload))
    verified=False
    # A SQL function never waits for another thread (#6919): it runs while SQLite holds its connection, so the
    # cache is skipped, not waited for, when another thread is using it.
    if _cache_lock.acquire(blocking=False):
        try:
            if key in _cache:
                _cache.move_to_end(key)
                return _cache[key][0]
            verified=key in _verified
        finally:_cache_lock.release()
    raw=zlib.decompress(payload)
    if not verified and hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('Database payload checksum failed.')
    text=raw.decode('utf-8')
    entry=(text,len(raw))
    if _cache_lock.acquire(blocking=False):
        try:
            _verified[key]=None
            _verified.move_to_end(key)
            while len(_verified)>VERIFIED_PAYLOADS:_verified.popitem(last=False)
            if len(raw)<=CACHED_TEXT_BYTES and key not in _cache:
                _cache[key]=entry
                _cache_bytes+=len(raw)
                while _cache_bytes>CACHE_BYTES:_cache_bytes-=_cache.popitem(last=False)[1][1]
        finally:_cache_lock.release()
    return text


_recent=OrderedDict()
_recent_lock=threading.Lock()
# A packing trigger asks for the same text's hash up to three times (the duplicate check, the insert and
# the reference), each time with a new Python copy of the value: remember the last few by value.
RECENT_DIGESTS=8
RECENT_DIGEST_BYTES=4*1024*1024


def digest(text):
    if text is None:return None
    # Never waits for another thread, as unpack (#6919).
    if _recent_lock.acquire(blocking=False):
        try:known=_recent.get(text)
        finally:_recent_lock.release()
        if known is not None:return known
    value=hashlib.sha256(text.encode('utf-8')).hexdigest()
    if len(text)<=RECENT_DIGEST_BYTES and _recent_lock.acquire(blocking=False):
        try:
            _recent[text]=value
            while len(_recent)>RECENT_DIGESTS:_recent.popitem(last=False)
        finally:_recent_lock.release()
    return value


# Fast compression for very large text (whole progress manifests): level 1 is several times faster
# than the default and still small; zlib.decompress reads every level.
FAST_PACK_BYTES=1024*1024


def pack(text):
    raw=text.encode('utf-8')
    return zlib.compress(raw,1 if len(raw)>FAST_PACK_BYTES else -1)


def metadata(text):
    # Listing/grouping fields remain queryable; exact complete evidence stays in the immutable blob.
    try:value=json.loads(text)
    except (ValueError,TypeError):return text
    def small(item):
        if isinstance(item,dict):
            return {k:small(v) for k,v in item.items() if k not in
                    {'source','header','asm','assembly','target_asm','candidate_asm','diff','rows','log','diagnostics','target_hex','target_relocs'}}
        if isinstance(item,list):return [small(v) for v in item]
        return item
    return json.dumps(small(value),separators=(',',':'))


# The Python error behind SQLite's "user-defined function raised exception", per thread: SQLite keeps only that
# sentence, so error reports said a read failed and never why (a missing payload, a failed checksum...).
_sql_failure=threading.local()


def reported(function):
    """`function` as a SQL function whose error is chained to the OperationalError SQLite raises for it."""
    @functools.wraps(function)
    def call(*args):
        try:
            return function(*args)
        except Exception as error:
            _sql_failure.error=error
            raise
    return call


def _with_cause(error):
    """Chain the SQL function's own error, if one failed in this thread, to SQLite's error about it."""
    cause=getattr(_sql_failure,'error',None)
    _sql_failure.error=None
    if cause is not None and error.__cause__ is None and 'user-defined function' in str(error):
        error.__cause__=cause


def register(conn):
    from .repair_archive import register as register_archive
    register_archive(conn)
    conn.create_function('unhex',1,reported(lambda value:bytes.fromhex(value) if value is not None else None),deterministic=True)
    conn.create_function('payload_digest',1,reported(digest),deterministic=True)
    conn.create_function('payload_pack',1,reported(pack),deterministic=True)
    conn.create_function('payload_read',2,reported(unpack),deterministic=True)
    conn.create_function('repair_metadata',1,reported(metadata),deterministic=True)
    if isinstance(conn,Connection):
        from .large_text_storage import FIELDS
        installed={r[0] for r in sqlite3.Connection.execute(conn,
            "SELECT name FROM sqlite_master WHERE type='view' AND (name IN ('attempt_details','repair_details') OR name LIKE 'packed_%')")}
        views={'attempts':'attempt_details','repair_examples':'repair_details',**{t:'packed_'+t for t in FIELDS}}
        conn.detail_tables=frozenset(t for t,view in views.items() if view in installed)


# Quoted values/comments must never be rewritten (including JSON paths and recorded SQL text).
QUOTED=re.compile(r"('(?:''|[^'])*'|\"(?:\"\"|[^\"])*\"|--[^\n]*|/\*[\s\S]*?\*/)")
from .large_text_storage import FIELDS

TABLE=re.compile(r'\b(FROM|JOIN)\s+('+ '|'.join(('attempts','repair_examples',*FIELDS))+r')\b',re.I)
ALIAS=re.compile(r'\s+(?:AS\s+)?([a-zA-Z_]\w*)',re.I)
DDL=re.compile(r'\s*(?:(?:--[^\n]*(?:\n|$)|/\*[\s\S]*?\*/)\s*)*(CREATE|DROP|ALTER|PRAGMA)\b',re.I)
ROUTES=4096
_routes=OrderedDict()
_routes_lock=threading.Lock()
KEYWORDS={'where','on','using','join','left','right','inner','outer','cross','full','order','group','limit',
          'having','union','except','intersect','set','returning','indexed','not','window'}


def serialized(method):
    @functools.wraps(method)
    def call(self, *args, **kwargs):
        connection = self.connection if isinstance(self, sqlite3.Cursor) else self
        # sqlite3_column_text retains the GIL while waiting for SQLite's mutex.
        # Another thread's SQL callback needs that GIL: serialize before entering
        # SQLite, using a Python lock whose wait releases it.
        with connection.call_lock:
            connection.call_depth += 1
            if connection.call_depth == 1:
                _sql_failure.error = None  # (nothing left from a statement before this one)
            try:
                if connection.parked and connection.call_depth == 1:
                    connection.close_parked()
                return method(self, *args, **kwargs)
            except sqlite3.Error as error:
                _with_cause(error)
                from .sqlite_diagnostics import report
                report(error, getattr(connection, 'diagnostic_path', ':memory:'), method.__name__)
                raise
            finally:
                connection.call_depth -= 1
                if connection.parked and not connection.call_depth:
                    connection.close_parked()
    return call


def raw(conn, sql, parameters=()):
    """Run SQL past the connection's routing (PRAGMAs, schema reads), still inside its call_lock."""
    lock = getattr(conn, 'call_lock', None)
    if lock is None:
        return sqlite3.Connection.execute(conn, sql, parameters)
    with lock:
        return sqlite3.Connection.execute(conn, sql, parameters)


class Cursor(sqlite3.Cursor):
    """A cursor of a shared connection, every SQLite call made inside the connection's call_lock.

    #6919: the whole app froze when a cursor was dropped outside that lock. Dropping one resets its statement
    (sqlite3_reset), which waits for the connection's SQLite mutex: on whatever thread dropped the last reference or
    ran the garbage collector, holding whatever that thread held (the payload caches' locks when the collector ran
    inside them). Meanwhile another thread's statement on the connection was in a SQL function (payload_digest in the
    trigger that packs an automatic commit's snapshot) waiting for one of those, while SQLite held the mutex for it.
    A dropped cursor is therefore closed here, inside the call_lock; when another thread holds it the cursor is kept
    (`parked`) and closed by that thread before it lets the connection go, so a finalizer never waits."""

    def __del__(self):
        if sys.is_finalizing():
            return
        try:
            connection = self.connection
            lock = connection.call_lock
        except Exception:
            return
        if lock.acquire(blocking=False):
            try:
                sqlite3.Cursor.close(self)
            except Exception:
                pass
            finally:
                lock.release()
            return
        connection.parked.append(self)  # (kept alive: closed by the lock's holder, or the next caller)
        if lock.acquire(blocking=False):  # the holder may have let go before it was parked
            try:
                connection.close_parked()
            finally:
                lock.release()

    execute = serialized(sqlite3.Cursor.execute)
    executemany = serialized(sqlite3.Cursor.executemany)
    executescript = serialized(sqlite3.Cursor.executescript)
    fetchone = serialized(sqlite3.Cursor.fetchone)
    fetchmany = serialized(sqlite3.Cursor.fetchmany)
    fetchall = serialized(sqlite3.Cursor.fetchall)
    __next__ = serialized(sqlite3.Cursor.__next__)
    close = serialized(sqlite3.Cursor.close)


class Connection(sqlite3.Connection):
    def __init__(self, *args, **kwargs):
        self.call_lock = threading.RLock()
        self.call_depth = 0  # calls inside call_lock on its owning thread
        self.parked = []  # dropped cursors that wait for call_lock to be closed (Cursor.__del__)
        self.diagnostic_path = args[0] if args else kwargs.get('database', ':memory:')
        try:
            super().__init__(*args, **kwargs)
        except sqlite3.Error as error:
            from .sqlite_diagnostics import report
            report(error, self.diagnostic_path, 'connect')
            raise

    def close_parked(self):
        """Close the dropped cursors that waited for call_lock; the caller holds it."""
        while self.parked:
            cursor = self.parked.pop()
            try:
                sqlite3.Cursor.close(cursor)
            except Exception:
                pass
            del cursor

    @serialized
    def cursor(self, factory=Cursor):
        return super().cursor(factory)

    # The rest of sqlite3.Connection's calls into SQLite, serialized like the others: each waits for the
    # connection's mutex while holding the GIL, which a SQL function on another thread may be waiting for.
    create_function = serialized(sqlite3.Connection.create_function)
    create_aggregate = serialized(sqlite3.Connection.create_aggregate)
    create_collation = serialized(sqlite3.Connection.create_collation)
    set_progress_handler = serialized(sqlite3.Connection.set_progress_handler)
    set_authorizer = serialized(sqlite3.Connection.set_authorizer)
    set_trace_callback = serialized(sqlite3.Connection.set_trace_callback)
    backup = serialized(sqlite3.Connection.backup)

    @serialized
    def executemany(self, sql, parameters, /):
        return self.cursor().executemany(sql, parameters)

    close = serialized(sqlite3.Connection.close)
    commit = serialized(sqlite3.Connection.commit)
    rollback = serialized(sqlite3.Connection.rollback)
    __enter__ = serialized(sqlite3.Connection.__enter__)
    __exit__ = serialized(sqlite3.Connection.__exit__)

    # Reading these two waits for the connection's mutex as well since SQLite 3.55, with the GIL held: a cloud worker
    # froze whole (its watchdog thread too) when one search read total_changes while another's INSERT was in
    # payload_pack. Only the lock, not `serialized`: that forgets the failed statement's cause, which code reading
    # in_transaction to roll back still needs.
    @property
    def total_changes(self):
        with self.call_lock:
            return super().total_changes

    @property
    def in_transaction(self):
        with self.call_lock:
            return super().in_transaction

    detail_tables=frozenset()
    _absent_views=(None,frozenset())
    stable_ids=False
    project_namespace=None

    @serialized
    def executescript(self,sql_script,/):
        if self.project_namespace is not None:
            from .shard_ids import script
            return script(self,sql_script)
        if self.stable_ids:
            from .shard_ids import ddl
            sql_script = ddl(sql_script)
        return self.cursor().executescript(sql_script)

    def _view_installed(self,table):
        """Whether another connection has installed `table`'s packed view since this one's list was made. The
        answer "not yet" is kept until the schema changes: scanning sqlite_master (hundreds of triggers) on
        every statement was a large part of each read."""
        version=sqlite3.Connection.execute(self,'PRAGMA schema_version').fetchone()[0]
        if self._absent_views[0]!=version:self._absent_views=(version,set())
        if table in self._absent_views[1]:return False
        if sqlite3.Connection.execute(self,"SELECT 1 FROM sqlite_master WHERE type='view' AND name=?",('packed_'+table,)).fetchone():
            return True
        self._absent_views[1].add(table)
        return False

    def _route(self,sql):
        """Reads of a packed table go through its detail view. The rewrite depends only on the statement and
        the installed views, so it is done once per distinct statement (a regex pass per execute held the GIL
        on every read)."""
        tables=self.detail_tables
        if type(tables) is not frozenset:tables=self.detail_tables=frozenset(tables)
        key=(sql,tables)
        # Looked up without the lock, which is only taken when free (project_files._remembered does the same): every
        # statement of the app passes here, inside its connection's call lock, and under load a thread that held this
        # lock waited long for the interpreter to run it again. The project-lock diagnostics then found the holder of a
        # game's lock waiting on this line for up to 186 s, while that game's tool calls queued behind it.
        routed=_routes.get(key)
        if routed is not None:
            if _routes_lock.acquire(blocking=False):
                try:
                    if key in _routes:_routes.move_to_end(key)
                finally:
                    _routes_lock.release()
            return routed
        probed=False
        if not DDL.match(sql):
            def part(text):
                def table(match):
                    nonlocal probed
                    table=match.group(2).lower()
                    if table not in self.detail_tables and table in FIELDS:
                        # Not cached: a view installed later by another connection must still be found.
                        probed=True
                        if self._view_installed(table):self.detail_tables=self.detail_tables|{table}
                    if table not in self.detail_tables:return match.group()
                    if re.search(r'\bDELETE\s*$',text[:match.start()],re.I):return match.group()
                    view={'attempts':'attempt_details','repair_examples':'repair_details'}.get(table,'packed_'+table)
                    alias=ALIAS.match(text,match.end())
                    suffix='' if alias and alias[1].lower() not in KEYWORDS else ' AS '+match.group(2)
                    return match.group(1)+' '+view+suffix
                return TABLE.sub(table,text)
            bits=QUOTED.split(sql)
            routed=''.join(part(bit) if i%2==0 else bit for i,bit in enumerate(bits))
        else:routed=sql
        if not probed and _routes_lock.acquire(blocking=False):  # (busy: kept by the next statement like it)
            try:
                _routes[key]=routed
                while len(_routes)>ROUTES:_routes.popitem(last=False)
            finally:
                _routes_lock.release()
        return routed

    @serialized
    def execute(self,sql,parameters=(),/):
        creating = False
        if self.stable_ids:
            from .shard_ids import ddl, table_ddl
            creating = table_ddl(sql)
            if creating:
                sql = ddl(sql)
                if self.project_namespace is not None:
                    before = sqlite3.Connection.execute(self,'PRAGMA schema_version').fetchone()[0]
        sql=self._route(sql)
        result = self.cursor().execute(sql,parameters)
        if creating and self.project_namespace is not None:
            after = sqlite3.Connection.execute(self,'PRAGMA schema_version').fetchone()[0]
            if after != before:
                from .shard_ids import seed
                seed(self)
        return result


def replace_view(conn,name,ddl):
    """Create view `name` as `ddl`, leaving one that already says that alone. Every Store that opens a database runs
    its setup, and the connections already serving it (another Store of the same file, a tool worker) read through
    these views: dropping and creating the same view again, each in its own autocommit, left a moment with no view
    at all (an error report: the live feed's read failed with "no such table: attempt_details"). A changed view is
    swapped in one transaction, so no reader sees it missing."""
    old=conn.execute("SELECT sql FROM sqlite_master WHERE type='view' AND name=?",(name,)).fetchone()
    if old is not None and old[0]==ddl:return
    conn.execute('SAVEPOINT replace_view')
    try:
        conn.execute(f'DROP VIEW IF EXISTS {name}')
        conn.execute(ddl)
    except BaseException:
        conn.execute('ROLLBACK TO replace_view')
        conn.execute('RELEASE replace_view')
        raise
    conn.execute('RELEASE replace_view')


def install(conn,table='attempts'):
    conn.execute('CREATE TABLE IF NOT EXISTS text_payloads(hash TEXT PRIMARY KEY,payload BLOB NOT NULL,raw_bytes INTEGER NOT NULL)')
    from .payload_sizes import install as install_sizes
    install_sizes(conn)
    field,ref,view=('source','source_hash','attempt_details') if table=='attempts' else ('evidence','evidence_hash','repair_details')
    columns=[r[1] for r in conn.execute('PRAGMA table_info('+table+')')]
    if ref not in columns:
        conn.execute(f'ALTER TABLE {table} ADD COLUMN {ref} TEXT')
        columns.append(ref)
    from .payload_links import install as install_links
    install_links(conn,table,ref)
    if table=='repair_examples':
        from .repair_archive import install as install_archive
        install_archive(conn,columns)
        if isinstance(conn,Connection):conn.detail_tables=frozenset(conn.detail_tables)|{table}
        return
    if table=='attempts':
        if 'source_digest' not in columns:
            conn.execute('ALTER TABLE attempts ADD COLUMN source_digest TEXT')
            columns.append('source_digest')
        for event in ('INSERT','UPDATE OF source_hash'):
            name='attempt_digest_insert' if event=='INSERT' else 'attempt_digest_update'
            conn.execute(f'CREATE TRIGGER IF NOT EXISTS {name} AFTER {event} ON attempts '
                         'WHEN NEW.source_hash IS NOT NULL BEGIN UPDATE attempts SET '
                         'source_digest=NEW.source_hash WHERE id=NEW.id; END')
    expression=f'CASE WHEN {ref} IS NULL THEN {field} ELSE payload_read({ref},(SELECT payload FROM text_payloads WHERE hash={ref})) END AS {field}'
    replace_view(conn,view,f'CREATE VIEW {view} AS SELECT '+','.join(expression if col==field else col for col in columns)+f' FROM {table}')
    put=f'INSERT OR IGNORE INTO text_payloads SELECT payload_digest(NEW.{field}),payload_pack(NEW.{field}),length(CAST(NEW.{field} AS BLOB)) WHERE NOT EXISTS(SELECT 1 FROM text_payloads WHERE hash=payload_digest(NEW.{field}));'
    stored='NULL' if table=='attempts' else f'repair_metadata(NEW.{field})'
    for event in ('INSERT','UPDATE'):
        condition=f'NEW.{field} IS NOT NULL AND '+(f'NEW.{ref} IS NULL' if event=='INSERT' else f'NEW.{ref} IS OLD.{ref}')
        conn.execute(f'CREATE TRIGGER IF NOT EXISTS pack_{table}_{event.lower()} AFTER {event}'+(f' OF {field}' if event=='UPDATE' else '')+f' ON {table} WHEN {condition} BEGIN '+put+
                     f'UPDATE {table} SET {ref}=payload_digest(NEW.{field}),{field}={stored} WHERE id=NEW.id; END')
    if table=='attempts':
        conn.execute('CREATE TRIGGER IF NOT EXISTS clear_attempt_source AFTER UPDATE OF source ON attempts '
                     'WHEN NEW.source IS NULL AND OLD.source IS NULL AND NEW.source_hash IS OLD.source_hash AND NEW.source_hash IS NOT NULL '
                     'BEGIN UPDATE attempts SET source_hash=NULL WHERE id=NEW.id; END')
    if isinstance(conn,Connection):conn.detail_tables=frozenset(conn.detail_tables)|{table}
