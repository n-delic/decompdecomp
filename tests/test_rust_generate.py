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


def test_route_merges_the_python_remainder_in_order(monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'on')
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
    monkeypatch.delenv('DECOMP_RUST_GENERATE')
    assert rust_generate.route(request, python, lambda: None) is None  # off by default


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
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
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
    """The Deep Permuter's local lane gets the same answer with the routing on as with it off."""
    _rust_ready()
    source, names = _functions('demo-n64')
    calls = _calls(source, names[0], 'mips')
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
    plain = generation_calls.library(calls)
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'on')
    before = rust_generate.stats().get('rust_calls', 0)
    assert generation_calls.library(calls) == plain
    assert rust_generate.stats().get('rust_calls', 0) > before
