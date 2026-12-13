"""File polished functions: a helper task that sorts a ROM project's polished functions into source folders.

Projects polished before functions had folders (app/source_folders.py) have hundreds of named, described functions
all exported under `src/<segment>/`. Filing one changes only where the export writes its C, never its code, so this
helper doesn't compile or judge: it reads names, descriptions and where each function's neighbours went, and files
them in batches. Functions next to each other in the ROM usually came from one original source file, so the
neighbours' folders are the strongest hint. Any model will do; a cheap one is enough.
"""
from __future__ import annotations

import json

from ..network import NetworkError
from . import source_folders

TASK = "filing"
TOOLS = frozenset({"project_info", "list_unfiled", "set_source_folders", "set_source_folder", "get_function", "guide"})
REQUIRED = frozenset({"project_info", "list_unfiled", "set_source_folders"})
BATCH = 40
PROMPT = (
    "You are a decompdecomp helper sorting the polished functions of {title}, a game the user owns, into source "
    "folders, so its exported C reads like a game's source tree (src/audio/sfx/..., src/player/...). The game's code "
    "is private: never publish it. Filing changes only where a function's C is written, never its code.\n"
    "Loop: call list_unfiled() for a batch: each function's name, address and description, the folders its "
    "neighbours in the ROM went in, and the folders already in use. Functions next to each other usually came from "
    "one original source file, so follow the neighbours unless the name and description clearly say otherwise. "
    "Reuse existing folders; make a new one only for a subsystem none fits, short and lower-case (audio, player, "
    "gfx/dl, libultra). Then call set_source_folders with a JSON object mapping each function to its folder; leave "
    "out a function you can't place yet (read it with get_function if the description isn't enough). Do up to {count} "
    "batches, then end; when list_unfiled says nothing is left, end the session."
)


def _project(net, slug: str):
    if net.fork_slug(slug):
        raise NetworkError("Filing functions into folders is for ROM projects: a forked project keeps its own files.")
    proj = net._project(slug)
    if not net.is_rom(proj):
        raise NetworkError("Filing functions into folders is for ROM projects.")
    return proj


_UNFILED = ("FROM functions WHERE project_id=? AND readable=1 AND status='matched' "
            "AND (source_folder IS NULL OR source_folder='')")


def left(net, slug: str) -> int:
    proj = _project(net, slug)
    return net.project_store(proj["id"]).one(f"SELECT COUNT(*) AS n {_UNFILED}", proj["id"])["n"]


def configure(net, slug, options, count):
    if options.get("task") != TASK:
        return options
    if not left(net, slug):
        raise ValueError("Every polished function in this project is already filed in a source folder.")
    return options


def bind(net, session, agent):
    if session.options.get("task") == TASK:
        net.__dict__.setdefault("_filing_agents", {})[agent.id] = session


def scope(net, agent):
    return getattr(net, "_filing_agents", {}).get(agent.id) if agent is not None else None


def guard(net, agent, slug, name, args):
    if scope(net, agent) and name not in TOOLS:
        raise NetworkError(f"Filing helpers sort functions into source folders: {name} isn't one of their tools.")


def _neighbours(store, pid, vram: int, span: int = 3) -> list[str]:
    """The folders of the nearest filed functions before and after this one, by address."""
    rows = store.all("SELECT source_folder FROM functions WHERE project_id=? AND source_folder IS NOT NULL AND vram<? "
                     "ORDER BY vram DESC LIMIT ?", pid, vram, span)
    rows += store.all("SELECT source_folder FROM functions WHERE project_id=? AND source_folder IS NOT NULL AND vram>? "
                      "ORDER BY vram LIMIT ?", pid, vram, span)
    seen = []
    for r in rows:
        if r["source_folder"] not in seen:
            seen.append(r["source_folder"])
    return seen


def list_unfiled(net, slug: str, limit: int = BATCH) -> str:
    """A batch of polished functions with no folder, in address order, with what helps place them."""
    proj = _project(net, slug)
    pid, store = proj["id"], net.project_store(proj["id"])
    limit = max(1, min(int(limit or BATCH), 100))
    total = left(net, slug)
    if not total:
        return "Nothing left: every polished function is filed. End the session."
    rows = store.all(f"SELECT name, vram, description {_UNFILED} ORDER BY vram LIMIT ?", pid, limit)
    lines = [f"{total} polished functions have no folder; here are {len(rows)} in address order.",
             source_folders.listing(store, pid), ""]
    for r in rows:
        near = _neighbours(store, pid, r["vram"] or 0)
        lines.append(f"- {r['name']} @ {r['vram'] or 0:#010x}"
                     + (f" neighbours: {', '.join(near)}" if near else "")
                     + f": {r['description'] or '(no description)'}")
    lines.append('\nFile them with set_source_folders(folders=\'{"name": "folder", ...}\').')
    return "\n".join(lines)


def set_many(net, agent, slug: str, folders: str) -> str:
    """File several functions at once from a JSON object of name to folder."""
    _project(net, slug)
    try:
        wanted = json.loads(folders) if isinstance(folders, str) else folders
    except json.JSONDecodeError as error:
        raise NetworkError(f"folders must be a JSON object mapping function names to folders: {error}") from None
    if not isinstance(wanted, dict) or not wanted:
        raise NetworkError('folders must be a JSON object such as {"func_80001000": "audio"}')
    if len(wanted) > 100:
        raise NetworkError("file at most 100 functions per call")
    clean = {name: source_folders.normalise(str(folder)) for name, folder in wanted.items()}  # refuses bad ones first
    filed, missing = 0, []
    for name, folder in clean.items():
        try:
            fn = net._function(name, slug)
        except NetworkError:
            missing.append(name)
            continue
        store = net.project_store(fn["project_id"])
        with store.tx() as db:
            db.execute("UPDATE functions SET source_folder=? WHERE id=?", (folder or None, fn["id"]))
            if agent is not None:
                net._event(db, fn["project_id"], agent.id, "source_folder", f"{fn['name']} -> {folder or '-'}")
        filed += 1
    proj = net._project(slug)
    answer = f"Filed {filed} function{'s' * (filed != 1)}; {left(net, slug)} polished functions still have no folder."
    if missing:
        answer += f" Not found (check the names): {', '.join(missing[:10])}."
    return answer + "\n" + source_folders.listing(net.project_store(proj["id"]), proj["id"])


def prompt(net, session) -> str:
    from .agent_startup import project_facts
    title = project_facts(net, session.slug).get("title") or session.slug
    text = PROMPT.format(title=title, count=session.options.get("per_session", 8))
    if wish := net.instructions(session.slug):
        text += f"\nThe user's instructions for this project (they come first):\n{wish}\n"
    return text
