"""Project databases open when a project is used, not all at startup, and cold ones give their memory back.

A home with 302 projects opened every project's database at startup (to clear a dead permuter's leases) and
kept each one's readers and caches for good: ~600 idle readers, and 177 s of startup."""
from decompnet import project_files
from decompnet.network import Network
from tests.test_project_database_migration import close, legacy


def upgraded(tmp_path):
    path = tmp_path / 'catalog.db'
    legacy(path)
    net = Network(path, project_databases=True)
    with net.store.tx() as db:
        db.execute("INSERT INTO agents(id,name,token_hash) VALUES(2,'permuter','permuter-token')")
    with net.project_store('first').tx() as db:
        db.execute('INSERT INTO claims(function_id,agent_id,claimed_at,expires_at) VALUES(10,2,0,1e12)')
    close(net)
    return path


def test_startup_opens_no_project_and_clears_leases_when_one_opens(tmp_path):
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        assert not net._project_files.opened
        store = net.project_store('first')
        assert store.one('SELECT 1 FROM claims WHERE agent_id=2') is None
        assert set(net._project_files.opened) == {1}
    finally:
        close(net)


def test_lookups_trim_cold_stores_even_when_nothing_new_opens(tmp_path, monkeypatch):
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        files = net._project_files
        cold, hot = net.project_store('first'), net.project_store('second')
        trimmed = []
        monkeypatch.setattr(cold, 'trim_idle', lambda: trimmed.append('first'))
        monkeypatch.setattr(hot, 'trim_idle', lambda: trimmed.append('second'))
        monkeypatch.setattr(project_files, 'MAX_HOT_STORES', 1)
        files._trimmed_at = -1e9  # the interval has passed
        net.project_store('second')  # a cached lookup: no store opens
        assert trimmed == ['first']
        net.project_store('second')  # within the interval: no trim
        assert trimmed == ['first']
    finally:
        close(net)


def test_peek_reads_a_closed_project_without_opening_it_and_sees_new_writes(tmp_path):
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        sql = 'SELECT name FROM projects WHERE id=?'
        assert net.peek_project(2, sql, 2) == {'name': 'second'}
        assert not net._project_files.opened
        writer = Network(path, project_databases=True)  # another connection changes it on disk
        try:
            with writer.project_store('second').tx() as db:
                db.execute("UPDATE projects SET name='renamed' WHERE id=2")
        finally:
            close(writer)
        assert net.peek_project(2, sql, 2) == {'name': 'renamed'}
        assert not net._project_files.opened
    finally:
        close(net)


def test_sidebar_summaries_and_room_restore_open_no_project(tmp_path):
    from decompnet.app.engine.rooms import RoomMixin

    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        net.links = {}
        RoomMixin.restore_links(net)  # no project is in a room
        from decompnet.app.engine.gui import GuiMixin
        with GuiMixin.summary_batch(net) as rows:
            assert sorted(r['slug'] for r in rows) == ['first', 'second']
        assert not net._project_files.opened
    finally:
        close(net)
