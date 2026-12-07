"""Separate type evidence from mutually exclusive ROM overlays."""


def select(segments, rows, function, ambiguous=None):
    """Return the functions visible to this bank and addresses with ambiguous owners.

    A bank is identified by its exclusive slot and ROM-to-RAM delta, as in
    the byte reader. Unscoped code and overlays with unique addresses are
    shared; other occupants of the selected bank's slot are never combined.
    """
    segments = [s for s in segments if s.get('exclusive_ram_id')]
    def identity(s):
        return s['exclusive_ram_id'], s['vram']-s['rom_start']
    def owner(offset):
        return next((s for s in segments if offset is not None and s['rom_start'] <= offset < s['rom_end']), None)
    def overlaps(a, b):
        return (a['vram'] < b['vram']+b['rom_end']-b['rom_start']
                and b['vram'] < a['vram']+a['rom_end']-a['rom_start'])
    if ambiguous is None:
        ambiguous = [s for s in segments if any(identity(s) != identity(t) and overlaps(s, t) for t in segments)]
    chosen = owner(function['rom_offset'])
    chosen_id = identity(chosen) if chosen else None
    kept = []
    for row in rows:
        part = owner(row['rom_offset'])
        if part is None:
            # A function without a ROM offset cannot identify an occupant.
            # Keep the requested body, but never mix in another unknown one.
            covers = any(s['vram'] <= row['vram'] < s['vram']+s['rom_end']-s['rom_start']
                         for s in ambiguous)
            if not covers or row['name'] == function['name']:
                kept.append(row)
        elif part not in ambiguous or identity(part) == chosen_id:
            kept.append(row)
    return kept, ambiguous, chosen_id
