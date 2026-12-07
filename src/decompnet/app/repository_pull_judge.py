"""Compile both versions of a function two computers changed, when their saved verdicts can't be compared.

A score means what it says only under the headers, symbols and compiler it was made with. When the histories differ
there, both versions are judged under the merged ones and the better is kept. Nothing in the project changes: the
pull's save is read back afterwards like any other, and judged again there.
"""
import json

from .. import compiler, toolchains
from ..network import NetworkError
from ..rom.symbols import Symbol
from . import repository_sync

_VERDICT = ('matched_by', 'readable', 'best_by', 'best_score')


class Unjudgeable(Exception):
    """The merged context of a function can't be put together here."""


def _recorded(info):
    if 'matched_by' in info:
        return (0, not info.get('readable', False))
    score = info.get('best_score')
    return (1, score) if type(score) is int and score >= 0 else (2,)


def _judged(info, exact, score):
    """The record of a version after its verdict. One that doesn't compile keeps what it said."""
    if score is None:
        return info
    record = {key: value for key, value in info.items() if key not in _VERDICT}
    author = info.get('matched_by') or info.get('best_by') or 'restored'
    if exact:
        return {**record, 'matched_by': author, 'readable': bool(info.get('readable'))}
    return {**record, 'best_by': author, 'best_score': score}


class Judge:
    def __init__(self, net, proj, root, report, check):
        self.net, self.proj, self.root, self.report, self.check = net, proj, root, report, check

    def __call__(self, contested, merged, tree, prefix, conflicts):
        """`contested`: {name: ((info, path, blob entry) here, the same from origin)}. `merged`: the manifest's shared
        settings after the merge; `tree`: git's merge of the two tips. Returns {name: (side 1 or 2, its record)}."""
        count = f"{len(contested)} function{'s' if len(contested) != 1 else ''}"
        self.report(f'Both histories changed {count} whose saved scores cannot be compared. Compiling both versions…')
        results, headers = {}, {}
        cfg = {**self.net.cfg(self.proj), **{key: merged[key] for key in
                                             ('compiler', 'compiler_ranges', 'function_compilers') if merged.get(key)}}
        proj = {**dict(self.proj), 'config': json.dumps(cfg)}
        symbols = [Symbol(item['name'], item['address'], item.get('size', 0), item.get('kind', 'data'))
                   for item in merged.get('symbols') or ()]
        layout = {entry['name']: entry for entry in merged.get('layout') or ()}
        store = self.net.project_store(self.proj['id'])
        progress = getattr(self.report, 'progress', None)
        with compiler.cancellable(self.check), self.net.judging_symbols(self.proj['id'], symbols):
            for index, (name, versions) in enumerate(contested.items()):
                self.check()
                if progress:
                    progress({'phase': 'Compiling both versions of changed functions', 'finished': index,
                              'total': len(contested)})
                row = store.one('SELECT * FROM functions WHERE project_id=? AND name=?', self.proj['id'], name)
                entry = layout.get(name, {})
                if row is None or row['vram'] != entry.get('vram') or row['size'] != entry.get('size'):
                    raise Unjudgeable(f'This project does not have {name} with the boundaries origin saved.')
                header = self._header(row, name, merged, tree, prefix, conflicts, headers)
                verdicts = []
                for side, (info, _, blob) in enumerate(versions, 1):
                    source = repository_sync.git(self.root, 'cat-file', 'blob', blob[1]).decode()
                    try:
                        exact, score, _ = self.net._saved_match_verdict(proj, header, row, source)
                    except toolchains.ToolchainError as error:
                        raise NetworkError(f'Could not compile {name} to compare its two versions: {error}') from None
                    rank = (0, not info.get('readable', False)) if exact else (1, score) if score is not None else (2,)
                    verdicts.append((rank, _recorded(info), side, _judged(info, exact, score)))
                _, _, side, record = min(verdicts, key=lambda verdict: verdict[:3])
                results[name] = side, record
                where = 'this computer' if side == 1 else 'origin'
                self.report(f'{name}: kept the version from {where}.')
        return results

    def _header(self, row, name, merged, tree, prefix, conflicts, read):
        files = merged.get('headers') or {}
        unit = (merged.get('function_headers') or {}).get(name) or row['unit'] or ''
        file = files.get(unit) or files.get('')
        if not file:
            raise Unjudgeable(f'The merged save has no header to compile {name} with.')
        path = prefix + 'include/' + file
        if path in conflicts:
            raise Unjudgeable(f'Both histories changed the same lines of {path}, which {name} is compiled with.')
        if path not in read:
            read[path] = repository_sync.git(self.root, 'cat-file', 'blob', f'{tree}:{path}').decode()
        return read[path]
