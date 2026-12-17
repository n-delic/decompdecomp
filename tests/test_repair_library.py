"""The app installs the pinned pure-Rust repair library into the `decomprepair` package (app/native_library.py).

Everything here runs offline: downloads and cargo are replaced, because what matters is that a bad pin, a wrong checksum, a
hostile tarball, a read-only package or a missing cargo each leave the package as it was and never raise.
"""
import hashlib
import io
import tarfile

import pytest

from decompnet import toolchains
from decompnet.app import native_library as nl

REF = "a" * 40


@pytest.fixture
def pin(tmp_path, monkeypatch):
    monkeypatch.setattr(toolchains, "data_dir", lambda: tmp_path / "data")
    for name in ("DECOMP_NATIVE_LIBRARY", "DECOMP_RUST_CORE", "DECOMP_BUILD_RUST"):
        monkeypatch.delenv(name, raising=False)
    value = {"ref": REF, "url": "https://example.invalid/x.tar.gz", "sha256": "0" * 64}
    monkeypatch.setattr(nl, "repair_library_pin", lambda: value)
    return value


@pytest.fixture
def package(tmp_path):
    folder = tmp_path / "site" / "decomprepair"
    (folder / "bin").mkdir(parents=True)
    return folder


def _tarball(path, members):
    with tarfile.open(path, "w:gz") as tar:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def test_the_shipped_pin_is_complete_and_pinned_by_checksum():
    pin = nl.repair_library_pin()
    assert pin is not None
    assert len(pin["ref"]) == 40 and pin["url"].startswith("https://github.com/RetroReversing/decomp-repair/")
    assert pin["ref"] in pin["url"] and len(pin["sha256"]) == 64


def test_an_incomplete_pin_is_ignored(tmp_path, monkeypatch):
    broken = tmp_path / "repair_library.toml"
    broken.write_text('[source]\nref = "abc"\n')
    monkeypatch.setattr(nl, "REPAIR_LIBRARY_PIN", broken)
    assert nl.repair_library_pin() is None
    broken.write_text("not toml [")
    assert nl.repair_library_pin() is None
    monkeypatch.setattr(nl, "REPAIR_LIBRARY_PIN", tmp_path / "missing.toml")
    assert nl.repair_library_pin() is None


@pytest.mark.parametrize("name", ["DECOMP_NATIVE_LIBRARY", "DECOMP_RUST_CORE", "DECOMP_BUILD_RUST"])
def test_the_switches_turn_it_off(pin, package, monkeypatch, name):
    monkeypatch.setenv(name, "0")
    monkeypatch.setattr(nl, "_build_repair_library", lambda *a: pytest.fail("must not build"))
    assert nl.ensure_repair_library(package) is False


def test_an_installed_library_for_the_same_ref_is_left_alone(pin, package, monkeypatch):
    (package / "bin" / nl._rust_lib_name()).write_bytes(b"lib")
    (package / "bin" / nl.REPAIR_LIBRARY_MARK).write_text(REF + "\n")
    monkeypatch.setattr(nl, "_build_repair_library", lambda *a: pytest.fail("must not build"))
    assert nl.ensure_repair_library(package) is True


def test_a_new_ref_is_built_and_installed_atomically(pin, package, monkeypatch):
    (package / "bin" / nl._rust_lib_name()).write_bytes(b"old")
    (package / "bin" / nl.REPAIR_LIBRARY_MARK).write_text("b" * 40 + "\n")

    def build(given, cache):
        cache.mkdir(parents=True)
        library = cache / nl._rust_lib_name()
        library.write_bytes(b"new")
        return library

    monkeypatch.setattr(nl, "_build_repair_library", build)
    assert nl.ensure_repair_library(package) is True
    assert (package / "bin" / nl._rust_lib_name()).read_bytes() == b"new"
    assert (package / "bin" / nl.REPAIR_LIBRARY_MARK).read_text().strip() == REF
    assert [p.name for p in (package / "bin").iterdir() if p.name.endswith(".tmp")] == []


def test_a_cached_build_is_reused_without_cargo(pin, package, monkeypatch):
    cache = nl._repair_library_cache(pin)
    cache.mkdir(parents=True)
    (cache / nl._rust_lib_name()).write_bytes(b"cached")
    monkeypatch.setattr(nl, "_build_repair_library", lambda *a: pytest.fail("must not build"))
    assert nl.ensure_repair_library(package) is True
    assert (package / "bin" / nl._rust_lib_name()).read_bytes() == b"cached"


def test_a_failed_build_leaves_the_package_as_it_was(pin, package, monkeypatch):
    (package / "bin" / nl._rust_lib_name()).write_bytes(b"old")
    monkeypatch.setattr(nl, "_build_repair_library", lambda *a: None)
    assert nl.ensure_repair_library(package) is False
    assert (package / "bin" / nl._rust_lib_name()).read_bytes() == b"old"
    assert not (package / "bin" / nl.REPAIR_LIBRARY_MARK).exists()


def test_an_app_bundle_is_never_written(pin, tmp_path, monkeypatch):
    bundle = tmp_path / "decompdecomp.app" / "Contents" / "decomprepair"
    (bundle / "bin").mkdir(parents=True)
    monkeypatch.setattr(nl, "_build_repair_library", lambda *a: pytest.fail("must not build"))
    assert nl.ensure_repair_library(bundle) is False


def test_without_cargo_nothing_is_downloaded(pin, tmp_path, monkeypatch):
    monkeypatch.setattr(nl.shutil, "which", lambda name: None)
    monkeypatch.setattr(nl, "_fetch", lambda *a: pytest.fail("must not download"))
    assert nl._build_repair_library(pin, tmp_path / "cache") is None


def test_a_download_that_does_not_match_its_checksum_is_deleted(tmp_path, monkeypatch):
    payload = b"not the pinned source"

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(nl.urllib.request, "urlopen", lambda url, timeout: Response(payload))
    target = tmp_path / "source.tar.gz"
    assert nl._fetch("https://example.invalid/x", "0" * 64, target) is False
    assert not target.exists()
    assert nl._fetch("https://example.invalid/x", hashlib.sha256(payload).hexdigest(), target) is True
    assert target.read_bytes() == payload


def test_only_https_is_fetched(tmp_path, monkeypatch):
    monkeypatch.setattr(nl.urllib.request, "urlopen", lambda *a, **k: pytest.fail("must not open"))
    assert nl._fetch("http://example.invalid/x", "0" * 64, tmp_path / "x") is False
    assert nl._fetch("file:///etc/passwd", "0" * 64, tmp_path / "x") is False


def test_the_tarball_must_be_one_cargo_project_that_stays_inside(tmp_path):
    good = tmp_path / "good.tar.gz"
    _tarball(good, {"repo/Cargo.toml": b"[package]\n", "repo/src/lib.rs": b""})
    (tmp_path / "a").mkdir()
    assert nl._unpack(good, tmp_path / "a") == tmp_path / "a" / "repo"

    escaping = tmp_path / "escape.tar.gz"
    _tarball(escaping, {"../outside.txt": b"x", "repo/Cargo.toml": b""})
    (tmp_path / "b").mkdir()
    assert nl._unpack(escaping, tmp_path / "b") is None
    assert not (tmp_path / "outside.txt").exists()

    no_cargo = tmp_path / "plain.tar.gz"
    _tarball(no_cargo, {"repo/readme": b""})
    (tmp_path / "c").mkdir()
    assert nl._unpack(no_cargo, tmp_path / "c") is None

    assert nl._unpack(tmp_path / "missing.tar.gz", tmp_path / "c") is None


def test_the_symlink_member_is_refused(tmp_path):
    archive = tmp_path / "link.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        info = tarfile.TarInfo("repo/Cargo.toml")
        tar.addfile(info, io.BytesIO(b""))
        link = tarfile.TarInfo("repo/evil")
        link.type = tarfile.SYMTYPE
        link.linkname = "/etc"
        tar.addfile(link)
    (tmp_path / "d").mkdir()
    assert nl._unpack(archive, tmp_path / "d") is None


def test_the_background_runner_never_raises_and_reports(pin, package, monkeypatch):
    monkeypatch.setattr(nl, "ensure_repair_library", lambda *a: (_ for _ in ()).throw(RuntimeError("boom")))
    runner = nl.RepairLibrary(delay=0)
    runner._run()  # a failure is logged, not raised into the thread
    assert runner.state == "" and runner.snapshot() is None


def test_the_search_engine_library_is_the_one_built_from_the_pin(pin, package, tmp_path, monkeypatch):
    monkeypatch.delenv("DECOMP_REPAIR_ENGINE_LIB", raising=False)
    library = package / "bin" / nl._rust_lib_name()
    assert nl.engine_library(package) is None  # nothing installed
    library.write_bytes(b"lib")
    assert nl.engine_library(package) is None  # a library the package shipped, not built from the pin
    (package / "bin" / nl.REPAIR_LIBRARY_MARK).write_text("b" * 40 + "\n")
    assert nl.engine_library(package) is None  # built from another ref
    (package / "bin" / nl.REPAIR_LIBRARY_MARK).write_text(REF + "\n")
    assert nl.engine_library(package) == library
    own = tmp_path / "own.dylib"
    monkeypatch.setenv("DECOMP_REPAIR_ENGINE_LIB", str(own))
    assert nl.engine_library(package) is None  # the user's path must exist
    own.write_bytes(b"x")
    assert nl.engine_library(package) == own


def test_build_pinned_reuses_the_cached_build_and_shares_one_target_folder(tmp_path, monkeypatch):
    """uv sync builds the pinned library into the cache (build_backend.py); every ref builds in one Cargo folder."""
    from decompnet.app import native_library as n
    pin = {"ref": "abc", "url": "https://example.invalid/x.tar.gz", "sha256": "0" * 64}
    monkeypatch.setattr(n, "repair_library_pin", lambda: pin)
    monkeypatch.setattr(n, "_repair_library_cache", lambda p: tmp_path / "repair-library" / p["ref"])
    built = []
    monkeypatch.setattr(n, "_build_repair_library", lambda p, cache: built.append(cache) or None)
    assert n.build_pinned() is None and built == [tmp_path / "repair-library" / "abc"]
    library = tmp_path / "repair-library" / "abc" / n._rust_lib_name()
    library.parent.mkdir(parents=True, exist_ok=True)
    library.write_bytes(b"lib")
    assert n.build_pinned() == library and len(built) == 1
    monkeypatch.setenv("DECOMP_BUILD_RUST", "0")
    assert n.build_pinned() is None


def test_every_pin_builds_from_one_source_folder_incrementally(tmp_path, monkeypatch):
    """Cargo knows a path crate by its folder: a fresh temporary folder per pin recompiled the whole library each time
    (about ten minutes). Every pin must build from the same folder, with incremental release builds, into one target."""
    import io
    import tarfile
    monkeypatch.setattr(nl.shutil, "which", lambda name: "/bin/cargo")

    def fetch(url, sha256, archive):
        with tarfile.open(archive, "w:gz") as tar:
            data = b"[package]\nname = 'x'\n"
            info = tarfile.TarInfo("decomp-repair-abc/Cargo.toml")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        return True

    runs = []

    def run(command, seconds, jobs=1, env=None, memory=None):
        runs.append((command[command.index("--manifest-path") + 1], command[command.index("--target-dir") + 1], env))
        return nl.subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(nl, "_fetch", fetch)
    monkeypatch.setattr(nl, "_execute", run)
    monkeypatch.setattr(nl, "repair_build_memory", lambda: 16 << 30)
    root = tmp_path / "repair-library"
    for ref in ("a" * 40, "b" * 40):
        nl._build_repair_library({"ref": ref, "url": "https://x", "sha256": "0"}, root / ref)
    (first, target_a, env), (second, target_b, _) = runs
    assert first == second == str(root / "source" / "Cargo.toml")
    assert target_a == target_b == str(root / "target")
    assert env == {"CARGO_PROFILE_RELEASE_INCREMENTAL": "true"}
    assert (root / "source" / "Cargo.toml").is_file()
