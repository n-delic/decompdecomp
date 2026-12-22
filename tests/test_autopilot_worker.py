"""Autopilot in a process of its own (app/autopilot_worker.py): the app mirrors its progress, Stop and the foreground
promotion reach it, and what follows a match runs in the app."""
import json
import shutil
import sys
import textwrap
import threading
import time
from types import SimpleNamespace

import pytest

from decompnet import toolchains
from decompnet.app import autopilot_worker, restore_effects

from .test_rom import built  # noqa: F401  (fixture that builds the demo ROM)


def _state(**extra):
    return {"state": "running", "tried": 0, "matched": 0, "phase": "queued", "stop": threading.Event(),
            "_foreground": threading.Event(), "_pending": set(), **extra}


class _Net:
    def __init__(self):
        self.matches, self.improvements = [], []
        self.proj = {"id": 7, "slug": "game"}
        self.store = SimpleNamespace(one=lambda *_: self.proj)

    def project_store(self, pid):
        return self.store

    def on_match(self, proj, fid, agent=None, *, after=True):
        self.matches.append((proj["slug"], fid, agent, after))

    def on_improvement(self, proj, fid):
        self.improvements.append((proj["slug"], fid))


def test_the_app_mirrors_the_childs_status_and_runs_what_follows_a_match(monkeypatch):
    net, state = _Net(), _state()
    assert not autopilot_worker.handle(net, state, {"kind": "status", "pending": [1, 2, 3],
                                                    "fields": {"phase": "drafts", "tried": 0, "state": "x"}})
    assert state["phase"] == "drafts" and state["state"] == "running" and state["_pending"] == {1, 2, 3}
    autopilot_worker.handle(net, state, {"kind": "status", "taken": [1], "fields": {"tried": 1, "matched": 1}})
    assert state["_pending"] == {2, 3} and state["tried"] == 1
    autopilot_worker.handle(net, state, {"kind": "match", "pid": 7, "fid": 1, "after": False})
    autopilot_worker.handle(net, state, {"kind": "improvement", "pid": 7, "fid": 2})
    queued = []
    monkeypatch.setattr(restore_effects, "_queue", lambda n, pid, pending: queued.append((pid, pending)))
    autopilot_worker.handle(net, state, {"kind": "effects", "pid": 7, "matched": [4], "improved": [5]})
    assert net.matches == [("game", 1, None, False)] and net.improvements == [("game", 2)]
    assert queued == [(7, {"slug": "game", "matched": {4}, "improved": {5}, "incremental": True})]
    assert autopilot_worker.handle(net, state, {"kind": "done", "state": "done", "fields": {"tried": 3}})
    assert state["state"] == "done" and state["tried"] == 3 and state["_pending"] == set()


def test_the_child_runs_autopilot_and_forwards_its_matches(monkeypatch):
    sent = []
    proj = {"id": 7, "slug": "game"}

    class Net:
        autopilots = {}
        twins = SimpleNamespace(_full_running=lambda slug: False)
        progress = None
        forks = SimpleNamespace(autopilot_one=object())

        def _autopilot_work(self, slug, ids, state, workers, try_one):
            assert ids == [1, 2] and workers == (3, 4) and try_one is None and state["_foreground"].is_set()
            state["phase"], state["_pending"] = "drafts", {1, 2}
            time.sleep(autopilot_worker.STATUS_SECONDS * 1.5)
            state["_pending"].discard(1)
            state["tried"] = 1
            self.on_match(proj, 1, SimpleNamespace(name="autopilot"))  # outside a lane: sent at once
            time.sleep(autopilot_worker.STATUS_SECONDS * 1.5)
            state["state"] = "done"

    monkeypatch.setattr(autopilot_worker, "configure", lambda net, settings: None)
    net = Net()
    state = autopilot_worker.serve(net, {"slug": "game", "ids": [1, 2], "workers": [3, 4], "foreground": True},
                                   _Blocking(), sent.append)
    assert state["state"] == "done"
    kinds = [m["kind"] for m in sent]
    assert kinds[-1] == "done" and sent[-1]["fields"]["tried"] == 1 and sent[-1]["state"] == "done"
    assert {"kind": "match", "pid": 7, "fid": 1, "after": True} in sent
    assert [m["pending"] for m in sent if "pending" in m][-1] == [1, 2]
    assert [1] in [m.get("taken") for m in sent]


class _Blocking:
    """A pipe from the app that sends nothing until the test ends."""
    def __iter__(self):
        return self

    def __next__(self):
        time.sleep(3600)


CHILD = textwrap.dedent("""
    import json, sys, time
    start = json.loads(sys.stdin.readline())
    assert start["action"] == "start" and start["ids"] == [5]
    def say(m):
        sys.stdout.write(json.dumps(m) + "\\n"); sys.stdout.flush()
    say({"kind": "status", "fields": {"phase": "drafts", "total": 1}, "pending": [5]})
    for line in sys.stdin:
        action = json.loads(line)["action"]
        say({"kind": "status", "fields": {"heard": action}})
        if action == "stop":
            say({"kind": "done", "state": "stopped", "fields": {"tried": 0}})
            break
""")


def test_stop_and_the_foreground_reach_the_child():
    import subprocess

    def spawn(net, slug):
        return subprocess.Popen([sys.executable, "-c", CHILD], stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    net, state = SimpleNamespace(permuter=None), _state(_fork=None, no_drafts="")
    heard = []

    def operate():
        while state.get("phase") != "drafts":
            time.sleep(0.01)
        heard.append(dict(state))
        state["_foreground"].set()
        while state.get("heard") != "foreground":
            time.sleep(0.01)
        state["stop"].set()

    threading.Thread(target=operate, daemon=True).start()
    autopilot_worker.run(net, "game", state, (2, 2), ids=[5], spawn=spawn)
    assert heard[0]["_pending"] == {5} and heard[0]["total"] == 1
    assert state["state"] == "stopped" and state["heard"] == "stop" and state["_pending"] == set()


def test_a_child_that_dies_leaves_a_stopped_run_that_says_why():
    import subprocess

    def spawn(net, slug):
        return subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.readline(); sys.exit(3)"],
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    state = _state(_fork=None, no_drafts="")
    autopilot_worker.run(SimpleNamespace(permuter=None), "game", state, 2, spawn=spawn)
    assert state["state"] == "stopped" and "autopilot-worker.log" in state["no_drafts"]


def test_a_child_that_cannot_start_leaves_the_run_to_the_app():
    def spawn(net, slug):
        raise OSError("no interpreter")

    with pytest.raises(autopilot_worker.Unavailable):
        autopilot_worker.run(SimpleNamespace(permuter=None), "game", _state(), 2, spawn=spawn)


def test_runs_stay_in_the_app_when_turned_off_or_in_a_room(monkeypatch):
    net = SimpleNamespace(links={}, permuter=SimpleNamespace(_settings={}))
    monkeypatch.setenv("DECOMP_AUTOPILOT_PROCESS", "1")
    assert autopilot_worker.wanted(net, "game")
    assert not autopilot_worker.wanted(SimpleNamespace(links={"game": object()}, permuter=None), "game")
    net.permuter._settings["autopilot_processes"] = False
    assert not autopilot_worker.wanted(net, "game")
    monkeypatch.setenv("DECOMP_AUTOPILOT_PROCESS", "0")
    assert not autopilot_worker.wanted(SimpleNamespace(links={}, permuter=None), "game")


@pytest.mark.skipif(toolchains.installed("gcc-2.7.2-kmc") is None or not shutil.which("ld.lld")
                    or not shutil.which("llvm-objcopy"),
                    reason="needs gcc-2.7.2-kmc, ld.lld and llvm-objcopy to build the demo ROM")
def test_the_demo_games_autopilot_matches_in_a_worker_process(built, tmp_path, monkeypatch):  # noqa: F811
    """The demo ROM's Autopilot, run in a real worker process: its matches are recorded, its status is the app's,
    and what follows each match ran in the app."""
    from decompnet.app.engine import RomNetwork
    monkeypatch.setenv("DECOMP_AUTOPILOT_PROCESS", "1")
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    slug = net.import_rom(built, confirmed=True, log=lambda *_: None)
    followed = []
    original = net.on_match
    net.on_match = lambda proj, fid, agent=None, **kw: (followed.append(fid), original(proj, fid, agent, **kw))
    queued = []
    monkeypatch.setattr(restore_effects, "_queue", lambda n, pid, pending: queued.extend(pending["matched"]))
    spawned = []
    real = autopilot_worker._spawn
    monkeypatch.setattr(autopilot_worker, "_spawn", lambda n, s: spawned.append(s) or real(n, s))
    net.start_autopilot(slug, foreground=True)
    for _ in range(1800):
        if net.autopilot_status(slug)["state"] != "running":
            break
        time.sleep(0.1)
    st = net.autopilot_status(slug)
    assert spawned == [slug]
    assert st["state"] == "done" and st["tried"] == st["total"] and st["matched"] > 0, st
    by = net.store.one("SELECT COUNT(*) AS n FROM functions f JOIN agents a ON a.id=f.matched_agent_id "
                       "WHERE a.name='autopilot'")["n"]
    assert by == st["matched"]
    assert len(set(followed) | set(queued)) >= st["matched"] - st.get("twins", 0)
    assert json.loads(net.project_row(slug)["config"])["autopilot"]["matched"] == st["matched"]
    assert not net.store.one("SELECT 1 FROM claims c JOIN agents a ON a.id=c.agent_id WHERE a.name='autopilot'")


def test_two_processes_making_the_autopilot_agent_at_once_both_get_it(tmp_path, monkeypatch):
    """Eight workers on a new home: two found no "autopilot" agent, both made one, and the second run ended as
    "agent name 'autopilot' is taken"."""
    from decompnet.app.engine import RomNetwork
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    original = net.register_agent

    def racing(name, *args, **kwargs):
        original(name, *args, **kwargs)  # the other process's
        return original(name, *args, **kwargs)  # this one's: taken

    monkeypatch.setattr(net, "register_agent", racing)
    agent, token = net.local_agent("autopilot")
    assert agent.name == "autopilot" and net.authenticate(token).id == agent.id


def _fork_run(fork, monkeypatch, process):
    net, slug, _ = fork
    monkeypatch.setenv("DECOMP_AUTOPILOT_PROCESS", "1" if process else "0")
    spawned = []
    real = autopilot_worker._spawn
    monkeypatch.setattr(autopilot_worker, "_spawn", lambda n, s: spawned.append(s) or real(n, s))
    net.start_autopilot(slug, foreground=True)
    for _ in range(1200):
        if net.autopilot_status(slug)["state"] != "running":
            break
        time.sleep(0.1)
    st = net.autopilot_status(slug)
    assert spawned == ([slug] if process else [])
    keys = ("state", "phase", "total", "tried", "matched", "near", "no_drafts")
    rows = net.store.all("SELECT name, status FROM functions ORDER BY name")
    return {k: st.get(k) for k in keys}, [tuple(r) for r in rows]


@pytest.mark.skipif(toolchains.installed("gcc-2.7.2-kmc") is None or not shutil.which("ninja"),
                    reason="needs gcc-2.7.2-kmc and ninja for the homemade fork")
def test_a_fork_projects_autopilot_in_a_worker_ends_as_it_does_in_the_app(tmp_path, monkeypatch):
    """Project mode: the same homemade fork's Autopilot, in the app and in a worker, ends with the same status and
    the same functions matched."""
    from .test_fork_judge import fork as make_fork
    runs = []
    for process in (False, True):
        work = tmp_path / ("worker" if process else "app")
        work.mkdir()
        runs.append(_fork_run(make_fork.__wrapped__(work), monkeypatch, process))
    assert runs[0] == runs[1], runs
    assert runs[1][0]["state"] == "done"


def test_a_child_leaves_saved_folders_to_the_app(tmp_path):
    """A child's project lookups synced the saved folder too, while the app's autosave wrote it: a run ended at its
    first lookup with "decompdecomp.json changed during saved verification"."""
    import json as _json

    from decompnet.app.engine import RomNetwork
    from decompnet.network import NetworkError
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                   ("game", "Game", "", "mips", 1, str(tmp_path), _json.dumps({"kind": "rom"})))

    def racing(*_, **__):
        raise NetworkError("decompdecomp.json changed during saved verification. Check saved progress again.")

    net.progress._sync_once = racing
    with pytest.raises(NetworkError):  # (the race, as the app's own engine meets it)
        net._project("game")
    autopilot_worker.forward_effects(net, lambda message: None)
    assert net._project("game")["slug"] == "game"


def test_a_match_waits_out_shared_metadata_another_task_is_building(monkeypatch):
    """An error report: the follow-ups of a worker's match hit ReadPending and were logged as a failed message."""
    from decompnet import read_cache

    monkeypatch.setattr(read_cache, "PATIENT_PAUSE", 0)
    net = _Net()
    real, calls = net.on_match, []

    def busy_once(proj, fid, agent=None, *, after=True):
        calls.append(fid)
        if len(calls) == 1:
            raise read_cache.ReadPending("Shared metadata is still being prepared. Try again shortly.")
        real(proj, fid, agent, after=after)

    net.on_match = busy_once
    assert autopilot_worker.handle(net, _state(), {"kind": "match", "pid": 7, "fid": 3}) is False
    assert calls == [3, 3] and net.matches == [("game", 3, None, True)]
