"""app/deep_objdiff_plan.py and the Rust child's native objdiff judge: the plan of a project-mode (fork) function.

The pure parts (the unit's compile command read from ninja) run everywhere; the demo project (projects/demo-fork, an N64 decomp judged
by objdiff) needs the pinned KMC compiler, objdiff, git and a gateway built with the objdiff judge, and skips without them. What the
native judge says is compared with what `ForkEngine._attempt` says for the same candidates: scores equal, a compile failure is a
failure, and what it cannot decide is declined to the app's judge.
"""
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from decompnet import toolchains
from decompnet.app import deep_objdiff_plan
from decompnet.forks import project as project_module

ROOT = Path(__file__).resolve().parent.parent


class FakeProject:
    def __init__(self, output, *, make='ninja', args=None, ok=True):
        self.output, self.make, self.args, self.ok, self.ran = output, make, args, ok, []

    def objdiff_config(self):
        return {'custom_make': self.make, **({'custom_args': self.args} if self.args else {})}

    def run(self, command, log=None, timeout=None):
        self.ran.append(command)
        return self.ok, self.output


@pytest.fixture(autouse=True)
def ninja_found(monkeypatch):
    monkeypatch.setattr(project_module, '_tool', lambda name: name)


def command(output, **options):
    fp = FakeProject(output, **options)
    return deep_objdiff_plan._command(fp, None, 'build/src/game.o', 'src/game.c'), fp


def test_the_units_compile_command_keeps_its_flags_and_names_the_source_and_object_once():
    (argv, why), fp = command('python tools/compile.py src/game.c build/src/game.o -G0 -O2\n')
    assert why == '' and argv == ['python', 'tools/compile.py', '{src}', '{obj}', '-G0', '-O2']
    assert fp.ran == [['ninja', '-t', 'commands', 'build/src/game.o']]
    # the last command of the list is the object's own: earlier ones build what it needs
    (argv, why), _ = command('python gen.py headers\ncc -c src/game.c -o build/src/game.o -O2\n')
    assert argv == ['cc', '-c', '{src}', '-o', '{obj}', '-O2']
    (argv, why), _ = command('mwcceppc -c src/game.c -o=build/src/game.o\n')
    assert argv == ['mwcceppc', '-c', '{src}', '-o={obj}']


def test_dependency_files_are_not_written_by_a_candidate():
    (argv, why), _ = command('cc -MMD -MF build/src/game.o.d -MT build/src/game.o -c src/game.c -o build/src/game.o -O2\n')
    assert why == '' and argv == ['cc', '-c', '{src}', '-o', '{obj}', '-O2']


@pytest.mark.parametrize('line', [
    'cc -c src/game.c -o build/src/game.o && strip build/src/game.o',
    'cc -c src/game.c -o build/src/game.o | tee log',
    'cc -c src/other.c -o build/src/game.o',
    'cc -c src/game.c src/game.c -o build/src/game.o',
    'cc -c src/game.c -o build/src/other.o',
    "cc -c 'src/game.c",
    '',
])
def test_a_command_that_is_not_one_plain_compile_of_the_unit_is_left_to_the_app(line):
    (argv, why), _ = command(line + '\n')
    assert argv is None and why


def test_only_ninja_builds_without_arguments_are_taken():
    assert command('cc src/game.c build/src/game.o', make='make')[0][0] is None
    assert command('cc src/game.c build/src/game.o', args=['-C', 'sub'])[0][0] is None
    assert command('', ok=False)[0][0] is None


def test_the_switch(monkeypatch):
    monkeypatch.delenv('DECOMP_RUST_OBJDIFF', raising=False)
    assert deep_objdiff_plan.enabled() is False
    for value in ('on', '1', 'TRUE', 'yes'):
        monkeypatch.setenv('DECOMP_RUST_OBJDIFF', value)
        assert deep_objdiff_plan.enabled() is True
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'off')
    assert deep_objdiff_plan.enabled() is False


def test_a_function_is_not_planned_while_the_switch_is_off(monkeypatch):
    monkeypatch.delenv('DECOMP_RUST_OBJDIFF', raising=False)
    assert deep_objdiff_plan.prepare(object(), 'slug', 'f') is None


# ---------------------------------------------------------------------------------------------------- the demo project

def _gateway():
    """A gateway binary of this checkout that has the objdiff judge, or None."""
    for folder in ('release', 'debug'):
        path = ROOT / 'gateway' / 'target' / folder / 'decomp-mcp-gateway'
        if path.is_file():
            help_text = subprocess.run([str(path), 'deep-permute', '--help'], capture_output=True, text=True, check=False)
            if 'objdiff' in help_text.stdout + help_text.stderr:
                return path
    return None


needs_demo = pytest.mark.skipif(
    toolchains.installed('gcc-2.7.2-kmc') is None or toolchains.installed('objdiff-cli') is None or not shutil.which('git')
    or not shutil.which('ninja') or _gateway() is None,
    reason='needs gcc-2.7.2-kmc, objdiff-cli, git, ninja and a gateway built with the objdiff judge')

MUTATIONS = [(r'\+', '-'), (r'<(?!=)', '<='), (r'>(?!=)', '>='), (r'==', '!='), (r'&&', '||'), (r'\b0\b', '1'), (r'\*', '+')]


def _candidates(code):
    import re

    out = [code]
    body = code.index('{')
    for pattern, replacement in MUTATIONS:
        hit = re.search(pattern, code[body:])
        if hit:
            at = body + hit.start()
            out.append(code[:at] + replacement + code[at + len(hit.group(0)):])
    lines = code.split('\n')
    statements = [i for i, line in enumerate(lines) if line.strip().endswith(';') and not line.strip().startswith('return') and i > 0]
    out.append('\n'.join(lines[:statements[0]] + lines[statements[0] + 1:]))  # a statement dropped
    out.append(code.replace('{', '{\n    int unused = undefined_symbol_xyz;', 1))  # does not compile
    out.append(code.replace('{', '{\n    volatile int pad = 0;', 1))  # an extra local
    return out


@pytest.fixture(scope='module')
def fork(tmp_path_factory):
    from decompnet.app.engine import RomNetwork

    base = tmp_path_factory.mktemp('objdiff-fork')
    upstream = base / 'upstream'
    shutil.copytree(ROOT / 'projects' / 'demo-fork', upstream)
    environment = {'GIT_AUTHOR_NAME': 't', 'GIT_AUTHOR_EMAIL': 't@t', 'GIT_COMMITTER_NAME': 't', 'GIT_COMMITTER_EMAIL': 't@t',
                   'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'HOME': str(upstream)}
    for args in (['init', '-q', '-b', 'main'], ['add', '-A'], ['commit', '-q', '-m', 'initial']):
        subprocess.run(['git', *args], cwd=upstream, check=True, capture_output=True, env=environment)
    (base / 'work').mkdir()
    net = RomNetwork(base / 'app.db', base / 'work')
    slug = net.forks.clone(str(upstream), name='Demo Quest decomp', platform='n64', log=lambda *_: None)
    rom = ROOT / 'src' / 'decompnet' / 'app' / 'static' / 'demo' / 'demo-quest-64.z64'
    net.forks.setup(slug, rom.read_bytes(), 'demo.z64', log=lambda *_: None)
    return net, slug


@needs_demo
def test_the_plan_of_the_demo_functions_draft_names_what_the_native_judge_needs(fork, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'on')
    net, slug = fork
    plan, why = deep_objdiff_plan.prepare_explained(net, slug, 'player_take_damage')
    assert why == '' and plan is not None
    path, stage = plan
    try:
        data = json.loads(Path(path).read_text())
        block = data['objdiff']
        assert data['processor'] == 'objdiff' and data['argv'].count('{src}') == 1 and data['argv'].count('{obj}') == 1
        assert block['symbol'] == 'player_take_damage' and block['source_token'] == 'src/game.c'
        assert block['before'][block['start']:block['end']].strip() == (Path(stage) / 'draft.c').read_text().strip()
        assert 'clamp_s32' in block['protected'] and 'player_take_damage' not in block['protected']
        assert Path(block['target']).is_file() and Path(block['exe']).is_file()
        # a function whose definition is not in the file yet has no draft to search from
        none, reason = deep_objdiff_plan.prepare_explained(net, slug, 'lerp')
        assert none is None and 'definition' in reason
    finally:
        shutil.rmtree(stage, ignore_errors=True)


@needs_demo
def test_the_native_judge_scores_candidates_as_the_apps_fork_judge_does(fork, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'on')
    net, slug = fork
    agent, _ = net.local_agent('objdiff-parity')
    plan, _why = deep_objdiff_plan.prepare_explained(net, slug, 'player_take_damage')
    path, stage = plan
    try:
        draft = (Path(stage) / 'draft.c').read_text()
        candidates = _candidates(draft)
        lines = ''.join(json.dumps({'source': candidate}) + '\n' for candidate in candidates)
        done = subprocess.run([str(_gateway()), 'deep-judge-score', '--judge-plan', path], input=lines, capture_output=True, text=True, timeout=600)
        native = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
        assert len(native) == len(candidates), done.stderr[-500:]
        scored = 0
        for candidate, verdict in zip(candidates, native):
            # (diagnostic: scored without keeping a match in the project, as the permuter's tries are)
            result = net.forks._attempt(agent, slug, 'player_take_damage', candidate, keep=False, quiet=10**9, diagnostic=True)
            if verdict['result'] == 'scored':
                scored += 1
                # an exact match is the app's to confirm (constants it loads, linked images): the native judge only says 'exact'
                assert verdict['score'] == result['score'] or (verdict['exact'] and result['score'] in (0, 1)), (candidate, verdict, result)
            elif verdict['result'] in ('failed', 'rejected'):
                assert result['score'] is None, (candidate, verdict, result)
        assert scored >= 5
        assert any(verdict['result'] == 'failed' for verdict in native), 'the broken candidate did not compile'
    finally:
        shutil.rmtree(stage, ignore_errors=True)


@needs_demo
def test_a_candidate_that_is_not_one_function_definition_is_left_to_the_app(fork, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'on')
    net, slug = fork
    plan, _why = deep_objdiff_plan.prepare_explained(net, slug, 'player_take_damage')
    path, stage = plan
    try:
        draft = (Path(stage) / 'draft.c').read_text()
        sources = [f'#include "game.h"\n{draft}', f's32 helper(s32 a);\n{draft}', f'// note\n{draft}', draft.replace('{', '{ asm("nop");', 1),
                   draft + '\ns32 other(void) { return 0; }\n']
        lines = ''.join(json.dumps({'source': source}) + '\n' for source in sources)
        done = subprocess.run([str(_gateway()), 'deep-judge-score', '--judge-plan', path], input=lines, capture_output=True, text=True, timeout=600)
        verdicts = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
        results = [verdict['result'] for verdict in verdicts]
        assert results[3] in ('declined', 'rejected'), verdicts[3]  # (the source check refuses assembly, as the app's compile does)
        assert results[:3] + results[4:] == ['declined'] * 4, verdicts
        assert all('score' not in verdict for verdict in verdicts)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
