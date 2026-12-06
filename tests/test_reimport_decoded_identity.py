"""Reimport can pair unchanged moved code across verified analysis images."""

import hashlib
import json

import pytest

from decompnet.app.engine import RomNetwork
from decompnet.consoles import Console
from decompnet.network import NetworkError
from decompnet.rom import Picked, split


@pytest.mark.parametrize('case', ['valid', 'different_cartridge', 'original_changed', 'old_analysis_changed', 'body_changed',
                                  'old_target_changed', 'ambiguous', 'changed_during_reimport'])
def test_reimport_rejudges_moved_code_only_with_verified_identical_bytes(tmp_path, monkeypatch, case):
    root = tmp_path / 'game'
    root.mkdir()
    original = bytes.fromhex('00000000 24020001 24030003 00000000')
    digest = hashlib.sha1(original).hexdigest()
    (root / 'rom.z64').write_bytes(original if case != 'original_changed' else original[:-1] + b'\x02')
    old_analysis = root / 'old-analysis.z64'
    old_analysis.write_bytes(original if case != 'old_analysis_changed' else original[:-1] + b'\x01')
    cfg = {'kind': 'rom', 'platform': 'n64', 'big_endian': True,
           'rom': {'file': old_analysis.name, 'program': 'rom.z64', 'sha1': digest, 'analysis_sha1': digest},
           'segments': [], 'compiler': {'toolchain': 'ido-7.1', 'flags': ['-O2']}}
    source = 'int old_entry(void) { return 1; }'
    net = RomNetwork(tmp_path / 'app.db', tmp_path)
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,root,arch,config) VALUES(?,?,?,?,?)',
                         ('game', 'Game', str(root), 'mips', json.dumps(cfg))).lastrowid
        target = original[4:12] if case != 'old_target_changed' else original[4:8] + bytes(4)
        fid = db.execute('INSERT INTO functions(project_id,name,size,n_insns,target,relocs,status,matched_source,vram,rom_offset) '
                         'VALUES(?,?,?,?,?,?,?,?,?,?)',
                         (pid, 'old_entry', 8, 2, target, '[]', 'matched', source, 0x80401000, 4)).lastrowid

    class TestConsole(Console):
        id = 'n64'
        name = 'Nintendo 64'
        arch = 'mips'

        def read_game(self, file, name):
            data = original if case != 'different_cartridge' else original[:-1] + b'\x02'
            return Picked('n64', data, 'rom.z64', {'title': 'Game', 'size': len(data), 'game_code': 'DEMO',
                          'region': 'Test', 'compiler_guess': 'IDO', 'sha1': hashlib.sha1(data).hexdigest()}, True)

        def debug_info(self, program, known):
            return None

        def default_compiler(self, info, guess):
            return 'ido-7.1'

        def default_flags(self, toolchain, gp):
            return []

        def after_import(self, net, slug, chosen, log):
            pass

    console = TestConsole()
    monkeypatch.setattr('decompnet.app.engine.importing.consoles.identify', lambda _: console)
    net.console = lambda _: console

    def replacement(work, *args, **kwargs):
        derived = bytearray(original)
        derived[-1] = 1
        if case == 'body_changed':
            derived[11] ^= 1
        (work / 'analysis.z64').write_bytes(derived)
        line = split.AsmLine(4, 0x80402000, 0x24020001, 'addiu', 'v0, zero, 1')
        last = split.AsmLine(8, 0x80402004, int.from_bytes(derived[8:12], 'big'), 'addiu', 'v1, zero, 3')
        fn = split.RomFunction('new_entry', 0x80402000, 4, 'overlay', [line, last], work / 'f.s')
        functions = [fn]
        if case == 'ambiguous':
            functions.append(split.RomFunction('duplicate', 0x80403000, 4, 'other', [line, last], work / 'g.s'))
        return split.SplitResult(functions, [], [split.Segment('overlay', 4, 12, 0x80402000)], {}, None, '', '',
                                 image='analysis.z64')

    monkeypatch.setattr(split, 'split_rom', replacement)
    judged = []
    net.attempt = lambda agent, name, code, slug: judged.append((name, code)) or {'matched': False}
    if case == 'changed_during_reimport':
        checks = iter([original, None])
        monkeypatch.setattr('decompnet.app.engine.importing._verified_original_analysis', lambda *args: next(checks))
        with pytest.raises(NetworkError, match='changed during reimport'):
            net.reimport_rom('game', root / 'rom.z64', confirmed=True, log=lambda _: None)
        assert root.is_dir()
        assert net.store.one('SELECT matched_source FROM functions WHERE id=?', fid)['matched_source'] == source
        return
    net.reimport_rom('game', root / 'rom.z64', confirmed=True, log=lambda _: None)
    row = net.store.one('SELECT name,vram,best_source,status FROM functions WHERE id=?', fid)
    if case == 'valid':
        assert (row['name'], row['vram'], row['best_source'], row['status']) == ('old_entry', 0x80402000, source, 'open')
        assert judged == [('old_entry', source)]
    else:
        assert not judged
        assert row is None or row['name'] != 'old_entry'
        assert source in net.store.one('SELECT text FROM notes WHERE project_id=? AND text LIKE ?',
                                      pid, '%before reimport:%')['text']
