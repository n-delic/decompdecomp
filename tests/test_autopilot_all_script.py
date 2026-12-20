"""Autopilot resumes its current project after the app restarts."""
import importlib.util
import sys
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
try:
    spec = importlib.util.spec_from_file_location('autopilot_all', TOOLS / 'autopilot_all.py')
    batch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(batch)
finally:
    sys.path.remove(str(TOOLS))


def test_restarts_current_project_after_disconnect(monkeypatch):
    calls = []
    replies = iter([{'autopilot': None}, {'autopilot': {'state': 'running'}}, batch.Reconnected(),
                    {'autopilot': {'state': 'done', 'started_at': 1}},
                    {'autopilot': {'state': 'running'}}, {'autopilot': {'state': 'done'}}])

    class App:
        def request(self, path, body=None):
            calls.append((path, body))
            result = next(replies)
            if isinstance(result, Exception):
                raise result
            return result

    monkeypatch.setattr(batch.time, 'sleep', lambda _: None)
    batch.run_project(App(), 'game', interval=0)
    assert sum(path == '/api/autopilot' for path, _ in calls) == 2


def test_each_phase_shows_its_own_progress():
    """Only drafts fill tried/total: preparing, twins and repairs printed a frozen "0/0 tried"."""
    assert batch.describe({'phase': 'preparing', 'candidate_units': 12, 'candidate_current': 'Compiling'}) \
        == 'preparing: 12 units prepared (Compiling)'
    twins = {'matched': 3, 'progress': {'phase': 'Comparing functions', 'done': 40, 'total': 1200}}
    assert batch.describe({'phase': 'twins'}, twins) == 'twins: 3 matched from reused C, 40/1,200 Comparing functions'
    assert batch.describe({'phase': 'twins'}, {}) == 'twins: 0 matched from reused C'
    assert batch.describe({'phase': 'drafts', 'tried': 5, 'total': 9, 'matched': 2, 'near': 1}) \
        == 'drafts: 5/9 tried, 2 matched, 1 90%+'
    assert batch.describe({'phase': 'repairs', 'repair_done': 4, 'repair_total': 10, 'repair_matched': 1, 'tried': 9}) \
        == 'repairs: 4/10 saved C checked, 1 matched'
    assert batch.describe({'phase': 'twins', 'paused_for_search': True}).startswith('paused')
    assert batch.finished({'matched': 5, 'twins': 2, 'tried': 9}) == '5 matched, 2 from reused C, 9 drafts tried'


def test_lines_within_a_phase_are_throttled(monkeypatch, capsys):
    replies = iter([{'autopilot': {'state': 'running', 'phase': 'drafts', 'tried': n, 'total': 9, 'matched': 0}}
                    for n in range(5)] + [{'autopilot': {'state': 'done', 'matched': 0, 'tried': 9}}])

    class App:
        def request(self, path, body=None):
            return next(replies)

    monkeypatch.setattr(batch.time, 'sleep', lambda _: None)
    batch.run_project(App(), 'game', interval=0)
    lines = capsys.readouterr().out.splitlines()
    assert lines == ['  drafts: 0/9 tried, 0 matched', '  finished: 0 matched, 9 drafts tried']


def test_parallel_runs_at_most_n_projects_and_saves_each_as_it_finishes(tmp_path, monkeypatch):
    import json
    import threading
    import time
    path = tmp_path / 'batch.json'
    state = {'selection': [], 'remaining': ['a', 'b', 'c', 'd', 'e']}
    lock, live, most, started = threading.Lock(), set(), [0], []

    class App:
        def __init__(self):
            self.slug, self.polls = None, 0

        def request(self, path, body=None):
            if body is not None:
                self.slug = body['slug']
                with lock:
                    started.append(self.slug)
                    live.add(self.slug)
                    most[0] = max(most[0], len(live))
                return {'autopilot': {'state': 'running', 'started_at': 1}}
            if self.slug is None:
                return {'autopilot': None}
            self.polls += 1
            time.sleep(0.01)
            if self.polls < 3:
                return {'autopilot': {'state': 'running', 'phase': 'drafts'}}
            with lock:
                live.discard(self.slug)
            return {'autopilot': {'state': 'done', 'matched': 1}}

    failures = batch.run_parallel(tmp_path, path, state, 2, make_app=App, interval=0)
    assert failures == []
    assert sorted(started) == ['a', 'b', 'c', 'd', 'e'] and started[0] in 'ab'
    assert most[0] == 2
    assert json.loads(path.read_text())['remaining'] == []


class Flaky:
    """An app where the named projects' Autopilot stops (`fails` times each), and every other one finishes."""

    def __init__(self, fails, started):
        self.fails, self.started, self.slug = fails, started, None

    def request(self, path, body=None):
        if body is not None:
            self.slug = body['slug']
            self.started.append(self.slug)
            return {'autopilot': {'state': 'running', 'started_at': len(self.started)}}
        if self.slug is None:
            return {'autopilot': None}
        if self.fails.get(self.slug):
            self.fails[self.slug] -= 1
            return {'autopilot': {'state': 'stopped'}}
        return {'autopilot': {'state': 'done'}}


def test_parallel_failure_retries_once_after_the_others_then_skips(tmp_path, capsys):
    """A batch over 240 projects stopped at its first two failures (one not in the catalog, one whose run raced a
    saved-folder write), with 229 still to go."""
    import json
    path = tmp_path / 'batch.json'
    state = {'selection': [], 'remaining': ['bad', 'flaky', 'b', 'c']}
    fails, started = {'bad': 9, 'flaky': 1}, []
    failures = batch.run_parallel(tmp_path, path, state, 1, make_app=lambda: Flaky(fails, started), interval=0)
    assert [slug for slug, _ in failures] == ['bad', 'flaky', 'bad']
    assert started == ['bad', 'flaky', 'b', 'c', 'bad', 'flaky']  # each failure tried again after the others
    saved = json.loads(path.read_text())
    assert saved['remaining'] == [] and list(saved['skipped']) == ['bad'] and saved['retried'] == []
    assert 'skipped for this pass' in capsys.readouterr().err


def test_one_at_a_time_also_goes_on_after_a_failure(tmp_path, monkeypatch, capsys):
    import json
    path, started = tmp_path / 'batch.json', []

    class App:
        def __init__(self, home):
            self.home = tmp_path

        def read(self, path):
            return [{'slug': 'bad'}, {'slug': 'b'}]

    def run_project(app, slug):
        started.append(slug)
        if slug == 'bad':
            raise RuntimeError('This project is not in the catalog.')

    monkeypatch.setattr(batch, 'App', App)
    monkeypatch.setattr(batch, 'run_project', run_project)
    monkeypatch.setattr('sys.argv', ['autopilot_all.py', '--home', str(tmp_path), '--progress-file', str(path)])
    assert batch.main() == 0
    assert started == ['bad', 'b', 'bad']
    assert json.loads(path.read_text())['skipped'] == {'bad': 'This project is not in the catalog.'}
    assert '1 skipped after failing twice' in capsys.readouterr().err


def test_a_stop_from_another_thread_stops_the_autopilot_this_started():
    import threading
    calls = []
    stop = threading.Event()

    class App:
        def request(self, path, body=None):
            calls.append(body)
            if body is None and len(calls) > 1:
                stop.set()
            return {'autopilot': {'state': 'running', 'started_at': len(calls)} if body or len(calls) > 1 else None}

    try:
        batch.run_project(App(), 'game', 0, label='game:', stop=stop)
        raise AssertionError('the stop was not heard')
    except KeyboardInterrupt:
        pass
    assert calls[-1] == {'slug': 'game', 'action': 'stop'}


def test_a_pass_adds_up_every_projects_matches_and_keeps_them_across_runs(tmp_path, monkeypatch, capsys):
    import json
    path = tmp_path / 'batch.json'
    results = {'a': {'state': 'done', 'matched': 5, 'twins': 2, 'tried': 10, 'repair_done': 7},
               'b': {'state': 'done', 'matched': 1000, 'tried': 3}}

    class App:
        def __init__(self, home):
            self.home = tmp_path

        def read(self, path):
            return [{'slug': 'a'}, {'slug': 'b'}]

    def run_project(app, slug):
        if slug == 'b' and not ran:
            ran.append(slug)
            raise KeyboardInterrupt  # stopped after the first project, then run again
        return results[slug]

    ran = []
    monkeypatch.setattr(batch, 'App', App)
    monkeypatch.setattr(batch, 'run_project', run_project)
    monkeypatch.setattr('sys.argv', ['autopilot_all.py', '--home', str(tmp_path), '--progress-file', str(path)])
    assert batch.main() == 130
    assert 'So far this pass. Totals for 1 project: 5 matched, 2 from reused C' in capsys.readouterr().err
    assert batch.main() == 0
    out = capsys.readouterr().out
    assert ('Totals for 2 projects: 1,005 matched, 2 from reused C, 13 drafts tried, 7 saved C repairs checked.'
            in out)
    assert json.loads(path.read_text())['totals']['matched'] == 1005
    assert batch.main() == 0  # the next pass starts its totals afresh
    assert json.loads(path.read_text())['totals']['projects'] == 2


def test_durations_read_as_people_say_them():
    assert [batch.took(s) for s in (45, 723, 11100, 187200)] == ['45 s', '12 min 3 s', '3 h 5 min', '2 d 4 h']


def test_the_end_says_how_long_the_run_and_the_pass_took(tmp_path, monkeypatch, capsys):
    import json
    path, clock = tmp_path / 'batch.json', [0.0]

    class App:
        def __init__(self, home):
            self.home = tmp_path

        def read(self, path):
            return [{'slug': 'a'}, {'slug': 'b'}]

    def run_project(app, slug):
        clock[0] += 600
        if slug == 'b' and not stopped:
            stopped.append(slug)
            raise KeyboardInterrupt
        return {'state': 'done', 'matched': 1}

    stopped = []
    monkeypatch.setattr(batch, 'App', App)
    monkeypatch.setattr(batch, 'run_project', run_project)
    monkeypatch.setattr(batch.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr('sys.argv', ['autopilot_all.py', '--home', str(tmp_path), '--progress-file', str(path)])
    assert batch.main() == 130
    assert 'This run took 20 min 0 s.' in capsys.readouterr().err
    assert batch.main() == 0
    assert 'This run took 10 min 0 s. The pass took 30 min 0 s over 2 runs.' in capsys.readouterr().out
    assert json.loads(path.read_text())['runs'] == 2


def test_a_second_batch_on_the_same_progress_file_exits(tmp_path, monkeypatch, capsys):
    path = tmp_path / 'batch.json'
    held = batch.one_at_a_time(path)
    monkeypatch.setattr(batch, 'App', lambda home: type('A', (), {'home': tmp_path})())
    monkeypatch.setattr('sys.argv', ['autopilot_all.py', '--home', str(tmp_path), '--progress-file', str(path)])
    assert batch.main() == 0
    assert 'already running' in capsys.readouterr().err
    held.close()
    assert batch.one_at_a_time(path) is not None
