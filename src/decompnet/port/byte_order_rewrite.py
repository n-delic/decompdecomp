"""The instrumented build's source rewrite (docs/PORTING.md, "Byte-order findings"): the game's C with a call to the
recorder (consoles/n64/port_glue/byte_order.c) beside every multi-byte load and store.

It is driven by the compiler's own syntax tree, not by text patterns: `zig cc -Xclang -ast-dump=json -fsyntax-only` (the
pinned Zig's clang, the same flags the port compiles the file with) says where each access is, what it reads or writes
and which of them are lvalues, so a rewrite never guesses at a type or a precedence. Each access becomes a GNU
statement expression that takes the address once (so the access is evaluated once, as before), does the access and
calls the recorder:

    load   `a[i].x`        ->  ({ __auto_type bo__p = &(a[i].x); bo_load(bo__p, sizeof *bo__p, "f.c", 12); *bo__p; })
    store  `a[i].x = v`    ->  ({ __auto_type bo__p = &(a[i].x); *bo__p = (v); bo_store(bo__p, sizeof *bo__p, "f.c", 12); *bo__p; })

Compound assignments and `++`/`--` record the load and then the store. The recorder ignores one-byte accesses and
anything over eight bytes, so the rewrite never needs a type's size.

What it leaves alone, on purpose:
- accesses to a function's own locals and parameters that nothing takes the address of (a register or a stack slot, a
  whole value); a local whose address is taken (`&local`, handed to a callee or cast to `u8 *`) is a place memory is
  shared through, so its direct loads and stores are recorded like a global's. An initializer (`u32 x = v;`) is not an
  assignment and stays unrecorded;
- bit-fields (no address), accesses in a macro's expansion (the text isn't the file's), `sizeof`/`offsetof` operands,
  case labels and the initializer of a static local (no statement expression there), and anything outside a function;
- one-byte loads (no byte order to read wrongly; one-byte stores are recorded, a wider read is made of them).
Callers keep the original when the rewritten file doesn't compile (byte_order_build.instrument).
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

# `#line 1` puts the file's own lines back where they were, so the report names the lines of the game's C
PRELUDE = ("void bo_load(const void *, unsigned, const char *, int);\n"
           "void bo_store(const void *, unsigned, const char *, int);\n#line 1\n")

_ONE_BYTE = {"char", "signed char", "unsigned char", "_Bool", "bool"}
_SKIP_KINDS = {"UnaryExprOrTypeTraitExpr", "OffsetOfExpr", "GenericSelectionExpr", "TypeOfExprType", "StaticAssertDecl",
               "AlignOfExpr"}


def ast_command(cc: list, flags: list, source: Path) -> list[str]:
    """The compiler's command that prints `source`'s syntax tree as JSON (cc: ["zig", "cc"], flags: the port's)."""
    return [str(a) for a in (*cc, *flags, "-Xclang", "-ast-dump=json", "-fsyntax-only", source)]


def ast_of(cc: list, flags: list, source: Path, env: dict | None = None, timeout: int = 600) -> dict:
    done = subprocess.run(ast_command(cc, flags, source), capture_output=True, text=True, env=env, timeout=timeout,
                          encoding="utf-8", errors="replace")
    if not done.stdout.lstrip().startswith("{"):
        raise ValueError((done.stderr.strip().splitlines() or ["no syntax tree"])[0])
    return json.loads(done.stdout)


class _Where:
    """Clang prints a location's file and line only when they change from the last one it printed, so reading one means
    reading every location before it, in the order the dumper wrote them."""

    def __init__(self):
        self.file, self.line = "", 0

    def read(self, loc: dict):
        """(offset, line, token length, file) of a plain location, or None for a macro's or an empty one."""
        if "spellingLoc" in loc or "expansionLoc" in loc:
            for part in ("spellingLoc", "expansionLoc"):
                self.read(loc.get(part) or {})
            return None
        if not loc or "offset" not in loc:
            return None
        self.file = loc.get("file", self.file)
        self.line = loc.get("line", self.line)
        return loc["offset"], self.line, loc.get("tokLen", 0), self.file


class _Edit:
    def __init__(self, start, end, line, lvalue, kind, op="", rhs=None, prefix=False):
        self.start, self.end, self.line, self.lvalue = start, end, line, lvalue
        self.kind, self.op, self.rhs, self.prefix = kind, op, rhs, prefix


def _type(node: dict) -> str:
    t = node.get("type") or {}
    return (t.get("desugaredQualType") or t.get("qualType") or "").replace("const ", "").replace("volatile ", "").strip()


def _scalar(node: dict, stored: bool = False) -> bool:
    """A value worth recording: not an aggregate, and for a load not one byte (a read has no order to disagree about,
    but a byte written is what a wider read is made of, so stores are recorded at every size)."""
    text = _type(node)
    return (bool(text) and (stored or text not in _ONE_BYTE) and not text.startswith(("struct ", "union "))
            and "[" not in text)


def _inner(node: dict) -> list:
    return node.get("inner") or []


def _unparen(node: dict) -> dict:
    while node.get("kind") == "ParenExpr" and _inner(node):
        node = _inner(node)[0]
    return node


def collect(ast: dict, path: str) -> list[_Edit]:
    """Every access of the file `path` worth recording, as edits (start/end byte offsets in the file)."""
    where = _Where()
    span: dict[int, tuple] = {}  # node -> (start, end, line), for the nodes plainly in the file
    bitfields: set[str] = set()
    locals_: set[str] = set()
    addressed: set[str] = set()  # locals and parameters something takes the address of: they are memory, not registers

    def index(node: dict, in_function: bool):
        # the locations are read in the order the dumper wrote them, which is this walk's
        if "loc" in node:
            where.read(node["loc"])
        if rng := node.get("range"):
            begin, end = where.read(rng.get("begin") or {}), where.read(rng.get("end") or {})
            if begin is not None and end is not None and begin[3] == path and end[3] == path:
                span[id(node)] = (begin[0], end[0] + end[2], begin[1])
        kind = node.get("kind")
        if kind == "UnaryOperator" and node.get("opcode") == "&" and _inner(node):
            target = _unparen(_inner(node)[0])
            while target.get("kind") == "ImplicitCastExpr" and _inner(target):
                target = _unparen(_inner(target)[0])
            if target.get("kind") == "DeclRefExpr":
                addressed.add((target.get("referencedDecl") or {}).get("id"))
        if kind == "FieldDecl" and node.get("isBitfield"):
            bitfields.add(node.get("id"))
        if in_function and kind in ("VarDecl", "ParmVarDecl") and node.get("storageClass") not in ("static", "extern"):
            locals_.add(node.get("id"))
        if kind == "FunctionDecl" and any(c.get("kind") == "CompoundStmt" for c in _inner(node)):
            in_function = True
        for child in _inner(node):
            index(child, in_function)
    index(ast, False)

    def lvalue_ok(node: dict) -> bool:
        node = _unparen(node)
        kind = node.get("kind")
        if kind == "ArraySubscriptExpr":
            return True
        if kind == "UnaryOperator":
            return node.get("opcode") == "*"
        if kind == "MemberExpr":
            return node.get("referencedMemberDecl") not in bitfields and node.get("valueCategory") == "lvalue"
        if kind == "DeclRefExpr":
            ref = node.get("referencedDecl") or {}
            return ref.get("kind") in ("VarDecl", "ParmVarDecl") and (ref.get("id") not in locals_ or ref.get("id") in addressed)
        return False

    edits: list[_Edit] = []

    def edit(node: dict):
        kind, kids, mine = node.get("kind"), _inner(node), span.get(id(node))
        if mine is None:
            return
        if kind == "ImplicitCastExpr" and node.get("castKind") == "LValueToRValue" and kids:
            if lvalue_ok(kids[0]) and _scalar(kids[0]):
                edits.append(_Edit(mine[0], mine[1], mine[2], mine[:2], "load"))
        elif kind in ("BinaryOperator", "CompoundAssignOperator") and len(kids) == 2 \
                and (node.get("opcode") == "=" or kind == "CompoundAssignOperator"):
            left, right = span.get(id(kids[0])), span.get(id(kids[1]))
            if left and right and lvalue_ok(kids[0]) and _scalar(kids[0], True):
                edits.append(_Edit(mine[0], mine[1], left[2], left[:2], "assign" if node["opcode"] == "=" else "compound",
                                   node["opcode"], right[:2]))
        elif kind == "UnaryOperator" and node.get("opcode") in ("++", "--") and kids:
            left = span.get(id(kids[0]))
            if left and lvalue_ok(kids[0]) and _scalar(kids[0], True):
                edits.append(_Edit(mine[0], mine[1], left[2], left[:2], "step", node["opcode"], prefix=not node.get("isPostfix")))

    def walk(node: dict, live: bool, in_function: bool):
        kind = node.get("kind")
        if kind == "FunctionDecl" and any(c.get("kind") == "CompoundStmt" for c in _inner(node)):
            in_function = True
        live = live and kind not in _SKIP_KINDS and not (kind == "VarDecl" and node.get("storageClass") == "static")
        if live and in_function:
            edit(node)
        for i, child in enumerate(_inner(node)):
            walk(child, live and not (kind == "CaseStmt" and i == 0), in_function)
    walk(ast, True, False)
    return edits


def rewrite(text: str, ast: dict, name: str, path: str, prelude: str = PRELUDE) -> tuple[str, int]:
    """The file's text with every recorded access rewritten, and how many were. `name` is the file name the recorder
    shows (its report names a line as `name:line`), `path` the one the compiler printed for the file."""
    source = text.encode("utf-8")
    edits = collect(ast, path)
    edits = sorted((e for e in edits if 0 <= e.start < e.end <= len(source)), key=lambda e: (e.start, -e.end))
    label = json.dumps(name)

    def hook(call: str, line: int) -> str:
        return f"bo_{call}(bo__p, sizeof *bo__p, {label}, {line})"

    def render(start: int, end: int, active: frozenset) -> bytes:
        out, at = [], start
        for edit in edits:
            if edit in active or edit.start < at or edit.end > end:
                continue
            inner = active | {edit}
            out.append(source[at:edit.start])
            out.append(build(edit, lambda a, b, inner=inner: render(a, b, inner)))
            at = edit.end
        out.append(source[at:end])
        return b"".join(out)

    def build(edit: _Edit, sub) -> bytes:
        lv = sub(*edit.lvalue).decode("utf-8", errors="surrogateescape").replace("\n", " ")
        head = f"({{ __auto_type bo__p = &({lv}); "
        if edit.kind == "load":
            body = f"{hook('load', edit.line)}; *bo__p; }})"
        elif edit.kind == "assign":
            rhs = sub(*edit.rhs).decode("utf-8", errors="surrogateescape").replace("\n", " ")
            body = f"*bo__p = ({rhs}); {hook('store', edit.line)}; *bo__p; }})"
        elif edit.kind == "compound":
            rhs = sub(*edit.rhs).decode("utf-8", errors="surrogateescape").replace("\n", " ")
            body = f"{hook('load', edit.line)}; *bo__p {edit.op} ({rhs}); {hook('store', edit.line)}; *bo__p; }})"
        elif edit.prefix:
            body = f"{hook('load', edit.line)}; {edit.op}*bo__p; {hook('store', edit.line)}; *bo__p; }})"
        else:
            body = (f"{hook('load', edit.line)}; __typeof__(*bo__p) bo__r = (*bo__p){edit.op}; "
                    f"{hook('store', edit.line)}; bo__r; }})")
        return (head + body).encode("utf-8", errors="surrogateescape")

    if not edits:
        return text, 0
    done = render(0, len(source), frozenset())
    return prelude + done.decode("utf-8", errors="surrogateescape"), len(edits)
