"""How the app builds the pinned decomp-repair library (app/native_library.py): one fixed crate version so each new
pin reuses the last build's incremental state, and nothing it leaves behind piles up (145 GB in one user's folder)."""
import os
import subprocess
import sys
import threading
import time

import pytest

from decompnet.app import native_library

MANIFEST = '''[package]
name = "decomprepair-core"
version = "0.6.935"
edition = "2021"

[dependencies]
once_cell = "1"
'''
LOCK = '''[[package]]
name = "decomprepair-core"
version = "0.6.935"
dependencies = [
 "once_cell",
]

[[package]]
name = "once_cell"
version = "1.19.0"
'''


def test_every_pin_builds_the_same_crate_version(tmp_path):
    (tmp_path / "Cargo.toml").write_text(MANIFEST)
    (tmp_path / "Cargo.lock").write_text(LOCK)
    native_library._hold_version(tmp_path)
    assert 'version = "0.0.0"' in (tmp_path / "Cargo.toml").read_text()
    assert 'name = "decomprepair-core"\nversion = "0.0.0"' in (tmp_path / "Cargo.lock").read_text()
    assert 'name = "once_cell"\nversion = "1.19.0"' in (tmp_path / "Cargo.lock").read_text()  # dependencies keep theirs
    assert '[dependencies]\nonce_cell = "1"' in (tmp_path / "Cargo.toml").read_text()


def test_only_each_crates_newest_incremental_state_is_kept(tmp_path):
    incremental = tmp_path / "release" / "incremental"
    old, new, other = (incremental / name for name in ("decomprepair_core-aaa", "decomprepair_core-bbb", "build_script_build-ccc"))
    for at, folder in enumerate((old, new, other)):
        folder.mkdir(parents=True)
        os.utime(folder, (time.time() - 100 + at * 10,) * 2)
    native_library._prune_build(tmp_path)
    assert not old.exists() and new.is_dir() and other.is_dir()


def test_old_pins_library_files_are_forgotten_and_the_newest_few_kept(tmp_path):
    current, *earlier = (tmp_path / (letter * 40) for letter in "abcd")
    for at, folder in enumerate((current, *earlier, tmp_path / "source", tmp_path / "target", tmp_path / "rules")):
        folder.mkdir()
        os.utime(folder, (1000 + at,) * 2)
    native_library._prune_refs(current)  # the pin in use stays however old it is, with the newest of the others
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(["a" * 40, "c" * 40, "d" * 40, "rules", "source", "target"])


def test_a_build_folder_from_before_the_held_version_is_started_again(tmp_path, monkeypatch):
    """Its incremental state belongs to versions no later build has: keeping it only kept the gigabytes."""
    cache = tmp_path / ("a" * 40)
    target = tmp_path / "target"
    (target / "release" / "incremental" / "decomprepair_core-old").mkdir(parents=True)
    source = tmp_path / "unpacked"
    source.mkdir()
    (source / "Cargo.toml").write_text(MANIFEST)
    monkeypatch.setattr(native_library.shutil, "which", lambda name: "/usr/bin/cargo")
    monkeypatch.setattr(native_library, "_fetch", lambda url, sha, archive: True)
    monkeypatch.setattr(native_library, "_unpack", lambda archive, folder: source)
    seen = []

    def build(command, seconds, jobs=1, env=None, memory=None):
        seen.append(sorted(p.name for p in (target / "release" / "incremental").iterdir())
                    if (target / "release" / "incremental").is_dir() else [])
        library = target / "release" / native_library._rust_lib_name()
        library.parent.mkdir(parents=True, exist_ok=True)
        library.write_bytes(b"lib")
        return native_library.subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(native_library, "_execute", build)
    pin = {"url": "u", "sha256": "s", "ref": "a" * 40}
    assert native_library._build_repair_library(pin, cache) == cache / native_library._rust_lib_name()
    assert seen == [[]]  # the old state was gone before cargo ran
    assert (target / native_library.STABLE_MARK).is_file()
    (target / "release" / "incremental" / "decomprepair_core-new").mkdir(parents=True)
    source.mkdir()
    (source / "Cargo.toml").write_text(MANIFEST.replace('once_cell = "1"', ""))  # another source: the same one isn't compiled twice
    native_library._build_repair_library(pin, cache)
    assert seen[1] == ["decomprepair_core-new"]  # a marked folder is kept: that is the point


posix = pytest.mark.skipif(os.name == "nt", reason="the queue and sessions are POSIX's")


def _gone(pid, seconds=10):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
        if not state or state.startswith("Z"):
            return True
        time.sleep(0.05)
    return False


@posix
def test_a_build_past_its_time_limit_leaves_no_compiler_running(tmp_path):
    """Only cargo was stopped: its rustc ran on for an hour with 11 GB, for a build already given up on."""
    child = tmp_path / "child"
    cargo = ("import subprocess, sys, time; p = subprocess.Popen(['sleep', '60']); "
             "open(sys.argv[1], 'w').write(str(p.pid)); time.sleep(60)")
    done = native_library._execute([sys.executable, "-c", cargo, str(child)], 3)
    assert done.returncode == native_library.TIMED_OUT
    assert _gone(int(child.read_text()))


def test_a_build_step_returns_what_it_said_and_its_status():
    done = native_library._execute([sys.executable, "-c", "import sys; print('out'); print('err', file=sys.stderr); sys.exit(3)"], 30)
    assert (done.returncode, done.stdout.strip(), done.stderr.strip()) == (3, "out", "err")


@pytest.mark.parametrize("gb, wanted, tokens", [(16, "", 1), (16, "3", 1), (8, "", 1), (31, "", 2), (64, "", 2), (64, "3", 3),
                                                (64, "1", 1), (64, "junk", 2)])
def test_compiles_at_once_follow_the_memory(monkeypatch, gb, wanted, tokens):
    monkeypatch.setattr(native_library.limits, "_total_memory", lambda: gb << 30)
    monkeypatch.setenv("DECOMP_REPAIR_RUSTC_MAX", wanted)
    assert native_library.compile_tokens() == tokens


@posix
def test_the_apps_build_waits_for_an_agents_and_gives_its_turn_back(tmp_path, monkeypatch):
    monkeypatch.setenv("DECOMP_REPAIR_TOKENS", str(tmp_path))
    monkeypatch.setattr(native_library, "compile_tokens", lambda: 1)
    agent = tmp_path / "1"
    agent.mkdir()
    (agent / "pid").write_text(str(os.getpid()))
    with native_library._compile_turn(0) as turn:
        assert turn is None  # its time to wait is over: tried again later
    assert agent.is_dir()
    seen = []

    def end():
        seen.append(native_library._queued.wait(10))
        (agent / "pid").unlink()
        agent.rmdir()

    thread = threading.Thread(target=end)
    thread.start()
    with native_library._compile_turn(30) as turn:
        assert seen == [True] and not native_library._queued.is_set()
        # the build holds the turn itself, so it outlives an app that restarts in place, and gives it back as it ends
        done = native_library._execute(turn(["/bin/sh", "-c", f'cat "{agent}/pid"; exit 5']), 30)
        assert done.returncode == 5 and int(done.stdout) != os.getpid()
        assert not agent.exists()
        agent.mkdir()  # somebody else's turn by now
    thread.join()
    assert agent.is_dir()


@posix
def test_a_turn_whose_holder_died_is_taken_over(tmp_path, monkeypatch):
    monkeypatch.setenv("DECOMP_REPAIR_TOKENS", str(tmp_path))
    monkeypatch.setattr(native_library, "compile_tokens", lambda: 1)
    dead = subprocess.Popen(["true"])
    dead.wait()
    (tmp_path / "1").mkdir()
    (tmp_path / "1" / "pid").write_text(str(dead.pid))
    with native_library._compile_turn(10) as turn:
        assert turn is not None
    assert not (tmp_path / "1").exists()
