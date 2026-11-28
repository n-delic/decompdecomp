"""Named records bound shared-slot overlays without inventing code in their gaps."""

import struct

import pytest

from decompnet.consoles.n64 import named_map_overlays


def fixture():
    image = bytearray(0x5000)
    base = 0x80001000
    for index in range(8):
        string = 0x300+index*8
        image[string:string+7] = f'abc_{index:02d}\0'.encode()
        start = 0x1000+index*0x400
        struct.pack_into('>8I', image, 0x40+index*32, base+string, 0x80240080,
                         start, start+0x400, 0x80240000, 0, 0, 0)
    struct.pack_into('>4I', image, 0x180, 8, base+0x40, 0, 0)
    struct.pack_into('>10I', image, 0x1a0, 0x3c088000, 0x01094021, 0x8d021184, 0x00439021,
                     0x8e440008, 0x10800003, 0, 0x8e45000c, 0x0c000100, 0x8e460010)
    return image, [(0, 0x400, base)]


def test_reads_distinct_named_shared_slot_banks():
    image, resident = fixture()
    rows = named_map_overlays.read(image, resident)
    assert len(rows) == 8
    assert (rows[0].start, rows[0].end, rows[0].vram) == (0x1000, 0x1400, 0x80240000)
    assert named_map_overlays.exclude([(0xf00, 0x1800, 0x80000000)], rows) == [(0xf00, 0x1000, 0x80000000)]


@pytest.mark.parametrize('field,value', [(0, 0x70000000), (1, 0x80100000), (2, 0x1001),
                                         (3, 0x90000000), (4, 0x90000000), (6, 0x80100000)])
def test_rejects_broken_record_groups(field, value):
    image, resident = fixture()
    struct.pack_into('>I', image, 0x40+4*field, value)
    assert named_map_overlays.read(image, resident) == []


def test_rejects_unrelated_directory_or_transfer():
    image, resident = fixture()
    struct.pack_into('>I', image, 0x184, 0x80001200)
    assert named_map_overlays.read(image, resident) == []
    image, resident = fixture()
    struct.pack_into('>I', image, 0x1c4, 0x8e470010)
    assert named_map_overlays.read(image, resident) == []
    image, resident = fixture()
    struct.pack_into('>I', image, 0x1b4, 0x24120000)  # overwrite the selected record pointer
    assert named_map_overlays.read(image, resident) == []


def test_preserves_related_outside_bank_scopes_and_rejects_missing_segment():
    config = {'segments': [
        {'type': 'code', 'start': 0x100, 'name': 'one', 'vram': 0x80300000},
        {'type': 'code', 'start': 0x200, 'name': 'two', 'vram': 0x80300010},
    ]}
    ranges = [(0x100, 0x140, 0x80300000), (0x200, 0x240, 0x80300010)]
    assert named_map_overlays.preserve_scopes(config, ranges, {0x100, 0x200, 0x300})
    assert config['segments'][0]['exclusive_ram_id'] == config['segments'][1]['exclusive_ram_id']
    assert not named_map_overlays.preserve_scopes({'segments': []}, ranges, {0x100, 0x200})


def test_only_local_code_pointers_seed_recovery(monkeypatch):
    from decompnet.consoles.n64 import loader_code
    from decompnet.consoles.n64.raw_slots import Slot

    image = bytearray(0x100)
    struct.pack_into('>I', image, 0x20, 0x80240040)
    struct.pack_into('>I', image, 0x24, 0x80240050)
    struct.pack_into('>I', image, 0x28, 0x80240070)
    struct.pack_into('>I', image, 0x40, 0x27bdffe0)
    struct.pack_into('>2I', image, 0x50, 0x03e00008, 0)
    struct.pack_into('>9I', image, 0x70, 0x3c038007, 0x8c637410, 0x3c014334, 0x44816000,
                     0x27bdffe8, 0xafbf0014, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    seen = []

    def complete(image, segments, banks, resident, log, *, table_ranges, entries):
        assert resident == ()  # unscoped calls cannot name a particular bank
        seen.extend(entries)
        return []

    monkeypatch.setattr(loader_code, 'complete', complete)
    named_map_overlays.recover(image, [Slot(0, len(image), 0x80240000)], lambda *_: None)
    assert set(seen) == {0x80240000, 0x80240040, 0x80240050, 0x80240070}


def test_jump_table_cases_are_not_independent_pointer_entries(monkeypatch):
    from decompnet.consoles.n64 import loader_code
    from decompnet.consoles.n64.raw_slots import Slot

    image = bytearray(0x200)
    words = [0x2c820002, 0x1040000b, 0, 0x00041080, 0x3c018024, 0x00220821,
             0x8c220120, 0x00400008, 0, 0x03e00008, 0, 0x03e00008, 0, 0x03e00008, 0]
    struct.pack_into('>15I', image, 0x20, *words)
    struct.pack_into('>I', image, 0x100, 0x80240020)
    struct.pack_into('>2I', image, 0x120, 0x80240044, 0x8024004c)
    seen = []

    def complete(image, segments, banks, resident, log, *, table_ranges, entries):
        seen.extend(entries)
        return []

    monkeypatch.setattr(loader_code, 'complete', complete)
    named_map_overlays.recover(image, [Slot(0, len(image), 0x80240000)], lambda *_: None)
    assert 0x80240020 in seen
    assert 0x80240044 not in seen and 0x8024004c not in seen


def test_adjacent_closed_leaf_is_recovered_without_swallowing_an_interior_entry(monkeypatch):
    from decompnet.consoles.n64 import loader_code
    from decompnet.consoles.n64.raw_slots import Slot

    image = bytearray(0x80)
    struct.pack_into('>7I', image, 0, 0x24020001, 0x03e00008, 0,
                     0x24820001, 0x24420001, 0x03e00008, 0)

    def complete(image, segments, banks, resident, log, *, table_ranges, entries):
        return [(0, 12, 0x80240000)]

    monkeypatch.setattr(loader_code, 'complete', complete)
    slot = Slot(0, len(image), 0x80240000)
    found = named_map_overlays.recover(image, [slot], lambda *_: None)
    assert found == [(0, 28, 0x80240000)]
    # An independently referenced interior entry makes ownership ambiguous.
    struct.pack_into('>I', image, 0x40, 0x80240010)
    struct.pack_into('>I', image, 0x10, 0x27bdfff8)
    found = named_map_overlays.recover(image, [slot], lambda *_: None)
    assert found == [(0, 12, 0x80240000)]
