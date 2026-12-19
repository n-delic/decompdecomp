"""Build evidence local to a function, shared by cooldowns and persistent trial history."""
import copy
import hashlib
import json
import os
import re
import threading
from collections import OrderedDict
from pathlib import Path

from .candidate_work import current, remember
from .forks.project import ForkError
from .project import compiler_for, settings

_DIGEST_CACHE: OrderedDict[tuple[int, int, int, int, int], str] = OrderedDict()
_DIGEST_LOCK = threading.Lock()
_DIGEST_CACHE_MAX = 4096


def _file_stamp(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def digest(path):
    try:
        # On Windows st_ctime is creation time and cannot detect an in-place edit
        # that restores mtime. Keep byte hashing there.
        if os.name != 'posix':
            return hashlib.sha256(path.read_bytes()).hexdigest()
        stamp = _file_stamp(path.stat())
        with _DIGEST_LOCK:
            hit = _DIGEST_CACHE.get(stamp)
            if hit is not None:
                _DIGEST_CACHE.move_to_end(stamp)
                return hit
        with path.open('rb') as data:
            opened = _file_stamp(os.fstat(data.fileno()))
            value = hashlib.file_digest(data, 'sha256').hexdigest()
            if opened != _file_stamp(os.fstat(data.fileno())):
                return value  # a file edited during the read cannot populate the cache
    except OSError:
        return 'unavailable'
    with _DIGEST_LOCK:
        _DIGEST_CACHE[opened] = value
        _DIGEST_CACHE.move_to_end(opened)
        while len(_DIGEST_CACHE) > _DIGEST_CACHE_MAX:
            _DIGEST_CACHE.popitem(last=False)
    return value


def dependencies(root, source):
    """Follow quoted source includes; unresolved/system includes conservatively watch include/."""
    pending=[root/source] if source else []
    seen={};fallback=False
    while pending and len(seen)<256:
        path=pending.pop()
        if path in seen:
            continue
        seen[path]=digest(path)
        try:
            text=path.read_text(errors='replace')
        except OSError:
            fallback=True
            continue
        for delimiter,name in re.findall(r'^\s*#\s*include\s*(["<])([^">]+)[">]',text,re.M):
            choices=[path.parent/name,root/'include'/name,root/name]
            found=next((p for p in choices if p.is_file() and p.resolve().is_relative_to(root.resolve())),None)
            if found is not None:
                pending.append(found)
            else:
                fallback=True
    if pending or fallback:
        seen.update((p,digest(p)) for p in (root/'include').rglob('*.h'))
    return sorted((str(p),value) for p,value in seen.items())


# How many matched callees' hashes the project's memo keeps (a few hundred bytes each).
BATCH_CALLEES = 2048


CALLEE_NAMES = 64
_NOT_CALLEES = {'if', 'for', 'while', 'switch', 'sizeof', 'return', 'do', 'else', 'case'}


def _callee_names(fn, source):
    """The names the function's body calls, at most CALLEE_NAMES of them.

    Read from the body only, without m2c's macros (`M2C_FIELD(`...): the whole file's prototypes and macros came
    first alphabetically, and with a cap of 16 a 2011-instruction N64 function with ~50 callees lost
    `playSoundEffect` and `nextRandom`, so `callee_arity_trim` never saw their matched one-parameter definitions and
    left m2c's extra arguments (5875 -> 5785 once dropped)."""
    from .forks.csource import _blank, find
    clean = _blank(source)
    span = find(source, fn['name'])
    if span:
        opening = clean.find('{', span[0], span[1])
        if opening >= 0:
            clean = clean[opening:span[1]]
    names = set(re.findall(r'\b([A-Za-z_]\w*)\s*\(', clean)) - _NOT_CALLEES - {fn['name']}
    return sorted(name for name in names if not name.startswith('M2C_'))[:CALLEE_NAMES]


def _callee_rows(store, project_id, names, max_source_chars=None):
    if not names:return []
    bound = ' AND length(matched_source)<=?' if max_source_chars is not None else ''
    args = (project_id,json.dumps(names)) + ((max_source_chars,) if max_source_chars is not None else ())
    return store.all("SELECT name,matched_source FROM functions WHERE project_id=? AND status='matched' "
                     'AND name IN (SELECT value FROM json_each(?))'+bound+' ORDER BY name',*args)


def callees(net, proj, fn, source, max_source_chars=None, *, names=None):
    """Only referenced matched helpers can supply new signature/write-footprint evidence."""
    names = _callee_names(fn, source) if names is None else sorted(set(names) - {fn['name']})
    return _callee_rows(net.project_store(proj['id']), proj['id'], names, max_source_chars)


def _callee_evidence(net, proj, fn, source, shared, store):
    def hashes(rows):
        return [(r['name'],hashlib.sha256((r['matched_source'] or '').encode()).hexdigest()) for r in rows]
    if shared is None:return hashes(callees(net,proj,fn,source))
    # Like shared headers/symbols, these belong only to this scheduling batch.
    # Repeated callers must not read/unwrap/hash the same helper over and over.
    # Keep hashes and negative lookups only; large C texts are never retained.
    names=_callee_names(fn,source)
    memo=shared.setdefault('callee_evidence',{})
    missing=[name for name in names if name not in memo]
    fresh={name:[] for name in missing}
    for name,digest in hashes(_callee_rows(store,proj['id'],missing)):
        fresh[name].append((name,digest))
    for name,value in fresh.items():
        if len(memo)<BATCH_CALLEES:memo[name]=value
    return [entry for name in names for entry in (memo[name] if name in memo else fresh[name])]


def batch_context(net, proj):
    """Shared read-only inputs for one bounded scheduling decision, never a judge verdict."""
    store = net.project_store(proj['id'])
    return {'project_id':proj['id'], 'store_id':id(store),
            'contexts':{}, 'versions':{kind:store.read_version(kind,proj['id'])
            for kind in ('scope_context','scope_symbols','matched_evidence')},
            'fork':bool(getattr(net,'fork_slug',lambda _:None)(proj['slug']))}


def _check_batch(shared, proj, store):
    if shared is not None and ('project_id' in shared or 'store_id' in shared):
        if shared.get('project_id') != proj['id'] or shared.get('store_id') != id(store):
            from .network import NetworkError
            raise NetworkError('Scheduling inputs belong to another project or database. Rebuild this scheduling batch.')


def _version(store, proj, kind, shared):
    if shared is not None and kind in shared.get('versions',{}):
        return shared['versions'][kind]
    return store.read_version(kind,proj['id'])


def context(net, proj, unit, shared=None):
    store = net.project_store(proj['id'])
    _check_batch(shared, proj, store)
    return _context(net,proj,unit,shared,store)


def _context(net,proj,unit,shared,store):
    def load():
        if hasattr(store, 'read_cache'):
            return store.read_cache.get(('candidate-header', proj['id'], unit),
                (_version(store,proj,'scope_context',shared), getattr(net._context, '__func__', net._context)),
                lambda: net._context(proj['id'], unit))
        return net._context(proj['id'], unit)
    if shared is None:
        return load()
    if unit not in shared['contexts']:
        shared['contexts'][unit] = load()
    return shared['contexts'][unit]


def _bounded(cache, key, build, limit):
    with _MEMO_LOCK:
        if key in cache:
            cache.move_to_end(key)
            return cache[key]
    value = build()
    with _MEMO_LOCK:
        cache[key] = value
        while len(cache) > limit:
            cache.popitem(last=False)
    return value


def _referenced(text):
    """Identifiers and addresses one text mentions. Every scanned piece is a separate field joined by newlines, a
    word boundary, so the union of the pieces' scans is the scan of the joined text."""
    names=frozenset(re.findall(r'\b[A-Za-z_]\w*\b',text))
    addresses={int(x,16) for x in re.findall(r'\b0x([0-9a-fA-F]+)\b',text)}
    addresses.update(int(x,16) for x in re.findall(r'\b(?:D_|func_)([0-9a-fA-F]{8})\b',text))
    return names, frozenset(addresses)


def state(net,proj,fn,shared=None):
    store = net.project_store(proj['id'])
    _check_batch(shared, proj, store)
    # Shared and read only (a deep search asks for a scope with every candidate's source): copy what it keeps.
    cfg=settings(proj['config'])
    build=copy.deepcopy({key:cfg.get(key) for key in ('kind','platform','big_endian','gp')})
    build['compiler']=copy.deepcopy(compiler_for(cfg,fn['vram'], fn)) if cfg.get('compiler') else None
    ctx=_context(net,proj,fn['unit'],shared,store)
    # The function's own name, code and relocations stay put while a search rewrites its source: scan them once.
    fixed=tuple(str(fn[key] or '') for key in ('name','asm','relocs'))
    fixed_names,fixed_addresses=_bounded(_SCANS, fixed, lambda: _referenced('\n'.join(fixed)), 64)
    source_names,source_addresses=_referenced('\n'.join(str(fn[key] or '') for key in ('best_source','seed')))
    names=fixed_names|source_names
    addresses=set(fixed_addresses|source_addresses)
    if fn['vram'] is not None:
        addresses.add(fn['vram'])
    def build_index():
        from .metadata_rows import rows as metadata_rows
        fields = ('name','address','size','kind')
        rows = [tuple(row[field] for field in fields) for row in metadata_rows(
            store, fields, 'SELECT name,address,size,kind FROM symbols WHERE project_id=? ORDER BY name', proj['id'])]
        by_name, by_address = {}, {}
        for index, row in enumerate(rows):
            by_name.setdefault(row[0], []).append(index)
            by_address.setdefault(row[1], []).append(index)
        return {'symbols': rows, 'by_name': by_name, 'by_address': by_address}
    lookup = shared.get('symbol_lookup') if shared is not None and 'versions' in shared else None
    if lookup is None:
        lookup = (store.read_cache.get(('candidate-symbols', proj['id']), _version(store,proj,'scope_symbols',shared), build_index)
                  if hasattr(store, 'read_cache') else build_index())
        if shared is not None and 'versions' in shared:
            shared['symbol_lookup']=lookup
    selected = {i for name in names for i in lookup['by_name'].get(name, ())}
    selected.update(i for address in addresses for i in lookup['by_address'].get(address, ()))
    symbols = [lookup['symbols'][i] for i in sorted(selected)]
    result=[build,proj['root'],proj['arch'],proj['big_endian'],ctx['header'] if ctx else None,symbols,fn['target'],fn['relocs'],fn['vram']]
    source = (fn['best_source'] or '')+'\n'+(fn['seed'] or '')
    def callee_hashes():
        return _callee_evidence(net,proj,fn,source,shared,store)
    if hasattr(store, 'read_cache'):
        # Kept per callee rather than per source: a search's candidates call the same few helpers, and a cache keyed
        # by the whole source missed for every candidate, reading and hashing each helper's matched C again.
        # A scheduling batch uses it too, at the batch's own matched_evidence version: with a memo of its own, every
        # paused-function check (claim_stalls.blocked, again whenever any helper's release record changed) read each
        # paused function's callees afresh, 74-144 reads a claim_function or project_info in a busy home.
        memo = store.read_cache.get(('candidate-callee-names', proj['id'], id(store)),
                                    _version(store,proj,'matched_evidence',shared), dict)
        evidence = _callee_evidence(net,proj,fn,source,memo,store)
    else:
        evidence = callee_hashes()
    result.append(evidence)
    fork=shared['fork'] if shared is not None and 'fork' in shared else getattr(net,'fork_slug',lambda _:None)(proj['slug'])
    if fork:
        try:
            _,fp,_=net.forks.get(proj['slug']);unit=fp.unit(fn['unit'])
            target=getattr(unit,'target',None)
            target=Path(target) if target else None
            if target is not None and not target.is_absolute():
                target=fp.root/target
            result += [digest(target) if target else None, repr(unit), dependencies(fp.root, unit.source),
                       [(name, digest(fp.root / name)) for name in ('Makefile', 'build.ninja', 'objdiff.json', 'configure.py')]]
        except (ForkError,OSError):
            result.append(('unavailable-project',digest(Path(proj['root'])/'objdiff.json')))
    return result


def _frozen(rows):
    """The rows themselves as an exact in-memory key. Hashing their repr cost a deep search about 4 ms a candidate:
    the project row carries the game's whole configuration, whose string caches its own hash instead."""
    value = tuple(tuple(row.items()) for row in rows)
    try:
        hash(value)
    except TypeError:  # (a caller's own value in a row, a list say)
        return hashlib.sha256(repr(rows).encode()).digest()
    return value


def key(net,proj,fn,shared=None):
    def build():return hashlib.sha256(repr(state(net,proj,fn,shared)).encode()).hexdigest()
    # Imported build files can change without a database revision: always inspect those files.
    if current() is None:return build()
    if shared is not None or getattr(net, 'fork_slug', lambda _: None)(proj['slug']):return build()
    store = net.project_store(proj['id'])
    if not hasattr(store, 'read_version'):return build()
    # Kept across candidates while nothing it reads has changed: every row, header and symbol it reads bumps the
    # `inputs` revision, matched callees bump `matched_evidence`, and the rows themselves are compared. A deep
    # search asked for it several times per candidate, each time hashing the whole function, project and symbols.
    versions = (store.read_version('inputs', proj['id']), store.read_version('matched_evidence', proj['id']))
    rows = (dict(proj), dict(fn))
    slot = (id(net), id(store), proj['id'], fn['id'] if 'id' in fn.keys() else None)
    with _KEYS_LOCK:
        for kept_versions, kept_rows, kept_value in _KEYS.get(slot, ()):
            if kept_versions == versions and kept_rows == rows:
                _KEYS.move_to_end(slot)
                return kept_value
    token = (id(net), id(store), versions[0], _frozen(rows))
    value = remember(('candidate-scope', token), build)
    with _KEYS_LOCK:
        # A few per function: callers hold their own copies of its row (the search's, a fresh read), and one
        # entry each evicted the other's on every call.
        entries = [entry for entry in _KEYS.pop(slot, ()) if entry[0] == versions][-3:]
        _KEYS[slot] = [*entries, (versions, rows, value)]
        while len(_KEYS) > 512:
            _KEYS.popitem(last=False)
    return value


_KEYS = OrderedDict()
_KEYS_LOCK = threading.Lock()
_SCANS = OrderedDict()  # (name, asm, relocs) -> what they reference
_MEMO_LOCK = threading.Lock()
