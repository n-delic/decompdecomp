#!/usr/bin/env python3
"""What each repair family has earned, from a data home's measured trials (read only): the numbers the repair library
(RetroReversing/decomp-repair) needs to decide which families to keep, merge or retire.

The library had 3,282 modules in December 2026 and nothing in it said which of them had ever produced a match; the app
has counted every uncached compiler trial per family all along (`repair_policy`, app/adaptive_repairs.py) and only used
the counts to order its own queues. This writes them out, one row per family, with no game data: family names,
processors and counts. A setup (a compiler with its flags) is only counted, never named, and nothing here says which
project or function a trial came from. The database is opened with `?mode=ro`, so it is safe beside a running app; what
a running search has counted and not yet written (a few seconds of trials) is not in it.

    repair_family_outcomes.py [--home DIR] [--output FILE] [--tsv] [--min-attempted N] [--verdict NAME]

Per family:
- attempted, improved, matched, failed (trials whose candidate didn't compile), elapsed_ms: its own trials;
- setups: how many compiler setups tried it; processors and kinds: the same counts per processor and per kind of
  mismatch the trial was aimed at (`control`, `stack`, ...; `unclassified` where none was named);
- combined: trials of combinations (`a+b`) it was part of, kept apart from its own: a pair's miss says little
  against either repair, a pair's match is still a match it took part in;
- verdict: `matched` (a verified match, alone or in a combination), `improved` (a better score, never a match),
  `sparse` (no win yet, under MIN_TRIALS trials: too few to judge), `never_improved` (MIN_TRIALS or more, no win).
A family the library has and this report lacks was never tried on this home: compare against the library's registry.
These are counts of trials, not proof: `never_improved` on one home's games is a reason to look, not a verdict.
"""
import argparse
import datetime
import json
import os
import sqlite3
import sys
import tomllib
from pathlib import Path

MIN_TRIALS = 32  # adaptive_repairs.MIN_TRIALS: what the app itself takes as enough trials to weigh a family
COUNTS = ("attempted", "improved", "matched", "failed", "elapsed_ms")
SHORT = COUNTS[:3]  # per processor, per kind and for combinations
VERDICTS = ("matched", "improved", "sparse", "never_improved")
FORMAT = 1
PIN = Path(__file__).resolve().parents[1] / "src" / "decompnet" / "repair_library.toml"


def _ro(path):
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    return db


def _has(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _blank(family):
    return {"family": family, **dict.fromkeys(COUNTS, 0), "setups": set(), "processors": {}, "kinds": {},
            "combined": dict.fromkeys(SHORT, 0)}


def _add(table, key, row):
    counts = table.setdefault(key, dict.fromkeys(SHORT, 0))
    for column in SHORT:
        counts[column] += row[column]


def verdict(row):
    if row["matched"] or row["combined"]["matched"]:
        return "matched"
    if row["improved"] or row["combined"]["improved"]:
        return "improved"
    return "sparse" if row["attempted"] + row["combined"]["attempted"] < MIN_TRIALS else "never_improved"


def families(db):
    """One row per family from `repair_policy`, most trials first. A `kind@shape` key counts a trial its plain kind
    already has (adaptive_repairs.record's second key), so those rows are left out."""
    if not _has(db, "repair_policy"):
        return []
    processors = {}
    if _has(db, "repair_policy_setups"):
        processors = {row["profile"]: row["processor"] for row in db.execute("SELECT * FROM repair_policy_setups")}
    rows = {}
    for row in db.execute("SELECT * FROM repair_policy WHERE focus NOT LIKE '%@%'"):
        name = row["family"]
        if "+" in name:
            for part in set(name.split("+")):
                if part:
                    combined = rows.setdefault(part, _blank(part))["combined"]
                    for column in SHORT:
                        combined[column] += row[column]
            continue
        family = rows.setdefault(name, _blank(name))
        for column in COUNTS:
            family[column] += row[column]
        family["setups"].add(row["profile"])
        _add(family["processors"], processors.get(row["profile"]) or "unknown", row)
        _add(family["kinds"], row["focus"] or "unclassified", row)
    result = []
    for family in rows.values():
        family["setups"] = len(family["setups"])
        family["verdict"] = verdict(family)
        result.append(family)
    result.sort(key=lambda family: (-family["attempted"], -family["combined"]["attempted"], family["family"]))
    return result


def sources(db):
    """Where the trials came from and when collection of each began (`repair_policy_coverage`): cohorts with different
    windows, so their rates don't compare directly."""
    if not _has(db, "repair_policy_coverage"):
        return []
    return [{"origin": row["origin"], "first": _day(row["first_at"]), "last": _day(row["last_at"]),
             **{column: row[column] for column in SHORT}}
            for row in db.execute("SELECT * FROM repair_policy_coverage ORDER BY origin")]


def _day(stamp):
    return datetime.datetime.fromtimestamp(stamp, datetime.timezone.utc).date().isoformat()


def library():
    """The library release this checkout pins, so a reader knows which families could have run lately."""
    try:
        source = tomllib.loads(PIN.read_text(encoding="utf-8"))["source"]
        return {"repository": source["repository"], "version": source["version"]}
    except (OSError, KeyError, ValueError):
        return None


def report(home, min_attempted=0, only=None):
    path = Path(home).expanduser() / ".decomp" / "decomp.db"
    if not path.exists():
        raise SystemExit(f"{path} does not exist: give the data home with --home (the folder that holds .decomp)")
    with _ro(path) as db:
        rows, cohorts = families(db), sources(db)
    counted = {name: sum(1 for row in rows if row["verdict"] == name) for name in VERDICTS}
    totals = {column: sum(row[column] for row in rows) for column in COUNTS}
    kept = [row for row in rows if row["attempted"] + row["combined"]["attempted"] >= min_attempted
            and (only is None or row["verdict"] == only)]
    return {"format": FORMAT, "generated": datetime.datetime.now(datetime.timezone.utc).date().isoformat(),
            "library": library(), "min_trials": MIN_TRIALS, "totals": {"families": len(rows), **totals, "verdicts": counted},
            "sources": cohorts, "families": kept}


def tsv(result):
    lines = ["\t".join(("family", "verdict", *COUNTS, "setups", *(f"combined_{column}" for column in SHORT)))]
    for row in result["families"]:
        lines.append("\t".join(str(item) for item in (
            row["family"], row["verdict"], *(row[column] for column in COUNTS), row["setups"],
            *(row["combined"][column] for column in SHORT))))
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--home", default=os.environ.get("DECOMP_HOME") or str(Path.home() / "Decomp-RetroReversing-dev"))
    ap.add_argument("--output", help="write here instead of standard output")
    ap.add_argument("--tsv", action="store_true", help="one line per family (no per-processor or per-kind counts)")
    ap.add_argument("--min-attempted", type=int, default=0, help="leave out families with fewer trials than this")
    ap.add_argument("--verdict", choices=VERDICTS, help="only the families with this verdict")
    a = ap.parse_args(argv)
    result = report(a.home, a.min_attempted, a.verdict)
    text = tsv(result) if a.tsv else json.dumps(result, indent=1) + "\n"
    if a.output:
        Path(a.output).write_text(text, encoding="utf-8")
        totals = result["totals"]
        print(f"{len(result['families'])} of {totals['families']} families written to {a.output} "
              f"({totals['attempted']} trials, {totals['matched']} matches; "
              + ", ".join(f"{count} {name}" for name, count in totals["verdicts"].items()) + ")", file=sys.stderr)
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
