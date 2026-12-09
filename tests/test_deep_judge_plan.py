"""The native deep judge (gateway `deep-permute --judge rust`) against the app's own judge, on the N64 demo game.

For each candidate the native path alone (`decomp-mcp-gateway deep-judge-score`) must give the score the app's judging core gives:
compile with the project's compiler, `_evaluate` (the ROM link), `scoring.diff`, and the linker's verdict over it
(`permute.Permuter._score_work` without what it records). Candidates the native path refuses or cannot compile must be exactly the
ones the app has no score for, and ones it declines must be the app's to judge. Skipped without the demo's compiler or a built
gateway."""
import dataclasses
import json
import re
import subprocess
from pathlib import Path

import pytest

from decompnet import consoles, scoring
from decompnet.app import deep_judge_plan
from decompnet.app.engine import RomNetwork

from .test_consoles import ROOT, _function, _missing

GATEWAY = ROOT / 'gateway' / 'target'


def _gateway():
    for path in (GATEWAY / 'release' / 'decomp-mcp-gateway', GATEWAY / 'checkout' / 'decomp-mcp-gateway'):
        if path.is_file() and b'deep-judge-score' in path.read_bytes():
            return path
    pytest.skip('the gateway with deep-judge-score is not built (cd gateway && cargo build --release)')


@pytest.fixture(scope='module')
def demo(tmp_path_factory):
    console = consoles.get('n64')
    if missing := _missing(console):
        pytest.skip(f"the N64 demo needs {', '.join(missing)}")
    folder = ROOT / 'projects' / console.demo
    key = folder / 'build' / 'demo.json'
    if not key.exists():
        subprocess.run(['python3', str(folder / 'build.py')], check=True)
    built = json.loads(key.read_text())
    work = tmp_path_factory.mktemp('judge')
    net = RomNetwork(work / 'app.db', work)
    # The import's runtime observations run the reference emulator for up to 15 minutes; judging does not read them.
    from decompnet.consoles.n64 import emulator
    patch = pytest.MonkeyPatch()
    patch.setattr(emulator, 'installed', lambda *a, **k: None)
    try:
        slug = net.import_rom(folder / 'build' / built['game'], confirmed=True, log=lambda *_: None)
    finally:
        patch.undo()
    return net, slug, built['symbols']


def app_score(net, slug, name, source):
    """What the app's judging core says: None (no score), or 0 for a match and else max(1, the diff's score)."""
    proj, fn = net.project_row(slug), net._function(name, slug)
    ctx = net._context(proj['id'], fn['unit'])
    result = net._compile(proj, ctx['header'], source, fn)
    if not result.ok:
        return None
    cand, verdict, _ = net._evaluate(fn, proj, result.obj)
    if cand is None:
        return None
    d = scoring.diff(net._target_obj(fn, proj), cand)
    return 0 if verdict else max(1, d.score)


class Native:
    def __init__(self, plan_path):
        self.process = subprocess.Popen([str(_gateway()), 'deep-judge-score', '--judge-plan', plan_path], stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, text=True, bufsize=1)

    def score(self, source):
        self.process.stdin.write(json.dumps({'source': source}) + '\n')
        self.process.stdin.flush()
        return json.loads(self.process.stdout.readline())

    def close(self):
        self.process.stdin.close()
        self.process.wait(timeout=10)


def variants(source, name):
    """The candidate shapes a search sends: the draft itself, small rewrites that score differently, a near-match."""
    yield source
    yield source.replace('-v : v', '-v : v + 1')
    yield source.replace('return', 'return 0 +', 1)
    yield re.sub(r'\bint\b', 'int', source, count=1) + '\nstatic int unused_helper(int a) { return a; }\n'
    yield source.replace(';', ';\n    ', 1)
    yield source.replace('(sum << 5) + sum', '(sum << 4) + sum')
    yield source.replace('(sum << 5) + sum', 'sum * 33')
    yield 'int broken( {'  # does not compile
    yield source + '\n__asm__("nop");\n'  # refused by the source check
    yield source + '\n#pragma once\n'
    yield source.replace('int ', 'unsigned int ', 1)


def test_the_native_score_is_the_apps_score(demo):
    net, slug, symbols = demo
    checked = {'scored': 0, 'none': 0, 'declined': 0}
    for function in ('abs_s32', 'checksum_save'):
        name, source = _function(net, slug, symbols, function)
        prepared = deep_judge_plan.prepare(net, slug, name)
        if prepared is None:
            pytest.skip('the native judge is not eligible for this project here')
        plan_path, stage = prepared
        native = Native(plan_path)
        try:
            for candidate in variants(source, name):
                answer, expected = native.score(candidate), app_score(net, slug, name, candidate)
                if answer['result'] == 'scored':
                    assert answer['score'] == expected, (function, candidate, answer, expected)
                    assert answer['exact'] == (expected == 0)
                    checked['scored'] += 1
                elif answer['result'] in ('rejected', 'failed'):
                    # what the native path says has no score, the app has none for either (it refuses the same C)
                    assert expected is None, (function, candidate, answer, expected)
                    checked['none'] += 1
                else:
                    checked['declined'] += 1
        finally:
            native.close()
            import shutil
            shutil.rmtree(stage, ignore_errors=True)
    assert checked['scored'] >= 6 and checked['none'] >= 3, checked


def test_a_plan_is_declined_for_what_the_native_path_cannot_reproduce(demo, monkeypatch):
    net, slug, symbols = demo
    name, _ = _function(net, slug, symbols, 'abs_s32')
    monkeypatch.setitem(net.links, slug, object())
    monkeypatch.delenv('DECOMP_RUST_ROOM_JUDGE', raising=False)
    prepared = deep_judge_plan.prepare(net, slug, name)
    if prepared is not None:
        import shutil
        shutil.rmtree(prepared[1], ignore_errors=True)
    monkeypatch.setenv('DECOMP_RUST_ROOM_JUDGE', 'off')
    assert deep_judge_plan.prepare(net, slug, name) is None  # opted out: the app judges rooms
    monkeypatch.delenv('DECOMP_RUST_ROOM_JUDGE', raising=False)
    monkeypatch.setattr(net, 'fork_slug', lambda s: s)
    assert deep_judge_plan.prepare(net, slug, name) is None  # fork-mode rooms are still declined


def test_a_c_source_of_a_toolchain_that_retries_as_cplusplus_gets_a_plan_that_says_so(demo, monkeypatch):
    """What the app compiles as C stays C, and what it retries as C++ it retries: the plan carries the flag, it is not declined."""
    from decompnet.network import Network
    net, slug, symbols = demo
    name, _ = _function(net, slug, symbols, 'abs_s32')
    real = Network._invocation

    def invocation(proj, fn):
        cfg, inv = real(proj, fn)
        return cfg, dataclasses.replace(inv, cplusplus=True, source_extension='c')

    for plain in (True, False):
        if not plain:
            monkeypatch.setattr(Network, '_invocation', staticmethod(invocation))
        prepared, why = deep_judge_plan.prepare_explained(net, slug, name)
        if prepared is None:
            pytest.skip(f'the native judge is not eligible for this project here ({why})')
        plan_path, stage = prepared
        try:
            plan = json.loads(Path(plan_path).read_text())
            _, inv = Network._invocation(net.project_row(slug), net._function(name, slug))
            assert plan['cplusplus_retry'] == bool(inv.cplusplus and inv.source_extension == 'c')
            assert why == ''
        finally:
            import shutil
            shutil.rmtree(stage, ignore_errors=True)
    assert plan['cplusplus_retry'] is True  # the second pass ran with a C++-retrying toolchain


def test_the_reason_a_function_has_no_plan_is_named(demo, monkeypatch):
    net, slug, symbols = demo
    name, _ = _function(net, slug, symbols, 'abs_s32')
    monkeypatch.setitem(net.links, slug, object())
    monkeypatch.setenv('DECOMP_RUST_ROOM_JUDGE', 'off')
    result, why = deep_judge_plan.prepare_explained(net, slug, name)
    assert result is None and 'rooms' in why


def test_the_plan_is_what_the_apps_compile_would_run(demo):
    net, slug, symbols = demo
    name, _ = _function(net, slug, symbols, 'abs_s32')
    prepared = deep_judge_plan.prepare(net, slug, name)
    if prepared is None:
        pytest.skip('the native judge is not eligible for this project here')
    plan_path, stage = prepared
    try:
        plan = json.loads(Path(plan_path).read_text())
        proj, fn = net.project_row(slug), net._function(name, slug)
        from decompnet.network import Network
        _, invocation = Network._invocation(proj, fn)
        assert plan['argv'] == list(invocation.cmd) and plan['source_name'] == f'func.{invocation.source_extension}'
        assert (Path(plan['include']) / 'context.h').read_text() == net._context(proj['id'], fn['unit'])['header']
        assert plan['rom_offset'] == fn['rom_offset'] and plan['target']['name'] == name
        assert plan['version'] == 1 and plan['project_inputs']['image']
    finally:
        import shutil
        shutil.rmtree(stage, ignore_errors=True)


def test_the_deep_permute_process_judges_natively_and_the_app_records_what_could_be_kept(demo):
    """The whole child on the demo game: native judging for the misses, the app's judge for what beats the draft."""
    import sys

    net, slug, symbols = demo
    name, source = _function(net, slug, symbols, 'checksum_save')
    agent, _ = net.local_agent('native-judge-agent')
    net.claim(agent, slug, name)
    net.attempt(agent, name, source.replace('(sum << 5) + sum', '(sum << 4) + sum'), slug)  # a saved draft that is not a match
    net.release(agent, name, '', slug)
    fn = net._function(name, slug)
    assert fn['status'] == 'open' and fn['best_source']
    prepared = deep_judge_plan.prepare(net, slug, name)
    if prepared is None:
        pytest.skip('the native judge is not eligible for this project here')
    plan_path, stage = prepared
    judge = [sys.executable, '-m', 'decompnet.app.deep_judge_worker', '--db', str(net.store.path), '--workspace', str(net.workspace),
             '--slug', slug, '--function', name]
    try:
        child = subprocess.Popen([str(_gateway()), 'deep-permute', '--project-db', net.project_store(fn['project_id']).path, '--function', str(fn['id']),
                                  '--minutes', '1', '--max-variants', '40', '--profile', '1', '--workers', '2', '--judge', 'rust',
                                  '--judge-plan', plan_path, '--judge-argv', json.dumps(judge)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)  # (closing stdin stops it)
        try:
            lines = []
            for line in child.stdout:
                lines.append(line)
                if '"type":"done"' in line.replace(' ', ''):
                    break
        finally:
            child.stdin.close()
            err = child.stderr.read()
            child.wait(timeout=30)
        run = type('Run', (), {'stdout': ''.join(lines), 'stderr': err})
    finally:
        import shutil
        shutil.rmtree(stage, ignore_errors=True)
    events = [json.loads(line) for line in run.stdout.splitlines() if line.startswith('{')]
    assert events[0]['type'] == 'start' and events[-1]['type'] == 'done', (run.stdout, run.stderr)
    assert events[-1]['reason'] != 'error', events[-1]
    assert events[-1]['tried'] >= 1, (events[-1], run.stderr[-1500:])
    # the summary line says how the candidates were judged: some natively, none disagreeing with the app
    judged = re.search(r'deep judge: native (\d+) judged here', run.stderr)
    assert judged and int(judged[1]) >= 1, run.stderr
    assert ' 0 disagreements' in run.stderr, run.stderr


def test_a_function_longer_than_the_gateway_compares_has_no_native_comparison(monkeypatch):
    # a 9,500-instruction N64 function: its deep judge plan made the gateway exit ("the target cannot be compared natively")
    from decompnet.elfobj import FunctionObj
    monkeypatch.setattr(scoring, '_native_mips_decoder_compatible', lambda: True)
    small = FunctionObj('f', 'mips', True, bytes(scoring.NATIVE_MIPS_MAX_CODE), [])
    large = FunctionObj('f', 'mips', True, bytes(scoring.NATIVE_MIPS_MAX_CODE + 4), [])
    assert scoring.native_mips_comparison(small, small)
    assert not scoring.native_mips_comparison(large, large)
    assert not scoring.native_mips_comparison(small, large)


def test_staged_include_cache_reuses_headers_invalidates_on_change_and_survives_stage_rmtree(tmp_path, monkeypatch):
    """Cached `include/` dirs avoid repeated `shutil.copytree` + CRLF scans, invalidate on header/include edits, and survive `rmtree(stage)`."""
    import shutil
    import types

    from decompnet import compiler
    from decompnet.elfobj import FunctionObj
    from decompnet.network import Network
    from decompnet.rom import match
    from decompnet.rom.symbols import Symbol, SymbolTable

    deep_judge_plan.clear_caches()
    inc_src = tmp_path / 'sdk_inc'
    (inc_src / 'sub').mkdir(parents=True)
    (inc_src / 'sub' / 'types.h').write_bytes(b'#define A 1 \\\r\n  + 2\r\n')
    proj_root = tmp_path / 'proj'
    proj_root.mkdir()

    copy_calls = []
    real_copytree = shutil.copytree

    def counting_copytree(*args, **kwargs):
        if args and args[0] == inc_src:
            copy_calls.append(args[0])
        return real_copytree(*args, **kwargs)

    monkeypatch.setattr(shutil, 'copytree', counting_copytree)
    monkeypatch.setattr(scoring, 'native_mips_comparison', lambda *a, **k: True)
    monkeypatch.setattr(compiler, '_sandbox_mode', lambda inv: 'none')
    monkeypatch.setattr(compiler, '_wrap', lambda inv, stage, cmd: list(cmd))

    state = {'header': 'typedef int s32;\n'}
    syms = SymbolTable([Symbol('f0', 0x80001000, 8, 'func')])

    class FakeNet:
        links = {}

        def project_row(self, slug):
            return {'id': 1, 'slug': slug, 'root': str(proj_root), 'arch': 'mips', 'config': '{"rom":{"file":"game.z64"},"segments":[]}'}

        def _function(self, name, slug):
            return {'id': 10, 'name': name, 'unit': 'u0', 'rom_offset': 0x1000, 'vram': 0x80001000, 'meta': '{}'}

        def fork_slug(self, slug):
            return None

        def is_rom(self, proj):
            return True

        def console(self, proj):
            return types.SimpleNamespace(name='N64', rust_desktop_judge=True)

        def _rom_target(self, fn):
            return match.RomTarget(fn['name'], 0x80001000, b'\x03\xe0\x00\x08\x00\x00\x00\x00', True)

        def _target_obj(self, fn, proj):
            return FunctionObj(fn['name'], 'mips', True, b'\x03\xe0\x00\x08\x00\x00\x00\x00', [])

        def _context(self, project_id, unit):
            return {'header': state['header'], 'version': 1}

        def symbols(self, project_id):
            return syms

        def cfg(self, proj):
            return json.loads(proj['config'])

    inv = types.SimpleNamespace(
        include_dirs=[inc_src],
        intrinsics='',
        cmd=['cc', '-I', '{include}', '{src}', '-o', '{obj}'],
        prelude='',
        source_extension='c',
        timeout=10,
        cplusplus=False,
        wsl=False,
        linux_vm=False,
    )
    monkeypatch.setattr(Network, '_invocation', staticmethod(lambda proj, fn: ({}, inv)))
    net = FakeNet()

    # First prepare populates the base + include caches (1 copytree) and strips CRLF.
    plan1_path, stage1 = deep_judge_plan.prepare(net, 'demo', 'f0')
    plan1 = json.loads(Path(plan1_path).read_text())
    inc1 = Path(plan1['include'])
    assert len(copy_calls) == 1
    assert inc1 != stage1 / 'include'
    assert (inc1 / 'context.h').read_text() == 'typedef int s32;\n'
    assert b'\r\n' not in (inc1 / 'sub' / 'types.h').read_bytes()

    # Removing stage1 must NOT delete the shared cached include directory.
    shutil.rmtree(stage1)
    assert inc1.is_dir() and (inc1 / 'context.h').is_file()

    # Second prepare with the same header reuses the exact cached include dir with zero copytree calls.
    plan2_path, stage2 = deep_judge_plan.prepare(net, 'demo', 'f0')
    plan2 = json.loads(Path(plan2_path).read_text())
    assert Path(plan2['include']) == inc1
    assert len(copy_calls) == 1
    shutil.rmtree(stage2)

    # Changing context.h creates a new cached include dir, still reusing the cached base dir (still 1 copytree).
    state['header'] = 'typedef long s32;\n'
    plan3_path, stage3 = deep_judge_plan.prepare(net, 'demo', 'f0')
    plan3 = json.loads(Path(plan3_path).read_text())
    inc3 = Path(plan3['include'])
    assert inc3 != inc1
    assert (inc3 / 'context.h').read_text() == 'typedef long s32;\n'
    assert len(copy_calls) == 1
    shutil.rmtree(stage3)

    # Editing a file inside include_dirs invalidates the base fingerprint and re-copies.
    (inc_src / 'sub' / 'types.h').write_bytes(b'#define A 42\r\n')
    plan4_path, stage4 = deep_judge_plan.prepare(net, 'demo', 'f0')
    plan4 = json.loads(Path(plan4_path).read_text())
    inc4 = Path(plan4['include'])
    assert inc4 != inc3
    assert (inc4 / 'sub' / 'types.h').read_bytes() == b'#define A 42\n'
    assert len(copy_calls) == 2
    shutil.rmtree(stage4)


def test_project_inputs_cache_matches_pack_reader_and_invalidates_on_symbol_change(tmp_path, monkeypatch):
    """`_project_inputs` matches `PackReader.inputs` for every function and invalidates when `symbols` is rebuilt."""
    from decompnet.rom.symbols import Symbol, SymbolTable
    from decompnet.rom.verifier_link import PackReader

    deep_judge_plan.clear_caches()
    proj_root = tmp_path / 'game'
    proj_root.mkdir()
    (proj_root / 'splat.yaml').write_text('segments: []\n')

    load_calls = []
    monkeypatch.setattr('decompnet.app.engine.core._load_images', lambda net, proj: (load_calls.append(1), [(0, 0x80000000, 0x1000)])[1])
    monkeypatch.setattr('decompnet.app.engine.core._slot_images', lambda net, proj: [(0x1000, 0x2000, 0x2000, 0x80100000, 0x2100)])

    class FakeNet:
        def cfg(self, proj):
            return json.loads(proj['config'])

    net = FakeNet()
    proj = {'id': 7, 'root': str(proj_root), 'config': json.dumps({
        'rom': {'file': 'game.z64', 'sha1': 'abc123'},
        'segments': [{'name': 'main', 'rom_start': 0, 'rom_end': 0x4000, 'vram': 0x80000000}],
    })}
    fn_in_slot = {'name': 'f_slot', 'rom_offset': 0x1200}
    fn_outside = {'name': 'f_main', 'rom_offset': 0x400}
    syms1 = SymbolTable([Symbol('f_slot', 0x80001200, 16, 'func'), Symbol('f_main', 0x80000400, 8, 'func')])

    inputs1, json1 = deep_judge_plan._project_inputs(net, proj, fn_in_slot, 'mips', syms1)
    expected1 = PackReader(net, proj, fn_in_slot).inputs(syms1)
    assert inputs1 == expected1
    assert json.loads(json1) == json.loads(json.dumps(expected1))
    assert len(load_calls) == 2  # once in _project_inputs, once in uncached PackReader

    # Second function in same project/symbols reuses cached base inputs (no new _load_images call), with its own slot_images.
    inputs2, json2 = deep_judge_plan._project_inputs(net, proj, fn_outside, 'mips', syms1)
    assert len(load_calls) == 2
    assert inputs2['slot_images'] == []
    assert inputs1['slot_images'] == [(0x2000, 0x80100000, 0x2100)]
    assert inputs2 == PackReader(net, proj, fn_outside).inputs(syms1)
    assert json.loads(json2) == json.loads(json.dumps(inputs2))

    # Rebuilt SymbolTable invalidates the cache and picks up the new symbol.
    syms2 = SymbolTable([Symbol('f_slot', 0x80001200, 16, 'func'), Symbol('f_new', 0x80002000, 12, 'func')])
    inputs3, json3 = deep_judge_plan._project_inputs(net, proj, fn_in_slot, 'mips', syms2)
    assert 'f_new' in inputs3['names'] and 'f_main' not in inputs3['names']
    assert inputs3 == PackReader(net, proj, fn_in_slot).inputs(syms2)
    assert json.loads(json3) == json.loads(json.dumps(inputs3))


def test_rom_room_gets_native_plan_and_respects_env_flag_while_fork_room_is_declined(tmp_path, monkeypatch):
    """ROM-mode room projects get a native plan by default (opt-out via DECOMP_RUST_ROOM_JUDGE=off); fork-mode rooms stay declined."""
    import shutil
    import types

    from decompnet import compiler
    from decompnet.elfobj import FunctionObj
    from decompnet.network import Network
    from decompnet.rom import match
    from decompnet.rom.symbols import Symbol, SymbolTable

    deep_judge_plan.clear_caches()
    proj_root = tmp_path / 'proj'
    proj_root.mkdir()
    monkeypatch.setattr(scoring, 'native_mips_comparison', lambda *a, **k: True)
    monkeypatch.setattr(compiler, '_sandbox_mode', lambda inv: 'none')
    monkeypatch.setattr(compiler, '_wrap', lambda inv, stage, cmd: list(cmd))

    syms = SymbolTable([Symbol('f0', 0x80001000, 8, 'func')])
    state = {'fork': None, 'rom': True}

    class FakeNet:
        links = {'demo': object()}

        def project_row(self, slug):
            return {'id': 1, 'slug': slug, 'root': str(proj_root), 'arch': 'mips', 'config': '{"rom":{"file":"game.z64"},"segments":[]}'}

        def _function(self, name, slug):
            return {'id': 10, 'name': name, 'unit': 'u0', 'rom_offset': 0x1000, 'vram': 0x80001000, 'meta': '{}'}

        def fork_slug(self, slug):
            return state['fork']

        def is_rom(self, proj):
            return state['rom']

        def console(self, proj):
            return types.SimpleNamespace(name='N64', rust_desktop_judge=True)

        def _rom_target(self, fn):
            return match.RomTarget(fn['name'], 0x80001000, b'\x03\xe0\x00\x08\x00\x00\x00\x00', True)

        def _target_obj(self, fn, proj):
            return FunctionObj(fn['name'], 'mips', True, b'\x03\xe0\x00\x08\x00\x00\x00\x00', [])

        def _context(self, project_id, unit):
            return {'header': 'typedef int s32;\n', 'version': 1}

        def symbols(self, project_id):
            return syms

        def cfg(self, proj):
            return json.loads(proj['config'])

    inv = types.SimpleNamespace(
        include_dirs=[],
        intrinsics='',
        cmd=['cc', '-I', '{include}', '{src}', '-o', '{obj}'],
        prelude='',
        source_extension='c',
        timeout=10,
        cplusplus=False,
        wsl=False,
        linux_vm=False,
    )
    monkeypatch.setattr(Network, '_invocation', staticmethod(lambda proj, fn: ({}, inv)))
    net = FakeNet()

    # Default on: ROM-mode room gets a valid native plan.
    monkeypatch.delenv('DECOMP_RUST_ROOM_JUDGE', raising=False)
    prepared, why = deep_judge_plan.prepare_explained(net, 'demo', 'f0')
    assert prepared is not None and why == ''
    plan_path, stage = prepared
    try:
        plan = json.loads(Path(plan_path).read_text())
        assert plan['processor'] == 'mips' and plan['target']['name'] == 'f0'
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    # DECOMP_RUST_ROOM_JUDGE=off/0/false/no declines ROM-mode rooms.
    for off in ('off', '0', 'false', 'no', 'OFF'):
        monkeypatch.setenv('DECOMP_RUST_ROOM_JUDGE', off)
        prepared, why = deep_judge_plan.prepare_explained(net, 'demo', 'f0')
        assert prepared is None and 'rooms' in why and 'DECOMP_RUST_ROOM_JUDGE' in why

    # Fork-mode rooms are still declined even when DECOMP_RUST_ROOM_JUDGE=on.
    monkeypatch.setenv('DECOMP_RUST_ROOM_JUDGE', 'on')
    state['fork'] = 'demo'
    prepared, why = deep_judge_plan.prepare_explained(net, 'demo', 'f0')
    assert prepared is None and 'project-mode' in why

    # Non-ROM projects are still declined.
    state['fork'] = None
    state['rom'] = False
    prepared, why = deep_judge_plan.prepare_explained(net, 'demo', 'f0')
    assert prepared is None and 'imports' in why
