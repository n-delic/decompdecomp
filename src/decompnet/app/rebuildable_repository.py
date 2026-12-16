"""Verified source repositories with portable app progress; game-derived files stay local."""
import json
import re
import shutil
import tempfile
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from ..network import NetworkError
from ..rom.export import BUILD_STEPS, OLD_BUILD_STEP, ExportError
from ..rom.export_process import progress_step
from ..rom.generated_cleanup import clear_generated
from . import bytematch, repository_sync, saves

MARKER = 'decompdecomp-repository.json'
# A saved repository's own words at its root (a provenance notice, its agents' rules, a license) are public and stay
# as written when it's upgraded: an N64 save tracking NOTICE.md was refused ("Untrack game/private files"), and its
# hand-written AGENTS.md would then have collided with the export's own.
KEPT_DOCS = ('AGENTS.md', 'NOTICE.md', 'CONTRIBUTING.md', 'LICENSE', 'LICENSE.md', 'LICENSE.txt')
BUILD_FILES = frozenset({'build.py', 'build.json', 'export_entry.py', 'splat.yaml', 'symbol_addrs.txt',
                         'reloc_addrs.txt', 'objdiff.json', 'functions.cfg', 'README.md', 'requirements.txt',
                         repository_sync.STATE, MARKER})
# Splat writes these alongside the extraction, outside the Git allowlist.
EXTRACTED_SYMBOLS = frozenset({'undefined_funcs_auto.txt', 'undefined_syms_auto.txt'})
ROOT_FILES = BUILD_FILES | frozenset({'.gitignore', *KEPT_DOCS})


@contextmanager
def _staging_directory(parent, log):
    """Remove the private staging tree even if a file manager adds metadata during cleanup."""
    path = Path(tempfile.mkdtemp(prefix='.decomp-repository-', dir=parent))
    try:
        yield path
    finally:
        clear_generated(path, log)


def full(root):
    return bool(root and (root/'build.json').is_file() and (root/'build.py').is_file()
                and (root/'progress'/saves.MANIFEST).is_file())


def moved_config(root) -> dict:
    """A project's settings once its progress lives in the full repository at `root`."""
    target = Path(root)/'progress'
    return {'progress_folder': str(target), 'save_folder': str(target), 'repository_sync_folder': str(root)}


def interrupted(folder):
    """The repository root, when `folder` was a flat progress save upgraded in place whose project still points at
    it: its files moved under progress/ but the setting that follows them was never written (an upgrade that stopped
    between the two). None otherwise."""
    folder = Path(folder)
    if (folder/saves.MANIFEST).is_file() or not (folder/MARKER).is_file():return None
    return folder if full(folder) else None


def follow(net, slug, path, log=lambda line:None):
    """The progress folder to use from `path`: where an interrupted upgrade moved it (pointing the project there
    first), else `path` itself. Commit used to work this out from the old folder and put it back in the settings
    before a sync moved it again."""
    if (root := interrupted(path)) is None:return path
    moved = moved_config(root)
    net._update_cfg(slug, lambda cfg: cfg.update(**moved), synchronize=False)
    log(f'Saved progress moved to {moved["progress_folder"]} with its repository; following it.')
    return Path(moved['progress_folder'])


def public(name):
    path = Path(name)
    if path.is_absolute() or '..' in path.parts:return False
    if len(path.parts) == 1:return name in ROOT_FILES
    if name == bytematch.WORKFLOW_PATH:return True
    if path.parts[0] == 'src':return path.suffix in ('.c', '.cpp', '.h')
    if path.parts[0] == 'include':return path.suffix in ('.h', '.inc')
    if path.parts[0] == 'progress':
        rest = path.relative_to('progress')
        # data.json and data/: the game's data in C (app/data_saves.py)
        # playthroughs.json and playthrough/: controller scripts (app/playthrough_saves.py)
        return (str(rest) in (*saves.TOP_FILES, 'README.md', 'decompdecomp-progress.svg', 'decompdecomp-function-map.svg', 'data.json', 'playthroughs.json') or
                len(rest.parts) == 2 and rest.parts[0] in ('src', 'best', 'include', 'data', 'playthrough')
                and rest.suffix == ('.h' if rest.parts[0] == 'include' else '.json' if rest.parts[0] == 'playthrough' else '.c'))
    return False


def ignore():
    # An allowlist protects unrecognized ROM extensions and arbitrary extraction folders too.
    root = '\n'.join('!/'+name for name in sorted(ROOT_FILES) if name != '.gitignore')
    return ('# Full decompilation repository: game images and extracted data stay local.\n/*\n!/.gitignore\n'+root+
            '\n!/.github/\n/.github/*\n!/.github/workflows/\n/.github/workflows/*\n!/.github/workflows/progress.yml\n'
            '!/src/\n/src/**\n!/src/**/\n!/src/**/*.c\n!/src/**/*.cpp\n!/src/**/*.h\n'
            '!/include/\n/include/**\n!/include/**/\n!/include/**/*.h\n!/include/**/*.inc\n'
            '!/progress/\n/progress/*\n!/progress/decompdecomp.json\n!/progress/notes.json\n!/progress/verification.json\n!/progress/README.md\n'
            '!/progress/decompdecomp-progress.svg\n!/progress/decompdecomp-function-map.svg\n!/progress/src/\n/progress/src/*\n!/progress/src/*.c\n'
            '!/progress/best/\n/progress/best/*\n!/progress/best/*.c\n!/progress/include/\n'
            '/progress/include/*\n!/progress/include/*.h\n!/progress/data.json\n!/progress/data/\n'
            '/progress/data/*\n!/progress/data/*.c\n!/progress/playthroughs.json\n!/progress/playthrough/\n'
            '/progress/playthrough/*\n!/progress/playthrough/*.json\n')


def pending(root):
    from .repository_git import git
    head = git(root, 'rev-parse', '--verify', '--quiet', 'HEAD', missing=True)
    return not head or MARKER not in git(root, 'ls-tree', '-r', '--name-only', 'HEAD', '--', MARKER).splitlines()


def files(root):
    """Only declared source/configuration and manifest-owned progress may enter a checkpoint."""
    marker = root/MARKER
    if not marker.is_file() or not pending(root):return {}
    record = json.loads(marker.read_text(encoding='utf-8'))
    names = record.get('files', [])
    if not isinstance(names, list) or any(not isinstance(name, str) or not public(name) for name in names):
        raise NetworkError('Invalid rebuildable repository file list. No files were committed.')
    captured = {}
    for name in names:
        if name.startswith('progress/'):continue
        path = repository_sync.inside(root, name)
        # README.md carries the live progress summary (save_readme._update_root), so it may change after the export.
        if not path.is_file() or (name not in (MARKER, 'README.md') and repository_sync.digest(path) != record.get('hashes', {}).get(name)):
            raise NetworkError('Generated build file changed before its first checkpoint: '+name+'. Review it before retrying.')
        captured[name] = path.read_bytes()
    return captured


def retired(root):
    marker = root/MARKER
    if not marker.is_file() or not pending(root):return set()
    names = json.loads(marker.read_text(encoding='utf-8')).get('retired', [])
    # Only paths formerly owned by a flat portable progress save can be retired.
    if any(not isinstance(name, str) or not public('progress/'+name) for name in names):
        raise NetworkError('Invalid retired progress file list. No files were committed.')
    return set(names)


COUNT = re.compile(r'(?m)^[\d,]+ of [\d,]+ functions are C that ')


def refresh(net, slug, root, log):
    """Before the first commit, export again when there are matches the build doesn't have: it is generated with the
    repository, often minutes after the game is imported, and was then committed as it was, without any C. An edited
    build, or an export that doesn't work, leaves the earlier verified build to be committed. Whether it changed."""
    if not full(root) or not (root/MARKER).is_file() or not pending(root):return False
    manifest = json.loads((root/'build.json').read_text(encoding='utf-8'))
    if not isinstance(manifest.get('functions'), list):return False
    proj = net.project_row(slug)
    matched = net.project_store(slug).one(
        "SELECT COUNT(*) n FROM functions WHERE project_id=? AND status='matched' AND matched_source IS NOT NULL "
        "AND matched_source!=''", proj['id'])['n']
    if sum(bool(f.get('c')) for f in manifest['functions']) >= matched:return False
    record = json.loads((root/MARKER).read_text(encoding='utf-8'))
    hashes = record.get('hashes') or {}
    if any(name != 'README.md' and repository_sync.digest(repository_sync.inside(root, name)) != value
           for name, value in hashes.items()):
        return False  # (files() says which one changed)
    try:
        _export_again(net, slug, root, record, hashes, log)
    except (NetworkError, ExportError) as error:
        log(f'Kept the build made when this repository was created; a later build sync can add its matches. {error}')
        return False
    return True


def _export_again(net, slug, root, record, hashes, log, carry=None):
    net.progress.sync(slug, force=True, logger=log)
    if net.progress.errors.get(slug):raise NetworkError(net.progress.errors[slug])
    proj = net.project_row(slug)
    with _staging_directory(root.parent, log) as temporary:
        stage = Path(temporary)/'tree'
        log('Adding the matches made since this repository was created, and verifying the rebuild against your game…')
        with net.progress.view():
            result = net.console(proj).export_project(net, slug, stage, log=log)
        if not result.get('identical'):
            raise NetworkError('The new export did not reproduce the original game bytes. '+str(result.get('log', ''))[-800:])
        getattr(log, 'check_cancel', lambda: None)()
        kept = carry(stage) if carry else set()
        bytematch.write_workflow(stage, json.loads((stage/'build.json').read_text(encoding='utf-8')), slug)
        # The repository's own documents stay; only what its README says about the build follows the export.
        count = COUNT.search((stage/'README.md').read_text(encoding='utf-8'))
        for name in ('README.md', '.gitignore', *KEPT_DOCS):
            if (root/name).is_file() and not (root/name).is_symlink():
                shutil.copyfile(root/name, stage/name)
        readme = (stage/'README.md').read_bytes().decode('utf-8')
        newline = '\r\n' if '\r\n' in readme else '\n'
        if count:readme = COUNT.sub(lambda _: count[0], readme, count=1)
        if (stage/'requirements.txt').is_file():
            readme = readme.replace(OLD_BUILD_STEP, BUILD_STEPS.replace('\n', newline))
        (stage/'README.md').write_bytes(readme.encode('utf-8'))
        managed = {p.relative_to(stage).as_posix(): repository_sync.digest(p) for p in (stage/'src').rglob('*')
                   if p.suffix in ('.c', '.cpp') and p.relative_to(stage).as_posix() not in kept}
        (stage/repository_sync.STATE).write_text(json.dumps({'format':1, 'owned':managed, 'accepted':[], 'verified_build':True}, indent=1)+'\n', encoding='utf-8')
        generated = {p.relative_to(stage).as_posix() for p in stage.rglob('*')
                     if p.is_file() and p.relative_to(stage).parts[0] not in ('build', 'progress')}
        if any(p.is_symlink() for p in stage.rglob('*')):
            raise NetworkError('The new export contains symbolic links.')
        names = sorted(name for name in generated if public(name) and name != MARKER)
        saved = [name for name in record.get('files', []) if name.startswith('progress/')]
        (stage/MARKER).write_text(json.dumps({**record, 'files': sorted({*names, *saved, MARKER}),
            'hashes': {name: repository_sync.digest(stage/name) for name in names}}, indent=1)+'\n', encoding='utf-8')
        # Files the last export wrote are replaced, or removed when this one no longer has them. Extracted files
        # aren't recorded: keep a local copy of any that differ, as prepare does.
        removed = {name for name in hashes if name.startswith(('src/', 'include/')) and name not in generated}
        files, baseline, backup = set(removed), {}, Path('.decomp-extraction-backups')/uuid4().hex
        for name in sorted({*generated, *removed, MARKER}):
            target = repository_sync.inside(root, name)
            baseline[name] = previous = repository_sync.digest(target)
            if name in removed or previous == repository_sync.digest(stage/name):
                continue
            if target.exists() and name not in hashes and name not in (MARKER, 'README.md'):
                if previous is None or public(name):
                    raise NetworkError('It would replace an existing file: '+name+'.')
                copy = stage/backup/name
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(target, copy)
                files.add((backup/name).as_posix())
            files.add(name)
        repository_sync.publish(root, stage, files, baseline, log)
    log(f'The build now has {result.get("matched", len(managed))} function(s) in C.')
    return files


def boundaries_behind(net, slug, root):
    """How many of the app's matches have no function in the repository's build: the app split or moved function
    boundaries after the build was exported (a 31 KB "function" of an N64 game later cut into dozens), and the build
    sync, which only replaces a function's C, skipped every one of them as having no repository boundary."""
    try:
        manifest = json.loads((Path(root)/'build.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return 0
    places = {(f.get('vram'), f.get('rom')) for f in manifest.get('functions') or []}
    vrams = {vram for vram, _ in places}
    proj = net.project_row(slug)
    rows = net.project_store(slug).all(
        "SELECT vram, rom_offset FROM functions WHERE project_id=? AND status='matched' AND matched_source IS NOT NULL "
        "AND matched_source!=''", proj['id'])
    return sum(1 for row in rows if (row['vram'], row['rom_offset']) not in places
               and not (row['rom_offset'] is None and row['vram'] in vrams))


def reexport(net, slug, root, log):
    """Export a committed repository's build again, with the app's current function boundaries, and commit it.

    Only build files the sync manages, or that are unchanged since they were committed, are replaced (Git keeps
    every earlier version). C committed by hand, which the sync doesn't own, is kept: its function keeps its C in
    the new build where its boundary is unchanged, and the whole image must still rebuild byte for byte, or nothing
    changes. Returns the new commit, or None when nothing changed."""
    from .. import hostenv
    from . import repository_git, repository_operations, repository_sync_build
    root = Path(root)
    check = getattr(log, 'check_cancel', None) or (lambda: None)
    with repository_operations.push(root, slug, log, check, label='Exporting the build with new function boundaries',
                                    background=True) as output:
        blocking = lambda paths: any(repository_sync._build_path(p) for p in paths)
        repository_sync.keep_existing(root, blocking, output)  # (as the sync does: nothing left behind is lost)
        repository_sync.checkout(root, blocking=blocking)
        head = repository_sync.git(root, 'rev-parse', 'HEAD')
        tracked = [p for p in filter(None, repository_sync.git(root, 'ls-files', '-z').decode().split('\0'))
                   if repository_sync._build_path(p)]
        state = json.loads((root/repository_sync.STATE).read_text(encoding='utf-8')) if (root/repository_sync.STATE).is_file() else {}
        owned = state.get('owned') or {}
        old = json.loads((root/'build.json').read_text(encoding='utf-8'))
        # Every tracked build file is clean (checkout above): replacing one loses nothing Git doesn't keep.
        hashes = {name: repository_sync.digest(repository_sync.inside(root, name)) for name in tracked}
        hand = {f['c']: f for f in old.get('functions', []) if f.get('c') and f['c'] not in owned}

        def carry(stage):
            manifest = json.loads((stage/'build.json').read_text(encoding='utf-8'))
            by_place = {(f['vram'], f['rom']): f for f in manifest['functions']}
            kept = set()
            for relative, before in hand.items():
                fn = by_place.get((before['vram'], before['rom']))
                if fn is None:
                    raise NetworkError(f'{relative} was written by hand for a function whose boundary changed. '
                                       'Move its C to the new function, then sync again.')
                if fn.get('c') == relative and repository_sync.digest(stage/relative) == repository_sync.digest(root/relative):
                    continue
                if fn.get('c') and fn['c'] != relative:
                    continue  # (the app has its own match for it now)
                target = repository_sync.inside(stage, relative)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(repository_sync.inside(root, relative), target)
                fn['c'], fn['own'] = relative, before.get('own') or {}
                kept.add(relative)
            for name in tracked:  # (headers hand-written C includes)
                if name.startswith('include/') and not (stage/name).exists():
                    (stage/name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(repository_sync.inside(root, name), stage/name)
            if kept:
                (stage/'build.json').write_text(json.dumps(manifest, indent=1)+'\n', encoding='utf-8')
                output('Rebuilding the whole image with the C written by hand kept…')
                code, text = repository_sync.command(stage, [hostenv.console_python(), 'build.py'], output)
                if code:
                    raise NetworkError('The build with the hand-written C kept did not build. Nothing was changed.\n'+text[-800:])
                repository_sync_build.verify_image(stage, manifest, repository_sync.inside)
            return kept

        record = json.loads((root/MARKER).read_text(encoding='utf-8')) if (root/MARKER).is_file() else {}
        files = _export_again(net, slug, root, record, hashes, output, carry=carry)
        if repository_sync.git(root, 'rev-parse', 'HEAD') != head:
            raise NetworkError('The checkout changed during the export. Retry after its edits finish.')
        # (the game's own extracted files the export also wrote stay local, as Git's ignore list says)
        files = {name for name in files if repository_sync._build_path(name) and (public(name) or name in hashes)}
        commit = repository_git.commit_files(root, files, output,
            'Export the build again with the current function boundaries\n\n'
            'Matches whose function the app split or moved had no place in the earlier build. The whole image '
            'rebuilt identically.')
        return None if commit == head else commit


def own_build(cfg, root):
    """Whether `root` is the build repository this project already syncs its matches into."""
    linked = cfg.get('repository_sync_folder')
    return bool(linked and Path(linked).expanduser().resolve() == root.resolve() and saves.build_checkout(root) == root)


def adopt(net, slug, root, log):
    """Give the project's own build repository the progress/ folder it lacks, and save there from now on.

    A repository exported before progress was versioned with it (an N64 game whose progress stayed in an ignored
    folder inside its repository) already has the whole build, kept current by the build sync: exporting again would
    replace committed source. The old progress folder is left as it is."""
    target = root/saves.SAVE_FOLDER
    if target.is_symlink() or (target.exists() and (not target.is_dir() or any(target.iterdir()))):
        raise NetworkError(f'{target} already exists without this project\'s saved progress. Move it away, then retry. No files were changed.')
    probe = f'{saves.SAVE_FOLDER}/{saves.MANIFEST}'
    from .repository_git import git
    if git(root, 'check-ignore', '--', probe, missing=True):
        raise NetworkError(f'The .gitignore in {root} ignores {saves.SAVE_FOLDER}/. Allow that folder, then retry. No files were changed.')
    log(f'{root.name} already has the rebuildable build. Adding this project\'s saved progress as {saves.SAVE_FOLDER}/…')
    with net.progress.batch(slug, logger=log):
        if net.progress.errors.get(slug):raise NetworkError(net.progress.errors[slug])
        with _staging_directory(root.parent, log) as temporary:
            stage = temporary/saves.SAVE_FOLDER
            saved, _ = saves._render(net, slug, stage, chosen=True)
            if not saves._publish(stage, saved, chosen=True):
                raise NetworkError('Progress changed while preparing its source repository. Retry.')
            getattr(log, 'check_cancel', lambda: None)()
            if target.exists():target.rmdir()
            stage.rename(target)
        net._update_cfg(slug, lambda cfg: cfg.update(**moved_config(root)), synchronize=False)
    return target


def prepare(net, slug, path, root, log):
    """Build privately, then publish without replacing Git history or unrelated local files."""
    if full(root):return root/'progress'
    proj = net.project_row(slug)
    cfg = net.cfg(proj)
    if root and path.resolve() != root.resolve():
        if own_build(cfg, root):return adopt(net, slug, root, log)
        raise NetworkError(f'The progress folder {path} is inside {root}, which already belongs to another repository. '
                           'Choose its root or a separate destination.')
    local_progress = (Path(proj['root'])/saves.SAVE_FOLDER).resolve()
    destination = root or (path if path.resolve() != local_progress and (cfg.get('save_folder') or cfg.get('progress_folder')) else Path(proj['root'])/'source')
    destination = destination.expanduser().resolve()
    if root and repository_sync.git(root, 'diff', '--cached', '--name-only').strip():
        raise NetworkError('Commit or unstage existing staged files before upgrading this repository.')
    if root:
        tracked = repository_sync.git(root, 'ls-files', '-z').decode().split('\0')
        private = [name for name in tracked if name and not public(name) and not public('progress/'+name)]
        if private:
            raise NetworkError('Untrack game/private files before upgrading this repository: '+', '.join(private[:8])+'. No files were changed.')
    # Read external contributions through the normal verifier before exporting them.
    net.progress.sync(slug, force=True, logger=log)
    if net.progress.errors.get(slug):raise NetworkError(net.progress.errors[slug])
    destination.parent.mkdir(parents=True, exist_ok=True)
    old = saves.split_files(saves._read_owned(destination)) if (destination/saves.MANIFEST).is_file() else {}
    for card in ('decompdecomp-progress.svg', 'decompdecomp-function-map.svg'):
        if old and (destination/card).is_file():
            old[card] = (destination/card).read_text(encoding='utf-8')
    baseline = {name: repository_sync.digest(repository_sync.inside(destination, name)) for name in old}
    with _staging_directory(destination.parent, log) as temporary:
        stage = Path(temporary)/'tree'
        log('Generating the complete source tree and verifying its rebuild against your game…')
        # The project lock and explicit sync above cover this stage. Avoid implicit
        # saved-folder scans from project lookups while producing the staged tree.
        proj = net.project_row(slug)
        with net.progress.view():
            result = net.console(proj).export_project(net, slug, stage, log=log)
        if not result.get('identical'):
            raise NetworkError('The rebuildable export did not reproduce the original game bytes. No repository was created or upgraded. '+str(result.get('log', ''))[-1200:])
        getattr(log, 'check_cancel', lambda: None)()
        progress_step(log, 5, "Saving the verified repository")
        progress = stage/'progress'
        saved, _ = saves._render(net, slug, progress, chosen=True)
        if not saves._publish(progress, saved, chosen=True):
            raise NetworkError('Progress changed while preparing its source repository. Retry.')
        managed = {str(p.relative_to(stage)): repository_sync.digest(p) for p in (stage/'src').rglob('*.c')}
        (stage/repository_sync.STATE).write_text(json.dumps({'format':1, 'owned':managed, 'accepted':[], 'verified_build':True}, indent=1)+'\n', encoding='utf-8')
        manifest = json.loads((stage/'build.json').read_text(encoding='utf-8')) if (stage/'build.json').is_file() else None
        bytematch.write_workflow(stage, manifest, slug)
        readme = stage/'README.md'
        readme.write_text(readme.read_text(encoding='utf-8')+'\n## Open in decompdecomp\n\nOpen this repository with **New project → Open a saved project** and supply your own game copy. '
                          'The `progress/` folder retains matches, drafts, names, notes, headers and compiler settings. '
                          'Build files and sources live at the repository root; ROMs and extracted files are excluded by `.gitignore`.\n', encoding='utf-8')
        ignore_path = repository_sync.inside(destination, '.gitignore')
        previous_ignore = ignore_path.read_text(encoding='utf-8') if ignore_path.is_file() else ''
        from .repository_setup import IGNORE, IGNORE_BEFORE_SPLIT
        for block in (IGNORE, IGNORE_BEFORE_SPLIT):
            if previous_ignore.startswith(block):previous_ignore = previous_ignore[len(block):]
        exclusions = '\n'.join(line for line in previous_ignore.splitlines() if not line.startswith('!') and line not in ('/*', '/src/*', '/best/*', '/include/*'))
        (stage/'.gitignore').write_text(ignore()+exclusions+'\n', encoding='utf-8')
        for name in KEPT_DOCS:
            mine = destination/name
            if mine.is_file() and not mine.is_symlink():
                shutil.copyfile(mine, stage/name)
        names = sorted(str(p.relative_to(stage)) for p in stage.rglob('*') if p.is_file() and public(str(p.relative_to(stage))))
        (stage/MARKER).write_text(json.dumps({'format': 1, 'files': sorted(set(names)|{MARKER}), 'hashes': {name:repository_sync.digest(stage/name) for name in names if not name.startswith('progress/')}, 'retired': sorted(set(old)-set(names))}, indent=1)+'\n', encoding='utf-8')
        if any(p.is_symlink() for p in stage.rglob('*')):
            raise NetworkError('Generated repository contains symbolic links. No files were published.')
        # Verification leaves disposable objects and binaries in build/. They are not
        # repository inputs, and may differ from an earlier export's build cache.
        generated = {str(p.relative_to(stage)) for p in stage.rglob('*')
                     if p.is_file() and p.relative_to(stage).parts[0] != 'build'}
        # The export supplies its own build instructions and verified extraction.
        # Keep previous copies outside the Git allowlist and publish the backups
        # in the same transaction so cancellation restores the original layout.
        backup_id = uuid4().hex
        backups = set()
        backup_locations = set()
        for name in sorted(generated):
            target = repository_sync.inside(destination, name)
            previous = repository_sync.digest(target)
            if target.exists() and name not in old and name != '.gitignore' and previous != repository_sync.digest(stage/name):
                if name in BUILD_FILES:
                    backup_folder = '.decomp-repository-backups'
                elif name in EXTRACTED_SYMBOLS or Path(name).parts[0] in ('asm', 'assets'):
                    backup_folder = '.decomp-extraction-backups'
                else:
                    backup_folder = None
                if previous is None or backup_folder is None:
                    raise NetworkError('Repository generation would replace an existing file: '+name+'. Its contents were preserved.')
                location = Path(backup_folder)/backup_id
                backup = (location/name).as_posix()
                copy = stage/backup
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(target, copy)
                if repository_sync.digest(copy) != previous:
                    raise NetworkError('A file changed while saving its local copy: '+name+'. Retry.')
                backups.add(backup)
                backup_locations.add(location.as_posix())
            baseline.setdefault(name, previous)
        destination.mkdir(parents=True, exist_ok=True)
        target = destination/'progress'
        # Old flat progress paths move under progress/, while .git and every unrelated file remain. Move them and
        # point the project at the new place as one step: a sync between the two (the config update's own, or an
        # autosave) read the old folder without its manifest and failed with "Restore progress/decompdecomp.json"
        # for good. The batch defers every sync of this project, then syncs once, in the new folder.
        with net.progress.batch(slug, logger=log):
            repository_sync.publish(
                destination, stage, generated | backups | old.keys(), baseline, log,
                progress=lambda done, total: progress_step(log, 5, "Publishing repository files", done=done, total=total),
            )
            net._update_cfg(slug, lambda current: current.update(**moved_config(destination)), synchronize=False)
    for location in sorted(backup_locations):
        log(f'Previous files saved locally in {location}.')
    log('Full rebuildable repository prepared. Game images and extracted data remain ignored.')
    return target
