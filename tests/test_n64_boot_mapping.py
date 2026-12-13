"""A synthetic TLB startup must not swallow the compiled code following its return."""
import struct

import pytest
import yaml

from decompnet.consoles.n64.boot_mapping import recover
from decompnet.rom.split import segments_from_config
from tests.test_n64code import _code


def layout(tmp_path, *, tlb=True, count=16, mapping=0x801FF400, boot_padding=0):
    start=0x1080
    boot=bytes(boot_padding)+struct.pack('>4I',0x42000002 if tlb else 0,0,0x03E00008,0)
    body=_code(start+len(boot)+mapping,count)
    end=start+len(boot)+len(body)
    later=end+0x100
    rom=bytes(start)+boot+body+bytes(0x100)+_code(later+mapping,16)
    cfg={'options':{'platform':'n64'},'segments':[
        {'name':'entry','type':'code','start':0x1000,'vram':0x80000400,
         'subsegments':[[0x1000,'hasm']]},
        {'name':'main','type':'code','start':start,'vram':start+0x7FFFF400,
         'follows_vram':'entry','subsegments':[[start,'c','main']]},
        {'type':'bin','start':end},
        {'name':'later','type':'code','start':later,'vram':later+mapping,
         'subsegments':[[later,'c','later']]},[len(rom)]]}
    path=tmp_path/'game.yaml';path.write_text(yaml.safe_dump(cfg,sort_keys=False))
    return path,rom,start+len(boot),end


def test_tlb_boot_return_is_separated_from_a_strongly_supported_main_mapping(tmp_path):
    path,rom,start,end=layout(tmp_path)
    assert recover(path,rom,[],log=lambda _:None)
    segments=segments_from_config(path)
    boot=next(s for s in segments if s.name=='main')
    code=next(s for s in segments if s.name.startswith('code_'))
    assert boot.rom_end==start and boot.vram==0x80000480
    assert (code.rom_start,code.rom_end,code.vram)==(start,end,start+0x801FF400)
    saved=path.read_bytes()
    assert not recover(path,rom,[],log=lambda _:None)
    assert path.read_bytes()==saved


@pytest.mark.parametrize('case',['no_tlb','few_calls','correct_mapping','explicit_data','no_return','overlap','ambiguous','earlier_leaf','earlier_frame','explicit_bss','late_return'])
def test_uncertain_or_explicit_layouts_are_not_remapped(tmp_path,case):
    path,rom,start,end=layout(tmp_path,tlb=case!='no_tlb',count=4 if case=='few_calls' else 16,
                              mapping=0x7FFFF400 if case=='correct_mapping' else 0x801FF400,
                              boot_padding=0x1000 if case=='late_return' else 0)
    cfg=yaml.safe_load(path.read_text())
    if case=='explicit_data':cfg['segments'][1]['subsegments'].append([end-4,'data'])
    if case=='no_return':rom=rom[:start-8]+bytes(4)+rom[start-4:]
    if case=='earlier_frame':rom=rom[:start-12]+struct.pack('>I',0x27BDFFE8)+rom[start-8:]
    if case=='explicit_bss':cfg['segments'][1]['bss_size']=0x100

    if case=='overlap':cfg['segments'][3]['vram']=start+0x801FF400
    if case=='ambiguous':
        # The same functions called under a second established alias: no unique placement.
        alias=0x802FF400
        words=list(struct.unpack(f'>{len(rom)//4}I',rom))
        for offset in range(start,end,32):
            words[(offset+12)//4]=0x0C000000|(((offset+alias)>>2)&0x03FFFFFF)
        rom=struct.pack(f'>{len(words)}I',*words)
        cfg['segments'].insert(-1,{'name':'alias','type':'code','start':len(rom)-4,
                                  'vram':len(rom)-4+alias,'subsegments':[[len(rom)-4,'c','alias']]})
    if case=='earlier_leaf':
        # An earlier called entry would be lost if the first called frame alone set the cut.
        words=bytearray(rom)
        struct.pack_into('>I',words,start+12,0x0C000000|(((start-8+0x801FF400)>>2)&0x03FFFFFF))
        rom=bytes(words)
    path.write_text(yaml.safe_dump(cfg,sort_keys=False));before=path.read_bytes()
    assert not recover(path,rom,[],log=lambda _:None)
    assert path.read_bytes()==before


def test_segment_discovery_repairs_a_boot_mapping_even_without_additional_gaps(tmp_path,monkeypatch):
    from decompnet.consoles.n64 import code

    path,rom,start,end=layout(tmp_path)
    (tmp_path/'rom.z64').write_bytes(rom)
    monkeypatch.setattr(code,'unpack_code',lambda _:[])
    monkeypatch.setattr(code,'find_segments',lambda *a,**kw:[])
    assert code.add_segments(path,tmp_path,'rom.z64',log=lambda _:None)=='rom.z64'
    segments=segments_from_config(path)
    assert any(s.rom_start==start and s.rom_end==end and s.vram==start+0x801FF400 for s in segments)


def test_the_established_mapping_can_come_from_newly_discovered_code(tmp_path):
    path,rom,start,end=layout(tmp_path)
    cfg=yaml.safe_load(path.read_text());later=cfg['segments'][3]
    cfg['segments'][3]={'type':'bin','start':later['start']}
    path.write_text(yaml.safe_dump(cfg,sort_keys=False))
    assert recover(path,rom,[(later['start'],len(rom),later['vram'])],log=lambda _:None)
    assert any(s.rom_start==start and s.rom_end==end for s in segments_from_config(path))


@pytest.mark.parametrize('named_entry', [False, True])
def test_startup_break_belongs_to_the_boot_stub_before_a_called_helper(tmp_path, named_entry):
    from decompnet.consoles.n64.boot_mapping import extend_startup_trap

    path, rom, _, _ = layout(tmp_path)
    rom = bytearray(rom)
    call = lambda address: 0x0c000000 | (address>>2)&0x3ffffff
    struct.pack_into('>I',rom,0x1000,call(0x80000480 if named_entry else 0x80000488))
    struct.pack_into('>4I',rom,0x1078,call(0x800004c0),0,0x0000000d,0)
    assert extend_startup_trap(path,rom) != named_entry
    entry, main, *_ = segments_from_config(path)
    boundary = 0x1080 if named_entry else 0x1088
    assert entry.rom_end == main.rom_start == boundary
    assert main.vram == boundary+0x7ffff400


@pytest.mark.parametrize('case', ['valid', 'named_trap', 'pointer', 'branch', 'other_helper', 'bad_target'])
def test_startup_trap_before_cp0_helper_preserves_its_entry(tmp_path, case):
    from decompnet.consoles.n64.boot_mapping import extend_startup_trap, preserved_startup_trap

    path, rom, _, _ = layout(tmp_path)
    image = bytearray(rom)
    at = 0x1080
    vram = at+0x7ffff400
    target = vram if case=='named_trap' else vram+0x38 if case!='bad_target' else vram+0x200
    call = 0x0c000000 | ((target >> 2) & 0x3ffffff)
    struct.pack_into('>4I', image, at-8, call, 0, 0x0001008d, 0)
    struct.pack_into('>4I', image, at+8, 0x40849000, 0x40809800,
                     0x03e00008 if case!='other_helper' else 0x03e00009, 0)
    if case=='pointer':struct.pack_into('>I', image, 0x1010, vram+4)
    if case=='branch':struct.pack_into('>I', image, at+28, 0x08000000 | ((vram >> 2) & 0x3ffffff))
    assert extend_startup_trap(path, image, log=lambda *_:None) == (case=='valid')
    main = segments_from_config(path)[1]
    assert main.rom_start == at+(8 if case=='valid' else 0)
    if case=='valid':
        cfg = yaml.safe_load(path.read_text())
        assert preserved_startup_trap(cfg,image,at,vram,4)
        assert not preserved_startup_trap(cfg,image,at,vram,8)


@pytest.mark.parametrize('case', ['valid', 'other_load', 'partial_store', 'zero_dest', 'not_load', 'named', 'pointer', 'branch', 'no_rsp'])
def test_startup_trap_before_verified_graphics_bootstrap(tmp_path, monkeypatch, case):
    from decompnet.consoles.n64 import rsp_prefix
    from decompnet.consoles.n64.boot_mapping import extend_startup_trap, preserved_startup_trap

    path, rom, _, _ = layout(tmp_path)
    image = bytearray(rom);at=0x1080;vram=at+0x7ffff400
    target = vram if case=='named' else vram+0x100
    word = {'other_load':0x8c13010c, 'partial_store':0xa9f0effb, 'zero_dest':0x8c000000,
            'not_load':0x0c000000}.get(case,0x8c430760)
    struct.pack_into('>4I',image,at-8,0x0c000000 | ((target>>2)&0x3ffffff),0,0x0001008d,word)
    if case=='pointer':struct.pack_into('>I',image,0x1010,vram+4)
    if case=='branch':struct.pack_into('>I',image,at+28,0x08000000 | ((vram>>2)&0x3ffffff))
    monkeypatch.setattr(rsp_prefix,'graphics_spans',lambda _:[(at+8,at+0x100)] if case!='no_rsp' else [])
    assert extend_startup_trap(path,image,log=lambda *_:None) == (case in ('valid','other_load','partial_store'))
    if case in ('valid','other_load','partial_store'):
        cfg=yaml.safe_load(path.read_text())
        assert preserved_startup_trap(cfg,image,at,vram,8)
        assert not preserved_startup_trap(cfg,image,at,vram,4)


@pytest.mark.parametrize('referenced', [False, True])
def test_boot_data_terminator_precedes_a_called_aligned_frame(tmp_path, referenced):
    from decompnet.consoles.n64.boot_mapping import extend_startup_data

    path, rom, _, _ = layout(tmp_path)
    cfg = yaml.safe_load(path.read_text())
    entry, main = cfg['segments'][:2]
    entry['subsegments'].append([0x1020, 'data'])
    at, address = 0x107c, 0x8000047c
    main.update(start=at, vram=address, subsegments=[[at, 'c', 'main']])
    path.write_text(yaml.safe_dump(cfg))
    image = bytearray(rom)
    target = address if referenced else address+4
    call = 0x0c000000 | ((target >> 2) & 0x3ffffff)
    struct.pack_into('>8I', image, at, 0x41424300, 0x27bdffe8, 0xafbf0014,
                     call, 0, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    assert extend_startup_data(path, image) != referenced
    assert segments_from_config(path)[0].rom_end == at+(0 if referenced else 4)


@pytest.mark.parametrize('case', ['valid', 'not_called', 'called_word', 'pointer', 'no_string', 'open_body'])
def test_boot_string_ending_before_called_frame_keeps_its_trailing_word(tmp_path, case):
    from decompnet.consoles.n64.boot_mapping import extend_startup_data

    path, rom, _, _ = layout(tmp_path)
    cfg = yaml.safe_load(path.read_text())
    entry, main = cfg['segments'][:2]
    entry['subsegments'].append([0x1020, 'data'])
    at, address = 0x107c, 0x8000047c
    main.update(start=at, vram=address, subsegments=[[at, 'c', 'main']])
    path.write_text(yaml.safe_dump(cfg))
    image = bytearray(rom)
    target = address if case == 'called_word' else address+4
    call = 0 if case == 'not_called' else 0x0c000000 | ((target >> 2) & 0x3ffffff)
    struct.pack_into('>I', image, 0x1000, call)
    image[at-8:at] = b'    \0ABC' if case != 'no_string' else bytes(8)
    struct.pack_into('>8I', image, at, 0x44454647, 0x27bdffe8, 0xafbf0014,
                     0, 0, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    if case == 'pointer':
        struct.pack_into('>I', image, 0x1100, address)
    if case == 'open_body':
        struct.pack_into('>I', image, at+24, 0)
    assert extend_startup_data(path, image) == (case == 'valid')
    assert segments_from_config(path)[0].rom_end == at+(4 if case == 'valid' else 0)


@pytest.mark.parametrize('case', ['closed', 'discovered', 'uncalled', 'unclosed', 'aligned_pointer'])
def test_unaligned_address_bytes_inside_called_code_do_not_hide_boot_data(tmp_path, case):
    from decompnet.consoles.n64.boot_mapping import extend_startup_data

    path, rom, _, _ = layout(tmp_path)
    cfg = yaml.safe_load(path.read_text())
    entry, main = cfg['segments'][:2]
    entry['subsegments'].append([0x1020, 'data'])
    at, address = 0x103c, 0x8030003c
    entry['vram'] = 0x80300000
    main.update(start=at, vram=address, subsegments=[[at, 'c', 'main']])
    start = (len(rom)+3) & ~3
    code_address = 0x80200000
    cfg['segments'][-1] = ({'type': 'bin', 'start': start} if case == 'discovered' else
                           {'name': 'checked', 'type': 'code', 'start': start, 'vram': code_address,
                            'subsegments': [[start, 'c', 'checked']]})
    cfg['segments'].append([start+0x40])
    path.write_text(yaml.safe_dump(cfg))
    image = bytearray(rom + bytes(start+0x40-len(rom)))
    struct.pack_into('>I', image, 0x1000, 0x0c000000 | (((address+4) >> 2) & 0x3ffffff))
    image[at-8:at] = b'    \0ABC'
    struct.pack_into('>8I', image, at, 0x44454647, 0x27bdffe8, 0xafbf0014,
                     0, 0, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    call = 0 if case == 'uncalled' else 0x0c000000 | (((code_address+8) >> 2) & 0x3ffffff)
    struct.pack_into('>10I', image, start, call, 0, 0x27bdffe8, 0xafbf0014,
                     0x44803000, 0x3c028000, 0x8fbf0014,
                     0 if case == 'unclosed' else 0x03e00008, 0x27bd0018, 0)
    if case == 'aligned_pointer':
        struct.pack_into('>I', image, start+0x38, address)
    found = [(start, start+0x40, code_address)] if case == 'discovered' else []
    assert extend_startup_data(path, image, found=found) == (case in ('closed', 'discovered'))


@pytest.mark.parametrize('trap', [0, 0x0000000d])
def test_version_stamp_is_read_only_data_when_it_follows_the_boot_trap(tmp_path, trap):
    from decompnet.consoles.n64.boot_mapping import mark_boot_version
    from decompnet.rom.split import code_ranges

    path, rom, _, _ = layout(tmp_path)
    cfg = yaml.safe_load(path.read_text())
    _, main, data, *_ = cfg['segments']
    at = 0x1014
    main.update(start=at, vram=0x80000414, subsegments=[[at,'c','main']])
    data['start'] = at+12
    path.write_text(yaml.safe_dump(cfg))
    image = bytearray(rom)
    struct.pack_into('>3I', image, at-12, 0x0c000400, 0, trap)
    stamp = b'Version date 1/7/2000 02:03:04\0'
    image[at:at+len(stamp)] = stamp
    assert mark_boot_version(path, image) == bool(trap)
    assert all(lo != at for lo,_,_ in code_ranges(path)) == bool(trap)


@pytest.mark.parametrize('referenced', [False, True])
def test_startup_trap_and_printable_descriptor_precede_called_frame(tmp_path, referenced):
    from decompnet.consoles.n64.boot_mapping import extend_startup_trap

    path, rom, _, _ = layout(tmp_path)
    rom = bytearray(rom)
    target = 0x80000480 if referenced else 0x80000488
    call = lambda address: 0x0c000000 | (address >> 2) & 0x3ffffff
    struct.pack_into('>4I', rom, 0x1078, call(target), 0, 0x0001008d, 0x20696e74)
    struct.pack_into('>I', rom, 0x1088, 0x27bdffe8)
    assert extend_startup_trap(path, rom, log=lambda _: None) != referenced
    entry, main, *_ = segments_from_config(path)
    assert entry.rom_end == main.rom_start == (0x1080 if referenced else 0x1088)


@pytest.mark.parametrize('verified_audio', [True, False])
def test_startup_trap_before_rsp_boot_is_kept_with_entry(tmp_path, verified_audio):
    from decompnet.consoles.n64.boot_mapping import extend_startup_trap
    from decompnet.consoles.n64.port import RSPBOOT

    at, boot = 0x1088, 0x1090
    image = bytearray(boot + 0xd0 + 0x1000)
    struct.pack_into('>4I', image, at - 8, 0x0c001400, 0, 0x0001008d, 0)
    image[boot:boot + len(RSPBOOT)] = RSPBOOT
    image[boot + 0xd0:boot + 0xe0] = bytes.fromhex('2018036020170f908c3c00308c3b0034')
    if verified_audio:
        for i in range(64):
            struct.pack_into('>I', image, boot + 0x100 + 4 * i, 0x4a000000)
        for i in range(3):
            struct.pack_into('>I', image, boot + 0x200 + 4 * i, 0x09000400 + i)
    path = tmp_path / 'game.yaml'
    path.write_text(yaml.safe_dump({'segments': [
        {'name': 'entry', 'type': 'code', 'start': 0x1000, 'vram': 0x80000400,
         'subsegments': [[0x1000, 'hasm']]},
        {'name': 'main', 'type': 'code', 'start': at, 'vram': 0x80000488,
         'follows_vram': 'entry', 'subsegments': [[at, 'c', 'main']]},
        {'type': 'bin', 'start': boot + 0x180}, [len(image)],
    ]}, sort_keys=False))
    assert extend_startup_trap(path, image, log=lambda _: None) == verified_audio
    entry, main, *_ = segments_from_config(path)
    assert entry.rom_end == main.rom_start == (boot if verified_audio else at)


@pytest.mark.parametrize('invalid', ['none', 'called_word', 'branched_word', 'wrong_target', 'not_text', 'no_trap'])
def test_printable_word_after_boot_trap_precedes_called_frame(tmp_path, invalid):
    from decompnet.consoles.n64.boot_mapping import extend_startup_descriptor

    path, rom, _, _ = layout(tmp_path)
    rom = bytearray(rom)
    call = lambda address: 0x0c000000 | (address >> 2) & 0x3ffffff
    target = 0x80000480 if invalid == 'wrong_target' else 0x80000484
    struct.pack_into('>3I', rom, 0x1074, call(target), 0, 0 if invalid == 'no_trap' else 0x0001008d)
    rom[0x1080:0x1084] = b'\x00xxx' if invalid == 'not_text' else b'next'
    struct.pack_into('>I', rom, 0x1084, 0x27bdffe8)
    if invalid == 'called_word':
        struct.pack_into('>I',rom,0x1000,call(0x80000480))
    if invalid == 'branched_word':
        struct.pack_into('>I',rom,0x1000,0x1000001f)
    assert extend_startup_descriptor(path,rom,log=lambda _:None) == (invalid == 'none')
    entry, main, *_ = segments_from_config(path)
    assert entry.rom_end == main.rom_start == (0x1084 if invalid == 'none' else 0x1080)


@pytest.mark.parametrize('case', ['valid', 'named_trap', 'pointer', 'branch', 'bad_table', 'bad_text'])
def test_startup_trap_before_code_pointer_table(tmp_path, case):
    from decompnet.consoles.n64.boot_mapping import extend_startup_trap, preserved_startup_trap

    path, rom, _, _ = layout(tmp_path)
    image = bytearray(rom);at=0x1080;vram=at+0x7ffff400
    target = vram if case == 'named_trap' else vram+0x100
    call = 0x0c000000 | ((target >> 2) & 0x3ffffff)
    struct.pack_into('>4I', image, at-8, call, 0, 0x0001008d, 0)
    entries = [vram+0x100, vram+0x104, vram+0x108, vram+0x10c]
    if case == 'bad_table':entries[2] = 0x12345678
    struct.pack_into('>4I', image, at+8, *entries)
    image[at+24:at+37] = b'folder/file\0\0' if case != 'bad_text' else bytes(13)
    if case == 'pointer':struct.pack_into('>I', image, 0x1010, vram+4)
    if case == 'branch':struct.pack_into('>I', image, at+48, 0x08000000 | ((vram >> 2) & 0x3ffffff))
    assert extend_startup_trap(path, image, log=lambda *_: None) == (case == 'valid')
    if case == 'valid':
        cfg = yaml.safe_load(path.read_text())
        assert preserved_startup_trap(cfg, image, at, vram, 4)


@pytest.mark.parametrize('case', ['valid', 'named_pointer', 'direct', 'materialized', 'found_direct',
                                  'nonzero', 'not_trap', 'not_stubs', 'entry_data', 'unaligned', 'found_overlap', 'bss'])
def test_post_trap_nop_stays_in_boot_before_unreferenced_return_stubs(tmp_path, case):
    from decompnet.consoles.n64.boot_mapping import extend_startup_trap_nop, preserved_startup_trap_nop

    path, old, _, _ = layout(tmp_path)
    cfg = yaml.safe_load(path.read_text())
    entry, main = cfg['segments'][:2]
    at, address = 0x103c, 0x8000043c
    main.update(start=at, vram=address, subsegments=[[at, 'c', 'main']])
    if case == 'entry_data':
        entry['subsegments'].append([0x1020, 'data'])
    if case == 'bss':
        main['bss_size'] = 16
    if case == 'unaligned':
        main['vram'] += 4
    image = bytearray(old)
    struct.pack_into('>12I', image, at-12, 0x0c000a60, 0, 0x0001008d, 0,
                     *([0x03e00008, 0]*4))
    if case == 'named_pointer':
        struct.pack_into('>I', image, 0x1090, address)
    if case == 'direct':
        struct.pack_into('>I', image, 0x1090, 0x0c000000 | ((address >> 2) & 0x3ffffff))
    if case == 'materialized':
        struct.pack_into('>2I', image, 0x1090, 0x3c088000, 0x3508043c)
    if case == 'found_direct':
        start = len(image)
        image.extend(struct.pack('>2I', 0x0c000000 | ((address >> 2) & 0x3ffffff), 0))
        found = [(start, start+8, 0x80100000)]
    elif case == 'found_overlap':
        start = len(image)
        image.extend(bytes(8))
        found = [(start, start+8, address)]
    else:
        found = []
    if case == 'nonzero':
        struct.pack_into('>I', image, at, 0x24020001)
    if case == 'not_trap':
        struct.pack_into('>I', image, at-4, 0)
    if case == 'not_stubs':
        struct.pack_into('>I', image, at+4, 0x24020001)
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    assert extend_startup_trap_nop(path, bytes(image), log=lambda _: None, found=found) == (case == 'valid')
    result = yaml.safe_load(path.read_text())['segments'][1]
    assert result['start'] == at + (4 if case == 'valid' else 0)
    if case == 'valid':
        updated = yaml.safe_load(path.read_text())
        assert preserved_startup_trap_nop(updated, bytes(image), at, address, 4)
        updated['segments'][1]['subsegments'].append([at + 12, 'c', 'next'])
        assert preserved_startup_trap_nop(updated, bytes(image), at, address, 4)
        assert not preserved_startup_trap_nop(updated, bytes(image), at, address, 8)
        struct.pack_into('>I', image, 0x1090, address)
        assert not preserved_startup_trap_nop(updated, bytes(image), at, address, 4)


def _resident_data_layout(tmp_path, *, references=6, gap=0, follows='main', frame=False):
    """entry, a 12-byte version stamp, then 0x400 bytes of `bin` that follows it and code that builds addresses there."""
    data_at, code_at = 0x1020, 0x1420 + gap
    vram = 0x80000420
    code = b''
    for i in range(references):  # lui at,%hi(D); addiu at,at,%lo(D)
        target = vram + 0x40 * i
        code += struct.pack('>2I', 0x3c010000 | ((target + 0x8000) >> 16), 0x24210000 | (target & 0xffff))
    code += struct.pack('>2I', 0x03e00008, 0)
    rom = bytearray(bytes(code_at) + code + bytes(0x40))
    if frame:  # addiu sp,sp,-0x18: a function the import missed
        struct.pack_into('>I', rom, data_at + 0x100, 0x27bdffe8)
    rom = bytes(rom)
    cfg = {'options': {'platform': 'n64'}, 'segments': [
        {'name': 'entry', 'type': 'code', 'start': 0x1000, 'vram': 0x80000400, 'subsegments': [[0x1000, 'hasm']]},
        {'name': 'main', 'type': 'code', 'start': 0x1014, 'vram': 0x80000414, 'follows_vram': 'entry',
         'subsegments': [[0x1014, 'rodata', 'boot_version']]},
        {'type': 'bin', 'start': data_at, 'follows_vram': follows},
        {'name': 'code_80000820', 'type': 'code', 'start': code_at, 'vram': 0x80000820,
         'subsegments': [[code_at, 'c', 'code_80000820']]}, [len(rom)]]}
    path = tmp_path / 'game.yaml'
    path.write_text(yaml.safe_dump(cfg, sort_keys=False))
    return path, rom


def test_raw_bytes_between_the_boot_stamp_and_the_code_are_mapped_as_its_data(tmp_path):
    # An N64 puzzle game's 0.5 MB of tables sat in a `bin` after its version stamp with no address: 93 unknown regions.
    from decompnet.consoles.n64.boot_mapping import map_resident_data

    path, rom = _resident_data_layout(tmp_path)
    assert map_resident_data(path, rom, log=lambda _: None)
    data = next(s for s in segments_from_config(path) if s.name == 'data_80000420')
    assert (data.rom_start, data.rom_end, data.vram) == (0x1020, 0x1420, 0x80000420)
    row = next(r for r in yaml.safe_load(path.read_text())['segments'] if isinstance(r, dict)
               and r.get('name') == 'data_80000420')
    assert row['subsegments'] == [[0x1020, 'data', 'data_80000420']]
    assert not map_resident_data(path, rom, log=lambda _: None)


@pytest.mark.parametrize('case', ['unreferenced', 'another offset', 'unknown parent', 'missed code'])
def test_raw_bytes_the_code_does_not_prove_loaded_stay_raw(tmp_path, case):
    from decompnet.consoles.n64.boot_mapping import map_resident_data

    path, rom = _resident_data_layout(tmp_path, references=2 if case == 'unreferenced' else 6,
                                      gap=0x10 if case == 'another offset' else 0,
                                      follows='nothing' if case == 'unknown parent' else 'main',
                                      frame=case == 'missed code')
    assert not map_resident_data(path, rom, log=lambda _: None)
