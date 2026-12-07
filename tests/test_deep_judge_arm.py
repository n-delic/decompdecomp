"""The native deep judge for Game Boy Advance (gateway/src/deep_arm.rs) against the app's own judge, on the GBA demo game.

The native path answers only misses: each one must score what the app scores, and the original's own bytes must be declined to
the app. Skipped without the demo's compiler or a built gateway."""
import json
import re
import shutil
import subprocess
import sys

import pytest

from decompnet import consoles
from decompnet.app import deep_judge_plan
from decompnet.app.engine import RomNetwork

from .test_consoles import ROOT, _function, _missing
from .test_deep_judge_plan import Native, _gateway, app_score, variants

FUNCTIONS = ('abs_s32', 'checksum_save')


@pytest.fixture(scope='module')
def demo(tmp_path_factory):
    console = consoles.get('gba')
    if missing := _missing(console):
        pytest.skip(f"the GBA demo needs {', '.join(missing)}")
    if b'judge plans: mips, arm' not in _gateway().read_bytes():
        pytest.skip('the gateway cannot judge ARM yet (cd gateway && cargo build --release)')
    folder = ROOT / 'projects' / console.demo
    key = folder / 'build' / 'demo.json'
    if not key.exists():
        subprocess.run([sys.executable, str(folder / 'build.py')], check=True)
    built = json.loads(key.read_text())
    work = tmp_path_factory.mktemp('judge-gba')
    net = RomNetwork(work / 'app.db', work)
    slug = net.import_rom(folder / 'build' / built['game'], confirmed=True, log=lambda *_: None)
    return net, slug, built['symbols']


def misses(source, name):
    """Rewrites that change the code: another call, another global, extra work, a shorter or longer function."""
    head, _, body = source.partition('{')
    for extra in ('volatile int a = 1; a++;', 'extern int gUnknown_03000010; gUnknown_03000010 = 3;',
                  'extern void sub_08000100(void); sub_08000100();', 'extern void nobody_knows(void); nobody_knows();',
                  'extern int unknown_word; unknown_word++;', 'static const char text[] = "abc"; extern void sub_08000100(const char *); sub_08000100(text);',
                  f'extern void {name}_other(int *); int local[8]; {name}_other(local);'):
        yield f'{head}{{ {extra}{body}'
    yield f'{head}{{ return 0; }}'


def test_the_native_miss_score_is_the_apps_score(demo):
    net, slug, symbols = demo
    checked = {'scored': 0, 'none': 0, 'declined': 0, 'matches': 0}
    for function in FUNCTIONS:
        name, source = _function(net, slug, symbols, function)
        prepared, why = deep_judge_plan.prepare_explained(net, slug, name)
        assert prepared is not None, why
        plan_path, stage = prepared
        native = Native(plan_path)
        try:
            for candidate in [*variants(source, name), *misses(source, name)]:
                answer, expected = native.score(candidate), app_score(net, slug, name, candidate)
                if answer['result'] == 'scored':
                    assert not answer['exact']
                    assert answer['score'] == expected, (name, candidate, answer, expected)
                    checked['scored'] += 1
                elif answer['result'] in ('rejected', 'failed'):
                    assert expected is None, (name, candidate, answer, expected)
                    checked['none'] += 1
                else:
                    checked['declined'] += 1
                    checked['matches'] += expected == 0
                    assert 'original' in answer.get('why', '') or expected != 0, (name, candidate, answer)
                # a match is never the native path's to call
                assert expected != 0 or answer['result'] == 'declined', (name, candidate, answer)
        finally:
            native.close()
            shutil.rmtree(stage, ignore_errors=True)
    assert checked['scored'] >= 8 and checked['none'] >= 3 and checked['matches'] >= 1, checked


def test_the_deep_permute_process_judges_a_gba_function_natively(demo):
    net, slug, symbols = demo
    name, source = _function(net, slug, symbols, 'checksum_save')
    agent, _ = net.local_agent('native-judge-agent')
    net.claim(agent, slug, name)
    net.attempt(agent, name, source.replace('(sum << 5) + sum', '(sum << 4) + sum'), slug)
    net.release(agent, name, '', slug)
    fn = net._function(name, slug)
    assert fn['status'] == 'open' and fn['best_source']
    plan_path, stage = deep_judge_plan.prepare(net, slug, name)
    judge = [sys.executable, '-m', 'decompnet.app.deep_judge_worker', '--db', str(net.store.path), '--workspace', str(net.workspace),
             '--slug', slug, '--function', name]
    try:
        child = subprocess.Popen([str(_gateway()), 'deep-permute', '--project-db', net.project_store(fn['project_id']).path, '--function',
                                  str(fn['id']), '--minutes', '1', '--max-variants', '40', '--profile', '1', '--workers', '2',
                                  '--judge', 'rust', '--judge-plan', plan_path, '--judge-argv', json.dumps(judge)],
                                 stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        lines = []
        try:
            for line in child.stdout:
                lines.append(line)
                if '"type":"done"' in line.replace(' ', ''):
                    break
        finally:
            child.stdin.close()
            err = child.stderr.read()
            child.wait(timeout=30)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    events = [json.loads(line) for line in lines if line.startswith('{')]
    assert events[-1]['type'] == 'done' and events[-1]['reason'] != 'error', (events, err)
    judged = re.search(r'deep judge: native (\d+) judged here', err)
    assert judged and int(judged[1]) >= 1, err
    assert ' 0 disagreements' in err, err
