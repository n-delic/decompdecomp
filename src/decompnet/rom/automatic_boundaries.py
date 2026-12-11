"""Normalize proven scalar-MIPS import extents; uncertain ownership stays with review.

Only frozen disassembly is changed, before it becomes project work. A balanced,
closed single-frame body may cross generated fragment boundaries, but not explicit
symbols, data, independent references, image gaps or competing mappings.
"""
import heapq
import json
import os
import re
import struct
import subprocess
import tempfile
from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import replace

from ..arch.mips import JR_RA, is_frame
from ..arch.mips_code_recovery import called_extent, leaf_extent


def _has_delay_slot(word):
    import rabbitizer
    return rabbitizer.Instruction(word).hasDelaySlot()


def _continuation_frame(head):
    if head is None or not head.lines:
        return 0
    frame = head.lines[0].word
    if len(head.lines) > 1 and frame >> 26 == 0x31 and (frame >> 21) & 31 != 29:
        # A compiler can schedule an independent floating-point load before opening its frame.
        frame = head.lines[1].word
    return frame if frame & 0xffff0000 == 0x27bd0000 and frame & 0x8000 else 0


def _unentered_framed_continuation(head, tail, owner, entered, referenced, data_index):
    frame = _continuation_frame(head)
    if (not frame or owner(tail)[0] < 0 or owner(head) != owner(tail)
            or head.rom + head.size != tail.rom or head.vram + head.size != tail.vram
            or tail.size < 8 or not tail.lines or is_frame(tail.lines[0].word)
            or any(line.word == JR_RA for line in head.lines)
            or tail.lines[-2].word != JR_RA or tail.lines[-1].word != 0x27bd0000 | ((-frame) & 0xffff)
            or tail.vram in entered or referenced(tail) or data_index.overlaps(head.rom, tail.rom + tail.size)):
        return False
    import rabbitizer
    last = rabbitizer.Instruction(head.lines[-1].word)
    return (last.isValid() and not last.hasDelaySlot()
            and not rabbitizer.Instruction(tail.lines[0].word).hasDelaySlot()
            and (len(head.lines) < 2 or not rabbitizer.Instruction(head.lines[-2].word).hasDelaySlot())
            and last.getOpcodeName() not in ('eret', 'break', 'syscall', 'teq', 'tne', 'tge', 'tgeu', 'tlt', 'tltu'))


def _has_address_in_range(sorted_addrs, lo, hi):
    """Return True if any address in sorted_addrs satisfies lo <= addr < hi."""
    if lo >= hi or not sorted_addrs:
        return False
    idx = bisect_left(sorted_addrs, lo)
    return idx < len(sorted_addrs) and sorted_addrs[idx] < hi


class _DataIntervalIndex:
    """O(log N) overlap check for DataSymbol lists that may grow during repair."""

    def __init__(self, data):
        self._data = data
        self._synced_len = -1
        self._starts = []
        self._max_ends = []

    def _sync(self):
        n = len(self._data)
        if n == self._synced_len:
            return
        intervals = sorted((d.rom, d.rom + d.size) for d in self._data if d.rom is not None)
        self._starts = [a for a, _ in intervals]
        max_ends = []
        hi = -1
        for _, b in intervals:
            if b > hi:
                hi = b
            max_ends.append(hi)
        self._max_ends = max_ends
        self._synced_len = n

    def overlaps(self, lo, hi):
        """Return True iff any d in data has d.rom is not None and d.rom < hi and lo < d.rom + d.size."""
        self._sync()
        idx = bisect_left(self._starts, hi)
        return idx > 0 and self._max_ends[idx - 1] > lo


def _has_aligned_word(image, word_bytes):
    """Return True if word_bytes appears at a 4-byte aligned offset in image."""
    pos = image.find(word_bytes, 0)
    while pos >= 0:
        if pos % 4 == 0:
            return True
        pos = image.find(word_bytes, pos + 1)
    return False


def _find_aligned_hits(image, needle, limit=3):
    """Find up to `limit` 4-byte aligned offsets of needle in image."""
    hits = []
    pos = image.find(needle, 0)
    while pos >= 0:
        if pos % 4 == 0:
            hits.append(pos)
            if len(hits) >= limit:
                break
        pos = image.find(needle, pos + 1)
    return hits


def _owned_partition(group, cuts, padding):
    """Reject a partition that begins a function in an unowned alignment gap."""
    ordered = sorted(cuts)
    spans = [(a, b) for a, b in zip(ordered, ordered[1:]) if (a, b) not in padding]
    return spans if all(any(fn.rom <= a < fn.rom + fn.size for fn in group) for a, _ in spans) else None


def _sibling_scoped_reference(source, target, bank, segments, image, order):
    """A branch in a different occupant names its own mapped bytes."""
    sources = [segment for segment in segments if segment.rom_start <= source < segment.rom_end]
    if len(sources) != 1 or not bank.exclusive_ram_id:
        return False
    other = sources[0]
    mapping = other.vram-other.rom_start
    if not 0 <= source <= len(image)-4:
        return False
    word = int.from_bytes(image[source:source+4], order)
    op = word >> 26
    pc = source+mapping
    if op in (2, 3):
        destination = ((pc+4) & 0xf0000000) | ((word & 0x3ffffff) << 2)
    elif op in (1, 4, 5, 6, 7, 20, 21, 22, 23) or op == 17 and (word >> 21) & 31 == 8:
        offset = word & 0xffff
        destination = pc+4+(offset-0x10000 if offset & 0x8000 else offset)*4
    else:
        return False
    return (destination == target and other.exclusive_ram_id == bank.exclusive_ram_id
            and mapping != bank.vram-bank.rom_start
            and any(segment.exclusive_ram_id == bank.exclusive_ram_id
                    and segment.vram-segment.rom_start == mapping and segment.contains(target, 4)
                    for segment in segments))


def _tables_for_bank(tables, segments, bank):
    """Keep shared tables and this occupant, excluding other occupants of its slot."""
    if not bank.exclusive_ram_id:
        return tables
    mapping = bank.vram - bank.rom_start
    excluded = {(s.rom_start, s.rom_end, s.vram) for s in segments
                if s.exclusive_ram_id == bank.exclusive_ram_id and s.vram-s.rom_start != mapping}
    return [table for table in tables
            if (table['rom_start'], table['rom_end'], table['vram']) not in excluded]


def _external_entries(first, last, named_addresses, destinations, references):
    """Only entries in these adjacent bodies can prevent their join."""
    lo, hi = first.vram, last.vram+last.size
    named = named_addresses[bisect_left(named_addresses, lo):bisect_left(named_addresses, hi)]
    targets = destinations[bisect_left(destinations, lo):bisect_left(destinations, hi)]
    return set(named) | {address for address in targets
                         if any(not first.rom <= source < last.rom+last.size
                                for source, _ in references[address])}


def _restore_original_delay_slots(functions, original_entries, image, order):
    """Keep an original transfer's delay word even when it is also a separate entry."""
    out = []
    for fn in functions:
        original = original_entries.get((fn.rom, fn.vram))
        if (fn.lines and _has_delay_slot(fn.lines[-1].word) and original is not None
                and original.size >= fn.size + 4
                and all(a.rom == b.rom and a.vram == b.vram and a.word == b.word
                        for a, b in zip(fn.lines, original.lines))):
            delay = original.lines[len(fn.lines)]
            if (delay.rom == fn.rom + fn.size and delay.vram == fn.vram + fn.size
                    and image[delay.rom:delay.rom + 4] == delay.word.to_bytes(4, order)):
                fn = replace(fn, lines=fn.lines + [delay])
        out.append(fn)
    return out


_AT = re.compile(r'\$(?:at|1)\b')
_HI = re.compile(r'%hi\(([^)]+)\)')
_LO = re.compile(r'%lo\(([^)]+)\)')


def _indexed_store_references(fn):
    """Symbolic addresses used only for an indexed store, without escaping in $at.

    A different overlay can store to RAM occupied by a function in this image.
    Splat names that data address after the function, but the store does not
    establish a callable entry. Decline uncertain control flow or any use of
    the computed address before $at is overwritten.
    """
    lines = fn.lines
    if any(b.rom != a.rom + 4 or b.vram != a.vram + 4 for a, b in zip(lines, lines[1:])):
        return {}
    by_vram = {line.vram: i for i, line in enumerate(lines)}

    def unsafe(line):
        return (line.mnemonic.startswith('.') or _AT.search(line.operands)
                or line.mnemonic.lower() in ('eret', 'syscall', 'break', 'teq', 'tne', 'tge', 'tgeu', 'tlt', 'tltu',
                                              'teqi', 'tnei', 'tgei', 'tgeiu', 'tlti', 'tltiu'))

    def dies_after(start):
        pending, seen = [start], set()
        while pending:
            i = pending.pop()
            if i in seen:
                continue
            if i < 0 or i >= len(lines) or len(seen) >= 512:
                return False
            seen.add(i)
            line = lines[i]
            word, op = line.word, line.word >> 26
            if op == 15 and (word >> 16) & 31 == 1:
                continue  # an unconditional overwrite
            if unsafe(line):
                return False
            if not _has_delay_slot(word):
                pending.append(i + 1)
                continue
            if i + 1 >= len(lines):
                return False
            delay = lines[i + 1]
            if unsafe(delay) or _has_delay_slot(delay.word):
                return False
            if word == JR_RA:
                continue
            if op == 2:
                target = ((line.vram + 4) & 0xf0000000) | ((word & 0x3ffffff) << 2)
                if target not in by_vram:
                    return False
                pending.append(by_vram[target])
            elif op in (1, 4, 5, 6, 7, 20, 21, 22, 23) or op == 17 and (word >> 21) & 31 == 8:
                if op == 1 and (word >> 16) & 31 in (16, 17, 18, 19):
                    return False  # a linking branch may pass the register to its callee
                delta = word & 0xffff
                target = line.vram + 4 + (delta - 0x10000 if delta & 0x8000 else delta) * 4
                if target not in by_vram:
                    return False
                pending.extend((i + 2, by_vram[target]))
            else:
                return False  # calls and indirect transfers can consume $at
        return True

    out = defaultdict(set)
    for i in range(len(lines) - 2):
        high, add, store = lines[i:i + 3]
        a, b, c = high.word, add.word, store.word
        if not (a >> 26 == 15 and (a >> 16) & 31 == 1
                and i > 0 and not _has_delay_slot(lines[i - 1].word)
                and add.rom == high.rom + 4 and store.rom == add.rom + 4
                and add.vram == high.vram + 4 and store.vram == add.vram + 4
                and b >> 26 == 0 and b & 63 == 33 and (b >> 21) & 31 == 1
                and (b >> 11) & 31 == 1 and (b >> 16) & 31 != 1
                and c >> 26 in (40, 41, 43, 57) and (c >> 21) & 31 == 1
                and ((c >> 16) & 31 != 1 or c >> 26 == 57)):
            continue
        hi, lo = _HI.search(high.operands), _LO.search(store.operands)
        if not hi or not lo or hi.group(1) != lo.group(1) or not dies_after(i + 3):
            continue
        symbol = re.match(r'\s*([\w.$]+)', hi.group(1))
        if symbol:
            out[high.rom].add(symbol[1])
            out[store.rom].add(symbol[1])
    return out


_OPERAND_SYMBOL = re.compile(r'[\w.]+(?:\s*([+-])\s*(0[xX][0-9a-fA-F]+|[0-9]+)(?![\w.])(?=\s*(?:[),]|$)))?')


def _operand_symbols(operands, names):
    """Resolve a symbol's literal addend so a reference protects its actual entry."""
    for match in _OPERAND_SYMBOL.finditer(operands):
        token = re.match(r'[\w.]+', match.group()).group()
        if token not in names:
            continue
        address = names[token]
        if match.group(1):
            value = match.group(2)
            delta = int(value, 16 if value.lower().startswith('0x') else 10)
            address = (address + (delta if match.group(1) == '+' else -delta)) & 0xffffffff
        yield token, address


def _scan_image_and_references_python(functions, image, console, starts, slots, store_tails, shared, names):
    """Pure-Python full-ROM pointer scan and per-instruction reference extraction."""
    fmt = '>I' if console.big_endian else '<I'
    zero_entries = {fn.vram for fn in functions if fn.size == 4 and not fn.lines[0].word}
    pointers = {w for i, (w,) in enumerate(struct.iter_unpack(fmt, image[:len(image) // 4 * 4]))
                if w in starts and not any(s.contains(w, 4) for s in slots)
                and (w not in zero_entries or not console.import_pointer_is_data(image, 4 * i))}
    references = defaultdict(set)
    direct_calls = set()
    transfer_targets = set()
    shared_calls = set(shared)
    reference_bodies = {}
    for fn in functions:
        store_refs = _indexed_store_references(fn) if slots else {}
        for index, line in enumerate(fn.lines):
            op = line.word >> 26
            # A conditional link with a transfer in its delay slot has no defined MIPS execution. In particular,
            # instruction-shaped data can look like a call into the middle of a real framed function. Do not
            # treat that impossible link as an independent entry, while retaining all ordinary calls and pointers.
            if (op == 1 and (line.word >> 16) & 31 in (16, 17, 18, 19) and index + 1 < len(fn.lines)
                    and _has_delay_slot(fn.lines[index + 1].word)):
                continue
            if op in (2, 3):
                dest = ((line.vram + 4) & 0xf0000000) | ((line.word & 0x3ffffff) << 2)
                references[dest].add((line.rom, fn.segment))
                transfer_targets.add(dest)
                if op == 3 and (dest, line.rom, fn.segment) not in shared_calls:
                    direct_calls.add(dest)
            elif op in (1, 4, 5, 6, 7, 20, 21, 22, 23) or op == 17 and (line.word >> 21) & 31 == 8:
                delta = line.word & 0xffff
                dest = line.vram + 4 + (delta - 0x10000 if delta & 0x8000 else delta) * 4
                references[dest].add((line.rom, fn.segment))
                transfer_targets.add(dest)
            for token, address in _operand_symbols(line.operands, names):
                if (address in store_tails and token in store_refs.get(line.rom, ())
                        and any(s.contains(address, 4) and not s.rom_start <= line.rom < s.rom_end for s in slots)):
                    continue
                references[address].add((line.rom, fn.segment))
                reference_bodies[line.rom] = fn
    return pointers, references, direct_calls, transfer_targets, reference_bodies


def _scan_image_and_references_rust(functions, image, console, starts, slots, store_tails, shared, names):
    """Run `decomp-mcp-gateway automatic-boundaries` when available; return None on missing binary or error."""
    from ..app import mcp_gateway
    exe = mcp_gateway.program()
    if exe is None:
        return None
    zero_entries = {fn.vram for fn in functions if fn.size == 4 and not fn.lines[0].word}
    func_payload = []
    # Normalize expressions before sending them to the gateway, including older
    # installed workers that only understand plain symbol tokens.
    gateway_names = dict(names)
    aliases = {}

    def normalized(operands):
        def substitute(match):
            resolved = list(_operand_symbols(match.group(), names))
            if not resolved or not match.group(1):
                return match.group()
            token, address = resolved[0]
            key = (token, address)
            if key not in aliases:
                alias = f'__decomp_offset_{len(aliases)}'
                while alias in gateway_names:
                    alias += '_'
                aliases[key] = alias
                gateway_names[alias] = address
            return aliases[key]
        return _OPERAND_SYMBOL.sub(substitute, operands)

    for fn in functions:
        store_refs = _indexed_store_references(fn) if slots else {}
        normalized_lines = [(line, normalized(line.operands)) for line in fn.lines]
        func_payload.append({
            'segment': fn.segment,
            'lines': [
                {'rom': line.rom, 'vram': line.vram, 'word': line.word, 'operands': operands}
                for line, operands in normalized_lines
            ],
            'store_refs': [
                [rom, aliases.get((sym, address), sym)]
                for rom, syms in store_refs.items()
                for sym in syms
                for line in fn.lines if line.rom == rom
                for token, address in _operand_symbols(line.operands, names) if token == sym
            ],
        })
    payload = {
        'big_endian': bool(console.big_endian),
        'starts': list(starts),
        'zero_entries': list(zero_entries),
        'slots': [
            {'vram': s.vram, 'rom_start': s.rom_start, 'rom_end': s.rom_end}
            for s in slots
        ],
        'store_tails': list(store_tails),
        'shared_calls': [[dest, off, seg] for dest, off, seg in shared],
        'names': gateway_names,
        'functions': func_payload,
    }
    tmp_path = None
    try:
        if len(image) > 65536:
            with tempfile.NamedTemporaryFile(prefix='decomp-ab-', suffix='.bin', delete=False) as tmp:
                tmp.write(image)
                tmp_path = tmp.name
            payload['image_path'] = tmp_path
        else:
            payload['image_hex'] = bytes(image).hex()
        try:
            proc = subprocess.run(
                [str(exe), 'automatic-boundaries'],
                input=json.dumps(payload),
                text=True,
                capture_output=True,
                timeout=120,
            )
        except (OSError, subprocess.SubprocessError):
            return None
    finally:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    if proc.returncode != 0:
        return None
    try:
        raw = json.loads(proc.stdout)
    except ValueError:
        return None
    pointers = set(raw['pointers'])
    for addr, offsets in raw['zero_entry_offsets']:
        if any(not console.import_pointer_is_data(image, off) for off in offsets):
            pointers.add(addr)
    references = defaultdict(set)
    for dest, rom, seg in raw['references']:
        references[dest].add((rom, seg))
    direct_calls = set(raw['direct_calls'])
    transfer_targets = set(raw['transfer_targets'])
    reference_bodies = {rom: functions[idx] for rom, idx in raw['reference_bodies']}
    return pointers, references, direct_calls, transfer_targets, reference_bodies


def _scan_image_and_references(functions, image, console, starts, slots, store_tails, shared, names):
    """Scan ROM pointers and extract instruction references, preferring the Rust worker."""
    result = _scan_image_and_references_rust(functions, image, console, starts, slots, store_tails, shared, names)
    if result is not None:
        return result
    return _scan_image_and_references_python(functions, image, console, starts, slots, store_tails, shared, names)


def _discard_payload_pointers(pointers, image, order, ranges):
    """Keep an address if any aligned occurrence lies outside proven payloads."""
    if not ranges or not pointers:
        return pointers
    candidates = set()
    for lo, hi in ranges:
        for offset in range((lo+3)&~3, hi-3, 4):
            value = int.from_bytes(image[offset:offset+4],order)
            if value in pointers:
                candidates.add(value)
    for value in candidates:
        word, start = value.to_bytes(4,order), 0
        while (offset := image.find(word,start)) >= 0:
            start = offset+1
            if offset % 4 == 0 and not any(lo <= offset and offset+4 <= hi for lo,hi in ranges):
                break
        else:
            pointers.discard(value)
    return pointers


def _closed_loop_tails(functions, image, order, console, owner, explicit, references, direct_calls, data):
    """Leave unentered words after a closed self-loop out of its function."""
    from ..arch.mips_gaps import extent

    result, removed = [], set()
    ordered = sorted(functions, key=lambda fn: (owner(fn), fn.rom))
    for i, fn in enumerate(ordered):
        following = ordered[i+1] if i+1 < len(ordered) else None
        if (following is None or owner(fn)[0] < 0 or owner(fn) != owner(following)
                or fn.rom+fn.size != following.rom or fn.vram+fn.size != following.vram
                or following.vram % 16 or following.vram not in direct_calls or not is_frame(fn.lines[0].word)
                or not any(not fn.rom <= src < fn.rom+fn.size for src, _ in references.get(fn.vram, ()))):
            result.append(fn)
            continue
        cut = None
        for tail in (4, 8, 12):
            k = len(fn.lines)-tail//4
            if k < 2:
                continue
            loop, delay = fn.lines[k-2:k]
            if loop.word != 0x08000000 | ((loop.vram >> 2) & 0x3ffffff) or delay.word:
                continue
            start = fn.vram+4*k
            if (any(references.get(a) for a in range(start,fn.vram+fn.size,4))
                    or any(d.rom is not None and d.rom < fn.rom+fn.size and fn.rom+4*k < d.rom+d.size for d in data)):
                continue
            # A swallowed callback can be a second independent root. Follow every
            # externally named, branched-to, stored or directly materialized root.
            roots = {fn.vram} | {a for a in explicit | set(fn.entry_aliases)
                                 if fn.vram <= a < fn.vram+fn.size}
            for address in range(fn.vram+4,fn.vram+fn.size,4):
                if any(not fn.rom <= src < fn.rom+fn.size for src, _ in references.get(address, ())):
                    roots.add(address)
            fmt = '>I' if order == 'big' else '<I'
            roots.update(word for (word,) in struct.iter_unpack(fmt,image[:len(image)//4*4])
                         if fn.vram <= word < fn.vram+fn.size and word%4 == 0)
            for body in functions:
                for index, line in enumerate(body.lines):
                    w = line.word
                    if w >> 26 != 15 or not (reg := (w >> 16) & 31):
                        continue
                    high = (w & 0xffff) << 16
                    for later in body.lines[index+1:index+9]:
                        v = later.word
                        if v >> 26 in (9,13) and (v >> 21) & 31 == reg:
                            low = v & 0xffff
                            value = (high+(low-0x10000 if v >> 26 == 9 and low & 0x8000 else low)) & 0xffffffff
                            if fn.vram <= value < fn.vram+fn.size and value%4 == 0:
                                roots.add(value)
                            break
            if any(root >= start for root in roots):
                continue
            flows = [(root,extent(image,fn.rom+root-fn.vram,fn.rom+fn.size,root,order,console.cpu_variant))
                     for root in roots]
            if (any(not flow['flow_bounded'] or root+flow['extent_bytes'] > start for root,flow in flows)
                    or max(root+flow['extent_bytes'] for root,flow in flows) != start):
                continue
            if image[fn.rom:fn.rom+fn.size] != b''.join(line.word.to_bytes(4,order) for line in fn.lines):
                continue
            cut = k
            break
        if cut is None:
            result.append(fn)
        else:
            removed.update(line.rom for line in fn.lines[cut:])
            result.append(replace(fn,lines=fn.lines[:cut],labels={a for a in fn.labels if a < fn.vram+4*cut}))
    replacements = {id(old):new for old,new in zip(ordered,result)}
    return [replacements[id(fn)] for fn in functions], removed



def _unentered_call_before_prologue(functions, data, image, console, segments, owner, explicit, pointers, references):
    """Keep an independently entered closed body after an unentered post-return word."""
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    order = 'big' if console.big_endian else 'little'
    ordered = sorted(functions, key=lambda fn: (owner(fn), fn.rom))
    names = {fn.name for fn in functions}
    candidates = {fn.vram+4 for previous, fn in zip(ordered, ordered[1:])
                  if len(previous.lines) >= 2 and fn.lines and previous.rom+previous.size == fn.rom
                  and previous.lines[-2].word == JR_RA and fn.lines[0].word >> 26 == 3}
    targets = candidates | {entry-4 for entry in candidates}
    source_lines = {line.rom for fn in functions for line in fn.lines}
    address_refs = defaultdict(set)
    if candidates and console.big_endian:
        for segment in segments:
            for target, source, kind in raw_references(
                    image, segment.rom_start, min(segment.rom_end, len(image)), segment.vram):
                if target in targets and source in source_lines:
                    address_refs[target].add(source)
    replacements, removed = {}, set()
    for previous, fn in zip(ordered, ordered[1:]):
        if (owner(fn)[0] < 0 or owner(fn) != owner(previous)
                or previous.rom+previous.size != fn.rom or previous.vram+previous.size != fn.vram
                or len(previous.lines) < 2 or len(fn.lines) < 3
                or previous.lines[-2].word != JR_RA or fn.lines[0].word >> 26 != 3
                or fn.name != f'func_{fn.vram:08X}' or fn.entry_aliases
                or fn.vram in explicit or fn.vram in pointers or references.get(fn.vram)
                or address_refs.get(fn.vram)
                or fn.vram in fn.labels or fn.vram.to_bytes(4, order) in image):
            continue
        restore = previous.lines[-1].word
        if restore >> 16 != 0x27bd or not 0 < (restore & 0xffff) <= 0x400:
            continue
        entry = fn.vram+4
        if (f'func_{entry:08X}' in names or not (any(
                not fn.rom <= source < fn.rom+fn.size for source, _ in references.get(entry, ()))
                or any(not fn.rom <= source < fn.rom+fn.size for source in address_refs.get(entry, ())))
                or any(d.rom is not None and d.rom < fn.rom+4 and fn.rom < d.rom+d.size for d in data)
                or sum(s.rom_start < fn.rom+fn.size and fn.rom < s.rom_end for s in segments) != 1
                or sum(s.vram < fn.vram+fn.size and fn.vram < s.vram+s.rom_end-s.rom_start
                       for s in segments) != 1):
            continue
        if image[fn.rom:fn.rom+fn.size] != b''.join(line.word.to_bytes(4, order) for line in fn.lines):
            continue
        if called_extent(image, fn.rom+4, fn.rom+fn.size, entry, big_endian=console.big_endian,
                         cpu=console.cpu_variant, asm_check=console.asm_reason) != fn.size-4:
            continue
        replacements[id(fn)] = replace(fn, name=f'func_{entry:08X}', vram=entry, rom=fn.rom+4,
                                        lines=fn.lines[1:], labels={a for a in fn.labels if a >= entry})
        data.append(DataSymbol(f'D_{fn.vram:08X}', fn.vram, fn.rom, 4, 'data', boundary_proven=True))
        removed.add(fn.rom)
    return [replacements.get(id(fn), fn) for fn in functions], removed


def _unentered_prefix_before_frame(functions, data, image, console, segments, owner, explicit, pointers, references):
    """Trim unentered prefix words before an independently entered closed function."""
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    order = 'big' if console.big_endian else 'little'
    names = {fn.name for fn in functions}
    candidates = []
    for fn in functions:
        if (owner(fn)[0] < 0 or len(fn.lines) < 3 or fn.name != f'func_{fn.vram:08X}'
                or fn.entry_aliases or is_frame(fn.lines[0].word)):
            continue
        for k in range(1, min(8, len(fn.lines) - 1)):
            entry = fn.vram + 4 * k
            if is_frame(fn.lines[k].word) and (k <= 4 or entry % 32 == 0):
                candidates.append((fn, k, True))
                break
            if entry % 16 == 0 and (k <= 3 or entry % 32 == 0):
                candidates.append((fn, k, False))
    if not candidates:
        return functions, set()
    targets = set()
    for fn, k, _ in candidates:
        for i in range(k + 1):
            targets.add(fn.vram + 4 * i)
    source_lines = {line.rom for fn in functions for line in fn.lines}
    address_refs = defaultdict(set)
    if console.big_endian:
        for segment in segments:
            for target, source, kind in raw_references(
                    image, segment.rom_start, min(segment.rom_end, len(image)), segment.vram):
                if target in targets and source in source_lines:
                    address_refs[target].add(source)
    replacements, removed = {}, set()
    for fn, k, framed in candidates:
        if id(fn) in replacements:
            continue
        prefix_bytes = 4 * k
        entry = fn.vram + prefix_bytes
        if (f'func_{entry:08X}' in names
                or any(a in explicit or a in pointers or references.get(a)
                       or address_refs.get(a) or a in fn.labels or a.to_bytes(4, order) in image
                       for a in range(fn.vram, entry, 4))):
            continue
        if not (any(not fn.rom <= source < fn.rom + fn.size for source, _ in references.get(entry, ()))
                or any(not fn.rom <= source < fn.rom + fn.size for source in address_refs.get(entry, ()))):
            continue
        if not framed:
            if fn.rom < 8 or int.from_bytes(image[fn.rom - 8:fn.rom - 4], order) != JR_RA:
                continue
        if (any(d.rom is not None and d.rom < fn.rom + prefix_bytes and fn.rom < d.rom + d.size for d in data)
                or sum(s.rom_start < fn.rom + fn.size and fn.rom < s.rom_end for s in segments) != 1
                or sum(s.vram < fn.vram + fn.size and fn.vram < s.vram + s.rom_end - s.rom_start
                       for s in segments) != 1):
            continue
        if image[fn.rom:fn.rom + fn.size] != b''.join(line.word.to_bytes(4, order) for line in fn.lines):
            continue
        expected = fn.size - prefix_bytes
        if framed:
            if called_extent(image, fn.rom + prefix_bytes, fn.rom + fn.size, entry, big_endian=console.big_endian,
                             cpu=console.cpu_variant, asm_check=console.asm_reason) != expected:
                continue
        else:
            if (leaf_extent(image, fn.rom + prefix_bytes, fn.rom + fn.size, entry, big_endian=console.big_endian,
                            cpu=console.cpu_variant, asm_check=console.asm_reason) != expected
                    and called_extent(image, fn.rom + prefix_bytes, fn.rom + fn.size, entry,
                                      big_endian=console.big_endian, cpu=console.cpu_variant,
                                      asm_check=console.asm_reason) != expected):
                continue
        replacements[id(fn)] = replace(fn, name=f'func_{entry:08X}', vram=entry, rom=fn.rom + prefix_bytes,
                                       lines=fn.lines[k:], labels={a for a in fn.labels if a >= entry})
        data.append(DataSymbol(f'D_{fn.vram:08X}', fn.vram, fn.rom, prefix_bytes, 'data', boundary_proven=True))
        removed.add(fn.rom)
    return [replacements.get(id(fn), fn) for fn in functions], removed


def _unentered_thread_prefixes(functions, data, image, console, segments, owner, explicit, pointers, references):
    """Preserve unreachable transfer words before an independently entered closed loop."""
    from ..arch.mips_gaps import extent
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    if not console.big_endian:
        return functions, set()
    ordered = sorted(functions, key=lambda fn: (owner(fn), fn.rom))
    names = {fn.name for fn in functions}
    candidates = {fn.vram+12 for previous, fn in zip(ordered, ordered[1:])
                  if len(previous.lines) >= 2 and len(fn.lines) >= 4
                  and previous.rom+previous.size == fn.rom and previous.lines[-2].word == JR_RA
                  and fn.lines[0].word >> 26 in (4, 5) and fn.lines[1].word == 0
                  and fn.lines[2].word >> 26 == 3}
    embedded = [(fn, i) for fn in functions for i in range(2, len(fn.lines)-3)
                if fn.lines[i-2].word == JR_RA and not _has_delay_slot(fn.lines[i-1].word)
                and fn.lines[i].word >> 26 in (4, 5) and fn.lines[i+1].word == 0
                and fn.lines[i+2].word >> 26 == 3]
    candidates.update(fn.vram+4*(i+3) for fn, i in embedded)
    targets = candidates | {entry-delta for entry in candidates for delta in (4, 8, 12)}
    source_lines = {line.rom for fn in functions for line in fn.lines}
    raw = defaultdict(set)
    if candidates:
        for segment in segments:
            for target, source, kind in raw_references(
                    image, segment.rom_start, min(segment.rom_end, len(image)), segment.vram):
                if target in targets and source in source_lines:
                    raw[target].add(source)
    replacements, removed = {}, set()
    for previous, fn in zip(ordered, ordered[1:]):
        entry = fn.vram+12
        if (entry not in candidates or owner(fn)[0] < 0 or owner(fn) != owner(previous)
                or previous.vram+previous.size != fn.vram or _has_delay_slot(previous.lines[-1].word)
                or fn.name != f'func_{fn.vram:08X}' or fn.entry_aliases or f'func_{entry:08X}' in names
                or any(address in explicit or address in pointers or references.get(address) or raw.get(address)
                       or address in fn.labels or address.to_bytes(4, 'big') in image
                       for address in range(fn.vram, entry, 4))
                or not (any(not fn.rom <= source < fn.rom+fn.size for source, _ in references.get(entry, ()))
                        or any(not fn.rom <= source < fn.rom+fn.size for source in raw.get(entry, ())))
                or any(d.rom is not None and d.rom < fn.rom+12 and fn.rom < d.rom+d.size for d in data)
                or sum(s.rom_start < fn.rom+fn.size and fn.rom < s.rom_end for s in segments) != 1
                or sum(s.vram < fn.vram+fn.size and fn.vram < s.vram+s.rom_end-s.rom_start
                       for s in segments) != 1):
            continue
        if image[fn.rom:fn.rom+fn.size] != b''.join(line.word.to_bytes(4, 'big') for line in fn.lines):
            continue
        flow = extent(image, fn.rom+12, fn.rom+fn.size, entry, 'big', console.cpu_variant)
        if (not flow['flow_bounded'] or flow['return_sites'] or flow['jump_tables']
                or flow['unresolved_transfers'] or flow['extent_bytes'] != fn.size-12):
            continue
        replacements[id(fn)] = replace(fn, name=f'func_{entry:08X}', vram=entry, rom=fn.rom+12,
                                        lines=fn.lines[3:], labels={a for a in fn.labels if a >= entry})
        data.append(DataSymbol(f'D_{fn.vram:08X}', fn.vram, fn.rom, 12, 'data', boundary_proven=True))
        removed.add(fn.rom)
    for fn, cut in embedded:
        if id(fn) in replacements or owner(fn)[0] < 0:
            continue
        prefix, entry = fn.vram+4*cut, fn.vram+4*(cut+3)
        rom_prefix = fn.rom+4*cut
        if (f'func_{entry:08X}' in names or any(
                address in explicit or address in pointers or references.get(address) or raw.get(address)
                or address in fn.labels or address in fn.entry_aliases or address.to_bytes(4, 'big') in image
                for address in range(prefix, entry, 4))
                or not (any(not fn.rom <= source < fn.rom+fn.size for source, _ in references.get(entry, ()))
                        or any(not fn.rom <= source < fn.rom+fn.size for source in raw.get(entry, ())))
                or any(d.rom is not None and d.rom < rom_prefix+12 and rom_prefix < d.rom+d.size for d in data)
                or sum(s.rom_start < fn.rom+fn.size and fn.rom < s.rom_end for s in segments) != 1
                or sum(s.vram < fn.vram+fn.size and fn.vram < s.vram+s.rom_end-s.rom_start
                       for s in segments) != 1
                or image[fn.rom:fn.rom+fn.size] != b''.join(line.word.to_bytes(4, 'big') for line in fn.lines)):
            continue
        flow = extent(image, rom_prefix+12, fn.rom+fn.size, entry, 'big', console.cpu_variant)
        if (not flow['flow_bounded'] or flow['return_sites'] or flow['jump_tables']
                or flow['unresolved_transfers'] or flow['extent_bytes'] != fn.size-4*(cut+3)):
            continue
        head = replace(fn, lines=fn.lines[:cut], labels={a for a in fn.labels if a < prefix},
                       entry_aliases={a: n for a, n in fn.entry_aliases.items() if a < prefix})
        body = replace(fn, name=f'func_{entry:08X}', vram=entry, rom=rom_prefix+12,
                       lines=fn.lines[cut+3:], labels={a for a in fn.labels if a >= entry},
                       entry_aliases={a: n for a, n in fn.entry_aliases.items() if a >= entry})
        replacements[id(fn)] = [head, body]
        data.append(DataSymbol(f'D_{prefix:08X}', prefix, rom_prefix, 12, 'data', boundary_proven=True))
        removed.add(rom_prefix)
    result = []
    for fn in functions:
        item = replacements.get(id(fn), fn)
        result.extend(item if isinstance(item, list) else [item])
    return result, removed


def _unentered_lui_before_called_frame(functions, data, image, console, segments, owner,
                                       explicit, pointers, references, direct_calls):
    """Preserve an unentered post-return LUI before a separately called closed frame."""
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    if not console.big_endian:
        return functions, set()
    ordered = sorted(functions, key=lambda fn: (fn.rom, fn.vram))
    candidates = []
    for previous, head, tail in zip(ordered, ordered[1:], ordered[2:]):
        if (previous.size < 8 or previous.lines[-2].word != JR_RA or previous.rom + previous.size != head.rom
                or previous.vram + previous.size != head.vram or head.size != 4
                or head.lines[0].word >> 26 != 15 or head.name != f'func_{head.vram:08X}'
                or head.rom + 4 != tail.rom or head.vram + 4 != tail.vram
                or owner(head)[0] < 0 or owner(head) != owner(tail) or tail.vram not in direct_calls
                or head.vram in explicit or head.vram in pointers or references.get(head.vram)
                or head.entry_aliases or _has_aligned_word(image, head.vram.to_bytes(4, 'big'))
                or any(d.rom is not None and d.size and d.rom < head.rom + 4 and head.rom < d.rom + d.size
                       for d in data)):
            continue
        if (sum(s.rom_start <= head.rom < head.rom + 4 <= s.rom_end for s in segments) != 1
                or sum(s.vram <= head.vram < head.vram + 4 <= s.vram + s.rom_end - s.rom_start
                       for s in segments) != 1
                or image[head.rom:head.rom + 4] != head.lines[0].word.to_bytes(4, 'big')
                or called_extent(image, tail.rom, tail.rom + tail.size, tail.vram,
                                 big_endian=True, cpu=console.cpu_variant, asm_check=console.asm_reason)
                != tail.size):
            continue
        candidates.append(head)
    if not candidates:
        return functions, set()
    unsafe = set()
    targets = {fn.vram for fn in candidates}
    for segment in segments:
        for target, _, _ in raw_references(image, segment.rom_start, segment.rom_end, segment.vram):
            if target in targets:
                unsafe.add(target)
    removed = set()
    for head in candidates:
        if head.vram in unsafe:
            continue
        data.append(DataSymbol(f'D_{head.vram:08X}', head.vram, head.rom, 4, 'data', boundary_proven=True))
        removed.add(head.rom)
    return [fn for fn in functions if fn.rom not in removed], removed


def _unentered_branch_before_called_entry(functions, data, image, console, segments, owner,
                                          explicit, pointers, references, direct_calls):
    """Keep a dead post-return branch as data when it split a called entry's first word."""
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    if not console.big_endian:
        return functions, set()
    ordered = sorted(functions, key=lambda fn: (owner(fn), fn.rom))
    candidates = []
    for i in range(1, len(ordered) - 2):
        before, previous, head, tail = ordered[i - 1:i + 3]
        if (owner(head)[0] < 0 or owner(before) != owner(previous) or owner(previous) != owner(head)
                or owner(head) != owner(tail) or before.size < 8 or before.lines[-2].word != JR_RA
                or before.rom + before.size != previous.rom or previous.size != 8 or head.size != 4
                or previous.name != f'func_{previous.vram:08X}' or head.name != f'func_{head.vram:08X}'
                or previous.rom + 4 != head.rom or previous.lines[-1].word != head.lines[0].word
                or head.rom + 4 != tail.rom or head.vram + 4 != tail.vram
                or head.vram not in direct_calls or previous.entry_aliases or head.piece or tail.piece
                or head.entry_aliases or tail.entry_aliases):
            continue
        branch_at = head.rom - 4
        branch_address = head.vram - 4
        word = int.from_bytes(image[branch_at:head.rom], 'big')
        if (word >> 26 not in (1, 4, 5, 6, 7, 20, 21, 22, 23)
                or branch_address in explicit or branch_address in pointers or references.get(branch_address)
                or tail.vram in explicit or tail.vram in pointers
                or _has_aligned_word(image, branch_address.to_bytes(4, 'big'))
                or any(d.rom is not None and d.size and d.rom < head.rom and branch_at < d.rom + d.size for d in data)):
            continue
        if (sum(s.rom_start <= branch_at < head.rom + tail.size <= s.rom_end for s in segments) != 1
                or sum(s.vram <= branch_address < head.vram + 4 + tail.size <= s.vram + s.rom_end - s.rom_start
                       for s in segments) != 1):
            continue
        body = head.lines + tail.lines
        if (image[head.rom:tail.rom + tail.size] != b''.join(line.word.to_bytes(4, 'big') for line in body)
                or called_extent(image, head.rom, tail.rom + tail.size, head.vram,
                                 big_endian=True, cpu=console.cpu_variant, asm_check=console.asm_reason,
                                 max_lead=32) != head.size + tail.size):
            continue
        candidates.append((previous, head, tail))
    if not candidates:
        return functions, set()
    unsafe = set()
    for segment in segments:
        for target, source, _ in raw_references(image, segment.rom_start, segment.rom_end, segment.vram):
            for _, head, tail in candidates:
                if (target == head.vram - 4 or head.vram < target < tail.vram + tail.size
                        and not head.rom - 4 <= source < tail.rom + tail.size):
                    unsafe.add(head.rom)
    changed = set()
    replacements = {}
    removed = set()
    for previous, head, tail in candidates:
        if head.rom in unsafe:
            continue
        removed.add((previous.rom, previous.vram))
        replacements[(head.rom, head.vram)] = replace(head, lines=head.lines + tail.lines,
                                                       labels=head.labels | tail.labels)
        removed.add((tail.rom, tail.vram))
        data.append(DataSymbol(f'D_{head.vram - 4:08X}', head.vram - 4, head.rom - 4, 4,
                               'data', boundary_proven=True))
        changed.add(head.rom - 4)
    return [replacements.get((fn.rom, fn.vram), fn) for fn in functions
            if (fn.rom, fn.vram) not in removed], changed


def _unentered_invalid_delay_fragments(functions, data, image, console, segments, owner, explicit,
                                       pointers, references, direct_calls):
    """Preserve unentered invalid delay-slot fragments between independently closed bodies."""
    from ..arch.mips_gaps import extent
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    if not console.big_endian:
        return functions, set()
    ordered = sorted(functions, key=lambda fn: (owner(fn), fn.rom))
    # Splat can borrow the next entry's first word as a spurious delay slot,
    # then split that entry after the shared word. Examine a shortened data
    # candidate and a joined successor, but retain the original successor
    # pieces: later repairs still own their labels and instructions.
    for i in range(1, len(ordered)-2):
        fn, head, tail = ordered[i:i+3]
        if (len(fn.lines) < 4 or head.size != 4 or not tail.lines or fn.entry_aliases
                or not any(_has_delay_slot(fn.lines[j].word) and _has_delay_slot(fn.lines[j+1].word)
                           for j in range(len(fn.lines)-2))
                or owner(fn)[0] < 0 or owner(fn) != owner(head) or owner(head) != owner(tail)
                or fn.rom+fn.size != head.rom+4 or fn.vram+fn.size != head.vram+4
                or head.rom+4 != tail.rom or head.vram+4 != tail.vram
                or fn.lines[-1].word != head.lines[0].word or head.vram not in direct_calls):
            continue
        ordered[i] = replace(fn, lines=fn.lines[:-1])
        ordered[i+1] = replace(head, lines=head.lines+tail.lines, labels=head.labels | tail.labels,
                               entry_aliases={**head.entry_aliases, **tail.entry_aliases})
    candidates = [fn for prev, fn, nxt in zip(ordered, ordered[1:], ordered[2:])
                  if len(prev.lines) >= 2 and len(fn.lines) >= 3 and nxt.lines
                  and 0 <= fn.rom-(prev.rom+prev.size) <= 8 and fn.rom+fn.size == nxt.rom
                  and not any(image[prev.rom+prev.size:fn.rom])
                  and prev.lines[-2].word == JR_RA
                  and any(_has_delay_slot(fn.lines[i].word) and _has_delay_slot(fn.lines[i+1].word)
                          for i in range(len(fn.lines)-1))]
    targets = {address for prev, fn in zip(ordered, ordered[1:]) if fn in candidates
               for address in range(prev.vram+prev.size, fn.vram+fn.size, 4)}
    source_lines = {line.rom for fn in functions for line in fn.lines}
    raw = defaultdict(set)
    if targets:
        for segment in segments:
            for target, source, kind in raw_references(
                    image, segment.rom_start, min(segment.rom_end, len(image)), segment.vram):
                if target in targets and source in source_lines:
                    raw[target].add(source)
    removed = set()
    for previous, fn, following in zip(ordered, ordered[1:], ordered[2:]):
        if (fn not in candidates or owner(fn)[0] < 0 or owner(fn) != owner(previous) or owner(fn) != owner(following)
                or fn.vram-(previous.vram+previous.size) != fn.rom-(previous.rom+previous.size)
                or fn.vram+fn.size != following.vram
                or not 12 <= fn.size <= 64 or fn.name != f'func_{fn.vram:08X}' or fn.entry_aliases
                or following.vram not in direct_calls or not any(
                    not fn.rom <= source < fn.rom+fn.size and image[source:source+1] and image[source] >> 2 == 3
                    for source, _ in references.get(following.vram, ()))
                or any(address in explicit or address in pointers or references.get(address) or raw.get(address)
                       or address in fn.labels or address.to_bytes(4, 'big') in image
                       for address in range(previous.vram+previous.size, fn.vram+fn.size, 4))
                or any(d.rom is not None and d.rom < fn.rom+fn.size and fn.rom < d.rom+d.size for d in data)
                or sum(s.rom_start < following.rom+following.size
                       and previous.rom < s.rom_end for s in segments) != 1
                or sum(s.vram < following.vram+following.size
                       and previous.vram < s.vram+s.rom_end-s.rom_start for s in segments) != 1):
            continue
        restore = previous.lines[-1].word
        if not restore and len(previous.lines) >= 3:
            restore = previous.lines[-3].word  # frame restored just before jr $ra
        if restore >> 16 != 0x27bd or not 0 < (restore & 0xffff) <= 0x400:
            continue
        if image[fn.rom:fn.rom+fn.size] != b''.join(line.word.to_bytes(4, 'big') for line in fn.lines):
            continue
        before = extent(image, previous.rom, previous.rom+previous.size, previous.vram, 'big', console.cpu_variant)
        after = extent(image, following.rom, following.rom+following.size, following.vram, 'big', console.cpu_variant)
        if (not before['direct_flow_closed'] or before['extent_bytes'] != previous.size
                or not after['direct_flow_closed'] or after['extent_bytes'] < 8):
            continue
        data.append(DataSymbol(f'D_{fn.vram:08X}', fn.vram, fn.rom, fn.size, 'data', boundary_proven=True))
        removed.add(fn.rom)
    return [fn for fn in functions if fn.rom not in removed], removed


def _unentered_call_to_closed_loop(functions, data, image, console, segments, owner, explicit,
                                   pointers, references, direct_calls):
    """Remove a false post-return call, joining its closed loop without hiding the next frame."""
    from ..arch.mips_gaps import extent
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    if not console.big_endian:
        return functions, set()
    by_start = {fn.vram: fn for fn in functions}
    names = {fn.name for fn in functions}
    candidates = []
    for fn in functions:
        if len(fn.lines) < 5 or fn.lines[-4].word != JR_RA or fn.lines[-2].word >> 26 != 3:
            continue
        restore = fn.lines[-3].word
        if restore >> 16 != 0x27bd or not 0 < (restore & 0xffff) <= 0x400:
            continue
        at, call = fn.lines[-2].vram, fn.lines[-2].word
        target = ((at+4) & 0xf0000000) | ((call & 0x3ffffff) << 2)
        tail = by_start.get(target)
        if tail is None or len(tail.lines) < 4:
            continue
        head = next((other for other in functions if other.lines and (
            other.rom+other.size == tail.rom and other.vram+other.size == tail.vram
            and other.lines[-1].word >> 26 == 3 or
            other.rom+other.size == tail.rom+4 and other.vram+other.size == tail.vram+4
            and len(other.lines) >= 2 and other.lines[-2].word >> 26 == 3
            and other.lines[-1].word == tail.lines[0].word)), None)
        following = by_start.get(fn.vram+fn.size)
        if head is not None and following is not None:
            candidates.append((fn, following, head, tail))
    targets = {a for fn, _, _, tail in candidates for a in
               (fn.vram+fn.size-8, fn.vram+fn.size-4, tail.vram, tail.vram+4, tail.vram+8)}
    sources = {line.rom for fn in functions for line in fn.lines}
    raw = defaultdict(set)
    if targets:
        for segment in segments:
            for target, source, kind in raw_references(
                    image, segment.rom_start, min(segment.rom_end, len(image)), segment.vram):
                if target in targets and source in sources:
                    raw[target].add(source)
    changes, removed = {}, set()
    for fn, following, head, tail in candidates:
        original_head = head
        if head.rom+head.size == tail.rom+4:
            head = replace(head, lines=head.lines[:-1], labels={a for a in head.labels if a < tail.vram})
        prefix, prefix_rom = fn.vram+fn.size-8, fn.rom+fn.size-8
        entry = tail.vram+12
        if (any(id(f) in changes for f in (fn, original_head, tail)) or owner(fn)[0] < 0
                or owner(fn) != owner(following) or owner(head)[0] < 0 or owner(head) != owner(tail)
                or fn.rom+fn.size != following.rom or following.vram not in direct_calls
                or not any(not prefix_rom <= source < prefix_rom+8 for source, _ in references.get(following.vram, ()))
                or tail.name != f'func_{tail.vram:08X}' or tail.entry_aliases or f'func_{entry:08X}' in names
                or tail.lines[0].word != 0 or tail.lines[1].word >> 26 != 2 or tail.lines[2].word != 0
                or not is_frame(tail.lines[3].word)
                or any(address in explicit or address in pointers or references.get(address) or raw.get(address)
                       or address in fn.labels or address in fn.entry_aliases or address.to_bytes(4, 'big') in image
                       for address in (prefix, prefix+4))
                or any(address in explicit or address in pointers or address.to_bytes(4, 'big') in image
                       or any(source != prefix_rom for source, _ in references.get(address, ()))
                       or any(source != prefix_rom for source in raw.get(address, ()))
                       for address in (tail.vram, tail.vram+4, tail.vram+8))
                or any(address in tail.labels or address in original_head.labels
                       or address in original_head.entry_aliases
                       for address in (tail.vram, tail.vram+4, tail.vram+8))
                or any(d.rom is not None and (d.rom < prefix_rom+8 and prefix_rom < d.rom+d.size
                       or d.rom < tail.rom+12 and tail.rom < d.rom+d.size) for d in data)):
            continue
        if any(sum(s.rom_start < f.rom+f.size and f.rom < s.rom_end for s in segments) != 1
               or sum(s.vram < f.vram+f.size and f.vram < s.vram+s.rom_end-s.rom_start for s in segments) != 1
               for f in (fn, following, head, tail)):
            continue
        if any(image[f.rom:f.rom+f.size] != b''.join(line.word.to_bytes(4, 'big') for line in f.lines)
               for f in (fn, following, head, tail)):
            continue
        if called_extent(image, following.rom, following.rom+following.size, following.vram,
                         big_endian=True, cpu=console.cpu_variant, asm_check=console.asm_reason) != following.size:
            continue
        if called_extent(image, tail.rom+12, tail.rom+tail.size, entry,
                         big_endian=True, cpu=console.cpu_variant, asm_check=console.asm_reason) != tail.size-12:
            continue
        starts = [i+2 for i in range(len(head.lines)-4) if head.lines[i].word == JR_RA
                  and head.lines[i+1].word >> 16 == 0x27bd
                  and 0 < (head.lines[i+1].word & 0xffff) <= 0x400
                  and is_frame(head.lines[i+4].word)]
        if not starts:
            continue
        start = starts[-1]
        loop_vram, loop_rom = head.vram+start*4, head.rom+start*4
        if f'func_{loop_vram:08X}' in names or loop_vram in head.entry_aliases:
            continue
        flow = extent(image, loop_rom, tail.rom+12, loop_vram, 'big', console.cpu_variant)
        if (not flow['flow_bounded'] or flow['return_sites'] or flow['jump_tables']
                or flow['extent_bytes'] != head.size-start*4+12):
            continue
        changes[id(fn)] = replace(fn, lines=fn.lines[:-2], labels={a for a in fn.labels if a < prefix})
        first = replace(head, lines=head.lines[:start], labels={a for a in head.labels if a < loop_vram},
                        entry_aliases={a: n for a, n in head.entry_aliases.items() if a < loop_vram})
        loop = replace(head, name=f'func_{loop_vram:08X}', vram=loop_vram, rom=loop_rom,
                       lines=head.lines[start:]+tail.lines[:3], labels={a for a in head.labels if a >= loop_vram},
                       entry_aliases={a: n for a, n in head.entry_aliases.items() if a >= loop_vram})
        changes[id(original_head)] = [first, loop]
        changes[id(tail)] = replace(tail, name=f'func_{entry:08X}', vram=entry, rom=tail.rom+12,
                                     lines=tail.lines[3:], labels={a for a in tail.labels if a >= entry})
        data.append(DataSymbol(f'D_{prefix:08X}', prefix, prefix_rom, 8, 'data', boundary_proven=True))
        removed.add(prefix_rom)
    result = []
    for fn in functions:
        item = changes.get(id(fn), fn)
        result.extend(item if isinstance(item, list) else [item])
    return result, removed


def _unentered_call_before_frame(functions, data, image, console, segments, owner, explicit, pointers, references,
                                  *, check=lambda: None):
    """Recover a closed frame split by an unentered call before another frame."""
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    if not console.big_endian:
        return functions, set()
    by_start = {fn.vram: fn for fn in functions}
    names = {fn.name for fn in functions}
    candidates = []
    for fn in functions:
        for i in range(2, len(fn.lines)-2):
            if (fn.lines[i-2].word != JR_RA or fn.lines[i-1].word >> 16 != 0x27bd
                    or not 0 < (fn.lines[i-1].word & 0xffff) <= 0x400
                    or fn.lines[i].word >> 26 != 35 or fn.lines[i+1].word >> 26 != 3
                    or not is_frame(fn.lines[i+2].word)):
                continue
            at, call = fn.lines[i+1].vram, fn.lines[i+1].word
            target = ((at+4) & 0xf0000000) | ((call & 0x3ffffff) << 2)
            tail = by_start.get(target)
            if tail is None or not tail.lines:
                continue
            head = next((other for other in functions if other.lines and (
                other.rom+other.size == tail.rom and other.vram+other.size == tail.vram
                and other.lines[-1].word >> 26 == 3 or
                other.rom+other.size == tail.rom+4 and other.vram+other.size == tail.vram+4
                and len(other.lines) >= 2 and other.lines[-2].word >> 26 == 3
                and other.lines[-1].word == tail.lines[0].word)), None)
            if head is not None:
                candidates.append((fn, i, head, tail))
    if not candidates:
        return functions, set()
    source_lines = {line.rom for fn in functions for line in fn.lines}
    raw = defaultdict(set)
    for segment in segments:
        for target, source, kind in raw_references(
                image, segment.rom_start, min(segment.rom_end, len(image)), segment.vram):
            if source in source_lines:
                raw[target].add((source, kind))
    changes, removed = {}, set()
    for fn, index, original_head, tail in candidates:
        check()
        prefix, prefix_rom = fn.vram+4*index, fn.rom+4*index
        following = prefix+8
        head = original_head
        if head.rom+head.size == tail.rom+4:
            head = replace(head, lines=head.lines[:-1], labels={a for a in head.labels if a < tail.vram})
        end = tail.vram+tail.size
        if (any(id(f) in changes for f in (fn, original_head, tail))
                or owner(fn)[0] < 0 or owner(head)[0] < 0 or owner(head) != owner(tail)
                or f'func_{following:08X}' in names or head.entry_aliases or tail.entry_aliases
                or any(a in fn.labels or a in fn.entry_aliases or a in explicit or a in pointers
                       or references.get(a) or raw.get(a) or a.to_bytes(4, 'big') in image
                       for a in (prefix, prefix+4))
                or any(a in explicit or a in pointers or a in original_head.entry_aliases
                       or a in original_head.labels for a in range(tail.vram, end, 4))
                or any(d.rom is not None and (d.rom < prefix_rom+8 and prefix_rom < d.rom+d.size
                       or d.rom < tail.rom+tail.size and tail.rom < d.rom+d.size) for d in data)):
            continue
        if any(sum(s.rom_start < f.rom+f.size and f.rom < s.rom_end for s in segments) != 1
               or sum(s.vram < f.vram+f.size and f.vram < s.vram+s.rom_end-s.rom_start for s in segments) != 1
               for f in (fn, head, tail)):
            continue
        if any(image[f.rom:f.rom+f.size] != b''.join(line.word.to_bytes(4, 'big') for line in f.lines)
               for f in (fn, head, tail)):
            continue
        if (called_extent(image, prefix_rom+8, fn.rom+fn.size, following, big_endian=True,
                          cpu=console.cpu_variant, asm_check=console.asm_reason) != fn.size-4*(index+2)
                or called_extent(image, head.rom, tail.rom+tail.size, head.vram, big_endian=True,
                                 cpu=console.cpu_variant, asm_check=console.asm_reason) != head.size+tail.size):
            continue
        callers = {source for source, kind in raw.get(head.vram, ()) if kind == 'call'
                   and not head.rom <= source < tail.rom+tail.size and source != prefix_rom+4}
        if len(callers) < 2:
            continue
        if any(not head.rom <= source < tail.rom+tail.size and source != prefix_rom+4
               for address in range(tail.vram, end, 4) for source, _ in raw.get(address, ())):
            continue
        if any(not head.rom <= source < tail.rom+tail.size and source != prefix_rom+4
               for address in range(tail.vram, end, 4) for source, _ in references.get(address, ())):
            continue
        # Literal words in compressed payload are not addresses. Require a
        # complete decoded record outside code, and check its decoded words too.
        safe = True
        for offset, (word,) in enumerate(struct.iter_unpack('>I', image[:len(image)//4*4])):
            if not tail.vram <= word < end or word % 4:
                continue
            offset *= 4
            if any(s.rom_start < offset+4 and offset < s.rom_end for s in segments):
                safe = False
                break
            packed = console.import_encoded_payload(image, offset, check=check)
            if packed is None:
                safe = False
                break
            lo, hi, decoded = packed
            if (not (lo <= offset and offset+4 <= hi)
                    or any(s.rom_start < hi and lo < s.rom_end for s in segments)
                    or any(tail.vram <= value < end and value % 4 == 0
                           for (value,) in struct.iter_unpack('>I', decoded[:len(decoded)//4*4]))):
                safe = False
                break
        if not safe:
            continue
        split = index+2
        before = replace(fn, lines=fn.lines[:index], labels={a for a in fn.labels if a < prefix},
                         entry_aliases={a: n for a, n in fn.entry_aliases.items() if a < prefix})
        after = replace(fn, name=f'func_{following:08X}', vram=following, rom=prefix_rom+8,
                        lines=fn.lines[split:], labels={a for a in fn.labels if a >= following},
                        entry_aliases={a: n for a, n in fn.entry_aliases.items() if a >= following})
        combined = replace(head, lines=head.lines+tail.lines, labels=head.labels | tail.labels)
        changes[id(fn)] = [before, after]
        changes[id(original_head)] = combined
        changes[id(tail)] = []
        data.append(DataSymbol(f'D_{prefix:08X}', prefix, prefix_rom, 8, 'data', boundary_proven=True))
        removed.add(prefix_rom)
    result = []
    for fn in functions:
        item = changes.get(id(fn), fn)
        result.extend(item if isinstance(item, list) else [item])
    return result, removed


def _coprocessor_overlay_fragments(functions, data, image, console, segments, owner, explicit, pointers, references):
    """Preserve proven coprocessor vector fragments without hiding CPU entries."""
    from ..arch.mips_references import references as raw_references
    from .split import DataSymbol

    if not console.big_endian:
        return functions, set()
    overlays = list(console.import_coprocessor_overlays(image))
    candidates = []
    for fn in functions:
        if (not 8 <= fn.size <= 64 or fn.size % 4 or fn.name != f'func_{fn.vram:08X}'
                or fn.entry_aliases or any(line.word >> 26 not in (0x32, 0x3a) for line in fn.lines)):
            continue
        spans = [span for span in overlays if span[2] <= fn.rom and fn.rom+fn.size <= span[3]]
        if len(spans) == 1:
            candidates.append((fn, spans[0]))
    if not candidates:
        return functions, set()
    targets = {address for fn, _ in candidates for address in range(fn.vram, fn.vram+fn.size, 4)}
    source_lines = {line.rom for fn in functions for line in fn.lines}
    raw = defaultdict(set)
    for segment in segments:
        for target, source, kind in raw_references(
                image, segment.rom_start, min(segment.rom_end, len(image)), segment.vram):
            if target in targets:
                raw[target].add(source)
    removed = set()
    for fn, (source_lo, source_hi, overlay_lo, _) in candidates:
        if (owner(fn)[0] < 0 or any(a in explicit or a in pointers or a in fn.entry_aliases
                or a.to_bytes(4, 'big') in image
                or any(not (source_lo <= source < source_hi and source not in source_lines)
                       for source, _ in references.get(a, ()))
                or any(not (source_lo <= source < source_hi and source not in source_lines)
                       for source in raw.get(a, ()))
                for a in range(fn.vram, fn.vram+fn.size, 4))
                or any(d.rom is not None and d.rom < fn.rom+fn.size and fn.rom < d.rom+d.size for d in data)
                or sum(s.rom_start < fn.rom+fn.size and fn.rom < s.rom_end for s in segments) != 1
                or sum(s.vram < fn.vram+fn.size and fn.vram < s.vram+s.rom_end-s.rom_start
                       for s in segments) != 1
                or image[fn.rom:fn.rom+fn.size] != b''.join(line.word.to_bytes(4, 'big') for line in fn.lines)):
            continue
        data.append(DataSymbol(f'D_{fn.vram:08X}', fn.vram, fn.rom, fn.size, 'data', boundary_proven=True))
        removed.add(fn.rom)
    return [fn for fn in functions if fn.rom not in removed], removed

def _verified_sdk_prefix(fn, image, console, order):
    """An exact linked SDK trampoline targets the next instruction in this mapping."""
    if fn.size <= 16 or len(fn.lines) < 5 or fn.rom < 0 or fn.rom+fn.size > len(image):
        return False
    code = image[fn.rom:fn.rom+16]
    if code != b''.join(line.word.to_bytes(4, order) for line in fn.lines[:4]):
        return False
    identity = console.sdk_assembly_identity(code, big_endian=console.big_endian)
    if not identity or not identity.get('linked_exact') or not identity.get('separable_prefix'):
        return False
    high, low = fn.lines[0].word & 0xffff, fn.lines[1].word & 0xffff
    target = ((high << 16) + (low - 0x10000 if low & 0x8000 else low)) & 0xffffffff
    return target == fn.vram+16


def repair(functions, data, image, console, segments, *, symbols=(), log=print, inline_data=(), excluded=None):
    """Keep all original instructions while joining/splitting strictly validated bodies."""
    if console.arch!='mips':return functions
    from .split import _LOCAL_REF, _SYMBOL_LINE, AsmLine, DataSymbol
    explicit={int(m[2],16) for text in symbols for m in _SYMBOL_LINE.finditer(text)}
    from .callback_prefix import recover as recover_callback_prefixes
    before_callbacks = len(functions)
    functions = recover_callback_prefixes(functions, data, image, console, segments, explicit,
                                           check=getattr(log, 'check_cancel', lambda: None))
    if len(functions) < before_callbacks:
        log(f'Recovered {before_callbacks-len(functions)} callback entries with validated shared slots.')
    starts={f.vram for f in functions}
    original_entries={(f.rom, f.vram):f for f in functions}
    order='big' if console.big_endian else 'little'
    # Generated C units can change at a false cut inside one mapped code segment.
    segments_by_mapping = defaultdict(list)
    for i, s in enumerate(segments):
        segments_by_mapping[s.vram - s.rom_start].append((i, s.rom_start, s.rom_end))
    owner_cache = {}

    def owner(fn):
        key = (fn.rom, fn.size, fn.vram, fn.segment)
        cached = owner_cache.get(key)
        if cached is not None:
            return cached
        end = fn.rom + fn.size
        found = -1
        for i, rom_start, rom_end in segments_by_mapping.get(fn.vram - fn.rom, ()):
            if rom_start <= fn.rom < end <= rom_end:
                if found >= 0:
                    found = -1
                    break
                found = i
        res = (found, '') if found >= 0 else (-1, fn.segment)
        owner_cache[key] = res
        return res

    data_index = _DataIntervalIndex(data)

    # A raw function-pointer entry is independent evidence even without a direct call.
    shared,slots=shared_slot_calls(functions,image,console,segments)
    store_tails = set()
    if slots:
        ordered = sorted(functions, key=lambda fn: (owner(fn), fn.rom))
        for head, tail in zip(ordered, ordered[1:]):
            if (owner(head)[0] < 0 or owner(head) != owner(tail) or not head.lines or tail.size < 8
                    or head.rom + head.size != tail.rom or head.vram + head.size != tail.vram
                    or not is_frame(head.lines[0].word) or is_frame(tail.lines[0].word)
                    or tail.lines[-2].word != JR_RA):
                continue
            if called_extent(image, head.rom, tail.rom + tail.size, head.vram,
                             big_endian=console.big_endian, cpu=console.cpu_variant,
                             asm_check=console.asm_reason) == head.size + tail.size:
                store_tails.add(tail.vram)
    # A stored word equal to an address in a shared slot may be any sibling overlay's table entry, and the segment's
    # own extent can run on over its siblings' images (the game above: five overlays in one segment's ROM range).
    names={f.name:f.vram for f in functions}
    lines_by_rom={line.rom:line for fn in functions for line in fn.lines}
    pointers, references, direct_calls, transfer_targets, reference_bodies = _scan_image_and_references(
        functions, image, console, starts, slots, store_tails, shared, names,
    )
    pointers = _discard_payload_pointers(pointers, image, order, console.import_nonpointer_ranges(image,segments))
    functions, dead_prefixes = _unentered_call_before_prologue(
        functions, data, image, console, segments, owner, explicit, pointers, references)
    functions, dead_thread_prefixes = _unentered_thread_prefixes(
        functions, data, image, console, segments, owner, explicit, pointers, references)
    functions, dead_lui_entries = _unentered_lui_before_called_frame(
        functions, data, image, console, segments, owner, explicit, pointers, references, direct_calls)
    functions, dead_branch_entries = _unentered_branch_before_called_entry(
        functions, data, image, console, segments, owner, explicit, pointers, references, direct_calls)
    functions, dead_invalid = _unentered_invalid_delay_fragments(
        functions, data, image, console, segments, owner, explicit, pointers, references, direct_calls)
    functions, dead_loop_calls = _unentered_call_to_closed_loop(
        functions, data, image, console, segments, owner, explicit, pointers, references, direct_calls)
    functions, dead_frame_calls = _unentered_call_before_frame(
        functions, data, image, console, segments, owner, explicit, pointers, references,
        check=getattr(log, 'check_cancel', lambda: None))
    functions, coprocessor_fragments = _coprocessor_overlay_fragments(
        functions, data, image, console, segments, owner, explicit, pointers, references)
    functions, dead_frame_prefixes = _unentered_prefix_before_frame(
        functions, data, image, console, segments, owner, explicit, pointers, references)
    if (dead_prefixes or dead_thread_prefixes or dead_lui_entries or dead_branch_entries or dead_invalid
            or dead_loop_calls or dead_frame_calls or coprocessor_fragments or dead_frame_prefixes):
        starts = {fn.vram for fn in functions}
        names = {fn.name: fn.vram for fn in functions}
        for fn in functions:
            if fn.rom-4 in dead_prefixes or fn.rom-12 in dead_thread_prefixes:
                names[f'D_{fn.vram:08X}'] = fn.vram
        lines_by_rom = {line.rom: line for fn in functions for line in fn.lines}
        pointers, references, direct_calls, transfer_targets, reference_bodies = _scan_image_and_references(
            functions, image, console, starts, slots, store_tails, shared, names)
        pointers = _discard_payload_pointers(pointers, image, order, console.import_nonpointer_ranges(image,segments))
        if dead_prefixes or dead_thread_prefixes:
            log(f'Preserved {len(dead_prefixes)+3*len(dead_thread_prefixes)} unentered words before independently entered functions as data.')
        if dead_frame_prefixes:
            log(f'Preserved {len(dead_frame_prefixes)} unentered prefixes before independently entered framed functions as data.')
        if dead_lui_entries:
            log(f'Preserved {len(dead_lui_entries)} unentered words before called frames as data.')
        if dead_branch_entries:
            log(f'Preserved {len(dead_branch_entries)} unentered branch words and joined their called entries.')
        if dead_invalid:
            log(f'Preserved {len(dead_invalid)} unentered invalid-delay fragments as data.')
        if dead_loop_calls:
            log(f'Preserved {len(dead_loop_calls)} unentered calls and recovered their closed loops.')
        if dead_frame_calls:
            log(f'Preserved {len(dead_frame_calls)} unentered calls and recovered their closed frames.')
        if coprocessor_fragments:
            log(f'Preserved {len(coprocessor_fragments)} unentered coprocessor fragments as data.')
    named_or_pointed = explicit | pointers
    for dest,offset,segment in shared:
        references[dest].discard((offset,segment))
        if not references[dest]:del references[dest]
    functions, loop_tails = _closed_loop_tails(functions,image,order,console,owner,explicit,references,direct_calls,data)
    if loop_tails:
        for target in list(references):
            references[target] = {(source, unit) for source, unit in references[target] if source not in loop_tails}
            if not references[target]:
                del references[target]
        direct_calls = {target for target in direct_calls if any(
            int.from_bytes(image[source:source+4],order) >> 26 == 3 for source, _ in references.get(target,()))}
        transfer_targets = {target for target in transfer_targets if any(
            int.from_bytes(image[source:source+4],order) >> 26 in (1,2,3,4,5,6,7,17,20,21,22,23)
            for source, _ in references.get(target,()))}
        lines_by_rom = {line.rom:line for fn in functions for line in fn.lines}
        log(f'Left {len(loop_tails)} unreachable words after closed loops in the original image.')
    stale = stale_code_copies(functions, image, order, console, segments, owner, explicit,
                              references, direct_calls, data)
    distant = distant_stale_fragments(functions, image, order, console, segments, owner, explicit,
                                      references, direct_calls, data)
    for fn in functions:
        if (fn.rom, fn.vram) in distant:
            data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data', boundary_proven=True))
    copied_prefixes = overlapping_stale_prefixes(functions, image, order, console, segments,
                                                 owner, explicit | pointers, references, direct_calls, data)
    for fn in functions:
        if (fn.rom, fn.vram) in copied_prefixes:
            data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size-4, 'data', boundary_proven=True))
    stale |= distant | copied_prefixes
    if stale:
        removed_sources = {line.rom for fn in functions if (fn.rom, fn.vram) in stale for line in fn.lines}
        functions = [fn for fn in functions if (fn.rom, fn.vram) not in stale]
        removed_sources.difference_update(line.rom for fn in functions for line in fn.lines)
        for target in list(references):
            references[target] = {(source, unit) for source, unit in references[target] if source not in removed_sources}
            if not references[target]:
                del references[target]
        direct_calls = {target for target in direct_calls if any(
            int.from_bytes(image[source:source+4], order) >> 26 == 3 for source, _ in references.get(target, ()))}
        transfer_targets = {target for target in transfer_targets if any(
            int.from_bytes(image[source:source+4], order) >> 26 in (1, 2, 3, 4, 5, 6, 7, 17, 20, 21, 22, 23)
            for source, _ in references.get(target, ()))}
        log(f'Left {len(stale)} proven stale code copies in the original image.')
    functions = recover_inline_tables(functions, data, image, order, explicit | pointers, references, segments, log)
    buffer_written = buffer_write_evidence(functions, image, console, check=getattr(log,'check_cancel',lambda:None))
    data_entry_targets = explicit|pointers|transfer_targets
    data_only = {
        fn.vram for fn in functions
        if (fn.size==4 or fn.size==8 and all(line.word==0xbf800000 for line in fn.lines))
        and image[fn.rom:fn.rom+fn.size]==b''.join(line.word.to_bytes(4,order) for line in fn.lines)
        and not any(address in data_entry_targets for address in range(fn.vram,fn.vram+fn.size,4))
        and not any(d.rom is not None and d.rom<fn.rom+fn.size and fn.rom<d.rom+d.size for d in data)
        and (address_word_references(fn, references, lines_by_rom)
             or not fn.lines[0].word and buffer_written(fn, references, reference_bodies))
    }
    tables=[dict(rom_start=s.rom_start,rom_end=s.rom_end,vram=s.vram) for s in segments
            if 0<=s.rom_start<s.rom_end<=len(image) and not s.rom_start%4 and not s.rom_end%4]
    functions = recover_segment_switch_data(functions, data, image, order, tables,
                                            explicit | pointers | transfer_targets, references, log, segments=segments)
    tables.extend(console.import_table_ranges(image,segments))
    functions, removed = split_address_tables_after_return(functions, data, image, order, console, owner,
                                                          segments, explicit | pointers | set(references))
    entered = explicit | pointers | set(references)
    functions = split_aligned_frames(functions, data, image, order, console, owner, segments, entered)
    functions = split_alignment_after_leaf(functions, data, image, order, console, owner, segments, entered)
    gaps = multiword_alignment(functions, image, order, owner, explicit | pointers, references,
                               direct_calls, data, segments, console)
    if gaps or removed:
        if excluded is not None:
            excluded.extend((fn.rom, fn.vram, fn.size) for fn in functions if (fn.rom, fn.vram) in gaps)
        removed.update(line.rom for fn in functions if (fn.rom, fn.vram) in gaps for line in fn.lines)
        functions = [fn for fn in functions if (fn.rom, fn.vram) not in gaps]
        # Discard edges decoded from filler, keeping an overlapping delay
        # word wherever the next function owns it as an actual instruction.
        removed.difference_update(line.rom for fn in functions for line in fn.lines)
        for target in list(references):
            references[target] = {(source, unit) for source, unit in references[target] if source not in removed}
            if not references[target]:
                del references[target]
                direct_calls.discard(target)
        if gaps:log(f'Left {len(gaps)} fragments of alignment between functions in the original image.')
    destinations=sorted(references)
    entered_addresses=explicit|pointers|set(destinations)
    entered_sorted = sorted(entered_addresses)
    named_addresses = sorted(explicit | pointers)
    data_only_sorted = sorted(data_only)
    explicit_or_transfer_sorted = sorted(explicit | transfer_targets)

    def external_entries(first, last):
        return _external_entries(first, last, named_addresses, destinations, references)

    returns={fn.rom+fn.size for fn in functions if fn.size>=8 and fn.lines[-2].word==JR_RA}
    groups=[];group_end=0
    for fn in sorted(functions,key=lambda f:(owner(f),f.rom)):
        if (groups and owner(groups[-1][-1])==owner(fn)
                and fn.vram-fn.rom==groups[-1][0].vram-groups[-1][0].rom
                and (fn.rom<=group_end or fn.rom-group_end<=HOLE and not any(image[group_end:fn.rom]))):
            groups[-1].append(fn)
        else:
            groups.append([fn]);group_end=0
        group_end=max(group_end,fn.rom+fn.size)
    result=[];changed=0
    for group in groups:
        check=getattr(log,'check_cancel',lambda:None);check()
        first=group[0];mapping=first.vram-first.rom
        lines={};consistent=True
        for fn in group:
            for line in fn.lines:
                if (line.rom<0 or line.rom+4>len(image) or line.vram!=line.rom+mapping
                        or int.from_bytes(image[line.rom:line.rom+4],order)!=line.word
                        or line.rom in lines and lines[line.rom].word!=line.word):consistent=False;break
                lines[line.rom]=line
        lo=first.rom;hi=max(f.rom+f.size for f in group)
        # Zero words the disassembler left after an endlabel as alignment, between two pieces that a call cut: kept
        # out of every function unless a validated body runs through them (then they're its nops).
        holes=[];covered=sorted((f.rom,f.rom+f.size) for f in group);reach=lo
        for a,b in covered:
            if a>reach:holes.append((reach,a))
            reach=max(reach,b)
        for a,b in holes:
            for at in range(a,b,4):lines[at]=AsmLine(at,at+mapping,0,'nop','')
        owners=[s for s in segments if s.rom_start<=lo<hi<=s.rom_end and s.vram-s.rom_start==mapping]
        if (not consistent or len(owners)!=1 or len(lines)*4!=hi-lo
                or any(s is not owners[0] and s.vram<hi+mapping and lo+mapping<s.vram+s.rom_end-s.rom_start
                       and not (owners[0].exclusive_ram_id and s.exclusive_ram_id == owners[0].exclusive_ram_id)
                       for s in segments)):
            result.extend(group);continue
        segment = owners[0]
        bank_tables = _tables_for_bank(tables, segments, segment)
        siblings = [other for other in segments if other is not segment and segment.exclusive_ram_id
                    and other.exclusive_ram_id == segment.exclusive_ram_id]
        cuts={f.rom for f in group}|{hi}|{x for hole in holes for x in hole};accepted=[]
        # A new interior entry needs the preceding balanced return, never a frame pattern alone.
        candidates=[at for at,line in lines.items() if is_frame(line.word) and (at in cuts or
                    at-8 in lines and lines[at-8].word==JR_RA and lines[at-4].word&0xffff0000==0x27bd0000)]
        padding=set(holes);proposed_padding={}
        # A directly called frameless entry may have been cut from its own return.
        leaves={at for at in cuts if at in lines and at+mapping in direct_calls}
        link_fill={}
        for cut in cuts & returns:
            # A stray alignment word can decode as a conditional link through $at.
            # If taken it would replace the return address of the frameless body.
            if cut+8>hi or (cut+mapping)%8!=4 or lines[cut].word>>16!=0x0433:
                continue
            at=cut+4
            delta=lines[cut].word&0xffff
            target=cut+4+(delta-0x10000 if delta&0x8000 else delta)*4
            if (target<=at+4 or target not in cuts or cut+mapping in entered_addresses
                    or data_index.overlaps(cut, at)):
                continue
            if any(offset!=cut for offset,_ in references.get(target+mapping,())):
                continue
            leaves.add(at)
            link_fill[at]=(cut,target)
        def seed(cut,hi=hi,lines=lines,mapping=mapping,leaves=leaves,proposed_padding=proposed_padding):
            at=cut
            while at<min(cut+12,hi) and at in lines and lines[at].word==0:at+=4
            if at>=hi or at not in lines:return None
            # Alignment is excluded only after a known return and without any
            # explicit entry, pointer, branch or data reference into those NOPs.
            if _has_address_in_range(entered_sorted, cut+mapping, at+mapping):return None
            if data_index.overlaps(cut, at):return None
            if not is_frame(lines[at].word):leaves.add(at)
            if at>cut:proposed_padding[at]=(cut,at)
            return at
        # The group's first entry is known as well: a leaf there ends at its own return, not at a call's cut.
        for cut in sorted(cuts & returns|{lo}):
            if (at:=seed(cut)) is not None:candidates.append(at)
        called_cuts = sorted(cut for cut in cuts if cut+mapping in direct_calls)
        pending=list(set(candidates)|leaves);heapq.heapify(pending);seen=set()
        while pending:
            at=heapq.heappop(pending)
            if at in seen:continue
            seen.add(at)
            check()
            if accepted and at<accepted[-1][1]:continue
            # A switch's table is read where the config maps data, so a body with one closes (a shared overlay
            # slot's switch functions stayed cut where outside calls had cut them). An entry after a return that is
            # no leaf can be a frame the compiler scheduled a load or two ahead of (called_extent's lead).
            framed=dict(big_endian=console.big_endian,cpu=console.cpu_variant,asm_check=console.asm_reason,
                        allow_load_delay=True)
            size=leaf_extent(image,at,hi,at+mapping,table_ranges=bank_tables,**framed) if at in leaves else None
            closed_leaf=bool(size)
            ignored_edge=None
            if at in link_fill:
                filler,target=link_fill[at]
                ignored_edge=target+mapping
                if not size or target>=at+size:
                    continue
            else:
                filler,target=None,None
                independently_entered = (at+mapping in named_or_pointed or
                                         any(source < at or source >= hi
                                             for source,_ in references.get(at+mapping, ())))
                size=size or called_extent(image,at,hi,at+mapping,**framed,table_ranges=bank_tables,
                                           allow_loop_epilogue=independently_entered, allow_scheduled_stores=True)
                if not size and at+mapping in direct_calls:
                    # Some compilers initialize fixed globals before the
                    # stack frame. Require a real call and a closed, balanced
                    # body; unknown-address stores remain ineligible.
                    candidate=called_extent(image,at,hi,at+mapping,**framed,table_ranges=bank_tables,
                                            max_lead=16,global_store_lead=True,allow_scheduled_stores=True)
                    if candidate and any((source < at or source >= at+candidate)
                                         and int.from_bytes(image[source:source+4], order) >> 26 == 3
                                         for source,_ in references.get(at+mapping, ())):
                        size=candidate
                if not size and at+mapping in direct_calls and at in cuts:
                    size=assembly_extent(image,at,hi,at+mapping,console,order)
                    if size and at+size not in cuts:
                        # A closed assembly leaf can swallow a separate entry
                        # that outside code jumps to immediately after its return.
                        # Require a direct jump from this same mapped segment;
                        # a branch inside the body or an overlay is not proof.
                        target = at+size+mapping
                        jumped = any(
                            (source < at or source >= hi) and segment.rom_start+4 <= source < segment.rom_end-4
                            and int.from_bytes(image[source:source+4],order) >> 26 == 2
                            and (((source+mapping+4)&0xf0000000)
                                 | ((int.from_bytes(image[source:source+4],order)&0x3ffffff)<<2)) == target
                            and not _has_delay_slot(int.from_bytes(image[source-4:source],order))
                            and not _has_delay_slot(int.from_bytes(image[source+4:source+8],order))
                            and not any(other.rom_start <= source < other.rom_end for other in siblings)
                            for source, _ in references.get(target, ()))
                        if not jumped:
                            size=None
            if not size:continue
            end=at+size;address=at+mapping;finish=end+mapping
            preceding=at-4
            # A bogus conditional branch in one alignment word can point into
            # the called leaf and otherwise look like an independent entry.
            if (filler is None and closed_leaf and address in direct_calls
                    and preceding in cuts & returns and (preceding+mapping)%8==4
                    and preceding+mapping not in entered_addresses
                    and not data_index.overlaps(preceding, at)):
                word=lines[preceding].word
                if word>>26 in (4,5,6,7,20,21,22,23):
                    delta=word&0xffff
                    dest=address+4*(delta-0x10000 if delta&0x8000 else delta)
                    if address<dest<finish:
                        filler,ignored_edge=preceding,dest
            if _has_address_in_range(named_addresses, address + 1, finish):continue
            if _has_address_in_range(data_only_sorted, address, finish):continue
            if data_index.overlaps(at, end):continue
            # Alignment between a return and the next called entry may
            # decode as a backward branch into the return's delay slot.
            index = bisect_left(called_cuts, end)
            following = called_cuts[index] if index < len(called_cuts) else None
            tail = _return_delay_alignment(end, following, mapping, lines, references, named_or_pointed, data)
            # A branch within another occupant targets its own copy of the shared address.
            independent=any(not at<=offset<end
                            for dest in destinations[bisect_right(destinations,address):bisect_right(destinations,finish-1)]
                            for offset,_ in references[dest]
                            if (offset!=filler or dest!=ignored_edge)
                            and not (offset==tail and dest==finish-4)
                            and not any(other.rom_start <= offset < other.rom_end and other.contains(dest, 4)
                                        for other in siblings))
            if independent:continue
            if not any(at<c<end for c in cuts) and at in cuts and end in cuts:continue
            # Retain alignment in the original image, outside the C function.
            if filler is not None:
                padding.add((filler,at))
                cuts.add(at)
            if at in proposed_padding:
                padding.add(proposed_padding[at])
                cuts.update(proposed_padding[at])
            accepted.append((at,end));cuts={c for c in cuts if not at<c<end}|{at,end}
            if tail is not None:
                cuts = {c for c in cuts if not end<c<following}
                padding.add((end, following))
            if end-8 in lines and lines[end-8].word==JR_RA:
                if (following:=seed(end)) is not None:heapq.heappush(pending,following)
        if not accepted:result.extend(group);continue
        names={f.rom:f.name for f in group};by_start={f.rom:f for f in group}
        labels=set().union(*(f.labels for f in group))
        # A proposed cut can land inside an unowned alignment hole. Do not
        # invent an owner for it: retain the original group for review.
        spans = _owned_partition(group, cuts, padding)
        if spans is None:
            log(f'Kept original boundaries near 0x{lo+mapping:08X}: a proposed split crosses unowned alignment.')
            result.extend(group)
            continue
        changed+=len(accepted)
        for start,end in spans:
            source=by_start.get(start) or next(f for f in group if f.rom<=start<f.rom+f.size)
            name=names.get(start,f'func_{start+mapping:08X}')
            body=[replace(lines[at]) for at in range(start,end,4)]
            local={f.name:f.vram for f in group if start<f.rom<end}
            for line in body:
                line.operands=re.sub(r'[\w.]+',lambda m,local=local:f'.L{local[m[0]]:08X}' if m[0] in local else m[0],line.operands)
            owned={a for a in labels if start+mapping<=a<end+mapping}|set(local.values())
            result.append(replace(source,name=name,vram=start+mapping,rom=start,lines=body,labels=owned,piece=source.piece if start==source.rom and not any(a==start and b==end for a,b in accepted) else False))
    if changed:
        # Joining a validated body can expose alignment that the disassembler
        # originally attached to the preceding routine.
        recovered_gaps = multiword_alignment(result, image, order, owner, explicit | pointers, references,
                                             direct_calls, data, segments, console)
        if recovered_gaps:
            if excluded is not None:
                excluded.extend((fn.rom, fn.vram, fn.size) for fn in result if (fn.rom, fn.vram) in recovered_gaps)
            result = [fn for fn in result if (fn.rom, fn.vram) not in recovered_gaps]
            log(f'Left {len(recovered_gaps)} newly exposed alignment fragments in the original image.')
        # A label moved to a separate body is now an entry symbol, not a local
        # label in the preceding assembly file. Keep cross-body branches linkable.
        entries={(owner(fn),fn.vram):fn.name for fn in result}
        rewritten=[]
        for fn in result:
            body=[]
            for line in fn.lines:
                def entry(match, fn=fn):
                    address=int(match[1],16)
                    return entries.get((owner(fn),address),match[0]) if not fn.vram<=address<fn.vram+fn.size else match[0]
                body.append(replace(line,operands=_LOCAL_REF.sub(entry,line.operands)))
            rewritten.append(replace(fn,lines=body))
        result=rewritten
    if changed:log(f'Automatically repaired {changed} proven function boundaries; original instruction bytes retained. Uncertain entries still need review.')
    entered=explicit|pointers|set(destinations)
    def referenced(fn):
        return (fn.vram in explicit or fn.vram in pointers or any(offset!=fn.rom for offset,_ in references.get(fn.vram,()))
                or data_index.overlaps(fn.rom, fn.rom+fn.size))
    # A resplit can give padding its own source unit, so adjacent unit names
    # do not establish whether an isolated nop belongs to an entry.
    returns_by_end = {(fn.rom+fn.size, fn.vram-fn.rom) for fn in result
                      if fn.size >= 8 and fn.lines[-2].word == JR_RA}
    protected = sorted(entered)
    inline_data = set(inline_data)
    entries_by_rom = {(fn.rom, fn.vram):fn for fn in result}

    def zero_alignment(fn, previous):
        if fn.size != 4 or fn.lines[0].word or image[fn.rom:fn.rom+4] != bytes(4):
            return False
        mapping = fn.vram-fn.rom
        for before in range(fn.rom, max(-1, fn.rom-HOLE), -4):
            returned = (before, mapping) in returns_by_end
            looped = previous is not None and closes_with_back_edge(previous, before, mapping)
            exception_fallback = (previous is not None and owner(previous)==owner(fn)
                                  and previous.rom+previous.size==before and previous.size>=16
                                  and previous.lines[-2].word>>26==3
                                  # The zero thread argument can be set before the call or in its delay slot.
                                  and ([line.word for line in previous.lines[-4:-2]]==[0x42000018,0x00002021]
                                       and not previous.lines[-1].word
                                       or previous.lines[-3].word==0x42000018
                                       and previous.lines[-1].word in (0x00002021,0x00002025)))
            if not (returned or looped or exception_fallback) or any(image[before:fn.rom+4]):
                continue
            index = owner(fn)[0]
            limit = segments[index].rom_end if index >= 0 else len(image)
            after = before
            while after < min(limit, len(image)-3, before+LONG_ALIGNMENT+4) and image[after:after+4] == bytes(4):
                after += 4
            following = entries_by_rom.get((after, after+mapping))
            if exception_fallback:
                transfer = previous.lines[-2]
                target = ((transfer.vram+4)&0xf0000000)|((transfer.word&0x3ffffff)<<2)
                if following is None or after-before > HOLE:
                    continue
                adjacent = following.vram == target and not following.vram%16 and is_frame(following.lines[0].word)
                scheduler = (not following.vram%8 and any(is_frame(line.word) for line in following.lines[:3])
                             and calls_current_thread_dispatch(image, target, previous.vram, segments, order))
                # A separate SDK leaf can follow the exception fallback when
                # the thread destroyer lives elsewhere in the same mapping.
                interrupt_leaf = (fn.rom == before and after-before == 4
                                  and following.vram in direct_calls and not following.vram%16
                                  and tuple(line.word for line in following.lines)
                                  == (0x40086000, 0x2401fffe, 0x01014824, 0x40896000,
                                      0x31020001, 0, JR_RA, 0)
                                  and calls_current_thread_dispatch(image, target, previous.vram, segments, order))
                if not (adjacent or scheduler or interrupt_leaf):
                    continue
            if looped and (following is None or following.vram not in direct_calls
                           or after-before != 4 and (after-before > HOLE or following.vram % 16)):
                return False
            if after-before > HOLE:
                # A pointer into a zero run can enter its suffix. Only the prefix before
                # the earliest possible entry is unreachable from that pointer.
                next_is_data = following is None and (after, after+mapping) in inline_data
                next_is_entry = (following is not None and not following.vram%8 and following.vram in direct_calls
                                 and (is_frame(following.lines[0].word)
                                      or assembly_extent(image,following.rom,following.rom+following.size,
                                                         following.vram,console,order,allow_cache=True)==following.size))
                if (following is not None and not next_is_entry and not following.vram % 8
                        and (following.vram in direct_calls or following.vram in pointers
                             or any(source in reference_bodies
                                    and not following.rom <= source < following.rom+following.size
                                    for source, _ in references.get(following.vram, ())))):
                    from ..arch.mips_gaps import extent

                    # A called leaf may contain code outside the assembly-only
                    # recognizer. A pointer table or an address materialized by
                    # other code can name an entry without a direct call. Require
                    # the entire body to close before accepting its alignment.
                    flow = extent(image, following.rom, following.rom+following.size, following.vram,
                                  order, console.cpu_variant)
                    next_is_entry = flow['direct_flow_closed'] and flow['extent_bytes'] == following.size
                if (following is not None and not next_is_entry and not following.vram % 8
                        and any(source in reference_bodies and not following.rom <= source < following.rom+following.size
                                for source, _ in references.get(following.vram, ()))
                        and _verified_sdk_prefix(following, image, console, order)):
                    next_is_entry = True
                if after-before > LONG_ALIGNMENT or not (next_is_data or next_is_entry):
                    return False
                candidates = b'|'.join(re.escape(addr.to_bytes(4,order))
                                       for addr in range(before+mapping,after+mapping,4))
                if any(not match.start()%4 and int.from_bytes(match[1],order)<=fn.vram
                       for match in re.finditer(b'(?=('+candidates+b'))', image)):
                    return False
            index = bisect_right(protected, before+mapping-1)
            while index<len(protected) and protected[index]<after+mapping:
                if protected[index] not in data_only and (after-before<=HOLE or protected[index]<=fn.vram):
                    return False
                index += 1
            owners = [s for s in segments if s.rom_start <= before-8 < after <= s.rom_end
                      and s.vram-s.rom_start == mapping and s.contains(before+mapping-8, after-before+8)]
            return len(owners) == 1 and not data_index.overlaps(before, after)
        return False

    # A disassembler can start code in the tail of a double constant. Keep the
    # proof tied to actual typed loads and to the single mapped segment.
    loaded_words = loaded_constant_words(functions)
    recovered_data=[]
    predecessors={(fn.rom+fn.size,fn.vram+fn.size):fn for fn in result if fn.size>=8}
    kept=[];dropped=markers=recovered_shared=recovered_fallthrough=recovered_continuations=shared_delay_entries=return_wrappers=backward_loops=cache_prefixes=saved_stack_tails=0;ordered=sorted(result,key=lambda f:(owner(f),f.rom))
    leading_zero_targets = {fn.vram+delta for fn in ordered if fn.size == 4 and not fn.lines[0].word
                            and owner(fn)[0] >= 0 and segments[owner(fn)[0]].rom_start == fn.rom
                            for delta in (0, 4)}
    raw_leading_references = None

    def raw_leading_targets():
        nonlocal raw_leading_references
        if raw_leading_references is None:
            from ..arch.mips_references import references as raw_references

            raw_leading_references = {target for segment in segments
                                      for target, _, _ in raw_references(image, segment.rom_start,
                                                                         min(segment.rom_end, len(image)), segment.vram,
                                                                         big_endian=console.big_endian)
                                      if target in leading_zero_targets}
        return raw_leading_references

    local_direct_calls = defaultdict(set)
    def bank_key(source):
        index = owner(source)[0]
        return (segments[index].exclusive_ram_id, source.vram-source.rom) if index >= 0 else None
    if console.arch == 'mips':
        for source in ordered:
            bank = bank_key(source)
            if bank is None:
                continue
            for line in source.lines:
                if (line.word >> 26 == 3 and 0 <= line.rom <= len(image)-4
                        and int.from_bytes(image[line.rom:line.rom+4], order) == line.word):
                    target = (line.vram & 0xf0000000) | ((line.word & 0x3ffffff) << 2)
                    local_direct_calls[bank, target].add(line.rom)
    for i,fn in enumerate(ordered):
        previous=kept[-1] if kept else None;following=ordered[i+1] if i+1<len(ordered) else None
        successor = following if fn.size == 4 else original_entries.get((fn.rom+4, fn.vram+4))
        merged = fn.size > 4
        if (previous is not None and successor is not None and owner(fn)[0] >= 0
                and owner(previous) == owner(fn) == owner(successor)
                and previous.rom+previous.size == fn.rom and previous.vram+previous.size == fn.vram
                and previous.lines[-1].word == JR_RA and not fn.lines[0].word
                and (not merged or successor.size == fn.size-4
                     and [line.word for line in successor.lines] == [line.word for line in fn.lines[1:]])
                and image[fn.rom:fn.rom+4] == bytes(4) and fn.vram in direct_calls
                and any(segments[owner(fn)[0]].rom_start <= source < segments[owner(fn)[0]].rom_end
                        and int.from_bytes(image[source:source+4], order) >> 26 == 3
                        for source, _ in references.get(fn.vram, ()))
                and successor.rom == fn.rom+4 and successor.vram == fn.vram+4
                and is_frame(successor.lines[0].word)
                and not data_index.overlaps(fn.rom, fn.rom+4)
                and called_extent(image, successor.rom, successor.rom+successor.size, successor.vram,
                                  big_endian=console.big_endian, cpu=console.cpu_variant,
                                  asm_check=console.asm_reason,
                                  table_ranges=_tables_for_bank(tables, segments, segments[owner(fn)[0]])) == successor.size):
            # A call may enter on the previous return's NOP delay slot and then
            # fall into the next closed function. Keep both addresses: the
            # word completes the return, while the entry remains a symbol.
            kept[-1] = replace(previous, lines=previous.lines+[fn.lines[0]])
            data.append(DataSymbol(fn.name, fn.vram, fn.rom, 0, 'func'))
            if merged:
                kept.append(replace(successor, lines=fn.lines[1:],
                                    labels=successor.labels | {a for a in fn.labels if a >= successor.vram}))
            shared_delay_entries += 1
            continue
        if (previous is not None and owner(fn)[0] >= 0 and owner(previous) == owner(fn)
                and saved_stack_shared_tail(previous, fn, image, order, segments, entered_addresses, data)):
            padding = [AsmLine(previous.rom+previous.size, previous.vram+previous.size, 0, 'nop', '')] if fn.rom > previous.rom+previous.size else []
            kept[-1] = replace(previous, lines=previous.lines+padding+fn.lines,
                               labels=previous.labels | fn.labels,
                               entry_aliases={**previous.entry_aliases, fn.vram:fn.name})
            data.append(DataSymbol(fn.name, fn.vram, fn.rom, 0, 'func'))
            saved_stack_tails += 1
            continue
        if _unentered_framed_continuation(previous, fn, owner, entered_addresses, referenced, data_index):
            # A framed function falls straight into an unentered continuation
            # that restores its exact frame before returning.
            kept[-1] = replace(previous, lines=previous.lines+fn.lines,
                               labels=previous.labels | fn.labels,
                               entry_aliases={**previous.entry_aliases, **fn.entry_aliases})
            recovered_continuations += 1
            continue
        if overlay_end_marker(fn, previous, following, image, order, segments) and not referenced(fn):
            data.append(DataSymbol(fn.name, fn.vram, fn.rom, 4, 'data'))
            markers += 1
            continue
        # A hand-written wrapper temporarily replaces $ra to reuse a separately
        # callable leaf, then returns through the saved register. Preserve both
        # entries and its local continuation when the whole shape is proven.
        wrapper = kept[-2] if len(kept) >= 2 else None
        if (wrapper is not None and owner(wrapper)[0] >= 0 and owner(wrapper) == owner(previous) == owner(fn)
                and wrapper.vram in direct_calls and previous.vram in direct_calls
                and fn.size == 8 and fn.lines[0].word == 0x03200008):
            external = external_entries(wrapper, fn)
            if shared_return_wrapper(wrapper, previous, fn, image, console, order, segments, external, data):
                kept[-2] = replace(wrapper, lines=wrapper.lines+previous.lines+fn.lines,
                    labels=wrapper.labels | previous.labels | fn.labels,
                    entry_aliases={**wrapper.entry_aliases, previous.vram:previous.name, fn.vram:fn.name})
                kept.pop()
                data.extend((DataSymbol(previous.name,previous.vram,previous.rom,0,'func'),
                             DataSymbol(fn.name,fn.vram,fn.rom,0,'func')))
                return_wrappers += 1
                continue
        if (previous is not None and owner(previous)[0] >= 0 and owner(previous) == owner(fn)
                and previous.size == 8 and previous.vram not in direct_calls and fn.vram in direct_calls
                and previous.lines[0].word >> 26 in (20,21,22,23)):
            external = external_entries(previous, fn)
            if backward_loop_entry(previous,fn,image,console,order,segments,external,data):
                kept[-1] = replace(previous,lines=previous.lines+fn.lines,labels=previous.labels|fn.labels,
                                   entry_aliases={**previous.entry_aliases,fn.vram:fn.name})
                data.append(DataSymbol(fn.name,fn.vram,fn.rom,0,'func'))
                backward_loops += 1
                continue
        if (previous is not None and owner(previous)[0] >= 0 and owner(previous) == owner(fn)
                and previous.vram not in direct_calls and fn.vram in direct_calls
                and 8 <= previous.size <= 64 and fn.size >= 16 and fn.lines[0].word >> 26 == 47):
            external = external_entries(previous, fn)
            if cache_fallthrough(previous,fn,image,console,order,segments,external,data):
                kept[-1] = replace(previous,lines=previous.lines+fn.lines,labels=previous.labels|fn.labels,
                                   entry_aliases={**previous.entry_aliases,fn.vram:fn.name})
                data.append(DataSymbol(fn.name,fn.vram,fn.rom,0,'func'))
                cache_prefixes += 1
                continue
        same_owner = previous is not None and owner(previous) == owner(fn)
        possible_fallthrough = (same_owner and 8 <= previous.size <= 128 and fn.lines
                                and previous.rom+previous.size == fn.rom
                                and previous.vram+previous.size == fn.vram and is_frame(fn.lines[0].word))
        both_called = same_owner and previous.vram in direct_calls and fn.vram in direct_calls
        both_local_called = (same_owner and owner(fn)[0] >= 0 and previous.size in (4, 12)
                             and previous.rom+previous.size == fn.rom
                             and previous.vram+previous.size == fn.vram and
                             all(any(not previous.rom <= source < fn.rom+fn.size
                                     for source in local_direct_calls.get((bank_key(fn), target), ()))
                                 for target in (previous.vram, fn.vram)))
        # A single argument adjustment can also be an independently callable
        # prefix to a leaf, even when only the shared entry is called here.
        arg_adjust = (same_owner and previous.size == 4 and previous.lines
                      and previous.lines[0].word >> 26 == 9
                      and 4 <= (previous.lines[0].word >> 21) & 31 <= 7
                      and (previous.lines[0].word >> 21) & 31 == (previous.lines[0].word >> 16) & 31)
        possible_shuffle = same_owner and fn.vram in direct_calls and (previous.size in (8, 12) or arg_adjust)
        external = external_entries(previous, fn) if possible_fallthrough or both_called or both_local_called or possible_shuffle else set()
        fallthrough = (possible_fallthrough
                       and shared_fallthrough_frame(previous,fn,image,console,order,segments,external,data))
        if (same_owner
                and (fn.vram in named_or_pointed
                     and shared_entry_leaf(previous,fn,image,console,order,segments,entered)
                     or (both_called or possible_shuffle)
                     and shared_called_leaf(previous,fn,image,console,order,segments,external,data)
                     or (both_local_called and
                         compressed_shared_leaf(previous,fn,image,console,order,segments,external,data))
                     or fallthrough)):
            kept[-1] = replace(previous,lines=previous.lines+fn.lines,
                               labels=previous.labels|fn.labels,
                               entry_aliases={**previous.entry_aliases,fn.vram:fn.name})
            data.append(DataSymbol(fn.name,fn.vram,fn.rom,0,'func'))
            if fallthrough:recovered_fallthrough += 1
            else:recovered_shared += 1
            continue
        if (same_owner and not previous.piece and not fn.piece
                and not previous.entry_aliases and not fn.entry_aliases
                and 4 <= previous.size <= 64 and previous.rom+previous.size == fn.rom
                and previous.vram+previous.size == fn.vram and fn.lines
                and (is_frame(fn.lines[0].word) or len(fn.lines) > 1 and is_frame(fn.lines[1].word))
                and not data_index.overlaps(previous.rom, fn.rom+fn.size)
                and any(not previous.rom <= source < fn.rom+fn.size
                        for source in local_direct_calls.get((bank_key(fn), previous.vram), ()))):
            external = external_entries(previous, fn)
            bank = segments[owner(fn)[0]]
            def return_padding_source(source, previous=previous):
                # An alignment word after a completed return can decode as a
                # branch into the next called body, but is never executed.
                address = source + previous.vram-previous.rom
                word = int.from_bytes(image[source:source+4], order) if 0 <= source <= len(image)-4 else 0
                return (source == previous.rom-4 and address % 8 == 4
                        and (source, previous.vram-previous.rom) in returns_by_end
                        and address not in entered_addresses and not data_index.overlaps(source, source+4)
                        and word >> 26 in (1, 4, 5, 6, 7, 20, 21, 22, 23))

            unsafe = {target for target in external if previous.vram < target < fn.vram+fn.size
                      and (target in explicit or target in pointers
                           or any(not previous.rom <= source < fn.rom+fn.size
                                  and not return_padding_source(source)
                                  and not _sibling_scoped_reference(source, target, bank, segments, image, order)
                                  for source, _ in references.get(target, ())))}
            if (not unsafe
                    and not any((bank_key(fn), target) in local_direct_calls
                                for target in range(previous.vram+4, fn.vram+fn.size, 4))
                    and image[previous.rom:fn.rom+fn.size] == b''.join(
                        line.word.to_bytes(4, order) for part in (previous, fn) for line in part.lines)
                    and called_extent(image, previous.rom, fn.rom+fn.size, previous.vram,
                        big_endian=console.big_endian, cpu=console.cpu_variant, asm_check=console.asm_reason,
                        max_lead=32) == previous.size+fn.size):
                # A same-bank call reaches the scheduled prefix, and the
                # complete balanced body has no independently entered tail.
                kept[-1] = replace(previous, lines=previous.lines+fn.lines, labels=previous.labels|fn.labels)
                recovered_continuations += 1
                continue
        predecessor=predecessors.get((fn.rom,fn.vram))
        if (fn.size >= 16 and fn.size % 4 == 0 and owner(fn)[0] >= 0
                and all(line.word in starts for line in fn.lines)
                and image[fn.rom:fn.rom+fn.size] == b''.join(line.word.to_bytes(4, order) for line in fn.lines)
                and not _has_address_in_range(explicit_or_transfer_sorted, fn.vram, fn.vram+fn.size)
                and not data_index.overlaps(fn.rom, fn.rom+fn.size)):
            # An array whose every word names a discovered entry is data even
            # when a caller passes its address and splat creates a function.
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data'))
            continue
        if (owner(fn)[0] >= 0 and not _has_address_in_range(explicit_or_transfer_sorted, fn.vram, fn.vram+fn.size)
                and not data_index.overlaps(fn.rom, fn.rom+fn.size)
                and terminated_mapped_addresses(fn, image, order, segments, segments[owner(fn)[0]])):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data'))
            continue
        if (terminal_loaded_record(fn, previous, image, order, segments, functions, references,
                                   lines_by_rom, data_entry_targets, data)):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data'))
            continue
        if (leading_loaded_constants(fn, following, image, order, segments, loaded_words,
                                     data_entry_targets, data)):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data'))
            continue
        if (boot_string_suffix(fn, following, image, order, segments, data, entered)
                and not data_index.overlaps(fn.rom, fn.rom+fn.size)):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data', boundary_proven=True))
            continue
        if (fn.size == 4 and fn.lines[0].word == 0x30000000
                and fn.vram not in data_entry_targets
                and leading_constant_padding(fn, following, image, order, segments, direct_calls, entered-{fn.vram})
                and string_address_references(fn, references, lines_by_rom, reference_bodies)
                and not data_index.overlaps(fn.rom, fn.rom+fn.size)):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data'))
            continue
        if leading_repeated_double(fn, following, image, order, segments, direct_calls) and not referenced(fn):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data', boundary_proven=True))
            continue
        if (fn.vram in data_only and predecessor is not None and owner(fn)==owner(predecessor)
                and predecessor.lines[-2].word==JR_RA
                and (not fn.lines[0].word or fn.size==8)):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data'))
            continue
        if (fn.vram not in data_entry_targets and owner(fn)[0]>=0
                and predecessor is not None and owner(fn)==owner(predecessor)
                and default_color_word(fn, predecessor, following, image, order, references, direct_calls)):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, 4, 'data'))
            continue
        if (terminal_filename_alignment(fn, predecessor, image, order, segments)
                and not any(address in entered or address.to_bytes(4, order) in image
                            for address in range(fn.vram, fn.vram+fn.size, 4))
                and not data_index.overlaps(fn.rom, fn.rom+fn.size)):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data'))
            continue
        if (terminal_symbol_record(fn, predecessor, image, order, segments)
                and not _has_address_in_range(explicit_or_transfer_sorted, fn.vram, fn.vram+fn.size)
                and not referenced(fn) and fn.vram.to_bytes(4, order) not in image):
            recovered_data.append(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data', boundary_proven=True))
            continue
        if ((terminal_data_alignment(fn, predecessor, image, order, segments)
             or terminal_halfword_data_alignment(fn, predecessor, image, order, segments)
             or terminal_descending_halfwords(fn, predecessor, image, order, segments)
             or terminal_memory_ranges(fn, predecessor, image, order, segments)
             or terminal_display_modes(fn, predecessor, image, order, segments)) and not referenced(fn)):
            dropped+=1;continue
        if (fn.size == 4 and previous is not None and following is not None
                and owner(fn)[0] >= 0 and owner(previous) == owner(fn) == owner(following)
                and previous.rom+previous.size == fn.rom and previous.vram+previous.size == fn.vram
                and following.rom == fn.rom+4 and following.vram == fn.vram+4
                and previous.size >= 8 and previous.lines[-2].word == JR_RA
                and fn.lines[0].word == previous.lines[-1].word
                and image[fn.rom:fn.rom+4] == fn.lines[0].word.to_bytes(4, order)
                and following.vram in direct_calls and not referenced(fn)):
            # A duplicate of the return delay slot between the closed function
            # and the independently called next entry is unreachable padding.
            dropped += 1
            continue
        if (fn.size == 12 and previous is not None and following is not None
                and owner(fn)[0] >= 0 and owner(previous) == owner(fn) == owner(following)
                and previous.size == 8 and previous.rom+8 == fn.rom and previous.vram+8 == fn.vram
                and previous.lines[0].word == 0x08000000 | ((previous.vram >> 2) & 0x03ffffff)
                and previous.lines[1].word == 0 and previous.vram in direct_calls
                and following.rom == fn.rom+8 and following.vram == fn.vram+8
                and following.vram in direct_calls and is_frame(following.lines[0].word)
                and fn.lines[-1].word == following.lines[0].word
                and not ({fn.vram, fn.vram+4} & entered_addresses)
                and not any(m.start() % 4 == 0 for m in re.finditer(
                    re.escape((fn.vram+4).to_bytes(4, order)), image))
                and not data_index.overlaps(fn.rom, fn.rom+8)
                and image[fn.rom:fn.rom+12] == b''.join(line.word.to_bytes(4, order) for line in fn.lines)):
            import rabbitizer
            if all(rabbitizer.Instruction(line.word).hasDelaySlot() for line in fn.lines[:2]):
                # Two unentered transfer words after a called self-loop cannot be its fallthrough; the
                # second transfer would also be in the first one's delay slot. The called frame overlaps
                # only because the disassembler borrowed its first word as that second transfer's slot.
                dropped += 1
                continue
        if zero_alignment(fn, previous):
            if fn.vram in data_only:
                recovered_data.append(DataSymbol(fn.name,fn.vram,fn.rom,4,'data'))
            else:
                dropped+=1
            continue
        if (fn.size == 4 and not fn.lines[0].word and owner(fn)[0] >= 0
                and segments[owner(fn)[0]].rom_start == fn.rom
                and following is not None and owner(fn) == owner(following)
                and following.rom-fn.rom in (4, 8) and following.vram-fn.vram == following.rom-fn.rom
                and following.vram % 16 == 0 and following.vram in direct_calls
                and not referenced(fn) and not data_index.overlaps(fn.rom, following.rom)
                and image[fn.rom:following.rom] == bytes(following.rom-fn.rom)
                and not any(at in entered_addresses or at in raw_leading_targets()
                            for at in range(fn.vram, following.vram, 4))
                and not any(not match.start() % 4 for at in range(fn.vram, following.vram, 4)
                            for match in re.finditer(re.escape(at.to_bytes(4, order)), image))):
            from ..arch.mips_gaps import extent

            # A called closed leaf can follow one or two unentered alignment
            # words at a mapping's start. Check its flow even if the separate
            # assembly classifier has no C verdict for the leaf.
            flow = extent(image, following.rom, following.rom+following.size, following.vram,
                          order, console.cpu_variant)
            if flow['direct_flow_closed'] and flow['return_sites'] and flow['extent_bytes'] == following.size:
                dropped += 1
                continue
        if (filler_extent(fn.size,fn.lines[0].word) and following is not None
                and owner(fn)==owner(following) and following.rom==fn.rom+4 and following.vram==fn.vram+4):
            returned = (previous is not None and owner(previous)==owner(fn)
                        and previous.rom+previous.size==fn.rom
                        and previous.size>=8 and previous.lines[-2].word==JR_RA)
            # A separately called entry can follow a return in a piece that has
            # no standalone function record. Confirm the bytes in its mapping.
            if not returned and following.vram in direct_calls and owner(fn)[0]>=0:
                segment = segments[owner(fn)[0]]
                returned = raw_return_before(fn, segment, segments, image, order)
            if not alignment_fill(fn.vram,returned,following.vram in entered or is_frame(following.lines[0].word),
                                  referenced(fn) and fn.vram not in data_only):
                kept.append(fn)
                continue
            if fn.vram in data_only:
                recovered_data.append(DataSymbol(fn.name,fn.vram,fn.rom,4,'data'))
            else:
                dropped+=1
            continue
        kept.append(fn)
    if dropped:
        log(f'Left {dropped} alignment words out of the functions: original bytes kept in the image.')
    if markers:
        log(f'Recovered {markers} overlay end markers as data.')
    if recovered_data:
        data.extend(replace(item, boundary_proven=True) for item in recovered_data)
        log(f'Recovered {len(recovered_data)} referenced words as data between functions.')
    if recovered_shared:
        log(f'Recovered {recovered_shared} closed leaves with independently entered assembly tails.')
    if recovered_fallthrough:
        log(f'Recovered {recovered_fallthrough} straight initializers with preserved framed entries.')
    if cache_prefixes:
        log(f'Joined {cache_prefixes} proven cache-writing fallthroughs, preserving their called entries.')
    if backward_loops:
        log(f'Joined {backward_loops} backward-entered assembly loops, preserving their callable entries.')
    if return_wrappers:
        log(f'Recovered {return_wrappers} shared assembly return wrappers with their entry symbols.')
    if saved_stack_tails:
        log(f'Recovered {saved_stack_tails} saved-stack bodies with their shared entry symbols.')
    if recovered_continuations:
        log(f'Joined {recovered_continuations} unentered framed continuations.')
    if shared_delay_entries:
        log(f'Preserved {shared_delay_entries} called NOP entries shared with a return delay slot.')
    final = kept if dropped or markers or recovered_data or recovered_shared or recovered_fallthrough or recovered_continuations or shared_delay_entries or return_wrappers or backward_loops or cache_prefixes or saved_stack_tails else result if changed else functions
    if dropped and any(_continuation_frame(head) and head.rom+head.size == tail.rom
                       and head.vram+head.size == tail.vram and tail.size >= 8
                       and tail.lines[-2].word == JR_RA for head, tail in zip(final, final[1:])):
        # A discarded alignment word can decode as a call. Its stale edge must
        # not keep a later continuation separate, but real remaining calls,
        # pointers and explicitly named entries must still protect it.
        starts = {fn.vram for fn in final}
        names = {fn.name: fn.vram for fn in final}
        fresh_pointers, fresh_refs, _, _, _ = _scan_image_and_references(
            final, image, console, starts, slots, store_tails, shared, names)
        fresh_pointers = _discard_payload_pointers(
            fresh_pointers, image, order, console.import_nonpointer_ranges(image, segments))
        for dest, offset, segment in shared:
            fresh_refs[dest].discard((offset, segment))
            if not fresh_refs[dest]:
                del fresh_refs[dest]
        fresh_entered = explicit | fresh_pointers | set(fresh_refs)

        def fresh_referenced(fn):
            return (fn.vram in explicit or fn.vram in fresh_pointers
                    or any(offset != fn.rom for offset, _ in fresh_refs.get(fn.vram, ()))
                    or data_index.overlaps(fn.rom, fn.rom + fn.size))

        revised, joined = [], 0
        for fn in final:
            head = revised[-1] if revised else None
            if _unentered_framed_continuation(head, fn, owner, fresh_entered, fresh_referenced, data_index):
                revised[-1] = replace(head, lines=head.lines+fn.lines, labels=head.labels | fn.labels,
                                      entry_aliases={**head.entry_aliases, **fn.entry_aliases})
                joined += 1
            else:
                revised.append(fn)
        if joined:
            final = revised
            log(f'Joined {joined} unentered framed continuations after removing alignment references.')
    # Closing called bodies can expose a stale fragment that was initially part
    # of a larger piece. Recheck the frozen result with the same entry guards.
    late_stale = stale_code_copies(final, image, order, console, segments, owner, explicit,
                                   references, direct_calls, data)
    if late_stale:
        # Reimport must not restore the old function solely because its bytes
        # still exist. Keep its original extent and record why it was removed.
        data.extend(DataSymbol(fn.name, fn.vram, fn.rom, fn.size, 'data', boundary_proven=True)
                    for fn in final if (fn.rom, fn.vram) in late_stale)
        final = [fn for fn in final if (fn.rom, fn.vram) not in late_stale]
        log(f'Left {len(late_stale)} additional proven stale code copies in the original image.')
    # A verified SDK trampoline is a separate object entry even when splat
    # attached the exception handler it jumps to. Preserve the complete delay
    # slot and make the handler's existing address independently linkable.
    split_entries = []
    names = {fn.name for fn in final}
    starts = {(fn.rom, fn.vram) for fn in final}
    for fn in final:
        entry = fn.vram+16
        name = f'func_{entry:08X}'
        external = any(source in reference_bodies and not fn.rom <= source < fn.rom+fn.size
                       for source, _ in references.get(fn.vram, ()))
        if (not external or name in names or (fn.rom+16, entry) in starts
                or not _verified_sdk_prefix(fn, image, console, order)
                or any(fn.vram < at < entry for at in explicit | pointers | set(references) | fn.labels | set(fn.entry_aliases))
                or any(d.rom is not None and d.size and d.rom < fn.rom+16 and fn.rom < d.rom+d.size for d in data)):
            split_entries.append(fn)
            continue
        if any(any(not match.start() % 4 for match in re.finditer(
                b'(?=(' + re.escape(address.to_bytes(4, order)) + b'))', image))
               for address in range(fn.vram+4, entry, 4)):
            split_entries.append(fn)
            continue
        head = replace(fn, lines=fn.lines[:4], labels={a for a in fn.labels if a < entry},
                       entry_aliases={a:n for a,n in fn.entry_aliases.items() if a < entry})
        tail = replace(fn, name=name, rom=fn.rom+16, vram=entry, lines=fn.lines[4:],
                       labels={a for a in fn.labels if a >= entry},
                       entry_aliases={a:n for a,n in fn.entry_aliases.items() if a >= entry})
        alias = f'D_{entry:08X}'
        if not any(item.name == alias for item in data):
            data.append(DataSymbol(alias, entry, fn.rom+16, 0, 'func'))
        split_entries.extend((head, tail))
        names.add(name)
    if len(split_entries) != len(final):
        log(f'Separated {len(split_entries)-len(final)} verified SDK entry preambles from their handlers.')
    final = split_entries
    return _restore_original_delay_slots(final, original_entries, image, order)



def identified_sdk_tail(console, image, tail):
    """Keep separately identifiable SDK routines intact for SDK classification."""
    import hashlib

    code = image[tail.rom:tail.rom+tail.size]
    if (tail.size in console.sdk_assembly_sizes and console.sdk_assembly_identity(code,big_endian=console.big_endian)):
        return True
    lo, hi = console.sdk_shape_sizes
    if lo <= tail.size <= hi and console.sdk_shape_identity(code,big_endian=console.big_endian):
        return True
    return bool(tail.size in console.sdk_linked_sizes
                and console.sdk_linked_identity(code,hashlib.sha1(image).hexdigest()))


def cache_fallthrough(head, tail, image, console, order, segments, entered, data):
    """A global pointer update falls into a separately called cache-writing leaf."""
    import rabbitizer

    from ..arch.mips import _mips_uses, rabbitizer_category
    from ..arch.mips_assets import read

    if (head.piece or tail.piece or not 8 <= head.size <= 64 or tail.size < 16
            or head.rom+head.size != tail.rom or head.vram+head.size != tail.vram
            or head.entry_aliases or tail.entry_aliases
            or sum(segment.contains(head.vram,head.size+tail.size) for segment in segments) != 1
            or any(head.vram <= address < tail.vram+tail.size and address != tail.vram for address in entered)):
        return False
    end = tail.rom+tail.size
    if (end > len(image) or any(d.rom is not None and d.rom < end and head.rom < d.rom+d.size for d in data)
            or image[head.rom:end] != b''.join(line.word.to_bytes(4,order) for fn in (head,tail) for line in fn.lines)
            or len(tail.lines) < 2 or any(line.word >> 26 != 47 for line in tail.lines[:2])):
        return False
    if identified_sdk_tail(console,image,tail):
        return False
    for line in head.lines:
        instruction = rabbitizer.Instruction(line.word,line.vram,rabbitizer_category(console.cpu_variant))
        uses = _mips_uses(line.word,console.cpu_variant)
        if (not instruction.isValid() or instruction.hasDelaySlot() or uses is None
                or {29,31} & (uses[0] | uses[1])
                or instruction.getOpcodeName() in ('eret','break','syscall','teq','tne','tge','tgeu','tlt','tltu')):
            return False
    facts = read(head.vram,image[head.rom:tail.rom],big_endian=console.big_endian,cpu=console.cpu_variant)
    addresses = {kind:{event['place']['value'] for event in facts['events']
                       if event.get('kind') == kind and event.get('place',{}).get('kind') == 'constant'
                       and 0x80000000 <= event['place']['value'] < 0x80800000}
                 for kind in ('load','store')}
    if not addresses['load'] & addresses['store']:
        return False
    return (assembly_extent(image,tail.rom,end,tail.vram,console,order,allow_cache=True) == tail.size
            and assembly_extent(image,head.rom,end,head.vram,console,order,allow_cache=True) == head.size+tail.size)


def backward_loop_entry(head, body, image, console, order, segments, entered, data):
    """Keep a callable leaf whose loop branches back to the preceding two words."""
    if (head.piece or body.piece or head.size != 8 or body.size < 16 or head.entry_aliases or body.entry_aliases
            or head.rom+head.size != body.rom or head.vram+head.size != body.vram
            or sum(segment.contains(head.vram,head.size+body.size) for segment in segments) != 1
            or any(head.vram <= address < body.vram+body.size and address != body.vram for address in entered)):
        return False
    end = body.rom+body.size
    if (end > len(image) or any(d.rom is not None and d.rom < end and head.rom < d.rom+d.size for d in data)
            or image[head.rom:end] != b''.join(line.word.to_bytes(4,order) for fn in (head,body) for line in fn.lines)):
        return False
    if identified_sdk_tail(console,image,body):
        return False
    branch = head.lines[0].word
    if branch >> 26 not in (20,21,22,23):
        return False
    delta = branch & 0xffff
    target = head.vram+4+(delta-0x10000 if delta & 0x8000 else delta)*4
    if not body.vram <= target < body.vram+body.size:
        return False
    for line in body.lines:
        op = line.word >> 26
        if op in (1,4,5,6,7,20,21,22,23):
            offset = line.word & 0xffff
            destination = line.vram+4+(offset-0x10000 if offset & 0x8000 else offset)*4
            if destination == head.vram:
                break
    else:
        return False
    return assembly_extent(image,head.rom,end,head.vram,console,order) == head.size+body.size


def shared_return_wrapper(head, body, continuation, image, console, order, segments, entered, data):
    """Prove a saved-$ra wrapper, shared leaf and local return continuation."""
    import rabbitizer

    from ..arch.mips import _mips_uses, rabbitizer_category

    if (head.piece or body.piece or continuation.piece or head.size != 12 or body.size < 8
            or continuation.size != 8 or head.rom+head.size != body.rom
            or body.rom+body.size != continuation.rom or head.vram+head.size != body.vram
            or body.vram+body.size != continuation.vram
            or head.entry_aliases or body.entry_aliases or continuation.entry_aliases
            or sum(segment.contains(head.vram,head.size+body.size+continuation.size) for segment in segments) != 1):
        return False
    end = continuation.rom+continuation.size
    if (end > len(image) or any(d.rom is not None and d.rom < end and head.rom < d.rom+d.size for d in data)
            or any(head.vram < address < continuation.vram+continuation.size and address != body.vram
                   for address in entered)
            or image[head.rom:end] != b''.join(line.word.to_bytes(4,order)
                                                for fn in (head,body,continuation) for line in fn.lines)):
        return False
    if identified_sdk_tail(console,image,body):
        return False
    first, high, low = (line.word for line in head.lines)
    if first != 0x03e0c825 or high >> 16 != 0x3c1f or low >> 16 != 0x27ff:
        return False
    lo = low & 0xffff
    target = (((high & 0xffff) << 16)+(lo-0x10000 if lo & 0x8000 else lo)) & 0xffffffff
    if target != continuation.vram or body.lines[-2].word != JR_RA or continuation.lines[0].word != 0x03200008:
        return False
    for line in body.lines[:-2] + [body.lines[-1], continuation.lines[-1]]:
        instruction = rabbitizer.Instruction(line.word,line.vram,rabbitizer_category(console.cpu_variant))
        uses = _mips_uses(line.word,console.cpu_variant)
        if (not instruction.isValid() or instruction.hasDelaySlot() or uses is None
                or {25,31} & (uses[0] | uses[1])
                or instruction.getOpcodeName() in ('eret','break','syscall','teq','tne','tge','tgeu','tlt','tltu')):
            return False
    return bool(console.asm_reason(image[head.rom:end]))


def compressed_shared_leaf(head, tail, image, console, order, segments, entered, data):
    """Join called entries only when competing mapped bytes are the compressed source of this body."""
    import zlib

    import rabbitizer

    from ..arch.mips import rabbitizer_category
    from ..arch.mips_gaps import extent

    if (head.piece or tail.piece or head.entry_aliases or tail.entry_aliases
            or head.rom+head.size != tail.rom or head.vram+head.size != tail.vram
            or tail.size < 16 or any(head.vram < address < tail.vram+tail.size and address != tail.vram
                                    for address in entered)):
        return False
    words = [line.word for line in head.lines]
    # The known short wrappers either copy an argument or add a constant to
    # the incoming float. Other setup sequences need their own evidence.
    float_setup = (len(words) == 3 and words[0] >> 16 == 0x3c01
                   and words[1] >> 16 == 0xc42d and words[2] == 0x460d6300)
    if words != [0x00a03020] and not float_setup:
        return False
    end = tail.rom+tail.size
    if (end > len(image) or any(d.rom is not None and d.rom < end and head.rom < d.rom+d.size for d in data)
            or image[head.rom:end] != b''.join(line.word.to_bytes(4, order) for part in (head, tail) for line in part.lines)
            or identified_sdk_tail(console, image, tail)):
        return False
    owners = [s for s in segments if s.contains(head.vram, end-head.rom)]
    real = [s for s in owners if s.rom_start <= head.rom < end <= s.rom_end
            and s.vram + head.rom-s.rom_start == head.vram]
    if len(real) != 1 or len(owners) < 2:
        return False

    def invalid_entry(at, vram):
        for delta in (0, 4):
            if at+delta+4 > len(image):
                return False
            instruction = rabbitizer.Instruction(int.from_bytes(image[at+delta:at+delta+4], order),
                                                 vram+delta, rabbitizer_category(console.cpu_variant))
            if not instruction.isValid():
                return True
            if instruction.hasDelaySlot() or instruction.getOpcodeName() in (
                    'eret', 'break', 'syscall', 'teq', 'tne', 'tge', 'tgeu', 'tlt', 'tltu'):
                return False
        return False

    for source in owners:
        if source is real[0]:
            continue
        raw_head = source.rom_start + head.vram-source.vram
        raw_tail = source.rom_start + tail.vram-source.vram
        if not invalid_entry(raw_head, head.vram) or not invalid_entry(raw_tail, tail.vram):
            return False
        # A complete bounded stream must expand to these exact instructions at
        # the same virtual address; coincidence with an unrelated stream is not enough.
        search = raw_head
        matched = False
        for _ in range(32):
            header = image.rfind(b'\x11\x73', source.rom_start, search)
            if header < 0:
                break
            search = header
            if header+5 > raw_head:
                continue
            size = int.from_bytes(image[header+2:header+5], 'big')
            if not 0 < size <= 4*1024*1024:
                continue
            virtual = source.vram + header-source.rom_start
            offset = head.vram-virtual
            if offset < 0 or offset+end-head.rom > size:
                continue
            decoder = zlib.decompressobj(-15)
            try:
                decoded = decoder.decompress(image[header+5:min(source.rom_end, len(image))], size+1)
            except zlib.error:
                continue
            consumed = min(source.rom_end, len(image)) - (header+5) - len(decoder.unused_data)
            if (decoder.eof and len(decoded) == size and raw_tail+8 <= header+5+consumed
                    and decoded[offset:offset+end-head.rom] == image[head.rom:end]):
                matched = True
                break
        if not matched:
            return False
    options = dict(big_endian=console.big_endian, cpu=console.cpu_variant, asm_check=console.asm_reason)
    complete = (leaf_extent(image, head.rom, end, head.vram, **options) == end-head.rom
                or assembly_extent(image, head.rom, end, head.vram, console, order) == end-head.rom)
    if not complete:
        return False
    flow = extent(image, tail.rom, end, tail.vram, order, cpu=console.cpu_variant)
    return (flow['direct_flow_closed'] and not flow['step_limit'] and flow['extent_bytes'] == tail.size
            and flow['decoded_instructions']*4 == tail.size)


def shared_called_leaf(head, tail, image, console, order, segments, entered, data):
    """Keep both called entries when a short prefix falls through into a closed leaf."""
    if (head.size not in (4, 8, 12) or tail.size < 8 or head.rom+head.size != tail.rom
            or head.vram+head.size != tail.vram or head.entry_aliases or tail.entry_aliases
            or any(head.vram < address < head.vram+head.size or tail.vram < address < tail.vram+tail.size
                   for address in entered)):
        return False
    # Longer wrappers must only rearrange the argument registers before
    # falling into the separately callable implementation.
    if head.size > 4 and any(line.word >> 26 != 0 or line.word & 0x7ff != 0x25
                             or not 4 <= (line.word >> 11) & 31 <= 7
                             or (line.word >> 16) & 31 != 0 for line in head.lines):
        return False
    if sum(s.contains(head.vram,head.size+tail.size) for s in segments) != 1:
        return False
    end = tail.rom+tail.size
    if any(d.rom is not None and d.rom < end and head.rom < d.rom+d.size for d in data):
        return False
    if image[head.rom:end] != b''.join(line.word.to_bytes(4,order) for fn in (head,tail) for line in fn.lines):
        return False
    if identified_sdk_tail(console,image,tail):
        return False
    options = dict(big_endian=console.big_endian, cpu=console.cpu_variant, asm_check=console.asm_reason)
    if leaf_extent(image,head.rom,end,head.vram,**options) != head.size+tail.size:
        return False
    # A valid independently entered assembly leaf can start with an FPU
    # instruction that is not itself a compiler-like function prologue.
    from ..arch.mips_gaps import extent
    flow = extent(image,tail.rom,end,tail.vram,order,cpu=console.cpu_variant)
    return (flow['direct_flow_closed'] and not flow['step_limit'] and flow['extent_bytes'] == tail.size
            and flow['decoded_instructions']*4 == tail.size)


def shared_fallthrough_frame(head, tail, image, console, order, segments, entered, data):
    """A straight initializer or floating-point setup falls into a closed frame."""
    import rabbitizer

    from ..arch.mips import _mips_uses, rabbitizer_category
    from ..arch.mips_assets import read
    from ..arch.mips_gaps import extent

    if (head.piece or tail.piece or not 8 <= head.size <= 128 or head.rom+head.size != tail.rom
            or head.vram+head.size != tail.vram or head.entry_aliases or tail.entry_aliases
            or any(head.vram < address < head.vram+head.size or tail.vram < address < tail.vram+tail.size
                   for address in entered)
            or sum(segment.contains(head.vram, head.size+tail.size) for segment in segments) != 1):
        return False
    end = tail.rom+tail.size
    if (end > len(image) or not is_frame(tail.lines[0].word)
            or any(d.rom is not None and d.rom < end and head.rom < d.rom+d.size for d in data)
            or image[head.rom:end] != b''.join(line.word.to_bytes(4, order) for fn in (head, tail) for line in fn.lines)
            or not console.boundary_reason(image[head.rom:tail.rom])):
        return False
    opcodes = []
    for line in head.lines:
        ins = rabbitizer.Instruction(line.word, line.vram, rabbitizer_category(console.cpu_variant))
        registers = _mips_uses(line.word, console.cpu_variant)
        if (not ins.isValid() or ins.hasDelaySlot() or registers is None
                or {29, 31} & (registers[0] | registers[1])
                or ins.getOpcodeName() in ('eret', 'break', 'syscall', 'teq', 'tne', 'tge', 'tgeu', 'tlt', 'tltu')):
            return False
        opcodes.append(ins.getOpcodeName())
    facts = read(head.vram, image[head.rom:tail.rom], big_endian=console.big_endian, cpu=console.cpu_variant)
    stores = {event['place']['value'] for event in facts['events']
              if event.get('kind') == 'store' and (event.get('place') or {}).get('kind') == 'constant'
              and 0x80000000 <= event['place']['value'] < 0x80800000}
    floating = (36 <= head.size <= 64 and {'mtc1', 'ldc1', 'mul.s', 'cvt.d.s', 'mul.d'} <= set(opcodes)
                and all(name in ('lui', 'ori', 'nop', 'mtc1', 'ldc1', 'mul.s', 'cvt.d.s', 'mul.d')
                        for name in opcodes)
                and all(((line.word >> 11) & 31) < 20 if name == 'mtc1' else
                        ((line.word >> 16) & 31) < 20 if name == 'ldc1' else
                        ((line.word >> 6) & 31) < 20 if name in ('mul.s', 'cvt.d.s', 'mul.d') else True
                        for line, name in zip(head.lines, opcodes)))
    if len(stores) < 2 and not floating:return False
    if called_extent(image, tail.rom, end, tail.vram, big_endian=console.big_endian,
                     cpu=console.cpu_variant, asm_check=console.asm_reason) != tail.size:
        return False
    if floating and called_extent(image, head.rom, end, head.vram, big_endian=console.big_endian,
                                  cpu=console.cpu_variant, asm_check=console.asm_reason,
                                  max_lead=16) != head.size+tail.size:
        return False
    flow = extent(image, head.rom, end, head.vram, order, cpu=console.cpu_variant)
    return flow['direct_flow_closed'] and flow['extent_bytes'] == head.size+tail.size


def saved_stack_shared_tail(head, tail, image, order, segments, entered, data):
    """A saved stack frame falls into a separately entered, matching restore sequence."""
    gap = tail.rom-head.rom-head.size
    if (gap not in (0, 4) or tail.vram-head.vram-head.size != gap or head.piece or tail.piece
            or head.entry_aliases or tail.entry_aliases or head.size < 32 or tail.size < 32
            or tail.vram not in entered or any(tail.vram < a < tail.vram+tail.size for a in entered)
            or any(head.vram+head.size <= a < tail.vram for a in entered)
            or image[head.rom+head.size:tail.rom] != bytes(gap)
            or sum(s.contains(head.vram, head.size+gap+tail.size) for s in segments) != 1
            or any(d.rom is not None and d.rom < tail.rom+tail.size and head.rom < d.rom+d.size for d in data)):
        return False
    before = [line.word for line in head.lines]
    after = [line.word for line in tail.lines]
    frame = (-before[0]) & 0xffff
    if (before[0] >> 16 != 0x27bd or not before[0] & 0x8000 or not 8 <= frame <= 0x1000
            or frame % 8 or after[-2:] != [JR_RA, 0x27bd0000 | frame]
            or JR_RA in before or not any(w >> 26 == 0 and w & 63 == 9 for w in before)
            or _has_delay_slot(before[-1]) or before[-1] == 0x42000018
            or before[-1] >> 26 == 0 and before[-1] & 63 in (12, 13)
            or any(_has_delay_slot(w) for w in after[:-2])
            or before[-2] >> 26 == 2 or before[-2] >> 26 == 0 and before[-2] & 63 == 8):
        return False
    # The same saved register and stack offset must be restored, including
    # floating registers. This also distinguishes ordinary stack adjustment.
    def stack_words(words, op):
        return {((w >> 16) & 31, w & 0xffff) for w in words if w >> 26 == op and (w >> 21) & 31 == 29}
    saved = stack_words(before, 43)
    if (not any(reg == 31 for reg, _ in saved)
            or len(saved) < 6 or saved != stack_words(after, 35)
            or any(offset % 4 or offset+4 > frame for _, offset in saved)
            or stack_words(before, 61) != stack_words(after, 53)
            or any(offset % 8 or offset+8 > frame for _, offset in stack_words(before, 61))):
        return False
    # A LUI/store saves SP to a global; the tail reads that same global and
    # installs it as SP before restoring the registers.
    slots = set()
    for a,b in zip(before,before[1:]):
        reg = (a >> 16) & 31
        if a >> 26 == 15 and reg and b >> 26 == 43 and (b >> 21) & 31 == reg and (b >> 16) & 31 == 29:
            slots.add(((a & 0xffff) << 16) + ((b & 0xffff) - (0x10000 if b & 0x8000 else 0)))
    if not slots or len(after) < 6:
        return False
    a,b,c,d = after[:4]
    reg = (a >> 16) & 31
    address = ((a & 0xffff) << 16) + ((b & 0xffff) - (0x10000 if b & 0x8000 else 0))
    return (a >> 26 == 15 and reg and b >> 26 == 35 and (b >> 21) & 31 == reg
            and (b >> 16) & 31 == reg and c == 0 and d == ((reg << 21) | (29 << 11) | 0x21)
            and address in slots)


def shared_entry_leaf(head, tail, image, console, order, segments, entered):
    """Close the first entry while retaining a verified alias at the assembly tail."""
    if (tail.size != 16 or head.size < 16 or head.rom+head.size != tail.rom
            or head.vram+head.size != tail.vram or head.entry_aliases or tail.entry_aliases
            or any(tail.vram < address < tail.vram+tail.size for address in entered)):
        return False
    if sum(s.contains(head.vram,head.size+tail.size) for s in segments) != 1:
        return False
    end = tail.rom+tail.size
    if not console.boundary_reason(image[head.rom:tail.rom]):
        return False
    if assembly_extent(image,tail.rom,end,tail.vram,console,order) != tail.size:
        return False
    size = leaf_extent(image,head.rom,end,head.vram,big_endian=console.big_endian,
                       cpu=console.cpu_variant,asm_check=console.asm_reason)
    return size == head.size+tail.size


def call_targets_delay_slot(word, address, image, order, segments):
    if word >> 26 != 3:
        return False
    target = ((address+4) & 0xf0000000) | ((word & 0x3ffffff) << 2)
    offsets = [target-4-s.vram+s.rom_start for s in segments if s.contains(target-4, 8)]
    if len(offsets) != 1 or offsets[0]+8 > len(image):
        return False
    import rabbitizer
    return rabbitizer.Instruction(int.from_bytes(image[offsets[0]:offsets[0]+4], order)).hasDelaySlot()


def call_targets_stack_restore(word, address, image, order, segments):
    """An apparent call enters a return sequence that requires an existing frame."""
    if word >> 26 != 3:
        return False
    target = ((address+4) & 0xf0000000) | ((word & 0x3ffffff) << 2)
    owners = [s for s in segments if s.contains(target, 12)]
    if len(owners) != 1:
        return False
    segment = owners[0]
    start = target-segment.vram+segment.rom_start
    end = min(start+40, segment.rom_end, len(image))
    for at in range(start, end-7, 4):
        value = int.from_bytes(image[at:at+4], order)
        if value == JR_RA and at > start:
            pop = int.from_bytes(image[at+4:at+8], order)
            return pop >> 16 == 0x27bd and 8 <= (pop & 0xffff) <= 0x1000 and not pop%8
        if value >> 21 != 0x47d or (value >> 16) & 31 not in (*range(16,24), 30, 31):
            return False
    return False


def split_address_tables_after_return(functions, data, image, order, console, owner, segments, entered):
    """Separate a size-prefixed address record folded between two closed bodies."""
    result = []
    removed = set()
    for fn in functions:
        if owner(fn)[0] < 0:
            result.append(fn)
            continue
        for index in range(4, len(fn.lines)-10):
            call = fn.lines[index].word
            if call>>26 != 3:
                continue
            delay, ret, slot, size = (line.word for line in fn.lines[index+1:index+5])
            if (delay or ret != JR_RA or slot or not 36 <= size <= 256 or size%4
                    or fn.lines[index-2].word != JR_RA):
                continue
            start = fn.rom+index*4
            end = start+size
            entry = fn.vram+index*4
            following = entry+size
            stop = fn.rom+fn.size
            if (end >= stop or following%16
                    or not call_targets_delay_slot(call, entry, image, order, segments)
                    or any(address in entered for address in range(entry, following, 4))
                    or any(symbol.rom is not None and symbol.rom < end and start < symbol.rom+symbol.size
                           for symbol in data)):
                continue
            fmt = '>I' if order=='big' else '<I'
            if any(address & 0xe0000003 != 0x80000000 for address, in struct.iter_unpack(fmt,image[start+20:end])):
                continue
            pointers = b'|'.join(re.escape(address.to_bytes(4,order)) for address in range(entry,following,4))
            if any(not hit.start()%4 for hit in re.finditer(pointers,image)):
                continue
            options = dict(big_endian=console.big_endian, cpu=console.cpu_variant, asm_check=console.asm_reason)
            if (assembly_extent(image,fn.rom,start,fn.vram,console,order) != start-fn.rom
                    or leaf_extent(image,end,stop,following,**options) != stop-end):
                continue
            removed.update(range(start,end,4))
            result.append(replace(fn, lines=fn.lines[:index], labels={label for label in fn.labels if label < entry}))
            result.append(replace(fn, name=_scoped_name(fn, following), vram=following, rom=end,
                                  lines=fn.lines[(end-fn.rom)//4:],
                                  labels={label for label in fn.labels if label >= following}))
            break
        else:
            result.append(fn)
    return result, removed


def _scoped_name(fn, vram):
    """Preserve any overlay/segment suffix (e.g. _program_80200000_43) when splitting a function."""
    prefix = f'func_{fn.vram:08X}'
    suffix = fn.name[len(prefix):] if fn.name.startswith(prefix) else ''
    return f'func_{vram:08X}{suffix}'


def split_aligned_frames(functions, data, image, order, console, owner, segments, entered):
    """Separate short alignment folded into a validated following frame."""
    result = []
    for fn in functions:
        segment_index = owner(fn)[0]
        if segment_index < 0 or fn.rom-8 < segments[segment_index].rom_start or fn.size < 24 or fn.vram in entered:
            result.append(fn)
            continue
        size = -fn.vram % 16
        start = fn.rom+size
        if (size not in (4, 8, 12) or not is_frame(fn.lines[size//4].word)
                or size == 4 and not (call_targets_delay_slot(fn.lines[0].word,fn.vram,image,order,segments)
                                      or call_targets_stack_restore(fn.lines[0].word,fn.vram,image,order,segments))
                or not any(image[at:at+4] == JR_RA.to_bytes(4,order) and not any(image[at+8:fn.rom])
                           for at in range(max(segments[segment_index].rom_start, start-20), fn.rom-7, 4))
                or any(address in entered for address in range(fn.vram, fn.vram+size, 4))
                or any(d.rom is not None and d.rom < start and fn.rom < d.rom+d.size for d in data)
                or not any(line.word >> 26 == 3 for line in fn.lines[:size//4])
                or called_extent(image, start, fn.rom+fn.size, fn.vram+size,
                                 big_endian=console.big_endian, cpu=console.cpu_variant,
                                 asm_check=console.asm_reason) != fn.size-size):
            result.append(fn)
            continue
        split = fn.vram+size
        head, tail = fn.lines[:size//4], fn.lines[size//4:]
        result.append(replace(fn, lines=head, labels={label for label in fn.labels if label < split}))
        result.append(replace(fn, name=_scoped_name(fn, split), vram=split, rom=start, lines=tail,
                              labels={label for label in fn.labels if label >= split}))
    return result


def split_alignment_after_leaf(functions, data, image, order, console, owner, segments, entered):
    """Expose filler included in the previous record before a validated aligned leaf."""
    starts = {(fn.rom, fn.vram):fn for fn in functions}
    result = []
    for fn in functions:
        end = fn.rom+fn.size
        address = fn.vram+fn.size
        # A word that decodes as JAL can borrow the leaf's first instruction
        # as its delay slot, resulting in a one-word overlap.
        overlap = address%16 == 4
        if overlap:
            end -= 4
            address -= 4
        following = starts.get((end,address))
        split = (end-fn.rom)//4
        if (address%16 or split<5 or following is None or owner(fn)[0]<0 or owner(fn)!=owner(following)
                or fn.lines[split-4].word != JR_RA
                or not call_targets_stack_restore(fn.lines[split-1].word,address-4,image,order,segments)
                or any(value in entered for value in (address-8,address-4))
                or any(symbol.rom is not None and symbol.rom < end and end-8 < symbol.rom+symbol.size for symbol in data)
                or leaf_extent(image,end,end+following.size,address,big_endian=console.big_endian,
                               cpu=console.cpu_variant,asm_check=console.asm_reason)!=following.size):
            result.append(fn)
            continue
        result.append(replace(fn,lines=fn.lines[:split-2],labels={label for label in fn.labels if label<address-8}))
        result.append(replace(fn,name=_scoped_name(fn, address-8),vram=address-8,rom=end-8,lines=fn.lines[split-2:],labels=set()))
    return result


def _return_delay_alignment(end, following, mapping, lines, references, named, data):
    """A branch from unentered alignment can imitate an entry into a stack pop."""
    if (following is None or not 8 <= following-end <= 28 or (following+mapping)%32
            or end-8 not in lines or lines[end-8].word != JR_RA
            or lines[end-4].word >> 16 != 0x27bd or not 0 < lines[end-4].word & 0xffff < 0x8000
            or any(symbol.rom is not None and symbol.rom < following and end < symbol.rom+symbol.size
                   for symbol in data)):
        return None
    branch = None
    for offset in range(end, following, 4):
        if (offset+mapping in named or any(not end <= source < following
                                          for source, _ in references.get(offset+mapping, ()))):
            return None
        word = lines[offset].word
        if word & 0xfc1fffff == 8:
            return None
        if word>>26 not in (4, 5, 6, 7, 20, 21, 22, 23):
            continue
        delta = (word & 0xffff) - 0x10000
        if branch is not None or not word & 0x8000 or offset+4+4*delta != end-4 or offset+8 > following:
            return None
        if lines[offset+4].word:
            return None
        branch = offset
    return branch


def multiword_alignment(functions, image, order, owner, named, references, direct_calls, data, segments, console):
    """Find short unreachable tails before aligned code entries."""
    gaps = set()
    entries = {(fn.rom, fn.vram): fn for fn in functions}
    local_calls = {}
    for fn in functions:
        for line in fn.lines:
            if line.word >> 26 == 3 and not line.mnemonic.startswith('.'):
                target = ((line.vram + 4) & 0xf0000000) | ((line.word & 0x3ffffff) << 2)
                local_calls.setdefault((fn.vram - fn.rom, target), set()).add(line.rom)
    for following in functions:
        if following.vram % 16 or owner(following)[0] < 0:
            continue
        segment = segments[owner(following)[0]]
        sizes = (4, 8, 12)
        # Some objects align directly called entries to 32 bytes. Their
        # unreachable suffix can look like a standalone loop to the splitter.
        if following.vram % 32 == 0 and following.vram in direct_calls:
            sizes += (16, 20, 24, 28)
            # A reserved zero-filled area can follow a few leftover alignment
            # words. The same return and incoming-reference checks still apply.
            zero_start = following.rom
            floor = max(segment.rom_start, zero_start-128)
            while zero_start > floor and image[zero_start-4:zero_start] == bytes(4):
                zero_start -= 4
            zero_bytes = following.rom-zero_start
            if zero_bytes >= 64:
                sizes += tuple(range(zero_bytes, zero_bytes+29, 4))
        for size in sizes:
            start = following.rom - size
            address = following.vram - size
            # A loader can split one linear image into consecutive code
            # segments, placing the previous return in the preceding one.
            preceding = (start-8 >= segment.rom_start or any(
                other.rom_start <= start-8 and start <= other.rom_end
                and other.vram-other.rom_start == segment.vram-segment.rom_start
                and other.exclusive_ram_id == segment.exclusive_ram_id for other in segments))
            if not preceding or int.from_bytes(image[start-8:start-4], order) != JR_RA:
                continue
            if size == 4:
                # An apparent backward branch in one filler word can falsely
                # make the preceding routine look as if it has a second entry.
                word = int.from_bytes(image[start:start+4], order)
                backward_branch = (following.vram in direct_calls and word>>26 in (4,5,6,7,20,21,22,23)
                                   and word & 0x8000)
                discarded_call = (is_frame(following.lines[0].word)
                                  and (call_targets_delay_slot(word,address,image,order,segments)
                                       or call_targets_stack_restore(word,address,image,order,segments)))
                if not (backward_branch or discarded_call):
                    continue
            # Filler may decode as a branch into its own gap. Only incoming
            # references from outside the gap establish a possible entry.
            if any(dest in named or any(not start <= source < following.rom
                                        and not _sibling_scoped_reference(source, dest, segment, segments, image, order)
                                        for source, _ in references.get(dest, ()))
                   for dest in range(address, following.vram, 4)):
                continue
            if any(d.rom is not None and d.rom < following.rom and start < d.rom+d.size for d in data):
                continue
            fragments = [entries[(start+offset, address+offset)] for offset in range(0, size, 4)
                         if (start+offset, address+offset) in entries]
            if not fragments:
                continue
            if following.vram not in direct_calls and not is_frame(following.lines[0].word):
                options = dict(big_endian=console.big_endian, cpu=console.cpu_variant, asm_check=console.asm_reason)
                args = (image, following.rom, following.rom + following.size, following.vram)
                # Calls in this mapping corroborate a longer scheduled prologue,
                # even when the same virtual address also belongs to another bank.
                called_options = dict(options)
                if len(local_calls.get((following.vram - following.rom, following.vram), ())) >= 2:
                    called_options['max_lead'] = 16
                if (called_extent(*args, **called_options) != following.size
                        and leaf_extent(*args, **options) != following.size):
                    continue
            if any(owner(fn) != owner(following) or fn.rom+fn.size > following.rom+4
                   or any(line.word & 0xfc1fffff == 8 for line in fn.lines)
                   for fn in fragments):
                continue
            gaps.update((fn.rom, fn.vram) for fn in fragments)
    for tail in functions:
        index, _ = owner(tail)
        if index < 0 or tail.size not in (4, 8, 12):
            continue
        segment = segments[index]
        end = tail.rom + tail.size
        if (end != segment.rom_end or (tail.vram + tail.size) % 16 or end + 64 > len(image)
                or any(image[end:end+64]) or any(s.rom_start < end+64 and end < s.rom_end for s in segments)):
            continue
        if tail.rom - 8 < segment.rom_start or int.from_bytes(image[tail.rom-8:tail.rom-4], order) != JR_RA:
            continue
        if any(address in named or any(not tail.rom <= source < end
                                      for source, _ in references.get(address, ()))
               for address in range(tail.vram, tail.vram + tail.size, 4)):
            continue
        if any(symbol.rom is not None and symbol.rom < end and tail.rom < symbol.rom + symbol.size
               for symbol in data):
            continue
        if any(line.word & 0xfc1fffff == 8 for line in tail.lines):
            continue
        # A prolonged zero run outside the code mapping corroborates the
        # alignment. Keep the unentered suffix in the original rebuild bytes.
        gaps.add((tail.rom, tail.vram))
    return gaps


def assembly_extent(image, start, end, vram, console, order, *, allow_cache=False):
    """A closed assembly body can span generated fragments even without a C-compatible frame."""
    from ..arch.mips_gaps import extent

    end = min(end,start+4096)
    flow = extent(image,start,end,vram,order,console.cpu_variant)
    size = flow['extent_bytes']
    if (not flow['direct_flow_closed'] or flow['step_limit'] or size<16
            or flow['decoded_instructions']*4!=size or image[start+size-8:start+size-4]!=JR_RA.to_bytes(4,order)):
        return None
    body = image[start:start+size]
    # ERET resumes the saved exception context; the following bytes can be
    # a separate cleanup entry even when a simple direct-flow walk continues.
    words = [word for word, in struct.iter_unpack('>I' if order=='big' else '<I',body)]
    if 0x42000018 in words:
        return None
    # The SDK cache routines have multiple closed exits and use the cache
    # instruction even where the console's whole-function classification is unset.
    cache = allow_cache and any(word>>26==47 for word in words)
    return size if cache or console.asm_reason(body) else None


def recover_segment_switch_data(functions, data, image, order, tables, protected, references, log, *, segments=()):
    """Recover a segment prefix whose data precedes a proven switch table."""
    from ..arch.mips_indirect import jump_table
    from .split import DataSymbol

    starts = {(mapping['rom_start'], mapping['vram']) for mapping in tables}
    entries = sorted(protected)
    removed = set()
    for fn in functions:
        if ((fn.rom, fn.vram) not in starts or not 20<=fn.size<=1088
                or any(d.rom is not None and d.rom<fn.rom+fn.size and fn.rom<d.rom+d.size for d in data)):
            continue
        index = bisect_right(entries,fn.vram-1)
        if index<len(entries) and entries[index]<fn.vram+fn.size:
            continue
        raw = image[fn.rom:fn.rom+fn.size]
        string_prefix = bool(re.match(rb'[ -~]{4,60}\x00', raw))
        constant_prefix = raw[:16] == (0x30000000).to_bytes(4, order) + bytes(12)
        if not (string_prefix or constant_prefix):
            continue
        # A consumer can name an interior table as `prefix + offset`; the
        # reference belongs to that address, not to the prefix's first byte.
        offsets = {offset for address, sources in references.items()
                   if fn.vram <= address < fn.vram+fn.size for offset, _ in sources}
        for consumer in functions:
            if not constant_prefix and not any(consumer.rom<=offset<consumer.rom+consumer.size for offset in offsets):
                continue
            owners = [segment for segment in segments
                      if segment.rom_start <= consumer.rom < consumer.rom+consumer.size <= segment.rom_end
                      and segment.vram-segment.rom_start == consumer.vram-consumer.rom]
            consumer_tables = _tables_for_bank(tables, segments, owners[0]) if len(owners) == 1 else tables
            for line in consumer.lines:
                if line.word==JR_RA or line.word&0xfc1fffff!=8:
                    continue
                table = jump_table(image,consumer.rom,consumer.rom+consumer.size,consumer.vram,
                                   line.rom,order,consumer_tables,allow_saved_base=True)
                if not table or table['state']!='validated':
                    continue
                start = table['rom_offset']-fn.rom
                prefix_ok = (string_prefix and re.fullmatch(rb'[ -~]{4,60}\x00+', raw[:start])
                             or constant_prefix and start == 16)
                if not (0<start<fn.size and start+table['entry_count']*4==fn.size and prefix_ok):
                    continue
                data.append(DataSymbol(fn.name,fn.vram,fn.rom,start,'data',boundary_proven=True))
                data.append(DataSymbol(f"jtbl_{table['table_address']:08X}",table['table_address'],
                                       table['rom_offset'],fn.size-start,'jtbl',boundary_proven=True))
                removed.add(id(fn))
                break
            if id(fn) in removed:
                break
    if removed:
        log(f'Recovered {len(removed)} segment prefixes containing validated switch tables.')
        return [fn for fn in functions if id(fn) not in removed]
    return functions


def closes_with_back_edge(fn, end, mapping):
    if fn.rom+fn.size != end or fn.vram-fn.rom != mapping or fn.size < 12:
        return False
    branch = fn.lines[-2]
    # An unconditional local branch and its delay slot cannot fall into alignment.
    if branch.word>>16 != 0x1000:
        return False
    delta = branch.word & 0xffff
    target = branch.vram+4+(delta-0x10000 if delta&0x8000 else delta)*4
    return fn.vram <= target < branch.vram


def terminated_mapped_addresses(fn, image, order, segments, owner):
    """Recognize a padded, ordered table of addresses into one other code bank."""
    import rabbitizer

    if not 16 <= fn.size <= 128 or fn.size % 4 or fn.rom+fn.size+8 > len(image):
        return False
    words = [line.word for line in fn.lines]
    if (len(words)*4 != fn.size or words != sorted(words) or len(set(words)) < 3
            or any(word % 4 or not 0x80000400 <= word < 0x80800000 for word in words)
            or image[fn.rom:fn.rom+fn.size] != b''.join(word.to_bytes(4, order) for word in words)
            or any(image[fn.rom+fn.size:fn.rom+fn.size+8])):
        return False
    returned = any(image[at:at+4] == JR_RA.to_bytes(4, order)
                   and (slot := rabbitizer.Instruction(int.from_bytes(image[at+4:at+8], order))).isValid()
                   and not slot.hasDelaySlot() and not any(image[at+8:fn.rom])
                   for at in range(max(owner.rom_start, fn.rom-64), fn.rom-7, 4))
    if not returned:
        return False
    targets = [[segment for segment in segments if segment is not owner and segment.contains(word, 4)]
               for word in words]
    if any(len(matches) != 1 for matches in targets) or len({id(matches[0]) for matches in targets}) != 1:
        return False
    segment = targets[0][0]
    return sum(bool(any(image[segment.rom_start+word-segment.vram:segment.rom_start+word-segment.vram+4]))
               for word in set(words)) >= 3


def raw_return_before(fn, segment, segments, image, order):
    import rabbitizer

    if (segment.rom_start>fn.rom-8 or image[fn.rom-8:fn.rom-4]!=JR_RA.to_bytes(4,order)
            or any(s is not segment and s.contains(fn.vram-8,12) for s in segments)):
        return False
    slot = rabbitizer.Instruction(int.from_bytes(image[fn.rom-4:fn.rom],order))
    return slot.isValid() and not slot.hasDelaySlot()


def buffer_write_evidence(functions, image, console, *, check):
    """Prove referenced address producers reach a direct straight-line buffer writer."""
    from functools import lru_cache

    import rabbitizer

    from ..arch.mips import rabbitizer_category
    from ..arch.mips_assets import read

    order='big' if console.big_endian else 'little'
    targets=defaultdict(list)
    bodies={}
    for fn in functions:
        targets[fn.vram].append(fn)
        bodies[fn.rom]=fn

    @lru_cache(maxsize=64)
    def trace(rom):
        fn=bodies[rom]
        return read(fn.vram,image[rom:rom+fn.size],big_endian=console.big_endian,
                    cpu=console.cpu_variant,check=check)

    @lru_cache(maxsize=128)
    def writers(address):
        candidates=targets.get(address,())
        if len(candidates)!=1:
            return set()
        fn=candidates[0]
        if (not 8<=fn.size<=64 or fn.lines[-2].word!=JR_RA
                or image[fn.rom:fn.rom+fn.size]!=b''.join(line.word.to_bytes(4,order) for line in fn.lines)):
            return set()
        category=rabbitizer_category(console.cpu_variant)
        if any((not ins.isValid() or ins.hasDelaySlot()) for ins in
               (rabbitizer.Instruction(line.word,0,category) for line in (*fn.lines[:-2],fn.lines[-1]))):
            return set()
        return {event['place']['value'] for event in trace(fn.rom)['events']
                if event['kind']=='store' and event['place'] and event['place']['kind']=='argument'}

    def verified(fn, references, referrers):
        offsets={offset for offset,_ in references.get(fn.vram,())}
        if not offsets or not offsets<=referrers.keys():
            return False
        covered=set()
        for rom in {referrers[offset].rom for offset in offsets}:
            caller=bodies[rom]
            delta=caller.vram-rom
            for event in trace(rom)['events']:
                if (event['kind']!='call'
                        or int.from_bytes(image[event['instruction']-delta:event['instruction']-delta+4],
                                          order)>>26!=3):
                    continue
                for i in writers(event['target']):
                    arg=event['args'][i]
                    if arg and arg['kind']=='constant' and arg['value']==fn.vram:
                        covered.update(at-delta for at in arg['evidence'])
        return offsets<=covered

    return verified


def address_word_references(fn, references, lines):
    """Every symbolic use must be a matching LUI or a typed memory access."""
    has_high = has_access = False
    pattern = re.compile(r'%((?:hi|lo))\(' + re.escape(fn.name) + r'(?: \+ (0x[0-9a-fA-F]+))?\)')
    for offset,_ in references.get(fn.vram,()):
        line = lines.get(offset)
        symbol = line and pattern.search(line.operands)
        if not symbol:
            return False
        part, addend = symbol.groups()
        shift = int(addend, 16) if addend else 0
        # A zero base can label an array of globals. Keep the proof tied to
        # an exact access to the base even when other references use a member.
        if shift and (fn.lines[0].word or shift >= 64):
            return False
        address = fn.vram + shift
        opcode = line.word>>26
        immediate = line.word&0xffff
        if part=='hi' and opcode==15 and immediate==((address+0x8000)>>16)&0xffff:
            has_high |= not shift
        elif part=='lo' and opcode in (32,33,35,36,37,40,41,43,49,57) and immediate==address&0xffff:
            has_access |= not shift
        else:
            return False
    return has_high and has_access


def default_color_word(fn, previous, following, image, order, references, direct_calls):
    """A default RGBA word stored in a record before the next callable body."""
    if (fn.size!=4 or fn.lines[0].word!=0xff or (fn.vram+4)%16
            or previous.lines[-2].word!=JR_RA or following is None
            or following.vram not in direct_calls or following.rom!=fn.rom+4
            or following.vram!=fn.vram+4):
        return False
    uses = {at for at,_ in references.get(fn.vram, ())}
    if len(uses)!=2:
        return False
    start, low = sorted(uses)
    if low!=start+4 or start+28>len(image):
        return False
    hi, lo, first, second, third, fourth, assignment = struct.unpack_from(
        '>7I' if order=='big' else '<7I',image,start)
    if hi>>21!=0x1e0:
        return False
    value = hi>>16&31
    base = first>>21&31
    upper = ((fn.vram+0x8000)>>16)&0xffff
    return (value!=0 and base!=0 and hi&0xffff==upper
            and lo==(0x24000000|value<<21|value<<16|fn.vram&0xffff)
            and (first,second,third,fourth,assignment)
            == tuple(op|base<<21 for op in (0xa400000c,0xac000008,0xa4000014,0xa4000016,
                                            0xac000004|value<<16)))


def terminal_display_modes(fn, previous, image, order, segments):
    """An all-ones marker and a zero before a table of display modes."""
    end = fn.rom+8
    if (fn.size!=4 or fn.lines[0].word!=0xffffffff or (fn.vram+8)%16
            or previous is None or previous.size<8 or previous.lines[-2].word!=JR_RA
            or previous.rom+previous.size!=fn.rom or previous.vram+previous.size!=fn.vram
            or not 8<=fn.rom<end+48<=len(image) or any(image[fn.rom+4:end])):
        return False
    owners = [s for s in segments if s.rom_start<=fn.rom-8 and s.rom_end==end
              and s.vram-s.rom_start==fn.vram-fn.rom]
    if len(owners)!=1 or any(s.rom_start<end+48 and end<s.rom_end for s in segments):
        return False
    rows = tuple(struct.iter_unpack('>4H' if order=='big' else '<4H',image[end:end+48]))
    return (len({height for _,height,_,_ in rows})>=3
            and all(width==640 and height in (240,480,720) and field==511 and not reserved
                    for width,height,field,reserved in rows))


def leading_repeated_double(fn, following, image, order, segments, calls):
    """Recognize the last half of a repeated double where a split starts early."""
    start = fn.rom
    if (fn.size not in (4, 8) or start < 12 or start%8 != 4 or following is None
            or following.rom != start+(4 if fn.size == 4 else 12)
            or following.vram != fn.vram+(4 if fn.size == 4 else 12)
            or following.vram%16
            or not is_frame(following.lines[0].word)
            or fn.lines[0].word>>26 not in (4,5,6,7,20,21,22,23)
            or fn.size == 8 and any(image[start+4:start+12])):
        return False
    if not any(s.rom_start == start and s.vram == fn.vram
               and following.rom+following.size <= s.rom_end for s in segments):
        return False
    if following.vram not in calls:
        # The caller can live in a boot assembly segment, which is not part
        # of the function inventory used to build the direct-call set.
        opcode = (0x0c000000 | ((following.vram >> 2) & 0x3ffffff)).to_bytes(4, order)
        if not any(image[at:at+4] == opcode and
                   ((s.vram+at-s.rom_start+4)&0xf0000000) == (following.vram&0xf0000000)
                   for s in segments for at in range(s.rom_start, min(s.rom_end, len(image))-3, 4)):
            return False
        from ..arch.mips_code_recovery import called_extent
        if called_extent(image, following.rom, following.rom+following.size, following.vram,
                         big_endian=order == 'big') != following.size:
            return False
    pair = image[start-4:start+4]
    if image[start-12:start-4] != pair:
        return False
    value, = struct.unpack('>d' if order == 'big' else '<d', pair)
    return 0.0001 <= abs(value) <= 1_000_000




def string_address_references(fn, references, lines, bodies):
    """Allow address materialization of a short string, but never an indirect jump through its register."""
    uses = {offset for offset,_ in references.get(fn.vram, ())}
    while uses:
        start = min(uses)
        first, second = lines.get(start), lines.get(start+4)
        if first is None or second is None or start+4 not in uses:
            return False
        reg = (first.word>>16)&31
        if (not reg or first.word>>26 != 15 or first.word&0xffff != ((fn.vram+0x8000)>>16)&0xffff
                or second.word != (0x24000000 | reg<<21 | reg<<16 | fn.vram&0xffff)):
            return False
        body = bodies.get(start)
        if body is None or any(line.word>>26 == 0 and (line.word&63) in (8,9)
                               and (line.word>>21)&31 == reg for line in body.lines):
            return False
        uses.difference_update((start,start+4))
    return True

def _stale_next_frame(fn):
    """Accept a frame scheduled after a global load as well as at entry."""
    if is_frame(fn.lines[0].word):
        return True
    if len(fn.lines) < 3 or not is_frame(fn.lines[2].word):
        return False
    first, second = (line.word for line in fn.lines[:2])
    reg = (first >> 16) & 31
    # This straight-line prelude cannot enter the copied fragment or depend on
    # its registers. The function's own frame follows the global load.
    return (first >> 26 == 15 and reg not in (0, 29, 31)
            and second >> 26 == 35 and (second >> 21) & 31 == reg and (second >> 16) & 31 == reg)


def stale_code_copies(functions, image, order, console, segments, owner, explicit, references, calls, data):
    """Find unentered stale copies of another called function between a return and the next frame."""
    ordered = sorted(functions, key=lambda fn: (owner(fn), fn.rom))
    stale = set()
    closed = {}
    named = _code_table_entries(functions, image, order, segments)
    explicit_sorted = sorted(explicit)
    data_index = _DataIntervalIndex(data)
    for index in range(1, len(ordered)-1):
        before, fn, after = ordered[index-1:index+2]
        if (not 32 <= fn.size <= 64 or fn.size % 4 or owner(fn)[0] < 0
                or owner(before) != owner(fn) or owner(after) != owner(fn)
                or before.rom + before.size != fn.rom or before.vram + before.size != fn.vram
                or before.size < 8 or before.lines[-2].word != JR_RA
                or fn.rom + fn.size != after.rom or fn.vram + fn.size != after.vram
                or after.vram not in calls or not _stale_next_frame(after)
                or not any(not fn.rom <= src < fn.rom+fn.size
                           and int.from_bytes(image[src:src+4], order) >> 26 == 3
                           for src, _ in references.get(after.vram, ()))
                or _has_address_in_range(explicit_sorted, fn.vram, fn.vram+fn.size)
                or data_index.overlaps(fn.rom, fn.rom+fn.size)
                or image[fn.rom:fn.rom+fn.size] != b''.join(line.word.to_bytes(4, order) for line in fn.lines)):
            continue
        if any(any(not fn.rom <= source < fn.rom+fn.size for source, _ in references.get(address, ()))
               for address in range(fn.vram, fn.vram+fn.size, 4)):
            continue
        if any(_has_aligned_word(image, address.to_bytes(4, order))
               for address in range(fn.vram, fn.vram+fn.size, 4)):
            continue
        index_owner = owner(fn)[0]
        segment = segments[index_owner]
        if sum(s.contains(fn.vram, fn.size) for s in segments) != 1:
            continue
        # A complete second function can legitimately have identical code,
        # including when its only caller is indirect. The stale-copy proof is
        # for an unentered fragment of a different function, not a whole body.
        length = called_extent(image, fn.rom, fn.rom+fn.size, fn.vram,
                               big_endian=console.big_endian, cpu=console.cpu_variant,
                               asm_check=console.asm_reason)
        if length == fn.size:
            continue
        if not is_frame(after.lines[0].word):
            # A delayed frame is useful evidence only when the called entry's
            # entire extent closes independently of the fragment before it.
            length = called_extent(image, after.rom, min(segment.rom_end, after.rom+0x4000),
                                   after.vram, big_endian=console.big_endian,
                                   cpu=console.cpu_variant, asm_check=console.asm_reason)
            if length != after.size:
                continue
        for other in ordered:
            if (other is fn or owner(other) != owner(fn) or abs(other.rom-fn.rom) > 0x800
                    or other.vram not in named and (other.vram not in calls
                        or not any(not fn.rom <= src < fn.rom+fn.size
                                   and int.from_bytes(image[src:src+4], order) >> 26 == 3
                                   for src, _ in references.get(other.vram, ())))):
                continue
            key = (other.rom, other.vram)
            if key not in closed:
                closed[key] = called_extent(image, other.rom, min(segment.rom_end, other.rom+0x4000),
                                            other.vram, big_endian=console.big_endian,
                                            cpu=console.cpu_variant, asm_check=console.asm_reason)
            length = closed[key]
            if not length or length < fn.size:
                continue
            for at in range(other.rom, other.rom+length-fn.size+1, 4):
                if _same_stale_instructions(image, fn.rom, at, fn.size, order):
                    stale.add((fn.rom, fn.vram))
                    break
            if (fn.rom, fn.vram) in stale:
                break
    return stale


def overlapping_stale_prefixes(functions, image, order, console, segments, owner, explicit, references, calls, data):
    """Leave a copied conditional tail as raw bytes when it borrowed a called entry's first word."""
    ordered = sorted(functions, key=lambda fn: fn.rom)
    called = [fn for fn in ordered if fn.vram in calls and owner(fn)[0] >= 0]
    stale = set()
    data_index = _DataIntervalIndex(data)
    for before, fn, after in zip(ordered, ordered[1:], ordered[2:]):
        if (fn.size != 24 or before.size < 8 or before.lines[-2].word != JR_RA
                or before.rom + before.size != fn.rom or fn.rom+20 != after.rom
                or before.vram-before.rom != fn.vram-fn.rom or fn.vram+20 != after.vram
                or owner(fn)[0] < 0 or owner(after) != owner(fn)
                or sum(s.contains(fn.vram, fn.size) for s in segments) != 1
                or after.vram not in calls or data_index.overlaps(fn.rom, after.rom)):
            continue
        first, _, jump, _, likely, borrowed = (line.word for line in fn.lines)
        # A branch over a tail jump reaches a branch-likely whose slot runs only
        # on the taken path. Splat may complete that slot with the next entry.
        if (first >> 26 not in (4, 5) or first & 0xffff != 3 or jump >> 26 != 2
                or likely >> 26 not in (20, 21, 22, 23) or likely & 0xffff != 1
                or borrowed != after.lines[0].word or not _has_delay_slot(likely)):
            continue
        if any(address in explicit or _has_aligned_word(image, address.to_bytes(4, order))
               or any(not fn.rom <= source < after.rom for source, _ in references.get(address, ()))
               for address in range(fn.vram, after.vram, 4)):
            continue
        if not any(0 <= source <= len(image)-4 and not fn.rom <= source < after.rom+after.size
                   and int.from_bytes(image[source:source+4], order) >> 26 == 3
                   for source, _ in references.get(after.vram, ())):
            continue
        prefix = b''.join(line.word.to_bytes(4, order) for line in fn.lines[:-1])
        if image[fn.rom:after.rom] != prefix:
            continue
        hits = _find_aligned_hits(image, prefix, limit=3)
        if len(hits) != 2 or fn.rom not in hits:
            continue
        original = next(hit for hit in hits if hit != fn.rom)
        if (image[original+20:original+24] == borrowed.to_bytes(4, order)
                or not any(body.rom < original and original+24 <= body.rom+body.size
                           and body.vram-body.rom == fn.vram-fn.rom for body in called)):
            continue
        if called_extent(image, after.rom, after.rom+after.size, after.vram,
                         big_endian=console.big_endian, cpu=console.cpu_variant,
                         asm_check=console.asm_reason) == after.size:
            stale.add((fn.rom, fn.vram))
    return stale


def distant_stale_fragments(functions, image, order, console, segments, owner, explicit, references, calls, data):
    """An unentered fragment exactly repeats an interior of another complete, called body."""
    ordered = sorted(functions, key=lambda fn: (owner(fn), fn.rom))
    stale = set()
    explicit_sorted = sorted(explicit)
    data_index = _DataIntervalIndex(data)
    called_bodies = [other for other in functions if other.vram in calls and owner(other)[0] >= 0]
    for index in range(1, len(ordered)-1):
        before, fn, after = ordered[index-1:index+2]
        gap = fn.rom-before.rom-before.size
        if (not 32 <= fn.size <= 64 or fn.size % 4 or not 0 <= gap <= 16 or gap % 4
                or owner(fn)[0] < 0 or owner(before) != owner(fn) or owner(after) != owner(fn)
                or before.vram+before.size+gap != fn.vram or before.size < 8 or before.lines[-2].word != JR_RA
                or any(image[before.rom+before.size:fn.rom]) or fn.rom+fn.size != after.rom
                or fn.vram+fn.size != after.vram or after.vram not in calls or not is_frame(after.lines[0].word)
                or not any(not fn.rom <= src < fn.rom+fn.size and int.from_bytes(image[src:src+4], order) >> 26 == 3
                           for src, _ in references.get(after.vram, ()))
                or sum(s.contains(fn.vram, fn.size) for s in segments) != 1
                or data_index.overlaps(fn.rom, fn.rom+fn.size)):
            continue
        lo = fn.vram-gap
        if (_has_address_in_range(explicit_sorted, lo, fn.vram+fn.size)
                or any(any(not fn.rom <= source < fn.rom+fn.size for source, _ in references.get(address, ()))
                       for address in range(lo, fn.vram+fn.size, 4))):
            continue
        source = image[fn.rom:fn.rom+fn.size]
        if source != b''.join(line.word.to_bytes(4, order) for line in fn.lines):
            continue
        hits = _find_aligned_hits(image, source, limit=3)
        if len(hits) != 2 or fn.rom not in hits:
            continue
        donor = hits[0] if hits[1] == fn.rom else hits[1]
        bodies = [other for other in called_bodies if other is not fn and other.rom < donor
                  and donor+fn.size <= other.rom+other.size]
        if len(bodies) != 1:
            continue
        body = bodies[0]
        body_segment = segments[owner(body)[0]]
        if (not any(not fn.rom <= src < fn.rom+fn.size and not body.rom <= src < body.rom+body.size
                    and int.from_bytes(image[src:src+4], order) >> 26 == 3 for src, _ in references.get(body.vram, ()))
                or sum(s.contains(body.vram, body.size) for s in segments) != 1):
            continue
        after_segment = segments[owner(after)[0]]
        if (called_extent(image, after.rom, min(after_segment.rom_end, after.rom+0x4000), after.vram,
                          big_endian=console.big_endian, cpu=console.cpu_variant,
                          asm_check=console.asm_reason) != after.size
                or called_extent(image, body.rom, min(body_segment.rom_end, body.rom+0x4000), body.vram,
                                 big_endian=console.big_endian, cpu=console.cpu_variant,
                                 asm_check=console.asm_reason) != body.size):
            continue
        if any(_has_aligned_word(image, address.to_bytes(4, order))
               for address in range(lo, fn.vram+fn.size, 4)):
            continue
        stale.add((fn.rom, fn.vram))
    return stale


def _code_table_entries(functions, image, order, segments):
    """Code starts named by a contiguous table outside executable mappings."""
    starts = {fn.vram for fn in functions}
    fmt = '>I' if order == 'big' else '<I'
    result, run = set(), []
    def finish():
        if len(run) >= 3 and len(set(run)) >= 3:
            result.update(run)
        run.clear()
    for index, (word,) in enumerate(struct.iter_unpack(fmt, image[:len(image)//4*4])):
        offset = index*4
        if word in starts and not any(s.rom_start <= offset < s.rom_end for s in segments):
            run.append(word)
        elif run:
            finish()
    finish()
    return result


def _same_stale_instructions(image, first, second, size, order):
    """Require identical instructions; similar targets can be different functions."""
    # A pair of wrappers can differ only in the callee. Treating that one
    # changed JAL as a relocation discarded a separately matched function.
    return (size >= 24 and 0 <= first <= len(image)-size and 0 <= second <= len(image)-size
            and image[first:first+size] == image[second:second+size])


def terminal_loaded_record(fn, previous, image, order, segments, functions, references, lines, entered, data):
    """A loaded pointer and an adjacent address passed in a stack record, after a closed overlay."""
    if (fn.size != 8 or previous is None or previous.size < 8
            or previous.lines[-2].word != JR_RA or previous.rom + previous.size + 4 != fn.rom
            or previous.vram + previous.size + 4 != fn.vram
            or image[fn.rom - 4:fn.rom] != bytes(4)
            or image[fn.rom:fn.rom + 8] != b''.join(line.word.to_bytes(4, order) for line in fn.lines)
            or not 0x80000000 <= fn.lines[0].word < 0x80800000 or fn.lines[0].word % 4
            or not 0 < fn.lines[1].word <= 0x10000
            or any(fn.vram <= addr < fn.vram + 8 for addr in entered)
            or any(d.rom is not None and d.rom < fn.rom + 8 and fn.rom < d.rom + d.size for d in data)
            or not address_word_references(fn, references, lines)
            or not any(lines[offset].word >> 26 == 35 for offset, _ in references.get(fn.vram, ())
                       if offset in lines)):
        return False
    owners = [s for s in segments if s.rom_start <= previous.rom and s.rom_end == fn.rom + 8
              and s.vram - s.rom_start == fn.vram - fn.rom and s.contains(fn.vram, 8)]
    if len(owners) != 1:
        return False
    if any(not match.start() % 4 for address in (fn.vram, fn.vram + 4)
           for match in re.finditer(re.escape(address.to_bytes(4, order)), image)):
        return False
    address = fn.vram + 4
    for body in functions:
        for first, second, third in zip(body.lines, body.lines[1:], body.lines[2:]):
            a, b, c = first.word, second.word, third.word
            reg = (a >> 16) & 31
            if (reg and a >> 26 == 15 and a & 0xffff == ((address + 0x8000) >> 16) & 0xffff
                    and b == (0x24000000 | reg << 21 | reg << 16 | address & 0xffff)
                    and c >> 26 == 43 and (c >> 16) & 31 == reg and (c >> 21) & 31 in (29, 30)):
                return True
    return False


def loaded_constant_words(functions):
    """Find words read by direct floating-point loads from a tracked LUI base."""
    words, doubles = set(), set()
    for fn in functions:
        high = {}
        for line in fn.lines:
            word = line.word
            op, rs, rt = word >> 26, (word >> 21) & 31, (word >> 16) & 31
            if op in (49, 53) and rs in high:
                offset = (word & 0xffff) - (0x10000 if word & 0x8000 else 0)
                address = (high[rs] + offset) & 0xffffffff
                if not address % 4:
                    words.add(address)
                    if op == 53 and not address % 8:
                        doubles.add(address)
                        words.add(address + 4)
            if op == 15 and rt:
                high[rt] = (word & 0xffff) << 16
            elif op == 0:
                high.pop((word >> 11) & 31, None)
            elif op in (2, 3):
                high.clear()
            elif op in (16, 17) and rs < 8:
                high.pop(rt, None)
            elif op in (8, 9, 10, 11, 12, 13, 14, 32, 33, 34, 35, 36, 37, 38):
                high.pop(rt, None)
            elif op not in (1, 4, 5, 6, 7, 16, 17, 20, 21, 22, 23, 40, 41, 42, 43, 46, 49, 53, 57, 61):
                high.clear()
    return words, doubles


def leading_loaded_constants(fn, following, image, order, segments, loaded, entered, data):
    """A segment begins inside a double and float, both read as floating data."""
    if (fn.size != 8 or fn.rom < 4 or following is None or following.rom != fn.rom + 12
            or following.vram != fn.vram + 12 or not is_frame(following.lines[0].word)
            or image[fn.rom + 8:fn.rom + 12] != bytes(4)
            or image[fn.rom:fn.rom + 8] != b''.join(line.word.to_bytes(4, order) for line in fn.lines)
            or fn.vram - 4 not in loaded[1] or fn.vram + 4 not in loaded[0]
            or any(fn.vram <= addr < fn.vram + 8 for addr in entered)
            or any(d.rom is not None and d.rom < fn.rom + 8 and fn.rom < d.rom + d.size for d in data)):
        return False
    if not any(s.rom_start == fn.rom and s.vram == fn.vram and following.rom + following.size <= s.rom_end
               for s in segments):
        return False
    if any(sum(s.contains(addr, 4) for s in segments) != 1 for addr in (fn.vram, fn.vram + 4)):
        return False
    if any(not match.start() % 4 for address in (fn.vram, fn.vram + 4)
           for match in re.finditer(re.escape(address.to_bytes(4, order)), image)):
        return False
    return True


def leading_constant_padding(fn, following, image, order, segments, calls, entered):
    """A harmless instruction-shaped word and zero alignment after a floating constant."""
    start = fn.rom
    if (fn.size != 4 or fn.lines[0].word != 0x30000000 or start < 8 or following is None
            or following.rom != start+16 or following.vram != fn.vram+16 or following.vram%16
            or following.vram not in calls or not is_frame(following.lines[0].word)
            or any(image[start+4:start+16]) or any(fn.vram <= address < following.vram for address in entered)):
        return False
    if not any(s.rom_start == start and s.vram == fn.vram and following.rom+following.size <= s.rom_end
               for s in segments):
        return False
    value, = struct.unpack('>d' if order == 'big' else '<d', image[start-8:start])
    return 0.0001 <= abs(value) <= 1_000_000_000


def terminal_descending_halfwords(fn, previous, image, order, segments):
    """A branch-shaped final word before a smooth signed halfword lookup table."""
    end = fn.rom+4
    word = fn.lines[0].word
    if (fn.size != 8 or word>>26 not in (4,5,6,7,20,21,22,23) or not 1 <= word&0xffff < 0x8000
            or end%16 or previous is None or previous.size < 8 or previous.lines[-2].word != JR_RA
            or previous.rom+previous.size != fn.rom or previous.vram+previous.size != fn.vram
            or fn.lines[1].rom != end or not 8 <= fn.rom < end+64 <= len(image)):
        return False
    owners = [s for s in segments if s.rom_start <= fn.rom-8 and s.rom_end == end
              and s.vram-s.rom_start == fn.vram-fn.rom]
    target = end+4*(word&0xffff)
    if len(owners) != 1 or any(s.rom_start < end+64 and end < s.rom_end for s in segments) or any(
            s.rom_start <= target < s.rom_end for s in segments):
        return False
    values = struct.unpack_from('>32h' if order == 'big' else '<32h', image, end)
    steps = [a-b for a,b in zip(values,values[1:])]
    return (all(v < 0 for v in values) and all(0 < step <= 512 for step in steps)
            and all(b <= a+2 for a,b in zip(steps,steps[1:])))

def boot_string_suffix(fn, following, image, order, segments, data, entered):
    """A boot stub's recorded text continues into an apparent function before its called entry."""
    if (following is None or fn.size not in (4, 8, 12, 16) or fn.entry_aliases or fn.labels
            or following.vram % 16
            or following.vram-following.rom != fn.vram-fn.rom
            or not 4 <= following.rom-(fn.rom+fn.size) <= 16
            or following.rom+4 > len(image) or not is_frame(following.lines[0].word)
            or any(image[fn.rom+fn.size:following.rom])):
        return False
    tail = image[fn.rom:fn.rom+fn.size]
    if (tail != b''.join(line.word.to_bytes(4, order) for line in fn.lines)
            or not all(32 <= value <= 126 for value in tail)):
        return False
    for symbol in data:
        if (symbol.rom is None or symbol.kind not in ('data', 'string') or not 20 <= symbol.size <= 128
                or symbol.rom+symbol.size != fn.rom or symbol.vram+symbol.size != fn.vram
                or symbol.rom < 12 or image[symbol.rom:symbol.rom+4] != bytes(4)):
            continue
        prefix = image[symbol.rom+4:fn.rom]
        text = prefix+tail
        if (len(prefix) < 16 or len(text) < 24 or b' ' not in text
                or not all(32 <= value <= 126 for value in prefix)):
            continue
        # The stub calls the later entry, then stops before this recorded text.
        call = int.from_bytes(image[symbol.rom-12:symbol.rom-8], order)
        trap = int.from_bytes(image[symbol.rom-4:symbol.rom], order)
        source = symbol.vram-12
        target = ((source+4) & 0xf0000000) | ((call & 0x3ffffff) << 2)
        if (call >> 26 != 3 or target != following.vram
                or image[symbol.rom-8:symbol.rom-4] != bytes(4) or trap & 0xfc00003f != 0x0d):
            continue
        if any(address in entered or address.to_bytes(4, order) in image
               for address in range(fn.vram, following.vram, 4)):
            continue
        mapping = fn.vram-fn.rom
        if any((segment.vram-segment.rom_start != mapping
                and (segment.rom_start < following.rom and fn.rom < segment.rom_end
                     or segment.vram < following.vram and fn.vram < segment.vram+segment.rom_end-segment.rom_start))
               for segment in segments):
            continue
        return True
    return False


def terminal_symbol_record(fn, previous, image, order, segments):
    """Recognize a short fragment immediately before paired symbol records."""
    if (fn.size != 4 or previous is None or previous.size < 8 or previous.lines[-2].word != JR_RA
            or previous.rom+previous.size != fn.rom or previous.vram+previous.size != fn.vram
            or image[fn.rom:fn.rom+4] != fn.lines[0].word.to_bytes(4, order)):
        return False
    owners = [s for s in segments if s.rom_start <= previous.rom and fn.rom+4 <= s.rom_end
              and s.vram-s.rom_start == fn.vram-fn.rom]
    if len(owners) != 1 or any(s is not owners[0] and (
            s.rom_start < fn.rom+4 and fn.rom < s.rom_end
            or s.vram < fn.vram+4 and fn.vram < s.vram+s.rom_end-s.rom_start) for s in segments):
        return False
    # The two length-prefixed names agree, and the first is the end marker.
    # These records may be partly overwritten by code, so recognize only the
    # complete paired structure, never an isolated printable string.
    raw = image[fn.rom:fn.rom+96]
    match = re.match(rb'(?:\x96\x66\x00\x00..\x00{5}|\x00{9})(.)(\.[0-9]{1,4}fake)'
                     rb'\x04\.eos\x00{4}\x96\x0d\x00[\x08\x09]..\x00{5}(.)\2', raw, re.DOTALL)
    return bool(match and match[1][0] == len(match[2]) and match[3][0] == len(match[2]))


def terminal_filename_alignment(fn, previous, image, order, segments):
    """Unentered alignment after a return before a distinct filename table."""
    end = fn.rom + fn.size
    if (fn.size not in (4, 8, 12) or (fn.vram + fn.size) % 16
            or previous is None or previous.size < 8 or previous.lines[-2].word != JR_RA
            or previous.rom + previous.size != fn.rom or previous.vram + previous.size != fn.vram
            or end + 16 > len(image)
            or image[fn.rom:end] != b''.join(line.word.to_bytes(4, order) for line in fn.lines)):
        return False
    owner = [s for s in segments if s.rom_start <= previous.rom and s.rom_end == end
             and s.vram - s.rom_start == fn.vram - fn.rom]
    if (len(owner) != 1 or any(s.rom_start < end + 16 and end < s.rom_end for s in segments)
            or any(s is not owner[0] and s.vram < fn.vram+fn.size
                   and fn.vram < s.vram+s.rom_end-s.rom_start for s in segments)):
        return False
    # A filename can begin inside the last spurious function, after an
    # unentered alignment word. A file-open mode and a second distinct path
    # provide evidence that the text continues across the inferred code end.
    if fn.size >= 8:
        partial = re.match(rb'([A-Za-z0-9_./\\-]{3,80}\.[A-Za-z0-9]{2,4})\x00{1,4}'
                           rb'rb\x00{1,8}([A-Za-z0-9_./\\-]{3,80}\.[A-Za-z0-9]{2,4})\x00',
                           image[fn.rom+4:fn.rom+244])
        tail_end = fn.rom+4+partial.end() if partial else end
        if (partial and partial.group(1) != partial.group(2)
                and not any(s.rom_start < tail_end and end < s.rom_end for s in segments)):
            return True
    # Two distinct, bounded NUL-terminated filenames distinguish the table
    # from instructions and incidental printable bytes. Leave it in the ROM.
    matches = re.match(rb'([A-Za-z0-9_./\\-]{1,80}\.[A-Za-z0-9]{2,4})\x00{1,4}'
                       rb'([A-Za-z0-9_./\\-]{1,80}\.[A-Za-z0-9]{2,4})\x00', image[end:end+180])
    return bool(matches and matches.group(1) != matches.group(2))


def terminal_data_alignment(fn, previous, image, order, segments):
    """A word of assembler filler at the aligned end of code, before float data."""
    end = fn.rom+4
    # A filler that decodes as a branch can borrow the first word of the float
    # table as a delay slot. Its apparent destination must also be in the data.
    word = fn.lines[0].word
    branch_filler = (fn.size==8 and not end%16 and not (fn.vram+4)%8
                     and (word>>21==0x228 or word>>26 in (4,5,6,7,20,21,22,23))
                     and 1 <= word&0xffff < 0x8000 and fn.lines[1].rom==end)
    text_filler = fn.size==4 and not (fn.vram+4)%16 and image[fn.rom+1:end]==bytes((13,10,13))
    load_filler = fn.size==4 and not (fn.vram+4)%16 and word>>26 in (32,33,35,36,37,49)
    if (not (branch_filler or text_filler or load_filler) or previous is None or previous.size<8
            or previous.rom+previous.size!=fn.rom or previous.vram+previous.size!=fn.vram
            or previous.lines[-2].word!=JR_RA
            or not 0<=fn.rom-8<end+32<=len(image)):
        return False
    owner = [s for s in segments if s.rom_start<=fn.rom-8 and s.rom_end==end
             and s.vram-s.rom_start==fn.vram-fn.rom]
    if len(owner)!=1 or any(s.rom_start<end+32 and end<s.rom_end for s in segments):
        return False
    fmt = '>f' if order=='big' else '<f'
    values = [value for value, in struct.iter_unpack(fmt,image[end:end+32])]
    def finite(value):
        return value==0 or 0.0001<=abs(value)<=1_000_000
    if branch_filler:
        target = end+4*(word&0xffff)
        if (target+4>len(image) or any(s.rom_start<=target<s.rom_end for s in segments)
                or not finite(struct.unpack_from(fmt,image,target)[0])):
            return False
    if load_filler:
        # Some float records end with a null field and continue with addresses.
        # Require four distinct float fields before those addresses.
        addresses = [address for address, in struct.iter_unpack('>I' if order=='big' else '<I', image[end+16:end+32])]
        if any(address % 4 or not any(segment.contains(address, 4) for segment in segments) for address in addresses):
            return False
        values = values[:4]
    return all(map(finite,values)) and len(set(values))>=4


def calls_current_thread_dispatch(image, target, dispatcher, segments, order):
    """Verify the self-destroy path from the running-thread load to its dispatch."""
    owners = [segment for segment in segments if segment.contains(target, 51*4)]
    if len(owners) != 1:
        return False
    owner = owners[0]
    start = target-owner.vram+owner.rom_start
    # On a null argument it loads the current thread into s0. The matching
    # global is loaded again before the conditional dispatch call.
    for index, length in ((38, 51), (41, 54)):
        if not 0<=start<=len(image)-length*4 or not owner.contains(target,length*4):
            continue
        words = struct.unpack_from(f'{">" if order=="big" else "<"}{length}I',image,start)
        high, load, branch, delay, call, call_delay, next_word = words[index:index+7]
        if (words[0]!=0x27bdffe0 or words[2]!=0x00808021 or words[6]!=0x16000004
                or words[8]>>16!=0x3c10 or words[10]>>16!=0x8e10
                or high>>16!=0x3c02 or load>>16!=0x8c42 or high&0xffff!=words[8]&0xffff
                or load&0xffff!=words[10]&0xffff or (branch,delay,call_delay)!=(0x16020003,0,0)
                or words[-2:]!=(JR_RA,0x27bd0020) or call>>26!=3):
            continue
        if index==38 and (words[9]>>26!=2 or words[11]>>16!=0x9603
                          or next_word>>26!=3 or words[index+7]!=0x02202021):
            continue
        if index==41 and next_word!=0:
            continue
        if (((target+(index+5)*4)&0xf0000000)|((call&0x3ffffff)<<2))==dispatcher:
            return True
    return False


def terminal_halfword_data_alignment(fn, previous, image, order, segments):
    """Keep an unentered final scalar word ahead of an aligned halfword table in data."""
    end = fn.rom+4
    if (fn.size != 4 or fn.lines[0].word>>26 != 11 or (fn.vram+4)%16
            or previous is None or previous.size<8 or previous.lines[-2].word != JR_RA
            or previous.rom+previous.size != fn.rom or previous.vram+previous.size != fn.vram
            or not 8<=fn.rom<end+80<=len(image)):
        return False
    owner = [s for s in segments if s.rom_start<=fn.rom-8 and s.rom_end==end
             and s.vram-s.rom_start==fn.vram-fn.rom]
    if len(owner)!=1 or any(s.rom_start<end+80 and end<s.rom_end for s in segments):
        return False
    record = struct.unpack_from('>12I' if order=='big' else '<12I', image, end)
    indices = struct.unpack_from('>8I' if order=='big' else '<8I', image, end+48)
    return (record[:7]==(0,0,0x8000,0x8000,0x4000,0x4000,0)
            and record[9:]==(0,0,0) and indices[:2]==(1,2)
            and all(1<=b-a<=2 for a,b in zip(indices,indices[1:])))


def terminal_memory_ranges(fn, previous, image, order, segments):
    """A terminal data word mistaken for a call borrowing a range-table limit."""
    end = fn.rom+8
    if (fn.size != 8 or fn.lines[0].word != 0x0d000000 or fn.lines[1].word != 0x7fffffff
            or previous is None or previous.size < 8 or previous.lines[-2].word != JR_RA
            or previous.rom+previous.size != fn.rom or previous.vram+previous.size != fn.vram
            or not 8 <= fn.rom < end+28 <= len(image)):
        return False
    table = struct.unpack_from('>8I' if order == 'big' else '<8I', image, fn.rom+4)
    if table != (0x7fffffff, 0, 0x803fffff, 3, 0x9fffffff, 0, 0xa03fffff, 3):
        return False
    owners = [segment for segment in segments
              if segment.rom_start <= fn.rom-8 and segment.rom_end in (end-4, end)
              and segment.vram-segment.rom_start == fn.vram-fn.rom]
    return len(owners) == 1 and not any(
        s is not owners[0] and s.rom_start < end+28 and end-4 < s.rom_end for s in segments)


def overlay_end_marker(fn, previous, following, image, order, segments):
    # Some overlays use an inert 0xBEEF sentinel among alignment zeros after a tail jump.
    if (fn.size != 4 or fn.lines[0].word != 0x2400beef or fn.vram % 16
            or previous is None or previous.segment != fn.segment or previous.rom+previous.size != fn.rom-8
            or previous.size < 8 or previous.lines[-2].word >> 26 != 2
            or following is not None and following.segment == fn.segment and following.rom < fn.rom+32):
        return False
    jump = previous.lines[-2]
    target = ((jump.vram+4) & 0xf0000000) | ((jump.word & 0x3ffffff) << 2)
    owners = [segment for segment in segments if segment.contains(fn.vram-16, 48)]
    if len(owners) != 1:
        return False
    segment = owners[0]
    marker = (0x2400beef).to_bytes(4, order)
    jump_bytes = jump.word.to_bytes(4, order) + previous.lines[-1].word.to_bytes(4, order)
    return (segment.vram - segment.rom_start == fn.vram - fn.rom and not segment.contains(target)
            and image[fn.rom-16:fn.rom+32] == jump_bytes + bytes(8) + marker + bytes(28))


def recover_inline_tables(functions, data, image, order, protected, references, segments, log):
    """Recognize a short byte or halfword table reached through a never-taken link branch.

    Handwritten MIPS can use bltzal $zero to set $ra without transferring
    control, then load a table after the return using that PC-relative base.
    The branch operand can make the disassembler invent a function there.
    """
    from .split import DataSymbol

    ordered = sorted(functions, key=lambda fn: (fn.segment, fn.rom))
    removed = set()
    for previous, table, following in zip(ordered, ordered[1:], ordered[2:]):
        size = following.rom - table.rom
        end = table.vram + size
        if (previous.segment != table.segment or following.segment != table.segment
                or previous.rom + previous.size != table.rom or size != 8
                or table.size not in (8, 12) or following.vram != end
                or previous.vram + previous.size != table.vram
                or previous.size < 8 or previous.lines[-2].word != JR_RA
                or following.vram not in references
                or any(table.vram <= address < end for address in protected)
                or any(d.rom is not None and d.rom < following.rom and table.rom < d.rom + d.size for d in data)):
            continue
        owners = [segment for segment in segments if segment.contains(table.vram, size)]
        if (len(owners) != 1 or owners[0].vram - owners[0].rom_start != table.vram - table.rom
                or any(line.rom < 0 or line.rom+4 > len(image)
                       or int.from_bytes(image[line.rom:line.rom+4], order) != line.word
                       for line in (*previous.lines, *table.lines))):
            continue
        refs = references.get(table.vram, set())
        if len(refs) != 1 or references.get(table.vram + 4):
            continue
        offset, segment = next(iter(refs))
        if segment != previous.segment or not previous.rom <= offset < table.rom - 32:
            continue
        index = (offset - previous.rom) // 4
        branch, delay, address, restore, first, second, third = previous.lines[index:index+7]
        register = (address.word >> 16) & 31
        delta = table.vram - (branch.vram + 8)
        if (branch.word != 0x04100000 | ((delta + 4) // 4 & 0xffff) or delay.word
                or not 0 < delta <= 0x7fff or register in (0, 31)
                or address.word != 0x27e00000 | register << 16 | delta
                or restore.word & 0xfc1fffff != 0x0000f821
                or first.word & 0xffe0ffff != register << 21 | register << 11 | 0x21
                or not (second.word & 0xffe0ffff == 0x80000000 | register << 21
                        or first.word == second.word and third.word & 0xffe0ffff == 0x94000000 | register << 21)):
            continue
        data.append(DataSymbol(table.name, table.vram, table.rom, size, 'data'))
        removed.add(id(table))
    if removed:
        log(f'Recovered {len(removed)} PC-relative tables from false function entries.')
        return [fn for fn in functions if id(fn) not in removed]
    return functions


LONG_ALIGNMENT = 128
HOLE = 12  # the most alignment a group of one segment's pieces may skip between two of them
SHARED_SLOT_CALLS = 8  # calls from elsewhere into a segment before their fit says anything about it


def shared_slot_calls(functions, image, console, segments):
    """(target, caller rom, caller segment) of the calls from other segments into a segment that holds only one of
    the overlays loaded at its address. Code elsewhere calls every overlay of the slot, so most of those calls land
    mid-function in the one image the split mapped there, and none of them proves an entry in it. An N64 game loads
    five overlays at one address: 17 of main's 112 calls into the slot fit the image placed there, the rest cut 87
    of its functions into pieces. A segment whose outside calls mostly land on a stack frame, or right after a
    return's delay slot, is an ordinary overlay: its calls stay evidence. Also returns those segments: a stored word that
    equals an address in one (a sibling's function table) proves no entry either."""
    fmt='>I' if console.big_endian else '<I'
    def word(at):
        return struct.unpack_from(fmt,image,at)[0] if 0<=at<=len(image)-4 else None
    # Splat may split a single contiguous loaded bank into several units. Calls
    # into any of those units describe the same slot and need joint evidence.
    groups = []
    for segment in sorted(segments, key=lambda s: s.rom_start):
        if (groups and groups[-1][-1].rom_end == segment.rom_start
                and groups[-1][-1].vram-groups[-1][-1].rom_start == segment.vram-segment.rom_start
                and groups[-1][-1].exclusive_ram_id == segment.exclusive_ram_id):
            groups[-1].append(segment)
        else:
            groups.append([segment])
    calls=defaultdict(list)
    internal=defaultdict(list)
    jumps=defaultdict(list)
    internal_jumps=defaultdict(list)
    for fn in functions:
        for line in fn.lines:
            op = line.word>>26
            if op not in (2, 3):continue
            dest=((line.vram+4)&0xf0000000)|((line.word&0x3ffffff)<<2)
            for group_index, group in enumerate(groups):
                for segment in group:
                    if not segment.contains(dest,4):
                        continue
                    item = (dest,line.rom,fn.segment,dest-segment.vram+segment.rom_start,group[0].rom_start)
                    same_group = (group[0].rom_start<=line.rom<group[-1].rom_end
                                  and line.vram-line.rom==segment.vram-segment.rom_start)
                    if op == 3:
                        (internal if same_group else calls)[group_index].append(item)
                    elif not (fn.vram <= dest < fn.vram + fn.size):
                        (internal_jumps if same_group else jumps)[group_index].append(item)
    out,slots=[],[]
    for group_index,found in calls.items():
        targets={c[3]:c[4] for c in found}
        if len(targets)<SHARED_SLOT_CALLS:continue
        fit=sum(1 for at,start in targets.items() if at==start or is_frame(word(at) or 0) or word(at-8)==JR_RA)
        if fit*2<len(targets):
            out += [c[:3] for c in found] + [c[:3] for c in jumps.get(group_index, ())]
            slots += groups[group_index]
            inside = internal.get(group_index, ())
            inside_targets = {c[3]:c[4] for c in inside}
            if len(inside_targets) >= SHARED_SLOT_CALLS:
                inside_fit = sum(1 for at,start in inside_targets.items()
                                 if at==start or is_frame(word(at) or 0) or word(at-8)==JR_RA)
                if inside_fit*2 < len(inside_targets):
                    out += [c[:3] for c in inside] + [c[:3] for c in internal_jumps.get(group_index, ())]
    return out,slots


def alignment_fill(address, returned, entry_follows, referenced):
    """One word between two functions that is filler, not code: the 8-byte alignment some assemblers (the SN
    assembler of N64 kits) fill with whatever bytes were left over instead of zeros.

    spimdisasm makes it a 4-byte function of its own, which can't be complete (a return needs a delay slot) and
    runs on into the next one, so it was flagged for boundary review: an N64 game had 16 of them, another 73, one
    worked on by an agent as if it were assembly. The word sits at an address ending in 4 or C, right after a
    function that returned (`jr $ra` and its delay slot) and right before an 8-aligned entry something calls or
    that opens its own stack frame, and nothing branches to it, calls it or points at it. Zero alignment is
    trimmed earlier (split._trim_padding); export rebuilds either kind from the image (export_build.fill_gaps)."""
    return address%8==4 and returned and entry_follows and not referenced


def filler_extent(size, first):
    """Whether an entry of `size` bytes starting with the word `first` can be one alignment word: 4 bytes, or 8 when
    the filler happens to decode as a branch or jump, so the disassembler gave it the next entry's first
    instruction as its delay slot (an N64 game had 4 of these; the next entry still starts 4 bytes in)."""
    import rabbitizer
    return size==4 or size==8 and rabbitizer.Instruction(first).hasDelaySlot()
