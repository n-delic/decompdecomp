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
    """Keep several profiles in flight, preserving candidate order and deterministic ties.

    With a pool of judge-worker processes (`comparison_pool`, the one this comparison leased unless one is given) a
    profile goes to a worker, as many in flight as there are workers; a profile a worker could not answer is judged
    here. Without one, four of the app's own threads judge, each owning its prepared compiler workspace. Only the
    coordinator publishes history/settings; the normal compiler resource gates still limit subprocesses.
    """
    pool = pool or comparison_pool.current()
    width = pool.size if pool else IN_APP
    stopped = threading.Event()
    background = compiler.is_background()  # the workers compile at the priority of the job that started them
    def check_cancel():
        cancel()
        if stopped.is_set():
            raise NetworkError('Compiler comparison stopped.')
    def check(profile):
        tc, flags = profile
        if pool is not None:
            check_cancel()
            if (answered := pool.judge(proj['slug'], fn, tc, list(flags), source)) is not None:
                return answered
        with compiler.scheduled_as(background), compiler.cancellable(check_cancel), compile_sessions.session(), \
                net.progress.view() if hasattr(net, 'progress') else nullcontext():
            check_cancel()
            return net._judge_with(proj, fn, tc, list(flags), source)
    iterator = iter(candidates)
    pending = deque()
    executor = Executor(purpose='Compiler profile comparisons', project=proj['slug'] if 'slug' in proj else '', max_workers=width, thread_name_prefix='compiler-profile')
    try:
        for profile in iterator:
            check_cancel()
            pending.append((profile, executor.submit(check, profile)))
            if len(pending) == width:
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
