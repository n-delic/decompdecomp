"""Existing rebuildable repositories get the current standalone build, not only new exports.

An export's build.py and export_entry.py belong together and are replaced together: when both are still as
decompdecomp wrote them (the hashes its marker or the last sync recorded), and only when the whole image still
rebuilds identically. A file someone edited is theirs. build.json's pinned tools follow the compilers its functions
use, which every sync can add to.
"""
from __future__ import annotations

import functools
import hashlib
import json
import shutil
from pathlib import Path

from .. import hostenv
from ..rom import export

TEMPLATES = {'build.py': 'export_build.py', 'export_entry.py': 'export_entry.py'}
UPGRADED = 'build.py now builds without decompdecomp where its compilers can be downloaded.'  # (in a sync's commit)
RECORD = 'build_tools'  # in the sync's state file: the hashes of the files an upgrade wrote


def _template(name, platform='n64'):
    if platform == 'gba':  # (its own standalone build: consoles/gba/export_build.py)
        from ..consoles.gba import export as gba_export  # (the template itself runs a build when imported)
        return Path(gba_export.__file__).with_name('export_build.py')
    return Path(export.__file__).with_name(TEMPLATES[name])


def platform_of(root):
    return _json(Path(root)/'build.json').get('platform') if root is not None else None


def _names(root):
    """The files an upgrade replaces in `root`'s build: a Game Boy Advance export has only its build.py."""
    return ('build.py',) if platform_of(root) == 'gba' else tuple(TEMPLATES)


def _digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def _json(path):
    try:
        value = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def hashes(root=None):
    if platform_of(root) == 'gba':
        return {'build.py': _digest(_template('build.py', 'gba'))}
    return {name: _digest(_template(name)) for name in TEMPLATES}


def current(root):
    return {name: _digest(root/name) for name in _names(root)} == hashes(root)


def version():
    """Names the current templates, so one that didn't rebuild a repository isn't tried again every hour."""
    both = {**hashes(), 'gba': _digest(_template('build.py', 'gba'))}
    return hashlib.sha256(json.dumps(both, sort_keys=True).encode()).hexdigest()


def standalone(root):
    script = root/'build.py'
    return script.is_file() and 'HAVE_DECOMPNET' in script.read_text(encoding='utf-8')


def in_c(root):
    """How many functions `root`'s build has in C, or None when that can't be read."""
    path = Path(root)/'build.json'
    try:
        stat = path.stat()
    except OSError:
        return None
    return _in_c(path, stat.st_mtime_ns, stat.st_size)


@functools.lru_cache(maxsize=32)  # (the status asks often, and a build.json can be megabytes)
def _in_c(path, modified, size):
    functions = _json(path).get('functions')
    return sum(bool(f.get('c')) for f in functions) if isinstance(functions, list) else None


def outdated(root):
    """Whether `root` has an older N64 build that is still decompdecomp's own, so an upgrade may replace it."""
    from .rebuildable_repository import MARKER, pending
    from .repository_sync import STATE
    manifest, script = _json(root/'build.json'), root/'build.py'
    if manifest.get('platform') == 'gba':
        return _gba_outdated(root, manifest, script)
    if manifest.get('platform') != 'n64' or not isinstance(manifest.get('functions'), list) or not script.is_file():
        return False
    if 'def build_objects(' not in script.read_text(encoding='utf-8'):
        return False  # (a game with variants: its build.py only starts each variant's own)
    latest, found = hashes(), {name: _digest(root/name) for name in TEMPLATES}
    if found == latest and (root/'requirements.txt').is_file() and manifest.get('tools'):
        return False
    exported, synced = _json(root/MARKER).get('hashes') or {}, _json(root/STATE).get(RECORD) or {}
    if any(found[name] not in (latest[name], exported.get(name), synced.get(name)) and not _upgraded_here(root, name)
           for name in TEMPLATES):
        return False
    return not pending(root)  # (its first checkpoint commits exactly the files its export recorded)


def _upgraded_here(root, name):
    """Whether a sync's upgrade wrote `name` and nobody changed it since. Syncs before the state file kept RECORD
    left no hash, so their build.py looked like the user's own and was never upgraded again: a checkout extracted
    before a function split then failed every sync on the missing assembly of its new functions."""
    from .repository_sync import git
    try:
        if git(root, 'status', '--porcelain', '--', name).strip():
            return False
        return UPGRADED in git(root, 'log', '-1', '--format=%B', '--', name).decode('utf-8', errors='replace')
    except Exception:
        return False


def _gba_outdated(root, manifest, script):
    """A Game Boy Advance export from before ByteMatch support: its build.py has no `targets`, its manifest no `seg`/`vram`
    and it has no objdiff.json, so a sync could neither read it nor report its progress."""
    from .rebuildable_repository import MARKER, pending
    from .repository_sync import STATE
    functions = manifest.get('functions')
    if not isinstance(functions, list) or not script.is_file():
        return False
    latest, found = _digest(_template('build.py', 'gba')), _digest(script)
    stale = any(not isinstance(f, dict) or not {'seg', 'vram'} <= f.keys() for f in functions) or not (root/'objdiff.json').is_file()
    if found == latest and not stale:
        return False
    exported, synced = _json(root/MARKER).get('hashes') or {}, _json(root/STATE).get(RECORD) or {}
    if found not in (latest, exported.get('build.py'), synced.get('build.py')):
        return False  # (somebody edited it: it is theirs)
    return not pending(root)


def _upgrade_gba(root, stage, command, log):
    from ..consoles.gba.export import migrate_export
    from .repository_sync import inside
    manifest = _json(stage/'build.json')
    names = {'build.py', 'build.json', 'objdiff.json'}
    before = {name: (stage/name).read_bytes() if (stage/name).is_file() else None for name in names}
    target = inside(stage, manifest['image'])
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(inside(root, manifest['image']), target)
    log('Updating this repository so its progress can be reported to ByteMatch, and checking it rebuilds the game…')
    shutil.copyfile(_template('build.py', 'gba'), stage/'build.py')
    migrate_export(stage, manifest)
    code, text = command(stage, [hostenv.console_python(), 'build.py'], log)
    if code:
        for name, data in before.items():
            if data is None:
                (stage/name).unlink(missing_ok=True)
            else:
                (stage/name).write_bytes(data)
        log('Kept the previous build.py: the current one did not rebuild this game. ' + text[-800:])
        return set()
    return names


def upgrade(root, stage, command, log):
    """Put the current build in `stage`, a copy of `root`, when `root`'s is outdated and the copy still rebuilds the
    original. The names of the files written, or none with the stage as it was."""
    if not outdated(root):
        return set()
    if platform_of(root) == 'gba':
        return _upgrade_gba(root, stage, command, log)
    manifest = _json(stage/'build.json')
    names = {*TEMPLATES, 'requirements.txt', 'build.json'}
    before = {name: (stage/name).read_bytes() if (stage/name).is_file() else None for name in names}
    for image in {manifest['image'], manifest.get('cartridge', {}).get('image', manifest['image'])}:
        from .repository_sync import inside
        target = inside(stage, image)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(inside(root, image), target)
    log('Updating this repository to the current standalone build, and checking it rebuilds the game…')
    for name in TEMPLATES:
        shutil.copyfile(_template(name), stage/name)
    (stage/'requirements.txt').write_text(export.standalone_requirements(), encoding='utf-8')
    refresh(stage, log)
    code, text = command(stage, [hostenv.console_python(), 'build.py'], log)
    if code:
        for name, data in before.items():
            if data is None:
                (stage/name).unlink(missing_ok=True)
            else:
                (stage/name).write_bytes(data)
        log('Kept the previous build.py: the current one did not rebuild this game. ' + text[-800:])
        return set()
    return names


def refresh(stage, log=lambda message: None):
    """Pin every compiler build.json names that a machine without decompdecomp can download. Whether it changed."""
    if not standalone(stage):
        return False
    path = stage/'build.json'
    manifest = _json(path)
    if manifest.get('platform') != 'n64':
        return False
    tools = export.standalone_tools(manifest)
    used = {item.get('toolchain') for item in (manifest.get('compiler') or {}, *(manifest.get('compiler_ranges') or ()),
                                               *(manifest.get('function_compilers') or {}).values())}
    if missing := sorted(name for name in used if name and name not in tools):
        log('Not downloadable, so functions built with these still need decompdecomp: ' + ', '.join(missing))
    if manifest.get('tools') == tools:
        return False
    manifest['tools'] = tools
    path.write_text(json.dumps(manifest, indent=1) + '\n', encoding='utf-8')
    return True
