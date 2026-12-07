"""Resolve conflicts in the build files a rebuildable repository's sync writes, then prove the merge rebuilds the game.

Two computers that both sync matches into the same rebuildable repository both rewrite its generated build files
(`build.json`, the sync state, the ByteMatch workflow, the C files the sync installed). Git sees those as conflicts
outside the progress folder, and a pull stopped asking for manual review even though nothing in them was written by
hand: an N64 save that was 15 commits ahead and 2 behind stopped on seven sync-installed C files and three build files.
Every one of them is regenerated from the saved progress, so the merge takes origin's copy, merges the progress folder
as usual, installs the local matches into origin's build again and keeps the result only if the rebuilt game is
identical to the original."""
import hashlib
import json
import shutil
import tempfile
from pathlib import Path

from ..network import NetworkError
from . import bytematch, rebuildable_repository, repository_sync
from .repository_git import git


def _blob(root, revision, path):
    return repository_sync.git(root, 'cat-file', 'blob', f'{revision}:{path}')


def _entry(root, revision, path):
    line = git(root, '--literal-pathspecs', 'ls-tree', revision, '--', path)
    if not line:
        return None
    meta, _ = line.split('\t', 1)
    mode, _, oid = meta.split()
    return mode, oid


def _owned(root, revision):
    try:
        return json.loads(_blob(root, revision, repository_sync.STATE)).get('owned') or {}
    except (NetworkError, ValueError, AttributeError):
        return {}


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def generated(root, head, target, conflicts, prefix):
    """The conflicting paths outside the save that a build sync writes, as origin's entries; None when any conflict
    outside the save is something else (a hand edit, a file the sync doesn't manage)."""
    outside = {path for path in conflicts if not path.startswith(prefix)}
    if not outside or not prefix:
        return None
    if any(not _entry(root, revision, rebuildable_repository.MARKER) for revision in (head, target)):
        return None
    owned = [_owned(root, revision) for revision in (head, target)]
    taken = {}
    for path in outside:
        if path in rebuildable_repository.KEPT_DOCS:
            return None
        if path not in rebuildable_repository.BUILD_FILES and path != bytematch.WORKFLOW_PATH:
            if not path.startswith('src/'):
                return None
            # A C file is the sync's only while each side still holds exactly what that side's sync wrote.
            for revision, files in zip((head, target), owned):
                entry = _entry(root, revision, path)
                if entry and (entry[0] != '100644' or files.get(path) != _digest(_blob(root, revision, path))):
                    return None
        taken[path] = _entry(root, target, path)
    return taken


def _merged_state(root, worktree, head, target):
    """Origin's sync record, plus the local sync's C files the merge kept byte for byte."""
    try:
        state = json.loads(_blob(root, target, repository_sync.STATE))
    except (NetworkError, ValueError):
        state = {'format': 1, 'owned': {}}
    try:
        local = json.loads(_blob(root, head, repository_sync.STATE))
    except (NetworkError, ValueError):
        local = {}
    owned = state.setdefault('owned', {})
    for path, digest in (local.get('owned') or {}).items():
        file = worktree/path
        if path not in owned and file.is_file() and repository_sync.digest(file) == digest:
            owned[path] = digest
    state['accepted'] = sorted(set(state.get('accepted', [])) | set(local.get('accepted', [])))
    return state


def _same_split(root, worktree):
    """Whether this computer's generated asm/ and assets/ (ignored by Git) fit the merged build: they came from
    splat.yaml, so only while the merge kept the same splat.yaml. Otherwise build.py extracts them again for the merged
    layout: the other computer's export split overlays this one did not and renamed 315 functions, and the local asm
    had none of those files (an N64 game's merge stopped on a missing .s)."""
    mine, merged = root/'splat.yaml', worktree/'splat.yaml'
    if not merged.is_file():
        return True
    return mine.is_file() and mine.read_bytes() == merged.read_bytes()


def covered(net, proj, root, target):
    """Whether every function origin's build compiles from C is matched in this project at the same address, so
    origin's tree holds no match this computer lacks. Another computer pushed an older export (its own build.py,
    splat.yaml and symbol names) that a newer N64 build's matches would not install into; every one of its 1,445
    matches was matched here, and keeping the local tree lost none of them."""
    try:
        manifest = json.loads(_blob(root, target, 'build.json'))
    except (NetworkError, ValueError):
        return False
    wanted = {fn['vram'] for fn in manifest.get('functions') or [] if fn.get('c')}
    if not wanted:
        return False
    rows = net.project_store(proj['id']).all(
        "SELECT vram FROM functions WHERE project_id=? AND status='matched'", proj['id'])
    return wanted <= {row['vram'] for row in rows}


def rebuild(net, slug, root, head, target, commit, report, check):
    """Install the project's matches into the merged build and rebuild it; return a commit with the reinstalled files,
    or raise NetworkError (the checkout is untouched) when the merged game differs from the original."""
    from . import repository_pull_progress as portable
    from . import repository_pull_rebuild
    proj = net.project_store(slug).one('SELECT * FROM projects WHERE slug=?', slug)
    report.progress({'phase': 'Reinstalling matches into the merged build', 'queued': False})
    report('Both computers rewrote generated build files. Taking origin\'s, reinstalling local matches and '
           'rebuilding the game to check every byte…')
    with tempfile.TemporaryDirectory(prefix='decomp-merged-build-') as directory:
        worktree, stage = Path(directory)/'merged', Path(directory)/'stage'
        git(root, 'worktree', 'add', '--detach', '--force', str(worktree), commit,
            error='Git could not stage the merged build for verification.')
        try:
            check()
            manifest = json.loads((worktree/'build.json').read_text(encoding='utf-8'))
            images = [manifest.get('image'), (manifest.get('cartridge') or {}).get('image')]
            for name in filter(None, images):
                source = repository_sync.inside(root, name)
                if source.is_file() and not (worktree/name).exists():
                    (worktree/name).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, worktree/name)
            if _same_split(root, worktree):
                for name in ('asm', 'assets'):
                    if (root/name).is_dir() and not (worktree/name).exists():
                        shutil.copytree(root/name, worktree/name)
            else:
                report('Origin\'s export has another layout; extracting its assembly from your copy of the game…')
            state = _merged_state(root, worktree, head, target)
            (worktree/repository_sync.STATE).write_text(json.dumps(state, indent=2) + '\n')
            check()
            try:
                files = repository_pull_rebuild._verify(worktree, stage, proj, net, None, report)
            except NetworkError:
                if not covered(net, proj, root, target):
                    raise
                files = None
            else:
                files.setdefault(repository_sync.STATE, (worktree/repository_sync.STATE).read_bytes())
        finally:
            git(root, 'worktree', 'remove', '--force', str(worktree))
    if files is None:
        report("Origin's build is an older export your matches no longer fit, and every match it holds is matched here "
               'at the same address: keeping this computer\'s verified build and recording origin\'s history.')
        return portable.commit_merge(root, head, target, f'{head}^{{tree}}', {}, {}, check,
                                     message="Merge origin, keeping this computer's verified build")
    return portable.commit_merge(root, head, target, f'{commit}^{{tree}}', {}, files, check,
                                 message='Merge origin progress and verify the rebuilt game byte for byte')
