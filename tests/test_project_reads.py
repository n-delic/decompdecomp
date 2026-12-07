"""project_reads: a project's symbols and headers are read once per change, and never served stale."""
import sqlite3

from decompnet.app import project_reads
from decompnet.store import Store


def _store(tmp_path):
    project_reads.clear()
    store = Store(tmp_path / 'project.db')
    with store.tx() as db:
        db.execute("INSERT INTO symbols(project_id,name,address,size,kind) VALUES(1,'b',8,4,'data'),(1,'a',4,4,'func'),(2,'z',0,4,'data')")
        db.execute("INSERT INTO context_versions(project_id,version,header,unit) VALUES(1,1,'int a;','')")
    return store


def _counting(store, monkeypatch):
    reads, read = [], store.all

    def counted(sql, *args):
        if 'FROM symbols' in sql or 'FROM context_versions' in sql:
            reads.append(sql)
        return read(sql, *args)
    monkeypatch.setattr(store, 'all', counted)
    return reads


def test_the_rows_are_read_once_until_they_change(tmp_path, monkeypatch):
    store = _store(tmp_path)
    reads = _counting(store, monkeypatch)
    assert project_reads.symbols(store, 1) == (('a', 4, 4, 'func'), ('b', 8, 4, 'data'))
    assert project_reads.symbols(store, 1) == (('a', 4, 4, 'func'), ('b', 8, 4, 'data'))
    assert project_reads.symbols_json(store, 1) == b'[["a", 4, 4, "func"], ["b", 8, 4, "data"]]'
    assert project_reads.contexts(store, 1) == (('', 1, 'int a;'),)
    project_reads.contexts(store, 1)
    assert len(reads) == 2, reads  # one read of each table, however often they are asked for
    assert project_reads.symbols(store, 2) == (('z', 0, 4, 'data'),)  # another project is its own entry


def test_a_change_from_any_connection_is_seen(tmp_path):
    store = _store(tmp_path)
    assert project_reads.symbols(store, 1)[0][0] == 'a'
    assert project_reads.contexts(store, 1)[0][2] == 'int a;'
    other = sqlite3.connect(store.path)  # another process (the app, an agent's tool) renames a symbol
    with other:
        other.execute("UPDATE symbols SET name='a_renamed' WHERE project_id=1 AND name='a'")
    other.close()
    with store.tx() as db:  # (headers are written through the store's codec)
        db.execute("UPDATE context_versions SET header='int b;' WHERE project_id=1")
    assert project_reads.symbols(store, 1) == (('a_renamed', 4, 4, 'func'), ('b', 8, 4, 'data'))
    assert b'a_renamed' in project_reads.symbols_json(store, 1)
    assert project_reads.contexts(store, 1)[0][2] == 'int b;'


def test_a_writer_sees_its_own_change_inside_its_transaction(tmp_path):
    store = _store(tmp_path)
    project_reads.symbols(store, 1)
    with store.tx() as db:
        db.execute("DELETE FROM symbols WHERE project_id=1 AND name='b'")
        assert project_reads.symbols(store, 1) == (('a', 4, 4, 'func'),)
