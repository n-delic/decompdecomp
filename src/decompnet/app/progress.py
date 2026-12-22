"""Keep ROM progress files authoritative, with SQLite as the engine's working representation.

SQLite stores the last successfully synchronized disk and database snapshots as one hash per file, so a restart can
distinguish an old checkout from a contributor's deletion or edit without keeping two full copies of the sources.
Triggers (store.DIRTY_TRIGGERS, knowledge.SCHEMA) mark the columns a render reads, so a local match writes its file
and the manifest, while a claim, an event or an attempt that didn't improve the best writes nothing. A pull is
validated before its files or database state are changed.

Change detection guarantee: a non-forced check compares the manifest's and the three folders' stats and may skip an
in-place file edit until the next periodic deep autosave check (at most 15 seconds). Agents' tool calls don't publish
their own changes: the project's autosave worker does, every few seconds (tools.PUBLISH_AFTER lists the few that do);
a compile, claim or release checks only the manifest and headers first (check_for_judging), and most read-only tools
read the database as it is. A forced check (judging outside a tool call, other tools, routes, explicit saves, periodic deep autosave) compares
every file's name, size and mtime, so an editor's in-place write (which leaves its directory's mtime alone) is seen
before code is judged or a write is acknowledged. Read-only UI views use the current database and show when
verification is running. A file hash in the baseline is always compared for every file a
sync is about to write or remove.
"""

from __future__ import annotations

import errno
import functools
import hashlib
import itertools
import json
import logging
import operator
import os
import re
import stat
import threading
import time
import zlib
from collections import Counter, OrderedDict
from contextlib import ExitStack, contextmanager
from contextvars import copy_context
from dataclasses import dataclass, field
from pathlib import Path
from time import time_ns as _time_ns

from .. import compiler, toolchains
from ..metadata_rows import rows as metadata_rows
from ..network import NetworkError
from ..request_timing import phase
from ..rom.symbols import ASM_LOCAL, IDENT
from ..store import in_transaction
from .function_names import rename_identifiers

log = logging.getLogger("decompdecomp")

# spimdisasm can name a function piece by the numeric label at its first instruction.
LOCAL_PIECE = re.compile(r"\.L[0-9A-F]+(?:_code_[0-9A-F]+)?")
from . import folder_owner, saves
from .project_lock import ProjectLock

FLUSH_WORKERS = 8  # projects saved at once at quit (progress.flush)
CHECK_SECONDS = 0.25  # a non-forced check of an unchanged folder is this rare per project
# A sync that failed (its game file gone) is tried again by reads and the autosave only when what it reads changed, or
# after this long. Retried on every one, two such projects cost 2.9 s each second in the autosave alone, and each try
# claimed a function anew. A user's action or a compile (forced) always tries again: a compiler installed meanwhile.
RETRY_FAILED_SECONDS = 60
# A write refused because the folder isn't what the sync read is usually an editor saving meanwhile, and the next sync
# reads it. This many refusals in a row is not: say which files stop it (an N64 game's saves rolled back silently for
# days because two functions' files were one file on a disk that ignores capitals).
REFUSALS_BEFORE_ERROR = 3
PARTIAL_FUNCTIONS = 256  # more changed functions than this: one full query beats this many per-name lookups
# Saved-progress verifications (one per project) that compile at the same time. One shared lane made a small
# game's import wait 40 s behind a big game's check. Compiling is already capped for the whole app by
# compiler.py's slots (background work never takes the last one), so a second lane shares those compilers; it does
# not add any. DECOMP_VERIFICATION_PROJECTS changes it (1: one project at a time, as before).
VERIFICATION_PROJECTS = 2


# "unknown": a name the reviewed-tail recovery gives an address it can't classify (reviewed_code.py); a save of a
# project with one stopped at its own check ("symbol 'AW' has an invalid name, address, size or kind")
SYMBOL_KINDS = ("func", "data", "string", "jtbl", "bss", "unknown")


def verification_projects() -> int:
    try:
        requested = int(os.environ.get('DECOMP_VERIFICATION_PROJECTS', '0'))
    except ValueError:
        requested = 0
    return max(1, min(16, requested)) if requested > 0 else VERIFICATION_PROJECTS
# The last published database manifest, the base of a three-way merge, kept apart from the shared compressed text
# store. Each publish has a new revision, so the manifest (13 MB on a big game) is new text every time: in
# progress_state's compressed columns every sync left the previous one behind as an unused payload (a big game's
# database grew by 17 GB of them) and hashed and compressed it inside the writer transaction. One row per project,
# compressed here before the transaction and replaced in place, reuses its own pages and leaves nothing behind.
MANIFEST_SCHEMA = ("CREATE TABLE IF NOT EXISTS progress_manifests("
                   "project_id INTEGER PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, manifest BLOB NOT NULL)")
MANIFEST_LEVEL = 1  # zlib level: a 13 MB manifest compresses about as well at 1 and several times faster than at 6


def _hash(text: str | None) -> str | None:
    """A file's identity in the baseline; None keeps a missing file apart from an empty one."""
    return None if text is None else hashlib.sha1(text.encode("utf-8")).hexdigest()


STAT_HASH_CACHE_LIMIT = 65_536
RACY_CLEAN_NS = 1_000_000_000  # 1 second, matching Git's racy-clean index rule
MAX_BASELINES = 8  # per-project _Baseline caches (each holds a manifest string + file-hash maps)
MAX_SIGNATURES = 16  # per-project full directory stat tuples


class StatHashCache:
    """Bounded LRU cache mapping a file's stat identity to its SHA-1 digest.

    Applies Git's racy-clean rule: any file whose mtime or ctime is within 1 second of `now_ns`
    is never trusted from the cache and never admitted until it ages past the racy window,
    guaranteeing same-millisecond / same-size overwrites are always re-read and hashed.
    """

    def __init__(self, limit: int = STAT_HASH_CACHE_LIMIT, racy_ns: int = RACY_CLEAN_NS):
        self.limit = max(1, int(limit))
        self.racy_ns = racy_ns
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple, str] = OrderedDict()
        self._joined: OrderedDict[tuple, str] = OrderedDict()

    @staticmethod
    def key(path: Path | str, info: os.stat_result) -> tuple:
        return (os.fspath(path), info.st_dev, info.st_ino, info.st_size,
                info.st_mtime_ns, info.st_ctime_ns, info.st_mode)

    def is_racy(self, info: os.stat_result, now_ns: int | None = None) -> bool:
        if now_ns is None:
            now_ns = _time_ns()
        return (abs(now_ns - info.st_mtime_ns) < self.racy_ns
                or abs(now_ns - info.st_ctime_ns) < self.racy_ns)

    def get(self, path: Path | str, info: os.stat_result, *, now_ns: int | None = None) -> str | None:
        if self.is_racy(info, now_ns):
            return None
        key = self.key(path, info)
        with self._lock:
            digest = self._entries.get(key)
            if digest is not None:
                self._entries.move_to_end(key)
            return digest

    def put(self, path: Path | str, info: os.stat_result, digest: str, *, now_ns: int | None = None) -> bool:
        if self.is_racy(info, now_ns):
            return False
        key = self.key(path, info)
        with self._lock:
            self._entries[key] = digest
            self._entries.move_to_end(key)
            while len(self._entries) > self.limit:
                self._entries.popitem(last=False)
        return True

    def get_joined(self, top_key: tuple) -> str | None:
        with self._lock:
            digest = self._joined.get(top_key)
            if digest is not None:
                self._joined.move_to_end(top_key)
            return digest

    def put_joined(self, top_key: tuple, digest: str) -> None:
        with self._lock:
            self._joined[top_key] = digest
            self._joined.move_to_end(top_key)
            while len(self._joined) > 64:
                self._joined.popitem(last=False)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._joined.clear()


_stat_hash_cache = StatHashCache()


def _config_key(proj, cfg: dict) -> str:
    """A digest of only the settings a progress folder's manifest is rendered from.

    Spending, check marks and the stored revision change constantly and must not look like a manifest edit; a title,
    compiler, instructions, claim order, priority, layout source or fingerprint does.

    Two digests, "settings:profiles": the second is of the one-function compiler profiles alone, which a tool call may
    leave for the next publication like the match they belong to (_blocking_settings)."""
    rom = cfg.get("rom") or {}
    settings = [proj["name"], cfg.get("platform"), rom.get("sha1"), rom.get("file"), cfg.get("compiler"),
                cfg.get("compiler_ranges") or [], cfg.get("instructions") or "", cfg.get("claim_order") or "", cfg.get("priority") or [],
                cfg.get("auto_compiler"), bool(cfg.get("knowledge_auto"))]
    digest = lambda value: hashlib.sha1(json.dumps(value, sort_keys=True, default=str).encode("utf-8")).hexdigest()
    return f"{digest(settings)}:{digest(cfg.get('function_compilers') or {})}"


def _blocking_settings(config_key: str | None) -> str | None:
    """The part of a config key whose change a tool call publishes at once (not the one-function profiles)."""
    return None if config_key is None else config_key.partition(":")[0]


@dataclass
class _Snapshot:
    files: dict[str, str]
    manifest: str | None = None

    @classmethod
    def of(cls, files: dict[str, str]) -> _Snapshot:
        return cls({name: _hash(text) for name, text in files.items()}, files.get(saves.MANIFEST))

    def changed(self, changes: dict[str, str | None], manifest: str | None) -> _Snapshot:
        files = dict(self.files)
        for name, text in changes.items():
            fingerprint = _hash(text)
            if fingerprint is None:
                files.pop(name, None)
            else:
                files[name] = fingerprint
        return _Snapshot(files, self.manifest if manifest is None else manifest)


@dataclass
class _Baseline:
    disk: _Snapshot
    projected: _Snapshot
    dirty_token: str | None = None
    config_key: str | None = None
    # The projected manifest is the one in progress_manifests, so an unchanged one need not be written again. False
    # for a baseline read from the older compressed columns (or none): its next write moves the manifest over.
    stored: bool = False


def _pack_manifest(baseline: _Baseline, old: _Baseline | None):
    """What `_write_state` stores for the projected manifest, compressed before the writer transaction starts:
    ... (Ellipsis) when the stored one is already this text, None when there is none."""
    manifest = baseline.projected.manifest
    if old is not None and old.stored and old.projected.manifest == manifest:
        return ...
    return None if manifest is None else zlib.compress(manifest.encode("utf-8"), MANIFEST_LEVEL)


def _stored_manifest(store, project_id: int) -> str | None:
    if store.one("SELECT 1 FROM sqlite_master WHERE type='table' AND name='progress_manifests'") is None:
        return None
    row = store.one("SELECT manifest FROM progress_manifests WHERE project_id=?", project_id)
    return None if row is None else zlib.decompress(row["manifest"]).decode("utf-8")


@dataclass
class _State:
    dirty_token: str | None
    config_key: str | None


@dataclass
class _Dirty:
    token: str | None = None
    functions: bool = False
    headers: bool = False
    metadata: bool = False


class _FolderChanged(Exception):
    """The folder moved while a sync was applying its contribution; its transaction must roll back."""


class _RestartSync(Exception):
    """Prepared saved inputs changed while compiler admission released the project lock."""


class _SyncOvertaken(Exception):
    """Another saved verifier installed foreground-safe inputs while this import waited."""


class _StillFailing(NetworkError):
    """The last sync's failure again, nothing it reads having changed since (RETRY_FAILED_SECONDS)."""


@phase('progress_files')
def _read(folder: Path, *, cache=None) -> dict[str, str]:
    if cache is not None:cache=cache.scan()
    # A git/editor update can remove a file between glob, lstat and read. Retry
    # only this read-only capture; never apply a partial snapshot or replay writes.
    for attempt in range(3):
        try:
            return _read_once(folder, cache=cache)
        except FileNotFoundError:
            if attempt == 2:
                raise


def _same_stat(a: os.stat_result, b: os.stat_result) -> bool:
    """Whether two stat results describe the same file version (ignoring access time, which reading updates)."""
    return (a.st_dev == b.st_dev and a.st_ino == b.st_ino and a.st_size == b.st_size
            and a.st_mtime_ns == b.st_mtime_ns and a.st_ctime_ns == b.st_ctime_ns and a.st_mode == b.st_mode)


def _has_conflict_markers(text: str) -> bool:
    """Fast check for Git conflict markers without splitting large files into lines in the common case."""
    if "<<<<<<<" not in text and "=======" not in text and ">>>>>>>" not in text:
        return False
    return any(line.startswith(("<<<<<<<", "=======", ">>>>>>>")) for line in text.splitlines())


def _saved_files(folder: Path):
    """List the saved inputs with their metadata, keeping relative names for the manifest."""
    directories = (("src", ".c"), ("best", ".c"), ("include", ".h"))
    for directory, _ in directories:
        if (folder / directory).is_symlink():
            raise NetworkError(f"Progress folder {directory!r} is a symbolic link. Replace it with a regular directory and try again.")
    for name in saves.TOP_FILES:
        path = folder / name
        try:
            info = os.stat(path, follow_symlinks=False)
        except FileNotFoundError:
            continue
        yield name, path, info
    is_windows = os.name == "nt"
    for directory, suffix in directories:
        parent = folder / directory
        try:
            entries = os.scandir(parent)
        except (FileNotFoundError, NotADirectoryError):
            continue
        prefix = f"{directory}/"
        with entries as children:
            for entry in children:
                ename = entry.name
                matched = os.path.normcase(ename).endswith(suffix) if is_windows else ename.endswith(suffix)
                if matched:
                    path = parent / ename
                    # Windows directory entries omit the device and inode needed by the file cache.
                    info = os.stat(path, follow_symlinks=False) if is_windows else entry.stat(follow_symlinks=False)
                    yield prefix + ename, path, info


def _read_once(folder: Path, *, cache=None) -> dict[str, str]:
    files = {}
    for relative, path, info in _saved_files(folder):
        mode = info.st_mode
        if stat.S_ISLNK(mode):
            raise NetworkError(f"Progress file {relative!r} is a symbolic link. Replace it with a regular file and try again.")
        if not stat.S_ISREG(mode):
            raise NetworkError(f"Progress path {relative!r} is not a regular file. Move the conflicting path and try again.")
        text = cache.get(path, info) if cache is not None else None
        if text is None:
            text = path.read_text(encoding="utf-8")
            if _has_conflict_markers(text):
                raise NetworkError("Resolve the git conflicts in progress before continuing this project.")
            if cache is not None and _same_stat(info, os.stat(path, follow_symlinks=False)):
                cache.put(path, info, text)
        files[relative] = text
    # A format 2 save's notes and verification records are their own files: everything after this reads the one
    # joined manifest, as it did before (saves.join_files).
    return saves.join_files(files)


@phase('progress_files')
def _snapshot_hashes(folder: Path, *, cache=None, hash_cache: StatHashCache = _stat_hash_cache) -> dict[str, str]:
    """Compute the same `{relative: sha1}` dict as `_Snapshot.of(_read(folder)).files`, using `hash_cache`
    to avoid re-reading and re-hashing unchanged files older than the racy-clean window."""
    if cache is not None:
        cache = cache.scan()
    for attempt in range(3):
        try:
            return _snapshot_hashes_once(folder, cache=cache, hash_cache=hash_cache)
        except FileNotFoundError:
            if attempt == 2:
                raise


def _snapshot_hashes_once(folder: Path, *, cache=None, hash_cache: StatHashCache = _stat_hash_cache) -> dict[str, str]:
    hashes: dict[str, str] = {}
    top_entries: list[tuple[str, str, os.stat_result]] = []
    now_ns = _time_ns()
    folder_str = os.fspath(folder)
    sep = os.sep
    directories = (("src", ".c"), ("best", ".c"), ("include", ".h"))
    for directory, _ in directories:
        if os.path.islink(f"{folder_str}{sep}{directory}"):
            raise NetworkError(f"Progress folder {directory!r} is a symbolic link. Replace it with a regular directory and try again.")
    for name in saves.TOP_FILES:
        path_str = f"{folder_str}{sep}{name}"
        try:
            info = os.stat(path_str, follow_symlinks=False)
        except FileNotFoundError:
            continue
        mode = info.st_mode
        if stat.S_ISLNK(mode):
            raise NetworkError(f"Progress file {name!r} is a symbolic link. Replace it with a regular file and try again.")
        if not stat.S_ISREG(mode):
            raise NetworkError(f"Progress path {name!r} is not a regular file. Move the conflicting path and try again.")
        top_entries.append((name, path_str, info))
    is_windows = os.name == "nt"
    for directory, suffix in directories:
        parent_str = f"{folder_str}{sep}{directory}"
        try:
            entries = os.scandir(parent_str)
        except (FileNotFoundError, NotADirectoryError):
            continue
        prefix = f"{directory}/"
        with entries as children:
            for entry in children:
                ename = entry.name
                if not (os.path.normcase(ename).endswith(suffix) if is_windows else ename.endswith(suffix)):
                    continue
                path_str = entry.path
                info = os.stat(path_str, follow_symlinks=False) if is_windows else entry.stat(follow_symlinks=False)
                mode = info.st_mode
                relative = prefix + ename
                if stat.S_ISLNK(mode):
                    raise NetworkError(f"Progress file {relative!r} is a symbolic link. Replace it with a regular file and try again.")
                if not stat.S_ISREG(mode):
                    raise NetworkError(f"Progress path {relative!r} is not a regular file. Move the conflicting path and try again.")
                digest = hash_cache.get(path_str, info, now_ns=now_ns)
                if digest is None:
                    path = Path(path_str)
                    text = cache.get(path, info) if cache is not None else None
                    verified = text is not None
                    if text is None:
                        text = path.read_text(encoding="utf-8")
                        if _has_conflict_markers(text):
                            raise NetworkError("Resolve the git conflicts in progress before continuing this project.")
                        verified = _same_stat(info, os.stat(path_str, follow_symlinks=False))
                        if cache is not None and verified:
                            cache.put(path, info, text)
                    digest = _hash(text)
                    if verified:
                        hash_cache.put(path_str, info, digest, now_ns=now_ns)
                hashes[relative] = digest
    if top_entries:
        any_racy = any(hash_cache.is_racy(info, now_ns) for _, _, info in top_entries)
        top_key = tuple((name, *hash_cache.key(path_str, info)) for name, path_str, info in top_entries)
        manifest_digest = None if any_racy else hash_cache.get_joined(top_key)
        if manifest_digest is None:
            top_files: dict[str, str] = {}
            all_verified = True
            for relative, path_str, info in top_entries:
                path = Path(path_str)
                text = cache.get(path, info) if cache is not None else None
                if text is None:
                    text = path.read_text(encoding="utf-8")
                    if _has_conflict_markers(text):
                        raise NetworkError("Resolve the git conflicts in progress before continuing this project.")
                    still_same = _same_stat(info, os.stat(path_str, follow_symlinks=False))
                    if cache is not None and still_same:
                        cache.put(path, info, text)
                    all_verified = all_verified and still_same
                top_files[relative] = text
            joined = saves.join_files(top_files)
            if saves.MANIFEST in joined:
                manifest_digest = _hash(joined[saves.MANIFEST])
                if not any_racy and all_verified:
                    hash_cache.put_joined(top_key, manifest_digest)
        if manifest_digest is not None:
            hashes[saves.MANIFEST] = manifest_digest
    return hashes


def _committed_layout(folder: Path) -> dict[str, int]:
    """Each function's address by name in the folder's last commit; empty without one that can be read."""
    from .repository_git import git
    try:
        manifest = json.loads(git(folder, "show", f"HEAD:./{saves.MANIFEST}"))
        return {entry["name"]: entry["vram"] for entry in manifest["layout"] if isinstance(entry["vram"], int)}
    except (NetworkError, ValueError, TypeError, KeyError):
        return {}


def _follow_renames(net, store, pid: int, folder: Path, disk: dict[str, str], manifest: dict, files: list[str],
                    layout: set[str], report) -> None:
    """Save each match in `files`, under a name its function no longer has, as the function's current name too, for
    the normal check to judge. Its old name's address, in the folder or its last commit, says which function it is.
    Moved to unlisted/ alone, which Git ignores, a match became a deletion that a merge then took as intended.
    Only when that is certain: one open function at the address, with no match saved. The caller keeps the
    original in unlisted/."""
    old = _committed_layout(folder)
    for name, info in (manifest.get("functions") or {}).items():
        if isinstance(info, dict) and isinstance(info.get("vram"), int):
            old.setdefault(name, info["vram"])
    old.update((entry["name"], entry["vram"]) for entry in manifest.get("layout") or []
               if isinstance(entry, dict) and isinstance(entry.get("vram"), int))
    rows = metadata_rows(store, ("name", "vram", "status"),
                         "SELECT name,vram,status FROM functions WHERE project_id=?", pid)
    at, current = {}, {row["name"] for row in rows}
    for row in rows:
        at.setdefault(row["vram"], []).append(row)
    # Its C can also call functions renamed since: `updateHudMessages()` no longer links once that is func_800694C0.
    renames = {name: at[vram][0]["name"] for name, vram in old.items()
               if name not in current and len(at.get(vram, ())) == 1}
    by_file = {saves._source_file(name): name for name in renames}
    followed = []
    for path in files:
        name = by_file.get(Path(path).name)
        if name is None:
            continue
        row = at[old[name]][0]
        target = "src/" + saves._source_file(row["name"])
        if (row["status"] != "open" or Path(target).name not in layout or target in disk
                or (folder / target).exists()):
            continue
        text = rename_identifiers(disk[path], renames)
        temporary = folder / (target + ".tmp")
        temporary.write_text(text, encoding="utf-8", newline="\n")
        os.replace(temporary, folder / target)
        disk[target] = text
        followed.append(f"{name} -> {row['name']}")
    if followed:
        shown = ", ".join(followed[:5]) + (f" and {len(followed) - 5} more" if len(followed) > 5 else "")
        report(f"{shown}: saved match(es) of renamed functions, saved under their new names to be checked")


def _repair(net, pid: int, folder: Path, disk: dict[str, str], report) -> dict[str, str]:
    """What a folder an older version wrote lacks, put right before it's checked (#167: a PS2 project's folder, kept
    since before the folder was read back, stopped opening):
    - a header its manifest names but include/ lacks is written again from the project: it's the app's own output;
    - a source in src/ or best/ of no function in its layout nor in the project (a function's file under a name it
      no longer has) moves to unlisted/, kept as it is and not judged, so it stops the project no more. A
      match whose function was renamed is first saved under its new name too (_follow_renames). One the
      project still has is added to the layout from the database, unless another layout entry holds its address
      (a layout edit renamed it): that one is left, and `_manifest` refuses that edit.
    A manifest it can't read, or one with no layout, is left to `_manifest` to say what's wrong."""
    store = net.project_store(pid) if hasattr(net, "project_store") else net.store
    try:
        manifest = json.loads(disk[saves.MANIFEST])
        headers = dict(manifest.get("headers") or {})
        layout = {saves._source_file(entry["name"]) for entry in manifest.get("layout") or []}
    except (ValueError, TypeError, KeyError, AttributeError):
        return disk
    if not layout:
        return disk
    disk = dict(disk)
    for unit, file in headers.items():
        name = f"include/{file}"
        if isinstance(unit, str) and isinstance(file, str) and Path(file).name == file and file.endswith(".h") \
                and name not in disk:
            disk[name] = net._context(pid, unit)["header"]
            (folder / "include").mkdir(exist_ok=True)
            (folder / name).write_text(disk[name], encoding="utf-8")
            report(f"{name} was missing: written again from the project")
    left = sorted(name for name in disk if name.startswith(("src/", "best/")) and Path(name).name not in layout)
    if left:
        rows = metadata_rows(store, ("name", "vram", "size", "status"),
                             "SELECT name,vram,size,status FROM functions WHERE project_id=?", pid)
        by_file = {saves._source_file(row["name"]): row for row in rows}
        left = [name for name in left if Path(name).name not in by_file]
        # A function the project has whose C was saved but whose layout entry never reached the folder (an N64
        # game's split function: its src/ file was written, the manifest kept the layout from before the split).
        # `_manifest` refused the folder, and since every tool call syncs first, every helper's every tool failed
        # with "Add func_… to the function layout". The database knows where it is: add it, when no entry of the
        # layout holds its address (one that does is a layout edit that renamed it, which `_manifest` refuses).
        by_vram = {entry.get("vram"): entry for entry in manifest.get("layout") or []
                   if isinstance(entry, dict) and isinstance(entry.get("vram"), int)}
        missing = sorted({Path(name).name for name in disk if name.startswith(("src/", "best/"))
                          and Path(name).name not in layout and Path(name).name in by_file})
        added = []
        renamed = []
        for file in missing:
            row = by_file[file]
            if not (isinstance(row["vram"], int) and isinstance(row["size"], int) and row["size"] > 0):
                continue
            existing = by_vram.get(row["vram"])
            if existing is None:
                entry = {"name": row["name"], "vram": row["vram"], "size": row["size"],
                         "status": "asm" if row["status"] == "asm" else "open"}
                manifest["layout"].append(entry)
                by_vram[row["vram"]] = entry
                layout.add(file)
                added.append(row["name"])
            else:
                old_name = existing["name"]
                old_file = saves._source_file(old_name)
                if (re.match(r"^(?:func|sub)_[0-9A-Fa-f]+", str(old_name))
                        and f"src/{old_file}" not in disk and f"best/{old_file}" not in disk):
                    existing["name"] = row["name"]
                    layout.discard(old_file)
                    layout.add(file)
                    renamed.append(f"{old_name} -> {row['name']}")
        if added or renamed:
            manifest["layout"].sort(key=lambda entry: (entry.get("vram") if isinstance(entry.get("vram"), int)
                                                       else -1, str(entry.get("name"))))
            disk[saves.MANIFEST] = (saves.manifest_text(manifest) if manifest.get("format") in saves.SPLIT_FORMATS
                                    else json.dumps(manifest, indent=1) + "\n")
            for name, text in saves.split_manifest(disk[saves.MANIFEST]).items():
                (folder / name).write_text(text, encoding="utf-8")
            if added:
                shown = ", ".join(added[:5]) + (f" and {len(added) - 5} more" if len(added) > 5 else "")
                report(f"{shown}: saved C of the project's function(s) the folder's layout lacked; added to the layout")
            if renamed:
                shown = ", ".join(renamed[:5]) + (f" and {len(renamed) - 5} more" if len(renamed) > 5 else "")
                report(f"{shown}: updated stale auto-generated layout name(s) in progress/decompdecomp.json")
    if _ignores_case(folder):
        # A file spelled like a former name that differs only in capitals from a current function's (a rename after
        # two names clashed) is that function's file on this disk: it would hide the function's real C forever.
        known = {saves._source_file(row["name"]) for row in metadata_rows(store, ("name",),
                 "SELECT name FROM functions WHERE project_id=?", pid)}
        folded = {name.lower() for name in known}
        left = sorted(set(left) | {name for name in disk if name.startswith(("src/", "best/"))
                                   and Path(name).name not in known and Path(name).name.lower() in folded})
    if matches := [name for name in left if name.startswith("src/")]:
        _follow_renames(net, store, pid, folder, disk, manifest, matches, layout, report)
    for name in left:
        kept = folder / "unlisted" / name
        kept.parent.mkdir(parents=True, exist_ok=True)
        # An earlier file there can be the only copy of other C: never replace it with this one.
        number = 1
        while kept.exists() and kept.read_bytes() != (folder / name).read_bytes():
            number += 1
            kept = (folder / "unlisted" / name).with_suffix(f".{number}.c")
        os.replace(folder / name, kept)
        del disk[name]
    if left:
        report(f"{len(left)} file(s) in src/ and best/ are of no function of the project (a function's file under a "
               "name it no longer has): moved to unlisted/, kept and not judged")
    return disk


def _ignores_case(folder: Path) -> bool:
    """Whether the disk holding `folder` treats File.c and file.c as one file (macOS and Windows by default)."""
    for path in (folder / "src", folder):
        if path.is_dir() and path.name.swapcase() != path.name:
            other = path.with_name(path.name.swapcase())
            try:
                return other.exists() and os.path.samefile(path, other)
            except OSError:
                return False
    return False


def case_clash(store, pid: int, folder: Path) -> str | None:
    """Why saving must wait, when two functions' names differ only in capitals on a disk that ignores them.

    Their src/ files are one file there: each sync found the other function's file where it meant to write,
    took it for an editor's change, rolled back and tried again, so an N64 game's saves and commits never
    finished and every checkpoint said its progress changed while capturing it."""
    rows = store.all("SELECT name FROM functions WHERE project_id=? AND lower(name) IN (SELECT lower(name) FROM "
                     "functions WHERE project_id=? GROUP BY lower(name) HAVING COUNT(*)>1) ORDER BY lower(name),name",
                     pid, pid)
    if not rows or not _ignores_case(folder):
        return None
    groups: dict[str, list[str]] = {}
    for row in rows:
        groups.setdefault(row["name"].lower(), []).append(row["name"])
    shown = "; ".join(" and ".join(f"`{name}`" for name in names) for names in list(groups.values())[:3])
    more = f" (and {len(groups)-3} more)" if len(groups) > 3 else ""
    return (f"Functions {shown}{more} differ only in capitals, and this disk ignores capitals in file names, so their "
            "saved C would be one file. Rename one of each pair (Rename… on its function page, or a helper's "
            "rename_symbol); saving continues after the rename.")


# #158: preserve assembly-local names in progress manifests.
NAME = re.compile(r"[A-Za-z_]\w*|\.L[0-9A-F]+")
# GCC 2.95 (agbcp) names a class's secondary vtables and plain destructors with dots: linker symbols, never a source
# file's name, so only the symbols list takes them (`__vt_11ScriptScene.15HardwareContext`, `_._14TilePoolRef756`)
GNU_SECONDARY_VTABLE = re.compile(r"__vt_[0-9]+[A-Za-z_]\w*(?:\.[0-9]+[A-Za-z_]\w*)+")
GNU_SIMPLE_DESTRUCTOR = re.compile(r"_\._([1-9][0-9]*)([A-Za-z_]\w*)")


def _valid_symbol_name(symbol: dict) -> bool:
    name = symbol.get("name", "")
    if not isinstance(name, str):
        return False
    if NAME.fullmatch(name):
        return True
    if symbol.get("kind", "data") == "data" and GNU_SECONDARY_VTABLE.fullmatch(name):
        return True
    destructor = GNU_SIMPLE_DESTRUCTOR.fullmatch(name) if symbol.get("kind") == "func" else None
    return bool(destructor and destructor.group(1) == str(len(destructor.group(2))))  # the length is the class name's


@phase('progress_manifest')
def _manifest(files: dict[str, str], cfg: dict, known_names=()) -> dict:
    try:
        manifest = json.loads(files[saves.MANIFEST])
        if manifest["format"] not in saves.FORMATS or manifest["game"]["sha1"] != cfg["rom"]["sha1"]:
            raise ValueError("it is another game, or not a format this version reads (%s)"
                             % ", ".join(map(str, saves.FORMATS)))
        for file in (manifest.get("headers") or {}).values():
            if Path(file).name != file or "include/" + file not in files:
                raise ValueError(f"header {file!r} is not a file in include/")
        layout = {f["name"]: f for f in manifest.get("layout", [])}
        if len(layout) != len(manifest.get("layout", [])):
            raise ValueError("a function is listed twice in layout")
        # Saves written before the writer left them out can list a function of no bytes (a GBA split of data).
        # With no saved C it says nothing: left out rather than refusing the whole save.
        empty = [name for name, entry in layout.items() if entry.get("size") == 0
                 and not any(f"{kind}/{saves._source_file(str(name))}" in files for kind in ("src", "best"))]
        if empty:
            for name in empty:
                del layout[name]
            manifest["layout"] = [entry for entry in manifest["layout"] if entry["name"] in layout]
        for name, entry in layout.items():
            if (not (IDENT.fullmatch(name) or LOCAL_PIECE.fullmatch(name)) or not isinstance(entry["vram"], int)
                    or not isinstance(entry["size"], int) or entry["size"] <= 0
                    or entry.get("status", "open") not in ("open", "asm")):
                raise ValueError(f"layout entry {name!r} needs a name, an integer vram and a size above 0")
        from .recovered_saves import validate as validate_recovered
        validate_recovered(manifest)
        compiler = manifest.get("compiler")
        if compiler is not None and not isinstance(compiler, dict):
            raise ValueError("compiler is not an object")
        if not isinstance(manifest.get("symbols", []), list) or not isinstance(manifest.get("notes", []), list) \
                or not isinstance(manifest.get("knowledge", []), list) \
                or not isinstance(manifest.get("set_aside", []), list):
            raise ValueError("symbols, notes, knowledge and set_aside must be lists")
        for symbol in manifest.get("symbols", []):
            if (not isinstance(symbol, dict) or not (IDENT.fullmatch(symbol.get("name", "")) or ASM_LOCAL.fullmatch(symbol.get("name", "")) or _valid_symbol_name(symbol))
                    or not isinstance(symbol.get("address"), int) or not isinstance(symbol.get("size", 0), int)
                    or symbol.get("kind", "data") not in SYMBOL_KINDS):
                raise ValueError(f"symbol {symbol.get('name')!r} has an invalid name, address, size or kind")
        types = manifest.get("global_types", [])
        if not isinstance(types, list):
            raise ValueError("global_types must be a list")
        for item in types:
            if (not isinstance(item, dict) or not isinstance(item.get("address"), int)
                    or not isinstance(item.get("type"), str) or not item["type"] or len(item["type"]) > 80
                    or not isinstance(item.get("source", ""), str)):
                raise ValueError("a global type needs an integer address and a type")
        gdescs = manifest.get("global_descriptions", [])
        if not isinstance(gdescs, list):
            raise ValueError("global_descriptions must be a list")
        for item in gdescs:
            if (not isinstance(item, dict) or not isinstance(item.get("address"), int)
                    or not isinstance(item.get("description", ""), str)
                    or not isinstance(item.get("polished", False), bool)):
                raise ValueError("a global description needs an integer address and text")
        for note in manifest.get("notes", []):
            if (not isinstance(note, dict) or not isinstance(note.get("text"), str)
                    or note.get("function") is not None and not isinstance(note.get("function"), str)
                    or not isinstance(note.get("by", ""), str)):
                raise ValueError("a note is malformed")
        if any(not isinstance(item, str) for item in manifest.get("knowledge", [])):
            raise ValueError("knowledge must be a list of text")
        if not isinstance(manifest.get('knowledge_evidence', {}), dict):
            raise ValueError('knowledge_evidence must be an object')
        for item in manifest.get("set_aside", []):
            if (not isinstance(item, dict) or not (IDENT.fullmatch(item.get("name", "")) or LOCAL_PIECE.fullmatch(item.get("name", "")))
                    or not isinstance(item.get("vram"), int)
                    or any(key in item and not isinstance(item[key], str) for key in ("asm_code", "asm_twin"))
                    or "not_c" in item and (not isinstance(item["not_c"], dict)
                        or any(not isinstance(value, dict)
                               or not all(isinstance(value.get(field), str if field != "t" else (int, float))
                                          for field in ("model", "why", "t"))
                               for value in item["not_c"].values()))):
                raise ValueError(f"set_aside entry {item.get('name')!r} is malformed")
        if "" not in (manifest.get("headers") or {}):
            raise ValueError("headers must name the project-wide header (the empty name)")
        source_files = {saves._source_file(name) for name in layout}
        known_by_file = {saves._source_file(name): name for name in known_names}
        for name in files:
            if name.startswith(("src/", "best/")) and Path(name).name not in source_files:
                symbol = known_by_file.get(Path(name).name, Path(name).stem)
                raise NetworkError(f"Add {symbol} to the function layout in progress/decompdecomp.json before continuing.")
        functions = {}
        for name, info in layout.items():
            if Path(name).name != name or "\\" in name or "/" in name:
                raise ValueError(f"layout name {name!r} is not a function name")
            previous = manifest.get("functions", {}).get(name, {})
            if f"src/{saves._source_file(name)}" in files:
                functions[name] = {"vram": info["vram"], "matched_by": previous.get("matched_by", ""),
                                   "readable": previous.get("readable", False)}
            elif f"best/{saves._source_file(name)}" in files:
                functions[name] = {"vram": info["vram"], "best_by": previous.get("best_by", "")}
            elif "matched_by" in previous and isinstance(previous.get("build"), str):
                # a match a full repository's build holds: listed, with no copy in the save (build_copies.py)
                functions[name] = {"vram": info["vram"], "matched_by": previous["matched_by"],
                                   "readable": previous.get("readable", False), "build": previous["build"]}
        manifest["functions"] = functions
        return manifest
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        # #158: the one sentence alone gave no way to see which part of a big manifest was rejected.
        why = e.args[0] if isinstance(e, ValueError) and e.args else f"{type(e).__name__} {e}"
        raise NetworkError(f"Fix progress/decompdecomp.json: it must describe this game and reference existing headers ({why}).") from None


def _merge_manifest(old, new, current, key: str = ""):
    """Apply database fields changed since the baseline onto the current saved manifest."""
    if isinstance(old, dict) and isinstance(new, dict) and isinstance(current, dict):
        merged = dict(current)
        for field in old.keys() | new.keys():
            if old.get(field) == new.get(field):
                continue
            if field not in new:
                merged.pop(field, None)
            elif field in old and field in current:
                merged[field] = _merge_manifest(old[field], new[field], current[field], field)
            else:
                merged[field] = new[field]
        return merged
    if key in ("layout", "symbols", "set_aside", "notes", "knowledge", "global_types", "recovered") \
            and all(isinstance(value, list) for value in (old, new, current)):
        def identity(item):
            if key == "knowledge":
                return item if isinstance(item, str) else None
            if key == "notes" and isinstance(item, dict):
                return (item.get("function"), item.get("text"), item.get("by", ""))
            if isinstance(item, dict):
                if key == "global_types":
                    return item.get("address")  # (a typed global may still have its D_ name: the address is its identity)
                return (item.get("name"),item.get("vram")) if key == "set_aside" else item.get("name")
            return None

        old_items = {identity(item): item for item in old if identity(item) is not None}
        new_items = {identity(item): item for item in new if identity(item) is not None}
        current_items = {identity(item): item for item in current if identity(item) is not None}
        for name in old_items.keys() | new_items.keys():
            if old_items.get(name) == new_items.get(name):
                continue
            if name not in new_items:
                current_items.pop(name, None)
            elif name in old_items and name in current_items:
                current_items[name] = _merge_manifest(old_items[name], new_items[name], current_items[name])
            else:
                current_items[name] = new_items[name]
        order = [identity(item) for item in current if identity(item) is not None]
        # Large symbol/layout lists otherwise search the growing order for every
        # entry while holding the project lock. Keep current duplicates and order.
        seen = set(order)
        for item in new:
            name = identity(item)
            if name is not None and name not in seen:
                order.append(name)
                seen.add(name)
        ordered = [item for item in current if identity(item) is None]
        ordered.extend(current_items[name] for name in order if name in current_items)
        return ordered
    return new


def _adopt_build_copies(folder: Path, local: dict, disk: dict[str, str], pending: dict[str, str],
                        removed: dict) -> int:
    """Drop a full repository save's copies of matches its build already holds, as the database renders them.

    A save from before build copies (build_copies.py), or one a pull or restore brought back, keeps every match's C in
    progress/src/ while the database renders those matches with `build` and no file. Every full check then saw each
    copy as changed saved C: one game's 2,056 identical copies were planned for verification on every progress commit,
    under the project's lock for over ten minutes, judged nothing, and stayed, so the next commit planned them again.
    A copy that is the build's own C is removed here and its manifest entry names the build file, as the render does;
    a copy that differs from the build (an edit, a newer match) is left as a contribution. Returns how many."""
    from . import build_copies
    root = build_copies.root_of(folder)
    held = {name: info["build"] for name, info in (local.get("functions") or {}).items()
            if isinstance(info, dict) and "matched_by" in info and isinstance(info.get("build"), str)}
    if root is None or not held or saves.MANIFEST not in disk:
        return 0
    manifest = json.loads(pending.get(saves.MANIFEST, disk[saves.MANIFEST]))
    functions = manifest.get("functions")
    if not isinstance(functions, dict):
        return 0
    adopted = 0
    for name, relative in held.items():
        path = f"src/{saves._source_file(name)}"
        info = functions.get(name)
        text = pending.get(path, disk.get(path))
        if (text is None or path in removed or not isinstance(info, dict) or "matched_by" not in info
                or not build_copies.same(build_copies.read(root, relative), saves._source_text(text))):
            continue
        pending.pop(path, None)
        removed[path] = None
        info["build"] = relative
        adopted += 1
    if adopted:
        pending[saves.MANIFEST] = saves.manifest_text(manifest)
    return adopted


def _reconcile_renames(store, pid, saved, rendered, disk, before, pending, removed, *, local=None):
    """Carry saved files through a database rename, preserving edits under the old filename."""
    if local is None:
        local = json.loads(rendered[saves.MANIFEST])
    if saved["layout"] == local["layout"]:
        return False
    local_names = {entry["name"] for entry in local["layout"]}
    missing = {entry["name"]: entry for entry in saved["layout"] if entry["name"] not in local_names}
    if not missing:
        return False
    rows = metadata_rows(store, ("name", "vram", "size", "original", "previous"),
        """SELECT name,vram,size,json_extract(meta,'$.naming.original_name') AS original,
           json_extract(meta,'$.naming.previous_name') AS previous FROM functions
           WHERE project_id=? AND json_extract(meta,'$.naming.name')=name""", pid)
    renames = {}
    for row in rows:
        for old in {row["original"], row["previous"]} & missing.keys():
            if (missing[old]["vram"], missing[old]["size"]) == (row["vram"], row["size"]):
                renames.setdefault(old, []).append(row["name"])
    renames = {old: new[0] for old, new in renames.items() if len(new) == 1}
    # Several former names of one function on disk can represent independent edits.
    counts = Counter(renames.values())
    renames = {old: new for old, new in renames.items() if counts[new] == 1}
    if not renames:
        return False

    merged = json.loads(pending.get(saves.MANIFEST, disk[saves.MANIFEST]))
    layout = {entry["name"]: entry for entry in merged["layout"]}
    for old, new in renames.items():
        entry = layout.pop(old, missing[old])
        layout.setdefault(new, dict(entry, name=new))
        for key in ("functions", "function_headers"):
            entries = merged.get(key) or {}
            if old in entries:
                entries.setdefault(new, entries.pop(old))
        for directory in ("src", "best"):
            source = f"{directory}/{saves._source_file(old)}"
            target = f"{directory}/{saves._source_file(new)}"
            if source == target or source not in disk:
                continue
            text = disk[source]
            if before is None or _hash(text) != before.files.get(source) or target not in rendered:
                renamed = rename_identifiers(text, renames)
                if target in disk and saves._source_text(disk[target]) != saves._source_text(renamed):
                    raise NetworkError(f"Both {source} and {target} contain saved C. Reconcile their edits before syncing.")
                if target not in rendered or saves._source_text(renamed) != saves._source_text(rendered[target]):
                    pending[target] = renamed
                elif target not in disk:
                    pending[target] = rendered[target]
            elif target not in disk:
                pending[target] = rendered[target]
            pending.pop(source, None)
            removed[source] = None
    merged["layout"] = list(layout.values())
    for entry in merged.get('recovered') or []:
        if isinstance(entry, dict) and entry.get('name') in renames:
            entry['name'] = renames[entry['name']]
    current_symbols = {(sym["name"], sym["address"]) for sym in local.get("symbols", [])}
    merged["symbols"] = [sym for sym in merged.get("symbols", [])
                         if (renames.get(sym["name"]), sym["address"]) not in current_symbols]
    pending[saves.MANIFEST] = saves.manifest_text(merged)
    return True


def _initial_merge(manifest: dict, projected: dict[str, str], disk: dict[str, str]) -> tuple[dict, dict[str, str]]:
    """A first sync has no deletion history, so keep database work while adding saved contributions."""
    local = json.loads(projected[saves.MANIFEST])
    for key in ("title", "compiler", "compiler_ranges", "instructions", "claim_order", "priority", "auto_compiler", "released",
                "knowledge_auto"):
        manifest[key] = local.get(key)

    identities = {"layout": lambda item: item.get("name"), "symbols": lambda item: item.get("name"),
                  "notes": lambda item: (item.get("function"), item.get("text"), item.get("by", "")),
                  "knowledge": lambda item: item, "set_aside": lambda item: (item.get("name"),item.get("vram"))}
    for key, identity in identities.items():
        current = manifest.get(key) or []
        known = {identity(item) for item in current}
        for item in local.get(key) or []:
            ident = identity(item)
            if ident not in known and (key != "layout" or not any(row.get("vram") == item.get("vram") for row in current)):
                current.append(item)
                known.add(ident)
        manifest[key] = current
    if records := _merge_manifest({}, local.get('knowledge_evidence', {}), manifest.get('knowledge_evidence', {})):
        manifest['knowledge_evidence'] = records

    headers = manifest.get("headers") or {}
    pending = {}
    for unit, file in (local.get("headers") or {}).items():
        if unit not in headers:
            headers[unit] = file
            name = "include/" + file
            if name in projected:
                pending[name] = projected[name]
    manifest["headers"] = headers
    manifest["function_headers"] = (manifest.get("function_headers") or {}) | (local.get("function_headers") or {})
    for name, text in projected.items():
        if name.startswith(("src/", "best/")) and name not in disk:
            pending[name] = text
    return manifest, pending


def _database_newer(net, proj, manifest: dict, stored_revision: int) -> set[str]:
    """The database matches that a first sync (no baseline) must keep over the folder's snapshot.

    A snapshot says when it was written (`saved_at`), and a positive manifest revision below the database's own last
    save means the folder predates that save. A manifest without a revision is from before revisions: use its
    `saved_at`. With neither, the folder can't be shown to be newer, so the database's matches win: a same-name stale
    file must not overwrite a match made after the folder was saved (#101 review)."""
    store = net.project_store(proj['id'])
    rows = store.all("SELECT name, matched_at FROM functions WHERE project_id=? AND status='matched'", proj["id"])
    revision = manifest.get("revision")
    if (isinstance(revision, int) and not isinstance(revision, bool) and revision > 0
            and revision < stored_revision):
        return {row["name"] for row in rows}
    saved_at = manifest.get("saved_at")
    if isinstance(saved_at, (int, float)) and not isinstance(saved_at, bool):
        return {row["name"] for row in rows
                if isinstance(row["matched_at"], (int, float)) and row["matched_at"] > saved_at}
    return {row["name"] for row in rows}


def source_name(path: str, known_names) -> str:
    file = Path(path).name
    return next((name for name in known_names if saves._source_file(name) == file), file.removesuffix('.c'))


_INCLUDE = re.compile(r'^[ \t]*#[ \t]*include[ \t]*["<]([^">]+)[">]', re.M)


def included_headers(files) -> set[str]:
    """The header file names the saved C and headers `#include` (by base name)."""
    names = set()
    for path, text in files.items():
        if isinstance(text, str) and path.endswith(('.c', '.h')) and path.startswith(('src/', 'best/', 'include/')):
            names.update(name.rsplit('/', 1)[-1] for name in _INCLUDE.findall(text))
    return names


def _verification_causes(paths, pending, full, previous, current):
    causes = []
    if pending:
        causes.append('pending-match')
    for prefix, label in (('include/', 'header'), ('src/', 'matched-source'), ('best/', 'candidate-source')):
        if any(path.startswith(prefix) for path in paths):
            causes.append(label)
    if saves.MANIFEST in paths:
        fields = {
            'compiler': ('compiler', 'compiler_ranges', 'function_compilers'),
            'symbols': ('symbols',),
            'layout': ('layout',),
            'header-selection': ('headers',),
            'assembly-selection': ('set_aside',),
        }
        changed_fields = [label for label, keys in fields.items()
                          if any(previous.get(key) != current.get(key) for key in keys)]
        causes.extend(changed_fields or ['manifest'])
    if full:
        causes.append('shared-or-initial-inputs')
    return causes or ['deferred-recheck']


def affected_functions(old, new, changed, rows, included=None):
    """Scope known per-function build inputs; unknown shared linking/layout changes require a full check.

    `included`: the header names the folder's files `#include` (included_headers). An include/ file no unit uses and
    nothing includes builds nothing: a unit's header left behind after its unit went away (a game's folder kept
    include/common_main.h) once made every sync rejudge all 1,135 saved functions, and each shutdown cut that pass off
    and left the matches it hadn't reached open. None (unknown) keeps the cautious full check."""
    from ..project import compiler_for

    # Symbol order and verdict notes do not alter linked bytes. Only actual symbol
    # changes are shared inputs; an assembly decision belongs to its own function.
    def symbols(data, named=True):
        # (unnamed: a function's own symbol only names a place the layout already gives, and a function gets one
        # when it is first renamed from its func_<address> name, so it is left out with the names)
        places = {f['vram'] for f in data.get('layout', [])}
        return sorted(json.dumps({k: v for k, v in entry.items() if named or k != 'name'}, sort_keys=True)
                      for entry in data.get('symbols', [])
                      if named or not (entry.get('kind') == 'func' and entry.get('address') in places))
    def layout(data):
        return {f['name']: (f['vram'], f['size']) for f in data.get('layout', [])}
    # A rename (polishing's rename_symbol) changes only names: every symbol keeps its address, size and kind, and every
    # function its place. That links the same bytes, so it isn't a shared change: the functions it renamed are
    # affected, and the callers and headers it rewrote are caught below as changed files. Treated as unknown, one
    # rename reopened all of a game's ~1,000 matches at once, and they came back one compile at a time.
    renamed = set()
    if symbols(old) != symbols(new):
        if symbols(old, named=False) != symbols(new, named=False):
            return None
        old_names = {e.get('name') for e in old.get('symbols', [])}
        new_names = {e.get('name') for e in new.get('symbols', [])}
        renamed |= old_names ^ new_names
    if layout(old) != layout(new):
        if sorted(layout(old).values()) != sorted(layout(new).values()):
            return None
        renamed |= set(layout(old)) ^ set(layout(new))
    old_headers, new_headers = old.get('headers') or {}, new.get('headers') or {}
    known_headers = {'include/'+file for mapping in (old_headers, new_headers) for file in mapping.values()}
    unknown = [path for path in changed if path.startswith('include/') and path not in known_headers]
    if unknown and (included is None or any(path.rsplit('/', 1)[-1] in included for path in unknown)):
        return None
    if bool(old.get('compiler')) != bool(new.get('compiler')):
        return None
    def assembly(data):
        return {(entry['name'],entry['vram']): entry.get('asm_code')
                for entry in data.get('set_aside', [])}
    previous_assembly, current_assembly = assembly(old), assembly(new)
    affected = {name for name,address in previous_assembly.keys() | current_assembly.keys()
                if ((name,address) in previous_assembly) != ((name,address) in current_assembly)
                or previous_assembly.get((name,address)) != current_assembly.get((name,address))}
    affected |= {row['name'] for row in rows if row['name'] in renamed}
    for row in rows:
        name, unit = row['name'], row['unit'] or ''
        previous = old_headers.get(unit, old_headers.get(''))
        current = new_headers.get(unit, new_headers.get(''))
        compiler_changed = bool(old.get('compiler')) and compiler_for(old, row['vram'], row) != compiler_for(new, row['vram'], row)
        if (compiler_changed or
            previous != current or (current and 'include/'+current in changed) or
            f'src/{saves._source_file(name)}' in changed or f'best/{saves._source_file(name)}' in changed):
            affected.add(name)
    return affected


# Automatic syncs check saved C that is byte-identical to the database's own verdict again at most this often
# (minutes; 0: on every sync). Settings, "Re-check unchanged saved matches" (settings.json saved_recheck_minutes).
RECHECK_MINUTES = 60

# How long tool calls leave a database-only change unpublished (see Progress.deferring).
DEFER_SECONDS = 10


class ProgressPaused(NetworkError):
    """The user paused saved-progress verification: their choice, so a tool call that would change the project waits
    for them (Progress.tolerating doesn't pass over it)."""


class ProgressMoved(NetworkError):
    """The saved files changed under a call (a save, a pull, a recheck) before it changed anything. Nothing was recorded, so
    the call is safe to run again once the project settles: tools do that for the agent (tools._invoke)."""


@dataclass
class _Recheck:
    folder: Path
    signature: tuple
    functions: set[str] = field(default_factory=set)
    foreground: bool = False
    ready: bool = False
    acknowledged: tuple | None = None


@dataclass(eq=False)
class _Publication:
    signature: tuple
    rechecks: dict[str, _Recheck]


def _reverify_key(pid: int) -> str:
    return f"saved_reverify:{pid}"


def reopened(store, pid: int) -> set[str]:
    """Matches an older version reopened before judging. Keep their recovery path after an update."""
    row = store.one("SELECT value FROM settings WHERE key=?", _reverify_key(pid))
    return set(json.loads(row["value"])) if row else set()


def resume_reopened(net, slug: str, log) -> dict:
    """Judge again the matches an interrupted check left open, from the exact C and headers they matched with before
    (match_reconciliation's recorded evidence): one that still builds the original bytes is matched again; one that
    no longer does keeps that C as its best attempt. Either way it leaves the list."""
    from . import match_reconciliation
    pid = net.store.one("SELECT id FROM projects WHERE slug=?", slug)["id"]
    store = net.project_store(pid)
    names = reopened(store, pid)
    if not names:
        return {"matched": 0, "attempts": 0}
    log(f"Checking again {len(names)} matches an interrupted saved-progress check left open")
    result = match_reconciliation.run(net, slug, None, None, log, names=names)
    if result.get("finished"):
        with store.tx() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (_reverify_key(pid),)).fetchone()
            if row is not None:
                # Names a newer check reopened meanwhile stay for their own verdict.
                left = set(json.loads(row["value"])) - names
                if left:
                    db.execute("UPDATE settings SET value=? WHERE key=?", (json.dumps(sorted(left)), _reverify_key(pid)))
                else:
                    db.execute("DELETE FROM settings WHERE key=?", (_reverify_key(pid),))
    return result


class Progress:
    def __init__(self, net):
        self.net = net
        self.lock = threading.RLock()
        self.local = threading.local()
        # When each project's last full (forced) check took its lock, for checks that finished: a forced sync asked
        # for before then is already covered (sync)
        self._checked_since: dict[str, int] = {}
        self._asks = itertools.count()  # orders asks and checks (a clock a test sets back would not)
        self.activity_lock = threading.Lock()
        self.activity: dict[str, dict] = {}
        self.paused: set[str] = set()
        self.batches: dict[str, int] = {}
        self.rendering: dict[str, tuple[Path, tuple]] = {}
        self.renderers = None  # render_worker.Renderers: publishes render in processes of their own (the app)
        self.verification_slot = threading.Semaphore(verification_projects())
        # slug -> its verification's lease, admission time and phase (under activity_lock): a project holds one
        # lane at most, so its own checks still run one at a time
        self.verification_holders: dict[str, dict] = {}
        from .progress_file_cache import FileCache
        self.file_cache = FileCache()
        # (every file's text of every project synced was kept here, never read again: with hundreds of games that was
        # all their sources in memory. Kept empty, for the callers that drop a project's state)
        self.disk: dict[str, dict[str, str]] = {}
        self.projected: dict[str, dict[str, str]] = {}
        self.checked: dict[str, float] = {}
        self.results: dict[str, dict] = {}
        self.revisions: dict[str, int] = {}
        self.project_locks: dict[str, ProjectLock] = {}
        self.rechecking: dict[str, _Recheck] = {}
        self.last_write: dict[str, float] = {}  # slug -> when a database-only change was last published
        self.publish_tried: dict[str, float] = {}  # slug -> when a tool call last tried to publish one
        self.publishing: dict[Path, list[_Publication]] = {}
        saves.publish_watchers.add(self)
        self.errors: dict[str, str] = {}
        self._tolerated_logged: dict[str, str] = {}  # slug -> the folder error a tool call last passed over (logged once)
        self.signatures: OrderedDict[str, tuple] = OrderedDict()  # slug -> every file's stat after the last acknowledged sync
        # slug -> the folder's change watch (folder_watch), and the watch's mark from just before the stat that gave
        # (or last confirmed) the acknowledged signature: no change since, and that signature is still the folder's
        self.watches: dict = {}
        self.signature_marks: dict[str, int] = {}
        self.readings: dict = {}  # folder: (watch, mark, signature) of its last full reading (_read_signature)
        self.unwatchable: dict[str, Path] = {}  # slug -> a folder no watch could be opened for (not tried again)
        self.stamps: dict[str, tuple] = {}  # slug -> the cheap directory/manifest stat a non-forced check compares
        self.published: dict[str, set[str]] = {}  # slug -> the files a sync just wrote or removed
        # slug -> (the full signature it was made against, what a judge reads of the folder right after this app's own
        # publish): the narrow check's acknowledgement for the time before the sync that wrote it finishes
        self.judge_acks: dict[str, tuple] = {}
        self.baselines: OrderedDict[int, _Baseline | None] = OrderedDict()
        self.states: dict[int, _State | None] = {}
        self.sync_changes: dict[str, int] = {}  # kept for restore, which drops every in-memory trace of a project
        self.adopting: set[str] = set()
        self.recheck_minutes = RECHECK_MINUTES  # (server.py and Settings set it from settings.json)
        self.matched_rechecks_paused = False
        self.blocked: dict[str, tuple] = {}  # slug -> (folder, dirty token, settings) while a compiler waits
        self.reverifying: set[str] = set()  # projects whose interrupted rechecks are being resumed (_resume_reverify)
        self.case_checked: dict[str, tuple] = {}  # slug -> (dirty token, why saving waits for a rename, or None)
        self.refusals: dict[str, int] = {}  # slug -> syncs in a row whose write found the folder not as it read it
        self.failed: dict[str, tuple] = {}  # slug -> ((dirty token, settings, folder), when) of the last failed sync

    def _folder_gone(self, slug: str, project_id) -> bool:
        """Whether the project's folder was deleted (engine.project_missing), read from its own store's row so a
        catalog root left stale doesn't count; a check that fails counts as present."""
        try:
            row = self.net.project_store(slug).one("SELECT root FROM projects WHERE slug=?", slug)
            root = str(row["root"] or "") if row is not None else ""
            if not root or Path(root).is_dir() or project_id is None:
                return False
            check = getattr(self.net, "project_missing", None)
            return bool(check({"id": project_id, "slug": slug, "root": root})) if check is not None else False
        except Exception:
            return False

    @staticmethod
    @phase('progress_stat')
    def _signature(folder: Path, *, deep: bool = True) -> tuple:
        """What a check compares: the manifest and three folders always, and with `deep` every file too.

        Directory mtimes catch files added, removed or renamed by git; they don't change when an editor writes a file
        in place, so a forced sync uses the deep form (`deep=True`, the default) and sees that edit. A non-forced
        check only needs to know there is something to read."""
        items = []
        folder_str = os.fspath(folder)
        sep = os.sep
        for name in (*saves.TOP_FILES, "src", "best", "include"):  # (a format 2 save's notes are files of their own)
            path = f"{folder_str}{sep}{name}"
            try:
                info = os.stat(path, follow_symlinks=False)
                mode = info.st_mode
                items.append((name, info.st_mtime_ns, info.st_size, mode, info.st_ctime_ns, info.st_ino))
                if deep and stat.S_ISDIR(mode) and not stat.S_ISLNK(mode):
                    prefix = f"{name}/"
                    dir_items = []
                    with os.scandir(path) as entries:
                        for child in entries:
                            cname = child.name
                            # (a save writes a `.<random>.tmp` beside the file and renames it: that file is the app's own, not progress)
                            if cname.endswith(".tmp"):
                                continue
                            try:
                                cinfo = child.stat(follow_symlinks=False)
                            except FileNotFoundError:
                                continue  # removed since the listing (a pull, an editor): the next check sees it gone
                            dir_items.append((prefix + cname, cinfo.st_mtime_ns, cinfo.st_size, cinfo.st_mode, cinfo.st_ctime_ns, cinfo.st_ino))
                    dir_items.sort()
                    items.extend(dir_items)
            except OSError:
                items.append((name, None))
        return tuple(items)

    def _watch(self, slug: str, folder: Path, files: int):
        """The folder's change watch, when asking it is quicker than statting `files` files (folder_watch.worth)."""
        from . import folder_watch
        watch = self.watches.get(slug)
        if watch is not None and (watch.folder != folder or watch.broken or not folder_watch.worth(files)):
            if watch.broken:
                # A failed stream already requires full checks. Reopening it on every
                # sync would pay another fence timeout before doing those same checks.
                self.unwatchable[slug] = watch.folder
            self.watches.pop(slug, None)
            self.signature_marks.pop(slug, None)
            self.readings.pop(watch.folder, None)
            watch.close()
            watch = None
        if watch is None and folder_watch.worth(files) and self.unwatchable.get(slug) != folder:
            store = getattr(self.net.store, 'path', '')
            fences = [Path(store).parent / 'folder-watch'] if store and store != ':memory:' else []
            watch = folder_watch.open_watch(folder, fences)
            if watch is None:
                self.unwatchable[slug] = folder
            else:
                self.unwatchable.pop(slug, None)
                self.watches[slug] = watch
        return watch

    def _folder_signature(self, slug: str, folder: Path) -> tuple:
        """Every saved file's stat, for a forced check: the acknowledged signature while the folder's watch saw no
        change since the reading that gave it, else a full reading (450 ms on a 9,900-file save, twice a compile)."""
        cached = self.signatures.get(slug)
        watch = self._watch(slug, folder, len(cached) if cached else 0)
        if watch is not None and cached is not None and watch.unchanged_since(self.signature_marks.get(slug)):
            return cached
        mark = watch.mark() if watch is not None else None
        signature = self._signature(folder)
        if mark is not None and cached is not None and signature == cached:
            self.signature_marks[slug] = mark  # still what was acknowledged, now vouched for from this reading
        return signature

    def _read_signature(self, folder: Path) -> tuple:
        """`_signature(folder)`, reusing the last full reading while the folder's watch saw no change since it began.

        The sync loop reads a save folder's signature at about twenty places, several per sync, each statting every
        file (5,000 in a large save), while many projects sync at once: about 5% of a busy app's CPU and a long hold on
        the interpreter lock every page request waits for. A folder without a working watch is read every time."""
        watch = next((w for w in list(self.watches.values()) if w.folder == folder and not w.broken), None)
        if watch is None:
            return self._signature(folder)
        kept = self.readings.get(folder)
        if kept is not None and kept[0] is watch and watch.unchanged_since(kept[1]):
            return kept[2]
        mark = watch.mark()
        signature = self._signature(folder)
        if mark is not None:
            self.readings[folder] = (watch, mark, signature)
        return signature

    def _stamp(self, folder: Path) -> tuple:
        """The cheap check's signature; kept separate so a test or caller can observe the deep one."""
        return Progress._signature(folder, deep=False)

    @staticmethod
    def _expected_signature(folder: Path, cached: tuple, touched: set[str]) -> tuple | None:
        """The signature a publish should leave, from the cached one plus the files it wrote.

        Anything it can't account for (a file added, removed or edited by a pull or an editor meanwhile) returns
        None, so the cache stays cold and the next sync reads the folder: an edit is never acknowledged unseen."""
        entries = {item[0]: item for item in cached}
        items = []
        # The joined manifest's side files are written with it (saves._publish), so writing the manifest touches them:
        # the sync names the manifest it published, the publish watchers each file it wrote.
        manifest_touched = saves.MANIFEST in touched or bool(touched & set(saves.SIDE_FILES.values()))
        for name in (*saves.TOP_FILES, "src", "best", "include"):
            path = folder / name
            old = entries.get(name, (name, None))
            if name in saves.TOP_FILES and not manifest_touched:
                items.append(old)
                continue
            try:
                info = os.stat(path, follow_symlinks=False)
            except OSError:
                if name not in saves.TOP_FILES and old[1] is not None:return None
                items.append((name, None))
                continue
            if name not in saves.TOP_FILES:
                if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):return None
                if old[1] is None:
                    if not any(key.startswith(name+'/') for key in touched):return None
                elif (info.st_mode, info.st_ino) != (old[3], old[5]):return None
            items.append((name, info.st_mtime_ns, info.st_size, info.st_mode, info.st_ctime_ns, info.st_ino))
            if name in saves.TOP_FILES or not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                continue
            with os.scandir(path) as entries_in_dir:
                children = sorted(entries_in_dir, key=operator.attrgetter("name"))
            prefix = name + "/"
            known = {key[len(prefix):] for key in entries if key.startswith(prefix)}
            actual = {child.name for child in children}
            expected = (known - {key[len(prefix):] for key in touched if key.startswith(prefix)}
                        ) | {key[len(prefix):] for key in touched if key.startswith(prefix) and key[len(prefix):] in actual}
            if actual != expected:
                return None
            for child in children:
                key = prefix + child.name
                if key in touched or key not in entries:
                    child_info = child.stat(follow_symlinks=False)
                    items.append((key, child_info.st_mtime_ns, child_info.st_size, child_info.st_mode, child_info.st_ctime_ns, child_info.st_ino))
                else:
                    items.append(entries[key])
        return tuple(items)

    @staticmethod
    def _touched_acknowledged(folder: Path, touched: set[str], baseline: _Baseline | None) -> bool:
        """The files a publish wrote still hold what the baseline recorded."""
        if baseline is None:
            return False
        for name in touched:
            try:
                text = saves.read_saved(folder, name)
            except (OSError, UnicodeError, NetworkError):
                return False
            if _hash(text) != baseline.disk.files.get(name):
                return False
        return True

    def _state(self, project_id: int) -> _State | None:
        """The baseline's small bookkeeping, without loading 18,000 file hashes for a no-op check."""
        store = self.net.project_store(project_id)
        if project_id not in self.states:
            row = store.one("SELECT dirty_token,config_key FROM progress_state WHERE project_id=?",
                                     project_id)
            self.states[project_id] = None if row is None else _State(row["dirty_token"], row["config_key"])
        return self.states[project_id]

    def _dirty(self, project_id: int) -> _Dirty:
        store = self.net.project_store(project_id)
        row = store.one("SELECT token,functions,headers,metadata FROM progress_dirty WHERE project_id=?",
                                 project_id)
        if row is None:
            return _Dirty()
        return _Dirty(row["token"], bool(row["functions"]), bool(row["headers"]), bool(row["metadata"]))

    def _dirty_files(self, project_id: int) -> list:
        """The function files changed since the last publish: (name, the token their last write had)."""
        store = self.net.project_store(project_id)
        return store.all("SELECT name,token FROM progress_dirty_file WHERE project_id=? ORDER BY name",
                                  project_id)

    def _project_lock(self, slug: str):
        with self.lock:
            if slug not in self.project_locks:self.project_locks[slug] = ProjectLock(slug)
            return self.project_locks[slug]

    def _keep_baseline(self, project_id: int, baseline: _Baseline | None) -> None:
        with self.lock:
            self.baselines[project_id] = baseline
            self.baselines.move_to_end(project_id)
            while len(self.baselines) > MAX_BASELINES:
                self.baselines.popitem(last=False)

    def _keep_signature(self, slug: str, signature: tuple) -> None:
        with self.lock:
            self.signatures[slug] = signature
            self.judge_acks.pop(slug, None)  # (the full acknowledgement covers what it vouched for)
            self.signatures.move_to_end(slug)
            while len(self.signatures) > MAX_SIGNATURES:
                self.signatures.popitem(last=False)

    def _baseline(self, project_id: int) -> _Baseline | None:
        store = self.net.project_store(project_id)
        with self.lock:
            if project_id in self.baselines:
                self.baselines.move_to_end(project_id)
                return self.baselines[project_id]
        row = store.one("SELECT format,config_key,dirty_token FROM progress_state WHERE project_id=?", project_id)
        if row is None:
            self._keep_baseline(project_id, None)
            return None
        if (row["format"] or 1) < 2:
            # The first release stored both full file sets as JSON (23 MB at 18,000 functions). Read that row once,
            # keep the manifest the merge needs, and convert the files to hashes so later syncs stay small.
            legacy = store.one("SELECT disk,projected FROM progress_state WHERE project_id=?", project_id)
            disk = _Snapshot.of(json.loads(legacy["disk"]))
            projected = _Snapshot.of(json.loads(legacy["projected"]))
            baseline = _Baseline(disk, projected, row["dirty_token"], row["config_key"])
            packed = _pack_manifest(baseline, None)
            with store.tx() as db:
                db.execute("DELETE FROM progress_files WHERE project_id=?", (project_id,))
                self._write_side(db, project_id, "disk", None, disk)
                self._write_side(db, project_id, "projected", None, projected)
                self._write_state(db, project_id, baseline, packed)
            baseline.stored = True
        else:
            files: dict[str, dict[str, str]] = {"disk": {}, "projected": {}}
            for r in store.all("SELECT side,name,hash FROM progress_files WHERE project_id=?", project_id):
                files.setdefault(r["side"], {})[r["name"]] = r["hash"]
            # Only the projected manifest is ever read back (the merge's base, the README's key); the folder's own
            # copy is on disk. A manifest an older version left in the compressed columns is newer than any
            # progress_manifests row: this version empties those columns whenever it writes one.
            legacy = store.one("SELECT projected_manifest IS NOT NULL AS present FROM main.progress_state "
                               "WHERE project_id=?", project_id)
            if legacy is not None and legacy["present"]:
                manifest = store.one("SELECT projected_manifest FROM progress_state WHERE project_id=?",
                                     project_id)["projected_manifest"]
                stored = False
            else:
                manifest, stored = _stored_manifest(store, project_id), True
            baseline = _Baseline(_Snapshot(files["disk"], None), _Snapshot(files["projected"], manifest),
                                 row["dirty_token"], row["config_key"], stored)
        self._keep_baseline(project_id, baseline)
        self.states[project_id] = _State(baseline.dirty_token, baseline.config_key)
        return baseline

    @staticmethod
    def _write_side(db, project_id: int, side: str, old: _Snapshot | None, new: _Snapshot) -> None:
        """Write only the file hashes that differ from the baseline."""
        if old is None:
            db.execute("DELETE FROM progress_files WHERE project_id=? AND side=?", (project_id, side))
            db.executemany("INSERT INTO progress_files(project_id,side,name,hash) VALUES(?,?,?,?)",
                           [(project_id, side, name, fingerprint) for name, fingerprint in new.files.items()])
            return
        for name in old.files.keys() - new.files.keys():
            db.execute("DELETE FROM progress_files WHERE project_id=? AND side=? AND name=?", (project_id, side, name))
        db.executemany(
            "INSERT INTO progress_files(project_id,side,name,hash) VALUES(?,?,?,?) "
            "ON CONFLICT(project_id,side,name) DO UPDATE SET hash=excluded.hash",
            [(project_id, side, name, fingerprint) for name, fingerprint in new.files.items()
             if old.files.get(name) != fingerprint])

    @staticmethod
    def _write_side_changes(db, project_id: int, side: str, changes: dict[str, str | None],
                            old: _Snapshot) -> None:
        for name, text in changes.items():
            fingerprint = _hash(text)
            if old.files.get(name) == fingerprint:
                continue
            if fingerprint is None:
                db.execute("DELETE FROM progress_files WHERE project_id=? AND side=? AND name=?",
                           (project_id, side, name))
            else:
                db.execute("INSERT INTO progress_files(project_id,side,name,hash) VALUES(?,?,?,?) "
                           "ON CONFLICT(project_id,side,name) DO UPDATE SET hash=excluded.hash",
                           (project_id, side, name, fingerprint))

    @staticmethod
    def _write_state(db, project_id: int, baseline: _Baseline, packed) -> None:
        """Record the baseline's bookkeeping and its projected manifest (`packed`, from `_pack_manifest`).

        The older compressed manifest columns are emptied; the payloads they named are released at once when
        nothing else uses them (payload_links.release), else left to garbage collection."""
        from ..payload_links import release
        legacy = db.execute(
            "SELECT CASE WHEN typeof(disk_manifest)='blob' THEN lower(hex(disk_manifest)) END AS disk,"
            "CASE WHEN typeof(projected_manifest)='blob' THEN lower(hex(projected_manifest)) END AS projected "
            "FROM main.progress_state WHERE project_id=? AND (disk_manifest IS NOT NULL OR projected_manifest IS NOT NULL)",
            (project_id,)).fetchone()
        db.execute(
            "INSERT INTO progress_state(project_id,disk,projected,updated_at,format,disk_manifest,"
            "projected_manifest,config_key,dirty_token) VALUES(?,'{}','{}',?,2,NULL,NULL,?,?) "
            "ON CONFLICT(project_id) DO UPDATE SET disk='{}',projected='{}',updated_at=excluded.updated_at,"
            "format=2,disk_manifest=NULL,projected_manifest=NULL,"
            "config_key=excluded.config_key,dirty_token=excluded.dirty_token "
            "WHERE progress_state.format IS NOT 2 OR progress_state.disk IS NOT '{}' "
            "OR progress_state.projected IS NOT '{}' OR progress_state.disk_manifest IS NOT NULL "
            "OR progress_state.projected_manifest IS NOT NULL OR progress_state.config_key IS NOT excluded.config_key "
            "OR progress_state.dirty_token IS NOT excluded.dirty_token",
            (project_id, time.time(), baseline.config_key, baseline.dirty_token))
        if packed is not ...:
            db.execute(MANIFEST_SCHEMA)
            if packed is None:
                db.execute("DELETE FROM progress_manifests WHERE project_id=?", (project_id,))
            else:
                db.execute("INSERT INTO progress_manifests(project_id,manifest) VALUES(?,?) "
                           "ON CONFLICT(project_id) DO UPDATE SET manifest=excluded.manifest "
                           "WHERE progress_manifests.manifest IS NOT excluded.manifest", (project_id, packed))
        if legacy is not None:
            release(db, [legacy["disk"], legacy["projected"]])

    @staticmethod
    def _ack_dirty(db, project_id: int, token: str | None, tokens: list[str]) -> None:
        """Acknowledge the writes whose tokens the render saw; a later write has a token this does not delete."""
        for start in range(0, len(tokens), 400):
            chunk = tokens[start:start + 400]
            db.execute(f"DELETE FROM progress_dirty_file WHERE project_id=? AND token IN ({','.join('?' * len(chunk))})",
                       (project_id, *chunk))
        db.execute("UPDATE progress_dirty SET functions=0,headers=0,metadata=0 "
                   "WHERE project_id=? AND token IS ? AND (functions!=0 OR headers!=0 OR metadata!=0)",
                   (project_id, token))

    @staticmethod
    def _pending_match_checks(store, pid: int) -> dict[int, str]:
        row = store.one("SELECT value FROM settings WHERE key=?", f"saved_match_checks:{pid}")
        return {int(key): status for key, status in json.loads(row["value"]).items()} if row else {}

    def _remember(self, project_id: int, disk: dict[str, str], projected: dict[str, str],
                  config_key: str, dirty_token: str | None, dirty_tokens: list[str], *,
                  rechecks: tuple[set[str], bool] | None = None, keep_match_checks: bool = False) -> None:
        """Record a full sync as per-file hashes, writing only the hashes that changed."""
        store = self.net.project_store(project_id)
        baseline = _Baseline(_Snapshot.of(disk), _Snapshot.of(projected), dirty_token, config_key)
        old = self.baselines.get(project_id)
        if old is None:
            old = self._baseline(project_id)
        packed = _pack_manifest(baseline, old)
        with store.tx() as db:
            self._write_side(db, project_id, "disk", old.disk if old else None, baseline.disk)
            self._write_side(db, project_id, "projected", old.projected if old else None, baseline.projected)
            self._write_state(db, project_id, baseline, packed)
            self._ack_dirty(db, project_id, dirty_token, dirty_tokens)
            if rechecks is not None:
                self._record_rechecks(db, project_id, *rechecks)
                if not keep_match_checks:
                    db.execute("DELETE FROM settings WHERE key=?", (f"saved_match_checks:{project_id}",))
        baseline.stored = True
        self._keep_baseline(project_id, baseline)
        self.states[project_id] = _State(dirty_token, config_key)

    def _remember_changes(self, project_id: int, changes: dict[str, str | None], manifest: str,
                          config_key: str, dirty_token: str | None, dirty_tokens: list[str]) -> None:
        """Record what an incremental publish wrote, touching only those files' baseline rows."""
        store = self.net.project_store(project_id)
        old = self._baseline(project_id)
        if old is None:
            return
        baseline = _Baseline(old.disk.changed(changes, manifest), old.projected.changed(changes, manifest),
                             dirty_token, config_key)
        packed = _pack_manifest(baseline, old)
        with store.tx() as db:
            self._write_side_changes(db, project_id, "disk", changes, old.disk)
            self._write_side_changes(db, project_id, "projected", changes, old.projected)
            self._write_state(db, project_id, baseline, packed)
            self._ack_dirty(db, project_id, dirty_token, dirty_tokens)
        baseline.stored = True
        self._keep_baseline(project_id, baseline)
        self.states[project_id] = _State(dirty_token, config_key)

    def _remember_written(self, project_id: int, written: dict[str, str | None]) -> None:
        """Record in the disk baseline the files this sync itself just wrote, before the saved judge runs.

        The judge of a large save takes many minutes and stops on any interruption (a helper's match landing
        meanwhile, Stop, a restart). The files were already written by then but the baseline only recorded them at
        the end, so every later sync took the app's own writes for contributions: it judged the whole folder again
        (an N64 game's checkpoint said "1572 more file(s) changed while capturing progress" for days) and, once the
        database moved on (renames), judged those stale copies and reopened matches from them. Only the disk side
        changes: the projected side still says what the database last published, so the next sync publishes the
        database's newer C over these files, and a contributor's file (never in `written`) is still judged."""
        if not written:
            return
        old = self._baseline(project_id)
        if old is None:
            return
        store = self.net.project_store(project_id)
        with store.tx() as db:
            self._write_side_changes(db, project_id, "disk", written, old.disk)
        self._keep_baseline(project_id, _Baseline(old.disk.changed(written, None), old.projected,
                                                  old.dirty_token, old.config_key, old.stored))

    def prune_matched_drafts(self, slug: str) -> int:
        """Remove acknowledged drafts only while their verified selected C is still present unchanged."""
        store = self.net.project_store(slug)
        with self._project_lock(slug):
            proj = store.one('SELECT * FROM projects WHERE slug=?', slug)
            if not self.net.is_rom(proj):
                return 0  # PROJECT mode's selected sources belong to its own build tree.
            baseline = self._baseline(proj['id'])
            if baseline is None:
                return 0
            # Keep the full current name set, but transfer it without a native
            # Python row handoff per match while holding this project's lock.
            names = [row['name'] for row in metadata_rows(store, ("name",), "SELECT name FROM functions WHERE project_id=? "
                     "AND status='matched'", proj['id'])
                     if f"best/{saves._source_file(row['name'])}" in baseline.disk.files]
            if not names:
                return 0  # Normal autosaves must not inflate every matched source or scan the tree.
            folder = saves.default_folder(self.net, slug)
            saves._check_save_paths(folder, chosen=True)
            removed = 0
            for name in names:
                row = store.one('SELECT name,status,matched_source FROM functions WHERE project_id=? AND name=?',
                                         proj['id'], name)
                if row['status'] != 'matched' or not row['matched_source']:
                    continue
                source, draft = f"src/{saves._source_file(name)}", f"best/{saves._source_file(name)}"
                src, best = folder/source, folder/draft
                if not src.is_file() or not best.is_file():
                    continue
                selected, text = src.read_text(encoding='utf-8'), best.read_text(encoding='utf-8')
                if (selected != saves._source_text(row['matched_source'])
                        or _hash(selected) != baseline.disk.files.get(source)
                        or _hash(text) != baseline.disk.files[draft]):
                    continue
                current = store.one('SELECT status,matched_source FROM functions WHERE project_id=? AND name=?',
                                             proj['id'], row['name'])
                if current['status'] != 'matched' or current['matched_source'] != row['matched_source']:
                    continue
                if not saves._publish(folder, {source: selected}, {draft: text},
                                      expected={source: selected, draft: text}, chosen=True):
                    continue
                changes = {draft: None}
                with store.tx() as db:
                    self._write_side_changes(db, proj['id'], 'disk', changes, baseline.disk)
                    self._write_side_changes(db, proj['id'], 'projected', changes, baseline.projected)
                baseline.disk.files.pop(draft, None)
                baseline.projected.files.pop(draft, None)
                self.disk.get(slug, {}).pop(draft, None)
                self.projected.get(slug, {}).pop(draft, None)
                self.published.setdefault(slug, set()).add(draft)
                removed += 1
            if removed:
                self.signatures.pop(slug, None)
                self.stamps.pop(slug, None)
            return removed

    def forget(self, slug: str, project_id: int) -> None:
        """Drop in-memory state with the database row so a later project can safely reuse its slug or ID."""
        with self._project_lock(slug):
            self.baselines.pop(project_id, None)
            self.states.pop(project_id, None)
            for cache in (self.disk, self.projected, self.checked, self.results, self.revisions,
                          self.signatures, self.stamps, self.published, self.judge_acks, self.sync_changes, self.errors, self._tolerated_logged, self.blocked,
                          self.failed, self.case_checked, self.refusals, self.signature_marks, self.unwatchable):
                cache.pop(slug, None)
            if (watch := self.watches.pop(slug, None)) is not None:
                watch.close()

    @contextmanager
    def rebuilding(self, slug: str):
        """An explicitly requested reimport changes the game's fingerprint and layout together with its progress."""
        self.sync(slug, force=True)
        with self._project_lock(slug):
            self.local.busy = True
            try:
                yield
                folder = saves.default_folder(self.net, slug)
                proj = self.net._project(slug)
                project_id = proj["id"]
                baseline = self._baseline(project_id)
                dirty = self._dirty(project_id)
                dirty_tokens = [r["token"] for r in self._dirty_files(project_id)]
                rendered = saves._render(self.net, slug)[0]
                if not saves._publish(folder, rendered, baseline.disk.files if baseline else None,
                                      chosen=bool(self.net.cfg(proj).get("progress_folder"))):
                    raise NetworkError("Progress changed while the project was being rebuilt. Read it again and retry.")
                saves._remember_revision(self.net, slug, json.loads(rendered[saves.MANIFEST]))
                self._remember(project_id, _read(folder), rendered,
                               _config_key(proj, self.net.cfg(proj)), dirty.token, dirty_tokens)
                self.revisions[slug] = self.revisions.get(slug, 0) + 1
            finally:
                self.local.busy = False

    @contextmanager
    def batch(self, slug: str, logger=None):
        """Read external contributions once, then synchronize a group of exact publications once.
        Other threads defer this project's autosave without blocking its UI or skipping byte judgments."""
        with self._project_lock(slug):
            self.sync(slug, force=True, logger=logger)
            with self.activity_lock:
                self.batches[slug] = self.batches.get(slug, 0) + 1
            try:
                yield
            finally:
                with self.activity_lock:
                    depth = self.batches[slug] - 1
                    if depth:
                        self.batches[slug] = depth
                    else:
                        self.batches.pop(slug)
                if not depth:
                    self.sync(slug, force=True, logger=logger)

    def _batching(self, slug: str) -> bool:
        with self.activity_lock:
            return bool(self.batches.get(slug))

    @contextmanager
    def deferring(self):
        """Tool calls sync before and after every call, and each one rewrote the whole manifest (megabytes) for the
        attempt the last call recorded: eight agents rewrote it about once a second, with nothing new to say.
        Inside this, a change only the database has is published at most every DEFER_SECONDS; the autosave worker
        and shutdown publish what is left, and changes in the folder are still read at once.
        A call reads the folder once per project: every engine lookup syncs, and a rename made a dozen lookups, each
        checking every saved file under the project lock while other agents' calls queued for it."""
        previous = getattr(self.local, "deferring", False)
        previous_synced = getattr(self.local, "synced", None)
        self.local.deferring = True
        if not previous:
            self.local.synced = set()
        try:
            yield
        finally:
            self.local.deferring = previous
            self.local.synced = previous_synced

    @contextmanager
    def tolerating(self):
        """An agent's tool call: a saved folder the sync can't read or accept doesn't fail it.

        The database is what tools work on; the folder is its saved copy. An N64 game's folder lacked nine functions'
        layout entries, every sync refused it, and as each tool call syncs before and after (and every lookup inside
        it), every helper's every tool failed with the folder's error and no work was possible. Inside this, the error
        is kept where the app shows it (`errors`, the project's saved-progress status) and logged once, the call
        carries on with the database, and what it changes stays pending: it's published once the folder is put right.
        A pause the user chose (ProgressPaused) and a folder that moved under the call (ProgressMoved, retried by
        tools._undisturbed) still reach the caller."""
        previous = getattr(self.local, "tolerating", False)
        self.local.tolerating = True
        try:
            yield
        finally:
            self.local.tolerating = previous

    def _tolerated(self, slug: str, error: NetworkError) -> bool:
        if (not getattr(self.local, "tolerating", False) or isinstance(error, (ProgressMoved, ProgressPaused))):
            return False
        self.errors.setdefault(slug, str(error))
        message = str(error)
        if self._tolerated_logged.get(slug) != message:
            self._tolerated_logged[slug] = message
            log.warning("%s: saved progress not synced; tool calls continue with the database: %s", slug, message)
        return True

    def _defer_publish(self, slug: str, config_changed: bool) -> bool:
        # Counted from the last try, not only the last success: while agents keep changing the database a
        # publication is often discarded (its inputs changed while it rendered), and every tool call then rendered
        # the whole project again, one after another, for minutes.
        last = max(self.last_write.get(slug, -DEFER_SECONDS), self.publish_tried.get(slug, -DEFER_SECONDS))
        return (getattr(self.local, "deferring", False) and not config_changed
                and time.monotonic() - last < DEFER_SECONDS)

    @contextmanager
    def foreground(self):
        """Explicit judges, candidate/target reads and notes may use already-imported recheck inputs."""
        previous = getattr(self.local, 'foreground', False)
        self.local.foreground = True
        try:
            yield
        finally:
            self.local.foreground = previous

    @contextmanager
    def explicit(self):
        """A check the user asked for (the banner's Resume verification): it judges what "Pause automatic rechecks"
        and the recheck interval left waiting, instead of leaving it for later again."""
        previous = getattr(self.local, 'explicit', False)
        self.local.explicit = True
        try:
            yield
        finally:
            self.local.explicit = previous

    def foreground_changed(self, slug, name=''):
        if self.applying:
            return
        with self._project_lock(slug):
            active = self.rechecking.get(slug)
            if active is not None:
                active.foreground = True
                if name:active.functions.add(name)

    def publish_begin(self, folder: Path) -> _Publication | None:
        """Capture only rechecks already using this folder; ordinary saves need no observer scan."""
        with self.activity_lock:
            candidates = {slug:r for slug,r in self.rechecking.copy().items() if r.folder == folder}
        if not candidates:return None
        signature = self._read_signature(folder)
        with self.activity_lock:
            clean = {slug:r for slug,r in candidates.items()
                     if self.rechecking.get(slug) is r and r.signature == signature}
            receipt = _Publication(signature, clean)
            running = self.publishing.setdefault(folder, [])
            # Concurrent publishers cannot prove which write left each file.
            # Keep the recheck guard cold rather than acknowledge either batch.
            if running:
                receipt.rechecks.clear()
                for other in running:other.rechecks.clear()
            running.append(receipt)
            return receipt

    def publish_end(self, folder: Path, receipt: _Publication, written: dict[str, str],
                    removed: set[str], *, complete: bool) -> None:
        """Advance a recheck only for a completed, verified set of the app's own writes.

        Unchanged files retain their old identities. Written files must still be
        regular files containing the intended bytes; deletions must remain absent.
        A failed or overlapping save cannot bless an external contribution.
        """
        now = None
        try:
            if not complete or not receipt.rechecks:return
            touched = written.keys() | removed
            try:
                expected = self._expected_signature(folder, receipt.signature, touched)
                if expected is None:return
                for name, text in written.items():
                    path = folder/name
                    if not stat.S_ISREG(path.lstat().st_mode) or path.read_text(encoding='utf-8') != text:return
                if any(os.path.lexists(folder/name) for name in removed):return
                current = self._read_signature(folder)
                if current == expected:now = current
            except (OSError, UnicodeError):
                # The save's I/O outcome is separate; leave the ordinary recheck
                # guard invalid when an external operation defeats this receipt.
                return
        finally:
            with self.activity_lock:
                running = self.publishing[folder]
                running.remove(receipt)
                if not running:del self.publishing[folder]
                if now is not None:
                    for slug, recheck in receipt.rechecks.items():
                        if self.rechecking.get(slug) is recheck and recheck.signature == receipt.signature:
                            recheck.signature = now

    def _check_rechecking_files(self, slug):
        pending = self.rechecking.get(slug)
        if pending and self._read_signature(pending.folder) != pending.signature:
            raise ProgressMoved('Saved files changed during the recheck. Wait for synchronization, then read the function and retry.')

    @phase('progress_saved_judge')
    def _judge_saved(self, slug, *args, **kwargs):
        """Wait without owning the project lock while saved functions compile and publish one at a time.

        Context/layout imports have committed before this phase. Other imports still wait;
        foreground attempts use those new inputs, and every saved verdict re-reads its function.
        Condition.wait releases every recursive acquisition, including a caller's batch lock.
        """
        if not kwargs.get('judge_code', True):
            return saves._judge_saved(self.net, slug, *args, **kwargs), None
        lock = self._project_lock(slug)
        condition = threading.Condition(lock)
        outcome = []
        folder = args[0]
        active = _Recheck(folder, self._read_signature(folder))
        self.rechecking[slug] = active

        verification = getattr(self.local, 'verification_activity', None)
        def run():
            self.local.busy = True
            self.local.verification_activity = verification
            try:
                from .workers import lower_priority
                lower_priority()
                outcome.append((True, saves._judge_saved(self.net, slug, *args, **kwargs)))
            except BaseException as error:
                outcome.append((False, error))
            finally:
                self.local.busy = False
                self.local.verification_activity = None
                with condition:
                    condition.notify_all()

        worker = threading.Thread(target=run, name='saved-judge-'+slug, daemon=True)
        try:
            worker.start()
            while not outcome:
                condition.wait(timeout=0.1)
        finally:
            self.rechecking.pop(slug, None)
        ok, result = outcome[0]
        if not ok:
            raise result
        self.local.finished_recheck = active
        return result, active

    @contextmanager
    def judging(self, slug: str, *, synchronize: bool = True, publish: bool = True):
        """Compiles may run together, but a result from before a pull must never replace its contribution.

        Scoped DB publishers can leave file imports/exports to the watcher with synchronize=False;
        revision and active saved-file recheck guards still apply to their ordinary recorder.
        With publish=False, check inputs as usual and leave the durable dirty state for autosave.
        """
        if self.applying:
            yield
            return
        # Inside a tool call that reads the folder fully just before and after its work (checked_around), the
        # judge's own pair repeated those checks milliseconds apart: four full reads of a 9,900-file save per compile.
        around = getattr(self.local, "checked_around", None)
        covered = around is not None and around[0] == slug
        if synchronize and not covered:
            self.check_for_judging(slug)
        previous = getattr(self.local, "judging", None)
        self.local.judging = (slug, self.revisions.get(slug, 0))
        before = self.publish_token(slug) if synchronize and publish else None
        try:
            yield
        finally:
            self.local.judging = previous
        if synchronize and publish and not (covered and around[1]) and not self.unchanged(slug, before):
            self.sync(slug, force=True)

    # What a judge reads from the saved folder: the manifest (its compiler, flags and layout) and the headers. Another
    # function's file is not an input to this judgment.
    JUDGE_FOLDERS = ("include",)

    def check_for_judging(self, slug: str, *, function: str = "") -> bool:
        """The check before a judge: only what it reads, when the last full check is on record.

        A forced check stats every saved file (2,100 on an N64 game: 0.3 to 1.8 s a compile under load). The folder's
        change watch spares that, but on macOS it stops for the session once a fence takes over 2 s, which a busy
        machine does. A judge's result depends only on the manifest and the headers, so those are stat'ed and compared
        with the last acknowledged check; any difference, or no check on record, runs the full one. src/ and best/ are
        left out: with eight helpers on one game a match lands every few seconds, and each changed those folders'
        times, so the full check ran before nearly every compile; a pull changes the manifest too. An edit of another
        function's file is read by the next full check (a tool that isn't a compile, the periodic deep autosave check
        every 15 s); the folder's revision still guards a result against a pull made meanwhile (judging,
        check_result). `judge_checks` counts how often each way was taken."""
        self._check_paused(slug)  # (a pause the user chose holds judges as it holds the full check)
        cached = self.signatures.get(slug)
        why = ("no full check on record" if cached is None else "a recheck is running" if slug in self.rechecking
               else "the folder is blocked" if slug in self.blocked else "")
        if not why:
            try:
                folder = saves.default_folder(self.net, slug)
                shapes = self.__dict__.setdefault('_scoped_judge_signatures', {})
                kept = shapes.get(slug)
                if not kept or kept[0] is not cached:
                    by_path = {item[0]: item for item in cached}
                    wanted = {*saves.TOP_FILES, *self.JUDGE_FOLDERS}
                    build = tuple(item for item in cached if item[0] in wanted
                                  or item[0].split('/', 1)[0] in self.JUDGE_FOLDERS)
                    kept = (cached, by_path, build)
                    if len(shapes) >= 32:
                        shapes.clear()
                    shapes[slug] = kept
                current = self._judge_signature(folder) if kept[2] else None
                ack = self.judge_acks.get(slug)
                # (or what this app's own publish left, vouched for as it was written: _acknowledge_judge_inputs)
                inputs = bool(kept[2]) and (current == kept[2] or (
                    ack is not None and ack[0] is cached and current == ack[1]))
                own = inputs and (not function or self._candidate_files_unchanged(folder, function, kept[1]))
                why = ("the manifest or headers changed" if not inputs else "" if own
                       else "the function's saved files changed")
                if own:
                    self._judge_check("narrow")
                    # Nested project lookups must not follow this verified snapshot with a full sync.
                    synced = getattr(self.local, 'synced', None)
                    if synced is not None and getattr(self.local, 'deferring', False):
                        synced.add(slug)
                    return False
            except (OSError, NetworkError) as error:
                why = f"the folder couldn't be read ({type(error).__name__})"
        self._judge_check("full" if cached is not None else "no full check on record")
        # (in the slow-call log beside the sync's time: which of these made a compile wait for the whole check)
        from ..request_timing import count
        count("full_judge_check: " + why)
        from ..attempt_status import update
        update("waiting")
        return self.sync(slug, force=True)

    def check_for_claim(self, slug: str, *, function: str = "") -> bool:
        """The check before a claim: check_for_judging's, but never queued behind another thread's ordinary check.

        A claim reads and writes the database only. While a Deep Permuter pass ran, its improvements kept the autosave
        worker publishing, so the manifest on disk kept changing, the narrow check missed, and every claim_function
        fell back to a full check that queued for the project lock behind the autosave's own (60 to 245 s each on a
        game with 17 permuter lanes busy; claims waited up to 15 minutes). The thread holding the lock is reading
        the folder now, which is the check this claim would make, as _sync_lock already decides for ordinary checks.
        A recheck in progress still holds claims back until its inputs are ready, as before."""
        if slug in self.rechecking or slug in self.blocked:
            return self.check_for_judging(slug, function=function)
        lock = self._project_lock(slug)
        if not lock.acquire(blocking=False):
            self._judge_check("claim beside a running check")
            synced = getattr(self.local, 'synced', None)
            if synced is not None and getattr(self.local, 'deferring', False):
                synced.add(slug)  # (the claim's own project lookups must not queue for it either)
            return False
        try:
            return self.check_for_judging(slug, function=function)
        finally:
            lock.release()

    @staticmethod
    def _candidate_files_unchanged(folder, function, acknowledged):
        filename = saves._source_file(function)
        if '/' in filename or '\\' in filename:
            return False
        for directory in ('src', 'best'):
            name = f'{directory}/{filename}'
            try:
                info = os.stat(folder / name, follow_symlinks=False)
                current = (name, info.st_mtime_ns, info.st_size, info.st_mode, info.st_ctime_ns, info.st_ino)
            except FileNotFoundError:
                current = None
            if acknowledged.get(name) != current:
                return False
        return True

    def _judge_check(self, way: str) -> None:
        """Count which check a judge made, and log the counts now and then: whether the narrow check holds."""
        counts = self.__dict__.setdefault("judge_checks", {})
        counts[way] = counts.get(way, 0) + 1
        if sum(counts.values()) % 500 == 0:
            log.info("Checks before judging: %s", ", ".join(f"{k} {v}" for k, v in sorted(counts.items())))

    @classmethod
    @phase('progress_stat')
    def _judge_signature(cls, folder: Path) -> tuple:
        """_signature's items for the manifest, the folders, and the files in JUDGE_FOLDERS only."""
        items = []
        for name in (*saves.TOP_FILES, *cls.JUDGE_FOLDERS):
            path = folder / name
            try:
                info = os.stat(path, follow_symlinks=False)
            except OSError:
                items.append((name, None))
                continue
            items.append((name, info.st_mtime_ns, info.st_size, info.st_mode, info.st_ctime_ns, info.st_ino))
            if name in cls.JUDGE_FOLDERS and stat.S_ISDIR(info.st_mode) and not stat.S_ISLNK(info.st_mode):
                with os.scandir(path) as entries:
                    children = sorted((e for e in entries if not e.name.endswith(".tmp")), key=lambda e: e.name)
                for child in children:
                    try:
                        info = child.stat(follow_symlinks=False)
                    except FileNotFoundError:
                        return ()  # (removed meanwhile: the full check reads it)
                    items.append((f"{name}/{child.name}", info.st_mtime_ns, info.st_size, info.st_mode,
                                  info.st_ctime_ns, info.st_ino))
        return tuple(items)

    def publish_token(self, slug: str):
        """The project's progress_dirty token: the database's triggers move it whenever a column the saved files are
        rendered from changes (a match, a better best, a header, a rename). None when it can't be read."""
        try:
            row = self.net.store.one("SELECT id FROM projects WHERE slug=?", slug)
            return None if row is None else ("token", self._dirty(row["id"]).token)
        except Exception:
            return None

    def unchanged(self, slug: str, before) -> bool:
        """True when nothing the saved files are rendered from changed since `before` (publish_token): then the
        forced check after a compile or a tool call has nothing to write, and it only re-read every file's size and
        time (2.3 s of a 3.4 s compile_and_diff on a real project). An edit to the folder made meanwhile is still
        read before anything is judged: every judge and work tool forces a check first, and the periodic deep
        autosave check runs every 15 s."""
        return before is not None and self.publish_token(slug) == before

    @contextmanager
    def checked_around(self, slug: str, *, after: bool):
        """A tool call's work, between its own forced checks of the project: one already made before it, and one
        after it when `after`. A judge inside reads the folder through them instead of again (judging)."""
        previous = getattr(self.local, "checked_around", None)
        self.local.checked_around = (slug, after)
        try:
            yield
        finally:
            self.local.checked_around = previous

    def check_result(self) -> None:
        pending = getattr(self.local, "judging", None)
        if pending and not self.applying:
            self._check_rechecking_files(pending[0])
        if not self.applying and pending and self.revisions.get(pending[0], 0) != pending[1]:
            raise ProgressMoved("Progress changed while this attempt compiled. Read the function again and retry with the updated project.")

    def flush(self, *, notify=None) -> dict[str, str]:
        """Publish pending ROM changes without rereading untouched projects on shutdown."""
        failures = {}
        stores, ids = {}, {}
        for row in self.net.store.all('SELECT id, slug FROM projects'):
            ids[row['slug']] = row['id']
            stores.setdefault(self.net.project_store(row['slug']), []).append(row['slug'])
        pending = set(self.failed) | set(self.blocked)
        for store, slugs in stores.items():
            rows = store.all(
                "SELECT p.slug FROM projects p JOIN progress_dirty d ON d.project_id=p.id "
                "LEFT JOIN progress_state s ON s.project_id=p.id "
                "WHERE p.slug IN (SELECT value FROM json_each(?)) AND "
                "(d.functions OR d.headers OR d.metadata OR d.token IS NOT s.dirty_token)", json.dumps(slugs))
            pending.update(row['slug'] for row in rows)
        slugs = [slug for slug in sorted(pending) if not self._folder_gone(slug, ids.get(slug))]
        # (#265: a project whose folder is gone has nothing to write; only its records can be removed.)
        # Each forced sync stats every saved file of its own project under that project's lock, so projects are saved
        # side by side: forty projects one after another took 49 s at quit, most of it waiting on the disk.
        def save(slug):
            if notify:notify(slug)
            try:
                self.sync(slug, force=True)
            except NetworkError as error:
                failures[slug] = str(error)
        if len(slugs) < 2:
            for slug in slugs:save(slug)
            return failures
        from concurrent.futures import ThreadPoolExecutor
        futures = []
        with ThreadPoolExecutor(max_workers=min(FLUSH_WORKERS, len(slugs)), thread_name_prefix='progress-flush') as pool:
            for slug in slugs:
                try:
                    futures.append(pool.submit(copy_context().run, save, slug))
                except RuntimeError:
                    # The interpreter is already exiting (a quit that reached this after the main thread ended), and no
                    # pool takes new work: save here, one after another. An error report showed the whole final save
                    # lost to "cannot schedule new futures after interpreter shutdown".
                    save(slug)
            for future in futures:
                future.result()
        return dict(sorted(failures.items()))

    @property
    def applying(self) -> bool:
        return getattr(self.local, "busy", False)

    @property
    def viewing(self) -> bool:
        return getattr(self.local, "viewing", False)

    @contextmanager
    def view(self):
        """Read the current database for the UI while background synchronization continues."""
        previous = self.viewing
        self.local.viewing = True
        try:
            yield
        finally:
            self.local.viewing = previous

    def _activity(self, slug: str, **fields):
        lock = getattr(self, 'project_locks', {}).get(slug)
        if lock is not None:lock.set_phase(fields.get('phase'))
        with self.activity_lock:
            now = time.monotonic()
            current = self.activity.setdefault(slug, {"started": now})
            if fields.get("phase", current.get("phase")) != current.get("phase") and "done" in fields:
                current.update(rate_started=now, rate_done=fields["done"])
            current.update(fields, updated=now)
            lease = getattr(self.local, 'verification_activity', None)
            details = getattr(self, 'verification_holders', {}).get(slug)
            # Same-project waiters also update the UI activity. Only the owning
            # lease (including its saved-judge child) may describe the lane holder.
            if details is not None and details['lease'] is lease:
                if 'phase' in fields and fields['phase'] != details['phase']:
                    details.update(phase=fields['phase'], phase_started=now)
                details['thread'] = threading.current_thread().name

    def status(self, slug: str) -> dict | None:
        with self.activity_lock:
            current = self.activity.get(slug)
            if current is None:
                return None
            now = time.monotonic()
            completed = current.get("done", 0) - current.get("rate_done", 0)
            duration = now - current.get("rate_started", now)
            total = current.get("total")
            remaining = (max(0, int((total-current["done"])*duration/completed))
                         if total and completed >= 3 and duration > 0 and not current.get("paused") else None)
            return {k: v for k, v in current.items() if k not in {"started", "updated", "rate_started", "rate_done"}} | {
                "remaining_seconds": remaining,
                "elapsed_seconds": int(now - current["started"]),
                "idle_seconds": int(now - current["updated"])}

    def pause(self, slug: str):
        with self.activity_lock:
            self.paused.add(slug)
        self._activity(slug, phase="Verification paused", paused=True)

    def resume(self, slug: str):
        with self.activity_lock:
            self.paused.discard(slug)
            self.activity.pop(slug, None)
        self.errors.pop(slug, None)

    def _check_paused(self, slug: str):
        if slug in self.paused:
            raise ProgressPaused("Saved-progress verification is paused. Resume it before changing this project.")

    def syncing(self, slug: str) -> bool:
        # Judging and edits also hold the project lock; they are not a saved-progress check.
        return self.status(slug) is not None

    def verification_owner_of(self, slug: str) -> tuple[str, float] | None:
        """(project, admitted at) of the verification `slug` waits behind: its own project's other check, else
        the one that has run longest. Called under activity_lock."""
        holders = list(self.verification_holders.items())
        if not holders:
            return None
        owner, details = next(((name, d) for name, d in holders if name == slug),
                              min(holders, key=lambda item: item[1]['since']))
        return owner, details['since']

    @property
    def verification_owner(self) -> tuple[str, float] | None:
        """(project, admitted at) of the longest-running verification, or None while no project verifies."""
        holders = list(self.verification_holders.items())
        if not holders:
            return None
        name, details = min(holders, key=lambda item: item[1]['since'])
        return name, details['since']

    @property
    def verification_details(self) -> dict | None:
        """The longest-running verification's lease, phase and thread, or None."""
        owner = self.verification_owner
        return None if owner is None else self.verification_holders.get(owner[0])

    @contextmanager
    def _verification(self, slug: str, logger=None):
        """Wait for a verification lane (VERIFICATION_PROJECTS, one per project) without monopolizing this
        project's lock.

        Condition.wait releases every recursive acquisition, including an outer batch.
        The caller reloads project and disk inputs once the lane is acquired; another
        sync may have completed while we waited. No import or judgment runs here.
        """
        from ..request_timing import span
        began = time.monotonic()
        next_report = began + 5
        with span('progress_verification_wait'):
            while True:
                if logger is not None:getattr(logger, 'check_cancel', lambda: None)()
                self._check_paused(slug)
                active = self.rechecking.get(slug)
                if getattr(self.local, 'foreground', False) and active is not None and active.ready:
                    self._check_rechecking_files(slug)
                    acquired = False
                    break
                with self.activity_lock:
                    # this project's own other check, else whichever lane is free
                    acquired = slug not in self.verification_holders and self.verification_slot.acquire(blocking=False)
                    if acquired:
                        self.verification_holders[slug] = {'lease': object(), 'since': time.monotonic(),
                                                           'phase': 'Verification admitted',
                                                           'phase_started': time.monotonic(),
                                                           'thread': threading.current_thread().name}
                if acquired:
                    break
                now = time.monotonic()
                if now >= next_report:
                    with self.activity_lock:
                        owner = self.verification_owner_of(slug)
                        details = self.verification_holders.get(owner[0]) if owner else None
                        phase = details['phase'] if details is not None else 'unknown'
                        thread = details['thread'] if details is not None else 'unknown'
                        phase_elapsed = now-details['phase_started'] if details is not None else 0.
                    saves.log.warning('Saved verification admission wait project=%s wait=%.3fs owner=%s owner_elapsed=%.3fs phase=%s owner_thread=%s phase_elapsed=%.3fs',
                                      slug, now-began, owner[0] if owner else 'unknown',
                                      now-owner[1] if owner else 0., phase, thread, phase_elapsed)
                    next_report = now + 30
                threading.Condition(self._project_lock(slug)).wait(timeout=0.1)
        if not acquired:
            # An importer that overtook this waiter has now committed its inputs.
            # Use the ordinary foreground guards without borrowing its compiler lane.
            yield False
            return
        released = False
        def release():
            nonlocal released
            if released:return
            released = True
            with self.activity_lock:
                self.verification_holders.pop(slug, None)
            self.verification_slot.release()
        previous = getattr(self.local, 'verification', None)
        self.local.verification = (slug, release)
        previous_activity = getattr(self.local, 'verification_activity', None)
        self.local.verification_activity = release
        with self.activity_lock:
            self.verification_holders[slug]['lease'] = release
        try:
            yield True
        finally:
            release()
            self.local.verification = previous
            self.local.verification_activity = previous_activity

    def _release_verification(self, slug):
        lease = getattr(self.local, 'verification', None)
        if lease is not None and lease[0] == slug:
            lease[1]()

    def sync(self, slug: str, *, force: bool = False, logger=None, retry: bool | None = None,
             background: bool = False) -> bool:
        """See _sync_checked. Inside a tool call (deferring) only the first ordinary sync of a project runs.

        `background` (a lookup's own look, upstream's Progress.hot) doesn't wait for a check another thread is running
        (_sync_lock). Which projects count as in use is project_activity's to say.

        A forced sync another forced sync of the project already covers is skipped: one that took the project's lock
        after this one was asked for read every edit made before it and published every change committed before it.
        Each helper's tool call forces one before and one after its work; with 25 helpers on a 2,700-file save each
        call waited about a second for others' identical checks and then made its own, 4 s of a 5.6 s call."""
        if getattr(self, 'passive', False):
            # A worker process's engine (deep_lanes.py): the app syncs the saved tree for everyone. Many engines each
            # checking it competed for the same claims and the single writer; what they change in the database is
            # marked for the app's next sync by the progress_dirty triggers like any other write.
            return False
        asked = next(self._asks)
        if force:
            self.local.began = None
        previous = getattr(self.local, 'background', False)
        self.local.background = background
        try:
            return self._sync_once(slug, force=force, logger=logger, retry=retry, asked=asked)
        finally:
            self.local.background = previous

    def _sync_once(self, slug: str, *, force: bool, logger, retry: bool | None, asked: int) -> bool:
        synced = getattr(self.local, "synced", None) if getattr(self.local, "deferring", False) else None
        if synced is not None and not force and slug in synced:
            return False
        if synced is None or self._batching(slug) or self.applying or in_transaction():
            try:
                changed = self._sync_checked(slug, force=force, logger=logger, retry=retry,
                                             asked=asked if force else None)
            except NetworkError as error:
                if not self._tolerated(slug, error):
                    raise
                return False
            self._covered(slug, force)
            self._resume_reverify(slug)
            return changed
        first = slug not in synced
        synced.add(slug)  # (before: the sync's own project lookup syncs again inside it)
        try:
            changed = self._sync_checked(slug, force=force, logger=logger, retry=retry, asked=asked if force else None)
            self._covered(slug, force)
            self._resume_reverify(slug)
            return changed
        except NetworkError as error:
            if self._tolerated(slug, error):
                return False  # (slug stays in synced: the call's lookups don't try the refused folder again)
            if first:
                synced.discard(slug)
            raise
        except BaseException:
            if first:
                synced.discard(slug)
            raise

    def _resume_reverify(self, slug: str) -> None:
        """After a sync: if an earlier check stopped before judging every match it reopened, finish that in the
        background (resume_reopened). Never while quitting, and once at a time per project."""
        net = self.net
        if getattr(net, "shutting_down", False) or slug in self.reverifying:
            return
        try:
            row = net.store.one("SELECT id FROM projects WHERE slug=?", slug)  # (not _project: that syncs again)
            if row is None or not reopened(net.project_store(row["id"]), row["id"]):
                return  # (a project being removed has nothing to resume either)
        except Exception:
            # Resuming is an extra after a sync that already succeeded; it must never fail that sync.
            saves.log.debug("Could not read %s's reopened matches", slug, exc_info=True)
            return
        self.reverifying.add(slug)
        def work(logger):
            try:
                resume_reopened(net, slug, logger)
            finally:
                self.reverifying.discard(slug)
        startup = getattr(net, "startup", None)
        if startup is not None:
            startup.add("Check again matches an interrupted check left open", work, project=slug, with_log=True)
            startup.start()
            return
        def background():
            try:
                work(lambda line: saves.log.info("%s: %s", slug, line))
            except Exception:
                saves.log.exception("Could not check again the matches an interrupted check left open")
        threading.Thread(target=background, name=f"reverify-{slug}", daemon=True).start()

    def _covered(self, slug: str, force: bool) -> None:
        """A forced check that finished: later asks from before it took the lock need not check again."""
        began = getattr(self.local, "began", None)
        if force and began is not None and began[0] == slug:
            self._checked_since[slug] = max(self._checked_since.get(slug, -1), began[1])
        if force:
            self.local.began = None

    @contextmanager
    def _sync_lock(self, slug: str, force: bool):
        """The project's lock for one check; yields False when an ordinary check need not wait for it: a tool call's,
        foreground work's or a lookup's own look (`background`).

        An agent's claim waited almost five minutes behind the progress-commit job's sync, which held the lock while
        parsing the save manifest on a busy machine: every tool call's first engine lookup makes an ordinary
        (non-forced) check, and it queued for the lock even though such a check skips the folder anyway when one ran
        under CHECK_SECONDS ago. While another thread holds the lock, that thread's check is the recent one. Forced
        checks still wait: the judge's (judging) and the saves', whose verdicts depend on the folder being read, and
        a recheck in progress still holds tool calls back until its inputs are ready."""
        from ..request_timing import timed_lock
        lock = self._project_lock(slug)
        if (not force and slug not in self.rechecking
                and (getattr(self.local, 'deferring', False) or getattr(self.local, 'foreground', False)
                     or getattr(self.local, 'background', False))):
            if not lock.acquire(blocking=False):
                yield False
                return
            try:
                yield True
            finally:
                lock.release()
            return
        with timed_lock(lock, 'progress_project_lock_wait'):
            yield True

    def _sync_checked(self, slug: str, *, force: bool = False, logger=None, retry: bool | None = None,
                      asked: int | None = None) -> bool:
        """Read contributions first, then publish only work changed locally since the last synchronization.

        A no-op non-forced check stats the manifest and the three folders; a forced check stats every file too, so an
        in-place edit an editor made (which leaves a directory's mtime alone) is never missed by judging, a tool call,
        the routes or a periodic deep autosave check. Nothing is rendered or written unless the folder or a column the render reads
        changed. `retry` (forced syncs by default): try again after a failure even when nothing it reads changed."""
        if self._batching(slug) or self.applying or in_transaction():
            return False
        store = self.net.project_store(slug)
        if getattr(store._local, "in_tx", False):
            return False
        if logger is not None:getattr(logger, "check_cancel", lambda: None)()
        self._check_paused(slug)
        from ..request_timing import span
        with span('progress_sync'), self._sync_lock(slug, force) as held:
            if not held:
                return False  # the check holding the lock reads the folder for this call too (_sync_lock)
            if asked is not None and self._checked_since.get(slug, -1) > asked and slug not in self.rechecking:
                return False  # a full check that took the lock after this was asked has just finished
            joined = None
            while slug in self.rechecking:
                joined = self.rechecking[slug]
                if getattr(self.local, 'foreground', False) and self.rechecking[slug].ready:
                    self._check_rechecking_files(slug)
                    return False
                if logger is not None:getattr(logger, 'check_cancel', lambda: None)()
                self._check_paused(slug)
                # Public Condition.wait also releases an outer batch's recursive lock.
                with span('progress_recheck_wait'):
                    threading.Condition(self._project_lock(slug)).wait(timeout=0.1)
            if joined is not None and logger is None and self._joined_recheck(slug, store, joined):
                return False
            if self._batching(slug):
                return False
            observed_preparation = None
            while (preparing := self.rendering.get(slug)) is not None:
                if preparing is not observed_preparation:
                    if saves.default_folder(self.net, slug) != preparing[0] or self._read_signature(preparing[0]) != preparing[1]:
                        break  # External contributions still take the ordinary import path.
                    observed_preparation = preparing
                # A waiting save checks each renderer once, not every 100 ms.
                # The publisher revalidates its receipt before writing; after
                # it finishes, this waiter takes the ordinary disk/import path.
                # Foreground callers still validate their own current inputs.
                if (getattr(self.local, 'foreground', False) or getattr(self.local, 'deferring', False)
                        or self.viewing):
                    # Only DB-to-disk preparation is in flight. Foreground work and
                    # tool calls (Progress.deferring) use the current DB; the renderer
                    # publishes it. Explicit saves/checkpoints wait for it.
                    return False
                if logger is not None:getattr(logger, 'check_cancel', lambda: None)()
                self._check_paused(slug)
                threading.Condition(self._project_lock(slug)).wait(timeout=.1)
            if logger is not None:getattr(logger, "check_cancel", lambda: None)()
            self._check_paused(slug)
            if force:  # the full check starts here: the early returns above checked nothing
                self.local.began = (slug, next(self._asks))
            self._activity(slug, phase="Reading saved files", done=0, total=None, function=None, full_recheck=False)
            self.local.busy = True
            self.local.finished_recheck = None
            try:
                proj = self.net._project(slug)
                rom = self.net.is_rom(proj) and bool(self.net.cfg(proj).get("rom", {}).get("sha1"))
                # PROJECT mode owns its build files, and incomplete ROM imports have
                # nothing for _sync to judge. Neither needs another project's lane.
                if not rom or self.net._context(proj['id']) is None:
                    return False
                if rom:
                    pid = proj["id"]
                    folder = saves.default_folder(self.net, slug)
                    # (records this home as the folders' owner: a copy of the database elsewhere then stops at
                    # default_folder instead of publishing its view here; folder_owner.py)
                    folder_owner.check(self.net, proj, folder)
                    state = self._state(pid)
                    dirty = self._dirty(pid)
                    config_key = _config_key(proj, self.net.cfg(proj))
                    # Saving waits, visibly, rather than failing every write; the project and renames stay usable.
                    # Checked again only when a function changes (a rename changes the dirty token).
                    checked = self.case_checked.get(slug)
                    if checked is None or checked[0] != dirty.token:
                        checked = self.case_checked[slug] = (dirty.token, case_clash(store, pid, folder))
                    if checked[1]:
                        self.blocked[slug] = (self._read_signature(folder), dirty.token, config_key)
                        self.errors[slug] = checked[1]
                        return False
                    failed = None if (force if retry is None else retry) else self.failed.get(slug)
                    if (failed and slug in self.errors and time.monotonic() - failed[1] < RETRY_FAILED_SECONDS
                            and failed[0] == (dirty.token, config_key, self._read_signature(folder))):
                        raise _StillFailing(self.errors[slug])
                    changed_db = state is not None and (
                        dirty.token != state.dirty_token or dirty.functions or dirty.headers or dirty.metadata
                        or state.config_key is None or config_key != state.config_key)
                    pending_matches = not self.matched_rechecks_paused and self._pending_match_checks(store, pid)
                    if state is not None and not changed_db and not pending_matches:
                        if not force and time.monotonic() - self.checked.get(slug, 0) < CHECK_SECONDS:
                            return False
                        stamp = self._stamp(folder)
                        if not force and stamp == self.stamps.get(slug):
                            self.checked[slug] = time.monotonic()
                            return False
                        if force:
                            signature = self._folder_signature(slug, folder)
                            if signature == self.signatures.get(slug):
                                self.checked[slug] = time.monotonic()
                                self.stamps[slug] = self._stamp(folder)
                                return False
                cached_signature = self.signatures.get(slug)
                result = None
                verified_signature = None
                if rom and state is not None and not pending_matches and self.net._context(pid) is not None:
                    baseline = self._baseline(pid)
                    if baseline is not None:
                        saves._check_progress_folder(folder, chosen=bool(self.net.cfg(proj).get("progress_folder")))
                        # A restart has no in-memory signature. Compare all saved bytes
                        # with the durable baseline before queueing behind another game's
                        # bulk verification. Changed files still need the import lane.
                        signature = self._folder_signature(slug, folder)
                        unchanged = cached_signature is not None and signature == cached_signature
                        if not unchanged:
                            unchanged = (_snapshot_hashes(folder, cache=self.file_cache) == baseline.disk.files
                                         and signature == self._read_signature(folder))
                        if unchanged:
                            verified_signature = cached_signature = signature
                            if logger is not None:getattr(logger, "check_cancel", lambda: None)()
                            self._check_paused(slug)
                            # A match saved with its own compiler profile changes only function_compilers: it
                            # waits with the match. Publishing it at once cost every such save seconds (a 5,600
                            # function game rewrites a 22 MB manifest under the project lock).
                            config_changed = _blocking_settings(config_key) != _blocking_settings(state.config_key)
                            if changed_db and self._defer_publish(slug, config_changed):
                                result = False  # (the next check after DEFER_SECONDS publishes it: Progress.deferring)
                            else:
                                if changed_db and getattr(self.local, "deferring", False):
                                    self.publish_tried[slug] = time.monotonic()
                                result = (self._publish_changes(slug, proj, folder, baseline, dirty, config_key)
                                          if changed_db else False)
                                if result:self.last_write[slug] = time.monotonic()
                            if result is not None:self.blocked.pop(slug, None)
                if result is None:
                    # Compare files and plan the merge before borrowing the shared
                    # compiler lane. Only this project's lock is needed for that work.
                    with ExitStack() as admission:
                        admitted = False
                        def admit(current):
                            nonlocal admitted, cached_signature
                            if not admitted:
                                acquired = admission.enter_context(self._verification(slug, logger))
                                if not acquired:
                                    raise _SyncOvertaken
                                admitted = True
                                cached_signature = self.signatures.get(slug)
                                if self.rechecking.get(slug) is not None:
                                    raise _SyncOvertaken
                                if not current():
                                    raise _RestartSync
                        while True:
                            if logger is not None:getattr(logger, "check_cancel", lambda: None)()
                            self._check_paused(slug)
                            if self._batching(slug):
                                return False
                            self._activity(slug, phase="Comparing saved files")
                            try:
                                self.local.forced = force  # (the pause holds only automatic syncs: _sync reads it)
                                result = self._sync(slug, logger, admit=admit)
                                break
                            except _RestartSync:
                                # All prepared locals are discarded. The lane is
                                # already held, so reload and plan from current inputs.
                                continue
                            except _SyncOvertaken:
                                return False
                    proj = self.net._project(slug)
                    rom = self.net.is_rom(proj) and bool(self.net.cfg(proj).get("rom", {}).get("sha1"))
                if rom and result:
                    self.refusals.pop(slug, None)
                    self.prune_matched_drafts(slug)
                self.checked[slug] = time.monotonic()
                self.sync_changes[slug] = store.conn.total_changes
                if rom:
                    folder = saves.default_folder(self.net, slug)
                    # After a real write, make sure the folder is exactly what this sync rendered and wrote. An edit
                    # that arrived meanwhile must not be acknowledged (and so missed forever) by the cache.
                    watch = self._watch(slug, folder, len(self.signatures.get(slug) or ()))
                    mark = watch.mark() if watch is not None else None  # (before the reading it vouches for)
                    touched = self.published.pop(slug, None)
                    if not result and verified_signature is not None:
                        signature = self._folder_signature(slug, folder)
                        acknowledged = stable = signature == verified_signature
                    elif result and cached_signature is not None and touched is not None:
                        baseline = self._baseline(proj["id"])
                        expected = self._expected_signature(folder, cached_signature, touched)
                        touched_ok = expected is not None and self._touched_acknowledged(folder, touched, baseline)
                        signature = self._read_signature(folder)
                        acknowledged = stable = touched_ok and expected == signature
                    else:
                        signature = self._read_signature(folder)
                        acknowledged = verified_signature is None or signature == verified_signature
                        if result:
                            baseline = self._baseline(proj["id"])
                            acknowledged = (baseline is not None
                                            and _snapshot_hashes(folder, cache=self.file_cache) == baseline.disk.files)
                        stable = signature == self._read_signature(folder)
                    if acknowledged and stable:
                        self._keep_signature(slug, signature)
                        finished = self.local.finished_recheck
                        if finished is not None:
                            finished.acknowledged = (signature, _config_key(proj, self.net.cfg(proj)))
                        self.stamps[slug] = self._stamp(folder)
                        if mark is not None:
                            self.signature_marks[slug] = mark
                        else:
                            self.signature_marks.pop(slug, None)
                    else:
                        self.signatures.pop(slug, None)
                        self.stamps.pop(slug, None)
                        self.signature_marks.pop(slug, None)
                if not self.blocked.get(slug):
                    self.errors.pop(slug, None)
                self._tolerated_logged.pop(slug, None)
                self.failed.pop(slug, None)
                return result
            except _StillFailing:
                raise  # (when it failed stays when it first did: a read every second mustn't put the next try off)
            except (OSError, UnicodeError, json.JSONDecodeError) as e:
                from ..storage_errors import message as storage_error
                message = storage_error(e) or "Could not read or write progress. Finish the git operation and check the folder's permissions."
                if isinstance(e, OSError):
                    # Do not stringify arbitrary exception arguments: they may contain source text.
                    code = errno.errorcode.get(e.errno, type(e).__name__)
                    filename = os.fsdecode(e.filename) if e.filename is not None else None
                    location = f" at {filename[:400]!r}" if filename else ""
                    message += f"\nFilesystem failure: {code}{location}."
                self.errors[slug] = message
                self._failed(slug)
                raise NetworkError(message) from e
            except NetworkError as e:
                self.errors[slug] = str(e)
                self._failed(slug)
                raise
            finally:
                self.local.busy = False
                self.local.finished_recheck = None
                with self.activity_lock:
                    if slug not in self.paused and slug not in self.rechecking:
                        self.activity.pop(slug, None)

    def _joined_recheck(self, slug, store, joined):
        """Reuse the completed saved revision only while its inputs still match."""
        if joined.acknowledged is None:
            return False
        signature, config_key = joined.acknowledged
        proj = self.net.project_row(slug, sync=False)
        cfg = self.net.cfg(proj)
        pid = proj['id']
        state = self._state(pid)
        dirty = self._dirty(pid)
        if (state is None or dirty.token != state.dirty_token or dirty.functions or dirty.headers or dirty.metadata
                or self._pending_match_checks(store, pid)
                or _config_key(proj, cfg) != config_key
                or saves.default_folder(self.net, slug) != joined.folder
                or self._folder_signature(slug, joined.folder) != signature):
            return False
        saves.log.debug('Joined saved verification project=%s revision=%s', slug, self.revisions.get(slug, 0))
        return True

    def _failed(self, slug: str) -> None:
        """Remember what a failed sync read (after its own writes), so the next one waits for a change."""
        try:
            proj = self.net._project(slug)
            if self.net.is_rom(proj):
                folder = saves.default_folder(self.net, slug)
                key = (self._dirty(proj["id"]).token, _config_key(proj, self.net.cfg(proj)), self._read_signature(folder))
                self.failed[slug] = (key, time.monotonic())
        except (NetworkError, OSError):  # (a project removed meanwhile: nothing to wait for)
            self.failed.pop(slug, None)

    def _publish_initial(self, slug: str, proj, folder: Path, disk: dict[str, str], dirty: _Dirty,
                         config_key: str) -> bool:
        """A first sync with nothing on disk yet: render the database's work once and record its hashes."""
        net = self.net
        dirty_tokens = [r["token"] for r in self._dirty_files(proj["id"])]
        rendered, _ = saves._render(net, slug)
        baseline = self._baseline(proj["id"])
        previous = baseline.projected if baseline is not None else None
        changes = {name: text for name, text in rendered.items()
                   if previous is None or previous.files.get(name) != _hash(text)}
        removed = {name: None for name in (previous.files if previous is not None else {}) if name not in rendered}
        if not saves._publish(folder, changes, removed, expected=disk,
                              chosen=bool(net.cfg(proj).get("progress_folder"))):
            return False
        if saves.MANIFEST in changes:
            saves._remember_revision(net, slug, json.loads(changes[saves.MANIFEST]))
        disk = _read(folder)
        proj = net._project(slug)
        self.published[slug] = set(changes) | set(removed)
        self._remember(proj["id"], disk, rendered, _config_key(proj, net.cfg(proj)),
                       dirty.token, dirty_tokens)
        return bool(changes or removed)

    def _prepare_publication(self, slug, folder, render, *, signature=None):
        """Read-only rendering may yield every recursive project lock acquisition.

        The caller must validate its captured baseline, dirty generation, settings
        and disk signature before any file write or dirty-token acknowledgment.
        Only one off-lock renderer per project; a changed-file importer may still
        render synchronously while overtaking this preparation.
        """
        if slug in self.rendering:
            try:return True, render()
            except BaseException as error:return False, error
        condition = threading.Condition(self._project_lock(slug))
        marker = (folder, self._read_signature(folder) if signature is None else signature)
        self.rendering[slug] = marker
        outcome = []
        context = copy_context()
        def run():
            self.local.busy = True
            try:
                outcome.append((True, context.run(render)))
            except BaseException as error:
                outcome.append((False, error))
            finally:
                self.local.busy = False
                with condition:condition.notify_all()
        worker = threading.Thread(target=run, name='saved-render-'+slug, daemon=True)
        try:
            worker.start()
            while not outcome:condition.wait(timeout=.1)
        finally:
            self.rendering.pop(slug, None)
        ok, result = outcome[0]
        return ok, result

    def _deferred_rechecks(self, store, pid: int, affected: set[str], candidate: dict[str, str],
                           shared: set[str] | None) -> tuple[set[str], bool, set[str]]:
        """Which affected functions an automatic sync leaves unjudged for now, whether rechecks are due, and the ones
        left earlier that are due now.

        A function whose saved files are byte-identical to the database's verdict for them (its matched C, its best
        draft) would only be compiled to say the same again: on a busy N64 game a quarter of all compiles were such
        rechecks. They wait until `recheck_minutes` have passed since the last recheck, then run together. A changed
        file, a function that is not matched yet, and a shared build input (a header, a compiler) are judged at once."""
        minutes = self.recheck_minutes
        if minutes > 0 and not getattr(self.local, 'explicit', False):
            row = store.one("SELECT value FROM settings WHERE key=?", f"saved_recheck_at:{pid}")
            try:
                last = float(row["value"]) if row else 0.0
            except ValueError:
                last = 0.0
        if minutes <= 0 or getattr(self.local, 'explicit', False) or time.time() - last >= minutes * 60:
            # (also what the pause left waiting, on the banner's Resume or with no interval at all)
            row = store.one("SELECT value FROM settings WHERE key=?", f"saved_recheck_pending:{pid}")
            return set(), True, set(json.loads(row["value"])) if row else set()
        if shared is None:
            return set(), False, set()
        names = sorted(affected - shared)
        if not names:
            return set(), False, set()
        rows = store.all("SELECT name,status,matched_source,best_source FROM functions WHERE project_id=? "
                         "AND name IN (SELECT value FROM json_each(?))", pid, json.dumps(names))
        same = lambda saved, verdict: verdict is not None and saves._source_text(saved) == saves._source_text(verdict)
        deferred = set()
        for row in rows:
            file = saves._source_file(row["name"])
            source, draft = candidate.get(f"src/{file}"), candidate.get(f"best/{file}")
            if source is None and draft is None:
                continue
            if source is not None and not (row["status"] == "matched" and same(source, row["matched_source"])):
                continue
            if draft is not None and not same(draft, row["best_source"]):
                continue
            deferred.add(row["name"])
        return deferred, False, set()

    @staticmethod
    def _record_rechecks(db, pid: int, deferred: set[str], due: bool) -> None:
        """Remember deferred rechecks durably (a restart must not drop them), or that a due recheck ran."""
        key = f"saved_recheck_pending:{pid}"
        if due:
            db.execute("DELETE FROM settings WHERE key=?", (key,))
            db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (f"saved_recheck_at:{pid}", repr(time.time())))
        elif deferred:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
            pending = set(json.loads(row["value"])) if row else set()
            db.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                       (key, json.dumps(sorted(pending | deferred))))

    def _publish_changes(self, slug: str, proj, folder: Path, baseline: _Baseline, dirty: _Dirty,
                         config_key: str) -> bool | None:
        """Publish only the files the database changed since the last sync; None means the folder moved meanwhile."""
        net = self.net
        pid = proj["id"]
        rows = self._dirty_files(pid)
        dirty_tokens = [r["token"] for r in rows]
        # A token changed but no flag survived (a rollback): publish everything once rather than miss a change.
        no_clue = (dirty.token != baseline.dirty_token
                   and not (dirty.functions or dirty.headers or dirty.metadata or rows))
        flags = _Dirty(dirty.token, dirty.functions or bool(rows) or no_clue,
                       dirty.headers or no_clue, dirty.metadata or no_clue)
        names = [r["name"] for r in rows] if flags.functions else []
        full = (flags.functions and not names) or len(names) > PARTIAL_FUNCTIONS
        readme_key = None
        if baseline.projected.manifest is not None:
            readme_key = saves._readme_key(json.loads(baseline.projected.manifest))
        signature = self._read_signature(folder)
        def render():
            # In a render process when there is one (render_worker.py): the app's own thread only waits.
            if (renderers := self.renderers) is not None:
                from . import render_worker
                try:
                    return renderers.render(slug, folder, full=full, names=names, headers=flags.headers,
                                            readme_key=readme_key)
                except render_worker.Unavailable as why:
                    log.info("Rendering %s here: %s", slug, why)
            if full:
                return saves._render(net, slug, readme_key=readme_key, write_readme=False)
            return saves._render_partial(net, proj, folder, names, headers=flags.headers,
                                         readme_key=readme_key, write_readme=False)
        ok, prepared = self._prepare_publication(slug, folder, render, signature=signature)
        # Cancellation and programming failures must survive even a stale receipt.
        if not ok and not isinstance(prepared, (NetworkError, OSError, UnicodeError, json.JSONDecodeError)):
            raise prepared
        current_proj = net._project(slug)
        # Another writer/publisher can overtake the read-only render. Discard all
        # prepared bytes, including failures caused by inputs removed meanwhile.
        # In particular never acknowledge a newer generation against older bytes.
        if self._read_signature(folder) != signature:
            return None
        if (self._baseline(pid) is not baseline or self._dirty(pid) != dirty
                or [dict(r) for r in self._dirty_files(pid)] != [dict(r) for r in rows]
                or _config_key(current_proj, net.cfg(current_proj)) != config_key
                or saves.default_folder(net, slug) != folder):
            return False
        self._check_paused(slug)
        if not ok:raise prepared
        files, _ = prepared
        manifest = json.loads(files[saves.MANIFEST])
        if saves._manifest_revision(manifest) != saves._next_revision(net, current_proj, folder):
            return False
        changes = {name: text for name, text in files.items()
                   if baseline.projected.files.get(name) != _hash(text)}
        if full:
            removed = {name: None for name in baseline.projected.files if name not in files}
            redundant = {"best/"+name[4:] for name in files if name.startswith("src/")}
            removed.update({name: None for name in redundant if name in baseline.disk.files and name not in files})
        else:
            possible = {f"src/{saves._source_file(name)}" for name in names} | {f"best/{saves._source_file(name)}" for name in names}
            if flags.headers:
                possible |= {name for name in baseline.projected.files if name.startswith("include/")}
            removed = {name: None for name in possible
                       if name in baseline.disk.files and name not in files}
        if (set(changes) == {saves.MANIFEST} and not removed
                and saves.only_stamp_differs(files[saves.MANIFEST], baseline.projected.manifest)):
            # Nothing in the save changed but the manifest's stamp: keep the published manifest (and its revision).
            # A database write the render doesn't read made a v-rally save rewrite 27 MB to say nothing new. When a
            # file does change, the new stamp is kept: a first sync (_database_newer) trusts saved_at to say how
            # recent the folder's files are.
            files = {**files, saves.MANIFEST: baseline.projected.manifest}
            changes = {}
        expected = {}
        for name in set(changes) | set(removed):
            try:
                current = saves.read_saved(folder, name)  # (the manifest joined, as the baseline holds it)
            except (OSError, UnicodeError, NetworkError):
                return None
            if _hash(current) != baseline.disk.files.get(name):
                return None  # a pull or an editor wrote while this was rendering: read it next pass
            expected[name] = current
        if readme_key is None or saves._readme_key(manifest) != readme_key:
            saves._write_readme(net, current_proj, folder, manifest, manifest['functions'])
        if not changes and not removed:
            self._remember_changes(pid, {}, files[saves.MANIFEST], config_key, dirty.token, dirty_tokens)
            return False
        if not saves._publish(folder, changes, removed, expected=expected,
                              chosen=bool(net.cfg(proj).get("progress_folder"))):
            return None
        if saves.MANIFEST in changes:
            saves._remember_revision(net, slug, json.loads(changes[saves.MANIFEST]))
        self.published[slug] = set(changes) | set(removed)
        self._acknowledge_judge_inputs(slug, folder, {**changes, **removed})
        self._remember_changes(pid, {**changes, **removed}, files[saves.MANIFEST], config_key,
                               dirty.token, dirty_tokens)
        return bool(changes or removed)

    @classmethod
    def _judge_items(cls, signature: tuple) -> tuple:
        """The items of a full signature that a judge reads (_judge_signature's, in its order)."""
        wanted = {*saves.TOP_FILES, *cls.JUDGE_FOLDERS}
        return tuple(item for item in signature if item[0] in wanted or item[0].split('/', 1)[0] in cls.JUDGE_FOLDERS)

    def _acknowledge_judge_inputs(self, slug: str, folder: Path, written: dict[str, str | None]) -> None:
        """Vouch, at once, for the manifest and headers this app's own publish just wrote.

        The full signature is acknowledged only at the end of the sync, after the database records the publish and
        every saved file is read again: seconds to minutes on a busy machine. Until then the judge's narrow check saw
        a manifest unlike the acknowledged one and took the full check behind the project lock this very sync holds,
        which every compile of the project then waited for. A match saved with a compiler profile for one function
        always lands there, because a changed compiler setting is published at once (a plain match waits for the next
        batch, Progress.deferring). Here the files a judge reads are read back: the ones written must hold exactly
        the bytes written, and every other one must still be what the last full check saw, else nothing is
        vouched for and the full check stays the answer."""
        cached = self.signatures.get(slug)
        if cached is None:
            return
        try:
            known = {item[0]: item for item in self._judge_items(cached)}
            before = self._judge_signature(folder)
            if not before or not known:
                return
            # (a joined manifest's side files are written with it)
            touched = set(written) | (set(saves.SIDE_FILES.values()) if saves.MANIFEST in written else set())
            # (a folder's own time moves when a file in it is added or removed)
            touched |= {folder_name for folder_name in self.JUDGE_FOLDERS
                        if any(name.startswith(folder_name + "/") for name in written)}
            names = {item[0] for item in before}
            if any(name not in names and name not in touched for name in known):
                return
            if any(item[0] not in touched and known.get(item[0]) != item for item in before):
                return
            for name, text in written.items():
                if name not in saves.TOP_FILES and not name.startswith(tuple(f"{d}/" for d in self.JUDGE_FOLDERS)):
                    continue
                if text is None:
                    if os.path.lexists(folder / name):
                        return
                else:
                    # The manifest as the files it was written as: joining them again only to compare parsed
                    # and re-encoded 22 MB of a 5,600 function game, seconds of every publish.
                    parts = saves.split_files({name: text})
                    if any((folder / part).read_text(encoding="utf-8") != body for part, body in parts.items()):
                        return
            if self._judge_signature(folder) != before:
                return
        except (OSError, UnicodeError, NetworkError):
            return
        self.judge_acks[slug] = (cached, before)

    def _refused(self, slug: str, folder: Path, names, disk: dict[str, str], token, config_key) -> bool:
        """A write found the folder not as this sync read it, and rolled back. Return False (the next sync reads the
        folder again); once that keeps happening, keep an error naming the files, so it is no longer silent."""
        count = self.refusals[slug] = self.refusals.get(slug, 0) + 1
        if count >= REFUSALS_BEFORE_ERROR:
            changed = saves.unexpected_files(folder, names, disk)
            if changed:
                shown = ", ".join(changed[:3]) + (f" and {len(changed)-3} more" if len(changed) > 3 else "")
                self.blocked[slug] = (self._read_signature(folder), token, config_key)
                self.errors[slug] = (f"Saving keeps stopping: {shown} changed on disk while each save was being "
                                     f"prepared ({count} tries in a row), so the save rolled back to keep it. "
                                     "Check what writes there (an editor, a sync tool, git), then save again.")
        return False

    def _sync(self, slug: str, logger=None, *, admit=None) -> bool:
        net = self.net
        store = net.project_store(slug)
        proj = net._project(slug)
        if not net.is_rom(proj):
            return False  # PROJECT mode's source files already belong to its build and git repository.
        cfg = net.cfg(proj)
        from . import function_profile_suggestions
        if function_profile_suggestions.needs_compact(cfg):
            # Once per project: closed suggestions' C from before it was dropped on settings updates (an update
            # compacts them), on a project in use (a sync runs only for those).
            net._update_cfg(slug, lambda cfg: None, synchronize=False)
            proj = net._project(slug)
            cfg = net.cfg(proj)
        if not cfg.get("rom", {}).get("sha1") or net._context(proj["id"]) is None:
            return False  # import has not registered the game's fingerprint and shared header yet
        folder = saves.default_folder(net, slug)
        # One parse per manifest text for everything that only reads it: parsing a large save's manifest at every use
        # was over a third of a sync's time. Never change what this returns; _manifest and _repair parse their own.
        parsed = functools.lru_cache(maxsize=4)(json.loads)
        self.blocked.pop(slug, None)  # a run that gets past its compiler gate clears the wait
        saves._check_progress_folder(folder, chosen=bool(cfg.get("progress_folder")))
        pid = proj["id"]
        state = self._state(pid)
        dirty = self._dirty(pid)
        config_key = _config_key(proj, cfg)
        stored_token = state.dirty_token if state is not None else None
        db_changed = (dirty.token != stored_token or dirty.functions or dirty.headers or dirty.metadata)
        config_changed = state is not None and (state.config_key is None or config_key != state.config_key)
        baseline = self._baseline(pid)
        match_checks_paused = self.matched_rechecks_paused
        queued_matches = self._pending_match_checks(store, pid)
        pending_matches = {} if match_checks_paused else queued_matches
        signature = self._folder_signature(slug, folder)
        if baseline is not None and not pending_matches and self.signatures.get(slug) == signature:
            if not db_changed and not config_changed:
                return False
            if self._defer_publish(slug, config_changed):
                return False
            result = self._publish_changes(slug, proj, folder, baseline, dirty, config_key)
            if result is not None:
                self.last_write[slug] = time.monotonic()
                return result
        disk = _read(folder,cache=self.file_cache)
        snapshot = _Snapshot.of(disk)
        if baseline is not None and not pending_matches and snapshot.files == baseline.disk.files:
            if not db_changed and not config_changed:
                return False
            if self._defer_publish(slug, config_changed):
                return False
            result = self._publish_changes(slug, proj, folder, baseline, dirty, config_key)
            if result is not None:
                self.last_write[slug] = time.monotonic()
                return result
            disk = _read(folder)
            snapshot = _Snapshot.of(disk)
        before = baseline.disk if baseline is not None else None
        if saves.MANIFEST not in disk and (before is not None or cfg.get("progress_folder")
                                           or disk or (folder / ".git").exists()):
            from . import rebuildable_repository
            if (root := rebuildable_repository.interrupted(folder)) is not None:
                # A repository upgrade moved this save under progress/ and stopped before pointing the project
                # there. Finish that step instead of failing every sync (and every retry of the upgrade).
                with store.tx() as db:
                    current = json.loads(db.execute("SELECT config FROM projects WHERE id=?", (pid,)).fetchone()["config"])
                    current.update(rebuildable_repository.moved_config(root))
                    db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(current), pid))
                saves.log.info("%s: its progress moved to %s/progress with its repository; following it", slug, root)
                raise _RestartSync
            raise NetworkError("Restore progress/decompdecomp.json before continuing this project.")
        if saves.MANIFEST in disk and (before is None or snapshot.files != before.files or pending_matches):
            destination = logger or (lambda line: saves.log.info("%s: %s", slug, line))
            def report(line):
                self._activity(slug, message=line)
                destination(line)
            # Check recovered identities before _repair can move a saved source or synchronization can
            # remove a missing row. Explicit restore can run discovery first; routine sync must not start it.
            try:
                incoming = parsed(disk[saves.MANIFEST])
                if isinstance(incoming, dict) and incoming.get('recovered'):
                    from . import recovered_saves
                    recovered_saves.validate(incoming)
                    recovered_saves.ensure(net, slug, incoming, report, scan=False)
            except (ValueError, TypeError, KeyError) as error:
                raise NetworkError(f'Fix progress/decompdecomp.json: {error}.') from None
            disk = _repair(net, pid, folder, disk, report)
            known_names = {row["name"] for row in metadata_rows(store, ("name",),
                "SELECT name FROM functions WHERE project_id=?", pid)}
            manifest = _manifest(disk, cfg, known_names)
            def check_cancel():
                self._check_paused(slug)
                getattr(destination, "check_cancel", lambda: None)()
            report.check_cancel = check_cancel
            def progress(**fields):
                self._activity(slug, **fields)
                # Import jobs need the same measured counters as the project activity indicator.
                publish = getattr(destination, "progress", None)
                if publish is not None:
                    publish(self.status(slug))
            report.progress = progress
            getattr(report, "check_cancel", lambda: None)()
            # Captured before any render: the folder's revision is compared with what the database wrote last.
            stored_revision = saves._stored_revision(net, proj)
            # (and the newest note: one written after the render below isn't in it, so applying the folder's notes must
            # not delete it)
            note_mark = store.one("SELECT COALESCE(MAX(id),0) AS id FROM notes WHERE project_id=?", pid)["id"]
            # Preserve work on unrelated functions even if a helper finished while a contribution was pulled.
            comparison = None if before is not None else saves._render(net, slug)[0]
            if before is None:
                changed = {name for name in set(disk) | set(comparison) if disk.get(name) != comparison.get(name)}
            else:
                changed = {name for name in set(disk) | set(before.files)
                           if _hash(disk.get(name)) != before.files.get(name)}
            initial_pending = {}
            if before is None and slug not in self.adopting:
                changed = {name for name in changed if name in disk}
                manifest, initial_pending = _initial_merge(manifest, comparison, disk)
            legacy_newer = set()
            if before is None and slug not in self.adopting:
                # A database match newer than the folder's snapshot wins even when the folder has an older file of
                # the same name; its source is published below and that older file is not judged (#101 review).
                legacy_newer = _database_newer(net, proj, manifest, stored_revision)
                changed.difference_update(f"src/{saves._source_file(name)}" for name in legacy_newer)
            # Which files sent this sync down the import path, which holds the project's lock while it puts the
            # folder back (5 imports of one game in 33 s, each a few seconds, with nothing in the log saying why).
            saves.log.info("%s: reading the saved folder back: %d file(s) differ from the last check%s", slug,
                           len(changed), (": " + ", ".join(sorted(changed)[:6]) + (", …" if len(changed) > 6 else ""))
                           if changed else " (the database's own changes only)")
            projected = baseline.projected if baseline is not None else _Snapshot.of(comparison)
            # A helper can finish another function just before a pull. Publish that independent work before
            # loading the pull; the contributor wins if both changed the same file.
            all_code = False
            affected = None
            input_changes = changed
            compared_manifest = {}
            deferred, recheck_due = set(), False
            held = set()  # (what "Pause automatic rechecks" leaves for later: see below)
            judging_change = True  # Unknown import shapes conservatively invalidate in-flight results.
            needs_judging = True  # Unknown plans still require the shared verification lane.
            pending = {}
            reconciled_renames = False
            database_files = {}
            if projected is not None:
                rendered = comparison if comparison is not None else saves._render(net, slug)[0]
                database_files = rendered
                previous = projected
                pending = {name: text for name, text in rendered.items()
                           if name not in changed and previous.files.get(name) != _hash(text)
                           and not (name.startswith("src/") and "best/"+name[4:] in changed)
                           and not (name.startswith("best/") and "src/"+name[5:] in changed)
                           and name != "README.md"}
                pending.update(initial_pending)
                # (a header the save names but the folder lacks is written again, whatever the last sync recorded:
                # the record said it was written, the folder had no such file, and every sync after refused the
                # folder: "header 'common_local_source_….h' is not a file in include/")
                pending.update({name: text for name, text in rendered.items()
                                if name.startswith("include/") and name not in disk and name not in pending})
                if before is None:
                    # A first sync upgrades the folder's manifest in one write: the merge above kept the database's
                    # work, and the new revision/saved_at make later first syncs safe (#101 review).
                    manifest["saved_at"] = time.time()
                    manifest["revision"] = saves._next_revision(net, proj, folder)
                    pending[saves.MANIFEST] = saves.manifest_text(manifest)
                for name in legacy_newer:
                    source = f"src/{saves._source_file(name)}"
                    if source in rendered:
                        pending[source] = rendered[source]
                if (before is not None and saves.MANIFEST in rendered and previous.manifest is not None
                        and saves.MANIFEST in disk and previous.manifest != rendered[saves.MANIFEST]):
                    pending[saves.MANIFEST] = saves.manifest_text(
                        _merge_manifest(parsed(previous.manifest), parsed(rendered[saves.MANIFEST]),
                                        parsed(disk[saves.MANIFEST])))
                removed = {name: None for name in previous.files
                           if name not in changed and name not in rendered}
                reconciled_renames = _reconcile_renames(
                    store, pid, parsed(disk[saves.MANIFEST]), rendered, disk, before, pending, removed,
                    local=parsed(rendered[saves.MANIFEST]))
                _adopt_build_copies(folder, parsed(rendered[saves.MANIFEST]), disk, pending, removed)
                candidate = {name: text for name, text in (disk | pending).items() if name not in removed}
                # (the merge keeps a header entry the last sync's manifest had, after its function matched and the
                # database's render dropped it: no file anywhere, and every sync after refused the folder)
                if saves.MANIFEST in pending:
                    merged = json.loads(pending[saves.MANIFEST])
                    kept = {unit: file for unit, file in (merged.get("headers") or {}).items()
                            if "include/" + file in candidate or "include/" + file in rendered}
                    if kept != (merged.get("headers") or {}):
                        merged["headers"] = kept
                        pending[saves.MANIFEST] = candidate[saves.MANIFEST] = saves.manifest_text(merged)
                merged_manifest = _manifest(candidate, cfg, known_names)
                function_rows = metadata_rows(store, ('name', 'unit', 'vram', 'rom_offset'),
                    'SELECT name,unit,vram,rom_offset FROM functions WHERE project_id=?', pid)
                # Judge the merged files against today's database inputs, not the
                # previous disk snapshot. Local searches may already have verified
                # new sources/profiles since that snapshot was published.
                def input_text(files, name):
                    text = files.get(name)
                    return saves._source_text(text) if text is not None and name.startswith(('src/', 'best/')) else text
                input_changes = {name for name in set(candidate) | set(rendered)
                                 if input_text(candidate, name) != input_text(rendered, name)}
                included = included_headers(rendered | candidate)
                compared_manifest = parsed(rendered[saves.MANIFEST])
                affected = affected_functions(compared_manifest, merged_manifest,
                                              input_changes, function_rows, included)
                if before is None:
                    applied_changed = {name for name in set(candidate) | set(comparison)
                                       if candidate.get(name) != comparison.get(name)}
                else:
                    applied_changed = {name for name in set(candidate) | set(before.files)
                                       if _hash(candidate.get(name)) != before.files.get(name)}
                if affected is not None:
                    matched_names = {row['name'] for row in metadata_rows(store, ("name",),
                        "SELECT name FROM functions WHERE project_id=? AND status='matched'", pid)}
                    # Unpublished drafts still need judging. An already verified
                    # match being exported is not an external source change. A
                    # source that arrived on disk (including recovered missing C)
                    # is a contribution even when its bytes equal today's DB.
                    external_code = {path for path in changed if path in disk
                                     and path.startswith(('src/', 'best/')) and path.endswith('.c')}
                    affected.update(source_name(path, matched_names | known_names) for path in applied_changed
                                    if path.startswith(('src/', 'best/')) and path.endswith('.c')
                                    and (source_name(path, matched_names | known_names) not in matched_names or path in external_code))
                    applied_changed = {path for path in applied_changed
                                       if path in input_changes or path in external_code or not path.startswith(('src/', 'best/'))
                                       or source_name(path, matched_names | known_names) not in matched_names}
                    shared = affected_functions(compared_manifest, merged_manifest,
                                                {path for path in input_changes if not path.startswith(('src/', 'best/'))},
                                                function_rows, included)
                    deferred, recheck_due, pending_rechecks = self._deferred_rechecks(store, pid, affected, candidate, shared)
                    affected = (affected - deferred) | pending_rechecks
                all_code = affected is None
                toolchain = (merged_manifest.get("compiler") or {}).get("toolchain")
                if toolchain and not toolchains.known(toolchain):
                    # A folder from another tool can name a compiler this app doesn't have. The project's own
                    # Settings are a compiler the user already picked: use it (and correct the folder) rather than
                    # wait forever for an id that can never be installed.
                    local = cfg.get("compiler")
                    local_toolchain = local.get("toolchain") if isinstance(local, dict) else None
                    if isinstance(local_toolchain, str) and toolchains.known(local_toolchain):
                        merged_manifest["compiler"] = local
                        merged_manifest["saved_at"] = time.time()
                        merged_manifest["revision"] = saves._next_revision(net, proj, folder)
                        pending[saves.MANIFEST] = saves.manifest_text(merged_manifest)
                        toolchain = local_toolchain
                code_files = any(name.startswith(("src/", "best/")) for name in candidate)
                database_code = not code_files and store.one(
                    "SELECT 1 FROM functions WHERE project_id=? AND status='matched' AND matched_source IS NOT NULL "
                    "LIMIT 1", pid) is not None
                judging_change = all_code or bool(affected) or any(name.startswith(("src/", "best/", "include/"))
                                                 for name in changed)
                needs_judging = bool(pending_matches) or judging_change and (code_files or database_code)
                held = set()
                if needs_judging and self.matched_rechecks_paused and not getattr(self.local, 'explicit', False):
                    # "Pause automatic rechecks" holds a recheck that a shared input started too (a renamed symbol, a
                    # header, the layout): an N64 game's helpers renamed symbols while it was on, and every tool call's
                    # sync judged all 1,100 saved functions again, minutes at a time, its helpers waiting behind it.
                    # Only a contributed file is judged now. The rest keep their verdicts: matches stay queued in
                    # saved_match_checks, open functions wait in saved_recheck_pending, both checked once the pause
                    # lifts or on the banner's Resume (Progress.explicit).
                    names = {row['name'] for row in function_rows} if all_code else set(affected)
                    contributed = {source_name(path, names | known_names) for path in changed
                                   if path.startswith(('src/', 'best/')) and path.endswith('.c')}
                    held = names - contributed
                    recheck_due = False
                    if held and not (names - held) and not pending_matches:
                        needs_judging = False  # (nothing to compile: no verification lane, no full-recheck banner)
                if (needs_judging and self.matched_rechecks_paused and not getattr(self.local, 'forced', False) and not pending_matches and not all_code
                        and _verification_causes(input_changes, False, False, compared_manifest, merged_manifest) == ['candidate-source']):
                    # The pause ("Pause automatic rechecks") covers the saved C of open functions too: re-judging an open
                    # function's best attempt on every look (nine of one game's, every few minutes while a deep pass held
                    # its claims) is the same background cost the user paused. Left unread, it is checked when the pause is
                    # lifted or on Check again (a forced sync).
                    report("saved C of open functions changed; automatic rechecks are paused, so it is checked when they resume")
                    raise _SyncOvertaken
                if needs_judging and getattr(net, "shutting_down", False):
                    # Leave bulk verification for the next start, when its compiles can finish.
                    # (Overtaken, not a False result: that would acknowledge the folder as read.)
                    report("the saved code changed; it is checked when decompdecomp starts again")
                    raise _SyncOvertaken
                if needs_judging:
                    reason = ("Shared linking inputs or function layout changed. Saved functions must be rebuilt to confirm their original bytes."
                              if all_code else f"Build inputs changed for {len(affected or [])} functions. Only their saved sources are being rechecked; other matches are retained.")
                    causes = _verification_causes(input_changes, bool(pending_matches), all_code,
                                                  compared_manifest, merged_manifest)
                    saves.log.info('Saved verification planned project=%s causes=%s functions=%s',
                                   slug, ','.join(causes), 'all' if all_code else len(affected or ()))
                    self._activity(slug, reason=reason, full_recheck=not held and (all_code or bool(function_rows) and
                                   all(row["name"] in (affected or set()) for row in function_rows)))
                if toolchain and needs_judging:
                    if not toolchains.known(toolchain):
                        # #118: no Setup can install a compiler decompdecomp doesn't know. Open the project and
                        # leave the folder's sources unjudged until the user picks one in Settings.
                        self.blocked[slug] = (self._read_signature(folder), dirty.token, config_key)
                        self.errors[slug] = (f"progress/decompdecomp.json names {toolchain}, which isn't a compiler "
                                             "decompdecomp has. Pick one in this project's Settings; its saved code "
                                             "waits until then.")
                        return False
                    if toolchains.installed(toolchain) is None:
                        raise NetworkError(
                            f"Install {toolchains.get(toolchain).name} ({toolchain}) in Setup before continuing: "
                            "progress/decompdecomp.json's code has to be judged with it.")
                stale_revision = (saves._manifest_revision(merged_manifest)
                                  < saves._stored_revision(net, proj))
                if legacy_newer or stale_revision:
                    merged_manifest["saved_at"] = time.time()
                    merged_manifest["revision"] = saves._next_revision(net, proj, folder)
                    pending[saves.MANIFEST] = saves.manifest_text(merged_manifest)
                applied_files = candidate
                applied_manifest = merged_manifest
            layout_by_name = {f["name"]: f for f in applied_manifest.get("layout", [])}
            layout_by_vram: dict[int, list] = {}
            for entry in applied_manifest.get("layout", []):
                layout_by_vram.setdefault(entry["vram"], []).append(entry)
            restore_notes = applied_manifest.get('notes', []) != parsed(rendered[saves.MANIFEST]).get('notes', [])
            if admit is not None:
                prepared_project = dict(proj)
                def current():
                    return (dict(net._project(slug)) == prepared_project
                            and self._dirty(pid) == dirty
                            and self._baseline(pid) == baseline
                            # Stat each path again, using cached text only for the same file version.
                            and _read(folder, cache=self.file_cache) == disk)
                # _repair only repairs this project's own folder under its lock.
                # Verification can release every recursive project lock while it waits;
                # metadata-only no-ops can stay under the project lock instead.
                def substantive_metadata(value):
                    # Old manifests may explicitly store empty optional sections.
                    return {key: item for key, item in value.items()
                            if key not in ('saved_at', 'revision')
                            and not (key in ('notes', 'verification') and not item)}
                unchanged_inputs = (not needs_judging and not (input_changes - {saves.MANIFEST})
                                    and substantive_metadata(compared_manifest) == substantive_metadata(merged_manifest))
                if needs_judging or before is not None and not unchanged_inputs:
                    admit(current)
                elif not current():
                    # A first save or a semantically unchanged save has no compiler work.
                    # Keep the project lock and validate the snapshot without a shared lane.
                    raise _RestartSync
            # The legacy file keeps credits in the same atomic rollback as the
            # restore. Separate stores resolve shared identities before locking
            # project state, never by opening a nested catalog transaction.
            agents = (None if store is net.store else saves._context_agents(
                net, store, applied_manifest, report.check_cancel, restore_notes=restore_notes))
            try:
                # Import inputs and schedule verification together. Keep existing matches
                # intact until the saved judge can publish individual verdicts.
                with store.tx() as db:
                    rows = db.execute("SELECT id,name,vram,status FROM functions WHERE project_id=?",
                                      (pid,)).fetchall()
                    checks = dict(queued_matches)
                    impacted_names = affected or set()
                    rejudge_best = set()
                    for row in rows:
                        if row["name"] in deferred and row["id"] not in checks:
                            continue  # its saved C is the database's own verdict: checked again when due
                        if row["name"] in held and row["status"] != "matched":
                            # (the pause: its verdict, status and claims stay; judged once rechecks resume)
                            deferred.add(row["name"])
                            continue
                        impacted = all_code or row["name"] in impacted_names
                        file = saves._source_file(row["name"])
                        path = f"src/{file}"
                        changed_source = path in applied_changed
                        changed_best = f"best/{file}" in applied_changed
                        if not (impacted or changed_source or changed_best):
                            continue
                        entry = layout_by_name.get(row["name"])
                        if entry is None or entry["vram"] != row["vram"]:
                            candidates = layout_by_vram.get(row["vram"], [])
                            entry = candidates[0] if len(candidates) == 1 else None
                        status = (entry or {}).get("status", "open")
                        if row["status"] == "matched":
                            # A deliberate removal has its own verdict. An absent
                            # entry alone cannot invalidate a previously verified match.
                            if path in changed and path not in applied_files:
                                checks[row["id"]] = status
                            else:
                                checks.setdefault(row["id"], "")
                            continue
                        # A saved draft is a proposal. Keep the last scored C and let the judge
                        # publish a better replacement, even if the saved file went missing.
                        if changed_best:
                            rejudge_best.add(row["name"])
                        db.execute("UPDATE functions SET status=?, "
                                   "matched_source=NULL,matched_agent_id=NULL,matched_at=NULL,readable=0 WHERE id=?",
                                   (status, row["id"]))
                        db.execute("DELETE FROM claims WHERE function_id=?", (row["id"],))
                    if checks:
                        db.execute("INSERT INTO settings(key,value) VALUES(?,?) "
                                   "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                                   (f"saved_match_checks:{pid}", json.dumps(checks)))
                    # A source-only edit must not replay the whole note history. Compare
                    # with the fresh database render, retaining concurrent new notes too.
                    # (#7531) Everything below was planned from a render of the database that can be seconds to
                    # minutes old by now (the lane, the writer). Only what that render had and the folder left out is
                    # removed: a note, an accepted fact or a private header added since is not the folder's to drop.
                    if restore_notes:
                        db.execute("DELETE FROM notes WHERE project_id=? AND id<=?", (pid, note_mark))
                    planned = compared_manifest if isinstance(compared_manifest, dict) else {}
                    removed_knowledge = json.dumps(sorted(set(planned.get('knowledge') or [])
                                                          - set(applied_manifest.get('knowledge') or [])))
                    db.execute("DELETE FROM knowledge_support WHERE knowledge_id IN (SELECT id FROM knowledge "
                               "WHERE project_id=? AND status='accepted' AND text IN "
                               "(SELECT value FROM json_each(?)))", (pid, removed_knowledge))
                    db.execute("DELETE FROM knowledge WHERE project_id=? AND status='accepted' "
                               "AND text IN (SELECT value FROM json_each(?))", (pid, removed_knowledge))
                    units = set(applied_manifest.get("headers") or {})
                    planned_units = set(planned.get("headers") or {})
                    for row in db.execute("SELECT DISTINCT unit FROM context_versions WHERE project_id=?",
                                          (pid,)).fetchall():
                        if row["unit"] and row["unit"] not in units and row["unit"] in planned_units:
                            db.execute("DELETE FROM context_versions WHERE project_id=? AND unit=?",
                                       (pid, row["unit"]))
                    with compiler.cancellable(report.check_cancel):
                        by_name, _ = saves._apply_context(net, slug, folder, applied_manifest, report,
                                                         files=applied_files, restore_notes=restore_notes, agents=agents,
                                                         base=planned, base_files=database_files or None)
                    report.check_cancel()
                    if not saves._publish(folder, pending, removed, expected=disk,
                                          chosen=bool(cfg.get("progress_folder")), guarded=disk.keys() | applied_changed,
                                          write_before_remove=reconciled_renames):
                        raise _FolderChanged
            except _FolderChanged:
                return self._refused(slug, folder, set(pending) | set(removed) | disk.keys() | applied_changed,
                                     disk, dirty.token, config_key)
            # Notes/instructions do not change the bytes being judged. Invalidating on every
            # metadata import discarded concurrent compiles even though their inputs survived.
            if judging_change:
                self.revisions[slug] = self.revisions.get(slug, 0) + 1
            self.published[slug] = set(pending) | set(removed)
            # Publication changes file versions, so the read reloads those files and reuses the rest.
            disk = _read(folder, cache=self.file_cache)
            # (only the database's own files: a contributor's file moved by a rename, and the manifest, which
            # describes the whole folder and is acknowledged with it, are still read again if this judge stops)
            self._remember_written(pid, {name: disk.get(name) for name in removed if name != saves.MANIFEST} | {
                name: disk.get(name) for name, text in pending.items()
                if name != saves.MANIFEST and text == database_files.get(name)})
            known_names = {row["name"] for row in metadata_rows(store, ("name",),
                "SELECT name FROM functions WHERE project_id=?", pid)}
            manifest = _manifest(disk, cfg, known_names)
            saves._remember_revision(net, slug, manifest)
            saved = manifest.get("functions") or {}
            if affected is not None and needs_judging:
                saved = {name: info for name, info in saved.items() if name in affected}
            if held:
                saved = {name: info for name, info in saved.items() if name not in held}
            verifying = {}
            if checks and match_checks_paused:
                # Keep the old verdict and the disk inputs for resumption, including
                # removal requests. New work still goes through the ordinary judge.
                queued_names = {row["name"] for row in store.all(
                    "SELECT name FROM functions WHERE status='matched' AND id IN (SELECT key FROM json_each(?))",
                    json.dumps(checks))}
                saved = {name: info for name, info in saved.items() if name not in queued_names}
            elif checks:
                rows = store.all("SELECT id,name,vram,matched_source,readable FROM functions "
                                 "WHERE status='matched' AND id IN (SELECT key FROM json_each(?))",
                                 json.dumps(checks))
                for row in rows:
                    name = row["name"]
                    info = manifest.get("functions", {}).get(name)
                    removal = checks[row["id"]]
                    verifying[name] = (removal, row["matched_source"])
                    saved[name] = info or {"vram": row["vram"], "matched_by": "", "readable": row["readable"]}
                needs_judging = needs_judging or bool(verifying)
            self.results[slug], recheck = self._judge_saved(slug, folder, manifest, by_name,
                                                    saved, report,
                                                    files=disk, judge_code=needs_judging, verifying=verifying,
                                                    rejudge_best=rejudge_best)
            if any(status == "asm" for status, _ in verifying.values()):
                saves._restore_set_aside(store, pid, manifest.get("set_aside") or [])
            # The saved judge has finished (including its worker's publications).
            # Rendering/export still holds this project's lock and file guards, but
            # must not occupy another project's compiler admission lane.
            self._release_verification(slug)
            self._activity(slug, phase="Saving verified progress", function=None)
            net.bump_generation(pid)
            proj = net._project(slug)
            # `_apply_context` and the judge write matches and notes of their own: acknowledge the writes this
            # sync's final render saw.
            applied_dirty = self._dirty(pid)
            applied_tokens = [r["token"] for r in self._dirty_files(pid)]
            rendered, _ = saves._render(net, slug)
            # The import judge can promote a draft or reject a former match. Publish both
            # path transitions before acknowledging its dirty tokens, so the saved verdict
            # and source location agree with the judge. Move only the unchanged input C.
            promoted = {name: text for name, text in rendered.items()
                        if name.startswith("src/") and name not in disk
                        and "best/"+name[4:] in disk
                        and saves._source_text(disk["best/"+name[4:]]) == text}
            demoted = {name: text for name, text in rendered.items()
                       if name.startswith("best/") and name not in disk
                       and "src/"+name[5:] in disk
                       and saves._source_text(disk["src/"+name[5:]]) == text}
            # Foreground work may replace an existing saved C while this recheck compiles.
            # Publish only its affected files, guarded against an editor's newer disk contents.
            foreground_names = recheck.functions if recheck is not None else set()
            foreground_files = {name: text for name, text in rendered.items()
                                if ((name.startswith(('src/', 'best/')) and name.split('/', 1)[1][:-2] in foreground_names)
                                    or (name.startswith('include/') and recheck is not None and recheck.foreground))
                                and text != disk.get(name)}
            # The database can move past a judged file while the judge runs (the permuter improves the best draft
            # meanwhile). The final render then holds the newer C, but the folder kept the judged file, and the
            # baseline below records the render as published: every later import compared them, found them
            # different and compiled the same old draft again, hundreds of times an hour. The judged file's verdict
            # is recorded, so publish the database's newer C over it.
            judged_files = ({f"{kind}/{saves._source_file(name)}" for name in saved for kind in ("src", "best")}
                            if needs_judging else set())
            changed_drafts = {f"best/{saves._source_file(name)}" for name in rejudge_best}
            moved = {name: text for name, text in rendered.items()
                     if (name in judged_files and name in disk or name in changed_drafts)
                     and (name not in disk or saves._source_text(disk[name]) != saves._source_text(text))}
            foreground_files.update(moved)
            # (and a header the save names but the folder lacks: see the merge above)
            missing_headers = {name: text for name, text in rendered.items()
                               if name.startswith("include/") and name not in disk}
            foreground_files.update(missing_headers)
            # (#7531) The settings and headers the database moved to while the judge ran (a bundle approved meanwhile:
            # a function's profile and its private header). The baseline below records this render as published, so
            # left unwritten the folder kept the older manifest while the record said otherwise, and the next import
            # read the difference as the folder deleting that profile: it was removed from the project's settings.
            moved_headers = {name: text for name, text in rendered.items()
                             if name.startswith("include/") and name in disk and text != disk[name]}
            foreground_files.update(moved_headers)
            moved_manifest = (saves.MANIFEST in disk and rendered[saves.MANIFEST] != disk[saves.MANIFEST]
                              and not saves.only_stamp_differs(rendered[saves.MANIFEST], disk[saves.MANIFEST]))
            if (promoted or demoted or moved or missing_headers or moved_headers or moved_manifest
                    or (recheck is not None and recheck.foreground)):
                obsolete = {"best/"+name[4:]: disk["best/"+name[4:]] for name in promoted}
                obsolete.update({"src/"+name[5:]: disk["src/"+name[5:]] for name in demoted})
                obsolete.update({name: text for name, text in disk.items()
                                 if name.startswith(("src/", "best/")) and name.split("/", 1)[1][:-2] in foreground_names
                                 and name not in rendered})
                transitions = promoted | demoted | foreground_files
                transitions[saves.MANIFEST] = rendered[saves.MANIFEST]
                if not saves._publish(folder, transitions, obsolete, expected=disk,
                                      chosen=bool(cfg.get("progress_folder"))):
                    # an editor wrote meanwhile; leave dirty tokens for the retry
                    return self._refused(slug, folder, set(transitions) | set(obsolete), disk, dirty.token, config_key)
                disk = _read(folder)
                saves._remember_revision(net, slug, parsed(rendered[saves.MANIFEST]))
                proj = net._project(slug)
                self.published[slug].update(transitions.keys() | obsolete.keys())
                self.results[slug] = self.results[slug] | {
                    "matched": sum(name.startswith("src/") for name in rendered),
                    "best": sum(name.startswith("best/") for name in rendered)}
            self._remember(pid, disk, rendered, _config_key(proj, net.cfg(proj)),
                           applied_dirty.token, applied_tokens, rechecks=(deferred, recheck_due),
                           keep_match_checks=match_checks_paused)
            if baseline is not None and net.cfg(proj).get('auto_commit_matches'):
                # Queue promotions after attribution is restored to the contributing agent.
                from . import match_commits
                old = json.loads(baseline.projected.manifest or '{}').get('functions', {})
                new = parsed(rendered[saves.MANIFEST]).get('functions', {})
                promoted_names = [name for name, info in new.items()
                                  if 'matched_by' in info and 'matched_by' not in old.get(name, {})]
                for name in promoted_names:
                    row = store.one('SELECT id FROM functions WHERE project_id=? AND name=?', pid, name)
                    if row:match_commits.enqueue(net, proj, row['id'], restored=True)
            return True
        if baseline is None:
            return self._publish_initial(slug, proj, folder, disk, dirty, config_key)
        return False
