"""The fixed MIPS debugger breakpoints of the legacy GNU C toolchain: the library's `decomprepair.mips_debug_break`
(`__builtin_mips_debug_break()`, `break 9`, and the other fixed operations) plus one fixed macro per other break code.

A target holding `break 1` (a trap with its own code) never matches the library's `break 9`, so the `mips_break_code`
repair spells it `__builtin_mips_debug_break_1();`; a target holding both fields (`break 1, 7`) is
`__builtin_mips_debug_break_1_7();` (second field 1 to `MAX_LOW`), spelled only where the assembler can write it
(ASN64: consoles/n64/sn64_intrinsics.py; GNU as 2.6, the KMC pack's, refuses a second field). Each code is its own fixed macro, never a parameter: a macro that
pasted its argument into the assembly string would let submitted source choose an instruction, which the library's
intrinsics deliberately don't (tests/test_mips_debug_break.py). Codes 0 to 31 are spelled (`MAX_CODE`; the repair
proposes no other); unused macros emit no machine code. Both names, this one and the library's, stay importable, and the
library's functions are re-exported so a caller reads this module as it did the alias that stood here.
"""
import re

from decomprepair import mips_debug_break as _library
from decomprepair.mips_debug_break import *  # noqa: F401,F403

MAX_CODE = 31
MAX_LOW = 7
_USED = re.compile(r"__builtin_mips_debug_break_(\d+)\b(?!_)")
_USED_PAIR = re.compile(r"__builtin_mips_debug_break_(\d+)_(\d+)\b")


def gas_operand(code: int, low: int = 0) -> str:
    """GNU as: `break CODE` fills the upper field (GNU as 2.6 takes no second one)."""
    return f"{code}"


def codes_header(codes, pairs=(), operand=gas_operand) -> str:
    """One fixed macro per break code (and per pair of fields), the operand spelled for the toolchain's assembler."""
    wanted = sorted(c for c in set(codes) if 0 <= c <= MAX_CODE and c != 9)
    two = sorted(p for p in set(pairs) if 0 <= p[0] <= MAX_CODE and 1 <= p[1] <= MAX_LOW)
    if not wanted and not two:
        return ""
    lines = [f'#define __builtin_mips_debug_break_{c}() __asm__ volatile("break {operand(c)}" : : : "memory")\n'
             for c in wanted]
    lines += [f'#define __builtin_mips_debug_break_{c}_{low}() '
              f'__asm__ volatile("break {operand(c, low)}" : : : "memory")\n' for c, low in two]
    return ("#ifndef DECOMP_MIPS_DEBUG_BREAK_CODES\n#define DECOMP_MIPS_DEBUG_BREAK_CODES\n" + "".join(lines)
            + "#endif\n")


def all_codes():
    """Every code and pair of fields `header()` spells."""
    return range(MAX_CODE + 1), [(c, low) for c in range(MAX_CODE + 1) for low in range(1, MAX_LOW + 1)]


def used_codes(source: str):
    """The codes and pairs of fields the source names."""
    return ([int(c) for c in _USED.findall(source)],
            [(int(c), int(low)) for c, low in _USED_PAIR.findall(source)])


def header() -> str:
    """Every registered fixed operation, with every break code spelled."""
    return _library.header() + codes_header(all_codes()[0])


def header_for(source: str) -> str:
    """Only the fixed operations the source names, and only the break codes it uses."""
    return _library.header_for(source) + codes_header(used_codes(source)[0])
