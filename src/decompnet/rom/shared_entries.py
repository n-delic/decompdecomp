"""Identify independently called prefixes that share a following entry."""

from collections import Counter, defaultdict
from itertools import chain

# These instructions have no control transfer or delay slot. More complex
# prefixes remain visible to boundary review until they can be proven safe.
_STRAIGHT = frozenset(('addiu', 'lui', 'lwc1', 'add.s', 'lw', 'sw', 'sll', 'srl', 'addu', 'subu', 'sh', 'ori'))


def _straight(line):
    if line.word == 0:  # a real NOP can be part of a load-delay schedule
        return True
    if line.mnemonic.lower() in _STRAIGHT:
        return True
    # A move between argument registers (OR with zero) is a common entry
    # shim into an independently called vector routine's shared tail.
    word = line.word
    return (line.mnemonic.lower() == 'or' and word >> 26 == 0 and word & 0x7ff == 0x25
            and (word >> 16) & 31 == 0 and 4 <= (word >> 21) & 31 <= 7
            and 4 <= (word >> 11) & 31 <= 7)


def _aligned_pointer(image, word):
    at = image.find(word)
    while at >= 0:
        if at % 4 == 0:
            return True
        at = image.find(word, at + 1)
    return False


def _branching_prefix(fn, image, console, references):
    """Prove a bounded prefix can reach its end without a second entry."""
    order = 'big' if console.big_endian else 'little'
    lines = fn.lines
    if (not lines or len(lines) * 4 != fn.size
            or any(line.vram != fn.vram + 4 * i or line.rom != fn.rom + 4 * i
                   for i, line in enumerate(lines))
            or image[fn.rom:fn.rom + fn.size] != b''.join(line.word.to_bytes(4, order) for line in lines)):
        return False
    allowed = {'slt', 'mfhi', 'mflo', 'swc1'}
    branches = {}
    delayed = set()
    for i, line in enumerate(lines):
        op = line.word >> 26
        if op in (4, 5, 6, 7):
            delta = line.word & 0xffff
            dest = i + 1 + (delta - 0x10000 if delta & 0x8000 else delta)
            if not 0 <= dest < len(lines):
                return False
            branches[i] = dest
            delayed.add(i + 1)
        elif op == 3:
            delayed.add(i + 1)
        elif not (_straight(line) or line.mnemonic.lower() in allowed):
            return False
    if any(i >= len(lines) or lines[i].word >> 26 in (2, 3, 4, 5, 6, 7) for i in delayed):
        return False
    for target, source, kind in references:
        if fn.vram < target < fn.vram + fn.size:
            if kind != 'branch' or not fn.vram <= source < fn.vram + fn.size:
                return False
    if any(_aligned_pointer(image, address.to_bytes(4, order))
           for address in range(fn.vram + 4, fn.vram + fn.size, 4)):
        return False
    pending, seen = [0], set()
    while pending:
        i = pending.pop()
        if i == len(lines):
            return True
        if i > len(lines) or i in seen:
            continue
        seen.add(i)
        if i in branches:
            word = lines[i].word
            op, rs, rt = word >> 26, (word >> 21) & 31, (word >> 16) & 31
            if op == 4 and rs == rt:
                pending.append(branches[i])
            elif op == 5 and rs == rt:
                pending.append(i + 2)
            else:
                pending.extend((branches[i], i + 2))
        elif lines[i].word >> 26 == 3:
            pending.append(i + 2)
        else:
            pending.append(i + 1)
    return False


def intentional(functions, console, segments, image=None):
    """Return evidence for independently called MIPS entries sharing a tail.

    This does not classify code as handwritten assembly or make a C match: it
    records that the extent is an intentional entry into a shared tail.
    """
    if console.arch != 'mips':
        return {}
    counts = Counter(fn.vram for fn in functions)
    by_address = {fn.vram: fn for fn in functions if counts[fn.vram] == 1}
    calls, transfers, direct_edges = defaultdict(set), set(), []
    for fn in functions:
        for line in fn.lines:
            op = line.word >> 26
            if op in (2, 3):
                dest = ((line.vram + 4) & 0xf0000000) | ((line.word & 0x3ffffff) << 2)
                transfers.add(dest)
                direct_edges.append((dest, line.vram, 'call' if op == 3 else 'branch'))
                if op == 3:
                    calls[dest].add(fn.vram)
            elif op in (1, 4, 5, 6, 7, 20, 21, 22, 23) or op == 17 and (line.word >> 21) & 31 == 8:
                delta = line.word & 0xffff
                dest = line.vram + 4 + (delta - 0x10000 if delta & 0x8000 else delta) * 4
                transfers.add(dest)
                direct_edges.append((dest, line.vram, 'branch'))
    result = {}
    raw_references = None

    def mapped_references():
        nonlocal raw_references
        if raw_references is None:
            from ..arch.mips_references import references

            # Keep only addresses that could affect a candidate prefix or its
            # optional gap; a large game can contain millions of other edges.
            interesting = set()
            for candidate in functions:
                if not 0 < candidate.size <= 256 or candidate.vram not in calls:
                    continue
                if not any((tail := by_address.get(candidate.vram + candidate.size + gap)) is not None
                           and tail.vram in calls for gap in (0, 4)):
                    continue
                interesting.update(range(candidate.vram + 4, candidate.vram + candidate.size + 4, 4))
            raw_references = [(target, segment.vram + at - segment.rom_start, kind)
                              for segment in segments
                              for target, at, kind in references(image, segment.rom_start,
                                                                  min(segment.rom_end, len(image)), segment.vram,
                                                                  big_endian=console.big_endian)
                              if target in interesting]
        return raw_references

    for fn in functions:
        if fn.piece or not 0 < fn.size <= 256 or counts[fn.vram] != 1 or fn.vram not in calls:
            continue
        owners = [segment for segment in segments if segment.contains(fn.vram, fn.size + 4)]
        if (len(owners) != 1 or owners[0].name != fn.segment
                or owners[0].vram - owners[0].rom_start != fn.vram - fn.rom):
            continue
        tail = by_address.get(fn.vram + fn.size)
        if tail is None and image is not None:
            tail = by_address.get(fn.vram + fn.size + 4)
        if tail is None or tail.vram not in calls:
            continue
        simple = (all(_straight(line) for line in fn.lines) and not any(
            at in transfers for at in range(fn.vram + 4, fn.vram + fn.size, 4)))
        if not simple and (image is None
                           or any(other is not fn and other.vram < fn.vram + fn.size
                                  and other.vram + other.size > fn.vram for other in functions)
                           or not _branching_prefix(fn, image, console, chain(mapped_references(), direct_edges))):
            continue
        tail = by_address.get(fn.vram + fn.size)
        gap = 0
        if tail is None and image is not None:
            gap = 4
            address = fn.vram + fn.size
            tail = by_address.get(address + gap)
            if tail is None:
                continue
            # A gap is safe only if no mapped instruction or aligned stored pointer
            # can enter it, including bytes absent from the function list.
            word = address.to_bytes(4, 'big' if console.big_endian else 'little')
            if (any(target == address for target, _, _ in mapped_references()) or address in transfers or image[fn.rom + fn.size:fn.rom + fn.size + 4] != bytes(4)
                    or _aligned_pointer(image, word)
                    or any(other is not fn and other.vram <= address < other.vram + other.size
                           for other in functions)):
                continue
        if (tail is None or tail.piece or tail.size < 8 or tail.vram not in calls or tail.rom != fn.rom + fn.size + gap
                or tail.segment != fn.segment or not owners[0].contains(tail.vram, tail.size)
                or tail.rom + tail.size > owners[0].rom_end
                or not calls[fn.vram] - {fn.vram, tail.vram}
                or not calls[tail.vram] - {fn.vram, tail.vram} or console.boundary_reason(b''.join(
                    line.word.to_bytes(4, 'big' if console.big_endian else 'little') for line in tail.lines))):
            continue
        result[fn.name] = {'tail': tail.name, 'tail_vram': tail.vram,
                           'evidence': 'Both entries have independent direct calls; the prefix falls through into the complete shared tail'
                                       + (' through a verified NOP.' if gap else '.')}
    return result
