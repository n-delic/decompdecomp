"""Keep Python's cyclic garbage collector from eating the app's CPU.

A long-running app holds a heap of a gigabyte or more (project caches, donor sources, parsed databases). With the
default thresholds (700 allocations per young collection) a request thread that builds a big structure triggers
collections all the time, and every full collection walks the whole heap while holding the GIL, so every other
thread stalls with it: a sample of a busy app showed nearly all its CPU in `gc_collect_main`.

Two changes, both safe because the app's long-lived objects are caches and modules, not cycles it expects to free:
- a much larger young-generation threshold, so a request that allocates a lot collects far less often;
- `gc.freeze()` once startup has settled, which moves everything alive then into the permanent generation that
  collections never traverse.
Collections slower than `SLOW_MS` are logged, so a regression shows in decomp.log. `DECOMP_GC=0` turns it all off.
"""
import gc
import logging
import os
import threading
import time

# Keep young-gen collections ~70x rarer than Python's default (700) so busy request threads don't stall,
# while collecting gen2 ~10x more often than (50_000, 20, 50) so cyclic garbage from overnight in-process
# searches doesn't pile up for hours (startup objects are frozen, so gen2 only walks post-startup objects).
THRESHOLDS = (50_000, 10, 10)  # default (700, 10, 10)
FREEZE_AFTER = 45.0  # seconds: caches and modules are loaded by then
SLOW_MS = 150.0

_started: dict[int, float] = {}


def enabled() -> bool:
    return os.environ.get('DECOMP_GC', '1') != '0'


def _watch(log: logging.Logger):
    def callback(phase, info):
        gen = info.get('generation', -1)
        if phase == 'start':
            _started[gen] = time.perf_counter()
            return
        began = _started.pop(gen, None)
        if began is not None and (ms := (time.perf_counter() - began) * 1000) >= SLOW_MS:
            log.info('slow garbage collection: generation %s took %.0f ms, freed %s objects', gen, ms, info.get('collected', 0))
    return callback


def install(log: logging.Logger, *, freeze_after: float = FREEZE_AFTER) -> bool:
    """Apply the thresholds now and freeze the startup heap later; False when switched off."""
    if not enabled():
        return False
    gc.set_threshold(*THRESHOLDS)
    gc.callbacks.append(_watch(log))
    if freeze_after >= 0:
        timer = threading.Timer(freeze_after, freeze, args=(log,))
        timer.daemon = True
        timer.start()
    return True


def freeze(log: logging.Logger):
    gc.collect()  # free what startup left as garbage first, so it isn't frozen in place
    gc.freeze()
    log.info('garbage collector: %s startup objects moved out of its way', gc.get_freeze_count())
