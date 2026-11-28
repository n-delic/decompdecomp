"""Cross-references for the ROM bank that owns a function."""

import json

from ...rom import match
from . import layout_scope


def build(segments, rows, function):
    """Keep each loaded occupant's references separate and mark unresolved calls."""
    selected, ambiguous, chosen = layout_scope.select(segments, rows, function)
    names = {r['vram']: r['name'] for r in selected}
    starts = {r['vram'] for r in rows}
    calls, called_by, uses, used_by = {}, {}, {}, {}
    uncertain = set()
    def in_slot(address):
        return any(s['vram'] <= address < s['vram']+s['rom_end']-s['rom_start'] for s in ambiguous)
    def owns(row):
        return any(s.get('exclusive_ram_id') and s['rom_start'] <= (row['rom_offset'] or -1) < s['rom_end']
                   and (s['exclusive_ram_id'], s['vram']-s['rom_start']) == chosen for s in segments)
    for row in selected:
        source = row['vram']
        for _, kind, target in json.loads(row['relocs']):
            if source <= target < source+row['size']:
                continue
            if target in starts:
                calls.setdefault(source, set()).add(target)
                if in_slot(target) and not owns(row):
                    uncertain.add((source, target))
                elif target in names:
                    called_by.setdefault(target, set()).add(source)
            elif kind not in (match.R_MIPS_26, 10):
                uses.setdefault(source, set()).add(target)
                used_by.setdefault(target, set()).add(source)
    return {'calls': calls, 'called_by': called_by, 'uses': uses, 'used_by': used_by,
            'names': names, 'ambiguous': uncertain}
