"""SDK function descriptions from a console's catalog reach every project's functions of that name or identity."""
import json
import tomllib
from pathlib import Path
from types import SimpleNamespace

import pytest

from decompnet import consoles
from decompnet.app import sdk_functions

from .test_claims import _game

TABLE = '''
[functions.osCreateThread]
library = "libultra"
description = "Initialises a thread."

[functions.osStartThread]
library = "libultra"
description = "Makes a thread runnable."
aliases = ["osStartThread_alias"]
'''


@pytest.fixture
def game(tmp_path, monkeypatch):
    table = tmp_path/'sdk_functions.toml'
    table.write_text(TABLE)
    net, pid = _game(tmp_path, [('osCreateThread', 20, 'matched'), ('func_80001000', 20, 'open'),
                                ('osStartThread_alias', 20, 'open'), ('myOwn', 20, 'open')])
    with net.store.tx() as db:
        db.execute("UPDATE functions SET meta=? WHERE name='func_80001000'",
                   (json.dumps({'sdk_identity': {'names': ['osStartThread'], 'fingerprint': 'x', 'size': 20}}),))
    monkeypatch.setattr(net, 'console', lambda proj: SimpleNamespace(sdk_functions_table=str(table)))
    return net, table


def _descriptions(net):
    return {r['name']: (r['description'], r['description_source'])
            for r in net.store.all('SELECT name, description, description_source FROM functions')}


def test_known_names_identities_and_aliases_get_the_catalog_description(game):
    net, _ = game
    assert sdk_functions.apply_project(net, 'game') == 3
    got = _descriptions(net)
    assert got['osCreateThread'] == ('Initialises a thread.', 'sdk')
    assert got['func_80001000'] == ('Makes a thread runnable.', 'sdk')  # proven identity, not yet renamed
    assert got['osStartThread_alias'] == ('Makes a thread runnable.', 'sdk')
    assert got['myOwn'] == (None, None)
    assert sdk_functions.apply_project(net, 'game') == 0  # nothing left to change


def test_a_changed_catalog_refreshes_its_own_descriptions_but_never_an_agents(game):
    net, table = game
    sdk_functions.apply_project(net, 'game')
    with net.store.tx() as db:
        db.execute("UPDATE functions SET description='The agent says so.', description_source='agent' "
                   "WHERE name='osCreateThread'")
    table.write_text(TABLE.replace('Makes a thread runnable.', 'Starts a thread.').replace('Initialises a thread.', 'New.'))
    sdk_functions._CACHE.clear()
    sdk_functions.apply_project(net, 'game')
    got = _descriptions(net)
    assert got['osCreateThread'] == ('The agent says so.', 'agent')
    assert got['func_80001000'] == ('Starts a thread.', 'sdk')


def test_a_polished_comment_marks_the_description_as_the_agents(tmp_path):
    net, _ = _game(tmp_path, [('f', 40, 'open')])
    agent, _ = net.local_agent('polisher')
    before = 'int f(int x) { return x; }'
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched',matched_source=?,best_source=?,matched_at=10,"
                   "description='From the SDK.',description_source='sdk'", (before, before))
    net.readability._readable(net._project('game'), net._function('f', 'game'), agent,
                              '/* Returns its argument. */\nint f(int value) { return value; }', original=before)
    row = net._function('f', 'game')
    assert (row['description'], row['description_source']) == ('Returns its argument.', 'agent')


@pytest.mark.parametrize('console_id', ['n64', 'psx', 'ps2'])
def test_shipped_catalogs_parse_and_describe_safely(console_id):
    path = Path(consoles.get(console_id).sdk_functions_table)
    functions = tomllib.loads(path.read_text())['functions']
    assert len(functions) > 100
    for name, item in functions.items():
        text = item['description']
        assert 8 <= len(text) <= 400 and '*/' not in text and '\\' not in text, name
        assert item.get('library'), name


def test_nearly_every_n64_signature_name_has_a_description():
    # names nobody could say what they do with confidence (debug-host helpers, some sprite variants) are left out
    # rather than guessed
    folder = Path(consoles.get('n64').sdk_functions_table).parent
    names = {line.split('\t')[2] for table in folder.glob('*signatures.tsv')
             for line in table.read_text().splitlines() if line and not line.startswith('#')}
    catalog = sdk_functions.load_catalog(consoles.get('n64'))
    assert len(names - set(catalog)) <= len(names) // 10
    assert set(catalog) - names == set()  # no description for a name detection never gives
