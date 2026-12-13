"""The build sync keeps up with the app: new function boundaries re-export the build, and constants in read-only
data are mapped from the code beside them once `build.py check` proves the mapping."""
import json

from decompnet.app import auto_repository_sync, rebuildable_repository, repository_sync
from decompnet.network import NetworkError

SEGMENTS = [
    {'kind': 'code', 'start': 0x1000, 'end': 0x2000, 'vram': 0x80001000},
    {'kind': 'code', 'start': 0x3000, 'end': 0x4000, 'vram': 0x80010000},
]


def test_candidates_come_from_the_code_after_then_before_and_never_inside_code():
    # Data at 0x8000F000 sits right before the second segment: its offset first, then the first segment's.
    found = repository_sync.mapping_candidates({'segments': SEGMENTS}, 0x10000, 0x8000F000, 16)
    assert found[0] == {'rom_start': 0x2000, 'rom_end': 0x2010, 'vram': 0x8000F000}
    assert found[1] == {'rom_start': 0xF000, 'rom_end': 0xF010, 'vram': 0x8000F000}
    # (a smaller image has no room at the first segment's offset)
    assert len(repository_sync.mapping_candidates({'segments': SEGMENTS}, 0x8000, 0x8000F000, 16)) == 1
    # A place that falls inside a code segment's own bytes is never offered.
    assert repository_sync.mapping_candidates({'segments': SEGMENTS}, 0x10000, 0x8000FFF8, 16) == []


def _stage(tmp_path, mappings=()):
    (tmp_path / 'game.z64').write_bytes(bytes(0x10000))
    manifest = tmp_path / 'build.json'
    manifest.write_text(json.dumps({'image': 'game.z64', 'segments': SEGMENTS, 'data_mappings': list(mappings)}))
    return manifest


def test_a_mapping_stays_only_when_the_check_proves_it(tmp_path, monkeypatch):
    manifest = _stage(tmp_path)
    seen = []

    def checks(stage, names, log):
        mappings = json.loads(manifest.read_text())['data_mappings']
        seen.append((names[0], mappings))
        ok = names[0] == 'jumps' and mappings and mappings[-1]['rom_start'] == 0x2000
        yield names[0], 0 if ok else 1, 'still not identical'

    monkeypatch.setattr(repository_sync, '_checks', checks)
    unverified = 'f: not identical yet\n  - unverified constant at 0x8000F000 (16 bytes); add a reviewed data mapping'
    checking = {name: ({'name': name}, f'src/{name}.c', 'include/h.h', None, {'path': name})
                for name in ('jumps', 'other', 'differs')}
    rejected = ['jumps', 'other', 'differs']
    skipped = [{'function': 'jumps', 'reason': unverified},
               {'function': 'other', 'reason': unverified.replace('8000F000', '8000F100')},
               {'function': 'differs', 'reason': 'f: not identical yet'}]
    files, accepted, rollbacks = set(), [], {}
    repository_sync._retry_with_proven_mappings(tmp_path, manifest, rejected, checking, skipped, files, accepted,
                                                rollbacks, lambda line: None)
    assert accepted == ['jumps'] and rejected == ['other', 'differs']
    assert {'src/jumps.c', 'include/h.h'} == files and 'jumps' in rollbacks
    assert [entry['function'] for entry in skipped] == ['other', 'differs']
    # Only the proven mapping is left in the build; nothing was tried for a plain difference.
    assert json.loads(manifest.read_text())['data_mappings'] == [{'rom_start': 0x2000, 'rom_end': 0x2010, 'vram': 0x8000F000}]
    assert 'differs' not in {name for name, _ in seen}


class _Store:
    def __init__(self, rows):
        self.rows = rows

    def all(self, *args):
        return self.rows


class _Net:
    def __init__(self, rows):
        self.store = _Store(rows)

    def project_row(self, slug):
        return {'id': 1}

    def project_store(self, slug):
        return self.store


def test_matches_with_no_function_in_the_build_are_counted(tmp_path):
    (tmp_path / 'build.json').write_text(json.dumps({'functions': [{'vram': 0x80001000, 'rom': 0x1000}]}))
    net = _Net([{'vram': 0x80001000, 'rom_offset': 0x1000}, {'vram': 0x80001100, 'rom_offset': 0x1100},
                {'vram': 0x80001000, 'rom_offset': None}])
    assert rebuildable_repository.boundaries_behind(net, 'game', tmp_path) == 1


def test_the_sync_exports_again_first_and_retries_a_failure_only_after_new_matches(tmp_path, monkeypatch):

    from decompnet.app.engine import RomNetwork
    repository = tmp_path / 'repository'
    (repository / 'progress').mkdir(parents=True)
    for name in ('build.json', 'build.py', 'progress/decompdecomp.json'):
        (repository / name).write_text('{}')
    net = RomNetwork(tmp_path / 'app.db', tmp_path)
    cfg = {'kind': 'rom', 'platform': 'n64', 'rom': {'sha1': 'homemade'}, 'auto_commit_matches': True,
           'auto_commit_folder': str(repository)}
    with net.store.tx() as db:
        db.execute('INSERT INTO projects(slug,name,root,config) VALUES(?,?,?,?)',
                   ('game', 'Homemade game', str(tmp_path / 'game'), json.dumps(cfg)))
    calls = []
    monkeypatch.setattr(rebuildable_repository, 'boundaries_behind', lambda *a: 3)

    def reexport(*args):
        calls.append('export')
        raise NetworkError('hand-written C for a moved function')

    monkeypatch.setattr(rebuildable_repository, 'reexport', reexport)
    monkeypatch.setattr(repository_sync, 'run', lambda *a, **k: calls.append('sync') or
                        {'accepted': [], 'skipped': [], 'committed': None})
    auto_repository_sync.sync_now(net, 'game', log=lambda line: None)
    assert calls == ['export', 'sync']
    auto_repository_sync.sync_now(net, 'game', log=lambda line: None)
    assert calls == ['export', 'sync', 'sync']  # (no new matches: the export isn't tried again)
