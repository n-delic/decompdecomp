"""Doubles in odd registers (a 64-bit FPU) are renamed so m2c never prints `(second half of f64)` (m2c_fp64.py)."""
import re

import pytest

from decompnet import m2c_fp64

DOUBLE_IN_ODD = """glabel f
/* 0 80000000 44851000 */  mtc1       $a1, $f2
/* 4 80000004 D421FBA8 */  ldc1       $f1, %lo(D_800AFBA8)($at)
/* 8 80000008 46001021 */  cvt.d.s    $f0, $f2
/* c 8000000C 46210002 */  mul.d      $f0, $f0, $f1
/* 10 80000010 46200020 */  cvt.s.d    $f0, $f0
/* 14 80000014 03E00008 */  jr         $ra
/* 18 80000018 E4800004 */  swc1       $f0, 0x4($a0)
"""


def registers(text):
    return re.findall(r'\$f\d+', text)


def test_a_double_in_an_odd_register_moves_to_a_pair_nobody_else_uses():
    out = m2c_fp64.pair_free(DOUBLE_IN_ODD)
    load = next(line for line in out.splitlines() if 'ldc1' in line)
    number = int(re.search(r'\$f(\d+)', load)[1])
    assert number % 2 == 0 and number not in (0, 2, 12, 14)
    assert 'mul.d      $f0, $f0, $f%d' % number in out
    assert '$f2' in out  # the single and the even double that were fine keep their names


def test_a_single_beside_an_even_double_is_renamed_so_the_double_keeps_its_pair_to_itself():
    asm = ("lwc1 $f1, 0x638($a0)\ncvt.d.s $f0, $f1\nlwc1 $f2, 0($a1)\nsub.s $f0, $f1, $f2\n"
           "swc1 $f0, 0($a0)\ncvt.d.s $f0, $f0\n")
    out = m2c_fp64.pair_free(asm)
    assert out != asm and out.splitlines()[1].startswith('cvt.d.s $f0, $f')
    assert '$f1' not in out


def test_code_without_a_clash_is_returned_unchanged():
    single = "lwc1 $f0, 0($a0)\nlwc1 $f2, 4($a0)\nadd.s $f0, $f0, $f2\n"
    assert m2c_fp64.pair_free(single) is single
    even = "ldc1 $f2, 0($a0)\nmul.d $f0, $f2, $f2\nsdc1 $f0, 8($a0)\n"
    assert m2c_fp64.pair_free(even) is even


def test_two_words_of_a_32_bit_double_stay_a_pair():
    pair = "lwc1 $f1, 0($a0)\nlwc1 $f0, 4($a0)\nadd.d $f0, $f0, $f0\nsdc1 $f0, 8($a0)\n"
    assert m2c_fp64.pair_free(pair) == pair


def test_adjacent_singles_that_no_double_reads_are_split_so_m2c_does_not_fuse_them():
    vector = "lwc1 $f5, 0($a1)\nlwc1 $f4, 4($a1)\nmul.s $f5, $f5, $f4\nswc1 $f5, 0($a0)\n"
    out = m2c_fp64.pair_free(vector)
    assert out != vector
    assert not ({5, 4} <= {int(n) for n in re.findall(r'\$f(\d+)', out)})


def test_unset_stack_and_saved_register_reads_are_declared_locals():
    from decompnet import seeds
    src = ("void f(void *arg0) {\n    s32 sp20;\n\n    sp20 = 0;\n    g(arg0, sp20, sp24, unksp28);\n"
           "    if (saved_reg_s0 != 0) { return; }\n}\n")
    out = seeds.declare_unset_reads(src, "f")
    assert "    s32 sp24;\n" in out and "    s32 unksp28;\n" in out and "    s32 saved_reg_s0;\n" in out
    assert out.count("s32 sp20;") == 1  # the declared slot is not declared again
    assert seeds.declare_unset_reads(out, "f") == out
    assert seeds.declare_unset_reads("int x;\n", "f") == "int x;\n"


def test_two_moves_with_a_conversion_between_them_are_two_values_not_one_double():
    code = ("mtc1 $v0, $f2\ncvt.d.w $f2, $f2\nmtc1 $v1, $f3\ncvt.s.w $f3, $f3\nadd.s $f0, $f3, $f4\n"
            "add.d $f2, $f2, $f0\n")
    out = m2c_fp64.pair_free(code)
    assert out != code and '$f3' not in out


def test_stack_saves_of_callee_saved_registers_do_not_count_as_doubles_in_use():
    code = ("sdc1 $f20, 0x20($sp)\nsdc1 $f21, 0x28($sp)\nldc1 $f3, 0($a0)\nmul.d $f0, $f0, $f3\n"
            "ldc1 $f20, 0x20($sp)\nldc1 $f21, 0x28($sp)\n")
    _, doubles, singles, _ = m2c_fp64._scan(code)
    assert 20 not in doubles and 21 not in doubles and doubles == {0, 3}
    out = m2c_fp64.pair_free(code)
    assert '$f3' not in out and out.count('$f20') == 2 and out.count('$f21') == 2


def test_a_single_kept_in_a_saved_register_is_never_moved_into_a_temporary():
    saved = "".join(f"lwc1 $f{n}, {4 * n}($a0)\nadd.s $f{n}, $f{n}, $f{n}\n" for n in range(20, 32))
    code = saved + "ldc1 $f20, 0($a1)\nadd.d $f0, $f20, $f20\n"
    assert m2c_fp64.pair_free(code) == code  # no saved register is free: the code stays as it is


def test_a_double_zero_built_from_the_zero_register_stays_a_pair():
    # -mfp32: renaming $f1 away left m2c reading an unset register in every comparison with 0.0
    zero = "mtc1 $zero, $f0\nmtc1 $zero, $f1\nc.eq.d $f14, $f0\nc.lt.d $f0, $f12\n"
    assert m2c_fp64.pair_free(zero) == zero


def test_two_single_zeros_no_double_reads_are_still_split():
    singles = "mtc1 $zero, $f4\nmtc1 $zero, $f5\nswc1 $f4, 0($a0)\nswc1 $f5, 4($a0)\n"
    assert '$f5' not in m2c_fp64.pair_free(singles)


def test_two_zero_words_glued_into_a_double_are_a_zero():
    from decompnet import m2c_types
    assert m2c_types.repair("x = (a != GLUE_F64(0U, 0U));") == "x = (a != 0.0);"
    assert m2c_types.repair("x = GLUE_F64(var, 0U);") == "x = GLUE_F64(var, 0U);"


HIGH, LOW = "    lui $at, 0xC000\n    mtc1 $at, $f7\n", "    mtc1 $zero, $f6\n"


@pytest.mark.parametrize("load", [
    HIGH + LOW,
    HIGH + "    swc1 $f12, 0($a1)\n" + LOW,
    "    lui $at, 0xC000\n" + LOW + "    addiu $t0, $zero, 0x1\n    addiu $t1, $zero, 0x2\n    mtc1 $at, $f7\n",
    HIGH + "    beqz $a0, .L1\n    nop\n    sw $a0, 0($a1)\n.L1:\n" + LOW,  # a label between
    HIGH + "    beqz $a0, .L1\n" + LOW + "    sw $a0, 0($a1)\n.L1:\n",  # the low word in a delay slot
    "    lwc1 $f6, 0($a1)\n    swc1 $f6, 4($a1)\n" + HIGH + "    nop\n    nop\n" + LOW,  # the register held a single
    "    cvt.d.s $f6, $f12\n    sdc1 $f6, 0x10($a1)\n" + HIGH + "    nop\n    nop\n" + LOW,  # and another double
])
def test_a_constant_written_a_word_at_a_time_keeps_its_value(load):
    """IDO -mips1: the draft compared with 0.0 (or an unset register) where the code compares with -2.0."""
    from decompnet import seeds
    if not seeds.available():
        pytest.skip("m2c is not installed")
    asm = "glabel f\n" + load + "    lwc1 $f8, 8($a1)\n    cvt.d.s $f4, $f8\n    add.d $f0, $f4, $f6\n    jr $ra\n    nop\n"
    source = seeds.run_m2c(asm, "f", "mips-ido-c", valid=True, strict=True)
    assert "-2.0" in source and "unset_f" not in source


@pytest.mark.parametrize("asm", [
    DOUBLE_IN_ODD,  # a double in an odd register
    "lwc1 $f1, 0($a0)\ncvt.d.s $f0, $f1\nadd.d $f0, $f0, $f0\n",  # a double beside a single
    # two singles on one path, a double in the same registers on another
    "lwc1 $f0, 0($a0)\nlwc1 $f1, 8($a0)\nadd.s $f0, $f0, $f1\nlwc1 $f0, 0($a0)\nb .L2\nnop\n.L1:\nmul.d $f2, $f0, $f0\n.L2:\n",
])
def test_64_bit_code_is_still_renamed_as_before(asm):
    assert not m2c_fp64._word_pairs(asm)
    assert m2c_fp64.pair_free(asm) == m2c_fp64.pair_free(asm, word_pairs=False) != asm


def test_a_likely_branchs_slot_is_not_what_the_code_after_it_reads():
    assert not m2c_fp64._word_pairs("lwc1 $f1, 0($a0)\nbnezl $a1, .L1\nlwc1 $f0, 4($a0)\nadd.d $f2, $f0, $f0\n")
