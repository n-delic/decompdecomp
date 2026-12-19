"""Judge-worker processes for the compiler comparison, so it uses the cores the app's one process cannot.

A comparison tries many compiler and flag profiles on every unmatched function. Each try is cheap to compile (about
70 ms for SN GCC) but costs more Python around it: the header, the link at the function's address, the diff. Run in the
app, all of that shares one interpreter with every other thread of the app, so four threads (the old limit) used about
two cores of an eighteen-core machine and a whole-project comparison took hours.

The workers are the `decomp judge-worker` processes `judge_pool` already uses for searches: the judge the app itself
uses (hosted_judge.judge -> RomNetwork._judge_with), attach-only, recording nothing, so a profile's result here is
the result the app would compute. A comparison leases the shared pool for as long as it runs (the processes are
started on first use and end with the last lease) and `compiler_profiles.check_profiles` sends its profiles to them.
A worker that fails or answers without a percentage hands the profile back to the in-app judge, so a profile is never
lost to a worker that died.

Off until the app turns it on (`enable`): tests and scripts that call the engine keep judging in-process.
`DECOMP_COMPARISON_WORKERS` sets the number of processes (0: off) and `DECOMP_COMPARISON_AHEAD` how many following functions
are queued while the current one finishes (default 2); the default is two thirds of the cores, at most 12
(measured on 24 functions of a busy 18-core machine: 2 workers 64 s, 4 workers 33 s, 8 workers 29 s, 14 workers 17 s, against
48 s for the four in-app threads; the profiles' rankings were identical). Queuing the next functions' profiles behind the
current one's (`ahead`) took 60 functions of 18 profiles each from 11 s to 6 s, against 17 s in the app.
"""
from __future__ import annotations

import collections
import contextlib
import contextvars
import hashlib
import os
import queue
import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from . import edition, judge_pool

MAX_WORKERS = 12
_enabled = False
_home = None
_lock = threading.Lock()
_shared = None       # the Pool while any comparison holds a lease
_leases = 0
_current = contextvars.ContextVar('comparison_pool', default=None)


def enable(home=None) -> None:
    """The app calls this once it runs: comparisons from now on may use worker processes."""
    global _enabled, _home
    _enabled, _home = True, home


def lookahead() -> int:
    """How many functions' profiles are queued behind the current one (DECOMP_COMPARISON_AHEAD; 0: none)."""
    try:
        return max(0, min(int(os.environ.get('DECOMP_COMPARISON_AHEAD', '')), 16))
    except ValueError:
        return 2


def size() -> int:
    """How many worker processes a comparison gets (0: none)."""
    try:
        requested = int(os.environ.get('DECOMP_COMPARISON_WORKERS', ''))
    except ValueError:
        requested = -1
    if requested >= 0:
        return min(requested, 64)
    return max(2, min(MAX_WORKERS, (os.cpu_count() or 4) * 2 // 3))


def answer(reply):
    """(matched, diff-like with .percent, log) for a worker's reply, or None when the profile must be judged in-app."""
    if not isinstance(reply, dict) or 'error' in reply or 'score' not in reply:
        return None
    detail = str(reply.get('detail') or '')
    score = reply['score']
    if score is None:  # it did not compile: no diff, like the in-app judge
        return False, None, detail
    percent = reply.get('percent')
    if not isinstance(percent, (int, float)):
        return None
    return score == 0, SimpleNamespace(percent=float(percent)), detail


class Pool:
    """`size` judge-worker processes; `submit` queues one profile of one function and returns its future.

    The queue is first in, first out, so a function's profiles queued before the next function's are judged first; the
    next ones fill the workers a function's last few profiles would leave idle (`prefetch`)."""

    def __init__(self, count, home=None):
        env = dict(os.environ, DECOMP_HOME=str(home or edition.home_dir()), DECOMP_WINDOW='0', DECOMP_TRAY='0')
        self.size = count
        self.all = [judge_pool.Worker(env) for _ in range(count)]
        self.idle = queue.Queue()
        for worker in self.all:
            self.idle.put(worker)
        self.executor = ThreadPoolExecutor(max_workers=count, thread_name_prefix='comparison-judge')
        self.queued = {}
        self.lock = threading.Lock()

    def judge(self, slug, fn, toolchain, flags, source):
        """One profile, judged now by an idle worker: (matched, diff-like, log) or None (see `answer`)."""
        request = {'op': 'judge', 'slug': slug,
                   'function': {'name': fn['name'], 'vram': fn['vram'], 'target': bytes(fn['target'] or b'').hex()},
                   'compiler': {'toolchain': toolchain, 'flags': list(flags)}, 'source': source}
        worker = self.idle.get()
        try:
            return answer(worker.ask(request))
        finally:
            self.idle.put(worker)

    def submit(self, slug, fn, toolchain, flags, source):
        """The future of `judge`, shared with a `prefetch` of the same profile (the same function, compiler, flags and C)."""
        key = (slug, fn['name'], fn['vram'], toolchain, tuple(flags), hashlib.sha1(source.encode()).hexdigest())
        with self.lock:
            future = self.queued.get(key)
            if future is None or future.cancelled():
                future = self.queued[key] = self.executor.submit(self.judge, slug, fn, toolchain, list(flags), source)
                future.comparison_key = key
        return future

    def prefetch(self, slug, fn, candidates, source):
        """Queue every profile of a function that is not being judged yet; `check_profiles` finds them when its turn comes."""
        for toolchain, flags in candidates:
            self.submit(slug, fn, toolchain, flags, source)

    def release(self, future):
        """Done with a future: forget it, and stop it when it has not started."""
        future.cancel()
        with self.lock:
            if self.queued.get(getattr(future, 'comparison_key', None)) is future:
                del self.queued[future.comparison_key]

    def close(self):
        self.executor.shutdown(wait=False, cancel_futures=True)
        for worker in self.all:
            worker.close()


def ahead(rows, start, depth=None):
    """`rows` as they come, with `start(row)` called on each of the `depth` rows after the one the loop is working on
    (a start that fails only costs the head start)."""
    depth = lookahead() if depth is None else depth
    buffered = collections.deque()
    iterator = iter(rows)

    def fill():
        while len(buffered) <= depth:
            row = next(iterator, None)
            if row is None:
                return
            try:
                start(row)
            except Exception:
                pass
            buffered.append(row)

    fill()
    while buffered:
        yield buffered.popleft()
        fill()


@contextlib.contextmanager
def lease():
    """The shared pool while a comparison runs (None when workers are off); `current()` finds it."""
    global _shared, _leases
    count = size() if _enabled else 0
    if count <= 0:
        yield None
        return
    with _lock:
        if _shared is None:
            _shared = Pool(count, _home)
        _leases += 1
        pool = _shared
    token = _current.set(pool)
    try:
        yield pool
    finally:
        _current.reset(token)
        with _lock:
            _leases -= 1
            if _leases == 0:
                _shared, closing = None, _shared
            else:
                closing = None
        if closing is not None:
            closing.close()


def current():
    """The pool this comparison leased, if any."""
    return _current.get()
