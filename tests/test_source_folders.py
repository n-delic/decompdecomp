"""A function filed in a folder of the ROM export's source (app/source_folders.py)."""
import pytest

from decompnet.app import saves
from decompnet.app.polish_history import detail
from decompnet.app.source_folders import normalise, set_folder
from decompnet.network import NetworkError

from .test_claims import _game


@pytest.mark.parametrize('given,want', [('audio/sfx', 'audio/sfx'), ('src/audio/', 'audio'), (' a\\b ', 'a/b'),
                                        ('', ''), ('player.c_parts', 'player.c_parts')])
def test_a_folder_is_normalised_under_src(given, want):
    assert normalise(given) == want


@pytest.mark.parametrize('bad', ['../up', 'a/../b', 'a b', '/etc/./x', 'x;rm'])
def test_a_folder_that_could_leave_src_is_refused(bad):
    with pytest.raises(NetworkError):
        normalise(bad)


def test_a_folder_is_recorded_shown_in_the_drawer_and_cleared(tmp_path):
    net, pid = _game(tmp_path, [('f', 20, 'matched')])
    assert 'src/audio/sfx/' in set_folder(net, 'game', 'f', 'audio/sfx')
    fn = net._function('f', 'game')
    assert fn['source_folder'] == 'audio/sfx'
    assert detail(net.project_store(pid), fn, history=False)['source_folder'] == 'audio/sfx'
    set_folder(net, 'game', 'f', '')
    assert net._function('f', 'game')['source_folder'] is None


def test_the_export_writes_a_filed_function_in_its_folder():
    """export.py builds the path from the row's folder, else its segment's."""
    from pathlib import Path
    text = (Path(__file__).parents[1] / 'src/decompnet/rom/export.py').read_text()
    assert 'folder = row.get("source_folder") or f["seg"]' in text
    assert 'out / "src" / folder /' in text and 'build/src/{folder}/' in text


def test_a_save_carries_the_folders(tmp_path):
    net, pid = _game(tmp_path, [('f', 20, 'matched'), ('g', 20, 'matched')])
    set_folder(net, 'game', 'f', 'audio')
    assert saves.source_folders(net.project_store(pid), pid) == {'f': 'audio'}


def test_agents_see_the_folders_already_in_use(tmp_path):
    from decompnet.app.source_folders import listing
    net, pid = _game(tmp_path, [('f', 20, 'matched'), ('g', 20, 'matched'), ('h', 20, 'matched')])
    assert 'No source folders yet' in listing(net.project_store(pid), pid)
    set_folder(net, 'game', 'f', 'audio')
    answer = set_folder(net, 'game', 'g', 'audio')
    set_folder(net, 'game', 'h', 'player')
    assert 'audio (2)' in answer
    assert listing(net.project_store(pid), pid).endswith('audio (2), player (1).')


def test_the_filing_helper_lists_unfiled_polished_functions_and_files_a_batch(tmp_path):
    from decompnet.app import filing_agents
    net, pid = _game(tmp_path, [('f', 20, 'matched'), ('g', 20, 'matched'), ('h', 20, 'matched')])
    agent, _ = net.local_agent('filer')
    with net.project_store(pid).tx() as db:
        for i, name in enumerate('fgh'):
            db.execute("UPDATE functions SET readable=1, vram=?, description=? WHERE name=?",
                       (0x80001000 + i * 0x100, f'does {name}', name))
    assert filing_agents.left(net, 'game') == 3
    set_folder(net, 'game', 'f', 'audio')
    listing = filing_agents.list_unfiled(net, 'game')
    assert '2 polished functions' in listing and 'audio (1)' in listing
    assert '- g @ 0x80001100 neighbours: audio: does g' in listing
    answer = filing_agents.set_many(net, agent, 'game', '{"g": "audio", "h": "player", "nope": "x"}')
    assert answer.startswith('Filed 2 functions; 0 polished') and 'nope' in answer
    assert 'Nothing left' in filing_agents.list_unfiled(net, 'game')
    with pytest.raises(NetworkError):
        filing_agents.set_many(net, agent, 'game', '{"g": "../out"}')
    with pytest.raises(ValueError):
        filing_agents.configure(net, 'game', {'task': 'filing'}, 1)


def test_the_function_list_carries_a_filed_functions_folder(tmp_path):
    net, pid = _game(tmp_path, [('f', 20, 'matched'), ('g', 20, 'matched')])
    set_folder(net, 'game', 'f', 'audio/sfx')
    for quick in (False, True):
        rows = {r['name']: r for r in net.function_map('game', quick=quick)}
        assert rows['f']['folder'] == 'audio/sfx' and rows['g']['folder'] is None


def test_a_filing_helpers_card_counts_the_functions_it_filed(tmp_path):
    from types import SimpleNamespace

    from decompnet.app import agent_metrics, filing_agents
    net, pid = _game(tmp_path, [('f', 20, 'matched'), ('g', 20, 'matched')])
    agent, _ = net.local_agent('filer')
    with net.project_store(pid).tx() as db:
        db.execute("UPDATE functions SET readable=1")
    filing_agents.set_many(net, agent, 'game', '{"f": "audio", "g": "player"}')
    row = agent_metrics.results(net, 'game', [SimpleNamespace(agent_name=agent.name, options={})])[agent.name]
    assert row['polished'] == 2 and row['last_polish'] is not None and row['matched'] == 0


def test_the_function_list_keeps_the_folder_when_the_first_function_is_not_filed(tmp_path):
    """The map's columns are its first row's keys (view_snapshots): an unfiled first function hid every folder."""
    net, pid = _game(tmp_path, [('f', 20, 'matched'), ('g', 20, 'matched')])
    set_folder(net, 'game', 'g', 'audio')
    rows = net.function_map('game')
    assert all('folder' in row for row in rows)
    assert [row['folder'] for row in rows] == [None, 'audio']
