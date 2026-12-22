"""Project databases open when a project is used, not all at startup, and cold ones give their memory back.

A home with 302 projects opened every project's database at startup (to clear a dead permuter's leases) and
kept each one's readers and caches for good: ~600 idle readers, and 177 s of startup."""
import pytest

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


def test_peek_max_age_answers_from_memory_until_it_is_that_old(tmp_path, monkeypatch):
    """Donor lists may lag 90 s (shared_reuse.DONOR_AGE): any write to a game used to make the next brief read all
    ~270 games again, though few had changed anything a donor list reads."""
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    clock = [1000.0]
    monkeypatch.setattr(project_files.time, 'monotonic', lambda: clock[0])
    try:
        sql = 'SELECT name FROM projects WHERE id=?'
        rows = 'SELECT name FROM projects WHERE id=? ORDER BY id'
        assert net.peek_project(2, sql, 2, max_age=90) == {'name': 'second'}
        assert net.peek_project_rows(2, rows, 2, remember=True, max_age=90) == [{'name': 'second'}]
        net.project_store('first')  # an open project answers the same way
        assert net.peek_project(1, sql, 1, max_age=90) == {'name': 'first'}
        writer = Network(path, project_databases=True)
        try:
            for pid, name in ((1, 'first renamed'), (2, 'renamed')):
                with writer.project_store(pid).tx() as db:
                    db.execute('UPDATE projects SET name=? WHERE id=?', (name, pid))
        finally:
            close(writer)
        clock[0] += 60
        assert net.peek_project(2, sql, 2, max_age=90) == {'name': 'second'}  # kept: under 90 s old
        assert net.peek_project_rows(2, rows, 2, remember=True, max_age=90) == [{'name': 'second'}]
        assert net.peek_project(1, sql, 1, max_age=90) == {'name': 'first'}
        assert net.peek_project(2, sql, 2) == {'name': 'renamed'}  # without max_age: the files changed
        clock[0] += 31
        assert net.peek_project_rows(2, rows, 2, remember=True, max_age=90) == [{'name': 'renamed'}]
        assert net.peek_project(1, sql, 1, max_age=90) == {'name': 'first renamed'}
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


def test_startup_folder_check_opens_only_a_moved_project(tmp_path):
    """find_moved_projects runs at every start: it opened all 302 projects of a home just to read their folders."""
    from decompnet.app.engine.core import Core

    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        net.workspace = tmp_path / 'workspace'
        for slug in ('first', 'second'):
            (net.workspace / slug).mkdir(parents=True)
        with net.project_store('first').tx() as db:
            db.execute("UPDATE projects SET root=? WHERE id=1", (str(net.workspace / 'first'),))
        with net.project_store('second').tx() as db:
            db.execute("UPDATE projects SET root=? WHERE id=2", (str(tmp_path / 'gone' / 'second'),))
        for store in net._project_files.opened.values():
            store.conn.close()
        net._project_files.opened.clear()
        assert Core.find_moved_projects(net) == ['second']
        assert set(net._project_files.opened) == {2}
        assert net.project_store('second').one('SELECT root FROM projects')['root'] == str(net.workspace / 'second')
    finally:
        close(net)


def test_background_repair_analysis_looks_only_in_open_projects(tmp_path):
    """The analysis queue's worker opened every project, minutes after a start, to look for queued work."""
    from decompnet.repair_feedback import RepairFeedback

    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        feedback = RepairFeedback(net)
        assert feedback.services(open_only=True) == []
        assert not net._project_files.opened
        net.project_store('second')
        assert [s.project for s in feedback.services(open_only=True)] == [2]
        assert set(net._project_files.opened) == {2}
    finally:
        close(net)


def test_agent_sessions_from_before_the_start_end_when_their_project_opens(tmp_path):
    """Agent startup opened every project to mark its unfinished sessions interrupted."""
    from decompnet.app.agents import Manager

    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        from decompnet.app.session_storage import prepare
        with prepare(net, 2).tx() as db:
            db.execute("INSERT INTO helper_sessions(helper_id,project,kind,model,agent,started_at) "
                       "VALUES(1,'second','claude','m','a',1)")
        for store in net._project_files.opened.values():
            store.conn.close()
        net._project_files.opened.clear()
        net.__dict__.pop('_session_storage_ready', None)
        Manager(net, tmp_path / "home", "http://127.0.0.1:1/mcp")
        assert not net._project_files.opened
        row = net.project_store('second').one('SELECT ended_at,outcome FROM helper_sessions')
        assert row['outcome'] == 'interrupted' and row['ended_at']
    finally:
        close(net)


def test_startup_claim_release_opens_only_projects_with_leftover_claims(tmp_path):
    """release_local_claims opened every project at start to look for claims its helpers left."""
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        with net.store.tx() as db:
            db.execute("INSERT INTO agents(id,name,token_hash,origin) VALUES(3,'helper-x','helper-token','local')")
        store = net.project_store('first')
        held = store.one('SELECT name FROM functions ORDER BY id LIMIT 1')['name']
        with store.tx() as db:
            db.execute("INSERT INTO claims(function_id,agent_id,claimed_at,expires_at) "
                       "SELECT id,3,0,1e12 FROM functions WHERE name=?", (held,))
        for store in net._project_files.opened.values():
            store.conn.close()
        net._project_files.opened.clear()
        assert net.release_local_claims() == [held]
        assert set(net._project_files.opened) == {1}
        assert not net.project_store('first').one('SELECT 1 FROM claims')
    finally:
        close(net)


def test_background_checks_leave_idle_projects_closed(tmp_path):
    """The activity feed's check, the source queue's resume and the automatic transcript cleanup each opened every
    project of a home within minutes of a start."""
    import json

    from decompnet.app import activity_index, database_cleanup
    from decompnet.app.source_queue import PREFIX, Queue

    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        with net.project_store('second').tx() as db:
            db.execute('INSERT INTO settings VALUES(?,?)', (PREFIX + '2', json.dumps({'state': 'done'})))
        for store in net._project_files.opened.values():
            store.conn.close()
        net._project_files.opened.clear()
        assert activity_index.selected(net)
        database_cleanup.eligible(net, {'removed': True, 'automatic': True, 'days': 30}, projects=set())
        assert not net._project_files.opened
        Queue(net, None).resume()
        assert set(net._project_files.opened) == {2}  # only the project with a queue
    finally:
        close(net)


def test_feed_rooms_and_deep_sweep_resume_open_only_projects_with_work(tmp_path):
    """The activity feed's poll, the hosted rooms' restore and the deep sweep's resume each opened every project."""
    import json

    from decompnet.app import activity_index, hosted_rooms
    from decompnet.app.deep_sweep import Sweeps

    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        with net.project_store('second').tx() as db:
            db.execute('INSERT INTO settings VALUES(?,?)', ('deep-sweep:second', json.dumps({'enabled': True})))
            db.execute("INSERT INTO events(project_id,kind,created_at) VALUES(2,'match',1)")
        for store in net._project_files.opened.values():
            store.conn.close()
        net._project_files.opened.clear()
        assert hosted_rooms.restore(net, lambda *a, **k: None, log=lambda *a: None) == {}
        assert not net._project_files.opened
        assert [pids for _, pids in activity_index._sources(net, {})] == [[2]]
        for store in net._project_files.opened.values():
            store.conn.close()
        net._project_files.opened.clear()
        sweep = Sweeps.__new__(Sweeps)
        sweep.net = net
        sweep.resume()
        assert set(net._project_files.opened) == {2}
        row = net.project_store('second').one("SELECT value FROM settings WHERE key='deep-sweep:second'")
        assert json.loads(row['value'])['enabled'] is False
    finally:
        close(net)


def test_permuter_restart_opens_only_projects_with_its_claims(tmp_path):
    """Each permuter restart released its claims by opening every project."""
    from decompnet.app import permuter_worker

    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        with net.store.tx() as db:
            db.execute("UPDATE agents SET origin='local' WHERE id=2")
        net.project_store('first')  # opening it clears the fixture's permuter lease (startup's hook)
        assert not net.project_store('first').one('SELECT 1 FROM claims')
        with net.project_store('second').tx() as db:
            db.execute('INSERT INTO claims(function_id,agent_id,claimed_at,expires_at) '
                       'SELECT id,2,0,1e12 FROM functions LIMIT 1')
        for store in net._project_files.opened.values():
            store.conn.close()
        net._project_files.opened.clear()
        worker = permuter_worker.PermuterWorker.__new__(permuter_worker.PermuterWorker)
        worker.net, worker._local_slugs, worker._running = net, set(), set()
        worker._release_claims()
        assert set(net._project_files.opened) == {2}
        assert not net.project_store('second').one('SELECT 1 FROM claims')
    finally:
        close(net)


def test_donor_listing_leaves_donor_projects_closed(tmp_path):
    """A match's reuse cascade listed donors through project_store(), opening every project of a home."""
    from decompnet.app import shared_reuse
    from decompnet.app.engine.core import Core

    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        net.links, net.cfg = {}, Core.cfg
        proj = net.project_store('first').one('SELECT * FROM projects WHERE id=1')
        for store in net._project_files.opened.values():
            store.conn.close()
        net._project_files.opened.clear()
        donors = list(shared_reuse.compatible(net, proj))
        assert [d['slug'] for d in donors] == ['second'] and 'donor_matched' not in donors[0]
        assert not net._project_files.opened
    finally:
        close(net)


def test_cold_projects_close_unless_used_active_or_held(tmp_path, monkeypatch):
    """A donor search left every project it read open until the app quit; a cold one closes again, but never
    while someone still holds its Store or works in it, and asking for it again reopens it."""
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        files = net._project_files
        net.project_store('first').one('SELECT 1')
        held = net.project_store('second')
        later = 1e9
        assert files.close_cold(keep=1, now=later) == 1  # 'second' is the hot one; 'first' is beyond keep
        assert set(files.opened) == {2}
        assert files.closed == 1
        assert net.project_store('first').one('SELECT 1 n')['n'] == 1  # reopens
        assert files.close_cold(keep=1, now=later) == 0  # 'second' is cold now, but `held` still holds it
        assert set(files.opened) == {1, 2}
        assert held.one('SELECT 1 n')['n'] == 1
        del held

        class Viewing:
            def active(self, slug):return slug == 'second'
        net.project_activity = Viewing()
        files.opened.move_to_end(1)
        assert files.close_cold(keep=1, now=later) == 0  # viewed
        net.project_activity = None
        assert files.close_cold(keep=1, now=0) == 0  # used just now
        assert files.close_cold(keep=1, now=later) == 1
        assert set(files.opened) == {1}
    finally:
        close(net)


def test_function_map_revision_reads_other_projects_without_opening_them(tmp_path):
    """Every refresh of the viewed project's function map opened all of a home's projects for one number each."""
    from decompnet.app.view_snapshots import peer_revision
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        before = peer_revision(net)
        assert not net._project_files.opened
        other = Network(path, project_databases=True)  # a write from elsewhere (a worker) is still seen
        with other.project_store('second').tx() as db:
            db.execute("INSERT INTO read_revisions VALUES('targets',41) "
                       "ON CONFLICT(kind) DO UPDATE SET revision=revision+40")
        close(other)
        assert peer_revision(net) != before
        assert not net._project_files.opened
    finally:
        close(net)


def test_peeked_rows_come_from_closed_projects_without_opening_them(tmp_path):
    """The cross-game hints in every agent's brief read each compatible game's index this way."""
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        rows = net.peek_project_rows(1, 'SELECT id,slug FROM projects ORDER BY id')
        assert not net._project_files.opened
        opened = net.project_store('first').all('SELECT id,slug FROM projects ORDER BY id')
        assert rows == [dict(r) for r in opened]
        assert net.peek_project_rows(1, 'SELECT id,slug FROM projects ORDER BY id') == rows  # from the open store
    finally:
        close(net)


@pytest.mark.parametrize('opened', [False, True], ids=['closed', 'open'])
def test_remembered_rows_are_read_once_until_the_project_changes(tmp_path, opened):
    """A brief's hints from other games ask each of a home's 300 projects for a few small rows, on every get_function:
    read afresh, ~1,000 reads a call. Remembered rows are read again only once the project's database changes, open
    or closed, and by another connection too."""
    from decompnet.request_timing import capture
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        if opened:
            net.project_store('second')
        sql = 'SELECT id,name FROM projects WHERE id=?'
        first = net.peek_project_rows(2, sql, 2, remember=True)
        assert first == [{'id': 2, 'name': 'second'}]
        first[0]['name'] = 'changed by a caller'  # (callers get their own copies)
        files = net._project_files
        readers = []
        real_reader = files._peek_reader
        files._peek_reader = lambda *a: readers.append(1) or real_reader(*a)

        def reads():  # (an open project's reads are counted by its Store, a closed one's by its peek readers)
            return metrics['queries'] + len(readers)
        with capture() as metrics:
            for _ in range(5):
                assert net.peek_project_rows(2, sql, 2, remember=True) == [{'id': 2, 'name': 'second'}]
                assert net.peek_project(2, sql, 2) == {'id': 2, 'name': 'second'}
            assert reads() == 1  # (the single row's first read)
        writer = Network(path, project_databases=True)
        try:
            with writer.project_store('second').tx() as db:
                db.execute("UPDATE projects SET name='renamed' WHERE id=2")
        finally:
            close(writer)
        assert net.peek_project_rows(2, sql, 2, remember=True) == [{'id': 2, 'name': 'renamed'}]
        assert net.peek_project(2, sql, 2) == {'id': 2, 'name': 'renamed'}
        if opened:
            with net.project_store('second').tx() as db:
                db.execute("UPDATE projects SET name='again' WHERE id=2")
            assert net.peek_project_rows(2, sql, 2, remember=True) == [{'id': 2, 'name': 'again'}]
        # Rows not asked to be remembered (they can carry code) are read every time.
        readers.clear()
        with capture() as metrics:
            net.peek_project_rows(2, sql, 2)
            net.peek_project_rows(2, sql, 2)
            assert reads() == 2
    finally:
        close(net)


def test_peeks_read_the_catalogs_journal_once_per_version(tmp_path):
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        files = net._project_files
        parsed = []
        import decompnet.project_files as project_files
        real = project_files.parse
        project_files.parse = lambda row: parsed.append(1) or real(row)
        try:
            for _ in range(4):
                net.peek_project(1, 'SELECT slug FROM projects WHERE id=?', 1)
                net.peek_project(2, 'SELECT slug FROM projects WHERE id=?', 2)
        finally:
            project_files.parse = real
        assert len(parsed) <= 1 and not files.opened
    finally:
        close(net)


def test_the_overviews_donor_names_open_no_donor(tmp_path):
    """The overview (polled every few seconds) names where cross-game attempts came from: opening each donor for two
    rows kept 117 projects of a busy home open."""
    from decompnet.app.engine import RomNetwork
    path = upgraded(tmp_path)
    net = RomNetwork(path, tmp_path, project_databases=True)
    try:
        with net.project_store('first').tx() as db:
            db.execute("INSERT INTO cross_game_attempts(project_id,function_id,source_project_id,source_function_id,"
                       "outcome,reason,created_at) VALUES(1,10,2,20,'match','',1)")
        files = net._project_files
        files._close(2)
        assert 2 not in files.opened
        results = net.twins.cross_game_results('first')
        match = results['matches'][0]
        assert (match['source'], match['game'], match['source_slug']) == ('function', 'second', 'second')
        assert 2 not in files.opened
    finally:
        close(net)


def test_opening_projects_one_after_another_trims_at_most_every_interval(tmp_path, monkeypatch):
    """A scan opening projects one after another trimmed every other open store (and gave memory back) at each open."""
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        files = net._project_files
        for pid in list(files.opened):
            files._close(pid)
        monkeypatch.setattr(project_files, 'MAX_HOT_STORES', 0)
        trims = []
        monkeypatch.setattr(files, 'trim_idle', lambda *a: trims.append(1))
        files._trimmed_at = project_files.time.monotonic()  # (just trimmed)
        files._get('first');files._get('second')
        assert trims == []
        files._trimmed_at -= project_files.TRIM_EVERY_SECONDS
        files._close(2);files._get('second')
        assert trims == [1]
    finally:
        close(net)


def test_a_borrowed_project_closes_again_unless_it_was_open_or_is_held(tmp_path):
    """The donor search after each match borrows every compatible game and gives it back closed."""
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        files = net._project_files
        with net.borrowed_project(1):
            net.project_store('first').one('SELECT 1')
        assert 1 not in files.opened
        net.project_store('second')
        with net.borrowed_project(2):
            net.project_store('second').one('SELECT 1')
        assert 2 in files.opened  # it was open before
        with net.borrowed_project(1):
            kept = net.project_store('first')
        assert 1 in files.opened and files.borrows.get('held') == 1
        assert kept.one('SELECT 1 n')['n'] == 1
    finally:
        close(net)


def test_projects_opened_while_borrowing_close_when_it_ends_even_from_other_threads(tmp_path):
    import threading
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        files = net._project_files
        net.project_store('second')
        with net.borrowing_projects():
            worker = threading.Thread(target=lambda: net.project_store('first').one('SELECT 1'))
            worker.start()
            worker.join()
            net.project_store('second').one('SELECT 1')
            assert set(files.opened) == {1, 2}
        assert set(files.opened) == {2}  # 'second' was open before
    finally:
        close(net)


def test_function_map_peer_marks_open_other_projects_only_when_their_code_changes(tmp_path):
    """Each refresh of the viewed project's function map opened every game to hash its functions."""
    from decompnet.app.view_snapshots import cross_project_ids
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        files = net._project_files
        proj = net.project_store('first').one("SELECT * FROM projects WHERE slug='first'")
        first = cross_project_ids(net, proj)
        assert set(files.opened) == {1}  # the other game was opened to hash it, then closed again
        opened = sum(files.openers.values())
        assert cross_project_ids(net, proj) == first
        restarted = Network(path, project_databases=True)  # saved in the project: a restart needn't rehash
        try:
            assert restarted.project_store('first') and cross_project_ids(restarted, proj) == first
            assert set(restarted._project_files.opened) == {1}
            assert sum(restarted._project_files.openers.values()) == 1
        finally:
            close(restarted)
        assert sum(files.openers.values()) == opened
    finally:
        close(net)


def test_function_map_peers_are_peeked_and_reread_only_when_their_code_changes(tmp_path):
    """Whenever any game's code changed, the next function map opened every game of the processor (236 of a home's
    299) and hashed all their functions again: ten to fifteen minutes before the project page showed its map."""
    from decompnet.app.view_snapshots import peer_revision, split_peers
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        read = []
        peek = net.peek_project_rows
        net.peek_project_rows = lambda pid, sql, *args: read.append(pid) or peek(pid, sql, *args)
        proj = net.project_store('first').one("SELECT * FROM projects WHERE slug='first'")
        assert split_peers(net, proj, peer_revision(net)) == {10}
        assert read == [2] and 2 not in net._project_files.opened  # peeked, never opened
        assert split_peers(net, proj, peer_revision(net)) == {10} and read == [2]  # unchanged: not read again
        other = Network(path, project_databases=True)  # a worker changes the other game's code
        with other.project_store('second').tx() as db:
            db.execute('UPDATE functions SET target=?', (b'\1' * 4,))
        close(other)
        assert split_peers(net, proj, peer_revision(net)) == set() and read == [2, 2]
        assert 2 not in net._project_files.opened
    finally:
        close(net)


def test_function_map_never_reads_games_of_another_processor(tmp_path):
    from decompnet.app.view_snapshots import peer_revision, split_peers
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        net.store._migration_admin = True  # (the catalog guards a moved project's row)
        try:
            with net.store.tx() as db:
                db.execute("UPDATE projects SET arch='ppc' WHERE slug='second'")
        finally:
            net.store._migration_admin = False
        read = []
        peek = net.peek_project_rows
        net.peek_project_rows = lambda pid, sql, *args: read.append(pid) or peek(pid, sql, *args)
        proj = net.project_store('first').one("SELECT * FROM projects WHERE slug='first'")
        assert split_peers(net, proj, peer_revision(net)) == set() and read == []
    finally:
        close(net)


def test_peeks_keep_their_connection_and_still_see_new_writes(tmp_path, monkeypatch):
    """The sidebar peeks every project every 5 s; each busy game had changed since the last time, so each refresh
    opened and closed a connection per game, 0.3-0.5 s each while the app was busy."""
    from decompnet import store as storage
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        made = []
        real = storage._ThreadReader
        monkeypatch.setattr(storage, '_ThreadReader', lambda *a: made.append(1) or real(*a))
        sql = "SELECT name FROM projects WHERE id=?"
        assert net.peek_project(2, sql, 2)['name'] == 'second'
        other = Network(path, project_databases=True)  # a worker renames it: the files change
        with other.project_store('second').tx() as db:
            db.execute("UPDATE projects SET name='renamed'")
        close(other)
        before = len(made)
        assert net.peek_project(2, sql, 2)['name'] == 'renamed'  # read again, through the kept connection
        assert len(made) == before and 2 not in net._project_files.opened
        reader = net._project_files._peek_readers[2][1][0]
        net._project_files.remove({'id': 2})
        assert 2 not in net._project_files._peek_readers
        with pytest.raises(Exception):
            reader.conn.execute('SELECT 1')  # closed with its project
    finally:
        close(net)


def test_peek_connections_are_bounded(tmp_path, monkeypatch):
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        monkeypatch.setattr(project_files, 'MAX_PEEK_READERS', 1)
        net.peek_project(1, 'SELECT 1 AS one')
        net.peek_project(2, 'SELECT 1 AS one')
        assert list(net._project_files._peek_readers) == [2]
    finally:
        close(net)


def test_a_scan_of_every_project_keeps_each_ones_connection(tmp_path, monkeypatch):
    """A home with 299 projects kept 32 peek connections: a scan through every project found none of them kept (an
    LRU smaller than the scan misses every time), so every peek opened a connection."""
    from decompnet import store as storage
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        made = []
        real = storage._ThreadReader
        monkeypatch.setattr(storage, '_ThreadReader', lambda *a: made.append(1) or real(*a))
        monkeypatch.setattr(project_files, 'MAX_PEEKED', 0)  # every peek reads, as when the files changed
        for _ in range(3):
            for pid in (1, 2):
                net.peek_project(pid, 'SELECT 1 AS one')
        assert len(made) == 2
        assert project_files.MAX_PEEK_READERS >= 300
    finally:
        close(net)


def test_concurrent_peeks_of_one_project_keep_both_connections(tmp_path, monkeypatch):
    """Two threads peeking the same busy game: the second one's connection was closed on return and opened again
    on the next peek."""
    from decompnet import store as storage
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        made = []
        real = storage._ThreadReader
        monkeypatch.setattr(storage, '_ThreadReader', lambda *a: made.append(1) or real(*a))
        files = net._project_files
        target = files.path(2, 'project-databases/2.sqlite3')
        first, second = files._peek_reader(2, target), files._peek_reader(2, target)
        files._return_peek_reader(2, target, first)
        files._return_peek_reader(2, target, second)
        assert len(files._peek_readers[2][1]) == 2
        third = files._peek_reader(2, target)
        assert third in (first, second) and len(made) == 2
        files._return_peek_reader(2, target, third)
        extra = files._peek_reader(2, target), files._peek_reader(2, target), files._peek_reader(2, target)
        for reader in extra:
            files._return_peek_reader(2, target, reader)
        assert len(files._peek_readers[2][1]) == project_files.PEEK_READERS_PER_PROJECT
        files.close_peek_readers(2)
        assert 2 not in files._peek_readers
        with pytest.raises(Exception):
            first.conn.execute('SELECT 1')
    finally:
        close(net)


def test_a_project_writer_keeps_the_smaller_page_cache(tmp_path):
    from decompnet import store as storage
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        conn = net.project_store('first').conn
        assert conn.execute('PRAGMA cache_size').fetchone()[0] == -storage.PROJECT_WRITER_CACHE_KIB
        assert net.store.conn.execute('PRAGMA cache_size').fetchone()[0] == -storage.WRITER_CACHE_KIB
    finally:
        close(net)


def test_a_store_held_since_a_sampled_opening_is_not_closed(tmp_path, monkeypatch):
    """Error reports: disconnecting a manual connection failed with "Cannot operate on a closed database". A thread
    sampler that held the frames of a project's opening made the Store's references look like its own, and once it let
    go, a caller still using the Store no longer counted."""
    import sys
    path = upgraded(tmp_path)
    net = Network(path, project_databases=True)
    try:
        files, sampled = net._project_files, []

        class Sampled(project_files.Store):
            def __init__(self, *args, **kwargs):
                sampled.append(sys._getframe())  # as sys._current_frames() does from another thread
                super().__init__(*args, **kwargs)
        monkeypatch.setattr(project_files, 'Store', Sampled)
        with files.borrowing():
            stores = net.project_stores()  # what release_stopped goes through
            sampled.clear()
        for store, _ in stores:
            with store.tx() as db:
                assert db.execute('SELECT 1').fetchone()[0] == 1
        del store, db, stores
        assert files.close_cold(keep=1, now=1e9) == 1  # nobody holds it now: closed, as before
    finally:
        close(net)
