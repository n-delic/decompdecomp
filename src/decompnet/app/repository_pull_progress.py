"""Merge committed portable progress records and their C files as one change."""
import json
import re
import tempfile
from pathlib import Path

from ..project import compiler_for
from . import repository_progress, repository_pull_judge, repository_sync, save_readme, saves
from .repository_git import git

_ABSENT = object()


class NeedsReview(Exception):
    """A change requires a decision that the saved verdicts cannot make."""

    def __init__(self, reason='The saved progress records could not be combined safely.', *, paths=()):
        paths = sorted(paths, key=lambda path: (path.count('/'), path))
        details = [reason]
        if paths:
            details.append(f'Conflicting files ({len(paths)}):')
            details.extend('  ' + json.dumps(path) for path in paths[:8])
            if len(paths) > 8:
                details.append(f'  … and {len(paths) - 8} more')
        super().__init__('\n'.join(details))


class Incomparable(NeedsReview):
    """The tips contain competing versions whose verdicts cannot be compared."""


def _three_way(base, local, remote):
    if local == remote or remote == base:
        return local
    if local == base:
        return remote
    if all(isinstance(value, dict) for value in (base, local, remote)):
        return _merge_mapping(base, local, remote)
    raise NeedsReview


def _merge_mapping(base, local, remote):
    result = {}
    for key in dict.fromkeys((*local, *remote, *base)):
        value = _three_way(*(side.get(key, _ABSENT) for side in (base, local, remote)))
        if value is not _ABSENT:
            result[key] = value
    return result


def _entries(root, revision, prefix):
    paths = ('src', 'best', 'include', 'README.md', *save_readme.CARDS, *saves.TOP_FILES)
    raw = git(root, '--literal-pathspecs', 'ls-tree', '-rz', revision, '--', *(prefix + name for name in paths))
    entries = {}
    for item in filter(None, raw.split('\0')):
        meta, path = item.split('\t', 1)
        mode, _, oid = meta.split()
        entries[path] = (mode, oid)
    if prefix:
        # A rebuildable repository's root README carries the save's generated blocks too (save_readme._update_root).
        raw = git(root, '--literal-pathspecs', 'ls-tree', '-z', revision, '--', ROOT_README)
        for item in filter(None, raw.split('\0')):
            meta, path = item.split('\t', 1)
            mode, _, oid = meta.split()
            entries[path] = (mode, oid)
    return entries


BUILT = 'build:'  # (a version's path when the build holds it: never a file this merge writes)


def _candidate(manifest, entries, prefix, name):
    info = manifest['functions'].get(name, _ABSENT)
    if info is _ABSENT:
        return info
    if 'matched_by' in info and isinstance(info.get('build'), str):
        # a match the full repository's build holds: no file in the save; git merges the build's src/ itself
        # (build_copies.py). Equal records compare equal; competing ones go to review (_take).
        real = entries.get(info['build'])  # (a whole tree lists the build's own file: read it from there)
        return info, BUILT + info['build'], real if real and real[0] == '100644' else ('build', info['build'])
    kind = 'src' if 'matched_by' in info else 'best'
    component = saves._source_file(name)
    if '/' in component or '\\' in component or any(ord(char) < 32 for char in component):
        raise NeedsReview
    path = prefix + kind + '/' + component
    entry = entries.get(path)
    if not entry or entry[0] != '100644':
        raise NeedsReview
    return info, path, entry


def _rank(info):
    if 'matched_by' in info:
        return (0, not info.get('readable', False))
    score = info.get('best_score')
    if type(score) is not int or score < 0:
        raise NeedsReview
    return (1, score)


def _profile(manifest, name, info):
    return compiler_for(manifest, info['vram'], {'name': name, 'vram': info['vram']})


def _winner(local, remote, manifests, layouts, name):
    if local is _ABSENT or remote is _ABSENT:
        raise Incomparable(f'One branch removed or renamed {name} while the other changed its saved code.')
    left, right = local[0], remote[0]
    if (left.get('vram') != right.get('vram') or any(layouts[0].get(name) != side.get(name) for side in layouts[1:])
            or name not in layouts[0] or layouts[0][name].get('status') == 'asm'):
        raise Incomparable(f'The saved function layout for {name} changed, so its verdicts cannot be compared.')
    if all('matched_by' not in info for info in (left, right)):
        if _profile(manifests[0], name, left) != _profile(manifests[1], name, right):
            raise Incomparable(f'The drafts for {name} were scored with different compiler settings.')
    try:
        return 1 if _rank(left) <= _rank(right) else 2
    except NeedsReview:
        raise Incomparable from None


def _merge_notes(base, local, remote):
    """Notes are separate remarks, not one document: keep what either side added and drop what either removed. A
    branch whose matches cleared 119 old notes beside nine new ones here stopped a pull."""
    if local == remote or remote == base:
        return local
    old, mine, theirs = [{json.dumps(note, sort_keys=True): note for note in side} for side in (base, local, remote)]
    return [note for key, note in (mine | theirs).items() if key not in old or key in mine and key in theirs]


# Lists of independent records in the manifest, and what tells one record from another.
_RECORDS = {'layout': 'name', 'symbols': 'name', 'set_aside': 'name', 'global_types': 'address'}


# Fields that only say how a record was produced, not what it says (a compiler profile's run timeout).
_INCIDENTAL = {'timeout'}


def _settled(value):
    """A record as the merge compares it: a layout entry marked gone is the same as one removed, and incidental
    fields don't count."""
    if not isinstance(value, dict):
        return value
    if value.get('gone'):
        return _ABSENT
    return {key: item for key, item in value.items() if key not in _INCIDENTAL}


def _settle(old, mine, theirs):
    """One record both computers changed. Two saves re-derive the same analysis (a function's boundaries, an SDK
    routine's proof, a per-function compiler) and often differ only in how they say it; otherwise origin's record
    wins: it is what the repository's other matches were made and verified with, and the competing saved code is
    still judged against the merged layout afterwards. A pull of 184 commits into an N64 checkout with four local
    saves stopped on 83 such records, 46 of them a function one side marked gone and the other removed."""
    old_, mine_, theirs_ = map(_settled, (old, mine, theirs))
    if mine_ == theirs_ or theirs_ == old_:
        return mine
    if mine_ == old_:
        return theirs
    return theirs


def _merge_records(key, base, local, remote):
    """Two computers that both save progress both add to these lists, so merge them record by record; a record both
    changed differently is settled by `_settle`."""
    if local == remote or remote == base:
        return local
    if local == base:
        return remote
    sides = [{entry[_RECORDS[key]]: entry for entry in side or ()} for side in (base, local, remote)]
    if any(len(keyed) != len(side or ()) for keyed, side in zip(sides, (base, local, remote))):
        raise NeedsReview(f'Both histories changed the saved {key}, which has repeated entries.')
    merged = []
    for name in dict.fromkeys((*sides[1], *sides[2], *sides[0])):
        old, mine, theirs = [side.get(name, _ABSENT) for side in sides]
        if mine != theirs and old != mine and old != theirs:
            chosen = _settle(old, mine, theirs)
        else:
            chosen = theirs if mine == old else mine
        if chosen is not _ABSENT:
            merged.append(chosen)
    if key == 'layout':
        merged.sort(key=lambda entry: entry['vram'])
    return merged


def _merge_keyed(base, local, remote):
    """A mapping of independent records (per-function compilers), merged like `_merge_records`."""
    if local == remote or remote == base:
        return local
    if local == base:
        return remote
    merged = {}
    for key in dict.fromkeys((*local, *remote, *base)):
        old, mine, theirs = [side.get(key, _ABSENT) for side in (base, local, remote)]
        if mine != theirs and old != mine and old != theirs:
            chosen = _settle(old, mine, theirs)
        else:
            chosen = theirs if mine == old else mine
        if chosen is not _ABSENT:
            merged[key] = chosen
    return merged


def _merge_proof(manifests, winners):
    proofs = [side.get('verification', {}) for side in manifests]
    matches = [dict(proof.get('matches', {})) for proof in proofs]
    for name, winner in winners.items():
        chosen = matches[winner].get(name, _ABSENT)
        for index in (1, 2):
            if chosen is _ABSENT:
                matches[index].pop(name, None)
            else:
                matches[index][name] = chosen
    # Both computers matched (or re-verified) the same function and wrote different proofs: either proves the match,
    # but only one fits the source the merge keeps. Drop it; reading the save back proves the kept source again, as
    # for a function the pull judged. (An N64 pull stopped on 34 of them.)
    for name in set(matches[1]) & set(matches[2]):
        old, mine, theirs = matches[0].get(name, _ABSENT), matches[1][name], matches[2][name]
        if mine != theirs and mine != old and theirs != old:
            for side in matches:
                side.pop(name, None)
    matches = _merge_mapping(*matches)
    if not matches and not any(proofs):
        return {}
    return {'matches': matches, **{kind: _merge_mapping(*(proof.get(kind, {}) for proof in proofs))
                                   for kind in ('sources', 'headers')}}


ROOT_README = 'README.md'
# The blocks a save writes into a rebuildable repository's root README (save_readme._update_root).
_ROOT_BLOCKS = ('details', 'progress', 'visuals', 'port')


def _block_pattern(name):
    return re.compile(f'<!-- decompdecomp:{name}:start -->(.*?)<!-- decompdecomp:{name}:end -->', re.S)


def _root_readme(texts, progress):
    """Merge the root README when both computers' saves rewrote only its generated blocks: two saves on two
    computers always conflict there (a pull of 184 commits into a checkout with one local save stopped on it alone).
    The owner's text outside the blocks merges three ways; the blocks take this computer's content (its next save
    rewrites them anyway) and the merged counts. None when the owner's own text conflicts or a block is malformed."""
    names, contents = [], {}
    for name in _ROOT_BLOCKS:
        counts = {(text.count(f'<!-- decompdecomp:{name}:start -->'), text.count(f'<!-- decompdecomp:{name}:end -->'))
                  for text in texts}
        if not counts <= {(0, 0), (1, 1)}:
            return None
        if (1, 1) in counts:
            names.append(name)
            # This computer's block, or origin's when only origin's save has written it so far.
            found = _block_pattern(name).search(texts[1]) or _block_pattern(name).search(texts[2])
            if found is None:
                return None
            contents[name] = found.group(1).strip('\r\n')
    contents['progress'] = progress
    blanked = []
    for text in texts:
        for name in names:
            text = _block_pattern(name).sub(save_readme.block(name, ''), text)
        blanked.append(text)
    try:
        text = _three_way(*blanked)
    except NeedsReview:
        return None
    for name in names:
        text = save_readme._replace(text, name, contents[name])
    return text


_PROGRESS_BLOCK = re.compile(r'<!-- decompdecomp:progress:start -->.*?<!-- decompdecomp:progress:end -->', re.S)


def _report(manifest):
    _, platform, _, states = saves._readme_key(manifest)
    best = sum('matched_by' not in info for info in manifest['functions'].values())
    return save_readme.progress_content(states, best, platform or '')


def _report_cards(manifest):
    _, platform, _, states = saves._readme_key(manifest)
    best = sum('matched_by' not in info for info in manifest['functions'].values())
    return save_readme.progress_cards(states, best, platform or '')


def _report_blobs(root, prefix, entries, conflicts, manifests, merged):
    """Replace only the generated README block and SVGs we can identify as generated."""
    readme, card, grid_card = prefix + 'README.md', prefix + save_readme.CARD, prefix + save_readme.GRID_CARD
    blobs = {}
    if not (conflicts & {readme, card, grid_card, ROOT_README}):
        return blobs
    progress, svg, grid_svg = _report_cards(merged)
    if prefix and ROOT_README in conflicts and all(side.get(ROOT_README, (None,))[0] == '100644' for side in entries):
        texts = [repository_sync.git(root, 'cat-file', 'blob', side[ROOT_README][1]).decode() for side in entries]
        text = _root_readme(texts, progress)
        if text is not None:
            blobs[ROOT_README] = text.encode()
    for path in conflicts & {readme, card, grid_card}:
        if any(side.get(path, (None,))[0] != '100644' for side in entries):
            continue
        texts = [repository_sync.git(root, 'cat-file', 'blob', side[path][1]).decode() for side in entries]
        if path == readme:
            # Discard only the generated counts before comparing the owner's text.
            if any(text.count('<!-- decompdecomp:progress:start -->') != 1
                   or text.count('<!-- decompdecomp:progress:end -->') != 1
                   or not _PROGRESS_BLOCK.search(text) for text in texts):
                continue
            blocks = [_PROGRESS_BLOCK.sub(save_readme.block('progress', ''), text) for text in texts]
            text = save_readme._replace(_three_way(*blocks), 'progress', progress)
        elif path == card:
            # (the pictures are only ever drawn by a save, and older app versions drew them differently)
            if not all(text.lstrip().startswith('<svg') for text in texts[1:]):
                continue
            text = svg
        else:
            if not all(text.lstrip().startswith('<svg') for text in texts[1:]):
                continue
            text = grid_svg
        blobs[path] = text.encode()
    return blobs


def _settled_by_layout(name, versions, layouts, merged):
    """Which of two competing versions wins without compiling: the one left by a branch that removed its saved code,
    or the one written for boundaries only its branch changed. None: both have to be compiled."""
    entry = merged.get(name)
    if entry is None or entry.get('status') == 'asm':
        # The merged layout has no C function here any more. A draft for it is moot, so the branch that dropped the
        # code wins (origin, when both kept a draft); only a match on either side says the layout itself is wrong.
        what = 'removed or renamed' if entry is None else 'set aside as assembly'
        if any(version is not _ABSENT and 'matched_by' in version[0] for version in versions):
            raise Incomparable(f'One branch {what} {name} while the other matched it.')
        return next((index for index, version in enumerate(versions, 1) if version is _ABSENT), 2)
    old, mine, theirs = [side.get(name) for side in layouts]
    if mine != theirs:
        return 2 if mine == old else 1
    present = [index for index, version in enumerate(versions, 1) if version is not _ABSENT]
    return present[0] if len(present) == 1 else None


def _plan(root, revisions, prefix, conflicts, check, judge=None, tree=None):
    entries = [_entries(root, rev, prefix) for rev in revisions]
    manifest_path = prefix + saves.MANIFEST
    if any(side.get(manifest_path, (None,))[0] != '100644' for side in entries):
        raise NeedsReview
    manifests = [json.loads(repository_progress.committed_manifest_text(root, manifest_path, rev))
                 for rev in revisions]
    base, local, remote = manifests
    game = base.get('game', {}).get('sha1')
    if not game or any(side.get('game', {}).get('sha1') != game for side in manifests):
        raise NeedsReview
    layouts = [{entry['name']: entry for entry in side.get('layout', ())} for side in manifests]
    names = dict.fromkeys(name for side in manifests for name in side['functions'])
    functions, winners, updates = {}, {}, {}
    # Saved scores cannot be compared through a header or target layout change.
    context = ('platform', 'layout', 'symbols', 'headers', 'function_headers')
    headers = [{path: entry for path, entry in side.items() if path.startswith(prefix + 'include/')}
               for side in entries]
    moved = (any(any(side.get(key) != base.get(key) for key in context) for side in manifests[1:])
             or any(side != headers[0] for side in headers[1:]))
    contested, judged = {}, {}
    for name in names:
        check()
        old, left, right = [_candidate(side, paths, prefix, name) for side, paths in zip(manifests, entries)]
        if (left != right and left != old and right != old
                and any(version is not _ABSENT and version[1].startswith(BUILT) for version in (old, left, right))):
            raise NeedsReview('A match the build holds changed on both branches. Merge src/ and review progress by hand.')
        # Choose the record and its exact blob together. Text merging two C attempts would
        # produce a new attempt for which neither saved score is valid.
        if left == right or right == old:
            winner = 1
        elif left == old:
            winner = 2
        elif judge is None:
            winner = _winner(left, right, manifests[1:], layouts, name)
        else:
            try:
                winner = None if moved else _winner(left, right, manifests[1:], layouts, name)
            except Incomparable:
                winner = None
            if winner is None:
                contested[name] = (old, left, right)
                continue
        chosen = (old, left, right)[winner]
        if chosen is not _ABSENT:
            functions[name] = chosen[0]
        paths = _paths((old, left, right))
        if left != right and (left != old and right != old or paths & conflicts):
            _take((old, left, right), entries, winner, chosen, winners, updates, name)
    if contested:
        _judge(judge, contested, manifests, layouts, entries, prefix, conflicts, tree,
               functions, winners, updates, judged)
    if winners and moved and judge is None:
        raise Incomparable('The branches changed saved headers, symbols or target layout. '
                           'Competing candidates need to be judged against the merged project.')
    try:
        blobs = _merged_metadata(root, prefix, entries, conflicts, manifests, functions, winners, judged)
    except (NeedsReview, ValueError, KeyError, TypeError, AttributeError):
        if winners:
            raise Incomparable from None
        raise
    remaining = conflicts - updates.keys() - blobs.keys()
    for path in sorted(remaining):
        # Git's rename detection pairs unrelated save files (two saves each renamed func_X's draft to a different
        # name), and reports files neither side's save still has, or only one side added, as conflicts. Without
        # renames each is plain: deleted on both sides, or added on one.
        if not any(path in side for side in entries):
            continue  # (not a save file: someone's own file stays for review)
        old, mine, theirs = [side.get(path) for side in entries]
        if mine == theirs or theirs == old:
            updates[path] = mine
        elif mine == old:
            updates[path] = theirs
        else:
            continue
        remaining.discard(path)
    if remaining:
        raise NeedsReview('Some conflicting files have no saved verdict the app can use.', paths=remaining)
    return updates, blobs, len(winners)


def _paths(versions):
    return {version[1] for version in versions if version is not _ABSENT}


def _take(versions, entries, winner, chosen, winners, updates, name):
    """Record one side's version of a function as the merge's: its file replaces whatever either side had."""
    paths = _paths(versions)
    if any(path.startswith(BUILT) for path in paths):
        raise NeedsReview('A match the build holds changed on both branches. Merge src/ and review progress by hand.')
    for version, side in zip(versions, entries):
        owned = {version[1]} if version is not _ABSENT else set()
        if (paths - owned) & side.keys():
            raise Incomparable
    winners[name] = winner
    updates.update({path: None for path in paths})
    if chosen is not _ABSENT:
        updates[chosen[1]] = chosen[2]


def _judge(judge, contested, manifests, layouts, entries, prefix, conflicts, tree, functions, winners, updates, judged):
    """Settle the competing versions the saved records can't, compiling those the layout doesn't decide."""
    merged = _merged_settings(manifests)
    layout = {entry['name']: entry for entry in merged.get('layout') or ()}
    compile_, settled = {}, {}
    for name, versions in contested.items():
        winner = _settled_by_layout(name, versions[1:], layouts, layout)
        if winner is None:
            compile_[name] = versions[1:]
        else:
            chosen = versions[winner]
            settled[name] = winner, _ABSENT if chosen is _ABSENT else chosen[0]
    if compile_:
        try:
            judged.update(judge(compile_, merged, tree, prefix, conflicts))
        except repository_pull_judge.Unjudgeable as error:
            raise Incomparable(str(error)) from None
    for name, (winner, info) in (settled | judged).items():
        chosen = contested[name][winner]
        if chosen is not _ABSENT:
            path = prefix + ('src/' if 'matched_by' in info else 'best/') + saves._source_file(name)
            chosen = info, path, chosen[2]
            functions[name] = info
        _take(contested[name], entries, winner, chosen, winners, updates, name)


def _merged_settings(manifests):
    """Everything in the manifests but the functions' own records and the history beside them, merged."""
    special = {'functions', 'saved_at', 'revision', 'notes', 'verification', 'function_compilers', *_RECORDS}
    manifest = _merge_mapping(*({key: value for key, value in side.items() if key not in special}
                                 for side in manifests))
    if any('function_compilers' in side for side in manifests):
        manifest['function_compilers'] = _merge_keyed(*(side.get('function_compilers') or {} for side in manifests))
    for key in _RECORDS:
        if any(key in side for side in manifests):
            manifest[key] = _merge_records(key, *(side.get(key, []) for side in manifests))
    return manifest


def _merged_metadata(root, prefix, entries, conflicts, manifests, functions, winners, judged):
    manifest = _merged_settings(manifests)
    for name, winner in winners.items():
        if name in judged:
            continue  # (compiled with the merged settings)
        if name in functions and _profile(manifest, name, functions[name]) != _profile(manifests[winner], name, functions[name]):
            raise Incomparable
    manifest.update(functions=functions, saved_at=max(side.get('saved_at', 0) for side in manifests),
                    revision=max(side.get('revision', 0) for side in manifests) + 1,
                    notes=_merge_notes(*(side.get('notes', []) for side in manifests)),
                    verification=_merge_proof(manifests, winners))
    for name in judged:  # (its proof was made with one side's inputs; reading the save back makes a new one)
        manifest['verification'].get('matches', {}).pop(name, None)
    if manifest.get('format') not in saves.SPLIT_FORMATS:
        # Format 1 keeps notes and verification in the manifest itself.
        blobs = {prefix + saves.MANIFEST: (json.dumps(manifest, indent=1) + '\n').encode()}
    else:
        blobs = repository_progress.manifest_blobs(prefix, manifest)
    for path in blobs:
        if any(path in side and side[path][0] != '100644' for side in entries):
            raise NeedsReview
    blobs.update(_report_blobs(root, prefix, entries, conflicts, manifests, manifest))
    return blobs


def prepare(net, slug, root, head, target, preview, check, report=None, taken=None):
    """Prepare a two-parent commit with a private index. The caller applies it only after rechecking HEAD. `taken`:
    conflicting generated build files to take from origin (repository_pull_generated), resolved here like the rest."""
    taken = taken or {}
    clean, payload = preview
    parts = payload.split(b'\0')
    tree = parts[0].decode('ascii')
    conflicts = set()
    if not clean:
        for part in parts[1:]:
            if not part:
                break
            conflicts.add(part.decode('utf-8', errors='surrogateescape'))
        if not conflicts:
            raise NeedsReview
    conflicts -= taken.keys()
    if not repository_progress.linked_checkout(net, slug, root):
        if conflicts:
            raise NeedsReview('This checkout has no linked portable save to resolve conflicts from.', paths=conflicts)
        return None
    relative = saves.default_folder(net, slug).resolve().relative_to(root).as_posix()
    prefix = '' if relative == '.' else relative + '/'
    # (the root README's generated blocks are resolved with the save: _report_blobs)
    outside = {path for path in conflicts if not path.startswith(prefix) and not (prefix and path == ROOT_README)}
    if outside:
        raise NeedsReview('Both histories changed files outside the linked progress folder. Saved matches and '
                          'draft scores cannot resolve changes to the repository structure or build.',
                          paths=outside)
    bases = git(root, 'merge-base', '--all', head, target).splitlines()
    if len(bases) != 1:
        if conflicts:
            raise NeedsReview
        return None
    proj = net.project_store(slug).one('SELECT * FROM projects WHERE slug=?', slug) if report else None
    # (only ROM projects keep a portable save two computers merge; a project-mode checkout holds its source itself)
    judge = (repository_pull_judge.Judge(net, proj, root, report, check)
             if proj is not None and net.is_rom(proj) else None)
    try:
        updates, blobs, count = _plan(root, (bases[0], head, target), prefix, conflicts, check, judge, tree)
    except Incomparable:
        raise
    except NeedsReview:
        if conflicts:
            raise
        updates, blobs, count = {}, {}, 0
    except (ValueError, KeyError, TypeError, AttributeError):
        if conflicts:
            raise NeedsReview(paths=conflicts) from None
        updates, blobs, count = {}, {}, 0
    if not conflicts and not updates and not taken:
        return None
    updates = {**updates, **taken}
    commit = commit_merge(root, head, target, tree, updates, blobs, check,
                          message='Merge origin and keep the best saved decompilation progress')
    return commit, count


def commit_merge(root, head, target, tree, updates, blobs, check, *, message):
    """Create the prepared two-parent commit without changing the checkout or its real index."""
    with tempfile.TemporaryDirectory(prefix='decomp-progress-merge-') as temp:
        env = {'GIT_INDEX_FILE': str(Path(temp) / 'index')}
        git(root, 'read-tree', tree, env=env)
        zero = '0' * len(head)
        records = [f'0 {zero}\t{path}\0' if entry is None else f'{entry[0]} {entry[1]}\t{path}\0'
                   for path, entry in updates.items()]
        for path, text in blobs.items():
            check()
            oid = git(root, 'hash-object', '-w', '--stdin', input=text)
            records.append(f'100644 {oid}\t{path}\0')
        git(root, 'update-index', '-z', '--index-info', env=env, input=''.join(records).encode())
        merged = git(root, 'write-tree', env=env)
        check()
        return git(root, 'commit-tree', merged, '-p', head, '-p', target, '-m', message)
