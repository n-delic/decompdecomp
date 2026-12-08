"""Parity and fallback tests for Rust `decomp-mcp-gateway similarity` offloading."""

from __future__ import annotations

import random
import struct
from pathlib import Path

import pytest

from decompnet import rust_similarity, scoring, similarity
from decompnet.app import mcp_gateway
from decompnet.elfobj import FunctionObj, Reloc


def _gateway_exe() -> Path | None:
    root = Path(__file__).resolve().parents[1]
    for rel in (
        "gateway/target/release/decomp-mcp-gateway",
        "gateway/target/checkout/decomp-mcp-gateway",
        "gateway/target/debug/decomp-mcp-gateway",
    ):
        cand = root / rel
        if cand.is_file():
            return cand
    return mcp_gateway.program()


def _pack(words: list[int], big_endian: bool = True) -> bytes:
    fmt = ">" if big_endian else "<"
    return b"".join(struct.pack(f"{fmt}I", w & 0xFFFFFFFF) for w in words)


def _synth_mips_corpus(count: int, seed: int = 1234, big_endian: bool = True) -> list[bytes]:
    rng = random.Random(seed)
    templates = [
        0x27BDFFD0,  # addiu $sp, $sp, -0x30
        0xAFBF002C,  # sw $ra, 0x2c($sp)
        0xAFB00028,  # sw $s0, 0x28($sp)
        0x8F820000,  # lw $v0, 0($gp)
        0x24820001,  # addiu $v0, $a0, 1
        0x00851021,  # addu $v0, $a0, $a1
        0x00851023,  # subu $v0, $a0, $a1
        0x00041080,  # sll $v0, $a0, 2
        0x10800002,  # beq $a0, $zero, +8
        0x14850002,  # bne $a0, $a1, +8
        0x04800001,  # bltz $a0, +4
        0x40026000,  # mfc0 $v0, $12
        0x46000000,  # add.s $f0, $f0, $f0
        0x8C820004,  # lw $v0, 4($a0)
        0xAC820008,  # sw $v0, 8($a0)
        0x3C048001,  # lui $a0, 0x8001
        0x00000000,  # nop
        0x03E00008,  # jr $ra
    ]
    out: list[bytes] = []
    for i in range(count):
        if i > 5 and i % 4 == 0:
            # Near-duplicate of an earlier function with a few edits.
            base = list(struct.unpack((">" if big_endian else "<") + "I" * (len(out[i // 2]) // 4), out[i // 2]))
            for _ in range(rng.randint(1, 3)):
                pos = rng.randrange(len(base))
                base[pos] = rng.choice(templates) | rng.randrange(0, 64)
            out.append(_pack(base, big_endian))
        else:
            n = rng.randint(6, 48)
            words = [rng.choice(templates) | rng.randrange(0, 32) for _ in range(n - 2)]
            words.extend([0x03E00008, 0x00000000])
            out.append(_pack(words, big_endian))
    return out


@pytest.mark.parametrize("big_endian", [True, False])
def test_shingle_index_rust_vs_python_parity(monkeypatch, big_endian):
    exe = _gateway_exe()
    if exe is None:
        pytest.skip("decomp-mcp-gateway binary not built")
    monkeypatch.setattr(mcp_gateway, "program", lambda: exe)

    donors = _synth_mips_corpus(80, seed=42, big_endian=big_endian)
    queries = _synth_mips_corpus(25, seed=99, big_endian=big_endian) + [donors[0], donors[7], b"", _pack([0, 0], big_endian)]

    # Python baseline
    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "off")
    py_idx = similarity.ShingleIndex()
    assert py_idx._rust is None
    for i, code in enumerate(donors):
        py_idx.add(f"fn_{i}", similarity.mips_shape(code, big_endian))
    py_estimates = [py_idx.estimate(similarity.mips_shape(q, big_endian)) for q in queries]
    py_best = [py_idx.best(similarity.mips_shape(q, big_endian)) for q in queries]
    allowed_set = {f"fn_{i}" for i in range(0, len(donors), 2)}
    py_queries = [py_idx.query(similarity.mips_shape(q, big_endian), 8, ratio=0.75) for q in queries]
    py_filtered = [
        py_idx.query(similarity.mips_shape(q, big_endian), 8, ratio=0.0, eligible=allowed_set.__contains__)
        for q in queries
    ]

    # Rust path (both add/shape API and add_mips_batch/estimate_mips_batch/query_mips API)
    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "on")
    rs_idx = similarity.ShingleIndex()
    assert rs_idx._rust is not None
    rs_idx.add_mips_batch([(f"fn_{i}", code) for i, code in enumerate(donors)], big_endian)
    rs_estimates = rs_idx.estimate_mips_batch(queries, big_endian)
    rs_best = [rs_idx.best_mips(q, big_endian) for q in queries]
    rs_queries = [rs_idx.query_mips(q, big_endian, 8, ratio=0.75) for q in queries]
    rs_filtered = [
        rs_idx.query_mips(q, big_endian, 8, ratio=0.0, eligible_keys=allowed_set)
        for q in queries
    ]

    assert rs_estimates == py_estimates
    assert rs_best == py_best
    # Verify exact same top hit sets and scores (ties in shared shingle count can tie-break by insertion order)
    for py_q, rs_q, q in zip(py_queries, rs_queries, queries):
        assert len(rs_q) == len(py_q)
        if py_q:
            q_shingles = similarity.shingles(similarity.mips_shape(q, big_endian))
            py_counts = [len(q_shingles & similarity.shingles(py_idx.shapes[k])) for k in py_q]
            rs_counts = [len(q_shingles & similarity.shingles(py_idx.shapes[k])) for k in rs_q]
            assert rs_counts == py_counts
    for py_q, rs_q in zip(py_filtered, rs_filtered):
        assert len(rs_q) == len(py_q)
        assert all(k in allowed_set for k in rs_q)


def test_rank_rust_vs_python_parity(monkeypatch):
    exe = _gateway_exe()
    if exe is None:
        pytest.skip("decomp-mcp-gateway binary not built")
    monkeypatch.setattr(mcp_gateway, "program", lambda: exe)

    rng = random.Random(7)
    vocab = ["addiu", "sw", "lw", "addu", "subu", "beq", "bne", "jal", "jr", "nop", "lui", "ori", "sll", "and"]
    target = [rng.choice(vocab) for _ in range(30)]
    candidates = {}
    for i in range(40):
        if i % 5 == 0:
            ops = list(target)
            ops[rng.randrange(len(ops))] = rng.choice(vocab)
        else:
            ops = [rng.choice(vocab) for _ in range(rng.randint(15, 45))]
        candidates[f"cand_{i}"] = ops

    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "off")
    py_ranked = similarity.rank(target, candidates, top=10, floor=0.5)

    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "on")
    rs_ranked = similarity.rank(target, candidates, top=10, floor=0.5)

    assert rs_ranked == py_ranked


@pytest.mark.parametrize("big_endian", [True, False])
def test_disassemble_rust_vs_python_parity_mips(monkeypatch, big_endian):
    exe = _gateway_exe()
    if exe is None:
        pytest.skip("decomp-mcp-gateway binary not built")
    monkeypatch.setattr(mcp_gateway, "program", lambda: exe)

    cases = [
        FunctionObj(
            name="relocs_fn",
            code=_pack([0x3C040000, 0x24840000, 0x0C000000, 0x00000000, 0x8F820000, 0x03E00008, 0x00000000], big_endian),
            relocs=[
                Reloc(0, 5, "g_table", 0x0001),
                Reloc(4, 6, "g_table", 0xFFFC),
                Reloc(8, 4, "callee", 0x10),
                Reloc(16, 7, "g_gp_sym", 0),
            ],
            arch="mips",
            big_endian=big_endian,
        ),
        FunctionObj(
            name="branches_fn",
            code=_pack([0x10800002, 0x00000000, 0x08000000, 0x00000000, 0x03E00008, 0x00000000], big_endian),
            relocs=[],
            arch="mips",
            big_endian=big_endian,
        ),
    ]

    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "off")
    py_single = [scoring._disassemble(fn) for fn in cases]

    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "on")
    rs_single = [scoring._disassemble(fn) for fn in cases]
    rs_batch = scoring.disassemble_batch(cases)

    assert rs_single == py_single
    assert rs_batch == py_single


def test_disassemble_rust_vs_python_parity_arm_and_thumb(monkeypatch):
    exe = _gateway_exe()
    if exe is None:
        pytest.skip("decomp-mcp-gateway binary not built")
    monkeypatch.setattr(mcp_gateway, "program", lambda: exe)

    cases = [
        # ARM: mov r0, #1; add r0, r0, #2; bx lr
        FunctionObj(
            name="arm_fn",
            code=bytes.fromhex("0100a0e3020080e21eff2fe1"),
            relocs=[],
            arch="arm",
            big_endian=False,
        ),
        # Thumb: movs r0, #1; adds r0, #2; bx lr
        FunctionObj(
            name="thumb_fn",
            code=bytes.fromhex("012002307047"),
            relocs=[],
            arch="thumb",
            big_endian=False,
        ),
    ]

    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "off")
    py_out = [scoring._disassemble(fn) for fn in cases]

    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "on")
    rs_out = scoring.disassemble_batch(cases)

    assert rs_out == py_out


def test_fallback_when_disabled_or_gateway_missing(monkeypatch):
    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "off")
    assert not rust_similarity.available()
    idx = similarity.ShingleIndex()
    assert idx._rust is None

    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "on")
    monkeypatch.setattr(mcp_gateway, "program", lambda: None)
    assert not rust_similarity.available()
    idx2 = similarity.ShingleIndex()
    assert idx2._rust is None
