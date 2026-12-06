import random
import struct

from decompnet.consoles.n64 import paged_rnc_code as paged


def program(number, base=0x800a0000):
    rng = random.Random(38)
    raw = bytearray(8192)
    raw[0] = number
    offsets = sorted(rng.sample(range(16, 3000, 16), 24))
    for at in offsets:
        struct.pack_into('>IIII', raw, at, 0x27bdffe0, 0x03e00008, 0, 0)
    for i, at in enumerate(offsets):
        struct.pack_into('>I', raw, 4096+4*i, 0x0c000000 | ((base+at) >> 2 & 0x03ffffff))
    return bytes(raw)


def test_linked_base_requires_many_distinct_unambiguous_self_calls():
    raw = program(7)
    assert paged.linked_base(raw) == 0x800a0000
    damaged = bytearray(raw)
    damaged[1] = 1
    assert paged.linked_base(bytes(damaged)) is None
    damaged = bytearray(raw)
    damaged[4096+4*7:4096+4*24] = bytes(4*17)
    assert paged.linked_base(bytes(damaged)) is None


def test_discovery_requires_consecutive_banks_at_same_linked_slot(monkeypatch):
    from decompassets import rnc

    image = bytearray(0x1800)
    for at in (0, 0x800, 0x1000):
        struct.pack_into('>4sIIH', image, at, b'RNC\x81', 8192, 256, 4)
    programs = {0: program(7), 0x800: program(8), 0x1000: program(9)}
    monkeypatch.setattr(rnc, 'chunked', lambda _image, at, *, chunk_bytes:
                        dict(offset=at, end=at+0x100) if chunk_bytes == 2048 else None)
    monkeypatch.setattr(rnc, 'unpack_chunked', lambda _image, block, **_kwargs: programs[block['offset']])
    found = paged.discover(bytes(image))
    assert [[row[2] for row in group] for group in found] == [[7, 8, 9]]
    programs[0x800] = program(11)
    assert paged.discover(bytes(image)) == []
    programs[0x800] = program(8, base=0x800c0000)
    assert paged.discover(bytes(image)) == []


def test_plan_keeps_banks_separate_and_rejects_resident_overlap(monkeypatch):
    from decompnet.consoles.n64 import code

    banks = [(0x100+i*0x200, 0x180+i*0x200, 7+i, 0x800a0000, program(7+i)) for i in range(3)]
    def fake_find(_image, _taken, _ends, *, source_ranges, **_kwargs):
        start, _ = source_ranges[0]
        return [(start+16, start+80, 0x800a0010)]
    monkeypatch.setattr(code, 'find_segments', fake_find)
    data, ranges, _ = paged.plan(bytes(128), [banks], [], [])
    assert len(ranges) == 3
    assert len({row[3] for row in ranges}) == 1
    assert all(row[2] == 0x800a0010 for row in ranges)
    assert len({row[0] for row in ranges}) == 3
    assert all(data[lo:lo+4] == program(7)[16:20] for lo, _, _, _ in ranges)
    assert paged.plan(bytes(128), [banks], [(0, 32, 0x800a0010)], []) is None
    assert paged.plan(bytes(128), [banks], [], [], reserved=[(0, 0x8009fff0, 0x800a0010)]) is None


def test_verifies_complete_paged_extension_and_legacy_image(monkeypatch):
    from decompnet.consoles.n64 import code

    original = bytes(64)
    classic = [(8, b'original code')]
    prefix = bytearray(original)
    prefix.extend(bytes(-len(prefix)%16+0x2000))
    prefix.extend(classic[0][1])
    prefix.extend(bytes(-len(prefix)%16))
    banks = [(0x100+i*0x200, 0x180+i*0x200, 7+i, 0x800a0000, program(7+i)) for i in range(3)]
    monkeypatch.setattr(code, 'unpack_code', lambda _original: classic)
    monkeypatch.setattr(paged, 'discover', lambda _original, **_kwargs: [banks])
    image, _ = paged.expanded(bytes(prefix), [banks])
    assert code.verify_unpacked_analysis(original, bytes(prefix))
    assert code.verify_unpacked_analysis(original, image)
    assert len(paged.verified_pages(original, image, classic)) == 3
    damaged = bytearray(image)
    damaged[-16] ^= 1
    assert not code.verify_unpacked_analysis(original, bytes(damaged))
    assert paged.verified_pages(original, bytes(damaged), classic) is None
    assert paged.verified_pages(original, bytes(prefix), classic) == []


def test_export_manifest_requires_original_and_all_paged_banks(tmp_path):
    import hashlib
    import json

    import pytest

    original = b'cartridge'
    (tmp_path/paged.MANIFEST).write_text(json.dumps(dict(image='analysis.rnc-banks.z64',
        original_sha1=hashlib.sha1(original).hexdigest())))
    paged.require_manifest(tmp_path, 'analysis.rnc-banks.z64', original, [(0, b'bank')])
    paged.require_manifest(tmp_path, 'unrelated.z64', original, [])
    with pytest.raises(ValueError, match='original cartridge'):
        paged.require_manifest(tmp_path, 'analysis.rnc-banks.z64', original+b'changed', [(0, b'bank')])
    with pytest.raises(ValueError, match='original cartridge'):
        paged.require_manifest(tmp_path, 'analysis.rnc-banks.z64', original, [])
    (tmp_path/paged.MANIFEST).write_text('{')
    with pytest.raises(ValueError, match='metadata'):
        paged.require_manifest(tmp_path, 'analysis.rnc-banks.z64', original, [])
    (tmp_path/paged.MANIFEST).unlink()
    with pytest.raises(ValueError, match='no verified cartridge banks'):
        paged.require_manifest(tmp_path, 'analysis.rnc-banks.z64', original, [])
    paged.require_manifest(tmp_path, 'analysis.rnc-banks.z64', original, [(0, b'bank')])
    paged.require_manifest(tmp_path, 'analysis.paged.z64', original, [])


def test_plan_rejects_distinct_partially_overlapping_slots(monkeypatch):
    from decompnet.consoles.n64 import code

    one = [(0x100+i*0x200, 0x180+i*0x200, 7+i, 0x800a0000, program(7+i)) for i in range(3)]
    two = [(0x1000+i*0x200, 0x1080+i*0x200, 20+i, 0x800a1000, program(20+i, 0x800a1000))
           for i in range(3)]
    monkeypatch.setattr(code, 'find_segments', lambda *_args, **_kwargs: [])
    assert paged.plan(bytes(128), [one, two], [], []) is None


def test_scoped_bank_parent_keeps_gaps_and_trailing_data_mapped(tmp_path):
    import yaml

    path = tmp_path/'config.yaml'
    cfg = dict(segments=[dict(name='resident', type='code', start=0, vram=0x80001000,
                              subsegments=[[0, 'c', 'resident']]), [96, 'bin', 'original_data'], [128]])
    locations = [(0x2100, 0x2300, 0x800a0000, 'overlays'),
                 (0x4400, 0x4600, 0x800a0000, 'overlays')]
    ranges = [(0x2110, 0x2180, 0x800a0010, 'overlays'),
              (0x2180, 0x21c0, 0x800a0080, 'overlays'),
              (0x2200, 0x2240, 0x800a0100, 'overlays'),
              (0x4410, 0x4480, 0x800a0010, 'overlays')]
    paged.add_banks(path, cfg, ranges, locations, 0x4600)
    assert [96, 'bin', 'original_data'] in cfg['segments']
    result = yaml.safe_load(path.read_text())
    banks = [item for item in result['segments'] if isinstance(item, dict)
             and item.get('exclusive_ram_id') == 'overlays']
    assert len(banks) == 2
    assert [item[:2] for item in banks[0]['subsegments']] == [
        [0x2100, 'bin'], [0x2110, 'c'], [0x2180, 'c'], [0x21c0, 'bin'],
        [0x2200, 'c'], [0x2240, 'bin']]
    assert all(bank['vram'] == 0x800a0000 for bank in banks)
    assert [item['start'] for item in result['segments'] if isinstance(item, dict) and item['type'] == 'bin'] == [128, 0x2300]


def test_owned_image_paged_banks_when_available():
    import os
    from pathlib import Path

    import pytest

    path = os.environ.get('DECOMP_TEST_PAGED_RNC_ROM')
    if not path:
        pytest.skip('Set DECOMP_TEST_PAGED_RNC_ROM to check an owned image.')
    groups = paged.discover(Path(path).read_bytes())
    assert groups and all(len(group) >= 3 for group in groups)
    for group in groups:
        assert len({entry[3] for entry in group}) == 1
        assert all(paged.linked_base(entry[4]) == entry[3] for entry in group)
        assert all(b[2] == a[2]+1 for a, b in zip(group, group[1:]))
