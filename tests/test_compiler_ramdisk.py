"""RAM scratch owns only its own mount, and never replaces a caller's scratch path."""
import logging
import os
import plistlib
import subprocess
from pathlib import Path

import pytest

from decompnet.app import compiler_ramdisk


@pytest.fixture
def workspace(monkeypatch):
    monkeypatch.delenv('DECOMP_COMPILER_TMPDIR', raising=False)
    monkeypatch.setattr(compiler_ramdisk.atexit, 'register', lambda callback: None)
    return compiler_ramdisk.Workspace()


def test_disabled_and_explicit_override(workspace, monkeypatch):
    monkeypatch.setattr(workspace, 'run', lambda *args: pytest.fail('must not create a disk'))
    workspace.start(False, logging.getLogger())
    monkeypatch.setenv('DECOMP_COMPILER_TMPDIR', '/caller/scratch')
    workspace.start(True, logging.getLogger())
    workspace.close()
    assert os.environ['DECOMP_COMPILER_TMPDIR'] == '/caller/scratch'


def test_linux_lifetime(workspace, monkeypatch, tmp_path):
    monkeypatch.setattr(compiler_ramdisk.sys, 'platform', 'linux')
    monkeypatch.setattr(workspace, 'run', lambda *args: b'tmpfs\n')
    def temporary(**kwargs):
        assert kwargs['dir'] == '/dev/shm'
        path = tmp_path / 'scratch'
        path.mkdir()
        return str(path)
    monkeypatch.setattr(compiler_ramdisk.tempfile, 'mkdtemp', temporary)
    workspace.start(True, logging.getLogger())
    path = Path(os.environ['DECOMP_COMPILER_TMPDIR'])
    assert path.is_dir()
    workspace.close()
    workspace.close()
    assert not path.exists()
    assert 'DECOMP_COMPILER_TMPDIR' not in os.environ


@pytest.mark.parametrize('platform', ['linux', 'win32'])
def test_unavailable_reports_fallback(workspace, monkeypatch, platform):
    monkeypatch.setattr(compiler_ramdisk.sys, 'platform', platform)
    monkeypatch.setattr(workspace, 'run', lambda *args: b'ext4')
    workspace.start(True, logging.getLogger())
    assert 'using normal compiler scratch' in workspace.error
    assert 'DECOMP_COMPILER_TMPDIR' not in os.environ


def test_mac_formats_only_verified_device(workspace, monkeypatch):
    monkeypatch.setattr(compiler_ramdisk.sys, 'platform', 'darwin')
    calls = []
    def run(*args):
        calls.append(args)
        if '--help' in args:
            return b''
        if 'attach' in args:
            return plistlib.dumps({'system-entities': [{'dev-entry': '/dev/disk123'}]})
        return plistlib.dumps({'VirtualOrPhysical': 'Physical', 'TotalSize': 1073741824})
    monkeypatch.setattr(workspace, 'run', run)
    workspace.start(True, logging.getLogger())
    assert workspace.error
    assert not any('eraseVolume' in call or 'eject' in call for call in calls)


def test_mac_failed_format_releases_own_device(workspace, monkeypatch):
    monkeypatch.setattr(compiler_ramdisk.sys, 'platform', 'darwin')
    calls = []
    def run(*args):
        calls.append(args)
        if '--help' in args:
            return b''
        if 'attach' in args:
            return plistlib.dumps({'system-entities': [{'dev-entry': '/dev/disk123'}]})
        if 'info' in args:
            return plistlib.dumps({'VirtualOrPhysical': 'Virtual', 'BusProtocol': 'Disk Image', 'TotalSize': 1073741824})
        if 'eraseVolume' in args:
            raise subprocess.CalledProcessError(1, args)
        return b''
    monkeypatch.setattr(workspace, 'run', run)
    workspace.start(True, logging.getLogger())
    assert workspace.error
    assert calls[-1] == ('diskutil', 'eject', '/dev/disk123')
    assert 'DECOMP_COMPILER_TMPDIR' not in os.environ


@pytest.mark.parametrize('legacy', [False, True])
def test_mac_success_and_restart_cleanup(workspace, monkeypatch, legacy):
    monkeypatch.setattr(compiler_ramdisk.sys, 'platform', 'darwin')
    mount = f'/Volumes/decompdecomp-ram-{os.getpid()}'
    calls = []
    monkeypatch.setattr(Path, 'is_dir', lambda self: str(self) == mount)
    monkeypatch.setattr(Path, 'mkdir', lambda self, **kwargs: None)
    def run(*args):
        calls.append(args)
        if '--help' in args:
            if legacy:
                raise subprocess.CalledProcessError(1, args)
            return b''
        if 'attach' in args:
            return plistlib.dumps({'system-entities': [{'dev-entry': '/dev/disk123'}]})
        if 'info' in args:
            return plistlib.dumps({'VirtualOrPhysical': 'Virtual', 'BusProtocol': 'Disk Image',
                                   'TotalSize': 1073741824, 'MountPoint': mount})
        return b''
    monkeypatch.setattr(workspace, 'run', run)
    monkeypatch.setattr(workspace, 'unwatched', lambda path: calls.append(('unwatched', str(path))))
    workspace.start(True, logging.getLogger())
    assert any(call[0] == ('hdiutil' if legacy else 'diskutil') and 'attach' in call and '--help' not in call for call in calls)
    # fseventsd reads no_log only at mount: the marker goes on after formatting, then the volume remounts.
    order = [call[:2] for call in calls if call[1] in ('eraseVolume', mount, 'unmount', 'mount')]
    assert order == [('diskutil', 'eraseVolume'), ('unwatched', mount), ('diskutil', 'unmount'), ('diskutil', 'mount')]
    assert not workspace.error
    assert os.environ['DECOMP_COMPILER_TMPDIR'] == mount + '/compiler'
    workspace.close()
    assert calls[-1] == ('diskutil', 'eject', '/dev/disk123')
    assert 'DECOMP_COMPILER_TMPDIR' not in os.environ


def test_unwatched_marks_journal_and_spotlight(tmp_path):
    (tmp_path / '.fseventsd').mkdir()  # fseventsd makes it on mount; the marker must not need it gone.
    compiler_ramdisk.Workspace.unwatched(tmp_path)
    compiler_ramdisk.Workspace.unwatched(tmp_path)
    assert (tmp_path / '.fseventsd' / 'no_log').is_file()
    assert (tmp_path / '.metadata_never_index').is_file()
