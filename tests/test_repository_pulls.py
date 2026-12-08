"""Pull requests of the repository a project syncs to: listing, and resolving a conflicting progress save."""
import json
import subprocess
import types

import pytest

from decompnet.app import repository_pulls as pulls
from decompnet.network import NetworkError


def run(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def save(root, matches, functions, *, extra=None, saved_at=1):
    folder = root/'progress'
    folder.mkdir(exist_ok=True)
    (folder/'verification.json').write_text(json.dumps({'matches':matches, 'sources':{}, 'headers':{}}))
    (folder/'decompdecomp.json').write_text(json.dumps({'saved_at':saved_at, 'functions':functions}))
    for name, text in (extra or {}).items():
        (root/name).write_text(text)


def exact(vram, at=1):
    return {'verdict':'exact', 'vram':vram, 'recorded_at':at}


def test_checks_and_summary():
    assert pulls.checks([]) == 'none'
    assert pulls.checks([{'conclusion':'SUCCESS'}, {'state':'SUCCESS'}]) == 'passing'
    assert pulls.checks([{'conclusion':'SUCCESS'}, {'status':'IN_PROGRESS'}]) == 'pending'
    assert pulls.checks([{'conclusion':'FAILURE'}]) == 'failing'
    pr = {'number':2, 'title':'Save', 'mergeable':'CONFLICTING', 'author':{'login':'someone'},
          'files':[{'path':'progress/verification.json'}]}
    row = pulls.summary(pr, 'progress')
    assert row['state'] == 'conflicts' and row['progress_save'] and row['can_resolve'] and not row['can_merge']
    clean = pulls.summary({**pr, 'mergeable':'MERGEABLE', 'files':[{'path':'README.md'}]}, 'progress')
    assert clean['can_merge'] and not clean['can_resolve'] and not clean['progress_save']


def test_matched_follows_renames_by_address():
    """shadowman #2: main's func_80118560 is __osSetFpcCsr in the PR, same address; the PR is still a superset."""
    base = pulls.matched({'matches':{'func_80118560':{'verdict':'exact'}}},
                         {'functions':{'func_80118560':{'vram':0x80118560}}})
    head = pulls.matched({'matches':{'__osSetFpcCsr':exact(0x80118560), 'func_1':exact(1)}}, {})
    assert head >= base and head != base


def test_merge_maps_prefer_exact_and_newer():
    ours = {'matches':{'a':exact(1, at=5), 'b':exact(2, at=1)}, 'sources':{'x':'1'}}
    theirs = {'matches':{'a':exact(1, at=9), 'c':exact(3)}, 'sources':{'y':'2'}}
    merged = pulls.merge_verification(ours, theirs)
    assert merged['matches']['a']['recorded_at'] == 9 and set(merged['matches']) == {'a', 'b', 'c'}
    assert merged['sources'] == {'x':'1', 'y':'2'}
    manifest = pulls.merge_manifest({'saved_at':2, 'functions':{'a':{'best_score':5}, 'b':{'matched_by':'x'}}},
                                    {'saved_at':1, 'functions':{'a':{'matched_by':'y'}, 'c':{'best_score':1}}})
    assert manifest['functions'] == {'a':{'matched_by':'y'}, 'b':{'matched_by':'x'}, 'c':{'best_score':1}}


@pytest.fixture
def github(tmp_path, monkeypatch):
    """A bare 'GitHub' with main and a PR whose progress save conflicts with main's; gh answers from a dict."""
    remote, root = tmp_path/'remote.git', tmp_path/'checkout'
    subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(remote)], check=True)
    subprocess.run(['git', 'init', '-q', '-b', 'main', str(root)], check=True)
    for key, value in (('user.name', 't'), ('user.email', 't@t'), ('commit.gpgsign', 'false')):
        run(root, 'config', key, value)
    run(root, 'remote', 'add', 'origin', str(remote))
    save(root, {'func_80118560':exact(0x80118560)}, {'func_80118560':{'vram':0x80118560}}, extra={'README.md':'hi\n'})
    run(root, 'add', '-A'); run(root, 'commit', '-qm', 'base'); run(root, 'push', '-q', 'origin', 'main')
    run(root, 'checkout', '-qb', 'contrib')
    save(root, {'__osSetFpcCsr':exact(0x80118560, at=2), 'func_1':exact(1)},
         {'__osSetFpcCsr':{'vram':0x80118560}, 'func_1':{'vram':1}}, saved_at=3)
    run(root, 'commit', '-qam', 'contributor save'); run(root, 'push', '-q', 'origin', 'contrib')
    head = run(root, 'rev-parse', 'HEAD')
    run(root, 'push', '-q', 'origin', f'{head}:refs/pull/2/head')
    run(root, 'checkout', '-q', 'main')
    save(root, {'func_80118560':exact(0x80118560, at=4)}, {'func_80118560':{'vram':0x80118560}}, saved_at=4,
         extra={'README.md':'main changed\n'})
    run(root, 'commit', '-qam', 'main moved'); run(root, 'push', '-q', 'origin', 'main')
    pr = {'number':2, 'state':'OPEN', 'mergeable':'CONFLICTING', 'headRefOid':head, 'headRefName':'contrib',
          'baseRefName':'main', 'isCrossRepository':False, 'maintainerCanModify':True,
          'headRepository':{'name':'game-decomp'}, 'headRepositoryOwner':{'login':'Owner'}}
    def runner(_root):
        def gh(*args):
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(pr), stderr='')
        return gh
    monkeypatch.setattr(pulls.repository_github, 'runner', runner)
    monkeypatch.setattr(pulls, 'repository', lambda net, slug: (root, 'Owner/game-decomp', 'progress'))
    return root, remote, head


class Log(list):
    def __call__(self, message):
        self.append(message)


def test_resolve_keeps_the_superset_save_and_other_changes(github):
    root, remote, head = github
    before = run(root, 'status', '--porcelain')
    result = pulls.resolve(None, 'game', 2, Log())
    assert result['kept'] == 'head'
    tip = run(remote, 'rev-parse', 'refs/heads/contrib')
    assert tip == result['commit'] and run(remote, 'rev-parse', f'{tip}^1') == head
    assert run(remote, 'merge-base', '--is-ancestor', 'main', tip) == ''
    verification = json.loads(run(remote, 'show', f'{tip}:progress/verification.json'))
    assert set(verification['matches']) == {'__osSetFpcCsr', 'func_1'}
    assert run(remote, 'show', f'{tip}:README.md') == 'main changed'  # the base's non-progress change stays
    assert run(root, 'status', '--porcelain') == before and run(root, 'branch', '--show-current') == 'main'
    assert 'decomp-pulls' not in run(root, 'for-each-ref') and len(run(root, 'worktree', 'list').splitlines()) == 1


def test_resolve_refuses_a_changed_pull_request(github, monkeypatch):
    root, remote, head = github
    run(root, 'push', '-q', 'origin', 'main:refs/pull/2/head', '--force')
    with pytest.raises(NetworkError, match='changed'):
        pulls.resolve(None, 'game', 2, Log())
