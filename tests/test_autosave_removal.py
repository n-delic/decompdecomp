"""A removed catalog snapshot must not stop other autosave workers or hide damaged owners."""
import json
import threading

import pytest

from decompnet.app.saves import Autosave
from decompnet.network import Network, NetworkError
from tests.test_project_database_migration import close, legacy


@pytest.fixture(params=[False,True],ids=['shared-file','project-files'])
def data(tmp_path,request):
    path=tmp_path/'catalog.db';legacy(path)
    net=Network(path,project_databases=request.param)
    for slug in ('first','second'):
        with net.project_store(slug).tx() as db:
            db.execute('UPDATE projects SET config=? WHERE slug=?',(json.dumps({'kind':'rom','rom':{'sha1':'synthetic'}}),slug))
    yield net
    close(net)


def test_removed_after_discovery_cancels_old_worker_and_starts_remaining_project(data,monkeypatch):
    net=data;auto=Autosave(net);cancel=threading.Event()
    auto.workers['first']={'cancel':cancel}
    resolver=net.project_store;removed=[];started=[]
    def resolve(project):
        if project=='first' and not removed:
            removed.append(True)
            net.remove_project('first')
            # Legacy resolver intentionally returns the shared Store even for a
            # removed slug; the catalog snapshot must still be discarded.
            if net._project_files is None:raise NetworkError('Project removed')
        return resolver(project)
    monkeypatch.setattr(net,'project_store',resolve)
    monkeypatch.setattr(auto,'_project_loop',lambda slug,worker:started.append(slug))
    auto._reconcile()
    auto.workers['second']['thread'].join(timeout=2)
    assert cancel.is_set() and set(auto.workers)=={'second'} and started==['second']
    assert [r['slug'] for r in auto._projects()]==['second']


def test_existing_catalog_identity_does_not_hide_owner_failures(data,monkeypatch):
    net=data;auto=Autosave(net)
    def broken(_):raise NetworkError('Cannot read project owner')
    with monkeypatch.context() as patch:
        patch.setattr(net,'project_store',broken)
        with pytest.raises(NetworkError,match='Cannot read project owner'):auto._projects()


def queued_commit(net):
    """'first' with automatic commits on and one pending job, as a match queues it."""
    with net.project_store('first').tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?',
                   (json.dumps({'kind':'rom','rom':{'sha1':'synthetic'},'auto_commit_matches':True,
                                'auto_commit_folder':'/nonexistent','auto_commit_branch':'refs/heads/main'}),'first'))
        db.execute("INSERT INTO auto_match_commits(id,project_id,function_id,attempt_id,created_at,notes_after,snapshot) "
                   "VALUES('job',1,10,1,0,0,'{}')")


def test_project_removed_during_an_automatic_commit_ends_it_quietly(tmp_path,monkeypatch):
    """A project removed while its commit job read the save: the job's error was written back to its fenced
    database, which failed with "This project moved to its own database" and was logged every 30 seconds."""
    from types import SimpleNamespace

    from decompnet.app import match_commits, saves
    path=tmp_path/'catalog.db';legacy(path)
    net=Network(path,project_databases=True)
    try:
        queued_commit(net)
        net.progress=SimpleNamespace(_project_lock=lambda slug:threading.Lock(),forget=lambda *a:None)
        net.cfg=lambda proj:json.loads(proj['config'])
        real=saves.default_folder
        def removed_meanwhile(net_,slug):
            net.remove_project(slug)
            return real(net_,slug)
        monkeypatch.setattr(saves,'default_folder',removed_meanwhile)
        match_commits.process(net,'first')  # raised IntegrityError
    finally:
        close(net)


def test_commit_loop_ends_for_a_removed_project(tmp_path,monkeypatch,caplog):
    path=tmp_path/'catalog.db';legacy(path)
    net=Network(path,project_databases=True)
    try:
        queued_commit(net)
        auto=Autosave(net);worker={'row':net.project_store('first').one("SELECT * FROM projects WHERE slug='first'")}
        auto.workers['first']=worker
        monkeypatch.setattr('decompnet.app.project_activity.active',lambda *a:True)
        def gone(slug,output):
            net.remove_project(slug)
            raise NetworkError('This project is not in the catalog.')
        monkeypatch.setattr(auto,'_commit_once',gone)
        thread=threading.Thread(target=auto._commit_loop,args=('first',worker),daemon=True);thread.start()
        thread.join(timeout=5)
        assert not thread.is_alive() and 'commit_retry_after' not in worker
        assert 'Could not process automatic commits' not in caplog.text
    finally:
        auto.stop.set();close(net)
