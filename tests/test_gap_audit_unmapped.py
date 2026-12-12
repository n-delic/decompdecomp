"""The gap audit's calls into no loaded segment, their ROM placement, and KSEG1 function pointers."""
import struct

from decompnet.app import code_coverage
from decompnet.arch.mips_gaps import audit

FRAME, POP, JR_RA, NOP = 0x27BDFFE8, 0x27BD0018, 0x03E00008, 0


def _put(image, at, *words):
    image[at:at+4*len(words)] = struct.pack(f'>{len(words)}I', *words)


def _leaf(image, at):
    _put(image, at, FRAME, NOP, NOP, JR_RA, POP)


def _image(targets, *, data_words=()):
    image = bytearray(0x4000)
    # one known function at ROM 0x1000 (0x80001000) calling every target, then returning
    calls = [w for t in targets for w in (0x0C000000 | ((t & 0x0FFFFFFF) >> 2), NOP)]
    _put(image, 0x1000, FRAME, *calls, JR_RA, POP)
    size = 4 * (3 + len(calls))
    for at, word in data_words:
        _put(image, at, word)
    return image, [dict(rom_start=0x1000, rom_end=0x1100, vram=0x80001000)], \
        [dict(name='caller', rom=0x1000, vram=0x80001000, size=size)]


def test_calls_into_no_segment_are_counted_and_placed_on_their_frames():
    offsets = [0x2000, 0x2100, 0x2240, 0x2400, 0x2800]
    targets = [0x80200000 + o - 0x2000 for o in offsets]
    image, segments, functions = _image(targets)
    for at in offsets:
        _leaf(image, at)
    result = audit(bytes(image), segments, functions)
    assert result['unmapped_calls'] == 5 and result['unmapped_examples'] == targets
    [place] = result['unmapped_placements']
    # the raw gap after the segment, loaded where the calls land on its frames
    assert place['rom_start'] == 0x1100 and place['vram'] == 0x80200000 + 0x1100 - 0x2000
    assert place['landed'] == 5 and place['calls'] == 5


def test_too_few_or_scattered_calls_place_nothing():
    image, segments, functions = _image([0x80200000, 0x80200100, 0x80200240])
    for at in (0x2000, 0x2100, 0x2240):
        _leaf(image, at)
    result = audit(bytes(image), segments, functions)
    assert result['unmapped_calls'] == 3 and result['unmapped_placements'] == []   # under PLACE_MIN_VOTES


def test_unmapped_calls_make_the_function_list_incomplete():
    assert code_coverage.verdict({'called': 0, 'frames': 0, 'closed_bytes': 0, 'unmapped': 3}, 100, 10**6)['state'] \
        == 'incomplete'
    # scans recorded before the count existed still get a verdict
    assert code_coverage.verdict({'called': 0, 'frames': 0, 'closed_bytes': 0}, 100, 10**6)['state'] == 'complete'


def test_a_kseg1_pointer_finds_the_same_function_as_its_kseg0_address():
    image, segments, functions = _image([], data_words=[(0x3000, 0xA0001200)])
    _leaf(image, 0x1200)
    found = [r for r in audit(bytes(image), segments, functions)['candidates']
             if r['evidence'] == 'possible function-pointer reference']
    assert [(r['rom_offset'], r['vram']) for r in found] == [(0x1200, 0x80001200)]
    assert found[0]['pointer_references'] == [{'rom_offset': 0x3000, 'value': 0xA0001200}]
