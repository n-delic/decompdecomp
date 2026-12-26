"""Sandboxed compilation of untrusted agent-submitted C.

Agents never get to run their own compiler for anything that counts: every score and
every match is produced here, on the coordinator, with the project's pinned toolchain.
"""

from __future__ import annotations

import atexit
import contextvars
import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path

from decompnet.hostenv import NO_WINDOW, local_path

from . import limits, linuxvm, wsl

log = logging.getLogger("decompdecomp")

MAX_SOURCE_BYTES = 64 * 1024
# Per-compile resource caps (address space, CPU seconds, output file size) and a global
# concurrency cap, so a hostile submission can't take the host down with it.
LIMITS = ["--as=2147483648", "--cpu=30", "--fsize=67108864"]
# wibo reserves the 2 GB a Windows program can address before it starts one (1.3.0 stops where it can't), and all the
# program uses is inside them: under the cap above alone it never started
WIBO_LIMITS = ["--as=4294967296", *LIMITS[1:]]
_SLOTS = threading.BoundedSemaphore(max(2, (os.cpu_count() or 4) - 1))
_CANCEL_CHECK = contextvars.ContextVar("compiler_cancel_check", default=None)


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
    """How the compiler sees the work folder (in WSL it works on a copy, see wsl.run). One with a space in its path is
    the current folder, which it is for every compile: SN's ee-gcc.exe starts its own programs with their paths
    unquoted, cut at the space."""
    mode = _sandbox_mode(cfg)
    if mode in ("bwrap", "linux-vm"):
        return "/work"
    if mode == "wsl":
        return wsl.stage_dir()
    return "." if " " in str(work) else str(work)


def _wrap(cfg: CompilerConfig, work: Path, argv: list[str], bind: Path | None = None) -> list[str]:
    mode = _sandbox_mode(cfg)
    if mode in ("none", "bwrap") and shutil.which("prlimit"):
        argv = ["prlimit", *(WIBO_LIMITS if Path(argv[0]).name == "wibo" else LIMITS), "--", *argv]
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
        cmd += ["--bind", str(work), "/work"]
        if bind is not None:
            # the headers, read in place from the cache entry instead of copied into the work folder: mounted
            # after the work bind, which would otherwise cover it (the work folder's empty include/ is where)
            cmd += ["--ro-bind", str(bind), "/work/include"]
        cmd += ["--chdir", "/work", "--unshare-all", "--die-with-parent", "--new-session"]
        return [*cmd, "--", *argv]
    raise RuntimeError(f"unknown sandbox mode {mode!r}")


def _compiler_env(work: Path) -> dict[str, str]:
    """The environment a compile's own compiler runs with: its temporary files in its work folder. GCC without -pipe
    writes its assembly there, which was the app's own temp folder, on the disk. All three names on every system: GCC
    reads TMPDIR first on Windows too. Only an unsandboxed compile gets this: bwrap's /tmp is a tmpfs in memory."""
    tmp = work / ".tmp"
    tmp.mkdir(exist_ok=True)  # (the C++ try after C runs in the same work folder)
    return {**os.environ, **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), ".tmp" if " " in str(tmp) else str(tmp))}  # (as _root)


def _exec(cfg: CompilerConfig, work: Path, argv: list[str], timeout: float, cwd: Path | None = None,
          bind: Path | None = None, tmp_env: bool = False, **stage):
    """`stage`: in WSL, run on a copy in WSL's own file system (wsl.run's outputs, inputs and stage). `bind`: for
    a compile, the include cache entry _wrap mounts read-only as /work/include. `tmp_env`: the compiler's own
    temporary files go in the work folder (see _compiler_env) - a compile's compiler only, never a build."""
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
    proc = limits.popen_in_job(_wrap(cfg, work, argv, bind), cwd=cwd or work, stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                               creationflags=NO_WINDOW, start_new_session=os.name != "nt",
                               env=_compiler_env(work) if tmp_env else None)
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


# Where a compile's files go: the folder the user chose for them, and the include directory cached once per
# header version. A Deep permuter search compiles every variant it tries, and each one wrote its work folder, its C,
# its object and a copy of the project's headers to the disk. Settings -> Compile folder or DECOMP_COMPILE_DIR moves
# those writes to a folder of the user's, a RAM disk typically (Linux: /dev/shm by default); the cache writes the
# headers once per version instead of once per compile.

_CHOSEN = ""  # the folder Settings saved (configure_compile_dir); DECOMP_COMPILE_DIR takes its place
_WARNED: set[tuple[str, str]] = set()  # (folder, problem) pairs the log has said already
_WARN_LOCK = threading.Lock()


def normalize_compile_dir(text: str | None) -> str:
    """A compile folder as the user typed it (spaces, quotes, ~, a Windows path in WSL) as a path, or "" for none.
    The emptiness check comes after the quotes: hostenv.local_path('""') is ".", the app's own folder."""
    cleaned = str(text or "").strip().strip('"').strip("'").strip()
    return str(local_path(cleaned)) if cleaned else ""


def configure_compile_dir(folder: str = "") -> None:
    """The folder compiles and m2c work in, from Settings (server.py at startup, the settings route when it
    changes). DECOMP_COMPILE_DIR, when it's set, takes the saved folder's place for one launch. A plain
    assignment is all the thread safety the value needs; the lock is for the warnings, so a problem is said
    once however many compiles hit it."""
    global _CHOSEN
    _CHOSEN = normalize_compile_dir(folder)
    with _WARN_LOCK:
        _WARNED.clear()


_EXAMPLE = {"darwin": "/Volumes/DecompRAM", "win32": "R:\\"}  # a RAM disk's usual place, for messages


def _why_unusable(folder: str) -> str | None:
    """Why `folder` can't take a compile's files, or None when it can. No free-space or mount-point check: a
    folder that fills or unmounts says so when a compile is in it, and a RAM disk that's gone is just missing."""
    if not os.path.isabs(folder):
        return f"{folder} isn't a full path (like {_EXAMPLE.get(sys.platform, '/dev/shm')})"
    if not os.path.isdir(folder):
        return f"{folder} isn't there (a RAM disk is gone after a restart: make it again)"
    if not os.access(folder, os.W_OK | os.X_OK):
        return f"{folder} can't be written"
    return None


def _warn_once(folder: str, problem: str, instead: str | None) -> None:
    with _WARN_LOCK:
        if (folder, problem) in _WARNED:
            return
        _WARNED.add((folder, problem))
    log.warning("compile folder: %s; compiles work in %s meanwhile", problem, instead or tempfile.gettempdir())


# Linux's own RAM disk: a tmpfs on every distribution (and in WSL), writable by everyone like /tmp. macOS and Windows
# have none unless the user makes one, so there a compile works in the app's own folder until a folder is chosen.
_SHM = "/dev/shm"
_OWN = ""  # the app's own temp folder (use_own_dir); "" where no app runs, as in a project's build script


def use_own_dir(folder: Path) -> None:
    """Make `folder` (.decomp/tmp beside the projects) where compiles work when none is chosen, not the system's temp
    folder, which the system cleans while the app runs. Nothing else cleans this one, so what a crash left is removed
    here, at the app's start; a header cache is left to _new_cache_root, which can tell whether its app still runs."""
    global _OWN
    folder.mkdir(parents=True, exist_ok=True)
    for left in folder.iterdir():
        if not left.name.startswith(_CACHE_PREFIX):
            shutil.rmtree(left, ignore_errors=True)
    _OWN = str(folder.resolve())


def _own_dir() -> str | None:
    return _OWN if _OWN and _why_unusable(_OWN) is None else None


def chosen_compile_dir() -> str | None:
    """The folder a compile or m2c works in. DECOMP_COMPILE_DIR, when it's set and non-empty after normalization,
    takes the saved setting's place; with neither, it's /dev/shm on Linux and the app's own folder elsewhere (None, the
    system's temp folder, only where no app runs). A chosen folder that can't be used is said once and passed over;
    /dev/shm, which nobody chose, is passed over without a word (a container can lack it or mount it read-only)."""
    default = _SHM if sys.platform == "linux" and _why_unusable(_SHM) is None else _own_dir()
    chosen = normalize_compile_dir(os.environ.get("DECOMP_COMPILE_DIR")) or _CHOSEN
    if not chosen:
        return default
    if (why := _why_unusable(chosen)) is None:
        return chosen
    _warn_once(chosen, why, default)
    return default


def compile_dir_problem() -> str:
    """Why compiles don't work in the folder Settings saved, for its page, or "" when they do or none is saved."""
    if launched := normalize_compile_dir(os.environ.get("DECOMP_COMPILE_DIR")):
        why = _why_unusable(launched)
        return f"DECOMP_COMPILE_DIR ({launched}) takes this setting's place for this launch" + (
            f", but {why}" if why else "")
    return (_CHOSEN and _why_unusable(_CHOSEN)) or ""


def chosen_dir_or_temp(prefix: str) -> tempfile.TemporaryDirectory:
    """A TemporaryDirectory for m2c's files, where compiles work (chosen_compile_dir). A folder that fails while we
    take it is passed over for the app's own and said once; failing there is a real error."""
    parent = chosen_compile_dir()
    try:
        return tempfile.TemporaryDirectory(prefix=prefix, dir=parent)
    except OSError as e:
        if parent in (None, own := _own_dir()):
            raise
        _warn_once(parent, str(e) or e.__class__.__name__, own)
        return tempfile.TemporaryDirectory(prefix=prefix, dir=own)


# The headers every compile needs: the project's include directories plus context.h. Copied into every work folder,
# they were written to the disk on every compile, however big the header had grown.
# Now one directory is built per contents and read in place, through a link to it in the work folder: a link to a
# folder, as hard links don't cross from an SSD to a RAM disk and Windows file symlinks need admin rights. The cache
# is this process's own, made private by mkdtemp: every compile runs in this process (the permuter's too, in its
# worker threads), so it knows which entries a compile is reading, and shares nothing with another user or app.
_CACHE_PREFIX = "decompnet-headers-"
_CACHE_KEEP = 8  # entries kept that no compile is reading (the newest used): a few units' headers, a few versions
_CACHE_LOCK = threading.Lock()
_CACHE_ROOTS: dict[str, Path] = {}  # the folder compiles work in ("": the system's temp folder) -> the cache in it
_CACHE: OrderedDict[tuple[str, str], list] = OrderedDict()  # (folder, key) -> [entry, readers, its files], LRU first
_CACHE_HELD: dict[Path, object] = {}  # each cache -> its lock file, open and locked while this process lives


def _read_headers(cfg: CompilerConfig, context_header: str) -> dict[str, bytes]:
    """What include/ holds for a compile, by path: the include directories in order, a later one's file winning, then
    context.h, which wins over all. Read before a folder is chosen to work in, so an OSError here is the project's (a
    folder in include_dirs that's missing, a header that can't be read) and never blamed on the compile folder."""
    def fail(error: OSError):
        raise error  # (os.walk passes over what it can't read)

    files = {}
    for d in cfg.include_dirs:
        for folder, _, names in os.walk(d, onerror=fail, followlinks=True):
            for path in (Path(folder, name) for name in names):
                data = path.read_bytes()
                if path.suffix.lower() in (".h", ".hpp", ".hxx", ".inc", ".inl"):
                    data = data.replace(b"\r\n", b"\n")  # old GCCs don't continue a macro before CRLF
                files[path.relative_to(d).as_posix()] = data
    # LF on every platform: to the old GCCs a backslash before CRLF doesn't continue a line ("stray '\' in program")
    files["context.h"] = context_header.encode("utf-8")
    return files


def _include_key(files: dict[str, bytes]) -> str:
    """Which cached directory a compile reads: its files' contents, as compile_source is given the header's text, not
    its version, and anyone can edit the include directories."""
    h = hashlib.sha256()
    for name, data in sorted(files.items()):
        rel = os.fsencode(name)
        h.update(b"%d:%s%d:" % (len(rel), rel, len(data)) + data)  # lengths: no two different trees hash alike
    return h.hexdigest()


def _write_headers(files: dict[str, bytes], target: Path) -> None:
    for name, data in files.items():
        (target / name).parent.mkdir(parents=True, exist_ok=True)
        (target / name).write_bytes(data)


@contextmanager
def _cached_headers(files: dict[str, bytes], parent: str | None):
    """The include directory a compile reads, from this process's cache in `parent` (None: the system's temp
    folder): built the first time its contents are needed, kept while any compile reads it, and dropped when it's
    no longer among the newest few. Raises OSError from building it."""
    where = (parent or "", _include_key(files))
    # shortcut: one lock, so a build holds up other compiles' look-ups; a build is once per header version
    with _CACHE_LOCK:
        slot = _CACHE.get(where)
        # every file, not just the folder: a RAM disk can be made again empty, and a system cleans old files one by one
        # from its temp folders (macOS's after 3 days, in use or not), where the chosen folder may be
        if slot is None or not all(f.is_file() for f in slot[2]):
            entry = Path(tempfile.mkdtemp(dir=_cache_root(parent)))
            try:
                _write_headers(files, entry)
            except BaseException:
                shutil.rmtree(entry, ignore_errors=True)
                raise
            slot = _CACHE[where] = [entry, 0, [entry / name for name in files]]
        _CACHE.move_to_end(where)
        slot[1] += 1
    try:
        yield slot[0]
    finally:
        with _CACHE_LOCK:
            slot[1] -= 1
            idle = [w for w, s in _CACHE.items() if s[1] == 0]  # least recently used first
            for w in idle[:max(0, len(_CACHE) - _CACHE_KEEP)]:
                shutil.rmtree(_CACHE.pop(w)[0], ignore_errors=True)


def _lock(path: Path, create: bool):
    """`path` opened and locked for this process alone, or None when another process holds it (or it can't be
    opened: another user's, or gone). The lock lasts while the returned file is open; the system releases it when
    the process ends, however it ends, which is how a sweep tells a cache whose app crashed."""
    try:
        f = open(path, "a+b" if create else "r+b")
    except OSError:
        return None
    try:
        if os.name == "nt":
            import msvcrt

            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _cache_root(parent: str | None) -> Path:
    """This process's cache in `parent`, made when there's none (yet, or any more). Called with _CACHE_LOCK held."""
    root = _CACHE_ROOTS.get(parent or "")
    if root is None or not root.is_dir():
        if (gone := _CACHE_HELD.pop(root, None)) is not None:
            gone.close()  # the lock of a cache that vanished
        root = _CACHE_ROOTS[parent or ""] = _new_cache_root(parent)
    return root


def project_work_dir(project: Path) -> Path:
    """Where a project's working copy goes (ForkProject.working_copy): in this process's cache, so it's private to the
    user and removed as the cache is, where compiles work (chosen_compile_dir)."""
    name = hashlib.sha256(str(project).encode()).hexdigest()[:8]  # (short: old compilers on Windows take 260 letters)
    with _CACHE_LOCK:
        work = _cache_root(chosen_compile_dir()) / "projects" / name
        work.mkdir(parents=True, exist_ok=True)
    return work.resolve()  # (macOS's temp folder is itself behind a link: a file's path in it came out as outside it)


def _new_cache_root(parent: str | None) -> Path:
    """This process's cache in `parent` (None: the system's temp folder), locked for its life, after removing the
    caches beside it that no running app holds: left by an app that crashed or was killed, so the atexit removal
    never ran. Called with _CACHE_LOCK held."""
    root = Path(tempfile.mkdtemp(prefix=_CACHE_PREFIX, dir=parent))
    held = _lock(root / ".lock", create=True)
    if held is None:  # nobody else can know this folder yet: the lock can only fail if the folder itself does
        shutil.rmtree(root, ignore_errors=True)
        raise OSError(f"can't lock {root / '.lock'}")
    _CACHE_HELD[root] = held
    for other in root.parent.glob(_CACHE_PREFIX + "*"):
        # a cache with no .lock yet is one being made this moment: only one whose lock is free is left over
        # (and a real folder: anyone can put a link of this name in /dev/shm)
        if (other != root and other.is_dir() and not other.is_symlink() and not other.is_junction()
                and (dead := _lock(other / ".lock", create=False)) is not None):
            dead.close()  # (Windows deletes no open file)
            shutil.rmtree(other, ignore_errors=True)
    return root


@atexit.register
def remove_header_caches() -> None:
    """This process's header caches, removed when it ends (and by the tests after each one). One that a crash
    leaves behind is removed by the next app that makes a cache beside it (_new_cache_root)."""
    with _CACHE_LOCK:
        for root in _CACHE_ROOTS.values():
            if (held := _CACHE_HELD.pop(root, None)) is not None:
                held.close()
            shutil.rmtree(root, ignore_errors=True)
        _CACHE_ROOTS.clear()
        _CACHE.clear()


def _link_dir(target: Path, link: Path) -> None:
    """`link` as a folder that is `target`: a symlink, or on Windows a directory junction, which needs no admin
    rights or Developer Mode (a symlink does)."""
    if os.name == "nt":
        import _winapi  # CPython's own junction call (no public one; Python's test suite uses it)

        _winapi.CreateJunction(str(target), str(link))
    else:
        link.symlink_to(target, target_is_directory=True)


def _setup_compile(cfg: CompilerConfig, files: dict[str, bytes],
                   parent: str | None) -> tuple[ExitStack, Path, Path | None]:
    """One compile's work folder under `parent` (None: the system's temp folder), with its headers at include/ as
    every toolchain's {include} expects them, and for bwrap the cache entry to mount there. A compile that runs on
    the host reads them from the cache in place: include/ is a link to the entry,
    or for bwrap an empty mount point the entry is mounted on read-only (a link to a host path would point nowhere
    in the sandbox). WSL and the Linux runner keep the per-compile copy, as they work on a copy in their
    own file system. Raises OSError from setting the compile up: a folder that vanished, filled or turned
    read-only (see compile_source)."""
    stack = ExitStack()
    try:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="decompnet-", dir=parent)))
        include, bind = work / "include", None
        mode = _sandbox_mode(cfg)
        if mode in ("none", "bwrap"):
            entry = stack.enter_context(_cached_headers(files, parent))
            if mode == "bwrap":
                include.mkdir()
                bind = entry
            else:
                _link_dir(entry, include)
                # removed before the work folder, never through it: rmtree must not reach into the shared entry
                stack.callback(os.rmdir if os.name == "nt" else os.unlink, include)
        else:
            include.mkdir()
            _write_headers(files, include)
    except BaseException:
        stack.close()
        raise
    return stack, work, bind


def compile_source(cfg: CompilerConfig, context_header: str, source: str, trusted: bool = False) -> CompileResult:
    """Compile one function's C with the project's compiler in the sandbox, with the shared header as context.h.
    Agents' C (not `trusted`) is checked first. C++ is tried for what doesn't compile as C when the toolchain
    builds both.

    A compile that runs on the host (sandbox none or bwrap) works in the chosen compile folder when there is
    one, and reads its headers from the cache instead of copying them into the work folder. A chosen folder that
    can't be used is said once in the log and passed over, and one that fails while the compile sets itself up
    there is done once in the app's own folder - our own setup only, never a compiler that failed (that
    could be the C's fault). WSL and the Linux runner keep their per-compile copy (see _setup_compile)."""
    if not trusted:
        try:
            check_source(source)
        except SourceRejected as e:
            return CompileResult(False, None, f"rejected: {e}")
    files = _read_headers(cfg, context_header)
    parent = chosen_compile_dir() if _sandbox_mode(cfg) in ("none", "bwrap") else None
    try:
        stack, work, bind = _setup_compile(cfg, files, parent)
    except OSError as e:
        if parent in (None, own := _own_dir()):
            raise  # nowhere else to go: a real error
        _warn_once(parent, str(e) or e.__class__.__name__, own)
        stack, work, bind = _setup_compile(cfg, files, own)
    with stack:
        root = _root(cfg, work)
        result = _compile_as(cfg, work, root, source, "c", bind)
        # C++ for what doesn't compile as C (a class's method, new, templates): C stays C, so what matched as C
        # still compiles exactly as it did (GTA San Andreas is C++; 1,222 of its functions matched as C)
        if not result.ok and cfg.cplusplus and not result.log.startswith("compiler timed out"):
            cpp = _compile_as(cfg, work, root, source, "cpp", bind)
            if cpp.ok or _CPP.search(source):
                return cpp
        return result


_CPP = re.compile(r"::|\bclass\b|\btemplate\b|\bnew\b|\bdelete\b|\bvirtual\b|\boperator\b|\bnamespace\b|\bthis\b")


def _compile_as(cfg: CompilerConfig, work: Path, root: str, source: str, ext: str,
                bind: Path | None = None) -> CompileResult:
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
            proc = _exec(cfg, work, argv, cfg.timeout, bind=bind, tmp_env=_sandbox_mode(cfg) == "none",
                         **({"outputs": ["func.o"], "stage": root} if _sandbox_mode(cfg) in ("wsl", "linux-vm") else {}))
        finally:
            _SLOTS.release()
    except subprocess.TimeoutExpired:
        return CompileResult(False, None, f"compiler timed out after {cfg.timeout}s")
    log = re.sub(r"(?<!\.)" + re.escape(root + "/"), "", proc.stdout + proc.stderr)  # (../ stays when root is .)
    obj = work / "func.o"
    if proc.returncode != 0 or not obj.exists():
        return CompileResult(False, None, log[-4000:] or f"compiler exited with {proc.returncode}")
    return CompileResult(True, obj.read_bytes(), log[-2000:], "c++" if ext == "cpp" else "c")
