"""The full pass's naming choice (app/name_candidates.py): Rust and Python pick the same names."""
import random

import pytest

from decompnet.app import mcp_gateway, name_candidates


def _requests(seed):
    rng = random.Random(seed)
    keys = [f"k{i}" for i in range(6)]
    names = [f"name{i}" for i in range(6)]
    for _ in range(60):
        donors = [{"key": rng.choice(keys), "name": rng.choice(names), "provenance": {"n": i}} for i in range(rng.randint(0, 12))]
        targets = []
        for i in range(rng.randint(0, 10)):
            t = {"id": i, "key": rng.choice(keys + [None]), "skip": rng.random() < 0.2}
            if rng.random() < 0.4:
                t["names"] = rng.sample(names, rng.randint(0, 2))
                t["provenance"] = {"hint": i}
            targets.append(t)
        yield {"donors": donors, "targets": targets, "taken": rng.sample(names, rng.randint(0, 2)),
               "claimed": rng.sample(range(10), rng.randint(0, 2)),
               "unique_keys": rng.choices(keys, k=rng.randint(0, 8)) if rng.random() < 0.5 else [],
               "limit": rng.randint(1, 5)}


def test_python_selection_rules():
    request = {"donors": [{"key": "a", "name": "alpha", "provenance": 1}, {"key": "a", "name": "alpha", "provenance": 2},
                          {"key": "b", "name": "beta"}, {"key": "b", "name": "beta2"},
                          {"key": "c", "name": "gamma"}, {"key": "d", "name": "gamma"}],
               "targets": [{"id": 1, "key": "a"}, {"id": 2, "key": "b"}, {"id": 3, "key": "c"}, {"id": 4, "key": "d"}],
               "limit": 32}
    # One name per key, the first donor's provenance; a name two targets share goes to neither.
    assert name_candidates.select_python(request) == [{"id": 1, "name": "alpha", "provenance": 1}]


@pytest.mark.parametrize("seed", range(5))
def test_rust_matches_python(seed, monkeypatch):
    exe = mcp_gateway.built()  # (conftest turns the gateway off for helpers; this test runs it directly)
    if exe is None:
        pytest.skip("decomp-mcp-gateway binary not built")
    monkeypatch.setenv("DECOMP_MCP_GATEWAY", str(exe))
    for request in _requests(seed):
        assert name_candidates._rust(request) == name_candidates.select_python(request), request


def test_falls_back_without_gateway(monkeypatch):
    monkeypatch.setattr(mcp_gateway, "program", lambda: None)
    request = {"targets": [{"id": 7, "key": "k", "names": ["solo"]}], "limit": 4}
    assert name_candidates.select(request) == [{"id": 7, "name": "solo", "provenance": None}]
