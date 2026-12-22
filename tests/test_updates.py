"""Updates: decompdecomp finds a newer version (a release, or new commits on the branch it was installed from), installs
it with uv and restarts in place. Offline: GitHub's answers are stand-ins."""

import json
import os
import socket
import stat
import sys
import urllib.error
from pathlib import Path

import pytest

from decompnet import __version__
from decompnet.app import build_info, updates


@pytest.fixture(autouse=True)
def data_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "data"))
    monkeypatch.setattr(updates, "info_file", lambda: tmp_path / "data" / "install.json")
    monkeypatch.setattr(build_info, "commit", lambda: "")  # not this checkout's HEAD
    return tmp_path / "data"


def test_install_info_round_trip():
    assert updates.installed()["channel"] == "release"  # nothing recorded: a release install
    updates.record("branch", "cross-platform", "a" * 40)
    cur = updates.installed()
    assert (cur["channel"], cur["branch"], cur["commit"], cur["version"]) == ("branch", "cross-platform", "a" * 40, __version__)
    updates.record("release", "ignored", "ignored")
    assert updates.installed()["branch"] == "" and updates.installed()["commit"] == ""


def test_release_update(monkeypatch):
    monkeypatch.setattr(updates, "_dated_release", lambda cur: None)
    newer = ".".join(str(x + (1 if i == 2 else 0)) for i, x in enumerate(updates.version_key(__version__)[:3]))
    def get(url, timeout=15):
        assert url == "https://raw.githubusercontent.com/RetroReversing/decompdecomp/main/site/public/install.sh"
        return f'#!/bin/sh\nVERSION="{newer}"\n'.encode()
    monkeypatch.setattr(updates, "_get", get)
    found = updates.check()
    assert found["available"] and found["latest"]["version"] == newer and found["error"] is None
    assert found["spec"] == f"decompnet @ https://github.com/RetroReversing/decompdecomp/archive/refs/tags/v{newer}.tar.gz"
    monkeypatch.setattr(updates, "_get", lambda url, timeout=15: f'VERSION="{__version__}"\n'.encode())
    assert not updates.check()["available"]


def test_branch_update(monkeypatch):
    have, head = "1" * 40, "2" * 40
    updates.record("branch", "cross-platform", have)
    answers = {
        "commits/cross-platform": {"sha": head, "commit": {"message": "Newest\n\nbody", "committer": {"date": "2026-10-14"}}},
        f"compare/{have}...{head}": {"status": "ahead", "commits": [{"commit": {"message": "Older one"}},
                                                                   {"commit": {"message": "Newest\n\nbody"}}]},
    }
    monkeypatch.setattr(updates, "_json", lambda url: next(v for k, v in answers.items() if url.endswith(k)))
    monkeypatch.setattr(updates, "_branch_version", lambda repo, sha: "0.10.0")
    found = updates.check()
    assert found["available"] and found["latest"]["commit"] == head and found["notes"] == ["Newest", "Older one"]
    assert found["spec"] == f"decompnet @ https://github.com/RetroReversing/decompdecomp/archive/{head}.tar.gz"

    # installed from a commit newer than the branch (pushed elsewhere): not an "update"
    answers[f"compare/{have}...{head}"] = {"status": "behind", "commits": []}
    assert not updates.check()["available"]

    # a commit GitHub doesn't know (never pushed): the branch's newest is offered
    def unknown(url):
        if "compare" in url:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        return answers["commits/cross-platform"]
    monkeypatch.setattr(updates, "_json", unknown)
    found = updates.check()
    assert found["available"] and found["notes"] == ["Newest"]

    updates.record("branch", "cross-platform", head)
    assert not updates.check()["available"]


def test_offline_check_says_why(monkeypatch):
    def offline(url, timeout=15):
        raise urllib.error.URLError("no network")
    monkeypatch.setattr(updates, "_get", offline)
    found = updates.check()
    assert not found["available"] and "couldn't check" in found["error"]


@pytest.mark.skipif(sys.platform == "win32", reason="a shell script stands in for uv")
def test_install_runs_uv_then_the_new_setup(tmp_path, monkeypatch):
    calls = tmp_path / "calls"
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "decomp").write_text(f'#!/bin/sh\necho "decomp $*" >> "{calls}"\necho "tools ok"\n')
    uv = tmp_path / "uv"
    uv.write_text(f'#!/bin/sh\nif [ "$1 $2" = "tool dir" ]; then echo "{bindir}"; exit 0; fi\n'
                  f'echo "uv $*" >> "{calls}"\necho "Installed 1 executable: decomp"\n')
    for f in (uv, bindir / "decomp"):
        f.chmod(f.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(updates, "uv", lambda: str(uv))
    monkeypatch.setattr(updates.edition, "DEV", False)  # (the tests run from a checkout: a development copy)
    updates.record("branch", "cross-platform", "1" * 40)
    found = {"current": updates.installed(), "available": True, "latest": {"version": "0.10.0", "commit": "2" * 40},
             "spec": "decompnet @ https://github.com/RetroReversing/decompdecomp/archive/" + "2" * 40 + ".tar.gz"}
    said = []
    updates.install(found, log=said.append)
    ran = calls.read_text().splitlines()
    assert ran[0] == f"uv tool install --force --python 3.12 {found['spec']}" and ran[1] == "decomp setup"
    assert any("tools ok" in s for s in said)
    assert json.loads(updates.info_file().read_text())["commit"] == "2" * 40  # the next check starts from here

    (bindir / "decomp").write_text("#!/bin/sh\necho broken >&2\nexit 3\n")
    with pytest.raises(RuntimeError, match="exit code 3"):
        updates.install(found, log=said.append)


def test_windows_update_runs_the_new_exe(tmp_path, monkeypatch):
    import subprocess

    bindir = tmp_path / "Tool bin ü"
    bindir.mkdir()
    executable = bindir / "decomp.exe"
    executable.write_bytes(b"stand-in")
    monkeypatch.setattr(updates.sys, "platform", "win32")
    monkeypatch.setattr(updates, "uv", lambda: "uv.exe")
    monkeypatch.setattr(updates, "can_apply", lambda: (True, ""))
    calls = []
    monkeypatch.setattr(updates, "_stream", lambda argv, log, failure: calls.append(argv))
    monkeypatch.setattr(updates.subprocess, "run", lambda argv, **kwargs: subprocess.CompletedProcess(
        argv, 0, str(bindir), ""))
    found = {"current": updates.installed(), "latest": {"version": "1.0.4"}, "spec": "test-wheel.whl"}
    updates.install(found, log=lambda _: None)
    assert calls[0] == ["uv.exe", "pip", "install", "--python", sys.executable,
                        "--reinstall-package", "decompnet", found["spec"]]
    assert calls[1] == [str(executable), "setup"]
    assert json.loads(updates.info_file().read_text())["version"] == "1.0.4"


def test_restart_keeps_port_and_secret(monkeypatch):
    from decompnet.app import cli

    monkeypatch.setenv("DECOMP_RESTART", json.dumps({"port": 6501, "secret": "abc"}))
    assert cli._restart_state() == {"port": 6501, "secret": "abc"}
    assert "DECOMP_RESTART" not in os.environ  # a later restart (or a child) doesn't inherit it
    monkeypatch.setenv("DECOMP_RESTART", "garbage")
    assert cli._restart_state() is None

    # the port the old process had is taken back exactly, also while connections from before linger
    first = cli._listen(0 + 6502, exact=True)
    port = first.getsockname()[1]
    peer = socket.create_connection(("127.0.0.1", port))
    conn, _ = first.accept()
    conn.close()  # the server side closes first: TIME_WAIT on the server's port
    peer.close()
    first.close()
    again = cli._listen(port, exact=True)
    assert again.getsockname()[1] == port
    again.close()


def test_update_api(tmp_path, monkeypatch):
    from starlette.testclient import TestClient

    from decompnet.app.engine import RomNetwork
    from decompnet.app.server import build

    monkeypatch.setattr(updates, "check", lambda: {"current": updates.installed(), "available": False, "latest": None,
                                                   "notes": [], "link": None, "error": None, "checked": 1e12,
                                                   "can_apply": True, "why_not": ""})
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    net = RomNetwork(home / ".decomp" / "decomp.db", home)
    from decompnet.app import window

    mcp, manager, security, _ = build(net, home / ".decomp", 6498, "sec")
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url="http://127.0.0.1:6498")
    assert client.get("/api/update/checkout").status_code == 401
    assert client.get("/api/update").status_code == 401  # the window's secret, as everywhere
    client.headers["User-Agent"] = f"{window.TOKEN_AGENT}sec"
    monkeypatch.setenv("DECOMP_UPDATES", "on")
    st = client.get("/api/update").json()
    assert st["available"] is False and st["job"]["state"] == "idle"
    r = client.post("/api/update", json={"apply": True}, headers={"X-Decomp": "1"})
    assert r.status_code == 400 and "up to date" in r.json()["error"]
    assert client.post("/api/settings", json={"check_updates": False}, headers={"X-Decomp": "1"}).json()["check_updates"] is False
    assert client.get("/api/update").json()["disabled"] is True
    assert "build" in client.get("/health").json()
    assert client.get('/api/update/checkout').json()['job']['state'] == 'idle'
    assert client.post('/api/update/checkout', json={'path': str(tmp_path/'checkout')}).status_code == 403
    result = client.post('/api/update/checkout', json={'path': ''}, headers={'X-Decomp': '1'})
    assert result.status_code == 400



def test_apply_installs_what_a_fresh_check_finds(monkeypatch):
    """The app's cached check can be minutes old: installing from it recorded an older commit than `decomp update`
    had just found, so the same update was offered again."""
    old, new = {"available": True, "latest": {"commit": "1" * 40}}, {"available": True, "latest": {"commit": "2" * 40}}
    monkeypatch.setattr(updates, "check", lambda: new)
    monkeypatch.setattr(updates, "can_apply", lambda: (True, ""))
    installed = []
    monkeypatch.setattr(updates, "install", lambda found, log=print: installed.append(found))
    up = updates.Updater(lambda: None, 0, "")
    monkeypatch.setattr(updates, "restart", lambda port, secret, window: None)
    up.last = old
    up.apply()
    import threading
    for t in threading.enumerate():  # its install thread must end while restart is still the stand-in
        if t.name == "update":
            t.join(10)
    assert installed == [new]


def test_a_pre_release_comes_before_its_release():
    """An alpha must update to its beta and to the release (comparing only the numbers, 1.0.0-alpha == 1.0.0)."""
    order = ["0.11.5", "1.0.0-alpha", "1.0.0a1", "1.0.0-beta.2", "1.0.0rc1", "1.0.0", "1.0.1", "1.1.0"]
    keys = [updates.version_key(v) for v in order]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    assert updates.version_key("v1.0.0-alpha") == updates.version_key("1.0.0a0")  # a tag and Python's spelling


def test_a_packaged_install_points_at_the_releases(monkeypatch):
    """A .deb or an AppImage isn't a uv tool: installing over it with uv would leave the package behind."""
    monkeypatch.setenv("DECOMP_PACKAGE", "appimage")
    ok, why = updates.can_apply()
    assert not ok and "AppImage" in why and f"github.com/{updates.REPO}/releases" in why


def test_the_windows_setup_can_update_itself(monkeypatch):
    from decompnet.app import edition

    monkeypatch.setenv("DECOMP_PACKAGE", "windows")
    monkeypatch.setattr(edition, "DEV", False)
    monkeypatch.setattr(updates, "uv", lambda: "uv.exe")
    ok, why = updates.can_apply()
    assert ok and not why


def test_a_windows_setup_reinstalls_its_bundle_and_runs_setup(monkeypatch, tmp_path):
    from decompnet.app import edition

    monkeypatch.setenv("DECOMP_PACKAGE", "windows")
    monkeypatch.setattr(updates.sys, "platform", "win32")
    monkeypatch.setattr(edition, "DEV", False)
    monkeypatch.setattr(updates, "uv", lambda: "uv.exe")
    monkeypatch.setattr(updates, "_stream", lambda cmd, _log, _failure: calls.append(cmd))
    monkeypatch.setattr(updates, "info_file", lambda: tmp_path / "update.json")
    calls = []
    found = {"current": {"channel": "release"}, "latest": {"version": "1.2.3"}, "spec": "new-wheel"}

    updates.install(found, log=lambda _line: None)

    assert calls[0][:5] == ["uv.exe", "pip", "install", "--python", updates.sys.executable]
    assert calls[0][5:7] == ["--target", str(Path(updates.sys.executable).resolve().parent.parent / "packages")]
    assert calls[1] == [updates.sys.executable,
                        str(Path(updates.sys.executable).resolve().parent.parent / "decomp-launch.pyw"), "setup"]


def test_an_install_from_main_updates_on_releases_only():
    """Installed from a checkout of main, every commit used to be offered as an update (a website edit too)."""
    updates.record("branch", branch="main", commit="abc123")
    assert updates.installed()["channel"] == "release"
    updates.record("branch", branch="window-fix", commit="abc123")
    assert updates.installed()["channel"] == "branch"


def test_an_update_from_1_0_2_restarts_into_the_new_version_with_a_window(monkeypatch):
    """1.0.2's updater restarts into the new version with `--no-browser --port N` and no word about a window (it had
    a browser tab): the new `decomp` must take those arguments, or the update ends the app, and open its window."""
    import json

    from decompnet.app import cli

    ran = {}
    monkeypatch.setattr(cli, "run", lambda args: ran.update(port=args.port) or 0)
    assert cli.main(["--no-browser", "--port", "6464"]) == 0 and ran == {"port": 6464}
    monkeypatch.setenv("DECOMP_RESTART", json.dumps({"port": 6464, "secret": "s"}))
    restarted = cli._restart_state()
    assert restarted.get("window", True) is True  # how run() reads it: open the window


def test_a_development_copy_never_updates_itself(monkeypatch):
    """A checkout's Settings said updates came from GitHub's releases, and "Update now" would have installed a release
    beside it: a second app. It updates with git; the app says so."""
    from decompnet.app import edition
    monkeypatch.delenv("DECOMP_PACKAGE", raising=False)
    monkeypatch.setattr(edition, "DEV", True)
    ok, why = updates.can_apply()
    assert not ok and "development copy" in why


def test_settings_switch_between_releases_and_a_branch(monkeypatch):
    """Users pointed at a branch for support reported issues from it without saying so; the switch was the command
    line only. Settings switches now: a branch's newest commit, or back to releases (whatever their version), and
    updates follow the new source from then on."""
    head = "3" * 40
    monkeypatch.setattr(updates, "_json", lambda url: {"sha": head, "commit": {"message": "Newest", "committer": {}}}
                        if url.endswith("commits/polish-everywhere") else (_ for _ in ()).throw(
                            urllib.error.HTTPError(url, 404, "Not Found", {}, None)))
    monkeypatch.setattr(updates, "_branch_version", lambda repo, sha: "1.0.6a0")
    found = updates.switch_to("branch", "polish-everywhere")
    assert found["available"] and found["current"]["branch"] == "polish-everywhere"
    assert found["spec"] == f"decompnet @ https://github.com/RetroReversing/decompdecomp/archive/{head}.tar.gz"
    with pytest.raises(ValueError, match="no branch gone-branch on GitHub"):
        updates.switch_to("branch", "gone-branch")
    with pytest.raises(ValueError, match="isn't a branch name"):
        updates.switch_to("branch", "a b")
    updates.record("branch", "polish-everywhere", head)
    monkeypatch.setattr(updates, "_get", lambda url, timeout=15: b'VERSION="0.0.1"\n')  # older than the branch
    back = updates.switch_to("branch", "main")  # main is what releases are made from
    assert back["available"] and back["current"]["channel"] == "release" and back["latest"]["version"] == "0.0.1"
    monkeypatch.setattr(updates, "can_apply", lambda: (True, ""))
    installed = []
    monkeypatch.setattr(updates, "install", lambda found, log=print: installed.append(found["current"]["channel"]))
    monkeypatch.setattr(updates, "restart", lambda port, secret, window: None)
    updates.Updater(lambda: None, 0, "").apply("release")
    import threading
    for t in threading.enumerate():
        if t.name == "update":
            t.join(10)
    assert installed == ["release"]


@pytest.mark.parametrize('value', ['RetroReversing/decompdecomp', 'https://github.com/RetroReversing/decompdecomp.git'])
def test_configuring_a_fork_tracks_explicit_main_and_installs_from_that_repo(monkeypatch, value):
    seen = []
    def branch(target):
        seen.append(target.copy())
        return {'available': True, 'latest': {'commit': 'a'*40},
                'spec': f"decompnet @ https://github.com/{target['repo']}/archive/" + 'a'*40 + '.tar.gz'}
    monkeypatch.setattr(updates, '_check_branch', branch)
    source = updates.configure_source(value, 'main')
    assert source['repo'] == 'RetroReversing/decompdecomp'
    assert updates.installed()['channel'] == 'branch'
    assert updates.installed()['branch'] == 'main'
    assert updates.installed()['track_branch'] is True
    assert 'RetroReversing/decompdecomp/archive/' in updates.check()['spec']
    assert seen[-1]['repo'] == source['repo']


@pytest.mark.parametrize('value', ['https://example.com/a/b', 'https://user:secret@github.com/a/b',
                                  'https://github.com/a/b/tree/main', 'a/b?token=secret', '../repo'])
def test_fork_update_source_rejects_invalid_urls_without_changing_source(value):
    previous = updates.installed()
    with pytest.raises(ValueError, match='GitHub repository URL'):
        updates.configure_source(value)
    assert updates.installed() == previous


def test_unreachable_fork_does_not_replace_working_update_source(monkeypatch):
    previous = updates.installed()
    monkeypatch.setattr(updates, '_check_branch', lambda _: (_ for _ in ()).throw(OSError('offline')))
    with pytest.raises(ValueError, match='not changed'):
        updates.configure_source('another/fork', 'main')
    assert updates.installed() == previous


def test_source_cannot_change_during_installation(monkeypatch):
    updater = updates.Updater(lambda: None, 0, '')
    updater.job['state'] = 'installing'
    monkeypatch.setattr(updates, 'configure_source', lambda *args: pytest.fail('Must not change source'))
    with pytest.raises(ValueError, match='current update'):
        updater.set_source('another/fork', 'main')


def test_fork_revisions_update_in_order_and_accept_python_metadata_spelling():
    order = ['1.0.9-alpha.4', '1.0.9', '1.0.9-rr.1', '1.0.9-rr.2', '1.0.9-rr.10', '1.0.10-alpha.1']
    keys = [updates.version_key(v) for v in order]
    assert keys == sorted(keys) and len(set(keys)) == len(keys)
    assert updates.version_key('v1.0.9-rr.1') == updates.version_key('1.0.9+rr.1')


def test_branch_update_displays_the_fork_release_spelling(monkeypatch):
    monkeypatch.setattr(updates, '_get', lambda *_: b'version = "1.0.9+rr.2"\n')
    assert updates._branch_version('RetroReversing/decompdecomp', 'a' * 40) == '1.0.9-rr.2'


def test_a_restart_builds_an_outdated_repair_library_before_it_stops_anything(monkeypatch):
    # Built behind the new process, a new pin took effect only at the start after that one: two restarts.
    from decompnet.app import native_library
    order = []
    monkeypatch.setattr(updates.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(updates, 'restart', lambda *args, **kwargs: order.append('restart'))
    monkeypatch.setattr(native_library, 'repair_library_outdated', lambda: True)
    monkeypatch.setattr(native_library, 'ensure_repair_library', lambda: order.append('build') or True)
    updater = updates.Updater(lambda: order.append('stop workers'), 1, 'secret')
    updater.job = {'state': 'restarting', 'log': [], 'error': None}
    updater._relaunch(False)
    assert order == ['build', 'stop workers', 'restart']
    assert any('ready' in line for line in updater.job['log'])


def test_a_restart_goes_on_when_the_repair_library_is_current_or_cannot_be_built(monkeypatch):
    from decompnet.app import native_library
    order = []
    monkeypatch.setattr(updates.time, 'sleep', lambda seconds: None)
    monkeypatch.setattr(updates, 'restart', lambda *args, **kwargs: order.append('restart'))
    monkeypatch.setattr(native_library, 'repair_library_outdated', lambda: False)
    monkeypatch.setattr(native_library, 'ensure_repair_library', lambda: pytest.fail('a current library was built again'))
    updater = updates.Updater(lambda: order.append('stop workers'), 1, 'secret')
    updater.job = {'state': 'restarting', 'log': [], 'error': None}
    updater._relaunch(False)

    def broken():
        raise OSError('no cargo')

    monkeypatch.setattr(native_library, 'repair_library_outdated', lambda: True)
    monkeypatch.setattr(native_library, 'ensure_repair_library', broken)
    updater._relaunch(False)
    assert order == ['stop workers', 'restart', 'stop workers', 'restart']
    assert any('could not be built now (no cargo)' in line for line in updater.job['log'])


def test_dated_release_update(monkeypatch):
    """A dated release (v2026-Dec-6th) keeps the code's version number, so it is offered by its commit."""
    head = "3" * 40
    answers = {"releases/latest": {"tag_name": "v2026-Dec-6th"},
               "commits/v2026-Dec-6th": {"sha": head, "commit": {"message": "Snapshot\n\nbody",
                                                                 "committer": {"date": "2026-12-06"}}},
               f"compare/v{__version__}...{head}": {"status": "ahead"}}
    monkeypatch.setattr(updates, "_json", lambda url: next(v for k, v in answers.items() if url.endswith(k)))
    found = updates.check()
    assert found["available"] and found["latest"]["version"] == "v2026-Dec-6th" and found["notes"] == ["Snapshot"]
    assert found["spec"] == "decompnet @ https://github.com/RetroReversing/decompdecomp/archive/refs/tags/v2026-Dec-6th.tar.gz"

    # once installed, install() records its commit: the same release is not offered again
    updates.info_file().parent.mkdir(parents=True, exist_ok=True)
    updates.info_file().write_text(json.dumps({"channel": "release", "commit": head}), encoding="utf-8")
    assert not updates.check()["available"]

    # a version release as the newest falls back to install.sh's version
    answers["releases/latest"] = {"tag_name": f"v{__version__}"}
    monkeypatch.setattr(updates, "_get", lambda url, timeout=15: f'VERSION="{__version__}"\n'.encode())
    assert not updates.check()["available"]


def test_a_build_past_the_dated_release_is_not_offered_it(monkeypatch):
    """A packaged build of main records no install commit: its own stamp says it is already past the release."""
    head, running = "3" * 40, "4" * 40
    answers = {"releases/latest": {"tag_name": "v2026-Dec-6th"},
               "commits/v2026-Dec-6th": {"sha": head, "commit": {"message": "Snapshot"}},
               f"compare/{running}...{head}": {"status": "behind"}}
    monkeypatch.setattr(updates, "_json", lambda url: next(v for k, v in answers.items() if url.endswith(k)))
    monkeypatch.setattr(build_info, "commit", lambda: running)
    assert not updates.check()["available"]

    # an update in place that left the old stamp behind: what it recorded still counts as installed
    updates.info_file().parent.mkdir(parents=True, exist_ok=True)
    updates.info_file().write_text(json.dumps({"channel": "release", "commit": head}), encoding="utf-8")
    assert not updates.check()["available"]


def test_a_cut_off_answer_is_a_failed_check_not_a_dead_watcher(monkeypatch):
    """An error report: http.client.IncompleteRead is no OSError, so it escaped watch_updates and ended its thread."""
    import http.client

    from decompnet.app import updates

    def cut(*_a, **_k):
        raise http.client.IncompleteRead(b"x" * 10, 5)

    monkeypatch.setattr(updates.urllib.request, "urlopen", cut)
    with pytest.raises(OSError):
        updates._get("https://api.github.com/x")
