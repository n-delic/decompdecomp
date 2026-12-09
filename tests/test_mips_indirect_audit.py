"""Small homemade guarded switches and load/call traces, no game data."""
import struct

import pytest

from decompnet.arch.mips_gaps import extent
from decompnet.arch.mips_indirect import calls, consumers, jump_table


def test_consumer_index_matches_exhaustive_search_in_trace_order():
    from decompnet.arch.mips_indirect import _consumer_index, _possible_consumers

    traced=[{'load_address':(base,terms)} for base in range(0x1000,0x1100,4)
            for terms in ({}, {'index':4}, {'index':12}, {'index':256},
                          {'index':3}, {'a':4,'b':8})]
    exact,indexed=_consumer_index(traced,lambda:None)
    for cell in (0xffc,0x1000,0x1044,0x10fc,0x1100,0x1ffc):
        expected=[]
        for i,call in enumerate(traced):
            base,terms=call['load_address']
            stride=next(iter(terms.values())) if len(terms)==1 else None
            if (not terms and base==cell) or (stride and 4<=stride<=256 and stride%4==0
                    and 0<=cell-base<stride*256 and (cell-base)%stride==0):
                expected.append(i)
        assert _possible_consumers({(cell,True)},exact,indexed,sorted({s for s,_ in indexed}))==expected


def fixture(order='big'):
    image=bytearray(0x1200)
    words=[0x2c620002,0x1040000b,0,0x00031080,0x3c018000,0x00220821,0x8c221100,0x00400008,0,
           0x03e00008,0,0x03e00008,0,0x03e00008,0]
    image[0x1000:0x103c]=b''.join(w.to_bytes(4,order) for w in words)
    image[0x1100:0x1108]=b''.join(w.to_bytes(4,order) for w in [0x80001024,0x8000102c])
    return image,[dict(rom_start=0x1100,rom_end=0x1108,vram=0x80001100)]


def test_switch_mapping_uses_own_slot_and_keeps_shared_ranges():
    from decompnet.rom.automatic_boundaries import _tables_for_bank
    from decompnet.rom.split import Segment

    image, _ = fixture()
    bank = Segment('one', 0x1000, 0x1108, 0x80001000, 'slot')
    other = Segment('two', 0, 0x108, 0x80001000, 'slot')
    shared = Segment('shared', 0x1180, 0x1200, 0x80002000)
    segments = [bank, other, shared]
    tables = [dict(rom_start=s.rom_start, rom_end=s.rom_end, vram=s.vram) for s in segments]
    assert not extent(image, 0x1000, 0x103c, 0x80001000, 'big', table_ranges=tables)['flow_closed']
    selected = _tables_for_bank(tables, segments, bank)
    assert selected == [tables[0], tables[2]]
    assert extent(image, 0x1000, 0x103c, 0x80001000, 'big', table_ranges=selected)['flow_closed']
    # Unscoped mappings remain ambiguous, not silently attributed to the current bank.
    unscoped = Segment('unknown', 0, 0x108, 0x80001000)
    assert _tables_for_bank(tables, [bank, unscoped, shared], bank) == tables


@pytest.mark.parametrize('order', ['big', 'little'])
def test_switch_table_accepts_only_a_nop_between_load_and_jump(order):
    image = bytearray(0x1200)
    words = [0x2c620002, 0x1040000c, 0, 0x00031080, 0x3c018000, 0x00220821, 0x8c221100, 0,
             0x00400008, 0, 0x03e00008, 0, 0x03e00008, 0, 0x03e00008, 0]
    image[0x1000:0x1040] = b''.join(w.to_bytes(4, order) for w in words)
    image[0x1100:0x1108] = b''.join(w.to_bytes(4, order) for w in [0x80001028, 0x80001030])
    ranges = [dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100)]
    result = jump_table(image, 0x1000, 0x1040, 0x80001000, 0x1020, order, ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2
    assert not extent(image, 0x1000, 0x1040, 0x80001000, order, table_ranges=ranges)['flow_closed']
    assert extent(image, 0x1000, 0x1040, 0x80001000, order,
                  table_ranges=ranges, allow_load_delay=True)['flow_closed']
    # A later case jumping into the padding bypasses the validated guard/load.
    image[0x1030:0x1034] = (0x1000fffa).to_bytes(4, order)
    result = jump_table(image, 0x1000, 0x1040, 0x80001000, 0x1020, order, ranges)
    assert result['state'] != 'validated'
    image[0x1030:0x1034] = (0x03e00008).to_bytes(4, order)
    image[0x101c:0x1020] = (0x24020001).to_bytes(4, order)  # overwrite the loaded destination
    assert jump_table(image, 0x1000, 0x1040, 0x80001000, 0x1020, order, ranges) is None


@pytest.mark.parametrize('order', ['big', 'little'])
def test_switch_guard_allows_float_subtraction_in_delay_slot(order):
    image, ranges = fixture(order)
    image[0x1008:0x100c] = (0x460c3001).to_bytes(4, order)
    result = jump_table(image, 0x1000, 0x103c, 0x80001000, 0x101c, order, ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2
    assert extent(image, 0x1000, 0x103c, 0x80001000, order, table_ranges=ranges)['flow_closed']
    image[0x1008:0x100c] = (0x44031000).to_bytes(4, order)  # mfc1 overwrites the index
    assert jump_table(image, 0x1000, 0x103c, 0x80001000, 0x101c, order, ranges) is None


@pytest.mark.parametrize('order', ['big', 'little'])
def test_switch_guard_allows_bounded_stack_saves_on_vr4300(order):
    words = [0x27bdffd0, 0x2ca20002, 0xafbf0018, 0xf7b60028, 0xf7b40020,
             0x1040000b, 0x0080882d, 0x00051080, 0x3c018000, 0x00220821,
             0x8c221100, 0x00400008, 0, 0x03e00008, 0, 0x03e00008, 0, 0x03e00008, 0]
    image = bytearray(0x1200)
    image[0x1000:0x104c] = b''.join(word.to_bytes(4, order) for word in words)
    image[0x1100:0x1108] = b''.join(word.to_bytes(4, order) for word in (0x80001034, 0x8000103c))
    ranges = [dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100)]
    def probe(cpu='vr4300'):
        return jump_table(image, 0x1000, 0x104c, 0x80001000, 0x102c, order, ranges, cpu=cpu)
    assert probe()['state'] == 'validated'
    assert probe('') is None  # DADDU is not valid on every MIPS processor.
    for bad in (0xf7a20028, 0xf7b60030):  # non-save register or outside the frame
        image[0x100c:0x1010] = bad.to_bytes(4, order)
        assert probe() is None
    image[0x100c:0x1010] = words[3].to_bytes(4, order)
    image[0x1008:0x100c] = (0x27bdfff8).to_bytes(4, order)
    assert probe() is None  # the saved slots no longer use the proven frame


def test_callback_candidate_matching_checks_for_cancellation(monkeypatch):
    from decompnet.arch import mips_indirect

    monkeypatch.setattr(mips_indirect, 'calls', lambda *args: ([], False))

    def stopped():
        raise RuntimeError('Stopped')

    with pytest.raises(RuntimeError, match='Stopped'):
        consumers(bytes(64), [], [{'pointer_references': []}], 'big', [], [], check=stopped)


def test_guarded_switch_follows_all_cases_only_with_explicit_mapping():
    for order in ('big','little'):
        image,ranges=fixture(order)
        unverified=extent(image,0x1000,0x103c,0x80001000,order,mapping_choices=[0x80000000])
        assert not unverified['flow_closed']
        assert unverified['jump_tables'][0]['state']=='mapping_hypothesis'
        result=extent(image,0x1000,0x103c,0x80001000,order,table_ranges=ranges)
        assert result['flow_closed'] and not result['direct_flow_closed']
        assert result['return_sites']==3 and result['jump_tables'][0]['entry_count']==2
        assert not result['unresolved_transfers']


@pytest.mark.parametrize('order', ['big', 'little'])
def test_switch_with_prior_guard_to_the_same_default(order):
    words = [0x2da10002, 0x33080005, 0x1100000c, 0, 0x1020000a,
             0x000d6880, 0x3c018000, 0x002d0821, 0x8c2d1100, 0x01a00008, 0,
             0x03e00008, 0, 0x03e00008, 0, 0x03e00008, 0]
    image = bytearray(0x1200)
    image[0x1000:0x1044] = b''.join(w.to_bytes(4, order) for w in words)
    image[0x1100:0x1108] = b''.join(w.to_bytes(4, order) for w in (0x8000102c, 0x80001034))
    ranges = [dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100)]
    result = jump_table(image, 0x1000, 0x1044, 0x80001000, 0x1024, order, ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2
    assert extent(image, 0x1000, 0x1044, 0x80001000, order, table_ranges=ranges)['flow_closed']
    for index, word in ((2, 0x1100000a), (1, 0x330d0005), (3, 0x25ad0001)):
        changed = bytearray(image)
        changed[0x1000+4*index:0x1004+4*index] = word.to_bytes(4, order)
        assert jump_table(changed, 0x1000, 0x1044, 0x80001000, 0x1024, order, ranges) is None


@pytest.mark.parametrize('order', ['big', 'little'])
def test_switch_index_scaled_in_prior_branch_delay_slot(order):
    words = [0x14200004, 0x00047080, 0x3c014416, 0x44811000, 0,
             0x2c810002, 0x10200009, 0x3c018000, 0x002e0821, 0x8c2e1100,
             0x01c00008, 0, 0x03e00008, 0, 0x03e00008, 0, 0x03e00008, 0]
    image = bytearray(0x1200)
    image[0x1000:0x1048] = b''.join(w.to_bytes(4, order) for w in words)
    image[0x1100:0x1108] = b''.join(w.to_bytes(4, order) for w in (0x80001030, 0x80001038))
    ranges = [dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100)]
    result = jump_table(image, 0x1000, 0x1048, 0x80001000, 0x1028, order, ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2
    assert extent(image, 0x1000, 0x1048, 0x80001000, order, table_ranges=ranges)['flow_closed']
    for index, word in ((0, 0x54200004), (1, 0x00047040), (2, 0x3c0e4416)):
        changed = bytearray(image)
        changed[0x1000+4*index:0x1004+4*index] = word.to_bytes(4, order)
        assert jump_table(changed, 0x1000, 0x1048, 0x80001000, 0x1028, order, ranges) is None
    # A separate jump into the guard can bypass the scale's delay slot.
    changed = bytearray(image)
    shifted = [0x08000407, 0] + words
    changed[0x1000:0x1050] = b''.join(w.to_bytes(4, order) for w in shifted)
    changed[0x1100:0x1108] = b''.join(w.to_bytes(4, order) for w in (0x80001038, 0x80001040))
    assert jump_table(changed, 0x1000, 0x1050, 0x80001000, 0x1030, order, ranges) is None
    changed = bytearray(image)
    changed[0x1040:0x1044] = (0x08000405).to_bytes(4, order)  # backedge to the guard
    assert jump_table(changed, 0x1000, 0x1048, 0x80001000, 0x1028, order, ranges) is None


@pytest.mark.parametrize('order', ['big', 'little'])
def test_unoptimized_switch_reloads_the_checked_frame_slot(order):
    words = [0x8fc20018, 0x2c430002, 0x1060000e, 0, 0x8fc20018,
             0x00401821, 0x00031080, 0x3c038000, 0x24631100, 0x00431021,
             0x8c430000, 0x00600008, 0, 0x03e00008, 0, 0x03e00008, 0,
             0x03e00008, 0]
    image = bytearray(0x1200)
    image[0x1000:0x104c] = b''.join(w.to_bytes(4, order) for w in words)
    image[0x1100:0x1108] = b''.join(w.to_bytes(4, order) for w in (0x80001034, 0x8000103c))
    ranges = [dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100)]
    result = jump_table(image, 0x1000, 0x104c, 0x80001000, 0x102c, order, ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2
    assert extent(image, 0x1000, 0x104c, 0x80001000, order, table_ranges=ranges)['flow_closed']
    for offset, word in ((0x1010, 0x8fc2001c),  # different stack slot
                         (0x100c, 0xafc00018),  # delay slot writes the checked slot
                         (0x1044, 0x08000401)):  # branch into the guard, skipping its load
        changed = bytearray(image)
        changed[offset:offset+4] = word.to_bytes(4, order)
        found = jump_table(changed, 0x1000, 0x104c, 0x80001000, 0x102c, order, ranges)
        assert found is None or found['state'] != 'validated'


@pytest.mark.parametrize('order', ['big', 'little'])
def test_guarded_switch_uses_a_separate_address_pair(order):
    words = [0x2c430002, 0x1060000b, 0, 0x00021880, 0x3c048000, 0x24841100,
             0x00641021, 0x8c430000, 0x00600008, 0, 0x03e00008, 0,
             0x03e00008, 0, 0x03e00008, 0]
    image = bytearray(0x1200)
    image[0x1000:0x1040] = b''.join(w.to_bytes(4, order) for w in words)
    image[0x1100:0x1108] = b''.join(w.to_bytes(4, order) for w in (0x80001028, 0x80001030))
    ranges = [dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100)]
    result = jump_table(image, 0x1000, 0x1040, 0x80001000, 0x1020, order, ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2
    for offset, word in ((0x1008, 0x24420001),  # changes the checked index
                         (0x1014, 0x24851100),  # low half writes a different register
                         (0x1038, 0x08000404)):  # enters after the guard
        changed = bytearray(image)
        changed[offset:offset+4] = word.to_bytes(4, order)
        found = jump_table(changed, 0x1000, 0x1040, 0x80001000, 0x1020, order, ranges)
        assert found is None or found['state'] != 'validated'


@pytest.mark.parametrize('order', ['big', 'little'])
def test_guarded_address_pair_scales_in_the_branch_delay_slot(order):
    words = [0x2c430002, 0x1060000b, 0x00021880, 0x3c048000, 0x24841100,
             0x00641021, 0x8c430000, 0x00600008, 0, 0x03e00008, 0,
             0x03e00008, 0, 0x03e00008, 0]
    image = bytearray(0x1200)
    image[0x1000:0x103c] = b''.join(word.to_bytes(4, order) for word in words)
    image[0x1100:0x1108] = b''.join(word.to_bytes(4, order) for word in (0x80001024, 0x8000102c))
    ranges = [dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100)]
    result = jump_table(image, 0x1000, 0x103c, 0x80001000, 0x101c, order, ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2
    assert extent(image, 0x1000, 0x103c, 0x80001000, order, table_ranges=ranges)['flow_closed']
    for offset, word in ((0x1008, 0x00031880),  # scales a different index
                         (0x1010, 0x24851100),  # changes the address register
                         (0x1038, 0x08000403),  # jumps past the guard
                         (0x1100, 0x80001200)):  # a table target outside the body
        changed = bytearray(image)
        changed[offset:offset+4] = word.to_bytes(4, order)
        found = jump_table(changed, 0x1000, 0x103c, 0x80001000, 0x101c, order, ranges)
        assert found is None or found['state'] != 'validated'


def test_explicit_loader_edges_follow_every_case_and_reject_invalid_offsets():
    image, _ = fixture()
    assert not extent(image, 0x1000, 0x103c, 0x80001000, 'big')['flow_closed']
    result = extent(image, 0x1000, 0x103c, 0x80001000, 'big', resolved_indirect={28: [36, 44]})
    assert result['flow_closed'] and not result['direct_flow_closed']
    assert result['return_sites'] == 3 and result['jump_tables'][0]['source'] == 'loader relocation'
    for edges in ({28: [36, 0x100]}, {28: [37]}, {28: []}, {2: [36]}):
        with pytest.raises(ValueError):
            extent(image, 0x1000, 0x103c, 0x80001000, 'big', resolved_indirect=edges)


@pytest.mark.parametrize('word,valid', [
    (0x306500F0, True),   # andi a1, v1, 0xf0
    (0x24650001, True),   # addiu a1, v1, 1
    (0x306300F0, False),  # the scaled index is overwritten
    (0x306200F0, False),  # the guard result is overwritten
    (0x20650001, False),  # trapping addi is not an ordinary scheduler slot
])
def test_guarded_switch_allows_only_safe_immediate_delay_slots(word, valid):
    image, ranges = fixture()
    image[0x1008:0x100C] = word.to_bytes(4, 'big')
    result = jump_table(image, 0x1000, 0x103C, 0x80001000, 0x101C, 'big', ranges)
    assert (result is not None and result['state'] == 'validated') is valid


def test_branch_likely_switch_with_intervening_fp_arithmetic():
    image, ranges = fixture()
    code = [int.from_bytes(image[at:at + 4], 'big') for at in range(0x1000, 0x103C, 4)]
    code.insert(1, 0x46000002)  # mul.s f0, f0, f0 between bound and branch
    code[2] = 0x5040000B  # beql v0, zero, default
    code[3] = 0x46000006  # mov.s f0, f0 in the likely delay slot
    image[0x1000:0x1040] = b''.join(word.to_bytes(4, 'big') for word in code)
    image[0x1100:0x1108] = struct.pack('>II', 0x80001028, 0x80001030)
    result = jump_table(image, 0x1000, 0x1040, 0x80001000, 0x1020, 'big', ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2
    for at, word in ((0x1004, 0x44031000),  # mfc1 changes the table index
                     (0x1008, 0x5440000B)):  # bnel reverses the guard
        changed = bytearray(image)
        changed[at:at + 4] = word.to_bytes(4, 'big')
        assert jump_table(changed, 0x1000, 0x1040, 0x80001000, 0x1020, 'big', ranges) is None


def test_bad_bounds_targets_guard_bypass_and_conflicting_mappings_stay_unresolved():
    image,ranges=fixture()
    image[0x1104:0x1108]=(0x80002000).to_bytes(4,'big')
    assert not extent(image,0x1000,0x103c,0x80001000,'big',table_ranges=ranges)['flow_closed']
    image,ranges=fixture();image[0x1000:0x1004]=(0x2c620101).to_bytes(4,'big')
    assert jump_table(image,0x1000,0x103c,0x80001000,0x101c,'big',ranges) is None
    image,ranges=fixture();image[0x1034:0x1038]=(0x08000403).to_bytes(4,'big')  # external edge into scale
    row=jump_table(image,0x1000,0x103c,0x80001000,0x101c,'big',ranges)
    assert 'bypasses' in row['reason']
    image,ranges=fixture();ranges.append(dict(rom_start=0x1120,rom_end=0x1128,vram=0x80001100))
    assert 'conflicting' in jump_table(image,0x1000,0x103c,0x80001000,0x101c,'big',ranges)['reason']


def test_callback_cell_load_call_and_indexed_hypotheses_are_distinct():
    image=bytearray(0x1200)
    # lui v0,0x8000; lw v0,0x1100(v0); jalr v0; nop
    image[0x1000:0x1010]=struct.pack('>4I',0x3c028000,0x8c421100,0x0040f809,0)
    functions=[dict(name='caller',rom=0x1000,size=16,vram=0x80001000)]
    rows=[dict(pointer_references=[dict(rom_offset=0x1100,value=0x80002000)])]
    ranges=[dict(rom_start=0x1100,rom_end=0x1104,vram=0x80001100)]
    assert not consumers(image,functions,rows,'big',ranges,[])
    assert rows[0]['callback_consumers'][0]['state']=='cell_load_call'
    consumers(image,functions,rows,'big',[],[0x80000000])
    assert rows[0]['callback_consumers'][0]['state']=='consumer_hypothesis'
    # stride 4 times an unknown index, then table load/call: reachability unproven.
    image[0x1000:0x1018]=struct.pack('>6I',0x00041880,0x3c028000,0x00431021,0x8c421100,0x0040f809,0)
    functions[0]['size']=24;consumers(image,functions,rows,'big',ranges,[])
    assert rows[0]['callback_consumers'][0]['indexed']
    assert rows[0]['callback_consumers'][0]['state']=='consumer_hypothesis'
    functions[0]['handwritten']=True
    assert calls(image,functions,'big')[0]==[]


def test_unknown_operation_breaks_trace_instead_of_preserving_a_stale_pointer():
    image=bytearray(0x1200)
    image[0x1000:0x1014]=struct.pack('>5I',0x3c028000,0x8c421100,0x24020001,0x0040f809,0)
    assert calls(image,[dict(name='f',rom=0x1000,size=20,vram=0x80001000)],'big')[0]==[]


def test_call_delay_slots_do_not_seed_post_call_register_facts():
    image=bytearray(0x1200)
    # The LUI executes BEFORE the unknown callee, which may overwrite v0.
    image[0x1000:0x1014]=struct.pack('>5I',0x0c000800,0x3c028000,0x8c421100,0x0040f809,0)
    functions=[dict(name='f',rom=0x1000,size=20,vram=0x80001000)]
    rows=[dict(pointer_references=[dict(rom_offset=0x1100,value=0x80002000)])]
    consumers(image,functions,rows,'big',[dict(rom_start=0x1100,rom_end=0x1104,vram=0x80001100)],[])
    assert not rows[0]['callback_consumers']


def test_case_path_failure_prevents_closed_flow_even_when_table_values_fit():
    image,ranges=fixture();image[0x102c:0x1030]=(0x00800008).to_bytes(4,'big')
    result=extent(image,0x1000,0x103c,0x80001000,'big',table_ranges=ranges)
    assert not result['flow_closed'] and result['unresolved_transfers']


def test_conflicting_callback_mappings_never_become_verified_consumers():
    image=bytearray(0x1200);image[0x1000:0x1010]=struct.pack('>4I',0x3c028000,0x8c421100,0x0040f809,0)
    rows=[dict(pointer_references=[dict(rom_offset=0x1100,value=0x80002000)])]
    ranges=[dict(rom_start=0x1100,rom_end=0x1104,vram=0x80001100),dict(rom_start=0x1120,rom_end=0x1124,vram=0x80001100)]
    consumers(image,[dict(name='f',rom=0x1000,size=16,vram=0x80001000)],rows,'big',ranges,[])
    result=rows[0]['callback_consumers'][0]
    assert not result['mapping_verified'] and result['state']=='consumer_hypothesis'
    assert result['reason']=='conflicting mappings'


def test_scan_budget_is_explicit_and_does_not_claim_complete_tracing(monkeypatch):
    from decompnet.arch import mips_indirect
    monkeypatch.setattr(mips_indirect,'MAX_WORDS',1)
    image=bytes(0x1100)
    assert calls(image,[dict(name='f',rom=0x1000,size=16,vram=0x80001000)],'big')==([],True)


def test_full_scan_checks_functions_after_the_quick_scan_call_limit(monkeypatch):
    from decompnet.arch import mips_indirect

    monkeypatch.setattr(mips_indirect, 'MAX_CALLS', 2)
    body=struct.pack('>4I',0x3c028000,0x8c421100,0x0040f809,0)
    image=body*3
    functions=[dict(name=f'f{i}',rom=i*len(body),size=len(body),vram=0x80001000+i*len(body)) for i in range(3)]
    quick,limited=calls(image,functions,'big')
    assert limited and [item['function'] for item in quick] == ['f0','f1']
    complete,limited=calls(image,functions,'big',full_scan=True)
    assert not limited and [item['function'] for item in complete] == ['f0','f1','f2']


def test_full_scan_reports_a_per_function_limit_and_continues(monkeypatch):
    from decompnet.arch import mips_indirect

    monkeypatch.setattr(mips_indirect,'MAX_WORDS',1)
    functions=[dict(name=f'f{i}',rom=i*16,size=16,vram=0x80001000+i*16) for i in range(3)]
    seen=[]
    _,limited=calls(bytes(48),functions,'big',full_scan=True,check=lambda:seen.append(1))
    assert limited and len(seen)==3


def test_floating_branch_and_table_cases_cannot_bypass_index_guard():
    image,ranges=fixture();image[0x1034:0x1038]=(0x4501fff5).to_bytes(4,'big')
    assert 'bypasses' in jump_table(image,0x1000,0x103c,0x80001000,0x101c,'big',ranges)['reason']
    image,ranges=fixture();image[0x1100:0x1104]=(0x8000100c).to_bytes(4,'big')
    assert not extent(image,0x1000,0x103c,0x80001000,'big',table_ranges=ranges)['flow_closed']


def test_one_switch_cannot_enter_another_switch_after_its_guard():
    image,ranges=fixture();image[0x1040:0x107c]=image[0x1000:0x103c]
    image[0x1058:0x105c]=(0x8c221120).to_bytes(4,'big')
    image[0x1100:0x1104]=(0x8000104c).to_bytes(4,'big')
    image[0x1120:0x1128]=struct.pack('>2I',0x80001064,0x8000106c)
    ranges.append(dict(rom_start=0x1120,rom_end=0x1128,vram=0x80001120))
    result=extent(image,0x1000,0x107c,0x80001000,'big',table_ranges=ranges)
    assert not result['flow_closed']
    assert any(t.get('reason')=='a table edge bypasses this guard' for t in result['jump_tables'])


def test_loaded_index_can_form_a_record_stride_but_never_proves_reachability():
    image=bytearray(0x1200)
    image[0x1000:0x1024]=struct.pack('>9I',0x8c840000,0x000418c0,0x00641823,0x00031880,0x3c028000,0x00431021,0x8c421100,0x0040f809,0)
    rows=[dict(pointer_references=[dict(rom_offset=0x1138,value=0x80002000)])]
    consumers(image,[dict(name='f',rom=0x1000,size=36,vram=0x80001000)],rows,'big',
              [dict(rom_start=0x1138,rom_end=0x113c,vram=0x80001138)],[])
    found=rows[0]['callback_consumers'][0]
    assert found['stride']==28 and found['possible_index']==2
    assert found['mapping_verified'] and found['state']=='consumer_hypothesis'


def test_a_switch_whose_scale_sits_in_the_guards_delay_slot_is_followed():
    """GCC scheduled the index's scale into the guard branch's delay slot in an N64 racing game (sltiu; beqz; sll in
    its slot; lui; addu; lw; jr), one word shorter than the idiom above: its table is read and its cases followed."""
    image=bytearray(0x1200)
    words=[0x2c620002,0x1040000a,0x00031080,0x3c018000,0x00220821,0x8c221100,0x00400008,0,
           0x03e00008,0,0x03e00008,0,0x03e00008,0]
    image[0x1000:0x1038]=b''.join(w.to_bytes(4,'big') for w in words)
    image[0x1100:0x1108]=b''.join(w.to_bytes(4,'big') for w in [0x80001020,0x80001028])
    ranges=[dict(rom_start=0x1100,rom_end=0x1108,vram=0x80001100)]
    assert jump_table(image,0x1000,0x1038,0x80001000,0x1018,'big',ranges)['state']=='validated'
    result=extent(image,0x1000,0x1038,0x80001000,'big',table_ranges=ranges)
    assert result['flow_closed'] and result['return_sites']==3 and not result['unresolved_transfers']


@pytest.mark.parametrize('order', ['big', 'little'])
@pytest.mark.parametrize('load,valid', [(0x8e330020, True), (0x8e220020, False), (0x8e230020, False)])
def test_switch_guard_allows_only_an_unrelated_scheduled_load(load, valid, order):
    image = bytearray(0x1200)
    words = [0x2c620002, load, 0x1040000a, 0x00031080, 0x3c018000, 0x00220821,
             0x8c221100, 0x00400008, 0, 0x03e00008, 0, 0x03e00008, 0, 0x03e00008, 0]
    prefix = '>' if order == 'big' else '<'
    image[0x1000:0x103c] = struct.pack(prefix+'15I', *words)
    image[0x1100:0x1108] = struct.pack(prefix+'2I', 0x80001024, 0x8000102c)
    ranges = [dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100)]
    result = jump_table(image, 0x1000, 0x103c, 0x80001000, 0x101c, order, ranges)
    assert bool(result and result['state'] == 'validated') == valid


def test_ido_switch_reads_unique_overlay_table_with_compact_addresses():
    # sltiu, beqz, LUI in the branch slot, ADDIU, index scale, ADDU, raw LW, JR.
    vram = 0x80200000
    words = [0x2c620002,0x10400009,0x3c020020,0x24420050,0x00031880,
             0x00621821,0x8c620000,0x00400008,0,0x03e00008,0,0x03e00008,0]
    image = b''.join(word.to_bytes(4,'big') for word in words)
    image += bytes(0x50-len(image))+bytes.fromhex('002000240020002c')
    alias = dict(rom_start=0x50,rom_end=0x58,vram=0x200050,target_prefix=0x80000000,code_delta=vram)
    result = jump_table(image,0,len(words)*4,vram,28,'big',[alias])
    assert result['state']=='validated' and result['targets']==[vram+36,vram+44]
    wrong = dict(alias,code_delta=vram+4)
    assert jump_table(image,0,len(words)*4,vram,28,'big',[wrong])['state']=='unresolved'
    corrupt = image[:-4]+bytes.fromhex('00200010')
    assert jump_table(corrupt,0,len(words)*4,vram,28,'big',[alias])['state']=='unresolved'


@pytest.mark.parametrize('prefix', [0, 0x80000000])
def test_fp_delay_slot_bound_and_boot_mapped_cases(prefix):
    words = [0x45000003, 0x2c620002, 0x44800800, 0x24c60001,
             0x1040000a, 0x00031080, 0x3c018000, 0x00220821, 0x8c221100, 0x00400008, 0,
             0x03e00008, 0, 0x03e00008, 0, 0x03e00008, 0]
    image = bytearray(0x1200)
    image[0x1000:0x1044] = struct.pack('>17I', *words)
    image[0x1100:0x1108] = struct.pack('>2I', prefix|0x102c, prefix|0x1034)
    alias = dict(rom_start=0x1100, rom_end=0x1108, vram=0x80001100, target_prefix=0x80000000, boot_copy=True)
    def audit():
        return extent(image, 0x1000, 0x1044, 0x80001000, 'big', table_ranges=[alias])
    assert audit()['flow_closed']
    if prefix:
        swapped = bytearray(image)
        swapped[0x1044:0x1088] = image[0x1000:0x1044]
        result = extent(swapped, 0x1044, 0x1088, 0x80001000, 'big', table_ranges=[alias])
        assert not result['flow_closed']
    # A branch-likely annuls the bound on one path.
    image[0x1000:0x1004] = struct.pack('>I', 0x45020003)
    assert not audit()['flow_closed']


def test_switch_reuses_the_high_half_register_for_the_scaled_index():
    vram = 0x80200000
    words = [0x2c620002,0x10400009,0x3c088020,0x25040050,0x00034080,
             0x01044021,0x8d090000,0x01200008,0,0x03e00008,0,0x03e00008,0]
    image = struct.pack('>13I',*words)
    image += bytes(0x50-len(image))+struct.pack('>2I',vram+36,vram+44)
    ranges = [dict(rom_start=0x50,rom_end=0x58,vram=vram+0x50)]
    result = extent(image,0,len(words)*4,vram,'big',table_ranges=ranges)
    assert result['flow_closed'] and result['return_sites'] == 2
    assert result['jump_tables'][0]['targets'] == [vram+36,vram+44]
    assert not extent(image,0,len(words)*4,vram,'big')['flow_closed']


def test_deep_jump_table_evidence_reads_rom_without_assembly_labels():
    from types import SimpleNamespace

    from decompnet.app import switch_tables

    for order in ('big', 'little'):
        image, _ = fixture(order)
        net = SimpleNamespace(is_rom=lambda _: True,
                              reader=lambda *_, data=image: lambda address, size: data[address-0x80000000:address-0x80000000+size])
        proj = {'arch': 'mips', 'big_endian': order == 'big'}
        fn = {'vram': 0x80001000, 'size': 60, 'asm': '', 'target': image[0x1000:0x103c]}
        assert switch_tables.read(net, proj, fn) == [(0, [0x80001024, 0x8000102c])]
        image[0x1104:0x1108] = (0x80002000).to_bytes(4, order)
        assert switch_tables.read(net, proj, fn) == []


@pytest.mark.parametrize('order', ['big', 'little'])
def test_saved_switch_base_can_follow_an_early_return(order):
    vram = 0x80001000
    words = [
        0x0c001000, 0,  # jal to an external helper
        0x1080000c, 0,  # beqz a0 to the return tail
        0x3c178000, 0x26f72000,  # table base in s7
        0x2c620002, 0x10400007,  # bound and default branch
        0x00031080, 0x00571021, 0x8c420000, 0x00400008, 0,
        0x1000fff8, 0,  # a case loops to the guard
        0x03e00008, 0,
    ]
    destinations = [vram + 13 * 4, vram + 15 * 4]

    def recognize(words):
        code = b''.join(word.to_bytes(4, order) for word in words)
        data = b''.join(address.to_bytes(4, order) for address in destinations)
        return jump_table(code, 0, len(code), vram, 11 * 4, order,
                          reader=lambda at, size: data if (at, size) == (0x80002000, 8) else None,
                          allow_saved_base=True)

    assert recognize(words)['targets'] == destinations
    bypass = words.copy()
    bypass[2] = 0x10800003  # can jump to the guard without establishing s7
    assert recognize(bypass) is None
    delay_slot_base = words.copy()
    delay_slot_base[3] = 0x1080000b
    assert recognize(delay_slot_base) is None
    clobber = words.copy()
    clobber[14] = 0x0000b821  # a backedge delay slot overwrites s7
    assert recognize(clobber) is None


def test_guard_can_schedule_stack_spills_and_an_unrelated_move():
    image, ranges = fixture()
    # Insert two stack spills between the bound and branch, and fill its delay slot.
    code = image[0x1000:0x103c]
    scheduled = code[:4] + struct.pack('>II', 0xafbf001c, 0xafa40020) + code[4:8]
    scheduled += struct.pack('>I', 0x00808025) + code[12:]
    end = 0x1000 + len(scheduled)
    image[0x1000:end] = scheduled
    image[0x1100:0x1108] = struct.pack('>II', 0x8000102c, 0x80001034)
    result = jump_table(image, 0x1000, end, 0x80001000, 0x1024, 'big', ranges)
    assert result['state'] == 'validated' and result['entry_count'] == 2

    image[0x1008:0x100c] = struct.pack('>I', 0x00801825)  # Clobbers the checked index.
    assert jump_table(image, 0x1000, end, 0x80001000, 0x1024, 'big', ranges) is None


def test_scoped_dma_table_replaces_boot_mapping_only_for_its_own_code():
    image = bytearray(0x1200)
    words = [0x2c620002,0x1040000a,0x00031080,0x3c018000,0x00220821,0x8c221100,0x00400008,0,
             0x03e00008,0,0x03e00008,0,0x03e00008,0]
    image[0x1000:0x1038] = struct.pack('>14I',*words)
    image[0x1100:0x1108] = struct.pack('>2I',0x80001020,0x80001028)
    boot = dict(rom_start=0x1120,rom_end=0x1128,vram=0x80001100,target_prefix=0x80000000,boot_copy=True)
    scoped = dict(rom_start=0x1100,rom_end=0x1108,vram=0x80001100,target_prefix=0x80000000,
                  scoped_copy=True,code_delta=0x80000000)
    result = jump_table(image,0x1000,0x1038,0x80001000,0x1018,'big',[boot,scoped])
    assert result['state'] == 'validated' and result['rom_offset'] == 0x1100
    wrong = dict(scoped,code_delta=0x80000004)
    assert jump_table(image,0x1000,0x1038,0x80001000,0x1018,'big',[boot,wrong])['state'] == 'unresolved'
    competing = dict(scoped,rom_start=0x1130,rom_end=0x1138)
    assert jump_table(image,0x1000,0x1038,0x80001000,0x1018,'big',[boot,scoped,competing])['state'] == 'unresolved'


def test_a_module_linked_without_kseg0_dispatches_through_entries_without_it():
    """An N64 overlay linked at 0x0010xxxx and loaded at 0x8010xxxx (split.unrelocated_data) loads its table from
    0x0010xxxx and stores its entries without the KSEG0 bit, which the game sets: the reader's entries map with it."""
    order = 'big'
    image = bytearray(0x1200)
    words = [0x2c620002, 0x1040000c, 0, 0x00031080, 0x3c010000, 0x00220821, 0x8c221100, 0,
             0x00400008, 0, 0x03e00008, 0, 0x03e00008, 0, 0x03e00008, 0]
    image[0x1000:0x1040] = b''.join(w.to_bytes(4, order) for w in words)
    entries = b''.join(w.to_bytes(4, order) for w in [0x00001028, 0x00001030])
    result = jump_table(image, 0x1000, 0x1040, 0x80001000, 0x1020, order,
                        reader=lambda at, size: entries if (at, size) == (0x1100, 8) else None)
    assert result['state'] == 'validated' and result['targets'] == [0x80001028, 0x80001030]
    # a table in KSEG0 keeps its entries as they are: one without the bit is no table of this function
    words[4] = 0x3c018000
    image[0x1000:0x1040] = b''.join(w.to_bytes(4, order) for w in words)
    result = jump_table(image, 0x1000, 0x1040, 0x80001000, 0x1020, order,
                        reader=lambda at, size: entries if (at, size) == (0x80001100, 8) else None)
    assert result is None or result['state'] != 'validated'
