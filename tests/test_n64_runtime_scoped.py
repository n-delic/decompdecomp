"""RAM evidence for called code hidden behind a different overlay mapping."""

import struct

from decompnet.consoles.n64.runtime_scoped import _return_call_site, called, located, observe
from decompnet.rom.split import Segment


def words(*items):
    return struct.pack(f'>{len(items)}I', *items)


def test_return_address_only_identifies_matching_direct_call():
    ram = bytearray(0x1000)
    ram[0x100:0x104] = words(0x0c000080)  # jal 0x80000200
    assert _return_call_site(ram, 0x80000108, 0x80000200) == 0x80000100
    assert _return_call_site(ram, 0x80000108, 0x80000204) is None
    assert _return_call_site(ram, 0x80000109, 0x80000200) is None
    ram[0x100:0x104] = words(0x08000080)  # j is not a call
    assert _return_call_site(ram, 0x80000108, 0x80000200) is None


def fixture():
    rom = bytearray(0x8000)
    source = words(0x27bdffe0, 0xafbf001c, 0x0c000800, 0, 0x8fbf001c, 0x03e00008, 0x27bd0020)
    target = words(0x24820001, 0x24420002, 0x03e00008, 0)
    rom[0x3000:0x3000+len(source)] = source
    rom[0x2000:0x2000+len(target)] = target
    ram = bytearray(0x4000)
    ram[0x3000:0x3000+len(source)] = source
    ram[0x2000:0x2000+len(target)] = target
    segments = [Segment('caller',0x3000,0x3040,0x80003000,'slot'),
                Segment('other',0x5000,0x5100,0x80002000,'slot')]
    functions = [(0x3000,0x3000+len(source),0x80003000)]
    return bytes(rom), segments, functions, bytes(ram)


def test_called_overlay_candidate_requires_caller_and_body_in_two_snapshots():
    rom, segments, functions, ram = fixture()
    assert called(rom, segments, functions, [ram, ram]) == [dict(
        rom_start=0x2000, rom_end=0x2010, vram=0x80002000, scope='slot', co_resident_snapshots=2)]
    assert called(rom, segments, functions, [ram]) == []
    changed = bytearray(ram)
    changed[0x3000] ^= 1
    assert called(rom, segments, functions, [ram, bytes(changed)]) == []
    segments[1].exclusive_ram_id = 'different'
    assert called(rom, segments, functions, [ram, ram]) == []


def test_resident_caller_locates_overlay_independently_of_caller_mapping():
    from decompnet.consoles.n64.runtime_scoped import resident_calls

    rom = bytearray(0x8000)
    caller = words(0x27bdffe0, 0xafbf001c, 0x0c000800, 0, 0x8fbf001c, 0x03e00008, 0x27bd0020)
    target = words(0x27bdffe0, 0xafbf001c, 0x24020001, 0x8fbf001c, 0x03e00008, 0x27bd0020)
    rom[0x1000:0x1000+len(caller)] = caller
    rom[0x4000:0x4000+len(target)] = target
    ram = bytearray(0x4000)
    ram[0x1000:0x1000+len(caller)] = caller
    ram[0x2000:0x2000+len(target)] = target
    segments = [Segment('resident', 0x1000, 0x1100, 0x80001000, ''),
                Segment('other_bank', 0x5000, 0x5100, 0x80002000, ''),
                Segment('known_bank', 0x4100, 0x4200, 0x80002100, 'slot')]
    functions = [(0x1000, 0x1000+len(caller), 0x80001000)]
    bank = (0x4000, 0x4200, 0x80002000)
    region = lambda *_: bank
    expected = [dict(body=(0x4000, 0x4000+len(target), 0x80002000), bank=bank, co_resident_snapshots=2)]
    assert resident_calls(bytes(rom), segments, functions, [bytes(ram), bytes(ram)], region=region) == expected
    assert not resident_calls(bytes(rom), segments, functions, [bytes(ram)], region=region)
    changed = bytearray(ram); changed[0x2008] ^= 1
    assert not resident_calls(bytes(rom), segments, functions, [bytes(ram), bytes(changed)], region=region)
    already_mapped = segments + [Segment('present', 0x4000, 0x4080, 0x80002000, 'slot')]
    assert not resident_calls(bytes(rom), already_mapped, functions, [bytes(ram), bytes(ram)], region=region)
    repeated = bytearray(rom); repeated[0x6000:0x6000+len(target)] = target
    assert not resident_calls(bytes(repeated), segments, functions, [bytes(ram), bytes(ram)], region=region)
    segments[-1].exclusive_ram_id = ''
    assert not resident_calls(bytes(rom), segments, functions, [bytes(ram), bytes(ram)], region=region)


def test_runtime_location_requires_unique_prefix_and_entire_closed_body():
    body = words(0x27bdffe0, *[0x24020000 + i for i in range(14)], 0x03e00008, 0)
    rom = bytearray(0x1000)
    rom[0x100:0x100+len(body)] = body
    ram = bytearray(0x1000)
    ram[0x200:0x200+len(body)] = body
    candidate = {'rom_offset': 0x100, 'vram': 0x80000100, 'extent_bytes': len(body)}
    assert located(bytes(rom), [candidate], [bytes(ram)]) == [dict(
        kind='runtime_location', rom_start=0x100, rom_end=0x100+len(body), vram=0x80000200, snapshots=1)]
    changed = bytearray(ram)
    changed[0x200+64] ^= 1
    assert located(bytes(rom), [candidate], [bytes(changed)]) == []
    repeated = bytearray(ram)
    repeated[0x400:0x400+len(body)] = body
    assert located(bytes(rom), [candidate], [bytes(repeated)]) == []
    rom[0x500:0x500+len(body)] = body
    assert located(bytes(rom), [candidate], [bytes(ram)]) == []


def test_recoverable_audit_body_needs_execution_direct_call_and_closed_extent():
    from decompnet.consoles.n64.runtime_scoped import executed_bodies

    body = words(0x27bdfff0, *[0x24020000 + i for i in range(13)], 0x03e00008, 0x27bd0010)
    image = bytes(0x1000) + body + bytes(0x100)
    location = {'vram': 0x80002000, 'executed': True, 'direct_call_site': 0x80003000,
                'execution_retrace': 100, 'snapshots': 1}
    candidate = {'rom_offset': 0x1000, 'extent_bytes': len(body), 'direct_flow_closed': True,
                 'runtime_locations': [location]}
    assert executed_bodies(image, [candidate]) == [(0x1000, 0x1040, 0x80002000)]
    assert not executed_bodies(image, [{**candidate, 'runtime_locations': [{**location, 'executed': False}]}])
    assert not executed_bodies(image, [{**candidate, 'runtime_locations': [{k: v for k, v in location.items()
                                                                           if k != 'direct_call_site'}]}])
    # Flow under an earlier guessed mapping is not a verdict on the captured address.
    assert executed_bodies(image, [{**candidate, 'vram': 0x80400000, 'direct_flow_closed': False}]) == [
        (0x1000, 0x1040, 0x80002000)]
    bad = image[:0x1000] + words(0x08004000) + image[0x1004:]
    assert not executed_bodies(bad, [{**candidate, 'direct_flow_closed': False}])
    assert not executed_bodies(image + body, [candidate])
    assert not executed_bodies(image, [{**candidate, 'runtime_locations': [location, {**location, 'vram': 0x80004000}]}])
    indirect = {k: v for k, v in location.items() if k != 'direct_call_site'}
    indirect['indirect_call_site'] = 0x80003000
    assert executed_bodies(image, [{**candidate, 'runtime_locations': [indirect]}]) == [(0x1000, 0x1040, 0x80002000)]


def test_executed_leaf_requires_call_evidence_and_a_complete_leaf_body():
    from decompnet.consoles.n64.runtime_scoped import executed_bodies

    body = words(*[0x24020001 + i for i in range(14)], 0x03e00008, 0)
    image = bytes(0x1000) + body + bytes(0x100)
    location = {'vram': 0x80002000, 'executed': True, 'direct_call_site': 0x80003000,
                'execution_retrace': 100}
    candidate = {'rom_offset': 0x1000, 'extent_bytes': len(body), 'direct_flow_closed': True,
                 'runtime_locations': [location]}
    assert executed_bodies(image, [candidate]) == [(0x1000, 0x1040, 0x80002000)]
    assert not executed_bodies(image, [{**candidate, 'runtime_locations': [{**location, 'executed': False}]}])
    assert not executed_bodies(image, [{**candidate, 'runtime_locations': [{k: v for k, v in location.items()
                                                                           if k != 'direct_call_site'}]}])
    assert not executed_bodies(image + body, [candidate])
    nonleaf = image[:0x1000] + words(0x0c000c00) + image[0x1004:]
    assert not executed_bodies(nonleaf, [candidate])


def test_executed_body_closes_at_the_captured_mapping_instead_of_the_guessed_one():
    from decompnet.arch.mips_gaps import extent
    from decompnet.consoles.n64.runtime_scoped import executed_bodies

    # The absolute jump is inside the actual bank but outside the earlier guessed bank.
    body = words(0x27bdfff0, 0x08000808, 0, *([0] * 5), *[0x24020001 + i for i in range(6)],
                 0x03e00008, 0x27bd0010)
    image = bytes(0x1000) + body + bytes(0x80)
    guessed = extent(image, 0x1000, 0x1040, 0x80400000, 'big', 'vr4300')
    observed = extent(image, 0x1000, 0x1040, 0x80002000, 'big', 'vr4300')
    assert not guessed['direct_flow_closed'] and observed['direct_flow_closed']
    candidate = {'rom_offset': 0x1000, 'vram': 0x80400000, 'extent_bytes': len(body),
                 'direct_flow_closed': False, 'runtime_locations': [{'vram': 0x80002000, 'executed': True,
                 'indirect_call_site': 0x80003000, 'execution_retrace': 100}]}
    assert executed_bodies(image, [candidate]) == [(0x1000, 0x1040, 0x80002000)]


def test_indirect_call_requires_jalr_register_and_unmodified_delay_slot():
    from decompnet.consoles.n64.runtime_scoped import _indirect_call_site

    ram = bytearray(0x1000)
    ram[0x300:0x308] = words(0x0040f809, 0)  # jalr $v0; nop
    regs = [0] * 32
    regs[2] = 0xffffffff80000200
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) == 0x80000300
    regs[2] = 0x80000204
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) is None
    regs[2] = 0x80000200
    ram[0x304:0x308] = words(0x24420004)
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) is None
    # Scheduled argument setup preserves the observed target register.
    ram[0x304:0x308] = words(0x02002021)  # addu $a0, $s0, $zero
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) == 0x80000300
    ram[0x304:0x308] = words(0x24640001)  # addiu $a0, $v1, 1
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) == 0x80000300
    ram[0x304:0x308] = words(0x02001021)  # addu $v0, $s0, $zero
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) is None
    ram[0x304:0x308] = words(0x261f0001)  # addiu $ra, $s0, 1
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) is None
    ram[0x304:0x308] = words(0x8e040000)  # lw $a0, 0($s0): may fault
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) is None
    ram[0x304:0x308] = words(0x08000000)  # control transfer
    assert _indirect_call_site(ram, 0x80000308, 0x80000200, regs) is None


def test_observed_execution_requires_breakpoint_capture_of_the_exact_body(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator

    body = words(0x27bdffe0, *[0x24020000 + i for i in range(14)], 0x03e00008, 0)
    rom = bytearray(0x1000)
    rom[0x100:0x100+len(body)] = body
    ram = bytearray(0x1000)
    ram[0x200:0x200+len(body)] = body
    (tmp_path / 'rom.z64').write_bytes(rom)
    candidate = {'rom_offset': 0x100, 'vram': 0x80000100, 'extent_bytes': len(body)}
    wrong = [False]
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)

    def run(source, vis, *, dumps=None, record=None, breaks=(), **kwargs):
        if dumps:
            path = next(iter(dumps.values()))
            path.write_bytes(ram)
            return SimpleNamespace(dumps={60: path}, timed_out=False)
        captured = bytearray(ram)
        if wrong[0]:
            captured[0x200+64] ^= 1
        (record[0] / f'{breaks[0]:08X}_0.rdram').write_bytes(captured)
        return SimpleNamespace(hits=[SimpleNamespace(pc=breaks[0], vi=58)], timed_out=False, vis=1800)

    monkeypatch.setattr(emulator, 'run', run)
    result = observe(tmp_path, {'rom': {'file': 'rom.z64'}}, bytes(rom), [], [], lambda *_: None,
                     candidates=[candidate])
    assert result[0]['executed'] and result[0]['execution_retrace'] == 58
    wrong[0] = True
    result = observe(tmp_path, {'rom': {'file': 'rom.z64'}}, bytes(rom), [], [], lambda *_: None,
                     candidates=[candidate])
    assert 'executed' not in result[0]


def test_observed_execution_reuses_checkpoint_after_stop(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator

    body = words(0x27bdffe0, *[0x24020000 + i for i in range(14)], 0x03e00008, 0)
    rom = bytearray(0x1000)
    rom[0x100:0x100+len(body)] = body
    ram = bytearray(0x1000)
    ram[0x200:0x200+len(body)] = body
    (tmp_path / 'rom.z64').write_bytes(rom)
    candidate = {'rom_offset':0x100, 'vram':0x80000100, 'extent_bytes':len(body)}
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)
    calls = []

    def run(source, vis, *, dumps=None, record=None, breaks=(), **kwargs):
        if dumps:
            path = next(iter(dumps.values()))
            path.write_bytes(ram)
            return SimpleNamespace(dumps={60:path}, timed_out=False)
        calls.append(breaks[0])
        (record[0] / f'{breaks[0]:08X}_0.rdram').write_bytes(ram)
        return SimpleNamespace(hits=[SimpleNamespace(pc=breaks[0],vi=58)], timed_out=False, vis=1800)

    saved = {}

    def checkpoint(item, save=False):
        if save:
            saved.update(executed=item['executed'], execution_retrace=item['execution_retrace'])
        else:
            return saved or None

    monkeypatch.setattr(emulator, 'run', run)
    args = (tmp_path, {'rom':{'file':'rom.z64'}}, bytes(rom), [], [], lambda *_: None)
    assert observe(*args, candidates=[candidate], checkpoint=checkpoint)[0]['executed']
    assert observe(*args, candidates=[candidate], checkpoint=checkpoint)[0]['execution_retrace'] == 58
    assert calls == [0x80000200]


def test_observed_entries_share_one_emulator_run_and_keep_individual_results(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator

    first = words(0x27bdffe0, *[0x24020000 + i for i in range(14)], 0x03e00008, 0)
    second = words(0x27bdffd0, *[0x24030000 + i for i in range(14)], 0x03e00008, 0)
    rom, ram = bytearray(0x1000), bytearray(0x1000)
    rom[0x100:0x100+len(first)], rom[0x300:0x300+len(second)] = first, second
    ram[0x500:0x500+len(first)], ram[0x700:0x700+len(second)] = first, second
    (tmp_path / 'rom.z64').write_bytes(rom)
    candidates = [{'rom_offset':0x100, 'vram':0x80000100, 'extent_bytes':len(first)},
                  {'rom_offset':0x300, 'vram':0x80000300, 'extent_bytes':len(second)}]
    calls = []
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)

    def run(source, vis, *, dumps=None, record=None, breaks=(), **kwargs):
        if dumps:
            path = next(iter(dumps.values()))
            path.write_bytes(ram)
            return SimpleNamespace(dumps={60:path}, timed_out=False)
        calls.append(breaks)
        (record[0] / f'{breaks[0]:08X}_0.rdram').write_bytes(ram)
        return SimpleNamespace(hits=[SimpleNamespace(pc=breaks[0],vi=58)], timed_out=False, vis=1800)

    saved = {}

    def checkpoint(item, save=False):
        key = item['rom_start']
        if save:
            saved[key] = item.get('executed', False)
        return None

    monkeypatch.setattr(emulator, 'run', run)
    result = observe(tmp_path, {'rom':{'file':'rom.z64'}}, bytes(rom), [], [], lambda *_: None,
                     candidates=candidates, checkpoint=checkpoint)
    assert calls == [[0x80000500, 0x80000700]]
    assert result[0]['executed'] and 'executed' not in result[1]
    assert saved == {0x100:True, 0x300:False}


def test_a_repeated_body_or_an_existing_rom_function_is_not_proposed():
    rom, segments, functions, ram = fixture()
    repeated = bytearray(rom)
    repeated[0x6000:0x6010] = repeated[0x2000:0x2010]
    assert called(bytes(repeated), segments, functions, [ram, ram]) == []
    assert called(rom, segments, functions+[(0x1ff0,0x2010,0x80001ff0)], [ram, ram]) == []


def test_conflicting_overlay_at_end_of_body_is_not_proposed():
    rom, segments, functions, ram = fixture()
    segments.append(Segment('conflict', 0x7000, 0x7004, 0x8000200c, 'different'))
    assert called(rom, segments, functions, [ram, ram]) == []


def test_closure_follows_calls_from_new_bodies_without_repeating_runs(monkeypatch):
    from decompnet.consoles.n64 import runtime_scoped

    first = dict(rom_start=0x2000, rom_end=0x2010, vram=0x80002000, scope='slot')
    second = dict(rom_start=0x2020, rom_end=0x2030, vram=0x80002020, scope='slot')

    def calls(rom, segments, functions, dumps, *, check):
        starts = {s.rom_start for s in segments}
        return [item for item in (first, second) if item['rom_start'] not in starts
                and (item is first or 0x2000 in starts)]

    monkeypatch.setattr(runtime_scoped, 'called', calls)
    assert runtime_scoped.closure(b'', [], [], [[b'ram']]) == [first, second]
    assert runtime_scoped.closure(b'', [], [], [[b'ram']], reserved=[(0x2000, 0x2010, 0)]) == []


def test_a_static_body_inherits_only_an_unambiguous_overlay_scope():
    from decompnet.consoles.n64.runtime_scoped import inherited_scope

    body = (0x2000, 0x2010, 0x80002000)
    segments = [Segment('first', 0x3000, 0x3040, 0x80003000, 'slot'),
                Segment('other', 0x5000, 0x5100, 0x80002000, 'slot')]
    assert inherited_scope(body, segments) == 'slot'
    segments[1].exclusive_ram_id = 'other'
    assert inherited_scope(body, segments) == ''


def test_runtime_bank_scope_requires_observation_and_a_gap_past_an_overlay():
    from decompnet.consoles.n64.runtime_scoped import separate_runtime_scope
    from decompnet.rom.split import Segment

    segments = [Segment('main', 0x100, 0x200, 0x80000000),
                Segment('overlay', 0x300, 0x380, 0x80000200, 'slot')]
    config = {'segments': [{'type': 'code', 'start': 0x100, 'vram': 0x80000000, 'bss_size': 0x40},
                           {'type': 'bin', 'start': 0x200}, [0x1000]]}
    body = (0x500, 0x510, 0x80000300)
    bank = [(0x500, 0x580, 0x80000300)]
    assert separate_runtime_scope(body, segments, bank, config) == 'runtime_bank_7FFFFE00'
    assert separate_runtime_scope(body, segments, [], config) == ''
    assert separate_runtime_scope((0x500, 0x510, 0x80000210), segments,
                                  [(0x500, 0x580, 0x80000210)], config) == ''
    assert separate_runtime_scope((0x500, 0x510, 0x80000110), segments,
                                  [(0x500, 0x580, 0x80000110)], config) == ''
    assert separate_runtime_scope(body, segments[:1], bank, config) == ''


def test_captured_body_can_get_a_separate_scope_before_ambiguity_deferral():
    from decompnet.consoles.n64.code import _ambiguous_overlay_scope
    from decompnet.rom.split import Segment

    segments = [Segment('main', 0x100, 0x200, 0x80000000),
                Segment('overlay', 0x300, 0x380, 0x80000200, 'first'),
                Segment('other', 0x400, 0x480, 0x80000200, 'second'),
                Segment('later', 0x600, 0x680, 0x80000400, 'third')]
    config = {'segments': [{'type': 'code', 'start': 0x100, 'vram': 0x80000000, 'bss_size': 0x40},
                           {'type': 'bin', 'start': 0x200}, [0x1000]]}
    body = (0x500, 0x510, 0x80000300)
    assert not _ambiguous_overlay_scope(body, segments, [(0x500, 0x580, 0x80000300)], config, '')
    assert _ambiguous_overlay_scope(body, segments, [], config, '')
    overlap = (0x500, 0x510, 0x80000210)
    assert _ambiguous_overlay_scope(overlap, segments, [(0x500, 0x580, 0x80000210)], config, '')


def test_missing_emulator_is_reported_without_starting_a_game(tmp_path, monkeypatch):
    from decompnet.consoles.n64 import emulator

    rom, segments, _, _ = fixture()
    monkeypatch.setattr(emulator, 'installed', lambda:None)
    messages = []
    assert observe(tmp_path, {'rom':{'file':'rom.z64'}}, rom, segments, [], messages.append) == []
    assert any('not installed' in message for message in messages)


def test_observe_records_indirect_call_with_scheduled_argument(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import emulator

    body = words(0x27bdffe0, *[0x24020000 + i for i in range(14)], 0x03e00008, 0)
    rom, ram = bytearray(0x1000), bytearray(0x1000)
    rom[0x100:0x100+len(body)] = body
    ram[0x200:0x200+len(body)] = body
    ram[0x300:0x308] = words(0x0060f809, 0x02002021)  # jalr $v1; addu $a0, $s0, $zero
    (tmp_path / 'rom.z64').write_bytes(rom)
    candidate = {'rom_offset': 0x100, 'vram': 0x80000100, 'extent_bytes': len(body)}
    monkeypatch.setattr(emulator, 'installed', lambda: tmp_path)

    def run(source, vis, *, dumps=None, record=None, breaks=(), **kwargs):
        if dumps:
            path = next(iter(dumps.values()))
            path.write_bytes(ram)
            return SimpleNamespace(dumps={60: path}, timed_out=False)
        (record[0] / f'{breaks[0]:08X}_0.rdram').write_bytes(ram)
        return SimpleNamespace(hits=[SimpleNamespace(pc=breaks[0], vi=58, ra=0x80000308)],
                               timed_out=False, vis=1800)

    regs = [0]*32
    regs[3] = 0x80000200
    monkeypatch.setattr(emulator, 'run', run)
    monkeypatch.setattr(emulator, 'read_recording', lambda _: SimpleNamespace(gpr=regs))
    result = observe(tmp_path, {'rom': {'file': 'rom.z64'}}, bytes(rom), [], [], lambda *_: None,
                     candidates=[candidate])
    assert result[0]['executed']
    assert result[0]['indirect_call_site'] == 0x80000300


def test_repeated_prefix_uses_the_complete_unique_body_in_rom_and_ram():
    from decompnet.consoles.n64.runtime_scoped import executed_bodies

    body = words(0x27bdffe0, 0xafbf001c, *[0x24020000 + i for i in range(14)],
                 0x8fbf001c, 0x03e00008, 0x27bd0020)
    assert len(body) == 76
    image = bytearray(0x1000)
    image[0x100:0x100+len(body)] = body
    image[0x300:0x300+64] = body[:64]
    ram = bytearray(0x1000)
    ram[0x100:0x140] = body[:64]
    ram[0x500:0x500+len(body)] = body
    candidate = {'rom_offset': 0x100, 'extent_bytes': len(body)}
    location, = located(bytes(image), [candidate], [bytes(ram)])
    assert location['vram'] == 0x80000500
    candidate['runtime_locations'] = [{'vram': location['vram'], 'executed': True,
                                       'indirect_call_site': 0x80000700, 'execution_retrace': 100}]
    assert executed_bodies(bytes(image), [candidate]) == [(0x100, 0x100+len(body), 0x80000500)]
    # A complete duplicate, in either the ROM or the snapshot, is ambiguous.
    image[0x300:0x300+len(body)] = body
    assert not located(bytes(image), [candidate], [bytes(ram)])
    assert not executed_bodies(bytes(image), [candidate])
    image[0x300+64:0x300+len(body)] = bytes(len(body)-64)
    ram[0x100:0x100+len(body)] = body
    assert not located(bytes(image), [candidate], [bytes(ram)])
