"""Importing a game: its console (consoles/: the connector) says what the file is and how its games are imported.
ROM mode's import is here: split the program (splat), make every function's target and the project's first
header, with what the console adds (more code to split, the game's own symbols, a test of which compiler built it).
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from contextlib import ExitStack, contextmanager
from contextvars import ContextVar
from pathlib import Path

from ... import consoles, scoring, seeds, toolchains
from ...network import NetworkError
from ...project import compiler_for, function_compiler_key
from ...rom import DisassemblyTimeout, Picked, RomError, split
from ...rom.symbols import AUTO_NAME, Symbol, SymbolTable
from .. import recompile_review
from .common import BASE_HEADER, GP_NOTE, data_preview, slugify

# what the first header defines already: the game's typedefs of these names are left out (consoles/ps2/cheader.py)
_HEADER_NAMES = {name for pair in re.findall(r"typedef [^;]*\b(\w+);|#define (\w+)", BASE_HEADER) for name in pair if name}
DEBUG_TYPES_NOTE = """
/* The game's own types, from the debug information it shipped with: each field is at the offset the game has it
 * (the comments say where). Use these names; don't declare them again. */
"""
DEBUG_TYPES_FILE = "debug_types.h"
HEADER_CHECK = "int decomp_header_check;"  # a source that needs nothing but the header to compile


def _retained_join_metadata(fn, old, target, previous, heads):
    """Keep a freshly re-proven join's decision when only relocations changed."""
    if (old is None or fn.name not in heads or old['name'] != fn.name or old['rom_offset'] != fn.rom
            or old['vram'] != fn.vram or old['target'] != target.code):
        return {}
    return {key: previous[key] for key in ('boundary_decision', 'boundary_archives', 'boundary_split_from')
            if key in previous}


def _same_or_extended_analysis(project, image, digest):
    """Keep verified old entries when a new analysis only appends programs."""
    info = json.loads(project['config']).get('rom', {})
    expected = info.get('analysis_sha1')
    if expected == digest:
        return True
    name = info.get('file')
    if not isinstance(name, str) or not isinstance(expected, str):
        return False
    root = Path(project['root']).resolve()
    path = root / name
    try:
        if not path.resolve().is_relative_to(root) or path.is_symlink():
            return False
        old = path.read_bytes()
    except (OSError, ValueError, RuntimeError):
        return False
    return bool(old) and hashlib.sha1(old).hexdigest() == expected.lower() and image.startswith(old)


def _verified_original_analysis(project, picked):
    """Read the old analysis only when both imports use the verified same cartridge."""
    info = json.loads(project['config']).get('rom', {})
    expected = info.get('sha1')
    analysis_sha1 = info.get('analysis_sha1')
    program, analysis = info.get('program') or info.get('file'), info.get('file')
    if not all(isinstance(value, str) for value in (expected, analysis_sha1, program, analysis)):
        return None
    if hashlib.sha1(picked.data).hexdigest() != expected.lower():
        return None
    root = Path(project['root']).resolve()
    paths = [root / program, root / analysis]
    try:
        if any(path.is_symlink() or not path.resolve().is_relative_to(root) for path in paths):
            return None
        original, old = (path.read_bytes() for path in paths)
    except (OSError, ValueError, RuntimeError):
        return None
    if hashlib.sha1(original).hexdigest() != expected.lower() or hashlib.sha1(old).hexdigest() != analysis_sha1.lower():
        return None
    return old


class _ReimportClaimBusy(NetworkError):
    """A saved-source check must wait for the current claimant."""


@contextmanager
def _reimport_claim(net, slug, name, agent):
    """Release only the temporary claim made for this saved-source check."""
    fn = net._function(name, slug)
    store = net.project_store(fn['project_id'])
    with store.lock:
        lock = net._attempt_locks.setdefault((agent.id, fn['id']), threading.RLock())
    with lock:
        claimed = None
        with store.tx() as db:
            current = db.execute('SELECT * FROM functions WHERE id=?', (fn['id'],)).fetchone()
            # Saved authors can hold another function in the editor. This scoped claim
            # retains attribution without taking or releasing that other claim.
            held = db.execute('SELECT 1 FROM claims WHERE function_id=?', (fn['id'],)).fetchone()
            if held:
                raise _ReimportClaimBusy(f'{name} is already claimed.')
            if current is not None and current['status'] == 'open':
                claimed = time.time()
                net._open_claim(db, current, agent, claimed, net._project(slug))
        previous = getattr(net._compile_ahead_local, 'reimport_claim', None)
        if claimed is not None:
            net._compile_ahead_local.reimport_claim = (fn['project_id'], fn['id'], agent.id, claimed)
        try:
            yield
        finally:
            net._compile_ahead_local.reimport_claim = previous
            if claimed is not None:
                with store.tx() as db:
                    deleted = db.execute('DELETE FROM claims WHERE function_id=? AND agent_id=? AND claimed_at=?',
                                         (fn['id'], agent.id, claimed)).rowcount
                    if deleted:
                        net._event(db, fn['project_id'], agent.id, 'release', fn['name'])


@contextmanager
def _queued_reimport_claim(net, slug, name, agent, log, check_cancel):
    """Wait without holding the claimant's locks, and let the reimport be stopped."""
    waiting = False
    with ExitStack() as stack:
        while True:
            check_cancel()
            try:
                stack.enter_context(_reimport_claim(net, slug, name, agent))
                break
            except _ReimportClaimBusy:
                if not waiting:
                    log(f'{name}: waiting for its current claim before checking saved C.')
                    waiting = True
                time.sleep(0.2)
        yield


def pair_old_functions(rows, functions) -> dict:
    """The old function each new one continues, by the new one's name. By address first (see above), and a game's
    overlay can put a second function at an address the main code has one at: each old function pairs once, the one
    with the same name first. Paired by address alone the second twin was left unpaired, and its name (held by the
    old twin that the first took) was inserted again: UNIQUE constraint failed."""
    by_vram: dict = {}
    for r in rows:
        if r["vram"] is not None:
            by_vram.setdefault(r["vram"], []).append(r)
    by_name = {r["name"]: r for r in rows}
    paired_ids: set = set()
    paired: dict = {}
    for fn in functions:
        here = [r for r in by_vram.get(fn.vram, ()) if r["id"] not in paired_ids]
        old = next((r for r in here if r["name"] == fn.name), None) or (here[0] if here else None)
        if old is None:
            old = by_name.get(fn.name)
            if old is not None and old["id"] in paired_ids:
                old = None
        if old is not None:
            paired[fn.name] = old
            paired_ids.add(old["id"])
    return paired


def _carry_moved_compilers(cfg, functions, old_functions):
    """Keep the compiler of every function whose bank moved to a corrected RAM address, in `cfg` (the new config,
    with the old profiles and ranges in it). Both are stored by RAM address: left alone, a moved function's own
    profile no longer applies, its saved C is judged again with the project's default compiler, and its match reopens."""
    before = {**cfg, 'function_compilers': dict(cfg.get('function_compilers') or {})}
    profiles = dict(before['function_compilers'])
    moved = []
    for fn in functions:
        old = old_functions.get(fn.name)
        if (old is None or fn.rom is None or old['rom_offset'] != fn.rom
                or old['vram'] is None or old['vram'] == fn.vram):
            continue
        used = compiler_for(before, old['vram'], old)
        own = None
        for key in (function_compiler_key(old), str(fn.rom)):
            if profiles.get(key) and profiles[key].get('vram') == old['vram']:
                own = profiles.pop(key)
                break
        moved.append((fn, old, used, own))
    for fn, old, used, own in moved:
        now = compiler_for({**cfg, 'function_compilers': profiles}, fn.vram, vars(fn))
        if own or (now['toolchain'], now.get('flags')) != (used['toolchain'], used.get('flags')):
            profiles[function_compiler_key({'rom_offset': fn.rom, 'vram': fn.vram})] = {
                **(own or {}), 'function': old['name'], 'vram': fn.vram,
                'toolchain': used['toolchain'], 'flags': used.get('flags')}
    if moved:
        cfg['function_compilers'] = profiles


def _declaration(text, name):
    """The one-line declaration of `name` that starts at the margin of `text`, or None."""
    for line in re.findall(rf'^[A-Za-z_][^\n{{}}=]*\b{re.escape(name)}\b[^\n{{}}=]*;', text, re.M):
        if not line.startswith(('return ', 'typedef ', '#')):
            return line
    return None


def _preserve_moved_references(source, moved, symbols, *, current_name=None, header=''):
    """Give saved C stable names for symbols whose new mapping changed their address. `header` is the context the
    source compiles with: a name it declares there is declared again under its new name, or the source stops
    compiling (two matches of an N64 platformer used a `u16 func_X;` the header had for plain data)."""
    from ..function_names import rename_identifiers

    replacements = {}
    declarations = []
    for name, address in moved.items():
        # The definition and recursive calls must keep the function being rejudged.
        if name == current_name:
            continue
        if name not in source or rename_identifiers(source, {name: '__reimport_probe'}) == source:
            continue
        stem = f'reimport_ref_{address:08X}'
        alias = stem
        suffix = 1
        while alias in symbols.by_name and symbols.by_name[alias].address != address:
            alias = f'{stem}_{suffix}'
            suffix += 1
        if alias not in symbols.by_name:
            symbols.add(Symbol(alias, address, 0, 'data'), alias=True, reindex=False)
        replacements[name] = alias
        if _declaration(source, name) is None and (line := _declaration(header, name)):
            line = rename_identifiers(line, {name: alias})
            declarations.append(line if line.startswith(('extern ', 'static ')) else f'extern {line}')
    if not replacements:
        return source
    return ''.join(f'{line}\n' for line in declarations) + rename_identifiers(source, replacements)


def _unit_header(db, pid, unit):
    row = db.execute('SELECT header FROM context_versions WHERE project_id=? AND unit=? ORDER BY version DESC LIMIT 1',
                     (pid, unit)).fetchone() if unit else None
    return row['header'] or '' if row else ''


def _recreated_matches(net, pid, gone, compatible_analysis):
    """Keep and rejudge saved C if boundary repair recreated the exact entry."""
    if not compatible_analysis:
        return []
    store = net.project_store(pid)
    saved = [old for old in gone.values() if old['rom_offset'] is not None and
             (old['status'] == 'matched' and old['matched_source'] or old['status'] == 'open' and old['best_source'])]
    if not saved:
        return []
    rows = store.all('SELECT id,name,rom_offset,vram,size,target,status FROM functions '
                     'WHERE project_id=? AND name IN (SELECT value FROM json_each(?))',
                     pid, json.dumps([old['name'] for old in saved]))
    by_name = {row['name']: row for row in rows}
    result = []
    for old in saved:
        row = by_name.get(old['name'])
        if (row is not None and row['status'] != 'matched'
                and (row['rom_offset'], row['vram'], row['size'], row['target']) ==
                    (old['rom_offset'], old['vram'], old['size'], old['target'])):
            source=old['matched_source'] if old['status']=='matched' else old['best_source']
            agent=old['matched_agent_id'] if old['status']=='matched' else old['best_agent_id']
            # Keep it on the recreated row before the judge runs, so cancellation
            # or an unavailable compiler cannot strand the source only in notes.
            with store.tx() as db:
                db.execute('UPDATE functions SET best_source=?,best_agent_id=?,best_score=MAX(1,COALESCE(n_insns,1))*100 '
                           'WHERE id=? AND status=\'open\' AND best_source IS NULL',(source,agent,row['id']))
            result.append((old['name'],source,agent))
    return result


# Names for a new ROM project's functions from another source, by the game's SHA-1: `lookup(sha1)` gives splat's
# symbol_addrs.txt lines (the app's routes look on decompile.wtf: public_progress.published_names). Set only around
# an import the user started, so a test, a reimport or a restored save never asks the network.
_published_names: ContextVar = ContextVar("published_names", default=None)


@contextmanager
def names_from(lookup):
    token = _published_names.set(lookup)
    try:
        yield
    finally:
        _published_names.reset(token)


class ImportMixin:
    def import_rom(self, data: bytes | Path, *, toolchain: str | None = None, flags: list[str] | None = None,
                   confirmed: bool = False, name: str = "", log=print, scope: str | None = None,
                   options: dict | None = None, project_layout: bool = False, on_new_rom=None) -> str:
        """Import a game the user owns (ROM bytes, or a file such as a disc image): split it, store every function
        as a target. Returns the slug. `scope`: what the project covers, where its console sets library code aside
        ("game", the default, or "program": forks/project.py SCOPES). `options`: answers to the console's
        import_options. `project_layout`: a ROM-mode game also gets its project folder (setup_project_layout);
        if that fails the import still stands, and the project page can set it up again.
        `on_new_rom` receives the slug only when the ROM split created a project."""
        if not confirmed:
            raise NetworkError("confirm that this is your own legally obtained copy of the game")
        if isinstance(data, Path) and data.is_dir():  # a game that is a folder (a PC game: its .exe and DLLs)
            data = consoles.game_in(data)
            log(f"the game's program in that folder: {data.name}")
        console = consoles.identify(data)
        slug = console.import_game(self, data, toolchain=toolchain, flags=flags, name=name, log=log, scope=scope,
                                   options=options, on_new_rom=on_new_rom)
        if project_layout and not self.fork_slug(slug):  # a project-mode game is a project folder already
            from ...rom.export import ExportError
            try:
                self.setup_project_layout(slug, log=log)
            except (NetworkError, ExportError, OSError) as e:
                log(f"The game is imported, but its project folder couldn't be set up: {e}. "
                    "Set it up again from the project page's Export panel.")
        return slug

    def saved_file(self, data: bytes | Path, name: str) -> Path:
        """A game sent as bytes, saved to a file first (PROJECT mode's tools read files); a file stays where it is."""
        if isinstance(data, (str, Path)):
            return Path(data)
        uploads = self.workspace / ".decomp" / "uploads"
        uploads.mkdir(parents=True, exist_ok=True)
        path = uploads / Path(name).name
        path.write_bytes(data)
        return path

    def import_split(self, console: consoles.Console, picked: Picked, *, toolchain: str | None = None,
                     flags: list[str] | None = None, log=print, reimport_slug: str | None = None,
                     on_new_rom=None, rejudge_out: list | None = None) -> str:
        """ROM mode: split the program `console` read from the user's file, store every function as a target."""
        if reimport_slug is None:
            return self._import_split(console, picked, toolchain=toolchain, flags=flags, log=log,
                                      on_new_rom=on_new_rom)
        with self.progress.rebuilding(reimport_slug):
            return self._reimport_split(console, picked, toolchain=toolchain, flags=flags, log=log,
                                        reimport_slug=reimport_slug, rejudge_out=rejudge_out)

    def _reimport_split(self, console, picked, *, toolchain, flags, log, reimport_slug, rejudge_out):
        proj = self._project(reimport_slug)
        cfg = json.loads(proj["config"])
        if cfg.get("kind") != "rom" or self.console(proj).id != console.id:
            raise NetworkError("choose a game for the same console as this project")
        if reimport_slug in self.rooms or reimport_slug in self.links:
            raise NetworkError("leave the shared room before reimporting this game")
        root = Path(proj["root"])
        if not root.is_dir():
            raise NetworkError("the project folder is missing; restore it before reimporting")
        if (root / ".git").exists() or (root / ".git").is_symlink():
            raise NetworkError("Reimport would replace files in the project folder's Git checkout. Move the checkout out of the analysis folder first.")
        log("Building the replacement analysis in a temporary folder; the current project is safe until the new split is ready.")
        stage = Path(tempfile.mkdtemp(prefix=f".{reimport_slug}-reimport-", dir=root.parent))
        try:
            return self._import_split(console, picked, toolchain=toolchain, flags=flags, log=log,
                                      reimport=proj, workdir=stage, rejudge_out=rejudge_out)
        finally:
            shutil.rmtree(stage, ignore_errors=True)

    def _import_split(self, console: consoles.Console, picked: Picked, *, toolchain: str | None = None,
                      flags: list[str] | None = None, log=print, reimport=None, workdir: Path | None = None,
                      on_new_rom=None, rejudge_out: list | None = None) -> str:
        rom, info = picked.data, picked.info
        check_cancel = getattr(log, "check_cancel", lambda: None)
        check_cancel()
        if reimport is None:
            for p in self.project_rows():
                if json.loads(p["config"]).get("rom", {}).get("sha1") == info["sha1"]:
                    log(f"already imported as {p['slug']}")
                    return p["slug"]
            base = slugify(info["title"])
            slug, n = base, 2
            while self.store.one("SELECT 1 FROM projects WHERE slug=?", slug) or (self.workspace / slug).exists():
                slug, n = f"{base}-{n}", n + 1
            workdir = self.workspace / slug
            workdir.mkdir(parents=True)
        else:
            slug = reimport["slug"]
            if workdir is None:
                raise ValueError("reimport needs a temporary project folder")
        (workdir / picked.filename).write_bytes(rom)
        size = f"{info['size'] // (1024 * 1024)} MiB" if info["size"] >= 1 << 20 else f"{info['size'] // 1024} KiB"
        log(f"{console.name}: {info['title']} ({info['game_code'] or 'no game code'}, "
            f"{info['region']}), {size}, looks built with {info['compiler_guess']}")
        if picked.overlays:
            log(f"{len(picked.overlays)} overlay{'s' if len(picked.overlays) != 1 else ''} on the disc: "
                + ", ".join(f"{o[0]} at 0x{o[2]:08X}" for o in picked.overlays[:6]) + (", ..." if len(picked.overlays) > 6 else ""))
        # a program that kept its symbols names its functions, and its debug sections give their types (#3)
        debug = console.debug_info(rom, _HEADER_NAMES)
        for other in picked.programs:  # the disc's other programs, split with it (a PSP game's modules)
            more = console.debug_info(other, _HEADER_NAMES)
            debug = more if debug is None else debug.merge(more) if more is not None else debug
        if debug is not None:
            log(debug.summary())
        symbols = debug.symbol_addrs() if debug is not None and debug.named else []
        lookup = _published_names.get() if reimport is None else None
        if lookup is not None:
            try:
                published = list(lookup(info["sha1"]) or [])
            except Exception as e:  # noqa: BLE001 - the page down or odd: the import goes on without its names
                log(f"Couldn't read this game's map on decompile.wtf: {e}")
                published = []
            if published:
                # after the game's own names: split._add_symbols keeps the first name an address or name has
                log(f"decompile.wtf's map of this game names {len(published)} functions: splitting with those names")
                symbols += published
        try:
            res = console.split_game(workdir, picked, log=log, symbols=symbols or None)
        except DisassemblyTimeout:
            # Removing names cannot fix an operational deadline; it repeated the whole timed-out split.
            raise
        except RomError:
            if not symbols:
                raise
            # names are a help, never the reason an import fails: split as if it had none
            log("splat refused the names it was given: splitting without them")
            shutil.rmtree(workdir / "asm", ignore_errors=True)
            res = console.split_game(workdir, picked, log=log)
        empty = [fn for fn in res.functions if fn.size <= 0]
        if empty:
            # #297: a splitter can hand back a start with no bytes (on GBA, luvdis named a literal-pool word). A
            # size-0 function has nothing to compile or judge, and it stopped a project from being saved. Leave it
            # out here, before its symbol or row exists, so no console can store one.
            log(f"left out {len(empty)} function(s) with no bytes: "
                + ", ".join(fn.name for fn in empty[:8]) + (", ..." if len(empty) > 8 else ""))
            res.functions = [fn for fn in res.functions if fn.size > 0]
        if reimport is not None and not res.functions:
            raise NetworkError("the selected game produced no functions; the existing project was left unchanged")
        if reimport is not None:
            log(f"New split ready: {len(res.functions)} functions and {len(res.data)} data entries. Preparing to replace the old analysis.")
        if res.image and res.image != picked.filename:  # splat works on a flat image made from the program
            rom = (workdir / res.image).read_bytes()

        analysis_sha1 = hashlib.sha1(rom).hexdigest()
        retained_reimport_snapshot = None
        compatible_analysis = reimport is not None and _same_or_extended_analysis(reimport, rom, analysis_sha1)
        old_verified_analysis = None
        old_analysis_sha1 = json.loads(reimport['config']).get('rom', {}).get('analysis_sha1') if reimport is not None else None
        if reimport is not None and (not compatible_analysis or old_analysis_sha1 != analysis_sha1):
            # (also for an analysis that only appended programs: its old functions keep their ROM offsets, which
            # pair them when programs share addresses, as two programs linked at one address do)
            old_verified_analysis = _verified_original_analysis(reimport, picked)
        if compatible_analysis:
            old_rows = self.project_store(reimport['id']).all(
                'SELECT name,rom_offset,vram,size,target,unit,meta,gone_mark,status FROM functions WHERE project_id=? ORDER BY id', reimport['id'])
            if console.preserve_reimport_entries(self, reimport, res, rom, old_rows, log):
                retained_reimport_snapshot = [tuple(row) for row in old_rows]
        if reimport is not None and console.recompiler is not None:
            recompile_review.keep_reviewed_on_reimport(self, reimport, res, rom, analysis_sha1, log)

        chosen = bool(toolchain or flags or reimport is not None)  # a reimport keeps the project's compiler
        toolchain = toolchain or console.default_compiler(info, res.compiler)
        if info.get("compiler_why") and not chosen:
            log(f"Compiler {toolchain}: {info['compiler_why']}")
        cfg = {
            "kind": "rom", "platform": console.id, "big_endian": picked.big_endian, "gp": res.gp,
            "rom": {**info, "file": res.image or picked.filename, "program": picked.filename,
                    "analysis_sha1": analysis_sha1},
            "segments": [vars(s) for s in res.segments],
            "coverage_notes": getattr(res, 'coverage_notes', []),
            "compiler": {"toolchain": toolchain, "flags": flags, "timeout": 20},
            "legal": {"basis": "personal-copy", "license": "personal use only",
                      "statement": "imported by the owner of this copy of the game, who confirmed it was legally obtained",
                      "confirmed_at": time.time()},
            "context": {"file": None},
        }
        if res.analysis_banks:
            cfg['donor_overlays'] = res.analysis_banks
            cfg['rom']['donor_analysis_base'] = res.analysis_base
        if getattr(res, 'runtime_memory', None):
            cfg['runtime_memory'] = res.runtime_memory
        cfg["compiler"]["flags"] = flags or console.default_flags(toolchain, consoles.small_gp(cfg))  # (its rom facts)
        if reimport is not None:
            old_cfg = json.loads(reimport["config"])
            old_memory = old_cfg.get('runtime_memory')
            if isinstance(old_memory, dict) and old_memory.get('image_sha1') == analysis_sha1:
                from ...rom import runtime_memory
                cfg['runtime_memory'] = runtime_memory.merge_manifests(rom, old_memory, cfg.get('runtime_memory'))
            for key, value in old_cfg.items():
                if key not in {"kind", "platform", "big_endian", "gp", "rom", "segments", "legal", "coverage_notes", "donor_overlays", "runtime_memory"}:
                    cfg[key] = value
            cfg["compiler"] = old_cfg.get("compiler", cfg["compiler"])
            cfg.pop("export", None)
            cfg.pop("autopilot", None)
            cfg.pop("kernel_calls_named", None)
            cfg.pop("system_calls_named", None)
        # what the split knows another compiler built, where the project (a reimported one) has no range of its own
        held = cfg.get("compiler_ranges") or []
        if ranges := [new for new in console.initial_compiler_ranges(res.functions, cfg["compiler"])
                      if not any(r["start"] < new["end"] and new["start"] < r["end"] for r in held)]:
            cfg["compiler_ranges"] = sorted([*held, *ranges], key=lambda r: r["start"])
        header = BASE_HEADER.format(title=info["title"]) + (GP_NOTE if consoles.small_gp(cfg) else "")
        header += self._debug_types(debug, cfg, workdir, log)
        # Name unique assembly signatures before building symbols. A reimport
        # preserves existing names because saved caller C can reference them.
        assembly_original_names = {}
        from ..sdk_assembly import known_identity, known_proof
        sdk_sizes = set(console.sdk_assembly_sizes) | set(console.sdk_linked_sizes)
        assembly_sizes = set(console.known_assembly_sizes) | sdk_sizes
        if reimport is None and assembly_sizes:
            from ..function_names import generated
            leads = []
            byte_order = 'big' if picked.big_endian else 'little'
            for fn in res.functions:
                check_cancel()
                if fn.size not in assembly_sizes:
                    continue
                code = b''.join(line.word.to_bytes(4, byte_order) for line in fn.lines)
                name = console.known_assembly_name(code)
                if name:
                    leads.append((fn, name, 'assembly_exact_digest'))
                elif fn.size in sdk_sizes:
                    hint = known_identity(console, cfg, code)
                    if hint:
                        leads.append((fn, hint['name'], 'sdk_exact_digest'))
            counts = Counter(name for _, name, _ in leads)
            taken = set(res.named) | {fn.name for fn in res.functions} | {data.name for data in res.data}
            for fn, name, method in leads:
                if generated(fn.name) and counts[name] == 1 and name not in taken:
                    assembly_original_names[name] = (fn.name, method)
                    fn.name = name
                    taken.add(name)
        symbols = SymbolTable()
        for name, addr in res.named.items():
            symbols.add(Symbol(name, addr, 0, "func"), reindex=False)
        for fn in res.functions:
            check_cancel()
            symbols.add(Symbol(fn.name, fn.vram, fn.size, "func"), reindex=False, alias=True)
        rom_bytes, segs = rom, res.segments

        def read(addr, n):
            for seg in segs:
                if seg.contains(addr, n):
                    at = seg.rom_start + addr - seg.vram
                    return rom_bytes[at:at + n]
            return None

        data_rows = []
        for d in res.data:
            check_cancel()
            if d.name in symbols.by_name:
                continue
            symbols.add(Symbol(d.name, d.vram, d.size, d.kind), reindex=False, alias=True)
            preview = (rom_bytes[d.rom:d.rom + min(d.size, 48)] if d.rom is not None
                       else read(d.vram, min(d.size, 48)))
            data_rows.append((d.name, d.vram, d.size, d.kind, data_preview(preview, d.kind) if d.kind != "bss" else ""))
        symbols.reindex_symbols()

        root = Path(reimport["root"]) if reimport is not None else workdir
        backup = None
        retained = []
        if reimport is not None:
            check_cancel()
            names = {"progress", "source"}
            for key in ("progress_folder", "save_folder", "repository_sync_folder", "auto_commit_folder"):
                if folder := cfg.get(key):
                    path = Path(folder).expanduser().absolute()
                    if path.is_relative_to(root):
                        names.update(path.relative_to(root).parts[:1])
            keep = [name for name in sorted(names) if (root / name).exists() or (root / name).is_symlink()]
            for name in keep:
                if (workdir / name).exists() or (workdir / name).is_symlink():
                    raise NetworkError(f"Reimport would overwrite {root / name}. Move it to a separate folder and try again.")
            if old_verified_analysis is not None and _verified_original_analysis(reimport, picked) != old_verified_analysis:
                raise NetworkError('The original game or its analysis changed during reimport. Retry with the current project.')
            log("Replacing project files and updating the function analysis.")
            backup = root.with_name(f".{root.name}-reimport-backup-{time.time_ns()}")
            root.replace(backup)
            try:
                workdir.replace(root)
            except OSError:
                backup.replace(root)
                raise
            workdir = root
        try:
            if backup is not None:
                # Move whole folders on the same filesystem so Git metadata, ignored files,
                # and local edits all survive. Put them back if registration rolls back.
                for name in keep:
                    (backup / name).rename(root / name)
                    retained.append(name)
            now = time.time()
            with self.project_registration(slug=slug,name=info["title"],
                    description=f"{info['game_code']} · {info['region']} · {len(res.functions)} functions",
                    arch=console.arch,big_endian=picked.big_endian,root=workdir,config=cfg,
                    existing=reimport["id"] if reimport is not None else None) as (db,pid):
                same_analysis = False
                moved_symbols = {}
                if reimport is None:
                    old_functions, gone, old_names, old_types = {}, {}, [], {}
                else:
                    if retained_reimport_snapshot is not None:
                        current = db.execute('SELECT name,rom_offset,vram,size,target,unit,meta,gone_mark,status FROM functions '
                                             'WHERE project_id=? ORDER BY id', (pid,)).fetchall()
                        if [tuple(row) for row in current] != retained_reimport_snapshot:
                            raise NetworkError('The project entries changed during reimport. Retry with the current project.')
                    rows = db.execute("SELECT * FROM functions WHERE project_id=?", (pid,)).fetchall()
                    # A bank and address identify renamed functions. A bare address is safe only when
                    # unique on both sides; mutually exclusive overlays share their RAM slots.
                    old_counts = Counter(r['vram'] for r in rows)
                    new_counts = Counter(fn.vram for fn in res.functions)
                    by_vram = {r["vram"]: r for r in rows if r["vram"] is not None
                               and old_counts[r['vram']] == new_counts[r['vram']] == 1}
                    by_unit = {(r['unit'], r['vram']): r for r in rows}
                    by_name = {r["name"]: r for r in rows}
                    # An improved overlay mapping can move a function or rename its unit while its original
                    # image bytes stay put. Reserve unique ROM offsets before another function at the same
                    # virtual address can take their identity. Changed extents are judged again, and a name
                    # used by other code cannot be retained.
                    old_functions = {}
                    used_ids = set()
                    blocked_ids = set()
                    old_image = json.loads(reimport['config']).get('rom', {}).get('analysis_sha1')
                    same_analysis = bool(old_image and old_image == analysis_sha1)
                    if same_analysis or old_verified_analysis is not None:
                        old_offsets = Counter(r['rom_offset'] for r in rows if r['rom_offset'] is not None)
                        new_offsets = Counter(fn.rom for fn in res.functions)
                        by_offset = {r['rom_offset']: r for r in rows if r['rom_offset'] is not None
                                     and old_offsets[r['rom_offset']] == new_offsets[r['rom_offset']] == 1}
                        order = 'big' if picked.big_endian else 'little'
                        for fn in res.functions:
                            old = by_offset.get(fn.rom)
                            if (old is None or not old['target'] or not fn.lines
                                    or old['target'][:4] != fn.lines[0].word.to_bytes(4, order)):
                                continue
                            if not same_analysis:
                                end = fn.rom + fn.size
                                if (fn.rom < 0 or fn.size != old['size'] or end > len(old_verified_analysis)
                                        or end > len(rom) or old['target'] != old_verified_analysis[fn.rom:end]
                                        or old_verified_analysis[fn.rom:end] != rom[fn.rom:end]):
                                    continue
                            if old['name'] in symbols.by_name and old['name'] != fn.name:
                                # A moved entry's old name belongs to other code; don't assign its C there.
                                # At the same VRAM, leave existing unit/name pairing to resolve the alias.
                                if old['vram'] != fn.vram:
                                    blocked_ids.add(old['id'])
                                continue
                            old_functions[fn.name] = old
                            used_ids.add(old['id'])
                            if old['name'] != fn.name:
                                symbols.add(Symbol(old['name'], fn.vram, fn.size, 'func'), alias=True, reindex=False)
                    for fn in res.functions:
                        if fn.name in old_functions:
                            continue
                        old = by_unit.get((fn.segment, fn.vram)) or by_name.get(fn.name) or by_vram.get(fn.vram)
                        if (old is not None and old['id'] not in used_ids | blocked_ids
                                and (not same_analysis or old['rom_offset'] is None or old['rom_offset'] == fn.rom)):
                            old_functions[fn.name] = old
                            used_ids.add(old['id'])
                    _carry_moved_compilers(cfg, res.functions, old_functions)
                    paired = {o["id"] for o in old_functions.values()}
                    gone = {r["name"]: r for r in rows if r["id"] not in paired}
                    if same_analysis:
                        moved_symbols = {r['name']: r['address'] for r in db.execute(
                            'SELECT name,address FROM symbols WHERE project_id=?', (pid,))
                            if r['name'] in symbols.by_name and symbols.by_name[r['name']].address != r['address']}
                    # the names agents gave (functions and data), every one: matched C calls them by those names
                    old_names = [(r["address"], r["name"], r["size"], r["kind"]) for r in db.execute(
                        "SELECT name, address, size, kind FROM symbols WHERE project_id=? ORDER BY rowid", (pid,))
                                 if not AUTO_NAME.match(r["name"])]
                    # the types and descriptions given to data (by address: its name may change), restored below
                    old_types = {r["address"]: (r["c_type"], r["type_source"], r["description"], r["polished"]) for r in db.execute(
                        "SELECT address, c_type, type_source, description, polished FROM symbols WHERE project_id=? "
                        "AND (c_type IS NOT NULL OR description IS NOT NULL OR polished=1)", (pid,))}
                    db.execute("UPDATE projects SET description=?, arch=?, big_endian=?, config=? WHERE id=?",
                               (f"{info['game_code']} · {info['region']} · {len(res.functions)} functions",
                                console.arch, int(picked.big_endian), json.dumps(cfg), pid))
                    db.execute("DELETE FROM symbols WHERE project_id=?", (pid,))

                from ...rom.shared_entries import intentional
                from .. import reimport_history
                shared_entries = intentional(res.functions, console, res.segments, rom)
                lost = []
                for name, old in gone.items():
                    if name in getattr(res, 'retained_join_archives', ()):
                        # Keep the absorbed row and its ID for boundary history/undo.
                        continue
                    reimport_history.archive(db, pid, old, now, removed=True, check=check_cancel)
                    for table in ("claims", "attempts", "twin_misses"):
                        db.execute(f"DELETE FROM {table} WHERE function_id=?", (old["id"],))
                    db.execute("UPDATE notes SET function_id=NULL, text=? || COALESCE(text, '') "
                               "WHERE function_id=?", (f"[{name} before reimport] ", old["id"]))
                    if old["status"] == "matched" and old["matched_source"]:  # its C stays readable, as a note
                        lost.append(name)
                        db.execute("INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,NULL,?,?)",
                                   (pid, f"[{name} before reimport: it matched with this C]\n{old['matched_source']}", now))
                    elif old['best_source']:
                        db.execute("INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,NULL,?,?)",
                                   (pid, f"[{name} before reimport: best saved attempt]\n{old['best_source']}", now))
                    db.execute("DELETE FROM functions WHERE id=?", (old["id"],))
                if lost:
                    log(f"{len(lost)} matched function(s) aren't in the new split at their address: "
                        f"{', '.join(lost[:8])}; their C is kept in the project's notes")

                preserved = 0
                sdk_classified = 0
                rejudge = []  # (name, C, agent id): matched C whose code is unchanged but whose relocations aren't
                for fn in res.functions:
                    check_cancel()
                    target = console.target_from_split(fn, symbols.resolve, picked.big_endian, res.gp)
                    relocs = json.dumps(target.to_json())
                    known = debug.functions.get(fn.vram) if debug is not None else None
                    unit = debug.units.get(fn.vram, fn.segment) if debug is not None else fn.segment
                    old = old_functions.get(fn.name)
                    target_meta = console.function_target_meta(fn)
                    previous_meta = json.loads(old['meta'] or '{}') if old is not None else {}
                    same_target = (old is not None and old['vram'] == fn.vram
                                   and all(previous_meta.get(key) == value for key, value in target_meta.items()) and old["target"] == target.code
                                   and json.loads(old["relocs"] or "[]") == target.to_json())
                    asm = console.function_asm(fn)
                    # Identical targets keep operator decisions and naming provenance too.
                    # Re-analysis facts may refresh, but must not erase unrelated saved metadata.
                    meta_data = previous_meta if same_target else {}
                    # A join re-proven against the same bytes remains an
                    # operator decision even if symbolic relocations changed.
                    if not same_target:
                        meta_data.update(_retained_join_metadata(fn, old, target, previous_meta,
                                                                getattr(res, 'retained_join_heads', ())))
                    if reviewed := previous_meta.get(recompile_review.PROVENANCE):
                        if (reviewed["image_sha1"] == analysis_sha1 and old["rom_offset"] == fn.rom
                                and old["vram"] == fn.vram and old["target"] == target.code):
                            meta_data[recompile_review.PROVENANCE] = reviewed
                        else:
                            meta_data.pop(recompile_review.PROVENANCE, None)
                    meta_data.update(console.function_meta(fn))
                    meta_data.update(target_meta)
                    if known:
                        meta_data["debug"] = known
                    status = old["status"] if same_target else console.function_status(fn)
                    classify = not same_target or (status == "open" and not meta_data.get("reopened"))
                    if classify and (why := console.asm_reason(target.code)):
                        # Classify before the target reaches the claim queue; keep its bytes and symbols.
                        meta_data["asm_code"] = why
                        status = "asm"
                    if status in ('open','asm') and fn.size in sdk_sizes and not meta_data.get('reopened'):
                        proof=known_proof(console,{'config':json.dumps(cfg)},
                            {'name':fn.name,'vram':fn.vram,'rom_offset':fn.rom,'size':fn.size,
                             'target':target.code,'relocs':relocs})
                        if proof:
                            sdk_classified += 1
                            status='asm'
                            meta_data['verified_assembly']=proof
                            meta_data['sdk_display']={'name':proof['name'],'names':proof['names'],'corpora':[proof['corpus']]}
                            meta_data['asm_code'] = (proof['evidence'] if proof.get('from_c') else
                                                     'Verified handwritten SDK assembly; no C matching required.')
                    if status == 'asm' and fn.name in assembly_original_names:
                        original_name, method = assembly_original_names[fn.name]
                        meta_data['naming'] = {'original_name': original_name, 'name': fn.name,
                                               'method': method, 'at': now}
                    # A proven shared entry remains open for an exact C match;
                    # it is neither a truncated target nor an assembly verdict.
                    old_shared = meta_data.pop('shared_entry', None)
                    if old_shared and meta_data.get('boundary_override_source') == 'shared_entry':
                        meta_data.pop('boundary_override', None)
                        meta_data.pop('boundary_override_source', None)
                    if (status == 'open' and fn.name in shared_entries and not meta_data.get('boundary_decision')
                            and not meta_data.get('reopened')):
                        meta_data['shared_entry'] = shared_entries[fn.name]
                        meta_data['boundary_override'] = True
                        meta_data['boundary_override_source'] = 'shared_entry'
                    from ..boundary_repairs import reason as boundary_reason
                    warning = boundary_reason(console, {'target': target.code, 'status': status, 'meta': json.dumps(meta_data)})
                    if warning and meta_data.get('boundary_override_source') != 'shared_entry':
                        meta_data['boundary_review'] = warning
                    else:meta_data.pop('boundary_review', None)
                    meta = json.dumps(meta_data) if meta_data else None
                    n_insns = console.function_insns(fn)
                    if old is None:
                        db.execute(
                            "INSERT INTO functions(project_id,name,size,n_insns,target,relocs,asm,seed,unit,vram,rom_offset,meta,status) "
                            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (pid, fn.name, fn.size, n_insns, target.code, relocs, asm, None, unit, fn.vram,
                             fn.rom, meta, status))
                    elif same_target:
                        # A source-prepared function can own private SDK/types. The
                        # new disassembler's segment is not its compiler context.
                        if old['unit'] and db.execute('SELECT 1 FROM context_versions WHERE project_id=? AND unit=? LIMIT 1',
                                                      (pid,old['unit'])).fetchone():
                            unit=old['unit']
                        elif old['matched_source']:
                            # Repair the legacy reset only when the identical saved
                            # source has an exact attempt whose header is still the
                            # current version of that private unit.
                            ctx=db.execute('SELECT c.unit,c.header FROM attempts a JOIN context_versions c '
                                           'ON c.project_id=? AND c.version=a.context_version '
                                           'WHERE a.function_id=? AND a.score=0 AND a.compiled=1 AND a.source=? ORDER BY a.id DESC LIMIT 1',
                                           (pid,old['id'],old['matched_source'])).fetchone()
                            if ctx and ctx['unit']:
                                latest=db.execute('SELECT header FROM context_versions WHERE project_id=? AND unit=? ORDER BY version DESC LIMIT 1',
                                                  (pid,ctx['unit'])).fetchone()
                                if latest and latest['header']==ctx['header']:unit=ctx['unit']
                        db.execute(
                            "UPDATE functions SET size=?,n_insns=?,target=?,relocs=?,asm=?,unit=?,vram=?,rom_offset=?,meta=?,status=? "
                            "WHERE id=?",
                            (fn.size, n_insns, target.code, relocs, asm, unit, fn.vram, fn.rom, meta, status, old["id"]))
                        source = old['matched_source'] if status == 'matched' else old['best_source'] if status == 'open' else None
                        rebound = _preserve_moved_references(
                            source, moved_symbols, symbols, current_name=old['name'],
                            header=_unit_header(db, pid, unit)) if source else source
                        if source and rebound != source:
                            agent_id = old['matched_agent_id'] if status == 'matched' else old['best_agent_id']
                            # Keep the original before rejudging; a stopped import must not lose saved C.
                            db.execute('INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,?,?,?)',
                                       (pid, old['id'], f"[{old['name']} before reimport: saved C]\n{source}", now))
                            db.execute("UPDATE functions SET status='open',matched_source=NULL,matched_agent_id=NULL,"
                                       "matched_at=NULL,best_source=?,best_agent_id=?,best_score=? WHERE id=?",
                                       (rebound, agent_id, max(1, n_insns)*100, old['id']))
                            rejudge.append((old['name'], rebound, agent_id))
                            status = 'open'
                        if status != old["status"]:
                            db.execute("DELETE FROM claims WHERE function_id=?", (old["id"],))
                        preserved += status == 'matched' and bool(old["matched_source"])
                    else:
                        source = agent_id = None
                        if (old is not None and (old['target'] == target.code
                                or same_analysis and old['rom_offset'] == fn.rom)):
                            # Judge saved C against corrected addresses, extents or references instead of
                            # retaining a stale verdict. Save it before judging so interruption cannot lose it.
                            source = old['matched_source'] if old['status'] == 'matched' else (
                                old['best_source'] if same_analysis or old['vram'] != fn.vram else None)
                            if source:
                                # Metadata can change while the body stays byte-identical. Keep the
                                # source's private header for its required rejudge, as for unchanged targets.
                                if (old['target'] == target.code and old['unit'] and
                                        db.execute('SELECT 1 FROM context_versions WHERE project_id=? AND unit=? LIMIT 1',
                                                   (pid, old['unit'])).fetchone()):
                                    unit = old['unit']
                                if (old['status'] == 'matched' and old['target'] == target.code
                                        and old['vram'] == fn.vram and not previous_meta.get('uso')):
                                    rebound = console.rebind_reimport_source(fn, source)
                                    if rebound != source:
                                        db.execute('INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,?,?,?)',
                                                   (pid, old['id'], f"[{old['name']} before reimport: saved C]\n{source}", now))
                                        source = rebound
                                rebound = _preserve_moved_references(
                                    source, moved_symbols, symbols, current_name=old['name'],
                                    header=_unit_header(db, pid, old['unit']))
                                if rebound != source:
                                    db.execute('INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,?,?,?)',
                                               (pid, old['id'], f"[{old['name']} before reimport: saved C]\n{source}", now))
                                    source = rebound
                                agent_id = old['matched_agent_id'] if old['status'] == 'matched' else old['best_agent_id']
                                rejudge.append((old['name'], source, agent_id))
                        if not source and (saved := old['matched_source'] or old['best_source']):
                            # A different image or entry can no longer be judged as this function, but the
                            # user's source is still useful; never erase it when replacing the target.
                            db.execute('INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,?,?,?)',
                                       (pid, old['id'], f"[{old['name']} before reimport: saved C]\n{saved}", now))
                        reimport_history.archive(db, pid, old, now, check=check_cancel)
                        for table in ("claims", "attempts", "twin_misses"):
                            db.execute(f"DELETE FROM {table} WHERE function_id=?", (old["id"],))
                        db.execute(
                            "UPDATE functions SET size=?,n_insns=?,target=?,relocs=?,asm=?,seed=NULL,unit=?,vram=?,"
                            "rom_offset=?,meta=?,status=?,best_score=?,best_source=?,best_agent_id=?,"
                            "matched_source=NULL,matched_agent_id=NULL,matched_at=NULL,attempts=0,"
                            "last_checked=NULL,last_improved=NULL,abandons=0,"
                            "fingerprint=NULL,boost=0,readable=0,permuted=0,seed_key=NULL WHERE id=?",
                            (fn.size, n_insns, target.code, relocs, asm, unit, fn.vram, fn.rom, meta, status,
                             max(1, n_insns)*100 if source else None, source, agent_id, old["id"]))
                previews = {r[1]: r[4] for r in data_rows}
                named = set()
                for addr, name, size, kind in old_names:
                    if name in symbols.by_name:
                        continue
                    s = symbols.by_addr.get(addr)
                    if s is not None and s.name != name and addr not in named:
                        symbols.rename(s.name, name)
                    elif s is not None:
                        # A second name for one address (two helpers named it): both resolve. It takes the first's
                        # size and kind, since a table read back from the database indexes the address by either:
                        # a 0-byte alias of a 66 KB block would change how every access inside it compiles.
                        symbols.alias(Symbol(name, addr, s.size, s.kind))
                    else:
                        # An address the new split has no symbol at, often inside a block it sized (a field of a
                        # 70 KB bss struct): the name stays, as matched C links against it.
                        symbols.add(Symbol(name, addr, size or 0, kind or "data"), alias=True, reindex=False)
                    named.add(addr)
                symbols.reindex_symbols()
                for s in symbols.by_name.values():
                    check_cancel()
                    preview = previews.get(s.address)
                    db.execute("INSERT INTO symbols(project_id,name,address,size,kind,preview) VALUES(?,?,?,?,?,?)",
                               (pid, s.name, s.address, s.size, s.kind, preview))
                for address, (c_type, type_source, description, polished) in old_types.items():
                    db.execute(
                        "UPDATE symbols SET c_type=?, type_source=?, description=?, polished=? "
                        "WHERE project_id=? AND address=? AND kind<>'func'",
                        (c_type, type_source, description, int(bool(polished)), pid, address))
                if reimport is None:
                    db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                               "VALUES(?,?,?,?,?,?,?)", (pid, 1, header, None, "basic types" + (
                                   " and the game's own, from its debug information" if DEBUG_TYPES_NOTE in header else ""),
                                                         now, ""))
                    event_kind = "import"
                else:
                    event_kind = "reimport"
                self._event(db, pid, None, event_kind, f"{len(res.functions)} functions from {info['title']}")
        except BaseException:
            if backup is not None:
                for name in reversed(retained):
                    (root / name).rename(backup / name)
                failed_root = root.with_name(f".{root.name}-reimport-failed-{time.time_ns()}")
                root.replace(failed_root)
                backup.replace(root)
                shutil.rmtree(failed_root, ignore_errors=True)
            raise
        if reimport is not None:
            self.twins.clear_index(pid)
            for cache in (self._roms, self._syms, self._sym_override, self._xrefs, self._asm_names,
                          self._ops, self._warmed, self._cmaps):
                cache.pop(pid, None)
            self._headers = {key: value for key, value in self._headers.items() if key[0] != pid}
            self._diffs.clear()
            self.surveys.pop(slug, None)
            self.twins.stop(slug)
            self.permuter.stop(slug)
        # Starts and ends the bytes prove wrong are fixed before anything is drafted or claimed, so no agent works
        # on an extent no C can match (boundary_repairs.apply_entry_fixes; each fix undoable in Review boundaries).
        from ..boundary_repairs import apply_entry_fixes, replay_decisions
        preferred = None
        try:
            if compatible_analysis:
                identities=[(r['rom_offset'],r['vram'],r['size'],r['target']) for r in gone.values()
                            if r['rom_offset'] is not None and r['vram'] is not None and r['target']]
                counts=Counter(identities)
                preferred={(r['rom_offset'],r['vram'],r['size'],r['target']):r['name'] for r in gone.values()
                           if r['rom_offset'] is not None and r['vram'] is not None and r['target']
                           and counts[(r['rom_offset'],r['vram'],r['size'],r['target'])]==1}
                apply_entry_fixes(self, slug, log, preferred_entries=preferred)
            else:
                apply_entry_fixes(self, slug, log)
        except NetworkError as e:
            log(f"function boundaries were not fixed automatically: {e}")
        if reimport is not None:
            # The fresh split brings back functions a person cut, trimmed or set aside: their saved decisions are
            # made again (after the automatic fixes, which some of them were made on), before anything is claimed.
            try:
                replay_decisions(self, slug, log, preferred_entries=preferred)
            except NetworkError as e:
                log(f"reviewed function boundaries were not made again: {e}")
        if reimport is not None:
            recovered = _recreated_matches(self, pid, gone, compatible_analysis)
            if recovered:
                rejudge.extend(recovered)
                log(f'{len(recovered)} saved entries returned after boundary repair; their C will be checked again.')
        # Automatic boundary fixes invalidate earlier shared-entry evidence.
        # Reprove it against the final stored split before a helper can claim it.
        from ..boundary_review import refresh_shared_entries
        refresh_shared_entries(self, self.project_row(slug), console, res.segments, res.functions, rom)
        console.after_import(self, slug, chosen=chosen, log=log)
        from .. import sdk_globals
        sdk_globals.apply_project(self, slug, allow_rename=True)
        from .. import sdk_functions
        sdk_functions.apply_project(self, slug)
        from .. import string_names
        string_names.name_strings(self, slug, log)
        if reimport is not None and backup is not None:
            try:
                shutil.rmtree(backup)
            except OSError as e:
                log(f"the old project files could not be removed; they remain at {backup}: {e}")
            log(f"reimport kept {preserved} matched functions whose targets were unchanged")
        if sdk_classified:log(f"Identified {sdk_classified} known SDK library functions; excluded from C agents.")
        log(f"ready: {len(res.functions)} functions to decompile")
        if reimport is not None and rejudge_out is not None:
            rejudge_out.extend(rejudge)
        if reimport is None and on_new_rom is not None:
            on_new_rom(slug)
        return slug

    def reimport_rom(self, slug: str, data: bytes | Path, *, confirmed: bool = False, name: str = "",
                     log=print) -> dict:
        """Replace a ROM project's split with a newly selected copy while retaining matching work."""
        if not confirmed:
            raise NetworkError("confirm that this is your own legally obtained copy of the game")
        log("Starting reimport: reading the selected game and checking its format.")
        proj = self._project(slug)
        if json.loads(proj["config"]).get("kind") != "rom":
            raise NetworkError("only ROM projects can be reimported")
        console = consoles.identify(data)
        picked = console.read_game(data, name)
        log("Game recognized; starting the replacement split.")
        rejudge = []  # Each project owns its rechecks, including during simultaneous reimports.
        self.import_split(console, picked, reimport_slug=slug, log=log, rejudge_out=rejudge)
        self._judge_kept_matches(slug, rejudge, log)
        counts = self.project_store(proj['id']).one(
            "SELECT COUNT(*) AS functions, SUM(status='matched') AS matched FROM functions WHERE project_id=?",
            proj["id"])
        log(f"Reimport complete: {counts['functions']} functions; {counts['matched'] or 0} still match.")
        return {"slug": slug, "functions": counts["functions"], "matched": counts["matched"] or 0}

    def _judge_kept_matches(self, slug: str, kept: list, log) -> None:
        """Judge saved C again after an address, extent or reference changes; keep it if interrupted or rejected."""
        if not kept:
            return
        log(f"judging {len(kept)} saved function(s) again: addresses, extents or references changed")
        check_cancel = getattr(log, "check_cancel", lambda: None)
        pid = self._project(slug)["id"]
        matched = 0
        for name, source, agent_id in kept:
            check_cancel()
            row = self.store.one("SELECT name FROM agents WHERE id=?", agent_id) if agent_id else None
            agent = self.attribution_agent(row["name"] if row else "you")
            if agent.id in getattr(self, '_revoked_manual_agents', ()):
                # A stopped manual connection can't submit any more, but the app's own recheck of its saved C is
                # not that connection submitting: refused, the match was lost (three after one reimport).
                agent = self.attribution_agent("you")
            try:
                with _queued_reimport_claim(self, slug, name, agent, log, check_cancel):
                    current = self.project_store(pid).one(
                        'SELECT id,status,matched_source FROM functions WHERE project_id=? AND name=?', pid, name)
                    if current is not None and current['status'] == 'matched':
                        if current['matched_source'] != source:
                            with self.project_store(pid).tx() as db:
                                db.execute('INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,?,?,?)',
                                           (pid, current['id'], f"[{name} before reimport: saved C]\n{source}", time.time()))
                        matched += 1
                        continue
                    result = self.attempt(agent, name, source, slug)
                    if not result['matched']:
                        proj = self.project_row(slug)
                        fn = self._function(name, slug)
                        rebound = self.console(proj).retry_reimport_source(self, proj, fn, source)
                        if rebound and rebound != source:
                            # The retry was proven privately; keep the original before recording it.
                            with self.project_store(pid).tx() as db:
                                db.execute('INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,?,?,?)',
                                           (pid, fn['id'], f"[{name} before reimport: saved C]\n{source}", time.time()))
                            result = self.attempt(agent, name, rebound, slug)
                    matched += bool(result['matched'])
            except NetworkError as error:
                log(f"{name}: {error}")
            row = self.project_store(pid).one("SELECT status FROM functions WHERE project_id=? AND name=?", pid, name)
            if row is None:
                # An automatic boundary repair or concurrent rename can remove an entry before its recheck.
                # Keep its source as a project note even when there is no function row left to attach it to.
                with self.project_store(pid).tx() as db:
                    db.execute('INSERT INTO notes(project_id,function_id,text,created_at) VALUES(?,NULL,?,?)',
                               (pid, f"[{name} before reimport: saved C]\n{source}", time.time()))
                log(f"{name}: the entry is no longer present; its saved C is kept in project notes")
                continue
            if row["status"] != "matched":
                with self.project_store(pid).tx() as db:  # kept as the closest attempt, for whoever goes on
                    db.execute("UPDATE functions SET best_source=?,best_score=MAX(1,COALESCE(n_insns,1))*100 "
                               "WHERE project_id=? AND name=? AND best_source IS NULL", (source, pid, name))
        log(f"{matched} of {len(kept)} still match; the others keep their C as the best attempt")

    def _debug_types(self, debug, cfg: dict, workdir: Path, log) -> str:
        """The game's own types from its debug information (consoles/ps2/debuginfo.py), for the first header, once
        the project's compiler accepts them: a header that doesn't compile would fail every attempt. Types it refuses
        stay in the project folder (debug_types.h) instead."""
        if debug is None or not debug.header:
            return ""
        from ...compiler import compile_source
        from ...project import compiler_config

        types = DEBUG_TYPES_NOTE + debug.header
        toolchain = cfg["compiler"]["toolchain"]
        if toolchains.installed(toolchain) is not None:
            base = BASE_HEADER.format(title="") + (GP_NOTE if consoles.small_gp(cfg) else "")
            if not compile_source(compiler_config(workdir, cfg), base + types, HEADER_CHECK).ok:
                (workdir / DEBUG_TYPES_FILE).write_text(debug.header, encoding="utf-8")
                log(f"the game's types don't compile with {consoles.compiler_name(toolchain)}: they're in "
                    f"{DEBUG_TYPES_FILE} in the project folder, not in the shared header")
                return ""
        return types

    def test_compilers(self, slug: str, compilers: list[str], sample: int = 24, log=print) -> dict[str, int]:
        """Which of `compilers` (the installed ones) builds this game: m2c drafts of small functions from all over
        it, compiled with each and judged like any attempt. The one that matches the most becomes the project's (a
        tie keeps the current one). What a program says about its compiler can mislead: GTA San Andreas keeps one
        library's "MW MIPS C Compiler" note, and its own code is EE-GCC 2.96's. Getters of 3-5 instructions count:
        m2c's drafts of bigger functions are GCC-style and CodeWarrior never matches them, but `return p->x;` is the
        same C for every compiler, and each fills the return's delay slot its own way. Functions in a range another
        compiler builds aren't asked. Returns compiler -> matches."""
        from ...compiler import compile_source
        from ...project import compiler_config
        from ..purpose_work import Executor

        proj = self._project(slug)
        cfg = json.loads(proj["config"])  # a copy of its own: the compiler may change below
        current = cfg["compiler"]["toolchain"]
        tcs = [t for t in compilers if toolchains.installed(t) is not None
               and all(toolchains.installed(d) is not None for d in toolchains.get(t).requires)]
        rows = [r for r in self.project_store(proj['id']).all("SELECT * FROM functions WHERE project_id=? AND n_insns BETWEEN 3 AND 30 "
                                          "ORDER BY vram", proj["id"])
                if compiler_for(cfg, r["vram"], r)["toolchain"] == current]
        rows = rows[::max(1, len(rows) // sample)][:sample]  # spread over the whole game, not one library
        if len(tcs) < 2 or not rows or not seeds.available():
            return {}
        header = self._context(proj["id"])["header"]
        drafts = []
        for fn in rows:
            data_asm = "\n".join(self._jtbl_asm(proj, fn)) if "jtbl_" in (fn["asm"] or "") else None
            draft = seeds.generate_from_asm(self._asm_text(fn, proj), fn["name"], current, header, data_asm, valid=True,
                                            resolve=lambda symbol: self.symbols(proj['id']).resolve(symbol))
            if draft:
                drafts.append((fn, seeds.with_m2c_macros(draft) + "\n"))
        log(f"testing {len(tcs)} compilers on {len(drafts)} small functions")

        def matches(job) -> bool:
            tc, (fn, source) = job
            settings = {"toolchain": tc, "flags": consoles.default_flags(cfg, tc), "timeout": 20}
            result = compile_source(compiler_config(Path(proj["root"]), {"compiler": settings}), header, source)
            if not result.ok:
                return False
            cand, verdict, _ = self._evaluate(fn, proj, result.obj)
            return cand is not None and (verdict if verdict is not None
                                         else scoring.diff(self._target_obj(fn, proj), cand).bytes_match)

        jobs = [(tc, d) for tc in tcs for d in drafts]
        with Executor(4, purpose='Import compiler detection', project=slug) as pool:
            found = list(pool.map(matches, jobs))
        counts = {tc: sum(ok for (t, _), ok in zip(jobs, found) if t == tc) for tc in tcs}
        best = max(tcs, key=lambda t: (counts[t], t == current))
        log("compiler test: " + ", ".join(f"{consoles.compiler_name(t)} {counts[t]}" for t in tcs))
        if counts[best] >= 3 and counts[best] > counts.get(current, 0):  # 1-2: trivial code any compiler makes
            try:  # (run again on a project with work: its matched functions must still match)
                self.set_compiler(slug, best, guard=True)
            except NetworkError as e:
                log(f"{consoles.compiler_name(best)} matched more drafts, but stays unused: {e}")
                return counts
            log(f"{consoles.compiler_name(best)} builds this game's code ({counts[best]} of {len(drafts)} drafts match "
                f"byte for byte, {counts.get(current, 0)} with {consoles.compiler_name(current)}): using it")
        return counts

    @staticmethod
    def _asm_source(fn: split.RomFunction) -> str:
        """The assembly of a function, as every ROM project stores it (a console's own form: Console.function_asm)."""
        return split.function_asm(fn)

    @staticmethod
    def _parse_asm(name: str, text: str, segment: str) -> split.RomFunction:
        """A function from its stored assembly (a console's own form: Console.parse_function)."""
        return split.function_from_text(name, text, segment)
