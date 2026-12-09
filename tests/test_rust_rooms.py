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


def test_room_native_judge_omits_improvement_agent_and_routes_improvements_and_matches_to_host(net, child, linked, monkeypatch, tmp_path):
    """With --judge rust on a ROM-mode room, --improvement-agent is omitted so misses run natively while improvements and matches go to the host."""
    from decompnet.app import deep_judge_plan, deep_room, experiment_evidence

    monkeypatch.setenv('DECOMP_RUST_ROOMS', 'on')
    monkeypatch.delenv('DECOMP_RUST_JUDGE', raising=False)
    monkeypatch.delenv('DECOMP_RUST_ROOM_JUDGE', raising=False)
    monkeypatch.delenv('DECOMP_RUST_NATIVE_IMPROVEMENTS', raising=False)
    monkeypatch.delenv('DECOMP_DEEP_NATIVE_RECORDS', raising=False)

    exe = rust_permuter.program()
    assert exe is not None
    rust_permuter._supports(exe)
    key = str(exe)
    for suffix in ('#native', '#records', '#trials', '#native_improvements'):
        monkeypatch.setitem(rust_permuter._PROBED, key + suffix, True)

    def fake_prepare(n, slug, name, profile=None):
        stage = tmp_path / f'stage-{slug}-{len(list(tmp_path.iterdir()))}'
        stage.mkdir(parents=True, exist_ok=True)
        plan = stage / 'plan.json'
        plan.write_text('{}')
        return str(plan), stage

    monkeypatch.setattr(deep_judge_plan, 'prepare', fake_prepare)
    monkeypatch.setattr(experiment_evidence, 'build_scope', lambda n, proj, fn: 'scope-abc')

    # Room project: native judge + local records/trials enabled, --room + --shared-history in judge_argv, NO --improvement-agent.
    run(net, Log())
    args = json.loads((child / 'args.json').read_text())
    assert '--judge' in args and args[args.index('--judge') + 1] == 'rust'
    assert '--judge-plan' in args
    assert '--records-scope' in args and args[args.index('--records-scope') + 1] == 'scope-abc'
    assert '--trial-scope' in args
    assert '--improvement-agent' not in args
    judge_argv = json.loads(args[args.index('--judge-argv') + 1])
    assert '--room' in judge_argv and '--shared-history' in judge_argv

    # Non-room project with the exact same setup DOES pass --improvement-agent.
    del net.links['game']
    run(net, Log())
    local_args = json.loads((child / 'args.json').read_text())
    assert '--judge' in local_args and local_args[local_args.index('--judge') + 1] == 'rust'
    assert '--improvement-agent' in local_args
    local_judge_argv = json.loads(local_args[local_args.index('--judge-argv') + 1])
    assert '--room' not in local_judge_argv and '--shared-history' in local_judge_argv

    # Verify HostJudge's NetJudge on a linked room project routes an improvement to deep_room.best and an exact match to deep_room.submit.
    with net.store.tx() as db:
        db.execute('UPDATE projects SET config=? WHERE slug=?',
                   (json.dumps({'platform': 'n64', 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2']}}), 'game'))
    net.links['game'] = linked
    judge = deep_judge_worker.NetJudge(net, 'game', 'f0', shared_history=True)
    routed = {'best': [], 'submit': []}
    monkeypatch.setattr(deep_room, 'best', lambda search, link, agent, fn, source, score: routed['best'].append((fn['name'], score, source)))
    monkeypatch.setattr(deep_room, 'submit', lambda search, link, agent, fn, source, evidence=None: routed['submit'].append((fn['name'], source)) or {'matched': True})
    from decompnet import scoring
    from decompnet.elfobj import FunctionObj
    fn_obj = FunctionObj('f0', 'mips', True, b'\x03\xe0\x00\x08\x00\x00\x00\x00', [])
    monkeypatch.setattr(net, '_context', lambda project_id, unit: {'header': '', 'version': 1})
    monkeypatch.setattr(net, '_compile', lambda proj, header, source, fn: type('C', (), {'ok': True, 'obj': b'obj', 'log': ''})())
    monkeypatch.setattr(net, '_target_obj', lambda fn, proj: fn_obj)

    # Improving candidate (score 12 < best 50) -> deep_room.best
    monkeypatch.setattr(net, '_evaluate', lambda fn, proj, obj: (fn_obj, False, ''))
    monkeypatch.setattr(scoring, 'diff', lambda target, cand: scoring.DiffResult(12, 100, [], False))
    reply_imp = judge('int f0(void) { return 12; }', family='reorder')
    assert reply_imp['score'] == 12 and reply_imp['matched'] is False
    assert len(routed['best']) == 1 and routed['best'][0][:2] == ('f0', 12)
    assert routed['submit'] == []

    # Exact candidate (score 0) -> deep_room.submit
    monkeypatch.setattr(net, '_evaluate', lambda fn, proj, obj: (fn_obj, True, ''))
    monkeypatch.setattr(scoring, 'diff', lambda target, cand: scoring.DiffResult(0, 100, [], True))
    reply_exact = judge('int f0(void) { return 0; }', family='reorder')
    assert reply_exact['score'] == 0 and reply_exact['matched'] is True
    assert len(routed['submit']) == 1 and routed['submit'][0][0] == 'f0'
