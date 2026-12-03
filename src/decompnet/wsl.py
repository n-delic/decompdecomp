"""Running the Linux-only period compilers on Windows, through WSL 2.

KMC GCC (N64) and EE-GCC (PS2) exist only as Linux programs. On Windows they're
installed like any toolchain (downloaded and checked on the Windows side, under the user's toolchain folder) and run
inside WSL 2, from cached copies on its Linux filesystem. WSL 1 can't run them: their compilers are 32-bit.

Commands go to WSL as a small shell script in the compile's own folder, so nothing in them depends on how wsl.exe
splits a Windows command line.
"""

from __future__ import annotations

import functools
import hashlib
import logging
import os
import posixpath
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path, PureWindowsPath

INSTALL = "In PowerShell as administrator: wsl --install (then restart Windows and open Ubuntu once to finish)"
_lock = threading.Lock()
_status: tuple[bool, str, float] | None = None
_mount: str | None = None
log = logging.getLogger("decompdecomp")
_tools_lock = threading.Lock()
_prepared_tools: set[str] = set()


@functools.cache
def _cache_directory() -> str:
    code, home = _run(["-e", "printenv", "HOME"], 30)
    home = home.strip()
    if code or not home.startswith("/") or "\n" in home:
        # Some WSL distributions don't export HOME to commands started with `wsl -e`. The default user's passwd
        # entry still gives us a persistent place for the compiler cache.
        code, entry = _run(["-e", "sh", "-c", 'getent passwd "$(id -u)"'], 30)
        fields = entry.strip().split(":") if not code else []
        home = fields[5] if len(fields) > 5 else ""
    if not home.startswith("/") or "\n" in home:
        raise OSError("WSL couldn't find its home directory for the compiler cache")
    # WSL may stop between compiles. /tmp can be cleared at its next start while this Windows process lives on.
    return home.rstrip("/") + "/.cache/decompnet/toolchains"


def wanted() -> bool:
    """Whether Linux-only toolchains go through WSL here (Windows; DECOMP_WSL points tests at a stand-in)."""
    return sys.platform == "win32" or bool(os.environ.get("DECOMP_WSL"))


def exe() -> str | None:
    """Where wsl.exe is (DECOMP_WSL can name a stand-in), or None."""
    if os.environ.get("DECOMP_WSL"):
        return os.environ["DECOMP_WSL"]
    found = shutil.which("wsl")
    if found:
        return found
    system = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "wsl.exe"
    return str(system) if system.exists() else None


def _text(raw: bytes) -> str:
    """wsl.exe's own messages are UTF-16; what the Linux side prints is UTF-8."""
    if b"\x00" in raw[:200]:
        return raw.decode("utf-16-le", errors="replace").replace("\x00", "")
    return raw.decode("utf-8", errors="replace")


def _run(args: list[str], timeout: float) -> tuple[int, str]:
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    res = subprocess.run([exe() or "wsl", *args], capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                         creationflags=flags)
    return res.returncode, (_text(res.stdout) + _text(res.stderr)).strip()


def status() -> tuple[bool, str]:
    """(usable, why not): WSL 2 with a Linux distribution that starts. A yes is kept; a no is checked again after a
    minute (the user may be installing WSL right now)."""
    global _status
    with _lock:
        if _status is not None and (_status[0] or time.time() - _status[2] < 60):
            return _status[0], _status[1]
        ok, why = _check()
        _status = (ok, why, time.time())
        return ok, why


def _check() -> tuple[bool, str]:
    if not exe():
        return False, f"WSL isn't installed. {INSTALL}."
    try:
        code, out = _run(["-e", "uname", "-r"], timeout=120)  # the first call starts the WSL machine
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, f"WSL didn't start ({e}). {INSTALL}."
    if code != 0:
        return False, f"WSL has no working Linux distribution yet ({out[-200:] or code}). {INSTALL}."
    if "microsoft" in out.lower() and "wsl2" not in out.lower() and "standard" not in out.lower():
        return False, ("WSL 1 can't run these 32-bit compilers: switch to WSL 2 (PowerShell: "
                       "wsl --set-default-version 2, then wsl --set-version <distribution> 2).")
    return True, ""


def path(p: str | Path) -> str:
    """A Windows path as WSL sees it (C:\\Users\\me -> /mnt/c/Users/me). Unchanged off Windows."""
    if sys.platform != "win32":
        return str(p)
    unc = PureWindowsPath(str(p))
    if unc.drive.lower().startswith(("\\\\wsl$\\", "\\\\wsl.localhost\\")):
        # WSL's own files as Windows reaches them (\\wsl$\Debian\dev\shm\x): /dev/shm/x in WSL
        return "/" + "/".join(unc.parts[1:])
    win = PureWindowsPath(os.path.abspath(str(p)))
    drive = win.drive.rstrip(":").lower()
    if not drive or len(drive) != 1:
        raise ValueError(f"{p} isn't on a drive letter WSL can reach")
    rest = "/".join(win.parts[1:])
    return f"{mount()}{drive}/{rest}".rstrip("/")


def mount() -> str:
    """Where WSL mounts Windows drives: /mnt/ unless the distribution's wsl.conf says otherwise."""
    global _mount
    if _mount is None:
        _mount = "/mnt/"
        try:
            code, out = _run(["-e", "wslpath", "-u", "C:\\"], timeout=60)
            if code == 0 and out.strip().endswith("/c/"):
                _mount = out.strip()[:-2]
        except (OSError, subprocess.TimeoutExpired):
            pass
    return _mount


def _stage_probe() -> str:
    """The shell that picks run(stage=...)'s folder: /dev/shm when it's a tmpfs mount (not a folder on the virtual
    disk) that can be written, gives 32-bit inode numbers and has the room compiles need (compiler.ROOM_NEEDED); else
    /tmp. Either way it says the room /dev/shm has, for the log. inode64 is matched as a whole mount option, not as
    part of another one."""
    from .compiler import ROOM_NEEDED

    return ("echo \"distro ${WSL_DISTRO_NAME:-}\"; "
            "free=$(df -Pk /dev/shm 2>/dev/null | awk 'NR==2 {print $4}'); echo \"shm ${free:-none} KB free\"; "
            "if [ -d /dev/shm ] && [ -w /dev/shm ] && grep -q ' /dev/shm tmpfs ' /proc/mounts "
            "&& ! grep -Eq ' /dev/shm tmpfs ([^ ]*,)?inode64([, ]|$)' /proc/mounts "
            f"&& [ \"${{free:-0}}\" -ge {ROOM_NEEDED // 1024} ] 2>/dev/null; then echo /dev/shm; else echo /tmp; fi")


STAGE_RETRY_SECONDS = 60  # a probe WSL didn't answer (it was starting) is asked again after this, as status() does
_stage_lock = threading.Lock()
_stage: tuple[str, bool, float] | None = None  # (root, answered, when)
_distro = ""  # the distribution WSL runs compiles in, as its probe said (windows_shm)


def _stage_root() -> str:
    """Where run(stage=...) folders go inside WSL: /dev/shm, which is memory, when the distribution has a tmpfs
    there, else /tmp. WSL's /tmp is on its virtual disk, a file on the Windows drive, so each compile there was a
    write to the SSD. Not a /dev/shm mounted with inode64: the old 32-bit compilers stage because their inode numbers
    are 32 bits (run), and inode64 gives tmpfs files numbers past that.

    Asked once per run, under a lock (compiles run on several threads at once). An answer is kept; no answer (WSL
    still starting, a timeout) is /tmp for STAGE_RETRY_SECONDS, then asked again. The answer is looked for among the
    lines, not as the last one: _run adds wsl.exe's own warnings (a proxy, .wslconfig) after the command's output."""
    global _stage, _distro
    with _stage_lock:
        if _stage is not None and (_stage[1] or time.monotonic() - _stage[2] < STAGE_RETRY_SECONDS):
            return _stage[0]
        try:
            code, out = _run(["-e", "sh", "-c", _stage_probe()], 60)
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("WSL compiles stage in /tmp, on WSL's virtual disk: WSL didn't say whether /dev/shm can take "
                        "them (%s)", e)
            _stage = ("/tmp", False, time.monotonic())
            return "/tmp"
        lines = [line.strip() for line in out.splitlines()] if not code else []
        answered = "/dev/shm" in lines or "/tmp" in lines
        root = "/dev/shm" if "/dev/shm" in lines else "/tmp"
        room = next((line for line in lines if line.startswith("shm ")), "shm: no answer")
        _distro = next((line[len("distro "):].strip() for line in lines if line.startswith("distro ")), "")
        if root == "/tmp":
            log.warning("WSL compiles stage in /tmp, on WSL's virtual disk: its /dev/shm can't take them (%s)", room)
        else:
            log.info("WSL compiles stage in /dev/shm (%s)", room)
        _stage = (root, answered, time.monotonic())
        return root


def windows_shm() -> str | None:
    """WSL's /dev/shm as Windows reaches it (\\\\wsl$\\<distribution>\\dev\\shm), for a WSL compile's work folder
    when the user chose none: without it that folder (the source, a copy of the project's headers) went to Windows'
    TEMP, on the SSD, for every compile, before WSL copied it in. None off Windows, or when WSL's /dev/shm can't take
    compiles (_stage_root) or Windows can't reach it."""
    if sys.platform != "win32" or _stage_root() != "/dev/shm" or not _distro:
        return None
    for host in ("wsl.localhost", "wsl$"):  # (wsl.localhost from Windows 11; wsl$ everywhere)
        unc = f"\\\\{host}\\{_distro}\\dev\\shm"
        try:
            if os.path.isdir(unc):
                return unc
        except OSError:
            continue
    return None


def _forget_stage_root() -> None:
    """For tests: ask WSL again."""
    global _stage
    with _stage_lock:
        _stage = None


_seen_lock = threading.Lock()
_seen: dict[str, tuple[bool, float]] = {}  # Windows folder -> (WSL sees it, when asked)


def sees(folder: str) -> bool:
    """Whether WSL can reach `folder` (its /mnt/<drive> path): a RAM disk made after WSL started, or one WSL doesn't
    mount, isn't there for it, and every WSL compile in it would fail as C that doesn't compile. Asked once per
    folder; a no is asked again after STAGE_RETRY_SECONDS (the drive may be mounted since)."""
    with _seen_lock:
        known = _seen.get(folder)
        if known is not None and (known[0] or time.monotonic() - known[1] < STAGE_RETRY_SECONDS):
            return known[0]
        try:
            code, _ = _run(["-e", "test", "-d", path(folder)], 60)
            yes = code == 0
        except (OSError, subprocess.SubprocessError):
            yes = False
        _seen[folder] = (yes, time.monotonic())
        return yes


def seen(folder: str) -> bool | None:
    """What sees() last found for `folder`, without asking WSL (None: not asked yet). For Settings' status."""
    with _seen_lock:
        known = _seen.get(folder)
    return None if known is None else known[0]


def _forget_seen() -> None:
    """For tests: ask WSL again."""
    with _seen_lock:
        _seen.clear()


def stage_dir() -> str:
    """A new folder in WSL's own file system, for run(stage=...)."""
    return f"{_stage_root()}/decompnet-{secrets.token_hex(8)}"


def prepare_tools(directories: tuple[Path, ...]) -> tuple[str, ...]:
    """Keep a Linux-side copy of the pinned compiler and its dependencies, keyed by their install manifests.

    EE-GCC's 32-bit access() cannot find its compiler passes on a Windows drive, even when the source is staged
    in Linux. Copying the toolchain too fixes that. The complete tree is published by rename, so parallel starts
    never see half a compiler; a fresh install gets a fresh cache without modifying another app's copy.
    """
    digest = hashlib.sha256(b"tool-cache-v1")
    for directory in directories:
        digest.update(str(directory.resolve()).encode("utf-8"))
        digest.update((directory / ".decompnet-toolchain.json").read_bytes())
    cache = f"{_cache_directory()}/{digest.hexdigest()[:24]}"
    result = tuple(f"{cache}/{directory.name}" for directory in directories)
    q = shlex.quote
    with _tools_lock:
        if cache in _prepared_tools:
            return result
        lines = [f"mkdir -p {q(_cache_directory())} || exit 1", f"if [ ! -f {q(cache + '/.ready')} ]; then",
                 f"  stage=$(mktemp -d {q(cache + '.XXXXXX')}) || exit 1",
                 "  trap 'rm -rf \"$stage\"' EXIT"]
        lines += [f'  cp -R {q(path(directory))} "$stage"/{q(directory.name)} || exit 1' for directory in directories]
        lines += ['  touch "$stage/.ready" || exit 1',
                  f'  mv -T "$stage" {q(cache)} 2>/dev/null || [ -f {q(cache + "/.ready")} ] || exit 1', "fi"]
        from .compiler import use_work_dir

        # (the compiler's copy runs from here once: the system's temp folder, not a small compile RAM disk)
        with use_work_dir(None), tempfile.TemporaryDirectory(prefix="decomp-wsl-tools-") as work:
            copied = run(["sh", "-c", "\n".join(lines)], Path(work), 120)
        if copied.returncode:
            raise OSError(f"WSL couldn't copy the compiler to its Linux filesystem: {copied.stderr[-400:]}")
        _prepared_tools.add(cache)
    return result


def run(argv: list[str], cwd: Path, timeout: float, *, outputs: list[str] | None = None,
        inputs: list[str] | None = None, stage: str | None = None, check_cancel=None) -> subprocess.CompletedProcess:
    """Run `argv` (WSL paths) inside WSL in `cwd` (a Windows folder). The command travels as a small script in the
    temp folder, so nothing depends on how wsl.exe splits a Windows command line.

    With `outputs`, it runs in `stage` (a folder in WSL's own file system, a new one by default) instead: `inputs`
    (paths relative to `cwd`, all of it by default) are copied in first and `outputs` copied back after. The old
    32-bit compilers need that: a Windows drive's file IDs don't fit in their inode numbers, so every file they look
    up there fails with "Value too large for defined data type"."""
    q, here = shlex.quote, path(cwd)
    if outputs is None:
        # (the compiler's own temporary files in memory too, when WSL has room there: GCC without -pipe writes its
        # assembly to TMPDIR, which is /tmp on WSL's virtual disk otherwise)
        tmp = f"export TMPDIR={q(_stage_root())}\n" if _stage_root() == "/dev/shm" else ""
        body = f"{tmp}cd {q(here)} || exit 1\nexec {shlex.join(argv)}\n"
    else:
        stage = stage or stage_dir()
        # (TMPDIR: the compiler's own temporary files go in the stage folder too, and go with it)
        lines = [f"rm -rf {q(stage)} && mkdir -p {q(stage)} || exit 1", f"trap {q('rm -rf ' + q(stage))} EXIT",
                 f"export TMPDIR={q(stage)}"]
        for i in inputs if inputs is not None else ["."]:
            into = posixpath.join(stage, posixpath.dirname(i))
            lines.append(f"mkdir -p {q(into)} && cp -R {q(posixpath.join(here, i))} {q(into + '/')} || exit 1")
        lines += [f"mkdir -p {q(posixpath.join(stage, posixpath.dirname(o)))} || exit 1" for o in outputs]
        lines += [f"cd {q(stage)} || exit 1", shlex.join(argv), "rc=$?"]
        lines += [f"[ ! -e {q(o)} ] || cp {q(o)} {q(posixpath.join(here, o))} || rc=1" for o in outputs]
        body = "\n".join([*lines, 'exit "$rc"', ""])
    from .compiler import active_work_parent

    # (one for every compile: in the compile's folder, as its work folder is, not in Windows' TEMP on the SSD)
    fd, script = tempfile.mkstemp(prefix="decomp-wsl-", suffix=".sh", dir=active_work_parent())
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body.encode())  # LF line ends, whatever the platform
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        if check_cancel is None:
            res = subprocess.run([exe() or "wsl", "-e", "sh", path(script)], capture_output=True, timeout=timeout,
                                 stdin=subprocess.DEVNULL, creationflags=flags)
        else:
            res = _cancellable_script(script, timeout, flags, check_cancel)
    finally:
        os.unlink(script)
    return subprocess.CompletedProcess(res.args, res.returncode, _text(res.stdout), _text(res.stderr))


def _cancellable_script(script: str, timeout: float, flags: int, check) -> subprocess.CompletedProcess:
    """Stop the Linux process group too: killing wsl.exe alone can leave its compiler running."""
    from .hostenv import stop_process_tree

    marker = Path(script + ".cancel")
    # The watcher lives outside the command's session, so cancellation kills its children as well.
    wrapper = (f"setsid sh {shlex.quote(path(script))} &\nchild=$!\n"
               f"(while kill -0 \"$child\" 2>/dev/null; do\n"
               f"  if [ -e {shlex.quote(path(marker))} ]; then /bin/kill -KILL -- -\"$child\" 2>/dev/null && exit; fi\n"
               "  sleep 0.1\ndone) &\nwatcher=$!\n"
               "wait \"$child\"\nrc=$?\nkill \"$watcher\" 2>/dev/null\nwait \"$watcher\" 2>/dev/null\nexit \"$rc\"\n")
    check()
    proc = subprocess.Popen([exe() or "wsl", "-e", "sh", "-c", wrapper], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, creationflags=flags)
    started = time.monotonic()
    try:
        while True:
            check()
            try:
                stdout, stderr = proc.communicate(timeout=0.1)
                return subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
            except subprocess.TimeoutExpired:
                if time.monotonic() - started >= timeout:
                    raise subprocess.TimeoutExpired(proc.args, timeout)
    except BaseException:
        marker.touch()
        try:
            proc.communicate(timeout=2)
        except subprocess.TimeoutExpired:
            stop_process_tree(proc)
        raise
    finally:
        marker.unlink(missing_ok=True)


# ------------------------------------------------------------------ 32-bit programs without a 32-bit system

def is_dynamic_i386(p: Path) -> bool:
    """An i386 ELF program that needs the 32-bit loader (/lib/ld-linux.so.2, missing from most WSL systems)."""
    try:
        with open(p, "rb") as f:
            head = f.read(52)
            if len(head) < 52 or head[:4] != b"\x7fELF" or head[4] != 1 or int.from_bytes(head[18:20], "little") != 3:
                return False
            phoff, phentsize, phnum = (int.from_bytes(head[28:32], "little"), int.from_bytes(head[42:44], "little"),
                                       int.from_bytes(head[44:46], "little"))
            for i in range(phnum):
                f.seek(phoff + i * phentsize)
                if int.from_bytes(f.read(4), "little") == 3:  # PT_INTERP
                    return True
    except OSError:
        return False
    return False


def wrap_i386(tree: Path, runtime: str) -> int:
    """Make every dynamic i386 program in `tree` start through the pinned 32-bit loader in `runtime` (a WSL path):
    each becomes `<name>.i386`, and `<name>` a script that runs it with that loader and its libraries. The program
    still sees its own path as argv[0], so GCC finds its passes next to itself. Returns how many were wrapped."""
    n = 0
    loader, libs = shlex.quote(f"{runtime}/ld-linux.so.2"), shlex.quote(runtime)
    for p in sorted(tree.rglob("*")):
        if p.is_file() and not p.is_symlink() and p.suffix != ".i386" and is_dynamic_i386(p):
            real = p.with_name(p.name + ".i386")
            p.replace(real)
            p.write_bytes(f'#!/bin/sh\nexec {loader} --library-path {libs} --argv0 "$0" "$0.i386" "$@"\n'.encode())
            os.chmod(p, 0o755)
            os.chmod(real, 0o755)
            n += 1
    return n
