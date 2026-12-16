"""Playthrough controller scripts saved with the project's progress, restored from it, and auto-committed.

Playthroughs live in `<project_root>/build/playthrough/` (`script.json` and `runs/<id>.json`); without this, a save,
restore, or progress repository clone lost them. Like `data_saves.py`, they go beside the functions' C in files of
their own so the progress folder's two-way sync (`app/progress.py`) and manifest stay as they are:
- `playthroughs.json`: index of saved playthroughs by id, with name and file path;
- `playthrough/<id>.json`: each playthrough's portable JSON (inputs, milestones, notes, issues, dev_boot — no ROM bytes
  or binary PNGs).

Every `playthrough.store()` / `playthrough.reset()` publishes immediately to the progress folder, full saves write them
all, restores copy them back into `build/playthrough/`, and when auto-commit is enabled for the project,
`commit_pending()` commits any changed playthrough files to the linked progress checkout.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path

from ..network import NetworkError
from . import repository_git, repository_operations, repository_progress, repository_sync, saves

INDEX = "playthroughs.json"
FOLDER = "playthrough"
FORMAT = 1
log = logging.getLogger("decompdecomp")


def _file(playthrough_id: str) -> str:
    return f"{FOLDER}/{playthrough_id}.json"


def _project(net, slug: str):
    if net.fork_slug(slug):
        return None
    # As stored: the scripts and the progress folder are settings, not saved progress. Syncing here made every
    # automatic-commit poll (commit_pending -> publish) verify the saved folder, even with no match to commit.
    proj = net.project_row(slug, sync=False) if hasattr(net, "project_row") else net._project(slug)
    return proj if net.is_rom(proj) else None


def render(net, slug: str, proj) -> dict[str, str]:
    """Every file the save owns for the project's playthrough scripts."""
    from ..port import playthrough

    items = playthrough.list_playthroughs(net, slug)
    if not items:
        return {}
    index = {
        "format": FORMAT,
        "game": net.cfg(proj).get("rom", {}).get("sha1"),
        "playthroughs": {
            item["id"]: {"name": item["name"], "file": _file(item["id"])}
            for item in items
        },
    }
    files = {INDEX: json.dumps(index, indent=2) + "\n"}
    for item in items:
        files[_file(item["id"])] = json.dumps(item, indent=2) + "\n"
    return files


def owned(folder: Path) -> set[str]:
    """The files a previous save's playthrough index says it wrote."""
    path = Path(folder) / INDEX
    if not path.is_file():
        return set()
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
        entries = index["playthroughs"]
        if not isinstance(entries, dict):
            raise TypeError("playthroughs must be an object")
        return {INDEX} | {u["file"] for u in entries.values() if isinstance(u, dict) and isinstance(u.get("file"), str)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        raise NetworkError(f"Fix {INDEX} in the progress folder before saving its playthroughs again.") from None


def publish(net, slug: str, folder: Path | None = None) -> bool:
    """Write every saved playthrough JSON to the progress folder (only when it already holds a progress manifest)."""
    proj = _project(net, slug)
    if proj is None:
        return False
    folder = Path(folder) if folder is not None else saves.default_folder(net, slug)
    if not (folder / saves.MANIFEST).is_file():
        return False
    files = render(net, slug, proj)
    previous = {name: (folder / name).read_text(encoding="utf-8") for name in owned(folder) if (folder / name).is_file()}
    if not files and not previous:
        return False
    return saves._publish(folder, files, previous, chosen=True)


def saved(net, slug: str) -> None:
    """After saving or resetting a playthrough: mirror it into the progress folder immediately (best-effort)."""
    try:
        publish(net, slug)
    except (OSError, NetworkError) as error:
        log.warning("couldn't save playthroughs of %s to its progress folder: %s", slug, error)


def restore(net, slug: str, folder: Path, log_fn=print) -> dict:
    """Restore saved playthrough JSONs from a progress folder into `<project_root>/build/playthrough/`."""
    from ..port import playthrough

    path = Path(folder) / INDEX
    if not path.is_file():
        return {"restored": 0, "saved": 0}
    proj = _project(net, slug)
    if proj is None:
        return {"restored": 0, "saved": 0}
    try:
        index = json.loads(path.read_text(encoding="utf-8"))
        entries = index["playthroughs"]
        if not isinstance(entries, dict):
            raise TypeError("playthroughs must be an object")
    except (OSError, ValueError, KeyError, TypeError):
        raise NetworkError(f"The saved {INDEX} can't be read. Fix it, or remove it to restore without playthroughs.") from None
    if index.get("game") not in (None, net.cfg(proj).get("rom", {}).get("sha1")):
        raise NetworkError(f"The saved {INDEX} belongs to another game.")
    restored = 0
    base_dir = Path(folder).resolve() / FOLDER
    for pid, meta in entries.items():
        if not isinstance(meta, dict):
            continue
        file = Path(folder) / str(meta.get("file", ""))
        if not file.is_file() or not file.resolve().is_relative_to(base_dir):
            continue
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        playthrough.store(net, slug, data, playthrough_id=pid, publish=False)
        restored += 1
    if entries:
        log_fn(f"playthroughs: {restored} of {len(entries)} saved playthrough(s) restored")
    return {"restored": restored, "saved": len(entries)}


def _commit_settings(cfg: dict) -> tuple[str, str] | None:
    """Return (folder, branch) for auto-committing playthroughs when any progress auto-commit is enabled."""
    if cfg.get("auto_commit_matches") or cfg.get("auto_commit_polished"):
        folder = cfg.get("auto_commit_folder") or ""
        branch = cfg.get("auto_commit_branch") or ""
        if folder and branch:
            return folder, branch
    sc = cfg.get("score_commits") or {}
    if sc.get("enabled") and sc.get("folder") and sc.get("branch"):
        return sc["folder"], sc["branch"]
    return None


def _committed_playthrough_blobs(root: Path, prefix: str, head: str) -> dict[str, bytes]:
    """Read currently committed playthrough files under `prefix` from `head`."""
    candidates = [prefix + INDEX]
    listed = repository_git.git(
        root, "--literal-pathspecs", "ls-tree", "-r", "--name-only", "-z", head, "--",
        prefix + INDEX, prefix + FOLDER + "/",
    )
    paths = [p for p in listed.split("\0") if p]
    if not paths:
        return {}
    out: dict[str, bytes] = {}
    for rel in paths:
        if rel in candidates or (rel.startswith(prefix + FOLDER + "/") and rel.endswith(".json")):
            out[rel] = (repository_git.git(root, "show", f"{head}:{rel}") + "\n").encode("utf-8")
    return out


def commit_pending(net, slug: str, output=log.info) -> str | None:
    """Auto-commit any added, updated, or deleted playthrough scripts to the linked progress checkout."""
    proj = net.project_row(slug, sync=False)
    if proj is None or not net.is_rom(proj):
        return None
    cfg = net.cfg(proj)
    target = _commit_settings(cfg)
    if target is None:
        return None
    checkout_folder, branch = target

    # Keep the progress folder up to date before checking git diff.
    publish(net, slug)
    folder = saves.default_folder(net, slug).resolve()
    if not (folder / saves.MANIFEST).is_file():
        return None

    project_lock = net.progress._project_lock(slug)
    if not project_lock.acquire(blocking=False):
        return None
    try:
        root = repository_sync.checkout(checkout_folder, clean=False)
        if not repository_progress.linked_checkout(net, slug, root):
            return None
        if repository_git.git(root, "symbolic-ref", "--quiet", "HEAD") != branch:
            return None
        prefix = folder.relative_to(root).as_posix()
        prefix = "" if prefix == "." else prefix + "/"
        head = repository_git.git(root, "rev-parse", "HEAD")

        current_text = render(net, slug, proj)
        desired = {prefix + name: text.encode("utf-8") for name, text in current_text.items()}
        committed = _committed_playthrough_blobs(root, prefix, head)
        if desired == committed:
            return None

        paths = set(desired) | set(committed)
        with repository_operations.operation(root, slug, "Committing playthrough scripts", output) as op_log:
            if op_log is None:
                return None
            # Re-verify HEAD under the operation lock.
            head = repository_git.git(root, "rev-parse", "HEAD")
            committed = _committed_playthrough_blobs(root, prefix, head)
            if desired == committed:
                return None
            paths = set(desired) | set(committed)
            from ..port import playthrough
            items = playthrough.list_playthroughs(net, slug)
            if items:
                total_ms = sum(len(p.get("milestones") or []) for p in items)
                subject = f"Update playthrough scripts ({len(items)} playthrough{'s' if len(items) != 1 else ''}, {total_ms} milestone{'s' if total_ms != 1 else ''})"
                details = "\n".join(
                    f"- {p['name']} ({p['id']}): {len(p.get('milestones') or [])} milestone(s)"
                    + (" [dev boot]" if p.get("dev_boot") else "")
                    for p in items
                )
                message = f"{subject}\n\n{details}"
            else:
                message = "Remove playthrough scripts"
            commit = repository_progress.commit_snapshot(
                root, desired, paths, op_log,
                expected_head=head, expected_branch=branch, message=message,
            )
            if not commit or commit == head:
                return None
            op_log(f"Committed playthrough scripts ({commit[:8]}).")
            return commit
    except (NetworkError, OSError, ValueError) as error:
        log.warning("Could not auto-commit playthroughs for %s: %s", slug, error)
        return None
    finally:
        project_lock.release()
