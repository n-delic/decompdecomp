"""Descriptions of known SDK functions, applied to every project that has them.

Each console can ship a TOML catalog (`Console.sdk_functions_table`) of its SDK's functions: a name, the library it
comes from and a plain-English description of what it does. A project's function gets that description once it
is known to be that SDK function: named after it (library detection's rename, debug symbols, splat) or carrying
the identity library detection proved (`meta.sdk_identity`). Polishing agents then don't spend tokens describing
`osCreateThread` again in every game, and the function drawer and get_function say what it is from the start.

A description an agent wrote (`description_source` 'agent', app/readable.py) is never replaced; one this catalog
wrote is refreshed when the catalog changes. Only the stored description is set: the function's C is left alone,
so nothing here is judged or can change a match.
"""

from __future__ import annotations

import json
import logging
import tomllib
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

SOURCE = "sdk"


@dataclass(frozen=True)
class Entry:
    name: str
    library: str
    description: str


_CACHE: dict[tuple[str, float], dict[str, Entry]] = {}


def load_catalog(console) -> dict[str, Entry]:
    """The console's SDK function catalog by name (aliases included), cached until the file changes; {} if none."""
    table = getattr(console, "sdk_functions_table", "") or ""
    path = Path(table) if table else None
    if path is None or not path.is_file():
        return {}
    key = (str(path), path.stat().st_mtime)
    if (cached := _CACHE.get(key)) is not None:
        return cached
    out: dict[str, Entry] = {}
    for name, item in (tomllib.loads(path.read_text(encoding="utf-8")).get("functions") or {}).items():
        text = " ".join(str(item.get("description") or "").split())
        if not text:
            continue
        entry = Entry(str(name), str(item.get("library") or "sdk"), text)
        out[entry.name] = entry
        for alias in item.get("aliases") or ():
            out.setdefault(str(alias), entry)
    _CACHE[key] = out
    return out


def _identity_names(meta: str | None) -> list[str]:
    """The SDK name library detection proved for a function, whatever its current name is."""
    try:
        hint = json.loads(meta or "{}").get("sdk_identity")
    except (ValueError, AttributeError):
        return []
    if isinstance(hint, str):
        return [hint]
    if isinstance(hint, dict) and len(hint.get("names") or []) == 1:
        return [str(hint["names"][0])]
    return []


def lookup(catalog: dict[str, Entry], name: str, meta: str | None = None) -> Entry | None:
    for candidate in [name, *_identity_names(meta)]:
        if candidate in catalog:
            return catalog[candidate]
    return None


def apply_project(net, slug: str) -> int:
    """Give each of the project's known SDK functions its catalog description; how many changed."""
    try:
        proj = net.project_row(slug)
        catalog = load_catalog(net.console(proj))
    except Exception:  # noqa: BLE001 - metadata stamping must never fail an import or a naming pass
        log.warning("SDK function catalog unavailable for %s", slug, exc_info=True)
        return 0
    if not catalog:
        return 0
    store = net.project_store(proj["id"])
    changes = []
    for row in store.all("SELECT id, name, meta, description, description_source FROM functions WHERE project_id=?",
                         proj["id"]):
        entry = lookup(catalog, row["name"], row["meta"])
        if entry is None or row["description"] == entry.description:
            continue
        if row["description"] and row["description_source"] != SOURCE:
            continue  # an agent's (or a person's) description stays
        changes.append((entry.description, SOURCE, row["id"]))
    if changes:
        with store.tx() as db:
            db.executemany("UPDATE functions SET description=?, description_source=? WHERE id=?", changes)
    return len(changes)
