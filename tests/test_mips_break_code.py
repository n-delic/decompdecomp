"""A breakpoint with the target's own code: `break 1` is not the library's fixed `break 9`.

The `mips_break_code` repair (decomp-repair, Rust) spells each breakpoint `__builtin_mips_debug_break_<N>();`; the app's
fixed header defines those macros, one per code, so a submission can never pick an instruction.
"""
import struct

import pytest

from decompnet import toolchains
from decompnet.arch import mips_debug_break
from decompnet.compiler import SourceRejected, check_source, compile_source
from decompnet.elfobj import extract_function
from decompnet.project import compiler_config

CALL = "void f(int *p) { *p = 1; __builtin_mips_debug_break_1(); *p = 2; }"


def test_every_small_code_is_a_fixed_macro_and_nine_stays_the_librarys():
    full = mips_debug_break.header()
    for code in (0, 1, 6, 7, 31):
        assert f'#define __builtin_mips_debug_break_{code}() __asm__ volatile("break {code}"' in full
    assert "__builtin_mips_debug_break_32" not in full
    assert full.count("#define __builtin_mips_debug_break()") == 1  # the library's break 9, not redefined


def test_header_for_names_only_the_codes_the_source_uses():
    assert mips_debug_break.header_for("void f(void) { g(); }") == ""
    header = mips_debug_break.header_for(CALL)
    assert '"break 1"' in header and '"break 2"' not in header
    assert "__builtin_mips_debug_break()" not in header  # nothing else is dragged in
    assert mips_debug_break.header_for("void f(void) { __builtin_mips_debug_break_99(); }") == ""


def test_callers_are_c_and_cannot_choose_an_instruction():
    check_source(CALL)
    for source in ('void f(void) { __asm__("break 1"); }',
                   '#define __builtin_mips_debug_break_1() __asm__("nop")\nvoid f(void){}'):
        with pytest.raises(SourceRejected, match="inline assembly"):
            check_source(source)


def test_the_breakpoint_assembles_with_its_own_code(tmp_path):
    if toolchains.installed("gcc-2.7.2-kmc") is None:
        pytest.skip("needs installed legacy MIPS GCC")
    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": "gcc-2.7.2-kmc",
                                                  "flags": ["-G0", "-mips3", "-mgp32", "-mfp32", "-O1", "-g"]}})
    result = compile_source(cfg, "", CALL)
    assert result.ok, result.log
    code = extract_function(result.obj, "f").code
    words = struct.unpack(">" + "I" * (len(code) // 4), code)
    assert words.count(0x0001000D) == 1 and 0x0009000D not in words  # `break 1`, not the library's `break 9`


def test_the_repair_gives_a_breakpoint_the_targets_code():
    from decomprepair import registry
    repair = next((r for r in registry.declared() if r.module == "mips_break_code"), None)
    if repair is None:
        pytest.skip("needs the decomprepair release with mips_break_code")
    source = "void f(void) {\n    __builtin_mips_debug_break();\n}\n"
    (family, rewritten), = repair.variants(source, "f", "mips", "jal x\nbreak 1\nnop\n")
    assert family == "mips_break_code" and "__builtin_mips_debug_break_1();" in rewritten
    assert repair.variants(source, "f", "mips", "break 9\n") == []
