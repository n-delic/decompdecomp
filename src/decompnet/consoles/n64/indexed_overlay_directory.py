"""Find repeated ROM-range records with independently observed placements.

The records alone do not distinguish code from data. Callers must retain the
whole bank and establish its internal boundaries separately.
"""
import struct
from collections import defaultdict
from dataclasses import dataclass

_RECORD = struct.Struct('>4I')
_WORD = struct.Struct('>I')


@dataclass(frozen=True)
class Bank:
    header: int
    start: int
    end: int
    vram: int


def read(image, observations=(), *, snapshots=(), check=lambda: None):
    """Return repeated non-overlapping banks whose placement was observed in RAM."""
    rows = defaultdict(list)
    for at in range(0, len(image)-15, 4):
        if at % 0x10000 == 0:
            check()
        header, start, duplicate, end = _RECORD.unpack_from(image, at)
        if (not 0 <= header < start == duplicate < end <= len(image)
                or (header | start | end) % 16 or start-header > 0x400 or end-start < 16):
            continue
        entries = [_WORD.unpack_from(image, offset)[0] for offset in range(header, start, 4)]
        entries = [entry for entry in entries if entry]
        if len(entries) < 3 or any(entry % 4 or not 0x80000400 <= entry < 0x80800000 for entry in entries):
            continue
        rows[header, start, end].append(at)
    candidates = {key for key, offsets in rows.items() if len(offsets) >= 3}
    result = []
    for header, start, end in sorted(candidates):
        if any((header, start, end) != (h, s, e) and header < e and h < end for h, s, e in candidates):
            continue
        placements = set()
        found = list(observations)
        anchor = image[start:start+64]
        if end-start >= 64 and len(set(anchor)) >= 8:
            for ram in snapshots:
                position = -1
                while (position := ram.find(anchor, position+1)) >= 0:
                    if (position % 16 == 0 and position+end-start <= len(ram)
                            and ram[position:position+end-start] == image[start:end]):
                        found.append((start, 0x80000000+position, anchor))
                    if len(found) > 256:
                        break
        if len(found) > 256:
            continue
        for rom, address, payload in found:
            if (len(payload) < 64 or len(set(payload)) < 8 or rom < start or rom+len(payload) > end
                    or image[rom:rom+len(payload)] != payload):
                continue
            base = address-(rom-start)
            if base % 16 == 0 and 0x80000400 <= base < base+end-start <= 0x80800000:
                placements.add(base)
        if len(placements) != 1:
            continue
        base = placements.pop()
        entries = [_WORD.unpack_from(image, offset)[0] for offset in range(header, start, 4)]
        if any(entry and not base <= entry < base+end-start for entry in entries):
            continue
        result.append(Bank(header, start, end, base))
    return result


def closed_entries(image, bank, *, check=lambda: None):
    """Prove header targets without declaring the rest of the bank code."""
    from ...arch.mips_code_recovery import called_extent, leaf_extent

    if (not 0 <= bank.header < bank.start < bank.end <= len(image)
            or (bank.header | bank.start | bank.end | bank.vram) % 4):
        return []
    targets = sorted({_WORD.unpack_from(image, at)[0] for at in range(bank.header, bank.start, 4)} - {0})
    if any(target % 4 or not bank.vram <= target < bank.vram+bank.end-bank.start for target in targets):
        return []
    found = []
    for i, target in enumerate(targets):
        check()
        start = bank.start+target-bank.vram
        end = bank.start+targets[i+1]-bank.vram if i+1 < len(targets) else bank.end
        size = (called_extent(image, start, end, target, cpu='vr4300', max_lead=16)
                or leaf_extent(image, start, end, target, cpu='vr4300'))
        if size is not None:
            found.append((start, start+size, target))
    return found


def observed_ranges(image, snapshots, *, check=lambda: None):
    """Offer complete directory-backed captures to the existing mapping judge."""
    if not snapshots:
        return []
    return [(bank.start, bank.end, bank.vram) for bank in read(image, snapshots=snapshots, check=check)]


def recover(image, bank, resident=(), log=print):
    """Follow header entries and their calls; return only independently closed bodies."""
    from . import loader_code

    if (not 0 <= bank.header < bank.start < bank.end <= len(image)
            or (bank.header | bank.start | bank.end | bank.vram) % 4):
        return []
    entries = {_WORD.unpack_from(image, at)[0] for at in range(bank.header, bank.start, 4)} - {0}
    if any(entry % 4 or not bank.vram <= entry < bank.vram+bank.end-bank.start for entry in entries):
        return []
    scope = (bank.start, bank.end, bank.vram)
    table = dict(rom_start=bank.start, rom_end=bank.end, vram=bank.vram)
    return loader_code.complete(image, [], [scope], resident, log, table_ranges=[table], entries=entries,
                                what='runtime-observed directory banks')


def segment(bank, bodies, name, scope):
    """Build a scoped Splat segment; bytes outside proven bodies remain raw."""
    cursor = bank.start
    parts = []
    for start, end, vram in sorted(bodies):
        if not cursor <= start < end <= bank.end or vram != bank.vram+start-bank.start or (start | end) % 4:
            return None
        if cursor < start:
            parts.append([cursor, 'bin', f'{name}_raw_{cursor:08X}'])
        parts.append([start, 'c', f'{name}_code_{start:08X}'])
        cursor = end
    if not bodies:
        return None
    if cursor < bank.end:
        parts.append([cursor, 'bin', f'{name}_raw_{cursor:08X}'])
    return dict(name=name, type='code', start=bank.start, vram=bank.vram, subsegments=parts,
                exclusive_ram_id=scope, symbol_name_format=f'$VRAM_{name}',
                symbol_name_format_no_rom=f'$VRAM_{name}')


def stage_one(config, bank, bodies):
    """Stage a bank only inside one raw parent and a safely shared RAM scope."""
    from copy import deepcopy

    from ...rom.split import segments_from_config_data
    from .code import _apply_overlap_scopes, _observed_overlap_scopes

    rows = config.get('segments', [])
    def start(row):
        return row[0] if isinstance(row, list) and row else row.get('start') if isinstance(row, dict) else None
    owner = None
    for row, following in zip(rows, rows[1:]):
        lo, hi = start(row), start(following)
        if lo is not None and hi is not None and lo <= bank.start < bank.end <= hi:
            owner = row
            break
    if not isinstance(owner, dict) or owner.get('type') != 'bin' or set(owner) - {'type', 'start'}:
        return None
    known = segments_from_config_data(config)
    candidate = (bank.start, bank.end, bank.vram)
    limit = bank.vram+bank.end-bank.start
    # The overlap helper sees ROM-backed code ranges. BSS occupies RAM too,
    # even when it begins after the parent's last ROM byte.
    raw_by_start = {row.get('start'): row for row in rows if isinstance(row, dict)}
    for parent in known:
        raw = raw_by_start.get(parent.rom_start, {})
        size = raw.get('bss_size', 0)
        explicit_bss = [sub['vram'] for sub in raw.get('subsegments', ())
                        if isinstance(sub, dict) and sub.get('type') == 'bss' and 'vram' in sub]
        bss = explicit_bss[0] if explicit_bss else parent.vram+parent.rom_end-parent.rom_start
        if size and bank.vram < bss+size and bss < limit:
            return None
    assignments, existing = _observed_overlap_scopes([candidate], [candidate], known, config)
    scope = assignments.get(candidate)
    if not scope:
        return None
    # Splat treats unscoped segments as one address envelope, including gaps.
    global_ranges = [(s.vram, s.vram+s.rom_end-s.rom_start) for s in known
                     if not s.exclusive_ram_id and s.rom_start not in existing]
    if global_ranges and bank.vram < max(end for _, end in global_ranges) and min(
            start for start, _ in global_ranges) < limit:
        return None
    name = f'indexed_bank_{bank.start:08X}'
    if any(isinstance(row, dict) and row.get('name') == name for row in rows):
        return None
    new = segment(bank, bodies, name, scope)
    if new is None:
        return None
    result = deepcopy(config)
    _apply_overlap_scopes(result, existing, {scope})
    staged = result['segments']
    if owner['start'] == bank.start:
        staged = [row for row in staged if start(row) != bank.start]
    staged.append(new)
    if not any(start(row) == bank.end for row in staged):
        staged.append({'type': 'bin', 'start': bank.end})
    staged.sort(key=start)
    result['segments'] = staged
    return result


def stage(config, image, snapshots, log=print):
    """Stage only runtime-observed banks that fit safely in raw ROM space."""
    check = getattr(log, 'check_cancel', lambda: None)
    result = config
    count = 0
    unverified = 0

    class Quiet:
        check_cancel = staticmethod(check)

        def __call__(self, *_):
            pass

    for bank in read(image, snapshots=snapshots, check=check):
        check()
        # Other overlays can reuse these addresses; their references cannot
        # establish entries in this bank without independent scope evidence.
        # A candidate may be rejected by stage_one, so do not report recovery
        # until the configuration actually contains it.
        bodies = recover(image, bank, log=Quiet())
        updated = stage_one(result, bank, bodies)
        if updated is not None:
            result = updated
            count += 1
            entries = {_WORD.unpack_from(image, at)[0] for at in range(bank.header, bank.start, 4)} - {0}
            unverified += len(entries - {address for _, _, address in bodies})
    if count:
        log(f'Recovered closed functions in {count} runtime-observed directory bank(s); other bytes remain raw.')
    return result, count, unverified


def coverage_note(workdir, unverified):
    """Retain review work across splitting and project import."""
    import json

    message = ('Bytes in runtime-observed directory banks remain raw and may include code.')
    if unverified:
        message = (f'{unverified} entry point{"s" if unverified != 1 else ""} in runtime-observed directory '
                   f'banks need{"" if unverified != 1 else "s"} boundary review; '
                   'other loaded bytes remain raw '
                   'and may include code.')
    coverage = workdir/'analysis-coverage.json'
    notes = json.loads(coverage.read_text(encoding='utf-8')) if coverage.is_file() else []
    coverage.write_text(json.dumps(list(dict.fromkeys([*notes, message]))), encoding='utf-8')
