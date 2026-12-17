"""A match library file carries verified C between computers; receiving it grants nothing by itself."""
import gzip
import json

import pytest

from decompnet.app import library_share
from decompnet.app.engine import RomNetwork
from decompnet.app.twins import Print
from decompnet.network import NetworkError


@pytest.fixture
def pair(tmp_path, monkeypatch):
    (tmp_path / 'a').mkdir()
    (tmp_path / 'b').mkdir()
    source = RomNetwork(tmp_path / 'a' / 'decomp.db', tmp_path / 'a')
    with source.store.tx() as db:
        db.execute('INSERT INTO projects(id,slug,name,arch,big_endian,root,config) VALUES(1,?,?,?,1,?,?)',
                   ('game1', 'First game', 'mips', str(tmp_path / 'game1'),
                    json.dumps({'platform': 'n64', 'compiler': {'toolchain': 'gcc', 'flags': ['-O2']}})))
        db.execute("INSERT INTO functions(id,project_id,name,status,size,vram,matched_source,matched_at) "
                   "VALUES(1,1,'f1','matched',32,4096,'int f1(void) {return 42;}',1)")
    (tmp_path / 'game1').mkdir()
    monkeypatch.setattr(source.twins, 'prints', lambda proj: {1: Print('same-code', [], 32)})
    source.match_library.backfill()
    other = RomNetwork(tmp_path / 'b' / 'decomp.db', tmp_path / 'b')
    return source.match_library, other.match_library, tmp_path


def test_exported_file_gives_another_library_a_donor_without_its_project(pair):
    mine, theirs, tmp = pair
    result = library_share.export_bundle(mine, tmp / 'share.decomplib')
    assert result['entries'] == 1 and result['skipped'] == []
    assert theirs.candidates('mips', 1, 'same-code', 32) == []
    assert library_share.import_bundle(theirs, tmp / 'share.decomplib') == {'entries': 1, 'new': 1, 'rejected': 0}
    donor, = theirs.candidates('mips', 1, 'same-code', 32)
    assert 'return 42' in donor['source'] and donor['game'] == 'First game' and donor['source_slug'] == ''
    assert json.loads(donor['compiler'])['toolchain'] == 'gcc'
    assert theirs.summary()['shared'] == 1


def test_import_twice_adds_nothing_and_the_file_can_be_passed_on(pair):
    mine, theirs, tmp = pair
    library_share.export_bundle(mine, tmp / 'share.decomplib')
    library_share.import_bundle(theirs, tmp / 'share.decomplib')
    assert library_share.import_bundle(theirs, tmp / 'share.decomplib')['new'] == 0
    assert library_share.export_bundle(theirs, tmp / 'again.decomplib')['entries'] == 1
    assert library_share.import_bundle(mine, tmp / 'again.decomplib')['new'] == 0


def test_a_games_own_donors_are_not_offered_back_to_it(pair):
    mine, theirs, tmp = pair
    library_share.export_bundle(mine, tmp / 'share.decomplib')
    library_share.import_bundle(theirs, tmp / 'share.decomplib')
    game = theirs.candidates('mips', 1, 'same-code', 32)[0]['game']
    with theirs.connect() as db:
        key = db.execute('SELECT id FROM games WHERE name=?', (game,)).fetchone()['id']
    assert theirs.candidates('mips', 1, 'same-code', 32, exclude=[key]) == []


def test_bad_files_and_lines_are_refused_or_skipped(pair):
    mine, theirs, tmp = pair
    (tmp / 'junk.decomplib').write_bytes(b'not gzip')
    with pytest.raises(NetworkError):
        library_share.import_bundle(theirs, tmp / 'junk.decomplib')
    with gzip.open(tmp / 'other.decomplib', 'wt') as f:
        f.write('{"format":"something-else","version":1}\n')
    with pytest.raises(NetworkError, match='not a decompdecomp'):
        library_share.import_bundle(theirs, tmp / 'other.decomplib')
    with gzip.open(tmp / 'new.decomplib', 'wt') as f:
        f.write(json.dumps({'format': library_share.FORMAT, 'version': 99}) + '\n')
    with pytest.raises(NetworkError, match='newer'):
        library_share.import_bundle(theirs, tmp / 'new.decomplib')
    library_share.export_bundle(mine, tmp / 'good.decomplib')
    with gzip.open(tmp / 'good.decomplib', 'rt') as f:
        header, line = f.read().splitlines()
    bad = json.loads(line)
    bad['size'] = -5
    missing = {k: v for k, v in json.loads(line).items() if k != 'source'}
    with gzip.open(tmp / 'mixed.decomplib', 'wt') as f:
        f.write('\n'.join([header, json.dumps(bad), json.dumps(missing), 'garbage', line]) + '\n')
    assert library_share.import_bundle(theirs, tmp / 'mixed.decomplib') == {'entries': 1, 'new': 1, 'rejected': 3}
