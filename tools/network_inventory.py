#!/usr/bin/env python3
"""Inventory of the app's shared-state layer (Network, Store and the engine mixins) for the Rust port.

    python tools/network_inventory.py            # prints the summary counts
    python tools/network_inventory.py --json F   # every method as JSON
    python tools/network_inventory.py --table F  # the per-method markdown table (docs/network_inventory_table.md)

For each method it measures, from the source (AST, not guesses): its size, the tables its SQL touches (read or write), the locks
and transactions it takes, the in-process state it keeps, whether it needs the host's compiler/ROM, who calls it (rooms, agents,
GUI, deep search, sweeps, internal) and what the Rust gateway already does with the same tables. Methods inherit the signals of the
`self.` methods they call (a fixed point), so `claim_row` is judged by everything it reaches, with the reason named.

Classes (see docs/RUST_NETWORK_INVENTORY.md):
  a  pure database logic: SQL and rules only, portable against the same schema
  b  needs the host's ROM/compiler/judge/sandbox (compile, link, verify, subprocesses)
  c  needs Python-only or in-process state (caches, threads, locks held across calls, GUI events)
  d  mixed: database logic plus b and/or c (the part that is which is listed)
  p  pure computation with no database and no host dependency (formatting, ranking): portable, no schema involved
"""
from __future__ import annotations

import argparse
import ast
import collections
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "decompnet"
GATEWAY = ROOT / "gateway" / "src"

FAMILY = [  # (file, class): the shared-state layer an app's engine is made of
    ("network.py", "Network"),
    ("store.py", "Store"),
    ("app/engine/core.py", "Core"),
    ("app/engine/judging.py", "JudgeMixin"),
    ("app/engine/editing.py", "EditMixin"),
    ("app/engine/importing.py", "ImportMixin"),
    ("app/engine/rooms.py", "RoomMixin"),
    ("app/engine/briefs.py", "BriefMixin"),
    ("app/engine/autopilot.py", "AutopilotMixin"),
    ("app/engine/compilers.py", "CompilerMixin"),
    ("app/engine/gui.py", "GuiMixin"),
    ("app/engine/layouts.py", "LayoutMixin"),
]

FAMILY_MODULES = {'network', 'store', 'core', 'judging', 'editing', 'importing', 'rooms', 'briefs', 'autopilot', 'compilers', 'gui', 'layouts', 'engine'}

# Names that mean "this needs the host's machine": toolchains, the ROM, sandboxes, processes.
HOST_NAMES = {
    "compiler", "compiler_processes", "scoring", "elfobj", "subprocess", "capstone", "toolchains", "sandbox",
    "rom_match", "splat", "objdiff", "wibo", "wine", "m2cfix", "Popen", "judge_object", "mips_link", "direct_gcc",
}  # (`limits` is the memory-cap helper for heavy tools: it only matters inside a compile, which is flagged by `compiler`)
HOST_CALLS = {
    "_compile", "_compile_batch", "_compile_parallel_batch", "_attempt_compilation", "_evaluate", "compile_and_diff", "line_object",
    "compiled_ahead", "_compare_candidate", "_score_candidate", "run_compiler", "compile_unit", "link_unit",
}
HARD_STATE = {"threading", "Lock", "RLock", "Event", "Condition", "ThreadPoolExecutor", "queue", "contextvars"}  # threads and locks held in this process
SOFT_STATE = {"lru_cache", "cache", "__dict__.setdefault"}  # memo caches: a Rust writer would leave them stale (an invalidation concern, not a blocker)
GUI_CALLS = {"emit", "publish", "broadcast", "notify", "toast", "_event"}

WRITE_SQL = re.compile(r"(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|REPLACE\s+INTO|UPDATE|DELETE\s+FROM)\s+([a-z_][a-z0-9_]*)", re.I)
READ_SQL = re.compile(r"\b(?:FROM|JOIN)\s+([a-z_][a-z0-9_]*)", re.I)


def schema_tables() -> set[str]:
    names = set()
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8", errors="replace")
        names.update(m.group(1) for m in re.finditer(r"CREATE\s+(?:VIRTUAL\s+)?TABLE(?:\s+IF\s+NOT\s+EXISTS)?\s+([a-z_][a-z0-9_]*)", text, re.I))
    return names


def gateway_tables() -> tuple[set[str], set[str]]:
    """(tables the Rust gateway writes, tables it reads) in the APP's schema, from its SQL text outside test modules.

    hosted.rs is left out: it serves a separate feature (shared projects for remote agents) with its own tables that merely share names
    (`claims`, `notes`) with the app's. Test fixtures (after `#[cfg(test)]`) are left out too.
    """
    wrote, read = set(), set()
    for path in sorted(GATEWAY.rglob("*.rs")):
        if path.name == "hosted.rs":
            continue
        text = path.read_text(encoding="utf-8", errors="replace").split("#[cfg(test)]")[0]
        for m in re.finditer(r"(?:INSERT(?:\s+OR\s+\w+)?\s+INTO|UPDATE|DELETE\s+FROM|REPLACE\s+INTO)\s+([a-z_][a-z0-9_]*)", text, re.I):
            wrote.add(m.group(1).lower())
        for m in re.finditer(r"(?:FROM|JOIN)\s+([a-z_][a-z0-9_]*)", text, re.I):
            read.add(m.group(1).lower())
    known = schema_tables()
    return wrote & known, read & known


def category(path: str) -> str:
    p = path.replace("\\", "/")
    name = p.rsplit("/", 1)[-1]
    if "collab" in p or "/room" in p or name.startswith(("room_", "deep_room", "forkroom", "hosted_rooms")) or p.endswith("engine/rooms.py"):
        return "rooms"
    if name in ("tools.py", "tool_policy.py", "manual_mcp.py") or "mcp" in name or name.startswith("agent") or "/agents/" in p:
        return "agents"
    if "/routes/" in p or p.endswith("engine/gui.py") or "/static/" in p or name.startswith(("gui", "window", "view_", "overview")):
        return "gui"
    if "sweep" in name:
        return "sweeps"
    if name.startswith(("deep_", "permute", "permuter", "drafts", "draft_")) or "permut" in name:
        return "deep"
    if p.startswith("app/engine/") or name in ("network.py", "store.py"):
        return "internal"
    return "other"


def method_calls(fn: ast.AST) -> tuple[set[str], set[str], set[str]]:
    """(self.method names called, other attribute call names, bare names used) in a method body."""
    selfcalls, attrcalls, names = set(), set(), set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute):
                if isinstance(f.value, ast.Name) and f.value.id == "self":
                    selfcalls.add(f.attr)
                else:
                    attrcalls.add(f.attr)
        elif isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            names.add(node.value.id)
    return selfcalls, attrcalls, names


def strings(fn: ast.AST) -> list[str]:
    out = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and len(node.value) > 8:
            out.append(node.value)
    return out


def import_map(tree: ast.AST) -> dict[str, str]:
    """name -> app module for the relative imports in `tree` (`from . import x`, `from .app.y import z`, `from ..w import v`)."""
    out: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level:
            base = (node.module or "").split(".")[-1]
            for alias in node.names:
                out[alias.asname or alias.name] = alias.name if not node.module else base
    return out


def analyse(tables_known: set[str]) -> list[dict]:
    methods: dict[str, dict] = {}
    order: list[str] = []
    for rel, cls in FAMILY:
        path = SRC / rel
        if not path.exists():
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        top_imports = import_map(tree)
        for node in tree.body:
            if not (isinstance(node, ast.ClassDef) and node.name == cls):
                continue
            for fn in node.body:
                if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                key = f"{cls}.{fn.name}"
                selfcalls, attrcalls, names = method_calls(fn)
                imports = {**top_imports, **import_map(fn)}
                modules = sorted({imports[n] for n in names if n in imports and imports[n] not in FAMILY_MODULES})
                reads, writes = set(), set()
                for text in strings(fn):
                    for m in WRITE_SQL.finditer(text):
                        if m.group(1).lower() in tables_known:
                            writes.add(m.group(1).lower())
                    for m in READ_SQL.finditer(text):
                        table = m.group(1).lower()
                        if table in tables_known and not re.search(r"DELETE\s+FROM\s+" + table + r"\b", text, re.I):
                            reads.add(table)
                src_text = ast.unparse(fn)
                locks = sorted(
                    {w for w in ("store.tx", "store.read", "_lock", "RLock", "Lock(", "flock", "BEGIN IMMEDIATE", "begin_immediate", "with_retry", "claim_lock")
                     if w in src_text}
                )
                hard = sorted(
                    {n for n in names if n in HARD_STATE}
                    | {a for a in re.findall(r"self\.(_[a-z_]*(?:locks?|threads?))\b", src_text)}
                )
                soft = sorted(
                    {n for n in names if n in SOFT_STATE}
                    | {a for a in re.findall(r"self\.(_[a-z_]+(?:cache|memo|owners|slugs|cooling|known|seen|pending|generation)s?)\b", src_text)}
                    | ({"__dict__.setdefault"} if "__dict__.setdefault" in src_text else set())
                )
                host = sorted(({n for n in names if n in HOST_NAMES}) | {c for c in attrcalls if c in HOST_NAMES}
                              | {imports[n] for n in names if n in imports and imports[n] in HOST_NAMES})  # `from .compiler import compile_source`
                gui = sorted({c for c in attrcalls if c in GUI_CALLS})
                methods[key] = {
                    "key": key, "class": cls, "name": fn.name, "file": rel, "line": fn.lineno, "lines": fn.end_lineno - fn.lineno + 1,
                    "reads": sorted(reads), "writes": sorted(writes), "locks": locks, "state": hard, "soft": soft, "modules": modules, "host": host, "gui": gui,
                    "uses_store": ("store" in names or "self.store" in src_text or "payloads" in src_text or "sql" in src_text.lower()) and True,
                    "selfcalls": sorted(selfcalls),
                }
                order.append(key)
    by_name = collections.defaultdict(list)
    for key, m in methods.items():
        by_name[m["name"]].append(key)
    # Fixed point: a method inherits what the self-methods it calls need.
    for key in order:
        m = methods[key]
        m["t_modules"] = set(m["modules"])
        m["t_reads"], m["t_writes"], m["t_host"], m["t_state"], m["t_gui"], m["t_soft"] = (set(m["reads"]), set(m["writes"]), set(m["host"]), set(m["state"]), set(m["gui"]), set(m["soft"]))
        m["via"] = {}
    changed = True
    while changed:
        changed = False
        for key in order:
            m = methods[key]
            for callee_name in m["selfcalls"]:
                for ck in by_name.get(callee_name, ()):
                    c = methods[ck]
                    for field in ("t_reads", "t_writes", "t_host", "t_state", "t_gui", "t_soft", "t_modules"):
                        new = c[field] - m[field]
                        if new:
                            m[field] |= new
                            changed = True
                            m["via"].setdefault(callee_name, set()).update(new)
                    if callee_name in HOST_CALLS and not m["t_host"] >= {"compiler"}:
                        m["t_host"].add("compiler")
                        changed = True
    return [methods[k] for k in order]


def callers() -> dict[str, dict[str, int]]:
    """attribute name -> {category: count} over every `x.name` use in the app (one AST pass per file)."""
    counts: dict[str, dict[str, int]] = collections.defaultdict(lambda: collections.defaultdict(int))
    for path in sorted(SRC.rglob("*.py")):
        rel = str(path.relative_to(SRC))
        cat = category(rel)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute):
                counts[node.attr][cat] += 1
    return counts


def classify(m: dict, gw_write: set[str]) -> tuple[str, str]:
    db = bool(m["t_reads"] or m["t_writes"])
    host = bool(m["t_host"])
    state = bool(m["t_state"] or m["t_gui"])
    reasons = []
    if host:
        reasons.append("host:" + ",".join(sorted(m["t_host"])[:3]))
    if state:
        reasons.append("state:" + ",".join(sorted(m["t_state"] | m["t_gui"])[:3]))
    if db and not host and not state:
        return "a", "database only"
    if db and (host or state):
        return "d", "; ".join(reasons)
    if host:
        return "b", "; ".join(reasons)
    if state:
        return "c", "; ".join(reasons)
    return "p", "no database, no host dependency"


def build() -> list[dict]:
    tables = schema_tables()
    gw_write, gw_read = gateway_tables()
    rows = analyse(tables)
    users = callers()
    for m in rows:
        cls, why = classify(m, gw_write)
        m["kind"] = cls
        m["why"] = why
        m["callers"] = dict(users.get(m["name"], {}))
        m["gateway"] = {t: ("W" if t in gw_write else "R" if t in gw_read else "-") for t in sorted(m["t_reads"] | m["t_writes"])}
        for field in ("t_reads", "t_writes", "t_host", "t_state", "t_gui", "t_soft", "t_modules"):
            m[field] = sorted(m[field])
        m["via"] = {k: sorted(v) for k, v in m["via"].items()}
        del m["selfcalls"]
    return rows


def summary(rows: list[dict]) -> str:
    kinds = collections.Counter(m["kind"] for m in rows)
    lines = collections.defaultdict(int)
    for m in rows:
        lines[m["kind"]] += m["lines"]
    out = ["class  methods  lines", *(f"{k:>5}  {kinds[k]:>7}  {lines[k]:>5}" for k in "abcdp" if kinds[k])]
    out.append(f"total  {len(rows):>7}  {sum(lines.values()):>5}")
    return "\n".join(out)


def table(rows: list[dict]) -> str:
    head = "| method | file:line | lines | class | why | tables written | tables read | locks | process caches | other app modules reached | callers | gateway |\n|---|---|---|---|---|---|---|---|---|---|---|---|\n"
    body = []
    for m in rows:
        callers_text = ", ".join(f"{k} {v}" for k, v in sorted(m["callers"].items(), key=lambda kv: -kv[1]))
        gw = ", ".join(f"{t}:{s}" for t, s in m["gateway"].items() if s != "-")
        body.append(
            f"| `{m['key']}` | {m['file']}:{m['line']} | {m['lines']} | {m['kind']} | {m['why']} | {', '.join(m['t_writes'])} | "
            f"{', '.join(r for r in m['t_reads'] if r not in m['t_writes'])} | {', '.join(m['locks'])} | {', '.join(m['t_soft'])} | {', '.join(m['t_modules'])} | {callers_text} | {gw} |"
        )
    return head + "\n".join(body) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json")
    parser.add_argument("--table")
    args = parser.parse_args()
    rows = build()
    if args.json:
        Path(args.json).write_text(json.dumps(rows, indent=1), encoding="utf-8")
    if args.table:
        Path(args.table).write_text(
            "# Network layer: every method (generated by `tools/network_inventory.py --table`)\n\n"
            "Classes: a database only, b needs the host's compiler/ROM, c in-process state, d database plus b/c, p pure computation. "
            "`tables written/read` include what the `self.` methods it calls touch. Gateway: `W` the gateway writes the table, "
            "`R` only reads it.\n\n" + table(rows),
            encoding="utf-8",
        )
    print(summary(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
