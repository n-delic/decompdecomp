import json
import sqlite3
import subprocess
from types import SimpleNamespace

import pytest

from decompnet.app import deep_permuter, mcp_gateway, search_frontier


def _build_crowded_frontier(use_rust: bool, monkeypatch):
    if not use_rust:
        monkeypatch.setattr(mcp_gateway, "program", lambda: None)
    frontier = search_frontier.Frontier()
    prefix = [(" ", "addiu $sp, $sp, -0x20", "addiu $sp, $sp, -0x20")]
    baseline = prefix + [
        ("o", "addu $a0, $t0, $t1", "sll $v0, $v1, 1"),
        ("o", "sll $v0, $v1, 1", "addu $a0, $t0, $t1"),
    ]
    ordered = prefix + [
        ("r", "addu $a0, $t0, $t1", "addu $a1, $t0, $t1"),
        (" ", "sll $v0, $v1, 1", "sll $v0, $v1, 1"),
    ]
    frontier.offer("registers-right", 10, baseline, arch="mips", baseline=baseline, baseline_score=10)
    frontier.offer("order-right", 30, ordered, arch="mips", baseline=baseline, baseline_score=10)
    for i in range(15):
        frontier.offer(f"copy{i}", 11 + i, baseline, arch="mips", baseline=baseline, baseline_score=10)
    return [n["source"] for n in frontier.nodes]


def test_frontier_rust_and_python_parity(monkeypatch):
    if mcp_gateway.program() is None:
        pytest.skip("decomp-mcp-gateway binary not built")
    rust_sources = _build_crowded_frontier(True, monkeypatch)
    py_sources = _build_crowded_frontier(False, monkeypatch)
    assert rust_sources == py_sources
    assert {"registers-right", "order-right"} <= set(rust_sources)
    assert len(rust_sources) <= search_frontier.WIDTH


def test_frontier_fallback_when_gateway_unavailable(monkeypatch):
    monkeypatch.setattr(mcp_gateway, "program", lambda: None)
    frontier = search_frontier.Frontier()
    frontier.offer("numeric", 10, [("r", "r1", "r2")] * 7)
    frontier.offer("moved", 15, [("o", "lw", "")])
    frontier.offer("register", 12, [("r", "s0", "v1")] * 2)
    assert {"numeric", "moved", "register"} <= {n["source"] for n in frontier.nodes}


def test_stalled_passes_rust_and_fallback(tmp_path, monkeypatch):
    db_path = tmp_path / "proj.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.execute(
        "CREATE TABLE deep_permutation_passes("
        "function_id INTEGER PRIMARY KEY, state TEXT, result TEXT, error TEXT, completed_at REAL)"
    )
    conn.execute(
        "INSERT INTO deep_permutation_passes(function_id, state, result, error, completed_at) VALUES(?,?,?,?,?)",
        (7, "completed", json.dumps({"stalled_passes": 4}), "", 100.0),
    )
    conn.commit()
    conn.close()

    class FakeStore:
        path = str(db_path)

        def one(self, sql, *params):
            c = sqlite3.connect(self.path)
            c.row_factory = sqlite3.Row
            try:
                return c.execute(sql, params).fetchone()
            finally:
                c.close()

    net = SimpleNamespace(project_store=lambda _pid: FakeStore())
    proj = {"id": 1}
    fn = {"id": 7}

    if mcp_gateway.program() is not None:
        assert deep_permuter.stalled_passes(net, proj, fn) == 4

        # Also exercise record_pass subcommand roundtrip.
        exe = mcp_gateway.program()
        proc = subprocess.run(
            [str(exe), "deep-frontier"],
            input=json.dumps({
                "op": "record_pass",
                "db_path": str(db_path),
                "function_id": 7,
                "state": "completed",
                "result": {"stalled_passes": 2},
                "error": "",
                "completed_at": 200.0,
            }),
            text=True,
            capture_output=True,
            timeout=10,
            check=True,
        )
        assert json.loads(proc.stdout) == {"ok": True}
        assert deep_permuter.stalled_passes(net, proj, fn) == 2

    monkeypatch.setattr(mcp_gateway, "program", lambda: None)
    assert deep_permuter.stalled_passes(net, proj, fn) in (2, 4)
