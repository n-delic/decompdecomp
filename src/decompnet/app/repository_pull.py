"""Review freshly fetched origin commits before updating a linked checkout."""
import hashlib
import json
from pathlib import Path

from ..network import NetworkError
from . import (
    bytematch,
    rebuildable_repository,
    repository_operations,
    repository_progress,
    repository_pull_generated,
    repository_pull_progress,
    repository_pull_rebuild,
    repository_push,
    repository_sync,
    saves,
)
from .repository_git import git


def run(net, slug, folder, log, *, review=''):
    root = repository_push.checkout(net, slug, folder)

    def destination():
        return (*repository_push.destination(root), git(root, 'remote', 'get-url', 'origin'))

    branch, ref, url = selected = destination()
    check = getattr(log, 'check_cancel', lambda: None)
    with repository_operations.push(root, slug, log, check, label='Pulling from origin') as output:
        if repository_push.checkout(net, slug, folder) != root or destination() != selected:
            raise NetworkError('The checkout, branch or origin changed while queued. Review the pull again.')
        head = git(root, 'rev-parse', 'HEAD')
        tracking = 'refs/remotes/origin/' + ref.removeprefix('refs/heads/')
        output.progress({'phase': 'Fetching the selected branch from origin', 'queued': False})
        output('Fetching the selected branch from origin…')
        git(root, 'fetch', '--no-tags', '--refmap=', '--', 'origin', '+' + ref + ':' + tracking,
            error='Could not fetch this branch from origin. Check that the branch exists and your Git credentials work.')
        target = git(root, 'rev-parse', tracking)
        check()
        if destination() != selected or git(root, 'rev-parse', 'HEAD') != head:
            raise NetworkError('The branch or origin changed during fetch. Review the pull again.')
        ahead, behind = map(int, git(root, 'rev-list', '--left-right', '--count', head + '...' + target).split())
        name = 'origin/' + ref.removeprefix('refs/heads/')
        token = hashlib.sha256(json.dumps([str(root), branch, ref, url, head, target]).encode()).hexdigest()
        if review and review != token:
            # The same checkout, branch and origin: only commits moved (an automatic sync committed, or origin got a
            # push) while this waited. Pull what is there now; the merge below resolves both sides as it would have.
            output('Local or remote commits changed since your review; pulling the current state instead.')
        commits = f'{behind} commit' + ('s' if behind != 1 else '')
        if review and behind:
            message = _apply(net, slug, root, head, target, ahead, name, commits, destination, selected, output, check)
        elif behind and ahead:
            local = f'{ahead} local-only commit' + ('s' if ahead != 1 else '')
            message = f'{name} has {commits} to pull and this branch has {local}. Merging keeps both histories and uses saved match and score records to resolve compatible progress changes.'
        else:
            message = f'{commits} available from {name}.' if behind else f'No incoming commits from {name}.'
        local_progress = behind and not review and _has_local_progress(net, slug, root)
        if local_progress:
            message += ' Pull will save eligible local progress in a local commit and merge it with origin.'
        output(message)
        return {'message': message, 'status': repository_push.describe(root, branch, ref),
                'pull_review': {'token': token, 'count': behind, 'merge': bool(ahead or local_progress)} if behind and not review else None}


def _dirty(root):
    return git(root, 'status', '--porcelain', '--untracked-files=no')


def _has_local_progress(net, slug, root):
    return repository_progress.linked_checkout(net, slug, root) and bool(_dirty(root))


def _drop_sync_notes(root, head, output):
    """Restore a sync state that only gained the last run's rejections: an earlier build sync that added nothing left it
    uncommitted (1,509 of them, from a build.py that could not run), and every pull then stopped on that one file."""
    name = repository_sync.STATE
    if not git(root, 'diff', '--name-only', head, '--', name):
        return
    try:
        old = json.loads(repository_sync.git(root, 'show', f'{head}:{name}'))
        new = json.loads(repository_sync.inside(root, name).read_bytes())
    except (OSError, ValueError):
        return
    if repository_sync.only_notes_differ(old, new):
        git(root, 'checkout', head, '--', name)
        output(f'Restored {name}: an earlier build sync had only noted which matches it left out.')


def _check_checkout(root):
    for state in ('MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply', 'sequencer'):
        path = Path(git(root, 'rev-parse', '--path-format=absolute', '--git-path', state))
        if path.exists():
            raise NetworkError('Finish the Git operation already in progress before pulling from origin.')
    if git(root, 'diff', '--cached', '--name-only'):
        raise NetworkError('Commit or stash tracked changes already staged in the checkout before pulling.')


def _changed_paths(root, *revisions):
    raw = repository_sync.git(root, 'diff', '--name-only', '--no-renames', '-z', *revisions)
    return set(filter(None, raw.decode(errors='surrogateescape').split('\0')))


def _checkpoint(net, slug, root, head, target, branch, output):
    _drop_sync_notes(root, head, output)
    output('Checking local saved progress before merging…')
    files, paths, _ = repository_progress.snapshot(net, slug, root, output, allow_unrelated_edits=True)
    # Unrelated untracked files can stay local. Git still checks for collisions when applying the merge.
    # A tracked deletion already made upstream can also be checkpointed, including old flat save files.
    changed = _changed_paths(root, head)
    paths = files.keys() | {path for path in paths - files.keys() if not repository_sync.inside(root, path).exists()}
    if changed - paths:
        upstream = set(filter(None, git(root, 'ls-tree', '-r', '--name-only', '-z', target).split('\0')))
        deleted = set(filter(None, git(root, 'diff', '--name-only', '--no-renames', '--diff-filter=D', '-z',
                                       head).split('\0')))
        paths |= deleted - upstream
    commit = repository_progress.commit_snapshot(
        root, files, paths, output, expected_head=head, expected_branch=branch,
        message='Save local decompilation progress before pulling from origin')
    if commit != head:
        output('Saved local decompilation progress in a local commit.')
    return commit, changed - paths


def _apply(net, slug, root, head, target, ahead, name, commits, destination, selected, output, check):
    linked = repository_progress.linked_checkout(net, slug, root)
    if not linked:
        return _merge(net, slug, root, head, target, ahead, name, commits, destination, selected, output, check)
    lock = net.progress._project_lock(slug)
    if not lock.acquire(False):
        output.progress({'phase': 'Waiting for the project to finish saving progress'})
        output('Waiting for the project to finish saving progress…')
        while not lock.acquire(timeout=.2):
            check()
    try:
        check()
        return _merge(net, slug, root, head, target, ahead, name, commits, destination, selected, output, check,
                      linked=True)
    finally:
        lock.release()


def _merge(net, slug, root, head, target, ahead, name, commits, destination, selected, output, check, *, linked=False):
    if destination() != selected or git(root, 'rev-parse', 'HEAD') != head:
        raise NetworkError('The branch or origin changed while waiting. Review the pull again.')
    _check_checkout(root)
    checkpoint = False
    local_edits = _changed_paths(root, head)
    if linked and local_edits:
        local, local_edits = _checkpoint(net, slug, root, head, target, 'refs/heads/' + selected[0], output)
        checkpoint = local != head
        head = local
        if _changed_paths(root, head) - local_edits or destination() != selected:
            raise NetworkError('The checkout changed while saving progress. Review the pull again.')
    if ahead or checkpoint:
        phase = f'Checking whether {commits} from {name} can merge'
        output.progress({'phase': phase, 'queued': False})
        output(phase + '…')
        try:
            prepared = repository_pull_rebuild.prepare(net, slug, root, head, target, output, check) if linked else None
            verified = prepared is not None
            if not verified:
                preview = git(
                    root, 'merge-tree', '--write-tree', '--name-only', '-z', head, target, merge_preview=True,
                    error='Git could not check the merge. Use Git 2.38 or newer and check that both branches share a history.')
                taken = linked and _generated(net, slug, root, head, target, preview)
                output.progress({'phase': 'Comparing saved matches and best attempts', 'queued': False})
                prepared = repository_pull_progress.prepare(net, slug, root, head, target, preview, check, output,
                                                            taken=taken or None)
                if taken and prepared:
                    commit = repository_pull_generated.rebuild(net, slug, root, head, target, prepared[0], output, check)
                    prepared, verified = (commit, prepared[1]), True
        except repository_pull_progress.NeedsReview as exc:
            saved = ('Your progress is saved in a local commit.' if checkpoint
                     else 'Your local branch still contains your saved work.')
            raise NetworkError(f'Some changes need manual review before merging {name}. {saved}\n{exc}') from None
        check()
        if not prepared:
            # Apply the already previewed tree with the same safe fast-forward used for resolved merges.
            prepared = repository_pull_progress.commit_merge(
                root, head, target, preview[1].split(b'\0', 1)[0].decode('ascii'), {}, {}, check,
                message=f'Merge {name}'), 0
        if (destination() != selected or git(root, 'rev-parse', 'HEAD') != head
                or _changed_paths(root, head) - local_edits):
            raise NetworkError('The branch, origin or tracked files changed during the merge check. Review the pull again.')
        output.progress({'phase': f'Merging {commits} from {name}', 'queued': False})
        check()
        commit, resolved = prepared
        _apply_tree(root, head, commit, output, regenerated=verified)
        message = f'Merged {commits} from {name}. Both histories are saved in a local merge commit.'
        if verified:
            message += ' The rebuilt game matched the original byte for byte.'
        if resolved:
            message += f' Chose the best saved progress for {resolved} function' + ('.' if resolved == 1 else 's.')
    else:
        output.progress({'phase': f'Applying {commits} from {name}', 'queued': False})
        output(f'Applying {commits} from {name}…')
        check()
        _apply_tree(root, head, target, output)
        message = f'Pulled {commits} from {name}.'
    return message


def _generated_file(path):
    return (path in rebuildable_repository.BUILD_FILES and path != 'README.md') or path == bytematch.WORKFLOW_PATH


def _generated(net, slug, root, head, target, preview):
    """Conflicting build files the sync regenerates, when they are the only conflicts outside the save."""
    clean, payload = preview
    if clean:
        return None
    parts = payload.split(b'\0')[1:]
    conflicts = set()
    for part in parts:
        if not part:
            break
        conflicts.add(part.decode('utf-8', errors='surrogateescape'))
    relative = saves.default_folder(net, slug).resolve().relative_to(root).as_posix()
    prefix = '' if relative == '.' else relative + '/'
    return repository_pull_generated.generated(root, head, target, conflicts, prefix)


def _apply_tree(root, head, target, output, *, regenerated=False):
    _check_checkout(root)
    if git(root, 'rev-parse', 'HEAD') != head:
        raise NetworkError('Local commits changed before the pull could be applied. Review the pull again.')
    edits = _changed_paths(root, head)
    incoming = _changed_paths(root, head, target)
    if regenerated and (stale := {path for path in edits & incoming if _generated_file(path)}):
        # The merge rebuilt these from both sides' matches and checked the game byte for byte; the copies in the
        # checkout are only the last build sync's uncommitted output. Every N64 pull with a sync since the last
        # commit stopped on build.json, objdiff.json, the sync state and the ByteMatch workflow.
        git(root, 'checkout', head, '--', *sorted(stale))
        output(f'Replaced {len(stale)} uncommitted generated build files with the verified merge\'s.')
        edits -= stale
    if overlap := edits & incoming:
        paths = ', '.join(json.dumps(path) for path in sorted(overlap)[:8])
        raise NetworkError(f'The pull would replace local edits in {paths}. Your edits are still in the checkout. '
                           'Save a copy of those files before replacing them with the repository versions.')
    if edits:
        output(f'Keeping local edits in {len(edits)} tracked files.')
    git(root, 'merge', '--ff-only', '--no-autostash', '--no-overwrite-ignore', target,
        error='The pull could not update the checkout. Check for local files in the way and try again. '
              'Any saved progress commit is still available locally.')
