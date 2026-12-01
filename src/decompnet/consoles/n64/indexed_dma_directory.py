"""ROM banks named by a bounded indexed DMA loader.

The loader proves the destination of a selected record, not that every byte
in that record is executable. Consumers must still prove function boundaries.
"""
import struct
from dataclasses import dataclass

_ROW = struct.Struct('>4I')
_WORDS = struct.Struct('>43I')
_MAX_ROWS = 512
_MAX_BANK = 2 * 1024 * 1024
_MAX_LOADERS = 64
_MAX_RECORDS = 1024


@dataclass(frozen=True)
class Bank:
    header: int
    start: int
    end: int
    vram: int


def _signed(value):
    return value if value < 0x8000 else value - 0x10000


def _mapped(address, length, resident):
    matches = {lo + address - vram for lo, hi, vram in resident
               if vram <= address and address + length <= vram + hi - lo}
    return next(iter(matches)) if len(matches) == 1 else None


def _loader(image, words, pc, resident, mapped):
    """Recognize a complete two-transfer loader and its indexed ROM directory."""
    fixed = {0: 0x308fffff, 3: 0x000fc100, 4: 0x03191021, 5: 0x8c470000,
             10: 0x8c480004, 15: 0x01073023, 16: 0xac690000, 17: 0x00c95021,
             20: 0x8c650000, 21: 0x00e02025, 26: 0x8c440008, 27: 0x8c4b000c,
             31: 0x01643023, 32: 0xac6c0000, 33: 0x00cc6821, 36: 0x8c650000,
             38: 0, 41: 0x03e00008, 42: 0}
    if any(words[i] != value for i, value in fixed.items()):
        return None
    high = {1: 0x3c190000, 2: 0x27390000, 6: 0x27bd0000, 7: 0xafbf0000,
            8: 0x10e00000, 9: 0xafa40000, 11: 0x3c090000, 12: 0x3c030000,
            13: 0x35290000, 14: 0x24630000, 18: 0x3c010000, 19: 0xac2a0000,
            23: 0xafa20000, 24: 0x8fa20000, 25: 0x3c0c0000, 28: 0x3c030000,
            29: 0x358c0000, 30: 0x24630000, 34: 0x3c010000, 35: 0xac2d0000,
            39: 0x8fbf0000, 40: 0x27bd0000}
    if any(words[i] & 0xffff0000 != value for i, value in high.items()):
        return None
    frame = _signed(words[6] & 0xffff)
    if (frame >= 0 or frame % 8 or _signed(words[40] & 0xffff) != -frame
            or not 0 <= (words[7] & 0xffff) < -frame or not 0 <= (words[23] & 0xffff) < -frame
            or words[7] & 0xffff == words[23] & 0xffff
            or words[7] & 0xffff != words[39] & 0xffff or words[23] & 0xffff != words[24] & 0xffff
            or 9 + _signed(words[8] & 0xffff) != 39
            or words[12] != words[28] or words[14] != words[30] or words[18] != words[34]
            or words[19] & 0xffff != words[35] & 0xffff
            or words[22] >> 26 != 3 or words[22] != words[37]
            or (pc + 4 * 22 + 4) >> 28 != (pc + 4 * 37 + 4) >> 28):
        return None
    table = ((words[1] & 0xffff) << 16) + _signed(words[2] & 0xffff)
    header_dest = ((words[11] & 0xffff) << 16) | (words[13] & 0xffff)
    bank_dest = ((words[25] & 0xffff) << 16) | (words[29] & 0xffff)
    control = ((words[12] & 0xffff) << 16) + _signed(words[14] & 0xffff)
    control_end = ((words[18] & 0xffff) << 16) + _signed(words[19] & 0xffff)
    callee = ((pc + 4 * 22 + 4) & 0xf0000000) | ((words[22] & 0x03ffffff) << 2)
    callee_rom = _mapped(callee, 4, resident)
    from ...arch.mips import is_frame

    if (not 0x80000400 <= header_dest < bank_dest < 0x80800000
            or bank_dest - header_dest > 0x400 or control_end != control + 4
            or callee_rom is None or not is_frame(int.from_bytes(image[callee_rom:callee_rom+4], 'big'))):
        return None
    # The directory may be in a resident segment's data, outside its text.
    table_rom = _mapped(table, 16, mapped)
    return (table_rom, table, bank_dest) if table_rom is not None and table_rom % 4 == 0 else None


def _records(image, table, table_vram, vram, mapped, check):
    found = set()
    empty = 0
    for index in range(_MAX_ROWS):
        if not index % 32:
            check()
        at = table + index * _ROW.size
        if (at + _ROW.size > len(image)
                or _mapped(table_vram + index * _ROW.size, _ROW.size, mapped) != at):
            break
        header, start, duplicate, end = _ROW.unpack_from(image, at)
        if not (header or start or duplicate or end):
            empty += 1
            if empty >= 16:
                break
            continue
        empty = 0
        if (not 0 <= header < start == duplicate < end <= len(image)
                or (header | start | end) % 16 or start - header > 0x400
                or end - start > _MAX_BANK or vram + end - start > 0x80800000):
            break
        pointers = {value for (value,) in struct.iter_unpack('>I', image[header:start]) if value}
        if (len(pointers) < 2 or any(value % 4 or not vram <= value < vram + end - start for value in pointers)
                or b'\x03\xe0\x00\x08' not in image[start:end]):
            continue
        found.add(Bank(header, start, end, vram))
    return found if len(found) >= 4 else set()


def read(image, resident, *, mapped=None, check=lambda: None):
    """Find the loader in text and resolve its directory in mapped ROM data."""
    resident = tuple(resident)
    mapped = tuple(mapped) if mapped is not None else resident
    loaders = set()
    for lo, hi, vram in resident:
        if not 0 <= lo < hi <= len(image) or (lo | hi) % 4:
            continue
        for at in range(lo, hi - _WORDS.size + 1, 4):
            if not at % 0x10000:
                check()
            if int.from_bytes(image[at:at+4], 'big') != 0x308fffff:
                continue
            if result := _loader(image, _WORDS.unpack_from(image, at), vram + at - lo, resident, mapped):
                loaders.add(result)
                if len(loaders) > _MAX_LOADERS:
                    return []
    candidates = set()
    for table, table_vram, vram in sorted(loaders):
        candidates.update(_records(image, table, table_vram, vram, mapped, check))
        if len(candidates) > _MAX_RECORDS:
            return []
    # Two loader interpretations for the same or overlapping bytes are not
    # interchangeable: let the caller keep them for review instead.
    return sorted((row for row in candidates if not any(
        row != other and row.header < other.end and other.header < row.end for other in candidates)),
        key=lambda row: row.start)


def entry_bodies(image, banks, found, taken=(), *, check=lambda: None):
    """Recover closed header-pointed functions in gaps of an already corroborated bank."""
    from ...arch.mips import is_frame
    from ...arch.mips_code_recovery import called_extent
    from .inferred_overlays import _closed_bank_calls

    found, taken = tuple(found), tuple(taken)
    result = []
    for bank in banks:
        check()
        overlaps = [(lo, hi, base) for lo, hi, base in found if lo < bank.end and bank.start < hi]
        mapping = bank.vram - bank.start
        if (not overlaps or any(base - lo != mapping for lo, _, base in overlaps)
                or _closed_bank_calls(image, bank.start, bank.end, bank.vram) < 3):
            continue
        tables = [dict(rom_start=bank.start, rom_end=bank.end, vram=bank.vram)]
        pointers = sorted({word for (word,) in struct.iter_unpack('>I', image[bank.header:bank.start]) if word})
        for address in pointers:
            check()
            start = bank.start + address - bank.vram
            if not bank.start <= start < bank.end or start % 4:
                continue
            # A frame can be scheduled after a short leaf-like prologue. Do not
            # turn arbitrary data pointers into entries merely because they decode.
            prefix = image[start:min(start+16, bank.end)]
            if len(prefix) % 4 or not any(is_frame(word) for (word,) in struct.iter_unpack('>I', prefix)):
                continue
            size = called_extent(image, start, bank.end, address, cpu='vr4300', table_ranges=tables)
            if not size:
                continue
            end = start + size
            if (any(lo < end and start < hi for lo, hi, _ in (*found, *taken, *result))
                    or any(base < address+size and address < base+hi-lo for lo, hi, base in taken)):
                continue
            result.append((start, end, address))
    return sorted(result)
