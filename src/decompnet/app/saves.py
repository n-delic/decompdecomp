"""A ROM project's work as a folder of plain files, and a project rebuilt from one: to move to another computer (the
owner changes Linux distributions now and then), to keep in git, or to start over after something broke.

The progress folder is authoritative; progress.py keeps the engine's database in step with edits and git merges.
It contains what people and agents made: the matched C, the best attempts, the shared headers, the names, the function
splits, the notes, the instructions, which functions helpers take first, what agents learned, the compiler and its
ranges. Never the game: the save
holds its fingerprint (sha1), and a restore asks for the user's own copy and checks it's the same game. Every
matched function is judged again on the way in: a match counts because it matches, not because a file says so.

A project-mode game (DS, GameCube, Wii, PC; a public decomp) keeps its matched C in its own source files and git;
what only the database has is each open function's closest attempt, and a save writes those (best/), with a README
(#43: on a DS game near-misses of 97-99.9% were locked away, wanted for a port while matching goes on).
"""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
import weakref
from collections import deque
from contextlib import closing, contextmanager, nullcontext
from pathlib import Path

from .. import compiler, consoles, thread_status, toolchains
from ..hostenv import NO_WINDOW, stop_process_tree
from ..metadata_rows import rows as metadata_rows
from ..network import CLAIM_ORDERS, NetworkError
from ..read_cache import ReadPending
from ..readme_links import DECOMPDECOMP, START_YOUR_OWN
from ..request_timing import phase
from ..scoring import percent_text
from . import save_readme
from .restore_effects import batched as restore_batch

# Headers that belong to one function, not to a source file: an exact match's (app/exact_match_inputs.py) and the
# declarations source preparation wrote for it (app/source_preparation.py). A save that kept only the first kind
# lost the second, and three of an N64 game's matches stopped compiling against the shared header.
PRIVATE_HEADERS = ("exact_match_", "local_source_")

# Format 2 keeps a manifest's agents' notes and its verification records in files of their own (SIDE_FILES): on a
# 2,000-function game they were 25 MB of a 27 MB decompdecomp.json, rewritten whole for every new best score. The app
# works with one joined manifest text (manifest_text); only the folder and git hold it split (split_manifest,
# join_manifest). A format 1 save keeps them inside and is read as it is; its next write uses split files. A save
# containing post-import discoveries uses format 3 so an older app cannot discard their restore information.
FORMAT = 2
RECOVERY_FORMAT = 3  # older apps must not rewrite a save whose recovered entries they cannot restore
SPLIT_FORMATS = (2, RECOVERY_FORMAT)
FORMATS = (1, *SPLIT_FORMATS)
MANIFEST = "decompdecomp.json"
NOTES_FILE = "notes.json"
VERIFICATION_FILE = "verification.json"
SIDE_FILES = {"notes": NOTES_FILE, "verification": VERIFICATION_FILE}  # manifest key -> its file, in joined order
SIDE_DEFAULTS = {"notes": list, "verification": dict}
TOP_FILES = (MANIFEST, NOTES_FILE, VERIFICATION_FILE)  # the save's own top-level files a sync reads
SAVE_FOLDER = "progress"  # in the project's folder, unless the user picks another
COMMIT_RETRY_SECONDS = 30  # failed background commits keep their durable work pending
SET_ASIDE_META = ("asm_code", "not_c", "asm_twin", "verified_assembly")  # why an agent or user set a function aside
SOURCE_COMPONENT_BYTES = 249  # leaves room for the publisher's .c.tmp suffix under common 255-byte limits
SOURCE_PREFIX_BYTES = 80  # readable hint; the SHA-256 suffix distinguishes symbols with the same prefix
GIT_TIMEOUT = 300
log = logging.getLogger("decompdecomp")



def _settings(row) -> dict:
    """A project's settings for reading, parsed once per version (engine/core.py Core.cfg): the background loops read
    a few flags every second or two, and a big project's settings are half a megabyte of JSON."""
    from .engine.core import Core
    return Core.cfg(row)

def _source_file(name: str) -> str:
    """Keep C++ template symbols intact, but fit their source files on Windows and Unix filesystems.

    The layout retains the full symbol; its digest makes the shortened filename stable across computers and
    different from another template with the same prefix. Leave room for the publisher's .c.tmp suffix.
    """
    if len(name.encode("utf-8")) <= SOURCE_COMPONENT_BYTES:
        return name + ".c"
    prefix = name.encode("utf-8")[:SOURCE_PREFIX_BYTES].decode("utf-8", errors="ignore")
    return prefix + "_" + hashlib.sha256(name.encode("utf-8")).hexdigest() + ".c"


def _header_file(unit: str) -> str:
    return "common.h" if not unit else f"common_{unit}.h"


def _source_text(text: str) -> str:
    # Leading blank lines can affect __LINE__, so saving must preserve them too.
    return text if text.endswith("\n") else text + "\n"


def _same_saved(stored: str | None, text: str | None) -> bool:
    """Whether the database's C is the C saved on disk: a save adds a final newline (_source_text) that the database's
    copy may lack, and compared raw, every read judged the same ~140 saved attempts again."""
    return stored is not None and text is not None and _source_text(stored) == text


def default_folder(net, slug: str) -> Path:
    """The project's progress folder. Reads the project row rather than `net._project`, which synchronizes: a save to
    another folder must not be stopped by the default folder's unresolved git merge (#101 review)."""
    store = net.project_store(slug)
    proj = store.one("SELECT * FROM projects WHERE slug=?", slug)
    if proj is None:
        raise NetworkError(f"no project {slug!r} here: check its name, or whether it was removed")
    folder = Path(net.cfg(proj).get("progress_folder") or Path(proj["root"]) / SAVE_FOLDER)
    from . import folder_owner
    folder_owner.refuse(net, proj, folder)  # a copy of the database in another home never writes this one's folder
    return folder


def save_folder(net, slug: str) -> Path:
    """The last successful manual save, or the linked progress folder for a project opened from a save.

    This is a local preference, kept out of the shared manifest: another computer has its own paths.
    Saving a backup elsewhere does not move the authoritative progress folder.
    """
    store = net.project_store(slug)
    proj = store.one("SELECT * FROM projects WHERE slug=?", slug)
    if proj is None:
        raise NetworkError(f"no project {slug!r} here: check its name, or whether it was removed")
    return Path(net.cfg(proj).get("save_folder") or default_folder(net, slug))


def _remember_folder(net, project_id: int, folder: Path, *, chosen: bool) -> None:
    # A rescue save must work even when synchronizing the authoritative folder fails. Only update local config.
    store = net.project_store(project_id)
    with store.tx() as db:
        row = db.execute("SELECT config FROM projects WHERE id=?", (project_id,)).fetchone()
        cfg = json.loads(row["config"])
        if chosen:
            cfg["save_folder"] = str(folder)
        else:
            cfg.pop("save_folder", None)
        db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(cfg), project_id))


def build_checkout(folder: Path) -> Path | None:
    """A selected build root, or its progress child, has one safe progress destination."""
    for root in (folder, folder.parent):
        if (root / 'build.json').is_file() and (root / 'build.py').is_file():
            return root
    return None


def progress_destination(folder: Path) -> Path:
    """Never mix a portable save's flat src/include tree with a standalone build."""
    root = build_checkout(folder)
    if root == folder:
        target = root / SAVE_FOLDER
        if target.is_symlink():
            raise NetworkError("The detected progress subfolder is a symbolic link. Choose its actual location explicitly.")
        return target
    return folder


def save(net, slug: str, folder: Path | None = None) -> dict:
    """Write the project's work to `folder` (default: progress/ in the project's folder). Returns what was saved.

    A folder chosen here is written from the database alone: the default progress folder can be in the middle of a
    git merge or a failed write, and "Save now" elsewhere must still get the work out."""
    default = default_folder(net, slug)
    target = progress_destination(Path(folder)) if folder is not None else default
    try:
        chosen = target.resolve() != default.resolve()
    except OSError:  # a path that can't be resolved (a broken link): compare it as written
        chosen = target != default
    progress = getattr(net, "progress", None)
    was_busy = getattr(progress.local, "busy", False) if progress is not None else False
    if chosen and progress is not None:
        progress.local.busy = True  # reading the project must not apply the default folder
    try:
        proj = net._project(slug)
        _check_save_paths(target, chosen=chosen or bool(net.cfg(proj).get("progress_folder")))
        if folder is not None and target != Path(folder):
            manifest = target / MANIFEST
            if manifest.is_symlink():
                raise NetworkError("The detected progress manifest is a symbolic link. Choose a regular progress folder.")
            if manifest.is_file():
                try:
                    existing = json.loads(manifest.read_text(encoding="utf-8"))
                except ValueError:
                    raise NetworkError("Fix the saved progress manifest before replacing its files.") from None
                game = existing.get('game') if isinstance(existing, dict) else None
                if not isinstance(game, dict) or game.get('sha1') != net.cfg(proj).get('rom', {}).get('sha1'):
                    raise NetworkError("This repository's progress folder belongs to another game. Choose a different project folder.")
        if not net.is_rom(proj):
            result = _save_best(net, proj, target)
            _remember_folder(net, proj["id"], target.resolve(), chosen=chosen)
            return result
        if chosen:
            files, result = _render(net, slug, target, chosen=True)
            previous = _read_owned(target)
            if not _publish(target, files, previous, chosen=True):
                raise NetworkError("The save folder changed while it was being written. Save again after the change finishes.")
            _remember_revision(net, slug, json.loads(files[MANIFEST]))
        else:
            net.progress.sync(slug, force=True)
            net.progress.prune_matched_drafts(slug)
            manifest_path = target / MANIFEST
            # (joined: a contributor's edit to the notes beside it is an edit to the manifest too)
            manifest_before = read_manifest_text(target) if manifest_path.exists() else None
            files, result = _render(net, slug, target)
            net.progress.sync(slug, force=True)
            # A sync writes the manifest only when the database changed. A save also records when it was saved, so a
            # first sync after a database backup can tell this snapshot's age (#101 review).
            current = read_manifest_text(target) if manifest_path.exists() else None
            if current == manifest_before:
                if not _publish(target, {MANIFEST: files[MANIFEST]}, expected={MANIFEST: manifest_before},
                               chosen=bool(net.cfg(proj).get("progress_folder"))):
                    raise NetworkError("The save folder changed while it was being written. Save again after the change finishes.")
                _remember_revision(net, slug, json.loads(files[MANIFEST]))
            else:
                net.progress.sync(slug, force=True)  # a contributor wrote meanwhile: apply it, don't overwrite it
        from .data_saves import publish as publish_data  # the data's C (app/data_saves.py)
        publish_data(net, slug, target)
        from .playthrough_saves import publish as publish_playthroughs  # playthrough scripts (app/playthrough_saves.py)
        publish_playthroughs(net, slug, target)
        _remember_folder(net, proj["id"], target.resolve(), chosen=chosen)
        if chosen:
            # Local-only receipt: distinguish an untouched app backup from contributor edits.
            receipt = {"folder":str(target.resolve()), "digest":owned_digest(files)}
            with net.project_store(slug).tx() as db:
                row = db.execute("SELECT config FROM projects WHERE id=?", (proj["id"],)).fetchone()
                config = json.loads(row["config"])
                config["progress_save_receipt"] = receipt
                db.execute("UPDATE projects SET config=? WHERE id=?", (json.dumps(config), proj["id"]))
        return result | {"folder": str(target.resolve())}
    except OSError as e:
        detail = e.strerror or str(e)
        raise NetworkError(f"Couldn't save to {target}: {detail}. Choose a writable folder and try again.") from None
    finally:
        if chosen and progress is not None:
            progress.local.busy = was_busy


# Active rechecks can validate the app's actual completed writes with a publication receipt.
# An observer without a recheck for this folder returns None, avoiding unnecessary scans.
publish_watchers: "weakref.WeakSet" = weakref.WeakSet()


@phase('progress_publish')
def unexpected_files(folder: Path, names, expected: dict[str, str], *, first: bool = False) -> list[str]:
    """The files of `names` whose disk contents aren't `expected` (None: absent), README.md aside; `first`: stop at
    the first. `_publish` refuses to write over them, and a sync that keeps being refused names them."""
    found = []
    folded = {}
    for key in expected:
        folded.setdefault(key.lower(), key)
    for name in sorted(names):
        if name == "README.md" or name in SIDE_FILES.values():
            continue  # (the side files are compared as part of the joined manifest)
        path = folder / name
        if name not in expected and path.exists() and folded.get(name.lower(), name) != name:
            # A rename that only changes capitals, on a disk that ignores them: the file under the new spelling is
            # the old one, which the sync read under its old spelling. Compare it with that, not with "absent",
            # or every save finds it "changed on disk" and rolls back, forever.
            expected = {**expected, name: expected[folded[name.lower()]]}
        if name == MANIFEST and path.exists():
            try:
                current = read_manifest_text(folder)
            except (NetworkError, OSError, UnicodeError):
                current = None if not path.exists() else path.read_text(encoding="utf-8", errors="replace")
        else:
            current = path.read_text(encoding="utf-8", errors="replace") if path.exists() else None
        if current != expected.get(name):
            found.append(name)
            if first:
                break
    return found


def _replace_text(path: Path, text: str) -> None:
    """Write `path` whole through a temporary file of this write's own, then rename it into place.

    A shared `<name>.tmp` let two saves of one project interleave in the same temporary file: each wrote from the
    start through its own handle, so a shorter manifest written over a longer one kept the longer one's last bytes,
    and progress/decompdecomp.json ended in a stray `}` that every later sync refused (Extra data). The short random
    name also stays under the 255-byte limit for long source names; it ends in `.tmp`, which the progress scanners
    skip. Created with 0666 so the umask, not the temporary file, sets the saved file's permissions."""
    while True:
        temporary = path.with_name(f".{uuid.uuid4().hex[:12]}.tmp")
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
            break
        except FileExistsError:
            continue
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(temporary, path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _publish(folder: Path, files: dict[str, str], previous: dict[str, str] | None = None,
             expected: dict[str, str] | None = None, *, chosen: bool = False, guarded=(),
             write_before_remove: bool = False) -> bool:
    """Only change owned files whose contents changed; keep git and contributors' other files intact.

    `chosen`: the progress folder is the one the user saved to or configured, so a link at its own path is theirs to
    keep; links inside it are still refused.

    `files`, `previous` and `expected` hold the joined manifest (manifest_text); it's written as the files a format
    2 save keeps (split_manifest), each only when it changed: a new best score rewrites decompdecomp.json, not the
    notes beside it. `guarded` also checks captured inputs the caller imported without writing them."""
    # Imports must also protect read-only inputs used to change database context.
    # Keep them out of the write/removal sets. Ordinary saves guard only their writes.
    guarded = set(guarded)
    logical = files.keys() | (previous or {}).keys() | guarded
    files = split_files(files)
    if previous is not None:
        # Only its names are used (what to remove; some callers pass hashes): a manifest owns its side files.
        previous = dict.fromkeys(previous.keys() | (set(SIDE_FILES.values()) if MANIFEST in previous else set()))
    names = files.keys() | (previous or {}).keys() | guarded
    for name in names:
        path = Path(name)
        if path.is_absolute() or ".." in path.parts or path.as_posix() != name:
            raise NetworkError("Progress contains an unsafe file path. Fix its manifest before saving again.")
        if name not in (*TOP_FILES, "README.md", "data.json", "playthroughs.json") and not name.startswith(("src/", "best/", "include/", "data/", "playthrough/")):
            raise NetworkError("Progress contains an unsupported file path. Fix its manifest before saving again.")
        target = folder / path
        for parent in (target, *target.parents):
            if parent == folder.parent:
                break
            if parent == folder and chosen:
                continue
            if parent.is_symlink():
                raise NetworkError("Progress paths cannot use symbolic links. Replace the link and try again.")
        if target.exists() and not target.is_file():
            raise NetworkError("Progress files must be regular files. Replace the conflicting path and try again.")
    if expected is not None and unexpected_files(folder, logical, expected, first=True):
        return False  # git or an editor wrote while the database was being rendered: read it next time
    receipts = []
    written = {}
    removed = set()
    complete = False
    obsolete = (previous or {}).keys() - files.keys()

    def remove_obsolete():
        for name in obsolete:
            (folder / name).unlink(missing_ok=True)
            removed.add(name)

    try:
        for watcher in list(publish_watchers):
            receipt = watcher.publish_begin(folder)
            if receipt is not None:receipts.append((watcher, receipt))
        if not write_before_remove:
            remove_obsolete()
        # A rename must copy any edits before removing the file they came from.
        # Publish its layout after writing the replacement C, so a retry can
        # still recognize the old filename if writing a new source fails.
        entries = sorted(files.items(), key=lambda entry: entry[0] == MANIFEST) if write_before_remove else files.items()
        for name, text in entries:
            path = folder / name
            if path.exists() and path.read_text(encoding="utf-8") == text:
                continue
            path.parent.mkdir(parents=True, exist_ok=True)
            _replace_text(path, text)
            written[name] = text
        if write_before_remove:
            remove_obsolete()
        complete = True
    finally:
        for watcher, receipt in receipts:
            watcher.publish_end(folder, receipt, written, removed, complete=complete)
    return True


def manifest_text(manifest: dict) -> str:
    """The joined manifest text the app renders, compares and merges, with every side key present and
    last, so that splitting it and joining the files again gives back these exact bytes (a sync compares hashes)."""
    body = {key: value for key, value in manifest.items() if key not in SIDE_FILES}
    body["format"] = RECOVERY_FORMAT if body.get('recovered') else FORMAT
    for key in SIDE_FILES:
        value = manifest.get(key)
        body[key] = SIDE_DEFAULTS[key]() if value is None else value
    return json.dumps(body, indent=1) + "\n"


SPLIT_KEPT = 4
_split: dict[str, dict[str, str]] = {}
_split_lock = threading.Lock()


def split_manifest_dict(manifest: dict) -> dict[str, str]:
    """A manifest dict as the files a format 2 or 3 save holds, without round-tripping through joined JSON."""
    body = {key: value for key, value in manifest.items() if key not in SIDE_FILES}
    body["format"] = RECOVERY_FORMAT if body.get("recovered") else FORMAT
    files = {MANIFEST: json.dumps(body, indent=1) + "\n"}
    for key, name in SIDE_FILES.items():
        value = manifest.get(key)
        files[name] = json.dumps(SIDE_DEFAULTS[key]() if value is None else value, indent=1) + "\n"
    return files


def split_manifest(text: str) -> dict[str, str]:
    """A joined manifest as the files a format 2 or 3 save holds: decompdecomp.json without the side keys, and one file
    for each. An older (format 1) text is written as it is."""
    with _split_lock:
        cached = _split.get(text)
        if cached is not None:
            return dict(cached)
    manifest = json.loads(text)
    if not isinstance(manifest, dict) or manifest.get("format") not in SPLIT_FORMATS:
        return {MANIFEST: text}
    files = {MANIFEST: json.dumps({k: v for k, v in manifest.items() if k not in SIDE_FILES}, indent=1) + "\n"}
    for key, name in SIDE_FILES.items():
        value = manifest.get(key)
        files[name] = json.dumps(SIDE_DEFAULTS[key]() if value is None else value, indent=1) + "\n"
    with _split_lock:
        _split[text] = files
        while len(_split) > SPLIT_KEPT:
            _split.pop(next(iter(_split)))
    return dict(files)


JOINED_KEPT = 3  # joined manifests kept, one per project a sync is reading (each the size of the save's manifest)
_joined: dict[tuple, str] = {}
_joined_lock = threading.Lock()


def join_manifest(manifest: str, side: dict[str, str | None]) -> str:
    """The joined text of a save's decompdecomp.json and its side files (file name -> text, None when absent).

    A format 1 manifest is its own text. A split-format one with a side file missing is refused: read as "no notes", a
    partial copy or an old .gitignore would make a sync delete the project's notes."""
    cache_key = (manifest, *(side.get(name) for name in SIDE_FILES.values()))
    with _joined_lock:
        if cache_key in _joined:
            return _joined[cache_key]
    try:
        parsed = json.loads(manifest)
    except ValueError:
        return manifest  # (the caller says what's wrong with it, as for any unreadable manifest)
    if not isinstance(parsed, dict) or parsed.get("format") not in SPLIT_FORMATS:
        return manifest
    # A side key written into the manifest itself (an edit by hand, another tool) is the save's: it wins, and the
    # next write moves it to its file. Only a key that is in neither is a missing file.
    wanted = {key: name for key, name in SIDE_FILES.items() if key not in parsed}
    if "notes" in wanted and side.get(NOTES_FILE) is None:
        raise NetworkError(f"The save's {NOTES_FILE} is missing beside {MANIFEST}. Restore it from Git or a backup of "
                           "the progress folder before continuing: read without it, the save would delete the "
                           "project's agents' notes.")
    for key, name in wanted.items():
        if side.get(name) is None:
            # Missing match records only cost their file: the database's are written again with the next save.
            parsed[key] = SIDE_DEFAULTS[key]()
            continue
        try:
            parsed[key] = json.loads(side[name])
        except ValueError:
            raise NetworkError(f"The save's {name} isn't valid JSON. Restore it from Git or fix it, then try again.") from None
    joined = json.dumps(parsed, indent=1) + "\n"
    with _joined_lock:
        # Every sync that reads the folder joins it again; unchanged files come back as the same cached strings,
        # whose hashes Python keeps, so a repeat costs a lookup instead of parsing and encoding 25 MB.
        _joined[cache_key] = joined
        while len(_joined) > JOINED_KEPT:
            _joined.pop(next(iter(_joined)))
    return joined


def join_files(files: dict[str, str]) -> dict[str, str]:
    """A folder's or a commit's files with decompdecomp.json joined and its side files folded into it."""
    if MANIFEST not in files:
        return {name: text for name, text in files.items() if name not in SIDE_FILES.values()}
    joined = {name: text for name, text in files.items() if name not in SIDE_FILES.values()}
    joined[MANIFEST] = join_manifest(files[MANIFEST], {name: files.get(name) for name in SIDE_FILES.values()})
    return joined


def split_files(files: dict[str, str]) -> dict[str, str]:
    """Logical files (one joined manifest) as the files written to a folder or a commit."""
    if MANIFEST not in files:
        return dict(files)
    split = {name: text for name, text in files.items() if name != MANIFEST}
    split.update(split_manifest(files[MANIFEST]))
    return split


def read_manifest_text(folder: Path) -> str:
    """A folder's joined manifest text."""
    text = (folder / MANIFEST).read_text(encoding="utf-8")
    side = {name: (folder / name).read_text(encoding="utf-8") if (folder / name).is_file() else None
            for name in SIDE_FILES.values()}
    return join_manifest(text, side)


def read_saved(folder: Path, name: str) -> str | None:
    """A save file's text as the app compares it (the manifest joined with its side files); None when absent."""
    path = folder / name
    if not path.exists():
        return None
    return read_manifest_text(folder) if name == MANIFEST else path.read_text(encoding="utf-8")


def read_manifest(folder: Path) -> dict:
    return json.loads(read_manifest_text(folder))


def _unstamped(text: str) -> tuple[str, str] | None:
    """A rendered manifest without its "saved_at" and "revision" lines (the first keys after "format", as _manifest
    writes them); None when they aren't there."""
    start = text.find('\n "saved_at": ', 0, 200)
    if start < 0:
        return None
    revision = text.find('\n', start + 1)
    if not text.startswith('\n "revision": ', revision):
        return None
    end = text.find('\n', revision + 1)
    return (text[:start], text[end:]) if end >= 0 else None


def only_stamp_differs(new: str | None, old: str | None) -> bool:
    """Two manifests that say the same but when they were written and their revision: publishing the new one would
    rewrite the whole file (27 MB on a 2,000-function game) to say nothing new, and bump the revision for nothing."""
    if not new or not old or new == old:
        return False
    unstamped = _unstamped(new)
    return unstamped is not None and unstamped == _unstamped(old)


def _manifest_revision(manifest: dict) -> int:
    """A manifest's revision; 0 for saves written before manifests had one."""
    value = manifest.get("revision")
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _revision_value(value) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _stored_revision(net, proj) -> int:
    """The highest revision this database has written for its project's progress folder (app/project_counters.py:
    every save bumped it inside the project's settings, rewriting megabytes of them)."""
    from . import project_counters
    # (and the settings' own, which a database restored or written before the move may hold, higher)
    return max(_revision_value(project_counters.stored(net, proj, project_counters.REVISION)),
               _revision_value(net.cfg(proj).get(project_counters.REVISION)))


def _next_revision(net, proj, folder: Path) -> int:
    """One more than the highest revision this project or the folder has seen.

    A revision tells a first sync without `progress_state` (a database restored from backup, a project copied without
    .decomp) whether the folder is an older snapshot than the database's own work (#101 review)."""
    revision = _stored_revision(net, proj)
    try:
        previous = json.loads((folder / MANIFEST).read_text(encoding="utf-8"))
        revision = max(revision, _manifest_revision(previous))
    except (OSError, ValueError, TypeError):
        pass
    return revision + 1


def _remember_revision(net, slug: str, manifest: dict) -> None:
    """Record the revision of a manifest this project just wrote, for the next first sync without a baseline."""
    from . import project_counters
    store = net.project_store(slug)
    written = _manifest_revision(manifest)
    if written <= 0:
        return
    # Read before taking the writer: a sync calls this holding the project's lock, and one that had nothing to record
    # still waited for the writer behind other processes, once for 485 seconds with every lookup queued behind it.
    proj = store.one("SELECT id,config FROM projects WHERE slug=?", slug)
    if proj is None or written <= _stored_revision(net, proj):
        return
    project_counters.update(net, proj, project_counters.REVISION,
                            lambda stored: max(written, _revision_value(stored)))


def _check_progress_folder(folder: Path, *, chosen: bool = False) -> None:
    """Reject links or wrong types before README, the progress card or a source write can follow one outside the
    progress folder. `chosen`: the user picked this folder itself in Settings or the Save dialog, so a link at its
    own path is theirs to keep; links inside it are never followed."""
    if folder.is_symlink():
        if not chosen:
            raise NetworkError("The progress folder is a symbolic link to another place. Replace it with a real folder, "
                               "or choose that place in the project's Settings, and try again.")
        if not folder.is_dir():
            raise NetworkError("The progress folder's link points to a place that isn't a folder. "
                               "Fix the link and try again.")
    for name in ("README.md", *save_readme.CARDS):
        path = folder / name
        if path.is_symlink():
            raise NetworkError("Progress paths cannot use symbolic links. Replace the link and try again.")
        if path.exists() and path.is_dir():
            raise NetworkError("The progress folder contains a path with the wrong type. Move it and try again.")
    for name in ("src", "best", "include"):
        path = folder / name
        if path.is_symlink():
            raise NetworkError("Progress folders must be regular directories. Replace the symbolic link and try again.")
        if path.exists() and not path.is_dir():
            raise NetworkError("The progress folder contains a path with the wrong type. Move it and try again.")


def _check_save_paths(folder: Path, *, chosen: bool = False) -> None:
    """Reject links before README, the map or a save's files can follow one outside the selected save folder."""
    if (folder / 'build.json').is_file() and (folder / 'build.py').is_file():
        raise NetworkError('This is a standalone build checkout. Use Sync to Git repository instead of Save now, '
                           'and keep the progress folder separate from the build tree.')
    _check_progress_folder(folder, chosen=chosen)
    for name in ("src", "best", "include"):
        path = folder / name
        if path.is_dir():
            for child in path.iterdir():
                if child.is_symlink() or not child.is_file():
                    raise NetworkError("Progress files must be regular files. Replace the conflicting path and try again.")


_read_cache_local = threading.local()


@contextmanager
def _using_read_cache(cache):
    previous = getattr(_read_cache_local, "cache", None)
    _read_cache_local.cache = cache
    try:
        yield
    finally:
        _read_cache_local.cache = previous


def _read_owned(folder: Path) -> dict[str, str]:
    """Read only the generated files a previous manifest says this save owns."""
    if not (folder / MANIFEST).exists():
        return {}
    from .progress import _read

    previous = _read(folder, cache=getattr(_read_cache_local, "cache", None))
    try:
        manifest = json.loads(previous[MANIFEST])
        functions = manifest["functions"]
        headers = manifest["headers"]
        if not isinstance(functions, dict) or not isinstance(headers, dict):
            raise ValueError
    except (KeyError, TypeError, ValueError):
        raise NetworkError("Fix the saved project's manifest before replacing its files.") from None
    owned = {MANIFEST}
    owned.update(f"src/{_source_file(name)}" if "matched_by" in info else f"best/{_source_file(name)}"
                 for name, info in functions.items() if isinstance(info, dict) and "build" not in info)
    owned.update("include/" + file for file in headers.values() if isinstance(file, str))
    return {name: text for name, text in previous.items() if name in owned}


def owned_digest(files: dict[str, str]) -> str:
    """Content receipt for an app-written backup; never shared in the manifest."""
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode('utf-8')).hexdigest()


def _function_rows(net, project_id: int, *, sources: bool, names: list[str] | None = None) -> list:
    """Render metadata and, when requested, only the C that will become a progress file."""
    store = net.project_store(project_id)
    # Packed sources are nonempty hash blobs; only large text is packed. Presence
    # checks must use physical rows so they don't inflate either source again.
    matched = "r.status='matched' AND r.matched_source IS NOT NULL AND r.matched_source != ''"
    columns = ("r.name, r.unit, r.vram, r.size, r.status, r.matched_agent_id, r.best_score, "
               "r.best_agent_id, r.readable, r.meta, "
               "CASE WHEN r.matched_source IS NOT NULL AND r.matched_source != '' THEN 1 ELSE 0 END AS has_matched, "
               "CASE WHEN r.best_source IS NOT NULL AND r.best_source != '' THEN 1 ELSE 0 END AS has_best")
    selected = "" if names is None else " AND r.name IN (SELECT value FROM json_each(?))"
    params = (project_id,) if names is None else (project_id, json.dumps(names))
    if not sources:
        # sqlite3 releases/reacquires the GIL while stepping each returned row.
        # CPU-heavy background Python work can turn thousands of cheap metadata
        # rows into seconds of fetch waits. Transport bounded JSON pages in one
        # snapshot; source payloads still use the checksum-validated detail path.
        fields = ('name','unit','vram','size','status','matched_agent_id','best_score',
                  'best_agent_id','readable','meta','has_matched','has_best')
        pairs = ','.join(f"'{field}',{field}" for field in fields)
        batches = store.all(f"""WITH numbered AS (
            SELECT {columns},row_number() OVER (ORDER BY r.vram) AS ordinal
            FROM main.functions r WHERE r.project_id=?{selected})
            SELECT json_group_array(json_object({pairs})) AS batch FROM numbered
            GROUP BY (ordinal-1)/128 ORDER BY min(ordinal)""", *params)
        rows = []
        while batches:
            rows.extend(json.loads(batches.pop()['batch']))
        # Aggregate input order is not a SQL guarantee; retain ORDER BY vram,
        # including SQLite's NULL-first ordering, after expanding the pages.
        rows.sort(key=lambda row: (row['vram'] is not None, row['vram']))
        return rows
    # Keep source selection and compressed payloads in one snapshot. Expanding C
    # in SQLite invokes Python once per row; under background CPU work those GIL
    # handoffs can hold the progress project lock for seconds. Decode distinct
    # selected payloads outside SQLite, never transporting unused source bodies.
    import sqlite3
    import zlib

    from .. import payload_storage
    batches = store.all(f"""WITH selected AS MATERIALIZED (
        SELECT {columns},r.id,
        CASE WHEN {matched} THEN r.matched_source
             WHEN r.best_score IS NOT NULL THEN r.best_source END AS source
        FROM main.functions r WHERE r.project_id=?{selected}),
        refs AS (SELECT DISTINCT lower(hex(source)) AS hash FROM selected WHERE typeof(source)='blob'),
        packets AS (
        SELECT id AS position,'' AS hash,json_object(
            'kind','function','id',id,'name',name,'unit',unit,'vram',vram,'size',size,'status',status,
            'matched_agent_id',matched_agent_id,'best_score',best_score,'best_agent_id',best_agent_id,
            'readable',readable,'meta',meta,'has_matched',has_matched,'has_best',has_best,
            'source',CASE WHEN typeof(source)='blob' THEN lower(hex(source)) ELSE source END,
            'source_ref',typeof(source)='blob') AS record FROM selected
        UNION ALL SELECT NULL,r.hash,json_object('kind','payload','hash',r.hash,
            'payload',CASE WHEN p.hash IS NOT NULL THEN hex(p.payload) END)
        FROM refs r LEFT JOIN main.text_payloads p ON p.hash=r.hash),
        numbered AS (SELECT record,row_number() OVER (ORDER BY position,hash) AS ordinal FROM packets)
        SELECT json_group_array(json(record)) AS batch FROM numbered
        GROUP BY (ordinal-1)/128 ORDER BY min(ordinal)""", *params)
    decoded, rows = {}, []
    while batches:
        for row in json.loads(batches.pop()['batch']):
            if row.pop('kind') == 'payload':
                blob = bytes.fromhex(row['payload']) if row['payload'] is not None else None
                try:
                    decoded[row['hash']] = payload_storage.unpack(row['hash'], blob)
                except (ValueError, UnicodeError, zlib.error) as error:
                    # Retain the detail view's failure contract for damaged storage.
                    raise sqlite3.OperationalError('user-defined function raised exception') from error
            else:
                rows.append(row)
    rows.sort(key=lambda row: (row['vram'] is not None, row['vram'], row['id']))
    for row in rows:
        row.pop('id')
        source = row.pop('source')
        if row.pop('source_ref'):
            source = decoded[source]
        chosen_match = row['status'] == 'matched' and row['has_matched']
        row['matched_source'] = source if chosen_match else None
        row['best_source'] = None if chosen_match else source
    return rows


def _knowledge_store(net, project):
    # Base Network users (including room recovery) do not own the GUI engine's
    # Knowledge service, but portable progress still needs its project schema.
    from .knowledge import service
    return service(net)._store(project)


# Every manifest render reads all of a project's notes (28,000 notes, 12 MB on a big game: the largest part of its
# manifest and the slowest read of a render), though they rarely change between two publishes. Keep the last rows of
# a few projects, valid while the notes' own revision (`read_progress_notes`, a Store read-revision trigger installed
# on first use) and the function-name revision (`read_naming`: a note shows its function's name) are unchanged.
NOTE_CACHE_PROJECTS = 4
NOTE_COLUMNS = "project_id,function_id,agent_id,text,created_at,score_before,score_after,handoff_inputs"
_note_cache: dict = {}
_note_lock = threading.Lock()


def _notes_revision(store, pid):
    """What the project's note rows depend on, read before the rows (so a write in between is seen next time), or
    None when it can't be known yet: the triggers aren't installed and the writer isn't free to install them."""
    from ..store import in_transaction
    trigger = store.one("SELECT sql FROM sqlite_master WHERE type='trigger' AND name='read_progress_notes_notes_update'")
    if trigger is None or 'handoff_inputs' not in trigger['sql']:
        if in_transaction():
            return None
        with store.try_tx() as db:
            if db is None:
                return None
            db.execute("DROP TRIGGER IF EXISTS read_progress_notes_notes_update")
            store._track_reads("notes", "progress_notes", NOTE_COLUMNS)
    # The count and newest ID guard against a database replaced underneath (its counters start again).
    shape = store.one("SELECT count(*) AS n,max(id) AS newest FROM notes WHERE project_id=?", pid)
    return (store.read_version("progress_notes", pid), store.read_version("naming", pid), shape["n"], shape["newest"])


def _note_rows(store, pid):
    """A project's notes for its manifest: the cached rows while nothing they show changed (read-only to callers)."""
    import sqlite3
    try:
        revision = _notes_revision(store, pid)
    except (AttributeError, sqlite3.Error):  # a store without read revisions (a bare test double): no cache
        revision = None
    key = (id(store), str(getattr(store, "path", "")), pid)
    if revision is not None:
        with _note_lock:
            cached = _note_cache.get(key)
            if cached is not None and cached[0] == revision:
                return cached[1]
    rows = _read_note_rows(store, pid)
    if revision is not None:
        with _note_lock:
            _note_cache.pop(key, None)
            _note_cache[key] = (revision, rows)
            while len(_note_cache) > NOTE_CACHE_PROJECTS:
                _note_cache.pop(next(iter(_note_cache)))
    return rows


def _read_note_rows(store, pid):
    """Transport note metadata in bounded pages without per-row SQLite/GIL handoffs."""
    batches = store.all("""WITH numbered AS (
        SELECT n.id,n.text,n.created_at,n.score_before,n.score_after,n.handoff_inputs,n.agent_id,f.name AS fn,
               row_number() OVER (ORDER BY n.id) AS ordinal
        FROM notes n LEFT JOIN functions f ON f.id=n.function_id WHERE n.project_id=?)
        SELECT json_group_array(json_object(
            'id',id,'text',text,'created_at',CASE WHEN typeof(created_at)='real'
                THEN printf('%!.17g',created_at) ELSE created_at END,
            'real_time',typeof(created_at)='real','score_before',score_before,
            'score_after',score_after,'handoff_inputs',handoff_inputs,'agent_id',agent_id,'fn',fn)) AS batch
        FROM numbered GROUP BY (ordinal-1)/128 ORDER BY min(ordinal)""", pid)
    rows = []
    while batches:
        rows.extend(json.loads(batches.pop()['batch']))
    # Aggregate input ordering is not guaranteed. Keep the original note ID order,
    # and preserve the full double timestamp (SQLite JSON otherwise rounds it).
    rows.sort(key=lambda row: row['id'])
    for row in rows:
        row.pop('id')
        if row.pop('real_time'):
            row['created_at'] = float(row['created_at'])
    return rows


def source_folders(store, pid) -> dict[str, str]:
    """The folders functions were filed in for the export (app/source_folders.py), by function name."""
    return {r["name"]: r["source_folder"] for r in store.all(
        "SELECT name, source_folder FROM functions WHERE project_id=? AND source_folder IS NOT NULL ORDER BY name", pid)}


def _manifest_from_rows(net, proj, cfg: dict, rows, folder: Path) -> tuple[dict, dict, set[str]]:
    """The progress manifest and its function index from function rows (with or without their source text)."""
    store = _knowledge_store(net, proj['id'])
    pid = proj["id"]
    note_rows = _note_rows(store, pid)
    agent_ids = sorted({r[k] for r in rows for k in ('matched_agent_id', 'best_agent_id') if r[k] is not None}
                       | {r['agent_id'] for r in note_rows if r['agent_id'] is not None})
    # Identities remain shared; project notes and functions need not join a copy
    # of the agent registry inside each operational database.
    names = {r["id"]: r["name"] for r in metadata_rows(net.store, ("id", "name"),
        "SELECT id,name FROM agents WHERE id IN (SELECT value FROM json_each(?))", json.dumps(agent_ids))}
    functions = {}
    # a full repository's build already holds these matches: the save lists them, and keeps no copy (build_copies.py)
    from . import build_copies
    held = build_copies.in_build(net, pid, build_copies.root_of(folder))
    for r in rows:
        if r["status"] == "matched" and r["has_matched"]:
            functions[r["name"]] = {"vram": r["vram"], "matched_by": names.get(r["matched_agent_id"], ""),
                                    "readable": bool(r["readable"])}
            if r["name"] in held:
                functions[r["name"]]["build"] = held[r["name"]]
        elif r["has_best"] and r["best_score"] is not None:
            functions[r["name"]] = {"vram": r["vram"], "best_score": r["best_score"],
                                    "best_by": names.get(r["best_agent_id"], "")}
    units = {""} | net._unit_contexts(pid)
    notes = [{"function": r["fn"], "text": r["text"], "by": names.get(r['agent_id'], ''),
              "created_at": r["created_at"], "score_before": r["score_before"],
              "score_after": r["score_after"], **({"handoff_inputs": r["handoff_inputs"]} if r["handoff_inputs"] else {})}
             for r in note_rows]
    knowledge = [r["text"] for r in store.all("SELECT text FROM knowledge WHERE project_id=? AND status='accepted' "
                                                  "ORDER BY id", pid)]
    from .knowledge import saved_evidence
    knowledge_evidence = saved_evidence(net, store, pid)
    manifest = {
        "format": FORMAT, "saved_at": time.time(), "revision": _next_revision(net, proj, folder),
        "title": proj["name"], "platform": cfg.get("platform"),
        "game": {"sha1": cfg.get("rom", {}).get("sha1"), "file": cfg.get("rom", {}).get("file")},
        "compiler": cfg.get("compiler"), "compiler_ranges": cfg.get("compiler_ranges") or [],
        "function_compilers": cfg.get('function_compilers') or {},
        "instructions": cfg.get("instructions") or "", "knowledge": knowledge,
        **({"knowledge_evidence": knowledge_evidence} if knowledge_evidence else {}),
        "claim_order": cfg.get("claim_order") or "",
        "priority": cfg.get("priority") or [],
        "auto_compiler": cfg.get("auto_compiler"),
        "released": cfg.get("released"),
        "knowledge_auto": bool(cfg.get("knowledge_auto")),
        "project_folder": bool(cfg.get("project_layout")),  # set up again by Open a saved project (restore)
        "headers": {u: _header_file(u) for u in sorted(units)},
        "functions": functions,
        # only parts with a header of their own: one without is compiled with the shared header (_effective_unit), and
        # naming it sent the port's build looking for a header the save never wrote
        "function_headers": {r["name"]: r["unit"] for r in rows if r["unit"].startswith(PRIVATE_HEADERS) and r["unit"] in units},
        "layout": [{"name": r["name"], "vram": r["vram"], "size": r["size"],
                    "status": "asm" if r["status"] == "asm" else "open",
                    # archived (padding, a piece joined to its function): it keeps its place in the image, but the
                    # README counts and maps leave it out, as the database's counts (IN_BUILD) and ByteMatch do
                    **({"gone": True} if _gone(r) else {})} for r in rows if (r["size"] or 0) > 0],  # (no size recorded: not part of the layout)
        "symbols": net.layout_symbols(pid),
        # the C types given to data (Globals tab), by address: an untouched D_ name is not in `symbols`
        "global_types": [{"address": r["address"], "type": r["c_type"], "source": r["type_source"] or ""}
                         for r in store.all("SELECT address, c_type, type_source FROM symbols WHERE project_id=? "
                                            "AND c_type IS NOT NULL AND kind<>'func' GROUP BY address ORDER BY address", pid)],
        **({"global_descriptions": [
            {"address": r["address"], "description": r["description"] or "", "polished": bool(r["polished"])}
            for r in store.all("SELECT address, description, polished FROM symbols WHERE project_id=? "
                               "AND (description IS NOT NULL OR polished=1) AND kind<>'func' "
                               "GROUP BY address ORDER BY address", pid)]}
           if store.one("SELECT 1 FROM symbols WHERE project_id=? AND (description IS NOT NULL OR polished=1) "
                        "AND kind<>'func' LIMIT 1", pid) else {}),
        # the folders functions were filed in for the export (app/source_folders.py), by name
        **({"source_folders": folders} if (folders := source_folders(net.project_store(pid), pid)) else {}),
        "notes": notes,
        # what's set aside and why: agents' verdicts that no C makes it, the user's, a boundary report's leftover
        # (the import sets aside again what it finds by itself)
        "set_aside": [{"name": r["name"], "vram": r["vram"],
                       **{k: v for k, v in json.loads(r["meta"] or "{}").items() if k in SET_ASIDE_META}}
                      for r in rows if r["status"] == "asm"],
    }
    from ..match_bundle import portable
    if bundle := portable(net, pid):
        manifest['verification'] = bundle
    from .recovered_saves import records as recovered_records
    if recovered := recovered_records(net, pid, rows):
        manifest['recovered'] = recovered
    return manifest, functions, units


def _gone(row) -> bool:
    """Whether a function row is archived (its meta's `gone`, the store's gone_mark)."""
    meta = row["meta"]
    if isinstance(meta, dict):
        return bool(meta.get("gone"))
    if not meta or "gone" not in meta:
        return False
    try:
        return bool(json.loads(meta).get("gone"))
    except (TypeError, ValueError, AttributeError):  # (unreadable meta: not archived)
        return False


def _readme_key(manifest: dict) -> tuple:
    """What the README's counts and the progress map show; unchanged means no need to rebuild either."""
    states = []
    functions = manifest.get("functions") or {}
    for entry in manifest.get("layout") or []:
        name = entry.get("name")
        if entry.get("gone"):
            continue  # (save_readme.update counts only IN_BUILD functions; a different count rewrote the README)
        info = functions.get(name) or {}
        if entry.get("status") == "asm":
            state = "aside"
        elif "matched_by" in info:
            state = "matched"
        elif info.get("best_score") is not None:
            state = "attempt"
        else:
            state = "open"
        states.append((name, state))
    compiler = (manifest.get("compiler") or {})
    compiler_name = compiler.get("toolchain") if isinstance(compiler, dict) else str(compiler)
    return (manifest.get("title"), manifest.get("platform"), compiler_name or "not recorded", tuple(states))


def _write_readme(net, proj, folder: Path, manifest: dict, functions: dict) -> None:
    """Refresh the progress card and counts. Only the files whose text or map changed are written."""
    matched = sum(1 for f in functions.values() if "matched_by" in f)
    cfg = net.cfg(proj)
    compiler = cfg.get("compiler") or {}
    compiler_name = compiler.get("toolchain") if isinstance(compiler, dict) else str(compiler)
    compiler_name = compiler_name or "not recorded"
    details = (f"- **Game:** {proj['name']}\n- **Platform:** {cfg.get('platform') or 'not recorded'}\n"
               f"- **Compiler:** {compiler_name}")
    readme = f"""# {proj['name']}: decompdecomp progress

This is a saved decompilation project created with {DECOMPDECOMP}.
AI agents were used during the decompilation; their C attempts were kept only when decompdecomp's byte-for-byte
judge accepted them as matches.

{START_YOUR_OWN}

## Project details

{save_readme.block('details', details)}
- **Progress:** {matched} matching function(s), {len(functions) - matched} best attempt(s)

## What's in this folder

This folder is the whole of the work, and the only part of the project to share or keep in git. It holds no game
data: everything else in the project's folder was made from the game (the ROM, `asm/`, `assets/`, the build files)
and stays on your computer.

```
src/<function>.c      each matched function's C, byte for byte
best/<function>.c     the closest attempt so far at each function that doesn't match yet
include/common.h      the shared header every function is compiled with (common_<part>.h: a part's own)
{MANIFEST}     the game's fingerprint (its SHA-1, never the game), the compiler and its flags, the
                      functions' layout and names, instructions, which functions helpers take first, what agents
                      learned, who matched what
{NOTES_FILE}            the agents' notes on each function
{VERIFICATION_FILE}     how each match was verified: its compiler, its inputs' checksums and their text
README.md             this file
```

## Continue on another computer

Open decompdecomp, choose **New project → Open a saved project**, then pick this folder (or paste its git
repository's address) and your own copy of the game. decompdecomp checks it's the same game and judges every saved
function again: a match counts because it matches, not because a file says so.

## Collaborate

This folder is the source of truth. Edit its C, headers, names, notes or settings and pull or merge contributions
here. decompdecomp picks up changes automatically and judges changed code again. Deleting a matched source reopens
its function. A missing draft file is restored from the last scored C. Keep git conflict markers out of these
files; unresolved conflicts pause synchronization.
"""
    folder.mkdir(parents=True, exist_ok=True)
    save_readme.update(net, proj, folder, readme, len(functions) - matched, details)


def _source_files(rows, functions=None) -> dict[str, str]:
    """Each row's progress file: its match's C, else its best attempt's; none for a match the full repository's build
    already holds (`build` in the manifest's `functions`: build_copies.py)."""
    files = {}
    for r in rows:
        if r["status"] == "matched" and r["has_matched"] and "build" in ((functions or {}).get(r["name"]) or {}):
            continue
        if r["status"] == "matched" and r["has_matched"]:
            files[f"src/{_source_file(r['name'])}"] = _source_text(r["matched_source"])
        elif r["has_best"] and r["best_score"] is not None:
            files[f"best/{_source_file(r['name'])}"] = _source_text(r["best_source"])
    return files


@phase('progress_render')
def _render(net, slug: str, folder: Path | None = None, *, chosen: bool | None = None,
            readme_key: tuple | None = None, write_readme: bool = True) -> tuple[dict[str, str], dict]:
    proj = net._project(slug)
    cfg = net.cfg(proj)
    readme_folder = folder or default_folder(net, slug)
    if chosen is None:
        chosen = bool(cfg.get("progress_folder"))
    _check_progress_folder(readme_folder, chosen=chosen)
    pid = proj["id"]
    rows = _function_rows(net, pid, sources=True)
    manifest, functions, units = _manifest_from_rows(net, proj, cfg, rows, readme_folder)
    files = _source_files(rows, functions)
    contexts = net._contexts(pid, units)
    for unit in sorted(units):
        files["include/" + _header_file(unit)] = (contexts[unit] or {"header": ""})["header"]
    files[MANIFEST] = manifest_text(manifest)
    if write_readme and (readme_key is None or _readme_key(manifest) != readme_key):
        _write_readme(net, proj, readme_folder, manifest, functions)
    matched = sum(1 for f in functions.values() if "matched_by" in f)
    return files, {"matched": matched, "best": len(functions) - matched}


@phase('progress_render')
def _render_partial(net, proj, folder: Path, names: list[str], *, headers: bool = False,
                    readme_key: tuple | None = None, write_readme: bool = True) -> tuple[dict[str, str], dict]:
    """Render the manifest and only the named functions' files (plus every header when one changed).

    A match, a rename or a header edit touches a handful of files; rebuilding the other 17,999 sources' text is what
    made one database change take seconds on a big game. The manifest is always rebuilt, because it carries the
    revision, the layout and who matched what."""
    cfg = net.cfg(proj)
    pid = proj["id"]
    rows = _function_rows(net, pid, sources=False)
    manifest, functions, units = _manifest_from_rows(net, proj, cfg, rows, folder)
    files = {MANIFEST: manifest_text(manifest)}
    if headers:
        contexts = net._contexts(pid, units)
        for unit in sorted(units):
            files["include/" + _header_file(unit)] = (contexts[unit] or {"header": ""})["header"]
    if names:
        for start in range(0, len(names), 400):
            chunk = names[start:start + 400]
            selected = _function_rows(net, pid, sources=True, names=chunk)
            files.update(_source_files(selected, functions))
    if write_readme and (readme_key is None or _readme_key(manifest) != readme_key):
        _write_readme(net, proj, folder, manifest, functions)
    matched = sum(1 for f in functions.values() if "matched_by" in f)
    return files, {"matched": matched, "best": len(functions) - matched}


def _save_best(net, proj, folder: Path) -> dict:
    """A project-mode game's save: each open function's closest attempt as best/<function>.c, with how close it is,
    who wrote it and its source file in a comment at its top. Its matched C is in the project's own files."""
    store = net.project_store(proj['id'])
    rows = store.all("SELECT name, unit, n_insns, best_source, best_score, best_agent_id, meta FROM functions WHERE "
                         "project_id=? AND status='open' AND best_source IS NOT NULL AND best_score IS NOT NULL "
                         "ORDER BY unit, name", proj["id"])
    agent_ids = sorted({r['best_agent_id'] for r in rows if r['best_agent_id'] is not None})
    names = {r['id']: r['name'] for r in metadata_rows(net.store, ("id", "name"),
        "SELECT id,name FROM agents WHERE id IN (SELECT value FROM json_each(?))", json.dumps(agent_ids))}
    folder.mkdir(parents=True, exist_ok=True)
    files = {}
    for r in rows:
        pct = 100 * (1 - r["best_score"] / max(1, (r["n_insns"] or 1) * 100))
        source = json.loads(r["meta"] or "{}").get("source") or r["unit"]
        files[f"best/{_source_file(r['name'])}"] = (
            f"/* {r['name']}: the closest attempt so far, {percent_text(pct)} match, by "
            f"{names.get(r['best_agent_id'], '?')}; it belongs in {source} */\n\n" + r["best_source"].strip() + "\n")
    readme = f"""# {proj['name']}: the closest attempts so far

Saved by {DECOMPDECOMP}. Each file in `best/` is the closest C an agent wrote
for a function of the game that doesn't match byte for byte yet: its comment says how close,
who wrote it and which source file it belongs in. They compile, but they're not the original's code.

{START_YOUR_OWN}

The matched functions aren't here: they're in the project's own source files (and its git history), where every
match was judged byte for byte. No game data is in this folder.
"""
    save_readme.update(net, proj, folder, readme, len(rows))
    best_dir = folder / "best"
    if best_dir.is_symlink():
        raise NetworkError("Progress paths cannot use symbolic links. Replace the link and try again.")
    prior = {}
    for path in best_dir.glob("*.c"):
        if path.is_symlink() or not path.is_file():
            raise NetworkError("Progress files must be regular files. Replace the conflicting path and try again.")
        prior[path.relative_to(folder).as_posix()] = path.read_text(encoding="utf-8")
    if not _publish(folder, files, prior):
        raise NetworkError("The save folder changed while it was being written. Save again after the change finishes.")
    return {"folder": str(folder), "matched": 0, "best": len(rows)}


def fetch(source: str, into: Path, log=print) -> Path:
    """A saved project from a folder, or cloned from a git repository's address into `into`."""
    path = Path(source).expanduser()
    if path.is_dir():
        return path
    if not source.startswith(("https://", "git@", "ssh://")):
        raise NetworkError(f"no folder at {source}, and it isn't a git repository's address")
    git = shutil.which("git")
    if not git:
        raise NetworkError("restoring from a git repository needs git: install it, or clone it yourself and pick the folder")
    log(f"cloning {source}")
    started = time.monotonic()
    proc = subprocess.Popen([git, "clone", "--depth", "1", source, str(into)], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)
    check_cancel = getattr(log, "check_cancel", lambda: None)
    try:
        while True:
            check_cancel()
            try:
                stdout, stderr = proc.communicate(timeout=0.2)
                break
            except subprocess.TimeoutExpired:
                if time.monotonic() - started > GIT_TIMEOUT:
                    proc.kill()
                    proc.communicate()
                    raise NetworkError("git clone took too long; check the repository address and try again")
    except BaseException:
        stop_process_tree(proc)
        raise
    res = subprocess.CompletedProcess(proc.args, proc.returncode, stdout, stderr)
    if res.returncode != 0:
        raise NetworkError(f"git couldn't clone it: {(res.stderr or res.stdout).strip()[-300:]}")
    return into


def find_local_game(net, source, folder, manifest, log):
    """Check nearby originals and known local imports, never download or trust a filename."""
    expected = (manifest.get('game') or {}).get('sha1')
    if not expected:raise NetworkError('This save has no game fingerprint. Choose your own game file explicitly.')
    candidates = []
    for row in net.project_rows():
        cfg = json.loads(row['config'])
        rom = cfg.get('rom') or {}
        if rom.get('sha1') == expected:
            for key in ('file', 'program'):
                if rom.get(key):candidates.append(Path(row['root'])/rom[key])
    # Only local saves may discover adjacent originals. A cloned remote save never
    # authorizes looking around the temporary clone's parent directory.
    if Path(source).expanduser().is_dir():
        locations = [Path(source).expanduser(), folder]
        if folder.name == SAVE_FOLDER:locations.append(folder.parent)
        locations = list(dict.fromkeys(locations))
        locations += [base/sub for base in locations for sub in ('orig', 'rom', 'baserom')]
        filename = Path(str((manifest.get('game') or {}).get('file') or '')).name
        for base in locations:
            if filename:candidates.append(base/filename)
            if not base.is_dir():continue
            # Bound directory reads; no recursive walk of checkouts or the user's disk.
            candidates.extend(path for path in itertools.islice(base.iterdir(), 100) if path.is_file())
    checked = set()
    for candidate in candidates:
        getattr(log, 'check_cancel', lambda: None)()
        candidate = candidate.resolve()
        if candidate in checked or not candidate.is_file():continue
        checked.add(candidate)
        log('Checking local game candidate: '+str(candidate))
        try:
            picked = consoles.identify(candidate).read_game(candidate, candidate.name)
            if picked.info['sha1'] == expected:
                log('Using matching local game: '+str(candidate))
                return candidate
        except (OSError, ValueError, KeyError):
            continue
    raise NetworkError('No matching local game was found. Choose your copy of the game and open the saved project again.')


def _install_compilers(manifest: dict, log) -> None:
    """Install the free compilers a save's code is judged with. The main one is required, and one that can't be
    installed here (proprietary, or no build for this computer) says so now; those of ranges and single functions are
    installed when they can be."""
    def named(profile):
        tid = profile.get("toolchain") if isinstance(profile, dict) else None
        return tid if isinstance(tid, str) and toolchains.known(tid) else None

    main = named(manifest.get("compiler"))
    others = {named(p) for p in [*(manifest.get("compiler_ranges") or []),
                                 *(manifest.get("function_compilers") or {}).values()]}
    for tid in [main, *sorted(t for t in others - {main, None})]:
        if tid is None or toolchains.installed(tid) is not None:
            continue
        log(f"installing {toolchains.get(tid).name}: the saved code is judged with it")
        try:
            toolchains.ensure(tid, log=log)
        except Exception as error:  # a download, a checksum, no build for this computer
            if tid == main:
                raise NetworkError(f"Install {toolchains.get(tid).name} ({tid}) in Setup, then open the saved project "
                                   f"again: {error}") from error
            log(f"{tid} couldn't be installed ({error}); functions that need it are checked once it is")


def restore(net, source: str, game: Path | None = None, log=print) -> dict:
    """Rebuild a project from a save (a folder or a git repository) and the user's own copy of the game: import it
    (or find it already imported), check it's the same game, then put back the layout, names, headers, settings and
    notes, and judge every saved function again. Returns the project and what came back. A project saved as a
    project folder (rom/project_layout.py) is set up as one again, from the work just restored; if that fails the
    restore still stands, and the log says how to retry."""
    result = _restore(net, source, game, log)
    if result.pop("project_folder", False) and not net.cfg(net._project(result["slug"])).get("project_layout"):
        from ..rom.export import ExportError
        try:
            result["project_layout"] = net.setup_project_layout(result["slug"], log=log)
        except (NetworkError, ExportError, OSError) as error:
            log(f"The project is restored, but its project folder couldn't be set up again: {error} "
                "Set it up from the project page's Export panel.")
    return result


def _restore(net, source: str, game: Path | None, log) -> dict:
    from .progress import _manifest, _read

    log("checking the saved project and your game copy")
    with tempfile.TemporaryDirectory(prefix="decomp-restore-") as tmp:
        folder = fetch(source, Path(tmp) / "save", log)
        checkout = folder
        from ..forks.project import ForkProject
        # (read only: the folder can be another home's, which a restore never writes; #6538)
        if not (folder / MANIFEST).exists() and (saved := ForkProject(folder, create_state=False).progress_save()):
            folder = saved[0]
        if not (folder / MANIFEST).exists():
            # #6538: a GameCube, Wii, PC or DS game's folder (or its progress folder) has no manifest, its matches
            # being in its own source files: opened as a copy of the project, from this or an older edition's home
            from . import older_projects
            if (root := older_projects.project_root(folder)) is not None:
                return older_projects.open_project(net, root, game, log)
        try:
            manifest = read_manifest(folder)
        except (OSError, ValueError):
            raise NetworkError(
                f"{folder} isn't a decompdecomp save: it has no {MANIFEST}. Choose the folder that holds {MANIFEST} "
                f"(a ROM game's project folder or its {SAVE_FOLDER} folder), or, for a GameCube, Wii, PC or DS game, "
                "its project folder (the one with .decomp.wtf.json, in the home that worked on it, such as "
                "~/Decomp/<game>). A public decomp's own checkout is added with New project, Fork, instead.") from None
        if manifest.get("format") not in FORMATS:
            raise NetworkError("this save was written by another version of decompdecomp: update it, then try again")
        if game is None:
            game = find_local_game(net, source, folder, manifest, log)
        data = Path(game).expanduser()
        getattr(log, "check_cancel", lambda: None)()
        game_sha1 = consoles.identify(data).read_game(data, data.name).info["sha1"]
        if game_sha1 != manifest["game"]["sha1"]:
            raise NetworkError(f"that's not the same game: this save is for {manifest['title']} "
                               f"({manifest['game'].get('file') or 'its original file'}); pick your copy of that one")
        files = _read(folder)
        manifest = _manifest(files, {"rom": {"sha1": game_sha1}})
        from .older_projects import other_home
        foreign = Path(source).expanduser().is_dir() and other_home(folder, net) is not None
        if foreign:
            log(f"{folder} belongs to another decompdecomp home: copying its save here, leaving that folder as it is")
        if any(name.startswith(("src/", "best/")) for name in files):
            _install_compilers(manifest, log)  # before the import: it can take half an hour, and a failure discards it
        log("importing and splitting your game copy")
        existing = list(net.project_rows())
        source_folder = folder if Path(source).expanduser().is_dir() else Path(source).expanduser()
        same_game = []
        for row in existing:
            cfg = json.loads(row["config"])
            if cfg.get("rom", {}).get("sha1") != game_sha1:
                continue
            linked = Path(cfg.get("progress_folder") or Path(row["root"]) / SAVE_FOLDER)
            same_game.append((row, linked))
        same_linked_save = (len(same_game) == 1 and source_folder.is_dir()
                            and source_folder.resolve() == same_game[0][1].resolve())
        if same_game and not same_linked_save:
            raise NetworkError("This game is already open in this decompdecomp. Open its project to keep working, or restore on another computer.")
        progress = getattr(net, "progress", None)
        existing_slug = same_game[0][0]["slug"] if same_linked_save else None
        import_lock = progress._project_lock(existing_slug) if progress is not None and existing_slug else nullcontext()
        with compiler.cancellable(getattr(log, "check_cancel", lambda: None)), import_lock:
            if progress is not None:
                progress.local.busy = True  # import hooks must not synchronize before the save folder is bound
            try:
                slug = net.import_rom(data, confirmed=True, name=data.name, log=log)
            finally:
                if progress is not None:
                    progress.local.busy = False
            getattr(log, "check_cancel", lambda: None)()
            imported = slug not in {row["slug"] for row in existing}
            try:
                if progress is None:
                    raise RuntimeError("restoring a saved project requires progress synchronization")
                # Recreate later discoveries before the save is bound or synchronized. Otherwise a restore can
                # silently lose their layout and subsequently treat saved source as a removed function.
                from .recovered_saves import ensure as ensure_recovered
                progress.local.busy = True
                try:
                    ensure_recovered(net, slug, manifest, log)
                finally:
                    progress.local.busy = False
                # Import may create a new project; from here on, sync and rebind take the same lock.
                with progress._project_lock(slug):
                    progress.results.pop(slug, None)
                    progress.local.busy = True
                    try:
                        # Keep a local checkout in place; keep a clone (including .git) after the temporary directory ends.
                        # A folder in another decompdecomp home (an older edition's ~/Decomp, #6538) is copied like a
                        # clone: that home owns it, may still be running, and must never be written from here.
                        if Path(source).expanduser().is_dir() and not foreign:
                            live = folder.resolve()
                        else:
                            project_root = Path(net.project_store(slug).one("SELECT root FROM projects WHERE slug=?", slug)["root"])
                            live = project_root / SAVE_FOLDER
                            if (live / ".git").exists():
                                raise NetworkError("This project already has a progress checkout. Pull changes there, or open that local folder.")
                            _publish(live, {}, _read(live))
                            if folder != checkout and not foreign:
                                # Retain the complete source checkout and Git history when
                                # the portable manifest is nested inside a rebuildable repository.
                                destination = project_root / "source"
                                if destination.exists():
                                    raise NetworkError("The source checkout destination already exists. Open it locally instead.")
                                shutil.copytree(checkout, destination)
                                live = destination / folder.relative_to(checkout)
                            else:
                                shutil.copytree(folder, live, dirs_exist_ok=True)
                        if build_checkout(live):
                            net._update_cfg(slug, lambda cfg: cfg.update(repository_sync_folder=str(build_checkout(live))))
                        net._update_cfg(slug, lambda cfg: cfg.__setitem__("progress_folder", str(live)))
                        project_id = net.project_store(slug).one("SELECT id FROM projects WHERE slug=?", slug)["id"]
                        if not same_linked_save:
                            with net.project_store(slug).tx() as db:
                                db.execute("DELETE FROM progress_state WHERE project_id=?", (project_id,))
                                from .progress import MANIFEST_SCHEMA
                                db.execute(MANIFEST_SCHEMA)
                                db.execute("DELETE FROM progress_manifests WHERE project_id=?", (project_id,))
                            progress.baselines.pop(project_id, None)
                        progress.disk.pop(slug, None)
                        progress.projected.pop(slug, None)
                        progress.signatures.pop(slug, None)
                        progress.checked.pop(slug, None)
                        progress.sync_changes.pop(slug, None)
                    finally:
                        progress.local.busy = False
                    if not same_linked_save:
                        progress.adopting.add(slug)
                    try:
                        progress.sync(slug, force=True, logger=log)
                    finally:
                        progress.adopting.discard(slug)
                    result = progress.results.pop(slug, None) or _restore_counts(net, slug)
                    from .data_saves import restore as restore_data  # the data's C, judged again
                    data_result = restore_data(net, slug, live, log)
                    from .playthrough_saves import restore as restore_playthroughs
                    pt_result = restore_playthroughs(net, slug, live, log)
                    return (
                        result
                        | {"slug": slug, "project_folder": bool(manifest.get("project_folder"))}
                        | ({"data": data_result} if data_result["saved"] else {})
                        | ({"playthroughs": pt_result} if pt_result["saved"] else {})
                    )
            except Exception:
                # #101 review: importing and splitting happened before the save could be applied. A restore that
                # fails (a missing compiler, a cancelled judge) leaves no half-open project, as a failed room join
                # doesn't; a project that was here before stays.
                if imported:
                    _discard_imported(net, slug, progress)
                raise


def _discard_imported(net, slug: str, progress=None) -> None:
    """Remove a project a failed restore imported, without letting its half-applied folder synchronize on the way."""
    store = net.project_store(slug)
    row = store.one("SELECT id,root FROM projects WHERE slug=?", slug)
    if row is None:
        return
    previous = getattr(progress.local, "busy", False) if progress is not None else False
    if progress is not None:
        progress.local.busy = True
    removed = False
    try:
        net.remove_project(slug)
        removed = True
    except Exception:  # cleanup must not replace the error that made the restore fail
        log.exception("could not remove the project a failed restore imported")
    finally:
        if progress is not None:
            progress.local.busy = previous
        if removed:
            shutil.rmtree(Path(row["root"]), ignore_errors=True)


def _restore_counts(net, slug: str) -> dict:
    """Counts for a restore whose linked save already matches the project's known state."""
    store = net.project_store(slug)
    proj = store.one("SELECT id FROM projects WHERE slug=?", slug)
    row=store.one("SELECT COALESCE(SUM(status='matched' AND matched_source IS NOT NULL AND length(matched_source)>0),0) AS matched, "
                  "COALESCE(SUM(status!='matched' AND best_source IS NOT NULL AND best_score IS NOT NULL),0) AS best "
                  "FROM main.functions WHERE project_id=?",proj['id'])
    return {'matched':row['matched'],'best':row['best'],'lost':[]}



def _saved_source(folder: Path, files: dict[str, str] | None, name: str, info=None) -> str | None:
    if files is not None:
        text = files.get(name)
    else:
        path = folder / name
        text = path.read_text(encoding="utf-8") if path.exists() else None
    if text is None and isinstance(info, dict) and isinstance(info.get("build"), str) and "matched_by" in info:
        # a match the full repository's build holds: the save keeps no copy of it (build_copies.py)
        from . import build_copies
        root = build_copies.root_of(folder)
        if root is not None:
            built = build_copies.read(root, info["build"])
            text = None if built is None else _source_text(built)
    return text


def _context_agents(net, store, manifest: dict, check_cancel=lambda: None, *, restore_notes=True) -> dict[str, int]:
    """Resolve shared credits before acquiring the project write transaction."""
    from ..store import in_transaction

    if in_transaction() and not (store is net.store and getattr(store._local, 'in_tx', False)):
        raise NetworkError('Resolve saved-progress authors before starting a database transaction.')
    names = {'restored'}
    if restore_notes:
        names.update(note.get('by') or 'restored' for note in manifest.get('notes') or [])
    from .knowledge import saved_rows
    names.update(row['by'] or 'restored' for _, _, row in saved_rows(manifest))
    agents = {}
    for name in sorted(names):
        check_cancel()
        agents[name] = net.attribution_agent(name).id
    return agents


@phase('progress_import')
def _apply_context(net, slug: str, folder: Path, manifest: dict, log,
                   files: dict[str, str] | None = None, *, restore_notes: bool = True,
                   agents: dict[str, int] | None = None, base: dict | None = None,
                   base_files: dict[str, str] | None = None) -> tuple[dict, dict]:
    """Put back everything a save changes before its C is judged: layout, names, settings, notes, set-aside.

    `base` and `base_files`: what the database itself rendered when the sync planned this import (its manifest, its
    files). A setting or header the manifest leaves as the database had it is the database's, not the folder's: it
    is left as the database has it *now*, so work committed between that render and this transaction survives. Without
    them (a restore), the manifest's settings replace the project's."""
    store = _knowledge_store(net, slug)
    check_cancel = getattr(log, "check_cancel", lambda: None)
    if agents is None:
        agents = _context_agents(net, store, manifest, check_cancel, restore_notes=restore_notes)
    proj = net._project(slug)
    pid = proj["id"]
    log("putting back the function splits and names")
    layout = manifest.get("layout") or []
    symbols = manifest.get("symbols") or []
    known_symbols = {s["name"] for s in symbols}
    symbols = symbols + [{"name": f["name"], "address": f["vram"], "size": f["size"], "kind": "func"}
                         for f in layout if f["name"] not in known_symbols]
    if _layout_matches_db(net, pid, layout):
        log("the saved layout already matches this project")
    else:
        _join_saved_layout(net, proj, layout, log, saved_at=manifest.get('saved_at'))
        net.apply_remote_layout(slug, layout, symbols)
    # Saved data names are compiler/linker inputs too. Room layout mirroring only
    # renames functions; without these globals, valid saved C links at wrong addresses.
    with store.tx() as db:
        for symbol in symbols:
            if symbol.get("kind", "data") == "func":continue
            if db.execute("SELECT 1 FROM functions WHERE project_id=? AND name=?", (pid, symbol["name"])).fetchone():continue
            db.execute("INSERT OR REPLACE INTO symbols(project_id,name,address,size,kind) VALUES(?,?,?,?,?)",
                       (pid, symbol["name"], symbol["address"], symbol.get("size", 0), symbol.get("kind", "data")))
        for item in manifest.get("global_types") or []:
            db.execute("UPDATE symbols SET c_type=?, type_source=? WHERE project_id=? AND address=? AND kind<>'func'",
                       (item["type"], item.get("source") or "agent", pid, item["address"]))
        for name, where in (manifest.get("source_folders") or {}).items():
            db.execute("UPDATE functions SET source_folder=? WHERE project_id=? AND name=?", (where or None, pid, name))
        for item in manifest.get("global_descriptions") or []:
            db.execute("UPDATE symbols SET description=?, polished=? WHERE project_id=? AND address=? AND kind<>'func'",
                       (item.get("description") or None, int(bool(item.get("polished"))), pid, item["address"]))
    net._syms.pop(pid, None)
    _restore_set_aside(store, pid, manifest.get("set_aside") or [])

    def changed(key):
        """Whether the folder changed `key` from what the database had when this import was planned."""
        return base is None or manifest.get(key) != base.get(key)

    def setup(cfg):
        # (#7531: a sync renders the database, waits seconds to minutes for its lane and the writer, and applies its
        # merge here. A bundle approved meanwhile, a match's own function profile and private header, was overwritten
        # with the render's settings: 12 matches of an N64 game lost theirs in one afternoon, and a recheck would
        # have reopened them. Only what the folder changed is applied, against the settings as they are now.)
        if (changed("compiler") and manifest.get("compiler")
                and toolchains.installed(manifest["compiler"].get("toolchain") or "") is not None):
            cfg["compiler"] = manifest["compiler"]
        if changed("compiler_ranges"):
            _set_saved_ranges(cfg)
        if base is None:
            cfg['function_compilers'] = {key: value for key, value in (manifest.get('function_compilers') or {}).items()
                                         if toolchains.known(str(value.get('toolchain') or ''))}
        else:
            # one function's entry at a time: a pull that changed one profile leaves the others as they are now
            old, new = base.get('function_compilers') or {}, manifest.get('function_compilers') or {}
            profiles = dict(cfg.get('function_compilers') or {})
            for key in old.keys() | new.keys():
                if old.get(key) == new.get(key):
                    continue
                if key not in new:
                    profiles.pop(key, None)
                elif toolchains.known(str(new[key].get('toolchain') or '')):
                    profiles[key] = new[key]
            cfg['function_compilers'] = profiles
        if changed("instructions"):
            cfg["instructions"] = manifest.get("instructions") or ""
        if changed("claim_order"):
            order = manifest.get("claim_order") or ""
            cfg["claim_order"] = order if order in CLAIM_ORDERS else ""
        if changed("priority"):
            cfg["priority"] = manifest.get("priority") or []
        if changed("auto_compiler"):
            cfg["auto_compiler"] = manifest.get("auto_compiler")
        if manifest.get("released") and changed("released"):
            cfg["released"] = manifest["released"]
        if changed("knowledge_auto"):
            cfg["knowledge_auto"] = bool(manifest.get("knowledge_auto"))

    def _set_saved_ranges(cfg):
        ranges = manifest.get("compiler_ranges") or []
        # a save can come from a computer whose project used a compiler decompdecomp doesn't have: keeping that range
        # would make every function in it fail to compile with the registry's "unknown toolchain" error (#118)
        kept, gone = [], []
        for r in ranges:
            if toolchains.known(str(r.get("toolchain") or "")):
                kept.append(r)
            else:
                gone.append(r)
        if gone:
            log("left out saved compiler ranges whose compiler decompdecomp doesn't have: " + ", ".join(
                f"0x{int(r.get('start') or 0):X}-0x{int(r.get('end') or 0):X} {r.get('toolchain')}" for r in gone))
        cfg["compiler_ranges"] = kept
    net._update_cfg(slug, setup)
    if manifest.get("title"):
        with store.tx() as db:
            db.execute("UPDATE projects SET name=? WHERE id=?", (manifest["title"], pid))
    with store.tx() as db:
        for unit, file in (manifest.get("headers") or {}).items():
            check_cancel()
            header = _saved_source(folder, files, "include/" + file)
            if base_files is not None and header == base_files.get("include/" + file):
                continue  # the database's own header when the import was planned: a newer one stays
            current = net._context(pid, unit)
            if header is not None and (current is None or header != current["header"]):
                db.execute("INSERT INTO context_versions(project_id,version,header,agent_id,message,created_at,unit) "
                           "VALUES(?,?,?,?,?,?,?)", (pid, net._next_version(db, pid), header, agents['restored'],
                                                     "restored from a save", time.time(), unit))
        # Exact matches may retain a private header while the shared header moves on.
        # Restore that binding before compilation; older saves have no bindings.
        for name, unit in (manifest.get("function_headers") or {}).items():
            check_cancel()
            if base is not None and (base.get("function_headers") or {}).get(name) == unit:
                continue  # the database's binding when the import was planned
            if isinstance(unit, str) and unit.startswith(PRIVATE_HEADERS) and unit in (manifest.get("headers") or {}):
                db.execute("UPDATE functions SET unit=? WHERE project_id=? AND name=?", (unit, pid, name))
        for text in manifest.get("knowledge") or []:
            check_cancel()
            if base is not None and text in (base.get("knowledge") or []):
                continue  # accepted when the import was planned: a decision since is the database's
            exists = db.execute("SELECT id,status FROM knowledge WHERE project_id=? AND text=? "
                                "ORDER BY status='accepted' DESC,id LIMIT 1", (pid, text)).fetchone()
            if not exists:
                db.execute("INSERT INTO knowledge(project_id, text, status, created_at, decided_at) VALUES(?,?,?,?,?)",
                           (pid, text, "accepted", time.time(), time.time()))
            elif exists['status'] != 'accepted':
                db.execute("UPDATE knowledge SET status='accepted',decided_at=? WHERE id=?", (time.time(), exists['id']))
        from .knowledge import restore_evidence
        restore_evidence(db, pid, manifest, agents, check_cancel)
    # Restored notes are historical records, not new agent handoffs. Going through add_note
    # recalculates attempt/session history once per note and can hold the writer for minutes.
    # Resolve the small identity/function sets once; old saves without measurements stay unknown.
    functions = {r["name"]: r["id"] for r in store.all(
        "SELECT id,name FROM functions WHERE project_id=?", pid)}
    from ..agent_notes import valid_inputs

    with store.tx() as db:
        for note in (manifest.get("notes") or []) if restore_notes else []:
            check_cancel()
            name = note.get("function")
            if name and name not in functions:
                continue  # A split may have removed this function.
            author = note.get("by") or "restored"
            before, after = note.get("score_before"), note.get("score_after")
            if not all(type(value) is int and value >= 0 for value in (before, after)):
                before = after = None
            at = note.get("created_at")
            if type(at) not in (int, float):
                at = time.time()
            db.execute("INSERT INTO notes(project_id,function_id,agent_id,text,created_at,score_before,score_after,handoff_inputs) "
                       "VALUES(?,?,?,?,?,?,?,?)", (pid, functions.get(name), agents[author], note["text"],
                                               at, before, after, valid_inputs(note.get('handoff_inputs'))))
    by_name = {r["name"]: r for r in store.all("SELECT name,vram FROM functions WHERE project_id=?", pid)}
    return by_name, manifest.get("functions") or {}


def _saved_name(old_name, info, by_name, by_vram):
    row = by_name.get(old_name)
    if row is not None and row["vram"] == info["vram"]:
        return old_name
    candidates = by_vram.get(info["vram"], [])
    return candidates[0] if len(candidates) == 1 else None



def _file_identity(path: Path) -> tuple:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return (None,)
    return (info.st_mtime_ns, info.st_size, info.st_mode, info.st_ctime_ns, info.st_ino)

def _content_digest(path: Path) -> str | None:
    """A file's bytes, or a folder's entry names (the app's own `.tmp` files left out), as one digest. None: missing."""
    try:
        if path.is_dir() and not path.is_symlink():
            names = sorted(e.name for e in os.scandir(path) if not e.name.endswith(".tmp"))
            return "dir:" + hashlib.sha256("\0".join(names).encode("utf-8", "surrogateescape")).hexdigest()
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except FileNotFoundError:
        return None
    except OSError:
        return "unreadable"


def _remember_contents(folder: Path, keys, guard: dict, contents: dict) -> None:
    """Before a verdict is weighed: the contents of each guarded file still as the guard saw it."""
    for key in keys:
        if key not in contents and _file_identity(folder / key) == guard.get(key, (None,)):
            contents[key] = _content_digest(folder / key)


def _unchanged(folder: Path, key: str, guard: dict, contents: dict) -> bool:
    """Whether a saved file is as it was when the check began.

    Its metadata first (cheap); if that moved, its contents. A sync tool (Dropbox, OneDrive, iCloud) or a second app
    rewriting identical bytes gives the file a new modification time or inode, and a user saw a handful of functions
    fail with "src/... changed during saved verification" every time while nothing in them had changed. The same
    bytes are the same evidence, so the new metadata is adopted; different bytes still stop the verdict."""
    identity = _file_identity(folder / key)
    if identity == guard.get(key, (None,)):
        return True
    if key not in contents or _content_digest(folder / key) != contents[key]:
        return False
    guard[key] = identity
    return True


def _saved_current(store, project_id, name, kind):
    # Already matched entries never use C here. For an open saved source, only the
    # normal judge needs the full function; unchanged drafts compare just best C.
    # CASE keeps unused packed columns out of the checksum/decompression path.
    return store.one("SELECT status,CASE WHEN status IS NOT 'matched' AND ? THEN best_source END AS best_source "
                     "FROM functions WHERE project_id=? AND name=?", kind == 'best', project_id, name)


def _saved_checks(net, proj, folder, files, by_name, by_vram, saved, judge_code, check_cancel, verifying=(), rejudge_best=()):
    """Compile a bounded window ahead; only the caller may judge or change project state."""
    store = net.project_store(proj['id'])
    from .restore_compilation import Pool
    from .restore_compilation import width as compile_width

    pending = deque()
    entries = iter(saved.items())
    width = compile_width() if judge_code else 1
    # Shared background workers can be waiting for this project's lock. Never queue compiles
    # behind those tasks while holding that lock. Compiler._SLOTS still caps subprocesses globally.
    pool = (Pool(width)
            if judge_code else None)
    stopped = threading.Event()

    def compile_one(proj, header, text, fn):
        def check():
            if stopped.is_set():
                raise NetworkError("Saved-progress compilation stopped.")
            check_cancel()
        with compiler.cancellable(check):
            check()
            return net._compile(proj, header, text, fn)

    try:
        while True:
            while len(pending) < width:
                check_cancel()
                entry = next(entries, None)
                if entry is None:
                    break
                old_name, info = entry
                kind = "src" if "matched_by" in info else "best"
                text = _saved_source(folder, files, f"{kind}/{_source_file(old_name)}", info)
                name = _saved_name(old_name, info, by_name, by_vram)
                if name in verifying and text is None:
                    removed_status, previous_source = verifying[name]
                    if not removed_status:
                        text = previous_source
                prepared = None
                if judge_code and name is not None and text is not None:
                    # by_name is a snapshot: a join, split or rename since can have removed the function's row.
                    # Nothing is compiled ahead for it then; the judging loop reads the row again and skips it.
                    current = _saved_current(store, proj["id"], name, kind)
                    if current is not None and (name in verifying or (current["status"] != "matched"
                                             and not (kind == "best" and name not in rejudge_best and _same_saved(current["best_source"], text)))):
                        fn = store.one("SELECT * FROM functions WHERE project_id=? AND name=?", proj["id"], name)
                        fn = dict(fn) if fn is not None else None
                        # A foreground result can arrive between the narrow read and
                        # the full compiler snapshot. Recheck against that fresh row.
                        if fn is not None and (name in verifying or (fn["status"] != "matched"
                                                 and not (kind == "best" and name not in rejudge_best and _same_saved(fn["best_source"], text)))):
                            ctx = net._context(proj["id"], fn["unit"])
                            if ctx is not None:
                                snapshot = net._compile_snapshot(proj, fn, ctx["header"], text)
                                future = pool.submit(compile_one, dict(proj), ctx["header"], text, fn)
                                prepared = (snapshot, future)
                pending.append((old_name, info, kind, text, name, prepared))
            if not pending:
                return
            item = pending.popleft()
            try:
                yield item
            finally:
                if item[-1] is not None:
                    item[-1][1].cancel()
    finally:
        stopped.set()
        for *_, prepared in pending:
            if prepared is not None:
                prepared[1].cancel()
        if pool is not None:
            pool.shutdown(wait=False, cancel_futures=True)


@restore_batch
def _judge_saved(net, slug: str, folder: Path, manifest: dict, by_name: dict, saved: dict, log,
                 files: dict[str, str] | None = None, judge_code: bool = True, verifying=None, rejudge_best=()) -> dict:
    verifying = verifying or {}
    store = net.project_store(slug)
    check_cancel = getattr(log, "check_cancel", lambda: None)
    proj = dict(net._project(slug))
    pid = proj["id"]
    by_vram: dict[int, list[str]] = {}
    for name, row in by_name.items():
        by_vram.setdefault(row["vram"], []).append(name)
    matched, lost, best = 0, [], 0
    log(f"judging {len(saved)} saved functions again")
    reported = getattr(log, "progress", lambda **fields: None)

    def update(**fields):
        reported(**fields)
        # whichever thread runs this (a job, autosave, or resume-work opening a project) shows the count too
        thread_status.progress(fields.get("done"), fields.get("total"), fields.get("phase"))
    if judge_code:
        update(phase="Preparing saved verification",done=0,total=len(saved),function=None)
    from ..match_bundle import restore_evidence_many
    def evidence_names():
        for old_name, info in saved.items():
            check_cancel()
            name = _saved_name(old_name, info, by_name, by_vram)
            kind = "src" if "matched_by" in info else "best"
            if name is not None and name not in verifying and _saved_source(folder, files, f"{kind}/{_source_file(old_name)}", info) is not None:
                yield name, old_name
    progress = getattr(net, "progress", None)
    verdict_lock = progress._project_lock(slug) if progress is not None else nullcontext()
    active = None
    with verdict_lock:
        restore_evidence_many(net, pid, evidence_names(), manifest, check_cancel)
        if progress is not None and (active := progress.rechecking.get(slug)) is not None:
            # Expose the foreground lane only after old saved evidence is installed;
            # it must never replace a new match's verification bundle.
            active.ready = True
    # Metadata imports run under the project lock and do not compile or change function
    # status. One status snapshot replaces thousands of identical point queries;
    # reading best_source here would inflate every candidate without using it.
    current_rows = None if judge_code else {row["name"]:row for row in store.all(
        "SELECT name,status FROM functions WHERE project_id=?", pid)}
    guard = {entry[0]: entry[1:] for entry in active.signature} if active and verifying else {}
    contents: dict[str, str | None] = {}  # the guarded files' contents, as digests, while they matched the guard
    last_update = 0
    judge_agent=None;credits={}
    checks = _saved_checks(net, proj, folder, files, by_name, by_vram, saved, judge_code, check_cancel, verifying, rejudge_best)
    with closing(checks):
        for index, (old_name, info, kind, text, name, prepared) in enumerate(checks):
            # Compile workers do no writes. Wait outside the lock so a slow compiler cannot
            # occupy the foreground judge's publication lane.
            if prepared is not None:
                if not prepared[1].done():
                    update(phase="Compiling saved functions",done=index,total=len(saved),function=old_name,
                           matched=matched,best=best,lost=len(lost))
                while not prepared[1].done():
                    check_cancel()
                    time.sleep(0.01)
            from ..saved_compilation import CompileAgain
            yielded_autopilot = False
            wait_autopilot = None
            while True:
                if wait_autopilot is not None:
                    update(phase="Waiting for an active draft",done=index,total=len(saved),function=old_name)
                    wait_autopilot(name, slug, check_cancel=check_cancel)
                    wait_autopilot = None
                try:
                    with verdict_lock:
                        check_cancel()
                        current = (None if name is None or (text is None and name not in verifying) else
                                   _saved_current(store, pid, name, kind) if judge_code else current_rows.get(name))
                        needs_attempt = (judge_code and name not in verifying and current is not None
                                         and current['status'] != 'matched'
                                         and not (kind == 'best' and name not in rejudge_best and _same_saved(current['best_source'], text)))
                        if needs_attempt and not yielded_autopilot:
                            # Only entries needing a verdict may wait for a claim.
                            # Leave the lock first, then recheck eligibility: the
                            # autopilot can finish publishing while we wait.
                            yielded_autopilot = True
                            wait_autopilot = getattr(net, '_yield_autopilot', None)
                            if wait_autopilot is not None:continue
                        now = time.monotonic()
                        if judge_code or now - last_update >= 0.1:
                            update(phase="Verifying saved functions" if judge_code else "Reading saved function records",
                                   done=index, total=len(saved), function=old_name, matched=matched, best=best, lost=len(lost))
                            last_update = now
                        check_cancel()
                        if judge_code:
                            log(f"checking {old_name}")
                        if name in verifying:
                            status, previous_source = verifying[name]
                            path = _source_file(old_name)
                            unit = store.one("SELECT unit FROM functions WHERE project_id=? AND name=?", pid, name)
                            headers = manifest.get("headers") or {}
                            own_header = headers.get(unit["unit"]) if unit is not None else None
                            header_paths = {f"include/{path}" for path in (headers.get(""), own_header) if path}
                            paths = (MANIFEST, "include", f"src/{path}", f"best/{path}", *header_paths)
                            if guard:
                                _remember_contents(folder, paths, guard, contents)
                            def check_verdict(paths=paths):
                                check_cancel()
                                for key in paths:
                                    if guard and not _unchanged(folder, key, guard, contents):
                                        raise NetworkError(f"{key} changed during saved verification. Check saved progress again.")
                            author = info.get("matched_by") or info.get("best_by") or "restored"
                            try:
                                if author not in credits:
                                    credits[author] = net.attribution_agent(author)
                                with net.compiled_ahead(prepared, strict=True):
                                    exact = net._verify_saved_match(pid, name, text, credits[author],
                                                                    info.get("readable", False), check_verdict,
                                                                    previous_source=previous_source, removed_status=status)
                            except (NetworkError, toolchains.ToolchainError) as error:
                                check_cancel()
                                raise NetworkError(f"Could not verify saved C for {name}: {error}. "
                                                   "Saved files are retained. Resolve the error and retry synchronization.") from error
                            if exact:
                                matched += 1
                            elif kind == "src":
                                lost.append(name)
                            else:
                                best += 1
                            break
                        if name is None or text is None or current is None:
                            # current None: the function was joined, split or renamed since by_name was read (a crash
                            # report: "'NoneType' object is not subscriptable"), so the saved C has no function to judge.
                            lost.append(old_name) if kind == "src" else None
                            break
                        if current["status"] == "matched":
                            matched += kind == "src"
                            break
                        if judge_code and kind == "best" and name not in rejudge_best and _same_saved(current["best_source"], text):
                            best += 1
                            break
                        if not judge_code:
                            # A pull that changed only the manifest's metadata applies its settings, notes and layout, but does not
                            # compile every saved attempt again (the folder's C did not change).
                            if kind == "src":
                                matched += current["status"] == "matched"
                            else:
                                best += 1
                            break
                        author=info.get("matched_by") or info.get("best_by") or "restored"
                        if author not in credits:credits[author]=net.attribution_agent(author)
                        credit=credits[author]
                        if judge_agent is None:
                            # Verification runs concurrently across projects. A shared
                            # identity lets another project's claim block this recheck.
                            judge_agent=net.attribution_agent(f"progress-judge.{pid}")
                            with store.tx() as db:
                                # Only this project's serialized saved judge uses this
                                # identity; clear its receipts left by an interrupted run.
                                db.execute("DELETE FROM claims WHERE agent_id=?", (judge_agent.id,))
                        agent=judge_agent
                        function_id=net._function(name, slug)['id']
                        try:
                            with net.compiled_ahead(prepared, strict=True):
                                result = net.attempt(agent, name, text, slug)
                        except (NetworkError, toolchains.ToolchainError) as e:
                            check_cancel()  # A paused/cancelled check is not a failed match; abort and roll back instead.
                            # A claim or tool failure is no verdict. Do not acknowledge
                            # the import. Keep disk inputs for retry.
                            raise NetworkError(f"Could not verify saved C for {name}: {e}. "
                                               "Saved files are retained. Resolve the error and retry synchronization.") from e
                        finally:
                            with store.tx() as db:  # a saved attempt that didn't match leaves no claim behind
                                # Names may change while compilation yields the project
                                # lock. Release the receipt by its stable function ID.
                                db.execute("DELETE FROM claims WHERE agent_id=? AND function_id=?",
                                           (agent.id, function_id))
                        with store.tx() as db:
                            db.execute("UPDATE functions SET matched_agent_id=? WHERE project_id=? AND name=? AND matched_agent_id=?",
                                       (credit.id, pid, name, agent.id))
                            db.execute("UPDATE functions SET best_agent_id=? WHERE project_id=? AND name=? AND best_agent_id=?",
                                       (credit.id, pid, name, agent.id))
                        if kind == "src":
                            if result.get("matched") and info.get("readable"):  # its polished C matched again: it stays polished
                                with store.tx() as db:
                                    db.execute("UPDATE functions SET readable=1 WHERE project_id=? AND name=?", (pid, name))
                            matched += bool(result.get("matched"))
                            if not result.get("matched"):
                                lost.append(name)
                        else:
                            best += 1
                    break
                except CompileAgain as request:
                    # No verdict was recorded. Inputs may have changed while a
                    # prefetched compile ran, or an entry may now need a compile.
                    # Compile without the project lock; retry against fresh rows.
                    update(phase="Compiling changed saved inputs",done=index,total=len(saved),function=old_name)
                    prepared = request.prepare(net, check_cancel)
    update(done=len(saved), total=len(saved), function=None, matched=matched, best=best, lost=len(lost))
    log(f"restored: {matched} matched functions, {best} best attempts" + (f"; {len(lost)} no longer match" if lost else ""))
    return {"matched": matched, "best": best, "lost": lost}


def _apply(net, slug: str, folder: Path, manifest: dict, log, files: dict[str, str] | None = None,
           judge_code: bool = True) -> dict:
    by_name, saved = _apply_context(net, slug, folder, manifest, log, files=files)
    return _judge_saved(net, slug, folder, manifest, by_name, saved, log, files=files, judge_code=judge_code)


def _layout_matches_db(net, project_id: int, layout: list[dict]) -> bool:
    """Whether every layout entry is the database's own function, by name, address and size.

    A folder this app saved from this database has such a layout; applying it again must not join or split anything,
    and same-address overlay functions are different functions, not split pieces."""
    store = net.project_store(project_id)
    rows = store.all("SELECT name,vram,size FROM functions WHERE project_id=?", project_id)
    if len(rows) != len(layout):
        return False
    by_name = {row["name"]: row for row in rows}
    return all(by_name.get(entry["name"]) is not None
               and by_name[entry["name"]]["vram"] == entry["vram"]
               and by_name[entry["name"]]["size"] == entry["size"] for entry in layout)


def _restore_set_aside(store, project_id: int, items: list[dict]) -> None:
    """Restore reasons in one pass. Name wins at a shared address; only a unique candidate can stand in."""
    if not items:
        return
    addresses = sorted({item["vram"] for item in items})
    with store.tx() as db:
        rows = db.execute(
            "SELECT id,name,vram,status,meta,CASE WHEN "
            "json_extract(meta,'$.verified_assembly.verification_method')='builtin-sdk-digest' "
            "THEN target END AS sdk_target FROM functions WHERE project_id=? "
            "AND status IN ('open','asm') AND vram IN (SELECT value FROM json_each(?))",
            (project_id, json.dumps(addresses))).fetchall()
        by_address = {}
        for row in rows:
            by_address.setdefault(row["vram"], {})[row["name"]] = row
        pending = {}
        for item in items:
            candidates = by_address.get(item["vram"], {})
            row = candidates.get(item["name"])
            if row is None and len(candidates) == 1:
                row = next(iter(candidates.values()))
            if row is None:
                continue
            identity = row["id"]
            # A layout can already mark the function as assembly. Keep the
            # reason, but avoid dirtying an unchanged row on every import.
            meta = pending.get(identity)
            if meta is None:
                meta = json.loads(row["meta"] or "{}")
            incoming = restored_aside(item)
            proof = meta.get('verified_assembly')
            target = row['sdk_target']
            # A saved verdict is unverified on this machine. Keep the evidence
            # the importer already verified locally for these exact SDK bytes.
            if ('verified_assembly' in incoming and target and isinstance(proof, dict)
                    and proof.get('verification_method') == 'builtin-sdk-digest'
                    and proof.get('verified') is True and proof.get('kind') == 'sdk'
                    and proof.get('bytes') == len(target)
                    and proof.get('target_sha256') == hashlib.sha256(target).hexdigest()):
                incoming.pop('verified_assembly')
            merged = meta | incoming
            if row["status"] != "asm" or merged != meta:
                pending[identity] = merged
        if pending:
            db.executemany("UPDATE functions SET status='asm',meta=? WHERE id=?",
                           [(json.dumps(meta), identity) for identity, meta in pending.items()])


def _decided_after(row, saved_at) -> bool:
    """Whether a function's meta records a boundary decision newer than a manifest saved at `saved_at`. A decision
    that stuck_boundaries re-applied counts from then (`restored`): saves written since its first time can still list
    the joined extent, and joining it again would undo the repair."""
    try:
        decision = json.loads(row["meta"] or "{}").get("boundary_decision")
    except ValueError:
        return False
    if not isinstance(decision, dict):
        return False
    made = max(float(decision.get("time") or 0), float(decision.get("restored") or 0))
    return saved_at is None or made > float(saved_at)


def _join_saved_layout(net, proj, layout: list[dict], report=None, saved_at=None) -> None:
    """Switching git branches can undo a split. Join its stored assembly before applying the new splits, keeping the
    tails' attempts on the joined function: they are work agents did, not something a layout change may delete.

    A join is planned for the layout entry's own function (same name and address, and only pieces in its own source
    unit), so two overlays that share an address are never joined. Every plan is checked before the first write; a gap
    or a matched function among the pieces refuses the whole layout instead of deleting work.

    A boundary decision (trim_start, a cut, padding: `boundary_decision` in meta) made after the manifest was saved
    wins over its layout: the extent is kept as the database has it and the next save publishes it. Without that, a
    sync of a folder saved before a trim joined the pieces again, deleted the new function and left its body in no
    function. `saved_at` None (an unknown age) counts the decision as newer."""
    store = net.project_store(proj['id'])
    report = report or (lambda line: None)
    pid = proj["id"]
    console = net.console(proj)
    plans = []
    for entry in layout:
        start, end = entry["vram"], entry["vram"] + entry["size"]
        candidates = store.all("SELECT * FROM functions WHERE project_id=? AND vram=? ORDER BY id", pid, start)
        head = next((row for row in candidates if row["name"] == entry["name"]), None)
        if head is None:
            if len(candidates) != 1:
                continue  # an ambiguous overlay address (or a rename): never guess which function is meant
            head = candidates[0]
        if (head["size"] or 0) >= entry["size"]:
            continue  # already the saved function: there is no split to undo
        rows = store.all("SELECT * FROM functions WHERE project_id=? AND vram>=? AND vram<? AND unit=? "
                             "ORDER BY vram, id", pid, start, end, head["unit"])
        if len(rows) < 2 or rows[0]["id"] != head["id"]:
            continue
        tails = rows[1:]
        if any(_decided_after(row, saved_at) for row in rows):
            report(f"kept {head['name']} as it is: a boundary decision made after this save cut it")
            continue
        if any(tail["status"] == "matched" or tail["matched_source"] for tail in tails):
            raise NetworkError(
                f"The saved layout would join a function that already matches at 0x{start:08X}. "
                "Reimport the game before continuing; nothing was changed.")
        try:
            joined = console.join_saved_functions(
                rows, start, end, lambda address, n: net.reader(proj)(address, n))
        except ValueError:
            raise NetworkError("The saved layout crosses a gap in this analysis. Reimport the game before continuing.") from None
        target = net._make_target(proj, joined, net.symbols(pid))
        from .boundary_repairs import joined_pairs
        found = {start + off: (rtype, address, bytes(target.code[off:off + 4])) for off, rtype, address in target.relocs
                 if rtype != 4}
        target.relocs = sorted({*map(tuple, target.relocs),
                                *((at - start, rtype, address) for at, (rtype, address, _)
                                  in joined_pairs(proj, target.code, start, found).items() if at not in found)})
        plans.append((head, tails, joined, target))
    if not plans:
        return
    with store.tx() as db:
        for head, tails, joined, target in plans:
            meta = json.loads(head["meta"] or "{}")
            for key in ("gone", "boundary_classification"):   # the joined body is code, not the padding the head was
                meta.pop(key, None)
            db.execute("UPDATE functions SET size=?,n_insns=?,target=?,relocs=?,asm=?,seed=NULL,attempts=attempts+?,"
                       "meta=?,gone_mark=NULL WHERE id=?",
                       (joined.size, console.function_insns(joined), target.code, json.dumps(target.to_json()),
                        console.function_asm(joined), sum(tail["attempts"] or 0 for tail in tails), json.dumps(meta), head["id"]))
            moved = 0
            for tail in tails:
                moved += db.execute("UPDATE attempts SET function_id=? WHERE function_id=?",
                                    (head["id"], tail["id"])).rowcount
                db.execute("UPDATE OR IGNORE twin_misses SET function_id=? WHERE function_id=?", (head["id"], tail["id"]))
                db.execute("DELETE FROM twin_misses WHERE function_id=?", (tail["id"],))
                db.execute("DELETE FROM claims WHERE function_id=?", (tail["id"],))
                db.execute("DELETE FROM waits WHERE function_id=? OR needs_id=?", (tail["id"], tail["id"]))
                db.execute("UPDATE notes SET function_id=? WHERE function_id=?", (head["id"], tail["id"]))
                db.execute("DELETE FROM functions WHERE id=?", (tail["id"],))
                db.execute("DELETE FROM symbols WHERE project_id=? AND address=? AND kind='func'", (pid, tail["vram"]))
            report(f"joined {', '.join(tail['name'] for tail in tails)} into {head['name']}: "
                   f"{moved} attempt(s) kept on it")
        from .boundary_repairs import _invalidate_shared_entries
        _invalidate_shared_entries(db, pid)
    net._syms.pop(pid, None)


# Automatic build syncs at once, each in another project. A sync alone compiles on up to 8 cores (export_workers), so
# two keep one long sync from holding up the rest without taking the whole computer.
MAX_AUTO_SYNCS = 2


class _AutosavePaused(RuntimeError):
    """Cancel only a background check; foreground saves remain enabled."""


class Autosave:
    """Follow local work and contributions in progress/, including while no project window is open.

    Only active projects (project_activity) get a worker, so the passes don't grow with every game imported; a
    project whose folder was deleted (#265) has nothing to save into and is skipped."""

    OPTIMIZE_SECONDS = 3600  # how often the database refreshes its statistics (Store.optimize)
    OPTIMIZE_RETRY_SECONDS = 300  # sooner again when another writer held the database

    def __init__(self, net, settings=None):
        self.net, self.settings = net, settings
        self.stop = threading.Event()
        self.retry_after = {}
        self.deep_check_after = {}
        self.lock = threading.RLock()
        self.lane = threading.Semaphore(1)
        self.workers = {}
        self.git_work = {}  # project: the group of its running automatic sync or push, at most one
        self.syncing = {}  # project: the checkout its running automatic sync updates
        self.sync_started = {}
        self.paused = set(settings.data.get('autosave_paused', [])) if settings else set()
        self.thread = None
        self.optimized = time.monotonic()

    def start(self) -> None:
        with self.lock:
            if self.thread is not None:
                return
            self.thread = threading.Thread(target=self._loop, daemon=True, name="autosave-coordinator")
            self.thread.start()
            self.push_thread = threading.Thread(target=self._push_loop, daemon=True, name="automatic-git-push")
            self.push_thread.start()

    def _push_loop(self):
        # Network latency must not occupy the autosave lane or the matching callers.
        while not self.stop.is_set():
            try:
                rows = self._projects(active_only=True)
            except ReadPending:
                # Another task is still building the project list (an error report): the next round reads it.
                self.stop.wait(5)
                continue
            except Exception:
                if self.stop.is_set():break
                log.exception("Could not read projects for automatic Git push")
                self.stop.wait(5)
                continue
            # The least recently synced first: with every sync slot taken, no project is always the one left out.
            for row in sorted(rows, key=lambda row:self.sync_started.get(row['slug'], 0)):
                if self.stop.is_set():break
                try:
                    self._start_git(row)
                except Exception:
                    log.exception("Could not check automatic Git push for %s", row["slug"])
            self.stop.wait(5)
        # Each one's check raises now: this thread ends only once none of them is left running.
        with self.lock:pools = list(self.git_work.values())
        for pool in pools:pool.shutdown()

    def _start_git(self, row):
        """Start the automatic sync or push `row`'s project needs now, without waiting for it."""
        from . import auto_push, auto_repository_sync
        slug = row['slug']
        with self.lock:
            if slug in self.git_work:return  # (its sync or push still runs: no second one, and no push before its sync)
            syncing = set(self.syncing.values())
        if auto_repository_sync.running(slug):return  # (started by hand)
        config = json.loads(row["config"])
        root = (auto_repository_sync.due(self.net, slug)
                if config.get("auto_commit_matches") and len(syncing) < MAX_AUTO_SYNCS else None)
        # (a second project's sync of a checkout would only queue behind the first's, and hold a slot)
        if root and (root := Path(root).resolve()) not in syncing:
            # The build sync before the push check, so a push due then carries its commit and report. A project
            # only waiting for its turn to sync still pushes: that can be hours, and it has no sync to push ahead of.
            self.sync_started[slug] = time.monotonic()
            self._run_git(slug, auto_repository_sync.process, root=root, purpose='Automatic repository sync',
                          stop=lambda:auto_repository_sync.pause(self.net, slug),
                          stop_note='Stop pauses the build sync until automatic commits are turned on '
                                    'again; matches keep being committed to progress.')
            return
        push_settings = config.get("auto_push", {})
        if not push_settings.get("enabled"):return
        threshold = push_settings.get('threshold',10)
        # Also off the loop: a push queues behind whatever holds its repository, which can be a long sync (one
        # started by hand, or another project's in the same repository).
        self._run_git(slug, auto_push.process, purpose='Automatic Git push',
                      stop=lambda:auto_push.configure(self.net, slug, False, threshold),
                      stop_note='Stop turns off automatic pushing for this project; commits stay local.')

    def _run_git(self, slug, process, *, root=None, **labels):
        from .purpose_work import Executor
        pool = Executor(1, project=slug, **labels)
        def check():
            if self.stop.is_set():raise _AutosavePaused("Automatic pushing stopped")
            pool.check_cancel()
        def work():
            check()
            process(self.net, slug, log.info, check)
        def finished(future):
            pool.shutdown(wait=False)
            error = None if future.cancelled() else future.exception()
            if error is not None and not isinstance(error, _AutosavePaused):
                log.error("%s failed for %s", pool.purpose, slug, exc_info=error)
            forget()
        def forget():
            with self.lock:
                self.git_work.pop(slug, None)
                self.syncing.pop(slug, None)
        with self.lock:
            self.git_work[slug] = pool
            if root is not None:self.syncing[slug] = root
        try:
            future = pool.submit(work)
        except BaseException:
            forget()
            raise
        future.add_done_callback(finished)

    def close(self):
        self.stop.set()
        with self.lock:
            for worker in self.workers.values():
                worker['cancel'].set()

    def snapshot(self):
        with self.lock:
            return [dict(key=slug, state=('pausing' if worker['running'] else 'paused')
                         if slug in self.paused else ('running' if worker['running'] else 'waiting'),
                         thread_id=worker['thread'].native_id, detail=worker['detail'])
                    for slug, worker in self.workers.items()]

    def pause(self, slug, paused=True):
        with self.lock:
            if slug not in self.workers:
                raise NetworkError('This project autosave is no longer available. Refresh the list.')
            worker = self.workers[slug]
            if paused:
                self.paused.add(slug)
                worker['cancel'].set()
            else:
                self.paused.discard(slug)
                # Never clear an active operation's cancellation request before it acknowledges it.
                if not worker['running']:
                    worker['cancel'].clear()
                self.retry_after.pop(slug, None)
                worker.pop('commit_retry_after', None)
                self.deep_check_after.pop(slug, None)
            if self.settings is not None:
                self.settings.data['autosave_paused'] = sorted(self.paused)
                self.settings.save()

    def _projects(self, *, active_only=False):
        store = self.net.store
        if hasattr(store, 'read_cache'):
            rows = store.read_cache.get('autosave-projects', store.read_version('project_list'),
                                       lambda: store.all("SELECT id,slug,root,config FROM projects"))
        else:
            rows = store.all("SELECT id,slug,root,config FROM projects")
        projects = []
        from .project_activity import active
        for row in rows:
            if active_only and not active(self.net, row['slug']):continue
            try:
                selected = self.net.project_store(row['slug'])
            except NetworkError:
                # Removal can commit after discovery took its catalog snapshot.
                # Skip only a confirmed removal; owner/corruption errors remain visible.
                if store.one('SELECT 1 FROM projects WHERE slug=?',row['slug']) is None:continue
                raise
            # Keep the existing single cached query in the legacy layout. After
            # the split, worker policy and paths come from the operational store,
            # not an older catalog snapshot of its configuration.
            current = row if selected is store else selected.read_cache.get(
                ('autosave-project',row['slug']),selected.read_version('project_list'),
                lambda selected=selected,slug=row['slug']: selected.one('SELECT slug,root,config FROM projects WHERE slug=?',slug))
            if current is None:
                if store.one('SELECT 1 FROM projects WHERE slug=?',row['slug']) is None:continue
                raise NetworkError(f"Project {row['slug']!r} is missing from its database. Restore it from backup.")
            if self._missing({'id': row['id'] if 'id' in row.keys() else None, 'slug': row['slug'], 'root': current['root']}):continue
            projects.append(current)
        return projects

    def _reconcile(self):
        projects = {}
        for row in self._projects(active_only=True):
            cfg = _settings(row)  # (parsed once per version: a big project's settings are 0.5 MB)
            if cfg.get('kind') == 'rom' and cfg.get('rom', {}).get('sha1'):
                projects[row['slug']] = row
        with self.lock:
            for slug in list(self.workers):
                if slug not in projects:
                    self.workers.pop(slug)['cancel'].set()
            for slug, row in projects.items():
                if slug in self.workers:
                    self.workers[slug]['row'] = row
                    self._start_commits(slug, self.workers[slug])
                    continue
                worker = dict(row=row, cancel=threading.Event(), running=False,
                              detail='Background file checks; explicit saves remain enabled.')
                worker['thread'] = threading.Thread(target=self._project_loop, args=(slug, worker),
                                                     daemon=True, name=f'autosave-{slug}')
                self.workers[slug] = worker
                worker['thread'].start()
                self._start_commits(slug, worker)

    def _start_commits(self, slug, worker):
        cfg = _settings(worker['row'])
        if worker.get('commit_thread') or not (cfg.get('auto_commit_matches') or cfg.get('auto_commit_polished') or cfg.get('score_commits', {}).get('enabled')):
            return
        worker['commit_thread'] = threading.Thread(target=self._commit_loop, args=(slug, worker),
                                                   daemon=True, name='automatic-commits-'+slug)
        worker['commit_thread'].start()

    def _commit_loop(self, slug, worker):
        from .purpose_work import Executor
        from .workers import lower_priority
        def check():
            from .project_activity import active
            if self.stop.is_set() or self.workers.get(slug) is not worker:
                raise _AutosavePaused('Automatic commits stopped')
            if slug in self.paused or not active(self.net, slug):
                raise _AutosavePaused('Automatic commits paused')
        def report(message):
            check()
            log.info('%s: %s', slug, message)
        report.check_cancel = check
        while not self.stop.is_set() and self.workers.get(slug) is worker:
            try:
                check()
                if time.monotonic() < worker.get('commit_retry_after', 0):
                    self.stop.wait(1)  # Stop, removal and explicit resume remain responsive.
                    continue
                cfg = _settings(worker['row'])
                if not (cfg.get('auto_commit_matches') or cfg.get('auto_commit_polished') or cfg.get('score_commits', {}).get('enabled')):
                    self.stop.wait(1)
                    continue
                with Executor(1, purpose='Automatic progress commits', project=slug,
                              stop=lambda: self.pause(slug), initializer=lower_priority,
                              stop_note='Stop pauses automatic saving and commits for this project.') as pool:
                    def work():
                        check()
                        pool.check_cancel()
                        self._commit_once(slug, report)
                    pool.submit(work).result()
                worker.pop('commit_retry_after', None)
            except _AutosavePaused:
                pass
            except Exception:
                try:
                    removed = self.net.store.one('SELECT 1 FROM projects WHERE slug=?', slug) is None
                except Exception:  # an unreadable catalog is no proof of removal: retry as before
                    removed = False
                if removed:
                    # Removed while its commits ran: nothing to retry, and the reconcile retires this worker.
                    log.debug('Automatic commits for %s ended: the project was removed', slug)
                    return
                if not self.stop.is_set() and slug not in self.paused:
                    worker['commit_retry_after'] = time.monotonic() + COMMIT_RETRY_SECONDS
                    log.exception('Could not process automatic commits for %s; retrying in %s seconds',
                                  slug, COMMIT_RETRY_SECONDS)
            self.stop.wait(1)

    def _commit_once(self, slug, output):
        # Check the current preferences without synchronizing the tree on every poll.
        # The commit workers check their queues first and verify saved inputs at capture.
        proj = self.net.project_row(slug, sync=False)
        if proj is None:return
        cfg = _settings(proj)
        if cfg.get('auto_commit_matches') or cfg.get('auto_commit_polished'):
            from . import match_commits
            match_commits.process(self.net, slug, output)
        if cfg.get('score_commits', {}).get('enabled'):
            from . import score_commits
            score_commits.process(self.net, slug, output)
        if cfg.get('auto_commit_matches') or cfg.get('auto_commit_polished') or cfg.get('score_commits', {}).get('enabled'):
            from . import playthrough_saves
            playthrough_saves.commit_pending(self.net, slug, output)

    def _loop(self) -> None:
        from .workers import lower_priority
        lower_priority()
        while not self.stop.is_set():
            try:
                policy = getattr(self.net, 'project_activity', None)
                if policy is not None:policy.retire()
                self._reconcile()
                retention=getattr(self.net,'database_retention',None)
                if retention is not None:retention.tick()
            except ReadPending:
                # Another thread is still building a project's shared metadata (read_cache's single-flight wait):
                # nothing is wrong, and this loop asks again in two seconds.
                log.debug('Project autosave workers wait for shared metadata; retrying')
            except Exception:
                log.exception('Could not refresh project autosave workers')
            if time.monotonic() - self.optimized > self.OPTIMIZE_SECONDS:
                self.optimized = time.monotonic()
                try:
                    if self.net.store.optimize() is False:
                        # Another writer held the database: ask again in a few minutes, not an hour.
                        self.optimized -= self.OPTIMIZE_SECONDS - self.OPTIMIZE_RETRY_SECONDS
                except Exception:  # (statistics are a nicety)
                    log.exception("refreshing the database's statistics failed")
            self.stop.wait(2)

    def _project_loop(self, slug, worker):
        from .workers import lower_priority
        lower_priority()
        def check_cancel():
            from .project_activity import active
            if self.stop.is_set() or worker['cancel'].is_set() or not active(self.net, slug):
                raise _AutosavePaused('Background autosave paused')
        def report(message):
            check_cancel()
            with self.lock:worker['detail'] = str(message)
            log.info('%s: %s', slug, message)
        report.check_cancel = check_cancel
        while not self.stop.is_set():
            with self.lock:
                if self.workers.get(slug) is not worker:
                    return
                paused = slug in self.paused
                if not paused:
                    worker['cancel'].clear()
            if not paused and self.lane.acquire(timeout=.1):
                try:
                    with self.lock:
                        check_cancel()
                        worker['running'] = True
                    self.run_once(force=False, rows=[worker['row']], logger=report, commits=False)
                except _AutosavePaused:
                    pass
                finally:
                    with self.lock:
                        worker['running'] = False
                    self.lane.release()
            self.stop.wait(1)

    def _missing(self, row) -> bool:
        """Whether a project's folder is gone (#265); a check that fails counts as present, so the pass carries on."""
        root = str(row['root'] or '')
        if not root or Path(root).is_dir() or row['id'] is None:
            return False
        check = getattr(self.net, 'project_missing', None)
        try:
            return bool(check(row)) if check is not None else False
        except Exception:
            log.exception("checking %s's folder failed", row['slug'])
            return False

    def run_once(self, *, force=True, rows=None, logger=None, commits=True) -> list[str]:
        """Save dirty work each cycle; background cycles deeply inspect unchanged files every 15 seconds.

        Explicit callers retain forced checks, including external edits with unchanged directory timestamps.
        """
        saved = []
        projects = self._projects(active_only=not force) if rows is None else rows
        for row in projects:
            if time.monotonic() < self.retry_after.get(row['slug'], 0):
                continue
            try:
                deep = force or time.monotonic() >= self.deep_check_after.get(row["slug"], 0)
                # (the periodic check publishes database-only changes every few seconds, not on each attempt: Progress.deferring)
                with nullcontext() if force else self.net.progress.deferring():
                    wrote = self.net.progress.sync(row["slug"], force=deep, retry=False, **({"logger": logger} if logger else {}))  # (a failed one waits: RETRY_FAILED_SECONDS)
                if wrote:
                    saved.append(row["slug"])
                if deep:
                    self.deep_check_after[row["slug"]] = time.monotonic() + 15
                self.retry_after.pop(row['slug'], None)
                commit_cfg = _settings(row)
                if commits and (commit_cfg.get('auto_commit_matches') or commit_cfg.get('auto_commit_polished') or commit_cfg.get('score_commits', {}).get('enabled')):
                    self._commit_once(row['slug'], logger or log.info)
            except _AutosavePaused:
                raise
            except Exception as error:  # keep other projects saving; do not flood logs every second
                from .progress import _StillFailing

                if isinstance(error, _StillFailing):
                    continue
                self.retry_after[row['slug']] = time.monotonic() + 30
                try:
                    cfg = json.loads(row['config'])
                    folder = cfg.get('progress_folder') or str(Path(row['root']) / SAVE_FOLDER)
                except (ValueError, TypeError, AttributeError):
                    folder = str(Path(row['root']) / SAVE_FOLDER)
                if isinstance(error, PermissionError):
                    action = "Check write permission for this folder and its files."
                elif isinstance(error, FileNotFoundError):
                    action = "Check that the project folder exists and its disk is connected."
                elif isinstance(error, OSError) and error.errno == 28:
                    action = "Free disk space on the drive containing this folder."
                elif 'locked' in str(error).lower():
                    action = "Close other programs using this project database; retry after they finish."
                else:
                    action = "Resolve any reported progress-file conflict or invalid file; include the complete traceback when reporting this error."
                from . import build_info
                log.exception("Progress sync failed for %s at %s: %s: %s. %s Retrying in 30 seconds. "
                              "Do not delete or overwrite progress files. Build: %s",
                              row['slug'], folder, type(error).__name__, str(error), action, build_info.label())
        return saved


def restored_aside(item):
    """Keep assembly provenance on restore, but require a fresh local assembler/data check."""
    meta={k:v for k,v in item.items() if k in SET_ASIDE_META}
    if isinstance(meta.get('verified_assembly'),dict):
        meta['verified_assembly']={**meta['verified_assembly'],'verified':False}
    else:meta.pop('verified_assembly',None)
    return meta
