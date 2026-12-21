"""Name SDK functions through normal, regression-checked renames, independently of C matching."""
import json
import logging
import re
import time

from ..network import NetworkError
from ..read_cache import patiently
from .function_names import BUILTIN_NAMES, generated, record, state
from .sdk_identity import identify, naming_prints

log = logging.getLogger('decompdecomp')


def name_functions(net, slug, job=None):
    """Reuse rejected ROM naming checks only while all their inputs are unchanged."""
    proj = net.project_row(slug)
    if net.cfg(proj).get('kind') == 'fork':
        return _name_functions(net, slug, job)  # Imported source files can change outside the database.
    version = (net.project_store(proj['id']).read_version('inputs', proj['id']), net.store.read_version('sdk_names'))
    cache = net.__dict__.setdefault('_sdk_name_checks', {})
    previous = cache.get(proj['id'])
    if previous and previous[0] == version and time.monotonic() - previous[1] < 60 and job is None:
        return 0
    result = _name_functions(net, slug, job)
    busy = net.project_store(proj['id']).one('SELECT 1 FROM claims c JOIN functions f ON f.id=c.function_id WHERE f.project_id=? LIMIT 1', proj['id'])
    if not busy and (job is None or not job.stop.is_set()):
        cache[proj['id']] = ((net.project_store(proj['id']).read_version('inputs',proj['id']),net.store.read_version('sdk_names')), time.monotonic())
    return result


def _name_functions(net, slug, job=None):
    renamed = _rename_functions(net, slug, job)
    # Library C detection finds is set aside after naming, never before: set aside first, a function kept its
    # func_ name and the port, which goes by names, never learned it was library code. discover_c returns at once
    # for imported builds, other processors and projects whose setting is off.
    from . import sdk_assembly, sdk_globals
    sdk_assembly.discover_c(net, net.project_row(slug), job.stop if job is not None else None)
    sdk_globals.apply_project(net, slug, allow_rename=True)
    from . import sdk_functions
    sdk_functions.apply_project(net, slug)  # after the renames: a function named after its SDK routine just now
    return renamed


def _rename_functions(net, slug, job=None):
    """Use a unique full-size identity from selected libraries; preserve deliberate names.

    ROM names are changed as a batch with matched-code checks. Imported builds use their normal
    file/config rename and rebuild validation, four at a time because each may rebuild the project.
    """
    proj = net.project_row(slug)
    if slug in net.links:
        return 0
    net.console(proj).scan_sdk(net, proj, job)
    from .sdk_builtin import ensure
    ensure(net)
    from .sdk_assembly import discover_known
    discover_known(net,proj)
    from .shared_reuse import machine
    processor, big = machine(net, proj)  # (the N64's built-in table is no evidence for another processor's game)
    if (not net.store.one('SELECT 1 FROM sdk_signatures WHERE arch=? AND big_endian=? LIMIT 1', processor, big)
            and not net.project_store(proj['id']).one(
            "SELECT 1 FROM functions WHERE project_id=? AND json_extract(meta,'$.sdk_identity') IS NOT NULL LIMIT 1", proj['id'])):
        return 0  # No evidence: do not synchronize imported projects or open their target objects.
    fork = net.fork_slug(slug)
    if not fork and not net.is_rom(proj):
        return 0
    from . import sdk_assembly
    sdk_assembly.discover(net,proj)
    # naming runs at startup and in jobs: wait out another task's build of the fingerprints (an error report)
    hints = patiently(lambda: identify(net, proj, {}, include_asm=True), what='the SDK identities')
    if not hints:
        return 0
    prints = patiently(lambda: naming_prints(net, proj), what='the twin fingerprints')
    rows = net.project_store(proj['id']).all('SELECT id,name,meta,size,status FROM functions WHERE project_id=?', proj['id'])
    taken = {r['name'] for r in rows}
    if not fork:
        taken |= set(net.symbols(proj['id']).by_name)
    claimed = [r['function_id'] for r in net.project_store(proj['id']).all(
        'SELECT c.function_id FROM claims c JOIN functions f ON f.id=c.function_id WHERE f.project_id=?', proj['id'])]
    targets = []
    for row in rows:
        from .purpose_work import checkpoint
        checkpoint()
        from .maintenance import checkpoint
        checkpoint()
        if job is not None and job.stop.is_set():
            return 0
        hint = hints.get(row['id'])
        naming = state(row)
        p = prints.get(row['id'])
        names = hint['names'] if hint else []
        # Python's name rules stay here; a lone name that fails them leaves the function unnamed.
        bad = len(names) == 1 and (not re.fullmatch(r'[A-Za-z_]\w*', names[0]) or generated(names[0])
                                   or (fork and names[0] in BUILTIN_NAMES))
        targets.append({'id': row['id'], 'key': p.key if p else None, 'names': names,
                        'skip': not hint or not p or naming['named'] or naming['renamed'] or bad})
    # Which functions take which name: decomp-mcp-gateway name-candidates (app/name_candidates.py).
    from .name_candidates import select
    by_id = {r['id']: r for r in rows}
    chosen = select({'targets': targets, 'taken': sorted(taken), 'claimed': claimed,
                     'unique_keys': [p.key for p in prints.values()], 'limit': 4 if fork else 128})
    candidates = [(by_id[c['id']], c['name'], hints[c['id']], prints[c['id']].key) for c in chosen]
    if not candidates:
        return 0
    # Display identities never rewrite C, prototypes or symbols. Keep them even
    # when a later guarded source rename is rejected.
    for row,name,hint,key in candidates:
        with net.project_store(proj['id']).tx() as db:
            fresh=db.execute('SELECT meta FROM functions WHERE id=?',(row['id'],)).fetchone()
            meta=json.loads(fresh['meta'] or '{}')
            display={'name':name,'fingerprint':key,'corpora':hint['corpora']}
            if meta.get('sdk_display')==display:continue
            meta['sdk_display']=display
            db.execute('UPDATE functions SET meta=? WHERE id=?',(json.dumps(meta),row['id']))
    from . import sdk_assembly
    for row,name,hint,key in candidates:
        if row['status']=='asm' and not fork:
            fn=net._function(row['name'],slug)
            sdk_assembly.verify(net,proj,fn,hint)
    # Assembly keeps its source symbol. Display identity and verification suffice;
    # rewriting caller prototypes is a separate explicit user action.
    candidates=[item for item in candidates if item[0]['status']!='asm']
    if not candidates:return 0
    agent, _ = net.local_agent('autopilot')
    message = 'Names inferred from SDK binary signatures'
    if not fork:
        try:
            result = net.rename_symbols(agent, slug, [(r['name'], name) for r, name, _, _ in candidates], message)
        except (NetworkError, OSError, ValueError):
            return 0
        if not result.startswith('✅'):
            log.info('SDK names for %s rejected: %s', slug, result[:1500])
            return 0
    renamed = 0
    for row, name, hint, key in candidates:
        from .maintenance import checkpoint
        checkpoint()
        if fork:
            if job is not None and job.stop.is_set():
                break
            try:
                result = net.rename_symbol(agent, slug, row['name'], name, message)
            except (NetworkError, OSError, ValueError):
                continue
            if not result.startswith('✅'):
                continue
        evidence = (hint.get('evidence', '') + '. ' + f"Exact relocation-normalized {row['size']}-byte function fingerprint {key}; "
                    'one name across selected SDK signatures, unique target fingerprint. Libraries: '
                    + '; '.join(hint['corpora']) + '. Name inferred from library code; not a verified C match.')
        with net.project_store(proj['id']).tx() as db:
            record(db, row['id'], row['name'], name, method='sdk_signature', source_corpora=hint['corpora'],
                   source_name=name, fingerprint=key, evidence=evidence, binary_evidence=hint.get('binary_evidence', []))
        current = net.project_store(proj['id']).one('SELECT name FROM functions WHERE id=?', row['id'])
        net.add_note(agent, slug, evidence, current['name'])
        renamed += 1
    return renamed


def name_projects(net):
    """Backfill existing projects at app start or after indexing a local SDK; never launch model agents."""
    if not net.store.one('SELECT 1 FROM sdk_signatures LIMIT 1'):
        return
    activity = getattr(net, 'project_activity', None)
    for row in net.store.all('SELECT slug FROM projects'):
        if activity is not None and not activity.active(row['slug']):
            continue  # Indexing a folder must not scan or synchronize idle saved projects.
        try:
            name_functions(net, row['slug'])
        except Exception:  # one unavailable checkout must not prevent other projects being named
            log.exception('SDK naming failed for %s', row['slug'])
