"""Keep RSP vector microcode out of inferred CPU code segments."""

import bisect
import re
import struct

from ...arch.mips import is_frame, jal_targets
from ...arch.mips_code_recovery import called_extent, leaf_extent

_MAX_PREFIX = 0x4000
_MIN_VECTORS = 64


def _vector(word):
    return word >> 25 == 0x25  # RSP COP2 vector arithmetic



def audio_spans(image):
    """Find vector-rich audio RSP programs with a known task entry."""
    from .port import RSPBOOT

    variant = bytes.fromhex('342100010900041a') + RSPBOOT[4:]
    pattern = re.escape(RSPBOOT) + b'|' + re.escape(variant)
    # Some games keep the bootstrap elsewhere. The task entry still reads SP
    # status and the two DMEM task fields; a complete vector-rich IMEM image
    # and several IMEM-local jumps distinguish it from CPU code.
    entry = re.compile(rb'\x40[\x00-\x1f]\x58\x00\x8c[\x20-\x3f]\x00\x30\x8c[\x20-\x3f]\x00\x34')
    for match in entry.finditer(image):
        start = match.start()
        end = start + 0x1000
        if start % 16 or end > len(image):
            continue
        if start >= 0xd0 and (image[start-0xd0:start-0xd0+len(RSPBOOT)] in (RSPBOOT, variant)):
            continue
        if re.search(pattern, image[start:end]):
            continue
        words = struct.unpack_from('>1024I', image, start)
        targets = {word & 0x03ffffff for word in words if word >> 26 in (2, 3)}
        if (sum(map(_vector, words)) >= _MIN_VECTORS
                and sum(0x01000400 <= target < 0x01000800 for target in targets) >= 3):
            yield start, end
    for match in re.finditer(pattern, image):
        end = match.start()
        # Some audio tasks place the bootstrap immediately before their
        # 4 KiB text. Its entry initializes DMEM command pointers or reads SP status first.
        start = end + 0xd0
        stop = start + 0x1000
        if stop <= len(image) and start % 16 == 0:
            status, data, size = struct.unpack_from('>3I', image, start)
            pointers_first = image[start:start + 16] == bytes.fromhex('2018036020170f908c3c00308c3b0034')
            status_first = (status & 0xffe0ffff == 0x40005800 and data & 0xffe0ffff == 0x8c200030
                            and size & 0xffe0ffff == 0x8c200034)
            if pointers_first or status_first:
                words = struct.unpack_from('>1024I', image, start)
                branches = {word & 0x03ffffff for word in words if word >> 26 in (2, 3)}
                if (sum(map(_vector, words)) >= _MIN_VECTORS
                        and sum(0x01000400 <= target < 0x01000800 for target in branches) >= 3):
                    # The verified vector program follows libultra's 0xd0-byte RSP bootstrap. The bootstrap is
                    # RSP code too: treating it as CPU text invents a CP0 assembly function before the audio.
                    yield end, stop
        if end % 16:
            continue
        for start in range(max(0, end - 0x1000), end - 0x100, 16):
            status, data, size = struct.unpack_from('>3I', image, start)
            # The first operations read SP_STATUS and the two task DMEM
            # fields for its command list.
            status_first = (status & 0xffe0ffff == 0x40005800 and data & 0xffe0ffff == 0x8c200030
                            and size & 0xffe0ffff == 0x8c200034)
            pointers_first = image[start:start+16] == bytes.fromhex('2018036020170f908c3c00308c3b0034')
            if not (status_first or pointers_first):
                continue
            words = struct.unpack_from(f'>{(end-start)//4}I', image, start)
            if sum(map(_vector, words)) < _MIN_VECTORS:
                continue
            branches = {word & 0x03ffffff for word in words if word >> 26 in (2, 3)}
            if sum(0x01000400 <= target < 0x01000800 for target in branches) >= 3:
                yield start, end
                break


def graphics_spans(image):
    """Find a bootstrap variant and its vector-rich 4 KiB graphics program."""
    from .port import RSPBOOT

    # This bootstrap also precedes graphics text whose first instruction
    # jumps into IMEM; the vector body corroborates the entire task image.
    for match in re.finditer(re.escape(RSPBOOT), image):
        start = match.start()
        code = start + 0xd0
        end = code + 0x1000
        if start % 16 or end > len(image):
            continue
        words = struct.unpack_from('>1024I', image, code)
        first = words[0]
        targets = {word & 0x03ffffff for word in words if word >> 26 in (2, 3)}
        jump_entry = (first >> 26 == 2 and 0x01000400 <= first & 0x03ffffff < 0x01000800
                      and sum(0x01000400 <= target < 0x01000800 for target in targets) >= 3)
        # Some vector programs start with setup instead of a jump and encode their IMEM calls
        # without the 0x04000000 region bits. The known boot, entry and body must all agree.
        vector_entry = (image[code:code+12] == bytes.fromhex('4a00002cc81f201bc81e201c')
                        and sum(0x400 <= target < 0x800 for target in targets) >= 3)
        if (jump_entry or vector_entry) and sum(map(_vector, words)) >= _MIN_VECTORS:
            yield start, end

    # Some bootstrapped graphics programs fill the 4 KiB task image with
    # vector code and continue with an IMEM overlay. Its final branch and
    # vector delay slot, zero alignment and a separately framed CPU routine
    # establish where the processor changes without guessing a code boundary.
    entry = bytes.fromhex('4a00002cc81f201bc81e201c')
    for match in re.finditer(re.escape(RSPBOOT), image):
        start = match.start()
        code = start+0xd0
        end = code+0x1000
        if start % 16 or end+0x100 >= len(image) or image[code:code+len(entry)] != entry:
            continue
        words = struct.unpack_from('>1024I', image, code)
        targets = {word & 0x3ffffff for word in words if word >> 26 in (2, 3)}
        if (sum(map(_vector, words)) < _MIN_VECTORS
                or sum(0x400 <= target < 0x800 for target in targets) < 3
                or words[-1] >> 26 != 2 or not 0x400 <= words[-1] & 0x3ffffff < 0x800):
            continue
        for at in range(end+0x100, min(end+0x800, len(image)-40), 4):
            frame = int.from_bytes(image[at:at+4], 'big')
            if not is_frame(frame):
                continue
            following = struct.unpack_from('>8I', image, at+4)
            if not any(word & 0xffff0000 == 0xafbf0000 for word in following):
                continue
            if not called_extent(image, at, min(at+0x400, len(image)), 0x80000000):
                continue
            for padding in range(2, 9):
                jump_at = at-4*(padding+2)
                jump, delay = struct.unpack_from('>2I', image, jump_at)
                if (jump_at < end or jump >> 26 != 2 or not 0x400 <= jump & 0x3ffffff < 0x800
                        or not _vector(delay) or any(image[jump_at+8:at])):
                    continue
                tail = struct.unpack_from(f'>{(jump_at-end)//4}I', image, end)
                if sum(map(_vector, tail)) >= _MIN_VECTORS:
                    yield start, at
                    break
            else:
                continue
            break

    signature = bytes.fromhex('342100010900041a') + RSPBOOT[4:]
    for match in re.finditer(re.escape(signature), image):
        start = match.start()
        code = start + 0xd0
        end = code + 0x1000
        if start % 16 or end > len(image):
            continue
        words = struct.unpack_from('>1024I', image, code)
        branches = {word & 0x03ffffff for word in words if word >> 26 in (2, 3)}
        if (sum(map(_vector, words)) >= _MIN_VECTORS
                and sum(0x01000400 <= target < 0x01000800 for target in branches) >= 3):
            # A four-byte marker can precede the aligned bootstrap after a closed CPU return.
            # It belongs to the task data, not a one-instruction CPU function.
            if start >= 12 and image[start-12:start] == bytes.fromhex('03e00008000000006e736967'):
                start -= 4
            yield start, end

    # A graphics microcode family starts with vector setup. Its linked
    # overlays can extend past the 4 KiB task image, ending at the next
    # vector program or a separately recognizable CPU interrupt routine.
    entry = bytes.fromhex('4a00002cc81f201bc81e201c')
    overlay = bytes.fromhex('080007f6201f108c200c4000400b5800')
    entries = [match.start() for match in re.finditer(re.escape(entry), image)]
    for index, start in enumerate(entries):
        end = start+0x1000
        if start % 16 or end+len(overlay) > len(image) or image[end:end+len(overlay)] != overlay:
            continue
        words = struct.unpack_from('>1024I', image, start)
        targets = {word & 0x3ffffff for word in words if word >> 26 in (2, 3)}
        if (sum(map(_vector, words)) < _MIN_VECTORS
                or sum(0x400 <= target < 0x800 for target in targets) < 3):
            continue
        following = entries[index+1] if index+1 < len(entries) else 0
        if end < following <= end+0x800:
            tail = struct.unpack_from(f'>{(following-end)//4}I', image, end)
            if sum(map(_vector, tail)) >= _MIN_VECTORS:
                yield start, following
                continue
        for at in range(end+0x100, min(end+0x400, len(image)-20), 4):
            a, b, c, d, e = struct.unpack_from('>5I', image, at)
            if (a >> 16 == 0x3c0a and b >> 16 == 0x254a and c == 0x8d4b0000
                    and d == 0x316bff00 and e == 0x40086000
                    and b'\x03\xe0\x00\x08' in image[at:at+256]):
                yield start, at
                break
        else:
            # Some variants end their RSP overlay with a jump within IMEM,
            # its DMEM load delay slot and alignment, followed by a CPU frame.
            # The frame saves the return address and closes within its body.
            for at in range(end+0x100, min(end+0x400, len(image)-40), 4):
                jump, delay, pad0, pad1, frame = struct.unpack_from('>5I', image, at-16)
                if (jump >> 26 != 2 or not 0x400 <= jump & 0x3ffffff < 0x800
                        or delay != 0x8c1800cc or pad0 or pad1 or not is_frame(frame)):
                    continue
                following = struct.unpack_from('>8I', image, at+4)
                if (not any(word & 0xffff0000 == 0xafbf0000 for word in following)
                        or b'\x03\xe0\x00\x08' not in image[at:at+0x400]):
                    continue
                yield start, at
                break

    # Some games place the vector task and its overlays without an adjacent
    # bootstrap. Require two complete IMEM-sized programs and a bounded tail
    # ending immediately before a closed CPU frame.
    overlay_entry = bytes.fromhex('201f1088200c4000408c20000000000d')
    for match in re.finditer(re.escape(entry), image):
        start = match.start()
        overlay = start+0x1000
        tail = overlay+0x1000
        if (start % 16 or tail+0x100 >= len(image)
                or image[overlay:overlay+len(overlay_entry)] != overlay_entry):
            continue
        first = struct.unpack_from('>1024I', image, start)
        second = struct.unpack_from('>1024I', image, overlay)
        if (first[-1] >> 26 != 2 or not 0x400 <= first[-1] & 0x3ffffff < 0x800
                or sum(map(_vector, first)) < _MIN_VECTORS or sum(map(_vector, second)) < _MIN_VECTORS):
            continue
        for at in range(tail+0x100, min(tail+0x1000, len(image)-68), 16):
            jump, delay, zero0, zero1, frame = struct.unpack_from('>5I', image, at-16)
            if (jump >> 26 != 2 or not 0x400 <= jump & 0x3ffffff < 0x800
                    or delay != 0x8c1800cc or zero0 or zero1 or not is_frame(frame)):
                continue
            following = struct.unpack_from('>16I', image, at+4)
            suffix = struct.unpack_from(f'>{(at-tail)//4}I', image, tail)
            targets = {word & 0x3ffffff for word in suffix if word >> 26 in (2, 3)}
            if (sum(map(_vector, suffix)) >= 4 and sum(0x400 <= t < 0x800 for t in targets) >= 3
                    and any(word & 0xffff0000 == 0xafbf0000 for word in following)
                    and b'\x03\xe0\x00\x08' in image[at:at+0x100]):
                yield start, at
                break


def graphics_overlay_blocks(image):
    """Recognize a vector-rich overlay immediately following a verified graphics task."""
    entry = bytes.fromhex('4a00002cc81f201bc81e201c')
    overlay_entry = bytes.fromhex('201f1088200c4000408c20000000000d')
    for start, end in graphics_spans(image):
        if (end-start != 0x10d0 or end+0x1000 > len(image)
                or image[start+0xd0:start+0xd0+len(entry)] != entry
                or image[end:end+len(overlay_entry)] != overlay_entry):
            continue
        last = int.from_bytes(image[end-4:end], 'big')
        if last >> 26 != 2 or not 0x400 <= last & 0x3ffffff < 0x800:
            continue
        words = struct.unpack_from('>1024I', image, end)
        targets = {word & 0x3ffffff for word in words if word >> 26 in (2, 3)}
        if sum(map(_vector, words)) < _MIN_VECTORS or sum(0x400 <= t < 0x800 for t in targets) < 3:
            continue
        # Some tasks keep another vector-rich overlay immediately after this
        # block. A closing IMEM jump, padding, and a closed scalar frame bound
        # the additional source evidence; only the first overlay is classified.
        source_end = end+0x1000
        for at in range(source_end+0x100, min(end+0x3000, len(image)-68), 16):
            jump, zero0, zero1, frame = struct.unpack_from('>4I', image, at-12)
            target = jump & 0x3ffffff
            if (jump >> 26 != 2 or not (0x400 <= target < 0x800 or 0x1000400 <= target < 0x1000800)
                    or zero0 or zero1 or not is_frame(frame)):
                continue
            following = struct.unpack_from('>16I', image, at+4)
            if (not any(word & 0xffff0000 == 0xafbf0000 for word in following)
                    or not called_extent(image, at, min(at+0x400, len(image)), 0x80000000)):
                continue
            tail = struct.unpack_from(f'>{(at-source_end)//4}I', image, source_end)
            if sum(map(_vector, tail)) >= _MIN_VECTORS:
                source_end = at
                break
        yield start, source_end, end, end+0x1000

def trim(image, found, known, log=print):
    """Trim a vector-code prefix only where scalar calls establish the CPU boundary."""
    ranges = [*known, *found]
    result = []
    for start, end, vram in found:
        words = struct.unpack_from(f'>{min(end-start, _MAX_PREFIX)//4}I', image, start)
        frame = next((i for i, word in enumerate(words) if is_frame(word)), None)
        if frame is None or sum(map(_vector, words[:frame])) < _MIN_VECTORS:
            result.append((start, end, vram))
            continue
        boundary = start+frame*4
        address = vram+frame*4
        scalar = [(boundary, end, address), *(r for r in ranges if r[0] != start)]
        targets = set()
        for lo, hi, base in scalar:
            targets.update(jal_targets(struct.unpack_from(f'>{(hi-lo)//4}I', image, lo), base))
        cut = _boundary(image, words, frame, start, end, vram, targets)
        if cut > start:
            log(f'Kept {cut-start} bytes of RSP microcode outside the inferred CPU code range.')
        result.append((cut, end, vram+cut-start))
    return result


def _boundary(image, words, frame, start, end, vram, targets):
    at = start+frame*4
    address = vram+frame*4
    if address not in targets or not called_extent(image, at, end, address):
        return start
    # A directly called leaf can be the first CPU function, before the first
    # stack frame. Require it to end exactly at that frame.
    for i in range(max(1, frame-16), frame):
        if _vector(words[i-1]) and vram+4*i in targets:
            candidate = start+4*i
            if leaf_extent(image, candidate, at, vram+4*i) == at-candidate:
                at, address = candidate, vram+4*i
                break
    if not _vector(words[(at-start)//4-1]) or any(vram <= target < address for target in targets):
        return start
    return at


_MAX_LINKED = 0x8000  # libultra's bootstrap and a game's few microcode texts, linked one after another
# Words only the CPU runs: FPU and 64-bit loads and stores, cache, COP1. One of them ends the RSP's bytes.
_CPU_ONLY = frozenset((0x11, 0x2f, 0x31, 0x35, 0x37, 0x39, 0x3d, 0x3f))


def _rsp_word(word):
    """A word only RSP code has: a vector operation, a vector load or store, or a jump inside IMEM."""
    op = word >> 26
    target = word & 0x03ffffff
    return (_vector(word) or op in (0x32, 0x3a)
            or op in (2, 3) and (0x400 <= target < 0x800 or 0x01000400 <= target < 0x01000800))


def linked_regions(image, functions=(), segments=()):
    """The RSP programs a game links into its CPU image: libultra's bootstrap, then each microcode's text.

    Graphics and audio microcode text is linked as one run of RSP code after the bootstrap (rspboot), which every
    task starts with. The run ends at the next CPU function, segment or stack frame, or at a CPU-only instruction;
    it is trimmed back to its last RSP-only word (and its delay slot). A packed shooter's 12.5 KB of F3DEX, L3DEX
    and audio text sat between two code segments, unknown, because only the first 4 KiB program was recognised.
    """
    from .port import RSPBOOT

    variant = bytes.fromhex('342100010900041a') + RSPBOOT[4:]
    stops = sorted({f['rom_offset'] for f in functions if f.get('rom_offset') is not None}
                   | {s['rom_start'] for s in segments} | {len(image)})
    covered = 0
    for match in re.finditer(re.escape(RSPBOOT) + b'|' + re.escape(variant), image):
        start = match.start()
        if start % 8 or start < covered:
            continue
        limit = min(stops[bisect.bisect_right(stops, start)], start+_MAX_LINKED, len(image)) & ~3
        last = vectors = 0
        for at in range(start, limit, 4):
            word = int.from_bytes(image[at:at+4], 'big')
            if word >> 26 in _CPU_ONLY or is_frame(word):
                break
            if _rsp_word(word):
                last = at+8
                vectors += _vector(word)
        if vectors < _MIN_VECTORS:
            continue
        end = min(last, limit)
        while end < limit and end % 16 and not image[end]:
            end += 1
        covered = end
        yield dict(offset=start, size=end-start, kind='microcode', label='RSP microcode', confidence='validated',
                   reason=f'libultra\u2019s RSP bootstrap and the microcode text linked after it: {vectors} vector '
                          'instructions, ending before the next CPU code.')
