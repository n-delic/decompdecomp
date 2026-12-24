"""A decomp project on disk: what kind it is, what it needs, how to set it up, build a unit and diff it.

Layouts set up automatically:
- manifest:  the project ships `.decomp.wtf.json`: {"game": {"what", "path", "sha1"}, "setup": [[cmd...], ...]}.
- dtk:       GameCube/Wii (and similar) projects from dtk-template: configure.py + config/<version>/config.yml,
             built with ninja; the disc image goes in orig/<version>/.
- configure: other configure.py + ninja projects (many PS2 and DS decomps).
- splat:     N64/PlayStation-style projects (splat yaml + Makefile); the game file goes where the yaml's
             target_path says and is checked against its sha1.
Everything else (CMake, justfiles, custom scripts) is set up by the user following its README; once the build
has produced objdiff.json, decompdecomp takes over. Nearly every project on decomp.dev ends up with one, since
that's how its progress is reported.
"""

from __future__ import annotations

import collections
import functools
import hashlib
import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from decompnet.hostenv import NO_WINDOW, console_python, stop_process_tree

from ..compiler import _link_dir, chosen_compile_dir, project_work_dir
from ..limits import (
    CompilerMemoryWatchdog,
    capped,
    default_cap,
    killed_for_memory,
    popen_in_job,
    release_job,
    stop_group,
)
from ..network import NetworkError
from . import objdiff

STATE = ".decomp-wtf"
# What a project covers (its manifest's `scope`): the game's own code, with the code its set-aside list names (library
# code, middleware, an SDK, the C runtime) kept from agents and out of progress; or the whole program, every function
# open and counted. A manifest without one covers the game's own code, as every project did before there was a choice.
# The scope decides only that: an import analyses the same code whatever it is. Code an older import left out
# altogether (no functions, no source files) a console can bring in later without a new import (Console.unanalysed);
# such a manifest may still say what as `set_aside_unimported`, which nothing reads any more.
GAME, PROGRAM = "game", "program"
SCOPES = (GAME, PROGRAM)
_CONFIG_CACHE: dict[str, tuple] = {}  # objdiff.json path -> (stat key, parsed, units by name)
_CONFIG_LOCK = threading.Lock()
# A working copy (ForkProject.working_copy): what of the project is copied into it, and each copy made by this process
# -> {file: the project's (mtime, size) when it was copied}
COPIED = ("config", "harness", "include", "src", "tools")
COPIED_FILES = (".decomp.wtf.json", "build.ninja", "configure.py", "objdiff.json")
# ... and what's linked instead, too big to copy and never written by a try: the user's copy of the game, and in
# build/<version>/ the original's code as its console's tools split it (PC, Xbox, PS4: target; GameCube, Wii: obj and
# asm; DS: delinks). The rebuilt game isn't there at all
LINKED = ("orig", "extract")
SPLIT = ("target", "obj", "asm", "delinks")
REBUILT = (".exe", ".xbe", ".dol", ".elf", ".rel", ".plf", ".preplf", ".nds", ".xMAP")
_COPIES: dict[Path, dict[str, tuple[int, int]]] = {}
_UNBUILT: set[Path] = set()  # the copies with something in them to build
_COPY_LOCK = threading.Lock()


def _stamp(path: Path) -> tuple[int, int]:
    info = path.stat()
    return info.st_mtime_ns, info.st_size


_ABSOLUTE = re.compile(r"(?:^|\s)(?:/|[A-Za-z]:[\\/])")
_NINJA_DEPS = b"# ninjadeps\n" + struct.pack("<I", 4)


def _in_folder(folder: str) -> re.Pattern:
    """The start of a path in `folder`, with whichever slashes a compiler wrote."""
    return re.compile(r"[\\/]+".join(map(re.escape, re.split(r"[\\/]+", folder))) + r"[\\/]+",
                      re.I if os.name == "nt" else 0)


def _moved_deps(log: bytes, root: re.Pattern, to: str) -> bytes | None:
    """ninja's .ninja_deps with the paths in the folder `root` in the folder `to`. None when it can't be read (another
    version's) or has an absolute path that isn't in `root`. After its header it's records, each a 32-bit size and that
    many bytes: a path, padded with zeros to 4 bytes, and its number; or, with the size's top bit set, what one target
    was built from, all by number."""
    if not log.startswith(_NINJA_DEPS):
        return None
    out, at = [_NINJA_DEPS], len(_NINJA_DEPS)
    while at + 4 <= len(log):
        size = struct.unpack_from("<I", log, at)[0]
        end = at + 4 + (size & 0x7FFFFFFF)
        if end > len(log):  # (cut short by a crash: ninja stops there too)
            break
        record = log[at:end]
        if not size >> 31:
            path, moved = root.subn(lambda _: to, record[4:-4].rstrip(b"\0").decode("utf-8", "surrogateescape"), count=1)
            if not moved and _ABSOLUTE.match(path):
                return None
            data = path.encode("utf-8", "surrogateescape")
            data += bytes(-len(data) % 4)
            record = struct.pack("<I", len(data) + 4) + data + record[-4:]
        out.append(record)
        at = end
    return b"".join(out)


# Agents may only edit source and header files, never the project's build setup, targets or verification.
EDITABLE = re.compile(r"\.(c|cc|cpp|cxx|h|hh|hpp|hxx|inc|inl)$", re.I)
FORBIDDEN_PARTS = {".git", STATE, "orig", "build", "asm", "expected", "tools", "config", ".github", "assets", "bin"}


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class ForkError(NetworkError):
    """Shown to the user or agent as is."""


@dataclass
class Unit:
    name: str
    target: Path | None
    base: Path | None
    source: str | None  # path relative to the project root
    complete: bool
    scratch: dict | None
    options: dict | None = None  # the unit's own objdiff options
    mappings: dict | None = None  # objdiff symbol mappings (target name -> base name)
    auto: bool = False  # split off by dtk because no file covers it (auto_00_80003100_text)


def write_whole(path: Path, text: str) -> None:
    """Write a file whole or not at all, by moving a new one over it: a reader in another thread sees the old text or
    the new, never half. Windows refuses the move while a reader has the file open, so it's tried again for a moment."""
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        for wait in (0.01, 0.05, 0.2, None):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if wait is None:
                    raise
                time.sleep(wait)
    finally:
        tmp.unlink(missing_ok=True)


@functools.lru_cache(maxsize=64)
def _git_env(root: Path) -> dict | None:
    """Commits need an identity: when git has none set up on this computer, commits are by decompdecomp."""
    res = subprocess.run(["git", "config", "user.email"], cwd=root, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    if res.returncode == 0 and res.stdout.strip():
        return None
    who = {"GIT_AUTHOR_NAME": "decompdecomp", "GIT_AUTHOR_EMAIL": "noreply@decompdecomp.invalid"}
    return {**os.environ, **who, "GIT_COMMITTER_NAME": who["GIT_AUTHOR_NAME"], "GIT_COMMITTER_EMAIL": who["GIT_AUTHOR_EMAIL"]}


# dtk-template's configure.py: Object(NonMatching, "path.c"), also over several lines, MatchingFor("GALE01")...
_OBJECT = re.compile(r'\bObject\(\s*(NonMatching|Matching|Equivalent|MatchingFor\([^()]*\))\s*,\s*"([^"]+)"', re.S)
_SRC_DIR = re.compile(r'^\s*config\.src_dir\s*=\s*Path\(\s*"([^"]+)"\s*\)', re.M)
_CHECK = re.compile(r"^build (\S+[/\\]ok): check\b")  # dtk-template writes build\<version>\ok on Windows
# build.ninja's top-level variables (`PY = /path/python`) and rules' commands (`  command = /path/tool ...`): the
# program each runs first (build_problem)
_NINJA_PROGRAM = re.compile(r"^(?:([A-Za-z_][\w.-]*)|\s+command)\s*=\s*(.*)$")
# a line ending in an odd number of $ goes on, on the next line ($$ before it is a dollar): _ninja_lines
_NINJA_CONTINUED = re.compile(r"(?<!\$)(?:\$\$)*\$$")
# ninja's escapes for a space, a colon and a dollar ($PY and ${cc} are variables, left as they are)
_NINJA_ESCAPE = re.compile(r"\$([ :$])")
# A target the build couldn't make: ninja's "FAILED: out.o", make's "make: *** [Makefile:12: out.o] Error 1"
_FAILED = re.compile(r"^FAILED: (.+)$|^make(?:\[\d+\])?: \*\*\* \[(?:[^\]]*?:\d+: )?([^\]]+)\] Error")
# CodeWarrior's linker warns about every FORCEACTIVE symbol and unknown section: harmless, and thousands of lines
_NOISE = re.compile(r"^#{1,3}\s*(mwldeppc\.exe Linker Warning:|FORCEACTIVE symbol|(doesn't )?exist\.\s+Ignored\.|"
                    r"Section '\.note\.split' is unknown)")


def _ninja_lines(text: str) -> list[str]:
    """build.ninja's lines joined the way ninja reads them. ninja_syntax wraps a line past 78 columns at a space,
    even one inside a quoted path, with "$" at the end and the rest indented on the next line (#320): that line
    goes on after the next line's leading spaces (spaces only: a tab stays part of the value). A comment never
    goes on, even one ending in "$": the line after it is a line of its own.
    A line's pieces are kept apart and joined once, when it ends, and only the newest piece is looked at for the
    "$" that carries it on: what came before it ends in an even run of "$" (or none) once its own "$" is taken off,
    so the newest piece alone decides. Joining and searching the whole line again for each piece took a minute for
    a link line of 32,164 objects, about 20,000 pieces, with the interpreter's lock held all the while."""
    lines: list[str] = []
    pieces: list[str] = []  # the line being read, each piece with the "$" that carried it on taken off
    blank = True  # nothing but spaces in the line so far: a "#" now makes it a comment
    for line in text.split("\n"):
        piece = line.lstrip(" ") if pieces else line
        comment = blank and piece.lstrip(" ").startswith("#")
        if not comment and piece.endswith("$") and _NINJA_CONTINUED.search(piece):
            pieces.append(piece[:-1])
            blank = blank and not pieces[-1].strip(" ")
        else:
            pieces.append(piece)
            lines.append("".join(pieces))
            pieces, blank = [], True
    if pieces:  # the file ended on a "$" with no line after it: that "$" stays, as it was
        lines.append("".join(pieces) + "$")
    return lines


def _command_program(command: str) -> str:
    """The program a command line runs first, read the way it runs: ninja undoes its escapes first ($  a space,
    $: a colon, $$ a dollar), then the shell takes the first word, with its quotes ("a path/tool") undone.
    Without the quotes its first word ends at the space of ~/Library/Application Support, where macOS keeps
    this app's toolchains, and a project that builds fine looks broken (#320). A "$ " outside quotes is a
    space the shell splits at, so the word ends there, as it does when the build runs it."""
    word: list[str] = []
    quote = ""
    for c in _NINJA_ESCAPE.sub(r"\1", command):
        if quote:  # inside "..." or '...': spaces don't split the word
            if c == quote:
                quote = ""
            else:
                word.append(c)
        elif c in "'\"":
            quote = c
        elif c.isspace():
            break
        else:  # a variable ninja expands ($PY, ${cc}) stays as it is: not a path to check
            word.append(c)
    return "".join(word)


def _said(out: list[str]) -> str:
    """What a build step said, for agents and the user: what failed, not the warnings after it (dsd's hundreds of
    "[WARN ] No module for relocation" lines came after a compiler's error and pushed it out of the tail)."""
    said = [ln for ln in out if not _NOISE.match(ln) and not ln.lstrip().startswith("[WARN")] or out
    return "\n".join(said[-60:])


_NO_WORK = "ninja: no work to do."  # what ninja says when everything asked for is built
UNIT_SECONDS = 600  # a unit's build, at most (a run of several builds them side by side: the same)
OUTPUT_SECONDS = 30  # after a step ends, how long its output may go on
STALE_OFFSET_NS = 1_000_000_000  # backdate build.ninja by 1 s so even 1-s FS clocks see a newer input


def mark_ninja_stale(root: Path, *inputs: Path) -> None:
    """Keep build.ninja strictly older than `inputs` after writing one: on Windows (15.6 ms clock) or Linux (coarse
    FS ticks), writing file_compilers.json or configure.py right after configure ran can leave both with the same
    mtime, so ninja's generator check (`input > build.ninja`) skips regenerating (#341)."""
    ninja = root / "build.ninja"
    try:
        ninja_st = ninja.stat()
    except OSError:
        return
    newest = max((p.stat().st_mtime_ns for p in inputs if p.exists()), default=0)
    if newest and ninja_st.st_mtime_ns >= newest:
        try:
            os.utime(ninja, ns=(ninja_st.st_atime_ns, max(0, newest - STALE_OFFSET_NS)))
        except OSError:  # a read-only or locked build.ninja skips backdating rather than failing the write
            pass


def _descendants(pid: int) -> list[int]:
    """Every process started under `pid`, by `ps` (Linux and macOS alike)."""
    try:
        listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    children: dict[int, list[int]] = {}
    for line in listed.splitlines():
        p = line.split()
        if len(p) == 2 and p[0].isdigit() and p[1].isdigit():
            children.setdefault(int(p[1]), []).append(int(p[0]))
    found, todo = [], [pid]
    while todo:
        for c in children.get(todo.pop(), []):
            if c not in found:
                found.append(c)
                todo.append(c)
    return found


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _stop_tree(proc: subprocess.Popen) -> None:
    """Stop a build step and every process it started: on Windows the tree; elsewhere every process under it, each
    asked first, then killed. Not just its process group: ninja puts each command in a group of its own, so a
    compiler that ignored being asked outlived the step. The tree is read before anything stops, since a command
    whose ninja is gone has another parent and can't be found from the step any more."""
    if os.name == "nt":
        stop_process_tree(proc)
        return
    tree = _descendants(proc.pid)

    def signal_all(sig: int) -> None:
        for stop in (lambda: os.killpg(proc.pid, sig), *(lambda p=p: os.kill(p, sig) for p in tree)):
            try:
                stop()
            except OSError:
                pass

    signal_all(signal.SIGTERM)
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and (proc.poll() is None or any(_alive(p) for p in tree)):
        time.sleep(0.1)
    signal_all(signal.SIGKILL)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _tool_dirs() -> list[Path]:
    """Where decompdecomp's own build tools (the ninja Python package's ninja) are: beside its Python, or, in the
    Windows setup's bundle (packages installed with --target), in the `bin` folder beside those packages, which the
    bundle's launcher didn't put on PATH."""
    bundled = Path(__file__).resolve().parents[2] / "bin"
    return [Path(sys.executable).parent, *([bundled] if bundled.is_dir() else [])]


def _tool(name: str) -> str | None:
    """A build tool from PATH or from decompdecomp's own environment (the ninja Python package)."""
    found = shutil.which(name)
    if found:
        return found
    exe = f"{name}.exe" if os.name == "nt" else name
    return next((str(d / exe) for d in _tool_dirs() if (d / exe).exists()), None)


# #97: a public dtk project hashes the files it was built from, and some of those (a main.dol made from an ELF,
# a .rel module) aren't on the retail disc. dtk stops at the hash; say what it means and what the user can do.
_HASH_MISMATCH = re.compile(r"Hash mismatch: expected ([0-9a-fA-F]+)(?:\.{3}|…)?, but was ([0-9a-fA-F]+)", re.I)
_DTK_OBJECT = re.compile(r"While (?:loading|processing) object '([^']+)'")


def _hash_mismatch(tail: str) -> str | None:
    """What dtk's file hash mismatch means for the user, or None when this failure isn't one."""
    m = _HASH_MISMATCH.search(tail)
    if m is None:
        return None
    objects = _DTK_OBJECT.findall(tail[:m.start()])  # the file just before the hash: the one dtk was loading
    if not objects:
        return None
    obj, (expected, got) = objects[-1], m.groups()
    return (f"your copy's {obj} isn't the one this project was built against (the project expects hash "
            f"{expected[:8]}..., yours is {got[:8]}...). Your dump is likely fine: some projects are set up from "
            "files that aren't on the retail disc (check the project's README for which file and where it comes "
            "from). Or start the game from your own copy instead: choose New project → Open a game file.")


MADE_FROM_MAX = 2000  # targets followed up from a build's failures (failed_units): a few levels in practice
QUERY_BATCH = 50  # targets per `ninja -t query`
# never_defined: macros compilers define themselves without a leading underscore (IDO's, on SGI and N64 code; the
# pinned KMC GCC 2.7.2's MACH, EE-GCC 2.96's R5900, read off their `-dM -E`; Windows projects' own WIN32), where the
# project's files may never mention them
PREDEFINED = {"LANGUAGE_C", "LANGUAGE_ASSEMBLY", "MIPSEB", "MIPSEL", "R3000", "R4000", "R5900", "MACH", "WIN32",
              "WIN64"}
SOURCE_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".cp", ".h", ".hh", ".hpp", ".hxx", ".inc", ".inl"}
BUILD_SUFFIXES = {".py", ".ninja", ".mk", ".json", ".toml", ".yml", ".yaml", ".cmake", ".sh", ".bat", ".ps1", ".lcf", ".ld"}
BUILD_FILES = {"Makefile", "makefile", "GNUmakefile", "CMakeLists.txt"}
NOT_SEARCHED = {".git", "build", "orig", "extract", "node_modules", STATE}
GENERATED_DIRS = {"build"}  # of NOT_SEARCHED, where the build writes headers of its own (never_defined reads those)
HEADER_SUFFIXES = {".h", ".hh", ".hpp", ".hxx", ".inc", ".inl"}
SEARCH_MAX = 16 << 20  # bigger files aren't sources or build files


def project_macro(name: str) -> bool:
    """Whether a macro may be the project's own rather than the compiler's: those start with "_", have lowercase
    letters (`mips`, `unix`) or are known ones (PREDEFINED)."""
    return not name.startswith("_") and name == name.upper() and name not in PREDEFINED


def keep_going(cmd: list[str]) -> list[str]:
    """A build command told to go on past sources that don't compile: ninja's -k 0, make's -k. Left as it is when it
    already has one (`-k 0`, `-k0`, `--keep-going`), or isn't ninja or make."""
    if not cmd:
        return cmd
    stem = Path(cmd[0]).stem.lower()
    has = any(a.startswith("-k") or a.startswith("--keep-going") for a in cmd[1:])
    if stem.startswith("ninja") and not has:
        return [cmd[0], "-k", "0", *cmd[1:]]
    if stem in ("make", "gmake", "mingw32-make") and not has:
        return [cmd[0], "-k", *cmd[1:]]
    return cmd


def _ninja_where(args: list[str]) -> list[str]:
    """Of a project's ninja arguments (objdiff.json `custom_args`), the ones that say which build it is: `-f FILE`
    and `-C DIR`, apart or joined (`-fother.ninja`). Targets and the rest (`-j8`, `all_source`) aren't a query's."""
    out, i = [], 0
    while i < len(args):
        a = str(args[i])
        if a in ("-f", "-C") and i + 1 < len(args):
            out += [a, str(args[i + 1])]
            i += 1
        elif a[:2] in ("-f", "-C") and len(a) > 2:
            out.append(a)
        i += 1
    return out


def _query_outputs(text: str) -> set[str]:
    """The targets under "outputs:" in `ninja -t query`'s answer: what each queried target is an input of."""
    found, section = set(), ""
    for line in text.splitlines():
        if not line.startswith(" "):
            section = ""  # the next queried target
        elif not line.startswith("    "):
            section = line.strip().split(":")[0]  # "input", "outputs", "validations"
        elif section == "outputs":
            found.add(line.strip())
    return found


class ForkProject:
    def __init__(self, root: Path, platform: str = ""):
        self.root = Path(root)
        self.platform = platform
        self.home: Path | None = None  # a working copy's project (working_copy)
        (self.root / STATE).mkdir(parents=True, exist_ok=True)

    def _game_consoles(self):
        """The named console, or each console's file preparation when a public project's platform is unknown."""
        from .. import consoles

        platform = self.detect_platform()
        return [consoles.get(platform)] if platform else consoles.startable()

    # ------------------------------------------------------------------ the working copy

    @property
    def builds_in_copy(self) -> bool:
        """Whether the app builds this project in a copy in the temp folder (working_copy)."""
        from .. import consoles

        manifest = self.manifest or {}
        return (manifest.get("created") == "from scratch" and consoles.get(manifest.get("platform")).builds_in_temp
                and (self.root / "build.ninja").is_file()
                and any((self.root / "build" / str(manifest.get("version")) / d).is_dir() for d in SPLIT))

    def _copy(self, at: Path) -> "ForkProject":
        copy = ForkProject(at, self.platform)
        copy.home = self.root
        return copy

    def current_copy(self, as_it_is: bool = False) -> "ForkProject | None":
        """The working copy when it's there, with nothing to copy or build first. `as_it_is`: whatever changed since."""
        with _COPY_LOCK:
            at = project_work_dir(self.root)
            if at not in _COPIES or not (at / "build.ninja").is_file():
                return None
            if not as_it_is and (at in _UNBUILT or self._project_files() != _COPIES[at]
                                 or not all((at / rel).exists() for rel in _COPIES[at])):
                return None
        return self._copy(at)

    def working_copy(self) -> tuple["ForkProject", bool] | None:
        """This project as a copy in the temp folder, where the app builds: (the copy, whether something in it has to
        be built: copy_built says it was), or None with no room for one. A search builds every variant it tries, and
        each one wrote the source file, the object and ninja's log on the disk. The project gets a file when it's kept
        (save); its objects stay in the copy. A copy starts with the project's objects and ninja's log, so only what's
        out of date is built, and what changed in the project since the last call is copied again: no try may be under
        way in it then (ForkEngine.work). A RAM disk is empty after a restart: then the copy is made again."""
        with _COPY_LOCK:
            at, new = None, False
            try:
                at = project_work_dir(self.root)
                new = at not in _COPIES or not (at / "build.ninja").is_file()
                if new:
                    self._start_copy(at, Path("build") / str(self.manifest["version"]))
                if self._copy_changes(at) or new:
                    _UNBUILT.add(at)
            except BaseException as e:
                if new:  # half a copy would keep the room it ran out of
                    _COPIES.pop(at, None)
                    shutil.rmtree(at, ignore_errors=True)
                if isinstance(e, OSError):
                    return None
                raise
            return self._copy(at), at in _UNBUILT

    def copy_built(self) -> None:
        """What changed in this working copy is built."""
        with _COPY_LOCK:
            _UNBUILT.discard(self.root)

    def _start_copy(self, at: Path, built: Path) -> None:
        _COPIES.pop(at, None)
        shutil.rmtree(at)
        shutil.copytree(self.root / built, at / built, ignore=lambda folder, names: [
            n for n in names if n.endswith(REBUILT) or Path(folder) == self.root / built and n in SPLIT])
        for rel in (*LINKED, *(built / d for d in SPLIT)):
            if (self.root / rel).is_dir():
                _link_dir(self.root / rel, at / rel)
        if (self.root / ".ninja_log").is_file():
            shutil.copy2(self.root / ".ninja_log", at / ".ninja_log")
        self._start_deps(at, built)
        _COPIES[at] = {}

    def _start_deps(self, at: Path, built: Path) -> None:
        """The headers each object was built from, as ninja knows them, in a new copy. CodeWarrior says them by absolute
        path, the project's: a header changed in the copy then rebuilt nothing, and an edit that broke every file was
        kept. They're the copy's own here; with a path that isn't known to be the project's (a project that was moved),
        the record is left out, and what it's about is built again."""
        root = _in_folder(str(self.root.resolve()))
        for d in (at / built).rglob("*.d"):  # (DS: read by each run of ninja)
            text = root.sub("", d.read_text(encoding="utf-8", errors="surrogateescape"))
            if _ABSOLUTE.search(text):
                d.unlink()
            else:
                d.write_text(text, encoding="utf-8", errors="surrogateescape")
        if (self.root / ".ninja_deps").is_file():  # (GameCube, Wii: ninja's own record)
            moved = _moved_deps((self.root / ".ninja_deps").read_bytes(), root, f"{at.as_posix()}/")
            if moved is not None:
                (at / ".ninja_deps").write_bytes(moved)

    def _project_files(self, link_into: Path | None = None) -> dict[str, tuple[int, int]]:
        """What a working copy has copied of the project -> (mtime, size). `link_into`: the copy, to make its folders and
        its links to folders that are links here (an SDK's headers)."""
        found = [name for name in COPIED_FILES if (self.root / name).is_file()]
        for top in COPIED:
            for folder, dirs, files in os.walk(self.root / top):
                here = Path(folder).relative_to(self.root)
                links = [d for d in dirs if (p := self.root / here / d).is_symlink() or p.is_junction()]
                if link_into is not None:
                    (link_into / here).mkdir(exist_ok=True)
                    for name in links:
                        if not (link_into / here / name).exists():
                            _link_dir(self.root / here / name, link_into / here / name)
                dirs[:] = [d for d in dirs if d != "__pycache__" and d not in links]
                found += [(here / name).as_posix() for name in files]
        return {rel: _stamp(self.root / rel) for rel in found}

    def _copy_changes(self, at: Path) -> bool:
        """Bring the copy up to date with the project's files; whether any changed. One changed only in the copy stays
        as it is."""
        seen, now = _COPIES[at], self._project_files(link_into=at)
        stale = [rel for rel in now if seen.get(rel) != now[rel] or not (at / rel).exists()]
        for rel in stale:
            shutil.copy2(self.root / rel, at / rel)
        gone = seen.keys() - now.keys()
        for rel in gone:
            (at / rel).unlink(missing_ok=True)
        _COPIES[at] = now
        return bool(stale or gone)

    def take(self, rel: str) -> None:
        """In a working copy: the project's file again, when it was changed there since it was copied, so that saving
        a try never writes over someone's edit. The caller holds the file (its unit's lock, or the tree)."""
        if self.home is None:
            return
        with _COPY_LOCK:
            seen, theirs = _COPIES.get(self.root, {}), self.home / rel
            if theirs.is_file() and seen.get(rel) != (now := _stamp(theirs)):
                (self.root / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(theirs, self.root / rel)
                seen[rel] = now

    def save(self, paths: list[str]) -> "ForkProject":
        """A working copy's files (relative to the root) written in the project, with the build files the app reads
        when they changed too: all of them, or none when one can't be. A build.ninja that names the copy's folder (DS)
        isn't one: with the copy gone it would build nothing, and the project's own build writes it again when it has
        to. Returns the project. The project itself: nothing to do."""
        if self.home is None:
            return self
        home, changes = self.home.resolve(), []  # (the project's file, its new copy or None: gone, what it was)
        with _COPY_LOCK:
            seen = _COPIES.setdefault(self.root, {})
            ninja = self.root / "build.ninja"
            own = ninja.is_file() and self.root.name.encode() in ninja.read_bytes()
            files = {rel: (home / rel).resolve() for rel in (*paths, *([] if own else ["build.ninja"]), "objdiff.json")}
            for rel, saved in files.items():
                if home not in saved.parents:  # (never silently unsaved)
                    raise ForkError(f"{rel} is outside the project")
            done = 0
            try:
                for rel, saved in files.items():
                    mine, old = self.root / rel, saved.read_bytes() if saved.is_file() else None
                    if not mine.exists():
                        if old is not None:
                            changes.append((saved, None, old))
                    elif mine.read_bytes() != old:
                        saved.parent.mkdir(parents=True, exist_ok=True)
                        changes.append((saved, saved.with_name(f".{saved.name}.new"), old))
                        shutil.copy(mine, changes[-1][1])
                for saved, new, _ in changes:
                    done += 1
                    if new is None:
                        saved.unlink()
                    else:
                        os.replace(new, saved)
            except BaseException:
                for saved, new, old in changes[:done]:
                    if old is None:
                        saved.unlink(missing_ok=True)
                    elif not saved.is_file() or saved.read_bytes() != old:
                        saved.write_bytes(old)
                for _, new, _ in changes:
                    if new is not None:
                        new.unlink(missing_ok=True)
                for rel, saved in files.items():  # the copy takes the project's again
                    seen.pop(rel, None)
                    if not saved.is_file():
                        (self.root / rel).unlink(missing_ok=True)
                raise
            for rel, saved in files.items():
                if saved.is_file():
                    seen[Path(rel).as_posix()] = _stamp(saved)
                else:
                    seen.pop(Path(rel).as_posix(), None)
        return ForkProject(self.home, self.platform)

    # ------------------------------------------------------------------ what is it

    @property
    def manifest(self) -> dict | None:
        p = self.root / ".decomp.wtf.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None

    def update_manifest(self, **keys) -> dict:
        """Change keys of `.decomp.wtf.json` (a None removes one), keeping the rest; returns the new manifest. The file
        is replaced whole, never rewritten in place: the consoles' steps at the app's start (Console.on_start) change
        it while requests read it, and a request must never see it empty."""
        manifest = self.manifest or {}
        for k, v in keys.items():
            if v is None:
                manifest.pop(k, None)
            else:
                manifest[k] = v
        write_whole(self.root / ".decomp.wtf.json", json.dumps(manifest, indent=2))
        return manifest

    @property
    def scope(self) -> str:
        """What the project covers (SCOPES): PROGRAM only when its manifest says so."""
        return PROGRAM if (self.manifest or {}).get("scope") == PROGRAM else GAME

    def kind(self) -> str:
        """What kind of build the project has: decompdecomp's own manifest, dtk-template, a configure.py, splat
        with a Makefile, an objdiff.json alone, or something else."""
        if self.manifest:
            return "manifest"
        if (self.root / "configure.py").exists() and list(self.root.glob("config/*/config.yml")):
            return "dtk"
        if (self.root / "configure.py").exists():
            return "configure"
        if self._splat_yaml() and (self.root / "Makefile").exists():
            return "splat"
        if (self.root / "objdiff.json").exists():
            return "objdiff"
        return "custom"

    def readme(self, limit: int = 70) -> str:
        """The README's build/setup section (plain text, from the repository: untrusted, display only)."""
        for name in ("README.md", "README.MD", "readme.md", "README.rst", "README.txt", "README"):
            p = self.root / name
            if p.exists():
                lines = p.read_text(errors="replace", encoding="utf-8").splitlines()
                break
        else:
            return ""
        def heading(i: int) -> bool:  # markdown "# Title" or an underlined (setext/rst) title, not a badge row
            if "![" in lines[i] or "[!" in lines[i]:
                return False
            if lines[i].lstrip().startswith("#"):
                return True
            return bool(lines[i].strip()) and i + 1 < len(lines) and bool(re.fullmatch(r"\s*[=-]{3,}\s*", lines[i + 1]))

        wanted = re.compile(r"build|setup|set up|getting started|usage|install|requirements|prerequisite", re.I)
        start = next((i for i in range(len(lines)) if heading(i) and wanted.search(lines[i])), 0)
        return "\n".join(lines[start:start + limit]).strip()

    def versions(self) -> list[str]:
        return sorted(p.parent.name for p in self.root.glob("config/*/config.yml"))

    def _splat_yaml(self) -> Path | None:
        for p in sorted(self.root.glob("*.yaml")) + sorted(self.root.glob("config/*.yaml")) + sorted(self.root.glob("config/**/*.yaml")):
            try:
                text = p.read_text(errors="replace", encoding="utf-8")
            except OSError:
                continue
            if "segments:" in text and "options:" in text:
                return p
        return None

    def _splat_yaml_for_version(self, version: str | None) -> Path | None:
        """Select the Splat config named by Make; never guess from sorted YAML files."""
        candidates = []
        for path in sorted(self.root.glob("*.yaml")) + sorted(self.root.glob("config/**/*.yaml")):
            try:
                text = path.read_text(errors="replace", encoding="utf-8")
            except OSError:
                continue
            if "segments:" in text and "options:" in text:
                candidates.append(path)
        if not version:
            if len(candidates) > 1:
                raise ForkError("This project has several Splat configs; select a build version before generating objdiff.")
            return candidates[0] if candidates else None
        if not re.fullmatch(r"[A-Za-z0-9._-]+", version):
            raise ForkError("The selected build version is not a safe Splat version name.")
        makefile = self.root / "Makefile"
        if not makefile.is_file():
            return None
        make = makefile.read_text(errors="replace", encoding="utf-8")
        basename = re.search(r"^BASENAME\s*[:?]?=\s*([A-Za-z0-9_-]+)\s*$", make, re.M)
        paths = []
        if basename and "config/$(VERSION)/$(BASENAME).$(VERSION).yaml" in make:
            paths.append(self.root / "config" / version / f"{basename[1]}.{version}.yaml")
        if basename and "$(BASENAME).$(VERSION).yaml" in make:
            paths.append(self.root / f"{basename[1]}.{version}.yaml")
        if "decompressed.$(VERSION).yaml" in make:
            paths.append(self.root / f"decompressed.{version}.yaml")
        selected = [p for p in paths if p in candidates]
        if len(selected) != 1:
            raise ForkError(f"Could not identify the Splat config Make uses for version {version}.")
        return selected[0]
    def detect_platform(self) -> str:
        """Use the declared platform, or read it from a Splat config without running project code."""
        if self.platform:
            return self.platform
        if value := (self.manifest or {}).get("platform"):
            return value
        path = self._splat_yaml()
        if path is None:
            return ""
        import yaml

        try:
            config = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, yaml.YAMLError):
            return ""
        options = config.get("options") if isinstance(config, dict) else None
        value = options.get("platform") if isinstance(options, dict) else None
        if not isinstance(value, str):
            return ""
        from .. import consoles

        console = consoles.get(value.strip().lower())
        return console.id if console.id in {c.id for c in consoles.CONSOLES} else ""

    def fork_game_versions(self) -> dict[str, str]:
        """Original game hashes, when the project's console recognizes versioned public builds."""
        from .. import consoles

        return consoles.get(self.detect_platform()).fork_game_versions(self)

    def default_game_version(self) -> str | None:
        """The default build version, when the project's console recognizes its version layout."""
        from .. import consoles

        return consoles.get(self.detect_platform()).default_fork_game_version(self)

    def _inside(self, rel: str) -> str | None:
        """`rel` as a clean path inside the project, or None if it points outside or is a template."""
        if not rel or "__" in rel or "$" in rel or "{" in rel:
            return None
        p = (self.root / rel).resolve()
        if self.root.resolve() not in p.parents:
            return None
        out = Path(os.path.relpath(p, self.root.resolve())).as_posix()
        return out + "/" if rel.endswith("/") else out

    def needs(self, version: str | None = None) -> dict:
        """What the user has to provide: {"what", "path" (None: set up by hand), "sha1", "help", "auto"}."""
        kind = self.kind()
        manual = {"what": "your copy of the game", "path": None, "sha1": None, "auto": False,
                  "help": "This project has its own setup. Follow its README in a terminal, in the project folder; "
                          "once its build has produced objdiff.json, click Check again."}
        if kind == "manifest":
            g = self.manifest.get("game", {})
            path = self._inside(g.get("path", ""))
            return {"what": g.get("what", "your copy of the game"), "path": path, "sha1": g.get("sha1"),
                    "help": g.get("help", ""), "auto": path is not None}
        if kind == "dtk":
            v = version or (self.versions()[0] if self.versions() else "")
            return {"what": "your copy of the game's disc (ISO, GCM, RVZ, WIA, WBFS, CISO, NFS or GCZ)",
                    "path": f"orig/{v}/", "sha1": None, "auto": True,
                    "help": f"Version {v}. The build checks the disc's main executable against the project's hash."}
        if kind == "configure":
            v = version or ""
            if v and (self.root / "orig" / v).is_dir():
                return {"what": "your copy of the game (see the README for the exact file)", "path": f"orig/{v}/",
                        "sha1": None, "auto": True, "help": "The build checks the game against the project's hashes."}
            return manual
        if kind == "splat":
            from .. import consoles

            if need := consoles.get(self.detect_platform()).fork_game_need(self, version):
                return need
            y = self._splat_yaml().read_text(errors="replace", encoding="utf-8")
            target = re.search(r"^\s*target_path:\s*['\"]?([^'\"\n#]+)", y, re.M)
            base = re.search(r"^\s*base_path:\s*['\"]?([^'\"\n#]+)", y, re.M)
            sha1 = re.search(r"^sha1:\s*['\"]?([0-9a-fA-F]{40})", y, re.M)
            path = target.group(1).strip() if target else ""
            yaml_dir = os.path.relpath(self._splat_yaml().parent, self.root)
            if path and base:
                path = str(Path(yaml_dir) / base.group(1).strip() / path)
            path = self._inside(path) if path else None
            if path is None:
                return manual
            digest = sha1.group(1).lower() if sha1 else None
            help_text = next((hint for console in self._game_consoles()
                              if (hint := console.fork_game_help(path, digest))), None)
            return {"what": f"your copy of the game ({Path(path).name})", "path": path,
                    "sha1": digest, "auto": True,
                    "help": help_text or "Checked against the sha1 in the project's splat config. A PlayStation "
                                         "disc image works too: the file is taken from it."}
        return manual

    # ------------------------------------------------------------------ setup

    def place_game(self, src: Path, filename: str, version: str | None = None, move: bool = False) -> Path:
        """Put the user's game file where the project expects it, checking its sha1 when the project has one.
        Works from a file on disk, so multi-gigabyte discs are never read into memory."""
        need = self.needs(version)
        if not need["path"]:
            raise ForkError("decompdecomp doesn't know where this project expects the game; follow its README")
        src = Path(src)
        if not need["path"].endswith("/"):
            from ..rom import RomError

            dest = self.root / need["path"]
            if src.resolve() == dest.resolve():
                if not need.get('sha1') or _sha1(src) == need['sha1']:
                    return dest
                try:
                    for console in self._game_consoles():
                        if console.prepare_fork_game(src, dest, need['sha1'], move=False):
                            return dest
                except RomError as error:
                    raise ForkError(str(error)) from error
                raise ForkError("the game already in this project does not match its expected SHA-1")
            try:
                for console in self._game_consoles():
                    if console.prepare_fork_game(src, dest, need.get("sha1"), move=move):
                        return dest
            except RomError as error:
                raise ForkError(str(error)) from error
        if need.get("sha1") and _sha1(src) != need["sha1"]:
            inner = self._from_disc(src.read_bytes(), Path(need["path"]).name) if src.stat().st_size < 1 << 30 else None
            if inner is None or hashlib.sha1(inner).hexdigest() != need["sha1"]:
                raise ForkError("that file isn't the version this project decompiles (its sha1 doesn't match the "
                                "project's); check the README for the exact version")
            dest = self.root / need["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(inner)
            return dest
        dest = self.root / need["path"]
        if need["path"].endswith("/"):
            dest.mkdir(parents=True, exist_ok=True)
            dest = dest / (Path(filename).name or "game.iso")
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
        if move:
            shutil.move(str(src), dest)
        else:
            try:
                os.link(src, dest)  # no second copy of a big disc when it's on the same drive
            except OSError:
                shutil.copyfile(src, dest)
        return dest

    @staticmethod
    def _from_disc(data: bytes, name: str) -> bytes | None:
        """A file (e.g. SLUS_013.95) taken from a PlayStation disc image (ISO 9660)."""
        from ..consoles.ps2 import disc

        if not disc.is_disc(data):
            return None
        try:
            return disc._Disc(data).find(name)
        except (ValueError, IndexError, KeyError):
            return None

    def setup_commands(self, version: str | None = None) -> list[list[str]]:
        """The commands that set the project up for a version of its game, as its kind of build does it."""
        kind = self.kind()
        if kind == "manifest":
            m = self.manifest
            cmds = m.get("setup", [])
            if m.get("created") == "from scratch" and cmds:  # point at this computer's tools, not the creator's
                from .. import consoles

                args = consoles.get(m.get("platform")).tool_args()
                first = cmds[0]
                keep = next((i for i, c in enumerate(first) if c.startswith("--")), len(first))
                cmds = [[*first[:keep], *args], *cmds[1:]]
            return [[sys.executable if c in ("python", "python3") else c for c in cmd] for cmd in cmds]
        if kind == "dtk":
            cmd = [sys.executable, "configure.py"]
            if version and len(self.versions()) > 1:
                cmd += ["--version", version]
            return [cmd, [_tool("ninja") or "ninja"]]
        if kind == "configure":
            return [[sys.executable, "configure.py"], [_tool("ninja") or "ninja"]]
        if kind == "splat":
            make = (self.root / "Makefile").read_text(errors="replace", encoding="utf-8")
            chosen = [f"VERSION={version}"] if version and self.fork_game_versions() else []
            steps = [["make", *chosen, t] for t in ("setup", "extract") if re.search(rf"^{t}\s*:", make, re.M)][:1]
            return steps + [["make", *chosen, f"-j{os.cpu_count() or 4}"]]
        if kind == "objdiff":
            cfg = self.objdiff_config()
            return [[cfg.get("custom_make") or "make", *cfg.get("custom_args", [])]]
        raise ForkError("decompdecomp can't tell how to build this project; follow its README, then refresh")

    def run(self, cmd: list[str], log=print, timeout: float = 3600, failed: list[str] | None = None,
            platform: str | None = None, stopped: list[bool] | None = None) -> tuple[bool, str]:
        """Run a build step in the project. Targets the build reports as failed (ninja's FAILED:, make's Error lines)
        are added to `failed`. `platform`: its console, for a project whose manifest isn't written yet (its import's
        first build: a game built with Visual C++ 2017 then built without wine's settings). `stopped` gets True when
        the step was stopped before its end (out of time or memory): the targets it named are only the ones it got
        to then."""
        code, out, hints = self._execute(cmd, log, timeout, failed, platform, stopped)
        return code == 0, _said(out) + ("\n\n" + hints if hints else "")

    def _execute(self, cmd: list[str], log, timeout: float, failed: list[str] | None,
                 platform: str | None = None, stopped: list[bool] | None = None) -> tuple[int | None, list[str], str]:
        """Run a build step: (its exit code, None when it couldn't start or ran out of time; every line it printed,
        or why it didn't run; what buildhelp.explain makes of a failure, or ""). `platform`: as in run. The time
        limit holds while the step still prints, or hangs with its output open, and stops it with everything it
        started: its output used to be read to the end before the limit was looked at, so a compiler that never
        finished on an agent's code (stuck under wibo, or CodeWarrior looping on one #pragma) kept the build, and
        the project's build lock, for hours (#114, whose fix this is)."""
        env = dict(os.environ)
        env["PATH"] = os.pathsep.join([*(str(d) for d in _tool_dirs()), env.get("PATH", "")])
        # what its console's builds need (Console.build_env)
        if (platform := (self.manifest or {}).get("platform") or platform):
            from .. import consoles

            env.update(consoles.get(platform).build_env())
        # The compilers' own temporary files (Visual C++ writes several for each file) go in the compile folder: they
        # were over a third of what a permuter's try wrote to the disk. Only for a game started from scratch, whose
        # build steps are decompdecomp's: a fork's can put anything there, however big, or run programs from it.
        if (self.manifest or {}).get("created") == "from scratch" and (folder := chosen_compile_dir()):
            env.update(dict.fromkeys(("TMPDIR", "TEMP", "TMP"), folder))
        env["NINJA_STATUS"] = "[%f/%t] "  # (ninja's own: its progress lines are what a run of units is read by)
        # found on that PATH (decompdecomp's own ninja): Linux looks a command up there itself, Windows only in this
        # process's PATH, where decompdecomp's environment isn't when it's installed
        executable = sys.executable if cmd[0] in ("python", "python3") else shutil.which(cmd[0], path=env["PATH"]) or cmd[0]
        cmd = [console_python(executable), *cmd[1:]]  # not pythonw.exe: its tools' compilers would flash consoles
        log("$ " + " ".join(Path(c).name if i == 0 else c for i, c in enumerate(cmd)))
        try:
            # (in a process group of its own off Windows, and paused into a Job Object on Windows, so a step stopped
            # at its limit takes every compiler it starts with it: #228, #403)
            proc = popen_in_job(capped(cmd), cwd=self.root, env=env, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors="replace", encoding="utf-8",
                                creationflags=NO_WINDOW, start_new_session=os.name != "nt")
        except FileNotFoundError:
            return None, [f"{cmd[0]} isn't installed"], ""
        out, seen, quiet = [], collections.Counter(), [0]

        def read() -> None:
            for line in proc.stdout:
                line = line.rstrip()
                out.append(line)
                if failed is not None and (m := _FAILED.match(line)):
                    failed.extend(t for t in (m.group(1) or m.group(2)).split()
                                  if t not in failed and not t.startswith("[code="))
                seen[line] += 1
                if seen[line] > 2 or _NOISE.match(line):  # the same line again, or CodeWarrior's linker chatter
                    quiet[0] += 1
                elif len(out) <= 400 or len(out) % 50 == 0:
                    log(line)

        reader = threading.Thread(target=read, daemon=True, name="build-output")
        reader.start()
        # (macOS: the whole build's memory, as its systemd scope caps it on Linux; limits.py's docstring)
        watchdog = CompilerMemoryWatchdog(proc, limit=default_cap(), whole_tree=True)
        try:
            with watchdog:
                code = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            stop_group(proc, watchdog.seen)  # what's still in its session or job, its own parent gone too
            _stop_tree(proc)  # ninja and the compiler it started: killing ninja alone left the compiler running
            reader.join(OUTPUT_SECONDS)
            release_job(proc)
            said = [ln for ln in list(out) if not _NOISE.match(ln)][-40:]
            if stopped is not None:
                stopped.append(True)
            return None, [*said, f"stopped: the build didn't finish in {timeout:.0f} seconds, so it was stopped with "
                                 "everything it started. A compiler that never finishes on this code is the usual "
                                 "cause: change the code that was just added."], ""
        reader.join(OUTPUT_SECONDS)  # (the step is over: its output ends with it, or soon after)
        if reader.is_alive():
            # The step ended, but something it started still holds its output: stopped, so it doesn't run on with
            # nobody waiting for it; the step's own exit code stands (#228: a build that succeeded was waited on
            # for the rest of its hour, then failed as out of time).
            stop_group(proc, watchdog.seen)
            reader.join(OUTPUT_SECONDS)
        release_job(proc)
        if watchdog.exceeded:
            code = 1
            out.append(watchdog.message())
        if stopped is not None and (watchdog.exceeded or killed_for_memory(code)):
            stopped.append(True)
        lines = list(out)  # (what was read: a reader still going adds to its own list, not this one)
        if quiet[0]:
            log(f"({quiet[0]} repeated lines and linker warnings not shown)")
        if killed_for_memory(code):
            lines.append("stopped: it used more memory than decompdecomp allows a single tool, so it was stopped "
                         "before it could slow down or freeze your computer")
        hints = ""
        if code:
            from .buildhelp import explain

            if hints := explain(self.root, executable, "\n".join(lines)):
                log(hints)
        return code, lines, hints

    def unpack_disc(self, version: str | None, log=print) -> int:
        """A dtk project that reads an extracted disc (orig/<version>/sys/main.dol, files/...) instead of the disc
        image: copy the files its config names out of the user's disc image with decompdecomp's own dtk, as the README's
        "extract the disc with Dolphin" step would. Returns how many files were copied."""
        if self.kind() != "dtk" or not version:
            return 0
        cfg, orig = self.root / "config" / version / "config.yml", self.root / "orig" / version
        if not cfg.is_file() or not orig.is_dir():
            return 0
        text = cfg.read_text(errors="replace", encoding="utf-8")
        if re.search(r"^\s*object_base\s*:", text, re.M):
            return 0  # this dtk reads the disc image itself
        wanted = sorted({m.group(1) for m in re.finditer(rf"orig/{re.escape(version)}/([^\s'\"#,\]]+)", text)})
        missing = [w for w in wanted if not w.endswith("/") and ".." not in w and not (orig / w).exists()]
        if not missing:
            return 0
        from ..consoles.gc_wii import scratch as dtk  # dtk projects are GameCube and Wii ones

        discs = [(p, dtk.disc_id(p)) for p in sorted(orig.iterdir()) if p.is_file() and p.stat().st_size > 1 << 20]
        discs = [(p, gid) for p, gid in discs if gid]
        disc = next((p for p, gid in discs if gid == version), None) or (discs[0][0] if len(discs) == 1 else None)
        if disc is None:
            return 0  # no disc image here (or only other versions): the project's own error says what's missing
        log(f"taking the {len(missing)} files the project reads out of your disc image ({disc.name})")
        by_dir: dict[str, list[str]] = {}
        for w in missing:
            by_dir.setdefault(str(Path(w).parent), []).append(w)
        for parent, files in by_dir.items():
            dtk.vfs_copy(disc, files, orig / parent)
        return len(missing)

    def setup(self, version: str | None = None, log=print) -> None:
        """Set the project up for the user's copy of the game: unpack it, run the setup commands, and build
        every source once so objdiff can measure each unit."""
        self.unpack_disc(version, log=log)
        for cmd in self.setup_commands(version):
            ok, tail = self.run(cmd, log=log)
            if not ok and cmd[0] != "make":  # a Makefile build often fails on purpose until things match
                mismatch = _hash_mismatch(tail)
                if mismatch:  # #97: a dtk project built from a file that isn't on the retail disc
                    raise ForkError(f"{mismatch}\n{tail}")
                raise ForkError(f"setup step failed: {' '.join(cmd)}\n{tail}")
        if (self.root / "objdiff.json").exists() and self._all_source():
            log("compiling every source file, so objdiff can measure each one (some work in progress may not compile)")
            self.build_all(log=log)
        if not (self.root / "objdiff.json").exists():
            self.generate_objdiff(version=version, log=log)
        if not (self.root / "objdiff.json").exists():
            raise ForkError("the project built, but has no objdiff.json, so decompdecomp can't measure matches. "
                            "Some projects generate it with an extra step; check the README.")

    def generate_objdiff(self, version: str | None = None, log=print) -> bool:
        """Create missing, ROM-verified references for a supported Splat layout."""
        if (self.root / "objdiff.json").exists():
            return False
        path = self._splat_yaml_for_version(version)
        if path is None:
            return False
        import yaml
        from elftools.common.exceptions import ELFError

        from .. import consoles, toolchains

        try:
            config = yaml.safe_load(path.read_text(encoding="utf-8"))
            if not isinstance(config, dict) or not isinstance(config.get("options"), dict):
                raise ForkError("automatic objdiff setup needs a supported Splat configuration")
            return consoles.get(config["options"].get("platform")).generate_objdiff(
                self, path, config, version=version, log=log)
        except (OSError, ValueError, ELFError, yaml.YAMLError, subprocess.TimeoutExpired,
                toolchains.ToolchainError) as error:
            raise ForkError(f"automatic objdiff setup could not finish: {error}. Check the project's setup manually.") from None

    def build_problem(self) -> str | None:
        """Why the project's build can't run on this computer as it is, or None: no objdiff.json, or a program the
        generated build.ninja runs by absolute path (its interpreter, a tool) that isn't there. A project folder
        copied from another home kept /home/olduser/.local/share/uv/tools/decompnet/bin/python in its build.ninja,
        and every compile failed with "/bin/sh: 1: ...: not found" until its setup ran again."""
        if not (self.root / "objdiff.json").exists():
            return "the project has no objdiff.json (its setup didn't finish)"
        ninja = self.root / "build.ninja"
        if not ninja.is_file():
            return None
        missing: list[str] = []
        try:
            text = ninja.read_text(errors="replace", encoding="utf-8")
        except OSError as e:
            return f"build.ninja can't be read: {e}"
        for line in _ninja_lines(text):  # wrapped lines joined back first (#320)
            m = _NINJA_PROGRAM.match(line)
            if m is None:
                continue
            prog = _command_program(m.group(2))
            # (a folder path, /home/...: not an MSVC flag like /O2 or /DNDEBUG)
            if re.match(r"^/[^/\s]+/", prog) and prog not in missing and not Path(prog).exists():
                missing.append(prog)
        if missing:
            return (f"build.ninja runs {', '.join(missing[:3])}, which {'is' if len(missing) == 1 else 'are'} not on "
                    "this computer (the project was set up elsewhere, or decompdecomp moved)")
        return None

    def reconfigure(self, version: str | None = None, log=print) -> tuple[bool, str]:
        """Write the build files again for this computer: the setup's first step (configure.py, with this
        computer's tool paths), not the whole setup's builds."""
        try:
            cmds = self.setup_commands(version)
        except ForkError as e:
            return False, str(e)
        if self.kind() not in ("manifest", "dtk", "configure") or not cmds:
            return False, "this kind of project's setup can't be run again by itself"
        return self.run(cmds[0], log=log, timeout=600)

    # ------------------------------------------------------------------ objdiff project

    def _config_entry(self) -> tuple[tuple, dict, dict]:
        """(stat key, objdiff.json, units by name), parsed once per change of the file: a big game's runs to
        megabytes and every compile needs it."""
        p = self.root / "objdiff.json"
        try:
            st = p.stat()
        except OSError:
            raise ForkError("objdiff.json not found: set the project up first") from None
        key = (st.st_mtime_ns, st.st_size)
        with _CONFIG_LOCK:
            hit = _CONFIG_CACHE.get(str(p))
            if hit is None or hit[0] != key:
                for wait in range(40):  # configure.py rewrites it when a file is linked: read it whole
                    try:
                        cfg = json.loads(p.read_text(encoding="utf-8"))
                        break
                    except (ValueError, OSError):
                        if wait == 39:
                            if hit is not None:
                                return hit  # the last whole one: units rarely change between two writes
                            raise ForkError("objdiff.json can't be read (it's being rewritten): try again") from None
                        time.sleep(0.15)
                st = p.stat()
                key = (st.st_mtime_ns, st.st_size)
                by_name: dict[str, Unit] = {}
                for u in self._units_of(cfg):
                    by_name.setdefault(u.name, u)
                hit = _CONFIG_CACHE[str(p)] = (key, cfg, by_name)
            return hit

    def objdiff_config(self) -> dict:
        return self._config_entry()[1]

    def _units_of(self, cfg: dict) -> list[Unit]:
        tdir, bdir = cfg.get("target_dir"), cfg.get("base_dir")
        out = []
        for u in cfg.get("units") or cfg.get("objects") or []:
            meta = u.get("metadata") or {}
            t = u.get("target_path") or (str(Path(tdir) / u["path"]) if tdir and u.get("path") else None)
            b = u.get("base_path") or (str(Path(bdir) / u["path"]) if bdir and u.get("path") else None)
            out.append(Unit(u.get("name") or u.get("path") or "?", self.root / t if t else None,
                            self.root / b if b else None, meta.get("source_path"),
                            bool(meta.get("complete", u.get("complete", False))), u.get("scratch"),
                            u.get("options") or None, u.get("symbol_mappings") or None, bool(meta.get("auto_generated"))))
        return out

    def units(self) -> list[Unit]:
        return self._units_of(self.objdiff_config())

    def unit(self, name: str) -> Unit:
        found = self._config_entry()[2].get(name)
        if found is None:
            raise ForkError(f"no unit {name!r}")
        return found

    def units_for(self, rel: str) -> list[Unit]:
        """The units whose source file is `rel` (relative to the project root)."""
        want = Path(rel).as_posix()
        return [u for u in self.units() if u.source and Path(u.source).as_posix() == want]

    def diff_options(self, unit: Unit) -> dict:
        """What every diff of this unit is judged by: the progress report's rules with the project's and unit's options."""
        return objdiff.judge_options(self.objdiff_config().get("options"), unit.options)

    def build_unit(self, unit: Unit, log=lambda *_: None) -> tuple[bool, str]:
        """Build one unit's object with the project's own build, as objdiff.json says."""
        if unit.base is None:
            return False, "this unit has no source object to build"
        cfg = self.objdiff_config()
        make = cfg.get("custom_make") or "make"
        tool = _tool(make) or make
        rel = self._target(unit.base)  # (named from the build's folder: `-C sub` builds final.o for sub/final.o)
        return self.run([tool, *cfg.get("custom_args", []), rel], log=log, timeout=UNIT_SECONDS)

    def build_units(self, units: list[Unit], log=lambda *_: None) -> list[tuple[bool, str]]:
        """Build several units' objects in one run of the build: (built, the log) for each, in the order given.
        Builds take turns (they share ninja's log), and a run's own cost (reading the build file, configure's facts)
        is half a unit's build: 8 units took 5.6 s one by one, 1.3 s in one run (an x86 game's LTCG units). With
        ninja only (`-k 0`: one unit that doesn't build doesn't stop the others); other builds, and one unit, build
        alone as before. Each unit gets the verdict building it alone gives: when the run fails, a unit ninja says is
        built (a dry run, `-n`) built, and every other is built alone, so its verdict and log are its own build's
        (with buildhelp's hints). What the run printed isn't read for whose failure it was: a step's own output can
        say `FAILED: <another unit's object>` and blamed that unit. A unit that built gets no log (no caller reads a
        build's log when it built). A unit whose own build raises gets the exception in its place in the list, for
        its caller alone (_UnitBuilds)."""
        cfg = self.objdiff_config()
        make = cfg.get("custom_make") or "make"
        tool = _tool(make) or make
        if len(units) < 2 or any(u.base is None for u in units) or Path(tool).stem.lower() != "ninja":
            return [self.build_unit(u, log=log) for u in units]

        def alone(u: Unit):
            try:
                return self.build_unit(u, log=log)
            except Exception as e:  # noqa: BLE001 - its caller's, not the others'
                return e

        rels = [os.path.normpath(os.path.relpath(u.base, self.root)) for u in units]
        ninja = [tool, *cfg.get("custom_args", [])]
        code, _, _ = self._execute([*ninja, "-k", "0", *dict.fromkeys(rels)], log, UNIT_SECONDS, None)
        if code == 0:
            return [(True, "")] * len(units)
        if code is None:  # out of time: which unit hung isn't known, and each alone has the whole limit
            return [alone(u) for u in units]
        done: dict[str, bool] = {}
        for r in rels:
            if r not in done:
                try:
                    done[r] = self._no_work(ninja, [r])
                except (ForkError, OSError):
                    done[r] = False
        return [(True, "") if done[r] else alone(u) for u, r in zip(units, rels)]

    def _no_work(self, ninja: list[str], targets: list[str]) -> bool:
        """Whether ninja has nothing left to build for these targets, by its own word (a dry run): a progress line
        that's missing says nothing (a project's --quiet), "no work to do" does."""
        code, said, _ = self._execute([*ninja, "-n", *targets], lambda *_: None, 120, None)
        return code == 0 and any(line.strip() == _NO_WORK for line in said)

    def failed_units(self, targets: list[str]) -> set[str]:
        """Units whose source object the build couldn't make: it failed, or a step it's made from did. A unit built
        in steps (objects linked into one, a generated source) reports only the step: `ninja -k 0` never tries what
        depends on it. Counting the object alone, an x86 game's edits that broke such a step were kept as breaking
        nothing, and the next agent to compile there was told the file was broken before it came."""
        # (the build's targets are named from the folder it runs in: `-C sub` says final.o for sub/final.o)
        want = {os.path.normpath(t) for t in [*targets, *self._made_from(targets)]}
        return {u.name for u in self.units() if u.base is not None and self._target(u.base) in want}

    def loose_targets(self, targets: list[str]) -> list[str]:
        """Of the targets a build reports as failed, the ones that are no unit's: neither a unit's source object nor
        a step one is made from (failed_units), such as the object of a source file objdiff.json doesn't list."""
        objs = {self._target(u.base) for u in self.units() if u.base is not None}
        return [t for t in dict.fromkeys(targets) if os.path.normpath(t) not in objs and not self.failed_units([t])]

    def _build_dir(self) -> str:
        """The folder the build runs in, relative to the root: the project's `-C DIR` (ninja's and make's), else ".".
        Its targets are named from there: `ninja -C sub` builds `final.o` for sub/final.o."""
        where, found = _ninja_where(self.objdiff_config().get("custom_args", [])), "."
        for k, a in enumerate(where):
            if a == "-C" and k + 1 < len(where):
                found = os.path.join(found, where[k + 1])
            elif a.startswith("-C") and len(a) > 2:
                found = os.path.join(found, a[2:])
        return os.path.normpath(found)

    def _target(self, path) -> str:
        """A file of the project (absolute, or relative to the root) as the build names it (_build_dir)."""
        return os.path.normpath(os.path.relpath(self.root / path, self.root / self._build_dir()))

    def never_defined(self, names: set[str]) -> set[str]:
        """Which of these macros no build of the project can define: not the compiler's own (a name that starts with
        "_" or has a lowercase letter, or one compilers are known to predefine), not #defined in any of its sources,
        and named in none of its build files (a -D, a configure script). What csource.hidden_by goes by."""
        left = {n for n in names if project_macro(n)}
        if not left:
            return set()
        # (after -D or /D too: `/DNAME` has no word boundary before the name)
        words = re.compile(r"(?:\b|(?<=[-/]D))(" + "|".join(map(re.escape, sorted(left))) + r")\b")
        defines = re.compile(r"^[ \t]*#[ \t]*define[ \t]+(" + "|".join(map(re.escape, sorted(left))) + r")\b", re.M)
        for d, dirs, files in os.walk(self.root):
            # (and the build's own folders: a header the build generates there, `build/config.h`, can define one,
            # which sources include; only their headers, among the objects)
            made = Path(d) != self.root and Path(d).relative_to(self.root).parts[0] in GENERATED_DIRS
            dirs[:] = [x for x in dirs if x not in NOT_SEARCHED or Path(d) == self.root and x in GENERATED_DIRS]
            for f in files:
                p = Path(d) / f
                source = p.suffix.lower() in SOURCE_SUFFIXES
                if made and p.suffix.lower() not in HEADER_SUFFIXES:
                    continue
                if not source and p.suffix.lower() not in BUILD_SUFFIXES and f not in BUILD_FILES:
                    continue
                try:
                    if p.stat().st_size > SEARCH_MAX:
                        continue
                    text = p.read_text(errors="replace", encoding="utf-8")
                except OSError:
                    continue
                left -= set((defines if source else words).findall(text))
                if not left:
                    return set()
        return left

    def _made_from(self, targets: list[str]) -> set[str]:
        """Everything the build makes from these targets, all the way up (ninja's `-t query`, on the build file and
        folder the project's `custom_args` give ninja). A make-built project has no such query: nothing, so a step's
        failure there counts against its own target alone, as before (ROADMAP.md)."""
        cfg = self.objdiff_config()
        make = cfg.get("custom_make") or "make"
        if not targets or not (make == "ninja" or Path(make).name.startswith("ninja")):
            return set()
        tool = [_tool(make) or make, *_ninja_where(cfg.get("custom_args", []))]
        found: set[str] = set()
        todo = list(dict.fromkeys(targets))
        while todo and len(found) < MADE_FROM_MAX:
            batch, todo = todo[:QUERY_BATCH], todo[QUERY_BATCH:]
            try:
                out = subprocess.run([*tool, "-t", "query", *batch], cwd=self.root, capture_output=True, text=True,
                                     errors="replace", encoding="utf-8", timeout=60, creationflags=NO_WINDOW).stdout
            except (OSError, subprocess.TimeoutExpired):
                break
            for t in _query_outputs(out) - found:
                found.add(t)
                todo.append(t)
        return found

    def _all_source(self) -> bool:
        """dtk-template's `all_source`: every unit's source object, including units the game's link doesn't use yet
        (the default build only compiles what the link needs, so objdiff would have nothing to measure them by)."""
        return any(line.startswith("build all_source:") for line in self._ninja_file_lines())

    def _ninja_file_lines(self) -> list[str]:
        """build.ninja's lines joined the way ninja reads them (_ninja_lines), none when it can't be read."""
        try:
            return _ninja_lines((self.root / "build.ninja").read_text(errors="replace", encoding="utf-8"))
        except OSError:
            return []

    def build_all(self, log=lambda *_: None, failed: list[str] | None = None) -> tuple[bool, str]:
        """Build every object, going on past sources that don't compile yet (work in progress); `failed`
        collects the ones that didn't."""
        cfg = self.objdiff_config()
        make = cfg.get("custom_make") or "make"
        if (make == "ninja" or Path(make).name.startswith("ninja")) and self._all_source():
            # -k 0: keep going past work in progress that doesn't compile yet
            return self.run([_tool(make) or make, *cfg.get("custom_args", []), "-k", "0", "all_source"], log=log,
                            failed=failed)
        return self.run(keep_going([_tool(make) or make, *cfg.get("custom_args", [])]), log=log, failed=failed)

    def report(self) -> dict:
        return objdiff.report(self.root, self.root / STATE / "report.json")

    def diff(self, unit: Unit, symbol: str) -> objdiff.FunctionDiff:
        return objdiff.diff(unit.target, unit.base, symbol, cwd=self.root, options=self.diff_options(unit),
                            project=self.root if unit.mappings else None, unit=unit.name)

    # ------------------------------------------------------------------ linking (dtk-template projects)
    # A file whose code and data match is linked into the game: configure.py marks it Matching, the build then
    # uses its compiled object instead of the original's, and the project's checksum check (`ninja .../ok`) proves
    # the whole game still comes out byte for byte. That's what decomp.dev counts as linked.

    def check_target(self) -> str | None:
        """dtk-template's checksum target (build/<version>/ok: the built DOL and RELs against the game's SHA-1s)."""
        for line in self._ninja_file_lines():
            m = _CHECK.match(line)
            if m:
                return m.group(1)
        return None

    def link_states(self) -> dict[str, tuple[str, int, int]]:
        """Source file (relative to the project root) -> (its link state in configure.py: Matching, NonMatching,
        Equivalent or MatchingFor(...), where that word starts and ends in configure.py)."""
        try:
            return self._states_in((self.root / "configure.py").read_text(errors="replace", encoding="utf-8"))
        except OSError:
            return {}

    def src_dir(self) -> str:
        """Where configure.py's source paths start (dtk-template: config.src_dir, "src")."""
        try:
            m = _SRC_DIR.search((self.root / "configure.py").read_text(errors="replace", encoding="utf-8"))
        except OSError:
            m = None
        return (m.group(1) if m else "src").strip("/")

    @staticmethod
    def _states_in(text: str) -> dict[str, tuple[str, int, int]]:
        src_dir = _SRC_DIR.search(text)
        prefix = (src_dir.group(1) if src_dir else "src").strip("/")
        return {f"{prefix}/{m.group(2)}": (m.group(1), m.start(1), m.end(1)) for m in _OBJECT.finditer(text)}

    def linkable(self) -> bool:
        return self.check_target() is not None and bool(self.link_states())

    def marked_matching(self, text: str, sources: list[str], version: str | None) -> str:
        """configure.py (`text`) with these source files (NonMatching in it) marked as linked."""
        states = self._states_in(text)
        # a project that builds several versions links per version where it can say so
        word = (f'MatchingFor("{version}")' if version and len(self.versions()) > 1 and "def MatchingFor" in text
                else "Matching")
        spans = sorted((states[s][1], states[s][2]) for s in sources if s in states and states[s][0] == "NonMatching")
        for start, end in reversed(spans):
            text = text[:start] + word + text[end:]
        return text

    def verify(self, log=lambda *_: None) -> tuple[bool, str]:
        """Build the game and check it against its checksums (regenerating the build when configure.py changed)."""
        target = self.check_target()
        if target is None:
            return False, "this project has no checksum check to run"
        cfg = self.objdiff_config()
        make = cfg.get("custom_make") or "ninja"
        return self.run([_tool(make) or make, *cfg.get("custom_args", []), target], log=log, timeout=1800)

    # ------------------------------------------------------------------ files agents may touch

    def safe_path(self, rel: str, write: bool = False) -> Path:
        """A path inside the project an agent may read, or write (`write`: only C and C++ sources and headers,
        never the build setup, targets, assembly or tools)."""
        p = (self.root / rel).resolve()
        if self.root.resolve() not in p.parents:
            raise ForkError("that path is outside the project")
        parts = set(Path(os.path.relpath(p, self.root.resolve())).parts)
        if write:
            if parts & FORBIDDEN_PARTS or not EDITABLE.search(p.name):
                raise ForkError("agents may only edit C/C++ source and header files, not the project's build setup, "
                                "targets, assembly or tools")
        elif ".git" in parts:
            raise ForkError("that path isn't readable")
        return p

    def git(self, *args: str) -> tuple[bool, str]:
        if not (self.root / ".git").exists() or not shutil.which("git"):
            return False, "not a git checkout"
        res = subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, env=_git_env(self.root),
                             encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
        return res.returncode == 0, (res.stdout + res.stderr).strip()
