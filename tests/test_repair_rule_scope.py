"""Implementation fingerprints are advisory and fresh for each foreground tool call."""
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context

import pytest

from decompnet import claim_stalls
from decompnet.app import tools
from tests.test_agent_workflow_efficiency import game


def test_one_tool_call_scans_once_and_next_call_is_fresh(tmp_path, monkeypatch):
    net, agent, _ = game(tmp_path)
    calls = []
    revision = [1]
    def rules():
        calls.append(True)
        return [('repair.py', str(revision[0]))]
    monkeypatch.setattr(claim_stalls, '_repair_rules', rules)
    def handler(*args, **kwargs):
        first = claim_stalls.repair_rules()
        for _ in range(100):assert claim_stalls.repair_rules() == first
        first.append(('caller-edit', 'not retained'))
        assert len(claim_stalls.repair_rules()) == 1
        return claim_stalls.repair_rules()[0][1]
    monkeypatch.setitem(tools.HANDLERS, 'project_info', handler)
    assert tools._dispatch(net, agent, 'game', 'project_info', {}, count_usage=False) == '1'
    assert len(calls) == 1
    revision[0] = 2
    assert tools._dispatch(net, agent, 'game', 'project_info', {}, count_usage=False) == '2'
    assert len(calls) == 2


def test_scope_detects_file_edits_next_operation_and_cleans_up_failure(tmp_path, monkeypatch):
    path = tmp_path / 'rule.py'
    path.write_text('first')
    monkeypatch.setattr(claim_stalls, '_repair_rules', lambda: [('rule.py', claim_stalls.file_digest(path))])
    with pytest.raises(ValueError, match='cancel'):
        with claim_stalls.rule_snapshot():
            first = claim_stalls.repair_rules()
            with claim_stalls.rule_snapshot():assert claim_stalls.repair_rules() == first
            path.write_text('other')
            assert claim_stalls.repair_rules() == first
            raise ValueError('cancel')
    with claim_stalls.rule_snapshot():assert claim_stalls.repair_rules() != first


def test_implementation_replacement_invalidates_snapshot(monkeypatch):
    monkeypatch.setattr(claim_stalls, '_repair_rules', lambda: [('rule.py', 'first')])
    with claim_stalls.rule_snapshot():
        assert claim_stalls.repair_rules() == [('rule.py', 'first')]
        monkeypatch.setattr(claim_stalls, '_repair_rules', lambda: [('rule.py', 'other')])
        assert claim_stalls.repair_rules() == [('rule.py', 'other')]


def test_copied_context_does_not_share_fingerprint_between_threads(monkeypatch):
    calls = []
    def rules():
        calls.append(True)
        return [('rule.py', str(len(calls)))]
    monkeypatch.setattr(claim_stalls, '_repair_rules', rules)
    monkeypatch.setattr(claim_stalls, '_recent', None)
    with claim_stalls.rule_snapshot():
        assert claim_stalls.repair_rules() == [('rule.py', '1')]
        context = copy_context()
        with ThreadPoolExecutor(1) as pool:
            assert pool.submit(context.run, claim_stalls.repair_rules).result() == [('rule.py', '2')]
        assert claim_stalls.repair_rules() == [('rule.py', '1')]
    # outside a snapshot a caller reuses the stamp the other thread just made for a few seconds (b1c7611da); this
    # asserts a fresh one after they pass
    claim_stalls._recent = None
    assert claim_stalls.repair_rules() == [('rule.py', '3')]


def test_repair_rules_cache_avoids_rescan_and_invalidates_on_changes(tmp_path, monkeypatch):
    root = tmp_path / 'pkg'
    app = root / 'app'
    arch = root / 'arch'
    library = tmp_path / 'lib'
    app.mkdir(parents=True)
    arch.mkdir(parents=True)
    library.mkdir(parents=True)

    app_rule = app / 'alpha_repairs.py'
    app_rule.write_text('v1', encoding='utf-8')
    fixed_file = app / 'trial_evidence.py'
    fixed_file.write_text('fixed1', encoding='utf-8')
    lib_rule = library / 'beta_repairs.py'
    lib_rule.write_text('lib1', encoding='utf-8')

    scans = []
    real_scan_dir = claim_stalls._scan_dir

    def counted_scan_dir(path):
        scans.append(path)
        return real_scan_dir(path)

    monkeypatch.setattr(claim_stalls, '_scan_dir', counted_scan_dir)
    monkeypatch.setattr(claim_stalls, '_rules_cache', {})

    first = claim_stalls._scan_repair_rules(root, library)
    assert len(scans) == 2  # app + library scanned once
    by_name = dict(first)
    assert 'alpha_repairs.py' in by_name
    assert 'beta_repairs.py' in by_name
    assert 'trial_evidence.py' in by_name

    # Repeated calls on an unchanged tree must not rescan directories or share mutable list state.
    scans.clear()
    second = claim_stalls._scan_repair_rules(root, library)
    assert second == first
    assert scans == []
    second.append(('mutated.py', 'x'))
    assert claim_stalls._scan_repair_rules(root, library) == first
    assert scans == []

    # Modifying a file in place immediately updates its digest without rescanning directories.
    fixed_file.write_text('fixed2-updated-content', encoding='utf-8')
    third = claim_stalls._scan_repair_rules(root, library)
    assert dict(third)['trial_evidence.py'] != by_name['trial_evidence.py']
    assert scans == []

    # Adding a new *repairs.py file immediately invalidates the directory cache.
    gamma = app / 'gamma_repairs.py'
    gamma.write_text('gamma1', encoding='utf-8')
    fourth = claim_stalls._scan_repair_rules(root, library)
    assert 'gamma_repairs.py' in dict(fourth)
    assert len(scans) == 2

    # Adding a library file shadowing an app file immediately switches to the library file.
    scans.clear()
    shadow = library / 'trial_evidence.py'
    shadow.write_text('library-shadow', encoding='utf-8')
    fifth = claim_stalls._scan_repair_rules(root, library)
    assert dict(fifth)['trial_evidence.py'] != dict(fourth)['trial_evidence.py']
    assert len(scans) == 2

    # Removing a rule file immediately removes it from the result.
    scans.clear()
    gamma.unlink()
    sixth = claim_stalls._scan_repair_rules(root, library)
    assert 'gamma_repairs.py' not in dict(sixth)
    assert len(scans) == 2


def test_repair_rules_matches_uncached_pathlib_glob():
    from pathlib import Path

    import decomprepair

    root = Path(claim_stalls.__file__).parent
    app = root / 'app'
    library = Path(decomprepair.__file__).parent
    paths = [
        *app.glob('*repairs.py'),
        *(app / name for name in claim_stalls._APP_RULE_FILES),
        *(root / name for name in claim_stalls._ROOT_RULE_FILES),
        *(root / 'arch' / name for name in claim_stalls._ARCH_RULE_FILES),
    ]
    paths = [library / p.name if (library / p.name).exists() else p for p in paths]
    paths = sorted(set(paths) | set(library.glob('*repairs.py')), key=lambda p: (p.name, str(p)))
    expected = [(p.name, claim_stalls.file_digest(p)) for p in paths]
    assert claim_stalls._repair_rules() == expected
    assert claim_stalls._repair_rules() == expected
