"""The compiler comparison's best profile for a function far from matching, as a lead for the drafter's pass of drafts
under other profiles: which functions it looks at first, and which profile it judges and repairs them under first.

The comparison (engine/compilers.py, `compiler_tests`) scores each open function's C under every profile its project
uses and keeps the best. It applies nothing on an inexact score, rightly: a draft follows whatever settings its shape
suits (unverified_profiles.py). But the result was then read by nobody. Over 60 N64 projects, 33,000 open functions
scored under 80% with their own settings; 21,000 of them scored better under another profile their project already
uses, 11,000 by ten points or more, and 38 had that profile. The pass that could act on it (profile_drafts.py: judge
the drafts under another profile, repair the closest there, keep it for the briefs) went through the open functions
smallest first under the four most used profiles, two at a time behind the agents' compiles: in four games of 1,300
to 2,700 open functions it had reached 1, 5, 8 and 12 of them.

How good the lead is, measured on functions that matched after a comparison of C that was not exact (no compiler
ranges, so the profile each matched with is known): for C under 80% that gained at least 25 points, the comparison's
best was the profile the function matched with in 232 of 328 and the project's default was right in 14; for a gain of
10 to 25 points, 128 of 253 and 23. Below ten points it is close to a coin toss (the 302 wrongly applied settings that
unverified_profiles.py undoes had a median gain of 2.9). So a lead needs FAR_BEFORE and MIN_GAIN, and stays a lead:
it orders the pass and is judged first, and everything it finds still goes through deep_profiles.probe, which applies
only an exact pair, for that function only.

ROM projects, as the pass itself (profile_drafts.supported). Nothing here changes a compiler setting, a score or a
saved best.
"""
from __future__ import annotations

import json
import logging

log = logging.getLogger("decompdecomp")

FAR_BEFORE = 80.0  # the C compared scored under this percentage with the function's own settings: far from matching
MIN_GAIN = 10.0  # ...and at least this many points better under the lead


def _key(profile) -> tuple:
    flags = profile["flags"]
    return profile["toolchain"], tuple(flags.split() if isinstance(flags, str) else flags)


def read(result) -> dict | None:
    """A comparison's stored result as a lead: {profile, before, best, gain}, or None when it gives none."""
    try:
        found = json.loads(result) if isinstance(result, str) else result
        if not isinstance(found, dict) or not found.get("improved") or found.get("exact_matches"):
            return None  # (an exact profile is applied or waits on the project page: not a lead)
        before, best, profile = found.get("before"), found.get("best"), found.get("profile")
        if before is None or best is None or not profile or before >= FAR_BEFORE or best - before < MIN_GAIN:
            return None
        toolchain, flags = profile
        return {"profile": {"toolchain": toolchain, "flags": list(flags)}, "before": float(before), "best": float(best),
                "gain": float(best) - float(before)}
    except (TypeError, ValueError, KeyError):
        return None


def lead(net, proj, fn, own) -> dict | None:
    """The lead for one open function, never its own profile."""
    try:
        row = net.project_store(proj["id"]).one("SELECT result FROM compiler_tests WHERE function_id=?", fn["id"])
        found = read(row["result"]) if row else None
    except Exception:  # noqa: BLE001 - a lead only orders the pass: without it the pass goes on as before
        log.info("comparison leads: %s", fn["name"], exc_info=True)
        return None
    return found if found is not None and _key(found["profile"]) != _key(own) else None


def gains(net, proj) -> dict[int, float]:
    """{function id: gain} for the project's open functions that have a lead."""
    try:
        rows = net.project_store(proj["id"]).all(
            "SELECT t.function_id,t.result FROM compiler_tests t JOIN functions f ON f.id=t.function_id "
            "WHERE f.project_id=? AND f.status='open'", proj["id"])
    except Exception:  # noqa: BLE001 - as `lead`
        log.info("comparison leads: project %s", proj["id"], exc_info=True)
        return {}
    found = {}
    for row in rows:
        if (one := read(row["result"])) is not None:
            found[row["function_id"]] = one["gain"]
    return found
