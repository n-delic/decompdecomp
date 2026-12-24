"""WSL compiler staging: complete tool caches, fresh installs, quoted paths, and real 32-bit compiles when installed."""

import shlex
import subprocess
import sys

import pytest

from decompnet import toolchains, wsl
from decompnet.compiler import compile_source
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


def test_staging_driver_folder_without_manifest_tracks_its_files(tool_cache):
    directories, calls = tool_cache
    driver = directories[0] / 'n64-driver'
    driver.mkdir()
    source = driver / 'driver.py'
    source.write_text('first')
    staged = wsl.prepare_tools((*directories, driver))
    source.write_text('second')
    assert wsl.prepare_tools((*directories, driver)) != staged
    assert len(calls) == 2


def test_a_folder_without_a_manifest_is_keyed_without_reading_its_files(tool_cache, monkeypatch):
    """#198: a user's kit has no manifest, and every compile read and hashed the whole of it before the cache was
    looked at. Names, sizes and times are enough to tell an unchanged folder; a changed one is staged again."""
    import io
    import os
    from pathlib import Path

    directories, calls = tool_cache
    kit = directories[0].parent / "SDK"
    (kit / "lib").mkdir(parents=True)
    library = kit / "lib" / "big.lib"
    library.write_bytes(b"first")
    read, real = [], io.open

    def opened(file, *args, **kwargs):
        if isinstance(file, (str, Path)) and Path(file).is_relative_to(kit):
            read.append(file)
        return real(file, *args, **kwargs)
    monkeypatch.setattr(io, "open", opened)  # (what Path.open and read_bytes call)
    assert library.read_bytes() == b"first" and read  # (the stand-in sees a read)
    read.clear()
    staged = wsl.prepare_tools((kit, *directories))
    assert wsl.prepare_tools((kit, *directories)) == staged and len(calls) == 1 and not read
    before = library.stat()
    library.write_bytes(b"other")  # (the same size: its time tells)
    os.utime(library, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    changed = wsl.prepare_tools((kit, *directories))
    assert changed != staged and len(calls) == 2
    library.rename(kit / "lib" / "BIG.LIB")
    assert wsl.prepare_tools((kit, *directories)) != changed and len(calls) == 3


def test_a_kit_folder_named_like_the_driver_folder_stages_apart(tool_cache, tmp_path):
    """A user's SN kit kept in a folder called `n64` beside the SN driver's own folder (consoles/n64): staged by name,
    the second copy went inside the first (cache/<hash>/n64/n64/sn64.py) while `{driver}` named cache/<hash>/n64/sn64.py.
    Each folder has its own place, and the paths returned are the places its script copies to."""
    from pathlib import Path

    from decompnet.consoles import n64

    directories, calls = tool_cache
    kit = tmp_path / "n64"
    kit.mkdir()
    (kit / "cc1n64.exe").write_bytes(b"kit")
    driver = Path(n64.__file__).parent
    assert (driver / "sn64.py").is_file() and driver.name == kit.name
    staged = wsl.prepare_tools((kit, *directories, driver))
    copies = [shlex.split(line)[2:4] for line in calls[0][-1].splitlines() if line.strip().startswith("cp -R")]
    assert [source for source, _ in copies] == [str(kit), *map(str, directories), str(driver)]
    cache = staged[0].rsplit("/", 1)[0]
    assert [place.replace("$stage", cache) for _, place in copies] == list(staged)
    assert len(set(staged)) == len(staged)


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
