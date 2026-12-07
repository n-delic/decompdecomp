"""Destination-judged trials of one cross-game stage, run several at a time.

The same-code and same-name stages of a search of other games used to try one candidate at a time, so a machine
with 18 cores compiled on one of them while the similar-code stage after it used them all. Every trial is a compile
and the judge on one destination function; trials on different functions are independent, and the judge already
takes concurrent attempts (agents, autopilot and the donor lanes all record attempts at once). So a stage submits
each trial here with the function it judges: trials on one function stay in order (a match ends the rest, which then
see it is no longer open), trials on different functions run `width` at a time. Width 1 runs each trial inline,
exactly as before, which is what automatic passes keep.
"""
from __future__ import annotations

import json
import queue
import threading
import time
import urllib.request
from collections import defaultdict
from pathlib import Path

_COUNTS = threading.Lock()


def count(job, **deltas):
    """Add to a job's counters; trials running at once would otherwise lose increments."""
    if job is None:
        return
    with _COUNTS:
        for name, delta in deltas.items():
            setattr(job, name, getattr(job, name, 0) + delta)


def set_active(job, key, **info):
    """Record or update an in-flight trial on `job` for live UI cards."""
    if job is None:
        return
    with _COUNTS:
        active = getattr(job, '_active_trials', None)
        if active is None:
            active = job._active_trials = {}
        entry = active.get(key)
        if entry is None:
            entry = {'started': time.monotonic()}
            active[key] = entry
        entry.update(info)


def clear_active(job, key):
    if job is None:
        return
    with _COUNTS:
        active = getattr(job, '_active_trials', None)
        if active is not None:
            active.pop(key, None)


def active_snapshot(job, limit: int = 24) -> list[dict]:
    if job is None:
        return []
    now = time.monotonic()
    with _COUNTS:
        active = getattr(job, '_active_trials', None) or {}
        items = list(active.values())[:limit]
    return [{
        'game': item.get('game', ''),
        'function': item.get('function', ''),
        'donor': item.get('donor', ''),
        'donor_game': item.get('donor_game', ''),
        'seconds': round(max(0.0, now - item.get('started', now)), 1),
    } for item in items]


def width(job):
    """How many trials a stage runs at once: only a search the user started fans out (its CPU settings), never an
    automatic pass, whose budget and share of the machine stay as they were."""
    if job is None or not getattr(job, 'cross_exhaustive', False):
        return 1
    from .. import compiler
    from . import similar_phase, workers
    compile_limit = compiler.concurrency_limit()
    # Fanout runs in Python threads inside one interpreter, so oversubscribing 4x compile_limit
    # (e.g. 68+ threads) thrashes the GIL and starves trials past their 120s claim timeout.
    default_workers = min(32, max(workers.WORKERS, compile_limit))
    return max(1, similar_phase.donor_width(job, 1 << 30, default_workers, default_workers))


class Fanout:
    def __init__(self, job, *, purpose, project='', size=None):
        self.job = job
        self.width = width(job) if size is None else max(1, size)
        if job is not None:
            job.cross_width = self.width
        self.matched = 0
        self.finished = 0  # trials that have run to the end (matched or not)
        self._lock = threading.Lock()
        self._destinations = defaultdict(threading.Lock)
        self._error = None
        self._pool = None
        self._outstanding = 0
        self._idle = threading.Condition(self._lock)
        if self.width > 1:
            from .purpose_work import Executor
            stop = getattr(job, 'stop', None)
            self._pool = Executor(max_workers=self.width, purpose=purpose, project=project,
                                  stop=stop.set if stop is not None else None)
            # Enough queued to keep every worker busy, without reading every candidate up front.
            self._room = threading.Semaphore(2 * self.width)
            slots = max(self.width, int(getattr(job, 'donor_compile_slots', 0) or 0) or self.width)
            self._compile_gate = threading.BoundedSemaphore(min(256, slots))
            self._writes = queue.Queue()
            self._gateway_ports = set()
            self._writer = threading.Thread(target=self._write_loop, name='cross-game-db-writer', daemon=True)
            self._writer.start()
        else:
            self._compile_gate = None
            self._writes = None
            self._gateway_ports = set()
            self._writer = None

    def record_attempt(self, store, attempt_row, miss_row=None):
        """Queue a cross_game_attempts (and optional twin_misses) write so compile workers never block on SQLite."""
        if self._writes is None:
            self._flush_batch(store, [(attempt_row, miss_row)])
            return
        self._writes.put((store, attempt_row, miss_row))

    @staticmethod
    def _gateway_port(store):
        db_path = getattr(store, 'path', None)
        if not db_path:
            return None
        path = Path(db_path)
        for parent in (path.parent, path.parent.parent):
            port_file = parent / 'mcp-gateway.port'
            if port_file.is_file():
                try:
                    return int(port_file.read_text().strip())
                except (OSError, ValueError):
                    return None
        return None

    @classmethod
    def _flush_batch(cls, store, items):
        port = cls._gateway_port(store)
        if port:
            payload = json.dumps({
                'db_path': str(store.path),
                'attempts': [list(attempt) for attempt, _ in items],
                'misses': [list(miss) for _, miss in items if miss is not None],
            }).encode()
            req = urllib.request.Request(
                f'http://127.0.0.1:{port}/internal/db-write',
                data=payload,
                headers={'Content-Type': 'application/json'},
                method='POST',
            )
            try:
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    if resp.status in (200, 202):
                        return
            except OSError:
                pass
        with store.tx() as db:
            db.executemany(
                "INSERT INTO cross_game_attempts(project_id,function_id,source_project_id,"
                "source_function_id,outcome,reason,created_at) VALUES(?,?,?,?,?,?,?)",
                [attempt for attempt, _ in items])
            misses = [miss for _, miss in items if miss is not None]
            if misses:
                db.executemany(
                    "INSERT OR REPLACE INTO twin_misses(function_id,source_hash,project_id,at,why) "
                    "VALUES(?,?,?,?,?)", misses)

    def _write_loop(self):
        while True:
            item = self._writes.get()
            if item is None:
                self._writes.task_done()
                return
            batches = defaultdict(list)
            count_items = 0
            while True:
                store, attempt_row, miss_row = item
                batches[store].append((attempt_row, miss_row))
                count_items += 1
                if count_items >= 64:
                    break
                try:
                    nxt = self._writes.get_nowait()
                except queue.Empty:
                    break
                if nxt is None:
                    self._writes.put(None)
                    self._writes.task_done()
                    break
                item = nxt
            try:
                for store, rows in batches.items():
                    port = self._gateway_port(store)
                    if port:
                        self._gateway_ports.add(port)
                    self._flush_batch(store, rows)
            except BaseException as error:
                with self._lock:
                    self._error = self._error or error
            finally:
                for _ in range(count_items):
                    self._writes.task_done()

    def stopped(self):
        stop = getattr(self.job, 'stop', None)
        return (stop is not None and stop.is_set()) or self._error is not None

    def _add(self, matched):
        if matched:
            with self._lock:
                self.matched += int(matched)

    def submit(self, destination, trial, *, meta=None):
        """Run `trial()` (it returns how many functions it matched) for the function `destination`."""
        if self._pool is None:
            if meta:
                set_active(self.job, destination, **meta)
            try:
                self._add(trial())
            finally:
                clear_active(self.job, destination)
                self.finished += 1
            return
        while not self._room.acquire(timeout=.1):
            if self.stopped():
                return
        if self.stopped():
            self._room.release()
            return
        # The stage's "the user is waiting" flag is per thread (maintenance.foreground); its compile session is not
        # passed on, since a session is one thread's batch.
        from . import maintenance
        foreground = getattr(maintenance._local, 'foreground', None)

        def run():
            try:
                if self.stopped():
                    return
                with self._lock:
                    order = self._destinations[destination]
                with order, maintenance.foreground(foreground):
                    from .. import compiler
                    if meta:
                        set_active(self.job, destination, **meta)
                    try:
                        with compiler.throughput_slots(True, self._compile_gate):
                            self._add(trial())
                    finally:
                        clear_active(self.job, destination)
                        with self._lock:
                            self.finished += 1
            except BaseException as error:  # raised to the stage by close(), as an inline trial would be
                with self._lock:
                    self._error = self._error or error

        def done(_future):  # also when Stop cancelled it before it ran
            self._room.release()
            with self._idle:
                self._outstanding -= 1
                self._idle.notify_all()
        with self._idle:
            self._outstanding += 1
        try:
            future = self._pool.submit(run)
        except RuntimeError:  # the pool was shut down by Stop
            done(None)
            return
        future.add_done_callback(done)

    def _flush_gateways(self):
        for port in list(self._gateway_ports):
            req = urllib.request.Request(f'http://127.0.0.1:{port}/internal/db-flush', data=b'', method='POST')
            try:
                with urllib.request.urlopen(req, timeout=10.0):
                    pass
            except OSError:
                pass

    def drain(self):
        """Wait until every trial submitted so far has finished (before a step that changes the functions)."""
        with self._idle:
            while self._outstanding:
                self._idle.wait(.1)
        if self._writes is not None:
            self._writes.join()
        self._flush_gateways()

    def _stop_writer(self):
        if self._writes is not None and self._writer is not None:
            self._writes.put(None)
            self._writer.join()
            self._writer = None
            self._writes = None
        self._flush_gateways()

    def close(self):
        """Wait for every submitted trial; the matches they made. Raises the first trial's error."""
        if self._pool is not None:
            self._pool.shutdown(wait=True)
            self._pool = None
        self._stop_writer()
        if self._error is not None:
            raise self._error
        return self.matched

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        if kind is None:
            self.close()
        else:
            if self._pool is not None:
                self._pool.shutdown(wait=True)
                self._pool = None
            self._stop_writer()
        return False
