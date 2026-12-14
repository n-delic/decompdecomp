"""A deep pass's turns in child processes: the same errors and results as in the app, lanes reused, fallbacks."""
import json
import sys
import threading
from pathlib import Path

import pytest

from decompnet.app import deep_lanes
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError


class Log:
    compile_pool = None

    def __init__(self):
        self.lines = []

    def __call__(self, line):
        self.lines.append(line)

    def progress(self, value):
        pass

    def check_cancel(self):
        pass


@pytest.fixture
def net(tmp_path):
    net = RomNetwork(str(tmp_path / 'app.db'), Path(tmp_path))
    (tmp_path / 'game.z64').write_bytes(b'\0' * 64)
    cfg = {'kind': 'rom', 'platform': 'n64', 'big_endian': True, 'rom': {'file': 'game.z64', 'sha1': '0' * 40},
           'segments': [], 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}}
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,name,arch,big_endian,root,config) VALUES(1,'game','Game','mips',1,?,?)",
                   (str(tmp_path), json.dumps(cfg)))
    yield net
    net.store.conn.close()


def test_a_childs_error_reaches_the_pass_and_the_lane_is_reused(net):
    lanes = deep_lanes.Lanes(net, 2, 4)
    try:
        for _ in range(2):
            with pytest.raises(NetworkError):
                lanes.search('game', 'no_such_function', 1, 10, Log())  # the child's own validation, as in the app
        assert lanes.started == 1 and lanes.idle.qsize() == 1  # one child, kept for the next turn
    finally:
        lanes.close()


def test_turns_run_side_by_side_in_separate_children(net):
    lanes = deep_lanes.Lanes(net, 2, 4)
    errors = []
    barrier = threading.Barrier(2)

    def turn():
        barrier.wait()
        try:
            lanes.search('game', 'missing', 1, 10, Log())
        except NetworkError as error:
            errors.append(error)
    threads = [threading.Thread(target=turn) for _ in range(2)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        assert len(errors) == 2 and lanes.started <= 2
    finally:
        lanes.close()


def test_a_lane_that_cannot_start_leaves_the_turn_to_the_app(net, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError('no processes left')
    monkeypatch.setattr(deep_lanes, 'Lane', broken)
    lanes = deep_lanes.Lanes(net, 2, 4)
    with pytest.raises(deep_lanes.Unavailable):
        lanes.search('game', 'f', 1, 10, Log())
    with pytest.raises(deep_lanes.Unavailable):
        lanes.search('game', 'f', 1, 10, Log())  # remembered: no second attempt per turn


def test_lanes_are_off_when_disabled(monkeypatch):
    monkeypatch.setenv('DECOMP_DEEP_LANES', '0')
    assert not deep_lanes.enabled()
    monkeypatch.setenv('DECOMP_DEEP_LANES', '1')
    assert deep_lanes.enabled()


def test_each_lane_gets_its_share_of_the_machine(net, monkeypatch):
    monkeypatch.setattr(deep_lanes.os, 'cpu_count', lambda: 18)
    assert deep_lanes.Lanes(net, 24, 256).slots == 4  # not 256 // 24 = 10 compile threads each
    assert deep_lanes.Lanes(net, 4, 256).slots == 18
    assert deep_lanes.Lanes(net, 4, 8).slots == 2  # a smaller configured total still wins


def test_idle_lanes_are_trimmed_and_started_again_on_demand(net):
    """#leak: a looping pass that waited for scored C kept every idle lane, each with its proposal workers (about 70
    idle processes in one app). Lanes idle past the limit close, the count stays bounded, and a new turn starts one."""
    lanes = deep_lanes.Lanes(net, 3, 6)
    barrier = threading.Barrier(3)

    def turn():
        barrier.wait()
        with pytest.raises(NetworkError):
            lanes.search('game', 'no_such_function', 1, 10, Log())

    class Cancelled(Log):
        def check_cancel(self):
            raise KeyboardInterrupt

    try:
        threads = [threading.Thread(target=turn) for _ in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        with pytest.raises((KeyboardInterrupt, NetworkError)):  # a cancelled turn, whatever its lane answered first
            lanes.search('game', 'no_such_function', 1, 10, Cancelled())
        assert lanes.started <= 3
        children = []
        while not lanes.idle.empty():
            children.append(lanes.idle.get_nowait())
        for lane in children:
            lanes.idle.put(lane)
        lanes.trim()  # (just used: kept)
        assert lanes.idle.qsize() == len(children)
        lanes.trim(0)
        assert lanes.started == 0 and lanes.idle.qsize() == 0
        assert all(lane.process.poll() is not None for lane in children)  # the children (and their workers) ended
        with pytest.raises(NetworkError):  # started again when a turn needs one
            lanes.search('game', 'no_such_function', 1, 10, Log())
        assert lanes.started == 1
    finally:
        lanes.close()
    assert lanes.started == 0


@pytest.mark.parametrize('disconnect', [False, True])
def test_remote_metrics_are_forwarded_and_gauges_clear_when_turn_ends(net, monkeypatch, disconnect):
    from queue import Queue
    from types import SimpleNamespace

    from decompnet.app.deep_throughput import Metrics

    metrics = Metrics()
    snapshots = []
    log = Log()
    log.compile_pool = SimpleNamespace(metrics=metrics)
    log.refresh_metrics = lambda: snapshots.append(metrics.snapshot())

    class Lane:
        def __init__(self):
            self.messages = Queue()

        def send(self, request):
            ident = request['ident']
            self.messages.put({'ident': ident, 'kind': 'metrics', 'live': {'executing': 2, 'waiting_search': 1},
                               'values': {'rank_literals_cpu_ns': 1_000_000, 'rank_batches': 1}})
            self.messages.put(None if disconnect else {'ident': ident, 'kind': 'reply', 'result': {}})

        def alive(self):
            return True

        def close(self):
            pass

    lanes = deep_lanes.Lanes(net, 2, 4)
    monkeypatch.setattr(lanes, '_take', lambda _: Lane())
    if disconnect:
        with pytest.raises(deep_lanes.Unavailable):
            lanes.search('game', 'f', 1, 10, log)
    else:
        assert lanes.search('game', 'f', 1, 10, log) == {}
    assert [v['active_compiles'] for v in snapshots] == [2, 0]
    assert [v['compiler_waiting_search'] for v in snapshots] == [1, 0]
    assert [v['rank_literals_cpu_seconds'] for v in snapshots] == [.001, .001]


def test_lanes_share_four_compile_slots_per_core_unless_a_number_is_set(net, monkeypatch):
    monkeypatch.setattr(deep_lanes.os, 'cpu_count', lambda: 18)
    assert deep_lanes.Lanes(net, 12, 0, maximum=True).slots == 6  # automatic: the lane window can reach its depth
    assert deep_lanes.Lanes(net, 27, 0, maximum=True).slots == 4
    assert deep_lanes.Lanes(net, 12, 24, maximum=True).slots == 2  # a number the user chose is split between lanes


def test_worker_processes_share_one_permit_and_a_dead_lane_returns_it(net, monkeypatch):
    from decompnet.compile_admission import Admission

    # Exercise the real lane pipes and the child's compiler admission without needing a compiler.
    worker = """
import json
import sys
import sys
import threading

from decompnet import compiler
from decompnet.app.deep_lanes import RemoteSlots

def emit(message):
    print(json.dumps(message), flush=True)

slots = RemoteSlots(emit)
finish = threading.Event()

def compile():
    with compiler.shared_slots(slots), compiler._slot():
        emit({'kind': 'admitted'})
        finish.wait()

thread = threading.Thread(target=compile)
thread.start()
for line in sys.stdin:
    message = json.loads(line)
    if message['action'] == 'compile-grant':
        slots.grant(message['lease'])
    elif message['action'] == 'shutdown':
        finish.set()
        break
thread.join()
"""
    spawn = deep_lanes.subprocess.Popen

    def launch(argv, **kwargs):
        return spawn([argv[0], '-c', worker], **kwargs)

    monkeypatch.setattr(deep_lanes.subprocess, 'Popen', launch)
    gate = Admission(4)
    group = gate.group(1)
    lanes = deep_lanes.Lanes(net, 4, 1, shared_slots=group)
    assert lanes.slots == 1
    first = lanes._take(lambda: None)
    try:
        assert first.messages.get(timeout=10)['kind'] == 'admitted'
        second = lanes._take(lambda: None)
        try:
            with pytest.raises(deep_lanes.queue.Empty):
                second.messages.get(timeout=.15)
            assert group.active == 1
            first.process.kill()
            assert second.messages.get(timeout=10)['kind'] == 'admitted'
            assert group.active == 1
        finally:
            second.close()
    finally:
        first.close()
    with gate.condition:
        assert group.active == gate.active == 0


def test_a_coordinator_serves_every_lane_from_one_child(net, monkeypatch):
    """Rust-searched passes with DECOMP_DIRECT_RUST_LANES=off: one Python child runs all lanes' turns side by side."""
    monkeypatch.setenv('DECOMP_DIRECT_RUST_LANES', 'off')
    lanes = deep_lanes.Lanes(net, 3, 6, coordinated=True, slug='game')
    assert not lanes.direct
    errors = []
    barrier = threading.Barrier(3)

    def turn():
        barrier.wait()
        try:
            lanes.search('game', 'no_such_function', 1, 10, Log())
        except NetworkError as error:
            errors.append(error)
    threads = [threading.Thread(target=turn) for _ in range(3)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(60)
        assert len(errors) == 3 and lanes.started == 1
        child = lanes.coordinator
        assert child is not None and child.alive() and child.active() == 0
        lanes.trim()  # (just used: kept)
        assert lanes.coordinator is child
        lanes.trim(0)
        assert lanes.started == 0 and child.process.poll() is not None
        with pytest.raises(NetworkError):  # started again when a turn needs it
            lanes.search('game', 'no_such_function', 1, 10, Log())
        assert lanes.started == 1 and lanes.coordinator is not child
    finally:
        lanes.close()
    assert lanes.started == 0


def test_a_coordinator_that_cannot_start_leaves_the_turn_to_the_app(net, monkeypatch):
    monkeypatch.setenv('DECOMP_DIRECT_RUST_LANES', 'off')
    def broken(*args, **kwargs):
        raise OSError('no processes left')
    monkeypatch.setattr(deep_lanes, 'Lane', broken)
    lanes = deep_lanes.Lanes(net, 2, 4, coordinated=True)
    assert not lanes.direct
    with pytest.raises(deep_lanes.Unavailable):
        lanes.search('game', 'f', 1, 10, Log())
    with pytest.raises(deep_lanes.Unavailable):
        lanes.search('game', 'f', 1, 10, Log())
    assert lanes.started == 0


def test_python_searched_passes_keep_a_child_per_lane(net, monkeypatch):
    monkeypatch.setenv('DECOMP_DEEP_COORDINATOR', '0')
    assert not deep_lanes.coordinated(net, 'game')
    monkeypatch.delenv('DECOMP_DEEP_COORDINATOR')
    from decompnet.app import rust_permuter
    monkeypatch.setattr(rust_permuter, 'wants', lambda *a, **k: False)
    assert not deep_lanes.coordinated(net, 'game')
    monkeypatch.setattr(rust_permuter, 'wants', lambda *a, **k: True)
    monkeypatch.setattr(rust_permuter, 'program', lambda: 'gateway')
    monkeypatch.setattr(rust_permuter, '_lanes_supported', lambda exe: True)
    from decompnet.app import native_library
    monkeypatch.setattr(native_library, 'engine_library', lambda: Path('lib'))
    assert deep_lanes.coordinated(net, 'game')
    monkeypatch.setattr(native_library, 'engine_library', lambda: None)
    assert not deep_lanes.coordinated(net, 'game')


def test_a_per_lane_pass_says_why_it_is_not_coordinated(net, monkeypatch):
    from decompnet.app import native_library, rust_permuter
    monkeypatch.setattr(rust_permuter, 'wants', lambda *a, **k: True)
    monkeypatch.setattr(rust_permuter, 'program', lambda: 'gateway')
    monkeypatch.setattr(native_library, 'engine_library', lambda: Path('lib'))
    monkeypatch.setattr(rust_permuter, '_lanes_supported', lambda exe: False)
    assert 'deep-lanes' in deep_lanes.uncoordinated_reason(net, 'game')
    monkeypatch.setattr(rust_permuter, '_lanes_supported', lambda exe: True)
    monkeypatch.setattr(native_library, 'engine_library', lambda: None)
    assert 'library' in deep_lanes.uncoordinated_reason(net, 'game')
    monkeypatch.setattr(native_library, 'engine_library', lambda: Path('lib'))
    assert deep_lanes.uncoordinated_reason(net, 'game') == ''


def test_direct_rust_lanes_enabled_flag(monkeypatch):
    monkeypatch.delenv('DECOMP_DIRECT_RUST_LANES', raising=False)
    assert deep_lanes.direct_rust_lanes_enabled()
    for value in ('0', 'off', 'false', 'no', 'OFF', ' False '):
        monkeypatch.setenv('DECOMP_DIRECT_RUST_LANES', value)
        assert not deep_lanes.direct_rust_lanes_enabled()
    for value in ('1', 'on', 'true', 'yes'):
        monkeypatch.setenv('DECOMP_DIRECT_RUST_LANES', value)
        assert deep_lanes.direct_rust_lanes_enabled()


def test_direct_rust_lanes_run_in_process_without_spawning_child(net, monkeypatch):
    """Stage a2: coordinated Rust-eligible Lanes runs turns directly in-process without spawning py-deep-lanes."""
    from decompnet.app import deep_permuter

    monkeypatch.delenv('DECOMP_DIRECT_RUST_LANES', raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError('py-deep-lanes subprocess must not be spawned in direct mode')

    monkeypatch.setattr(deep_lanes, 'Lane', forbidden)
    monkeypatch.setattr(deep_lanes.subprocess, 'Popen', forbidden)

    calls = []
    barrier = threading.Barrier(3)

    def fake_run(call_net, slug, name, minutes, variants, log, **options):
        assert call_net is net
        assert net.progress.viewing  # looking(net) avoids saved-folder syncs, matching Progress.passive in the child
        log(f'running {name}')
        log.progress({'phase': 'searching', 'tested': 5})
        barrier.wait(timeout=10)
        calls.append((slug, name, minutes, variants, options, log.sweep_owns_completion))
        return {'function': name, 'matched': False, 'tested': 5, 'best_score': 10}

    monkeypatch.setattr(deep_permuter, 'run', fake_run)
    lanes = deep_lanes.Lanes(net, 3, 6, coordinated=True, slug='game')
    assert lanes.direct
    results = []
    progress_events = []
    logs = []

    def worker(idx):
        turn_log = Log()
        turn_log.sweep_owns_completion = True
        turn_log.progress = lambda value: progress_events.append((idx, value))
        result = lanes.search('game', f'fn_{idx}', 2, 50, turn_log, all_repairs=True, expanded_budget=True)
        results.append(result)
        logs.append(turn_log.lines)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(3)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        assert len(results) == 3
        assert len(calls) == 3
        assert all(opts == {'all_repairs': True, 'expanded_budget': True} and owns for *_, opts, owns in calls)
        assert len(progress_events) == 3
        assert all(lines == [f'running fn_{i}'] or len(lines) == 1 for i, lines in enumerate(logs))
        assert lanes.started == 0 and lanes.coordinator is None
        lanes.trim()
        lanes.trim(0)
        assert lanes.started == 0
    finally:
        lanes.close()
    assert lanes.started == 0


def test_uncoordinated_lanes_keep_per_lane_children_even_with_direct_enabled(net, monkeypatch):
    monkeypatch.setenv('DECOMP_DIRECT_RUST_LANES', 'on')
    lanes = deep_lanes.Lanes(net, 2, 4, coordinated=False, slug='game')
    assert not lanes.direct
    try:
        with pytest.raises(NetworkError):
            lanes.search('game', 'no_such_function', 1, 10, Log())
        assert lanes.started == 1
    finally:
        lanes.close()


def test_direct_rust_lanes_cancellation_and_metrics_reporting(net, monkeypatch):
    """Cancellation (before start, while waiting on a permit, and during progress) and metrics refresh work in direct mode."""
    from types import SimpleNamespace

    from decompnet.app import deep_permuter
    from decompnet.app.deep_throughput import Metrics

    monkeypatch.delenv('DECOMP_DIRECT_RUST_LANES', raising=False)
    monkeypatch.setattr(deep_lanes, 'Lane', lambda *a, **k: (_ for _ in ()).throw(AssertionError('no child')))

    metrics = Metrics()
    refreshes = []

    class Cancelled(Exception):
        pass

    # 1. Pre-turn cancellation stops before entering deep_permuter.run.
    entered = []
    monkeypatch.setattr(deep_permuter, 'run', lambda *a, **k: entered.append(a))
    lanes = deep_lanes.Lanes(net, 1, 2, coordinated=True, slug='game')

    class StopImmediately(Log):
        def check_cancel(self):
            raise Cancelled('stopped')

    with pytest.raises(Cancelled):
        lanes.search('game', 'f', 1, 10, StopImmediately())
    assert entered == []

    # 2. Mid-turn metrics updates + refresh_metrics on completion and mid-turn cancellation on progress.
    started = threading.Event()
    release = threading.Event()

    def slow_run(call_net, slug, name, minutes, variants, log, **options):
        assert log.compile_pool.metrics is metrics
        metrics.add('considered', 7)
        metrics.add('invocations', 3)
        started.set()
        log.progress({'phase': 'searching', 'tested': 7})
        release.wait(timeout=10)
        return {'matched': False, 'tested': 7}

    monkeypatch.setattr(deep_permuter, 'run', slow_run)
    turn_log = Log()
    turn_log.compile_pool = SimpleNamespace(metrics=metrics)
    turn_log.refresh_metrics = lambda: refreshes.append(metrics.snapshot())

    holder_result = []
    holder = threading.Thread(target=lambda: holder_result.append(lanes.search('game', 'f1', 1, 10, turn_log)))
    holder.start()
    assert started.wait(timeout=10)

    # Second turn waiting for the single permit cancels promptly via check_cancel.
    wait_calls = 0

    class CancelWhileWaiting(Log):
        def check_cancel(self):
            nonlocal wait_calls
            wait_calls += 1
            if wait_calls >= 2:
                raise Cancelled('cancelled while waiting')

    with pytest.raises(Cancelled, match='cancelled while waiting'):
        lanes.search('game', 'f2', 1, 10, CancelWhileWaiting())

    release.set()
    holder.join(timeout=10)
    assert holder_result == [{'matched': False, 'tested': 7}]
    assert len(refreshes) == 1
    assert refreshes[0]['pool_compiler_invocations'] == 3

    # 3. Cancellation raised inside progress() stops the turn and still refreshes metrics in finally.
    def cancel_on_progress_run(call_net, slug, name, minutes, variants, log, **options):
        log.progress({'phase': 'searching', 'tested': 1})
        return {'matched': False, 'tested': 1}

    monkeypatch.setattr(deep_permuter, 'run', cancel_on_progress_run)
    stop_flag = {'cancelled': False}

    class CancelDuringProgress(Log):
        compile_pool = SimpleNamespace(metrics=metrics)
        refresh_metrics = staticmethod(lambda: refreshes.append(metrics.snapshot()))

        def check_cancel(self):
            if stop_flag['cancelled']:
                raise Cancelled('mid-turn cancel')

        def progress(self, value):
            stop_flag['cancelled'] = True
            self.check_cancel()

    with pytest.raises(Cancelled, match='mid-turn cancel'):
        lanes.search('game', 'f3', 1, 10, CancelDuringProgress())
    assert len(refreshes) == 2
    lanes.close()


def test_deep_sweep_uses_direct_rust_lanes_by_default_and_respects_opt_out(net, monkeypatch):
    """End-to-end through Sweeps.run: coordinated Rust-eligible passes run directly without spawning py-deep-lanes."""
    from decompnet.app import deep_permuter, deep_sweep
    from decompnet.app.deep_sweep import Sweeps
    from decompnet.app.support import Jobs

    with net.store.tx() as db:
        for i in range(2):
            db.execute(
                "INSERT INTO functions(project_id,name,status,size,vram,best_source,best_score) "
                "VALUES(1,?,'open',16,?,?,50)",
                (f'fn_{i}', 0x80001000 + i * 32, f'int fn_{i}(void) {{ return 1; }}'),
            )

    sweeps = Sweeps(net, Jobs())
    net.deep_sweeps = sweeps
    monkeypatch.setattr(deep_sweep, 'POLL_SECONDS', 0)
    monkeypatch.setattr(deep_lanes, 'uncoordinated_reason', lambda *a, **k: '')
    monkeypatch.setattr(deep_lanes, 'Lane', lambda *a, **k: (_ for _ in ()).throw(AssertionError('no child')))

    ran = []

    def fake_run(call_net, slug, name, minutes, variants, log, **options):
        assert call_net is net
        assert net.progress.viewing
        ran.append(name)
        return {'function': name, 'matched': False, 'tested': 4, 'best_score': 50}

    monkeypatch.setattr(deep_permuter, 'run', fake_run)
    monkeypatch.setenv('DECOMP_DEEP_LANES', '1')
    monkeypatch.delenv('DECOMP_DIRECT_RUST_LANES', raising=False)

    log = Log()
    result = sweeps.run('game', 1, 10, log, threads=2, loop=False)
    assert sorted(ran) == ['fn_0', 'fn_1']
    assert result['functions_tested'] == 2
    assert any('run directly in the app' in line for line in log.lines)

    # With DECOMP_DIRECT_RUST_LANES=off, Lanes is constructed with direct=False (coordinator child mode).
    monkeypatch.setenv('DECOMP_DIRECT_RUST_LANES', 'off')
    seen_lanes = []
    real_lanes = deep_lanes.Lanes

    def capture_lanes(*args, **kwargs):
        instance = real_lanes(*args, **kwargs)
        seen_lanes.append(instance)
        return instance

    monkeypatch.setattr(deep_lanes, 'Lanes', capture_lanes)
    # Mark functions pending again and abort inside Lane so we confirm it tried to spawn the coordinator child.
    with net.store.tx() as db:
        db.execute("DELETE FROM deep_permutation_passes")
    monkeypatch.setattr(deep_lanes, 'Lane', lambda *a, **k: (_ for _ in ()).throw(OSError('child requested')))
    log_off = Log()
    sweeps.run('game', 1, 10, log_off, threads=2, loop=False)
    assert len(seen_lanes) == 1
    assert seen_lanes[0].coordinated and not seen_lanes[0].direct
    assert any('share one Python coordinator process' in line for line in log_off.lines)


def test_a_childs_unexpected_error_keeps_its_type_and_frames_for_a_crash_report(net):
    # An error report showed only "RuntimeError" from _request: the child's type and where it failed were lost.
    import logging
    import queue

    from decompnet.app import error_reports

    class Fake:
        messages = queue.Queue()

        def alive(self):
            return True

        def send(self, message):
            if message.get('action') == 'search':
                self.messages.put({'kind': 'reply', 'ident': message['ident'], 'error': 'boom', 'type': 'KeyError',
                                   'trace': ['decompnet/app/deep_permuter.py:12 in run']})

    lanes = deep_lanes.Lanes(net, 1, 4)
    lanes._take = lambda check: Fake()
    with pytest.raises(RuntimeError) as caught:
        lanes.search('game', 'f', 1, 10, Log())
    cause = caught.value.__cause__
    assert isinstance(cause, deep_lanes.LaneFailure) and cause.remote_type == 'KeyError'
    try:
        raise caught.value
    except RuntimeError:
        record = logging.LogRecord('decompdecomp', logging.ERROR, __file__, 1, 'Deep search failed for %s', ('f',),
                                   sys.exc_info())
    trace = error_reports.report(record)['trace']
    assert 'caused by KeyError: boom' in trace and trace.endswith('decompnet/app/deep_permuter.py:12 in run')


def test_a_lane_sends_its_errors_frames():
    try:
        raise KeyError('x')
    except KeyError as error:
        frames = deep_lanes.failure_frames(error)
    assert frames and 'test_deep_lanes.py' in frames[-1] and '/' not in frames[-1].split(':')[0]
