"""The fixed MIPS intrinsics (`arch/mips_debug_break.py`) for the SN Systems N64 toolchains, whose assembler is ASN64.

ASN64 reads a `break` operand as the instruction's whole 20-bit code, where GNU as reads it as the upper ten bits and
takes the lower ten after a comma (which ASN64 refuses). `break 1` from GNU as is word 0x0001000D; ASN64 writes 0x4D
for it, and the 0x0001000D (`break 1`) or 0x000101CD (`break 1, 7`) an SN-built game holds comes from `break 0x400`
and `break 0x407`. So the same macro names as every other MIPS toolchain (`__builtin_mips_debug_break_1()`,
`__builtin_mips_debug_break_1_7()`, the library's `__builtin_mips_debug_break()` for `break 9`), spelled with the
operand ASN64 needs. Still one fixed macro per code: submitted source never chooses an instruction.
"""
from decomprepair import mips_debug_break as _library

from ...arch import mips_debug_break as _break


def asn64_operand(code: int, low: int = 0) -> str:
    return str((code << 10) | low)


# the library's `break 9`, spelled for ASN64; its guard keeps the library's own GNU as spelling out
_NINE = ("#ifndef DECOMP_MIPS_DEBUG_BREAK\n#define DECOMP_MIPS_DEBUG_BREAK\n"
         f'#define __builtin_mips_debug_break() __asm__ volatile("break {asn64_operand(9)}" : : : "memory")\n'
         "#endif\n")
_NINE_USED = "__builtin_mips_debug_break()"


def header() -> str:
    """Every registered fixed operation, with every break code spelled for ASN64."""
    return _NINE + _library.header() + _break.codes_header(*_break.all_codes(), operand=asn64_operand)


def header_for(source: str) -> str:
    """Only the fixed operations the source names, and only the break codes it uses."""
    nine = _NINE if _NINE_USED in source.replace(" ", "") else ""
    return nine + _library.header_for(source) + _break.codes_header(*_break.used_codes(source), operand=asn64_operand)
