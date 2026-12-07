"""The shared Rust lane process (`deep-lanes`, gateway/src/deep_lanes.rs): Rust searches and frontier picks without a process each."""
import queue
import sqlite3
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
