"""Synthetic packed program overlays behind a decoded-size and memory-size header."""

import struct

import yaml

from decompnet.consoles.n64 import bitstream_overlays

RESIDENT, RESIDENT_VRAM = 0x1000, 0x80000400
OVERLAY_VRAM = 0x80100000


def overlay(functions=130, frame=0x18):
    """Functions that call the next one (so their calls place them) followed by a little data."""
    words = []
    for i in range(functions):
        target = OVERLAY_VRAM+32*((i+1) % functions)
        words += [0x27bd0000 | (-frame & 0xffff), 0xafbf0010, 0x0c000000 | (target >> 2) & 0x3ffffff, 0,
                  0x8fbf0010, 0x03e00008, 0x27bd0000 | frame, 0]
    return struct.pack(f'>{len(words)}I', *words), b'overlay data, not code'.ljust(64, b'\0')


def packed(data):
    """The codec's header (nine distance bits, eight length bits), every byte a literal, then the end marker."""
    bits = '00001001'+'00001000'+''.join('1'+format(byte, '08b') for byte in data)+'0'*10
    bits += '0'*(-len(bits) % 8)
    return int(bits, 2).to_bytes(len(bits)//8, 'big')


def resident(*loads):
    """A routine that calls the decoder (its own start) with (RAM address, stream address) for each load."""
    words = []
    for vram, stream in loads:
        words += [0x3c040000 | vram >> 16, 0x34840000 | vram & 0xffff,
                  0x3c050000 | stream >> 16, 0x34a50000 | stream & 0xffff,
                  0x0c000000 | (RESIDENT_VRAM >> 2) & 0x3ffffff, 0]
    words += [0x03e00008, 0]
    return struct.pack(f'>{len(words)}I', *words)


def rom(loads, blocks):
    """blocks: (code, data, memory size) packed one after another from 0x2000; loads: (RAM address, block index)."""
    image = bytearray(0x2000)
    streams = []
    for code, data, memory in blocks:
        image += bytes(-len(image) % 4)
        streams.append(len(image)+8)
        image += struct.pack('>II', len(code+data), memory)+packed(code+data)
    image += bytes(-len(image) % 4+64)
    code = resident(*((vram, streams[index]) for vram, index in loads))
    image[RESIDENT:RESIDENT+len(code)] = code
    return bytes(image), [(RESIDENT, RESIDENT+len(code), RESIDENT_VRAM)], streams


def test_two_overlays_the_loader_decodes_to_one_address_become_segments(tmp_path):
    first, second = overlay(), overlay(frame=0x20)
    image, taken, streams = rom([(OVERLAY_VRAM, 0), (OVERLAY_VRAM, 1)],
                                [(*first, 0x10000), (*second, len(second[0]+second[1]))])
    found = bitstream_overlays.find(image, taken)
    assert [(vram, data, text, memory) for _, _, vram, data, text, memory in found] == [
        (OVERLAY_VRAM, first[0]+first[1], len(first[0]), 0x10000),
        (OVERLAY_VRAM, second[0]+second[1], len(second[0]), len(second[0]+second[1]))]

    config = tmp_path/'game.yaml'
    config.write_text(yaml.safe_dump({'options': {'target_path': 'game.z64'}, 'segments': [
        {'name': 'main', 'type': 'code', 'start': RESIDENT, 'vram': RESIDENT_VRAM, 'subsegments': [[RESIDENT, 'asm']]},
        [len(image)]]}), encoding='utf-8')
    (tmp_path/'game.z64').write_bytes(image)
    result = bitstream_overlays.add(config, tmp_path, 'game.z64', image, found, lambda *_: None)
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    expanded = (tmp_path/result).read_bytes()
    assert cfg['options']['target_path'] == result and cfg['segments'][-1] == [len(expanded)]
    one, two = cfg['segments'][1:3]
    for segment, (code, data) in ((one, first), (two, second)):
        start = segment['start']
        assert segment['vram'] == OVERLAY_VRAM and segment['exclusive_ram_id'] == bitstream_overlays.EXCLUSIVE
        assert expanded[start:start+len(code+data)] == code+data
        assert segment['subsegments'] == [[start, 'c', segment['name']], [start+len(code), 'data', segment['name']]]
        assert segment['symbol_name_format'] == f"$VRAM_{segment['name']}"
    assert one['bss_size'] == 0x10000-len(first[0]+first[1]) and 'bss_size' not in two


def test_blocks_nobody_loads_or_loads_elsewhere_than_their_code_are_left_out():
    code, data = overlay()
    image, taken, _ = rom([], [(code, data, 0x10000)])
    assert not bitstream_overlays.find(image, taken)
    # The loader's address disagrees with where the overlay's own calls place it.
    image, taken, _ = rom([(OVERLAY_VRAM+0x100, 0)], [(code, data, 0x10000)])
    assert not bitstream_overlays.find(image, taken)
    # Data that merely decodes is no program.
    image, taken, _ = rom([(OVERLAY_VRAM, 0)], [(bytes(4096), data, 0x10000)])
    assert not bitstream_overlays.find(image, taken)


def test_an_overlay_whose_addresses_are_already_mapped_is_left_out(tmp_path):
    image, taken, _ = rom([(OVERLAY_VRAM, 0)], [(*overlay(), 0x10000)])
    found = bitstream_overlays.find(image, taken)
    config = tmp_path/'game.yaml'
    config.write_text(yaml.safe_dump({'options': {}, 'segments': [
        {'name': 'main', 'type': 'code', 'start': RESIDENT, 'vram': RESIDENT_VRAM, 'subsegments': [[RESIDENT, 'asm']]},
        {'name': 'seen', 'type': 'code', 'start': 0x2000, 'vram': OVERLAY_VRAM+0x40, 'subsegments': [[0x2000, 'asm']]},
        [len(image)]]}), encoding='utf-8')
    assert bitstream_overlays.add(config, tmp_path, 'game.z64', image, found, lambda *_: None) is None
