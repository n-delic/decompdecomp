"""WSL compiler staging: complete tool caches, fresh installs, quoted paths, and real 32-bit compiles when installed."""

import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from decompnet import compiler, toolchains, wsl
from decompnet.compiler import CompilerConfig, compile_source
from decompnet.elfobj import extract_function
from decompnet.project import compiler_config


@pytest.fixture
def tool_cache(tmp_path, monkeypatch):
    directories = tuple(tmp_path / name for name in ("compiler's tools", "runtime-i386"))
    for directory in directories:
        directory.mkdir()
        (directory / toolchains.MANIFEST).write_text('{"version":1}')
    monkeypatch.setattr(wsl, "_prepared_tools", set())
    monkeypatch.setattr(wsl, "_cache_directory", lambda: "/home/test/.cache/decompnet/toolchains")
    monkeypatch.setattr(wsl, "path", str)
    calls = []

    def run(argv, cwd, timeout):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(wsl, "run", run)
    return directories, calls


def test_parallel_compiles_share_one_complete_linux_tool_cache(tool_cache):
    from concurrent.futures import ThreadPoolExecutor

    directories, calls = tool_cache
    with ThreadPoolExecutor(4) as pool:
        paths = list(pool.map(lambda _: wsl.prepare_tools(directories), range(8)))
    assert len(calls) == 1 and all(path == paths[0] for path in paths)
    assert all(path.startswith("/home/test/.cache/decompnet/toolchains/") for path in paths[0])
    script = calls[0][-1]
    assert f"cp -R {shlex.quote(str(directories[0]))}" in script
    assert 'mv -T "$stage"' in script and '/.ready' in script


def test_reinstalling_a_compiler_gets_a_fresh_linux_copy(tool_cache):
    directories, calls = tool_cache
    first = wsl.prepare_tools(directories)
    (directories[0] / toolchains.MANIFEST).write_text('{"version":2}')
    assert wsl.prepare_tools(directories) != first and len(calls) == 2


def test_a_failed_linux_copy_is_not_cached(tool_cache, monkeypatch):
    directories, _ = tool_cache
    calls = []

    def failed(argv, *args):
        calls.append(argv)
        return subprocess.CompletedProcess(argv, 1, "", "no space left")
    monkeypatch.setattr(wsl, "run", failed)
    for _ in range(2):
        with pytest.raises(OSError, match="no space left"):
            wsl.prepare_tools(directories)
    assert len(calls) == 2 and not wsl._prepared_tools


def test_linux_keeps_using_the_original_pinned_compiler(monkeypatch, tmp_path):
    monkeypatch.setattr(toolchains.sys, "platform", "linux")
    monkeypatch.delenv("DECOMP_WSL", raising=False)
    monkeypatch.setattr(toolchains, "runtime_dirs", lambda _: (tmp_path,))
    monkeypatch.setattr(wsl, "prepare_tools", lambda *_: pytest.fail("a native Linux compiler was copied to WSL"))
    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": "gcc-2.7.2-kmc"}})
    assert not cfg.wsl and cfg.cmd[0].startswith(str(tmp_path))


def test_windows_compiles_headers_from_paths_with_spaces_and_unicode(tmp_path):
    if sys.platform != "win32" or toolchains.installed("gcc-2.7.2-kmc") is None:
        pytest.skip("needs the pinned N64 compiler on Windows and WSL 2")
    if not wsl.status()[0]:
        pytest.skip("needs a working WSL 2 distribution")
    headers = tmp_path / "headers with spaces ü"
    headers.mkdir()
    (headers / "extra.h").write_bytes(b'#define ANSWER \\\r\n7\r\n')
    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": "gcc-2.7.2-kmc"}})
    cfg.include_dirs = (str(headers),)
    result = compile_source(cfg, '#include "extra.h"\n', 'int example(void) { return ANSWER; }')
    plain = compile_source(cfg, '', 'int example(void) { return 7; }')
    assert result.ok and plain.ok, result.log + plain.log
    assert extract_function(result.obj, "example").code == extract_function(plain.obj, "example").code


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
@pytest.mark.parametrize("free,root", [("1048576", "/dev/shm"), ("131072", "/tmp"), ("", "/tmp")])
def test_wsls_probe_skips_a_full_shared_memory(tmp_path, free, root):
    mounts = tmp_path / "mounts"
    mounts.write_text("tmpfs /dev/shm tmpfs rw,nosuid,nodev 0 0\n")
    probe = _probe(mounts, free)
    said = subprocess.run(["sh", "-c", probe], capture_output=True, text=True).stdout.split("\n")
    assert said[0].startswith("distro ") and said[1] == f"shm {free or 'none'} KB free" and said[2] == root


def test_wsl_is_asked_once_whether_it_sees_a_folder(monkeypatch):
    asked = []
    answers = {"/mnt/r": 1, "/mnt/c/ram": 0}
    monkeypatch.setattr(wsl, "path", lambda p: "/mnt/r" if p.startswith("R:") else "/mnt/c/ram")
    monkeypatch.setattr(wsl, "_run", lambda args, timeout: asked.append(args[-1]) or (answers[args[-1]], ""))
    wsl._forget_seen()
    try:
        assert not wsl.sees("R:\\") and not wsl.sees("R:\\")
        assert wsl.sees("C:\\ram") and wsl.sees("C:\\ram")
        assert asked == ["/mnt/r", "/mnt/c/ram"]
        monkeypatch.setattr(wsl, "STAGE_RETRY_SECONDS", 0)  # a no is asked again later (the drive may be mounted)
        answers["/mnt/r"] = 0
        assert wsl.sees("R:\\") and asked[-1] == "/mnt/r"
    finally:
        wsl._forget_seen()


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


def test_a_compiles_script_and_the_compilers_temporary_files_stay_out_of_the_temp_folder(tmp_path, monkeypatch):
    """Every WSL compile runs a small script: it was written in Windows' TEMP, on the SSD. A compile's (`stage`) goes
    in its work folder, and GCC's assembly in the stage folder, not WSL's /tmp on its virtual disk."""
    scripts = []

    def run(args, **kwargs):
        scripts.append((Path(args[-1]).parent, Path(args[-1]).read_text()))
        return subprocess.CompletedProcess(args, 0, b"", b"")
    monkeypatch.setattr(wsl, "path", str)
    monkeypatch.setattr(wsl, "_stage_root", lambda: "/dev/shm")
    monkeypatch.setattr(wsl.subprocess, "run", run)
    wsl.run(["true"], tmp_path, 10, outputs=["func.o"], stage="/dev/shm/decompnet-test")
    wsl.run(["true"], tmp_path, 10, outputs=["func.o"])  # (a build's, in the user's project)
    assert [where for where, _ in scripts] == [tmp_path, Path(tempfile.gettempdir())]
    assert "export TMPDIR=/dev/shm/decompnet-test\n" in scripts[0][1]
    assert not list(tmp_path.iterdir())


def test_a_wsl_compile_works_in_the_chosen_folder_wsl_sees_else_in_wsls_memory(tmp_path, monkeypatch, caplog):
    """A RAM disk WSL hasn't mounted: every WSL compile in it would fail as C that doesn't compile."""
    shm, ram = tmp_path / "wsl-dev-shm", tmp_path / "ramdisk"
    shm.mkdir()
    ram.mkdir()
    monkeypatch.setattr(compiler, "_OWN", "")
    monkeypatch.setattr(compiler, "_SHM", str(tmp_path / "no-dev-shm"))
    monkeypatch.setattr(wsl, "path", lambda p: "/mnt/r")
    monkeypatch.setattr(wsl, "windows_shm", lambda: str(shm))
    seen = []
    monkeypatch.setattr(wsl, "sees", lambda folder: seen.append(folder) or len(seen) == 1)
    used = []

    def compiled(cfg, work, argv, timeout, **_):
        used.append(work.parent)
        (work / "func.o").write_bytes(b"ok")
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(compiler, "_exec", compiled)
    cfg = CompilerConfig(cmd=["cc"], wsl=True)
    assert compile_source(cfg, "", "int f(void) { return 1; }").ok
    compiler.configure_compile_dir(str(ram))
    with caplog.at_level("WARNING", logger="decompdecomp"):
        for _ in range(3):
            assert compile_source(cfg, "", "int f(void) { return 1; }").ok
    assert used == [shm, ram, shm, shm] and seen == [str(ram)] * 3
    assert len([r for r in caplog.records if "WSL can't see" in r.getMessage()]) == 1
