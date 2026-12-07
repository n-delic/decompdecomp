"""Synthetic loader and directory; no cartridge data."""
import struct

import pytest

from decompnet.consoles.n64 import scene_directory


def _word(op, rs=0, rt=0, imm=0):
    return op << 26 | rs << 21 | rt << 16 | imm & 0xffff


def _fixture():
    image = bytearray(0x3000)
    # Index times nine words, then load five fields from an indexed table.
    code = [0x000410c0, 0x00441021, 0x00021080]
    for reg, field in ((6, 0), (3, 4), (16, 28), (17, 32)):
        code += [_word(15, rt=reg, imm=0x8000), reg << 21 | 2 << 16 | reg << 11 | 0x21,
                 _word(35, rs=reg, rt=reg, imm=0x800+field)]
    code.append(6 << 21 | 4 << 11 | 0x21)  # copy start into a0
    code += [_word(15, rt=5, imm=0x8000), 5 << 21 | 2 << 16 | 5 << 11 | 0x21,
             _word(35, rs=5, rt=5, imm=0x808), 0x0c000440, 3 << 21 | 6 << 16 | 6 << 11 | 0x23]
    for i, word in enumerate(code):
        struct.pack_into('>I', image, 0x1000+i*4, word)
    for i in range(4):
        start = 0x2000+i*0x100
        base = 0x80100000
        struct.pack_into('>9I', image, 0x1400+i*36, start, start+0x100, base, base, base+0x80,
                         base+0x80, base+0x100, base+0x100, base+0x140)
        struct.pack_into('>I', image, start+0x20, 0x03e00008)
    struct.pack_into('>I', image, 0x1400+4*36, 0x44200000)
    return bytes(image), [(0x1000, 0x1100, 0x80000400)]


def test_loader_validates_code_data_and_bss_for_each_bank():
    image, taken = _fixture()
    banks = scene_directory.read(image, taken)
    assert [(b.start, b.end, b.vram, b.text_end, b.ram_end) for b in banks] == [
        (0x2000+i*0x100, 0x2100+i*0x100, 0x80100000, 0x2080+i*0x100, 0x80100140)
        for i in range(4)]


@pytest.mark.parametrize('offset,value', [
    (0x1000, 0),  # wrong index calculation
    (0x1048, 0),  # missing base load
    (0x1050, 0),  # missing length subtraction
    (0x1400+4*36, 0),  # truncated directory
    (0x1400+36+4, 0x2050),  # bank bounds invalid
    (0x1400+2*36+16, 0x80100090),  # code and data disagree
    (0x1400+3*36, 0x2100),  # overlapping source banks
    (0x2020, 0),  # one bank has no return instruction
])
def test_loader_or_directory_damage_rejects_the_entire_table(offset, value):
    image, taken = _fixture()
    broken = bytearray(image)
    struct.pack_into('>I', broken, offset, value)
    assert not scene_directory.read(bytes(broken), taken)


def _config(path, size=0x3000):
    import yaml

    path.write_text(yaml.safe_dump({'segments': [
        dict(name='main', type='code', start=0x1000, vram=0x80000400, subsegments=[[0x1000, 'c', 'main']]),
        dict(type='bin', start=0x1100), [size],
    ]}, sort_keys=False))


def test_directory_mapping_keeps_text_data_bss_and_separate_shared_slots(tmp_path):
    from dataclasses import replace

    import yaml

    image, taken = _fixture()
    banks = scene_directory.read(image, taken)
    banks[2:] = [replace(bank, vram=bank.vram+0x100000, ram_end=bank.ram_end+0x100000)
                 for bank in banks[2:]]
    config = tmp_path/'game.yaml'
    _config(config)
    assert scene_directory.add(config, image, [(0x2000, 0x2400, 0x80200000)], banks, lambda _: None)
    rows = yaml.safe_load(config.read_text())['segments']
    by_start = {r['start']: r for r in rows if isinstance(r, dict)}
    a, b, c, d = (by_start[0x2000+i*0x100] for i in range(4))
    assert [r['vram'] for r in (a, b, c, d)] == [0x80100000, 0x80100000, 0x80200000, 0x80200000]
    assert a['exclusive_ram_id'] == b['exclusive_ram_id']
    assert c['exclusive_ram_id'] == d['exclusive_ram_id'] != a['exclusive_ram_id']
    assert a['subsegments'][1][:2] == [0x2080, 'data'] and a['bss_size'] == 0x40


def test_directory_mapping_never_replaces_existing_or_overlapping_code(tmp_path):
    import yaml

    image, taken = _fixture()
    banks = scene_directory.read(image, taken)
    config = tmp_path/'game.yaml'
    _config(config)
    original = config.read_text()
    # A separate inferred code range occupying the shared slot is not safe to discard.
    assert not scene_directory.add(config, image, [(0x2500, 0x2540, 0x80100000)], banks, lambda _: None)
    assert config.read_text() == original
    cfg = yaml.safe_load(original)
    cfg['segments'].insert(2, dict(name='existing', type='code', start=0x2000, vram=0x80100000,
                                   subsegments=[[0x2000, 'c', 'existing']]))
    config.write_text(yaml.safe_dump(cfg, sort_keys=False))
    original = config.read_text()
    assert not scene_directory.add(config, image, [], banks, lambda _: None)
    assert config.read_text() == original


def test_mapping_rejects_partially_overlapping_scope_chains(tmp_path):
    from dataclasses import replace

    image, taken = _fixture()
    banks = scene_directory.read(image, taken)
    banks[1] = replace(banks[1], vram=0x80100100, ram_end=0x80100240)
    banks[2] = replace(banks[2], vram=0x80100200, ram_end=0x80100340)
    config = tmp_path/'game.yaml'
    _config(config)
    original = config.read_text()
    assert not scene_directory.add(config, image, [], banks, lambda _: None)
    assert config.read_text() == original


def test_empty_directory_row_is_skipped_without_truncating_following_banks():
    image, taken = _fixture()
    changed = bytearray(image)
    # Insert an empty row between two nonempty records, preserving the terminator.
    end = 0x1400+4*36
    changed[0x1400+3*36:end+40] = changed[0x1400+2*36:end+4]
    base = 0x80100000
    struct.pack_into('>9I', changed, 0x1400+2*36, 0x2200, 0x2200, *([base]*7))
    assert len(scene_directory.read(bytes(changed), taken)) == 4


def test_import_pipeline_uses_directory_before_runtime_heuristics(tmp_path, monkeypatch):
    import yaml

    from decompnet.consoles.n64 import code

    image, _ = _fixture()
    (tmp_path/'rom.z64').write_bytes(image)
    config = tmp_path/'game.yaml'
    _config(config)
    monkeypatch.setattr(code, 'find_segments', lambda *args, **kwargs: [])
    monkeypatch.setattr(code, '_with_runtime_code', lambda *args, **kwargs: pytest.fail('loader mapping was missed'))
    assert code.add_segments(config, tmp_path, 'rom.z64', lambda *_: None) == 'rom.z64'
    segments = yaml.safe_load(config.read_text())['segments']
    assert len([s for s in segments if isinstance(s, dict) and str(s.get('name', '')).startswith('scene_bank_')]) == 4


def test_directory_search_honors_cancellation():
    image, taken = _fixture()
    def stop():
        raise InterruptedError('cancelled')
    with pytest.raises(InterruptedError, match='cancelled'):
        scene_directory.read(image, taken, check=stop)
