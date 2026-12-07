"""Headless browser login uses the same guarded API without relaxing desktop or agent auth."""
from types import SimpleNamespace

import pytest
from starlette.requests import Request
from starlette.testclient import TestClient

from decompnet.app import cli, window
from decompnet.app.engine import RomNetwork
from decompnet.app.server import build
from decompnet.app.web_login import MAX_FAILURES, WebLogin

PORT=6492
ORIGIN=f'http://127.0.0.1:{PORT}'


@pytest.fixture
def web(tmp_path):
    internal=tmp_path/'.decomp';internal.mkdir()
    net=RomNetwork(internal/'decomp.db',tmp_path)
    mcp,manager,security,_=build(net,internal,PORT,'native-secret',headless=True)
    client=TestClient(mcp.streamable_http_app(transport_security=security,host='127.0.0.1'),base_url=ORIGIN)
    yield client,net,net.web_login
    manager.shutdown()
    net.deep_sweeps.shutdown()


def sign_in(client,login):
    return client.post('/login',data={'code':login.code},headers={'Origin':ORIGIN},follow_redirects=False)


def test_browser_login_cookie_api_logout_and_revocation(web):
    client,net,login=web
    assert client.get('/',follow_redirects=False).headers['location']=='/login'
    assert client.get('/api/state').status_code==401
    login_page=client.get('/login')
    assert login_page.headers['referrer-policy']=='same-origin'
    assert login.code not in login_page.text
    assert client.post('/login',data={'code':login.code}).status_code==403
    assert client.post('/login',data={'code':'wrong'},headers={'Origin':ORIGIN}).status_code==401
    answer=sign_in(client,login)
    assert answer.status_code==303
    cookie=answer.headers['set-cookie']
    assert 'HttpOnly' in cookie and 'SameSite=strict' in cookie and 'Max-Age=43200' in cookie
    token=client.cookies.get(login.cookie)
    assert token!=login.code and token!='native-secret'
    page=client.get('/')
    assert page.status_code==200 and 'data-server-mode="1"' in page.text and 'Sign out' in page.text
    assert login.code not in page.text and 'native-secret' not in page.text
    assert client.get('/api/state').status_code==200
    assert client.post('/api/settings',json={'budget_usd':3}).status_code==403
    headers={'X-Decomp':'1','Origin':ORIGIN}
    assert client.post('/api/settings',json={'budget_usd':3},headers=headers).status_code==200
    assert client.post('/api/settings',json={},headers={**headers,'Origin':'https://evil.example'}).status_code==403
    assert client.get('/api/state',headers={'Host':'evil.example'}).status_code==403
    assert client.post('/logout',headers={'Origin':'https://evil.example'}).status_code==403
    assert client.post('/logout',headers={'Origin':ORIGIN},follow_redirects=False).status_code==303
    client.cookies.set(login.cookie,token)
    assert client.get('/api/state').status_code==401


def test_server_disables_native_pickers_and_expires_browser_sessions(web,monkeypatch):
    client,net,login=web
    sign_in(client,login)
    monkeypatch.setattr('decompnet.app.picker.choose',lambda *a:pytest.fail('server opened a desktop picker'))
    answer=client.post('/api/pick',json={'kind':'folder'},headers={'X-Decomp':'1','Origin':ORIGIN})
    assert answer.status_code==400 and 'server computer' in answer.json()['error']
    login.sessions={key:0 for key in login.sessions}
    assert client.get('/',follow_redirects=False).headers['location']=='/login'
    assert client.get('/api/state').status_code==401


def test_login_is_bounded_and_rate_limited(web):
    client,_,login=web
    assert client.post('/login',content='x'*2048,headers={'Origin':ORIGIN}).status_code==413
    for _ in range(MAX_FAILURES):
        assert client.post('/login',data={'code':'no'},headers={'Origin':ORIGIN}).status_code==401
    assert sign_in(client,login).status_code==429


def test_browser_credentials_are_separate_for_each_launch_and_port():
    login=WebLogin(PORT);token,_=login.sign_in(login.code)
    request=Request({'type':'http','headers':[(b'cookie',f'{login.cookie}={token}'.encode())]})
    assert login.authorized(request)
    assert not WebLogin(PORT).authorized(request)
    assert not WebLogin(PORT+1).authorized(request)


def test_serve_parses_port_and_preserves_legacy_cli(monkeypatch):
    calls=[]
    monkeypatch.setattr(cli,'run',lambda args:calls.append(args) or 0)
    assert cli.main(['serve','--port','6492'])==0
    assert calls[-1].cmd=='serve' and calls[-1].port==6492
    assert cli.main(['--no-browser','--port','6493'])==0
    assert calls[-1].cmd is None and calls[-1].port==6493


def test_serve_refuses_to_replace_an_existing_home_or_open_its_window(tmp_path,monkeypatch,capsys):
    for key,value in [('DECOMP_SERVE',''),('DECOMP_WINDOW','1'),('DECOMP_TRAY','1')]:monkeypatch.setenv(key,value)
    monkeypatch.setattr(cli,'home_dir',lambda:tmp_path)
    monkeypatch.setattr(cli,'use_own_wine_prefix',lambda:None)
    monkeypatch.setattr(cli,'_restart_state',lambda:None)
    monkeypatch.setattr(cli,'_state',lambda path:{'port':6464})
    monkeypatch.setattr(cli,'replace_older',lambda *a:pytest.fail('serve replaced running app'))
    monkeypatch.setattr(window,'missing',lambda:pytest.fail('serve checked desktop dependencies'))
    assert cli.run(SimpleNamespace(cmd='serve',port=PORT))==1
    assert 'already has a running app' in capsys.readouterr().err
    import os
    assert os.environ['DECOMP_WINDOW']=='0' and os.environ['DECOMP_TRAY']=='0'
    assert not (tmp_path/'.decomp/server.json').exists()


def test_one_time_links_sign_in_once_and_only_on_local_hosts(web):
    client,_,login=web
    code=login.new_code()
    assert client.get(f'/pair?code={code}',headers={'Host':'evil.example'},follow_redirects=False).status_code==403
    first=client.get(f'/pair?code={code}',follow_redirects=False)
    assert first.status_code==303 and login.cookie in first.cookies
    assert client.get('/api/projects').status_code==200
    client.cookies.clear()
    again=client.get(f'/pair?code={code}',follow_redirects=False)  # spent: a link works once
    assert again.status_code==401 and 'already used' in again.text
    assert client.get('/pair?code=made-up',follow_redirects=False).status_code==401


def test_one_time_links_expire_and_are_bounded(web,monkeypatch):
    import time

    from decompnet.app import web_login
    _,_,login=web
    codes=[login.new_code() for _ in range(web_login.MAX_LINKS+1)]
    assert login.use_link(codes[0]) is None and login.use_link(codes[-1])  # the oldest gave way to the newest
    late=login.new_code()
    now=time.monotonic()
    monkeypatch.setattr(web_login.time,'monotonic',lambda:now+web_login.LINK_SECONDS+1)
    assert login.use_link(late) is None


def test_only_decomp_itself_gets_a_fresh_link(web):
    client,_,_=web
    assert client.post('/api/web-link').status_code==403
    answer=client.post('/api/web-link',headers={'User-Agent':f'{window.TOKEN_AGENT}native-secret'})
    link=answer.json()['link']
    assert link.startswith(f'{ORIGIN}/pair?code=')
    assert client.get(link.removeprefix(ORIGIN),follow_redirects=False).status_code==303


def test_serve_again_prints_a_fresh_link_to_the_running_app(tmp_path,monkeypatch,capsys):
    monkeypatch.setattr(cli,'home_dir',lambda:tmp_path)
    monkeypatch.setattr(cli,'use_own_wine_prefix',lambda:None)
    monkeypatch.setattr(cli,'_restart_state',lambda:None)
    monkeypatch.setattr(cli,'_state',lambda path:{'port':6464,'secret':'s'})
    monkeypatch.setattr(cli,'replace_older',lambda *a:pytest.fail('serve replaced running app'))
    asked=[]
    monkeypatch.setattr(cli,'_call',lambda info,path,body=None:asked.append(path) or {'link':'http://127.0.0.1:6464/pair?code=fresh'})
    assert cli.run(SimpleNamespace(cmd='serve',port=PORT))==0
    assert asked==['/api/web-link'] and '/pair?code=fresh' in capsys.readouterr().out


def test_desktop_mode_does_not_accept_browser_cookie_or_offer_login(tmp_path):
    internal=tmp_path/'.decomp';internal.mkdir()
    net=RomNetwork(internal/'decomp.db',tmp_path)
    mcp,manager,security,_=build(net,internal,PORT,'native-secret')
    client=TestClient(mcp.streamable_http_app(transport_security=security,host='127.0.0.1'),base_url=ORIGIN)
    assert client.get('/api/state',headers={'Cookie':f'decomp_web_{PORT}=native-secret'}).status_code==401
    assert client.get('/login').status_code==404
    assert client.get('/api/state',headers={'User-Agent':window.TOKEN_AGENT+'native-secret'}).status_code==200
    manager.shutdown();net.deep_sweeps.shutdown()


def test_serve_startup_never_calls_native_window_or_tray(tmp_path,monkeypatch,capsys):
    from decompnet.app import engine, server, tray
    for key,value in [('DECOMP_SERVE',''),('DECOMP_WINDOW','1'),('DECOMP_TRAY','1')]:monkeypatch.setenv(key,value)
    calls=[]
    monkeypatch.setattr(cli,'home_dir',lambda:tmp_path)
    monkeypatch.setattr(cli,'use_own_wine_prefix',lambda:None)
    monkeypatch.setattr(cli,'_restart_state',lambda:None)
    monkeypatch.setattr(cli,'_state',lambda path:None)
    monkeypatch.setattr(cli,'replace_older',lambda path:None)
    monkeypatch.setattr(window,'missing',lambda:pytest.fail('checked native dependencies'))
    monkeypatch.setattr(tray,'start',lambda *a:pytest.fail('started tray'))
    monkeypatch.setattr(cli,'_open_when_ready',lambda *a:pytest.fail('opened window'))
    socket=SimpleNamespace(getsockname=lambda:('127.0.0.1',PORT))
    monkeypatch.setattr(cli,'_listen',lambda port,exact:calls.append(('listen',port,exact)) or socket)
    net=SimpleNamespace(web_login=SimpleNamespace(code='test-code',new_code=lambda:'fresh'))
    monkeypatch.setattr('signal.signal',lambda *how:None)  # (not pytest's own Ctrl-C)
    monkeypatch.setattr(cli,'_wait_for_a_signal',lambda:[__import__('time').sleep(.01) for _ in range(500) if 'quit' not in calls])
    def network(*args,**kwargs):
        assert kwargs=={'project_databases':True}
        return net
    monkeypatch.setattr(engine,'RomNetwork',network)
    mcp=SimpleNamespace(streamable_http_app=lambda **kwargs:object())
    def build_server(*args,**kwargs):
        from decompnet.app import tui
        assert kwargs=={'headless':True,'mcp_url':None,'gateway':None,'reader':None,'on_exit':tui.release,'on_stay':tui.stay}
        return mcp,object(),object(),lambda:calls.append('quit')
    monkeypatch.setattr(server,'build',build_server)
    from decompnet.app import runtime_server
    monkeypatch.setattr(runtime_server,'Server',lambda cfg,quit_app:SimpleNamespace(run=lambda sockets:calls.append(('run',sockets))))
    assert cli.run(SimpleNamespace(cmd='serve',port=PORT))==0
    assert calls==[('listen',PORT,True),('run',[socket]),'quit']
    import json
    state=json.loads((tmp_path/'.decomp/server.json').read_text())
    assert state['mode']=='serve'
    assert 'Web sign-in code: test-code' in capsys.readouterr().out



def test_desktop_toggle_enables_revokes_and_persists_browser_access(tmp_path):
    internal=tmp_path/'.decomp';internal.mkdir()
    net=RomNetwork(internal/'decomp.db',tmp_path)
    mcp,manager,security,_=build(net,internal,PORT,'native-secret')
    client=TestClient(mcp.streamable_http_app(transport_security=security,host='127.0.0.1'),base_url=ORIGIN)
    native={'User-Agent':window.TOKEN_AGENT+'native-secret','X-Decomp':'1'}
    try:
        assert client.post('/api/web-interface',json={'enabled':True}).status_code==401
        answer=client.post('/api/web-interface',json={'enabled':True},headers=native)
        assert answer.status_code==200 and answer.json()['enabled']
        login=net.web_login
        assert answer.json()['code']==login.code
        assert client.get('/',headers=native).status_code==200
        assert 'data-server-mode' not in client.get('/',headers=native).text
        assert sign_in(client,login).status_code==303
        assert client.get('/api/state').status_code==200
        assert client.get('/api/web-interface').json()['code'] is None
        assert client.post('/api/web-interface',json={'enabled':False},headers=native).status_code==200
        assert client.get('/api/state').status_code==401
        assert client.get('/login').status_code==404
        assert client.get('/api/state',headers=native).status_code==200
        client.post('/api/web-interface',json={'enabled':True},headers=native)
        assert net.web_login is not login
        assert client.get('/api/state').status_code==401
        import json
        assert json.loads((internal/'settings.json').read_text())['web_interface_enabled'] is True
    finally:
        manager.shutdown();net.deep_sweeps.shutdown()


def test_private_remote_origin_login_and_revocation(web):
    client,net,login=web
    native={'User-Agent':window.TOKEN_AGENT+'native-secret','X-Decomp':'1'}
    remote='https://computer.example.ts.net'
    answer=client.post('/api/web-interface',json={'enabled':True,'remote_url':remote},headers=native)
    assert answer.status_code==200 and answer.json()['remote_url']==remote
    headers={'Host':'computer.example.ts.net','Origin':remote}
    assert client.get('/login',headers={'Host':'evil.example'}).status_code==403
    response=client.post('/login',data={'code':net.web_login.code},headers=headers,follow_redirects=False)
    assert response.status_code==303 and 'Secure' in response.headers['set-cookie']
    token=response.cookies.get(net.web_login.cookie)
    remote_headers={**headers,'Cookie':f'{net.web_login.cookie}={token}'}
    assert client.get('/api/state',headers=remote_headers).status_code==200
    assert client.get('/api/web-interface',headers=remote_headers).json()['code'] is None
    assert client.post('/api/settings',json={},headers={**remote_headers,'X-Decomp':'1','Origin':ORIGIN}).status_code==403
    assert client.post('/api/web-interface',json={'enabled':True,'remote_url':remote},headers={**remote_headers,'X-Decomp':'1'}).status_code==403
    client.post('/api/web-interface',json={'enabled':False},headers=native)
    assert client.get('/api/state',headers=remote_headers).status_code==401


@pytest.mark.parametrize('url',['http://computer.example.ts.net','https://evil.example','https://computer.example.ts.net/path','https://user@computer.example.ts.net','https://computer.example.ts.net?code=x'])
def test_remote_origin_rejects_unsafe_addresses(url):
    from decompnet.app.web_login import remote_origin
    with pytest.raises(ValueError):
        remote_origin(url)


def test_installable_web_assets_and_offline_worker(web):
    import json
    import shutil
    import subprocess
    from pathlib import Path

    client,_,login=web
    sign_in(client,login)
    page=client.get('/').text
    assert 'rel="manifest"' in page and 'apple-touch-icon' in page
    manifest=client.get('/assets/manifest.webmanifest').json()
    assert manifest['display']=='standalone' and manifest['start_url']=='/'
    for icon in manifest['icons']:
        assert client.get(icon['src']).content.startswith(b'\x89PNG')
    worker=client.get('/sw.js')
    assert worker.status_code==200 and worker.headers['service-worker-allowed']=='/'
    assert '__BUILD__' not in worker.text
    assert client.get('/sw.js',headers={'Host':'evil.example'}).status_code==403
    assert login.code not in worker.text and login.code not in json.dumps(manifest)
    node=shutil.which('node')
    if node:
        for script in ['gui_pwa.js','gui_pwa_reconnect.js']:
            subprocess.run([node,str(Path(__file__).with_name(script))],check=True,capture_output=True,text=True,timeout=30)


@pytest.fixture
def github(web,monkeypatch):
    from decompnet.app import web_github
    client,net,_=web
    native={'User-Agent':window.TOKEN_AGENT+'native-secret','X-Decomp':'1'}
    remote='https://computer.example.ts.net'
    async def owner(login):
        return {'id':40120498,'login':'RetroGameDeveloper','type':'User'}
    monkeypatch.setattr(web_github,'github_user',owner)
    assert client.post('/api/web-interface',json={'enabled':True,'remote_url':remote},headers=native).status_code==200
    answer=client.post('/api/web-github',json={'enabled':True,'client_id':'example-client','client_secret':'private-oauth-secret','login':'RetroGameDeveloper'},headers=native)
    assert answer.status_code==200
    return client,net,native,remote


def start_github(client,remote):
    from urllib.parse import parse_qs, urlsplit
    response=client.get(remote+'/login/github',follow_redirects=False)
    assert response.status_code==303
    return response,parse_qs(urlsplit(response.headers['location']).query)


def test_github_identity_pkce_secure_cookie_and_secret_redaction(github,monkeypatch):
    import base64
    import hashlib

    from decompnet.app import web_github
    client,net,native,remote=github
    page=client.get(remote+'/login').text
    assert 'Sign in with GitHub' in page and "name='code'" not in page
    assert client.post(remote+'/login',data={'code':net.web_login.code},headers={'Origin':remote}).status_code==403
    info=client.get('/api/web-github',headers=native).json()
    assert info['user_id']==40120498 and info['secret_set']
    assert 'private-oauth-secret' not in str(info)
    assert 'private-oauth-secret' not in client.get('/api/state',headers=native).text
    response,query=start_github(client,remote)
    assert 'Secure' in response.headers['set-cookie'] and 'SameSite=lax' in response.headers['set-cookie']
    assert query['code_challenge_method']==['S256'] and not query.get('scope')
    assert query['redirect_uri']==[remote+'/login/github/callback']
    state=query['state'][0]
    pending=net.web_login.oauth_states[state]
    challenge=base64.urlsafe_b64encode(hashlib.sha256(pending['verifier'].encode()).digest()).decode().rstrip('=')
    assert challenge==query['code_challenge'][0]
    seen=[]
    async def identity(config,code,verifier,callback):
        seen.append((code,verifier,callback))
        return {'id':40120498,'login':'renamed-owner'}
    monkeypatch.setattr(web_github,'identity',identity)
    response=client.get(remote+'/login/github/callback',params={'code':'authorization-code','state':state},follow_redirects=False)
    assert response.status_code==303 and response.headers['location']=='/'
    assert seen==[('authorization-code',pending['verifier'],remote+'/login/github/callback')]
    assert 'HttpOnly' in response.headers['set-cookie'] and 'Secure' in response.headers['set-cookie']
    assert client.get(remote+'/api/state').status_code==200
    assert client.get(remote+'/api/web-interface').json()['code'] is None
    assert client.post(remote+'/api/web-github',json={'enabled':False},headers={'Origin':remote,'X-Decomp':'1'}).status_code==403
    assert client.get(remote+'/login/github/callback',params={'code':'authorization-code','state':state}).status_code==403
    assert client.post('/api/web-github',json={'enabled':False},headers=native).status_code==200
    assert client.get(remote+'/api/state').status_code==401
    assert 'Sign-in code' in client.get(remote+'/login').text


@pytest.mark.parametrize('case',['wrong-state','missing-cookie','expired','wrong-account','settings-changed','denied'])
def test_github_rejects_invalid_authorizations(github,monkeypatch,case):
    from decompnet.app import web_github
    client,net,native,remote=github
    _,query=start_github(client,remote)
    state=query['state'][0]
    calls=[]
    async def identity(*args):
        calls.append(True)
        return {'id':7}
    monkeypatch.setattr(web_github,'identity',identity)
    if case=='wrong-state':state='wrong'
    if case=='missing-cookie':client.cookies.clear()
    if case=='expired':net.web_login.oauth_states[state]['expires']=0
    if case=='settings-changed':client.post('/api/web-github',json={'enabled':False},headers=native)
    params={'state':state,'code':'provider-code'}
    if case=='denied':params['error']='access_denied'
    response=client.get(remote+'/login/github/callback',params=params,follow_redirects=False)
    assert response.status_code in (400,403)
    assert client.get(remote+'/api/state').status_code==401
    assert calls==([True] if case=='wrong-account' else [])


def test_github_exchange_contacts_only_github_and_keeps_credentials_server_side(monkeypatch):
    import anyio
    import httpx

    from decompnet.app import web_github
    seen=[]
    def handler(request):
        seen.append(request)
        if request.url.host=='github.com':
            assert request.url.path=='/login/oauth/access_token'
            return httpx.Response(200,json={'access_token':'temporary-token'})
        assert request.url.host=='api.github.com' and request.url.path=='/user'
        assert request.headers['Authorization']=='Bearer temporary-token'
        return httpx.Response(200,json={'id':40120498})
    original=httpx.AsyncClient
    monkeypatch.setattr(httpx,'AsyncClient',lambda **kwargs:original(transport=httpx.MockTransport(handler),**kwargs))
    result=anyio.run(web_github.identity,{'client_id':'app','client_secret':'server-secret'},'code','pkce-verifier','https://host.tail.ts.net/login/github/callback')
    assert result=={'id':40120498} and len(seen)==2
    body=seen[0].content.decode()
    assert 'client_secret=server-secret' in body and 'code_verifier=pkce-verifier' in body
    assert b'server-secret' not in seen[1].content


def test_source_queue_routes_use_existing_write_guard(web,monkeypatch):
    client,net,login=web
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,arch,root,config) VALUES('test','Test','mips','.', '{}')")
    sign_in(client,login)
    called=[]
    monkeypatch.setattr(net.source_queue,'start',lambda slug,assembly:called.append((slug,assembly)) or {'state':'running','job':'queued'})
    body={'slug':'test','action':'queue-start','include_assembly':True}
    assert client.post('/api/source-preparation',json=body).status_code==403 and not called
    response=client.post('/api/source-preparation',json=body,headers={'X-Decomp':'1','Origin':ORIGIN})
    assert response.status_code==200 and response.json()['job']=='queued' and called==[('test',True)]


def test_second_launcher_does_not_start_workers_while_home_is_opening(tmp_path,monkeypatch,capsys):
    from decompnet.writer_gate import WriterGate
    internal=tmp_path/'.decomp';internal.mkdir()
    monkeypatch.setattr(cli,'home_dir',lambda:tmp_path)
    monkeypatch.setattr(cli,'use_own_wine_prefix',lambda:None)
    monkeypatch.setattr(cli,'_restart_state',lambda:None)
    monkeypatch.setattr(cli,'_state',lambda _:None)
    monkeypatch.setattr(cli,'replace_older',lambda _:None)
    monkeypatch.setattr(cli,'_listen',lambda *a,**kw:pytest.fail('second server must not bind a socket'))
    with WriterGate(internal/'server-instance').hold():
        assert cli.run(SimpleNamespace(cmd='serve',port=PORT))==0
    assert 'already starting' in capsys.readouterr().out
