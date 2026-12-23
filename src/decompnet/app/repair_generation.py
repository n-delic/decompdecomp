"""Cooperative proposal-generation budgets and bounded raw-stage caches (never verdict caches)."""
import contextvars
import hashlib
import json
import logging
import mmap
import os
import signal
import sys
import threading
import time
import zlib
from contextlib import contextmanager
from dataclasses import dataclass, field

ACTIVE = contextvars.ContextVar('repair_generation', default=None)
PARTITION = contextvars.ContextVar('repair_generation_partition',default=None)
SKIP_STAGES = contextvars.ContextVar('repair_generation_skip_stages',default=frozenset())  # stages that crashed a worker on this function
MAX_CACHE_BYTES = 16000000
CACHE_LOCK = threading.RLock()
# Seconds one repair family may spend generating proposals for one function before it is cut off there and the other
# families go on. decomp-repair 0.5.27 had a pattern that backtracked exponentially over a long run of plain
# statements and held a deep pass for hours. Most families take milliseconds, but record_layout_search legitimately
# takes up to about 30 seconds on a large function (measured on 151 functions of an N64 game), so the cap is four
# times that: it never changes what a working family proposes, and turns a stuck one's hours into two minutes.
FAMILY_SECONDS = float(os.environ.get('DECOMP_REPAIR_FAMILY_SECONDS') or 120)
CUT_OFF = []  # (family, function) cut off in this process since the last `cut_off()`; reported once each
_REPORTED = set()
_DEPTH = threading.local()
log = logging.getLogger(__name__)


class FamilyTimeout(BaseException):
    """Raised inside a family that ran past FAMILY_SECONDS. A BaseException, so a family's own `except Exception`
    can't swallow it."""


def _isolated(function, args, kwargs, produced):
    """Run a stage, adding what it proposes to `produced`, and return that (or a non-generator's own answer).

    A stage that only reads source and raises has no children, and the other families go on: one Python module's
    ValueError on a condition split over two lines threw away every draft variant of a 700-instruction function and
    stopped the evidence run with a traceback. A stage that reads the project (an argument with a `store`) still
    raises: its errors are about the network or the database, which the caller has to hear about."""
    try:
        result = function(*args, **kwargs)
        if not hasattr(result, '__next__'):
            return result
        for value in result:
            produced.append(value)
    except Exception:
        if any(hasattr(arg, 'store') for arg in args):
            raise
        name = args[1] if len(args) > 1 and isinstance(args[1], str) else '?'
        if (stage(function), name) not in _REPORTED:
            _REPORTED.add((stage(function), name))
            log.warning('Repair family %s raised on %s; the other families go on.', stage(function), name,
                        exc_info=True)
    return produced


def _bounded(function, args, kwargs):
    """Run a family within the tighter of the worker's family cap and the request budget.

    The proposal subprocess runs on its main thread so SIGALRM can interrupt a
    long C regex. Nested stages share the outer timer. The server's request
    threads cannot use this timer.
    """
    depth = getattr(_DEPTH, 'value', 0)
    state = ACTIVE.get()
    maximum = FAMILY_SECONDS
    request_limited = False
    if state and state.deadline is not None:
        remaining = state.deadline - time.monotonic()
        if remaining <= 0:
            state.incomplete = True
            return []
        if maximum <= 0 or remaining < maximum:
            maximum = remaining
            request_limited = True
    # Answers already prefetched from rust-deep-lanes are in-memory lookups: skip SIGALRM syscalls.
    if getattr(function, '_prefetched_instant', False):
        return function(*args, **kwargs)
    prefetched_hit = getattr(function, '_prefetched_hit', None)
    if prefetched_hit is not None:
        hit = prefetched_hit(*args, **kwargs)
        if hit is not NotImplemented:
            return hit
    # An outer timer already running (pytest-timeout's, a caller's) is paused for the family's window and given back
    # what it had left after it, firing at once if that ran out meanwhile. (The cut-off used to stand aside for any
    # outer timer, so under pytest-timeout a slow family ran on until the test's own 20-minute limit: four tests did
    # in every full run, which then waited for them.) An outer timer due first stays as it is.
    outer = signal.getitimer(signal.ITIMER_REAL)[0] if hasattr(signal, 'getitimer') else 0
    timed = (depth == 0 and maximum > 0 and hasattr(signal, 'setitimer')
             and threading.current_thread() is threading.main_thread()
             and (outer == 0 or outer > maximum))
    if not timed:
        _DEPTH.value = depth+1
        try:return _isolated(function, args, kwargs, [])
        finally:_DEPTH.value = depth
    def expired(*_):
        raise FamilyTimeout
    previous = signal.signal(signal.SIGALRM, expired)
    _DEPTH.value = 1
    produced = []
    began = time.monotonic()
    try:
        try:
            signal.setitimer(signal.ITIMER_REAL, maximum)
            produced = _isolated(function, args, kwargs, produced)  # (a list or other value is returned as it was)
        finally:
            signal.setitimer(signal.ITIMER_REAL, 0)
    except FamilyTimeout:
        # (a timer that fired just as the family returned still lands here, never in the caller)
        if not isinstance(produced, list):
            produced = []
        if request_limited:
            state.incomplete = True
        else:
            family = (function.__module__.rsplit('.', 1)[-1]+'.'
                      +(getattr(function, 'stage_name', '').rsplit('.', 1)[-1] or function.__qualname__))
            name = args[1] if len(args) > 1 and isinstance(args[1], str) else '?'
            CUT_OFF.append((family, name))
            from . import rust_twins
            rust_twins.rescue(function.__module__)  # the next request for this family runs on its checked Rust twin
            report_cut_off(((family, name),))
        # (a generator's proposals so far are complete sources and stay; a list-returning family gives none)
    finally:
        signal.signal(signal.SIGALRM, previous)
        _DEPTH.value = 0
        if outer:
            signal.setitimer(signal.ITIMER_REAL, max(outer - (time.monotonic() - began), 0.001))
    return produced


def report_cut_off(pairs):
    """Log, once each, the (family, function) pairs a proposal worker process cut off."""
    for stage, name in pairs:
        if (stage, name) not in _REPORTED:
            _REPORTED.add((stage, name))
            log.warning('Repair family %s was cut off after %ss on %s; the other families go on.', stage,
                        FAMILY_SECONDS, name)


def cut_off():
    """The (family, function) pairs cut off since the last call, and forget them."""
    taken = list(CUT_OFF)
    CUT_OFF.clear()
    return taken


@dataclass
class State:
    cache: dict
    scope: object
    deadline: float | None
    families: set
    incomplete: bool = False
    accept: object = None
    goal: int = 0
    known: object = None
    started: float = field(default_factory=lambda:time.monotonic())
    generation_depth: int = 0
    metrics: dict = field(default_factory=lambda:dict(calls=0,generated_stages=0,cache_hits=0,generation_ms=0.,first_eligible_ms=None))


@contextmanager
def session(net, scope, deadline, families, *, accept=None, goal=0):
    with CACHE_LOCK:
        cache = getattr(net, '_repair_generation_cache', None)
        if cache is None:
            cache = net._repair_generation_cache = {}
    state = State(cache, scope, deadline, set(families), accept=accept, goal=goal, known=set())
    token = ACTIVE.set(state)
    try:
        yield state
    finally:
        state.metrics['elapsed_ms']=max(0,(time.monotonic()-state.started)*1000)
        with CACHE_LOCK:
            history=getattr(net,'_repair_generation_metrics',[])
            net._repair_generation_metrics=(history+[dict(state.metrics)])[-64:]
        ACTIVE.reset(token)


def stage(function):
    """The name a stage goes by: in the cache key, the partition, the crash marker and the skip list.

    Normally the function's module and qualified name. Every JSON rule's function is the library's one closure
    (`decomprepair.rules` / `repair.<locals>.variants`), so a rule carries its own name in `stage_name` (`for_repair`):
    without it, inside a session the first rule run on a source answered for every later rule (repair request
    1797894283-e712: a rule whose child was exact was never offered after a rule with no site)."""
    return getattr(function, 'stage_name', None) or function.__module__+'.'+function.__qualname__


def for_repair(repair, function=None):
    """`function` (by default `repair.function()`) named as `repair`'s own stage, so declared repairs that share one
    callable (the JSON rules) are cached, skipped and partitioned each by itself."""
    function = repair.function() if function is None else function
    if getattr(repair, 'rule', False):
        function.stage_name = function.__module__+'.'+repair.module  # (one closure per rule: naming it touches no other)
    return function


def call(function, *args, **kwargs):
    if partition:=PARTITION.get():
        index,count=partition
        name=stage(function)
        if int.from_bytes(hashlib.sha256(name.encode()).digest()[:4],'big')%count!=index:return []
        token=PARTITION.set(None)
        try:return _call(function,*args,**kwargs)
        finally:PARTITION.reset(token)
    return _call(function,*args,**kwargs)


_STAGES = threading.local()  # the stages running on this thread, innermost last
_MARKER = []  # [file descriptor, its memory map or None, the last name written] of the file the parent reads the running stage from, opened on first use


def _mark(stages):
    """Tell the parent which stage is running (proposal_crashes.py): if this process is killed, it skips that stage.

    The file is mapped into memory, so a mark is a copy of 256 bytes and no system call: a worker marks twice per stage
    (about 4,000 times per function), and as `pwrite` calls they cost 3.6 s of a worker's 28.6 s of CPU in 181 s
    (logs/thread-cpu-proposal). A platform that can't map it falls back to `pwrite`."""
    if not _MARKER:
        path = os.environ.get('DECOMP_PROPOSAL_STAGE_FILE')
        handle = mapped = None
        try:
            if path:
                handle = os.open(path, os.O_RDWR)
                try:
                    if os.fstat(handle).st_size < 256:os.ftruncate(handle, 256)
                    mapped = mmap.mmap(handle, 256)
                except (OSError, ValueError):mapped = None
        except OSError:handle = None
        _MARKER.extend((handle, mapped, b''))
    handle, mapped, last = _MARKER
    if handle is None:return
    name = (stages[-1] if stages else '').encode()[:240].ljust(256, b'\0')
    if name == last:return
    try:
        if mapped is not None:mapped[:] = name
        else:os.pwrite(handle, name, 0)
        _MARKER[2] = name
    except (OSError, ValueError):_MARKER[:] = [None, None, b'']


def _call(function,*args,**kwargs):
    name = stage(function)
    if name in SKIP_STAGES.get():
        state = ACTIVE.get()
        if state is not None:state.incomplete = True
        return []
    stages = _STAGES.__dict__.setdefault('stack', [])
    stages.append(name)
    _mark(stages)
    try:return _call_stage(function,*args,**kwargs)
    finally:
        stages.pop()
        _mark(stages)


def would_run(function, args=(), kwargs=None):
    """Whether `call(function, *args, **kwargs)` would run the stage now rather than answer [] or from the cache, so a caller that
    computes several stages at once (repair_batch) does no work this session would throw away. Mirrors `call` and `_call_stage`."""
    name = stage(function)
    partition = PARTITION.get()
    if partition and int.from_bytes(hashlib.sha256(name.encode()).digest()[:4],'big')%partition[1]!=partition[0]:
        return False
    if name in SKIP_STAGES.get():
        return False
    state = ACTIVE.get()
    if state is None:
        return True
    families = getattr(sys.modules.get(function.__module__), 'FAMILIES', ())
    if families and not state.families.intersection(families):
        return False
    if (state.goal and len(state.known) >= state.goal) or (state.deadline is not None and time.monotonic() >= state.deadline):
        return False
    if not any(hasattr(arg,'store') for arg in args):
        key = hashlib.sha256(repr((state.scope, stage(function), tuple(args), kwargs or {})).encode()).hexdigest()
        with CACHE_LOCK:
            if key in state.cache:
                return False
    return True


def _call_stage(function,*args,**kwargs):
    state = ACTIVE.get()
    if state is None:
        return _bounded(function, args, kwargs)
    state.metrics['calls']+=1
    module = sys.modules.get(function.__module__)
    families = getattr(module, 'FAMILIES', ())
    if families and not state.families.intersection(families):
        return []
    key = hashlib.sha256(repr((state.scope, stage(function), args, kwargs)).encode()).hexdigest()
    if state.goal and len(state.known) >= state.goal:
        state.incomplete = True
        return []
    # Generators that query the network/database must see fresh donor/recipe state. Pure source
    # stages can be shared by workers; trial/eligibility filtering always happens afterwards.
    cacheable=not any(hasattr(arg,'store') for arg in args)
    with CACHE_LOCK:
        cached=state.cache.get(key) if cacheable else None
    if cached is not None:
        state.metrics['cache_hits']+=1
        result = json.loads(zlib.decompress(cached[0]))
        count(state,result)
        return result
    if state.deadline is not None and time.monotonic() >= state.deadline:
        state.incomplete = True
        return []
    started=time.monotonic();state.generation_depth+=1
    try:
        result = list(_bounded(function, args, kwargs))
    finally:
        state.metrics['generated_stages']+=1;state.generation_depth-=1
        if state.generation_depth==0:state.metrics['generation_ms']+=max(0,(time.monotonic()-started)*1000)
    count(state,result)
    # Proposals repeat almost all of their source. Compress raw stages so many agents can reuse
    # large-function proposals without retaining hundreds of megabytes of duplicate C strings.
    packed=zlib.compress(json.dumps(result).encode(),level=1)
    if cacheable and not state.incomplete and len(packed) <= MAX_CACHE_BYTES:
        with CACHE_LOCK:
            state.cache[key] = (packed, len(packed))
            while len(state.cache) > 512 or sum(value[1] for value in state.cache.values()) > MAX_CACHE_BYTES:
                del state.cache[next(iter(state.cache))]
    return result


def count(state, result):
    if state.accept:
        for value in result:
            if state.deadline is not None and time.monotonic()>=state.deadline:
                state.incomplete=True
                break
            if (isinstance(value,(tuple,list)) and len(value)==2 and value[0] in state.families
                and isinstance(value[1],str) and value[1] not in state.known and state.accept(value[0],value[1])):
                if state.metrics['first_eligible_ms'] is None:state.metrics['first_eligible_ms']=max(0,(time.monotonic()-state.started)*1000)
                state.known.add(value[1])


def exhausted():
    state=ACTIVE.get()
    if state and ((state.goal and len(state.known)>=state.goal)
                  or state.deadline is not None and time.monotonic()>=state.deadline):
        state.incomplete=True
        return True
    return False


def wanted(family):
    state=ACTIVE.get()
    return state is None or family in state.families


def measurements(net):
    """Bounded process-local generation telemetry; no C, prompts, scope identifiers or compiler verdicts."""
    with CACHE_LOCK:sessions=[dict(row) for row in getattr(net,'_repair_generation_metrics',[])]
    return dict(sessions=sessions,retained=len(sessions),limit=64,
                note='Discovery timings and raw-stage reuse only; not tokens saved or time inside a compiler. First eligible means a filtered candidate, not a submitted compile.')
