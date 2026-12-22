"""The engine's ground floor: the database rows of a project (its settings, its ROM, its symbols), finding a
function by any name an agent uses for it, and the identities of the agents that run on this computer.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import sqlite3
import threading
import time
import weakref
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

from ... import consoles, hostenv
from ...network import Agent, Network, NetworkError, hash_token
from ...rom import split
from ...rom.symbols import Symbol, SymbolTable
from ..survey_runs import SurveyRuns
from .common import _ADDRESS

FORK_SLUG_SECONDS = 10.0  # how long fork_slug keeps its answer (a project's kind never changes)
# Per-project caches of what briefs read from the whole game. Helpers work about ten projects at once in a busy
# home: with room for 8 (4 ROMs) each brief evicted another project's cross-references, classes and struct layouts,
# and the next brief there built them again: 2.75 s of CPU for a 6,000-instruction function's brief instead of 1.1 s
# (an N64 game of 972 functions), on an interpreter 22 helpers share.
MAX_ROMS = 16
MAX_ROM_BYTES = 512 * 1024 * 1024  # 512 MiB across cached ROMs (always keeping at least the active project)
MAX_SYMS = 24
MAX_XREFS = 24
MAX_OPS = 24
MAX_ASM_NAMES = 24
MAX_CMAPS = 16
MAX_IMAGES = 16


def _wrong_constants(count: int) -> str:
    return (f"{count} match{'' if count == 1 else 'es'} reopened: the C had constants the game doesn't "
            "(its code is kept as the best attempt)")


class _WeakLock:
    """Weak-referenceable Lock wrapper so per-function draft locks reclaim idle entries automatically."""
    __slots__ = ('_lock', '__weakref__')

    def __init__(self):
        self._lock = threading.Lock()

    def __enter__(self):
        return self._lock.__enter__()

    def __exit__(self, *args):
        return self._lock.__exit__(*args)


def _lru_put(cache: OrderedDict, key, value, limit: int) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > limit:
        cache.popitem(last=False)

class Core(Network):
    def sdk_functions(self, proj) -> dict:
        from ..sdk_identity import identify
        return identify(self, proj, super().sdk_functions(proj))

    def __init__(self, db_path: str | Path, workspace: Path, claim_ttl: int = 30 * 60, *, project_databases=False):
        super().__init__(db_path, claim_ttl=claim_ttl,project_databases=project_databases)
        self.workspace = Path(workspace)
        from .. import repair_rules
        repair_rules.configure(self.workspace)   # the library's declarative rules live in the home (DECOMP_REPAIR_RULES)
        self._syms: OrderedDict[int, SymbolTable] = OrderedDict()
        self._sym_override: dict[int, SymbolTable] = {}
        self._judged_symbols = threading.local()  # (judging_symbols)
        # one build of a project's symbol table at a time: a deep lane starts about 30 turns at once, and each built the
        # whole table itself while the cache was empty (~40 s of one lane's CPU on an N64 game)
        self._syms_lock = threading.Lock()
        self._syms_builds = {}
        # project id -> held by one rename at a time, from reading the symbols to writing the new name: two at once
        # replaced each other's trial symbol table and checked sources the other had just changed.
        self._rename_locks: dict[int, threading.RLock] = {}
        self._roms: OrderedDict[int, tuple[bytes, list[split.Segment]]] = OrderedDict()
        self._roms_lock = threading.Lock()
        self._xrefs: OrderedDict[int, dict] = OrderedDict()
        self._draft_locks: weakref.WeakValueDictionary = weakref.WeakValueDictionary()  # function id -> held while its machine draft is made
        self._draft_locks_guard = threading.Lock()
        self._headers: dict[tuple, object] = {}  # (project id, header version, for m2c) -> its declarations
        self._asm_names: OrderedDict[int, dict] = OrderedDict()  # project id -> {function id: (size, the names its assembly mentions)}
        self.links: dict = {}  # slug -> collab.Link, for projects joined from a friend's room
        self.stopped_links: dict = {}  # slug -> the Link stop_room stopped, which may still be finishing
        self.rooms: dict = {}  # slug -> collab.Room, for projects this computer shares
        self._remote_ids: dict[str, int] = {}
        self._ops: OrderedDict[int, tuple] = OrderedDict()  # project id -> (the game's layout, look-alike index)
        self._warmed: dict[int, tuple] = {}  # project id -> the layout its briefs' caches were built for
        self._warming: dict[int, threading.Lock] = {}  # project id -> held while they build
        self._diffs: dict[tuple, dict] = {}  # (function, source, context, compiler) -> diff for the GUI
        self.autopilots: dict[str, dict] = {}  # slug -> progress of trying every function's machine draft
        self._cmaps: OrderedDict[int, tuple] = OrderedDict()  # project id -> (what it was built from, compiler map)
        self._cmap_builds: dict[int, threading.Lock] = {}  # project id -> held while its compiler map builds
        self.surveys: dict[str, dict] = {}  # slug -> the judge's compiler survey, running or last
        self.survey_runs = SurveyRuns()
        self._compiler_comparison_locks: dict[str, threading.Lock] = {}
        from ..forkengine import ForkEngine  # forks build on this class's claims, attempts and live view
        from ..permute import Permuter
        from ..twins import Twins
        self.forks = ForkEngine(self)
        self.twins = Twins(self)
        from ..match_library import Library
        self.match_library = Library(self)
        self.permuter = Permuter(self)
        from ..rangecheck import RangeChecks
        self.rangechecks = RangeChecks(self)
        from ..filecompilers import FileCompilers
        self.filecompilers = FileCompilers(self)
        from ..knowledge import Knowledge
        self.knowledge = Knowledge(self)
        from ..readable import Readability
        self.readability = Readability(self)
        from ..drafts import Drafter
        self.drafter = Drafter(self)
        from ..reuse_cascade import Cascade
        self.cascades = Cascade(self)
        from ... import store as storage
        from ..progress import Progress
        if storage.ATTACH_ONLY:
            # A reader process (app/tool_reader.py): the app moves projects, runs repair analyses and keeps the
            # progress folders; another process doing any of it would race the app's own.
            self.progress = Progress(self)
            return
        self.find_moved_projects()
        self.progress = Progress(self)
        from .. import repair_outcomes
        repair_outcomes.prepare(self.repair_feedback)
        repair_outcomes.resume(self.repair_feedback)
        if self._project_files is not None:
            # Analyses queued in a project that was idle at start run once it opens (services(open_only=True)).
            def queued(store):
                try:
                    if store.one('SELECT 1 FROM repair_analysis_queue LIMIT 1'):
                        repair_outcomes.resume(self.repair_feedback)
                except sqlite3.OperationalError:  # never prepared: nothing queued in it
                    pass
            self._project_files.on_open.append(queued)

    def _project(self, slug: str | None):
        row = super()._project(slug)
        if hasattr(self, "progress") and not self.progress.viewing and self.project_missing(row) is None:
            self.progress.sync(row["slug"], background=True)  # (a look at it, not use: Progress.hot)
            row = super()._project(row["slug"])
        return row

    @staticmethod
    def cfg(proj) -> dict:
        """A project's settings. Shared by everyone who reads the same version of them: read it, never change it
        (_update_cfg changes settings; code that edits a copy parses its own, json.loads(proj["config"]))."""
        from ...project import settings
        return settings(proj["config"])

    def find_moved_projects(self) -> list[str]:
        """Projects whose folder isn't where it was, found again in this workspace by their name: a whole Decomp
        folder copied to another computer, user name or Linux keeps its projects (their folders were stored as
        absolute paths: /home/decomp/Decomp/... inside the old Windows install's WSL)."""
        moved = []
        for catalog in self.store.all("SELECT id, slug, root FROM projects"):
            # A peek: this runs at every start, and opening each project to read its folder kept all of a home's
            # projects open (302 of them) before the user had clicked one. Only a moved project is opened.
            row = self.peek_project(catalog['id'], 'SELECT id,slug,root FROM projects WHERE id=?', catalog['id'])
            if row is None:
                continue
            here = self.workspace / row["slug"]
            if row["root"] and not Path(row["root"]).exists() and here.is_dir():
                store = self.project_store(catalog['id'])
                with store.tx() as db:
                    cfg = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (row["id"],)).fetchone()["config"])
                    old_root = Path(row["root"])
                    for key in ("progress_folder", "save_folder"):
                        if cfg.get(key) and Path(cfg[key]).is_relative_to(old_root):
                            cfg[key] = str(here / Path(cfg[key]).relative_to(old_root))
                        db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), row["id"]))
                    db.execute("UPDATE projects SET root=? WHERE id=?", (str(here), row["id"]))
                moved.append(row["slug"])
        return moved

    def project_missing(self, proj) -> str | None:
        """Why the project's folder isn't on disk, in a sentence, or None when it is there.

        Its folder holds the game and everything made from it, so a project without one can't be opened; its database
        records are all that is left, and removing the project is the way out. A folder that moved within this
        workspace is found again by its name first (find_moved_projects): that project isn't missing any more."""
        root = str(proj["root"] or "")
        if root and Path(root).is_dir():
            return None
        if root and self.find_moved_projects():
            row = self.store.one("SELECT root FROM projects WHERE id=?", proj["id"])
            if row is not None and row["root"] and Path(row["root"]).is_dir():
                return None
        where = f": {hostenv.shown_path(root)}" if root else ""
        return (f"Its folder is missing{where}. Put it back where it was (with the game in it), or remove the project "
                "from decompdecomp: its matches and notes go with its database records.")

    def is_rom(self, proj) -> bool:
        return self.cfg(proj).get("kind") == "rom"

    def console(self, proj) -> consoles.Console:
        """The project's console (consoles/): what the engine asks, instead of comparing platform names."""
        return consoles.of(self.cfg(proj))

    def project_row(self, slug: str, *, sync: bool = True):
        """A project's row. `sync=False`: as stored, without first syncing saved progress, which queues behind any
        saved-file verification running (for a look that doesn't need it: the claim order, twins.order)."""
        return self._project(slug) if sync else Network._project(self, slug)

    def recheck(self, slug: str, log=print, only_if_updated: bool = False) -> str | None:
        """Look at a project again with what this version of decompdecomp knows: its console's work for projects made
        before (Console.on_start: a DS project's functions found and its pieces of functions merged), the compiler
        range checks to weigh again, and code no compiler makes set aside (by its shape, or as agents' notes agree no C
        makes it). The "Check again" button; and before helpers start, once after each update (only_if_updated), so
        what a new version finds reaches every project that gets work, not every project at once. Returns what changed, as a sentence; None when nothing was done
        (checked by this version already, or a room member's copy: its host checks)."""
        from ... import __version__

        row = self.project_row(slug)
        if slug in self.links:
            return None
        from .. import assembly_reconsideration, constant_recheck, score_version
        # saved bests scored under older penalties: rescored first, so none blocks a better source (score_version.py)
        rescored = score_version.refresh(self, row, log)
        rescored_said = f"{rescored} saved best score{'' if rescored == 1 else 's'} updated to this version's scoring"
        restored = 0
        if self.is_rom(row) and row['arch'] == 'mips':
            # Boundary decisions saved before they carried the split's data references dropped them (boundary_repairs
            # restore_relocs reads them back from the originals each decision keeps); cheap and idempotent, so it runs
            # on every check, like the score refresh above.
            from ..boundary_repairs import restore_relocs
            restored = restore_relocs(self, row)
        restored_said = (f"{restored} function{'' if restored == 1 else 's'} given back the data references a boundary "
                         "fix had dropped")
        if only_if_updated and self.cfg(row).get("checked") == __version__:
            # Capability fixes can ship without a package-version change. Only this
            # narrow, self-retiring review runs again; console/range work stays gated.
            reconsidered = assembly_reconsideration.run(self, row, log)
            # (self-retiring too: the judge's stricter constant check needs no new package version)
            wrong = self._recheck_constants(row, log) if self.cfg(row).get(constant_recheck.KEY) != constant_recheck.REVISION else 0
            said = [rescored_said] if rescored else []
            if wrong:
                said.append(_wrong_constants(wrong))
            if restored:
                said.append(restored_said)
            if reconsidered:
                said.append(f'{reconsidered} obsolete tooling verdicts reconsidered with supported C')
            return "; ".join(said) or None
        dropped = 0
        if self.is_rom(row):
            self.rangechecks.reopen(slug)
            dropped = self.drop_ranges_outside(slug, log=log)
        last = self.project_store(row['id']).one("SELECT COALESCE(MAX(id), 0) AS id FROM events WHERE project_id=?", row["id"])["id"]
        self.console(row).on_start(self, slug, log=log)
        # what the console's work did, it said in the feed ("8 pieces of functions ... joined"): in the answer too
        done = [rescored_said] if rescored else []
        if dropped:
            done.append(f"{dropped} compiler range{'' if dropped == 1 else 's'} outside the game taken out")
        if restored:
            done.append(restored_said)
        if self.is_rom(row):
            # matches whose settings lost the compiler they matched with: back first, as the boundary fixes below
            # recheck matches and one that no longer reproduces stops them all
            from ..recorded_profiles import restore as restore_profiles
            profiles = restore_profiles(self, slug, log)
            if profiles:
                done.append(f"{profiles} match{'' if profiles == 1 else 'es'} given back the compiler {'it' if profiles == 1 else 'they'} matched with")
            # before the boundary fixes, which one match that no longer reproduces stops
            if wrong := self._recheck_constants(self.project_row(slug), log):
                done.append(_wrong_constants(wrong))
            # A start or end the bytes prove wrong, in a project imported before the importer fixed them.
            from ..boundary_repairs import apply_entry_fixes
            try:
                fixed = len(apply_entry_fixes(self, slug, log)["fixed"])
            except NetworkError as e:
                fixed = 0
                log(f"function boundaries were not fixed automatically: {e}")
            if fixed:
                done.append(f"{fixed} function boundar{'y' if fixed == 1 else 'ies'} fixed (undo in Review function boundaries)")
        done += [r["detail"] for r in self.project_store(row['id']).all("SELECT detail FROM events WHERE project_id=? AND id>? AND "
                                                     "kind='analysis' ORDER BY id", row["id"], last)]
        reconsidered = assembly_reconsideration.run(self, self.project_row(slug), log)
        if reconsidered:
            done.append(f'{reconsidered} obsolete tooling verdicts reconsidered with supported C')
        n = self.twins.set_aside_asm(self.project_row(slug)) + self.not_c_from_notes(slug)
        # library code this version recognises: named, then set aside, every function in one go (not the 3 seconds
        # a turn background naming takes)
        from ..sdk_assembly import set_aside_c
        from ..sdk_names import name_functions
        library = 0
        if self.is_rom(row):  # (an imported build renames through rebuilds: its background naming does that)
            before = set_aside_c(self, row)
            name_functions(self, slug, SimpleNamespace(stop=threading.Event()))
            library = set_aside_c(self, row) - before
        if library > 0:
            done.append(f"{library} library function{'' if library == 1 else 's'} set aside, found by library detection")
        self._update_cfg(slug, lambda cfg: cfg.update(checked=__version__))
        if n:
            done.append(f"{n} more function{'' if n == 1 else 's'} set aside, as no C makes them")
        said = "; ".join(done) or "nothing new"
        with self.project_store(row['id']).tx() as db:
            self._event(db, row["id"], None, "analysis", f"decompdecomp {__version__}: {said}")
        return said

    def _recheck_constants(self, proj, log) -> int:
        """Matches the judge passed without comparing their constants, judged again (constant_recheck)."""
        from .. import constant_recheck

        if not self.is_rom(proj) or proj["arch"] != "mips":
            return 0
        wrong = constant_recheck.run(self, proj, log)
        self._update_cfg(proj["slug"], lambda cfg: cfg.update({constant_recheck.KEY: constant_recheck.REVISION}))
        return wrong

    def fork_slug(self, project: str | None) -> str | None:
        """The slug when `project` is a fork of a public decomp, else None. (A project's kind never changes, so this
        reads the row without syncing its saved files: twins and the other release's code ask it on every try, and
        each sync of a finished 2,000-function game took seconds.)"""
        # Asked several times for every candidate of a search (scopes, policy profiles, twins) and each ask read the
        # project row's revision and parsed its settings: 19% of a permuter worker's CPU in a sampled run. A kind
        # never changes, so an answer is kept for FORK_SLUG_SECONDS; removing a project forgets them all.
        cache = self.__dict__.setdefault('_fork_slugs', {})
        kept = cache.get(project)
        now = time.monotonic()
        if kept is not None and now - kept[0] < FORK_SLUG_SECONDS:
            return kept[1]
        try:
            proj = Network._project(self, project)
        except NetworkError:
            return None
        answer = proj["slug"] if self.cfg(proj).get("kind") == "fork" else None
        if len(cache) > 256:
            cache.clear()
        cache[project] = (now, answer)
        return answer

    def _rom_only(self, project: str | None, what: str) -> None:
        if self.fork_slug(project):
            raise NetworkError(f"{what} is for ROM projects. In a fork, the project's own headers and source files are "
                               "the shared context: use read_file, search_code and edit_file")

    @contextmanager
    def judging_symbols(self, project_id: int, extra: list[Symbol]):
        """For this thread only, also resolve names the project doesn't have yet: a pull compiles origin's C against
        them before the merged save is read in."""
        table = self.symbols(project_id).copy()
        for symbol in extra:
            table.alias(symbol)
        tables = self._judged_symbols.__dict__.setdefault('tables', {})
        tables[project_id] = table
        try:
            yield
        finally:
            del tables[project_id]

    def symbols(self, project_id: int) -> SymbolTable:
        judged = getattr(self._judged_symbols, 'tables', {})
        if project_id in judged:
            return judged[project_id]
        if project_id in self._sym_override:
            return self._sym_override[project_id]
        # One lock used to guard every project's table, cached reads included. Cross-game reuse visits more
        # games than the cache keeps (MAX_SYMS), so it rebuilt tables all the time, and opening any project waited
        # behind another game's build. A read now takes only the cache's own short lock; a build locks its project.
        cache_lock = self.__dict__.setdefault('_syms_lock', threading.Lock())
        with cache_lock:
            table = self._syms.get(project_id)
            if table is not None:
                if isinstance(self._syms, OrderedDict):
                    self._syms.move_to_end(project_id)
                return table
            build = self.__dict__.setdefault('_syms_builds', {}).setdefault(project_id, threading.Lock())
        with build:
            return self._build_symbols(project_id)

    def _build_symbols(self, project_id: int) -> SymbolTable:
        cache_lock = self.__dict__.setdefault('_syms_lock', threading.Lock())
        with cache_lock:
            table = self._syms.get(project_id)  # (built by the thread this one waited for)
            if table is not None:
                if isinstance(self._syms, OrderedDict):
                    self._syms.move_to_end(project_id)
                return table
        # The symbols alone, in address order (the order idx_symbols_addr gave them in, now said: at an address that
        # overlays share, the last one read is the address's name). This also looked every symbol up among the
        # functions, to add a function's name as an alias when the table lacked it; the table keeps every name it is
        # given (SymbolTable adds with alias=True), so that never added one, and the lookup was two thirds of the
        # query: 1.15 s of 1.5 s over a home's 235 ROM games (954,000 symbols). A donor search visits more games
        # than the cache keeps (MAX_SYMS), in every Autopilot worker, so tables are built all the time.
        rows = self.project_store(project_id).all(
            "SELECT name, address, size, kind FROM symbols WHERE project_id=? ORDER BY address, rowid", project_id)
        table = SymbolTable([Symbol(r["name"], r["address"], r["size"], r["kind"]) for r in rows],
                            lambda: _segment_scopes(self, project_id))
        with cache_lock:
            if isinstance(self._syms, OrderedDict):
                _lru_put(self._syms, project_id, table, MAX_SYMS)
            else:
                self._syms[project_id] = table
        return table

    def _rom(self, proj) -> tuple[bytes, list[split.Segment]]:
        """(ROM bytes, segments), kept while the project's settings name the same image and segments. A reimport drops
        the entry in the app, but a worker process (Autopilot, the permuter) has an engine of its own, and a compile
        that began before the reimport can put the old entry back: either judged with the old split until a restart."""
        pid = proj["id"]
        try:
            cfg = self.cfg(proj)
            layout = (cfg["rom"], cfg["segments"])
        except (KeyError, IndexError, TypeError):
            layout = None  # (a row without its settings, as some callers hold: it can only take what is cached)
        lock = self.__dict__.setdefault('_roms_lock', threading.Lock())
        layouts = self.__dict__.setdefault('_rom_layouts', {})
        with lock:
            cached = self._roms.get(pid)
            if cached is not None and (layout is None or layouts.get(pid, layout) == layout):
                if layout is not None:
                    layouts[pid] = layout  # (the same objects next time: equal at a glance)
                if isinstance(self._roms, OrderedDict):
                    self._roms.move_to_end(pid)
                return cached
        cfg = self.cfg(proj)
        rom = (Path(proj["root"]) / cfg["rom"]["file"]).read_bytes()
        segs = [split.Segment(**s) for s in cfg["segments"]]
        entry = (rom, segs)
        with lock:
            # Runtime-evidence hashes follow this cache, without retaining
            # another copy of an idle project's ROM bytes.
            hashes = self.__dict__.get('_runtime_memory_hashes')
            if hashes is not None:
                hashes.pop(pid, None)
            self._roms[pid], layouts[pid] = entry, (cfg["rom"], cfg["segments"])
            if isinstance(self._roms, OrderedDict):
                self._roms.move_to_end(pid)
                total = sum(len(item[0]) for item in self._roms.values())
                while len(self._roms) > 1 and (len(self._roms) > MAX_ROMS or total > MAX_ROM_BYTES):
                    evicted_pid, evicted = self._roms.popitem(last=False)
                    total -= len(evicted[0])
                    if hashes is not None:
                        hashes.pop(evicted_pid, None)
        return entry

    def reader(self, proj, function=None):
        """Read helpers and constants from the caller's overlay (its verified memory regions first), then the other
        segments, then data after the code in its loaded image. #230: with a caller, an address that several other
        overlays cover at different ROM offsets fails instead of guessing one, since a wrong read skips nothing."""
        rom, segs = self._rom(proj)
        offset = None
        if function is not None:
            if "rom_offset" in function.keys():
                offset = function["rom_offset"]
            else:
                row = self.project_store(proj["id"]).one("SELECT rom_offset FROM functions WHERE project_id=? AND name=?",
                                     proj["id"], function["name"])
                offset = row["rom_offset"] if row else None
        owner = next((s for s in segs if offset is not None and s.rom_start <= offset < s.rom_end), None)
        rooted = "root" in proj.keys()
        extra = None
        observed = None
        if owner is not None and rooted:
            from ...rom.memory import overlay_reader
            cfg = self.cfg(proj)
            extra = overlay_reader(Path(proj["root"]), cfg["rom"]["sha1"], owner.name)
            if function is not None and (evidence := cfg.get('runtime_memory')) is not None:
                from ...rom import runtime_memory
                cached = self.__dict__.setdefault('_runtime_memory_hashes', {})
                if proj['id'] not in cached:
                    cached[proj['id']] = hashlib.sha1(rom).hexdigest()
                observed = runtime_memory.reader(rom, evidence, function, cached[proj['id']])

        images = _load_images(self, proj) if rooted else []
        # Restrict bank data and recovered tables to the code ranges that established their mappings.
        banks = [bank for bank in (_slot_images(self, proj) if rooted and offset is not None else [])
                 if bank[0] <= offset < bank[1]]

        def read(addr: int, n: int) -> bytes | None:
            if extra is not None and (data := extra(addr, n)) is not None:
                return data
            if observed is not None and (data := observed(addr, n)) is not None:
                return data
            for _, _, start, vram, end in banks:
                if vram <= addr and addr + n <= end:
                    return rom[start + addr - vram:start + addr - vram + n]
            if owner is not None and owner.contains(addr, n):
                candidates = [owner]
            else:
                candidates = [s for s in segs if s.contains(addr, n)]
                if owner is not None and owner.exclusive_ram_id:
                    # A split overlay can have several disjoint ROM segments in the same loaded image.
                    # Its scope and ROM-to-RAM delta identify those siblings even when another overlay
                    # occupies their address; without both facts the read remains ambiguous.
                    siblings = [s for s in candidates if s.exclusive_ram_id == owner.exclusive_ram_id
                                and s.vram - s.rom_start == owner.vram - owner.rom_start]
                    if siblings:
                        candidates = siblings
            offsets = {s.rom_start + addr - s.vram for s in candidates}
            # None means unbacked memory to the linker and skips verification. Ambiguity must fail instead.
            if function is not None and len(offsets) > 1:
                raise NetworkError(f"Cannot verify bytes at 0x{addr:X}: multiple ROM overlays cover this address "
                                   "and the caller's ROM offset does not select one.")
            if candidates:
                at = candidates[0].rom_start + addr - candidates[0].vram
                return rom[at:at + n]
            for start, vram, end in images:  # data after the code, in the same loaded image
                if vram <= addr and addr + n <= end and start + addr - vram + n <= len(rom):
                    at = start + addr - vram
                    return rom[at:at + n]
            return None

        if owner is not None:
            delta = owner.vram - owner.rom_start

            def own_image(addr: int, n: int) -> bytes | None:
                """The bytes loaded with the caller's code at its ROM-to-RAM offset, whether or not a segment maps
                them: for the judge's constants. None past the ROM, or beyond code that loads at another offset
                (a game that copies an overlay's data on its own keeps it elsewhere in the ROM)."""
                if addr < 0x80000000 <= owner.vram:
                    addr |= 0x80000000  # a module linked without its KSEG0 bit (split.unrelocated_data)
                at = addr - delta
                if at < 0 or at + n > len(rom):
                    return None
                low, high = min(at, owner.rom_start), max(at + n, owner.rom_end)
                if any(s.rom_start < high and low < s.rom_end and s.vram - s.rom_start != delta for s in segs):
                    return None
                return rom[at:at + n]
            read.own_image = own_image
        return read

    def _function(self, name: str, project: str | None):
        """Functions can also be named by address (0x80001234), handy for agents reading assembly, and the way
        agents write names they read elsewhere (see _loose_functions)."""
        if project:
            self._project(project)
        m = _ADDRESS.match(name.strip()) if name else None
        if m:
            proj = self._project(project)
            row = self.project_store(proj["id"]).one("SELECT * FROM functions WHERE project_id=? AND vram=?", proj["id"], int(m.group(1), 16))
            if row is not None:
                return row
        try:
            return super()._function(name, project)
        except NetworkError as e:
            rows = self._loose_functions(name, project) if name else []
            if len(rows) == 1:
                return rows[0]
            if rows:
                raise NetworkError(self._ambiguous(name, rows)) from None
            near = self._near_names(name, project) if name else []
            if near:
                raise NetworkError(f"{e}. Did you mean: {', '.join(near)}?") from None
            raise

    def _near_names(self, name: str, project: str | None, n: int = 5) -> list[str]:
        """Function names close to one that doesn't exist (a typo, another spelling of the symbol)."""
        import difflib

        try:
            proj = self._project(project)
        except NetworkError:
            return []
        sym = name.strip().strip("`'\"").split("@", 1)[0].split("(", 1)[0].strip()
        if len(sym) < 3:
            return []
        from ..metadata_rows import rows as metadata_rows
        rows = metadata_rows(self.project_store(proj["id"]), ('name',), "SELECT name FROM functions WHERE project_id=? AND (name LIKE ? OR name LIKE ?) LIMIT 4000",
                              proj["id"], f"%{sym[-6:]}%", f"{sym[:4]}%")
        names = [r["name"] for r in rows]
        return difflib.get_close_matches(sym, names, n=n, cutoff=0.6) or [x for x in names if sym in x][:n]

    def _loose_functions(self, name: str, project: str | None) -> list:
        """Functions an agent may mean by a name that isn't stored as such: the plain symbol of a function whose
        name repeats across a fork's files (stored as symbol@unit), symbol@unit for one that doesn't repeat,
        Class::method, a name with its parameter list or in quotes."""
        name, project = self._function_reference(name, project)
        try:
            proj = self._project(project)
        except NetworkError:
            return []
        text = name.strip().strip("`'\"").strip()
        sym, _, unit = text.partition("@")
        unit, _, nth = unit.partition("#")
        sym = sym.split("(", 1)[0].strip()
        if not sym:
            return []
        # A C++ function as written (`InitFog`, `CDriver::CalcSpeed`) is found by its demangled name, which starts
        # with its return type and convention (`bool __cdecl InitFog(...)`, `public: float __thiscall
        # CDriver::CalcSpeed(float)`): agents sent those and got "no function" back
        like = sym.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = self.project_store(proj["id"]).all(
            "SELECT * FROM functions WHERE project_id=? AND (name=? OR substr(name,1,?)=? "
            "OR json_extract(meta,'$.symbol')=? OR json_extract(meta,'$.real')=? "  # (a PC game's: rename_symbol)
            "OR substr(json_extract(meta,'$.demangled'),1,?)=? "
            "OR json_extract(meta,'$.demangled') LIKE ? ESCAPE '\\') ORDER BY name",
            proj["id"], sym, len(sym) + 1, sym + "@", sym, sym, len(sym) + 1, sym + "(", f"% {like}(%")
        if not rows and "::" not in sym and len(sym) >= 4:  # a method by its own name: Class::sym
            rows = self.project_store(proj["id"]).all("SELECT * FROM functions WHERE project_id=? AND json_extract(meta,'$.demangled') "
                                  "LIKE ? ESCAPE '\\' ORDER BY name", proj["id"], f"%::{like}(%")
        if unit:
            rows = ([r for r in rows if r["unit"] == unit] or [r for r in rows if r["unit"].endswith(unit)]
                    or [r for r in rows if r["unit"].startswith(unit)] or [r for r in rows if unit in r["unit"]])
        if nth.isdigit() and len(rows) > 1:
            rows = [r for r in rows if (json.loads(r["meta"] or "{}").get("nth", 0) + 1) == int(nth)] or rows
        return [r for r in rows if r["status"] != "nosource"] or rows  # ones in files without source can't be worked on

    @staticmethod
    def _ambiguous(name: str, rows: list) -> str:
        listing = "\n".join(f"- {r['name']} ({r['status']}, {r['n_insns']} instructions)" for r in rows[:12])
        more = f"\n... and {len(rows) - 12} more" if len(rows) > 12 else ""
        return (f"{name!r} is the name of {len(rows)} functions in different files; pass the full name:\n"
                f"{listing}{more}")

    def resolve_function(self, agent: Agent | None, project: str | None, name: str) -> str:
        """The stored name for what an agent calls a function: when a plain name fits several, the one the agent
        holds a claim on."""
        try:
            return self._function(name, project)["name"]
        except NetworkError:
            rows = self._loose_functions(name, project) if name else []
            held = []
            if agent:
                # Loose-name candidates already identify the relevant projects.
                for pid in {row['project_id'] for row in rows}:
                    held.extend(self.project_store(pid).all(
                        'SELECT f.id,f.unit FROM claims c JOIN functions f ON f.id=c.function_id '
                        'WHERE c.agent_id=? AND f.project_id=?', agent.id, pid))
            if held and len(rows) > 1:  # one it holds, else the one in the file (or module) it works in
                ids, units = {h["id"] for h in held}, {h["unit"] for h in held}
                modules = {u.split("/", 1)[0] for u in units}
                for pick in ([r for r in rows if r["id"] in ids], [r for r in rows if r["unit"] in units],
                             [r for r in rows if r["unit"].split("/", 1)[0] in modules]):
                    if len(pick) == 1:
                        return pick[0]["name"]
            raise

    def _update_cfg(self, slug: str, change, *, synchronize=True) -> dict:
        """Change a project's config in one transaction (change(cfg) edits it in place)."""
        if synchronize:
            proj = self._project(slug)
        else:
            with self.progress.view():
                proj = self._project(slug)
        with self.project_store(proj["id"]).tx() as db:
            cfg = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (proj["id"],)).fetchone()["config"])
            change(cfg)
            from .. import function_profile_suggestions
            function_profile_suggestions.compact(cfg)  # (a closed suggestion's C: dead weight every parse pays for)
            db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), proj["id"]))
        if synchronize:self.progress.sync(slug, force=True)
        return cfg

    def _local_identity_name(self, name: str) -> str:
        row = self.store.one("SELECT id FROM agents WHERE name=?", name)
        # Saves can credit room members (@name) or older helpers with long names. Those labels aren't valid
        # new runner names; keep existing identities, and give new ones a stable name without merging credits.
        if row is None and (not name or len(name) > 40 or not all(c.isalnum() or c in "-_." for c in name)):
            suffix = hashlib.sha256(name.encode("utf-8")).hexdigest()[:12]
            label = re.sub(r"[^A-Za-z0-9._-]+", "-", name).strip("-._") or "restored"
            name = f"{label[:27]}-{suffix}"
        return name

    def attribution_agent(self, name: str) -> Agent:
        """Credit saved work without issuing, rotating or exposing a runner's credentials."""
        name = self._local_identity_name(name)
        with self.store.tx() as db:
            row = db.execute("SELECT id,name,owner,trusted FROM agents WHERE name=?", (name,)).fetchone()
            if row is None:
                now = time.time()
                # This identity has no usable bearer token. Starting a runner explicitly issues one later.
                db.execute("INSERT INTO agents(name,owner,token_hash,created_at,trusted,origin,terms_accepted_at) "
                           "VALUES(?,?,?,?,?,?,?)", (name, "you", "attribution:" + secrets.token_hex(24), now, 1, "local", now))
                row = db.execute("SELECT id,name,owner,trusted FROM agents WHERE name=?", (name,)).fetchone()
        return Agent(row["id"], row["name"], row["owner"], bool(row["trusted"]))

    def local_agent(self, name: str) -> tuple[Agent, str]:
        """Issue credentials for a runner; attribution-only callers must use attribution_agent."""
        name = self._local_identity_name(name)
        row = self.store.one("SELECT id FROM agents WHERE name=?", name)
        if row is None:
            try:
                return self.authenticate(token := self.register_agent(name, "you", trusted=True, origin="local")), token
            except NetworkError:
                # Another process made it first: Autopilot workers each start their run with this call, and two on a new
                # home both found no row (one run ended as "agent name 'autopilot' is taken").
                row = self.store.one("SELECT id FROM agents WHERE name=?", name)
                if row is None:
                    raise
        if row is not None:
            token = "dn_" + secrets.token_urlsafe(24)
            with self.store.tx() as db:
                db.execute("UPDATE agents SET token_hash=?, origin='local' "
                           "WHERE id=?", (hash_token(token), row["id"]))
        else:
            token = self.register_agent(name, "you", trusted=True, origin="local")
        return self.authenticate(token), token

    def remove_project(self, slug):
        # Archive before deleting any records or files. An archive failure keeps the project intact.
        self.match_library.archive_project(self.project_row(slug))
        self.__dict__.pop('_fork_slugs', None)
        return super().remove_project(slug)


def _slot_images(net, proj) -> list[tuple[int, int, int, int, int]]:
    """Owner-scoped ROM data inferred from banks and bounded jump-table dispatches."""
    cache = net.__dict__.setdefault("_slot_images", OrderedDict())
    rom_entry = net._rom(proj)[1]  # (as in _split_facts)
    key = proj["root"]
    if cache.get(key, (None,))[0] is not rom_entry:
        import yaml
        banks = []
        for config in sorted(Path(proj["root"]).glob("*.yaml")):
            try:
                data = yaml.safe_load(config.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                continue
            if isinstance(data, dict) and isinstance(data.get("segments"), list):
                if (data.get("options") or {}).get("target_path") in (None, net.cfg(proj)["rom"].get("file")):
                    rom = net._rom(proj)[0]
                    big_endian = bool(net.cfg(proj).get("big_endian", True))
                    banks = split.slot_data(data, rom, big_endian=big_endian)
                    occupied = [(vram, end) for _, vram, end in _load_images(net, proj)]
                    occupied.extend((vram, end) for _, _, _, vram, end in banks)
                    banks.extend(split.validated_tail_tables(data, rom, big_endian=big_endian, occupied=occupied))
                    # (a bank's tables past other segments: only always-loaded memory rules them out)
                    banks.extend(split.bank_tables(data, rom, big_endian=big_endian, occupied=[
                        (vram, end) for _, vram, end in _load_images(net, proj)]))
                    # last: the ranges above can be data proven to be loaded elsewhere
                    cfg = net.cfg(proj)
                    if cfg.get("platform"):
                        console = consoles.get(cfg["platform"])
                        overlays = console.overlay_images(rom, cfg["segments"])
                        banks.extend(split.own_images(cfg["segments"], overlays))
                        # First: the loader's own proof outranks every guess above, and holds where the split put
                        # the code at another address (an import merged nine of one game's files into a segment).
                        banks[:0] = [(start, start + end - vram, start, vram, end)
                                     for start, vram, end in console.loader_images(rom, cfg["segments"])]
                break
        if isinstance(cache, OrderedDict):
            _lru_put(cache, key, (rom_entry, banks), MAX_IMAGES)
        else:
            cache[key] = (rom_entry, banks)
    elif isinstance(cache, OrderedDict):
        cache.move_to_end(key)
    return cache[key][1]


def _segment_scopes(net, project_id: int) -> dict[str, tuple[int, int]]:
    """The addresses each of a ROM project's segments holds (SymbolTable.scopes): the recorded segments, and from the
    split configuration where each one's .bss ends."""
    proj = net.project_store(project_id).one("SELECT * FROM projects WHERE id=?", project_id)
    segments = net.cfg(proj).get("segments") or [] if proj is not None else []
    scopes = {s["name"]: (s["vram"], s["vram"] + s["rom_end"] - s["rom_start"]) for s in segments}
    if not scopes:
        return scopes
    try:
        return scopes | _split_facts(net, proj)[1]
    except (OSError, NetworkError):  # the game's files are away: its recorded segments still say most of it
        return scopes


def _load_images(net, proj) -> list[tuple[int, int, int]]:
    """The ROM project's loaded images (split.load_images), from its splat config."""
    return _split_facts(net, proj)[0]


def _split_facts(net, proj) -> tuple[list[tuple[int, int, int]], dict[str, tuple[int, int]]]:
    """(loaded images, segment scopes) from a ROM project's splat config, read together: parsing one takes seconds."""
    cache = net.__dict__.setdefault("_images", OrderedDict())
    # Rebuilt with the ROM's segments (a reimport drops both). Their list itself is held, not the entry's id: Python
    # gives a dropped entry's id to the next one, and the old split's images then passed for the new one's.
    rom_entry = net._rom(proj)[1]
    key = proj["root"]  # (a project's folder: every row the reader is given has one)
    if cache.get(key, (None,))[0] is not rom_entry:
        import yaml
        images, scopes = [], {}
        for config in sorted(Path(proj["root"]).glob("*.yaml")):
            try:
                data = yaml.safe_load(config.read_text(encoding="utf-8"))
            except (OSError, yaml.YAMLError):
                continue
            if isinstance(data, dict) and isinstance(data.get("segments"), list):
                # The raw data after the code is read from the ROM the split describes, only when that is the
                # project's: a packed game's split is of its unpacked copy, at other offsets.
                own = (data.get("options") or {}).get("target_path") in (None, net.cfg(proj)["rom"].get("file"))
                images = split.load_images(data, net._rom(proj)[0] if own else None,
                                           big_endian=bool(net.cfg(proj).get("big_endian", True)))
                scopes = split.segment_scopes(data)
                break
        if isinstance(cache, OrderedDict):
            _lru_put(cache, key, (rom_entry, (images, scopes)), MAX_IMAGES)
        else:
            cache[key] = (rom_entry, (images, scopes))
    elif isinstance(cache, OrderedDict):
        cache.move_to_end(key)
    return cache[key][1]
