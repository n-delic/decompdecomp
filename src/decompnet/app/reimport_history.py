"""Preserve old attempt evidence when a reimport invalidates its scores."""
import base64
import hashlib
import json
import zlib


def _encode(value):
    if isinstance(value, bytes):
        return {'bytes_base64': base64.b64encode(value).decode('ascii')}
    raise TypeError(f'Unsupported attempt field: {type(value).__name__}')


def archive(db, project_id, old, now, *, removed=False, check=lambda: None):
    """Store every old attempt inside the reimport transaction, before deleting it."""
    target = old['target']
    digest = hashlib.sha256(target).hexdigest() if target else None
    related_tables = [name for name in ('attempt_hints', 'repair_attempt_settings',
                                       'repair_attempt_mismatches', 'repair_attempt_provenance',
                                       'repair_coverage_verdicts')
                      if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()]
    has_examples = bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='repair_examples'").fetchone())
    example_tables = [name for name in ('repair_example_votes', 'repair_outcome_analysis', 'repair_analysis_queue')
                      if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()]

    def examples_for(predicate, parameters):
        examples = []
        if has_examples:
            for example in db.execute(f'SELECT * FROM repair_examples WHERE project_id=? AND ({predicate})',
                                      (project_id, *parameters)).fetchall():
                check()
                saved = dict(example)
                saved['related'] = {name: [dict(item) for item in db.execute(
                    f'SELECT * FROM {name} WHERE example_id=?', (example['id'],)).fetchall()]
                    for name in example_tables}
                examples.append(saved)
        return examples

    # Deleting a removed function also deletes examples with no surviving
    # attempt link, so keep those as their own browsable evidence entry.
    if removed and (examples := examples_for('function_id=?', (old['id'],))):
        record = {'source': None, 'archived_details': {'repair_examples': examples}}
        encoded = json.dumps(record, default=_encode, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        db.execute('INSERT INTO reimport_attempt_history(project_id,function_name,rom_offset,vram,target_sha256,'
                   'attempt_id,archived_at,attempted_at,source_available,record_sha256,record,kind) '
                   'VALUES(?,?,?,?,?,0,?,?,0,?,?,?)',
                   (project_id, old['name'], old['rom_offset'], old['vram'], digest, now, now,
                    hashlib.sha256(encoded).hexdigest(), zlib.compress(encoded), 'repair_evidence'))
    headers = {}
    last, count = 0, 0
    while True:
        check()
        rows = db.execute('SELECT id FROM main.attempts WHERE function_id=? AND id>? ORDER BY id LIMIT 64',
                          (old['id'], last)).fetchall()
        if not rows:
            return count
        for item in rows:
            check()
            row = db.execute('SELECT * FROM attempts WHERE id=?', (item['id'],)).fetchone()
            version = row['context_version']
            if version is not None and version not in headers:
                found = db.execute('SELECT header FROM context_versions WHERE project_id=? AND version=?',
                                   (project_id, version)).fetchone()
                header = found['header'] if found else None
                content = header.encode('utf-8') if header is not None else None
                headers[version] = hashlib.sha256(content).hexdigest() if content is not None else None
                if content is not None:
                    db.execute('INSERT OR IGNORE INTO reimport_context_history(project_id,digest,header) VALUES(?,?,?)',
                               (project_id, headers[version], zlib.compress(content)))
            record = dict(row)
            record['archived_details'] = {}
            for name in related_tables:
                detail = db.execute(f'SELECT * FROM {name} WHERE attempt_id=?', (row['id'],)).fetchone()
                if detail is not None:
                    record['archived_details'][name] = dict(detail)
            examples = examples_for('attempt_id=? OR before_attempt_id=?', (row['id'], row['id']))
            if examples:
                record['archived_details']['repair_examples'] = examples
            encoded = json.dumps(record, default=_encode, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            db.execute('INSERT INTO reimport_attempt_history(project_id,function_name,rom_offset,vram,target_sha256,'
                       'attempt_id,archived_at,context_sha256,score,compiled,attempted_at,agent_id,source_available,record_sha256,record) '
                       'VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                       (project_id, old['name'], old['rom_offset'], old['vram'], digest,
                        row['id'], now, headers.get(version), row['score'], row['compiled'], row['created_at'],
                        row['agent_id'], int(row['source'] is not None), hashlib.sha256(encoded).hexdigest(),
                        zlib.compress(encoded)))
            last = row['id']
            count += 1


def history(net, slug, before=0, attempt=None):
    """Read old attempts for the whole project, including entries no longer present."""
    project = net._project(slug)
    store = net.project_store(project['id'])
    if attempt is not None:
        row = store.one('SELECT record,record_sha256,context_sha256 FROM reimport_attempt_history WHERE project_id=? AND id=?',
                        project['id'], attempt)
        if row is None:
            raise ValueError('This archived attempt is not part of the selected project.')
        try:
            raw = zlib.decompress(row['record'])
        except zlib.error as error:
            raise ValueError('The archived attempt is damaged; restore a database backup.') from error
        if hashlib.sha256(raw).hexdigest() != row['record_sha256']:
            raise ValueError('The archived attempt failed its checksum; restore a database backup.')
        record = json.loads(raw)
        header = None
        if row['context_sha256'] is not None:
            context = store.one('SELECT header FROM reimport_context_history WHERE project_id=? AND digest=?',
                                project['id'], row['context_sha256'])
            if context is None:
                raise ValueError('The archived header is missing; restore a database backup.')
            try:
                raw = zlib.decompress(context['header'])
            except zlib.error as error:
                raise ValueError('The archived header is damaged; restore a database backup.') from error
            if hashlib.sha256(raw).hexdigest() != row['context_sha256']:
                raise ValueError('The archived header failed its checksum; restore a database backup.')
            header = raw.decode('utf-8')
        return {'source': record.get('source'), 'header': header, 'details': record.get('archived_details', {})}
    rows = store.all('SELECT id,function_name,rom_offset,vram,attempt_id,archived_at,score,compiled,kind,'
                     'attempted_at,agent_id,source_available FROM reimport_attempt_history '
                     'WHERE project_id=? AND id<? ORDER BY id DESC LIMIT 101',
                     project['id'], before or 9223372036854775807)
    from .project_labels import label
    return {'attempts': label(net, rows[:100], {'agent': 'agent_id'}),
            'before': rows[99]['id'] if len(rows) > 100 else None}
