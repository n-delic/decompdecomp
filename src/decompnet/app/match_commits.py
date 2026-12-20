"""Opt-in local function commits with frozen verification evidence and author attribution."""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
import uuid
from contextlib import ExitStack, contextmanager

from ..network import NetworkError
from ..project import function_compiler_key
from . import (
    folder_owner,
    match_commit_notes,
    repository_git,
    repository_operations,
    repository_progress,
    repository_setup,
    repository_sync,
    saves,
)

log = logging.getLogger('decompdecomp')


def layout_shape(manifest):
    return {(entry['name'], entry['vram'], entry['size']) for entry in manifest['layout']}


class LayoutChanged(NetworkError):
    """The last checkpoint's functions differ from the project's. `renamed` holds (old, new) pairs when every
    function kept its address and size, so only names moved: polishing or another release's names."""

    def __init__(self, message, renamed=(), moved=()):
        super().__init__(message)
        self.renamed = list(renamed)
        self.moved = list(moved)


def layout_change(base, current, then):
    """Say what changed since the checkpoint, so the user knows why commits wait and what to do: polishing renamed
    a thousand functions of a finished game and its three queued matches waited with no reason given."""
    before = {(entry['vram'], entry['size']): entry['name'] for entry in base['layout']}
    after = {(entry['vram'], entry['size']): entry['name'] for entry in current['layout']}
    if before.keys() == after.keys():
        renamed = sorted((before[key], after[key]) for key in before if before[key] != after[key])
        shown = ', '.join(f'{old} → {new}' for old, new in renamed[:3]) + (f' and {len(renamed)-3:,} more' if len(renamed) > 3 else '')
        word = 'function was' if len(renamed) == 1 else 'functions were'
        return LayoutChanged(f'{len(renamed):,} {word} renamed since the last progress checkpoint ({shown}). '
                             f'Commit saved progress to save the new names, {then}.', renamed)
    moved = sorted({after[key] for key in after.keys() - before.keys()} | {before[key] for key in before.keys() - after.keys()})
    shown = ', '.join(moved[:3]) + (f' and {len(moved)-3:,} more' if len(moved) > 3 else '')
    return LayoutChanged(f'Functions were split, joined or resized since the last progress checkpoint ({shown}). '
                         f'Commit saved progress to save the new layout, {then}.', moved=moved)


def status(net, proj):
    """Keep background failures visible without interrupting matching or opening a notification banner."""
    store = net.project_store(proj['id'])
    cfg = net.cfg(proj)
    enabled = bool(cfg.get('auto_commit_matches'))
    polished = bool(cfg.get('auto_commit_polished'))
    if not enabled and not polished:
        return {'enabled': False, 'polished_enabled': False, 'pending': 0, 'error': '', 'last_commit': ''}
    pending = store.one("SELECT COUNT(*) n FROM auto_match_commits WHERE project_id=? AND state='pending'", proj['id'])['n']
    error = store.one("SELECT error FROM auto_match_commits WHERE project_id=? AND state='pending' AND error IS NOT NULL ORDER BY created_at DESC LIMIT 1", proj['id'])
    last = store.one("SELECT commit_sha FROM auto_match_commits WHERE project_id=? AND state='done' ORDER BY created_at DESC LIMIT 1", proj['id'])
    items = [dict(row) for row in store.all("SELECT f.name,q.error,q.agent_id,t.via AS method FROM auto_match_commits q JOIN functions f ON f.id=q.function_id LEFT JOIN attempts t ON t.id=q.attempt_id WHERE q.project_id=? AND q.state='pending' ORDER BY q.created_at LIMIT 20", proj['id'])]
    names = {row['id']: row['name'] for row in net.store.all(
        'SELECT id,name FROM agents WHERE id IN (SELECT value FROM json_each(?))',
        json.dumps(sorted({item['agent_id'] for item in items if item['agent_id'] is not None})))}
    for item in items:
        item['agent'] = names.get(item.pop('agent_id'))
    from . import auto_repository_sync
    return {'enabled': enabled, 'polished_enabled': polished, 'awaiting_checkout': enabled and not cfg.get('auto_commit_folder'),
            'pending': pending, 'items': items, 'error': error['error'] if error else '',
            'last_commit': last['commit_sha'] if last else '',
            'repository_sync': auto_repository_sync.status(net, proj)}


def checkout_settings(net, slug, folder):
    """Shared preflight for opt-in local progress commits."""
    proj = net.project_row(slug)
    if not net.is_rom(proj):
        raise NetworkError('Automatic per-function commits need a linked portable progress checkout. Imported-build commit support is planned.')
    root = repository_sync.checkout(folder, clean=False)
    if not repository_progress.linked_checkout(net, slug, root):
        raise NetworkError('Choose this project’s linked progress checkout before enabling automatic commits.')
    branch = repository_git.git(root, 'symbolic-ref', '--quiet', 'HEAD',
                                 error='Switch to a named Git branch before enabling automatic commits.')
    for identity in ('GIT_AUTHOR_IDENT', 'GIT_COMMITTER_IDENT'):
        repository_git.git(root, 'var', identity, error='Set Git user.name and user.email in this checkout before enabling automatic commits.')
    if repository_git.git(root, 'diff', '--cached', '--name-only'):
        raise NetworkError('Review or commit staged changes before enabling automatic commits.')
    folder = saves.default_folder(net, slug).resolve()
    relative = folder.relative_to(root) / saves.MANIFEST
    base = json.loads(repository_git.git(root, 'show', 'HEAD:' + relative.as_posix()))
    current = json.loads((folder/saves.MANIFEST).read_text(encoding='utf-8'))
    if layout_shape(base) != layout_shape(current):
        raise layout_change(base, current, 'then enable automatic commits')
    return root, branch


def configure(net, slug, enabled, folder='', kind='match'):
    """Checking the box authorizes future local commits only; disabling cancels uncommitted work."""
    store = net.project_store(slug)
    if not isinstance(enabled, bool):
        raise NetworkError('Choose automatic commits with a boolean value.')
    proj = net.project_row(slug)
    if kind not in ('match', 'polished'):raise NetworkError('Choose match or polished commits.')
    values = {('auto_commit_polished' if kind == 'polished' else 'auto_commit_matches'): enabled}
    if enabled:
        root, branch = checkout_settings(net, slug, folder)
        values.update(auto_commit_folder=str(root), auto_commit_branch=branch)
    net._update_cfg(slug, lambda cfg: cfg.update(values))
    if enabled and kind == 'match':
        from . import auto_repository_sync
        auto_repository_sync.resume(net, slug)
    if not enabled:
        pending = store.all("SELECT id,snapshot FROM auto_match_commits WHERE project_id=? AND state='pending'", proj['id'])
        ids = [row['id'] for row in pending if json.loads(row['snapshot']).get('kind', 'match') == kind]
        with store.tx() as db:
            db.executemany("UPDATE auto_match_commits SET state='cancelled',error=NULL WHERE id=? AND state='pending'",
                           [(identity,) for identity in ids])
    return status(net, store.one('SELECT * FROM projects WHERE id=?', proj['id']))


def capture_verdict(store, function_id):
    """Freeze the match and its attribution before another judge can replace its proof."""
    try:
        return store.one(
            'SELECT f.name,f.vram,f.readable,f.matched_agent_id,v.attempt_id,v.details,v.source,v.header,'
            'a.created_at,a.agent_id AS proof_agent_id FROM functions f JOIN verified_matches v ON v.function_id=f.id '
            "JOIN attempts a ON a.id=v.attempt_id WHERE f.id=? AND f.status='matched'", function_id)
    except Exception:
        log.exception('Could not read the verdict for an automatic match commit')
        return None


def enqueue(net, proj, function_id, *, restored=False, polished=False, verdict=None):
    """Queue a transition into matched, after its normal exact-verdict record has committed."""
    store = net.project_store(proj['id'])
    try:
        setting = 'auto_commit_polished' if polished else 'auto_commit_matches'
        if not net.cfg(proj).get(setting) or not net.is_rom(proj):
            return
        if restored and store.one("SELECT 1 FROM auto_match_commits WHERE function_id=? AND state='pending'", function_id):
            return
        row = verdict if verdict is not None else capture_verdict(store, function_id)
        if row is None:
            return
        aid = row['proof_agent_id'] if polished else row['matched_agent_id']
        agent = net.store.one('SELECT name FROM agents WHERE id=?', aid)
        credited = net.store.one('SELECT name FROM agents WHERE id=?', row['matched_agent_id']) if polished else agent
        snapshot = {'details': json.loads(row['details']), 'source': row['source'], 'header': row['header'],
                    'name': row['name'], 'info': {'vram': row['vram'], 'matched_by': credited['name'] if credited else '', 'readable': bool(row['readable'])}}
        snapshot['kind'] = 'polished' if polished else 'match'
        snapshot['origin'] = match_commit_notes.origin(net, row['attempt_id'], agent['name'] if agent else '', restored=restored, project_id=proj['id'])
        snapshot['actor_frozen'] = True
        if polished:snapshot['origin']['method'] = 'polishing'
        frozen = json.dumps(snapshot)
        with store.tx() as db:
            fresh = db.execute('SELECT config FROM projects WHERE id=?', (proj['id'],)).fetchone()
            if fresh is None or not json.loads(fresh['config']).get(setting):
                return
            db.execute('INSERT OR IGNORE INTO auto_match_commits(id,project_id,function_id,attempt_id,agent_id,created_at,notes_after,snapshot) '
                       "SELECT ?,?,?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM functions WHERE id=? AND project_id=? AND status='matched')",
                       (uuid.uuid4().hex, proj['id'], function_id, row['attempt_id'], aid, row['created_at'],
                        0 if restored else row['created_at'], frozen, function_id, proj['id']))
    except Exception:
        # A Git convenience must never turn a successfully recorded match into an attempt error.
        log.exception('Could not queue an automatic match commit')


def _manifest_path(net, slug, root):
    folder = saves.default_folder(net, slug).resolve()
    prefix = folder.relative_to(root).as_posix()
    prefix = '' if prefix == '.' else prefix + '/'
    return folder, prefix, prefix + saves.MANIFEST


def committed_manifest(root, manifest_path, cache):
    """HEAD and its progress manifest, read once per commit: a game's manifest is megabytes of JSON."""
    head = repository_git.git(root, 'rev-parse', 'HEAD')
    if cache.get('head') != head or cache.get('path') != manifest_path:
        text = repository_progress.committed_manifest_text(root, manifest_path, head)
        cache.update(head=head, path=manifest_path, text=text, manifest=json.loads(text))
    return head, cache['manifest']


def _read_ahead(net, slug, proj, cfg, cache):
    """Read HEAD's manifest before the project's lock: every job's commit moves HEAD, so each next job read the
    megabytes again (git show and join_manifest) while holding the lock, 5-10 s at a time, and the agents on a
    game being polished queued behind it. Under the lock only a changed HEAD reads it again. Advisory: any error
    is reported by the locked pass, which checks everything again."""
    if not cfg.get('auto_commit_folder'):
        return
    try:
        folder_owner.refuse(net, proj, saves.default_folder(net, slug))
        root = repository_sync.checkout(cfg['auto_commit_folder'], clean=False)
        _, _, manifest_path = _manifest_path(net, slug, root)
        committed_manifest(root, manifest_path, cache)
    except (NetworkError, OSError, ValueError, KeyError):
        pass


def already_committed(net, proj, job, base):
    """Whether the checkpoint already holds this job's verified source, or the function's current one.

    A reimport queued every restored match (#1108's game had 237), and Commit saved progress then saved them
    all; each queued job still re-read the whole save to commit nothing, minutes apiece. Committing an older
    queued source over a newer checkpointed one would also undo a rename or polish."""
    fn = net.project_store(proj['id']).one(
        "SELECT f.name,f.vram,f.target,v.details FROM functions f JOIN verified_matches v ON v.function_id=f.id "
        "WHERE f.id=? AND f.status='matched'", job['function_id'])
    if fn is None:
        return False
    proof = base.get('verification', {}).get('matches', {}).get(fn['name'])
    if (not isinstance(proof, dict) or 'matched_by' not in base.get('functions', {}).get(fn['name'], {})
            or proof.get('vram') != fn['vram']
            or proof.get('target_sha256') != hashlib.sha256(fn['target'] or b'').hexdigest()):
        return False
    queued = json.loads(job['snapshot'])['details'].get('source_sha256')
    current = json.loads(fn['details']).get('source_sha256')
    return proof.get('source_sha256') in {queued, current} - {None}


def _progress_capture(net, slug, root, folder, output, cache):
    """One judged capture of the saved progress serves a batch of per-function commits.

    Each capture synchronizes and reads the whole save (thousands of files). A new one is taken only when the
    save's manifest changed on disk; the commits themselves never write the working tree."""
    try:
        stat = (folder / saves.MANIFEST).stat()
        key = (stat.st_mtime_ns, stat.st_size)
    except OSError:
        key = None
    if key is None or cache.get('capture_key') != key:
        files, _, current = repository_progress.snapshot(net, slug, root, output, directories=('include',))
        try:
            stat = (folder / saves.MANIFEST).stat()
            cache['capture_key'] = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            cache['capture_key'] = None
        cache['capture'] = files, current
    return cache['capture']


def scoped_snapshot(net, proj, root, job, output, cache=None):
    """Advance only one function in the committed manifest, retaining its exact context and evidence."""
    cache = {} if cache is None else cache
    store = net.project_store(proj['id'])
    # A reopened/deleted function cannot be committed. Avoid repeating a full
    # saved-progress synchronization on every retry of an already stale job.
    fn = store.one('SELECT * FROM functions WHERE id=?', job['function_id'])
    if fn is None or fn['status'] != 'matched':
        raise NetworkError('The queued function no longer matches. Review it before retrying automatic commits.')
    name = fn['name']
    captured = json.loads(job['snapshot'])
    bundle = captured['details']
    info = captured['info']
    # Checked before capturing the save, which takes minutes on a large game.
    _check_target(fn, captured)
    if not bundle.get('header_sha256') or hashlib.sha256(captured['source'].encode()).hexdigest() != bundle['source_sha256'] or hashlib.sha256(captured['header'].encode()).hexdigest() != bundle['header_sha256']:
        raise NetworkError('The queued match needs complete saved verification evidence before it can be committed.')
    folder, prefix, manifest_path = _manifest_path(net, proj['slug'], root)
    files, current = _progress_capture(net, proj['slug'], root, folder, output, cache)
    fn = store.one('SELECT * FROM functions WHERE id=?', job['function_id'])
    if fn is None or fn['status'] != 'matched':
        raise NetworkError('The queued function no longer matches. Review it before retrying automatic commits.')
    if fn['name'] != name:
        raise NetworkError('The queued function was renamed while its saved progress was read. Automatic commits retry it.')
    # (its own parse of the text read for HEAD, often before the lock: the commit below changes it)
    head, _ = committed_manifest(root, manifest_path, cache)
    base = json.loads(cache['text'])
    if base.get('game', {}).get('sha1') != current.get('game', {}).get('sha1'):
        raise NetworkError('The last progress checkpoint is of another game. Commit saved progress once, and queued commits continue.')
    if layout_shape(base) != layout_shape(current):
        raise layout_change(base, current, 'and queued commits continue')
    source = prefix + f'src/{name}.c'
    evidence = {'sources': {bundle['source_sha256']: captured['source']},
                'headers': {bundle['header_sha256']: captured['header']}}
    base['functions'][name] = info
    base['layout'] = [next(x for x in current['layout'] if x['name'] == name) if x['name'] == name else x for x in base['layout']]
    base['notes'] = [x for x in base.get('notes', []) if x.get('function') != name] + [x for x in current.get('notes', []) if x.get('function') == name]
    base['symbols'] = current.get('symbols', {})
    base['saved_at'] = current['saved_at']
    base['revision'] = current.get('revision', base.get('revision'))
    key = function_compiler_key(fn) or 'function:'+name
    profile = current.get('function_compilers', {}).get(key, {})
    base.setdefault('function_compilers', {})[key] = {**profile, **bundle['compiler'], 'function': name, 'vram': fn['vram']}
    proof = base.setdefault('verification', {})
    proof.setdefault('matches', {})[name] = bundle
    for kind, key in (('sources', 'source_sha256'), ('headers', 'header_sha256')):
        proof.setdefault(kind, {})[bundle[key]] = evidence[kind][bundle[key]]
    chosen = {source: saves._source_text(captured['source']).encode()}
    unit = bundle.get('unit') or ''
    header = saves._header_file(unit)
    base.setdefault('headers', {})[unit] = header
    chosen[prefix + 'include/' + header] = captured['header'].encode()
    needed = []
    # A function may include additional app-owned private headers. Copy their transitive includes only.
    include = re.compile(rb'^\s*#\s*include\s*"([^"\n]+)"', re.M)
    needed.extend(prefix + 'include/' + item.decode() for item in include.findall(chosen[source]))
    needed.extend(prefix + 'include/' + item.decode() for item in include.findall(captured['header'].encode()))
    while needed:
        path = needed.pop()
        repository_sync.inside(root, path)
        if path in chosen or path not in files:
            continue
        chosen[path] = files[path]
        needed.extend(prefix + 'include/' + item.decode() for item in include.findall(files[path]))
    chosen.update(repository_progress.manifest_blobs(prefix, base))  # (a format 2 save's notes beside it)
    paths = set(chosen) | {prefix + f'best/{name}.c'}
    for path in paths:
        repository_sync.inside(root, path)
    return chosen, paths, head


@contextmanager
def _publication(net, slug, store, project_id, job, cfg, setting, root):
    """Recheck the queued verdict after Git prepares its private index with the project lock free."""
    with net.progress._project_lock(slug):
        fresh = store.one('SELECT * FROM projects WHERE id=?', project_id)
        fresh_cfg = net.cfg(fresh) if fresh else {}
        pending = store.one("SELECT 1 FROM auto_match_commits WHERE id=? AND state='pending'", job['id'])
        if (not pending or not fresh_cfg.get(setting) or any(fresh_cfg.get(key) != cfg.get(key)
                for key in ('auto_commit_folder', 'auto_commit_branch', 'progress_folder'))
                or not repository_progress.linked_checkout(net, slug, root)):
            yield False
            return
        fn = store.one('SELECT name,vram,target,status FROM functions WHERE id=? AND project_id=?',
                       job['function_id'], project_id)
        if fn is None or fn['status'] != 'matched':
            with store.tx() as db:
                db.execute("UPDATE auto_match_commits SET state='cancelled',error=NULL WHERE id=? AND state='pending'",
                           (job['id'],))
            yield False
            return
        _check_target(fn, json.loads(job['snapshot']))
        yield True


def _check_target(fn, captured):
    bundle = captured['details']
    if (captured['name'] != fn['name'] or bundle['vram'] != fn['vram']
            or hashlib.sha256(fn['target'] or b'').hexdigest() != bundle['target_sha256']):
        raise NetworkError('The queued match target changed. Review the function before committing it.')


def process(net, slug, output=log.info):
    """Retry durable pending commits from the autosave worker; never push or block a compiler caller."""
    store = net.project_store(slug)
    proj = store.one('SELECT * FROM projects WHERE slug=?', slug)
    if proj is None or not any(net.cfg(proj).get(k) for k in ('auto_commit_matches', 'auto_commit_polished')):
        return
    cache = {}
    # Never-tried jobs first, then the longest waiting: one job that keeps failing must not hold up the rest
    # (a renamed function's job retried for hours while 236 others waited behind it).
    for job in store.all("SELECT * FROM auto_match_commits WHERE project_id=? AND state='pending' AND retry_at<=? ORDER BY retry_at,created_at LIMIT 20", proj['id'], time.time()):
        check = getattr(output, 'check_cancel', None)
        if check:check()
        proj = store.one('SELECT * FROM projects WHERE id=?', proj['id'])
        if proj is None:return
        cfg = net.cfg(proj)
        kind = json.loads(job['snapshot']).get('kind', 'match')
        setting = 'auto_commit_polished' if kind == 'polished' else 'auto_commit_matches'
        if not cfg.get(setting):continue
        _read_ahead(net, slug, proj, cfg, cache)
        project_lock = net.progress._project_lock(slug)
        if not project_lock.acquire(blocking=False):return
        capture_lock = ExitStack()
        capture_lock.callback(project_lock.release)
        try:
            if not cfg.get('auto_commit_folder'):
                # A new project can queue matches before it has its first Git checkpoint.
                root = repository_setup.root_at(saves.default_folder(net, slug).resolve())
                if root is None or not repository_progress.linked_checkout(net, slug, root):
                    return
                _, _, manifest_path = _manifest_path(net, slug, root)
                if not repository_git.git(root, 'rev-parse', '--verify', '--quiet', 'HEAD:' + manifest_path, missing=True):
                    return
                root, branch = checkout_settings(net, slug, root)

                def bind_checkout(current, setting=setting, root=root, branch=branch):
                    if current.get(setting) and not current.get('auto_commit_folder'):
                        current.update(auto_commit_folder=str(root), auto_commit_branch=branch)

                cfg = net._update_cfg(slug, bind_checkout, synchronize=False)
                if not cfg.get(setting):
                    return
            # (a copy of the database in another home must not commit into the original's checkout)
            folder_owner.refuse(net, proj, saves.default_folder(net, slug))
            root = repository_sync.checkout(cfg['auto_commit_folder'], clean=False)
            with repository_operations.operation(root, slug, 'Committing a polished function' if kind == 'polished' else 'Committing a verified match', output) as log:
                if log is None:return
                # Another autosave worker may have completed this job while we read the queue.
                pending = store.one("SELECT 1 FROM auto_match_commits WHERE id=? AND state='pending'", job['id'])
                if not pending:continue
                note = store.one('SELECT text FROM notes WHERE function_id=? AND agent_id=? AND created_at>=? ORDER BY id DESC LIMIT 1',
                                     job['function_id'], job['agent_id'], job['notes_after'])
                message = match_commit_notes.message(net, job, note)
                if not repository_progress.linked_checkout(net, slug, root):
                    raise NetworkError('The linked progress checkout changed. Disable and re-enable automatic commits for the new folder.')
                branch = repository_git.git(root, 'symbolic-ref', '--quiet', 'HEAD')
                if repository_git.git(root, 'diff', '--cached', '--name-only'):
                    raise NetworkError('Review or commit staged changes before automatic match commits can continue.')
                if branch != cfg['auto_commit_branch']:
                    raise NetworkError('The Git branch changed. Disable and re-enable automatic commits on the intended branch.')
                marker = 'Decompdecomp-Match: ' + job['id']
                existing = repository_git.git(root, 'log', '--format=%H', '-1', '--fixed-strings', '--grep='+marker)
                if existing:
                    commit = existing
                else:
                    current = store.one('SELECT status FROM functions WHERE id=? AND project_id=?', job['function_id'], proj['id'])
                    if current is None or current['status'] != 'matched':
                        # A later recheck revoked the verdict; its frozen source must not be published.
                        with store.tx() as db:
                            db.execute("UPDATE auto_match_commits SET state='cancelled',error=NULL WHERE id=? AND state='pending'", (job['id'],))
                        log('Discarded an obsolete automatic match commit after its verdict changed.')
                        continue
                    _, _, manifest_path = _manifest_path(net, slug, root)
                    head, base = committed_manifest(root, manifest_path, cache)
                    if already_committed(net, proj, job, base):
                        with store.tx() as db:
                            db.execute("UPDATE auto_match_commits SET state='done',commit_sha=?,error=NULL WHERE id=? AND state='pending'", (head, job['id']))
                        log(json.loads(job['snapshot'])['name']+' is already in the last progress commit.')
                        continue
                    log('Preparing saved files for '+json.loads(job['snapshot'])['name']+'…')
                    try:
                        files, paths, head = scoped_snapshot(net, proj, root, job, log, cache)
                    except LayoutChanged as changed:
                        # Renames, splits, joins and resizes all go through the app's own checks, and the
                        # checkpoint judges every saved match again, as Commit saved progress does. So the commits
                        # save the checkpoint they need themselves, then commit this function on top of it: a game
                        # whose agents cut a few boundaries kept 937 matches waiting for a click nobody knew to make.
                        if changed.renamed:
                            count = len(changed.renamed)
                            what = f'{count:,} renamed function{"s" * (count != 1)}'
                        else:
                            count = len(changed.moved)
                            what = f'the new layout of {count:,} function{"s" * (count != 1)}'
                        log(f'Saving a progress checkpoint with {what}…')
                        # The checkpoint takes the project's lock itself, only while it captures the save. Holding
                        # it here too kept the game locked while Git hashed thousands of files (over 5 minutes on
                        # a game whose polishing agents rename functions every few commits), and every agent on it
                        # timed out. Only this function's own capture below needs the lock again.
                        capture_lock.close()
                        repository_setup.checkpoint(net, slug, root, saves.default_folder(net, slug).resolve(), log,
                                                    message=f'Save {what}')
                        cache.pop('head', None)
                        committed_manifest(root, manifest_path, cache)  # (the new HEAD's, read before the lock)
                        project_lock.acquire()
                        capture_lock.callback(project_lock.release)
                        files, paths, head = scoped_snapshot(net, proj, root, job, log, cache)
                    # The captured bytes are private. Let judges record results while Git builds its index.
                    capture_lock.close()
                    commit = repository_progress.commit_snapshot(
                        root, files, paths, log, expected_head=head, expected_branch=branch,
                        message=message, allow_empty=True,
                        publication=_publication(net, slug, store, proj['id'], job, cfg, setting, root))
                    if commit is None:
                        return
                with store.tx() as db:
                    db.execute("UPDATE auto_match_commits SET state='done',commit_sha=?,error=NULL WHERE id=?", (commit, job['id']))
        except (NetworkError, OSError, ValueError, KeyError) as error:
            if net.store.one('SELECT 1 FROM projects WHERE id=?', proj['id']) is None:
                # The project was removed while this job ran: its database is fenced, and writing the error back
                # failed with "This project moved to its own database", logged in place of the removal.
                return
            with store.tx() as db:
                # A repeated failure waits longer, so the queue keeps moving instead of re-reading the save for it.
                delay = 300 if job['error'] else 15
                db.execute("UPDATE auto_match_commits SET error=?,retry_at=? WHERE id=? AND state='pending'", (str(error) if isinstance(error, NetworkError) else 'Could not read the progress checkpoint. Check its files and Git setup, then retry.', time.time()+delay, job['id']))
        finally:
            capture_lock.close()
