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
