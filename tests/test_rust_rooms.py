"""A project linked to a friend's room can be searched by the Rust deep-permute child (on by default; DECOMP_RUST_ROOMS=off keeps rooms on the Python search).

The child has no connection to the host. Its verdicts go to the app's judge worker, which opens the project's link (without sync
threads) so `Search._score` sends exact candidates and improvements through `deep_room`, as the Python search does. The supervisor
posts the turn note and does not send a match to the host a second time."""
# ruff: noqa: F401, F811 - the fixtures of test_rust_permuter are imported by name and used as arguments
import json

import pytest

from decompnet.app import deep_judge_worker, rust_permuter
from decompnet.network import NetworkError
from tests.test_rom import built
from tests.test_rust_permuter import Log, child, net, run


class FakeLink:
    def __init__(self, error=''):
        self.error, self.calls = error, []

    def call(self, route, agent, /, **data):
        self.calls.append((route, agent.name, data))
        return ''


@pytest.fixture
def linked(net):
    net.links['game'] = FakeLink()
    return net.links['game']


def test_a_room_project_is_taken_by_the_rust_search_unless_the_switch_is_off(net, linked, monkeypatch):
    monkeypatch.delenv('DECOMP_RUST_ROOMS', raising=False)
    assert rust_permuter._eligible(net, 'game', False, False) == ''  # on by default
    monkeypatch.setenv('DECOMP_RUST_ROOMS', 'off')
    assert 'DECOMP_RUST_ROOMS' in rust_permuter._eligible(net, 'game', False, False)
    assert 'host' in rust_permuter.why_python(net, 'game')
    monkeypatch.setenv('DECOMP_RUST_ROOMS', 'on')
    assert rust_permuter._eligible(net, 'game', False, False) == ''


def test_a_git_source_room_is_still_searched_in_python(net, linked, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_ROOMS', 'on')
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    assert 'imported' in rust_permuter._eligible(net, 'game', False, False)


def test_the_judge_worker_is_told_it_judges_for_a_room(net, child, linked, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_ROOMS', 'on')
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    assert '--room' in json.loads(arguments[arguments.index('--judge-argv') + 1])
    del net.links['game']
    run(net, Log())
    arguments = json.loads((child / 'args.json').read_text())
    assert '--room' not in json.loads(arguments[arguments.index('--judge-argv') + 1])


def test_a_match_is_left_to_the_host_not_sent_twice(net, child, linked, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_ROOMS', 'on')
    monkeypatch.setenv('FAKE_MODE', 'match')
    monkeypatch.setattr(rust_permuter, '_rejudge', lambda *a: pytest.fail('the worker already sent this match to the host'))
    log = Log()
    result = run(net, log)
    assert result['matched'] is False  # it counts when the host confirms it
    assert any('sent to the room host for verification' in line for line in log.lines)


def test_the_turn_ends_with_one_note_to_the_host(net, child, linked, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_ROOMS', 'on')
    run(net, Log())
    routes = [call for call in linked.calls if call[0] == '/collab/note']
    assert len(routes) == 1
    _route, agent, data = routes[0]
    assert agent.startswith('permuter-') and data['function'] == 'f0'
    assert data['text'].startswith('Deep permuter: score 50 → ') and 'candidates tested' in data['text']
    assert data['score_before'] == 50


def test_no_note_when_the_host_is_away_or_it_cannot_take_one(net, child, monkeypatch):
    monkeypatch.setenv('DECOMP_RUST_ROOMS', 'on')
    net.links['game'] = away = FakeLink(error="the room's host isn't reachable right now")
    run(net, Log())
    assert away.calls == []

    class Refusing(FakeLink):
        def call(self, route, agent, /, **data):
            raise NetworkError('host connection temporarily unavailable')

    net.links['game'] = Refusing()
    log = Log()
    result = run(net, log)  # advisory: the search's result stands
    assert result['engine'] == 'rust' and any('could not take the turn note' in line for line in log.lines)


def test_the_worker_opens_the_projects_link_without_sync_threads(net, monkeypatch):
    info = {'url': 'http://127.0.0.1:1', 'room': 'r', 'token': 'dn_x', 'member': 'friend'}
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?', (json.dumps({'platform': 'n64', 'link': info}), 'game'))
    opened = []
    monkeypatch.setattr(net, '_open_link', lambda slug, given, client=None, start=True: opened.append((slug, given, start)))
    deep_judge_worker.attach_room(net, 'game')
    assert opened == [('game', info, False)]


def test_a_room_project_without_its_link_is_an_error_not_a_local_only_search(net, monkeypatch):
    monkeypatch.setattr(net, '_open_link', lambda *a, **k: pytest.fail('nothing to open'))
    with pytest.raises(NetworkError, match='incomplete'):
        deep_judge_worker.attach_room(net, 'game')


def test_the_worker_flag_reaches_the_judge(monkeypatch):
    seen = {}
    monkeypatch.setattr(deep_judge_worker.NetJudge, 'open', classmethod(lambda cls, *a: seen.setdefault('args', a) or object()))
    monkeypatch.setattr(deep_judge_worker, 'serve', lambda *a: None)
    deep_judge_worker.main(['--db', 'd', '--workspace', 'w', '--slug', 's', '--function', 'f', '--room'])
    assert seen['args'][-1] is True
    seen.clear()
    deep_judge_worker.main(['--db', 'd', '--workspace', 'w', '--slug', 's', '--function', 'f'])
    assert seen['args'][-1] is False


# -- over a real host (loopback, the demo game): what the judge worker sends is what the host accepts

@pytest.fixture(scope='module')
def hosted(built, tmp_path_factory):
    from starlette.testclient import TestClient

    from decompnet.app import collab
    from decompnet.app.engine import RomNetwork
    h = tmp_path_factory.mktemp('rooms-host')
    host = RomNetwork(h / 'd.db', h)
    slug = host.import_rom(built, confirmed=True, log=lambda *_: None)
    host.rooms[slug] = collab.Room(host, slug)
    code = host.rooms[slug].open_invite()
    client = TestClient(collab.host_app(host, host.rooms), base_url='https://abc.trycloudflare.com')
    g = tmp_path_factory.mktemp('rooms-guest')
    guest = RomNetwork(g / 'd.db', g)
    gslug = collab.join_room(guest, f'https://abc.trycloudflare.com/join/{code}#room={slug}', 'alex', built,
                             log=lambda *_: None, client=client, start=False)
    return host, slug, guest, gslug, client, g


def _worker_net(hosted):
    """What `deep_judge_worker --room` makes: a second engine on the guest's database with the project's link, no sync threads."""
    from decompnet.app.engine import RomNetwork
    host, slug, guest, gslug, client, folder = hosted
    worker = RomNetwork(folder / 'd.db', folder)
    deep_judge_worker.attach_room(worker, gslug, client=client)
    return worker, gslug


def test_the_worker_link_reaches_the_host_with_a_match(hosted):
    from decompnet.app import deep_room
    from tests.test_app_engine import DAMAGE
    host, slug, *_ = hosted
    worker, gslug = _worker_net(hosted)
    link = worker.links[gslug]
    assert link.member == 'alex' and not link._threads  # joined as the same member; nothing running in the background
    agent, _ = worker.local_agent('permuter-test')
    fn = worker._function('func_80000808', gslug)
    search = type('S', (), {'log': staticmethod(lambda text: None), 'room_offline': False})()
    verdict = deep_room.submit(search, link, agent, fn, DAMAGE)  # an exact candidate: the host compiles it on its own ROM
    assert verdict.get('matched') or verdict.get('pending') is None
    assert host._function('func_80000808', slug)['status'] == 'matched'


def test_the_worker_link_reaches_the_host_with_an_improvement(hosted):
    from decompnet.app import deep_room
    host, slug, *_ = hosted
    worker, gslug = _worker_net(hosted)
    link = worker.links[gslug]
    agent, _ = worker.local_agent('permuter-test2')
    fn = worker._function('func_800007C4', gslug)
    before = host._function('func_800007C4', slug)['best_score']
    search = type('S', (), {'log': staticmethod(lambda text: None), 'room_offline': False})()
    source = 'int func_800007C4(void) { return 0; } /* reported by the worker link */'
    deep_room.best(search, link, agent, fn, source, 7)  # an improvement is reported, not compiled, by the host
    after = host._function('func_800007C4', slug)
    assert after['best_score'] == 7 and 'reported by the worker link' in after['best_source'] and before != 7
    assert not worker.project_store(gslug).all("SELECT 1 FROM settings WHERE key LIKE 'deep-room-best:%'")  # delivered: nothing queued
