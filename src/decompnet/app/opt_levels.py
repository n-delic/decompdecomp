"""Each -O level of a compiler, as flag sets that change nothing else: what the profile probe judges for every function.

A game built `-O2` by default had about 355 of its 820 matched functions at `-O1`, and dozens of "stuck" open ones
turned out to be among them, so the level is a thing to try for every function, not only where something points at it.
The levels of a compiler family are the ones flag search knows (engine/compilers.FLAG_LEVELS), plus `-O0`.

IDO's `-g3` counts as a level of its own. It keeps the optimiser but the assembler then leaves independent instructions
in the order the code generator wrote them (`li $a0,6; jal; li $a1,2`, where without it the second argument is loaded
first), which no spelling of the C reproduces. About 2,200 matched functions of four N64 games are `-O2 -g3`; in a fifth
game, whose default had no `-g3`, a dozen near-misses of 20 to 180 were exact as they stood with it added. `-g` is
another thing: IDO then ignores the `-O` level (docs/learnings/finding/ido-g3-keeps-codegen-order.md).
"""
from __future__ import annotations

import re

from .. import toolchains

LEVEL = re.compile(r'-O(?:\d|s|g)?(,[ps])?')  # (CodeWarrior writes -O4,p: the suffix stays)
LEVELS_MAX = 7  # the most other levels a family has: what an allowance for them has to hold
IDO_G3_LEVELS = ('-O2', '-O1')  # the levels -g3 is tried at besides the function's own, the most used first


def family(toolchain: str) -> str:
    from .engine.compilers import FLAG_FAMILIES
    return toolchains.compiler_family(toolchain) or next((f for prefix, f in FLAG_FAMILIES if toolchain.startswith(prefix)), 'gcc')


def levels(toolchain: str) -> tuple[str, ...]:
    """The compiler's levels, or () for a family flag search lists none for."""
    from .engine.compilers import FLAG_LEVELS
    known = FLAG_LEVELS.get(family(toolchain), ())
    return tuple(dict.fromkeys(('-O0', *known))) if known else ()


def ido_debug_twin(flags) -> list[str] | None:
    """IDO flags with `-g3` added, or taken away when they have it. None where it changes nothing: without an
    optimisation level, at `-O0`, and beside `-g`, which turns the level off."""
    flags = list(flags)
    level = next((f for f in reversed(flags) if LEVEL.fullmatch(f)), None)
    if level in (None, '-O0') or any(f in ('-g', '-g2') for f in flags):
        return None
    return [f for f in flags if f != '-g3'] if '-g3' in flags else ['-g3', *flags]


def ido_isa(toolchain: str, flags, words) -> list[str] | None:
    """IDO flags with the instruction set the target's code shows (mips_profile_evidence.mips_isa) in place of the other
    one, or None when they agree, nothing shows, or the compiler isn't IDO. The wrong one of `-mips1` and `-mips2` is at
    least one `nop` off at every load that is waited for, whatever the C: no level and no spelling is exact with it."""
    from ..arch.mips_profile_evidence import mips_isa
    flags = flags.split() if isinstance(flags, str) else list(flags)
    if family(toolchain) != 'ido' or not {'-mips1', '-mips2'} & set(flags):
        return None
    isa = mips_isa(words)
    return None if isa is None or isa in flags else [isa if f in ('-mips1', '-mips2') else f for f in flags]


def ido_refuted_isa(own_flags, toolchain: str, flags, words) -> list[str] | None:
    """`flags` in the instruction set the target shows, when they name one it refutes, else None: ido_isa's `-mips1` or
    `-mips2`, and a `-mips3` on a function whose own flags don't name it, over a target that shows one of the two and has
    no doubleword instruction. A kept attempt under `-O2 -mips3` at 6,687 was advised for a week to a function that was
    exact, from its machine draft and one rewrite, under `-O2 -mips2`."""
    from ..arch.mips_profile_evidence import has_doubleword, mips_isa
    flags = flags.split() if isinstance(flags, str) else list(flags)
    if (shown := ido_isa(toolchain, flags, words)) is not None:
        return shown
    own = own_flags.split() if isinstance(own_flags, str) else list(own_flags or ())
    if family(toolchain) != 'ido' or '-mips3' not in flags or '-mips3' in own or not words or has_doubleword(words) \
            or (isa := mips_isa(words)) is None:
        return None
    return [isa if f == '-mips3' else f for f in flags]


def ido_unshown_isa(toolchain: str, flags, words) -> list[str] | None:
    """IDO flags with the other of `-mips1` and `-mips2`, when the target's code shows neither: the two assemblers order
    some instructions differently, so a function can be exact only under the one its profile doesn't name, with nothing
    to tell (an N64 SDK routine of 39 instructions: 60 under `-mips1`, exact under `-mips2`).

    For `-mips3` flags over a target with no doubleword instruction, `-mips2`: IDO keeps unsigned values in 64-bit
    registers under `-mips3` (`dsll32`/`dsrl32`), so an N64 display-list drawer stood at 9,350 after 147 attempts and
    was exact at the second compile under `-mips2`. Only a trial: a `-mips3` range may be right for other functions."""
    from ..arch.mips_profile_evidence import has_doubleword, mips_isa
    flags = flags.split() if isinstance(flags, str) else list(flags)
    if family(toolchain) == 'ido' and '-mips3' in flags and words and not has_doubleword(words) and mips_isa(words) != '-mips1':
        return ['-mips2' if f == '-mips3' else f for f in flags]
    if family(toolchain) != 'ido' or not {'-mips1', '-mips2'} & set(flags) or not words or mips_isa(words) is not None:
        return None
    swap = {'-mips1': '-mips2', '-mips2': '-mips1'}
    return [swap.get(f, f) for f in flags]


def variants(toolchain: str, flags) -> list[list[str]]:
    """`flags` at each other level of the compiler: the level is replaced where it stands (added when the flags name
    none) and every other flag is kept. For IDO, also the function's own level and -O2/-O1 with `-g3` the other way."""
    flags = flags.split() if isinstance(flags, str) else list(flags)
    known, ido = levels(toolchain), family(toolchain) == 'ido'
    current = next((f for f in reversed(flags) if LEVEL.fullmatch(f)), None)
    if ido and not current and '-g' in flags:
        current = '-g'  # IDO's -g stands where its level does: `-g -O1` builds as -g, so a level added beside it is no probe
    suffix = (LEVEL.fullmatch(current)[1] or '') if current and current != '-g' else ''

    def at(level: str) -> list[str]:
        new = level + suffix if level.startswith('-O') else level  # (IDO's -g stands where its level did)
        return [new if f == current or LEVEL.fullmatch(f) else f for f in flags] if current else [*flags, new]
    out = [at(level) for level in known if not (current and current.split(',')[0] == level)]
    if ido:
        # the own level's twin first: the saved C was written for that level, so it is the likeliest to be exact
        out[:0] = [twin for twin in [ido_debug_twin(flags)] if twin]
        out += [twin for level in IDO_G3_LEVELS if level != current and (twin := ido_debug_twin(at(level)))]
    return [v for i, v in enumerate(out) if v != flags and v not in out[:i]]
