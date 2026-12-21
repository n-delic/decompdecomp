"""Sandboxed compilation of untrusted agent-submitted C.

Agents never get to run their own compiler for anything that counts: every score and
every match is produced here, on the coordinator, with the project's pinned toolchain.
"""

from __future__ import annotations

import contextvars
import functools
import hashlib
import importlib
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from decompnet.hostenv import NO_WINDOW

from . import (
    compile_cache,
    compile_sessions,
    compile_slots_client,
    compile_timing,
    limits,
    linuxvm,
    spawner,
    stamped,
    wsl,
)
from .compile_admission import Admission
from .request_timing import span

# A guard on what agents submit, not a build limit: one real game function is 35 KB of machine code and its machine
# draft 113 KB compacted (188 KB as m2c writes it), which gcc 2.7.2 compiles in well under a second.
MAX_SOURCE_BYTES = 256 * 1024
DONOR_UNIT_HEADER = "/* decompdecomp donor translation unit v1 */\n"
MAX_DONOR_UNIT_BYTES = 2 * 1024 * 1024
# Per-compile resource caps (address space, CPU seconds, output file size) and a global
# concurrency cap, so a hostile submission can't take the host down with it.
LIMITS = ["--as=2147483648", "--cpu=30", "--fsize=67108864"]
def concurrency_limit():
    default = max(2, (os.cpu_count() or 4) - 1)
    try:
        requested = int(os.environ.get('DECOMP_COMPILER_THREADS', '0'))
    except ValueError:
        requested = 0
    return max(1, min(256, requested)) if requested > 0 else default


_COMPILER_THREADS = concurrency_limit()
_SLOTS = Admission(_COMPILER_THREADS)
# Background jobs cannot occupy the last compiler slot needed by an interactive request.
_BACKGROUND_SLOTS = threading.BoundedSemaphore(max(1, _COMPILER_THREADS - 1))
_SCHEDULING = threading.local()
_ARTIFACT_SINK = contextvars.ContextVar("compiler_artifact_sink", default=None)
_SHARED_SLOTS = contextvars.ContextVar("compiler_shared_slots", default=None)
_LOCAL_SLOTS = contextvars.ContextVar('compiler_local_slots', default=None)
_CANCEL_CHECK = contextvars.ContextVar("compiler_cancel_check", default=None)


def attach_slot_broker(host: str, port: int, token: str) -> bool:
    """Attach the process's shared compile-slot admission to `decomp-mcp-gateway`'s Rust broker."""
    if isinstance(_SLOTS, Admission):
        return _SLOTS.attach_broker(host, port, token)
    return False


def detach_slot_broker() -> None:
    if isinstance(_SLOTS, Admission):
        _SLOTS.detach_broker()


def background_thread():
    _SCHEDULING.background = True


def is_background() -> bool:
    """Whether this thread's compiles queue behind user-started work."""
    return getattr(_SCHEDULING, 'background', False)


def holding_project_locks(change: int) -> None:
    """Count the project locks this thread holds (app/project_lock.py). While it holds one its compiles take
    foreground slots (priority inheritance): agents on that project wait for the lock, so a background compile
    queued behind every other project's agents starved them instead (a saved judge held a polishing game's lock
    24 minutes waiting for a slot)."""
    _SCHEDULING.locks = getattr(_SCHEDULING, 'locks', 0) + change


def _queues_behind() -> bool:
    """Whether this compile queues behind user-started work now: a background thread holding no project lock."""
    return getattr(_SCHEDULING, 'background', False) and not getattr(_SCHEDULING, 'locks', 0)


@contextmanager
def scheduled_as(background: bool):
    """Run this thread's compiles at another thread's priority. Pool threads are shared lane threads that keep the
    mark of whatever ran on them last: a user-started compiler comparison's workers waited behind the Deep
    Permuter's preflights because an earlier background job had marked them."""
    previous = is_background()
    _SCHEDULING.background = background
    try:
        yield
    finally:
        _SCHEDULING.background = previous


@contextmanager
def _slot():
    acquired = []
    queued = time.monotonic()
    gates = ([('search', _LOCAL_SLOTS.get())] if _LOCAL_SLOTS.get() is not None else [])
    gates += ([('background', _BACKGROUND_SLOTS)] if _queues_behind() else [])
    shared = _SHARED_SLOTS.get()
    if shared is None and not isinstance(_SLOTS, Admission):
        gates.append(('shared', _SLOTS))
    try:
        for name, gate in gates:
            started = time.monotonic()
            if not gate.acquire(timeout=0):
                compile_timing.add('waiting_'+name, 1)
                try:
                    while not gate.acquire(timeout=0.1):
                        if check := _CANCEL_CHECK.get():check()
                finally:compile_timing.add('waiting_'+name, -1)
            acquired.append(gate)
            compile_timing.add('queue_'+name, time.monotonic()-started)
        check = _CANCEL_CHECK.get()
        with _shared_slot(shared, check):
            if check:
                check()
            compile_timing.add('queue', time.monotonic() - queued)
            compile_timing.add('executing', 1)
            try:
                yield
            finally:
                compile_timing.add('executing', -1)
    finally:
        for gate in reversed(acquired):
            gate.release()


@contextmanager
def _shared_slot(shared, check):
    if shared is None and not isinstance(_SLOTS, Admission):
        yield  # A caller using an ordinary semaphore acquired it with the other local gates.
        return
    started = time.monotonic()
    ticket = (shared.request() if shared is not None else
              _SLOTS.request(background=_queues_behind()))
    waiting = not ticket.done()
    if waiting:
        compile_timing.add('waiting_shared', 1)
    try:
        try:
            while True:
                try:
                    ticket.result(timeout=.05 if check else None)
                    break
                except TimeoutError:
                    check()
                except compile_slots_client.BrokerError:
                    break
        finally:
            if waiting:
                compile_timing.add('waiting_shared', -1)
        compile_timing.add('queue_shared', time.monotonic() - started)
        yield
    finally:
        if shared is not None:
            shared.finish(ticket)
        else:
            _SLOTS.finish(ticket)


@contextmanager
def shared_slots(gate):
    token = _SHARED_SLOTS.set(gate)
    try:
        yield
    finally:
        _SHARED_SLOTS.reset(token)


@contextmanager
def throughput_slots(enabled, gate=None):
    token = _LOCAL_SLOTS.set(gate)
    previous = getattr(_SCHEDULING, 'background', False)
    if enabled:_SCHEDULING.background = False
    try:yield
    finally:
        _SCHEDULING.background = previous
        _LOCAL_SLOTS.reset(token)


_DONOR_DECLARATION_CACHE = contextvars.ContextVar('donor_declaration_cache', default=False)


@contextmanager
def donor_declaration_cache():
    """Allow imported donor verification to reuse definitive declaration diagnostics."""
    token = _DONOR_DECLARATION_CACHE.set(True)
    try:
        yield
    finally:
        _DONOR_DECLARATION_CACHE.reset(token)


def check_cancelled() -> None:
    """Raise the owning job's cancellation, if it was stopped (code that swallows a compile's errors asks first)."""
    if check := _CANCEL_CHECK.get():
        check()


@contextmanager
def cancellable(check):
    """Make compiler subprocesses stop promptly when their owning background job is cancelled."""
    previous = _CANCEL_CHECK.get()
    def combined():
        if previous:previous()
        check()
    token = _CANCEL_CHECK.set(combined)
    try:
        yield
    finally:
        _CANCEL_CHECK.reset(token)


@contextmanager
def capture_artifacts(sink):
    """Opt-in diagnostic reader, invoked before the private compile directory is removed."""
    token = _ARTIFACT_SINK.set(sink)
    try:
        yield
    finally:
        _ARTIFACT_SINK.reset(token)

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


def check_source(source: str, *, max_bytes: int = MAX_SOURCE_BYTES) -> None:
    """Refuse C that could match without being C (inline asm, asm-include macros, pragmas) or reach outside the
    sandbox (absolute or `..` includes): what the judge accepts must come from a compiler."""
    if len(source.encode()) > max_bytes:
        raise SourceRejected(f"source too large (max {max_bytes} bytes)")
    for inc in _INCLUDE.findall(source):
        if inc.startswith("/") or ".." in inc.split("/"):
            raise SourceRejected(f"include path not allowed: {inc}")
    code = _COMMENTS_AND_STRINGS.sub(" ", source)
    for pattern, why in _FORBIDDEN:
        if pattern.search(code):
            raise SourceRejected(why)


# What a compiler driver reads to fit its own fallbacks inside our time limit (consoles/n64/sn64.py)
CALLER_TIMEOUT = "DECOMP_COMPILE_TIMEOUT"


@dataclass
class CompilerConfig:
    cmd: list[str]
    timeout: float = 15.0
    sandbox: str = "auto"  # auto | bwrap | none
    ro_paths: tuple[str, ...] = ()
    include_dirs: tuple[str, ...] = ()  # absolute paths of extra (static) header dirs
    runtime32: str | None = None  # 32-bit x86 C runtime for old i386 compiler binaries (see toolchains)
    wsl: bool = False  # a Linux toolchain on Windows: runs inside WSL 2, `cmd` holds WSL paths (see wsl.py)
    intrinsics: str = ""  # module selected by the pinned toolchain, never by submitted source
    prelude: str = ""  # the toolchain's prelude (Toolchain.prelude)
    source_extension: str = "c"
    cplusplus: bool = False  # it compiles C++ too: what doesn't compile as C is tried as C++ (Toolchain.cplusplus)
    linux_vm: bool = False  # Linux-only compiler on macOS, isolated local VM jobs
    assembly_preprocess: tuple[str, ...] = ()
    assembly_compile: tuple[str, ...] = ()
    identity: tuple | None = None  # coordinator's project/function/target snapshot; enables in-flight sharing and scoped object reuse


@dataclass
class CompileResult:
    ok: bool
    obj: bytes | None
    log: str
    language: str = "c"  # "c++" when it compiled only as C++ (see compile_source)
    effective_settings: dict | None = None


@functools.lru_cache(maxsize=64)
def _which_on(name: str, path: str | None) -> str | None:
    return shutil.which(name, path=path)


def _which(name: str) -> str | None:
    """shutil.which, remembered per PATH: it stats every PATH folder, and a compile asked about bwrap and prlimit
    about ten times, a sixth of the Python a deep search spent around each compile."""
    return _which_on(name, os.environ.get("PATH"))


def _sandbox_mode(cfg: CompilerConfig) -> str:
    if cfg.linux_vm:
        return "linux-vm"
    if cfg.wsl:
        return "wsl"
    if cfg.sandbox != "auto":
        return cfg.sandbox
    return "bwrap" if _which("bwrap") else "none"


def _root(cfg: CompilerConfig, work: Path) -> str:
    """How the compiler sees the work folder (in WSL it works on a copy, see wsl.run)."""
    mode = _sandbox_mode(cfg)
    return "/work" if mode in ("bwrap", "linux-vm") else wsl.stage_dir() if mode == "wsl" else str(work)


def _wrap(cfg: CompilerConfig, work: Path, argv: list[str]) -> list[str]:
    mode = _sandbox_mode(cfg)
    if mode in ("none", "bwrap") and _which("prlimit"):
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


PRIVATE_TMP = ".tmp"


def _private_tmp(cfg: CompilerConfig, work: Path) -> dict[str, str]:
    """The temp-folder variables that keep a compiler's own scratch inside its compile folder.

    IDO's `cc` (`ctm*` files) and SN's `cc1n64.exe` (`cta<pid>`) write scratch to TMPDIR and delete it as they exit.
    A compile stopped part-way (a timeout, a stopped search, the memory watchdog) left it in the user's temp folder:
    118,000 files in a day of Autopilot, slowing every file made there. In the compile folder it goes when the folder
    does, and on the compiler RAM disk when there is one."""
    (work / PRIVATE_TMP).mkdir(exist_ok=True)
    folder = f"{_root(cfg, work)}/{PRIVATE_TMP}"
    return {"TMPDIR": folder, "TMP": folder, "TEMP": folder}


def _exec(cfg: CompilerConfig, work: Path, argv: list[str], timeout: float, cwd: Path | None = None, *,
          private_tmp: bool = True, **stage):
    # Driver internals are opaque; do not pretend its assembler time is separable.
    mode = _sandbox_mode(cfg)
    with compile_timing.phase('driver_' + (mode if mode in ('linux-vm', 'wsl') else 'native')):
        return _exec_driver(cfg, work, argv, timeout, cwd, private_tmp=private_tmp, **stage)


def _exec_driver(cfg: CompilerConfig, work: Path, argv: list[str], timeout: float, cwd: Path | None = None, *,
                 private_tmp: bool = True, **stage):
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
    with compile_timing.phase('runtime_setup'):
        wrapped = _wrap(cfg, work, argv)
    with compile_timing.phase('process_launch'):
        # posix_spawn on macOS: forking the whole app per compile serialized concurrent compiles (spawner.py)
        try:
            proc = spawner.Popen(wrapped, cwd=cwd or work, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True, encoding="utf-8", errors="replace", creationflags=NO_WINDOW,
                                env={**os.environ, **(_private_tmp(cfg, work) if private_tmp else {}),
                                     CALLER_TIMEOUT: str(timeout)},
                                start_new_session=os.name != "nt")
        except OSError as error:
            from .spawn_diagnostics import record
            record(error, 'compiler', active_compiles=_SLOTS.active, compile_limit=_SLOTS.limit)
            raise
    limits.attach_job(proc)  # (Windows: so what the compiler starts is stopped with it)
    from . import compiler_processes
    compiler_processes.track(proc.pid)
    started = time.monotonic()
    failed = False
    try:
        with limits.CompilerMemoryWatchdog(proc, timeout=timeout) as watchdog:
            while True:
                if check:
                    check()
                try:
                    stdout, stderr = proc.communicate(timeout=0.1)
                    if watchdog.timed_out:
                        raise subprocess.TimeoutExpired(proc.args, timeout)
                    if watchdog.exceeded:
                        return subprocess.CompletedProcess(proc.args, 1, stdout, stderr + "\n" + watchdog.message())
                    return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
                except subprocess.TimeoutExpired:
                    if time.monotonic() - started > timeout:
                        raise subprocess.TimeoutExpired(proc.args, timeout)
    except BaseException:
        failed = True
        # what the compiler started in groups of its own, or left behind in its session (#228); the group itself
        # and the pipes are compiler_processes.finish's
        limits.stop_group(proc)
        raise
    finally:
        try:
            compiler_processes.finish(proc, failed=failed)
        finally:
            limits.release_job(proc)


def run_in(cfg: CompilerConfig, work: Path, argv: list[str], timeout: float = 300, *,
           inputs: list[str] | None = None, outputs: list[str] | None = None) -> subprocess.CompletedProcess:
    """Run a toolchain command inside `work` (the sandbox's /work), e.g. to build a whole exported project.
    Paths in `argv` must be relative to `work`. In WSL, naming the files it reads (`inputs`) and writes (`outputs`)
    lets old 32-bit compilers work on a copy in WSL's own file system, which they need (see wsl.run)."""
    # (a project's own folder, which a hidden scratch folder of ours must not litter: its build makes its own)
    return _exec(cfg, Path(work), argv, timeout, cwd=Path(work), private_tmp=False,
                 **({} if outputs is None else {"inputs": inputs, "outputs": outputs}))


def scratch_parent() -> Path | None:
    """Where compiler scratch folders go: the compiler RAM disk, else the app's data drive, never a full OS drive.
    None (the system's temp folder) only outside the app, with neither set."""
    parent = os.environ.get('DECOMP_COMPILER_TMPDIR')
    if not parent and (home := os.environ.get('DECOMP_HOME')):
        parent = str(Path(home).expanduser() / '.decomp' / 'compiler-tmp')
    if not parent:
        return None
    parent = Path(parent).expanduser().resolve()
    parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    return parent


@contextmanager
def _workspace(prefix):
    """Keep compiler scratch on an explicitly selected app data drive, not a full OS drive."""
    # Never silently fall back to another drive when the selected location is unavailable.
    with tempfile.TemporaryDirectory(prefix=prefix, dir=scratch_parent()) as temporary:
        yield temporary


# What writes the compiler's input (func.c's wrapper, the C++ retry, the command's placeholders) is part of every
# object the persistent cache keeps: an object stored by another version of this code is not reused.
_PIPELINE = hashlib.sha256(Path(__file__).read_bytes()).digest()

MIN_CACHED_INPUT_BYTES = 4096
MAX_CACHED_INPUT_BYTES = 2*1024*1024


def _stable_all(session, cfg, source, intrinsic, staged):
    """`_stable_inputs` over the source, prelude, command and every staged header. A session's headers are the
    same objects from one compile to the next, so their verdict is kept until they change instead of scanning each
    header again for every candidate (the part cache holds only a few entries)."""
    names = [name for name, _ in staged]
    own = [source.encode(), cfg.prelude.encode(), intrinsic, *(arg.encode() for arg in cfg.cmd)]
    parts = [part for entry in staged for part in entry]
    if session is None or session.headers is None:
        return _stable_inputs([*own[:3], *parts, *own[3:]], names)
    if not _stable_inputs(own, names):
        return False
    kept = getattr(session, 'stable_headers', None)
    if kept is None or kept[0] is not session.headers:
        kept = session.stable_headers = (session.headers, _stable_inputs(parts, names))
    return kept[1]


def _stable_inputs(inputs, staged_names=()):
    names = frozenset(staged_names)
    return all((_stable_part(part, names) if isinstance(part, bytes) and
                MIN_CACHED_INPUT_BYTES <= len(part) <= MAX_CACHED_INPUT_BYTES
                else _stable_part.__wrapped__(part, names)) for part in inputs)


@lru_cache(maxsize=4)
def _stable_part(part, staged_names):
    # This is a pure lexical check, not a compiler/target verdict or a file cache.
    # Exact bytes and the complete staged-name set key every retained result.
    # Translation phase two removes line splices before macro expansion.
    text = part.replace(b'\\\r\n', b'').replace(b'\\\n', b'')
    if any(word in text for word in (b'__TIME__', b'__DATE__', b'__TIMESTAMP__',
                                    b'__FILE__', b'__BASE_FILE__', b'__has_include', b'##', b'%:%:', b'??')):
        return False
    text = text.replace(b'%:', b'#')
    text = _COMMENTS_AND_STRINGS.sub(
        lambda match: ' ' if match.group().startswith('/') else match.group(),
        text.decode('utf-8', errors='replace')).encode()
    for directive in re.finditer(rb'(?m)^\s*#\s*(include(?:_next)?|import)\b([^\n]*)', text):
        include = re.match(rb'\s*"([^"\n]+)"', directive[2])
        if directive[1] == b'include_next' or include is None or include[1] not in staged_names:
            return False
    return True


def _captured_include_paths(command):
    for index, arg in enumerate(command):
        if arg == '-I' and command[index+1:index+2] == ['{include}']:continue
        if arg == '-I{include}':continue
        if arg.startswith(('-I', '-include', '-imacros', '-isystem', '-iquote', '-idirafter',
                           '-iprefix', '-iwithprefix', '-Wp,', '/I', '/FI', '@')):
            return False
    return True


def compile_source(cfg: CompilerConfig, context_header: str, source: str, trusted: bool = False) -> CompileResult:
    """Compile one function's C with the project's compiler in the sandbox, with the shared header as context.h.
    Agents' C (not `trusted`) is checked first. C++ is tried for what doesn't compile as C when the toolchain builds
    both."""
    from .compile_worker import runner
    if (remote := runner()) is not None and _ARTIFACT_SINK.get() is None:
        # A deep search's compile thread: the work runs in its child process (compile_worker.py).
        return remote(cfg, context_header, source, trusted,
                      lambda: _compile_here(cfg, context_header, source, trusted))
    from .app import attempt_workers
    if _ARTIFACT_SINK.get() is None and attempt_workers.active():
        args = (cfg, context_header, source, trusted)
        return attempt_workers.run("compile", args, lambda: _compile_here(*args), compile_slot=True)
    return _compile_here(cfg, context_header, source, trusted)


def _compile_here(cfg: CompilerConfig, context_header: str, source: str, trusted: bool = False) -> CompileResult:
    compile_timing.add('requests', 1)
    if check := _CANCEL_CHECK.get():check()
    if not trusted:
        try:
            if context_header.startswith(DONOR_UNIT_HEADER):
                check_source(context_header + source, max_bytes=MAX_DONOR_UNIT_BYTES)
            else:
                check_source(source)
        except SourceRejected as e:
            return CompileResult(False, None, f"rejected: {e}")

    session = compile_sessions.current() if cfg.identity is not None and _ARTIFACT_SINK.get() is None else None
    setup_started = time.monotonic()
    prepared = session.prepare(cfg, context_header) if session else None
    if prepared is None:session = None
    with nullcontext(prepared) if session else _workspace("decompnet-") as tmp:
        work = Path(tmp)
        inc = work / "include"
        if not session:inc.mkdir()
        for d in (() if session else cfg.include_dirs):
            shutil.copytree(d, inc, dirs_exist_ok=True)
        for header in (() if session else inc.rglob("*")):
            if header.is_file() and header.suffix.lower() in (".h", ".hpp", ".hxx", ".inc", ".inl"):
                data = header.read_bytes()
                if b"\r\n" in data:  # old GCCs don't continue a macro before CRLF, even in copied headers
                    header.write_bytes(data.replace(b"\r\n", b"\n"))
        # LF on every platform: to the old GCCs a backslash before CRLF doesn't continue a line ("stray '\' in program")
        if not session:(inc / "context.h").write_text(context_header, encoding="utf-8", newline="\n")
        compile_timing.add('setup', time.monotonic() - setup_started)
        root = _root(cfg, work)
        def build():
            result = _compile_as(cfg, work, root, source, cfg.source_extension)
            # C++ for what doesn't compile as C (a class's method, new, templates): C stays C, so what matched as C
            # still compiles exactly as it did (GTA San Andreas is C++; 1,222 of its functions matched as C)
            if not result.ok and cfg.source_extension == "c" and cfg.cplusplus and not result.log.startswith("compiler timed out") and "Compiler or build process exceeded" not in result.log:
                cpp = _compile_as(cfg, work, root, source, "cpp")
                # A C attempt that said nothing has no error worth showing: agbcp refuses C with a bare exit 1, so an
                # `extern "C"` function with a C++ mistake answered "compiler exited with 1" and agents gave up on it
                if cpp.ok or _CPP.search(source) or _SILENT.fullmatch(result.log):
                    result = cpp
            return result
        # Capture the actual staged headers, configuration and environment, never a guessed source-only key.
        # Cancellable searches reuse only their own completed results; artifact readers always run privately.
        share = cfg.identity is not None and _ARTIFACT_SINK.get() is None and (_CANCEL_CHECK.get() is None or session is not None)
        staged = (session.staged if session else [(str(path.relative_to(inc)).encode(), path.read_bytes()) for path in sorted(inc.rglob('*')) if path.is_file()]) if share else []
        intrinsic = importlib.import_module(cfg.intrinsics).header().encode() if share and cfg.intrinsics else b''
        inputs = [source.encode(), cfg.prelude.encode(), intrinsic, *(part for entry in staged for part in entry)]
        if share and _captured_include_paths(cfg.cmd) and _stable_all(
                session, cfg, source, intrinsic, staged):
            from .compile_sharing import run as shared_compile
            digest = hashlib.sha256(repr((cfg, list(stamped.environment()))).encode())
            for part in inputs:
                digest.update(len(part).to_bytes(8,'little'))
                digest.update(part)
            # Mutable custom tool executables cannot reuse a running invocation after replacement.
            for arg in cfg.cmd:
                if os.path.isabs(arg) and Path(arg).is_file():
                    st = Path(arg).stat()
                    digest.update(repr((arg, st.st_size, st.st_mtime_ns)).encode())
            key = digest.digest()
            if check := _CANCEL_CHECK.get():check()
            result = session.get(key) if session else None
            # The same eligibility and key, plus what an object kept across processes needs (compile_cache.py).
            persistent = compile_cache.key(cfg, key, _sandbox_mode(cfg), _PIPELINE) if result is None else None
            donor_errors = (_DONOR_DECLARATION_CACHE.get()
                            and not (cfg.cplusplus and cfg.source_extension == 'c'))

            def load():
                found = compile_cache.load(persistent)
                if found is None and donor_errors:
                    return compile_cache.load_donor_declaration_error(persistent)
                return found

            def store(result):
                if result.ok:
                    compile_cache.store(persistent, result)
                elif donor_errors:
                    compile_cache.store_donor_declaration_error(persistent, result)

            if result is not None:
                compile_timing.add('cache_hits', 1)
            elif session:
                result = load() if persistent else None
                if result is None:
                    from .compile_sharing import current as shared_group
                    group = shared_group()
                    result = group.run(key, build, _CANCEL_CHECK.get()) if group else build()
                    # Checked before storing too: a search cancelled meanwhile writes nothing anywhere.
                    if check := _CANCEL_CHECK.get():check()
                    if persistent:store(result)
                session.put(key, result)
            elif persistent:
                def stored():
                    found = load()
                    if found is not None:return found
                    built = build()
                    store(built)
                    return built
                # (No cancellation reaches here: `share` needs a session for that.)
                result = shared_compile(key, stored)
            else:
                result = shared_compile(key, build)
        else:
            result = build()
        if result.ok:
            from .inline_helpers import check as check_inline_helpers
            if reason := check_inline_helpers(source, result.obj):
                result = CompileResult(False, None, reason)
        if sink := _ARTIFACT_SINK.get():
            sink(work)
        return result


_CPP = re.compile(r"::|\bclass\b|\btemplate\b|\bnew\b|\bdelete\b|\bvirtual\b|\boperator\b|\bnamespace\b|\bthis\b"
                  r'|\bextern\s*"C(?:\+\+)?"')
_SILENT = re.compile(r"compiler exited with -?\d+")  # (_compile_as, when the compiler printed nothing)


def _compile_as(cfg: CompilerConfig, work: Path, root: str, source: str, ext: str) -> CompileResult:
    name = f"func.{ext}"
    intrinsics = importlib.import_module(cfg.intrinsics).header() if cfg.intrinsics else ""
    (work / name).write_text(cfg.prelude + intrinsics + f'#include "context.h"\n#line 1 "{name}"\n' + source + "\n",
                             encoding="utf-8", newline="\n")
    subst = {"{src}": f"{root}/{name}", "{obj}": f"{root}/func.o", "{include}": f"{root}/include"}
    argv = [subst.get(a, a) for a in cfg.cmd]
    argv = [a.replace("{include}", subst["{include}"]) for a in argv]
    (work / "func.o").unlink(missing_ok=True)
    from . import direct_gcc
    # An old GCC's own steps without its driver, when a probe proved the same object (direct_gcc.py)
    steps = direct_gcc.plan(argv, root, _sandbox_mode(cfg))
    try:
        with _slot():
            compile_timing.add("invocations", 1)
            compile_timing.add(compile_timing.run_origin(), 1)
            with span("compile_execute"), compile_timing.phase("execute"):
                if steps:
                    proc = direct_gcc.run(steps, root, lambda step: _exec(cfg, work, step, cfg.timeout))
                else:
                    proc = _exec(cfg, work, argv, cfg.timeout,
                             **({"outputs": ["func.o"], "stage": root} if _sandbox_mode(cfg) in ("wsl", "linux-vm") else {}))
    except subprocess.TimeoutExpired:
        return CompileResult(False, None, f"compiler timed out after {cfg.timeout}s")
    log = (proc.stdout + proc.stderr).replace(root + "/", "")
    obj = work / "func.o"
    if proc.returncode != 0 or not obj.exists():
        return CompileResult(False, None, log[-4000:] or f"compiler exited with {proc.returncode}")
    return CompileResult(True, obj.read_bytes(), log[-2000:], "c++" if ext == "cpp" else "c")


def compile_sources_batch(
    cfg: CompilerConfig,
    context_header: str,
    sources: list[str],
    *,
    trusted: bool = False,
    max_concurrency: int | None = None,
) -> list[CompileResult | None] | None:
    """Compile a batch of candidate C sources in parallel via the Rust candidate runner.

    Returns a list aligned with `sources` (where `None` means that entry should fall back
    to single-candidate compilation), or `None` if the batch cannot use the Rust runner
    (missing binary, unsupported sandbox/C++ mode, direct_gcc multi-step, or artifact sink).
    """
    if len(sources) < 2 or _ARTIFACT_SINK.get() is not None:
        return None
    if os.environ.get("DECOMP_RUST_CANDIDATE_RUNNER") == "0":
        return None
    mode = _sandbox_mode(cfg)
    if mode not in ("none", "bwrap"):
        return None
    if cfg.cplusplus and cfg.source_extension == "c":
        return None
    from .app import mcp_gateway
    if mcp_gateway.program() is None:
        return None

    if check := _CANCEL_CHECK.get():
        check()

    out: list[CompileResult | None] = [None] * len(sources)
    eligible: list[tuple[int, str]] = []
    for idx, source in enumerate(sources):
        if not trusted:
            try:
                if context_header.startswith(DONOR_UNIT_HEADER):
                    check_source(context_header + source, max_bytes=MAX_DONOR_UNIT_BYTES)
                else:
                    check_source(source)
            except SourceRejected as e:
                out[idx] = CompileResult(False, None, f"rejected: {e}")
                continue
        eligible.append((idx, source))

    if len(eligible) < 2:
        return None

    from . import candidate_runner, direct_gcc
    ext = cfg.source_extension
    name = f"func.{ext}"
    intrinsics = importlib.import_module(cfg.intrinsics).header() if cfg.intrinsics else ""
    timeout_s = min(cfg.timeout, limits.compiler_time_limit())
    timeout_ms = max(1, int(timeout_s * 1000))

    session = compile_sessions.current() if cfg.identity is not None else None
    prepared = session.prepare(cfg, context_header) if session else None
    with nullcontext(prepared) if prepared is not None else _workspace("decompnet-batch-") as tmp:
        batch_dir = Path(tmp)
        shared_inc = batch_dir / "include"
        if prepared is None:
            shared_inc.mkdir()
            for d in cfg.include_dirs:
                shutil.copytree(d, shared_inc, dirs_exist_ok=True)
            for header in shared_inc.rglob("*"):
                if header.is_file() and header.suffix.lower() in (".h", ".hpp", ".hxx", ".inc", ".inl"):
                    data = header.read_bytes()
                    if b"\r\n" in data:
                        header.write_bytes(data.replace(b"\r\n", b"\n"))
            (shared_inc / "context.h").write_text(context_header, encoding="utf-8", newline="\n")

        jobs: list[candidate_runner.CandidateJob] = []
        work_dirs: list[tuple[int, str, Path, str]] = []
        for idx, source in eligible:
            work_i = batch_dir / f"c{idx}"
            work_i.mkdir()
            root_i = _root(cfg, work_i)
            if mode == "bwrap":
                shutil.copytree(shared_inc, work_i / "include")
                inc_root = f"{root_i}/include"
            else:
                inc_root = str(shared_inc)
            subst = {"{src}": f"{root_i}/{name}", "{obj}": f"{root_i}/func.o", "{include}": inc_root}
            argv_i = [subst.get(a, a) for a in cfg.cmd]
            argv_i = [a.replace("{include}", subst["{include}"]) for a in argv_i]
            # A gcc's own steps beat a batch of drivers; agbcc's batch keeps its shell command, run several at once
            if Path(argv_i[0]).name == "gcc" and direct_gcc.plan(argv_i, root_i, mode):
                return None
            wrapped = _wrap(cfg, work_i, argv_i)
            src_content = cfg.prelude + intrinsics + f'#include "context.h"\n#line 1 "{name}"\n' + source + "\n"
            jobs.append(
                candidate_runner.CandidateJob(
                    id=str(idx),
                    argv=wrapped,
                    cwd=str(work_i),
                    source_file=candidate_runner.SourceFile(path=str(work_i / name), content=src_content),
                    timeout_ms=timeout_ms,
                    env={**_private_tmp(cfg, work_i), CALLER_TIMEOUT: str(timeout_s)},
                )
            )
            work_dirs.append((idx, source, work_i, root_i))

        if check := _CANCEL_CHECK.get():
            check()
        compile_timing.add("requests", len(sources))
        with _slot():
            compile_timing.add("invocations", len(jobs))
            compile_timing.add(compile_timing.run_origin(), len(jobs))
            with span("compile_execute"), compile_timing.phase("execute"):
                raw_results = candidate_runner.run_batch(jobs, max_concurrency=max_concurrency, use_rust=True)
        if check := _CANCEL_CHECK.get():
            check()

        from .inline_helpers import check as check_inline_helpers
        for (idx, source, work_i, root_i), res in zip(work_dirs, raw_results, strict=True):
            if res.error is not None:
                out[idx] = None
                continue
            if res.timed_out:
                out[idx] = CompileResult(False, None, f"compiler timed out after {cfg.timeout}s")
                continue
            log = (res.stdout + res.stderr).replace(root_i + "/", "")
            obj = work_i / "func.o"
            if res.exit_code != 0 or not obj.exists():
                out[idx] = CompileResult(False, None, log[-4000:] or f"compiler exited with {res.exit_code}")
                continue
            obj_bytes = obj.read_bytes()
            if reason := check_inline_helpers(source, obj_bytes):
                out[idx] = CompileResult(False, None, reason)
            else:
                out[idx] = CompileResult(True, obj_bytes, log[-2000:], "c++" if ext == "cpp" else "c")
        return out


def preprocess_candidate(cfg: CompilerConfig, context_header: str, source: str) -> dict:
    """A candidate preprocessed exactly as the app's compile does it, for an agent who wants the `.i` to run cc1's dumps on.

    The same func.c the compile writes (prelude, intrinsics, `context.h` with the project's header, `#line`) goes
    through the same driver command with `-c` turned into `-E`, so the includes, defines and predefined macros are
    the compile's. Running the bundled classic `cpp`/`cccp` by hand instead aborts (SIGABRT, exit 134) on any file:
    GCC 2.7.2's own built-in list of predefined macros (CPP_PREDEFINES, a MIPS config run together as
    `-Amachine(mips)-Dunix`) is malformed, and only the driver's `-undef` (with its own -D/-A list) skips it.
    Returns {"text": the preprocessed C, "cc1": the cc1 command line to run on it, with `IN.i` and `OUT.s` to fill in,
    "log"} or {"error": ...}. Nothing is judged or recorded."""
    argv = list(cfg.cmd)
    if '-c' not in argv or cfg.wsl or cfg.linux_vm or _sandbox_mode(cfg) != 'none':
        return {'error': "this compiler's command isn't a plain native GCC-style driver (-c), so there is no cpp/cc1 pair to show"}
    with _workspace('decompnet-pre-') as tmp:
        work = Path(tmp)
        (work / 'include').mkdir()
        for d in cfg.include_dirs:
            shutil.copytree(d, work / 'include', dirs_exist_ok=True)
        (work / 'include' / 'context.h').write_text(context_header, encoding='utf-8', newline='\n')
        name = 'func.' + cfg.source_extension
        intrinsics = importlib.import_module(cfg.intrinsics).header() if cfg.intrinsics else ''
        (work / name).write_text(cfg.prelude + intrinsics + f'#include "context.h"\n#line 1 "{name}"\n' + source + '\n',
                                 encoding='utf-8', newline='\n')
        root = str(work)
        values = {'{src}': f'{root}/{name}', '{obj}': f'{root}/func.i', '{include}': f'{root}/include'}
        argv = [values.get(a, a.replace('{include}', values['{include}'])) for a in argv]

        def swapped(flag, *more, obj='func.i'):
            words = [flag if a == '-c' else a.replace(values['{obj}'], f'{root}/{obj}') for a in argv]
            return words[:1] + list(more) + words[1:]
        try:
            with _slot():
                pre = _exec(cfg, work, swapped('-E'), cfg.timeout)
                # -v prints the driver's own cc1 line, with this compile's flags
                verbose = _exec(cfg, work, swapped('-S', '-v', obj='func.s'), cfg.timeout)
        except subprocess.TimeoutExpired:
            return {'error': f'compiler timed out after {cfg.timeout}s'}
        log = (pre.stdout + pre.stderr).replace(root + '/', '')
        out = work / 'func.i'
        if pre.returncode != 0 or not out.is_file():
            return {'error': 'the preprocessor failed:\n' + log[-3000:]}
        text = out.read_text(encoding='utf-8', errors='replace')
        tool = next((a[2:].rstrip('/') for a in argv if a.startswith('-B') and len(a) > 2), None)
        cc1 = None
        for line in (verbose.stderr or '').splitlines():
            if tool and line.startswith(' ' + tool + '/'):
                words = line.strip().replace(tool, '\0').split(' ')
                words = [w.replace('\0', tool) for w in words]
                if Path(words[0]).name in ('cc1', 'cc1plus'):
                    # The temporary input and output become the caller's: the driver's name for them is gone with it.
                    words = [('IN.i' if re.search(r'/cc\w{6}\.i$', w) else w) for w in words]
                    if '-o' in words:
                        words[words.index('-o') + 1] = 'OUT.s'
                    cc1 = words
                    break
        return {'text': text, 'cc1': cc1, 'log': log[-2000:]}


def preprocess_donor_unit(cfg: CompilerConfig, source: str, *, include: tuple[str, ...] = ()) -> str | None:
    """Resolve the donor's conditional C before applying the normal source guards. `include`: the header folders of a
    library the user installed (a pinned toolchain pack, never submitted text), whose file may then include them."""
    if '-c' not in cfg.cmd or len(source.encode()) > MAX_DONOR_UNIT_BYTES:
        return None
    # Check the directives after the compiler's continuations and comment removal.
    directives = source.replace('??/', '\\').replace('??=', '#').replace('%:', '#')
    directives = re.sub(r'\\\r?\n', '', directives)
    directives = _COMMENTS_AND_STRINGS.sub(
        lambda match: ' ' + '\n' * match[0].count('\n') if match[0].startswith('/') else match[0], directives)
    if not include and re.search(r'(?im)^[ \t]*#[ \t]*(include(?:_next)?|import|embed|pragma)\b', directives):
        return None
    with _workspace('decompnet-donor-') as tmp:
        work = Path(tmp)
        (work / 'include').mkdir()
        for folder in include:
            shutil.copytree(folder, work / 'include', dirs_exist_ok=True)
        headers = [str(path.relative_to(work)) for path in sorted((work / 'include').rglob('*')) if path.is_file()]
        # Classic preprocessors can parse apostrophes in C++-style comments as
        # unterminated character constants even when the compile accepts those comments.
        # Keep strings and physical line numbers, including continued comment lines.
        tokens = re.compile(r'//(?:\\\r?\n|\?\?/\r?\n|[^\n])*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', re.S)
        text = tokens.sub(lambda match: re.sub(r'[^\r\n]', ' ', match[0])
                          if match[0].startswith('//') else match[0], source)
        filename = 'unit.' + cfg.source_extension
        (work / filename).write_text(text, encoding='utf-8')
        root = _root(cfg, work)
        values = {'{src}': root+'/'+filename, '{obj}': root+'/unit.i', '{include}': root+'/include'}
        argv = [values.get(arg, arg.replace('{include}', values['{include}'])) for arg in cfg.cmd]
        argv[argv.index('-c')] = '-E'
        try:
            with _slot():
                result = _exec(cfg, work, argv, cfg.timeout, **(
                    {'inputs':[filename, *headers], 'outputs':['unit.i'], 'stage':root}
                    if _sandbox_mode(cfg) in ('wsl', 'linux-vm') else {}))
        except subprocess.TimeoutExpired:
            return None
        if result.returncode:
            return None
        output = work / 'unit.i'
        if output.is_file():
            if output.stat().st_size > MAX_DONOR_UNIT_BYTES:
                return None
            return output.read_text(encoding='utf-8', errors='replace')
        return result.stdout if len(result.stdout.encode()) <= MAX_DONOR_UNIT_BYTES else None


def compile_assembly(cfg: CompilerConfig, prelude: str, source: str) -> CompileResult:
    """Preprocess supplied assembly with the pinned driver, then assemble it under the normal limits.

    References must already be flattened from authorized roots. No assembler file
    directives may read arbitrary files or inject a binary as purported source.
    This result never passes through the C match/promotion path.
    """
    text=prelude+'\n'+source
    try:
        check_source(text)
        if re.search(r'(?im)(?:^\s*#\s*include\b|\.(?:include|incbin)\b)',text):
            raise SourceRejected('Flatten includes from the selected source roots before assembly verification.')
    except SourceRejected as error:return CompileResult(False,None,'rejected: '+str(error))
    with _workspace('decompnet-assembly-') as tmp:
        work=Path(tmp);root=_root(cfg,work)
        (work/'input.c').write_text(text,encoding='utf-8',newline='\n')
        def argv(src,obj,preprocess=False):
            subst={'{src}':root+'/'+src,'{obj}':root+'/'+obj,'{include}':root}
            explicit=cfg.assembly_preprocess if preprocess else cfg.assembly_compile
            args=[a.replace('{include}',root) if a not in subst else subst[a] for a in explicit or cfg.cmd]
            if preprocess and not explicit:
                if Path(args[0]).name in ('sh','bash','cmd.exe') or '-c' not in args:raise SourceRejected('Assembly verification needs a compiler driver with a -c command.')
                args[args.index('-c')]='-E'
            return args
        try:
            for src,obj,pp in [('input.c','func.s',True),('func.s','func.o',False)]:
                if not pp and re.search(r'(?i)\.(?:include|incbin)\b',_COMMENTS_AND_STRINGS.sub(' ',(work/src).read_text())):
                    raise SourceRejected('Preprocessed assembly must not include files or binary data.')
                args=argv(src,obj,pp)
                with _slot(), compile_timing.phase('assembly_preprocess' if pp else 'assembly_execute'):
                    proc=_exec(cfg,work,args,cfg.timeout,**({'inputs':[src],'outputs':[obj],'stage':root} if _sandbox_mode(cfg) in ('wsl','linux-vm') else {}))
                log=(proc.stdout+proc.stderr).replace(root+'/','')
                # IDO writes -E output to stdout even with -o; GCC writes the file.
                if pp and proc.returncode==0 and not (work/obj).is_file() and proc.stdout:
                    if len(proc.stdout.encode())>16*1024*1024:return CompileResult(False,None,'Preprocessed assembly exceeds the verification limit.')
                    (work/obj).write_text(proc.stdout,encoding='utf-8',newline='\n')
                if proc.returncode or not (work/obj).is_file():return CompileResult(False,None,log or 'Compiler driver did not produce '+obj)
                if (work/obj).stat().st_size>16*1024*1024:return CompileResult(False,None,'Assembly output exceeds the verification limit.')
        except (subprocess.TimeoutExpired,SourceRejected) as error:return CompileResult(False,None,str(error))
        return CompileResult(True,(work/'func.o').read_bytes(),log,language='assembly')
