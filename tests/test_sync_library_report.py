"""`uv sync` says whether it reused the cached decomp-repair library and whether a newer release than the pin exists."""
from types import SimpleNamespace

from decompnet.app import native_library as n

PIN = {"repository": "RetroReversing/decomp-repair", "version": "0.6.741", "ref": "a" * 40, "url": "u", "sha256": "s"}


def _setup(monkeypatch, tmp_path, cached, tags):
    monkeypatch.delenv("DECOMP_BUILD_RUST", raising=False)
    monkeypatch.delenv("DECOMP_CHECK_LIBRARY", raising=False)
    monkeypatch.setattr(n, "repair_library_pin", lambda: PIN)
    monkeypatch.setattr(n, "_repair_library_cache", lambda pin: tmp_path)
    if cached:
        (tmp_path / n._rust_lib_name()).write_bytes(b"x")
    monkeypatch.setattr(n, "build_pinned", lambda: tmp_path / n._rust_lib_name() if cached else None)
    out = "".join(f"{'0' * 40}\trefs/tags/v{t}\n" for t in tags)
    monkeypatch.setattr(n.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout=out))


def test_cached_and_current(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, True, ["0.6.740", "0.6.741"])
    lines = n.sync_report()
    assert len(lines) == 1 and "using the cached library" in lines[0]


def test_newer_release_is_reported(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, False, ["0.6.741", "0.6.800", "0.6.79"])
    lines = n.sync_report()
    assert "not built now" in lines[0]
    assert "v0.6.800 is released" in lines[1]


def test_check_can_be_turned_off(monkeypatch, tmp_path):
    _setup(monkeypatch, tmp_path, True, ["0.7.0"])
    monkeypatch.setenv("DECOMP_CHECK_LIBRARY", "0")
    assert len(n.sync_report()) == 1
