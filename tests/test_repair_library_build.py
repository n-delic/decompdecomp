"""How the app builds the pinned decomp-repair library (app/native_library.py): one fixed crate version so each new
pin reuses the last build's incremental state, and nothing it leaves behind piles up (145 GB in one user's folder)."""
import os
import time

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
