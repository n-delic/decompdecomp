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
    assert deep_judge_plan.prepare(net, slug, name) is None  # a room is the host's to judge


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
