"""warm_repair.sh: which slot claims count as abandoned, and that a takeover never loses committed work.

A restart left six slots held by agents that no longer existed, so live agents waited for a slot that was free in
all but name. Every test runs against a scratch slots folder and a local repository standing in for decomp-repair.
"""
import os
import shutil
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / ".claude/skills/match-function/scripts/warm_repair.sh"

pytestmark = pytest.mark.skipif(not (shutil.which("git") and shutil.which("bash")), reason="needs git and bash")

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]


@pytest.fixture
def env(tmp_path):
    remote = tmp_path / "remote"
    remote.mkdir()
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(remote)], check=True)
    (remote / "a.txt").write_text("a\n")
    subprocess.run([*GIT, "-C", str(remote), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(remote), "commit", "-qm", "init"], check=True)
    fake = tmp_path / "bin"
    fake.mkdir()
    e = dict(os.environ)
    e.update(
        DECOMP_REPAIR_SLOTS=str(tmp_path / "slots"),
        DECOMP_REPAIR_SLOT_MAX="2",
        DECOMP_REPAIR_REMOTE=str(remote),
        DECOMP_REPAIR_BOOT_EPOCH="1",  # long ago: no claim here predates the boot unless a test says so
        DECOMP_REPAIR_NO_GH="1",
    )
    e.pop("DECOMP_REPAIR_HOLDER_PID", None)
    e["PATH"] = f"{fake}:{e['PATH']}"
    e["FAKE_BIN"] = str(fake)
    return e


def run(env, *args, check=True):
    r = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True)
    if check:
        assert r.returncode == 0, r.stderr
    return r


def test_live_claims_hold_and_a_full_pool_fails(env):
    run(env, "claim", "feat/a")
    run(env, "claim", "feat/b")
    assert "[stale:" not in run(env, "list").stdout
    assert run(env, "claim", "feat/c", check=False).returncode == 1


def test_claim_before_the_last_boot_is_stale(env):
    run(env, "claim", "feat/a")
    env["DECOMP_REPAIR_BOOT_EPOCH"] = str(int(time.time()) + 100)
    assert "[stale: made before the last boot]" in run(env, "list").stdout
    r = run(env, "claim", "feat/new")
    assert r.stdout.strip().endswith("/1/dr")
    assert "taking over slot 1" in r.stderr


def test_claim_older_than_a_day_is_stale(env):
    run(env, "claim", "feat/a")
    claim = Path(env["DECOMP_REPAIR_SLOTS"]) / "1/.claim"
    (claim / "epoch").write_text(str(int(time.time()) - 90000))
    assert "older than a day" in run(env, "list").stdout


def test_dead_holder_pid_is_stale_and_a_live_one_holds(env):
    env["DECOMP_REPAIR_HOLDER_PID"] = str(os.getpid())
    run(env, "claim", "feat/a")
    assert "[stale:" not in run(env, "list").stdout
    dead = subprocess.Popen(["true"])
    dead.wait()
    (Path(env["DECOMP_REPAIR_SLOTS"]) / "1/.claim/pid").write_text(str(dead.pid))
    assert f"holder pid {dead.pid} is gone" in run(env, "list").stdout


def test_merged_pr_makes_a_claim_stale_but_only_if_closed_after_the_claim(env):
    env.pop("DECOMP_REPAIR_NO_GH")
    gh = Path(env["FAKE_BIN"]) / "gh"
    run(env, "claim", "feat/a")
    gh.write_text("#!/bin/sh\necho %d\n" % (int(time.time()) + 10))
    gh.chmod(0o755)
    assert "PR of feat/a is merged or closed" in run(env, "list").stdout
    gh.write_text("#!/bin/sh\necho %d\n" % (int(time.time()) - 5000))  # an older PR of a reused name
    assert "[stale:" not in run(env, "list").stdout
    gh.write_text("#!/bin/sh\nexit 1\n")  # gh failing is skipped silently
    assert "[stale:" not in run(env, "list").stdout


def test_takeover_keeps_unpushed_commits_on_a_backup_branch(env):
    dr = Path(run(env, "claim", "feat/a").stdout.strip())
    (dr / "work.txt").write_text("mine\n")
    subprocess.run([*GIT, "-C", str(dr), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(dr), "commit", "-qm", "work"], check=True)
    env["DECOMP_REPAIR_BOOT_EPOCH"] = str(int(time.time()) + 100)
    r = run(env, "claim", "feat/b")
    assert "kept 1 unpushed commit(s) of feat/a on branch stale/feat/a-" in r.stderr
    branches = subprocess.run(
        [*GIT, "-C", str(dr), "branch", "--list", "stale/*"], capture_output=True, text=True, check=True
    ).stdout
    assert "stale/feat/a-" in branches
    assert not (dr / "work.txt").exists()


def test_takeover_with_nothing_unpushed_makes_no_backup(env):
    dr = Path(run(env, "claim", "feat/a").stdout.strip())
    env["DECOMP_REPAIR_BOOT_EPOCH"] = str(int(time.time()) + 100)
    r = run(env, "claim", "feat/b")
    assert "kept" not in r.stderr
    out = subprocess.run([*GIT, "-C", str(dr), "branch", "--list", "stale/*"], capture_output=True, text=True).stdout
    assert out.strip() == ""
