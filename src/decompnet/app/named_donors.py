"""Same-name verified C leads across project modes, with bounded destination-judged trials.

A meaningful name selects candidates, never establishes identity or a match. ROM contexts are
private and promoted only on improvement; imported destinations keep their own build/header setup.
"""
import hashlib
import json
import re
import time

from .. import toolchains
from ..forks import csource
from ..network import NetworkError
from ..project import compiler_for
from ..repair_feedback import trial as repair_trial
from ..rom.symbols import AUTO_NAME
from . import (
    donor_sources,
    draft_repairs,
    free_candidates,
    repair_asm,
    repair_ranking,
    shared_reuse,
    source_preparation,
)
from .cross_fanout import Fanout, count
from .permute import Permuter
from .similar_matches import trial_key

MAX_FUNCTIONS=64
MAX_DONORS=2
MAX_REPAIRS=6
MAX_SECONDS=45
MAX_ATTEMPTS=32


def meaningful(name):
    return (re.fullmatch(r'[A-Za-z_]\w*',name) is not None and len(name)>=3 and not AUTO_NAME.match(name)
            and not re.match(r'(?:FUN_|sub_|nullsub_|thunk_|loc_)[0-9A-Fa-f]+$',name))


def their_compiler(net, agent, proj, b, other, a, source, label):
    """The donor's C once more with the compiler settings the donor game builds it with, when they differ (ROM to
    ROM only). A GSM audio decoder two N64 games share was built with IDO 7.1 in both while the destination's
    neighbours are KMC GCC: the same-name trial scored 99634 under KMC on every pass, and the donor's C, its callee
    renamed, was byte-identical under the donor's IDO profile. On a match the settings become this function's only
    (regional._with_their_compiler); a miss is remembered per source and settings, so it is tried once."""
    if net.fork_slug(proj['slug']) or net.fork_slug(other['slug']):
        return None
    from . import regional
    theirs = compiler_for(net.cfg(other), a['vram'], a)
    current = net.project_store(proj['id']).one("SELECT * FROM functions WHERE id=? AND status='open'", b['id'])
    if current is None:
        return None
    mine = compiler_for(net.cfg(net.project_row(proj['slug'])), current['vram'], current)
    if (theirs['toolchain'], list(theirs['flags'])) == (mine['toolchain'], list(mine['flags'])):
        return None
    key = 'named-donor-their-compiler-v1:' + hashlib.sha256(json.dumps(
        [source, theirs['toolchain'], list(theirs['flags']), current['target'].hex() if current['target'] else ''],
        ).encode()).hexdigest()
    store = net.project_store(proj['id'])
    if store.one('SELECT 1 FROM reuse_trials WHERE function_id=? AND signature=?', b['id'], key):
        return None
    origin = f" in {other['name']}, a same-name donor ({label})"
    outcome = regional._with_their_compiler(net, agent, net.project_row(proj['slug']), other, a, current, source,
                                            origin, 1.0)
    if outcome == 'skip':
        return outcome  # (unsure: tried again next pass)
    outcome = outcome or 'miss'
    reason = f"same-name donor; {label}; with the donor's compiler {theirs['toolchain']}"
    with store.tx() as db:
        db.execute('INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,?,?,?)',
                   (b['id'], key, outcome, reason, json.dumps({})))
    record(net, proj, current, other, a, outcome, reason)
    return outcome


def targets(net, proj, only=None, *, manual=False):
    # Keep payloads out of discovery. Read a function body only once it has a donor.
    store = net.project_store(proj['id'])
    rows = [r for r in store.all("SELECT id,name FROM main.functions WHERE project_id=? AND status='open' ORDER BY id",
                                 proj['id']) if meaningful(r['name']) and (only is None or r['id'] in only)]
    if manual:
        return rows
    cursor = store.one('SELECT value FROM settings WHERE key=?', 'named-donor-cursor:' + str(proj['id']))
    after = int(cursor['value']) if cursor else -1
    return ([r for r in rows if r['id'] > after] + [r for r in rows if r['id'] <= after])[:MAX_FUNCTIONS]


def raw(net,other,a,proj,b):
    if net.fork_slug(other['slug']):
        return donor_sources.imported(net,other,a)
    source=a['matched_source']
    if not source or csource.is_stub(source):
        return []
    context=net._context(other['id'],a['unit'])
    return [(source,context['header'] if context else '', 'verified ROM source')]


def prepared(net,proj,b,a,source,header,label,job):
    """Prepare imported donors once per actual source/header/compiler content, never once per pass."""
    if net.fork_slug(proj['slug']):
        # The imported destination already has its own include/type closure. Foreign SDK
        # headers must not replace it. Missing types remain an ordinary compiler diagnostic.
        return source,''
    if label=='verified ROM source':
        return source,header
    settings=compiler_for(net.cfg(proj),b['vram'], b)
    key='named-donor-prep-v1:'+donor_sources.signature(source,header,settings)
    old=net.project_store(proj['id']).one('SELECT outcome,feedback,reason FROM reuse_trials WHERE function_id=? AND signature=?',b['id'],key)
    if old:
        if old['outcome']=='prepared':
            pair=json.loads(old['feedback'])
            return pair['source'],pair['header']
        raise NetworkError(old['reason'])
    if free_candidates.exhausted(job):
        raise NetworkError('Named donor preparation budget reached; run Autopilot again.')
    count(job,reuse_attempts=1)  # preprocessing consumes this pass's CPU budget too
    try:
        pair=donor_sources.preprocess(net,proj,b,source,header)
    except NetworkError as error:
        with net.project_store(proj['id']).tx() as db:
            db.execute('INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason) VALUES(?,?,?,?)',
                       (b['id'],key,'prepare-error',str(error)))
        raise
    with net.project_store(proj['id']).tx() as db:
        db.execute('INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,?,?,?)',
                   (b['id'],key,'prepared',label,json.dumps(dict(zip(('source','header'),pair)))))
    return pair


def destination_scope(net,proj,fn):
    if net.fork_slug(proj['slug']):
        from .source_lead_analysis import destination
        return destination(net,proj,fn)
    # ROM donor trials supply their complete private header. A successful promotion
    # changes the old unit/header, but neither was used to compile this candidate.
    # Include the actual candidate header in trial_key, and all linker inputs here.
    cfg=net.cfg(proj)
    symbols=[tuple(r) for r in net.project_store(proj['id']).all('SELECT name,address,size,kind FROM symbols WHERE project_id=? ORDER BY name',proj['id'])]
    payload=[cfg.get('gp'),cfg.get('rom'),proj['arch'],proj['big_endian'],fn['size'],symbols]
    return hashlib.sha256(repr(payload).encode()).hexdigest()


def record(net,proj,b,other,a,outcome,reason):
    with net.project_store(proj['id']).tx() as db:
        db.execute('INSERT INTO cross_game_attempts(project_id,function_id,source_project_id,source_function_id,outcome,reason,created_at) VALUES(?,?,?,?,?,?,?)',
                   (proj['id'],b['id'],other['id'],a['id'],outcome,reason[:600],time.time()))


def run(twins,slug,job=None,*,only=None):
    from .twins import Job
    net=twins.net
    proj=net.project_row(slug)
    if slug in net.links and not getattr(job, 'cross_exhaustive', False):
        return 0
    job=job if job is not None else Job()
    free_candidates.budget(job)
    manual = getattr(job, 'cross_exhaustive', False)
    deadline = job.reuse_deadline if manual else min(job.reuse_deadline, time.monotonic() + MAX_SECONDS)
    ceiling = job.reuse_limit if manual else min(job.reuse_limit, job.reuse_attempts + MAX_ATTEMPTS)
    def exhausted():
        return free_candidates.exhausted(job) or time.monotonic()>=deadline or job.reuse_attempts>=ceiling
    others = list(shared_reuse.compatible(net, proj, donor_slug=getattr(job, 'donor_slug', '') or None))
    if not manual:
        others = others[:64]
    worker=Permuter(net)
    agent,_=net.local_agent('autopilot-named-donors')
    matched=0
    store = net.project_store(proj['id'])
    eligible = targets(net, proj, only, manual=manual)
    from .cross_game_progress import report as publish_progress
    if manual and eligible:
        names = json.dumps([row['name'] for row in eligible])
        from collections import defaultdict
        by_name = defaultdict(list)
        for index, other in enumerate(others):
            if exhausted():
                return matched
            publish_progress(job, 'Indexing same-name donors', game=other['name'], done=index, total=len(others))
            for row in net.project_store(other['id']).all(
                "SELECT id,name FROM main.functions WHERE project_id=? AND status='matched' AND "
                "name IN (SELECT value FROM json_each(?)) ORDER BY id", other['id'], names):
                by_name[row['name']].append((other, row['id']))
    def check(selected):
        """The same-name donors of one function, tried in order; how many matched (0 or 1). Runs in the fan-out."""
        found = 0
        fid = selected['id']
        if not manual:
            with store.tx() as db:
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', ('named-donor-cursor:' + str(proj['id']), str(fid)))
        if store.one('SELECT 1 FROM claims WHERE function_id=? AND expires_at>?', fid, time.time()):
            return found
        if manual:
            donors = by_name[selected['name']]
        else:
            donors = [(other, row['id']) for other in others for row in net.project_store(other['id']).all(
                "SELECT id FROM main.functions WHERE project_id=? AND status='matched' AND name=? ORDER BY id LIMIT ?",
                other['id'], selected['name'], MAX_DONORS)]
            if donors:
                # A failed pair must not permanently hide a useful third project.
                cursor_key = 'named-donor-project-cursor:' + str(fid)
                old_cursor = store.one('SELECT value FROM settings WHERE key=?', cursor_key)
                offset = int(old_cursor['value']) % len(donors) if old_cursor else 0
                donors = donors[offset:] + donors[:offset]
                with store.tx() as db:
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (cursor_key, str((offset + MAX_DONORS) % len(donors))))
                donors = donors[:MAX_DONORS]
        if not donors:
            return found
        b = store.one("SELECT * FROM functions WHERE id=? AND status='open' AND name=?", fid, selected['name'])
        if b is None:
            return found
        for other, donor_id in donors:
            if exhausted():
                break
            a = net.project_store(other['id']).one("SELECT * FROM functions WHERE id=? AND status='matched' AND name=?",
                                                  donor_id, b['name'])
            if a is None:
                continue
            try:
                choices=raw(net,other,a,proj,b)
            except (NetworkError,OSError,ValueError,toolchains.ToolchainError) as error:
                # Visible but no fake compilation/match. Another donor can still help.
                record(net,proj,b,other,a,'skip','same-name donor unavailable: '+str(error))
                continue
            for source,header,label in choices[:2]:
                if exhausted():break
                try:
                    source,header=prepared(net,proj,b,a,source,header,label,job)
                except (NetworkError,toolchains.ToolchainError) as error:
                    record(net,proj,b,other,a,'skip',str(error))
                    continue
                # No claims or shared-header edits merely to discover or preprocess a donor.
                if not worker._hold(agent,b,count_turn=False,seconds=min(300, max(1, deadline-time.monotonic()))):
                    continue
                try:
                    origin=f"{a['name']} in {other['name']}; {label}".replace('*/','* /').replace('\n',' ')
                    comment=f"/* Same-name source lead: {origin}. Destination verification required. */\n"
                    queue=[('named_donor',comment+source)]
                    repaired=False
                    for family,candidate in queue:
                        if exhausted():break
                        current=net.project_store(proj['id']).one('SELECT * FROM functions WHERE id=?',b['id'])
                        if not current or current['status']!='open':break
                        fresh=net.project_row(slug)
                        fork=net.fork_slug(slug)
                        scope=destination_scope(net,fresh,current)
                        settings=compiler_for(net.cfg(fresh),current['vram'], current) if not fork else {}
                        key='named-donor-trial-v1:'+trial_key(candidate,header,settings,current,[scope])
                        old=net.project_store(proj['id']).one('SELECT outcome,feedback FROM reuse_trials WHERE function_id=? AND signature=?',b['id'],key)
                        if old and old['outcome']!='match':
                            score=json.loads(old['feedback'] or '{}').get('score')
                            if score is None or current['best_score'] is not None and score>=current['best_score']:
                                continue
                        count(job,reuse_attempts=1,cross_candidates=1,cross_tried=1)
                        score=None
                        try:
                            with repair_trial({'kind':'same-name donor','family':family,'source_project':other['slug'],'source_function':a['name']}):
                                score=source_preparation.attempt(worker,fresh,current,candidate,header,agent,fork,
                                     lead={'symbol':a['name'],'file':a['unit'],'family':'same-name verified source'})
                            accepted=net.project_store(proj['id']).one('SELECT status FROM functions WHERE id=?',b['id'])['status']=='matched'
                            outcome='match' if score==0 and accepted else 'miss'
                            reason=f'same-name donor; {label}; {family}; score {score}'
                        except (NetworkError,toolchains.ToolchainError) as error:
                            # Cache candidate compile/link rejections, but not claim/input races or
                            # unavailable tools. A context/target/profile change creates a new key.
                            if str(error).startswith(('Prepared C did not compile','Prepared declarations emitted','Prepared C could not be linked')):
                                with net.project_store(proj['id']).tx() as db:
                                    db.execute('INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,?,?,?)',
                                               (b['id'],key,'error',str(error),json.dumps({'score':None})))
                            record(net,fresh,current,other,a,'skip',str(error));continue
                        with net.project_store(proj['id']).tx() as db:
                            db.execute('INSERT OR REPLACE INTO reuse_trials(function_id,signature,outcome,reason,feedback) VALUES(?,?,?,?,?)',
                                       (b['id'],key,outcome,reason,json.dumps({'score':score})))
                        record(net,fresh,current,other,a,outcome,reason)
                        if outcome=='match':
                            found+=1;count(job,cross_matched=1,reuse_matched=1,reuse_bytes=b['size'] or 0)
                            break
                        # One bounded deterministic follow-up. Do not use random AI or change flags.
                        if not repaired and score is not None:
                            repaired=True
                            labels={}
                            context=net.forks.permuter_header(slug,b['name']) if fork else header
                            variants=draft_repairs.variants(candidate,b['name'],shared_reuse.machine(net,proj)[0],
                                                            repair_asm.current(net,fresh,b['asm'] or '',candidate),
                                                            labels=labels,header=context,limit=None,entry_scope=draft_repairs.promoted_entry_repairs.scope(net,proj,b))
                            order=repair_ranking.order(dict.fromkeys(labels.get(s,'local_repair') for s in variants),
                                                       repair_ranking.evidence(net,b['id'],agent.id),arch=proj['arch'])
                            variants.sort(key=lambda s:order.index(labels.get(s,'local_repair')))
                            queue.extend((labels.get(s,'local_repair'),s) for s in variants[:MAX_REPAIRS])
                finally:
                    worker._let_go(agent,b)
                if exhausted() or found:break
                if their_compiler(net,agent,proj,b,other,a,comment+source,label)=='match':
                    found+=1;count(job,cross_matched=1,reuse_matched=1,reuse_bytes=b['size'] or 0)
                    break
            if not store.one("SELECT 1 FROM functions WHERE id=? AND status='open'", b['id']):break
        return found

    with Fanout(job, purpose='Cross-game same-name trials', project=slug) as fanout:
        total = len(eligible)

        def finished_one(selected):
            # Progress is functions finished, not functions queued: the bar used to reach 31/32 as the last one was
            # queued and then sat there while the in-flight trials (each many compiles) ran for minutes.
            def run():
                try:
                    return check(selected)
                finally:
                    publish_progress(job, 'Checking same-name source candidates', function=selected['name'],
                                     done=fanout.finished + 1, total=total)
            return run
        for index, selected in enumerate(eligible):
            if exhausted() or fanout.stopped():
                break
            publish_progress(job, 'Checking same-name source candidates', function=selected['name'], done=fanout.finished, total=total)
            fanout.submit(selected['id'], finished_one(selected),
                          meta={'game': proj['name'] if 'name' in proj.keys() else slug, 'function': selected['name']})
    return matched + fanout.matched
