"""Local evidence for turning successful manual repairs into future deterministic rules.

A judge verdict is evidence of a match; an agent's explanation is a hypothesis, never a new rule.
The shared recorder handles every architecture and both ROM and imported-project modes.
"""
from __future__ import annotations

import contextvars
import difflib
import hashlib
import json
import logging
import threading
import time
from contextlib import contextmanager
from functools import wraps

from .network import NetworkError
from .project import compiler_for
from .repair_changes import NO_FAILED_BASELINE
from .repair_comparison import differences as settings_differences

AGENT_CATEGORIES = ('types', 'casts', 'constants', 'addresses', 'signatures', 'layout',
                    'temporaries', 'expression_order', 'memory_access_order', 'control_flow', 'compiler_settings', 'other')
CATEGORIES = ('unclassified', *AGENT_CATEGORIES, NO_FAILED_BASELINE)
BASELINE_MIGRATION = 'repair-baseline-category-v1'
# The files whose DDL `RepairFeedback.__init__` runs: a change to any of them re-runs it (schema_stamp.py).
SCHEMA_MODULES = ('repair_feedback.py', 'repair_corpus.py', 'payload_storage.py', 'payload_sizes.py', 'payload_links.py',
                  'large_text_storage.py', 'repair_archive.py', 'repair_profile_index.py')
STATES = ('new', 'reviewed', 'implemented', 'dismissed')
SCHEMA = (
    '''CREATE TABLE IF NOT EXISTS repair_attempt_settings(
        attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE, settings TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS repair_attempt_mismatches(
        attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE, signature TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS repair_attempt_provenance(
        attempt_id INTEGER PRIMARY KEY REFERENCES attempts(id) ON DELETE CASCADE, provenance TEXT NOT NULL)''',
    '''CREATE TABLE IF NOT EXISTS repair_examples(
        id INTEGER PRIMARY KEY AUTOINCREMENT, project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
        function_id INTEGER NOT NULL REFERENCES functions(id) ON DELETE CASCADE,
        attempt_id INTEGER REFERENCES attempts(id) ON DELETE CASCADE,
        before_attempt_id INTEGER REFERENCES attempts(id) ON DELETE SET NULL, agent_id INTEGER, created_at REAL NOT NULL, evidence TEXT NOT NULL,
        category TEXT NOT NULL DEFAULT 'unclassified', explanation TEXT NOT NULL DEFAULT '',
        automation TEXT NOT NULL DEFAULT '', review_note TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'new')''',
    'CREATE INDEX IF NOT EXISTS idx_repair_examples_project ON repair_examples(project_id,id)',
    '''CREATE TABLE IF NOT EXISTS repair_example_votes(
        example_id INTEGER NOT NULL REFERENCES repair_examples(id) ON DELETE CASCADE,
        agent_id INTEGER NOT NULL, PRIMARY KEY(example_id,agent_id))''',
    "CREATE INDEX IF NOT EXISTS idx_repair_examples_category ON repair_examples(project_id,category,id DESC) "
    "WHERE status!='dismissed'",
    'CREATE INDEX IF NOT EXISTS idx_repair_examples_attempt ON repair_examples(attempt_id)',
    'CREATE INDEX IF NOT EXISTS idx_repair_examples_function ON repair_examples(function_id,id)',
)


_TRIAL = contextvars.ContextVar('repair_trial', default=None)
_ANNOTATION = contextvars.ContextVar('repair_annotation', default=None)
_MATCHES = contextvars.ContextVar('repair_matches', default=None)
_SKIP_CAPTURE = contextvars.ContextVar('skip_repair_capture', default=False)


def capture_suppressed():
    return _SKIP_CAPTURE.get()


@contextmanager
def without_capture(enabled=True):
    if not enabled:
        yield
        return
    token = _SKIP_CAPTURE.set(True)
    try:
        yield
    finally:
        _SKIP_CAPTURE.reset(token)


def inherit_capture_policy(fn):
    if not capture_suppressed():
        return fn

    @wraps(fn)
    def run(*args, **kwargs):
        with without_capture():
            return fn(*args, **kwargs)
    return run


@contextmanager
def submission(fn, agent_id, category, change, automation, suggested_category):
    """Attach advisory metadata to the explicitly submitted function, including in project builds."""
    label = (category or ('other' if change or suggested_category else '')).strip()
    if label and label not in ('unclassified', *AGENT_CATEGORIES):
        suggested_category = suggested_category or label
        change = f'[Original category: {label[:80]}] {change}' if change else ''
        label = 'other'
    proposal = _suggestion(label, suggested_category)
    saved = []
    token = _ANNOTATION.set(((fn['project_id'], fn['id'], agent_id),
                             (label or 'unclassified', change.strip()[:3000], automation.strip()[:3000], proposal), saved))
    try:
        yield saved
    finally:
        _ANNOTATION.reset(token)


@contextmanager
def track_matches(slug, agent_id):
    matches = []
    token = _MATCHES.set((slug, agent_id, matches))
    try:
        yield matches
    finally:
        _MATCHES.reset(token)


def _suggestion(category, text):
    return ' '.join((text or '').split())[:80] if category == 'other' else ''



@contextmanager
def trial(provenance):
    token = _TRIAL.set(provenance)
    try:
        yield
    finally:
        _TRIAL.reset(token)


def current_trial():
    return _TRIAL.get()


def validated_provenance(provenance, source_hash):
    """Cascaded matches must not inherit the triggering candidate's rewrite attribution."""
    if provenance and provenance.get('source_sha256') and provenance['source_sha256'] != source_hash:
        return {'kind':'inherited repair context','origin':provenance,
                'note':'The recorded rewrite source hash differs from this candidate; do not mine it as a direct rewrite.'}
    return provenance


def _settings(proj, fn):
    cfg = json.loads(proj['config'])
    if cfg.get('kind') == 'fork':
        # The build system owns per-file flags/includes; a global compiler name cannot stand in for them.
        return {'mode': 'project', 'platform': cfg.get('platform'), 'declared_compiler': cfg.get('compiler'),
                'version': cfg.get('version'), 'unit': fn['unit'], 'per_file_flags_recorded': False}
    return {'mode': 'rom', 'platform': cfg.get('platform'), 'compiler': compiler_for(cfg, fn['vram'], fn) if cfg.get('compiler') else None,
            'settings_source': 'project configuration at recording; temporary compile overrides may differ',
            'gp': cfg.get('gp'), 'big_endian': bool(proj['big_endian']),
            'rom': {key: cfg.get('rom', {}).get(key) for key in ('sha1', 'game_code', 'region', 'byte_order')}}



def _same_recheck(old, new):
    """Compare frozen judging inputs and repair attribution, ignoring fresh record IDs."""
    from .repair_review import identity
    def failure(evidence, key):
        row = evidence.get(key) or {}
        return tuple(row.get(field) for field in ('source_sha256', 'score', 'settings'))
    return (identity({'evidence': old}) == identity({'evidence': new})
            and old.get('via') == new.get('via')
            and old.get('provenance') == new.get('provenance')
            and failure(old, 'before') == failure(new, 'before')
            and failure(old, 'previous') == failure(new, 'previous'))


class RepairFeedback:
    def __init__(self, net, *, store=None, project=None, root=None):
        self.net, self.store = net, net.store if store is None else store
        self.project, self.root = project, root or self
        if root is None:
            self._lock = threading.RLock()
            self._services = {net.store:self}
        from . import store as storage
        if storage.ATTACH_ONLY:
            return  # a reader process (app/tool_reader.py): the app makes and upgrades these tables
        from . import schema_stamp
        if schema_stamp.current(self.store, 'repair-feedback', *SCHEMA_MODULES):
            return  # already set up for this code: no write transaction, no DDL (schema_stamp.py)
        with self.store.tx() as db:
            for statement in SCHEMA:
                db.execute(statement)
            columns = {row['name'] for row in db.execute('PRAGMA table_info(repair_examples)')}
            if 'suggested_category' not in columns:
                db.execute("ALTER TABLE repair_examples ADD COLUMN suggested_category TEXT NOT NULL DEFAULT ''")
            from .repair_corpus import SCHEMA as corpus_schema
            db.execute(corpus_schema)
            from .payload_storage import install as install_payloads
            install_payloads(db,'repair_examples')
            from .large_text_storage import install as install_large
            install_large(db, ('repair_attempt_settings','repair_attempt_provenance'))
            self.store._track_reads('repair_examples', 'repair_profiles', 'evidence,project_id')
            from .repair_profile_index import install
            install(db)
            if not db.execute('SELECT 1 FROM settings WHERE key=?', (BASELINE_MIGRATION,)).fetchone():
                # An archived baseline can outlive the attempt row it came from.
                db.execute("UPDATE repair_examples SET category=? WHERE category IN ('other','unclassified') "
                           "AND before_attempt_id IS NULL AND CASE WHEN json_valid(evidence) "
                           "THEN json_type(evidence,'$.after')='object' AND "
                           "COALESCE(json_type(evidence,'$.before'),'null')='null' ELSE 0 END",
                           (NO_FAILED_BASELINE,))
                db.execute("INSERT INTO settings VALUES(?,'1')", (BASELINE_MIGRATION,))
            # Older automatic captures predate their implemented default. Preserve deliberate
            # reviews and agent annotations; only move untouched, provenance-backed captures.
            db.execute("UPDATE repair_examples SET status='implemented',review_note=? WHERE status='new' "
                       "AND explanation='' AND automation='' AND review_note='' "
                       "AND json_extract(evidence,'$.provenance.kind')='deterministic draft repair' "
                       "AND (json_extract(evidence,'$.provenance.source_sha256') IS NULL OR "
                       "json_extract(evidence,'$.provenance.source_sha256')=json_extract(evidence,'$.after.source_sha256'))",
                       ('Already produced by an automatic repair; retained for regression review.',))
            schema_stamp.stamp(db, 'repair-feedback', *SCHEMA_MODULES)

    def for_project(self, project):
        store = self.net.project_store(project)
        root = self.root
        with root._lock:
            cached = root._services.get(store)
        if cached is not None:return cached
        # Schema setup may take a project writer; never hold the shared registry
        # mutex while waiting for it (captures can already hold that writer).
        pid = project if isinstance(project,int) else self.net._project(project)['id']
        service = RepairFeedback(self.net,store=store,project=pid,root=root)
        with root._lock:return root._services.setdefault(store,service)

    def services(self, open_only=False):
        """Every project's service; with open_only, only the projects already open. Background work (the analysis
        queue) asks that way: it opened all 302 projects of a home, minutes after a start, to look for queued work,
        which waits in an idle project's database until the project opens (repair_outcomes.resume)."""
        if self.project is not None:return [self]
        files = getattr(self.net, '_project_files', None)
        if open_only and files is not None:
            with files.lock:ids = [pid for pid in files.opened if pid not in files.removed]
            found = []
            for pid in ids:
                try:found.append(self.for_project(pid))
                except (NetworkError, ValueError):continue  # removed meanwhile
            return found
        return [self.for_project(ids[0]) if ids else self for store, ids in self.net.project_stores()]

    def owner(self, case_id):
        found = [service for service in self.services() if service.store.one('SELECT 1 FROM main.repair_examples WHERE id=?',case_id)]
        if len(found)>1:raise NetworkError('This repair ID exists in several project databases. Restore a consistent backup.')
        if not found:raise NetworkError('No repair example exists in this project.')
        return found[0]

    def export_database(self, path):
        reviews = []
        for service in self.services():
            reviews.extend(tuple(r) for r in service.store.all(
                'SELECT e.evidence_archive,e.id,p.slug,f.name,e.category,e.explanation,e.automation,e.status,e.review_note '
                'FROM main.repair_examples e JOIN projects p ON p.id=e.project_id JOIN functions f ON f.id=e.function_id '
                'WHERE e.evidence_archive IS NOT NULL'))
        self.net.store.conn.repair_archive.export(path,reviews)

    def attempt(self, db, fn, attempt_id, context_version, effective_settings=None, mismatch_rows=()):
        owner = self.for_project(fn['project_id'])
        if owner is not self:return owner.attempt(db,fn,attempt_id,context_version,effective_settings,mismatch_rows)
        proj = db.execute('SELECT * FROM projects WHERE id=?', (fn['project_id'],)).fetchone()
        settings = _settings(proj, fn)
        if effective_settings and settings['mode']=='rom':
            settings.update(effective_settings)
        if _TRIAL.get() is not None:
            source = db.execute('SELECT source FROM attempts WHERE id=?',(attempt_id,)).fetchone()['source'] or ''
            provenance = validated_provenance(_TRIAL.get(),hashlib.sha256(source.encode()).hexdigest())
            db.execute('INSERT INTO repair_attempt_provenance VALUES(?,?)',(attempt_id,json.dumps(provenance)))
        header = db.execute('SELECT unit,header FROM context_versions WHERE project_id=? AND version=? '
                            "AND unit IN (?, '') ORDER BY (unit=?) DESC LIMIT 1",
                            (fn['project_id'], context_version, fn['unit'] or '', fn['unit'] or '')).fetchone()
        settings['context_unit'] = header['unit'] if header and settings['mode'] == 'rom' else None
        from .app.baseline_status import revision as scoring_revision
        settings['scoring_revision'] = scoring_revision()
        settings['context_sha256'] = hashlib.sha256(header['header'].encode()).hexdigest() if header and settings['mode'] == 'rom' else None
        db.execute('INSERT INTO repair_attempt_settings VALUES(?,?)', (attempt_id, json.dumps(settings)))
        if mismatch_rows:
            from .repair_comparison import mismatch_signature
            signature = mismatch_signature(mismatch_rows)
            if signature:
                db.execute('INSERT INTO repair_attempt_mismatches VALUES(?,?)', (attempt_id, json.dumps(signature)))

    def capture(self, db, fn, source, agent_id, via, context_version, attempt_id=None):
        if capture_suppressed() or fn['status'] == 'matched' or not source:
            return
        owner = self.for_project(fn['project_id'])
        if owner is not self:return owner.capture(db,fn,source,agent_id,via,context_version,attempt_id)
        agent = self.net.store.one('SELECT name,owner,origin FROM agents WHERE id=?',agent_id) if agent_id else None
        if agent:
            origin = agent['origin'] or ''
            in_room = origin.startswith('collab:')
            if origin == 'local' or in_room:
                from .permuter_claims import worker_name
                name = worker_name(agent['name'], agent['owner'])
                # Room verification can outlive the job, and room names can truncate the lane suffix.
                deep = name == 'deep-permuter' or (name.startswith('permuter-') and name.split('-', 2)[1].isdigit())
                if deep or (in_room and name in {'autopilot', 'autopilot-named-donors'}):
                    return
        proj = db.execute('SELECT * FROM projects WHERE id=?', (fn['project_id'],)).fetchone()
        before = db.execute('SELECT * FROM attempts WHERE function_id=? AND compiled=1 AND score>0 AND (source_hash IS NOT NULL OR source IS NOT NULL) '
                            'AND (? IS NULL OR id<?) ORDER BY score,id DESC LIMIT 1',
                            (fn['id'], attempt_id, attempt_id)).fetchone()
        old_settings = db.execute('SELECT settings FROM repair_attempt_settings WHERE attempt_id=?',
                                  (before['id'],)).fetchone() if before else None
        recorded = db.execute('SELECT settings FROM repair_attempt_settings WHERE attempt_id=?',
                              (attempt_id,)).fetchone() if attempt_id else None
        current = json.loads(recorded['settings']) if recorded else _settings(proj, fn)
        comparable = db.execute('SELECT a.*,s.settings AS recorded_settings FROM attempts a JOIN repair_attempt_settings s ON s.attempt_id=a.id '
                                'WHERE a.function_id=? AND a.compiled=1 AND a.score>0 AND (a.source_hash IS NOT NULL OR a.source IS NOT NULL) AND (? IS NULL OR a.id<?) ORDER BY a.score,a.id DESC LIMIT 100',
                                (fn['id'],attempt_id,attempt_id)).fetchall()
        comparable = next((r for r in comparable if not settings_differences(json.loads(r['recorded_settings']),current)),None)
        if comparable:
            before = comparable
            old_settings = {'settings':comparable['recorded_settings']}
        previous = db.execute('SELECT * FROM attempts WHERE function_id=? AND agent_id=? AND (score IS NULL OR score>0) AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT 1',
                              (fn['id'],agent_id,attempt_id,attempt_id)).fetchone()
        def snapshot(row):
            if not row:
                return None
            settings = db.execute('SELECT settings FROM repair_attempt_settings WHERE attempt_id=?',(row['id'],)).fetchone()
            return {'attempt_id':row['id'],'source_sha256':row['source_digest'] or row['source_hash'] or hashlib.sha256((row['source'] or '').encode()).hexdigest(),
                    'score':row['score'],'context_version':row['context_version'],'agent_id':row['agent_id'],
                    'settings':json.loads(settings['settings']) if settings else None}
        provenance = db.execute('SELECT provenance FROM repair_attempt_provenance WHERE attempt_id=?',(attempt_id,)).fetchone()
        meta = json.loads(fn['meta'] or '{}')
        session = None
        if agent and db.execute("SELECT 1 FROM sqlite_master WHERE name='helper_sessions'").fetchone():
            session = db.execute('SELECT id,helper_id,model,kind FROM helper_sessions WHERE agent=? AND project=? '
                                 'AND ended_at IS NULL ORDER BY id DESC LIMIT 1', (agent['name'], proj['slug'])).fetchone()
        old_source = before['source'] if before else None
        evidence = {
            'function': fn['name'], 'function_id': fn['id'], 'unit': fn['unit'],
            'symbol': meta.get('symbol', fn['name']), 'source_path': meta.get('source'),
            'demangled': meta.get('demangled'),
            'agent': {'name': agent['name'] if agent else None, 'session': dict(session) if session else None},
            'size': fn['size'], 'instructions': fn['n_insns'], 'vram': fn['vram'],
            'target_sha256': hashlib.sha256(fn['target']).hexdigest() if fn['target'] else None,
            'fingerprint': fn['fingerprint'], 'via': via, 'target_asm': fn['asm'],
            'judge': 'objdiff 100%' if current['mode'] == 'project' else 'linked byte-identical',
            'after': {'attempt_id': attempt_id, 'source': None if attempt_id else source,
                      'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
                      'context_version': context_version, 'settings': current},
            'before': {'attempt_id': before['id'], 'source_sha256': hashlib.sha256(old_source.encode()).hexdigest(),
                       'score': before['score'],
                       'agent_id': before['agent_id'], 'context_version': before['context_version'],
                       'settings': json.loads(old_settings['settings']) if old_settings else None} if before else None,
            'previous':snapshot(previous),
            'provenance':validated_provenance(json.loads(provenance['provenance']) if provenance else _TRIAL.get(),
                                             hashlib.sha256(source.encode()).hexdigest()),
            'comparable_settings':bool(comparable),
            'comparison': 'closest comparable-settings failed attempt when available, otherwise closest historical failure; previous retains last own failed trial',
        }
        if before:
            mismatch = db.execute('SELECT signature FROM repair_attempt_mismatches WHERE attempt_id=?',
                                  (before['id'],)).fetchone()
            if mismatch:
                evidence['before']['mismatch_signature'] = json.loads(mismatch['signature'])
        # Progress rechecks can reopen and rematch the same frozen input many times. Keep
        # the original review and avoid scheduling identical analysis again. Imported builds
        # do not yet capture complete per-file inputs, so never suppress their evidence here.
        if current.get('mode') == 'rom' and all(current.get(key) for key in
                ('compiler', 'context_sha256', 'scoring_revision')) and evidence['target_sha256']:
            last = db.execute('SELECT evidence FROM main.repair_examples WHERE function_id=? AND agent_id IS ? '
                              'ORDER BY id DESC LIMIT 1', (fn['id'], agent_id)).fetchone()
            if last and _same_recheck(json.loads(last['evidence']), evidence):
                return
        from .repair_corpus import AUTOMATIC, read_options, retain
        if not retain(db,evidence,old_source,source,time.time(),policy=read_options(self.net.store)):
            return
        # Retain deterministic successes for regression analysis without proposing the installed
        # rule as new work. Agent explanations still cannot mark their own hypotheses implemented.
        attribution=evidence.get('provenance') or {}
        automated = attribution.get('kind') in AUTOMATIC and bool(attribution.get('family'))
        category, explanation, automation, suggestion = 'unclassified', '', '', ''
        annotation = _ANNOTATION.get()
        annotated = False
        if not automated and via == 'agent' and attempt_id and annotation and annotation[0] == (fn['project_id'], fn['id'], agent_id):
            category, explanation, automation, suggestion = annotation[1]
            annotated = category != 'unclassified'
        if not before and category == 'unclassified':
            category = NO_FAILED_BASELINE
        captured = db.execute(
            'INSERT INTO repair_examples(project_id,function_id,attempt_id,before_attempt_id,agent_id,created_at,'
            'evidence,status,review_note,category,explanation,automation,suggested_category) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',
            (fn['project_id'], fn['id'], attempt_id, before['id'] if before else None,
             agent_id, time.time(), json.dumps(evidence), 'implemented' if automated else 'new',
             'Installed deterministic repair, verified by the normal judge.' if automated else '',
             category, explanation, automation, suggestion))
        if annotated:
            annotation[2].append(captured.lastrowid)
        tracking = _MATCHES.get()
        if (tracking and tracking[:2] == (proj['slug'], agent_id) and not automated and via != 'saved_recheck'
                and category == 'unclassified' and before):
            tracking[2].append((captured.lastrowid, fn['name']))

        from .app.repair_outcomes import schedule
        try:schedule(self,captured.lastrowid,evidence['after']['source_sha256'], via == 'agent' and not automated)
        except Exception as error:
            logging.getLogger('decompdecomp').warning('Repair analysis scheduling failed: %s',error)

    def report(self, agent, slug, function, change='', category='other', automation='', case_id=None, suggested_category=''):
        fn = self.net._function(function, slug)
        if category not in AGENT_CATEGORIES:
            raise NetworkError('Choose a repair category: ' + ', '.join(AGENT_CATEGORIES))
        if suggested_category.strip() and category != 'other':
            raise NetworkError('Use category="other" to suggest a new repair category.')
        owner = self.for_project(fn['project_id'])
        if owner is not self:
            return owner.report(agent, slug, function, change, category, automation, case_id, suggested_category)
        with self.store.tx() as db:
            mine = [r['id'] for r in db.execute(
                'SELECT id FROM main.repair_examples WHERE project_id=? AND function_id=? AND agent_id=? '
                'ORDER BY id DESC', (fn['project_id'], fn['id'], agent.id))]
            if not mine:
                # The check after a match drops the example when an installed repair already reproduces it
                # (app/repair_outcomes.py): the agent did match, and there is nothing left for it to file.
                covered = db.execute("SELECT 1 FROM sqlite_master WHERE name='repair_coverage_verdicts'").fetchone() and db.execute(
                    'SELECT v.family FROM repair_coverage_verdicts v JOIN attempts a ON a.id=v.attempt_id '
                    'WHERE a.function_id=? AND a.agent_id=? ORDER BY v.verified_at DESC LIMIT 1',
                    (fn['id'], agent.id)).fetchone()
                if covered:
                    return (f"Nothing to file: the installed repair {covered['family']} already reproduces your match of "
                            f"{fn['name']}, so no repair example was kept for it.")
                raise NetworkError('No captured matching repair by you exists for this function. Match it first.')
            # No case_id is the latest case; a given one is never replaced by another (a placeholder 0 was filed
            # under a real case).
            if case_id is not None and case_id not in mine:
                raise NetworkError(f"case_id {case_id} isn't a repair case of yours for {fn['name']}. Nothing was "
                                   f"filed: call report_repair again with case_id={mine[0]}, from the match result.")
            row = {'id': mine[0] if case_id is None else case_id}
            db.execute("UPDATE repair_examples SET explanation=COALESCE(NULLIF(?,''),explanation),category=?,"
                       "automation=COALESCE(NULLIF(?,''),automation),suggested_category=CASE WHEN ?!='other' THEN '' "
                       "ELSE COALESCE(NULLIF(?,''),suggested_category) END,status='new' WHERE id=? AND (? IS NULL OR status='new')",
                       (change.strip()[:3000], category, automation.strip()[:3000], category,
                        _suggestion(category, suggested_category), row['id'], case_id))
            if not db.execute('SELECT changes()').fetchone()[0]:
                raise NetworkError('This repair example has already been reviewed.')
        return f"Repair example #{row['id']} classified as {category} for review."

    def _where(self, slug='', category='', status='', comparable=False):
        clauses, args = ['1=1'], []
        if slug or self.project is not None:
            clauses.append('e.project_id=?'); args.append(self.net._project(slug)['id'] if slug else self.project)
        if category:
            if category not in CATEGORIES:
                raise NetworkError('Unknown repair category.')
            clauses.append('e.category=?'); args.append(category)
        if status:
            if status not in STATES:
                raise NetworkError('Unknown review state.')
            clauses.append('e.status=?'); args.append(status)
        if comparable:
            clauses.append("e.before_attempt_id IS NOT NULL AND json_extract(e.evidence,'$.comparable_settings')=1 AND json_extract(e.evidence,'$.before.source_sha256') != json_extract(e.evidence,'$.after.source_sha256')")
        return ' AND '.join(clauses), args

    def listing(self, slug='', category='', status='', before=0, comparable=False, *, sort='recent',
                before_votes=None, _metrics=True, _chronological=False, _boundary=None):
        if sort not in ('recent', 'upvotes'):
            raise NetworkError('Choose Newest or Most upvoted for repair examples.')
        by_votes = sort == 'upvotes'
        if self.project is None and not _chronological:
            if slug:
                owner = self.for_project(slug)
                if owner is not self:
                    return owner.listing(slug,category,status,before,comparable,sort=sort,
                                         before_votes=before_votes,_metrics=_metrics)
            else:
                services = self.services()
                if services != [self]:
                    boundary = None
                    if before:
                        boundary = self.owner(before)._listing_boundary(before, by_votes, before_votes)
                    parts = [service.listing('',category,status,0,comparable,sort=sort,_metrics=False,
                                             _chronological=True,_boundary=boundary) for service in services]
                    def key(row):
                        return (row['upvotes'] if by_votes else 0, row['created_at'], row['id'])
                    examples = sorted((row for part in parts for row in part['examples']),key=key,reverse=True)
                    groups = {}
                    for part in parts:
                        for row in part['groups']:
                            key_group = (row['category'],row['status'])
                            groups[key_group] = groups.get(key_group,0)+row['count']
                    from .app.adaptive_repairs import coverage
                    return {'examples':examples[:25],'more':len(examples)>25 or any(p['more'] for p in parts),
                            'total':sum(p['total'] for p in parts),'groups':[{'category':k[0],'status':k[1],'count':v} for k,v in groups.items()],
                            'categories':CATEGORIES,'states':STATES,'metrics':coverage(self.net) if _metrics else None}
        where, args = self._where(slug, category, status, comparable)
        filter_where = where
        partition = "project_id,category,status,CASE WHEN json_extract(evidence,'$.via')='unit diff' THEN 'build:' || COALESCE(json_extract(evidence,'$.unit'),'') || ':' || CAST(created_at/60 AS INTEGER) ELSE 'function:' || function_id END,CASE WHEN json_extract(evidence,'$.via')!='unit diff' OR json_extract(evidence,'$.via') IS NULL THEN json_extract(evidence,'$.target_sha256') END,CASE WHEN json_extract(evidence,'$.via')!='unit diff' OR json_extract(evidence,'$.via') IS NULL THEN json_extract(evidence,'$.after.source_sha256') END,json_extract(evidence,'$.after.settings'),json_extract(evidence,'$.after.context_version')"
        vote_count = '(SELECT COUNT(*) FROM repair_example_votes v WHERE v.example_id=e.id)'
        candidates = ''
        representative = 'id DESC'
        table = 'main.repair_examples'
        if by_votes:
            # Keep the voted capture as the visible representative of its equivalent group.
            candidates = f'voted AS (SELECT e.*, {vote_count} AS upvotes FROM main.repair_examples e WHERE {where}), '
            representative = 'upvotes DESC,id DESC'
            table, where = 'voted', '1=1'
        prefix = (f'WITH {candidates}grouped AS (SELECT e.*,ROW_NUMBER() OVER (PARTITION BY {partition}'
                  f' ORDER BY {representative}) AS position,COUNT(*) OVER (PARTITION BY {partition}'
                  f') AS repetitions FROM {table} e WHERE {where}) ')
        if by_votes or _chronological:
            boundary = _boundary
            if by_votes and before:
                boundary = self._listing_boundary(before, True, before_votes)
            columns = 'e.upvotes,e.created_at,e.id' if by_votes else 'e.created_at,e.id'
            placeholders = '?,?,?' if by_votes else '?,?'
            pagination = '' if boundary is None else f' AND ({columns}) < ({placeholders})'
            page_args = boundary or ()
            ordering = 'e.upvotes DESC,e.created_at DESC,e.id DESC' if by_votes else 'e.created_at DESC,e.id DESC'
        else:
            pagination,page_args,ordering = ' AND (?=0 OR e.id<?)',(before,before),'e.id DESC'
        display_votes = 'e.upvotes' if by_votes else vote_count
        rows = self.store.all(prefix + 'SELECT e.id,e.created_at,e.category,e.explanation,e.automation,e.suggested_category,e.status,e.repetitions,'
                              + f'{display_votes} AS upvotes,'
                              "CASE WHEN json_extract(e.evidence,'$.via')='unit diff' THEN 'build report' WHEN e.before_attempt_id IS NULL AND COALESCE(json_type(e.evidence,'$.before'),'null')='null' THEN 'no failed baseline' WHEN json_extract(e.evidence,'$.before.source_sha256')=json_extract(e.evidence,'$.after.source_sha256') THEN 'same source / settings' WHEN json_extract(e.evidence,'$.comparable_settings')=1 THEN 'source repair' ELSE 'settings also changed' END AS evidence_kind,"
                              "(json_extract(e.evidence,'$.provenance.kind') IN ('deterministic draft repair','automatic agent local pass') AND "
                              "(json_extract(e.evidence,'$.provenance.source_sha256') IS NULL OR "
                              "json_extract(e.evidence,'$.provenance.source_sha256')=json_extract(e.evidence,'$.after.source_sha256'))) AS automation_known,"
                              'p.slug,p.name AS project,f.name AS function,e.agent_id FROM grouped e '
                              'JOIN projects p ON p.id=e.project_id JOIN functions f ON f.id=e.function_id '
                              'WHERE e.position=1 '
                              +pagination+' ORDER BY '+ordering+' LIMIT 26', *args, *page_args)
        from .app.project_labels import label
        rows = label(self.net,rows,{'agent':'agent_id'})
        total = self.store.one(prefix + 'SELECT COUNT(*) AS n FROM grouped e JOIN projects p ON p.id=e.project_id JOIN functions f ON f.id=e.function_id WHERE e.position=1', *args)['n']
        groups = self.store.all('SELECT e.category,e.status,COUNT(*) AS count FROM main.repair_examples e WHERE ' + filter_where +
                                ' GROUP BY e.category,e.status', *args)
        from .app.adaptive_repairs import coverage
        return {'examples': [dict(r) | {'review_group': ('build' if r['evidence_kind']=='build report' else 'first' if r['evidence_kind']=='no failed baseline' else 'context' if r['evidence_kind'] in ('same source / settings','settings also changed') else 'source')} for r in rows[:25]], 'more': len(rows) > 25,
                'total': total, 'groups': [dict(r) for r in groups], 'categories': CATEGORIES, 'states': STATES,
                'metrics': coverage(self.net) if _metrics else None}

    def _listing_boundary(self, case_id, by_votes, before_votes):
        row = self.store.one('SELECT created_at,(SELECT COUNT(*) FROM repair_example_votes v WHERE v.example_id=e.id) upvotes '
                             'FROM main.repair_examples e WHERE e.id=?',case_id)
        if not row:
            raise NetworkError('This page of repair examples has changed. Refresh the list.')
        recent = (row['created_at'],case_id)
        return (row['upvotes'] if before_votes is None else before_votes, *recent) if by_votes else recent

    def detail(self, slug, case_id, include_source=True):
        owner = self.for_project(slug) if slug else self.owner(case_id)
        if owner is not self:return owner.detail(slug,case_id,include_source)
        where, args = self._where(slug)
        row = self.store.one('SELECT e.*,p.slug,p.name AS project FROM repair_examples e '
                             'JOIN projects p ON p.id=e.project_id '
                             'WHERE ' + where + ' AND e.id=?', *args, case_id)
        if row is None:
            raise NetworkError('No repair example exists in this project.')
        from .app.project_labels import names
        result = dict(row) | {'agent':names(self.net,[row['agent_id']]).get(row['agent_id'])}; evidence = json.loads(result.pop('evidence'))
        if include_source and row['evidence_archive']:
            evidence=json.loads(self.store.conn.repair_archive.read(row['evidence_archive'],snapshot=True))['evidence']
        evidence['provenance'] = validated_provenance(evidence.get('provenance'),evidence['after'].get('source_sha256'))
        for stage in ('before', 'after', 'previous'):
            value = evidence.get(stage)
            if not value:
                continue
            if include_source:
                aid = row['before_attempt_id'] if stage == 'before' else value.get('attempt_id')
                attempt = self.store.one('SELECT source,function_id FROM attempts WHERE id=?', aid) if aid else None
                valid = attempt and attempt['function_id'] == row['function_id'] and hashlib.sha256(
                    (attempt['source'] or '').encode()).hexdigest() == value.get('source_sha256')
                value['source'] = attempt['source'] if valid else value.get('source')
                unit = (value.get('settings') or {}).get('context_unit')
                if unit is not None:
                    header = self.store.one('SELECT header FROM context_versions WHERE project_id=? AND version=? AND unit=?',
                                            row['project_id'], value['context_version'], unit)
                elif evidence['after']['settings']['mode'] == 'rom':
                    # Context versions are unique within a project, including older attempts without settings snapshots.
                    header = self.store.one('SELECT header FROM context_versions WHERE project_id=? AND version=?',
                                            row['project_id'], value['context_version'])
                else:
                    header = None
                expected = (value.get('settings') or {}).get('context_sha256')
                if header and expected and hashlib.sha256(header['header'].encode()).hexdigest() != expected:
                    header = None
                value['header'] = header['header'] if header else value.get('header')
            else:
                value.pop('source', None)
        worker = evidence.get('worker_baseline')
        if worker:
            if include_source:
                evidence['worker_diff'] = ''.join(difflib.unified_diff((worker.get('source') or '').splitlines(True),
                    (evidence['after'].get('source') or '').splitlines(True),fromfile='worker-before.c',tofile='matched.c'))
            else:
                worker.pop('source', None)
                worker.pop('header', None)
        if not include_source:
            evidence.pop('target_asm', None)
        if include_source:
            from . import repair_changes
            evidence['source_change'] = repair_changes.kind((evidence.get('before') or {}).get('source'),evidence['after'].get('source') or '')
            evidence['source_change_label'] = repair_changes.LABELS[evidence['source_change']]
            old = (evidence.get('before') or {}).get('source') or ''
            new = evidence['after'].get('source') or ''
            if evidence.get('previous') and evidence['previous'].get('source') is not None:
                evidence['previous_diff'] = ''.join(difflib.unified_diff(evidence['previous']['source'].splitlines(True),new.splitlines(True),fromfile='previous.c',tofile='matched.c'))
            evidence['diff'] = ''.join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                          fromfile='before.c', tofile='matched.c'))
            from .repair_views import focused
            evidence.update(focused(old, new, evidence.get('symbol') or evidence['function']))
            from .repair_review import classify
            evidence['review_suggestion'] = classify({'evidence': evidence})
        from .app.repair_outcomes import result as outcome
        analysis = outcome(self,case_id,include_source=include_source)
        return result | {'evidence': evidence, 'automatic_analysis':analysis}

    def review(self, slug, case_id, status, category='', note=None):
        owner = self.for_project(slug) if slug else self.owner(case_id)
        if owner is not self:return owner.review(slug,case_id,status,category,note)
        if status not in STATES:
            raise NetworkError('Choose a valid review state.')
        self.detail(slug, case_id, include_source=False)
        if category and category not in CATEGORIES:
            raise NetworkError('Choose a valid repair category.')
        with self.store.tx() as db:
            db.execute("UPDATE repair_examples SET status=?, category=CASE WHEN ?='' THEN category ELSE ? END, "
                       'review_note=COALESCE(?,review_note) WHERE id=?',
                       (status, category, category, str(note)[:6000] if note is not None else None, case_id))
        return {'message': 'Review state saved.'}

    def classify_new(self, slug, apply=False, *, _limit=500):
        """Triage at most 500 untouched examples; existing human reviews and annotations stay intact."""
        if self.project is None:
            services = [self.for_project(slug)] if slug else self.services()
            if services != [self]:
                plans,counts = [],{}
                for service in services:
                    part = service.classify_new(slug,apply,_limit=_limit-len(plans))
                    plans.extend(part['examples'])
                    for category,n in part['counts'].items():counts[category] = counts.get(category,0)+n
                    if len(plans)>=_limit:break
                return {'examples':plans,'counts':counts,'applied':bool(apply),'total':len(plans)}
        from . import repair_review
        where, args = self._where(slug, 'unclassified', 'new')
        rows = self.store.all('SELECT e.id FROM repair_examples e WHERE ' + where +
                              " AND e.review_note='' AND e.explanation='' AND e.automation='' ORDER BY e.id LIMIT ?", *args,_limit)
        seen, plans, counts = {}, [], {}
        scope, scope_args = self._where(slug)
        prior = self.store.all("SELECT e.id,e.project_id,json_extract(evidence,'$.target_sha256') AS target,"
                               "json_extract(evidence,'$.after') AS after FROM main.repair_examples e WHERE " + scope +
                               " AND e.status IN ('reviewed','implemented') ORDER BY e.id", *scope_args)
        for row in prior:
            old = {'project_id':row['project_id'], 'evidence':{'target_sha256':row['target'],
                   'after':json.loads(row['after'] or '{}')}}
            key = repair_review.identity(old)
            if key:
                seen.setdefault(key, row['id'])
        for row in rows:
            detail = self.detail(slug, row['id'])
            proposal = repair_review.classify(detail)
            key = repair_review.identity(detail)
            if key in seen:
                proposal.update(status='dismissed', note=f'Duplicate captured evidence of example #{seen[key]}; original retained.')
            elif key:
                seen[key] = row['id']
            proposal['id'] = row['id']
            counts[proposal['category']] = counts.get(proposal['category'], 0) + 1
            plans.append(proposal)
        if apply:
            with self.store.tx() as db:
                for proposal in plans:
                    # A review arriving during the analysis must win over this automatic triage.
                    db.execute("UPDATE repair_examples SET status=?,category=?,review_note=? WHERE id=? AND "
                               "status='new' AND category='unclassified' AND review_note='' AND explanation='' AND automation=''",
                               (proposal['status'], proposal['category'], proposal['note'] + ' Evidence group: ' + proposal['group'] + '.', proposal['id']))
        return {'examples': plans, 'counts': counts, 'applied': bool(apply), 'total': len(plans)}

    def export(self, slug='', category='', status='', include_source=False, comparable=False):
        if self.project is None:
            services = [self.for_project(slug)] if slug else self.services()
            if services != [self]:
                import heapq
                def records(service):
                    where,args = service._where(slug,category,status,comparable)
                    maximum = service.store.one('SELECT COALESCE(MAX(e.id),0) n FROM main.repair_examples e WHERE '+where,*args)['n']
                    after = 0
                    while True:
                        rows = service.store.all('SELECT e.id FROM main.repair_examples e WHERE '+where+' AND e.id>? AND e.id<=? ORDER BY e.id LIMIT 50',*args,after,maximum)
                        if not rows:return
                        for row in rows:
                            yield row['id'],service
                            after = row['id']
                yield '{"schema_version":1,"examples":['
                for index,(case_id,service) in enumerate(heapq.merge(*(records(service) for service in services),key=lambda r:r[0])):
                    yield (',' if index else '')+json.dumps(service.detail(slug,case_id,include_source))
                yield ']}'
                return
        where, args = self._where(slug, category, status, comparable)
        maximum = self.store.one('SELECT MAX(e.id) AS id FROM repair_examples e WHERE ' + where, *args)['id'] or 0
        yield '{"schema_version":1,"examples":['
        after, first = 0, True
        while True:
            rows = self.store.all('SELECT e.id FROM repair_examples e JOIN projects p ON p.id=e.project_id WHERE ' +
                                  where + ' AND e.id>? AND e.id<=? ORDER BY e.id LIMIT 50', *args, after, maximum)
            if not rows:
                break
            for row in rows:
                yield ('' if first else ',') + json.dumps(self.detail(slug, row['id'], include_source))
                first, after = False, row['id']
        yield ']}'
