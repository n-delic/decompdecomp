"""Shared writer cursors must not deadlock Python SQL callbacks."""
import os
import subprocess
import sys


def test_cursor_fetch_waits_outside_sqlite_mutex():
    code = '''
import sqlite3, threading, time
from decompnet.payload_storage import Connection
conn = sqlite3.connect(':memory:', check_same_thread=False, factory=Connection)
conn.execute('CREATE TABLE data(value TEXT)')
conn.executemany('INSERT INTO data VALUES(?)', [('first',), ('second',), ('third',)])
reader = conn.execute('SELECT value FROM data')
entered = threading.Event()
release = threading.Event()
def callback():
    entered.set()
    assert release.wait(3)
    return 'callback'
conn.create_function('callback', 0, callback)
results = []
a = threading.Thread(target=lambda: results.append(conn.execute('SELECT callback()').fetchone()))
a.start()
assert entered.wait(3)
b = threading.Thread(target=lambda: results.extend(reader.fetchall()))
b.start()
time.sleep(.1)
release.set()
a.join(3); b.join(3)
assert not a.is_alive() and not b.is_alive()
assert sorted(results) == [('callback',), ('first',), ('second',), ('third',)]
assert list(conn.execute('SELECT value FROM data')) == [('first',), ('second',), ('third',)]
conn.close()
'''
    subprocess.run([sys.executable, '-c', code], env=os.environ.copy(), check=True, timeout=10)


def _run(code, timeout=60):
    """In a child process: a deadlock fails the test with every thread's stack instead of hanging the suite."""
    prelude = 'import faulthandler, sys\nfaulthandler.dump_traceback_later(20, exit=True)\n'
    result = subprocess.run([sys.executable, '-c', prelude + code], env=os.environ.copy(), capture_output=True,
                            text=True, timeout=timeout)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def test_dropping_a_cursor_never_waits_for_sqlite_outside_the_connection_lock():
    """#6919: a dropped cursor reset its statement on whatever thread dropped it (or ran the garbage collector),
    holding whatever that thread held, while another thread's SQL function, with SQLite's mutex held for it, waited
    for one of those locks. The whole app froze."""
    _run('''
import gc, sqlite3, threading, time
from decompnet.payload_storage import Connection
conn = sqlite3.connect(':memory:', check_same_thread=False, factory=Connection, isolation_level=None)
conn.execute('CREATE TABLE t(v TEXT)')
conn.executemany('INSERT INTO t VALUES(?)', [('a',), ('b',)])
held = threading.Lock()  # stands for any lock a SQL function takes (the payload caches', a header pin's)
entered, locked = threading.Event(), threading.Event()
def gate():
    entered.set()
    assert locked.wait(5)
    return 1
def needs_lock():
    with held:
        return 1
conn.create_function('gate', 0, gate)
conn.create_function('needs_lock', 0, needs_lock)
for collector in (False, True):
    entered.clear(); locked.clear()
    pending = conn.execute('SELECT v FROM t')
    pending.fetchone()  # its statement is mid-way
    if collector:
        pending.cycle = [pending]  # garbage only the collector frees
    stepper = threading.Thread(target=lambda: conn.execute('SELECT gate(), needs_lock()').fetchone())
    stepper.start()
    assert entered.wait(5)
    with held:
        locked.set()
        time.sleep(.1)  # the stepper is now waiting for `held`, inside SQLite
        del pending
        if collector:
            gc.collect()
    stepper.join(10)
    assert not stepper.is_alive()
    assert not conn.parked  # closed by the stepper's thread before it let the connection go
assert conn.execute('SELECT count(*) FROM t').fetchone() == (2,)
print('ok')
''')


def test_payload_functions_never_wait_for_their_caches():
    """The packing triggers' functions run while SQLite holds the connection: they skip a busy cache."""
    _run('''
import sqlite3, threading
from decompnet import payload_storage
conn = sqlite3.connect(':memory:', check_same_thread=False, factory=payload_storage.Connection, isolation_level=None)
payload_storage.register(conn)
text = 'x' * 5000
packed = payload_storage.pack(text)
digest = payload_storage.digest(text)
results = []
with payload_storage._recent_lock, payload_storage._cache_lock:
    thread = threading.Thread(target=lambda: results.append(conn.execute(
        'SELECT payload_digest(?), payload_read(?,?)', (text, digest, packed)).fetchone()))
    thread.start()
    thread.join(10)
    assert not thread.is_alive()
assert results == [(digest, text)]
print('ok')
''')


def test_recording_threads_and_dropped_cursors_do_not_freeze_the_store(tmp_path):
    """A bounded stress of #6919's shape: threads writing automatic-commit rows (whose large snapshots go through the
    packing triggers' SQL functions) and reading them back through the packed views, while other threads drop
    unfinished cursors of the same writer connection inside the payload caches' locks and run the collector."""
    out = _run(f'''
import gc, json, threading, time, uuid
from pathlib import Path
from decompnet import payload_storage
from decompnet.store import Store
store = Store(Path({str(tmp_path / "stress.db")!r}))
with store.tx() as db:
    pid = db.execute("INSERT INTO projects(slug,name,root,config) VALUES('game','Game','',?)",
                     (json.dumps({{'kind': 'rom', 'auto_commit_matches': True}}),)).lastrowid
    fids = [db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit) "
                       "VALUES(?,?,?,4,1,'matched','')", (pid, f'f{{i}}', 4096 + 4 * i)).lastrowid for i in range(64)]
stop = time.monotonic() + 3
written = []
def record(k):
    n = 0
    while time.monotonic() < stop:
        n += 1
        snapshot = json.dumps({{'source': 'int f(void) {{ return 0; }}' * 40 + uuid.uuid4().hex, 'n': n}})
        with store.tx() as db:
            db.execute('SELECT config FROM projects WHERE id=?', (pid,)).fetchone()
            db.execute('INSERT OR IGNORE INTO auto_match_commits(id,project_id,function_id,attempt_id,agent_id,'
                       'created_at,notes_after,snapshot) SELECT ?,?,?,?,NULL,?,0,? WHERE EXISTS '
                       "(SELECT 1 FROM functions WHERE id=? AND status='matched')",
                       (uuid.uuid4().hex, pid, fids[n % 64], k * 10**6 + n, time.time(), snapshot, fids[n % 64]))
        written.append(n)
def read():
    while time.monotonic() < stop:
        for row in store.all('SELECT snapshot FROM auto_match_commits ORDER BY created_at DESC LIMIT 3'):
            json.loads(row['snapshot'])
def drop():
    while time.monotonic() < stop:
        cursor = store.conn.execute('SELECT id FROM functions')
        cursor.fetchone()  # left mid-way, then dropped while holding a lock the SQL functions take
        with payload_storage._recent_lock if len(written) % 2 else payload_storage._cache_lock:
            del cursor
            gc.collect(0)
threads = ([threading.Thread(target=record, args=(k,)) for k in range(4)] +
           [threading.Thread(target=read) for _ in range(3)] + [threading.Thread(target=drop) for _ in range(2)])
for t in threads: t.start()
for t in threads: t.join(30)
assert not any(t.is_alive() for t in threads)
assert written
print(len(written))
''')
    assert int(out.split()[-1]) > 0
