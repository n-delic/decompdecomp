"""Drafts under other profiles: each open function's machine draft and saved C judged under the compiler profiles the
project's matched functions already use, by the background drafter, after the drafts are made.

An N64 game built with KMC GCC `-O2` by default had a second profile (SN GCC 2.8.1, `-mfp64`) that a few dozen of its
matched functions used, one by one. A one-off sweep that judged each of its 443 open functions' existing C under that
profile found 18 exact, and 17 of them were the untouched machine draft (the stored one or one made fresh), not the
saved best, which agents had tuned toward the default. The same profile with `-mfp32` matched 3 more float functions
whose targets use only even float registers. Nothing in the app tried that: the profile probe (profile_probe.py) runs
only inside the autopilot's saved-source pass and the Deep Permuter, for functions with saved C, and plans another
profile there only when five functions use it.

What runs, for each open function, smallest first:
- the texts: the stored machine draft, a draft made fresh by m2c with the header's declarations (match_brief.draft:
  m2c without its strict mode, what an agent's brief shows), and the saved best, each judged once (the same text is
  judged only once);
- the profiles (`plan`): the ones the project's matched functions use now (compiler_profile_usage: per-function
  profiles, ranges and the default), the most used first, never the function's own; then those of the matched
  functions beside it that the most used ones leave out (`neighbour_profiles`: a file or library built its own way
  is a few functions of a large project, so counting the whole project never reaches its profile); for a library
  function (by name or library detection), before the used ones, the profiles the console's SDK library was built with
  (`Console.library_profiles`: libultra under IDO), which no matched function need use yet; before all of them but the
  neighbours' level, for old GCC, the function's own flags with `-g` (debug_pairs.debug_flags), however far its C is:
  in one N64 game most hand matches needed `-g` for that one function, some on a machine draft scoring near 2000, and
  no score gate let those be tried; and for a MIPS GCC function whose
  target's float registers point to the other register file (fp_fingerprints.why), the other `-mfp` flag of its own
  profile and of each of those;
- the profile the compiler comparison scored the function's C best under, when that C was far from matching and
  gained ten points there (comparison_leads.py), judged before the used ones whether or not it is among them; the
  functions that have one are looked at before the rest, the largest gain first;
- first, an attempt kept as exact under another profile (profile_attempts.py: try_compiler, search_flags and
  compiler_experiments keep one without applying it), with its own C under its own profile;
- each pair through deep_profiles.probe, the call the profile probe and the Deep Permuter's sweep use: a verdict is
  cached per (function, text, build inputs, profile) and never compiled twice, and only an EXACT pair is rechecked and
  applied, for that function only, through `suggest` and the project's own rule for automatic compiler changes (with
  them off, the exact pair waits on the project page). Never a project default or a compiler range, never a score.
- for a function far from matching whose nearest matched neighbours mostly share another optimisation level
  (neighbour_levels.py), its own flags at that level are judged first, and the closest text at that level is then
  repaired under it (draft repairs, bounded), an exact child applied the same way, for that function only;
- otherwise, when the closest pair, or the attempt kept under another profile (an agent's try_compiler or a trial),
  beats the function's own best, that text is repaired under its profile the same way (bounded, an exact child applied
  for that function only; an attempt within neighbour_levels.CLOSE_SCORE gets a larger allowance). A function at 465 under its KMC profile had a 50 kept under SN 2.8.1 whose two-register swap
  one library child closed (a `do { } while (0)` on one assignment), and nothing ever repaired it: the agents' search
  and the Deep Permuter run under the function's own profile only;
- where the target shows `-g`'s marks (debug_pairs.wants_g), the closest draft under `-g` is repaired under it too
  (bounded), even when another text is closer: a saved C tuned without `-g` can't get there;
- the closest pair that was not exact is kept as the function's closest attempt under another profile
  (profile_attempts.py), which briefs hand on. It changes no score and no setting.

A function's pass is recorded as finished (a `reuse_trials` marker over its target, its draft's inputs, its saved C,
the kept attempt and the profiles) only when every pair was judged, so a Stop or an idle project leaves it for the next pass, and a new
draft, a new saved C or a profile's first match makes it worth one more pass (whose old pairs need no compile). A
function another worker holds is left for the next look. The drafter runs the pass while the project is being worked
on (project_activity), on its own low-priority worker group ("Drafts under other profiles" in Background work, whose
Stop ends the pass until the drafter starts again).

ROM mode only, like the profile probe: a project-mode build gives each source file its compiler and flags
(ROADMAP.md, "Drafts under other profiles in project mode, and on the PS3"). In a room the host's copy judges.
"""
from __future__ import annotations

import hashlib
import json
import logging

from ..arch.mips_profile_evidence import words_of
from . import (
    comparison_leads,
    debug_pairs,
    deep_permuter,
    deep_profiles,
    fp_fingerprints,
    neighbour_levels,
    opt_levels,
    profile_attempts,
    profile_detection,
    project_activity,
)
from .deep_profile_sweep import _ready

log = logging.getLogger("decompdecomp")

SIGNATURE = "profile-drafts-v3:"  # v2: a level that beats the best on a plain draft is repaired too; v3: a closer
# attempt under another profile is repaired too, and a newly kept one is worth another pass
MAX_USED = 4  # the project's most used profiles judged per function (their float-register variants come on top)
NEIGHBOURS = 2  # the matched functions on each side of a function whose profiles are judged too
HOLD_SECONDS = 600  # one function's hold: every pair below compiles in far less
SEARCH_MINUTES = 10
VERIFY = 3  # compiles an exact pair's recheck and apply take beyond the pairs themselves (deep_profiles.probe)
WAITING = "Exact match found"  # deep_profiles.probe's word for an exact pair waiting on the project page


def key(profile) -> tuple:
    flags = profile["flags"]
    return profile["toolchain"], tuple(flags.split() if isinstance(flags, str) else flags)


def supported(net, proj) -> bool:
    """A local ROM project: a project-mode build owns its files' compilers, a room its host's."""
    return profile_detection.supported(net, proj)


def used_profiles(net, proj) -> list[dict]:
    """The profiles the project's matched functions are built with now, the most used first: [{toolchain, flags,
    matched}]. A profile no matched function uses is a guess, and the profile probe has the evidence rules for those."""
    used = [p for p in net.compiler_profile_usage(proj) if p["matched"] > 0 and _ready(p["toolchain"])]
    return [{"toolchain": p["toolchain"], "flags": list(p["flags"]), "matched": p["matched"]}
            for p in sorted(used, key=lambda p: (-p["matched"], key(p)))]


def neighbour_profiles(net, proj, cfg, fn, used) -> list[dict]:
    """Those of `used` that the matched functions nearest to `fn` (NEIGHBOURS on each side) are built with, however
    few functions of the project use them. By place in the ROM, which overlays don't share, else by address."""
    from ..project import compiler_for
    row = dict(fn)
    column = "rom_offset" if row.get("rom_offset") is not None else "vram"
    if row.get(column) is None:
        return []
    near = set()
    for side, order in (("<", "DESC"), (">", "ASC")):
        for other in net.project_store(proj["id"]).all(
                "SELECT name,vram,rom_offset FROM functions WHERE project_id=? AND status='matched' "
                f"AND {column}{side}? ORDER BY {column} {order} LIMIT ?", proj["id"], row[column], NEIGHBOURS):
            theirs = compiler_for(cfg, other["vram"], other)
            if theirs.get("toolchain") and not theirs.get("cmd"):
                near.add(key(deep_profiles._profile(theirs)))
    return [p for p in used if key(p) in near]


def _fp_variant(arch, profile, code, big_endian) -> list[str] | None:
    """`profile`'s flags with the other `-mfp` flag, when the target's float registers say it was built so. MIPS GCC
    profiles that name the register file only (as profile_probe.mips_gcc): IDO has no such flag."""
    flags = list(profile["flags"])
    if (arch != "mips" or not code or profile.get("cmd") or str(profile["toolchain"]).startswith("ido-")
            or not any(f in fp_fingerprints.FP_FLAGS for f in flags)):
        return None
    return fp_fingerprints.flipped(flags) if fp_fingerprints.why(flags, code, (), big_endian) else None


def library_profiles(net, proj, fn, own) -> list[dict]:
    """The installed profiles the console's SDK library was built with, when `fn` is library code."""
    from . import profile_probe
    row = dict(fn)
    big = bool(proj["big_endian"]) if "big_endian" in proj.keys() else True
    if not profile_probe.library_function(net, proj, row):
        return []
    found = net.console(proj).library_profiles(own["toolchain"], words_of(bytes(row.get("target") or b""), big))
    return [p for p in found if _ready(p["toolchain"])]


def plan(arch, own, used, code, big_endian=True, near=(), level=None, lead=None, library=(), debug=None) -> list[dict]:
    """The profiles to judge one function's texts under, in order: the used ones (at most MAX_USED), those of its
    matched neighbours (`near`) not among them, then the other float-register file of its own profile and of each of
    those. Never its own profile, never one twice. `level` (neighbour_levels.finding) goes first: the function's own
    flags at the level most of its nearest matched neighbours share. `lead` (comparison_leads.lead) comes next,
    whether or not it is among the most used: the profile the compiler comparison scored the function's C best under.
    `library` (library_profiles): what the SDK library was built with, for a library function, before the used ones.
    `debug` (debug_pairs.debug_flags): the function's own flags with `-g`, next after `level`."""
    seen, out = {key(own)}, []
    words = words_of(bytes(code or b""), big_endian) if arch == "mips" else []

    def add(profile, why):
        # a pair under an instruction set the target refutes is judged under the one it shows instead
        flags = opt_levels.ido_refuted_isa(own["flags"], profile["toolchain"], profile["flags"], words) or profile["flags"]
        profile = {**profile, "flags": list(flags)}
        if key(profile) not in seen:
            seen.add(key(profile))
            out.append({"toolchain": profile["toolchain"], "flags": profile["flags"], "why": why})
    if level is not None:
        add(level["profile"], f"{level['count']} of its {level['of']} nearest matched neighbours use {level['level']}")
    if debug is not None:
        add({"toolchain": own["toolchain"], "flags": debug}, "its own flags with -g, which old GCC's assembler heeds")
    for profile in library:
        add(profile, profile["why"])
    if lead is not None and _ready(lead["profile"]["toolchain"]):
        add(lead["profile"], f"the compiler comparison scored its C {lead['best']:.1f}% under it, {lead['before']:.1f}% "
                             "under its own settings")
    chosen = used[:MAX_USED]
    for profile in chosen:
        add(profile, f"{profile['matched']} matched functions of this project use it")
    for profile in near:
        add(profile, "a matched function beside it uses it")
    chosen = [*chosen, *(p for p in near if p not in chosen)]
    for base in [own, *chosen]:
        if (flags := _fp_variant(arch, base, code, big_endian)) is not None and _ready(base["toolchain"]):
            add({"toolchain": base["toolchain"], "flags": flags}, "the target's float registers point to the other register file")
    return out


def _digest(text) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()


def marker(fn, profiles, kept=None) -> str:
    """What a finished pass over this function was made from: its target, its draft's inputs and text, its saved C,
    the attempt kept under another profile, and the profiles."""
    row = dict(fn)
    inputs = (profile_attempts._target(fn), row.get("seed_key"), _digest(row.get("seed")), _digest(row.get("best_source")),
              sorted(key(p) for p in profiles))
    if kept:
        inputs += (kept["toolchain"], tuple(kept["flags"]), kept["score"], _digest(kept["source"]))
        if kept["score"] is not None and kept["score"] <= neighbour_levels.CLOSE_SCORE:
            # (passes finished before close attempts had their larger allowance are worth one more look; no others are)
            inputs += (neighbour_levels.CLOSE_BUDGET,)
    return SIGNATURE + hashlib.sha256(repr(inputs).encode()).hexdigest()


def finished(net, proj, fn, profiles, kept=None) -> bool:
    return net.project_store(proj["id"]).one("SELECT 1 FROM reuse_trials WHERE function_id=? AND signature=?",
                                             fn["id"], marker(fn, profiles, kept)) is not None


def _record(net, proj, fn, profiles, outcome, best, kept=None) -> None:
    with net.project_store(proj["id"]).tx() as db:
        db.execute("INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,?,?,?)",
                   (fn["id"], marker(fn, profiles, kept), outcome, "drafts under other profiles", json.dumps({"best": best})))


def texts(net, proj, fn) -> list[tuple[str, str]]:
    """[(which, C)]: the stored draft, a fresh draft, the saved best; each text once, in that order."""
    from . import match_brief
    from .function_names import canonical_source
    found, seen = [], set()

    def add(which, text):
        if text and text.strip() and text.strip() not in seen:
            seen.add(text.strip())
            found.append((which, canonical_source(fn, text)))
    add("stored draft", fn["seed"])
    try:
        add("fresh draft", match_brief.draft(net, proj, fn))
    except Exception:  # noqa: BLE001 - a draft that can't be made fresh leaves the stored one and the saved C
        log.info("drafts under other profiles: no fresh draft of %s", fn["name"], exc_info=True)
    add("saved C", fn["best_source"])
    return found


def exact_kept(net, fn, own) -> dict | None:
    """The function's kept attempt under another profile (profile_attempts.py) when it was exact there: {score,
    toolchain, flags, source}, else None. try_compiler, search_flags and compiler_experiments keep an exact pair
    without applying it, and an agent that never called `suggest` left it on the brief: a 503-instruction N64 text
    builder was exact under SN 2.8.1 with -fno-strength-reduce for its whole life as an open function at 470."""
    try:
        item = profile_attempts.kept(net, fn)
    except Exception:  # noqa: BLE001 - an optional stored lead: a store without the table has none
        return None
    if not item or item["score"] != 0 or not item["source"].strip() or key(item) == key(own) \
            or not _ready(item["toolchain"]):
        return None
    return item


class _Log:
    """What deep_permuter.Search asks of its log: lines go to the app's log, and the pass's Stop is checked."""

    def __init__(self, name, cancelled):
        self.name, self.cancelled = name, cancelled

    def __call__(self, text):
        log.info("drafts under other profiles: %s: %s", self.name, text)

    def progress(self, value):
        pass

    def check_cancel(self):
        if self.cancelled():
            raise deep_permuter.SearchLimit("Stopped")


def run_one(net, agent, proj, fn, used, cancelled=lambda: False) -> str:
    """One open function's pass: 'matched' (an exact pair applied), 'waiting' (an exact pair waits on the project page),
    'tried' (nothing exact), 'done' (finished before), 'busy' (another worker holds it), 'stopped' or 'skip'."""
    from ..network import NetworkError
    from ..project import compiler_for
    from .progress import ProgressMoved
    if fn["status"] != "open" or not supported(net, proj):
        return "skip"
    cfg = net.cfg(proj)
    own = compiler_for(cfg, fn["vram"], fn)
    if own.get("cmd") or not own.get("toolchain"):
        return "skip"
    own = deep_profiles._profile(own)
    arch = proj["arch"] if "arch" in proj.keys() else "mips"
    big = bool(proj["big_endian"]) if "big_endian" in proj.keys() else True
    # (a function far from matching, or already closer at its neighbours' level: judged and repaired at it, neighbour_levels)
    found = neighbour_levels.wanted(net, proj, cfg, fn, own)
    # (not far enough to be `wanted` yet: its plain drafts at the level are still judged, and the repairs begin when one
    # beats the function's best. Without that a function 2,000 off in 1,000 instructions got its -O1 draft kept as a
    # closer attempt and then nothing more, however many automatic attempts it had at the project's level.)
    probe_level = found or (None if neighbour_levels.near(fn) else neighbour_levels.finding(net, proj, cfg, fn, own))
    debug = debug_pairs.debug_flags(net, own)
    profiles = plan(arch, own, used, bytes(fn["target"] or b""), big, neighbour_profiles(net, proj, cfg, fn, used),
                    probe_level, comparison_leads.lead(net, proj, fn, own), library_profiles(net, proj, fn, own), debug)
    exact = exact_kept(net, fn, own)
    if exact is not None:  # (judged first, and its profile is part of the marker: a new exact attempt means a new pass)
        profiles = [{"toolchain": exact["toolchain"], "flags": list(exact["flags"]),
                     "why": "an earlier compile of this function was exact under it"},
                    *(p for p in profiles if key(p) != key(exact))]
    if not profiles:
        return "skip"
    prior = profile_attempts.kept(net, fn)  # (the closest attempt kept under another profile: repaired below)
    if finished(net, proj, fn, profiles, prior):
        return "done"
    if not net.permuter._hold(agent, fn, count_turn=False, seconds=HOLD_SECONDS):
        return "busy"
    best = level_best = draft_best = debug_best = None
    # (the target shows -g: the closest draft under it is repaired there, whatever another text scores)
    marked = bool(debug) and debug_pairs.wants_g(dict(fn).get("asm"))
    # (the target shows another instruction set than the function's own flags: its machine draft is repaired too)
    words = words_of(bytes(fn["target"] or b""), big) if arch == "mips" else []
    refuted = bool(opt_levels.ido_isa(own["toolchain"], own["flags"], words))
    # a kept attempt under a set the target refutes is only a text to judge under the profiles that fit
    stray = bool(prior and opt_levels.ido_refuted_isa(own["flags"], prior["toolchain"], prior["flags"], words))
    try:
        candidates = texts(net, proj, fn)
        if stray and prior["source"].strip() and prior["source"].strip() not in {text.strip() for _, text in candidates}:
            candidates.append(("kept attempt", prior["source"]))
        usable = None if stray else prior
        if not candidates:  # (a draft or saved C changes the marker, and then it is looked at again)
            _record(net, proj, fn, profiles, "nothing", None, prior)
            return "skip"
        repairs = neighbour_levels.CLOSE_BUDGET  # (the level's or the closer profile's: one of them, at its largest allowance)
        repairs *= 2 if refuted or marked else 1
        search = deep_permuter.Search(net, SEARCH_MINUTES, len(profiles) * len(candidates) + VERIFY + repairs + 1,
                                      _Log(fn["name"], cancelled), fn)
        search.phase = "drafts under other profiles"
        if exact is not None:
            profile = {"toolchain": exact["toolchain"], "flags": list(exact["flags"])}
            if deep_profiles.probe(search, agent, proj, fn, exact["source"], profile, scored=True,
                                   review_variants=False) == 0:
                _record(net, proj, fn, profiles, "matched", {**profile, "score": 0, "text": "kept attempt"}, prior)
                return "matched"
        from . import native_draft_judge
        with native_draft_judge.profile_session(net, proj, fn):
            native_draft_judge.prefetch_profiles(net, proj, fn, profiles, [text for _, text in candidates])
            for profile in profiles:
                for which, text in candidates:
                    score = deep_profiles.probe(search, agent, proj, fn, text, profile, scored=True, review_variants=False)
                    if score == 0:
                        if probe_level and key(profile) == key(probe_level["profile"]):
                            neighbour_levels.remember(net, proj, fn, probe_level, 0, which)
                        _record(net, proj, fn, profiles, "matched", {**profile, "score": 0, "text": which}, prior)
                        return "matched"
                    if score is not None and (best is None or score < best["score"]):
                        best = {**profile, "score": score, "text": which, "source": text}
                    if (which.endswith("draft") and score is not None
                            and (draft_best is None or score < draft_best["score"])):
                        draft_best = {**profile, "score": score, "text": which, "source": text}
                    if (marked and which.endswith("draft") and score is not None
                            and key(profile) == key({"toolchain": own["toolchain"], "flags": debug})
                            and (debug_best is None or score < debug_best["score"])):
                        debug_best = {**profile, "score": score, "text": which, "source": text}
                    if (probe_level and score is not None and key(profile) == key(probe_level["profile"])
                            and (level_best is None or score < level_best["score"])):
                        level_best = {**profile, "score": score, "text": which, "source": text}
            if (probe_level and usable and key(usable) == key(probe_level["profile"]) and usable["source"].strip()
                    and (level_best is None or usable["score"] < level_best["score"])):
                level_best = {**probe_level["profile"], "score": usable["score"], "text": "kept attempt",
                              "source": usable["source"]}
            beats = level_best is not None and (fn["best_score"] is None or level_best["score"] < fn["best_score"])
            closest = best
            if usable and usable["source"].strip() and (closest is None or usable["score"] < closest["score"]):
                closest = {"toolchain": usable["toolchain"], "flags": list(usable["flags"]), "score": usable["score"],
                           "text": "kept attempt", "source": usable["source"]}
            repaired = None  # the text a repair below started from
            if level_best is not None and (found or beats):  # (the closest draft at the neighbours' level, repaired under it)
                found = probe_level
                level = found["profile"]
                repaired = level_best["source"]
                score, text = neighbour_levels.repair(
                    search, agent, proj, fn, level, level_best["source"], level_best["score"],
                    lambda child: deep_profiles.probe(search, agent, proj, fn, child, level, scored=True,
                                                      review_variants=False))
                if text != level_best["source"]:
                    level_best = {**level_best, "score": score, "text": "repaired " + level_best["text"], "source": text}
                    if score is not None and (best is None or score < best["score"]):
                        best = level_best
                neighbour_levels.remember(net, proj, fn, found, score, level_best["text"])
                if score == 0:
                    _record(net, proj, fn, profiles, "matched", {**level, "score": 0, "text": level_best["text"]}, prior)
                    return "matched"
            elif closest is not None and closest["score"] and (fn["best_score"] is None
                                                                or closest["score"] < fn["best_score"]):
                # (closer under another profile than under its own: repaired under that profile, as a level's draft is)
                other = {"toolchain": closest["toolchain"], "flags": list(closest["flags"])}
                repaired = closest["source"]
                score, text = neighbour_levels.repair(
                    search, agent, proj, fn, other, closest["source"], closest["score"],
                    lambda child: deep_profiles.probe(search, agent, proj, fn, child, other, scored=True,
                                                      review_variants=False))
                if score == 0:
                    _record(net, proj, fn, profiles, "matched", {**other, "score": 0, "text": "repaired " + closest["text"]},
                            prior)
                    return "matched"
                if text != closest["source"] and score is not None and (best is None or score < best["score"]):
                    best = {**other, "score": score, "text": "repaired " + closest["text"], "source": text}
            # a draft far behind the closest text can still be the one a rewrite finishes: under the set the target
            # shows, or with -g where it shows that
            also = draft_best if refuted and draft_best is not None else debug_best
            if also is not None and also["source"] != repaired:
                shown = {"toolchain": also["toolchain"], "flags": list(also["flags"])}
                score, text = neighbour_levels.repair(
                    search, agent, proj, fn, shown, also["source"], also["score"],
                    lambda child: deep_profiles.probe(search, agent, proj, fn, child, shown, scored=True,
                                                      review_variants=False))
                if score == 0:
                    _record(net, proj, fn, profiles, "matched",
                            {**shown, "score": 0, "text": "repaired " + also["text"]}, prior)
                    return "matched"
                if score is not None and (best is None or score < best["score"]):
                    best = {**shown, "score": score, "text": "repaired " + also["text"], "source": text}
    except deep_permuter.SearchLimit as error:
        if str(error).startswith(WAITING):  # (the exact pair is on the project page: judging on would only repeat it)
            _record(net, proj, fn, profiles, "waiting", None, prior)
            return "waiting"
        if cancelled():
            return "stopped"
        log.info("drafts under other profiles: %s: %s", fn["name"], error)
        return "skip"  # (the time ran out: not finished, a later pass judges the rest from the cache)
    except (NetworkError, ProgressMoved) as error:  # it changed meanwhile: its next pass sees the new one
        log.info("drafts under other profiles: %s: %s", fn["name"], error)
        return "skip"
    finally:
        net.permuter._let_go(agent, fn)
    if best is not None:
        profile_attempts.keep(net, proj, fn, best["toolchain"], best["flags"], best["score"], best["source"])
    if level_best is not None and level_best is not best:  # (kept when closer than the attempt kept before)
        profile_attempts.keep(net, proj, fn, level_best["toolchain"], level_best["flags"], level_best["score"],
                              level_best["source"])
    _record(net, proj, fn, profiles, "tried", best and {k: best[k] for k in ("toolchain", "flags", "score", "text")},
            profile_attempts.kept(net, fn))
    return "tried"


def look(net, proj) -> tuple:
    """What a pass over the whole project depends on beyond each function's own inputs: the profiles in use."""
    return tuple(key(p) for p in used_profiles(net, proj))


def open_functions(net, proj) -> list[int]:
    """The open functions a pass looks at: those the compiler comparison has a lead for first, the largest gain first
    (comparison_leads.py: two functions at a time, smallest first, reached a handful of a game's 2,000 while hundreds
    had a profile ten points better waiting), then the rest smallest first; those under a boundary review are left
    alone."""
    from .boundary_repairs import blocked
    held = blocked(net, proj)
    rows = net.project_store(proj["id"]).all("SELECT id FROM functions WHERE project_id=? AND status='open' "
                                             "ORDER BY n_insns, vram", proj["id"])
    todo = [r["id"] for r in rows if r["id"] not in held]
    gains = comparison_leads.gains(net, proj)
    led = sorted((f for f in todo if f in gains), key=lambda f: -gains[f])  # (stable: equal gains stay smallest first)
    return led + [f for f in todo if f not in gains]


def active(net, slug) -> bool:
    return project_activity.active(net, slug)
