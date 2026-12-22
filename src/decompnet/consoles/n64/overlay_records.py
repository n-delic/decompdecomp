"""The game's own table of its overlays: where each one is in the ROM, where it loads and where its data ends.

A linker script names each overlay's ROM range and RAM range, and the game's loader keeps them in a record of five
consecutive words: {ROM start, ROM end, load address, end of the loaded bytes, end of its .bss}. Records are found by
their shape, wherever they lie in the memory that is always loaded: a racing game keeps other words between them, at
no fixed distance. The shape alone is strong (as many bytes in the ROM as in RAM), but a table is believed only when
the overlays' own calls agree with it: at the address a record gives, they land on the overlay's function starts.
The same table can hold records with both ends zero, {ROM start, ROM end, load address, 0, 0}, for its textures as for
a small overlay. Nothing in that shape checks itself, so each one counts only by its own calls.
Another loader keeps six words, {ROM start, ROM end, load address, end of its .bss, end of the loaded bytes, end of
its .bss}: the repeated end makes it check itself, so it is read beside the five-word form.
No other field order: with several, the same words could be read as two different records.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from ...arch.mips import JR_RA, is_frame

_MIN_CALLS = 8    # different functions called at the right address, in the whole table
_MIN_RECORD = 3   # and in each of the two overlays that must show it by themselves


@dataclass(frozen=True)
class Record:
    start: int      # ROM
    end: int
    vram: int       # where `start` is loaded; the loaded bytes end at vram + end - start
    bss_end: int

    @property
    def vram_end(self) -> int:
        return self.vram + self.end - self.start


def shaped(image: bytes, resident) -> tuple[list[Record], list[Record]]:
    """The record-shaped runs of words in the `resident` ranges (rom_start, rom_end, vram): those whose ROM and RAM
    sizes agree, and those that give no RAM end. The first are none at all when two of them share a ROM byte, or one
    names bytes or addresses that are always loaded: then the words aren't a table of overlays."""
    sized, bare = set(), set()
    for lo, hi, _ in resident:
        lo, hi = (lo + 3) & ~3, min(hi, len(image)) & ~3
        words = struct.unpack_from(f'>{max(0, hi-lo)//4}I', image, lo)
        for i in range(len(words)-4):
            vram = words[i+2]
            if not 0x80000400 <= vram < 0x80800000 or vram % 4:
                continue
            start, end, _, loaded, bss = words[i:i+5]
            if not 0x1000 <= start < end <= len(image) or (start | end) % 4 or vram+end-start > 0x80800000:
                continue
            if loaded-vram == end-start and loaded <= bss <= 0x80800000:
                sized.add(Record(start, end, vram, bss))
            elif (i+5 < len(words) and words[i+3] == words[i+5] and bss-vram == end-start
                    and bss <= words[i+3] <= 0x80800000):
                sized.add(Record(start, end, vram, words[i+3]))
            elif not loaded and not bss:
                bare.add(Record(start, end, vram, vram+end-start))

    def loaded_already(row):
        return any(row.start < hi and lo < row.end or row.vram < vram+hi-lo and vram < row.vram_end
                   for lo, hi, vram in resident)

    def order(row):
        return row.start, row.end, row.vram

    rows = sorted(sized, key=order)
    if any(a.end > b.start for a, b in zip(rows, rows[1:])) or any(map(loaded_already, rows)):
        return [], []
    return rows, [row for row in sorted(bare, key=order) if not loaded_already(row)
                  and not any(row.start < other.end and other.start < row.end for other in rows)]


def calls(image: bytes, row: Record) -> tuple[int, int]:
    """(different functions the overlay calls at its own addresses, how many of them are function starts there)."""
    words = struct.unpack_from(f'>{(row.end-row.start)//4}I', image, row.start)
    starts = {row.vram + 4*i for i, word in enumerate(words)
              if is_frame(word) or i >= 2 and words[i-2] == JR_RA and word}
    # A bank can hold as much data as code, where any word may read as a call: only those before its last return count.
    last = next((i for i in range(len(words)-1, -1, -1) if words[i] == JR_RA), 0)
    called = {0x80000000 | ((word & 0x03ffffff) << 2) for word in words[:last+1] if word >> 26 == 3}
    inside = {target for target in called if row.vram <= target < row.vram_end}
    return len(inside), len(inside & starts)


def read(image: bytes, resident) -> list[Record]:
    """The overlays of a table the code itself corroborates, or none. An overlay without calls of its own (one screen,
    or data only) is covered by the others' evidence; one whose calls contradict its record discredits the table. A
    record that gives no RAM end is added to such a table only when its own calls prove it."""
    rows, bare = shaped(image, resident)
    if len(rows) < 2:
        return []
    counts = [calls(image, row) for row in rows]
    proven = [landed for _, landed in counts if landed >= _MIN_RECORD]
    # A few words of data read as calls don't discredit a table the other overlays prove many times over.
    outweighed = sum(proven) >= 4*_MIN_CALLS
    if any(inside >= (_MIN_CALLS if outweighed else _MIN_RECORD) and 4*landed < 3*inside
           for inside, landed in counts):
        return []
    if len(proven) < 2 or sum(proven) < _MIN_CALLS:
        return []
    extra = [row for row in bare for inside, landed in (calls(image, row),)
             if landed >= _MIN_RECORD and 8*landed >= 7*inside]
    extra = [row for row in extra
             if not any(row != other and row.start < other.end and other.start < row.end for other in extra)]
    return sorted(rows + extra, key=lambda row: row.start)


def resident(segments) -> list[tuple[int, int, int]]:
    """The always-loaded program of a split game, where its table can be: the segments (config rows) that follow each
    other from the first one, up to the first that shares its RAM with others."""
    rows = []
    for seg in sorted(segments, key=lambda seg: seg['rom_start']):
        if seg.get('exclusive_ram_id') or rows and rows[-1][1] != seg['rom_start']:
            break
        rows.append((seg['rom_start'], seg['rom_end'], seg['vram']))
    return rows


def bodies(image, records, found, taken, log=print) -> list[tuple[int, int, int]]:
    """The functions of the recorded overlays that no other search owns: each overlay scanned as a loader bank at
    the address its record gives. The table only moved what something else had found, so a fighting game's
    per-character overlays, reached through pointers alone, stayed raw bytes (31 records, 3 of them mapped)."""
    from .loader_code import complete

    check = getattr(log, 'check_cancel', lambda: None)
    owned = sorted([*found, *taken])
    added = []
    for row in records:
        check()
        inside = [body for body in owned if body[0] < row.end and row.start < body[1]]
        scanned = complete(image, inside, [(row.start, row.end, row.vram)], taken, log, shared_slot=True,
                           what='recorded overlays')
        new = [body for body in scanned if row.start <= body[0] < row.end and body not in owned]
        added += new
        owned = sorted(owned + new)
    return added


def scopes(records, segments) -> dict[tuple[int, int, int], str]:
    """The RAM scope of each record that shares its addresses with another: records whose RAM ranges chain together
    share one, named as an existing segment there already names it."""
    groups = []
    for row in sorted(records, key=lambda row: (row.vram, row.vram_end)):
        if groups and row.vram < groups[-1][0]:
            groups[-1][0] = max(groups[-1][0], row.vram_end)
            groups[-1][1].append(row)
        else:
            groups.append([row.vram_end, [row]])
    result = {}
    for end, rows in groups:
        if len(rows) < 2:
            continue
        low = rows[0].vram
        name = next((s.exclusive_ram_id for s in segments
                     if s.exclusive_ram_id and s.vram < end and low < s.vram + s.rom_end - s.rom_start),
                    f'table_slot_{low:X}')
        result.update({(row.start, row.end, row.vram): name for row in rows})
    return result


def rebase(found, records) -> tuple[list[tuple[int, int, int]], set[int]]:
    """`found` (rom_start, rom_end, vram) with every range inside a record at the address the record gives, cut where
    an overlay starts or ends, and the starts of those ranges."""
    result, owned = [], set()
    for lo, hi, vram in found:
        cuts = sorted({lo, hi} | {at for row in records for at in (row.start, row.end) if lo < at < hi})
        for start, end in zip(cuts, cuts[1:]):
            row = next((row for row in records if row.start <= start < row.end), None)
            result.append((start, end, row.vram+start-row.start if row else vram+start-lo))
            if row:
                owned.add(start)
    return sorted(result), owned
