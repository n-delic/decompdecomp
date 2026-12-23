"""Newer releases' JSON rules reach a running app without a pin bump (app/rule_updates.py). No network, no built library:
the download and the engine's check are stood in for."""
import json
import os

import pytest

from decompnet.app import native_library as nl
from decompnet.app import rule_updates as ru

PIN = {"ref": "a" * 40, "url": "https://example.invalid/x.tar.gz", "sha256": "0" * 64, "version": "1.0.0"}


def rules(folder, **files):
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / f"{name}.json").write_text(text)
    return folder


def texts(folder):
    return {path.stem: path.read_text() for path in folder.glob("*.json")}


def refuse_new_words(text):
    return ["unknown guard"] if "newer-engine" in text else []


def test_merge_takes_what_the_engine_reads_and_keeps_the_rest(tmp_path):
    pinned = rules(tmp_path / "pinned", same="1", improved="1", needs="1", dropped="1")
    newer = rules(tmp_path / "newer", same="1", improved="2", needs="newer-engine", added="3", ahead="newer-engine")
    live = tmp_path / "live"
    report = ru.merge(pinned, newer, live, "1.0.1", refuse_new_words)
    # the pin's version of a rule that now needs a newer engine stays, as does a rule the pin ships but upstream dropped
    assert texts(live) == {"same": "1", "improved": "2", "needs": "1", "dropped": "1", "added": "3"}
    assert (report["added"], report["changed"], report["refused"]) == (["added"], ["improved"], ["ahead", "needs"])
    assert (live / ru.MARK).read_text().strip() == "1.0.1"
    assert texts(pinned) == {"same": "1", "improved": "1", "needs": "1", "dropped": "1"}

    # a later release withdraws what an earlier one added
    ru.merge(pinned, rules(tmp_path / "later", same="1"), live, "1.0.2", refuse_new_words)
    assert "added" not in texts(live) and texts(live)["dropped"] == "1"


@pytest.fixture
def built(monkeypatch, tmp_path):
    """A pin whose library and rules are on this machine, with updates on."""
    from decompnet import toolchains
    monkeypatch.setattr(toolchains, "data_dir", lambda: tmp_path / "data")
    for name in (nl.SHIPPED_RULES, "DECOMP_REPAIR_ENGINE_LIB", "DECOMP_REPAIR_LIB"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DECOMP_RULE_UPDATES", "1")
    monkeypatch.setattr(nl, "repair_library_pin", lambda: dict(PIN))
    cache = nl._repair_library_cache(PIN)
    cache.mkdir(parents=True)
    (cache / nl._rust_lib_name()).write_bytes(b"library")
    rules(nl._rules_folder(PIN), old="1")
    monkeypatch.setattr(ru, "engine_check", lambda library: refuse_new_words)
    return tmp_path


def publish(monkeypatch, tmp_path, version, **files):
    monkeypatch.setattr(ru, "latest_release", lambda repository: version)
    monkeypatch.setattr(ru, "download", lambda repository, v, folder: rules(tmp_path / f"release-{v}", **files))


def test_refresh_points_the_library_at_the_newer_rules(built, monkeypatch):
    publish(monkeypatch, built, "1.0.1", old="1", new="2")
    assert ru.refresh(PIN)["added"] == ["new"]
    assert os.environ[nl.SHIPPED_RULES] == str(ru.live_folder(PIN))
    assert texts(ru.live_folder(PIN)) == {"old": "1", "new": "2"}
    assert ru.refresh(PIN) is None  # the same release is taken once

    monkeypatch.setenv("DECOMP_RULE_UPDATES", "0")
    nl.use_shipped_rules()
    assert os.environ[nl.SHIPPED_RULES] == str(nl._rules_folder(PIN))


def test_refresh_leaves_the_pins_rules_when_there_is_nothing_to_take(built, monkeypatch):
    for version in (None, "1.0.0", "0.9.9"):
        publish(monkeypatch, built, version, new="2")
        assert ru.refresh(PIN) is None
    assert not ru.live_folder(PIN).exists()
    publish(monkeypatch, built, "1.0.1", new="2")
    (nl._repair_library_cache(PIN) / nl._rust_lib_name()).unlink()  # nothing to check a newer rule with
    assert ru.refresh(PIN) is None


def test_a_failed_look_never_stops_the_app(built, monkeypatch):
    monkeypatch.setattr(ru, "_checked", 0.0)
    calls = []

    def boom(pin):
        calls.append(pin)
        raise RuntimeError("offline")

    monkeypatch.setattr(ru, "refresh", boom)
    ru.maybe_refresh()
    ru.maybe_refresh()  # not again until REFRESH_SECONDS have passed
    assert len(calls) == 1


def test_the_rule_list_is_read_again_when_rules_arrive(tmp_path):
    from decompnet.app import library_registry
    folder = rules(tmp_path / "live", one=json.dumps({}))
    before = library_registry._changed(str(folder))
    os.utime(folder, ns=(before + 10**9, before + 10**9))
    assert library_registry._changed(str(folder)) != before
    assert library_registry._changed(None) is None
