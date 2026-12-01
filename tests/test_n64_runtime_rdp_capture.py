"""Captured graphics tasks are replayed in bounded subprocesses."""
from types import SimpleNamespace

from decompnet.consoles.n64 import runtime_rdp_capture


def test_replay_collects_only_successful_bounded_captures(tmp_path, monkeypatch):
    path = tmp_path/'scene.ram'
    path.write_bytes(b'captured RAM')
    (tmp_path/'scene.ram.task').write_bytes(bytes(64))
    monkeypatch.setattr(runtime_rdp_capture.shutil, 'which', lambda _: '/test/cc')
    monkeypatch.setattr(runtime_rdp_capture.frame_compare, 'with_task', lambda p, w: (p, 0x80000000))
    calls = []
    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        if 'env' in kwargs:
            out = __import__('pathlib').Path(kwargs['env']['PORT_RDPDUMP'])
            (out/'000001.cmds').write_bytes(b'RDP')
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(runtime_rdp_capture.subprocess, 'run', run)
    monkeypatch.setattr(runtime_rdp_capture.limits, 'capped', lambda argv: argv)
    assert runtime_rdp_capture.capture([path, tmp_path/'missing'], tmp_path/'work') == [(b'captured RAM', b'RDP')]
    assert [call[1]['timeout'] for call in calls] == [60, 30]


def test_replay_without_compiler_is_optional(tmp_path, monkeypatch):
    monkeypatch.setattr(runtime_rdp_capture.shutil, 'which', lambda _: None)
    logs = []
    assert runtime_rdp_capture.capture([], tmp_path/'work', log=logs.append) == []
    assert any('compiler' in message for message in logs)


def test_replay_does_not_reuse_a_previous_command_dump(tmp_path, monkeypatch):
    path = tmp_path/'scene.ram'
    path.write_bytes(b'captured RAM')
    (tmp_path/'scene.ram.task').write_bytes(bytes(64))
    old = tmp_path/'work'/'capture-0'/'000001.cmds'
    old.parent.mkdir(parents=True)
    old.write_bytes(b'stale commands')
    monkeypatch.setattr(runtime_rdp_capture.shutil, 'which', lambda _: '/test/cc')
    monkeypatch.setattr(runtime_rdp_capture.frame_compare, 'with_task', lambda p, w: (p, 0x80000000))
    monkeypatch.setattr(runtime_rdp_capture.subprocess, 'run', lambda *a, **kw: SimpleNamespace(returncode=0))
    monkeypatch.setattr(runtime_rdp_capture.limits, 'capped', lambda argv: argv)
    assert runtime_rdp_capture.capture([path], tmp_path/'work') == []
    assert not old.exists()
