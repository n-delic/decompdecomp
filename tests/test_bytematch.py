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


def test_linked_report_counts_what_the_app_counts_not_the_exports_stale_extents():
    """A complete N64 game's report said 82.8%: the export's build.json still listed padding archived since, a
    matched function under the extent that held its trimmed padding, a match whose C the standalone check kept out
    and assembly set aside. The report now takes the app's live functions, names and verdicts."""
    import sqlite3
    db = sqlite3.connect(':memory:')
    db.row_factory = sqlite3.Row
    db.execute('CREATE TABLE functions(project_id, name, rom_offset, size, status, gone_mark, aside_mark)')
    db.executemany('INSERT INTO functions VALUES (1,?,?,?,?,?,?)', [
        ('func_100', 0x100, 0xC, 'open', 1, None),         # padding archived (gone)
        ('drawFrame', 0x10C, 0x44, 'matched', None, None),  # matched after its padding was trimmed off
        ('kept_asm', 0x200, 0x20, 'matched', None, None),   # matched, export kept its assembly
        ('osSdk', 0x300, 0x40, 'asm', None, None),          # proven SDK, set aside
        ('libOpen', 0x400, 0x10, 'open', None, 'library'),  # library set aside, not done: off the total
    ])

    class Store:
        def all(self, sql, *args):
            return db.execute(sql, args).fetchall()

    functions = bytematch.app_functions(Store(), {'id': 1})
    entries = [('func_100', 0x100, 0x50, None), ('kept_asm', 0x200, 0x20, None), ('osSdk', 0x300, 0x40, None),
               ('libOpen', 0x400, 0x10, None), ('data_500', 0x500, 0x30, None)]
    manifest = {'functions': [{'seg': 'main', 'name': n, 'rom': r, 'vram': r, **({'c': c} if c else {})}
                              for n, r, _, c in entries]}
    report = {'units': [{'name': f'main/{n}', 'functions': [{'name': n, 'size': str(s)}]} for n, _, s, _ in entries]}
    result = bytematch.linked_report(report, manifest, kinds={}, functions=functions)

    assert result['measures']['total_functions'] == result['measures']['matched_functions'] == 3
    assert result['measures']['matched_functions_percent'] == 100.0
    assert result['measures']['total_code'] == str(0x44 + 0x20 + 0x40)
    assert [[fn['name'] for fn in unit['functions']] for unit in result['units']] == [
        ['drawFrame'], ['kept_asm'], ['osSdk']]
    assert all(unit['metadata']['complete'] for unit in result['units'])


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


def test_generate_verified_report_classifies_sdk_rsp_and_data(tmp_path, monkeypatch):
    import hashlib
    import json

    from decompnet.app import bytematch_classification

    image = bytes(range(100))
    (tmp_path / 'rom.z64').write_bytes(image)
    (tmp_path / 'objdiff.json').write_text('{}')
    (tmp_path / 'data.s').write_text(
        'dlabel constants\n'
        '    /* 000020 80000020 20212223 */ .word 0x20212223\n'
        'dlabel next_constant\n'
        '    /* 000024 80000024 24252627 */ .word 0x24252627\n'
    )
    (tmp_path / 'mixed.s').write_text(
        'dlabel mixed\n'
        '    /* 000048 80000048 48494A4B */ .word 0x48494A4B\n'
        '    /* 00004C 8000004C 03E00008 */ jr $ra\n'
    )
    descriptions = [
        ('matched', 0, {'c': 'src/matched.c'}),
        ('sdk', 8, {}),
        ('matched_sdk', 56, {'c': 'src/matched_sdk.c'}),
        ('rsp', 16, {}),
        ('partial_rsp', 28, {}),
        ('constants', 32, {'asm': 'data.s'}),
        ('wrong_digest', 48, {}),
        ('mixed', 72, {'asm': 'mixed.s'}),
    ]
    base = 0x80000000
    manifest = {
        'image': 'rom.z64', 'sha1': hashlib.sha1(image).hexdigest(),
        'functions': [
            {'name': name, 'seg': 'main', 'rom': offset, 'vram': base + offset, **extra}
            for name, offset, extra in descriptions
        ],
    }
    report = {'units': [
        {'name': f'main/{name}', 'functions': [{'name': name, 'size': '8'}]}
        for name, _, _ in descriptions
    ]}
    console = bytematch_classification.consoles.get(None)
    monkeypatch.setattr(type(console), 'progress_image_spans', lambda self, image: {'rsp': [(16, 32)]})
    monkeypatch.setattr(toolchains, 'installed', lambda _: True)
    monkeypatch.setattr(toolchains, 'binary', lambda _: 'objdiff')

    def command(root, argv, log):
        if argv[0] == 'objdiff':
            Path(argv[-1]).write_text(json.dumps(report))
        return 0, ''

    result = bytematch.generate_report(
        tmp_path, command, lambda _: None, verified_manifest=manifest,
        sdk_entries={
            (base + 8, 8, 8): hashlib.sha256(image[8:16]).hexdigest(),
            (base + 48, 48, 8): hashlib.sha256(image[8:16]).hexdigest(),
            (base + 56, 56, 8): hashlib.sha256(image[56:64]).hexdigest(),
        },
    )
    result = json.loads(result)
    by_category = {item['id']: item['measures'] for item in result['categories']}
    assert by_category['sdk']['total_functions'] == 2
    assert by_category['sdk']['matched_functions'] == by_category['rsp']['total_functions'] == 1
    assert by_category['game']['total_functions'] == 4
    assert by_category['game']['matched_functions'] == 1
    assert result['measures']['total_code'] == '56'
    assert 'main/constants' not in {unit['name'] for unit in result['units']}


def test_workflow_keeps_published_report_digest_until_report_changes(tmp_path):
    workflow = tmp_path / bytematch.WORKFLOW_PATH
    assert bytematch.write_workflow(tmp_path, {}, 'demo', report=b'first')
    first = workflow.read_bytes()
    assert not bytematch.write_workflow(tmp_path, {}, 'demo')
    assert not bytematch.write_workflow(tmp_path, {}, 'demo', report=b'first')
    assert bytematch.write_workflow(tmp_path, {}, 'demo', report=b'second')
    assert workflow.read_bytes() != first


def test_report_is_stale_after_polishing_renames(tmp_path: Path):
    """Polishing renamed functions in the build without adding a match; the stored report kept their old names and
    counted them unmatched, so a sync with nothing new must still refresh it."""
    import json
    checkout, _ = _repository_with_remote(tmp_path)
    manifest = {'functions': [{'seg': 'main', 'name': 'drawActor', 'c': 'src/main/drawActor.c'},
                              {'seg': 'main', 'name': 'func_80001000'}]}
    assert not bytematch.stale(checkout, manifest)  # (no report yet: the sync's first-report path makes one)
    old = {'units': [{'name': 'main/func_80000000', 'metadata': {'complete': True}},
                     {'name': 'main/func_80001000', 'metadata': {'complete': False}}]}
    bytematch.store_report_branch(checkout, json.dumps(old).encode(), lambda _: None)
    assert bytematch.stale(checkout, manifest)
    fresh = {'units': [{'name': 'main/drawActor', 'metadata': {'complete': True}},
                       {'name': 'main/func_80001000', 'metadata': {'complete': False}}]}
    bytematch.store_report_branch(checkout, json.dumps(fresh).encode(), lambda _: None)
    assert not bytematch.stale(checkout, manifest)
    manifest['functions'][1]['c'] = 'src/main/func_80001000.c'
    assert bytematch.stale(checkout, manifest)
