"""The function trace (app/function_trace.py): which functions run in each scene, from a recorded run of the game
in the reversing emulator. The emulator is a stand-in answering from a script; the real frontend's flags
(EMU_FIRST, EMU_SCENES, EMU_BREAK_FILE) are checked through a stand-in frontend script, as test_n64_emulator does."""
import hashlib
import json
import stat
import sys

import pytest

from decompnet.app import function_trace
from decompnet.app.engine import RomNetwork
from decompnet.app.tools import tool_names
from decompnet.consoles.n64 import emulator
from decompnet.network import NetworkError

FUNCTIONS = [("start_up", 0x80000400, 0x40, "matched"), ("init_video", 0x80000440, 0x40, "open"),
             ("title_draw", 0x80000480, 0x80, "open"), ("menu_input", 0x80000500, 0x40, "open"),
             ("race_tick", 0x80000540, 0x100, "open"), ("never_called", 0x80000640, 0x40, "open")]


def _project(tmp_path):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    image = bytes(0x2000)
    (tmp_path / "game.z64").write_bytes(image)
    cfg = dict(kind="rom", platform="n64", rom=dict(file="game.z64", sha1=hashlib.sha1(image).hexdigest()),
               segments=[dict(name="main", rom_start=0x1000, rom_end=0x2000, vram=0x80000400)],
               compiler={"toolchain": "gcc-2.7.2-kmc", "flags": []})
    with net.store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,arch,big_endian,root,config) VALUES(?,?,?,?,?,?)",
                         ("game", "game", "mips", 1, str(tmp_path), json.dumps(cfg))).lastrowid
        for name, vram, size, status in FUNCTIONS:
            db.execute("INSERT INTO functions(project_id,name,size,n_insns,vram,status,meta) VALUES(?,?,?,?,?,?,?)",
                       (pid, name, size, size // 4, vram, status, "{}"))
            db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                       (pid, name, vram, size, "func"))
    return net


def _hit(vi, pc):
    return emulator.Hit("break", vi, pc, 0, (0, 0, 0, 0), 0)


class FakeEmulator:
    def __init__(self, hits, errors=()):
        self.hits, self.errors, self.calls = hits, list(errors), []

    def run(self, rom, vis, **kw):
        self.calls.append((rom, vis, kw))
        return emulator.Run(vis=vis, hits=self.hits, errors=self.errors)


# the first call of each function in each scene: boot 0-299, title 300-899, menu 900-2399, race 2400-
HITS = [_hit(2, 0x80000400), _hit(5, 0x80000440), _hit(310, 0x80000480), _hit(310, 0x80000440),
        _hit(950, 0x80000500), _hit(960, 0x80000480), _hit(2500, 0x80000540), _hit(2501, 0x80000500)]
SCENES = "boot:0,title:300,menu:900,race:2400"


@pytest.fixture
def game(tmp_path, monkeypatch):
    net = _project(tmp_path)
    console = type(net.console(net.project_row("game")))
    fake = FakeEmulator(HITS)
    monkeypatch.setattr(console, "emulator", fake)
    yield net, fake
    if hasattr(net, "autosave"):
        net.autosave.close()


def test_scenes_are_named_ordered_and_checked():
    scenes = function_trace.parse_scenes("menu:900, boot:0 ,title:300", 3600)
    assert [(s["name"], s["start"]) for s in scenes] == [("boot", 0), ("title", 300), ("menu", 900)]
    assert [s["name"] for s in function_trace.parse_scenes("title:300", 3600)] == ["boot", "title"]  # a boot is added
    assert [s["name"] for s in function_trace.parse_scenes("0,600", 3600)] == ["from VI 0", "from VI 600"]
    for bad, message in (("boot:0,boot:300", "own name"), ("a:0,b:0", "same VI"), ("a:0,b:4000", "after the run"),
                         ("boot", "name:VI")):
        with pytest.raises(NetworkError, match=message):
            function_trace.parse_scenes(bad, 3600)
    assert function_trace.scene_of([0, 300, 900], 299) == 0 and function_trace.scene_of([0, 300, 900], 300) == 1
    assert function_trace.scene_of([0, 300, 900], 5000) == 2


def test_default_scenes_follow_the_boot_and_the_controller_script():
    assert [s["name"] for s in function_trace.default_scenes(3600)] == ["boot", "title or intro"]
    assert [s["name"] for s in function_trace.default_scenes(200)] == ["boot"]
    scenes = function_trace.default_scenes(3600, "900:START,950:,1500:A,1510:,5000:B")
    assert [s["start"] for s in scenes] == [0, 300, 900, 1500]  # a press 50 VIs after another starts nothing; 5000 is past the run


def test_a_run_breaks_on_every_function_once_per_scene_and_keeps_where_each_ran(game):
    net, fake = game
    done = function_trace.run_trace(net, "game", vis=3600, input="900:START", scenes=SCENES, log=lambda *_: None)
    (_, vis, kw), = fake.calls
    assert vis == 3600 and kw["first_only"] and kw["inputs"] == "900:START"
    assert kw["breaks"] == [f[1] for f in FUNCTIONS] and kw["scenes"] == [300, 900, 2400]
    assert kw["max_hits"] >= len(FUNCTIONS) * 4
    assert done["reached"] == 5 and done["watched"] == 6
    assert [(s["name"], s["functions"]) for s in done["scenes"]] == [("boot", 2), ("title", 2), ("menu", 2), ("race", 2)]
    # to do: start_up is matched; first seen: init_video (boot) and title_draw (title) are first there
    boot, title, menu, race = done["scenes"]
    assert (boot["open"], boot["first_here"], boot["open_first_here"]) == (1, 2, 1)
    assert (title["first_here"], menu["first_here"], race["first_here"]) == (1, 1, 1)
    # kept per address: a mask of the scenes and the earliest VI
    seen = function_trace.by_address(net, "game")
    assert seen[0x80000480] == [0b0110, 310] and seen[0x80000500] == [0b1100, 950] and 0x80000640 not in seen


def test_a_new_run_replaces_the_old_one_and_forgetting_clears_it(game):
    net, fake = game
    function_trace.run_trace(net, "game", 3600, "", SCENES, log=lambda *_: None)
    fake.hits = [_hit(7, 0x80000400)]
    done = function_trace.run_trace(net, "game", 3600, "", "", log=lambda *_: None)
    assert done["reached"] == 1 and [s["name"] for s in done["scenes"]] == ["boot", "title or intro"]
    assert list(function_trace.by_address(net, "game")) == [0x80000400]
    function_trace.clear(net, "game")
    assert function_trace.report(net, "game") == {"ran": False} and function_trace.by_address(net, "game") == {}


def test_agents_read_the_scenes_then_a_scene_with_the_earliest_functions_first(game):
    net, fake = game
    with pytest.raises(NetworkError, match="No function trace"):
        function_trace.describe(net, "game")
    function_trace.run_trace(net, "game", 3600, "", SCENES, log=lambda *_: None)
    overview = function_trace.describe(net, "game")
    assert "5 of 6 functions ran" in overview
    assert "2. title (VI 300 to 900" in overview and "(2 to do; 1 first seen there, 1 to do)" in overview
    text = function_trace.describe(net, "game", "menu")
    lines = text.splitlines()
    assert lines[0].startswith("menu (VI 900 to 2400): 2 still-to-do functions ran in it, earliest first")
    assert lines[1].startswith("- menu_input @0x80000500") and "first ran at VI 950, first seen here" in lines[1]
    assert lines[2].startswith("- title_draw") and "first seen here" not in lines[2]
    assert "start_up" not in text and "start_up" in function_trace.describe(net, "game", "1", "matched")
    assert function_trace.describe(net, "game", "4", "all").count("\n- ") == 2
    with pytest.raises(NetworkError, match="No scene 'credits'"):
        function_trace.describe(net, "game", "credits")
    with pytest.raises(NetworkError, match="status is"):
        function_trace.describe(net, "game", "menu", "done")


def test_a_functions_brief_says_when_it_runs(game):
    net, fake = game
    proj = net.project_row("game")
    row = lambda name: net.store.one("SELECT * FROM functions WHERE name=?", name)  # noqa: E731
    with net.progress.view():
        assert function_trace.brief_lines(net, proj, row("title_draw")) == []  # never traced
        function_trace.run_trace(net, "game", 3600, "", SCENES, log=lambda *_: None)
        text = "\n".join(function_trace.brief_lines(net, proj, row("title_draw")))
        assert "Runs in title, menu; first at VI 310" in text
        assert "Not reached in the traced run" in "\n".join(function_trace.brief_lines(net, proj, row("never_called")))
        assert "not in boot, title, menu, race" in "\n".join(function_trace.brief_lines(net, proj, row("never_called")))


def test_what_cannot_be_traced_says_why(game, monkeypatch):
    net, fake = game
    with pytest.raises(NetworkError, match="Run the game for 60 to"):
        function_trace.run_trace(net, "game", 10, "", "", log=lambda *_: None)
    fake.errors = ["error the core refused the ROM"]
    fake.hits = []
    with pytest.raises(NetworkError, match="refused the ROM"):
        function_trace.run_trace(net, "game", 3600, "", "", log=lambda *_: None)
    console = type(net.console(net.project_row("game")))
    monkeypatch.setattr(console, "emulator", None)
    with pytest.raises(NetworkError, match="no reversing emulator"):
        function_trace.run_trace(net, "game", 3600, "", "", log=lambda *_: None)
    assert function_trace.report(net, "game") == {"ran": False}  # (and no table is made for a game that can't have one)


def test_the_tool_is_for_rom_projects_only():
    assert "get_function_trace" in tool_names(False) and "get_function_trace" not in tool_names(True)


@pytest.mark.skipif(sys.platform == "win32", reason="the stand-in frontend is a shell script")
def test_the_frontend_gets_its_breaks_in_a_file_and_the_scenes_in_the_environment(tmp_path, monkeypatch):
    """A game's thousands of functions don't fit one environment string (Linux allows 128 KB in each): they go in
    EMU_BREAK_FILE, with EMU_FIRST so each reports once, and EMU_SCENES to report them again in each scene."""
    script = tmp_path / "mupenre-frontend"
    script.write_text("#!/bin/sh\n"
                      'echo "env [$EMU_BREAK] first=$EMU_FIRST scenes=$EMU_SCENES" >&2\n'
                      'echo "file $(cat $EMU_BREAK_FILE)" >&2\n'
                      'echo "break 5 80000400 0 0 0 0 0 0 0 0 0 0" >&2\n'
                      'echo "stopped $EMU_VIS" >&2\n')
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setattr(emulator, "installed", lambda: tmp_path)
    monkeypatch.setattr(emulator, "current", lambda folder, log=print: folder)
    monkeypatch.setenv("EMU_FIRST", "ambient")
    rom = tmp_path / "game.z64"
    rom.write_bytes(bytes(64))
    seen = []
    real = emulator.parse
    monkeypatch.setattr(emulator, "parse", lambda log: (seen.append(log), real(log))[1])
    run = emulator.run(rom, 3, breaks=[0x80000400, 0x80000440], first_only=True, scenes=[300, 900], timeout=20)
    assert "env [] first=1 scenes=300,900" in seen[-1] and "file 80000400,80000440" in seen[-1]
    assert run.hits[0].pc == 0x80000400
    emulator.run(rom, 3, breaks=[0x80000400], timeout=20)  # an ordinary break keeps its environment string
    assert "env [80000400] first= scenes=" in seen[-1]


def test_the_route_runs_the_trace_as_a_job_and_serves_it_to_the_function_list(game, tmp_path):
    """GET before a run says there is none; POST starts the job; GET then has each scene and each function's scenes;
    a mistake in the scenes is said at once, not by the job; the readiness report carries the running job's id."""
    import time

    from starlette.testclient import TestClient

    from decompnet.app import window
    from decompnet.app.server import build
    net, fake = game
    mcp, manager, security, _ = build(net, tmp_path / "api", 6498, "trace-test")
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url="http://127.0.0.1:6498", headers={"User-Agent": window.TOKEN_AGENT + "trace-test"})
    try:
        assert client.get("/api/function-trace?slug=game").json()["ran"] is False
        bad = client.post("/api/function-trace", headers={"X-Decomp": "1"}, json={"slug": "game", "scenes": "a:0,a:5"})
        assert bad.status_code == 400 and "own name" in bad.json()["error"]
        started = client.post("/api/function-trace", headers={"X-Decomp": "1"},
                              json={"slug": "game", "vis": 3600, "scenes": SCENES})
        assert started.status_code == 200 and started.json()["job"]
        for _ in range(100):
            saved = client.get("/api/function-trace?slug=game").json()
            if saved["ran"]:
                break
            time.sleep(0.1)
        assert saved["ran"] and saved["reached"] == 5 and [s["name"] for s in saved["scenes"]][-1] == "race"
        assert saved["functions"][str(0x80000480)] == [0b0110, 310]
        cleared = client.post("/api/function-trace", headers={"X-Decomp": "1"}, json={"slug": "game", "clear": True})
        assert cleared.json() == {"ok": True} and client.get("/api/function-trace?slug=game").json()["ran"] is False
    finally:
        manager.shutdown()
