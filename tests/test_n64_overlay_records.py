"""A game's own overlay table places its banks once the overlays' calls agree with it; without a table, a bank's own
calls and stored callbacks do."""

import struct

import pytest
import yaml

from decompnet.consoles.n64 import inferred_overlays, overlay_records

FRAME = (0x27BDFFE0, 0xAFBF0014, 0, 0, 0x8FBF0014, 0x03E00008, 0x27BD0020, 0)
RESIDENT = [(0x1000, 0x1400, 0x80000400)]


def jal(target):
    return 0x0C000000 | (target >> 2) & 0x3FFFFFF


def bank(image, at, vram, offsets, called, pointed=()):
    """Closed framed functions at `offsets`, one of which calls and points at others (their numbers)."""
    for offset in offsets:
        struct.pack_into('>8I', image, at+offset, *FRAME)
    words = [0x27BDFFE0, 0xAFBF0014]
    for n in called:
        words += [jal(vram+offsets[n]), 0]
    for n in pointed:
        target = vram+offsets[n]
        words += [0x3C040000 | (target + 0x8000 >> 16) & 0xFFFF, 0x24840000 | target & 0xFFFF]
    words += [0x8FBF0014, 0x03E00008, 0x27BD0020]
    struct.pack_into(f'>{len(words)}I', image, at+0x800, *words)


OFFSETS = [n * 0x10 for n in (0, 6, 15, 29, 46, 66, 89, 115)]  # (no two distances alike: one mapping fits)


def table(image, records, at=0x1100):
    """The records with other words between them, at no fixed distance."""
    for index, (start, end, vram) in enumerate(records):
        struct.pack_into('>5I', image, at, start, end, vram, vram+end-start, vram+end-start+0x100)
        struct.pack_into('>2I', image, at+20, 0x490CA0, 7)
        at += 28 + 12*index


def game():
    image = bytearray(0x6000)
    records = [(0x2000, 0x3000, 0x80100000), (0x3000, 0x4000, 0x80100000), (0x4000, 0x4800, 0x80102000)]
    bank(image, 0x2000, 0x80100000, OFFSETS, range(1, 7))
    bank(image, 0x3000, 0x80100000, [o+0x10 for o in OFFSETS], range(2, 6))
    table(image, records)
    return image, records


def test_a_table_is_read_across_irregular_gaps_and_moves_ranges_cut_at_its_overlays():
    image, records = game()
    rows = overlay_records.read(bytes(image), RESIDENT)
    assert [(r.start, r.end, r.vram) for r in rows] == records
    assert rows[0].vram_end == 0x80101000 and rows[0].bss_end == 0x80101100
    found = [(0x2100, 0x3800, 0x80400000), (0x5000, 0x5800, 0x80300000)]
    assert overlay_records.rebase(found, rows) == (
        [(0x2100, 0x3000, 0x80100100), (0x3000, 0x3800, 0x80100000), found[1]], {0x2100, 0x3000})
    assert overlay_records.rebase(found, []) == (found, set())


def test_an_import_places_overlays_where_the_table_says(tmp_path, monkeypatch):
    from decompnet.consoles.n64 import code

    image, _ = game()
    (tmp_path / 'rom.z64').write_bytes(image)
    config = tmp_path / 'game.yaml'
    config.write_text(yaml.safe_dump({'options': {'target_path': 'rom.z64'}, 'segments': [
        dict(name='main', type='code', start=0x1000, vram=0x80000400, subsegments=[[0x1000, 'c', 'main']]),
        dict(type='bin', start=0x1400), [len(image)]]}))
    wrong = [(0x2000, 0x3000, 0x80300000), (0x3000, 0x4000, 0x80100000)]
    monkeypatch.setattr(code, 'find_segments', lambda *a, **k: list(wrong))
    monkeypatch.setattr(code, '_with_runtime_code', lambda *a: (a[4], {}))
    logs = []
    code.add_segments(config, tmp_path, 'rom.z64', logs.append)
    banks = {s['start']: s for s in yaml.safe_load(config.read_text())['segments']
             if isinstance(s, dict) and s.get('type') == 'code' and s['start'] >= 0x2000}
    assert {at: s['vram'] for at, s in banks.items()} == {0x2000: 0x80100000, 0x3000: 0x80100000}
    assert banks[0x2000]['exclusive_ram_id'] == banks[0x3000]['exclusive_ram_id']
    assert any('table of 3 overlays' in line and '1 of them at another address' in line for line in logs)


def test_a_table_the_calls_do_not_support_is_not_believed():
    image, records = game()
    # one overlay's calls miss its functions at the recorded address
    struct.pack_into('>3I', image, 0x1100, 0x2000, 0x3000, 0x80100010)
    struct.pack_into('>2I', image, 0x110C, 0x80101010, 0x80101100)
    assert overlay_records.shaped(bytes(image), RESIDENT)[0] and not overlay_records.read(bytes(image), RESIDENT)
    # the shape alone, with nothing calling, says nothing
    empty = bytearray(0x6000)
    table(empty, records)
    assert len(overlay_records.shaped(bytes(empty), RESIDENT)[0]) == 3
    assert overlay_records.read(bytes(empty), RESIDENT) == []


@pytest.mark.parametrize('extra', [(0x2800, 0x3400, 0x80200000), (0x1200, 0x1300, 0x80200000),
                                   (0x5000, 0x5800, 0x80000600)])
def test_records_that_overlap_each_other_or_resident_code_are_not_a_table(extra):
    image, records = game()
    table(image, [*records, extra])
    assert overlay_records.shaped(bytes(image), RESIDENT) == ([], [])


def test_a_record_without_ram_ends_joins_a_believed_table_only_by_its_own_calls():
    image, records = game()
    bank(image, 0x5000, 0x80140000, OFFSETS, (1, 2, 3))
    struct.pack_into('>5I', image, 0x1200, 0x5000, 0x6000, 0x80140000, 0, 0)   # a small overlay
    struct.pack_into('>5I', image, 0x1220, 0x4800, 0x4C00, 0x80140000, 0, 0)   # textures: no calls
    assert [(r.start, r.end, r.vram) for r in overlay_records.read(bytes(image), RESIDENT)] == [
        *records, (0x5000, 0x6000, 0x80140000)]
    struct.pack_into('>I', image, 0x1208, 0x80140010)                          # its calls land elsewhere
    assert len(overlay_records.read(bytes(image), RESIDENT)) == 3
    image[0x1100:0x1200] = bytes(0x100)                                        # and never a table by itself
    struct.pack_into('>I', image, 0x1208, 0x80140000)
    assert overlay_records.read(bytes(image), RESIDENT) == []


def test_a_range_the_table_places_is_not_moved_by_its_calls():
    image, base = bytearray(0x4000), 0x80100000
    bank(image, 0, base, OFFSETS, (1, 2, 3), (4, 5, 6))
    found = [(0, 0x1000, 0x80180000)]
    assert inferred_overlays.recover(bytes(image), found)[0] == [(0, 0x1000, base)]
    assert inferred_overlays.recover(bytes(image), found, changed={0}, fixed={0})[0] == found


def test_few_calls_and_stored_callbacks_correct_a_mapping_taken_from_a_called_bank():
    """An overlay calling another one loaded beside it was given that one's mapping: its functions then answer none
    of its own references, and 5 of them agree elsewhere."""
    image, base = bytearray(0x4000), 0x80100000
    bank(image, 0, base, OFFSETS, (1, 2), (3, 4, 5, 6))
    found = [(0, 0x1000, 0x80180000), (0x2000, 0x3000, 0x80100800)]
    result, scoped = inferred_overlays.recover(bytes(image), found)
    assert result == [(0, 0x1000, base), found[1]] and scoped == {0, 0x2000}
    # already right: nothing to do
    assert inferred_overlays.recover(bytes(image), result) == (result, set())
    # never over code that is always loaded
    assert inferred_overlays.recover(bytes(image), found, [(0x3000, 0x3800, base)])[0] == found


def _bank(called, pointed, **kw):
    image = bytearray(0x4000)
    bank(image, 0, 0x80100000, OFFSETS, called, pointed)
    return image


def test_weak_or_contradicted_evidence_keeps_the_present_mapping():
    found = [(0, 0x1000, 0x80180000)]

    def keep(image):
        return inferred_overlays.recover(bytes(image), found) == (found, set())

    assert keep(_bank((1, 2), (3, 4)))            # too few
    assert keep(_bank((), (1, 2, 3, 4, 5, 6)))    # callbacks alone, no call inside: they may be another bank's
    image = _bank((1, 2), (3, 4, 5, 6))           # calls that would fall inside it, on no function start
    struct.pack_into('>4I', image, 0x900, jal(0x80100024), 0, jal(0x80100064), 0)
    assert keep(image)
    image = _bank((1, 2), (3, 4, 5, 6))           # two addresses fit equally well
    struct.pack_into('>12I', image, 0x900, *(w for n in range(1, 7) for w in (jal(0x80140000+OFFSETS[n]), 0)))
    assert keep(image)


def test_a_present_mapping_with_support_of_its_own_is_kept():
    image = _bank((1, 2), (3, 4, 5, 6))
    struct.pack_into('>4I', image, 0x900, jal(0x80180000+OFFSETS[1]), 0, jal(0x80180000+OFFSETS[2]), 0)
    found = [(0, 0x1000, 0x80180000)]
    assert inferred_overlays.recover(bytes(image), found) == (found, set())


def test_a_move_splat_could_not_scope_is_left_out():
    """One refused scope would throw away every correction of the import, so that bank stays where it was."""
    image = _bank((1, 2), (3, 4, 5, 6))
    found, resident = [(0, 0x1000, 0x80180000)], [(0x3000, 0x3400, 0x800F0000), (0x3400, 0x3800, 0x80110000)]
    assert inferred_overlays.safe_scopes([(0, 0x1000, 0x80100000)], {0}, resident) is None
    assert inferred_overlays.recover(bytes(image), found, resident) == (found, set())



def test_a_recorded_overlay_is_scanned_for_the_functions_nothing_else_found():
    image, records = game()
    rows = overlay_records.read(bytes(image), RESIDENT)
    found = overlay_records.bodies(bytes(image), rows, [], [], lambda *_: None)
    assert found and all(any(row.start <= a < b <= row.end and v == row.vram + a - row.start for row in rows)
                         for a, b, v in found)
    assert overlay_records.bodies(bytes(image), rows, found, [], lambda *_: None) == []


def test_records_that_share_ram_share_a_scope():
    Record = overlay_records.Record
    rows = [Record(0x2000, 0x3000, 0x80100000, 0x80101000), Record(0x3000, 0x3800, 0x80100000, 0x80100800),
            Record(0x4000, 0x5000, 0x80200000, 0x80201000)]
    scopes = overlay_records.scopes(rows, [])
    assert scopes == {(0x2000, 0x3000, 0x80100000): 'table_slot_80100000',
                      (0x3000, 0x3800, 0x80100000): 'table_slot_80100000'}
