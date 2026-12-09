"""Types and sizes for the Globals tab, learned from C that already compiled.

A header's `extern s32 gScore;` or a matched function's `u8 gBuf[16];` says what a data symbol is, and the symbol
table splat made records neither (most data has no type, and a size of 0). When a function matches or is polished the
code it matched with is read for declarations of the game's data symbols, and each one gives the symbol its C type
and, where the type fixes it (`u8[16]` is 16 bytes), its size. The size lets the drawer in the Globals tab match uses
inside a table, and the type and size are shown to agents in a function's brief, which also helps functions that are
still open.

Who said so is kept (`type_source`): a type an emulator run saw or a person typed is never replaced, an agent's guess
is, because a declaration that compiled to the right bytes is better evidence than one.
"""
from __future__ import annotations

import logging
import re

from .globals_view import C_TYPE, is_placeholder_type

log = logging.getLogger(__name__)

SOURCE = "match"
# What a C type takes in bytes on the 32-bit consoles; a struct, a typedef the table doesn't know or a macro size
# gives no size (the type is still recorded).
WIDTHS = {"char": 1, "s8": 1, "u8": 1, "i8": 1, "bool": 1, "short": 2, "s16": 2, "u16": 2, "i16": 2,
          "int": 4, "long": 4, "s32": 4, "u32": 4, "i32": 4, "f32": 4, "float": 4, "size_t": 4,
          "s64": 8, "u64": 8, "i64": 8, "f64": 8, "double": 8, "OSTime": 8}
NOT_A_TYPE = {"return", "goto", "else", "case", "typedef", "break", "continue", "do", "sizeof", "if", "while", "for",
              "switch", "default", "define", "include", "void"}
QUALIFIER = r"(?:(?:const|volatile|unsigned|signed|struct|union|enum)\s+)*"
DECLARATION = re.compile(
    rf"^[ \t]*(?:(?P<extern>extern)\s+)?(?:static\s+)?(?P<type>{QUALIFIER}[A-Za-z_]\w*)(?P<stars>(?:\s*\*+)?)\s*"
    r"(?P<name>[A-Za-z_]\w*)\s*(?P<dims>(?:\[\s*\w*\s*\])*)\s*(?:=[^;]*)?;", re.M)
COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)


def declarations(text: str) -> dict[str, tuple[str, int | None]]:
    """{name: (C type, size in bytes or None)} for the variables `text` declares at its top level (an indented
    declaration is a local unless it says `extern`)."""
    found = {}
    for m in DECLARATION.finditer(COMMENTS.sub(" ", text)):
        line_start = m.group(0)
        if not m.group("extern") and line_start[:1] in " \t":
            continue
        base = " ".join(m.group("type").split())
        if base.split()[-1] in NOT_A_TYPE:
            continue
        stars = m.group("stars").count("*")
        dims = re.findall(r"\[\s*(\w*)\s*\]", m.group("dims"))
        c_type = base + (" " + "*" * stars if stars else "") + "".join(f"[{d}]" for d in dims)
        if not C_TYPE.match(c_type) or len(c_type) > 80 or is_placeholder_type(c_type):
            continue
        width = 4 if stars else WIDTHS.get(base.split()[-1])
        if base.split()[0] in ("unsigned", "signed") and len(base.split()) == 1:
            width = 4
        if width is not None and dims:
            counts = [int(d, 0) if re.fullmatch(r"(?:0[xX][0-9A-Fa-f]+|\d+)", d) else None for d in dims]
            width = None if None in counts else width * _product(counts)
        found[m.group("name")] = (c_type, width)
    return found


def _product(counts):
    total = 1
    for c in counts:
        total *= c
    return total


def record(store, project_id: int, found: dict[str, tuple[str, int | None]]) -> int:
    """Give the data symbols among `found` their type and size; how many changed."""
    if not found:
        return 0
    names = list(found)
    changed = 0
    with store.tx() as db:
        for start in range(0, len(names), 400):
            rows = db.execute(
                "SELECT name, address, size, c_type, type_source FROM symbols WHERE project_id=? AND kind<>'func' AND name IN "
                f"({','.join('?' * len(names[start:start + 400]))})", (project_id, *names[start:start + 400])).fetchall()
            for r in rows:
                c_type, width = found[r["name"]]
                if is_placeholder_type(c_type):
                    continue
                if r["type_source"] in ("user", "emulator", "sdk") and r["c_type"]:
                    new_type, new_source = r["c_type"], r["type_source"]
                else:
                    new_type, new_source = c_type, SOURCE
                new_size = r["size"] or width or 0
                if (new_type, new_source, new_size) == (r["c_type"], r["type_source"], r["size"] or 0):
                    continue
                db.execute("UPDATE symbols SET c_type=?, type_source=?, size=? WHERE project_id=? AND address=? AND kind<>'func'",
                           (new_type, new_source, new_size, project_id, r["address"]))
                changed += 1
    return changed


def learn(net, proj, fn, source: str) -> int:
    """A function matched or was polished with `source`: read its declarations, and those of the header it compiled
    against. Never raises: the match is already saved."""
    try:
        if not net.is_rom(proj):
            return 0
        unit = net._effective_unit(fn, net._unit_contexts(proj["id"]))
        found = declarations(net._context(proj["id"], unit)["header"] or "")
        found.update(declarations(source or ""))
        return record(net.project_store(proj["id"]), proj["id"], found)
    except Exception:  # noqa: BLE001 - evidence for the Globals tab, not part of judging
        log.warning("could not learn global types from %s", fn["name"], exc_info=True)
        return 0


def learn_project(net, slug: str) -> dict:
    """The same, from the project's headers and every matched function: for a project whose matches came before this
    existed. Read through the project's own store, so it is a normal write like the other tools."""
    proj = net._project(slug)
    if net.fork_slug(slug) or not net.is_rom(proj):
        return {"changed": 0}
    from . import global_polish, sdk_globals
    requeued = global_polish.requeue_incomplete(net, proj)
    store = net.project_store(proj["id"])
    found = {}
    for row in store.all("SELECT version, header FROM context_versions WHERE project_id=? ORDER BY version", proj["id"]):
        found.update(declarations(row["header"] or ""))
    for row in store.all("SELECT matched_source FROM functions WHERE project_id=? AND status='matched' AND matched_source IS NOT NULL",
                         proj["id"]):
        found.update(declarations(row["matched_source"]))
    changed = record(store, proj["id"], found)
    sdk_res = sdk_globals.apply_project(net, slug, allow_rename=True)
    return {"changed": requeued + changed + sdk_res["updated"]}


# ---------------------------------------------------------------- changing a type from the Globals drawer

ARRAY_TAIL = re.compile(r"(?:\s*\[[^\]]*\])+$")


def declaration_text(c_type: str, name: str) -> str:
    """`u8[16]` and `gBuf` -> `u8 gBuf[16]`; `struct Actor *` and `gActor` -> `struct Actor *gActor`."""
    tail = ARRAY_TAIL.search(c_type)
    dims = re.sub(r"\s+", "", tail.group(0)) if tail else ""
    base = c_type[:tail.start()] if tail else c_type
    base = base.rstrip()
    return f"{base}{'' if base.endswith('*') else ' '}{name}{dims}"


def rewrite(text: str, name: str, c_type: str) -> tuple[str, int]:
    """`text` with each top-level (or `extern`) declaration of `name` given `c_type`, and how many it changed. The
    declaration's other words (`extern`, `static`, an initializer) stay as they were; qualifiers such as `const` are part of
    the type, so write them in it."""
    spans = []
    for m in DECLARATION.finditer(text):
        if m.group("name") != name or (not m.group("extern") and m.group(0)[:1] in " \t"):
            continue
        spans.append((m.start("type"), m.end("dims")))
    for start, end in reversed(spans):
        text = text[:start] + declaration_text(c_type, name) + text[end:]
    return text, len(spans)


def change_type(net, slug: str, name: str, c_type: str, log) -> dict:
    """Give one data symbol another C type everywhere it is declared (every header, every matched source, and the open
    functions' best attempts), after proving that every matched function that uses it still matches. Refused, with
    the functions it breaks, otherwise: nothing is saved then.

    Only the functions that use the global are rebuilt (its relocations name its address, or their C mentions its
    name): another function's code cannot change with this declaration. One that already failed before the edit is
    not blamed for it."""
    import json
    import time

    from ..network import NetworkError

    c_type = " ".join(c_type.split())
    if is_placeholder_type(c_type):
        raise NetworkError(
            f"`{c_type}` is an m2c placeholder, not a real C type: write a real type "
            "like `s32`, `u8[16]`, or `struct Actor *`."
        )
    if not c_type or len(c_type) > 80 or not C_TYPE.match(c_type):
        raise NetworkError(f"`{c_type}` is not a C type: write it as in a declaration, like `s32`, `u8[16]`, `struct Actor *`")
    proj = net._project(slug)
    if net.fork_slug(slug) or not net.is_rom(proj):
        raise NetworkError("Types are changed for ROM projects; this project's headers hold its types: use edit_file")
    store = net.project_store(proj["id"])
    sym = store.one("SELECT name, address, size FROM symbols WHERE project_id=? AND name=? AND kind<>'func'", proj["id"], name)
    if sym is None:
        raise NetworkError(f"`{name}` is not a data symbol of this game")
    agent, _ = net.local_agent("you")
    progress = getattr(log, "progress", None) or (lambda _: None)
    word = re.compile(rf"\b{re.escape(name)}\b")
    low, high = sym["address"], sym["address"] + (sym["size"] or 1)
    new_width = declarations(declaration_text(c_type, name) + ";").get(name, (None, None))[1]
    for _ in range(3):
        units = net._unit_contexts(proj["id"])
        current = {u: net._context(proj["id"], u) for u in ({""} | units)}
        headers = {}
        for u, ctx in current.items():
            text, n = rewrite(ctx["header"] or "", name, c_type)
            if n and text != ctx["header"]:
                headers[u] = text
        matched = store.all("SELECT * FROM functions WHERE project_id=? AND status='matched'", proj["id"])
        sources = {}
        for r in matched:
            text, n = rewrite(r["matched_source"] or "", name, c_type)
            if n and text != r["matched_source"]:
                sources[r["id"]] = text

        def uses(r):
            if r["id"] in sources or word.search(r["matched_source"] or ""):  # noqa: B023  called within this pass of the loop
                return True
            try:
                return any(len(x) > 2 and isinstance(x[2], int) and low <= x[2] < high for x in json.loads(r["relocs"] or "[]"))
            except ValueError:
                return False

        def header_for(fn):
            u = net._effective_unit(fn, units)  # noqa: B023  called within this pass of the loop
            return headers.get(u, current[u]["header"])  # noqa: B023  called within this pass of the loop

        affected = [r for r in matched if uses(r)] if (headers or sources) else []
        broken = []
        if affected:
            progress({"phase": f"Checking the {len(affected)} matched functions that use {name}", "done": 0, "total": len(affected)})
            broken = net.regression_test(proj, None, sources=sources, only=affected, header_for=header_for,
                                         progress=progress)
        if broken:  # one that fails as it is isn't broken by this
            names = {n for n, _ in broken}
            before = {n for n, _ in net.regression_test(
                proj, None, only=[r for r in affected if r["name"] in names],
                header_for=lambda fn: current[net._effective_unit(fn, units)]["header"])}  # noqa: B023  called within this pass of the loop
            broken = [(n, why) for n, why in broken if n not in before]
        if broken:
            listing = "\n".join(f"- {n}: {why}" for n, why in broken[:10])
            raise NetworkError(f"Changing {name} to `{c_type}` breaks {len(broken)} matched function(s), so nothing was changed:\n{listing}")
        message = f"change the type of {name} to {c_type}"
        with store.tx() as db:
            count = db.execute("SELECT COUNT(*) AS n FROM functions WHERE project_id=? AND status='matched'", (proj["id"],)).fetchone()["n"]
            if count != len(matched) or any(net._latest_version(db, proj["id"], u) != current[u]["version"] for u in headers):
                continue  # something changed while it was checked: read again and re-check
            for u, text in headers.items():
                version = net._next_version(db, proj["id"])
                db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                           "VALUES(?,?,?,?,?,?,?)", (proj["id"], version, text, agent.id, message, time.time(), u))
            for fid, text in sources.items():
                db.execute("UPDATE functions SET matched_source=?, best_source=? WHERE id=?", (text, text, fid))
            for r in db.execute("SELECT id, best_source FROM functions WHERE project_id=? AND status='open' AND best_source IS NOT NULL",
                                (proj["id"],)).fetchall():
                text, n = rewrite(r["best_source"], name, c_type)
                if n:
                    db.execute("UPDATE functions SET best_source=? WHERE id=?", (text, r["id"]))
            db.execute("UPDATE symbols SET c_type=?, type_source='user', size=COALESCE(?, size) WHERE project_id=? AND address=? AND kind<>'func'",
                       (c_type, new_width, proj["id"], sym["address"]))
            net._event(db, proj["id"], agent.id, "context", f"{message} ({len(headers)} header(s), {len(sources)} matched source(s))")
        net.progress.sync(slug, force=True)
        return {"changed_headers": len(headers), "changed_sources": len(sources), "checked": len(affected), "type": c_type,
                "message": f"✅ {name} is `{c_type}`; {len(affected)} matched function(s) that use it still match."
                           if affected else f"✅ {name} is recorded as `{c_type}`; no header or matched code declared it, so nothing needed checking."}
    raise NetworkError("The project is changing heavily right now; try again.")
