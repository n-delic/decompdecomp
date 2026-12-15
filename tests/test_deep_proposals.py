"""Local repair workers share exact generation inputs, never compiler verdicts or database handles."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from decompnet.app import deep_proposals, draft_repairs


@pytest.fixture(autouse=True)
def _started_workers(monkeypatch):
    """These tests stand in for the started worker (subprocess.Popen): no forked ones (proposal_zygote.py) here."""
    monkeypatch.setenv('DECOMP_PROPOSAL_FORK', '0')
    monkeypatch.delenv('DECOMP_PROPOSAL_ZYGOTE', raising=False)


def request():
    return ('int f(int x) { int y; y=x+1; return y; }','f','mips','',[]),dict(limit=None,header='',tables=[],callees='',entry_scope={})


def test_real_worker_matches_in_process_proposals_and_reuses_process():
    args,kwargs=request()
    labels={};expected=draft_repairs.variants(*args,labels=labels,**kwargs)
    assert expected and labels
    pool=deep_proposals.Pool(2)
    try:
        choices,got,_=pool.generate(args,kwargs,lambda:None)
        assert choices==expected and got==labels
        choices.clear();got.clear()
        again=pool.generate(args,kwargs,lambda:None)
        assert again[0]==expected and again[1]==labels
        assert pool.submitted==1 and len(pool.workers)==1
        worker=pool.workers[0]
        changed=(*args[:1],*args[1:])
        pool.generate(changed,dict(kwargs,header='typedef int new_type;'),lambda:None)
        assert pool.submitted==2 and len(pool.workers)==1
    finally:pool.close()
    assert worker.process.poll() is not None and not worker.reader.is_alive()


def test_parallel_paths_share_one_generation_without_shared_mutation(monkeypatch):
    entered,release=threading.Event(),threading.Event()
    calls=[]
    class Worker:
        closed=threading.Event()
        def run(self,payload,check):
            calls.append(payload);entered.set();assert release.wait(3)
            return {'choices':['candidate'],'labels':{'candidate':'family'}}
        def close(self):pass
    monkeypatch.setattr(deep_proposals,'Worker',Worker)
    pool=deep_proposals.Pool(4)
    args,kwargs=request()
    try:
        with ThreadPoolExecutor(4) as threads:
            futures=[threads.submit(pool.generate,args,kwargs,lambda:None) for _ in range(4)]
            assert entered.wait(2);release.set()
            results=[f.result(3) for f in futures]
        assert len(calls)==1 and pool.submitted==1
        results[0][0].append('other')
        assert results[1][0]==['candidate']
    finally:pool.close()


@pytest.mark.parametrize('request_size', [0, 2 << 20])
def test_worker_is_killed_promptly_on_cancellation(monkeypatch, request_size):
    import json
    import sys
    original=deep_proposals.subprocess.Popen
    def process(*args,**kwargs):
        return original([sys.executable,'-c','import time; time.sleep(30)'],**kwargs)
    monkeypatch.setattr(deep_proposals.subprocess,'Popen',process)
    worker=deep_proposals.Worker()
    count=[0]
    def check():
        count[0]+=1
        if count[0]>2:raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):
        worker.run(json.dumps(request()).encode() + b" " * request_size,check)
    assert worker.process.poll() is not None and not worker.reader.is_alive()


def test_generator_cache_key_covers_header_flags_assembly_and_source(monkeypatch):
    calls=[]
    class Worker:
        closed=threading.Event()
        def run(self,payload,check):calls.append(payload);return {'choices':['x'],'labels':{'x':'f'}}
        def close(self):pass
    monkeypatch.setattr(deep_proposals,'Worker',Worker)
    pool=deep_proposals.Pool(1)
    args,kwargs=request()
    try:
        pool.generate(args,kwargs,lambda:None)
        for index,value in [(0,args[0]+'\n'),(3,'different asm'),(4,['-O2'])]:
            changed=list(args);changed[index]=value
            pool.generate(changed,kwargs,lambda:None)
        pool.generate(args,dict(kwargs,header='int changed;'),lambda:None)
        assert len(calls)==5
    finally:pool.close()


def test_pool_shutdown_cancels_stuck_generation_and_releases_waiter(monkeypatch):
    import sys
    import time
    original=deep_proposals.subprocess.Popen
    def process(*args,**kwargs):return original([sys.executable,'-c','import time; time.sleep(30)'],**kwargs)
    monkeypatch.setattr(deep_proposals.subprocess,'Popen',process)
    pool=deep_proposals.Pool(1)
    args,kwargs=request()
    with ThreadPoolExecutor(1) as callers:
        waiting=callers.submit(pool.generate,args,kwargs,lambda:None)
        for _ in range(100):
            if pool.workers:break
            time.sleep(.01)
        assert pool.workers
        started=time.monotonic();pool.close()
        assert time.monotonic()-started<3
        with pytest.raises(RuntimeError):waiting.result(timeout=1)
    assert all(worker.process.poll() is not None for worker in pool.workers)


def test_completed_proposal_cache_is_size_bounded(monkeypatch):
    monkeypatch.setattr(deep_proposals,'MAX_CACHE',1)
    class Worker:
        closed=threading.Event()
        def run(self,payload,check):return {'choices':['large proposal'],'labels':{'large proposal':'family'}}
        def close(self):pass
    monkeypatch.setattr(deep_proposals,'Worker',Worker)
    pool=deep_proposals.Pool(1)
    try:
        for _ in range(3):
            args,kwargs=request();assert pool.generate(args,kwargs,lambda:None)[0]==['large proposal']
        pool.executor.shutdown(wait=True)
        assert not pool.cache and not pool.sizes
    finally:pool.close()


def test_cached_worker_result_does_not_count_proposal_work_twice(monkeypatch):
    from decompnet import compile_timing
    class Worker:
        closed=threading.Event()
        def run(self,payload,check):
            return {'choices':['c'],'labels':{'c':'family'},'timings':{'proposal_generation':2.5}}
        def close(self):pass
    monkeypatch.setattr(deep_proposals,'Worker',Worker)
    pool=deep_proposals.Pool(1)
    counts=compile_timing.Counts()
    try:
        args,kwargs=request()
        with compile_timing.collect(counts):
            pool.generate(args,kwargs,lambda:None)
            pool.generate(args,kwargs,lambda:None)
        assert counts.values['proposal_generation']==2.5
        assert pool.submitted==1
        # Evict the cached result; newly executed work with the same request counts again.
        pool.cache.clear();pool.sizes.clear()
        with compile_timing.collect(counts):pool.generate(args,kwargs,lambda:None)
        assert counts.values['proposal_generation']==5
    finally:pool.close()


def test_balanced_workers_preserve_candidate_order_and_labels():
    args, kwargs = request()
    labels = {};expected = draft_repairs.variants(*args, labels=labels, **kwargs)
    pool = deep_proposals.Pool(2, background=True)
    try:
        choices, got, _ = pool.generate(args, kwargs, lambda:None)
        assert choices == expected and got == labels
        assert '_background' not in kwargs
    finally:pool.close()


def test_balanced_compile_pool_uses_bounded_background_proposal_workers():
    from decompnet.app.deep_compilation import Pool
    for maximum in (False, True):
        pool = Pool(3, maximum=maximum)
        try:
            proposals = pool.proposal_pool()
            assert proposals is pool.proposal_pool()
            assert proposals.count == 3
            assert proposals.background is not maximum
        finally:pool.close()


@pytest.mark.parametrize('background', [False, True])
def test_worker_applies_background_priority_once_and_keeps_metadata_out_of_repairs(monkeypatch, background):
    import io
    import json
    from types import SimpleNamespace

    from decompnet.app import deep_proposal_worker, workers

    args, kwargs = request();kwargs['_background'] = background
    data = (json.dumps([args, kwargs])+'\n').encode()*2
    output = io.BytesIO();priorities = [];received = []
    monkeypatch.setattr(deep_proposal_worker, 'sys', SimpleNamespace(
        stdin=SimpleNamespace(buffer=io.BytesIO(data)), stdout=SimpleNamespace(buffer=output)))
    monkeypatch.setattr(workers, 'started_priority', lambda:priorities.append(True))
    def variants(*args, **kwargs):
        received.append(kwargs)
        return []
    monkeypatch.setattr(draft_repairs, 'variants', variants)
    deep_proposal_worker.main()
    assert priorities == ([True] if background else [])
    assert len(received) == 2 and all('_background' not in options for options in received)
    assert all('error' not in json.loads(line) for line in output.getvalue().splitlines())


def _kill_when_asked(monkeypatch, deaths):
    """Workers that start a real subprocess which exits (as if killed) after reading the first request, `deaths` times."""
    import sys
    original = deep_proposals.subprocess.Popen
    started = []

    def process(command, **kwargs):
        if len(started) < deaths:
            started.append(1)
            return original([sys.executable, '-c', 'import os,signal,sys; sys.stdin.readline(); '
                             'sys.stderr.write("boom: out of memory\\n"); sys.stderr.flush(); os.kill(os.getpid(), signal.SIGKILL)'], **kwargs)
        return original(command, **kwargs)
    monkeypatch.setattr(deep_proposals.subprocess, 'Popen', process)
    return started


@pytest.mark.skipif(deep_proposals.os.name == 'nt', reason='signals')
def test_a_worker_that_dies_mid_request_says_how_and_the_pool_asks_a_fresh_one(monkeypatch, caplog):
    """A pass failed with 'Local proposal generator stopped' when every worker was replaced at once (tennis, 14:37)."""
    args, kwargs = request()
    expected = draft_repairs.variants(*args, **kwargs)
    started = _kill_when_asked(monkeypatch, deaths=2)
    pool = deep_proposals.Pool(1)
    try:
        with caplog.at_level('INFO', logger='decompdecomp'):
            choices, _, _ = pool.generate(args, kwargs, lambda: None)
    finally:
        pool.close()
    assert choices == expected and len(started) == 2
    text = caplog.text
    assert 'killed by signal 9' in text and 'boom: out of memory' in text and 'Asking a fresh proposal worker again' in text


@pytest.mark.skipif(deep_proposals.os.name == 'nt', reason='signals')
def test_a_request_that_keeps_killing_its_worker_ends_empty_instead_of_failing_the_pass(monkeypatch, caplog):
    """205 of 229 failed passes on one game were 'Local proposal generator stopped (killed by signal N)': a function whose
    workers all died lost every repair it had left. It now gets an empty answer, and the pass goes on."""
    args, kwargs = request()
    started = _kill_when_asked(monkeypatch, deaths=10)
    pool = deep_proposals.Pool(1)
    try:
        with caplog.at_level('INFO', logger='decompdecomp'):
            choices, labels, _ = pool.generate(args, kwargs, lambda: None)
    finally:
        pool.close()
    assert choices == [] and labels == {}
    assert len(started) == deep_proposals.RETRIES + 1  # three workers that died outside any stage
    assert 'its remaining repairs are left for another pass' in caplog.text


def _kill_in_stage(monkeypatch, stage, deaths):
    """Workers that write `stage` where the child marks its running repair, then die, `deaths` times; later ones are real."""
    import sys
    original = deep_proposals.subprocess.Popen
    started = []

    def process(command, **kwargs):
        if len(started) < deaths:
            started.append(1)
            code = ('import os,signal,sys; sys.stdin.readline(); '
                    f'open(os.environ["DECOMP_PROPOSAL_STAGE_FILE"],"w").write({stage!r}); '
                    'os.kill(os.getpid(), signal.SIGKILL)')
            return original([sys.executable, '-c', code], **kwargs)
        return original(command, **kwargs)
    monkeypatch.setattr(deep_proposals.subprocess, 'Popen', process)
    return started


@pytest.mark.skipif(deep_proposals.os.name == 'nt', reason='signals')
def test_a_repair_that_crashes_the_worker_twice_is_skipped_and_the_others_go_on(monkeypatch, caplog):
    from decompnet.app import proposal_crashes
    args, kwargs = request()
    sent = []
    original = deep_proposals.Worker.run
    monkeypatch.setattr(deep_proposals.Worker, 'run',
                        lambda self, payload, check, handlers=None: (sent.append(json.loads(payload)[1]), original(self, payload, check, handlers))[1])
    started = _kill_in_stage(monkeypatch, 'decomprepair.bad_family.variants', deaths=2)
    proposal_crashes.KNOWN.clear()
    pool = deep_proposals.Pool(1)
    try:
        with caplog.at_level('INFO', logger='decompdecomp'):
            choices, _, _ = pool.generate(args, kwargs, lambda: None)
    finally:
        pool.close()
    assert choices and len(started) == 2  # the third worker, which was asked to skip it, answered
    assert 'skip' not in sent[0] and '_skip_stages' not in sent[0] and '_skip_stages' not in sent[1]
    assert sent[-1]['_skip_stages'] == ['decomprepair.bad_family.variants']
    assert 'decomprepair.bad_family.variants crashed the proposal worker twice' in caplog.text
    assert proposal_crashes.KNOWN[args[1]] == {'decomprepair.bad_family.variants'}  # later requests start without it
    proposal_crashes.KNOWN.clear()


def test_the_child_skips_a_stage_it_was_told_to_and_says_which_stage_it_is_in(monkeypatch, tmp_path):
    import os

    from decompnet.app import repair_generation as rg
    marker = tmp_path / 'stage'
    marker.write_bytes(b'')
    monkeypatch.setenv('DECOMP_PROPOSAL_STAGE_FILE', str(marker))
    monkeypatch.setattr(rg, '_MARKER', [])
    seen = []

    def family(source):
        seen.append(marker.read_bytes().strip(b'\0').decode())
        return [source + '!']
    stage = family.__module__ + '.' + family.__qualname__
    assert rg._call(family, 'x') == ['x!'] and seen == [stage]
    assert marker.read_bytes().strip(b'\0') == b''  # left the stage: a crash after it is nobody's
    token = rg.SKIP_STAGES.set(frozenset({stage}))
    try:
        assert rg._call(family, 'x') == [] and len(seen) == 1
    finally:
        rg.SKIP_STAGES.reset(token)
    os.close(rg._MARKER[0])


def test_a_stage_marked_in_memory_is_in_the_file_after_the_child_is_killed(tmp_path):
    """The stage file is a shared mapping, not written with a system call: a SIGKILL (the memory cap) must not lose it."""
    import os
    import signal
    import subprocess
    import sys
    marker = tmp_path / 'stage'
    marker.write_bytes(b'')
    code = ('import os,signal;from decompnet.app import repair_generation as rg;'
            'rg._mark(["outer.stage","inner.stage"]);rg._mark(["outer.stage","inner.stage"]);os.kill(os.getpid(),signal.SIGKILL)')
    done = subprocess.run([sys.executable, '-c', code], env={**os.environ, 'DECOMP_PROPOSAL_STAGE_FILE': str(marker)})
    assert done.returncode == -signal.SIGKILL
    assert marker.read_bytes().strip(b'\0') == b'inner.stage'


def test_crashes_skip_a_stage_only_when_it_is_blamed_twice_and_give_up_empty():
    from decompnet.app import proposal_crashes as pc
    pc.KNOWN.clear()
    request = json.dumps([['src', 'f', 'mips', '', []], {'limit': 3}]).encode()

    def stopped(stage):
        error = deep_proposals.WorkerStopped('Local proposal generator stopped (killed by signal 9). Retry the repair.')
        error.stage = stage
        return error
    crashes = pc.Crashes(request)
    assert crashes.request() == request
    assert crashes.crashed(stopped('a.b')) and crashes.request() == request  # once may be the system's doing
    assert crashes.crashed(stopped('a.b'))
    assert json.loads(crashes.request())[1]['_skip_stages'] == ['a.b']
    assert pc.Crashes(request).skip == {'a.b'}  # the next request for this function
    for _ in range(pc.UNKNOWN_LIMIT - 1):
        assert crashes.crashed(stopped(''))
    assert not crashes.crashed(stopped(''))
    assert crashes.empty()['candidates'] == [] and crashes.empty()['incomplete'] is True
    called = pc.Crashes(json.dumps([[], {'_call': 'batch'}]).encode())
    assert called.empty()['value'] == []
    pc.KNOWN.clear()


@pytest.mark.skipif(deep_proposals.os.name == 'nt', reason='signals')
def test_the_draft_worker_batch_asks_a_fresh_worker_when_the_idle_one_died(monkeypatch):
    import json
    args, kwargs = request()
    started = _kill_when_asked(monkeypatch, deaths=1)
    monkeypatch.setattr(draft_repairs, '_IDLE_WORKERS', [])
    payload = json.dumps([args, kwargs], sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
    result = draft_repairs._worker_batch(payload, lambda: None)
    assert result['candidates'] and len(started) == 1
    for worker in draft_repairs._IDLE_WORKERS:
        worker.close()


def test_the_worker_times_decoding_generation_and_encoding_of_a_request(tmp_path):
    """The proposal worker's own loop was 63% of its CPU in a live run with no breakdown; it now reports one."""
    import json
    import os
    import subprocess
    import sys
    from pathlib import Path
    args, kwargs = request()
    env = {**os.environ, 'DECOMP_HOME': str(tmp_path), 'DECOMP_PROPOSAL_WORKER': '1'}
    script = Path(deep_proposals.__file__).with_name('deep_proposal_worker.py')
    done = subprocess.run([sys.executable, str(script)], input=json.dumps([args, kwargs]).encode() + b'\n', env=env,
                          capture_output=True, timeout=60)
    assert done.returncode == 0 and json.loads(done.stdout)['edits']
    reports = list((tmp_path / '.decomp' / 'logs').glob('thread-cpu-proposal-*.json'))
    if not reports:
        pytest.skip('no per-thread CPU reader on this system')
    counts = json.loads(reports[0].read_text())['counts']
    assert counts['requests'] == 1 and counts['proposal_requests'] == 1 and counts['candidates'] >= 1
    assert counts['request_bytes'] > 0 and counts['result_bytes'] > counts['request_bytes']
    assert all(counts[name] >= 0 for name in ('decode_us', 'generate_us', 'pack_us', 'encode_us', 'write_us'))
    assert counts['generate_us'] > 0


def test_the_stage_mark_reaches_the_parent_through_a_memory_map(tmp_path, monkeypatch):
    """The worker marks twice per stage; a mark is a memory copy (3.6 s of one worker's 28.6 s of CPU were `pwrite`s), and
    the parent still reads the running stage from the file, which is empty again between stages."""
    from decompnet.app import repair_generation
    marker = tmp_path / 'stage'
    marker.write_bytes(b'')
    monkeypatch.setenv('DECOMP_PROPOSAL_STAGE_FILE', str(marker))
    monkeypatch.setattr(repair_generation, '_MARKER', [])
    repair_generation._mark(['pkg.stage_one'])
    assert marker.read_text().strip('\0 \n') == 'pkg.stage_one'
    repair_generation._mark(['pkg.stage_one', 'pkg.inner'])
    assert marker.read_text().strip('\0 \n') == 'pkg.inner'
    repair_generation._mark([])
    assert marker.read_text().strip('\0 \n') == ''
    assert repair_generation._MARKER[1] is not None  # mapped, not written with pwrite


def test_the_stage_mark_falls_back_to_pwrite_when_the_file_cannot_be_mapped(tmp_path, monkeypatch):
    import mmap

    from decompnet.app import repair_generation
    marker = tmp_path / 'stage'
    marker.write_bytes(b'')
    monkeypatch.setenv('DECOMP_PROPOSAL_STAGE_FILE', str(marker))
    monkeypatch.setattr(repair_generation, '_MARKER', [])
    monkeypatch.setattr(mmap, 'mmap', lambda *a, **k: (_ for _ in ()).throw(OSError('no map')))
    repair_generation._mark(['pkg.stage_one'])
    assert marker.read_text().strip('\0 \n') == 'pkg.stage_one'
    assert repair_generation._MARKER[1] is None


def test_a_reply_with_candidates_is_shaped_before_its_waiter_wakes(monkeypatch):
    """A crash report: `result` read a reply that still had only 'candidates' (KeyError 'choices'), because the done
    callback that shaped it runs after `Future.result` has woken the waiter. Here the callback never runs at all."""
    from concurrent.futures import Future

    class Worker:
        closed=threading.Event()
        def run(self,payload,check):return {'candidates':[['c','family'],['d','']]}
        def close(self):pass

    class LateCallbacks(Future):
        def add_done_callback(self, fn):pass  # (the waiter wins the race: the callback hasn't run yet)

    monkeypatch.setattr(deep_proposals,'Worker',Worker)
    pool=deep_proposals.Pool(1)
    submit=pool.executor.submit
    def late(fn,*args):
        done=submit(fn,*args)
        future=LateCallbacks()
        done.add_done_callback(lambda value:future.set_result(value.result()))
        return future
    monkeypatch.setattr(pool.executor,'submit',late)
    try:
        args,kwargs=request()
        choices,labels,_=pool.generate(args,kwargs,lambda:None)
        assert choices==['c','d'] and labels=={'c':'family'}
    finally:pool.close()
