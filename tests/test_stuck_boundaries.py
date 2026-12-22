"""Entries a saved-progress sync deleted after a boundary decision made them are put back as project maintenance
(app/stuck_boundaries.py). Before #7463 a sync of a folder saved before a trim_start joined the pieces again: the new
entry was deleted, the head went back to its old extent and stayed archived, and every action refused it."""
import json
import time

from decompnet.app import boundary_repairs as repair
from decompnet.app import saves, stuck_boundaries
from tests.test_entry_fix_apply import BASE, addiu, body, calling, project, stray_start

ENTRY = BASE + 0x14


def _rows(net):
    return {r['name']: dict(r) for r in net.store.all('SELECT * FROM functions ORDER BY id')}


def _join_back(net, name, start, size, keep_archived=True):
    """What a pre-#7463 sync did: join the pieces to the saved extent; the old join left the head's meta (archived)."""
    meta = net._function(name, 'game')['meta']
    saves._join_saved_layout(net, net._project('game'), [{'name': name, 'vram': start, 'size': size}],
                             saved_at=time.time() + 60)
    if keep_archived:
        with net.store.tx() as db:
            db.execute('UPDATE functions SET meta=? WHERE name=?', (meta, name))


def _stuck_trim(tmp_path, monkeypatch):
    net, _ = stray_start(tmp_path, monkeypatch)
    repair.apply_entry_fixes(net, 'game')
    healthy = _rows(net)
    entry = healthy['func_80001014']
    with net.store.tx() as db:  # work done on the new entry before the sync
        db.execute("INSERT INTO attempts(function_id,score,compiled,source,created_at) VALUES(?,7,1,'int x;',?)",
                   (entry['id'], time.time()))
    _join_back(net, 'f', BASE + 0x10, 32)
    healthy['attempts'] = net.store.one('SELECT COUNT(*) n FROM attempts WHERE id>?',
                                        json.loads(net.store.one("SELECT value FROM settings WHERE key LIKE 'boundary-repair:%'")['value'])['attempt_id'])['n']
    return net, healthy


def test_a_trim_a_sync_joined_back_is_reapplied_once_with_an_event(tmp_path, monkeypatch):
    net, healthy = _stuck_trim(tmp_path, monkeypatch)
    stuck = _rows(net)
    assert 'func_80001014' not in stuck and stuck['f']['size'] == 32 and stuck['f']['gone_mark'] is not None
    lines = []
    assert stuck_boundaries.repair(net, 'game', lines.append) == {'repaired': ['f'], 'released': []}
    rows = _rows(net)
    head, entry = rows['f'], rows['func_80001014']
    assert (head['vram'], head['size'], head['gone_mark']) == (BASE + 0x10, 4, '1')
    assert json.loads(head['meta'])['boundary_classification'] == 'padding'
    before = healthy['func_80001014']
    assert (entry['id'], entry['vram'], entry['rom_offset'], entry['size'], entry['target'], entry['status']) == (
        before['id'], ENTRY, 0x14, 28, before['target'], 'open')
    assert entry['gone_mark'] is None and entry['best_source'] == before['best_source']
    assert net.store.one("SELECT address,size FROM symbols WHERE name='func_80001014'")['size'] == 28
    assert net.store.one("SELECT size FROM symbols WHERE name='f'")['size'] == 4
    assert net.store.one('SELECT COUNT(*) n FROM attempts WHERE function_id=?', entry['id'])['n'] == healthy['attempts']
    assert net.store.one('SELECT COUNT(*) n FROM attempts WHERE function_id=?', head['id'])['n'] == 0
    assert any('recreated func_80001014' in line for line in lines)
    events = net.store.all("SELECT detail FROM events WHERE kind='boundary' AND detail LIKE '%recreated%'")
    assert len(events) == 1
    # the entry can be worked again: its boundary previews, and nothing calls it archived
    repair.preview(net, 'game', 'func_80001014', 'adjust', ENTRY + 28)
    # idempotent
    assert stuck_boundaries.repair(net, 'game') == {'repaired': [], 'released': []}
    assert _rows(net) == rows
    # and Undo still takes the decision back, once the work done on the entry since is out of the way
    with net.store.tx() as db:
        db.execute("DELETE FROM attempts WHERE score=7")
    repair.undo(net, 'game', repair.audit(net, 'game')['history'][0]['key'], log=lambda *a: None)
    assert net._function('f', 'game')['size'] == 32 and net._function('f', 'game')['gone_mark'] is None


def test_an_old_save_does_not_join_a_repaired_trim_again(tmp_path, monkeypatch):
    net, _ = _stuck_trim(tmp_path, monkeypatch)
    saved_at = time.time()  # a save written after the decision, while it was stuck: it lists the joined extent
    stuck_boundaries.repair(net, 'game')
    saves._join_saved_layout(net, net._project('game'), [{'name': 'f', 'vram': BASE + 0x10, 'size': 32}],
                             saved_at=saved_at)
    assert net._function('func_80001014', 'game')['size'] == 28 and net._function('f', 'game')['size'] == 4


def test_healthy_decisions_are_left_alone(tmp_path, monkeypatch):
    net, _ = stray_start(tmp_path, monkeypatch)
    repair.apply_entry_fixes(net, 'game')
    rows = _rows(net)
    assert stuck_boundaries.candidates(net, net.project_row('game')) == []
    assert stuck_boundaries.repair(net, 'game') == {'repaired': [], 'released': []}
    assert _rows(net) == rows
    # nor one that was undone (its entry is archived, not deleted)
    repair.undo(net, 'game', repair.audit(net, 'game')['history'][0]['key'], log=lambda *a: None)
    rows = _rows(net)
    assert stuck_boundaries.repair(net, 'game') == {'repaired': [], 'released': []} and _rows(net) == rows


def test_a_trim_that_cannot_be_reapplied_is_unarchived_for_a_new_decision(tmp_path, monkeypatch):
    net, _ = _stuck_trim(tmp_path, monkeypatch)
    with net.store.tx() as db:  # since the sync, another live function holds the entry's bytes
        db.execute("INSERT INTO functions(project_id,name,vram,rom_offset,size,target,unit) "
                   "VALUES(1,'other',?,24,8,X'00',?)", (ENTRY + 4, 'code'))
    result = stuck_boundaries.repair(net, 'game')
    assert result == {'repaired': [], 'released': ['f']}
    head = net._function('f', 'game')
    meta = json.loads(head['meta'])
    assert head['gone_mark'] is None and 'boundary_decision' not in meta and meta['boundary_decision_lost']
    assert 'func_80001014' not in _rows(net)
    history = json.loads(net.store.one("SELECT value FROM settings WHERE key LIKE 'boundary-repair:%'")['value'])
    assert history['undone'] and history['lost']
    assert stuck_boundaries.repair(net, 'game') == {'repaired': [], 'released': []}
    assert net.store.one("SELECT COUNT(*) n FROM events WHERE detail LIKE '%can''t be recreated%'")['n'] == 1


def test_a_claimed_head_waits_for_its_claim(tmp_path, monkeypatch):
    net, _ = _stuck_trim(tmp_path, monkeypatch)
    head = net._function('f', 'game')
    with net.store.tx() as db:
        db.execute('INSERT INTO claims(function_id,agent_id,expires_at) VALUES(?,1,?)', (head['id'], time.time() + 60))
    assert stuck_boundaries.repair(net, 'game') == {'repaired': [], 'released': []}
    assert len(stuck_boundaries.candidates(net, net.project_row('game'))) == 1


def test_a_split_end_a_sync_joined_back_is_reapplied(tmp_path, monkeypatch):
    inner = BASE + 0x18
    head = [addiu(29, 29, -0x20), 0xAFBF0010, 0x0C008F56, 0, 0x08000403, 0]  # for (;;) call();
    net, _ = project(tmp_path, monkeypatch, [('f', head + body(0x28), 'open', []),
                                             ('caller', calling(inner), 'open', [[8, 4, inner]])])
    repair.apply_entry_fixes(net, 'game')
    healthy = _rows(net)
    assert healthy['func_80001018']['size'] == 28
    with net.store.tx() as db:
        for function_id, source in ((healthy['func_80001018']['id'], 'void func_80001018(void) {}'),
                                    (healthy['f']['id'], 'void f(void) {}')):
            db.execute("INSERT INTO attempts(function_id,score,compiled,source,created_at) VALUES(?,9,1,?,?)",
                       (function_id, source, time.time()))
    _join_back(net, 'f', BASE, 52, keep_archived=False)
    assert 'func_80001018' not in _rows(net)
    assert stuck_boundaries.repair(net, 'game')['repaired'] == ['f']
    rows = _rows(net)
    assert rows['f']['size'] == 24 and rows['f']['gone_mark'] is None
    assert {k: v for k, v in rows['func_80001018'].items() if k != 'attempts'} == {
        k: v for k, v in healthy['func_80001018'].items() if k != 'attempts'}
    owners = {r['source']: r['function_id'] for r in net.store.all('SELECT source,function_id FROM attempts WHERE score=9')}
    assert owners == {'void func_80001018(void) {}': rows['func_80001018']['id'], 'void f(void) {}': rows['f']['id']}
