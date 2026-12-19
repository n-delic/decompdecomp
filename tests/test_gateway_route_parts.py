"""The routes the app sends the MCP gateway every second (tool_reader.routes, cached=True) read the databases on a
thread of their own: in a busy app the reads made one build take longer than the gateway's STALE_SECONDS, and then the
gateway left every call to the app."""
import time
from types import SimpleNamespace

from decompnet import store as storemod
from decompnet.app import tool_reader
from tests.test_agent_workflow_efficiency import game


def wait_for(check, seconds=5):
    deadline = time.time() + seconds
    while not check() and time.time() < deadline:
        time.sleep(0.02)
    return check()


def test_routes_sent_every_second_read_no_database_after_the_first(tmp_path, monkeypatch):
    net, _worker, _fn = game(tmp_path)
    agent, _token = net.local_agent("route-helper")
    manager = SimpleNamespace(assignments={agent.id: "game"})
    settings = SimpleNamespace(data={})
    first = tool_reader.routes(net, manager, settings, cached=True)
    assert set(first["projects"]) == {"game"}
    assert first == {**tool_reader.routes(net, manager, settings), "at": first["at"]}
    reads = []
    original = storemod.Store._read
    monkeypatch.setattr(storemod.Store, "_read", lambda self, *a, **k: reads.append(a[0]) or original(self, *a, **k))
    tool_reader.routes(net, manager, settings, cached=True)
    assert reads == []  # the parts built a moment ago
    # Older than PARTS_SECONDS: the last parts go now, and new ones are built in the background.
    monkeypatch.setattr(tool_reader, "PARTS_SECONDS", 0.0)
    tool_reader.routes(net, manager, settings, cached=True)
    assert wait_for(lambda: reads and not net._route_parts["building"])


def test_a_helper_new_since_the_last_parts_is_left_to_the_app_until_they_are_rebuilt(tmp_path, monkeypatch):
    net, _worker, _fn = game(tmp_path)
    agent, _token = net.local_agent("route-helper")
    settings = SimpleNamespace(data={})
    assert tool_reader.routes(net, SimpleNamespace(assignments={}), settings, cached=True)["projects"] == {}
    manager = SimpleNamespace(assignments={agent.id: "game"})
    routes = tool_reader.routes(net, manager, settings, cached=True)
    # Named in the assignments at once, its project's facts not yet: the gateway declines what its routes don't name.
    assert routes["assignments"] == {str(agent.id): "game"} and routes["projects"] == {}
    monkeypatch.setattr(tool_reader, "PARTS_SECONDS", 0.0)
    tool_reader.routes(net, manager, settings, cached=True)
    assert wait_for(lambda: "game" in tool_reader.routes(net, manager, settings, cached=True)["projects"])


def test_a_helper_that_left_loses_its_project_and_releases_at_once(tmp_path):
    net, _worker, _fn = game(tmp_path)
    agent, _token = net.local_agent("route-helper")
    settings = SimpleNamespace(data={})
    tool_reader.routes(net, SimpleNamespace(assignments={agent.id: "game"}), settings, cached=True)
    routes = tool_reader.routes(net, SimpleNamespace(assignments={}), settings, cached=True)
    assert routes["projects"] == {} and routes["releases"] == {} and routes["hidden"] == {}
