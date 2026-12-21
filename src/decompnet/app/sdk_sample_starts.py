"""A routine of the console's SDK samples, judged as a starting source (consoles/n64/sdk_sample.py).

Games copy the SDK's sample code (the N64's audio manager) into their own. Library detection names libultra only and
`library_units` reads ultralib's own files, so a copy was never offered: a machine draft of the sample's DMA callback
stood at 1125 after many attempts, where the sample's structure written with the project's symbols was exact at the first
compile. The console recognises the routine from its target and writes it with the symbols and constants the target
shows (`Console.start_sources`); this judges those texts through the profile probe's own call, so a match is rechecked
and applied like any other, and nothing is judged for the nearly every function that is not one.
"""
from __future__ import annotations

import logging


def _ready(toolchain) -> bool:
    from .deep_profile_sweep import _ready as ready
    return ready(toolchain)


def plan(net, proj, fn, own) -> list[tuple[str, dict]]:
    """[(source, profile)] to judge for an open function: [] unless its console recognises it."""
    from .. import consoles
    if 'arch' in proj.keys() and proj['arch'] != 'mips':
        return []
    console = consoles.of(net.cfg(proj))
    names = net.symbols(proj['id']).name_at
    return [(text, profile) for text, profile in console.start_sources(net._rom_target(fn), names, fn['name'], own)
            if _ready(profile['toolchain'])]


def run(search, agent, proj, fn, own, header=None) -> bool:
    """Judge the console's starting sources under their profiles. True when one was exact (applied, or the exact pair
    waits on the project page: the search says which). A fault here never stands between a function and its search."""
    from . import deep_profiles
    from .profile_probe import RESERVE
    try:
        planned = plan(search.net, proj, fn, own)
    except Exception:  # noqa: BLE001 - evidence reading only decides whether to judge anything
        logging.getLogger('decompdecomp').exception('sample starts could not be built for %s', fn['name'])
        return False
    if planned:
        search.log(f'An SDK sample routine: {len(planned)} start(s) written from its target to judge.')
    for text, profile in planned:
        search.check()
        if search.limit - search.tested < RESERVE:
            break
        search.tested += 1
        if deep_profiles.probe(search, agent, proj, fn, text, profile, scored=True, review_variants=False) == 0:
            return True
    return False
