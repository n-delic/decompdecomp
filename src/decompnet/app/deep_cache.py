"""The deep searches' throwaway cache of candidates already compiled, kept by Rust in its own file beside each project database.

`deep-v1` and `deep-profile-v1` trials only save compiles (a lost one is compiled again, and a match is always judged
again), yet they were most of a project database's size. They are now `<project>.sqlite3.deep-cache.sqlite3`, which the
user may delete at any time, even while the app runs: the Rust store (gateway/src/deep_cache.rs) sees the file go and
starts a new one. The Rust deep search writes the same file directly (deep_trials.rs).

This is only the client: one `decomp-mcp-gateway deep-cache --db PATH` child per file and process, one JSON request per
line. Without a gateway (or with a child that died) the cache is empty and writes are dropped, which costs compiles and
never changes a verdict. Writes are buffered (`record`) and sent in groups; `pending` answers for them until then.

A child is closed once it has been idle for IDLE_SECONDS (its buffered writes sent first), and the next request starts
it again: a sweep that touched every project's cache once left the app with 60 idle children for the rest of its life.
"""
import atexit
import json
import logging
import subprocess
import threading
import time
import weakref
from pathlib import Path

from ..hostenv import NO_WINDOW
from . import deep_memory

log = logging.getLogger("decompdecomp")

SUFFIX = '.deep-cache.sqlite3'
KINDS = ('deep-v1:', 'deep-profile-v1:')
FLUSH_ROWS = 512
FLUSH_SECONDS = 2.0
RETRY_SECONDS = 60.0
IDLE_SECONDS = 120.0
SWEEP_SECONDS = 30.0

_lock = threading.Lock()
_caches = {}
_sweeper = None


def path_for(store):
    """The cache file of a project database; an in-memory database (tests) has an in-memory cache of its own."""
    path = str(store.path)
    return ':memory:' if path == ':memory:' else path + SUFFIX


def cached(signature):
    """Whether a reuse_trials signature belongs in this cache rather than the project database."""
    return isinstance(signature, str) and signature.startswith(KINDS)


def available():
    """Whether there is a gateway program to keep the cache (tests that need it skip otherwise)."""
    from . import mcp_gateway
    return (mcp_gateway.program() or mcp_gateway.built()) is not None


def file_bytes(store):
    """The cache file's size on disk (its WAL included), without starting its child: what Settings shows."""
    path = path_for(store)
    if path == ':memory:':
        return 0
    return sum(Path(path + suffix).stat().st_size for suffix in ('', '-wal') if Path(path + suffix).is_file())


def for_store(store):
    path = path_for(store)
    slot = ('memory', id(store)) if path == ':memory:' else path
    with _lock:
        cache = _caches.get(slot)
        if cache is None or cache.owner is not None and cache.owner() is not store:
            cache = _caches[slot] = Cache(path, owner=store if path == ':memory:' else None)
        return cache


class Cache:
    def __init__(self, path, owner=None):
        self.path = path
        # an in-memory cache belongs to one store: a later store reusing its id() must not see its trials
        self.owner = weakref.ref(owner) if owner is not None else None
        self.lock = threading.RLock()
        self.process = None
        self.failed_at = None
        self.buffer = {}  # (function, signature) -> (outcome, reason, feedback, mode), in arrival order
        self.started = time.monotonic()
        self.used = time.monotonic()

    # -- the child -------------------------------------------------------------------------------------------------

    def _child(self):
        if self.process is not None and self.process.poll() is None:
            return self.process
        self.process = None
        if self.failed_at is not None and time.monotonic() - self.failed_at < RETRY_SECONDS:
            return None
        from . import mcp_gateway
        # the built program whatever DECOMP_MCP_GATEWAY says: that setting chooses the agents' MCP endpoint, not storage
        exe = mcp_gateway.program() or mcp_gateway.built()
        if exe is None:
            self.failed_at = time.monotonic()
            return None
        try:
            self.process = subprocess.Popen([str(exe), 'deep-cache', '--db', self.path], stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
                                            creationflags=NO_WINDOW)
            deep_memory.watch(self.process)
        except OSError as error:
            log.warning('The deep search cache could not start (%s); deep searches compile every candidate.', error)
            self.failed_at = time.monotonic()
            return None
        _start_sweeper()
        return self.process

    def _ask(self, request):
        """The child's answer, or None when there is no cache (advisory: the caller compiles instead)."""
        with self.lock:
            process = self._child()
            if process is None:
                return None
            self.used = time.monotonic()
            try:
                process.stdin.write(json.dumps(request, separators=(',', ':')) + '\n')
                process.stdin.flush()
                line = process.stdout.readline()
            except (OSError, ValueError):
                line = ''
            if not line:
                log.warning('The deep search cache stopped; deep searches compile every candidate for a minute.')
                self.close()
                self.failed_at = time.monotonic()
                return None
            answer = json.loads(line)
            if not answer.get('ok'):
                log.warning('The deep search cache refused a request: %s', answer.get('error'))
                return None
            return answer

    def close_if_idle(self, idle=None):
        """Send the buffered writes and end the child when nothing has asked it anything for `idle` seconds (default
        IDLE_SECONDS); whether a child was ended. A cache busy in another thread is left for the next sweep."""
        idle = IDLE_SECONDS if idle is None else idle
        if not self.lock.acquire(blocking=False):
            return False
        try:
            if self.process is None or time.monotonic() - self.used < idle:
                return False
            if self.buffer:
                self.flush()
            self.close()
            return True
        finally:
            self.lock.release()

    def close(self):
        with self.lock:
            process, self.process = self.process, None
            if process is not None:
                try:
                    process.stdin.close()
                    process.wait(timeout=5)
                except (OSError, subprocess.SubprocessError, ValueError):
                    process.kill()

    # -- reads -----------------------------------------------------------------------------------------------------

    def pending(self, fid, signature):
        """A buffered write's (outcome, feedback), or None."""
        with self.lock:
            item = self.buffer.get((fid, signature))
        return (item[0], item[2]) if item is not None else None

    def get(self, fid, signatures):
        """{signature: (outcome, feedback text)} of the stored trials (buffered writes included)."""
        signatures = [s for s in dict.fromkeys(signatures) if cached(s)]
        found = {}
        missing = []
        for signature in signatures:
            item = self.pending(fid, signature)
            if item is not None:
                found[signature] = item
            else:
                missing.append(signature)
        for at in range(0, len(missing), 256):
            answer = self._ask({'op': 'get', 'function': fid, 'signatures': missing[at:at+256]})
            if answer is None:
                break
            found.update({key: tuple(value) for key, value in answer['rows'].items()})
        return found

    def misses(self, fid):
        """[(signature, outcome, feedback or None)] of a function's misses and failed compiles; a None feedback is a
        stored diff, read by `get` when a trial uses it."""
        answer = self._ask({'op': 'misses', 'function': fid})
        return [tuple(row) for row in answer['misses']] if answer else []

    # -- writes ----------------------------------------------------------------------------------------------------

    def record(self, fid, signature, outcome, reason, feedback, *, mode='miss', immediate=False):
        if not cached(signature):
            return
        with self.lock:
            if not self.buffer:
                self.started = time.monotonic()  # the time limit counts from the oldest unwritten trial
            self.buffer.pop((fid, signature), None)
            self.buffer[(fid, signature)] = (outcome, reason, feedback, mode)
            due = immediate or len(self.buffer) >= FLUSH_ROWS or time.monotonic() - self.started >= FLUSH_SECONDS
        if due:
            self.flush()

    def put(self, rows, *, mode='miss'):
        """Write [(fid, signature, outcome, reason, feedback)] now."""
        rows = [list(row) for row in rows if cached(row[1])]
        for at in range(0, len(rows), FLUSH_ROWS):
            self._ask({'op': 'put', 'mode': mode, 'rows': rows[at:at+FLUSH_ROWS]})

    def flush(self):
        with self.lock:
            items, self.buffer = self.buffer, {}
            self.started = time.monotonic()
            by_mode = {}
            for (fid, signature), (outcome, reason, feedback, mode) in items.items():
                by_mode.setdefault(mode, []).append((fid, signature, outcome, reason, feedback))
            for mode, rows in by_mode.items():
                self.put(rows, mode=mode)

    def prune(self, keep):
        """Forget every function not in `keep`; {'trials': n, 'payloads': n}."""
        self.flush()
        if self.path != ':memory:' and not Path(self.path).is_file():
            return {'trials': 0, 'payloads': 0}  # nothing kept yet: don't make a file to empty it
        answer = self._ask({'op': 'prune', 'keep': sorted(set(keep))})
        return {'trials': answer['trials'], 'payloads': answer['payloads']} if answer else {'trials': 0, 'payloads': 0}

    def stats(self):
        if self.path != ':memory:' and not Path(self.path).is_file():
            return {'trials': 0, 'payloads': 0, 'bytes': 0}
        answer = self._ask({'op': 'stats'})
        return {key: answer[key] for key in ('trials', 'payloads', 'bytes')} if answer else None


def flush_all():
    """Write every cache's buffered trials (a search ending: trial_bookkeeping.scope)."""
    with _lock:
        caches = list(_caches.values())
    for cache in caches:
        if cache.buffer:
            cache.flush()


def close_idle(idle=None):
    """End every child idle for `idle` seconds (default IDLE_SECONDS); how many were ended."""
    with _lock:
        caches = list(_caches.values())
    ended = 0
    for cache in caches:
        try:
            ended += cache.close_if_idle(idle)
        except Exception:  # noqa: BLE001 - the sweep must outlive one bad cache; it costs compiles, never a verdict
            log.exception('Closing an idle deep search cache failed')
    return ended


def _sweep():
    while True:
        time.sleep(SWEEP_SECONDS)
        close_idle()


def _start_sweeper():
    global _sweeper
    with _lock:
        if _sweeper is None or not _sweeper.is_alive():
            _sweeper = threading.Thread(target=_sweep, name='deep-cache-idle', daemon=True)
            _sweeper.start()


@atexit.register
def _close_all():
    with _lock:
        caches = list(_caches.values())
    for cache in caches:
        try:
            cache.flush()
        finally:
            cache.close()
