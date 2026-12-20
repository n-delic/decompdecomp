"""Which projects each `rust-deep-lanes` process is searching for, readable from the app's Background work.

One shared lane process serves every project of the Python process that started it (rust_permuter.LaneServer), so
its name can only say whose it is (`rust-deep-lanes-tools`, `-permuter-worker`, `-app`), never one game: a process is
named once, when it starts. Several Python processes each have one, and Background work runs in the app's process, so
it could not see the turns of the others. Each lane process's owner writes a small file, `<.decomp>/lanes/<pid>.json`,
whenever a search starts or ends there; `snapshot` reads them and drops the files of processes that are gone.
Project slugs and function names only: never source, paths or game data."""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

FOLDER = 'lanes'


def folder(net) -> Path | None:
    """`<home>/.decomp/lanes` beside the app's central database, or None when it has no file (tests' in-memory stores)."""
    path = getattr(getattr(net, 'store', None), 'path', None)
    if not path or str(path) == ':memory:':
        return None
    return Path(path).parent / FOLDER


def owner(executable: str | None = None) -> str:
    """What started this process, from its own name (process_names): `py-tools` -> `tools`; the app itself -> `app`."""
    stem = Path(executable or sys.executable).name
    return stem[3:] if stem.startswith('py-') and len(stem) > 3 else 'app'


def write(place: Path | None, pid: int, who: str, searches: list[dict]) -> None:
    """Record this lane process's current searches (`[{project, function}]`); best effort, never raises."""
    if place is None:
        return
    try:
        place.mkdir(parents=True, exist_ok=True)
        target = place / f'{pid}.json'
        temporary = place / f'.{pid}.{os.getpid()}.tmp'
        temporary.write_text(json.dumps({'pid': pid, 'owner': who, 'owner_pid': os.getpid(), 'searches': searches,
                                         'updated': time.time()}), encoding='utf-8')
        os.replace(temporary, target)
    except OSError:
        pass


def remove(place: Path | None, pid: int) -> None:
    if place is None:
        return
    try:
        (place / f'{pid}.json').unlink()
    except OSError:
        pass


def _alive(pid) -> bool:
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except (PermissionError, OSError, ValueError, TypeError):
        return True  # (exists, or we cannot tell: keep it)
    return True


def snapshot(place: Path | None) -> list[dict]:
    """Every live lane process with at least one search: `{pid, owner, owner_pid, projects: {slug: [function, ...]}}`."""
    if place is None or not place.is_dir():
        return []
    found = []
    for path in sorted(place.glob('*.json')):
        try:
            record = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or not _alive(record.get('pid')) or not _alive(record.get('owner_pid')):
            try:
                path.unlink()  # (a lane process or its owner that ended without tidying up: a crash, a kill)
            except OSError:
                pass
            continue
        projects = {}
        for search in record.get('searches') or []:
            if isinstance(search, dict) and search.get('project'):
                projects.setdefault(str(search['project']), []).append(str(search.get('function') or ''))
        if projects:
            found.append({'pid': int(record['pid']), 'owner': str(record.get('owner') or ''),
                          'owner_pid': record.get('owner_pid'), 'projects': projects})
    return found
