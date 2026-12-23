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
        DECOMP_REPAIR_TOKENS=str(tmp_path / "tokens"),
        DECOMP_REPAIR_MEMORY_GB="64",
        DECOMP_REPAIR_REMOTE=str(remote),
        DECOMP_REPAIR_BOOT_EPOCH="1",  # long ago: no claim here predates the boot unless a test says so
        DECOMP_REPAIR_NO_GH="1",
        DECOMP_REPAIR_WAIT="0",
        DECOMP_REPAIR_POLL="0.1",
    )
    e.pop("DECOMP_REPAIR_HOLDER_PID", None)
    e.pop("DECOMP_REPAIR_LIMIT", None)
    e["PATH"] = f"{fake}:{e['PATH']}"
    e["FAKE_BIN"] = str(fake)
    return e


def run(env, *args, check=True):
    r = subprocess.run(["bash", str(SCRIPT), *args], env=env, capture_output=True, text=True)
    if check:
        assert r.returncode == 0, r.stderr
    return r


def test_live_claims_hold_and_a_full_pool_waits(env):
    run(env, "claim", "feat/a")
    run(env, "claim", "feat/b")
    assert "[stale:" not in run(env, "list").stdout
    full = run(env, "claim", "feat/c", check=False)
    assert full.returncode == 75 and "NO REPAIR SLOT YET" in full.stderr and not full.stdout


def test_repairs_past_the_limit_queue_first_come_first_served(env):
    """Building is what loads the machine, so it has the limit; a full pool told the next agent to build in a cold
    worktree, which compiled the library from nothing beside the others."""
    env["DECOMP_REPAIR_SLOT_MAX"] = "4"
    assert run(env, "limit").stdout.strip() == "4"
    assert run(env, "limit", "1").stdout.strip() == "1"
    assert run(env, "limit", "0", check=False).returncode == 2
    first = run(env, "claim", "feat/a").stdout.strip()
    said = run(env, "claim", "feat/b", check=False)
    assert said.returncode == 75 and "1 of 1 repairs being built (feat/a), 0 ahead of you" in said.stderr
    assert "1 ahead of you" in run(env, "claim", "feat/c", check=False).stderr
    listing = run(env, "list").stdout
    assert "limit: 1 repairs" in listing and "waiting 1: feat/b" in listing and "waiting 2: feat/c" in listing

    run(env, "release", first, "feat/a")
    assert run(env, "claim", "feat/c", check=False).returncode == 75  # not ahead of the one that came first
    assert run(env, "claim", "feat/b").stdout.strip() == first
    assert "feat/b" not in run(env, "list").stdout.split("limit:")[1]
    run(env, "limit", "2")
    assert run(env, "claim", "feat/c").stdout.strip().endswith("/2/dr")


def test_a_place_nobody_keeps_is_dropped_and_a_waiting_claim_takes_the_slot_when_it_frees(env):
    env["DECOMP_REPAIR_LIMIT"] = "1"
    first = run(env, "claim", "feat/a").stdout.strip()
    run(env, "claim", "feat/gone", check=False)
    ticket = Path(env["DECOMP_REPAIR_SLOTS"]) / "waiting" / "feat_gone"
    os.utime(ticket, (1, 1))
    waiter = subprocess.Popen(["bash", str(SCRIPT), "claim", "feat/b"], env=dict(env, DECOMP_REPAIR_WAIT="60"),
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    assert any("waiting for a repair slot" in line for line in waiter.stderr)  # it is in the queue
    run(env, "release", first, "feat/a")
    out, _ = waiter.communicate(timeout=60)
    assert waiter.returncode == 0 and out.strip() == first and not ticket.exists()


def test_a_claim_whose_git_step_fails_hands_out_no_slot(env):
    run(env, "release", run(env, "claim", "feat/a").stdout.strip(), "feat/a")
    shutil.rmtree(env["DECOMP_REPAIR_REMOTE"])
    broken = run(env, "claim", "feat/b", check=False)
    assert broken.returncode not in (0, 75) and not broken.stdout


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


def keeper(env, n=1):
    return int((Path(env["DECOMP_REPAIR_SLOTS"]) / f"{n}/.claim/pid").read_text())


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_claim_starts_its_own_keeper_and_ignores_a_caller_pid(env):
    """A renewal process registered as holder exited at the match and the slot was taken over (four times one night)."""
    dead = subprocess.Popen(["true"])
    dead.wait()
    env["DECOMP_REPAIR_HOLDER_PID"] = str(dead.pid)
    dr = run(env, "claim", "feat/a").stdout.strip()
    pid = keeper(env)
    assert pid != dead.pid and alive(pid)
    assert "[stale:" not in run(env, "list").stdout
    run(env, "release", dr, "feat/a")
    for _ in range(50):
        if not alive(pid):
            break
        time.sleep(0.1)
    assert not alive(pid)


def test_dead_keeper_is_stale(env):
    run(env, "claim", "feat/a")
    pid = keeper(env)
    os.kill(pid, 9)
    for _ in range(50):
        if f"holder pid {pid} is gone" in run(env, "list").stdout:
            break
        time.sleep(0.1)
    assert f"holder pid {pid} is gone" in run(env, "list").stdout


def test_git_and_release_refuse_a_slot_the_caller_no_longer_holds(env):
    dr = run(env, "claim", "feat/a").stdout.strip()
    assert run(env, "check", dr, "feat/a").returncode == 0
    assert run(env, "git", dr, "feat/a", "status", "--short").returncode == 0
    env["DECOMP_REPAIR_BOOT_EPOCH"] = str(int(time.time()) + 100)
    assert run(env, "claim", "feat/b").stdout.strip() == dr
    head = subprocess.run([*GIT, "-C", dr, "rev-parse", "HEAD"], capture_output=True, text=True).stdout
    r = run(env, "git", dr, "feat/a", "reset", "--hard", "HEAD~0", check=False)
    assert r.returncode == 1 and "not held by feat/a" in r.stderr
    assert run(env, "release", dr, "feat/a", check=False).returncode == 1
    assert run(env, "check", dr, "feat/b").returncode == 0
    assert subprocess.run([*GIT, "-C", dr, "rev-parse", "HEAD"], capture_output=True, text=True).stdout == head
    run(env, "release", dr, "feat/b")


def test_stale_slot_with_work_is_refused_and_only_abandon_frees_it(env):
    """A slot was taken over from a live holder, losing its uncommitted module: work in a slot is never taken."""
    dr = Path(run(env, "claim", "feat/a").stdout.strip())
    (dr / "a.txt").write_text("edited\n")
    (dr / "new.rs").write_text("module\n")
    (dr / "target").mkdir()
    (dr / "target" / "big").write_text("cache\n")
    env["DECOMP_REPAIR_BOOT_EPOCH"] = str(int(time.time()) + 100)
    assert "[work: 2 uncommitted file(s)" in run(env, "list").stdout
    r = run(env, "claim", "feat/b")
    assert "refused slot 1" in r.stderr and "still has work in it" in r.stderr
    assert r.stdout.strip().endswith("/2/dr")
    assert (dr / "new.rs").read_text() == "module\n" and run(env, "check", str(dr), "feat/a", check=False).returncode == 0
    r = run(env, "abandon", str(dr))
    assert "feat/a and its uncommitted files on branch stale/feat/a-" in r.stderr
    backup = subprocess.run([*GIT, "-C", str(dr), "branch", "--list", "stale/*", "--format=%(refname:short)"],
                            capture_output=True, text=True, check=True).stdout.strip()
    files = subprocess.run([*GIT, "-C", str(dr), "ls-tree", "-r", "--name-only", backup],
                           capture_output=True, text=True, check=True).stdout.split()
    assert "new.rs" in files and not any(f.startswith("target") for f in files)
    shown = subprocess.run([*GIT, "-C", str(dr), "show", f"{backup}:a.txt"], capture_output=True, text=True).stdout
    assert shown == "edited\n"
    assert not (dr / "new.rs").exists() and (dr / "target" / "big").exists()
    assert "1/dr: free" in run(env, "list").stdout


def test_unpushed_commit_blocks_a_takeover(env):
    dr = Path(run(env, "claim", "feat/a").stdout.strip())
    (dr / "b.txt").write_text("b\n")
    subprocess.run([*GIT, "-C", str(dr), "add", "b.txt"], check=True)
    subprocess.run([*GIT, "-C", str(dr), "commit", "-qm", "work"], check=True)
    env["DECOMP_REPAIR_BOOT_EPOCH"] = str(int(time.time()) + 100)
    r = run(env, "claim", "feat/b")
    assert "refused slot 1" in r.stderr and "1 unpushed commit(s)" in r.stderr


def test_abandon_refuses_a_live_claim(env):
    dr = run(env, "claim", "feat/a").stdout.strip()
    r = run(env, "abandon", dr, check=False)
    assert r.returncode == 1 and "live claim" in r.stderr


def test_holder_working_restarts_a_killed_keeper(env):
    dr = run(env, "claim", "feat/a").stdout.strip()
    pid = keeper(env)
    os.kill(pid, 9)
    for _ in range(50):
        if not alive(pid):
            break
        time.sleep(0.1)
    r = run(env, "git", dr, "feat/a", "status", "--short")
    assert "started a new one" in r.stderr
    assert keeper(env) != pid and alive(keeper(env))
    assert "[stale:" not in run(env, "list").stdout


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


def test_abandon_keeps_unpushed_commits_on_a_backup_branch(env):
    dr = Path(run(env, "claim", "feat/a").stdout.strip())
    (dr / "work.txt").write_text("mine\n")
    subprocess.run([*GIT, "-C", str(dr), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(dr), "commit", "-qm", "work"], check=True)
    env["DECOMP_REPAIR_BOOT_EPOCH"] = str(int(time.time()) + 100)
    r = run(env, "abandon", str(dr))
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


def test_slot_builds_go_through_a_shared_capped_niced_rustc_wrapper(env, tmp_path):
    """Three slots' release builds at once ran six rustc processes on ~10 of 18 cores (load 60): the per-command
    jobs cap did not hold across slots, so every slot's rustc now waits for a token shared by all of them."""
    run(env, "claim", "feat/a")
    cargo = Path(env["DECOMP_REPAIR_SLOTS"]) / ".cargo"
    wrapper = cargo / "rustc-wrapper.sh"
    assert f'rustc-wrapper = "{wrapper}"' in (cargo / "config.toml").read_text()
    assert '[env]\nDECOMP_REPAIR_LOOSE_RULES = "1"\n' in (cargo / "config.toml").read_text()
    assert "${DECOMP_REPAIR_RUSTC_MAX:-2}" in wrapper.read_text()
    assert "${DECOMP_REPAIR_NICE:-20}" in wrapper.read_text()
    log = tmp_path / "log"
    fake = tmp_path / "fake-rustc"
    fake.write_text(f'#!/bin/sh\necho start >>"{log}"; sleep 0.6; echo end >>"{log}"; exit 3\n')
    fake.chmod(0o755)
    e = dict(env, DECOMP_REPAIR_RUSTC_MAX="2")
    tokens = Path(env["DECOMP_REPAIR_TOKENS"])
    procs = [subprocess.Popen([str(wrapper), str(fake), "--crate-name", f"c{i}"], env=e) for i in range(4)]
    assert [p.wait(timeout=30) for p in procs] == [3] * 4  # rustc's status comes back
    running = peak = 0
    for line in log.read_text().split():
        running += 1 if line == "start" else -1
        peak = max(peak, running)
    assert peak == 2
    assert not list(tokens.iterdir())  # every token given back
    # Version and target probes never wait for a token.
    (tokens / "1").mkdir()
    (tokens / "1" / "pid").write_text(str(os.getpid()))
    e["DECOMP_REPAIR_RUSTC_MAX"] = "1"
    probe = subprocess.run([str(wrapper), "echo", "-vV"], env=e, capture_output=True, text=True, timeout=5)
    assert probe.stdout.strip() == "-vV"


def test_a_16_gb_machine_compiles_one_at_a_time_whatever_a_session_asks_for(env, tmp_path):
    """A session that set DECOMP_REPAIR_RUSTC_MAX=3 had three 7 to 9 GB compiles running on a 16 GB Mac."""
    env["DECOMP_REPAIR_MEMORY_GB"] = "16"
    run(env, "claim", "feat/a")
    wrapper = Path(env["DECOMP_REPAIR_SLOTS"]) / ".cargo" / "rustc-wrapper.sh"
    log = tmp_path / "log"
    fake = tmp_path / "fake-rustc"
    fake.write_text(f'#!/bin/sh\necho start >>"{log}"; sleep 0.3; echo end >>"{log}"\n')
    fake.chmod(0o755)
    e = dict(env, DECOMP_REPAIR_RUSTC_MAX="3")
    procs = [subprocess.Popen([str(wrapper), str(fake), "--crate-name", f"c{i}"], env=e) for i in range(3)]
    assert [p.wait(timeout=30) for p in procs] == [0] * 3
    assert log.read_text().split() == ["start", "end"] * 3


def test_wrapper_keeps_one_incremental_cache_per_crate_across_versions(env, tmp_path):
    """Every release bumps the library's version, cargo's `-C metadata` hash follows it, and rustc names the
    incremental cache after that hash: slots claimed after a release compiled the library from nothing. The wrapper
    passes a name that depends on the crate (and whether it is its test build) only."""
    run(env, "claim", "feat/a")
    wrapper = Path(env["DECOMP_REPAIR_SLOTS"]) / ".cargo" / "rustc-wrapper.sh"
    fake = tmp_path / "fake-rustc"
    fake.write_text('#!/bin/sh\nfor a in "$@"; do echo "$a"; done\n')
    fake.chmod(0o755)

    def metadata(*args):
        out = subprocess.run([str(wrapper), str(fake), *args], env=env, capture_output=True, text=True, timeout=30)
        assert out.returncode == 0, out.stderr
        lines = out.stdout.split("\n")
        assert "--emit=dep-info,metadata,link" in lines and "a b.rs" in lines  # other arguments untouched
        return [line for line in lines if "metadata=" in line and not line.startswith("--emit")]

    common = ("--crate-name", "decomprepair_core", "--emit=dep-info,metadata,link", "a b.rs", "-C")
    one = metadata(*common, "metadata=093afd23740802f9", "-C", "extra-filename=-99eb7fdfd773228b")
    other = metadata(*common, "metadata=5c1b2d3e4f5a6b7c")
    assert one == other == ["metadata=slot-decomprepair_core-lib"]
    assert metadata(*common, "metadata=1", "--test") == ["metadata=slot-decomprepair_core-test"]
    assert metadata("--crate-name", "search", "--emit=dep-info,metadata,link", "a b.rs", "-Cmetadata=2") == [
        "-Cmetadata=slot-search-lib"]


def test_prune_keeps_the_library_and_its_test_cache_and_one_folder_per_unit(env):
    """`claim` prunes its slot. Keeping one incremental folder per crate name deleted the library's cache or its
    test build's (both `decomprepair_core-*`) at every claim, and "the newest four" of cargo's unit folders deleted
    the library itself whenever four tests were newer."""
    dr = Path(run(env, "claim", "feat/a").stdout.strip())
    inc = dr / "target/release/incremental"
    units = dr / "target/release/build/decomprepair-core"
    now = time.time()

    def make(path, age):
        path.mkdir(parents=True)
        os.utime(path, (now - age, now - age))

    for name, age in (("decomprepair_core-lib", 10), ("decomprepair_core-test", 20), ("decomprepair_core-old", 30),
                      ("search-new", 10), ("search-old", 30)):
        make(inc / name, age)
    for name, unit, age in (("t1", "test-integration-test-a", 1), ("t2", "test-integration-test-b", 2),
                            ("t3", "test-integration-test-c", 3), ("t4", "test-integration-test-d", 4),
                            ("lib", "lib-decomprepair_core", 50), ("libold", "lib-decomprepair_core", 60),
                            ("bin", "bin-decomprepair", 70)):
        make(units / name / "fingerprint", age)
        (units / name / "fingerprint" / f"{unit}.json").write_text("{}")
        os.utime(units / name, (now - age, now - age))
    run(env, "release", str(dr), "feat/a")
    assert Path(run(env, "claim", "feat/b").stdout.strip()) == dr
    assert sorted(p.name for p in inc.iterdir()) == ["decomprepair_core-lib", "decomprepair_core-test", "search-new",
                                                     "search-old"]
    assert sorted(p.name for p in units.iterdir()) == ["bin", "lib", "t1", "t2", "t3", "t4"]


def test_the_wrapper_refuses_a_test_run_that_names_no_target(env, tmp_path):
    """`cargo test --release` builds the library's unit tests and every integration test at release level. Seven
    agents ran it at once (one for 35 minutes, the load at 85 on 18 cores): a slot builds only the targets a command
    names, and the library's CI runs the whole suite."""
    run(env, "claim", "feat/a")
    wrapper = Path(env["DECOMP_REPAIR_SLOTS"]) / ".cargo" / "rustc-wrapper.sh"
    fake = tmp_path / "fake-rustc"
    fake.write_text("#!/bin/sh\necho compiled\n")
    fake.chmod(0o755)
    cargo = tmp_path / "cargo"  # stands in for cargo: the wrapper reads its parent's command line
    cargo.write_text(f'#!/bin/sh\n"{wrapper}" "{fake}" --crate-name decomprepair_core --test\nstatus=$?\nexit $status\n')
    cargo.chmod(0o755)

    def cargo_run(*args, **extra):
        return subprocess.run([str(cargo), *args], env=dict(env, **extra), capture_output=True, text=True, timeout=30)

    for whole in (["test", "--release"], ["test", "--release", "--offline", "some_name"], ["t", "--release"],
                  ["test", "--release", "--", "--test-threads", "2"], ["test", "--release", "--tests"]):
        refused = cargo_run(*whole)
        assert refused.returncode == 1 and "compiled" not in refused.stdout, whole
        assert "the whole test suite is not run in a slot" in refused.stderr
        assert "a JSON rule needs no cargo at all" in refused.stderr and "--test rule_files" in refused.stderr and "the release run after the merge" in refused.stderr
    for named in (["test", "--release", "--test", "registry_rules"], ["test", "--release", "--lib", "--", "abs_idiom"],
                  ["test", "--release", "--test=golden"], ["build", "--release"], ["run", "--release", "--bin", "x"]):
        assert cargo_run(*named).stdout.strip() == "compiled", named
    assert cargo_run("test", "--release", DECOMP_REPAIR_FULL_TESTS="1").stdout.strip() == "compiled"  # a person's way through


def test_tool_falls_back_to_the_build_that_refuses_the_fewest_rules(env):
    """One rule using a brand-new engine key left every matcher without a checker, and matchers build nothing."""
    remote = Path(env["DECOMP_REPAIR_REMOTE"])
    (remote / "rules").mkdir()
    for name in ("old", "newer", "newest"):
        (remote / "rules" / f"{name}.json").write_text(f'{{"key": "{name}"}}')
    subprocess.run([*GIT, "-C", str(remote), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(remote), "commit", "-qm", "rules"], check=True)

    def build(slot, refuses, age):
        path = Path(slot) / "target" / "release" / "decomprepair"
        path.parent.mkdir(parents=True)
        path.write_text(f'#!/bin/sh\nshift 2\ncat "$@" | grep -qE \'"({refuses})"\' && exit 1\nexit 0\n')
        path.chmod(0o755)
        os.utime(path, (time.time() - age,) * 2)
        return path

    env["DECOMP_REPAIR_SLOT_MAX"] = "3"
    a, b, c = (run(env, "claim", f"feat/{x}").stdout.strip() for x in "abc")
    build(a, "old|newer|newest", 0)  # refuses everything: broken, never handed out
    assert run(env, "tool", check=False).returncode == 1
    build(b, "newer|newest", 50)
    closest = build(c, "newest", 100)
    result = run(env, "tool")
    assert result.stdout.strip() == str(closest)
    assert "newest.json" in result.stderr and "newer.json" not in result.stderr


def test_tool_prints_the_newest_built_binary_that_knows_every_rule_on_main(env):
    """The newest builds of several slots refused a rule that main already had: it used a guard added after them."""
    remote = Path(env["DECOMP_REPAIR_REMOTE"])
    (remote / "rules").mkdir()
    (remote / "rules" / "one.json").write_text('{"guard": "new"}')
    subprocess.run([*GIT, "-C", str(remote), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(remote), "commit", "-qm", "a rule"], check=True)

    def build(slot, answer, age):
        path = Path(slot) / "target" / "release" / "decomprepair"
        path.parent.mkdir(parents=True)
        path.write_text(f'#!/bin/sh\n[ "$1 $2" = "rules check" ] && grep -q new "$3" && exit {answer}\nexit 3\n')
        path.chmod(0o755)
        os.utime(path, (time.time() - age,) * 2)
        return path

    a, b = (run(env, "claim", f"feat/{x}").stdout.strip() for x in "ab")
    assert run(env, "tool", check=False).returncode == 1
    knows = build(a, 0, 100)
    build(b, 1, 0)  # newer, but it refuses the rule
    assert run(env, "tool").stdout.strip() == str(knows)
    assert "feat/a" in run(env, "list").stdout and "feat/b" in run(env, "list").stdout  # it takes no slot


def test_tool_answers_when_tar_stops_reading_before_git_has_finished_writing(env):
    """`git archive | tar` under `pipefail`: bsdtar left at the end-of-archive marker, git died of SIGPIPE writing the
    padding after it, and `tool` exited 141 having said nothing. It is a race (8 runs of 8 on the real rules, rare on
    small ones), so a stand-in git writes far more padding than a pipe holds and every run loses it."""
    remote = Path(env["DECOMP_REPAIR_REMOTE"])
    (remote / "rules").mkdir()
    (remote / "rules" / "a.json").write_text("{}\n")
    subprocess.run([*GIT, "-C", str(remote), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(remote), "commit", "-qm", "rules"], check=True)
    slots = Path(env["DECOMP_REPAIR_SLOTS"])
    subprocess.run([*GIT, "clone", "-q", "--bare", str(remote), str(slots / "repo.git")], check=True)
    subprocess.run([*GIT, "-C", str(slots / "repo.git"), "update-ref", "refs/remotes/origin/main", "main"], check=True)
    built = slots / "1" / "dr" / "target" / "release" / "decomprepair"
    built.parent.mkdir(parents=True)
    built.write_text("#!/bin/sh\nexit 0\n")
    built.chmod(0o755)
    git = Path(env["FAKE_BIN"]) / "git"
    git.write_text(f"""#!/bin/sh
archive= out= prev=
for a; do [ "$a" = archive ] && archive=1; [ "$prev" = -o ] && out="$a"; prev="$a"; done
[ -n "$archive" ] || exec {shutil.which("git")} "$@"
{shutil.which("git")} "$@" || exit
if [ -n "$out" ]; then head -c 4194304 /dev/zero >>"$out"; else exec head -c 4194304 /dev/zero; fi
""")
    git.chmod(0o755)
    assert run(env, "tool").stdout.strip() == str(built)
