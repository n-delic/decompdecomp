"""The build-file sync commits leftover build changes itself instead of stopping every click."""
import subprocess

from decompnet.app import repository_sync


def git(root, *args):
    return subprocess.run(['git', '-C', str(root), *args], check=True, capture_output=True, text=True).stdout


def test_leftover_source_is_committed_and_other_files_left(tmp_path):
    git(tmp_path, 'init', '-q')
    git(tmp_path, 'config', 'user.email', 't@t')
    git(tmp_path, 'config', 'user.name', 't')
    (tmp_path / 'build.json').write_text('{}')
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '-qm', 'base')
    (tmp_path / 'src' / 'seg').mkdir(parents=True)
    (tmp_path / 'src' / 'seg' / 'func_1.c').write_text('int f(void){return 0;}\n')
    (tmp_path / 'notes.txt').write_text('mine')
    blocking = lambda paths: any(p.startswith('src/') for p in paths)
    lines = []
    repository_sync.keep_existing(tmp_path, blocking, lines.append)
    assert 'src/seg/func_1.c' in git(tmp_path, 'show', '--name-only', 'HEAD')
    assert git(tmp_path, 'status', '--porcelain') == '?? notes.txt\n'
    assert repository_sync.checkout(tmp_path, blocking=blocking) == tmp_path.resolve()
    assert lines and 'Committing 1 existing change' in lines[0]
