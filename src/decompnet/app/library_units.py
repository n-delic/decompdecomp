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

An open library function with no detected or matched caller to build a unit around (every neighbour is detected, the
function itself is not) is tried the same way from the files of its nearest detected neighbours (`neighbour_trials`): the
linker keeps a file's functions together. Each function of such a file that compiles to its size, under the file's own
level (`file_level`), is judged as the open function; `named_unit` names the globals by the same pairing as the calls.

A matched caller's saved C often is that unit already: at -O3 a function only matches with its file around it, so the
whole file was saved with it, the open helper's body included. That text is judged first, as it stands and under the
caller's own profile (`saved_units`): a rate helper of the envelope mixer waited for an agent while its C was in its
matched caller.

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
MAX_CALLERS = 3    # callers built around a helper: more make a larger unit that proves nothing extra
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


def shared_helpers(text, callers, minimum=2) -> list[str]:
    """The static functions of `text` that every one of `callers` calls, `minimum` times or more in all. One call is
    normally inlined, so it takes two, unless the game itself `jal`s the function (`minimum` 1): IDO does not inline a
    large helper called once."""
    from ..port.csource import items
    parts = items(text)
    bodies = {name: chunk.split('{', 1)[1] for chunk, name, _ in parts if name in callers}
    if set(bodies) != set(callers):
        return []
    out = []
    for _, name, static in parts:
        if name and static and name not in out:
            counts = [_calls(body, name) for body in bodies.values()]
            if all(counts) and sum(counts) >= minimum:
                out.append(name)
    return out[:MAX_HELPERS]


def only(text, callers) -> str:
    """The file without its other exported functions: a library's file often has more of them than a unit may hold, and
    another caller among them would be a body the game need not have at a known address. A dropped function the kept
    ones call stays as its prototype (`only_variants` has the choices)."""
    return only_variants(text, callers)[0]


MAX_FREE_EXPORTS = 3   # exported helpers tried both ways (prototype or static): 2**3 texts, past that two extremes


def only_variants(text, callers) -> list[str]:
    """`only`, once per way of keeping the exported functions that the kept bodies call. Dropping one outright leaves an
    undeclared call (a helper that read 575 for want of its prototype). Keeping its body as `static` lets IDO inline it
    (a float helper inlined into a rate reader: dropped and called, 4859; kept static, 0 and no fifth body), which is
    right for one the game's own helper does not `jal`; the one it does call needs only a prototype. The judge says which,
    so every choice is a text. The all-prototype text comes first: it adds no body to a unit with four already."""
    from ..port.csource import items
    parts = items(text)
    kept = [(chunk, name, static) for chunk, name, static in parts if name is None or static or name in callers]
    dropped = {name: chunk for chunk, name, static in parts if name and not static and name not in callers}
    wanted = []   # the dropped functions the kept bodies call, then those they call (a static one pulls in its callees)

    def reach(bodies):
        for name in dropped:
            if name not in wanted and any(_calls(body, name) for body in bodies):
                wanted.append(name)
                reach([dropped[name].split('{', 1)[-1]])

    reach([chunk.split('{', 1)[-1] for chunk, name, _ in kept if name])
    if not wanted:
        return [''.join(chunk for chunk, _, _ in kept)]
    if len(wanted) > MAX_FREE_EXPORTS:
        choices = [frozenset(), frozenset(wanted)]
    else:
        choices = [frozenset(w for i, w in enumerate(wanted) if bits >> i & 1) for bits in range(2 ** len(wanted))]
    out = []
    for static_ones in choices:
        extra = []
        for name in wanted:
            chunk = dropped[name]
            if name in static_ones:
                extra.append(_static(chunk))
            else:
                extra.append(chunk.split('{', 1)[0].rstrip() + ';\n')
        # prototypes and static bodies go before the code that calls them, after the file's own preprocessor lines
        first = next((i for i, (_, name, _) in enumerate(parts) if name), len(parts))
        head = ''.join(chunk for chunk, name, static in parts[:first])
        rest = ''.join(chunk for chunk, name, static in parts[first:] if name is None or static or name in callers)
        out.append(head + ''.join(extra) + rest)
    return out


def _static(chunk) -> str:
    """A function's text with `static` in front of its declaration (after the comments and blank lines that lead it)."""
    body = chunk.lstrip()
    lead = chunk[:len(chunk) - len(body)]
    return chunk if re.match(r'static\b', body) else lead + 'static ' + body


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


def port_source(proof) -> tuple[str, str] | None:
    """(ultralib's file, build) a library identity names: recorded with it, or for one the signature table alone set
    aside (which keeps only the name and the builds' fingerprint), read from the installed ultralib."""
    from ..port import ultralib
    found = proof.get('port_source') or {}
    if found.get('ultralib') and found.get('build'):
        return found['ultralib'], found['build']
    name, root = proof.get('name'), ultralib.root()
    if proof.get('verification_method') != 'sdk-signature' or not name or root is None:
        return None
    hit = ultralib.source(name, {'corpora': proof.get('corpora'), 'fingerprint': proof.get('signature')})
    return (hit[0].relative_to(root).as_posix(), hit[1]) if hit else None


def _jals(proj, row, address) -> bool:
    """Whether the game's own copy of `row` holds a `jal` to `address`."""
    code = bytes(dict(row).get('target') or b'')
    order = 'big' if dict(proj).get('big_endian', True) else 'little'
    word = (0x0C000000 | (address >> 2 & 0x3FFFFFF)).to_bytes(4, order)
    return any(code[at:at + 4] == word for at in range(0, len(code) - 3, 4))


def evidence(net, proj, fn) -> list[str]:
    """The callers' C, one text per static function that could be `fn`, with `fn`'s name on it. [] without evidence:
    a caller nothing knows the C of, callers from two files, or more of them than a unit may hold."""
    from . import call_evidence
    from .function_names import rename_identifiers
    rows, total = call_evidence._caller_rows(net, proj, fn)
    if not rows or total != len(rows) or len(rows) > MAX_CALLERS or any(row['name'] == fn['name'] for row in rows):
        return []
    minimum = 1 if all(_jals(proj, row, fn['vram']) for row in rows) else 2
    if all(row['status'] == 'matched' and row['matched_source'] for row in rows):
        text = '\n'.join(row['matched_source'] for row in rows)
        return [text] if _calls(text, fn['name']) >= minimum else []
    proofs = {row['name']: json.loads(row['meta'] or '{}').get('verified_assembly') or {} for row in rows}
    sources = {port_source(proof) for proof in proofs.values()}
    if len(sources) != 1 or (source := next(iter(sources))) is None:
        return []
    text = _preprocessed(str(proj['root']), *source)
    if not text:
        return []
    # (the file's own names, in case the project calls a caller something else)
    spelled = {proof.get('name') or name: name for name, proof in proofs.items()}
    callers = set(spelled)
    renames = {library: name for library, name in spelled.items() if library != name}
    out = []
    for variant in only_variants(text, callers):
        out += [rename_identifiers(variant, {**renames, helper: fn['name']})
                for helper in shared_helpers(variant, callers, minimum)]
    return out


def saved_units(net, proj, fn) -> list[tuple[str, dict]]:
    """[(unit, profile)] of the matched callers whose saved C defines other functions beside the caller, one of them
    static: the whole text, under the profile that caller matched with. Whether the open function is one of those
    bodies (under whatever name the text gives it) is `named_unit`'s to pair and the judge's to say."""
    from ..port.csource import items
    from ..project import compiler_for
    from . import call_evidence
    from .profile_detection import _profile
    rows, _ = call_evidence._caller_rows(net, proj, fn)
    out = []
    for row in rows:
        text = row['matched_source'] if row['status'] == 'matched' else None
        if not text or row['name'] == fn['name']:
            continue
        defined = {name: static for _, name, static in items(text) if name}
        # (a static function declared so by its prototype alone is static too: the library's files often do that)
        static = any(defined.values()) or any(
            re.search(rf'\bstatic\b[^;{{}}()=]*\b{re.escape(name)}\s*\(', text) for name in defined)
        if len(defined) < 2 or not static:
            continue
        own = compiler_for(net.cfg(proj), row['vram'], row)
        if own.get('cmd') or not own.get('toolchain') or not _ready(own['toolchain']):
            continue
        unit = (text, _profile(own))
        if unit not in out:
            out.append(unit)
        if len(out) == MAX_CALLERS:
            break
    return out


def profiles(own) -> list[dict]:
    """IDO at -O3: the function's own flags with that level (no -g, which turns it off), its own compiler first. A game
    built with another compiler still links the library SGI built, so it gets IDO's usual flags.

    SGI built the library at `-mips2` (`file_level`) whatever the game uses, so that goes first: a `static` helper's
    exact unit in a `-mips1` game was judged only under the game's flags, scored 120 and was dropped."""
    from .opt_levels import family
    mine = own['toolchain'] if family(own['toolchain']) == 'ido' else None
    rest = [f for f in own['flags'] if not _LEVEL.fullmatch(f)] if mine else list(DEFAULT_FLAGS)
    order = dict.fromkeys(tid for tid in (mine, 'ido-5.3', 'ido-7.1') if tid)
    sets = [rest]
    if '-mips2' not in rest:
        sets.insert(0, ['-mips2', *(f for f in rest if f not in ('-mips1', '-mips3'))])
    return [{'toolchain': tid, 'flags': ['-O3', *flags]} for tid in order if _ready(tid) for flags in sets]


def trials(net, proj, fn, source, header, own) -> list[tuple[str, dict]]:
    """[(unit, profile)] to judge for an open function, [] for nearly all of them (most have no such callers): the
    matched callers' own saved units (`saved_units`), then the units built around the callers' C. With no detected or
    matched caller to build a unit around, the library's own file of the nearest detected neighbours is tried instead
    (`neighbour_trials`)."""
    from decomprepair import registry

    from .compiler_context import MAX_CODE
    size = fn['n_insns'] or 0
    # (a unit from the callers' own file is only limited by what the judge takes; guesses from neighbours are smaller)
    if 'arch' not in proj.keys() or proj['arch'] != 'mips' or size > MAX_CODE // 4:
        return []
    saved = saved_units(net, proj, fn)
    under = profiles(own)
    if not under:
        return saved
    units = []
    if available():
        for text in evidence(net, proj, fn):
            for _, unit in registry.run(MODULE, source=source, name=fn['name'], header=header, callees=text):
                if unit not in units:
                    units.append(unit)
    if units:
        return saved + [(unit, profile) for profile in under for unit in units]
    if saved or size > MAX_INSNS:
        return saved
    return neighbour_trials(net, proj, fn, header)


MAX_FILES = 2           # the files of the nearest detected neighbours tried for one function
NEIGHBOUR_REACH = 0x4000  # bytes either side of the function: the linker keeps a file's functions together
LIBRARY_FLAGS = ('-G', '0', '-non_shared', '-Xcpluscomm', '-Wab,-r4300_mul', '-woff', '649,838,712')


def file_level(relative) -> tuple[str, str]:
    """(-O level, -mips level) SGI built a libultra file with, told by its folder: io/ and os/ at -O1, gu/ at -O2, audio/
    and libc/ at -O3, and the motor driver at -O2 with -mips1 (measured on 43 functions of one game, each exact)."""
    path = str(relative).replace('\\', '/')
    if path.endswith('io/motor.c'):
        return '-O2', '-mips1'
    folder = path.split('/')[-2] if '/' in path else ''
    return {'audio': '-O3', 'libc': '-O3', 'gu': '-O2'}.get(folder, '-O1'), '-mips2'


def neighbour_files(net, proj, fn) -> list[tuple[str, str]]:
    """[(ultralib file, build)] of the detected library functions nearest `fn` in the address space, the nearest first:
    the files an open function between them can belong to."""
    store = net.project_store(proj['id'])
    vram = fn['vram']
    rows = store.all('SELECT vram, meta FROM functions WHERE project_id=? AND vram BETWEEN ? AND ? AND id<>?',
                     proj['id'], vram - NEIGHBOUR_REACH, vram + NEIGHBOUR_REACH, fn['id'])
    found = []
    for row in sorted(rows, key=lambda r: abs(r['vram'] - vram)):
        pair = port_source(json.loads(row['meta'] or '{}').get('verified_assembly') or {})
        if pair and pair not in found:
            found.append(pair)
    return found[:MAX_FILES]


def _entry_names(obj, text, size) -> list[str]:
    """The functions of the compiled file with the open function's size, that the file's text defines."""
    from ..port.csource import items
    from . import predecessor_context
    defined = {name for _, name, _ in items(text) if name}
    return [name for name, (_, _, length) in predecessor_context.entries(obj).items() if length == size and name in defined]


def _static_entry(text, name) -> str:
    from ..port.csource import items
    return ''.join(_static(chunk) if found == name and not static else chunk for chunk, found, static in items(text))


def _exported_callers(text, name) -> set[str]:
    """The exported functions that call `name` when it is static: without them nothing gives it its registers."""
    from ..port.csource import items
    parts = items(text)
    if not any(found == name and static for _, found, static in parts):
        return set()
    return {found for chunk, found, static in parts
            if found and not static and found != name and _calls(chunk.split('{', 1)[-1], name)}


def neighbour_trials(net, proj, fn, header) -> list[tuple[str, dict]]:
    """[(unit, profile)]: each function of the library file of a detected neighbour that compiles to the open function's
    size, under that file's own level, as the open function itself (the file's other exported functions dropped, its
    statics kept), exported or static. The judge says which one it is. Only the library's own build of the file can be
    exact: the older-release edits of a function are the permuter's and repairs' work from the exact body."""
    from .. import compiler
    from ..project import compiler_config
    from ..toolchains import ToolchainError
    from .function_names import rename_identifiers
    size = (fn['n_insns'] or 0) * 4
    out = []
    for path, build in neighbour_files(net, proj, fn):
        text = _preprocessed(str(proj['root']), path, build)
        if not text:
            continue
        level, mips = file_level(path)
        for toolchain in ('ido-5.3', 'ido-7.1'):
            if not _ready(toolchain):
                continue
            profile = {'toolchain': toolchain, 'flags': [level, mips, *LIBRARY_FLAGS]}
            try:
                result = compiler.compile_source(compiler_config(Path(proj['root']), {'compiler': {**profile, 'timeout': 20}}),
                                                 header, text)
                names = _entry_names(result.obj, text, size) if result.ok else []
            except (ToolchainError, OSError):
                continue
            for name in names:
                for variant in only_variants(text, {name} | _exported_callers(text, name)):
                    for unit in (variant, _static_entry(variant, name)):
                        unit = rename_identifiers(unit, {name: fn['name']})
                        if (unit, profile) not in out:
                            out.append((unit, profile))
    return out


R_MIPS_26 = 4
R_MIPS_HI16, R_MIPS_LO16 = 5, 6


def _jal_targets(net, row, obj, found, name):
    """[(unit symbol, project address)] for each `jal` of the unit's body `name` whose target the game's own copy of
    that body (`row`) calls at the same offset: the pairing that names a static helper the project calls by address."""
    from ..elfobj import extract_function
    body = extract_function(obj, name)
    target = net._rom_target(row).code
    if body is None or len(target) < len(body.code):
        return []
    pairs = []
    for reloc in body.relocs:
        at = reloc.offset
        if reloc.type != R_MIPS_26 or at + 4 > len(target):
            continue
        symbol = reloc.symbol
        if symbol not in found:
            if symbol and not symbol.startswith('.'):
                continue   # a function the unit only calls (`_callee_names`)
            # a call to a static function is a reloc against its section: the offset is in the word
            offset = (int.from_bytes(body.code[at:at + 4], 'big' if body.big_endian else 'little') & 0x3FFFFFF) << 2
            symbol = next((n for n, (_, start, _) in found.items() if start == offset), None)
        if symbol is None:
            continue
        word = int.from_bytes(target[at:at + 4], 'big' if body.big_endian else 'little')
        pairs.append((symbol, ((row['vram'] + at) & 0xF0000000) | (word & 0x3FFFFFF) << 2))
    return pairs


def _callee_names(net, proj, row, obj, name, found) -> dict[str, str]:
    """{the unit's name: the project's name} for each function the unit's body `name` calls and doesn't define, when
    the game's own copy (`row`) calls another address there than the name means. A saved unit keeps the names of the
    game it was reused from for what its own function never calls (`func_800765F8` where this game has
    `func_80059078`), and that alone refused the whole unit. Only for a body of the game's own size: in another one
    the calls don't stand in the same places."""
    from ..elfobj import extract_function
    body = extract_function(obj, name)
    target = net._rom_target(row).code
    if body is None or len(body.code) != len(target):
        return {}
    order, out = 'big' if body.big_endian else 'little', {}
    for reloc in body.relocs:
        at, symbol = reloc.offset, reloc.symbol
        if reloc.type != R_MIPS_26 or not symbol or symbol.startswith('.') or symbol in found or at + 4 > len(target):
            continue
        word = int.from_bytes(target[at:at + 4], order)
        if word >> 26 != 3:   # no `jal` there: not the same code
            return {}
        address = ((row['vram'] + at) & 0xF0000000) | (word & 0x3FFFFFF) << 2
        table = net.symbols(proj['id'])
        if table.resolve(symbol) == address:
            continue
        project, offset = table.name_at(address)
        if offset or out.setdefault(symbol, project) != project:
            return {}   # an address with no name of its own, or one name for two functions
    return out


def _data_names(net, proj, row, obj, name, names) -> dict[str, str]:
    """{the library's data name: the project's name} for each global the unit's body `name` reads or writes through a
    `%hi/%lo` pair that the game's own copy (`row`) reads at the same place, at the symbol's own address. A global
    the file defines with an initialiser stays a definition under the project's name; one reached through its section
    (a file-local `static`) has no name to take, and is left."""
    from ..elfobj import extract_function
    body = extract_function(obj, name)
    target = getattr(net._rom_target(row), 'relocs', None) or []
    if body is None or not target:
        return {}
    at = {(offset, kind): address for offset, kind, address in target}
    found = {}
    for reloc in body.relocs:
        if reloc.type not in (R_MIPS_HI16, R_MIPS_LO16) or reloc.symbol.startswith('.') or reloc.symbol in names:
            continue
        address = at.get((reloc.offset, reloc.type))
        if address is None:
            continue
        symbol, offset = net.symbols(proj['id']).name_at(address - reloc.addend)
        if offset == 0 and found.setdefault(reloc.symbol, symbol) != symbol:
            return {}   # one name for two addresses: not this body
    return found


def named_unit(net, proj, fn, unit, profile, header) -> str:
    """The unit with every static helper of it that the project has a function for under that function's name.

    The library's file calls its helpers by their own names, the project by address (`func_80001000`), and the judge looks
    every body of a unit up by the project's name (`private_unit`). `evidence` names the one helper it was asked about;
    the others (the caller's other statics, and what those call) are read from the compiled unit: each body that is the
    project's own function is compared with the game's copy, and its `jal`s that agree in place name the callee, which is
    then followed the same way. A pair whose sizes disagree is left as it is, so the judge refuses it with its own words."""
    from .. import compiler
    from ..project import compiler_config
    from ..toolchains import ToolchainError
    from . import predecessor_context
    from .function_names import rename_identifiers
    try:
        result = compiler.compile_source(compiler_config(Path(proj['root']), {'compiler': {**profile, 'timeout': 20}}),
                                         header, unit)
        if not result.ok:
            return unit
        found = predecessor_context.entries(result.obj)
    except (ToolchainError, OSError):
        return unit
    store = net.project_store(proj['id'])
    # (a name that means a function of another size here was left by the game the unit was reused from: paired below)
    rows = {name: row for name in found if (row := predecessor_context.named_row(net, proj, name)) is not None
            and row['size'] == found[name][2]}
    renames, queue = {}, list(rows)
    while queue:
        name = queue.pop()
        for symbol, address in _jal_targets(net, rows[name], result.obj, found, name):
            if symbol in rows or symbol in renames:
                continue
            callee = store.one('SELECT * FROM functions WHERE project_id=? AND vram=?', proj['id'], address)
            if callee is None or callee['size'] != found[symbol][2]:
                continue
            renames[symbol] = callee['name']
            rows[symbol] = callee   # followed under the unit's own name; the unit is renamed once, at the end
            queue.append(symbol)
    for name, row in rows.items():
        try:
            for names in (_data_names(net, proj, row, result.obj, name, found),
                          _callee_names(net, proj, row, result.obj, name, found)):
                renames.update({k: v for k, v in names.items() if k not in renames})
        except (OSError, KeyError, ValueError):
            continue
    return rename_identifiers(unit, renames) if renames else unit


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
        unit = named_unit(search.net, proj, fn, unit, profile, header)
        if not accepted(search.net, proj, fn, unit, profile, header):
            continue
        if deep_profiles.probe(search, agent, proj, fn, unit, profile, scored=True, review_variants=False) == 0:
            return True
    return False
