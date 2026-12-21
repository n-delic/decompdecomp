"""A few functions' fingerprints are made from their own rows, not by decoding the game's whole saved set."""

import pytest

from decompnet.app import twins as twins_module
from tests.test_similar_matches import code
from tests.test_similar_matches import pair as pair_fixture

pair = pytest.fixture(pair_fixture.__wrapped__)


def more_functions(pair):
    with pair.store.tx() as db:
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(1,'callee',?,8,'func')", (0x80002000,))
        db.execute("INSERT INTO functions(id,project_id,name,size,n_insns,target,relocs,vram,unit,status) "
                   "VALUES(20,1,'calls',32,8,?,?,?,'','open')", (code(62), '[[0, 4, 2147491840]]', 0x80003000))
        db.execute("INSERT INTO functions(id,project_id,name,size,n_insns,target,relocs,vram,unit,status) "
                   "VALUES(21,1,'by_hand',32,8,?,'[]',?,'','asm')", (code(63), 0x80004000))
    return pair.project_row('source')


def test_they_are_the_values_the_whole_set_has(pair, monkeypatch):
    proj = more_functions(pair)
    whole = dict(pair.twins.prints(proj))
    assert set(whole) == {1, 20} and whole[20].refs == ['callee']
    pair.twins._prints.clear()  # another process: nothing in memory
    monkeypatch.setattr(pair.twins, 'prints', lambda p: pytest.fail('the whole set was read'))
    assert pair.twins.prints_of(proj, [20, 1, 20, 21, 999]) == whole  # (hand-written assembly and strangers: none)
    assert pair.twins.prints_of(proj, [1]) == {1: whole[1]} and pair.twins.prints_of(proj, []) == {}


def test_a_set_already_in_memory_is_used(pair, monkeypatch):
    proj = more_functions(pair)
    whole = pair.twins.prints(proj)
    monkeypatch.setattr(twins_module, 'rom_print', lambda *a: pytest.fail('made again'))
    assert pair.twins.prints_of(proj, [1, 20])[20] is whole[20]
    monkeypatch.undo()
    with pair.store.tx() as db:  # the function changed: what is in memory is stale
        db.execute("UPDATE functions SET target=? WHERE id=20", (code(64),))
    again = pair.twins.prints_of(proj, [20])[20]
    assert again == pair.twins.prints(proj)[20] and again.raw_digest != whole[20].raw_digest


def test_many_functions_and_imported_projects_read_the_whole_set(pair, monkeypatch):
    proj = more_functions(pair)
    whole = dict(pair.twins.prints(proj))
    pair.twins._prints.clear()
    monkeypatch.setattr(twins_module, 'PRINTS_OF_LIMIT', 1)
    monkeypatch.setattr(twins_module, 'rom_print', lambda *a: pytest.fail('made one by one'))
    assert pair.twins.prints_of(proj, [1, 20]) == whole
    with pair.store.tx() as db:
        db.execute("UPDATE projects SET config=json_set(config,'$.kind','fork') WHERE id=1")
    monkeypatch.setattr(pair.twins, 'prints', lambda p: {1: 'from its objects'})
    assert pair.twins.prints_of(pair.project_row('source'), [1, 20]) == {1: 'from its objects'}


def test_a_same_code_search_reads_only_the_donors_shared_functions(pair, monkeypatch):
    proj = pair.project_row('destination')
    donor = more_functions(pair)
    with pair.store.tx() as db:
        db.execute("UPDATE functions SET target=? WHERE id=2", (code(60),))  # the destination's is the donor's code
    pair.twins.index_project(donor)
    mine = pair.twins.prints(proj)
    asked = []
    real = pair.twins.prints_of
    monkeypatch.setattr(pair.twins, 'prints_of', lambda p, ids: asked.append((p['slug'], list(ids))) or real(p, ids))
    monkeypatch.setattr(pair.twins, 'prints', lambda p: pytest.fail("the donor's whole set was read"))
    tried = []
    monkeypatch.setattr(pair.twins, '_attempt_twin', lambda agent, proj, a, b, source, **kw: tried.append(a['name']) or ('miss', 'score 3'))
    job = twins_module.Job()
    assert pair.twins._rom_to_rom(None, proj, donor, {mine[2].key: [2]}, mine, job) == 0
    assert asked == [('source', [1])] and tried == ['old']
