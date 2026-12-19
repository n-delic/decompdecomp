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
`DECOMP_COMPARISON_WORKERS` sets the number of processes (0: off); the default is two thirds of the cores, at most 12
(measured on 24 functions of a busy 18-core machine: 2 workers 64 s, 4 workers 33 s, 8 workers 29 s, 14 workers 17 s, against
48 s for the four in-app threads; the profiles' rankings were identical).
"""
from __future__ import annotations

import contextlib
import contextvars
import os
import queue
import threading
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
    """`size` judge-worker processes; `judge` is one profile of one function."""

    def __init__(self, count, home=None):
        env = dict(os.environ, DECOMP_HOME=str(home or edition.home_dir()), DECOMP_WINDOW='0', DECOMP_TRAY='0')
        self.size = count
        self.all = [judge_pool.Worker(env) for _ in range(count)]
        self.idle = queue.Queue()
        for worker in self.all:
            self.idle.put(worker)

    def judge(self, slug, fn, toolchain, flags, source):
        request = {'op': 'judge', 'slug': slug,
                   'function': {'name': fn['name'], 'vram': fn['vram'], 'target': bytes(fn['target'] or b'').hex()},
                   'compiler': {'toolchain': toolchain, 'flags': list(flags)}, 'source': source}
        worker = self.idle.get()
        try:
            return answer(worker.ask(request))
        finally:
            self.idle.put(worker)

    def close(self):
        for worker in self.all:
            worker.close()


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
