"""The optimisation level a function's nearest matched neighbours share, when it isn't the function's own: a fresh draft
judged at that level, repaired under it, and a line in the brief that says so.

An N64 racing game built with KMC GCC 2.7.2 at `-O2` by default had eleven large open functions scoring 40,000 to
775,000, each built at the project's `-O2` while 11 or 12 of its 12 nearest matched functions had per-function
profiles at `-O1`. Each matched only after an agent noticed the neighbours' level, drafted plain C again (m2c and the
draft repairs) at `-O1` instead of reusing the `-O2` source (which scored worse at `-O1`), iterated under `-O1`, and
applied the profile to that function alone through an exact trial and `suggest`. Nothing did the first two steps by
itself: the permuter and the repair families never vary flags, and drafts under other profiles (profile_drafts.py)
judged the drafts once, under the profiles of the two neighbours on each side, with no repair under them.

What this adds, inside the drafter's pass of drafts under other profiles (one bounded, durable pass per function on
its low-priority worker group, "Drafts under other profiles" in Background work, while the project is worked on):
- `finding`: of the NEAREST matched functions by place (ROM offset, else address) built with the function's own
  toolchain, at least MIN_AGREE and a share of MAJORITY agree on one level that isn't the function's. The levels are
  the compiler family's (opt_levels.levels, from the flag search's table per family), so a compiler without levels
  never gets a finding and no console is named here.
- the function's own flags with that level put in place of its own (`profile`; for IDO also with the instruction set
  the target's code shows, `_shown_isa`) are judged first, for the stored
  draft, a fresh m2c draft and the saved C, when the function is far from matching for its size (`far`) or a draft
  judged at that level already beats its best (`wanted`), never when it is near-exact (`near`); a neighbour matched
  under the project's default with no profile of its own counts for neither level (`neutral`);
- the closest of those is then repaired under that level (draft_repairs.variants, REPAIR_ROUNDS rounds, at most
  REPAIR_BUDGET compiles; CLOSE_ROUNDS and CLOSE_BUDGET when it scores at most CLOSE_SCORE), each child judged through
  deep_profiles.probe: an exact one is rechecked and applied for this function only through `suggest` and the
  project's own rule for automatic compiler changes, never a range, never a default. The closest that isn't exact is
  kept as the function's closest attempt under another profile (profile_attempts.py), and its score recorded
  (`remember`) for the brief's line (`brief_lines`).

ROM mode only, like the drafts under other profiles it runs in: a project-mode build gives each source file its
compiler and flags (ROADMAP.md, "Neighbour-level drafts in project mode").
"""
from __future__ import annotations

import hashlib
import json
import logging

from . import opt_levels

log = logging.getLogger("decompdecomp")

NEAREST = 12  # matched functions nearest by place whose levels are counted
MIN_AGREE = 6  # at least this many of them share the level...
MAJORITY = 2 / 3  # ...and at least this share of those built with the function's toolchain
FAR_PER_INSN = 5  # a best score of at least this per instruction (or none) is far from matching: worth a draft elsewhere
FAR_SCORE = 5000  # the same without an instruction count
NEAR_SCORE = 100  # a best score at most this (one instruction's worth) is near-exact: never redrafted elsewhere
REPAIR_ROUNDS = 3  # rounds of draft repairs on the closest text under the neighbours' level
REPAIR_BUDGET = 32  # compiles those rounds may spend on one function in one pass
# A text this close under the other profile is a few edits from exact, and the edits sit deep in the proposals: a
# 45-instruction N64 string drawer kept at 125 under SN GCC 2.7.2 needed the 41st child, then the 56th (65, 60, 45), and
# 32 compiles never reached the first, so every later pass skipped it. It gets more, spent a batch at a time.
CLOSE_SCORE = 200
CLOSE_ROUNDS = 6
CLOSE_BUDGET = 400
SIGNATURE = "neighbour-level-v1:"


def _flags(flags) -> list[str]:
    return flags.split() if isinstance(flags, str) else list(flags or [])


def level(flags) -> str | None:
    """The level the flags name (the last one counts, as for the compiler), without CodeWarrior's `,p` suffix."""
    found = next((f for f in reversed(_flags(flags)) if opt_levels.LEVEL.fullmatch(f)), None)
    return found.split(",")[0] if found else None


def with_level(flags, new: str) -> list[str]:
    """`flags` with `new` in place of their level (added when they name none), every other flag kept."""
    flags = _flags(flags)
    current = next((f for f in reversed(flags) if opt_levels.LEVEL.fullmatch(f)), None)
    if current is None:
        return [*flags, new]
    suffix = opt_levels.LEVEL.fullmatch(current)[1] or ""
    return [new + suffix if opt_levels.LEVEL.fullmatch(f) else f for f in flags]


def near(fn) -> bool:
    """Exact or nearly so: a function the neighbours' level is never tried for, whatever else says so."""
    score = dict(fn).get("best_score")
    return score is not None and score <= NEAR_SCORE


def far(fn) -> bool:
    """Far from matching for its size. A fixed 5,000 stopped counting a function as far once the drafter saved a
    1,726 draft at the project's level, so it was never drafted at its neighbours' level, where it reached 370:
    the bar is FAR_PER_INSN per instruction (a register-allocation difference in each), FAR_SCORE without a count."""
    row = dict(fn)
    score, insns = row.get("best_score"), row.get("n_insns")
    if row.get("status") != "open" or near(fn):
        return False
    return score is None or score >= (FAR_PER_INSN * insns if insns else FAR_SCORE)


def wanted(net, proj, cfg, fn, own=None) -> dict | None:
    """The finding, when the function is worth a draft at the neighbours' level: far from matching, or a draft judged
    there already beats its best (then the repairs go on at that level). Never for a near-exact function."""
    if dict(fn).get("status") != "open" or near(fn):
        return None
    found = finding(net, proj, cfg, fn, own)
    if found is None or far(fn):
        return found
    seen = recalled(net, proj, fn, found)
    best = dict(fn).get("best_score")
    return found if seen and seen.get("score") is not None and best is not None and seen["score"] < best else None


def nearest(net, proj, fn, n=NEAREST) -> list:
    """The n matched functions nearest to `fn` by place in the ROM (which overlays don't share), else by address."""
    row = dict(fn)
    column = "rom_offset" if row.get("rom_offset") is not None else "vram"
    if row.get(column) is None:
        return []
    found = []
    for side, order in (("<", "DESC"), (">", "ASC")):
        found += net.project_store(proj["id"]).all(
            "SELECT id,name,vram,rom_offset,meta FROM functions WHERE project_id=? AND status='matched' "
            f"AND {column}{side}? ORDER BY {column} {order} LIMIT ?", proj["id"], row[column], n)
    return sorted(found, key=lambda other: abs(dict(other)[column] - row[column]))[:n]


def decide(own: dict, theirs: list[dict]) -> dict | None:
    """The finding from the function's own profile and its neighbours' ({toolchain, flags, neutral} each), or None:
    {level, count, of, profile}. A `neutral` neighbour counts for no level (`finding`)."""
    levels = opt_levels.levels(own["toolchain"])
    mine = level(own["flags"])
    counts: dict[str, int] = {}
    of = 0
    for other in theirs:
        if other.get("cmd") or other.get("toolchain") != own["toolchain"] or other.get("neutral"):
            continue
        of += 1
        if (found := level(other.get("flags"))) is not None:
            counts[found] = counts.get(found, 0) + 1
    if not counts or not levels:
        return None
    best, count = max(counts.items(), key=lambda item: (item[1], item[0]))
    if best == mine or best not in levels or count < MIN_AGREE or count < MAJORITY * of:
        return None
    return {"level": best, "count": count, "of": of,
            "profile": {"toolchain": own["toolchain"], "flags": with_level(own["flags"], best)}}


def finding(net, proj, cfg, fn, own=None) -> dict | None:
    """The level a clear majority of the function's nearest matched neighbours share, when it isn't its own."""
    from ..project import compiler_for
    own = own or compiler_for(cfg, fn["vram"], fn)
    if not own.get("toolchain") or own.get("cmd"):
        return None
    theirs = [{**compiler_for(cfg, other["vram"], other), "neutral": neutral(cfg, other)}
              for other in nearest(net, proj, fn)]
    found = decide({"toolchain": own["toolchain"], "flags": _flags(own.get("flags"))}, theirs)
    if found:
        found["profile"]["flags"] = _shown_isa(proj, fn, found["profile"])
    return found


def _shown_isa(proj, fn, profile) -> list[str]:
    """The profile's flags with the instruction set the target's code shows (opt_levels.ido_isa). An N64 matrix builder
    with an `ldc1` was drafted and advised at its neighbours' -O2 under its own `-mips1`, where no C is exact; it
    matched under `-O2 -mips2`."""
    from ..arch.mips_profile_evidence import words_of
    words = words_of(bytes(dict(fn).get("target") or b""), bool(dict(proj).get("big_endian", True)))
    return opt_levels.ido_isa(profile["toolchain"], profile["flags"], words) or profile["flags"]


def neutral(cfg, other) -> bool:
    """A neighbour matched under the project's default with no profile of its own (nor a range): it was compiled
    there first, and code that comes out the same at either level matches there too, so it says nothing about which
    level its part of the game was built at. In a demo N64 game four such functions pulled 8 of 12 at -O1 down to 7
    of 11, under the bar. A per-function profile or a range is someone's finding, and counts."""
    from ..project import compiler_for
    default = cfg.get("compiler")
    return default is not None and compiler_for(cfg, other["vram"], other) == default == compiler_for(cfg, other["vram"])


def _signature(fn, profile) -> str:
    from .profile_attempts import _target
    return SIGNATURE + hashlib.sha256(repr((_target(fn), profile["toolchain"], tuple(profile["flags"]))).encode()).hexdigest()


def remember(net, proj, fn, found, score, which) -> None:
    """The closest score a draft at the neighbours' level reached, for the brief (a reuse_trials record: no setting)."""
    with net.project_store(proj["id"]).tx() as db:
        db.execute("INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,?,?,?)",
                   (fn["id"], _signature(fn, found["profile"]), "exact" if score == 0 else "tried",
                    "draft at the neighbours' level",
                    json.dumps({"score": score, "text": which, "level": found["level"], "count": found["count"],
                                "of": found["of"]})))


def recalled(net, proj, fn, found) -> dict | None:
    row = net.project_store(proj["id"]).one("SELECT feedback FROM reuse_trials WHERE function_id=? AND signature=?",
                                            fn["id"], _signature(fn, found["profile"]))
    try:
        return json.loads(row["feedback"]) if row else None
    except (TypeError, ValueError):
        return None


def allowance(score) -> tuple[int, int]:
    """(rounds, compiles) the repairs of a text that scores `score` under the other profile may spend."""
    return (CLOSE_ROUNDS, CLOSE_BUDGET) if score is not None and score <= CLOSE_SCORE else (REPAIR_ROUNDS, REPAIR_BUDGET)


def repair(search, agent, proj, fn, profile, parent, score, judge) -> tuple[int | None, str]:
    """Draft repairs on `parent` under `profile`, round after round while a child scores better, within the
    `allowance` of its score: (best score, its C). `judge(text)` is deep_profiles.probe's verdict (0 exact; an exact
    child stops). A round judges its children REPAIR_BUDGET at a time and goes on from the first batch with a better
    one, so a close text spends its larger allowance only while nothing improves."""
    from . import draft_repairs, repair_asm
    try:
        header = search.net._context(proj["id"], fn["unit"])["header"]
    except Exception:  # noqa: BLE001 - the repairs read the header when there is one
        header = ""
    arch = proj["arch"] if "arch" in proj.keys() else "mips"
    spent = 0
    rounds, budget = allowance(score)
    for _ in range(rounds):
        left = budget - spent
        if left <= 0:
            break
        try:
            asm = fn["asm"] if "asm" in fn.keys() else ""
            children = draft_repairs.variants(parent, fn["name"], arch, repair_asm.current(search.net, proj, asm, parent),
                                              flags=profile["flags"], header=header, limit=left)
        except Exception:  # noqa: BLE001 - a repair family that fails leaves the draft as it was
            log.info("neighbour level: no repairs of %s", fn["name"], exc_info=True)
            break
        from . import native_draft_judge
        children = children[:left]
        better = None
        for start in range(0, len(children), REPAIR_BUDGET):
            batch = children[start:start + REPAIR_BUDGET]
            native_draft_judge.prefetch_profiles(search.net, proj, fn, [profile], batch)
            for child in batch:
                spent += 1
                verdict = judge(child)
                if verdict == 0:
                    return 0, child
                if verdict is not None and (score is None or verdict < score) and (better is None or verdict < better[0]):
                    better = (verdict, child)
            if better is not None:
                break
        if better is None:
            break
        score, parent = better
    return score, parent


def _seen(net, proj, fn) -> tuple[dict | None, dict | None]:
    """(the finding, what a draft at its level scored) for an open function, or (None, None)."""
    try:
        from .profile_detection import supported
        if fn["status"] != "open" or not supported(net, proj):
            return None, None
        found = finding(net, proj, net.cfg(proj), fn)
        return (found, recalled(net, proj, fn, found)) if found else (None, None)
    except Exception:  # noqa: BLE001 - a hint is never worth failing the brief
        log.info("neighbour level brief of %s", fn["name"], exc_info=True)
        return None, None


def hint(net, proj, fn) -> str:
    """get_function's summary line: the neighbours' level and its score, the brief having the rest."""
    found, seen = _seen(net, proj, fn)
    if found is None:
        return ""
    scored = f"a draft there scores {seen['score']}" if seen else "no draft judged there yet"
    return (f"{found['count']} of its {found['of']} nearest matched neighbours use {found['level']}, not its own level "
            f"({scored}): get_function(section=\"brief\") says how to try it.")


def brief_lines(net, proj, fn) -> list[str]:
    """The brief's lines: the neighbours' level and, once judged, what a draft at it scores."""
    found, seen = _seen(net, proj, fn)
    if found is None:
        return []
    level_, flags = found["level"], " ".join(found["profile"]["flags"])
    scored = (f"a draft at {level_} scores {seen['score']} (best under the function's own profile: "
              f"{fn['best_score'] if fn['best_score'] is not None else 'none saved'})" if seen
              else f"no draft has been judged at {level_} yet")
    return ["", f"### Neighbours use {level_}",
            f"{found['count']} of its {found['of']} nearest matched neighbours built with {found['profile']['toolchain']} "
            f"use {level_}, not this function's level; {scored}. Start from a fresh draft at {level_} (C tuned for "
            f"the other level often scores worse there): try_compiler(function=\"{fn['name']}\", "
            f"compiler=\"{found['profile']['toolchain']}\", flags=\"{flags}\", source=<C>), and when it is exact, "
            f"suggest(function=\"{fn['name']}\", compiler=\"{found['profile']['toolchain']}\", flags=\"{flags}\", "
            "source=<that C>, text=<why>) saves the profile for this function only."]
