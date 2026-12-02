"""Persist bounded generation/compiler/link diagnostics independently of matching history."""
import copy
import hashlib
import json
import time
from functools import cache
from importlib import metadata

PREFIX = 'machine-draft:'
GENERATION_PREFIX = 'machine-draft-generation:'
# Bump when optional initial-draft trials change, so completed misses can retry.
REPAIR_REVISION = 30  # 30: stores to a number become word stores, branches out of a function drafted as returns; 29: IDO void pointer steps, null for numbers; 28: switches through missing tables drafted around; 27: written argument registers declared; 26: calls through computed addresses cast, stack-slot function pointers; 25: GCC pointer/float word repairs; 24: double-to-unsigned fences too; 23: IDO float-to-unsigned fences drafted as truncations, float bases of fields repaired
# 22: pointer bits read as floats, denormal float words, labels before a brace, longer compile-error repair runs
# 21: drafts retry with the compile-error repairs for IDO casts, typed table calls, argument counts and SN64 diagnostics. 20: see DRAFT_REVISION. 19: see DRAFT_REVISION; 18: see DRAFT_REVISION; 17: see DRAFT_REVISION; 16: see DRAFT_REVISION; 15: see DRAFT_REVISION; 14: see DRAFT_REVISION; 13: see DRAFT_REVISION; 12: more m2c draft repairs (see DRAFT_REVISION); 11: m2c drafts that never compiled (64-bit FPU doubles, KSEG0-stripped jump tables, undeclared slots, pointer and void types, argument counts) retry; 7: drafts repaired from the compiler's diagnostics (app/compile_error_repair.py), 8: assembly set aside and entry loops drafted, 9: oversized drafts compacted, a self-call's arguments converted; 10: the source guard admits a 190 KB draft; so functions with no saved C retry


@cache
def repairs():
    """What a draft that never compiled was repaired with. A newer repair library or revision is worth another try;
    a draft that did compile keeps its verdict, so a library release (several a day) rejudges only the failures."""
    return f"{REPAIR_REVISION}:{metadata.version('decomprepair')}"


def tried_everything(report):
    """Whether there is nothing new to try for the function this report is about."""
    return bool(report.get('scored') or report.get('matched') or report.get('repairs') == repairs())


def reusable(report, input_key, compiler):
    """A complete receipt is reusable only when the judge inputs are captured."""
    flags = compiler.get('flags') or ()
    if isinstance(flags, str):
        flags = flags.split()
    from ..compiler import _captured_include_paths
    external = compiler.get('cmd') or compiler.get('ro_paths') or not _captured_include_paths(flags)
    return (not external and report.get('key') == input_key and report.get('complete')
            and tried_everything(report))


def generation(net, fid, *, project_id=None):
    store = net.project_store(project_id) if project_id is not None else net.store
    row = store.one('SELECT value FROM settings WHERE key=?',GENERATION_PREFIX+str(fid))
    return int(row['value']) if row else 0


def key(plan, header, data, fn):
    return hashlib.sha256(repr((REPAIR_REVISION, plan, header, data, fn['target'], fn['relocs'])).encode()).hexdigest()


def read(net, fid, *, project_id=None):
    store = net.project_store(project_id) if project_id is not None else net.store
    from .trial_bookkeeping import lookup
    cached=lookup(store,('draft-report',fid))
    if cached is not None:return copy.deepcopy(cached)
    row = store.one('SELECT value FROM settings WHERE key=?', PREFIX+str(fid))
    if not row:
        return {}
    try:return json.loads(row['value'])
    except (ValueError,TypeError):return {}


def save(net, fid, report, *, project_id=None, batch_complete=False):
    report = dict(copy.deepcopy(report), updated_at=time.time())
    store = net.project_store(project_id) if project_id is not None else net.store
    from .trial_bookkeeping import count
    # The receipt is advisory. Completed work and its exact verdict are already durable.
    # Keep the newest receipt in the lane's batch. A delayed write cannot replace
    # a later receipt published by a different worker.
    count(store, """INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET
                 value=excluded.value WHERE CASE WHEN json_valid(settings.value) THEN
                    COALESCE(json_extract(settings.value,'$.updated_at'),0) <= json_extract(excluded.value,'$.updated_at')
                    AND json_remove(settings.value,'$.updated_at') IS NOT json_remove(excluded.value,'$.updated_at')
                 ELSE 1 END""",
          (PREFIX+str(fid),json.dumps(report)),1,immediate=bool(report.get('complete') and not batch_complete),
          memo=(('draft-report',fid),report))


def failure(report, phase, family, reason):
    report.setdefault('failures', [])
    item = {'phase':phase, 'family':family, 'reason':str(reason)[-3000:]}
    if item not in report['failures']:
        report['failures'] = (report['failures']+[item])[-8:]


def summary(report):
    if not report:return ''
    state = 'matched' if report.get('matched') else 'scored' if report.get('scored') else 'compiled; linking needs review' if report.get('compiled') else 'no compiling draft'
    if report.get('matched') and report.get('host_confirmed') is False:
        state = 'locally matched; awaiting host confirmation'
    failures = report.get('failures') or []
    reason = (' Last '+failures[-1]['phase']+': '+failures[-1]['reason'][-500:]) if failures else ''
    return 'Machine draft check: '+state+'.'+reason
