"""tools/affected_tests.py picks the tests a change affects, so a run needn't be every file that mentions a module."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('affected_tests', Path(__file__).parents[1] / 'tools' / 'affected_tests.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

SOURCE = '''LIMIT = 3


class Store:
    def __init__(self):
        self.seen = []

    def _build_table(self):
        def read():
            return 1
        return read()

    def table(self):
        return self._build_table()


def other():
    return 2
'''


def git(root, *args):
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', *args], cwd=root, check=True,
                   capture_output=True)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / 'src' / 'pkg').mkdir(parents=True)
    (tmp_path / 'tests').mkdir()
    (tmp_path / 'src' / 'pkg' / 'store.py').write_text(SOURCE)
    (tmp_path / 'tests' / 'test_store.py').write_text(
        'from pkg.store import Store, other\n\n\ndef helper():\n    return Store().table()\n\n\n'
        'def test_table():\n    assert helper()\n\n\ndef test_other():\n    assert other()\n')
    (tmp_path / 'tests' / 'test_unrelated.py').write_text('def test_words():\n    assert "nothing"\n')
    git(tmp_path, 'init', '-q', '-b', 'main')
    git(tmp_path, 'add', '-A')
    git(tmp_path, 'commit', '-qm', 'start')
    return tmp_path


def picked(repo, old, new, path='src/pkg/store.py'):
    file = repo / path
    file.write_text(file.read_text().replace(old, new))
    ranked, whole, notes = tool.select(repo, tool.changes(repo, 'main'))
    return [node for _, node, _ in ranked], whole, notes


def test_a_function_no_test_names_is_followed_to_its_caller_through_a_helper(repo):
    nodes, whole, _ = picked(repo, 'return 1', 'return 10')  # inside a function inside _build_table
    assert nodes == ['tests/test_store.py::test_table'] and whole == []


def test_only_the_changed_function_counts(repo):
    nodes, _, _ = picked(repo, 'return 2', 'return 20')
    assert nodes == ['tests/test_store.py::test_other']


def test_a_changed_or_new_test_file_is_run_whole(repo):
    (repo / 'tests' / 'test_new.py').write_text('def test_new():\n    pass\n')
    nodes, whole, _ = picked(repo, '"nothing"', '"something"', 'tests/test_unrelated.py')
    assert whole == ['tests/test_new.py', 'tests/test_unrelated.py'] and nodes == []


def test_a_name_no_test_reaches_is_reported(repo):
    nodes, _, notes = picked(repo, 'LIMIT = 3', 'LIMIT = 4')
    assert nodes == [] and notes == ['no test names LIMIT (src/pkg/store.py)']


def test_the_budget_keeps_the_best_ranked_and_says_what_it_left_out():
    ranked = [(3, 'a', ''), (2, 'b', ''), (1, 'c', '')]
    assert tool.fit(ranked, {'a': 50, 'b': 60, 'c': 5}, 60, 10) == ([(3, 'a', ''), (1, 'c', '')], 1, 55)
    assert tool.fit(ranked, {'a': 500}, 60, 10)[0] == [(3, 'a', '')]  # the best one runs however long it takes
    assert tool.fit(ranked, {}, 60, 1)[1] == 2


def test_times_are_read_from_pytests_duration_lines():
    output = ('0.50s setup    tests/test_a.py::test_x[1]\n1.00s call     tests/test_a.py::test_x[1]\n'
              '2.00s call     tests/test_a.py::test_x[2]\n')
    assert tool.timings(output) == {'tests/test_a.py::test_x': 3.5}


def test_a_common_word_counts_only_in_tests_of_its_module(repo):
    (repo / 'tests' / 'test_elsewhere.py').write_text('def test_elsewhere():\n    other = 1\n    assert other\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', 'more')
    assert picked(repo, 'return 2', 'return 20')[0] == ['tests/test_store.py::test_other']
    assert tool.distinctive('_build_table') and tool.distinctive('SymbolTable') and tool.distinctive('WAL_LIMIT')
    assert not any(map(tool.distinctive, ('fit', '_read', 'Store', 'LIMIT')))


def test_a_scripts_names_count_only_where_the_script_is_named(repo):
    (repo / 'tools').mkdir()
    (repo / 'tools' / 'pick_them.py').write_text('def pick_them_all():\n    return 1\n')
    (repo / 'tests' / 'test_pick.py').write_text(
        'def test_loads():\n    assert load("pick_them").pick_them_all()\n\n\n'
        'def test_same_word():\n    pick_them_all = 1\n')
    git(repo, 'add', '-A')
    git(repo, 'commit', '-qm', 'script')
    assert picked(repo, 'return 1', 'return 2', 'tools/pick_them.py')[0] == ['tests/test_pick.py::test_loads']
