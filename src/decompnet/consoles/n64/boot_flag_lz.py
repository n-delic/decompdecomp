"""Recover an audited boot loader's flag-byte compressed program."""

import hashlib
import struct

from decompassets.n64.flag_lz_graphics import unpack as decode

_DECODER_SHA256 = 'd36f74995294c1ff63104fa705c99f2f735bc29274087d109e28c56d314387e9'
_LIMIT = 4 * 1024 * 1024


def _file_table(rom, table_start):
    """Read a contiguous [start, end] ROM file table immediately after the boot segment."""
    if table_start + 16 > len(rom):
        return ()
    first_start, first_end = struct.unpack_from('>2I', rom, table_start)
    if not (table_start + 16 <= first_start < first_end <= len(rom)) or (first_start - table_start) % 8:
        return ()
    entries = []
    prev_end = first_start
    for off in range(table_start, first_start, 8):
        start, end = struct.unpack_from('>2I', rom, off)
        if start == 0 and end == 0:
            break
        if start != prev_end or not (start < end <= len(rom)):
            return ()
        entries.append((start, end))
        prev_end = end
    return tuple(entries) if len(entries) >= 8 else ()


def _infer_overlay_vram(data):
    """Infer the 0x1000-aligned VRAM base of a flag-LZ overlay starting with a j+nop jump table."""
    if len(data) < 16:
        return None
    jtargets = []
    pos = 0
    while pos + 8 <= len(data):
        a, b = struct.unpack_from('>2I', data, pos)
        if (a >> 26) == 2 and b == 0:
            jtargets.append((a & 0x03FFFFFF) << 2)
            pos += 8
        else:
            break
    if not jtargets:
        return None
    min_t, max_t = min(jtargets), max(jtargets)
    prefix = 0x10000000 if min_t < 0x10000 else 0x80000000
    lo_base = max(0, (max_t - len(data) + 0xFFF) & ~0xFFF)
    hi_base = min_t & ~0xFFF
    if lo_base > hi_base:
        return None
    if lo_base == hi_base:
        return prefix | lo_base
    prologues = {
        i for i in range(0, len(data) - 3, 4)
        if data[i] == 0x27 and data[i + 1] == 0xBD and (data[i + 2] & 0x80)
    }
    jal_targets = [
        (w & 0x03FFFFFF) << 2
        for (w,) in struct.iter_unpack('>I', data[:len(data) - (len(data) % 4)])
        if (w >> 26) == 3
    ]
    best = None
    for base in range(lo_base, hi_base + 1, 0x1000):
        if any(not (pos <= t - base < len(data)) for t in jtargets):
            continue
        score = sum(1 for t in jtargets if (t - base) in prologues)
        score += sum(1 for t in jal_targets if (t - base) in prologues)
        cand = (score, base)
        if best is None or cand > best:
            best = cand
    return (prefix | best[1]) if best is not None else None


def _table_overlays(rom, search_start):
    """Recover flag-LZ compressed MIPS code overlays from the ROM file table."""
    entries = ()
    for off in range((search_start + 15) & ~15, min(len(rom), search_start + 0x40000), 16):
        entries = _file_table(rom, off)
        if entries:
            break
    overlays = []
    for start, end in entries:
        data = decode(rom[start:end])
        if not data or len(data) < 16:
            continue
        vram = _infer_overlay_vram(data)
        if vram is None:
            continue
        returns = [i for i in range(0, len(data) - 7, 4) if data[i:i + 4] == b'\x03\xe0\x00\x08']
        if not returns:
            continue
        text_end = returns[-1] + 8
        overlays.append((vram, data[:text_end], data[text_end:]))
    return tuple(overlays)


def find(rom, boot_ranges):
    """Accept the exact audited loader, its source argument and its direct jump to the decoded program."""
    from .code import _looks_like_code

    matches = []
    for lo, hi, base in boot_ranges:
        if lo >= 0x10000 or hi > len(rom) or hi-lo < 0x298:
            continue
        entry = int.from_bytes(rom[8:12], 'big')
        # This loader's short entry trampoline clears memory and jumps to the
        # decoding routine's caller 0x50 bytes into the same boot image.
        at = lo + entry - base + 0x50
        if not lo <= at <= hi - 0x28:
            continue
        words = struct.unpack_from('>10I', rom, at)
        if (words[0] >> 16 != 0x3c04 or words[1] >> 16 != 0x2484
                or words[2] != 0x40124800 or words[4] != 0
                or words[7] != 0x40064800 or words[8] != 0x0800c400 or words[9] != 0x02402821
                or words[3] >> 26 != 3):
            continue
        source = ((words[0] & 0xffff) << 16) + struct.unpack('>h', struct.pack('>H', words[1] & 0xffff))[0]
        decoder = ((entry+0x5c) & 0xf0000000) | ((words[3] & 0x3ffffff) << 2)
        pos = lo + decoder - base
        if not lo <= pos <= hi-0x218 or hashlib.sha256(rom[pos:pos+0x218]).hexdigest() != _DECODER_SHA256:
            continue
        start = lo + source - base
        if start < lo or start >= len(rom):
            continue
        data = decode(rom[start:min(len(rom), start+_LIMIT)])
        if not data or not _looks_like_code(data):
            continue
        returns = [i for i in range(0, len(data)-7, 4) if data[i:i+4] == b'\x03\xe0\x00\x08']
        if returns:
            end = returns[-1] + 8
            matches.append(((0x80031000, data[:end], data[end:]), *_table_overlays(rom, start)))
    return matches[0] if len(matches) == 1 else None
