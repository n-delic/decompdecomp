"""Recover RefPack programs only when independent calls and RAM agree."""
import re

from decompassets import formats, refpack

_HEADER = re.compile(b'\x10\xfb')


def find(rom, dumps, targets, occupied=(), check=lambda: None, *, bases=None, exclude_sources=()):
    from ...arch.mips_code_recovery import called_extent, leaf_extent

    if len(targets) < 3:
        return []
    candidates = []
    for number, match in enumerate(_HEADER.finditer(rom)):
        if number % 128 == 0:
            check()
        offset = match.start()
        if offset in exclude_sources or offset % 2 or offset+5 > len(rom):
            continue
        expanded = int.from_bytes(rom[offset+2:offset+5], 'big')
        if not 0x1000 <= expanded <= 0x800000:
            continue
        try:
            payload, used = refpack.unpack(memoryview(rom)[offset:])
        except (formats.AssetError, IndexError):
            continue
        placements = {}
        for dump in dumps:
            for target in targets:
                at = target & 0x1fffffff
                if at+64 > len(dump):
                    continue
                needle = dump[at:at+64]
                where = payload.find(needle)
                if where < 0 or payload.find(needle, where+1) >= 0:
                    continue
                base = target-where
                if base % 16 or not 0x80000400 <= base < base+len(payload) <= 0x80800000:
                    continue
                if bases is not None and base not in bases:
                    continue
                if any(v < base+len(payload) and base < v+end-begin for begin,end,v in occupied):
                    continue
                # Loaded programs can change their data after decompression.
                # Prove each called body in full in one snapshot instead of
                # requiring an immutable prefix containing unrelated data.
                length = (leaf_extent(payload, where, len(payload), target, cpu='vr4300')
                          or called_extent(payload, where, len(payload), target, cpu='vr4300'))
                if not length or at+length > len(dump) or dump[at:at+length] != payload[where:where+length]:
                    continue
                placements.setdefault((base, id(dump)), set()).add(target)
        combined = {}
        for (base, _), calls in placements.items():
            if len(calls) >= 3:
                combined.setdefault(base, set()).update(calls)
        for base, calls in combined.items():
            candidates.append(dict(offset=offset, size=used, vram=base, calls=sorted(calls), codec='refpack',
                                   expanded=len(payload)))
    # A placement must have a unique source, and separate programs may not
    # claim the same runtime bytes. Neither ambiguity proves a mapping.
    for index, row in enumerate(candidates):
        if any(index != other and row['vram'] < item['vram']+item['expanded']
               and item['vram'] < row['vram']+row['expanded'] for other, item in enumerate(candidates)):
            return []
    return candidates


def overlapping(rom, dumps, targets, programs, occupied=(), check=lambda: None):
    """Find separately observed banks that replace an already verified program."""
    from ...arch.mips_code_recovery import called_extent, leaf_extent
    from .runtime_zlib import _payload

    result = []
    for old in programs:
        if old.get('codec') != 'refpack':
            continue
        previous = _payload(rom, old)
        if not previous:
            continue
        base = old['vram']
        calls = {target for target in targets if base <= target and target + 64 <= base + len(previous)}
        if len(calls) < 3:
            continue
        for dump in dumps:
            for row in find(rom, [dump], calls, occupied, check=check, bases={base},
                            exclude_sources={item['offset'] for item in programs}):
                if any(item['offset'] == row['offset'] and item['vram'] == row['vram'] for item in programs):
                    continue
                payload = _payload(rom, row)
                if not payload:
                    continue
                # The new bodies must replace, not merely extend, the previous
                # program. Three independently called bodies must disagree at
                # the same addresses; each complete body matched this snapshot.
                differing = 0
                for target in row['calls']:
                    at = target - row['vram']
                    length = (leaf_extent(payload, at, len(payload), target, cpu='vr4300')
                              or called_extent(payload, at, len(payload), target, cpu='vr4300'))
                    old_at = target - base
                    if length and 0 <= old_at and old_at+length <= len(previous):
                        differing += previous[old_at:old_at+length] != payload[at:at+length]
                if differing < 3:
                    continue
                if any(other is not old and other['vram'] < row['vram'] + len(payload)
                       and row['vram'] < other['vram'] + other['expanded'] for other in programs):
                    continue
                if any(item['offset'] == row['offset'] and item['vram'] == row['vram'] for item in result):
                    continue
                result.append(row)
    return result
