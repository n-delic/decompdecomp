"""Other GBA profiles a near miss is judged under while the Deep Permuter searches.

agbcc and old_agbcc differ only in a few habits, and a game mixes them; the optimisation level and cse's block skipping
pay off only together with a source edit. A 32-instruction function was 50 under both -O2 and -O1 as saved, 10 at -O2
after a rule's four edits and exact at -O1 (cse's second pass rewrote a decrement of a known-zero register), and two
functions scored 70 and 110 under old_agbcc with C that agbcc matched. The saved C alone never shows the first, so a
child at least as close as the best so far is tried under these too."""
from . import deep_profiles

NEAR = 60  # a near miss: an extra instruction costs 100, a register difference 5
CHILDREN = 16  # children one search judges under the other profiles
OTHER = {'agbcc': 'old_agbcc', 'old_agbcc': 'agbcc'}
SKIP_OFF = '-fno-cse-skip-blocks'


def profiles(own) -> list[dict]:
    """The other compiler, -O1 where the function builds at -O2, and cse's block skipping off."""
    toolchain = own.get('toolchain')
    if toolchain not in OTHER or own.get('cmd'):
        return []
    flags = own['flags'].split() if isinstance(own['flags'], str) else list(own['flags'])
    # (old_agbcc refuses agbcc's own -fprologue-bugfix)
    out = [{'toolchain': OTHER[toolchain], 'flags': [f for f in flags if f != '-fprologue-bugfix']}]
    if '-O2' in flags:
        out.append({'toolchain': toolchain, 'flags': ['-O1' if f == '-O2' else f for f in flags]})
    if SKIP_OFF not in flags:
        out.append({'toolchain': toolchain, 'flags': [*flags, SKIP_OFF]})
    return out


def probe_child(search, agent, proj, fn, own, source, score, best) -> bool:
    """True when `source`, scoring `score` under its own settings, is exact under one of the other profiles."""
    if score is None or not 0 < score <= NEAR or (best is not None and score > best):
        return False
    tried = search.__dict__.setdefault('agbcc_children', set())
    if source in tried or len(tried) >= CHILDREN:
        return False
    from .deep_profile_sweep import _ready
    others = [p for p in profiles(own) if _ready(p['toolchain'])]
    if not others:
        return False
    tried.add(source)
    for profile in others:
        search.check()
        if search.tested >= search.limit:
            return False
        if deep_profiles.probe(search, agent, proj, fn, source, profile) == 0:
            return True
    return False
