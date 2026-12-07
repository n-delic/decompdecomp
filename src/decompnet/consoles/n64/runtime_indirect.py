"""Validate code entered through a captured, cartridge-backed indirect call."""

from ...arch.mips_code_recovery import called_extent, leaf_extent
from . import loaded_code


def captured_call(image, ram, pc, registers, callers, *, region=loaded_code._region):
    """Return the closed target and its byte-matched bank, or no finding.

    The breakpoint is on JALR itself, before its delay slot. The caller and
    target must both be byte-identical to uniquely identified cartridge code;
    a RAM pointer or a loaded copy alone does not prove either fact.
    """
    if type(pc) is not int or pc % 4 or not 0x80000400 <= pc < 0x80800000:
        return None
    physical = pc & 0x1fffffff
    if physical + 8 > len(ram):
        return None
    word = int.from_bytes(ram[physical:physical+4], 'big')
    source, destination = (word >> 21) & 31, (word >> 11) & 31
    if (word >> 26 or word & 63 != 9 or word & 0x001f07c0 or destination != 31
            or source in (0, 31) or source >= len(registers)):
        return None
    owners = []
    for lo, hi, address in callers:
        if not (0 <= lo < hi <= len(image) and address <= pc and pc+8 <= address+hi-lo):
            continue
        offset = address & 0x1fffffff
        if offset + hi-lo <= len(ram) and ram[offset:offset+hi-lo] == image[lo:hi]:
            owners.append((lo, hi, address))
    if len(set(owners)) != 1:
        return None
    target = registers[source] & 0xffffffff
    if target % 4 or not 0x80000400 <= target < 0x80800000:
        return None
    bank = region(image, ram, target)
    if bank is None:
        return None
    lo, hi, base = bank
    start = lo+target-base
    ranges = [dict(rom_start=lo, rom_end=hi, vram=base)]
    size = (called_extent(image, start, hi, target, cpu='vr4300', table_ranges=ranges, max_lead=16)
            or leaf_extent(image, start, hi, target, cpu='vr4300', table_ranges=ranges))
    offset = target & 0x1fffffff
    if not size or offset+size > len(ram) or image[start:start+size] != ram[offset:offset+size]:
        return None
    return dict(body=(start, start+size, target), bank=bank, caller=owners[0], call_site=pc)


def resident_callees(image, ram, body, functions):
    """Identify direct callees whose complete known bodies coexist in this capture.

    Multiple possible owners, changed code, or a call into an unknown body give
    no verdict. Co-residence is evidence about this capture, not a guarantee
    that the same banks are loaded together in every scene.
    """
    from ...arch.mips_references import references

    start, end, address = body
    offset = address & 0x1fffffff
    if (not 0 <= start < end <= len(image) or offset+end-start > len(ram)
            or ram[offset:offset+end-start] != image[start:end]):
        return []
    result = []
    for target, _, kind in references(image, start, end, address):
        if kind != 'call':
            continue
        matches = set()
        for lo, hi, vram in functions:
            if target != vram or not 0 <= lo < hi <= len(image):
                continue
            at = target & 0x1fffffff
            if at+hi-lo <= len(ram) and ram[at:at+hi-lo] == image[lo:hi]:
                matches.add((lo, hi, vram))
        if len(matches) == 1:
            result.append(next(iter(matches)))
    return sorted(set(result))


def call_sites(image, functions, *, check=lambda: None, progress=lambda _: None):
    """Find every traceable indirect call and retain all possible ROM owners.

    An address may name code in more than one overlay. The later capture must
    identify its caller from bytes, not from this static list alone.
    """
    from ...arch.mips_indirect import calls

    functions = list(functions)
    traced, incomplete = calls(image, functions, 'big', full_scan=True, check=check, progress=progress)
    owners = {}
    for row in functions:
        check()
        lo, size, vram = row.get('rom'), row.get('size'), row.get('vram')
        if (type(lo) is int and type(size) is int and type(vram) is int and lo >= 0 and size > 0
                and lo+size <= len(image)):
            owners.setdefault(row.get('name'), set()).add((lo, lo+size, vram))
    sites = {}
    for call in traced:
        check()
        pc = call.get('address')
        if type(pc) is not int or pc % 4:
            continue
        for lo, hi, vram in owners.get(call.get('function'), ()):
            if vram <= pc and pc+8 <= vram+hi-lo:
                sites.setdefault(pc, set()).add((lo, hi, vram))
    return {pc: sorted(rows) for pc, rows in sorted(sites.items())}, incomplete


def _watch_ranges(ram, ranges):
    """Exact aligned RAM ranges whose changes can alter a recorded finding."""
    merged = []
    for address, size in ranges:
        start = address & 0x1fffffff
        end = start + size
        if size <= 0 or start >= len(ram) or end > len(ram):
            continue
        start &= ~3
        end = (end+3) & ~3
        if end > len(ram):
            continue
        merged.append((start, end))
    result = []
    for start, end in sorted(merged):
        if result and start <= result[-1][1]:
            result[-1] = (result[-1][0], max(end, result[-1][1]))
        else:
            result.append((start, end))
    return [(start, end-start) for start, end in result]


def _negative_watches(image, ram, pc, target, ranges, *, region=loaded_code._region):
    """Cache a failed capture only while every input to its verdict is unchanged.

    _region rejects a missing, non-code or non-unique 128-byte head without
    reading beyond that head. If it finds a bank, its complete matched extent
    and the first mismatch on each side determine every later boundary and
    jump-table check. The PC and all possible caller/known-target bytes remain
    watched too; the frontend's cache key contains the actual target value.
    """
    watches = list(ranges) + [(pc, 8)]
    physical = target & 0x1fffffff
    if target % 4 or not 0x80000400 <= target < 0x80800000:
        return _watch_ranges(ram, watches)
    if physical+loaded_code.CHUNK > len(ram):
        return _watch_ranges(ram, watches)  # This target cannot acquire a full head in this RAM size.
    bank = region(image, ram, target)
    if bank is None:
        watches.append((target, loaded_code.CHUNK))
    else:
        lo, hi, base = bank
        begin = max(0x80000000, base-16)
        end = min(0x80000000+len(ram), base+hi-lo+16)
        watches.append((begin, end-begin))
    return _watch_ranges(ram, watches)


def observe(rom_path, image, functions, log=print, *, scenarios=None):
    """Stream calls from every traceable site; keep only validated new bodies.

    Scenarios describe finite observations, not proof about unvisited scenes.
    The result records whether each emulator run completed so callers can report
    incomplete evidence rather than treating a timeout as a negative finding.
    """
    from collections import defaultdict
    from functools import lru_cache

    from . import emulator, loaded_code

    check = getattr(log, 'check_cancel', lambda: None)
    progress = getattr(log, 'progress', lambda _: None)
    cancel = getattr(log, 'cancel_event', None)
    functions = list(functions)
    # Only the head's location in the immutable image is cached. The bank's
    # bounds and code checks must still be read from each current RAM capture.
    @lru_cache(maxsize=4096)
    def find_head(head):
        at = image.find(head)
        return at if at >= 0x1000 and image.find(head, at+1) < 0 else None

    def region(image, ram, target):
        return loaded_code._region(image, ram, target, find_head=find_head)

    sites, incomplete = call_sites(image, functions, check=check, progress=progress)
    if not sites:
        return dict(observations=[], complete=not incomplete)
    known = defaultdict(list)
    for row in functions:
        lo, size, address = row.get('rom'), row.get('size'), row.get('vram')
        if (type(lo) is int and type(size) is int and type(address) is int
                and 0 <= lo < lo+size <= len(image)):
            known[address].append((lo, lo+size, address))
    all_functions = [entry for entries in known.values() for entry in entries]
    addresses = sorted(sites)
    # The frontend and OS have finite breakpoint and environment sizes; pages
    # cover every site, rather than dropping sites after the first page.
    pages = [addresses[index:index+4096] for index in range(0, len(addresses), 4096)]
    scenarios = scenarios if scenarios is not None else [(1800, loaded_code.inputs(1800), 0), (6000, '', 0)]
    found = {}
    total = len(pages)*len(scenarios)
    for number, (page, (vis, inputs, start)) in enumerate((page, scenario) for scenario in scenarios for page in pages):
        check()
        last_progress = -1
        progress(dict(phase=f'Observing indirect calls ({number+1}/{total})', done=0, total=vis))

        def captured(pc, vi, registers, ram, *, _number=number, _vis=vis):
            nonlocal last_progress
            check()
            if vi//120 != last_progress:
                last_progress = vi//120
                progress(dict(phase=f'Observing indirect calls ({_number+1}/{total})', done=min(vi, _vis), total=_vis))
            at = pc & 0x1fffffff
            if pc not in sites or at+4 > len(ram):
                return
            word = int.from_bytes(ram[at:at+4], 'big')
            register = (word >> 21) & 31
            target = registers[register] & 0xffffffff
            physical = target & 0x1fffffff
            watches = [(address, hi-lo) for lo, hi, address in sites[pc]]
            watches += [(address, hi-lo) for lo, hi, address in known.get(target, ())]
            if any(physical+hi-lo <= len(ram) and ram[physical:physical+hi-lo] == image[lo:hi]
                   for lo, hi, _ in known.get(target, ())):
                return _watch_ranges(ram, watches)
            result = captured_call(image, ram, pc, registers, sites[pc], region=region)
            if result is None:
                return _negative_watches(image, ram, pc, target, watches, region=region)
            co_resident = resident_callees(image, ram, result['body'], all_functions)
            key = (result['body'], result['bank'], result['caller'], pc, tuple(co_resident))
            found.setdefault(key, dict(**result, co_resident=co_resident, retrace=vi))
            lo, hi, base = result['bank']
            # The first unequal word on each side determines _region's bounds.
            bank_start = max(0x80000000, base-16)
            bank_end = min(0x80000000+len(ram), base+hi-lo+16)
            watches.append((bank_start, bank_end-bank_start))
            from ...arch.mips_references import references
            for destination, _, kind in references(image, *result['body']):
                if kind == 'call':
                    watches.extend((address, end-start) for start, end, address in known.get(destination, ()))
            return _watch_ranges(ram, watches)

        def advancing(vi, *, _number=number, _vis=vis):
            progress(dict(phase=f'Observing indirect calls ({_number+1}/{total})', done=min(vi, _vis), total=_vis))

        try:
            run, _ = emulator.run_for_observation(
                rom_path, vis, log=log, inputs=inputs, breaks=page, report_from=start, on_call=captured,
                on_call_progress=advancing, timeout=900,
                stop=cancel.is_set if cancel is not None else lambda: False)
        except emulator.EmulatorError as error:
            check()
            log(f'Indirect-call observation was unavailable: {error}')
            incomplete = True
            continue
        check()
        if run.timed_out or run.vis < vis:
            log(f'Indirect-call observation stopped at retrace {run.vis}; later states remain unchecked.')
            incomplete = True
        progress(dict(phase=f'Observing indirect calls ({number+1}/{total})', done=min(run.vis, vis), total=vis))
    return dict(observations=list(found.values()), complete=not incomplete)


def scope_plan(bank, segments, config):
    """Plan one scope for a captured bank's connected existing overlay slots.

    This only plans metadata. The caller must stage the full split and retain
    every existing entry before applying it. Resident or BSS-bearing mappings
    cannot be moved on this evidence and leave the bank for review.
    """
    if (not isinstance(bank, (tuple, list)) or len(bank) != 3 or any(type(x) is not int for x in bank)
            or not 0 <= bank[0] < bank[1] or bank[2] < 0 or any(x % 4 for x in bank)):
        return None
    lo, hi, vram = bank
    if vram + hi-lo > 0x100000000:
        return None
    segments = list(segments)
    def overlaps(a, b):
        return a[0] < b[1] and b[0] < a[1]
    def interval(segment):
        return segment.vram, segment.vram+segment.rom_end-segment.rom_start
    selected = [segment for segment in segments if overlaps((vram, vram+hi-lo), interval(segment))]
    if not selected or any(not segment.exclusive_ram_id for segment in selected):
        return None
    scopes = {segment.exclusive_ram_id for segment in selected}
    while True:
        members = [segment for segment in segments if segment.exclusive_ram_id in scopes]
        neighbours = [segment for segment in segments if any(overlaps(interval(segment), interval(other))
                                                             for other in members)]
        if any(not segment.exclusive_ram_id for segment in neighbours):
            return None
        expanded = scopes | {segment.exclusive_ram_id for segment in neighbours}
        if expanded == scopes:
            break
        scopes = expanded
    raw = config.get('segments', [])
    members = [segment for segment in segments if segment.exclusive_ram_id in scopes]
    if any(isinstance(item, dict) and item.get('exclusive_ram_id') in scopes
           and item.get('start') not in {segment.rom_start for segment in members} for item in raw):
        return None
    for segment in members:
        matches = [item for item in raw if isinstance(item, dict) and item.get('start') == segment.rom_start]
        if len(matches) != 1 or not matches[0].get('name') or matches[0].get('bss_size'):
            return None
        if any(isinstance(sub, dict) and sub.get('type') == 'bss'
               or isinstance(sub, list) and len(sub) > 1 and sub[1] == 'bss'
               for sub in matches[0].get('subsegments', ())):
            return None
    canonical = min(scopes)
    return dict(scope=canonical, changes={segment.rom_start: (segment.exclusive_ram_id, canonical)
                                          for segment in members if segment.exclusive_ram_id != canonical})


def apply_scope_plan(config, plan):
    """Apply a previously checked plan only while all original scope IDs agree."""
    changes = plan.get('changes', {})
    found = {}
    for segment in config.get('segments', []):
        if not isinstance(segment, dict) or segment.get('start') not in changes:
            continue
        start = segment['start']
        if start in found or segment.get('exclusive_ram_id', '') != changes[start][0]:
            raise ValueError('The existing overlay scope changed during the search.')
        found[start] = segment
    if set(found) != set(changes):
        raise ValueError('The existing overlay scope changed during the search.')
    for start, segment in found.items():
        segment['exclusive_ram_id'] = changes[start][1]


def validated_observations(image, observations, known):
    """Recheck static identities of evidence produced by this process's capture.

    Execution itself is established by the live capture; these checks prevent
    stale candidate metadata from changing a different split or image.
    """
    known = set(known)
    result = []
    for item in observations:
        if not isinstance(item, dict):
            continue
        try:
            body, bank, caller = (tuple(item[key]) for key in ('body', 'bank', 'caller'))
            pc = item['call_site']
        except (KeyError, TypeError):
            continue
        if (len(body) != 3 or len(bank) != 3 or len(caller) != 3 or type(pc) is not int
                or any(type(x) is not int for x in (*body, *bank, *caller)) or caller not in known):
            continue
        lo, hi, address = body
        start, end, base = bank
        source, source_end, source_vram = caller
        if (not 0 <= start <= lo < hi <= end <= len(image) or lo % 4 or hi % 4 or address % 4
                or address-lo != base-start or any(x % 4 for x in (start, end, base))
                or not 0 <= source < source_end <= len(image) or source % 4 or source_end % 4
                or not 0x80000400 <= address < address+hi-lo <= 0x80800000
                or not source_vram <= pc or pc+8 > source_vram+source_end-source or pc % 4):
            continue
        at = source + pc-source_vram
        if not 0 <= at <= len(image)-8:
            continue
        word = int.from_bytes(image[at:at+4], 'big')
        if (word >> 26 or word & 63 != 9 or word & 0x001f07c0 or (word >> 11) & 31 != 31
                or (word >> 21) & 31 in (0, 31)):
            continue
        prefix = image[lo:lo+128]
        if len(prefix) != 128 or image.find(prefix) != lo or image.find(prefix, lo+1) >= 0:
            continue
        table = [dict(rom_start=start, rom_end=end, vram=base)]
        size = (called_extent(image, lo, end, address, cpu='vr4300', table_ranges=table, max_lead=16)
                or leaf_extent(image, lo, end, address, cpu='vr4300', table_ranges=table))
        if size == hi-lo:
            result.append(item)
    return result
