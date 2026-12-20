"""`rust-deep-lanes` processes are named for their owner and list their projects in Background work (app/lane_status.py)."""
import io
import os
import threading
from types import SimpleNamespace as NS

from decompnet.app import lane_status, rust_permuter
from decompnet.app.support import Jobs
from decompnet.app.work_monitor import Monitor


def test_owner_comes_from_the_process_name():
    assert lane_status.owner('/venv/bin/py-tools') == 'tools'
    assert lane_status.owner('/venv/bin/py-permuter-worker') == 'permuter-worker'
    assert lane_status.owner('/venv/bin/python3.12') == 'app'
    assert lane_status.owner('/venv/bin/py-') == 'app'


def test_snapshot_lists_live_searches_and_drops_dead_processes(tmp_path):
    place = tmp_path / '.decomp' / 'lanes'
    lane_status.write(place, os.getpid(), 'tools', [{'project': 'game-a', 'function': 'func_1'},
                                                    {'project': 'game-a', 'function': 'func_2'},
                                                    {'project': 'game-b', 'function': 'func_3'}])
    lane_status.write(place, 2**22 + 12345, 'app', [{'project': 'gone', 'function': 'f'}])  # (no such pid)
    found = lane_status.snapshot(place)
    assert found == [{'pid': os.getpid(), 'owner': 'tools', 'owner_pid': os.getpid(),
                      'projects': {'game-a': ['func_1', 'func_2'], 'game-b': ['func_3']}}]
    assert not (place / f'{2**22 + 12345}.json').exists()
    lane_status.write(place, os.getpid(), 'tools', [])
    assert lane_status.snapshot(place) == []  # (idle: nothing to list)
    lane_status.remove(place, os.getpid())
    assert not list(place.glob('*.json'))


def test_folder_is_beside_the_central_database(tmp_path):
    assert lane_status.folder(NS(store=NS(path=str(tmp_path / '.decomp' / 'decomp.db')))) == tmp_path / '.decomp' / 'lanes'
    assert lane_status.folder(NS()) is None


class _Process:
    pid = 424242

    def __init__(self):
        self.stdin = io.StringIO()
        self.stdout = iter(())
        self.stderr = iter(())

    def poll(self):
        return None

    def wait(self, timeout=None):
        return 0


def test_lane_server_is_named_for_its_owner_and_publishes_its_turns(monkeypatch, tmp_path):
    started = []

    def popen(argv, **options):
        started.append(argv)
        return _Process()
    monkeypatch.setattr(rust_permuter.subprocess, 'Popen', popen)
    monkeypatch.setattr(rust_permuter.lane_status, 'owner', lambda: 'permuter-worker')
    monkeypatch.setattr(rust_permuter.process_names, 'rust', lambda exe, kind, slug=None: f'rust-{kind}-{slug}')
    monkeypatch.setattr(rust_permuter.error_reports, 'rust_stopped', lambda *a: None)
    written = []
    monkeypatch.setattr(rust_permuter.lane_status, 'write', lambda place, pid, who, searches: written.append((place, pid, who, searches)))
    server = rust_permuter.LaneServer('/gateway/decomp-mcp-gateway', environment={})
    assert started[0] == ['rust-deep-lanes-permuter-worker', 'deep-lanes']
    server.turn(['--project-db', 'x'], project='game-a', function='func_1', status_folder=tmp_path)
    assert written[-1] == (tmp_path, 424242, 'permuter-worker', [{'project': 'game-a', 'function': 'func_1'}])


def test_background_work_shows_each_lane_project(monkeypatch, tmp_path):
    place = tmp_path / '.decomp' / 'lanes'
    lane_status.write(place, os.getpid(), 'tools', [{'project': 'game-a', 'function': 'func_1'},
                                                    {'project': 'game-b', 'function': 'func_2'}])
    net = NS(store=NS(path=str(tmp_path / '.decomp' / 'decomp.db')), drafter=NS(jobs={}), permuter=NS(jobs={}),
             twins=NS(jobs={}), autopilots={}, rooms={}, links={}, progress=NS(activity={}, activity_lock=threading.Lock()))
    rows = [row for row in Monitor(net, Jobs(), NS(sessions={})).snapshot()['items'] if row['kind'] == 'rust-lanes']
    assert [row['project'] for row in rows] == ['game-a', 'game-b']
    assert f'rust-deep-lanes-tools · pid {os.getpid()} · 1 search: func_1' in rows[0]['detail']
    assert not rows[0]['stoppable']
