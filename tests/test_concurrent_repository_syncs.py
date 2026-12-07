"""Automatic build syncs run beside each other and beside other projects' pushes, off the scheduling loop."""
import json
import threading
from collections import defaultdict
from types import SimpleNamespace

import pytest

from decompnet.app import auto_push, auto_repository_sync, purpose_work, repository_operations, saves
from decompnet.network import NetworkError

WAIT = 10  # only a failing test waits this long


class Stop(threading.Event):
    """The loop's pause between passes, without the wait."""

    def wait(self, timeout=None):
        return super().wait(min(timeout, .01))


class Loop:
    """The real loop over made-up projects. A sync or push runs until released, checking for Stop as real ones do."""

    def __init__(self, monkeypatch):
        self.rows, self.due, self.due_again = [], set(), set()
        self.folders = {}
        self.changed = threading.Condition()
        self.passes = 0
        self.running, self.most = set(), 0
        self.syncs, self.pushes, self.paused = [], [], []
        self.release = defaultdict(threading.Event)
        self.ended = {}
        self.auto = saves.Autosave(SimpleNamespace())
        self.auto.stop = Stop()
        monkeypatch.setattr(self.auto, '_loop', lambda: None)
        monkeypatch.setattr(self.auto, '_projects', self.projects)
        monkeypatch.setattr(auto_repository_sync, 'due', lambda net, slug: self.folders.get(slug, '/repo/' + slug) if slug in self.due else None)
        monkeypatch.setattr(auto_repository_sync, 'process', self.sync)
        monkeypatch.setattr(auto_repository_sync, 'pause', lambda net, slug: self.pause(slug))
        monkeypatch.setattr(auto_push, 'process', self.push)

    def add(self, *slugs, push=True, sync=True):
        self.rows += [{'slug': slug, 'config': json.dumps({'auto_commit_matches': sync, 'auto_push': {'enabled': push}})}
                      for slug in slugs]
        self.due |= set(slugs) if sync else set()

    def projects(self, *, active_only=False):
        with self.changed:
            self.passes += 1
            self.changed.notify_all()
        return list(self.rows)

    def sync(self, net, slug, log, check):
        with self.changed:
            self.syncs.append(slug)
            self.running.add(slug)
            self.most = max(self.most, len(self.running))
            self.changed.notify_all()
        try:
            while not self.release[slug].wait(.01):
                check()
            self.ended[slug] = 'finished'
        except BaseException as error:
            self.ended[slug] = error
            raise
        finally:
            with self.changed:
                if slug not in self.due_again:
                    self.due.discard(slug)
                self.release[slug].clear()
                self.running.discard(slug)
                self.changed.notify_all()

    def push(self, net, slug, log, check):
        with self.changed:
            self.pushes.append((slug, slug in self.running))
            self.changed.notify_all()

    def pause(self, slug):
        self.paused.append(slug)
        self.due.discard(slug)

    def until(self, condition):
        with self.changed:
            assert self.changed.wait_for(condition, WAIT)

    def more_passes(self, count=3):
        """Whole passes of the loop over every project."""
        with self.changed:
            last = self.passes + count + 1
            assert self.changed.wait_for(lambda: self.passes >= last, WAIT)


@pytest.fixture
def loop(monkeypatch):
    loop = Loop(monkeypatch)
    yield loop
    loop.auto.close()
    if loop.auto.thread is not None:
        loop.auto.push_thread.join(WAIT)
        assert not loop.auto.push_thread.is_alive()
        assert not loop.auto.git_work and not loop.auto.syncing


def test_two_projects_syncs_overlap_and_each_runs_once(loop):
    loop.add('a', 'b')
    loop.auto.start()
    loop.until(lambda: loop.running == {'a', 'b'})
    loop.more_passes()
    assert sorted(loop.syncs) == ['a', 'b']


def test_another_project_pushes_during_a_long_sync_and_the_synced_one_only_after_it(loop):
    loop.add('a')
    loop.add('b', sync=False)
    loop.auto.start()
    loop.until(lambda: loop.running == {'a'} and ('b', False) in loop.pushes)
    loop.due.discard('a')  # (as while a new match waits to be committed: only its running sync holds its push back)
    loop.more_passes()
    assert 'a' not in dict(loop.pushes)
    loop.release['a'].set()
    loop.until(lambda: 'a' in dict(loop.pushes))
    assert ('a', True) not in loop.pushes and loop.ended['a'] == 'finished'


def test_syncs_are_capped_and_a_waiting_project_still_pushes(loop):
    slugs = [f'game{n}' for n in range(saves.MAX_AUTO_SYNCS + 1)]
    loop.add(*slugs)
    loop.auto.start()
    loop.until(lambda: len(loop.running) == saves.MAX_AUTO_SYNCS)
    waiting, = set(slugs) - loop.running
    loop.until(lambda: waiting in dict(loop.pushes))
    loop.more_passes()
    assert waiting not in loop.syncs and len(loop.syncs) == saves.MAX_AUTO_SYNCS
    loop.release[loop.syncs[0]].set()
    loop.until(lambda: waiting in loop.running)
    assert loop.most == saves.MAX_AUTO_SYNCS


def test_projects_sharing_a_checkout_leave_a_slot_for_another_repository(loop):
    loop.add('a', 'b', 'c', push=False)
    loop.folders = {'a': '/repo/shared', 'b': '/repo/../repo/shared'}
    loop.auto.start()
    loop.until(lambda: loop.running == {'a', 'c'})
    loop.more_passes()
    loop.release['a'].set()
    loop.until(lambda: loop.running == {'b', 'c'})


def test_a_freed_slot_goes_to_the_least_recently_synced_project(loop, monkeypatch):
    monkeypatch.setattr(saves, 'MAX_AUTO_SYNCS', 1)
    loop.add('a', 'b', push=False)
    loop.due_again = {'a', 'b'}  # (as soon as it ends, and `a` is first in the list)
    loop.auto.start()
    for number, slug in enumerate(('a', 'b', 'a', 'b'), 1):
        loop.until(lambda number=number: len(loop.syncs) == number)
        assert loop.syncs[-1] == slug
        loop.release[slug].set()


def test_a_push_waiting_for_a_busy_repository_holds_up_no_other_project(loop, tmp_path, monkeypatch):
    queued = threading.Event()

    def push(net, slug, log, check):
        if slug == 'a':
            def waiting():
                check()
                queued.set()
            with repository_operations.push(tmp_path, slug, log, waiting):
                pass
        loop.push(net, slug, log, check)

    monkeypatch.setattr(auto_push, 'process', push)
    loop.add('a', 'b', sync=False)
    with repository_operations.operation(tmp_path, 'by hand', 'Syncing saved progress', lambda line: None):
        loop.auto.start()
        assert queued.wait(WAIT)
        loop.until(lambda: 'b' in dict(loop.pushes))
        assert 'a' not in dict(loop.pushes)
    loop.until(lambda: 'a' in dict(loop.pushes))


def test_a_project_synced_by_hand_gets_no_automatic_sync_or_push_until_it_ends(loop):
    loop.add('a')
    loop.add('b', sync=False)
    with auto_repository_sync._run('a'):
        loop.auto.start()
        loop.until(lambda: ('b', False) in loop.pushes)
        loop.more_passes()
        assert not loop.syncs and 'a' not in dict(loop.pushes)
    loop.until(lambda: loop.running == {'a'})


def test_stop_pauses_only_that_projects_sync(loop, caplog):
    loop.add('a', 'b', push=False)
    loop.auto.start()
    loop.until(lambda: loop.running == {'a', 'b'})
    tasks = {task['project']: task for task in purpose_work.snapshot()
             if task['title'] == 'Automatic repository sync'}
    assert set(tasks) == {'a', 'b'} and 'Stop pauses the build sync' in tasks['a']['detail']
    purpose_work.stop(tasks['a']['key'])
    loop.until(lambda: loop.running == {'b'})
    assert loop.paused == ['a'] and isinstance(loop.ended['a'], NetworkError)
    loop.more_passes()
    assert sorted(loop.syncs) == ['a', 'b'] and 'b' not in loop.ended
    assert any('Automatic repository sync failed for a' in record.getMessage() and record.exc_info
               for record in caplog.records)


def test_close_returns_at_once_and_ends_every_sync(loop, caplog):
    loop.add('a', 'b')
    loop.auto.start()
    loop.until(lambda: loop.running == {'a', 'b'})
    pools = list(loop.auto.git_work.values())
    loop.auto.close()
    loop.auto.push_thread.join(WAIT)
    assert not loop.auto.push_thread.is_alive()
    # The scheduling thread ended, so the syncs' threads have too.
    assert not loop.running and not loop.auto.git_work and not any(pool._runners for pool in pools)
    assert all(isinstance(error, saves._AutosavePaused) for error in loop.ended.values()) and len(loop.ended) == 2
    assert not loop.paused and not caplog.records


def test_a_failed_sync_is_logged_and_frees_its_slot(loop, monkeypatch, caplog):
    monkeypatch.setattr(saves, 'MAX_AUTO_SYNCS', 1)

    def sync(net, slug, log, check):
        if slug == 'a':
            loop.due.discard('a')
            raise OSError('disk full')
        loop.sync(net, slug, log, check)

    monkeypatch.setattr(auto_repository_sync, 'process', sync)
    loop.add('a', 'b', push=False)
    loop.auto.start()
    loop.until(lambda: loop.running == {'b'})
    assert any('failed for a' in record.getMessage() and record.exc_info for record in caplog.records)
