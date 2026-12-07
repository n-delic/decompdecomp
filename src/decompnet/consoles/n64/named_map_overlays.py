"""Bounded named overlay records loaded into one shared RAM slot.

The loader supplies ROM bounds and destination from each record; the name and
settings pointer independently tie the record to resident data and its bank.
"""

import re
import struct

from .raw_slots import Slot

_RECORD = struct.Struct('>8I')
_NAME = re.compile(rb'(?:[a-z]{3}_[a-z0-9]{2}|[a-z]{5})\0')


def read(image, resident, check=lambda: None):
    """Find long tables of non-overlapping named banks; reject ambiguous mappings."""
    rows = []
    for lo, hi, base in resident:
        for at in range(lo, min(hi, len(image))-31, 4):
            if at % 4096 == 0:
                check()
            name, settings, start, end, dest, background, init, _ = _RECORD.unpack_from(image, at)
            sources = [a + name-v for a, b, v in resident if v <= name and name+7 <= v+b-a]
            if len(sources) != 1 or not _NAME.match(image[sources[0]:sources[0]+7]):
                continue
            if (start % 16 or end % 16 or dest % 16 or settings % 4 or not 0 <= start < end <= len(image)
                    or not 0x80000400 <= dest < dest+end-start <= 0x80800000
                    or not dest <= settings < dest+end-start
                    or init and not dest <= init < dest+end-start):
                continue
            if background and not any(v <= background < v+b-a for a, b, v in resident):
                continue
            rows.append((at, Slot(start, end, dest)))
    groups = []
    for at, slot in sorted(rows, key=lambda row: row[0]):
        if not groups or at != groups[-1][-1][0]+_RECORD.size:
            groups.append([])
        groups[-1].append((at, slot))
    groups = [group for group in groups if len(group) >= 8 and len({row.vram for _, row in group}) == 1]
    if not _loaded_directory(image, resident, {at for group in groups for at, _ in group}, check):
        return []
    records = sorted({row for group in groups for _, row in group}, key=lambda row: row.start)
    if (len(records) < 8 or len({row.vram for row in records}) != 1
            or any(a.end > b.start for a, b in zip(records, records[1:]))
            or any(a < row.end and row.start < b for row in records for a, b, _ in resident)):
        return []
    return records


def _loaded_directory(image, resident, rows, check):
    """Require an indexed directory whose selected record feeds a three-argument transfer."""
    def address_to_rom(addr, size):
        found = [a+addr-v for a, b, v in resident if v <= addr and addr+size <= v+b-a]
        return found[0] if len(found) == 1 else None

    for lo, hi, base in resident:
        words = [int.from_bytes(image[i:i+4], 'big') for i in range(lo, hi-3, 4)]
        for i in range(len(words)-6):
            if i % 1024 == 0:
                check()
            high, add, load = words[i:i+3]
            reg = (high >> 16) & 31
            target = (load >> 16) & 31
            if (high >> 26 != 15 or not reg or add >> 26 or add & 63 != 33
                    or (add >> 21) & 31 != reg or (add >> 11) & 31 != reg
                    or load >> 26 != 35 or (load >> 21) & 31 != reg or not target):
                continue
            imm = load & 0xffff
            table = ((high & 0xffff) << 16)+(imm if imm < 0x8000 else imm-0x10000)-4
            start = address_to_rom(table, 16)
            if start is None:
                continue
            from ...arch.mips_fields import _destination
            for k in range(i+3, min(i+9, len(words))):
                word = words[k]
                if word >> 26 or word & 63 != 33 or (word >> 21) & 31 != target:
                    continue
                rowreg = (word >> 11) & 31
                # The pointer crosses calls before the transfer; require a
                # callee-saved register that no intervening instruction writes.
                if rowreg not in (*range(16, 24), 30):
                    continue
                sequence = words[k+1:min(i+100, len(words)-3)]
                has_transfer = any(
                    sequence[j] == (0x8c000008 | rowreg << 21 | 4 << 16)
                    and sequence[j+3] == (0x8c00000c | rowreg << 21 | 5 << 16)
                    and sequence[j+4] >> 26 == 3
                    and sequence[j+5] == (0x8c000010 | rowreg << 21 | 6 << 16)
                    and all(_destination(w) != rowreg for w in sequence[:j+6])
                    for j in range(len(sequence)-5))
                if not has_transfer:
                    continue
                covered = set()
                for at in range(start, min(start+4096, len(image)-15), 16):
                    count, pointer = struct.unpack_from('>2I', image, at)
                    group = address_to_rom(pointer, count*32) if 0 < count <= 256 else None
                    if group is None:
                        break
                    covered.update(range(group, group+count*32, 32))
                if rows <= covered:
                    return True
    return False


def preserve_scopes(config, remaining, scoped):
    """Keep overlapping outside banks together after inserting the declared slots."""
    from . import inferred_overlays
    return inferred_overlays.apply_scopes(config, remaining, scoped & {lo for lo, _, _ in remaining})


def exclude(found, records):
    """Keep heuristic mappings only outside the table's declared banks."""
    result = []
    for lo, hi, base in found:
        pieces = [(lo, hi)]
        for row in records:
            next_pieces = []
            for start, end in pieces:
                if end <= row.start or row.end <= start:
                    next_pieces.append((start, end))
                else:
                    if start < row.start:
                        next_pieces.append((start, row.start))
                    if row.end < end:
                        next_pieces.append((row.end, end))
            pieces = next_pieces
        result.extend((start, end, base+start-lo) for start, end in pieces)
    return result


def recover(image, records, log):
    """Recover closed code reached by local pointers as well as calls and the bank entry."""
    from ...arch.mips import JR_RA, is_frame
    from ...arch.mips_code_recovery import called_extent, leaf_extent
    from ...arch.mips_indirect import jump_table
    from ...arch.mips_references import references
    from .loader_code import complete

    class Quiet:
        check_cancel = staticmethod(getattr(log, 'check_cancel', lambda: None))

        def __call__(self, *_):
            pass

    found = []
    for row in records:
        Quiet.check_cancel()
        table = dict(rom_start=row.start, rom_end=row.end, vram=row.vram)
        cases = set()
        for at in range(row.start+28, row.end-7, 4):
            if at % 4096 == 0:
                Quiet.check_cancel()
            word = int.from_bytes(image[at:at+4], 'big')
            if word & 0xfc1fffff != 8 or (word >> 21) & 31 == 31:
                continue
            prior = int.from_bytes(image[at-4:at], 'big')
            if prior >> 26 != 35 or (prior >> 16) & 31 != (word >> 21) & 31:
                continue
            evidence = jump_table(image, row.start, row.end, row.vram, at, 'big', [table])
            if evidence and evidence.get('state') == 'validated':
                cases.update(evidence['targets'])
        entries = {row.vram}
        for at in range(row.start, row.end-3, 4):
            if at % 4096 == 0:
                Quiet.check_cancel()
            target = int.from_bytes(image[at:at+4], 'big')
            offset = row.start+target-row.vram
            if row.start <= offset < row.end-7 and offset % 4 == 0 and target not in entries and target not in cases:
                first = int.from_bytes(image[offset:offset+4], 'big')
                if (is_frame(first)
                        or called_extent(image, offset, row.end, target, cpu='vr4300', table_ranges=[table])
                        or leaf_extent(image, offset, row.end, target, cpu='vr4300', table_ranges=[table])):
                    entries.add(target)
        scope = (row.start, row.end, row.vram)
        # Calls from resident code into a shared slot do not identify which
        # bank owns the target; treating them as entries in every bank can
        # reject unrelated, otherwise closed bodies as interior entries.
        bodies = complete(image, [], [scope], (), Quiet(), table_ranges=[table], entries=entries)
        # A closed body directly following a closed return is independent code,
        # provided no known edge enters its interior and it is not a switch case.
        while True:
            incoming = set(entries) | cases
            for lo, hi, base in bodies:
                incoming.update(target for target, _, _ in references(image, lo, hi, base))
            added = []
            for lo, hi, base in bodies:
                target = row.vram+hi-row.start
                if (hi+8 > row.end or target in cases or int.from_bytes(image[hi-8:hi-4], 'big') != JR_RA
                        or any(a <= hi < b for a, b, _ in bodies)):
                    continue
                limit = min((a for a, _, _ in bodies if a > hi), default=row.end)
                first = int.from_bytes(image[hi:hi+4], 'big')
                size = (called_extent(image, hi, limit, target, cpu='vr4300', table_ranges=[table])
                        if is_frame(first) else leaf_extent(image, hi, limit, target, cpu='vr4300', table_ranges=[table]))
                if size and not any(target < address < target+size for address in incoming):
                    added.append((hi, hi+size, target))
            if not added:
                break
            bodies = sorted(set(bodies+added))
        found.extend(bodies)
    # Adjacent bodies on one mapping can share a source unit. Function entry
    # discovery still runs within it, while avoiding thousands of linker inputs.
    merged = []
    for lo, hi, base in sorted(found):
        if merged and merged[-1][1] == lo and merged[-1][2]+lo-merged[-1][0] == base:
            merged[-1] = (merged[-1][0], hi, merged[-1][2])
        else:
            merged.append((lo, hi, base))
    return merged
