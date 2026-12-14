"""The shared Rust lane process (`deep-lanes`, gateway/src/deep_lanes.rs): Rust searches and frontier picks without a process each."""
import queue
import sqlite3
import threading
import time
from pathlib import Path

import pytest

from decompnet.app import rust_permuter, search_frontier

GATEWAY = Path(__file__).resolve().parents[1] / 'gateway' / 'target' / 'debug' / 'decomp-mcp-gateway'
BASE = "int f(int a) {\n    int x;\n    x = a + 1;\n    g(x);\n    h(a);\n    return x;\n}"
TARGET = "int f(int a) {\n    int x;\n    g(x);\n    x = a + 1;\n    h(a);\n    return x;\n}"


@pytest.fixture
def gateway(monkeypatch):
    if not GATEWAY.is_file() or not rust_permuter._lanes_supported(GATEWAY):
        pytest.skip('the gateway with deep-lanes is not built (cargo build in gateway/)')
    monkeypatch.setattr(rust_permuter, '_SERVER', {})
    yield GATEWAY
    rust_permuter.close_lane_server()


def _project(tmp_path):
    db = tmp_path / 'project.sqlite3'
    with sqlite3.connect(db) as conn:
        conn.execute('CREATE TABLE functions (id INTEGER PRIMARY KEY, name TEXT, status TEXT, best_score INTEGER, best_source TEXT)')
        conn.execute("INSERT INTO functions VALUES (1, 'f', 'open', 9, ?)", (BASE,))
    target = tmp_path / 'target.c'
    target.write_text(TARGET)
    return str(db), str(target)


def _args(db, target, minutes='1', delay='0'):
    return ['--project-db', db, '--function', '1', '--minutes', minutes, '--max-variants', '50', '--profile', '1',
            '--judge-target', target, '--judge-delay-ms', delay]


def _drain(turn, timeout=20):
    events, deadline = [], time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            event = turn.events.get(timeout=.1)
        except queue.Empty:
            continue
        if event is None:
            return events
        events.append(event)
    raise AssertionError(f'the turn did not end: {events}')


def test_one_lane_process_runs_parallel_searches_and_answers_frontier_picks(gateway, tmp_path):
    db, target = _project(tmp_path)
    server = rust_permuter.lane_server(gateway)
    assert server is rust_permuter.lane_server(gateway)  # one per process, reused
    turns = [server.turn(_args(db, target)) for _ in range(3)]
    for turn in turns:
        events = _drain(turn)
        assert events[0]['type'] == 'start'
        assert [e for e in events if e['type'] == 'done'][0]['reason'] == 'match'
        assert turn.wait() == 0
    assert server.frontier({'op': 'select_frontier', 'width': 2, 'nodes': []}) == []
    assert server.process.poll() is None


def test_stop_ends_one_turn_and_leaves_the_others(gateway, tmp_path):
    db, target = _project(tmp_path)
    server = rust_permuter.lane_server(gateway)
    slow = server.turn(_args(db, target, minutes='5', delay='400'))
    time.sleep(.3)
    asked = time.monotonic()
    slow.end()
    assert slow.ended.is_set() and time.monotonic() - asked < 5
    events = _drain(slow, timeout=1)
    assert any(e['type'] == 'done' and e['reason'] == 'stopped' for e in events)
    assert [e for e in _drain(server.turn(_args(db, target))) if e['type'] == 'done'][0]['reason'] == 'match'


def test_a_dead_lane_process_ends_its_turns_and_the_next_search_starts_a_new_one(gateway, tmp_path):
    db, target = _project(tmp_path)
    server = rust_permuter.lane_server(gateway)
    turn = server.turn(_args(db, target, minutes='5', delay='400'))
    server.process.kill()
    _drain(turn, timeout=5)  # ends: the caller reports "stopped unexpectedly" and searches in Python
    assert turn.ended.is_set()
    deadline = time.monotonic() + 5
    while server.alive() and time.monotonic() < deadline:
        time.sleep(.05)
    fresh = rust_permuter.lane_server(gateway)
    assert fresh is not server and fresh.alive()


def test_searches_get_their_own_process_without_lanes(monkeypatch, tmp_path):
    started = []

    class Child:
        def __init__(self, command, environment):
            started.append(command)
    monkeypatch.setattr(rust_permuter, '_Child', Child)
    monkeypatch.setenv('DECOMP_RUST_LANES', 'off')
    assert rust_permuter.lane_server(GATEWAY) is None
    rust_permuter._start(GATEWAY, ['gw', 'deep-permute', '--x'], {})
    assert started == [['gw', 'deep-permute', '--x']]
    monkeypatch.delenv('DECOMP_RUST_LANES')
    monkeypatch.setattr(rust_permuter, '_lanes_supported', lambda exe: False)  # an older gateway
    assert rust_permuter.lane_server(GATEWAY) is None


def test_the_python_frontier_asks_the_lane_process_before_starting_deep_frontier(monkeypatch):
    asked = []
    monkeypatch.setattr(search_frontier.mcp_gateway, 'program', lambda: GATEWAY)
    monkeypatch.setattr(rust_permuter, 'frontier', lambda request: asked.append(request) or [0])
    monkeypatch.setattr(search_frontier.subprocess, 'run', lambda *a, **k: pytest.fail('started deep-frontier'))
    rows = [(' ', 'addiu $sp, $sp, -0x20', 'addiu $sp, $sp, -0x20'), ('r', 'addu $a0, $t0, $t1', 'addu $a1, $t0, $t1')]
    frontier = search_frontier.Frontier()
    frontier.offer('only', 4, rows, arch='mips', baseline=rows, baseline_score=4)
    assert asked and asked[0]['op'] == 'select_frontier'
    assert [n['source'] for n in frontier.nodes] == ['only']


def test_parallel_turns_use_in_process_host_judge_without_spawning_judge_subprocesses(gateway, tmp_path):
    """Multiple concurrent turns in deep-lanes route judge calls back to LaneServer's lazy per-turn worker thread."""
    import json

    assert rust_permuter._host_judge_supported(gateway)
    db, _ = _project(tmp_path)
    server = rust_permuter.lane_server(gateway)
    target_lines = TARGET.split('\n')
    calls = []

    def make_judge(tag):
        def judge(source, family=None):
            calls.append((tag, family))
            src_lines = source.split('\n')
            longest = max(len(src_lines), len(target_lines))
            diff = sum(1 for i in range(longest)
                       if (src_lines[i] if i < len(src_lines) else None) != (target_lines[i] if i < len(target_lines) else None))
            return {'score': diff * 10, 'matched': diff == 0}
        return judge

    # Bogus --judge-argv proves deep-lanes never spawns a py-deep-judge subprocess when host_judge is enabled.
    args = ['--project-db', db, '--function', '1', '--minutes', '1', '--max-variants', '50', '--profile', '1',
            '--workers', '2', '--judge-argv', json.dumps(['/nonexistent/py-deep-judge'])]
    turns = [server.turn(args, judge=lambda i=i: make_judge(i)) for i in range(3)]
    # Frontier requests keep working concurrently while host-judged turns are in flight (no deadlock).
    assert server.frontier({'op': 'select_frontier', 'width': 2, 'nodes': []}) == []
    for turn in turns:
        events = _drain(turn)
        assert [e for e in events if e['type'] == 'done'][0]['reason'] == 'match'
        assert turn.wait() == 0
    assert {tag for tag, _ in calls} == {0, 1, 2}
    assert any(family for _, family in calls)


def test_host_judge_fatal_ends_only_that_turn_and_records_parity_dispatch(gateway, tmp_path):
    db, _ = _project(tmp_path)
    server = rust_permuter.lane_server(gateway)
    args = ['--project-db', db, '--function', '1', '--minutes', '1', '--max-variants', '50', '--profile', '1', '--workers', '1']

    def fatal_judge():
        def judge(source, family=None):
            return {'score': None, 'matched': False, 'fatal': 'f is matched, not open any more'}
        return judge

    turn = server.turn(args, judge=fatal_judge)
    events = _drain(turn)
    done = [e for e in events if e['type'] == 'done'][0]
    assert done['reason'] == 'error' and 'not open' in done['message']
    assert turn.wait() == 1

    # Verify _LaneTurn's judge worker handles records and parity events cleanly.
    recorded = {'records': [], 'parity': []}

    class FakeJudge:
        def __call__(self, source, family=None):
            return {'score': 10, 'matched': False}

        def records(self, items, bases):
            recorded['records'].append((items, bases))
            return len(items)

        def parity(self, source, native, app):
            recorded['parity'].append((source, native, app))

    sent = []

    class DummyServer:
        errors = []

        def send(self, message):
            sent.append(message)

    dummy_turn = rust_permuter._LaneTurn(DummyServer(), 99, judge_factory=FakeJudge)
    dummy_turn.handle_judge_event({'type': 'parity', 'ident': 99, 'source': 'int f(){}', 'native': 10, 'app': 10})
    dummy_turn.handle_judge_event({'type': 'records', 'ident': 99, 'req_id': 7, 'items': [{'a': 1}], 'bases': {'k': 'v'}})
    dummy_turn.close_judge(wait=True)
    assert recorded['parity'] == [('int f(){}', 10, 10)]
    assert recorded['records'] == [([{'a': 1}], {'k': 'v'})]
    assert sent == [{'cmd': 'judge_reply', 'ident': 99, 'req_id': 7, 'reply': {'cmd': 'records', 'written': 1}}]


def test_host_judge_toggle_disables_host_routing(monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_HOST_JUDGE', 'off')
    assert not rust_permuter.host_judge_enabled()
    monkeypatch.delenv('DECOMP_RUST_HOST_JUDGE')
    assert rust_permuter.host_judge_enabled()


def test_lane_server_recycles_when_idle_above_rss_cap_and_zero_disables(gateway, tmp_path, monkeypatch):
    db, target = _project(tmp_path)
    # 0 disables recycling regardless of RSS.
    monkeypatch.setenv('DECOMP_RUST_LANES_MAX_RSS_MB', '0')
    assert rust_permuter.lanes_max_rss_bytes() == 0
    server = rust_permuter.lane_server(gateway)
    rss = server.rss_bytes(fresh=True)
    assert rss is not None and rss > 0
    assert not server.rss_over_cap()
    assert rust_permuter.lane_server(gateway) is server

    # Tiny RSS cap (1 KB): after a turn finishes and the server is idle, it recycles automatically.
    monkeypatch.setenv('DECOMP_RUST_LANES_MAX_RSS_MB', '0.001')
    assert rust_permuter.lanes_max_rss_bytes() > 0
    first_pid = server.process.pid
    turn = server.turn(_args(db, target))
    events = _drain(turn)
    assert any(e['type'] == 'done' and e['reason'] == 'match' for e in events)
    assert turn.wait() == 0

    deadline = time.monotonic() + 5
    while server.alive() and time.monotonic() < deadline:
        time.sleep(.05)
    assert not server.alive(), 'idle server above RSS cap should shut down cleanly'

    # Next request starts a fresh rust-deep-lanes process with a new PID.
    monkeypatch.setenv('DECOMP_RUST_LANES_MAX_RSS_MB', '0')
    fresh = rust_permuter.lane_server(gateway)
    assert fresh is not server and fresh.alive() and fresh.process.pid != first_pid


def test_lane_server_out_does_not_deadlock_while_send_is_blocked(gateway, monkeypatch):
    """`_out` must continue draining stdout and waking waiters even while `send()` blocks on a full stdin pipe."""
    monkeypatch.setenv('DECOMP_RUST_LANES_MAX_RSS_MB', '0')
    server = rust_permuter.lane_server(gateway)
    entered = threading.Event()
    release = threading.Event()
    real_stdin = server.process.stdin

    class BlockingStdin:
        def write(self, data):
            entered.set()
            release.wait(timeout=5)
            return real_stdin.write(data)

        def flush(self):
            return real_stdin.flush()

        def close(self):
            return real_stdin.close()

    # Start an rss request BEFORE blocking stdin so a reply arrives while send() is stuck in write().
    ident = server._next()
    waiting = [threading.Event(), None]
    with server.lock:
        server.rss_requests[ident] = waiting
    server.send({'cmd': 'rss', 'ident': ident})

    server.process.stdin = BlockingStdin()
    try:
        sender = threading.Thread(target=lambda: server.send({'cmd': 'rss', 'ident': server._next()}), daemon=True)
        sender.start()
        assert entered.wait(timeout=2), 'send() should be blocked inside stdin.write'
        # `_out` must still process the pending reply without blocking on `send()`'s write lock!
        assert waiting[0].wait(timeout=2), '_out deadlocked while send() was blocked in stdin.write'
        assert waiting[1] and waiting[1]['type'] == 'rss'
    finally:
        release.set()
        server.process.stdin = real_stdin
        sender.join(timeout=2)


def test_a_turn_that_keeps_an_over_cap_lane_process_is_moved_to_a_fresh_one(monkeypatch):
    """A retired process (3 GB) stayed four hours for one long search; the search now moves once the drain time is over."""
    command = ['exe', 'deep-permute', '--minutes', '60', '--max-variants', '1000']
    started = time.monotonic() - 600
    state = {'recycle': True, 'done': {'reason': 'stopped'}, 'budget_s': 3600.0, 'limit': 1000, 'tried': 400}
    assert rust_permuter._carry_on(command, state, started)
    assert float(command[3]) == pytest.approx(50, abs=.1) and command[5] == '600'
    assert state['done'] is None and state['earlier_tried'] == 400
    # A turn that ended on its own while the stop was on its way is not started again, nor one with nothing left.
    for done, tried in (('match', 400), ('stopped', 1000)):
        state = {'recycle': True, 'done': {'reason': done}, 'budget_s': 3600.0, 'limit': 1000, 'tried': tried}
        assert not rust_permuter._carry_on(list(command), state, started)


def test_the_search_loop_asks_an_over_cap_turn_to_stop_and_counts_on_from_it(monkeypatch):
    monkeypatch.setattr(rust_permuter, 'RSS_CHECK_INTERVAL', 0)

    class Turn:
        stopped = False

        def __init__(self):
            self.events = queue.Queue()

        def recycle_due(self):
            return True

        def stop(self):
            self.stopped = True
            self.events.put({'type': 'done', 'reason': 'stopped', 'tried': 5})

    class Log:
        lines = []

        def __call__(self, line):
            self.lines.append(line)

        def check_cancel(self):
            pass

    turn = Turn()
    state = {'tried': 100, 'best': 9, 'done': None, 'match': None, 'extensions': 0, 'earlier_tried': 100}
    rust_permuter._loop(turn, turn.events, [], state, Log(), 60, 1000, time.monotonic())
    assert turn.stopped and state['recycle'] and state['tried'] == 105
    assert any('fresh one' in line for line in Log.lines)


def test_a_turn_recycles_only_after_the_drain_time_and_an_abandoned_one_frees_its_process(gateway, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_LANES_MAX_RSS_MB', '0.001')
    server = rust_permuter.lane_server(gateway)
    turn = rust_permuter._LaneTurn(server, 999)
    server.turns[999] = turn
    assert not turn.recycle_due()  # over the cap and current: retired, and given time to finish
    assert server.retiring_since is not None and rust_permuter._SERVER['server'] is not server
    assert not turn.recycle_due()
    server.retiring_since -= rust_permuter.DRAIN_SECONDS
    assert turn.recycle_due()
    server.abandon(999)
    deadline = time.monotonic() + 10
    while server.alive() and time.monotonic() < deadline:
        time.sleep(.05)
    assert not server.alive(), 'an abandoned turn kept a retired process alive'
