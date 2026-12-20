"""Recursive ROM lookup only offers hash-verified files and never moves originals or builds projects."""

import hashlib
from types import SimpleNamespace

import pytest

from decompnet.app import romlibrary


def project(root, platform='n64'):
    return SimpleNamespace(root=root, detect_platform=lambda: platform)


def needs(data):
    return {'path': 'baserom.z64', 'sha1': hashlib.sha1(data).hexdigest()}


@pytest.mark.parametrize('order', ['z64', 'v64', 'n64'])
def test_nested_n64_files_match_in_any_byte_order_without_filename_hint(tmp_path, order):
    rom = b'\x80\x37\x12\x40' + bytes(range(256)) * 1024
    original = rom
    if order == 'v64':
        rom = b''.join(rom[i:i+2][::-1] for i in range(0, len(rom), 2))
    elif order == 'n64':
        rom = b''.join(rom[i:i+4][::-1] for i in range(0, len(rom), 4))
    library = tmp_path / 'library/nested/more'
    library.mkdir(parents=True)
    file = library / 'some game.unknown'
    file.write_bytes(rom)
    root = tmp_path / 'project'
    root.mkdir()
    found = romlibrary.find(project(root), needs(original), str(tmp_path / 'library'), log=lambda *_: None)
    assert found['path'] == str(file) and not found['in_project']
    assert file.read_bytes() == rom and not list(root.iterdir())


def test_existing_rom_wins_even_without_library_setting_and_wrong_rom_does_not(tmp_path):
    file = tmp_path / 'baserom.z64'
    file.write_bytes(b'valid')
    assert romlibrary.find(project(tmp_path), needs(b'valid'), '')['in_project']
    file.write_bytes(b'wrong')
    assert romlibrary.find(project(tmp_path), needs(b'valid'), '')['path'] is None


def test_cache_is_invalidated_by_file_changes_and_alternate_version_matches(tmp_path):
    root = tmp_path / 'project'
    root.mkdir()
    lib = tmp_path / 'roms'
    lib.mkdir()
    file = lib / 'game.bin'
    file.write_bytes(b'first')
    cfg = needs(b'other')
    assert romlibrary.find(project(root, 'ps'), cfg, str(lib))['path'] is None
    file.write_bytes(b'other')
    cfg['rom_versions'] = [{'version': 'other', 'sha1': hashlib.sha1(b'other').hexdigest()}]
    cfg['sha1'] = '0' * 40
    assert romlibrary.find(project(root, 'ps'), cfg, str(lib))['path'] == str(file)


def test_missing_hash_or_folder_and_symlink_loop(tmp_path):
    p = project(tmp_path)
    assert romlibrary.find(p, {}, str(tmp_path))['path'] is None
    assert 'unavailable' in romlibrary.find(p, needs(b'x'), str(tmp_path / 'absent'))['reason']
    loop = tmp_path / 'loop'
    try:
        loop.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip('symlinks unavailable')
    assert romlibrary.find(p, needs(b'x'), str(tmp_path))['path'] is None


def test_windows_rehashes_when_same_size_overwrite_keeps_stat_timestamps(tmp_path, monkeypatch):
    file = tmp_path / 'game.bin'
    file.write_bytes(b'first')
    stat_before = file.stat()
    original_stat = type(file).stat
    def unchanged_stat(path, *args, **kwargs):
        return stat_before if path == file else original_stat(path, *args, **kwargs)
    monkeypatch.setattr(type(file), 'stat', unchanged_stat)
    monkeypatch.setattr(romlibrary, 'CACHE_HASHES', False)
    assert romlibrary.fingerprint(file, 'ps') == hashlib.sha1(b'first').hexdigest()
    file.write_bytes(b'other')
    assert romlibrary.fingerprint(file, 'ps') == hashlib.sha1(b'other').hexdigest()


class _Log:
    def __init__(self, stop_after=None):
        self.seen, self.stop_after = 0, stop_after

    def __call__(self, *_):
        pass

    def check_cancel(self):
        self.seen += 1
        if self.stop_after is not None and self.seen > self.stop_after:
            raise RuntimeError('stopped')

    def progress(self, value):
        pass


def test_games_lists_startable_files_in_subfolders_and_skips_the_rest(tmp_path):
    """The home screen's picker: game files any console starts from, nested ones too; never archives, links,
    hidden files or files no console recognises."""
    lib = tmp_path / 'roms'
    (lib / 'n64' / 'usa').mkdir(parents=True)
    rom = b'\x80\x37\x12\x40' + bytes(0x40000)
    (lib / 'n64' / 'usa' / 'game.z64').write_bytes(rom)
    (lib / 'n64' / 'tiny.z64').write_bytes(rom[:64])  # too small for a cartridge: the console turns it down
    (lib / 'notes.txt').write_text('not a game')
    (lib / 'game.zip').write_bytes(rom)
    (lib / '.hidden.z64').write_bytes(rom)
    (lib / 'link.z64').symlink_to(lib / 'n64' / 'usa' / 'game.z64')
    result = romlibrary.games(str(lib), _Log())
    assert [(g['name'], g['folder'], g['platform']) for g in result['games']] == [('game.z64', 'n64/usa', 'n64')]
    assert result['games'][0]['size'] == len(rom) and result['message'].startswith('Found 1 game ')


def test_games_reports_a_missing_folder_and_stops_when_asked(tmp_path):
    assert romlibrary.games('', _Log())['games'] == []
    assert 'unavailable' in romlibrary.games(str(tmp_path / 'gone'), _Log())['message']
    for i in range(5):
        (tmp_path / f'{i}.bin').write_bytes(b'x')
    with pytest.raises(RuntimeError):
        romlibrary.games(str(tmp_path), _Log(stop_after=2))


class _Store:
    def __init__(self, rows):
        self.rows = rows

    def all(self, sql, *args):
        return self.rows


def test_games_already_imported_are_left_out(tmp_path):
    """A game with a project (a ROM import's rom.sha1, a public decomp's game_sha1 or the SHA-1 its files expect)
    isn't offered again; the listing says how many it left out."""
    import json

    lib = tmp_path / 'roms'
    lib.mkdir()
    first = b'\x80\x37\x12\x40' + bytes(0x40000)
    second = b'\x80\x37\x12\x40' + bytes([1]) * 0x40000
    third = b'\x80\x37\x12\x40' + bytes([2]) * 0x40000
    for name, data in (('a.z64', first), ('b.z64', second), ('c.z64', third)):
        (lib / name).write_bytes(data)
    # b.z64 is stored in v64 byte order: it is still the same game as its z64 SHA-1
    (lib / 'b.z64').write_bytes(b''.join(second[i:i + 2][::-1] for i in range(0, len(second), 2)))
    net = SimpleNamespace(store=_Store([
        {'root': str(tmp_path / 'gone'), 'config': json.dumps({'rom': {'sha1': hashlib.sha1(first).hexdigest()}})},
        {'root': str(tmp_path / 'gone'), 'config': json.dumps({'kind': 'fork', 'game_sha1': hashlib.sha1(second).hexdigest()})},
        {'root': str(tmp_path / 'gone'), 'config': 'not json'},
    ]))
    known = romlibrary.imported_sha1s(net)
    result = romlibrary.games(str(lib), _Log(), known)
    assert [g['name'] for g in result['games']] == ['c.z64']
    assert result['hidden'] == 2 and '2 already have projects' in result['message']
    assert [g['name'] for g in romlibrary.games(str(lib), _Log())['games']] == ['a.z64', 'b.z64', 'c.z64']


def test_games_show_their_progress_on_the_progress_page(tmp_path):
    """A game the progress page has (by any form of its SHA-1, a v64 copy too) gets its progress there."""
    lib = tmp_path / 'roms'
    lib.mkdir()
    game = b'\x80\x37\x12\x40' + bytes([3]) * 0x40000
    (lib / 'a.v64').write_bytes(b''.join(game[i:i + 2][::-1] for i in range(0, len(game), 2)))
    (lib / 'b.z64').write_bytes(b'\x80\x37\x12\x40' + bytes([4]) * 0x40000)
    sha1 = hashlib.sha1(game).hexdigest()
    published = {sha1: {'title': 'A', 'console': 'N64', 'percent': 41.0, 'matched': 2, 'functions': 5, 'page': 'p'}}
    listed = {g['name']: g for g in romlibrary.games(str(lib), _Log(), frozenset(), published)['games']}
    assert listed['a.v64']['progress'] == published[sha1] | {'sha1': sha1}
    assert 'progress' not in listed['b.z64']
