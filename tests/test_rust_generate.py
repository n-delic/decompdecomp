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


def test_compact_payload_deduplicates_contexts_and_values():
    big = 'int f(int a) {\n' + '    a += 1;\n' * 10 + '    return a;\n}\n'
    ctx = {'source': big, 'name': 'f'}
    calls = [
        {'kind': 'run', 'module': 'm1', 'context': ctx},
        {'kind': 'run', 'module': 'm2', 'context': ctx},
        {'kind': 'dispatch', 'name': 't1.variants', 'args': [big, 'f']},
        {'kind': 'dispatch', 'name': 't2.variants', 'args': [big, 'f']},
    ]
    payload = rust_generate._compact_payload(calls, '/lib.so')
    assert payload['contexts'] == [ctx]
    assert payload['values'] == [big]
    assert payload['calls'][0] == {'kind': 'run', 'module': 'm1', 'context': 0}
    assert payload['calls'][1] == {'kind': 'run', 'module': 'm2', 'context': 0}
    assert payload['calls'][2] == {'kind': 'dispatch', 'name': 't1.variants', 'args': [{'$ref': 0}, 'f']}
    assert payload['calls'][3] == {'kind': 'dispatch', 'name': 't2.variants', 'args': [{'$ref': 0}, 'f']}
    # Single-call payload stays inline.
    single = rust_generate._compact_payload([calls[0]], '/lib.so')
    assert 'contexts' not in single and 'values' not in single


def test_plan_and_route_diff_gated_full_and_kmc_prefix(monkeypatch):
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
    source = 'int f(int a) {\n    return a;\n}\n'
    rows = [['i', 'addiu $sp, $sp, -40', 'addiu $sp, $sp, -32']]

    # 1. IDO 7.1 with no callbacks or jump_tables -> full Rust dispatch, zero Python worker.
    ido_req = json.dumps([[source, 'f', '', 'mips', 'ido-7.1', rows, ''],
                          {'_call': 'diff_gated_repairs.proposals', '_callbacks': [], 'flags': ['-O2']}]).encode()
    planned = rust_generate.plan_diff_gated(ido_req)
    assert planned is not None and planned[2] is True and planned[3]['name'] == 'diff_gated_repairs.proposals'
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['ido_fam', 'int f(int a) { return a + 0; }']]})
    python_called = []
    res = rust_generate.route(ido_req, lambda part: (python_called.append(part), {'value': []})[1], lambda: None)
    assert python_called == []
    assert res['value'] == [['ido_fam', 'int f(int a) { return a + 0; }']]

    # 2. KMC GCC with no callbacks or jump_tables -> full Rust dispatch, zero Python worker.
    kmc_nocb = json.dumps([[source, 'f', '', 'mips', 'gcc-2.7.2-kmc', rows, ''],
                           {'_call': 'diff_gated_repairs.proposals', '_callbacks': [], 'flags': ['-O2'], 'big_endian': True}]).encode()
    planned = rust_generate.plan_diff_gated(kmc_nocb)
    assert planned is not None and planned[2] is True and planned[3]['name'] == 'diff_gated_repairs.proposals'
    assert planned[3]['args'][-1] is True
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['kmc_full', 'FULL']]})
    python_called.clear()
    res = rust_generate.route(kmc_nocb, lambda part: (python_called.append(part), {'value': []})[1], lambda: None)
    assert python_called == []
    assert res['value'] == [['kmc_full', 'FULL']]

    # 2a. Older library without full KMC `proposals` falls back to `kmc_library_blocks`.
    blocks = [[['kmc_pre', 'PRE']], [['kmc_e', 'E']], [['kmc_m', 'M']], [['kmc_l', 'L']]]
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: (
        {0: blocks} if routed[0]['name'] == 'diff_gated_repairs.kmc_library_blocks' else {}
    ))
    seen_kwargs = []

    def fake_py(part):
        _args, kw = json.loads(part)
        seen_kwargs.append(kw)
        if '_kmc_library_done' in kw:
            flat = [item for block in kw['_kmc_library_done'] if block is not None for item in block]
            return {'value': flat + [['kmc_app', 'APP']]}
        return {'value': list(kw.get('_measured_prefix_done') or ()) + [['kmc_tail', 'TAIL']]}

    res = rust_generate.route(kmc_nocb, fake_py, lambda: None)
    assert res['value'] == [['kmc_pre', 'PRE'], ['kmc_e', 'E'], ['kmc_m', 'M'], ['kmc_l', 'L'], ['kmc_app', 'APP']]
    assert seen_kwargs == [{**json.loads(kmc_nocb)[1], '_kmc_library_done': blocks}]

    # 2b. Older library without `kmc_library_blocks` falls back to `measured_prefix`.
    seen_kwargs.clear()
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: (
        {0: [['kmc_pre', 'PRE']]} if routed[0]['name'] == 'diff_gated_repairs.measured_prefix' else {}
    ))
    res = rust_generate.route(kmc_nocb, fake_py, lambda: None)
    assert res['value'] == [['kmc_pre', 'PRE'], ['kmc_tail', 'TAIL']]
    assert seen_kwargs == [{**json.loads(kmc_nocb)[1], '_measured_prefix_done': [['kmc_pre', 'PRE']]}]

    # 2b2. KMC GCC and IDO 7.1 with jump_tables (no callbacks) -> full Rust dispatch + in-process targeted_switch_labels, zero Python worker.
    from decomprepair import targeted_switch_labels
    monkeypatch.setattr(targeted_switch_labels, 'variants', lambda _s, _n, jt: [('switch_lbl', f'JT:{len(jt)}')])
    kmc_jt = json.dumps([[source, 'f', '', 'mips', 'gcc-2.7.2-kmc', rows, '', [['jtbl', 4]]],
                         {'_call': 'diff_gated_repairs.proposals', '_callbacks': [], 'flags': ['-O2'], 'big_endian': True}]).encode()
    planned = rust_generate.plan_diff_gated(kmc_jt)
    assert planned is not None and planned[2] is True and planned[3]['name'] == 'diff_gated_repairs.proposals'
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['kmc_full', 'FULL']]})
    python_called.clear()
    res = rust_generate.route(kmc_jt, lambda part: (python_called.append(part), {'value': []})[1], lambda: None)
    assert python_called == []
    assert res['value'] == [['switch_lbl', 'JT:1'], ['kmc_full', 'FULL']]

    ido_jt = json.dumps([[source, 'f', '', 'mips', 'ido-7.1', rows, '', [['jtbl', 4]]],
                         {'_call': 'diff_gated_repairs.proposals', '_callbacks': [], 'flags': ['-O2']}]).encode()
    planned = rust_generate.plan_diff_gated(ido_jt)
    assert planned is not None and planned[2] is True and planned[3]['name'] == 'diff_gated_repairs.proposals'
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['ido_full', 'IDO']]})
    python_called.clear()
    res = rust_generate.route(ido_jt, lambda part: (python_called.append(part), {'value': []})[1], lambda: None)
    assert python_called == []
    assert res['value'] == [['switch_lbl', 'JT:1'], ['ido_full', 'IDO']]

    # 2b3. KMC GCC with `symbols` only (no `resolve`/`read_data`) -> `kmc_library_blocks` offloading blocks 0-2 (`[b0, b1, b2, None]`).
    kmc_sym = json.dumps([[source, 'f', '', 'mips', 'gcc-2.7.2-kmc', rows, ''],
                          {'_call': 'diff_gated_repairs.proposals', '_callbacks': ['symbols'], 'flags': ['-O2'], 'big_endian': True}]).encode()
    planned = rust_generate.plan_diff_gated(kmc_sym)
    assert planned is not None and planned[2] is False and planned[3]['name'] == 'diff_gated_repairs.kmc_library_blocks'
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: blocks})
    seen_kwargs.clear()
    res = rust_generate.route(kmc_sym, fake_py, lambda: None)
    assert seen_kwargs == [{**json.loads(kmc_sym)[1], '_kmc_library_done': [blocks[0], blocks[1], blocks[2], None]}]
    assert res['value'] == [['kmc_pre', 'PRE'], ['kmc_e', 'E'], ['kmc_m', 'M'], ['kmc_app', 'APP']]

    # 2c. KMC GCC with `read_data` (no `resolve`) -> Rust measured_prefix, passed as `_measured_prefix_done` to Python tail.
    kmc_req = json.dumps([[source, 'f', '', 'mips', 'gcc-2.7.2-kmc', rows, ''],
                          {'_call': 'diff_gated_repairs.proposals', '_callbacks': ['read_data'], 'flags': ['-O2']}]).encode()
    planned = rust_generate.plan_diff_gated(kmc_req)
    assert planned is not None and planned[2] is False and planned[3]['name'] == 'diff_gated_repairs.measured_prefix'
    monkeypatch.setattr(rust_generate, '_ask', lambda routed, check: {0: [['kmc_pre', 'PRE']]})
    seen_kwargs.clear()
    res = rust_generate.route(kmc_req, fake_py, lambda: None)
    assert res['value'] == [['kmc_pre', 'PRE'], ['kmc_tail', 'TAIL']]
    assert seen_kwargs == [{**json.loads(kmc_req)[1], '_measured_prefix_done': [['kmc_pre', 'PRE']]}]

    # 3. KMC GCC with `resolve` callback -> not routed (stays in Python).
    kmc_resolve = json.dumps([[source, 'f', '', 'mips', 'gcc-2.7.2-kmc', rows, ''],
                              {'_call': 'diff_gated_repairs.proposals', '_callbacks': ['resolve'], 'flags': ['-O2']}]).encode()
    assert rust_generate.plan_diff_gated(kmc_resolve) is None

    # 4. Parity mode runs both and returns Python answer.
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'parity')
    seen_kwargs.clear()
    before = rust_generate.stats().get('parity_differences', 0)
    res = rust_generate.route(kmc_req, lambda part: {'value': [['kmc_pre', 'PRE'], ['kmc_tail', 'TAIL']]}, lambda: None)
    assert res['value'] == [['kmc_pre', 'PRE'], ['kmc_tail', 'TAIL']]
    assert rust_generate.stats().get('parity_differences', 0) == before

    # 5. Off mode opts out.
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'off')
    assert rust_generate.route(kmc_req, fake_py, lambda: None) is None


def test_plan_and_route_draft_pass_prefetch_and_parity(monkeypatch):
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
    source = 'int f(int a) {\n    if (a < 0) return -a;\n    return a;\n}\n'
    req = json.dumps([[source, 'f', 'mips', '', ['-O2']], {'limit': 20, 'header': ''}]).encode()
    planned = rust_generate.plan_draft(req)
    assert planned is not None
    _args, _kwargs, routed, meta = planned
    assert any(kind == 'declared' for _, _, kind, _ in meta.values())

    # Partitioning reduces the number of planned Rust stages.
    part_req = json.dumps([[source, 'f', 'mips', '', ['-O2']], {'limit': 20, '_partition': [0, 4]}]).encode()
    part_planned = rust_generate.plan_draft(part_req)
    assert part_planned is not None and len(part_planned[2]) < len(routed)

    # Routing passes `_rust_draft` to Python worker with compact empty/hits entries.
    first_idx = next(iter(routed))
    src_hash, _src, kind, name = meta[first_idx]
    monkeypatch.setattr(rust_generate, '_ask', lambda r, check: {first_idx: []})
    seen = []

    def fake_py(part):
        _a, kw = json.loads(part)
        seen.append(kw)
        return {'candidates': [(source, 'fam')], 'timings': {}, 'aliases': []}

    res = rust_generate.route(req, fake_py, lambda: None)
    assert res['candidates'] == [(source, 'fam')]
    assert len(seen) == 1 and '_rust_draft' in seen[0]
    entry = seen[0]['_rust_draft'][src_hash]
    assert (name in entry['twins_empty']) if kind == 'twin' else (name in entry['declared_empty'])

    # Parity mode compares unrouted vs routed candidates and returns the Python worker's answer.
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'parity')
    seen.clear()
    before = rust_generate.stats().get('parity_differences', 0)
    res = rust_generate.route(req, fake_py, lambda: None)
    assert len(seen) == 2 and '_rust_draft' not in seen[0] and '_rust_draft' in seen[1]
    assert rust_generate.stats().get('parity_differences', 0) == before

    # Off mode skips draft routing.
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'off')
    assert rust_generate.route(req, fake_py, lambda: None) is None


def test_draft_pass_routed_equals_python_worker_on_demo_functions(monkeypatch, lanes):
    """Full draft passes (and partitioned passes) produce identical candidates, labels, and aliases when Rust stages run in rust-deep-lanes."""
    _rust_ready()
    source, names = _functions('demo-n64')
    for name in names[:3]:
        for extra in ({'limit': 20}, {'limit': None, '_partition': [0, 4]}):
            req = json.dumps([[source, name, 'mips', '', []], extra]).encode()
            monkeypatch.setenv('DECOMP_RUST_GENERATE', 'off')
            python = draft_repairs._worker_batch(req, lambda: None)
            monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
            before = rust_generate.stats().get('draft_requests', 0)
            routed = draft_repairs._worker_batch(req, lambda: None)
            assert rust_generate.stats().get('draft_requests', 0) > before
            assert routed['candidates'] == python['candidates'], f'{name} {extra}'
            assert routed.get('aliases') == python.get('aliases'), f'{name} {extra}'


def test_diff_gated_kmc_prefix_and_ido_full_routed_equal_python_worker(monkeypatch, lanes):
    """KMC GCC measured_prefix and IDO 7.1 full diff_gated_repairs.proposals match Python worker output identically."""
    import gzip

    from decompnet.app import rust_permuter
    _rust_ready()
    if rust_permuter.library_call('diff_gated_repairs.covers', 'mips', 'ido-7.1') is not True:
        pytest.skip('the repair library has no diff_gated_repairs router')
    cases_path = Path(__file__).parent / 'golden' / 'diff_gated_router_cases.json.gz'
    cases = json.loads(gzip.decompress(cases_path.read_bytes()))
    kmc_case = next(c for c in cases if 'measured_kmc_flow' in c['from'])
    ido_case = next(c for c in cases if 'measured_ido_byte_cursor' in c['from'])

    for case, toolchain in ((kmc_case, 'gcc-2.7.2-kmc'), (ido_case, 'ido-7.1')):
        args = (case['source'], case['name'], case['header'], 'mips', toolchain, [list(r) for r in case['rows']], case['asm'])
        kwargs = {'flags': ['-O2'], 'big_endian': True}
        monkeypatch.setenv('DECOMP_RUST_GENERATE', 'off')
        plain = generation_calls.generate('diff_gated_repairs.proposals', args, kwargs)
        monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
        before = rust_generate.stats().get('diff_gated_requests', 0)
        routed = generation_calls.generate('diff_gated_repairs.proposals', args, kwargs)
        assert routed == plain, f'{toolchain} {case["from"]}'
        assert rust_generate.stats().get('diff_gated_requests', 0) > before


def test_plan_draft_aligns_twin_args_skips_plain_and_avoids_sigalrm(monkeypatch):
    """Realistic draft passes hit every direct Rust twin prefetch, reuse `plain` spelling, and skip SIGALRM for prefetched stages."""
    import signal

    from decompnet.app import repair_batch, repair_generation
    from decomprepair import m2c_spelling

    source = (
        'int sw(int x) {\n'
        '    switch (x) {\n'
        '        case 0: return 1;\n'
        '        case 1: return 2;\n'
        '        case 2: return 3;\n'
        '        default: return 0;\n'
        '    }\n'
        '}\n'
    )
    header = 'typedef int s32;\nextern s32 g_val;\n'
    asm = 'glabel sw\n/* 00000000 80000000 03E00008 */ jr $ra\n/* 00000004 80000004 00000000 */ nop\n'
    callees = 'void helper(int a) { return; }\n'
    flags = ['-O2', '-g2']
    entry_scope = {'language': 'c', 'int_bits': 32}

    # 1. Switch function includes phantom_local_repairs with limit=400; non-switch skips it.
    req = json.dumps([[source, 'sw', 'mips', asm, flags],
                      {'limit': None, 'header': header, 'callees': callees, 'entry_scope': entry_scope}]).encode()
    planned = rust_generate.plan_draft(req)
    assert planned is not None
    _args, _kwargs, routed, meta = planned
    twin_calls = {name: routed[idx]['args'] for idx, (_h, _s, kind, name) in meta.items() if kind == 'twin'}
    if 'phantom_local_repairs' in rust_twins._signatures:
        assert twin_calls['phantom_local_repairs'][-1] == 400
    assert not draft_repairs.DRAFT_UNCALLED_TWINS.intersection(twin_calls)

    plain_req = json.dumps([['int f(int x) { return x; }\n', 'f', 'mips', '', []], {'limit': 20}]).encode()
    plain_planned = rust_generate.plan_draft(plain_req)
    assert plain_planned is not None
    assert 'phantom_local_repairs' not in {name for _h, _s, kind, name in plain_planned[3].values() if kind == 'twin'}

    # 2. Direct twin calls in _variants have zero prefetch misses (only nested sub-calls with custom args may miss).
    by_source = rust_generate._pack_draft_answers({idx: [] for idx in routed}, meta, source=source, plain=None)
    assert by_source['plain'] is None
    misses = []
    orig_ready = rust_twins._ready

    def spy_ready(twin_name, wire):
        ans = orig_ready(twin_name, wire)
        if ans is NotImplemented:
            misses.append(twin_name)
        return ans

    monkeypatch.setattr(rust_twins, '_ready', spy_ready)
    monkeypatch.setattr(m2c_spelling, 'plain', lambda _s: (_ for _ in ()).throw(AssertionError('should reuse by_source["plain"]')))
    with draft_repairs.use_rust_draft(by_source):
        draft_repairs._variants(source, 'sw', 'mips', asm, flags, limit=None,
                                header=header, callees=callees, entry_scope=entry_scope)
    nested_only = {'compiler_shape_repairs', 'loop_weight_repairs'}
    assert set(misses) - nested_only == set(), f'unexpected direct twin misses: {sorted(set(misses) - nested_only)}'

    # 3. repair_generation._bounded skips SIGALRM syscalls for prefetched Served and rust_twins hits.
    monkeypatch.setattr(signal, 'setitimer', lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError('setitimer called')))
    served = repair_batch.Served(lambda: [], [('fam', 'code')])
    assert repair_generation._bounded(served, (), {}) == [('fam', 'code')]
    if 'const_read_repairs' in rust_twins._signatures:
        with rust_twins.prefetched({'const_read_repairs': [('fam', 'hit')]},
                                   overrides=draft_repairs.DRAFT_TWIN_OVERRIDES,
                                   **draft_repairs.draft_twin_context(source, 'sw', header, 'mips', asm, flags, callees, entry_scope)):
            assert repair_generation._bounded(draft_repairs.const_read_repairs.variants, (source, 'sw', asm), {}) == [('fam', 'hit')]


def test_draft_proposals_answers_from_rust_without_spawning_python_workers(monkeypatch):
    from decompnet.app import rust_generate

    source = 'int f(void) { return 1; }'
    child_a = 'int f(void) { return 2; }'
    child_b = 'int f(void) { return 3; }'
    child_c = 'int f(void) { return 4; }'
    meta = {
        0: ('h0', source, 'declared', 'decl_mod'),
        1: ('h0', source, 'twin', 'twin_a'),
        2: ('h0', source, 'twin', 'twin_b'),
    }
    routed = {0: {'kind': 'run'}, 1: {'kind': 'dispatch'}, 2: {'kind': 'dispatch'}}
    monkeypatch.setattr(rust_generate, 'plan_draft',
                        lambda req: ([source, 'f', 'mips'], {'limit': 2}, routed, meta))
    monkeypatch.setattr(rust_generate, '_ask', lambda calls, check: {
        0: [['decl_fam', source], ['decl_fam', child_a]],
        1: [child_a, ['twin_fam', child_b]],
        2: [child_c],
    })
    monkeypatch.delenv('DECOMP_RUST_GENERATE', raising=False)
    monkeypatch.delenv('DECOMP_RUST_PROFILE_CLIMB_PROPOSALS', raising=False)

    result = rust_generate.draft_proposals((source, 'f', 'mips', '', ()), {'limit': 2}, lambda: None)
    assert result == ([child_a, child_b], {child_a: 'decl_fam', child_b: 'twin_fam'})

    monkeypatch.setenv('DECOMP_RUST_PROFILE_CLIMB_PROPOSALS', 'off')
    assert rust_generate.draft_proposals((source, 'f', 'mips', '', ()), {'limit': 2}, lambda: None) is None

    monkeypatch.delenv('DECOMP_RUST_PROFILE_CLIMB_PROPOSALS', raising=False)
    monkeypatch.setenv('DECOMP_RUST_GENERATE', 'parity')
    assert rust_generate.draft_proposals((source, 'f', 'mips', '', ()), {'limit': 2}, lambda: None) is None


def test_profile_climb_uses_rust_draft_proposals_without_opening_proposal_pool(monkeypatch):
    import types

    from decompnet.app import profile_climb, rust_generate

    opened = []

    class Pool:
        def proposal_pool(self):
            opened.append(True)
            return types.SimpleNamespace(generate=lambda args, opts, check: (['py_child'], {'py_child': 'py_fam'}, None))

    search = types.SimpleNamespace(compile_pool=Pool())
    monkeypatch.setattr(rust_generate, 'draft_proposals',
                        lambda args, opts, check: (['rust_child'], {'rust_child': 'rust_fam'}))
    assert profile_climb._proposals(search, ('src', 'f', 'mips', '', ()), {}, lambda: None) == (
        ['rust_child'], {'rust_child': 'rust_fam'})
    assert opened == []

    monkeypatch.setattr(rust_generate, 'draft_proposals', lambda args, opts, check: None)
    assert profile_climb._proposals(search, ('src', 'f', 'mips', '', ()), {}, lambda: None) == (
        ['py_child'], {'py_child': 'py_fam'})
    assert opened == [True]
