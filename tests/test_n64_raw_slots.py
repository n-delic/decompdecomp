import struct

import yaml

from decompnet.consoles.n64 import raw_slots


def cartridge(*, reference=True, incompatible=False):
    image = bytearray(1024)
    if reference:
        words = (0x3c028000,0x245e0180,0x00101880,0x00701821,0x00031880,
                 0x8c740000,0x8c650008,0x8c46000c,0x8c720004)
        struct.pack_into('>9I',image,0,*words)
    slot = 0x80100000
    struct.pack_into('>10I',image,0x180,slot,slot+0x200,0xb0000200,0xb0000280,0xb0000240,
                     slot+4*incompatible,slot+0x200,0xb0000280,0xb0000300,0xb0000300)
    for offset in (0x204,0x284):
        struct.pack_into('>I',image,offset,0x03e00008)
    return bytes(image)


def test_resident_code_establishes_shared_raw_bank_directory():
    mapping = [(0,128,0x80000000)]
    assert raw_slots.read(cartridge(),mapping) == [
        raw_slots.Slot(0x200,0x280,0x80100000),
        raw_slots.Slot(0x280,0x300,0x80100000),
    ]
    assert raw_slots.read(cartridge(reference=False),mapping) == []
    assert raw_slots.read(cartridge(incompatible=True),mapping) == []


def test_scoped_bank_parts_keep_their_physical_ranges(tmp_path):
    image = cartridge()
    config = tmp_path/'layout.yaml'
    config.write_text(yaml.safe_dump({'segments': [
        dict(name='main',type='code',start=0,vram=0x80000000,subsegments=[[0,'c','main']]),
        dict(type='bin',start=128),[len(image)],
    ]}))
    slots = raw_slots.read(image,[(0,128,0x80000000)])
    seen = [(0x200,0x220,0x80200000),(0x228,0x238,0x80200028),
            (0x280,0x2a0,0x80300000),(0x2f8,0x310,0x80300078)]
    assert raw_slots.add(config,image,seen,slots,lambda _: None)
    rows = yaml.safe_load(config.read_text())['segments']
    banks = [row for row in rows if isinstance(row,dict) and row.get('name','').startswith('raw_slot_')]
    assert len(banks) == 2 and banks[0]['vram'] == banks[1]['vram'] == 0x80100000
    assert banks[0]['exclusive_ram_id'] == banks[1]['exclusive_ram_id']
    assert banks[0]['symbol_name_format'] != banks[1]['symbol_name_format']
    assert banks[0]['subsegments'][1] == [0x220,'bin','raw_slot_00_gap_1']
    high = next(row for row in rows if isinstance(row,dict) and row['start'] == 0x300)
    assert high['vram'] == 0x80300080 and high['exclusive_ram_id'] != banks[0]['exclusive_ram_id']


def test_only_native_graphics_fields_count_as_non_pointer_words():
    from decompnet.consoles.n64.packed_pointers import is_data

    # The word at 16 is a token mask whose first bit emits one literal.
    yay = struct.pack('>4s4I',b'Yay0',1,20,20,0x8000100c)+b'A'
    assert is_data(yay,16)
    assert not is_data(yay[:-1],16)
    assert not is_data(yay,12)

    gbi = struct.pack('>10I',0x01001002,0x80101000,0x01001004,0x80101010,
                      0x01001006,0x80101020,0x05000204,0,0xdf000000,0)
    assert is_data(gbi,12)
    damaged = gbi[:24]+bytes(16)
    assert not is_data(damaged,12)


def test_current_thread_dispatch_checks_the_target_and_the_same_global():
    from decompnet.rom.automatic_boundaries import calls_current_thread_dispatch
    from decompnet.rom.split import Segment

    words = [0]*54
    words[0],words[2],words[6] = 0x27bdffe0,0x00808021,0x16000004
    words[8],words[10],words[41],words[42] = 0x3c108007,0x8e10c620,0x3c028007,0x8c42c620
    words[43] = 0x16020003
    words[45] = 0x0c000400
    words[-2:] = [0x03e00008,0x27bd0020]
    start = 0x80002000
    segments = [Segment('caller',0,216,start)]
    assert calls_current_thread_dispatch(struct.pack('>54I',*words),start,0x80001000,segments,'big')
    assert not calls_current_thread_dispatch(struct.pack('>54I',*words),start,0x80001004,segments,'big')
    words[42] ^= 4
    assert not calls_current_thread_dispatch(struct.pack('>54I',*words),start,0x80001000,segments,'big')


def registered_cartridge(*, connected=True, last_start=0x300):
    image = bytearray(0x500)
    # The caller passes the directory to a helper that stores it in a global.
    struct.pack_into('>3I', image, 0, 0x3c048000, 0x24840180, 0x0c000010)
    struct.pack_into('>4I', image, 0x40, 0xafa40018, 0x8fae0018, 0x3c018002, 0xac2e0000)
    # The consumer scales the bank index by seven words and reads the bounds.
    struct.pack_into('>10I', image, 0x80, 0x000e78c0, 0x01ee7823, 0x000f7880, 0x3c188002,
                     0x8f180000 if connected else 0x8f180004, 0x8f080000, 0x8f080004,
                     0x8f080008, 0x8f08000c, 0x8f080010)
    base = 0x80100000
    def row(offset, start, end):
        struct.pack_into('>7I', image, offset, start, end, base, base+end-start, base+end-start+16, 0, 0)
        struct.pack_into('>I', image, start, 0x03e00008)

    row(0x180, 0x200, 0x280)
    row(0x1b8, last_start, 0x380)
    row(0x1d4, 0x280, 0x300)
    return bytes(image)


def test_registered_overlay_directory_keeps_native_slot_indices_separate():
    mapping = [(0, 0x100, 0x80000000)]
    assert raw_slots.registered(registered_cartridge(), mapping) == [
        raw_slots.Slot(0x200, 0x280, 0x80100000),
        raw_slots.Slot(0x280, 0x300, 0x80100000),
        raw_slots.Slot(0x300, 0x380, 0x80100000),
    ]
    assert not raw_slots.registered(registered_cartridge(connected=False), mapping)
    assert not raw_slots.registered(registered_cartridge(last_start=0x310), mapping)


def test_current_thread_dispatch_accepts_the_short_scheduler_with_interrupt_restore():
    from decompnet.rom.automatic_boundaries import calls_current_thread_dispatch
    from decompnet.rom.split import Segment

    words = [0] * 51
    words[0], words[2], words[6] = 0x27bdffe0, 0x00808021, 0x16000004
    words[8:12] = [0x3c108007, 0x08000812, 0x8e10c620, 0x96030010]
    words[38:46] = [0x3c028007, 0x8c42c620, 0x16020003, 0, 0x0c000400, 0, 0x0c000800, 0x02202021]
    words[-2:] = [0x03e00008, 0x27bd0020]
    start = 0x80002000
    segments = [Segment('caller', 0, len(words)*4, start)]
    assert calls_current_thread_dispatch(struct.pack('>51I', *words), start, 0x80001000, segments, 'big')
    words[45] = 0
    assert not calls_current_thread_dispatch(struct.pack('>51I', *words), start, 0x80001000, segments, 'big')


def test_framed_function_after_a_found_one_in_a_directory_bank_is_recovered():
    """A bank read from its directory was mapped from the scan's own finds: a framed function right after the last
    found one stayed in a `bin` gap (bomberman-hero's overlay banks: 6 KB of functions as raw bytes)."""
    image = bytearray(cartridge())
    struct.pack_into('>6I',image,0x208,0x27bdffe8,0xafbf0014,0x00000000,0x8fbf0014,0x03e00008,0x27bd0018)
    slots = raw_slots.read(bytes(image),[(0,128,0x80000000)])
    found = [(0x200,0x208,0x80100000)]
    grown = raw_slots.recover_gaps(bytes(image),slots,found,[(0,128,0x80000000)],lambda _: None)
    assert (0x208,0x220,0x80100008) in grown and (0x200,0x208,0x80100000) in grown


def test_bolt_audio_payload_is_not_pointer_evidence():
    import struct

    from decompassets.n64 import bolt
    from decompnet.consoles.n64.packed_pointers import audio_payloads
    from decompnet.rom.automatic_boundaries import _discard_payload_pointers

    address = 0x80001000
    sample = address.to_bytes(4, 'big')+bytes(28)
    bank = b''.join(struct.pack('>BBHII', 2, 4, 22050, len(sample), 0)+sample for _ in range(3))
    header = b'BOLT'+bytes((1, 2, 3, 0, 4, 5, 100, 1))+bytes(4)
    root = bolt.ENTRY.pack(8, 0, 0, 1, len(bank), 32, 0)
    leaf = bolt.ENTRY.pack(8, 0, 0, 25, len(bank), 48, 1)
    image = header+root+leaf+bank
    spans = audio_payloads(image, [])
    assert len(spans) == 3
    assert _discard_payload_pointers({address}, image, 'big', spans) == set()
    # A separate literal pointer still protects the entry.
    with_pointer = image+address.to_bytes(4, 'big')
    assert _discard_payload_pointers({address}, with_pointer, 'big', spans) == {address}
    assert not audio_payloads(image[:-1], [])
    from types import SimpleNamespace
    code = SimpleNamespace(rom_start=spans[0][0], rom_end=spans[0][1])
    assert len(audio_payloads(image, [code])) == 2
    other_kind = header+root+bolt.ENTRY.pack(8, 0, 0, 18, len(bank), 48, 1)+bank
    assert not audio_payloads(other_kind, [])


def test_a_resident_call_to_a_shared_ram_address_does_not_reject_one_banks_body():
    """Banks sharing one RAM slot: resident code calling an address inside this bank's body may mean another bank
    (a level-overlay platformer lost whole functions, the first of each bank among them)."""
    from decompnet.consoles.n64.loader_code import complete

    image = bytearray(0x400)
    # Resident code calls 0x80100008, which is inside the bank's first function.
    struct.pack_into('>3I', image, 0x10, 0x0c040002, 0, 0x03e00008)
    struct.pack_into('>6I', image, 0x200, 0x27bdffe8, 0xafbf0014, 0, 0x8fbf0014, 0x03e00008, 0x27bd0018)
    resident = [(0, 0x100, 0x80000000)]
    bank = (0x200, 0x300, 0x80100000)
    rejected = complete(bytes(image), [], [bank], resident, lambda *_: None, entries=(bank[2],))
    accepted = complete(bytes(image), [], [bank], resident, lambda *_: None, entries=(bank[2],), shared_slot=True)
    assert not rejected
    assert accepted == [(0x200, 0x218, 0x80100000)]


def test_find_missed_functions_offers_only_bank_bodies_no_function_covers(monkeypatch):
    from types import SimpleNamespace

    from decompnet.consoles.n64 import code, level_overlay_table

    slot = raw_slots.Slot(0x400, 0x800, 0x80100000)
    monkeypatch.setattr(level_overlay_table, 'read', lambda *_, **__: [slot])
    monkeypatch.setattr(raw_slots, 'recover_registered', lambda *_: [(0x400, 0x440, 0x80100000),
                                                                     (0x440, 0x480, 0x80100040)])
    resident = SimpleNamespace(rom_start=0, rom_end=0x100, vram=0x80000000, exclusive_ram_id=None)
    known = [(0x400, 0x440, 0x80100000)]
    assert code._slot_bank_bodies(b'', [resident], known, print) == [(0x440, 0x480, 0x80100040)]
    assert code._slot_bank_bodies(b'', [], known, print) == []
