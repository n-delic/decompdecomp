"""Open pull requests of the GitHub repository a project syncs to: list them, merge a clean one, and resolve a
contributor's progress save that conflicts with the base branch.

Contributors send whole `progress/` saves (the app's own save, `saves.py`). Two saves of one game conflict in nearly
every file, yet one is usually a superset of the other: shadowman-decomp's second PR held every match main had and
more, one of them under a new name (func_80118560 had become __osSetFpcCsr at the same address). So:
- when one side's exact matches (`verification.json`, identified by address so renames count) include all of the
  other's, take that side's whole `progress/` tree and keep the other side's changes outside it;
- otherwise merge the saves' maps by key: each function's newest exact verification, and each `functions` entry,
  matched ahead of a best score.
The merge is made in a private worktree and pushed to the pull request's own branch; the user's checkout is never
touched, and nothing is merged into the base branch until the user clicks Merge.
"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from ..network import NetworkError
from . import repository_git, repository_github, repository_operations

git = repository_git.git
FIELDS = ('number,title,url,author,isDraft,mergeable,mergeStateStatus,statusCheckRollup,headRefName,baseRefName,'
          'headRefOid,isCrossRepository,maintainerCanModify,updatedAt,files')


def repository(net, slug):
    """The project's linked checkout and the GitHub repository its origin names."""
    from . import repository_push
    from .repository_fork import github_name
    root = repository_push.checkout(net, slug)
    url = git(root, 'remote', 'get-url', 'origin', missing=True) or ''
    name = github_name(url)
    if not name:
        raise NetworkError('This project’s checkout has no GitHub origin. Add a github.com origin to see its pull requests.')
    proj = net.project_row(slug, sync=False)  # settings only; the window polls the listing (repository_sync.status)
    cfg = net.cfg(proj)
    from . import saves
    folder = Path(cfg.get('progress_folder') or Path(proj['root']) / saves.SAVE_FOLDER).expanduser().resolve()
    try:
        prefix = folder.relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        prefix = saves.SAVE_FOLDER
    return Path(root), name, prefix or saves.SAVE_FOLDER


def _json(result, error):
    if result.returncode:
        raise NetworkError(error)
    try:
        return json.loads(result.stdout or 'null')
    except ValueError:
        raise NetworkError('GitHub returned an unexpected answer. Check the repository on github.com and retry.') from None


def checks(rollup):
    """One word for a pull request's checks: passing, failing, pending or none."""
    states = []
    for check in rollup or []:
        value = (check.get('conclusion') or check.get('state') or check.get('status') or '').upper()
        states.append(value)
    if not states:
        return 'none'
    if any(s in ('FAILURE', 'ERROR', 'CANCELLED', 'TIMED_OUT', 'ACTION_REQUIRED', 'STARTUP_FAILURE') for s in states):
        return 'failing'
    if all(s in ('SUCCESS', 'NEUTRAL', 'SKIPPED') for s in states):
        return 'passing'
    return 'pending'


def summary(pr, prefix):
    files = [f.get('path', '') for f in pr.get('files') or []]
    progress = any(p.startswith(prefix + '/') for p in files)
    mergeable = pr.get('mergeable') or 'UNKNOWN'
    state = 'conflicts' if mergeable == 'CONFLICTING' else 'clean' if mergeable == 'MERGEABLE' else 'unknown'
    return {'number':pr.get('number'), 'title':pr.get('title') or '', 'url':pr.get('url') or '',
            'author':(pr.get('author') or {}).get('login') or '', 'draft':bool(pr.get('isDraft')),
            'state':state, 'merge_state':pr.get('mergeStateStatus') or '', 'checks':checks(pr.get('statusCheckRollup')),
            'head':pr.get('headRefName') or '', 'base':pr.get('baseRefName') or '', 'updated_at':pr.get('updatedAt') or '',
            'files':len(files), 'progress_save':progress,
            'can_merge':state == 'clean' and not pr.get('isDraft'),
            'can_resolve':state == 'conflicts' and progress}


def listing(net, slug):
    root, name, prefix = repository(net, slug)
    run = repository_github.runner(root)
    prs = _json(run('pr', 'list', '--repo', name, '--state', 'open', '--limit', '100', '--json', FIELDS),
                'Could not list pull requests. Sign in with gh auth login --hostname github.com in a terminal, then retry.')
    return {'repository':name, 'url':f'https://github.com/{name}', 'progress_folder':prefix,
            'pulls':[summary(pr, prefix) for pr in prs or []]}


def _view(run, name, number):
    return _json(run('pr', 'view', str(int(number)), '--repo', name, '--json', FIELDS+',headRepository,headRepositoryOwner,state'),
                 f'Could not read pull request #{int(number)}. Check it on github.com and retry.')


def merge(net, slug, number, log):
    root, name, _ = repository(net, slug)
    check = getattr(log, 'check_cancel', lambda: None)
    with repository_operations.push(root, slug, log, check, label=f'Merging pull request #{int(number)}') as log:
        run = repository_github.runner(root)
        pr = _view(run, name, number)
        if pr.get('state') != 'OPEN':
            raise NetworkError(f'Pull request #{int(number)} is no longer open.')
        if pr.get('mergeable') != 'MERGEABLE':
            raise NetworkError(f'Pull request #{int(number)} has conflicts or is still being checked. Resolve it or refresh, then retry.')
        log(f'Merging #{int(number)} into {pr.get("baseRefName")}…')
        # Merge exactly the commit the user saw; a push after the listing makes GitHub refuse.
        for method in ('--merge', '--squash'):
            result = run('pr', 'merge', str(int(number)), '--repo', name, method, '--match-head-commit', pr['headRefOid'])
            if not result.returncode:
                log(f'Merged #{int(number)}. Pull or sync this checkout to get its changes.')
                return {'merged':int(number)}
        raise NetworkError(f'GitHub refused to merge #{int(number)}. Check its required checks and your permissions on github.com.')


def _show(root, rev, path):
    text = git(root, 'show', f'{rev}:{path}', missing=True) if _exists(root, rev, path) else None
    try:
        return json.loads(text) if text else None
    except ValueError:
        return None


def _exists(root, rev, path):
    return bool(git(root, 'ls-tree', '--name-only', rev, '--', path, missing=True))


def matched(verification, manifest):
    """Addresses of a save's exact matches. A name the manifest doesn't place keeps its name, so a save without
    addresses still compares by name."""
    places = {name:info.get('vram') for name, info in ((manifest or {}).get('functions') or {}).items()
              if isinstance(info, dict)}
    found = set()
    for name, detail in ((verification or {}).get('matches') or {}).items():
        if isinstance(detail, dict) and detail.get('verdict', 'exact') != 'exact':
            continue
        vram = detail.get('vram') if isinstance(detail, dict) else None
        vram = vram if vram is not None else places.get(name)
        found.add(('vram', vram) if vram is not None else ('name', name))
    return found


def _newer(a, b):
    """The better of two verification records: exact first, then the later recorded_at."""
    def rank(d):
        return (isinstance(d, dict) and d.get('verdict', 'exact') == 'exact',
                d.get('recorded_at', 0) if isinstance(d, dict) else 0)
    return a if rank(a) >= rank(b) else b


def merge_verification(ours, theirs):
    ours, theirs = ours or {}, theirs or {}
    result = {}
    for key in ('sources', 'headers'):
        result[key] = {**(theirs.get(key) or {}), **(ours.get(key) or {})}
    matches = dict(theirs.get('matches') or {})
    for name, detail in (ours.get('matches') or {}).items():
        matches[name] = _newer(detail, matches[name]) if name in matches else detail
    result['matches'] = matches
    return {**theirs, **ours, **result}


def merge_manifest(ours, theirs):
    ours, theirs = ours or {}, theirs or {}
    newer, older = (ours, theirs) if (ours.get('saved_at') or 0) >= (theirs.get('saved_at') or 0) else (theirs, ours)
    functions = dict(older.get('functions') or {})
    for name, info in (newer.get('functions') or {}).items():
        old = functions.get(name)
        if isinstance(old, dict) and 'matched_by' in old and 'matched_by' not in (info or {}):
            continue
        if isinstance(old, dict) and 'best_score' in old and 'best_score' in (info or {}) and old['best_score'] < info['best_score']:
            continue
        functions[name] = info
    return {**older, **newer, 'functions':functions,
            'revision':max(ours.get('revision') or 0, theirs.get('revision') or 0)}


def plan(root, base, head, prefix):
    """Which side's progress save wins: 'head', 'base' or 'merge' (neither is a superset of the other)."""
    from . import saves
    def side(rev):
        return matched(_show(root, rev, f'{prefix}/{saves.VERIFICATION_FILE}'),
                       _show(root, rev, f'{prefix}/{saves.MANIFEST}'))
    theirs, ours = side(base), side(head)
    if ours >= theirs:
        return 'head', len(ours), len(theirs)
    if theirs >= ours:
        return 'base', len(ours), len(theirs)
    return 'merge', len(ours), len(theirs)


def resolve(net, slug, number, log):
    from . import saves
    root, name, prefix = repository(net, slug)
    check = getattr(log, 'check_cancel', lambda: None)
    progress = getattr(log, 'progress', lambda value: None)
    number = int(number)
    with repository_operations.push(root, slug, log, check, label=f'Resolving pull request #{number}') as log:
        run = repository_github.runner(root)
        pr = _view(run, name, number)
        if pr.get('state') != 'OPEN':
            raise NetworkError(f'Pull request #{number} is no longer open.')
        owner = (pr.get('headRepositoryOwner') or {}).get('login')
        repo = (pr.get('headRepository') or {}).get('name')
        if pr.get('isCrossRepository') and not pr.get('maintainerCanModify'):
            raise NetworkError(f'#{number} comes from a fork that doesn’t allow maintainers to push. Ask its author to '
                               'tick “Allow edits by maintainers”, or merge its save by hand.')
        progress({'phase':'Fetching the pull request and its base', 'queued':False})
        log(f'Fetching #{number} and {pr["baseRefName"]}…')
        base_ref, head_ref = f'refs/decomp-pulls/{number}/base', f'refs/decomp-pulls/{number}/head'
        git(root, 'fetch', '--no-tags', '--', 'origin', f'+refs/heads/{pr["baseRefName"]}:{base_ref}',
            f'+refs/pull/{number}/head:{head_ref}', error='Could not fetch the pull request. Check origin and your Git credentials.')
        head = git(root, 'rev-parse', head_ref)
        if head != pr['headRefOid']:
            raise NetworkError(f'#{number} changed while it was fetched. Refresh and retry.')
        winner, head_count, base_count = plan(root, base_ref, head_ref, prefix)
        log({'head':f'The pull request’s save has every exact match the base has ({head_count} ≥ {base_count}); keeping its {prefix}/.',
             'base':f'The base’s save has every exact match the pull request has ({base_count} ≥ {head_count}); keeping its {prefix}/.',
             'merge':f'Neither save holds all of the other’s matches ({head_count} and {base_count}); merging them by function.'}[winner])
        check()
        work = Path(tempfile.mkdtemp(prefix='decomp-pr-'))
        tree = work/'tree'
        try:
            git(root, 'worktree', 'add', '--detach', str(tree), head, error='Could not prepare a private copy to merge in.')
            progress({'phase':'Merging the base into the pull request', 'queued':False})
            try:  # conflicts are expected: they are what this resolves
                git(tree, 'merge', '--no-commit', '--no-ff', base_ref)
            except NetworkError:
                if not git(tree, 'rev-parse', '-q', '--verify', 'MERGE_HEAD', missing=True):
                    raise NetworkError('Git could not start merging the base into the pull request.') from None
            side = head if winner != 'base' else base_ref
            git(tree, 'rm', '-r', '-q', '--cached', '--ignore-unmatch', '--', prefix)
            if (tree/prefix).exists():
                shutil.rmtree(tree/prefix)
            if _exists(root, side, prefix):
                git(tree, 'checkout', side, '--', prefix)
            if winner == 'merge':
                for file, merger in ((saves.VERIFICATION_FILE, merge_verification), (saves.MANIFEST, merge_manifest)):
                    path = f'{prefix}/{file}'
                    mine, other = _show(root, head, path), _show(root, base_ref, path)
                    if mine is None and other is None:
                        continue
                    (tree/path).parent.mkdir(parents=True, exist_ok=True)
                    (tree/path).write_text(json.dumps(merger(mine, other), indent=1, sort_keys=False)+'\n')
                    git(tree, 'add', '--', path)
            left = git(tree, 'diff', '--name-only', '--diff-filter=U')
            if left:
                raise NetworkError('Files outside the progress save conflict too: '+', '.join(left.splitlines()[:5])+
                                   '. Resolve those by hand on github.com or in a checkout.')
            check()
            git(tree, '-c', 'user.name=decompdecomp', '-c', 'user.email=decompdecomp@users.noreply.github.com',
                'commit', '--no-verify', '-q', '-m', f'Merge {pr["baseRefName"]} into #{number}: keep the '+
                {'head':'pull request’s', 'base':'base’s', 'merge':'merged'}[winner]+f' {prefix}/ save',
                error='Could not commit the resolved merge.')
            merged = git(tree, 'rev-parse', 'HEAD')
            progress({'phase':f'Pushing the resolution to {pr["headRefName"]}', 'queued':False})
            target = f'https://github.com/{owner}/{repo}.git' if pr.get('isCrossRepository') and owner and repo else 'origin'
            log(f'Pushing the resolution to {owner or "origin"}:{pr["headRefName"]}…')
            git(root, 'push', '--', target, f'{merged}:refs/heads/{pr["headRefName"]}',
                error='Could not push to the pull request’s branch. Check your permissions on github.com; nothing was force-pushed.')
            log(f'#{number} no longer conflicts. Review it on GitHub, then Merge.')
            return {'resolved':number, 'kept':winner, 'commit':merged}
        finally:
            shutil.rmtree(work, ignore_errors=True)
            for args in (('worktree', 'prune'), ('update-ref', '-d', base_ref), ('update-ref', '-d', head_ref)):
                try:
                    git(root, *args)
                except NetworkError:
                    pass
