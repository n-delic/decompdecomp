"""Manual MCP credentials stay scoped, survive restart and can be revoked."""
import json

import pytest

from decompnet.app import manual_mcp
from decompnet.app.engine import RomNetwork
from decompnet.app.support import Settings
from decompnet.network import NetworkError
from tests.test_claims import _game


def test_credentials_are_scoped_persistent_and_revocable(tmp_path):
    net = RomNetwork(tmp_path / 'test.db', tmp_path)
    settings = Settings(tmp_path / 'settings.json')
    with net.store.tx() as db:
        for slug in ('one', 'two'):
            db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                       (slug, slug, 'mips', str(tmp_path), '{}'))
    for slug in ('', 'missing'):
        with pytest.raises(NetworkError):
            manual_mcp.create(net, settings, slug)
    first = manual_mcp.create(net, settings, 'one')
    second = manual_mcp.create(net, settings, 'two')
    assert first['token'] not in settings.path.read_text()
    assert 'token' not in json.dumps(manual_mcp.connections(settings))
    agent = net.authenticate(first['token'])
    restored = Settings(settings.path)
    assert manual_mcp.project_for(net, restored, agent.id) == 'one'
    assert manual_mcp.project_for(net, restored, second['id']) == 'two'
    manual_mcp.revoke(net, restored, agent.id)
    assert manual_mcp.project_for(net, Settings(settings.path), agent.id) is None
    with pytest.raises(NetworkError, match='invalid API token'):
        net.authenticate(first['token'])
    retired = net.store.one('SELECT origin FROM agents WHERE id=?', agent.id)
    assert retired['origin'] == 'manual-mcp:revoked'
    replacement = manual_mcp.create(net, restored, 'one')
    assert replacement['id'] != agent.id
    assert manual_mcp.project_for(net, restored, second['id']) == 'two'
    with net.store.tx() as db:
        db.execute('DELETE FROM projects WHERE slug=?', ('two',))
    assert manual_mcp.project_for(net, restored, second['id']) is None


def test_revoke_releases_the_connection_claim_without_touching_other_agents(tmp_path):
    net, _ = _game(tmp_path, [('held', 4, 'open')])
    settings = Settings(tmp_path / 'settings.json')
    connection = manual_mcp.create(net, settings, 'game')
    agent = net.authenticate(connection['token'])
    assert net.claim_row(agent, 'game', 'held')['name'] == 'held'
    manual_mcp.revoke(net, settings, agent.id + 100)  # an unknown connection is already gone
    assert net.store.one('SELECT 1 FROM claims WHERE agent_id=?', agent.id)
    manual_mcp.revoke(net, settings, agent.id)
    assert net.store.one('SELECT 1 FROM claims WHERE agent_id=?', agent.id) is None
    with pytest.raises(NetworkError, match='invalid API token'):
        net.authenticate(connection['token'])


def test_server_resolves_manual_credentials_and_rejects_revoked_tokens(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from starlette.testclient import TestClient

    from decompnet.app import tools, window
    from decompnet.app.server import build

    resolve = []
    original = tools.build_mcp

    def capture(net, agent_of, **kwargs):
        resolve.append(agent_of)
        return original(net, agent_of, **kwargs)

    monkeypatch.setattr(tools, 'build_mcp', capture)
    home = tmp_path / '.decomp'
    home.mkdir()
    net = RomNetwork(home / 'test.db', tmp_path)
    with net.store.tx() as db:
        db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                   ('game', 'Game', 'mips', str(tmp_path), '{}'))
    mcp, _, security, _ = build(net, home, 6501, 'manual-test-secret')
    client = TestClient(mcp.streamable_http_app(transport_security=security, host='127.0.0.1'),
                        base_url='http://127.0.0.1:6501',
                        headers={'User-Agent': window.TOKEN_AGENT + 'manual-test-secret', 'X-Decomp': '1'})
    connection = client.post('/api/manual-mcp', json={'action': 'create', 'slug': 'game'}).json()
    context = SimpleNamespace(headers={'Authorization': 'Bearer ' + connection['token']})
    agent, slug = resolve[0](context)
    assert agent.id == connection['id'] and slug == 'game'
    with pytest.raises(NetworkError):
        resolve[0](SimpleNamespace(headers={'Authorization': 'Bearer invalid'}))
    assert client.post('/api/manual-mcp', json={'action': 'revoke', 'id': agent.id}).status_code == 200
    with pytest.raises(NetworkError, match='invalid API token'):
        resolve[0](context)
    another = client.post('/api/manual-mcp', json={'action': 'create', 'slug': 'game'}).json()
    assert client.post('/api/delete', json={'slug': 'game'}).status_code == 200
    assert not client.get('/api/manual-mcp').json()['connections']
    with pytest.raises(NetworkError, match='invalid API token'):
        net.authenticate(another['token'])


def test_revoke_frees_only_its_connection_claims_and_keeps_attempts(tmp_path):
    import time
    net=RomNetwork(tmp_path/'test.db',tmp_path);settings=Settings(tmp_path/'settings.json')
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,name,arch,root,config) VALUES(1,'one','one','mips',?,'{}')",(str(tmp_path),))
        for fid in (1,2):db.execute("INSERT INTO functions(id,project_id,name) VALUES(?,1,?)",(fid,'f'+str(fid)))
    own=manual_mcp.create(net,settings,'one');other=manual_mcp.create(net,settings,'one')
    own_agent=net.authenticate(own['token'])
    with net.store.tx() as db:
        for fid,aid in ((1,own['id']),(2,other['id'])):db.execute('INSERT INTO claims VALUES(?,?,?,?)',(fid,aid,time.time(),time.time()+1800))
        db.execute('INSERT INTO attempts(function_id,agent_id,score,source) VALUES(1,?,10,?)',(own['id'],'saved C'))
    manual_mcp.revoke(net,settings,own['id'])
    assert not net.store.one('SELECT 1 FROM claims WHERE function_id=1')
    assert net.store.one('SELECT agent_id FROM claims WHERE function_id=2')['agent_id']==other['id']
    assert net.store.one('SELECT source FROM attempts')['source']=='saved C'
    with pytest.raises(NetworkError,match='revoked'):
        with net.attempt_turn(own_agent,net.store.one('SELECT * FROM functions WHERE id=1')):pass
    manual_mcp.revoke(net,settings,other['id']+100)
    assert net.store.one('SELECT agent_id FROM claims WHERE function_id=2')


def test_revocation_drains_an_inflight_attempt_before_releasing_its_claim(tmp_path):
    import threading
    import time
    net=RomNetwork(tmp_path/'test.db',tmp_path);settings=Settings(tmp_path/'settings.json')
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(id,slug,name,arch,root,config) VALUES(1,'one','one','mips',?,'{}')",(str(tmp_path),))
        db.execute("INSERT INTO functions(id,project_id,name) VALUES(1,1,'f')")
    connection=manual_mcp.create(net,settings,'one');agent=net.authenticate(connection['token'])
    with net.store.tx() as db:db.execute('INSERT INTO claims VALUES(1,?,?,?)',(agent.id,time.time(),time.time()+1800))
    fn=net.store.one('SELECT * FROM functions WHERE id=1')
    entered=threading.Event();finish=threading.Event();revoked=threading.Event()
    def compile_attempt():
        with net.attempt_turn(agent,fn):
            entered.set()
            assert finish.wait(5)
            with net.store.tx() as db:
                db.execute('INSERT INTO attempts(function_id,agent_id,score,source) VALUES(1,?,10,?)',(agent.id,'finished before release'))
    def revoke():
        manual_mcp.revoke(net,settings,agent.id);revoked.set()
    compiler=threading.Thread(target=compile_attempt);compiler.start();assert entered.wait(5)
    worker=threading.Thread(target=revoke);worker.start()
    try:
        assert not revoked.wait(.05)
        assert net.store.one('SELECT 1 FROM claims WHERE function_id=1')
    finally:
        finish.set();compiler.join(5);worker.join(5)
    assert revoked.is_set() and not net.store.one('SELECT 1 FROM claims WHERE function_id=1')
    assert net.store.one('SELECT source FROM attempts')['source']=='finished before release'
    with pytest.raises(NetworkError,match='revoked'):net.claim_row(agent,'one','f')


def test_resolving_a_connections_project_never_waits_for_the_project_sync(tmp_path):
    """Every tool call asks which project its connection is for. That is an existence check: it once synced saved
    progress first, queued behind the project lock a saved-file check holds, and parked every call (and the work lane)
    for minutes before it began."""
    net = RomNetwork(tmp_path / 'test.db', tmp_path)
    settings = Settings(tmp_path / 'settings.json')
    with net.store.tx() as db:
        db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                   ('one', 'one', 'mips', str(tmp_path), '{}'))
    connection = manual_mcp.create(net, settings, 'one')
    synced = []

    class Progress:
        viewing = False

        def sync(self, *args, **kwargs):
            synced.append(args)
            raise AssertionError('the project lookup must not sync saved progress')
    net.progress = Progress()
    assert manual_mcp.project_for(net, settings, connection['id']) == 'one'
    assert synced == []


def test_all_projects_connection_waits_for_the_agent_to_choose(tmp_path):
    net = RomNetwork(tmp_path / 'test.db', tmp_path)
    settings = Settings(tmp_path / 'settings.json')
    with net.store.tx() as db:
        for slug in ('one', 'two'):
            db.execute('INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)',
                       (slug, slug, 'mips', str(tmp_path), '{}'))
    every = manual_mcp.create(net, settings, manual_mcp.ALL)
    fixed = manual_mcp.create(net, settings, 'one')
    assert manual_mcp.is_all(settings, every['id']) and not manual_mcp.is_all(settings, fixed['id'])
    assert manual_mcp.project_for(net, settings, every['id']) is None
    with pytest.raises(NetworkError):
        manual_mcp.choose(net, settings, every['id'], 'missing')
    with pytest.raises(NetworkError, match='fixed'):
        manual_mcp.choose(net, settings, fixed['id'], 'two')
    manual_mcp.choose(net, settings, every['id'], 'two')
    assert manual_mcp.project_for(net, Settings(settings.path), every['id']) == 'two'
    manual_mcp.choose(net, settings, every['id'], 'one')
    assert manual_mcp.project_for(net, settings, every['id']) == 'one'


def test_a_manual_connection_gives_each_workers_claim_its_own_function(tmp_path):
    """A client ran four matching subagents through one connection: with one claim per identity each claim_function
    handed back a sibling's function, and they released one another's work every few seconds."""
    import decompnet.network as network
    net, _ = _game(tmp_path, [(f'f{i}', 4 + i, 'open') for i in range(network.PARALLEL_CLAIMS + 1)])
    settings = Settings(tmp_path / 'settings.json')
    agent = net.authenticate(manual_mcp.create(net, settings, 'game')['token'])
    names = [net.claim_row(agent, 'game')['name'] for _ in range(network.PARALLEL_CLAIMS)]
    assert len(set(names)) == network.PARALLEL_CLAIMS
    # a worker naming its own function renews it, never another worker's
    assert net.claim_row(agent, 'game', names[2])['name'] == names[2]
    with pytest.raises(NetworkError, match='release_function one first'):
        net.claim_row(agent, 'game')
    net.release(agent, names[0], 'done with it', 'game')
    assert net.claim_row(agent, 'game')['name'] not in names[1:]
    # an app helper still holds one claim at a time
    helper, _ = net.local_agent('claude-haiku-1')
    with net.store.tx() as db:
        db.execute('DELETE FROM claims WHERE agent_id=?', (agent.id,))
    first = net.claim_row(helper, 'game')['name']
    assert net.claim_row(helper, 'game')['name'] == first


def test_all_projects_connection_lists_every_project_tool_before_choosing(tmp_path):
    """Clients read the tool list once: listing only choose_project until a project was chosen left an agent with
    nothing else to call, and it called the HTTP endpoint by hand to reach the rest."""
    from decompnet.app import tools
    net, _ = _game(tmp_path, [('f', 4, 'open')])
    # (with its agent, as the server asks: an error report, its policy was looked up in a project with no name)
    names = set(tools.any_project_tools(net, net.authenticate(net.register_agent('all', 'you'))))
    assert {'claim_function', 'compile_and_diff', 'release_function', 'get_function'} <= names
    assert set(tools.project_tools(net, 'game')) <= names
