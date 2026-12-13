"""Which folder of the exported source a function's C goes in (ROM mode).

The rebuildable export (rom/export.py) writes each matched function to its own file, `src/<segment>/<name>.c`. A
person or a polishing agent can file a function in a folder of its own instead (`src/audio/sfx/<name>.c`), so the
exported tree reads like a game's source rather than one folder per segment. Only the folder changes: the function
still compiles alone, so the judge sees the same object. Joining several functions into one file is later work
(ROADMAP.md). Project-mode games keep the files their own project has.
"""
from __future__ import annotations

import re

from ..network import NetworkError

_PART = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]*$")


def normalise(folder: str) -> str:
    """A folder under `src/`, as `a/b`; empty means the segment's folder. Refuses what could leave `src/`."""
    text = (folder or "").strip().replace("\\", "/").strip("/")
    if text.startswith("src/"):
        text = text[4:]
    if not text:
        return ""
    parts = [p for p in text.split("/") if p]
    bad = [p for p in parts if p in (".", "..") or not _PART.match(p)]
    if bad:
        raise NetworkError(f"'{folder}' isn't a folder name the export can use: use letters, digits, '_', '-' and '.', "
                           "with '/' between folders (for example audio/sfx)")
    if len(parts) > 8 or len(text) > 200:
        raise NetworkError(f"'{folder}' is too deep or too long for a source folder: keep it under 8 levels")
    return "/".join(parts)


def folder_of(fn) -> str:
    return (fn["source_folder"] if "source_folder" in fn.keys() else None) or ""


def in_use(store, pid, limit=40) -> list[tuple[str, int]]:
    """The folders already in use and how many functions each holds, most used first."""
    return [(r["source_folder"], r["n"]) for r in store.all(
        "SELECT source_folder, COUNT(*) AS n FROM functions WHERE project_id=? AND source_folder IS NOT NULL "
        "GROUP BY source_folder ORDER BY n DESC, source_folder LIMIT ?", pid, limit)]


def listing(store, pid) -> str:
    """One line for agents: reuse these folders before making up another for the same thing."""
    used = in_use(store, pid)
    if not used:
        return "No source folders yet: pick short ones by subsystem (audio, player, gfx/dl)."
    return ("Source folders in use (reuse one that fits before making a new one): "
            + ", ".join(f"{folder} ({n})" for folder, n in used) + ".")


def set_folder(net, slug: str, name: str, folder: str) -> str:
    """File a function in `folder` (empty: back to its segment's folder); the next export writes it there."""
    if net.fork_slug(slug):
        raise NetworkError("source folders are for ROM projects: a forked project keeps the files of its own repository")
    clean = normalise(folder)
    fn = net._function(name, slug)
    store = net.project_store(fn["project_id"])
    with store.tx() as db:
        db.execute("UPDATE functions SET source_folder=? WHERE id=?", (clean or None, fn["id"]))
    where = f"src/{clean}/" if clean else "its segment's folder"
    return f"{fn['name']} is filed in {where}; the next export writes its C there.\n{listing(store, fn['project_id'])}"
