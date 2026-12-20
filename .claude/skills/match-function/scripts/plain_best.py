#!/usr/bin/env python3
"""The saved best, the same C with its scaffolding stripped, and its clean rewrites, side by side with their scores.

A saved best that a search built is full of scaffolding (do { } while (0) fences, `if (x) { S } else { S }` guards, union
views of one register, identity inline functions, phantom locals); prove_chain cannot step from it, and agents spent
half an hour finding that out. setup.py runs this right after a claim, so the session starts with both: decomprepair
`scaffold_strip.plain` (every fence without its own break opened, then `strip`), judged by the isolated judge.

    plain_best.py --slug SLUG --function FUNC [--out-dir DIR] [SOURCE.c]

It also writes the levels of decomprepair `clean_rewrite` (m2c's gotos structured as loops, `if`s and `break`s, inline
helpers, `__repair_` views and literals written out, m2c's derefs spelled short): DIR/clean_rewrite_structure.c,
clean_rewrite_scaffold.c and clean_rewrite.c, each a faithful program, the start an agent's rewrite usually is.

It writes DIR/best.c and DIR/plain.c (when stripping changed anything) and prints one line each with the score. The
plain form usually scores worse (the fences are often what the score rests on: worse in 23 of 30 pre-match bests of an N64 game,
closer to the final match in 11): it is a second place to start a chain from, not a replacement. Read-only, no claim
needed. Run it with a session's python (it imports decompnet and decomprepair).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fast_judge  # noqa: E402

CLOSER = 0.7  # another level's score at most this share of the own one is told to the agent


def plain_form(source, name, header=""):
    """The stripped source, or None when the library's version has no `plain` or nothing changed."""
    try:
        from decomprepair import scaffold_strip
    except ImportError:
        return None
    plain = getattr(scaffold_strip, "plain", None)
    try:
        return plain(source, name, header) if plain else None
    except Exception as error:  # a rewrite's bug must not end a claim's summary
        print(f"note: scaffold_strip.plain failed ({error})", file=sys.stderr)
        return None


def clean_forms(source, name, header=""):
    """[(family, source)]: decomprepair `clean_rewrite`'s levels, or [] when the pin has none or nothing changed."""
    try:
        from decomprepair import clean_rewrite
    except ImportError:
        return []
    try:
        return clean_rewrite.levels(source, name, header)
    except Exception as error:  # a rewrite's bug must not end a claim's summary
        print(f"note: clean_rewrite failed ({error})", file=sys.stderr)
        return []


def report(source, name, score, header="", out_dir=None, write=print):
    """Score the best, its plain form and its clean rewrites; write them to `out_dir`; return {'best': score,
    'plain': score or None, family: score, ...}."""
    found = {"best": score(source)}
    plain = plain_form(source, name, header)
    if out_dir:
        Path(out_dir).mkdir(parents=True, exist_ok=True)
        (Path(out_dir) / "best.c").write_text(source)
    write(f"saved best   score {found['best']}" + (f"   -> {Path(out_dir) / 'best.c'}" if out_dir else ""))
    if plain is None:
        write("plain form   (no scaffolding to strip)")
    else:
        _plain(found, plain, score, out_dir, write)
    for family, text in clean_forms(source, name, header):
        found[family] = score(text)
        path = Path(out_dir) / f"{family}.c" if out_dir else None
        if path:
            path.write_text(text)
        shown = "did not compile" if found[family] is None else f"score {found[family]}"
        write(f"{family:<24} {shown}" + (f"   -> {path}" if path else ""))
    return found


def _plain(found, plain, score, out_dir, write):
    found["plain"] = score(plain)
    if out_dir:
        (Path(out_dir) / "plain.c").write_text(plain)
    shown = "did not compile" if found["plain"] is None else f"score {found['plain']}"
    write(f"plain form   {shown}" + (f"   -> {Path(out_dir) / 'plain.c'}" if out_dir else "")
          + "   (fences opened, scaffolding stripped: prove_chain can step from here when it can't from the best)")


def level_report(source, compiler, own, score, write=print):
    """Score the saved best at each other -O level of the function's compiler and say when one is clearly closer.

    A saved best is climbed under the function's own settings, so one that scores far lower at another level without
    having been written for it says the function was built at that level: state routines at 16165 and 17498 under
    -O2 scored 8451 and 9802 under -O1, and their plain C was exact there (the first or second compile). Returns
    {flags: score}. `compiler` is the judge's own request dict, changed per level and put back."""
    from decompnet.app import opt_levels
    mine, found = list(compiler["flags"]), {}
    try:
        for flags in opt_levels.variants(compiler["toolchain"], mine):
            compiler["flags"] = flags
            found[" ".join(flags)] = score(source)
    finally:
        compiler["flags"] = mine
    scored = {flags: value for flags, value in found.items() if value is not None}
    if not scored:
        return found
    # IDO's list has `-g`, which stands where the level did and is no -O flag: name a level by the flag it changed
    # (an IDO -O1 function's report raised StopIteration here instead of printing).
    level = {flags: next((f for f in flags.split() if opt_levels.LEVEL.fullmatch(f)), None)
             or next((f for f in flags.split() if f not in mine), flags) for flags in scored}
    write("levels       " + ", ".join(f"{level[flags]} {value}" for flags, value in scored.items()) + f"   (own {own})")
    closest = min(scored, key=scored.get)
    if own is not None and scored[closest] <= own * CLOSER:
        write(f"             closer under {closest}: write PLAIN C (no fences, no scaffolding) and judge it with "
              "fast_judge.py --toolchain and --replace-flags, or compiler_experiments, before editing the best")
    return found


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", nargs="?", help="C to start from (default: the app's saved best)")
    ap.add_argument("--slug", required=True)
    ap.add_argument("--function", required=True)
    ap.add_argument("--out-dir")
    ap.add_argument("--home")
    a = ap.parse_args(argv)
    if a.source:
        source = Path(a.source).read_text()
    else:
        import judge
        source = judge.App(a.home).function(a.slug, a.function).get("source") or ""
    if not source.strip():
        print("saved best   (none yet: nothing to strip)")
        return 0
    j = fast_judge.Judge(a.slug, a.function, home=a.home)
    try:
        found = report(source, a.function, j.score, j.header, a.out_dir)
        level_report(source, j.compiler, found["best"], j.score)
    finally:
        j.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
