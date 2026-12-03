"""A project's built objects in memory: what its build writes for every try.

A try in a project built with its own build (PC, Xbox, PS4, GameCube, Wii, DS) writes its unit's object, once for the
try and once more to put the file back, and ninja rewrites its log and deps beside them. With many searches at once
on a game with large units, that's a steady stream of writes to the SSD. When decompdecomp has a compile folder in
memory (a RAM disk chosen in Settings, or Linux's /dev/shm: compiler.memory_parent), the folder the units' objects are
built in (build/<version>/src) lives there, and the project keeps a link to it: a symlink, or a directory junction on
Windows, which needs no administrator rights. The project's build, objdiff and everything else see the same paths.

The original objects split from the game (build/<version>/target) stay on the disk: they're written once. After a
restart the RAM disk is empty: the folder is made again, and the build makes the missing objects at its next run.
Without a compile folder in memory, the link goes and the folder is an ordinary one again.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import sys
from pathlib import Path

log = logging.getLogger("decompdecomp")
FOLDER = "decompdecomp-builds"  # in the compile folder: <project's own name>/<path in the project>
WHOSE = "project.txt"  # in a project's folder there: the project's path, so a project gone since is cleared (prune)


def room_needed() -> int:
    from ..compiler import ROOM_NEEDED

    return ROOM_NEEDED


def _own(root: Path) -> str:
    """A project's folder name in the compile folder: its folder's name and its path's hash, so two projects of the
    same name (in two homes) never share objects."""
    return f"{root.name}-{hashlib.sha1(str(root.resolve()).encode()).hexdigest()[:10]}"


def prune(memory: str | None) -> None:
    """The objects of projects that are gone (deleted, or moved elsewhere) out of the compile folder: a RAM disk
    otherwise fills with them. At the app's start."""
    if memory is None or not (Path(memory) / FOLDER).is_dir():
        return
    for own in (Path(memory) / FOLDER).iterdir():
        try:
            root = Path((own / WHOSE).read_text(encoding="utf-8").strip())
        except OSError:
            root = None
        if root is None or not root.is_dir():
            shutil.rmtree(own, ignore_errors=True)
            log.info("project builds: cleared %s (its project is gone)", own)


def temp_dir(root: Path, memory: str) -> Path:
    """The folder a project's build gets as TMPDIR (TEMP and TMP on Windows) in the compile folder in memory."""
    tmp = Path(memory) / FOLDER / _own(root) / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    return tmp


def objects_dir(root: Path, bases: list[Path | None]) -> Path | None:
    """The project folder the units' objects are built in: build/<version>/<first folder> of the folders their paths
    share (build/game/src for build/game/src/auto/*.obj). None when they aren't under build/<version>/ (a project
    laid out otherwise is left as it is). Folders, not paths: a project of one unit (build/src/game.o) shares its
    whole path, and that object file became the folder moved to memory, made there as a folder."""
    rels = []
    for base in bases:
        if base is None:
            continue
        try:
            rels.append(Path(os.path.relpath(base, root)).parent.parts)
        except ValueError:  # (another drive)
            return None
    if not rels:
        return None
    shared = []
    for parts in zip(*rels):
        if len(set(parts)) != 1:
            break
        shared.append(parts[0])
    if len(shared) < 3 or shared[0] != "build" or ".." in shared:
        return None
    return root.joinpath(*shared[:3])


def _is_link(path: Path) -> bool:
    return os.path.islink(path) or getattr(os.path, "isjunction", lambda _: False)(path)


def _unlink(path: Path) -> None:
    """Remove a link, never what it points to (a junction is removed as a folder: os.rmdir)."""
    if os.path.islink(path):
        path.unlink()
    else:
        os.rmdir(path)


def _points_at(link: Path, target: Path) -> bool:
    """Whether `link` (a symlink, or a junction on Windows) leads to `target`. os.readlink gives a junction's target
    with \\\\?\\ in front, which never equals the path it was made from: every build step made the junction again."""
    try:
        return os.path.normcase(os.path.realpath(link)) == os.path.normcase(os.path.realpath(target))
    except OSError:
        return False


def _size(folder: Path) -> int:
    """Bytes of the files under `folder` (what moving it takes)."""
    total = 0
    for path, _, names in os.walk(folder):
        for name in names:
            try:
                total += os.lstat(os.path.join(path, name)).st_size
            except OSError:
                pass
    return total


# (project root, memory folder) whose objects didn't fit: not tried again, and not said again, until the setting
# changes (forget) or the app restarts. Each build step tried the copy again otherwise, refilling the RAM disk.
_REFUSED: set[tuple[str, str]] = set()


def forget() -> None:
    """The compile folder changed (Settings): a project that didn't fit is tried again."""
    _REFUSED.clear()


def _link(target: Path, path: Path) -> None:
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(target), str(path))
    else:
        os.symlink(target, path, target_is_directory=True)


def place(root: Path, folder: Path | None, memory: str | None) -> Path | None:
    """Put a project's objects folder (`folder`, from objects_dir) in `memory` (a compile folder in memory), or back
    on the disk when that's None. Returns where the objects are built now. Run before each build step, under the
    project's build lock: each call is a check of one link when nothing changed."""
    if folder is None:
        return None
    if memory is None:
        if _is_link(folder):
            _unlink(folder)  # (the objects were in memory: the build makes them again on the disk)
            folder.mkdir(parents=True, exist_ok=True)
            log.info("project builds: %s back on the disk (no compile folder in memory)", folder)
        return folder
    own = Path(memory) / FOLDER / _own(root)
    target = own / folder.relative_to(root)
    if _is_link(folder):
        if _points_at(folder, target):
            if not target.is_dir():  # (a RAM disk made again after a restart starts empty)
                target.mkdir(parents=True, exist_ok=True)
                (own / WHOSE).write_text(str(root.resolve()), encoding="utf-8")
            return target
        _unlink(folder)
    key = (str(root), str(memory))
    if key in _REFUSED:
        folder.mkdir(parents=True, exist_ok=True)
        return folder
    if folder.is_dir():
        # It must fit with the room compiles need left over: a RAM disk the objects filled stopped every compile
        need = _size(folder) + room_needed()
        try:
            free = shutil.disk_usage(memory).free
        except OSError:
            free = None
        if free is not None and free < need:
            _REFUSED.add(key)
            log.warning("project builds: %s stays on the disk: its objects need %d MB in %s with the room compiles "
                        "need, and it has %d MB free (make it bigger)", folder, need // 2**20, memory, free // 2**20)
            folder.mkdir(parents=True, exist_ok=True)
            return folder
    target.mkdir(parents=True, exist_ok=True)
    (own / WHOSE).write_text(str(root.resolve()), encoding="utf-8")
    if folder.is_dir():
        # what was built so far comes along, so nothing has to be built again; then the folder is the link
        try:
            shutil.copytree(folder, target, dirs_exist_ok=True)
        except OSError:
            # (filled meanwhile): the part copied goes, and the folder stays where it is
            shutil.rmtree(target, ignore_errors=True)
            _REFUSED.add(key)
            raise
        shutil.rmtree(folder)
    folder.parent.mkdir(parents=True, exist_ok=True)
    _link(target, folder)
    log.info("project builds: %s is built in memory (%s)", folder, target)
    return target
