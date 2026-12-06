"""Find independently linked code banks in paged RNC resources."""
import struct
from collections import Counter

from ...arch.mips import is_frame

_MAX_BLOCK = 2*1024*1024
_MAX_EXPANDED = 128*1024*1024
_MAX_PAIRS = 2_000_000
_MAX_GAP = 4096
MANIFEST = 'paged-rnc-code.json'


def linked_base(raw):
    """A unique 16-byte-aligned base needs many distinct internal call/prologue pairs."""
    if len(raw) < 4096 or not 1 <= raw[0] <= 127 or raw[1:4] != bytes(3):
        return None
    words = struct.unpack(f'>{len(raw)//4}I', raw[:len(raw)&~3])
    prologues = [4*i for i, word in enumerate(words) if i >= 4 and is_frame(word)]
    targets = {0x80000000 | ((word & 0x3ffffff) << 2) for word in words if word >> 26 == 3}
    if not prologues or not targets or len(prologues)*len(targets) > _MAX_PAIRS:
        return None
    candidates = Counter()
    for target in targets:
        for offset in prologues:
            base = target-offset
            if base % 16 == 0 and 0x80000400 <= base and base+len(raw) <= 0x80800000:
                candidates[base] += 1
    best = candidates.most_common(2)
    if not best or best[0][1] < 8 or len(best) > 1 and best[0][1] < 2*best[1][1]:
        return None
    return best[0][0]


def discover(image, *, check=lambda: None):
    """Return consecutive numbered banks only when they independently agree on one slot."""
    from decompassets import rnc

    from .code import _looks_like_code

    candidates, pos, expanded = [], 0, 0
    while (pos := image.find(b'RNC\x81', pos)) >= 0:
        start = pos
        pos += 4
        check()
        if start+18 > len(image):
            continue
        size, packed, count = struct.unpack_from('>IIH', image, start+4)
        if not 4096 <= size <= _MAX_BLOCK or not 0 < packed <= _MAX_BLOCK or not 2 <= count <= 2048:
            continue
        low = max(1024, (size+count-1)//count)
        high = min(32768, (size-1)//(count-1))
        matches = []
        for step in range((low+255)//256*256, high+1, 256):
            block = rnc.chunked(image, start, chunk_bytes=step)
            if not block or start+18+2*count+packed > len(image) or block['end'] > start+18+2*count+packed:
                continue
            expanded += size
            if expanded > _MAX_EXPANDED:
                return []
            try:
                raw = rnc.unpack_chunked(image, block, check=check)
            except rnc.RncError:
                continue
            if _looks_like_code(raw[16:]) and (base := linked_base(raw)) is not None:
                matches.append((start, block['end'], raw[0], base, raw))
        if len(matches) == 1:
            candidates.append(matches[0])
    groups, group = [], []
    for entry in candidates:
        if group and not (entry[2] == group[-1][2]+1 and entry[3] == group[-1][3]
                          and 0 <= entry[0]-group[-1][1] <= _MAX_GAP):
            if len(group) >= 3:
                groups.append(group)
            group = []
        group.append(entry)
    if len(group) >= 3:
        groups.append(group)
    return groups


def plan(image, groups, taken, known, *, reserved=(), check=lambda: None):
    """Append each source separately and place only code found within that bank."""
    from ...arch.mips_code_recovery import _lead
    from . import code

    called = set()
    for lo, hi, _ in taken:
        for at in range(lo, hi-3, 4):
            word = int.from_bytes(image[at:at+4], 'big')
            if word >> 26 == 3:
                called.add(0x80000000 | ((word & 0x3ffffff) << 2))
    data, locations = expanded(image, groups)
    ranges = []
    declared = tuple((s.rom_start, s.rom_end, s.vram) for s in known)
    for start, stop, base, scope in locations:
        check()
        if (any(v < base+stop-start and base < v+end-begin for begin, end, v in taken)
                or any(s.vram < base+stop-start and base < s.vram+s.rom_end-s.rom_start for s in known)
                or any(v < base+stop-start and base < end for _, v, end in reserved)
                or any(other != base and other < base+stop-start and base < other+other_stop-other_start
                       for other_start, other_stop, other, _ in locations)):
            return None
        source = [(start, stop & ~3)]
        found = code.find_segments(data, taken, tuple(s.rom_end for s in known),
                                   declared=declared, source_ranges=source, log=lambda *_: None)
        found = code._within_sources(found, source)
        placed = []
        for lo, hi, inferred in found:
            if abs(inferred-(base+lo-start)) > 8:
                continue
            lo = max(lo, start+16)
            if lo < hi:
                placed.append((lo, hi, base+lo-start, scope))
        if not placed:
            return None
        # A resident call into the common slot proves its entry; accept a
        # scheduled straight-line prefix only when it reaches the same frame.
        first = min(range(len(placed)), key=lambda i: placed[i][0])
        lo, hi, _, _ = placed[first]
        entry = start+16
        if (entry < lo <= entry+16 and base+16 in called
                and _lead(data, entry, hi, 'big', 'vr4300', max_lead=16) == lo-entry):
            placed[first] = (entry, hi, base+16, scope)
        ranges.extend(placed)
    return data, ranges, locations


def expanded(image, groups):
    """The original image and every distinct bank, separated by zero padding."""
    work = bytearray(image)
    locations = []
    for group in groups:
        for _, _, _, base, raw in group:
            scope = f'paged_rnc_{base:08x}'
            start = len(work) + (-len(work)%16) + 0x2000
            work.extend(bytes(start-len(work)))
            work.extend(raw)
            locations.append((start, start+len(raw), base, scope))
    work.extend(bytes(-len(work)%16))
    return bytes(work), locations


def verified_pages(original, analysis, classic):
    """Return None for a same-sized but damaged paged analysis image."""
    base = bytearray(original)
    for _, raw in classic:
        base.extend(bytes(-len(base)%16+0x2000))
        base.extend(raw)
    if classic:
        base.extend(bytes(-len(base)%16))
    groups = discover(original)
    if not groups:
        return []
    expected, _ = expanded(bytes(base), groups)
    if len(expected) != len(analysis):
        return []
    if expected != analysis:
        return None
    return [(entry[0], entry[4]) for group in groups for entry in group]


def add_banks(config, cfg, ranges, locations, size):
    """Keep proven code and unclassified bytes in the same scoped bank mapping."""
    import yaml

    def start_of(segment):
        return segment[0] if isinstance(segment, list) else segment.get('start')

    terminal = cfg['segments'][-1] if cfg['segments'] else None
    old_end = terminal[0] if isinstance(terminal, list) and len(terminal) == 1 else None
    segments = cfg['segments'][:-1] if old_end is not None else list(cfg['segments'])
    if (isinstance(old_end, int) and locations and old_end < locations[0][0]
            and not any(start_of(segment) == old_end for segment in segments)):
        segments.append(dict(type='bin', start=old_end))
    for start, stop, base, scope in locations:
        end = stop & ~3
        pieces = sorted((lo, hi) for lo, hi, _, _ in ranges if start <= lo < hi <= end)
        if not pieces or any(a[1] > b[0] for a, b in zip(pieces, pieces[1:])):
            raise ValueError('Paged code banks have conflicting source ranges')
        name = f'paged_code_{base:08X}_{start:X}'
        subsegments = [[start, 'bin', f'{name}_header']]
        for index, (lo, hi) in enumerate(pieces):
            subsegments.append([lo, 'c', f'{name}_text_{index}'])
            if hi < end and (index+1 == len(pieces) or hi < pieces[index+1][0]):
                subsegments.append([hi, 'bin', f'{name}_unclassified_{index}'])
        segment = dict(name=name, type='code', start=start, vram=base, exclusive_ram_id=scope,
                       symbol_name_format=f'$VRAM_{name}', symbol_name_format_no_rom=f'$VRAM_{name}',
                       subsegments=subsegments)
        segments.append(segment)
        if end < size:
            segments.append(dict(type='bin', start=end))
    segments.sort(key=lambda segment: start_of(segment) if start_of(segment) is not None else -1)
    segments.append([size])
    cfg['segments'] = segments
    config.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding='utf-8')


def require_manifest(workdir, image_name, original, pages):
    """A recorded paged analysis may not silently lose its cartridge banks."""
    import hashlib
    import json
    from pathlib import Path

    path = workdir/MANIFEST
    if not path.is_file():
        if Path(image_name).stem.endswith('.rnc-banks') and not pages:
            raise ValueError('Paged code has no verified cartridge banks; reimport before exporting.')
        return
    try:
        manifest = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(manifest, dict):
            raise ValueError
    except (OSError, ValueError):
        raise ValueError('Paged code metadata is invalid; reimport before exporting.') from None
    if manifest.get('image') != image_name:
        return
    if manifest.get('original_sha1') != hashlib.sha1(original).hexdigest() or not pages:
        raise ValueError('Paged code no longer matches its original cartridge; reimport before exporting.')


def add(config, workdir, original_name, image_name, log=print):
    """Add separate scoped banks only to an independently reproducible analysis."""
    import hashlib
    import json
    from pathlib import Path

    import yaml

    from ...rom import split
    from . import code

    original = (workdir/original_name).read_bytes()
    image = (workdir/image_name).read_bytes()
    groups = discover(original, check=getattr(log, 'check_cancel', lambda: None))
    if not groups or verified_pages(original, image, code.unpack_code(original)):
        return image_name
    if image != original and not code.verify_unpacked_analysis(original, image):
        return image_name
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    known = split.segments_from_config(config)
    # BSS has no ROM bytes, so it is absent from the ordinary segment ranges.
    bss_sizes = {seg.get('start'): seg.get('bss_size', 0) for seg in cfg.get('segments', [])
                 if isinstance(seg, dict) and isinstance(seg.get('bss_size', 0), int)}
    reserved = split.load_images(cfg, image)
    reserved.extend((s.rom_start, s.vram, s.vram+s.rom_end-s.rom_start+bss_sizes.get(s.rom_start, 0))
                    for s in known if bss_sizes.get(s.rom_start, 0) > 0)
    result = plan(image, groups, split.code_ranges(config), known, reserved=reserved,
                  check=getattr(log, 'check_cancel', lambda: None))
    if result is None:
        return image_name
    data, ranges, locations = result
    target = f'{Path(image_name).stem}.rnc-banks{Path(image_name).suffix}'
    cfg.setdefault('options', {})['target_path'] = target
    cfg['sha1'] = hashlib.sha1(data).hexdigest()
    target_path = workdir/target
    target_path.write_bytes(data)
    try:
        add_banks(config, cfg, ranges, locations, len(data))
    except Exception:
        target_path.unlink(missing_ok=True)
        raise
    (workdir/MANIFEST).write_text(json.dumps(dict(image=target, original_sha1=hashlib.sha1(original).hexdigest())),
                                  encoding='utf-8')
    notes_path = workdir/'analysis-coverage.json'
    notes = json.loads(notes_path.read_text()) if notes_path.is_file() else []
    notes.append('Recovered separately scoped paged code banks from their independent linked calls; '
                 'bytes outside identified code ranges remain unclassified pending further evidence.')
    notes_path.write_text(json.dumps(notes), encoding='utf-8')
    log(f'Recovered {sum(len(group) for group in groups)} separately scoped paged code banks.')
    return target
