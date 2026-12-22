"""A third overlay between two others, placed by the calls into it (a toy-car racer's menu code)."""
import struct
from types import SimpleNamespace

from decompnet.consoles.n64 import code


def words(*values):
    return struct.pack(f'>{len(values)}I', *values)


def jal(target):
    return 0x0C000000 | (target >> 2 & 0x3FFFFFF)


FRAME, RETURN = 0x27BDFFE8, 0x03E00008
BASE = 0x80123000


# Irregular, as functions are: evenly spaced ones fit many offsets about equally well.
STARTS = [0, 0x30, 0x90, 0x140, 0x250, 0x3C0, 0x5A0, 0x810]


def image(calls):
    main = b''.join(words(jal(BASE + 0x1000 + at), 0) for at in STARTS[:calls]).ljust(0x1000, b'\0')
    gap = bytearray(0x1000)
    for at in STARTS:
        gap[at:at+16] = words(FRAME, 0xAFBF0010, RETURN, 0x27BD0018)
    gap = bytes(gap)
    after = words(RETURN, 0).ljust(0x1000, b'\0')
    return main + gap + after


SPANS = [(0, 0x1000, 0x80000000), (0x2000, 0x3000, 0x80200000)]


def test_calls_from_another_mapping_place_the_gap():
    assert code.called_gaps(image(8), SPANS) == [(0x1000, 0x2000, BASE + 0x1000)]


def test_too_few_calls_leave_the_gap_alone():
    assert code.called_gaps(image(code.MIN_CALLED_FRAMES - 1), SPANS) == []


def test_a_new_overlay_past_the_slots_gets_one_of_its_own():
    main = SimpleNamespace(rom_start=0, rom_end=0x1000, vram=0x80000000, exclusive_ram_id=None)
    slot = SimpleNamespace(rom_start=0x2000, rom_end=0x3000, vram=0x80100000, exclusive_ram_id='a')
    body = (0x4000, 0x4100, 0x80200000)
    assert code._slots_past_overlays([main, slot], [body]) == {0x4000: 'inferred_slot_4000'}
    assert code._slots_past_overlays([main], [body]) == {}
    assert code._slots_past_overlays([main, slot], [(0x1000, 0x1100, 0x80001000)]) == {}
