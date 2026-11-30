"""The repository build runs as a guarded, cancellable background job."""
import threading

from decompnet.app import repository_sync
from decompnet.network import NetworkError

from .test_repair_feedback_routes import repair_app as _repair_app

repository_app = _repair_app


def test_repository_sync_route_guards_and_duplicate_jobs(repository_app,monkeypatch):
    client,net,_=repository_app
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,root,config)VALUES('game','Game','/unused','{}')")
    monkeypatch.setattr(repository_sync,'status',lambda *args:{'folder':'/repo','supported':True})
    assert client.get('/api/repository-sync?slug=game',headers={'User-Agent':'outside'}).status_code==401
    assert client.get('/api/repository-sync?slug=game').json()['folder']=='/repo'
    data={'slug':'game','folder':'/repo'}
    assert client.post('/api/repository-sync',json=data).status_code==403
    assert client.post('/api/repository-sync',json={'slug':'game'},headers={'X-Decomp':'1'}).status_code==400
    started=threading.Event();release=threading.Event()
    def run(*args):started.set();release.wait(5);return {'accepted':[],'skipped':[]}
    monkeypatch.setattr(repository_sync,'run',run)
    try:
        first=client.post('/api/repository-sync',json=data,headers={'X-Decomp':'1'})
        assert first.status_code==200 and 'job' in first.json() and started.wait(1)
        assert client.post('/api/repository-sync',json=data,headers={'X-Decomp':'1'}).status_code==400
    finally:release.set()


def finish(client, job):
    import time
    for _ in range(200):
        state = client.get('/api/job', params={'id': job}).json()
        if state['state'] != 'running':
            return state
        time.sleep(0.05)
    raise AssertionError('the job never ended')


def test_different_repositories_sync_together_but_one_repository_only_once(repository_app, monkeypatch, tmp_path):
    client, net, _ = repository_app
    with net.store.tx() as db:
        for slug in ('one', 'two'):
            db.execute("INSERT INTO projects(slug,name,root,config)VALUES(?,?,'/unused','{}')", (slug, slug))
    started = {name: threading.Event() for name in ('first', 'second')}
    release = threading.Event()

    def run(net, slug, folder, log, **kwargs):
        started[folder.rstrip('/').rsplit('/', 1)[-1]].set()
        release.wait(5)
        return {'accepted': [], 'skipped': []}

    def post(slug, folder):
        return client.post('/api/repository-sync', json={'slug': slug, 'folder': str(folder)}, headers={'X-Decomp': '1'})

    monkeypatch.setattr(repository_sync, 'run', run)
    (tmp_path/'link').symlink_to(tmp_path/'first')
    try:
        jobs = [post('one', tmp_path/'first')]
        assert started['first'].wait(5)
        jobs.append(post('two', tmp_path/'second'))
        assert jobs[1].status_code == 200, jobs[1].text
        assert started['second'].wait(5)
        for slug, folder in (('one', tmp_path/'first'), ('one', str(tmp_path/'first') + '/'), ('one', tmp_path/'link'),
                             ('two', tmp_path/'second')):
            duplicate = post(slug, folder)
            assert duplicate.status_code == 400 and 'already running' in duplicate.json()['error']
    finally:
        release.set()
    assert all(finish(client, job.json()['job'])['state'] == 'done' for job in jobs)
    again = post('one', tmp_path/'first')
    assert again.status_code == 200 and finish(client, again.json()['job'])['state'] == 'done'


def test_a_sync_that_fails_is_stopped_or_never_starts_frees_its_repository(repository_app, monkeypatch, tmp_path):
    from decompnet.app.support import Jobs
    client, net, _ = repository_app
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,root,config)VALUES('game','Game','/unused','{}')")
    ran = []

    def run(*args):
        ran.append(args)
        raise NetworkError('could not sync')

    def post():
        return client.post('/api/repository-sync', json={'slug': 'game', 'folder': str(tmp_path)},
                           headers={'X-Decomp': '1'})

    monkeypatch.setattr(repository_sync, 'run', run)
    assert finish(client, post().json()['job'])['state'] == 'error' and len(ran) == 1
    real = Jobs.start

    def refused(*args, **kwargs):
        raise NetworkError('A source update is queued.')

    monkeypatch.setattr(Jobs, 'start', refused)
    assert 'source update' in post().json()['error']

    def stopped(jobs, *args, **kwargs):  # (before its thread calls the sync)
        events, jobs.cancel_events = jobs.cancel_events, Stopped()
        try:
            return real(jobs, *args, **kwargs)
        finally:
            jobs.cancel_events = events | jobs.cancel_events

    class Stopped(dict):
        def __setitem__(self, key, event):
            event.set()
            super().__setitem__(key, event)

    monkeypatch.setattr(Jobs, 'start', stopped)
    assert finish(client, post().json()['job'])['state'] == 'cancelled' and len(ran) == 1
    monkeypatch.setattr(Jobs, 'start', real)
    assert finish(client, post().json()['job'])['state'] == 'error' and len(ran) == 2


def test_automatic_sync_route_runs_the_build_sync_on_the_projects_checkout(repository_app, monkeypatch):
    import time

    from decompnet.app import auto_repository_sync
    client, net, _ = repository_app
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,root,config)VALUES('game','Game','/unused','{}')")
    monkeypatch.setattr(auto_repository_sync, 'folder', lambda net, slug, chosen='': '/repo')
    ran = []
    monkeypatch.setattr(auto_repository_sync, 'sync_now',
                        lambda net, slug, folder, log: ran.append((slug, folder)) or {'committed': 'abc'})
    assert client.post('/api/repository-sync', json={'slug': 'game', 'automatic': 'yes'},
                       headers={'X-Decomp': '1'}).status_code == 400
    job = client.post('/api/repository-sync', json={'slug': 'game', 'automatic': True}, headers={'X-Decomp': '1'})
    assert job.status_code == 200, job.text
    for _ in range(100):
        state = client.get('/api/job', params={'id': job.json()['job']}).json()
        if state.get('state') == 'done':
            break
        time.sleep(0.05)
    assert state['result'] == {'committed': 'abc'} and ran == [('game', '/repo')]


def test_repository_commit_requires_boolean(repository_app):
    client, _, _ = repository_app
    response = client.post('/api/repository-sync', json={'slug':'game', 'folder':'/repo', 'commit_push':'yes'},
                           headers={'X-Decomp':'1'})
    assert response.status_code == 400


def test_pull_route_reserves_one_job_and_exposes_it_for_reattachment(repository_app, monkeypatch):
    from decompnet.app import repository_pull

    client, _, _ = repository_app
    started, release = threading.Event(), threading.Event()
    reviews = []

    def run(net, slug, folder, log, *, review):
        reviews.append((slug, folder, review))
        started.set()
        release.wait(5)
        return {'pull_review': None}

    monkeypatch.setattr(repository_pull, 'run', run)
    data = {'slug': 'game', 'folder': '/repo', 'action': 'pull', 'review': 'reviewed-head'}
    url = '/api/repository-push'
    assert client.post(url, json=data).status_code == 403
    try:
        first = client.post(url, json=data, headers={'X-Decomp': '1'})
        assert first.status_code == 200 and started.wait(1)
        active = client.get(url, params={'slug': 'game', 'folder': '/repo'}).json()
        assert active['job'] == first.json()['job'] and active['action'] == 'pull'
        duplicate = client.post(url, json=data, headers={'X-Decomp': '1'})
        assert duplicate.json() == {'job': first.json()['job'], 'action': 'pull'}
        assert reviews == [('game', '/repo', 'reviewed-head')]
    finally:
        release.set()
