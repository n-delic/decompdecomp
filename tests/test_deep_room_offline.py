"""Transport loss does not turn local ROM work into a broken-source review."""
import json
from types import SimpleNamespace

import pytest

from decompnet.app import deep_permuter, deep_room, room_matches
from decompnet.app.collab import Refused
from decompnet.network import NetworkError
from tests.test_deep_permuter import Log, setup
from tests.test_permute import AGENT


def test_offline_search_does_not_request_or_keep_a_lease(monkeypatch):
    net=setup(monkeypatch)
    def lost(*args):raise NetworkError("the room's host isn't reachable right now: can't reach the host (ReadTimeout)")
    link=SimpleNamespace(net=net,slug='game',error="can't reach the host",claim=lost)
    monkeypatch.setattr(net,'links',{'game':link})
    fn=net.function();search=deep_permuter.Search(net,1,10,Log(),fn)
    assert search._hold(AGENT,fn)
    assert deep_room.offline(link)
    assert not net.store.one('SELECT agent_id FROM claims')
    search.check()
    assert not search.room_holds
    search._let_go(AGENT,fn)
    assert not net.store.one('SELECT 1 FROM claims')


def test_host_refusal_does_not_become_offline_work(monkeypatch):
    net=setup(monkeypatch)
    def refused(*args):raise Refused('access denied')
    link=SimpleNamespace(net=net,slug='game',url='http://host',room='room',error='',_req=refused)
    monkeypatch.setattr(net,'links',{'game':link})
    monkeypatch.setattr(room_matches,'packet',lambda *args:{})
    search=deep_permuter.Search(net,1,10,Log(),net.function())
    assert search._hold(AGENT,net.function())
    with pytest.raises(Refused):deep_room.best(search,link,AGENT,net.function(),'draft',20)
    assert not deep_room.offline(link)
    assert not net.store.one('SELECT 1 FROM claims')


def test_best_attempt_outbox_survives_failure_and_flushes_after_reconnect(monkeypatch):
    net=setup(monkeypatch);fn=net.function()
    monkeypatch.setattr(room_matches,'packet',lambda *args:{'compiler':{'toolchain':'tested','flags':['-O2']},'header':'private'})
    link=SimpleNamespace(net=net,slug='game',url='http://host',room='room',error="can't reach the host")
    search=deep_permuter.Search(net,1,10,Log(),fn)
    deep_room.best(search,link,AGENT,fn,'improved C',20)
    stored=json.loads(net.store.one("SELECT value FROM settings WHERE key LIKE 'deep-room-best:%'")['value'])
    assert stored['source']=='improved C' and stored['evidence']['compiler']['toolchain']=='tested'
    sent=[]
    link._req=lambda *args:sent.append(args) or {'ok':False}
    deep_room.pump(link)
    assert net.store.one("SELECT 1 FROM settings WHERE key LIKE 'deep-room-best:%'")
    link._req=lambda *args:sent.append(args) or {'ok':True}
    deep_room.pump(link)
    assert sent[-1][2]['source']=='improved C'
    assert not net.store.one("SELECT 1 FROM settings WHERE key LIKE 'deep-room-best:%'")


def test_pump_keeps_a_refused_best_and_delivers_the_rest(monkeypatch):
    """A host that has no such function answers 400 for that one best; the room still syncs (it raised and failed every
    sync, and the claim the host had just granted came back as an error)."""
    net=setup(monkeypatch);fn=net.function()
    monkeypatch.setattr(room_matches,'packet',lambda *args:{})
    link=SimpleNamespace(net=net,slug='game',url='http://host',room='room',error="can't reach the host")
    search=deep_permuter.Search(net,1,10,Log(),fn)
    deep_room.best(search,link,AGENT,fn,'improved C',20)
    with net.store.tx() as db:
        db.execute("INSERT INTO settings VALUES(?,?)",(f"deep-room-best:{fn['project_id']}:999999",json.dumps(
            {'function':'func_inner','source':'x','score':5,'room':'http://host/room','updated_at':0})))
    sent=[]
    def answer(method,path,item):
        sent.append(item['function'])
        if item['function']=='func_inner':raise Refused("no function 'func_inner' in 'game'")
        return {'ok':True}
    link._req=answer
    deep_room.pump(link)
    assert sent==['func_inner',fn['name']]
    kept=net.store.all("SELECT value FROM settings WHERE key LIKE 'deep-room-best:%'")
    assert [json.loads(r['value'])['function'] for r in kept]==['func_inner']
    assert 'no function' in json.loads(kept[0]['value'])['reason']
