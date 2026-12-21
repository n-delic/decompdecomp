"""Put back the function profiles (and private headers) that saved-progress imports dropped from matched functions.

Until #7531, an import applied the settings of a render that could be seconds to minutes old: a profile bundle approved
in between lost its function profile and its private header while the match stayed. In an N64 game 13 matches were
left that way, each exact only under the profile it matched with (one judged 2035 under the project default), so the
next recheck would have reopened them.

A profile is put back only when all of these hold: the function is matched; an applied function-only suggestion names
it with a toolchain and flags; the match's own exact record (match_bundle, `verified_matches`) was made with that same
toolchain and flags, for the same C; the function has no profile now and no compiler range covers it (the user's
setting since wins); its C is not exact under today's settings; and the judge finds it byte-exact under the recorded
profile and header now. A private header that is gone too comes back with it, from the same record. Nothing is marked
matched here and nothing reopens: a function that doesn't judge exact is left as it is and logged.

It runs by itself as a project's maintenance when the project is opened (project_activity.maintain), never as a scan
of idle projects. ROM projects only: a project-mode fork builds with its own build's compilers.
"""
from __future__ import annotations

import json
import logging
import time

from ..project import compiler_for, function_compiler_key

log = logging.getLogger("decompnet")


def _profile(entry) -> tuple:
    return entry.get("toolchain"), tuple(entry.get("flags") or [])


def _applied(cfg: dict) -> dict[str, dict]:
    """Applied function-only suggestions by function name (the newest one wins)."""
    out = {}
    for item in cfg.get("suggestions") or []:
        bundle = item.get("function_match")
        if item.get("status") == "applied" and isinstance(bundle, dict) and bundle.get("function") and item.get("toolchain"):
            out[bundle["function"]] = item
    return out


def _covered(cfg: dict, vram: int) -> bool:
    return any(int(r.get("start") or 0) <= vram < int(r.get("end") or 0) for r in cfg.get("compiler_ranges") or [])


def candidates(net, proj) -> list[tuple[dict, dict]]:
    """(function row, recorded evidence) for each matched function whose profile looks lost. Reads only: no compile."""
    from .. import match_bundle
    if not net.is_rom(proj) or net.fork_slug(proj["slug"]):
        return []
    cfg = json.loads(proj["config"])
    applied = _applied(cfg)
    if not applied:
        return []
    store = net.project_store(proj["id"])
    rows = store.all("SELECT * FROM functions WHERE project_id=? AND status='matched' AND rom_offset IS NOT NULL "
                     "AND name IN (SELECT value FROM json_each(?))", proj["id"], json.dumps(sorted(applied)))
    profiles = cfg.get("function_compilers") or {}
    found = []
    for fn in rows:
        fn = dict(fn)
        key = function_compiler_key(fn)
        want = _profile(applied[fn["name"]])
        if key is None or key in profiles or _covered(cfg, fn["vram"]):
            continue
        if _profile(compiler_for(cfg, fn["vram"], fn)) == want:
            continue
        evidence = match_bundle.status(net, fn)
        if (evidence is None or _profile(evidence.get("compiler") or {}) != want
                or (evidence.get("source") or "") != (fn["matched_source"] or "")):
            continue
        found.append((fn, evidence))
    return found


def restore(net, slug: str, log_line=lambda line: None) -> dict:
    """Judge each candidate and put its profile (and missing private header) back when it is exact under them."""
    check_cancel = getattr(log_line, "check_cancel", lambda: None)
    proj = net.project_row(slug)
    found = candidates(net, proj)
    restored, left = [], []
    for fn, evidence in found:
        check_cancel()
        cfg = json.loads(proj["config"])
        current = net._context(proj["id"], fn["unit"])
        exact_now, _, _ = net._saved_match_verdict(proj, current["header"] if current else "", fn, fn["matched_source"])
        if exact_now:
            continue  # nothing is lost: today's settings still build it
        settings = {"toolchain": evidence["compiler"]["toolchain"], "flags": list(evidence["compiler"].get("flags") or [])}
        key = function_compiler_key(fn)
        trial_cfg = {**cfg, "function_compilers": {**(cfg.get("function_compilers") or {}),
                                                   key: {"vram": fn["vram"], "function": fn["name"], **settings}}}
        trial = {**dict(proj), "config": json.dumps(trial_cfg)}
        exact, score, _ = net._saved_match_verdict(trial, evidence["header"], fn, fn["matched_source"])
        if not exact:
            left.append(fn["name"])
            line = (f"{fn['name']}: its matched C is not exact under the profile it matched with "
                    f"({settings['toolchain']} {' '.join(settings['flags'])}, score {score}); left as it is")
            log.warning("%s: %s", slug, line)
            log_line(line)
            continue
        store = net.project_store(proj["id"])
        with store.tx() as db:
            row = db.execute("SELECT config FROM projects WHERE id=?", (proj["id"],)).fetchone()
            latest = json.loads(row["config"])
            now = db.execute("SELECT * FROM functions WHERE id=?", (fn["id"],)).fetchone()
            # (re-read under the writer: a profile, range or new source set since wins)
            if (now is None or now["status"] != "matched" or now["matched_source"] != fn["matched_source"]
                    or key in (latest.get("function_compilers") or {}) or _covered(latest, fn["vram"])
                    or latest.get("compiler") != cfg.get("compiler")):
                continue
            latest.setdefault("function_compilers", {})[key] = {"vram": fn["vram"], "function": fn["name"], **settings}
            db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(latest), proj["id"]))
            unit = now["unit"] or ""
            from .saves import PRIVATE_HEADERS
            if (unit.startswith(PRIVATE_HEADERS) and evidence.get("header") is not None
                    and db.execute("SELECT 1 FROM context_versions WHERE project_id=? AND unit=?",
                                   (proj["id"], unit)).fetchone() is None):
                db.execute("INSERT INTO context_versions(project_id,version,header,created_at,unit,message) "
                           "VALUES(?,?,?,?,?,?)",
                           (proj["id"], net._next_version(db, proj["id"]), evidence["header"], time.time(), unit,
                            "restored from the match's exact record"))
            net._event(db, proj["id"], None, "compiler",
                       f"Restored the compiler profile {fn['name']} matched with ({settings['toolchain']} "
                       f"{' '.join(settings['flags'])}): judged exact again")
        restored.append(fn["name"])
        log_line(f"{fn['name']}: restored the compiler profile it matched with")
        proj = net.project_row(slug)
    if restored or left:
        log.info("%s: restored %d lost compiler profile(s); %d not exact under theirs", slug, len(restored), len(left))
    return {"restored": restored, "not_exact": left}
