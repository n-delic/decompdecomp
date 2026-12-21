"""Git publication and failed builds, with a tiny homemade export and no game assets."""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from decompnet.app import repository_sync as sync
from decompnet.network import NetworkError


@pytest.fixture(autouse=True)
def _no_builtin_sdk_tables(monkeypatch):
    """The fake store can't classify SDK code (no settings, sdk_signatures or read_version)."""
    from decompnet.app import bytematch
    monkeypatch.setattr(bytematch, 'verified_sdk_entries', lambda *args, **kwargs: [])


def commit(root):
    sync.git(root,'add','.')
    sync.git(root,'-c','user.name=Test','-c','user.email=test@example.invalid','commit','-qm','checkpoint')


@pytest.fixture
def project(tmp_path,monkeypatch):
    if not shutil.which('git'):pytest.skip('needs git')
    root=tmp_path/'repo';root.mkdir()
    subprocess.run(['git','init','-q',str(root)],check=True)
    image=b'private homemade image'
    (root/'baserom.z64').write_bytes(image)
    (root/'.gitignore').write_text('*.z64\nbuild/\n')
    (root/'README.md').write_text('Keep this guide.\n')
    (root/'src/game').mkdir(parents=True)
    (root/'src/game/curated.c').write_text('void curated(void) {}\n')
    manifest={'sha1':hashlib.sha1(image).hexdigest(),'image':'baserom.z64','output':'build/game.z64',
              'functions':[{'name':'f','seg':'game','vram':4096}, {'name':'curated','seg':'game','vram':8192}],
              'symbols':{},'compiler_ranges':[]}
    (root/'build.json').write_text(json.dumps(manifest))
    (root/'objdiff.json').write_text(json.dumps({'units':[{'name':'game/f','target_path':'orig/f.o','base_path':'empty.o','metadata':{'complete':False}}]}))
    (root/'build.py').write_text('''import sys,json,pathlib,shutil
r=pathlib.Path('.');b=json.loads((r/'build.json').read_text())
if len(sys.argv)>1:
 f=next(f for f in b['functions']if f['name']==sys.argv[2]);p='src/'+f['seg']+'/'+f['name']+'.c'
 if 'reject_me' in (r/p).read_text():sys.exit(1)
 f['c']=p;(r/'build.json').write_text(json.dumps(b));sys.exit(0)
if (r/'fail-full').exists():sys.exit(1)
(r/'build').mkdir(exist_ok=True);shutil.copyfile(b['image'],b['output'])
''')
    commit(root)
    monkeypatch.setattr('decompnet.rom.export._single_definition',lambda *args:True)
    cfg={'rom':{'sha1':manifest['sha1']},'compiler':{'toolchain':'gcc-2.7.2-kmc','flags':['-O2']}}
    rows=[{'id':1,'name':'f','vram':4096,'matched_source':'void f(void) {}','unit':''},
          {'id':2,'name':'curated','vram':8192,'matched_source':'void curated(void) { changed(); }','unit':''}]
    class Store:
        def all(self,query,*args):
            if "status='matched'" in query:return rows
            if 'FROM symbols' in query or "status='asm'" in query or 'rom_offset' in query:return []
            return [{'name':x['name'],'vram':x['vram']}for x in rows]
        def one(self,query,*args):return None if 'FROM attempts' in query else {'n':len(rows)}
    net=SimpleNamespace(project_row=lambda slug, **_:{'id':1,'config':json.dumps(cfg)},cfg=lambda proj:cfg,
                        is_rom=lambda proj:True,store=Store(),_context=lambda *args:{'header':'typedef int s32;\n'},
                        _update_cfg=lambda slug,fn:fn(cfg),_compile=lambda *args:SimpleNamespace(ok=True,obj=b'fake object'),
                        _evaluate=lambda *args:(object(),True,[]),
                        _candidate_checks=lambda *args:{'export':{'ready':True}})
    net.project_store = lambda _: net.store
    return root,net,rows


def run(project):
    root,net,_=project
    return sync.run(net,'game',str(root))


def test_only_verified_managed_files_are_published(project,monkeypatch):
    root,net,_=project
    result=run(project)
    assert result['accepted']==['f'] and result['verified_build']
    assert (root/'src/game/curated.c').read_text()=='void curated(void) {}\n'
    assert (root/'README.md').read_text()=='Keep this guide.\n'
    assert not (root/'build').exists()
    assert net.cfg(None)['repository_sync_folder']==str(root)
    assert (root/'src/game/f.c').read_text().endswith('void f(void) {}\n')
    unit=json.loads((root/'objdiff.json').read_text())['units'][0]
    assert unit['metadata']=={'complete':True,'source_path':'src/game/f.c'}
    assert unit['target_path']=='orig/f.o'
    assert 'baserom' not in result['changes']
    commit(root)
    def unexpected_compile(*args):raise AssertionError('Unchanged synced C must not be compiled again.')
    monkeypatch.setattr(net,'_compile',unexpected_compile)
    second=run(project)
    assert second['accepted']==[] and second['changes']==''


def test_later_sync_updates_its_sources_and_profile(project):
    root,net,rows=project;run(project);commit(root)
    rows[0]['matched_source']='void f(void) { next(); }'
    result=run(project)
    assert result['accepted']==['f'] and 'next();' in (root/'src/game/f.c').read_text()
    assert json.loads((root/'build.json').read_text())['compiler_ranges'][0]['flags']==['-O2']


def test_committed_manual_edits_stop_source_ownership(project):
    root,net,rows=project;run(project);commit(root)
    path=root/'src/game/f.c';path.write_text('void f(void) { manual(); }');commit(root)
    rows[0]['matched_source']='void f(void) { new_app_match(); }'
    result=run(project)
    assert result['accepted']==[] and 'manual' in path.read_text()
    assert 'src/game/f.c' not in json.loads((root/sync.STATE).read_text())['owned']


def test_individual_failure_is_reported_without_changing_existing_c(project):
    root,net,rows=project;rows[0]['matched_source']='void f(void) { reject_me(); }'
    result=run(project)
    assert result['accepted']==[] and result['skipped'][0]['function']=='f'
    assert not (root/'src/game/f.c').exists()


def test_full_build_failure_publishes_nothing(project):
    root,net,_=project;(root/'fail-full').write_text('fail');commit(root)
    before=(root/'build.json').read_bytes()
    with pytest.raises(NetworkError,match='Full repository build failed'):run(project)
    assert (root/'build.json').read_bytes()==before and not (root/'src/game/f.c').exists()
    assert sync.git(root,'status','--porcelain')==b''


def test_wrong_image_is_rejected(project):
    root,net,_=project;(root/'baserom.z64').write_bytes(b'wrong')
    with pytest.raises(NetworkError,match='verified game file'):run(project)
    assert not (root/sync.STATE).exists()


def test_dirty_checkout_is_committed_not_overwritten(project):
    """A leftover build edit is kept in its own commit instead of stopping every sync."""
    root,net,_=project;(root/'src/game/curated.c').write_text('my edit')
    run(project)
    assert (root/'src/game/curated.c').read_text()=='my edit'
    assert text(root,'show','HEAD:src/game/curated.c')=='my edit'
    assert text(root,'log','--format=%s').count('Keep existing checkout changes')==1


def test_staged_index_still_stops_the_sync(project):
    root,net,_=project;(root/'src/game/curated.c').write_text('my edit');text(root,'add','src/game/curated.c')
    with pytest.raises(NetworkError,match='existing changes') as error:run(project)
    assert str(root) in str(error.value)
    assert (root/'src/game/curated.c').read_text()=='my edit'


def test_app_progress_save_does_not_block_a_sync_by_hand(project):
    """The app keeps writing progress/ and the root README's summary; "Update build files" failed on every click."""
    root,net,_=project
    (root/'README.md').write_text('summary the save rewrote')
    (root/'progress/best').mkdir(parents=True);(root/'progress/best/f.c').write_text('saved draft')
    run(project)
    assert (root/'src/game/f.c').exists()
    assert (root/'progress/best/f.c').read_text()=='saved draft'
    assert (root/'README.md').read_text()=='summary the save rewrote'


def test_edit_during_build_preserves_both_checkpoints(project,monkeypatch):
    root,net,_=project;original=sync.command
    def command(stage,argv,log,**kwargs):
        result=original(stage,argv,log,**kwargs)
        if len(argv)==2:(root/'notes.txt').write_text('concurrent edit')
        return result
    monkeypatch.setattr(sync,'command',command)
    with pytest.raises(NetworkError,match='existing changes'):run(project)
    assert (root/'notes.txt').read_text()=='concurrent edit'
    assert not (root/'src/game/f.c').exists()


def test_no_following_repository_links(project,tmp_path):
    root,net,_=project;outside=tmp_path/'outside';outside.write_text('do not touch')
    try:(root/'src/game/link.c').symlink_to(outside)
    except OSError:pytest.skip('symbolic links unavailable on this host')
    commit(root)
    with pytest.raises(NetworkError,match='symbolic links'):run(project)
    assert outside.read_text()=='do not touch'


def test_cancelled_build_leaves_checkout_unchanged(project):
    root,net,_=project
    class Log:
        def __call__(self,text):pass
        def progress(self,state):pass
        def check_cancel(self):raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError,match='cancelled'):sync.run(net,'game',str(root),Log())
    assert sync.git(root,'status','--porcelain')==b''


def test_imported_projects_keep_their_existing_checkout(project):
    root,net,_=project;net.is_rom=lambda proj:False
    assert not sync.status(net,'game')['supported']
    with pytest.raises(NetworkError,match='already works'):run(project)


def test_path_escape_is_rejected(tmp_path):
    with pytest.raises(NetworkError,match='inside'):sync.inside(tmp_path,'../escape')


def test_build_cancellation_terminates_process(tmp_path):
    class Log:
        def check_cancel(self):raise RuntimeError('stop')
    with pytest.raises(RuntimeError,match='stop'):
        sync.command(tmp_path,[sys.executable,'-c','import time;time.sleep(30)'],Log())


def test_gui_sync_progress_stop_and_errors():
    node=shutil.which('node')
    if not node:pytest.skip('needs node')
    subprocess.run([node,str(Path(__file__).with_name('gui_repository_sync.js'))],check=True,
                   capture_output=True,text=True,timeout=30)


def test_publish_rolls_back_earlier_files_on_conflict(tmp_path):
    root=tmp_path/'root';stage=tmp_path/'stage';root.mkdir();stage.mkdir()
    for name in ['a','b']:(root/name).write_text('old');(stage/name).write_text('new')
    baseline={name:sync.digest(root/name)for name in ['a','b']}
    (root/'b').write_text('concurrent')
    with pytest.raises(NetworkError,match='destination changed'):
        sync.publish(root,stage,{'a','b'},baseline,print)
    assert (root/'a').read_text()=='old' and (root/'b').read_text()=='concurrent'


def test_success_exit_cannot_bypass_original_image_verification(project):
    root,net,_=project
    script=root/'build.py'
    script.write_text(script.read_text()+"\n(r/b['image']).write_bytes(b'changed original'); (r/b['output']).write_bytes(b'changed original')\n")
    commit(root)
    with pytest.raises(NetworkError,match='differs from the original'):run(project)
    assert not (root/'src/game/f.c').exists() and not (root/sync.STATE).exists()


def test_extra_out_of_line_bodies_remain_out_of_the_build(project,monkeypatch):
    root,net,_=project
    monkeypatch.setattr('decompnet.rom.export._single_definition',lambda *args:False)
    monkeypatch.setattr('decompnet.app.repository_candidates.single_source',lambda *args:None)
    result=run(project)
    assert result['accepted']==[] and 'Extra function bodies' in result['skipped'][0]['reason']
    assert not (root/'src/game/f.c').exists()


def test_manual_sync_header_edits_are_not_overwritten(project):
    root,net,rows=project;run(project);commit(root)
    header=next((root/'include').glob('decompdecomp_sync_*.h'))
    header.write_text('/* manual header */');commit(root)
    rows[0]['matched_source']='void f(void) { updated(); }'
    result=run(project)
    assert not result['accepted'] and 'manual edits to a sync header' in result['skipped'][0]['reason']
    assert header.read_text()=='/* manual header */'
    assert 'updated' not in (root/'src/game/f.c').read_text()


def test_identified_full_image_failure_keeps_other_verified_additions(project):
    root,net,rows=project
    manifest=json.loads((root/'build.json').read_text())
    manifest['functions'].append({'name':'g','seg':'game','vram':12288})
    (root/'build.json').write_text(json.dumps(manifest))
    rows.append({'name':'g','vram':12288,'matched_source':'void g(void) {}','unit':''})
    script=root/'build.py';text=script.read_text()
    text=text.replace("if (r/'fail-full').exists():sys.exit(1)","if (r/'src/game/f.c').exists():print('differs: first difference at offset 0x10 (in or after f); sizes 10 vs 10');sys.exit(1)")
    script.write_text(text);commit(root)
    result=run(project)
    assert result['accepted']==['g'] and result['verified_build']
    assert not (root/'src/game/f.c').exists() and (root/'src/game/g.c').is_file()
    assert 'full rebuilt image differed' in result['skipped'][0]['reason']
    assert (root/'src/game/curated.c').read_text()=='void curated(void) {}\n'


def two_matches(project):
    root,_,rows=project
    manifest=json.loads((root/'build.json').read_text())
    manifest['functions'].append({'name':'g','seg':'game','vram':12288})
    (root/'build.json').write_text(json.dumps(manifest))
    rows.append({'id':3,'name':'g','vram':12288,'matched_source':'void g(void) {}','unit':''})
    return root


def test_a_match_that_does_not_compile_in_the_full_build_is_left_out(project):
    root=two_matches(project)
    script=root/'build.py'
    script.write_text(script.read_text().replace("if (r/'fail-full').exists():sys.exit(1)",
        "if (r/'src/game/f.c').exists():sys.exit('error: compiling src/game/f.c failed:\\nredefinition of `u16')"))
    commit(root)
    result=run(project)
    assert result['accepted']==['g'] and result['verified_build']
    assert not (root/'src/game/f.c').exists() and (root/'src/game/g.c').is_file()
    assert 'did not compile in the full build' in result['skipped'][0]['reason']


def test_another_files_compile_error_still_publishes_nothing(project):
    root,_,_=project
    script=root/'build.py'
    script.write_text(script.read_text().replace("if (r/'fail-full').exists():sys.exit(1)",
        "sys.exit('error: compiling src/game/curated.c failed:\\nsyntax error')"))
    commit(root)
    with pytest.raises(NetworkError,match='curated.c failed'):run(project)
    assert not (root/'src/game/f.c').exists()


def test_a_match_that_only_compiles_as_cpp_is_saved_as_cpp(project):
    root,net,rows=project
    script=root/'build.py'
    # As the real `check` does, use the file build.json names, else the .c one.
    script.write_text(script.read_text().replace("p='src/'+f['seg']+'/'+f['name']+'.c'","p=f.get('c') or 'src/'+f['seg']+'/'+f['name']+'.c'"))
    commit(root)
    net._compile=lambda *args:SimpleNamespace(ok=True,obj=b'fake object',language='c++')
    assert run(project)['accepted']==['f']
    assert (root/'src/game/f.cpp').is_file() and not (root/'src/game/f.c').exists()
    functions=json.loads((root/'build.json').read_text())['functions']
    assert [f.get('c') for f in functions]==['src/game/f.cpp',None]
    assert json.loads((root/'objdiff.json').read_text())['units'][0]['metadata']['source_path']=='src/game/f.cpp'
    assert 'src/game/f.cpp' in json.loads((root/sync.STATE).read_text())['owned']
    commit(root)
    assert run(project)['accepted']==[]  # (unchanged)
    rows[0]['matched_source']='void f(void) { next(); }'
    assert run(project)['accepted']==['f'] and 'next();' in (root/'src/game/f.cpp').read_text()


def compressed(project):
    root, net, _ = project
    original = b'homemade compressed cartridge'
    (root/'original.z64').write_bytes(original)
    manifest = json.loads((root/'build.json').read_text())
    manifest['cartridge'] = {'image':'original.z64', 'sha1':hashlib.sha1(original).hexdigest(), 'blocks':[]}
    net.cfg(None)['rom']['sha1'] = manifest['cartridge']['sha1']
    (root/'build.json').write_text(json.dumps(manifest))
    build = root/'build.py'
    build.write_text(build.read_text().replace("shutil.copyfile(b['image'],b['output'])",
                                             "shutil.copyfile(b.get('cartridge',{}).get('image',b['image']),b['output'])"))
    commit(root)


def test_compressed_export_uses_original_identity_and_verifies_both_images(project):
    compressed(project)
    assert run(project)['accepted'] == ['f']


@pytest.mark.parametrize('image', ['original.z64', 'baserom.z64'])
def test_compressed_sync_rejects_tampering_with_either_input(project, image):
    compressed(project)
    root, _, _ = project
    (root/image).write_bytes(b'corrupt input')
    with pytest.raises(NetworkError, match='checksum|verified game file'):
        run(project)
    assert not (root/'src/game/f.c').exists()


def test_noncontiguous_pool_is_reported_before_a_full_build(project, monkeypatch):
    _, net, _ = project
    net._candidate_checks = lambda *args: {'export': {'ready':False, 'message':'non-contiguous constant pools'}}
    monkeypatch.setattr(sync, 'command', lambda *args: pytest.fail('layout blocker reached a build'))
    result = run(project)
    assert not result['accepted']
    assert 'non-contiguous' in result['skipped'][0]['reason']


def test_a_curated_builder_can_verify_its_own_prefix_normalization(project):
    _, net, _ = project
    net._candidate_checks = lambda *args:{'export':{'state':'requires_normalization','ready':None}}
    assert run(project)['accepted'] == ['f']


def test_export_renames_callback_forward_declaration_in_private_header(project,monkeypatch):
    root,net,rows=project
    rows[0]['name']='old_entry'
    rows[0]['matched_source']='void caller(void){ callback=old_entry; }\nvoid old_entry(void){}'
    net._context=lambda *args:{'header':'void old_entry(void); /* old_entry stays in comments */\n'}
    result=run(project)
    assert result['accepted']==['old_entry']
    header=next((root/'include').glob('decompdecomp_sync_*.h')).read_text()
    assert 'void f(void);' in header and '/* old_entry stays in comments */' in header
    assert 'callback=f;' in (root/'src/game/f.c').read_text()
def test_commit_push_saves_all_progress_and_removes_old_owned_drafts(project, monkeypatch):
    from decompnet.app import repository_git, saves
    root, net, _ = project
    (root/'progress/best').mkdir(parents=True)
    (root/'progress/best/old.c').write_text('old draft')
    commit(root)
    snapshot = {'decompdecomp.json':'{"notes":["all notes"],"compiler_ranges":[]}',
                'best/new.c':'newer draft', 'include/common.h':'typedef int s32;'}
    monkeypatch.setattr(saves, '_render', lambda *args, **kwargs:(snapshot, {}))
    monkeypatch.setattr(saves, '_read_owned', lambda folder:{'best/old.c':'old draft'})
    monkeypatch.setattr(repository_git, 'prepare', lambda *args:('origin', 'refs/heads/main'))
    captured = {}
    def finish(root, files, upstream, log):
        captured['files'] = files
        assert (root/'progress/best/new.c').read_text() == 'newer draft'
        assert not (root/'progress/best/old.c').exists()
        return {'commit':'abc', 'pushed':True}
    monkeypatch.setattr(repository_git, 'finish', finish)
    result = sync.run(net, 'game', str(root), commit_push=True)
    assert result['pushed']
    assert {'progress/'+name for name in snapshot} <= captured['files']
    assert 'progress/best/old.c' in captured['files']


def test_commit_push_commits_the_progress_cards_and_root_readme_it_saved(project, monkeypatch):
    """The save rewrites the cards and the root README's summary; leaving them out of the commit left them
    uncommitted after every Commit and push."""
    from decompnet.app import repository_git, save_readme, saves
    root, net, _ = project
    (root/'progress').mkdir()
    for card in save_readme.CARDS:
        (root/'progress'/card).write_text('<svg>old</svg>')
    commit(root)
    def render(net, slug, folder, **kwargs):
        for card in save_readme.CARDS:
            (folder/card).write_text('<svg>new</svg>')
        (folder.parent/'README.md').write_text('Keep this guide.\n87 set aside\n')
        return {'decompdecomp.json': '{}'}, {}
    monkeypatch.setattr(saves, '_render', render)
    monkeypatch.setattr(saves, '_read_owned', lambda folder: {})
    monkeypatch.setattr(repository_git, 'prepare', lambda *args: ('origin', 'refs/heads/main'))
    captured = {}
    def finish(root, files, upstream, log):
        captured['files'] = files
        return {'commit': 'abc', 'pushed': True}
    monkeypatch.setattr(repository_git, 'finish', finish)
    sync.run(net, 'game', str(root), commit_push=True)
    assert {'README.md', *('progress/'+card for card in save_readme.CARDS)} <= captured['files']
    assert (root/'README.md').read_text().endswith('87 set aside\n')
    assert (root/'progress'/save_readme.CARD).read_text() == '<svg>new</svg>'


def test_snapshot_failure_does_not_publish_verified_sources(project, monkeypatch):
    from decompnet.app import repository_git, saves
    root, net, _ = project
    monkeypatch.setattr(repository_git, 'prepare', lambda *args:('origin', 'refs/heads/main'))
    def fail(*args, **kwargs):raise NetworkError('snapshot failed')
    monkeypatch.setattr(saves, '_render', fail)
    with pytest.raises(NetworkError, match='snapshot failed'):
        sync.run(net, 'game', str(root), commit_push=True)
    assert not sync.git(root, 'status', '--porcelain').strip()


def test_status_recovers_imported_progress_checkout_without_requiring_clean_git(tmp_path):
    root = tmp_path / 'checkout'
    progress = root / 'progress'
    progress.mkdir(parents=True)
    (root / '.git').mkdir()
    (progress / 'decompdecomp.json').write_text('{}')
    (root / 'local-edit.c').write_text('uncommitted work')
    cfg = {'progress_folder': str(progress), 'repo_url': 'https://example.test/project'}
    net = SimpleNamespace(project_row=lambda slug, **_: {'root': str(tmp_path / 'game')},
                          cfg=lambda proj: cfg, is_rom=lambda proj: True)
    answer = sync.status(net, 'game')
    assert answer['folder'] == str(root)
    assert 'saved progress automatically' in answer['message']
    assert (root / 'local-edit.c').read_text() == 'uncommitted work'
    cfg['repository_sync_folder'] = str(tmp_path / 'chosen-export')
    assert sync.status(net, 'game')['folder'] == cfg['repository_sync_folder']
    assert sync.status(net, 'game')['message'] == ''


def test_status_recovers_worktree_checkout_and_does_not_guess_from_repository_url(tmp_path):
    root = tmp_path / 'worktree'
    root.mkdir()
    (root / '.git').write_text('gitdir: /not-read-by-status')
    cfg = {}
    net = SimpleNamespace(project_row=lambda slug, **_: {'root': str(root)}, cfg=lambda proj: cfg,
                          is_rom=lambda proj: False)
    assert sync.status(net, 'game')['folder'] == str(root)
    assert not sync.status(net, 'game')['supported']
    (root / '.git').unlink()
    cfg['repo_url'] = 'https://example.test/project'
    assert sync.status(net, 'game')['folder'] == ''


def test_checkout_error_lists_staged_renames_deletions_and_untracked_files(project):
    root, _, _ = project
    sync.git(root, 'mv', 'README.md', 'guide with spaces.md')
    (root / 'objdiff.json').unlink()
    (root / 'new draft.c').write_text('draft')
    before = sync.git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    with pytest.raises(NetworkError) as error:
        sync.checkout(root)
    message = str(error.value)
    assert 'renamed (staged): "README.md" -> "guide with spaces.md"' in message
    assert 'deleted (unstaged): "objdiff.json"' in message
    assert 'untracked: "new draft.c"' in message
    assert before == sync.git(root, 'status', '--porcelain=v1', '-z', '--untracked-files=all')
    assert (root / 'new draft.c').read_text() == 'draft'


def test_checkout_change_names_cannot_inject_status_lines():
    raw = b'UU conflict.c\0MM both.c\0?? new\nfile.c\0R  destination.c\0old\nname.c\0'
    assert sync.checkout_changes(raw) == [
        '  conflicted: "conflict.c"',
        '  modified (staged); modified (unstaged): "both.c"',
        '  untracked: "new\\nfile.c"',
        '  renamed (staged): "old\\nname.c" -> "destination.c"',
    ]


def test_large_checkout_error_counts_changes_and_limits_the_preview(project):
    root, _, _ = project
    count = sync.MAX_CHECKOUT_CHANGES + 5
    for index in range(count):
        (root / f'draft-{index:03}.c').write_text('draft')
    with pytest.raises(NetworkError) as error:
        sync.checkout(root)
    message = str(error.value)
    assert f'({count} paths)' in message and 'and 5 more' in message
    assert message.count('untracked:') == sync.MAX_CHECKOUT_CHANGES
    assert 'draft-000.c' in message
    assert f'draft-{count-1:03}.c' not in message


def test_sync_exports_only_referenced_fixed_intrinsics(project):
    root, net, rows = project
    rows[0]['matched_source'] = 'void f(void) { __builtin_mips_debug_break(); }'
    result = sync.run(net, 'game', str(root))
    assert result['accepted'] == ['f']
    source = (root/'src/game/f.c').read_text()
    assert '__builtin_mips_debug_break();' in source
    header = next((root/'include').glob('decompdecomp_sync_*.h')).read_text()
    assert '#define __builtin_mips_debug_break()' in header and 'break 9' in header
    commit(root)
    assert not sync.run(net, 'game', str(root))['accepted']


def test_blocking_path_preview_filters_generated_changes_and_keeps_rename_sources():
    raw = b' M README.md\0R  new name.c\0old name.c\0?? private.rom\0'
    assert sync.checkout_changes(raw, only={'private.rom'}) == ['  untracked: "private.rom"']
    assert sync.checkout_changes(raw, only={'old name.c'}) == ['  renamed (staged): "old name.c" -> "new name.c"']


def test_metadata_checkout_does_not_scan_worktree(tmp_path,monkeypatch):
    calls=[]
    def metadata(root,*args):
        calls.append(args)
        assert args==('rev-parse','--show-toplevel'), 'Metadata lookup scanned worktree changes'
        return str(tmp_path).encode()
    monkeypatch.setattr(sync,'git',metadata)
    assert sync.checkout(tmp_path,clean=False)==tmp_path.resolve()
    assert calls==[('rev-parse','--show-toplevel')]


def text(root, *args):
    return sync.git(root, *args).decode().strip()


def automatic(project, monkeypatch):
    """The automatic build sync: never prepares or pushes to a remote."""
    from decompnet.app import repository_git
    root, net, _ = project
    for name in ('config user.name Test', 'config user.email test@example.invalid'):
        sync.git(root, *name.split(' ', 2))
    def no_network(*args, **kwargs):raise AssertionError('The automatic build sync must not contact the remote.')
    from decompnet.app import bytematch
    if not getattr(bytematch.generate_report, 'stubbed', False):  # (no objdiff download in tests)
        monkeypatch.setattr(bytematch, 'generate_report', lambda *args, **kwargs: None)
    monkeypatch.setattr(repository_git, 'prepare', no_network)
    monkeypatch.setattr(repository_git, 'push', no_network)
    return sync.run(net, 'game', str(root), commit_push=True, automatic=True)


def test_automatic_sync_commits_verified_build_files_beside_live_progress(project, monkeypatch):
    root, net, _ = project
    (root/'progress/src').mkdir(parents=True)
    (root/'progress/decompdecomp.json').write_text('{"functions": {}}')
    commit(root)
    head = text(root, 'rev-parse', 'HEAD')
    # The app keeps writing its save while the sync runs: neither blocks it nor joins its commit.
    (root/'progress/decompdecomp.json').write_text('{"functions": {"f": {}}}')
    (root/'progress/src/f.c').write_text('autosaved')
    result = automatic(project, monkeypatch)
    assert result['accepted'] == ['f'] and result['committed'] != head
    assert text(root, 'rev-parse', 'HEAD~1') == head
    committed = set(text(root, 'show', '--name-only', '--format=', 'HEAD').split())
    assert 'src/game/f.c' in committed and 'build.json' in committed
    assert not any(name.startswith('progress/') for name in committed)
    assert text(root, 'log', '-1', '--format=%s') == 'Add 1 verified match to the build'
    status = text(root, 'status', '--porcelain', '--untracked-files=all')
    assert 'progress/decompdecomp.json' in status and 'progress/src/f.c' in status
    assert all(line.split(maxsplit=1)[1].startswith('progress/') for line in status.splitlines())


def test_automatic_sync_without_new_matches_commits_nothing(project, monkeypatch):
    root, net, rows = project
    automatic(project, monkeypatch)
    head = text(root, 'rev-parse', 'HEAD')
    result = automatic(project, monkeypatch)
    assert result['accepted'] == [] and result['committed'] is None
    assert text(root, 'rev-parse', 'HEAD') == head
    assert text(root, 'status', '--porcelain') == ''


def test_automatic_sync_commits_edits_outside_progress_first(project, monkeypatch):
    root, net, _ = project
    source = root/'src/game/curated.c'
    source.write_text('my edit')
    automatic(project, monkeypatch)
    assert source.read_text() == 'my edit'
    assert text(root, 'show', 'HEAD~1:src/game/curated.c') == 'my edit'


def test_automatic_sync_ignores_the_live_readme_summary(project, monkeypatch):
    # Every save updates the root README's counts: before the sync, and again while its checks run.
    root, net, _ = project
    readme, command = root/'README.md', sync.command
    readme.write_text('1 matching function')
    def saving(*args, **kwargs):
        readme.write_text('2 matching functions')
        return command(*args, **kwargs)
    monkeypatch.setattr(sync, 'command', saving)
    result = automatic(project, monkeypatch)
    assert result['accepted'] == ['f'] and readme.read_text() == '2 matching functions'
    assert 'README.md' not in text(root, 'show', '--name-only', '--format=', 'HEAD').split()
    assert text(root, 'status', '--porcelain').split() == ['M', 'README.md']


def test_automatic_sync_keeps_the_bytematch_report_for_the_next_push(project, monkeypatch):
    from decompnet.app import bytematch
    root, net, _ = project
    report = lambda *args, **kwargs: b'{"measures": {}}\n'
    report.stubbed = True
    monkeypatch.setattr(bytematch, 'generate_report', report)
    automatic(project, monkeypatch)
    branch = 'refs/heads/' + bytematch.REPORT_BRANCH
    assert text(root, 'show', f'{branch}:{bytematch.REPORT_FILE}') == '{"measures": {}}'
    assert text(root, 'symbolic-ref', '--short', 'HEAD') != bytematch.REPORT_BRANCH


def broken_builder(project, count):
    """A repository whose `build.py check` crashes (an old export_entry.py), with `count` matches to check."""
    root, _, rows = project
    manifest = json.loads((root/'build.json').read_text())
    rows[:] = [{'id': n, 'name': f'f{n}', 'vram': 4096 + 4*n, 'matched_source': f'void f{n}(void) {{}}', 'unit': ''}
               for n in range(count)]
    manifest['functions'] = [{'name': row['name'], 'seg': 'game', 'vram': row['vram']} for row in rows]
    (root/'build.json').write_text(json.dumps(manifest))
    (root/'build.py').write_text('from json import no_such_helper\n')
    commit(root)
    return root


@pytest.mark.parametrize('count', [1, sync.BROKEN_CHECKS + 3])
def test_automatic_sync_stops_when_every_check_crashes(project, monkeypatch, count):
    root = broken_builder(project, count)
    head, checks, command = text(root, 'rev-parse', 'HEAD'), [], sync.command
    monkeypatch.setattr(sync, 'command', lambda *args, **kwargs: checks.append(1) or command(*args, **kwargs))
    with pytest.raises(NetworkError, match='no_such_helper.*export_entry.py'):
        automatic(project, monkeypatch)
    assert len(checks) == min(count, sync.BROKEN_CHECKS)  # (not one crash per match)
    assert text(root, 'rev-parse', 'HEAD') == head and text(root, 'status', '--porcelain') == ''


def test_automatic_sync_only_skips_functions_that_differ(project, monkeypatch):
    _, _, rows = project
    rows[0]['matched_source'] = 'void f(void) { reject_me(); }'
    result = automatic(project, monkeypatch)
    assert result['accepted'] == [] and [entry['function'] for entry in result['skipped']] == ['f']


def test_a_sync_by_hand_still_reports_each_crash(project):
    broken_builder(project, 2)
    result = run(project)
    assert result['accepted'] == [] and all('no_such_helper' in entry['reason'] for entry in result['skipped'])


BATCH = """
def check_many(names):
 found={}
 for name in names:
  f=next(f for f in b['functions']if f['name']==name);p='src/'+f['seg']+'/'+f['name']+'.c'
  text=(r/p).read_text()
  if 'kill_batch' in text:sys.exit(9)
  if 'crash_me' in text:found[name]=[False,'Traceback (most recent call last)\\nKeyError: 1']
  elif 'reject_me' in text:found[name]=[False,name+': not identical yet']
  else:f['c']=p;found[name]=[True,'identical']
 (r/'build.json').write_text(json.dumps(b));pathlib.Path(sys.argv[2]).parent.mkdir(exist_ok=True)
 pathlib.Path(sys.argv[2]).write_text(json.dumps(found));sys.exit(0)
if sys.argv[1:2]==['check-many']:check_many(sys.argv[3:])
"""


def batch_project(project, monkeypatch, sources):
    """A repository whose build.py checks several functions at once, with a match for each of `sources`. Returns it
    and the list of checks that get run."""
    root,_,rows=project
    script=(root/'build.py').read_text()
    (root/'build.py').write_text(script.replace('if len(sys.argv)>1:',BATCH.lstrip()+'if len(sys.argv)>1:',1))
    manifest=json.loads((root/'build.json').read_text())
    manifest['functions']=[{'name':name,'seg':'game','vram':4096+4*n} for n,name in enumerate(sources)]
    (root/'build.json').write_text(json.dumps(manifest))
    rows[:]=[{'id':n,'name':name,'vram':4096+4*n,'matched_source':text,'unit':''}
             for n,(name,text) in enumerate(sources.items())]
    commit(root)
    ran,command=[],sync.command
    monkeypatch.setattr(sync,'command',lambda stage,argv,*args,**kw:ran.append(argv[2:]) or command(stage,argv,*args,**kw))
    return root,ran


def test_many_functions_are_checked_in_one_run_and_only_rejected_ones_taken_out(project,monkeypatch):
    root,ran=batch_project(project,monkeypatch,{'a':'void a(void) {}','bad':'reject_me','c':'void c(void) {}'})
    before=json.loads((root/'build.json').read_text())
    result=run(project)
    assert result['accepted']==['a','c']
    assert [(s['function'],s['reason']) for s in result['skipped']]==[('bad','bad: not identical yet')]
    assert [argv[0] for argv in ran if argv and argv[0].startswith('check')]==['check-many']
    assert (root/'src/game/a.c').is_file() and not (root/'src/game/bad.c').exists()
    after=json.loads((root/'build.json').read_text())
    assert after['functions'][1]==before['functions'][1]
    assert sorted(entry['start'] for entry in after['compiler_ranges'])==[4096,4104]  # (not the rejected one's)


def test_a_batch_split_into_several_runs_checks_every_function(project,monkeypatch):
    monkeypatch.setattr(sync,'CHECKS_AT_ONCE',2)
    _,ran=batch_project(project,monkeypatch,{name:f'void {name}(void) {{}}' for name in ('a','b','c','d','e')})
    assert run(project)['accepted']==['a','b','c','d','e']
    assert [argv[2:] if argv[0]=='check-many' else argv[1:] for argv in ran if argv and argv[0].startswith('check')]==[
        ['a','b'],['c','d'],['e']]


def test_a_run_that_stops_is_repeated_one_function_at_a_time(project,monkeypatch):
    root,ran=batch_project(project,monkeypatch,{'a':'void a(void) {}','bad':'reject_me kill_batch','c':'void c(void) {}'})
    result=run(project)
    assert result['accepted']==['a','c'] and [s['function'] for s in result['skipped']]==['bad']
    assert [argv[:1]+argv[-1:] for argv in ran if argv and argv[0].startswith('check')]==[
        ['check-many','c'],['check','a'],['check','bad'],['check','c']]


def test_every_function_crashing_in_a_batch_still_stops_an_automatic_sync(project,monkeypatch):
    root,_=batch_project(project,monkeypatch,{f'f{n}':'crash_me' for n in range(sync.BROKEN_CHECKS+2)})
    with pytest.raises(NetworkError,match='KeyError: 1'):automatic(project,monkeypatch)
    assert not list((root/'src/game').glob('f*.c'))


def test_rejecting_every_match_leaves_the_build_as_it_was(project,monkeypatch):
    root,_=batch_project(project,monkeypatch,{'a':'reject_me','bad':'reject_me'})
    before=(root/'build.json').read_bytes()
    assert run(project)['accepted']==[]
    assert (root/'build.json').read_bytes()==before


def test_a_sync_by_hand_that_adds_nothing_leaves_the_checkout_clean(project):
    root,_,rows=project;run(project);commit(root)
    rows.append({'id':3,'name':'gone','vram':12288,'matched_source':'void gone(void) {}','unit':''})
    result=run(project)
    assert result['accepted']==[] and 'gone' in [s['function'] for s in result['skipped']]
    assert text(root,'status','--porcelain')=='' and result['changes']==''


def test_functions_sharing_an_address_keep_their_own_match_and_compiler(project,monkeypatch):
    root,_,rows=project
    manifest=json.loads((root/'build.json').read_text())
    manifest['functions']=[{'name':'first','seg':'game','vram':4096,'rom':64},{'name':'second','seg':'game','vram':4096,'rom':128}]
    (root/'build.json').write_text(json.dumps(manifest))
    (root/'build.py').write_text('# function_of, entry_of = {}, {}\n'+(root/'build.py').read_text())
    rows[:]=[{'id':1,'name':'second','vram':4096,'rom_offset':128,'matched_source':'void second(void) {}','unit':''},
             {'id':2,'name':'neither','vram':4096,'rom_offset':256,'matched_source':'void neither(void) {}','unit':''}]
    commit(root)
    result=run(project)
    assert result['accepted']==['second'] and [s['function'] for s in result['skipped']]==['neither']
    assert (root/'src/game/second.c').is_file() and not (root/'src/game/first.c').exists()
    after=json.loads((root/'build.json').read_text())
    assert list(after['function_compilers'])==['128:4096'] and not after['compiler_ranges']


def test_the_current_build_py_supports_what_the_sync_looks_for():
    import re

    from decompnet.rom import export
    script=Path(export.__file__).with_name('export_build.py').read_text(encoding='utf-8')
    assert 'def check_many(' in script and re.search(r'\bfunction_of\b',script)


def test_preparing_matches_in_parallel_keeps_their_order_and_stops_when_asked(project,monkeypatch):
    import threading
    names=[f'f{n}' for n in range(6)]
    root,_=batch_project(project,monkeypatch,{name:f'void {name}(void) {{}}' for name in names})
    together=threading.Barrier(2,timeout=10)
    from decompnet.app import repository_candidates
    select=repository_candidates.select
    def both(net,proj,row):
        if row['name'] in ('f0','f1'):together.wait()  # (breaks unless two run at once)
        return select(net,proj,row)
    monkeypatch.setattr(repository_candidates,'select',both)
    monkeypatch.setattr('decompnet.compiler.concurrency_limit',lambda:4)
    assert run(project)['accepted']==names


LD = "error: /tools/mips-ld --no-keep-memory -EB ... exited with 1\\\\n/tools/mips-ld: build/{}.o: in function `x': undefined reference to `sqrtf'"


def unlinkable(project, condition, name='src/game/f', *, normalize=True):
    """The full build's linker refuses `name`'s object while `condition`, on build.json's entry for f, holds."""
    root = two_matches(project)
    script = root/'build.py'
    body = script.read_text().replace("if (r/'fail-full').exists():sys.exit(1)", f"""
f=next(f for f in b['functions']if f['name']=='f')
if (r/'src/game/f.c').exists() and ({condition}):sys.exit("{LD.format(name)}")
""".strip())
    script.write_text(("def normalize_entry(fn, path): pass\n" if normalize else '') + body)
    commit(root)
    return root


def test_a_match_that_cannot_be_linked_is_built_as_a_matching_only_entry(project):
    root = unlinkable(project, "not f.get('entry_only')")
    result = run(project)
    assert sorted(result['accepted']) == ['f', 'g'] and 'f' not in [s['function'] for s in result['skipped']]
    entry = next(f for f in json.loads((root/'build.json').read_text())['functions'] if f['name'] == 'f')
    assert entry['entry_only'] is True and entry['own'] == {} and entry['c'] == 'src/game/f.c'
    other = next(f for f in json.loads((root/'build.json').read_text())['functions'] if f['name'] == 'g')
    assert 'entry_only' not in other


@pytest.mark.parametrize('normalize', [True, False])
def test_a_match_that_still_cannot_be_linked_is_left_out(project, normalize):
    root = unlinkable(project, 'True', normalize=normalize)
    result = run(project)
    assert result['accepted'] == ['g'] and result['verified_build']
    assert 'could not be linked' in next(s['reason'] for s in result['skipped'] if s['function'] == 'f')
    assert not (root/'src/game/f.c').exists() and (root/'src/game/g.c').is_file()
    entry = next(f for f in json.loads((root/'build.json').read_text())['functions'] if f['name'] == 'f')
    assert 'entry_only' not in entry and 'c' not in entry


def test_a_link_error_in_another_file_still_publishes_nothing(project):
    root = unlinkable(project, 'True', 'src/game/curated')
    with pytest.raises(NetworkError, match='Full repository build failed'):
        run(project)
    assert not (root/'src/game/f.c').exists() and not (root/'src/game/g.c').exists()


def test_only_linker_errors_blame_an_object():
    from decompnet.app import repository_sync_build as build
    rollbacks = {'f': {'path': 'src/game/f.c'}, 'ff': {'path': 'src/game/ff.cpp'}}
    error = 'error: /tools/mips-ps2-decompals-ld --no-keep-memory -EB ... exited with 1\n'
    assert build._unlinkable(error + "ld: build/src/game/ff.o: can't find matching LO16 reloc", rollbacks) == ['ff']
    assert build._unlinkable(error + 'ld: build/src/game/other.o: undefined reference', rollbacks) == []
    assert build._unlinkable('error: compiler ... exited with 1\nbuild/src/game/f.o', rollbacks) == []


def test_automatic_sync_commits_its_workflow_past_an_older_gitignore(project, monkeypatch):
    """The .gitignore of a repository made before the ByteMatch workflow doesn't allow .github/: `git add` refused
    it after the verified files were published, and what it had staged stopped every later sync and match commit."""
    from decompnet.app import bytematch
    root = project[0]
    (root/'.gitignore').write_text('/*\n!/src/\n!/include/\n!/build.json\n!/build.py\n!/README.md\n!/objdiff.json\n'
                                   '!/decompdecomp-sync.json\n!/.gitignore\nprivate.bin\n')
    (root/'private.bin').write_bytes(b'never committed')
    commit(root)

    def workflow(stage, manifest, slug):
        path = stage/bytematch.WORKFLOW_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('name: ByteMatch progress\n')
        return True

    monkeypatch.setattr(bytematch, 'write_workflow', workflow)
    assert automatic(project, monkeypatch)['accepted'] == ['f']
    tracked = text(root, 'ls-files').split()
    assert bytematch.WORKFLOW_PATH in tracked and 'src/game/f.c' in tracked
    assert 'private.bin' not in tracked and 'baserom.z64' not in tracked
    assert text(root, 'status', '--porcelain') == ''


def test_a_commit_that_cannot_stage_its_files_leaves_nothing_staged(project, monkeypatch):
    from decompnet.app import repository_git
    root = project[0]
    names = {f'src/game/new{n}.c' for n in range(30)}
    for name in names:
        (root/name).write_text('new')
    git, adds = repository_git.git, []

    def failing(where, *args, **kwargs):
        if 'add' in args:
            adds.append(1)
            if len(adds) == 2:
                raise NetworkError('Git add failed.')
        return git(where, *args, **kwargs)

    monkeypatch.setattr(repository_git, 'git', failing)
    with pytest.raises(NetworkError, match='Git add failed'):
        repository_git.commit_files(root, names, lambda line: None, 'message')
    assert len(adds) == 2 and text(root, 'diff', '--cached', '--name-only') == ''
    assert all((root/name).read_text() == 'new' for name in names)


def test_automatic_sync_refreshes_old_bytematch_report_without_new_matches(project, monkeypatch):
    from decompnet.app import bytematch
    root, _, rows = project
    rows.clear()
    workflow = root / bytematch.WORKFLOW_PATH
    workflow.parent.mkdir(parents=True)
    workflow.write_text(bytematch.GENERATED_HEADER + '\n')
    commit(root)

    def report(stage, command, log, *, install, verified_manifest, sdk_entries, functions=None):
        assert (stage / verified_manifest['output']).read_bytes() == (stage / verified_manifest['image']).read_bytes()
        return b'{"version": 2}'

    report.stubbed = True
    monkeypatch.setattr(bytematch, 'generate_report', report)
    result = automatic(project, monkeypatch)
    assert result['accepted'] == [] and result['committed']
    assert bytematch.WORKFLOW_PATH in text(root, 'show', '--name-only', '--format=', 'HEAD')
    assert text(root, 'show', 'bytematch-report:report.json') == '{"version": 2}'
    assert automatic(project, monkeypatch)['committed'] is None


def test_first_bytematch_report_can_publish_without_new_matches(project, monkeypatch):
    from decompnet.app import bytematch

    root, _, rows = project
    rows.clear()
    manifest = json.loads((root / 'build.json').read_text())
    assert bytematch.write_workflow(root, manifest, 'game')
    commit(root)
    original = (root / bytematch.WORKFLOW_PATH).read_bytes()

    def report(*args, **kwargs):
        return b'{"units": []}'

    report.stubbed = True
    monkeypatch.setattr(bytematch, 'generate_report', report)
    synced = automatic(project, monkeypatch)
    assert synced['accepted'] == [] and synced['committed']
    assert text(root, 'show', 'bytematch-report:report.json') == '{"units": []}'
    assert (root / bytematch.WORKFLOW_PATH).read_bytes() != original
    assert automatic(project, monkeypatch)['committed'] is None


def test_a_function_filed_in_a_folder_moves_there_in_the_repository(project):
    """app/source_folders.py: a filed function's C leaves its segment's folder for its own, as the original
    source would have it, and the build reads it there; the move is one change in Git."""
    root,net,rows=project
    # (this build.py, like the exported one, reads a function's file from its build.json entry)
    script=(root/'build.py').read_text().replace("p='src/'+f['seg']","p=f.get('c') or 'src/'+f['seg']")
    (root/'build.py').write_text(script);commit(root)
    run(project);commit(root)
    assert (root/'src/game/f.c').is_file()
    rows[0]['source_folder']='audio/sfx'
    result=run(project)
    assert result['accepted']==['f']
    assert (root/'src/audio/sfx/f.c').read_text().endswith('void f(void) {}\n')
    assert not (root/'src/game/f.c').exists() and (root/'src/game/curated.c').is_file()
    entry=next(f for f in json.loads((root/'build.json').read_text())['functions'] if f['name']=='f')
    assert entry['c']=='src/audio/sfx/f.c'
    owned=json.loads((root/sync.STATE).read_text())['owned']
    assert 'src/audio/sfx/f.c' in owned and 'src/game/f.c' not in owned
    commit(root)
    assert run(project)['accepted']==[]  # settled: nothing moves again


def test_a_hand_edited_file_is_not_removed_when_its_function_is_filed(project):
    root,net,rows=project
    run(project);commit(root)
    (root/'src/game/f.c').write_text('void f(void) { mine(); }\n');commit(root)
    rows[0]['source_folder']='audio'
    run(project)
    assert 'mine' in (root/'src/game/f.c').read_text()


def test_a_slow_git_read_is_said_in_words(tmp_path, monkeypatch):
    import subprocess

    from decompnet.app import repository_sync
    from decompnet.network import NetworkError

    def slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs['timeout'])
    monkeypatch.setattr(repository_sync.subprocess, 'run', slow)
    with pytest.raises(NetworkError, match='more than 30 seconds'):
        repository_sync.git(tmp_path, 'status')
