"""Separate a TLB boot stub from code splat mistakenly placed at the boot address."""
import collections
import re
import struct
from pathlib import Path

import yaml

from ...arch.mips import JR_RA, is_frame, jal_targets
from ...rom.split import segments_from_config_data

MIN_CALLED_FRAMES = 8
MAPPING_ADVANTAGE = 4
MAX_BOOT_BYTES = 0x1000
TLBWI = 0x42000002


def recover(config: Path, rom: bytes, found, log=print) -> bool:
    """Require an established mapping, independent calls and a complete boot return before splitting.

    A cartridge's initial main range can still contain its TLB setup. Treating that entire
    range as boot-address code hid hundreds of compiled functions behind one assembly entry.
    This only revisits splat's simple main-after-entry layout, never an explicit data/BSS layout.
    """
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    segments = segments_from_config_data(cfg)
    entry = next((s for s in segments if s.name == 'entry'), None)
    main = next((s for s in segments if s.name == 'main'), None)
    if entry is None or main is None or not (0x1000 <= entry.rom_start < main.rom_start < 0x2000):
        return False
    raw = next(s for s in cfg['segments'] if isinstance(s, dict) and s.get('name') == 'main')
    old_mapping = main.vram - main.rom_start
    if (raw.get('follows_vram') != 'entry' or entry.vram - entry.rom_start != old_mapping
            or raw.get('bss_size') or raw.get('subsegments') != [[main.rom_start, 'c', 'main']]
            or not (0 <= main.rom_start < main.rom_end <= len(rom)) or (main.rom_end-main.rom_start) % 4):
        return False
    words = struct.unpack(f'>{(main.rom_end-main.rom_start)//4}I', rom[main.rom_start:main.rom_end])
    frames = {main.rom_start+i*4 for i,w in enumerate(words) if is_frame(w)}
    calls = set(jal_targets(words, main.vram))
    mappings = {v-s for s,_,v in found}
    mappings.update(s.vram-s.rom_start for s in segments if s.name not in ('entry','main'))
    scores = collections.Counter({mapping: sum(at+mapping in calls for at in frames)
                                  for mapping in mappings | {old_mapping}})
    ranked = scores.most_common()
    if not ranked:
        return False
    mapping, hits = ranked[0]
    if (mapping == old_mapping or hits < MIN_CALLED_FRAMES
            or hits < MAPPING_ADVANTAGE * max(1, scores[old_mapping])
            or len(ranked) > 1 and hits < MAPPING_ADVANTAGE * max(1, ranked[1][1])):
        return False
    called = sorted(t-mapping for t in calls if main.rom_start <= t-mapping < main.rom_end)
    if not called:
        return False
    start = called[0]
    index = (start-main.rom_start)//4
    # The first new entry must follow the stub's return and delay slot, without
    # unexplained intervening bytes. Earlier frameless entries are not discarded.
    if (start not in frames or start-entry.rom_start > MAX_BOOT_BYTES
            or index < 2 or words[index-2] != JR_RA
            or TLBWI not in words[:index] or any(is_frame(w) for w in words[:index])):
        return False
    vram = start+mapping
    end_vram = main.rom_end+mapping
    other_ranges = [(s.vram,s.vram+s.rom_end-s.rom_start) for s in segments if s.name != 'main']
    other_ranges += [(main.vram,main.vram+start-main.rom_start)]
    other_ranges += [(v,v+en-st) for st,en,v in found]
    if any(lo < end_vram and vram < hi for lo,hi in other_ranges):
        return False
    name = f'code_{vram:08X}'
    new = {'name':name,'type':'code','start':start,'vram':vram,'subsegments':[[start,'c',name]]}
    cfg['segments'].insert(cfg['segments'].index(raw)+1,new)
    config.write_text(yaml.safe_dump(cfg,sort_keys=False,default_flow_style=None),encoding='utf-8')
    log(f'Separated TLB boot code from {main.rom_end-start} bytes at 0x{vram:08X}; '
        f'{hits} distinct calls agree with the later code mapping.')
    return True


def _cp0_trap(cfg, rom, at, vram, call, padding, callers):
    """A startup trap and zero before a separate CP0 helper, with no outside entry."""
    if not (not padding and vram not in callers and vram+4 not in callers and at+24 <= len(rom)
            and tuple(struct.unpack_from('>4I', rom, at+8)) == (0x40849000, 0x40809800, 0x03e00008, 0)
            and vram+24 <= ((vram-4) & 0xf0000000) | ((call & 0x3ffffff) << 2) < vram+0x100
            and all(struct.pack('>I', address) not in rom for address in (vram, vram+4))):
        return False
    from ...arch.mips_references import references

    return not any(target in (vram, vram+4) for segment in segments_from_config_data(cfg)
                   if 0 <= segment.rom_start < segment.rom_end <= len(rom)
                   for target, _, _ in references(rom,segment.rom_start,segment.rom_end,segment.vram))


def _rsp_trap(cfg, rom, at, vram, call, padding, callers):
    """A terminal boot trap immediately before a verified RSP graphics program."""
    from .rsp_prefix import graphics_spans

    # A stale partial-store word can also fill the slot before the verified
    # graphics bootstrap. Neither word may be an independently entered CPU
    # instruction; the checks below retain calls, branches and pointers.
    if (padding >> 26 not in (0x23, 0x2a) or not (padding >> 16) & 31 or vram in callers or vram+4 in callers
            or any(struct.pack('>I', address) in rom for address in (vram, vram+4))
            or not any(start == at+8 for start, _ in graphics_spans(rom))):
        return False
    from ...arch.mips_references import references

    return not any(target in (vram, vram+4) for segment in segments_from_config_data(cfg)
                   if 0 <= segment.rom_start < segment.rom_end <= len(rom)
                   for target, _, _ in references(rom,segment.rom_start,segment.rom_end,segment.vram))


def _table_trap(cfg, rom, at, vram, padding, callers, found=()):
    """A terminal trap before a bounded code-pointer table and printable data."""
    from ...arch.mips_references import references

    if (padding or vram in callers or vram+4 in callers
            or any(struct.pack('>I', address) in rom for address in (vram, vram+4))):
        return False
    segments = [s for s in segments_from_config_data(cfg) if 0 <= s.rom_start < s.rom_end <= len(rom)]
    mappings = [(s.rom_start, s.rom_end, s.vram) for s in segments]
    mappings += [(lo, hi, base) for lo, hi, base in found if 0 <= lo < hi <= len(rom)]
    at_table = at + 8
    pointers = []
    while at_table + 4 <= len(rom) and len(pointers) < 64:
        value = struct.unpack_from('>I', rom, at_table)[0]
        if value & 3 or not any(base <= value < base + hi - lo for lo, hi, base in mappings):
            break
        pointers.append(value)
        at_table += 4
    if len(pointers) < 4 or len(set(pointers)) < 3:
        return False
    end = rom.find(b'\0', at_table, min(len(rom), at_table + 128))
    if end < at_table + 8 or not all(32 <= b < 127 for b in rom[at_table:end]):
        return False
    return not any(target in (vram, vram+4) for lo, hi, base in mappings
                   for target, _, _ in references(rom, lo, hi, base))


def preserved_startup_trap(cfg, rom, offset, vram, size):
    """Whether an old standalone trap is now part of the proven startup stub."""
    entries = {s.get('name'):s for s in cfg['segments'] if isinstance(s, dict)}
    entry, main = entries.get('entry'), entries.get('main')
    if (size not in (4,8) or not entry or not main or main.get('start') != offset+8
            or main.get('follows_vram') != 'entry' or entry.get('subsegments') != [[entry.get('start'),'hasm']]
            or entry.get('vram',0)-entry.get('start',0) != vram-offset or offset < entry['start']+8
            or offset+8 > len(rom)):
        return False
    call, delay, trap, padding = struct.unpack_from('>4I',rom,offset-8)
    if call >> 26 != 3 or delay or trap & 0xfc00003f != 0xd:
        return False
    words = [word for word, in struct.iter_unpack('>I',rom[entry['start']:offset])]
    callers = set(jal_targets(words,entry['vram']))
    return (size == 4 and (_cp0_trap(cfg,rom,offset,vram,call,padding,callers)
                           or _table_trap(cfg,rom,offset,vram,padding,callers))
            or size == 8 and _rsp_trap(cfg,rom,offset,vram,call,padding,callers))


def extend_startup_trap(config: Path, rom: bytes, log=print, *, found=()) -> bool:
    """Keep a break after the boot stub's final call in handwritten startup."""
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    by_name = {s.get('name'):s for s in cfg['segments'] if isinstance(s, dict)}
    entry, main = by_name.get('entry'), by_name.get('main')
    if not entry or not main or main.get('follows_vram') != 'entry':
        return False
    lo, at = entry['start'], main['start']
    if (not 0x1000 <= lo < at-8 < at+8 < min(0x2000,len(rom))
            or entry.get('subsegments') != [[lo,'hasm']] or main.get('subsegments') != [[at,'c','main']]
            or entry['vram']-lo != main['vram']-at):
        return False
    call, delay, trap, padding = struct.unpack_from('>4I', rom, at-8)
    vram = main['vram']
    entry_words = [word for word, in struct.iter_unpack('>I',rom[lo:at])]
    callers = set(jal_targets(entry_words,entry['vram']))
    if call >> 26 != 3 or delay or trap & 0xfc00003f != 0xd or vram in callers:
        return False
    if not padding and vram + 8 in callers and vram + 4 not in callers:
        skip = 8
    elif _cp0_trap(cfg,rom,at,vram,call,padding,callers):
        # The startup call returns to a trap and zero before a complete CP0
        # helper. Preserve the helper at its own entry, not inside startup.
        skip = 8
    elif _table_trap(cfg,rom,at,vram,padding,callers,found):
        # The next bytes are a code-pointer table and printable data, not another entry.
        skip = 8
    elif _rsp_trap(cfg,rom,at,vram,call,padding,callers):
        # A lone word after the terminal trap precedes the RSP bootstrap;
        # neither word is a callable CPU function.
        skip = 8
    elif not padding and vram + 4 not in callers:
        # A startup call can return to a trap followed immediately by RSP audio rather than another CPU entry.
        # Only the independently verified bootstrap plus vector program establishes that the next bytes are RSP.
        from .rsp_prefix import audio_spans

        if not any(start == at + 8 for start, _ in audio_spans(rom)):
            return False
        skip = 8
    elif (all(32 <= byte < 127 for byte in rom[at+4:at+8])
          and vram+8 in callers and vram+4 not in callers
          and ((vram-4) & 0xf0000000) | ((call & 0x3ffffff) << 2) == vram+8
          and is_frame(struct.unpack_from('>I', rom, at+8)[0])):
        # A printable descriptor follows the terminal trap, before its called frame.
        skip = 8
    elif (padding >> 26 == 15 and (padding >> 16) & 31 and vram + 4 not in callers
          and any(vram + 4 < target < vram + 0x100 for target in callers)):
        # A separate helper immediately follows the trap; keep its first instruction.
        skip = 4
    else:
        return False
    main.update(start=at+skip,vram=vram+skip,subsegments=[[at+skip,'c','main']])
    config.write_text(yaml.safe_dump(cfg,sort_keys=False,default_flow_style=None),encoding='utf-8')
    log('Kept the trap after the startup call in the boot assembly.')
    return True


def extend_startup_trap_nop(config: Path, rom: bytes, log=print, *, found=()) -> bool:
    """Keep a trap's following NOP in boot code before a run of return stubs.

    A debugger or exception handler could resume after BREAK, so retain the
    original instruction in the boot assembly instead of classifying it as
    unreachable padding or a separate function.
    """
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    if not _extend_startup_trap_nop(cfg, rom, found):
        return False
    config.write_text(yaml.safe_dump(cfg, sort_keys=False, default_flow_style=None), encoding='utf-8')
    log('Kept the post-trap instruction in the boot assembly before the return stubs.')
    return True


def _extend_startup_trap_nop(cfg, rom, found=()):
    from ...arch.mips_references import references

    layout = segments_from_config_data(cfg)
    entry = next((segment for segment in layout if segment.name == 'entry'), None)
    main = next((segment for segment in layout if segment.name == 'main'), None)
    if entry is None or main is None or entry.rom_end != main.rom_start:
        return False
    by_name = {row.get('name'): row for row in cfg['segments'] if isinstance(row, dict)}
    raw_entry, raw_main = by_name['entry'], by_name['main']
    lo, at, address = entry.rom_start, main.rom_start, main.vram
    if (not 0x1000 <= lo < at-12 < at+36 <= min(0x2000, len(rom))
            or raw_entry.get('subsegments') != [[lo, 'hasm']]
            or raw_main.get('subsegments') != [[at, 'c', 'main']]
            or raw_main.get('follows_vram') != 'entry' or raw_main.get('bss_size')
            or entry.vram-lo != address-at or (address+4) % 16):
        return False
    call, delay, trap, nop = struct.unpack_from('>4I', rom, at-12)
    if (call >> 26 != 3 or delay or trap & 0xfc00003f != 0x0d or nop
            or rom[at+4:at+36] != struct.pack('>8I', *([JR_RA, 0]*4))):
        return False
    # A separately named pointer or direct/materialized target still needs its
    # own entry. Scan independently discovered mappings too, including bytes
    # the first split did not make into functions.
    needle = address.to_bytes(4, 'big')
    if any(match.start() % 4 == 0 for match in re.finditer(re.escape(needle), rom)):
        return False
    mappings = {(segment.rom_start, segment.rom_end, segment.vram) for segment in layout}
    mappings.update((start, end, vram) for start, end, vram, *_ in found)
    if any(vram <= address < vram+end-start and vram-start != address-at
           for start, end, vram, *_ in found):
        return False
    if any(target == address for start, end, vram in mappings if 0 <= start < end <= len(rom)
           for target, _, _ in references(rom, start, end, vram)):
        return False
    if any(segment is not entry and segment is not main and segment.contains(address, 4) for segment in layout):
        return False
    raw_main.update(start=at+4, vram=address+4, subsegments=[[at+4, 'c', 'main']])
    return True


def preserved_startup_trap_nop(cfg, rom, offset, vram, size):
    """Recheck the boot proof before archiving a superseded standalone entry."""
    import copy

    if size != 4:
        return False
    candidate = copy.deepcopy(cfg)
    entries = {s.get('name'): s for s in candidate['segments'] if isinstance(s, dict)}
    main = entries.get('main')
    if not main or main.get('start') != offset + 4 or main.get('vram') != vram + 4:
        return False
    subsegments = main.get('subsegments') or []
    if not subsegments or subsegments[0] != [offset + 4, 'c', 'main']:
        return False
    main.update(start=offset, vram=vram, subsegments=[[offset, 'c', 'main']])
    return _extend_startup_trap_nop(candidate, rom)


def extend_startup_descriptor(config: Path, rom: bytes, log=print) -> bool:
    """Keep a printable word after a terminal trap with the boot assembly."""
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    by_name = {row.get('name'): row for row in cfg['segments'] if isinstance(row, dict)}
    entry, main = by_name.get('entry'), by_name.get('main')
    if not entry or not main or main.get('follows_vram') != 'entry':
        return False
    lo, at, vram = entry['start'], main['start'], main['vram']
    if (not 0x1000 <= lo < at-12 < at+8 < min(0x2000,len(rom))
            or entry.get('subsegments') != [[lo,'hasm']] or main.get('subsegments') != [[at,'c','main']]
            or entry['vram']-lo != vram-at or not all(32 <= byte < 127 for byte in rom[at:at+4])):
        return False
    call, delay, trap = struct.unpack_from('>3I', rom, at-12)
    target = ((vram-12) & 0xf0000000) | ((call & 0x3ffffff) << 2)
    if (call >> 26 != 3 or delay or trap & 0xfc00003f != 0xd or target != vram+4
            or not is_frame(struct.unpack_from('>I',rom,at+4)[0])
            or vram.to_bytes(4,'big') in rom):
        return False
    callers = set(jal_targets((word for word, in struct.iter_unpack('>I',rom[lo:at])),entry['vram']))
    if vram in callers or vram+4 not in callers:
        return False
    # Do not hide an independently entered word, including a branch into it.
    for pos in range(lo, min(len(rom), 0x10000)-3, 4):
        word = struct.unpack_from('>I',rom,pos)[0]
        opcode, pc = word >> 26, entry['vram'] + pos-lo
        if opcode in (2,3):
            destination = ((pc+4) & 0xf0000000) | ((word & 0x3ffffff) << 2)
        elif opcode in (1,4,5,6,7,20,21,22,23) or opcode == 17 and (word >> 21) & 31 == 8:
            delta = word & 0xffff
            destination = pc+4+(delta-0x10000 if delta & 0x8000 else delta)*4
        else:
            continue
        if destination == vram:
            return False
    main.update(start=at+4,vram=vram+4,subsegments=[[at+4,'c','main']])
    config.write_text(yaml.safe_dump(cfg,sort_keys=False,default_flow_style=None),encoding='utf-8')
    log('Kept the descriptor after the startup trap in boot assembly.')
    return True


def extend_startup_data(config: Path, rom: bytes, log=print, *, found=()) -> bool:
    """Keep the terminator of a boot data string on the data side of the split."""
    from ...arch.mips_code_recovery import called_extent

    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    layout = segments_from_config_data(cfg)
    entry = next((segment for segment in layout if segment.name == 'entry'), None)
    main = next((segment for segment in layout if segment.name == 'main'), None)
    if entry is None or main is None or entry.rom_end != main.rom_start:
        return False
    raw_entry, raw_main = (next(row for row in cfg['segments']
                               if isinstance(row, dict) and row.get('name') == name) for name in ('entry', 'main'))
    at, end, address = main.rom_start, main.rom_end, main.vram
    data = raw_entry.get('subsegments', [])[-1:]
    if (not 0x1000 < at < 0x2000 or (address+4)%16 or end > len(rom)
            or raw_main.get('follows_vram') != 'entry' or raw_main.get('subsegments') != [[at, 'c', 'main']]
            or not data or not isinstance(data[0], list) or data[0][1:2] != ['data']
            or not entry.rom_start < data[0][0] <= at-4 or (data[0][0]-entry.rom_start) % 4
            or entry.vram-entry.rom_start != address-at):
        return False
    targets = set(jal_targets((word for word, in struct.iter_unpack('>I', rom[at:end])), address))
    entry_end = data[0][0]
    entry_targets = set(jal_targets((word for word, in struct.iter_unpack(
        '>I', rom[entry.rom_start:entry_end])), entry.vram))
    trailing = rom[at:at+4]
    terminated = bool(re.fullmatch(rb'[A-Za-z]{3}\x00', trailing))
    # Some boot descriptors terminate at the start of this word and have
    # three more printable bytes before the aligned, directly called frame.
    prefixed = (rom[at-4:at-3] == b'\0' and all(32 <= byte < 127 for byte in rom[at-8:at-4] + rom[at-3:at+4])
                and at-entry_end >= 8
                and address+4 in entry_targets)
    if not (terminated or prefixed) or address in targets | entry_targets or address+4 not in targets | entry_targets:
        return False
    if not called_extent(rom, at+4, end, address+4, cpu='vr4300'):
        return False
    mappings = [(segment.rom_start, segment.rom_end, segment.vram) for segment in layout]
    mappings.extend(found)
    needle = address.to_bytes(4, 'big')
    offset = rom.find(needle)
    while offset >= 0:
        # A byte sequence straddling instructions in an independently called,
        # closed function is not an address word. All other occurrences remain
        # possible data pointers and protect the original boundary.
        explained = False
        if prefixed:
            for lo, hi, vram in mappings:
                if not (0 <= lo <= offset and offset+4 <= hi <= len(rom) and (offset-lo) % 4):
                    continue
                code = rom[lo:hi]
                if len(code) % 4:
                    continue
                calls = set(jal_targets((word for word, in struct.iter_unpack('>I', code)), vram))
                for target in calls:
                    start = lo + target - vram
                    if not max(lo, offset-4096) <= start <= offset-4 or start % 4:
                        continue
                    if not is_frame(struct.unpack_from('>I', rom, start)[0]):
                        continue
                    size = called_extent(rom, start, hi, target, cpu='vr4300')
                    if size and start+size >= offset+4:
                        explained = True
                        break
                if explained:
                    break
        if not explained:
            return False
        offset = rom.find(needle, offset+1)
    if prefixed:
        from ...arch.mips_references import references

        if any(target == address for lo, hi, vram in mappings if 0 <= lo < hi <= len(rom)
               for target, _, _ in references(rom, lo, hi, vram)):
            return False
    raw_main.update(start=at+4, vram=address+4, subsegments=[[at+4, 'c', 'main']])
    config.write_text(yaml.safe_dump(cfg, sort_keys=False, default_flow_style=None), encoding='utf-8')
    log('Kept the boot data string before the first called frame.')
    return True


_VERSION_DATE = re.compile(rb'Version date +[0-9]{1,2}/[0-9]{1,2}/[0-9]{2,4} +[0-9]{2}:[0-9]{2}:[0-9]{2}\0')


def mark_boot_version(config: Path, rom: bytes, log=print) -> bool:
    """Keep a version stamp after the startup trap out of the function list."""
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    by_name = {row.get('name'):row for row in cfg['segments'] if isinstance(row, dict)}
    entry, raw_main = by_name.get('entry'), by_name.get('main')
    if not entry or not raw_main or raw_main.get('follows_vram') != 'entry':
        return False
    main = next((segment for segment in segments_from_config_data(cfg) if segment.name == 'main'), None)
    if (main is None or not 0x100c <= main.rom_start < main.rom_end < 0x2000
            or raw_main.get('subsegments') != [[main.rom_start,'c','main']]
            or entry.get('subsegments') != [[entry['start'],'hasm']]):
        return False
    at = main.rom_start
    stamp = _VERSION_DATE.match(rom, at, at+64)
    if not stamp or main.rom_end > stamp.end():
        return False
    call, delay, trap = struct.unpack_from('>3I', rom, at-12)
    if call>>26 != 3 or delay or trap&0xfc00003f != 0xd:
        return False
    target = ((main.vram-8)&0xf0000000) | ((call&0x03ffffff)<<2)
    if main.vram <= target < main.vram+main.rom_end-at:
        return False
    raw_main['subsegments'] = [[at,'rodata','boot_version']]
    config.write_text(yaml.safe_dump(cfg,sort_keys=False,default_flow_style=None),encoding='utf-8')
    log('Kept the version stamp following the boot trap in read-only data.')
    return True


MIN_DATA_REFERENCES = 4  # addresses the following code builds into the raw bytes before they count as its data


def map_resident_data(config: Path, rom: bytes, log=print) -> bool:
    """Give the raw bytes between the boot segments and the code an address, as the data segment they are.

    An N64 puzzle game's 0.5 MB of tables (bubble paths, its resource offset table) sit between a 12-byte version
    stamp and its code: one `bin` that `follows_vram: main`, loaded at 0x80000420 and running straight into the code
    at 0x80080F10. With no address, the ROM Explorer showed it as 93 unknown regions and nothing could name a symbol
    there. Each such `bin` becomes a code segment holding one data subsegment when it lies back to back with the
    segment it follows and the code after it at one ROM-to-RAM offset, that code builds addresses into it, and it
    holds no stack frame. 16 of 317 N64 games changed, none with a frame among those bytes.
    """
    from ...arch.mips_references import references

    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    rows = cfg.get('segments', [])
    layout = {segment.name: segment for segment in segments_from_config_data(cfg)}

    def start_of(row):
        return row[0] if isinstance(row, list) else row.get('start') if isinstance(row, dict) else None

    changed = False
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or row.get('type') != 'bin' or 'vram' in row:
            continue
        before = layout.get(row.get('follows_vram'))
        after = next((r for r in rows[i+1:] if start_of(r) is not None), None)
        start = start_of(row)
        if (before is None or not isinstance(start, int) or before.rom_end != start or not isinstance(after, dict)
                or after.get('type') != 'code' or after.get('name') not in layout):
            continue
        code = layout[after['name']]
        vram = before.vram + start - before.rom_start
        if code.vram - code.rom_start != vram - start or code.rom_end > len(rom) or (code.rom_start - start) % 4:
            continue
        # A stack frame there is code the import missed, which data would hide from the function list.
        if any(is_frame(word) for word, in struct.iter_unpack('>I', rom[start:code.rom_start])):
            continue
        hits = sum(vram <= target < code.vram for target, _, _ in references(rom, code.rom_start, code.rom_end,
                                                                              code.vram))
        if hits < MIN_DATA_REFERENCES:
            continue
        name = f'data_{vram:08X}'
        rows[i] = dict(name=name, type='code', start=start, vram=vram, subsegments=[[start, 'data', name]])
        log(f'Gave the {code.rom_start - start:,} bytes before {after["name"]} their address ({vram:#010x}) as data: '
            f'its code builds {hits:,} addresses into them.')
        changed = True
    if changed:
        config.write_text(yaml.safe_dump(cfg, sort_keys=False, default_flow_style=None), encoding='utf-8')
    return changed
