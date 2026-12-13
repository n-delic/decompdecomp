"""Compiler changes protect every match and publish scores only for validated settings."""
import json
from types import SimpleNamespace

import pytest

from decompnet.app.engine import RomNetwork
from decompnet.app.function_names import canonical_source
from decompnet.network import NetworkError
from decompnet.project import compiler_for


@pytest.fixture
def net(tmp_path, monkeypatch):
    n = RomNetwork(tmp_path / 'app.db', tmp_path)
    cfg = {'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'ido-5.3', 'flags': ['-O2'], 'timeout': 20}}
    with n.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,root,config) VALUES(?,?,?,?)',
                         ('demo', 'Demo', str(tmp_path), json.dumps(cfg))).lastrowid
        for i in range(85):
            db.execute('INSERT INTO functions(project_id,name,vram,size,status,matched_source,best_source,best_score,seed) VALUES(?,?,?,?,?,?,?,?,?)',
                       (pid, f'f{i}', 0x80001000+i*16, 16, 'matched' if i < 84 else 'open',
                        f'int f{i}(void){{return 1;}}' if i < 84 else None, f'int f{i}(void){{return 1;}}', 0 if i < 84 else 20, 'draft'))
    monkeypatch.setattr(n, '_judge_with', lambda *a: (False, SimpleNamespace(score=500), ''))
    return n


def test_manual_change_checks_every_match_and_leaves_no_trial_side_effects(net, monkeypatch):
    before = net.project_row('demo')['config']
    seen = []
    def regression(proj, header, only, **kw):
        assert net.project_row('demo')['config'] == before
        assert net.cfg(proj)['compiler']['flags'] == ['-O1']
        seen.extend(f['name'] for f in only)
        return [('f83', 'mismatch')]
    monkeypatch.setattr(net, 'regression_test', regression)
    with pytest.raises(NetworkError, match="wouldn't match"):
        net.set_compiler('demo', 'ido-5.3', ['-O1'], guard=False)
    assert len(seen) == 84 and 'f83' in seen
    assert net.project_row('demo')['config'] == before
    assert net._function('f84', 'demo')['seed'] == 'draft'
    assert net.store.one('SELECT COUNT(*) AS n FROM events')['n'] == 0


def test_success_rebases_open_scores_and_preserves_range_matches(net, monkeypatch):
    net._update_cfg('demo', lambda c: c.__setitem__('compiler_ranges', [
        {'start': 0x80001000, 'end': 0x80001010, 'toolchain': 'ido-5.3', 'flags': ['-O3']}]))
    def regression(proj, header, only, **kw):
        assert len(only) == 83 and all(f['name'] != 'f0' for f in only)
        return []
    monkeypatch.setattr(net, 'regression_test', regression)
    net.set_compiler('demo', 'ido-5.3', ['-O1'])
    assert net._function('f84', 'demo')['best_score'] == 500
    assert net._function('f84', 'demo')['seed'] is None
    assert net._function('f0', 'demo')['status'] == 'matched'


def test_a_helper_saving_an_attempt_mid_check_does_not_abort_the_change(net, monkeypatch):
    def regression(*a, **kw):
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_source='new code' WHERE name='f84'")
        return []
    monkeypatch.setattr(net, 'regression_test', regression)
    net.set_compiler('demo', 'ido-5.3', ['-O1'])
    assert net.cfg(net.project_row('demo'))['compiler']['flags'] == ['-O1']
    assert net._function('f84', 'demo')['best_source'] == 'new code'


def test_a_match_made_mid_check_is_checked_and_the_change_applied(net, monkeypatch):
    checked = []
    def regression(proj, header, only, **kw):
        names = [f['name'] for f in only]
        checked.append(names)
        if len(checked) == 1:
            with net.store.tx() as db:
                db.execute("UPDATE functions SET status='matched', matched_source='x' WHERE name='f84'")
        return [(n, 'mismatch') for n in names if n == 'f84']
    monkeypatch.setattr(net, 'regression_test', regression)
    net.set_compiler('demo', 'ido-5.3', ['-O1'])
    cfg = net.cfg(net.project_row('demo'))
    fn = net._function('f84', 'demo')
    assert cfg['compiler']['flags'] == ['-O1'] and fn['status'] == 'matched'
    assert compiler_for(cfg, fn['vram'], fn)['flags'] == ['-O2']  # it keeps what it matched with
    assert checked[1] == ['f84']


def test_range_changes_use_the_same_private_validation_and_rebase(net, monkeypatch):
    monkeypatch.setattr(net, 'regression_test', lambda *a, **kw: [])
    net.set_compiler_ranges('demo', [[0x80001540, 0x80001550]], 'ido-5.3', ['-O3'])
    assert net._function('f84', 'demo')['best_score'] == 500
    assert net._function('f83', 'demo')['seed'] == 'draft'


def test_old_function_names_replay_without_changing_literals_or_formatting():
    fn = {'name': 'get_block', 'vram': 0x80001234, 'meta': json.dumps({'naming': {'original_name': 'func_80001234', 'previous_name': 'block'}})}
    source = '/* func_80001234 */\nchar *s="func_80001234";\nint func_80001234(void)\n{ return block(); }\n'
    assert canonical_source(fn, source) == '/* func_80001234 */\nchar *s="func_80001234";\nint get_block(void)\n{ return get_block(); }\n'


def test_replay_accepts_slim_rows_from_range_checks():
    assert canonical_source({'name': 'block', 'vram': 0x80001234}, 'int func_80001234(void) { return 1; }') == 'int block(void) { return 1; }'


def test_in_flight_old_profile_attempt_is_saved_without_stale_green(net):
    fn = net._function('f84', 'demo')
    agent, _ = net.local_agent('worker')
    with pytest.raises(NetworkError, match='attempt is saved'):
        net._record(fn, agent, 0, 'new candidate', 0, matched=True,
                    effective_settings={'compiler': {'toolchain': 'ido-5.3', 'flags': ['-O1']}})
    current = net._function('f84', 'demo')
    assert current['status'] == 'open' and current['best_score'] == 20
    assert net.store.one('SELECT source FROM attempts')['source'] == 'new candidate'


def test_range_check_does_not_block_unrelated_function_progress(net, monkeypatch):
    def regression(*a, **kw):
        with net.store.tx() as db:
            db.execute("UPDATE functions SET best_source='unrelated new code' WHERE name='f84'")
        return []
    monkeypatch.setattr(net, 'regression_test', regression)
    net.set_compiler_ranges('demo', [[0x80001000, 0x80001010]], 'ido-5.3', ['-O3'])
    assert net._function('f84', 'demo')['best_source'] == 'unrelated new code'
    assert len(net.cfg(net.project_row('demo'))['compiler_ranges']) == 1


@pytest.fixture
def cleanup_net(net, monkeypatch):
    from decompnet.app import compiler_cleanup
    cfg = json.loads(net.project_row('demo')['config'])
    cfg['compiler_ranges'] = [{'start': 0x80001000, 'end': 0x80001020, 'toolchain': 'ido-5.3', 'flags': ['-O1']}]
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?', (json.dumps(cfg), 'demo'))
    monkeypatch.setattr(compiler_cleanup.toolchains, 'installed', lambda tc: object())
    return net


def test_cleanup_removes_a_profile_only_when_every_function_moves(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    n = cleanup_net
    before = [tuple(r) for r in n.store.all('SELECT name,status,matched_source FROM functions ORDER BY id')]
    monkeypatch.setattr(n, '_judge_with', lambda proj, fn, tc, flags, source: (fn['name'] == 'f0', None, ''))
    monkeypatch.setattr(n, 'regression_test', lambda *a, **k: pytest.fail('nothing moved, so nothing to recheck'))
    out = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None)
    # f1 cannot leave -O1, so the profile stays and f0 is not moved on its own.
    assert out['changed'] == [] and out['profiles_after'] == out['profiles_before']
    assert compiler_for(n.cfg(n.project_row('demo')), 0x80001000)['flags'] == ['-O1']
    assert before == [tuple(r) for r in n.store.all('SELECT name,status,matched_source FROM functions ORDER BY id')]


def test_cleanup_moves_all_functions_of_a_removable_profile(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    n = cleanup_net
    monkeypatch.setattr(n, '_judge_with', lambda proj, fn, tc, flags, source: (True, None, ''))
    checked = []
    def regression(proj, header, only, **kwargs):
        checked.extend(fn['name'] for fn in only)
        return []
    monkeypatch.setattr(n, 'regression_test', regression)
    out = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None)
    assert {r['function'] for r in out['changed']} == {'f0', 'f1'}
    assert out['profiles_after'] == 1 and 'f0' in checked
    cfg = n.cfg(n.project_row('demo'))
    assert compiler_for(cfg, 0x80001000)['flags'] == ['-O2'] and compiler_for(cfg, 0x80001010)['flags'] == ['-O2']


def test_cleanup_final_guard_rejects_regression(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    n = cleanup_net
    before = n.project_row('demo')['config']
    monkeypatch.setattr(n, '_judge_with', lambda *args: (True, None, ''))
    monkeypatch.setattr(n, 'regression_test', lambda *args, **kwargs: [('f0', 'mismatch')])
    with pytest.raises(NetworkError, match="wouldn't match"):
        compiler_cleanup.cleanup(n, 'demo', log=lambda _: None)
    assert n.project_row('demo')['config'] == before


def test_cleanup_cancellation_does_not_apply_partial_results(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    n = cleanup_net
    before = n.project_row('demo')['config']
    tested = []
    def judge(*args):
        tested.append(True)
        return True, None, ''
    monkeypatch.setattr(n, '_judge_with', judge)
    class Log:
        def __call__(self, message):
            pass
        def check_cancel(self):
            if tested:
                raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError, match='cancelled'):
        compiler_cleanup.cleanup(n, 'demo', log=Log())
    assert n.project_row('demo')['config'] == before


def test_cleanup_removes_redundant_default_ranges_without_rejudging(net, monkeypatch):
    from decompnet.app import compiler_cleanup
    cfg = json.loads(net.project_row('demo')['config'])
    cfg['compiler_ranges'] = [{'start': 0x80001000, 'end': 0x80001010, 'toolchain': 'ido-5.3', 'flags': ['-O2']}]
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?', (json.dumps(cfg), 'demo'))
    monkeypatch.setattr(compiler_cleanup.toolchains, 'installed', lambda tc: object())
    monkeypatch.setattr(net, 'regression_test', lambda *a, **kw: pytest.fail('unchanged effective settings need no rejudge'))
    out = compiler_cleanup.cleanup(net, 'demo', log=lambda _: None)
    assert out['changed'] == [] and out['ranges_before'] == 1 and out['ranges_after'] == 0
    assert net.cfg(net.project_row('demo'))['compiler_ranges'] == []


def test_cleanup_skips_shared_overlay_addresses(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    n = cleanup_net
    with n.store.tx() as db:
        db.execute("UPDATE functions SET vram=? WHERE name='f1'", (0x80001000,))
    before = n.project_row('demo')['config']
    monkeypatch.setattr(n, '_judge_with', lambda *args: pytest.fail('shared overlay profiles need separate proof'))
    out = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None)
    assert out['skipped'] == 2 and out['changed'] == []
    assert n.project_row('demo')['config'] == before
    assert {r['function'] for r in out['skipped_functions']} == {'f0', 'f1'}
    assert all('another overlay' in r['reason'] for r in out['skipped_functions'])


def test_cleanup_names_why_each_skipped_function_stays(cleanup_net, monkeypatch):
    """A game whose only holdouts are set-aside assembly used to be told they were busy or shared-address."""
    from decompnet.app import compiler_cleanup
    n = cleanup_net
    with n.store.tx() as db:
        db.execute("UPDATE functions SET status='asm' WHERE name='f1'")
    monkeypatch.setattr(n, '_judge_with', lambda *args: (True, None, ''))
    lines = []
    out = compiler_cleanup.cleanup(n, 'demo', log=lines.append, shrink=False)
    rows = {r['function']: r for r in out['skipped_functions']}
    assert out['skipped'] == len(rows) and 'f1' in rows
    assert rows['f1']['status'] == 'asm' and 'assembly' in rows['f1']['reason']
    assert rows['f1']['profile'] == 'ido-5.3 -O1'
    assert any('assembly' in line and 'cannot move' in line for line in lines)


def test_cleanup_calls_sdk_code_sdk_not_assembly(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    n = cleanup_net
    meta = json.dumps({'verified_assembly': {'kind': 'sdk', 'verification_method': 'sdk-signature', 'verified': True}})
    with n.store.tx() as db:
        db.execute("UPDATE functions SET status='asm', meta=? WHERE name='f1'", (meta,))
    monkeypatch.setattr(n, '_judge_with', lambda *args: (True, None, ''))
    out = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None, shrink=False)
    row = next(r for r in out['skipped_functions'] if r['function'] == 'f1')
    assert row['status'] == 'SDK' and 'SDK library code' in row['reason'] and 'assembly' not in row['reason']


def test_matched_function_cannot_apply_partial_profile_even_with_override(net, monkeypatch):
    before = net.project_row('demo')['config']
    monkeypatch.setattr(net, '_judge_with', lambda *a: (False, SimpleNamespace(score=1), ''))
    with pytest.raises(NetworkError, match='byte for byte'):
        net.apply_function_compiler('demo', 'f0', 'ido-5.3', ['-O1'], allow_non_improving=True)
    assert net.project_row('demo')['config'] == before
    assert net._function('f0', 'demo')['status'] == 'matched'


def test_matched_function_can_return_to_verified_default_without_reopening(cleanup_net, monkeypatch):
    n = cleanup_net
    before = n._function('f0', 'demo')['matched_source']
    monkeypatch.setattr(n, '_judge_with', lambda *a: (True, SimpleNamespace(score=0), ''))
    monkeypatch.setattr(n, 'regression_test', lambda *a, **k: [])
    n.apply_function_compiler('demo', 'f0', 'ido-5.3', ['-O2'])
    fn = n._function('f0', 'demo')
    assert fn['status'] == 'matched' and fn['matched_source'] == before
    from decompnet.project import compiler_for
    cfg = n.cfg(n.project_row('demo'))
    assert compiler_for(cfg, fn['vram'])['flags'] == ['-O2']
    assert compiler_for(cfg, 0x80001010)['flags'] == ['-O1']


def test_selected_profile_checks_all_matches_against_only_default(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    n = cleanup_net
    cfg = json.loads(n.project_row('demo')['config'])
    cfg['compiler_ranges'].append({'start': 0x80001020, 'end': 0x80001030, 'toolchain': 'ido-5.3', 'flags': ['-O3']})
    with n.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?', (json.dumps(cfg), 'demo'))
    calls = []
    def judge(proj, fn, tc, flags, source):
        calls.append((fn['name'], flags))
        return fn['name'] == 'f0', SimpleNamespace(score=0), ''
    monkeypatch.setattr(n, '_judge_with', judge)
    monkeypatch.setattr(n, 'regression_test', lambda *a, **k: [])
    out = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None,
                                   source_profile={'toolchain': 'ido-5.3', 'flags': ['-O1']})
    assert calls == [('f0', ['-O2']), ('f1', ['-O2'])]
    assert [item['function'] for item in out['changed']] == ['f0']
    cfg = n.cfg(n.project_row('demo'))
    assert compiler_for(cfg, 0x80001000)['flags'] == ['-O2']
    assert compiler_for(cfg, 0x80001010)['flags'] == ['-O1']
    assert compiler_for(cfg, 0x80001020)['flags'] == ['-O3']


def test_selected_default_or_missing_profile_is_rejected(cleanup_net):
    from decompnet.app import compiler_cleanup
    for flags in (['-O2'], ['-O9']):
        with pytest.raises(NetworkError, match='no longer in use'):
            compiler_cleanup.cleanup(cleanup_net, 'demo', log=lambda _: None,
                                     source_profile={'toolchain': 'ido-5.3', 'flags': flags})


def test_profile_migration_prefers_default_even_when_default_is_less_common(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    n = cleanup_net
    cfg = json.loads(n.project_row('demo')['config'])
    cfg['compiler_ranges'] = [{'start': 0x80001000, 'end': 0x80001000 + 84 * 16,
                              'toolchain': 'ido-5.3', 'flags': ['-O1']}]
    with n.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?', (json.dumps(cfg), 'demo'))
    monkeypatch.setattr(n, '_judge_with', lambda *a: (True, SimpleNamespace(score=0), ''))
    monkeypatch.setattr(n, 'regression_test', lambda *a, **k: [])
    out = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None,
                                   source_profile={'toolchain': 'ido-5.3', 'flags': ['-O1']})
    assert out['tested'] == 84 and len(out['changed']) == 84
    assert out['profiles_after'] == 1


def test_suggestion_range_reports_validation_and_score_stages(net, monkeypatch):
    net._update_cfg('demo', lambda cfg: cfg.__setitem__('suggestions', [
        {'id': 1, 'toolchain': 'ido-5.3', 'flags': ['-O1'], 'ranges': [[0x80001000, 0x80001550]], 'status': 'suggested'}]))
    def regression(proj, header, only, progress, **kwargs):
        progress({'done': len(only), 'total': len(only)})
        return []
    monkeypatch.setattr(net, 'regression_test', regression)
    lines = []
    net.resolve_suggestion('demo', 1, True, log=lines.append)
    assert 'Checking 84 matched functions before changing compiler settings.' in lines
    assert 'Checked 84 of 84 affected matches.' in lines
    assert any('Updating score 1 of 1: f84' in line for line in lines)
    assert net.cfg(net.project_row('demo'))['suggestions'][0]['status'] == 'applied'


def test_saved_attempts_rescore_in_parallel_without_publishing_trial_settings(net, monkeypatch):
    import threading
    # Other migration fixtures mutate the shared parsed-config cache; isolate this concurrency check.
    monkeypatch.setattr(net, 'cfg', lambda proj: json.loads(proj['config']))
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='open',matched_source=NULL,best_score=25 WHERE name='f83'")
    before = net.project_row('demo')['config']
    barrier = threading.Barrier(2)
    seen = []
    def judge(proj, fn, tc, flags, source):
        assert net.store.one("SELECT config FROM projects WHERE slug='demo'")['config'] == before
        assert flags == ['-O1']
        seen.append(fn['name'])
        barrier.wait(timeout=2)  # A serial rescore cannot reach the second participant.
        return False, SimpleNamespace(score=123), ''
    monkeypatch.setattr(net, '_judge_with', judge)
    monkeypatch.setattr(net, 'regression_test', lambda *a, **kw: [])
    snapshots = []
    def log(line):pass
    log.progress = lambda value:snapshots.append(dict(value))
    net.set_compiler('demo', 'ido-5.3', ['-O1'], log=log)
    assert set(seen) == {'f83','f84'}
    assert net._function('f83','demo')['best_score'] == 123
    assert net._function('f84','demo')['best_score'] == 123
    updates = [p for p in snapshots if p['phase'] == 'Updating saved scores']
    assert [(p['done'],p['total']) for p in updates] == [(0,2),(1,2),(2,2)]
    assert snapshots[-1]['phase'] == 'Compiler settings saved'


def test_parallel_rescore_failure_preserves_settings_and_all_saved_scores(net, monkeypatch):
    before = net.project_row('demo')['config']
    monkeypatch.setattr(net, 'regression_test', lambda *a, **kw: [])
    def judge(*args):raise RuntimeError('test compiler failed')
    monkeypatch.setattr(net, '_judge_with', judge)
    with pytest.raises(RuntimeError, match='test compiler failed'):
        net.set_compiler('demo', 'ido-5.3', ['-O1'])
    assert net.project_row('demo')['config'] == before
    assert net._function('f84','demo')['best_score'] == 20
    assert net._function('f84','demo')['seed'] == 'draft'


def test_compare_with_another_profile_is_read_only_then_moves(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    n = cleanup_net
    source = {'toolchain': 'ido-5.3', 'flags': ['-O1']}
    target = {'toolchain': 'ido-5.3', 'flags': ['-O3']}
    monkeypatch.setattr(n, '_judge_with', lambda proj, fn, tc, flags, src: (fn['name'] == 'f0', None, ''))
    monkeypatch.setattr(n, 'regression_test', lambda *a, **k: [])
    before = n.project_row('demo')['config']
    out = compiler_cleanup.compare(n, 'demo', source, target, log=lambda _: None)
    assert out['matches'] == ['f0'] and [f['function'] for f in out['failures']] == ['f1']
    assert n.project_row('demo')['config'] == before
    moved = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None, source_profile=source, target_profile=target)
    assert [item['function'] for item in moved['changed']] == ['f0'] and moved['unchanged'] == 1
    cfg = n.cfg(n.project_row('demo'))
    assert compiler_for(cfg, 0x80001000)['flags'] == ['-O3'] and compiler_for(cfg, 0x80001010)['flags'] == ['-O1']
    with pytest.raises(NetworkError, match='different compiler profile'):
        compiler_cleanup.compare(n, 'demo', source, source, log=lambda _: None)


def test_moving_a_function_with_its_own_setting_changes_that_setting():
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    fn = {'name': 'f0', 'vram': 0x80001000, 'rom_offset': 0x40}
    own = {'vram': 0x80001000, 'function': 'f0', 'toolchain': 'ido-5.3', 'flags': ['-O1']}
    config = {'compiler': {'toolchain': 'ido-5.3', 'flags': ['-O2']}, 'function_compilers': {'64:2147487744': own}}
    compiler_cleanup.move_function(config, fn, 0x80001010, ('ido-5.3', ('-O3',)))
    assert compiler_for(config, fn['vram'], fn)['flags'] == ['-O3'] and not config.get('compiler_ranges')
    compiler_cleanup.move_function(config, fn, 0x80001010, ('ido-5.3', ('-O2',)))
    assert config['function_compilers'] == {}


def test_a_range_outside_the_game_is_refused(net, monkeypatch):
    """A GBA game's agent wrote 0x38E04-0x80390E4 for 0x08038E04 (it lost its 0x08): its range check grew it to nearly
    the whole game, and Apply could only fail. A range must start and end among the game's functions."""
    monkeypatch.setattr(net, 'regression_test', lambda *a, **kw: [])
    with pytest.raises(NetworkError, match="isn't inside the game's code"):
        net.set_compiler_ranges('demo', [[0x80001540, 0x90000000]], 'ido-5.3', ['-O3'])
    agent, _ = net.local_agent('worker')
    with pytest.raises(NetworkError, match="isn't inside the game's code"):
        net.suggest(agent, 'demo', 'built by -O3', compiler='ido-5.3', flags='-O3', ranges='0x80001540-0x90000000')
    assert net.cfg(net.project_row('demo')).get('suggestions', []) == []
    net.set_compiler_ranges('demo', [[0x80001540, 0x90000000]], None)  # taking one out is never refused


def test_check_again_takes_out_a_range_outside_the_game(net, monkeypatch):
    """A range applied before such ranges were refused (a GBA game's 0x38E04-0x80390E4) is taken out by Check again;
    ranges inside the game stay."""
    monkeypatch.setattr(net, 'regression_test', lambda *a, **kw: [])
    cfg = net.cfg(net.project_row('demo'))
    inside = {'start': 0x80001000, 'end': 0x80001010, 'toolchain': 'ido-5.3', 'flags': ['-O3']}
    cfg['compiler_ranges'] = [{'start': 0x1000, 'end': 0x80001000, 'toolchain': 'ido-5.3', 'flags': ['-O1']}, inside]
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?', (json.dumps(cfg), 'demo'))
    assert net.drop_ranges_outside('demo') == 1
    assert net.cfg(net.project_row('demo'))['compiler_ranges'] == [inside]
    assert net.drop_ranges_outside('demo') == 0


def test_cleanup_shrink_moves_matching_functions_despite_holdout(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    n = cleanup_net
    monkeypatch.setattr(n, '_judge_with', lambda proj, fn, tc, flags, source: (fn['name'] == 'f0', SimpleNamespace(score=0 if fn['name'] == 'f0' else 10), ''))
    monkeypatch.setattr(n, 'regression_test', lambda *a, **k: [])
    out = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None, shrink=True)
    assert [r['function'] for r in out['changed']] == ['f0']
    cfg = n.cfg(n.project_row('demo'))
    assert compiler_for(cfg, 0x80001000)['flags'] == ['-O2']
    assert compiler_for(cfg, 0x80001010)['flags'] == ['-O1']


def test_cleanup_repair_fallback_matches_and_saves_repaired_source(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    n = cleanup_net
    repaired_c = 'int f1(void) { return 42; }\n'
    monkeypatch.setattr(
        compiler_cleanup, '_try_local_repair',
        lambda net, proj, fn, target, diff, check_cancel, limit=12: (repaired_c, 'test_family', 1) if fn['name'] == 'f1' else (None, '', 0),
    )
    monkeypatch.setattr(
        n, '_judge_with',
        lambda proj, fn, tc, flags, source: (fn['name'] == 'f0' or source == repaired_c, SimpleNamespace(score=0 if (fn['name'] == 'f0' or source == repaired_c) else 15), ''),
    )
    seen_sources = {}
    def regression(proj, header, only, **kwargs):
        for fn in only:
            seen_sources[fn['name']] = fn['matched_source']
        return []
    monkeypatch.setattr(n, 'regression_test', regression)
    out = compiler_cleanup.cleanup(n, 'demo', log=lambda _: None, repair=True)
    assert {r['function'] for r in out['changed']} == {'f0', 'f1'}
    assert out['repaired'] == 1 and out['profiles_after'] == 1
    assert seen_sources['f1'] == repaired_c
    assert n._function('f1', 'demo')['matched_source'] == repaired_c
    assert compiler_for(n.cfg(n.project_row('demo')), 0x80001010)['flags'] == ['-O2']


def test_cleanup_compacts_redundant_function_overrides_and_gap_ranges(net, monkeypatch):
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    cfg = json.loads(net.project_row('demo')['config'])
    # Put f0 and f2 in -O1 ranges separated by f1 (marked asm), plus a redundant override on f0 matching -O1.
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='asm' WHERE name='f1'")
    f0 = net._function('f0', 'demo')
    cfg['compiler_ranges'] = [
        {'start': 0x80001000, 'end': 0x80001010, 'toolchain': 'ido-5.3', 'flags': ['-O1']},
        {'start': 0x80001020, 'end': 0x80001030, 'toolchain': 'ido-5.3', 'flags': ['-O1']},
    ]
    cfg['function_compilers'] = {
        'f0_key': {'vram': f0['vram'], 'function': 'f0', 'toolchain': 'ido-5.3', 'flags': ['-O1']},
    }
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?', (json.dumps(cfg), 'demo'))
    monkeypatch.setattr(compiler_cleanup.toolchains, 'installed', lambda tc: object())
    monkeypatch.setattr(net, '_judge_with', lambda *a: (False, SimpleNamespace(score=10), ''))
    monkeypatch.setattr(net, 'regression_test', lambda *a, **k: [])
    out = compiler_cleanup.cleanup(net, 'demo', log=lambda _: None)
    assert out['ranges_before'] == 2 and out['ranges_after'] == 1
    assert out['overrides_before'] == 1 and out['overrides_after'] == 0
    after_cfg = net.cfg(net.project_row('demo'))
    assert compiler_for(after_cfg, 0x80001000)['flags'] == ['-O1']
    assert compiler_for(after_cfg, 0x80001020)['flags'] == ['-O1']


def test_outliers_and_rematch_outliers_reopens_to_neighbours_profile(cleanup_net, monkeypatch):
    from decompnet.app import compiler_cleanup
    from decompnet.project import compiler_for
    n = cleanup_net
    listing = compiler_cleanup.outliers(n, 'demo')
    assert len(listing['groups']) == 1
    assert listing['groups'][0]['profile'] == {'toolchain': 'ido-5.3', 'flags': ['-O1']}
    assert listing['groups'][0]['count'] == 2
    assert all(f['target'] == {'toolchain': 'ido-5.3', 'flags': ['-O2']} for f in listing['groups'][0]['functions'])

    monkeypatch.setattr(n, '_judge_with', lambda proj, fn, tc, flags, source: (fn['name'] == 'f0', SimpleNamespace(score=0 if fn['name'] == 'f0' else 25), ''))
    monkeypatch.setattr(n, 'regression_test', lambda proj, header, only, **kwargs: [('f1', 'mismatch')] if any(f['name'] == 'f1' for f in only) else [])
    out = compiler_cleanup.rematch_outliers(n, 'demo', source_profile={'toolchain': 'ido-5.3', 'flags': ['-O1']}, log=lambda _: None)
    assert len(out['moved']) == 2 and out['reopened'] == ['f1']
    f1 = n._function('f1', 'demo')
    assert f1['status'] == 'open' and f1['best_source'] and f1['best_score'] == 25
    assert compiler_for(n.cfg(n.project_row('demo')), 0x80001010)['flags'] == ['-O2']
    notes = n.store.all('SELECT text FROM notes WHERE function_id=?', f1['id'])
    assert any('Reopened from outlier profile' in r['text'] for r in notes)


def test_default_compiler_change_reaches_the_home_catalog_row(tmp_path, monkeypatch):
    """The catalog kept the imported compiler after a switch, so reading it gave the wrong compiler."""
    n = RomNetwork(tmp_path / 'catalog.db', tmp_path, project_databases=True)
    cfg = {'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'ido-5.3', 'flags': ['-O2'], 'timeout': 20}}
    with n.project_registration(slug='demo', name='Demo', description='', arch='mips', big_endian=True,
                                root=tmp_path, config=cfg) as (db, pid):
        db.execute('INSERT INTO functions(project_id,name,vram,size,status,best_source,best_score) VALUES(?,?,?,?,?,?,?)',
                   (pid, 'f0', 0x80001000, 16, 'open', 'int f0(void){return 1;}', 20))
    monkeypatch.setattr(n, '_judge_with', lambda *a: (False, SimpleNamespace(score=500), ''))
    monkeypatch.setattr(n, 'regression_test', lambda *a, **k: [])
    n.set_compiler('demo', 'ido-5.3', ['-O1'])
    catalog = json.loads(n.store.one('SELECT config FROM projects WHERE slug=?', 'demo')['config'])
    assert catalog['compiler']['flags'] == ['-O1']
    assert n.cfg(n.project_row('demo'))['compiler']['flags'] == ['-O1']
