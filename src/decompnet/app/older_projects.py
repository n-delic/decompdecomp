"""A PROJECT-mode game's folder from another decompdecomp home, or from an older edition (upstream decompdecomp,
decomp.wtf), opened here as a copy (#6538).

A GameCube, Wii, PC or DS game keeps its matched C in its own source files and git, so its save (saves._save_best)
has no decompdecomp.json: only the closest attempts in best/. "Open a saved project" on such a folder (the project's
folder, or its progress folder) said it "isn't a decompdecomp save", and a Wii game worked on in `~/Decomp` had no
way into this fork's home but starting over.

What is opened: the folder is copied into this home's workspace (never changed, never bound in place: the other home
may still be running, and it owns its folder), without the other home's state (`.decomp-wtf/`) or build output; its
setup runs on the copy and the project is measured as usual, so every match comes back because it matches, judged
here, not because the old home said so. The closest attempts come along: from the old home's database read only
(`?mode=ro`), or from its save's best/ files. Only a user-started open of a folder they chose gets here; nothing
looks for other homes by itself.
"""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote

from ..forks.project import STATE, ForkError, ForkProject
from ..network import NetworkError
from . import folder_owner

SAVE_FOLDER = "progress"
MANIFEST = ".decomp.wtf.json"
# Left behind: the other home's state (locks, indexes, trials), build output and environments that name the old
# folder by absolute path. Setup makes them again in the copy.
SKIP_TOP = {"build", ".venv", "venv", "node_modules", ".ninja_log", ".ninja_deps"}
SKIP_ANYWHERE = {STATE, "__pycache__"}
# What a project's settings say about the game itself; folders, ownership and readiness belong to the old home.
CARRIED = ("origin", "repo_url", "platform", "version", "fork_kind", "compiler", "program_sha1", "game_sha1", "scope")
BEST_HEADER = re.compile(r"/\* (?P<name>.+?): the closest attempt so far, (?P<pct>[0-9.]+|\?)%? match, by .*?\*/\n\n",
                         re.S)


def _manifest(root: Path) -> dict | None:
    try:
        data = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def project_root(folder: Path) -> Path | None:
    """The PROJECT-mode project `folder` is, or whose progress folder it is; None when it is neither.

    Recognised by what decompdecomp (and decomp.wtf before it) leaves in a project folder: the manifest of a game
    started from scratch (`.decomp.wtf.json`), or the state folder of a public decomp it forked (`.decomp-wtf/`)."""
    folder = Path(folder).expanduser()
    if not folder.is_dir():
        return None
    candidates = [folder]
    if folder.name == SAVE_FOLDER or (folder / "best").is_dir():
        candidates.append(folder.parent)
    for root in candidates:
        if root.is_symlink():
            continue
        if _manifest(root) is not None:
            return root
        if (root / STATE).is_dir() and ForkProject(root, create_state=False).kind() != "custom":
            return root
    return None


def other_home(folder: Path, net) -> Path | None:
    """The decompdecomp home `folder` lies in, when it is not this app's (its database beside or in `.decomp/`)."""
    mine = folder_owner.home(net)
    try:
        folder = Path(folder).resolve()
    except OSError:
        return None
    for parent in (folder, *folder.parents):
        for db in (parent / ".decomp" / "decomp.db", parent / "decomp.db"):
            if db.is_file():
                return None if mine and str(db.resolve()) == mine else parent
    return None


def _home_database(home: Path) -> Path | None:
    return next((db for db in (home / ".decomp" / "decomp.db", home / "decomp.db") if db.is_file()), None)


def _read_only(db: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def _old_project(home: Path | None, root: Path) -> tuple[Path, dict] | None:
    """The other home's row for this project (its database, read only): (its database, {id, name, config})."""
    db = _home_database(home) if home else None
    if db is None:
        return None
    try:
        with _read_only(db) as connection:
            rows = connection.execute("SELECT id, name, root, config FROM projects").fetchall()
    except sqlite3.Error:
        return None
    for row in rows:
        try:
            same = Path(row["root"]).resolve() == root.resolve()
        except (OSError, TypeError):
            same = False
        if same:
            try:
                config = json.loads(row["config"] or "{}")
            except ValueError:
                config = {}
            return db, {"id": row["id"], "name": row["name"], "config": config if isinstance(config, dict) else {}}
    return None


def _old_attempts(old: tuple[Path, dict] | None) -> dict[str, tuple[str, float | None]]:
    """Each open function's closest attempt in the other home's database: name -> (C, match percent)."""
    if old is None:
        return {}
    db, project = old
    found: dict[str, tuple[str, float | None]] = {}
    for path in (db.parent / "project-databases" / f"{project['id']}.sqlite3", db):
        if not path.is_file():
            continue
        try:
            with _read_only(path) as connection:
                rows = connection.execute(
                    "SELECT name, n_insns, best_source, best_score FROM functions WHERE project_id=? AND status='open' "
                    "AND best_source IS NOT NULL", (project["id"],)).fetchall()
        except sqlite3.Error:
            continue
        for row in rows:
            pct = None
            if row["best_score"] is not None and row["n_insns"]:
                pct = max(0.0, 100 * (1 - row["best_score"] / (row["n_insns"] * 100)))
            found.setdefault(row["name"], (str(row["best_source"]), pct))
    return found


def _saved_attempts(folder: Path) -> dict[str, tuple[str, float | None]]:
    """The closest attempts a project-mode save wrote (saves._save_best): best/<function>.c with its header."""
    found: dict[str, tuple[str, float | None]] = {}
    best = folder / "best"
    if not best.is_dir() or best.is_symlink():
        return found
    for path in sorted(best.glob("*.c")):
        if path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        header = BEST_HEADER.match(text)
        if header is None:
            continue
        pct = None if header["pct"] == "?" else float(header["pct"])
        found[header["name"]] = (text[header.end():], pct)
    return found


def _skip(source: Path):
    def ignore(directory, names):
        top = Path(directory) == source
        return {name for name in names if name in SKIP_ANYWHERE or (top and name in SKIP_TOP)}
    return ignore


def _carry_attempts(net, slug: str, attempts: dict[str, tuple[str, float | None]]) -> int:
    """Give each open function with no attempt of its own here the old home's closest one. Never a match: a match
    is only what the project's build and the judge say now."""
    if not attempts:
        return 0
    from .forkengine import scaled

    proj = net.project_row(slug)
    store = net.project_store(proj["id"])
    carried = 0
    with store.tx() as db:
        rows = db.execute("SELECT id, name, n_insns, best_score FROM functions WHERE project_id=? AND status='open' "
                          "AND best_source IS NULL", (proj["id"],)).fetchall()
        for row in rows:
            if row["name"] not in attempts:
                continue
            source, pct = attempts[row["name"]]
            score = scaled(pct, row["n_insns"] or 1) if pct is not None else row["best_score"]
            if score == 0:  # an attempt is never a match by saying so
                score = 1
            db.execute("UPDATE functions SET best_source=?, best_score=? WHERE id=?", (source.strip() + "\n", score,
                                                                                         row["id"]))
            carried += 1
    return carried


def _game_ready(fp: ForkProject, needs: dict) -> bool:
    """Whether the copy already holds the user's game where the project reads it (setup can run without asking)."""
    rel = needs.get("path")
    if not rel:
        return False
    path = fp.root / rel
    if path.is_dir():
        return any(not p.name.startswith(".") for p in path.iterdir())
    return path.is_file()


def open_project(net, root: Path, game: Path | None = None, log=print) -> dict:
    """Copy a PROJECT-mode project folder from another home or edition into this one, set it up and measure it.
    Returns what restore returns: {"slug", "matched", "best", "lost", "imported_from"}."""
    from .forkengine import _slug

    root = Path(root).expanduser().resolve()
    check_cancel = getattr(log, "check_cancel", lambda: None)
    for row in net.project_rows():
        cfg = json.loads(row["config"] or "{}")
        try:
            here = Path(row["root"]).resolve() == root
        except (OSError, TypeError):
            here = False
        if here or cfg.get("imported_from") == str(root):
            raise NetworkError(f"This project is already open here as {row['name']}. Open it from the sidebar to keep "
                               "working on it.")
    home = other_home(root, net)
    old = _old_project(home, root)
    old_cfg = old[1]["config"] if old else {}
    manifest = _manifest(root) or {}
    program = old_cfg.get("program_sha1")
    if program:
        for row in net.project_rows():
            if json.loads(row["config"] or "{}").get("program_sha1") == program:
                raise NetworkError(f"This game is already open here as {row['name']}. Open it from the sidebar to "
                                   "keep working on it.")
    attempts = _old_attempts(old) or _saved_attempts(root / SAVE_FOLDER)
    title = (old[1]["name"] if old else None) or root.name
    slug = net.forks._free_slug(_slug(title))
    dest = Path(net.workspace) / slug
    log(f"copying {root} into {dest} (the original folder is left as it is)")
    try:
        shutil.copytree(root, dest, symlinks=True, ignore=_skip(root))
    except (OSError, shutil.Error) as error:
        shutil.rmtree(dest, ignore_errors=True)
        raise NetworkError(f"Couldn't copy {root} into {dest}: {error}. Free some disk space or fix the folder's "
                           "permissions, then open it again.") from None
    check_cancel()
    fp = ForkProject(dest)
    cfg = {"kind": "fork", **{key: old_cfg[key] for key in CARRIED if old_cfg.get(key) is not None}}
    if manifest.get("created") == "from scratch":
        cfg.setdefault("origin", "scratch")
        for key in ("platform", "version", "compiler"):
            if manifest.get(key) is not None:
                cfg.setdefault(key, manifest[key])
    cfg.setdefault("repo_url", None)
    cfg["platform"] = cfg.get("platform") or fp.detect_platform()
    cfg["fork_kind"] = fp.kind()
    if not cfg.get("version"):
        versions = fp.versions()
        cfg["version"] = versions[0] if versions else None
    cfg.update(ready=False, imported_from=str(root),
               legal={"basis": "personal-copy", "license": old_cfg.get("legal", {}).get("license", "personal use only")
                      if isinstance(old_cfg.get("legal"), dict) else "personal use only",
                      "statement": "opened by the owner of this copy of the game, who confirmed it was legally obtained",
                      "confirmed_at": time.time()})
    try:
        net.forks._register(slug, title, f"opened from {root}", dest, cfg, f"opened {root}")
    except BaseException:
        shutil.rmtree(dest, ignore_errors=True)
        raise
    log(f"opened as {title}; setting it up and measuring its matched functions")
    try:
        needs = net.forks.needs(slug)
        if game is not None:
            net.forks.setup(slug, Path(game), log=log)
        elif _game_ready(fp, needs):
            net.forks.setup(slug, None, log=log)
        else:
            log(f"Choose {needs.get('what') or 'your copy of the game'} on the project page to set it up; its matched "
                "functions are measured then.")
    except (NetworkError, ForkError) as error:
        log(f"The project is here, but its setup didn't finish: {error} Finish it on the project page.")
    check_cancel()
    carried = _carry_attempts(net, slug, attempts)
    if carried:
        log(f"carried over {carried} closest attempt(s); they are judged again when an agent next works on them")
    proj = net.project_row(slug)
    counts = net.project_store(proj["id"]).one(
        "SELECT SUM(status='matched') AS matched, SUM(status='open' AND best_source IS NOT NULL) AS best "
        "FROM functions WHERE project_id=?", proj["id"])
    return {"slug": slug, "matched": counts["matched"] or 0, "best": counts["best"] or 0, "lost": [],
            "imported_from": str(root)}
