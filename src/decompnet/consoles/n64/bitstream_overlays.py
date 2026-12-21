"""Program overlays packed behind a header of their decoded size and their size in memory.

A 16 MB N64 racing game keeps three quarters of its code this way: two overlays (682 and 175 KB) after its resource file
directory, both run at the address where the main segment's zeroed data ends. Its loader reads the two header words,
decodes the stream (decompassets' `indexed_bitstream_images` codec) to that address and calls it. The project held only
the main segment: the scan saw two packed blocks, and nobody could split their functions.

A block counts as code only when the resident code passes its stream's ROM address as a constant argument (to the
decoder) and the decoded bytes look like MIPS code. Its address is the one the same call passes, when the reader can
tell, and else where its own calls land on its functions' starts (`place`); when both are known they must agree. Each
block becomes a code segment at that address, appended to a working copy of the ROM. Blocks that share one address are
overlays: they share an `exclusive_ram_id`, and their symbols are named per segment.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

RAM = (0x80000000, 0x80800000)
EXCLUSIVE = 'bitstream_overlays'


def _calls(code, vram):
    from ...arch.mips_assets import read

    for event in read(vram, code)['events']:
        if event['kind'] == 'call':
            yield [arg['value'] if arg and arg['kind'] == 'constant' else None for arg in event['args']]


def find(rom: bytes, taken) -> list[tuple[int, int, int, bytes, int, int]]:
    """(header offset, stored size, RAM address, decoded bytes, code size, memory size) of each packed overlay the
    resident code loads. A block whose load address disagrees with its code, or is unclear, is left out."""
    from decompassets.n64.indexed_bitstream_images import packed_blocks, unpack

    from ...arch.mips import place
    from .code import REGIONS, _looks_like_code

    blocks = packed_blocks(rom)
    if not blocks:
        return []
    streams = {block['offset']+8: block for block in blocks}
    loads: dict[int, set[int]] = {}
    for start, end, vram in taken:
        for args in _calls(rom[start:end], vram):
            stream = next((value & 0x0fffffff for value in args
                           if value is not None and value & 0x0fffffff in streams), None)
            if stream is not None:
                loads.setdefault(stream, set()).update(
                    value for value in args if value is not None and RAM[0] <= value < RAM[1])
    resident = [(vram, vram+end-start) for start, end, vram in taken]
    found = []
    for stream, passed in sorted(loads.items()):
        block = streams[stream]
        data = unpack(rom[stream:block['offset']+block['size']], block['expanded_size'])
        if data is None or not _looks_like_code(data) or len(passed) > 1:
            continue
        placed = place(data, 0, len(data) & ~3, 0, [], [], REGIONS)
        if placed is None or placed[0] != 0:
            continue
        vram = next(iter(passed), placed[2])
        if (vram != placed[2] or vram+block['memory_size'] > RAM[1]
                or any(lo < vram+len(data) and vram < hi for lo, hi in resident)):
            continue
        found.append((block['offset'], block['size'], vram, data, placed[1], block['memory_size']))
    return found


def add(config: Path, workdir: Path, image: str, rom: bytes, overlays, log, *, prefix='packed_overlay',
        exclusive=EXCLUSIVE, what='packed program overlays', replaces=False) -> str | None:
    """`image` (whose bytes are `rom`) with each overlay `find` gave appended as a code segment, after the resident code
    is mapped; None when none is left. An overlay whose addresses a mapped segment already uses is left out; with
    `replaces`, one that covers mapped segments wholly is kept, and shares an `exclusive_ram_id` with them."""
    import yaml

    from ...rom import split

    mapped = [(s.name, s.vram, s.vram+s.rom_end-s.rom_start) for s in split.segments_from_config(config) if s.vram]
    kept, replaced = [], set()
    for item in overlays:
        lo, hi = item[2], item[2]+len(item[3])
        touched = [(name, a, b) for name, a, b in mapped if a < hi and lo < b]
        if not touched:
            kept.append(item)
        elif replaces and all(lo <= a and b <= hi for _, a, b in touched):
            kept.append(item)
            replaced.update(name for name, *_ in touched)
    overlays = kept
    if not overlays:
        return None
    addresses = [vram for _, _, vram, *_ in overlays]
    shared = {vram for vram in addresses if addresses.count(vram) > 1}
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    segments = [s for s in cfg['segments'] if not isinstance(s, list) or len(s) != 1]
    for segment in segments:
        if isinstance(segment, dict) and segment.get('name') in replaced:
            segment['exclusive_ram_id'] = exclusive
    expanded = bytearray(rom)
    for offset, _, vram, data, text, memory in overlays:
        expanded.extend(bytes(-len(expanded) % 16+0x2000))  # apart, so no search joins two blocks
        start = len(expanded)
        expanded.extend(data)
        name = f'{prefix}_{offset:X}'
        parts = [[start, 'c', name]]
        if text < len(data):
            parts.append([start+text, 'data', name])
        segment = dict(name=name, type='code', start=start, vram=vram, subsegments=parts)
        if memory > len(data):
            segment['bss_size'] = memory-len(data)
        if vram in shared or replaced:
            segment.update(exclusive_ram_id=exclusive, symbol_name_format=f'$VRAM_{name}',
                           symbol_name_format_no_rom=f'$VRAM_{name}')
        segments.append(segment)
    expanded.extend(bytes(-len(expanded) % 16))
    segments.append([len(expanded)])
    filename = f'{Path(image).stem.split(".")[0]}.overlays{Path(image).suffix}'
    (workdir/filename).write_bytes(expanded)
    cfg.setdefault('options', {})['target_path'] = filename
    cfg['sha1'] = hashlib.sha1(expanded).hexdigest()
    cfg['segments'] = segments
    config.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding='utf-8')
    coverage = workdir/'analysis-coverage.json'
    notes = json.loads(coverage.read_text(encoding='utf-8')) if coverage.exists() else []
    notes = notes if isinstance(notes, list) else []
    notes.append(f'Includes {len(overlays)} {what} the resident code loads: '
                 + ', '.join(f'ROM {offset:#x} at {vram:#x}' for offset, _, vram, *_ in overlays) + '.')
    coverage.write_text(json.dumps(notes), encoding='utf-8')
    log(f'Unpacked {len(overlays)} {what} ({sum(len(item[3]) for item in overlays)//1024} KiB)')
    return filename
