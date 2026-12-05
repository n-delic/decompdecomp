"""Project-wide rows a deep turn reads again and again, kept until the database says they changed.

A deep pass of an N64 game with thousands of symbols read every symbol (and every header version) of the project on
every turn: the compiler preflight's comparison digest (`engine.compilers._comparison_inputs`) and the inputs a
private-header compile is checked against (`source_preparation.inputs`) each ran a whole-table query and built Python
tuples and JSON from it. In one lane process that was about 370 of its CPU seconds, more than anything the search did.
The rows change only when a symbol or a header changes, and the database already counts those changes per project
(store.read_version: the `scope_symbols` and `scope_context` revisions, bumped by triggers on any write, in any process).
So the rows are read once per revision. Inside a transaction `read_version` reads the table itself, so a check made
while writing still sees the writer's own changes.
"""
from __future__ import annotations

import json
import threading

_LOCK = threading.Lock()
_CACHE: dict = {}
_LIMIT = 64  # entries (a few per open project); the oldest go first


def _kept(store, project_id, kind, read, tag=''):
    revision = store.read_version(kind, project_id)
    key = (id(store), store.path, project_id, kind, tag)
    with _LOCK:
        found = _CACHE.get(key)
        if found is not None and found[0] == revision:
            return found[1]
    value = read()
    with _LOCK:
        _CACHE.pop(key, None)
        _CACHE[key] = (revision, value)
        while len(_CACHE) > _LIMIT:
            _CACHE.pop(next(iter(_CACHE)))
    return value


def symbols(store, project_id) -> tuple:
    """`((name, address, size, kind), ...)` of the project, ordered by name."""
    return _kept(store, project_id, 'scope_symbols', lambda: tuple(tuple(r) for r in store.all(
        'SELECT name,address,size,kind FROM symbols WHERE project_id=? ORDER BY name', project_id)))


def symbols_json(store, project_id) -> bytes:
    """`symbols` as the canonical JSON the comparison digest hashes (lists, sorted keys)."""
    return _kept(store, project_id, 'scope_symbols',
                 lambda: json.dumps([list(row) for row in symbols(store, project_id)], sort_keys=True).encode(), 'json')


def contexts(store, project_id) -> tuple:
    """`((unit, version, header), ...)` of the project, ordered by unit."""
    return _kept(store, project_id, 'scope_context', lambda: tuple(tuple(r) for r in store.all(
        'SELECT unit,version,header FROM context_versions WHERE project_id=? ORDER BY unit', project_id)))


def clear() -> None:
    with _LOCK:
        _CACHE.clear()
