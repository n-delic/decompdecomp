"""Find and replace one function in a C or C++ source file.

Handles real definitions (including K&R and C++ `Class::method` forms) and the stubs decomp projects use for
functions that aren't decompiled yet: `INCLUDE_ASM(...)`, `GLOBAL_ASM(...)` / `#pragma GLOBAL_ASM(...)`.
"""

from __future__ import annotations

import bisect
import re
from functools import lru_cache

_COMMENT_OR_STRING = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', re.S)


def _blank(text: str) -> str:
    """Same length, with comments and strings blanked, so braces inside them don't count."""
    return _COMMENT_OR_STRING.sub(lambda m: re.sub(r"[^\n]", " ", m.group()), text)


def _stub(text: str, name: str) -> tuple[int, int] | None:
    pat = re.compile(rf"^[ \t]*(?:#\s*pragma\s+)?(?:INCLUDE_ASM|GLOBAL_ASM|INCLUDE_RODATA_FN)\s*\((?:[^;\n]*[\"/,\s]){re.escape(name)}(?:\.s)?[\"\s]*\)\s*;?[ \t]*\n?", re.M)
    m = pat.search(text)
    return (m.start(), m.end()) if m else None


def is_stub(code: str) -> bool:
    """True for an asm stub (INCLUDE_ASM / GLOBAL_ASM line) rather than a C definition."""
    return bool(re.match(r"\s*(?:#\s*pragma\s+)?(?:INCLUDE_ASM|GLOBAL_ASM|INCLUDE_RODATA_FN)\s*\(", code))


def find(text: str, name: str) -> tuple[int, int] | None:
    """(start, end) of the definition of `name`, or of its asm stub; None when absent."""
    clean = _blank(text)
    simple = name.split("::")[-1]
    fallback = None  # the first candidate, for a C++ method defined inside its class body (#300)
    if "::" in name:  # Class::method: match it exactly
        pat = re.compile(rf"(?<![\w:~]){re.escape(name)}\s*\(")
    else:  # plain name: also match a definition written as Class::name
        pat = re.compile(rf"(?<![\w:~])(?:[\w~<>]+::)*{re.escape(name)}\s*\(")
    for m in pat.finditer(clean):
        # walk to the end of the parameter list
        depth, i = 0, m.end() - 1
        while i < len(clean):
            c = clean[i]
            depth += (c == "(") - (c == ")")
            i += 1
            if depth == 0:
                break
        # a definition continues with optional qualifiers (const, throw()) or K&R parameter declarations, then '{'
        j = i
        while j < len(clean) and clean[j].isspace():
            j += 1
        if j < len(clean) and clean[j] == ";":
            continue  # a prototype or a call
        while j < len(clean) and clean[j] != "{":
            nxt = clean.find(";", j)
            brace = clean.find("{", j)
            if brace == -1:
                j = len(clean)
                break
            if nxt == -1 or brace < nxt:
                j = brace
                break
            if any(c in clean[j:nxt] for c in "(){}="):
                j = len(clean)
                break
            j = nxt + 1  # one K&R parameter declaration
        if j >= len(clean) or clean[j] != "{":
            continue
        line_start = clean.rfind("\n", 0, m.start()) + 1
        if clean[line_start:m.start()].strip().startswith(("#", "return", "if", "else")):
            continue
        # include the return type / storage class on preceding lines that belong to this declaration
        start = line_start
        prev_end = start - 1
        while prev_end > 0:
            prev_start = clean.rfind("\n", 0, prev_end) + 1
            prev = clean[prev_start:prev_end].strip()
            if prev and not prev.endswith((";", "}", "{", ")")) and not prev.startswith("#") and re.fullmatch(r"[\w\s\*&:<>,]+", prev):
                start = prev_start
                prev_end = prev_start - 1
            else:
                break
        depth, k = 0, j
        while k < len(clean):
            depth += (clean[k] == "{") - (clean[k] == "}")
            k += 1
            if depth == 0:
                break
        if k < len(text) and text[k] == "\n":
            k += 1
        # #300: a call followed by a block inside another function's body (`} else if (f(x) == 0) {`, `while (f() != 0)
        # {`) passed every test above and was taken for f's definition: split_file then cut overlapping spans and
        # mangled lines, compile_and_diff spliced the try into the call site. A definition at file scope is f's; the
        # first candidate stays the answer for a C++ method defined inside its class body, which isn't at file scope.
        if at_file_scope(text, start):
            return start, k
        if fallback is None:
            fallback = (start, k)
    return fallback if fallback is not None else _stub(text, simple)


# a C++ constructor or destructor defined outside its class: CFoo::CFoo(, Outer::CFoo::~CFoo(
_STRUCTOR = re.compile(r"(?<![\w:~])((?:\w+::)*?(\w+))::(~?)\2\s*\(")


def structor(text: str) -> str | None:
    """The C++ constructor or destructor `text` defines (`CFoo::CFoo`, `CFoo::~CFoo`), when it defines exactly one: a
    PC game's function an agent writes as one is named after it (ForkEngine._attempt)."""
    found = {f"{m.group(1)}::{m.group(3)}{m.group(2)}" for m in _STRUCTOR.finditer(_blank(text))}
    defined = [n for n in found if find(text, n) and not is_stub(get(text, n) or "")]
    return defined[0] if len(defined) == 1 else None


# reccmp's annotations (`// FUNCTION: 0x...`, `// GLOBAL:`, `// STUB:`) say which of the original's functions a
# definition is: the project's markers, not a description of it. Only reccmp's own words: any `// WORD:` took
# `// NOTE:` and `// TODO:` for one, and a polished comment that had one was dropped
_MARKER = re.compile(r"//\s*(?:FUNCTION|STUB|TEMPLATE|SYNTHETIC|LIBRARY|GLOBAL|VTABLE|STRING|LINE):")


def comment_above(text: str, start: int) -> int:
    """Where the comment right above a definition (at `start`, a line's start) begins: its `//` lines and `/* */`
    blocks, with no blank line between, up to a marker such as `// FUNCTION:`; `start` when there's none. A polished
    function's comment saying what it does belongs to it (a project's file kept only the definition)."""
    at = start
    while at > 0:
        prev = text.rfind("\n", 0, at - 1) + 1
        line = text[prev:at].strip()
        if line.startswith("//") and not _MARKER.match(line):
            at = prev
        elif line.endswith("*/") and (opens := text.rfind("/*", 0, at)) >= 0 \
                and not text[text.rfind("\n", 0, opens) + 1:opens].strip():
            at = text.rfind("\n", 0, opens) + 1
        else:
            break
    return at


def marker_above(text: str, at: int) -> int:
    """Where the reccmp annotation on the line right above `at` (a line's start) begins, or `at` without one."""
    prev = text.rfind("\n", 0, at - 1) + 1 if at > 0 else 0
    return prev if at > 0 and _MARKER.match(text[prev:at].strip()) else at


def get(text: str, name: str) -> str | None:
    span = find(text, name)
    return text[span[0]:span[1]] if span else None


def replace(text: str, name: str, code: str) -> str:
    """Put `code` in place of the function (or its stub); append it when the function isn't there yet."""
    code = code.strip("\n") + "\n"
    span = find(text, name)
    if span is None:
        return text.rstrip("\n") + "\n\n" + code
    return text[:span[0]] + code + text[span[1]:]


_PRAGMA = re.compile(r"^#\s*pragma\b")
_PRAGMA_PUSH = re.compile(r"^#\s*pragma\s+(?:push\b|([A-Za-z_]\w*)\s*\(\s*push\b)", re.I)
_PRAGMA_POP = re.compile(r"^#\s*pragma\s+(?:pop\b|([A-Za-z_]\w*)\s*\(\s*pop\b)", re.I)
_PRAGMA_SETTING = re.compile(r"^#\s*pragma\s+([A-Za-z_]\w*)\s+(.+)$")


def _pragma_kind(line: str) -> tuple[str, str] | None:
    """('open' or 'close', key) for a wrapper #pragma line, or None for anything else (including asm stubs)."""
    if not _PRAGMA.match(line) or is_stub(line):
        return None
    if m := _PRAGMA_PUSH.match(line):
        return ("open", (m.group(1) or "push").lower())
    if m := _PRAGMA_POP.match(line):
        return ("close", (m.group(1) or "push").lower())
    if m := _PRAGMA_SETTING.match(line):
        name, arg = m.group(1).lower(), m.group(2).strip().lower()
        if re.match(r"^(?:reset|pop|off)\b", arg):
            return ("close", name)
        return ("open", name)
    return None


def pragmas_around(text: str, lo: int, hi: int) -> tuple[int, int]:
    """Widen a definition's span over the #pragma lines right above and below it (its wrapper), and the comment
    between them and the definition (a polish puts one there: stopping at it left the file's #pragma push behind, never
    popped, when the next rewrite came without the comment).

    Upward scans stop at asm stubs and closing pragmas so a preceding neighbour's push/reset wrapper isn't taken;
    downward scans stop at the first non-pragma line and only take closing pragmas that balance one taken above."""
    start = above = comment_above(text, lo)
    opened: list[str] = []
    while start > 0:
        prev = text.rfind("\n", 0, start - 1) + 1
        line = text[prev:start].strip()
        kind = _pragma_kind(line)
        if kind is None or kind[0] != "open":
            break
        opened.append(kind[1])
        start = prev
    start = start if start < above else lo
    end = hi
    while end < len(text) and opened:
        nl = text.find("\n", end)
        nl = len(text) if nl < 0 else nl
        line = text[end:nl].strip()
        kind = _pragma_kind(line)
        if kind is None or kind[0] != "close" or kind[1] not in opened:
            break
        opened.remove(kind[1])
        end = nl + 1 if nl < len(text) else nl
    return start, end


def without(text: str, names) -> str:
    """`text` with the file-scope definitions of `names` (and any #pragma wrappers or attached comments) removed."""
    for name in names:
        span = find(text, name)
        if span and at_file_scope(text, span[0]):
            lo, hi = pragmas_around(text, *span)
            lo = comment_above(text, lo)
            text = text[:lo] + text[hi:]
    return text


# ---- which `#if` branch the build leaves out
# An x86 game's agents kept drafts inside `#if defined(SOME_FLAG)` blocks no build defines: the brief showed them as
# the function's current source, every compile replaced them there, and the judge scored other code.

_CONDITIONAL = re.compile(r"^[ \t]*#[ \t]*(if|ifdef|ifndef|elif|else|endif)\b(.*)$", re.M)
_COND_TOKEN = re.compile(r"\s*(defined\b|[A-Za-z_]\w*|\d+[uUlL]*|&&|\|\||!|\(|\))")
_IDENTIFIER = re.compile(r"[A-Za-z_]\w*")


_SCOPE_BLOCK = re.compile(r"(?<![\w:])(?:extern|namespace(?:\s+[\w:]+)?)\s*$")  # (`extern "C"`, blanked)


@lru_cache(maxsize=4)
def _scope_index(text: str) -> tuple[tuple[int, ...], tuple[bool, ...]]:
    """Where each `{`, `}` or `;` in `text` ends, and whether only namespace and extern blocks are open after it:
    at_file_scope at every delimiter, from one scan. #300: find() asks it of every function of a 54k-line file, and
    rescanning the text up to each position took minutes."""
    clean, ends, states, opened, last = _blank(text), [], [], [], 0
    for m in re.finditer(r"[{};]", clean):
        if m.group() == "{":
            opened.append(bool(_SCOPE_BLOCK.search(clean[last:m.start()])))
        elif m.group() == "}" and opened:
            opened.pop()
        last = m.end()
        ends.append(last)
        states.append(all(opened))
    return tuple(ends), tuple(states)


def at_file_scope(text: str, at: int) -> bool:
    """True when `at` isn't inside a block of code: only `namespace` and `extern "C"` blocks, which hold definitions,
    are open there. find() takes a call followed by a block (`y = f(x) * 2.0;` then `if (y) { ... }`) for a
    definition of `f`, and where one is looked for past the first, the next one may be such a call."""
    ends, states = _scope_index(text)
    i = bisect.bisect_right(ends, at) - 1
    return True if i < 0 else states[i]


def opens_body(text: str, span: tuple[int, int], name: str) -> bool:
    """True when what find() found at `span` is `name`'s own definition: its parameter list is followed by its body,
    with qualifiers, `throw()` or a constructor's initialisers between them, never a `;`. find() also takes a call
    followed by an expression and a block for one (`static double bias = f(2.0) * 2.0;`, then the next definition's
    `{`), reading what's between as K&R parameter declarations; a K&R definition isn't taken here either."""
    clean = _blank(text[span[0]:span[1]])
    m = re.search(rf"(?<![\w~]){re.escape(name.split('::')[-1])}\s*\(", clean)  # (`Car::Go(` too)
    if m is None:
        return False
    depth, i = 0, m.end() - 1
    while i < len(clean):
        depth += (clean[i] == "(") - (clean[i] == ")")
        i += 1
        if depth == 0:
            break
    brace = clean.find("{", i)
    return brace >= 0 and ";" not in clean[i:brace]


def _conditionals(text: str, pos: int):
    """(line number, directive, its condition) of each conditional line above `pos`, comments left out."""
    clean = _blank(text[:pos])
    for m in _CONDITIONAL.finditer(clean):
        yield clean.count("\n", 0, m.start()) + 1, m.group(1), m.group(2).strip()


def condition_names(text: str, pos: int) -> set[str]:
    """The macros the conditional lines above `pos` test (what hidden_by needs to know about)."""
    return {n for _, kind, cond in _conditionals(text, pos) if kind not in ("else", "endif")
            for n in _IDENTIFIER.findall(cond) if n != "defined"}


def _either(a: bool | None, b: bool | None) -> bool | None:
    return True if a or b else None if a is None or b is None else False


def _both(a: bool | None, b: bool | None) -> bool | None:
    return False if a is False or b is False else None if a is None or b is None else True


def _negated(a: bool | None) -> bool | None:
    return None if a is None else not a


def _condition(cond: str, undefined: set[str]) -> bool | None:
    """An #if's condition: True, False, or None when it can't be told (a macro that may be defined, arithmetic)."""
    tokens, at = [], 0
    while at < len(cond):
        m = _COND_TOKEN.match(cond, at)
        if not m:
            return None if cond[at:].strip() else _parse(tokens, undefined)
        tokens.append(m.group(1))
        at = m.end()
    return _parse(tokens, undefined)


def _parse(tokens: list[str], undefined: set[str]) -> bool | None:
    pos = 0

    def take(t: str) -> bool:
        nonlocal pos
        if pos < len(tokens) and tokens[pos] == t:
            pos += 1
            return True
        return False

    def atom() -> bool | None:
        nonlocal pos
        if take("!"):
            return _negated(atom())
        if take("("):
            v = either()
            return v if take(")") else None
        if pos >= len(tokens):
            return None
        tok = tokens[pos]
        pos += 1
        if tok == "defined":
            paren = take("(")
            if pos >= len(tokens) or not _IDENTIFIER.fullmatch(tokens[pos]):
                return None
            name = tokens[pos]
            pos += 1
            if paren and not take(")"):
                return None
            return False if name in undefined else None
        if tok[0].isdigit():
            return int(tok.rstrip("uUlL")) != 0
        return False if tok in undefined else None  # a defined macro's value isn't known

    def both() -> bool | None:
        v = atom()
        while take("&&"):
            v = _both(v, atom())
        return v

    def either() -> bool | None:
        v = both()
        while take("||"):
            v = _either(v, both())
        return v

    value = either()
    return value if pos == len(tokens) else None


def hidden_by(text: str, pos: int, undefined: set[str]) -> tuple[int, str] | None:
    """(line number, the directive) of the conditional branch that leaves the code at `pos` out of the build, or None
    when it's compiled or that can't be told. `undefined`: the macros known never to be defined (ForkProject.
    never_defined); any other macro, the compiler's own included, could be, so a test of one hides nothing."""
    lines = text.splitlines()
    for n, value, _ in _branches(text, pos, undefined):
        if value is False:
            return n, lines[n - 1].strip()
    return None


def surely_compiled(text: str, pos: int, undefined: set[str]) -> bool:
    """True when the code at `pos` is compiled whatever the macros not in `undefined` are: every conditional branch
    around it is known to be taken. Code under `#ifdef _WIN32` isn't, nor is its `#else` (hidden_by hides neither:
    which one a build takes can't be told)."""
    return all(value is True for _, value, _ in _branches(text, pos, undefined))


def _branches(text: str, pos: int, undefined: set[str]) -> list[list]:
    """The conditional branches open at `pos`: [line, whether it's taken (None: can't be told), whether a branch of
    its #if was taken before]."""
    stack: list[list] = []
    for n, kind, cond in _conditionals(text, pos):
        if kind in ("if", "ifdef", "ifndef"):
            v = (_condition(cond, undefined) if kind == "if" else
                 (False if cond in undefined else None) if kind == "ifdef" else (True if cond in undefined else None))
            stack.append([n, v, v])
        elif kind == "elif" and stack:
            taken = stack[-1][2]
            v = _both(_negated(taken), _condition(cond, undefined))
            stack[-1] = [n, v, _either(taken, v)]
        elif kind == "else" and stack:
            stack[-1] = [n, _negated(stack[-1][2]), True]
        elif kind == "endif" and stack:
            stack.pop()
    return stack
