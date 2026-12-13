"""A full repository's progress save keeps no copy of a match its build already holds (app/build_copies.py)."""
import json
import shutil

from decompnet.app import build_copies, repository_progress, saves
from decompnet.app.engine import RomNetwork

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


def test_a_save_of_its_own_keeps_every_match(tmp_path):
    assert build_copies.root_of(tmp_path/'save') is None
    assert build_copies.read(tmp_path, '../etc/passwd') is None
