"""A fork of a public decomp becomes a buildable repository on main: its matches leave the old `decomp-wtf` branch
and `origin` is freed for the user's own copy (Settings, Repository: Make buildable repository on main)."""
import subprocess

import pytest

from decompnet.app import repository_setup
from decompnet.network import NetworkError

UPSTREAM = 'https://github.com/someone/a-decomp'


def _git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def _fork(tmp_path, *, main_ahead=False):
    root = tmp_path/'fork'
    root.mkdir()
    _git(root, 'init', '-q', '-b', 'main')
    _git(root, 'config', 'user.name', 't'); _git(root, 'config', 'user.email', 't@example.invalid')
    (root/'a.c').write_text('int a;\n'); _git(root, 'add', '.'); _git(root, 'commit', '-qm', 'upstream')
    _git(root, 'remote', 'add', 'origin', UPSTREAM + '.git')
    _git(root, 'checkout', '-qb', 'decomp-wtf')
    (root/'a.c').write_text('int a = 1;\n'); _git(root, 'commit', '-qam', 'Match a')
    if main_ahead:
        _git(root, 'checkout', '-q', 'main'); (root/'b.c').write_text('x'); _git(root, 'add', '.')
        _git(root, 'commit', '-qm', 'other'); _git(root, 'checkout', '-q', 'decomp-wtf')
    return root


def test_moves_matches_onto_main_and_renames_upstream(tmp_path):
    root, cfg = _fork(tmp_path), {'repo_url': UPSTREAM}
    assert repository_setup.fork_upgrade(root, cfg)
    repository_setup.upgrade_fork(root, cfg, lambda line: None)
    assert _git(root, 'symbolic-ref', '--short', 'HEAD') == 'main'
    assert 'Match a' in _git(root, 'log', '--oneline')
    assert 'decomp-wtf' not in _git(root, 'branch')
    assert _git(root, 'remote').split() == ['upstream']
    assert not repository_setup.fork_upgrade(root, cfg)


def test_refuses_when_main_moved_on(tmp_path):
    root = _fork(tmp_path, main_ahead=True)
    with pytest.raises(NetworkError, match='main has commits'):
        repository_setup.upgrade_fork(root, {'repo_url': UPSTREAM}, lambda line: None)
    assert _git(root, 'symbolic-ref', '--short', 'HEAD') == 'decomp-wtf'


def test_users_own_origin_is_kept(tmp_path):
    root = _fork(tmp_path)
    _git(root, 'remote', 'set-url', 'origin', 'https://github.com/me/my-copy.git')
    repository_setup.upgrade_fork(root, {'repo_url': UPSTREAM}, lambda line: None)
    assert _git(root, 'remote').split() == ['origin']
