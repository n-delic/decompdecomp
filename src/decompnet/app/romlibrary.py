"""Read-only, bounded hash lookup for games used by imported public projects."""

from __future__ import annotations

import hashlib
import os
import re
import time
from functools import lru_cache
from pathlib import Path

from .. import consoles

MAX_FILES = 5000
MAX_FILE_BYTES = 512 * 1024 * 1024
MAX_TOTAL_BYTES = 2 * 1024 * 1024 * 1024
MAX_SECONDS = 30
ARCHIVES = {'.zip', '.7z', '.rar', '.tar', '.gz', '.bz2', '.xz'}
# Windows ctime is creation time and may not change after a same-size overwrite.
CACHE_HASHES = os.name != 'nt'


@lru_cache(maxsize=10000)
def _hash(path: str, size: int, mtime: int, ctime: int, platform: str) -> str:
    if platform == 'raw':
        with Path(path).open('rb') as stream:
            return hashlib.file_digest(stream, 'sha1').hexdigest()
    return consoles.get(platform).library_sha1(Path(path))


def fingerprint(path: Path, platform: str) -> str | None:
    """Hash a stable regular file using its console's game identity when available."""
    try:
        stat = path.stat()
        if not path.is_file():
            return None
        hasher = _hash if CACHE_HASHES else _hash.__wrapped__
        value = hasher(str(path.resolve()), stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, platform)
        after = path.stat()
        if (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            return None
        return value
    except (OSError, ValueError):
        return None


def _candidate(path: Path, platform: str) -> int:
    """Return a file's size when it is safe and plausible to hash, or zero to skip it."""
    if path.is_symlink() or path.suffix.lower() in ARCHIVES or not path.is_file():
        return 0
    try:
        size = path.stat().st_size
        if not 0 < size <= MAX_FILE_BYTES:
            return 0
        if platform:
            if not consoles.get(platform).library_candidate(path, size):
                return 0
        else:
            # A repository pasted by URL can have no platform metadata. Ask consoles to identify the file
            # before applying their size and format checks, rather than guessing from its extension.
            with path.open('rb') as stream:
                head = stream.read(consoles.HEAD_BYTES)
            for console in consoles.startable():
                if console.sniff(head, path) and not console.library_candidate(path, size):
                    return 0
        return size
    except (OSError, ValueError):
        return 0


def find(project, needs: dict, folder: str, log=print) -> dict:
    """Find a supported game version within fixed file, byte and time budgets."""
    expected = {str(v['sha1']).lower(): str(v['version']) for v in needs.get('rom_versions', [])
                if isinstance(v, dict) and re.fullmatch('[0-9a-fA-F]{40}', str(v.get('sha1', '')))
                and isinstance(v.get('version'), str)}
    default = str(needs.get('sha1') or '').lower()
    if re.fullmatch('[0-9a-f]{40}', default):
        expected.setdefault(default, None)
    if not expected:
        return {'path': None, 'reason': 'This project does not declare an expected game SHA-1.'}
    platform = project.detect_platform()
    local = project.root / needs['path'] if needs.get('path') else None
    # Retry setup without copying only when the file already has the exact bytes the project expects.
    if local and (digest := fingerprint(local, platform)) in expected:
        # Another edition or byte order still needs placement/conversion before setup.
        return {'path': str(local), 'in_project': fingerprint(local, 'raw') == default,
                'version': expected[digest]}
    if not folder:
        return {'path': None, 'reason': 'Set a ROM library folder in Settings to find your game.'}
    root = Path(folder).expanduser()
    if not root.is_dir():
        return {'path': None, 'reason': 'The ROM library folder is unavailable. Check its path in Settings.'}

    log('Searching the ROM library and its subfolders for the expected SHA-1…')
    count = skipped = hashed = 0
    started = time.monotonic()

    def inaccessible(error):
        nonlocal skipped
        skipped += 1

    for parent, dirs, files in os.walk(root, followlinks=False, onerror=inaccessible):
        dirs[:] = sorted(d for d in dirs if not (Path(parent, d).is_symlink() or os.path.isjunction(Path(parent, d))))
        for name in sorted(files):
            if count >= MAX_FILES or hashed >= MAX_TOTAL_BYTES or time.monotonic() - started >= MAX_SECONDS:
                return {'path': None, 'scanned': count, 'skipped': skipped,
                        'reason': f'Search stopped after {count} files and {hashed} bytes. Choose the file manually '
                                  'or use a smaller ROM library folder.'}
            path = Path(parent, name)
            size = _candidate(path, platform)
            if not size:
                skipped += 1
                continue
            if hashed + size > MAX_TOTAL_BYTES:
                return {'path': None, 'scanned': count, 'skipped': skipped,
                        'reason': 'Search reached its 2 GiB read limit. Choose the file manually or use a smaller folder.'}
            count += 1
            hashed += size
            if (digest := fingerprint(path, platform)) in expected:
                log(f'Found a matching game: {path}')
                return {'path': str(path), 'in_project': False, 'version': expected[digest],
                        'scanned': count, 'skipped': skipped}
            if count % 100 == 0:
                log(f'Checked {count} files…')
    return {'path': None, 'scanned': count, 'skipped': skipped,
            'reason': f'No matching game found in {count} files. {skipped} files or folders were skipped. '
                      'Choose a file manually if it is archived or outside this folder.'}


def directory_matches(projects: list[dict], folder: str, check_cancel) -> dict:
    """Scan once for the directory's declared hashes, returning only matching catalog entries."""
    wanted = {}
    for project in projects:
        for digest in project['rom_sha1s']:
            key = (project['platform'], project['repo_url'])
            wanted.setdefault(project['platform'], {}).setdefault(digest, set()).add(key)
    if not wanted:
        return {'matches': [], 'message': 'The directory has no ROM checksums to compare.'}
    root = Path(folder).expanduser()
    if not root.is_dir():
        return {'matches': [], 'message': 'The ROM library folder is unavailable. Check its path in Settings.'}

    matches = set()
    started = time.monotonic()
    visited = hashed = 0
    incomplete = False

    def inaccessible(error):
        nonlocal incomplete
        incomplete = True

    def out_of_time():
        check_cancel()
        return time.monotonic() - started >= MAX_SECONDS

    def limited():
        return {'matches': sorted(matches), 'message': 'ROM library check reached its search limit.'}

    for parent, dirs, files in os.walk(root, followlinks=False, onerror=inaccessible):
        if out_of_time():
            return limited()
        dirs[:] = sorted(d for d in dirs if not (Path(parent, d).is_symlink() or os.path.isjunction(Path(parent, d))))
        for name in sorted(files):
            if visited >= MAX_FILES or out_of_time():
                return limited()
            visited += 1
            path = Path(parent, name)
            for platform, expected in wanted.items():
                size = _candidate(path, platform)
                if not size:
                    continue
                if hashed + size > MAX_TOTAL_BYTES or out_of_time():
                    return limited()
                hashed += size
                matches.update(expected.get(fingerprint(path, platform), ()))
    message = ('Some ROM library folders could not be read.' if incomplete else
               'ROM library checked against the versions listed in the directory.')
    return {'matches': sorted(matches), 'message': message}


def games(folder: str, log) -> dict:
    """The game files in the ROM library that a console can start a project from, for the home screen's picker.

    Only the first HEAD_BYTES of each file are read (a disc image is gigabytes), so unlike the hash searches above
    there is no byte budget, only the file and time limits. Archives and links are skipped as everywhere here."""
    if not folder:
        return {'folder': '', 'games': [], 'message': 'No ROM library folder is set.'}
    root = Path(folder).expanduser()
    if not root.is_dir():
        return {'folder': folder, 'games': [], 'message': 'The ROM library folder is unavailable: choose it again.'}
    found, visited, incomplete, limited = [], 0, False, False
    started = time.monotonic()
    startable = consoles.startable()

    def inaccessible(error):
        nonlocal incomplete
        incomplete = True

    for parent, dirs, files in os.walk(root, followlinks=False, onerror=inaccessible):
        log.check_cancel()
        dirs[:] = sorted(d for d in dirs if not d.startswith('.')
                         and not (Path(parent, d).is_symlink() or os.path.isjunction(Path(parent, d))))
        for name in sorted(files):
            if visited >= MAX_FILES or time.monotonic() - started >= MAX_SECONDS:
                limited = True
                break
            path = Path(parent, name)
            if name.startswith('.') or path.is_symlink() or path.suffix.lower() in ARCHIVES:
                continue
            visited += 1
            log.check_cancel()
            if visited % 50 == 0:
                log.progress({'phase': 'Looking for games', 'done': visited})
            try:
                size = path.stat().st_size
                if not size or not path.is_file():
                    continue
                with path.open('rb') as stream:
                    head = stream.read(consoles.HEAD_BYTES)
                console = next((c for c in startable if c.sniff(head, path)), None)
                if console is None or not console.library_candidate(path, size):
                    continue
            except Exception:  # noqa: BLE001 - one unreadable or odd file must not end the listing
                incomplete = True
                continue
            found.append({'path': str(path), 'name': name, 'folder': str(path.parent.relative_to(root)),
                          'size': size, 'platform': console.id, 'platform_name': console.name,
                          'platform_short': console.short or console.name})
        if limited:
            break
    count = f"{len(found)} game{'' if len(found) == 1 else 's'}"
    if limited:
        message = f'Found {count} in the first {visited} files: the folder is too big to list in one go.'
    elif incomplete:
        message = f'Found {count}. Some files or folders could not be read.'
    else:
        message = f'Found {count} in {visited} files.'
    return {'folder': folder, 'games': found, 'message': message, 'limited': limited}
