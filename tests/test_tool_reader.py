"""Read-only tools answered by a process of their own (app/tool_reader.py), exactly as the app answers them."""
import json
import time

import httpx
import pytest

from decompnet.app import tool_reader, tool_reader_worker, tools
from tests.test_agent_workflow_efficiency import game
from tests.test_deep_judge_plan import demo  # noqa: F401  (the fixture)

HEADERS = {"Accept": "application/json, text/event-stream"}


def call(reader, token, name, arguments=None):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments or {}}}
    reply = httpx.post(reader.url, json=body, headers=HEADERS | {"Authorization": f"Bearer {token}"}, timeout=60)
    reply.raise_for_status()
    result = reply.json()["result"]
    return result["content"][0]["text"], result.get("isError", False)


@pytest.fixture
def served(tmp_path):
    net, worker, fn = game(tmp_path)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET vram=0x80001000")
    agent, token = net.local_agent("reader-helper")
    routes = {"assignments": {str(agent.id): "game"}, "manual": {}, "app_only": [], "tasks": {}, "busy": []}
    reports = []
    reader = tool_reader.Reader(net, tmp_path / "internal")
    reader.start()
    reader.attach(lambda: routes | {"at": time.time()}, reports.append)
    deadline = time.time() + 90
    while reader.process is None and time.time() < deadline:  # set once it prints LISTENING
        time.sleep(0.1)
    if reader.process is None:
        pytest.fail(f"the reader didn't start: {(tmp_path / 'internal' / 'logs' / 'tool-reader.log').read_text()}")
    reader.changed()
    time.sleep(0.3)
    yield net, agent, token, routes, reports, reader
    reader.stop()


def test_answers_as_the_app_does_and_reports_each_call(served):
    net, agent, token, _, reports, reader = served
    net.claim_row(agent, "game", "f")
    for name, arguments in [("get_claims", {}), ("list_functions", {}), ("get_function", {"function": "f"}),
                            ("project_info", {"detail": False})]:
        text, error = call(reader, token, name, arguments)
        assert not error and tool_reader.DECLINED not in text, (name, text)
        assert text == tools.call(net, agent, "game", name, arguments), name
    deadline = time.time() + 5
    while len(reports) < 4 and time.time() < deadline:
        time.sleep(0.05)
    assert [r["call"]["name"] for r in reports] == ["get_claims", "list_functions", "get_function", "project_info"]
    assert reports[0]["call"]["agent_id"] == agent.id and reports[0]["call"]["slug"] == "game"
    assert json.loads(reports[0]["call"]["content"])["claims"][0]["function"] == "f"


def test_sees_what_the_app_changes_after_it_started(served):
    net, agent, token, *_, reader = served
    assert json.loads(call(reader, token, "get_claims")[0])["claims"] == []
    net.claim_row(agent, "game", "f")
    assert [c["function"] for c in json.loads(call(reader, token, "get_claims")[0])["claims"]] == ["f"]


def test_errors_are_the_apps_errors(served):
    net, agent, token, *_, reader = served
    text, error = call(reader, token, "get_function", {"function": "no_such_function"})
    assert error and tool_reader.DECLINED not in text
    # (the app's MCP endpoint puts the same "Error executing tool" before it)
    app = tools.call(net, agent, "game", "get_function", {"function": "no_such_function"}).removeprefix("error: ")
    assert text == f"Error executing tool get_function: {app}"


@pytest.mark.parametrize("case", ["not_a_reader_tool", "app_section", "app_only_helper", "busy_project",
                                  "stale_routes", "unknown_token", "detail"])
def test_declines_what_only_the_app_can_answer(served, case):
    net, agent, token, routes, reports, reader = served
    name, arguments = "get_claims", {}
    if case == "not_a_reader_tool":
        name, arguments = "last_diff", {"function": "f"}
    elif case == "app_section":
        name, arguments = "get_function", {"function": "f", "section": "candidate"}
    elif case == "detail":
        name, arguments = "project_info", {"detail": True}
    elif case == "app_only_helper":
        routes["app_only"] = [agent.id]
    elif case == "busy_project":
        routes["busy"] = ["game"]
    elif case == "unknown_token":
        token = "not-a-token"
    if case == "stale_routes":
        reader.routes = lambda: routes | {"at": time.time() - 60}
    reader.changed()
    time.sleep(0.3)
    text, error = call(reader, token, name, arguments)
    assert error and tool_reader.DECLINED in text
    time.sleep(0.2)
    assert reports == []


def test_never_synchronizes_saved_progress(served, monkeypatch):
    """The reader's engine reads the database; the app's own progress folder stays the app's."""
    net, agent, token, *_, reader = served
    log = reader.internal / "logs" / "tool-reader.log"
    call(reader, token, "list_functions")
    assert "Traceback" not in log.read_text()
    assert not (reader.internal / "progress").exists()


def test_the_app_keeps_transcript_budget_and_usage(tmp_path):
    from types import SimpleNamespace

    from decompnet.app import session_budget
    net, worker, fn = game(tmp_path)
    tools.build_mcp(net, lambda ctx: None)  # (the tool policy tables)
    budget = session_budget.start(net, worker.id, "game", {})
    recorded = []
    manager = SimpleNamespace(record_agent=lambda agent, slug, kind, value: recorded.append((agent.name, kind, value)))
    net.project_activity = SimpleNamespace(touch=lambda slug: recorded.append(("touch", slug)))
    tool_reader.apply_report(net, manager, {"call": {"agent_id": worker.id, "agent_name": worker.name, "slug": "game",
                                                     "name": "get_claims", "arguments": {}, "call_id": "c1",
                                                     "content": "abc", "timings": {"dispatch_ms": 1}}})
    assert budget.calls == 1 and budget.chars == 3
    assert [r[1] for r in recorded if r[0] == worker.name] == ["tool_request", "tool_response"]
    assert recorded[-1][2]["timings"]["reader"] is True
    assert net.store.one("SELECT calls FROM agent_tool_usage WHERE name='get_claims'")["calls"] == 1


def test_routes_name_helpers_with_app_only_state(tmp_path):
    from types import SimpleNamespace

    from decompnet.app import session_budget
    net, worker, fn = game(tmp_path)
    changes = []
    tool_reader.watch(net, lambda: changes.append(1))
    net.__dict__.setdefault("_pending_tool_handshakes", set()).add((worker.id, "game"))
    assert changes  # pushed at once, not within the second
    other, _ = net.local_agent("spent")
    budget = session_budget.start(net, other.id, "game", {"session_tool_limit": 1})
    budget.calls = 1
    manager = SimpleNamespace(assignments={worker.id: "game", other.id: "game"})
    snapshot = tool_reader.routes(net, manager, SimpleNamespace(data={}))
    assert set(snapshot["app_only"]) == {worker.id, other.id}
    assert snapshot["assignments"] == {str(worker.id): "game", str(other.id): "game"}


def test_a_rename_in_the_app_drops_the_readers_symbol_caches(tmp_path):
    net, worker, fn = game(tmp_path)
    service = tool_reader_worker.Service(net, lambda message: None)
    pid = net._project("game")["id"]
    service.fresh("game")
    net._syms[pid] = net._xrefs[pid] = "built before"
    service.fresh("game")
    assert net._syms[pid] == "built before"  # nothing changed: kept
    with net.store.tx() as db:
        db.execute("UPDATE functions SET name='g' WHERE name='f'")
    service.fresh("game")
    assert pid not in net._syms and pid not in net._xrefs


def test_stop_waits_for_a_killed_reader_to_go(tmp_path):
    """A reader that ignores end-of-file is killed and then waited for: until it has gone, Windows keeps its log open
    and the portable build's check could not remove its scratch home (WinError 32 on tool-reader.log)."""
    import subprocess

    calls = []

    class Stubborn:
        stdin = None

        def wait(self, timeout=None):
            calls.append(("wait", timeout))
            if len(calls) == 1:
                raise subprocess.TimeoutExpired("reader", timeout)
            return 0

        def kill(self):
            calls.append(("kill", None))

    reader = tool_reader.Reader(None, tmp_path)
    reader.process = Stubborn()
    reader.stop()
    assert calls == [("wait", 3), ("kill", None), ("wait", 5)]


def test_the_app_stops_its_reader_when_it_quits():
    from pathlib import Path

    from decompnet.app import cli
    source = Path(cli.__file__).read_text(encoding="utf-8")
    serving = source[source.index("    if headless:\n        try:\n            return _serve("):]
    assert serving.count("reader.stop()") == 2  # the headless server's exit and the window app's


def test_the_brief_of_a_function_the_helper_does_not_hold_is_the_apps(demo_reader):
    """get_function(section="brief") is most of what the gateway sent the app from get_function; for a function the
    helper doesn't hold it reads the databases alone, so this process answers it, off the app's interpreter: on the
    N64 demo, every function's brief (open, drafted, with saved C, matched) as the app gives it."""
    net, slug, agent, token, reader = demo_reader
    names = [r["name"] for r in net.project_store(slug).all("SELECT name FROM functions ORDER BY id LIMIT 12")]
    fn = net._function(names[0], slug)
    net._record(fn, agent, 7, f"int {fn['name']}(void) {{ return 0; }}", 1)  # (saved C: compiler warnings compiled)
    answered = 0
    for name in names:
        arguments = {"function": name, "section": "brief"}
        app = tools.call(net, agent, slug, "get_function", arguments)  # (makes a draft first, when one is due)
        text, error = call(reader, token, "get_function", arguments)
        if tool_reader.DECLINED in text:
            continue
        assert not error and text == app, name
        answered += 1
    assert answered >= len(names) - 1, answered
    other, _ = net.local_agent("other-helper")
    net.claim_row(other, slug, names[1])  # (held by someone else: still the reader's)
    arguments = {"function": names[1], "section": "brief"}
    assert call(reader, token, "get_function", arguments)[0] == tools.call(net, agent, slug, "get_function", arguments)


@pytest.fixture
def demo_reader(demo, tmp_path):  # noqa: F811
    net, slug, _ = demo
    agent, token = net.local_agent("reader-helper")
    routes = {"assignments": {str(agent.id): slug}, "manual": {}, "app_only": [], "tasks": {}, "busy": []}
    reader = tool_reader.Reader(net, tmp_path / "internal")
    reader.start()
    reader.attach(lambda: routes | {"at": time.time()}, lambda report: None)
    deadline = time.time() + 90
    while reader.process is None and time.time() < deadline:
        time.sleep(0.1)
    reader.changed()
    time.sleep(0.3)
    yield net, slug, agent, token, reader
    reader.stop()


@pytest.mark.parametrize("case", ["held", "diff", "searched"])
def test_a_brief_that_needs_the_app_is_the_apps(served, case):
    net, agent, token, routes, reports, reader = served
    fid = net._function("f", "game")["id"]
    if case == "held":
        net.claim_row(agent, "game", "f")
    elif case == "diff":
        routes["diffs"] = [[agent.id + 100, fid]]
    else:
        routes["searched"] = [fid]
    reader.changed()
    time.sleep(0.3)
    text, error = call(reader, token, "get_function", {"function": "f", "section": "brief"})
    assert error and tool_reader.DECLINED in text


def test_routes_name_functions_with_search_evidence(tmp_path):
    from types import SimpleNamespace
    net, *_ = game(tmp_path)
    net._search_evidence = {(7, "scope"): {}}
    routes = tool_reader.routes(net, SimpleNamespace(assignments={}), SimpleNamespace(data={}))
    assert routes["searched"] == [7]
