"""claim_function answered by the gateway from a claim the app prepared (app/claim_ahead.py), with the claim then
recorded by the app in the background (gateway/src/main.rs claim_from_here)."""
import socket
import threading
import time
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from decompnet.app import claim_ahead, mcp_gateway, tool_reader, tools
from tests.test_claims import _game


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def holder(net, name):
    row = net.store.one("SELECT c.agent_id FROM claims c JOIN functions f ON f.id=c.function_id WHERE f.name=?", name)
    return row["agent_id"] if row else None


def test_prepares_what_the_claim_would_take_without_claiming(tmp_path):
    # (a batch's neighbours are kept from the other helpers too: enough functions for both)
    net, _ = _game(tmp_path, [(name, 4 * (i + 1), "open") for i, name in enumerate("abcdefgh")])
    first, _ = net.local_agent("first")
    second, _ = net.local_agent("second")
    ahead = claim_ahead.Ahead(net, lambda: {first.id: "game", second.id: "game"})
    ahead.tick()
    prepared = ahead.routes()
    picks = {prepared[str(first.id)]["function"], prepared[str(second.id)]["function"]}
    assert len(picks) == 2, "two helpers are never prepared the same function"
    assert net.store.one("SELECT COUNT(*) AS n FROM claims")["n"] == 0
    entry = prepared[str(first.id)]
    assert entry["text"].startswith(f"## CLAIMED: game/{entry['function']}")
    assert claim_ahead.PENDING_TOKEN in entry["text"]
    # The app's own pick for the first helper is the one prepared for it.
    assert net.claim_row(first, "game")["name"] == entry["function"]
    ahead.tick()  # once the second helper's pick is taken by someone else, it gets another
    net.claim_row(net.local_agent("third")[0], "game", prepared[str(second.id)]["function"])
    ahead.tick()
    assert ahead.routes()[str(second.id)]["function"] not in picks


def test_leaves_focused_helpers_and_forks_to_the_app(tmp_path, monkeypatch):
    net, _ = _game(tmp_path, [("a", 4, "open")])
    agent, _ = net.local_agent("helper")
    net._agent_focus = {agent.id: {}}
    assert claim_ahead.prepare(net, agent.id, "game") is None
    net._agent_focus = {}
    monkeypatch.setattr(net, "fork_slug", lambda slug: "fork")
    assert claim_ahead.prepare(net, agent.id, "game") is None


def test_named_claim_can_decline_a_replacement(tmp_path):
    from decompnet.network import NetworkError

    net, _ = _game(tmp_path, [("a", 4, "open"), ("b", 8, "open")])
    first, _ = net.local_agent("first")
    second, _ = net.local_agent("second")
    net.claim_row(first, "game", "a")
    with pytest.raises(NetworkError, match="is claimed by first"):
        tools._invoke(net, second, "game", "claim_function", {"function": "a", "fallback": False})
    assert holder(net, "b") is None
    text = tools._invoke(net, second, "game", "claim_function", {"function": "a"})
    assert "## CLAIMED: game/b" in text
    assert holder(net, "a") == first.id
    assert holder(net, "b") == second.id


needs_gateway = pytest.mark.skipif(mcp_gateway.built() is None,
                                        reason="the gateway isn't built (cargo build --release in gateway/)")


@pytest.fixture
def served(tmp_path):
    net, _ = _game(tmp_path, [("a", 4, "open"), ("b", 8, "open"), ("c", 12, "open")])
    agent, token = net.local_agent("helper")
    other, other_token = net.local_agent("other")
    agents = {token: agent, other_token: other}
    reached = []

    def agent_of(ctx):
        auth = (ctx.headers or {}).get("authorization", "")
        return agents[auth.removeprefix("Bearer ")], "game"

    def observe(a, s, kind, v):
        if kind == "tool_request":
            reached.append((a.id, v["name"], v.get("arguments")))
    mcp = tools.build_mcp(net, agent_of, observe=observe)
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(mcp.streamable_http_app(stateless_http=True, json_response=True),
                                           host="127.0.0.1", port=port, log_config=None))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    gateway = mcp_gateway.Gateway(mcp_gateway.built(), f"http://127.0.0.1:{port}/mcp", tmp_path / "gateway.log",
                                  journal=tmp_path / "journal.jsonl")
    gateway.start()
    manager = SimpleNamespace(assignments={agent.id: "game", other.id: "game"})
    net._claims_ahead = claim_ahead.Ahead(net, lambda: dict(manager.assignments))
    net._claims_ahead.tick()
    gateway.attach(lambda: tool_reader.routes(net, manager, SimpleNamespace(data={})), lambda message: None)
    time.sleep(0.3)
    yield SimpleNamespace(net=net, agent=agent, token=token, other=other, other_token=other_token,
                          gateway=gateway, reached=reached, ahead=net._claims_ahead)
    gateway.stop()
    server.should_exit = True


def call(url, token, name, arguments):
    body = {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    reply = httpx.post(url, json=body, timeout=30, headers={"Authorization": f"Bearer {token}",
                                                            "Accept": "application/json, text/event-stream"})
    reply.raise_for_status()
    return reply.json()["result"]["content"][0]["text"]


def wait(condition, seconds=10):
    deadline = time.time() + seconds
    while not (met := condition()) and time.time() < deadline:
        time.sleep(0.05)
    return met


@needs_gateway
def test_hands_over_the_prepared_claim_and_the_app_records_it(served):
    prepared = served.ahead.routes()[str(served.agent.id)]
    text = call(served.gateway.url, served.token, "claim_function", {})
    assert text == prepared["text"]
    assert wait(lambda: holder(served.net, prepared["function"]) == served.agent.id)
    assert [args["function"] for _, name, args in served.reached if name == "claim_function"] == [prepared["function"]]
    # get_claims (answered by the gateway itself) has the token once the claim is recorded.
    assert prepared["function"] in call(served.gateway.url, served.token, "get_claims", {})
    # Holding it, the helper's next plain claim goes to the app (which says it still holds it).
    served.reached.clear()
    call(served.gateway.url, served.token, "claim_function", {})
    assert any(name == "claim_function" and args == {"function": "", "strategy": "", "count": 1}
               or name == "claim_function" and not (args or {}).get("function")
               for _, name, args in served.reached)


@needs_gateway
@pytest.mark.parametrize("arguments", [{"function": "c"}, {"strategy": "hardest"}, {"count": 5}])
def test_a_named_function_strategy_or_large_batch_goes_to_the_app(served, arguments):
    text = call(served.gateway.url, served.token, "claim_function", arguments)
    assert "being recorded" not in text
    assert any(name == "claim_function" for _, name, _ in served.reached)


@needs_gateway
def test_named_claim_with_fallback_disabled_reports_only_the_conflict(served):
    served.net.claim_row(served.other, "game", "a")
    text = call(served.gateway.url, served.token, "claim_function", {"function": "a", "fallback": False})
    assert "is claimed by other" in text
    assert "## CLAIMED" not in text
    assert holder(served.net, "a") == served.other.id
    assert holder(served.net, "b") is None
    assert holder(served.net, "c") is None


@needs_gateway
def test_a_claim_the_app_refuses_is_reported_on_the_next_reply(served, monkeypatch):
    """The app records the handed-over claim with its own checks. One it refuses (another helper took the function
    in the moment between) comes back at the top of the
    helper's next reply, with the function the app gave it instead."""
    from decompnet.network import NetworkError
    prepared = served.ahead.routes()[str(served.agent.id)]

    claim = served.net.claim

    def taken(agent, project=None, function=None, strategy="easiest"):
        if function == prepared["function"]:
            raise NetworkError(f"{function} is claimed by other for another 5 min")
        return claim(agent, project, function, strategy)
    monkeypatch.setattr(served.net, "claim", taken)
    assert call(served.gateway.url, served.token, "claim_function", {}) == prepared["text"]
    replies = []
    assert wait(lambda: replies.append(call(served.gateway.url, served.token, "get_claims", {})) or
                "finished your earlier claim_function call" in replies[-1])
    assert "is claimed by other" in replies[-1] and "## CLAIMED" in replies[-1], replies[-1]


def test_a_helper_whose_project_is_gone_does_not_stop_the_others(tmp_path, caplog):
    """A helper still listed for a removed project made every round raise ("not in the catalog"), every two
    seconds: no other helper had a claim prepared, and the log filled with the traceback."""
    import logging

    net, _ = _game(tmp_path, [("a", 4, "open"), ("b", 8, "open")])
    live, _ = net.local_agent("live")
    orphan, _ = net.local_agent("orphan")
    ahead = claim_ahead.Ahead(net, lambda: {orphan.id: "removed-game", live.id: "game"})
    with caplog.at_level(logging.INFO, logger=claim_ahead.log.name):
        ahead.tick()
        ahead.tick()
    routes = ahead.routes()
    assert str(live.id) in routes, "the other helper still gets its claim prepared"
    assert str(orphan.id) not in routes
    said = [r for r in caplog.records if "Not preparing claims" in r.getMessage()]
    assert len(said) == 1, "said once, not every round"


def test_a_shared_read_still_being_built_waits_for_the_next_round(tmp_path, monkeypatch):
    """The SDK prints another thread was still building (read_cache.ReadPending) ended the whole round with a
    logged "Preparing claims failed"; that helper's claim is now left to the app until the next round."""
    from decompnet.read_cache import ReadPending

    net, _ = _game(tmp_path, [("a", 4, "open"), ("b", 8, "open")])
    busy, _ = net.local_agent("busy")
    live, _ = net.local_agent("live")
    real = claim_ahead.prepare

    def prepare(net_, agent_id, slug, taken=()):
        if agent_id == busy.id:
            raise ReadPending("Shared metadata is still being prepared. Try again shortly.")
        return real(net_, agent_id, slug, taken)

    monkeypatch.setattr(claim_ahead, "prepare", prepare)
    ahead = claim_ahead.Ahead(net, lambda: {busy.id: "game", live.id: "game"})
    ahead.tick()
    routes = ahead.routes()
    assert str(live.id) in routes and str(busy.id) not in routes


def _normalized(text):
    """A receipt without its token lines (a prepared one says the token is being recorded) or lease times."""
    import re
    text = re.sub(r"(?m)^claim_token: .*$", "claim_token", text)
    text = re.sub(r"; claim_token=[0-9a-f]+|; get_claims\(\) recovers its current claim_token", "", text)
    return re.sub(r"lease expires in [^\n]*", "lease", text)


@pytest.mark.parametrize("count", [2, 3, 4])
def test_a_prepared_batch_is_the_batch_the_app_would_claim(tmp_path, count):
    """Every helper asks for claim_function(count=4) (the app's own prompt says to), and prepared claims were only for
    count 1: the gateway gave none, and every claim waited for the busy app."""
    net, _ = _game(tmp_path, [("a", 4, "open"), ("b", 8, "open"), ("c", 12, "open"), ("d", 16, "open"),
                              ("big", 400, "open")])
    agent, _ = net.local_agent("helper")
    entry = claim_ahead.prepare(net, agent.id, "game")
    batch = entry["batches"][str(count)]
    assert net.store.one("SELECT COUNT(*) AS n FROM claims")["n"] == 0
    app = tools._invoke(net, agent, "game", "claim_function", {"count": count})
    held = [r["name"] for r in net.store.all(
        "SELECT f.name FROM claims c JOIN functions f ON f.id=c.function_id WHERE c.agent_id=?", agent.id)]
    assert sorted(held) == sorted(batch["functions"])
    assert _normalized(batch["text"]) == _normalized(app)
    assert claim_ahead.PENDING_TOKEN in batch["text"]


def test_a_big_first_function_comes_alone_as_the_app_says(tmp_path):
    net, _ = _game(tmp_path, [("big", 400, "open"), ("bigger", 500, "open")])
    agent, _ = net.local_agent("helper")
    entry = claim_ahead.prepare(net, agent.id, "game")
    batch = entry["batches"]["4"]
    app = tools._invoke(net, agent, "game", "claim_function", {"count": 4})
    assert batch["functions"] == ["big"]
    assert _normalized(batch["text"]) == _normalized(app)
    assert app.startswith("Requested 4 functions; returned 1 because it exceeds")


def test_two_helpers_never_share_a_prepared_batch(tmp_path):
    net, _ = _game(tmp_path, [(f"f{i}", 4 + i, "open") for i in range(8)])
    first, _ = net.local_agent("first")
    second, _ = net.local_agent("second")
    ahead = claim_ahead.Ahead(net, lambda: {first.id: "game", second.id: "game"})
    ahead.tick()
    routes = ahead.routes()
    mine = set(routes[str(first.id)]["batches"]["4"]["functions"])
    theirs = set(routes[str(second.id)]["batches"]["4"]["functions"])
    assert len(mine) == len(theirs) == 4 and not mine & theirs


def test_a_batch_named_by_the_gateway_is_claimed_as_a_batch(tmp_path):
    """The gateway records a handed-over batch as claim_function(function="a, b, c"): the first by name and its
    neighbours picked as any batch's are."""
    net, _ = _game(tmp_path, [("a", 4, "open"), ("b", 8, "open"), ("c", 12, "open"), ("d", 16, "open")])
    agent, _ = net.local_agent("helper")
    text = tools._invoke(net, agent, "game", "claim_function", {"function": "a, b, c"})
    assert text.splitlines()[0] == "## CLAIMED 3 small functions: a, b, c"
    assert {holder(net, name) for name in "abc"} == {agent.id} and holder(net, "d") is None


def test_a_comma_in_a_real_name_still_claims_that_one_function(tmp_path):
    net, _ = _game(tmp_path, [("Map<int, int>::find", 4, "open"), ("b", 8, "open")])
    agent, _ = net.local_agent("helper")
    text = tools._invoke(net, agent, "game", "claim_function", {"function": "Map<int, int>::find"})
    assert "## CLAIMED: game/Map<int, int>::find" in text and holder(net, "b") is None


@needs_gateway
def test_hands_over_the_prepared_batch_and_the_app_records_it(served):
    for name, n in (("d", 16), ("e", 20)):
        with served.net.store.tx() as db:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,unit) VALUES(1,?,?,?,'open','a')",
                       (name, n * 4, n))
    served.ahead.tick()
    time.sleep(1.2)  # the routes the gateway has are rebuilt at most once a second
    prepared = served.ahead.routes()[str(served.agent.id)]["batches"]["4"]
    text = call(served.gateway.url, served.token, "claim_function", {"count": 4})
    assert text == prepared["text"]
    assert len(prepared["functions"]) > 1
    assert wait(lambda: all(holder(served.net, n) == served.agent.id for n in prepared["functions"]))
    assert [args["function"] for _, name, args in served.reached if name == "claim_function"] == [
        ", ".join(prepared["functions"])]
    # The app's record matched what was given: nothing comes back at the top of the next reply.
    time.sleep(0.5)
    assert "finished your earlier" not in call(served.gateway.url, served.token, "get_claims", {})
