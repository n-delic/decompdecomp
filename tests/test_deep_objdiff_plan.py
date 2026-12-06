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
        self.root = Path('/project')

    def objdiff_config(self):
        return {'custom_make': self.make, **({'custom_args': self.args} if self.args else {})}

    def _build_dir(self):
        return '.'

    def _docker_only_macos(self):
        return False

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
    assert why == '' and argv == [['python', 'tools/compile.py', '{src}', '{obj}', '-G0', '-O2']]
    assert fp.ran == [['ninja', '-t', 'commands', 'build/src/game.o']]
    # the last command of the list is the object's own: earlier ones build what it needs
    (argv, why), _ = command('python gen.py headers\ncc -c src/game.c -o build/src/game.o -O2\n')
    assert argv == [['cc', '-c', '{src}', '-o', '{obj}', '-O2']]
    (argv, why), _ = command('mwcceppc -c src/game.c -o=build/src/game.o\n')
    assert argv == [['mwcceppc', '-c', '{src}', '-o={obj}']]


def test_dependency_files_are_not_written_by_a_candidate():
    (argv, why), _ = command('cc -MMD -MF build/src/game.o.d -MT build/src/game.o -c src/game.c -o build/src/game.o -O2\n')
    assert why == '' and argv == [['cc', '-c', '{src}', '-o', '{obj}', '-O2']]


@pytest.mark.parametrize('line', [
    'cc -c src/game.c -o build/src/game.o | tee log',
    'cc -c src/game.c -o build/src/game.o || true',
    'cc -c src/game.c -o build/src/game.o; strip build/src/game.o',
    'cc -c src/game.c -o build/src/game.o > log 2>&1',
    'cc -c src/game.c -o build/src/game.o && sha1sum -c game.sha1',
    'cc -c src/game.c -o build/src/game.o && strip build/other.o',
    'cc -c src/game.c -o build/src/game.o && python3 tools/other.py build/src/game.o',
    'cc -c src/game.c -o build/src/game.o && python3 ../elsewhere/set_o32abi_bit.py build/src/game.o',
    'cc -c src/game.c -o build/src/game.o && rm -f build/src/game.o',
    '(export A=b; cc -c src/game.c -o build/src/game.o; strip build/src/game.o)',
    'cc -c src/game.c -o build/src/game.o &&',
    'cc -c src/other.c -o build/src/game.o',
    'cc -c src/game.c src/game.c -o build/src/game.o',
    'cc -c src/game.c -o build/src/other.o',
    "cc -c 'src/game.c",
    '',
])
def test_a_command_that_is_not_one_plain_compile_of_the_unit_is_left_to_the_app(line):
    (argv, why), _ = command(line + '\n')
    assert argv is None and why


def test_the_usual_n64_two_step_compiles_run_their_later_steps_on_the_private_object():
    # IDO: the compile, then the ABI bit set on the object
    (steps, why), _ = command('tools/ido/cc -c -O2 -o build/src/game.o src/game.c && python3 tools/set_o32abi_bit.py build/src/game.o\n')
    assert why == '' and steps == [['tools/ido/cc', '-c', '-O2', '-o', '{obj}', '{src}'], ['python3', 'tools/set_o32abi_bit.py', '{obj}']]
    # GCC 2.7.2 with its own COMPILER_PATH, then strip: the variables become `env`, which needs no shell
    (steps, why), _ = command('(export COMPILER_PATH=tools/gcc; tools/gcc/gcc -c -G0 -o build/src/game.o src/game.c) && '
                              'mips-linux-gnu-strip build/src/game.o -N dummy\n')
    assert why == '' and steps == [['env', 'COMPILER_PATH=tools/gcc', 'tools/gcc/gcc', '-c', '-G0', '-o', '{obj}', '{src}'],
                                   ['mips-linux-gnu-strip', '{obj}', '-N', 'dummy']]
    (steps, why), _ = command('COMPILER_PATH=tools/gcc tools/gcc/gcc -c -o build/src/game.o src/game.c\n')
    assert why == '' and steps == [['env', 'COMPILER_PATH=tools/gcc', 'tools/gcc/gcc', '-c', '-o', '{obj}', '{src}']]
    # cpp, cc1 and as with intermediate files named after the object: those become private too
    (steps, why), _ = command('mips-linux-gnu-cpp -MD -MF build/src/game.o.d -MT build/src/game.o -o build/src/game.o.i src/game.c && '
                              'wibo tools/bin/cc1n64.exe -O2 build/src/game.o.i -o build/src/game.o.s && '
                              'python3 tools/modern-asn64/modern-asn64.py mips-linux-gnu-as build/src/game.o.s -I. -o build/src/game.o\n')
    assert why == '' and steps == [['mips-linux-gnu-cpp', '-o', '{obj}.i', '{src}'],
                                   ['wibo', 'tools/bin/cc1n64.exe', '-O2', '{obj}.i', '-o', '{obj}.s'],
                                   ['python3', 'tools/modern-asn64/modern-asn64.py', 'mips-linux-gnu-as', '{obj}.s', '-I.', '-o', '{obj}']]


def test_a_compile_whose_program_is_not_installed_is_named(tmp_path):
    (tmp_path / 'tools').mkdir()
    (tmp_path / 'tools' / 'cc').write_text('')
    assert deep_objdiff_plan._missing_program([['env', 'A=b', 'tools/cc', '-c'], ['sh', '-c', 'true']], tmp_path) is None
    assert deep_objdiff_plan._missing_program([['tools/cc'], ['no-such-cpp-anywhere', 'x']], tmp_path) == 'no-such-cpp-anywhere'


class FakeUnit:
    def __init__(self, root, scaffold_dir=None):
        self.source, self.base, self.scaffold, self.scaffold_dir = 'src/cand/a.c', root / 'build/src/cand/a.o', True, scaffold_dir


class ScaffoldProject(FakeProject):
    def __init__(self, root, manifest_text, outputs):
        super().__init__('')
        self.root, self.outputs = root, outputs
        root.mkdir(parents=True, exist_ok=True)
        (root / 'build.ninja').write_text(manifest_text)
        (root / 'src/cand').mkdir(parents=True)
        (root / 'src/cand/a.c').write_text('int f(void) { return 0; }\n')

    def run(self, command, log=None, timeout=None):
        self.ran.append(command)
        return self.outputs.pop(0)


def test_a_candidate_scaffold_unit_is_compiled_by_the_projects_c_rule_as_the_app_builds_it(tmp_path):
    rules = 'rule cc\n  command = cc -c $in -o $out\nbuild build/src/x.o: cc src/x.c\n'
    fp = ScaffoldProject(tmp_path, rules, [(True, 'cc -c src/cand/a.c -o build/src/cand/a.o\n')])
    steps, why = deep_objdiff_plan._scaffold_command(fp, FakeUnit(tmp_path), 'build/src/cand/a.o')
    assert why == '' and steps == [['cc', '-c', '{src}', '-o', '{obj}']]
    assert fp.ran[0][1] == '-f' and fp.ran[0][2].endswith('candidate.ninja'), 'the same temporary manifest as the app\'s build'
    assert not list((tmp_path / '.decomp-wtf').iterdir()), 'the manifest is removed again'
    # two rules for the object: the project's own graph, as the app falls back to
    fp = ScaffoldProject(tmp_path / 'two', rules, [(False, 'ninja: error: multiple rules generate build/src/cand/a.o'),
                                                   (False, 'ninja: error: multiple rules generate build/src/cand/a.o'),
                                                   (True, 'cc -c src/cand/a.c -o build/src/cand/a.o\n')])
    steps, why = deep_objdiff_plan._scaffold_command(fp, FakeUnit(tmp_path / 'two'), 'build/src/cand/a.o')
    assert steps == [['cc', '-c', '{src}', '-o', '{obj}']] and '-f' not in fp.ran[-1]
    # no C rule and no edge in the graph: the app's build fails too
    fp = ScaffoldProject(tmp_path / 'none', 'rule as\n  command = as $in -o $out\n', [(True, 'input: phony\n')])
    assert deep_objdiff_plan._scaffold_command(fp, FakeUnit(tmp_path / 'none'), 'build/src/cand/a.o')[0] is None
    assert deep_objdiff_plan._scaffold_command(fp, FakeUnit(tmp_path / 'none', 'sub'), 'build/src/cand/a.o')[0] is None


def test_only_ninja_builds_without_arguments_are_taken():
    assert command('cc src/game.c build/src/game.o', make='build.sh')[0][0] is None
    assert command('cc src/game.c build/src/game.o', args=['-C', 'sub'])[0][0] is None
    assert command('', ok=False)[0][0] is None


def test_a_project_built_by_neither_ninja_nor_make_is_refused_before_its_unit_is_built(monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', '1')

    class Unit:
        name, base, source, target, scaffold, scaffold_dir, mappings = 'u', Path('/p/build/u.o'), 'src/u.c', Path('/t.o'), False, None, None

    class Engine:
        def get(self, slug):
            return {}, FakeProject('', make='build.sh'), {}

        def _meta(self, fn):
            return {}

        def _baseline(self, *args):
            raise AssertionError('the unit was built before the plan was refused')

    class Net:
        links = ()
        forks = Engine()

        def _function(self, name, slug):
            return {'unit': 'u'}

    monkeypatch.setattr(FakeProject, 'unit', lambda self, name: Unit(), raising=False)
    from decompnet.app import deep_judge_plan
    assert deep_objdiff_plan.prepare(Net(), 'slug', 'f') is None
    assert 'neither ninja nor make' in deep_judge_plan._LAST.why


MAKEFILE = """\
all: build/src/game.o

build/include/gen.h: tools/gen.txt
\tmkdir -p build/include
\tcp tools/gen.txt build/include/gen.h

build/src/%.o: src/%.c build/include/gen.h
\t@mkdir -p $(dir $@)
\t@printf "[CC] $<\\n"
\tgcc -fsyntax-only -MMD -MF $@.d -MT $@ $<
\texport COMPILER_PATH=tools && tools/cc -c -O2 \\
\t\t-o $@ $<
\tstrip $@ -N $<
"""


class MakeProject(FakeProject):
    """A make-built project on disk (already built): the dry run is make's own, in the project's folder."""

    def __init__(self, root, makefile=MAKEFILE):
        super().__init__('', make='make')
        self.root = root
        for folder in ('src', 'tools', 'build/src', 'build/include'):
            (root / folder).mkdir(parents=True, exist_ok=True)
        (root / 'Makefile').write_text(makefile)
        (root / 'tools/gen.txt').write_text('#define X 1\n')
        (root / 'tools/cc').write_text('')
        (root / 'src/game.c').write_text('int f(void) { return 0; }\n')
        (root / 'build/include/gen.h').write_text('#define X 1\n')
        (root / 'build/src/game.o').write_text('')
        for name in ('tools/gen.txt', 'tools/cc', 'src/game.c', 'Makefile'):
            os.utime(root / name, (1_000_000, 1_000_000))  # older than what is built from them

    def build_invocation(self, cmd, log=None, platform=None):
        return cmd, dict(os.environ)


needs_make = pytest.mark.skipif(shutil.which('make') is None, reason='make is not installed')


def _tree(root):
    return {str(p): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None) for p in sorted(root.rglob('*'))}


def _plain(step):
    """A step without its `env` and variables, the programs by name."""
    words = [word for word in step if word != 'env' and not deep_objdiff_plan.ASSIGNMENT.match(word)]
    return [Path(words[0]).name if os.path.isabs(words[0]) else words[0], *words[1:]]


@needs_make
def test_a_make_projects_recipe_is_read_from_a_dry_run_that_writes_nothing(tmp_path):
    fp = MakeProject(tmp_path)
    before = _tree(tmp_path)
    steps, why = deep_objdiff_plan._command(fp, None, 'build/src/game.o', 'src/game.c')
    assert _tree(tmp_path) == before, 'the dry run wrote into the tree'
    assert why == ''
    # the messages and the existing folder are left out, the header (up to date) is not rebuilt, the check runs on the
    # private source, the export is the compile's, and strip keeps the symbol name it is given
    assert [_plain(step) for step in steps] == [['gcc', '-fsyntax-only', '{src}'], ['tools/cc', '-c', '-O2', '-o', '{obj}', '{src}'],
                                                ['strip', '{obj}', '-N', 'src/game.c']], steps
    assert steps[1][0] == 'env' and 'COMPILER_PATH=tools' in steps[1]


@needs_make
@pytest.mark.parametrize('recipe, reason', [
    ('\t$(MAKE) -C sub\n', 'recursive make'),
    ('\tmkdir -p build/other\n\ttools/cc -c -o $@ $<\n', 'folder that is not there'),
    ('\ttools/cc -c -o $@ $< > log\n', 'more than plain commands'),
    ('\ttools/cc -c -o $@ $$(cat flags) $<\n', 'shell expansions'),
    ('\ttools/cc -c -o $@ $< && sha1sum game.sha1\n', 'not a known object tool'),
])
def test_a_make_recipe_that_cannot_be_reproduced_exactly_is_left_to_the_app(tmp_path, recipe, reason):
    makefile = MAKEFILE[:MAKEFILE.index('build/src/%.o')] + 'build/src/%.o: src/%.c\n' + recipe
    fp = MakeProject(tmp_path, makefile)
    (tmp_path / 'sub').mkdir()
    (tmp_path / 'sub/Makefile').write_text('all:\n\ttrue\n')
    before = _tree(tmp_path)
    steps, why = deep_objdiff_plan._command(fp, None, 'build/src/game.o', 'src/game.c')
    assert steps is None and reason in why, why
    assert _tree(tmp_path) == before


@needs_make
def test_a_make_object_with_no_rule_or_built_in_another_folder_is_left_to_the_app(tmp_path):
    fp = MakeProject(tmp_path)
    assert 'no recipe' in deep_objdiff_plan._command(fp, None, 'tools/gen.txt', 'src/game.c')[1]  # (not made from it)
    assert 'cannot list' in deep_objdiff_plan._command(fp, None, 'build/other.o', 'src/game.c')[1]  # (no rule at all)
    fp._build_dir = lambda: 'sub'
    assert 'another folder' in deep_objdiff_plan._command(fp, None, 'build/src/game.o', 'src/game.c')[1]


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
    # comments: on lines of their own the app leaves them out; on the definition's first line they replace the file's own
    out.append(f'// a note\n{code}\n/* after */\n')
    out.append(f'/* says what it does */ {code.lstrip()}')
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
        # a function whose definition is not in the file yet and that has no saved draft has nothing to search from
        none, reason = deep_objdiff_plan.prepare_explained(net, slug, 'lerp')
        assert none is None and 'no saved draft' in reason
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


LERP = 'f32 lerp(f32 a, f32 b, f32 t) {\n    return a + (b - a) * t;\n}\n'


@needs_demo
def test_a_function_the_file_does_not_define_yet_is_placed_where_the_app_places_it(fork, monkeypatch):
    # `_place` writes a function the file lacks where `_insert_in_order` says: the plan carries that place, and the native judge
    # scores the saved draft and its variants as the app's judge does
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'on')
    net, slug = fork
    store = net.project_store(slug)
    fn = net._function('lerp', slug)
    with store.tx() as db:
        db.execute('UPDATE functions SET best_source=? WHERE id=?', (LERP, fn['id']))
    agent, _ = net.local_agent('objdiff-parity')
    plan, why = deep_objdiff_plan.prepare_explained(net, slug, 'lerp')
    assert plan is not None, why
    path, stage = plan
    try:
        block = json.loads(Path(path).read_text())['objdiff']
        assert block['start'] == block['end'] and (Path(stage) / 'draft.c').read_text().strip() == LERP.strip()
        source_file = Path(block['cwd']) / block['source_token']
        candidates = [LERP, LERP.replace('(b - a) * t', '(b - a) * t + 1.0f'), f'// lerp\n{LERP}', LERP.replace('return', 'return 0 +')]
        lines = ''.join(json.dumps({'source': candidate}) + '\n' for candidate in candidates)
        done = subprocess.run([str(_gateway()), 'deep-judge-score', '--judge-plan', path], input=lines, capture_output=True, text=True, timeout=600)
        native = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
        assert len(native) == len(candidates), done.stderr[-500:]
        before = source_file.read_text()
        for candidate, verdict in zip(candidates, native):
            result = net.forks._attempt(agent, slug, 'lerp', candidate, keep=False, quiet=10**9, diagnostic=True)
            assert verdict['result'] == 'scored', (candidate, verdict)
            assert verdict['score'] == result['score'] or (verdict['exact'] and result['score'] in (0, 1)), (candidate, verdict, result)
        assert source_file.read_text() == before
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        with store.tx() as db:
            db.execute('UPDATE functions SET best_source=NULL WHERE id=?', (fn['id'],))


@needs_demo
def test_a_candidate_that_is_not_one_function_definition_is_left_to_the_app(fork, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_OBJDIFF', 'on')
    net, slug = fork
    plan, _why = deep_objdiff_plan.prepare_explained(net, slug, 'player_take_damage')
    path, stage = plan
    try:
        draft = (Path(stage) / 'draft.c').read_text()
        sources = [f'#include "game.h"\n{draft}', f's32 helper(s32 a);\n{draft}', draft.replace('{', '{ asm("nop");', 1),
                   draft + '\ns32 other(void) { return 0; }\n']
        lines = ''.join(json.dumps({'source': source}) + '\n' for source in sources)
        done = subprocess.run([str(_gateway()), 'deep-judge-score', '--judge-plan', path], input=lines, capture_output=True, text=True, timeout=600)
        verdicts = [json.loads(line) for line in done.stdout.splitlines() if line.strip()]
        results = [verdict['result'] for verdict in verdicts]
        assert results[2] in ('declined', 'rejected'), verdicts[2]  # (the source check refuses assembly, as the app's compile does)
        assert results[:2] + results[3:] == ['declined'] * 3, verdicts
        assert all('score' not in verdict for verdict in verdicts)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def test_a_ninja_compiles_programs_are_found_on_the_builds_path_and_carried_to_the_gateway(tmp_path):
    # the MIPS shims (mips-linux-gnu-cpp) are only on the build's PATH, never the host's: found there, the plan names them by
    # path and gives the build's variables, and the "not installed" check passes
    shims = tmp_path / 'shims'
    shims.mkdir()
    cpp = shims / 'mips-linux-gnu-cpp-shim-only'
    cpp.write_text('#!/bin/sh\n')
    cpp.chmod(0o755)

    class BuildProject(FakeProject):
        def build_invocation(self, cmd, log=None, platform=None):
            return cmd, {**os.environ, 'PATH': f'{shims}{os.pathsep}{os.environ.get("PATH", "")}', 'BUILD_ONLY': '1'}

    fp = BuildProject('mips-linux-gnu-cpp-shim-only -o build/src/game.o src/game.c\n')
    steps, why = deep_objdiff_plan._command(fp, None, 'build/src/game.o', 'src/game.c')
    assert why == '' and steps[0][0] == 'env' and 'BUILD_ONLY=1' in steps[0] and str(cpp) in steps[0]
    assert steps[0][steps[0].index(str(cpp)):] == [str(cpp), '-o', '{obj}', '{src}']
    assert deep_objdiff_plan._missing_program(steps, tmp_path) is None


ASM_PROCESSOR_MAKEFILE = """\
build/src/%.o: src/%.c
\tgcc -fsyntax-only $<
\t@printf "[CHECK] $<\\n"
\tpython3 tools/asm-processor/asm_processor.py -O2 $< > build/$<
\ttools/cc -c -O2 -o $@ build/$<
\tpython3 tools/asm-processor/asm_processor.py -O2 $< --post-process $@ \\
\t\t--assembler "mips-linux-gnu-as -march=vr4300 -I include" --asm-prelude tools/asm-processor/prelude.inc
"""


@needs_make
def test_an_asm_processor_recipe_runs_both_passes_privately_around_the_compile(tmp_path):
    # aerogauge-style: the first pass writes the compiler's input with a shell redirection; the plan gives it to the gateway as
    # that step's output, a private file the compile reads, and the second pass works on the private object
    fp = MakeProject(tmp_path, ASM_PROCESSOR_MAKEFILE)
    (tmp_path / 'tools/asm-processor').mkdir()
    (tmp_path / 'tools/asm-processor/asm_processor.py').write_text('')
    before = _tree(tmp_path)
    steps, why = deep_objdiff_plan._command(fp, None, 'build/src/game.o', 'src/game.c')
    assert _tree(tmp_path) == before and why == '', why
    assert [_plain(step) for step in steps] == [
        ['gcc', '-fsyntax-only', '{src}'],
        ['python3', 'tools/asm-processor/asm_processor.py', '-O2', '{src}', '>', '{obj}.asmproc.c'],
        ['tools/cc', '-c', '-O2', '-o', '{obj}', '{obj}.asmproc.c'],
        ['python3', 'tools/asm-processor/asm_processor.py', '-O2', '{src}', '--post-process', '{obj}', '--assembler',
         'mips-linux-gnu-as -march=vr4300 -I include', '--asm-prelude', 'tools/asm-processor/prelude.inc']], steps


@pytest.mark.parametrize('line', [
    # a redirection by anything but asm-processor's first pass, after the compile, or of the source itself
    'cc -c src/game.c -o build/src/game.o > log',
    'tools/cc -c -o build/src/game.o src/game.c && python3 tools/asm-processor/asm_processor.py -O2 src/game.c > build/x.c',
    'python3 tools/asm-processor/asm_processor.py -O2 src/game.c > src/game.c && tools/cc -c -o build/src/game.o src/game.c',
    'python3 tools/asm-processor/asm_processor.py -O2 src/game.c > /tmp/x.c && tools/cc -c -o build/src/game.o /tmp/x.c',
    # asm-processor that names the statics after the file it reads (the private one)
    'python3 tools/asm-processor/asm_processor.py -O2 src/game.c > build/src/game.c && tools/cc -c -o build/src/game.o build/src/game.c'
    ' && python3 tools/asm-processor/asm_processor.py -O2 src/game.c --post-process build/src/game.o --convert-statics global-with-filename',
])
def test_an_asm_processor_compile_the_judge_cannot_reproduce_is_left_to_the_app(line, tmp_path):
    fp = FakeProject(line + '\n')
    fp.root = tmp_path
    (tmp_path / 'tools/asm-processor').mkdir(parents=True)
    (tmp_path / 'tools/asm-processor/asm_processor.py').write_text('')
    steps, why = deep_objdiff_plan._command(fp, None, 'build/src/game.o', 'src/game.c')
    assert steps is None and why, steps


@needs_make
def test_a_nested_candidate_unit_is_planned_from_its_sub_projects_make(tmp_path):
    # a candidate unit built by make in a sub-project (`make -C game <object>`, ForkProject.build_unit): the dry run runs
    # there, and the compile's paths are named from there
    fp = MakeProject(tmp_path, 'all:\n\ttrue\n')
    game = tmp_path / 'game'
    (game / 'src/cand').mkdir(parents=True)
    (game / 'build/src/cand').mkdir(parents=True)
    (game / 'tools').mkdir()
    (game / 'Makefile').write_text('build/%.c.o: %.c\n\tmkdir -p build/src/cand\n\t../tools/cc -c -O1 -o $@ $<\n')
    (game / 'tools/x').write_text('')
    (game / 'src/cand/a.c').write_text('int f(void) { return 0; }\n')
    (game / 'build/src/cand/a.c.o').write_text('')
    os.utime(game / 'src/cand/a.c', (1_000_000, 1_000_000))
    os.utime(game / 'Makefile', (1_000_000, 1_000_000))
    unit = FakeUnit(tmp_path, scaffold_dir='game')
    unit.source, unit.base = 'game/src/cand/a.c', game / 'build/src/cand/a.c.o'
    before = _tree(tmp_path)
    steps, why = deep_objdiff_plan._scaffold_command(fp, unit, 'game/build/src/cand/a.c.o')
    assert _tree(tmp_path) == before and why == '', why
    assert [_plain(step) for step in steps] == [['../tools/cc', '-c', '-O1', '-o', '{obj}', '{src}']], steps
    # outside the project, or with no Makefile there: the app's judge
    for folder in ('../elsewhere', 'init'):
        unit.scaffold_dir = folder
        assert deep_objdiff_plan._scaffold_command(fp, unit, 'game/build/src/cand/a.c.o')[0] is None
