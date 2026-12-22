"""Agents' function briefs and compiles in worker processes: the same answers as the app's, and the app's when no
worker can."""
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from decompnet import toolchains
from decompnet.app import tool_workers
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError

from .test_rom import built  # noqa: F401  (fixture that builds the demo ROM)

needs_demo = pytest.mark.skipif(toolchains.installed("gcc-2.7.2-kmc") is None or not shutil.which("ld.lld")
                                or not shutil.which("llvm-objcopy"), reason="needs the demo ROM's toolchain")
SLUG = "demo-quest-64"


def _home(built, tmp_path_factory, name):  # noqa: F811
    home = tmp_path_factory.mktemp(name)
    net = RomNetwork(home / "decomp.db", home)
    net.import_rom(built, confirmed=True, log=lambda *_: None)
    return net


@pytest.fixture(scope="module")
def net(built, tmp_path_factory):  # noqa: F811
    return _home(built, tmp_path_factory, "tool-workers")


def _started(net, count):
    pool = tool_workers.Pool(net, count)
    deadline = time.monotonic() + 60
    while pool.status()["running"] < count and time.monotonic() < deadline:
        time.sleep(0.2)
    assert pool.status()["running"] == count
    return pool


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
        while pool.status()["running"] < 2 and time.monotonic() < deadline:
            time.sleep(0.2)
        assert pool.status()["running"] == 2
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


def test_closing_the_pool_stops_workers_that_are_still_starting():
    """A Stop soon after startup: the workers have not said they are ready, and must not outlive the app."""
    spawned, entered, release = [], threading.Event(), threading.Event()

    def slow(_net):
        entered.set()
        release.wait(10)
        spawned.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE))
        return spawned[-1]

    pool = tool_workers.Pool(None, 1, spawn=slow)
    assert entered.wait(10)
    threading.Timer(0.2, release.set).start()  # close() is called while the process is being spawned
    pool.close()
    assert len(spawned) == 1 and all(process.poll() is not None for process in spawned)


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


DAMAGE = """typedef struct {
    u8 ent[0x1C];
    s32 hp;
    s16 invuln_timer;
    s16 state;
    s32 combo;
} Player;
extern Player D_8004AE34;

void func_80000808(s32 amount) {
    if (D_8004AE34.invuln_timer > 0) {
        return;
    }
    D_8004AE34.hp -= amount;
    if (D_8004AE34.hp <= 0) {
        D_8004AE34.hp = 0;
        D_8004AE34.state = 3;
    }
    D_8004AE34.invuln_timer = 60;
}"""


def _compiles(net, sources):
    """An agent's compile_and_diff calls as the tool layer makes them: its texts, then what the app keeps for it."""
    from decompnet.app import tools
    from decompnet.repair_feedback import track_matches
    agent, _ = net.local_agent("compiler-1")
    net.claim(agent, SLUG, "func_80000808", "easiest")
    texts = []
    for source, extra in sources:
        with track_matches(SLUG, agent.id) as matches:
            text = tools.HANDLERS["compile_and_diff"](net, agent, SLUG, function="func_80000808", source=source, **extra)
        texts.append((re.sub(r"lease expires in \d+ min", "", text), list(matches)))
    fn = net._function("func_80000808", SLUG)
    memory = tool_workers.unpack(tool_workers._state(net, agent, fn))["memory"]
    return texts, {name: len(entries) for name, (_, entries) in memory.items() if entries}, fn["status"]


@needs_demo
def test_workers_compile_as_the_app_does(built, tmp_path_factory):  # noqa: F811
    """The same compiles in two copies of a game: in the app, and in workers. Same texts and repair captures, the same
    memories kept in the app afterwards, and a match's follow-up done in the app."""
    near = DAMAGE.replace("invuln_timer = 60", "invuln_timer = 61")
    sources = [(near, {}), (near + "\n", {"repair_note": "tried a timer", "repair_category": "other"}),
               (near.replace("{", "{ @@@", 1), {}), (DAMAGE, {})]
    here = _home(built, tmp_path_factory, "compile-here")
    expected = _compiles(here, sources)
    there = _home(built, tmp_path_factory, "compile-there")
    matched = threading.Event()
    there.on_match = lambda proj, function_id, agent=None, *, after=True: matched.set()
    pool = _started(there, 2)
    try:
        there.tool_workers = pool
        got = _compiles(there, sources)
        assert pool.answered == len(sources) and pool.fell_back == 0
        assert matched.wait(30)  # the worker's match, followed up in the app
    finally:
        there.tool_workers = None
        pool.close()
    assert got == expected
    assert expected[2] == "matched" and "COMPILE ERROR" in expected[0][2][0]


def test_state_moves_only_the_helper_and_functions_memory():
    """A request carries the entries for its helper and function, and a reply replaces just those in the app."""
    from types import SimpleNamespace

    from decompnet.network import Agent
    agent, fn = Agent(7, "a", None), {"id": 70, "project_id": 3}

    def engine(**memory):
        net = SimpleNamespace(_last_diffs_lock=threading.Lock())
        net.__dict__.update(memory)
        return net

    app = engine(_agent_outcomes={(7, 70): "mine", (7, 71): "other function", (8, 70): "other helper"},
                 _patch_coached={(7, 70, 1.0), (8, 70, 1.0)}, _search_evidence={(70, "scope"): {"a": 1}, (71, "s"): {}},
                 _last_diffs={}, _generation={3: 5})
    worker = engine(_agent_outcomes={(7, 70): "stale", (9, 9): "kept"}, _last_diffs={})
    tool_workers._restore(worker, agent, fn, tool_workers._state(app, agent, fn))
    assert worker._agent_outcomes == {(9, 9): "kept", (7, 70): "mine"}
    assert worker._patch_coached == {(7, 70, 1.0)} and worker._search_evidence == {(70, "scope"): {"a": 1}}
    assert worker._generation == {3: 5}
    worker._agent_outcomes[(7, 70)] = "after the compile"
    worker._last_diffs[(7, 70)] = (["row"], "legend")
    del worker._search_evidence[(70, "scope")]
    tool_workers._restore(app, agent, fn, tool_workers._state(worker, agent, fn))
    assert app._agent_outcomes == {(7, 71): "other function", (8, 70): "other helper", (7, 70): "after the compile"}
    assert app._last_diffs == {(7, 70): (["row"], "legend")} and app._search_evidence == {(71, "s"): {}}



def test_state_and_restore_read_a_set_another_thread_changes(monkeypatch):
    """An error report: compile_and_diff failed with "Set changed size during iteration" in _restore, reading a memory
    set that has no lock while another thread added to it."""
    from types import SimpleNamespace

    from decompnet.network import Agent
    agent, fn = Agent(7, "a", None), {"id": 70, "project_id": 3}
    net = SimpleNamespace(_last_diffs_lock=threading.Lock(), _patch_coached={(7, 70, 1.0), (8, 70, 1.0)})
    added = iter(range(1000))

    def matcher(agent, fn):
        def busy(key):  # another thread's add, landing while the set is read
            net._patch_coached.add((9, 9, next(added)))
            return key[:2] == (7, 70)
        return {"_patch_coached": busy}
    monkeypatch.setattr(tool_workers, "_matcher", matcher)
    packed = tool_workers._state(net, agent, fn)
    tool_workers._restore(net, agent, fn, packed)
    assert (7, 70, 1.0) in net._patch_coached

# Memories the modules a compile runs through keep on the engine, which stay in the app: they are not per helper and
# function, or the work that keeps them is the app's (tools._dispatch, claims).
IN_APP = {
    "_agent_focus": "a focused helper's compile stays in the app (tool_workers._remote)",
    "_claim_packets": "per helper and project: claims are the app's",
    "_generation": "read only in a compile; carried with the request (tool_workers._state)",
    "_pending_repair_classifications": "tools._dispatch, in the app",
    "_pending_tool_handshakes": "tools._dispatch, in the app",
    "_progress_disturbed": "tools._dispatch, in the app",
}


def test_every_memory_a_compile_keeps_travels_with_it():
    """A new memory a compile keeps on the engine is either carried to and from the worker or said to stay in the app:
    otherwise a helper's next compile in another process would not see it."""
    root = Path(tool_workers.__file__).parent
    modules = ["tools.py", "agent_tokens.py", "agent_evidence.py", "guided_matching.py", "efficiency_feedback.py",
               "progress_rate.py", "search_evidence.py", "region_repairs.py", "native_compile_and_diff.py",
               "callee_frame_evidence.py", "engine/judging.py", "../release_receipts.py"]
    pattern = re.compile(r"""net\.__dict__\.(?:setdefault|get)\(\s*['"](_\w+)|getattr\(\s*(?:self\.)?net\s*,\s*['"](_\w+)"""
                         r"""|\bnet\.(_[a-z]\w*)\s*=(?!=)|net\.__dict__\[['"](_\w+)""")
    found = {next(name for name in names if name)
             for module in modules for names in pattern.findall((root / module).read_text(encoding="utf-8"))}
    known = set(tool_workers.AGENT_KEYED) | set(tool_workers.FUNCTION_KEYED) | set(IN_APP)
    assert found - known == set()


def test_a_focused_helpers_compile_stays_in_the_app(monkeypatch):
    from decompnet.app import focused_agents

    class Pool:
        def call(self, *_):
            raise AssertionError("a focused helper's compile went to a worker")

    class Net:
        links = {}
        tool_workers = Pool()

        def fork_slug(self, slug):
            return None

        def is_rom(self, proj):
            return True

        def project_row(self, slug, sync=True):
            return {"slug": slug}

    monkeypatch.setattr(focused_agents, "scope", lambda net, agent: {"function": "f"})
    assert tool_workers._remote(Net(), object(), "game", "f", {"kind": "compile_tool"}) is None
