"""Proposal calls answered by the Rust lane process (app/rust_generate.py, gateway/src/deep_generate.rs)."""
import inspect
import json
import re
from pathlib import Path

import pytest

from decompnet.app import draft_repairs, generation_calls, library_registry, rust_generate, rust_twins

ROOT = Path(__file__).resolve().parent.parent
DEMOS = [('demo-n64', 'mips'), ('demo-ps2', 'mips'), ('demo', 'mips')]


def _batch(calls):
    return json.dumps([[[name, list(args), kwargs] for name, args, kwargs in calls], {'_call': 'batch'}]).encode()


def _twins():
    """The routed twins a call with only a source and a name can reach (the rest of their parameters have defaults)."""
    out = []
    for name, signature in rust_twins._signatures.items():
        parameters = list(signature.parameters.values())
        if ([p.name for p in parameters[:2]] == ['source', 'name'] and rust_twins._table().get(name, {}).get('route')
                and all(p.default is not inspect.Parameter.empty for p in parameters[2:])):
            out.append(name)
    return sorted(out)


def _functions(demo):
    source = (ROOT / 'projects' / demo / 'original' / 'game.c').read_text()
    return source, re.findall(r'^\w[\w\s\*]*?\b(\w+)\s*\([^;{]*\)\s*\{', source, re.M)


def _calls(source, name, arch):
    context = library_registry.draft_context(source, name, '', arch, '', ())
    return ([(call, args, kwargs) for call, args, kwargs in library_registry.local_calls(context)]
            + [(f'decomprepair.{twin}.variants', (source, name), {}) for twin in _twins()])


def test_plan_routes_only_what_the_worker_runs_in_rust(monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'on')
    source = 'int f(int a) {\n    return a;\n}\n'
    calls = [('decompnet.app.repair_cleanup.variants', (source, 'f'), {}),  # app-side: Python
             ('decomprepair.registry.run', ('no_such_repair',), {'source': source, 'name': 'f'}),
             ('decomprepair.abs_idiom.negates', ('',), {})]  # not a `variants`
    assert rust_generate.plan(_batch(calls)) is None
    declared = [repair for repair in library_registry.runnable('local', 'mips') if not getattr(repair, 'rule', False)]
    if not declared:
        pytest.skip('no declared repairs')
    calls.append(('decomprepair.registry.run', (declared[0].module,), {'source': source, 'name': 'f'}))
    planned = rust_generate.plan(_batch(calls))
    assert planned is not None and list(planned[3]) == [3]
    assert planned[3][3] == {'kind': 'run', 'module': declared[0].module, 'context': {'source': source, 'name': 'f'}}
    # a request that hands callbacks to the project, or a draft pass, is never routed
    single = json.dumps([[source, 'f'], {'_call': 'decomprepair.registry.run', '_callbacks': ['resolve']}]).encode()
    assert rust_generate.plan(single) is None
    assert rust_generate.plan(json.dumps([[source, 'f', 'mips', '', []], {}]).encode()) is None


def test_mode_defaults_to_on_and_supports_opt_out_and_parity(monkeypatch):
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
    assert rust_generate.mode() == 'on'
    monkeypatch.setenv('DECOMP_RUST_GENERATE', '')
    assert rust_generate.mode() == 'on'
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'on')
    assert rust_generate.mode() == 'on'
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'parity')
    assert rust_generate.mode() == 'parity'
    for disabled in ('off', 'OFF', '0', 'false', 'False', 'no', ' NO '):
        monkeypatch.setenv('DECOMP_RUST_GENERATE', disabled)
        assert rust_generate.mode() == ''


def test_route_merges_the_python_remainder_in_order(monkeypatch):
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)  # on by default
    request = _batch([('a', (), {}), ('b', (), {}), ('c', (), {})])
    monkeypatch.setattr(rust_generate, 'plan', lambda _request: (
        [['a', [], {}], ['b', [], {}], ['c', [], {}]], {'_call': 'batch'}, False, {0: {}, 2: {}}))
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['fa', 'A']]})  # (call 2: unsupported)
    asked = []

    def python(part):
        args, kwargs = json.loads(part)
        asked.append([item[0] for item in args])
        return {'value': [[['f' + item[0], item[0].upper()]] for item in args]}
    result = rust_generate.route(request, python, lambda: None)
    assert asked == [['b', 'c']]
    assert result['value'] == [[['fa', 'A']], [['fb', 'B']], [['fc', 'C']]]
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'parity')
    asked.clear()
    before = rust_generate.stats().get('parity_differences', 0)
    result = rust_generate.route(request, python, lambda: None)
    assert asked == [['a', 'b', 'c']]  # parity: the whole request in Python, and its answer returned
    assert result['value'][0] == [['fa', 'A']]
    assert rust_generate.stats().get('parity_differences', 0) == before
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'off')
    assert rust_generate.route(request, python, lambda: None) is None


def test_pool_work_and_worker_batch_do_not_spawn_python_worker_when_rust_answers_all(monkeypatch):
    import threading

    from decompnet.app import deep_proposals
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
    monkeypatch.setattr(draft_repairs, '_IDLE_WORKERS', [])
    spawned = []

    class FakeWorker:
        def __init__(self):
            self.closed = threading.Event()
            spawned.append(self)

        def run(self, payload, check, handlers=None):
            args, _kwargs = json.loads(payload)
            return {'value': [[['py_' + item[0], item[0].upper()]] for item in args]}

        def close(self):
            self.closed.set()

    monkeypatch.setattr(deep_proposals, 'Worker', FakeWorker)
    request = _batch([('a', (), {}), ('b', (), {})])
    monkeypatch.setattr(rust_generate, 'plan', lambda _request: (
        [['a', [], {}], ['b', [], {}]], {'_call': 'batch'}, False, {0: {}, 1: {}}))
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['ra', 'A']], 1: [['rb', 'B']]})

    pool = deep_proposals.Pool(2)
    try:
        assert pool.work(request, lambda: None)['value'] == [[['ra', 'A']], [['rb', 'B']]]
        assert spawned == [] and pool.workers == []
    finally:
        pool.close()

    assert draft_repairs._worker_batch(request, lambda: None)['value'] == [[['ra', 'A']], [['rb', 'B']]]
    assert spawned == []

    # Partial Rust answer: lazily spawns a single Python worker only for the remainder and merges in order.
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['ra', 'A']]})
    pool = deep_proposals.Pool(2)
    try:
        assert pool.work(request, lambda: None)['value'] == [[['ra', 'A']], [['py_b', 'B']]]
        assert len(spawned) == 1
    finally:
        pool.close()

    spawned.clear()
    monkeypatch.setattr(draft_repairs, '_IDLE_WORKERS', [])
    assert draft_repairs._worker_batch(request, lambda: None)['value'] == [[['ra', 'A']], [['py_b', 'B']]]
    assert len(spawned) == 1
    for worker in draft_repairs._IDLE_WORKERS:
        worker.close()
    draft_repairs._IDLE_WORKERS.clear()


def test_fallbacks_cancellation_recursion_and_fast_path(monkeypatch):
    import threading

    from decompnet.app import deep_proposals, rust_permuter
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)

    # Fast-path: draft passes and non-_call payloads skip json.loads completely.
    monkeypatch.setattr(rust_generate.json, 'loads', lambda _raw: (_ for _ in ()).throw(AssertionError('should not parse')))
    assert rust_generate.plan(b'[["int f(){}", "f", "mips", "", []], {}]') is None
    assert rust_generate.plan(b'{}') is None
    assert rust_generate.plan(b'Ppickled-offload') is None
    monkeypatch.undo()
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)

    request = _batch([('a', (), {})])
    plan_calls = []

    def fake_plan(_request):
        plan_calls.append(1)
        return ([['a', [], {}]], {'_call': 'batch'}, False, {0: {'kind': 'run', 'module': 'm', 'context': {}}})

    monkeypatch.setattr(rust_generate, 'plan', fake_plan)

    # 1. Missing library -> clean fallback to Python without double-routing.
    monkeypatch.setattr(rust_generate, '_library', lambda: None)
    assert rust_generate._ask({0: {}}, lambda: None) is None

    # 2. Unavailable generate_server -> clean fallback to Python (single plan call, not repeated in Worker.run).
    monkeypatch.setattr(rust_generate, '_library', lambda: '/fake/lib.so')
    monkeypatch.setattr(rust_permuter, 'generate_server', lambda: None)
    spawned = []

    class FakeWorker:
        def __init__(self):
            self.closed = threading.Event()
            spawned.append(self)

        def run(self, payload, check, handlers=None):
            return {'value': [[['py', 'A']]]}

        def close(self):
            self.closed.set()

    monkeypatch.setattr(deep_proposals, 'Worker', FakeWorker)
    plan_calls.clear()
    pool = deep_proposals.Pool(1)
    try:
        assert pool.work(request, lambda: None)['value'] == [[['py', 'A']]]
        assert len(spawned) == 1 and len(plan_calls) == 1
    finally:
        pool.close()

    # 3. All calls answered unsupported -> clean fallback to Python.
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {})
    assert rust_generate.route(request, lambda _part: {'value': []}, lambda: None) is None

    # 4. Cancellation during Rust generation propagates without spawning a Python worker.
    spawned.clear()

    def cancelled_ask(routed, check):
        check()
        return {0: []}

    monkeypatch.setattr(rust_generate, '_ask', cancelled_ask)
    pool = deep_proposals.Pool(1)
    try:
        with pytest.raises(RuntimeError, match='stop now'):
            pool.work(request, lambda: (_ for _ in ()).throw(RuntimeError('stop now')))
        assert spawned == []
    finally:
        pool.close()

    # 5. Recursion guard (_INSIDE.active) prevents re-routing and resets after exception.
    rust_generate._INSIDE.active = True
    try:
        assert rust_generate.route(request, lambda _part: {'value': []}, lambda: None) is None
    finally:
        rust_generate._INSIDE.active = False

    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['ra', 'A']]})
    monkeypatch.setattr(rust_generate, 'plan', lambda _request: (
        [['a', [], {}], ['b', [], {}]], {'_call': 'batch'}, False, {0: {}}))
    with pytest.raises(RuntimeError, match='boom'):
        rust_generate.route(_batch([('a', (), {}), ('b', (), {})]),
                            lambda _part: (_ for _ in ()).throw(RuntimeError('boom')), lambda: None)
    assert getattr(rust_generate._INSIDE, 'active', False) is False


@pytest.fixture
def lanes(monkeypatch):
    """The checkout's gateway as this test's lane process (conftest turns the gateway off), closed afterwards."""
    from decompnet.app import mcp_gateway, rust_permuter
    exe = mcp_gateway.built()
    if exe is None:
        pytest.skip('no gateway binary')
    monkeypatch.setenv('DECOMP_MCP_GATEWAY', str(exe))
    monkeypatch.delenv('DECOMP_RUST_LANES', raising=False)
    yield
    rust_permuter.close_lane_server()


def _rust_ready():
    from decompnet.app import rust_permuter
    library = rust_generate._library()
    if library is None:
        pytest.skip('no Rust repair library')
    server = rust_permuter.generate_server()
    if server is None:
        pytest.skip('this gateway has no deep-lanes generate')
    probe = server.generate({'calls': [{'kind': 'run', 'module': '-', 'context': {}}], 'lib': library}, None, 60)
    if not probe or 'results' not in probe:
        pytest.skip(f'the repair library cannot be asked: {(probe or {}).get("unsupported")}')


@pytest.mark.parametrize('demo,arch', DEMOS)
def test_rust_answers_equal_the_python_worker_on_demo_functions(demo, arch, monkeypatch, lanes):
    """Every call the lane process answers gives exactly the candidate list (families, sources, order) the Python worker gives."""
    _rust_ready()
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'off')
    source, names = _functions(demo)
    answered = children = 0
    for name in names:
        request = _batch(_calls(source, name, arch))
        planned = rust_generate.plan(request)
        assert planned is not None
        calls, _kwargs, _single, routed = planned
        rust = rust_generate._ask(routed, lambda: None)
        assert rust is not None
        python = draft_repairs._worker_batch(request, lambda: None)['value']
        differing = [calls[index][1][0] if calls[index][0].endswith('registry.run') else calls[index][0]
                     for index, value in rust.items() if python[index] != value]
        assert not differing, f'{name}: {differing[:10]}'
        answered += len(rust)
        children += sum(len(value) for value in rust.values())
    assert answered and children  # (calls that propose something, not only empty answers)


def test_generation_calls_library_is_unchanged_when_routed(monkeypatch, lanes):
    """The Deep Permuter's local lane gets the same answer with the default routing as with it off."""
    _rust_ready()
    source, names = _functions('demo-n64')
    calls = _calls(source, names[0], 'mips')
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'off')
    plain = generation_calls.library(calls)
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
    before = rust_generate.stats().get('rust_calls', 0)
    assert generation_calls.library(calls) == plain
    assert rust_generate.stats().get('rust_calls', 0) > before
