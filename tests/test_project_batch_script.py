"""Durable project order and reconnection for batch scripts."""
import importlib.util
import json
from pathlib import Path
from urllib.error import URLError

spec = importlib.util.spec_from_file_location('project_batch_test', Path(__file__).resolve().parents[1] / 'tools/project_batch.py')
batch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(batch)


def test_checkpoint_preserves_order_and_resets(tmp_path):
    path = tmp_path / 'progress.json'
    projects = [{'slug': 'a'}, {'slug': 'b'}]
    state = batch.queue(path, projects, None)
    batch.finish_project(path, state)
    state = batch.queue(path, list(reversed(projects)), None)
    assert state['remaining'] == ['b']
    batch.finish_project(path, state)
    assert json.loads(path.read_text())['remaining'] == []
    assert batch.queue(path, projects, None)['remaining'] == ['a', 'b']


def test_reconnect_probes_before_retrying_post(tmp_path, monkeypatch):
    state = tmp_path / '.decomp' / 'server.json'
    state.parent.mkdir()
    state.write_text(json.dumps({'port': 123, 'secret': 'x'}))
    calls = []

    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            pass
        def read(self, *args):
            return b'{}'

    def open_url(request, timeout):
        calls.append((request.full_url, request.get_method()))
        if len(calls) == 1:
            raise URLError('offline')
        return Response()

    monkeypatch.setattr(batch.urllib.request, 'urlopen', open_url)
    monkeypatch.setattr(batch.time, 'sleep', lambda _: None)
    app = batch.App(tmp_path)
    try:
        app.request('/api/cross-game/run', {'slug': 'a'})
    except batch.Reconnected:
        pass
    else:
        raise AssertionError('expected a reconciliation request')
    assert calls == [('http://127.0.0.1:123/api/cross-game/run', 'POST'),
                     ('http://127.0.0.1:123/api/projects?brief=1', 'GET')]


def _serving(home, pid):
    (home / '.decomp').mkdir(parents=True)
    (home / '.decomp' / 'server.json').write_text(json.dumps({'port': 1, 'secret': 'x', 'pid': pid}))
    return home.resolve()


def test_default_home_is_the_one_running_app(tmp_path, monkeypatch):
    """With only a development copy running, the runners used to wait forever on the installed app's home."""
    import os
    monkeypatch.delenv('DECOMP_HOME', raising=False)
    release, dev, stale = tmp_path / 'release', tmp_path / 'dev', tmp_path / 'stale'
    release.mkdir()
    _serving(dev, os.getpid())
    _serving(stale, 2 ** 31 - 2)  # server.json left by an app that has quit
    assert batch.default_home([release, dev, stale]) == dev.resolve()


def test_default_home_asks_when_none_or_several_run(tmp_path, monkeypatch):
    import os

    import pytest
    monkeypatch.delenv('DECOMP_HOME', raising=False)
    with pytest.raises(SystemExit, match='No decompdecomp app is running'):
        batch.default_home([tmp_path / 'none'])
    homes = [_serving(tmp_path / 'a', os.getpid()), _serving(tmp_path / 'b', os.getpid())]
    with pytest.raises(SystemExit, match='Several'):
        batch.default_home(homes)
    monkeypatch.setenv('DECOMP_HOME', str(tmp_path / 'b'))
    assert batch.default_home(homes) == tmp_path / 'b'


def _answers(monkeypatch, tmp_path, script):
    state = tmp_path / '.decomp' / 'server.json'
    state.parent.mkdir(exist_ok=True)
    state.write_text(json.dumps({'port': 123, 'secret': 'x'}))
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, *args):
            return b'{"ok": 1}'

    def open_url(request, timeout):
        calls.append((request.full_url.split(':123')[1], request.get_method()))
        step = script.pop(0)
        if isinstance(step, BaseException):
            raise step
        return Response()

    monkeypatch.setattr(batch.urllib.request, 'urlopen', open_url)
    monkeypatch.setattr(batch.time, 'sleep', lambda _: None)
    return calls


def test_a_slow_answer_is_waited_for_not_reported_as_a_restart(tmp_path, monkeypatch, capsys):
    """A loaded app took 60-120 s to answer: each timeout printed "App disconnected or restarting" and the next
    answer "App reconnected", which made the runner start its project over."""
    calls = _answers(monkeypatch, tmp_path, [TimeoutError(), URLError(TimeoutError()), 'ok'])
    assert batch.App(tmp_path).request('/api/project?slug=a') == {'ok': 1}
    assert calls == [('/api/project?slug=a', 'GET')] * 3
    out = capsys.readouterr().out
    assert 'busy' in out and 'disconnected' not in out and 'reconnected' not in out


def test_a_slow_post_is_not_sent_again(tmp_path, monkeypatch):
    calls = _answers(monkeypatch, tmp_path, [TimeoutError()])
    try:
        batch.App(tmp_path).request('/api/autopilot', {'slug': 'a', 'action': 'start'})
        raise AssertionError('expected the caller to check')
    except batch.Reconnected:
        pass
    assert calls == [('/api/autopilot', 'POST')]
