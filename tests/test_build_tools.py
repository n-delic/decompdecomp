"""Existing rebuildable repositories are updated to the current standalone build, when that is safe."""
import json
import shutil

import pytest

from decompnet.app import build_tools, rebuildable_repository, save_readme
from decompnet.app import repository_sync as sync
from decompnet.rom import export

from .test_repository_sync import automatic, commit, text
from .test_repository_sync import project as _project

project = _project

OLD = '# an older export\ndef build_objects(todo): pass\n'


def older(root):
    """Make `root` an N64 repository whose build files are as an older decompdecomp exported them."""
    script = (root/'build.py').read_text()
    (root/'build.py').write_text(OLD + script)
    (root/'export_entry.py').write_text('# older\n')
    manifest = json.loads((root/'build.json').read_text())
    manifest.update(platform='n64', compiler={'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']})
    (root/'build.json').write_text(json.dumps(manifest))
    (root/rebuildable_repository.MARKER).write_text(json.dumps(
        {'format': 1, 'files': [], 'hashes': {name: sync.digest(root/name) for name in build_tools.TEMPLATES}}))
    commit(root)
    return script


@pytest.fixture
def repository(project, tmp_path, monkeypatch):
    """The homemade repository, older, and templates that are the homemade build with a new first line."""
    root = project[0]
    script = older(root)
    folder = tmp_path/'templates'
    folder.mkdir()
    (folder/'export_build.py').write_text('HAVE_DECOMPNET = True\ndef build_objects(todo): pass\n' + script)
    (folder/'export_entry.py').write_text('# current\n')
    monkeypatch.setattr(build_tools, '_template', lambda name: folder/build_tools.TEMPLATES[name])
    return project, folder


def test_sync_updates_an_untouched_build_with_its_pinned_tools(repository, monkeypatch):
    project, folder = repository
    root = project[0]
    assert build_tools.outdated(root)
    assert automatic(project, monkeypatch)['accepted'] == ['f']
    assert (root/'build.py').read_bytes() == (folder/'export_build.py').read_bytes()
    assert (root/'export_entry.py').read_text() == '# current\n'
    assert (root/'requirements.txt').read_text() == export.standalone_requirements()
    assert set(json.loads((root/'build.json').read_text())['tools']) == {
        'binutils-mips', 'gcc-2.7.2-kmc', 'recipes'}
    assert not build_tools.outdated(root) and text(root, 'status', '--porcelain') == ''
    # The sync recorded what it wrote, so the next version can replace that too.
    (folder/'export_entry.py').write_text('# newer\n')
    assert build_tools.outdated(root)
    (root/'export_entry.py').write_text('# mine\n')
    assert not build_tools.outdated(root)


def test_updates_without_any_new_match(repository, monkeypatch):
    project, _ = repository
    root, _, rows = project
    rows[0]['matched_source'] = 'void f(void) { reject_me(); }'
    before = json.loads((root/'build.json').read_text())
    result = automatic(project, monkeypatch)
    assert result['accepted'] == [] and build_tools.standalone(root)
    assert text(root, 'log', '-1', '--format=%s') == 'Update to the standalone build'
    after = json.loads((root/'build.json').read_text())
    assert after.pop('tools') and after == before


def test_an_update_that_does_not_rebuild_the_game_is_left_out(repository, monkeypatch):
    project, folder = repository
    root = project[0]
    (folder/'export_build.py').write_text('raise SystemExit("differs")\n')
    before = (root/'build.py').read_bytes()
    assert automatic(project, monkeypatch)['accepted'] == ['f']
    assert (root/'build.py').read_bytes() == before and not (root/'requirements.txt').exists()
    assert 'tools' not in json.loads((root/'build.json').read_text())


@pytest.mark.parametrize('change', ['edited', 'no marker', 'other console', 'variants', 'first checkpoint'])
def test_other_builds_are_left_alone(repository, change):
    root = repository[0][0]
    marker = root/rebuildable_repository.MARKER
    if change == 'edited':
        (root/'build.py').write_text((root/'build.py').read_text() + '# mine\n')
    elif change == 'no marker':
        marker.unlink()
    elif change == 'other console':
        manifest = json.loads((root/'build.json').read_text())
        (root/'build.json').write_text(json.dumps({**manifest, 'platform': 'ps1'}))
    elif change == 'variants':
        (root/'build.py').write_text('# starts each variant\n')
        marker.write_text(json.dumps({'hashes': {name: sync.digest(root/name) for name in build_tools.TEMPLATES}}))
    else:
        sync.git(root, 'rm', '-q', '--cached', marker.name)
        sync.git(root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'no marker yet')
    assert not build_tools.outdated(root)


def test_tools_follow_the_compilers_and_name_those_that_cannot_be_downloaded(tmp_path):
    (tmp_path/'build.py').write_text('HAVE_DECOMPNET = False\n')
    manifest = {'platform': 'n64', 'compiler': {'toolchain': 'gcc-2.7.2-kmc'}, 'tools': {},
                'function_compilers': {'0:1': {'toolchain': 'gcc-4.4.0-n64'}}}
    (tmp_path/'build.json').write_text(json.dumps(manifest))
    lines = []
    assert build_tools.refresh(tmp_path, lines.append)
    assert set(json.loads((tmp_path/'build.json').read_text())['tools']) == {
        'binutils-mips', 'gcc-2.7.2-kmc', 'recipes'}
    assert len(lines) == 1 and lines[0].endswith('need decompdecomp: gcc-4.4.0-n64')
    assert not build_tools.refresh(tmp_path)


def test_automatic_sync_allows_saved_files_the_app_moved(project, monkeypatch):
    root = project[0]
    (root/'progress/best').mkdir(parents=True)
    (root/'progress/best/f.c').write_text('draft')
    commit(root)
    shutil.rmtree(root/'progress/best')
    assert automatic(project, monkeypatch)['accepted'] == ['f']
    assert text(root, 'status', '--porcelain') == 'D progress/best/f.c'


@pytest.mark.parametrize('newline', ['\n', '\r\n'])
def test_the_readme_gets_the_standalone_steps_once_the_build_is(tmp_path, newline):
    folder = tmp_path/'progress'
    folder.mkdir()
    (tmp_path/'build.json').write_text('{}')
    readme = tmp_path/'README.md'
    readme.write_bytes(newline.join(['# Game', '', export.OLD_BUILD_STEP, '']).encode())
    save_readme._update_root(folder, 'details', 'progress')
    assert export.OLD_BUILD_STEP in readme.read_bytes().decode()
    (tmp_path/'requirements.txt').write_text('')
    save_readme._update_root(folder, 'details', 'progress')
    result = readme.read_bytes().decode()
    assert export.OLD_BUILD_STEP not in result and export.BUILD_STEPS.replace('\n', newline) in result


def test_a_build_an_unrecorded_sync_upgraded_is_still_upgraded(repository):
    """Syncs from before the state file recorded hashes wrote build.py and said so only in their commit."""
    root = repository[0][0]
    (root/'build.py').write_text((root/'build.py').read_text() + '# an earlier sync wrote this\n')
    sync.git(root, 'add', 'build.py')
    sync.git(root, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm',
             'Add 1 verified match to the build\n\n' + build_tools.UPGRADED)
    assert build_tools.outdated(root)
    (root/'build.py').write_text((root/'build.py').read_text() + '# mine\n')
    assert not build_tools.outdated(root)
