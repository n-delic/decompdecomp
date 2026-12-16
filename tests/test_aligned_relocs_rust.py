"""similar_matches._aligned_prints: the Rust similarity worker pairs relocations exactly as difflib does."""
import random

import pytest

from decompnet import rust_similarity
from decompnet.app import mcp_gateway
from decompnet.app.similar_matches import _aligned_python


def _cases(seed):
    rng = random.Random(seed)
    ops = ["lw", "sw", "addiu", "jal", "lui", "beq", "nop", "or"]
    for _ in range(200):
        a = [rng.choice(ops) for _ in range(rng.randint(0, 40))]
        b = list(a)
        for _ in range(rng.randint(0, 6)):  # a few edits, so blocks of every size appear
            at = rng.randint(0, len(b))
            if rng.random() < .5 and b:
                del b[min(at, len(b) - 1)]
            else:
                b.insert(at, rng.choice(ops))
        reloc = lambda n: [(4 * rng.randint(0, n) + rng.choice((0, 0, 2)), rng.choice((4, 5, 6)),
                            rng.randint(0x80000000, 0x80100000)) for _ in range(rng.randint(0, 10))]
        yield a, b, sorted(reloc(len(a))), sorted(reloc(len(b)))


@pytest.mark.parametrize("seed", range(4))
def test_rust_matches_difflib(seed, monkeypatch):
    exe = mcp_gateway.built()  # (conftest turns the gateway off for helpers; this test runs it directly)
    if exe is None:
        pytest.skip("decomp-mcp-gateway binary not built")
    monkeypatch.setattr(mcp_gateway, "program", lambda: exe)
    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "on")
    for a, b, source, other in _cases(seed):
        assert rust_similarity.aligned_relocs(a, b, source, other) == _aligned_python(a, b, source, other)


def test_python_pairs_only_runs_of_three():
    a = ["lui", "addiu", "jal", "nop", "lw"]
    b = ["sw", "lui", "addiu", "jal", "nop", "lw"]
    # a's offset 0 (lui) lines up with b's offset 4; a lone match would not count.
    assert _aligned_python(a, b, [(0, 5, 0x100), (8, 4, 0x200)], [(4, 5, 0x900), (12, 4, 0xA00)]) == \
        ([0x100, 0x200], [0x900, 0xA00])
    assert _aligned_python(["jal"], ["jal"], [(0, 4, 1)], [(0, 4, 2)]) == ([], [])


def test_falls_back_without_gateway(monkeypatch):
    monkeypatch.setattr(mcp_gateway, "program", lambda: None)
    assert rust_similarity.aligned_relocs(["lw"], ["lw"], [], []) is None
