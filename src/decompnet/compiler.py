"""Sandboxed compilation of untrusted agent-submitted C.

Agents never get to run their own compiler for anything that counts: every score and
every match is produced here, on the coordinator, with the project's pinned toolchain.
"""

from __future__ import annotations

import contextvars
import errno
import logging
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from decompnet import hostenv
from decompnet.hostenv import NO_WINDOW

from . import limits, linuxvm, wsl

MAX_SOURCE_BYTES = 64 * 1024
# Per-compile resource caps (address space, CPU seconds, output file size) and a global
# concurrency cap, so a hostile submission can't take the host down with it.
LIMITS = ["--as=2147483648", "--cpu=30", "--fsize=67108864"]
_SLOTS = threading.BoundedSemaphore(max(2, (os.cpu_count() or 4) - 1))
_CANCEL_CHECK = contextvars.ContextVar("compiler_cancel_check", default=None)
# Linux's shared memory folder: a file system in memory, so a compile's files never reach the disk. Taken only with
# this much room left, so a compile never fills it.
SHM = Path("/dev/shm")
# The room a compile folder must have left. A compile copies the project's headers and its context.h (a few MB for a
# big game) and writes its source and object; up to one compile per core runs at once (_SLOTS): 15 of 5 MB each is
# 75 MB. Below this the folder counts as full (work_parent, compile_source).
ROOM_NEEDED = 256 * 1024 * 1024
# The compile folder chosen in Settings (app/routes/setup.py), and whether compiles must use it: then a compile
# refuses to run elsewhere rather than writing to the system's temp folder (configure_work_dir). One tuple, replaced
# whole under _WORK_LOCK, so a compile on another thread never reads a folder with the other setting's requirement.
_WORK_LOCK = threading.Lock()
_CHOSEN: tuple[str, bool] = ("", False)
# (folder, kind) already in the log: a full RAM disk is said once, not for every compile or every MB it loses. A
# folder's entries go when it works again, so a second failure later is said again.
_WARNED: set[tuple[str, str]] = set()
# How many compiles a folder filled during, since the app started or the setting changed (compile_source): the room
# is back once such a compile's files are gone, so _usable can't see it; Settings and the home page show the count.
_FILLS: dict[str, int] = {}
# Folders known to be mount points: the one saved in Settings when it was one then (compile_dir_mount), and any
# chosen folder seen as one since the app started. Such a folder that isn't one any more is a RAM disk that's gone,
# leaving the empty folder it was mounted on, on the disk: Linux keeps that folder after a restart (_usable).
_MOUNTS: set[str] = set()
# The folder the compile running on this thread chose (None: the system's temp folder), for the files a compile
# writes outside its work folder: WSL's script, the Linux runner's transfer file (active_work_parent)
_UNSET = object()
_ACTIVE_WORK_DIR: contextvars.ContextVar[object] = contextvars.ContextVar("compiler_work_dir", default=_UNSET)
log = logging.getLogger("decompdecomp")


@contextmanager
def use_work_dir(parent: str | None):
    """Inside this block, the files a compile writes outside its work folder go in `parent` (None: the system's temp
    folder): the compile's own choice, so a retry in the system's temp folder takes them along. Preparing a tool
    (prepare_tools in wsl.py and linuxvm.py) uses None: its archive is tens of MB, too big for a small RAM disk."""
    token = _ACTIVE_WORK_DIR.set(parent)
    try:
        yield
    finally:
        _ACTIVE_WORK_DIR.reset(token)


@contextmanager
def cancellable(check):
    """Make compiler subprocesses stop promptly when their owning background job is cancelled."""
    token = _CANCEL_CHECK.set(check)
    try:
        yield
    finally:
        _CANCEL_CHECK.reset(token)

_COMMENTS_AND_STRINGS = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', re.S)
_FORBIDDEN = [
    (re.compile(r"\b(__)?asm(__)?\b"), "inline assembly is not allowed: matches must come from C"),
    (re.compile(r"\b(GLOBAL_ASM|INCLUDE_ASM|INCLUDE_RODATA|NON_MATCHING)\b"), "asm-include macros are not allowed"),
    (re.compile(r"\.incbin\b"), ".incbin is not allowed"),
    (re.compile(r"__attribute__\s*\(\(\s*(section|naked)\b"), "section/naked attributes are not allowed"),
    (re.compile(r"(#\s*pragma|\b_Pragma)\b"), "pragmas are not allowed (ask the project admin to whitelist one)"),
    (re.compile(r"#\s*include\s*<"), "system includes are not allowed; everything you need is in context.h"),
]
_INCLUDE = re.compile(r'#\s*include\s*"([^"]+)"')


class SourceRejected(ValueError):
    pass


def check_source(source: str) -> None:
    """Refuse C that could match without being C (inline asm, asm-include macros, pragmas) or reach outside the
    sandbox (absolute or `..` includes): what the judge accepts must come from a compiler."""
    if len(source.encode()) > MAX_SOURCE_BYTES:
        raise SourceRejected(f"source too large (max {MAX_SOURCE_BYTES} bytes)")
    for inc in _INCLUDE.findall(source):
        if inc.startswith("/") or ".." in inc.split("/"):
            raise SourceRejected(f"include path not allowed: {inc}")
    code = _COMMENTS_AND_STRINGS.sub(" ", source)
    for pattern, why in _FORBIDDEN:
        if pattern.search(code):
            raise SourceRejected(why)


@dataclass
class CompilerConfig:
    cmd: list[str]
    timeout: float = 15.0
    sandbox: str = "auto"  # auto | bwrap | none
    ro_paths: tuple[str, ...] = ()
    include_dirs: tuple[str, ...] = ()  # absolute paths of extra (static) header dirs
    runtime32: str | None = None  # 32-bit x86 C runtime for old i386 compiler binaries (see toolchains)
    wsl: bool = False  # a Linux toolchain on Windows: runs inside WSL 2, `cmd` holds WSL paths (see wsl.py)
    prelude: str = ""  # the toolchain's prelude (Toolchain.prelude)
    cplusplus: bool = False  # it compiles C++ too: what doesn't compile as C is tried as C++ (Toolchain.cplusplus)
    linux_vm: bool = False  # isolated local macOS Linux compiler jobs


@dataclass
class CompileResult:
    ok: bool
    obj: bytes | None
    log: str
    language: str = "c"  # "c++" when it compiled only as C++ (see compile_source)


def _sandbox_mode(cfg: CompilerConfig) -> str:
    if cfg.linux_vm:
        return "linux-vm"
    if cfg.wsl:
        return "wsl"
    if cfg.sandbox != "auto":
        return cfg.sandbox
    return "bwrap" if shutil.which("bwrap") else "none"


def _root(cfg: CompilerConfig, work: Path) -> str:
    """How the compiler sees the work folder (in WSL it works on a copy, see wsl.run)."""
    mode = _sandbox_mode(cfg)
    return "/work" if mode in ("bwrap", "linux-vm") else wsl.stage_dir() if mode == "wsl" else str(work)


def _wrap(cfg: CompilerConfig, work: Path, argv: list[str]) -> list[str]:
    mode = _sandbox_mode(cfg)
    if mode in ("none", "bwrap") and shutil.which("prlimit"):
        argv = ["prlimit", *LIMITS, "--", *argv]
    if mode == "none":
        return argv

    if mode == "bwrap":
        # /tmp first, so read-only mounts of paths that live under /tmp are not hidden by it.
        cmd = ["bwrap", "--tmpfs", "/tmp", "--ro-bind", "/usr", "/usr", "--symlink", "usr/lib64", "/lib64",
               "--symlink", "usr/bin", "/bin", "--proc", "/proc", "--dev", "/dev"]
        if cfg.runtime32:
            # i386 binaries hardcode /lib/ld-linux.so.2; give them a private /lib with the pinned loader,
            # and point the loader at the pinned 32-bit libraries. 64-bit tools ignore those libraries.
            cmd += ["--dir", "/lib", "--ro-bind", f"{cfg.runtime32}/ld-linux.so.2", "/lib/ld-linux.so.2",
                    "--ro-bind", cfg.runtime32, "/opt/rt32", "--setenv", "LD_LIBRARY_PATH", "/opt/rt32"]
        else:
            cmd += ["--symlink", "usr/lib", "/lib"]
        for p in cfg.ro_paths:
            cmd += ["--ro-bind", p, p]
        cmd += ["--bind", str(work), "/work", "--chdir", "/work", "--unshare-all", "--die-with-parent", "--new-session"]
        return [*cmd, "--", *argv]
    raise RuntimeError(f"unknown sandbox mode {mode!r}")


def _compiler_env(cfg: CompilerConfig, work: Path) -> dict[str, str] | None:
    """A compile's own temporary files in its work folder: GCC without -pipe writes its assembly to TMPDIR (TEMP and
    TMP on Windows), which is the app's, on the disk. Only in a compile (compile_source's work folder, in the compile
    folder) and only without a sandbox: bwrap gives the compiler a /tmp in memory of its own. None: the app's own."""
    if _ACTIVE_WORK_DIR.get() is _UNSET or _sandbox_mode(cfg) != "none":
        return None
    tmp = work / ".tmp"
    tmp.mkdir(exist_ok=True)
    names = ("TEMP", "TMP") if os.name == "nt" else ("TMPDIR",)
    return {**os.environ, **{name: str(tmp) for name in names}}


def _exec(cfg: CompilerConfig, work: Path, argv: list[str], timeout: float, cwd: Path | None = None, **stage):
    """`stage`: in WSL, run on a copy in WSL's own file system (wsl.run's outputs, inputs and stage)."""
    if _sandbox_mode(cfg) == "linux-vm":
        check = _CANCEL_CHECK.get()
        try:
            return linuxvm.run(argv, cwd or work, timeout, **stage, **({'check_cancel': check} if check else {}))
        except linuxvm.VMError as error:
            return subprocess.CompletedProcess(argv, 1, '', str(error))
    if _sandbox_mode(cfg) == "wsl":
        check = _CANCEL_CHECK.get()
        return wsl.run(argv, cwd or work, timeout, **stage, **({"check_cancel": check} if check else {}))
    # in the work folder, never in the app's own: KMC GCC's assembler (binutils 2.6) can't read its input when the
    # current directory is / ("Bad file descriptor"), as it can be for a program its launcher starts
    check = _CANCEL_CHECK.get()
    timeout = min(timeout, limits.compiler_time_limit())
    proc = subprocess.Popen(_wrap(cfg, work, argv), cwd=cwd or work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
                            start_new_session=os.name != "nt", env=_compiler_env(cfg, work))
    limits.attach_job(proc)  # (Windows: so what the compiler starts is stopped with it)
    started = time.monotonic()
    try:
        with limits.CompilerMemoryWatchdog(proc) as watchdog:
            while True:
                if check:
                    check()
                try:
                    stdout, stderr = proc.communicate(timeout=0.1)
                except subprocess.TimeoutExpired:
                    if time.monotonic() - started >= timeout:
                        raise subprocess.TimeoutExpired(proc.args, timeout) from None
                    continue
                if watchdog.exceeded:
                    return subprocess.CompletedProcess(proc.args, 1, stdout, stderr + "\n" + watchdog.message())
                return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
    except BaseException:
        limits.stop_group(proc)
        _drain(proc)
        raise
    finally:
        limits.release_job(proc)


DRAIN_SECONDS = 2  # after a compiler is stopped, how long what's left of its output may take


def _drain(proc: subprocess.Popen) -> None:
    """Read what's left of a stopped compiler's output, for a while. Not to the end: a process that left the
    compiler's session (setsid) isn't stopped with it, and one that kept its output open made communicate() wait for
    as long as it ran, holding a compiler slot (a 0.5-second limit took 4 seconds, or for ever)."""
    try:
        proc.communicate(timeout=DRAIN_SECONDS)
    except subprocess.TimeoutExpired:
        for pipe in (proc.stdout, proc.stderr):
            try:
                pipe.close()
            except OSError:
                pass
        try:
            proc.wait(timeout=DRAIN_SECONDS)
        except subprocess.TimeoutExpired:
            pass


def run_in(cfg: CompilerConfig, work: Path, argv: list[str], timeout: float = 300, *,
           inputs: list[str] | None = None, outputs: list[str] | None = None) -> subprocess.CompletedProcess:
    """Run a toolchain command inside `work` (the sandbox's /work), e.g. to build a whole exported project.
    Paths in `argv` must be relative to `work`. In WSL, naming the files it reads (`inputs`) and writes (`outputs`)
    lets old 32-bit compilers work on a copy in WSL's own file system, which they need (see wsl.run)."""
    return _exec(cfg, Path(work), argv, timeout, cwd=Path(work),
                 **({} if outputs is None else {"inputs": inputs, "outputs": outputs}))


class WorkDirProblem(RuntimeError):
    """The compile folder the user requires is missing, can't be written or is full (configure_work_dir). Raised, not
    returned as a failed compile: it's no fault of the C, so no agent is told to fix it, no attempt is recorded and
    the permuters don't count it as a variant that didn't compile. Network._compile stops the project's helpers."""


def normalize_work_dir(text: str | None) -> str:
    """A compile folder as the user typed it (spaces, quotes, ~, C:\\ in WSL) as a path, or "" for none. Quotes go
    before the emptiness check: hostenv.local_path('""') is "." (the app's own folder)."""
    cleaned = str(text or "").strip().strip('"').strip("'").strip()
    return str(hostenv.local_path(cleaned)) if cleaned else ""


def configure_work_dir(folder: str = "", required: bool = False, mounted: bool = False) -> None:
    """The compile folder from Settings, and whether compiles must use it. DECOMP_COMPILE_DIR, when it's set, takes the
    folder's place (a launch's own choice), but not the requirement. `mounted`: the folder was a mount point when it
    was saved (is_mount_point), so it must be one to be used."""
    global _CHOSEN
    with _WORK_LOCK:
        _CHOSEN = (normalize_work_dir(folder), bool(required))
        _WARNED.clear()
        _FILLS.clear()
        _MOUNTS.clear()
        if mounted and _CHOSEN[0]:
            _MOUNTS.add(_CHOSEN[0])


def is_mount_point(folder: str) -> bool:
    """Whether `folder` is a mount point now (a RAM disk's own folder), for Settings to keep with it."""
    try:
        return bool(folder) and os.path.isabs(folder) and os.path.ismount(folder)
    except OSError:
        return False


def _room(folder: str | Path) -> int | None:
    """Bytes free in `folder`, or None where that can't be read."""
    try:
        return shutil.disk_usage(folder).free
    except OSError:
        return None


def _usable(folder: str) -> tuple[str, str] | None:
    """(kind, why) when `folder` can't take a compile's files, or None when it can. `kind` ("missing", "unwritable",
    "full") keys the log line, `why` says it."""
    if not os.path.isabs(folder):  # (it would be found from whatever folder the app was started in)
        return "relative", f"{folder} isn't a full path (like /Volumes/DecompRAM or R:\\)"
    if not os.path.isdir(folder):
        return "missing", f"{folder} isn't there (a RAM disk is gone after a restart: make it again)"
    with _WORK_LOCK:
        known = folder in _MOUNTS
    if known and not is_mount_point(folder):
        return "unmounted", (f"{folder} isn't mounted: it's the empty folder a RAM disk was on, on the disk (mount the "
                             "RAM disk again, or save the folder again in Settings to use it as it is)")
    if not os.access(folder, os.W_OK | os.X_OK):
        return "unwritable", f"{folder} can't be written"
    free = _room(folder)
    if free is not None and free < ROOM_NEEDED:
        return "full", f"{folder} is full ({free // (1024 * 1024)} MB free, compiles need {ROOM_NEEDED // (1024 * 1024)} MB)"
    return None


def _shm() -> str | None:
    try:
        if SHM.is_dir() and _usable(str(SHM)) is None:
            return str(SHM)
    except OSError:
        pass
    return None


def _warn_once(folder: str, kind: str, message: str) -> None:
    with _WORK_LOCK:
        if (folder, kind) in _WARNED:
            return
        _WARNED.add((folder, kind))
    log.warning("compile folder: %s", message)


def _works_again(folder: str, kinds: tuple[str, ...] | None = None) -> None:
    """`folder` can take compiles again: what was wrong with it is said again if it comes back. Not "wsl" unless
    named (`kinds`): _usable can't see what WSL can, so only a yes from wsl.sees clears it."""
    with _WORK_LOCK:
        _WARNED.difference_update({key for key in _WARNED if key[0] == folder and
                                   (key[1] in kinds if kinds is not None else key[1] != "wsl")})


def _filled(folder: str) -> int:
    """One more compile that `folder` filled during. Said in the log at the 1st, 10th, 100th...: often enough to see
    a RAM disk that's too small, not once per compile."""
    with _WORK_LOCK:
        count = _FILLS[folder] = _FILLS.get(folder, 0) + 1
    if count == 1 or (count >= 10 and str(count).strip("0") == "1"):
        log.warning("compile folder: %s filled during %s; make it bigger (Settings, Compile folder)", folder,
                    "a compile" if count == 1 else f"{count} compiles")
    return count


def _resolve() -> tuple[str | None, str, tuple[str, str, str] | None, bool]:
    """(folder or None for the system's temp folder, where it comes from, (folder, kind, why) of the chosen folder
    that isn't used, whether compiles stop for it). See work_parent."""
    with _WORK_LOCK:
        saved, required = _CHOSEN
    env = normalize_work_dir(os.environ.get("DECOMP_COMPILE_DIR"))
    chosen = env or saved
    problem = None
    if chosen:
        bad = _usable(chosen)
        if bad is None:
            if chosen not in _MOUNTS and is_mount_point(chosen):  # (DECOMP_COMPILE_DIR, or mounted since it was saved)
                with _WORK_LOCK:
                    _MOUNTS.add(chosen)
            _works_again(chosen)
            return chosen, "DECOMP_COMPILE_DIR" if env else "settings", None, False
        problem = (chosen, *bad)
        if required:
            return None, "", problem, True
    elif required:
        if (shm := _shm()) is not None:
            _works_again(str(SHM))
            return shm, "shared memory", None, False
        bad = _usable(str(SHM)) if SHM.is_dir() else None
        return None, "", (str(SHM), *bad) if bad else ("", "unchosen", "no compile folder is chosen "
                                                                       "(Settings, Compile folder)"), True
    named = next((name for name in ("TMPDIR", "TEMP", "TMP") if os.environ.get(name)), None)
    if named:
        return None, named, problem, False
    shm = _shm()
    return shm, "shared memory" if shm else "system", problem, False


def _instead(folder: str | None, source: str) -> str:
    """What compiles use while the chosen folder can't be: the next folder down, named."""
    if source in ("TMPDIR", "TEMP", "TMP", "shared memory"):
        return f"compiles use {folder or tempfile.gettempdir()} ({source}) meanwhile"
    return f"compiles use the system's temp folder ({tempfile.gettempdir()}) meanwhile"


def work_dir_status() -> dict:
    """Where compiles work now and why, for Settings and the home page. `source`: "DECOMP_COMPILE_DIR", "settings",
    "TMPDIR" (or TEMP, TMP), "shared memory" or "system". `problem`: why the chosen folder isn't used; with `stopped`,
    compiles refuse to run until it's fixed."""
    with _WORK_LOCK:
        saved, required = _CHOSEN
    folder, source, problem, stopped = _resolve()
    shown = folder or (None if stopped else tempfile.gettempdir())
    try:
        usage = shutil.disk_usage(shown) if shown else None
    except OSError:
        usage = None
    chosen = normalize_work_dir(os.environ.get("DECOMP_COMPILE_DIR")) or saved
    with _WORK_LOCK:
        fills = _FILLS.get(chosen, 0) if chosen else 0
    why = problem[2] if problem else None
    if why is None and fills:
        why = (f"{chosen} filled during {'a compile' if fills == 1 else f'{fills} compiles'} since the app started: "
               "make it bigger")
    if why is None and chosen and folder == chosen and wsl.seen(chosen) is False:
        why = f"WSL can't see {chosen}, so WSL compiles don't use it: mount its drive in WSL (ls {wsl.path(chosen)})"
    return {"folder": shown, "source": source, "free": usage.free if usage else None,
            "total": usage.total if usage else None, "chosen": saved,
            "env": normalize_work_dir(os.environ.get("DECOMP_COMPILE_DIR")), "required": required,
            "problem": why, "stopped": stopped, "fills": fills}


def log_work_dir(logger: logging.Logger | None = None) -> dict:
    """Where compiles work now, in the log (at start and when Settings changes it: the TUI's log pane shows it)."""
    where = work_dir_status()
    if where["problem"]:
        (logger or log).warning("compile folder: %s: %s", where["problem"],
                                "compiles stop until it's fixed (Settings, Compile folder)" if where["stopped"]
                                else _instead(where["folder"], where["source"]))
    else:
        (logger or log).info("compiles work in %s (%s)", where["folder"], where["source"])
    return where


def work_parent() -> str | None:
    """Where a compile's work folder goes (None: the system's temp folder). A deep permuter search compiles every
    variant it tries, and each compile writes the function's source, a copy of the project's headers and an object:
    on an SSD that's millions of small writes that wear the drive (one user's Mac wrote 36.9 TB in a week).

    The folder chosen in Settings comes first, or DECOMP_COMPILE_DIR in its place: a RAM disk the user made for
    compiles alone (docs/GUIDE.md), which an import's big temporary files (a disc's, Ghidra's) never fill. Then the
    user's TMPDIR (or TEMP or TMP, as tempfile reads them). Without either, Linux uses /dev/shm, which is memory.
    macOS and Windows set TMPDIR or TEMP themselves, to a folder on the disk, and have no such folder.

    A chosen folder that's missing, can't be written or is full is said in the log once and passed over, unless
    compiles must use it (configure_work_dir): then this raises WorkDirProblem (and says it in the log once)."""
    folder, source, problem, stopped = _resolve()
    if stopped:
        _warn_once(problem[0], problem[1], problem[2] + ": compiles stop until it's fixed (Settings, Compile folder)")
        raise WorkDirProblem(problem[2])
    if problem:
        _warn_once(problem[0], problem[1], f"{problem[2]}: {_instead(folder, source)}")
    return folder


def after_failed_build(folder: str | None) -> bool:
    """A project build that failed with its objects in `folder` (a compile folder in memory, forks/memory.py): whether
    the folder is why. Full or gone now (the build's own "No space left" is only in its log): with Require it, this
    raises WorkDirProblem; without it, it says so once and returns True, and the caller builds again, on the disk
    (memory_parent no longer gives the folder). False: the folder is fine, and the failure is the code's."""
    if folder is None or (bad := _usable(folder)) is None:
        return False
    kind, why = bad
    if kind == "full":
        _filled(folder)
    with _WORK_LOCK:
        required = _CHOSEN[1]
    if required:
        _warn_once(folder, kind, why + ": compiles stop until it's fixed (Settings, Compile folder)")
        raise WorkDirProblem(why)
    _warn_once(folder, kind, f"{why}: project builds use the disk meanwhile")
    return True


def memory_parent() -> str | None:
    """The compile folder when it's memory (a folder chosen in Settings or DECOMP_COMPILE_DIR, or Linux's /dev/shm),
    for what a project's own build writes (forks/memory.py); None when compiles work in TMPDIR or the system's temp
    folder, which keeping a project's objects in would gain nothing. Raises WorkDirProblem as work_parent does when the
    folder the user requires can't be used."""
    folder = work_parent()
    with _WORK_LOCK:
        saved = _CHOSEN[0]
    chosen = normalize_work_dir(os.environ.get("DECOMP_COMPILE_DIR")) or saved
    return folder if folder is not None and (folder == chosen or folder == str(SHM)) else None


def active_work_parent() -> str | None:
    """Where a file a compile writes outside its work folder goes (WSL's script, the Linux runner's transfer file):
    in a compile, the folder that compile chose (None after a retry in the system's temp folder); outside one,
    work_parent(), or None when compiles are stopped (whoever compiles has already raised it)."""
    active = _ACTIVE_WORK_DIR.get()
    if active is not _UNSET:
        return active  # type: ignore[return-value]
    try:
        return work_parent()
    except WorkDirProblem:
        return None


# What our own writes in a compile folder raise when it fills, turns read-only or goes away while a compile runs
_FULL = {errno.ENOSPC, getattr(errno, "EDQUOT", errno.ENOSPC)}
_GONE = {errno.ENOENT, errno.EACCES, errno.EPERM, getattr(errno, "EROFS", errno.EACCES)}


def compile_source(cfg: CompilerConfig, context_header: str, source: str, trusted: bool = False) -> CompileResult:
    """Compile one function's C with the project's compiler in the sandbox, with the shared header as context.h.
    Agents' C (not `trusted`) is checked first. C++ is tried for what doesn't compile as C when the toolchain builds
    both.

    WorkDirProblem goes to the caller (see the class): the compile folder the user requires can't be used, or it
    filled or went away while this compile ran. Without the requirement, such a compile is done again once in the
    system's temp folder, and the log says why once."""
    if not trusted:
        try:
            check_source(source)
        except SourceRejected as e:
            return CompileResult(False, None, f"rejected: {e}")

    parent = work_parent()
    with _WORK_LOCK:
        required = _CHOSEN[1]
    if parent is not None and _sandbox_mode(cfg) == "wsl" and wsl.sees(parent):
        _works_again(parent, ("wsl",))
    elif parent is not None and _sandbox_mode(cfg) == "wsl":
        # a RAM disk WSL hasn't mounted: its compiles would fail as C that doesn't compile
        why = f"WSL can't see {parent} (mount its drive in WSL: ls {wsl.path(parent)})"
        if required:
            _warn_once(parent, "wsl", why + ": WSL compiles stop until it's fixed (Settings, Compile folder)")
            raise WorkDirProblem(why)
        _warn_once(parent, "wsl", why + ": WSL compiles use WSL's /dev/shm or the system's temp folder meanwhile")
        parent = None
    if parent is None and _sandbox_mode(cfg) == "wsl" and (shm := wsl.windows_shm()) is not None:
        # No compile folder of the user's (or one WSL can't see): WSL's own memory, which Windows reaches too, rather
        # than Windows' TEMP on the SSD. WSL then copies the work folder from memory to memory.
        parent = shm
    for again in (False, True):
        try:
            return _compile_in(cfg, context_header, source, parent)
        except OSError as e:
            if parent is None:
                raise
            if e.errno in _FULL:
                kind, problem = "filled", f"{parent} is full"
            elif e.errno in _GONE and (bad := _usable(parent)) is not None:  # (not a compiler that's missing)
                kind, problem = bad
            else:
                raise
        if kind == "filled":
            fills = _filled(parent)
            if required and not again:
                # Other compiles' files filled it, and they're gone now (or soon): once more in the same folder,
                # which work_parent checks again. A second fill in a row is the folder being too small: that stops
                # compiles as a full folder does.
                parent = work_parent()
                continue
            problem = f"{parent} filled during {fills} compiles: make it bigger"
        if required:
            _warn_once(parent, kind, problem + ": compiles stop until it's fixed (Settings, Compile folder)")
            raise WorkDirProblem(problem)
        if kind != "filled":  # (_filled has said it)
            _warn_once(parent, kind, f"{problem}: {_instead(None, 'system')}")
        return _compile_in(cfg, context_header, source, None)
    raise AssertionError("unreachable")


def _compile_in(cfg: CompilerConfig, context_header: str, source: str, parent: str | None) -> CompileResult:
    with use_work_dir(parent), tempfile.TemporaryDirectory(prefix="decompnet-", dir=parent) as tmp:
        work = Path(tmp)
        inc = work / "include"
        inc.mkdir()
        for d in cfg.include_dirs:
            shutil.copytree(d, inc, dirs_exist_ok=True)
        for header in inc.rglob("*"):
            if header.is_file() and header.suffix.lower() in (".h", ".hpp", ".hxx", ".inc", ".inl"):
                data = header.read_bytes()
                if b"\r\n" in data:  # old GCCs don't continue a macro before CRLF, even in copied headers
                    header.write_bytes(data.replace(b"\r\n", b"\n"))
        # LF on every platform: to the old GCCs a backslash before CRLF doesn't continue a line ("stray '\' in program")
        (inc / "context.h").write_text(context_header, encoding="utf-8", newline="\n")
        root = _root(cfg, work)
        result = _compile_as(cfg, work, root, source, "c")
        # C++ for what doesn't compile as C (a class's method, new, templates): C stays C, so what matched as C
        # still compiles exactly as it did (GTA San Andreas is C++; 1,222 of its functions matched as C)
        if not result.ok and cfg.cplusplus and not result.log.startswith("compiler timed out"):
            cpp = _compile_as(cfg, work, root, source, "cpp")
            if cpp.ok or _CPP.search(source):
                result = cpp
        # A failed compile in a folder that's now nearly full, or gone (an ejected RAM disk): the compiler may have
        # failed for that (its own "No space left" or "No such file" is only in its log). Asked here, before the
        # folder is removed, which gives the room back; and only for a failure, so a compile that worked asks nothing.
        if not result.ok and parent is not None and (bad := _usable(parent)) is not None:
            raise OSError(errno.ENOSPC if bad[0] == "full" else errno.ENOENT, f"{parent}: {bad[1]}")
        return result


_CPP = re.compile(r"::|\bclass\b|\btemplate\b|\bnew\b|\bdelete\b|\bvirtual\b|\boperator\b|\bnamespace\b|\bthis\b")


def _compile_as(cfg: CompilerConfig, work: Path, root: str, source: str, ext: str) -> CompileResult:
    name = f"func.{ext}"
    (work / name).write_text(cfg.prelude + f'#include "context.h"\n#line 1 "{name}"\n' + source + "\n",
                             encoding="utf-8", newline="\n")
    subst = {"{src}": f"{root}/{name}", "{obj}": f"{root}/func.o", "{include}": f"{root}/include"}
    argv = [subst.get(a, a) for a in cfg.cmd]
    argv = [a.replace("{include}", subst["{include}"]) for a in argv]
    (work / "func.o").unlink(missing_ok=True)
    try:
        # A restore must also be cancellable while other jobs occupy every compiler slot.
        check = _CANCEL_CHECK.get()
        while not _SLOTS.acquire(timeout=0.1):
            if check:
                check()
        try:
            if check:
                check()
            proc = _exec(cfg, work, argv, cfg.timeout,
                         **({"outputs": ["func.o"], "stage": root} if _sandbox_mode(cfg) in ("wsl", "linux-vm") else {}))
        finally:
            _SLOTS.release()
    except subprocess.TimeoutExpired:
        return CompileResult(False, None, f"compiler timed out after {cfg.timeout}s")
    log = (proc.stdout + proc.stderr).replace(root + "/", "")
    obj = work / "func.o"
    if proc.returncode != 0 or not obj.exists():
        return CompileResult(False, None, log[-4000:] or f"compiler exited with {proc.returncode}")
    return CompileResult(True, obj.read_bytes(), log[-2000:], "c++" if ext == "cpp" else "c")
