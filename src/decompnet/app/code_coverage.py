"""Detected-code progress is not a whole-image coverage proof; retain unresolved boundaries."""
from ..network import IN_BUILD
from . import code_audit_reviews

# The function list's completeness verdict, after N64-Decomp-Kit's discovery audit (GPL-3.0; thresholds only): it
# measured them on games whose function starts were verified against public trees, and on one whose list covered 7%
# of its code while every other check passed. Progress over such a list means nothing, so the panel says so.
INCOMPLETE_SHARE = 0.80   # detected bytes over detected plus closed candidate bytes, below this: incomplete
DOUBTFUL_SHARE = 0.95
CALLED_SHARE, CALLED_FLOOR = 0.01, 3      # closed candidates something calls, per detected function
FRAMES_SHARE, FRAMES_FLOOR = 0.02, 20     # candidates found only by a stack frame and a return
UNMAPPED_SHARE, UNMAPPED_FLOOR = 0.01, 3  # distinct call targets in no loaded segment
FRAME_EVIDENCE = ('frame/return pattern only', 'closed frame following a return')


def tally(candidate, counts):
    """Add one gap-audit candidate to the verdict's counts (record() calls it while it walks the candidates)."""
    closed = bool(candidate.get('direct_flow_closed'))
    counts['called'] += closed and any(i.get('kind') == 'call' for i in candidate.get('incoming') or ())
    counts['frames'] += candidate.get('evidence') in FRAME_EVIDENCE
    counts['closed_bytes'] += candidate.get('extent_bytes') or 0 if closed else 0
    return counts


def verdict(counts, functions, detected_bytes):
    """complete, doubtful or incomplete, with the reasons, from the last scan's counts; None before one."""
    if not counts or not functions:
        return None
    share = detected_bytes / ((detected_bytes + counts['closed_bytes']) or 1)
    incomplete, doubtful = [], []
    if share < INCOMPLETE_SHARE:
        incomplete.append(f"detected functions cover {share:.0%} of the code found")
    elif share < DOUBTFUL_SHARE:
        doubtful.append(f"detected functions cover {share:.0%} of the code found")
    if counts['called'] >= max(CALLED_FLOOR, CALLED_SHARE * functions):
        incomplete.append(f"{counts['called']} called code regions start no detected function")
    if counts.get('unmapped', 0) >= max(UNMAPPED_FLOOR, UNMAPPED_SHARE * functions):
        incomplete.append(f"{counts['unmapped']} called addresses lie in no loaded segment")
    if counts['frames'] >= max(FRAMES_FLOOR, FRAMES_SHARE * functions):
        doubtful.append(f"{counts['frames']} stack-frame regions lie outside every function")
    state = 'incomplete' if incomplete else 'doubtful' if doubtful else 'complete'
    return {'state': state, 'reasons': incomplete + doubtful, 'share': round(share, 4), **counts}


LIMITS=('candidate_limit','mapping_limit','pointer_probe_limit','callback_scan_limit','hint_scan_limit')


def _view(net, proj, kind, build):
    # Target decoding is diagnostic work, not a per-poll scan. Function edits
    # invalidate the map revision; audit reviews and project mappings have their own keys.
    store = net.project_store(proj['id'])
    if getattr(store._local, 'in_tx', False):
        # Inside a write transaction the versions are read from its own rows (Store.read_version), so an entry the
        # committed rows built at the same versions is still the answer; anything built here is never stored. Every
        # claim rechecks the blocked set under the project's writer (Network.claim_row): rebuilding it there scanned
        # every open function's bytes while every other writer of the game waited.
        found, value = store.read_cache.peek((kind, proj['id']), _version(net, proj, kind))
        return value if found else build()
    return store.read_cache.get((kind, proj['id']), _version(net, proj, kind), build)


def _version(net, proj, kind):
    if kind in ('coverage-boundaries','boundary-blocked'):
        cfg = net.cfg(proj)
        return (net.project_store(proj['id']).read_version('targets',proj['id']), net.project_store(proj['id']).read_version('naming',proj['id']),
                net.project_store(proj['id']).read_version('compiler_rows',proj['id']), proj['arch'], proj['big_endian'], cfg.get('kind'), cfg.get('platform'))
    audit = net.project_store(proj['id']).one('SELECT value FROM settings WHERE key=?', code_audit_reviews.key(proj['id']))
    return (net.project_store(proj['id']).read_version('targets', proj['id']), net.project_store(proj['id']).read_version('naming', proj['id']), net.project_store(proj['id']).read_version('compiler_rows', proj['id']),
            proj['config'], audit['value'] if audit else None)



def boundaries(net, proj):
    return _view(net, proj, 'coverage-boundaries', lambda: _boundaries(net, proj))


def _boundaries(net,proj):
    """Compute a review state from frozen bytes, including legacy assembly classifications.

    Keep the persisted status, claims and history: an operator decision is not
    erased, but neither can that decision hide an incomplete extent in progress.
    """
    if not net.is_rom(proj):return []
    import json

    from .boundary_repairs import reason
    console=net.console(proj);out=[]
    # Preserve complete target bytes. Page their hex representation with scalar
    # metadata to avoid one native SQLite/Python handoff per field and function.
    # No source/header payloads or SQL Python decoder callbacks are involved.
    pages=net.project_store(proj['id']).all(f"""WITH candidates AS (
        SELECT name,vram,size,CASE WHEN target IS NULL THEN NULL ELSE hex(target) END AS target,status,meta,
               row_number() OVER () AS ordinal
        FROM functions WHERE project_id=? AND {IN_BUILD} AND status!='matched')
        SELECT json_group_array(json_array(name,vram,size,target,status,meta)) AS packet
        FROM candidates GROUP BY (ordinal-1)/128 ORDER BY min(ordinal)""",proj['id'])
    fields=('name','vram','size','target','status','meta')
    pages.reverse()
    while pages:
        # Drop encoded pages as they expand instead of retaining both forms.
        for values in json.loads(pages.pop()['packet']):
            row=dict(zip(fields,values))
            row['target']=bytes.fromhex(row['target']) if row['target'] is not None else None
            if warning:=reason(console,row):
                out.append({'function':row['name'],'vram':row['vram'],'size':row['size'],'stored_status':row['status'],
                            'analysis_state':'boundary_review','reason':warning,'override':bool(json.loads(row['meta'] or '{}').get('boundary_override'))})
    return out


def snapshot(net, proj):
    return _view(net, proj, 'code-coverage', lambda: _snapshot(net, proj))


def _snapshot(net,proj):
    """Cheap current boundary checks plus the last scoped CPU gap audit, never an implicit completion."""
    if not net.is_rom(proj):return None
    all_findings=boundaries(net,proj)
    findings=[r for r in all_findings if not r.get('override')]
    classified=net.project_store(proj['id']).one("SELECT COUNT(*) n,COALESCE(SUM(size),0) bytes FROM functions WHERE project_id=? AND json_extract(meta,'$.boundary_classification') IS NOT NULL",proj['id'])
    counts=net.project_store(proj['id']).one(f"SELECT COUNT(*) total,SUM(status='open') open,SUM(size) bytes FROM functions WHERE project_id=? AND {IN_BUILD}",proj['id'])
    supported=proj['arch']=='mips'
    state=code_audit_reviews.load(net,proj['id']) if supported else {'report':None}
    report=state['report'];queue_empty=bool(counts['total'] and not counts['open'])
    unresolved=0
    if report:
        unresolved=code_audit_reviews.unresolved(net,proj['id'],state)
        # A confirmed-code review is still missing code until it is recovered into
        # the project. Acknowledging a warning cannot turn it into a match.
    limits=bool(report and any(report.get(k) for k in LIMITS))
    status=('unsupported' if not supported else 'required' if not report else
            'needs_review' if findings or unresolved or limits else 'no_pending_findings')
    return {'scope':'detected code only','whole_game_complete':False,'supported':supported,
            'detected_bytes':counts['bytes'] or 0,'incomplete_entries':findings,
            'reviewed_entries':sum(bool(r.get('override')) for r in all_findings),'classified_noncode':dict(classified),
            'incomplete_assembly':sum(r['stored_status']=='asm' for r in findings),
            'audit_state':status,'audit_stale':state.get('stale',False),
            'audit_revision':code_audit_reviews.revision(net,proj['id']) if supported else None,
            'audit_required':supported and not report,'queue_empty':queue_empty,
            'completion_audit_required':queue_empty and supported and not report,
            'unresolved_candidates':unresolved,'search_limited':limits,
            'completeness':verdict(report.get('completeness') if report else None,counts['total'] or 0,counts['bytes'] or 0),
            'raw_bytes':report.get('gap_bytes',0) if report else None,
            'interior_bytes':report.get('interior_bytes',0) if report else None,
            'note':'Percentages cover detected candidates. Raw regions can contain code, data or microcode. An empty queue or an identical rebuild does not establish whole-game completion.'}
