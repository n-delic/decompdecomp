"""Read loader-verified directories of code banks with explicit data and BSS bounds."""

import struct
from itertools import pairwise

from .copied_overlays import Bank

_ROW = struct.Struct('>9I')


def _directory(image, offset, check):
    """Bound every record; an incomplete directory cannot authorize mappings."""
    if offset < 0 or offset % 4:
        return []
    banks = []
    bases = {}
    for number, at in enumerate(range(offset, min(offset + 512*_ROW.size, len(image)-_ROW.size+1), _ROW.size)):
        if not number % 16:
            check()
        if image[at:at+4] == b'\x44\x20\x00\x00':
            ordered = sorted(banks, key=lambda bank: bank.start)
            if (len(ordered) >= 4 and max(bases.values(), default=0) >= 4
                    and all(a.end == b.start for a, b in pairwise(ordered))):
                return ordered
            return []
        start, end, base, code, code_end, data, data_end, bss, bss_end = _ROW.unpack_from(image, at)
        if (not 0 <= start <= end <= len(image) or (start | end | base | code_end | data_end | bss_end) % 16
                or not 0x80000400 <= base == code <= code_end == data <= data_end == bss <= bss_end <= 0x80800000
                or data_end-base != end-start):
            return []
        if start == end:
            if not base == code_end == data_end == bss_end:
                return []
            continue
        if code_end == code:
            return []
        text_end = start+code_end-base
        ret = image.find(b'\x03\xe0\x00\x08', start, text_end)
        while ret >= 0 and ret % 4:
            ret = image.find(b'\x03\xe0\x00\x08', ret+1, text_end)
        if ret < 0:
            return []
        banks.append(Bank(start, end, base, start, text_end, bss_end))
        bases[base] = bases.get(base, 0)+1
    return []


def read(image, taken, *, check=lambda: None):
    """Require an indexed nine-word loader, its copy arguments and the complete directory."""
    for start, end, vram in taken:
        if start < 0 or end > len(image) or start >= end or (start | end) % 4:
            continue
        for pos in range(start, end-23*4, 4):
            if not pos % 4096:
                check()
            shift = struct.unpack_from('>I', image, pos)[0]
            if shift >> 26 or (shift >> 21) & 31 or shift & 63 or (shift >> 6) & 31 != 3:
                continue
            count = min(33, (end-pos)//4)
            words = struct.unpack_from(f'>{count}I', image, pos)
            i = 0
            shift, add, scale = words[:3]
            source, index = (shift >> 16) & 31, (shift >> 11) & 31
            if (not source or not index or shift != (source << 16 | index << 11 | 3 << 6)
                    or add != (index << 21 | source << 16 | index << 11 | 0x21)
                    or scale != (index << 16 | index << 11 | 2 << 6)):
                continue
            loads = {}
            for j in range(i+3, min(i+24, len(words)-2)):
                high, indexed, load = words[j:j+3]
                reg = (high >> 16) & 31
                if (high >> 26 != 15 or (high >> 21) & 31 or not reg or indexed != (reg << 21 | index << 16 | reg << 11 | 0x21)
                        or load >> 26 != 0x23 or (load >> 21) & 31 != reg or (load >> 16) & 31 != reg):
                    continue
                low = load & 0xffff
                address = ((high & 0xffff) << 16)+(low if low < 0x8000 else low-0x10000)
                loads[address] = (reg, j+3)
            for address, (start_reg, _) in loads.items():
                if not all(address+delta in loads for delta in (4, 8, 28, 32)):
                    continue
                end_reg, end_at = loads[address+4]
                base_reg, base_at = loads[address+8]
                if base_reg != 5:
                    continue
                for j in range(max(end_at, base_at), min(i+32, len(words)-1)):
                    if (words[j] >> 26 != 3 or words[j+1] != (end_reg << 21 | start_reg << 16 | 6 << 11 | 0x23)
                            or not any(w == (start_reg << 21 | 4 << 11 | 0x21) for w in words[i+3:j])):
                        continue
                    offset = start+address-vram
                    if banks := _directory(image, offset, check):
                        return banks
    return []


def add(config, image, found, banks, log):
    """Apply verified text/data bounds without changing any existing code mapping."""
    import tempfile
    from pathlib import Path

    import yaml

    from ...rom import split
    from .code import insert_segments

    if not banks or any(a.end != b.start for a, b in pairwise(banks)):
        return False
    original = config.read_text(encoding='utf-8')
    cfg = yaml.safe_load(original)
    existing = split.segments_from_config_data(cfg)
    bss_sizes = {s.get('start'): s.get('bss_size', 0) for s in cfg.get('segments', []) if isinstance(s, dict)}
    if any(type(bss_sizes.get(s.rom_start, 0)) is not int or bss_sizes.get(s.rom_start, 0) < 0 for s in existing):
        return False
    if any(s.rom_start < bank.end and bank.start < s.rom_end
           or s.vram < bank.ram_end and bank.vram < s.vram+s.rom_end-s.rom_start+bss_sizes.get(s.rom_start, 0)
           for s in existing for bank in banks):
        return False
    first, last = banks[0].start, banks[-1].end
    raw = cfg.get('segments', [])
    for seg in raw:
        pos = seg[0] if isinstance(seg, list) and seg else seg.get('start') if isinstance(seg, dict) else None
        if pos is not None and first <= pos < last and (not isinstance(seg, dict) or seg.get('type') != 'bin'):
            return False
    outside = []
    for lo, hi, vram in found:
        if lo < first:
            outside.append((lo, min(hi, first), vram))
        if hi > last:
            offset = max(lo, last)
            outside.append((offset, hi, vram+offset-lo))
    if any(vram < bank.ram_end and bank.vram < vram+hi-lo for lo, hi, vram in outside for bank in banks):
        return False
    # Disjoint shared RAM slots may coexist; only banks whose address ranges
    # actually overlap belong to the same exclusive group.
    parents = list(range(len(banks)))
    def root(index):
        while parents[index] != index:
            index = parents[index]
        return index
    for i, bank in enumerate(banks):
        for j, other in enumerate(banks[:i]):
            if bank.vram < other.ram_end and other.vram < bank.ram_end:
                parents[root(i)] = root(j)
    groups = {}
    for i, bank in enumerate(banks):
        groups.setdefault(root(i), []).append(bank)
    if any(not (a.vram < b.ram_end and b.vram < a.ram_end)
           for group in groups.values() for i, a in enumerate(group) for b in group[i+1:]):
        return False  # overlap chains do not prove every pair is mutually exclusive
    with tempfile.TemporaryDirectory(prefix='decomp-scene-config-') as tmp:
        stage = Path(tmp)/'game.yaml'
        stage.write_text(original, encoding='utf-8')
        insert_segments(stage, cfg, outside, len(image))
        cfg = yaml.safe_load(stage.read_text(encoding='utf-8'))
        segments = {}
        for seg in cfg['segments']:
            pos = seg[0] if isinstance(seg, list) else seg['start']
            if first <= pos < last and isinstance(seg, dict) and seg.get('type') == 'bin':
                continue
            segments[pos] = seg
        for i, bank in enumerate(banks):
            name = f'scene_bank_{bank.start:08X}'
            parts = [[bank.start, 'c', name]]
            if bank.text_end < bank.end:
                parts.append([bank.text_end, 'data', name])
            segment = dict(name=name, type='code', start=bank.start, vram=bank.vram,
                           subsegments=parts, bss_size=bank.ram_end-bank.vram-(bank.end-bank.start))
            group = groups[root(i)]
            if len(group) > 1:
                segment.update(exclusive_ram_id=f'scene_slot_{min(b.vram for b in group):08X}',
                               symbol_name_format=f'$VRAM_{name}', symbol_name_format_no_rom=f'$VRAM_{name}')
            segments[bank.start] = segment
            segments.setdefault(bank.end, dict(type='bin', start=bank.end))
        cfg['segments'] = [segments[pos] for pos in sorted(segments)]
        if config.read_text(encoding='utf-8') != original:
            return False
        split.write_config_atomic(config, yaml.safe_dump(cfg, sort_keys=False))
    log(f'Mapped {len(banks)} code banks from the verified indexed loader.')
    return True
