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


SN_IDS = ("sn-n64-281", "sn-n64-272-0001", "sn-n64-272-0001-as0004", "sn-n64-272-0004", "sn-n64-272-0006")
PAIR = "void f(int *p) { *p = 1; __builtin_mips_debug_break_1(); *p = 2; __builtin_mips_debug_break_1_7(); }"


def test_asn64_spells_each_code_as_the_whole_field():
    """ASN64 reads `break N` as the 20-bit code: `break 1, 7` (0x000101CD) is `break 1031`, `break 1` is `break 1024`."""
    from decompnet.consoles.n64 import sn64_intrinsics
    full = sn64_intrinsics.header()
    assert '#define __builtin_mips_debug_break_1() __asm__ volatile("break 1024"' in full
    assert '#define __builtin_mips_debug_break_1_7() __asm__ volatile("break 1031"' in full
    assert '#define __builtin_mips_debug_break() __asm__ volatile("break 9216"' in full
    assert full.index("break 9216") < full.index("break 9\"")  # its guard keeps the GNU as spelling out
    used = sn64_intrinsics.header_for(PAIR)
    assert '"break 1031"' in used and '"break 1024"' in used and "__builtin_mips_debug_break()" not in used
    assert "__builtin_mips_debug_break_31_7()" in full and "__builtin_mips_debug_break_1_8()" not in full


def test_gnu_as_26_gets_no_two_field_macros():
    """The KMC pack's GNU as 2.6 refuses `break 1,7`, so its header names no pair of fields."""
    assert "__builtin_mips_debug_break_1_7" not in mips_debug_break.header()
    assert mips_debug_break.header_for("void f(void) { __builtin_mips_debug_break_1_7(); }") == ""


def test_sn_toolchains_carry_the_asn64_spelling():
    for tid in SN_IDS:
        assert toolchains.get(tid).intrinsics == "decompnet.consoles.n64.sn64_intrinsics", tid


def test_pair_callers_are_c():
    check_source(PAIR)


@pytest.mark.parametrize("tid", SN_IDS)
def test_asn64_assembles_both_fields(tmp_path, tid):
    if toolchains.installed(tid) is None or toolchains.installed("wibo") is None:
        pytest.skip(f"needs installed {tid}")
    cfg = compiler_config(tmp_path, {"compiler": {"toolchain": tid,
                                                  "flags": ["-G0", "-mips3", "-O2", "-mgas", "-meb", "-mhard-float"]}})
    result = compile_source(cfg, "", PAIR + "\nvoid g(void) { __builtin_mips_debug_break(); }")
    assert result.ok, result.log
    code = extract_function(result.obj, "f").code
    words = struct.unpack(">" + "I" * (len(code) // 4), code)
    assert words.count(0x0001000D) == 1 and words.count(0x000101CD) == 1  # `break 1` and `break 1, 7`
    code = extract_function(result.obj, "g").code
    assert 0x0009000D in struct.unpack(">" + "I" * (len(code) // 4), code)  # the library's `break 9`
