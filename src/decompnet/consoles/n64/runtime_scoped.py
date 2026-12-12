"""Review called code hidden by another overlay at the same runtime addresses."""

import struct
import tempfile
from bisect import bisect_right
from collections import defaultdict
from pathlib import Path

from ...arch.mips import asm_reason, jal_targets
from ...arch.mips_code_recovery import MAX_BYTES, called_extent, leaf_extent
from ...rom.split import Segment


def menu_samples(source, log):
    """Sample another menu path for co-resident scoped callers and callees."""
    from . import emulator

    check = getattr(log, 'check_cancel', lambda: None)
    cancel = getattr(log, 'cancel_event', None)
    inputs = ('400:START,410:,650:START,660:,900:A,910:,1200:A,1210:,'
              '1500:A,1510:,1800:START,1810:,2200:A,2210:')
    with tempfile.TemporaryDirectory(prefix='decomp-scoped-menu-') as tmp:
        try:
            run = emulator.run(source, 3020, inputs=inputs,
                               dumps={v: Path(tmp) / f'{v}.bin' for v in (3000, 3010)},
                               timeout=300, stop=cancel.is_set if cancel is not None else lambda: False)
            check()
            return [p.read_bytes() for _, p in sorted(run.dumps.items()) if p.is_file()]
        except emulator.EmulatorError as error:
            check()
            log(f'An additional overlay observation was unavailable: {error}')
            return []


def executed_bodies(image, candidates):
    """Select closed bodies captured at a verified direct or indirect call target."""
    result = set()
    for row in candidates:
        if not isinstance(row, dict):
            continue
        start, size = row.get('rom_offset'), row.get('extent_bytes')
        # The review row's guessed mapping may be wrong. The observed mapping
        # is checked independently below, including the complete control flow.
        if (type(start) is not int or type(size) is not int or start < 0 or start % 4
                or size < 64 or size % 4 or start + size > len(image)):
            continue
        body = image[start:start + size]
        if image.find(body) != start or image.find(body, start + 1) >= 0:
            continue
        for location in row.get('runtime_locations') or ():
            if not isinstance(location, dict):
                continue
            address, site, retrace = (location.get('vram'), location.get('direct_call_site', location.get('indirect_call_site')),
                                      location.get('execution_retrace'))
            if (location.get('executed') is not True or type(address) is not int or type(site) is not int
                    or type(retrace) is not int or retrace < 0 or address % 4 or site % 4
                    or not 0x80000400 <= address < address + size <= 0x80800000
                    or not 0x80000400 <= site < 0x80800000):
                continue
            if (called_extent(image, start, start + size, address, cpu='vr4300') == size
                    or leaf_extent(image, start, start + size, address, cpu='vr4300') == size):
                result.add((start, start + size, address))
    return sorted(body for body in result if not any(other != body and other[0] < body[1] and body[0] < other[1]
                                                     for other in result))


def called_bodies(image, candidates):
    """Closed bodies a detected function calls on its own mapping, without runtime evidence: the opt-in "accept
    called candidates" of Add missed functions (after N64-Decomp-Kit's discovery repair, which adds islands a call
    proves). The same bounds as executed_bodies; the call and the closed flow stand in for the capture."""
    result = set()
    for row in candidates:
        if not isinstance(row, dict):
            continue
        start, size, address = row.get('rom_offset'), row.get('extent_bytes'), row.get('vram')
        if (type(start) is not int or type(size) is not int or type(address) is not int or start < 0 or start % 4
                or size < 64 or size % 4 or start + size > len(image) or address % 4
                or not 0x80000400 <= address < address + size <= 0x80800000):
            continue
        if not row.get('direct_flow_closed') or not any(
                isinstance(i, dict) and i.get('kind') == 'call' and i.get('mapping_relation') == 'same'
                for i in row.get('incoming') or ()):
            continue
        body = image[start:start + size]
        if image.find(body) != start or image.find(body, start + 1) >= 0:
            continue
        if (called_extent(image, start, start + size, address, cpu='vr4300') == size
                or leaf_extent(image, start, start + size, address, cpu='vr4300') == size):
            result.add((start, start + size, address))
    return sorted(body for body in result if not any(other != body and other[0] < body[1] and body[0] < other[1]
                                                     for other in result))


def observe(root, cfg, image, segments, functions, log, *, candidates=(), checkpoint=None):
    """Sample runtime locations and scoped callers without changing the project."""
    from . import emulator, loaded_code

    scoped = any(s.exclusive_ram_id for s in segments)
    if not scoped and not any(c.get('extent_bytes', 0) >= 64 for c in candidates):
        return []
    if not emulator.installed():
        log('Overlay runtime evidence was skipped because the reversing emulator is not installed.')
        return []
    source = Path(root) / (cfg['rom'].get('program') or cfg['rom']['file'])
    if not source.is_file():
        log('Overlay runtime evidence was skipped because the original game image is unavailable.')
        return []
    check = getattr(log, 'check_cancel', lambda: None)
    cancel = getattr(log, 'cancel_event', None)
    log('Checking whether candidate bytes and scoped overlay callers appear while the game runs.')
    with tempfile.TemporaryDirectory(prefix='decomp-scoped-audit-') as tmp:
        try:
            run = emulator.run(source, 1800, inputs=loaded_code.inputs(1800),
                               dumps={v: Path(tmp) / f'{v}.bin' for v in (60, 120, 300, 590, 1200, 1790)},
                               timeout=300, stop=cancel.is_set if cancel is not None else lambda: False)
        except emulator.EmulatorError as error:
            check()
            log(f'The game could not be sampled for overlay evidence: {error}')
            return []
        check()
        dumps = [path.read_bytes() for _, path in sorted(run.dumps.items()) if path.is_file()]
        if run.timed_out:
            log('The overlay sample stopped early; later game states were not checked.')
        if len(dumps) < 2:
            log('The game produced fewer than two RAM snapshots; no overlay candidate was corroborated.')
        progress = getattr(log, 'progress', lambda _: None)
        result = located(image, candidates, dumps, check=check, progress=progress)
        if result:
            log('Checking each observed entry for execution and matching bytes at the breakpoint.')
        pending = defaultdict(list)
        completed = 0
        for item in result:
            saved = checkpoint(item) if checkpoint else None
            if saved is None:
                pending[item['vram']].append(item)
            else:
                item.update(saved)
                completed += 1
        addresses = list(pending)
        # Each recorded address writes a complete RAM image. Bound scratch disk use while
        # checking every pending address in this run; completed pages survive cancellation.
        for index in range(0, len(addresses), 16):
            check()
            progress({'phase': 'Checking observed entries for execution', 'done': completed, 'total': len(result)})
            page = addresses[index:index + 16]
            capture = Path(tmp) / f'entries-{index}'
            capture.mkdir()
            try:
                trace = emulator.run(source, 1800, inputs=loaded_code.inputs(1800), breaks=page,
                                     record=(capture, 1), timeout=300,
                                     stop=cancel.is_set if cancel is not None else lambda: False)
                check()
                hits = {hit.pc: hit for hit in trace.hits if hit.pc in pending}
                for address in page:
                    hit = hits.get(address)
                    memory = capture / f'{address:08X}_0.rdram'
                    ram = memory.read_bytes() if hit and memory.is_file() else None
                    for item in pending[address]:
                        if ram is not None and _execution_matches(image, item, ram):
                            item['executed'] = True
                            item['execution_retrace'] = hit.vi
                            if call_site := _return_call_site(ram, getattr(hit, 'ra', 0), address):
                                item['direct_call_site'] = call_site
                            else:
                                try:
                                    state = emulator.read_recording(capture / f'{address:08X}_0')
                                    call_site = _indirect_call_site(ram, getattr(hit, 'ra', 0), address, state.gpr)
                                except (OSError, ValueError, IndexError):
                                    call_site = None
                                if call_site:
                                    item['indirect_call_site'] = call_site
                        # An incomplete run or missing capture cannot establish a negative.
                        if checkpoint and (ram is not None or (not hit and not trace.timed_out
                                                              and trace.vis >= 1800)):
                            checkpoint(item, save=True)
                        completed += 1
                for memory in capture.glob('*.rdram'):
                    memory.unlink()
            except emulator.EmulatorError as error:
                check()
                log(f"Could not check execution at {page[0]:#x} and nearby observed entries: {error}")
        if result:
            progress({'phase': 'Checking observed entries for execution', 'done': len(result), 'total': len(result)})
        if scoped:
            result.extend(called(image, segments, [(f['rom'], f['rom'] + f['size'], f['vram']) for f in functions
                                                   if f['vram'] is not None], dumps, check=check))
    return result


def _execution_matches(rom, item, ram):
    """The captured breakpoint must contain the complete body at the observed address."""
    start, end, address = item['rom_start'], item['rom_end'], item['vram']
    offset = address & 0x1fffffff
    return (0 <= start < end <= len(rom) and offset + end - start <= len(ram)
            and ram[offset:offset + end - start] == rom[start:end])


def _return_call_site(ram, return_address, target):
    """A saved return address may identify a direct call; it does not prove the last edge taken."""
    if type(return_address) is not int or return_address < 8 or return_address % 4:
        return None
    address = (return_address - 8) & 0xffffffff
    offset = address & 0x1fffffff
    if offset + 4 > len(ram):
        return None
    word = int.from_bytes(ram[offset:offset + 4], 'big')
    destination = ((address + 4) & 0xf0000000) | ((word & 0x03ffffff) << 2)
    return address if word >> 26 == 3 and destination == target else None


def _indirect_delay_preserves_target(word, source):
    """Allow non-trapping register operations that cannot change the captured target or return address."""
    if word == 0:
        return True
    op, rd, rt, funct = word >> 26, (word >> 11) & 31, (word >> 16) & 31, word & 63
    # Deliberately exclude loads, stores, control flow, traps and unknown
    # encodings: the register snapshot is taken after the delay instruction.
    if op == 0 and funct in (0, 2, 3, 4, 6, 7, 0x21, 0x23, 0x24, 0x25, 0x26, 0x27, 0x2a, 0x2b,
                              0x2d, 0x2f, 0x38, 0x3a, 0x3b, 0x3c, 0x3e, 0x3f):
        dest = rd
    elif op in (9, 10, 11, 12, 13, 14, 15, 25):
        dest = rt
    else:
        return False
    import rabbitizer

    return dest not in (source, 31) and rabbitizer.Instruction(word).isValid()


def _indirect_call_site(ram, return_address, target, registers):
    """Accept a JALR only when its unchanged source register held the captured entry address."""
    if type(return_address) is not int or return_address < 8 or return_address % 4:
        return None
    address = (return_address - 8) & 0xffffffff
    offset = address & 0x1fffffff
    if offset + 8 > len(ram):
        return None
    word, delay = struct.unpack_from('>II', ram, offset)
    source, destination = (word >> 21) & 31, (word >> 11) & 31
    if (word >> 26 != 0 or word & 63 != 9 or word & 0x001f07c0 or destination != 31 or source in (0, 31)
            or not _indirect_delay_preserves_target(delay, source) or source >= len(registers)
            or registers[source] & 0xffffffff != target):
        return None
    return address


def located(rom, candidates, dumps, *, check=lambda: None, progress=lambda _: None):
    """Locate full candidate bytes in RAM; a matching copy is not execution evidence."""
    from ...arch.mips_gaps import extent

    found = defaultdict(set)
    seen = set()
    for index, row in enumerate(candidates):
        check()
        if not index % 32:
            progress({'phase': 'Comparing candidates with sampled RAM', 'done': index, 'total': len(candidates)})
        offset, size = row.get('rom_offset'), row.get('extent_bytes')
        if (type(offset) is not int or type(size) is not int or size < 64 or size % 4
                or offset < 0 or offset + size > len(rom) or offset % 4 or (offset, size) in seen):
            continue
        seen.add((offset, size))
        body = rom[offset:offset + size]
        if rom.find(body) != offset or rom.find(body, offset + 1) >= 0:
            continue  # Identical complete bodies cannot select one ROM placement.
        for index, ram in enumerate(dumps):
            at = ram.find(body)
            if at < 0 or at % 4 or ram.find(body, at + 1) >= 0:
                continue
            address = 0x80000000 + at
            flow = extent(rom, offset, offset + size, address, 'big', 'vr4300')
            if flow['direct_flow_closed'] and flow['extent_bytes'] == size:
                found[(offset, size, address)].add(index)
    progress({'phase': 'Comparing candidates with sampled RAM', 'done': len(candidates), 'total': len(candidates)})
    return [{'kind': 'runtime_location', 'rom_start': offset, 'rom_end': offset + size,
             'vram': address, 'snapshots': len(indices)}
            for (offset, size, address), indices in sorted(found.items())]


def called(rom, segments, functions, dumps, *, check=lambda: None):
    """Find uniquely placed, closed bodies whose caller and bytes coexist in two RAM snapshots.

    A candidate lies outside all existing ROM segments, but its RAM address is occupied by other segments in
    the caller's declared exclusive overlay scope. This is evidence for a later staged recovery, not a change
    to the project or proof that the function executed during the snapshots.
    """
    if len(dumps) < 2:
        return []
    segments = list(segments)
    occupied = sorted((lo, hi) for lo, hi, _ in functions)
    starts = [lo for lo, _ in occupied]
    max_ends = []
    for _, end in occupied:
        max_ends.append(max(end, max_ends[-1] if max_ends else 0))
    segment_starts = sorted(s.rom_start for s in segments)
    proposed = defaultdict(set)
    for lo, hi, address in functions:
        check()
        owners = [s for s in segments if s.rom_start <= lo < hi <= s.rom_end
                  and s.vram + lo - s.rom_start == address and s.exclusive_ram_id]
        if len(owners) != 1 or lo < 0 or hi > len(rom) or (lo | hi) % 4:
            continue
        scope = owners[0].exclusive_ram_id
        source = rom[lo:hi]
        source_ram = address & 0x1fffffff
        views = {i for i, ram in enumerate(dumps) if source_ram + len(source) <= len(ram)
                 and ram[source_ram:source_ram + len(source)] == source}
        if len(views) < 2 or asm_reason(source, True, cpu='vr4300'):
            continue
        words = struct.unpack(f'>{len(source)//4}I', source)
        for target in jal_targets(words, address):
            offset = target - (address - lo)
            if offset < 0 or offset + 8 > len(rom) or offset % 4:
                continue
            if any(s.rom_start <= offset < s.rom_end for s in segments):
                continue
            other = [s for s in segments if s.contains(target, 4)]
            if not other or any(s.exclusive_ram_id != scope for s in other):
                continue
            index = bisect_right(starts, offset) - 1
            if index >= 0 and max_ends[index] > offset:
                continue
            proposed[(offset, target, scope)].update(views)
    result = []
    for (offset, target, scope), views in proposed.items():
        check()
        later = bisect_right(segment_starts, offset)
        limit = min(len(rom), offset + MAX_BYTES,
                    segment_starts[later] if later < len(segment_starts) else len(rom))
        index = bisect_right(starts, offset)
        if index < len(starts):
            limit = min(limit, starts[index])
        size = (called_extent(rom, offset, limit, target, cpu='vr4300')
                or leaf_extent(rom, offset, limit, target, cpu='vr4300'))
        if not size:
            continue
        # A conflicting overlay can begin inside the body, after its entry point.
        if any(s.vram < target + size and target < s.vram + s.rom_end - s.rom_start
               and s.exclusive_ram_id != scope for s in segments):
            continue
        body = rom[offset:offset + size]
        if rom.find(body) != offset or rom.find(body, offset + 1) >= 0:
            continue
        target_ram = target & 0x1fffffff
        matching = sum(target_ram + size <= len(dumps[i]) and dumps[i][target_ram:target_ram + size] == body for i in views)
        if matching >= 2:
            result.append({'rom_start': offset, 'rom_end': offset + size, 'vram': target,
                           'scope': scope, 'co_resident_snapshots': matching})
    # Competing entry points are not automatically split or merged.
    return sorted((item for item in result if not any(item is not other and (
                   (item['rom_start'] < other['rom_end'] and other['rom_start'] < item['rom_end']) or
                   (item['vram'] < other['vram'] + other['rom_end'] - other['rom_start'] and
                    other['vram'] < item['vram'] + item['rom_end'] - item['rom_start'])) for other in result)),
                  key=lambda item: item['rom_start'])


def resident_calls(rom, segments, functions, dumps, *, check=lambda: None, region=None):
    """Find alternate-bank callees of resident code corroborated by two snapshots.

    The caller's ROM-to-RAM shift does not describe a loaded overlay. Locate
    the callee independently in each snapshot and require an existing scoped
    segment to corroborate that bank's mapping before proposing a split.
    """
    from . import loaded_code

    if len(dumps) < 2:
        return []
    region = region or loaded_code._region
    segments, functions = list(segments), list(functions)
    targets = defaultdict(set)
    for lo, hi, address in functions:
        check()
        owners = [s for s in segments if s.rom_start <= lo < hi <= s.rom_end
                  and s.vram + lo - s.rom_start == address and not s.exclusive_ram_id]
        if len(owners) != 1 or not 0 <= lo < hi <= len(rom) or (lo | hi | address) % 4:
            continue
        source = rom[lo:hi]
        at = address & 0x1fffffff
        views = {i for i, ram in enumerate(dumps) if at+len(source) <= len(ram)
                 and ram[at:at+len(source)] == source}
        if len(views) < 2 or asm_reason(source, True, cpu='vr4300'):
            continue
        words = struct.unpack(f'>{len(source)//4}I', source)
        for target in jal_targets(words, address):
            if any(s.contains(target, 4) for s in segments):
                targets[target].update(views)
    proposals = {}
    for target, views in targets.items():
        check()
        for i in sorted(views):
            ram = dumps[i]
            at = target & 0x1fffffff
            if any(s.contains(target, 64) and
                   rom[s.rom_start+target-s.vram:s.rom_start+target-s.vram+64] == ram[at:at+64]
                   for s in segments):
                continue  # the sampled target is already covered by this mapping
            bank = region(rom, ram, target)
            if bank is None:
                continue
            lo, hi, base = bank
            offset = lo + target-base
            if any(s.rom_start <= offset < s.rom_end for s in segments):
                continue
            scopes = {s.exclusive_ram_id for s in segments if s.exclusive_ram_id
                      and s.vram - s.rom_start == base-lo
                      and s.rom_start < hi and lo < s.rom_end}
            if len(scopes) != 1:
                continue
            size = (called_extent(rom, offset, hi, target, cpu='vr4300')
                    or leaf_extent(rom, offset, hi, target, cpu='vr4300'))
            if not size or offset+size > hi:
                continue
            body = rom[offset:offset+size]
            if rom.find(body) != offset or rom.find(body, offset+1) >= 0:
                continue
            at = target & 0x1fffffff
            matching = sum(at+size <= len(dumps[j]) and dumps[j][at:at+size] == body for j in views)
            if matching >= 2:
                proposals[(offset, offset+size, target, bank)] = matching
    result = []
    for (lo, hi, address, bank), count in proposals.items():
        if any((lo, hi, address, bank) != other and
               (lo < other[1] and other[0] < hi or address < other[2]+other[1]-other[0]
                and other[2] < address+hi-lo) for other in proposals):
            continue
        result.append(dict(body=(lo, hi, address), bank=bank, co_resident_snapshots=count))
    return sorted(result, key=lambda item: item['body'])


def closure(rom, segments, functions, samples, *, reserved=(), check=lambda: None):
    """Follow new same-bank callers until no sampled overlay yields another unambiguous body."""
    segments = list(segments)
    functions = [f for f in functions if f[2] is not None]
    recovered = []
    while True:
        check()
        proposals = {}
        for dumps in samples:
            for item in called(rom, segments, functions, dumps, check=check):
                key = (item['rom_start'], item['rom_end'], item['vram'], item['scope'])
                proposals[key] = item
        keys = list(proposals)
        accepted = []
        for key in keys:
            lo, hi, vram, scope = key
            if any(a < hi and lo < b for a, b, _ in reserved):
                continue
            if any(item['vram'] < vram + hi - lo and vram < item['vram'] + item['rom_end'] - item['rom_start']
                   for item in recovered):
                continue
            if any(other != key and ((other[0] < hi and lo < other[1]) or
                   (other[2] < vram + hi - lo and vram < other[2] + other[1] - other[0])) for other in keys):
                continue
            accepted.append(proposals[key])
        if not accepted:
            return recovered
        for item in accepted:
            lo, hi, vram, scope = item['rom_start'], item['rom_end'], item['vram'], item['scope']
            segments.append(Segment(f'scoped_{lo:X}', lo, hi, vram, scope))
            functions.append((lo, hi, vram))
        recovered.extend(accepted)


def inherited_scope(body, segments):
    """A split bank's other discovered bodies use its scope when its mapping selects one scope."""
    lo, hi, vram = body
    delta = vram - lo
    same = [s for s in segments if s.vram - s.rom_start == delta]
    scopes = {s.exclusive_ram_id for s in same}
    if len(scopes) != 1 or not next(iter(scopes)):
        return ''
    scope = next(iter(scopes))
    if any(s.vram < vram + hi - lo and vram < s.vram + s.rom_end - s.rom_start
           and s.exclusive_ram_id != scope for s in segments):
        return ''
    return scope


def separate_runtime_scope(body, segments, runtime_banks, config):
    """Keep an observed bank out of Splat's global span when an overlay lies between them."""
    lo, hi, address = body
    if not any(a <= lo < hi <= b and address - lo == vram - a for a, b, vram in runtime_banks):
        return ''
    raw = config.get('segments', [])
    global_ranges = []
    for index, segment in enumerate(raw):
        if not isinstance(segment, dict) or segment.get('type') != 'code' or segment.get('exclusive_ram_id'):
            continue
        start, vram = segment.get('start'), segment.get('vram')
        if type(start) is not int or type(vram) is not int:
            return ''
        ends = [s[0] if isinstance(s, list) and s else s.get('start') if isinstance(s, dict) else None
                for s in raw[index + 1:]]
        end = next((value for value in ends if type(value) is int), None)
        if end is None:
            return ''
        global_ranges.append((vram, vram + end - start + int(segment.get('bss_size') or 0)))
    if not global_ranges:
        return ''
    low, high = min(a for a, _ in global_ranges), max(b for _, b in global_ranges)
    body_end = address + hi - lo
    if address < high and low < body_end:
        return ''
    if any(s.vram < body_end and address < s.vram + s.rom_end - s.rom_start for s in segments):
        return ''
    expanded_low, expanded_high = min(low, address), max(high, body_end)
    if not any(s.exclusive_ram_id and s.vram < expanded_high and expanded_low < s.vram + s.rom_end - s.rom_start
               for s in segments):
        return ''
    scope = f'runtime_bank_{(address - lo) & 0xFFFFFFFF:08X}'
    if any(s.exclusive_ram_id == scope for s in segments):
        return ''
    return scope
