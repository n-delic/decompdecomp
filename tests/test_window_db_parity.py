"""Exact JSON parity between Rust `gateway/src/window_db.rs` and Python handlers for direct SQLite window reads."""
import json
import time
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from decompnet.app import mcp_gateway, window
from tests.test_claims import _game
from tests.test_window_gateway import fake_app

pytestmark = pytest.mark.skipif(
    mcp_gateway.built() is None,
    reason="the gateway isn't built (cargo build --release in gateway/)",
)

PORT, SECRET = 6498, "window-db-parity-secret"
WINDOW = {"User-Agent": f"Mozilla/5.0 AppleWebKit/605.1.15 {window.TOKEN_AGENT}{SECRET}"}


def _start_gateway(tmp_path, upstream_port, db_dir):
    gw = mcp_gateway.Gateway(
        mcp_gateway.built(),
        f"http://127.0.0.1:{upstream_port}/mcp",
        tmp_path / "gateway.log",
        state=db_dir / "mcp-gateway-answers.json",
        window={"upstream": f"http://127.0.0.1:{upstream_port}", "reader": None, "reads": [], "secret": SECRET},
    )
    gw.start()
    assert gw.window_port and gw.window_url() == f"http://127.0.0.1:{gw.window_port}/"
    return gw


def _window_get(gw, path, headers=None):
    return httpx.get(
        f"http://127.0.0.1:{gw.window_port}{path}",
        headers=WINDOW | (headers or {}),
        timeout=30,
    )


def _read_by_db(gw):
    return httpx.get(f"http://127.0.0.1:{gw.port}/health", timeout=5).json()["window"]["read_by_db"]


def test_window_db_knowledge_and_attempt_history_parity(tmp_path):
    from decompnet.app.server import build

    net, pid = _game(tmp_path, [("f1", 4, "open"), ("f2", 6, "matched")])
    alice, _ = net.local_agent("alice")
    bob, _ = net.local_agent("bob")
    f1 = net._function("f1", "game")
    f2 = net._function("f2", "game")

    # Record multiple attempts (including a large source that gets compressed into text_payloads).
    small_src = "int f1(void) { return 1; }"
    large_src = "int f1(void) {\n" + "".join(f"    int v{i} = {i};\n" for i in range(60)) + "    return v0;\n}\n"
    net._record(f1, alice, 20, small_src, 1)
    net._record(f1, bob, 4, large_src, 1)
    net._record(f2, alice, 0, "int f2(void) { return 2; }", 1)

    # Populate knowledge with multiple topics, models, evidence, compiler flags, trials, and review metadata.
    net.knowledge.share(
        alice,
        "game",
        "Use struct assignment for grouped loads instead of separate field copies.",
        evidence="Checked on f1 with -O2 -mips2 and trial 0123456789abcdef0123 plus candidate fedcba9876543210abcd",
    )
    net.knowledge.share(
        bob,
        "game",
        "Avoid float to unsigned conversion without a 2^31 bias check.",
        evidence="Observed in f2 with -g2",
    )
    store = net.project_store(pid)
    kids = [r["id"] for r in store.all("SELECT id FROM knowledge WHERE project_id=? ORDER BY id", pid)]
    assert len(kids) == 2
    with store.tx() as db:
        db.execute(
            "INSERT OR IGNORE INTO knowledge_support(knowledge_id, agent_id, model, created_at) VALUES(?,?,?,?)",
            (kids[0], bob.id, "claude-opus", time.time()),
        )
        db.execute(
            "INSERT OR REPLACE INTO settings VALUES(?, ?)",
            (
                f"knowledge-trials:{pid}:{kids[0]}",
                json.dumps([
                    {
                        "id": "fedcba9876543210abcd",
                        "function": "f1",
                        "compiler": "gcc-2.7.2",
                        "flags": "-O2",
                        "exact": False,
                        "score": 12,
                    }
                ]),
            ),
        )
        db.execute(
            "INSERT OR REPLACE INTO settings VALUES(?, ?)",
            (f"knowledge-review:{pid}:{kids[1]}", json.dumps({"model": "gpt-5", "agent": "alice"})),
        )
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='compiler_trial_evidence'").fetchone():
            db.execute(
                "INSERT OR REPLACE INTO compiler_trial_evidence(id, project_id, function_id, record) VALUES(?,?,?,?)",
                (
                    "0123456789abcdef0123",
                    pid,
                    f2["id"],
                    json.dumps({"compiler": "ido-7.1", "flags": "-O2", "result": {"score": 0, "exact": True}}),
                ),
            )
    net.knowledge.set_auto("game", True)

    decomp_dir = tmp_path / ".decomp"
    decomp_dir.mkdir(exist_ok=True)
    mcp, _manager, security, _ = build(net, decomp_dir, PORT, SECRET)
    net.autosave.close()
    py_app = TestClient(
        mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
        base_url=f"http://127.0.0.1:{PORT}",
        headers=WINDOW,
    )

    attempts_py = py_app.get("/api/attempt-history?slug=game&function=f1").json()
    assert len(attempts_py["attempts"]) == 2
    newest_id = attempts_py["attempts"][0]["id"]
    oldest_id = attempts_py["attempts"][1]["id"]

    paths = [
        "/api/knowledge?slug=game",
        "/api/attempt-history?slug=game&function=f1",
        f"/api/attempt-history?slug=game&function=f1&before={newest_id}",
        f"/api/attempt-history?slug=game&function=f1&attempt={newest_id}",
        f"/api/attempt-history?slug=game&function=f1&attempt={oldest_id}",
        "/api/stats?slug=game",
    ]

    store_path = Path(net.store.path)
    db_dir = store_path.parent
    catalog_link = db_dir / "decomp.db"
    if not catalog_link.exists():
        catalog_link.symlink_to(store_path)

    with fake_app() as upstream:
        gw = _start_gateway(tmp_path, upstream.port, db_dir)
        try:
            before_count = _read_by_db(gw)
            for path in paths:
                expected = py_app.get(path)
                assert expected.status_code == 200, (path, expected.text)
                actual = _window_get(gw, path)
                assert actual.status_code == 200, (path, actual.text)
                assert actual.json() == expected.json(), f"parity mismatch on {path}"
            assert _read_by_db(gw) == before_count + len(paths)
            assert upstream.seen == []

            # Verify fallback to upstream when auth fails, Origin is present, or query is invalid.
            bad_secret = _window_get(gw, "/api/knowledge?slug=game", headers={"User-Agent": "Mozilla/5.0"})
            assert bad_secret.status_code == 404 or bad_secret.json().get("from") == "app"
            with_origin = _window_get(
                gw,
                "/api/knowledge?slug=game",
                headers={"Origin": f"http://127.0.0.1:{gw.window_port}"},
            )
            assert with_origin.status_code == 404 or with_origin.json().get("from") == "app"
            assert _read_by_db(gw) == before_count + len(paths)
        finally:
            gw.stop()


def test_window_db_projects_brief_and_reimport_history_parity(tmp_path):
    from decompnet.app import window_reads
    from decompnet.app.reimport_history import archive
    from decompnet.app.server import build

    net, pid = _game(tmp_path, [("f1", 4, "open"), ("f2", 6, "matched")])
    alice, _ = net.local_agent("alice")
    bob, _ = net.local_agent("bob")
    f1 = net._function("f1", "game")
    f2 = net._function("f2", "game")

    # Add a second named PS1 project to verify ordering and non-serial PS1 handling.
    with net.store.tx() as db:
        db.execute(
            "INSERT INTO projects(slug, name, root, arch, config) VALUES(?, ?, ?, ?, ?)",
            ("ps1-game", "Named PS1 Game", str(tmp_path / "ps1"), "mips",
             json.dumps({"platform": "ps", "rom": {"game_code": "SLUS-00001"}})),
        )

    # Populate context version + attempts, then archive them into reimport_attempt_history.
    store = net.project_store(pid)
    with store.tx() as db:
        db.execute(
            "INSERT INTO context_versions(project_id, version, header, unit) VALUES(?, ?, ?, ?)",
            (pid, 7, "typedef unsigned int u32;\n", ""),
        )
        aid1 = db.execute(
            "INSERT INTO attempts(function_id, agent_id, score, compiled, source, created_at, context_version) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (f1["id"], alice.id, 18, 1, "int f1(void) { return 1; }", 100.5, 7),
        ).lastrowid
        db.execute(
            "INSERT INTO attempt_hints(attempt_id, function_id, summary) VALUES(?, ?, ?)",
            (aid1, f1["id"], "check register allocation"),
        )
        db.execute(
            "INSERT INTO attempts(function_id, agent_id, score, compiled, source, created_at, context_version) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (f1["id"], bob.id, 4, 1, "int f1(void) { return 2; }", 101.5, None),
        )
        old_f1 = db.execute("SELECT * FROM functions WHERE id=?", (f1["id"],)).fetchone()
        assert archive(db, pid, old_f1, 2000.0) == 2
        db.execute("DELETE FROM attempts WHERE function_id=?", (f1["id"],))
        db.execute("DELETE FROM context_versions WHERE project_id=? AND version=?", (pid, 7))
        # Also test a second archived entry with no agent (e.g., anonymous attempt).
        db.execute(
            "INSERT INTO attempts(function_id, agent_id, score, compiled, source, created_at) "
            "VALUES(?, ?, ?, ?, ?, ?)",
            (f2["id"], None, 0, 1, "int f2(void) { return 0; }", 102.5),
        )
        old_f2 = db.execute("SELECT * FROM functions WHERE id=?", (f2["id"],)).fetchone()
        assert archive(db, pid, old_f2, 2001.0) == 1
        db.execute("DELETE FROM attempts WHERE function_id=?", (f2["id"],))

    decomp_dir = tmp_path / ".decomp"
    decomp_dir.mkdir(exist_ok=True)
    mcp, _manager, security, _ = build(net, decomp_dir, PORT, SECRET)
    net.autosave.close()
    py_app = TestClient(
        mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
        base_url=f"http://127.0.0.1:{PORT}",
        headers=WINDOW,
    )

    reimport_list_py = window_reads.reimport_attempt_history(net, "game", {})
    assert len(reimport_list_py["attempts"]) == 3
    newest_id = reimport_list_py["attempts"][0]["id"]
    oldest_id = reimport_list_py["attempts"][-1]["id"]

    expected_by_path = {
        "/api/projects?brief=1": py_app.get("/api/projects?brief=1").json(),
        "/api/reimport-attempt-history?slug=game": reimport_list_py,
        f"/api/reimport-attempt-history?slug=game&before={newest_id}": window_reads.reimport_attempt_history(
            net, "game", {"before": str(newest_id)}
        ),
        f"/api/reimport-attempt-history?slug=game&attempt={oldest_id}": window_reads.reimport_attempt_history(
            net, "game", {"attempt": str(oldest_id)}
        ),
        f"/api/reimport-attempt-history?slug=game&attempt={newest_id}": window_reads.reimport_attempt_history(
            net, "game", {"attempt": str(newest_id)}
        ),
    }

    store_path = Path(net.store.path)
    db_dir = store_path.parent
    catalog_link = db_dir / "decomp.db"
    if not catalog_link.exists():
        catalog_link.symlink_to(store_path)

    with fake_app() as upstream:
        gw = _start_gateway(tmp_path, upstream.port, db_dir)
        try:
            before_count = _read_by_db(gw)
            for path, expected in expected_by_path.items():
                actual = _window_get(gw, path)
                assert actual.status_code == 200, (path, actual.text)
                assert actual.json() == expected, f"parity mismatch on {path}"
            assert _read_by_db(gw) == before_count + len(expected_by_path)
            assert upstream.seen == []

            # Non-brief /api/projects falls back cleanly to upstream app.
            non_brief = _window_get(gw, "/api/projects")
            assert non_brief.status_code == 200 and non_brief.json()["from"] == "app"
            assert _read_by_db(gw) == before_count + len(expected_by_path)

            # Serial-only PS2 project falls back cleanly to upstream so Python can resolve Redump title.
            with net.store.tx() as db:
                db.execute(
                    "INSERT INTO projects(slug, name, root, arch, config) VALUES(?, ?, ?, ?, ?)",
                    ("ps2-serial", "SLUS-20001", str(tmp_path / "ps2"), "mips",
                     json.dumps({"platform": "ps2", "rom": {"game_code": "SLUS-20001"}})),
                )
            serial_fallback = _window_get(gw, "/api/projects?brief=1")
            assert serial_fallback.status_code == 200 and serial_fallback.json()["from"] == "app"
            assert _read_by_db(gw) == before_count + len(expected_by_path)
        finally:
            gw.stop()
