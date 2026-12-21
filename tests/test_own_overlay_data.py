"""A function's own overlay is read up to where the game's table says it ends, whatever other overlays share its RAM."""

import hashlib
import json
import struct
import subprocess
from pathlib import Path

import pytest
import yaml

from decompnet import consoles, toolchains
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError
from decompnet.rom import Picked, match, split
from decompnet.rom.split import AsmLine, RomFunction
from decompnet.rom.symbols import Symbol, SymbolTable
from decompnet.rom.verifier_link import PackReader
from tests.test_n64_overlay_records import OFFSETS, bank, table

BASE = 0x80100000
PICK = 0x700              # the function judged, in the first overlay's code
DATA, WORD = 0xA40, 0x12345678
END = 0x1000              # both overlays: 0x900 bytes of code in the first, all of it code in the second
AT = BASE + DATA


@pytest.fixture
def project(tmp_path):
    image = bytearray(0x6000)
    bank(image, 0x2000, BASE, OFFSETS[:7], range(1, 7))
    bank(image, 0x3000, BASE, [o+0x10 for o in OFFSETS], range(2, 6))
    table(image, [(0x2000, 0x3000, BASE), (0x3000, 0x4000, BASE)])
    code = struct.pack('>4I', 0x3C010000 | (AT + 0x8000) >> 16, 0x8C220000 | AT & 0xFFFF, 0x03E00008, 0)
    image[0x2000+PICK:0x2000+PICK+16] = code
    struct.pack_into('>I', image, 0x2000+DATA, WORD)
    struct.pack_into('>I', image, 0x3000+DATA, 0xBADBAD00)     # the other overlay's bytes at that address
    code_segment = lambda name, start, vram, **kw: dict(name=name, type='code', start=start, vram=vram,  # noqa: E731
                                                        subsegments=[[start, 'c', name]], **kw)
    config = {'segments': [
        code_segment('main', 0x1000, 0x80000400), {'type': 'bin', 'start': 0x1400},
        code_segment('one', 0x2000, BASE, exclusive_ram_id='slot_one'), {'type': 'bin', 'start': 0x2900},
        code_segment('two', 0x3000, BASE, exclusive_ram_id='slot_two'), {'type': 'bin', 'start': 0x4000},
        # a piece the split put at another address than the table does, and one the table doesn't name
        code_segment('three', 0x5000, BASE, exclusive_ram_id='slot_three'), [len(image)]]}

    class Engine:
        _roms: dict = {}

        def cfg(self, proj):
            return self.config

        def _rom(self, proj):
            return RomNetwork._rom(self, proj)

        def reader(self, proj, function=None):
            return RomNetwork.reader(self, proj, function)

    def build(rows=config['segments']):
        (tmp_path / 'rom.z64').write_bytes(image)
        (tmp_path / 'game.yaml').write_text(yaml.safe_dump({'segments': rows}))
        engine = Engine()
        engine._roms = {}
        engine.config = {'platform': 'n64', 'rom': {'file': 'rom.z64', 'sha1': None},
                         'segments': [vars(s) for s in split.segments_from_config_data({'segments': rows})]}
        return engine, {'id': 1, 'root': str(tmp_path), 'config': '{}'}

    return image, config, build


def test_a_functions_own_data_wins_over_another_overlay_up_to_its_end(project):
    image, config, build = project
    engine, proj = build()
    own = {'rom_offset': 0x2000+PICK}
    read = engine.reader(proj, own)
    assert read(AT, 4) == WORD.to_bytes(4, 'big')
    assert read(BASE+END-4, 4) == bytes(image[0x2FFC:0x3000])
    # the second overlay's functions read their own, as before
    assert engine.reader(proj, {'rom_offset': 0x3010})(AT, 4) == bytes.fromhex('badbad00')
    # past the end the table gives, nothing of the caller's is there
    assert read(BASE+END-2, 4) is None and read(BASE+END, 4) is None
    # a caller the table doesn't name, and no caller at all: as before
    assert engine.reader(proj, {'rom_offset': 0x5000})(BASE+0x10, 4) == bytes(image[0x5010:0x5014])
    assert PackReader(engine, proj, {'rom_offset': 0x5000}).slot_images() == []
    assert engine.reader(proj)(AT, 4) == bytes.fromhex('badbad00')
    # the Rust judge and the Deep Permuter are told the same
    assert PackReader(engine, proj, own).slot_images() == [(0x2000, BASE, BASE+END)]
    assert PackReader(engine, proj, {'rom_offset': 0x1000}).slot_images() == []


def test_an_address_two_other_overlays_cover_is_still_refused_past_the_end(project):
    image, config, build = project
    rows = [dict(s) if isinstance(s, dict) else s for s in config['segments']]
    rows[4]['vram'], rows[6]['vram'] = BASE+0x1000, BASE+0x1800     # two and three now both cover BASE+0x1800
    engine, proj = build(rows)
    read = engine.reader(proj, {'rom_offset': 0x2000+PICK})
    assert read(AT, 4) == WORD.to_bytes(4, 'big')
    with pytest.raises(NetworkError, match='multiple ROM overlays'):
        read(BASE+0x1900, 4)


def test_a_segment_at_another_address_than_the_tables_gets_nothing(project):
    image, config, build = project
    rows = [dict(s) if isinstance(s, dict) else s for s in config['segments']]
    rows[2]['vram'] = BASE+0x40000
    engine, proj = build(rows)
    assert PackReader(engine, proj, {'rom_offset': 0x2000+PICK}).slot_images() == []


@pytest.fixture(params=['python', 'rust'])
def judge(request, monkeypatch):
    if request.param == 'python':
        yield
        return
    from decompnet.app import mcp_gateway
    from decompnet.rom.desktop_judge import RustJudge

    if not (program := mcp_gateway.built()):
        pytest.skip("the gateway isn't built (cargo build --release in gateway/)")
    monkeypatch.setenv('DECOMP_MCP_GATEWAY', str(program))
    rust = RustJudge()

    def linked(*args):
        result = rust.link(*args)
        assert result is not None, 'the Rust linker declined the object'
        return result
    token = match.rom_linker.set(linked)
    try:
        yield
    finally:
        match.rom_linker.reset(token)
        rust.close()


@pytest.mark.skipif(toolchains.installed('gcc-2.7.2-kmc') is None, reason='needs gcc-2.7.2-kmc to assemble the candidate')
@pytest.mark.parametrize('word,exact', [(WORD, True), (WORD ^ 1, False), (0xBADBAD00, False)])
def test_both_judges_check_a_record_the_c_defines_there(project, judge, tmp_path, word, exact):
    """Refused before, whatever the C said; now a right value matches, and a wrong one or the other overlay's fails."""
    image, _, build = project
    engine, proj = build()
    source, obj = tmp_path / 'pick.s', tmp_path / 'pick.o'
    source.write_text(f'''
    .set noreorder
    .set noat
    .text
    .globl pick
pick:
    lui $at, %hi(record)
    lw  $v0, %lo(record)($at)
    jr  $ra
    nop
    .data
record:
    .word {word:#x}
''')
    subprocess.run([str(toolchains.require('gcc-2.7.2-kmc') / 'as'), '-mips3', '-G0', '-EB', '-o', str(obj), str(source)],
                   check=True, capture_output=True)
    symbols = SymbolTable([Symbol('pick', BASE+PICK, 16, 'func'), Symbol('D_80100A40', AT, 4, 'data')])
    names = (('lui', '$at, %hi(D_80100A40)'), ('lw', '$v0, %lo(D_80100A40)($at)'), ('jr', '$ra'), ('nop', ''))
    words = struct.unpack_from('>4I', image, 0x2000+PICK)
    fn = RomFunction('pick', BASE+PICK, 0x2000+PICK, 'one',
                     [AsmLine(0x2000+PICK+4*i, BASE+PICK+4*i, words[i], *names[i]) for i in range(4)], Path('pick.s'))
    target = match.target_from_split(fn, symbols.resolve)
    result = match.link(obj.read_bytes(), 'pick', target, symbols,
                        PackReader(engine, proj, {'name': 'pick', 'rom_offset': 0x2000+PICK}))
    assert result.exact is exact, result.problems
    if not exact:
        assert any('differs from the ROM' in problem for problem in result.problems), result.problems


@pytest.fixture
def reimported(project, tmp_path, monkeypatch):
    """(engine, a second engine on the same database, reimport): the split first puts the overlay elsewhere."""
    image, config, _ = project
    root = tmp_path / 'game'
    root.mkdir()
    old = [dict(s) if isinstance(s, dict) else s for s in config['segments']]
    old[2]['vram'] = BASE+0x40000
    rows = {'old': old, 'new': config['segments']}

    def written(folder, which):
        (folder / 'rom.z64').write_bytes(image)
        (folder / 'game.yaml').write_text(yaml.safe_dump({'segments': rows[which]}))
        return split.segments_from_config_data({'segments': rows[which]})

    segments = [vars(s) for s in written(root, 'old')]
    cfg = {'kind': 'rom', 'platform': 'n64', 'big_endian': True, 'segments': segments,
           'rom': {'file': 'rom.z64', 'sha1': 'game', 'analysis_sha1': hashlib.sha1(image).hexdigest()},
           'compiler': {'toolchain': 'ido-7.1', 'flags': ['-O2']}}
    net = RomNetwork(tmp_path / 'app.db', tmp_path)
    with net.store.tx() as db:
        pid = db.execute('INSERT INTO projects(slug,name,root,arch,config) VALUES(?,?,?,?,?)',
                         ('game', 'Game', str(root), 'mips', json.dumps(cfg))).lastrowid
        db.execute('INSERT INTO functions(project_id,name,size,n_insns,target,relocs,status,vram,rom_offset) '
                   'VALUES(?,?,?,?,?,?,?,?,?)', (pid, 'pick', 16, 4, bytes(image[0x2000+PICK:0x2010+PICK]), '[]', 'open',
                                                 BASE+0x40000+PICK, 0x2000+PICK))
    real = consoles.get('n64')

    class Console(type(real)):
        def read_game(self, file, name):
            return Picked('n64', bytes(image), 'rom.z64', {'title': 'Game', 'size': len(image), 'game_code': 'DEMO',
                          'region': 'Test', 'compiler_guess': 'IDO', 'sha1': 'game'}, True)

        def debug_info(self, program, known):
            return None

        def after_import(self, net, slug, chosen, log):
            pass

    console = Console.__new__(Console)
    console.__dict__.update(real.__dict__)
    monkeypatch.setattr('decompnet.app.engine.importing.consoles.identify', lambda _: console)
    net.console = lambda _: console
    words = struct.unpack_from('>4I', image, 0x2000+PICK)
    lines = [AsmLine(0x2000+PICK+4*i, BASE+PICK+4*i, words[i], ('lui', 'lw', 'jr', 'nop')[i], '') for i in range(4)]

    def split_rom(work, *args, **kwargs):
        return split.SplitResult([RomFunction('pick', BASE+PICK, 0x2000+PICK, 'one', lines, root / 'f.s')], [],
                                 written(Path(work), 'new'), {}, Path(work) / 'game.yaml', '', '',
                                 image='rom.z64')
    monkeypatch.setattr(split, 'split_rom', split_rom)
    other = RomNetwork(tmp_path / 'app.db', tmp_path)
    return net, other, lambda: net.reimport_rom('game', root / 'rom.z64', confirmed=True, log=lambda _: None)


def test_a_reimport_reaches_the_judge_without_a_restart(reimported):
    """The app that reimports, and a worker with an engine of its own (Autopilot, the permuter), both of which have
    judged with the old split, read the function's data by the new one."""
    net, other, reimport = reimported
    own = {'rom_offset': 0x2000+PICK}
    before = net._project('game')
    for engine in (net, other):
        with pytest.raises(NetworkError, match='multiple ROM overlays'):
            engine.reader(engine._project('game'), own)(BASE+END-4, 4)
        assert PackReader(engine, engine._project('game'), own).slot_images() == []
    reimport()
    for engine in (net, other):
        proj = engine._project('game')
        assert engine.reader(proj, own)(AT, 4) == WORD.to_bytes(4, 'big')
        assert PackReader(engine, proj, own).slot_images() == [(0x2000, BASE, BASE+END)]
        # a compile that started before the reimport finishes with the row it has, and leaves nothing of it behind
        engine.reader(before, own)
        assert [s.vram for s in engine._rom(proj)[1] if s.name == 'one'] == [BASE]
        assert engine.reader(proj, own)(AT, 4) == WORD.to_bytes(4, 'big')


def test_a_dropped_entrys_reused_id_never_vouches_for_the_old_banks(project):
    """Python gives a freed entry's id to the next one, so an entry's id can't say that a cache is current."""
    _, config, build = project
    rows = [dict(s) if isinstance(s, dict) else s for s in config['segments']]
    rows[2]['vram'] = BASE+0x40000
    engine, proj = build(rows)
    own = {'rom_offset': 0x2000+PICK}
    assert PackReader(engine, proj, own).slot_images() == []
    fresh, _ = build()
    engine._roms.clear()
    engine.config = fresh.config
    assert PackReader(engine, proj, own).slot_images() == [(0x2000, BASE, BASE+END)]
