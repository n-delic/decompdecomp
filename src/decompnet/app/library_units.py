"""A library's static helper, judged in one unit with the functions that call it, at IDO's -O3.

SGI built libultra's audio code with IDO at -O3, which allocates registers across the functions of a file. A `static`
helper there can use registers no compile of it alone gives: a 19-instruction reader of MIDI's variable-length numbers
(called by two functions library detection had already named and set aside) stayed at 15 under every spelling, level
and compiler, and its saved C was exact, unchanged, as a static function in a unit with those two callers under
`ido-5.3 -O3`. The judge has accepted such units since compiler_context.private_unit (every body in the unit must be
exact at its own address, and only the entry is published); nobody but an agent ever built one.

What the helper's callers look like is known without guessing: library detection records which file of the user's
ultralib each one is (`verified_assembly.port_source`), or they are matched and their C is in the project. This module
collects that C (`evidence`), decomprepair's `static_helper_caller_unit` writes the unit, and the profile probe judges
it (`profiles`: IDO at -O3, the function's own IDO first). ultralib's text is read where the user installed it; a unit
that matches is saved as that function's C in the user's own project, like any other.

The library's file calls the helper by its own name, which the project doesn't know (`func_80001000`). Every static
function the callers share is tried under the project's name; the judge says which one it is, usually the only one.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import replace
from functools import lru_cache
from pathlib import Path

MODULE = 'static_helper_caller_unit'
MAX_CALLERS = 3    # the judge accepts four bodies in a unit, the helper's among them (compiler_context.MAX_FUNCTIONS)
MAX_HELPERS = 3    # static functions of the file tried as the helper
MAX_INSNS = 400
DEFAULT_FLAGS = ('-mips2', '-G', '0', '-non_shared', '-Xcpluscomm', '-Wab,-r4300_mul')
_LEVEL = re.compile(r'-O(?:\d|s|g)?|-g\d?')


def available() -> bool:
    """Whether the installed library has the repair (it is newer than the first releases the app ran with)."""
    from decomprepair import registry
    return any(repair.module == MODULE for repair in registry.declared())


def _calls(text, name) -> int:
    from ..forks.csource import _blank
    return len(re.findall(rf'\b{re.escape(name)}\s*\(', _blank(text)))


def shared_helpers(text, callers) -> list[str]:
    """The static functions of `text` that every one of `callers` calls, twice or more in all (one call is inlined)."""
    from ..port.csource import items
    parts = items(text)
    bodies = {name: chunk.split('{', 1)[1] for chunk, name, _ in parts if name in callers}
    if set(bodies) != set(callers):
        return []
    out = []
    for _, name, static in parts:
        if name and static and name not in out:
            counts = [_calls(body, name) for body in bodies.values()]
            if all(counts) and sum(counts) >= 2:
                out.append(name)
    return out[:MAX_HELPERS]


def only(text, callers) -> str:
    """The file without its other exported functions: a library's file often has more of them than a unit may hold, and
    another caller among them would be a body the game need not have at a known address."""
    from ..port.csource import items
    return ''.join(chunk for chunk, name, static in items(text) if name is None or static or name in callers)


@lru_cache(maxsize=16)
def _preprocessed(folder, relative, build) -> str | None:
    """ultralib's file with its headers and macros resolved, by IDO's own preprocessor in the compiler's sandbox.
    `folder`: the project's, for the compiler's settings. Kept: a pass asks for one file once per function."""
    from .. import compiler
    from ..port import ultralib
    from ..project import compiler_config
    root = ultralib.root()
    path = (root / relative).resolve() if root else None
    if path is None or not path.is_file() or not path.is_relative_to(root.resolve()):
        return None
    toolchain = next((tid for tid in ('ido-5.3', 'ido-7.1') if _ready(tid)), None)
    if toolchain is None:
        return None
    cfg = compiler_config(Path(folder), {'compiler': {'toolchain': toolchain, 'flags': list(DEFAULT_FLAGS)}})
    if '-c' not in cfg.cmd:
        return None
    defines = [flag for flag in ultralib.flags(root, path, build) if flag.startswith('-D')]
    at = cfg.cmd.index('-c')
    include = root / 'include'
    folders = [d for d in (include, include / 'compiler' / 'ido', include / 'PR', path.parent) if d.is_dir()]
    cfg = replace(cfg, cmd=[*cfg.cmd[:at], *defines, *cfg.cmd[at:]], cplusplus=False)
    return compiler.preprocess_donor_unit(cfg, path.read_text(encoding='utf-8', errors='replace'),
                                          include=tuple(map(str, folders)))


def _ready(toolchain) -> bool:
    from .deep_profile_sweep import _ready as ready
    return ready(toolchain)


def evidence(net, proj, fn) -> list[str]:
    """The callers' C, one text per static function that could be `fn`, with `fn`'s name on it. [] without evidence:
    a caller nothing knows the C of, callers from two files, or more of them than a unit may hold."""
    from . import call_evidence
    from .function_names import rename_identifiers
    rows, total = call_evidence._caller_rows(net, proj, fn)
    if not rows or total != len(rows) or len(rows) > MAX_CALLERS or any(row['name'] == fn['name'] for row in rows):
        return []
    if all(row['status'] == 'matched' and row['matched_source'] for row in rows):
        text = '\n'.join(row['matched_source'] for row in rows)
        return [text] if _calls(text, fn['name']) >= 2 else []
    sources = set()
    for row in rows:
        found = (json.loads(row['meta'] or '{}').get('verified_assembly') or {}).get('port_source') or {}
        sources.add((found.get('ultralib'), found.get('build')))
    if len(sources) != 1 or None in (source := next(iter(sources))):
        return []
    text = _preprocessed(str(proj['root']), *source)
    if not text:
        return []
    callers = {row['name'] for row in rows}
    text = only(text, callers)
    return [rename_identifiers(text, {helper: fn['name']}) for helper in shared_helpers(text, callers)]


def profiles(own) -> list[dict]:
    """IDO at -O3: the function's own flags with that level (no -g, which turns it off), its own compiler first. A game
    built with another compiler still links the library SGI built, so it gets IDO's usual flags."""
    from .opt_levels import family
    mine = own['toolchain'] if family(own['toolchain']) == 'ido' else None
    rest = [f for f in own['flags'] if not _LEVEL.fullmatch(f)] if mine else list(DEFAULT_FLAGS)
    order = dict.fromkeys(tid for tid in (mine, 'ido-5.3', 'ido-7.1') if tid)
    return [{'toolchain': tid, 'flags': ['-O3', *rest]} for tid in order if _ready(tid)]


def trials(net, proj, fn, source, header, own) -> list[tuple[str, dict]]:
    """[(unit, profile)] to judge for an open function, [] for nearly all of them (most have no such callers)."""
    from decomprepair import registry
    if 'arch' not in proj.keys() or proj['arch'] != 'mips' or (fn['n_insns'] or 0) > MAX_INSNS or not available():
        return []
    under = profiles(own)
    if not under:
        return []
    units = []
    for text in evidence(net, proj, fn):
        for _, unit in registry.run(MODULE, source=source, name=fn['name'], header=header, callees=text):
            if unit not in units:
                units.append(unit)
    return [(unit, profile) for profile in under for unit in units]


def accepted(net, proj, fn, unit, profile, header) -> bool:
    """Whether the judge would take this unit as compiler context under `profile`: the entry and every caller exact at
    its own address. The entry alone is not enough: the reader above is exact under IDO 7.1 and 5.3, one of its callers
    under 5.3 only. A pair that is exact but refused ends the pass as a suggestion waiting for the user, so the right
    compiler was never reached."""
    from .. import compiler
    from ..project import compiler_config
    from ..toolchains import ToolchainError
    from .compiler_context import acceptable
    try:
        cfg = compiler_config(Path(proj['root']), {'compiler': {**profile, 'timeout': 20}})
        result = compiler.compile_source(cfg, header, unit)
    except (ToolchainError, OSError):  # this unit can't be judged here; the search goes on
        return False
    return bool(result.ok and acceptable(net, proj, fn, result.obj))


def run(search, agent, proj, fn, source, header, own) -> bool:
    """Judge the units through the profile probe's own call: a verdict is kept, and an exact pair is rechecked and applied
    for this function alone. True when one was exact. A fault here never stands between a function and its search."""
    from . import deep_profiles
    from .profile_probe import RESERVE
    try:
        planned = trials(search.net, proj, fn, source, header, own)
    except Exception:  # noqa: BLE001 - evidence reading only decides whether to judge anything
        logging.getLogger('decompdecomp').exception('library units could not be built for %s', fn['name'])
        return False
    if planned:
        search.log(f'A static helper of a library built at -O3: {len(planned)} unit(s) with its callers to judge.')
    for unit, profile in planned:
        search.check()
        if search.limit - search.tested < RESERVE:
            break
        search.tested += 1
        if not accepted(search.net, proj, fn, unit, profile, header):
            continue
        if deep_profiles.probe(search, agent, proj, fn, unit, profile, scored=True, review_variants=False) == 0:
            return True
    return False
