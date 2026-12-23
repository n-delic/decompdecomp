"""Pausing the background permuter (Settings): the searches the app starts itself stop and wait, the ones the user
started keep running, and resuming starts the waiting ones again."""
from types import SimpleNamespace

from decompnet.app.permute import Permuter
from decompnet.app.permuter_worker import PermuterWorker


def worker():
    net = SimpleNamespace(links={})
    w = PermuterWorker(net)
    w.started, w.stopped = [], []
    w._use_rust_in_app = lambda slug: False
    w._ensure = lambda: None
    w._process = SimpleNamespace(poll=lambda: None)  # a running child, so stop is sent
    w._send = lambda kind, **kw: (w.started if kind == "start" else w.stopped).append(kw["slug"])
    return w


def test_pause_stops_automatic_searches_and_keeps_the_users(monkeypatch):
    w = worker()
    w.start("auto-game", automatic=True)
    w.start("my-game")  # the user's
    assert set(w.started) == {"auto-game", "my-game"}
    w.set_background_paused(True)
    assert w.stopped == ["auto-game"] and "my-game" in w._running and "auto-game" not in w._running
    assert w.start("other", automatic=True) is None and "other" in w._held  # the app can't start one now
    assert w.start("explicit-new") is not None  # the user still can
    w.started.clear()
    w.set_background_paused(False)
    assert sorted(w.started) == ["auto-game", "other"]  # waiting ones start again, once
    assert not w._held


def test_the_in_app_permuter_ignores_automatic_starts_while_paused():
    permuter = Permuter(SimpleNamespace(links={}))
    permuter.set_background_paused(True)
    assert permuter.start("game", automatic=True) is None and "game" not in permuter.jobs
