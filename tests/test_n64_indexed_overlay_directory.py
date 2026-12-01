"""A repeated directory alone never proves bank placement or code."""
import struct
from copy import deepcopy

from decompnet.consoles.n64.indexed_overlay_directory import (
    Bank,
    closed_entries,
    observed_ranges,
    read,
    recover,
    segment,
    stage,
    stage_one,
)


def fixture():
    image = bytearray(0x1000)
    for i, value in enumerate((0x801a1010, 0x801a1020, 0x801a1030)):
        struct.pack_into('>I', image, 0x400+4*i, value)
    image[0x410:0x510] = bytes(range(256))
    for at in (0x100, 0x110, 0x120):
        struct.pack_into('>4I', image, at, 0x400, 0x410, 0x410, 0x510)
    return image


def test_requires_matching_runtime_bytes_and_repeated_records():
    image = fixture()
    observed = (0x410, 0x801a1000, bytes(image[0x410:0x450]))
    assert read(image, [observed]) == [Bank(0x400, 0x410, 0x510, 0x801a1000)]
    assert read(image, []) == []
    assert read(image, [(0x410, 0x801a1000, b'x'*64)]) == []
    assert read(image, [(0x410, 0x801a1000, bytes(image[0x410:0x44f]))]) == []
    image[0x120:0x130] = bytes(16)
    assert read(image, [observed]) == []


def test_ambiguous_mappings_and_overlapping_records_rejected():
    image = fixture()
    data = bytes(image[0x410:0x450])
    assert read(image, [(0x410, 0x801a1000, data), (0x410, 0x801a2000, data)]) == []
    for at in (0x180, 0x190, 0x1a0):
        struct.pack_into('>4I', image, at, 0x400, 0x410, 0x410, 0x500)
    assert read(image, [(0x410, 0x801a1000, data)]) == []


def test_snapshots_require_complete_match_and_unique_placement():
    image = fixture()
    ram = bytearray(0x1a1200)
    ram[0x1a1000:0x1a1100] = image[0x410:0x510]
    assert read(image, snapshots=[bytes(ram)]) == [Bank(0x400, 0x410, 0x510, 0x801a1000)]
    ram[0x1a1080] ^= 1
    assert read(image, snapshots=[bytes(ram)]) == []
    ram[0x1a1080] ^= 1
    ram[0x1a1100:0x1a1200] = image[0x410:0x510]
    assert read(image, snapshots=[bytes(ram)]) == []


def test_observed_directory_can_correct_an_existing_inferred_mapping():
    from decompnet.consoles.n64 import inferred_overlays

    image = fixture()
    base = 0x801a1000
    body = (0x27bdffe8, 0xafbf0014, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    for at in (0x450, 0x480, 0x4b0):
        struct.pack_into('>5I', image, at, *body)
    for index, at in enumerate((0x450, 0x480, 0x4b0)):
        struct.pack_into('>I', image, 0x4d0+4*index, 0x0c000000 | ((base+at-0x410) >> 2 & 0x3ffffff))
    ram = bytearray(0x1a1100)
    ram[0x1a1000:0x1a1100] = image[0x410:0x510]
    old = (0x420, 0x530, 0x80090010)
    ranges = observed_ranges(image, [bytes(ram)])
    mapped, changed = inferred_overlays.runtime_mappings(image, [old], ranges)
    assert mapped == [(0x420, 0x510, base+0x10), (0x510, 0x530, 0x80090100)]
    assert changed == {0x420}
    ram[0x1a1080] ^= 1
    assert observed_ranges(image, [bytes(ram)]) == []
    image[0x4d0:0x4dc] = bytes(12)
    ram[0x1a1000:0x1a1100] = image[0x410:0x510]
    ranges = observed_ranges(image, [bytes(ram)])
    assert inferred_overlays.runtime_mappings(image, [old], ranges) == ([old], set())


def test_closed_entries_and_called_recovery_exclude_incomplete_bodies():
    image = fixture()
    for i in range(3):
        struct.pack_into('>I', image, 0x400+4*i, 0x801a1000)
    caller = (0x27bdffe8, 0xafbf0014, 0x0c068408, 0, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    callee = (0x27bdffe8, 0xafbf0014, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    for at, words in ((0x410, caller), (0x430, callee)):
        for i, word in enumerate(words):
            struct.pack_into('>I', image, at+4*i, word)
    bank = Bank(0x400, 0x410, 0x510, 0x801a1000)
    assert closed_entries(image, bank) == [(0x410, 0x42c, 0x801a1000)]
    assert recover(image, bank, log=lambda _: None) == [
        (0x410, 0x42c, 0x801a1000), (0x430, 0x444, 0x801a1020)]
    struct.pack_into('>I', image, 0x440, 0)
    assert recover(image, bank, log=lambda _: None) == [(0x410, 0x42c, 0x801a1000)]
    struct.pack_into('>I', image, 0x400, 0x801a2000)
    assert closed_entries(image, bank) == []


def test_scoped_staging_preserves_unproved_bytes_and_existing_config():
    cfg = {'segments': [
        {'type': 'code', 'name': 'other', 'start': 0, 'vram': 0x801a1000,
         'subsegments': [[0, 'c', 'other']], 'exclusive_ram_id': 'overlays'},
        {'type': 'bin', 'start': 0x100}, [0x1000]]}
    original = deepcopy(cfg)
    bank = Bank(0x400, 0x410, 0x510, 0x801a1000)
    bodies = [(0x420, 0x440, 0x801a1010), (0x450, 0x470, 0x801a1040)]
    layout = segment(bank, bodies, 'slot', 'overlays')
    assert [(s[0], s[1]) for s in layout['subsegments']] == [
        (0x410, 'bin'), (0x420, 'c'), (0x440, 'bin'), (0x450, 'c'), (0x470, 'bin')]
    assert segment(bank, bodies+[(0x460, 0x480, 0x801a1050)], 'slot', 'overlays') is None
    result = stage_one(cfg, bank, bodies)
    assert cfg == original and result is not None
    assert result['segments'][2]['exclusive_ram_id'] == 'overlays'
    cfg['segments'][1]['type'] = 'code'
    assert stage_one(cfg, bank, bodies) is None


def test_stage_uses_captured_bank_and_preserves_other_bytes():
    image = fixture()
    for i in range(3):
        struct.pack_into('>I', image, 0x400+4*i, 0x801a1000)
    words = (0x27bdffe8, 0xafbf0014, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    for i, word in enumerate(words):
        struct.pack_into('>I', image, 0x410+4*i, word)
    ram = bytearray(0x1a1100)
    ram[0x1a1000:0x1a1100] = image[0x410:0x510]
    cfg = {'segments': [{'type': 'bin', 'start': 0}, [0x1000]]}
    original = deepcopy(cfg)
    staged, count, unverified = stage(cfg, image, [bytes(ram)], log=lambda _: None)
    assert count == 1 and unverified == 0 and cfg == original
    assert [(s[0], s[1]) for s in staged['segments'][1]['subsegments']] == [(0x410, 'c'), (0x424, 'bin')]
    ram[0x1a1080] ^= 1
    assert stage(cfg, image, [bytes(ram)], log=lambda _: None) == (cfg, 0, 0)


def test_stage_rejects_bss_and_global_envelope_collisions():
    bank = Bank(0x400, 0x410, 0x510, 0x801a1000)
    bodies = [(0x410, 0x424, 0x801a1000)]
    cfg = {'segments': [
        {'type': 'code', 'name': 'first', 'start': 0, 'vram': 0x801a0e00,
         'subsegments': [[0, 'c', 'first']], 'bss_size': 0x180},
        {'type': 'bin', 'start': 0x100}, [0x1000]]}
    assert stage_one(cfg, bank, bodies) is None
    cfg['segments'][0].pop('bss_size')
    cfg['segments'].insert(1, {'type': 'code', 'name': 'last', 'start': 0x80, 'vram': 0x801a1200,
                              'subsegments': [[0x80, 'c', 'last']]})
    assert stage_one(cfg, bank, bodies) is None


def test_stage_rejects_explicitly_placed_bss_collision():
    bank = Bank(0x400, 0x410, 0x510, 0x801a1000)
    bodies = [(0x410, 0x424, 0x801a1000)]
    cfg = {'segments': [
        {'type': 'code', 'name': 'parent', 'start': 0, 'vram': 0x80001000,
         'subsegments': [[0, 'c', 'parent'], {'type': 'bss', 'vram': 0x801a0f80}], 'bss_size': 0x100},
        {'type': 'bin', 'start': 0x100}, [0x1000]]}
    assert stage_one(cfg, bank, bodies) is None
    cfg['segments'][0]['subsegments'][1]['vram'] = 0x801a0d00
    assert stage_one(cfg, bank, bodies) is not None


def test_stage_does_not_treat_another_overlays_call_as_a_bank_entry():
    image = fixture()
    for i in range(3):
        struct.pack_into('>I', image, 0x400+4*i, 0x801a1000)
    words = (0x27bdffe8, 0xafbf0014, 0x24020000, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    for i, word in enumerate(words):
        struct.pack_into('>I', image, 0x410+4*i, word)
    # Another overlay uses the same virtual address for an unrelated entry.
    struct.pack_into('>2I', image, 0x600, 0x0c068404, 0)
    ram = bytearray(0x1a1100)
    ram[0x1a1000:0x1a1100] = image[0x410:0x510]
    cfg = {'segments': [
        {'type': 'bin', 'start': 0},
        {'type': 'code', 'start': 0x600, 'vram': 0x801b0000, 'name': 'other',
         'subsegments': [[0x600, 'c', 'other']], 'exclusive_ram_id': 'other_slot'},
        {'type': 'bin', 'start': 0x700}, [0x1000]]}
    observed = Bank(0x400, 0x410, 0x510, 0x801a1000)
    assert recover(image, observed, [(0x600, 0x700, 0x801b0000)], log=lambda _: None) == []
    result, count, unverified = stage(cfg, image, [bytes(ram)], log=lambda _: None)
    assert count == 1
    bank = next(s for s in result['segments'] if isinstance(s, dict) and s.get('name') == 'indexed_bank_00000410')
    assert [(s[0], s[1]) for s in bank['subsegments']] == [(0x410, 'c'), (0x428, 'bin')]


def test_stage_does_not_report_recovery_when_rom_parent_is_not_raw():
    image = fixture()
    for i in range(3):
        struct.pack_into('>I', image, 0x400+4*i, 0x801a1000)
    for i, word in enumerate((0x27bdffe8, 0xafbf0014, 0x8fbf0014, 0x03e00008, 0x27bd0018)):
        struct.pack_into('>I', image, 0x410+4*i, word)
    ram = bytearray(0x1a1100)
    ram[0x1a1000:0x1a1100] = image[0x410:0x510]
    cfg = {'segments': [{'type': 'code', 'name': 'existing', 'start': 0, 'vram': 0x80001000,
                         'subsegments': [[0, 'c', 'existing']]}, [0x1000]]}
    messages = []
    staged, count, unverified = stage(cfg, image, [bytes(ram)], log=messages.append)
    assert staged == cfg and count == 0 and unverified == 0 and messages == []


def test_stage_counts_unproved_header_entries():
    image = fixture()
    for i, address in enumerate((0x801a1000, 0x801a1020, 0x801a1020)):
        struct.pack_into('>I', image, 0x400+4*i, address)
    for i, word in enumerate((0x27bdffe8, 0xafbf0014, 0x8fbf0014, 0x03e00008, 0x27bd0018)):
        struct.pack_into('>I', image, 0x410+4*i, word)
    ram = bytearray(0x1a1100)
    ram[0x1a1000:0x1a1100] = image[0x410:0x510]
    cfg = {'segments': [{'type': 'bin', 'start': 0}, [0x1000]]}
    _, count, unverified = stage(cfg, image, [bytes(ram)], log=lambda _: None)
    assert (count, unverified) == (1, 1)


def test_coverage_note_preserves_prior_notes_without_duplicates(tmp_path):
    import json

    from decompnet.consoles.n64.indexed_overlay_directory import coverage_note

    path = tmp_path/'analysis-coverage.json'
    path.write_text(json.dumps(['existing review']))
    coverage_note(tmp_path, 2)
    coverage_note(tmp_path, 2)
    notes = json.loads(path.read_text())
    assert notes[0] == 'existing review' and len(notes) == 2
    assert '2 entry points' in notes[1] and 'remain raw' in notes[1]


def test_export_split_preserves_raw_gaps_in_observed_bank(tmp_path):
    import subprocess
    import sys

    import yaml

    from decompnet.rom.export import _export_segments

    bank = Bank(0x10, 0x20, 0x60, 0x80001000)
    bodies = [(0x20, 0x28, 0x80001000), (0x30, 0x38, 0x80001010)]
    observed = segment(bank, bodies, 'indexed_bank', 'observed')
    config = {'options': {'platform': 'n64', 'basename': 'demo', 'target_path': 'demo.z64',
                          'base_path': '.', 'compiler': 'IDO'},
              'segments': [{'type': 'bin', 'start': 0}, observed, [0x60]]}
    rows = [{'name': 'first', 'rom_offset': 0x20, 'vram': 0x80001000, 'size': 8, 'status': 'open'},
            {'name': 'second', 'rom_offset': 0x30, 'vram': 0x80001010, 'size': 8, 'status': 'open'}]
    image = bytearray(range(0x60))
    for off in (0x20, 0x30):
        struct.pack_into('>2I', image, off, 0x03e00008, 0)
    (tmp_path/'demo.z64').write_bytes(image)
    (tmp_path/'symbol_addrs.txt').write_text('')
    exported = _export_segments(config, rows)
    (tmp_path/'splat.yaml').write_text(yaml.safe_dump(exported, sort_keys=False))
    result = subprocess.run([sys.executable, '-m', 'splat', 'split', 'splat.yaml'], cwd=tmp_path,
                            capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (tmp_path/'assets/indexed_bank_raw_00000028.bin').read_bytes() == image[0x28:0x30]
    assert (tmp_path/'assets/indexed_bank_raw_00000038.bin').read_bytes() == image[0x38:0x60]


def test_coverage_note_zero_does_not_claim_missing_entries(tmp_path):
    import json

    from decompnet.consoles.n64.indexed_overlay_directory import coverage_note

    coverage_note(tmp_path, 0)
    note, = json.loads((tmp_path/'analysis-coverage.json').read_text())
    assert 'remain raw' in note and '0 entry' not in note
