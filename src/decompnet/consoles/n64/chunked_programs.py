"""Programs packed as chunked RNC streams (method byte 0x81) that the resident code names.

A 2-D party game boots a small loader at 0x80300000 that records where its files are: the file directory, the files,
and a 1 MB program packed as 253 chunks of RNC (decompassets' `rnc.checked_chunked`). The program runs at 0x8020c000,
and its last 36 KB lands on the loader, which it replaces. The project held only the loader and a second, smaller
program: nobody could split the 1 MB one's functions.

A stream counts as code only when the resident code names its ROM address as a constant (a call argument or a stored
value), its chunks check out and the decoded bytes look like MIPS code. Its address is where its own calls land on its
functions' starts (`place`), which no loader call states. It may cover resident segments only wholly, as a loader it
replaces: those segments and the program then share an `exclusive_ram_id`.
"""

from __future__ import annotations

import re

from .bitstream_overlays import RAM

_MAGIC = re.compile(rb'RNC\x81')
MIN_HITS = 64  # calls that must land on its functions' starts at the address `place` finds


def _named(code, vram):
    """Constants the code passes to calls or stores."""
    from ...arch.mips_assets import read

    for event in read(vram, code)['events']:
        if event['kind'] == 'call':
            yield from (arg['value'] for arg in event['args'] if arg and arg['kind'] == 'constant')
        elif event['kind'] == 'store' and (event.get('value') or {}).get('kind') == 'constant':
            yield event['value']['value']


def streams(rom: bytes) -> dict[int, dict]:
    """The checked chunked streams in `rom`, by offset."""
    from decompassets import rnc

    found = {}
    for match in _MAGIC.finditer(rom):
        if match.start() % 2 == 0 and (layout := rnc.checked_chunked(rom, match.start())) is not None:
            found[match.start()] = layout
    return found


def find(rom: bytes, taken) -> list[tuple[int, int, int, bytes, int, int]]:
    """(stream offset, stored size, RAM address, decoded bytes, code size, memory size) of each chunked program the
    resident code names, in the shape `bitstream_overlays.add` takes."""
    from decompassets import rnc

    from ...arch.mips import place
    from .code import REGIONS, _looks_like_code

    layouts = streams(rom)
    if not layouts:
        return []
    named = set()
    for start, end, vram in taken:
        named.update(value & 0x0fffffff for value in _named(rom[start:end], vram) if value is not None)
    resident = [(vram, vram+end-start) for start, end, vram in taken]
    found = []
    for offset in sorted(layouts.keys() & named):
        layout = layouts[offset]
        try:
            data = rnc.unpack_chunked(rom, layout)
        except rnc.RncError:
            continue
        if not _looks_like_code(data):
            continue
        placed = place(data, 0, len(data) & ~3, 0, [], [], REGIONS)
        if placed is None or placed[0] != 0 or placed[3] < MIN_HITS:
            continue
        vram, end = placed[2], placed[2]+len(data)
        # A resident range it touches must lie wholly inside it: a loader it replaces, not code it runs beside.
        if end > RAM[1] or any(lo < end and vram < hi and not (vram <= lo and hi <= end) for lo, hi in resident):
            continue
        found.append((offset, layout['extent'], vram, data, placed[1], len(data)))
    return found
