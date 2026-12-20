"""A full repository's progress save keeps no copy of a match its build already holds (app/build_copies.py)."""
import json
import shutil

from decompnet.app import build_copies, repository_progress, saves
from decompnet.app.engine import RomNetwork
from decompnet.app.progress import _adopt_build_copies, _read

MATCH = 'void f(void) { return; }\n'


def full_repository(tmp_path):
    net = RomNetwork(tmp_path/'app.db', tmp_path)
    cfg = {'kind': 'rom', 'platform': 'n64', 'rom': {'sha1': 'homemade'}}
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,root,config) VALUES(?,?,?,?)',
                         ('game', 'Homemade game', str(tmp_path/'game'), json.dumps(cfg))).lastrowid
        db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit) "
                   "VALUES(?,1,'typedef int s32;',0,'')", (pid,))
        db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit,best_source,best_score) "
                   "VALUES(?,'f',4096,4,1,'open','','void f(void) {}',10)", (pid,))
        db.execute("INSERT INTO functions(project_id,name,vram,size,n_insns,status,unit,best_source,best_score) "
                   "VALUES(?,'g',4100,4,1,'open','','void g(void) {}',10)", (pid,))
    root = tmp_path/'repo'
    (root/'src'/'main').mkdir(parents=True)
    (root/'build.py').write_text('')
    (root/'build.json').write_text(json.dumps({'functions': [{'name': 'f', 'seg': 'main'},
                                                             {'name': 'g', 'seg': 'main'}]}))
    net.progress.sync('game', force=True)
    shutil.copytree(saves.default_folder(net, 'game'), root/'progress')
    net._update_cfg('game', lambda cfg: cfg.update(progress_folder=str(root/'progress')))
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source=?,best_score=0 WHERE name IN ('f','g')",
                   (MATCH,))
    return net, root


def test_a_match_the_build_holds_has_no_copy_in_progress(tmp_path):
    net, root = full_repository(tmp_path)
    # the sync's own wrapping of the build file is not a difference
    (root/'src/main/f.c').write_text('#include "decompdecomp_sync_0a1b.h"\n#line 1 "func.c"\n' + MATCH)
    net.progress.sync('game', force=True)
    folder = root/'progress'
    manifest = json.loads((folder/saves.MANIFEST).read_text())
    assert manifest['functions']['f']['build'] == 'src/main/f.c'
    assert not (folder/'src'/saves._source_file('f')).exists()
    # g isn't in the build yet: its only copy stays in the save
    assert 'build' not in manifest['functions']['g'] and (folder/'src'/saves._source_file('g')).exists()
    assert 'src/' + saves._source_file('f') not in repository_progress.owned(manifest)
    # restoring reads the match from the build
    text = saves._saved_source(folder, None, 'src/' + saves._source_file('f'), manifest['functions']['f'])
    assert text.strip() == MATCH.strip()


def test_an_edited_build_file_brings_the_copy_back(tmp_path):
    net, root = full_repository(tmp_path)
    (root/'src/main/f.c').write_text(MATCH)
    net.progress.sync('game', force=True)
    (root/'src/main/f.c').write_text('void f(void) { /* someone else */ }\n')
    # (the build is outside the save: its next save, after any change in the project, notices)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET readable=1 WHERE name='f'")
    net.progress.sync('game', force=True)
    manifest = json.loads((root/'progress'/saves.MANIFEST).read_text())
    assert 'build' not in manifest['functions']['f']
    assert (root/'progress/src'/saves._source_file('f')).read_text().strip() == MATCH.strip()


def _copies_from_before_build_copies(net, root, texts):
    """The save as one from before build copies holds it (or a pull or restore brings back): each match's copy."""
    folder = root/'progress'
    manifest = json.loads((folder/saves.MANIFEST).read_text())
    (folder/'src').mkdir(exist_ok=True)
    for name, info in manifest['functions'].items():
        info.pop('build', None)
        (folder/'src'/saves._source_file(name)).write_text(texts[name])
    (folder/saves.MANIFEST).write_text(saves.manifest_text(manifest))
    return folder


def _planned(caplog):
    found = [r.getMessage() for r in caplog.records if 'Saved verification planned' in r.getMessage()]
    caplog.clear()
    return found


def test_copies_the_build_holds_are_dropped_not_rechecked_every_sync(tmp_path, caplog):
    # A save holding a copy of every match the build holds planned each copy for verification on every full check
    # (2,056 functions of one game, under the project lock for over ten minutes per progress commit) and kept them.
    import logging
    caplog.set_level(logging.INFO, logger='decompdecomp')
    net, root = full_repository(tmp_path)
    (root/'src/main/f.c').write_text(MATCH)
    (root/'src/main/g.c').write_text(MATCH)
    net.progress.sync('game', force=True)
    folder = _copies_from_before_build_copies(net, root, {'f': MATCH, 'g': MATCH})
    caplog.clear()
    try:
        net.progress.sync('game', force=True)
    except KeyError:
        pass  # (this homemade game has no compiler to judge with; what was planned is the point)
    assert not any('matched-source' in line for line in _planned(caplog))
    manifest = json.loads((folder/saves.MANIFEST).read_text())
    assert {name: info.get('build') for name, info in manifest['functions'].items()} == {
        'f': 'src/main/f.c', 'g': 'src/main/g.c'}
    assert not list((folder/'src').glob('*.c'))
    (folder/'README.md').write_text('another change to the folder\n')
    net.progress.sync('game', force=True)
    assert not any('matched-source' in line for line in _planned(caplog))


def test_a_copy_that_differs_from_the_build_is_kept(tmp_path):
    net, root = full_repository(tmp_path)
    (root/'src/main/f.c').write_text(MATCH)
    (root/'src/main/g.c').write_text(MATCH)
    net.progress.sync('game', force=True)
    edited = 'void g(void) { /* a contributor */ }\n'
    folder = _copies_from_before_build_copies(net, root, {'f': MATCH, 'g': edited})
    manifest = json.loads((folder/saves.MANIFEST).read_text())
    disk, pending, removed = _read(folder), {}, {}
    local = json.loads(saves.manifest_text({**manifest, 'functions': {
        'f': {**manifest['functions']['f'], 'build': 'src/main/f.c'},
        'g': {**manifest['functions']['g'], 'build': 'src/main/g.c'}}}))
    assert _adopt_build_copies(folder, local, disk, pending, removed) == 1
    assert set(removed) == {'src/' + saves._source_file('f')}
    written = json.loads(pending[saves.MANIFEST])['functions']
    assert written['f']['build'] == 'src/main/f.c' and 'build' not in written['g']


def test_a_save_of_its_own_keeps_every_match(tmp_path):
    assert build_copies.root_of(tmp_path/'save') is None
    assert build_copies.read(tmp_path, '../etc/passwd') is None


def test_a_commit_lists_lost_build_copies_again_instead_of_writing_their_c_back(tmp_path):
    # A save whose manifest had lost its matches' `build` looked like 2,000 missing files to every progress commit: it
    # wrote them all back under the project's lock, and the next save removed them again as build copies.
    net, root = full_repository(tmp_path)
    (root/'src/main/f.c').write_text(MATCH)
    (root/'src/main/g.c').write_text(MATCH)
    net.progress.sync('game', force=True)
    folder = root/'progress'
    manifest = json.loads((folder/saves.MANIFEST).read_text())
    for info in manifest['functions'].values():
        info.pop('build', None)  # (the marks are lost; the build still holds the same C)
    (folder/saves.MANIFEST).write_text(saves.manifest_text(manifest))
    missing = {'src/' + saves._source_file(name) for name in ('f', 'g')}
    assert missing <= repository_progress.owned(manifest)
    lines = []
    assert repository_progress.recover_missing_sources(net, 'game', folder, manifest, missing, lines.append)
    assert not list((folder/'src').glob('*.c'))  # nothing written back
    marked = json.loads((folder/saves.MANIFEST).read_text())
    assert {name: info.get('build') for name, info in marked['functions'].items()} == {
        'f': 'src/main/f.c', 'g': 'src/main/g.c'}
    assert not missing & repository_progress.owned(marked)
    assert any('build copies again' in line for line in lines)
    net.progress.sync('game', force=True)  # the next save keeps them as they are
    assert not list((folder/'src').glob('*.c'))
    assert all('build' in info for info in json.loads((folder/saves.MANIFEST).read_text())['functions'].values())
