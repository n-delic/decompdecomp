"""One-click cloud setup (app/cloud_setup.py), with gcloud stubbed: it never runs a real command here."""
import threading

import pytest

from decompnet.app import cloud_setup
from decompnet.network import NetworkError


class Log:
    def __init__(self):
        self.cancel_event = threading.Event()
        self.lines = []

    def __call__(self, line):
        self.lines.append(line)

    def progress(self, value):
        pass

    def check_cancel(self):
        if self.cancel_event.is_set():
            raise RuntimeError("Cancelled")


class Net:
    def __init__(self, path):
        self.workspace = str(path)


def stub(monkeypatch, answers):
    calls = []

    def run(log, args, what, quiet=False, check=True):
        calls.append(args)
        for prefix, answer in answers.items():
            if " ".join(args).startswith(prefix):
                return answer
        return ""
    monkeypatch.setattr(cloud_setup, "_run", run)
    return calls


def test_setup_makes_project_builds_deploys_and_saves(monkeypatch, tmp_path):
    from decompnet.app import cloud_offload
    calls = stub(monkeypatch, {"auth list": "me@example.com", "billing accounts list": "billingAccounts/AAA-BBB",
                               "run services describe": "https://w.run.app"})
    monkeypatch.setattr(cloud_setup, "_proprietary", lambda: "")
    saved = {}
    monkeypatch.setattr(cloud_offload, "save_settings", lambda net, url, token, parallel: saved.update(url=url, token=token))
    monkeypatch.setattr(cloud_offload.Client, "health", lambda self: {"toolchains": ["a"]})
    net = Net(tmp_path)
    result = cloud_setup.run(net, Log())
    assert saved["url"] == "https://w.run.app" and len(saved["token"]) > 30
    verbs = [" ".join(c[:2]) for c in calls]
    assert "projects create" in verbs and "builds submit" in verbs and "run deploy" in verbs
    assert result["project"].startswith("decompdecomp-offload-")
    # the token never reaches the log
    assert not any(saved["token"] in line for line in Log().lines)
    # a second setup reuses the project instead of making another
    calls.clear()
    stub_calls = stub(monkeypatch, {"auth list": "me@example.com", "projects describe": result["project"],
                                    "run services describe": "https://w.run.app"})
    cloud_setup.run(net, Log())
    assert not any(c[:2] == ["projects", "create"] for c in stub_calls)


def test_setup_without_billing_says_what_to_do(monkeypatch, tmp_path):
    stub(monkeypatch, {"auth list": "me@example.com"})
    with pytest.raises(NetworkError, match="billing"):
        cloud_setup.run(Net(tmp_path), Log())


def test_missing_gcloud_says_how_to_install(monkeypatch):
    monkeypatch.setattr(cloud_setup.shutil, "which", lambda name: None)
    monkeypatch.setattr(cloud_setup, "GCLOUD_PLACES", ())
    with pytest.raises(NetworkError, match="Install the Google Cloud CLI"):
        cloud_setup.gcloud()


def test_spot_setup_makes_the_vm_and_prepare_starts_it(monkeypatch, tmp_path):
    from decompnet.app import cloud_offload
    calls = stub(monkeypatch, {"auth list": "me@example.com", "billing accounts list": "billingAccounts/AAA",
                               "compute instances describe": "TERMINATED"})
    monkeypatch.setattr(cloud_setup, "_proprietary", lambda: "")
    monkeypatch.setattr(cloud_setup, "_spot", lambda net, log, project, image, source, token: "http://127.0.0.1:18080")
    saved = {}
    monkeypatch.setattr(cloud_offload, "save_settings", lambda net, url, token, parallel: saved.update(url=url, parallel=parallel))
    monkeypatch.setattr(cloud_offload, "settings", lambda net: {"url": saved["url"], "token": "t", "parallel": 4})
    monkeypatch.setattr(cloud_offload.Client, "health", lambda self: {"version": "x"})

    class Tunnel:
        def poll(self):
            return None
    opened = []
    monkeypatch.setattr(cloud_setup.subprocess, "Popen", lambda *a, **k: opened.append(a) or Tunnel())
    monkeypatch.setattr(cloud_setup, "gcloud", lambda: "gcloud")
    net = Net(tmp_path)
    cloud_setup.run(net, Log(), "spot")
    assert saved == {"url": "http://127.0.0.1:18080", "parallel": cloud_setup.SPOT_PARALLEL}
    assert cloud_setup.target(net) == "spot"
    assert not any(c[:2] == ["run", "deploy"] for c in calls)
    assert any(c[:3] == ["compute", "instances", "start"] for c in calls)  # a stopped VM is started before use
    assert opened and "-L" in opened[0][0]


def test_prepare_does_nothing_for_cloud_run(monkeypatch, tmp_path):
    calls = stub(monkeypatch, {})
    cloud_setup.prepare(Net(tmp_path), Log())
    assert calls == []


def test_failed_lookup_answers_nothing(monkeypatch):
    """A describe of a missing VM prints its error on stderr; that text must not read as the VM's name, or the spot
    setup updates a VM that isn't there instead of creating it."""
    import sys
    script = "import sys; print(\"ERROR: The resource 'decomp-offload' was not found\", file=sys.stderr); sys.exit(1)"
    monkeypatch.setattr(cloud_setup, "gcloud", lambda: sys.executable)
    log = Log()
    assert cloud_setup._run(log, ["-c", script], "find the VM", quiet=True, check=False) == ""
    with pytest.raises(NetworkError, match="was not found"):
        cloud_setup._run(log, ["-c", script], "find the VM", quiet=True)
