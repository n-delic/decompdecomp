"""Synthetic programs packed as chunked RNC streams that the resident code names."""

import struct

import yaml

from decompnet.consoles.n64 import bitstream_overlays, chunked_programs
from tests.test_n64_bitstream_overlays import OVERLAY_VRAM, RESIDENT, RESIDENT_VRAM, overlay

STREAM = 0x4000


class _Bits:
    """RNC method 1's bit writer: 16-bit little-endian words, least significant bit first."""

    def __init__(self):
        self.data, self.bit, self.word = bytearray(), 16, 0

    def put(self, value, count):
        for bit in range(count):
            if self.bit == 16:
                self.word, self.bit = len(self.data), 0
                self.data += b'\0\0'
            self.data[self.word + self.bit // 8] |= ((value >> bit) & 1) << (self.bit % 8)
            self.bit += 1

    def tree(self, lengths):
        self.put(len(lengths), 5)
        for length in lengths:
            self.put(length, 4)


def _literals(output):
    """One method-1 stream that stores `output` as a single literal run."""
    n = len(output)
    symbol = n.bit_length()
    bits = _Bits()
    bits.put(0, 2)
    bits.tree([0] * symbol + [1])
    bits.tree([])
    bits.tree([])
    bits.put(1, 16)
    bits.put(0, 1)
    bits.put(n - (1 << (symbol - 1)), symbol - 1)
    return bytes(bits.data) + output


def chunked(output, chunk_bytes=0x1000, tail=b'relocations'):
    chunks = [_literals(output[at:at+chunk_bytes]) for at in range(0, len(output), chunk_bytes)]
    payload = b''.join(chunk + bytes(len(chunk) & 1) for chunk in chunks) + tail
    return struct.pack(f'>4sIIHHBB{len(chunks)}H', b'RNC\x81', len(output), len(payload), len(chunks), 0,
                       len(chunks) + 1, 0, *map(len, chunks)) + payload


def rom(program, named=True):
    """Resident code that stores the stream's ROM address in a record, as a boot loader does, and the stream."""
    image = bytearray(STREAM)
    value = STREAM if named else STREAM + 0x100
    words = [0x3c040000 | value >> 16, 0x34840000 | value & 0xffff, 0x3c028000, 0xac44031c, 0x03e00008, 0]
    code = struct.pack(f'>{len(words)}I', *words)
    image[RESIDENT:RESIDENT+len(code)] = code
    image += chunked(program)
    image += bytes(-len(image) % 16 + 64)
    return bytes(image), [(RESIDENT, RESIDENT+len(code), RESIDENT_VRAM)]


def test_a_program_the_resident_code_names_is_found_where_its_calls_land():
    code, data = overlay()
    image, taken = rom(code+data)
    assert set(chunked_programs.streams(image)) == {STREAM}
    (offset, stored, vram, decoded, text, memory), = chunked_programs.find(image, taken)
    assert (offset, vram, decoded, text, memory) == (STREAM, OVERLAY_VRAM, code+data, len(code), len(code+data))
    assert stored == len(chunked(code+data))
    # A stream nobody names stays out, and so does one whose bytes are no program.
    assert not chunked_programs.find(rom(code+data, named=False)[0], taken)
    assert not chunked_programs.find(rom(bytes(len(code))+data)[0], taken)


def test_a_program_replaces_the_loader_it_covers_but_not_code_it_only_overlaps(tmp_path):
    code, data = overlay()
    image, taken = rom(code+data)
    found = chunked_programs.find(image, taken)

    def add(loader_vram, length):
        config = tmp_path/'game.yaml'
        config.write_text(yaml.safe_dump({'options': {'target_path': 'game.z64'}, 'segments': [
            {'name': 'main', 'type': 'code', 'start': RESIDENT, 'vram': RESIDENT_VRAM, 'subsegments': [[RESIDENT, 'asm']]},
            {'name': 'loader', 'type': 'code', 'start': 0x2000, 'vram': loader_vram, 'subsegments': [[0x2000, 'asm']]},
            {'type': 'bin', 'start': 0x2000+length}, [len(image)]]}), encoding='utf-8')
        result = bitstream_overlays.add(config, tmp_path, 'game.z64', image, found, lambda *_: None,
                                        prefix='packed_program', exclusive='chunked_programs', replaces=True)
        return result, yaml.safe_load(config.read_text(encoding='utf-8'))

    result, cfg = add(OVERLAY_VRAM+0x40, 0x100)
    loader, program = cfg['segments'][1], cfg['segments'][3]
    assert result and program['name'] == f'packed_program_{STREAM:X}' and program['vram'] == OVERLAY_VRAM
    assert loader['exclusive_ram_id'] == program['exclusive_ram_id'] == 'chunked_programs'
    assert 'exclusive_ram_id' not in cfg['segments'][0]
    # Code that runs past the program's end is not a loader it replaces.
    assert add(OVERLAY_VRAM+len(code), 0x1000)[0] is None
