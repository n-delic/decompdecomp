"""An indexed transfer must prove its complete source, size and destination."""
import struct

import pytest

from decompnet.consoles.n64.indexed_dma_directory import Bank, read


def fixture():
    image = bytearray(0x5000)
    resident = [(0, 0x1000, 0x80000400)]
    table, control, destination = 0x80000c00, 0x80000800, 0x80110100
    transfer = 0x80000700
    call = 0x0c000000 | ((transfer >> 2) & 0x03ffffff)
    words = [0x308fffff, 0x3c198000, 0x27390c00, 0x000fc100, 0x03191021, 0x8c470000,
             0x27bdffe0, 0xafbf0014, 0x10e0001e, 0xafa40020, 0x8c480004, 0x3c098011,
             0x3c038000, 0x35290000, 0x24630800, 0x01073023, 0xac690000, 0x00c95021,
             0x3c018000, 0xac2a0804, 0x8c650000, 0x00e02025, call, 0xafa20018,
             0x8fa20018, 0x3c0c8011, 0x8c440008, 0x8c4b000c, 0x3c038000, 0x358c0100,
             0x24630800, 0x01643023, 0xac6c0000, 0x00cc6821, 0x3c018000, 0xac2d0804,
             0x8c650000, call, 0, 0x8fbf0014, 0x27bd0020, 0x03e00008, 0]
    assert table == resident[0][2]+0x800 and control+4 == 0x80000804
    struct.pack_into('>43I', image, 0x100, *words)
    struct.pack_into('>I', image, 0x300, 0x27bdffe0)
    banks = []
    for index in range(4):
        start = 0x2000 + index*0x400
        header, end = start-0x20, start+0x200
        struct.pack_into('>4I', image, 0x800+16*index, header, start, start, end)
        struct.pack_into('>2I', image, header, destination+0x10, destination+0x20)
        struct.pack_into('>2I', image, start+0x40, 0x03e00008, 0)
        banks.append(Bank(header, start, end, destination))
    return image, resident, banks


def test_complete_loader_proves_each_bank_mapping():
    image, resident, banks = fixture()
    assert read(image, resident) == banks


@pytest.mark.parametrize('index,word', [
    (5, 0x8c460000),       # header source does not come from the record
    (8, 0x10e00001),       # empty records must skip both transfers
    (15, 0x01072823),      # first transfer size is not in a2
    (24, 0x8fa2001c),      # the selected record is not restored
    (23, 0xafa20040),      # the saved record must fit in the loader's frame
    (31, 0x01642823),      # bank transfer size is not in a2
    (37, 0x0c000200),      # the second call targets another routine
    (42, 0x24020001),      # do not infer a loader with an unknown epilogue
])
def test_incomplete_loader_never_declares_a_bank(index, word):
    image, resident, _ = fixture()
    struct.pack_into('>I', image, 0x100+4*index, word)
    assert read(image, resident) == []


def test_unmapped_or_ambiguous_table_and_unframed_transfer_are_rejected():
    image, resident, _ = fixture()
    assert read(image, [(0, 0x700, 0x80000400)]) == []
    assert read(image, resident+[(0x1000, 0x2000, 0x80000400)]) == []
    struct.pack_into('>I', image, 0x300, 0)
    assert read(image, resident) == []


def test_directory_in_resident_data_is_mapped_but_loader_stays_in_text():
    image, mapped, banks = fixture()
    text = [(0, 0x700, 0x80000400)]  # the directory begins later in this segment
    assert read(image, text) == []
    assert read(image, text, mapped=mapped) == banks
    assert read(image, text, mapped=mapped + [(0x1000, 0x2000, 0x80000400)]) == []
    assert read(image, [(0, 0x200, 0x80000400)], mapped=mapped) == []  # transfer callee is not text
    # All four records are in the ROM, but the fourth is outside this mapping.
    assert read(image, text, mapped=[(0, 0x830, 0x80000400)]) == []
    # A second mapping beginning at the fourth record makes that record ambiguous.
    assert read(image, text, mapped=mapped + [(0x1830, 0x1900, 0x80000c30)]) == []
    # A table mapping must not make a loader in data executable.
    assert read(image, [(0x400, 0x700, 0x80000800)], mapped=mapped) == []


def test_a_bad_header_cannot_supply_the_required_record_set():
    image, resident, banks = fixture()
    struct.pack_into('>I', image, banks[0].header, 0x80000000)
    assert read(image, resident) == []


def test_matching_spill_slots_must_fit_in_the_loader_frame():
    image, resident, _ = fixture()
    struct.pack_into('>I', image, 0x100+4*23, 0xafa20040)
    struct.pack_into('>I', image, 0x100+4*24, 0x8fa20040)
    assert read(image, resident) == []


def test_spilling_the_record_over_the_return_address_is_not_a_loader():
    image, resident, _ = fixture()
    struct.pack_into('>I', image, 0x100+4*23, 0xafa20014)
    struct.pack_into('>I', image, 0x100+4*24, 0x8fa20014)
    assert read(image, resident) == []


def test_loader_mapping_still_needs_internal_code_corroboration():
    from decompnet.consoles.n64 import inferred_overlays

    image, resident, banks = fixture()
    bank = banks[0]
    for offset in (0x40, 0x80, 0xc0):
        struct.pack_into('>5I', image, bank.start+offset, 0x27bdffe8, 0xafbf0014,
                         0x8fbf0014, 0x03e00008, 0x27bd0018)
    for index, offset in enumerate((0x40, 0x80, 0xc0)):
        target = bank.vram+offset
        struct.pack_into('>I', image, bank.start+0x180+4*index,
                         0x0c000000 | ((target >> 2) & 0x03ffffff))
    old = (bank.start, bank.end, 0x80090000)
    ranges = [(b.start, b.end, b.vram) for b in read(image, resident)]
    assert inferred_overlays.runtime_mappings(image, [old], ranges, resident) == (
        [(bank.start, bank.end, bank.vram)], {bank.start})
    image[bank.start+0x180:bank.start+0x18c] = bytes(12)
    ranges = [(b.start, b.end, b.vram) for b in read(image, resident)]
    assert inferred_overlays.runtime_mappings(image, [old], ranges, resident) == ([old], set())


def test_complete_bank_callees_can_corroborate_a_call_free_fragment():
    from decompnet.consoles.n64 import inferred_overlays

    image, resident, banks = fixture()
    bank = banks[0]
    for index, offset in enumerate((0x40, 0x80, 0xc0)):
        struct.pack_into('>5I', image, bank.start+offset, 0x27bdffe8, 0xafbf0014,
                         0x8fbf0014, 0x03e00008, 0x27bd0018)
        struct.pack_into('>I', image, bank.start+4*index,
                         0x0c000000 | (((bank.vram+offset) >> 2) & 0x03ffffff))
    ranges = [(b.start, b.end, b.vram) for b in read(image, resident)]
    old_base = 0x80090000
    fragment = (bank.start+0x100, bank.end, old_base+0x100)
    expected = (fragment[0], fragment[1], bank.vram+0x100)
    assert inferred_overlays.runtime_mappings(image, [fragment], ranges, resident) == ([fragment], set())
    assert inferred_overlays.runtime_mappings(image, [fragment], ranges, resident, declared=ranges) == (
        [expected], {fragment[0]})
    competing = ranges + [(bank.start, bank.end, 0x80120000)]
    assert inferred_overlays.runtime_mappings(image, [fragment], competing, resident, declared=ranges) == (
        [fragment], set())
    # Two closed callees alone cannot carry the placement into this fragment.
    third = image[bank.start+0xc0:bank.start+0xd4]
    image[bank.start+0xc0:bank.start+0xd4] = bytes(20)
    assert inferred_overlays.runtime_mappings(image, [fragment], ranges, resident, declared=ranges) == (
        [fragment], set())
    image[bank.start+0xc0:bank.start+0xd4] = third
    # A closed entry also called at the old placement leaves the ambiguity unresolved.
    struct.pack_into('>I', image, bank.start+0x10,
                     0x0c000000 | (((old_base+0x40) >> 2) & 0x03ffffff))
    assert inferred_overlays.runtime_mappings(image, [fragment], ranges, resident, declared=ranges) == (
        [fragment], set())


def test_pointer_header_is_data_only_with_a_corroborated_bank_and_no_entry_references():
    from decompnet.consoles.n64.indexed_dma_directory import data_headers

    image, resident, banks = fixture()
    bank = banks[0]
    for index, offset in enumerate((0x40, 0x80, 0xc0)):
        struct.pack_into('>5I', image, bank.start+offset, 0x27bdffe8, 0xafbf0014,
                         0x8fbf0014, 0x03e00008, 0x27bd0018)
        struct.pack_into('>I', image, bank.start+4*index,
                         0x0c000000 | (((bank.vram+offset) >> 2) & 0x03ffffff))
    header = (bank.header, bank.start, 0x80090000)
    found = [header, (bank.start, bank.end, bank.vram)]
    assert data_headers(image, [bank], found, resident) == [header]
    original = bytes(image[bank.header:bank.start])
    struct.pack_into('>I', image, bank.header, 0x80000000)
    assert data_headers(image, [bank], found, resident) == []
    image[bank.header:bank.start] = original
    assert data_headers(image, [bank], [header, (bank.start, bank.end, 0x80120000)], resident) == []
    assert data_headers(image, [bank], found, resident + [header]) == []
    # A direct call to the proposed header keeps it under review.
    struct.pack_into('>I', image, 0x500, 0x0c000000 | ((header[2] >> 2) & 0x03ffffff))
    assert data_headers(image, [bank], found, resident) == []
    # The same is true of an address constructed as a possible indirect entry.
    struct.pack_into('>3I', image, 0x500, 0x3c088009, 0, 0x25080000)
    assert data_headers(image, [bank], found, resident) == []
    struct.pack_into('>15I', image, 0x500, 0x3c088009, *([0] * 12), 0x01004825, 0x25290000)
    assert data_headers(image, [bank], found, resident) == []
    # An unclassified ROM region can carry an indirect entry pointer too.
    struct.pack_into('>15I', image, 0x500, *([0] * 15))
    struct.pack_into('>I', image, 0x4500, header[2])
    assert data_headers(image, [bank], found, resident) == []


def test_header_entries_recover_only_closed_functions_in_unambiguous_gaps():
    from decompnet.consoles.n64.indexed_dma_directory import entry_bodies

    image, resident, banks = fixture()
    bank = banks[0]
    body = (0x27bdffe8, 0xafbf0014, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    for index, offset in enumerate((0x40, 0x80, 0xc0)):
        struct.pack_into('>5I', image, bank.start+offset, *body)
        struct.pack_into('>I', image, bank.start+4*index,
                         0x0c000000 | (((bank.vram+offset) >> 2) & 0x03ffffff))
    struct.pack_into('>2I', image, bank.header, bank.vram+0x140, bank.vram+0x180)
    struct.pack_into('>5I', image, bank.start+0x140, *body)
    # The frame may follow a scheduled global load at the entry.
    struct.pack_into('>7I', image, bank.start+0x180, 0x3c0e8000, 0x91ce0040, *body)
    assert bank in read(image, resident)
    found = [(bank.start, bank.start+0x100, bank.vram)]
    expected = [(bank.start+0x140, bank.start+0x154, bank.vram+0x140),
                (bank.start+0x180, bank.start+0x19c, bank.vram+0x180)]
    assert entry_bodies(image, [bank], found, resident) == expected
    assert entry_bodies(image, [bank], found+[(bank.start+0x100, bank.start+0x120, 0x80090000)], resident) == []
    assert entry_bodies(image, [bank], found+[(bank.start+0x140, bank.start+0x154, bank.vram+0x140)], resident) == expected[1:]
    # A pointer to an unclosed frame remains unclassified.
    struct.pack_into('>I', image, bank.start+0x194, 0)
    assert entry_bodies(image, [bank], found, resident) == expected[:1]
