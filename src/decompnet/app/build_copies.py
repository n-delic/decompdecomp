"""Matches a full repository's build already holds, so its progress save doesn't keep a second copy.

A full decompilation repository (app/rebuildable_repository.py) keeps the game's source in its root `src/`, written
by Sync to Git repository (app/repository_sync.py), and the app's save nested in `progress/`. That save used to hold
every matched function's C again in `progress/src/`: two copies of each, one of them in no folder at all. Now the
save keeps only what the build doesn't hold yet: drafts in `best/`, and a match until the sync has put that same C in
the build. A match the build holds is listed in the save's manifest with `build`, its path in the repository, and
read from there when a project is restored or a progress commit is pulled.

The rule is safe in one direction only, on purpose: the build's copy counts only when it is the same C as the
project's match (the sync's two lines of wrapping aside), so a match the sync hasn't added, a newer re-match, or a
file someone edited in the build keeps its copy in `progress/src/`.
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

_WRAP = re.compile(r'\A#include "decompdecomp_sync_[0-9a-f]+\.h"\n#line 1 "func\.c"\n')
_SYNC_HEADER = re.compile(r'"decompdecomp_sync_[0-9a-f]+\.h"')
_lock = threading.Lock()
_index_cache: dict[str, tuple] = {}
_same_cache: dict[tuple, bool] = {}


def root_of(folder) -> Path | None:
    """The full repository a progress folder is nested in, or None (a save of its own keeps every match)."""
    if folder is None:
        return None
    folder = Path(folder)
    if folder.name != "progress":
        return None
    from . import rebuildable_repository
    root = folder.parent
    return root if rebuildable_repository.full(root) else None


def strip(text: str) -> str:
    """A build file's C as the project holds it: without the sync's include of its header and `#line`."""
    text = _WRAP.sub("", text, count=1)
    return _SYNC_HEADER.sub('"context.h"', text)


def index(root: Path) -> dict[str, str]:
    """Function name -> its file in the build (build.json's `c`, else its segment's folder), for files that exist."""
    manifest = root / "build.json"
    try:
        info = manifest.stat()
    except OSError:
        return {}
    key = (info.st_mtime_ns, info.st_size)
    with _lock:
        cached = _index_cache.get(os.fspath(root))
    if cached and cached[0] == key:
        return cached[1]
    try:
        functions = json.loads(manifest.read_text(encoding="utf-8")).get("functions") or []
    except (OSError, ValueError):
        return {}
    found = {}
    for fn in functions:
        if not isinstance(fn, dict) or not isinstance(fn.get("name"), str):
            continue
        relative = fn.get("c") or (f"src/{fn['seg']}/{fn['name']}.c" if fn.get("seg") else None)
        if isinstance(relative, str) and relative.startswith("src/") and ".." not in relative.split("/"):
            found[fn["name"]] = relative
    with _lock:
        _index_cache[os.fspath(root)] = (key, found)
    return found


def read(root: Path, relative: str) -> str | None:
    """The project's C of a build file, or None when it isn't there (or the path leaves the build's src/)."""
    parts = relative.split("/") if isinstance(relative, str) else []
    if not parts or parts[0] != "src" or ".." in parts or "" in parts or "\\" in relative:
        return None
    try:
        return strip((root / relative).read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return None


def same(build_text: str | None, source: str | None) -> bool:
    return build_text is not None and source is not None and build_text.rstrip("\n") == source.rstrip("\n")


def fingerprint(row) -> tuple:
    """What changes when a match's C does, without reading its (possibly packed) text."""
    return (row["matched_at"], row["fp_length"], row["fp_head"], row["fp_tail"])


def in_build(net, pid: int, root: Path | None) -> dict[str, str]:
    """Matched function name -> its build path, for each match whose C the build already holds unchanged."""
    if root is None:
        return {}
    files = index(root)
    if not files:
        return {}
    store = net.project_store(pid)
    rows = store.all("SELECT name, matched_at, length(matched_source) AS fp_length, "
                     "substr(matched_source, 1, 64) AS fp_head, substr(matched_source, -64) AS fp_tail "
                     "FROM functions WHERE project_id=? AND status='matched' AND matched_source IS NOT NULL "
                     "AND matched_source != ''", pid)
    answer, unknown = {}, {}
    for row in rows:
        relative = files.get(row["name"])
        if relative is None:
            continue
        try:
            info = os.stat(root / relative)
        except OSError:
            continue
        key = (os.fspath(root), pid, row["name"], relative, info.st_mtime_ns, info.st_size, fingerprint(row))
        with _lock:
            known = _same_cache.get(key)
        if known is None:
            unknown[row["name"]] = (relative, key)
        elif known:
            answer[row["name"]] = relative
    if unknown:
        from .saves import _function_rows
        names = sorted(unknown)
        for start in range(0, len(names), 400):
            for row in _function_rows(net, pid, sources=True, names=names[start:start + 400]):
                relative, key = unknown[row["name"]]
                result = same(read(root, relative), row["matched_source"])
                with _lock:
                    if len(_same_cache) > 200_000:
                        _same_cache.clear()
                    _same_cache[key] = result
                if result:
                    answer[row["name"]] = relative
    return answer
