"""The new tools through the real app, pinned compiler and strict objdiff on the synthetic PS4 demo."""

import json
import re
import subprocess
import sys

import pytest

from decompnet import consoles
from decompnet.app import compile_tools, tools
from decompnet.app.engine import RomNetwork
from decompnet.forks import csource
from decompnet.limits import capped

from .test_consoles import _function, _missing
from .test_ps4_workflows import ROOT, ps4_demo  # noqa: F401  builds the shared synthetic fixture with pinned tools


def preview_rows(net):
    """What a preview leaves as it was: every attempt but the one a batch counts against the claim (via try_recipes),
    the claims (but when they expire: a batch keeps its claim, as a compile does) and each function's status and
    best."""
    with net.store.lock:
        return [net.store.conn.execute(query).fetchall() for query in (
            "SELECT * FROM attempts WHERE via IS NOT 'try_recipes' ORDER BY id",
            "SELECT function_id, agent_id, claimed_at FROM claims ORDER BY function_id",
            "SELECT id, status, best_score, best_source, best_agent_id, matched_source FROM functions ORDER BY id")]


def counted(net):
    """Batches of recipes counted against claims: one for each that kept nothing (#286's compile limit)."""
    return net.store.one("SELECT COUNT(*) n FROM attempts WHERE via='try_recipes'", tries=True)['n']


def test_patches_and_previews_use_the_real_build_judge_and_keep_matched_neighbors(ps4_demo):  # noqa: F811 fixture
    net, slug, _ = ps4_demo
    agent, _ = net.local_agent('patch-preview-check')
    correct = csource.get((ROOT / 'projects/demo-ps4/extras.c').read_text(), 'demo_sum')
    wrong = correct.replace('a + b', 'a * b / (a - b)')
    neighbor = csource.get((ROOT / 'projects/demo-n64/original/game.c').read_text(), 'abs_s32')
    assert net.attempt(agent, 'abs_s32', neighbor, slug)['matched']
    assert not net.attempt(agent, 'demo_sum', wrong, slug)['matched']
    fn = net._function('demo_sum', slug)
    _, fp, _ = net.forks.get(slug)
    unit = fp.unit(fn['unit'])
    initial = compile_tools.snapshot(net.forks, slug, 'demo_sum')[2]
    result = compile_tools.compile_patch(net, agent, slug, 'demo_sum', initial, [{'old': 'a * b / (a - b)', 'new': 'a ^ b'}])
    assert 'revision:' in result and 'a ^ b' in (fp.root / unit.source).read_text(), result
    # as far from the original: nothing gained, so the file keeps what it had
    revision = compile_tools.snapshot(net.forks, slug, 'demo_sum')[2]
    result = compile_tools.compile_patch(net, agent, slug, 'demo_sum', revision, [{'old': 'a ^ b', 'new': 'a - b'}])
    assert 'no better than the best' in result and 'a ^ b' in (fp.root / unit.source).read_text(), result
    before = (fp.root / unit.source).read_bytes()
    database, batches = preview_rows(net), counted(net)
    git_head = fp.git('rev-parse', 'HEAD')
    brief = tools.call(net, agent, slug, 'function_brief', {'function': 'demo_sum'})
    revision = re.search(r'revision: ([0-9a-f]{64})', brief)[1]
    recipes = [{'name': 'add', 'edits': [{'old': 'a ^ b', 'new': 'a + b'}]}]
    result = compile_tools.try_recipes(net, agent, slug, 'demo_sum', revision, recipes)
    assert 'Preview only' in result and '100%' in result, result
    assert (fp.root / unit.source).read_bytes() == before and fp.git('rev-parse', 'HEAD') == git_head
    assert preview_rows(net) == database and counted(net) == batches + 1
    result = compile_tools.try_recipes(net, agent, slug, 'demo_sum', revision, recipes, apply=True)
    assert 'Applying add' in result, result
    assert net._function('demo_sum', slug)['status'] == 'matched'
    assert net._function('abs_s32', slug)['status'] == 'matched'
    current = compile_tools.snapshot(net.forks, slug, 'demo_sum')[2]
    good_source = (fp.root / unit.source).read_bytes()
    result = compile_tools.compile_patch(net, agent, slug, 'demo_sum', current, [{'old': 'a + b', 'new': 'a - b'}])
    assert 'already matches' in result, result
    assert net._function('demo_sum', slug)['status'] == 'matched'
    assert (fp.root / unit.source).read_bytes() == good_source


@pytest.fixture(scope='module', params=['gc', 'pc', 'xbox', 'nds'])
def patch_demo(request, tmp_path_factory):
    console = consoles.get(request.param)
    missing = _missing(console)
    if missing:
        pytest.skip(f"{console.name}'s demo needs {', '.join(missing)}")
    folder = ROOT / 'projects' / console.demo
    key = folder / 'build/demo.json'
    if not key.exists():
        subprocess.run(capped([sys.executable, str(folder / 'build.py')]), check=True, timeout=300)
    built = json.loads(key.read_text())
    home = tmp_path_factory.mktemp('patch-' + console.id)
    net = RomNetwork(home / 'app.db', home)
    slug = net.import_rom(folder / 'build' / built['game'], confirmed=True, log=lambda *_: None)
    return console, net, slug, built['symbols']


def test_each_project_demo_dispatches_briefs_patches_and_reversible_recipes(patch_demo):
    console, net, slug, symbols = patch_demo
    agent, _ = net.local_agent('patch-' + console.id)
    name, correct = _function(net, slug, symbols, 'abs_s32')
    wrong = correct.replace('v < 0 ? -v : v', 'v + 1')
    assert wrong != correct
    assert not net.attempt(agent, name, wrong, slug)['matched']
    brief = tools.call(net, agent, slug, 'function_brief', {'function': name})
    revision = re.search(r'revision: ([0-9a-f]{64})', brief)[1]
    result = tools.call(net, agent, slug, 'compile_patch', {
        'function': name, 'revision': revision, 'edits': [{'old': 'v + 1', 'new': 'v + 2'}]})
    assert not result.startswith('error:'), result
    brief = tools.call(net, agent, slug, 'function_brief', {'function': name})
    revision = re.search(r'revision: ([0-9a-f]{64})', brief)[1]
    fn = net._function(name, slug)
    _, fp, _ = net.forks.get(slug)
    unit = fp.unit(fn['unit'])
    before, head = (fp.root / unit.source).read_bytes(), fp.git('rev-parse', 'HEAD')
    database, batches = preview_rows(net), counted(net)
    # A compiler may score +2 worse than +1; the ordinary judge must keep the better source in that case.
    expression = 'v + 2' if 'v + 2' in brief else 'v + 1'
    args = {'function': name, 'revision': revision, 'recipes': [
        {'name': 'absolute value', 'edits': [{'old': expression, 'new': 'v < 0 ? -v : v'}]}]}
    result = tools.call(net, agent, slug, 'try_recipes', args)
    assert 'Preview only' in result and '100%' in result, result
    assert (fp.root / unit.source).read_bytes() == before and fp.git('rev-parse', 'HEAD') == head
    assert preview_rows(net) == database and counted(net) == batches + 1
    result = tools.call(net, agent, slug, 'try_recipes', args | {'apply': True})
    assert 'Applying absolute value' in result, result
    assert net._function(name, slug)['status'] == 'matched'


def test_a_rename_between_the_brief_and_the_patch_leaves_the_revision_good(patch_demo):
    """#393, with the real build: another function renamed, and another file built with flags of its own, after the
    brief; then a constructor, found by the name its first compile gave it before any sync read it."""
    console, net, slug, symbols = patch_demo
    if not console.names_structors:
        pytest.skip("only Visual C++ projects keep real names and flags in config files of the whole project")
    agent, _ = net.local_agent('rename-' + console.id)
    name, correct = _function(net, slug, symbols, 'clamp_s32')
    net.attempt(agent, name, correct, slug)
    proj, fp, _ = net.forks.get(slug)
    unit = fp.unit(net._function(name, slug)['unit'])
    calls = json.dumps([fn['relocs'] for fn in console.shared_inputs(fp, unit)[1][1]])
    rows = [r['name'] for r in net.store.all('SELECT name FROM functions WHERE unit=? ORDER BY vram', unit.name)]
    net.forks.split_file(None, slug, unit.source, rows.pop(), 'src/auto/rest.cpp')
    uncalled = next(r for r in rows if r != name and r not in calls)
    revision = compile_tools.snapshot(net.forks, slug, name)[2]
    net.forks.rename_symbol(None, slug, re.search('func_[0-9A-F]+', uncalled)[0], 'UpdateTown')
    console.set_file_flags(fp, 'src/auto/rest.cpp', ['/Oy-'])
    assert net.forks._build_all(proj, fp)[0]
    old = correct[correct.index('{'):]
    result = compile_tools.compile_patch(net, agent, slug, name, revision, [{'old': old, 'new': '{ ' + old[1:]}])
    assert 'revision:' in result
    path = fp.root / unit.source
    path.write_text('struct CFoo { int x; ~CFoo(); };\n' + path.read_text())
    other = next(r for r in rows if r not in (name, uncalled))
    result = net.attempt(agent, other, 'CFoo::~CFoo() {\n    x = 1;\n}\n', slug)
    assert result['score'], result['text']  # (kept, not a match)
    assert 'CFoo::~CFoo() {' in compile_tools.brief(net, agent, slug, other)
