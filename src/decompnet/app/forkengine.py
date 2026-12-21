"""Fork projects: continue a public decomp with your agents, inside the project's own source tree.

Progress comes from objdiff reports. Agents claim functions (so parallel agents never collide), write them into
the project's real source files, build just that unit with the project's own build system and let objdiff judge.
A 100% match is committed to a local git branch, ready for the user to push or open a pull request with.
Guards from people who ran agents on decomps before: agents can only write C/C++ sources and headers (never
targets, assembly, configs or build scripts), inline assembly is refused, and a header edit is undone if it costs a
single match.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import sqlite3
import struct
import subprocess
import tempfile
import threading
import time
from collections import OrderedDict, defaultdict
from contextlib import ExitStack, closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

from .. import agent_notes, arch, classes, coffobj, consoles, similarity, structs, toolchains
from ..forks import (
    compiler_info,
    convention,
    csource,
    datadiff,
    drafts,
    dtksplits,
    ghidra,
    ltcg,
    methods,
    objdiff,
    standins,
    unresolved,
)
from ..forks.objdiff import MappingConflict, ObjdiffError
from ..forks.project import (
    EDITABLE,
    GAME,
    PROGRAM,
    SCOPES,
    STATE,
    ForkError,
    ForkProject,
    project_macro,
    write_manifest,
)
from ..forks.reference_cache import Cache
from ..hostenv import NO_WINDOW
from ..network import (
    GAME_CODE,
    NOT_C_AGENTS,
    NOT_C_MODELS,
    Agent,
    Network,
    NetworkError,
    model_of,
    move_on_brief,
    set_aside,
    state_text,
    tried_brief,
)
from ..release_receipts import operation as release_operation
from ..repair_feedback import without_capture
from ..request_timing import build as timed_build
from ..rom import RomError
from ..scoring import percent_text
from ..textedit import replace_once
from ..writer_gate import WriterGate
from . import maintenance, profile_attempts, trial_journal

_REPO = re.compile(r"^(https://(github\.com|gitlab\.com|codeberg\.org|git\.[\w.-]+)/[\w.-]+/[\w.-]+?)(\.git)?/?$")
# A match has to come from C/C++: no inline assembly, asm functions, asm includes or embedded binaries.
def _path_glob(glob: str) -> str:
    """A shell-style pattern an agent wrote, as pathlib takes it: `**` only as a whole path component
    ("src/**.cpp" -> "src/**/*.cpp", "src**/x.h" -> "src*/**/x.h"; pathlib raised ValueError on those)."""
    glob = glob.strip().lstrip("/")
    glob = re.sub(r"(?<=[^/])\*\*", "*/**", glob)
    return re.sub(r"\*\*(?=[^/])", "**/*", glob)


_CHEAT = re.compile(r"\b(__asm__|__asm|asm|_asm)\b|INCLUDE_ASM|GLOBAL_ASM|INCLUDE_RODATA|\.incbin|#\s*include\s*[\"<][^\">]*\.(s|S|asm|bin|inc\.c)[\">]")


# `register int x asm("r4");` binds a variable to a register: an accepted matching technique (pret's GBA
# projects use it), not assembly code, so it doesn't count as inline asm.
_REGVAR = re.compile(r"\b(?:asm|__asm__|__asm)\s*\(\s*\"\$?[a-z]{1,2}\d{0,2}\"\s*\)", re.I)


# A typed extern with an assembler *name* changes linkage only; it emits no assembly.
# Keep this grammar narrow so instruction strings/extended asm still fail the check.
_LINKAGE_DECL = re.compile(
    r'\bextern\s+__typeof__\s*\(\s*[A-Za-z_]\w*\s*\)\s+[A-Za-z_]\w*\s+'
    r'__asm__\s*\(\s*"[A-Za-z_]\w*"\s*\)\s*'
    r'__attribute__\s*\(\(\s*visibility\s*\(\s*"hidden"\s*\)\s*\)\)\s*;')


def _strip_comments(code: str) -> str:
    return _REGVAR.sub(" ", _LINKAGE_DECL.sub(" ", re.sub(r"//[^\n]*|/\*.*?\*/", " ", code, flags=re.S)))


def _rewrite(path: Path, text: str) -> None:
    """`path.write_text(text, encoding="utf-8")`, the same bytes, written whole and swapped in at once (a temporary
    file beside it, then os.replace). A compile writes the agent's version of a unit's source and an undo writes the
    original back. Written in place from the first 4 KB block that differed (seek, write, truncate), two writers of
    one file at once (an attempt and a trial's restore) left a run of NUL bytes where one truncated the file and the
    other then wrote past its new end: on a DOS game, ten files in an hour, each then not building and every
    function in it reopened. Now a reader sees the whole old file or the whole new one. An unchanged file is only
    touched, so a build still sees it as new."""
    data = text.replace("\n", os.linesep).encode("utf-8")  # as text mode writes it
    try:
        if path.read_bytes() == data:
            os.utime(path)
            return
        mode = path.stat().st_mode & 0o7777
    except FileNotFoundError:
        mode = None
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_bytes(data)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _config_stamp(root: Path, globs: tuple[str, ...]) -> tuple | None:
    """When each file a project's compilers and file ranges are read from last changed: objdiff.json (its source
    files) and the console's (Console.compiler_config). None while one changed just now: a second write within the
    file system's clock tick could leave the same stamp (git's "racy" files)."""
    out, recent = [], time.time_ns() - 2_000_000_000
    for path in (root / "objdiff.json", *(p for glob in globs for p in sorted(root.glob(glob)))):
        try:
            info = path.stat()
        except OSError:
            out.append((path, None))
            continue
        if info.st_mtime_ns > recent:
            return None
        out.append((path, info.st_mtime_ns, info.st_size, info.st_ino))
    return tuple(out)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "fork"


def objdiff_diff(fp: ForkProject, unit, symbol: str, target_only: bool = False):
    from ..forks import objdiff

    if not target_only:
        return fp.diff(unit, symbol)
    return objdiff.diff(unit.target, None, symbol, cwd=fp.root, options=fp.diff_options(unit))


def scaled(fuzzy: float | None, n_insns: int) -> int:
    """objdiff's match percentage as a score on the engine's scale (0 = matched)."""
    if fuzzy is None:
        return n_insns * 100
    return 0 if fuzzy >= 100 else max(1, round((1 - fuzzy / 100) * n_insns * 100))


class _KeyedLocks(dict):
    """Thread-safe lazy mapping from lock key to a cross-process lock instance."""

    def __init__(self, factory):
        super().__init__()
        self._factory = factory
        self._guard = threading.Lock()

    def __missing__(self, key):
        with self._guard:
            if key in self:
                return self[key]
            lock = self._factory(key)
            self[key] = lock
            return lock


class _CrossProcessLock:
    """Reentrant in-process and cross-process advisory lock backed by WriterGate.

    Foreground callers (non-`--background` processes, e.g. the main MCP server serving LLM helpers)
    publish a short-lived `.fg.<pid>.<tid>.wait` sentinel next to the lock file while waiting,
    and `--background` Deep Permuter workers yield before acquiring the lock so they never starve
    foreground compiles past the MCP call deadline.
    """

    def __init__(self, path: Path | None):
        self._lock_path = path
        if path is not None:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._gate = WriterGate(path)
        else:
            self._gate = WriterGate(":memory:")
        self._local = threading.local()

    @staticmethod
    def _is_background() -> bool:
        import sys as _sys
        return "--background" in _sys.argv

    def _fg_waiters_present(self) -> bool:
        p = self._lock_path
        if p is None:
            return False
        now = time.time()
        prefix = f"{p.name}.fg."
        try:
            with os.scandir(p.parent) as it:
                for entry in it:
                    if not entry.name.startswith(prefix) or not entry.name.endswith(".wait"):
                        continue
                    try:
                        st = entry.stat()
                        if now - st.st_mtime < 60.0:
                            return True
                        os.unlink(entry.path)
                    except OSError:
                        continue
        except OSError:
            return False
        return False

    @contextmanager
    def _fg_priority_wait(self, wait=None):
        p = self._lock_path
        # Reentrant acquire: this thread already holds the gate, so never yield for a
        # foreground waiter (which would deadlock until the 60s stale timeout) or write a sentinel.
        if p is None or getattr(self._gate.local, "depth", 0):
            with self._gate.hold(wait=wait):
                yield
            return
        if self._is_background():
            # Yield politely while any foreground helper is waiting for the lock.
            while self._fg_waiters_present():
                if wait is not None:
                    wait()
                time.sleep(0.05)
            with self._gate.hold(wait=wait):
                yield
            return
        # Foreground caller: advertise our wait until we acquire the gate.
        sentinel = p.parent / f"{p.name}.fg.{os.getpid()}.{threading.get_ident()}.wait"
        try:
            sentinel.write_bytes(b"")
        except OSError:
            sentinel = None
        try:
            with self._gate.hold(wait=wait):
                if sentinel is not None:
                    try:
                        sentinel.unlink(missing_ok=True)
                    except OSError:
                        pass
                    sentinel = None
                yield
        finally:
            if sentinel is not None:
                try:
                    sentinel.unlink(missing_ok=True)
                except OSError:
                    pass

    def hold(self, wait=None):
        return self._fg_priority_wait(wait=wait)

    def __enter__(self):
        ctx = self.hold()
        ctx.__enter__()
        stack = getattr(self._local, "stack", None)
        if stack is None:
            stack = self._local.stack = []
        stack.append(ctx)
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        ctx = self._local.stack.pop()
        return ctx.__exit__(exc_type, exc_val, exc_tb)


class _TreeLock:
    """Work on different source files runs side by side; a change any file may depend on (a header) runs alone.
    A thread that holds it exclusively may take it again either way."""

    def __init__(self, path=None):
        self._path = path
        self._cond = threading.Condition()
        self._readers = 0
        self._writer: int | None = None
        self._waiting = 0
        self._mine = threading.local()

    @contextmanager
    def _process_lock(self, *, exclusive=False, check_cancel=None, waiting=None):
        if self._path is None:
            yield
            return
        # An empty SQLite sidecar provides shared readers and an exclusive writer on every host.
        # It holds no application data and uses the default rollback journal locking protocol.
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self._path, timeout=.05)) as db:
            statement = 'BEGIN EXCLUSIVE' if exclusive else 'BEGIN'
            announced = False
            while True:
                if check_cancel:
                    check_cancel()
                try:
                    db.execute(statement)
                    if not exclusive:
                        # BEGIN is deferred. Reading the schema actually acquires the shared lock.
                        db.execute('SELECT count(*) FROM sqlite_master').fetchone()
                    break
                except sqlite3.OperationalError as error:
                    db.rollback()
                    if error.sqlite_errorcode != sqlite3.SQLITE_BUSY:
                        raise
                    if waiting and not announced:
                        waiting()
                        announced = True
            if check_cancel:
                check_cancel()
            yield

    @contextmanager
    def shared(self):
        me = threading.get_ident()
        depth = getattr(self._mine, "depth", 0)
        if self._writer == me or depth:
            self._mine.depth = depth + 1
            try:
                yield
            finally:
                self._mine.depth -= 1
            return
        with self._cond:
            while self._writer is not None or self._waiting:
                self._cond.wait()
            self._readers += 1
        self._mine.depth = 1
        try:
            with self._process_lock():
                yield
        finally:
            self._mine.depth = 0
            with self._cond:
                self._readers -= 1
                self._cond.notify_all()

    @contextmanager
    def exclusive(self, check_cancel=None, waiting=None):
        me = threading.get_ident()
        if self._writer == me:
            yield
            return
        if getattr(self._mine, "depth", 0):
            raise RuntimeError("a shared holder can't take the tree exclusively")
        with self._cond:
            self._waiting += 1
            try:
                announced = False
                while self._writer is not None or self._readers:
                    if check_cancel:
                        check_cancel()
                    if waiting and not announced:
                        waiting()
                        announced = True
                    self._cond.wait(.2 if check_cancel else None)
                if check_cancel:
                    check_cancel()
                self._writer = me
            finally:
                self._waiting -= 1
                self._cond.notify_all()
        try:
            with self._process_lock(exclusive=True, check_cancel=check_cancel, waiting=None if announced else waiting):
                yield
        finally:
            with self._cond:
                self._writer = None
                self._cond.notify_all()


@contextmanager
def _queued_lock(lock, log):
    """Wait for a project build lock while reporting progress and respecting Stop."""
    check_cancel = getattr(log, 'check_cancel', lambda:None)
    progress = getattr(log, 'progress', lambda _:None)
    announced = False
    def wait():
        nonlocal announced
        check_cancel()
        if not announced:
            progress({'phase':'Waiting for the project build'})
            log('Waiting for the project build to finish')
            announced = True

    if isinstance(lock, _CrossProcessLock):
        with lock.hold(wait=wait):
            check_cancel()
            yield
        return
    while not lock.acquire(timeout=.2):
        wait()
    try:
        check_cancel()
        yield
    finally:
        lock.release()


BATCH_UNITS = 16  # units one run of a project's build takes at most
LOST_SHOWN = 10  # matched functions a build tools change that was taken back names in the project's feed


MAX_INDEXES = 6
MAX_SCORES = 4096
MAX_DIRECT_CMDS = 2048


class _UnitBuilds:
    """One project's unit builds, which take turns (ninja's log is the tree's): the builds asked for while one runs
    go together in the next run (ForkProject.build_units), as many as BATCH_UNITS. The four permuter workers and the
    agents of a project took turns one unit at a time: on an x86 game's LTCG units 8 built one by one took 5.6 s,
    in one run 1.3 s. A build asked for while a run is going waits for the next run: what that run builds may be
    an older copy of its file. Whoever finds no run going builds the next batch, its own build among them or not."""

    @dataclass(eq=False)
    class _Ask:
        unit: object
        result: tuple[bool, str] | None = None
        error: BaseException | None = None
        shared: bool = False  # the error is the whole run's, raised in each of its threads
        late: bool = False  # background work's build, which waits behind a priority run's (maintenance.priority)

    def __init__(self):
        self._cond = threading.Condition()
        self._queue: list = []
        self._running = False

    def build(self, unit, run) -> tuple[bool, str]:
        """`unit` built in the next run of `run` (units -> one (ok, log) each, in order)."""
        ask = self._Ask(unit, late=bool(maintenance._priority) and maintenance.background_work())
        with self._cond:
            self._queue.append(ask)
        while True:
            with self._cond:
                while ask.result is None and ask.error is None and self._running:
                    self._cond.wait()
                if ask.result is not None or ask.error is not None:
                    break
                self._running = True
                if any(a.late for a in self._queue) and maintenance.priority_active():
                    # a foreground Autopilot's builds go in the next run ahead of background work's
                    self._queue.sort(key=lambda a: a.late)
                batch, self._queue = self._queue[:BATCH_UNITS], self._queue[BATCH_UNITS:]
            try:
                results = run([a.unit for a in batch])
                if len(results) != len(batch):
                    raise RuntimeError(f"a build of {len(batch)} units said {len(results)} results")
                for a, r in zip(batch, results):
                    if isinstance(r, BaseException):  # its own build raised (build_units): its caller's alone
                        a.error, a.shared = r, False
                    else:
                        a.result = r
            except BaseException as e:  # each of the batch hears it, as a build of its own would have raised it
                for a in batch:
                    a.error, a.shared = e, True
            finally:
                with self._cond:
                    self._running = False
                    self._cond.notify_all()
        if ask.error is None:
            return ask.result
        if not ask.shared:
            raise ask.error
        # each thread raises a copy of its own: raising the one exception in every thread of the batch writes each
        # one's frames into its traceback, side by side (one that can't be copied still is, but nothing else of it
        # is changed)
        try:
            mine = copy.copy(ask.error)
        except Exception:  # noqa: BLE001
            raise ask.error  # noqa: B904
        raise mine.with_traceback(None) from ask.error


def _tail(log: str, lines: int = 14) -> str:
    """The end of a build log, where the reason is."""
    return "\n".join(log.strip().splitlines()[-lines:])


def with_constant_values(rows: list, console, fp) -> list:
    """A diff's differing rows with the values of the float constants the target loads by address (x86's
    `mulss xmm0, [_D_00412340]`: "; target's D_00412340 = 0.0174532924f"), read from the user's copy: the agent
    sees the literal to write instead of an address. Rows on processors without a reader stay as they are."""
    reader = arch.get(console.arch).float_operands
    if reader is None:
        return rows
    order = ">" if console.big_endian else "<"
    out = []
    for mark, target, yours in rows:
        if mark != " " and target:
            said = []
            for addr, kind in reader(target):
                raw = console.data_bytes(fp, addr, 4 if kind == "f" else 8)
                if raw:
                    value = struct.unpack(order + kind, raw)[0]
                    said.append(f"D_{addr:08X} = {value:.9g}f" if kind == "f" else f"D_{addr:08X} = {value:.17g}")
            if said:
                yours = f"{yours}   ; target's {', '.join(said)}"
        out.append((mark, target, yours))
    return out


def _floor_pct(pct: float, matched: bool) -> float:
    """For display: 100 only for a match (99.96 or code whose constants differ reads 99.9)."""
    return 100.0 if matched else min(99.9, int(pct * 10) / 10)


def _digest(code: str) -> str:
    """A function's text, whitespace aside."""
    return hashlib.sha1(re.sub(r"\s+", " ", code).strip().encode()).hexdigest()


def ltcg_unresolved(base: Path) -> list[str]:
    """What a unit's last harness link left unresolved (dll2coff's <object>.ltcg.json): not written yet."""
    try:
        return list(json.loads(base.with_suffix(".ltcg.json").read_text(encoding="utf-8")).get("unresolved") or [])
    except (OSError, ValueError, AttributeError):
        return []


def _set_aside(fp: ForkProject) -> dict[str, str]:
    """Symbol -> why it's set aside, for functions a project says aren't the game's own (library code, middleware,
    an SDK, the C runtime): config/<version>/set_aside.json, or the file the manifest names (`set_aside`)."""
    manifest = fp.manifest or {}
    rel = manifest.get("set_aside") or (f"config/{manifest['version']}/set_aside.json" if manifest.get("version") and (
        fp.root / "config" / str(manifest["version"]) / "set_aside.json").is_file() else None)
    if not rel:
        return {}
    try:
        data = json.loads((fp.root / rel).read_text(encoding="utf-8"))
        info = json.loads((fp.root / rel).with_name("functions.json").read_text(encoding="utf-8")) \
            if isinstance(data.get("ranges"), list) else {}
    except (OSError, ValueError, AttributeError):
        return {}
    return objdiff.expand_set_aside(data, info)


def _matched_in(rep: dict, broken: set[str] = frozenset()) -> set[tuple[str, str]]:
    """(unit, function) pairs a progress report counts as matched; units that don't build are measured from an old
    object, so nothing in them counts."""
    return {(u["name"], f["name"]) for u in rep.get("units", []) if u["name"] not in broken
            for f in u.get("functions", []) if (f.get("fuzzy_match_percent") or 0) >= 100}


_INCLUDE_LINE = re.compile(r'^#\s*include\s*"[^"]+"\s*$')
_ASM_KEYS = ("asm_twin", "asm_code")  # meta saying a function is hand-written assembly (kept by sync)
# kept by sync too: the agents' verdicts that no C makes it (red in the map), and the user giving it back to them
# (or the next check would set it aside again)
_KEPT_KEYS = (*_ASM_KEYS, "not_c", "reopened", "sdk_identity")
_ASM_DEF = re.compile(r"\s*(?:(?:static|inline|extern)\s+)*asm\b")
_MSVC_C = re.compile(r"[_@]([A-Za-z_]\w*?)(?:@\d+)?")  # how MSVC decorates a C function's name (PC, Xbox)
_OLD_SYMBOL = re.compile(r"@?[A-Za-z_]\w*(?:@\d+)?")  # rename_symbol's old name (a PC report's @f@8 too)
_THUNK_NAME = re.compile(r"@\d+@[A-Za-z_]\w*")  # a CodeWarrior this-adjust thunk's name: @48@f__4CFooFv (#300)
# a source file that includes another source file: Mario Party 6's REL runtime.c files are one line,
# #include "src/Runtime.PPCEABI.H/runtime.c" (its asm helpers, which every module links a copy of)
_SOURCE_INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"]+\.(?:c|cc|cp|cpp))"', re.M)
_PRAGMA = re.compile(r"^#\s*pragma\b")
TRY_ALL_SECONDS = 120  # try_compiler "all" stops trying more versions after this (Codex gives a tool call 180)


def _around(source: str, span: tuple[int, int], file_text: str, rel: str) -> tuple[list[str], list[str], list[str]]:
    """What an agent sends around the one definition, as (includes, lines before it, lines after it): project
    includes, prototypes and extern declarations, `#pragma` lines (push/pop wrappers). Lines the file has already
    are left out (a wrapper's pragmas aren't: they belong to this function). Anything else (a struct, a global,
    another function) isn't placed: edit_file is for that, and this says so."""
    have = {ln.strip() for ln in file_text.splitlines()}
    clean = csource._blank(source)

    def lines(lo: int, hi: int) -> list[str]:
        return [real.strip() for real, c in zip(source[lo:hi].splitlines(), clean[lo:hi].splitlines()) if c.strip()]

    includes, before, after, other = [], [], [], []
    for ln in lines(0, span[0]):
        if _INCLUDE_LINE.match(ln):
            if ln not in have:
                includes.append(ln)
        elif _PRAGMA.match(ln):
            before.append(ln)
        elif drafts._DECL.match(ln):
            if ln not in have:
                before.append(ln)
        elif ln not in have:
            other.append(ln)
    for ln in lines(span[1], len(source)):
        if _PRAGMA.match(ln):
            after.append(ln)
        elif ln not in have:
            other.append(ln)
    if other:
        listing = "\n".join(other[:6]) + ("\n..." if len(other) > 6 else "")
        raise NetworkError(f"compile_and_diff takes one function definition, plus any #include \"...\", one-line "
                           f"prototypes, extern declarations or #pragma lines it needs (those are placed for you). These "
                           f"lines aren't any of that and aren't in {rel}:\n{listing}\nHelper functions, structs and "
                           f"the prototypes you want shared go in through edit_file (a header, or the top of {rel}), not "
                           "inside compile_and_diff's source: edit_file them first, then compile_and_diff the function "
                           "alone. Nothing was compiled.")
    return includes, before, after


def _headers_defining(fp: ForkProject, rel: str, include_lines: list[str], names: set[str]) -> list[str]:
    """Of a file's #include "..." lines, those whose header defines one of `names` (a type, macro or function),
    looked up where the project's builds look: include/, the file's own folder, src/, the project root."""
    out = []
    for line in include_lines:
        m = re.search(r'"([^"]+)"', line)
        if not m:
            continue
        for base in (fp.root / "include", (fp.root / rel).parent, fp.root / "src", fp.root):
            h = base / m.group(1)
            if not h.is_file():
                continue
            try:
                text = csource._blank(h.read_text(errors="replace", encoding="utf-8"))
            except OSError:
                break
            if any(re.search(rf"(?:struct|union|enum)\s+{re.escape(n)}\b|\}}\s*{re.escape(n)}\s*;|#\s*define\s+{re.escape(n)}\b|"
                             rf"\b{re.escape(n)}\s*\(", text) for n in names):
                out.append(line)
            break
    return out


_DATA_SYMBOLS = Cache()


def _data_symbols(target: Path | None) -> set[str]:
    """Data symbols objdiff must not count as functions; tolerate non-ELF objects."""
    from io import BytesIO

    from elftools.common.exceptions import ELFError
    from elftools.elf.elffile import ELFFile

    from ..forks.reference_cache import ChangedDuringRead, read

    if target is None:
        return set()
    try:
        path = Path(target)
        if path.stat().st_size > 8 * 1024 * 1024:
            # Avoid retaining a large object in memory just to cache its symbol names.
            with path.open('rb') as source:
                symtab = ELFFile(source).get_section_by_name('.symtab')
                return {s.name for s in symtab.iter_symbols() if s['st_info']['type'] == 'STT_OBJECT'} if symtab else set()
        raw = read(path)
        digest = hashlib.sha256(raw).digest()
        def parse():
            symtab = ELFFile(BytesIO(raw)).get_section_by_name('.symtab')
            return frozenset(s.name for s in symtab.iter_symbols() if s['st_info']['type'] == 'STT_OBJECT') if symtab else frozenset()
        return set(_DATA_SYMBOLS.get(digest, parse))
    except (OSError, TypeError, ELFError, ChangedDuringRead):
        return set()


_QUOTED_INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"]+)"', re.M)
MAX_HEADERS = 64  # headers permuter_header follows from one file


def _without_bodies(text: str) -> str:
    """A C file with each function's body cut to `;` (its definition becomes its prototype): its declarations, as
    a parser needs them to read one of its functions."""
    clean, out, i, depth, start = csource._blank(text), [], 0, 0, None
    for k, c in enumerate(clean):
        if c == "{":
            if depth == 0 and clean[:k].rstrip().endswith(")"):  # a body, not a struct's or an initializer's
                start = k
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0 and start is not None:
                out += [text[i:start], ";"]
                i, start = k + 1, None
    return "".join(out) + text[i:]


def _type_blocks(text: str) -> list[tuple[set[str], str]]:
    """The file-scope type definitions of a C file: (the names they define, their text)."""
    clean = csource._blank(text)
    out, i = [], 0
    pattern = re.compile(r"^[ \t]*(typedef\b|struct\s+\w+\s*\{|union\s+\w+\s*\{|enum\s*\w*\s*\{)", re.M)
    depth_at = []
    depth = 0
    for k, c in enumerate(clean):  # depth before each character
        depth_at.append(depth)
        depth += (c == "{") - (c == "}")
    for m in pattern.finditer(clean):
        if m.start() < i or depth_at[m.start()] != 0:
            continue
        j, d = m.start(), 0
        while j < len(clean):  # to the `;` that ends it at depth 0
            c = clean[j]
            d += (c == "{") - (c == "}")
            if c == ";" and d == 0:
                break
            j += 1
        block = text[m.start():j + 1]
        names = set(re.findall(r"(?:struct|union|enum)\s+(\w+)", block[:block.find("{")] if "{" in block else block))
        tail = block[block.rfind("}") + 1:] if "}" in block else block
        names |= {n for n in re.findall(r"\b([A-Za-z_]\w*)\s*(?:\[[^\]]*\])?\s*[;,)]", tail)
                  if n not in ("typedef", "struct", "union", "enum", "const", "volatile")}
        if names:
            out.append((names, block.strip()))
        i = j + 1
    return out


def _file_scope_lines(text: str) -> list[str]:
    """The lines of a C file outside every function body and struct (brace depth 0), stripped."""
    clean, depth, out = csource._blank(text), 0, []
    for real, c in zip(text.splitlines(), clean.splitlines()):
        if depth == 0 and c.strip() and "{" not in c and "}" not in c:
            out.append(real.strip())
        depth = max(0, depth + c.count("{") - c.count("}"))
    return out


def _pragmas_around(text: str, lo: int, hi: int) -> tuple[int, int]:
    """Widen a definition's span over the #pragma lines right above and below it (its wrapper), and the comment
    between them and the definition (a polish puts one there: stopping at it left the file's #pragma push behind, never
    popped, when the next rewrite came without the comment)."""
    start = above = csource.comment_above(text, lo)
    while start > 0:
        prev = text.rfind("\n", 0, start - 1) + 1
        line = text[prev:start].strip()
        if not _PRAGMA.match(line):
            break
        start = prev
    start = start if start < above else lo
    end = hi
    while end < len(text):
        nl = text.find("\n", end)
        nl = len(text) if nl < 0 else nl
        line = text[end:nl].strip()
        if line and not _PRAGMA.match(line):
            break
        if not line and end != hi:
            break
        end = nl + 1 if nl < len(text) else nl
    return start, end


def _with_includes(text: str, includes: list[str], prelude: str = "") -> str:
    """The file with new #include lines after its last one (or at the top), and `prelude` (type definitions)
    after those."""
    if not includes and not prelude:
        return text
    last = None
    for m in re.finditer(r"^[ \t]*#\s*include\b[^\n]*\n", text, re.M):
        last = m
    block = "".join(ln + "\n" for ln in includes) + (prelude.rstrip("\n") + "\n\n" if prelude else "")
    return text[:last.end()] + block + text[last.end():] if last else block + text


def _renamed_note(d) -> str:
    """objdiff's rules accept a reference to a differently named symbol; the game's link doesn't."""
    if not d.renamed:
        return ""
    pairs = ", ".join(f"`{mine}` (the original uses `{orig}`)" for orig, mine in d.renamed[:5])
    return (f"\n⚠️ Some references use other names than the original: {pairs}. objdiff counts the match, but the "
            "game links by name: use the original's names (or rename the symbol everywhere) so the code links.")


class ForkEngine:
    def __init__(self, net):
        self.net = net
        self._stale_checked: dict[int, dict[str, tuple[int, int]]] = {}  # project id -> file -> (mtime, size) seen building
        self._trees: dict[int, _TreeLock] = _KeyedLocks(
            lambda pid: _TreeLock(self._lock_path(pid, "tree.sqlite3")))
        self._unit_locks: dict[tuple[int, str], _CrossProcessLock] = _KeyedLocks(
            lambda key: _CrossProcessLock(
                self._lock_path(key[0], f"unit-{hashlib.sha256(key[1].encode('utf-8')).hexdigest()}")
            )
        )
        self._build_locks: dict[int, _CrossProcessLock] = _KeyedLocks(
            lambda pid: _CrossProcessLock(self._lock_path(pid, "build"))
        )  # one build at a time per tree
        self.recover_trials()
        self._unit_builds: dict[int, _UnitBuilds] = defaultdict(_UnitBuilds)  # project id -> its units' builds
        self._git_locks: dict[int, _CrossProcessLock] = _KeyedLocks(
            lambda pid: _CrossProcessLock(self._lock_path(pid, "git"))
        )
        self._mlock = threading.Lock()
        # (project id, unit) -> (sha1 of its source, base object mtime, {function: match %}): what objdiff said
        # the last time it measured the unit, so a compile doesn't need a second objdiff run to know the baseline
        self._scores: OrderedDict[tuple[int, str], tuple[str, int | None, dict]] = OrderedDict()
        self._best_diffs: dict[str, dict] = {}  # a best attempt's diff, by what it was built from
        # (project id, unit) -> whether its object is a try's now, for the units in a run of tries (trial_run)
        self._trials: dict[tuple[int, str], bool] = {}
        self._index: OrderedDict[int, dict] = OrderedDict()  # project id -> {unit: {"mtime", "order", "ops"}}
        self._indexing: set[int] = set()
        self._index_dirty: set[int] = set()  # projects whose index has entries index.json doesn't have yet
        self._ilock = threading.Lock()
        self._linking: dict[str, dict] = {}  # slug -> background link run
        self._preflight_locks: dict[int, threading.Lock] = defaultdict(threading.Lock)
        self._preflighted: set[int] = set()  # projects checked since the app started (overview's check)
        self._parts: dict[Path, tuple] = {}  # project root -> (its config files' stat, _file_parts' answer)
        self._direct_cmds: OrderedDict[tuple[str, str], tuple[int, list[str] | None]] = OrderedDict()

    # ------------------------------------------------------------------ pre-flight

    def preflight(self, slug: str, log=lambda *_: None) -> str | None:
        """Whether the project builds on this computer before helpers spend compiles on it: its setup finished and
        build.ninja's programs exist (ForkProject.build_problem). When they don't, the setup's configure step runs
        again (a project folder moved from another home); what's still wrong is kept on the project (its overview
        shows it) and returned. None: it builds."""
        proj, fp, cfg = self.get(slug)
        if not cfg.get("ready"):
            return None  # not set up yet: Setup says so
        with self._preflight_locks[proj["id"]]:
            self._preflighted.add(proj["id"])
            why = fp.build_problem()
            if why is not None and (fp.root / "objdiff.json").exists():
                log(f"{slug}: {why}; running its setup's configure step again")
                ok, tail = fp.reconfigure(cfg.get("version"), log=log)
                why = fp.build_problem() or (None if ok else f"its setup failed: {_tail(tail, 4)}")
                if why is None:
                    self.net.bump_generation(proj["id"])
            if self.get(slug)[2].get("build_problem") != why:
                self.net._update_cfg(slug, lambda c: c.__setitem__("build_problem", why))
        return why

    def _preflight_once(self, slug: str) -> None:
        """The first look at a project in this run of the app (its page opened): pre-flight it in the background."""
        try:
            pid = self.net._project(slug)["id"]
        except NetworkError:
            return
        if pid in self._preflighted:
            return
        self._preflighted.add(pid)

        logger = logging.getLogger("decompdecomp")

        def run() -> None:
            try:
                self.preflight(slug, log=lambda m: logger.info("%s", m))
            except Exception:  # the page works without it
                logger.exception("pre-flight of %s failed", slug)
        threading.Thread(target=run, daemon=True, name=f"preflight-{slug}").start()

    # ------------------------------------------------------------------ locks, builds, baselines

    def _lock_path(self, proj_id: int, name: str) -> Path | None:
        store = getattr(self.net, "store", None)
        db_path = getattr(store, "path", None)
        if not db_path or str(db_path) == ":memory:":
            return None
        return Path(db_path).resolve().parent / "locks" / f"project-{proj_id}" / name

    def _tree(self, proj) -> _TreeLock:
        return self._trees[proj["id"]]

    def _unit_lock(self, proj, unit: str) -> _CrossProcessLock:
        return self._unit_locks[(proj["id"], unit)]

    @contextmanager
    def _units_locked(self, proj, names: list[str]):
        with ExitStack() as stack:
            for n in sorted(set(names)):
                stack.enter_context(self._unit_lock(proj, n))
            yield

    @timed_build
    def _build_unit(self, proj, fp: ForkProject, unit) -> tuple[bool, str]:
        """Build one unit's object. Builds share the tree's build files (ninja's log), so they take turns: together
        with the others asked for meanwhile, in one run of the build (_UnitBuilds)."""
        with self._mlock:  # (one per project: two first builds at once made two, and batched apart)
            builds = self._unit_builds[proj["id"]]
        return builds.build(unit, lambda units: self._build_units(proj, fp, units))

    def _build_units(self, proj, fp: ForkProject, units: list) -> list[tuple[bool, str]]:
        from ..compiler import _slot
        from . import attempt_workers

        with self._build_locks[proj["id"]], _slot():  # (and nothing changes the build's files meanwhile)
            return attempt_workers.run("project-build", (fp.root, units), lambda: fp.build_units(units),
                                       build=fp._execute)

    @staticmethod
    def _attempt_diff(fp, unit, symbol):
        from . import attempt_workers

        return attempt_workers.run("project-diff", (fp.root, unit, symbol), lambda: fp.diff(unit, symbol))

    def _build_all(self, proj, fp: ForkProject, failed: list[str] | None = None) -> tuple[bool, str]:
        with self._build_locks[proj["id"]]:
            return fp.build_all(failed=failed)

    @contextmanager
    def trial_run(self, proj, unit_name: str):
        """A run of tries at one unit's functions that aren't kept (the permuter's turn): the unit is held for the run,
        and a try that isn't kept puts its file back without building it again, as the next try builds anyway. The
        unit is built once at the end. On an LTCG unit a build is a whole-unit link of about 5 s, and every try
        built twice: half the permuter's time went to rebuilding the file it had just put back. (A unit linked
        into the game takes the tree alone for each try: such tries rebuild as before.)"""
        fp = ForkProject(Path(proj["root"]))
        try:
            unit = fp.unit(unit_name)
        except ForkError:
            yield
            return
        if fp.source_is_linked(unit):
            yield
            return
        key = (proj["id"], unit_name)
        with self._tree(proj).shared(), self._unit_lock(proj, unit_name):
            self._trials[key] = False
            try:
                yield
            finally:
                if self._trials.pop(key, False):  # the object is the last try's: the file's own again
                    hit = self._scores.get(key)
                    if self._build_unit(proj, fp, unit)[0] and hit and unit.base is not None and unit.base.exists():
                        self._scores[key] = (hit[0], unit.base.stat().st_mtime_ns, hit[2])

    def _keep_scores(self, proj, unit, text: str, scores: dict) -> None:
        mtime = unit.base.stat().st_mtime_ns if unit.base is not None and unit.base.exists() else None
        key = (proj["id"], unit.name)
        self._scores[key] = (hashlib.sha1(text.encode()).hexdigest(), mtime, dict(scores))
        self._scores.move_to_end(key)
        while len(self._scores) > MAX_SCORES:
            self._scores.popitem(last=False)

    def _last_scores(self, proj, unit) -> dict | None:
        hit = self._scores.get((proj["id"], unit.name))
        return hit[2] if hit else None

    def _baseline(self, proj, fp: ForkProject, unit, text: str) -> tuple[dict | None, bool]:
        """({function: match %} for the unit as its source file is now, whether that builds). Scores are None when
        the file doesn't build or objdiff can't measure it."""
        if fp.objdiff_config().get('rom_reference_manifest'):
            # Each ROM-backed score is compiled from a fresh snapshot; no object mtime proves it.
            try:
                return self._attempt_diff(fp, unit, None).unit_scores, True
            except (ObjdiffError, ForkError):
                return None, False
        hit = self._scores.get((proj["id"], unit.name))
        if (hit and unit.base is not None and unit.base.exists() and hit[0] == hashlib.sha1(text.encode()).hexdigest()
                and (hit[1] == unit.base.stat().st_mtime_ns or self._trials.get((proj["id"], unit.name)))):
            return hit[2], True  # (in a run of tries the object is the last try's: the text's scores are these)
        ok, _ = self._build_unit(proj, fp, unit)  # the object may be older than the file
        if not ok or unit.base is None or not unit.base.exists():
            return None, False
        try:
            d = self._attempt_diff(fp, unit, None)
        except (ObjdiffError, ForkError):
            return None, True
        self._keep_scores(proj, unit, text, d.unit_scores)
        return d.unit_scores, True

    def _commit(self, proj, fp: ForkProject, rel: str, message: str) -> None:
        """Commit one file (agents work side by side: never sweep up another one's change)."""
        with self._git_locks[proj["id"]]:
            fp.git("add", "--", rel)
            fp.git("commit", "-q", "-m", message, "--", rel)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def is_fork(proj) -> bool:
        return json.loads(proj["config"]).get("kind") == "fork"

    def get(self, slug: str):
        proj = self.net._project(slug)
        if not self.is_fork(proj):
            raise NetworkError(f"{slug} isn't a fork")
        fp, cfg = ForkProject(Path(proj["root"])), json.loads(proj["config"])
        if not cfg.get("platform") and (platform := fp.detect_platform()):
            cfg["platform"] = platform
            self._save_cfg(proj, cfg)
            proj = self.net._project(slug)
        # Every build asks the project its console (build_invocation). Without the recorded one it parsed the splat
        # YAML again each time: a fifth of a fork Autopilot function's time on an N64 game with a large config.
        fp.platform = cfg.get("platform") or None
        return proj, fp, cfg

    def compiler_text(self, proj, fn) -> str:
        """The compiler and flags a function's unit is built with, as text (its file's own when the console gives files
        their own compiler): what the brief's recorded evidence is matched by (app/learnings_relevance.py)."""
        _, fp, cfg = self.get(proj["slug"])
        unit = fp.unit(fn["unit"])
        scratch = unit.scratch or {}
        text = f"{scratch.get('compiler') or ''} {scratch.get('c_flags') or ''}".strip()
        if unit.source and (own := consoles.get(cfg.get("platform")).file_compiler(fp, unit.source)):
            text = f"{own} {scratch.get('c_flags') or ''}".strip()
        return text

    def _save_cfg(self, proj, cfg: dict) -> None:
        with self.net.project_store(proj['id']).tx() as db:
            db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))

    @staticmethod
    def _meta(fn) -> dict:
        return json.loads(fn["meta"]) if fn["meta"] else {}

    @staticmethod
    def _going_symbols(rows, symbols: dict[str, tuple[str, int, int]], lo: int, hi: int) -> set[str]:
        """The rows' symbols whose code is in [lo, hi): the functions a split moves. A file-local function's row
        symbol carries its address (`stateBusy_8023FC14`) where symbols.txt has the bare name (`stateBusy`,
        scope:local) at the same address: looked up verbatim it stayed in the kept file and its code moved without it
        (#300)."""
        out = set()
        for row in rows:
            symbol = ForkEngine._meta(row).get("symbol")
            if not symbol:
                continue
            known = symbols.get(symbol)
            if known is not None:
                address = known[1]
            else:
                bare = re.sub(r"_[0-9A-Fa-f]{8}$", "", symbol)
                address = None
                if bare != symbol and bare in symbols and f"{symbols[bare][1]:08X}" == symbol[-8:].upper():
                    address = symbols[bare][1]
            if address is not None and lo <= address < hi:
                out.add(symbol)
        return out

    # ------------------------------------------------------------------ creating a fork

    def policy(self, repo: str) -> dict:
        """What a public decomp says about AI and contributions (forks/policy.py), before it's forked."""
        from ..forks import policy

        m = _REPO.match(repo.strip())
        if not m:
            raise NetworkError("give a GitHub/GitLab/Codeberg repository URL (https://github.com/owner/repo)")
        return {"repo": m.group(1), **policy.check(m.group(1))}

    def clone(self, repo: str, *, name: str = "", platform: str = "", version: str | None = None, log=print) -> str:
        repo = repo.strip()
        local = Path(repo).expanduser()
        if not (_REPO.match(repo) or (local.is_dir() and (local / ".git").exists())):
            raise NetworkError("give a GitHub/GitLab/Codeberg repository URL (https://github.com/owner/repo)")
        if not shutil.which("git"):
            raise NetworkError("forking needs git: install it from https://git-scm.com")
        url = _REPO.match(repo).group(1) if _REPO.match(repo) else str(local.resolve())
        for p in self.net.project_rows():
            if json.loads(p["config"]).get("repo_url") == url:
                log(f"already forked as {p['slug']}")
                return p["slug"]
        base = _slug(name or url.rstrip("/").split("/")[-1])
        slug = self._free_slug(base)
        dest = self.net.workspace / slug
        log(f"cloning {url}")
        res = subprocess.run(["git", "clone", "--depth", "1", "--recurse-submodules", "--shallow-submodules", url, str(dest)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace",
                             stdin=subprocess.DEVNULL, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
                             creationflags=NO_WINDOW)
        if res.returncode != 0:
            from ..forks import policy
            shutil.rmtree(dest, ignore_errors=True)
            raise NetworkError(policy.git_trouble(res.stderr))
        fp = ForkProject(dest)
        # Matches are committed to the repository's own default branch (usually main), so the checkout is a buildable
        # repository the user can push as it is. The project it came from becomes `upstream`, leaving `origin` for
        # the user's own copy (Settings, Repository: Create GitHub repository or Add origin).
        fp.git("remote", "rename", "origin", "upstream")
        kind = fp.kind()
        versions = fp.versions()
        version = version if version in versions else (versions[0] if versions else version)
        cfg = {"kind": "fork", "repo_url": url, "platform": platform or fp.detect_platform(), "version": version, "fork_kind": kind,
               "ready": False, "legal": {"basis": "personal-copy", "license": "the project's own license"}}
        self._register(slug, name or url.rstrip("/").split("/")[-1], f"fork of {url}", dest, cfg, f"cloned {url}")
        log(f"cloned into {dest} ({kind} project)")
        return slug

    def _local_roots(self) -> dict:
        """A project's analysis tree may live inside its checkout; recognise that checkout too."""
        roots = {}
        for project in self.net.project_rows():
            repo = json.loads(project["config"]).get("repo_url")
            if repo and Path(repo).is_absolute():
                roots[str(Path(repo).resolve())] = project["slug"]
            root = Path(project["root"]).resolve()
            roots[str(root)] = project["slug"]
            for parent in (root, *root.parents):
                if (parent / ".git").exists():
                    roots[str(parent)] = project["slug"]
                    break
        return roots

    def scan_local(self, folder: Path) -> dict:
        """Preview a collection of checkouts, including projects registered under another name or symlink."""
        from ..forks import local

        result = local.scan(folder)
        roots = self._local_roots()
        for project in result["projects"]:
            project["existing"] = roots.get(project["path"])
        return result

    def import_local(self, folder: Path, paths: list[str], *, copies: bool = True, log=print) -> dict:
        """Import selected checkouts individually; a failed one never discards the rest of a collection.

        Registration alone runs no setup scripts, builds or agents, and does not change an existing branch.
        Existing checkouts keep ignored game files and toolchains; copies use the established cloning flow.
        """
        from ..forks import local

        folder = folder.expanduser().resolve()
        imported, errors = [], []
        for value in dict.fromkeys(paths):
            try:
                root = Path(value).expanduser().resolve()
                if root != folder and folder not in root.parents:
                    raise ValueError("The project is outside the folder you selected.")
                info = local.describe(root)
                old = self._local_roots().get(str(root))
                if old:
                    imported.append({"path": str(root), "slug": old, "existing": True})
                    log(f"Already imported: {root.name}")
                    continue
                if copies:
                    slug = self.clone(str(root), log=log)
                else:
                    slug = self._free_slug(_slug(root.name))
                    project = ForkProject(root, create_state=False)
                    cfg = {"kind": "fork", "origin": "local", "repo_url": str(root), "platform": "",
                           "version": next(iter(info["versions"]), None), "fork_kind": info["kind"], "ready": False,
                           "legal": {"basis": "personal-copy", "license": "the project's own license"}}
                    cfg["platform"] = project.detect_platform()
                    self._register(slug, root.name, f"local checkout at {root}", root, cfg, "imported local checkout")
                    log(f"Imported {root.name}; open it to check its setup and measure progress.")
                imported.append({"path": str(root), "slug": slug, "existing": False})
            except (OSError, ValueError, NetworkError, subprocess.TimeoutExpired) as error:
                errors.append({"path": value, "error": str(error)})
                log(f"Could not import {value}: {error}")
        return {"imported": imported, "errors": errors}

    def _free_slug(self, base: str) -> str:
        slug, n = base, 2
        while self.net.store.one("SELECT 1 FROM projects WHERE slug=?", slug) or (self.net.workspace / slug).exists():
            slug, n = f"{base}-{n}", n + 1
        return slug

    def _register(self, slug: str, title: str, description: str, root: Path, cfg: dict, event: str) -> None:
        with self.net.project_registration(slug=slug,name=title,description=description,
                arch="",big_endian=False,root=root,config=cfg) as (db,pid):
            db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                       "VALUES(?,?,?,?,?,?,?)", (pid, 1, "", None, "projects keep their headers in the tree", time.time(), ""))
            self.net._event(db, pid, None, "fork", event)

    def create_scratch(self, game: Path, console: consoles.Console, *, compiler: str | None = None, log=print,
                       scope: str | None = None, options: dict | None = None) -> str:
        """A game of a PROJECT-mode console (GameCube, Wii, PC, DS), from scratch: the console generates the
        community's kind of project for it (Console.create_project: dtk-template; for PC, decompdecomp's own from
        Ghidra's analysis; for DS, ds-decomp's), opened like a fork. `scope`: what the project covers (SCOPES), for
        a console whose import sets library code aside (Console.sets_aside); kept in the project's manifest.
        `options`: the user's answers to Console.import_options, given to create_project as keywords."""
        if scope is not None and scope not in SCOPES:
            raise NetworkError(f"a project covers the game's own code ({GAME!r}) or the whole program, not {scope!r}")
        scoped = {"scope": scope or GAME} if console.sets_aside else {}
        info = console.game_info(game)
        sha1 = info["sha1"]
        for p in self.net.project_rows():
            if json.loads(p["config"]).get("program_sha1") == sha1:
                log(f"already set up as {p['slug']}")
                return p["slug"]
        slug = self._free_slug(_slug(f"{info['title']} {info['id']}" if info.get("kind") != "dol" else info["title"]))
        dest = self.net.workspace / slug
        try:
            facts = console.create_project(dest, game, compiler=compiler, log=log, **scoped, **(options or {}))
            if scoped:  # (before the first measuring, which reads it)
                ForkProject(dest).update_manifest(**scoped)
        except BaseException:
            shutil.rmtree(dest, ignore_errors=True)
            raise
        cfg = {"kind": "fork", "origin": "scratch", "repo_url": None, "platform": facts["platform"],
               "version": facts["id"], "fork_kind": "manifest", "ready": False, "compiler": facts["compiler"],
               "program_sha1": sha1,
               "legal": {"basis": "personal-copy", "license": "personal use only",
                         "statement": "imported by the owner of this copy of the game, who confirmed it was legally obtained",
                         "confirmed_at": time.time()}}
        self._register(slug, facts["title"], f"{consoles.name(facts['platform'])} game {facts['id']}, from scratch",
                       dest, cfg, f"started {facts['id']} from scratch")
        self.check(slug, log=log)
        return slug

    def needs(self, slug: str) -> dict:
        _, fp, cfg = self.get(slug)
        return fp.needs(cfg.get("version")) | {"kind": fp.kind(), "versions": fp.versions(),
                                                "version": cfg.get("version") or fp.splat_default_version(),
                                                "readme": fp.readme(),
                                                "rom_reference_available": bool(cfg.get('game_sha1') and not cfg.get('ready')
                                                    and not cfg.get('rom_reference') and consoles.get(cfg.get('platform')).arch == 'mips'),
                                                "rom_reference_pending": bool((cfg.get('rom_reference') or cfg.get('rom_reference_staging'))
                                                                              and not cfg.get('ready'))}

    def adopt_rom_reference(self, slug: str, exported: Path, log=print) -> dict:
        """Set up an empty public import from a separately exported, owned ROM analysis."""
        from . import rom_reference_setup

        proj, _, cfg = self.get(slug)
        if cfg.get('ready') or cfg.get('rom_reference'):
            raise NetworkError('This project is already set up; its current work was kept.')
        if slug in self.net.links or slug in self.net.rooms:
            raise NetworkError('Leave the shared room before setting up a ROM-backed analysis.')
        if any(cfg.get(key) for key in ('progress_folder', 'save_folder', 'auto_commit_folder',
                                        'repository_sync_folder', 'export', 'auto_push')):
            raise NetworkError('This project has saved-folder or push settings; keep its current setup and review those first.')
        if consoles.get(cfg.get('platform')).arch != 'mips':
            raise NetworkError('ROM-backed imported analysis currently needs a MIPS project.')
        old_root = Path(proj['root']).resolve()
        expected_cfg = proj['config']
        staging = cfg.get('rom_reference_staging')
        if staging and (not isinstance(staging, dict) or staging.get('checkout') != str(old_root)
                        or staging.get('game_sha1') != cfg.get('game_sha1')
                        or staging.get('platform') != cfg.get('platform')
                        or staging.get('export') != str(exported.expanduser().resolve())):
            raise NetworkError('The saved setup checkpoint does not match this project or export.')
        stage = Path(staging['stage']) if staging and isinstance(staging.get('stage'), str) else None
        if staging and stage is None:
            raise NetworkError('The saved setup checkpoint is invalid.')
        store = self.net.project_store(proj['id'])
        check_cancel = getattr(log, 'check_cancel', lambda:None)
        def waiting():
            getattr(log, 'progress', lambda _:None)({'phase':'Waiting for the project tree'})
            log('Waiting for the project tree to become available')
        with self._tree(proj).exclusive(check_cancel=check_cancel, waiting=waiting), _queued_lock(self._build_locks[proj['id']], log):
            if store.one('SELECT 1 FROM functions WHERE project_id=? LIMIT 1', proj['id']):
                raise NetworkError('This project already has function work; its current setup was kept.')
            def checkpoint(path):
                nonlocal expected_cfg, stage
                with store.tx() as db:
                    current = db.execute('SELECT root,config FROM projects WHERE id=?', (proj['id'],)).fetchone()
                    if (current is None or Path(current['root']).resolve() != old_root or current['config'] != expected_cfg
                            or db.execute('SELECT 1 FROM functions WHERE project_id=? LIMIT 1', (proj['id'],)).fetchone()):
                        raise NetworkError('The project changed during setup; its existing work was kept. Try again.')
                    new_cfg = json.loads(current['config'])
                    new_cfg['rom_reference_staging'] = {'stage':str(path), 'checkout':str(old_root),
                        'game_sha1':cfg['game_sha1'], 'platform':cfg['platform'],
                        'export':str(exported.expanduser().resolve())}
                    expected_cfg = json.dumps(new_cfg)
                    db.execute('UPDATE projects SET config=? WHERE id=?', (expected_cfg, proj['id']))
                stage = path
            try:
                workspace = rom_reference_setup.prepare(old_root, exported, cfg.get('game_sha1') or '',
                                                        cfg.get('platform') or '', log=log,
                                                        checkpoint=checkpoint, resume_stage=stage)
            except ForkError as error:
                raise NetworkError(str(error)) from error
            adopted = False
            try:
                getattr(log, 'check_cancel', lambda:None)()
                with store.tx() as db:
                    current = db.execute('SELECT root,config FROM projects WHERE id=?', (proj['id'],)).fetchone()
                    if (current is None or Path(current['root']).resolve() != old_root or current['config'] != expected_cfg
                            or db.execute('SELECT 1 FROM functions WHERE project_id=? LIMIT 1', (proj['id'],)).fetchone()):
                        raise NetworkError('The project changed during setup; its existing work was kept. Try again.')
                    new_cfg = json.loads(current['config'])
                    new_cfg.pop('rom_reference_staging', None)
                    new_cfg['rom_reference'] = {'checkout':str(old_root), 'game_sha1':cfg['game_sha1']}
                    new_cfg['fork_kind'] = 'ROM-backed analysis'
                    new_cfg['ready'] = False
                    db.execute('UPDATE projects SET root=?,config=? WHERE id=?',
                               (str(workspace), json.dumps(new_cfg), proj['id']))
                adopted = True
                if stage is not None:
                    shutil.rmtree(stage, ignore_errors=True)
                # Persist the workspace before the potentially long measurement.
                # A stopped or interrupted job can resume without repeating the
                # export copy and target preparation; scores are always rechecked.
                log('Checking every source-backed function against the original game')
                rep = ForkProject(workspace, create_state=False).report(log=log)
                check_cancel()
                self.sync(slug, log=log, rep=rep)
                with store.tx() as db:
                    current = json.loads(db.execute('SELECT config FROM projects WHERE id=?', (proj['id'],)).fetchone()['config'])
                    current['ready'] = True
                    db.execute('UPDATE projects SET config=? WHERE id=?', (json.dumps(current), proj['id']))
                self.start_indexing(slug)
                return {'slug':slug, 'path':str(workspace), 'reference_checkout':str(old_root)}
            except BaseException:
                if not adopted:
                    shutil.rmtree(workspace, ignore_errors=True)
                else:
                    log('The prepared analysis was kept. Resume ROM-backed setup to finish checking it.')
                raise

    def resume_rom_reference(self, slug: str, log=print) -> dict:
        """Finish a previously staged ROM-backed analysis after an interrupted handoff."""
        proj, fp, cfg = self.get(slug)
        staging = cfg.get('rom_reference_staging')
        if staging and not cfg.get('rom_reference') and not cfg.get('ready'):
            if not isinstance(staging, dict) or not isinstance(staging.get('export'), str):
                raise NetworkError('The saved setup checkpoint is invalid.')
            return self.adopt_rom_reference(slug, Path(staging['export']), log=log)
        if not cfg.get('rom_reference') or cfg.get('ready'):
            raise NetworkError('There is no unfinished ROM-backed setup for this project.')
        check_cancel = getattr(log, 'check_cancel', lambda:None)
        def waiting():
            getattr(log, 'progress', lambda _:None)({'phase':'Waiting for the project tree'})
            log('Waiting for the project tree to become available')
        with self._tree(proj).exclusive(check_cancel=check_cancel, waiting=waiting), _queued_lock(self._build_locks[proj['id']], log):
            rep = fp.report(log=log)
            check_cancel()
            self.sync(slug, log=log, rep=rep)
            store = self.net.project_store(proj['id'])
            with store.tx() as db:
                current = json.loads(db.execute('SELECT config FROM projects WHERE id=?', (proj['id'],)).fetchone()['config'])
                current['ready'] = True
                db.execute('UPDATE projects SET config=? WHERE id=?', (json.dumps(current), proj['id']))
            self.start_indexing(slug)
            return {'slug':slug, 'path':proj['root'], 'reference_checkout':cfg['rom_reference']['checkout']}

    def setup(self, slug: str, game: bytes | Path | None, filename: str = "", log=print, move: bool = False) -> dict:
        """Add the user's game (bytes, or a file on disk) and run the project's setup, then measure it."""
        proj, fp, cfg = self.get(slug)
        saved = fp.progress_save()
        if saved:
            if self.net.project_store(slug).one("SELECT 1 FROM functions WHERE project_id=? LIMIT 1", proj["id"]):
                raise NetworkError("This import already has function work. Open its progress folder as a saved project instead.")
            from . import saves
            if not isinstance(game, Path):
                if game is not None:
                    raise NetworkError("Choose your game file on disk to restore this saved project.")
                game = fp.root / "baserom.z64"
            if not game.is_file():
                raise NetworkError("Choose your own copy of the game to restore the bundled progress.")
            log("Restoring bundled decompdecomp progress and verifying its saved functions…")
            result = saves.restore(self.net, str(saved[0]), game, log=log)
            if cfg.get("repo_url"):
                self.net._update_cfg(result["slug"], lambda c: c.__setitem__("repo_url", cfg["repo_url"]))
            # Keep the checkout: the restored ROM project is linked to its progress folder.
            if result["slug"] != slug:
                self.net.remove_project(slug)
            return result
        if game is not None:
            if isinstance(game, (bytes, bytearray)):
                tmp = fp.root / STATE / "upload.tmp"
                tmp.write_bytes(game)
                game, move = tmp, True
            self._match_version(proj, fp, cfg, Path(game), log)
            if not cfg.get("program_sha1"):  # which game it is: members of a room on it need the same one
                from .forkroom import game_identity

                try:
                    cfg["game_sha1"] = game_identity(Path(game))
                    self._save_cfg(proj, cfg)
                except (OSError, ForkError):
                    pass
            dest = fp.place_game(Path(game), filename or Path(game).name, cfg.get("version"), move=move, log=log)
            log(f"your copy of the game is at {dest.relative_to(fp.root)}")
        if game is None and fp.kind() == "splat" and cfg.get("version") is None:
            # Older imports may already have accepted a non-default edition without saving its version.
            # Recover only an unambiguous existing ROM; _match_version rechecks its actual hash.
            existing = [fp.root / f"baserom.{v}.z64" for v in fp.splat_baseroms()
                        if (fp.root / f"baserom.{v}.z64").is_file()]
            if len(existing) == 1:
                self._match_version(proj, fp, cfg, existing[0], log)
        if not fp.needs(cfg.get("version"))["auto"]:
            raise NetworkError("this project has its own setup: follow its README, then click Check again")
        fp.setup(cfg.get("version"), log=log)
        return self.check(slug, log=log)

    def _match_version(self, proj, fp: ForkProject, cfg: dict, game: Path, log) -> None:
        """A GameCube/Wii disc names its version (GP6E01, GP6P01...): use the project's matching version, or say
        which ones the project has, instead of failing deep in the build."""
        originals = fp.rom_originals()
        if originals:
            from ..consoles.n64.rom import file_hashes

            hashes = file_hashes(game)
            if game.stat().st_size == 0:
                raise NetworkError("That ROM file is empty (0 bytes). Select a complete copy of the game.\n"
                                   + hashes.describe())
            digest = hashes.normalized_sha1 or hashes.source_sha1
            byte_order = hashes.byte_order
            version = next((v for v, sha1 in originals.items() if sha1 == digest), None)
            if version is None:
                raise NetworkError("that ROM's SHA-1 doesn't match an original ROM supported by this project: "
                                   + ", ".join(f"{v}: {sha1}" for v, sha1 in originals.items())
                                   + "\n" + hashes.describe())
            if byte_order in ("n64", "v64"):
                log(f"your {byte_order} ROM matches after conversion to z64 byte order")
            if version != cfg.get("version"):
                log(f"your ROM matches the project's {version} version")
                cfg["version"] = version
                self._save_cfg(proj, cfg)
            return
        if md5s := {v: m for v, (_, m) in fp.md5_roms().items()}:  # (a project that names its originals by MD5: the Zelda decomps)
            from ..consoles.n64.rom import z64_file_md5

            digest = z64_file_md5(game)
            version = next((v for v, found in md5s.items() if digest in found), None) if digest else None
            if version is None:
                if digest:
                    raise NetworkError("that ROM isn't a version this project can be built from: its MD5 is not in the "
                                       f"project's checksum files (versions: {', '.join(md5s)}).\nMD5: {digest}")
                return
            if version != cfg.get("version"):
                log(f"your ROM matches the project's {version} version")
                cfg["version"] = version
                self._save_cfg(proj, cfg)
            return
        if fp.kind() != "dtk":
            return
        versions = fp.versions()
        from ..consoles.gc_wii import scratch as dtk  # dtk projects are GameCube and Wii ones

        gid = dtk.disc_id(game)
        if not gid or not versions or gid == cfg.get("version"):
            return
        if gid in versions:
            log(f"your disc is {gid}: using the project's {gid} version")
            cfg["version"] = gid
            self._save_cfg(proj, cfg)
        elif all(re.fullmatch(r"[A-Z0-9]{6}", v) for v in versions):
            raise NetworkError(f"this disc is {gid}, but the project decompiles {', '.join(versions)}: "
                               "pick your copy of one of those versions")

    def check_rom(self, slug: str, log=print) -> dict:
        """A game started from scratch: rebuild its program and compare it with the user's copy (its console's
        check_rebuild); what it says is kept in the project's .decomp.wtf.json and shown on the project."""
        proj, fp, cfg = self.get(slug)
        manifest = fp.manifest or {}
        console = consoles.get(manifest.get("platform"))
        if cfg.get("origin") != "scratch" or consoles.REBUILD_CHECK not in console.features:
            raise NetworkError(f"{console.name or 'this'} projects started from scratch don't rebuild here")
        with self._build_locks[proj["id"]]:  # not while an agent's compile builds in the same tree
            result = console.check_rebuild(fp, manifest["version"], log=log)
        manifest["rebuild"] = result | {"t": time.time()}
        write_manifest(fp.root, manifest)
        return result

    def set_scope(self, slug: str, scope: str, log=print) -> dict:
        """What the project covers (forks/project.py SCOPES): the game's own code, or the whole program. Kept in its
        manifest, so it travels with the project's folder; measuring again then opens its set-aside functions to
        agents and counts them (or keeps them out again). Hand-written assembly stays assembly either way. The whole
        program also brings in what the project's import left unanalysed (Console.unanalysed), once. Returns the new
        measures."""
        if scope not in SCOPES:
            raise NetworkError(f"a project covers the game's own code ({GAME!r}) or the whole program, not {scope!r}")
        proj, fp, cfg = self.get(slug)
        if not fp.manifest:
            raise NetworkError("this project has no decompdecomp manifest, so it has no set-aside code to choose for")
        if fp.scope != scope:
            fp.update_manifest(scope=scope)
            with self.net.project_store(slug).tx() as db:
                self.net._event(db, proj["id"], None, "scope", "this project covers the whole program now"
                                if scope != GAME else "this project covers the game's own code now")
        if scope == PROGRAM and self._unanalysed(fp, cfg) and self.analyse_unanalysed(slug, log=log) is not None:
            return self.get(slug)[2].get("measures") or {}  # (measured again with what it brought in)
        return self.sync(slug, log=log)

    def _unanalysed(self, fp: ForkProject, cfg: dict) -> str | None:
        """What the project's import left unanalysed that a new analysis can bring in (Console.unanalysed), or None.
        A console that can't tell (its program missing, say) has nothing to offer."""
        try:
            return consoles.get(cfg.get("platform")).unanalysed(fp) if fp.manifest else None
        except Exception:  # noqa: BLE001  Settings shows without it rather than failing
            return None

    def analyse_unanalysed(self, slug: str, log=print) -> str | None:
        """Bring in what the project's import left unanalysed (Console.analyse_unanalysed: a new analysis of that code
        alone, through reanalyse, keeping every match, note and name). Returns what changed (None: nothing)."""
        proj, fp, cfg = self.get(slug)
        if not self._unanalysed(fp, cfg):
            return None
        return consoles.get(cfg.get("platform")).analyse_unanalysed(self.net, slug, log=log)

    def _matched_now(self, proj) -> dict[tuple[str, str, int], str]:
        """The project's matched functions, by (unit, symbol, nth) as sync keys them: their names."""
        return {(r["unit"], self._meta(r).get("symbol"), self._meta(r).get("nth", 0)): r["name"]
                for r in self.net.store.all("SELECT * FROM functions WHERE project_id=? AND status='matched'",
                                            proj["id"])}

    def _lost_matches(self, fp: ForkProject, matched: dict[tuple[str, str, int], str], broken_before: set[str],
                      log=print):
        """Build the whole project and measure it: the matched functions that don't match now (a unit that no
        longer builds, a function its report no longer has or scores below 100%), by name, with the report and the
        units that didn't build, for sync to take as they are. A function in a unit that didn't build before the
        change either (`broken_before`: a source an agent left mid-edit) isn't counted: that isn't the change's
        doing, and sync reopens it as it does without one. A report objdiff can't make raises (ObjdiffError,
        ForkError): what the change did can't be told then."""
        failed: list[str] = []
        fp.build_all(log=log, failed=failed)
        rep = fp.report()
        broken = fp.failed_units(failed)
        data = {u.name: _data_symbols(u.target) for u in fp.units()}
        scores: dict[tuple[str, str, int], float] = {}
        nth: dict[tuple[str, str], int] = defaultdict(int)
        for u in rep.get("units", []):
            for f in u.get("functions", []):
                if f["name"] in data.get(u["name"], ()):
                    continue
                k = nth[(u["name"], f["name"])]
                nth[(u["name"], f["name"])] += 1
                scores[(u["name"], f["name"], k)] = float(f.get("fuzzy_match_percent") or 0)
        lost = sorted(name for key, name in matched.items()
                      if key[0] not in broken_before and (key[0] in broken or scores.get(key, 0) < 100))
        return lost, rep, broken

    @staticmethod
    def _keep_going(cmd: list[str]) -> list[str]:
        """A ninja setup step that goes on past a source that doesn't compile (-k 0), so every failure is named."""
        return [*cmd, "-k", "0"] if cmd and Path(cmd[0]).name.startswith("ninja") and "-k" not in cmd else cmd

    @staticmethod
    def _source_digests(fp) -> dict[str, str]:
        """{source file (relative): its SHA-1}, for every file under src/."""
        src = fp.root / "src"
        return {f.relative_to(fp.root).as_posix(): hashlib.sha1(f.read_bytes()).hexdigest()
                for f in src.rglob("*") if f.is_file()} if src.is_dir() else {}

    def _already_broken(self, fp, failed: list[str], sources: dict[str, str]) -> list[str]:
        """The sources behind `failed`, when every failed target is a unit's own object compiled from a source that
        was there before (`sources`) and is unchanged: then the failures are those files', not a new analysis's.
        Empty when anything else failed (a delinked target, a link, a new source), or nothing was named."""
        if not failed:
            return []
        units = {fp._target(u.base): u for u in fp.units() if u.base is not None}
        now = self._source_digests(fp)
        stale = []
        for target in failed:
            unit = units.get(os.path.normpath(target))
            source = unit.source if unit is not None else None
            if not source or source not in sources or now.get(source) != sources[source]:
                return []
            stale.append(source)
        return sorted(set(stale))

    def reanalyse(self, slug: str, step, paths=("config",), fix=False, log=print, matches=False,
                  again: list[str] | None = None, after=None) -> str | None:
        """A console's improved analysis of its games, applied to a project made before it (Console.on_start): `step`
        changes the project's `paths` (its config, its build tools; its source files keep their ranges, so the work in
        them stays) and may add files (source files for code it found), and says what it found, as a sentence, or None
        when there's nothing to change. The project is set up again and, where the
        console checks its rebuild, the game rebuilt: a rebuild identical before and not after takes the change back,
        and so does one that differs otherwise than before, unless `fix` (a fix to its build, which may mend part).
        `matches` (a change to its build tools): every function that matched before is measured again, and one that
        no longer matches takes the change back too. The rebuild check never looks at matches, and the sync after it
        would reopen them, so agents would start rewriting C that was right. A unit that didn't build before the
        change either doesn't count against it (_lost_matches).
        `after(fp, restored)`: what the console does once the project is set up again (an Xbox 360 project renames
        the callees its C named by offset); it notes each file's text in `restored` before it writes it, so taking
        the change back puts those files back too. It returns a note for the sentence, or None.
        `again`: a change taken back for a reason that isn't its own is said there (the project didn't build without
        it either, or objdiff couldn't measure it with it), so the caller can try it again later rather than count it
        as tried; it stays empty when the change was kept or the change itself was the reason.
        The project's feed says what happened. Returns the sentence (None: nothing changed)."""
        proj, fp, cfg = self.get(slug)
        console = consoles.get(cfg.get("platform"))
        # the manifest's, as check_rom: the config may hold the game's id ("C32P"), and the build's folder is "c32p"
        version = (fp.manifest or {}).get("version") or cfg.get("version")
        checks = cfg.get("origin") == "scratch" and consoles.REBUILD_CHECK in console.features
        paths = [p for p in paths if (fp.root / p).exists()]  # git refuses a path the project hasn't
        # Without a git repository (an Xbox 360 project made from scratch has none) `git checkout` takes nothing back:
        # a reimport whose build failed said "taken back" and left its new config and 1,327 new source files behind,
        # with the project's database still on the old functions. Such a project is snapshotted here instead.
        versioned = fp.git("rev-parse", "--is-inside-work-tree")[0]
        watched = sorted({*paths, "src"})

        def files() -> set[Path]:
            return {f for d in watched if (fp.root / d).is_dir() for f in (fp.root / d).rglob("*") if f.is_file()}

        def untracked() -> set[str]:
            if not versioned:
                return {str(f.relative_to(fp.root)) for f in files()}
            ok, out = fp.git("ls-files", "-z", "--others", "--exclude-standard")
            return set(out.split("\0")) - {""} if ok else set()

        snapshot = {} if versioned else {f: f.read_bytes() for d in paths for f in (fp.root / d).rglob("*") if f.is_file()}

        restored: dict = {}  # source files `after` changed: {path: their text before}

        def undo() -> None:  # the files the step added go too (agents can't add any: the tree is the step's)
            for path, text in restored.items():
                path.write_text(text, encoding="utf-8")
            if versioned:
                fp.git("checkout", "HEAD", "--", *paths)
            else:
                for f, data in snapshot.items():
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_bytes(data)
            for rel in untracked() - there:
                (fp.root / rel).unlink(missing_ok=True)

        measured, broken = None, set()  # (the report the matches were measured by: sync takes it)
        later = " for now" if again is not None else ""
        with self._tree(proj).exclusive(), self._build_locks[proj["id"]]:
            before = (fp.manifest or {}).get("rebuild") or {}
            matched = self._matched_now(proj) if matches else {}
            broken_before: set[str] = set()
            if matched:  # (what doesn't build before the change isn't its doing: a source an agent left mid-edit)
                failed: list[str] = []
                fp.build_all(log=log, failed=failed)
                broken_before = fp.failed_units(failed)
            there = untracked()
            sources = self._source_digests(fp)
            try:
                said = step(fp)
            except (ForkError, NetworkError, OSError) as e:
                undo()
                said, kept = f"a new analysis of the game couldn't be applied, and the project stays as it was: {e}", False
            else:
                if said is None:
                    return None
                failed: list[str] = []
                commands = fp.setup_commands(version)
                setup = [fp.run(self._keep_going(cmd), log=log, failed=failed)[0] for cmd in commands]
                only_ninja = all(ok or (cmd and Path(cmd[0]).name.startswith("ninja")) for ok, cmd in zip(setup, commands))
                if not all(setup) and only_ninja and (stale := self._already_broken(fp, failed, sources)):
                    # Agents' work in progress that didn't compile before and still doesn't: not the analysis's
                    # doing (it changes no source). Five such files of 3,511 took one game's reimport back.
                    setup = [True]
                    said += (f"; {len(stale)} source file{'s' if len(stale) != 1 else ''} that didn't compile before "
                             f"still don't: {', '.join(stale[:5])}")
                if after is not None and all(setup):
                    # what the console does once the project is set up again (an Xbox 360 project renames the
                    # callees its C named by offset); the files it changes come back if the change is taken back
                    try:  # (it notes each file's text in `restored` before it writes it: an error midway is put back)
                        note = after(fp, restored)
                    except (ForkError, NetworkError, OSError) as e:
                        note, setup = None, [False]
                        log(f"after the new analysis: {e}")
                    if note:
                        said += f"; {note}"
                rebuilt = console.check_rebuild(fp, version, log=log) if checks and all(setup) else {"identical": None}
                # the config says more about the same bytes: a rebuild that differs where it didn't is its doing
                kept = all(setup) and (not checks or rebuilt.get("identical") or not before.get("identical") and (
                    fix or rebuilt.get("detail") == before.get("detail")))
                lost, unmeasured = [], None
                if kept and matched:
                    try:
                        lost, measured, broken = self._lost_matches(fp, matched, broken_before, log=log)
                    except (ObjdiffError, ForkError) as e:
                        unmeasured = str(e)
                    kept = not lost and unmeasured is None
                if not kept:
                    undo()
                    set_up_again = [fp.run(cmd, log=log)[0] for cmd in fp.setup_commands(version)]
                    if lost or unmeasured is not None:  # (the objects go back to what the old ones made)
                        fp.build_all(log=log)
                    if unmeasured is not None:
                        said = (f"a new analysis of the game ({said}) was taken back{later}: objdiff couldn't "
                                f"measure the project with it, so its matches couldn't be checked ({unmeasured})")
                        if again is not None:
                            again.append("objdiff couldn't measure the project")
                    elif lost:
                        shown = ", ".join(lost[:LOST_SHOWN]) + (f" and {len(lost) - LOST_SHOWN} more"
                                                               if len(lost) > LOST_SHOWN else "")
                        said = (f"a new analysis of the game ({said}) was taken back: {len(lost)} matched "
                                f"function{'s' * (len(lost) != 1)} no longer matched with it ({shown})")
                    elif not all(setup) and not all(set_up_again):  # (a source that doesn't compile stops the build)
                        said = (f"a new analysis of the game ({said}) was taken back{later}: the game doesn't build "
                                "with it, and doesn't without it either, so that isn't its doing")
                        if again is not None:
                            again.append("the project doesn't build")
                    else:
                        said = (f"a new analysis of the game ({said}) was taken back: the game "
                                f"{'no longer rebuilt byte for byte' if all(setup) else 'no longer built'} with it")
                else:
                    if checks:  # what the project shows (check_rom)
                        manifest = json.loads((fp.root / ".decomp.wtf.json").read_text(encoding="utf-8"))
                        manifest["rebuild"] = rebuilt | {"t": time.time()}
                        write_manifest(fp.root, manifest)
                    if added := paths + sorted(untracked() - there):  # (none: `git commit --` takes what's staged)
                        self._commit_paths(proj, fp, added, f"Analyse the game again: {said}\n\nBy decompdecomp.")
        if kept:
            self.sync(slug, log=log, rep=measured, broken=broken)
        with self.net.project_store(slug).tx() as db:
            self.net._event(db, proj["id"], None, "analysis", said)
        log(said)
        return said if kept else None

    def reimport(self, slug: str, game: Path, log=print) -> dict:
        """Settings' Reimport for a project decompdecomp made (Console.reimport: PC analyses its program again), every
        match, note and name kept. Returns what the GUI says: functions, matched, and what changed."""
        proj, fp, cfg = self.get(slug)
        if cfg.get("origin") != "scratch" or not consoles.get(cfg.get("platform")).reimports:
            raise NetworkError("this project's own build sets its functions: it can't be reimported")
        said = consoles.get(cfg.get("platform")).reimport(self.net, slug, game, log=log)
        agg = self.net.project_store(slug).one("SELECT COUNT(*) AS n, COALESCE(SUM(status='matched'), 0) AS m FROM functions WHERE "
                                 "project_id=?", proj["id"])
        return {"slug": slug, "functions": agg["n"], "matched": agg["m"],
                "said": said or "the new analysis changed nothing (or was taken back: the project's feed says why)"}

    def check(self, slug: str, log=print, build: bool = False) -> dict:
        """After a manual setup (or to refresh): pick the project up once it has an objdiff.json. `build` (the
        project page's Re-measure and Check again): its build runs first, so sources changed outside decompdecomp (a
        rollback, an editor) are measured as they are; a measure reads build/ as it is, and a rolled-back Xbox game
        measured its broken build again and again."""
        proj, fp, cfg = self.get(slug)
        if (cfg.get('rom_reference') or cfg.get('rom_reference_staging')) and not cfg.get('ready'):
            raise NetworkError('Resume ROM-backed setup before re-measuring the project.')
        if not (fp.root / "objdiff.json").exists():
            log("Preparing the project's missing objdiff configuration from verified original code")
            if build:
                # A manual build may already have succeeded. Retry reference generation through the
                # same path as import, rather than requiring the user to select their ROM again.
                with self._tree(proj).exclusive(), self._build_locks[proj["id"]]:
                    fp.generate_objdiff(version=cfg.get("version"), log=log)
            else:
                fp.generate_objdiff(version=cfg.get("version"), log=log)
            if not (fp.root / "objdiff.json").exists():
                raise NetworkError("This project still has no objdiff.json. Automatic reference generation needs "
                                   "a supported Splat layout and its original game image; finish its README setup "
                                   "and click Check again.")
        cfg["ready"] = True
        self._save_cfg(proj, cfg)
        if build:
            log("building what changed since the last build")
            failed: list[str] = []
            reference = bool(fp.objdiff_config().get('rom_reference_manifest'))
            check_cancel = getattr(log, 'check_cancel', lambda:None)
            def waiting():
                getattr(log, 'progress', lambda _:None)({'phase':'Waiting for the project tree'})
                log('Waiting for the project tree to become available')
            tree = (self._tree(proj).exclusive(check_cancel=check_cancel, waiting=waiting)
                    if reference else self._tree(proj).exclusive())
            build_lock = _queued_lock(self._build_locks[proj['id']], log) if reference else self._build_locks[proj['id']]
            with tree, build_lock:
                if reference:
                    # The ROM report compiles each real source from a fresh snapshot.
                    # A preceding build would repeat every compile and produce no
                    # reusable candidate objects for this judge.
                    rep = fp.report(log=log)
                else:
                    ok, output = fp.build_all(log=log, failed=failed)
                    if not ok and not failed:
                        raise NetworkError("The project build failed without identifying which objects failed, so its "
                                           f"previous objects cannot be measured safely. Fix the build and try again:\n{_tail(output)}")
                    rep = fp.report()
            # a unit whose source doesn't build keeps its last object: what it matched then doesn't count now
            measures = self.sync(slug, log=log, rep=rep, broken=fp.failed_units(failed))
        else:
            measures = self.sync(slug, log=log)
        if fp.linkable():
            self.link_soon(slug)  # files that are finished but not linked yet (in the project as it came, too)
        return measures

    JUDGE_FROM = 90.0  # objdiff's raw score from which a function with matched C is judged again (_judged_matches)

    def _judged_matches(self, proj, fp, units, rows, all_rows, broken) -> set[tuple[str, str]]:
        """(unit, symbol) of the functions the app's judge calls matched though objdiff's raw report says under 100%.

        A match is judged per function (ForkProject.diff: a resolved address and the symbol that names it are one
        operand, a signed displacement and the half it names are one value), while the report's percent comes from
        objdiff's own rows. Measuring the whole project from the report reopened every match whose only difference
        was such an operand: on one Xbox 360 game a Check again took 7 matches, and earlier ones 25 more, that the
        judge still confirms. Only functions that are matched, or were (their matched C kept), and that the report
        puts at JUDGE_FROM or more are judged again, so a measure stays one diff per such function at most."""
        prior = {}
        for r in all_rows:
            prior.setdefault((r["unit"], self._meta(r).get("symbol")), r)
        keys = all_rows[0].keys() if all_rows else ()
        recheck = []
        for uname, f in rows:
            raw = f.get("fuzzy_match_percent")
            old = prior.get((uname, f["name"]))
            # matched, or was, or has C of its own written: on one Xbox 360 game 231 functions whose C the judge
            # calls identical read 95-99% in objdiff's raw rows (a relocation's spelling), and were never counted
            written = old is not None and (old["status"] == "matched" or any(
                k in keys and old[k] for k in ("matched_source", "best_source")))
            if (raw is None or not self.JUDGE_FROM <= raw < 100 or uname in broken or not written
                    or self._meta(old).get("reopened")):  # given back on purpose: not matched again by a measure
                continue
            recheck.append((uname, f["name"]))
        confirmed: set[tuple[str, str]] = set()
        if not recheck:
            return confirmed
        with self._tree(proj).exclusive():  # never read an object while a build writes it
            for uname, sym in recheck:
                unit = units.get(uname)
                if unit is None:
                    continue
                try:
                    if fp.diff(unit, sym).matched:
                        confirmed.add((uname, sym))
                except (ObjdiffError, ForkError):
                    pass
        return confirmed

    def sync(self, slug: str, log=print, rep: dict | None = None, broken: set[str] = frozenset(),
             agent: Agent | None = None) -> dict:
        """Measure the whole project with objdiff (or take a report just made) and update every function's state.
        Functions in `broken` units (sources that don't build) don't count as matched. Functions that match now and
        didn't before are recorded as matches (credited to `agent`, whose change it was)."""
        proj, fp, cfg = self.get(slug)
        if rep is None:
            log("measuring progress with objdiff")
            try:
                with self._tree(proj).exclusive():  # never read an object while a build writes it
                    rep = fp.report(log=log) if fp.objdiff_config().get('rom_reference_manifest') else fp.report()
            except (ObjdiffError, ForkError) as e:
                raise NetworkError(f"objdiff couldn't measure the project: {e}") from None
        units = {u.name: u for u in fp.units()}
        addresses = consoles.get(cfg.get("platform")).function_addresses(fp)
        # Reports can contain thousands of data-only assets. Only units with reported functions can
        # contribute a misclassified data symbol, so opening the others cannot change the result.
        function_units = {u["name"] for u in rep.get("units", []) if u.get("functions")}
        data = {n: _data_symbols(u.target) for n, u in units.items() if n in function_units}
        rows = [(u["name"], f) for u in rep.get("units", []) for f in u.get("functions", [])
                if f["name"] not in data.get(u["name"], ())]
        listed = _set_aside(fp)
        aside = listed if fp.scope == GAME else {}  # the whole program: set-aside code is worked on and counted
        console, version = consoles.get(cfg.get("platform")), (fp.manifest or {}).get("version") or cfg.get("version")
        # real names a report doesn't give (a PC game's stay _func_0041B470@8): how the source spells them
        reals = console.real_names(fp, version)
        generated = console.generated_functions(fp, version)  # no C of their own makes them (a PC game's EH stubs)
        counts: dict[str, int] = defaultdict(int)
        for _, f in rows:
            counts[f["name"]] += 1
        # Complete relocation-free SDK bodies can be identified in reference objects too.
        # Read only units with a plausible size and leave COFF and unknown bodies unchanged.
        from ..forks.sdk_evidence import identities as sdk_identities
        sdk_sizes = set(console.sdk_assembly_sizes)
        sdk_units = {uname for uname, f in rows if int(f.get('size', 0)) in sdk_sizes
                     and (f.get('fuzzy_match_percent') or 0) < 100}
        sdk_evidence = {uname: sdk_identities(console, fp.root, units[uname].target)
                        for uname in sdk_units if uname in units}
        # Reference-only dispatch tables have no C source; check their complete object
        # bodies before candidate preparation, and recompute on every measurement.
        from ..forks.assembly_evidence import dispatches
        assembly_units = {uname for uname, f in rows if int(f.get('size', 0)) in (8, 12)
                          and (f.get('fuzzy_match_percent') or 0) < 100}
        assembly_evidence = {uname: dispatches(console, fp.root, units[uname].target)
                             for uname in assembly_units if uname in units}
        all_rows = self.net.project_store(slug).all("SELECT * FROM functions WHERE project_id=?", proj["id"])
        existing = {(r["unit"], self._meta(r).get("symbol"), self._meta(r).get("nth", 0)): r for r in all_rows}
        confirmed = self._judged_matches(proj, fp, units, rows, all_rows, broken)
        used = {r["name"] for r in all_rows}
        nth: dict[tuple[str, str], int] = defaultdict(int)  # a unit can hold two functions of the same name
        held = {u: self._held(proj, u) for u in {r["unit"] for r in all_rows if '"held"' in (r["meta"] or "")}}
        texts: dict[str, str | None] = {}  # unit -> its source, for functions that match now
        # a function whose code moved to another file of its module (a split) keeps its row: attempts, notes, claims
        here: set[tuple[str, str, int]] = set()
        seen: dict[tuple[str, str], int] = defaultdict(int)
        for uname, f in rows:
            here.add((uname, f["name"], seen[(uname, f["name"])]))
            seen[(uname, f["name"])] += 1
        moved: dict[tuple[str, str], list] = defaultdict(list)  # (module, symbol) -> rows no unit has any more
        for key, r in existing.items():
            if key not in here and key[0]:
                moved[(key[0].split("/", 1)[0], key[1])].append(r)
        by_symbol: dict[str, list] = defaultdict(list)  # symbol -> the moved keys holding it
        for key in moved:
            by_symbol[key[1]].append(key)
        with self.net.project_store(slug).tx() as db:
            claimed = ({r['function_id'] for r in db.execute(
                'SELECT c.function_id FROM claims c JOIN functions f ON f.id=c.function_id WHERE f.project_id=?',
                (proj['id'],))} if any(sdk_evidence.values()) or any(assembly_evidence.values()) else set())
            if fp.scope == GAME:
                for uname, f in rows:
                    sym = f['name']
                    proof = sdk_evidence.get(uname, {}).get(sym)
                    old = existing.get((uname, sym, 0))
                    if (counts[sym] == 1 and proof and proof['bytes'] == int(f.get('size', 0))
                            and (f.get('fuzzy_match_percent') or 0) < 100
                            and not (old is not None and (old['id'] in claimed or old['status'] == 'matched'
                                                       or self._meta(old).get('reopened')))):
                        aside.setdefault(sym, 'Verified SDK assembly; excluded from C matching.')
            for uname, f in rows:
                sym = f["name"]
                k = nth[(uname, sym)]
                nth[(uname, sym)] += 1
                fuzzy = f.get("fuzzy_match_percent") if uname not in broken else None
                size = int(f.get("size", 0))
                n = max(1, size // 4)
                u = units.get(uname)
                md = f.get("metadata") or {}
                meta = {"symbol": sym, "demangled": md.get("demangled_name"), "source": u.source if u else None}
                if k:
                    meta["nth"] = k
                if real := reals.get(sym):
                    meta["real"] = real
                old = existing.get((uname, sym, k))
                mkey = (uname.split("/", 1)[0], sym)
                if old is None and not moved.get(mkey) and counts[sym] == 1 and len(by_symbol[sym]) == 1 \
                        and moved.get(by_symbol[sym][0]):
                    # moved to another file of no module (an Xbox 360 game's files are all top level): one function
                    # of that symbol, and one row that lost its file. A reimport moved 22 such out of the way of
                    # matched code, and they were marked gone with their history instead of following
                    mkey = by_symbol[sym][0]
                if old is None and moved.get(mkey):
                    old = moved[mkey].pop(0)
                    name = sym if counts[sym] == 1 else f"{sym}@{uname}" + (f"#{k + 1}" if k else "")
                    used.discard(old["name"])
                    while name in used:
                        name += "'"
                    used.add(name)
                    db.execute("UPDATE functions SET unit=?, name=? WHERE id=?", (uname, name, old["id"]))
                if old is not None and "naming" in self._meta(old):
                    meta["naming"] = self._meta(old)["naming"]
                if old is not None and "held" in self._meta(old):
                    meta["held"] = self._meta(old)["held"]
                    if sym in held.get(uname, ()):
                        fuzzy = None if fuzzy is None else min(fuzzy, 99.99)
                if old is not None:  # its code grew (pieces joined to it): why it was set aside was about a piece
                    was = self._meta(old)
                    kept = _KEPT_KEYS if old["size"] == size else ("reopened",)
                    previous_proof = was.get('verified_assembly')
                    fork_proof = isinstance(previous_proof, dict) and previous_proof.get('verification_method') == 'fork-sdk-digest'
                    meta.update({k: v for k, v in was.items() if k in kept
                                 and not (k == "asm_code" and (was.get("set_aside") or was.get("fork_dispatch")))
                                 and not (k == 'sdk_identity' and fork_proof)})  # (set aside: decided below)
                if sym in generated and not meta.get("reopened"):  # set aside as assembly is, whatever the scope
                    meta["asm_code"] = generated[sym]
                if sym in aside:  # code the project says isn't the game's own (library code, middleware)
                    meta["asm_code"] = aside[sym]
                    meta["set_aside"] = True  # and progress takes it off, as no C code is (network.SET_ASIDE)
                writable = u and u.source and Path(u.source).suffix.lower() not in ('.s', '.asm')
                # the judge's 100%, not objdiff's raw rows (a held function stays under 100, as above)
                judged = fuzzy is not None and (uname, sym) in confirmed and sym not in held.get(uname, ())
                if judged:
                    fuzzy = 100.0
                status = "matched" if fuzzy is not None and fuzzy >= 100 else "open" if writable else "nosource"
                proof = sdk_evidence.get(uname, {}).get(sym)
                if (status != 'matched' and counts[sym] == 1 and proof and proof['bytes'] == size
                        and not meta.get('reopened') and not (old is not None and
                            (old['id'] in claimed or old['status'] == 'matched'))):
                    meta.pop('not_c', None)
                    meta.pop('asm_twin', None)
                    meta['verified_assembly'] = proof
                    meta['sdk_identity'] = proof['name']
                    meta['sdk_display'] = {'name': proof['name'], 'names': proof['names'], 'corpora': [proof['corpus']]}
                    meta['asm_code'] = 'Verified SDK assembly; excluded from C matching.'
                    meta['set_aside'] = True
                    status = 'asm'
                dispatch = assembly_evidence.get(uname, {}).get(sym)
                if (status not in ('matched', 'asm') and counts[sym] == 1 and dispatch and dispatch['bytes'] == size
                        and not meta.get('reopened') and not (old is not None and
                            (old['id'] in claimed or old['status'] == 'matched' or old['best_source']))):
                    meta['fork_dispatch'] = dispatch
                    meta['asm_code'] = dispatch['reason']
                    status = 'asm'
                if status == "open" and any(meta.get(k) for k in _ASM_KEYS):
                    status = "asm"  # hand-written assembly (here or in its twin elsewhere): not for agents
                score = None if fuzzy is None else scaled(fuzzy, n)
                vram = md.get("virtual_address")
                if vram is None:
                    vram = addresses.get((uname, sym))
                vram = int(vram) if vram is not None else old["vram"] if old is not None else None
                if old is None:
                    name = sym if counts[sym] == 1 else f"{sym}@{uname}" + (f"#{k + 1}" if k else "")
                    while name in used:
                        name += "'"
                    used.add(name)
                    db.execute("INSERT INTO functions(project_id,name,size,n_insns,status,best_score,unit,vram,meta,asm) "
                               "VALUES(?,?,?,?,?,?,?,?,?,?)", (proj["id"], name, size, n, status, score, uname,
                                                              vram, json.dumps(meta), ""))
                else:
                    # a better attempt kept elsewhere stays the best; a 0 (identical) of a function that no longer
                    # matches doesn't: the queue and briefs would say it's done
                    if status != "matched" and old["best_source"] and old["best_score"] and old["status"] != "matched":
                        score = old["best_score"] if score is None else min(score, old["best_score"])
                    # only what changed: SQLite writes a row's pages even when its values are the same, and a
                    # GameCube game's 34,000 functions rewritten on every sync were most of what the app wrote
                    if (old["size"], old["n_insns"], old["status"], old["best_score"], self._meta(old), old["vram"]) != \
                            (size, n, status, score, meta, vram):
                        db.execute("UPDATE functions SET size=?, n_insns=?, status=?, best_score=?, meta=?, vram=? WHERE id=?",
                                   (size, n, status, score, json.dumps(meta), vram, old["id"]))
                    if old["status"] == "matched" and status != "matched":
                        self._reopened(db, proj, old, "full report" + (", the unit doesn't build" if uname in broken
                                                                         else ""), fuzzy,
                                       held=fuzzy is not None and sym in held.get(uname, ())
                                       and float(f.get("fuzzy_match_percent") or 0) >= 100)
                    if status == "matched" and old["status"] != "matched":
                        if uname not in texts:
                            try:
                                texts[uname] = (fp.root / u.source).read_text(errors="replace",
                                                                              encoding="utf-8") if u and u.source else None
                            except OSError:
                                texts[uname] = None
                        self._matched(db, proj, old, agent, texts[uname])
            gone = [r["id"] for rs in moved.values() for r in rs]  # functions no unit has any more
            if gone:
                with_history = {r["function_id"] for r in db.execute(
                    f"SELECT DISTINCT function_id FROM attempts WHERE function_id IN ({','.join('?' * len(gone))})", gone)}
                for fid in gone:
                    if fid in with_history:
                        db.execute("UPDATE functions SET status='nosource', meta=json_set(COALESCE(meta, '{}'), "
                                   "'$.gone', 1) WHERE id=?", (fid,))  # (network.IN_BUILD)
                    else:
                        for table in ("claims", "notes"):
                            db.execute(f"DELETE FROM {table} WHERE function_id=?", (fid,))
                        db.execute("DELETE FROM functions WHERE id=?", (fid,))
            m = objdiff.game_measures(rep, set(aside))  # % of the game's own code: set-aside code doesn't count
            self.net._event(db, proj["id"], None, "sync", f"{float(m.get('matched_code_percent', 0)):.2f}% of code matches")
        log(f"{m.get('matched_functions', 0)}/{m.get('total_functions', 0)} functions match, "
            f"{float(m.get('matched_code_percent', 0)):.2f}% of code")
        from ..forks.linkedimages import populations
        cfg["progress_populations"] = populations(fp.root, rep, set(aside))
        cfg["measures"] = m
        cfg["uncovered"] = self._count_uncovered(rep)
        # what the project's set-aside list names, whatever its scope: the Settings panel's choice says how many
        mine = [uname for uname, f in rows if f["name"] in listed]
        cfg["set_aside"] = {"functions": len(mine), "without_source": sum(
            1 for uname in mine if not (units.get(uname) and units[uname].source))} if mine else None
        self._save_cfg(proj, cfg)
        if cfg.get("ready"):
            self.start_indexing(slug)
        return m

    # ------------------------------------------------------------------ linking
    # The end of a decomp is not a matching function but a linked file: configure.py marks it Matching, the game is
    # built from its C and checked against its checksums. decompdecomp does that for every file the moment its code and
    # data match, and keeps it only when the whole game still builds byte for byte.

    @staticmethod
    def _finished(unit: dict) -> bool:
        m = unit.get("measures") or {}
        tc, td = int(m.get("total_code") or 0), int(m.get("total_data") or 0)
        return bool(tc or td) and int(m.get("matched_code") or 0) == tc and int(m.get("matched_data") or 0) == td

    def link_candidates(self, proj, fp: ForkProject, rep: dict) -> list[str]:
        """Source files not linked yet whose every unit matches in code and data (and loads the original's constants)."""
        states = fp.link_states()
        known_link_failed: set[str] = set()
        try:
            cfg = self.net.config(proj) or {}
            lf = cfg.get("link_failed")
            if isinstance(lf, dict):
                known_link_failed = set(lf.keys())
        except Exception:
            pass
        units: dict[str, list[dict]] = defaultdict(list)
        for u in rep.get("units", []):
            src = (u.get("metadata") or {}).get("source_path")
            if src:
                units[src].append(u)
        return sorted(src for src, us in units.items() if states.get(src, ("",))[0] == "NonMatching"
                      and src not in known_link_failed
                      and all(self._finished(u) and not self._held(proj, u["name"]) for u in us))

    def link(self, slug: str, log=print, agent: Agent | None = None) -> dict:
        """Link every finished file into the game, keeping only what the project's checksum check accepts."""
        proj, fp, cfg = self.get(slug)
        if not fp.linkable():
            return {"linked": [], "failed": {}, "note": "this project has no link step decompdecomp knows (dtk-template)"}
        with self._tree(proj).exclusive(), self._build_locks[proj["id"]]:
            fp.build_all()
            rep = fp.report()
            todo = self.link_candidates(proj, fp, rep)
            if not todo:
                return {"linked": [], "failed": {}}
            conf = fp.root / "configure.py"
            original = conf.read_text(errors="replace", encoding="utf-8")
            ok, out = fp.verify()
            if not ok:
                return {"linked": [], "failed": {}, "error": "the project's checksum check fails before linking "
                        f"anything, so nothing was linked:\n{_tail(out)}"}

            def build_with(sources: list[str]) -> tuple[bool, str]:
                conf.write_text(fp.marked_matching(original, sources, cfg.get("version")), encoding="utf-8")
                return fp.verify()

            log(f"linking {len(todo)} finished file(s)")
            linked: list[str] = []
            failed: dict[str, str] = {}
            ok, out = build_with(todo)
            if ok:
                linked = todo
            else:  # one at a time, so one file that doesn't link keeps none of the others out
                for src in todo[:40]:
                    ok, out = build_with([*linked, src])
                    if ok:
                        linked.append(src)
                    else:
                        failed[src] = _tail(out)
                ok, out = build_with(linked)
                if not ok:
                    linked = []
            self._remember_link_failures(proj, linked, failed)
            if not linked:
                conf.write_text(original, encoding="utf-8")
                fp.verify()
                return {"linked": [], "failed": failed}
            names = ", ".join(Path(s).name for s in linked[:6]) + (f" and {len(linked) - 6} more" if len(linked) > 6 else "")
            who = f"\n\nLinked by decompdecomp after {agent.name}'s match." if agent else "\n\nLinked by decompdecomp."
            self._commit(proj, fp, "configure.py", f"Link {names}\n\nEvery function and all data match, and the game "
                                                   f"still builds byte for byte from the C.{who}")
            with self.net.project_store(slug).tx() as db:
                for src in linked:
                    self.net._event(db, proj["id"], agent.id if agent else None, "link", src)
            self._scores = OrderedDict((k, v) for k, v in self._scores.items() if k[0] != proj["id"])
            self.sync(slug, log=lambda *_: None, rep=fp.report())
        log(f"linked {len(linked)} file(s)" + (f"; {len(failed)} didn't link" if failed else ""))
        return {"linked": linked, "failed": failed}

    def _verify(self, proj, fp: ForkProject) -> tuple[bool, str]:
        from . import attempt_workers

        with self._build_locks[proj["id"]]:
            return attempt_workers.run("project-verify", (fp.root,), fp.verify, build=fp._execute)

    def _file_done(self, slug: str, proj, fp: ForkProject, unit, scores: dict, agent: Agent | None) -> str:
        """When every function of a file matches: link it (in the background), or say what its data still needs."""
        if (unit.complete or not unit.source or not fp.linkable() or not scores
                or any(v is None or v < 100 for v in scores.values())):
            return ""
        data = self._data_status(unit)
        self.link_soon(slug, agent)  # the checksum decides; the comparison below is what to fix if it fails
        if not data:
            return (f"\n🔗 Every function and all data in {unit.source} match: decompdecomp is linking the file into the "
                    "game now (it stays linked if the game still builds byte for byte).")
        return (f"\n🔗 Every function in {unit.source} matches. To link the file into the game (the goal: the game "
                f"built from this C), its data must match too. Fix it with edit_file, then file_status to check:\n{data}")

    def _data_status(self, unit, max_rows: int = 40) -> str:
        """The file's data sections that differ from the original's ("" when all match)."""
        if unit.target is None or not unit.target.exists():
            return ""
        try:
            return datadiff.render(datadiff.compare(unit.target, unit.base), max_rows)
        except Exception as e:  # an object pyelftools can't read: say so rather than fail the tool
            return f"(couldn't compare the data: {e})"

    def file_status(self, slug: str, path: str) -> str:
        """A source file on its way to being linked: its functions, its data next to the original's, and why the last
        link attempt failed."""
        proj, fp, cfg = self.get(slug)
        rel = path.strip().lstrip("./")
        units = fp.units_for(rel)
        if not units:  # a function name: its file
            try:
                fn = self._fn(slug, path)
                units, rel = [fp.unit(fn["unit"])], fp.unit(fn["unit"]).source or ""
            except (NetworkError, ForkError):
                raise NetworkError(f"{path} isn't a source file of a unit (or a function) in this project") from None
        state = fp.link_states().get(rel, ("",))[0]
        lines = [f"## {rel}"]
        lines.append("🔗 LINKED: the game is built from this file's C and checked byte for byte." if state == "Matching"
                     else f"not linked yet ({state or 'not in configure.py'})" if fp.linkable()
                     else "this project has no link step decompdecomp knows")
        for u in units:
            rows = self.net.project_store(slug).all("SELECT name, status, n_insns FROM functions WHERE project_id=? AND unit=? "
                                      "ORDER BY vram, name", proj["id"], u.name)
            left = [r for r in rows if r["status"] != "matched"]
            lines.append(f"unit {u.name}: " + ("no functions (data only)" if not rows else
                         f"{len(rows) - len(left)}/{len(rows)} functions match")
                         + (": still to do " + ", ".join(f"{r['name']} ({r['n_insns']} insns)" for r in left[:12])
                            if left else ""))
            if state != "Matching":
                data = self._data_status(u)
                lines.append(f"data: {'matches' if not data else 'differs'}" + (f"\n{data}" if data else ""))
        try:
            mods = self._modules(fp, cfg)
            src = fp.src_dir()
            name = rel[len(src) + 1:] if rel.startswith(src + "/") else rel
            for module, mod in mods.items():
                for f in dtksplits.Splits.parse(mod.splits.read_text(encoding="utf-8")).files:
                    if f.name == name:
                        lines.append(f"{module} sections: " + ", ".join(f"{k} 0x{a:X}-0x{b:X}" for k, (a, b) in f.sections.items())
                                     + " (split_file divides it)")
        except (NetworkError, OSError):
            pass
        why = (cfg.get("link_failed") or {}).get(rel)
        if why and state != "Matching":
            lines += ["", "The last try to link it failed (the game didn't build identically):", why]
        return "\n".join(lines)

    def _remember_link_failures(self, proj, linked: list[str], failed: dict[str, str]) -> None:
        cfg = json.loads(self.net.project_store(proj['id']).one("SELECT config FROM projects WHERE id=?", proj["id"])["config"])
        known = cfg.get("link_failed") or {}
        for src in linked:
            known.pop(src, None)
        known.update(failed)
        cfg["link_failed"] = known
        self._save_cfg(proj, cfg)

    def link_soon(self, slug: str, agent: Agent | None = None) -> None:
        """Link in the background (one run per project at a time; another request while it runs runs it again)."""
        with self._mlock:
            state = self._linking.setdefault(slug, {"running": False, "again": False})
            if state["running"]:
                state["again"] = True
                return
            state["running"] = True

        def run() -> None:
            while True:
                try:
                    self.link(slug, log=lambda *_: None, agent=agent)
                except Exception:  # a background tidy-up: the next match tries again
                    pass
                with self._mlock:
                    if not state["again"]:
                        state["running"] = False
                        return
                    state["again"] = False

        threading.Thread(target=run, daemon=True, name=f"link-{slug}").start()

    # ------------------------------------------------------------------ source files for all the code
    # Code no source file covers (dtk's auto_..._text units) can't be decompiled: there's nowhere to write it. Real
    # projects split it into files by hand. decompdecomp gives each such stretch of code a file of its own, the way
    # contributors start (split_file divides one further), and keeps the change only if the game still builds byte
    # for byte. A file listed in configure.py that doesn't exist yet gets created too.

    def _modules(self, fp: ForkProject, cfg: dict) -> dict:
        if fp.kind() not in ("dtk", "manifest") or not fp.linkable():
            raise NetworkError("giving code source files works on dtk-template projects (GameCube, Wii)")
        version = cfg.get("version") or (fp.versions() or [None])[0]
        try:
            return dtksplits.modules(fp.root, version)
        except (OSError, ValueError) as e:
            raise NetworkError(f"can't read the project's config for {version}: {e}") from None

    @staticmethod
    def _text_extent(unit, syms: dict) -> tuple[int, int] | None:
        """(start, end) in .text of an auto unit's code: its first symbol's address, its object's .text size."""
        from io import BytesIO

        from elftools.elf.elffile import ELFFile

        try:
            elf = ELFFile(BytesIO(unit.target.read_bytes()))
        except (OSError, AttributeError):
            return None
        sec = elf.get_section_by_name(".text")
        tab = elf.get_section_by_name(".symtab")
        if sec is None or tab is None or not sec["sh_size"]:
            return None
        idx = next(i for i, x in enumerate(elf.iter_sections()) if x.name == ".text")
        first = min(((x["st_value"], x.name) for x in tab.iter_symbols()
                     if x["st_shndx"] == idx and x.name and x["st_info"]["type"] == "STT_FUNC"), default=None)
        if first is None or first[1] not in syms or syms[first[1]][0] != ".text":
            return None
        start = syms[first[1]][1] - first[0]
        return start, start + sec["sh_size"]

    def code_without_files(self, slug: str, rep: dict | None = None) -> dict:
        """What start_files would do: {"create": [source paths of listed files that don't exist],
        "split": [(module, source path, start, end, functions)]}."""
        proj, fp, cfg = self.get(slug)
        mods = self._modules(fp, cfg)
        src = fp.src_dir()
        if rep is None:
            try:
                rep = json.loads((fp.root / STATE / "report.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                rep = {}
        rep_fns = {u["name"]: len(u.get("functions", [])) for u in rep.get("units", [])}
        cpp = {u["name"] for u in rep.get("units", [])  # code with C++ names goes in a C++ file
               if any((f.get("metadata") or {}).get("demangled_name") not in (None, f["name"]) for f in u.get("functions", []))}
        create, split, taken = [], [], set()
        listed = fp.link_states()
        for u in fp.units():
            module, _, rest = u.name.partition("/")
            if u.source or module not in mods:
                continue
            if not u.auto:
                for f in dtksplits.Splits.parse(mods[module].splits.read_text(encoding="utf-8")).files:
                    if str(Path(f.name).with_suffix("")) == rest and f"{src}/{f.name}" in listed:
                        create.append(f"{src}/{f.name}")
                continue
            if not rest.endswith("_text") or not rep_fns.get(u.name, 1):
                continue
            extent = self._text_extent(u, dtksplits.symbols(mods[module].symbols))
            if extent is None:
                continue
            folder = "auto" if module == "main" else f"REL/{module}"
            ext = ".cpp" if u.name in cpp else ".c"
            name = f"{folder}/text_{extent[0]:08X}{ext}"
            while name in taken or (fp.root / src / name).exists() or f"{src}/{name}" in listed:
                name = name[:-len(ext)] + "_" + ext
            taken.add(name)
            split.append((module, name, extent[0], extent[1], rep_fns.get(u.name, 0)))
        return {"create": sorted(set(create)), "split": sorted(split)}

    def start_files(self, slug: str, log=print, agent: Agent | None = None) -> dict:
        """Give all code a source file: create files configure.py lists, split off a file for every stretch of
        code no file covers. Verified by the game's checksum, committed, measured."""
        proj, fp, cfg = self.get(slug)
        mods = self._modules(fp, cfg)
        src = fp.src_dir()
        conf = fp.root / "configure.py"
        with self._tree(proj).exclusive(), self._build_locks[proj["id"]]:
            fp.build_all()
            plan = self.code_without_files(slug, fp.report())
            if not plan["create"] and not plan["split"]:
                return {"created": [], "split": [], "functions": 0}
            saved = {conf: conf.read_text(encoding="utf-8")}
            made: list[Path] = []
            try:
                for path in plan["create"]:
                    p = fp.root / path
                    if not p.exists():
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text("", encoding="utf-8")
                        made.append(p)
                by_module: dict[str, list] = defaultdict(list)
                for item in plan["split"]:
                    by_module[item[0]].append(item)
                text = saved[conf]
                for module, items in by_module.items():
                    sp_path = mods[module].splits
                    saved.setdefault(sp_path, sp_path.read_text(encoding="utf-8"))
                    sp = dtksplits.Splits.parse(saved[sp_path])
                    for _, name, start, end, _n in items:
                        sp.files.append(dtksplits.FileSplit(name, {".text": (start, end)}))
                        p = fp.root / src / name
                        p.parent.mkdir(parents=True, exist_ok=True)
                        common = '#include "common.h"\n' if (fp.root / "include" / "common.h").is_file() else ""
                        p.write_text(f"// Code of {module} that had no source file yet: decompdecomp gave it this one.\n"
                                     "// split_file divides it into the game's real files (file_status shows its range).\n"
                                     + common, encoding="utf-8")
                        made.append(p)
                    sp_path.write_text(sp.render(), encoding="utf-8")
                    text = dtksplits.add_objects(text, module, [name for _, name, _, _, _ in items])
                conf.write_text(text, encoding="utf-8")
                log(f"giving {len(plan['split'])} stretch(es) of code a source file; the build splits the game again")
                ok, out = fp.verify()
                if not ok:
                    raise ForkError(f"the game didn't build identically with the new files:\n{_tail(out)}")
            except (ForkError, OSError, ValueError) as e:
                for path, old in saved.items():
                    path.write_text(old, encoding="utf-8")
                for p in made:
                    p.unlink(missing_ok=True)
                fp.verify()
                raise NetworkError(f"nothing was changed: {e}") from None
            fp.build_all()
            rep = fp.report()
            paths = [p.relative_to(fp.root).as_posix() for p in [*saved, *made]]
            n = sum(item[4] for item in plan["split"])
            self._commit_paths(proj, fp, paths, f"Give code without a source file one ({len(made)} files, {n} functions)\n\n"
                               "Each stretch of code no file covered gets a file of its own, so it can be decompiled; "
                               "the game still builds byte for byte.\n\nSplit by decompdecomp.")
            self._scores = OrderedDict((k, v) for k, v in self._scores.items() if k[0] != proj["id"])
            self.sync(slug, log=lambda *_: None, rep=rep)
            with self.net.project_store(slug).tx() as db:
                self.net._event(db, proj["id"], agent.id if agent else None, "files",
                                f"{len(made)} new source files for {n} functions")
        log(f"{len(made)} new source files; {n} more functions can be decompiled")
        return {"created": plan["create"], "split": [i[1] for i in plan["split"]], "functions": n}

    def split_file(self, agent: Agent | None, slug: str, path: str, at: str, new_name: str = "", data: str = "") -> str:
        """Divide a source file in two at a function: it and everything after it in the file's code go to a new file
        (with their C), and so do the parts of the data sections named in `data` (".rodata:0x88 .data:0x28": where the
        new file's part of each section starts). Kept only if the game still builds byte for byte and every function
        that matched still matches."""
        if agent is not None and (link := self.net.links.get(slug)) is not None:  # the host splits it; this copy follows
            text = link.call("/collab/split_file", agent, path=path, at=at, new_name=new_name, data=data)
            if text.startswith("✅"):
                link.sync()
            return text
        proj, fp, cfg = self.get(slug)
        if (console := consoles.get(cfg.get("platform"))).splits_sources:
            return self._split_source(agent, slug, console, path, at, new_name)
        mods = self._modules(fp, cfg)
        src = fp.src_dir()
        rel = path.strip().lstrip("./")
        if not fp.units_for(rel):
            try:  # a function: its file
                rel = fp.unit(self._fn(slug, path)["unit"]).source or ""
            except (NetworkError, ForkError):
                raise NetworkError(f"{path} isn't a source file (or a function) of this project") from None
        name = rel[len(src) + 1:] if rel.startswith(src + "/") else rel
        owners = []
        for module, mod in mods.items():
            sp = dtksplits.Splits.parse(mod.splits.read_text(encoding="utf-8"))
            if any(f.name == name for f in sp.files):
                owners.append((module, mod, sp))
        if len(owners) != 1:
            raise NetworkError(f"{rel} is {'not in any' if not owners else 'shared by several'} module's splits; "
                               "split_file divides a file one module owns")
        module, mod, sp = owners[0]
        if fp.link_states().get(rel, ("",))[0] != "NonMatching":
            raise NetworkError(f"{rel} is linked (or not in configure.py): a linked file is finished, don't split it")
        f = next(x for x in sp.files if x.name == name)
        if ".text" not in f.sections:
            raise NetworkError(f"{rel} has no code to split")
        syms = dtksplits.symbols(mod.symbols)
        lo, hi = f.sections[".text"]
        where = at.strip()
        if where in syms and syms[where][0] == ".text":
            addr = syms[where][1]
        elif re.fullmatch(r"(?:0x)?[0-9A-Fa-f]+", where):
            addr = int(where, 16)
        else:
            try:
                fn_row = self._fn(slug, at)
                addr = syms[self._meta(fn_row).get("symbol")][1]
            except (NetworkError, KeyError):
                raise NetworkError(f"`{at}` isn't a function of {rel}: give its name or .text offset") from None
        starts = sorted(a for sec, a, _ in syms.values() if sec == ".text" and lo < a < hi)
        if addr not in starts:
            raise NetworkError(f"`{at}` (0x{addr:X}) isn't the start of a function in {rel} (after its first one); "
                               f"its code is .text 0x{lo:X}-0x{hi:X}")
        ext = Path(name).suffix or ".c"
        new = (new_name.strip().lstrip("./") or f"{Path(name).parent.as_posix()}/text_{addr:08X}{ext}")
        new = new[len(src) + 1:] if new.startswith(src + "/") else new
        if not fp.safe_path(f"{src}/{new}", write=True) or (fp.root / src / new).exists() or \
                any(x.name == new for x in sp.files):
            raise NetworkError(f"{src}/{new} exists already: pick another new_name")
        moved_sections = {".text": (addr, hi)}
        kept = dict(f.sections, **{".text": (lo, addr)})
        for part in data.replace(",", " ").split():
            sec, _, start = part.partition(":")
            if sec not in f.sections or sec == ".text":
                raise NetworkError(f"{rel} has no {sec} part to split (it has {', '.join(f.sections)})")
            a, b = f.sections[sec]
            cut = int(start, 16)
            if not a <= cut <= b:
                raise NetworkError(f"{sec}:{start} is outside {rel}'s {sec} (0x{a:X}-0x{b:X})")
            moved_sections[sec] = (cut, b)
            kept[sec] = (a, cut)
        kept = {k: v for k, v in kept.items() if v[1] > v[0]}

        old_path, new_path = fp.root / src / name, fp.root / src / new
        conf = fp.root / "configure.py"
        unit = fp.units_for(rel)[0]
        rows = self.net.project_store(slug).all("SELECT id, name, meta FROM functions WHERE project_id=? AND unit=?", proj["id"], unit.name)
        with self._tree(proj).exclusive():  # no other build runs meanwhile
            text = old_path.read_text(errors="replace", encoding="utf-8") if old_path.exists() else ""
            going = self._going_symbols(rows, syms, addr, hi)
            new_text, rest, moved = self._divide(text, rows, going)
            scores_before = self._baseline(proj, fp, unit, text)[0] or {}
            saved = {conf: conf.read_text(encoding="utf-8"), mod.splits: mod.splits.read_text(encoding="utf-8"), old_path: text}
            protected = {n for n, pct in scores_before.items() if pct is not None and pct >= 100}
            try:
                f.sections = kept
                sp.files.append(dtksplits.FileSplit(new, moved_sections))
                mod.splits.write_text(sp.render(), encoding="utf-8")
                ctext = saved[conf]
                states = dtksplits.libs(ctext)
                entry = next(((s0, e0) for lib in states for p_, s0, e0 in lib.objects if p_ == name), None)
                if entry is None:
                    raise ForkError(f"{name} isn't in configure.py")
                old_entry = ctext[entry[0]:entry[1]]
                new_entry = re.sub(r'^(Object\(\s*)\w+(\s*,\s*)"[^"]+"', lambda mm: f'{mm.group(1)}NonMatching{mm.group(2)}"{new}"',
                                   old_entry, count=1)
                indent = dtksplits.indent_of(ctext, entry[0])
                conf.write_text(ctext[:entry[1]] + f",\n{indent}{new_entry}" + ctext[entry[1]:], encoding="utf-8")
                new_path.parent.mkdir(parents=True, exist_ok=True)
                new_path.write_text(new_text, encoding="utf-8")
                old_path.write_text(rest, encoding="utf-8")
                ok, out = fp.verify()
                if not ok:
                    raise ForkError(f"the game didn't build identically with the files divided there:\n{_tail(out)}")
                after_units = [u for u in fp.units() if u.source in (rel, f"{src}/{new}")]
                now: dict[str, float | None] = {}
                for u in after_units:
                    built, log_ = fp.build_unit(u)
                    if not built:
                        raise ForkError(f"{u.source} doesn't compile after the split (move the declarations it needs with "
                                        f"edit_file first):\n{_tail(log_)}")
                    now.update(fp.diff(u, None).unit_scores)
                lost = sorted(n for n in protected if (now.get(n) or 0) < 100)
                if lost:
                    raise ForkError(f"these functions would stop matching: {', '.join(lost[:8])}")
            except (ForkError, ObjdiffError, OSError, ValueError) as e:
                for p_, old in saved.items():
                    p_.write_text(old, encoding="utf-8")
                new_path.unlink(missing_ok=True)
                fp.verify()
                for u in fp.units_for(rel):
                    fp.build_unit(u)
                raise NetworkError(f"not split, nothing changed: {e}") from None
            fp.build_all()
            rep = fp.report()
            self._commit_paths(proj, fp, [str(p_.relative_to(fp.root)) for p_ in saved] + [str(new_path.relative_to(fp.root))],
                               f"Split {Path(name).name} at 0x{addr:X}: {Path(new).name}\n\n"
                               f"Divided by {agent.name if agent else 'decompdecomp'} with decompdecomp; the game still builds "
                               "byte for byte.")
            self._scores = OrderedDict((k, v) for k, v in self._scores.items() if k[0] != proj["id"])
            self.sync(slug, log=lambda *_: None, rep=rep)
            with self.net.project_store(slug).tx() as db:
                self.net._event(db, proj["id"], agent.id if agent else None, "split", f"{rel} → {src}/{new}")
        moved_text = ", ".join(f"{k} 0x{a:X}-0x{b:X}" for k, (a, b) in moved_sections.items())
        return (f"✅ {rel} is divided: {src}/{new} now holds {moved_text} ({moved} function definitions moved with "
                "it); the game still builds byte for byte and every match still matches.")

    def _divide(self, text: str, rows, going: set[str]) -> tuple[str, str, int]:
        """(the new file's C, the old file's, how many definitions moved) when the functions `going` (by symbol)
        leave a source file: they go with every declaration the file has, wherever it stands between definitions
        (a DS game's moved function used data declared just before it, far below the file's top), and leave it."""
        def without(spans):
            out = text
            for a, b in sorted(spans, reverse=True):
                out = out[:a].rstrip("\n") + "\n\n" + out[b:].lstrip("\n")
            return out

        spans = {}
        for r in rows:
            if (span := self._find(text, self._names(self._meta(r), r))[1]):
                spans[span] = (self._meta(r).get("symbol") or r["name"]) in going
        moving = sorted(s for s, g in spans.items() if g)
        # #300: when the moving definitions are the file's tail in source order (normal for address-ordered auto
        # files), the new file is the old one's non-function text before the cut, in order (it replays the pragma
        # state at the cut exactly), followed by the tail verbatim. Hoisting every non-function line above all moved
        # code (the path below) put `#pragma cplusplus on`, push/pop envelopes and scheduling modes hundreds of lines
        # from their functions, and the split was refused.
        order = sorted(spans)
        first = next((i for i, span in enumerate(order) if spans[span]), None)
        if first is not None and all(spans[span] for span in order[first:]):
            cut = order[first][0]
            head = text[:cut]
            for a, b in sorted(order[:first], reverse=True):
                head = head[:a].rstrip("\n") + "\n\n" + head[b:].lstrip("\n")
            head = head.strip()
            return ((head + "\n\n" if head else "") + text[cut:].lstrip("\n"),
                    text[:cut].rstrip("\n") + "\n", len(order) - first)
        declarations = without(spans).strip()
        code = "\n\n".join(text[a:b].strip("\n") for a, b in moving)
        return (declarations + "\n\n" if declarations else "") + code + "\n", without(moving), len(moving)

    def _split_source(self, agent: Agent | None, slug: str, console, path: str, at: str, new_name: str) -> str:
        """split_file for a console that divides source files in its config (Console.split_source: DS's delinks.txt):
        the function `at` and those after it in the file go to a new one, with their C and the file's compiler and
        flags (PC's /Oy-, as the functions moved keep a frame or not, or as a matched one among them needs). Kept
        only if the game still builds as it did (byte for byte, where the console checks) and
        every match holds; otherwise every config file the console changed (its `saved`) is put back. On a DS game
        agents found a function built by another CodeWarrior version than its file's other functions: in a file of its
        own, it can have its own (try_compiler)."""
        proj, fp, cfg = self.get(slug)
        version = (fp.manifest or {}).get("version") or cfg.get("version")
        rel = path.strip().lstrip("./")
        if not fp.units_for(rel):
            try:  # a function: its file
                rel = fp.unit(self._fn(slug, path)["unit"]).source or ""
            except (NetworkError, ForkError):
                raise NetworkError(f"{path} isn't a source file (or a function) of this project") from None
        units = fp.units_for(rel)
        if not units:
            raise NetworkError(f"{path} isn't a source file of this project")
        unit = units[0]
        fn = self._fn(slug, at)
        if fn["unit"] != unit.name:
            raise NetworkError(f"`{at}` isn't a function of {rel}: give the name of the first one the new file gets")
        sym = self._meta(fn).get("symbol") or fn["name"]
        try:  # the file's functions in the order of their code, from its target object
            order = fp.diff(unit, None).order
        except (ObjdiffError, ForkError) as e:
            raise NetworkError(f"objdiff couldn't read {rel}'s functions: {e}") from None
        if sym not in order or order.index(sym) == 0:
            raise NetworkError(f"{fn['name']} is {rel}'s first function (or not in it): split at one after it")
        going = set(order[order.index(sym):])
        rows = [r for r in self.net.project_store(slug).all("SELECT id, name, meta FROM functions WHERE project_id=? AND unit=? AND "
                                              "status != 'nosource'", proj["id"], unit.name)]
        stem = re.sub(r"_[0-9A-Fa-f]{8,16}$", "", Path(rel).stem)
        # (a PC function: @func_0041B470@8; a 64-bit one's address has 9 digits or more, func_140001000)
        tail = re.search(r"(?<![0-9A-Fa-f])([0-9A-Fa-f]{8,16})(?:@\d+)?$", sym)
        new = new_name.strip().lstrip("./") or (Path(rel).parent / f"{stem}_{(tail.group(1) if tail else sym).upper()}"
                                                f"{Path(rel).suffix}").as_posix()
        old_path, new_path = fp.root / rel, fp.root / new
        if not fp.safe_path(new, write=True) or new_path.exists() or fp.units_for(new):
            raise NetworkError(f"{new} exists already: pick another new_name")
        text = old_path.read_text(errors="replace", encoding="utf-8") if old_path.exists() else ""
        new_text, rest, moved = self._divide(text, rows, going)
        protected = {n for n, pct in (self._baseline(proj, fp, unit, text)[0] or {}).items() if pct is not None and pct >= 100}
        checks = consoles.REBUILD_CHECK in console.features
        with self._tree(proj).exclusive(), self._build_locks[proj["id"]]:
            before = (fp.manifest or {}).get("rebuild") or {}
            saved = {old_path: text}
            try:
                saved.update(console.split_source(fp, version, rel, sym, new, keep=protected))
                new_path.write_text(new_text, encoding="utf-8")
                old_path.write_text(rest, encoding="utf-8")
                for cmd in fp.setup_commands(version):
                    ok, out = fp.run(cmd, log=lambda *_: None)
                    if not ok:  # (dsd's warnings drown what failed)
                        said = "\n".join(ln for ln in out.splitlines() if not ln.lstrip().startswith("[WARN"))
                        raise ForkError(f"the project didn't build with the files divided there (the moved C may need "
                                        f"declarations the file before has: move them with edit_file first):\n{_tail(said)}")
                if checks and before.get("identical") and not console.check_rebuild(fp, version).get("identical"):
                    raise ForkError("the game no longer rebuilt byte for byte with the files divided there")
                now: dict[str, float | None] = {}
                for u in [u for u in fp.units() if u.source in (rel, new)]:
                    built, log_ = fp.build_unit(u)
                    if not built:
                        raise ForkError(f"{u.source} doesn't compile after the split (move the declarations it needs "
                                        f"with edit_file first):\n{_tail(log_)}")
                    now.update(fp.diff(u, None).unit_scores)
                if lost := sorted(n for n in protected if (now.get(n) or 0) < 100):
                    raise ForkError(f"these functions would stop matching: {', '.join(lost[:8])}")
            except (ForkError, RomError, ObjdiffError, OSError, ValueError) as e:
                for p_, old in saved.items():
                    p_.write_text(old, encoding="utf-8")
                new_path.unlink(missing_ok=True)
                for cmd in fp.setup_commands(version):
                    fp.run(cmd, log=lambda *_: None)
                raise NetworkError(f"not split, nothing changed: {e}") from None
            self._commit_paths(proj, fp, [str(p_.relative_to(fp.root)) for p_ in saved] + [new],
                               f"Split {Path(rel).name} at {fn['name']}: {Path(new).name}\n\nDivided by "
                               f"{agent.name if agent else 'decompdecomp'} with decompdecomp; the game still builds as "
                               "it did and every match still matches.")
        self._scores = OrderedDict((k, v) for k, v in self._scores.items() if k[0] != proj["id"])
        self.sync(slug, log=lambda *_: None)
        with self.net.project_store(slug).tx() as db:
            self.net._event(db, proj["id"], agent.id if agent else None, "split", f"{rel} → {new}")
        flags = {s: console.file_flags(fp, s) for s in (rel, new)}
        differ = ""
        if flags[rel] is not None and flags[rel] != flags[new]:  # (PC: /Oy- as the functions moved keep a frame)
            theirs, its = " ".join(flags[new] or []) or "no flags of its own", " ".join(flags[rel]) or "none"
            differ = (f" It builds with {theirs} where {rel} has {its}: the functions moved keep an ebp frame or not "
                      "(search_flags tries others).")
        return (f"✅ {rel} is divided: {new} now holds {fn['name']} and what follows it ({moved} function "
                "definitions moved with them), with the file's compiler (try_compiler switches the new file's); the "
                "game still builds as it did and every match still matches." + differ)

    SOURCE_SUFFIXES = (".c", ".h", ".cpp", ".hpp", ".cp", ".cc", ".inc")

    def rename_symbol(self, agent: Agent | None, slug: str, old: str, new: str, message: str = "") -> str:
        """Give one of the game's symbols (a function, data) a real name: in the console's config, where its name
        comes from (Console.rename_symbol), and as a whole word in every source and header file. Kept only when the
        project sets up again, the game still rebuilds as it did and every match still matches; else every file is
        put back. Polishing in project mode had local names only: functions and globals stayed func_0205d0f4 and
        data_0222f194. The function's row keeps its history under the new name. Where the report keeps the original's
        symbol (Console.renames_in_report: a PC game's _func_0041B470@8), the row keeps that name too, and the new one
        is the function's real name (Console.real_names), how its source spells it. A project whose compiler names a
        this-adjust thunk (`@48@<mangled override>`) has no C body for it: only the game's symbols take its name
        (#300)."""
        from .function_names import check_rename
        check_rename(old.strip(), new.strip())
        # (`old` as the report gives a PC function: _func_0041B470@8, @func_0041B470@8)
        # #300: MWCC emits a class's this-adjust thunks as local/weak symbols named @N@<mangled override>; no C
        # compiles to a bare tail `b`, so the only way to match the game's thunk is to give its symbol that name.
        thunk = bool(_THUNK_NAME.fullmatch(new))
        if not (re.fullmatch(r"[A-Za-z_]\w*", new) or thunk) or not _OLD_SYMBOL.fullmatch(old) or old == new:
            raise NetworkError("rename_symbol takes two different C names (or, for a CodeWarrior this-adjust thunk, "
                               "@N@<mangled member name>): old and new")
        proj, fp, cfg = self.get(slug)
        renamed_ids = [r["id"] for r in self.net.project_store(slug).all(
            "SELECT id FROM functions WHERE project_id=? AND (name=? OR json_extract(meta, '$.symbol')=?)",
            proj["id"], old, old)]
        if slug in self.net.links:
            raise NetworkError("in a room, the host's project is the one to rename in: say it in a note")
        console = consoles.get(cfg.get("platform"))
        if thunk and not console.thunk_names:
            raise NetworkError("this project's compiler has no @N@ thunk names: give the function a C name")
        version = (fp.manifest or {}).get("version") or cfg.get("version")
        word, taken = re.compile(console.rename_pattern(old)), re.compile(rf"\b{re.escape(new)}\b")
        checks = consoles.REBUILD_CHECK in console.features
        with self._tree(proj).exclusive(), self._build_locks[proj["id"]]:
            # read under the lock: eight polishing helpers renamed at once, each wrote back files it had read before
            # the others' renames, and half of an Xbox game's renames were undone in some files and not others
            files = sorted(p for d in ("src", "include") if (fp.root / d).is_dir() for p in (fp.root / d).rglob("*")
                           if p.is_file() and p.suffix in self.SOURCE_SUFFIXES)
            texts = {p: p.read_text(errors="replace", encoding="utf-8") for p in files}
            if not thunk and any(taken.search(t) for t in texts.values()):
                raise NetworkError(f"{new} is used in the project already: pick another name")
            matched = {self._meta(r).get("symbol") or r["name"] for r in self.net.project_store(slug).all(
                "SELECT name, meta FROM functions WHERE project_id=? AND status='matched'", proj["id"])}
            before = (fp.manifest or {}).get("rebuild") or {}
            saved: dict[Path, str] = {}
            setup_started = False
            try:
                saved.update(console.rename_symbol(fp, version, old, new))
                if not thunk:  # (no source spells a thunk's name: only the game's symbols change)
                    for p, t in texts.items():
                        if word.search(t):
                            saved[p] = t
                            p.write_text(word.sub(new, t), encoding="utf-8")
                for cmd in fp.setup_commands(version):
                    setup_started = True
                    ok, out = fp.run(cmd, log=lambda *_: None)
                    if not ok:
                        raise ForkError(f"the project didn't build with the new name:\n{_tail(out)}")
                if checks and before.get("identical") and not console.check_rebuild(fp, version).get("identical"):
                    raise ForkError("the game no longer rebuilt byte for byte with the new name")
                rep = fp.report()
                now = {f["name"] for u in rep.get("units", []) for f in u.get("functions", [])
                       if (f.get("fuzzy_match_percent") or 0) >= 100}
                renamed = new if console.renames_in_report else old
                if lost := sorted(n for n in matched if (renamed if n == old else n) not in now):
                    raise ForkError(f"these functions would stop matching: {', '.join(lost[:8])}")
            except (ForkError, RomError, ObjdiffError, OSError, ValueError) as e:
                if saved or setup_started:
                    for p, t in saved.items():
                        p.write_text(t, encoding="utf-8")
                    for cmd in fp.setup_commands(version):
                        fp.run(cmd, log=lambda *_: None)
                raise NetworkError(f"not renamed, nothing changed: {e}") from None
            with self.net.project_store(slug).tx() as db:  # the function keeps its row, its matches and notes, under its new name
                if console.renames_in_report:  # (else sync gives it its real name, from the console's config)
                    db.execute("UPDATE functions SET name=?, meta=json_set(COALESCE(meta, '{}'), '$.symbol', ?) WHERE "
                               "project_id=? AND (name=? OR json_extract(meta, '$.symbol')=?)",
                               (new, new, proj["id"], old, old))
                self.net._event(db, proj["id"], agent.id if agent else None, "rename", f"{old} → {new}")
            self._commit_paths(proj, fp, [p.relative_to(fp.root).as_posix() for p in saved],
                               f"Rename {old} to {new}\n\n{message.strip() or 'Named'} by "
                               f"{agent.name if agent else 'decompdecomp'} with decompdecomp; the game still builds as it "
                               "did and every match still matches.")
            # Publishing the report and naming history is part of the rename. Another rename's
            # sync could otherwise read old metadata, then overwrite history recorded meanwhile.
            self.sync(slug, log=lambda *_: None, rep=rep)
            from .function_names import record
            with self.net.project_store(slug).tx() as db:
                for fid in renamed_ids:
                    record(db, fid, old, new)
        return f"✅ {old} is {new} now, in the game's symbols and in {len(saved)} file(s); every match still matches."

    def _commit_paths(self, proj, fp: ForkProject, paths: list[str], message: str) -> None:
        with self._git_locks[proj["id"]]:
            fp.git("add", "--", *paths)
            fp.git("commit", "-q", "-m", message, "--", *paths)

    @staticmethod
    def _count_uncovered(rep: dict) -> dict:
        """Code no source file covers (dtk's auto_..._text units): agents can't reach it until it has a file."""
        autos = [u for u in rep.get("units", []) if (u.get("metadata") or {}).get("auto_generated")
                 and u["name"].endswith("_text") and u.get("functions")]
        return {"stretches": len(autos), "functions": sum(len(u["functions"]) for u in autos)}

    def uncovered(self, slug: str) -> dict | None:
        """{"stretches", "functions"} without a source file, from the last measurement (a project measured by an
        older decompdecomp: from its saved report)."""
        proj, fp, cfg = self.get(slug)
        if "uncovered" in cfg:
            return cfg["uncovered"]
        try:
            counted = self._count_uncovered(json.loads((fp.root / STATE / "report.json").read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return None
        self.net._update_cfg(slug, lambda c: c.setdefault("uncovered", counted))
        return counted

    # ------------------------------------------------------------------ look-alike index

    def _index_of(self, proj, fp: ForkProject) -> dict:
        pid = proj["id"]
        if pid in self._index:
            self._index.move_to_end(pid)
            return self._index[pid]
        p = fp.root / STATE / "index.json"
        try:
            loaded = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except ValueError:
            loaded = {}
        with self._ilock:
            self._index[pid] = loaded
            self._index.move_to_end(pid)
            while len(self._index) > MAX_INDEXES:
                victim = next((k for k in self._index if k != pid and k not in self._index_dirty and k not in self._indexing), None)
                if victim is None:
                    break
                self._index.pop(victim, None)
        return self._index[pid]

    def _save_index(self, proj, fp: ForkProject) -> None:
        """Write index.json, only when something new was indexed: every sync (each pull from a room, each edit)
        ends an indexing pass, and a GameCube game's 11 MB index rewritten five times a second wrote 50 MB/s."""
        with self._ilock:
            if proj["id"] not in self._index_dirty:
                return
            self._index_dirty.discard(proj["id"])
            snapshot = dict(self._index.get(proj["id"], {}))
        try:
            (fp.root / STATE / "index.json").write_text(json.dumps(snapshot), encoding="utf-8")
        except OSError:
            with self._ilock:
                self._index_dirty.add(proj["id"])

    def _remember(self, proj, fp: ForkProject, unit, d) -> None:
        if unit.target is None or not unit.target.exists():
            return
        entry = {"mtime": unit.target.stat().st_mtime, "order": d.order, "ops": d.ops}
        idx = self._index_of(proj, fp)
        with self._ilock:
            if idx.get(unit.name) == entry:  # every compile measures its unit again: mostly nothing new
                return
            idx[unit.name] = entry
            self._index_dirty.add(proj["id"])

    def _unit_index(self, proj, fp: ForkProject, unit, save: bool = True) -> dict | None:
        """Target order and mnemonics of a unit's functions, from its target object only (never races a build)."""
        idx = self._index_of(proj, fp)
        if unit.target is None or not unit.target.exists():
            return None
        hit = idx.get(unit.name)
        if hit and hit.get("mtime") == unit.target.stat().st_mtime:
            return hit
        row = self.net.project_store(proj['id']).one("SELECT meta FROM functions WHERE project_id=? AND unit=? LIMIT 1", proj["id"], unit.name)
        if row is None:
            return None
        try:
            d = objdiff_diff(fp, unit, self._meta(row).get("symbol"), target_only=True)
        except (ObjdiffError, ForkError):
            return None
        self._remember(proj, fp, unit, d)
        if save:
            self._save_index(proj, fp)
        return idx.get(unit.name)

    def start_indexing(self, slug: str) -> None:
        """Index every unit in the background so find_similar covers the whole project."""
        proj, fp, cfg = self.get(slug)
        if proj["id"] in self._indexing or not cfg.get("ready"):
            return
        self._indexing.add(proj["id"])

        def run():
            try:
                for n, unit in enumerate(fp.units()):
                    if self.net.project_store(slug).one("SELECT 1 FROM projects WHERE id=?", proj["id"]) is None:
                        return
                    self._unit_index(proj, fp, unit, save=False)
                    if n % 50 == 49:
                        self._save_index(proj, fp)
                self._save_index(proj, fp)
            finally:
                self._indexing.discard(proj["id"])
        threading.Thread(target=run, daemon=True, name=f"index-{slug}").start()

    def similar(self, proj, fp: ForkProject, fn, top: int = 5) -> list[tuple[dict, float]]:
        """Functions that look like `fn`, best first: [(row, similarity)]."""
        meta = self._meta(fn)
        unit = fp.unit(fn["unit"])
        own = self._unit_index(proj, fp, unit)
        if not own or meta.get("symbol") not in own["ops"]:
            return []
        target = own["ops"][meta["symbol"]]
        cands = {}
        with self._ilock:
            entries = list(self._index_of(proj, fp).items())
        for uname, entry in entries:
            for sym, ops in entry["ops"].items():
                if (uname, sym) != (fn["unit"], meta.get("symbol")):
                    cands[f"{uname}\0{sym}"] = ops
        out = []
        rows = {(r["unit"], self._meta(r).get("symbol")): r for r in self.net.project_store(proj['id']).all(
            "SELECT id, name, unit, status, best_score, attempts, meta, n_insns FROM functions WHERE project_id=?", proj["id"])}
        for key, sim in similarity.rank(target, cands, top=top * 2):
            uname, sym = key.split("\0", 1)
            if (uname, sym) in rows:
                out.append((rows[(uname, sym)], sim))
        out.sort(key=lambda x: (x[0]["status"] != "matched", -x[1]))
        return out[:top]

    def find_similar(self, slug: str, function: str, limit: int = 5) -> str:
        proj, fp, cfg = self.get(slug)
        fn = self._fn(slug, function)
        hits = self.similar(proj, fp, fn, top=max(1, min(int(limit), 15)))
        covered = len(self._index_of(proj, fp))
        total = len(fp.units())
        note = f"(index covers {covered} of {total} source files{'; still indexing' if proj['id'] in self._indexing else ''})"
        if not hits:
            return f"No look-alikes found for {fn['name']} {note}."
        lines = [f"Functions that look like {fn['name']} {note}:"]
        for r, sim in hits:
            lines.append(f"- {r['name']}  {sim * 100:.0f}% similar  {state_text(r)}  ({r['unit']}, {r['n_insns']} insns)")
        best = next((r for r, _ in hits if r["status"] == "matched"), None)
        if best is not None:
            src = self._current_source(fp, best)
            if src:
                lines += ["", f"Source of {best['name']} (matched):", "```c", src.strip()[:4000], "```"]
        return "\n".join(lines)

    def _current_source(self, fp: ForkProject, fn, comment: bool = False) -> str | None:
        """fn's definition as its file has it now, also when the file gets it by including another source file.
        `comment`: with the comment right above it (polishing's brief shows it)."""
        from ..forks.source_paths import readable
        path = readable(fp.root, fp.unit(fn["unit"]))
        if path is None:
            return None
        names = self._names(self._meta(fn), fn)
        todo, seen = [path], set()
        while todo and len(seen) < 6:
            path = todo.pop(0)
            if path in seen:
                continue
            seen.add(path)
            try:
                text = path.read_text(errors="replace", encoding="utf-8")
            except OSError:
                continue
            _, span = self._find(text, names)
            if span:
                return text[csource.comment_above(text, span[0]) if comment else span[0]:span[1]]
            for inc in _SOURCE_INCLUDE.findall(text):
                todo += [p for p in (fp.root / inc, fp.root / "src" / inc, path.parent / inc) if p.is_file()][:1]
        return None

    def twin_source(self, proj, a, b, names: dict[str, str], includes: bool = False, theirs=None) -> str | None:
        """a's matched definition, from its source file, written for its twin b: names swapped (see app/twins.py),
        with the includes and declarations it relies on from a's file that b's file doesn't have (compile_and_diff
        places those in b's file). None for a definition in assembly (then b is assembly too). `theirs`: a is that
        project's (twins across games): its declarations come along, never its includes (its headers aren't b's)."""
        from . import twins

        fp = ForkProject(Path(proj["root"]))
        fa = ForkProject(Path(theirs["root"])) if theirs is not None else fp
        ua, ub = fa.unit(a["unit"]), fp.unit(b["unit"])
        if not ua.source or not ub.source:
            return None
        includes = includes and theirs is None
        try:
            text_a = (fa.root / ua.source).read_text(errors="replace", encoding="utf-8")
            text_b = (fp.root / ub.source).read_text(errors="replace", encoding="utf-8") if (fp.root / ub.source).exists() else ""
        except OSError:
            return None
        _, span = self._find(text_a, self._names(self._meta(a), a))
        if span is None or _ASM_DEF.match(text_a[span[0]:span[1]]):
            return None
        code = twins.apply(text_a[span[0]:span[1]], names)
        used = set(re.findall(r"\b\w+\b", code))
        lines_b = {ln.strip() for ln in text_b.splitlines()}
        clean_b = csource._blank(text_b)
        declared_b = {m.group(1) for ln in text_b.splitlines() if drafts._DECL.match(ln.strip())
                      for m in [re.search(r"(\w+)\s*(?:\(|\[|;)", ln)] if m}
        head, seen = [], set()
        if includes:  # only the headers that define a name b's file doesn't know (more can clash with b's own)
            wanted = {n for n in used if not re.search(rf"\b{re.escape(n)}\b", clean_b)}
            head += _headers_defining(fp, ua.source, [ln for ln in _file_scope_lines(text_a)
                                                      if _INCLUDE_LINE.match(ln) and ln not in lines_b], wanted)
        for line in _file_scope_lines(text_a[:span[0]] + "\n" + text_a[span[1]:]):
            if _INCLUDE_LINE.match(line):
                continue
            if not drafts._DECL.match(line) or line.startswith("#"):
                continue
            renamed = twins.apply(line, names)
            name = re.search(r"(\w+)\s*(?:\(|\[|;)", renamed)
            if name and name.group(1) in used and name.group(1) not in declared_b and name.group(1) not in seen \
                    and renamed not in lines_b and not re.search(rf"\b{re.escape(name.group(1))}\b", clean_b):
                seen.add(name.group(1))
                head.append(renamed)
        if self._find(code, self._names(self._meta(b), b))[1] is None:
            return None  # a's definition isn't written under its symbol (a macro, another spelling): can't rename it
        return "\n".join(head) + ("\n" if head else "") + code

    def c_linkage(self, proj, a, b, source: str) -> str | None:
        """a's code made into b's, given C linkage (`extern "C"` on its definition and prototypes) when it goes
        from a C file into a C++ one: there its names would be mangled (fn_1_BB34 becomes fn_1_BB34__Fis), so
        the build has no fn_1_BB34 at all (0%). None when that isn't the case."""
        fp = ForkProject(Path(proj["root"]))
        src_a, src_b = fp.unit(a["unit"]).source or "", fp.unit(b["unit"]).source or ""
        cpp = (".cpp", ".cp", ".cc", ".cxx")
        sym = self._meta(b).get("symbol") or b["name"]
        if not src_b.endswith(cpp) or src_a.endswith(cpp) or "__" in sym.strip("_"):
            return None
        _, span = self._find(source, self._names(self._meta(b), b))
        if span is None or re.match(r"\s*(?:static|inline)\b", source[span[0]:span[1]]):
            return None
        head = []
        for line in source[:span[0]].splitlines():
            if drafts._DECL.match(line.strip()) and "(" in line and 'extern "C"' not in line:
                line = 'extern "C" ' + re.sub(r"^\s*extern\s+", "", line.strip())
            head.append(line)
        return "".join(line + "\n" for line in head) + 'extern "C" ' + source[span[0]:]

    def twin_declaration(self, proj, a, b, missing: str, names: dict[str, str]) -> str | None:
        """A declaration of `missing`, a name the code made from a's for b uses where b's file doesn't declare it yet
        (the compiler's "undefined identifier"): b's file's own (its prototype, or the head of its definition, both
        may come further down), else a's file's for the same name, renamed. Data only as extern: b's file keeps the
        data it defines."""
        from . import twins

        fp = ForkProject(Path(proj["root"]))
        ua, ub = fp.unit(a["unit"]), fp.unit(b["unit"])
        try:
            text_a = (fp.root / ua.source).read_text(errors="replace", encoding="utf-8")
            text_b = (fp.root / ub.source).read_text(errors="replace", encoding="utf-8") if (fp.root / ub.source).exists() else ""
        except (OSError, TypeError):
            return None
        a_name = {v: k for k, v in names.items()}.get(missing, missing)

        def declared(text: str, name: str) -> str | None:
            for line in _file_scope_lines(text):
                if line.startswith("#") or not re.search(rf"(?<![\w:]){re.escape(name)}\s*[(\[;=]", line):
                    continue
                if "(" in line.split("=", 1)[0] and line.endswith(";"):
                    return line  # a prototype
                if drafts._DECL.match(line) or "=" in line:  # data: refer to it, never define it again
                    left = re.sub(r"\bstatic\s+", "", line.split("=", 1)[0].rstrip(" ;"))
                    return left + ";" if left.startswith("extern") else f"extern {left};"
            span = csource.find(text, name)
            if span is not None:
                head = text[span[0]:span[1]].split("{", 1)[0].strip()
                if "(" in head:
                    return head + ";"
            return None

        if (own := declared(text_b, missing)) is not None:
            return own
        theirs = declared(text_a, a_name)
        if theirs is None:
            return None
        return re.sub(r"^(?:static\s+|inline\s+)+", "", twins.apply(theirs, names))  # b's file doesn't define it

    def twin_types(self, proj, a, b, source: str) -> str:
        """The file-scope type definitions (struct, union, enum, typedef) of a's file that `source` (a's code made
        into b's) relies on and b's file doesn't have, in a's order: for code that uses a type a's file defines."""
        fp = ForkProject(Path(proj["root"]))
        ua, ub = fp.unit(a["unit"]), fp.unit(b["unit"])
        try:
            text_a = (fp.root / ua.source).read_text(errors="replace", encoding="utf-8")
            text_b = (fp.root / ub.source).read_text(errors="replace", encoding="utf-8") if (fp.root / ub.source).exists() else ""
        except (OSError, TypeError):
            return ""
        blocks = _type_blocks(text_a)
        clean_b = csource._blank(text_b)
        want, out = set(re.findall(r"\b\w+\b", source)), []
        for _ in range(4):  # types used by the types taken
            added = False
            for names, block in blocks:
                if block in out or not names & want or any(re.search(rf"\b{re.escape(n)}\b", clean_b) for n in names):
                    continue
                out.append(block)
                want |= set(re.findall(r"\b\w+\b", block))
                added = True
            if not added:
                break
        return "\n".join(b for _, b in blocks if b in out)

    def one_definition(self, slug: str, source: str, name: str, others: list[str]) -> str:
        """A source holding several functions' definitions, with the definitions of `others` (and the #pragma lines
        right around them) taken out: what compile_and_diff for `name` alone gets."""
        for other in others:
            try:
                fn = self._fn(slug, other)
            except NetworkError:
                continue
            _, span = self._find(source, self._names(self._meta(fn), fn))
            if span:
                lo, hi = _pragmas_around(source, *span)
                source = source[:lo] + source[hi:]
        return source

    def is_asm(self, proj, fn) -> bool:
        """Whether a matched function's definition in its file is hand-written assembly (an asm function)."""
        src = self._current_source(ForkProject(Path(proj["root"])), fn)
        return bool(src and _ASM_DEF.match(src))

    def mark_asm(self, fn, twin_name: str | None = None, reason: str | None = None) -> bool:
        """fn's code is a matched assembly function's (runtime helpers each module links its own copy of), or code
        no compiler makes (`reason`: Console.asm_reason, arch/): agents can't write it in C, so it's out of their way."""
        meta = self._meta(fn)
        if meta.get("reopened"):  # the user gave it back to the agents (Network.reopen)
            return False
        if twin_name:
            meta["asm_twin"] = twin_name
        if reason:
            meta["asm_code"] = reason
        with self.net.project_store(fn['project_id']).tx() as db:
            if not db.execute("UPDATE functions SET status='asm', meta=? WHERE id=? AND status='open' AND meta IS ?",
                              (json.dumps(meta), fn["id"], fn["meta"])).rowcount:
                return False
            db.execute("DELETE FROM claims WHERE function_id=?", (fn["id"],))
        return True

    # ------------------------------------------------------------------ for agents

    def info(self, slug: str) -> str:
        proj, fp, cfg = self.get(slug)
        m = cfg.get("measures") or {}
        units = fp.units() if cfg.get("ready") else []
        scratch = next((u.scratch for u in units if u.scratch), None) or {}
        platform = consoles.name(cfg.get("platform")) or "unknown platform"
        console = consoles.get(cfg.get("platform"))
        per_file = (f"each source file can have its own compiler (try_compiler switches it, \"all\" tries each); "
                    f"this platform's: {', '.join(c.id for c in console.compilers_for(cfg))}\n"
                    if console.file_compiler(fp, "") else "")
        what = ("started from scratch from your copy of the game" if cfg.get("origin") == "scratch"
                else f"a fork of {cfg['repo_url']}")
        return (f"{proj['name']}: {what} ({platform}{', ' + cfg['version'] if cfg.get('version') else ''})\n"
                f"progress: {m.get('matched_functions', '?')}/{m.get('total_functions', '?')} functions, "
                f"{float(m.get('matched_code_percent', 0) or 0):.2f}% of code, in {len(units)} source files\n"
                f"compiler: {scratch.get('compiler', 'set by the project build')} {scratch.get('c_flags', '')}\n"
                + per_file +
                "You work in the project's real source tree. claim_function, then compile_and_diff writes your function "
                "into its source file, builds that file with the project's build system and diffs it with objdiff. "
                "read_file and search_code show how the codebase is written; edit_file changes headers and file-level "
                "declarations (undone if it breaks any match). Guides: guide()."
                + "".join(f"\nThe project has notes for contributors: read_file(\"{n}\") before you start."
                          for n in ("AGENTS.md", "CLAUDE.md", "CONTRIBUTING.md") if (fp.root / n).exists())[:400])

    def _fn(self, slug: str, name: str):
        return self.net._function(name, slug)

    @staticmethod
    def _names(meta: dict, fn) -> list[str]:
        """Ways the function may be spelled in source: its real name (a PC game's, Console.real_names), full C++
        name, Class::method, then the plain symbol."""
        out = [meta["real"]] if meta.get("real") else []
        dem = (meta.get("demangled") or "").split("(", 1)[0].strip()
        if dem:
            dem = dem.split(" ")[-1] if " " in dem and "operator" not in dem else dem
            out.append(dem)
            parts = dem.split("::")
            if len(parts) > 2:
                out.append("::".join(parts[-2:]))
            if len(parts) > 1:
                out.append(parts[-1])
        out.append(meta.get("symbol") or fn["name"].split("@")[0])
        if (c := _MSVC_C.fullmatch(meta.get("symbol") or "")):  # _f, _f@8 (__stdcall), @f@8 (__fastcall): f in C
            out.append(c.group(1))
        if not dem and re.fullmatch(r"[A-Za-z_]\w*", out[-1]):
            # a class named after the function, and its destructor (func_004D9DD0::~func_004D9DD0): a PC game's
            # build pairs it by the address in its name; its constructor is func_004D9DD0::func_004D9DD0 already
            out.append(f"{out[-1]}::~{out[-1]}")
        return list(dict.fromkeys(out))

    def _find(self, text: str, names: list[str]):
        for n in names:
            span = csource.find(text, n)
            if span:
                return n, span
        return None, None

    @classmethod
    def _seen_beside(cls, fp: ForkProject, text: str, span: tuple[int, int], hit: str,
                     names: list[str]) -> tuple[int, int] | None:
        """The definition the build sees after one an `#if` hides at `span`, or None: found by `hit`, then by the
        function's other `names`. Only one at file scope counts: a call in another function's body followed by a
        block reads as a definition (`y = f(x) * 2.0;` then `if (y) {`), and taken for it, that function was cut from
        the call on and the try put inside it."""
        for look in dict.fromkeys([hit, *names]):
            at = span
            while (later := csource.find(text[at[1]:], look)) is not None:
                at = (at[1] + later[0], at[1] + later[1])
                # (and only one that surely is a definition: at file scope too, find() takes a call for one, `static
                # double bias = f(2.0) * 2.0;` up to the next definition's `{`, and the code between was replaced;
                # and only one the build surely compiles: of `#ifdef _WIN32` and its `#else`, a macro the app can't
                # tell, the try went into the first, maybe the branch the build leaves out, and never matched)
                if csource.at_file_scope(text, at[0]) and csource.opens_body(text, at, look) and \
                        cls._surely_compiled(fp, text, at[0]):
                    return at
        return None

    @staticmethod
    def _surely_compiled(fp: ForkProject, text: str, at: int) -> bool:
        """Whether the code at `at` is compiled whatever the macros the project may define are (csource.
        surely_compiled with the project's never-defined ones, _hidden's)."""
        names = {n for n in csource.condition_names(text, at) if project_macro(n)}
        return csource.surely_compiled(text, at, fp.never_defined(names) if names else set())

    @staticmethod
    def _hidden(fp: ForkProject, text: str, at: int) -> tuple[int, str] | None:
        """(line, directive) of the `#if` branch that leaves the code at `at` of a source out of the build. The search
        for definitions (a second or so in a big project) runs only when the code would be hidden with every macro
        that may be the project's own undefined: knowing more macros undefined only ever hides more."""
        names = {n for n in csource.condition_names(text, at) if project_macro(n)}
        if csource.hidden_by(text, at, names) is None:
            return None
        return csource.hidden_by(text, at, fp.never_defined(names))

    def _held(self, proj, unit: str, text: str | None = None) -> set[str]:
        """Functions of a unit whose source is still the very text judged to load the wrong constants: objdiff's
        progress rules count them, decompdecomp doesn't (see forks/literals.py)."""
        rows = self.net.project_store(proj['id']).all("SELECT name, meta FROM functions WHERE project_id=? AND unit=? AND meta LIKE ?",
                                  proj["id"], unit, '%"held"%')
        if not rows:
            return set()
        if text is None:
            try:
                u = ForkProject(Path(proj["root"])).unit(unit)
                text = (Path(proj["root"]) / u.source).read_text(errors="replace", encoding="utf-8") if u.source else ""
            except (ForkError, OSError):
                return set()
        out = set()
        for r in rows:
            meta = self._meta(r)
            _, span = self._find(text, self._names(meta, r))
            if span and _digest(text[span[0]:span[1]]) == meta.get("held"):
                out.add(meta.get("symbol"))
        return out

    def _hold(self, fn, code: str | None) -> None:
        """Remember (code) or forget (None) that this text of the function loads constants the original doesn't."""
        meta = self._meta(fn)
        if code is None and "held" not in meta:
            return
        if code is None:
            meta.pop("held", None)
        else:
            meta["held"] = _digest(code)
        with self.net.project_store(fn['project_id']).tx() as db:
            db.execute("UPDATE functions SET meta=? WHERE id=?", (json.dumps(meta), fn["id"]))

    def _reopened(self, db, proj, r, via: str, pct: float | None, held: bool = False) -> None:
        """Record a matched function going back to open, with what measured it and how (`via`: a unit's diff, the
        full report...), so a function that keeps flipping shows why in the events."""
        why = ("matches but is held (its constants or references differ)" if held else
               "isn't in the build's object" if pct is None else f"{pct:.2f}%")
        self.net._event(db, proj["id"], None, "reopen", f"{r['name']} ({via}: {why})")

    @staticmethod
    def _missing_note(unit, fn) -> str:
        """What to tell an agent whose compile built, but whose unit's object has no such function: with what the
        build said about its address (an LTCG harness's <object>.ltcg.json `problems`). It names the symbol, not the
        row: a name made unique with a trailing "'" sent agents after a symbol no C could make."""
        at = f"0x{fn['vram']:08X}" if "vram" in fn.keys() and fn["vram"] else None
        said = [p for p in objdiff.ltcg_problems(unit.base) if at and at.lower() in p.lower()]
        sym = ForkEngine._meta(fn).get("symbol") or fn["name"]
        note = (f"\n\nNOT IN YOUR BUILD: {unit.name} compiled, but its object doesn't define {sym}, so there "
                "is nothing to compare yet")
        if not said:
            return note + "."
        return (note + ":\n" + "\n".join(f"- {p}" for p in said[:4]) + "\nIf a helper sits between the function's "
                "`// FUNCTION:` annotation and its definition, move the helper above the annotation (edit_file).")

    def _program(self, fp: ForkProject):
        """The original program and its functions, for a project built with link-time code generation (None: not
        one, or it can't be read: a heuristic never stands between an agent and the function)."""
        manifest = fp.manifest or {}
        if not manifest.get("ltcg"):
            return None
        try:
            return convention.load(fp.root, manifest)
        except (OSError, KeyError, ValueError, ForkError):
            return None

    def _ltcg_brief(self, fp: ForkProject, meta: dict, fn, unit) -> list[str]:
        """For a brief, in an LTCG project (forks/ltcg.py): how the original passes the function its arguments
        (forks/convention.py), which the driver and stand-ins in harness/ must reproduce, and whether this unit's
        compile already goes through a harness."""
        if (prog := self._program(fp)) is None:
            return []
        try:
            addr = prog.find(meta.get("symbol") or fn["name"])
            found = convention.evidence(prog, addr) if addr is not None else []
        except Exception:  # a heuristic: it never stands between an agent and the function
            logging.getLogger("decompdecomp").exception("reading the function's convention failed")
            return []
        if not found:
            return []
        name = unit.name
        if ltcg.has_entry(fp.root, name):
            mode = [f"- Your compile already goes through the harness: {name} is built with /GL and linked with /LTCG "
                    f"with harness/{name}.drv.cpp, whose calls make the linker pick these registers. Write the "
                    "function as ordinary C/C++ and compile it: the convention is not a reason to release it. If "
                    "what differs is the convention itself, make the driver's call (or a stand-in) look like the "
                    "original's call site below. Functions are found in the link by func_<address> in their names, or "
                    "by `// FUNCTION: 0x<address>` right above the definition (for a method or an operator: add the "
                    "map symbol's substring after the address)."]
        else:
            mode = [f"- {name} builds plain, without /GL: harness/{name}.drv.cpp doesn't define HarnessEntry yet. "
                    "That is right for code the game built without link-time code generation (a library piece, a "
                    "file built /O2): write it as plain C. If this function's callers pass it registers (below), the "
                    f"unit needs a driver first: standins_for(\"{name}\") writes a starting point (stand-ins "
                    "for what the unit uses elsewhere, a HarnessEntry); put it in with edit_file."]
        return ["", "### Calling convention in the original (link-time code generation: the linker picked it for its "
                "callers; harness/ must call it the same way)", *mode,
                *[f"- {line}" if not line.startswith("  ") else line for line in found]]

    def _convention_warning(self, fp: ForkProject, meta: dict, fn, unit) -> list[str]:
        """For an attempt's result in an LTCG project: when the function the harness link made differs in convention
        from the original's, say so. A helper or driver call adds a call site, which can change what the linker picks
        for the callee, and then the bytes differ for a reason the C doesn't show."""
        if unit.base is None or (prog := self._program(fp)) is None:
            return []
        try:
            symbol = meta.get("symbol") or fn["name"]
            addr = prog.find(symbol)
            if addr is None or not unit.base.exists():
                return []
            code = next((c for owner, c, _ in coffobj.sections(unit.base.read_bytes())
                         if owner == symbol or coffobj.c_name(owner) == fn["name"]), None)
            if not code:
                return []
            found = convention.differences(convention.analyse(prog.code(addr), addr), convention.analyse(code, addr))
        except Exception:  # a heuristic: it never stands between an agent and the result
            logging.getLogger("decompdecomp").exception("comparing the compiled convention failed")
            return []
        if not found:
            return []
        return ["", "The linker gave your function another convention than the original's (" + "; ".join(found) + "). "
                "Under LTCG the callers decide it: keep the original's number of call sites (a helper, a stand-in or "
                "a second driver call adds one), and check that the driver's calls load what the brief's call sites "
                "load. The brief's convention evidence is the target."]

    def _method_brief(self, fp: ForkProject, cfg: dict, meta: dict, fn) -> list[str]:
        """For a brief, in an LTCG project: whether the function looks like a member function, of which struct, its
        fields and the declaration to write (forks/methods.py: `this` can arrive in any register under LTCG, which the
        ECX-only readers of structs.py and the RTTI classes miss). When RTTI already named the function's class
        (`_class_brief`), only the register is added: the class's name is the game's own."""
        if (prog := self._program(fp)) is None:
            return []
        try:
            addr = prog.find(meta.get("symbol") or fn["name"])
            if addr is None:
                return []
            objs = methods.recover(prog, True)
            lines = methods.brief(prog, objs, addr, True, meta.get("demangled"))
            if self._class_of(fp, cfg, fn)[1] is not None and addr in objs.of:
                return ["", f"- `this` arrives in {objs.of[addr].methods[addr]} (the linker's choice under link-time "
                            "code generation): a member function of the class above still matches"]
            if lines and lines[1].startswith("### Looks like a member function"):
                lines += ["```cpp", methods.declaration(prog, objs.of[addr]), "```"]
            return lines
        except Exception:  # a heuristic: it never stands between an agent and the function
            logging.getLogger("decompdecomp").exception("finding member functions failed")
            return []

    def _unresolved_lines(self, fp: ForkProject, meta: dict, fn, unit, code: str | None,
                          only_mattering: bool = False) -> list[str]:
        """For a brief, a compile result or a release: the names the unit's last harness link left unresolved that
        this function's code uses, which of them can change its code (forks/unresolved.py) and which are harmless.
        A bare list read as a to-do, and agents released functions for references that change nothing."""
        if unit.base is None or not (missing := ltcg_unresolved(unit.base)):
            return []
        prog = self._program(fp)
        caller, library = None, set()
        if prog is not None:
            caller = prog.find(meta.get("symbol") or fn["name"])
            library = {prog.by_name[x] for x in _set_aside(fp) if x in prog.by_name}
        used = unresolved.used_by(code, missing) if code else []
        found = [unresolved.classify(prog, caller, x, library) for x in used]
        if only_mattering:
            found = [u for u in found if u.matters is not False]
            return unresolved.summary(found, unit.name) if found else []
        return unresolved.summary(found, unit.name, len(missing) - len(used))

    def standins_for(self, agent: Agent | None, slug: str, what: str) -> str:
        """Stand-in and driver skeletons for a unit of an LTCG project (forks/standins.py): a unit, its source file
        or one of its functions. What agents write into harness/."""
        _, fp, _ = self.get(slug)
        if (prog := self._program(fp)) is None:
            raise NetworkError("standins_for is for projects of games built with link-time code generation (harness/ "
                               "files): this project isn't one")
        name = what.strip()
        units = {f["unit"] for f in prog.functions.values()}
        unit = next((u for u in (name, name.rsplit("/", 1)[-1], Path(name).stem) if u in units), None)
        if unit is None and (addr := prog.find(name)) is not None:
            unit = prog.functions[addr]["unit"]
        if unit is None:
            try:
                row = self._fn(slug, name)
            except NetworkError:
                raise NetworkError(f"{what!r} isn't a unit, source file or function of this project") from None
            if (addr := prog.find(self._meta(row).get("symbol") or row["name"])) is None:
                raise NetworkError(f"{what!r} isn't in this project's functions.json")
            unit = prog.functions[addr]["unit"]
        return standins.render(prog, unit)

    def _apply_scores(self, proj, unit: str, scores: dict[str, float | None], skip: int | None = None,
                      agent: Agent | None = None, text: str | None = None, via: str = "unit diff") -> None:
        """Bring every function of a unit up to date with a fresh diff (cheaper than a full report). A function
        that matches now is a match like any other, whichever change made it: `agent` (whose edit it was) is
        credited, and `text` (the unit's source) gives the matching code. `via` says which measure it was, for the
        reopen events."""
        rows = self.net.project_store(proj['id']).all("SELECT id, name, status, n_insns, best_score, best_source, meta FROM functions "
                                  "WHERE project_id=? AND unit=?", proj["id"], unit)
        held = self._held(proj, unit, text)
        stubs = objdiff.stub_symbols(text, scores) if text else set()
        # A match the judge confirms stays one whatever objdiff's raw percent says (as in sync: _judged_matches),
        # or every compile beside it reopened it and the next Check again matched it back (one Xbox 360 function
        # at 99.83% raw flipped three times in an hour). Judged before the write, outside the transaction.
        judged = {self._meta(r).get("symbol") for r in rows
                  if r["status"] == "matched" and r["id"] != skip and not self._meta(r).get("reopened")
                  and (sym := self._meta(r).get("symbol")) not in held and scores.get(sym) is not None
                  and self.JUDGE_FROM <= scores[sym] < 100}
        judged = self._judge(proj, unit, judged) if judged else set()
        with self.net.project_store(proj['id']).tx() as db:
            for r in rows:
                sym = self._meta(r).get("symbol")
                if (r["id"] == skip or sym not in scores or sym in stubs or r["status"] in ("nosource", "asm")
                        or sym in judged):
                    continue
                pct = scores[sym]
                if pct is not None and pct >= 100 and sym not in held:
                    if r["status"] != "matched":
                        self._matched(db, proj, r, agent, text)
                elif r["status"] == "matched":  # no longer matches: its best is what it scores now, not 0 (identical)
                    db.execute("UPDATE functions SET status='open', best_score=? WHERE id=?",
                               (None if pct is None else scaled(pct, r["n_insns"]), r["id"]))
                    self._reopened(db, proj, r, via, pct, held=pct is not None and pct >= 100)
                elif pct is not None and r["best_score"] == 0:  # reopened before this was fixed: still says identical
                    db.execute("UPDATE functions SET best_score=? WHERE id=?", (scaled(pct, r["n_insns"]), r["id"]))
                elif pct is not None and not r["best_source"] and r["best_score"] != scaled(pct, r["n_insns"]):
                    score = scaled(pct, r["n_insns"])
                    improved = (score < r["n_insns"] * 100
                                and (r["best_score"] is None or score < r["best_score"]))
                    db.execute("UPDATE functions SET best_score=?, "
                               "last_improved=CASE WHEN ? THEN ? ELSE last_improved END WHERE id=?",
                               (score, improved, time.time(), r["id"]))

    def _judge(self, proj, unit: str, symbols: set[str]) -> set[str]:
        """The `symbols` of `unit` the app's judge (ForkProject.diff) calls matched, read under the shared tree lock
        (re-entrant: the callers that build hold it already)."""
        try:
            _, fp, _ = self.get(proj["slug"])
            found = next((u for u in fp.units() if u.name == unit), None)
        except (NetworkError, ForkError):
            return set()
        if found is None:
            return set()
        confirmed = set()
        with self._tree(proj).shared():
            for sym in symbols:
                try:
                    if fp.diff(found, sym).matched:
                        confirmed.add(sym)
                except (ObjdiffError, ForkError):
                    pass
        return confirmed

    def _matched(self, db, proj, r, agent: Agent | None, text: str | None) -> None:
        """Record a function that matches now (outside compile_and_diff, which records its own)."""
        source = None
        if text:
            _, span = self._find(text, self._names(self._meta(r), r))
            source = text[span[0]:span[1]] if span else None
        original = db.execute('SELECT * FROM functions WHERE id=?', (r['id'],)).fetchone()
        self.net.repair_feedback.capture(db, original, source or original['best_source'],
                                        agent.id if agent else None, 'unit diff', 0)
        db.execute("UPDATE functions SET status='matched', best_score=0, matched_at=?, matched_agent_id=?, "
                   "matched_source=COALESCE(?, matched_source, best_source) WHERE id=?",
                   (time.time(), agent.id if agent else None, source, r["id"]))
        self.net._release_matched_claim(db,r["id"],agent.id if agent else None)
        self.net._event(db, proj["id"], agent.id if agent else None, "match", r["name"])
        self.net.on_match(proj, r["id"], agent)

    DATA_LISTED = 12  # data symbols a brief describes

    def permuter_name(self, slug: str, function: str, source: str) -> str:
        """The name the function's definition has in `source`, which decomp-permuter looks it up by: a PC or Xbox
        game's function is its mangled symbol (`?Update@@YAXH@Z`), which no C spells, so every turn on one ended
        with "Function ... not found in base.c". The symbol itself when no spelling of it (_names) is defined. The
        definition's own spelling, class and all: a method found by its bare name (`Func_E46D0`) may be defined on
        a class the source calls something else than its symbol does (`C_vt_003AB500::Func_E46D0`), and the
        bare name isn't the definition's (6 of 8 an Xbox game's turns lost that way)."""
        fn = self._fn(slug, function)
        names = [n for n in self._names(self._meta(fn), fn) if re.fullmatch(r"[\w:~]+", n)]
        name, span = self._find(source, names)
        if name is None:
            return function
        own = re.search(rf"(?<![\w:~])((?:[A-Za-z_]\w*\s*::\s*)*~?{re.escape(name.split('::')[-1])})\s*\(",
                        source[span[0]:span[1]])
        return re.sub(r"\s+", "", own.group(1)) if own else name

    def permuter_header(self, slug: str, function: str) -> str:
        """What decomp-permuter must read before a function of a fork: the headers its source file includes, then
        the file's own declarations. It got none, so it refused every DS function ("Syntax error in base.c": `u16`
        was no type it knew) and only the simple rewrites ran, there and in every fork."""
        _, fp, _ = self.get(slug)
        unit = fp.unit(self._fn(slug, function)["unit"])
        if not unit.source or not (fp.root / unit.source).is_file():
            return ""
        seen: set[Path] = set()

        def headers(text: str, folder: Path) -> list[str]:  # what `text` includes, each header after its own
            out = []
            for name in _QUOTED_INCLUDE.findall(text):
                for base in (fp.root / "include", folder, fp.root / "src", fp.root):
                    h = (base / name).resolve()
                    if h.is_file():
                        if h not in seen and len(seen) < MAX_HEADERS and h.is_relative_to(fp.root.resolve()):
                            seen.add(h)
                            own = h.read_text(errors="replace", encoding="utf-8")
                            out += [*headers(own, h.parent), own]
                        break
            return out
        source = (fp.root / unit.source).read_text(errors="replace", encoding="utf-8")
        return "\n".join([*headers(source, (fp.root / unit.source).parent), _without_bodies(source)])

    def _data_used(self, proj, refs: list[str]) -> list[str]:
        """A from-scratch project's brief: the data the function uses, where it is and how big, with how to declare
        it. Its headers start empty, and on a DS game a model looked for that in config/symbols.txt for minutes."""
        if not refs:
            return []
        marks = ",".join("?" * len(refs))
        funcs = {r["name"] for r in self.net.project_store(proj['id']).all(
            f"SELECT name FROM functions WHERE project_id=? AND name IN ({marks})", proj["id"], *refs)}
        out = []
        for name in [r for r in refs if r not in funcs][:self.DATA_LISTED]:
            try:
                said = self.read_data(None, proj["slug"], name, 4).split("\n", 1)[0]
            except NetworkError:
                said = ""
            m = re.search(r", (\.?[\w.]+)\+0x[0-9A-Fa-f]+, (\S+) bytes\)", said)
            out.append(f"- {name}: {m.group(1)}, {m.group(2)} bytes" if m else f"- {name}")
        if not out:
            return []
        return ["", "### Data it uses", *out,
                "Declare what isn't declared yet once, with edit_file at the top of the source file: `extern` and the "
                "type its loads and stores use (2 bytes: `extern u16 name;`; bigger ones: an array, or a struct whose "
                "fields are the offsets the code uses). That's all there is to know about them: nothing in config/ "
                "says more."]

    def brief(self, fn, agent: Agent | None, header: str) -> str:
        from . import claim_state
        if header == "CLAIMED" and agent and claim_state.fast():
            return claim_state.brief(self.net,fn,agent,header)
        proj = self.net.project_store(fn['project_id']).one("SELECT * FROM projects WHERE id=?", fn["project_id"])
        _, fp, cfg = self.get(proj["slug"])
        meta = self._meta(fn)
        unit = fp.unit(fn["unit"])
        lines = [f"## {header}: {fn['name']}  ({proj['name']})", f"unit {unit.name}, {fn['size']} bytes"]
        from .sdk_evidence import brief as sdk_brief
        lines += sdk_brief(self.net, proj, fn)
        if agent:
            from ..release_receipts import current
            if lease := current(self.net,fn,agent):
                lines.append('claim_token: '+lease)
        from .. import candidate_quality
        if fn["status"] != "matched":
            kept = self.net._last_diffs.get((agent.id, fn["id"])) if agent else None
            lines.append(move_on_brief(fn, self.net.agent_stall_budget(fn, agent), kept[0] if kept else None))
            lines += self.net.tried_at_best(fn)
        if meta.get("demangled"):
            lines.append(f"C++ name: {meta['demangled']}")
        if unit.scratch:
            lines.append(f"compiler: {unit.scratch.get('compiler', '?')} {unit.scratch.get('c_flags', '')}")
        src_text = None
        if unit.source:
            lines.append(f"source file: {unit.source}")
            if own := consoles.get(cfg.get("platform")).file_compiler(fp, unit.source):
                lines.append(f"this file's compiler: {own} (try_compiler(\"{fn['name']}\", \"all\") tries the others)")
                lines += self.net.filecompilers.brief(proj["slug"], fn, unit.source)
            p = fp.root / unit.source
            src_text = p.read_text(errors="replace", encoding="utf-8") if p.exists() else None
        else:
            lines.append("this unit has no source file yet, so it can't be decompiled from here")
        knowledge_rows = []
        try:
            d = fp.diff(unit, meta.get("symbol") or fn["name"])
            pct = ("not in your build yet" if d.match_percent is None else
                   d.why_not() if d.literals else
                   f"{percent_text(d.match_percent)} match")
            asm = d.target_asm().splitlines()
            compact = header == 'CLAIMED' and fn['best_source'] and d.match_percent is not None and d.match_percent >= 95 and not d.matched
            if compact and len(asm) > 40:
                asm = asm[:40] + ['... use get_assembly(start,limit) or get_function(section=full) for full evidence']
            if len(asm) > 500:
                asm = asm[:500] + [f"... ({len(asm) - 500} more instructions)"]
            lines += [f"current state: {pct}", "", "### Target assembly", "```asm", *asm, "```"]
            if cfg.get("origin") == "scratch":
                lines += self._data_used(proj, d.refs)
            if d.literals:
                lines += ["", d.literals_note()]
            elif d.match_percent is not None and not d.matched:
                d.rows = with_constant_values(d.rows, consoles.get(cfg.get("platform")), fp)
                lines += ["", "### Diff against the current build", d.render()]
                knowledge_rows = d.rows
        except (ObjdiffError, ForkError) as e:
            lines.append(f"(objdiff couldn't diff this function: {e})")
        _, span = self._find(src_text, self._names(meta, fn)) if src_text else (None, None)
        if span:
            lines += ["", "### Current source", "```c", src_text[span[0]:span[1]].strip(), "```"]
            if hidden := self._hidden(fp, src_text, span[0]):
                lines.append(f"⚠️ It's inside `{hidden[1]}` (line {hidden[0]} of {unit.source}), which the build leaves "
                             "out: the state above is not this code's. compile_and_diff compiles yours where the build "
                             "sees it, without that copy; kept, the function is visible from then on.")
        else:
            lines += ["", f"### Not in {unit.source or 'the source'} yet: compile_and_diff adds it at the end."]
        lines += tried_brief(fn)
        if fn["best_source"] and fn["status"] != "matched":
            lines += ["", f"### Best attempt so far (score {fn['best_score']})", "```c", fn["best_source"].strip(), "```"]
        elif fn["status"] != "matched" and (span is None or csource.is_stub(src_text[span[0]:span[1]])):
            seed = self._draft(proj, fp, cfg, fn, unit)
            made = self._compilable(proj, fp, cfg, fn, unit) if seed else None
            if made is not None:  # (as the headers are now: it follows them, and redraft adds an agent's)
                lines += ["", "### Machine draft (Ghidra's, made to compile here; often wrong in types and details; "
                              "redraft(function, context) makes it again with your declarations)", "```cpp",
                          (made[0] + "\n" if made[0] else "") + made[1].strip(), "```"]
            elif seed:
                lines += ["", "### Machine draft: a starting point, often wrong in types and details", "```c",
                          self._method_draft(fp, cfg, fn, seed).strip(), "```"]
        lines += profile_attempts.brief_lines(self.net, proj, fn)
        lines += self._class_brief(fp, cfg, fn) + self._struct_brief(fp, cfg, fn)
        lines += self._debug_brief(fp, cfg, fn)
        from .knowledge import service
        if tips := service(self.net).relevant(fn, knowledge_rows):
            lines += ['', *tips]
        lines += self._ltcg_brief(fp, meta, fn, unit)
        lines += self._method_brief(fp, cfg, meta, fn)
        if found := self._unresolved_lines(fp, meta, fn, unit, src_text[span[0]:span[1]] if span else None):
            lines += ["", f"### Unresolved in {unit.name}'s harness link (nothing in it defines them yet)", *found]
        twin = self._twin_brief(proj, fn) if fn["status"] != "matched" else []
        lines += twin
        try:
            alike = [] if twin else [(r, sim) for r, sim in self.similar(proj, fp, fn, top=3) if r["status"] == "matched"]
        except (ObjdiffError, ForkError):
            alike = []
        if alike:
            r, sim = alike[0]
            src = self._current_source(fp, r)
            lines += ["", f"### Looks like {r['name']} ({sim * 100:.0f}% similar, already matched)"]
            from .donor_structure import brief as donor_brief
            if hint := donor_brief(src_text[span[0]:span[1]] if span else '', src, sim):lines.append(hint)
            if src and len(src) < 3000:
                lines += ["```c", src.strip(), "```"]
            if len(alike) > 1:
                lines.append("also similar and matched: " + ", ".join(f"{x['name']} ({s * 100:.0f}%)" for x, s in alike[1:]))
        done = self.net.project_store(fn['project_id']).all("SELECT name FROM functions WHERE project_id=? AND unit=? AND status='matched' "
                                  "AND id != ? ORDER BY n_insns DESC LIMIT 12", fn["project_id"], fn["unit"], fn["id"])
        if done:
            lines += ["", "Already matched in this file (read them for the codebase's style): "
                      + ", ".join(r["name"] for r in done)]
        why = (cfg.get("link_failed") or {}).get(unit.source or "")
        if why and not unit.complete:
            lines += ["", f"### {unit.source} didn't link yet (file_status shows its data)", why]
        lines += self.net.dependency_brief(fn)
        best = fn["best_score"] if fn["status"] != "matched" else None
        best_text = (f"{percent_text(max(0.0, 100.0 * (1 - best / (fn['n_insns'] * 100))))} (score {best})"
                     if best is not None and fn["n_insns"] else "")
        notes = self.net.notes_for_brief(fn, best_text, show=6, when=False)
        if notes:
            lines += ["", "### Notes", *notes]
        lines += ["", "Send compile_and_diff the complete function definition (same name and signature as the original), "
                      "with any #include \"...\", prototypes or #pragma lines it needs. Structs, globals and helper "
                      "functions go in with edit_file."]
        if fn['status'] != 'matched':
            cross = self.net.twins.suggestions(proj['slug'],fn['name'],limit=3)
            if cross:
                from .matched_context import reference_lines
                lines += ['', '### Other games and local SDK signatures (unverified leads)']
                lines += [f"- {h['name']} in {h['game']} ({h['kind']}, {h['score'] * 100:.0f}% similarity)" for h in cross]
                lines += reference_lines(cross)
        lines += candidate_quality.brief(self.net,fn)
        return "\n".join(lines)

    def _twin_brief(self, proj, fn) -> list[str]:
        """For a brief: the matched function with the same code (relocations aside), and its code made into this
        one's when the names can be swapped."""
        try:
            twin_id = self.net.twins.twin_of(proj, fn["id"])
        except Exception:
            return []
        if twin_id is None:
            return []
        a = self.net.project_store(proj['id']).one("SELECT * FROM functions WHERE id=?", twin_id)
        try:
            source = self.net.twins.source_for(proj, a, fn, includes=True)
        except (NetworkError, ForkError, OSError, ValueError):
            source = None
        out = ["", f"### Identical code: {a['name']} ({a['unit']}) is the same machine code and already matches"]
        if source and len(source) < 6000:
            why = self.net.twins.miss_why(fn["id"], project_id=fn["project_id"])
            out += ["Its code with this function's names: start from it. "
                    + (f"decompdecomp tried it as is: {why}. Fix that (this file lacks something the other one has: a "
                       "type, a declaration, an include, or declares a callee differently)." if why else
                       "If it doesn't build or match as is, this file lacks something that one has (a type, a "
                       "declaration, an include)."), "```c", source.strip(), "```"]
        elif self.is_asm(proj, a):
            out.append("It's hand-written assembly there, so this one is too: release it with a note saying so.")
        else:
            src = self._current_source(ForkProject(Path(proj["root"])), a)
            if src and len(src) < 4000:
                out += ["Its source (its names differ from this one's: use the ones in this function's assembly):",
                        "```c", src.strip(), "```"]
        return out

    @staticmethod
    def _draft_compiler(fp: ForkProject, cfg: dict, unit) -> str:
        if cfg.get('rom_reference'):
            from ..forks.rom_judge import compiler_for_unit
            return compiler_for_unit(fp, unit)
        return (unit.scratch or {}).get('compiler', '') or compiler_info.describe(fp, cfg.get('version')).get('name', '')

    def _draft(self, proj, fp: ForkProject, cfg: dict, fn, unit) -> str | None:
        """m2c draft from the project's assembly for this function (Ghidra's from its target object where m2c can't
        read the code), cached in the database. A console with drafts of its own (Ghidra's: PC) keys it by the unit's
        target object: a join, a split or a repair of the analysis changes that, and the draft is made again."""
        key = self._draft_key(cfg, unit, fp.root, project=fp)
        if fn["seed"] is not None and fn["seed_key"] == key:
            return fn["seed"] or None
        # A new object fallback only changes failed drafts. Keep existing useful
        # seeds and migrate their key without regenerating them.
        legacy = self._draft_key(cfg, unit, fp.root, object_revision=False, project=fp)
        if fn["seed"] and fn["seed_key"] == legacy:
            with self.net.project_store(proj['id']).tx() as db:
                db.execute("UPDATE functions SET seed_key=? WHERE id=? AND seed_key=? AND seed=?",
                           (key, fn["id"], legacy, fn["seed"]))
            return fn["seed"]
        meta = self._meta(fn)
        try:
            hint = self._draft_compiler(fp, cfg, unit)
            text = drafts.draft(fp.root, cfg.get("platform") or "", unit.name, meta.get("symbol") or fn["name"],
                                unit.source, compiler_hint=hint)
            text = text and "/* m2c */\n" + text
            if not text and unit.target is not None and unit.target.exists() and ghidra.available():
                console = consoles.get(cfg.get("platform") or "")
                typed = console.draft_types(fp)  # (the project's own types for Ghidra: field names, not offsets)
                found = ghidra.decompile_object(unit.target, fp.root / STATE / "ghidra",
                                                types=(typed["header"], typed["data"]) if typed else None,
                                                packing=(typed or {}).get("packing", 1))
                names = [meta.get("symbol") or fn["name"], *self._names(meta, fn)]
                body = next((found[n] for n in names if n in found), None)
                text = body and console.adapt_draft(body.strip())
                for symbol, alias in ((typed or {}).get("names") or {}).items():
                    text = text and re.sub(rf"\b{re.escape(symbol)}\b", alias, text)
                text = text and "/* Ghidra */\n" + text
        except (OSError, ForkError):
            text = None
        with self.net.project_store(proj['id']).tx() as db:
            db.execute("UPDATE functions SET seed=?, seed_key=? WHERE id=?", (text or "", key, fn["id"]))
        return text

    @staticmethod
    def _draft_key(cfg: dict, unit, root=None, *, object_revision=True, project=None) -> str:
        """Target/header/source inputs for a unit, including an explicit regeneration request."""
        inputs = [cfg.get('draft_generation',0),cfg.get('version'),unit.scratch]
        if root is not None and cfg.get('rom_reference'):
            try:
                from ..forks.rom_judge import compiler_for_unit
                inputs.append(('rom-compiler', compiler_for_unit(project or ForkProject(root, create_state=False), unit)))
            except (ForkError, OSError, ValueError):
                inputs.append(('rom-compiler', None))
        if (object_revision and unit.target is not None
                and arch.get(consoles.get(cfg.get('platform')).arch).object_draft_assembly):
            inputs.append(('object-draft', drafts.OBJECT_DRAFT_REVISION))
        if unit.target is not None:
            try:inputs.append(hashlib.sha256(unit.target.read_bytes()).hexdigest())
            except OSError:inputs.append(None)
        if root is not None:
            for path in [*sorted((root/'include').rglob('*.h')), *([root/unit.source] if unit.source else [])]:
                try:inputs.append((str(path.relative_to(root)),hashlib.sha256(path.read_bytes()).hexdigest()))
                except OSError:inputs.append(None)
        if root is not None:
            from ..candidate_scope import digest
            inputs.extend((name,digest(root/name)) for name in ('Makefile','build.ninja','objdiff.json','configure.py'))
        return hashlib.sha1(repr(inputs).encode()).hexdigest()[:16]

    # ------------------------------------------------------------------ drafts in the background (app/drafts.py)

    def can_draft(self, proj) -> bool:
        """Scratch and ROM-reference projects can draft from their verified targets."""
        from .. import seeds
        cfg = json.loads(proj['config'])
        console = consoles.get(cfg.get('platform'))
        return ((cfg.get('origin') == 'scratch' or cfg.get('rom_reference')) and bool(cfg.get('ready'))
                and ((console.own_drafts and ghidra.available()) or (drafts.supported(console.id) and seeds.available())))

    def stale_drafts(self, proj) -> list[int]:
        """Open functions whose machine draft is missing or was made from another target object, a unit after
        another (Ghidra drafts a whole unit at once); then the open ones autopilot tried, whose drafts the headers
        may have changed (each is tried again only if its draft did: autopilot_one skips what it judged)."""
        _, fp, cfg = self.get(proj["slug"])
        rows = self.net.project_store(proj['id']).all("SELECT id, unit, seed, seed_key FROM functions WHERE project_id=? AND "
                                  "status='open' ORDER BY unit, n_insns", proj["id"])
        keys = {}
        for r in rows:
            if r["unit"] not in keys:
                try:
                    keys[r["unit"]] = self._draft_key(cfg, fp.unit(r["unit"]), fp.root, project=fp)
                except (ForkError, KeyError):
                    keys[r["unit"]] = None
        stale = [r["id"] for r in rows if r["seed"] is None or r["seed_key"] != keys[r["unit"]]]
        agent, _ = self.net.local_agent("autopilot")
        tried = {r["function_id"] for r in self.net.project_store(proj['id']).all(
            "SELECT DISTINCT a.function_id FROM attempts a JOIN functions f ON f.id=a.function_id WHERE "
            "f.project_id=? AND f.status='open' AND a.agent_id=?", proj["id"], agent.id)}
        return stale + [r["id"] for r in rows if r["id"] in tried and r["id"] not in set(stale)]

    def draft_mark(self, proj) -> tuple:
        """What drafts are made from, summed up: the headers (declarations, classes) and functions.json (names, the
        analysis) as they are on disk."""
        root = Path(proj["root"])
        files = [*sorted((root / "include").rglob("*.h")), *sorted((root / "config").rglob("functions.json")),
                 *(root/name for name in ('Makefile','build.ninja','objdiff.json','configure.py'))]
        return (self.net.cfg(proj).get('draft_generation',0), tuple((p.name, p.stat().st_mtime_ns) for p in files if p.is_file()))

    def background_draft(self, proj, fn) -> str | None:
        """One function's machine draft, made for the background drafter (and cached, as when a brief asks)."""
        _, fp, cfg = self.get(proj["slug"])
        unit = fp.unit(fn["unit"])
        return self._draft(proj, fp, cfg, fn, unit) if unit.source else None

    def redraft(self, slug: str, function: str, context: str) -> str:
        """redraft in a game whose console has drafts of its own (PC): Ghidra's draft made compilable again with an
        agent's declarations (a class that declares the function, a callee's prototype, a global's type) on top of the
        project's headers. Recorded nowhere."""
        proj, fp, cfg = self.get(slug)
        if cfg.get('rom_reference'):
            from .. import seeds
            if not seeds.available():
                raise NetworkError('redraft needs m2c, the draft decompiler: install it in Setup.')
            mine = seeds.declarations(seeds.c_only(context))
            if not mine:
                raise NetworkError('Pass declarations to draft with in context (a struct, a prototype, or an extern).')
            fn = self._fn(slug, function)
            unit = fp.unit(fn['unit'])
            declared = set().union(*(d.names for d in mine))
            known = seeds.declarations(seeds.c_only(self._known(fp, unit)))
            theirs = [d.text for d in known if not (d.names and d.names <= declared)]
            symbol = self._meta(fn).get('symbol') or fn['name']
            try:
                text = drafts.draft(fp.root, cfg.get('platform') or '', unit.name, symbol, unit.source,
                                    compiler_hint=self._draft_compiler(fp, cfg, unit),
                                    context_header='\n'.join(theirs + [d.text for d in mine]), strict=True)
            except seeds.DraftError as error:
                raise NetworkError(f"m2c couldn't make the draft with your declarations: {error}") from None
            except ForkError as error:
                raise NetworkError(str(error)) from None
            if not text:
                raise NetworkError(f"m2c made no draft of {fn['name']}.")
            return (f"m2c's draft of {fn['name']} with your declarations. Recorded nowhere: try it with "
                    'compile_and_diff, and add useful declarations to the project headers.\n```c\n'
                    + text.strip() + '\n```')
        if not consoles.get(cfg.get("platform")).own_drafts:
            raise NetworkError("redraft makes the machine drafts of ROM projects (m2c) and PC games (Ghidra's): in "
                               "this project, write from the brief's draft")
        if not context.strip():
            raise NetworkError("pass the declarations to draft with in `context` (a class, a prototype, an extern)")
        if not ghidra.available():
            raise NetworkError("redraft needs Ghidra, which makes PC games' drafts: the user can install it in Setup")
        fn = self._fn(slug, function)
        unit = fp.unit(fn["unit"])
        made = self._compilable(proj, fp, cfg, fn, unit, context)
        if made is None:
            raise NetworkError(f"Ghidra's draft of {fn['name']} can't be made into C that compiles (it reads registers "
                               "or stack no C names): write from the brief's draft")
        prelude, code = made
        return (f"Ghidra's draft of {fn['name']} with your declarations, as C that compiles in {unit.source}. Recorded "
                "nowhere: try it with compile_and_diff (with your declarations in a header: edit_file), and keep what "
                "helped in the project's headers, so every draft and agent gets it.\n```cpp\n"
                + (prelude + "\n" if prelude else "") + code.strip() + "\n```")

    def _classes(self, fp: ForkProject, cfg: dict) -> classes.Classes | None:
        """The C++ classes the console reads from the project's program (Console.classes), or None."""
        try:
            return consoles.get(cfg.get("platform")).classes(fp)
        except Exception:  # a reading of the program: it never stands between an agent and the function
            logging.getLogger("decompdecomp").exception("reading the C++ classes failed")
            return None

    def _class_of(self, fp: ForkProject, cfg: dict, fn) -> tuple[classes.Classes | None, int | None]:
        """The project's classes and the function's address in them (None: no classes, or not one of theirs)."""
        found = self._classes(fp, cfg)
        return found, found.symbols.get(self._meta(fn).get("symbol") or fn["name"]) if found else None

    def _class_brief(self, fp: ForkProject, cfg: dict, fn) -> list[str]:
        """get_function's lines on the class of a virtual function, constructor or destructor (classes.brief_lines)."""
        found, addr = self._class_of(fp, cfg, fn)
        return classes.brief_lines(found, addr, self._class_label(found)) if addr is not None else []

    def _debug_brief(self, fp: ForkProject, cfg: dict, fn) -> list[str]:
        """What the game's own debug information says about the function (Console.debug_of), when it has any."""
        console = consoles.get(cfg.get("platform"))
        version = (fp.manifest or {}).get("version") or cfg.get("version")
        known = console.debug_of(fp, version, self._meta(fn).get("symbol") or fn["name"]) if version else None
        return console.debug_brief(known) if known else []

    @staticmethod
    def _struct_label(found: structs.Structs):
        """A function's or global's name as agents know it: a global without a real name is D_<address>, as the
        project's sources name it."""
        return lambda addr: found.labels.get(addr, f"D_{addr:08X}")

    @staticmethod
    def _class_label(found: classes.Classes):
        return lambda addr: found.labels.get(addr, f"0x{addr:08X}")

    def _method_draft(self, fp: ForkProject, cfg: dict, fn, draft: str) -> str:
        """The machine draft as the brief shows it: where the function is surely a method of one class
        (classes.owner), as `Class::name(...)` with `this` (the processor's Arch.method_draft); else as made."""
        rewrite = arch.get(consoles.get(cfg.get("platform")).arch).method_draft
        if rewrite is None:
            return draft
        try:
            found, addr = self._class_of(fp, cfg, fn)
            cls, role = classes.owner(found, addr) if addr is not None else (None, "")
            if cls is None:
                return draft
            label = self._class_label(found)
            symbol = self._meta(fn).get("symbol") or fn["name"]
            word = re.sub(r"@.*$", "", symbol.lstrip("_@?"))  # the name inside a decorated symbol: the draft's holds it
            return rewrite(draft, word, label(cls.vtable), label(addr), role, found.found_from) or draft
        except Exception:  # a way of showing the draft: it never stands between an agent and it
            logging.getLogger("decompdecomp").exception("showing a draft as a C++ method failed")
            return draft

    def get_class(self, slug: str, what: str = "") -> str:
        """get_class in a project: the classes the console reads from its program (PC: RTTI and code), by name, vtable
        address or one of their functions (as the report, func_<address> or a real name spells it)."""
        _, fp, cfg = self.get(slug)
        found = self._classes(fp, cfg)
        if found is None:
            raise NetworkError(classes.WHERE)
        label = self._class_label(found)
        what = what.strip()
        if not what or not found.by_vtable:
            return classes.listing(found, label)
        addr = found.symbols.get(what, next((vt for vt, name in found.names.items() if name == what), None))
        if addr is None and (m := re.fullmatch(r"(?:0x)?([0-9A-Fa-f]{6,8})", what)):
            addr = int(m.group(1), 16)
        if addr is None:
            try:
                fn = self._fn(slug, what)
                addr = found.symbols.get(self._meta(fn).get("symbol") or fn["name"])
            except NetworkError:
                pass
        hits = found.find(addr) if addr is not None else []
        if not hits:
            raise NetworkError(f"`{what}` isn't a class, a vtable, or a virtual function, constructor or destructor of "
                               f"one of the {len(found.by_vtable)} classes found in this game: get_class() lists them")
        return "\n\n".join(classes.describe(c, found, label, focus=addr) for c in hits[:3])

    def _structs(self, fp: ForkProject, cfg: dict) -> structs.Structs | None:
        """The struct layouts the console guesses from the project's code (Console.structs), or None."""
        try:
            return consoles.get(cfg.get("platform")).structs(fp)
        except Exception:  # a reading of the program: it never stands between an agent and the function
            logging.getLogger("decompdecomp").exception("guessing struct layouts failed")
            return None

    def guess_struct(self, slug: str, function: str, argument: str = "arg0") -> str:
        """guess_struct in a project: the layout behind one of a function's pointers (`this`, arg0-arg3 on the
        stack, what it returns, or a global by its D_<address>), as layouts.guess_text says it."""
        from .engine import layouts

        _, fp, cfg = self.get(slug)
        found = self._structs(fp, cfg)
        if found is None:
            raise NetworkError(f"{layouts.where_read()}, not this project's")
        name = function.strip()
        addr = found.symbols.get(name)  # (the report's symbol, func_<address> or a real name)
        if addr is None:
            fn = self._fn(slug, function)
            name, addr = fn["name"], found.symbols.get(self._meta(fn).get("symbol") or fn["name"])
        if addr is None:
            raise NetworkError(f"{name} isn't one of the functions read from the program")
        base, path, n = layouts.parse_argument(argument)
        if n == structs.RETURN:
            key, what = (structs.RETURN, addr), "what it returns"
        elif n is not None:
            key, what = (structs.ARGUMENT, addr, n), structs.argument_name(n)
        else:
            m = re.fullmatch(r"_?(?:D_|0x)?([0-9A-Fa-f]{8,16})", base)
            at = int(m.group(1), 16) if m else next((a for a, name in found.labels.items() if name == base), None)
            if at is None:
                raise NetworkError(f"`{argument}`: say this, arg0 to arg3, return, or a global's name or D_<address> "
                                   "(and +0x14 to follow the pointer at 0x14)")
            key, what = (structs.GLOBAL, at), f"the global {self._struct_label(found)(at)}"
        label = self._struct_label(found)
        return "\n".join(layouts.guess_text(found, key, path, what, name, argument, label,
                                             "declare what holds in a header the project's sources include"))

    def _struct_brief(self, fp: ForkProject, cfg: dict, fn) -> list[str]:
        """get_function's lines on the function's pointer arguments' likely layouts (layouts.brief_lines)."""
        from .engine import layouts

        found = self._structs(fp, cfg)
        addr = found.symbols.get(self._meta(fn).get("symbol") or fn["name"]) if found else None
        try:
            return layouts.brief_lines(found, addr, fn["name"], self._struct_label(found)) if addr is not None else []
        except Exception:  # a heuristic: it never stands between an agent and the function
            logging.getLogger("decompdecomp").exception("guessing struct layouts failed")
            return []

    def claim(self, agent: Agent, slug: str, function: str | None = None, strategy: str = "easiest") -> str:
        if (link := self.net.links.get(slug)) is not None:
            return self._claim_in_room(link, agent, slug, function, strategy)
        still = self.net.still_holding(agent, function, project=slug)
        fn = self.net.claim_row(agent, slug, function, strategy)
        if fn is not None and still:
            return still + self.brief(fn, agent, "CLAIMED")
        if fn is None:
            left = (self.get(slug)[2].get("uncovered") or {}).get("functions")
            return (self.net.nothing_to_claim(agent, self.net._project(slug), " with a source file")
                    + (f"\n{left} more functions are in code no source file covers yet. The user can give them files "
                       "(the project's overview in decompdecomp: Give them source files); then there's more to claim."
                       if left else ""))
        return self.brief(fn, agent, "CLAIMED")

    def _claim_in_room(self, link, agent: Agent, slug: str, function: str | None, strategy: str) -> str:
        """A member of a room: the host hands out functions (nobody does one twice); the brief comes from this copy."""
        name, why = link.claim(agent, self._fn(slug, function)["name"] if function else None, strategy)
        if name is None:  # (the host's word: what's left and why, as its own agents hear it)
            return why or "Nothing left to claim in this room: every function with a source file matches or someone is on it. 🎉"
        try:
            fn = self.net._room_claim_row(agent, slug, name, strategy)
        except NetworkError:  # the host has a newer tree (new files, a split): follow it, then claim here
            link.sync()
            fn = self.net._room_claim_row(agent, slug, name, strategy)
        return self.brief(fn, agent, "CLAIMED")

    def get_function(self, agent: Agent | None, slug: str, function: str) -> str:
        return self.brief(self._fn(slug, function), agent, "VIEW")

    def list_functions(self, slug: str, status: str = "open", limit: int = 40) -> str:
        proj, _, _ = self.get(slug)
        where = {"open": "status='open'", "matched": "status='matched'", "all": "1"}.get(status)
        if where is None:
            raise NetworkError("status must be open, matched or all")
        rows = self.net.project_store(slug).all(f"SELECT name, unit, n_insns, status, best_score FROM functions WHERE project_id=? "
                                  f"AND {where} ORDER BY n_insns LIMIT ?", proj["id"], max(1, min(int(limit), 200)))
        out = [f"{r['name']:<40} {r['unit']:<36} {r['n_insns']:>5} insns  "
               f"{'matched' if r['status'] == 'matched' else 'best ' + str(r['best_score']) if r['best_score'] is not None else 'new'}"
               for r in rows]
        return "\n".join(out) or "none"

    STALE_SECONDS = 30 * 60  # a file left not building this long, untouched, is put back (repair_stale_files)
    STALE_CHECK_SECONDS = 15 * 60

    def repair_stale_files(self, slug: str) -> list[str]:
        """Put back the last commit of a source file that hasn't built for STALE_SECONDS, unchanged all that time,
        where that commit builds. Returns the files put back.

        A file left not building stops every function in it: each try reports "the file didn't build before your
        change either". On one DOS game, a process stopped mid-trial (twice) and two writers at once (once) left
        eleven, ten and four files like that, found by hand after one to two hours each time. The broken text is
        kept under the home's .decomp/repaired/<project>/, with a line in its list.txt; nothing that matched is
        lost (a match is committed). A file found building isn't built again until it changes."""
        proj = self.net._project(slug)
        if not self.is_fork(proj):
            return []
        fp = ForkProject(Path(proj["root"]))
        checked = self._stale_checked.setdefault(proj["id"], {})
        now, put_back = time.time(), []
        for unit in fp.units():
            if not unit.source:
                continue
            path = fp.root / unit.source
            try:
                stat = path.stat()
            except OSError:
                continue
            seen = (stat.st_mtime_ns, stat.st_size)
            if checked.get(unit.source) == seen or now - stat.st_mtime < self.STALE_SECONDS:
                continue
            head = subprocess.run(["git", "show", f"HEAD:{unit.source}"], cwd=fp.root, capture_output=True,
                                  creationflags=NO_WINDOW)
            if head.returncode != 0:
                checked[unit.source] = seen
                continue
            committed = head.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n")
            with self._tree(proj).exclusive():
                try:
                    if (path.stat().st_mtime_ns, path.stat().st_size) != seen:
                        continue  # (changed while this waited: looked at again next time)
                    current = path.read_text(errors="replace", encoding="utf-8")
                except OSError:
                    continue
                if current == committed:
                    checked[unit.source] = seen
                    continue
                os.utime(path)  # compiled again, not taken as built: a later object can be newer than its text
                if self._build_unit(proj, fp, unit)[0]:
                    st = path.stat()
                    checked[unit.source] = (st.st_mtime_ns, st.st_size)
                    continue
                _rewrite(path, committed)
                if not self._build_unit(proj, fp, unit)[0]:
                    _rewrite(path, current)  # the commit doesn't build either: an agent's to fix
                    self._build_unit(proj, fp, unit)
                    st = path.stat()
                    checked[unit.source] = (st.st_mtime_ns, st.st_size)
                    continue
            kept = Path(self.net.workspace) / ".decomp" / "repaired" / slug
            kept.mkdir(parents=True, exist_ok=True)
            stamp = time.strftime("%Y%m%d-%H%M%S")
            (kept / f"{Path(unit.source).name}.{stamp}").write_text(current, encoding="utf-8")
            with (kept / "list.txt").open("a", encoding="utf-8") as listing:
                listing.write(f"{stamp} {unit.source}: hadn't built for {int((now - stat.st_mtime) // 60)} minutes; "
                              f"its last commit, which builds, put back\n")
            logging.getLogger("decompdecomp").warning(
                "%s: %s hadn't built for %d minutes, unchanged: put back its last commit, which builds (the broken "
                "text is in .decomp/repaired)", slug, unit.source, (now - stat.st_mtime) // 60)
            put_back.append(unit.source)
        return put_back

    def watch_stale_files(self, stop: threading.Event) -> None:
        """repair_stale_files for every fork project in use, every STALE_CHECK_SECONDS, until `stop`."""
        while not stop.wait(self.STALE_CHECK_SECONDS):
            self.check_stale_projects(stop)

    def check_stale_projects(self, stop: threading.Event | None = None) -> None:
        """One pass of watch_stale_files. Only fork projects in use (project_activity) are opened: it used to sync every
        project, ROM and idle ones too, every 15 minutes, and a project removed meanwhile met its closed database (a
        crash report, "Cannot operate on a closed database"). A file only breaks while something works in the project."""
        from .project_activity import active
        for row in self.net.store.all("SELECT slug FROM projects"):
            if stop is not None and stop.is_set():
                return
            slug = row["slug"]
            if not self.net.fork_slug(slug) or not active(self.net, slug):
                continue
            try:
                self.repair_stale_files(slug)
            except Exception:  # noqa: BLE001  one project's trouble never stops the others' checks
                if self.net.store.one("SELECT 1 FROM projects WHERE slug=?", slug) is None:
                    continue  # removed while it was checked: nothing is wrong
                logging.getLogger("decompdecomp").exception("stale file check failed for %s", slug)

    def _trials_folder(self) -> Path | None:
        workspace = getattr(self.net, "workspace", None)
        return Path(workspace) / ".decomp" / "trials" if workspace is not None else None

    def _note_trial(self, path: Path, before: str, after: str) -> None:
        """A trial's text is in `path` until its call puts `before` back or keeps it (trial_journal)."""
        if (folder := self._trials_folder()) is not None and before != after:
            trial_journal.note(folder, path, before, after)

    def recover_trials(self) -> list[Path]:
        """Put back the files a process stopped mid-trial left with its trial in them (trial_journal.recover)."""
        if (folder := self._trials_folder()) is None or not folder.is_dir():
            return []
        try:
            return trial_journal.recover(folder, _rewrite)
        except Exception:  # noqa: BLE001  recovery never stops the engine starting
            logging.getLogger("decompdecomp").exception("trial journal recovery failed")
            return []

    @trial_journal.journaled
    def attempt(self, agent: Agent, slug: str, function: str, source: str, keep: bool = True, prelude: str = "",
                quiet: int | None = None, comment: bool = False, *, background: bool = False) -> dict:
        if background and (keep or slug in self.net.links):
            raise NetworkError("Concurrent trials must restore unfinished source and run on the host project.")
        from . import attempt_workers

        with self.net.attempt_turn(agent, self._fn(slug, function)), attempt_workers.attempt(self.net):
            result = self._attempt_and_share(agent, slug, function, source, keep, prelude, quiet, comment,
                                           **({"background": True} if background else {}))
            for key in ('exact','new_match','adopted'):result.setdefault(key,False)
            return result

    def _attempt_and_share(self, agent: Agent, slug: str, function: str, source: str, keep: bool = True, prelude: str = "",
                           quiet: int | None = None, comment: bool = False, *, background: bool = False) -> dict:
        """`keep`: whether a version that doesn't match stays in the source file (an agent's work in progress) or
        is undone and kept only as the function's best attempt (autopilot's drafts). `prelude`: (decompdecomp's own
        tries) type definitions the code needs, placed after the file's includes. `quiet`: (the permuter's
        variants) recorded only when better than this score. A try that isn't kept holds the function only while
        it builds (twins' tries come unclaimed: a 30-minute claim each kept agents off them, then counted as given up).
        `comment`: (polishing) the comment right above the definition goes into the file, in place of the file's."""
        self.net.check_attempt_limit(agent, self._fn(slug, function))
        held = None if keep or background else self._hold_for_try(slug, function, agent)
        try:
            res = self._attempt(agent, slug, function, source, keep, prelude, quiet, comment,
                                **({"background": True} if background else {}))
        finally:
            if held is not None:
                with self.net.project_store(slug).tx() as db:
                    db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (held, agent.id))
        link = self.net.links.get(slug)
        if link is None or res["score"] is None:
            return res
        name = self._fn(slug, function)["name"]
        if res["matched"]:  # the host builds it in its own tree, against its own copy, and commits it for everyone
            res['host_confirmed'] = False
            try:
                verdict = link.attempt(agent, name, source)
            except NetworkError as e:
                res["text"] += f"\n⚠️ Not shared with the room yet: {e}"
                return res
            if verdict.get("matched"):
                res['host_confirmed'] = True
                res["text"] += "\nShared with the room: the host confirmed the match."
                threading.Thread(target=self._follow, args=(link,), daemon=True).start()
            else:
                res["text"] += ("\n⚠️ The room's host could not confirm this match in its tree (score "
                                f"{verdict.get('score')}): it may have changed since; this copy follows the host's.")
        else:
            fn = self._fn(slug, function)
            if fn["best_score"] is None or res["score"] <= fn["best_score"]:
                threading.Thread(target=self._report_best, args=(link, agent, name, source, res["score"]), daemon=True).start()
        return res

    def _hold_for_try(self, slug: str, function: str, agent: Agent) -> int | None:
        """Claim an open function nobody holds for one quick try; its id, or None (held already, or matched)."""
        fn = self._fn(slug, function)
        now = time.time()
        from .local_claims import expiry_ids
        store = self.net.project_store(slug)
        identities = expiry_ids(self.net, store)
        with store.tx() as db:
            self.net._expire_claims(db, **identities)
            current = db.execute("SELECT status FROM functions WHERE id=?", (fn["id"],)).fetchone()
            if current is None or current["status"] != "open" or db.execute("SELECT 1 FROM claims WHERE function_id=?", (fn["id"],)).fetchone():
                return None
            db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fn["id"], agent.id, now, now + 300))
        return fn["id"]

    @staticmethod
    def _follow(link) -> None:
        try:
            link.sync()
        except NetworkError:
            pass

    @staticmethod
    def _report_best(link, agent: Agent, name: str, source: str, score: int) -> None:
        try:
            link.call("/collab/best", agent, function=name, source=source, score=score)
        except NetworkError:
            pass

    _SYM_RENAME_CACHE: dict[str, tuple[int, int, dict[str, str]]] = {}
    _SYM_RENAME_RE = re.compile(r"\b(?:fn|lbl)_[0-9A-Fa-f]{8}\b")
    _SYM_LINE_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*\S+:0x([0-9A-Fa-f]{8});")

    @classmethod
    def _rewrite_stale_renamed_symbols(cls, fp: ForkProject, source: str) -> str:
        """Rewrite stale pre-rename fn_/lbl_XXXXXXXX placeholders using config/*/symbols.txt (mtime-cached)."""
        if not source or ("fn_" not in source and "lbl_" not in source):
            return source
        try:
            cfg_dir = fp.root / "config"
            if not cfg_dir.is_dir():
                return source
            sym_file = next(cfg_dir.glob("*/symbols.txt"), None)
            if not sym_file or not sym_file.is_file():
                return source
            st = sym_file.stat()
            key = str(sym_file)
            cached = cls._SYM_RENAME_CACHE.get(key)
            if cached and cached[0] == st.st_mtime_ns and cached[1] == st.st_size:
                rmap = cached[2]
            else:
                rmap = {}
                for line in sym_file.read_text(encoding="utf-8", errors="ignore").splitlines():
                    m = cls._SYM_LINE_RE.match(line)
                    if not m:
                        continue
                    name, addr = m.group(1), m.group(2).upper()
                    if name.startswith(("fn_", "lbl_")):
                        continue
                    rmap[f"fn_{addr}"] = name
                    rmap[f"lbl_{addr}"] = name
                cls._SYM_RENAME_CACHE[key] = (st.st_mtime_ns, st.st_size, rmap)
            if not rmap:
                return source
            return cls._SYM_RENAME_RE.sub(lambda m: rmap.get(m.group(0), m.group(0)), source)
        except OSError:
            return source

    def _place(self, proj, fp: ForkProject, unit, fn, source: str, names: list[str], comment: bool = False,
               prelude: str = "") -> tuple[str, str, Path, str]:
        """`source`'s definition written into its unit's source file as it is now: (the code, the file after,
        the file, the file before)."""
        source = self._rewrite_stale_renamed_symbols(fp, source)
        _, span = self._find(source, names)
        if span is None:
            raise NetworkError(f"send the complete definition of {names[0]} (with its body)")
        # with the comment right above it (what it does, from polishing): the file kept the definition only
        # Polishing's only: a twin's note or a decompiling agent's scratch comment replaced a forked decomp's own
        # doc comments, and piled up in its files
        if comment:
            span = (csource.comment_above(source, span[0]), span[1])
        code = source[span[0]:span[1]]
        commented = code.lstrip().startswith(("//", "/*"))
        if not unit.source:
            raise NetworkError(f"unit {unit.name} has no source file, so there's nowhere to write it")
        path = fp.safe_path(unit.source, write=True)
        try:
            before = path.read_text(errors="replace", encoding="utf-8")
        except OSError:
            before = ""
        includes, before_lines, after_lines = _around(source, span, before, unit.source)
        hit, old_span = self._find(before, names)
        base, carried = before, ""  # what the new definition goes into; what of the parked copy goes with it
        parked = self._hidden(fp, before, old_span[0]) if old_span else None
        if parked and (seen := self._seen_beside(fp, before, old_span, hit, names)):
            # a draft parked in `#ifdef` before the build's own definition in its `#else`: the one the build sees
            # is the one tried (the parked one taken out, a new one put in, the visible one stayed: defined twice)
            old_span, parked = seen, None
        if parked:
            # parked in an #if branch the build leaves out: written there, the compile was judged on other code,
            # and moved out with edit_file it was refused when it broke a matched neighbour (where whole-program
            # optimisation couples them), so an agent could do nothing with it. It goes where the build sees it,
            # without the parked copy: kept, the function is visible from then on; else the file is undone. Its
            # annotation (`// FUNCTION: 0x...`, often with the notes of earlier tries) comes along, and its
            # comment too unless the agent sent one
            lo = csource.comment_above(before, old_span[0])
            mark = csource.marker_above(before, lo)
            carried = before[mark:lo] + ("" if commented else before[lo:old_span[0]])
            base, old_span = before[:mark] + before[old_span[1]:], None
        pre, post = "".join(ln + "\n" for ln in before_lines), "".join(ln + "\n" for ln in after_lines)
        if old_span:
            lo, hi = old_span
            kept = ""  # the file's comment, when none was sent
            if commented:  # a new comment replaces the old one; without one, the file's stays
                lo = csource.comment_above(before, lo)
            if any(_PRAGMA.match(ln) for ln in before_lines + after_lines):  # a new wrapper replaces the old one
                above = csource.comment_above(before, lo)
                wrapped, hi = _pragmas_around(before, lo, hi)
                if not commented and wrapped < above:
                    kept = before[above:lo]
                lo = wrapped
            after = before[:lo] + pre + kept + code.rstrip("\n") + "\n" + post + before[hi:]
        else:
            placed = pre + carried + code.rstrip("\n") + "\n" + post
            after = self._insert_in_order(proj, fp, unit, fn, base, placed)
            if base is not before and (span := self._find(after, names)[1]) and self._hidden(fp, after, span[0]):
                after = base.rstrip("\n") + "\n\n" + placed  # (its neighbours are parked too: after them all)
        after = _with_includes(after, includes, prelude)
        return code, after, path, before

    def _direct_compile_cmd(self, fp: ForkProject, unit) -> list[str] | None:
        """Cached direct MWCC compiler command for lock-free temp-file trials (ninja -t commands)."""
        if unit.base is None or not unit.source:
            return None
        build_ninja = fp.root / "build.ninja"
        if not build_ninja.exists():
            return None
        try:
            mtime = build_ninja.stat().st_mtime_ns
        except OSError:
            return None
        rel_base = os.path.normpath(os.path.relpath(unit.base, fp.root))
        cache_key = (str(fp.root), rel_base)
        with self._mlock:
            hit = self._direct_cmds.get(cache_key)
        if hit is not None and hit[0] == mtime:
            return hit[1]
        argv: list[str] | None = None
        try:
            code, lines, _ = fp._execute(["ninja", "-t", "commands", rel_base], lambda *_: None, 15, None)
            if code == 0:
                mwcc_lines = [ln.strip() for ln in lines if "mwcceppc.exe" in ln]
                if mwcc_lines:
                    compile_part = mwcc_lines[-1].split("&&")[0].strip()
                    parsed = shlex.split(compile_part)
                    if ("-c" in parsed and "-o" in parsed
                            and parsed[parsed.index("-c") + 1:parsed.index("-c") + 2] == [unit.source]):
                        argv = parsed
        except (OSError, subprocess.SubprocessError, ValueError):
            argv = None
        with self._mlock:
            self._direct_cmds[cache_key] = (mtime, argv)
            self._direct_cmds.move_to_end(cache_key)
            while len(self._direct_cmds) > MAX_DIRECT_CMDS:
                self._direct_cmds.popitem(last=False)
        return argv

    def _direct_trial_attempt(self, agent, fp, console, unit, fn, symbol, source, names, code, after, path,
                              protected, quiet, diagnostic):
        """Try a private object under the ordinary source and unit locks, without changing the project files."""
        from ..compiler import _slot

        template = self._direct_compile_cmd(fp, unit)
        if template is None or unit.target is None:
            return None
        with tempfile.TemporaryDirectory(prefix="decomp-trial-") as td:
            td_path = Path(td)
            tmp_src = td_path / path.name
            tmp_src.write_text(after, encoding="utf-8")
            argv: list[str] = []
            i = 0
            while i < len(template):
                tok = template[i]
                if tok == "-MMD":
                    i += 1
                elif tok == "-c" and i + 1 < len(template):
                    argv += ["-i", str((fp.root / template[i + 1]).parent), "-c", str(tmp_src)]
                    i += 2
                elif tok == "-o" and i + 1 < len(template):
                    argv += ["-o", str(td_path)]
                    i += 2
                else:
                    argv.append(tok)
                    i += 1
            tmp_obj = td_path / f"{path.stem}.o"
            with _slot():
                ok, _ = fp.run(argv, log=lambda *_: None, timeout=120)
            if not ok or not tmp_obj.is_file():
                return None  # Only the normal project build can report a definitive failure.
            try:
                d = objdiff.diff(unit.target, tmp_obj, symbol, cwd=fp.root, options=fp.diff_options(unit))
            except (ObjdiffError, ForkError):
                return None
            if (d.matched and not diagnostic) or any((d.unit_scores.get(n) or 0) < 100 for n in protected if n):
                return None  # Repeat through the normal judge for commits or protected-function failures.
            if quiet is None:
                d.rows = with_constant_values(d.rows, console, fp)
                self.net.keep_diff(agent.id, fn["id"], d.rows, objdiff.LEGEND)
            from decomprepair import repair_localisation

            from ..source_lines import annotate, mismatches, render_candidate
            from . import imported_output

            _, span = self._find(after, names)
            mapped_source = after[span[0]:span[1]] if span else ''
            mapped = (mismatches(tmp_obj.read_bytes(), symbol, d.rows, mapped_source, filename=tmp_src.name,
                                 first_line=after[:span[0]].count('\n') + 1)
                      if span else annotate(d.rows, [], [], mapped_source))
            line_note = render_candidate(mapped, mapped_source, source)
            compiled_output = imported_output.read(tmp_obj, symbol)
            evidence = {"compiled_output": compiled_output, "exact": bool(d.matched), "new_match": False,
                        "adopted": False}
            locations = repair_localisation.rebase(source, mapped_source, mapped)
            if locations:
                evidence["repair_locations"] = locations
            pct = d.match_percent if d.match_percent is not None else 0.0
            score = max(1, len(d.literals)) if d.literals else scaled(pct, fn["n_insns"])
            if diagnostic:
                return {**evidence,
                        "text": ("MATCH! diagnostic only" if d.matched else f"score {score} ({pct:.1f}%)")
                                + "; source restored.",
                        "score": score, "matched": d.matched, "percent": pct, "rows": d.rows, "line_note": line_note}
            if quiet is None or score < quiet:
                handoff = agent_notes.project_inputs(fp, unit, fn) if quiet is None else None
                self.net._record(fn, agent, score, code, 0, compiled=True, mismatch_rows=d.rows, handoff_inputs=handoff)
            return {**evidence, "text": f"{percent_text(pct)} match (score {score}); not kept in {unit.source}",
                    "score": score, "matched": False, "percent": pct}

    def _attempt(self, agent: Agent, slug: str, function: str, source: str, keep: bool = True, prelude: str = "",
                 quiet: int | None = None, comment: bool = False, diagnostic: bool = False, *,
                 background: bool = False, exact_only: bool = False) -> dict:
        proj, fp, cfg = self.get(slug)
        fn = self._fn(slug, function)
        meta = self._meta(fn)
        if len(source) > 64 * 1024:
            raise NetworkError("source too large")
        if _CHEAT.search(_strip_comments(source)):
            raise NetworkError("inline assembly, asm functions and asm includes aren't allowed: a match has to come from C/C++")
        names = self._names(meta, fn)
        _, span = self._find(source, names)
        console = consoles.get(cfg.get("platform"))
        version = (fp.manifest or {}).get("version") or cfg.get("version")
        structor = None
        if span is None and console.names_structors and not meta.get("demangled") and "::" in (meta.get("real") or "::"):
            # a constructor or destructor of a class the agent named (CFoo::~CFoo for func_004A86D0) becomes the
            # function's real name below, which the build pairs with the original: a class's constructor and
            # destructor are at two addresses, and can't both be named after the class. One named so before (a
            # real name with "::") may be renamed: the agent's class has another name now
            if (structor := csource.structor(source)) is not None:
                given = console.real_names(fp, version).get(meta.get("symbol") or fn["name"])
                names = [structor, *names, *([given] if given else [])]
                _, span = self._find(source, names)
        if span is None:
            raise NetworkError(f"send the complete definition of {names[0]} (with its body)")
        unit = fp.unit(fn["unit"])
        if not unit.source:
            raise NetworkError(f"unit {unit.name} has no source file, so there's nowhere to write it")
        symbol = meta.get("symbol") or fn["name"]
        linked = fp.source_is_linked(unit)  # the game is built from this file: changes must keep it identical
        with self._tree(proj).exclusive() if linked else self._tree(proj).shared(), self._unit_lock(proj, unit.name):
            fn = self._fn(slug, function)
            previous = self._current_source(fp, fn, comment=True) if fn['status'] == 'matched' else None
            if exact_only and (fn['status'] != 'open' or source != fn['best_source']):
                return {"matched": False, "score": None}
            if not keep and not diagnostic and fn['status'] == 'matched':
                return {"text": f"{fn['name']} is already matched.", "matched": False, "score": None}
            code, after, path, before = self._place(proj, fp, unit, fn, source, names, comment, prelude)
            from .local_claims import expiry_ids
            store = self.net.project_store(slug)
            identities = expiry_ids(self.net, store)
            with store.tx() as db:  # claim bookkeeping, as for ROM projects
                self.net._expire_claims(db, **identities)
                claim = db.execute("SELECT agent_id FROM claims WHERE function_id=?", (fn["id"],)).fetchone()
                if not background and claim is not None and claim["agent_id"] != agent.id:
                    raise NetworkError(f"{fn['name']} is claimed by {self.net._agent_name(claim['agent_id'])}")
                now = time.time()
                if not background:
                    if claim is None and fn["status"] != "matched":
                        self.net._open_claim(db, fn, agent, now, proj)
                    elif claim is not None:
                        db.execute("UPDATE claims SET expires_at=? WHERE function_id=?",
                                   (now + self.net.claim_ttl, fn["id"]))
            # What matches in the file as it is now is what this change must keep (not the database's idea of it,
            # which a change outside decompdecomp or a different measurement can leave behind)
            scores, builds = self._baseline(proj, fp, unit, before)
            held = self._held(proj, unit.name, before)
            if scores is not None:
                self._apply_scores(proj, unit.name, scores, text=before, via="unit diff before a compile")
                protected = {n for n, pct in scores.items()
                             if n != symbol and n not in held and pct is not None and pct >= 100}
                was_matched = (scores.get(symbol) or 0) >= 100 and symbol not in held
            else:
                protected = {n for n, pct in (self._last_scores(proj, unit) or {}).items()
                             if n != symbol and n not in held and pct is not None and pct >= 100}
                was_matched = fn["status"] == "matched"
            if was_matched and not keep and not diagnostic:
                return {"text": f"{fn['name']} is already matched.", "matched": False, "score": None}
            if not keep and not linked and not structor and not exact_only:
                direct = self._direct_trial_attempt(agent, fp, console, unit, fn, symbol, source, names, code, after, path,
                                                    protected, quiet, diagnostic)
                if direct is not None:
                    return direct
            # the same file as an earlier compile of this function made, nothing it depends on changed since: that
            # compile's result, not another build
            agents_try = keep and quiet is None and not was_matched and not structor
            if agents_try:
                from ..candidate_scope import key as build_scope

                # The unit, build controls, target and headers may change outside the app.
                harness = "".join(p.read_text(errors="replace", encoding="utf-8")
                                  for p in sorted((fp.root / "harness").glob(f"{unit.name}.*.cpp")))
                key = self.net.compile_key(fn, unit.name, after, harness, build_scope(self.net, proj, fn),
                                           verbatim=True)
                if (again := self.net.repeat_of(key, agent, fn)) is not None:
                    return again
            renamed: dict[Path, str] = {}
            if structor:
                try:
                    with self._build_locks[proj["id"]]:  # builds read the config
                        renamed = console.rename_symbol(fp, version, fn["name"], structor)
                except ForkError as e:
                    raise NetworkError(f"{structor} can't be {fn['name']}'s name: {e}") from None

            def unname() -> None:
                """The config as it was: a name left behind would keep another function from being that class's
                constructor (an agent's wrong address). Nothing renamed (nearly every try): no wait for the build
                lock, which a run of the project's builds holds; each of the permuter's tries waited for the next
                run here, writing nothing."""
                if not renamed:
                    return
                with self._build_locks[proj["id"]]:
                    for p, t in renamed.items():
                        p.write_text(t, encoding="utf-8")

            committed = [unit.source, *(p.relative_to(fp.root).as_posix() for p in renamed)]
            _rewrite(path, after)
            self._note_trial(path, before, after)

            def remembered(text: str, score: int | None, kept: bool = True) -> str:
                """A result as repeat_of gives it back later (agents' tries only), plus the note when this variant
                only reproduces an earlier score of the claim."""
                if not agents_try:
                    return text
                if kept:
                    self.net.remember_compile(key, agent, fn, text, score)
                return text + self.net.same_score_and_seen_note(fn["id"], agent.id, score, code, project_id=fn["project_id"])

            def undo() -> None:
                _rewrite(path, before)
                unname()
                if (proj["id"], unit.name) in self._trials and scores is not None and not renamed and not linked:
                    self._trials[(proj["id"], unit.name)] = True  # (a run of tries: built once, at its end)
                    return
                if self._build_unit(proj, fp, unit)[0]:
                    if scores is not None:
                        self._keep_scores(proj, unit, before, scores)
                    if linked:
                        self._verify(proj, fp)

            def left_behind() -> None:
                """The file as it was, when the build or diff raised instead of returning: a job cancelled while it
                waited (as at shutdown) left the try in the file. Four of one game's files kept a saved draft placed
                without its declarations that way, and broke every build of them after."""
                _rewrite(path, before)
                unname()

            handoff_inputs = agent_notes.project_inputs(fp, unit, fn) if quiet is None and not diagnostic else None
            try:
                ok, log = self._build_unit(proj, fp, unit)
            except BaseException:
                left_behind()
                raise
            if not ok and (broken := fp.build_problem()) is not None:
                # the build itself is broken, not the agent's code: nothing recorded or counted, and the project
                # is set up again in the background (one project spent five compiles on a build.ninja whose python
                # was in another home, then the sessions quit)
                _rewrite(path, before)
                unname()
                threading.Thread(target=self.preflight, args=(slug,), daemon=True, name=f"preflight-{slug}").start()
                return {"text": f"❌ The project's build is broken, not your code: {broken}. Your change was undone, "
                                "and nothing was recorded or counted. decompdecomp is setting the project up again; "
                                "don't compile until it's fixed: end your session here.", "score": None,
                        "matched": False}
            if not ok:
                undo()
                if quiet is None:
                    self.net._record(fn, agent, None, code, 0)
                why = "" if builds else ("\n(The file didn't build before your change either, so the error may be in "
                                         "other code of the file: fix that with edit_file.)")
                return {"text": f"❌ BUILD ERROR (your change was undone){why}\n{log[-3000:]}", "score": None,
                        "matched": False}
            try:
                d = self._attempt_diff(fp, unit, symbol)
            except (ObjdiffError, ForkError) as e:
                undo()
                return {"text": f"❌ objdiff couldn't compare (your change was undone): {e}", "score": None, "matched": False}
            except BaseException:
                left_behind()
                raise
            if quiet is None:
                d.rows = with_constant_values(d.rows, consoles.get(cfg.get("platform")), fp)
                self.net.keep_diff(agent.id, fn["id"], d.rows, objdiff.LEGEND)
            broken = sorted(n for n in protected if n and (d.unit_scores.get(n) or 0) < 100)
            if broken:
                undo()
                # the function's own result still counts: where whole-program optimisation (or inlining) makes a
                # function's code change how its neighbours compile, a draft short of exact breaks them, and without
                # its score an x86 game's agents parked drafts behind #if flags and rebuilt by hand to measure them
                own = None
                if d.match_percent is not None:
                    own = max(1, len(d.literals)) if d.literals else scaled(d.match_percent, fn["n_insns"])
                if quiet is None:  # an attempt, never the best: release puts the best back in the file
                    self.net._record(fn, agent, own, code, 0, compiled=True, best=False, mismatch_rows=d.rows, handoff_inputs=handoff_inputs)
                listed = ", ".join(broken[:8])
                if own is None:
                    text = (f"❌ REJECTED and undone: your change breaks matched function(s) {listed}. Check you "
                            "replaced the right definition (overloads?) and didn't change shared code.")
                elif d.matched:
                    text = (f"❌ REJECTED and undone: your change breaks matched function(s) {listed}, though "
                            f"{fn['name']} itself matches. What changed them is how it's declared or what else you "
                            "sent (its calling convention, static or inline, a shared declaration): check you "
                            "replaced the right definition (overloads?).")
                else:
                    text = (f"❌ REJECTED and undone: your change breaks matched function(s) {listed}. {fn['name']} "
                            f"itself came out at {percent_text(d.match_percent)} (score {own}): recorded as an "
                            f"attempt, not kept in {unit.source}. If they changed only because of how {fn['name']} "
                            "compiles into them (inlined, or whole-program optimisation choosing registers across "
                            f"functions), they match again once {fn['name']} matches exactly: work from the diff "
                            "below. Otherwise check you replaced the right definition (overloads?) and didn't change "
                            f"shared code.\n{d.render()}")
                return {"text": remembered(text, own), "score": None, "held_score": own, "matched": False,
                        "broken": broken}
            if linked and (d.matched or fp.image_verification() is not None) and not (ok := self._verify(proj, fp))[0]:
                undo()
                if quiet is None:
                    self.net._record(fn, agent, None, code, 0, compiled=True)
                return {"text": f"❌ REJECTED and undone: {unit.source} is linked into the game, and with your change "
                                f"the game no longer builds byte for byte:\n{_tail(ok[1])}", "score": None,
                        "matched": False}
            from ..source_lines import render_candidate
            mapped, mapped_source = self._source_mismatches(fp, unit, fn, d.rows)
            line_note = render_candidate(mapped, mapped_source, source)
            from decomprepair import repair_localisation

            from . import imported_output
            compiled_output=imported_output.read(unit.base,symbol)
            evidence={'compiled_output':compiled_output,'exact':bool(d.matched),'new_match':False,'adopted':False}
            locations=repair_localisation.rebase(source,mapped_source,mapped)
            if locations:evidence['repair_locations']=locations

            pct = d.match_percent if d.match_percent is not None else 0.0
            score = max(1, len(d.literals)) if d.literals else scaled(pct, fn["n_insns"])
            matched = d.matched
            if diagnostic or (exact_only and not matched):
                undo()
                return {**evidence,'text': ('MATCH! diagnostic only' if matched else f'score {score} ({pct:.1f}%)')+'; source restored.',
                        'score':score,'matched':matched,'percent':pct,'rows':d.rows,'line_note':line_note}
            if not matched and not keep and not was_matched:  # tried, not kept: the file stays as it was
                undo()
                if quiet is None or score < quiet:
                    self.net._record(fn, agent, score, code, 0, compiled=True, mismatch_rows=d.rows, handoff_inputs=handoff_inputs)
                return {**evidence,"text": f"{percent_text(pct)} match (score {score}); not kept in {unit.source}", "score": score,
                        "matched": False, "percent": pct}
            best = fn["best_score"]
            if (not matched and not was_matched and d.match_percent is not None and best is not None
                    and fn["best_source"] and score > best):
                # worse than the best so far: the file keeps what it had, so it never ends on a worse variant than
                # the one the notes and the brief call the best (an agent found its 91.8% try there, not its 92.3%)
                undo()
                if quiet is None:
                    self.net._record(fn, agent, score, code, 0, compiled=True, mismatch_rows=d.rows, handoff_inputs=handoff_inputs)
                stall = self.net.stall_note(fn["id"], agent.id)
                text = remembered(f"{percent_text(pct)} match (score {score}), worse than the best so far (score "
                                  f"{best}), so {unit.source} keeps what it had; your attempt is recorded.\n"
                                  f"{d.render()}{line_note}", score)
                return {**evidence,"text": text + stall, "score": score, "matched": False, "percent": pct}
            self._keep_scores(proj, unit, after, d.unit_scores)
            self._hold(fn, code if d.literals else None)
            if was_matched:  # a rewrite of a matched function must keep matching
                if quiet is None:  # a polishing helper's compiles count too (not as a match)
                    self.net._record(fn, agent, score, code, 0)
                if not matched:
                    undo()
                    why = "loads other constants" if d.literals else f"is {percent_text(pct)}"
                    return {"text": f"❌ {fn['name']} already matches; your version {why}, so the matching one was "
                                    "kept. Call claim_function for a function that still needs work.",
                            "score": score, "matched": False}
                if " ".join(code.split()) != " ".join((previous or "").split()):
                    self._kept_as_history(fn, agent, previous, polishing=comment)
                self._commit_paths(proj, fp, committed, f"Tidy {meta.get('demangled') or symbol} (still matches)\n\n"
                                                        f"Edited by {agent.name} with decompdecomp.")
                return {**evidence,"text": f"✅ {fn['name']} still matches; your tidier version is committed.{_renamed_note(d)}",
                        "score": 0, "matched": True, "adopted": True}
            self.net._record(fn, agent, score, code, 0, matched=matched, mismatch_rows=d.rows, handoff_inputs=handoff_inputs)
            self._apply_scores(proj, fn["unit"], d.unit_scores, skip=fn["id"], agent=agent, text=after,
                               via=f"unit diff after a compile of {fn['name']}")
            self._remember(proj, fp, unit, d)
            if matched:
                self._commit_paths(proj, fp, committed, f"Match {meta.get('demangled') or symbol}\n\n"
                                                        f"Decompiled by {agent.name} with decompdecomp.")
                return {**evidence,"text": f"✅ MATCH! {fn['name']} is 100% identical to the original. Committed to git in the "
                                f"project. Call claim_function for the next one.{_renamed_note(d)}"
                                f"{self.net.dependents_note(fn['id'], project_id=fn['project_id'])}"
                                f"{self._file_done(slug, proj, fp, unit, d.unit_scores, agent)}", "score": 0,
                        "matched": True, "new_match": True, "adopted": True}
        stall = self.net.stall_note(fn["id"], agent.id)
        found = self._unresolved_lines(fp, meta, fn, unit, code) + self._convention_warning(fp, meta, fn, unit)
        missing = ((self._missing_note(unit, fn) if d.match_percent is None else "")
                   + ("\n\n" + "\n".join(found) if found else ""))
        if d.literals:
            text = f"score {score} (0 = identical). {d.literals_note()}{missing}"
        else:
            text = f"{percent_text(pct)} match (score {score}; 0 = identical).\n{d.render()}{line_note}{missing}"
        return {**evidence,"text": remembered(text, score) + stall, "score": score, "matched": False, "adopted": True}

    def _kept_as_history(self, fn, agent: Agent, previous: str | None, *, polishing: bool) -> None:
        """A matched function's file took a new exact source: the one it had stays among the attempts, and unless this
        is polishing (which marks the function readable itself) the function is unpolished again, as in ROM mode
        (Network._replace_match)."""
        store = self.net.project_store(fn["project_id"])
        with store.tx() as db:
            self.net.keep_matching_history(db, fn, previous or fn["matched_source"])
            if not polishing:
                db.execute("UPDATE functions SET readable=0, unpolished_source=NULL WHERE id=?", (fn["id"],))
                self.net._event(db, fn["project_id"], agent.id, "rematch", fn["name"])

    def try_compiler(self, agent: Agent, slug: str, function: str, compiler: str, flags: str = "",
                     source: str = "", keep_match: bool = True) -> str:
        """A function's C built with another of its console's compilers, where the project lets each source file have
        its own (Console.file_compiler: a DS game mixes CodeWarrior versions, issue #23). Judged as an attempt that
        isn't kept: a version it matches with stays the file's, committed, and only when the file's other matched
        functions still match (the attempt's own rule); otherwise the file keeps its compiler and nothing is
        recorded. "all": the file's own compiler first (C that matches with it needs no switch), then the others,
        nearest versions first, until one matches or TRY_ALL_SECONDS pass (on the DS demo, C that matched with its
        own 2.0sp1p5 moved its file to 2.0/base when the own one was skipped and the oldest went first)."""
        proj, fp, cfg = self.get(slug)
        console = consoles.get(cfg.get("platform"))
        fn = self._fn(slug, function)
        unit = fp.unit(fn["unit"])
        own = console.file_compiler(fp, unit.source) if unit.source else None
        if own is None:
            raise NetworkError("a fork builds with its project's own compilers")
        if self.net.links.get(slug) is not None:  # a guest's tree follows the host's: its build is the host's to change
            raise NetworkError("in a room, the host's project decides each file's compiler: try_compiler works there")
        if flags.strip():
            raise NetworkError("this project's flags are its build's own: try_compiler changes only the file's compiler")
        if fn["status"] == "matched":
            raise NetworkError(f"{fn['name']} already matches with {own}")
        known = [c.id for c in console.project_compilers(fp, cfg)]  # (a 32-bit game's 32-bit ones, a 64-bit game's 64-bit)
        current = compiler.strip().lower() == "current"
        if current:
            compiler = own
        if compiler.strip().lower() == "all":
            wanted = sorted(known, key=lambda c: abs(known.index(c) - known.index(own))) if own in known else known
        else:
            wanted = [compiler.strip()]
        if wanted[0] not in known:
            raise NetworkError(f"{wanted[0]!r} isn't one of this platform's compilers: {', '.join(known)}")
        if wanted == [own] and not current:
            raise NetworkError(f"{unit.source} is built with {own} already")
        source = source.strip() or self.net._source_of(fn) or ""
        if not source:
            raise NetworkError(f"{fn['name']} has no attempt yet: pass the C as source")
        linked = fp.source_is_linked(unit)
        tried, kept, changed = [], None, False
        until = time.monotonic() + TRY_ALL_SECONDS
        held = self._hold_for_try(slug, function, agent)  # a function nobody holds is held only while it's tried
        try:
            with self._tree(proj).exclusive() if linked else self._tree(proj).shared(), self._unit_lock(proj, unit.name):
                try:
                    # what matches with the file's own compiler, measured before it changes: what every try must keep
                    self._baseline(proj, fp, unit, (fp.root / unit.source).read_text(errors="replace", encoding="utf-8"))
                    for c in wanted:
                        if tried and time.monotonic() > until:
                            break
                        if c != own:
                            with self._build_locks[proj["id"]]:  # (a build reads the map)
                                rel = console.set_file_compiler(fp, unit.source, c)
                            changed = True
                        res = self._attempt(agent, slug, function, source, keep=False, quiet=0, **({"diagnostic":True} if not keep_match else {}))
                        if c != own and (not res["matched"] or not keep_match):  # (a kept match needs no hand-off)
                            profile_attempts.keep(self.net, proj, fn, c, console.file_flags(fp, unit.source),
                                                  res.get("held_score", res["score"]), source)
                        if res["matched"] and c == own:
                            return f"{c}: {res['text']}\nThat's {unit.source}'s own compiler: nothing to switch."
                        if res["matched"]:
                            if not keep_match:
                                return f"{c}: {res['text']}\nDiagnostic only; the original file compiler is restored."
                            kept = c
                            self.net.bump_generation(proj["id"])  # (earlier compiles of the file aren't repeats)
                            self._commit(proj, fp, rel, f"Build {unit.source} with {c}\n\n{fn['name']} matches with "
                                                        f"it (found by {agent.name} with decompdecomp).")
                            self.net.filecompilers.tried(slug, unit.source, c)  # (the range checks around it)
                            return f"{c}: {res['text']}\n{unit.source} is built with {c} from now on."
                        if res.get("broken"):  # the file's other functions need its own compiler
                            res["text"] = (f"the file's matched {', '.join(res['broken'][:8])} no longer match with it. "
                                           f"If {fn['name']} needs it, give it a file of its own first (split_file)")
                        tried.append(f"{c}: {res['text']}" if len(wanted) == 1 else f"{c}: {res['text'].split(chr(10))[0]}")
                finally:
                    if changed and kept is None:
                        with self._build_locks[proj["id"]]:
                            console.set_file_compiler(fp, unit.source, own)
                        self._build_unit(proj, fp, unit)  # the file's object is its own compiler's again
        finally:
            if held is not None:
                with self.net.project_store(slug).tx() as db:
                    db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (held, agent.id))
        if len(wanted) == 1:
            return f"{tried[0]}\n{unit.source} stays with {own}."
        left = wanted[len(tried):]
        return (f"No compiler matches {fn['name']}; {unit.source} stays with {own}.\n" + "\n".join(tried)
                + (f"\nNot tried yet (time ran out): {', '.join(left)}. Try them by name." if left else ""))

    def search_flags(self, agent: Agent, slug: str, function: str, compiler: str = "", source: str = "",
                     flags: str = "") -> str:
        """search_flags where each source file has flags of its own (Console.file_flags: PC's and Xbox's, every
        Visual C++ flag that changes code, consoles/pc/clflags.py): the function's C built with each variant of its
        file's flags (Console.flag_variants: the agent's `flags`, else the console's sweep), judged as an attempt that
        isn't kept, until TRY_ALL_SECONDS pass. A variant it matches with stays the file's, committed, when the file's
        other matched functions still match (the attempt's own rule); otherwise the file keeps its flags and nothing
        is recorded."""
        proj, fp, cfg = self.get(slug)
        console = consoles.get(cfg.get("platform"))
        fn = self._fn(slug, function)
        unit = fp.unit(fn["unit"])
        own = console.file_flags(fp, unit.source) if unit.source else None
        if own is None:
            raise NetworkError("a fork builds with its project's own compilers and flags")
        if compiler.strip():
            raise NetworkError("search_flags tries the file's flags with its own compiler: try_compiler tries others")
        if self.net.links.get(slug) is not None:
            raise NetworkError("in a room, the host's project decides each file's flags: search_flags works there")
        if fn["status"] == "matched":
            raise NetworkError(f"{fn['name']} already matches with {unit.source}'s flags")
        variants = console.flag_variants(own, fp, unit.source, flags)  # (named ones checked before anything builds)
        if flags.strip() and len(variants) == 1:
            raise NetworkError(f"{unit.source} is built with {flags.strip()} already")
        source = source.strip() or self.net._source_of(fn) or ""
        if not source:
            raise NetworkError(f"{fn['name']} has no attempt yet: pass the C as source")
        shown = lambda flags: " ".join(flags) or "(the project's flags only)"  # noqa: E731
        linked = fp.source_is_linked(unit)
        results, kept, changed, done = [], None, False, 0
        until = time.monotonic() + TRY_ALL_SECONDS
        held = self._hold_for_try(slug, function, agent)
        try:
            with self._tree(proj).exclusive() if linked else self._tree(proj).shared(), self._unit_lock(proj, unit.name):
                try:
                    self._baseline(proj, fp, unit, (fp.root / unit.source).read_text(errors="replace", encoding="utf-8"))
                    for variant in variants:
                        if done and time.monotonic() > until:
                            break
                        done += 1
                        if variant != own:
                            with self._build_locks[proj["id"]]:  # (a build reads the flags)
                                rel = console.set_file_flags(fp, unit.source, variant)
                            changed = True
                        res = self._attempt(agent, slug, function, source, keep=False, quiet=0)
                        if res["matched"] and variant == own:
                            return f"{res['text']}\nThat's with {unit.source}'s own flags: nothing to change."
                        if res["matched"]:
                            kept = variant
                            self.net.bump_generation(proj["id"])  # (earlier compiles of the file aren't repeats)
                            self._commit(proj, fp, rel, f"Build {unit.source} with {shown(variant)}\n\n{fn['name']} "
                                                        f"matches with them (found by {agent.name} with decompdecomp).")
                            return f"{shown(variant)}: {res['text']}\n{unit.source} is built with them from now on."
                        why = "breaks the file's matched functions" if res.get("broken") else \
                            "doesn't build" if res["score"] is None else f"score {res['score']}"
                        if variant != own:
                            profile_attempts.keep(self.net, proj, fn, console.file_compiler(fp, unit.source) or "",
                                                  variant, res.get("held_score", res["score"]), source)
                        results.append((res["score"] if res["score"] is not None and not res.get("broken") else None,
                                        variant, why))
                finally:
                    if changed and kept is None:
                        with self._build_locks[proj["id"]]:
                            console.set_file_flags(fp, unit.source, own)
                        self._build_unit(proj, fp, unit)  # the file's object is its own flags' again
        finally:
            if held is not None:
                with self.net.project_store(slug).tx() as db:
                    db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (held, agent.id))
        results.sort(key=lambda r: (r[0] is None, r[0] or 0))
        lines = [f"- {why:>8}  {shown(variant)}" + ("   <- the file's flags" if variant == own else "")
                 for _, variant, why in results]
        best = results[0] if results else None
        verdict = ("The flags aren't the problem: the file's are as good as any." if best and best[1] == own else
                   "Other flags come closer, but none matches: look at the C again first.")
        # what wasn't tried, as what each adds to the file's flags: the agent names them (flags="...")
        left = [" ".join(f for f in v if f not in own) or f"without {' '.join(f for f in own if f not in v)}"
                for v in variants[done:]]
        return (f"{len(results)} flag variants for {fn['name']} in {unit.source} (lower is better), none matches:\n"
                + "\n".join(lines) + "\n" + verdict
                + (f"\nNot tried yet (time ran out): {', '.join(left)}. Name the ones worth trying: "
                   f"search_flags(function, flags=\"...\")." if left else ""))

    # ------------------------------------------------------------------ autopilot

    def autopilot_prepare(self, slug: str, *, all_units=False, stop=None, progress=None) -> list[int]:
        """The open functions autopilot tries in a ready project, smallest first. Raises NetworkError
        when it can't run here. A console with drafts of its own (Console.own_drafts: PC) needs no m2c: its exact
        drafts come from the code, its others from Ghidra when it's installed."""
        proj, fp, cfg = self.get(slug)
        if not cfg.get("ready"):
            raise NetworkError("finish setting the project up first")
        console = consoles.get(cfg.get("platform"))
        rows = self.net.project_store(slug).all("SELECT id, name, unit, meta FROM functions WHERE project_id=? "
                                                "AND status='open' ORDER BY n_insns, id", proj["id"])
        if console.own_drafts:
            if (rel := console.prepare_drafts(fp)):
                self._commit(proj, fp, rel, "Add the types machine drafts use\n\nWritten by decompdecomp's autopilot.")
        elif not drafts.supported(cfg.get("platform") or ""):
            raise NetworkError("autopilot needs machine drafts, and m2c cannot read this console's code "
                               "(it has no 64-bit PowerPC target): helpers still work on it without drafts")
        no_m2c = not console.own_drafts and toolchains.installed("m2c") is None
        if cfg.get("origin") != "scratch" and not cfg.get('rom_reference'):
            if no_m2c:
                raise NetworkError("autopilot needs m2c, the draft decompiler: install it in Setup")
            from ..forks.scaffold import prepare

            # Refresh reference evidence before deciding which source-less units need C.
            if all_units and not (stop is not None and stop.is_set()):
                if progress is not None:
                    progress('Checking reference objects')
                if not (stop is not None and stop.is_set()):
                    self.sync(slug)
            eligible = None
            reported_sdk_units = set()
            while stop is None or not stop.is_set():
                if all_units:
                    eligible = {r['unit'] for r in self.net.project_store(slug).all(
                        "SELECT DISTINCT unit FROM functions WHERE project_id=? AND status='nosource' "
                        "AND COALESCE(json_extract(meta,'$.set_aside'),0)=0 "
                        "AND json_extract(meta,'$.asm_code') IS NULL AND json_extract(meta,'$.asm_twin') IS NULL",
                        proj['id']) if r['unit']}
                    # A single generated C file makes every unresolved function in a
                    # unit open. Hold mixed SDK units until each body is identified;
                    # otherwise the remaining SDK routines become game candidates.
                    sdk_units = {r['unit'] for r in self.net.project_store(slug).all(
                        "SELECT DISTINCT unit FROM functions WHERE project_id=? AND status='asm' "
                        "AND json_extract(meta,'$.verified_assembly.kind')='sdk'", proj['id']) if r['unit']}
                    held_sdk_units = eligible & sdk_units
                    if progress is not None:
                        for unit_name in sorted(held_sdk_units - reported_sdk_units):
                            progress(f'Deferred {unit_name}: it contains verified SDK assembly; review its other functions first.')
                    reported_sdk_units.update(held_sdk_units)
                    eligible -= sdk_units
                with self._tree(proj).exclusive(), self._build_locks[proj["id"]]:
                    if all_units:
                        made = prepare(fp, log=progress or (lambda *_: None), stop=stop, units=eligible)
                    else:
                        made = prepare(fp)
                if made:
                    self.sync(slug)
                    if progress is not None:
                        progress(None, len(made))
                if not all_units or len(made) < 32:
                    break
            rows = self.net.project_store(slug).all("SELECT id FROM functions WHERE project_id=? AND status='open' ORDER BY n_insns, id",
                                      proj["id"])
            if not rows and eligible != set() and not (stop is not None and stop.is_set()):
                raise NetworkError("No writable C candidates are available. This imported project's build needs C scaffolding before Autopilot can try drafts.")
            return [r["id"] for r in rows]
        # m2c reads the assembly a project keeps for its undecompiled functions. A ds-decomp project has none: its
        # sources are the delinked code as comments, so every draft would fail and autopilot would still commit
        # the macros (#232). Say so before writing anything, and let the helpers have the project.
        if not console.own_drafts and rows and self._draft_asm(fp, rows) is None:
            raise NetworkError("Autopilot needs machine drafts, and this project keeps no assembly for m2c to read "
                               "(a ds-decomp project): helpers still work on it.")
        if no_m2c:
            raise NetworkError("autopilot needs m2c, the draft decompiler: install it in Setup")
        if not console.own_drafts and not cfg.get('rom_reference') and drafts.add_m2c_macros(fp.root / "include" / "common.h"):  # projects made before autopilot ran on them
            self._commit(proj, fp, "include/common.h", "Add the macros machine drafts use\n\nWritten by decompdecomp's autopilot.")
        rows = self.net.project_store(slug).all("SELECT id FROM functions WHERE project_id=? AND status='open' ORDER BY n_insns, id",
                                  proj["id"])
        return [r["id"] for r in rows]

    def _draft_asm(self, fp: ForkProject, rows) -> Path | None:
        """The assembly file of the first of these open functions that has one (forks/drafts.py's lookup), or None
        when the project keeps no assembly for m2c to read."""
        sources: dict[str | None, str | None] = {}
        unit_of = getattr(fp, "unit", None)  # (a project whose objdiff.json isn't there to read yet)
        for fn in rows:
            unit_name, source = fn["unit"], None
            if unit_of is not None:
                try:
                    unit = unit_of(unit_name)
                except ForkError:  # (not in objdiff.json any more: its assembly may still be in asm/)
                    unit = None
                if unit is not None:
                    unit_name, source = unit.name, unit.source
            if source not in sources:
                try:
                    sources[source] = ((fp.root / source).read_text(errors="replace", encoding="utf-8")
                                       if source else None)
                except OSError:
                    sources[source] = None
            if (asm := drafts.find_asm(fp.root, unit_name, self._meta(fn).get("symbol") or fn["name"],
                                       sources[source])) is not None:
                return asm
        return None

    def _known(self, fp: ForkProject, unit) -> str:
        """The project's headers and a unit's source file, as one text: what drafts take declarations from."""
        parts = []
        for path in [*sorted((fp.root / "include").rglob("*.h")), *([fp.root / unit.source] if unit.source else [])]:
            try:
                parts.append(path.read_text(errors="replace", encoding="utf-8"))
            except OSError:
                continue
        return "\n".join(parts)

    def _compilable(self, proj, fp: ForkProject, cfg: dict, fn, unit, context: str = "") -> tuple[str, str] | None:
        """The function's machine draft (Ghidra's) as C that compiles in its file, made with the headers as they are
        now (and `context`, an agent's declarations: redraft), or None (the console has no such drafts, or this one
        can't be)."""
        console = consoles.get(cfg.get("platform"))
        if not console.own_drafts:
            return None
        raw = self._draft(proj, fp, cfg, fn, unit)
        if not raw or not raw.startswith("/* Ghidra */"):
            return None
        meta = self._meta(fn)
        return console.compilable_draft(fp, meta.get("symbol") or fn["name"], raw.removeprefix("/* Ghidra */\n"),
                                        self._known(fp, unit) + "\n" + context)

    def _autopilot_drafts(self, proj, fp: ForkProject, cfg: dict, fn, unit, report=None):
        """What autopilot tries for a function, in order, as (prelude, definition with what it includes): a console
        with drafts of its own, its exact drafts, then its machine draft made compilable (made only when no exact
        one matched: Ghidra takes seconds a source file); else m2c's draft."""
        console = consoles.get(cfg.get("platform"))
        meta = self._meta(fn)
        if console.own_drafts:
            yield from console.exact_drafts(fp, meta.get("symbol") or fn["name"], self._known(fp, unit))
            if (made := self._compilable(proj, fp, cfg, fn, unit)) is not None:
                yield made
            return
        hint = self._draft_compiler(fp, cfg, unit)
        text = drafts.draft(fp.root, cfg.get("platform") or "", unit.name, meta.get("symbol") or fn["name"],
                            unit.source, compiler_hint=hint, valid=True)
        _, span = self._find(text, self._names(meta, fn)) if text else (None, None)
        if span is None:
            return
        try:
            current = (fp.root / unit.source).read_text(errors="replace", encoding="utf-8")
        except OSError:
            current = ""
        from decomprepair.narrow_store_repairs import machine_drafts as narrow_drafts

        from .carrier_sequence_repairs import machine_drafts as carrier_drafts
        original="/* machine draft (m2c), tried by autopilot */\n" + drafts.self_contained(text, span, current)
        for _,candidate in carrier_drafts(narrow_drafts([('raw_m2c',original)],meta.get('symbol') or fn['name'],self._known(fp,unit),proj['arch']),meta.get('symbol') or fn['name'],self._known(fp,unit),proj['arch']):
            yield "",candidate
        from . import draft_cleanup
        if draft_cleanup.enabled(cfg):
            # the target's asm, when the project has it, lets the cleanup read m2c's byte steps (pointer_byte_step)
            found = drafts.find_asm(fp.root, unit.name, meta.get('symbol') or fn['name'], current)
            try:
                target = found.read_text(encoding='utf-8', errors='replace') if found and found.stat().st_size <= drafts.MAX_ASM else ''
            except OSError:
                target = ''
            for _, source in draft_cleanup.cleaned(original, meta.get('symbol') or fn['name'], proj['arch'], target, self._known(fp, unit)):
                yield "", source
        # m2c's untyped fields as members of a record per pointer (as in ROM mode's drafts)
        from decomprepair import m2c_field_record_view
        for _, source in m2c_field_record_view.variants(original, meta.get('symbol') or fn['name'])[:1]:
            yield "", source
        if report is not None and not report.get('compiled'):
            from .. import seeds
            from . import initial_draft_repairs
            path = drafts.find_asm(fp.root, unit.name, meta.get('symbol') or fn['name'], current)
            if path is None or path.stat().st_size > drafts.MAX_ASM:
                return
            asm = path.read_text(encoding='utf-8', errors='replace')
            name = meta.get('symbol') or fn['name']
            roots = seeds.asm_names(asm) | {name}
            known = self._known(fp, unit)
            context = '\n'.join(d.text for d in seeds.HeaderIndex(seeds.c_only(known)).used(roots)
                                if not d.text.startswith('#') and not re.search(r'\)\s*{', d.text))
            target = console.m2c_target(hint)
            language = 'c++' if Path(unit.source).suffix.lower() in ('.cpp','.cc','.cxx','.cp') else 'c'
            def generate(assembly, symbol, _toolchain, context_header, data_asm, **kwargs):
                return seeds.run_m2c(assembly, symbol, target+'-'+language, context_header, data_asm, **kwargs)
            for index, (_, source) in enumerate(initial_draft_repairs.recovery_drafts(
                    text, name, asm, proj['arch'], '', context, None, report, generate=generate)):
                if report.get('compiled') or index >= 6:
                    return
                _, repaired = self._find(source, self._names(meta, fn))
                if repaired:
                    yield '', '/* private initial draft recovery, judged normally */\n'+drafts.self_contained(source, repaired, current)

    @without_capture()
    def autopilot_one(self, agent: Agent, proj, fid: int, *, retry_draft=False) -> str:
        """match | near | far | fail | skip, for one function's drafts, each built and diffed like an agent's, until
        one matches. A draft autopilot already judged as it is now is skipped: autopilot tries a function again when
        its drafts changed (the background drafter asks it to after the headers changed, app/drafts.py)."""
        now = time.time()
        from .local_claims import expiry_ids
        store = self.net.project_store(proj['id'])
        identities = expiry_ids(self.net, store)
        with store.tx() as db:
            self.net._expire_claims(db, **identities)
            fn = db.execute("SELECT * FROM functions WHERE id=?", (fid,)).fetchone()
            if fn is None or fn["status"] != "open" or db.execute("SELECT 1 FROM claims WHERE function_id=?", (fid,)).fetchone():
                return "skip"
            db.execute("INSERT INTO claims VALUES(?,?,?,?)", (fid, agent.id, now, now + 300))
        try:
            _, fp, cfg = self.get(proj["slug"])
            unit = fp.unit(fn["unit"])
            if not unit.source:
                return "skip"
            names = self._names(self._meta(fn), fn)
            from . import draft_reports
            inputs = (self._draft_key(cfg, unit, fp.root, project=fp),cfg.get('draft_generation',0))
            if refresh := draft_reports.generation(self.net,fid,project_id=proj['id']):
                inputs += (refresh,)
            input_key = draft_reports.key(repr(inputs), self._known(fp,unit), '', fn)
            previous = draft_reports.read(self.net, fid, project_id=proj['id'])
            if not retry_draft and previous.get('key') == input_key and previous.get('complete'):
                return 'skip'
            if not retry_draft and previous.get('complete') and (previous.get('scored') or previous.get('matched')):
                legacy = (self._draft_key(cfg, unit, fp.root, object_revision=False, project=fp), *inputs[1:])
                if previous.get('key') == draft_reports.key(repr(legacy), self._known(fp,unit), '', fn):
                    return 'skip'  # Preserve a scored result under the previous generator.
            report = {'key':input_key, 'compiled':False, 'scored':False, 'matched':False, 'trials':0, 'failures':[]}
            outcomes = []
            # The drafts' tries at this unit are one run (as the permuter's): a try that isn't kept puts the file back
            # without rebuilding it, and the unit is built once at the end, not after every draft.
            with self.trial_run(proj, unit.name):
                for prelude, code in self._autopilot_drafts(proj, fp, cfg, fn, unit, report):
                    _, span = self._find(code, names)
                    if span is None:
                        continue
                    try:
                        res = self.attempt(agent, proj["slug"], fn["name"], code, keep=False, prelude=prelude)
                    except NetworkError as error:
                        # One generated variant can contain declarations the fork's editor cannot place.
                        # Keep earlier scored drafts and try the remaining variants instead of losing the run.
                        report['trials'] += 1
                        draft_reports.failure(report, 'candidate', 'project_draft', str(error))
                        outcomes.append('fail')
                        continue
                    report['trials'] += 1
                    report['compiled'] |= res.get('score') is not None
                    report['scored'] |= res.get('score') is not None
                    report['matched'] |= res['matched']
                    if res["matched"]:
                        if proj['slug'] in self.net.links:
                            report['host_confirmed'] = res.get('host_confirmed',False)
                            if not report['host_confirmed']:
                                draft_reports.failure(report,'host confirmation','room',res['text'])
                        report['complete'] = True
                        draft_reports.save(self.net, fid, report, project_id=proj['id'])
                        return "match"
                    if res["score"] is None:
                        phase = 'link' if 'objdiff' in res['text'] else 'compiler'
                        if phase == 'link':
                            report['compiled'] = True
                            report['compiled_source'] = prelude+'\n'+code
                        draft_reports.failure(report, phase, 'project_draft', res['text'])
                        why = [ln for ln in res["text"].splitlines() if re.search(r"error|Error", ln) and "ninja" not in ln]
                        logging.getLogger("decompdecomp").info("autopilot: %s's draft didn't build: %s", fn["name"],
                                                             " | ".join(why[:4])[:600] or res["text"][-300:])
                    outcomes.append("fail" if res["score"] is None else "near" if (res.get("percent") or 0) >= 90 else "far")
            if not outcomes:
                draft_reports.failure(report, 'generation', 'project_draft', 'No new machine draft was available; inspect the unit assembly and draft decompiler.')
            report['complete'] = True
            draft_reports.save(self.net, fid, report, project_id=proj['id'])
            if not outcomes:
                return "skip" if self.net.project_store(proj['id']).one("SELECT 1 FROM attempts WHERE function_id=? AND agent_id=?",
                                                    fid, agent.id) else "fail"
            return min(outcomes, key=["near", "far", "fail"].index)
        except (NetworkError, OSError, subprocess.SubprocessError) as e:
            logging.getLogger("decompdecomp").info("autopilot: %s not tried: %s", fn["name"], str(e)[:500])
            return "fail"
        finally:
            with self.net.project_store(proj['id']).tx() as db:
                db.execute("DELETE FROM claims WHERE function_id=? AND agent_id=?", (fid, agent.id))

    def _insert_in_order(self, proj, fp: ForkProject, unit, fn, text: str, code: str) -> str:
        """Place a new function where it was in the original: after the closest earlier function present in the
        file, else before the closest later one, else at the end."""
        code = code.strip("\n") + "\n"
        entry = self._unit_index(proj, fp, unit)
        sym = self._meta(fn).get("symbol")
        order = entry["order"] if entry else []
        if sym in order:
            rows = {self._meta(r).get("symbol"): r for r in self.net.project_store(proj['id']).all(
                "SELECT name, meta FROM functions WHERE project_id=? AND unit=?", proj["id"], unit.name)}
            k = order.index(sym)
            for other in reversed(order[:k]):
                if other in rows:
                    _, span = self._find(text, self._names(self._meta(rows[other]), rows[other]))
                    if span:
                        return text[:span[1]].rstrip("\n") + "\n\n" + code + "\n" + text[span[1]:].lstrip("\n")
            for other in order[k + 1:]:
                if other in rows:
                    _, span = self._find(text, self._names(self._meta(rows[other]), rows[other]))
                    if span:
                        return text[:span[0]] + code + "\n" + text[span[0]:]
        return text.rstrip("\n") + "\n\n" + code

    def propose_join(self, agent: Agent, slug: str, function: str, with_function: str, reason: str) -> str:
        """An agent says two functions are one the analysis cut (a piece, a switch's cases in the next symbol): what
        the rules (arch/, a console's own) missed. Once NOT_C_AGENTS agents of NOT_C_MODELS models say so of the same
        two, the console joins them (Console.join_functions), checked as an analysis is (reanalyse: the game rebuilt
        byte for byte, else taken back), never touching a matched function; a join that doesn't hold is remembered,
        so it isn't proposed again. What agents joined stays: Check again only ever joins, never splits."""
        if not reason.strip():
            raise NetworkError("say why they're one function (what the code shows): the next agents read it")
        proj, fp, cfg = self.get(slug)
        if slug in self.net.links:
            raise NetworkError("in a room, the host's project is the one to join functions in: say it in a note")
        a, b = self._fn(slug, function), self._fn(slug, with_function)
        if a["id"] == b["id"]:
            raise NetworkError("name two different functions")
        if any(f["status"] == "matched" for f in (a, b)):
            raise NetworkError(f"{next(f['name'] for f in (a, b) if f['status'] == 'matched')} is matched: a join "
                               "would change it, so it can't be one")
        console = consoles.get(cfg.get("platform"))
        if not console.joins_functions:
            raise NetworkError(f"{console.name or 'This console'} projects can't join functions yet: work on them as "
                               "they are, and say so in a note for the next agent")
        first, last = sorted((a, b), key=lambda f: (f["vram"] or 0, f["id"]))
        key = f"{first['name']}+{last['name']}"
        refused = (cfg.get("joins_refused") or {}).get(key)
        if refused:
            return f"Joining {first['name']} and {last['name']} was tried, and refused: {refused}. Work on them as they are."
        said, models = self._vote(agent, proj, first, "joins", last["name"], reason, "join",
                                  f"{first['name']} + {last['name']}")
        if len(said) < NOT_C_AGENTS or len(models) < NOT_C_MODELS:
            return (f"Your proposal is counted ({len(said)} of {NOT_C_AGENTS} agents, {len(models)} of {NOT_C_MODELS} "
                    f"models): {first['name']} and {last['name']} are joined once enough agree and the game still "
                    "builds byte for byte. Meanwhile, claim another function.")
        matched = {r["name"] for r in self.net.project_store(slug).all("SELECT name FROM functions WHERE project_id=? AND "
                                                         "status='matched'", proj["id"])}
        why = None

        def step(fp):
            nonlocal why
            try:
                return console.join_functions(fp, self._meta(first).get("symbol") or first["name"],
                                              self._meta(last).get("symbol") or last["name"], matched)
            except (RomError, ForkError) as e:
                why = str(e)
                raise ForkError(why) from None
        done = self.reanalyse(slug, step, log=lambda *_: None)
        if not done:
            why = why or "the game no longer rebuilt byte for byte with it"
            self.net._update_cfg(slug, lambda c: c.setdefault("joins_refused", {}).update({key: why}))
            return f"{len(said)} agents agreed, but joining {first['name']} and {last['name']} was refused: {why}."
        self.net.joined(first["name"], slug)  # (what set it aside was about a piece of it)
        try:
            self.net.add_note(self.net.attribution_agent("decompdecomp"), slug,
                              f"Agents ({', '.join(sorted(said))}) found this was cut by the analysis, and decompdecomp "
                              f"joined it: {done}. It's the whole function now, whatever older notes say.",
                              first["name"])
        except NetworkError:
            pass
        return f"With yours, {len(said)} agents of {len(models)} models agree: {done}. The game still builds byte for byte."

    def _vote(self, agent: Agent, proj, fn, kind: str, key: str, reason: str, event: str, what: str):
        """An agent's say on a change to the project's functions (`kind`: joins, boundaries; `key`: which change),
        kept in the function's meta; returns everyone's say on it and their models."""
        with self.net.project_store(proj['id']).tx() as db:
            meta = json.loads(db.execute("SELECT meta FROM functions WHERE id=?", (fn["id"],)).fetchone()["meta"] or "{}")
            said = meta.setdefault(kind, {}).setdefault(key, {})
            said[agent.name] = {"model": model_of(agent.name), "why": reason.strip()[:2000], "t": time.time()}
            db.execute("UPDATE functions SET meta=? WHERE id=?", (json.dumps(meta), fn["id"]))
            self.net._event(db, proj["id"], agent.id, event, f"{what}: {reason.strip()[:200]}")
        return said, {v["model"] for v in said.values()}

    def report_boundary(self, agent: Agent, slug: str, function: str, end: str, reason: str) -> str:
        """An agent says a function runs on past its end: into data or leftovers, or into another function the
        analysis merged with it. Once NOT_C_AGENTS agents of NOT_C_MODELS models say it of the same address, the
        console cuts it there (Console.cut_function: the rest a function of its own, set aside when it isn't code),
        checked as a join is (reanalyse: the game rebuilt byte for byte, else taken back), never a matched function;
        a cut that doesn't hold is remembered. ROM projects ask the user instead (engine.request_boundary): there the
        rest is always set aside, and the user sees the words it leaves out; here the rebuild check stands behind it."""
        if not reason.strip():
            raise NetworkError("say what follows the end (data, leftovers, another function) and how you can tell")
        proj, fp, cfg = self.get(slug)
        if slug in self.net.links:
            raise NetworkError("in a room, the host's project is the one to cut functions in: say it in a note")
        console = consoles.get(cfg.get("platform"))
        if not console.reports_boundaries:
            raise NetworkError(f"{console.name or 'This console'} projects can't report function ends yet: work on it "
                               "as it is (ROADMAP.md says what's planned)")
        fn = self._fn(slug, function)
        symbol = self._meta(fn).get("symbol") or fn["name"]
        extent = console.function_extent(fp, symbol)
        if extent is None:
            raise NetworkError("this project's functions are its own build's: report_boundary works where decompdecomp "
                               "made the project (a PC game started from scratch)")
        if fn["status"] == "matched":
            raise NetworkError(f"{fn['name']} is matched: its end is proven")
        start, size = extent
        text = str(end).strip().lower()
        try:
            at = start + int(text[1:], 16) if text.startswith("+") else int(text, 16)
        except ValueError:
            at = None
        if at is None or not start < at < start + size:
            raise NetworkError(f"`end` is where {fn['name']} really ends: an address inside it (0x{start:08X} to "
                               f"0x{start + size:08X}) or an offset into it (+0x20)")
        key = f"0x{at:08X}"
        refused = (cfg.get("boundaries_refused") or {}).get(f"{symbol}@{key}")
        if refused:
            return f"Ending {fn['name']} at {key} was tried, and refused: {refused}. Work on it as it is."
        said, models = self._vote(agent, proj, fn, "boundaries", key, reason, "boundary", f"{fn['name']} ends at {key}")
        if len(said) < NOT_C_AGENTS or len(models) < NOT_C_MODELS:
            return (f"Your report is counted ({len(said)} of {NOT_C_AGENTS} agents, {len(models)} of {NOT_C_MODELS} "
                    f"models): {fn['name']} ends at {key} once enough agree and the game still builds byte for byte. "
                    "Meanwhile, release it or work on with its current size.")
        matched = {r["name"] for r in self.net.project_store(slug).all("SELECT name FROM functions WHERE project_id=? AND "
                                                         "status='matched'", proj["id"])}
        why = None
        what = "; ".join(dict.fromkeys(v["why"][:200] for v in said.values()))

        def step(fp):
            nonlocal why
            try:
                return console.cut_function(fp, symbol, at, matched, what)
            except (RomError, ForkError) as e:
                why = str(e)
                raise ForkError(why) from None
        done = self.reanalyse(slug, step, log=lambda *_: None)
        if not done:
            why = why or "the game no longer rebuilt byte for byte with it"
            self.net._update_cfg(slug, lambda c: c.setdefault("boundaries_refused", {}).update({f"{symbol}@{key}": why}))
            return f"{len(said)} agents agreed, but ending {fn['name']} at {key} was refused: {why}."
        self.net.joined(fn["name"], slug)  # (its code changed: what set it aside was about the whole)
        try:
            self.net.add_note(self.net.attribution_agent("decompdecomp"), slug,
                              f"Agents ({', '.join(sorted(said))}) found it ran on past its end, and decompdecomp cut "
                              f"it: {done}. It's the whole function now, whatever older notes say.", fn["name"])
        except NetworkError:
            pass
        return f"With yours, {len(said)} agents of {len(models)} models agree: {done}. The game still builds byte for byte."

    @release_operation("release")
    def release(self, agent: Agent, slug: str, function: str, notes: str, not_c: bool = False, claim_token: str = "", *, handoff=None, room_evidence=None) -> str:
        fn = self._fn(slug, function)
        if (link := self.net.links.get(slug)) is not None:
            evidence = agent_notes.room_handoff(self.net.project_store(slug), fn, agent, notes)
            link.call("/collab/release", agent, function=fn["name"], notes=notes, not_c=not_c,
                      note_evidence=evidence)
        latest = self.net.project_store(slug).one("SELECT score FROM attempts WHERE function_id=? AND agent_id=? ORDER BY id DESC LIMIT 1",
                                    fn["id"], agent.id)
        if (fn["best_source"] and fn["status"] != "matched" and latest and latest["score"] is not None
                and fn["best_score"] is not None and latest["score"] > fn["best_score"]):
            try:  # leave the file at its best state for the next agent
                self.attempt(agent, slug, function, fn["best_source"])
            except NetworkError:
                pass
        return Network.release(self.net, agent, function, notes, slug, not_c, claim_token=claim_token, handoff=handoff,
                               room_evidence=room_evidence)

    def release_exempt(self, slug: str, fn) -> str | None:
        """Why compiling can't help with this function (release_function lets such a release through at once), or
        None: its unit has no source file, or its identical twin elsewhere is hand-written assembly."""
        proj, fp, _ = self.get(slug)
        if not fp.unit(fn["unit"]).source:
            return "its unit has no source file"
        try:
            twin = self.net.twins.twin_of(proj, fn["id"])
            if twin is not None and self.is_asm(proj, self.net.project_store(slug).one("SELECT * FROM functions WHERE id=?", twin)):
                return "its twin is hand-written assembly"
        except Exception:  # a heuristic: never in the way of a release
            return None
        return None

    def release_hints(self, slug: str, fn) -> list[str]:
        """For a release pushed back: what this project knows about what to do next with the function (in an LTCG
        project: the unresolved names that change its code, and that the rest are no reason to stop)."""
        _, fp, _ = self.get(slug)
        if not (fp.manifest or {}).get("ltcg"):
            return []
        unit = fp.unit(fn["unit"])
        if unit.base is None or not ltcg_unresolved(unit.base):
            return []
        found = self._unresolved_lines(fp, self._meta(fn), fn, unit, self._current_source(fp, fn), only_mattering=True)
        return ["Unresolved names in the harness link are no reason to stop: data and callees the original calls with "
                "a standard convention change nothing (the judge writes the original's references in their place).",
                *found]

    def read_file(self, slug: str, path: str, start: int = 1, count: int = 200) -> str:
        _, fp, _ = self.get(slug)
        p = fp.root if path.strip().strip("/") in ("", ".") else fp.safe_path(path)
        if p.is_dir():  # a folder: what's in it (agents look around this way)
            hidden = {".git", "build", STATE, "orig", "__pycache__", "node_modules"}
            items = sorted((x for x in p.iterdir() if x.name not in hidden and not x.name.startswith(".")),
                           key=lambda x: (not x.is_dir(), x.name.lower()))
            listing = [f"  {x.name}/" if x.is_dir() else f"  {x.name}" for x in items[:300]]
            more = f"\n  ... and {len(items) - 300} more" if len(items) > 300 else ""
            return f"{path.strip() or '.'} is a folder ({len(items)} entries):\n" + "\n".join(listing) + more
        if not p.is_file():
            raise NetworkError(f"{path} isn't a file{self._did_you_mean(fp, path)}")
        with open(p, "rb") as f:
            head = f.read(8192)
        if b"\0" in head or p.stat().st_size > 4 * 1024 * 1024:
            raise NetworkError(f"{path} isn't a source or text file")  # never the user's game data
        lines = p.read_text(errors="replace", encoding="utf-8").splitlines()
        start = max(1, int(start))
        chunk = lines[start - 1:start - 1 + max(1, min(int(count), 600))]
        out = [f"{path} (lines {start}-{start + len(chunk) - 1} of {len(lines)})"]
        out += [f"{start + i:5d}  {line}" for i, line in enumerate(chunk)]
        return "\n".join(out)

    def read_data(self, agent: Agent | None, slug: str, what: str, length: int = 64) -> str:
        """A data symbol's bytes in the original game (from the target objects): a string, a table, a constant,
        with the symbols its words point to."""
        from elftools.elf.elffile import ELFFile
        from elftools.elf.relocation import RelocationSection

        proj, fp, _ = self.get(slug)
        name = what.strip().strip("`'\"")
        if (text := consoles.get((fp.manifest or {}).get("platform")).read_data(fp, name, length)) is not None:
            return text  # the console reads it (PC: the program's data isn't in the target objects)
        held = agent and self.net.project_store(slug).one("SELECT f.unit FROM claims c JOIN functions f ON f.id=c.function_id "
                                            "WHERE c.agent_id=?", agent.id)
        units = [held["unit"]] if held else []
        units += [u for u in self._data_index(proj, fp).get(name, []) if u not in units]
        for uname in units:
            try:
                unit = fp.unit(uname)
            except ForkError:
                continue
            if unit.target is None or not unit.target.exists():
                continue
            with open(unit.target, "rb") as f:
                elf = ELFFile(f)
                symtab = elf.get_section_by_name(".symtab")
                sym = next((x for x in symtab.iter_symbols() if x.name == name and isinstance(x["st_shndx"], int)
                            and x["st_info"]["type"] != "STT_FUNC"), None) if symtab else None
                if sym is None:
                    continue
                sec = elf.get_section(sym["st_shndx"])
                head = f"{name} ({uname}, {sec.name}+0x{sym['st_value']:X}, {sym['st_size'] or '?'} bytes)"
                if sec["sh_type"] == "SHT_NOBITS":
                    return f"{head}: uninitialized data ({sec.name}), zeros at boot."
                n = max(4, min(sym["st_size"] or 512, int(length or 64), 512))
                data = sec.data()[sym["st_value"]:sym["st_value"] + n]
                if n < (sym["st_size"] or 0):
                    head += f"; the first {n} (length up to 512 shows more)"
                ptrs = []
                for rs in elf.iter_sections():
                    if isinstance(rs, RelocationSection) and rs["sh_info"] == sym["st_shndx"]:
                        table = elf.get_section(rs["sh_link"])
                        for r in rs.iter_relocations():
                            at = r["r_offset"] - sym["st_value"]
                            if 0 <= at < n:
                                t = table.get_symbol(r["r_info_sym"])
                                tname = elf.get_section(t["st_shndx"]).name if t["st_info"]["type"] == "STT_SECTION" else t.name
                                addend = r["r_addend"] if r.is_RELA() else 0
                                ptrs.append((at, tname + (f"+0x{addend:X}" if addend else "")))
                out = [head]
                for i in range(0, len(data), 16):
                    chunk = data[i:i + 16]
                    out.append(f"  +0x{i:03X}: {chunk.hex(' '):<47}  {''.join(chr(c) if 32 <= c < 127 else '.' for c in chunk)}")
                if ptrs:
                    out.append("pointers in it: " + ", ".join(f"+0x{at:X} -> {t}" for at, t in sorted(ptrs)[:24]))
                e = ">" if not elf.little_endian else "<"
                words = [w for (w,) in struct.iter_unpack(e + "I", data[:len(data) // 4 * 4])]
                floats = [struct.unpack(e + "f", struct.pack(e + "I", w))[0] for w in words[:8]]
                if words and any(1e-6 < abs(x) < 1e7 for x in floats):
                    out.append("as f32: " + ", ".join(f"{x:g}" for x in floats))
                text = data.split(b"\0", 1)[0]
                if len(text) >= 3 and all(32 <= c < 127 or c in (9, 10) for c in text):
                    out.append(f"as a string: {json.dumps(text.decode('ascii'))}")
                return "\n".join(out)
        raise NetworkError(f"no data symbol `{name}` in the game's objects (read_file and search_code find it in "
                           "the source; a function is shown by get_function)")

    def _data_index(self, proj, fp: ForkProject) -> dict[str, list[str]]:
        """Data symbol -> units whose target object defines it (built once per objdiff.json)."""
        from elftools.elf.elffile import ELFFile

        key = (proj["id"], (fp.root / "objdiff.json").stat().st_mtime_ns if (fp.root / "objdiff.json").exists() else 0)
        cached = getattr(self, "_data_idx", None)
        if cached and cached[0] == key:
            return cached[1]
        index: dict[str, list[str]] = defaultdict(list)
        for unit in fp.units():
            if unit.target is None or not unit.target.exists():
                continue
            try:
                with open(unit.target, "rb") as f:
                    symtab = ELFFile(f).get_section_by_name(".symtab")
                    for x in symtab.iter_symbols() if symtab else ():
                        if x.name and x["st_info"]["type"] in ("STT_OBJECT", "STT_NOTYPE") and isinstance(x["st_shndx"], int):
                            index[x.name].append(unit.name)
            except Exception:
                continue
        self._data_idx = (key, dict(index))
        return self._data_idx[1]

    @staticmethod
    def _did_you_mean(fp: ForkProject, path: str) -> str:
        """Files of the project with the name the agent guessed a path for."""
        name = Path(path).name
        if not name or not EDITABLE.search(name):
            return ""
        root = fp.root.resolve()
        found = []
        for hit in root.rglob(name):
            rel = hit.relative_to(root)
            if hit.is_file() and not {".git", "build", STATE} & set(rel.parts):
                found.append(rel.as_posix())
                if len(found) >= 5:
                    break
        return ("; did you mean " + " or ".join(found)) if found else ""

    def search(self, slug: str, pattern: str, glob: str = "") -> str:
        _, fp, _ = self.get(slug)
        try:
            rx = re.compile(pattern)
        except re.error:  # e.g. "func(": search for the text itself
            rx = re.compile(re.escape(pattern))
        root = fp.root.resolve()
        if glob:
            glob = _path_glob(glob)
            try:
                files = sorted(fp.root.glob(glob))
            except ValueError as e:
                raise NetworkError(f"glob {glob!r}: {e} (e.g. src/**/*.cpp, include/*.h)") from None
        else:
            files = sorted(p for ext in ("c", "cc", "cpp", "h", "hpp", "inc") for p in fp.root.rglob(f"*.{ext}"))
        hits = []
        for p in files:
            rp = p.resolve()
            if root not in rp.parents or not rp.is_file():
                continue
            rel = rp.relative_to(root)
            if {".git", "build", STATE} & set(rel.parts):
                continue
            for i, line in enumerate(rp.read_text(errors="replace", encoding="utf-8").splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{rel.as_posix()}:{i}: {line.strip()[:160]}")
                    if len(hits) >= 80:
                        return "\n".join(hits + ["... (more matches; narrow the pattern)"])
        return "\n".join(hits) or "no matches"

    def edit_file(self, agent: Agent, slug: str, path: str, old: str, new: str, message: str = "") -> str:
        # without a message the commit says what changed where: agents left it out hundreds of times a night, and
        # each refusal cost a turn
        message = message.strip() or f"Edit {Path(path).as_posix()}"
        if (link := self.net.links.get(slug)) is not None:  # the host makes and checks it; this copy follows
            text = link.call("/collab/edit", agent, path=path, old=old, new=new, message=message)
            if text.startswith(("✅", "⚠️")):
                link.sync()
            return text
        proj, fp, cfg = self.get(slug)
        p = fp.safe_path(path, write=True)
        self.net.bump_generation(proj["id"])  # (a header or shared file: compiles may come out differently now)
        if _CHEAT.search(_strip_comments(new)):
            raise NetworkError("inline assembly, asm functions and asm includes aren't allowed")
        rel = Path(os.path.relpath(p, fp.root)).as_posix()
        units = [u for u in fp.units_for(rel) if u.base is not None]
        if units:  # a unit's own source file: only that unit can change
            return self._edit_source(agent, proj, fp, p, rel, units, old, new, message)
        return self._edit_shared(agent, proj, fp, slug, p, rel, old, new, message)

    @staticmethod
    def _edited(p: Path, path: str, old: str, new: str) -> tuple[bool, str, str]:
        existed = p.exists()
        text = p.read_text(errors="replace", encoding="utf-8") if existed else ""
        if old:
            return existed, text, replace_once(text, old, new, path)
        return existed, text, text.rstrip("\n") + ("\n" if text else "") + new.strip("\n") + "\n"

    @trial_journal.journaled
    def _edit_source(self, agent: Agent, proj, fp: ForkProject, p: Path, rel: str, units: list, old: str, new: str,
                     message: str) -> str:
        """Edit a unit's source file: rebuild and measure just that unit, keep everything that matched before."""
        linked = any(fp.source_is_linked(u) for u in units)
        with self._tree(proj).exclusive() if linked else self._tree(proj).shared(), \
                self._units_locked(proj, [u.name for u in units]):
            existed, text, updated = self._edited(p, rel, old, new)
            bases = {u.name: self._baseline(proj, fp, u, text) for u in units}
            p.parent.mkdir(parents=True, exist_ok=True)
            _rewrite(p, updated)
            if existed:
                self._note_trial(p, text, updated)

            def undo() -> None:
                if existed:
                    _rewrite(p, text)
                else:
                    p.unlink(missing_ok=True)
                for u in units:
                    if self._build_unit(proj, fp, u)[0] and bases[u.name][0] is not None:
                        self._keep_scores(proj, u, text, bases[u.name][0])
                if linked:
                    self._verify(proj, fp)

            after: dict[str, dict | None] = {}
            for u in units:
                ok, log = self._build_unit(proj, fp, u)
                if not ok:
                    if bases[u.name][1]:
                        undo()
                        return f"❌ {rel} doesn't compile after your edit, so it was undone:\n{log[-2500:]}"
                    after[u.name] = None  # it didn't build before the edit either
                    continue
                try:
                    after[u.name] = fp.diff(u, None).unit_scores
                except (ObjdiffError, ForkError) as e:
                    undo()
                    return f"❌ objdiff couldn't measure {rel} after your edit, so it was undone: {e}"
            lost = []
            for u in units:
                before = bases[u.name][0] if bases[u.name][0] is not None else self._last_scores(proj, u)
                now = after[u.name] or {}
                lost += [n for n, pct in (before or {}).items() if pct is not None and pct >= 100 and (now.get(n) or 0) < 100]
            if lost:
                undo()
                return f"❌ REJECTED and undone: the edit breaks {len(lost)} matched function(s): {', '.join(sorted(lost)[:10])}"
            if linked and not (ok := self._verify(proj, fp))[0]:
                undo()
                return (f"❌ REJECTED and undone: {rel} is linked into the game, and with your edit the game no longer "
                        f"builds byte for byte:\n{_tail(ok[1])}")
            for u in units:
                if after[u.name] is not None:
                    self._keep_scores(proj, u, updated, after[u.name])
                    self._apply_scores(proj, u.name, after[u.name], agent=agent, text=updated,
                                       via=f"unit diff after an edit of {rel}")
            self._commit(proj, fp, rel, f"{message.strip()}\n\nEdited by {agent.name} with decompdecomp.")
            with self.net.project_store(proj['id']).tx() as db:
                # "source", not "context": one unit's file changed, not what every function compiles against, so what
                # a model family gave up on stays at the back of its queue (claim_row). As "context", the thousands of
                # unit edits of a night's work put it back in front every few seconds.
                self.net._event(db, proj["id"], agent.id, "source", f"{rel}: {message.strip()[:120]}")
        if any(v is None for v in after.values()):
            return f"⚠️ {rel} updated, but it still doesn't compile (it didn't before your edit either): fix it so its functions can be measured."
        done = "".join(self._file_done(proj["slug"], proj, fp, u, after[u.name] or {}, agent) for u in units[:1])
        return f"✅ {rel} updated; every matched function still matches.{done}"

    @trial_journal.journaled
    def _edit_shared(self, agent: Agent, proj, fp: ForkProject, slug: str, p: Path, rel: str, old: str, new: str,
                     message: str) -> str:
        """Edit a header (or any file several units may use): rebuild and measure the whole project."""
        with self._tree(proj).exclusive():
            existed, text, updated = self._edited(p, rel, old, new)
            failed_before: list[str] = []
            self._build_all(proj, fp, failed=failed_before)  # what already doesn't build, so it isn't blamed on the edit
            game_ok = (fp.image_verification() is not None or fp.linkable()) and fp.verify()[0]
            broken_before = fp.failed_units(failed_before)
            protected = {(r["unit"], self._meta(r).get("symbol")) for r in self.net.project_store(slug).all(
                "SELECT unit, meta FROM functions WHERE project_id=? AND status='matched'", proj["id"])}
            p.parent.mkdir(parents=True, exist_ok=True)
            _rewrite(p, updated)
            if existed:
                self._note_trial(p, text, updated)

            def undo() -> None:
                if existed:
                    _rewrite(p, text)
                else:
                    p.unlink(missing_ok=True)
                self._build_all(proj, fp)
                if game_ok:
                    self._verify(proj, fp)

            failed_after: list[str] = []
            _, log = self._build_all(proj, fp, failed=failed_after)
            broken_after = fp.failed_units(failed_after)
            newly = sorted(broken_after - broken_before)
            if not newly and game_ok and not (ok := fp.verify())[0]:
                undo()
                return (f"❌ after your edit the game no longer builds byte for byte from its linked files, so it was "
                        f"undone:\n{_tail(ok[1])}")
            if newly:
                undo()
                return (f"❌ after your edit {len(newly)} file(s) no longer compile ({', '.join(newly[:5])}), so it was "
                        f"undone. Build output:\n{log[-2500:]}")
            try:
                rep = fp.report()
            except (ObjdiffError, ForkError) as e:
                undo()
                return f"❌ the project couldn't be measured after your edit, so it was undone: {e}"
            lost = protected - _matched_in(rep, broken_after)
            if lost:  # was each of them really matched before the edit? (the database can be behind the tree)
                undo()
                try:
                    rep_before = fp.report()
                except (ObjdiffError, ForkError) as e:
                    return f"❌ the project couldn't be measured, so the edit was undone: {e}"
                truly = sorted(sym for unit, sym in lost & _matched_in(rep_before, broken_before))
                self.sync(slug, log=lambda *_: None, rep=rep_before, broken=broken_before)
                if truly:
                    return f"❌ REJECTED and undone: the edit breaks {len(truly)} matched function(s): {', '.join(truly[:10])}"
                p.parent.mkdir(parents=True, exist_ok=True)
                _rewrite(p, updated)
                self._build_all(proj, fp)
            self._scores = OrderedDict((k, v) for k, v in self._scores.items() if k[0] != proj["id"])
            self._commit(proj, fp, rel, f"{message.strip()}\n\nEdited by {agent.name} with decompdecomp.")
            with self.net.project_store(slug).tx() as db:
                self.net._event(db, proj["id"], agent.id, "context", f"{rel}: {message.strip()[:120]}")
            self.sync(slug, log=lambda *_: None, rep=rep, broken=broken_after, agent=agent)
        if fp.linkable() and self.link_candidates(proj, fp, rep):
            self.link_soon(slug, agent)
        return f"✅ {rel} updated; every matched function still matches."

    # ------------------------------------------------------------------ for the GUI

    def overview(self, slug: str, *, room_members=True, quick=False, libultra=True) -> dict:
        from .libultra import report as libultra_report

        proj = self.net._project(slug)
        agg = self.net.project_store(slug).one("SELECT * FROM project_totals WHERE project_id=?", proj["id"]) or dict.fromkeys(
            ('total','matched','bytes','matched_bytes','set_aside','set_aside_bytes','attempts'),0)
        if missing := self.net.project_missing(proj):
            cfg = json.loads(proj["config"])  # (not self.get: a ForkProject would make the folder again)
            # Nothing here reads the tree (it isn't there): what the database knows, and why it can't be opened.
            return {
                "slug": slug, "title": proj["name"], "description": proj["description"], "kind": "fork",
                **consoles.get(cfg.get("platform")).project_facts(),
                "repo_url": cfg.get("repo_url"), "fork_kind": cfg.get("fork_kind"), "version": cfg.get("version"),
                "origin": cfg.get("origin"), "rom_reference": bool(cfg.get('rom_reference')),
                "compiler_name": cfg.get("compiler"), "versions": [],
                "compiler_label": self._compiler_label(cfg, {}),
                "ready": bool(cfg.get("ready")), "needs": None,
                "rom": {"game_code": cfg.get("version") or "", "region": consoles.name(cfg.get("platform")),
                        "title": proj["name"]},
                "compiler": {"toolchain": "project", "name": "Project's own build", "flags": [], "installed": True,
                             "proprietary": False, "supported": True},
                "compilers": [],
                "functions": agg["total"] or 0, "globals": 0, "matched": agg["matched"] or 0, "bytes": agg["bytes"] or 0,
                "matched_bytes": agg["matched_bytes"] or 0, "set_aside": agg["set_aside"] or 0,
                "set_aside_bytes": agg["set_aside_bytes"] or 0, "attempts": agg["attempts"] or 0,
                "context_version": 0, "folder": proj["root"], "room": self.net._room_info(slug, refresh=room_members),
                "measures": cfg.get("measures") or {}, "uncovered": None, "rebuild": None,
                "reimports": cfg.get("origin") == "scratch" and consoles.get(cfg.get("platform")).reimports,
                "build_problem": None, "missing": missing,
            }
        proj, fp, cfg = self.get(slug)
        if cfg.get("ready") and not quick:
            self._preflight_once(slug)
        m = cfg.get("measures") or {}
        need = fp.needs(cfg.get("version")) if not cfg.get("ready") else None
        facts = self._compiler_facts(fp, cfg) if cfg.get("ready") and not quick else {}
        return {
            "slug": slug, "title": proj["name"], "description": proj["description"], "kind": "fork",
            **consoles.get(cfg.get("platform")).project_facts(),
            "repo_url": cfg.get("repo_url"), "fork_kind": cfg.get("fork_kind"), "version": cfg.get("version"),
            "origin": cfg.get("origin"), "rom_reference": bool(cfg.get('rom_reference')),
            "compiler_name": cfg.get("compiler"),
            "compiler_label": self._compiler_label(cfg, facts),
            "project_compiler": None if quick else compiler_info.describe(fp, cfg.get("version")),
            # libultra=False: the project page (engine/gui.py overview) takes the report from its cached diagnostics.
            # Built here, it parsed the splat config and read every twin fingerprint at each page load, up to 10.8 s
            # of a page worker on a busy home, and its copy replaced the cached one.
            **({"libultra": None if quick else libultra_report(self.net, proj)} if libultra else {}),
            "versions": [cfg.get("version")] if quick and cfg.get("ready") else fp.versions(), "ready": bool(cfg.get("ready")), "needs": need,
            "rom": {"game_code": cfg.get("version") or "", "region": consoles.name(cfg.get("platform")),
                    "title": proj["name"]},
            "compiler": {"toolchain": "project", "name": "Pinned ROM compiler profiles" if cfg.get('rom_reference') else "Project's own build",
                         "flags": [], "installed": True, "proprietary": False, "supported": True},
            "compilers": [],
            **facts,
            "functions": agg["total"] or 0, "globals": 0, "matched": agg["matched"] or 0, "bytes": agg["bytes"] or 0,
            "matched_bytes": agg["matched_bytes"] or 0, "set_aside": agg["set_aside"] or 0,
            "set_aside_bytes": agg["set_aside_bytes"] or 0, "attempts": agg["attempts"] or 0,
            "context_version": 0, "folder": proj["root"], "room": self.net._room_info(slug, refresh=room_members),
            "coverage_notes": fp.objdiff_config().get("coverage_notes", []) if cfg.get("ready") and not quick else [],
            "progress_populations": cfg.get("progress_populations", []),
            "measures": m, "uncovered": self.uncovered(slug) if cfg.get("ready") and not quick and fp.linkable() else None,
            "rebuild": (fp.manifest or {}).get("rebuild") if cfg.get("origin") == "scratch" and not quick else None,
            "reimports": cfg.get("origin") == "scratch" and consoles.get(cfg.get("platform")).reimports,
            **({} if quick else self._scope_facts(proj, fp, cfg)),
            # why it doesn't build on this computer (preflight; checked once a run when its page first opens)
            "build_problem": cfg.get("build_problem") if cfg.get("ready") else None,
        }

    @staticmethod
    def _compiler_label(cfg: dict, facts: dict) -> str:
        """The compiler the project header names, by its console's name for it ("Visual C++ 14.16 (2017)",
        "CodeWarrior GC/1.3.2"): the one the project builds with now, as Settings names it (_compiler_facts, which
        follows a compiler changed in Settings), else the one it was started with; "" when it has none.
        (`compiler_name` is that one's id: the header once put "CodeWarrior" before any id, from when every project
        started from scratch was a GameCube, Wii or DS one, and a PC game's read "CodeWarrior MSVC/14.16".)"""
        if facts:
            return facts["compiler"]["name"]
        return consoles.compiler_name(cfg["compiler"]) if cfg.get("compiler") else ""

    def _scope_facts(self, proj, fp: ForkProject, cfg: dict) -> dict:
        """What the project covers, for its page and Settings: `scope`, `left_out` (functions its progress leaves
        out now as not the game's own: part of the overview's `set_aside` count), `scope_list` (what its set-aside
        list names: {functions, without_source}, None: nothing) and `unanalysed` (code its import left unanalysed
        that a new analysis can bring in, Console.unanalysed's words).
        (`scope_list`, not `set_aside`: that's the overview's count of every set-aside function, which the pages take
        off the total; named the same, this dict replaced it and every such project showed "NaN functions".)
        (An older import's manifest may say what it left out as `set_aside_unimported`: the console's own check
        replaces it, so it's no longer read.)"""
        manifest = fp.manifest or {}
        left = self.net.project_store(proj['id']).one(f"SELECT COUNT(*) AS n FROM functions WHERE project_id=? AND NOT ({GAME_CODE})",
                                  proj["id"])["n"]
        return {"scope": fp.scope if manifest else None, "left_out": left or 0, "scope_list": cfg.get("set_aside"),
                "unanalysed": self._unanalysed(fp, cfg) if cfg.get("origin") == "scratch" else None}

    def _file_parts(self, fp: ForkProject, cfg: dict) -> tuple[str, list[dict]] | None:
        """(the project's own compiler, the parts built with another: one per source file, with its address range),
        for a project whose files each have a compiler (Console.file_compiler: DS); None: its build decides."""
        # the overview goes with every live poll (each second): reading a PC game's 1,300 files' compilers again each
        # time took 300-400 ms. Read again when a file they come from changed (a new source file changes one too)
        console = consoles.get(cfg.get("platform"))
        stamp = _config_stamp(fp.root, console.compiler_config) if console.compiler_config else None
        if stamp is not None and (known := self._parts.get(fp.root)) is not None and known[0] == stamp:
            return known[1]
        own = console.file_compiler(fp, "")
        if own is None:
            self._parts[fp.root] = (stamp, None)
            return None
        ranges = console.file_ranges(fp)
        parts = []
        for source in sorted({u.source for u in fp.units() if u.source}):
            if (c := console.file_compiler(fp, source)) != own:
                for start, end in ranges.get(source) or [(0, 0)]:
                    parts.append({"file": source, "start": start, "end": end, "toolchain": c,
                                  "name": consoles.compiler_name(c), "flags": []})
        self._parts[fp.root] = (stamp, (own, parts))
        return own, parts

    def _compiler_facts(self, fp: ForkProject, cfg: dict) -> dict:
        """The overview's compiler fields, as a ROM project's: the Settings panel and its dropdown work the same.
        Nothing where the project's build decides its compilers (a public decomp): no panel, and a page reading a
        missing `compiler_map` as false says there's no map (compiler-panel.js). The map fact the GUI's wording follows is
        the Settings answer's (compiler_answer), which each file having a compiler decides."""
        found = self._file_parts(fp, cfg)
        if found is None:
            return {}
        own, parts = found
        return {"compiler": {"toolchain": own, "name": consoles.compiler_name(own), "flags": [], "installed": True,
                             "proprietary": False, "supported": True},
                "compilers": [c.id for c in consoles.get(cfg.get("platform")).compilers_for(cfg)], "compiler_ranges": parts}

    def compiler_answer(self, slug: str) -> dict:
        """The Settings panel's answer (engine.compiler_answer's form): the project's compiler and the files built
        with another, each kept because its matched functions match with it."""
        self.net.filecompilers.normalise(slug)  # (#260: a saved "checking" with no run behind it never spins the panel)
        proj, fp, cfg = self.get(slug)
        found = self._file_parts(fp, cfg)
        if found is None:
            raise NetworkError("this project's own build sets its compilers")
        own, parts = found
        files = self.net.filecompilers
        elsewhere = [r for r in files.build(slug).runs if r.differs()]
        survey, state = cfg.get("file_survey") or {}, files.surveys.get(slug) or {}
        checks = cfg.get("file_checks") or []
        functions = self.net.project_store(slug).all("SELECT name,vram,status FROM functions WHERE project_id=?", proj["id"])

        def address_of(fn):
            """A function's address: its vram, or the one its symbol names (FUN_92179040).

            A PROJECT-mode import need not fill vram -- an Xbox 360 project stores addresses only in the analysis
            its units were cut from, and every one of its functions has vram NULL -- so filtering on vram listed no
            function under any part at all."""
            if fn["vram"] is not None:
                return fn["vram"]
            found = re.search(r"([0-9A-Fa-f]{8,16})$", fn["name"] or "")
            return int(found.group(1), 16) if found else None

        def part_functions(part):
            return [dict(fn) for fn in functions
                    if (address := address_of(fn)) is not None and part["start"] <= address < part["end"]]
        has_map = files.applies(slug)  # (`mips` is what older pages called this fact)
        return {"compiler": consoles.compiler_name(own), "flags": "", "compiler_map": has_map,
                "mips": has_map, "unit": "source file",
                "elsewhere": [{"start": r.start, "end": r.end, "compiler": consoles.compiler_name(r.label[0]),
                               "functions": r.functions, "confirmed": r.confirmed} for r in elsewhere[:12]],
                "elsewhere_count": len(elsewhere),
                "checking": (state.get("state") == "running" or files.working(slug)
                             or any(c["status"] == "checking" for c in checks)),
                "survey": {"state": state.get("state"), "tried": len(survey.get("tried", {})),
                           "confirmed": len(survey.get("confirmed", {})), "running_tried": state.get("tried", 0),
                           "t": survey.get("t")},
                "checks": [{"id": c["id"], "audit": False, "status": c["status"], "said": c.get("said") or "",
                            "ranges": c["spans"], "compiler": consoles.compiler_name(c["toolchain"])} for c in checks],
                "parts": [{"start": p["start"], "end": p["end"], "compiler": p["name"], "flags": "", "file": p["file"],
                           "toolchain": p["toolchain"], "family": toolchains.compiler_family(p["toolchain"]) or p["toolchain"],
                           "function_list": part_functions(p),
                           "functions": len(part_functions(p)) if p["end"] > p["start"] else None,
                           "check": "confirmed", "said": f"{p['file']}: its matched functions match with it"}
                          for p in parts]}

    def set_compiler_ranges(self, slug: str, ranges: list[list[int]], compiler: str | None, log=lambda line: None) -> str:
        """The Settings panel's "only for these address ranges", where each source file has a compiler: the files
        whose code is in them get `compiler` (None: the project's own again), each only when its matches hold."""
        _, fp, cfg = self.get(slug)
        console = consoles.get(cfg.get("platform"))
        own = console.file_compiler(fp, "")
        if own is None:
            raise NetworkError("this project's own build sets its compilers")
        files = sorted(f for f, spans in console.file_ranges(fp).items()
                       if any(a < e and s < b for a, b in ranges for s, e in spans))
        if not files:
            raise NetworkError("no source file's code is in those ranges")
        done, stayed = [], []
        for index, f in enumerate(files, 1):
            log(f"Checking source file {index} of {len(files)}: {f}")
            try:
                self.set_file_compiler_by_hand(slug, f, compiler or own)
                done.append(f)
            except NetworkError as e:
                stayed.append(str(e))
        if not done:
            raise NetworkError("; ".join(stayed[:4]))
        said = f"{len(done)} source file{'s' if len(done) != 1 else ''} built with {consoles.compiler_name(compiler or own)}"
        return said + (f"; {len(stayed)} stay as they were ({stayed[0]})" if stayed else "") + "."

    def set_compiler_everywhere(self, slug: str, compiler: str, log=print) -> dict:
        """The Settings panel's compiler for the whole game, where each source file has one: every file switches,
        one at a time and only when its matches hold (a minute or two: it's a job), and then it's the project's
        own, the files that stayed keeping theirs."""
        proj, fp, cfg = self.get(slug)
        console = consoles.get(cfg.get("platform"))
        if console.file_compiler(fp, "") is None:
            raise NetworkError("this project's own build sets its compilers")
        if compiler not in {c.id for c in console.compilers_for(cfg)}:
            raise NetworkError(consoles.too_new(cfg, compiler) or f"{compiler!r} isn't one of this platform's compilers")
        sources = sorted({u.source for u in fp.units() if u.source})
        stayed = []
        for n, source in enumerate(sources, 1):
            try:
                self.set_file_compiler_by_hand(slug, source, compiler)
            except NetworkError as e:
                stayed.append(str(e))
            if n % 20 == 0 or n == len(sources):
                log(f"{n} of {len(sources)} source files tried, {len(stayed)} kept their compiler")
        with self._tree(proj).exclusive(), self._build_locks[proj["id"]]:
            changed = console.set_own_compiler(fp, compiler, sources)
        self.net.bump_generation(proj["id"])
        self._commit_paths(proj, fp, changed, f"Build the game with {compiler}\n\nChosen in decompdecomp's project "
                                              f"settings; {len(stayed)} source files keep the compiler they had.")
        self.net._update_cfg(slug, lambda c: c.update(compiler=compiler))
        return {"switched": len(sources) - len(stayed), "stayed": stayed[:20]}

    def file_scores(self, slug: str, source: str, compiler: str) -> tuple[dict[str, float], dict[str, float]]:
        """Every function of a source file, its match % built with the file's own compiler and with `compiler`, the
        file keeping its own: the evidence of the compiler map's survey and range checks (app/filecompilers.py). The
        second is empty when the file doesn't build with it."""
        proj, fp, cfg = self.get(slug)
        console = consoles.get(cfg.get("platform"))
        own = console.file_compiler(fp, source)
        units = fp.units_for(source)
        if own is None or not units:
            raise NetworkError(f"{source} isn't a source file whose compiler this project lets you choose")
        text = (fp.root / source).read_text(errors="replace", encoding="utf-8")
        with self._tree(proj).exclusive(), self._units_locked(proj, [u.name for u in units]):
            before: dict[str, float] = {}
            for u in units:
                before.update(self._baseline(proj, fp, u, text)[0] or {})
            if compiler == own:
                return before, before
            after: dict[str, float] = {}
            try:
                with self._build_locks[proj["id"]]:  # (a build reads the map)
                    console.set_file_compiler(fp, source, compiler)
                for u in units:
                    if self._build_unit(proj, fp, u)[0]:
                        try:
                            after.update(fp.diff(u, None).unit_scores)
                        except (ObjdiffError, ForkError):
                            pass
            finally:
                with self._build_locks[proj["id"]]:
                    console.set_file_compiler(fp, source, own)
                for u in units:
                    self._build_unit(proj, fp, u)  # the file's objects are its own compiler's again
        return before, after

    def set_file_compiler_by_hand(self, slug: str, source: str, compiler: str) -> None:
        """The user's choice of a source file's compiler (the project's Settings), kept only when every function of
        the file that matched still matches with it: the rule try_compiler's switches follow. What matches with it
        now is a match like any other."""
        proj, fp, cfg = self.get(slug)
        console = consoles.get(cfg.get("platform"))
        own = console.file_compiler(fp, source)
        units = fp.units_for(source)
        if own is None or not units:
            raise NetworkError(f"{source} isn't a source file whose compiler this project lets you choose")
        if compiler not in {c.id for c in console.compilers_for(cfg)}:
            raise NetworkError(consoles.too_new(cfg, compiler) or f"{compiler!r} isn't one of this platform's compilers")
        if compiler == own:
            return
        text = (fp.root / source).read_text(errors="replace", encoding="utf-8")
        with self._tree(proj).exclusive(), self._units_locked(proj, [u.name for u in units]):
            before = {u.name: self._baseline(proj, fp, u, text)[0] or {} for u in units}
            with self._build_locks[proj["id"]]:
                rel = console.set_file_compiler(fp, source, compiler)
            after, broken = {}, []
            for u in units:
                ok, log = self._build_unit(proj, fp, u)
                try:
                    after[u.name] = fp.diff(u, None).unit_scores if ok else {}
                except (ObjdiffError, ForkError):
                    after[u.name] = {}
                broken += [n for n, pct in before[u.name].items()
                           if (pct or 0) >= 100 and (after[u.name].get(n) or 0) < 100]
            if broken or not all(after.values()):
                with self._build_locks[proj["id"]]:
                    console.set_file_compiler(fp, source, own)
                for u in units:
                    self._build_unit(proj, fp, u)
                why = (f"{', '.join(sorted(broken)[:8])} no longer match with it" if broken
                       else f"the file doesn't build with it:\n{_tail(log)}")
                raise NetworkError(f"{source} stays with {own}: {why}")
            self._commit(proj, fp, rel, f"Build {source} with {compiler}\n\nChosen in decompdecomp's project settings.")
            self.net.bump_generation(proj["id"])  # (the file's compiler: earlier compiles aren't repeats any more)
            for u in units:
                self._keep_scores(proj, u, text, after[u.name])
                self._apply_scores(proj, u.name, after[u.name], text=text)

    def _source_mismatches(self, fp, unit, fn, rows):
        from ..source_lines import annotate, mismatches
        source = ''
        try:
            path = fp.root / unit.source
            text = path.read_text(encoding='utf-8', errors='replace')
            _, span = self._find(text, self._names(self._meta(fn), fn))
            if span:
                source = text[span[0]:span[1]]
                # The object may predate an edit made outside the app. Never put
                # old line locations on a different source snapshot.
                if unit.base and unit.base.stat().st_mtime_ns >= path.stat().st_mtime_ns:
                    return mismatches(unit.base.read_bytes(), self._meta(fn).get('symbol') or fn['name'],
                                      rows, source, filename=str(unit.source),
                                      first_line=text[:span[0]].count('\n') + 1), source
        except (OSError, TypeError):
            pass
        return annotate(rows, [], [], source), source

    @trial_journal.journaled
    def _best_diff(self, proj, fp: ForkProject, fn) -> dict:
        """objdiff's diff of a function's best attempt: written into its file like a try, built, and undone, so
        neither the source nor the object it built stays changed. Cached by what it was built from."""
        meta = self._meta(fn)
        unit = fp.unit(fn["unit"])
        source = fn["best_source"]
        names = self._names(meta, fn)
        _, span = self._find(source, names)
        if span:  # the definition alone: a polishing comment above it isn't placed again
            source = source[span[0]:span[1]]
        symbol = meta.get("symbol") or fn["name"]
        linked = fp.source_is_linked(unit)
        try:
            with self._tree(proj).exclusive() if linked else self._tree(proj).shared(), \
                    self._unit_lock(proj, unit.name):
                _, after, path, before = self._place(proj, fp, unit, fn, source, names)
                existed = path.exists()
                target = unit.target.stat().st_mtime_ns if unit.target is not None and unit.target.exists() else None
                key = self.net.compile_key(fn, unit.name, source, after, before, str(target))
                if key in self._best_diffs:
                    return dict(self._best_diffs[key])
                _rewrite(path, after)
                self._note_trial(path, before, after)
                try:
                    ok, log = self._build_unit(proj, fp, unit)
                    if not ok:
                        out = {"kind": "best", "rows": None,
                               "error": f"The best attempt didn't compile:\n{_tail(log)}"}
                    else:
                        d = fp.diff(unit, symbol)
                        if d.match_percent is None:
                            out = {"kind": "best", "rows": None}
                        else:
                            problems = [f"{'a reference differs' if isinstance(m, MappingConflict) else 'a loaded constant differs'}: "
                                        f"{m.describe()}" for m in d.literals]
                            problems += [f"refers to `{mine}` where the original refers to `{orig}`"
                                         for orig, mine in d.renamed]
                            out = {"kind": "best", "rows": [list(r) for r in d.rows], "score": None,
                                   "percent": _floor_pct(d.match_percent, d.matched), "problems": problems}
                finally:
                    if existed:
                        _rewrite(path, before)
                    else:  # a unit with no source file yet: leave none behind
                        path.unlink(missing_ok=True)
                    self._build_unit(proj, fp, unit)  # the file's object is its own source's again
        except NetworkError as e:
            return {"kind": "best", "rows": None, "error": str(e)}
        except (ObjdiffError, ForkError) as e:
            return {"kind": "best", "rows": None, "error": f"objdiff: {e}"}
        if len(self._best_diffs) > 32:
            self._best_diffs.pop(next(iter(self._best_diffs)))
        self._best_diffs[key] = out
        return dict(out)

    def function_diff(self, slug: str, name: str, which: str = "latest") -> dict:
        """objdiff's diff of the function as it is in the source tree now, or of its best attempt (`which`)."""
        proj, fp, cfg = self.get(slug)
        fn = self._fn(slug, name)
        meta = self._meta(fn)
        if which == "best" and fn["status"] != "matched":
            if not fn["best_source"]:
                return {"kind": "best", "rows": None,
                        "message": "There's no best attempt for this function yet."}
            return self._best_diff(proj, fp, fn)
        try:
            d = fp.diff(fp.unit(fn["unit"]), meta.get("symbol") or fn["name"])
        except (ObjdiffError, ForkError) as e:
            return {"kind": None, "rows": None, "error": f"objdiff: {e}"}
        if d.match_percent is None:
            return {"kind": None, "rows": None}
        problems = [f"{'a reference differs' if isinstance(m, MappingConflict) else 'a loaded constant differs'}: "
                    f"{m.describe()}" for m in d.literals]
        problems += [f"refers to `{mine}` where the original refers to `{orig}`" for orig, mine in d.renamed]
        from ..diff_summary import text as summary_text
        mapped, source = self._source_mismatches(fp, fp.unit(fn["unit"]), fn, d.rows)
        return {"source_map":mapped, "source":source,
                "kind": "matched" if fn["status"] == "matched" else "latest", "rows": [list(r) for r in d.rows],
                "mismatch_summary": summary_text(d.rows),
                "score": None, "percent": _floor_pct(d.match_percent, d.matched), "problems": problems}

    def function_detail(self, slug: str, name: str, *, include_hints=True, function=None) -> dict:
        proj, fp, cfg = self.get(slug)
        fn = function if function is not None else self._fn(slug, name)
        meta = self._meta(fn)
        unit = fp.unit(fn["unit"])
        asm, current, pct = "", None, None
        try:
            d = fp.diff(unit, meta.get("symbol") or fn["name"])
            asm, pct = d.target_asm(), (None if d.match_percent is None else _floor_pct(d.match_percent, d.matched))
        except (ObjdiffError, ForkError) as e:
            asm = f"(objdiff: {e})"
        if unit.source and (fp.root / unit.source).exists():
            text = (fp.root / unit.source).read_text(errors="replace", encoding="utf-8")
            _, span = self._find(text, self._names(meta, fn))
            current = text[span[0]:span[1]] if span else None
        from .function_history import history
        saved_history = history(self.net.project_store(slug), fn, net=self.net)
        best_source = fn["best_source"]
        best_code = best_source
        if best_source:
            _, span = self._find(best_source, self._names(meta, fn))
            if span:
                best_code = best_source[span[0]:span[1]]
        # (#254: the latest/best switch is offered when the best attempt isn't what the file has now)
        best_differs = (fn["status"] != "matched" and bool(best_source)
                        and (current is None or _digest(current) != _digest(best_code)))
        return {"name": fn["name"], "vram": fn["vram"] or 0, "rom_offset": 0, "size": fn["size"], "insns": fn["n_insns"],
                "status": fn["status"], "best": fn["best_score"], "best_differs": best_differs, "asm": asm,
                "unit": fn["unit"], **set_aside(fn),
                "source": current or best_source, "source_kind": "matched" if fn["status"] == "matched" else
                ("latest" if current else "best" if best_source else None),
                "match_percent": pct, **saved_history, "calls": [], "called_by": [],
                "cross_game_hints": self.net.twins.suggestions(slug, fn["name"]) if include_hints else []}
