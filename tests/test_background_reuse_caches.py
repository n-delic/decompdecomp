"""The automatic reuse pass and the machine draft refresh stop redoing pure work: the parsed `twins.json` and the N64 SDK
shape answers are remembered, and each still answers for the file or bytes it was asked about."""
import json
import threading

from decompnet.app import twins
from decompnet.consoles.n64 import sdk_shapes


def test_prints_cache_is_read_once_and_follows_the_file(tmp_path, monkeypatch):
    path = tmp_path / "twins.json"
    path.write_text(json.dumps({"_v": 1, "unit": {"mtime": 1, "prints": {}}}), encoding="utf-8")
    reads = []
    real = json.loads
    monkeypatch.setattr(twins.json, "loads", lambda text, *a, **k: reads.append(1) or real(text, *a, **k))
    first = twins._read_prints_cache(path)
    assert twins._read_prints_cache(path) is first and len(reads) == 1
    path.write_text(json.dumps({"_v": 1, "other": {"mtime": 2, "prints": {}}, "pad": "x" * 10}), encoding="utf-8")
    assert "other" in twins._read_prints_cache(path) and len(reads) == 2
    written = {"_v": 1, "mine": {}}
    path.write_text(json.dumps(written), encoding="utf-8")
    twins._remember_prints_cache(path, written)
    assert twins._read_prints_cache(path) is written and len(reads) == 2
    assert twins._read_prints_cache(tmp_path / "missing.json") == {}


def test_shape_identity_is_remembered_per_code_and_copied():
    code = bytes(range(40)) * 4
    sdk_shapes._identify_cached.cache_clear()
    first = sdk_shapes.identify(code)
    assert sdk_shapes.identify(code) == first
    assert sdk_shapes._identify_cached.cache_info().hits >= 1
    count = bytes.fromhex("40024800") + bytes.fromhex("03e00008") + bytes(4)  # mfc0 $v0, $9; jr $ra; nop
    found = sdk_shapes.identify(count)
    if found:
        found["name"] = "changed"
        assert sdk_shapes.identify(count)["name"] != "changed"


def test_hardware_features_are_per_thread_and_per_words():
    a = [0xAC820004, 0x34420010]  # sw $v0, 4($a0); ori $v0, $v0, 0x10
    b = [0xA4820000]  # sh $v0, 0($a0)
    seen = {}

    def ask(name, words):
        for _ in range(200):
            seen.setdefault(name, set()).add(frozenset(sdk_shapes._hardware_features(words)["sw"]))

    threads = [threading.Thread(target=ask, args=("a", a)), threading.Thread(target=ask, args=("b", b))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert seen == {"a": {frozenset({4})}, "b": {frozenset()}}
