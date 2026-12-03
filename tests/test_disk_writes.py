"""Where a compile's files go: a RAM disk the user named (TMPDIR), else Linux's /dev/shm, never the SSD when it can be
helped. A deep permuter search compiles every variant it tries, millions in a long one."""

import errno
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from decompnet import compiler, linuxvm, wsl
from decompnet.compiler import CompilerConfig, compile_source

# A stand-in compiler: its object is the folder it ran in, so a test can see where the compile's files went.
WHERE = [sys.executable, "-c", "import os; open('func.o', 'wb').write(os.getcwd().encode())"]


@pytest.fixture
def no_temp_vars(monkeypatch):
    for name in ("DECOMP_COMPILE_DIR", "TMPDIR", "TEMP", "TMP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(tempfile, "tempdir", None)  # (tempfile keeps the folder it found first)
    compiler.configure_work_dir()
    yield
    compiler.configure_work_dir()


def _compiled_in(**cfg) -> Path:
    result = compile_source(CompilerConfig(cmd=WHERE, sandbox="none", **cfg), "", "int f(void) { return 1; }")
    assert result.ok, result.log
    return Path(result.obj.decode())


def test_a_compile_works_in_the_folder_tmpdir_names(tmp_path, monkeypatch, no_temp_vars):
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    shm = tmp_path / "shm"
    shm.mkdir()
    monkeypatch.setattr(compiler, "SHM", shm)  # the user's TMPDIR comes before /dev/shm
    monkeypatch.setenv("TMPDIR", str(ram))
    work = _compiled_in()
    assert work.parent == ram and work.name.startswith("decompnet-")
    assert not work.exists()  # and the folder is gone after it
    assert compiler.work_parent() is None  # (tempfile reads TMPDIR itself)


def test_decomp_compile_dir_comes_before_tmpdir(tmp_path, monkeypatch, no_temp_vars):
    """A RAM disk for compiles alone: an import's big temporary files still go to TMPDIR."""
    ram, temp = tmp_path / "ramdisk", tmp_path / "temp"
    ram.mkdir()
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(ram))
    assert _compiled_in().parent == ram.resolve()
    assert tempfile.gettempdir() == str(temp)
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(tmp_path / "unmounted"))  # a RAM disk gone after a restart
    assert _compiled_in().parent == temp.resolve()


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no /dev/shm or os.statvfs")
def test_without_tmpdir_linux_compiles_in_shared_memory(tmp_path, monkeypatch, no_temp_vars):
    shm = tmp_path / "shm"
    shm.mkdir()
    monkeypatch.setattr(compiler, "SHM", shm)
    assert compiler.work_parent() == str(shm)
    assert _compiled_in().parent == shm.resolve()


def test_without_shared_memory_the_systems_temp_folder_is_used(tmp_path, monkeypatch, no_temp_vars):
    monkeypatch.setattr(compiler, "SHM", tmp_path / "missing")
    assert compiler.work_parent() is None
    assert _compiled_in().parent == Path(tempfile.gettempdir()).resolve()  # (macOS: /tmp is /private/tmp)


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no /dev/shm or os.statvfs")
def test_a_nearly_full_shared_memory_is_left_alone(tmp_path, monkeypatch, no_temp_vars):
    shm = tmp_path / "shm"
    shm.mkdir()
    monkeypatch.setattr(compiler, "SHM", shm)
    monkeypatch.setattr(compiler, "ROOM_NEEDED", 1 << 62)
    assert compiler.work_parent() is None


@pytest.mark.parametrize("answer,code,root", [("/dev/shm\n", 0, "/dev/shm"), ("/tmp\n", 0, "/tmp"),
                                              ("/dev/shm\n", 1, "/tmp"), ("", 0, "/tmp")])
def test_wsl_stages_compiles_in_shared_memory_when_it_has_it(monkeypatch, caplog, answer, code, root):
    asked = []

    def run(args, timeout):
        asked.append(args)
        return code, answer
    monkeypatch.setattr(wsl, "_run", run)
    wsl._stage_root.cache_clear()
    try:
        with caplog.at_level("INFO", logger="decompdecomp"):
            assert wsl.stage_dir().startswith(root + "/decompnet-")
        assert wsl.stage_dir() != wsl.stage_dir()
        assert len(asked) == 1  # asked once per run of the app
        said = [r for r in caplog.records if "WSL compiles stage" in r.getMessage()]
        assert len(said) == 1 and said[0].levelname == ("INFO" if root == "/dev/shm" else "WARNING")
    finally:
        wsl._stage_root.cache_clear()


def test_wsl_staging_falls_back_to_tmp_when_wsl_doesnt_answer(monkeypatch):
    def run(args, timeout):
        raise subprocess.TimeoutExpired(args, timeout)
    monkeypatch.setattr(wsl, "_run", run)
    wsl._stage_root.cache_clear()
    try:
        assert wsl.stage_dir().startswith("/tmp/decompnet-")
    finally:
        wsl._stage_root.cache_clear()


def _probe(mounts: Path, free: str) -> str:
    """WSL's probe as run here: its /dev/shm stands in (writable, `free` KB free), its /proc/mounts is `mounts`. (A
    Mac has no /dev/shm at all: df's answer must be the test's.)"""
    df = "$(df -Pk /dev/shm 2>/dev/null | awk 'NR==2 {print $4}')"
    assert df in wsl._STAGE_ROOT
    return (wsl._STAGE_ROOT.replace("[ -d /dev/shm ] && [ -w /dev/shm ]", "true")
            .replace("/proc/mounts", str(mounts)).replace(df, free))


@pytest.mark.skipif(sys.platform == "win32", reason="runs the probe with the system's sh")
def test_wsls_probe_skips_a_shared_memory_with_64_bit_inodes(tmp_path):
    """The probe's own shell, run here against a stand-in /proc/mounts: inode64 keeps the stage in /tmp."""
    for options, root in (("rw,nosuid,nodev", "/dev/shm"), ("rw,nosuid,nodev,inode64", "/tmp")):
        mounts = tmp_path / "mounts"
        mounts.write_text(f"tmpfs /dev/shm tmpfs {options} 0 0\n")
        probe = _probe(mounts, "1048576")
        said = subprocess.run(["sh", "-c", probe], capture_output=True, text=True).stdout.split()
        assert said[-1] == root and said[0] == "shm"


@pytest.mark.skipif(sys.platform == "win32", reason="runs the probe with the system's sh")
@pytest.mark.parametrize("free,root", [("1048576", "/dev/shm"), ("131072", "/tmp"), ("", "/tmp")])
def test_wsls_probe_skips_a_full_shared_memory(tmp_path, free, root):
    mounts = tmp_path / "mounts"
    mounts.write_text("tmpfs /dev/shm tmpfs rw,nosuid,nodev 0 0\n")
    probe = _probe(mounts, free)
    said = subprocess.run(["sh", "-c", probe], capture_output=True, text=True).stdout.split("\n")
    assert said[0] == f"shm {free or 'none'} KB free" and said[1] == root


def test_the_linux_runners_transfer_goes_where_compiles_work(tmp_path, monkeypatch, no_temp_vars):
    """The macOS Linux runner hands each compile to its container through a temporary file: in the same place."""
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(ram))
    made = []
    real = tempfile.TemporaryFile

    def temporary_file(*args, **kwargs):
        made.append(kwargs.get("dir"))
        return real(*args, **kwargs)
    monkeypatch.setattr(linuxvm.tempfile, "TemporaryFile", temporary_file)
    monkeypatch.setattr(linuxvm, "_env", lambda: None)
    result = linuxvm._invoke([sys.executable, "-c", "import sys; sys.stdout.write(sys.stdin.read())"], b"payload", 30,
                             "test")
    assert result.stdout == b"payload" and made == [str(ram)]


def test_the_folder_chosen_in_settings_comes_first_and_the_variable_before_it(tmp_path, monkeypatch, no_temp_vars):
    chosen, launched, temp = tmp_path / "chosen", tmp_path / "launched", tmp_path / "temp"
    for folder in (chosen, launched, temp):
        folder.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(chosen))
    assert _compiled_in().parent == chosen.resolve()
    assert compiler.work_dir_status() | {"free": 0, "total": 0} == {
        "folder": str(chosen), "source": "settings", "free": 0, "total": 0, "chosen": str(chosen), "env": "",
        "required": False, "problem": None, "stopped": False}
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(launched))  # a launch's own choice
    assert _compiled_in().parent == launched.resolve() and compiler.work_dir_status()["source"] == "DECOMP_COMPILE_DIR"


def test_a_missing_folder_is_passed_over_and_said_once(tmp_path, monkeypatch, caplog, no_temp_vars):
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(tmp_path / "gone"))
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert _compiled_in().parent == temp.resolve()
        assert _compiled_in().parent == temp.resolve()
    said = [r.getMessage() for r in caplog.records if "compile folder" in r.getMessage()]
    assert len(said) == 1 and "isn't there" in said[0] and "system's temp folder" in said[0]
    status = compiler.work_dir_status()
    assert status["folder"] == str(temp) and status["source"] == "TMPDIR" and "isn't there" in status["problem"]
    assert not status["stopped"]


@pytest.mark.parametrize("why", ["missing", "full", "unchosen"])
def test_a_required_folder_stops_compiles_instead_of_writing_to_the_disk(tmp_path, monkeypatch, no_temp_vars, why):
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    monkeypatch.setattr(compiler, "SHM", tmp_path / "no-shm")
    if why == "full":
        monkeypatch.setattr(compiler, "ROOM_NEEDED", 1 << 62)
    compiler.configure_work_dir("" if why == "unchosen" else str(ram if why == "full" else tmp_path / "gone"),
                                required=True)
    with pytest.raises(compiler.WorkDirProblem) as stopped:  # (no failed compile: see WorkDirProblem)
        compile_source(CompilerConfig(cmd=WHERE, sandbox="none"), "", "int f(void) { return 1; }")
    assert {"missing": "isn't there", "full": "is full", "unchosen": "no compile folder"}[why] in str(stopped.value)
    status = compiler.work_dir_status()
    assert status["stopped"] and status["folder"] is None and status["required"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no /dev/shm")
def test_required_with_no_folder_chosen_is_happy_with_shared_memory(tmp_path, monkeypatch, no_temp_vars):
    shm = tmp_path / "shm"
    shm.mkdir()
    monkeypatch.setattr(compiler, "SHM", shm)
    compiler.configure_work_dir("", required=True)
    assert _compiled_in().parent == shm.resolve() and not compiler.work_dir_status()["stopped"]


@pytest.mark.parametrize("how", ["no space", "compiler failed"])
def test_a_folder_that_fills_during_a_compile_is_left_for_the_systems_temp(tmp_path, monkeypatch, caplog,
                                                                         no_temp_vars, how):
    """A RAM disk too small, or /dev/shm shared with other programs, can fill between the check and the compile:
    that compile is done again in the system's temp folder, and the log says so once."""
    ram, temp = tmp_path / "ramdisk", tmp_path / "temp"
    ram.mkdir()
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(ram))
    real_in, real_room = compiler._compile_in, compiler._room
    full = []

    def compile_in(cfg, header, source, parent):
        if parent is not None:
            full.append(parent)
            if how == "no space":
                raise OSError(errno.ENOSPC, "No space left on device")
            return compiler.CompileResult(False, None, "No space left on device")
        return real_in(cfg, header, source, parent)
    monkeypatch.setattr(compiler, "_compile_in", compile_in)
    monkeypatch.setattr(compiler, "_room", lambda folder: 0 if full else real_room(folder))
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert _compiled_in().parent == temp.resolve()
    assert full == [str(ram)]
    assert any(f"{ram} is full" in r.getMessage() for r in caplog.records)


def test_a_compile_that_fails_with_room_left_isnt_done_again(tmp_path, monkeypatch, no_temp_vars):
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram))
    tried = []
    monkeypatch.setattr(compiler, "_compile_in", lambda cfg, h, s, parent: tried.append(parent) or
                        compiler.CompileResult(False, None, "error: expected ';'"))
    result = compile_source(CompilerConfig(cmd=WHERE, sandbox="none"), "", "int f(void) { return 1 }")
    assert not result.ok and tried == [str(ram)]


def test_the_database_waits_for_the_disk_only_at_checkpoints(tmp_path):
    """synchronous=NORMAL in WAL mode: a commit isn't a forced write to the SSD (store.SYNCHRONOUS)."""
    from decompnet.store import Store

    store = Store(tmp_path / "app.db")
    assert store.conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    assert store.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_required_folder_that_fills_during_a_compile_stops_it(tmp_path, monkeypatch, no_temp_vars):
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram), required=True)
    real_room = compiler._room
    full = []

    def compile_in(cfg, header, source, parent):
        full.append(parent)
        raise OSError(errno.ENOSPC, "No space left on device")
    monkeypatch.setattr(compiler, "_compile_in", compile_in)
    monkeypatch.setattr(compiler, "_room", lambda folder: 0 if full else real_room(folder))
    with pytest.raises(compiler.WorkDirProblem, match="is full"):
        _compiled_in()
    assert full == [str(ram)]  # (and never again in the system's temp folder)


# What a stopped compile folder does to the work around it: nobody is told to fix their C, nothing is recorded, and
# what loops over functions stops instead of failing each one.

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


def test_the_permuter_stops_its_project_when_compiles_cant_run(tmp_path, monkeypatch):
    from decompnet.app.permute import Permuter, State

    net = _rom_net(tmp_path)
    permuter, st = Permuter(net), State()

    def stopped(*args):
        raise compiler.WorkDirProblem("/Volumes/DecompRAM isn't there")
    monkeypatch.setattr(Permuter, "_permute", stopped)
    agent, _ = net.local_agent("permuter")
    permuter._turn(agent, net.project_row("game"), net._function("f", "game"), st)
    assert st.stop.is_set()
    assert net.store.one("SELECT permuted FROM functions WHERE name='f'")["permuted"] == 3  # (not given up on)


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
