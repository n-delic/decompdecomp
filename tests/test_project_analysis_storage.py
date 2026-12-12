"""Keep large analysis details off the operational writer while retaining saved evidence."""
import json

import pytest

from decompnet.app import (
    header_cleanup,
    project_analysis_storage,
    rom_explorer,
    unverified_profiles,
    xdk360_survey,
)
from tests import test_project_storage
from tests.test_large_text_storage import Log

scoped = test_project_storage.scoped
RANKED = [{'toolchain': 'compiler', 'flags': ['-O2'], 'exact': True, 'percent': 100}]
REPORT = {'image_hash': 'image', 'regions': [{'id': 'r', 'description': 'detail' * 5000}]}


def test_new_compiler_rankings_store_summary_and_exact_evidence_in_project(scoped):
    net, stores = scoped
    store = stores[1]
    result = {'ranked': RANKED, 'profile': ['compiler', ['-O2']]}
    project_analysis_storage.save_comparison(net, 1, 10, 'input', result)
    row = store.one('SELECT * FROM compiler_tests')
    summary = json.loads(row['result'])
    assert summary['profile'] == result['profile']
    assert summary['exact_profiles'] == [['compiler', ['-O2']]]
    assert 'ranked' not in summary
    assert row['input_digest'] == 'input'
    assert project_analysis_storage.comparison(store, row)[1] == result
    assert unverified_profiles._exact_seen(net, {'id': 1}, {'id': 10}, RANKED[0])
    assert not project_analysis_storage.sidecar(stores[2])

    xdk360_survey.record(net, 'first', [{'id': 10}], [{'copy': 'test'}], 'test', 'original')
    row = store.one('SELECT * FROM compiler_tests')
    assert project_analysis_storage.comparison(store, row)[1]['ranked'] == [{'copy': 'test'}]


def test_compaction_moves_existing_rankings_and_map_without_losing_annotations(scoped):
    net, stores = scoped
    store = stores[1]
    net.project_stores = lambda: [(store, [1]), (stores[2], [2])]
    proj = {'id': 1}
    key = 'rom-explorer:1'
    state = {'report': REPORT, 'annotations': {'r': {'notes': 'human note'}}}
    with store.tx() as db:
        db.execute('INSERT INTO settings VALUES(?,?)', (key, json.dumps(state)))
        db.execute('INSERT INTO compiler_tests VALUES(10,?,123,?)', ('input', json.dumps({'ranked': RANKED})))

    header_cleanup.compact(net, Log())

    row = store.one('SELECT * FROM compiler_tests')
    assert row['completed_at'] == 123 and row['input_digest'] == 'input'
    assert project_analysis_storage.comparison(store, row)[1]['ranked'] == RANKED
    assert 'ranked' not in json.loads(row['result'])
    metadata = json.loads(store.one('SELECT value FROM settings WHERE key=?', key)[0])
    assert 'report' not in metadata
    assert metadata['annotations'] == state['annotations']
    loaded = rom_explorer._read(net, proj)
    assert loaded['report'] == REPORT
    loaded['annotations']['r']['notes'] = 'updated note'
    rom_explorer._write(net, proj, loaded)
    assert rom_explorer._read(net, proj)['annotations']['r']['notes'] == 'updated note'

    # A new publication supersedes a map. The next compaction drops its old
    # payload while retaining the current map and compiler evidence.
    loaded['report'] = REPORT | {'revision': 'fresh scan'}
    rom_explorer._write(net, proj, loaded, new_report=True)
    project_analysis_storage.migrate(store, Log())
    assert project_analysis_storage.load(store, metadata['report_ref']) is None
    assert rom_explorer._read(net, proj)['report'] == loaded['report']


def test_rolled_back_analysis_publication_keeps_previous_reference(scoped):
    net, stores = scoped
    store = stores[1]
    proj = {'id': 1}
    rom_explorer._write(net, proj, {'report': REPORT, 'annotations': {}}, new_report=True)
    with pytest.raises(RuntimeError, match='stop'):
        with store.tx():
            rom_explorer._write(net, proj, {'report': REPORT | {'revision': 'discard'}, 'annotations': {}},
                                new_report=True)
            raise RuntimeError('stop')
    assert rom_explorer._read(net, proj)['report'] == REPORT
    project_analysis_storage.migrate(store, Log())
    assert project_analysis_storage.sidecar(store).one('SELECT COUNT(*) FROM analysis_payloads')[0] == 1
