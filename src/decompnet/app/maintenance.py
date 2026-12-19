"""Automatic maintenance shares a paced lane; explicit user jobs bypass it."""
import threading
import time
from contextlib import contextmanager

_lane = threading.RLock()
_local = threading.local()
_last_ui = float('-inf')
_cpu_limit = 0


def configure_cpu(value):
    """0 is unlimited; 100 is one CPU core, measured with this thread's CPU clock."""
    global _cpu_limit
    if type(value) is not int or not 0 <= value <= 100:
        raise ValueError("Enter a whole CPU percentage from 1 to 100, or 0 for unlimited.")
    _cpu_limit = value


def _pace_cpu():
    if not _cpu_limit:
        _local.cpu_sample = None
        return
    sample = getattr(_local, 'cpu_sample', None)
    now, cpu = time.monotonic(), time.thread_time()
    if sample is None or sample[2] != _cpu_limit:
        _local.cpu_sample = (now, cpu, _cpu_limit)
        return
    wall_start, cpu_start, limit = sample
    # The lane serializes these tasks, so a thread budget is also the shared maintenance
    # budget. Count CPU only: disk waits must not earn an unbounded future CPU burst.
    debt = (cpu - cpu_start) * 100 / limit - (now - wall_start)
    if 0 < debt <= .001:
        return  # Accumulate tiny slices instead of discarding their budget debt.
    while debt > .001 and _cpu_limit == limit and not is_foreground():
        stop = getattr(_local, 'cancel', None) or getattr(_local, 'pacing_stop', None)
        if stop is not None and stop.is_set():
            raise Cancelled("Startup task stopped")
        time.sleep(min(debt, .05))
        now = time.monotonic()
        debt = (time.thread_time() - cpu_start) * 100 / limit - (now - wall_start)
    _local.cpu_sample = (time.monotonic(), time.thread_time(), _cpu_limit)


class Cancelled(RuntimeError):
    """A maintenance task stops only at a cooperative safe checkpoint."""


@contextmanager
def cancellation(stop):
    previous = getattr(_local, 'cancel', None)
    _local.cancel = stop
    try:
        yield
    finally:
        _local.cancel = previous


@contextmanager
def foreground(event):
    previous=getattr(_local,'foreground',None)
    _local.foreground=event
    try:yield
    finally:_local.foreground=previous


def is_foreground():
    event=getattr(_local,'foreground',None)
    return event is not None and event.is_set()


# A run the user started and is waiting on (a foreground Autopilot) takes priority over background work in the same
# process: background threads share its interpreter lock, and on a fork-mode N64 game a function that took 1.3 s alone
# took about 23 s beside public progress, background drafts and twins of other games. While one runs, a background
# thread gets PRIORITY_CPU_PERCENT of a core, paced where it reads the database and at maintenance checkpoints. Each
# pause is at most PRIORITY_PAUSE, so a lock the background thread holds is never kept long; what it owes carries over.
PRIORITY_CPU_PERCENT = 10
PRIORITY_PAUSE = .2
PRIORITY_CREDIT = 1.0  # seconds of idle time a background thread may bank as a burst
_priority: list = []  # the foreground events of runs that take priority while set
_priority_lock = threading.Lock()


@contextmanager
def priority(event):
    """Background work yields to this run while `event` is set (it can be set later: a queued run promoted)."""
    with _priority_lock:
        _priority.append(event)
    try:
        yield
    finally:
        with _priority_lock:
            _priority.remove(event)


def priority_active():
    return any(event.is_set() for event in tuple(_priority))


def background_work():
    """Whether this thread is background work: a maintenance task, or a thread marked to queue behind the user's."""
    if is_foreground():
        return False
    if getattr(_local, 'active', False):
        return True
    from ..compiler import is_background
    return is_background()


def yield_to_priority():
    """Pace this thread if it is background work and a priority run is going. Free when none is."""
    if not _priority or not priority_active() or not background_work():
        _local.priority_sample = None
        return
    now, cpu = time.monotonic(), time.thread_time()
    sample = getattr(_local, 'priority_sample', None)
    if sample is None:
        _local.priority_sample = (now, cpu)
        return
    wall_start, cpu_start = sample
    debt = (cpu - cpu_start) * 100 / PRIORITY_CPU_PERCENT - (now - wall_start)
    if debt < -PRIORITY_CREDIT:
        _local.priority_sample = (now - PRIORITY_CREDIT, cpu)
        return
    if debt <= 0:
        return
    stop = getattr(_local, 'cancel', None) or getattr(_local, 'pacing_stop', None)
    until = now + min(debt, PRIORITY_PAUSE)
    while (left := until - time.monotonic()) > 0 and not (stop is not None and stop.is_set()):
        time.sleep(min(left, .05))


def touch():
    global _last_ui
    _last_ui = time.monotonic()


@contextmanager
def slot(stop=None):
    acquired = False
    while not acquired and (stop is None or not stop.is_set()):
        if is_foreground():
            yield True
            return
        acquired = _lane.acquire(timeout=.1)
    if not acquired:
        yield False
        return
    previous = getattr(_local, 'active', False)
    previous_stop = getattr(_local, 'pacing_stop', None)
    _local.pacing_stop = stop or previous_stop
    _local.active = True
    if not previous:
        _local.cpu_sample = (time.monotonic(), time.thread_time(), _cpu_limit)
    try:
        yield True
    finally:
        _local.active = previous
        _local.pacing_stop = previous_stop
        _lane.release()


def checkpoint():
    """Only maintenance threads yield; foreground callers and write transactions are not delayed."""
    stop = getattr(_local, 'cancel', None)
    if stop is not None and stop.is_set():raise Cancelled("Startup task stopped")
    yield_to_priority()
    if is_foreground() or not getattr(_local, 'active', False):
        return
    _pace_cpu()
    now = time.monotonic()
    if now - getattr(_local, 'yielded', float('-inf')) < .05:
        return
    # Continuous UI polling must not starve saving/reuse indefinitely.
    deadline = now + .2
    while time.monotonic() < deadline and time.monotonic() - _last_ui < .15:
        time.sleep(.01)
    time.sleep(.01 if stop is not None else .001)
    _local.yielded = time.monotonic()
