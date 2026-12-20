"""A function the split missed, read from its bytes at an address a person or agent names (rom/split.function_at).

A packed N64 shooter had a 0x120-byte leaf right after another function's end that nothing calls directly: neither the
split nor the missed-function search found it, and split_function past a MIPS function's end had nothing to add."""
import struct

from decompnet import consoles
from decompnet.rom import split

VRAM = 0x80001000


def words(*values):
    return struct.pack(f'>{len(values)}I', *values)


# beq a0, zero, +2 ; nop ; addiu v0, zero, 1 ; jr ra ; nop  -- a return past the branch's target ends it
LEAF = words(0x10800002, 0, 0x24020001, 0x03E00008, 0, 0x24020002)


def test_a_missed_leaf_ends_at_its_return_past_every_branch():
    # The branch lands past the first return (at 0x14): that return does not end the function.
    early = words(0x10800004, 0, 0x03E00008, 0, 0x24020001, 0x03E00008, 0)
    fn = split.function_at(early + bytes(8), 0, VRAM, VRAM + 0x100, 'leaf', 'main')
    assert (fn.vram, fn.rom, fn.size, fn.segment) == (VRAM, 0, len(early), 'main')
    assert fn.lines[-2].mnemonic == 'jr' and VRAM + 0x14 in fn.labels
    # Up to the limit with no return, or a word that is no instruction: not a function.
    assert split.function_at(LEAF, 0, VRAM, VRAM + 12, 'leaf', 'main') is None
    assert split.function_at(words(0x75382020) + LEAF, 0, VRAM, VRAM + 0x100, 'leaf', 'main') is None


def test_splat_consoles_read_it_and_others_keep_their_own():
    image = bytes(16) + LEAF
    fn = consoles.get('n64').function_at(image, VRAM, VRAM + 0x100, 'leaf', rom_offset=16, segment='main')
    assert (fn.rom, fn.size) == (16, 20)
    # Without its ROM offset there is nothing to read.
    assert consoles.get('n64').function_at(image, VRAM, VRAM + 0x100, 'leaf') is None
