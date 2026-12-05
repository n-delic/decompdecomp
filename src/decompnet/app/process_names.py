"""Names for the app's child processes in Activity Monitor, `ps` and `top`.

Every Python child showed as `python3.12` and every Rust one as `decomp-mcp-gateway`, so a user watching a busy
machine could not tell the Deep Permuter of one game from the render worker. A process's name there is the name of the
file it executed: macOS's `proc_name()` (up to 32 characters, what Activity Monitor shows) and Linux's `comm` (15
characters, what `ps`/`top` show) both come from it. A symlink doesn't change it (the kernel follows it to the real
file) and neither does argv[0] or setproctitle, but a hard link to the same binary under another name does. So
`named()` makes `<py|rust>-<what it does>[-<project>]` beside the executable and the spawn site runs that instead,
with the same arguments, environment and folder.

Python links live in the running venv's own `bin/` (not the resolved interpreter's folder): Python finds the venv's
`pyvenv.cfg`, and with it the venv's packages, from the folder of the file it was started as. A copy elsewhere lost
them.

Windows is left alone: Task Manager names a process by its image too, but a hard-linked `python.exe` beside the venv's
launcher stub would start the base interpreter without the venv, and the app's children there are few.
`DECOMP_PROCESS_NAMES=0` turns naming off. Any failure (read-only folder, another volume and no room for a copy)
quietly runs the original executable.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import threading
import uuid
from pathlib import Path

MAX_NAME = 32  # macOS's p_name; Linux shows the first 15


def enabled() -> bool:
    return os.name != "nt" and os.environ.get("DECOMP_PROCESS_NAMES", "1").strip().lower() not in ("0", "false", "no", "off")


def _clean(text: str) -> str:
    return re.sub(r"-{2,}", "-", re.sub(r"[^a-z0-9-]+", "-", str(text).lower())).strip("-")


def name(language: str, kind: str, slug: str | None = None) -> str:
    """`<language>-<kind>[-<slug>]`, letters, digits and dashes only, at most 32 characters (the slug is cut first)."""
    head = "-".join(part for part in (_clean(language), _clean(kind)) if part)[:MAX_NAME].strip("-")
    tail = _clean(slug or "")
    if tail and len(head) + 1 < MAX_NAME:
        head = f"{head}-{tail[:MAX_NAME - len(head) - 1].strip('-')}".strip("-")
    return head


def _current(link: Path, target: Path) -> bool:
    """The link still is the target: the same file, or (a copy) the same size and modification time. A rebuilt or
    updated interpreter or gateway is a new file, so the old link is replaced."""
    try:
        if os.path.samefile(link, target):
            return True
        have, want = link.stat(), target.stat()
    except OSError:
        return False
    return have.st_size == want.st_size and have.st_mtime_ns == want.st_mtime_ns


def _inside_bundle(path: Path) -> bool:
    # A new file inside a signed macOS .app breaks its seal, so the packaged app's own binaries keep their names.
    return any(part.endswith(".app") for part in path.parts)


_CHECKED: dict[str, bool] = {}  # link -> whether it starts, checked once per process
_CHECK_LOCK = threading.Lock()


def _starts(path: Path) -> bool:
    try:
        return subprocess.run([str(path), "-c", "pass"], capture_output=True, timeout=30, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def _repair_library(place: Path, target: Path) -> bool:
    """A standalone (uv-managed) interpreter finds its libpython beside itself (`@executable_path/../lib` on macOS, `$ORIGIN/../lib`
    on Linux). The name made in the venv's `bin/` looks in the venv's `lib/`, where there is none, and the process dies with a
    dyld/ld.so error before it runs a line. Links to the real library, put there, make it found. True when one was added."""
    source, destination = target.parent.parent / "lib", place.parent.parent / "lib"
    added = False
    try:
        for library in source.glob("libpython*"):
            if library.is_file() and not (destination / library.name).exists():
                destination.mkdir(exist_ok=True)
                os.symlink(library, destination / library.name)
                added = True
    except OSError:
        pass
    return added


def _usable(link: Path, place: Path, target: Path) -> bool:
    """Whether a Python child started through `link` runs. It is tried once per process; a link that dies is repaired (its library made
    findable) or removed, and the child then starts as the original interpreter, unnamed."""
    with _CHECK_LOCK:
        known = _CHECKED.get(str(link))
        if known is not None:
            return known
        ok = _starts(link) or (_repair_library(place, target) and _starts(link))
        if not ok:
            try:
                link.unlink()
            except OSError:
                pass
        _CHECKED[str(link)] = ok
        return ok


def named(executable, language: str, kind: str, slug: str | None = None) -> str:
    """The path to run instead of `executable` so the process is named `name(language, kind, slug)`, made on demand
    beside it and reused; `executable` itself when naming is off or impossible."""
    original = str(executable)
    if not enabled():
        return original
    try:
        place = Path(original)
        target = place.resolve(strict=True)
        wanted = name(language, kind, slug)
        if not wanted or _inside_bundle(target) or _inside_bundle(place):
            return original
        link = place.parent / wanted
        if link == target or _current(link, target):
            return str(link) if language != "py" or link == target or _usable(link, place, target) else original
        temporary = place.parent / f".{wanted}.{uuid.uuid4().hex[:8]}"
        try:
            try:
                os.link(target, temporary)
            except OSError:  # another volume, or a file system without hard links: a copy carries the name too
                shutil.copy2(target, temporary)
            os.replace(temporary, link)  # two processes naming the same child at once both end with a whole file
        finally:
            try:
                temporary.unlink()
            except OSError:
                pass
        _CHECKED.pop(str(link), None)  # a new file: its first start is checked
        return str(link) if language != "py" or _usable(link, place, target) else original
    except Exception:  # noqa: BLE001 - a name is cosmetic; the child must still start
        return original


def python(kind: str, slug: str | None = None, executable=None) -> str:
    """The interpreter to start a Python child named `py-<kind>[-<slug>]` with (the app's own unless given)."""
    return named(executable or sys.executable, "py", kind, slug)


def rust(executable, kind: str, slug: str | None = None) -> str:
    """The gateway program to start a Rust child named `rust-<kind>[-<slug>]` with."""
    return named(executable, "rust", kind, slug)
