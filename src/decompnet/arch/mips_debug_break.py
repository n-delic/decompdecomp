"""The fixed MIPS debugger breakpoints of the legacy GNU C toolchain: the library's `decomprepair.mips_debug_break`
(`__builtin_mips_debug_break()`, `break 9`, and the other fixed operations) plus one fixed macro per other break code.

A target holding `break 1` (a trap with its own code) never matches the library's `break 9`, so the `mips_break_code`
repair spells it `__builtin_mips_debug_break_1();`. Each code is its own fixed macro, never a parameter: a macro that
pasted its argument into the assembly string would let submitted source choose an instruction, which the library's
intrinsics deliberately don't (tests/test_mips_debug_break.py). Codes 0 to 31 are spelled (`MAX_CODE`; the repair
proposes no other); unused macros emit no machine code. Both names, this one and the library's, stay importable, and the
library's functions are re-exported so a caller reads this module as it did the alias that stood here.
"""
import re

from decomprepair import mips_debug_break as _library
from decomprepair.mips_debug_break import *  # noqa: F401,F403

MAX_CODE = 31
_USED = re.compile(r"__builtin_mips_debug_break_(\d+)\b")


def _define(code: int) -> str:
    return f'#define __builtin_mips_debug_break_{code}() __asm__ volatile("break {code}" : : : "memory")\n'


def _codes_header(codes) -> str:
    wanted = sorted(c for c in set(codes) if 0 <= c <= MAX_CODE and c != 9)
    return ("#ifndef DECOMP_MIPS_DEBUG_BREAK_CODES\n#define DECOMP_MIPS_DEBUG_BREAK_CODES\n"
            + "".join(_define(c) for c in wanted) + "#endif\n") if wanted else ""


def header() -> str:
    """Every registered fixed operation, with every break code spelled."""
    return _library.header() + _codes_header(range(MAX_CODE + 1))


def header_for(source: str) -> str:
    """Only the fixed operations the source names, and only the break codes it uses."""
    return _library.header_for(source) + _codes_header(int(c) for c in _USED.findall(source))
