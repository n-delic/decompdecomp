"""Bounded shared proposal batches, generated outside the app interpreter."""
import hashlib
import json
import logging
import os
import queue
import signal
import subprocess
import tempfile
import threading
import time
import weakref
from collections import OrderedDict, deque
from concurrent.futures import TimeoutError
from pathlib import Path

from .. import limits
from ..hostenv import NO_WINDOW, stop_process_tree
from ..network import NetworkError
from . import deep_memory, process_names
from .proposal_crashes import Crashes
from .purpose_work import Executor

MAX_CACHE = 32*1024*1024
IDLE_SECONDS = float(os.environ.get('DECOMP_PROPOSAL_IDLE_SECONDS') or 60)  # an idle generator closes after this long
RETRIES = 2  # a request whose worker died is asked again of a fresh one this many times before the pass fails
log = logging.getLogger('decompdecomp')


class WorkerStopped(NetworkError):
    """The generator process ended while a request was in flight (killed, crashed, replaced). Generation is pure, so
    the request may be asked again of a fresh worker. `stage` is the repair it was running, when it said (see
    proposal_crashes.py)."""
    stage = ''


class Worker:
    def __init__(self):
        # where the child writes the repair stage it is running, so a crash can be blamed on one (proposal_crashes.py)
        handle,self.stage_file=tempfile.mkstemp(prefix='decomp-stage-')
        os.close(handle)
        # forked from the warm zygote where there is one (proposal_zygote.py: a started worker spent a second importing)
        from . import proposal_zygote
        self.process = proposal_zygote.spawn({'DECOMP_PROPOSAL_STAGE_FILE':self.stage_file})
        if self.process is None:
            self.process = subprocess.Popen(limits.capped([process_names.python('deep-proposals'),str(Path(__file__).with_name('deep_proposal_worker.py'))],memory=2<<30),
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=NO_WINDOW,
                env={**os.environ,'DECOMP_PROPOSAL_WORKER':'1','DECOMP_PROPOSAL_STAGE_FILE':self.stage_file},
                start_new_session=os.name!='nt')
        deep_memory.watch(self.process)
        self.lines = queue.Queue(maxsize=1)
        self.closed = threading.Event()
        self.errors = deque(maxlen=30)  # the worker's last words, for when it stops unexpectedly
        self.reader = threading.Thread(target=self.read,daemon=True,name='deep-proposal-output')
        self.reader.start()
        threading.Thread(target=self.drain,daemon=True,name='deep-proposal-errors').start()

    def drain(self):
        try:
            for line in self.process.stderr:
                self.errors.append(line.decode(errors='replace').rstrip())
        except (OSError,ValueError):pass

    def how_it_ended(self):
        """`exit status 1` / `killed by signal 9` with the worker's last stderr lines, for the log and the error."""
        try:code=self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:code=None
        if code is None:what='did not exit'
        elif getattr(self.process,'exit_unknown',False):what='ended'  # (forked: the zygote reaped it)
        elif code<0:what=f'killed by signal {-code}'
        else:what=f'exit status {code}'
        last=' | '.join(list(self.errors)[-5:])
        return what+(f'; last output: {last}' if last else '')

    def last_stage(self):
        """The repair stage the child was in when it last said (empty: none, or it ended between stages)."""
        try:return Path(self.stage_file).read_text(errors='replace').strip('\0 \n')
        except OSError:return ''

    def read(self):
        try:
            for line in self.process.stdout:
                while not self.closed.is_set():
                    try:self.lines.put(line,timeout=.05);break
                    except queue.Full:pass
        finally:
            while not self.closed.is_set():
                try:self.lines.put(None,timeout=.05);break
                except queue.Full:pass

    def stopped(self, how):
        error=WorkerStopped(f'Local proposal generator stopped ({how.split(";")[0]}). Retry the repair.')
        error.stage=self.last_stage()
        return error

    def run(self, request, check, handlers=None):
        write_errors = []
        self.input_lock = threading.Lock()

        def send():
            try:
                with self.input_lock:
                    self.process.stdin.write(request+b'\n')
                    self.process.stdin.flush()
            except (OSError, ValueError) as error:
                write_errors.append(error)

        def answer(question):
            """A question the child asked while generating (the project's symbols, original bytes): the reply goes down
            its stdin; a handler that fails answers None, so a heuristic skips what it can't read."""
            handler = (handlers or {}).get(question.get('op'))
            try:
                value = handler(*question.get('args', ())) if handler else None
            except Exception:  # noqa: BLE001 (a missing optional datum is not a failure of the generation)
                value = None
            with self.input_lock:
                self.process.stdin.write(json.dumps({'rpc_result': value}, ensure_ascii=False).encode() + b'\n')
                self.process.stdin.flush()

        # A large request can fill the pipe before a stuck child reads it.
        # Keep checking cancellation during both the send and the response.
        writer = threading.Thread(target=send, daemon=True, name='deep-proposal-input')
        try:
            check()
            writer.start()
            while True:
                check()
                if write_errors:
                    if isinstance(write_errors[0],(BrokenPipeError,ConnectionError)) and not self.closed.is_set():
                        how=self.how_it_ended()  # it ended before reading the request
                        log.warning('Proposal worker %s stopped before reading a request (%s)',self.process.pid,how)
                        raise self.stopped(how)
                    raise write_errors[0]
                try:
                    line = self.lines.get(timeout=.05)
                except queue.Empty:
                    continue
                if line is not None and line.startswith(b'P'):
                    return line.strip()  # a pickled answer to an offloaded call (decompnet.app.offload)
                if line is not None and b'"rpc"' in line[:12] and 'rpc' in (question := json.loads(line)):
                    answer(question['rpc'])
                    continue
                break
            if line is None:
                if self.closed.is_set():raise NetworkError('Local proposal generator stopped. Retry the repair.')
                how=self.how_it_ended()
                log.warning('Proposal worker %s stopped during a request (%s)',self.process.pid,how)
                raise self.stopped(how)
            from .proposal_wire import expand
            result = expand(json.loads(line))
            if 'error' in result:
                raise NetworkError('Local proposal generation failed: '+result['error'])
            from .repair_generation import report_cut_off
            report_cut_off(result.pop('cut_off',None) or ())
            return result
        except BaseException:
            self.close()
            raise
        finally:
            if writer.ident is not None:
                writer.join(timeout=2)

    def close(self):
        if self.closed.is_set():return
        self.closed.set()
        if os.name!='nt' and self.process.poll() is None:
            try:os.killpg(self.process.pid,signal.SIGTERM)
            except ProcessLookupError:pass
            except PermissionError:pass  # (macOS: it exited since poll, a zombie group; stop_process_tree follows)
        stop_process_tree(self.process)
        self.reader.join(timeout=2)
        for stream in (self.process.stdin,self.process.stdout,self.process.stderr):
            try:stream.close()
            except OSError:pass
        try:os.unlink(self.stage_file)
        except OSError:pass


class Pool:
    def __init__(self, count, *, background=False):
        self.count=count
        self.background=background
        self.executor = Executor(max_workers=count, purpose='Repair proposal generation',thread_name_prefix='deep-proposals')
        self.capacity = threading.BoundedSemaphore(count*2)
        self.idle = []  # open workers no request holds: a worker belongs to the pool, not to a thread
        self.workers = []
        self.lock = threading.RLock()
        self.cache = OrderedDict()
        self.sizes = {}
        self.stop = threading.Event()
        self.measured = weakref.WeakSet()
        self.submitted = 0
        self.running = 0
        self.idle_seconds = IDLE_SECONDS
        self.reaper = None

    def work(self, request, check):
        with self.lock:self.running += 1
        try:
            def checkpoint():
                from .purpose_work import checkpoint as check_owner
                check_owner()
                if self.stop.is_set():raise RuntimeError('Proposal generation stopped')
                check()

            def run_python(part):
                crashes = Crashes(part)
                while True:
                    # A worker per *thread* leaked: the executor lends its threads back after a few idle seconds and
                    # borrows others, so every new thread started a process (~50 MB each) and the old ones stayed up
                    # until the pool closed: hundreds of them, tens of GB, in half an hour of a deep search.
                    with self.lock:
                        worker = None
                        while self.idle and worker is None:
                            worker = self.idle.pop()
                            if worker.closed.is_set():worker = None
                    if worker is None:
                        worker = Worker()
                        with self.lock:
                            self.workers = [w for w in self.workers if not w.closed.is_set()]+[worker]
                    try:
                        result = worker.run(crashes.request(),checkpoint)
                    except WorkerStopped as error:  # (run closed it: the next try starts a fresh one)
                        if not crashes.crashed(error):return crashes.empty()
                        log.info('Asking a fresh proposal worker again (%d lost)',crashes.lost)
                        continue
                    with self.lock:
                        if not self.stop.is_set() and not worker.closed.is_set():
                            worker.idle_since=time.monotonic()
                            self.idle.append(worker)
                            self._watch_idle()
                            return result
                    worker.close()
                    return result

            checkpoint()
            from . import rust_generate
            if (routed := rust_generate.route(request, run_python, checkpoint)) is not None:
                return routed
            return run_python(request)
        finally:
            with self.lock:self.running -= 1

    def _watch_idle(self):
        """(Under the lock.) Start the thread that closes generators idle for `idle_seconds`: a lane whose functions go to the Rust
        search asks for none, and each held an interpreter (~50 MB) for the rest of the pass, 74 of them in one N64 pass."""
        if self.reaper is None or not self.reaper.is_alive():
            self.reaper = threading.Thread(target=self._reap, daemon=True, name='deep-proposals-idle')
            self.reaper.start()

    def reap_idle(self, now=None):
        """Close the generators idle for longer than `idle_seconds`; how many are still idle."""
        now = time.monotonic() if now is None else now
        with self.lock:
            expired = [w for w in self.idle if now-getattr(w,'idle_since',now) >= self.idle_seconds]
            self.idle = [w for w in self.idle if w not in expired]
            self.workers = [w for w in self.workers if w not in expired and not w.closed.is_set()]
            left = len(self.idle)
        for worker in expired:worker.close()
        return left

    def _reap(self):
        while not self.stop.wait(max(1.0, self.idle_seconds/4)):
            if not self.reap_idle():
                with self.lock:
                    if not self.idle:self.reaper = None;return

    def _shaped_work(self, request, check):
        """`work`'s result as `result` reads it, shaped before the future completes. Shaping it in the future's done
        callback raced the waiter: `Future.result` wakes the waiting thread before the callbacks run, so `result`
        read a Rust or worker reply that still had only 'candidates' and stopped the deep search with KeyError
        'choices' (a crash report, deep_proposals.result)."""
        result = self.work(request, check)
        if 'candidates' in result:
            records = result.pop('candidates')
            result['choices'] = [c for c, _ in records]
            result['labels'] = {c: f for c, f in records if f}
        return result

    def submit(self, args, kwargs, check):
        if self.background:kwargs = {**kwargs, '_background':True}
        request = json.dumps([args,kwargs],sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()
        key = hashlib.sha256(request).digest()
        with self.lock:future = self.cache.get(key)
        if future is None:
            while not self.capacity.acquire(timeout=.05):check()
            try:
                with self.lock:
                    future = self.cache.get(key)
                    if future is None:
                        if self.stop.is_set():raise RuntimeError('Proposal pool stopped')
                        future = self.executor.submit(self._shaped_work,request,check)
                        self.submitted += 1
                        self.cache[key] = future
                        def finished(value):
                            self.capacity.release()
                            with self.lock:
                                if value.cancelled() or value.exception() is not None:
                                    self.cache.pop(key,None);return
                                result=value.result()
                                size=sum(len(c.encode()) for c in result['choices'])+sum(len(c.encode())+len(f.encode()) for c,f in result['labels'].items())
                                self.sizes[key]=size
                                while len(self.sizes)>16 or sum(self.sizes.values())>MAX_CACHE:
                                    old=next(iter(self.sizes));self.sizes.pop(old);self.cache.pop(old,None)
                        future.add_done_callback(finished)
                    else:self.capacity.release()
            except BaseException:
                self.capacity.release()
                raise
        return future

    def result(self,future,check):
        started=time.monotonic()
        while True:
            check()
            try:result = future.result(timeout=.05);break
            except TimeoutError:pass
        with self.lock:
            fresh = future not in self.measured
            self.measured.add(future)
        if fresh:
            from .. import compile_timing
            for name, value in result.get('timings', {}).items():
                if name in {'proposal_generation', 'cleanup_generation'} and isinstance(value,(int,float)) and value >= 0:
                    compile_timing.add(name,value)
        return list(result['choices']),dict(result['labels']),time.monotonic()-started

    def generate(self,args,kwargs,check):
        return self.result(self.submit(args,kwargs,check),check)

    def stream(self,args,kwargs,check):
        # Split pure generation by stage identity; identical lanes share each shard.
        # Arrival order changes exploration order, never compiler/judge authority.
        started=time.monotonic()
        count=min(4,self.count)
        pending=[self.submit(args,{**kwargs,'_partition':(index,count)},check) for index in range(count)]
        while pending:
            check()
            ready=next((future for future in pending if future.done()),None)
            if ready is None:
                try:pending[0].result(timeout=.05)
                except TimeoutError:pass
                continue
            pending.remove(ready)
            choices,labels,_=self.result(ready,check)
            yield choices,labels,time.monotonic()-started
            started=time.monotonic()

    def close(self):
        self.stop.set()
        self.executor.shutdown(wait=True,cancel_futures=True)
        for worker in self.workers:worker.close()
