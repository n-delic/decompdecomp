"""The jump-table scans read a module's words one at a time.

Unpacking a whole region at once made a tuple of every word (~750k ints for one module) each time autopilot
drafted a function; the app's small-object arenas filled with them and stayed pinned, and it grew by gigabytes."""
import random
import struct
import tracemalloc

from decompnet.rom import split


def program(order):
    """A GCC-style indexed dispatch: lui t, addu, lw %lo, jr, among random words."""
    rng = random.Random(7)
    words = [rng.getrandbits(32) & 0x03ffffff for _ in range(4096)]  # opcode 0 with no special meaning
    lui = (15 << 26) | (8 << 16) | 0x8010            # lui $t0, 0x8010
    addu = (0 << 26) | (8 << 21) | (4 << 16) | (8 << 11) | 0x21  # addu $t0, $t0, $a0
    lw = (35 << 26) | (8 << 21) | (9 << 16) | 0x0040  # lw $t1, 0x40($t0)
    jr = (9 << 21) | 8                                # jr $t1
    words[100:104] = [lui, addu, lw, jr]
    return struct.pack(f"{order}{len(words)}I", *words)


def test_scans_find_the_same_tables_in_either_byte_order():
    for order, big in ((">", True), ("<", False)):
        rom = program(order)
        assert list(split._indexed_table_sites(rom, 0, len(rom), big)) == [(0x80100040, 4 * 103)]
        assert list(split._words(rom, 8, 20, order)) == list(enumerate(struct.unpack_from(f"{order}3I", rom, 8)))


def test_a_large_region_is_scanned_without_a_word_tuple():
    rom = bytes(4 * 1_000_000)
    tracemalloc.start()
    try:
        list(split._indexed_table_sites(rom, 0, len(rom), True))
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 1_000_000  # the tuple alone was ~8 MB of pointers plus an int per word
