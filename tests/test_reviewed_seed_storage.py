import json

from decompnet.app import compiler_experiments, reviewed_search_seeds
from decompnet.network import Agent
from tests import test_project_storage

scoped = test_project_storage.scoped


def test_reviewed_roots_and_trials_use_only_selected_project_database(scoped):
    net,stores=scoped
    net.is_rom=lambda _:True
    net.fork_slug=lambda _:None
    net.links={}
    net.cfg=lambda proj:json.loads(proj['config'])
    net.project_row=lambda slug:net._project(slug)
    with stores[1].tx() as db:
        db.execute('UPDATE projects SET config=? WHERE id=1',
                   (json.dumps({'kind':'rom','compiler':{'toolchain':'fake','flags':['-O2']}}),))
        db.execute("UPDATE functions SET best_source='int same_name(){return 1;}',best_score=20 WHERE id=10")
    proj,fn=net.project_row('first'),net._function('same_name','first')
    source='int same_name(){return 2;}'
    record=dict(agent=1,source=source,header='int first;',compiler='fake',flags='-O2',
                seed_scope=reviewed_search_seeds.scope(net,proj,fn,source),result={'score':10,'exact':False})
    compiler_experiments.save_trial(net,fn,'trial',record)
    reviewed_search_seeds.review(net,Agent(1,'worker',None),'first','same_name','trial','Review real source and caller contracts.')
    assert reviewed_search_seeds.selected(net,proj,fn)[0]['source']==source
    assert not net.store.one("SELECT 1 FROM sqlite_master WHERE name='reviewed_search_seeds'")
    assert not stores[2].one("SELECT 1 FROM sqlite_master WHERE name='compiler_trial_evidence'")
    assert stores[1].one('SELECT enabled FROM reviewed_search_seeds')['enabled']==1


def test_compaction_moves_legacy_trials_and_keeps_shared_payloads(scoped):
    from decompnet.app import compiler_trial_storage, header_cleanup
    from tests.test_large_text_storage import Log

    net, stores = scoped
    project = stores[1]
    shared = json.dumps({'header': 'shared declaration;' * 500})
    old = json.dumps({'header': 'legacy declaration;' * 500})
    with project.tx() as db:
        compiler_trial_storage.install_table(db, legacy=True)
        db.executemany('INSERT INTO compiler_trial_evidence VALUES(?,1,10,1,?,0)',
                       [('shared', shared), ('legacy', old), ('inline', '{}')])
        db.execute('UPDATE functions SET asm=? WHERE id=10', (shared,))
    with stores[2].tx() as db:
        compiler_trial_storage.install_table(db, legacy=True)
        db.execute('INSERT INTO compiler_trial_evidence VALUES(?,2,20,1,?,0)', ('legacy', shared))

    net.project_stores = lambda: [(stores[1], [1]), (stores[2], [2])]
    fn = net._function('same_name', 'first')
    compiler_experiments.save_trial(net, fn, 'new', {'agent': 1, 'header': 'new declaration;' * 500})
    assert project.one('SELECT COUNT(*) FROM main.compiler_trial_evidence')[0] == 3
    assert {row['id'] for row in compiler_trial_storage.rows(project, 1)} == {'new', 'shared', 'legacy', 'inline'}

    header_cleanup.compact(net, Log())

    assert project.one('SELECT COUNT(*) FROM main.compiler_trial_evidence')[0] == 0
    assert {row['id']: row['record'] for row in compiler_trial_storage.rows(project, 1, function=10)} == {
        'shared': shared, 'legacy': old, 'inline': '{}',
        'new': json.dumps({'agent': 1, 'header': 'new declaration;' * 500}),
    }
    assert compiler_trial_storage.rows(stores[2], 2)[0]['record'] == shared
    assert project.one('SELECT asm FROM functions WHERE id=10')[0] == shared
    assert project.one('SELECT COUNT(*) FROM text_payloads')[0] == 1
    assert compiler_trial_storage.migrate(project, Log()) == 0


def test_interrupted_trial_move_leaves_records_readable_and_can_resume(scoped, monkeypatch):
    import pytest

    from decompnet.app import compiler_trial_storage, maintenance
    from tests.test_large_text_storage import Log

    _, stores = scoped
    project = stores[1]
    with project.tx() as db:
        compiler_trial_storage.install_table(db, legacy=True)
        db.executemany('INSERT INTO compiler_trial_evidence VALUES(?,1,10,1,?,0)',
                       [(str(index), json.dumps({'header': str(index) * 600})) for index in range(65)])

    def stop():
        raise RuntimeError('stopped between batches')

    with monkeypatch.context() as patch:
        patch.setattr(maintenance, 'checkpoint', stop)
        with pytest.raises(RuntimeError, match='stopped between batches'):
            compiler_trial_storage.migrate(project, Log())
    assert project.one('SELECT COUNT(*) FROM main.compiler_trial_evidence')[0] == 1
    assert len(compiler_trial_storage.rows(project, 1, function=10)) == 65
    assert compiler_trial_storage.migrate(project, Log()) == 1
    assert len(compiler_trial_storage.rows(project, 1, function=10)) == 65
    assert project.one('SELECT COUNT(*) FROM text_payloads')[0] == 0
