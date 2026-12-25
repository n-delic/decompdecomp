"""Require it (compiler.WorkDirProblem): when the compile folder can't be used, compiles stop rather than work elsewhere.
Nobody is told to fix their C, nothing is recorded, and what loops over functions stops instead of failing each one."""

# ruff: noqa: F811 (a fixture imported from another test file)
import errno
from pathlib import Path

import pytest

from decompnet import compiler, wsl
from decompnet.compiler import CompilerConfig, compile_source

from .test_compile_work_dir import WHERE, _compile, no_temp_vars  # noqa: F401


@pytest.mark.parametrize("why", ["missing", "full", "unchosen"])
def test_a_required_folder_stops_compiles_instead_of_working_elsewhere(tmp_path, monkeypatch, caplog, no_temp_vars, why):
    ram = tmp_path / "ram"
    ram.mkdir()
    monkeypatch.setattr(compiler, "_full", lambda folder: why == "full")
    compiler.configure_compile_dir({"missing": str(tmp_path / "gone"), "full": str(ram), "unchosen": ""}[why],
                                   required=True)
    says = {"missing": "isn't there", "full": "is full", "unchosen": "no compile folder"}[why]
    with caplog.at_level("INFO", logger="decompdecomp"):
        for _ in range(2):
            with pytest.raises(compiler.WorkDirProblem, match=says):
                _compile()
        compiler.log_compile_dir()
    assert len([r for r in caplog.records if "compiles stop until it's fixed" in r.getMessage()]) == 1
    assert "compiles work in" not in caplog.text
    status = compiler.compile_dir_status()
    assert status["stopped"] and says in status["problem"]


def test_required_with_no_folder_chosen_takes_shared_memory(tmp_path, monkeypatch, no_temp_vars):
    monkeypatch.setattr(compiler, "_SHM", str(tmp_path))
    monkeypatch.setattr(compiler.sys, "platform", "linux")
    compiler.configure_compile_dir("", required=True)
    assert Path(_compile().obj.decode()).parent == tmp_path and not compiler.compile_dir_status()["stopped"]


@pytest.mark.parametrize("fills", [1, 2])
def test_one_fill_is_tried_again_and_two_in_a_row_stop_compiles(tmp_path, monkeypatch, no_temp_vars, fills):
    """Other compiles' files can fill the folder for a moment."""
    compiler.configure_compile_dir(str(tmp_path), required=True)
    real, left = compiler._setup_compile, [fills]

    def setup(cfg, files, parent):
        assert parent == str(tmp_path)  # never anywhere else
        left[0] -= 1
        if left[0] >= 0:
            raise OSError(errno.ENOSPC, "No space left on device")
        return real(cfg, files, parent)
    monkeypatch.setattr(compiler, "_setup_compile", setup)
    if fills == 1:
        assert Path(_compile().obj.decode()).parent == tmp_path
    else:
        with pytest.raises(compiler.WorkDirProblem, match="two compiles in a row: make it bigger"):
            _compile()
    assert "make it bigger" in compiler.compile_dir_status()["problem"]


def test_a_required_folder_wsl_cant_see_stops_wsl_compiles_alone(tmp_path, monkeypatch, no_temp_vars):
    compiler.configure_compile_dir(str(tmp_path), required=True)
    monkeypatch.setattr(wsl, "sees", lambda folder: False)
    monkeypatch.setattr(wsl, "path", lambda p: "/mnt/r")
    with pytest.raises(compiler.WorkDirProblem, match="WSL can't see"):
        compile_source(CompilerConfig(cmd=WHERE, wsl=True), "", "int f(void) { return 1; }")
    assert _compile().ok


def _rom_net(tmp_path):
    from .test_deep_permuter import setup

    return setup(tmp_path)


def test_a_stopped_compile_folder_stops_the_projects_helpers_and_records_nothing(tmp_path, monkeypatch):
    from decompnet import network

    net = _rom_net(tmp_path)
    told = []
    net.on_compiles_stopped = lambda slug, why: told.append((slug, why))

    def stopped(*args, **kwargs):
        raise compiler.WorkDirProblem("/Volumes/DecompRAM isn't there")
    monkeypatch.setattr(network, "compile_source", stopped)
    monkeypatch.setattr(network, "compiler_config", lambda root, cfg: None)
    with pytest.raises(compiler.WorkDirProblem):
        net._compile(net.project_row("game"), "", "int f(void) { return 1; }")
    assert told == [("game", "/Volumes/DecompRAM isn't there")]
    assert not net.store.one("SELECT 1 FROM attempts")


def test_the_permuter_stops_its_project_when_compiles_cant_run(tmp_path, monkeypatch, no_temp_vars):
    """Asked before the hold, so the turn isn't counted (functions.permuted): the function isn't given up on for a
    disk it couldn't use."""
    from decompnet.app.permute import Permuter, State

    net = _rom_net(tmp_path)
    permuter, st = Permuter(net), State()
    compiler.configure_compile_dir(str(tmp_path / "gone"), required=True)
    agent, _ = net.local_agent("permuter")
    before = net.store.one("SELECT permuted FROM functions WHERE name='f'")["permuted"]
    permuter._turn(agent, net.project_row("game"), net._function("f", "game"), st)
    assert st.stop.is_set() and st.tried == 0
    assert net.store.one("SELECT permuted FROM functions WHERE name='f'")["permuted"] == before
    assert not net.store.one("SELECT 1 FROM claims")


def test_a_deep_search_ends_saying_why_when_compiles_cant_run(tmp_path, monkeypatch):
    from decompnet.app import deep_permuter
    from decompnet.app.permute import Permuter

    from .test_deep_permuter import Log

    net = _rom_net(tmp_path)
    agent, _ = net.local_agent(deep_permuter.AGENT)
    proj, fn = net.project_row("game"), net._function("f", "game")
    search = deep_permuter.Search(net, 1, 10, Log())
    monkeypatch.setattr(Permuter, "_score", lambda *args: 40)
    search.baseline(agent, proj, fn, None)

    def stopped(*args):
        raise compiler.WorkDirProblem("/Volumes/DecompRAM isn't there")
    monkeypatch.setattr(Permuter, "_score", stopped)
    with pytest.raises(deep_permuter.SearchLimit, match="Compiles can't run, /Volumes/DecompRAM isn't there"):
        search._score(agent, proj, fn, "next", 40, None)


def test_autopilot_stops_instead_of_failing_every_function(tmp_path, monkeypatch):
    import threading

    net = _rom_net(tmp_path)
    tried = []

    def try_one(agent, proj, fid):
        tried.append(fid)
        raise compiler.WorkDirProblem("/Volumes/DecompRAM isn't there")
    monkeypatch.setattr(net.twins, "full_pass", lambda slug: type("Job", (), {"matched": 0})())
    state = {"state": "running", "total": 0, "tried": 0, "matched": 0, "near": 0, "twins": 0, "phase": "queued",
             "started_at": 0, "stop": threading.Event()}
    fid = net._function("f", "game")["id"]
    net._autopilot_work("game", [fid, fid, fid], state, 1, try_one)
    assert tried == [fid] and state["tried"] == 0 and state["state"] == "stopped"


@pytest.mark.parametrize("when", ["baseline", "a later turn"])
def test_a_deep_search_ends_saying_why_when_compiles_stop(tmp_path, monkeypatch, when):
    """deep_permuter.run, end to end: compiles that can't run end the search with the reason, at its baseline or in
    a later turn (Permuter._permute checks the folder before it holds the function)."""
    from decompnet.app import deep_permuter
    from decompnet.app.permute import Permuter

    from .test_deep_permuter import Log

    net = _rom_net(tmp_path)

    def stopped(*args):
        raise compiler.WorkDirProblem("/Volumes/DecompRAM isn't there")
    if when == "baseline":
        monkeypatch.setattr(Permuter, "_score", stopped)
    else:
        monkeypatch.setattr(Permuter, "_score", lambda *args: 40)
        monkeypatch.setattr(deep_permuter.Search, "_permute", stopped)
    log = Log()
    result = deep_permuter.run(net, "game", "f", 1, 10, log)
    assert result["reason"] == "Compiles can't run, /Volumes/DecompRAM isn't there (Settings, Compile folder)"
    assert not net.store.one("SELECT 1 FROM claims")


def test_trying_another_compiler_stops_the_projects_helpers_when_compiles_cant_run(tmp_path, monkeypatch,
                                                                                  no_temp_vars):
    """try_compiler, search_flags and the range checks compile through _judge_with, not Network._compile: the folder's
    problem went to the agent as a tool error, and its session wasn't stopped."""
    from decompnet import project
    from decompnet.app.engine.judging import JudgeMixin

    told = []
    net = type("Net", (), {"on_compiles_stopped": staticmethod(lambda slug, why: told.append((slug, why))),
                           "_context": lambda self, pid, unit: {"header": ""}})()
    monkeypatch.setattr(project, "compiler_config", lambda root, cfg: CompilerConfig(cmd=WHERE, sandbox="none"))
    compiler.configure_compile_dir(str(tmp_path / "gone"), required=True)
    with pytest.raises(compiler.WorkDirProblem):
        JudgeMixin._judge_with(net, {"id": 1, "slug": "game", "root": str(tmp_path)}, {"unit": "u"}, "tc", [],
                                 "int f(void) { return 1; }")
    assert told and told[0][0] == "game"
