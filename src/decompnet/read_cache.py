"""Bounded, single-flight caches for derived read-only results; callers supply input revisions."""
import logging
import sys
import threading
import time
from collections import OrderedDict

from . import db_diagnostics

READ_WAIT_SECONDS = 10
DEFAULT_MAX_ENTRIES = 128
DEFAULT_MAX_BYTES = 32 * 1024 * 1024  # 32 MiB soft budget per ReadCache


def _estimate_bytes(value, *, _depth: int = 0) -> int:
    """Fast O(1)-bounded shallow size estimate for cache accounting (never walks large graphs)."""
    if value is None or isinstance(value, (bool, int, float)):
        return 32
    if isinstance(value, (bytes, bytearray, memoryview)):
        return len(value) + 33
    if isinstance(value, str):
        return sys.getsizeof(value)
    if _depth >= 2:
        return sys.getsizeof(value)
    if isinstance(value, dict):
        n = len(value)
        if not n:
            return 64
        sample = 0
        count = 0
        for k, v in value.items():
            sample += _estimate_bytes(k, _depth=_depth + 1) + _estimate_bytes(v, _depth=_depth + 1)
            count += 1
            if count >= 16:
                break
        return sys.getsizeof(value) + (sample * n) // count
    if isinstance(value, (list, tuple, set, frozenset)):
        n = len(value)
        if not n:
            return 64
        sample = 0
        count = 0
        for item in value:
            sample += _estimate_bytes(item, _depth=_depth + 1)
            count += 1
            if count >= 16:
                break
        return sys.getsizeof(value) + (sample * n) // count
    return sys.getsizeof(value)


class ReadPending(TimeoutError):
    """Another reader owns this metadata build; retry without treating it as a broken tool."""


PATIENT_ATTEMPTS = 6  # each waits READ_WAIT_SECONDS in get(): about a minute in all
PATIENT_PAUSE = 1.0


def patiently(read, *, attempts: int | None = None, check_cancel=None, what: str = 'shared metadata'):
    """`read()`, asked again while another thread is still building a cache entry it needs (ReadPending).

    For background work and user-started jobs only, never a request thread (those answer 503, server.fail): the
    bounded wait in get() keeps a page from hanging, but a job that hit it once failed outright (a deep pass ended in
    its twin check, a finished deep search was filed as an error, the automatic compiler checks were logged as a
    crash) although nothing was wrong but timing. `check_cancel` lets a Stop end the wait. The last ReadPending is
    raised, for the caller to keep its work pending and retry later."""
    attempts = max(1, PATIENT_ATTEMPTS if attempts is None else attempts)
    for attempt in range(attempts):
        try:
            return read()
        except ReadPending:
            if attempt + 1 >= attempts:
                raise
            logging.getLogger('decompdecomp').info('Waiting for %s that another task is still preparing', what)
            if check_cancel is not None:
                check_cancel()
            time.sleep(PATIENT_PAUSE)
            if check_cancel is not None:
                check_cancel()


class ReadCache:
    def __init__(self, bypass=lambda: False, *, max_entries: int = DEFAULT_MAX_ENTRIES,
                 max_bytes: int = DEFAULT_MAX_BYTES):
        self.bypass = bypass
        self.max_entries = max(1, int(max_entries))
        self.max_bytes = max(1, int(max_bytes))
        self.lock = threading.RLock()
        self.entries = OrderedDict()
        self.total_bytes = 0

    def _evict(self, key):
        entry = self.entries.pop(key, None)
        if entry is not None:
            self.total_bytes = max(0, self.total_bytes - entry.get('bytes', 0))

    def _trim(self):
        # First drop expired non-in-flight TTL entries so stale large results don't linger.
        now = time.monotonic()
        expired = [k for k, entry in self.entries.items()
                   if not entry['users'] and entry.get('has_ttl') and now >= entry.get('expires', 0)]
        for key in expired:
            self._evict(key)
        # Never evict an in-flight entry: another reader must join its existing build.
        while len(self.entries) > self.max_entries:
            for oldest, entry in self.entries.items():
                if not entry['users']:
                    break
            else:
                return
            self._evict(oldest)
        # Enforce soft byte budget while always allowing at least one completed hot entry.
        while self.total_bytes > self.max_bytes and len(self.entries) > 1:
            for oldest, entry in self.entries.items():
                if not entry['users']:
                    break
            else:
                return
            self._evict(oldest)

    def clear_idle(self) -> int:
        """Drop all cached entries that have no in-flight readers/builders."""
        with self.lock:
            idle = [k for k, entry in self.entries.items() if not entry['users']]
            for key in idle:
                self._evict(key)
            return len(idle)

    def stats(self) -> dict:
        with self.lock:
            in_flight = sum(1 for entry in self.entries.values() if entry['users'])
            return {'entries': len(self.entries), 'bytes': self.total_bytes, 'in_flight': in_flight}

    def peek(self, key, version):
        """(True, value) when a finished entry is there for exactly this version (and fresh), else (False, None). It
        never builds or stores: a reader inside a write transaction may reuse what the committed rows built, but what
        it builds itself can include its own uncommitted writes and must not reach anyone else. So it ignores
        `bypass` (a store's is "inside a transaction"): the caller compares versions read inside its transaction."""
        with self.lock:
            entry = self.entries.get(key)
            if (entry is None or 'value' not in entry or entry['version'] != version
                    or (entry.get('has_ttl') and time.monotonic() >= entry.get('expires', 0))):
                return False, None
            self.entries.move_to_end(key)
            return True, entry['value']

    def get(self, key, version, build, ttl=None):
        if self.bypass():
            return build()
        with self.lock:
            entry = self.entries.setdefault(key, {'lock': threading.RLock(), 'users': 0, 'bytes': 0, 'has_ttl': False})
            if ('value' in entry and entry['version'] == version and
                    (ttl is None or time.monotonic() < entry['expires'])):
                self.entries.move_to_end(key)
                return entry['value']
            entry['users'] += 1
            self.entries.move_to_end(key)
            self._trim()
        try:
            if not entry['lock'].acquire(timeout=READ_WAIT_SECONDS):
                db_diagnostics.read_pending(key)
                raise ReadPending('Shared metadata is still being prepared. Try again shortly.')
            try:
                if entry.get('builder') == threading.get_ident():
                    raise RuntimeError('A read cache cannot recursively build its own entry.')
                if ('value' not in entry or entry['version'] != version or
                        (ttl is not None and time.monotonic() >= entry['expires'])):
                    entry['builder'] = threading.get_ident()
                    try:
                        value = build()  # failures never replace the last successful result
                        size = _estimate_bytes(value)
                        with self.lock:
                            old_size = entry.get('bytes', 0)
                            entry.update(version=version, value=value, bytes=size,
                                         has_ttl=ttl is not None, expires=time.monotonic() + (ttl or 0))
                            if self.entries.get(key) is entry:
                                self.total_bytes = max(0, self.total_bytes - old_size + size)
                    finally:
                        entry.pop('builder', None)
                return entry['value']
            finally:
                entry['lock'].release()
        finally:
            with self.lock:
                entry['users'] -= 1
                self._trim()
