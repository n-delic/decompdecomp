"""The adaptive repair weights held in the Rust lane process (gateway/src/adaptive.rs) equal Python's (app/adaptive_repairs.py)
for the same outcome tables, and Python weighs them itself whenever the lane process can't."""
import random
from types import SimpleNamespace

import pytest

from decompnet.app import adaptive_repairs as policy
from decompnet.app import repair_promotion, rust_permuter, trial_bookkeeping
from decompnet.store import Store
from tests.test_rust_lanes import GATEWAY

FOCUSES = ('register', 'call', 'control', 'register@call+field', 'call@loop')
FAMILIES = ('swap', 'cast', 'temp', 'loop', 'mmio_address', 'swap+cast', 'cast+temp+cast', 'value_trace_bundle')


@pytest.fixture
def gateway(monkeypatch):
    if not GATEWAY.is_file() or not rust_permuter._adaptive_supported(GATEWAY):
        pytest.skip('the gateway with adaptive weights is not built (cargo build in gateway/)')
    monkeypatch.setattr(rust_permuter, '_SERVER', {})
    monkeypatch.delenv('DECOMP_RUST_ADAPTIVE', raising=False)
    server = rust_permuter.LaneServer(GATEWAY)
    rust_permuter._SERVER.update(server=server, exe=str(GATEWAY), abandoned=0)
    yield server
    rust_permuter.close_lane_server()


def _net(tmp_path, seed=7):
    """A home database with outcome rows over four setups (three on one processor), every kind of focus and combinations."""
    net = SimpleNamespace(store=Store(tmp_path / 'decomp.db'))
    policy.prepare(net)
    rng = random.Random(seed)
    rows = []
    for profile in ('p1', 'p2', 'p3', 'p4'):
        for focus in FOCUSES:
            for family in FAMILIES:
                if rng.random() < .25:
                    continue
                attempted = rng.choice((1, 5, 31, 32, 40, 300, 5000))
                improved = rng.randint(0, attempted)
                matched = rng.randint(0, min(improved, 12))
                elapsed = rng.choice((0, attempted * rng.randint(1, 900)))
                rows.append((profile, focus, family, attempted, improved, matched, rng.randint(0, 3), elapsed))
    with net.store.tx() as db:
        db.executemany('INSERT INTO repair_policy VALUES(?,?,?,?,?,?,?,?)', rows)
        db.executemany('INSERT INTO repair_policy_setups VALUES(?,?)',
                       [('p1', 'mips:big'), ('p2', 'mips:big'), ('p3', 'mips:big'), ('p4', 'ppc:big')])
    trial_bookkeeping.written()
    return net


def _capped(net, profile, focus):
    return repair_promotion.cap(net, profile, policy.python_factors(net, profile, focus))


def _all(net, weigh):
    return {(profile, focus): weigh(net, profile, focus) for profile in ('p1', 'p2', 'p4', 'p9') for focus in (*FOCUSES, 'other')}


def test_rust_weights_equal_pythons_for_the_same_tables_and_after_recorded_trials(gateway, tmp_path):
    net = _net(tmp_path)
    python = _all(net, policy.python_factors)
    assert any(python.values())
    db = net.store.path
    assert _all(net, lambda net, p, f: gateway.weights(db, p, f)) == python
    # Trials recorded during the pass reach both: Python's pending counters and the lane process's tables.
    rng = random.Random(3)
    for _ in range(400):
        policy.record(net, rng.choice(('p1', 'p2')), rng.choice(FOCUSES), rng.choice(FAMILIES), 20,
                      rng.choice((None, 25, 10, 0)), rng.randint(0, 500))
    assert _all(net, lambda net, p, f: gateway.weights(db, p, f)) == _all(net, policy.python_factors)
    # And `factors` answers from the lane process, with the reviewed-promotion cap applied in Python.
    calls = []
    original = gateway.weights
    gateway.weights = lambda *args, **kwargs: calls.append(args) or original(*args, **kwargs)
    assert policy.factors(net, 'p1', 'register') == _capped(net, 'p1', 'register')
    assert calls


def test_python_weighs_without_the_lane_process_or_when_it_is_off(monkeypatch, tmp_path):
    net = _net(tmp_path)
    asked = []
    server = SimpleNamespace(alive=lambda: True, weights=lambda *a, **k: asked.append(a), adaptive_record=lambda *a: asked.append(a))
    monkeypatch.setattr(rust_permuter, '_SERVER', {'server': server, 'exe': 'old-gateway'})
    monkeypatch.setitem(rust_permuter._PROBED, 'old-gateway#adaptive', False)  # an older gateway: no "weights" in its --help
    assert policy.factors(net, 'p1', 'register') == _capped(net, 'p1', 'register')
    monkeypatch.setitem(rust_permuter._PROBED, 'old-gateway#adaptive', True)
    monkeypatch.setenv('DECOMP_RUST_ADAPTIVE', 'off')
    policy.record(net, 'p1', 'register', 'swap', 20, 0, 5)
    assert policy.factors(net, 'p1', 'register') == _capped(net, 'p1', 'register')
    assert not asked
    monkeypatch.delenv('DECOMP_RUST_ADAPTIVE')
    # A lane process that doesn't answer (None) leaves the weighing to Python.
    assert policy.factors(net, 'p1', 'register') == _capped(net, 'p1', 'register')
    assert asked
    monkeypatch.setattr(rust_permuter, '_SERVER', {})
    assert rust_permuter.adaptive_server() is None
