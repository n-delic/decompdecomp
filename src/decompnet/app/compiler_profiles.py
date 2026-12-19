"""Bounded independent profile checks within one function's compiler comparison."""
import threading
from collections import deque
from concurrent.futures import TimeoutError
from contextlib import nullcontext

from .. import compile_sessions, compiler
from ..network import NetworkError
from . import comparison_pool
from .purpose_work import Executor

IN_APP = 4  # profiles in flight when they are judged by the app's own threads


def check_profiles(net, proj, fn, candidates, source, cancel, pool=None):
    """Judge a function's profiles in candidate order, deterministic ties and all.

    With a pool of judge-worker processes (`comparison_pool`, the one this comparison leased unless one is given) every
    profile is queued at once, as many judged at a time as there are workers, and the next functions' profiles were
    queued behind them (`Pool.prefetch`), so the workers do not wait for a function's slowest profile. A profile a
    worker could not answer is judged here. Without a pool, four of the app's own threads judge, each owning its
    prepared compiler workspace. Only the coordinator publishes history/settings; the normal compiler resource gates
    still limit subprocesses.
    """
    pool = pool or comparison_pool.current()
    stopped = threading.Event()
    background = compiler.is_background()  # the workers compile at the priority of the job that started them
    def check_cancel():
        cancel()
        if stopped.is_set():
            raise NetworkError('Compiler comparison stopped.')
    def in_app(profile):
        tc, flags = profile
        with compiler.scheduled_as(background), compiler.cancellable(check_cancel), compile_sessions.session(), \
                net.progress.view() if hasattr(net, 'progress') else nullcontext():
            check_cancel()
            return net._judge_with(proj, fn, tc, list(flags), source)
    if pool is not None:
        yield from _pooled(pool, proj, fn, candidates, source, check_cancel, in_app, stopped)
        return
    check = in_app
    iterator = iter(candidates)
    pending = deque()
    executor = Executor(purpose='Compiler profile comparisons', project=proj['slug'] if 'slug' in proj else '', max_workers=IN_APP, thread_name_prefix='compiler-profile')
    try:
        for profile in iterator:
            check_cancel()
            pending.append((profile, executor.submit(check, profile)))
            if len(pending) == IN_APP:
                break
        while pending:
            profile, future = pending[0]
            while True:
                check_cancel()
                try:
                    result = future.result(timeout=.1)
                    break
                except TimeoutError:
                    if future.done():
                        result = future.result()  # Propagate a judge's own TimeoutError.
                        break
            pending.popleft()
            yield profile, result
            check_cancel()
            following = next(iterator, None)
            if following is not None:
                pending.append((following, executor.submit(check, following)))
    finally:
        stopped.set()
        for _, future in pending:
            future.cancel()
        executor.shutdown(wait=True, cancel_futures=True)


def _pooled(pool, proj, fn, candidates, source, check_cancel, in_app, stopped):
    queued = []
    try:
        for profile in candidates:
            check_cancel()
            tc, flags = profile
            queued.append((profile, pool.submit(proj['slug'], fn, tc, list(flags), source)))
        for profile, future in queued:
            while True:
                check_cancel()
                try:
                    result = future.result(timeout=.1)
                    break
                except TimeoutError:
                    if future.done():
                        result = future.result()
                        break
            yield profile, result if result is not None else in_app(profile)
    finally:
        stopped.set()
        for _, future in queued:
            pool.release(future)
