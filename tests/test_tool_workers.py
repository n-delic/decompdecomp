"""Agents' function briefs built in worker processes: the same text as the app's, and the app's when no worker can."""
import shutil
import time

import pytest

from decompnet import toolchains
from decompnet.app import tool_workers
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError

from .test_rom import built  # noqa: F401  (fixture that builds the demo ROM)

needs_demo = pytest.mark.skipif(toolchains.installed("gcc-2.7.2-kmc") is None or not shutil.which("ld.lld")
                                or not shutil.which("llvm-objcopy"), reason="needs the demo ROM's toolchain")
SLUG = "demo-quest-64"


@pytest.fixture(scope="module")
def net(built, tmp_path_factory):  # noqa: F811
    home = tmp_path_factory.mktemp("tool-workers")
    net = RomNetwork(home / "decomp.db", home)
    net.import_rom(built, confirmed=True, log=lambda *_: None)
    return net


def functions(net, n=6):
    pid = net._project(SLUG)["id"]
    return [r["name"] for r in net.project_store(pid).all(
        "SELECT name FROM functions WHERE project_id=? ORDER BY n_insns DESC LIMIT ?", pid, n)]


@needs_demo
def test_workers_build_the_same_briefs_as_the_app(net, monkeypatch):
    agent, _ = net.local_agent("brief-reader")
    names = functions(net)
    fn = net._function(names[0], SLUG)
    net._last_diffs[(agent.id, fn["id"])] = ([("~", "addiu sp,sp,-24", "addiu sp,sp,-32")], "legend")
    expected = {name: net.get_function(name, SLUG, agent) for name in names}
    expected[None] = net.get_function(names[1], SLUG)
    pool = tool_workers.Pool(net, 2)
    try:
        deadline = time.monotonic() + 60
        while pool.status()["idle"] < 2 and time.monotonic() < deadline:
            time.sleep(0.2)
        assert pool.status()["idle"] == 2
        net.tool_workers = pool
        for name in names:
            assert tool_workers.brief(net, name, SLUG, agent) == expected[name]
        assert tool_workers.brief(net, names[1], SLUG, None) == expected[None]
        assert pool.answered == len(names) + 1 and pool.fell_back == 0
        with pytest.raises(NetworkError):  # the app's own refusal
            tool_workers.brief(net, "no_such_function", SLUG, agent)
    finally:
        net.tool_workers = None
        pool.close()


@needs_demo
def test_without_a_worker_the_app_builds_the_brief(net):
    agent, _ = net.local_agent("brief-reader")
    name = functions(net, 1)[0]
    expected = net.get_function(name, SLUG, agent)

    def broken(_net):
        raise OSError("cannot start")

    pool = tool_workers.Pool(net, 1, spawn=broken)
    try:
        net.tool_workers = pool
        assert tool_workers.brief(net, name, SLUG, agent) == expected
        assert pool.fell_back == 1
    finally:
        net.tool_workers = None
        pool.close()


@needs_demo
def test_a_worker_drops_a_projects_caches_when_its_layout_or_names_change(net):
    engine = tool_workers.Engine(net)
    name = functions(net, 1)[0]
    agent, _ = net.local_agent("brief-reader")
    request = {"kind": "brief", "function": name, "slug": SLUG, "agent": [agent.id, agent.name, agent.owner, agent.trusted],
               "last_diff": None}
    assert engine.answer(request)["ok"]
    pid = net._project(SLUG)["id"]
    net.xrefs(net._project(SLUG))
    assert pid in net._xrefs
    assert engine.answer(request)["ok"] and pid in net._xrefs  # nothing changed: kept
    store = net.project_store(pid)
    with store.tx() as db:
        db.execute("INSERT INTO read_revisions(kind,revision) VALUES('naming',1000) "
                   "ON CONFLICT(kind) DO UPDATE SET revision=revision+1")
    engine.answer(request)
    assert engine.seen[pid][2] == store.read_version("naming")


def test_a_pool_of_none_or_a_room_project_builds_in_the_app():
    calls = []

    class Net:
        links = {"linked": object()}
        tool_workers = object()

        def get_function(self, function, slug, agent):
            calls.append((function, slug))
            return "built here"

    assert tool_workers.brief(Net(), "f", "linked", None) == "built here"
    net = Net()
    net.tool_workers = None
    assert tool_workers.brief(net, "f", "game", None) == "built here"
    assert calls == [("f", "linked"), ("f", "game")]
