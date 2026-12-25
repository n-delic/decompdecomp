"""Where a compile's files go (compiler.compile_source, seeds.run_m2c): the compile folder chosen in Settings or
DECOMP_COMPILE_DIR, the include directory cached once per header version instead of copied into every work
folder, the compiler's own temporary files, and what happens when the chosen folder can't be used. A Deep
permuter search compiles every variant it tries, and every one of them wrote to the disk."""

import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

import pytest

from decompnet import compiler, seeds, wsl
from decompnet.compiler import CompilerConfig, compile_source

# A stand-in compiler: its object is the folder it ran in, so a test can see where the compile's files went.
WHERE = [sys.executable, "-c", "import os; open('func.o', 'wb').write(os.getcwd().encode())"]
# ...and one that writes the folder its {include} really is (through the work folder's link), to see which cache
# entry the headers came from.
INCLUDE = [sys.executable, "-c", "import os, sys; open('func.o', 'wb').write(os.path.realpath(sys.argv[1]).encode())",
           "{include}"]


@pytest.fixture
def no_temp_vars(monkeypatch):
    """Nothing inherited from the launcher or an earlier test: where a compile's files go, each test decides
    (tempfile keeps the temp folder it found first)."""
    for name in ("DECOMP_COMPILE_DIR", "TMPDIR", "TEMP", "TMP"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(tempfile, "tempdir", None)
    monkeypatch.setattr(compiler, "_SHM", str(Path(tempfile.gettempdir()) / "no-dev-shm"))  # Linux's default: none
    monkeypatch.setattr(compiler, "_OWN", "")  # an app an earlier test started set it
    compiler.configure_compile_dir("")
    yield
    compiler.configure_compile_dir("")


def _system_temp(monkeypatch, tmp_path, name="temp"):
    """The folder a compile works in when no compile folder is chosen: what tempfile reads (TMPDIR), freshly."""
    folder = tmp_path / name
    folder.mkdir()
    monkeypatch.setenv("TMPDIR", str(folder))
    monkeypatch.setattr(tempfile, "tempdir", None)
    return folder


def _compile(cmd=WHERE, context="", include_dirs=(), source="int f(void) { return 1; }", sandbox="none", **cfg):
    return compile_source(CompilerConfig(cmd=list(cmd), sandbox=sandbox,
                                         include_dirs=tuple(str(d) for d in include_dirs), **cfg), context, source)


def _entries(cache):
    """A cache's entries, without the lock file that says its app is running."""
    return sorted(p for p in cache.iterdir() if p.name != ".lock")


def _chosen(tmp_path, name="ram disk"):
    folder = tmp_path / name
    folder.mkdir()
    compiler.configure_compile_dir(str(folder))
    return folder


def test_a_compile_works_in_the_chosen_folder_and_is_gone_after_it(tmp_path, no_temp_vars):
    chosen = _chosen(tmp_path)
    result = _compile()
    assert result.ok, result.log
    work = Path(result.obj.decode())
    assert work.parent == chosen and work.name.startswith("decompnet-")
    assert not work.exists()  # the work folder is removed after the compile
    assert [p.name.startswith(compiler._CACHE_PREFIX) for p in chosen.iterdir()] == [True]  # the headers' cache


def test_decomp_compile_dir_comes_before_the_saved_setting(tmp_path, monkeypatch, no_temp_vars):
    saved, launched = tmp_path / "saved", tmp_path / "launched"
    for folder in (saved, launched):
        folder.mkdir()
    temp = _system_temp(monkeypatch, tmp_path)
    compiler.configure_compile_dir(str(saved))
    assert Path(_compile().obj.decode()).parent == saved
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(launched))  # a launch's own choice
    assert Path(_compile().obj.decode()).parent == launched
    monkeypatch.setenv("DECOMP_COMPILE_DIR", "")  # empty: not chosen, the saved setting is
    assert Path(_compile().obj.decode()).parent == saved
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(tmp_path / "unmounted"))  # a RAM disk gone after a restart
    assert Path(_compile().obj.decode()).parent == temp


def test_a_compile_folder_is_a_path_as_typed(tmp_path, monkeypatch, no_temp_vars):
    """Spaces, quotes and ~ as the user typed them; quotes alone are no folder (not ".", the app's own)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # (what ~ is on Windows)
    assert compiler.normalize_compile_dir(None) == "" and compiler.normalize_compile_dir("") == ""
    assert compiler.normalize_compile_dir(' "" ') == ""
    assert compiler.normalize_compile_dir(f' "{tmp_path}" ') == str(tmp_path)
    assert compiler.normalize_compile_dir(str(tmp_path / "ram disk")) == str(tmp_path / "ram disk")
    (tmp_path / "ram").mkdir()
    monkeypatch.setenv("DECOMP_COMPILE_DIR", " ~/ram ")
    assert Path(_compile().obj.decode()).parent == tmp_path / "ram"


def test_a_missing_relative_or_file_folder_is_passed_over_and_said_once(tmp_path, monkeypatch, caplog, no_temp_vars):
    """The compile works in the system's temp folder, and each problem is said once, again only when the setting
    is saved again."""
    temp = _system_temp(monkeypatch, tmp_path)
    a_file = tmp_path / "file.txt"
    a_file.write_text("x")
    for folder, says in ((str(tmp_path / "gone"), "isn't there"), ("relative", "isn't a full path"),
                         (str(a_file), "isn't there")):
        compiler.configure_compile_dir(folder)
        with caplog.at_level("WARNING", logger="decompdecomp"):
            for _ in range(2):
                result = _compile()
                assert result.ok, result.log
                assert Path(result.obj.decode()).parent == temp
        said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("compile folder")]
        assert len(said) == 1 and says in said[0]
        caplog.clear()
        compiler.configure_compile_dir(folder)  # the setting saved again: the problem is said again
        _compile()
        said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("compile folder")]
        assert len(said) == 1 and says in said[0]
        caplog.clear()


@pytest.mark.skipif(getattr(os, "geteuid", lambda: 1)() == 0, reason="root writes into a read-only folder too")
@pytest.mark.skipif(os.name == "nt", reason="Windows ignores a folder's read-only mark (os.access says writable); "
                    "the folder's real refusal falls back as in the test after this one")
def test_an_unwritable_folder_is_passed_over_too(tmp_path, monkeypatch, caplog, no_temp_vars):
    temp = _system_temp(monkeypatch, tmp_path)
    locked = tmp_path / "locked"
    locked.mkdir()
    os.chmod(locked, 0o500)
    compiler.configure_compile_dir(str(locked))
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert Path(_compile().obj.decode()).parent == temp
    assert len([r for r in caplog.records if r.getMessage().startswith("compile folder")]) == 1
    os.chmod(locked, 0o700)


def test_a_chosen_folder_that_fails_while_the_compile_sets_itself_up_falls_back_once(
        tmp_path, monkeypatch, caplog, no_temp_vars):
    """The folder filled or vanished between being chosen and used: the compile is done once in the system's
    temp folder, and the problem is said once, not per compile."""
    chosen = _chosen(tmp_path, "ram")
    temp = _system_temp(monkeypatch, tmp_path)
    real_mkdtemp = tempfile.mkdtemp

    def refuses(suffix=None, prefix=None, dir=None, *args, **kwargs):
        if dir is not None and str(dir) == str(chosen):
            raise OSError(28, "No space left on device")
        return real_mkdtemp(suffix, prefix, dir, *args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", refuses)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        for _ in range(2):
            result = _compile()
            assert result.ok, result.log
            assert Path(result.obj.decode()).parent == temp
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("compile folder")]
    assert len(said) == 1 and "No space left" in said[0]


def test_a_chosen_folder_the_header_cache_cannot_be_built_in_falls_back_once(
        tmp_path, monkeypatch, caplog, no_temp_vars):
    """The work folder could be made but the cache could not: the whole compile moves to the system's temp
    folder, cache included."""
    chosen = _chosen(tmp_path, "ram")
    temp = _system_temp(monkeypatch, tmp_path)
    real_write = compiler._write_headers

    def refuses(files, target):
        if chosen in target.parents:
            raise OSError(28, "No space left on device")
        return real_write(files, target)

    monkeypatch.setattr(compiler, "_write_headers", refuses)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        result = _compile()
        assert result.ok, result.log
        assert Path(result.obj.decode()).parent == temp
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("compile folder")]
    assert len(said) == 1 and "No space left" in said[0]
    assert any(p.name.startswith(compiler._CACHE_PREFIX) for p in temp.iterdir())  # the fallback's cache
    assert [e for p in chosen.iterdir() if p.name.startswith(compiler._CACHE_PREFIX)
            for e in _entries(p)] == []  # no half-built entry left in the chosen folder


def test_a_compiler_that_fails_is_answered_not_retried(tmp_path, monkeypatch, no_temp_vars):
    """A failed compile could be the C's fault: it's a failed CompileResult, never a second try in another
    folder."""
    chosen = _chosen(tmp_path, "ram")
    calls = []
    real_exec = compiler._exec

    def spy(cfg, work, argv, timeout, cwd=None, bind=None, tmp_env=False, **stage):
        calls.append(work)
        return real_exec(cfg, work, argv, timeout, cwd=cwd, bind=bind, tmp_env=tmp_env, **stage)

    monkeypatch.setattr(compiler, "_exec", spy)
    result = _compile(cmd=[sys.executable, "-c", "import sys; sys.exit(3)"])
    assert not result.ok and "compiler exited with 3" in result.log
    assert len(calls) == 1 and calls[0].parent == chosen


def test_the_headers_come_from_one_cached_directory_not_the_work_folder(tmp_path, monkeypatch, no_temp_vars):
    """The project's include directories and context.h, copied into every work folder until now: cached once
    per contents and read in place ({include}), context.h winning over a same-named header and CRLF gone."""
    chosen = _chosen(tmp_path, "ram")
    headers = tmp_path / "include"
    (headers / "sub").mkdir(parents=True)
    (headers / "sub" / "util.h").write_bytes(b"int util(void);\r\n")  # CRLF: old GCCs don't continue macros before it
    (headers / "context.h").write_text("#define LOSES 1\n")  # the shared header from the database wins over it
    seen = []
    real_exec = compiler._exec

    def spy(cfg, work, argv, timeout, cwd=None, bind=None, tmp_env=False, **stage):
        seen.append((work / "include").is_symlink() or os.path.isjunction(work / "include"))
        return real_exec(cfg, work, argv, timeout, cwd=cwd, bind=bind, tmp_env=tmp_env, **stage)

    monkeypatch.setattr(compiler, "_exec", spy)

    def once():
        result = _compile(cmd=INCLUDE, context="int shared(void);\n", include_dirs=[headers])
        assert result.ok, result.log
        return Path(result.obj.decode())

    entry = once()
    assert entry.parent.parent == chosen and entry.parent.name.startswith(compiler._CACHE_PREFIX)
    if os.name != "nt":  # this process's own: no other user reads or replaces its headers
        assert entry.parent.stat().st_mode & 0o077 == 0
    assert seen[0]  # the work folder's include/ is a link to the entry, no copy
    assert (entry / "sub" / "util.h").read_bytes() == b"int util(void);\n"  # CRLF normalized
    assert (entry / "context.h").read_text() == "int shared(void);\n"  # the shared header wins
    before = (entry / "context.h").stat().st_mtime_ns
    assert once() == entry  # the same entry, ...
    assert (entry / "context.h").stat().st_mtime_ns == before  # ...not rewritten
    assert _entries(entry.parent) == [entry]  # and the only one


def test_a_changed_header_is_a_new_cached_directory_and_the_old_one_comes_back(tmp_path, no_temp_vars):
    _chosen(tmp_path, "ram")
    headers = tmp_path / "include"
    headers.mkdir()
    (headers / "util.h").write_text("int util(void);\n")

    def entry_of(context, util="int util(void);\n"):
        (headers / "util.h").write_text(util)
        result = _compile(cmd=INCLUDE, context=context, include_dirs=[headers])
        assert result.ok, result.log
        return Path(result.obj.decode())

    first = entry_of("int a(void);\n")
    second = entry_of("int b(void);\n")  # the shared header changed
    assert second != first and (second / "context.h").read_text() == "int b(void);\n"
    third = entry_of("int a(void);\n", util="int util2(void);\n")  # a header in an include dir changed
    assert third not in (first, second) and (third / "util.h").read_text() == "int util2(void);\n"
    before = (first / "context.h").stat().st_mtime_ns
    assert entry_of("int a(void);\n") == first  # the old contents: the original entry again
    assert (first / "context.h").stat().st_mtime_ns == before  # reused, not rebuilt
    assert len(_entries(first.parent)) == 3


def test_a_compile_with_no_include_dirs_still_caches_its_context_header(tmp_path, no_temp_vars):
    _chosen(tmp_path, "ram")
    result = _compile(cmd=INCLUDE, context="int shared(void);\n")
    assert result.ok, result.log
    entry = Path(result.obj.decode())
    assert entry.parent.name.startswith(compiler._CACHE_PREFIX)
    assert list(entry.iterdir()) == [entry / "context.h"]
    assert (entry / "context.h").read_text() == "int shared(void);\n"


def test_many_compiles_of_one_header_version_share_one_complete_entry(tmp_path, no_temp_vars):
    """Several compiles of the same key at once: all succeed, one entry, no half-built leftovers."""
    chosen = _chosen(tmp_path, "ram")  # the entry must end up there even when races build it
    headers = tmp_path / "include"
    headers.mkdir()
    (headers / "util.h").write_bytes(b"int util(void);\r\n")  # CRLF rewritten while building: several build at once
    results = []
    start = threading.Barrier(8)

    def one():
        start.wait()
        results.append(_compile(cmd=INCLUDE, context="int shared(void);\n", include_dirs=[headers]))

    threads = [threading.Thread(target=one) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    for r in results:
        assert r.ok, r.log
    entries = {Path(r.obj.decode()) for r in results}
    assert len(entries) == 1
    entry = entries.pop()
    assert entry.parent.parent == chosen  # the cache under the chosen folder, ...
    assert _entries(entry.parent) == [entry]  # ...one entry, built once
    assert (entry / "util.h").read_bytes() == b"int util(void);\n"


def test_the_cache_keeps_the_newest_few_and_every_entry_a_compile_reads(tmp_path, no_temp_vars):
    """Entries no compile reads go once more than _CACHE_KEEP are kept, least recently used first; one that a
    compile is reading stays however old it is (a project whose header hasn't changed for hours)."""
    chosen = _chosen(tmp_path, "ram")
    with compiler._cached_headers({"context.h": b"int held;\n"}, str(chosen)) as held:
        entries = [Path(_compile(cmd=INCLUDE, context=f"int v{i};\n").obj.decode()) for i in range(12)]
        assert held.is_dir()  # in use: kept, though the oldest
        assert [e.is_dir() for e in entries] == [False] * 5 + [True] * 7  # the newest seven and the held one
    assert held.is_dir()  # idle now, and one of the newest eight
    assert Path(_compile(cmd=INCLUDE, context="int v11;\n").obj.decode()) == entries[-1]  # used again: reused
    _compile(cmd=INCLUDE, context="int new;\n")
    assert not held.is_dir() and entries[-1].is_dir()  # the least recently used went first


def test_a_cache_entry_that_vanished_is_built_again(tmp_path, no_temp_vars):
    """A RAM disk made again after a restart is empty: the cache doesn't hand out a folder that's gone."""
    _chosen(tmp_path, "ram")
    entry = Path(_compile(cmd=INCLUDE, context="int a;\n").obj.decode())
    # the whole cache on Linux and macOS; on Windows, which deletes no file a running process holds open (the cache's
    # lock), only the entry: a RAM disk there can't go while the app has files on it
    shutil.rmtree(entry if os.name == "nt" else entry.parent)
    again = Path(_compile(cmd=INCLUDE, context="int a;\n").obj.decode())
    assert (again / "context.h").read_text() == "int a;\n"


def test_a_project_folder_that_cannot_be_read_is_not_blamed_on_the_compile_folder(tmp_path, caplog, no_temp_vars):
    chosen = _chosen(tmp_path, "ram")
    with caplog.at_level("WARNING", logger="decompdecomp"), pytest.raises(FileNotFoundError, match="gone"):
        _compile(include_dirs=[tmp_path / "gone"])
    assert list(chosen.iterdir()) == []  # nothing was set up for it
    assert not [r for r in caplog.records if r.getMessage().startswith("compile folder")]


def test_a_read_only_crlf_header_compiles(tmp_path, no_temp_vars):
    """Its copy was read-only too, so making its CRLF LF failed."""
    _chosen(tmp_path, "ram")
    headers = tmp_path / "headers"
    headers.mkdir()
    (headers / "a.h").write_bytes(b"int a;\r\n")
    (headers / "a.h").chmod(0o444)
    entry = Path(_compile(cmd=INCLUDE, include_dirs=[headers]).obj.decode())
    assert (entry / "a.h").read_bytes() == b"int a;\n"


def test_an_edit_behind_a_linked_folder_is_a_new_entry(tmp_path, no_temp_vars):
    """An include directory can link to a folder elsewhere: its headers were copied, but an edit to one wasn't seen."""
    _chosen(tmp_path, "ram")
    (tmp_path / "shared").mkdir()
    (tmp_path / "headers").mkdir()
    compiler._link_dir(tmp_path / "shared", tmp_path / "headers" / "sub")
    for text in ("int one;\n", "int two;\n"):
        (tmp_path / "shared" / "b.h").write_text(text)
        entry = Path(_compile(cmd=INCLUDE, include_dirs=[tmp_path / "headers"]).obj.decode())
        assert (entry / "sub" / "b.h").read_text() == text


@pytest.mark.skipif(os.name == "nt", reason="Windows deletes no file a process holds open, so its cache can't vanish")
def test_a_vanished_caches_lock_is_let_go(tmp_path, no_temp_vars):
    _chosen(tmp_path, "ram")
    root = Path(_compile(cmd=INCLUDE).obj.decode()).parent
    held = next(f for r, f in compiler._CACHE_HELD.items() if r.samefile(root))
    shutil.rmtree(root)
    assert _compile().ok
    assert held.closed and len(compiler._CACHE_HELD) == 1


@pytest.mark.skipif(os.name == "nt", reason="a symlink needs admin rights on Windows, and /dev/shm is Linux's")
def test_a_link_named_like_a_cache_is_left_alone(tmp_path, no_temp_vars):
    """Anyone can put one in /dev/shm: what it leads to isn't ours to lock or remove."""
    chosen = _chosen(tmp_path, "ram")
    (tmp_path / "theirs").mkdir()
    (tmp_path / "theirs" / ".lock").write_bytes(b"")
    link = chosen / f"{compiler._CACHE_PREFIX}theirs"
    link.symlink_to(tmp_path / "theirs")
    assert _compile().ok
    assert link.is_symlink() and (tmp_path / "theirs" / ".lock").is_file()


@pytest.mark.parametrize("cleaned", ["context.h", "sub/util.h"])
def test_a_header_cleaned_from_the_cache_is_built_again(tmp_path, no_temp_vars, cleaned):
    """macOS deletes files over 3 days old from its temp folder while the app runs: one header gone from an entry failed
    every later compile, as if the C were wrong."""
    _chosen(tmp_path, "ram")
    (tmp_path / "headers" / "sub").mkdir(parents=True)
    (tmp_path / "headers" / "sub" / "util.h").write_text("int util(void);\n")

    def entry():
        return Path(_compile(cmd=INCLUDE, context="int a;\n", include_dirs=[tmp_path / "headers"]).obj.decode())

    (entry() / cleaned).unlink()
    again = entry()
    assert (again / "context.h").is_file() and (again / "sub" / "util.h").is_file()
    assert entry() == again  # whole: reused


def test_the_header_caches_are_removed_with_the_process(tmp_path, no_temp_vars):
    chosen = _chosen(tmp_path, "ram")
    entry = Path(_compile(cmd=INCLUDE, context="int a;\n").obj.decode())
    compiler.remove_header_caches()  # (registered with atexit)
    assert not entry.parent.exists() and list(chosen.iterdir()) == []
    assert (Path(_compile(cmd=INCLUDE, context="int a;\n").obj.decode()) / "context.h").is_file()  # made anew


def test_the_include_link_is_removed_without_touching_the_entry(tmp_path, no_temp_vars):
    """The work folder goes after every compile; its include/ link goes first, so removing the folder can never
    reach into the cache entry that other compiles share."""
    _chosen(tmp_path, "ram")
    linked = [sys.executable, "-c", "import os; open('func.o', 'wb').write(os.path.realpath('include').encode())"]
    entry = Path(_compile(cmd=linked, context="int a;\n").obj.decode())
    assert (entry / "context.h").read_text() == "int a;\n"
    assert Path(_compile(cmd=linked, context="int a;\n").obj.decode()) == entry  # still there, reused


def test_linux_works_in_dev_shm_when_no_folder_is_chosen(tmp_path, monkeypatch, no_temp_vars):
    shm = tmp_path / "shm"
    shm.mkdir()
    monkeypatch.setattr(compiler, "_SHM", str(shm))
    monkeypatch.setattr(compiler.sys, "platform", "linux")
    assert Path(_compile().obj.decode()).parent == shm
    chosen = _chosen(tmp_path, "ram")  # a chosen folder comes first
    assert Path(_compile().obj.decode()).parent == chosen
    compiler.configure_compile_dir("")
    monkeypatch.setattr(compiler.sys, "platform", "darwin")  # macOS and Windows have no RAM disk of their own
    temp = _system_temp(monkeypatch, tmp_path)
    assert Path(_compile().obj.decode()).parent == temp


def test_the_apps_own_folder_is_the_default_and_the_fallback(tmp_path, monkeypatch, caplog, no_temp_vars):
    """Never the system's temp folder, which the system cleans while the app runs."""
    own = tmp_path / ".decomp" / "tmp"
    compiler.use_own_dir(own)
    assert Path(_compile().obj.decode()).parent == own
    chosen = _chosen(tmp_path, "ram")
    real_mkdtemp = tempfile.mkdtemp

    def full(suffix=None, prefix=None, dir=None, *args, **kwargs):
        if str(dir) == str(chosen):
            raise OSError(28, "No space left on device")
        return real_mkdtemp(suffix, prefix, dir, *args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", full)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert Path(_compile().obj.decode()).parent == own  # it failed while the compile set itself up
        with compiler.chosen_dir_or_temp("decompnet-m2c-") as m2c:
            assert Path(m2c).parent == own
        compiler.configure_compile_dir(str(tmp_path / "gone"))
        assert Path(_compile().obj.decode()).parent == own  # it was never there
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("compile folder")]
    assert len(said) == 2 and all(str(own) in line for line in said)


def test_the_apps_own_folder_is_emptied_at_start_but_for_a_running_cache(tmp_path, no_temp_vars):
    own, outside = tmp_path / "tmp", tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.h").write_text("int keep;\n")
    (own / "decompnet-crashed").mkdir(parents=True)
    compiler._link_dir(outside, own / "decompnet-crashed" / "include")  # a crashed compile's link to its headers
    compiler.use_own_dir(own)
    assert list(own.iterdir()) == [] and (outside / "keep.h").is_file()  # the link went, not what it leads to
    entry = Path(_compile(cmd=INCLUDE, context="int a;\n").obj.decode())
    compiler.use_own_dir(own)
    assert (entry / "context.h").is_file()


def test_a_missing_dev_shm_is_passed_over_without_a_word(tmp_path, monkeypatch, caplog, no_temp_vars):
    """Nobody chose /dev/shm: a container without it works in the system's temp folder, and the log stays quiet."""
    temp = _system_temp(monkeypatch, tmp_path)
    monkeypatch.setattr(compiler.sys, "platform", "linux")
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert Path(_compile().obj.decode()).parent == temp
    assert not [r for r in caplog.records if r.getMessage().startswith("compile folder")]


def test_a_cache_an_app_left_behind_is_removed_and_a_running_ones_is_not(tmp_path, no_temp_vars):
    """A crash leaves its cache: the next cache made beside it removes one whose lock nobody holds. A running app's
    lock is held (here by another process), and a cache being made has no lock file yet: both stay."""
    chosen = _chosen(tmp_path, "ram")
    crashed = chosen / f"{compiler._CACHE_PREFIX}crashed"
    (crashed / "tmpentry").mkdir(parents=True)
    (crashed / ".lock").write_bytes(b"")
    starting = chosen / f"{compiler._CACHE_PREFIX}starting"
    starting.mkdir()
    running = chosen / f"{compiler._CACHE_PREFIX}running"
    running.mkdir()
    holder = subprocess.Popen([sys.executable, "-c", "import sys; from pathlib import Path; "
                               "from decompnet import compiler; f = compiler._lock(Path(sys.argv[1]), True); "
                               "print(f is not None, flush=True); sys.stdin.read()", str(running / ".lock")],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert holder.stdout.readline().strip() == "True"
        assert _compile(cmd=INCLUDE, context="int a;\n").ok
        left = {p.name for p in chosen.iterdir()}
        assert crashed.name not in left and starting.name in left and running.name in left
    finally:
        holder.stdin.close()
        holder.wait(timeout=30)


def test_c_that_compiles_only_as_cpp_is_tried_again_in_the_same_work_folder(tmp_path, no_temp_vars):
    """The C++ try runs in the work folder the C try used, its temporary-files folder included."""
    _chosen(tmp_path, "ram")
    cpp_only = [sys.executable, "-c", "import sys; sys.exit(1) if sys.argv[1].endswith('.c') else "
                "open('func.o', 'wb').write(b'cpp')", "{src}"]
    result = _compile(cmd=cpp_only, cplusplus=True)
    assert result.ok and result.obj == b"cpp" and result.language == "c++", result.log


def test_a_compilers_message_names_the_headers_include(tmp_path, no_temp_vars):
    """Agents read the compiler's messages: an error in context.h reads include/context.h, as it did when the
    headers were copied into the work folder (the compiler is given include/, the link)."""
    _chosen(tmp_path, "ram")
    fails = [sys.executable, "-c", "import sys; print(sys.argv[1] + '/context.h:3: error: oops'); sys.exit(1)",
             "{include}"]
    result = _compile(cmd=fails, context="int a;\n")
    assert not result.ok and result.log.strip() == "include/context.h:3: error: oops", result.log


def test_bwrap_mounts_the_cached_headers_over_the_work_folders_include(tmp_path):
    """The cache entry is mounted read-only after the work folder bind (which would otherwise cover it) and
    before the chdir: bwrap mounts in the order it's given them."""
    entry = tmp_path / "decompnet-headers-x" / "abc"
    entry.mkdir(parents=True)
    argv = compiler._wrap(CompilerConfig(cmd=[], sandbox="bwrap"), tmp_path / "work", ["gcc"], entry)
    at = argv.index("/work")
    assert argv[at - 2:at + 1] == ["--bind", str(tmp_path / "work"), "/work"]
    assert argv[at + 1:at + 4] == ["--ro-bind", str(entry), "/work/include"]
    assert argv[at + 4] == "--chdir"
    plain = compiler._wrap(CompilerConfig(cmd=[], sandbox="bwrap"), tmp_path / "work", ["gcc"])  # (run_in: none)
    assert "/work/include" not in plain


def test_a_bwrap_compile_reads_its_headers_from_the_mount_and_gets_no_host_tmp(tmp_path, monkeypatch, no_temp_vars):
    """{include} is /work/include, the empty mount point in the work folder, covered by the cache entry; the
    compiler's temporary files are bwrap's own /tmp tmpfs, not an environment of ours."""
    chosen = _chosen(tmp_path, "ram")
    headers = tmp_path / "include"
    headers.mkdir()
    (headers / "util.h").write_text("int util(void);\n")
    captured = []

    def fake_exec(cfg, work, argv, timeout, cwd=None, bind=None, tmp_env=False, **stage):
        captured.append((work, argv, bind, tmp_env, sorted(p.name for p in (work / "include").iterdir())))
        (work / "func.o").write_bytes(b"ok")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(compiler, "_exec", fake_exec)
    result = _compile(cmd=["{include}"], context="int shared(void);\n", include_dirs=[headers], sandbox="bwrap")
    assert result.ok and result.obj == b"ok"
    work, argv, bind, tmp_env, mount_point = captured[0]
    assert work.parent == chosen and argv == ["/work/include"]
    assert bind is not None and bind.parent.parent == chosen  # the cache entry
    assert tmp_env is False and mount_point == []  # an empty mount point: no headers copied into the work folder


@pytest.mark.skipif(shutil.which("bwrap") is None, reason="bwrap isn't installed")
def test_a_real_bwrap_compile_reads_the_cached_headers(tmp_path, no_temp_vars):
    """The mounted entry as the compiler really sees it: the headers inside the sandbox."""
    _chosen(tmp_path, "ram")
    headers = tmp_path / "include"
    headers.mkdir()
    (headers / "util.h").write_text("int util(void);\n")
    says = ["/bin/sh", "-c", "test -f include/context.h && test -f include/util.h && pwd > func.o"]
    result = _compile(cmd=says, context="int shared(void);\n", include_dirs=[headers], sandbox="bwrap")
    assert result.ok, result.log
    assert result.obj.decode().strip() == "/work"  # (pwd's own newline)


def test_the_compilers_own_temporary_files_go_in_its_work_folder(tmp_path, no_temp_vars):
    """GCC without -pipe writes its assembly to the first of TMPDIR, TMP and TEMP, on Windows too."""
    chosen = _chosen(tmp_path, "ram")
    says = [sys.executable, "-c", "import os; open('func.o', 'w').write('|'.join({os.environ[n] for n in ('TMPDIR', "
            "'TMP', 'TEMP')}))"]
    result = _compile(cmd=says)
    assert result.ok, result.log
    tmp = Path(result.obj.decode())  # (one folder: all three names give it)
    assert tmp.name == ".tmp" and tmp.parent.name.startswith("decompnet-") and tmp.parent.parent == chosen
    assert not tmp.exists()  # gone with the work folder


def test_wsl_and_the_linux_runner_keep_their_copy(tmp_path, monkeypatch, no_temp_vars):
    """The header cache is for compiles that run on the host: WSL and the Linux runner work on a copy in their own
    file system, and keep the per-compile header copy. All of it is in the chosen folder."""
    monkeypatch.setattr(wsl, "sees", lambda folder: True)
    chosen = _chosen(tmp_path, "ram")
    headers = tmp_path / "include"
    headers.mkdir()
    (headers / "util.h").write_text("int util(void);\n")
    captured = []

    def fake_exec(cfg, work, argv, timeout, cwd=None, bind=None, tmp_env=False, **stage):
        captured.append((work, argv, bind, tmp_env, (work / "include" / "context.h").is_file(),
                         (work / "include" / "util.h").is_file()))
        (work / "func.o").write_bytes(b"ok")
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(compiler, "_exec", fake_exec)
    for wsl_mode, vm_mode in ((True, False), (False, True)):
        result = compile_source(CompilerConfig(cmd=["{include}"], wsl=wsl_mode, linux_vm=vm_mode,
                                                include_dirs=(str(headers),)),
                                "int shared(void);\n", "int f(void) { return 1; }")
        assert result.ok and result.obj == b"ok"
    assert len(captured) == 2
    for work, argv, bind, tmp_env, has_context, has_util in captured:
        assert argv[0].endswith("/include") and bind is None and tmp_env is False
        assert has_context and has_util  # the headers were copied into the work folder, as before
    assert [work.parent for work, *_ in captured] == [chosen, chosen]
    assert list(chosen.iterdir()) == []  # no cache built on the host for them
    assert wsl.stage_dir().startswith("/tmp/decompnet-")  # (what argv[0] was built from)


def test_m2c_works_in_the_chosen_folder_and_falls_back_when_it_cannot(tmp_path, monkeypatch, caplog, no_temp_vars):
    temp = _system_temp(monkeypatch, tmp_path)
    chosen = _chosen(tmp_path, "ram")
    monkeypatch.setattr(seeds, "available", lambda: True)
    monkeypatch.setattr(seeds.toolchains, "venv_bin", lambda venv, name: tmp_path / "m2c")
    runs = []

    def fake_run(argv, *args, **kwargs):
        runs.append(argv)
        return subprocess.CompletedProcess(argv, 0, "int draft(void) {}", "")

    monkeypatch.setattr(seeds.subprocess, "run", fake_run)
    assert seeds.run_m2c("glabel f\njr ra\n", "f", "mipsel-gcc-o2,pollution", context_header="int x;\n") \
        == "int draft(void) {}"
    asm = Path(runs[-1][-1])
    assert asm.parent.name.startswith("decompnet-m2c-") and asm.parent.parent == chosen
    assert not list(chosen.iterdir())  # removed after the draft

    real_mkdtemp = tempfile.mkdtemp

    def refuses(suffix=None, prefix=None, dir=None, *args, **kwargs):
        if dir is not None and str(dir) == str(chosen):
            raise OSError(28, "No space left on device")
        return real_mkdtemp(suffix, prefix, dir, *args, **kwargs)

    monkeypatch.setattr(tempfile, "mkdtemp", refuses)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert seeds.run_m2c("glabel f\njr ra\n", "f", "mipsel-gcc-o2,pollution") == "int draft(void) {}"
    asm = Path(runs[-1][-1])
    assert asm.parent.name.startswith("decompnet-m2c-") and asm.parent.parent == temp
    said = [r.getMessage() for r in caplog.records if r.getMessage().startswith("compile folder")]
    assert len(said) == 1 and "No space left" in said[0]
    assert not list(chosen.iterdir())


# A compile folder that fills or goes away while compiles are in it (compiler._FolderFailed)

FAILS_IN_RAM = ("import os, shutil, sys\n"
                "d = os.getcwd()\n"
                "if 'ram' in d.split(os.sep)[-2]:\n"
                "    {then}\n"
                "    sys.exit('cc1: error: func.c: No such file or directory')\n"
                "open('func.o', 'wb').write(d.encode())\n")


def _said(caplog):
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith("compile folder")]


def test_a_nearly_full_folder_is_passed_over_and_said_again_when_it_fills_again(tmp_path, monkeypatch, caplog,
                                                                              no_temp_vars):
    ram, temp = _chosen(tmp_path, "ram"), _system_temp(monkeypatch, tmp_path)
    full = [True]
    monkeypatch.setattr(compiler, "_full", lambda folder: full[0] and folder == str(ram))
    with caplog.at_level("WARNING", logger="decompdecomp"):
        for full[0], where in ((True, temp), (True, temp), (False, ram), (True, temp)):
            assert Path(_compile().obj.decode()).parent == where
    assert len(_said(caplog)) == 2 and all("is full (compiles need 256 MB free)" in line for line in _said(caplog))


def test_a_nearly_full_dev_shm_is_passed_over_without_a_word(tmp_path, monkeypatch, caplog, no_temp_vars):
    shm, temp = tmp_path / "shm", _system_temp(monkeypatch, tmp_path)
    shm.mkdir()
    monkeypatch.setattr(compiler, "_SHM", str(shm))
    monkeypatch.setattr(compiler.sys, "platform", "linux")
    monkeypatch.setattr(compiler, "_full", lambda folder: True)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert Path(_compile().obj.decode()).parent == temp
    assert not _said(caplog)


def test_a_compiler_that_failed_for_want_of_room_is_asked_before_its_files_go(tmp_path, monkeypatch, caplog,
                                                                             no_temp_vars):
    """The compiler's own "No space left" is only in its log, and removing the work folder gives the room back. A
    compile that works asks once, when the folder is chosen."""
    ram, temp = _chosen(tmp_path, "ram"), _system_temp(monkeypatch, tmp_path)
    asked = []

    def full(folder):
        left = [p for p in Path(folder).iterdir() if not p.name.startswith(compiler._CACHE_PREFIX)]
        asked.append(len(left))
        return bool(left)
    monkeypatch.setattr(compiler, "_full", full)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        result = _compile(cmd=[sys.executable, "-c", FAILS_IN_RAM.format(then="pass")])
    assert result.ok and Path(result.obj.decode()).parent == temp
    assert asked[:2] == [0, 1] and len(_said(caplog)) == 1 and "make it bigger" in _said(caplog)[0]
    asked.clear()
    assert Path(_compile().obj.decode()).parent == ram and asked == [0]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows can't move a folder a running program works in")
def test_a_folder_that_goes_away_under_a_failing_compiler_isnt_a_c_failure(tmp_path, monkeypatch, caplog,
                                                                          no_temp_vars):
    ram, temp = _chosen(tmp_path, "ram"), _system_temp(monkeypatch, tmp_path)
    gone = f"os.rename({str(ram)!r}, {str(tmp_path / 'ejected')!r})"
    with caplog.at_level("WARNING", logger="decompdecomp"):
        result = _compile(cmd=[sys.executable, "-c", FAILS_IN_RAM.format(then=gone)])
    assert result.ok and Path(result.obj.decode()).parent == temp
    assert len(_said(caplog)) == 1 and "isn't there" in _said(caplog)[0]


def test_a_compiler_that_isnt_installed_isnt_blamed_on_the_folder(tmp_path, monkeypatch, no_temp_vars):
    _chosen(tmp_path, "ram")
    monkeypatch.setattr(compiler, "_wrap", lambda cfg, work, argv, bind=None: argv)  # (Linux: prlimit starts it)
    with pytest.raises(FileNotFoundError):
        _compile(cmd=[str(tmp_path / "no-such-cc")])


def test_a_folder_filling_again_and_again_is_said_now_and_then(caplog, no_temp_vars):
    with caplog.at_level("WARNING", logger="decompdecomp"):
        for _ in range(120):
            compiler._failed_in("/Volumes/DecompRAM", "No space left on device", True, None)
    said = _said(caplog)
    assert len(said) == 3 and "a compile," in said[0] and "10 compiles" in said[1] and "100 compiles" in said[2]


def test_a_ram_disks_folder_left_on_the_disk_isnt_used(tmp_path, monkeypatch, caplog, no_temp_vars):
    """Linux keeps the folder a tmpfs was mounted on after a restart: empty, on the disk, writable, with room."""
    ram, temp = _chosen(tmp_path, "ram"), _system_temp(monkeypatch, tmp_path)
    compiler.configure_compile_dir(str(ram), mounted=True)  # (was one when saved)
    with caplog.at_level("WARNING", logger="decompdecomp"):
        assert Path(_compile().obj.decode()).parent == temp
    assert len(_said(caplog)) == 1 and "isn't mounted" in _said(caplog)[0]
    compiler.configure_compile_dir(str(ram))  # saved again as it is
    assert Path(_compile().obj.decode()).parent == ram


def test_a_folder_seen_as_a_mount_point_must_stay_one(tmp_path, monkeypatch, no_temp_vars):
    ram = tmp_path / "ram"
    ram.mkdir()
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(ram))
    mounted = [True]
    monkeypatch.setattr(compiler, "is_mount_point", lambda folder: mounted[0] and folder == str(ram))
    for mounted[0] in (True, False, True):
        assert (compiler.chosen_compile_dir() == str(ram)) is mounted[0]


def test_settings_know_a_mount_point():
    assert compiler.is_mount_point(os.path.abspath(os.sep))
    assert not compiler.is_mount_point("") and not compiler.is_mount_point("/no/such/folder")


def test_the_status_says_where_compiles_work_and_whats_wrong(tmp_path, monkeypatch, caplog, no_temp_vars):
    ram, temp = _chosen(tmp_path, "ram"), _system_temp(monkeypatch, tmp_path)
    with caplog.at_level("INFO", logger="decompdecomp"):
        compiler.log_compile_dir()
    assert f"compiles work in {ram} (settings)" in caplog.text
    compiler._failed_in(str(ram), "No space left on device", True, None)  # (the room is back since)
    assert "filled during a compile" in compiler.compile_dir_status()["problem"]
    compiler.configure_compile_dir(str(tmp_path / "gone"))
    status = compiler.compile_dir_status()
    assert status["folder"] == str(temp) and status["source"] == "system" and "isn't there" in status["problem"]
    compiler.configure_compile_dir("")
    assert compiler.compile_dir_status()["problem"] is None
