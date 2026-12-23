"""Which compiler builds which part of a game: the project's compiler and its address ranges, agents'
suggestions and try_compiler, and the compiler map with the judge's survey (compilermap.py).
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import threading
import time
from bisect import bisect_right
from contextlib import closing, nullcontext

from ... import arch, compiler, compilermap, consoles, toolchains
from ...compile_sessions import batched
from ...network import Agent, NetworkError
from ...project import compiler_for
from .. import profile_attempts, project_analysis_storage
from ..survey_runs import SurveyStopped
from .common import parse_ranges


def machine_draft(store, fn, source: str | None) -> bool:
    """Identify the original draft by its contents or recorded generating family."""
    from ..function_names import canonical_source
    if fn['seed'] and canonical_source(fn, fn['seed']) == source:
        return True
    raw_source = fn['best_source'] or source
    if not raw_source:
        return False
    digest = hashlib.sha256(raw_source.encode()).hexdigest()
    rows = store.all(
        "SELECT p.provenance FROM attempts a JOIN repair_attempt_provenance p ON p.attempt_id=a.id "
        "WHERE a.function_id=? AND COALESCE(a.source_digest,a.source_hash)=? ORDER BY a.id DESC",
        fn['id'], digest)
    for row in rows:
        provenance = json.loads(row['provenance'])
        if provenance.get('kind') == 'machine draft' and provenance.get('family') == 'raw_m2c':
            return True
    return False

# Flag search (search_flags): the flags of each compiler family worth trying
FLAG_FAMILIES = (("ido", "ido"), ("mwcps2", "mwcps2"), ("mwccpsp", "mwcps2"), ("ee-gcc", "ee"), ("gcc", "gcc"),
                 ("psp-gcc", "gcc"), ("pspsnc", "snc"), ("agbcc_arm", "agbcc_arm"), ("agbcc", "agbcc"), ("old_agbcc", "old_agbcc"))
FLAG_LEVELS = {"gcc": ("-O1", "-O2", "-O3", "-Os"), "ee": ("-O1", "-O2", "-O3", "-Os"),
               "ido": ("-O1", "-O2", "-O3", "-g"), "mwcps2": ("-O1", "-O2", "-O3", "-O4"),
               "agbcc": ("-O1", "-O2", "-O3", "-Os"), "old_agbcc": ("-O1", "-O2", "-O3", "-Os"),
               "agbcc_arm": ("-O1", "-O2", "-O3", "-Os"),
               "snc": ("-O0", "-O1", "-O2", "-O4")}  # SNC: -O3 builds as -O2 and -O5 as -O4; it has no -Os
# (an entry with a space is one variant of several flags. A library function in an N64 game was built with GCC's
# scheduling off: -fno-schedule-insns2 took its strcmp from 97.2% to 99.1%, and both passes off matched it once the
# C read its loads in the game's order)
# (-fno-expensive-optimizations: a KMC GCC 2.7.2 record scan kept `andi $v1,$a3,0xffff` for a `(u16)` test of a
# halfword-loaded key only with the flag on; at -O2 combine.c folds the cast. Matched at 0 where the default flags
# stayed at 100 with every spelling.)
# (-fno-cse-follow-jumps with -fno-cse-skip-blocks: an N64 dispatcher passing one global's address to two calls kept
# it in a saved register at -O2; the target built it before each call. Both off matched plain C, one alone did not.)
# (-fno-delayed-branch: an N64 game's one-store setters, `lui $v0; sw $a0, lo($v0); jr $ra; nop`, left the store before
# the jump and a nop in its slot. SN GCC 2.8.1 built that from a plain `extern` write only with the flag on; with it
# off the store filled the slot, and no other flag or spelling gave the unfilled slot.)
FLAG_EXTRAS = {"gcc": ("-fno-strength-reduce", "-fno-schedule-insns", "-fno-schedule-insns2",
                       "-fno-expensive-optimizations", "-fno-schedule-insns -fno-schedule-insns2",
                       "-fno-cse-follow-jumps -fno-cse-skip-blocks", "-fno-delayed-branch"),
               "ee": ("-fno-strength-reduce", "-fno-schedule-insns", "-fno-common"),
               "ido": ("-g3",),  # its assembler keeps the code generator's order (app/opt_levels.py)
               "mwcps2": (), "snc": ("-Xsched=0",),  # SNC's instruction scheduling off
               # agbcc (GCC 2.95 for the GBA) refuses the usual scheduling switches; -fprologue-bugfix is its own
               "agbcc": ("-fno-strength-reduce", "-fno-expensive-optimizations",
                         "-fno-cse-follow-jumps -fno-cse-skip-blocks", "-fno-cse-skip-blocks", "-fno-cse-follow-jumps",
                         "-fprologue-bugfix"),
               # (each CSE option alone too: a GBA function matched with -fno-cse-skip-blocks only, 15 -> 0)
               "old_agbcc": ("-fno-strength-reduce", "-fno-expensive-optimizations",
                             "-fno-cse-follow-jumps -fno-cse-skip-blocks", "-fno-cse-skip-blocks",
                             "-fno-cse-follow-jumps"),  # it refuses -fprologue-bugfix
               # ARM code: with or without the APCS frame, and its two instruction schedulers (which it does have)
               "agbcc_arm": ("-fomit-frame-pointer", "-fno-schedule-insns", "-fno-schedule-insns2",
                             "-fno-strength-reduce", "-fno-expensive-optimizations")}
SMALL_DATA_SIZES = (0, 8)
# Each variant costs one compile and judge, in search_flags and in every pass that walks the list (preflight, profile
# probes, source preparation), so a flag shown only by one symptom belongs in a probe (profile_hypotheses) instead.
# The cap is the longest list a family can make (KMC GCC with other -G, -g and scheduling flags of its own; a usual
# project's list is shorter): below that the last entries were dropped without a word, so a KMC -O1 function never
# tried the CSE pair (tests/test_search_flags.py checks nothing is cut).
MAX_FLAG_VARIANTS = 18
FLAGS_SHOWN = 6


def merge_compiler_settings(base: dict, ours: dict, theirs: dict) -> dict:
    """`ours` (a change made from `base`) on top of `theirs`, which others changed meanwhile: what we changed wins,
    what we didn't is theirs."""
    out = dict(theirs)
    if ours.get('compiler') != base.get('compiler'):
        out['compiler'] = ours['compiler']
    old, new = base.get('compiler_ranges') or [], ours.get('compiler_ranges') or []
    if old != new:
        added = [r for r in new if r not in old]
        kept = []
        for r in theirs.get('compiler_ranges') or []:
            if r in old and r not in new:
                continue
            pieces = [(r['start'], r['end'])]
            for other in added:
                pieces = [(x, y) for lo, hi in pieces
                          for x, y in ((lo, min(hi, other['start'])), (max(lo, other['end']), hi)) if x < y]
            kept.extend(dict(r, start=lo, end=hi) for lo, hi in pieces)
        out['compiler_ranges'] = sorted(kept + added, key=lambda r: r['start'])
    old, new = base.get('function_compilers') or {}, ours.get('function_compilers') or {}
    if old != new:
        merged = dict(theirs.get('function_compilers') or {})
        for key in old.keys() | new.keys():
            if old.get(key) != new.get(key):
                if key in new:
                    merged[key] = new[key]
                else:
                    merged.pop(key, None)
        out['function_compilers'] = merged
    return out


def keep_compilers(proposed: dict, current: dict, functions: list, starts: list[int]) -> dict:
    """The proposed settings with `functions` keeping what they're built with now."""
    from ..prepared_evidence import scoped_config
    out = copy.deepcopy(proposed)
    ordered = sorted(set(starts))
    for fn in functions:
        own = compiler_for(current, fn['vram'], fn)
        settings = {'toolchain': own['toolchain'], 'flags': list(own.get('flags', []))}
        # Stop before the next start, even when a legacy extent overlaps another overlay.
        after = bisect_right(ordered, fn['vram'])
        end = min(fn['vram'] + max(1, fn['size'] or 0), ordered[after] if after < len(ordered) else 1 << 64)
        out = scoped_config({'config': json.dumps(out)},
                            {'vram': fn['vram'], 'size': end - fn['vram'], 'rom_offset': fn['rom_offset'], 'name': fn['name']},
                            settings)
    return out


class CompilerMixin:
    # Settings: auto-adjust compiler. A suggested compiler is applied without asking once it's proven (a function's
    # C matches with it) or three agents agree on it (see suggest)
    auto_compiler = True

    AGREE = 3

    SURVEY_MIN_INSNS = 12  # a shorter function comes out the same from several compilers: it proves nothing
    # The compiler answer's own checking: the survey runs again by itself at most this often (it skips C it tried, so
    # a run where little changed is quick)
    SURVEY_AGAIN_SECONDS = 3600
    ANSWER_STRETCHES = 12  # stretches that look built by another compiler, listed in the answer

    def compiler_map(self, proj, fresh: bool = False) -> compilermap.CompilerMap | None:
        """Which compiler built each part of a game: matches, the judge's confirmations and the habits that rule
        compilers out. Rebuilt when a match, a range or a confirmation changes it, one build at a time per project;
        meanwhile the last map answers, unless `fresh` (wait for the one that's current). GTA San Andreas: each match
        made the map stale, and every waiting brief and map request rebuilt it at once, 600-870 ms each.
        None: this console has no compiler map."""
        if not self.is_rom(proj) or arch.COMPILER_MAP not in self.console(proj).features:
            return None
        cached = self._cmaps.get(proj["id"])
        if cached and cached[0] == self._cmap_key(proj):
            if hasattr(self._cmaps, 'move_to_end'):
                self._cmaps.move_to_end(proj["id"])
            return cached[1]
        building = self._cmap_builds.setdefault(proj["id"], threading.Lock())
        if cached and not fresh:
            if building.acquire(blocking=False):  # nobody builds it yet: in the background
                threading.Thread(target=self._rebuild_cmap, args=(proj["slug"], building), daemon=True,
                                 name=f"compiler-map-{proj['slug']}").start()
            return cached[1]
        with building:  # the first map, or a fresh one: build it, or wait for the build under way
            return self._build_cmap(proj)

    def _cmap_key(self, proj) -> tuple:
        """What the compiler map is built from, summed up: matches, the compilers and ranges, confirmations."""
        cfg = self.cfg(proj)
        done = self.project_store(proj['id']).one("SELECT COUNT(*) AS n, COALESCE(SUM(status='matched'), 0) AS m, COALESCE(MAX(matched_at), 0) "
                              "AS t FROM functions WHERE project_id=?", proj["id"])
        confirmed = (cfg.get("compiler_survey") or {}).get("confirmed", {})
        return tuple(done), json.dumps([cfg.get("compiler"), cfg.get("compiler_ranges"),cfg.get('function_compilers')], sort_keys=True), len(confirmed)

    def _rebuild_cmap(self, slug: str, building: threading.Lock) -> None:
        try:
            with self.progress.view() if hasattr(self,'progress') else nullcontext():
                self._build_cmap(self._project(slug))  # its settings now, not those of the request that asked
        except Exception:  # noqa: BLE001  the last map keeps answering
            logging.getLogger("decompdecomp").exception("the compiler map failed")
        finally:
            building.release()

    def _build_cmap(self, proj) -> compilermap.CompilerMap:
        key = self._cmap_key(proj)
        cached = self._cmaps.get(proj["id"])
        if cached and cached[0] == key:  # built while this one waited
            return cached[1]
        cfg = self.cfg(proj)
        confirmed = (cfg.get("compiler_survey") or {}).get("confirmed", {})

        def label(c: dict) -> compilermap.Label:
            return c["toolchain"], tuple(c["flags"])
        rows = self.project_store(proj['id']).all("SELECT name,vram,rom_offset,size,target,status FROM functions WHERE project_id=? AND target IS NOT NULL",
                              proj["id"])
        built = compilermap.build(
            [(r["vram"], r["size"], r["target"], label(compiler_for(cfg, r["vram"], r)), r["status"] == "matched",
              (lambda c: (c[0], tuple(c[1])) if c else None)(confirmed.get(str(r["vram"])))) for r in rows],
            bool(cfg.get("big_endian", True)), habits=arch.CODE_HABITS in self.console(proj).features)
        if hasattr(self._cmaps, 'move_to_end'):
            from .core import MAX_CMAPS, _lru_put
            _lru_put(self._cmaps, proj["id"], (key, built), MAX_CMAPS)
        else:
            self._cmaps[proj["id"]] = (key, built)
        return built

    def _short(self, lab: compilermap.Label) -> str:
        return f"{consoles.compiler_name(lab[0])} {' '.join(lab[1])}".strip()

    def compiler_map_text(self, slug: str, survey: bool = False, check_ranges: bool = False) -> str:
        """The map for agents: where it differs from the compiler the game builds with today, and why. A project
        whose source files each have a compiler (PC, DS) has it over its files (app/filecompilers.py)."""
        if self.filecompilers.applies(slug):
            return self.filecompilers.text(slug, survey, check_ranges)
        if self.fork_slug(slug):
            raise NetworkError("this project's own build sets its compilers: there's no compiler map to read")
        proj = self._project(slug)
        cmap = self.compiler_map(proj, fresh=True)  # an agent asked: what the evidence says now
        if cmap is None:
            raise NetworkError(f"{self.console(proj).name} has no compiler map yet")
        started = ""
        if survey:
            started = self.start_survey(slug)["state"] + ". "
        if check_ranges:
            started += (f"Checking {self.rangechecks.audit(proj)} applied range(s) again, with the evidence their "
                        f"neighbours already give (in the background). ")
        cfg = self.cfg(proj)
        syms = self.symbols(proj["id"])
        lines = [f"{started}The game builds with {self._short((cfg['compiler']['toolchain'], tuple(cfg['compiler']['flags'])))}"
                 f" and {len(cfg.get('compiler_ranges', []))} address ranges with others.",
                 "Evidence, matched or confirmed by the judge, per compiler: "
                 + ", ".join(f"{t} {s}".strip() + f": {n}" for (t, s), n in cmap.examples.most_common())]
        if cmap.never:
            lines.append("Habits that rule a compiler out (its matched code never shows them): "
                         + "; ".join(f"{t} {s}".strip() + ": " + ", ".join(h) for (t, s), h in cmap.never.items()))
        differ = [r for r in cmap.runs if r.differs()]
        if differ:
            lines.append("Where the code looks built by another compiler than today's (runs of neighbouring functions):")
            for r in differ[:30]:
                today = self._short(r.assigned.most_common(1)[0][0])
                lines.append(f"- 0x{r.start:08X}-0x{r.end:08X}: {self._short(r.label)}, {r.functions} functions "
                             f"({r.confirmed} confirmed by the judge, {r.matched} matched); today {today}")
        else:
            lines.append("The code agrees with the compilers the game builds it with today.")
        if cmap.contradicted:
            names = ", ".join(syms.label(a) for a in sorted(cmap.contradicted)[:12])
            lines.append(f"{len(cmap.contradicted)} functions show a habit their compiler never does: {names}"
                         + (", ..." if len(cmap.contradicted) > 12 else "") + ". try_compiler them with another one.")
        lines += self.rangechecks.text(proj)
        state = self.surveys.get(slug) or {}
        last = (cfg.get("compiler_survey") or {})
        lines.append("The judge's survey (agents' C built with each compiler the project uses): "
                     + (f"running, {state.get('tried', 0)} tried, {state.get('confirmed', 0)} confirmed" if state.get("state") == "running"
                        else f"{len(last.get('confirmed', {}))} confirmed in {len(last.get('tried', {}))} functions tried"
                        if last else "not run yet")
                     + ". compiler_map(survey=true) runs it in the background; runs with confirmations become suggestions, "
                       "checked against every matched function before they apply.")
        return "\n".join(lines)

    def start_survey(self, slug: str, limit: int | None = None) -> dict:
        """The survey in the background (one per project)."""
        state = self.surveys.get(slug)
        if state and state["state"] == "running":
            return state
        if self.survey_runs.paused(slug):
            return {"state": "paused"}
        state = self.surveys[slug] = {"state": "running", "tried": 0, "confirmed": 0, "suggested": [], "error": None,
                                      "t": time.time()}

        def run(check):
            def quiet(line):
                pass
            quiet.check_cancel = check
            try:
                with compiler.cancellable(check):
                    state.update(self.survey_compilers(slug, log=quiet, limit=limit, state=state))
                state["state"] = "done"
            except SurveyStopped:
                state["state"] = "stopped"
            except Exception as e:  # noqa: BLE001  a background job says why it stopped
                logging.getLogger("decompdecomp").exception("compiler survey failed")
                state.update(state="error", error=str(e))
        self.survey_runs.start(slug, run, f"survey-{slug}")
        return state

    def _comparison_candidates(self, proj, all_installed=True):
        cfg = self.cfg(proj)
        usable={}
        def ready(tid):
            if tid not in usable:
                usable[tid]=bool(toolchains.installed(tid) and toolchains.get(tid).supported and not toolchains.runtime_error(tid))
            return usable[tid]
        candidates = sorted({(cfg["compiler"]["toolchain"], tuple(cfg["compiler"]["flags"]))}
                            | {(r["toolchain"], tuple(r["flags"])) for r in cfg.get("compiler_ranges", [])}
                            | {(r['toolchain'],tuple(r['flags'])) for r in cfg.get('function_compilers',{}).values()})
        if all_installed:
            # Only this console's installed, usable compilers: never download tools or call an AI provider.
            candidates = sorted({(c.id, tuple(consoles.default_flags(cfg, c.id)))
                                 for c in consoles.of(cfg).compilers_for(cfg)
                                 if c.automatic and ready(c.id)} | set(candidates))
            candidates = [(tc, flags) for tc, flags in candidates if ready(tc)]
        # Debug line labels can change old GCC assemblers' delay-slot scheduling even at the same -O level.
        candidates = sorted({(tc, tuple(variant)) for tc, flags in candidates
                             for variant in self.debug_flag_variants(tc, list(flags))})
        if all_installed:
            candidates = sorted({(tc, tuple(debug)) for tc, flags in candidates
                                 for variant in self.flag_variants(tc, list(flags))
                                 for debug in self.debug_flag_variants(tc, variant)})
        default = (cfg["compiler"]["toolchain"], tuple(cfg["compiler"]["flags"]))
        return sorted(candidates, key=lambda item: item != default)

    def _used_comparison_candidates(self, proj):
        """Exact profiles assigned to functions today, without generated flag variants."""
        cfg = self.cfg(proj)
        used = {(p['toolchain'], tuple(p['flags'])) for p in self.compiler_profile_usage(proj)}
        default = (cfg['compiler']['toolchain'], tuple(cfg['compiler']['flags']))
        usable={tid:bool(toolchains.installed(tid) and toolchains.get(tid).supported
                         and not toolchains.runtime_error(tid)) for tid in sorted({p[0] for p in used})}
        return sorted((p for p in used if usable[p[0]]),key=lambda p:(p!=default,p))

    def _comparison_inputs(self, proj, candidates):
        """Read and encode project-wide inputs once per eligibility pass."""
        from .. import project_reads  # (read once per change of the project's symbols or headers, not once per turn)
        store = self.project_store(proj['id'])
        return {'contexts': project_reads.contexts(store, proj['id']),
                'symbols': project_reads.symbols_json(store, proj['id']),
                'tools': {tid: toolchains.installed(tid) for tid in sorted({tc for tc, _ in candidates})},
                'units': {}, 'options': {}, 'cfg': self.cfg(proj)}

    def _comparison_digest(self, proj, fn, source, candidates, shared=None):
        shared = shared if shared is not None else self._comparison_inputs(proj, candidates)
        encode = lambda value: json.dumps(value, sort_keys=True).encode()
        unit = fn['unit']
        if unit not in shared['units']:
            shared['units'][unit] = encode([r for r in shared['contexts'] if r[0] in ('', unit)])
        key = tuple((tc, tuple(flags)) for tc, flags in candidates)
        if key not in shared['options']:
            shared['options'][key] = (encode(candidates), encode([[tid, shared['tools'][tid]]
                                                     for tid in sorted({tc for tc, _ in candidates})]))
        options, tools = shared['options'][key]
        cfg = shared['cfg']
        # Stream the same canonical JSON as before. Existing completed comparisons stay valid;
        # shared headers/symbols/options are serialized once rather than once per function.
        fields = [encode(source), options, shared['units'][unit], shared['symbols'], tools,
                  encode((fn['target'] or b'').hex()), encode(fn['relocs']), encode(fn['vram']),
                  encode(cfg.get('gp')), encode(cfg.get('big_endian')),
                  encode(compiler_for(cfg, fn['vram'], fn)), encode(cfg['compiler'])]
        digest = hashlib.sha256()
        digest.update(b'[')
        for index, field in enumerate(fields):
            if index:
                digest.update(b', ')
            digest.update(field)
        digest.update(b']')
        return digest.hexdigest()

    def _comparison_source(self, fn):
        return fn["matched_source"] if fn["status"] == "matched" and fn["matched_source"] else self._source_of(fn)

    def compiler_profile_usage(self, proj):
        """Current assignments, not historical alternatives that happened to compile.

        Read again only when the project's settings or its functions' names, addresses, offsets or statuses change
        (the store's `compiler_rows` and `audit_layout` revisions): the profile sweep asked on every deep turn, a scan
        of every function of the game each time."""
        store = self.project_store(proj['id'])
        try:
            config = proj['config']  # (a sqlite3.Row's `in` looks at its values, not its columns)
        except (KeyError, IndexError):
            config = None
        if config is None or not hasattr(store, 'read_version'):
            return _read_profile_usage(self, proj)  # (a stand-in engine with no revisions to follow)
        key = (config, store.read_version('compiler_rows', proj['id']), store.read_version('audit_layout', proj['id']))
        kept = self.__dict__.setdefault('_profile_usage', {})
        found = kept.get((id(store), proj['id']))
        if found is None or found[0] != key:
            found = kept[(id(store), proj['id'])] = (key, _read_profile_usage(self, proj))
        return [dict(profile, flags=list(profile['flags'])) for profile in found[1]]

    def compiler_test_result(self, proj, fn):
        store = self.project_store(proj['id'])
        row = store.one("SELECT * FROM compiler_tests WHERE function_id=?", fn["id"])
        if row is None:
            return None
        row, comparison = project_analysis_storage.comparison(store, row)
        candidates = self._used_comparison_candidates(proj) if comparison.get("used_profiles_only") else self._comparison_candidates(proj)
        if comparison.get("flags_only"):
            own = compiler_for(self.cfg(proj), fn["vram"], fn)
            candidates = [p for p in candidates if p[0] == own["toolchain"]]
        digest = self._comparison_digest(proj, fn, self._comparison_source(fn), candidates)
        default = self.cfg(proj)["compiler"]
        for result in comparison.get("ranked", []):
            result["default"] = result["toolchain"] == default["toolchain"] and result["flags"] == default["flags"]
        return {"completed_at": row["completed_at"], "stale": digest != row["input_digest"], "comparison": comparison}

    def run_compiler_comparison(self, slug, log=print, function="", untested_only=True, flags_only=False, auto_apply=False, used_profiles_only=False,
                                apply_matches=False):
        lock = self._compiler_comparison_locks.setdefault(slug, threading.Lock())
        if not lock.acquire(blocking=False):
            raise NetworkError("A compiler comparison is already running for this project. Wait for it to finish.")
        try:
            check = getattr(log, 'check_cancel', None)
            with compiler.cancellable(check or (lambda: None)):  # a plain log (scripts, tests) can't be stopped
                if check:
                    check()
                return self.survey_compilers(slug, log=log, all_installed=True, function=function,
                                             untested_only=untested_only and not function, flags_only=flags_only, auto_apply=auto_apply, used_profiles_only=used_profiles_only,
                                             apply_matches=apply_matches)
        finally:
            lock.release()

    @batched
    def survey_compilers(self, slug: str, log=lambda line: None, limit: int | None = None, state: dict | None = None,
                         all_installed: bool = False, function: str = "", untested_only: bool = False, flags_only: bool = False,
                         auto_apply: bool = False, used_profiles_only: bool = False, apply_matches: bool = False) -> dict:
        # Saved-file watching owns synchronization. A comparison uses current DB inputs and
        # rejudges before applying; loading a project here must not restore/reverify its files.
        from .. import comparison_pool
        # An installed-compiler comparison judges its profiles in worker processes while the app lets it (the app's
        # one interpreter judged four at a time and left most of the machine idle).
        with self.progress.view() if hasattr(self,'progress') else nullcontext(), \
                comparison_pool.lease() if all_installed else nullcontext(), project_analysis_storage.deferred_saves(self) if all_installed else nullcontext():
            if (auto_apply or apply_matches) and all_installed and not function:
                from ..compiler_apply_queue import Queue
                queue = Queue(self, log)
                try:
                    return self._survey_compilers(slug,queue,limit,state,all_installed,function,untested_only,
                                                  flags_only,auto_apply,used_profiles_only,apply_queue=queue,
                                                  apply_matches=apply_matches)
                finally:queue.close()
            return self._survey_compilers(slug,log,limit,state,all_installed,function,untested_only,
                                          flags_only,auto_apply,used_profiles_only,apply_matches=apply_matches)

    def _survey_compilers(self, slug: str, log=lambda line: None, limit: int | None = None, state: dict | None = None,
                         all_installed: bool = False, function: str = "", untested_only: bool = False, flags_only: bool = False,
                         auto_apply: bool = False, used_profiles_only: bool = False, apply_queue=None, apply_matches: bool = False) -> dict:
        """The judge's part of the compiler map. Agents' C for functions that don't match yet, built with each other
        compiler the project uses: C that matches the game with another compiler (and not with today's) confirms that
        compiler for its function. Contradicted functions first, then the closest attempts; C already tried is
        skipped. Then each run of the map with confirmations becomes a suggestion, checked like an agent's."""
        if type(auto_apply) is not bool or auto_apply and not all_installed:
            raise NetworkError("Auto-apply requires an installed-compiler comparison and a boolean option.")
        if type(apply_matches) is not bool or apply_matches and not all_installed:
            raise NetworkError("Applying matches requires an installed-compiler comparison and a boolean option.")
        if not isinstance(function, str):
            raise NetworkError("Choose a function by name.")
        started=time.monotonic()
        check_cancel=getattr(log,'check_cancel',lambda:None)
        report=getattr(log,'progress',lambda value:None)
        def preparing_phase(label):
            check_cancel()
            report({'phase':'preparation','stage':label,'elapsed':time.monotonic()-started})
        def phase_done(label,began):
            log(f'Compiler preparation · {label}: {time.monotonic()-began:.3f}s')
        preparing_phase('Reading project settings')
        began=time.monotonic()
        self._rom_only(slug, "the compiler survey")
        proj = self._project(slug)
        phase_done('Project settings',began)
        # An installed-compiler comparison only compiles and judges, so every ROM console has it (GBA games had no
        # panel while they lacked a compiler map it never builds); the survey reads the map.
        if not self.is_rom(proj) or not all_installed and arch.COMPILER_MAP not in self.console(proj).features:
            raise NetworkError(f"{self.console(proj).name} has no compiler map yet")
        cached=self._cmaps.get(proj['id'])
        cmap=cached[1] if all_installed and cached else (None if all_installed else self.compiler_map(proj))
        cfg = self.cfg(proj)
        if function and not all_installed:
            raise NetworkError("Single-function comparison needs installed-compiler mode.")
        preparing_phase('Checking installed compiler profiles')
        began=time.monotonic()
        candidates = self._used_comparison_candidates(proj) if used_profiles_only else self._comparison_candidates(proj, all_installed)
        phase_done('Compiler profiles',began)
        if all_installed and not candidates:
            raise NetworkError("Install at least one usable compiler in Compilers & tools before testing.")
        if all_installed and not function:
            scope = "all eligible" if limit is None else f"up to {limit}"
            log(f"Testing {len(candidates)} compiler/flag combinations per function on {scope} existing unmatched C attempts. This uses the same flag search as a single-function comparison and may take longer.")
        old = cfg.get("compiler_survey") or {}
        tried, confirmed = ({}, {}) if all_installed else (dict(old.get("tried", {})), dict(old.get("confirmed", {})))
        preparing_phase('Loading function queue')
        began=time.monotonic()
        if function:
            fn=self._function(function,slug)
            if not self._comparison_source(fn):
                raise NetworkError("This function has no C attempt yet. Create a draft or attempt first.")
            rows=[fn]
            log(f"{function}: testing all {len(candidates)} supported compiler/flag combinations (not an exhaustive search of every possible flag).")
        else:
            fields='id,vram,best_score' if all_installed else '*'
            rows=self.project_store(proj['id']).all(f"SELECT {fields} FROM functions WHERE project_id=? AND status NOT IN ('matched', 'asm') AND n_insns>=?",
                                proj['id'],0 if all_installed else self.SURVEY_MIN_INSNS)
        contradicted=cmap.contradicted if cmap else set()
        rows.sort(key=lambda f:(f['vram'] not in contradicted,f['best_score'] if f['best_score'] is not None else 1<<30))
        phase_done('Function queue',began)
        state = state if state is not None else {}
        comparison = None
        check_cancel = getattr(log, "check_cancel", lambda: None)
        improvements = []
        results = []
        n = found = skipped = applied_count = 0
        # Why functions were left out, so the panel can say it (a finished run said only "2527 unchanged comparisons
        # skipped" and left the user asking why 55 of ~2,600 unmatched functions were tested). `skipped` stays the
        # sum of the first two; functions with no C attempt were never counted as skipped.
        skip_reasons = {"unchanged": 0, "no_compiler": 0, "no_source": 0}
        available_candidates = candidates
        if used_profiles_only:
            log("Only exact compiler profiles currently assigned to project functions; no generated flag variations.")
        if flags_only:
            log("Flag variations only: each function uses its currently selected compiler; other compilers are skipped.")
        # Discover eligibility in small batches and yield each batch immediately.
        # Large sources/assembly are fetched only for that batch, not the project.
        planned_digests={}
        total=len(rows) if limit is None else min(limit,len(rows));deferred=max(0,len(rows)-total)
        if all_installed:
            metadata=rows
            preparing_phase('Reading shared headers and symbols')
            began=time.monotonic()
            shared=self._comparison_inputs(proj,available_candidates)
            previous_tests={r['function_id']:r['input_digest'] for r in self.project_store(proj['id']).all(
                "SELECT t.function_id,t.input_digest FROM compiler_tests t JOIN functions f ON f.id=t.function_id "
                "WHERE f.project_id=?",proj['id'])} if untested_only else {}
            phase_done('Shared inputs and history',began)
            total=None;deferred=0
            def eligible_rows():
                nonlocal total,deferred,skipped
                scanned=eligible=0
                def preparing():
                    report({'phase':'eligibility','checked':scanned,'scan_total':len(metadata),
                            'eligible':eligible,'skipped':skipped,'skip_reasons':dict(skip_reasons),'completed':n})
                preparing()
                for offset in range(0,len(metadata),25):
                    check_cancel()
                    batch=metadata[offset:offset+25]
                    if function:
                        full=batch
                    else:
                        loaded={r['id']:r for r in self.project_store(proj['id']).all(
                            'SELECT id,project_id,name,unit,vram,rom_offset,status,best_score,best_source,matched_source,meta,target,relocs '
                            'FROM functions WHERE project_id=? AND id IN (SELECT value FROM json_each(?))',
                            proj['id'],json.dumps([r['id'] for r in batch]))}
                        full=[loaded[r['id']] for r in batch if r['id'] in loaded]
                    pending=[]
                    for fn in full:
                        check_cancel()
                        scanned+=1
                        if not function and fn['status'] in ('matched','asm'):continue
                        source=self._comparison_source(fn)
                        if not source:
                            skip_reasons['no_source']+=1;continue
                        own=compiler_for(cfg,fn['vram'],fn)
                        options=([p for p in available_candidates if p[0]==own['toolchain']] if flags_only else available_candidates)
                        if not options:
                            skipped+=1;skip_reasons['no_compiler']+=1;continue
                        digest=self._comparison_digest(proj,fn,source,options,shared)
                        if untested_only and previous_tests.get(fn['id'])==digest:
                            skipped+=1;skip_reasons['unchanged']+=1;continue
                        planned_digests[fn['id']]=digest
                        pending.append(fn);eligible+=1
                    scanned=min(offset+len(batch),len(metadata))
                    if scanned==len(metadata):
                        total=eligible if limit is None else min(limit,eligible);deferred=max(0,eligible-total)
                    preparing()
                    yield from pending
                total=eligible if limit is None else min(limit,eligible);deferred=max(0,eligible-total)
            rows=eligible_rows()
            from .. import comparison_pool
            if (pool:=comparison_pool.current()) is not None and not function:
                def prefetch(row):
                    # The workers take the next functions' profiles while this one's last few finish.
                    source=self._comparison_source(row)
                    if not source:return
                    own=compiler_for(cfg,row['vram'],row)
                    options=[p for p in available_candidates if p[0]==own['toolchain']] if flags_only else available_candidates
                    pool.prefetch(slug,row,options,source)
                rows=comparison_pool.ahead(rows,prefetch)
        for fn in rows:
            check_cancel()
            if limit is not None and n >= limit:
                if all_installed:continue  # Count deferred work after the first results.
                break
            discovered = fn
            if all_installed and not function:
                # Assembly and seeds are needed only for work actually selected to compile.
                fn = self.project_store(proj['id']).one('SELECT * FROM functions WHERE project_id=? AND id=?', proj['id'], fn['id'])
                if fn is None or fn['status'] in ('matched', 'asm'):
                    continue
            source = self._comparison_source(fn)
            if not source:
                continue
            own = compiler_for(cfg, fn["vram"], fn)
            candidates = ([p for p in available_candidates if p[0] == own["toolchain"]]
                          if flags_only else available_candidates)
            if not candidates:
                skipped += 1
                skip_reasons["no_compiler"] += 1
                continue
            input_digest = planned_digests.get(fn["id"])
            if all_installed and any(fn[key] != discovered[key] for key in discovered.keys()):
                input_digest = self._comparison_digest(proj, fn, source, candidates, shared)
            digest = hashlib.sha1(json.dumps([source, candidates]).encode()).hexdigest()[:16]
            if tried.get(str(fn["vram"])) == digest:
                continue
            n += 1
            own = compiler_for(cfg, fn["vram"], fn)
            today = (own["toolchain"], tuple(own["flags"]))
            if all_installed:
                matches = []
                baseline = 100.0 if fn["status"] == "matched" else (max(0.0, 100 * (1 - fn["best_score"] / max(1, fn["n_insns"] * 100)))
                            if fn["best_score"] is not None else None)
                best = None
                best_profile = None
                ranked = []
                report = getattr(log, 'progress', lambda value: None)
                progress = {"function": fn["name"], "tested": 0, "combinations": len(candidates),
                            "before": baseline, "best": best, "profile": best_profile, "exact_matches_current": 0,
                            "total": total, "remaining": total - (n - 1) if total is not None else None, "deferred": deferred,
                            "completed": n - 1, "improved": len(improvements), "exact": found,
                            "skipped": skipped, "skip_reasons": dict(skip_reasons), "results": list(results), "auto_apply": auto_apply, "apply_matches": apply_matches,
                            "applied_count": applied_count}
                report(progress)
                if n==1:log(f'Compiler preparation · first compile ready: {time.monotonic()-started:.3f}s')
                from ..compiler_profiles import check_profiles
                with closing(check_profiles(self, proj, fn, candidates, source, check_cancel)) as checks:
                    for index, ((tc, flags), (ok, diff, _)) in enumerate(checks, 1):
                        check_cancel()
                        percent = 100.0 if ok else diff.percent if diff is not None else None
                        if all_installed:
                            ranked.append({"toolchain": tc, "flags": list(flags), "percent": percent,
                                           "exact": ok, "current": (tc, flags) == today,
                                           "default": tc == cfg["compiler"]["toolchain"] and list(flags) == cfg["compiler"]["flags"]})
                        if percent is not None and (best is None or percent > best):
                            best, best_profile = percent, [tc, list(flags)]
                            if not function and (baseline is None or best > baseline + 0.001):
                                before_text = f"{baseline:.2f}%" if baseline is not None else "no previous score"
                                log(f"{fn['name']}: better settings found: {before_text} → {best:.2f}% "
                                    f"with {self._short((tc, flags))}. Settings unchanged.")
                        if function:
                            score_text = f"{percent:.2f}%" if percent is not None else "could not compile or compare"
                            log(f"{index}/{len(candidates)} · {self._short((tc, flags))}: {score_text}"
                                + (" — exact match" if ok else "")
                                + (" (current settings)" if (tc, flags) == today else ""))
                        if ok:
                            matches.append([tc, list(flags)])
                            log(f"{fn['name']}: MATCH {self._short((tc, flags))}"
                                + (" (current settings)" if (tc, flags) == today else ""))
                        progress = {**progress, "tested": index, "best": best, "profile": best_profile, "exact_matches_current": len(matches)}
                        report(progress)
                        if index % 10 == 0:
                            best_text = f"{best:.2f}%" if best is not None else "no usable result"
                            before_text = f"{baseline:.2f}%" if baseline is not None else "no previous score"
                            log(f"{fn['name']}: {index}/{len(candidates)} combinations tested; "
                                f"best {best_text} (saved {before_text}); {len(matches)} exact matches.")
                improved = best is not None and (baseline is None or best > baseline + 0.001)
                if improved:
                    improvements.append({"function": fn["name"], "before": baseline, "best": best,
                                         "profile": best_profile})
                ranked.sort(key=lambda r: (not (r["exact"] and r["default"]), r["percent"] is None, -(r["percent"] or 0), r["toolchain"], r["flags"]))
                completed = {"before": baseline, "best": best, "profile": best_profile,
                             "tested": len(candidates), "exact_matches": len(matches),
                             "improved": improved, "ranked": ranked, "flags_only": flags_only, "used_profiles_only": used_profiles_only}
                check_cancel()
                project_analysis_storage.save_comparison(self, proj['id'], fn["id"], input_digest, completed)
                applied = False
                result_row = {"function": fn["name"], "before": baseline, "best": best,
                              "profile": best_profile, "improved": improved, "exact": bool(matches),
                              "applied": False, "apply_error": ""}
                results.append(result_row)
                # An N64 function's m2c draft scored 82.6% at -O1 against 70.5% at -O2 and moved to -O1; its exact C
                # needs the game's -O2, so every later search measured the right C with the wrong settings.
                draft_gain = improved and not matches and machine_draft(self.project_store(proj['id']), fn, source)
                if auto_apply and draft_gain:
                    result_row["apply_error"] = completed["apply_error"] = (
                        "not applied: only m2c's machine draft scores better, and a draft follows any settings")
                    log(f"{fn['name']}: {result_row['apply_error']}.")
                    project_analysis_storage.save_comparison(self, proj['id'], fn["id"], input_digest, completed)
                # "Apply matches" takes exact C only; "apply better settings" takes partial gains too. An exact
                # profile wins over one that merely scores 100% without matching.
                target = matches[0] if matches and best_profile not in matches else best_profile
                wanted = auto_apply and (improved or matches) or apply_matches and matches
                if wanted and target and not draft_gain:
                    def apply(fn=fn, source=source, candidates=candidates, input_digest=input_digest,
                              target=target, completed=completed, result_row=result_row):
                        nonlocal applied_count
                        applied, apply_error = False, ""
                        check_cancel()
                        log(f"{fn['name']}: rechecking and applying best settings.")
                        try:
                            current = self._function(fn["name"], slug)
                            current_proj = self._project(slug)
                            if (self._comparison_source(current) != source or
                                    self._comparison_digest(current_proj, current, source, candidates) != input_digest):
                                raise NetworkError("Code or build inputs changed during comparison; review a fresh result before applying.")
                            check_cancel()
                            self.apply_function_compiler(slug, fn["name"], target[0], target[1])
                            applied = True
                            applied_count += 1
                            log(f"{fn['name']}: best settings applied and rechecked.")
                            fresh = self._function(fn["name"], slug)
                            input_digest = self._comparison_digest(self._project(slug), fresh, self._comparison_source(fresh), candidates)
                        except NetworkError as error:
                            apply_error = str(error)
                            log(f"{fn['name']}: auto-apply skipped: {error}")
                        completed.update(applied=applied, apply_error=apply_error)
                        result_row.update(applied=applied, apply_error=apply_error)
                        project_analysis_storage.save_comparison(self, proj['id'], fn["id"], input_digest, completed)
                    if apply_queue:
                        apply_queue.submit(fn['name'], apply)
                    else:
                        report({**progress, 'phase':'applying', 'stage':'Rechecking and applying best settings'})
                        apply()
                        applied = result_row['applied']
                if function:
                    comparison = completed
                if matches:
                    confirmed[str(fn["vram"])] = matches
                    found += 1
                elif function:
                    log(f"{fn['name']}: no exact matches among the tested combinations.")
                report({"function": fn["name"], "tested": len(candidates), "combinations": len(candidates), "exact_matches_current": len(matches),
                        "before": baseline, "best": best, "profile": best_profile,
                        "total": total, "remaining": total - n if total is not None else None, "deferred": deferred,
                        "completed": n, "improved": len(improvements), "exact": found, "skipped": skipped, "skip_reasons": dict(skip_reasons),
                        "results": list(results), "auto_apply": auto_apply, "apply_matches": apply_matches,
                        "applied": applied, "applied_count": applied_count})
                state.update(tried=n, confirmed=found)
                if n % 25 == 0:
                    log(f"{n} functions tried, {found} with exact matches")
                continue
            for tc, flags in candidates:
                check_cancel()
                if (tc, flags) == today or not self._judge_with(proj, fn, tc, list(flags), source)[0]:
                    continue
                if self._judge_with(proj, fn, today[0], list(today[1]), source)[0]:
                    break  # it matches with today's compiler too: no evidence (and an agent's next compile matches it)
                confirmed[str(fn["vram"])] = [tc, list(flags)]
                found += 1
                log(f"{fn['name']}: its C matches the game with {self._short((tc, flags))}, not with {self._short(today)}")
                break
            tried[str(fn["vram"])] = digest
            state.update(tried=n, confirmed=found)
            if n % 25 == 0:
                log(f"{n} functions tried, {found} confirmed")
        if apply_queue:apply_queue.finish()
        if all_installed:
            # Auto-apply and applying matches are explicit for this run; the compiler-map agreement preference is separate.
            log(f"Finished: {n} functions tested; {len(improvements)} have better tested settings; "
                f"{found} have exact matches. {applied_count} function profiles applied and rechecked.")
            if not n:
                log("All eligible saved attempts already have up-to-date comparisons." if skipped else
                    "No eligible unmatched C attempts yet. Run the free matching pass or agents first.")
            return {"tried": n, "skipped": skipped, "skip_reasons": skip_reasons, "retest": not untested_only, "total": total, "remaining": max(0, total - n),
                    "deferred": deferred, "confirmed": found, "matches": confirmed, "comparison": comparison,
                    "improvements": sorted(improvements, key=lambda r: -r["best"]), "results": results,
                    "auto_apply": auto_apply, "apply_matches": apply_matches, "applied_count": applied_count}
        check_cancel()
        self._update_cfg(slug, lambda c: c.__setitem__("compiler_survey", {"tried": tried, "confirmed": confirmed,
                                                                           "t": time.time()}))
        suggested = self._suggest_from_map(proj, confirmed)
        for line in suggested:
            log(line)
        if found:
            with self.project_store(proj['id']).tx() as db:
                self._event(db, proj["id"], None, "compiler",
                            f"the compiler survey: {found} function(s) match with another compiler than today's")
        return {"tried": n, "confirmed": found, "suggested": suggested}

    def _suggest_from_map(self, proj, confirmed: dict) -> list[str]:
        """Each run of the map that the judge says another compiler built, as a suggestion from the autopilot (applied
        by itself only where the user lets proven compiler changes apply; checked against matched functions)."""
        proj = self._project(proj["slug"])  # its settings as the survey left them
        cmap = self.compiler_map(proj, fresh=True)  # with the survey's confirmations
        agent, _ = self.local_agent("autopilot")
        out = []
        for run in cmap.proposals(self.RANGE_PROOF_BYTES, self.RANGE_PROOF_FUNCTIONS):
            proof = next((int(a) for a, lab in sorted(confirmed.items())
                          if run.start <= int(a) < run.end and compilermap.kind((lab[0], tuple(lab[1]))) == compilermap.kind(run.label)), None)
            if proof is None:
                continue
            fn = self.project_store(proj['id']).one("SELECT * FROM functions WHERE project_id=? AND vram=?", proj["id"], proof)
            source = self._comparison_source(fn) if fn else None
            if not source:
                continue
            tc, flags = confirmed[str(proof)][0], tuple(confirmed[str(proof)][1])
            text = (f"The compiler map: {run.functions} functions at 0x{run.start:X}-0x{run.end:X} look built by "
                    f"{self._short((tc, flags))}; {run.confirmed} of them match the game with it and not with today's "
                    f"compiler ({fn['name']}'s C is the check).")
            try:
                said = self.suggest(agent, proj["slug"], text, compiler=tc, flags=" ".join(flags), function=fn["name"],
                                    ranges=f"0x{run.start:X}-0x{run.end:X}", source=source)
            except NetworkError as e:
                said = f"not suggested: {e}"
            out.append(f"0x{run.start:X}-0x{run.end:X} {self._short((tc, flags))}: {said}")
        return out

    def _compiler_brief(self, fn, proj) -> list[str]:
        """What get_function says when the map disagrees with the compiler a function is built with."""
        try:
            cmap = self.compiler_map(proj)
        except Exception:  # never stands between an agent and the function
            logging.getLogger("decompdecomp").exception("the compiler map failed")
            return []
        if cmap is None or fn["status"] == "matched":
            return []
        own = compiler_for(self.cfg(proj), fn["vram"], fn)
        today = (own["toolchain"], tuple(own["flags"]))
        looks = cmap.of.get(fn["vram"])
        lines = []
        if looks and compilermap.kind(looks) != compilermap.kind(today):
            lines.append(f"The compiler map says this part of the game looks built by {self._short(looks)}, not "
                         f"{self._short(today)}: if it won't match, try_compiler(\"{fn['name']}\", \"{looks[0]}\", "
                         f"\"{' '.join(looks[1])}\").")
        if fn["vram"] in cmap.contradicted:
            habits = ", ".join(cmap.never.get(compilermap.kind(today), []))
            lines.append(f"Its code shows a habit {self._short(today)} never has here ({habits}): it was probably "
                         f"built by another compiler. compiler_map() shows which compilers this game uses.")
        for c in self.rangechecks.checks_on(proj, fn["vram"]):
            lines.append(self.rangechecks.task_text(c, fn["name"]))
        return ["", "### Compiler"] + lines if lines else []

    def _in_game(self, proj, spans) -> None:
        """Each address range starts and ends among the game's functions. A GBA game's agent wrote 0x38E04-0x80390E4
        for 0x08038E04: its range check grew it to nearly the whole game, and Apply could only fail (it broke 1,447
        matches)."""
        if not spans:
            return
        row = self.project_store(proj["id"]).one("SELECT MIN(vram) lo, MAX(vram+size) hi FROM functions WHERE project_id=?",
                                                 proj["id"])
        if not row or row["lo"] is None:
            return
        for a, b in spans:
            if b <= a or a < row["lo"] or b > row["hi"]:
                raise NetworkError(f"0x{a:X}-0x{b:X} isn't inside the game's code (0x{row['lo']:X}-0x{row['hi']:X}): "
                                   "check the range's start and end")

    def suggest(self, agent: Agent, slug: str, text: str, compiler: str = "", flags: str = "",
                function: str | None = None, ranges: str = "", source: str = "", *, review_only: bool = False) -> str:
        """A change to the project's setup an agent can't make itself (the compiler, its flags, anything), for the user
        to apply or dismiss. With a compiler and a function whose C is ready, it's checked first: that C, built with the
        suggested compiler, matches the game or doesn't (GTA San Andreas: agents said EE-GCC 2.96, then 2.95.3). The
        same compiler and flags suggested again counts as another agent agreeing. `ranges` ("0x10BFD0-0x10CD40, ..."):
        the compiler built those address ranges only (a game built by several compilers)."""
        text = " ".join(text.split())[:1000]
        spans = parse_ranges(ranges)
        if spans and not compiler:
            raise NetworkError("say which compiler built those ranges (compiler=...)")
        if not text:
            raise NetworkError("say what should change, and what you saw that says so")
        proj = self._project(slug)
        cfg = self.cfg(proj)
        self._in_game(proj, spans)
        tc, flag_list, check = None, [], None
        if compiler and self.filecompilers.applies(slug):  # its files each have one: a range is checked on files
            return self.filecompilers.suggest(agent, slug, text, compiler, function, ranges)
        if compiler:
            if self.fork_slug(slug):
                raise NetworkError("a fork builds with its project's own compilers: suggest the change in words only")
            tc = self._toolchain_named(cfg, compiler)
            flag_list = flags.split() or consoles.default_flags(cfg, tc)
            if not spans and not function and (tc, flag_list) == (cfg["compiler"]["toolchain"], cfg["compiler"]["flags"]):
                raise NetworkError("that's already the project's compiler and flags")
            if function:
                check = self._check_compiler(proj, tc, flag_list, function, source)
                if re.search(r"does not match|doesn't compile", check):
                    raise NetworkError(f"not suggested: {check.removeprefix('checked: ')}. Test compilers with "
                                       "try_compiler first; suggest the one its C matches with")

        from .. import function_profile_suggestions
        bundle = function_profile_suggestions.capture(self, proj, function, spans, source) if tc and function else None

        def change(cfg):
            items = cfg.setdefault("suggestions", [])
            same = next((s for s in items if tc and s["status"] == "open" and s["toolchain"] == tc
                         and s["flags"] == flag_list and s.get("ranges", []) == spans
                         and (s.get("function_match") or {}).get("function") == (bundle or {}).get("function")), None)
            if same is None:
                same = {"id": max((s["id"] for s in items), default=0) + 1, "text": text, "toolchain": tc,
                        "flags": flag_list, "ranges": spans, "agents": [], "check": None, "status": "open",
                        "t": time.time()}
                items.append(same)
            if bundle:
                same["function_match"] = bundle
            same["agents"] = sorted({*same["agents"], agent.name})
            if check and (not same["check"] or "matches the game" in check):
                same["check"] = check
            found.append(same)
        found: list[dict] = []
        # One function's bundle changes nothing another function builds with: its publication can wait for the next
        # sync (Progress.deferring), like the match itself. A forced one here cost every save seconds.
        self._update_cfg(slug, change, synchronize=not bundle)
        s = found[0]
        note = f" ({check})" if check else ""
        if bundle:
            if review_only:
                return f"Suggested function-only compiler bundle for {function}. Review and apply it to recheck the match.{note}"
            if not self.auto_adjusts(self._project(slug)):
                return f"Suggested function-only compiler bundle for {function}; automatic compiler changes are off. Apply it to recheck and save the source/header/profile together.{note}"
            try:
                function_profile_suggestions.apply(self, agent, self._project(slug), bundle, tc, flag_list)
                self._update_cfg(slug, lambda cfg: next(item for item in cfg['suggestions'] if item['id']==s['id']).__setitem__('status','applied'),
                                 synchronize=False)
            except NetworkError as error:
                return f"Suggested function-only bundle, not applied: {error}. No broader compiler range was changed.{note}"
            return f"MATCH: {function}'s exact source, header and compiler flags were saved together for this function only. Neighbouring settings are unchanged."
        if spans and tc:  # a hypothesis: its neighbours decide (rangecheck.py), not its size
            return f"Suggested.{note} " + self.rangechecks.propose(proj, s, function, tc, flag_list, spans, source)
        if tc and self.auto_adjusts(proj) and ("matches the game" in (s["check"] or "") or len(s["agents"]) >= self.AGREE):
            try:
                self.resolve_suggestion(slug, s["id"], apply=True, guard=True)
            except NetworkError as e:  # it would break matched code: it waits for the user
                return f"Suggested, not applied by itself: {e}.{note}"
            where = f"{', '.join(f'0x{a:X}-0x{b:X}' for a, b in spans)} build" if spans else "the project builds"
            return (f"Applied (the user lets agreed compiler changes apply themselves): {where} with "
                    f"{consoles.compiler_name(tc)} {' '.join(flag_list)} from now on.{note}")
        return f"Suggested: the user sees it on the project page and can apply it.{note}"

    def auto_adjusts(self, proj) -> bool:
        """Whether this project's proven compiler suggestions apply by themselves: the project's own setting (a game
        whose agents keep finding quirks, like Ridge Racer V, wants it off while another wants it on), else the app's
        older global one, which projects without their own keep."""
        own = self.cfg(proj).get("auto_compiler")
        return self.auto_compiler if own is None else bool(own)

    def compiler_answer(self, slug: str, check_now: bool = False, *, display_only=False) -> dict:
        with self.progress.view() if hasattr(self,'progress') else nullcontext():
            return self._compiler_answer(slug,check_now,display_only=display_only)

    def _compiler_answer(self, slug: str, check_now: bool = False, *, display_only=False) -> dict:
        """Which compiler built the game, as one answer for the GUI: the project's compiler, the parts built with
        another one (each with what checking it said), and the stretches whose code looks like another compiler's
        that nothing applies yet. The app does the checking itself: the judge's survey runs in the background when
        it's older than SURVEY_AGAIN_SECONDS, and every applied range gets looked at again once. "Survey again" and
        "Check the applied ranges" were buttons nobody could say when to press, the owner and their author included.
        `check_now`: both at once, whatever their age."""
        if self.fork_slug(slug):  # a project whose source files each have a compiler (PC, DS): the files are its parts
            files = self.filecompilers
            if files.applies(slug):  # the survey and the checks, as below, over its files (app/filecompilers.py)
                last = self.cfg(self._project(slug)).get("file_survey") or {}
                if not display_only and len(files.candidates(slug)) > 1 and (check_now or time.time() - (last.get("t") or 0) >
                                                         self.SURVEY_AGAIN_SECONDS):
                    files.start_survey(slug)
                if check_now:
                    files.recheck(slug)
            return self.forks.compiler_answer(slug)
        self._rom_only(slug, "the compiler answer")
        self.rangechecks.normalise(slug)  # (#260: a saved "checking" with no run behind it never spins the panel)
        proj = self._project(slug)
        cfg = self.cfg(proj)
        main = (cfg["compiler"]["toolchain"], tuple(cfg["compiler"]["flags"]))
        ranges = cfg.get("compiler_ranges", [])
        cmap = self.compiler_map(proj)  # None: this console has no map (no map, no survey)
        state = self.surveys.get(slug) or {}
        if cmap is not None:  # the survey reads the compiler map
            last = cfg.get("compiler_survey") or {}
            several = len({main} | {(r["toolchain"], tuple(r["flags"])) for r in ranges}) > 1  # (one compiler: nothing to try)
            if not display_only and several and state.get("state") != "running" and (check_now or time.time() - (last.get("t") or 0) > self.SURVEY_AGAIN_SECONDS):
                state = self.start_survey(slug)
        # checking a part on its neighbours needs only the judge: every ROM project's parts get it (a GBA game's 120
        # parts all said "not checked yet" while it waited behind the compiler map, which reads MIPS code only)
        if not display_only and ranges and check_now:  # "Check again now": the parts already settled are weighed again too
            self.rangechecks.reweigh_audits(proj)
        audited = {(tuple(map(tuple, c["spans"])), c["toolchain"]) for c in cfg.get("range_checks", []) if c.get("audit")}
        if not display_only and ranges and (check_now or any((((r["start"], r["end"]),), r["toolchain"]) not in audited for r in ranges)):
            self.rangechecks.audit(proj)
            cfg = self.cfg(self._project(slug))
        checks = [dict(c) for c in cfg.get("range_checks", [])]
        if any(c["status"] == "waiting" for c in checks):
            rows = self.rangechecks._rows(proj)
            for c in checks:
                if c["status"] == "waiting":
                    c["said"] = self.rangechecks.waiting_reason(c, rows)
        audits = {tuple(map(tuple, c["spans"])): c for c in checks if c.get("audit")}
        def profile_fields(toolchain, flags):
            return {"compiler": consoles.compiler_name(toolchain), "flags": " ".join(flags),
                    "flag_list": list(flags), "toolchain": toolchain, "default": (toolchain, tuple(flags)) == main,
                    "family": toolchains.compiler_family(toolchain) or toolchain}

        parts = []
        for r in ranges:
            c = audits.get(((r["start"], r["end"]),)) or {}
            parts.append({"start": r["start"], "end": r["end"], **profile_fields(r["toolchain"], r["flags"]),
                          "functions": 0, "function_list": [], "check": c.get("status", ""), "said": c.get("said", "")})
        function_parts, default_functions = [], []
        for fn in self.rangechecks._rows(proj):
            address = fn["vram"]
            own = compiler_for(cfg, address, fn)
            profile = (own["toolchain"], tuple(own["flags"]))
            entry = {k: fn[k] for k in ("name", "vram", "status")}
            if profile == main:
                default_functions.append(entry)
            part = next((p for p in parts if p["start"] <= address < p["end"]), None)
            if part is not None and profile == (part["toolchain"], tuple(part["flag_list"])):
                part["function_list"].append(entry)
                part["functions"] += 1
            elif profile != main:
                function_parts.append({"start": address, "end": address, **profile_fields(*profile),
                                       "function_only": True, "functions": 1, "function_list": [entry]})
        elsewhere = sorted((r for r in (cmap.runs if cmap else []) if r.differs()), key=lambda r: -r.functions)
        has_map = cmap is not None
        # the compiler's name and its flags apart: "built with KMC GCC 2.7.2" reads at a glance, the flags are details
        # (`mips` is what older pages called this fact: a map now also covers a project's source files, PC and DS)
        return {"compiler": consoles.compiler_name(main[0]), "flags": " ".join(main[1]), "parts": parts,
                "function_parts": function_parts, "default_function_list": default_functions,
                "default_functions": len(default_functions),
                "compiler_map": has_map, "mips": has_map,
                "elsewhere": [{"start": r.start, "end": r.end, "compiler": self._short(r.label), "functions": r.functions,
                               "confirmed": r.confirmed} for r in elsewhere[:self.ANSWER_STRETCHES]],
                "elsewhere_count": len(elsewhere),
                "checking": (state.get("state") == "running" or self.rangechecks.working(slug)
                             or any(c["status"] == "checking" for c in checks)),
                "survey": {"state": state.get("state"), "tried": len((cfg.get("compiler_survey") or {}).get("tried", {})),
                           "confirmed": len((cfg.get("compiler_survey") or {}).get("confirmed", {})),
                           "running_tried": state.get("tried", 0), "t": (cfg.get("compiler_survey") or {}).get("t")},
                "checks": [{"id": c["id"], "audit": bool(c.get("audit")), "status": c["status"], "said": c.get("said") or "",
                            "ranges": c["spans"], "compiler": self._short((c["toolchain"], tuple(c["flags"])))} for c in checks]}

    def install_compilers(self, slug: str, accept_license: bool, retest: bool = True, log=print) -> dict:
        """Every compiler of the project's console the app installs and this computer lacks (a proprietary one only
        with the user's consent), then, unless the user picked the compiler (`retest`), the compiler test again with
        all of them: the import's test could only try what was installed, and a guess from the program alone can
        miss (a game linked by CodeWarrior was GCC's code). Returns what was installed, left out, and the test's
        counts."""
        # Saved code may need the very compiler that Setup is about to install.
        proj = self.project_row(slug, sync=False)
        console = self.console(proj)
        installed, left_out = [], []
        for tid in console.installable_compilers():
            if toolchains.installed(tid) is not None:
                toolchains.fetch_source(tid, log=log)  # one installed before sources were: its source now
                continue
            if toolchains.get(tid).proprietary and not accept_license:
                left_out.append(tid)
                continue
            log(f"installing {consoles.compiler_name(tid)}")
            toolchains.install(tid, accept_license=accept_license, log=log)
            installed.append(tid)
        # (and the library pack the project needs, when detection named libultra C only it sets aside)
        from ...port import ultralib
        from ..sdk_assembly import ultralib_needed
        if self.is_rom(proj) and ultralib_needed(self, proj, limit=1):
            if accept_license or not toolchains.get(ultralib.PACK).proprietary:
                log(f"installing {toolchains.get(ultralib.PACK).name}")
                toolchains.install(ultralib.PACK, accept_license=accept_license, log=log)
                installed.append(ultralib.PACK)
            else:
                left_out.append(ultralib.PACK)
        if left_out:
            log(f"left out, as proprietary: {', '.join(toolchains.get(t).name if t == ultralib.PACK else consoles.compiler_name(t) for t in left_out)}")
        counts = self.test_compilers(slug, console.installable_compilers(), log=log) if retest and self.is_rom(proj) else {}
        return {"installed": installed, "left_out": left_out, "test": counts}

    def set_released(self, slug: str, year) -> None:
        """The year this game came out (0: not known): compilers newer than it are never offered or used (consoles.too_new).
        A compiler the project already uses stays; it's the user's to change."""
        try:
            year = int(year or 0)
        except (TypeError, ValueError):
            raise NetworkError("the release year is a number, like 1998") from None
        if year and not 1970 <= year <= 2100:
            raise NetworkError("the release year is a number, like 1998")
        self._update_cfg(slug, lambda cfg: cfg.__setitem__("released", year) if year else cfg.pop("released", None))

    def set_auto_adjust(self, slug: str, on: bool) -> None:
        self._update_cfg(slug, lambda cfg: cfg.__setitem__("auto_compiler", bool(on)))

    def _toolchain_named(self, cfg: dict, compiler: str) -> str:
        if tc := next((t.id for t in consoles.of(cfg).compilers if compiler.strip().lower() in (t.id, t.name.lower())), None):
            if why := consoles.too_new(cfg, tc):
                raise NetworkError(why)
            if toolchains.is_disabled(tc):
                raise NetworkError(f"{consoles.compiler_name(tc)} is disabled (Compilers & tools); enable it there to use it")
        names = [c.id for c in consoles.of(cfg).compilers_for(cfg)]
        tc = next((t for t in names if compiler.strip().lower() in (t, consoles.compiler_name(t).lower())), None)
        if tc is None:
            raise NetworkError(f"no compiler {compiler!r} for this game; its platform's: {', '.join(names)}")
        return tc

    def _check_compiler(self, proj, toolchain: str, flags: list[str], function: str, source: str = "") -> str:
        """Whether a function's C (`source`, else its best attempt, else its latest) matches the game when built with
        this compiler."""
        fn = self._function(function, proj["slug"])
        source = source if source.strip() else self._source_of(fn)
        if not source:
            return f"not checked: {fn['name']} has no attempt yet"
        ok, d, _ = self._judge_with(proj, fn, toolchain, flags, source)
        if d is not None and not ok:  # (refused as a suggestion, yet maybe the closest attempt there is)
            profile_attempts.keep(self, proj, fn, toolchain, flags, max(1, d.score), source)
        if d is None:
            return f"checked: {fn['name']}'s C doesn't compile with it"
        return f"checked: {fn['name']}'s C {'matches the game byte for byte' if ok else 'does not match'} with it"

    RANGE_PROOF_BYTES, RANGE_PROOF_FUNCTIONS = 256, 3

    def try_compiler(self, agent: Agent, slug: str, function: str, compiler: str, flags: str = "",
                     source: str = "", keep_match: bool = True, structured: bool = False) -> str | dict:
        """A function's C (`source`, else its best attempt) built with another compiler and flags, judged like an
        attempt but recorded as none (only the closest under another profile is kept, app/profile_attempts.py): to work out which compiler built a part of the game before suggesting it (on GTA
        San Andreas an agent tried compilers by suggesting them: 128 of its 149 suggestions were disproved)."""
        def outcome(text, exact=False, score=None):
            return {'text':text,'exact':bool(exact),'score':score} if structured else text
        if self.fork_slug(slug):  # where the project lets each file have its own compiler (DS), the fork engine's
            return self.forks.try_compiler(agent, slug, function, compiler, flags, source, keep_match=keep_match)
        proj = self._project(slug)
        cfg = self.cfg(proj)
        fn = self._function(function, slug)
        current = compiler.strip().lower() == "current"
        own = compiler_for(cfg,fn["vram"],fn)
        tc = own["toolchain"] if current else self._toolchain_named(cfg, compiler)
        flag_list = flags.split() or (own.get("flags",[]) if current else consoles.default_flags(cfg, tc))
        source = source if source.strip() else self._source_of(fn)
        if not source:
            raise NetworkError(f"{fn['name']} has no attempt yet: pass the C as source")
        what = f"{consoles.compiler_name(tc)} {' '.join(flag_list)}"
        try:
            ok, d, problem = self._judge_with(proj, fn, tc, flag_list, source)
        except toolchains.ToolchainError as error:
            # A compiler that isn't installed here is one profile's answer: compiler_experiments goes on to the next.
            return outcome(f"{what}: not tried: {error}")
        if d is not None:
            profile_attempts.keep(self, proj, fn, tc, flag_list, 0 if ok else max(1, d.score), source)
        if d is None:
            return outcome(f"{what}: doesn't compile:\n{problem.strip()[-1500:]}")
        if ok:
            self.rangechecks.tried(proj, fn, tc, flag_list, source, True)
            return outcome(f"{what}: MATCHES the game byte for byte. Suggest it: suggest(compiler=\"{tc}\", flags=\"{' '.join(flag_list)}\", "
                    f"function=\"{fn['name']}\", source=<this exact C>). A function-specific suggestion rechecks and saves only this function; broader ranges require separate neighbour evidence.", exact=True, score=0)
        return outcome(f"{what}: score {d.score} ({d.percent:.1f}%), not a match\n{d.render(context=1, max_rows=40)}", score=max(1,d.score))

    @staticmethod
    def debug_flag_variants(toolchain: str, base: list[str]) -> list[list[str]]:
        """Old GCC's debug labels affect assembler scheduling: try no debug, -g and -g3 independently. IDO's -g3 does
        too (its -g is a level, FLAG_LEVELS)."""
        from ..opt_levels import family, ido_debug_twin
        if family(toolchain) == "ido":
            twin = ido_debug_twin(base)
            return [base, twin] if twin else [base]
        if not toolchain.startswith(("gcc", "ee-gcc")) and toolchains.compiler_family(toolchain) != "gcc":
            return [base]
        plain = [f for f in base if not re.fullmatch(r"-g[0-3]?", f)]
        out = [base]
        for variant in (plain, [*plain, "-g"], [*plain, "-g3"]):
            if variant not in out:
                out.append(variant)
        return out

    def flag_variants(self, toolchain: str, base: list[str], more: tuple[str, ...] = ()) -> list[list[str]]:
        """The flags worth trying for a function on this compiler: its optimisation levels, small data on and off
        (MIPS GCC's -G; CodeWarrior's -sdatathreshold), and the few options that change the shape of code most.
        Each variant changes the project's flags in one place, so what matches says which flag it was."""
        family = toolchains.compiler_family(toolchain) or next((f for prefix, f in FLAG_FAMILIES if toolchain.startswith(prefix)), "gcc")
        levels, extras = FLAG_LEVELS[family], FLAG_EXTRAS[family] + tuple(more)
        from ..profile_hypotheses import kmc_variants
        current = next((f for f in base if f in levels), None)
        out = [base, *kmc_variants(toolchain, base)]
        for level in levels:
            if level != current:
                out.append([level if f == current else f for f in base] if current else [*base, level])
        if family in ("gcc", "ee", "snc"):
            small = next((f for f in base if f.startswith("-G") and f[2:].isdigit()), None)
            for g in SMALL_DATA_SIZES:
                if small and small != f"-G{g}":
                    out.append([f"-G{g}" if f == small else f for f in base])
        elif family == "mwcps2" and "-sdatathreshold" in base:
            at = base.index("-sdatathreshold") + 1
            for g in SMALL_DATA_SIZES:
                if base[at] != str(g):
                    out.append(base[:at] + [str(g)] + base[at + 1:])
        elif family in ("agbcc", "old_agbcc", "agbcc_arm"):  # whether the game's Thumb code can be called from ARM code changes every return
            interwork = "-mthumb-interwork"
            out.append([f for f in base if f != interwork] if interwork in base else [interwork, *base])
        out += [v for v in CompilerMixin.debug_flag_variants(toolchain, base) if v not in out]
        if family != "ido":  # (debug_flag_variants has just added IDO's one extra, -g3)
            out += [[*base, *extra.split()] for extra in extras if not set(extra.split()) <= set(base)]
        return out[:MAX_FLAG_VARIANTS]

    def named_flag_variants(self, toolchain: str, base: list[str], named: str, more: tuple[str, ...] = ()) -> list[list[str]]:
        """The variants of `base` an agent's `named` flags make (search_flags(flags=...)): all of them together, then
        each alone when there are several, each replacing the flag of its kind (an optimisation level the level, -G<n>
        the -G). Only flag_variants' own flags of the compiler may be named: anything else reaches no command line."""
        family = next((f for prefix, f in FLAG_FAMILIES if toolchain.startswith(prefix)), "gcc")
        levels, extras = FLAG_LEVELS[family], FLAG_EXTRAS[family] + tuple(more)
        small = tuple(f"-G{g}" for g in SMALL_DATA_SIZES) if family in ("gcc", "ee", "snc") else ()
        allowed = (*levels, *small, *extras)
        wanted = list(dict.fromkeys(named.split()))
        if bad := [f for f in wanted if f not in allowed]:
            raise NetworkError(f"{bad[0]!r} isn't a flag search_flags tries on {consoles.compiler_name(toolchain)}: "
                               f"name some of {' '.join(allowed)}")
        for kind in (levels, small):
            if len([f for f in wanted if f in kind]) > 1:
                raise NetworkError(f"{' and '.join(f for f in wanted if f in kind)} are one choice: name one of them")

        def put(flags: list[str], flag: str) -> list[str]:
            kind = levels if flag in levels else small if flag in small else ()
            return [f for f in flags if f not in kind and f != flag] + [flag] if kind else \
                (flags if flag in flags else [*flags, flag])
        together = list(base)
        for flag in wanted:
            together = put(together, flag)
        out = [list(base)]
        for v in [together, *([put(list(base), f) for f in wanted] if len(wanted) > 1 else [])]:
            if v not in out:
                out.append(v)
        return out

    def search_flags(self, agent: Agent, slug: str, function: str, compiler: str = "", source: str = "",
                     flags: str = "") -> str:
        """A function's C (its best attempt, or `source`) built with the variants of its compiler's flags
        (flag_variants, or the `flags` an agent named: named_flag_variants), each judged like an attempt and recorded
        nowhere: when the C looks right but won't match, the flags are often what's wrong, and agents tried them one
        compile at a time."""
        if self.fork_slug(slug):  # where the project lets each file have its own flags (PC), the fork engine's
            return self.forks.search_flags(agent, slug, function, compiler, source, flags)
        proj = self._project(slug)
        cfg = self.cfg(proj)
        fn = self._function(function, slug)
        own = compiler_for(cfg, fn["vram"], fn)
        tc = self._toolchain_named(cfg, compiler) if compiler else own["toolchain"]
        base = list(own["flags"]) if tc == own["toolchain"] else consoles.default_flags(cfg, tc)
        variants = self.named_flag_variants(tc, base, flags, consoles.of(cfg).flag_extras) if flags.strip() else \
            self.flag_variants(tc, base, consoles.of(cfg).flag_extras)
        if flags.strip() and len(variants) == 1:
            raise NetworkError(f"{fn['name']} builds with {flags.strip()} already")
        source = source if source.strip() else self._source_of(fn)
        if not source:
            raise NetworkError(f"{fn['name']} has no attempt yet: pass the C as source")
        results = []
        for variant in variants:
            ok, d, _ = self._judge_with(proj, fn, tc, variant, source)
            if d is not None:
                results.append((0 if ok else max(1, d.score), variant))
        if not results:
            return f"{consoles.compiler_name(tc)}: the C doesn't compile with any of its flag variants"
        results.sort(key=lambda r: r[0])
        own_profile = (own["toolchain"], list(own["flags"]))
        if other := next((r for r in results if (tc, r[1]) != own_profile), None):
            profile_attempts.keep(self, proj, fn, tc, other[1], other[0], source)
        lines = [f"- score {score:>5}  {' '.join(flags)}" + ("   ← the project's flags" if flags == base else "")
                 for score, flags in results[:FLAGS_SHOWN]]
        best_score, best = results[0]
        head = f"{consoles.compiler_name(tc)}, {len(results)} flag variants for {fn['name']} (lower is better):\n"
        if best_score == 0 and best != base:
            if tc == own["toolchain"]:
                self.rangechecks.tried(proj, fn, tc, best, source, True)
            return (head + "\n".join(lines) + f"\nIt MATCHES with {' '.join(best)}. Suggest it: suggest(compiler=\"{tc}\", "
                    f"flags=\"{' '.join(best)}\", function=\"{fn['name']}\", "
                    f"source=<this C>)")
        own_score = next((score for score, flags in results if flags == base), None)
        verdict = ("The flags aren't the problem: the project's are as good as any." if own_score == best_score
                   else "Other flags come closer, but none matches: look at the C again first.")
        return head + "\n".join(lines) + "\n" + verdict

    def resolve_suggestion(self, slug: str, sid: int, apply: bool, guard: bool = False, log=lambda line: None) -> None:
        """The user's answer to a suggestion: apply it (a compiler: the project switches to it) or dismiss it."""
        # Saved-file watching owns imports and exports: a forced folder check around every step here made one
        # single-function suggestion take over a minute on a 2,000-function project.
        with self.progress.view() if hasattr(self, 'progress') else nullcontext():
            hit = next((s for s in self.cfg(self._project(slug)).get("suggestions", []) if s["id"] == sid), None)
        if hit is None:
            raise NetworkError(f"no suggestion {sid}")
        from .. import function_profile_suggestions
        with self.progress.view() if hasattr(self, 'progress') else nullcontext():
            bundle = function_profile_suggestions.saved(self, self._project(slug), hit) if apply and hit['toolchain'] and not self.fork_slug(slug) else None
        if bundle:
            from ..restore_effects import batched as defer_effects
            agent, _ = self.local_agent('you')
            log('Rechecking exact source/header/profile for '+bundle['function']+' only…')
            judging = (self.progress.judging(slug, synchronize=False, publish=False)
                       if hasattr(self, 'progress') else nullcontext())
            with self.progress.view() if hasattr(self, 'progress') else nullcontext(), judging:
                defer_effects(function_profile_suggestions.apply)(
                    self, agent, self._project(slug), bundle, hit['toolchain'], hit['flags'])
            log('Exact source/header/profile saved for '+bundle['function']+' only.')
        elif apply and hit["toolchain"] and hit.get("ranges") and self.fork_slug(slug):  # (its files: each if it holds)
            self.forks.set_compiler_ranges(slug, hit["ranges"], hit["toolchain"], log=log)
        elif apply and hit["toolchain"] and hit.get("ranges"):
            self.set_compiler_ranges(slug, hit["ranges"], hit["toolchain"], hit["flags"], log=log)
        elif apply and hit["toolchain"]:
            self.set_compiler(slug, hit["toolchain"], hit["flags"], guard=guard, log=log)
        self._update_cfg(slug, lambda cfg: next(s for s in cfg["suggestions"] if s["id"] == sid).__setitem__(
            "status", "applied" if apply else "dismissed"), synchronize=False)

    @batched
    def apply_function_compiler(self, slug: str, function: str, toolchain: str, flags: list[str],
                                allow_non_improving: bool = False, preserve_other_profiles: bool = False) -> dict:
        """Revalidate a selected profile, apply one function's range, and recheck its C."""
        # Saved-file watching owns imports. Applying one DB comparison must not restore
        # the whole project through implicit _project reads or the judge's save wrapper.
        with self.progress.view() if hasattr(self, 'progress') else nullcontext():
            from ..restore_effects import batched as defer_effects
            return defer_effects(CompilerMixin._apply_function_compiler)(
                self, slug, function, toolchain, flags, allow_non_improving, preserve_other_profiles)

    def _apply_function_compiler(self, slug, function, toolchain, flags,
                                 allow_non_improving, preserve_other_profiles):
        self._rom_only(slug, "applying function compiler settings")
        proj = self._project(slug)
        fn = self._function(function, slug)
        if fn["status"] == "asm":
            raise NetworkError("This function is no longer unmatched. Run a fresh comparison.")
        source = self._comparison_source(fn)
        if not source:
            raise NetworkError("This function has no C attempt to apply. Run a fresh comparison.")
        ok, diff, _ = self._judge_with(proj, fn, toolchain, flags, source)
        if fn["status"] == "matched" and not ok:
            raise NetworkError("Matched functions can only use settings that still match byte for byte.")
        if diff is None:
            raise NetworkError("These settings could not compile or compare this function. Run a fresh comparison.")
        if not allow_non_improving and not ok and fn["best_score"] is not None and diff.score >= fn["best_score"]:
            raise NetworkError("These settings no longer improve this function. Run a fresh comparison.")
        if not ok:
            store = self.project_store(proj['id'])
            identities = {} if store is self.store else {
                'machine_ids': self._machine_agent_ids(),
                'nonexclusive_ids': self._nonexclusive_agent_ids(),
            }
            with store.tx() as db:
                self._expire_claims(db, **identities)
                if db.execute("SELECT 1 FROM claims WHERE function_id=?", (fn['id'],)).fetchone():
                    raise NetworkError('This function is being worked on. Only a verified exact match can replace active work.')
        default = self.cfg(proj)["compiler"]
        use_default = toolchain == default["toolchain"] and flags == default["flags"]
        end = fn["vram"] + fn["size"]
        if preserve_other_profiles and fn['rom_offset'] is None:
            rows = self.project_store(proj['id']).all("SELECT id,vram FROM functions WHERE project_id=? AND vram IS NOT NULL", proj['id'])
            if any(row['id'] != fn['id'] and row['vram'] == fn['vram'] for row in rows):
                raise NetworkError("This overlay shares its start address. An address-only range cannot safely isolate it.")
            # Compiler profiles are selected by function start address. Stop before
            # the next start, even when a legacy extent overlaps another overlay.
            end = min([max(fn['vram'] + 1, end)] + [row['vram'] for row in rows if row['vram'] > fn['vram']])
        own = compiler_for(self.cfg(proj), fn['vram'], fn)
        unchanged = own['toolchain'] == toolchain and list(own['flags']) == list(flags)
        if unchanged:
            pass  # Still byte-checked above; no project configuration write is needed.
        elif fn['rom_offset'] is not None:
            from ..prepared_evidence import scoped_config
            self._apply_compiler_config(proj,scoped_config(proj,fn,{'toolchain':toolchain,'flags':list(flags)}))
        else:
            self.set_compiler_ranges(slug, [[fn["vram"], end]], None if use_default else toolchain, flags)
        if fn["status"] == "matched":
            return {"said": f"Compiler settings applied to {function}; its matching C is preserved.",
                    "matched": True, "newly_matched": False, "score": 0, "match_cause": "already_matched"}
        if allow_non_improving:
            # A deliberate compiler change can lower the percentage. The old score
            # described another profile; retain the C/attempt history, rebase its score.
            with self.project_store(proj['id']).tx() as db:
                db.execute("UPDATE functions SET best_score=? WHERE id=? AND status='open'", (diff.score, fn["id"]))
        agent, _ = self.local_agent("autopilot")
        # An exact-only recheck may finish someone else's function without disturbing
        # unrelated claims. Misses never take over another worker's claim.
        self.try_quietly(agent, self._project(slug), self._function(function, slug), source,
                         synchronize=False, **({"exact_only":True} if ok else {}))
        fresh = self._function(function, slug)
        matched = fresh['status'] == 'matched'
        return {"said": (f"MATCH: {function} became byte-identical after applying compiler settings. Its verified C is saved."
                         if matched else f"Compiler settings applied to {function} only."),
                "matched": matched, "newly_matched": matched, "score": fresh['best_score'],
                "match_cause": "compiler_profile" if matched else None}

    def set_compiler_ranges(self, slug: str, ranges: list[list[int]], toolchain: str | None,
                            flags: list[str] | None = None, reopen: bool = False, log=lambda line: None) -> list[str]:
        """Address ranges built by another compiler than the rest of the game (replacing ranges they overlap), or
        with toolchain None: those ranges back to the project's compiler. Matched functions that wouldn't match any
        more stop it, unless `reopen` (removing a range the user judged a quirk: Ridge Racer V's two GCC 2.96 ranges
        held two functions whose C only matched with 2.96): then they're open again, their C their best attempt.
        Returns the functions `reopen` opened, so the page can say which the range no longer matches."""
        if self.fork_slug(slug):
            raise NetworkError("a fork builds with the project's own compilers and flags")
        if toolchain:  # (taking a range out needn't be inside the game: Check again removes ranges that aren't)
            self._in_game(self._project(slug), ranges)
            cfg = self.cfg(self._project(slug))
            toolchain = toolchains.get(toolchain).id
            flags = flags or consoles.default_flags(cfg, toolchain)
        flags = flags or []

        proj = self._project(slug)
        cfg = json.loads(proj["config"])
        def change(cfg):
            keep = []
            for r in cfg.get("compiler_ranges", []):
                pieces = [(r["start"], r["end"])]
                for a, b in ranges:
                    pieces = [(x, y) for start, end in pieces
                              for x, y in ((start, min(end, a)), (max(start, b), end)) if x < y]
                keep.extend(dict(r, start=a, end=b) for a, b in pieces)
            if toolchain:
                keep += [{"start": a, "end": b, "toolchain": toolchain, "flags": flags} for a, b in ranges]
            cfg["compiler_ranges"] = sorted(keep, key=lambda r: r["start"])
        change(cfg)
        reopened = self._apply_compiler_config(proj, cfg, reopen=reopen and not toolchain, log=log)
        with self.project_store(proj['id']).tx() as db:
            where = ", ".join(f"0x{a:X}-0x{b:X}" for a, b in ranges)
            self._event(db, proj["id"], None, "compiler", f"{consoles.compiler_name(toolchain)} {' '.join(flags)} for {where}"
                        if toolchain else f"the project's compiler again for {where}")
        return reopened

    def drop_ranges_outside(self, slug: str, log=lambda line: None) -> int:
        """Compiler ranges that don't start and end among the game's functions taken out, Check again's repair: a GBA
        game's 0x38E04-0x80390E4 (an agent's 0x08038E04 without its 0x08) was applied over 1,487 matches made with
        the game's compiler, before such ranges were refused. A match that holds only with the range's compiler keeps
        it, for that function alone (`preserve_matches`). How many ranges went."""
        proj = self._project(slug)
        cfg = json.loads(proj["config"])
        bad = []
        for r in cfg.get("compiler_ranges") or []:
            try:
                self._in_game(proj, [[r["start"], r["end"]]])
            except NetworkError:
                bad.append(r)
        if not bad:
            return 0
        log(f"taking out {len(bad)} compiler range(s) outside the game, checking the matches inside them")
        cfg["compiler_ranges"] = [r for r in cfg["compiler_ranges"] if r not in bad]
        self._apply_compiler_config(proj, cfg, log=log, preserve_matches=True)
        with self.project_store(proj['id']).tx() as db:
            for r in bad:
                self._event(db, proj["id"], None, "compiler", f"the project's compiler again for 0x{r['start']:X}-"
                            f"0x{r['end']:X}: that range isn't inside the game")
        return len(bad)

    def _reopen(self, proj, names: list[str], why: str) -> list[str]:
        """Matched functions open again: their matching C becomes their best attempt, scored with the compiler they're
        built with now, so the next agent starts from it. Returns the ones it opened."""
        cfg = self.cfg(proj)
        opened = []
        for name in names:
            fn = self.project_store(proj['id']).one("SELECT * FROM functions WHERE project_id=? AND name=?", proj["id"], name)
            if fn is None or fn["status"] != "matched":
                continue
            own = compiler_for(cfg, fn["vram"], fn)
            exact, d, _ = self._judge_with(proj, fn, own["toolchain"], list(own["flags"]), fn["matched_source"] or "")
            # (exact instructions with other data score 0 in the diff: an open function's best is never a 0)
            score = None if d is None else d.score if exact else max(1, d.score)
            with self.project_store(proj['id']).tx() as db:
                db.execute("UPDATE functions SET status='open', best_source=matched_source, best_agent_id=matched_agent_id, "
                           "best_score=?, matched_source=NULL, matched_agent_id=NULL, matched_at=NULL WHERE id=?",
                           (score, fn["id"]))
                self._event(db, proj["id"], None, "reopen", f"{name}: open again ({why})")
            opened.append(name)
        return opened

    def _apply_compiler_config(self, proj, cfg: dict, reopen: bool = False, log=lambda line: None,
                               preserve_matches: bool = False,
                               replacement_sources: dict[int, str] | None = None) -> list[str]:
        """Check proposed settings privately, then publish settings and scores together. A green population must
        describe today's compiler, including functions outside the old forty-function sample. Failed checks must
        not expose trial flags to working helpers, erase drafts or announce a change that never happened.

        Helpers keep working while this runs. What they change meanwhile is checked in another round, reusing every
        verdict whose inputs are the same, instead of aborting a long check at its end. A function matched during the
        check keeps the settings it matched with if the new ones don't match it; with `preserve_matches`, so does every
        affected match. Returns the matched functions `reopen` opened again (#259: the page says which the change no
        longer matches)."""
        before = self.cfg(proj)
        proposed = cfg
        pinned = set()  # matches given their previous settings: once, so an overlay a range can't isolate still stops
        keys = ("compiler", "compiler_ranges",'function_compilers')
        # Profile selection needs identity only. Narrow range edits must not load every source/target blob.
        identities = "id,name,vram,rom_offset"
        verdicts, scores = {}, {}  # by everything the judge saw, so a later round only does what's new
        matched_at_start = None
        check_cancel = getattr(log, 'check_cancel', lambda: None)
        report = getattr(log, 'progress', lambda value: None)
        store = self.project_store(proj['id'])

        def population(f):
            return tuple(f[k] for k in ("id", "name", "vram", "rom_offset", "unit", "size", "target", "relocs", "meta",
                                        "status", "matched_source"))

        def header(f):
            context = self._context(proj["id"], f["unit"])
            return context["header"] if context else ""

        def checked_and_saved():
            """One round: the names reopened once saved, or None when something moved and it has to be checked."""
            nonlocal proposed, matched_at_start
            check_cancel()
            current_cfg = json.loads(store.one("SELECT config FROM projects WHERE id=?", proj["id"])["config"])
            # Another change saved while we checked (a helper's one-function profile): keep it under ours.
            cfg = merge_compiler_settings(before, proposed, current_cfg)
            # An original-image override cannot change unrelated entry selectors. Keep
            # the broad path for ranges/defaults, including their overlapping overlays.
            old_profiles = current_cfg.get('function_compilers') or {}
            new_profiles = cfg.get('function_compilers') or {}
            changed = {k for k in old_profiles.keys() | new_profiles.keys() if old_profiles.get(k) != new_profiles.get(k)}
            scoped = (current_cfg.get('compiler') == cfg.get('compiler') and
                      current_cfg.get('compiler_ranges') == cfg.get('compiler_ranges') and len(changed) == 1)
            selector = next(iter(changed)) if scoped else None
            where, parameters = "project_id=?", (proj['id'],)
            if selector and ':' in selector:
                try:
                    offset, address = map(int, selector.split(':'))
                except ValueError:
                    pass
                else:
                    profiles = [p for p in (old_profiles.get(selector), new_profiles.get(selector)) if p]
                    if selector == f'{offset}:{address}' and all(p.get('vram') == address for p in profiles):
                        # Null-offset legacy entries can resolve an override by name.
                        names = [p.get('function') for p in profiles]
                        where += " AND ((rom_offset=? AND vram=?) OR (rom_offset IS NULL AND vram=? AND name IN (SELECT value FROM json_each(?))))"
                        parameters += (offset, address, address, json.dumps(names))

            def affected_ids(rows):
                return [f['id'] for f in rows if compiler_for(current_cfg, f["vram"], f) != compiler_for(cfg, f["vram"], f)]

            rows = store.all(f"SELECT {identities} FROM functions WHERE {where} ORDER BY id", *parameters)
            affected = store.all("SELECT * FROM functions WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id",
                                 json.dumps(affected_ids(rows)))
            trial = dict(proj) | {"config": json.dumps(cfg)}
            contexts = [tuple(r) for r in store.all("SELECT unit,version FROM context_versions WHERE project_id=? ORDER BY version", proj["id"])]
            matched = [f for f in affected if f["status"] == "matched"]
            if matched_at_start is None:
                matched_at_start = {f['id'] for f in matched}
                log(f"Checking {len(matched)} matched functions before changing compiler settings.")

            def judged(f):
                own = compiler_for(cfg, f["vram"], f)
                src = replacement_sources.get(f["id"]) if replacement_sources else None
                return (population(f), header(f), own["toolchain"], tuple(own.get("flags", [])), src)

            judged_matched = {f['id']: judged(f) for f in matched}
            unchecked = [f for f in matched if judged_matched[f['id']] not in verdicts]
            unchecked_rows = [
                (dict(f, matched_source=replacement_sources[f["id"]])
                 if replacement_sources and f["id"] in replacement_sources else f)
                for f in unchecked
            ]

            def matched_progress(value):
                report({**value, 'phase':'Checking affected matches', 'affected':len(affected)})
                if value['done'] == value['total'] or value['done'] % 25 == 0:
                    log(f"Checked {value['done']} of {value['total']} affected matches.")
            matched_progress({'phase':'Checking affected matches', 'done':0, 'total':len(unchecked)})
            if unchecked:
                failed = dict(self.regression_test(trial, None, only=unchecked_rows, header_for=header,
                                                   progress=matched_progress))
                verdicts.update((judged_matched[f['id']], failed.get(f['name'])) for f in unchecked)
            broken = [(f, verdicts[judged_matched[f['id']]]) for f in matched if verdicts[judged_matched[f['id']]]]
            keep = [f for f, _ in broken if f['id'] not in pinned
                    and (preserve_matches or (not reopen and f['id'] not in matched_at_start))]
            if keep:
                starts = [r['vram'] for r in store.all(
                    "SELECT vram FROM functions WHERE project_id=? AND vram IS NOT NULL", proj['id'])]
                proposed = keep_compilers(proposed, current_cfg, keep, starts)
                pinned.update(f['id'] for f in keep)
                log(f"{len(keep)} matched function(s) keep their previous compiler settings.")
                return None
            if broken and not reopen:
                error = NetworkError(f"{len(broken)} matched function(s) wouldn't match with it any more "
                                   f"({', '.join(f['name'] for f, _ in broken[:5])}): narrow the ranges or keep their compiler settings; when removing a range, reopen those functions explicitly")
                error.compiler_blockers = [{"function": f['name'], "reason": reason} for f, reason in broken]
                raise error
            broken_names = {f['name'] for f, _ in broken}
            rescored = [f for f in affected if f["status"] == "open" or f["name"] in broken_names]
            sources = {f['id']: f["matched_source"] if f["name"] in broken_names else self._source_of(f) for f in rescored}

            def scored(f):
                return (*judged(f), sources[f['id']])

            score_keys = {f['id']: scored(f) for f in rescored}
            unscored = [f for f in rescored if score_keys[f['id']] not in scores]
            log(f"Updating saved scores for {len(unscored)} affected attempts.")

            def rescore(fn):
                source = sources[fn['id']]
                own = compiler_for(cfg, fn["vram"], fn)
                _, diff, _ = self._judge_with(trial, fn, own["toolchain"], list(own["flags"]), source) if source else (False, None, "")
                return fn['id'], diff.score if diff is not None else None, fn['name']

            report({'phase':'Updating saved scores', 'done':0, 'total':len(unscored), 'affected':len(affected)})
            # Use a purpose-owned judge group; agents keep seeing the old settings until every result is validated.
            # A single-entry apply stays in its private compile session, reusing exact
            # compiler output from validation while still judging the current target.
            from contextlib import nullcontext
            with nullcontext(None) if len(unscored) <= 1 else self._pool.group('Saved attempt rescoring', proj['slug']) as pool:
                rescoring = map(rescore, unscored) if len(unscored) <= 1 else pool.map(rescore, unscored)
                for done, (fid, score, name) in enumerate(rescoring, 1):
                    check_cancel()
                    scores[score_keys[fid]] = score
                    report({'phase':'Updating saved scores', 'done':done, 'total':len(unscored),
                            'affected':len(affected), 'function':name})
                    if done == len(unscored) or done % 25 == 0:
                        log(f"Updating score {done} of {len(unscored)}: {name}")

            # An agent can finish while checks run. Never overwrite its work with a verdict from an older snapshot.
            stale = []
            with store.tx() as db:
                current = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (proj["id"],)).fetchone()["config"])
                latest = db.execute(f"SELECT {identities} FROM functions WHERE {where} ORDER BY id", parameters).fetchall()
                headers = [tuple(r) for r in db.execute("SELECT unit,version FROM context_versions WHERE project_id=? ORDER BY version", (proj["id"],))]
                latest_ids = affected_ids(latest)
                latest_affected = db.execute("SELECT id,name,vram,rom_offset,unit,size,target,relocs,meta,status,matched_source,best_source,best_score "
                                             "FROM functions WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id", (json.dumps(latest_ids),)).fetchall()
                # Helpers saving a better attempt while the check runs is normal: it only makes that function's saved
                # score stale, which is redone below. Matches, targets and the header are what a verdict depends on.
                moved = (any(current.get(k) != current_cfg.get(k) for k in keys)
                         or [population(f) for f in latest_affected] != [population(f) for f in affected]
                         or headers != contexts)
                if not moved:
                    for key in keys:
                        if key in cfg:
                            current[key] = cfg[key]
                        else:
                            current.pop(key, None)
                    db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(current), proj["id"]))
                    newest = {r["id"]: r["best_source"] for r in latest_affected}
                    for fn in affected:
                        if fn["status"] == "open":
                            if newest.get(fn["id"]) != fn["best_source"]:
                                # A helper saved a newer attempt meanwhile; our score describes the old one.
                                db.execute("UPDATE functions SET seed=NULL WHERE id=?", (fn["id"],))
                                stale.append(fn["id"])
                                continue
                            db.execute("UPDATE functions SET seed=NULL, best_score=? WHERE id=?",
                                       (scores[score_keys[fn["id"]]], fn["id"]))
                        elif fn["name"] in broken_names:
                            db.execute("UPDATE functions SET status='open', best_source=matched_source, best_agent_id=matched_agent_id, "
                                       "best_score=?, matched_source=NULL, matched_agent_id=NULL, matched_at=NULL WHERE id=?",
                                       (scores[score_keys[fn["id"]]], fn["id"]))
                            self._event(db, proj["id"], None, "reopen", f"{fn['name']}: open again (its range was removed)")
                        elif replacement_sources and fn["id"] in replacement_sources:
                            db.execute("UPDATE functions SET matched_source=? WHERE id=?",
                                       (replacement_sources[fn["id"]], fn["id"]))
            if moved:
                log("Helpers changed some of these while they were checked: checking just those again.")
                return None
            return cfg, affected, stale, broken_names

        while (saved := checked_and_saved()) is None:
            pass
        cfg, affected, stale, broken_names = saved
        self._sync_catalog_compiler(proj, cfg)
        if stale:
            fresh = dict(proj) | {"config": json.dumps(cfg)}
            for fid in stale:
                fn = store.one("SELECT * FROM functions WHERE id=?", fid)
                source = self._source_of(fn) if fn is not None and fn["status"] == "open" else None
                if not source:
                    continue
                own = compiler_for(cfg, fn["vram"], fn)
                _, diff, _ = self._judge_with(fresh, fn, own["toolchain"], list(own["flags"]), source)
                with store.tx() as db:
                    db.execute("UPDATE functions SET best_score=? WHERE id=?", (diff.score if diff is not None else None, fid))
        report({'phase':'Compiler settings saved', 'done':1, 'total':1, 'affected':len(affected)})
        log("Compiler checks passed; settings and scores saved.")
        return [fn["name"] for fn in affected if fn["status"] != "open" and fn["name"] in broken_names]

    def _sync_catalog_compiler(self, proj, cfg: dict) -> None:
        """Copy the project's default compiler into the home-wide catalog row (decomp.db's `projects`).

        The project's own database owns its settings, but the catalog kept the compiler it was imported with: a
        game switched to SN64 GCC 2.8.1 still read KMC GCC 2.7.2 there, and an agent reading the catalog reported
        the wrong compiler for its 429 open functions. Only `compiler` is copied; nothing reads the rest from there."""
        files = getattr(self, '_project_files', None)
        if files is None or 'compiler' not in cfg:
            return  # one-file layout: the catalog row is the project's own row
        with files.catalog_write() as db:
            row = db.execute("SELECT config FROM projects WHERE id=?", (proj["id"],)).fetchone()
            if row is None:
                return
            catalog = json.loads(row["config"] or "{}")
            if catalog.get("compiler") == cfg["compiler"]:
                return
            catalog["compiler"] = cfg["compiler"]
            db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(catalog), proj["id"]))

    def set_compiler(self, slug: str, toolchain: str, flags: list[str] | None = None, guard: bool = True,
                     log=lambda line: None) -> None:
        """All affected matched functions must still match, for manual and automatic changes alike.
        `guard` is retained for callers from older versions; passing False no longer bypasses byte verification."""
        if self.fork_slug(slug):
            raise NetworkError("a fork builds with the project's own compilers and flags")
        proj = self._project(slug)
        tc = toolchains.get(toolchain)
        cfg = json.loads(proj["config"])
        cfg["compiler"] = {"toolchain": tc.id, "flags": flags or consoles.default_flags(cfg, tc.id), "timeout": 20}
        self._apply_compiler_config(proj, cfg, log=log)
        with self.project_store(proj['id']).tx() as db:
            self._event(db, proj["id"], None, "compiler", f"{tc.name} {' '.join(cfg['compiler']['flags'])}")


def _read_profile_usage(self, proj):
    """`compiler_profile_usage` read from the database (self: the engine)."""
    cfg = self.cfg(proj)
    profiles = {}
    fallback={}
    for own in (cfg.get('function_compilers') or {}).values():
        fallback.setdefault((own.get('function'),own.get('vram')),own)
    for fn in self.project_store(proj['id']).all("SELECT name,unit,vram,rom_offset,status FROM functions WHERE project_id=?", proj["id"]):
        row=dict(fn)
        if row.get('rom_offset') is None:
            own=fallback.get((row.get('name'),row['vram']))
            profile=({**cfg['compiler'],'toolchain':own['toolchain'],'flags':own['flags']} if own else compiler_for(cfg,row['vram']))
        else:profile=compiler_for(cfg,row['vram'],row)
        key = (profile["toolchain"], tuple(profile["flags"]))
        if key not in profiles:
            profiles[key] = {"toolchain": key[0], "flags": list(key[1]), "functions": 0, "matched": 0}
        profiles[key]["functions"] += 1
        profiles[key]["matched"] += int(fn["status"] == "matched")
    return list(profiles.values())
