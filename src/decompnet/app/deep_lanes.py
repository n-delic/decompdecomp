"""A deep pass's function turns in child processes, each with its own engine and its own interpreter.

One interpreter judged every candidate of a whole deep pass: about 9.5 ms of Python each, so a pass topped out near
a hundred candidates a second however many compile slots or threads it had, with most of the machine idle. Each
lane here is a child process that opens the same project database (like the permuter worker) and runs the ordinary
`deep_permuter.run` for one function at a time: the same search, judge, linker and history, in parallel.

The pass keeps everything else: which function comes next, its records and progress, Stop. Over a private pipe the
child sends its log lines, progress, compile counters and the result; the parent sends the turn and, when asked,
a cancel. A child that can't start or stops makes the pass run that turn in the app as before.

When the pass's searches run in Rust (`rust_permuter`'s shared `deep-lanes` process), the Python left per function is light:
applying a winning compiler setting, set-asides, claims, the twin trial's exact-pair judge, the fingerprint checks and the
baseline and draft passes. One child per lane then only multiplied interpreters (each with its own engine, caches and Rust
lane process) that mostly waited. With Stage a2 (`DECOMP_DIRECT_RUST_LANES`, default `on`), a coordinated `Lanes` runs
those turns directly on the pass's worker threads in-process — reusing the app's already-loaded `RomNetwork` and its shared
`rust-deep-lanes` `LaneServer`, spawning zero `py-deep-lanes` child processes. Setting `DECOMP_DIRECT_RUST_LANES=off` keeps
ONE `py-deep-lanes --coordinator` child that runs up to `count` turns at once on its own threads. A pass whose searches stay
in Python (no gateway engine, imported builds, a gateway too old to rank) keeps a child per lane: there the interpreter is
the bottleneck.
"""
from __future__ import annotations

import itertools
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from concurrent.futures import Future
from pathlib import Path

from ..hostenv import NO_WINDOW
from ..network import NetworkError
from . import deep_memory, deep_throughput, process_names

log = logging.getLogger('decompdecomp')
METRIC_SECONDS = .5  # how often a child reports its compile counters (the pass's live rates)
PROGRESS_SECONDS = .25
IDLE_SECONDS = 60  # a lane with no turn for this long is closed (Lanes.trim); one starts again on demand  # the most often a turn's progress crosses to the app
COUNTERS = ('considered', 'generated', 'invocations', 'requests', 'execute', 'queue', 'setup', 'generation',
            'proposal_generation', 'cleanup_generation', 'local_generation', 'link', 'history_write',
            'history_transactions', 'history_statements', *deep_throughput.PIPELINE_COUNTERS)


def enabled():
    """Off with DECOMP_DEEP_LANES=0: every turn then runs in the app's own interpreter, as before."""
    return os.environ.get('DECOMP_DEEP_LANES', '1') != '0'


def direct_rust_lanes_enabled():
    """Run Rust-eligible coordinated turns directly in-process against the app's shared `rust-deep-lanes` process,
    retiring the duplicate `py-deep-lanes --coordinator` child (~6.4 GB RSS).
    Off with DECOMP_DIRECT_RUST_LANES=0|off|false|no (keeps the coordinator child)."""
    return os.environ.get('DECOMP_DIRECT_RUST_LANES', 'on').strip().lower() not in ('0', 'off', 'false', 'no')


def uncoordinated_reason(net, slug, *, rank_candidates=False, all_repairs=False):
    """Why one coordinator child cannot serve every lane of this pass, as a sentence, or '' when it can: its searches run in the
    Rust lane process (a gateway with `deep-lanes`, the library's engine, nothing in the function's mode that keeps it in
    Python). Off with DECOMP_DEEP_COORDINATOR=0 (a child per lane, as before)."""
    if os.environ.get('DECOMP_DEEP_COORDINATOR', '1').strip().lower() in ('0', 'off', 'false', 'no'):
        return 'DECOMP_DEEP_COORDINATOR=0'
    try:
        from . import native_library, rust_permuter
        if not rust_permuter.lanes_enabled():
            return 'DECOMP_RUST_LANES is off'
        if not rust_permuter.wants(net, slug, rank_candidates=rank_candidates, all_repairs=all_repairs):
            return rust_permuter.why_python(net, slug, rank_candidates=rank_candidates, all_repairs=all_repairs) or 'the Rust search would not take it'
        if not rust_permuter._lanes_supported(rust_permuter.program()):
            return 'this gateway did not answer `deep-lanes --help` (it is asked again in a few seconds)'
        if native_library.engine_library() is None:
            return ("the decomp-repair engine library for the pinned release is not installed: "
                    f"{rust_permuter.missing_library_reason(native_library)}")
        return ''
    except Exception as error:  # (whatever cannot be told: a child per lane is always correct)
        log.debug('Could not tell whether the deep lanes can share one process', exc_info=True)
        return f'it could not be told ({error})'


def coordinated(net, slug, *, rank_candidates=False, all_repairs=False):
    """Whether one coordinator child can serve every lane of this pass (see `uncoordinated_reason`)."""
    return not uncoordinated_reason(net, slug, rank_candidates=rank_candidates, all_repairs=all_repairs)


class Unavailable(Exception):
    """The lane could not take the turn: the caller runs it in this process."""


class LaneFailure(Exception):
    """What a lane's child raised: its type's name and its frames, written as crash reports write them (no paths). The
    app raises the turn's error from it, so a report says what failed in the child, not only that a lane failed."""

    def __init__(self, remote_type, message, frames=()):
        super().__init__(message)
        self.remote_type, self.remote_frames = remote_type, list(frames)


def failure_frames(error):
    from .error_reports import _frames
    return _frames(error.__traceback__)[-20:]


class Lane:
    def __init__(self, net, *, background, shared_slots=None, coordinator=False, slug=None):
        home = str(net.workspace)
        log_path = Path(home) / '.decomp' / 'logs' / 'deep-lanes.log'
        log_path.parent.mkdir(parents=True, exist_ok=True)
        argv = [process_names.python('deep-lanes', slug), '-m', 'decompnet.app.deep_lanes', '--child', net.store.path, home]
        if coordinator:
            argv.append('--coordinator')
        if background:
            argv.append('--background')
        broker_spec = shared_slots.broker_spec() if hasattr(shared_slots, 'broker_spec') else None
        from . import proposal_zygote
        zygote = proposal_zygote.address()  # the lanes' proposal workers fork from the app's one warm zygote
        child_env = dict(os.environ, **{proposal_zygote.ENV: zygote}) if zygote else None
        if broker_spec is not None:
            host, port, token, group_name, group_limit = broker_spec
            argv.extend(['--slots-broker', f'{host}:{port}', '--slots-group', group_name,
                         '--slots-group-limit', str(group_limit)])
            child_env = dict(child_env or os.environ, DECOMP_SLOTS_BROKER_TOKEN=token)
            pipe_shared_slots = None
        else:
            if shared_slots is not None:
                argv.append('--shared-compiles')
            pipe_shared_slots = shared_slots
        with log_path.open('ab') as errors:
            # Buffered: unbuffered, reading lines made a system call per byte, and that one reader thread used more
            # of the app's processor than everything else together on a pass with 288 search threads.
            self.process = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors,
                                            env=child_env, creationflags=NO_WINDOW)
        deep_memory.watch(self.process)
        self.messages = queue.Queue()  # (messages for no subscribed turn)
        self.turns = {}  # ident -> the queue of that turn's messages (a coordinator runs several turns at once)
        self.lock = threading.Lock()
        self.shared_slots = pipe_shared_slots
        self.retiring = False
        self.reader = threading.Thread(target=self._read, daemon=True, name='deep-lane-output')
        self.reader.start()

    def _read(self):
        leases = {}
        try:
            for line in self.process.stdout:
                try:
                    message = json.loads(line)
                except ValueError:
                    continue
                kind = message.get('kind')
                if kind == 'compile-request':
                    key = message['lease']
                    ticket = leases[key] = self.shared_slots.request()
                    ticket.add_done_callback(lambda done, key=key: self._grant(key, done))
                elif kind == 'compile-release':
                    self.shared_slots.finish(leases.pop(message['lease']))
                else:
                    with self.lock:
                        target = self.turns.get(message.get('ident'), self.messages)
                    target.put(message)
        finally:
            with self.lock:
                targets = [self.messages, *self.turns.values()]
            for target in targets:
                target.put(None)
            if leases:
                # The child may have disappeared while waiting or owning a permit.
                self.process.wait()
                for ticket in leases.values():
                    self.shared_slots.finish(ticket)

    def _grant(self, key, ticket):
        if not ticket.cancelled():
            try:
                self.send({'action': 'compile-grant', 'lease': key})
            except Unavailable:
                pass  # The reader returns the permit when the child exits.

    def alive(self):
        return self.process.poll() is None

    def subscribe(self, ident):
        """The queue this turn's messages arrive on (None once the child has gone)."""
        target = queue.Queue()
        with self.lock:
            self.turns[ident] = target
        if not self.reader.is_alive():
            target.put(None)
        return target

    def unsubscribe(self, ident):
        with self.lock:
            self.turns.pop(ident, None)

    def active(self):
        with self.lock:
            return len(self.turns)

    def send(self, message):
        try:
            with self.lock:
                self.process.stdin.write((json.dumps(message) + '\n').encode())
                self.process.stdin.flush()
        except (OSError, ValueError) as error:
            raise Unavailable() from error

    def close(self):
        try:
            self.send({'action': 'shutdown'})
            self.process.stdin.close()
        except (Unavailable, OSError):
            pass
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.reader.join()


class RemoteSlots:
    """A lane's compiler threads borrow permits from the app over the existing pipe."""

    def __init__(self, emit):
        self.emit = emit
        self.ident = itertools.count()
        self.pending = {}
        self.lock = threading.Lock()

    def request(self):
        ticket = Future()
        with self.lock:
            key = next(self.ident)
            self.pending[key] = ticket
        ticket.key = key
        self.emit({'kind': 'compile-request', 'lease': key})
        return ticket

    def grant(self, key):
        with self.lock:
            if ticket := self.pending.get(key):
                ticket.set_result(None)

    def finish(self, ticket):
        with self.lock:
            del self.pending[ticket.key]
        self.emit({'kind': 'compile-release', 'lease': ticket.key})


class _DirectLog:
    """Per-turn log adapter for direct in-process coordinated turns: isolates per-turn attributes (such as
    `maximum_seconds` or a fallback `compile_pool`) while forwarding lines, progress, cancellation and metrics
    directly to the sweep without a JSON pipe."""

    def __init__(self, target, compile_pool, sweep_owns_completion):
        self._target = target
        self.compile_pool = compile_pool
        self.sweep_owns_completion = sweep_owns_completion
        self._progress = getattr(target, 'progress', None)
        self._refresh = getattr(target, 'refresh_metrics', None)

    def __call__(self, line):
        self._target(str(line))

    def progress(self, value):
        self._target.check_cancel()
        if self._progress is not None:
            self._progress(value)

    def check_cancel(self):
        self._target.check_cancel()

    def refresh_metrics(self):
        if self._refresh is not None:
            self._refresh()


class Lanes:
    """Up to `count` children, started as turns need them; each runs one turn at a time."""

    def __init__(self, net, count, slots, *, maximum=False, shared_slots=None, coordinated=False, direct=None, slug=None):
        self.net, self.count, self.maximum = net, max(1, count), maximum
        # One child for every lane (see the module's docstring): `started` then counts that one process, and `turns`
        # holds a permit per running turn so the coordinator runs at most `count` at once, as the lanes did.
        # When `direct` is on (Stage a2, default for coordinated Rust-eligible passes), turns run directly in-process
        # on the caller's worker threads against the app's shared `rust-deep-lanes` process, spawning zero children.
        self.coordinated, self.slug = coordinated, slug
        self.direct = bool(coordinated and (direct_rust_lanes_enabled() if direct is None else direct))
        self.coordinator = None
        self.retired = []
        self.turns = threading.BoundedSemaphore(self.count)
        # Each lane's share of the machine: compiles mostly wait on the compiler, so about two in flight per core
        # keep every core busy. An equal slice of a large configured slot count (256 over 24 lanes) gave each lane
        # 10 compile threads and as many helper processes, hundreds in all on 18 cores, mostly idle.
        # (Measured with two per core and a lookahead of two to four: the slots were 15% busy, the lanes waiting
        # on each other's candidates; four per core lets a lane's window reach eight.)
        share = max(4, -(-4 * (os.cpu_count() or 1) // self.count))
        # The per-process count sizes queues and threads. The app's gate limits actual concurrent compiles.
        self.slots = max(2, min(256, share, slots // self.count if slots else share))
        self.shared_slots = shared_slots
        if shared_slots is not None:
            self.slots = min(self.slots, shared_slots.limit)
        self.idle = queue.Queue()
        self.started = 0
        self.lock = threading.Lock()
        self.failed = False
        self.ident = 0

    def _start(self):
        return Lane(self.net, background=not self.maximum, shared_slots=self.shared_slots,
                    coordinator=self.coordinated, slug=self.slug)

    def _coordinator(self, check):
        """The shared child, started (or started again after it ended) on demand, once a turn's permit is free."""
        while not self.turns.acquire(timeout=.1):
            check()
        try:
            with self.lock:
                lane = self.coordinator
                if lane is not None and not lane.alive():
                    self.coordinator, lane = None, None
                    self.started -= 1
                if lane is None:
                    if self.failed:
                        raise Unavailable()
                    try:
                        lane = self.coordinator = self._start()
                    except OSError as error:
                        self.failed = True
                        raise Unavailable() from error
                    self.started += 1
                lane.idle_since = None
                return lane
        except BaseException:
            self.turns.release()
            raise

    def _give_back(self, lane, keep):
        """A coordinated turn has ended. A turn that would not stop retires its child: new turns start a fresh one, and the
        old one is closed (ending the stuck turn) once its other turns have finished."""
        self.turns.release()
        close = []
        with self.lock:
            if not keep and lane is self.coordinator:
                self.coordinator = None
                self.started -= 1
                if lane.alive():
                    self.retired.append(lane)
                else:
                    close.append(lane)
            elif lane is self.coordinator and lane.active() == 0:
                lane.idle_since = time.monotonic()
            for old in list(self.retired):
                if old.active() == 0 or not old.alive():
                    self.retired.remove(old)
                    close.append(old)
        for old in close:
            old.close()

    def _take(self, check):
        while True:
            try:
                lane = self.idle.get_nowait()
            except queue.Empty:
                lane = None
            if lane is not None:
                if lane.alive():
                    return lane
                with self.lock:
                    self.started -= 1
                continue
            with self.lock:
                start = not self.failed and self.started < self.count
                if start:
                    self.started += 1
            if start:
                try:
                    return self._start()
                except OSError as error:
                    with self.lock:
                        self.started -= 1
                        self.failed = True
                    raise Unavailable() from error
            if self.failed:
                raise Unavailable()
            check()
            try:
                lane = self.idle.get(timeout=.1)
            except queue.Empty:
                continue
            if lane.alive():
                return lane
            with self.lock:
                self.started -= 1

    def search(self, slug, name, minutes, variants, function_log, **options):
        """deep_permuter.run(...) for one function in a lane; raises Unavailable when no lane can take it."""
        return self._request(function_log, action='search', slug=slug, name=name, minutes=minutes,
                             variants=variants,
                             sweep_owns_completion=getattr(function_log, 'sweep_owns_completion', False), **options)

    def donors(self, slug, function_ids, function_log, *, imported_since=None):
        return self._request(function_log, action='donors', slug=slug, function_ids=function_ids,
                             imported_since=imported_since)

    def _run_direct(self, function_log, **payload):
        """Run a Rust-eligible coordinated turn directly in-process, reusing the app's RomNetwork and shared
        `rust-deep-lanes` LaneServer without spawning a `py-deep-lanes --coordinator` child process."""
        while not self.turns.acquire(timeout=.1):
            function_log.check_cancel()
        try:
            action = payload.get('action')
            if action == 'search':
                from . import deep_permuter
                from .deep_sweep import looking
                turn_log = _DirectLog(function_log, getattr(function_log, 'compile_pool', None),
                                      bool(payload.get('sweep_owns_completion', False)))
                options = {key: payload[key] for key in (
                    'compiler_profiles', 'threads_per_function', 'expanded_budget',
                    'rank_candidates', 'all_repairs', 'repair_preview',
                ) if key in payload}
                with looking(self.net):
                    return deep_permuter.run(self.net, payload['slug'], payload['name'],
                                             payload['minutes'], payload['variants'], turn_log, **options)
            if action == 'donors':
                from .similar_phase import search_partition
                stop = threading.Event()
                progress = getattr(function_log, 'progress', None)

                def report(value):
                    try:
                        function_log.check_cancel()
                    except BaseException:
                        stop.set()
                        raise
                    if progress is not None:
                        progress(value)

                return search_partition(self.net, payload['slug'], payload['function_ids'], stop, report,
                                        imported_since=payload.get('imported_since'))
            raise RuntimeError(f'Unknown deep lane action: {action}')
        finally:
            if refresh := getattr(function_log, 'refresh_metrics', None):
                refresh()
            self.turns.release()

    def _request(self, function_log, **payload):
        function_log.check_cancel()
        if self.direct:
            return self._run_direct(function_log, **payload)
        if self.failed:
            raise Unavailable()
        lane = (self._coordinator if self.coordinated else self._take)(function_log.check_cancel)
        with self.lock:
            self.ident += 1
            ident = self.ident
        messages = lane.subscribe(ident) if hasattr(lane, 'subscribe') else lane.messages
        pool = getattr(function_log, 'compile_pool', None)
        metrics = getattr(pool, 'metrics', None)
        keep = False
        try:
            lane.send({'ident': ident, 'slots': self.slots, 'maximum': self.maximum, **payload})
            cancelled = None
            deadline = None
            while True:
                try:
                    message = messages.get(timeout=.1)
                except queue.Empty:
                    message = False
                if message is None:
                    if cancelled is not None:
                        raise cancelled
                    raise Unavailable()
                if message is False:
                    if cancelled is None:
                        try:
                            function_log.check_cancel()
                        except BaseException as error:
                            cancelled = error
                            deadline = time.monotonic() + 30
                            lane.send({'action': 'cancel', 'ident': ident})
                    elif time.monotonic() > deadline:
                        raise cancelled  # the child is stuck: the lane is closed below
                    continue
                if message.get('ident') != ident:
                    continue
                kind = message.get('kind')
                if kind in ('line', 'progress'):
                    try:
                        if kind == 'line':
                            function_log(message['line'])
                        elif (progress := getattr(function_log, 'progress', None)) is not None:
                            progress(message['value'])
                    except BaseException as error:  # (a stop surfacing here: let the child end its turn)
                        if cancelled is None:
                            cancelled = error
                            deadline = time.monotonic() + 30
                            lane.send({'action': 'cancel', 'ident': ident})
                elif kind == 'metrics':
                    if metrics is not None:
                        for key, value in message['values'].items():
                            metrics.add(key, value)
                        metrics.set_remote(ident, message.get('live'))
                        if refresh := getattr(function_log, 'refresh_metrics', None):
                            refresh()
                elif kind == 'reply':
                    keep = True
                    if cancelled is not None:
                        raise cancelled
                    if 'error' in message:
                        if message.get('type') == 'NetworkError':
                            raise NetworkError(message['error'])
                        # The child's type and frames go with it (an error report showed only this RuntimeError).
                        raise RuntimeError(message['error']) from LaneFailure(
                            message.get('type') or 'Exception', message['error'], message.get('trace') or ())
                    return message['result']
        finally:
            if metrics is not None:
                metrics.set_remote(ident, None)
                if refresh := getattr(function_log, 'refresh_metrics', None):
                    refresh()
            if hasattr(lane, 'unsubscribe'):
                lane.unsubscribe(ident)
            if self.coordinated:
                self._give_back(lane, keep)
            elif keep and lane.alive():
                lane.idle_since = time.monotonic()
                self.idle.put(lane)
            else:
                with self.lock:
                    self.started -= 1
                lane.close()
                self._recover()

    def _recover(self):
        """A lane closed mid-turn (stuck after a Stop, then killed) left its trial in a project's file: put it back
        (trial_journal). The lane has exited by now, so its notes are a dead process's."""
        forks = getattr(self.net, 'forks', None)
        if forks is not None and hasattr(forks, 'recover_trials'):
            forks.recover_trials()

    def trim(self, idle_seconds=IDLE_SECONDS):
        """Close the lanes that have waited for a turn longer than `idle_seconds`, with their proposal workers.

        A looping pass that waits for scored C or host claims, or runs fewer turns than it has lanes near its end, kept
        every idle lane alive, each with its proposal worker processes: about 70 idle processes in one app. A closed
        lane is started again when a turn needs it."""
        if self.direct:
            return
        now = time.monotonic()
        if self.coordinated:
            with self.lock:
                lane = self.coordinator
                idle = lane is not None and (not lane.alive() or (lane.active() == 0 and lane.idle_since is not None
                                                                  and now - lane.idle_since >= idle_seconds))
                if idle:
                    self.coordinator = None
                    self.started -= 1
                retired = list(self.retired) if idle_seconds == 0 else []
                for old in retired:
                    self.retired.remove(old)
            for old in ([lane] if idle else []) + retired:
                old.close()
            return
        kept = []
        while True:
            try:
                lane = self.idle.get_nowait()
            except queue.Empty:
                break
            if lane.alive() and now - getattr(lane, 'idle_since', now) < idle_seconds:
                kept.append(lane)
                continue
            with self.lock:
                self.started -= 1
            lane.close()
        for lane in kept:
            self.idle.put(lane)

    def close(self):
        self.trim(0)
        self._recover()  # (trim closed the lanes: what they left mid-trial goes back)


class _Cancelled(Exception):
    pass


def _parse_child_flag(args, flag):
    try:
        index = args.index(flag)
    except ValueError:
        return None
    return args[index + 1] if index + 1 < len(args) else None


def child(db_path, workspace, background, shared_compiles=False, coordinator=False, *,
          slots_broker=None, slots_group=None, slots_group_limit=None):
    """Own one engine; run the turns the pass sends, one at a time (a coordinator: each on its own thread, side by side).
    stdout carries only JSON lines."""
    from .. import compile_slots_client, compiler
    from . import deep_compilation, deep_permuter
    from .deep_sweep import Sweeps
    from .engine import RomNetwork
    if background:
        from .workers import started_priority
        started_priority()
    logging.basicConfig(level=logging.WARNING, stream=sys.stderr)
    from .. import thread_cpu
    # Where a lane's CPU goes (logs/thread-cpu-lane-<pid>.log; `python -m decompnet.thread_cpu` adds the lanes up). The
    # lanes are the heaviest Python of a deep search, and the only helper the report did not name.
    sampler = thread_cpu.start_worker('lane')
    out = sys.stdout
    sys.stdout = sys.stderr  # nothing printed may corrupt the messages
    net = RomNetwork(db_path, Path(workspace))
    from .permuter_worker import follow_symbol_edits
    follow_symbol_edits(net)  # (a rename in the app drops only the app's symbol table: this lane's follows the database)
    net.deep_sweeps = Sweeps(net, None)  # (recording only: the pass itself stays in the app)
    net.progress.passive = True  # the app keeps the saved tree in sync (Progress.sync)
    output = threading.Lock()
    pools = {}
    free_pools = {}  # (slots, maximum) -> pools no turn is using (a coordinator gives each running turn its own)
    pools_lock = threading.Lock()
    cancels = {}

    def emit(message):
        data = json.dumps(message, default=str) + '\n'
        with output:
            out.write(data)
            out.flush()

    shared_slots = None
    if slots_broker:
        host, _, port_text = slots_broker.rpartition(':')
        token = os.environ.get('DECOMP_SLOTS_BROKER_TOKEN', '')
        try:
            port = int(port_text)
            shared_slots = compile_slots_client.BrokerSlots(host, port, token,
                                                            group=slots_group, limit=slots_group_limit)
            compiler.attach_slot_broker(host, port, token)
        except Exception:
            log.warning('Could not connect to Rust compile-slot broker at %s', slots_broker, exc_info=True)
            shared_slots = RemoteSlots(emit) if shared_compiles else None
    elif shared_compiles:
        shared_slots = RemoteSlots(emit)

    def pool_for(slots, maximum):
        """A compile pool of the lane's size for one turn: a lane's own, and in a coordinator one per running turn, so each
        turn's counters (sent as differences) and compile threads are its own as when every lane was a process."""
        key = (slots, maximum)
        with pools_lock:
            if free_pools.get(key):
                return free_pools[key].pop()
            # In-thread compiles: this process is a lane of its own, so a child per compile thread
            # (compile_worker.py, for the app's one interpreter) would only add a process and a round trip.
            pool = deep_compilation.Pool(slots, maximum=maximum, remote=False)
            pool.shared_slots = shared_slots
            pools[id(pool)] = pool
            return pool

    def pool_done(pool, slots, maximum):
        with pools_lock:
            free_pools.setdefault((slots, maximum), []).append(pool)

    def run(message):
        from .deep_throughput import LIVE_WORKER_COUNTERS, RANK_COUNTERS
        ident = message['ident']
        stop = cancels[ident]
        pool = pool_for(message['slots'], message['maximum'])
        try:
            turn(message, ident, stop, pool, LIVE_WORKER_COUNTERS, RANK_COUNTERS)
        finally:
            pool_done(pool, message['slots'], message['maximum'])

    def turn(message, ident, stop, pool, LIVE_WORKER_COUNTERS, RANK_COUNTERS):
        sent = pool.metrics.counts()
        finished = threading.Event()
        latest = {'sent': 0.0, 'value': None}

        def last_progress():
            with output:
                value, latest['value'] = latest['value'], None
            if value is not None:
                emit({'kind': 'progress', 'ident': ident, 'value': value})

        def counters():
            nonlocal sent
            current = pool.metrics.counts()
            delta = {key: current.get(key, 0) - sent.get(key, 0) for key in (*COUNTERS, *RANK_COUNTERS)
                     if current.get(key, 0) != sent.get(key, 0)}
            live = {key: current.get(key, 0) for key in LIVE_WORKER_COUNTERS}
            live_changed = any(value != sent.get(key, 0) for key, value in live.items())
            sent = current
            if delta or live_changed:
                emit({'kind': 'metrics', 'ident': ident, 'values': delta, 'live': live})

        def report():
            while not finished.wait(METRIC_SECONDS):
                counters()
        reporter = threading.Thread(target=report, daemon=True, name='deep-lane-metrics')
        reporter.start()

        class Log:
            compile_pool = pool
            sweep_owns_completion = message.get('sweep_owns_completion', False)

            def __call__(self, line):
                emit({'kind': 'line', 'ident': ident, 'line': str(line)})

            def progress(self, value):
                self.check_cancel()  # (as the app's job log does: searches report often, so they stop promptly)
                # At most a few a second: a search reports after nearly every candidate, and every report crosses
                # the pipe and the app's interpreter. The last one is always sent before the reply.
                now = time.monotonic()
                with output:
                    latest['value'] = value
                    if now - latest['sent'] < PROGRESS_SECONDS:
                        return
                    latest['sent'], latest['value'] = now, None
                emit({'kind': 'progress', 'ident': ident, 'value': value})

            def check_cancel(self):
                if stop.is_set():
                    raise _Cancelled('Deep pass stopped')
        try:
            options = {key: message[key] for key in ('compiler_profiles', 'threads_per_function', 'expanded_budget', 'rank_candidates', 'all_repairs', 'repair_preview') if key in message}
            result = deep_permuter.run(net, message['slug'], message['name'], message['minutes'], message['variants'],
                                       Log(), **options)
            finished.set()
            reporter.join()
            counters()
            last_progress()
            emit({'kind': 'reply', 'ident': ident, 'result': result})
        except BaseException as error:
            finished.set()
            reporter.join()
            counters()
            last_progress()
            if not isinstance(error, (_Cancelled, NetworkError)):
                log.exception('Deep lane turn failed')
            emit({'kind': 'reply', 'ident': ident, 'error': str(error) or type(error).__name__,
                  'type': 'NetworkError' if isinstance(error, NetworkError) else type(error).__name__,
                  'trace': failure_frames(error)})
            if not isinstance(error, Exception):
                raise
        finally:
            cancels.pop(ident, None)

    def run_donors(message):
        from .similar_phase import search_partition
        ident = message['ident']
        stop = cancels[ident]
        try:
            def report(value):
                emit({'kind': 'progress', 'ident': ident, 'value': value})
            result = search_partition(net, message['slug'], message['function_ids'], stop, report,
                                      imported_since=message.get('imported_since'))
            emit({'kind': 'reply', 'ident': ident, 'result': result})
        except Exception as error:
            log.exception('Cross-game search lane failed')
            emit({'kind': 'reply', 'ident': ident, 'error': str(error),
                  'type': 'NetworkError' if isinstance(error, NetworkError) else type(error).__name__,
                  'trace': failure_frames(error)})
        finally:
            cancels.pop(ident, None)

    requests = queue.Queue()

    def read():
        for line in sys.stdin:
            message = json.loads(line)
            if message.get('action') == 'compile-grant':
                shared_slots.grant(message['lease'])
            elif message.get('action') == 'cancel':
                if stop := cancels.get(message.get('ident')):
                    stop.set()
            else:
                if message.get('action') in ('search', 'donors'):
                    cancels[message['ident']] = threading.Event()
                requests.put(message)
        for stop in list(cancels.values()):
            stop.set()
        requests.put(None)
    threading.Thread(target=read, daemon=True, name='deep-lane-input').start()
    running = []

    def serve(message):
        try:
            (run if message.get('action') == 'search' else run_donors)(message)
        except BaseException:
            os._exit(1)  # (a turn's own failure was already answered; anything past that ends the child, as before)
    try:
        while (message := requests.get()) is not None and message.get('action') != 'shutdown':
            if message.get('action') not in ('search', 'donors'):
                continue
            if coordinator:
                thread = threading.Thread(target=serve, args=(message,), daemon=True, name=f'deep-turn-{message["ident"]}')
                thread.start()
                running[:] = [item for item in running if item.is_alive()] + [thread]
            elif message.get('action') == 'search':
                run(message)
            else:
                run_donors(message)
        for thread in running:
            thread.join()
    finally:
        for stop in list(cancels.values()):
            stop.set()
        for pool in pools.values():
            pool.close()
        if hasattr(shared_slots, 'close'):
            shared_slots.close()
        compiler.detach_slot_broker()
        if sampler is not None:
            sampler.close()  # (os._exit skips atexit: write the last figures now)
        os._exit(0)  # (daemon threads and compiler sessions end with the process)


if __name__ == '__main__' and len(sys.argv) >= 4 and sys.argv[1] == '--child':
    _extra = sys.argv[4:]
    _limit_text = _parse_child_flag(_extra, '--slots-group-limit')
    child(sys.argv[2], sys.argv[3], '--background' in _extra, '--shared-compiles' in _extra,
          '--coordinator' in _extra,
          slots_broker=_parse_child_flag(_extra, '--slots-broker'),
          slots_group=_parse_child_flag(_extra, '--slots-group'),
          slots_group_limit=int(_limit_text) if _limit_text else None)
