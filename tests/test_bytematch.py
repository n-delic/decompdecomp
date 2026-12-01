"""Tests for ByteMatch workflow generation, local report creation, and orphan branch push."""
from __future__ import annotations

import subprocess
from pathlib import Path

from decompnet import toolchains
from decompnet.app import bytematch, rebuildable_repository


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ['git', '-C', str(cwd), *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def test_artifact_name_reads_n64_cartridge_id(tmp_path: Path):
    rom = bytearray(0x40)
    rom[:4] = b'\x80\x37\x12\x40'
    rom[0x3B:0x3F] = b'NVLP'
    (tmp_path / 'baserom.z64').write_bytes(rom)
    assert bytematch.artifact_name(tmp_path, {'image': 'baserom.z64'}, 'v-rally-pal') == 'NVLP_report'


def test_artifact_name_falls_back_to_slug(tmp_path: Path):
    assert bytematch.artifact_name(tmp_path, {}, 'my-ps1-game') == 'my-ps1-game_report'


def test_write_workflow_creates_and_preserves_custom(tmp_path: Path):
    assert bytematch.write_workflow(tmp_path, {}, 'demo') is True
    workflow = tmp_path / bytematch.WORKFLOW_PATH
    text = workflow.read_text(encoding='utf-8')
    assert 'runs-on: ubuntu-latest' in text
    assert 'ref: bytematch-report' in text
    assert 'name: demo_report' in text
    assert "'src/**'" in text
    assert "'objdiff.json'" in text
    # Idempotent when unchanged.
    assert bytematch.write_workflow(tmp_path, {}, 'demo') is False

    # A hand-written workflow without our header is never overwritten.
    workflow.write_text('name: Custom ByteMatch\n', encoding='utf-8')
    assert bytematch.write_workflow(tmp_path, {}, 'demo') is False
    assert workflow.read_text(encoding='utf-8') == 'name: Custom ByteMatch\n'


def test_rebuildable_repository_allows_bytematch_workflow():
    assert rebuildable_repository.public(bytematch.WORKFLOW_PATH) is True
    assert '!/.github/workflows/progress.yml' in rebuildable_repository.ignore()


def test_generate_report_runs_targets_and_objdiff(tmp_path: Path, monkeypatch):
    (tmp_path / 'objdiff.json').write_text('{"units": []}\n', encoding='utf-8')
    monkeypatch.setattr(toolchains, 'installed', lambda name: name == 'objdiff-cli')
    monkeypatch.setattr(toolchains, 'binary', lambda name: Path('/fake/objdiff-cli'))
    calls: list[list[str]] = []

    def fake_command(cwd: Path, argv: list[str], log):
        calls.append(argv)
        if argv[0] == '/fake/objdiff-cli':
            out = Path(argv[argv.index('-o') + 1])
            out.write_bytes(b'{"measures": {"matched_code_percent": 50.0}}')
        return 0, ''

    report = bytematch.generate_report(tmp_path, fake_command, lambda _: None)
    assert report == b'{"measures": {"matched_code_percent": 50.0}}'
    assert calls[0][-2:] == ['build.py', 'targets']
    assert calls[1][:3] == ['/fake/objdiff-cli', 'report', 'generate']


def test_push_report_branch_creates_single_orphan_commit_without_touching_worktree(tmp_path: Path):
    remote = tmp_path / 'remote.git'
    remote.mkdir()
    _git(remote, 'init', '--bare')

    checkout = tmp_path / 'repo'
    checkout.mkdir()
    _git(checkout, 'init', '-b', 'main')
    _git(checkout, 'config', 'user.name', 'Test User')
    _git(checkout, 'config', 'user.email', 'test@example.com')
    _git(checkout, 'remote', 'add', 'origin', str(remote))
    (checkout / 'README.md').write_text('hello\n', encoding='utf-8')
    _git(checkout, 'add', 'README.md')
    _git(checkout, 'commit', '-m', 'Initial commit')
    main_head = _git(checkout, 'rev-parse', 'HEAD')

    bytematch.push_report_branch(checkout, b'{"v": 1}\n', ('origin', 'refs/heads/main'), lambda _: None)
    bytematch.push_report_branch(checkout, b'{"v": 2}\n', ('origin', 'refs/heads/main'), lambda _: None)

    # Working tree and main branch are untouched.
    assert _git(checkout, 'symbolic-ref', '--short', 'HEAD') == 'main'
    assert _git(checkout, 'rev-parse', 'HEAD') == main_head
    assert _git(checkout, 'status', '--short') == ''

    # Remote orphan branch has a single commit containing only report.json.
    assert _git(remote, 'rev-list', '--count', bytematch.REPORT_BRANCH) == '1'
    assert _git(remote, 'ls-tree', '--name-only', bytematch.REPORT_BRANCH) == bytematch.REPORT_FILE
    assert _git(remote, 'show', f'{bytematch.REPORT_BRANCH}:{bytematch.REPORT_FILE}') == '{"v": 2}'


def _repository_with_remote(tmp_path: Path) -> tuple[Path, Path]:
    remote = tmp_path / 'remote.git'
    remote.mkdir()
    _git(remote, 'init', '--bare')
    checkout = tmp_path / 'repo'
    checkout.mkdir()
    _git(checkout, 'init', '-b', 'main')
    _git(checkout, 'config', 'user.name', 'Test User')
    _git(checkout, 'config', 'user.email', 'test@example.com')
    _git(checkout, 'remote', 'add', 'origin', str(remote))
    (checkout / 'README.md').write_text('hello\n', encoding='utf-8')
    _git(checkout, 'add', 'README.md')
    _git(checkout, 'commit', '-m', 'Initial commit')
    return checkout, remote


def test_stored_report_is_published_once_and_only_when_it_changes(tmp_path: Path):
    checkout, remote = _repository_with_remote(tmp_path)
    assert bytematch.stored_report_refspec(checkout, 'origin', lambda _: None) is None  # (nothing stored yet)
    bytematch.store_report_branch(checkout, b'{"v": 1}\n', lambda _: None)
    assert _git(checkout, 'status', '--short') == ''
    refspec = bytematch.stored_report_refspec(checkout, 'origin', lambda _: None)
    assert refspec is not None
    _git(checkout, 'push', 'origin', refspec)
    assert bytematch.stored_report_refspec(checkout, 'origin', lambda _: None) is None
    bytematch.store_report_branch(checkout, b'{"v": 2}\n', lambda _: None)
    refspec = bytematch.stored_report_refspec(checkout, 'origin', lambda _: None)
    assert refspec is not None
    _git(checkout, 'push', 'origin', refspec)
    assert _git(remote, 'rev-list', '--count', bytematch.REPORT_BRANCH) == '1'
    assert _git(remote, 'show', f'{bytematch.REPORT_BRANCH}:{bytematch.REPORT_FILE}') == '{"v": 2}'


def test_a_report_branch_holding_other_files_is_never_force_pushed(tmp_path: Path):
    checkout, remote = _repository_with_remote(tmp_path)
    _git(checkout, 'branch', bytematch.REPORT_BRANCH)  # (someone's own branch of that name: README.md in it)
    assert bytematch.stored_report_refspec(checkout, 'origin', lambda _: None) is None
    assert _git(remote, 'branch', '--list', bytematch.REPORT_BRANCH) == ''


def test_generate_report_installs_the_pinned_objdiff_when_missing(tmp_path: Path, monkeypatch):
    (tmp_path / 'objdiff.json').write_text('{"units": []}\n', encoding='utf-8')
    installed = []
    monkeypatch.setattr(toolchains, 'installed', lambda name: bool(installed))
    monkeypatch.setattr(toolchains, 'ensure', lambda name, log: installed.append(name))
    monkeypatch.setattr(toolchains, 'binary', lambda name: Path('/fake/objdiff-cli'))

    def fake_command(cwd: Path, argv: list[str], log):
        if argv[0] == '/fake/objdiff-cli':
            Path(argv[argv.index('-o') + 1]).write_bytes(b'{}')
        return 0, ''

    assert bytematch.generate_report(tmp_path, fake_command, lambda _: None) is None  # (manual sync: as before)
    assert installed == []
    assert bytematch.generate_report(tmp_path, fake_command, lambda _: None, install=True) == b'{}'
    assert installed == ['objdiff-cli']


def test_linked_report_uses_verified_c_and_counts_one_function_per_export_entry():
    manifest = {'functions': [
        {'seg': 'game', 'name': 'matched', 'c': 'src/matched.c'},
        {'seg': 'game', 'name': 'assembly'},
    ]}
    report = {'measures': {'total_data': '4'}, 'categories': [{'id': 'game'}], 'units': [
        {'name': 'game/matched', 'metadata': {'progress_categories': ['game']},
         'functions': [{'name': 'matched', 'size': '20', 'fuzzy_match_percent': 99.0}]},
        {'name': 'game/assembly', 'metadata': {'complete': True, 'progress_categories': ['game']},
         'functions': [{'name': 'assembly', 'size': '12'}, {'name': 'data_label', 'size': '100'}]},
    ]}

    result = bytematch.linked_report(report, manifest)
    assert result['measures']['total_data'] == '4'
    for measures in (result['measures'], result['categories'][0]['measures']):
        assert measures['total_functions'] == 2
        assert measures['matched_functions'] == measures['complete_units'] == 1
        assert measures['matched_functions_percent'] == 50.0
        assert measures['total_code'] == '32'
        assert measures['matched_code'] == measures['complete_code'] == '20'
        assert measures['matched_code_percent'] == measures['fuzzy_match_percent'] == 62.5
    matched, assembly = result['units']
    assert matched['metadata']['source_path'] == 'src/matched.c'
    assert matched['functions'][0]['fuzzy_match_percent'] == 100.0
    assert assembly['metadata']['complete'] is False
    assert [fn['name'] for fn in assembly['functions']] == ['assembly']


def test_sdk_category_requires_exact_export_identity_and_assembly():
    functions = [
        {'seg': 'game', 'name': 'matched', 'vram': 100, 'rom': 10, 'c': 'src/matched.c'},
        {'seg': 'game', 'name': 'sdk', 'vram': 100, 'rom': 20},
        {'seg': 'game', 'name': 'other_overlay', 'vram': 100, 'rom': 30},
        {'seg': 'game', 'name': 'changed_boundary', 'vram': 200, 'rom': 40},
    ]
    units = [
        {'name': f"game/{fn['name']}", 'functions': [{'name': fn['name'], 'size': '20'}]}
        for fn in functions
    ]
    units.append({'name': 'custom', 'measures': {'total_data': '10', 'matched_data': '5'}})
    report = bytematch.linked_report(
        {'units': units}, {'functions': functions}, {(100, 10, 20), (100, 20, 20), (200, 40, 16)},
    )
    game, sdk = report['categories']
    assert (game['name'], sdk['name']) == ('Game code', 'SDK')
    assert report['measures']['total_functions'] == 4
    assert game['measures']['total_functions'] == 3
    assert game['measures']['matched_functions'] == 1
    assert game['measures']['matched_data_percent'] == 50.0
    assert sdk['measures']['total_functions'] == 1
    assert sdk['measures']['matched_functions'] == 0
    assert [unit['metadata']['progress_categories'] for unit in units] == [
        ['game'], ['sdk'], ['game'], ['game'], ['game'],
    ]
