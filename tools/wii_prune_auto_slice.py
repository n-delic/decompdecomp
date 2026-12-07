#!/usr/bin/env python3
"""Prune out-of-range function definitions from a dtk-template "auto" unit file.

A Wii dtk-template repo (e.g. excite-truck) can carry generated auto units that lump together
far more code than the unit's own slice covers: config/<config>/splits.txt gives each unit a
`.text start:0x... end:0x...` range, and everything else physically sitting in the unit's .c
file belongs to some other unit. This tool

  1. reads the unit's `.text` range [lo, hi) from config/<config>/splits.txt,
  2. reads config/<config>/symbols.txt for the `.text` function symbols inside the range
     (keep_funcs) and outside it (drop_funcs),
  3. scans the unit's C/C++ source -- skipping strings, comments, preprocessor lines and
     brace blocks that are not function bodies (structs, typedefs, initializers) -- for
     top-level function *definitions* whose name is a drop symbol, and
  4. reports what would happen (default, --dry-run) or removes exactly those definitions
     (--apply), character-precisely: only the definition span (plus any doc comments directly
     above it) is deleted, then leftover blank-line runs are squeezed.

Declarations/prototypes, structs, typedefs, globals, includes, and static helpers that are
not drop-listed symbols are never touched. --dry-run modifies nothing.

Usage:
  prune_auto_slice.py --root /path/to/repo --unit auto/text_8007BC88.c [--config REXE01]
                      [--dry-run | --apply] [--all-names]
"""
from __future__ import annotations

import argparse
import bisect
import re
import sys
from pathlib import Path

SYM_RE = re.compile(r"^\s*([^\s=]+)\s*=\s*\.text:(0x[0-9A-Fa-f]+)\s*;[^\n]*\btype:function\b")
RANGE_RE = re.compile(r"^(\.\w+)\s+start:(0x[0-9A-Fa-f]+)\s+end:(0x[0-9A-Fa-f]+)\s*$")
IDENT_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")
# keywords that can never name a function definition (a mis-parse guard for the look-back)
NOT_A_FUNC = frozenset({"if", "for", "while", "switch", "do", "else", "return", "sizeof", "case"})


# --------------------------------------------------------------------------- config parsing

def find_unit_range(splits_path: Path, unit: str) -> tuple[int, int]:
    """The `.text start:... end:...` range for `unit` in splits.txt, as (lo, hi)."""
    unit = unit.strip().replace("\\", "/")
    while unit.startswith("./"):
        unit = unit[2:]
    if unit.startswith("src/"):
        unit = unit[4:]
    current, seen = None, []
    for raw in splits_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "//")):
            current = None
            continue
        if not raw[0].isspace():  # unit header line, e.g. "auto/text_8007BC88.c:"
            current = line.rstrip(":").strip()
            seen.append(current)
            continue
        m = RANGE_RE.match(line)
        if m and current == unit and m.group(1) == ".text":
            return int(m.group(2), 16), int(m.group(3), 16)
    stem = unit.split("/")[-1].split(".")[0][:8]
    near = [s for s in seen if stem in s][:10]
    hint = f" Similar units: {', '.join(near)}" if near else ""
    raise SystemExit(f"error: no .text range for unit {unit!r} in {splits_path}.{hint}")


def parse_text_functions(symbols_path: Path) -> list[tuple[str, int]]:
    """All `.text` function symbols in symbols.txt as [(name, address), ...]."""
    funcs = []
    for raw in symbols_path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = SYM_RE.match(raw)
        if m:
            funcs.append((m.group(1), int(m.group(2), 16)))
    return funcs


# --------------------------------------------------------------------------- C source scan

def blank_non_code(src: str) -> tuple[str, list[tuple[int, int]]]:
    """Same-length copy of src with comment and string/char-literal contents blanked to spaces
    (newlines preserved), so brace/paren matching only sees real code. Also returns the spans of
    every comment as (start, end) index pairs, in source order."""
    out = list(src)
    comments: list[tuple[int, int]] = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            start = i
            while i < n and src[i] != "\n":
                out[i] = " "
                i += 1
            comments.append((start, i))
            continue
        if c == "/" and i + 1 < n and src[i + 1] == "*":
            start = i
            while i < n:
                if src[i] == "*" and i + 1 < n and src[i + 1] == "/":
                    out[i] = out[i + 1] = " "
                    i += 2
                    break
                if src[i] != "\n":
                    out[i] = " "
                i += 1
            comments.append((start, i))
            continue
        if c in "\"'":
            quote = c
            out[i] = " "
            i += 1
            while i < n:
                if src[i] == "\\":
                    out[i] = " "
                    if i + 1 < n and src[i + 1] != "\n":
                        out[i + 1] = " "
                    i += 2
                    continue
                if src[i] == quote:
                    out[i] = " "
                    i += 1
                    break
                if src[i] != "\n":
                    out[i] = " "
                i += 1
            continue
        i += 1
    return "".join(out), comments


def match_brace(code: str, i: int) -> int:
    """Index of the `}` matching the `{` at i, or -1 when unbalanced."""
    depth = 0
    while i < len(code):
        if code[i] == "{":
            depth += 1
        elif code[i] == "}":
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def line_index(src: str) -> list[int]:
    """Offsets where each line starts (starts[k] is the 0-based offset of 1-based line k+1)."""
    starts = [0]
    for idx, ch in enumerate(src):
        if ch == "\n":
            starts.append(idx + 1)
    return starts


def preproc_line_starts(src: str, starts: list[int]) -> set[int]:
    """Start offsets of lines belonging to preprocessor directives, including '\\' continuations.
    A function signature may never begin on such a line, so the look-back stops there."""
    pp, carrying = set(), False
    for ls in starts:
        le = src.find("\n", ls)
        stripped = (src[ls:] if le < 0 else src[ls:le]).lstrip()
        is_pp = carrying or stripped.startswith("#")
        if is_pp:
            pp.add(ls)
        carrying = is_pp and stripped.rstrip().endswith("\\")
    return pp


def _absorb_attr_prefix(code: str, j: int) -> int:
    """Step j back over `name(...)` attribute/declspec prefixes (e.g. __declspec(...) void f)."""
    while j >= 0 and code[j] == ")":
        depth, k = 0, j
        while k >= 0:
            if code[k] == ")":
                depth += 1
            elif code[k] == "(":
                depth -= 1
                if depth == 0:
                    break
            k -= 1
        if k < 0:
            break
        j = k - 1
        while j >= 0 and (code[j].isalnum() or code[j] == "_"):  # attribute name before '('
            j -= 1
        j += 1
        while j >= 0 and code[j].isspace():
            j -= 1
    return j


def signature_before(code: str, src: str, open_brace: int,
                     starts: list[int], pp: set[int]) -> tuple[str | None, int]:
    """For a `{` at open_brace: is it a function body? Return (name, signature start index).

    The text before `{` must be `... name ( params )`; the signature start steps back over the
    return type (identifiers, '*', whitespace/newlines), attribute prefixes and blanked
    comment/string regions sitting between type tokens (`extern "C"`, `/* ret */`), stopping at
    anything that cannot continue a declaration (';', '}', '=', ...) or at a preprocessor
    directive line, then snaps forward to the signature's first real character. Doc comments
    above the signature are picked up separately by extend_over_comments."""
    def _crossable(j: int) -> bool:  # may the look-back cross the newline at j?
        if src[j] != "\n":
            return True
        return starts[bisect.bisect_right(starts, j) - 1] not in pp

    j = open_brace - 1
    while j >= 0 and code[j].isspace() and (not code[j] == "\n" or _crossable(j)):
        j -= 1
    # Handle K&R C parameter declarations sitting between ')' and '{':
    #   int foo(a, b)
    #   void *a;
    #   int b;
    #   {
    if j >= 0 and code[j] == ";":
        kr_j = j
        while kr_j >= 0 and code[kr_j] == ";":
            kr_j -= 1
            while kr_j >= 0 and code[kr_j] not in ";{}()":
                if code[kr_j] == "\n" and not _crossable(kr_j):
                    kr_j = -1
                    break
                kr_j -= 1
            if kr_j >= 0 and code[kr_j] == ")":
                # Could be a function-pointer param or the end of the K&R param list
                break
        if kr_j >= 0 and code[kr_j] == ")":
            j = kr_j
    if j < 0 or code[j] != ")":
        return None, -1
    depth = 0
    while j >= 0:  # matching '(' for the parameter list
        if code[j] == ")":
            depth += 1
        elif code[j] == "(":
            depth -= 1
            if depth == 0:
                break
        j -= 1
    if j < 0:
        return None, -1
    k = j - 1
    while k >= 0 and code[k].isspace():
        k -= 1
    # Handle function-pointer return type: `void (*WUDSetSyncSimpleCallback(params))(ret_params) {`
    if k >= 0 and code[k] == ")":
        # Walk inside the outer `(*name(params))`
        outer_close = k
        d2 = 0
        p = outer_close
        while p >= 0:
            if code[p] == ")":
                d2 += 1
            elif code[p] == "(":
                d2 -= 1
                if d2 == 0:
                    break
            p -= 1
        if p >= 0:
            inner = code[p + 1:outer_close]
            m_fp = re.match(r"^\s*\*\s*([A-Za-z_][A-Za-z0-9_]*)\s*\(", inner)
            if m_fp:
                name = m_fp.group(1)
                if name not in NOT_A_FUNC:
                    # Step back from `(` over return type
                    j = p - 1
                    while j >= 0:
                        c = code[j]
                        if c.isspace():
                            if src[j].isspace():
                                if c == "\n" and not _crossable(j):
                                    break
                                j -= 1
                                continue
                            while j >= 0 and code[j].isspace() and not src[j].isspace():
                                j -= 1
                            continue
                        if c == "*":
                            j -= 1
                            continue
                        if c.isalnum() or c == "_":
                            while j >= 0 and (code[j].isalnum() or code[j] == "_"):
                                j -= 1
                            j = _absorb_attr_prefix(code, j)
                            continue
                        break
                    s = j + 1
                    while s < open_brace and code[s].isspace():
                        s += 1
                    return name, s
    end = k + 1
    while k >= 0 and (code[k].isalnum() or code[k] == "_"):
        k -= 1
    name = code[k + 1:end]
    if not name or not IDENT_RE.match(name) or name in NOT_A_FUNC:
        return None, -1
    j = k  # step back over the return type / storage classes
    while j >= 0:
        c = code[j]
        if c.isspace():
            if src[j].isspace():  # real whitespace
                if c == "\n" and not _crossable(j):
                    break  # a preprocessor line sits above: the signature cannot start there
                j -= 1
                continue
            # Blanked comment/string content between type tokens (extern "C", /* ret */, ...):
            # consume the whole region and keep going; it is part of the signature.
            while j >= 0 and code[j].isspace() and not src[j].isspace():
                j -= 1
            continue
        if c == "*":
            j -= 1
            continue
        if c.isalnum() or c == "_":
            while j >= 0 and (code[j].isalnum() or code[j] == "_"):
                j -= 1
            j = _absorb_attr_prefix(code, j)
            continue
        break  # ';', '}', '=', ...: cannot continue a declaration
    s = j + 1
    while s < open_brace and code[s].isspace():  # snap to the signature's first character
        s += 1
    return name, s


def find_definitions(code: str, src: str) -> list[tuple[str, int, int, int]]:
    """Top-level function definitions as (name, signature start, '{' index, matching '}' index)."""
    defs, i, n, depth = [], 0, len(code), 0
    starts = line_index(src)
    pp = preproc_line_starts(src, starts)
    while i < n:
        c = code[i]
        if depth == 0 and c == "#":  # preprocessor line (with continuations): never code
            i += 1
            while i < n:
                if code[i] == "\\":
                    i += 2
                    continue
                if code[i] == "\n":
                    break
                i += 1
            continue
        if c == "{":
            depth += 1
            if depth == 1:
                close = match_brace(code, i)
                name, sig_start = signature_before(code, src, i, starts, pp)
                if name is not None and close >= 0:
                    defs.append((name, sig_start, i, close))
                    i = close + 1  # the whole body is consumed; nested braces were inside it
                    depth = 0
                    continue
            i += 1
            continue
        if c == "}":
            if depth > 0:
                depth -= 1
            i += 1
            continue
        i += 1
    return defs


def _prefix_comment_only(src: str, comments: list[tuple[int, int]], ends: list[int],
                         i: int, cs: int) -> bool:
    """True when everything before comment i on its own line is whitespace or other comments."""
    line_start = src.rfind("\n", 0, cs) + 1
    masked = bytearray(cs - line_start)  # 0 = not comment-covered, 1 = comment-covered
    j = i
    while j >= 0 and comments[j][1] > line_start:  # comments overlapping this line's prefix
        c0, c1 = comments[j]
        a, b = max(c0, line_start), min(c1, cs)
        for t in range(a, b):
            masked[t - line_start] = 1
        j -= 1
    return all(ch or src[line_start + t].isspace() for t, ch in enumerate(masked))


def extend_over_comments(src: str, comments: list[tuple[int, int]], start: int) -> int:
    """Extend a deletion start back over doc-comment blocks that sit directly above it: each
    comment must have only whitespace/comments before it on its line (trailing notes on code
    lines stay) and be separated from the current start by whitespace only."""
    ends = [e for _, e in comments]
    while True:
        i = bisect.bisect_right(ends, start) - 1
        if i < 0:
            return start
        cs, ce = comments[i]
        if src[ce:start].strip():  # real code between comment and signature: stop
            return start
        if not _prefix_comment_only(src, comments, ends, i, cs):
            return start  # code (not comments) precedes this comment on its line: stop
        start = cs


# --------------------------------------------------------------------------- pruning

def prune(root: Path, unit: str, config: str, apply: bool, all_names: bool,
          keep_referenced_protos: bool = False) -> int:
    splits = root / "config" / config / "splits.txt"
    symbols = root / "config" / config / "symbols.txt"
    src_path = root / "src" / unit
    for p in (splits, symbols, src_path):
        if not p.is_file():
            raise SystemExit(f"error: missing {p}")

    lo, hi = find_unit_range(splits, unit)
    funcs = parse_text_functions(symbols)
    keep_funcs = {name for name, addr in funcs if lo <= addr < hi}
    drop_funcs = {name for name, addr in funcs if not (lo <= addr < hi)} - keep_funcs

    src = src_path.read_text(encoding="utf-8", errors="surrogateescape")
    code, comments = blank_non_code(src)
    defs = find_definitions(code, src)

    kept_in, kept_other, pruned = [], [], []
    spans: list[tuple[int, int, str, str]] = []
    for name, sig_start, open_brace, close in defs:
        if name in drop_funcs:
            start = extend_over_comments(src, comments, sig_start)
            sig = src[sig_start:open_brace].strip()
            spans.append((start, close + 1, name, sig))
            line = src.count("\n", 0, sig_start) + 1
            pruned.append((name, line))
        elif name in keep_funcs:
            kept_in.append(name)
        else:
            kept_other.append(name)  # static helper / not in symbols.txt: never prune
    spans.sort()

    # If keeping referenced prototypes, find which pruned names are still referenced
    # in the non-pruned portions of the file so we turn only those into extern decls.
    kept_code_parts = []
    pos = 0
    for s, e, _name, _sig in spans:
        kept_code_parts.append(code[pos:s])
        pos = e
    kept_code_parts.append(code[pos:])
    kept_code = "".join(kept_code_parts)
    kept_idents = set(re.findall(r"\b[A-Za-z_][A-Za-z0-9_]*\b", kept_code)) if keep_referenced_protos else set()

    # Delete right-to-left so earlier offsets stay valid; at each junction squeeze blank-line
    # runs the removal doubled and strip trailing space a mid-line cut can leave behind.
    new = src
    protos_kept = 0
    for s, e, name, sig in reversed(spans):
        replacement = ""
        if keep_referenced_protos and name in kept_idents:
            clean_sig = re.sub(r"\b(?:static|inline|__inline|__declspec\s*\([^)]*\))\b\s*", "", sig).strip()
            if ";" in clean_sig:
                # K&R function definition: collapse `ret fn(a, b)\ntype a;\ntype b;` -> `ret fn()`
                m_kr = re.match(r"^(.*?)\([^)]*\)", clean_sig, re.DOTALL)
                if m_kr:
                    clean_sig = m_kr.group(1).strip() + "()"
            if clean_sig and not clean_sig.startswith("extern "):
                clean_sig = "extern " + clean_sig
            if clean_sig:
                replacement = clean_sig + ";\n"
                protos_kept += 1
        if not replacement and s > 0 and new[s - 1] not in "\n":  # cut began mid-line: rstrip the leftover line
            ls = new.rfind("\n", 0, s) + 1
            new = new[:ls] + new[ls:s].rstrip(" \t") + new[s:]
        new = new[:s] + replacement + new[e:]
        if not replacement and new and new[min(s, len(new) - 1)] == "\n":  # squeeze 3+ newline runs to 2
            run = min(s, len(new) - 1)
            a = run
            while a >= 0 and new[a] == "\n":
                a -= 1
            a += 1
            b = run
            while b < len(new) and new[b] == "\n":
                b += 1
            if b - a >= 3:
                new = new[:a] + "\n\n" + new[b:]

    total, after = len(src.splitlines()), len(new.splitlines())
    removed = total - after

    print(f"prune_auto_slice: {unit}")
    print(f"  config     : {config}  ({splits.parent})")
    print(f"  range      : .text [0x{lo:08X}, 0x{hi:08X})  ({hi - lo} bytes)")
    print(f"  symbols    : {len(funcs)} .text functions — {len(keep_funcs)} in range, "
          f"{len(drop_funcs)} out of range")
    print(f"  source     : {src_path} ({total} lines)")
    print(f"  definitions: {len(defs)} top-level function definitions found")
    print(f"    kept     : {len(kept_in)} in range + {len(kept_other)} static/undeclared (never pruned)")
    print(f"    pruned   : {len(pruned)} out-of-range definitions")
    if kept_in:
        print(f"  in-range functions kept: {', '.join(sorted(kept_in))}")
    shown = pruned if all_names else pruned[:25]
    if shown:
        print(f"  pruned names{' ' if all_names else ' (first 25)'}: "
              + ", ".join(name for name, _ in shown)
              + ("" if all_names or len(pruned) <= 25 else f", ... (+{len(pruned) - 25} more)"))
    print(f"  lines      : {total} -> {after} ({-removed if removed else 0:+d}, "
          f"{(100.0 * removed / total) if total else 0:.1f}% reduction)")
    if apply:
        src_path.write_text(new, encoding="utf-8", errors="surrogateescape")
        print("  [apply] wrote pruned file.")
    else:
        print("  [dry-run] no files modified; re-run with --apply to write.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Prune out-of-range function definitions from a "
                                             "dtk-template auto unit (dry-run by default).")
    ap.add_argument("--root", required=True, type=Path, help="repo root (the dtk-template project)")
    ap.add_argument("--unit", required=True, help="unit path relative to src/, e.g. auto/text_8007BC88.c")
    ap.add_argument("--config", default="REXE01", help="config/<name> directory (default: REXE01)")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="report only, change nothing (default)")
    mode.add_argument("--apply", action="store_true", help="write the pruned file")
    ap.add_argument("--all-names", action="store_true", help="list every pruned function name")
    ap.add_argument("--keep-referenced-protos", action="store_true",
                    help="replace pruned definitions still referenced in the file with extern prototypes")
    args = ap.parse_args(argv)
    if not args.root.is_dir():
        ap.error(f"--root is not a directory: {args.root}")
    return prune(args.root, args.unit, args.config, args.apply, args.all_names,
                 keep_referenced_protos=args.keep_referenced_protos)


if __name__ == "__main__":
    sys.exit(main())