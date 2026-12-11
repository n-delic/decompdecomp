"""Calls whose C disagrees with the function they call, put right where the judge allows (docs/PORTING.md).

The WebAssembly build lists every call whose C disagrees with its callee (port/wasm/calls.py): matched C passes
arguments the callee doesn't declare, takes a result from a function declared void, leaves arguments out. On MIPS
that's only registers and the game's bytes come out right; off MIPS the build has to bridge each one. Mostly the
callee's own C is the loose side: a machine draft that matched as `void f(void *arg0)` while every caller (and the
header) knows it returns a value and takes two arguments. An N64 shooter had 912 such calls in 333 functions.

So the callee's definition is rewritten to agree with how its callers call it:
- a result its callers take: the return type they expect (s32 without a prototype), and its trailing call returned
  (`g(x);` → `return g(x);`, the value already in $v0 when the function ends, so the same bytes);
- arguments its callers pass that it doesn't declare: declared, unused;
- arguments it declares that no caller passes and its body never reads: dropped;
- where the callers' prototype has the same number of arguments, its types, whole.

The callers' types are read in the callee's own file: a machine draft's `M2C_UNK` is the s32 it stands for, a pointer
to a struct the callee's header doesn't define is `void *`, and a type it can't name is left as the callee had it (43
rewrites of an N64 shooter stopped at `Syntax Error` on its callers' types). When the callers' result type doesn't
match, the trailing call's own type is tried: callers of 57 input checks declared them `float` while the call they end
with returns an int in their file, so `return (float)g()` added a conversion and `s32` kept the bytes.

Each rewrite is judged as any rewrite of matched C: the game's own compiler must still build the function's exact
bytes, or it keeps its C and is listed with why. A rewrite the console's compiler can't take (its bytes move) is
tried once more behind `#if defined(PORT) || defined(PORT_WASM)`, with the C as it was in the `#else`: the console
build defines neither, so the match can't change, and a port (the 64-bit PC's PORT, the browser build's PORT_WASM)
reads the agreeing one. Nothing else of the C changes, and no caller is touched. The next
WebAssembly build reads the new definitions, and its list of disagreeing calls shrinks by what was put right.
"""

from __future__ import annotations

import json
import re
from collections import Counter

from ..network import NetworkError

_NOT_CODE = re.compile(r'(//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')', re.S)


def _blank(source: str) -> str:
    """`source` with comments and literals turned to spaces, the same length: positions stay."""
    return _NOT_CODE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), source)


def _split_params(text: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return [] if out in ([], ["void"]) else out


def _param_name(param: str) -> str | None:
    """The parameter's identifier when `param` names one (`s32 x`, `void (*cb)(void *)`), else None."""
    if "(" in param:
        m = re.search(r"\(\s*\*\s*([A-Za-z_]\w*)\s*\)", param)
        return m.group(1) if m else None
    m = re.search(r"(\w+)\s*(?:\[[^\]]*\]\s*)*$", param)
    if not m or not param[:m.start(1)].strip():
        return None
    if re.fullmatch(r"(?:void|char|short|int|long|float|double|signed|unsigned|[su](?:8|16|32|64)|f32|f64)",
                    m.group(1)):
        return None
    return m.group(1)


def _param_type(param: str) -> str:
    """`param` without its trailing identifier, trimmed."""
    name = _param_name(param)
    return param[:param.rfind(name)].strip() if name and "(" not in param else param.strip()


def definition(source: str, name: str):
    """(return type, [parameters], (start, open paren, close paren, body start, body end)) of `name`'s definition in
    `source`, or None."""
    clean = _blank(source)
    pat = re.compile(rf"(^|[;}}])\s*([A-Za-z_][\w \t\*]*?)\b{re.escape(name)}\s*\(", re.M)
    m = pat.search(clean)
    while m:
        open_p = m.end() - 1
        depth, i = 0, open_p
        while i < len(clean):
            depth += clean[i] == "("
            depth -= clean[i] == ")"
            if depth == 0:
                break
            i += 1
        after = re.match(r"\s*\{", clean[i + 1:])
        if after:
            body = i + 1 + after.end() - 1
            depth, j = 0, body
            while j < len(clean):
                depth += clean[j] == "{"
                depth -= clean[j] == "}"
                if depth == 0:
                    break
                j += 1
            ret = " ".join(m.group(2).replace("static", " ").replace("inline", " ").split())
            return ret, _split_params(source[open_p + 1:i]), (m.start(2), open_p, i, body, j)
        m = pat.search(clean, m.end())
    return None


def prototype(text: str, name: str):
    """(return type, [parameters] or None when unprototyped) of a declaration of `name` in `text`, or None."""
    clean = _blank(text)
    m = re.search(rf"(?:^|[;{{}}])\s*((?:extern\s+)?[A-Za-z_][\w \t\*]*?)\b{re.escape(name)}\s*"
                  r"\(([^(){};]*(?:\([^(){};]*\)[^(){};]*)*)\)\s*;", clean, re.M)
    if not m:
        return None
    ret = " ".join(m.group(1).replace("extern", " ").replace("static", " ").split())
    if not ret or re.search(r"\b(?:return|else|if)\b", ret):
        return None
    params = text[m.start(2):m.end(2)]
    return ret, (None if not params.strip() else _split_params(params))


def _trailing_call(source: str, body: int, end: int) -> tuple[int, int] | None:
    """(start, end) of the function's last statement when it's a plain call `g(...);`."""
    clean = _blank(source)
    inner = clean[body + 1:end].rstrip()
    m = re.search(r"(?:^|[;{}])\s*([A-Za-z_]\w*\s*\([^;]*\)\s*;)$", inner, re.S)
    if not m or re.match(r"(?:if|while|for|switch|return|sizeof)\b", m.group(1)):
        return None
    return body + 1 + m.start(1), body + 1 + m.end(1)


_IR_TYPE = {
    ("i8", False): "s8", ("i8", True): "u8",
    ("i16", False): "s16", ("i16", True): "u16",
    ("i32", False): "s32", ("i32", True): "u32",
    ("i64", False): "s64", ("i64", True): "u64",
    ("float", False): "f32", ("float", True): "f32",
    ("double", False): "f64", ("double", True): "f64",
}


_FLOAT_TYPE = re.compile(r"\b(?:float|double|f32|f64)\b")


def _is_float_scalar(t: str) -> bool:
    return bool(_FLOAT_TYPE.search(t)) and "*" not in t


def rewrite(source: str, name: str, view, *, passed: tuple[int, int] | None, takes_result: bool,
            whole: bool, arg_types: dict[int, tuple[str, bool]] | None = None,
            result_type: str | None = None) -> str | None:
    """`name`'s definition in `source` agreeing with its callers: `view` (return type, [parameters] or None) is how
    they declare it, `passed` the (fewest, most) arguments they pass, `takes_result` whether one takes its result.
    `whole`: take the view's parameter types too (same count only). When `whole` is False, `arg_types` ({0-based index:
    (llvm_type, unsigned)}) and `result_type` (llvm_type) from `calls.json` target only the disagreeing slots, leaving
    struct and function pointers untouched. None when nothing changes or it can't."""
    found = definition(source, name)
    if found is None:
        return None
    ret, params, (start, open_p, close_p, body, end) = found
    new_ret, new_params, returned = ret, list(params), None
    if takes_result and ret == "void":
        call = _trailing_call(source, body, end)
        if call is None:
            return None  # its result would be whatever $v0 held: no C states that
        new_ret = view[0] if view and view[0] and view[0] != "void" else "s32"
        returned = call
    elif ret != "void":
        if whole and view and view[0] and view[0] != ret and view[0] != "void":
            if _is_float_scalar(ret) == _is_float_scalar(view[0]):
                new_ret = view[0]
        elif result_type:
            target = (view[0] if view and view[0] and view[0] != "void" and view[0] != ret
                      else _IR_TYPE.get((result_type, result_type in ("i8", "i16"))))
            if target and target != ret and _is_float_scalar(ret) == _is_float_scalar(target):
                new_ret = target
    if passed is not None:
        fewest, most = passed
        if most > len(new_params):
            new_params += [f"s32 arg{i}" for i in range(len(new_params), most)]
        elif fewest < len(new_params):
            body_text = _blank(source)[body:end]
            dropped = new_params[fewest:]
            if all((n := _param_name(p)) and not re.search(rf"\b{n}\b", body_text) for p in dropped):
                new_params = new_params[:fewest]
    if whole and view and view[1] is not None and len(view[1]) == len(new_params):
        names = [(_param_name(p) or f"arg{i}") for i, p in enumerate(new_params)]
        typed = []
        for i, p in enumerate(view[1]):
            # Keep the callee's own function pointer or typed struct pointer rather than downgrading it to `void *`,
            # and never swap float/double with integer/pointer (which turns raw float bits into an int-to-float cast).
            if ("(" in p or "(" in new_params[i]
                    or ("*" in new_params[i] and _param_type(p) == "void *")
                    or _is_float_scalar(_param_type(new_params[i])) != _is_float_scalar(_param_type(p))):
                typed.append(new_params[i])
                continue
            own = _param_name(p)
            typed.append(re.sub(rf"\b{own}\s*((?:\[[^\]]*\]\s*)*)$", rf"{names[i]}\1", p) if own
                         else f"{p}{'' if p.endswith('*') else ' '}{names[i]}")
        new_params = typed
    elif not whole and arg_types:
        for idx, (ir_type, unsigned) in sorted(arg_types.items()):
            if not (0 <= idx < len(new_params)) or "(" in new_params[idx] or "*" in new_params[idx]:
                continue
            target = None
            if view and view[1] is not None and idx < len(view[1]) and "(" not in view[1][idx]:
                vtyp = _param_type(view[1][idx])
                if vtyp and vtyp != "void *":
                    target = vtyp
            if target is None:
                target = _IR_TYPE.get((ir_type, bool(unsigned)))
            if target:
                # Never swap float/double with integer/pointer: changing the parameter type without rewriting its uses
                # in the body inserts silent sitofp/fptosi conversions (adapt.py handles float/int bitcasts safely).
                if _is_float_scalar(_param_type(new_params[idx])) != _is_float_scalar(target):
                    continue
                pname = _param_name(new_params[idx]) or f"arg{idx}"
                new_params[idx] = f"{target}{'' if target.endswith('*') else ' '}{pname}"
    if new_ret == ret and new_params == params:
        return None
    out = source
    if returned:
        out = out[:returned[0]] + "return " + out[returned[0]:]
    out = out[:open_p + 1] + (", ".join(new_params) or "void") + out[close_p:]
    if new_ret != ret:
        head = re.sub(rf"(\b(?:static\s+|inline\s+)*)(.*?)(\s*\b{re.escape(name)}\s*)$",
                      lambda m: m.group(1) + new_ret + (" " if not new_ret.endswith("*") else "") + m.group(3).lstrip(),
                      out[start:open_p], flags=re.S)
        out = out[:start] + head + out[open_p:]
    return out


def plan(found: dict) -> dict[str, dict]:
    """{callee: {"callers", "passed": [counts], "takes_result", "arg_types", "result_types", "kinds": Counter}} from a
    build's calls.json."""
    out: dict[str, dict] = {}
    for records in found.values():
        for r in records:
            p = out.setdefault(r["callee"], {"callers": set(), "passed": [], "declared": None,
                                             "takes_result": False, "arg_types": {}, "result_types": Counter(),
                                             "kinds": Counter()})
            p["callers"].add(r["caller"])
            p["kinds"][r["kind"]] += 1
            if r["kind"] in ("extra-arguments", "missing-arguments"):
                p["passed"].append(int(r["passed"]))
                p["declared"] = int(r["declared"])
            elif r["kind"] == "void-result":
                p["takes_result"] = True
            elif r["kind"] == "argument-type" and r.get("argument") is not None:
                idx = int(r["argument"]) - 1
                p["arg_types"].setdefault(idx, Counter())[(r["passed"], bool(r.get("unsigned")))] += 1
            elif r["kind"] == "result-type" and r.get("passed"):
                p["result_types"][r["passed"]] += 1
    return out


def _view(rows, header, callee: str, callers) -> tuple | None:
    """How the callers declare `callee`: the commonest of their own declarations, else their header's."""
    views = []
    for caller in sorted(callers):
        row = rows.get(caller)
        if row is None:
            continue
        v = prototype(row["matched_source"], callee) or prototype(header(row), callee)
        if v:
            views.append((v[0], tuple(v[1]) if v[1] is not None else None))
    if not views:
        return None
    ret, params = Counter(views).most_common(1)[0][0]
    return ret, (list(params) if params is not None else None)


_M2C = {"M2C_UNK": "s32", "M2C_UNK8": "s8", "M2C_UNK16": "s16", "M2C_UNK32": "s32"}
_BUILTIN = re.compile(r"(?:void|char|short|int|long|float|double|signed|unsigned|const|volatile|struct|union|enum|"
                      r"[su](?:8|16|32|64)|f32|f64)")


def local_type(t: str, text: str) -> str | None:
    """`t`, a type the callers wrote, as the callee's file (`text`: its header and source) can name it, or None."""
    t = " ".join(_M2C.get(w, w) for w in t.replace("*", " * ").split()).replace(" *", "*").replace("*", " *")
    t = t.replace(" * *", " **").strip()
    for word in re.findall(r"[A-Za-z_]\w*", t):
        if _BUILTIN.fullmatch(word):
            continue
        if re.search(rf"\b(?:typedef\b[^;]*\b{word}\s*;|(?:struct|union|enum)\s+{word}\s*\{{|#\s*define\s+{word}\b)",
                     text):
            continue
        return "void *" if "*" in t else None
    return t


def _local_view(view, text: str):
    """The callers' view with each type as the callee's file names it; a parameter list with a type it can't name
    is dropped (the callee's own types stay)."""
    if not view:
        return view
    ret = local_type(view[0], text) if view[0] else None
    params = None
    if view[1] is not None:
        params = []
        for p in view[1]:
            if "(" in p:
                params.append(p)
                continue
            name = _param_name(p)
            typ = p[:p.rfind(name)].strip() if name else p
            local = local_type(typ, text)
            if local is None:
                params = None
                break
            params.append((local + ("" if local.endswith("*") else " ") + name) if name else local)
    return ret, params


def _trailing_type(source: str, name: str, text: str) -> str:
    """The return type of the call `name` ends with, as its own file declares it (s32 without a prototype)."""
    found = definition(source, name)
    call = found and _trailing_call(source, found[2][3], found[2][4])
    callee = call and re.match(r"[A-Za-z_]\w*", source[call[0]:call[1]])
    proto = callee and prototype(text, callee.group(0))
    return (proto and proto[0] != "void" and local_type(proto[0], text)) or "s32"


def behind_port(old: str, new: str) -> str:
    """`new` for a port's build and `old` for the console's: the console build defines neither macro."""
    return f"#if defined(PORT) || defined(PORT_WASM)\n{new.rstrip()}\n#else\n{old.rstrip()}\n#endif"


_PORT_WRAPPER_START = re.compile(r"^[ \t]*#if\s+defined\(PORT\)\s*\|\|\s*defined\(PORT_WASM\)[ \t]*$")
_PP_IF = re.compile(r"^[ \t]*#\s*if(?:n?def)?\b")
_PP_ELSE = re.compile(r"^[ \t]*#\s*else\b")
_PP_ENDIF = re.compile(r"^[ \t]*#\s*endif\b")


def unwrap_bad_port_float_swap(source: str, name: str) -> str | None:
    """Unwrap a stale `#if defined(PORT) || defined(PORT_WASM)` wrapper whose port branch only swaps a float/double
    scalar with an integer/pointer type without rewriting the body (which inserts silent sitofp/fptosi conversions).

    Returns the unwrapped `#else` (console-matched) source, or None when `source` has no such broken wrapper.
    """
    if "defined(PORT_WASM)" not in source or "#else" not in source:
        return None
    lines = source.splitlines(keepends=True)
    start_idx = next((i for i, ln in enumerate(lines) if _PORT_WRAPPER_START.match(ln)), None)
    if start_idx is None:
        return None
    depth = 1
    else_idx = None
    end_idx = None
    for i in range(start_idx + 1, len(lines)):
        ln = lines[i]
        if _PP_IF.match(ln):
            depth += 1
        elif _PP_ENDIF.match(ln):
            depth -= 1
            if depth == 0:
                end_idx = i
                break
        elif depth == 1 and else_idx is None and _PP_ELSE.match(ln):
            else_idx = i
    if else_idx is None or end_idx is None:
        return None
    port_branch = "".join(lines[start_idx + 1:else_idx])
    orig_branch = "".join(lines[else_idx + 1:end_idx])
    port_def = definition(port_branch, name)
    orig_def = definition(orig_branch, name)
    if port_def is None or orig_def is None:
        return None
    p_ret, p_params, (_, _, _, p_body, p_end) = port_def
    o_ret, o_params, (_, _, _, o_body, o_end) = orig_def
    if port_branch[p_body:p_end] != orig_branch[o_body:o_end]:
        return None
    ret_swapped = _is_float_scalar(p_ret) != _is_float_scalar(o_ret)
    param_swapped = any(
        _is_float_scalar(_param_type(pp)) != _is_float_scalar(_param_type(op))
        for pp, op in zip(p_params, o_params)
    )
    if not (ret_swapped or param_swapped):
        return None
    prefix = "".join(lines[:start_idx])
    suffix = "".join(lines[end_idx + 1:])
    unwrapped = prefix + orig_branch.rstrip("\n")
    if suffix:
        unwrapped += "\n" + suffix
    elif source.endswith("\n"):
        unwrapped += "\n"
    return unwrapped


def _callee_prototype(callee_source: str, callee: str, caller_text: str) -> str | None:
    """An `extern` prototype for `callee` from its actual definition, with types `caller_text` can name, or None."""
    found = definition(callee_source, callee)
    if found is None:
        return None
    ret, params, _ = found
    local_ret = local_type(ret, caller_text)
    if local_ret is None:
        return None
    local_params = []
    for p in params:
        if "(" in p:
            local_params.append("void *")
            continue
        if "[" in p:
            m = re.match(r"^(.*?)(\s*\[.*)$", p.strip())
            if not m:
                return None
            base = local_type(_param_type(m.group(1)), caller_text)
            local_params.append(f"{base}{m.group(2)}" if base else "void *")
            continue
        lt = local_type(_param_type(p), caller_text)
        if lt is None:
            return None
        local_params.append(lt)
    return f"extern {local_ret}{'' if local_ret.endswith('*') else ' '}{callee}({', '.join(local_params) or 'void'});"


def _replace_prototype(source: str, callee: str, new_proto: str) -> str:
    """Replace an existing declaration of `callee` in `source` with `new_proto`, or return `source` unchanged."""
    clean = _blank(source)
    m = re.search(rf"(?:^|[;{{}}])\s*((?:extern\s+)?[A-Za-z_][\w \t\*]*?)\b{re.escape(callee)}\s*"
                  r"\(([^(){};]*(?:\([^(){};]*\)[^(){};]*)*)\)\s*;", clean, re.M)
    if not m:
        return source
    ret = " ".join(m.group(1).replace("extern", " ").replace("static", " ").split())
    if not ret or re.search(r"\b(?:return|else|if)\b", ret):
        return source
    return source[:m.start(1)] + new_proto + source[m.end():]


def _split_call_args(clean: str, open_p: int, close_p: int) -> list[tuple[int, int]]:
    """[(start, end), ...] of top-level comma-separated arguments inside `clean[open_p + 1:close_p]`."""
    if not clean[open_p + 1:close_p].strip():
        return []
    out, depth, start = [], 0, open_p + 1
    for i in range(open_p + 1, close_p):
        ch = clean[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        elif ch == "," and depth == 0:
            out.append((start, i))
            start = i + 1
    out.append((start, close_p))
    return out


def _side_effect_free(arg: str) -> bool:
    """True when dropping `arg` cannot lose a side effect (no assignment, inc/dec, or nested function call)."""
    clean = _blank(arg)
    if "++" in clean or "--" in clean:
        return False
    if re.search(r"(?<![=!<>])=(?!=)", clean):
        return False
    return not re.search(r"[A-Za-z_]\w*\s*\(", clean)


def rewrite_caller(source: str, caller: str, records: list[dict], callee_sources: dict[str, str],
                   caller_header: str = "") -> str | None:
    """Rewrite `caller` to agree with its matched callees' real definitions: update its local prototypes, drop
    side-effect-free extra arguments at call sites, and fix `M2C_FIELD(..., s32 *, ...)` passed to float parameters.
    None when nothing changes."""
    by_callee: dict[str, list[dict]] = {}
    for r in records:
        if r["callee"] in callee_sources:
            by_callee.setdefault(r["callee"], []).append(r)
    if not by_callee:
        return None
    out = source
    caller_text = caller_header + "\n" + source
    for callee, rs in sorted(by_callee.items()):
        cdef = definition(callee_sources[callee], callee)
        if cdef is None:
            continue
        declared_count = len(cdef[1])
        kinds = {r["kind"] for r in rs}
        if not (kinds & {"argument-type", "result-type", "extra-arguments"}):
            continue
        # 1. Update local prototype (or insert one when neither the file nor its header declares `callee`).
        new_proto = _callee_prototype(callee_sources[callee], callee, caller_text)
        if new_proto:
            if prototype(out, callee) is not None:
                out = _replace_prototype(out, callee, new_proto)
            elif prototype(caller_header, callee) is None:
                fdef = definition(out, caller)
                if fdef is not None:
                    line_start = out.rfind("\n", 0, fdef[2][0]) + 1
                    out = out[:line_start] + new_proto + "\n" + out[line_start:]
        # 2. Rewrite call sites inside `caller`'s body (right-to-left so offsets stay valid).
        float_args = {int(r["argument"]) - 1: ("f64" if r["declared"] == "double" else "f32")
                      for r in rs if r["kind"] == "argument-type"
                      and r.get("declared") in ("float", "double") and r.get("passed") == "i32"
                      and r.get("argument") is not None}
        if "extra-arguments" not in kinds and not float_args:
            continue
        fdef = definition(out, caller)
        if fdef is None:
            continue
        _, _, (_, _, _, body, end) = fdef
        clean = _blank(out)
        calls = list(re.finditer(rf"\b{re.escape(callee)}\s*\(", clean[body:end]))
        for m in reversed(calls):
            open_p = body + m.end() - 1
            depth, close_p = 0, open_p
            while close_p < end:
                depth += clean[close_p] == "("
                depth -= clean[close_p] == ")"
                if depth == 0:
                    break
                close_p += 1
            if depth != 0:
                continue
            args = _split_call_args(clean, open_p, close_p)
            if not args:
                continue
            pieces = [out[s:e].strip() for s, e in args]
            changed = False
            if "extra-arguments" in kinds and len(pieces) > declared_count:
                if all(_side_effect_free(a) for a in pieces[declared_count:]):
                    pieces = pieces[:declared_count]
                    changed = True
            for idx, ftype in float_args.items():
                if idx < len(pieces):
                    updated = re.sub(r"\b(M2C_FIELD\s*\([^,]+,\s*)[su]32\s*\*", rf"\g<1>{ftype} *", pieces[idx])
                    if updated != pieces[idx]:
                        pieces[idx] = updated
                        changed = True
            if changed:
                out = out[:open_p + 1] + ", ".join(pieces) + out[close_p:]
                clean = _blank(out)
                end = definition(out, caller)[2][4]
    return out if out != source else None


def _summary(agreed_calls: int, before_calls: int, after_calls: int, after_functions: int,
             rewritten: int, refused: int, *, rebuilt: bool) -> str:
    """One clear sentence telling the user how many additional calls now agree."""
    if not rebuilt:
        if before_calls == 0:
            return "0 additional calls agree (no disagreeing calls were listed)."
        if rewritten:
            return (f"Rewrote {rewritten:,} {'function' if rewritten == 1 else 'functions'} "
                    f"({refused:,} kept their C); rebuild to recount the remaining {before_calls:,} calls.")
        return (f"0 additional calls agree — none of the {refused:,} "
                f"{'function' if refused == 1 else 'functions'} could be rewritten "
                f"({before_calls:,} disagreeing {'call' if before_calls == 1 else 'calls'} left).")
    if after_calls == 0 and before_calls > 0:
        return (f"All {before_calls:,} additional {'call now agrees' if before_calls == 1 else 'calls now agree'} "
                f"(0 disagreeing calls left; {rewritten:,} {'function' if rewritten == 1 else 'functions'} rewritten).")
    if agreed_calls > 0:
        return (f"{agreed_calls:,} additional {'call now agrees' if agreed_calls == 1 else 'calls now agree'} "
                f"({before_calls:,} → {after_calls:,} left in {after_functions:,} "
                f"{'function' if after_functions == 1 else 'functions'}; "
                f"{rewritten:,} {'function' if rewritten == 1 else 'functions'} rewritten).")
    return (f"0 additional calls agree after rebuilding "
            f"({after_calls:,} disagreeing {'call' if after_calls == 1 else 'calls'} left in {after_functions:,} "
            f"{'function' if after_functions == 1 else 'functions'}; "
            f"{rewritten:,} {'function' if rewritten == 1 else 'functions'} rewritten).")


def fix(net, slug: str, log=print) -> dict:
    """Put right every callee the last WebAssembly build lists, judged, then rebuild to recount."""
    from .wasm import build as wasm_build
    from .wasm import calls as wasm_calls
    from .wasm import play
    with net.progress.view():
        proj = net.project_row(slug)
        if not net.is_rom(proj):
            raise NetworkError("Disagreeing calls are put right in projects decompdecomp split from a ROM, which the "
                               "WebAssembly build is made from.")
        repo, cfg, rom = play.game(net, slug)
        path = repo / "port" / "wasm" / "build" / "calls.json"
        if not path.is_file():
            raise NetworkError("Build the game for the browser first (Play in browser or an export): its build lists "
                               "the calls that disagree.")
        found = json.loads(path.read_text(encoding="utf-8"))
        store = net.project_store(proj["id"])
        rows = {r["name"]: r for r in store.all(
            "SELECT * FROM functions WHERE project_id=? AND status='matched' AND gone_mark IS NULL", proj["id"])}
        units = net._unit_contexts(proj["id"])
    matched_names = set(rows)
    before = wasm_calls.summary(found, matched=matched_names)
    before_calls, before_functions = before["calls"], before["functions"]
    contexts: dict = {}

    def header(fn) -> str:
        unit = net._effective_unit(fn, units)
        if unit not in contexts:
            with net.progress.view():
                context = net._context(proj["id"], unit)
            contexts[unit] = context["header"] if context is not None else ""
        return contexts[unit]

    every = plan(found)
    plans = {c: p for c, p in every.items() if c in rows}
    log(f"{before_calls:,} disagreeing calls to {len(plans):,} functions with matched C: "
        "rewriting callees and callers to agree, judged by the game's own compiler")
    refused: dict[str, str] = {}
    kept: dict[int, str] = {}
    kept_callees: set[int] = set()
    behind_all: set[int] = set()

    # Repair any stale `#if defined(PORT) || defined(PORT_WASM)` wrappers (written before float/int swaps were
    # forbidden) that changed a float/double scalar to/from an integer or pointer without rewriting the body.
    repaired_wrappers = 0
    for name, row in sorted(rows.items()):
        unwrapped = unwrap_bad_port_float_swap(row["matched_source"], name)
        if unwrapped is not None:
            kept[row["id"]] = unwrapped
            repaired_wrappers += 1
    if repaired_wrappers:
        log(f"Unwrapped {repaired_wrappers:,} stale #ifdef PORT float/int "
            f"{'wrapper' if repaired_wrappers == 1 else 'wrappers'} back to console-matched C")

    def live_rows() -> dict:
        return {name: ({**r, "matched_source": kept[r["id"]]} if r["id"] in kept else r) for name, r in rows.items()}

    def run_callee_pass(label_suffix: str = "") -> int:
        live = live_rows()
        moved: dict[int, str] = {}
        added = 0
        # the callers' prototype whole first, then only what has to change, then the trailing call's own result type
        for whole, own_result in ((True, False), (False, False), (False, True)):
            candidates = {}
            for callee, p in sorted(plans.items()):
                row = live[callee]
                if row["id"] in kept_callees or (own_result and not p["takes_result"]):
                    continue
                passed = (min(p["passed"]), max(p["passed"])) if p["passed"] else None
                arg_types = {idx: counts.most_common(1)[0][0] for idx, counts in p["arg_types"].items()} or None
                result_type = p["result_types"].most_common(1)[0][0] if p["result_types"] else None
                text = header(row) + "\n" + row["matched_source"]
                view = _local_view(_view(live, header, callee, p["callers"]), text)
                if own_result:
                    view = (_trailing_type(row["matched_source"], callee, text), view[1] if view else None)
                new = rewrite(row["matched_source"], callee, view, passed=passed, takes_result=p["takes_result"],
                              whole=whole, arg_types=arg_types, result_type=result_type)
                if new is None or new in candidates.values():
                    if not whole and not own_result and callee not in refused:
                        refused[callee] = "no rewrite states what its callers expect (a result from no trailing call, " \
                                          "or arguments it reads that a caller leaves out)"
                    continue
                candidates[row["id"]] = new
            if not candidates:
                continue
            judged = [r for r in rows.values() if r["id"] in candidates]
            log(f"judging {len(judged)} rewritten definitions"
                + (" (callers' prototypes)" if whole else
                   " (the trailing call's result type)" if own_result else "") + label_suffix)
            broken = dict(net.regression_test(proj, None, sources=candidates, only=judged, header_for=header))
            for fn in judged:
                if fn["name"] in broken:
                    refused[fn["name"]] = f"the console build {broken[fn['name']]}"
                    moved[fn["id"]] = candidates[fn["id"]]
                else:
                    kept[fn["id"]] = candidates[fn["id"]]
                    kept_callees.add(fn["id"])
                    refused.pop(fn["name"], None)
                    moved.pop(fn["id"], None)
                    added += 1
        behind = _behind_port(net, proj, rows, moved, header, refused, log)
        for fid, src in behind.items():
            kept[fid] = src
            kept_callees.add(fid)
            behind_all.add(fid)
            added += 1
        return added

    def run_caller_pass() -> int:
        live = live_rows()
        # Only rewrite callers for callees that were not already rewritten in Pass 1.
        unfixed_callees = {c: live[c]["matched_source"] for c in plans if rows[c]["id"] not in kept_callees}
        if not unfixed_callees:
            return 0
        candidates: dict[int, str] = {}
        for caller, records in sorted(found.items()):
            row = live.get(caller)
            if row is None:
                continue
            relevant = [r for r in records if r["callee"] in unfixed_callees]
            if not relevant:
                continue
            new = rewrite_caller(row["matched_source"], caller, relevant, unfixed_callees, header(row))
            if new is not None:
                candidates[row["id"]] = new
        if not candidates:
            return 0
        judged = [r for r in rows.values() if r["id"] in candidates]
        log(f"judging {len(judged)} rewritten callers to match their callees' definitions")
        broken = dict(net.regression_test(proj, None, sources=candidates, only=judged, header_for=header))
        moved: dict[int, str] = {}
        added = 0
        caller_refused: dict[str, str] = {}
        for fn in judged:
            if fn["name"] in broken:
                caller_refused[fn["name"]] = f"the console build {broken[fn['name']]}"
                moved[fn["id"]] = candidates[fn["id"]]
            else:
                kept[fn["id"]] = candidates[fn["id"]]
                added += 1
        behind = _behind_port(net, proj, rows, moved, header, caller_refused, log)
        for fid, src in behind.items():
            kept[fid] = src
            behind_all.add(fid)
            added += 1
        return added

    # Pass 1: rewrite callees to match callers.
    run_callee_pass()
    # Pass 2: for remaining unfixed callees, rewrite callers to match the callee's real definition.
    callers_rewritten = run_caller_pass()
    # Pass 3 (cascade): if Pass 2 dropped pass-through args or updated callers, re-check newly-unlocked callees.
    if callers_rewritten:
        run_callee_pass(" (cascade)")

    done = _keep(net, proj, rows, kept)
    names = {r["id"]: r["name"] for r in rows.values()}
    behind_names = sorted(names[i] for i in behind_all if names[i] in done)
    kept_refused = {n: w for n, w in sorted(refused.items()) if n not in behind_names}
    calls = sum(sum(plans[n]["kinds"].values()) for n in done if n in plans)
    log(f"Rewrote {len(done):,} {'function' if len(done) == 1 else 'functions'}"
        + (f" ({len(behind_names):,} behind #ifdef PORT)" if behind_names else "")
        + f"; {len(kept_refused):,} kept their C.")
    # Save refusal reasons before rebuilding so the drawer stays accurate even if the rebuild fails or is cancelled.
    pre_refused = dict(kept_refused)
    for name in behind_names:
        pre_refused[name] = "rewritten behind #ifdef PORT (the console keeps its C); build again to count it"
    (path.parent / wasm_calls.REFUSED).write_text(json.dumps(dict(sorted(pre_refused.items())), indent=1),
                                                  encoding="utf-8")
    rebuilt = False
    after_calls, after_functions = before_calls, before_functions
    if done:
        log("Saving rewritten functions…")
        net.progress.sync(slug, force=True)
        log("Rebuilding to count the calls that now agree…")
        wasm_build.build(repo, console=cfg.get("platform", "n64"), log=log, runtime_image=rom,
                         **play.inputs(net, slug, log))
        rebuilt = True
        # The rebuild has read the #ifdef PORT rewrites, so only truly refused functions remain in REFUSED.
        (path.parent / wasm_calls.REFUSED).write_text(json.dumps(kept_refused, indent=1), encoding="utf-8")
        after = wasm_calls.load(path.parent, matched=matched_names) or {"calls": 0, "functions": 0}
        after_calls, after_functions = after["calls"], after["functions"]
    agreed_calls = max(0, before_calls - after_calls) if rebuilt else 0
    summary = _summary(agreed_calls, before_calls, after_calls, after_functions,
                       len(done), len(kept_refused), rebuilt=rebuilt)
    log(summary)
    if kept_refused:
        log("Click the calls count above to see why each remaining function kept its C.")
    return {
        "callees": len(plans),
        "kept": done,
        "calls": calls,
        "behind_port": behind_names,
        "refused": [{"function": n, "why": w} for n, w in kept_refused.items()],
        "rebuilt": rebuilt,
        "before_calls": before_calls,
        "after_calls": after_calls,
        "after_functions": after_functions,
        "agreed_calls": agreed_calls,
        "summary": summary,
    }


def _behind_port(net, proj, rows, moved: dict[int, str], header, refused: dict[str, str], log) -> dict[int, str]:
    """The rewrites the console's compiler couldn't take, each as `behind_port`: kept when the console build still
    matches (it builds the old C) and the PC compiler finds no more errors than it did, else its refusal stays."""
    if not moved:
        return {}
    from . import pc_compile, port_fix
    by_id = {r["id"]: r for r in rows.values()}
    wrapped = {i: behind_port(by_id[i]["matched_source"], new) for i, new in moved.items()}
    judged = [by_id[i] for i in wrapped]
    log(f"judging {len(judged)} rewrites the console can't take, behind #ifdef PORT")
    broken = dict(net.regression_test(proj, None, sources=wrapped, only=judged, header_for=header))
    cc = pc_compile.compiler(log)
    out: dict[int, str] = {}
    for fn in judged:
        if fn["name"] in broken:
            continue
        with net.progress.view():
            before = pc_compile.function(net, proj, fn["name"]) or []
        found = pc_compile.compile_one(header(fn), wrapped[fn["id"]], cc=cc)
        if port_fix._tally(found)[0] > port_fix._tally(before)[0]:
            refused[fn["name"]] += "; behind #ifdef PORT the PC compiler finds more errors"
            continue
        out[fn["id"]] = wrapped[fn["id"]]
    return out


def _keep(net, proj, rows, kept: dict[int, str]) -> list[str]:
    """Write each judged definition, if nobody changed that function meanwhile."""
    by_id = {r["id"]: r for r in rows.values()}
    done = []
    store = net.project_store(proj["id"])
    with net.progress._project_lock(proj["slug"]), store.tx() as db:
        net.progress.check_result()
        for fid, source in kept.items():
            fn = by_id[fid]
            latest = db.execute("SELECT status, matched_source FROM functions WHERE id=?", (fid,)).fetchone()
            if latest is None or latest["status"] != "matched" or latest["matched_source"] != fn["matched_source"]:
                continue
            db.execute("UPDATE functions SET matched_source=?, best_source=? WHERE id=?", (source, source, fid))
            done.append(fn["name"])
        if done:
            net._event(db, proj["id"], None, "port_fix_calls", f"{len(done)} functions agree with their callers")
    return sorted(done)
