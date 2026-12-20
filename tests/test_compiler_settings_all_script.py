"""tools/compiler_settings_all.py: "Find better compiler settings" over every project, matches applied by themselves."""
import importlib.util
import json
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
try:
    spec = importlib.util.spec_from_file_location('compiler_settings_all', TOOLS / 'compiler_settings_all.py')
    batch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(batch)
finally:
    sys.path.remove(str(TOOLS))


class App:
    """The app's two routes: a comparison started per project, and its job, done on the second look."""

    def __init__(self, started, *, fork=(), broken=()):
        self.started, self.fork, self.broken, self.looks = started, fork, broken, {}

    def request(self, path, body=None):
        if path == '/api/compilermap':
            if body['slug'] in self.fork:
                raise RuntimeError('This comparison currently needs a ROM-mode project.')
            self.started.append(body)
            return {'job': body['slug']}
        job = path.split('id=')[1].split('&')[0]
        self.looks[job] = self.looks.get(job, 0) + 1
        if job in self.broken:
            return {'state': 'error', 'error': 'no compilers installed'}
        if self.looks[job] < 2:
            return {'state': 'running', 'progress': {'total': 4, 'completed': 1}}
        return {'state': 'done', 'result': {'tried': 4, 'confirmed': 2, 'applied_count': 2,
                                            'improvements': [{'best': 90}]}}


def test_each_project_tests_its_own_profiles_and_applies_only_matches(tmp_path, capsys):
    path, started = tmp_path / 'batch.json', []
    state = {'selection': [], 'remaining': ['a', 'pc-game', 'b']}
    options = {'used_profiles_only': True, 'flags_only': False, 'untested_only': True, 'apply_matches': True,
               'auto_apply': False}
    batch.run_all(tmp_path, path, state, 2, options, make_app=lambda: App(started, fork={'pc-game'}), interval=0)
    assert sorted(body['slug'] for body in started) == ['a', 'b']
    assert all(body['used_profiles_only'] and body['apply_matches'] and not body['auto_apply'] for body in started)
    saved = json.loads(path.read_text())
    assert saved['remaining'] == []
    assert saved['totals'] == {'projects': 2, 'passed_over': 1, 'tried': 8, 'confirmed': 4, 'applied_count': 4,
                               'improved': 2}
    assert batch.summary(saved) == ('Totals for 2 projects: 8 functions tested, 4 exact matches, 4 applied, '
                                    '2 better but not matching (left for review). 1 project-mode games passed over.')
    assert 'passed over: a project-mode game' in capsys.readouterr().out


def test_a_failing_project_is_retried_once_then_skipped(tmp_path):
    path, started = tmp_path / 'batch.json', []
    state = {'selection': [], 'remaining': ['bad', 'a']}
    batch.run_all(tmp_path, path, state, 1, {}, make_app=lambda: App(started, broken={'bad'}), interval=0)
    assert [body['slug'] for body in started] == ['bad', 'a', 'bad']
    assert json.loads(path.read_text())['skipped'] == {'bad': 'no compilers installed'}


def test_the_defaults_are_the_projects_own_profiles_and_matches_only(tmp_path, monkeypatch, capsys):
    path, seen = tmp_path / 'batch.json', []

    class Home:
        def __init__(self, home):
            self.home = tmp_path

        def read(self, path):
            return [{'slug': 'a'}]

    monkeypatch.setattr(batch, 'App', Home)
    monkeypatch.setattr(batch, 'run_all', lambda home, path, state, count, options, **_: seen.append((count, options)))
    monkeypatch.setattr('sys.argv', ['compiler_settings_all.py', '--home', str(tmp_path), '--progress-file', str(path)])
    assert batch.main() == 0
    assert seen == [(1, {'used_profiles_only': True, 'flags_only': False, 'untested_only': True,
                         'apply_matches': True, 'auto_apply': False})]
    monkeypatch.setattr('sys.argv', ['compiler_settings_all.py', '--home', str(tmp_path), '--progress-file', str(path),
                                     '--all-profiles', '--apply-better', '--parallel', '3'])
    batch.main()
    assert seen[-1] == (3, {'used_profiles_only': False, 'flags_only': False, 'untested_only': True,
                            'apply_matches': True, 'auto_apply': True})
