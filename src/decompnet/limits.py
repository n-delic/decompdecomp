"""Keep heavy tools from taking the user's computer down.

decompdecomp runs other people's tools on big inputs: project builds, decomp-toolkit's analysis, Ghidra. A runaway
one can eat all memory and swap until the system's out-of-memory killer takes the whole desktop session with it.
On Linux each heavy command runs in its own systemd scope with a memory cap and no swap, so only that command
is stopped.

How memory is capped, system by system (macOS has no systemd and no working RLIMIT_AS, so a watchdog reads the process table):
- a compiler: Linux, 2 GB of address space each (prlimit, `compiler.LIMITS`); macOS, 2 GB resident per process
  (`compiler_memory_limit`, DECOMP_COMPILER_MEMORY_MB); Windows, none.
- a project build: Linux, the whole build at `default_cap()` (its systemd scope); macOS, the whole build at
  `default_cap()` too, its processes' resident memory added up; Windows, none (a Job Object could cap it: ROADMAP).
Time limits are the same everywhere: a step past its limit is stopped with everything it started (`stop_group`).
"""

from __future__ import annotations

import os
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from functools import lru_cache


def _total_memory() -> int:
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (ValueError, OSError, AttributeError):
        return 8 << 30


def default_cap() -> int:
    """Half the machine's memory, between 2 and 8 GB."""
    return max(2 << 30, min(8 << 30, _total_memory() // 2))


@lru_cache(maxsize=1)
def _systemd_run() -> str | None:
    exe = shutil.which("systemd-run")
    if not exe or not os.environ.get("XDG_RUNTIME_DIR"):
        return None
    try:  # the user manager has to be reachable (not the case in some containers or SSH sessions)
        ok = subprocess.run([exe, "--user", "--scope", "--quiet", "-p", "MemoryMax=64M", "--", "true"],
                            capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    return exe if ok else None


def capped(argv: list[str], memory: int | None = None, stop_all: bool = True) -> list[str]:
    """`argv`, wrapped so it's stopped when it uses more than `memory` bytes (default: default_cap()). Over the cap
    the kernel kills the command's biggest process, and systemd then stops the rest of it; with `stop_all` False the
    rest carries on without that process, for a tool that copes: Ghidra's analysis of a 6 MB game ran one decompiler
    process up to 6 GB, and when the kernel killed it at the cap systemd stopped Ghidra too, which then said nothing
    about why. Ghidra starts another decompiler for the next function."""
    exe = _systemd_run()
    if exe is None:
        return list(argv)
    mb = (memory or default_cap()) >> 20
    keep = [] if stop_all else ["-p", "OOMPolicy=continue"]
    return [exe, "--user", "--scope", "--quiet", "-p", f"MemoryMax={mb}M", "-p", "MemorySwapMax=0", *keep, "--", *argv]


def no_core_dumps() -> None:
    """No core dumps from this process or anything it starts: a compiler run through wibo aborts on a Windows
    function wibo doesn't have, and a period compiler can crash on odd C, so the desktop's crash reporter put up a
    dialog for each one an agent's attempt hit. Children inherit the limit, and systemd-coredump honours it."""
    try:
        import resource
    except ImportError:  # Windows: no core dumps to stop
        return
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, resource.getrlimit(resource.RLIMIT_CORE)[1]))
    except (ValueError, OSError):
        pass


def raise_open_file_limit(target: int = 8192) -> int | None:
    """Raise this process's soft limit only; desktop launchers can start macOS at 256.

    Children inherit it. Never lower an existing limit or change the hard limit, and
    tolerate hosts that do not permit the increase (Windows has no resource module).
    """
    try:
        import resource
    except ImportError:
        return None
    try:
        soft,hard=resource.getrlimit(resource.RLIMIT_NOFILE)
        if soft==resource.RLIM_INFINITY or soft>=target:return soft
        desired=target if hard==resource.RLIM_INFINITY else min(target,hard)
        if desired>soft:
            resource.setrlimit(resource.RLIMIT_NOFILE,(desired,hard))
        return resource.getrlimit(resource.RLIMIT_NOFILE)[0]
    except (ValueError,OSError):
        return None


def killed_for_memory(returncode: int) -> bool:
    return returncode in (137, -9)



COMPILER_MEMORY_MB = 2048  # a compiler's resident memory on macOS, as prlimit's 2 GB address space on Linux
WATCH_SECONDS = 0.25  # how often the macOS watchdog reads the processes' memory
STOP_GRACE_SECONDS = 2  # how long a stopped tool may take to end after being asked, before it's killed


def compiler_memory_limit() -> int:
    """A compiler process's resident memory limit on macOS (Linux's is prlimit's, `compiler.LIMITS`), in bytes;
    DECOMP_COMPILER_MEMORY_MB, set before the app starts, changes it."""
    try:
        mb = int(os.environ.get("DECOMP_COMPILER_MEMORY_MB", str(COMPILER_MEMORY_MB)))
        if mb < 16:
            raise ValueError
    except ValueError:
        mb = COMPILER_MEMORY_MB
    return mb << 20


# Concurrent compilers must not each spawn a system-wide ps every quarter second.
# Keep the same per-tree enforcement, sharing only a very recent OS observation.
_MEMORY_SNAPSHOT_LOCK = threading.Lock()
_MEMORY_SNAPSHOT = None
MEMORY_SNAPSHOT_SECONDS = 0.1


def _ps_rows() -> list[tuple[int, int, int]] | None:
    """(pid, parent, resident bytes) of every process, from ps; None when it can't be run."""
    try:
        result = subprocess.run(['/bin/ps', '-axo', 'pid=,ppid=,rss='], capture_output=True,
                                text=True, timeout=2, check=True)
    except (OSError, subprocess.SubprocessError):
        return None
    rows = []
    for line in result.stdout.splitlines():
        try:
            pid, parent, rss = map(int, line.split())
        except ValueError:
            continue
        rows.append((pid, parent, rss * 1024))
    return rows


@lru_cache(maxsize=1)
def _libproc():
    """macOS's process library, or None where it can't be loaded."""
    import ctypes
    try:
        lib = ctypes.CDLL('/usr/lib/libproc.dylib', use_errno=True)
        lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    except (OSError, AttributeError):
        return None
    return lib


# <sys/proc_info.h>: proc_taskallinfo is a proc_bsdinfo (136 bytes, pbi_ppid at 16) and a proc_taskinfo (96 bytes,
# pti_resident_size at 8).
_PROC_PIDTASKALLINFO, _TASKALLINFO_BYTES, _PPID_AT, _RSS_AT = 2, 232, 16, 144


def _libproc_rows() -> list[tuple[int, int, int]] | None:
    """What `_ps_rows` says, asked of macOS itself: starting ps for each look was about a sixth of the processes an
    Autopilot worker started, and took ten times as long. Only processes this user may inspect are listed, which a
    compiler the app started always is."""
    import ctypes
    lib = _libproc()
    if lib is None:
        return None
    count = lib.proc_listallpids(None, 0)
    if count <= 0:
        return None
    pids = (ctypes.c_int * (count + 256))()  # room for processes started since the count
    count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
    if count <= 0:
        return None
    info = ctypes.create_string_buffer(_TASKALLINFO_BYTES)
    rows = []
    for pid in pids[:count]:
        if lib.proc_pidinfo(pid, _PROC_PIDTASKALLINFO, 0, info, _TASKALLINFO_BYTES) == _TASKALLINFO_BYTES:
            rows.append((pid, struct.unpack_from('=I', info, _PPID_AT)[0], struct.unpack_from('=Q', info, _RSS_AT)[0]))
    return rows or None


def _process_memory_snapshot():
    global _MEMORY_SNAPSHOT
    with _MEMORY_SNAPSHOT_LOCK:
        now = time.monotonic()
        identity = (os.getpid(), subprocess.run)
        if _MEMORY_SNAPSHOT is not None:
            started, owner, children, sizes = _MEMORY_SNAPSHOT
            if owner == identity and 0 <= now-started < MEMORY_SNAPSHOT_SECONDS:
                return children, sizes
        rows = _libproc_rows() if sys.platform == 'darwin' else None
        if rows is None:
            rows = _ps_rows()
        if rows is None:
            # Share failed attempts briefly too; queued watchdogs must not each
            # wait through another two-second ps timeout. Never return old RSS.
            _MEMORY_SNAPSHOT = (time.monotonic(), identity, {}, {})
            return {}, {}
        children, sizes = {}, {}
        for pid, parent, rss in rows:
            children.setdefault(parent, []).append(pid)
            sizes[pid] = rss
        # Age from the start of sampling: a slow ps must never extend freshness.
        _MEMORY_SNAPSHOT = (now, identity, children, sizes)
        return children, sizes


def _process_memory_tree(root_pid: int) -> list[tuple[int, int]]:
    """Resident sizes of this tree, from a bounded shared macOS process snapshot."""
    children, sizes = _process_memory_snapshot()
    pending, seen = [root_pid], set()
    while pending:
        pid = pending.pop()
        if pid in seen:
            continue
        seen.add(pid)
        pending.extend(children.get(pid, ()))
    return [(pid, sizes[pid]) for pid in seen if pid in sizes]


def compiler_time_limit() -> float:
    """The longest any compile may take, whatever its caller asked, DECOMP_COMPILER_TIMEOUT_SECONDS: a compiler that
    never finished on an agent's code held one of the few compiler slots for good. Includes compiler subprocesses
    that never finish."""
    try:
        seconds = float(os.environ.get("DECOMP_COMPILER_TIMEOUT_SECONDS", "300"))
        return seconds if 0 < seconds < float("inf") else 300
    except ValueError:
        return 300


def _session_of(pid: int) -> int | None:
    try:
        return os.getsid(pid)
    except OSError:  # gone, or not ours to ask about
        return None


def _session_tree(root_pid: int) -> list[tuple[int, int]]:
    """(pid, resident bytes) of every process a tool started with `start_new_session` (its pid is its session's) has
    running: those under it, and those whose parent has gone (a build step that ended while a compiler it started
    still held its output) but that are still in its session. The session is read with getsid, not ps: macOS's
    `ps -o sess` prints 0 for every process, so a compiler in its own process group, its parent gone, was missed.
    Reads the shared snapshot (`_process_memory_snapshot`), so concurrent watchdogs don't each run ps."""
    children, sizes = _process_memory_snapshot()
    under, todo = set(), [root_pid]
    while todo:
        pid = todo.pop()
        if pid not in under:
            under.add(pid)
            todo.extend(children.get(pid, ()))
    return [(pid, rss) for pid, rss in sizes.items() if pid in under or _session_of(pid) == root_pid]


def attach_job(proc: subprocess.Popen) -> None:
    """Windows: put a tool in a Job Object of its own, so everything it starts can be stopped with it, even after
    the tool itself has ended (taskkill /T finds nothing under a process that's gone, and a project build whose step
    exited while a compiler it started kept the output open ran on: #228). Elsewhere the tool's session does this."""
    if os.name != "nt":
        return
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = ctypes.c_void_p
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    kernel.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    kernel.AssignProcessToJobObject.restype = ctypes.c_int
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        return
    if not kernel.AssignProcessToJobObject(job, int(proc._handle)):
        kernel.CloseHandle(job)
        return
    proc._decomp_job = job


def release_job(proc: subprocess.Popen) -> None:
    """Close a finished tool's Job Object, leaving alone what's in it (the job doesn't kill on close)."""
    if os.name == "nt" and (job := getattr(proc, "_decomp_job", None)):
        import ctypes

        ctypes.WinDLL("kernel32", use_last_error=True).CloseHandle(ctypes.c_void_p(job))
        proc._decomp_job = None


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def stop_group(proc: subprocess.Popen, remembered: set[int] | None = None) -> None:
    """Stop a tool started with `start_new_session` (`attach_job` on Windows) and everything it started: every
    process still in its session, and the process groups they're in, since ninja puts each command in a group of its
    own. `remembered`: processes seen in the tree before; each is checked to still be in the session first, so a
    number the system has since given to another process is left alone. Costs nothing when there's nothing left."""
    if os.name == "nt":
        if job := getattr(proc, "_decomp_job", None):
            import ctypes

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
            kernel.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel.TerminateJobObject(job, 1)
            kernel.CloseHandle(job)
            proc._decomp_job = None
            return
        from .hostenv import stop_process_tree

        stop_process_tree(proc)
        return
    candidates = {*(remembered or ()), *(pid for pid, _ in _session_tree(proc.pid))}
    if proc.poll() is None:
        candidates.add(proc.pid)
    pids = {pid for pid in candidates if pid != os.getpid() and _session_of(pid) == proc.pid}
    if not pids:
        return
    own_group = os.getpgrp()
    groups = set()
    for pid in pids:
        try:
            groups.add(os.getpgid(pid))
        except OSError:
            pass
    groups.discard(own_group)

    def signal_all(sig: int) -> None:
        for group in groups:
            try:
                os.killpg(group, sig)
            except OSError:  # gone, or (Intel macOS) PermissionError: the processes are signalled one by one below
                pass
        for pid in pids:
            try:
                os.kill(pid, sig)
            except OSError:
                pass

    # (the tool itself is our child: until it's reaped it's a zombie, which kill(pid, 0) still finds)
    def running() -> bool:
        return any(proc.poll() is None if pid == proc.pid else _alive(pid) for pid in pids)

    signal_all(signal.SIGTERM)
    deadline = time.monotonic() + STOP_GRACE_SECONDS
    while time.monotonic() < deadline and running():
        time.sleep(0.05)
    if running():  # (what ignored being asked: a compiler that ignores SIGTERM outlived its build)
        signal_all(signal.SIGKILL)


class _Monitor:
    """One thread watching every running compiler. A thread of their own per compiler process cost a deep pass a
    tenth of its processor: each compile starts three (preprocessor, cc1, assembler), hundreds a second."""

    def __init__(self):
        self.watches: set = set()
        self.lock = threading.Lock()
        self.wake = threading.Condition(self.lock)
        self.thread: threading.Thread | None = None

    def add(self, watch) -> None:
        with self.lock:
            self.watches.add(watch)
            if self.thread is None or not self.thread.is_alive():
                self.thread = threading.Thread(target=self.run, name="compiler-memory-watchdog", daemon=True)
                self.thread.start()
            self.wake.notify()

    def remove(self, watch) -> None:
        with self.lock:
            self.watches.discard(watch)

    def run(self) -> None:
        while True:
            with self.lock:
                while not self.watches:
                    self.wake.wait()
            time.sleep(WATCH_SECONDS)
            with self.lock:
                due = [w for w in self.watches if time.monotonic() - w._started >= WATCH_SECONDS]
            for watch in due:
                try:
                    ended = watch._check()
                except Exception:  # (one process's look failing must not end everyone's watch)
                    import logging
                    logging.getLogger('decompdecomp').exception('Compiler watchdog check failed')
                    ended = False
                if ended:
                    self.remove(watch)


_MONITOR = _Monitor()


class CompilerMemoryWatchdog:
    """Stop a compiler, or a whole build, that uses more memory than its limit on macOS, as Linux's prlimit and
    systemd scopes do there (see the module's docstring), or that runs past `timeout` on any system. `whole_tree`:
    the limit is for all its processes together, as a build's systemd scope is; otherwise for each process. Without a
    timeout it isn't started outside macOS: nothing to do, and Windows has no `ps`. The processes it saw are kept in
    `seen`, for `stop_group`."""

    def __init__(self, proc: subprocess.Popen, limit: int | None = None, timeout: float | None = None,
                 whole_tree: bool = False):
        self.proc = proc
        self.limit = limit if limit is not None else compiler_memory_limit()
        self.whole_tree = whole_tree
        self.exceeded = False
        self.timed_out = False
        self.timeout = timeout
        self.seen: set[int] = set()
        self._lock = threading.Lock()  # held while the monitor checks or stops this process
        self._done = False
        self._started = 0.0
        self._watched = False

    def __enter__(self):
        if sys.platform == "darwin" or self.timeout is not None:
            self._started = time.monotonic()
            self._watched = True
            _MONITOR.add(self)
        return self

    def _check(self) -> bool:
        """One look, from the shared monitor: True when this watch has ended (stopped or finished)."""
        with self._lock:
            if self._done:
                return True
            self.timed_out = self.timeout is not None and time.monotonic() - self._started >= self.timeout
            self.exceeded = self._over_limit()
            if self.timed_out or self.exceeded:
                self._stop_tree()
                self._done = True
            return self._done

    def _over_limit(self) -> bool:
        if sys.platform != "darwin":
            return False
        tree = _session_tree(self.proc.pid) if self.whole_tree else _process_memory_tree(self.proc.pid)
        self.seen.update(pid for pid, _ in tree)
        sizes = [rss for _, rss in tree]
        return (sum(sizes) if self.whole_tree else max(sizes, default=0)) > self.limit

    def _stop_tree(self) -> None:
        if self.whole_tree:
            # A build: what's in its session or job too, ninja's commands in their own groups and steps whose
            # parent has gone (#228's review).
            stop_group(self.proc, self.seen)
            return
        try:
            if os.name == 'nt':
                from .hostenv import stop_process_tree
                stop_process_tree(self.proc)
            else:
                os.killpg(self.proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        except OSError as error:
            # A denied group signal must not strand a silent build in
            # its stdout reader. Stop the owned child without closing
            # pipes here; the caller still owns output and cleanup.
            import logging
            logging.getLogger('decompdecomp').warning(
                'Compiler watchdog group stop failed pid=%d errno=%s; timed_out=%s memory_limit=%s',
                self.proc.pid, error.errno, self.timed_out, self.exceeded)
            from .hostenv import stop_process_tree
            try:stop_process_tree(self.proc)
            except OSError as fallback:
                logging.getLogger('decompdecomp').warning(
                    'Compiler watchdog child stop failed pid=%d errno=%s', self.proc.pid, fallback.errno)

    def __exit__(self, *_):
        if self._watched:
            with self._lock:  # (waits for a stop the monitor is making, as joining the watch's thread did)
                self._done = True
            _MONITOR.remove(self)

    def message(self) -> str:
        mb = self.limit >> 20
        if self.whole_tree:
            return (f"stopped: the build used more than {mb} MiB of memory in all (half this computer's, as on Linux), "
                    "so it was stopped before it could slow down or freeze your computer")
        return (f"Compiler or build process exceeded the {mb} MiB memory limit and was stopped. Reduce concurrency or "
                "increase DECOMP_COMPILER_MEMORY_MB before starting decompdecomp.")
