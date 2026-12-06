"""Only complete paired symbol records can explain a post-return fragment."""
from types import SimpleNamespace

import pytest

from decompnet.rom.automatic_boundaries import terminal_symbol_record
from decompnet.rom.split import Segment


def record(prefix):
    name = b'.123fake'
    return (prefix + bytes([len(name)]) + name + b'\x04.eos' + bytes(4)
            + b'\x96\x0d\x00\x09\x00\x04' + bytes(5) + bytes([len(name)]) + name + b'\x03end')


@pytest.mark.parametrize('prefix', [b'\x96\x66\x00\x00\x00\x20' + bytes(5), bytes(9)])
@pytest.mark.parametrize('case', ['valid', 'bad length', 'different name', 'not a return', 'overlap'])
def test_paired_symbol_record_after_return(prefix, case):
    raw = bytearray(record(prefix))
    if case == 'bad length':
        raw[len(prefix)] -= 1
    if case == 'different name':
        index = raw.rfind(b'.123fake')
        raw[index+1] = ord('4')
    rom = bytes(8) + bytes(raw)
    base = 0x80001000
    fn = SimpleNamespace(size=4, rom=8, vram=base+8,
                         lines=[SimpleNamespace(word=int.from_bytes(rom[8:12], 'big'))])
    before = SimpleNamespace(size=8, rom=0, vram=base,
                             lines=[SimpleNamespace(word=0 if case == 'not a return' else 0x03e00008),
                                    SimpleNamespace(word=0)])
    segments = [Segment('main', 0, 12, base)]
    if case == 'overlap':
        segments.append(Segment('other', 100, 104, base+8))
    assert terminal_symbol_record(fn, before, rom, 'big', segments) == (case == 'valid')
