"""Python bytecode is never tracked, including beside the skills' helper scripts.

`.gitignore` re-includes `.claude/skills/*/scripts/**` (they are source), which also re-included their `__pycache__` folders, so a
`git add -A` staged fifteen `.pyc` files. This keeps the generated files ignored and the scripts themselves not."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def ignored(path):
    return subprocess.run(['git', 'check-ignore', '-q', '--no-index', path], cwd=ROOT, check=False).returncode == 0


@pytest.mark.skipif(shutil.which('git') is None or not (ROOT / '.git').exists(), reason='needs a git checkout')
def test_bytecode_is_ignored_everywhere_and_the_skill_scripts_are_not():
    for path in ('src/decompnet/__pycache__/x.cpython-312.pyc', 'tests/__pycache__/y.cpython-312.pyc', 'a.pyc',
                 '.claude/skills/match-function/scripts/__pycache__/judge.cpython-312.pyc',
                 '.claude/skills/match-function/scripts/sub/__pycache__/z.cpython-312.pyc', '.claude/skills/match-function/scripts/w.pyc'):
        assert ignored(path), path
    assert not ignored('.claude/skills/match-function/scripts/judge.py')


@pytest.mark.skipif(shutil.which('git') is None or not (ROOT / '.git').exists(), reason='needs a git checkout')
def test_no_bytecode_is_tracked():
    tracked = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split('\n')
    assert [name for name in tracked if name.endswith(('.pyc', '.pyo')) or '/__pycache__/' in name] == []
