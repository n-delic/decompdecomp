"""Compact edits and reversible trials must use real build/diff control flow, even without compilers."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from decompnet.agents.api import api_tool_schemas
from decompnet.app import compile_tools, tools
from decompnet.app.engine import RomNetwork
from decompnet.forks.objdiff import ObjdiffError
from decompnet.forks.project import ForkProject
from decompnet.network import NetworkError, compile_limit, stall_budget

SOURCE = 'int work(int x) { return x + 1; }\n'


@pytest.fixture
def rig(tmp_path, monkeypatch):
    net = RomNetwork(tmp_path / 'app.db', tmp_path / 'workspace')
    engine = net.forks
    root = tmp_path / 'project'
    root.mkdir()
    path = root / 'unit.c'
    path.write_text(SOURCE + 'int neighbor(void) { return 4; }\n')
    base, target = root / 'build/unit.o', root / 'expected/unit.o'
    for obj in (base, target):
        obj.parent.mkdir()
        obj.write_bytes(b'original object')
    (root / 'objdiff.json').write_text(json.dumps({'units': [{'name': 'unit', 'base_path': 'build/unit.o',
        'target_path': 'expected/unit.o', 'metadata': {'source_path': 'unit.c'}}]}))
    fp = ForkProject(root)
    unit = fp.unit('unit')
    proj = {'id': 1, 'arch': 'x86_64'}
    fn = {'id': 1, 'project_id': 1, 'name': 'work', 'unit': 'unit', 'status': 'open', 'best_score': 100,
          'n_insns': 5}
    # the project and function as the network knows them: compile_patch judges through net.attempt, which holds
    # the claim's compile limit (#286), and a batch of recipes counts against it
    with net.store.tx() as db:
        db.execute('INSERT INTO projects(id, slug, root, config) VALUES(1, ?, ?, ?)',
                   ('test', str(root), json.dumps({'kind': 'fork', 'platform': 'pc'})))
        db.execute("INSERT INTO functions(id, project_id, name, n_insns, status, best_score) "
                   "VALUES(1, 1, 'work', 5, 'open', 100)")
    monkeypatch.setattr(net.progress, 'sync', lambda *args, **kwargs: False)  # (no saves folder in this rig)
    engine.get = lambda slug: (proj, fp, {'platform': 'pc'})
    engine._fn = lambda slug, name: fn
    engine._meta = lambda fn: {}
    engine._names = lambda meta, fn: ['work']
    agent = SimpleNamespace(id=7, name='helper')
    state = SimpleNamespace(builds=0, diffs=0, broken=False, literals=False, fail=False,
                            restore_fail=False, raises=False, placements=[], linked=False, verified=True)
    monkeypatch.setattr(fp, 'linkable', lambda: state.linked)

    def build(*args):
        state.builds += 1
        text = path.read_text()
        if state.restore_fail and '+ 1' in text and state.builds > 1:
            return False, 'restore failed'
        if state.fail and '+ 2' in text:
            return False, 'candidate failed'
        base.write_bytes(text.encode())
        return True, ''

    def diff(*args):
        state.diffs += 1
        text = base.read_text()
        if state.raises and '+ 2' in text:
            raise ObjdiffError('synthetic diff failure')
        percent = 100 if '+ 2' in text else 80
        return SimpleNamespace(match_percent=percent, matched=percent == 100 and not state.literals,
            unit_scores={'work': percent, 'neighbor': 40 if state.broken and '+ 2' in text else 100},
            literals=['different data'] if state.literals and '+ 2' in text else [], render=lambda: 'synthetic diff')

    engine._build_unit = build
    engine._build_all = build
    engine._verify = lambda *args: (state.verified, 'linked bytes differ')
    monkeypatch.setattr(fp, 'diff', diff)
    def attempt(agent, slug, name, source):
        state.placements.append(source)
        _, after, out, _ = engine._place(proj, fp, unit, fn, source, ['work'])
        out.write_text(after)
        return {'text': 'ordinary keeping judge', 'score': 0, 'matched': True}
    engine.attempt = attempt
    return SimpleNamespace(net=net, engine=engine, root=root, path=path, base=base, target=target, unit=unit,
                           fp=fp, proj=proj, fn=fn, agent=agent, state=state)


def revision(rig):
    return compile_tools.snapshot(rig.engine, 'test', 'work')[2]


def recipes():
    return [{'name': 'two', 'edits': [{'old': '+ 1', 'new': '+ 2'}]}]


def test_preview_restores_source_outputs_and_database_even_for_an_exact_match(rig):
    before = rig.path.read_bytes()
    function = dict(rig.net.store.one('SELECT * FROM functions WHERE id=1'))
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes())
    assert 'Preview only' in result and '100' in result
    assert rig.path.read_bytes() == before and rig.base.read_bytes() == before.replace(b"\r\n", b"\n")
    assert not rig.state.placements
    # nothing published: the function's status, best and match are as they were. The batch counts as one compile
    # of the agent's claim (#286): the current definition's score, never a best
    after = dict(rig.net.store.one('SELECT * FROM functions WHERE id=1'))
    kept = lambda row: {k: v for k, v in row.items() if k not in ('attempts', 'last_checked')}  # noqa: E731
    assert kept(after) == kept(function)
    rows = rig.net.store.all('SELECT agent_id, score, source, via FROM attempts', tries=True)
    assert [dict(r) for r in rows] == [{'agent_id': 7, 'score': 100, 'source': SOURCE, 'via': 'try_recipes'}]
    assert rig.net.store.one('SELECT agent_id FROM claims WHERE function_id=1')['agent_id'] == 7


def _no_gain(rig, n):
    """n compiles of the agent's claim that didn't beat its best (they didn't build)."""
    with rig.net.store.tx() as db:
        for _ in range(n):
            db.execute('INSERT INTO attempts(function_id, agent_id, score, compiled, context_version, source, '
                       'created_at) VALUES(1, 7, NULL, 0, 0, ?, ?)', (SOURCE, time.time()))


def _limit():
    return compile_limit(stall_budget(5))


def test_a_patch_past_the_claims_compile_limit_is_refused_like_compile_and_diff(rig):
    # #286: compile_patch went to the fork engine's own attempt, which skips the limit compile_and_diff holds
    rig.net.claim_row(rig.agent, 'test', 'work')
    time.sleep(0.01)
    _no_gain(rig, _limit())
    result = compile_tools.compile_patch(rig.net, rig.agent, 'test', 'work', revision(rig), recipes()[0]['edits'])
    assert result.startswith('Not compiled') and 'release_function' in result
    assert not rig.state.placements


def test_recipes_past_the_claims_compile_limit_build_nothing(rig):
    rig.net.claim_row(rig.agent, 'test', 'work')
    time.sleep(0.01)
    _no_gain(rig, _limit())
    before = rig.path.read_bytes()
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes())
    assert result.startswith('Not compiled') and rig.state.builds == 0 and rig.path.read_bytes() == before


def test_previews_alone_reach_the_claims_compile_limit(rig):
    # each batch that keeps nothing counts as one compile, so an agent can't preview one function forever
    for _ in range(_limit() + 1):  # (the first batch's score is the claim's first: it isn't one without a gain)
        result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes())
        assert 'Preview only' in result
    builds = rig.state.builds
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes())
    assert result.startswith('Not compiled') and rig.state.builds == builds


def test_a_patch_waits_for_the_autopilots_draft_without_holding_the_unit(rig):
    """#392's review: the autopilot's draft builds under the unit's lock. A patch that waited for the draft while
    holding that lock (the judge's _yield_autopilot) kept the draft from building until the wait ran out (20 s)."""
    import threading

    autopilot, _ = rig.net.local_agent('autopilot')
    with rig.net.store.tx() as db:
        db.execute('INSERT INTO claims VALUES(1, ?, ?, ?)', (autopilot.id, time.time(), time.time() + 300))
    drafted, results = threading.Event(), []

    def draft():  # the autopilot's draft: it builds under the unit's lock, then lets go of the function
        time.sleep(0.3)
        with rig.engine._unit_lock(rig.proj, 'unit'):
            drafted.set()
        with rig.net.store.tx() as db:
            db.execute('DELETE FROM claims WHERE agent_id=?', (autopilot.id,))

    autopilot_thread = threading.Thread(target=draft)
    patcher = threading.Thread(target=lambda: results.append(compile_tools.compile_patch(
        rig.net, rig.agent, 'test', 'work', revision(rig), recipes()[0]['edits'])))
    patcher.start()
    autopilot_thread.start()
    try:
        assert drafted.wait(3), "the patch held the unit's lock while it waited for the autopilot"
    finally:
        autopilot_thread.join(25)
        patcher.join(25)
    assert len(results) == 1 and 'ordinary keeping judge' in results[0]


def test_a_patch_holding_the_unit_doesnt_wait_for_a_draft_that_needs_it(rig, monkeypatch):
    """#392's review: the autopilot claims a function before it takes the unit's lock. Its claim made after the patch
    had checked and taken the lock still made the judge wait for a draft that couldn't build until the patch let go
    (20 s): holding the lock, the judge doesn't wait for the autopilot."""
    autopilot, _ = rig.net.local_agent('autopilot')
    current = revision(rig)
    real = compile_tools.snapshot

    def snapshot(*args):  # the autopilot claims the function while the patch holds its unit
        if not rig.net.store.one('SELECT 1 FROM claims WHERE agent_id=?', autopilot.id):
            with rig.net.store.tx() as db:
                db.execute('INSERT INTO claims VALUES(1, ?, ?, ?)', (autopilot.id, time.time(), time.time() + 300))
        return real(*args)

    monkeypatch.setattr(compile_tools, 'snapshot', snapshot)
    started = time.monotonic()
    result = compile_tools.compile_patch(rig.net, rig.agent, 'test', 'work', current, recipes()[0]['edits'])
    assert 'ordinary keeping judge' in result and time.monotonic() - started < 10


def test_an_applied_recipe_counts_once_as_the_judges_own_compile(rig):
    compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert rig.net.store.one("SELECT COUNT(*) n FROM attempts WHERE via='try_recipes'")['n'] == 0


def test_applying_rejudges_the_best_recipe_through_the_ordinary_attempt(rig):
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert 'Applying two' in result and rig.state.placements == [SOURCE.replace('+ 1', '+ 2')]


def test_compact_patch_reaches_the_ordinary_judge_and_returns_a_new_revision(rig):
    before = revision(rig)
    result = compile_tools.compile_patch(rig.net, rig.agent, 'test', 'work', before, recipes()[0]['edits'])
    assert 'ordinary keeping judge' in result and revision(rig) != before
    assert 'revision: ' + revision(rig) in result


@pytest.mark.parametrize('input', ['unit.c', 'layout.h', 'tools/compile.py', 'config/settings.json',
                                  'harness/unit.drv.cpp', 'objdiff.json', 'build.ninja', 'expected/unit.o'])
def test_a_changed_compile_input_rejects_the_old_revision(rig, input):
    before = revision(rig)
    path = rig.root / input
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(path.read_bytes() + b' ' if path.exists() else b'new input')
    with pytest.raises(NetworkError, match='Stale revision'):
        compile_tools.compile_patch(rig.net, rig.agent, 'test', 'work', before, recipes()[0]['edits'])
    assert not rig.state.placements and rig.state.builds == 0


@pytest.mark.parametrize('edits', [[], [{'old': '', 'new': ''}], [{'old': '+', 'new': 'x', 'other': 1}],
                                  [{'old': 'missing', 'new': 'x'}], [{'old': '+ 1', 'new': 2}]])
def test_invalid_edits_are_rejected_before_building(rig, edits):
    with pytest.raises(NetworkError):
        compile_tools.compile_patch(rig.net, rig.agent, 'test', 'work', revision(rig), edits)
    assert rig.state.builds == 0


@pytest.mark.parametrize('source', ['int x;\n' + SOURCE, SOURCE + 'int helper(void) { return 0; }\n',
                                  '#if 0\n' + SOURCE + '#endif\n', SOURCE.replace('return', '#define X 1\nreturn')])
def test_a_patch_cannot_change_shared_declarations_or_hide_the_definition(rig, source):
    with pytest.raises(NetworkError, match='complete function'):
        compile_tools.definition(rig.engine, rig.fn, source)


@pytest.mark.parametrize('state', ['fail', 'raises', 'broken'])
def test_rejected_or_failed_trials_are_restored_and_never_published(rig, state):
    before = rig.path.read_bytes()
    setattr(rig.state, state, True)
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert rig.path.read_bytes() == before and rig.base.read_bytes() == before.replace(b"\r\n", b"\n")
    assert not rig.state.placements
    assert 'Applying' not in result


def test_restoration_failure_is_reported_and_never_published(rig):
    before = rig.path.read_bytes()
    rig.state.restore_fail = True
    with pytest.raises(NetworkError, match='rebuilding it failed'):
        compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert rig.path.read_bytes() == before and not rig.state.placements


def test_every_call_rebuilds_an_unchanged_baseline(rig):
    for _ in range(2):
        result = compile_tools.preview(rig.engine, rig.agent, 'test', 'work', SOURCE)
        assert result['score'] is not None
    assert rig.state.builds == 6 and rig.state.diffs == 4


@pytest.mark.parametrize('alias', ['target', 'outside', 'symlink', 'hardlink'])
def test_forced_build_never_removes_original_or_aliased_files(rig, alias, tmp_path):
    if alias == 'target':
        rig.unit.base = rig.target
    elif alias == 'outside':
        rig.unit.base = tmp_path / 'outside.o'
        rig.unit.base.write_bytes(b'protected')
    else:
        rig.base.unlink()
        if alias == 'symlink':
            try:
                rig.base.symlink_to(rig.target)
            except OSError as exc:
                pytest.skip(f"Cannot create symlinks: {exc}")
        else:
            import os
            os.link(rig.target, rig.base)
    before = rig.target.read_bytes()
    with pytest.raises(NetworkError, match='protected'):
        compile_tools.preview(rig.engine, rig.agent, 'test', 'work', SOURCE)
    assert rig.target.read_bytes() == before and rig.state.builds == 0


def test_project_changes_during_preview_prevent_applying_a_winner(rig, monkeypatch):
    real = compile_tools.preview
    def changed(*args):
        result = real(*args)
        (rig.root / 'layout.h').write_text('changed')
        return result
    monkeypatch.setattr(compile_tools, 'preview', changed)
    with pytest.raises(NetworkError, match='inputs changed'):
        compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert not rig.state.placements


def test_tools_have_matching_mcp_and_api_definitions_and_are_not_offered_to_roms(rig):
    names = {'function_brief', 'compile_patch', 'try_recipes'}
    assert names <= set(tools.tool_names(True))
    assert not names & set(tools.tool_names(False))
    api_names = {t['function']['name'] for t in api_tool_schemas(fork=True)}
    assert names <= api_names
    mcp = tools.build_mcp(rig.net, lambda _: (rig.agent, 'test'))
    assert names <= {t.name for t in asyncio.run(mcp.list_tools())}


def test_a_literal_difference_at_one_hundred_percent_is_not_an_exact_match(rig):
    rig.state.literals = True
    result = compile_tools.preview(rig.engine, rig.agent, 'test', 'work', SOURCE.replace('+ 1', '+ 2'))
    assert not result['matched'] and result['score'] > 0
    assert '+ 1' in rig.path.read_text() and not rig.state.placements


@pytest.mark.parametrize('value', ['yes', 1, None])
def test_recipe_apply_requires_an_explicit_boolean(rig, value):
    with pytest.raises(NetworkError, match='true or false'):
        compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=value)
    assert rig.state.builds == 0


@pytest.mark.parametrize('batch', [[], recipes() * 2, [{'name': 'preset'}],
                                 [{'name': '', 'edits': recipes()[0]['edits']}],
                                 [{'name': 'same', 'edits': [{'old': '+ 1', 'new': '+ 1'}]}]])
def test_invalid_or_duplicate_recipes_do_not_build(rig, batch):
    with pytest.raises(NetworkError):
        compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), batch)
    assert rig.state.builds == 0


def test_another_helpers_claim_is_never_expired_or_changed_by_a_preview(rig, monkeypatch):
    read = rig.net.store.one
    monkeypatch.setattr(rig.net.store, 'one', lambda sql, *args:
                        {'agent_id': 99} if sql.startswith('SELECT agent_id FROM claims') else read(sql, *args))
    before = rig.path.read_bytes()
    with pytest.raises(NetworkError, match='another helper'):
        compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert rig.state.builds == 0 and rig.path.read_bytes() == before


def test_generated_python_cache_files_do_not_invalidate_a_revision(rig):
    before = revision(rig)
    cache = rig.root / 'tools/__pycache__'
    cache.mkdir(parents=True)
    (cache / 'module.pyc').write_bytes(b'generated by Python')
    assert revision(rig) == before


def test_linked_game_verification_can_reject_a_matching_trial(rig):
    rig.unit.complete = True
    rig.state.linked = True
    rig.state.verified = False
    before = rig.path.read_bytes()
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert 'linked game differs' in result and not rig.state.placements
    assert rig.path.read_bytes() == before


def test_an_unreadable_baseline_diff_prevents_trials_without_changing_source(rig, monkeypatch):
    def fail(*args):
        raise ObjdiffError('original cannot be compared')
    monkeypatch.setattr(rig.fp, 'diff', fail)
    before = rig.path.read_bytes()
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert 'Baseline could not be judged' in result and not rig.state.placements
    assert rig.path.read_bytes() == before


def test_a_current_exact_function_is_protected_even_when_the_database_says_open(rig):
    rig.path.write_text(SOURCE.replace('+ 1', '+ 2') + 'int neighbor(void) { return 4; }\n')
    before = rig.path.read_bytes()
    result = compile_tools.preview(rig.engine, rig.agent, 'test', 'work', SOURCE)
    assert result['score'] is None and not result['matched']
    assert rig.path.read_bytes() == before


def test_unexpected_diff_exceptions_still_restore_the_original_source_and_object(rig, monkeypatch):
    real = rig.fp.diff
    def fail(*args):
        if '+ 2' in rig.base.read_text():
            raise RuntimeError('unexpected error')
        return real(*args)
    monkeypatch.setattr(rig.fp, 'diff', fail)
    before = rig.path.read_bytes()
    with pytest.raises(RuntimeError, match='unexpected error'):
        compile_tools.preview(rig.engine, rig.agent, 'test', 'work', SOURCE.replace('+ 1', '+ 2'))
    assert rig.path.read_bytes() == before and rig.base.read_bytes() == before.replace(b"\r\n", b"\n")


def test_crlf_source_is_restored_byte_for_byte_and_revisions_stay_stable(rig):
    rig.path.write_bytes((SOURCE + 'int neighbor(void) { return 4; }\n').replace('\n', '\r\n').encode())
    raw, before = rig.path.read_bytes(), revision(rig)
    fn, definition, _ = compile_tools.snapshot(rig.engine, 'test', 'work')
    assert definition == SOURCE
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', before, recipes())
    assert 'Preview only' in result
    assert rig.path.read_bytes() == raw and revision(rig) == before


@pytest.mark.parametrize('field', ['range_checks', 'file_survey', 'build_problem', 'joins_refused',
                                  'boundaries_refused', 'priority', 'progress_revision'])
def test_background_bookkeeping_does_not_invalidate_the_brief(rig, field):
    proj, fp, cfg = rig.engine.get('test')
    rig.engine.get = lambda slug: (proj, fp, cfg)
    before = revision(rig)
    cfg[field] = {'new': 'evidence'}
    assert revision(rig) == before


@pytest.mark.parametrize('field', ['platform', 'version', 'compiler', 'compiler_ranges'])
def test_a_compiler_selector_invalidates_the_brief(rig, field):
    proj, fp, cfg = rig.engine.get('test')
    rig.engine.get = lambda slug: (proj, fp, cfg)
    before = revision(rig)
    cfg[field] = 'changed'
    assert revision(rig) != before


@pytest.mark.parametrize('stub', ['INCLUDE_ASM("asm", work);', 'GLOBAL_ASM("work.s");'])
def test_a_stub_needs_a_definition_before_a_brief_or_patch(rig, stub, monkeypatch):
    rig.path.write_text(stub)
    monkeypatch.setattr(rig.engine, '_find', lambda *args: ('work', (0, len(stub))))
    with pytest.raises(NetworkError, match='Add the definition with compile_and_diff first'):
        compile_tools.brief(rig.net, rig.agent, 'test', 'work')


def test_the_brief_returns_a_revision_that_can_be_patched(rig):
    import re

    text = compile_tools.brief(rig.net, rig.agent, 'test', 'work')
    assert 'work: open, best score 100' in text and SOURCE.strip() in text
    current = re.search(r'revision: ([0-9a-f]{64})', text)[1]
    result = compile_tools.compile_patch(rig.net, rig.agent, 'test', 'work', current, recipes()[0]['edits'])
    assert 'ordinary keeping judge' in result and 'revision:' in result


def test_an_external_header_link_does_not_disable_the_tools(rig, tmp_path):
    external = tmp_path / 'sdk.h'
    external.write_text('typedef int sdk_int;')
    try:
        (rig.root / 'sdk.h').symlink_to(external)
    except OSError:
        pytest.skip('creating symlinks is unavailable')
    current = revision(rig)
    assert 'revision:' in compile_tools.brief(rig.net, rig.agent, 'test', 'work')
    assert 'Preview only' in compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', current, recipes())
    assert 'ordinary keeping judge' in compile_tools.compile_patch(
        rig.net, rig.agent, 'test', 'work', current, recipes()[0]['edits'])


def test_recipe_batches_scan_inputs_at_the_start_and_end_only(rig, monkeypatch):
    current, scans = revision(rig), []
    walk = compile_tools.os.walk
    monkeypatch.setattr(compile_tools.os, 'walk', lambda *args: scans.append(1) or walk(*args))
    batch = [{'name': str(n), 'edits': [{'old': '+ 1', 'new': f'+ {n}'}]} for n in range(3, 8)]
    compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', current, batch)
    assert len(scans) == 2


def test_unlinked_trials_allow_other_units_to_build(rig, monkeypatch):
    import threading

    entered, release, other = threading.Event(), threading.Event(), threading.Event()
    build, errors = rig.engine._build_unit, []
    def blocked(*args):
        entered.set()
        assert release.wait(5)
        return build(*args)
    monkeypatch.setattr(rig.engine, '_build_unit', blocked)
    def trial():
        try:
            compile_tools.preview(rig.engine, rig.agent, 'test', 'work', SOURCE)
        except BaseException as exc:
            errors.append(exc)
    worker = threading.Thread(target=trial)
    def unrelated():
        with rig.engine._tree(rig.proj).shared(), rig.engine._unit_lock(rig.proj, 'other'):
            other.set()
    reader = threading.Thread(target=unrelated)
    worker.start()
    try:
        assert entered.wait(2)
        reader.start()
        assert other.wait(2), 'an unrelated unit was blocked for the whole trial'
    finally:
        release.set()
        worker.join(5)
        if reader.ident is not None:
            reader.join(5)
    assert not worker.is_alive() and not errors


def test_linked_trials_still_take_the_writer_lock(rig, monkeypatch):
    import threading

    rig.unit.complete, rig.state.linked = True, True
    build = rig.engine._build_unit
    def check(*args):
        assert rig.engine._tree(rig.proj)._writer == threading.get_ident()
        return build(*args)
    monkeypatch.setattr(rig.engine, '_build_unit', check)
    compile_tools.preview(rig.engine, rig.agent, 'test', 'work', SOURCE)


def test_apply_releases_the_batch_before_rechecking_the_winner(rig, monkeypatch):
    apply_patch, checked = compile_tools.compile_patch, []
    def check(*args):
        tree = rig.engine._tree(rig.proj)
        assert tree._writer is None and tree._readers == 0
        checked.append(args)
        return apply_patch(*args)
    monkeypatch.setattr(compile_tools, 'compile_patch', check)
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    # the winner must go through compile_patch (its revision recheck), not straight to engine.attempt in the lock
    assert len(checked) == 1 and 'Applying two' in result



def test_briefs_take_only_read_locks(rig, monkeypatch):
    rig.unit.complete, rig.state.linked = True, True
    snapshot = compile_tools.snapshot
    def check(*args):
        tree = rig.engine._tree(rig.proj)
        assert tree._writer is None and tree._readers == 1
        return snapshot(*args)
    monkeypatch.setattr(compile_tools, 'snapshot', check)
    assert 'revision:' in compile_tools.brief(rig.net, rig.agent, 'test', 'work')


def test_a_winner_changed_after_the_batch_is_not_applied(rig, monkeypatch):
    apply_patch = compile_tools.compile_patch
    def change(*args):
        (rig.root / 'layout.h').write_text('extern int changed;')
        return apply_patch(*args)
    monkeypatch.setattr(compile_tools, 'compile_patch', change)
    with pytest.raises(NetworkError, match='Stale revision'):
        compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert not rig.state.placements


def test_the_apps_own_manifest_bookkeeping_does_not_invalidate_the_brief(rig):
    """Check again rewrites .decomp.wtf.json with rebuild.t; a PC game's analysis level and Ghidra version too."""
    manifest = rig.root / '.decomp.wtf.json'
    manifest.write_text(json.dumps({'platform': 'pc', 'version': 'msvc6', 'rebuild': {'ok': True, 't': 1.0}}))
    before = revision(rig)
    manifest.write_text(json.dumps({'platform': 'pc', 'version': 'msvc6', 'rebuild': {'ok': True, 't': 2.0},
                                    'analysis': 3, 'tools': '11.4'}, indent=2))
    assert revision(rig) == before
    manifest.write_text(json.dumps({'platform': 'pc', 'version': 'msvc7', 'rebuild': {'ok': True, 't': 2.0}}))
    assert revision(rig) != before


def test_a_manifest_that_does_not_parse_is_still_part_of_the_revision(rig):
    manifest = rig.root / '.decomp.wtf.json'
    manifest.write_text('{not json')
    before = revision(rig)
    manifest.write_text('{still not json')
    assert revision(rig) != before


def test_only_this_files_compiler_in_configure_py_is_part_of_the_revision(rig):
    """GC/Wii keep each source file's CodeWarrior version in configure.py's Object(...): switching this file's makes
    the brief stale, while the app marking another file Matching when it links (a rewrite of the same file) doesn't."""
    from decompnet.consoles.gc_wii import GAMECUBE

    from .test_gc_compilers import _project

    _project(rig.root)
    source = 'src/auto/text_80005000.c'
    (rig.root / source).parent.mkdir(parents=True, exist_ok=True)
    (rig.root / source).write_text(SOURCE)
    (rig.root / 'objdiff.json').write_text(json.dumps({'units': [{'name': 'unit', 'base_path': 'build/unit.o',
        'target_path': 'expected/unit.o', 'metadata': {'source_path': source}}]}))
    fp = ForkProject(rig.root)
    rig.engine.get = lambda slug: (rig.proj, fp, {'platform': 'gc'})
    before = revision(rig)
    configure = rig.root / 'configure.py'
    configure.write_text(configure.read_text().replace('Object(NonMatching, "auto/module/text_80006000.c"',
                                                       'Object(Matching, "auto/module/text_80006000.c"', 1))
    assert 'Object(Matching, "auto/module' in configure.read_text()
    assert revision(rig) == before
    GAMECUBE.set_file_compiler(fp, source, 'GC/1.2.5')
    assert revision(rig) != before


def _made_project(rig, platform, config):
    """The rig as a project decompdecomp made for `platform`: its unit and another one in config/v's files."""
    files = {'.decomp.wtf.json': {'platform': platform, 'version': 'v', 'compiler': 'own'}, **config}
    for name, text in files.items():
        path = rig.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text if isinstance(text, str) else json.dumps(text))
    rig.engine.get = lambda slug: (rig.proj, rig.fp, {'platform': platform})


def _functions(**more):
    """functions.json: the rig's unit calls func_00401100 of the other one, and nothing calls func_00401200."""
    entry = lambda addr, *calls: {'name': f'_func_{addr:08X}', 'addr': addr, 'size': 16,  # noqa: E731
                                  'relocs': [[1, 20, f'_func_{c:08X}', 0] for c in calls]}
    return {'exe': 'orig/v.exe', 'units': {'unit': [entry(0x401000, 0x401100)],
                                           'other': [entry(0x401100), entry(0x401200, 0x401100)]}, **more}


FUNCTIONS, COMPILERS, FLAGS = (f'config/v/{n}.json' for n in ('functions', 'file_compilers', 'file_flags'))
PC_FILES = {FUNCTIONS: _functions(), COMPILERS: {}, FLAGS: {}}
SPLIT = _functions()
SPLIT['units']['third'] = [SPLIT['units']['other'].pop()]
MOVED = _functions()
MOVED['units']['unit'][0]['size'] = 32
DS_COMPILERS = 'config/v/arm9/file_compilers.json'


@pytest.mark.parametrize('platform, config, change', [
    *((pc, PC_FILES, change) for pc in ('pc', 'xbox') for change in (
        {FUNCTIONS: _functions(names={'func_00401200': 'UpdateTown'})},  # rename_symbol
        {FUNCTIONS: _functions(names={'func_00401200': 'CFoo::~CFoo'})},  # a constructor's first compile
        {FUNCTIONS: _functions(names={'func_00401000': 'UpdateTown'})},  # one of this file with no C yet
        {FUNCTIONS: SPLIT, 'build.ninja': 'build third.obj', 'objdiff.json': None},  # split_file
        {COMPILERS: {'other.c': '7.1'}, 'build.ninja': 'cl = 7.1'},  # try_compiler
        {FLAGS: {'other.c': ['/Oy-']}, 'build.ninja': 'cflags = /Oy-'},  # search_flags
        {'harness/other.drv.cpp': 'void HarnessEntry() {}'})),
    ('ps4', {FUNCTIONS: _functions()}, {FUNCTIONS: _functions(units={**_functions()['units'], 'other': []})}),
    *((dtk, {f'config/v/{name}': 'before'}, {f'config/v/{name}': 'after'}) for dtk in ('gc', 'wii')
      for name in ('symbols.txt', 'splits.txt', 'rels/module/symbols.txt')),
    *(('nds', {DS_COMPILERS: {}, f'config/v/arm9/{name}': 'before'}, {f'config/v/arm9/{name}': 'after'})
      for name in ('symbols.txt', 'delinks.txt', 'overlays/ov000/symbols.txt')),
    ('nds', {DS_COMPILERS: {}}, {DS_COMPILERS: {'other.c': '1.2/sp4'}, 'build.ninja': 'cc = 1.2/sp4'}),
])
def test_work_on_another_function_leaves_the_revision_as_it_was(rig, platform, config, change):
    _made_project(rig, platform, config)
    before = revision(rig)
    objdiff = json.loads((rig.root / 'objdiff.json').read_text())
    objdiff['units'].append(objdiff['units'][0] | {'name': 'third'})
    _made_project(rig, platform, {n: objdiff if text is None else text for n, text in change.items()})
    assert revision(rig) == before


@pytest.mark.parametrize('platform, config, change', [
    *((pc, PC_FILES, change) for pc in ('pc', 'xbox') for change in (
        {FUNCTIONS: MOVED},
        {FUNCTIONS: _functions(names={'func_00401100': 'CFoo::~CFoo'})},  # one it calls: no source spells that call
        {FUNCTIONS: _functions(machine='x64')},
        {FUNCTIONS: _functions(names={'func_00401000': 'CFoo::work'})},  # its own, which the source spells already
        {FUNCTIONS: '{not json'},
        {COMPILERS: '{not json'},  # (read leniently elsewhere, as no file has a compiler or flags of its own)
        {FLAGS: '{not json'},
        {COMPILERS: {'unit.c': '7.1'}},
        {FLAGS: {'unit.c': ['/Oy-']}},
        {'harness/unit.standins.cpp': 'int x;'},
        {'harness/stubs.h': 'int x;'},
        {'harness/shared.cpp': 'int x;'})),  # (no unit's: a stand-in may include it)
    ('ps4', {FUNCTIONS: _functions()}, {FUNCTIONS: MOVED}),
    ('nds', {DS_COMPILERS: {}}, {DS_COMPILERS: {'unit.c': '1.2/sp4'}}),
    ('nds', {DS_COMPILERS: {}}, {DS_COMPILERS: '{not json'}),
    *((p, PC_FILES if p in ('pc', 'xbox') else {}, change) for p in ('pc', 'xbox', 'gc', 'wii', 'nds', 'ps4')
      for change in ({'config/v/unknown.txt': 'new'}, {'expected/unit.o': 'cut out again'})),
])
def test_a_change_to_what_this_file_is_built_from_makes_the_revision_stale(rig, platform, config, change):
    _made_project(rig, platform, config)
    before = revision(rig)
    _made_project(rig, platform, change)
    assert revision(rig) != before


def test_a_batch_is_applied_although_another_function_was_renamed_while_it_ran(rig, monkeypatch):
    _made_project(rig, 'pc', PC_FILES)
    real = compile_tools.preview

    def renamed(*args):
        (rig.root / FUNCTIONS).write_text(json.dumps(_functions(names={'func_00401200': 'UpdateTown'})))
        return real(*args)

    monkeypatch.setattr(compile_tools, 'preview', renamed)
    result = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert 'Applying two' in result and rig.state.placements == [SOURCE.replace('+ 1', '+ 2')]


def test_only_what_a_revision_hashes_counts_towards_the_cap(rig, monkeypatch):
    monkeypatch.setattr(compile_tools, 'MAX_FILES', 20)
    src = rig.root / 'src'
    src.mkdir()
    for n in range(30):
        (src / f'{n}.c').touch()
    assert 'revision:' in compile_tools.brief(rig.net, rig.agent, 'test', 'work')
    before = revision(rig)
    (src / 'local.h').write_text('new')  # a header beside the sources is still an input
    assert revision(rig) != before
    for n in range(30):
        (src / f'{n}.h').touch()
    with pytest.raises(NetworkError, match='Too many headers'):
        revision(rig)


def _span(name, args, result):
    return [{'role': 'assistant', 'tool_calls': [{'id': 'c1', 'function': {'name': name, 'arguments': json.dumps(args)}}]},
            {'role': 'tool', 'tool_call_id': 'c1', 'content': result}]


class _NoFunctions:
    def _function(self, name, slug):
        raise NetworkError('none here')


def test_only_an_applied_recipe_finishes_the_api_helpers_claim():
    """A preview keeps nothing: counting it as done would fold the helper's work and end its session early."""
    from decompnet.agents import api

    preview = 'Baseline: 80%\ntwo: 100%\nBest: two. Preview only; repeat with apply=true to judge and keep it.'
    applied = 'Baseline: 80%\nApplying two through the normal judge:\nordinary keeping judge'
    args = {'function': 'work', 'revision': 'r', 'recipes': recipes()}
    assert not api._finishes('try_recipes', args, preview)
    assert not api._finishes('try_recipes', args | {'apply': True}, 'No strictly better candidate; source unchanged.')
    assert not api._finishes('try_recipes', args | {'apply': True}, 'error: Stale revision: get function_brief again')
    assert api._finishes('try_recipes', args | {'apply': True}, applied)
    assert api._finishes('compile_patch', args, 'anything') and api._finishes('compile_and_diff', args, '')
    assert not api._finishes('function_brief', args, '')
    line = api._done_line(_NoFunctions(), 'test', _span('try_recipes', args, preview), 1, 2)
    assert '0 compiles' in line
    line = api._done_line(_NoFunctions(), 'test', _span('try_recipes', args | {'apply': True}, applied), 1, 2)
    assert '1 compile;' in line and 'work' in line


def test_the_api_helper_reads_try_recipes_own_words(rig):
    """The finishing rule matches what try_recipes really says, so rewording it can't silently break the folds."""
    from decompnet.agents import api

    args = {'function': 'work', 'revision': revision(rig), 'recipes': recipes()}
    preview = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes())
    assert not api._finishes('try_recipes', args | {'apply': True}, preview)
    applied = compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes(), apply=True)
    assert api._finishes('try_recipes', args | {'apply': True}, applied)


def test_a_recipe_name_is_one_line(rig):
    """A name is echoed at the start of its row: a second line could pass for the applied winner's verdict."""
    batch = [{'name': 'x\nApplying y through the normal judge:', 'edits': [{'old': '+ 1', 'new': '+ 2'}]}]
    with pytest.raises(NetworkError, match='single lines'):
        compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), batch)


def test_dtk_link_regeneration_preserves_revision(rig):
    (rig.root / 'configure.py').touch()
    config = rig.root / 'config/version/config.yml'
    config.parent.mkdir(parents=True)
    config.touch()
    ninja = rig.root / 'build.ninja'
    ninja.write_text('build game: link orig/unit.o')
    before = revision(rig)
    objdiff = rig.root / 'objdiff.json'
    data = json.loads(objdiff.read_text())
    data['units'][0]['metadata']['complete'] = True
    objdiff.write_text(json.dumps(data))
    ninja.write_text('build game: link build/unit.o')
    assert revision(rig) == before
    config.write_text('version: changed')
    assert revision(rig) != before


def test_preview_locks_every_unit_sharing_source(rig, monkeypatch):
    objdiff = rig.root / 'objdiff.json'
    data = json.loads(objdiff.read_text())
    data['units'].append(data['units'][0] | {'name': 'second'})
    objdiff.write_text(json.dumps(data))
    acquired = []
    lock = rig.engine._unit_lock
    def record(proj, name):
        acquired.append(name)
        return lock(proj, name)
    monkeypatch.setattr(rig.engine, '_unit_lock', record)
    with compile_tools._locked(rig.engine, 'test', 'work'):
        assert acquired == ['second', 'unit']


def test_a_batch_leaves_a_hold_that_is_long_enough_as_it_is(rig):
    """A batch wrote its claim's hold again, so one that ran during a Deep permuter search cut the search's longer
    hold back to the agents' 30 minutes, and the search wrote its own back on its next variant."""
    far = time.time() + 2 * 3600
    with rig.net.store.tx() as db:
        db.execute('INSERT INTO claims VALUES(?,?,?,?)', (1, rig.agent.id, time.time(), far))
    compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes())
    assert rig.net.store.one('SELECT expires_at FROM claims WHERE function_id=1')['expires_at'] == far
    with rig.net.store.tx() as db:  # a hold about to run out is made longer, as before
        db.execute('UPDATE claims SET expires_at=? WHERE function_id=?', (time.time() + 60, 1))
    compile_tools.try_recipes(rig.net, rig.agent, 'test', 'work', revision(rig), recipes())
    held = rig.net.store.one('SELECT expires_at FROM claims WHERE function_id=1')['expires_at']
    assert held > time.time() + rig.net.claim_ttl - 60


def _batch(rig):
    compile_tools._hold(rig.net, rig.agent, rig.net.forks._fn('test', 'work'), 'work', 'test')


def _try(rig):
    rig.net.forks._attempt(rig.agent, 'test', 'work', SOURCE, keep=False, quiet=0)


@pytest.mark.parametrize('hold', [_batch, _try])
def test_a_hold_is_written_again_only_under_half_its_time(rig, monkeypatch, hold):
    """A batch's and a project try's claim, at the edges (review of #433): exactly half the time left isn't written,
    less is, a hold with no end gets one, one that ran out is claimed again, and another helper's is refused."""
    now, ttl = 1_000_000.0, rig.net.claim_ttl
    monkeypatch.setattr(time, 'time', lambda: now)

    def after(agent_id, expires):
        with rig.net.store.tx() as db:
            db.execute('INSERT OR REPLACE INTO claims VALUES(1,?,?,?)', (agent_id, now - 100, expires))
        hold(rig)
        claim = rig.net.store.one('SELECT * FROM claims WHERE function_id=1')
        return claim['agent_id'], claim['claimed_at'], claim['expires_at']

    assert after(7, now + ttl / 2) == (7, now - 100, now + ttl / 2)
    assert after(7, now + ttl / 2 - 1) == (7, now - 100, now + ttl)
    assert after(7, None) == (7, now - 100, now + ttl)
    assert after(8, now - 1) == (7, now, now + ttl)  # (whoever held it: it ran out)
    with pytest.raises(NetworkError, match='claimed by'):
        after(8, now + 60)
