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

    def run(log, args, what, quiet=False, check=True, narrate=None):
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


def test_spot_setup_records_the_recipe_and_each_project_gets_its_own_vm(monkeypatch, tmp_path):
    from decompnet.app import cloud_offload
    calls = stub(monkeypatch, {"auth list": "me@example.com", "billing accounts list": "billingAccounts/AAA",
                               "compute instances describe": ""})
    monkeypatch.setattr(cloud_setup, "_proprietary", lambda: "")
    monkeypatch.setattr(cloud_setup, "_source", lambda log: (tmp_path, None, None))
    monkeypatch.setattr(cloud_setup, "_spot", lambda net, log, project, image, source, token: "http://127.0.0.1:18080")
    saved = {}
    monkeypatch.setattr(cloud_offload, "save_settings", lambda net, url, token, parallel: saved.update(url=url, parallel=parallel))
    monkeypatch.setattr(cloud_offload, "settings", lambda net: {"url": saved["url"], "token": "t", "parallel": 4})
    monkeypatch.setattr(cloud_offload.Client, "health", lambda self: {"version": "x"})

    class Tunnel:
        def poll(self):
            return None

        def terminate(self):
            pass
    opened = []
    monkeypatch.setattr(cloud_setup.subprocess, "Popen", lambda *a, **k: opened.append(a) or Tunnel())
    monkeypatch.setattr(cloud_setup, "gcloud", lambda: "gcloud")
    net = Net(tmp_path)
    cloud_setup.run(net, Log(), "spot")
    assert saved == {"url": "http://127.0.0.1:18080", "parallel": cloud_setup.SPOT_PARALLEL}
    assert cloud_setup.target(net) == "spot"
    assert not any(c[:2] == ["run", "deploy"] for c in calls)
    assert not opened  # setup makes no VM: a run does
    cloud_setup._write_state(net, spot_script="#!/bin/sh", spot_image="img:latest")
    first = cloud_setup.prepare(net, Log(), "game-one")
    second = cloud_setup.prepare(net, Log(), "Game Two")
    created = [c[3] for c in calls if c[:3] == ["compute", "instances", "create"]]
    assert created == ["decomp-offload-game-one", "decomp-offload-game-two"]  # one VM per project
    assert first != second and len(opened) == 2  # each its own tunnel and local port
    cloud_setup.finish(net, "game-one")
    assert any("delete" in a[0] and "decomp-offload-game-one" in a[0] for a in opened)  # deleted when its run ends


def test_prepare_does_nothing_for_cloud_run(monkeypatch, tmp_path):
    calls = stub(monkeypatch, {})
    cloud_setup.prepare(Net(tmp_path), Log())
    assert calls == []


def test_setup_skips_the_build_when_the_image_holds_this_commit(monkeypatch, tmp_path):
    from decompnet.app import cloud_offload
    monkeypatch.setattr(cloud_setup, "_proprietary", lambda: "")
    monkeypatch.setattr(cloud_setup, "_source", lambda log: (tmp_path, None, "abc123"))
    monkeypatch.setattr(cloud_offload, "save_settings", lambda *a: None)
    monkeypatch.setattr(cloud_offload.Client, "health", lambda self: {})
    answers = {"auth list": "me", "billing accounts list": "billingAccounts/A", "run services describe": "https://w"}
    net = Net(tmp_path)
    first = stub(monkeypatch, answers)
    cloud_setup.run(net, Log())
    assert any(c[:2] == ["builds", "submit"] for c in first)
    second = stub(monkeypatch, {**answers, "projects describe": cloud_setup._state(net)["project"]})
    cloud_setup.run(net, Log())
    assert not any(c[:2] == ["builds", "submit"] for c in second)
    assert any(c[:2] == ["run", "deploy"] for c in second)
    # unknown commit (uncommitted changes): always builds
    monkeypatch.setattr(cloud_setup, "_source", lambda log: (tmp_path, None, None))
    third = stub(monkeypatch, {**answers, "projects describe": cloud_setup._state(net)["project"]})
    cloud_setup.run(net, Log())
    assert any(c[:2] == ["builds", "submit"] for c in third)


def test_build_narrator_says_what_the_build_is_doing():
    lines, now = [], [0.0]
    narrate = cloud_setup.BuildNarrator(lines.append, every=60, clock=lambda: now[0])
    for raw in ["Created [https://cloudbuild.googleapis.com/v1/projects/p/builds/1].",
                "#12 [repair 2/4] RUN cd /repair && cargo chef cook --release",
                "#12 1.2 Compiling serde v1",
                "#20 [stage-6 5/9] RUN --mount=type=bind,source=src install_free.py",
                "#20 CACHED"]:
        narrate(raw)
    now[0] = 130
    narrate("#12 130.5 Compiling regex v1")
    narrate("#12 DONE 131.0s")
    narrate("#40 pushing layers 3.2s")
    text = "\n".join(lines)
    assert "Compiling the repair library (Rust)…" in text
    assert "Installing the compilers" in text
    assert "Still working:" in text
    assert "Done: Compiling the repair library (Rust) (2 min 11 s)" in text
    assert "Uploading the image" in text
    assert "Compiling serde" not in text  # the raw compiler output stays out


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


def test_setup_keeps_the_registry_small_and_the_deployed_image(monkeypatch, tmp_path):
    from decompnet.app import cloud_offload
    monkeypatch.setattr(cloud_setup, "_proprietary", lambda: "")
    monkeypatch.setattr(cloud_setup, "_source", lambda log: (tmp_path, None, None))
    monkeypatch.setattr(cloud_offload, "save_settings", lambda *a: None)
    monkeypatch.setattr(cloud_offload.Client, "health", lambda self: {})
    calls = stub(monkeypatch, {"auth list": "me", "billing accounts list": "billingAccounts/A",
                               "run services describe": "https://w", "run revisions describe": "r@sha256:abc"})
    cloud_setup.run(Net(tmp_path), Log())
    assert any(c[:3] == ["artifacts", "repositories", "set-cleanup-policies"] for c in calls)
    tag = next(c for c in calls if c[:3] == ["artifacts", "docker", "tags"])
    assert tag[4] == "r@sha256:abc" and tag[5].endswith(":deployed")
    kept = cloud_setup.CLEANUP_POLICY[0]["condition"]["tagPrefixes"]
    assert {"latest", "buildcache", "deployed"} <= set(kept)


def test_build_narrator_reads_lines_of_a_build_with_several_steps():
    lines = []
    narrate = cloud_setup.BuildNarrator(lines.append, every=1e9)
    narrate("Step #1: Reusing the compilers image us-central1-docker.pkg.dev/p/r/w-compilers:c-0123")
    narrate("Step #1: #12 [repair 2/4] RUN cd /repair && cargo chef cook --release")
    text = "\n".join(lines)
    assert "Reused the compilers image" in text and "Compiling the repair library (Rust)" in text


def test_proprietary_families_follow_what_is_installed(monkeypatch):
    """A game built with SN Systems' compiler needs it in the private image, as IDO games need IDO."""
    from decompnet import hosted_judge, toolchains
    from decompnet.app import cloud_setup
    monkeypatch.setattr(toolchains, "registry", lambda: {"ido-7.1": 0, "sn-n64-281": 0, "gcc-2.7.2": 0})
    installed = {"sn-n64-281"}
    monkeypatch.setattr(hosted_judge, "_installed", lambda _t, tid: tid in installed)
    assert cloud_setup._proprietary() == "sn"
    installed.add("ido-7.1")
    assert cloud_setup._proprietary() == "ido,sn"
    installed.clear()
    assert cloud_setup._proprietary() == ""


def test_spot_vm_keeps_scratch_in_memory():
    """A run measured the spot VM's cores 14% busy: the rest waited on the boot disk for the compiles' small files."""
    from pathlib import Path
    script = (Path(__file__).resolve().parents[1] / "packaging" / "offload" / "spot-vm-startup.sh").read_text()
    assert "--tmpfs /tmp" in script and "--tmpfs /data" in script and "--init" in script
    source = (Path(__file__).resolve().parents[1] / "src" / "decompnet" / "app" / "cloud_setup.py").read_text()
    assert "--boot-disk-type=pd-balanced" in source


def test_old_setup_vm_gets_this_copys_script(tmp_path, monkeypatch):
    """A setup from before per-project VMs has no recorded image: the image comes from the old VM, but the start
    script is this copy's, so the in-memory scratch folders reach it without an Update."""
    import json as _json
    meta = {"metadata": {"items": [{"key": "startup-script", "value": "#!/bin/sh old"},
                                   {"key": "offload-image", "value": "img:latest"}]}}
    monkeypatch.setattr(cloud_setup, "_run", lambda *a, **k: _json.dumps(meta))
    script, image = cloud_setup._vm_recipe(Net(tmp_path), lambda *_: None, "proj")
    assert image == "img:latest" and "--tmpfs /data" in script


def _arm_net(tmp_path, compilers):
    net = Net(tmp_path)
    cfg = {"compiler": {"toolchain": compilers[0]},
           "function_compilers": {f"f{i}": {"toolchain": t} for i, t in enumerate(compilers[1:])}}
    import json as _json

    # The real lookup (Network._project, project.settings), not stubs: stubbed accessors that Network doesn't have
    # let the Arm check pass its tests while every real project silently got the x86 VM.
    from decompnet.network import Network
    assert callable(Network._project)
    net._project = lambda slug: {"slug": slug, "config": _json.dumps(cfg)}
    return net


def _create(monkeypatch, tmp_path, compilers, arm_image_built=True):
    from decompnet.app import cloud_offload
    calls = stub(monkeypatch, {"compute instances describe": "",
                               "artifacts docker images describe": "sha256:abc" if arm_image_built else ""})
    monkeypatch.setattr(cloud_offload, "settings", lambda net: {"url": "", "token": "t", "parallel": 4})
    monkeypatch.setattr(cloud_offload.Client, "health", lambda self: {"version": "x"})

    class Tunnel:
        def poll(self):
            return None
    monkeypatch.setattr(cloud_setup.subprocess, "Popen", lambda *a, **k: Tunnel())
    monkeypatch.setattr(cloud_setup, "gcloud", lambda: "gcloud")
    net = _arm_net(tmp_path, compilers)
    cloud_setup._write_state(net, target="spot", project="p", spot_script="#!/bin/sh", spot_image="reg/img:latest")
    cloud_setup.prepare(net, Log(), "game")
    return next(c for c in calls if c[:3] == ["compute", "instances", "create"])


def test_a_project_whose_compilers_all_run_on_arm_gets_an_arm_vm(monkeypatch, tmp_path):
    create = _create(monkeypatch, tmp_path, ["gcc-2.7.2-kmc", "ido-7.1"])
    assert f"--machine-type={cloud_setup.ARM_MACHINE}" in create and "--image-family=cos-arm64-stable" in create
    assert any(a.startswith("--metadata=offload-image=reg/img:arm64,") for a in create)


def test_one_x86_only_compiler_or_no_arm_image_keeps_the_x86_vm(monkeypatch, tmp_path):
    for compilers, built in ((["gcc-2.7.2-kmc", "sn-n64-281"], True), (["ido-7.1"], False)):
        create = _create(monkeypatch, tmp_path, compilers, built)
        assert f"--machine-type={cloud_setup.MACHINE}" in create and "--image-family=cos-stable" in create
        assert any(a.startswith("--metadata=offload-image=reg/img:latest,") for a in create)
