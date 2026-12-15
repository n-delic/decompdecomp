"""Where a compile's files go (compiler.work_parent): the compile folder from Settings or DECOMP_COMPILE_DIR, then
TMPDIR, then Linux's /dev/shm, never the SSD when it can be helped; what happens when that folder can't be used; WSL's
stage folder; the database's syncs. A deep permuter search compiles every variant it tries, millions in a long one."""

import errno
import os
import shutil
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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no /dev/shm")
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


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no /dev/shm")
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
    wsl._forget_stage_root()
    try:
        with caplog.at_level("INFO", logger="decompdecomp"):
            assert wsl.stage_dir().startswith(root + "/decompnet-")
        assert wsl.stage_dir() != wsl.stage_dir()
        assert len(asked) == 1  # asked once per run of the app
        said = [r for r in caplog.records if "WSL compiles stage" in r.getMessage()]
        assert len(said) == 1 and said[0].levelname == ("INFO" if root == "/dev/shm" else "WARNING")
    finally:
        wsl._forget_stage_root()


def test_wsl_staging_falls_back_to_tmp_when_wsl_doesnt_answer(monkeypatch):
    def run(args, timeout):
        raise subprocess.TimeoutExpired(args, timeout)
    monkeypatch.setattr(wsl, "_run", run)
    wsl._forget_stage_root()
    try:
        assert wsl.stage_dir().startswith("/tmp/decompnet-")
    finally:
        wsl._forget_stage_root()


def _probe(mounts: Path, free: str) -> str:
    """WSL's probe as run here: its /dev/shm stands in (writable, `free` KB free), its /proc/mounts is `mounts`. (A
    Mac has no /dev/shm at all: df's answer must be the test's.)"""
    df = "$(df -Pk /dev/shm 2>/dev/null | awk 'NR==2 {print $4}')"
    assert df in wsl._stage_probe()
    return (wsl._stage_probe().replace("[ -d /dev/shm ] && [ -w /dev/shm ]", "true")
            .replace("/proc/mounts", str(mounts)).replace(df, free))


def test_wsls_answer_is_found_among_its_warnings(monkeypatch):
    """_run puts wsl.exe's own warnings (a proxy, .wslconfig) after the command's output."""
    monkeypatch.setattr(wsl, "_run", lambda args, timeout: (0, "shm 4000000 KB free\n/dev/shm\n"
                                                              "wsl: A localhost proxy configuration was detected"))
    wsl._forget_stage_root()
    try:
        assert wsl.stage_dir().startswith("/dev/shm/")
    finally:
        wsl._forget_stage_root()


def test_wsl_is_asked_again_when_it_didnt_answer(monkeypatch):
    """WSL still starting: /tmp for now, asked again after STAGE_RETRY_SECONDS. An answer is kept."""
    answers = [(1, ""), (0, "shm 4000000 KB free\n/dev/shm"), (0, "/tmp")]
    asked = []
    monkeypatch.setattr(wsl, "_run", lambda args, timeout: asked.append(1) or answers[len(asked) - 1])
    wsl._forget_stage_root()
    try:
        assert wsl.stage_dir().startswith("/tmp/") and wsl.stage_dir().startswith("/tmp/") and len(asked) == 1
        monkeypatch.setattr(wsl, "STAGE_RETRY_SECONDS", 0)
        assert wsl.stage_dir().startswith("/dev/shm/") and len(asked) == 2
        assert wsl.stage_dir().startswith("/dev/shm/") and len(asked) == 2
    finally:
        wsl._forget_stage_root()


@pytest.mark.skipif(sys.platform == "win32", reason="runs the probe with the system's sh")
@pytest.mark.parametrize("mount,root", [("tmpfs /dev/shm tmpfs rw,nosuid,nodev,inode32 0 0", "/dev/shm"),
                                        ("/dev/sdc /dev/shm ext4 rw,relatime 0 0", "/tmp"),
                                        ("tmpfs /dev/shm tmpfs rw,inode64 0 0", "/tmp"),
                                        ("tmpfs /dev/shm tmpfs inode64,rw 0 0", "/tmp")])
def test_wsls_probe_takes_only_a_tmpfs_without_64_bit_inodes(tmp_path, mount, root):
    """A /dev/shm that's a folder on the virtual disk isn't memory; inode64 is matched as a whole option."""
    mounts = tmp_path / "mounts"
    mounts.write_text(mount + "\n")
    said = subprocess.run(["sh", "-c", _probe(mounts, "1048576")], capture_output=True, text=True).stdout.split()
    assert said[-1] == root


@pytest.mark.skipif(sys.platform == "win32", reason="runs the probe with the system's sh")
def test_wsls_probe_skips_a_shared_memory_with_64_bit_inodes(tmp_path):
    """The probe's own shell, run here against a stand-in /proc/mounts: inode64 keeps the stage in /tmp."""
    for options, root in (("rw,nosuid,nodev", "/dev/shm"), ("rw,nosuid,nodev,inode64", "/tmp")):
        mounts = tmp_path / "mounts"
        mounts.write_text(f"tmpfs /dev/shm tmpfs {options} 0 0\n")
        probe = _probe(mounts, "1048576")
        said = subprocess.run(["sh", "-c", probe], capture_output=True, text=True).stdout.split()
        assert said[-1] == root and said[0] == "distro" and "shm" in said


@pytest.mark.skipif(sys.platform == "win32", reason="runs the probe with the system's sh")
@pytest.mark.parametrize("free,root", [("1048576", "/dev/shm"), ("131072", "/tmp"), ("", "/tmp")])
def test_wsls_probe_skips_a_full_shared_memory(tmp_path, free, root):
    mounts = tmp_path / "mounts"
    mounts.write_text("tmpfs /dev/shm tmpfs rw,nosuid,nodev 0 0\n")
    probe = _probe(mounts, free)
    said = subprocess.run(["sh", "-c", probe], capture_output=True, text=True).stdout.split("\n")
    assert said[0].startswith("distro ") and said[1] == f"shm {free or 'none'} KB free" and said[2] == root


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
        "required": False, "problem": None, "stopped": False, "fills": 0}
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
    assert len(said) == 1 and "isn't there" in said[0] and f"compiles use {temp} (TMPDIR) meanwhile" in said[0]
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


def test_a_folder_that_fills_during_a_compile_is_left_for_the_systems_temp(tmp_path, monkeypatch, caplog,
                                                                         no_temp_vars):
    """Our own write fails for want of room: that compile is done again in the system's temp folder (TMPDIR here),
    and the log says so once."""
    ram, temp = tmp_path / "ramdisk", tmp_path / "temp"
    ram.mkdir()
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(ram))
    real_in = compiler._compile_in
    full = []

    def compile_in(cfg, header, source, parent):
        if parent is not None:
            full.append(parent)
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_in(cfg, header, source, parent)
    monkeypatch.setattr(compiler, "_compile_in", compile_in)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert _compiled_in().parent == temp.resolve()
        assert _compiled_in().parent == temp.resolve()
    assert full == [str(ram)] * 2
    said = [r.getMessage() for r in caplog.records if f"{ram} filled" in r.getMessage()]
    assert len(said) == 1 and "make it bigger" in said[0]
    assert compiler.work_dir_status()["fills"] == 2  # (Settings and the home page say so: the room is back now)
    assert "filled during 2 compiles" in compiler.work_dir_status()["problem"]


def test_a_compiler_that_failed_for_want_of_room_is_asked_before_its_files_go(tmp_path, monkeypatch, no_temp_vars):
    """The compiler's own "No space left" is only in its log. The room is asked before the work folder is removed
    (removing it gives the room back), and only after a failure: a compile that works never asks."""
    ram, temp = tmp_path / "ramdisk", tmp_path / "temp"
    ram.mkdir()
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(ram))
    asked, real_room = [], compiler._room
    in_compile = []

    def room(folder):
        if in_compile:  # (inside _compile_in: the work folder is still there)
            asked.append(os.listdir(folder))
            return 0
        return real_room(folder)
    monkeypatch.setattr(compiler, "_room", room)
    real_as = compiler._compile_as

    def compile_as(cfg, work, root, source, ext):
        in_compile.append(1)
        return real_as(cfg, work, root, source, ext)
    monkeypatch.setattr(compiler, "_compile_as", compile_as)
    fails_in_ram = [sys.executable, "-c", "import os, sys; d = os.getcwd(); sys.exit(1) if 'ramdisk' in d else "
                                          "open('func.o', 'wb').write(d.encode())"]
    result = compile_source(CompilerConfig(cmd=fails_in_ram, sandbox="none"), "", "int f(void) { return 1; }")
    assert result.ok and Path(result.obj.decode()).parent == temp.resolve()
    assert len(asked) == 1 and asked[0] and asked[0][0].startswith("decompnet-")  # asked with its files still there
    in_compile.clear()
    asked.clear()
    monkeypatch.setattr(compiler, "_room", lambda folder: asked.append(folder) or real_room(folder))
    _compiled_in()
    assert asked == [str(ram)]  # (once, by work_parent: not again after a compile that worked)


def test_a_folder_that_goes_away_during_a_compile_is_left_too(tmp_path, monkeypatch, no_temp_vars):
    """An ejected RAM disk: our write finds no folder (ENOENT), and the folder itself is gone, so it's the folder's
    fault. The same error with the folder still there (a compiler that isn't installed) is the compile's own."""
    ram, temp = tmp_path / "ramdisk", tmp_path / "temp"
    ram.mkdir()
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(ram))
    real_in = compiler._compile_in

    def ejected(cfg, header, source, parent):
        if parent is not None:
            ram.rmdir()
            raise FileNotFoundError(errno.ENOENT, "No such file or directory")
        return real_in(cfg, header, source, parent)
    monkeypatch.setattr(compiler, "_compile_in", ejected)
    assert _compiled_in().parent == temp.resolve()
    ram.mkdir()

    def not_installed(cfg, header, source, parent):
        raise FileNotFoundError(errno.ENOENT, "No such file or directory: 'cc1'")
    monkeypatch.setattr(compiler, "_compile_in", not_installed)
    with pytest.raises(FileNotFoundError):
        _compiled_in()


def test_a_full_folder_is_said_once_however_much_room_it_loses(tmp_path, monkeypatch, caplog, no_temp_vars):
    """The room is in the message (so many MB free): the log line is keyed by the folder and what's wrong, not by its
    words. Once the folder works again, a later failure is said again."""
    ram, temp = tmp_path / "ramdisk", tmp_path / "temp"
    ram.mkdir()
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(ram))
    free = [100 * 1024 * 1024]
    real_room = compiler._room
    monkeypatch.setattr(compiler, "_room", lambda folder: free[0] if folder == str(ram) else real_room(folder))
    with caplog.at_level("WARNING", logger="decompdecomp"):
        for mb in (100, 90, 80):
            free[0] = mb * 1024 * 1024
            assert compiler.work_parent() is None
        free[0] = 1 << 40
        assert compiler.work_parent() == str(ram)
        free[0] = 10 * 1024 * 1024
        assert compiler.work_parent() is None
    said = [r.getMessage() for r in caplog.records if "is full" in r.getMessage()]
    assert len(said) == 2 and "100 MB free" in said[0] and "10 MB free" in said[1]
    assert f"compiles use {temp} (TMPDIR) meanwhile" in said[0]  # (the folder used instead, named)


def test_a_compile_folder_is_a_path_as_typed(tmp_path, monkeypatch, no_temp_vars):
    """Spaces, quotes and ~ as the user typed them; quotes alone are no folder (not ".", the app's own)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # (what ~ is on Windows: Python reads USERPROFILE there)
    assert compiler.normalize_work_dir(' "" ') == "" and compiler.normalize_work_dir("") == ""
    assert compiler.normalize_work_dir(None) == ""
    assert compiler.normalize_work_dir(f' "{tmp_path}" ') == str(tmp_path)
    assert compiler.normalize_work_dir("~/ram") == str(tmp_path / "ram")
    (tmp_path / "ram").mkdir()
    monkeypatch.setenv("DECOMP_COMPILE_DIR", " ~/ram ")
    assert compiler.work_parent() == str(tmp_path / "ram")


def test_the_files_a_compile_writes_elsewhere_follow_its_folder(tmp_path, monkeypatch, no_temp_vars):
    """WSL's script and the Linux runner's transfer file go where the running compile works: in a retry in the
    system's temp folder, there too (use_work_dir(None)); outside a compile, where compiles work."""
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram))
    assert compiler.active_work_parent() == str(ram)
    with compiler.use_work_dir(None):
        assert compiler.active_work_parent() is None
    with compiler.use_work_dir(str(ram)):
        assert compiler.active_work_parent() == str(ram)
    compiler.configure_work_dir(str(tmp_path / "gone"), required=True)
    assert compiler.active_work_parent() is None  # (whoever compiles has said why)


def test_wsls_script_for_a_compile_is_written_where_the_compile_works(tmp_path, monkeypatch, no_temp_vars):
    """Every WSL compile runs a small script: it was written in Windows' TEMP, on the SSD."""
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram))
    where = []

    def run(args, **kwargs):
        where.append(Path(args[-1]).parent)
        return subprocess.CompletedProcess(args, 0, b"", b"")
    monkeypatch.setattr(wsl, "path", lambda p: str(p))
    monkeypatch.setattr(wsl, "_stage_root", lambda: "/tmp")
    monkeypatch.setattr(wsl.subprocess, "run", run)
    wsl.run(["true"], tmp_path, 10)
    with compiler.use_work_dir(None):
        wsl.run(["true"], tmp_path, 10)
    assert where == [ram, Path(tempfile.gettempdir())]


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


def test_the_permuter_stops_its_project_when_compiles_cant_run(tmp_path, monkeypatch, no_temp_vars):
    """Asked before the hold, so the turn isn't counted (functions.permuted): the function isn't given up on for a
    disk it couldn't use."""
    from decompnet.app.permute import Permuter, State

    net = _rom_net(tmp_path)
    permuter, st = Permuter(net), State()
    compiler.configure_work_dir(str(tmp_path / "gone"), required=True)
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


# Review 2 of #357: a folder that goes away under a compiler that then fails, fills that stop compiles while the
# status says all's well, the compiler's own temporary files, a folder WSL can't see.

def _stand_in(base: Path, then: str) -> list[str]:
    """A compiler that, in the RAM disk, does `then` to it and fails as a compiler would (its error in its log); in any
    other folder it works, and its object says where it ran."""
    return [sys.executable, "-c", (
        "import os, shutil, sys\n"
        "d = os.getcwd()\n"
        f"base = {str(base)!r}\n"
        "if 'ramdisk' in d:\n"
        f"    {then}\n"
        "    sys.stderr.write('cc1: error: func.c: No such file or directory\\n')\n"
        "    sys.exit(1)\n"
        "open('func.o', 'wb').write(d.encode())\n")]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows can't move a folder a running program works in")
@pytest.mark.parametrize("required", [False, True])
def test_a_folder_that_goes_away_under_a_failing_compiler_isnt_a_c_failure(tmp_path, monkeypatch, caplog,
                                                                          no_temp_vars, required):
    """The compile folder moved away (an ejected RAM disk) while the compiler ran, and the compiler failed for it: not
    C that doesn't compile. Done again in the system's temp folder, or, with Require it, compiles stop."""
    ram, temp = tmp_path / "ramdisk", tmp_path / "temp"
    ram.mkdir()
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(ram), required=required)
    cmd = _stand_in(tmp_path, "os.rename(os.path.join(base, 'ramdisk'), os.path.join(base, 'gone'))")
    with caplog.at_level("WARNING", logger="decompdecomp"):
        if required:
            with pytest.raises(compiler.WorkDirProblem, match="isn't there"):
                compile_source(CompilerConfig(cmd=cmd, sandbox="none"), "", "int f(void) { return 1; }")
        else:
            result = compile_source(CompilerConfig(cmd=cmd, sandbox="none"), "", "int f(void) { return 1; }")
            assert result.ok and Path(result.obj.decode()).parent == temp.resolve()
    assert any("isn't there" in r.getMessage() for r in caplog.records)
    assert compiler.work_dir_status()["stopped"] is required  # (what the home page and Check say agrees)


def test_with_require_it_one_fill_is_tried_again_and_two_in_a_row_stop_compiles(tmp_path, monkeypatch,
                                                                               no_temp_vars):
    """Other compiles' files can fill the folder for a moment: once more in the same folder. Filling twice in a row is
    a folder too small, which stops compiles; the status then says so too, not that all's well."""
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram), required=True)
    real_in = compiler._compile_in
    fills = []

    def compile_in(cfg, header, source, parent):
        if len(fills) < fills_wanted:
            fills.append(parent)
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_in(cfg, header, source, parent)
    monkeypatch.setattr(compiler, "_compile_in", compile_in)
    fills_wanted = 1
    assert _compiled_in().parent == ram.resolve() and fills == [str(ram)]
    fills.clear()
    fills_wanted = 2
    with pytest.raises(compiler.WorkDirProblem, match="filled during 3 compiles: make it bigger"):
        _compiled_in()
    assert fills == [str(ram)] * 2
    status = compiler.work_dir_status()
    assert status["fills"] == 3 and "filled during 3 compiles" in status["problem"] and not status["stopped"]


def test_a_folder_filling_again_and_again_is_said_now_and_then(tmp_path, monkeypatch, caplog, no_temp_vars):
    """Said at the 1st, 10th and 100th fill: an undersized RAM disk is seen, not said once and then never again."""
    with caplog.at_level("WARNING", logger="decompdecomp"):
        for _ in range(120):
            compiler._filled("/Volumes/DecompRAM")
    said = [r.getMessage() for r in caplog.records]
    assert len(said) == 3 and "a compile" in said[0] and "10 compiles" in said[1] and "100 compiles" in said[2]


def test_a_relative_folder_isnt_used(tmp_path, monkeypatch, no_temp_vars):
    """"ram" would be found from whatever folder the app was started in."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "ram").mkdir()
    compiler.configure_work_dir("ram")
    assert compiler.work_parent() != "ram"
    assert "isn't a full path" in compiler.work_dir_status()["problem"]


def test_the_compilers_own_temporary_files_go_in_the_work_folder(tmp_path, monkeypatch, no_temp_vars):
    """GCC without -pipe writes its assembly to TMPDIR (TEMP and TMP on Windows): the app's, on the disk."""
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram))
    name = "TEMP" if os.name == "nt" else "TMPDIR"
    says = [sys.executable, "-c", f"import os; open('func.o', 'wb').write(os.environ[{name!r}].encode())"]
    result = compile_source(CompilerConfig(cmd=says, sandbox="none"), "", "int f(void) { return 1; }")
    assert result.ok
    tmp = Path(result.obj.decode())
    assert tmp.name == ".tmp" and tmp.parent.parent == ram  # (in this compile's work folder, gone with it)
    assert not list(ram.iterdir())


def test_wsls_script_gives_the_compiler_a_tmpdir_in_memory(tmp_path, monkeypatch, no_temp_vars):
    """WSL's /tmp is on its virtual disk: the script points TMPDIR at /dev/shm, or at the stage folder."""
    scripts = []

    def run(args, **kwargs):
        scripts.append(Path(args[-1]).read_text())
        return subprocess.CompletedProcess(args, 0, b"", b"")
    monkeypatch.setattr(wsl, "path", lambda p: str(p))
    monkeypatch.setattr(wsl, "_stage_root", lambda: "/dev/shm")
    monkeypatch.setattr(wsl.subprocess, "run", run)
    wsl.run(["true"], tmp_path, 10)
    wsl.run(["true"], tmp_path, 10, outputs=["func.o"], stage="/dev/shm/decompnet-test")
    assert "export TMPDIR=/dev/shm\n" in scripts[0]
    assert "export TMPDIR=/dev/shm/decompnet-test\n" in scripts[1]


@pytest.mark.parametrize("required", [False, True])
def test_a_folder_wsl_cant_see_isnt_used_for_wsl_compiles(tmp_path, monkeypatch, caplog, no_temp_vars, required):
    """A RAM disk WSL hasn't mounted: every WSL compile in it would fail as C that doesn't compile."""
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram), required=required)
    monkeypatch.setattr(wsl, "sees", lambda folder: False)
    monkeypatch.setattr(wsl, "path", lambda p: "/mnt/r")
    used = []
    monkeypatch.setattr(compiler, "_compile_in", lambda cfg, h, s, parent: used.append(parent) or
                        compiler.CompileResult(True, b"", ""))
    cfg = CompilerConfig(cmd=WHERE, sandbox="none", wsl=True)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        if required:
            with pytest.raises(compiler.WorkDirProblem, match="WSL can't see"):
                compile_source(cfg, "", "int f(void) { return 1; }")
            assert used == []
        else:
            compile_source(cfg, "", "int f(void) { return 1; }")
            compile_source(cfg, "", "int f(void) { return 1; }")
            assert used == [None, None]
    assert len([r for r in caplog.records if "WSL can't see" in r.getMessage()]) == 1
    used.clear()
    compile_source(CompilerConfig(cmd=WHERE, sandbox="none"), "", "int f(void) { return 1; }")
    assert used == [str(ram)]  # (compiles that don't run in WSL still use it)


def test_wsl_is_asked_once_whether_it_sees_a_folder(monkeypatch):
    asked = []
    answers = {"/mnt/r": 1, "/mnt/c/ram": 0}
    monkeypatch.setattr(wsl, "path", lambda p: "/mnt/r" if p.startswith("R:") else "/mnt/c/ram")
    monkeypatch.setattr(wsl, "_run", lambda args, timeout: asked.append(args[-1]) or (answers[args[-1]], ""))
    wsl._forget_seen()
    try:
        assert wsl.seen("R:\\") is None
        assert not wsl.sees("R:\\") and not wsl.sees("R:\\") and wsl.seen("R:\\") is False
        assert wsl.sees("C:\\ram") and wsl.sees("C:\\ram")
        assert asked == ["/mnt/r", "/mnt/c/ram"]
        monkeypatch.setattr(wsl, "STAGE_RETRY_SECONDS", 0)  # a no is asked again later (the drive may be mounted)
        answers["/mnt/r"] = 0
        assert wsl.sees("R:\\") and asked[-1] == "/mnt/r"
    finally:
        wsl._forget_seen()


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


@pytest.mark.parametrize("required", [False, True])
def test_a_ram_disks_folder_left_on_the_disk_isnt_used(tmp_path, monkeypatch, no_temp_vars, required):
    """Linux keeps the folder a tmpfs was mounted on after a restart: empty, on the disk, writable, with room. Saved as
    a mount point, it must still be one to be used."""
    ram, temp = tmp_path / "ramdisk", tmp_path / "temp"
    ram.mkdir()
    temp.mkdir()
    monkeypatch.setenv("TMPDIR", str(temp))
    compiler.configure_work_dir(str(ram), required=required, mounted=True)  # (was one when saved)
    if required:
        with pytest.raises(compiler.WorkDirProblem, match="isn't mounted"):
            _compiled_in()
    else:
        assert _compiled_in().parent == temp.resolve()
    status = compiler.work_dir_status()
    assert "isn't mounted" in status["problem"] and status["stopped"] is required
    compiler.configure_work_dir(str(ram), required=required, mounted=False)  # saved again as it is: used
    assert _compiled_in().parent == ram.resolve()


def test_a_folder_seen_as_a_mount_point_must_stay_one(tmp_path, monkeypatch, no_temp_vars):
    """DECOMP_COMPILE_DIR, or a folder mounted on after it was saved: seen as a mount point once, it's one from then on
    (until the setting is saved again)."""
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(ram))
    mounted = [True]
    monkeypatch.setattr(compiler, "is_mount_point", lambda folder: mounted[0] and folder == str(ram))
    assert compiler.work_parent() == str(ram)
    mounted[0] = False  # unmounted: the empty folder under it is left
    assert compiler.work_parent() != str(ram)
    assert "isn't mounted" in compiler.work_dir_status()["problem"]
    mounted[0] = True
    assert compiler.work_parent() == str(ram)


def test_settings_keep_whether_the_folder_is_a_mount_point():
    assert compiler.is_mount_point(os.path.abspath(os.sep)) and not compiler.is_mount_point("")
    assert not compiler.is_mount_point("relative") and not compiler.is_mount_point("/no/such/folder")



# The PS2 report (EE-GCC 2.95.2 on Windows 11): a Linux-only compiler there runs in WSL, and its work folder (the source,
# a copy of the project's headers) went to Windows' TEMP, on the SSD, for every compile before WSL copied it in.

def test_a_wsl_compile_works_in_wsls_memory_when_no_folder_is_chosen(tmp_path, monkeypatch, no_temp_vars):
    shm = tmp_path / "wsl-dev-shm"
    shm.mkdir()
    monkeypatch.setattr(wsl, "windows_shm", lambda: str(shm))
    used = []
    monkeypatch.setattr(compiler, "_compile_in", lambda cfg, h, s, parent: used.append(parent) or
                        compiler.CompileResult(True, b"", ""))
    compile_source(CompilerConfig(cmd=WHERE, sandbox="none", wsl=True), "", "int f(void) { return 1; }")
    compile_source(CompilerConfig(cmd=WHERE, sandbox="none"), "", "int f(void) { return 1; }")
    assert used == [str(shm), compiler.work_parent()]  # (a compile that doesn't run in WSL: as before)
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    monkeypatch.setattr(wsl, "sees", lambda folder: True)
    compiler.configure_work_dir(str(ram))  # (a folder the user chose comes first)
    used.clear()
    compile_source(CompilerConfig(cmd=WHERE, sandbox="none", wsl=True), "", "int f(void) { return 1; }")
    assert used == [str(ram)]


def test_wsls_memory_as_windows_reaches_it(tmp_path, monkeypatch):
    """\\\\wsl.localhost\\<distribution>\\dev\\shm, from the distribution WSL's probe named; only when its /dev/shm can
    take compiles."""
    monkeypatch.setattr(wsl.sys, "platform", "win32")
    monkeypatch.setattr(wsl, "_run", lambda args, timeout: (0, "distro Debian\nshm 4044620 KB free\n/dev/shm\n"))
    seen = []
    monkeypatch.setattr(wsl.os.path, "isdir", lambda p: seen.append(p) or p.startswith("\\\\wsl.localhost\\"))
    wsl._forget_stage_root()
    try:
        assert wsl.windows_shm() == "\\\\wsl.localhost\\Debian\\dev\\shm"
        monkeypatch.setattr(wsl.os.path, "isdir", lambda p: p.startswith("\\\\wsl$\\"))  # (Windows 10)
        assert wsl.windows_shm() == "\\\\wsl$\\Debian\\dev\\shm"
        monkeypatch.setattr(wsl, "_stage_root", lambda: "/tmp")
        assert wsl.windows_shm() is None
    finally:
        wsl._forget_stage_root()


def test_wsl_finds_its_own_files_from_their_windows_path(monkeypatch):
    monkeypatch.setattr(wsl.sys, "platform", "win32")
    assert wsl.path("\\\\wsl.localhost\\Debian\\dev\\shm\\decompnet-1\\func.c") == "/dev/shm/decompnet-1/func.c"
    assert wsl.path("\\\\wsl$\\Debian\\dev\\shm") == "/dev/shm"


# The PC report (a Mac Studio, many Deep permuter searches at once): a project built with its own build writes its
# unit's object for every try, and ninja its log and deps beside it. forks/memory.py keeps that folder in memory.

def _project(tmp_path: Path) -> tuple[Path, list[Path]]:
    root = tmp_path / "games" / "game-game"
    objs = root / "build" / "game" / "src" / "auto"
    objs.mkdir(parents=True)
    (objs / "text_00401000.obj").write_bytes(b"built")
    (root / "build" / "game" / "target").mkdir()
    return root, [objs / "text_00401000.obj", objs / "text_00402000.obj"]


def test_a_projects_objects_folder_is_build_version_and_the_first_folder_its_objects_share(tmp_path):
    from decompnet.forks import memory

    root, bases = _project(tmp_path)
    assert memory.objects_dir(root, bases) == root / "build" / "game" / "src"
    assert memory.objects_dir(root, [None, *bases]) == root / "build" / "game" / "src"
    assert memory.objects_dir(root, [root / "out" / "a.o"]) is None  # (laid out otherwise: left alone)
    assert memory.objects_dir(root, [root / "build" / "a.o"]) is None
    assert memory.objects_dir(root, []) is None
    # one unit: its object is never the folder (it was made in memory as a folder, and the build couldn't write it)
    assert memory.objects_dir(root, [root / "build" / "game" / "src" / "game.o"]) == root / "build" / "game" / "src"
    assert memory.objects_dir(root, [root / "build" / "src" / "game.o"]) is None  # (no version folder: left alone)


def test_a_projects_objects_move_to_memory_and_back(tmp_path):
    from decompnet.forks import memory

    root, bases = _project(tmp_path)
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    folder = memory.objects_dir(root, bases)
    target = memory.place(root, folder, str(ram))
    assert target.parents[3] == ram / memory.FOLDER  # <compile folder>/decompdecomp-builds/<project>/build/game/src
    assert os.path.islink(folder) or os.path.isjunction(folder)
    assert (folder / "auto" / "text_00401000.obj").read_bytes() == b"built"  # (what was built came along)
    assert (target / "auto" / "text_00401000.obj").is_file()
    (folder / "auto" / "text_00402000.obj").write_bytes(b"a try")  # the build writes through the link: in memory
    assert (target / "auto" / "text_00402000.obj").read_bytes() == b"a try"
    assert (root / "build" / "game" / "target").is_dir() and not os.path.islink(root / "build" / "game" / "target")
    assert memory.place(root, folder, str(ram)) == target  # (nothing to do: one link checked)
    shutil.rmtree(target)  # a restart: the RAM disk is empty
    assert memory.place(root, folder, str(ram)) == target and target.is_dir()
    assert memory.place(root, folder, None) == folder  # no compile folder in memory: an ordinary folder again
    assert folder.is_dir() and not os.path.islink(folder)
    assert ram.is_dir() and (ram / memory.FOLDER).is_dir()  # (the link went, never what it pointed to)


def test_two_projects_of_one_name_never_share_objects(tmp_path):
    from decompnet.forks import memory

    ram = tmp_path / "ramdisk"
    ram.mkdir()
    one, bases_one = _project(tmp_path / "home1")
    two, bases_two = _project(tmp_path / "home2")
    a = memory.place(one, memory.objects_dir(one, bases_one), str(ram))
    b = memory.place(two, memory.objects_dir(two, bases_two), str(ram))
    assert a != b and one.name == two.name


def test_the_objects_of_a_project_thats_gone_are_cleared(tmp_path):
    from decompnet.forks import memory

    ram = tmp_path / "ramdisk"
    ram.mkdir()
    kept, bases_kept = _project(tmp_path / "kept")
    gone, bases_gone = _project(tmp_path / "gone")
    a = memory.place(kept, memory.objects_dir(kept, bases_kept), str(ram))
    b = memory.place(gone, memory.objects_dir(gone, bases_gone), str(ram))
    memory._unlink(memory.objects_dir(gone, bases_gone))
    shutil.rmtree(tmp_path / "gone")
    memory.prune(str(ram))
    assert a.is_dir() and not b.exists()


def test_a_projects_build_puts_its_objects_in_memory_and_its_temporary_files_there(tmp_path, monkeypatch,
                                                                                   no_temp_vars):
    """ForkProject's build steps: the objects folder placed before each, and the step's TMPDIR in the compile folder."""
    from decompnet.forks.project import ForkProject, Unit

    root, bases = _project(tmp_path)
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram))
    fp = ForkProject(root)
    monkeypatch.setattr(ForkProject, "units", lambda self: [Unit(b.stem, None, b, None, False, None) for b in bases])
    name = "TEMP" if os.name == "nt" else "TMPDIR"
    code, said, _ = fp._execute([sys.executable, "-c", f"import os; print(os.environ[{name!r}])"], lambda *_: None,
                                60, None)
    from decompnet.forks import memory

    assert code == 0 and said[-1].strip() == str(memory.temp_dir(root, str(ram)))  # (the project's own, which prune clears)
    folder = root / "build" / "game" / "src"
    assert os.path.islink(folder) or os.path.isjunction(folder)
    compiler.configure_work_dir()  # no compile folder: back on the disk at the next step
    fp._execute([sys.executable, "-c", "pass"], lambda *_: None, 60, None)
    assert folder.is_dir() and not os.path.islink(folder)


def test_with_require_it_a_projects_build_stops_its_helpers_and_doesnt_run(tmp_path, monkeypatch, no_temp_vars):
    from decompnet.app.forkengine import ForkEngine

    told = []
    engine = ForkEngine.__new__(ForkEngine)
    engine.net = type("Net", (), {"on_compiles_stopped": staticmethod(lambda slug, why: told.append((slug, why)))})()
    compiler.configure_work_dir(str(tmp_path / "gone"), required=True)
    with pytest.raises(compiler.WorkDirProblem, match="isn't there"):
        engine._build_units({"id": 1, "slug": "game"}, None, [])
    assert told and told[0][0] == "game"


def test_a_link_to_the_right_folder_is_left_as_it_is(tmp_path, caplog):
    """Windows' os.readlink gives a junction's target with \\\\?\\ in front, so it never equalled the folder it
    was made to: every build step made the junction again, wrote project.txt and said so in the log (on Windows,
    this test failed so)."""
    import logging

    from decompnet.forks import memory

    root, bases = _project(tmp_path)
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    folder = memory.objects_dir(root, bases)
    target = memory.place(root, folder, str(ram))
    whose = target.parents[2] / memory.WHOSE
    written = whose.stat().st_mtime_ns
    caplog.clear()  # (the first place's own line: an earlier test can leave the logger at INFO)
    with caplog.at_level(logging.INFO, logger="decompdecomp"):
        assert memory.place(root, folder, str(ram)) == target
    assert not caplog.records and whose.stat().st_mtime_ns == written


def test_objects_that_dont_fit_stay_on_the_disk_and_arent_tried_again(tmp_path, monkeypatch, caplog):
    """A RAM disk too small for a project's objects: the copy filled it part way, every compile then found it full,
    and each build step tried the copy again."""
    import logging

    from decompnet.forks import memory

    root, bases = _project(tmp_path)
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    folder = memory.objects_dir(root, bases)
    room = shutil.disk_usage(ram)
    monkeypatch.setattr(memory.shutil, "disk_usage", lambda path: room._replace(free=compiler.ROOM_NEEDED))
    memory.forget()
    with caplog.at_level(logging.WARNING, logger="decompdecomp"):
        assert memory.place(root, folder, str(ram)) == folder
        assert memory.place(root, folder, str(ram)) == folder
    assert len([r for r in caplog.records if "stays on the disk" in r.getMessage()]) == 1  # (said once)
    assert folder.is_dir() and not os.path.islink(folder) and not (ram / memory.FOLDER).exists()
    monkeypatch.setattr(memory.shutil, "disk_usage", lambda path: room._replace(free=10 * compiler.ROOM_NEEDED))
    assert memory.place(root, folder, str(ram)) == folder  # (not tried again until the setting changes)
    memory.forget()
    assert memory.place(root, folder, str(ram)) != folder and memory._is_link(folder)  # (a junction on Windows)
    memory.forget()


def test_a_copy_that_fills_the_folder_leaves_nothing_behind_in_it(tmp_path, monkeypatch):
    from decompnet.forks import memory

    root, bases = _project(tmp_path)
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    folder = memory.objects_dir(root, bases)

    def fills(src, dst, **_):
        Path(dst, "auto").mkdir(parents=True, exist_ok=True)
        Path(dst, "auto", "text_00401000.obj").write_bytes(b"bu")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(memory.shutil, "copytree", fills)
    memory.forget()
    with pytest.raises(OSError):
        memory.place(root, folder, str(ram))
    assert not any((ram / memory.FOLDER).rglob("*.obj"))  # (the part copied went)
    assert (folder / "auto" / "text_00401000.obj").read_bytes() == b"built"  # (what's on the disk stayed)
    assert memory.place(root, folder, str(ram)) == folder  # (and it isn't copied again at the next step)
    memory.forget()


class _Builds:
    """A ForkProject stand-in whose builds fail until `fails` runs out, filling the compile folder as they go."""

    def __init__(self, fails: int):
        self.fails, self.runs = fails, 0

    def build_units(self, units):
        self.runs += 1
        self.fails -= 1
        return [(self.fails < 0, "") for _ in units]

    def build_all(self, failed=None):
        self.runs += 1
        self.fails -= 1
        if self.fails >= 0 and failed is not None:
            failed.append("build/game/src/auto/text_00401000.obj")
        return self.fails < 0, ""


def _engine(told: list):
    from decompnet.app.forkengine import ForkEngine

    engine = ForkEngine.__new__(ForkEngine)
    engine.net = type("Net", (), {"on_compiles_stopped": staticmethod(lambda slug, why: told.append((slug, why)))})()
    engine._build_locks = __import__("collections").defaultdict(__import__("threading").Lock)
    return engine


def test_a_project_build_the_compile_folder_failed_is_built_again_not_blamed_on_the_code(tmp_path, monkeypatch,
                                                                                        no_temp_vars):
    """A build that failed because the RAM disk filled (or went away) was the agent's BUILD ERROR: recorded, counted,
    and paid for in tokens. Now it's built again on the disk, and the log says why."""
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram))
    told, fp = [], _Builds(1)
    engine = _engine(told)
    real = compiler._usable
    monkeypatch.setattr(compiler, "_usable", lambda folder: ("full", f"{folder} is full") if fp.runs else real(folder))
    assert engine._build_units({"id": 1, "slug": "game"}, fp, ["unit"]) == [(True, "")] and fp.runs == 2
    failed: list[str] = []
    fp = _Builds(1)
    assert engine._build_all({"id": 1, "slug": "game"}, fp, failed=failed)[0] and fp.runs == 2 and not failed
    assert not told


def test_a_failed_build_with_the_compile_folder_fine_is_the_codes(tmp_path, monkeypatch, no_temp_vars):
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram))
    told, fp = [], _Builds(5)
    assert _engine(told)._build_units({"id": 1, "slug": "game"}, fp, ["unit"]) == [(False, "")] and fp.runs == 1


def test_with_require_it_a_build_the_compile_folder_failed_stops_the_projects_helpers(tmp_path, monkeypatch,
                                                                                    no_temp_vars):
    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram), required=True)
    told, fp = [], _Builds(1)
    real = compiler._usable
    monkeypatch.setattr(compiler, "_usable", lambda folder: ("full", f"{folder} is full") if fp.runs else real(folder))
    with pytest.raises(compiler.WorkDirProblem, match="is full"):
        _engine(told)._build_units({"id": 1, "slug": "game"}, fp, ["unit"])
    assert fp.runs == 1 and told and told[0][0] == "game"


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
    compiler.configure_work_dir(str(tmp_path / "gone"), required=True)
    with pytest.raises(compiler.WorkDirProblem):
        JudgeMixin._judge_with(net, {"id": 1, "slug": "game", "root": str(tmp_path)}, {"unit": "u"}, "tc", [],
                                 "int f(void) { return 1; }")
    assert told and told[0][0] == "game"


def test_m2cs_files_go_where_compiles_work(tmp_path, monkeypatch, no_temp_vars):
    """A draft for every claim and every function the autopilot tries, each with the project's whole context."""
    from decompnet import seeds

    ram = tmp_path / "ramdisk"
    ram.mkdir()
    compiler.configure_work_dir(str(ram))
    seen = []

    def run(argv, **_):
        seen.append(Path(argv[-1]).parent)
        return subprocess.CompletedProcess(argv, 0, "int f(void) { return 1; }", "")

    monkeypatch.setattr(seeds, "available", lambda: True)
    monkeypatch.setattr(seeds.subprocess, "run", run)
    assert seeds.run_m2c("glabel f\n", "f", "mips-ido-c", context_header="int g;")
    assert seen and seen[0].parent == ram
