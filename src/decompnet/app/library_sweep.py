"""Identical code from other games, in every game at once: the fast lane of "Matches from other games".

A search of other games (maintenance_tasks.cross_game) runs on one project and goes through every stage: the
library, each donor project's same code, unfinished donors, same-name and similar source. Most of its hours go to the
stages after the first, and the user clicked it once per game. The first stage alone is where the easy matches are:
an open function whose code, addresses masked, is a verified function's in another game (on one home, 36,000 open
functions over 268 games had one). This pass runs only that stage (match_library.reuse), for every game, with one
pool of trials shared by all of them, so a game with three candidates doesn't leave the cores idle; misses already
tried are skipped, so running it again costs only what's new. Every candidate still passes the destination's own
judge: a fingerprint is a reason to compile, never a match.

Projects joined from a room are left out (their claims live with the host), as automatic passes do.
"""
from __future__ import annotations

import logging
import sqlite3
import time
from pathlib import Path

from ..network import NetworkError

log = logging.getLogger("decompdecomp")
KIND = 'All games: identical code'


def eligible(net):
    """Every local project the library can serve: ROM projects and community projects, largest gain first later."""
    for catalog in net.store.all('SELECT id,slug FROM projects ORDER BY id'):
        if catalog['slug'] in net.links:
            continue
        try:
            proj = net.project_store(catalog['id']).one('SELECT * FROM projects WHERE id=?', catalog['id'])
        except (NetworkError, OSError, sqlite3.Error):
            continue
        if proj is None or not Path(proj['root']).is_dir():
            continue
        if net.is_rom(proj) or net.fork_slug(proj['slug']):
            yield proj


def run(net, job) -> dict:
    """Try the library's identical code on every game's open functions. `job` is a twins.Job (stop, progress)."""
    from ..compile_sessions import session
    from .cross_fanout import Fanout
    from .cross_game_progress import report
    twins, library = net.twins, net.match_library
    job.cross_exhaustive = True  # (the user asked: trials fan out over the CPU settings, short functions count too)
    job.cross_started = time.monotonic()
    job.cross_seconds = 0
    started = time.time()
    projects = list(eligible(net))
    plan = []
    for index, proj in enumerate(projects):
        if job.stop.is_set():
            break
        report(job, 'Finding identical code in your games', game=proj['name'], done=index, total=len(projects))
        try:
            targets = library.targets(twins, proj, job)
        except (NetworkError, OSError, ValueError, KeyError, sqlite3.Error) as error:
            log.info("library sweep: skipping %s: %s", proj['slug'], error)
            continue
        if targets:
            plan.append((proj, targets))
    # The games with the most candidates first: the most matches early, if the user stops.
    plan.sort(key=lambda item: -len(item[1]))
    total = sum(len(targets) for _, targets in plan)
    job.cross_indexed = total
    offset = 0
    with session(), Fanout(job, purpose='Identical code from other games') as fanout:
        for proj, targets in plan:
            if fanout.stopped():
                break
            try:
                library.reuse(twins, proj, job, fanout=fanout, targets=targets, progress=(offset, total))
            except (NetworkError, OSError, ValueError, KeyError, sqlite3.Error) as error:
                log.info("library sweep: %s: %s", proj['slug'], error)
            offset += len(targets)
    games = []
    for proj, targets in plan:
        try:
            row = net.project_store(proj['id']).one(
                "SELECT COUNT(DISTINCT function_id) AS n FROM library_transfers WHERE project_id=? AND outcome='match' "
                "AND created_at>=?", proj['id'], started)
        except (NetworkError, sqlite3.Error):
            continue
        if row and row['n']:
            games.append({'slug': proj['slug'], 'name': proj['name'], 'matched': row['n'], 'candidates': len(targets)})
    games.sort(key=lambda g: -g['matched'])
    report(job, 'Search stopped' if job.stop.is_set() else 'Identical-code search complete', done=total, total=total)
    return {'matched': getattr(job, 'cross_matched', 0), 'tried': getattr(job, 'cross_tried', 0),
            'skipped': getattr(job, 'cross_cached', 0), 'functions': total, 'games': games,
            'projects': len(plan)}


def recent_matches(net, *, since: float = 0.0, limit: int = 500) -> list[dict]:
    """Recent verified matches from local match-library transfers across all eligible games."""
    rows: list[dict] = []
    for proj in eligible(net):
        try:
            found = net.project_store(proj['id']).all(
                "SELECT f.name AS target, t.source_name, t.source_game, t.source_slug, t.created_at "
                "FROM library_transfers t JOIN functions f ON f.id=t.function_id "
                "WHERE t.project_id=? AND t.outcome='match' AND t.created_at>=? "
                "ORDER BY t.created_at DESC LIMIT ?",
                proj['id'], since, limit)
        except (NetworkError, sqlite3.Error):
            continue
        for r in found:
            rows.append({
                'game': proj['name'], 'slug': proj['slug'], 'target': r['target'],
                'source': r['source_name'], 'source_game': r['source_game'],
                'source_slug': r['source_slug'], 'created_at': r['created_at'],
            })
    rows.sort(key=lambda r: -(r.get('created_at') or 0))
    return rows[:limit]
