"""Background work waits out another task's build of shared metadata (ReadPending) instead of failing.

Error reports: the automatic Git push, the brief warm-up, a deep search's twin rejudge, the autopilot's twin index,
the local library's snapshot and the deep pass's SDK look each logged ReadPending as a failure."""
import logging
import threading
from types import SimpleNamespace

import pytest

from decompnet import read_cache
from decompnet.app import saves
from decompnet.app.engine.briefs import BriefMixin
from decompnet.app.twins import Twins
from decompnet.read_cache import ReadPending


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(read_cache, 'PATIENT_PAUSE', 0)


def pending_then(value, misses=1):
    calls = []
    def read(*args):
        calls.append(1)
        if len(calls) <= misses:
            raise ReadPending('Synthetic metadata is in flight')
        return value
    read.calls = calls
    return read


def test_deep_peers_wait_for_the_prints():
    twins = Twins.__new__(Twins)
    twins.prints = pending_then({})
    assert twins._deep_peers({'id': 1}, {'id': 7}) == []
    assert len(twins.prints.calls) == 2


def test_an_improved_twin_rejudge_is_skipped_while_prints_stay_pending():
    twins = Twins.__new__(Twins)
    twins.net = SimpleNamespace(is_rom=lambda proj: True)
    twins.prints = pending_then({}, misses=99)
    assert twins.try_improved_deep_twin(None, {'id': 1}, {'status': 'open', 'best_score': 5}) == 'skip'


class Briefs(BriefMixin):
    def __init__(self, twin_prints):
        self._warmed, self._warming = {}, {}
        self.twins = SimpleNamespace(prints=twin_prints)
        for name in ('xrefs', 'classes', 'structs', '_rom_ops', 'compiler_map'):
            setattr(self, name, lambda proj: None)

    def is_rom(self, proj):
        return True

    def _layout_key(self, proj):
        return (1,)


def test_warm_briefs_waits_for_the_prints_without_logging_a_failure(caplog):
    briefs = Briefs(pending_then({}))
    with caplog.at_level(logging.ERROR):
        briefs.warm_briefs({'id': 3})
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert briefs._warmed == {3: (1,)}


def test_warm_briefs_still_pending_is_warmed_again_later(caplog):
    briefs = Briefs(pending_then({}, misses=99))
    with caplog.at_level(logging.ERROR):
        briefs.warm_briefs({'id': 3})
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert briefs._warmed == {}


def test_automatic_push_waits_out_a_pending_project_list(caplog):
    autosave = saves.Autosave.__new__(saves.Autosave)
    stop = threading.Event()
    autosave.stop = SimpleNamespace(is_set=stop.is_set, wait=lambda seconds: stop.set())  # one round
    autosave.lock = threading.Lock()
    autosave.git_work = {}
    def projects(**kwargs):
        raise ReadPending('Synthetic metadata is in flight')
    autosave._projects = projects
    with caplog.at_level(logging.ERROR):
        autosave._push_loop()
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_a_deep_donor_waits_for_the_prints():
    twins = Twins.__new__(Twins)
    twins.net = SimpleNamespace(is_rom=lambda proj: False)
    twins.prints = pending_then({})
    assert twins.deep_donor({'id': 1, 'slug': 'game'}, {'id': 7, 'status': 'open'}) is None
    assert len(twins.prints.calls) == 2


@pytest.mark.parametrize('misses', [1, 99])
@pytest.mark.parametrize('native', [False, True])
def test_partial_reuse_waits_for_a_donors_prints_or_leaves_it_for_later(monkeypatch, caplog, native, misses):
    from decompnet.app import native_reuse_judge, partial_reuse
    store = SimpleNamespace(all=lambda *a: [{'id': 5, 'best_score': 1, 'n_insns': 9}], one=lambda *a: None)
    net = SimpleNamespace(links={}, fork_slug=lambda slug: None, project_store=lambda pid: store,
                          local_agent=lambda name: (None, None))
    prints = pending_then({}, misses)
    monkeypatch.setattr(partial_reuse, 'machine', lambda net, proj: ('mips', True))
    monkeypatch.setattr(native_reuse_judge, 'enabled', lambda: native)
    monkeypatch.setattr(native_reuse_judge, 'eligible_project', lambda net, proj: True)
    with caplog.at_level(logging.ERROR):
        partial_reuse.run(SimpleNamespace(net=net, prints=prints), {'id': 1, 'slug': 'a'}, {'key': [3]}, {},
                          projects=[{'id': 2, 'slug': 'b'}])
    assert len(prints.calls) == min(misses + 1, read_cache.PATIENT_ATTEMPTS)
    assert not caplog.records
