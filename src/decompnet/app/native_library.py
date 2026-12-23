"""Keep the repair library compiled, so the app runs its compiled code without anybody building it.

`uv sync` installs decomprepair as `.py` files and `.pyx` kernels and compiles nothing, so a checkout, and every update
of an installed copy, ran interpreted until somebody remembered to run the library's `native_build.py`. Now the app
runs it itself, in two parts:

- `ensure_kernels`, as the app starts and before anything imports the library (its modules choose between a kernel and
  the plain Python once, when imported): the typed kernels, seconds.
- `Compiler`, afterwards in the background: every other module, at low priority on a few cores, then linked into the
  library's one compiled file. That is about ten minutes the first time and only what changed after an update. Processes that start later (the
  repair proposals, permuter workers) use them as they arrive; the app itself from its next start.

Nothing here is needed for correct results: without a C compiler, in a copy that can't be written to, or with
`DECOMP_NATIVE_LIBRARY=0`, the library stays as it is and behaves the same. This module must not import decomprepair.
"""
import hashlib
import importlib.util
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tarfile
import threading
import time
import tomllib
import urllib.request
from contextlib import contextmanager
from pathlib import Path

from .. import limits
from ..hostenv import NO_WINDOW

log = logging.getLogger("decompdecomp")

KERNEL_SECONDS = 600
BATCH_SECONDS = 1800  # the largest modules take minutes each
MODULES_PER_JOB = 4
START_AFTER_SECONDS = 60  # leave the app's own startup work the machine first
PIN_CHECK_SECONDS = 60    # how often a running app looks for a pin it has not built
RETRY_SECONDS = 1800      # before a pin that did not build (no network, no cargo) is tried again


def package_folder() -> Path | None:
    """Where the installed library is, found without importing it."""
    spec = importlib.util.find_spec("decomprepair")
    places = list(spec.submodule_search_locations or []) if spec else []
    return Path(places[0]) if places else None


def _has_c_compiler() -> bool:
    if sys.platform == "win32":
        return True  # setuptools looks for Visual C++ itself, and the build says so when there is none
    if sys.platform == "darwin":
        # asked first: running `cc` without the Command Line Tools opens Apple's install dialog
        try:
            return subprocess.run(["xcode-select", "-p"], capture_output=True, timeout=30).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False
    compiler = (sysconfig.get_config_var("CC") or "cc").split()
    return shutil.which(compiler[0]) is not None


def unavailable(package: Path | None) -> str:
    """Why this copy can't compile the library, or '' when it can."""
    if os.environ.get("DECOMP_NATIVE_LIBRARY") == "0":
        return "DECOMP_NATIVE_LIBRARY=0"
    if package is None or not (package / "native_build.py").is_file():
        return "this decomprepair has no native_build.py"
    if "--missing" not in (package / "native_build.py").read_text(encoding="utf-8"):
        return "this decomprepair is too old to build only what is missing"
    if any(part.endswith(".app") for part in package.parts):
        return "a signed application bundle is compiled when it is built"
    if not os.access(package, os.W_OK):
        return "the installed library can't be written to"
    if any(importlib.util.find_spec(name) is None for name in ("Cython", "setuptools")):
        return "Cython or setuptools is not installed (run `uv sync`)"
    if not _has_c_compiler():
        return "no C compiler (macOS: `xcode-select --install`; Linux: gcc)"
    return ""


def _command(package: Path, *arguments: str) -> list[str]:
    # -P: the library's flat module names must not shadow what the build itself imports
    return [sys.executable, "-P", str(package / "native_build.py"), "--package", str(package), *arguments]


def _execute(command: list[str], seconds: float, jobs: int = 1, env: dict | None = None,
             memory: int | None = None) -> subprocess.CompletedProcess | None:
    """Run one build step at low priority inside its memory cap (`limits.capped`; `memory` None: the default cap). None
    with a log line when it couldn't start; a step past `seconds` comes back with returncode TIMED_OUT."""
    priority = {"creationflags": NO_WINDOW}
    if sys.platform == "win32":
        priority = {"creationflags": NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS}
    elif shutil.which("nice"):
        command = ["nice", "-n", "20", *command]
    try:
        # a session of its own: `subprocess.run` stops only cargo at the time limit, and the rustc under it ran on for an
        # hour holding 11 GB, for a build already given up on
        proc = subprocess.Popen(limits.capped(command, memory), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                env=dict(os.environ, DECOMPREPAIR_NATIVE_JOBS=str(jobs), **(env or {})),
                                start_new_session=True, **priority)
    except (OSError, subprocess.SubprocessError) as error:
        log.warning("compiling the repair library failed: %s", error)
        return None
    ended = False
    try:
        limits.attach_job(proc)
        out, err = proc.communicate(timeout=seconds)
        ended = True
        return subprocess.CompletedProcess(command, proc.returncode, out, err)
    except subprocess.TimeoutExpired:
        log.warning("compiling the repair library took more than %d seconds and was stopped", seconds)
        return subprocess.CompletedProcess(command, TIMED_OUT, "", f"stopped after {seconds:.0f} seconds")
    finally:
        if not ended:  # the time limit, or Ctrl-C: everything the step started stops with it
            limits.stop_group(proc)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass
        limits.release_job(proc)
        for pipe in (proc.stdout, proc.stderr):
            pipe.close()


TIMED_OUT = 124  # _execute's returncode for a step stopped at its time limit (timeout(1)'s)


def _run(command: list[str], seconds: float, jobs: int = 1, env: dict | None = None) -> str:
    """The build's output; '' with a log line when it couldn't run. It never stops the app."""
    done = _execute(command, seconds, jobs, env)
    if done is None:
        return ""
    if done.returncode or "not built" in done.stdout:
        log.warning("compiling the repair library: %s", (done.stdout + done.stderr).strip()[-1000:])
    return done.stdout


def missing(package: Path, everything: bool = False) -> list[str]:
    return _run(_command(package, "--list-missing", *(["--all"] if everything else [])), KERNEL_SECONDS).split()


def _rust_lib_name() -> str:
    if sys.platform == "darwin":
        return "libdecomprepair_core.dylib"
    if sys.platform == "win32":
        return "decomprepair_core.dll"
    return "libdecomprepair_core.so"


def ensure_rust_core(package: Path | None = None) -> bool:
    """Build `decomprepair`'s Rust core cdylib into `<package>/bin/` when missing and `rust/Cargo.toml` is present."""
    if (os.environ.get("DECOMP_NATIVE_LIBRARY") == "0"
            or os.environ.get("DECOMP_RUST_CORE") == "0"
            or os.environ.get("DECOMP_BUILD_RUST") == "0"):
        return False
    package = package or package_folder()
    if package is None:
        return False
    lib_path = package / "bin" / _rust_lib_name()
    if lib_path.is_file():
        return True
    if any(part.endswith(".app") for part in package.parts) or not os.access(package, os.W_OK):
        return False
    native_build = package / "native_build.py"
    manifest = package.parent.parent / "rust" / "Cargo.toml"
    if not native_build.is_file() or not manifest.is_file() or not shutil.which("cargo"):
        return False
    if "--rust-only" not in native_build.read_text(encoding="utf-8"):
        return False
    print("    compiling decomprepair Rust core (once per library update)…", flush=True)
    _run(_command(package, "--rust-only"), KERNEL_SECONDS)
    if not lib_path.is_file():
        log.warning("the repair library's Rust core was not built")
        return False
    return True


# ---- the pure-Rust repair library, installed as the package's Rust engine

REPAIR_LIBRARY_PIN = Path(__file__).resolve().parent.parent / "repair_library.toml"
REPAIR_LIBRARY_BUILD_SECONDS = 1800
REPAIR_LIBRARY_MARK = ".repair-library"  # in `<package>/bin/`: the ref of the library installed there


# The library's Cargo build peaks at about 11.3 GB (#6874: a 32 GB machine, 3,112 source files), past the 8 GB every other
# capped command gets (`limits.default_cap`), so under that cap the kernel killed rustc at every start. It gets its own cap:
# up to 16 GB, while leaving the rest of the machine a quarter of its memory (at least 4 GB).
REPAIR_LIBRARY_MEMORY = 16 << 30
REPAIR_LIBRARY_PEAK = 12 << 30  # what a build with cargo's default parallelism needs, with a little room
REPAIR_LIBRARY_FAILED = "build-failed.json"  # in the cache's parent folder: the build that failed, and on what


def repair_build_memory() -> int:
    """The memory cap of the repair library's Cargo build, in bytes. DECOMP_REPAIR_LIBRARY_MEMORY_MB, set before the app starts,
    replaces it (a machine the user knows can spare more)."""
    try:
        mb = int(os.environ.get("DECOMP_REPAIR_LIBRARY_MEMORY_MB", ""))
        if mb >= 256:
            return mb << 20
    except ValueError:
        pass
    total = limits._total_memory()
    return max(limits.default_cap(), min(REPAIR_LIBRARY_MEMORY, total - max(4 << 30, total // 4)))


def repair_build_jobs(memory: int) -> int | None:
    """Cargo's parallelism under `memory`: None (cargo's default, one job per core) when the cap holds a full build's peak;
    fewer jobs below it, so rustc runs fewer code generation units at once and peaks lower, instead of being killed at the cap."""
    if memory >= REPAIR_LIBRARY_PEAK:
        return None
    return 2 if memory >= 8 << 30 else 1


# One queue for every compile of the library on this machine: the app's own and the ones in the agents' build slots
# (warm_repair.sh's rustc wrapper, which takes the same tokens the same way). A token is a folder holding its holder's pid.
# Four compiles at once took 34 GB on a 16 GB Mac, swapped for over an hour each and ran it out of memory.
COMPILE_MEMORY = 16 << 30        # the machine's memory per compile at once (one peaks at about 11.3 GB)
COMPILES_AT_ONCE = 2             # the default of DECOMP_REPAIR_RUSTC_MAX
QUEUE_SECONDS = 1800             # how long a build behind the app waits for its turn, before RETRY_SECONDS
FOREGROUND_QUEUE_SECONDS = 300   # and one somebody is waiting for: `uv sync`, a restart
_queued = threading.Event()      # a build is waiting for its turn (Background work says so)


def compile_tokens() -> int:
    """How many compiles of the library this machine runs at once: DECOMP_REPAIR_RUSTC_MAX, never more than its memory holds."""
    fits = max(1, (limits._total_memory() + (2 << 30)) // COMPILE_MEMORY)  # (Linux reports a little less than is fitted)
    wanted = os.environ.get("DECOMP_REPAIR_RUSTC_MAX", "")
    return min(fits, int(wanted) if wanted.isdigit() and int(wanted) else COMPILES_AT_ONCE)


def _token_folder() -> Path:
    given = os.environ.get("DECOMP_REPAIR_TOKENS")
    return Path(given) if given else Path.home() / ".cache" / "decomp-repair-tokens"


def _token_abandoned(token: Path) -> bool:
    """Whether the process that took `token` is gone (or died before it wrote its pid)."""
    try:
        pid = (token / "pid").read_text(encoding="ascii").strip()
        return not limits._alive(int(pid)) if pid.isdigit() else time.time() - token.stat().st_mtime > 60
    except FileNotFoundError:
        try:
            return time.time() - token.stat().st_mtime > 60
        except OSError:
            return False  # given back meanwhile
    except OSError:
        return False


def _say(line: str) -> None:
    """A line in the terminal the app was started from. Said where the waiting or compiling happens: said before, two callers
    of one build both claimed to be building it."""
    print(f"    {line}", flush=True)


@contextmanager
def _compile_turn(seconds: float):
    """Wait for a turn to compile, at most `seconds`. Yields a function that wraps the command to run in it, or None when no
    turn came. Windows, and a machine whose token folder can't be written, build without the queue."""
    folder = _token_folder()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        writable = os.name != "nt" and os.access(folder, os.W_OK)
    except OSError:
        writable = False
    if not writable:
        yield lambda command: command
        return
    owner = f"{os.getpid()}-{time.time_ns()}"
    deadline, token = time.monotonic() + seconds, None
    try:
        while token is None:
            for number in range(1, compile_tokens() + 1):
                place = folder / str(number)
                try:
                    place.mkdir()
                except FileExistsError:
                    if _token_abandoned(place):
                        shutil.rmtree(place, ignore_errors=True)
                    continue
                (place / "pid").write_text(str(os.getpid()), encoding="ascii")
                (place / "owner").write_text(owner, encoding="ascii")
                token = place
                break
            else:
                if time.monotonic() >= deadline:
                    break
                if not _queued.is_set():
                    log.info("another compile of the repair library is running; waiting for it")
                    _say("waiting for another compile of the Rust repair library to finish…")
                    _queued.set()
                time.sleep(1)
    finally:
        _queued.clear()
    if token is None:
        yield None
        return
    # The build itself holds the token and gives it back: the app may restart in place (same pid) or end while it compiles.
    script = 'token=$1; shift; echo $$ >"$token/pid"; "$@"; status=$?; rm -rf "$token"; exit $status'
    try:
        yield lambda command: ["/bin/sh", "-c", script, "repair-library-build", str(token), *command]
    finally:
        try:
            if (token / "owner").read_text(encoding="ascii") == owner:  # not somebody else's by now
                shutil.rmtree(token, ignore_errors=True)
        except OSError:
            pass


def _failure_key(pin: dict, memory: int, jobs: int | None) -> dict:
    return {"ref": pin["ref"], "memory": memory, "jobs": jobs, "total": limits._total_memory()}


def _remember_failure(pin: dict, folder: Path, memory: int, jobs: int | None, done: subprocess.CompletedProcess) -> None:
    """Record a failed build of this pin, so the app doesn't run the same ten-minute build into the same wall at every start
    (#6874: killed by its memory cap seven times in four days). A new pin, another cap or more memory tries again."""
    # (the kernel kills rustc, and cargo then exits 101 saying rustc got SIGKILL)
    if limits.killed_for_memory(done.returncode) or "SIGKILL" in done.stderr or "out of memory" in done.stderr.lower():
        reason = f"it ran out of its {memory >> 20} MiB memory cap"
    elif done.returncode == TIMED_OUT:
        reason = f"it took more than {REPAIR_LIBRARY_BUILD_SECONDS // 60} minutes"
    elif done.returncode:
        reason = f"cargo failed: {(done.stdout + done.stderr).strip()[-1000:]}"
    else:
        reason = "cargo made no library file"
    record = folder / REPAIR_LIBRARY_FAILED
    log.warning("the Rust repair library %s was not built (%s). The app works the same without it, only slower, and won't try this "
                "build again until the pin changes. To retry, set DECOMP_REPAIR_LIBRARY_MEMORY_MB to more memory than %d, or "
                "delete %s, and restart decompdecomp.", pin["ref"][:12], reason, memory >> 20, record)
    try:
        folder.mkdir(parents=True, exist_ok=True)
        record.write_text(json.dumps(dict(_failure_key(pin, memory, jobs), reason=reason)), encoding="utf-8")
    except OSError:
        pass


def _forget_failure(folder: Path) -> None:
    (folder / REPAIR_LIBRARY_FAILED).unlink(missing_ok=True)


def failed_before(pin: dict) -> str | None:
    """Why this pin's build already failed on this machine with the cap it would get now, or None: build it."""
    memory = repair_build_memory()
    try:
        record = json.loads((_repair_library_cache(pin).parent / REPAIR_LIBRARY_FAILED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or any(record.get(k) != v for k, v in _failure_key(pin, memory, repair_build_jobs(memory)).items()):
        return None
    return str(record.get("reason") or "it failed")


def repair_library_pin() -> dict | None:
    """The pinned source of the Rust library (`repair_library.toml`), or None when it is missing or incomplete."""
    try:
        source = tomllib.loads(REPAIR_LIBRARY_PIN.read_text(encoding="utf-8")).get("source", {})
    except (OSError, tomllib.TOMLDecodeError):
        return None
    return source if all(isinstance(source.get(key), str) and source[key] for key in ("ref", "url", "sha256")) else None


def _repair_library_cache(pin: dict) -> Path:
    from .. import toolchains
    return toolchains.data_dir() / "repair-library" / pin["ref"]


def _fetch(url: str, sha256: str, target: Path) -> bool:
    """Download `url` to `target` when its SHA-256 is `sha256`; never keeps a file that does not match."""
    if not url.startswith("https://"):
        return False
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(url, timeout=120) as response, open(target, "wb") as out:
            for block in iter(lambda: response.read(1 << 20), b""):
                digest.update(block)
                out.write(block)
    except (OSError, ValueError) as error:
        log.warning("downloading the repair library failed: %s", error)
        return False
    if digest.hexdigest() != sha256:
        log.warning("the repair library download does not match its pinned checksum: not building it")
        target.unlink(missing_ok=True)
        return False
    return True


def _unpack(archive: Path, folder: Path) -> Path | None:
    """The one top-level folder of the tarball, unpacked into `folder` (members that would leave it are refused)."""
    try:
        with tarfile.open(archive) as tar:
            base = folder.resolve()
            for member in tar.getmembers():
                if not (folder / member.name).resolve().is_relative_to(base) or member.issym() or member.islnk():
                    log.warning("the repair library tarball holds %r, which is not a plain file: not building it", member.name)
                    return None
            tar.extractall(folder, filter="data")  # every member is also checked above
    except (OSError, tarfile.TarError) as error:
        log.warning("unpacking the repair library failed: %s", error)
        return None
    tops = [path for path in folder.iterdir() if path.is_dir()]
    return tops[0] if len(tops) == 1 and (tops[0] / "Cargo.toml").is_file() else None


# Cargo's release profile is not incremental by default: with it, a pin that changed a few modules recompiles those, not the crate.
INCREMENTAL_RELEASE = {"CARGO_PROFILE_RELEASE_INCREMENTAL": "true"}


@contextmanager
def _build_lock(folder: Path, wait: bool = True, waiting=None):
    """Hold `folder`/build.lock while building: `uv sync` and the app may build at once, and both use the one source folder.
    Yields whether it is held: with `wait` False, another holder (a build of many minutes) means False at once.
    `waiting` is called once before waiting for another holder, so a long silent wait says what it is."""
    folder.mkdir(parents=True, exist_ok=True)
    with open(folder / "build.lock", "a+b") as handle:
        try:
            import fcntl
        except ImportError:  # Windows: msvcrt locks a byte range
            import msvcrt
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                if not wait:
                    yield False
                    return
                if waiting is not None:
                    waiting()
                msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield True
            finally:
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            return
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if not wait:
                yield False
                return
            if waiting is not None:
                waiting()
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield True
        finally:
            fcntl.flock(handle, fcntl.LOCK_UN)


def _replace_folder(source: Path, fixed: Path) -> Path:
    """Move `source` to `fixed`, replacing what was there (the previous pin's source)."""
    shutil.rmtree(fixed, ignore_errors=True)
    shutil.move(str(source), str(fixed))
    return fixed


STABLE_VERSION = "0.0.0"  # the crate's version for the build (_hold_version)
STABLE_MARK = ".stable-version"  # in the build folder: it holds builds of the held version only


def _hold_version(source: Path) -> None:
    """Give the unpacked crate one fixed version for every pin. Cargo names a crate's incremental state after its
    package id, version included, and the library's version moves with every release (several a day): each new pin
    started a fresh incremental build from nothing, ten minutes of rustc, and left the old one's 1-2 GB behind
    (145 GB in one user's folder by December 2026). With one version, a new pin recompiles only what it changed.
    Only the library's own `decomprepair_version` reports it, and nothing in the app or the package reads that."""
    manifest = source / "Cargo.toml"
    text = manifest.read_text(encoding="utf-8")
    name = re.search(r'(?m)^name\s*=\s*"([^"]+)"', text)
    manifest.write_text(re.sub(r'(?m)^version\s*=\s*"[^"]*"', f'version = "{STABLE_VERSION}"', text, count=1), encoding="utf-8")
    lock = source / "Cargo.lock"
    if name and lock.is_file():  # --locked: the lock's own entry for the crate must agree
        lock.write_text(re.sub(rf'(name = "{re.escape(name.group(1))}"\nversion = )"[^"]*"', rf'\1"{STABLE_VERSION}"',
                               lock.read_text(encoding="utf-8")), encoding="utf-8")


def _prune_build(target: Path) -> None:
    """Keep only the newest incremental state of each crate: cargo never deletes an old one, and every
    incremental session folder is a full copy of its crate's query results."""
    incremental = target / "release" / "incremental"
    if not incremental.is_dir():
        return
    newest: dict[str, Path] = {}
    for folder in incremental.iterdir():
        crate = folder.name.rsplit("-", 1)[0]
        if folder.is_dir() and (crate not in newest or folder.stat().st_mtime > newest[crate].stat().st_mtime):
            newest[crate] = folder
    for folder in incremental.iterdir():
        if folder.is_dir() and newest.get(folder.name.rsplit("-", 1)[0]) != folder:
            shutil.rmtree(folder, ignore_errors=True)


KEEP_REFS = 3  # built libraries kept, the newest first


def _ref_folders(parent: Path) -> list[Path]:
    """The folders of the pins built here, the newest first."""
    try:
        found = [folder for folder in parent.iterdir() if folder.is_dir() and len(folder.name) == 40]
        return sorted(found, key=lambda folder: folder.stat().st_mtime, reverse=True)
    except OSError:
        return []


def _prune_refs(cache: Path) -> None:
    """Forget the library files of old pins (90 MB each, one per pin ever built), all but the newest few: with only one kept,
    an app and a checkout on different pins deleted each other's library, and each compiled its own again."""
    others = [folder for folder in _ref_folders(cache.parent) if folder != cache]
    for folder in others[KEEP_REFS - 1:]:
        shutil.rmtree(folder, ignore_errors=True)


# ---- a release that changes only the JSON rules is installed without compiling
#
# The library's rules (`rules/*.json`) are compiled into it, and it is one crate, so a release that only added a rule compiled
# the whole library again on every machine: the opposite of what a rule is for. The library reads its shipped rules from the
# folder DECOMP_REPAIR_SHIPPED_RULES names when there is one, so each pin's rules are kept as files, and a pin whose Rust is
# the same as that of a library already built here takes that file.

SHIPPED_RULES = "DECOMP_REPAIR_SHIPPED_RULES"
CODE_MARK = "code.sha256"    # beside a built library: the fingerprint of the source it was compiled from
REUSED_MARK = "reused-from"  # beside a library taken from an earlier pin: that pin's ref
NOT_COMPILED = ("rules", "tests", "docs", "tools", "scripts", ".github")  # folders of the source `cargo build --lib` never reads


def _code_fingerprint(source: Path) -> str:
    """What the library file depends on: every file of the unpacked source (its version already held) that is compiled. The
    rules count too in a source that can't read them from a folder."""
    try:
        reads_folder = SHIPPED_RULES in (source / "src" / "rule_files.rs").read_text(encoding="utf-8")
    except OSError:
        reads_folder = False
    skipped = NOT_COMPILED if reads_folder else NOT_COMPILED[1:]
    digest = hashlib.sha256()
    for path in sorted(source.rglob("*")):
        parts = path.relative_to(source).parts
        if parts[0] in skipped or not path.is_file() or (len(parts) == 1 and path.suffix == ".md"):
            continue
        data = path.read_bytes()
        digest.update(f"{'/'.join(parts)}\0{len(data)}\0".encode())
        digest.update(data)
    return digest.hexdigest()


def _rules_folder(pin: dict) -> Path:
    """Where the rules a pin ships are kept: outside the libraries' own folders, whose old ones are deleted while an app that
    still runs on one goes on reading its rules."""
    return _repair_library_cache(pin).parent / "rules" / pin["ref"]


def _keep_rules(source: Path, pin: dict) -> None:
    folder = _rules_folder(pin)
    if folder.is_dir() or not (source / "rules").is_dir():
        return
    folder.parent.mkdir(parents=True, exist_ok=True)
    arriving = folder.with_name(f"{folder.name}.{os.getpid()}.tmp")
    shutil.rmtree(arriving, ignore_errors=True)
    shutil.copytree(source / "rules", arriving, ignore=lambda _folder, names: [n for n in names if not n.endswith(".json")])
    os.replace(arriving, folder)


def use_shipped_rules() -> None:
    """Point the library at the pinned release's rules (DECOMP_REPAIR_SHIPPED_RULES), for this process and those it starts:
    with the newer releases' rules this engine reads, once some were taken (app/rule_updates.py). A folder the user named
    stays, and a library of the user's own runs on the rules compiled into it."""
    from . import rule_updates
    pin = repair_library_pin()
    if pin is None:
        return
    folder = _rules_folder(pin)
    if rule_updates.enabled() and rule_updates.live_folder(pin).is_dir():
        folder = rule_updates.live_folder(pin)
    given = os.environ.get(SHIPPED_RULES)
    if given and Path(given).parent != folder.parent:
        return
    own_library = os.environ.get("DECOMP_REPAIR_ENGINE_LIB") or os.environ.get("DECOMP_REPAIR_LIB")
    if folder.is_dir() and not own_library:
        os.environ[SHIPPED_RULES] = str(folder)
    elif given:
        del os.environ[SHIPPED_RULES]


def _same_code(cache: Path, code: str) -> Path | None:
    """A library already built here from the same Rust source, under another pin."""
    for folder in _ref_folders(cache.parent):
        try:
            if (folder / CODE_MARK).read_text(encoding="ascii").strip() == code and (folder / _rust_lib_name()).is_file():
                return folder
        except OSError:
            continue
    return None


def _place(library: Path, cache: Path, code: str) -> Path:
    """Put a library file into a pin's cache folder whole, with what it was compiled from."""
    final, arriving = cache / _rust_lib_name(), cache / (_rust_lib_name() + ".new")
    shutil.copy2(library, arriving)
    (cache / CODE_MARK).write_text(code + "\n", encoding="ascii")
    os.replace(arriving, final)
    return final


def _build_repair_library(pin: dict, cache: Path, compile_it: bool = True, queue: float = QUEUE_SECONDS) -> Path | None:
    """Make the pinned library in `cache` and return its file, or None (the app then keeps what it has): the library of an
    earlier pin when the Rust source is the same, otherwise a cargo build, unless `compile_it` is False. Such a caller never
    waits for another process's build either: it goes without. `queue`: how long to wait for a turn to compile."""
    import tempfile
    cargo = shutil.which("cargo") if compile_it else None
    if cargo is None and not any((folder / CODE_MARK).is_file() for folder in _ref_folders(cache.parent)):
        log.info("no cargo: the repair library's Rust engine stays as the package built it")
        return None
    cache.mkdir(parents=True, exist_ok=True)
    # One build folder for every pinned ref: a new pin then recompiles only what changed (its dependencies and unchanged
    # crates are reused), seconds instead of the minutes a fresh folder took for each library update. Cargo locks it, so two
    # builds at once (uv sync and the app) wait for each other instead of clashing.
    target = cache.parent / "target"
    with tempfile.TemporaryDirectory(prefix="repair-library-", dir=cache) as scratch, \
            _build_lock(cache.parent, wait=compile_it,
                        waiting=lambda: _say("waiting for the Rust repair library build already under way…")) as held:
        if not held:
            log.info("another process is building the repair library; not waiting for it")
            return None
        scratch = Path(scratch)
        archive = scratch / "source.tar.gz"
        if not _fetch(pin["url"], pin["sha256"], archive):
            return None
        unpacked = _unpack(archive, scratch / "source")
        if unpacked is None:
            return None
        _hold_version(unpacked)
        code = _code_fingerprint(unpacked)
        _keep_rules(unpacked, pin)
        if (same := _same_code(cache, code)) is not None:
            final = _place(same / _rust_lib_name(), cache, code)
            (cache / REUSED_MARK).write_text(same.name + "\n", encoding="ascii")
            log.info("the repair library %s has the Rust code of %s: nothing to compile", pin["ref"][:12], same.name[:12])
            _forget_failure(cache.parent)
            _prune_refs(cache)
            return final
        if cargo is None:
            log.info("the repair library %s is not built on this machine and is not compiled here", pin["ref"][:12])
            return None
        # The library's own crate is the slow part (about ten minutes). Cargo knows a path crate by its folder, so a source
        # unpacked into a new temporary folder each time was a new crate, compiled from nothing with no incremental state.
        # One fixed source folder plus incremental release builds recompile only what the new pin changed.
        source = _replace_folder(unpacked, cache.parent / "source")
        if not (target / STABLE_MARK).is_file():
            # built before the version was held: all of it is per-version state no later build reuses
            shutil.rmtree(target, ignore_errors=True)
        command = [cargo, "build", "--release", "--lib", "--locked", "--offline", "--manifest-path", str(source / "Cargo.toml"),
                   "--target-dir", str(target)]
        memory = repair_build_memory()
        jobs = repair_build_jobs(memory)
        env = dict(INCREMENTAL_RELEASE, **({"CARGO_BUILD_JOBS": str(jobs)} if jobs else {}))
        built = target / "release" / _rust_lib_name()
        with _compile_turn(queue) as in_turn:  # its own time limit starts with its turn
            if in_turn is None:
                log.info("not building the repair library now: other compiles of it are still running")
                return None
            _say("compiling the Rust repair library (only needed when its Rust code changes)…")
            done = _execute(in_turn(command), REPAIR_LIBRARY_BUILD_SECONDS, jobs=2, env=env, memory=memory)
        if done is None:  # cargo couldn't start: nothing about this machine to remember
            return None
        if done.returncode or not built.is_file():
            _remember_failure(pin, cache.parent, memory, jobs, done)
            return None
        _forget_failure(cache.parent)
        final = _place(built, cache, code)
        (target / STABLE_MARK).write_text(STABLE_VERSION + "\n", encoding="ascii")
        _prune_build(target)
        _prune_refs(cache)
        return final


def _install(library: Path, package: Path, ref: str) -> bool:
    """Put `library` where the package loads its Rust engine from. A process that has the old file mapped keeps it; one that
    starts later loads this one."""
    folder = package / "bin"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        arriving = folder / f"{_rust_lib_name()}.{os.getpid()}.tmp"
        try:
            shutil.copy2(library, arriving)
            os.replace(arriving, folder / _rust_lib_name())
        finally:
            arriving.unlink(missing_ok=True)
        (folder / REPAIR_LIBRARY_MARK).write_text(ref + "\n", encoding="ascii")
    except OSError as error:
        log.warning("installing the repair library failed: %s", error)
        return False
    return True


def repair_library_outdated(package: Path | None = None) -> bool:
    """Whether the pinned Rust library is not the one installed: what a restart should build before it replaces the process, so
    the new process starts on it (built behind the app instead, it only took effect at the start after that one)."""
    package = package or package_folder()
    pin = repair_library_pin()
    if package is None or pin is None:
        return False
    try:
        current = (package / "bin" / REPAIR_LIBRARY_MARK).read_text(encoding="ascii").strip()
    except OSError:
        current = ""
    return current != pin["ref"] or not (package / "bin" / _rust_lib_name()).is_file()


def ensure_repair_library(package: Path | None = None, compile_it: bool = True, queue: float = FOREGROUND_QUEUE_SECONDS) -> bool:
    """Make the installed `decomprepair` package run its repairs on the pinned pure-Rust library. True when it does, now or already.

    Nothing here is needed for correct results: without cargo, a network, or a package that can be written to, the package keeps the
    engine it has and answers the same. It builds once per pinned Rust source (the file is kept under the app's data folder; a pin that
    changed only JSON rules reuses it) and installs the result atomically, so a running process is never handed half of a file.
    `compile_it` False never starts cargo: a matching session takes a library that is already built, or goes without."""
    if (os.environ.get("DECOMP_NATIVE_LIBRARY") == "0" or os.environ.get("DECOMP_RUST_CORE") == "0"
            or os.environ.get("DECOMP_BUILD_RUST") == "0"):
        return False
    package = package or package_folder()
    pin = repair_library_pin()
    if package is None or pin is None:
        return False
    mark = package / "bin" / REPAIR_LIBRARY_MARK
    if (package / "bin" / _rust_lib_name()).is_file() and mark.is_file() and mark.read_text(encoding="ascii").strip() == pin["ref"]:
        return True
    if any(part.endswith(".app") for part in package.parts) or not os.access(package, os.W_OK):
        return False
    cache = _repair_library_cache(pin)
    library = cache / _rust_lib_name()
    if not library.is_file():
        if reason := failed_before(pin):
            log.info("not building the Rust repair library %s again: %s last time (see %s)", pin["ref"][:12], reason,
                     _repair_library_cache(pin).parent / REPAIR_LIBRARY_FAILED)
            return False
        library = _build_repair_library(pin, cache, compile_it, queue)
        if library is None:
            return False
    return _install(library, package, pin["ref"])


def build_pinned() -> Path | None:
    """Build the pinned library into its cache folder, without installing it: what `uv sync` runs (build_backend.py), so the
    app finds it ready and only copies it in. None when it couldn't (no cargo, no network); the app then builds it itself."""
    if os.environ.get("DECOMP_BUILD_RUST") == "0":
        return None
    pin = repair_library_pin()
    if pin is None:
        return None
    cache = _repair_library_cache(pin)
    library = cache / _rust_lib_name()
    return library if library.is_file() else _build_repair_library(pin, cache, queue=FOREGROUND_QUEUE_SECONDS)


def engine_library(package: Path | None = None) -> Path | None:
    """The pure-Rust library file the Rust Deep Permuter loads its search engine from (`deep-permute --engine-lib`), or None.

    It is the file `ensure_repair_library` built from the pinned source and marked with that ref: a library the package
    shipped, or one built from another ref, has no search engine the gateway can rely on. DECOMP_REPAIR_ENGINE_LIB overrides it
    (a path of the user's own build); an unset or empty value leaves the pin's."""
    use_shipped_rules()
    given = os.environ.get("DECOMP_REPAIR_ENGINE_LIB")
    if given:
        return Path(given) if Path(given).is_file() else None
    package = package or package_folder()
    pin = repair_library_pin()
    if package is None or pin is None:
        return None
    library, mark = package / "bin" / _rust_lib_name(), package / "bin" / REPAIR_LIBRARY_MARK
    try:
        return library if library.is_file() and mark.read_text(encoding="ascii").strip() == pin["ref"] else None
    except OSError:
        return None


class RepairLibrary:
    """`ensure_repair_library` in the background: the app starts at once and the library is built behind it, at low priority. Processes
    that start after it is installed (the repair proposals, permuter workers) use it; the app itself from its next start.

    It keeps watching the pin. A checkout that is pulled under a running app names a new library at once (`repair_library_pin` reads the
    file each time) and `engine_library` then has none, so every deep search ran in Python until somebody restarted the app."""

    def __init__(self, *, delay: float = START_AFTER_SECONDS):
        self.delay = delay
        self.stopping = threading.Event()
        self.thread = None
        self.state = ""
        self._failed = None  # (ref, when) of the last pin that did not build

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, daemon=True, name="repair-library")
        self.thread.start()

    def _run(self) -> None:
        from . import rule_updates
        wait = self.delay
        while not self.stopping.wait(wait):
            self._check()
            rule_updates.maybe_refresh()
            wait = PIN_CHECK_SECONDS

    def _check(self) -> None:
        """Build and install the pinned library when the installed one is another."""
        ref = ""
        try:
            pin = repair_library_pin()
            if pin is None or not repair_library_outdated():
                return
            ref = pin["ref"]
            if self._failed and self._failed[0] == ref and time.monotonic() - self._failed[1] < RETRY_SECONDS:
                return
            self.state = "building"
            if ensure_repair_library(queue=QUEUE_SECONDS):
                self.state, self._failed = "installed", None
                log.info("the Rust repair library %s is installed", ref[:12])
                return
        except Exception:  # an optional speed-up: its thread says why and carries on
            log.exception("building the Rust repair library stopped")
        self.state, self._failed = "", (ref, time.monotonic())

    def stop(self) -> None:
        self.stopping.set()

    def snapshot(self) -> dict | None:
        if self.state != "building":
            return None
        if _queued.is_set():
            return {"state": "stopping" if self.stopping.is_set() else "waiting",
                    "detail": "Waiting for another compile of the Rust repair library to finish, then building this one."}
        return {"state": "stopping" if self.stopping.is_set() else "running",
                "detail": "Building the Rust repair library. Deep searches use Rust again when it is installed."}


repair_library = RepairLibrary()


def ensure_kernels(package: Path | None = None) -> bool:
    """Build the typed kernels that have no current build. True when they are all built afterwards."""
    package = package or package_folder()
    ensure_rust_core(package)
    if unavailable(package):  # the app's log says why once it is open (cli.run)
        return False
    wanted = missing(package)
    if not wanted:
        return True
    print(f"    compiling {', '.join(wanted)} (once per library update)…", flush=True)
    _run(_command(package, "--missing"), KERNEL_SECONDS)
    left = missing(package)
    if left:
        log.warning("the repair library's kernels were not built: %s", ", ".join(left))
    return not left


class Compiler:
    """Builds the plain modules in the background; `snapshot` is its row in Background work."""

    def __init__(self, package: Path | None = None, *, delay: float = START_AFTER_SECONDS, jobs: int | None = None):
        self.package = package
        self.delay = delay
        self.jobs = jobs or max(1, min(4, (os.cpu_count() or 1) // 4))  # the machine stays the user's
        self.stopping = threading.Event()
        self.thread = None
        self.total = self.done = 0

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, daemon=True, name="compile-library")
        self.thread.start()

    def _run(self) -> None:
        if self.stopping.wait(self.delay):
            return
        try:
            self.package = self.package or package_folder()
            # without the kernels there is no working compiler, and a long run of failures helps nobody
            if unavailable(self.package) or missing(self.package):
                return
            names = missing(self.package, everything=True)
            self.total = len(names)
            # several modules per core in each run: a run per module spent its time starting Python and waiting for
            # the slowest, and Stop still takes effect within seconds, between runs
            size = self.jobs * MODULES_PER_JOB
            for start in range(0, len(names), size):
                if self.stopping.is_set():
                    return
                group = names[start:start + size]
                # object files only: linking after every batch would write the whole library each time
                _run(_command(self.package, "--only", ",".join(group), "--missing", "--no-link"), BATCH_SECONDS,
                     self.jobs)
                self.done += len(group)
            if names and not self.stopping.is_set():
                _run(_command(self.package, "--all", "--missing"), BATCH_SECONDS, self.jobs)  # links them
                left = missing(self.package, everything=True)
                log.info("compiled %d of %d repair library modules", len(names) - len(left), len(names))
        except Exception:  # an optional speed-up: its thread says why and ends
            log.exception("compiling the repair library stopped")
        finally:
            self.total = self.done = 0

    def stop(self) -> None:
        self.stopping.set()

    def snapshot(self) -> dict | None:
        total, done = self.total, self.done
        if not total:
            return None
        return {"state": "stopping" if self.stopping.is_set() else "running",
                "detail": f"{done} of {total} modules compiled. The app uses them from its next start."}


compiler = Compiler()


def _newer_release(pin: dict, timeout: float = 5) -> str | None:
    """The newest vX.Y.Z tag of the library when it is newer than the pin's `version`, else None (also offline, no git,
    DECOMP_CHECK_LIBRARY=0). Only a notice: the pin moves on main (tools/pin_library.sh, run by hand),
    never in a checkout during `uv sync`, so a sync never leaves the user's checkout with a changed tracked file."""
    if os.environ.get("DECOMP_CHECK_LIBRARY", "").lower() in ("0", "off", "false", "no"):
        return None
    repository = pin.get("repository") or "RetroReversing/decomp-repair"
    try:
        listed = subprocess.run(["git", "ls-remote", "--tags", f"https://github.com/{repository}.git"],
                                capture_output=True, text=True, timeout=timeout,
                                env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    except (OSError, subprocess.SubprocessError):
        return None
    if listed.returncode != 0:
        return None
    key = lambda version: tuple(int(part) for part in version.split("."))  # noqa: E731
    tags = {m[1] for line in listed.stdout.splitlines()
            if (m := re.search(r"refs/tags/v(\d+\.\d+\.\d+)$", line.strip()))}
    if not tags:
        return None
    best = max(tags, key=key)
    try:
        return best if key(best) > key(pin.get("version") or "0.0.0") else None
    except ValueError:
        return best


def sync_report() -> list[str]:
    """What `uv sync` says about the pinned library (build_backend.py): built now, reused from the cache, or not built, and
    whether a newer release than the pin exists. uv hides a build's output, so the backend writes these to the terminal."""
    if os.environ.get("DECOMP_BUILD_RUST") == "0":
        return []
    pin = repair_library_pin()
    if pin is None:
        return []
    label = f"v{pin['version']}" if pin.get("version") else pin["ref"][:12]
    library = _repair_library_cache(pin) / _rust_lib_name()
    cached = library.is_file()
    built = build_pinned()
    if cached:
        lines = [f"decomp-repair {label}: using the cached library ({library})"]
    elif built and (built.parent / REUSED_MARK).is_file():
        lines = [f"decomp-repair {label}: its Rust code is that of a library already built here; nothing compiled ({built})"]
    elif built:
        lines = [f"decomp-repair {label}: built ({built})"]
    elif reason := failed_before(pin):
        lines = [f"decomp-repair {label}: not built: {reason}; the app runs without it (see "
                 f"{_repair_library_cache(pin).parent / REPAIR_LIBRARY_FAILED})"]
    else:
        lines = [f"decomp-repair {label}: not built now (no cargo or no network); the app builds it when it starts"]
    if newer := _newer_release(pin):
        lines.append(f"decomp-repair v{newer} is released (pinned: {label}); run `bash tools/pin_library.sh` "
                     "to test it and move main's pin")
    return lines
