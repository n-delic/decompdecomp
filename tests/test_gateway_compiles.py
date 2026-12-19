"""compile_and_diff misses answered by the MCP gateway in Rust (gateway/src/compiles.rs, app/gateway_compiles.py), on the
N64 demo game: the gateway compiles, links and scores the candidate with the app's judge plan, scores it as the app's
judge does, records it once through the app, and leaves everything but a plain miss to the app."""
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from decompnet.app import gateway_writes, mcp_gateway, tool_reader, tools
from tests.test_deep_judge_plan import app_score, demo  # noqa: F401  (the fixture)
from tests.test_gateway_native import call, free_port

pytestmark = pytest.mark.skipif(mcp_gateway.built() is None,
                                reason="the gateway isn't built (cargo build --release in gateway/)")


def text_of(reply):
    return reply["result"]["content"][0]["text"]


def declines(s):
    return httpx.get(f"http://127.0.0.1:{s.gateway.port}/health", timeout=5, trust_env=False).json()["compiles_declined"]


def stub(fn, body=""):
    return f"void {fn['name']}(void) {{ {body} }}"


@pytest.fixture
def served(demo):  # noqa: F811
    net, slug, _ = demo
    agent, token = net.local_agent(f"compile-helper-{time.time_ns()}")
    store = net.project_store(slug)
    pid = net._project(slug)["id"]
    fn = store.one("SELECT * FROM functions WHERE project_id=? AND name='func_80000460' AND status='open'", pid)
    if fn is None or store.one("SELECT 1 FROM claims WHERE function_id=?", fn["id"]):
        pytest.skip("the demo's function is not open")
    # Stubs the app scores, best first: the first is compiled through the app (the saved best), the others are misses.
    scored = sorted((score, source) for source in (stub(fn), stub(fn, "return;"), stub(fn, "int i; for (i = 0; i < 3; i++) {}"),
                                                    f"int {fn['name']}(int a, int b) {{ return a * b + 3; }}",
                                                    f"int {fn['name']}(int a) {{ return a + 1; }}")
                    if (score := app_score(net, slug, fn["name"], source)) is not None)
    if len({score for score, _ in scored}) < 2:
        pytest.skip("the stubs do not score apart")
    net.claim_row(agent, slug, fn["name"])
    reached = []
    agents = {token: agent}

    def agent_of(ctx):
        return agents[(ctx.headers or {}).get("authorization", "").removeprefix("Bearer ")], slug

    mcp = tools.build_mcp(net, agent_of, observe=lambda a, s, kind, v: kind == "tool_request" and reached.append(v["name"]))
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(stateless_http=True, json_response=True),
                                           host="127.0.0.1", port=port, log_config=None))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    app = f"http://127.0.0.1:{port}/mcp"
    # the saved best: the machine draft, compiled through the app
    first = call(app, token, "compile_and_diff", {"function": fn["name"], "source": scored[0][1]})
    assert "score" in text_of(first), text_of(first)
    gateway = mcp_gateway.Gateway(mcp_gateway.built(), app, Path(tempfile.mkdtemp()) / "gateway.log")
    gateway.start()
    manager = SimpleNamespace(assignments={agent.id: slug})
    reports = []
    gateway.attach(lambda: tool_reader.routes(net, manager, SimpleNamespace(data={})), reports.append)
    deadline = time.time() + 120
    while time.time() < deadline:  # (the plan is made on a thread of its own)
        routes = tool_reader.routes(net, manager, SimpleNamespace(data={}))
        if str(fn["id"]) in routes["compiles"].get(str(agent.id), {}):
            break
        time.sleep(0.5)
    else:
        pytest.fail(f"no plan for {fn['name']}: {routes['compiles']} {routes['releases']}")
    gateway.changed()
    time.sleep(1.5)
    reached.clear()
    yield SimpleNamespace(net=net, slug=slug, agent=agent, token=token, app=app, gateway=gateway, fn=fn, scored=scored,
                          reached=reached, reports=reports, store=store)
    gateway.stop()
    server.should_exit = True
    net.project_store(slug).conn.execute("DELETE FROM claims WHERE agent_id=?", (agent.id,))
    net.project_store(slug).conn.commit()


def test_a_plain_miss_is_scored_and_recorded_without_the_app(served):
    s = served
    fn = s.store.one("SELECT * FROM functions WHERE id=?", s.fn["id"])
    expected, source = next((score, source) for score, source in s.scored if score > fn["best_score"])
    before = s.store.one("SELECT COUNT(*) n FROM attempts WHERE function_id=?", fn["id"])["n"]
    expires = s.store.one("SELECT expires_at FROM claims WHERE function_id=?", fn["id"])["expires_at"]
    reply = text_of(call(s.gateway.url, s.token, "compile_and_diff", {"function": fn["name"], "source": source}))
    assert s.reached == [], f"the app ran it: {declines(s)}"
    assert f"\nscore {expected} (" in reply and f"best so far {fn['best_score']}" in reply
    assert "claim_token=" in reply and "Move-on count: no better in 1/" in reply and "Candidate revision" in reply
    assert s.store.one("SELECT expires_at FROM claims WHERE function_id=?", fn["id"])["expires_at"] > expires
    pending = gateway_writes.pending(s.net, s.slug, s.agent.id)
    assert len(pending) == 1 and ":!compile:" in pending[0]
    deadline = time.time() + 5
    while not s.reports and time.time() < deadline:
        time.sleep(0.02)
    write = s.reports[-1]["call"]["write"]
    assert write["kind"] == "compile" and write["effect"] == pending[0]
    # the app's part: the attempt, once
    assert gateway_writes.apply(s.net, s.slug, pending[0])
    assert not gateway_writes.apply(s.net, s.slug, pending[0])
    assert gateway_writes.pending(s.net, s.slug, s.agent.id) == []
    rows = s.store.all("SELECT score,source,agent_id FROM attempts WHERE function_id=? ORDER BY id", fn["id"])
    assert len(rows) == before + 1 and (rows[-1]["score"], rows[-1]["source"], rows[-1]["agent_id"]) == (expected, source, s.agent.id)
    assert s.net._last_diffs.get((s.agent.id, fn["id"]))
    # the move-on count the reply gave is the app's, now that the attempt is recorded
    assert s.net.stall_note(fn["id"], s.agent.id).strip() in reply
    # the same source again is a repeat: the app's
    time.sleep(1.5)
    s.reached.clear()
    call(s.gateway.url, s.token, "compile_and_diff", {"function": fn["name"], "source": source})
    assert s.reached == ["compile_and_diff"]


@pytest.mark.parametrize("case", ["respaced", "repair_note", "owed"])
def test_what_is_not_a_plain_miss_is_the_apps(served, case):
    s = served
    fn = s.store.one("SELECT * FROM functions WHERE id=?", s.fn["id"])
    arguments = {"function": fn["name"], "source": s.scored[-1][1]}
    if case == "respaced":  # (the saved best with its spacing changed: a repeat the app's cache answers)
        arguments["source"] = "  " + s.scored[0][1] + "\n"
    elif case == "repair_note":
        arguments["repair_note"] = "trying the empty body"
    else:
        with s.store.tx() as db:
            db.execute("INSERT INTO settings(key,value) VALUES(?,?)", (f"gateway-release:{s.agent.id}:!compile:0:1", "{}"))
    try:
        call(s.gateway.url, s.token, "compile_and_diff", arguments)
        assert s.reached and s.reached[-1] == "compile_and_diff"
    finally:
        with s.store.tx() as db:
            db.execute("DELETE FROM settings WHERE key LIKE 'gateway-release:%'")
