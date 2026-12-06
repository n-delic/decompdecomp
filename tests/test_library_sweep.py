"""Identical code from other games, in every game at once (library_sweep.py), and the library stage it runs."""
import json

import pytest

from decompnet.app import library_sweep
from decompnet.app.engine import RomNetwork
from decompnet.app.twins import Job, Print


@pytest.fixture
def games(tmp_path, monkeypatch):
    """game1 has `f1` matched; game2 and game3 have the same code open."""
    net = RomNetwork(tmp_path / 'decomp.db', tmp_path)
    with net.store.tx() as db:
        for i, name in enumerate(('First game', 'Second game', 'Third game'), 1):
            db.execute('INSERT INTO projects(id,slug,name,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)',
                       (i, f'game{i}', name, 'mips', 1, str(tmp_path / f'game{i}'),
                        json.dumps({'kind': 'rom', 'platform': 'n64', 'compiler': {'toolchain': 'gcc', 'flags': ['-O2']}})))
            db.execute("INSERT INTO functions(id,project_id,name,status,size,vram,matched_source,matched_at) "
                       "VALUES(?,?,?,?,32,4096,?,1)",
                       (i, i, f'f{i}', 'matched' if i == 1 else 'open', 'int f1(void) {return 42;}' if i == 1 else None))
    monkeypatch.setattr(net.twins, 'prints', lambda proj: {proj['id']: Print('same-code', [], 32)})
    for i in (1, 2, 3):
        (tmp_path / f'game{i}').mkdir()
    net.match_library.archive_project(net.project_row('game1'))
    return net


def test_sweep_matches_identical_code_in_every_game_and_skips_misses_next_time(games, monkeypatch):
    net = games
    judged = []

    def judge(agent, proj, a, b, source, **kwargs):
        judged.append((proj['slug'], b['name']))
        assert f"int {b['name']}(void)" in source  # the donor's names swapped for the destination's
        if proj['slug'] != 'game2':
            return 'miss', 'Rejected by destination judge'
        with net.project_store(proj['id']).tx() as db:
            db.execute("UPDATE functions SET status='matched',matched_source=? WHERE id=?", (source, b['id']))
        return 'match', ''
    monkeypatch.setattr(net.twins, '_attempt_twin', judge)
    result = library_sweep.run(net, Job())
    assert sorted(judged) == [('game2', 'f2'), ('game3', 'f3')]
    assert result['matched'] == 1 and result['tried'] == 2 and result['functions'] == 2
    assert [g['slug'] for g in result['games']] == ['game2']
    judged.clear()
    again = library_sweep.run(net, Job())
    assert judged == [] and again['skipped'] == 1 and again['tried'] == 0  # game3's miss isn't compiled again


def test_library_misses_are_read_from_the_destination_project(games, monkeypatch):
    """Misses are written to the destination's database; looking for them in the app's own found none on a home with
    per-project databases, so every search compiled every known miss again."""
    net = games
    seen = []
    original = net.twins._missed

    def missed(b_id, source, *, project_id=None):
        seen.append(project_id)
        return original(b_id, source, project_id=project_id)
    monkeypatch.setattr(net.twins, '_missed', missed)
    monkeypatch.setattr(net.twins, '_attempt_twin', lambda *a, **k: ('miss', 'no'))
    net.match_library.reuse(net.twins, net.project_row('game3'))
    assert seen == [3]


def test_same_renamed_code_from_two_donor_games_compiles_once(games, monkeypatch):
    net = games
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source='int f2(void) {return 42;}' WHERE id=2")
    net.match_library.archive_project(net.project_row('game2'))
    calls = []
    monkeypatch.setattr(net.twins, '_attempt_twin', lambda *a, **k: calls.append(1) or ('miss', 'no'))
    assert len(net.match_library.candidates('mips', 1, 'same-code', 32, {net.match_library.game_key(net.project_row('game3'))})) == 2
    net.match_library.reuse(net.twins, net.project_row('game3'))
    assert len(calls) == 1


def test_sweep_stops_when_asked(games, monkeypatch):
    net = games
    monkeypatch.setattr(net.twins, '_attempt_twin', lambda *a, **k: pytest.fail('stopped sweeps compile nothing'))
    job = Job()
    job.stop.set()
    assert library_sweep.run(net, job)['tried'] == 0


def test_sweep_leaves_out_projects_joined_from_a_room(games):
    net = games
    net.links['game3'] = object()
    try:
        assert [p['slug'] for p in library_sweep.eligible(net)] == ['game1', 'game2']
    finally:
        net.links.pop('game3')
