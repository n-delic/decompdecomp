"""Reimport keeps old attempt evidence separate from current scores."""
import json
import zlib
from types import SimpleNamespace

import pytest

from decompnet.app.reimport_history import archive, history
from decompnet.store import Store


def test_archives_exact_sources_and_attempt_metadata_in_same_transaction(tmp_path):
    store = Store(tmp_path/'history.db')
    with store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,arch,config) VALUES('game','Game','/tmp','mips','{}')").lastrowid
        fid = db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,target) VALUES(?,?,?,?,?)",
                         (pid, 'entry', 0x80001000, 0x100, b'code')).lastrowid
        db.execute('INSERT INTO context_versions(project_id,version,header,unit) VALUES(?,?,?,?)',
                   (pid, 3, 'typedef unsigned int u32;', ''))
        for score in (12, 5):
            aid = db.execute('INSERT INTO attempts(function_id,score,compiled,source,created_at,context_version) VALUES(?,?,?,?,?,?)',
                             (fid, score, 1, f'int example(void) {{ return {score}; }}', 100+score, 3)).lastrowid
            db.execute('INSERT INTO attempt_hints(attempt_id,function_id,summary) VALUES(?,?,?)', (aid, fid, 'useful hint'))
        old = db.execute('SELECT * FROM functions WHERE id=?', (fid,)).fetchone()
        assert archive(db, pid, old, 1234) == 2
        db.execute('DELETE FROM attempts WHERE function_id=?', (fid,))
        db.execute('DELETE FROM context_versions WHERE project_id=? AND version=?', (pid, 3))
    rows = store.all('SELECT * FROM reimport_attempt_history WHERE project_id=? ORDER BY id', pid)
    assert len(rows) == 2
    records = [json.loads(zlib.decompress(row['record'])) for row in rows]
    assert [record['score'] for record in records] == [12, 5]
    assert [record['source'] for record in records] == [
        'int example(void) { return 12; }', 'int example(void) { return 5; }']
    assert all(record['archived_details']['attempt_hints']['summary'] == 'useful hint' for record in records)
    assert rows[0]['context_sha256'] == rows[1]['context_sha256']
    context = store.one('SELECT header FROM reimport_context_history WHERE project_id=? AND digest=?',
                        pid, rows[0]['context_sha256'])
    assert zlib.decompress(context['header']).decode() == 'typedef unsigned int u32;'
    assert store.one('SELECT COUNT(*) AS n FROM attempts WHERE function_id=?', fid)['n'] == 0


def test_archive_rolls_back_with_failed_reimport(tmp_path):
    store = Store(tmp_path/'history.db')
    with store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,arch,config) VALUES('game','Game','/tmp','mips','{}')").lastrowid
        fid = db.execute("INSERT INTO functions(project_id,name,target) VALUES(?,?,?)", (pid, 'entry', b'code')).lastrowid
        db.execute("INSERT INTO attempts(function_id,source) VALUES(?,?)", (fid, 'int old_source;'))
    with pytest.raises(RuntimeError):
        with store.tx() as db:
            old = db.execute('SELECT * FROM functions WHERE id=?', (fid,)).fetchone()
            archive(db, pid, old, 1234)
            db.execute('DELETE FROM attempts WHERE function_id=?', (fid,))
            raise RuntimeError('cancel')
    assert store.one('SELECT COUNT(*) AS n FROM attempts WHERE function_id=?', fid)['n'] == 1
    assert store.one('SELECT COUNT(*) AS n FROM reimport_attempt_history WHERE project_id=?', pid)['n'] == 0


def test_archive_keeps_repair_examples_and_their_linked_analysis(tmp_path):
    store = Store(tmp_path/'history.db')
    with store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,arch,config) VALUES('game','Game','/tmp','mips','{}')").lastrowid
        fid = db.execute('INSERT INTO functions(project_id,name,target) VALUES(?,?,?)', (pid, 'entry', b'code')).lastrowid
        before = db.execute('INSERT INTO attempts(function_id,source) VALUES(?,?)', (fid, 'before')).lastrowid
        after = db.execute('INSERT INTO attempts(function_id,source) VALUES(?,?)', (fid, 'after')).lastrowid
        db.execute('CREATE TABLE repair_examples(id INTEGER PRIMARY KEY, project_id INTEGER, attempt_id INTEGER, '
                   'before_attempt_id INTEGER, evidence TEXT)')
        db.execute('CREATE TABLE repair_outcome_analysis(example_id INTEGER, report TEXT)')
        db.execute('CREATE TABLE repair_example_votes(example_id INTEGER, agent_id INTEGER)')
        db.execute('CREATE TABLE repair_coverage_verdicts(attempt_id INTEGER, family TEXT)')
        db.execute('INSERT INTO repair_examples VALUES(?,?,?,?,?)', (4, pid, after, before, 'complete evidence'))
        db.execute('INSERT INTO repair_outcome_analysis VALUES(?,?)', (4, 'analysis report'))
        db.execute('INSERT INTO repair_example_votes VALUES(?,?)', (4, 17))
        db.execute('INSERT INTO repair_coverage_verdicts VALUES(?,?)', (after, 'family'))
        archive(db, pid, db.execute('SELECT * FROM functions WHERE id=?', (fid,)).fetchone(), 1234)
        db.execute('DELETE FROM attempts WHERE function_id=?', (fid,))
    rows = store.all('SELECT record FROM reimport_attempt_history WHERE project_id=? ORDER BY attempt_id', pid)
    first, second = [json.loads(zlib.decompress(row['record'])) for row in rows]
    for record in (first, second):
        example, = record['archived_details']['repair_examples']
        assert example['evidence'] == 'complete evidence'
        assert example['related']['repair_outcome_analysis'][0]['report'] == 'analysis report'
        assert example['related']['repair_example_votes'][0]['agent_id'] == 17
    assert second['archived_details']['repair_coverage_verdicts']['family'] == 'family'


def test_removed_function_keeps_repair_evidence_without_an_attempt(tmp_path):
    store = Store(tmp_path/'history.db')
    with store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,arch,config) VALUES('game','Game','/tmp','mips','{}')").lastrowid
        fid = db.execute('INSERT INTO functions(project_id,name,target) VALUES(?,?,?)', (pid, 'removed', b'code')).lastrowid
        db.execute('CREATE TABLE repair_examples(id INTEGER PRIMARY KEY, project_id INTEGER, '
                   'function_id INTEGER REFERENCES functions(id) ON DELETE CASCADE, '
                   'attempt_id INTEGER, before_attempt_id INTEGER, evidence TEXT)')
        db.execute('CREATE TABLE repair_outcome_analysis(example_id INTEGER REFERENCES repair_examples(id) '
                   'ON DELETE CASCADE, report TEXT)')
        db.execute('INSERT INTO repair_examples VALUES(?,?,?,?,?,?)', (4, pid, fid, None, None, 'unlinked evidence'))
        db.execute('INSERT INTO repair_outcome_analysis VALUES(?,?)', (4, 'analysis report'))
        old = db.execute('SELECT * FROM functions WHERE id=?', (fid,)).fetchone()
        assert archive(db, pid, old, 1234, removed=True) == 0
        db.execute('DELETE FROM functions WHERE id=?', (fid,))
    net = SimpleNamespace(_project=lambda _: {'id': pid}, project_store=lambda _: store, store=store)
    page = history(net, 'game')
    assert len(page['attempts']) == 1 and page['attempts'][0]['kind'] == 'repair_evidence'
    details = history(net, 'game', attempt=page['attempts'][0]['id'])['details']
    example, = details['repair_examples']
    assert example['evidence'] == 'unlinked evidence'
    assert example['related']['repair_outcome_analysis'][0]['report'] == 'analysis report'


def test_existing_attempt_archive_gets_kind_on_upgrade(tmp_path):
    import sqlite3

    from decompnet.header_storage import Codec

    path = tmp_path/'history.db'
    store = Store(path)
    with store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,arch,config) VALUES('game','Game','/tmp','mips','{}')").lastrowid
        fid = db.execute('INSERT INTO functions(project_id,name,target) VALUES(?,?,?)', (pid, 'entry', b'code')).lastrowid
        db.execute('INSERT INTO attempts(function_id,source) VALUES(?,?)', (fid, 'old source'))
        archive(db, pid, db.execute('SELECT * FROM functions WHERE id=?', (fid,)).fetchone(), 1234)
    store.conn.close()
    with sqlite3.connect(path) as db:
        Codec().register(db)
        db.execute('ALTER TABLE reimport_attempt_history DROP COLUMN kind')
    upgraded = Store(path)
    row = upgraded.one('SELECT kind,record FROM reimport_attempt_history WHERE project_id=?', pid)
    assert row['kind'] == 'attempt'
    assert json.loads(zlib.decompress(row['record']))['source'] == 'old source'


def test_cancellation_during_archive_rolls_back_attempts(tmp_path):
    store = Store(tmp_path/'history.db')
    with store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,arch,config) VALUES('game','Game','/tmp','mips','{}')").lastrowid
        fid = db.execute('INSERT INTO functions(project_id,name,target) VALUES(?,?,?)', (pid, 'entry', b'code')).lastrowid
        for index in range(70):
            db.execute('INSERT INTO attempts(function_id,source) VALUES(?,?)', (fid, f'source {index}'))
    calls = 0
    def cancel():
        nonlocal calls
        calls += 1
        if calls == 68:
            raise RuntimeError('cancel')
    with pytest.raises(RuntimeError, match='cancel'):
        with store.tx() as db:
            old = db.execute('SELECT * FROM functions WHERE id=?', (fid,)).fetchone()
            archive(db, pid, old, 1234, check=cancel)
    assert store.one('SELECT COUNT(*) AS n FROM attempts WHERE function_id=?', fid)['n'] == 70
    assert store.one('SELECT COUNT(*) AS n FROM reimport_attempt_history WHERE project_id=?', pid)['n'] == 0


def test_project_archive_pages_and_details_are_project_scoped(tmp_path):
    store = Store(tmp_path/'history.db')
    with store.tx() as db:
        pid = db.execute("INSERT INTO projects(slug,name,root,arch,config) VALUES('game','Game','/tmp','mips','{}')").lastrowid
        other = db.execute("INSERT INTO projects(slug,name,root,arch,config) VALUES('other','Other','/tmp','mips','{}')").lastrowid
        fid = db.execute('INSERT INTO functions(project_id,name,target) VALUES(?,?,?)', (pid, 'removed', b'code')).lastrowid
        db.execute('INSERT INTO context_versions(project_id,version,header,unit) VALUES(?,?,?,?)', (pid, 1, 'header', ''))
        for index in range(105):
            db.execute('INSERT INTO attempts(function_id,score,source,context_version) VALUES(?,?,?,?)',
                       (fid, index, f'source {index}', 1))
        archive(db, pid, db.execute('SELECT * FROM functions WHERE id=?', (fid,)).fetchone(), 42)
        db.execute('DELETE FROM functions WHERE id=?', (fid,))
    net = SimpleNamespace(_project=lambda slug: {'id': {'game': pid, 'other': other}[slug]},
                          project_store=lambda _: store, store=store)
    first = history(net, 'game')
    assert len(first['attempts']) == 100 and first['before'] is not None
    second = history(net, 'game', first['before'])
    assert len(second['attempts']) == 5 and second['before'] is None
    assert first['attempts'][0]['function_name'] == 'removed'
    detail = history(net, 'game', attempt=first['attempts'][0]['id'])
    assert detail == {'source': 'source 104', 'header': 'header', 'details': {}}
    with pytest.raises(ValueError, match='not part of the selected project'):
        history(net, 'other', attempt=first['attempts'][0]['id'])
    assert history(net, 'other')['attempts'] == []
    with store.tx() as db:
        db.execute('UPDATE reimport_attempt_history SET record=? WHERE id=?',
                   (zlib.compress(b'{}'), first['attempts'][0]['id']))
    with pytest.raises(ValueError, match='failed its checksum'):
        history(net, 'game', attempt=first['attempts'][0]['id'])
