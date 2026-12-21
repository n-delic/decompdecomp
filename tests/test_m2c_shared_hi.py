"""One `lui` shared by several symbols' accesses: m2c named every access by the `lui`'s symbol (m2c_shared_hi.py)."""
import re

import pytest

from decompnet import m2c_fp64, m2c_shared_hi, seeds
from decompnet.app.engine import briefs

from .test_overlay_drafts import network  # noqa: F401

STORES = """glabel f
    lui $a2, %hi(D_80100000)
    sw $a0, %lo(D_80100000)($a2)
    sw $a1, %lo(D_80100004)($a2)
    jr $ra
    nop
"""
AT_STORES = STORES.replace("$a2", "$at")
RETURN = "    jr $ra\n    nop\n"


def draft(asm, target="mips-ido-c"):
    if not seeds.available():
        pytest.skip("m2c is not installed")
    return seeds.run_m2c("glabel f\n" + asm.removeprefix("glabel f\n"), "f", target, valid=True, strict=True)


@pytest.mark.parametrize("asm", [STORES, AT_STORES])
def test_the_second_symbol_is_reached_on_its_own(asm):
    out = m2c_shared_hi.split(asm)
    assert "sw $a0, %lo(D_80100000)(" in out
    assert "    sw $a1, %gp_rel(D_80100004)($gp)\n" in out
    assert len(out.splitlines()) == len(asm.splitlines())  # nothing added: a delay slot and $at stay as they were


def test_an_address_of_another_symbol_and_a_splat_comment_prefix():
    asm = "/* 0 80000000 */  lui $a0, %hi(D_80100000)\n/* 4 80000004 */  addiu $a1, $a0, %lo(D_80100004)\n"
    assert "addiu $a1, $gp, %gp_rel(D_80100004)" in m2c_shared_hi.split(asm)


@pytest.mark.parametrize("asm", [
    "lui $a2, %hi(D_80100000)\nsw $a0, %lo(D_80100000)($a2)\njr $ra\nnop\n",
    "lui $a2, %hi(D_80100000)\naddu $a2, $a2, $v0\nlw $v1, %lo(D_80100004)($a2)\n",  # an index: not the plain symbol
    "lui $at, %hi(D_80100000)\nlwc1 $f5, %lo(D_80100000)($at)\nlwc1 $f4, %lo(D_80100000 + 0x4)($at)\nadd.d $f0, $f4, $f4\n",
    "lui $at, %hi(D_80100000)\nsw $a0, %lo(D_80100000)($at)\nlui $at, %hi(D_80100004)\nsw $a1, %lo(D_80100004)($at)\n",
])
def test_other_code_is_untouched(asm):
    assert m2c_shared_hi.split(asm) == asm
    assert not m2c_shared_hi.applies(asm, "mips-ido-c")


def test_a_lui_is_followed_to_the_label_its_branch_goes_to():
    asm = ("lui $at, %hi(D_80100000)\nbeqz $a0, .L80000020\nsw $a0, %lo(D_80100000)($at)\naddiu $at, $zero, 0x1\n"
           "b .L80000030\nnop\n.L80000020:\nsw $a1, %lo(D_80100004)($at)\n.L80000030:\njr $ra\nnop\n")
    assert "sw $a1, %gp_rel(D_80100004)($gp)" in m2c_shared_hi.split(asm)


@pytest.mark.parametrize("target", ["mips-ido-c", "mips-gcc-c", "mipsel-gcc-c", "mipsee-gcc-c"])
@pytest.mark.parametrize("body, expected", [
    ("sw $zero, %lo(D_80100000)($at)\nsw $a0, %lo(D_80100004)($at)\n", ["D_80100000 = 0;", "D_80100004 = arg0;"]),
    ("lw $t0, %lo(D_80100000)($at)\nlw $t1, %lo(D_80100004)($at)\naddu $v0, $t0, $t1\n", ["D_80100000 + D_80100004"]),
    ("lwc1 $f4, %lo(D_80100000)($at)\nswc1 $f4, %lo(D_80100004)($at)\n", ["D_80100004 = D_80100000;"]),
    # a call between, with the second access in its delay slot
    ("sw $a0, %lo(D_80100000)($at)\njal g\nsw $a1, %lo(D_80100004)($at)\n", ["D_80100000 = arg0;", "D_80100004 = arg1;"]),
    # a branch between, with the second access in its delay slot
    ("sw $a0, %lo(D_80100000)($at)\nbeqz $a0, .L80000040\nsw $a1, %lo(D_80100004)($at)\njal g\nnop\n.L80000040:\n",
     ["D_80100000 = arg0;", "D_80100004 = arg1;"]),
])
def test_the_draft_names_both_globals(target, body, expected):
    source = draft("lui $at, %hi(D_80100000)\n" + body + RETURN, target)
    assert all(text in source for text in expected), source


def test_doubles_with_a_register_each_keep_their_own_symbol():
    source = draft("lui $at, %hi(D_80100000)\nldc1 $f4, %lo(D_80100000)($at)\nsdc1 $f4, %lo(D_80100008)($at)\n" + RETURN)
    assert "D_80100008 = D_80100000;" in source


@pytest.mark.parametrize("words", [
    "lwc1 $f5, %lo(D_80100000)($at)\nlwc1 $f4, %lo(D_80100004)($at)\n",
    "lwc1 $f4, %lo(D_80100004)($at)\nlwc1 $f5, %lo(D_80100000)($at)\n",
    "lwc1 $f4, %lo(D_80100004)($at)\naddiu $t0, $zero, 0x1\nlwc1 $f5, %lo(D_80100000)($at)\n",
    "lwc1 $f5, %lo(D_80100000)($at)\nlwc1 $f4, %lo(.L80100004)($at)\n",
])
@pytest.mark.parametrize("high", ["D_80100000", "D_80100004"])
def test_a_double_whose_words_have_a_symbol_each_is_one_double(words, high):
    source = draft(f"lui $at, %hi({high})\n" + words + "add.d $f0, $f4, $f4\n" + RETURN)
    assert "extern f64 D_80100000;" in source and "D_80100004" not in source and "M2C_BITWISE" not in source


@pytest.mark.parametrize("between", ["add.s $f6, $f4, $f4", "lui $at, 0x3F80"])
def test_a_doubles_words_are_not_joined_over_what_could_change_them(between):
    asm = f"lwc1 $f4, %lo(D_80100004)($at)\n{between}\nlwc1 $f5, %lo(D_80100000)($at)\nadd.d $f0, $f4, $f4\n"
    assert m2c_fp64.join_words(asm) == asm


def test_only_the_drafts_that_named_a_wrong_global_are_made_again(network, monkeypatch):  # noqa: F811
    net, proj, fn = network
    target = seeds.m2c_target(net.cfg(proj)["compiler"]["toolchain"])
    assert target.startswith("mips-")

    def key(asm):
        return net._draft_plan({**fn, "asm": asm}, proj)[0]

    own = AT_STORES.replace("    sw $a1", "    lui $at, %hi(D_80100004)\n    sw $a1")
    now = [key(asm) for asm in (AT_STORES, STORES, own)]
    monkeypatch.setattr(briefs.m2c_shared_hi, "applies", lambda *_: False)
    before = [key(asm) for asm in (AT_STORES, STORES, own)]
    # (STORES was already read right on the N64)
    assert [a == b for a, b in zip(now, before)] == [False, True, True]


def test_a_draft_of_a_little_endian_console_is_made_again_for_any_register():
    assert m2c_shared_hi.applies(STORES, "mipsel-gcc-c") and not m2c_shared_hi.applies(STORES, "mips-gcc-c")
    assert re.search(r"%gp_rel\(D_80100004\)", m2c_shared_hi.split(STORES, paired=False))


@pytest.mark.parametrize("name", ["D_80100000", "block"])
@pytest.mark.parametrize("op, kind", [("sb", "s8"), ("sw", "s32")])
def test_offsets_of_one_symbol_through_at_stay_apart(name, op, kind):
    source = draft(f"lui $at, %hi({name} + 0x34)\n{op} $a0, %lo({name} + 0x34)($at)\n{op} $a1, %lo({name} + 0x38)($at)\n"
                   f"{op} $a2, %lo({name} + 0x3C)($at)\n" + RETURN)
    for argument, offset in enumerate(("0x34", "0x38", "0x3C")):
        assert f"M2C_FIELD(&{name}, {kind} *, {offset}) = arg{argument};" in source


@pytest.mark.parametrize("name", ["D_80100000", "block"])
@pytest.mark.parametrize("between", ["", "addiu $t0, $zero, 0x1\n", "sw $a0, 0($a1)\n"])
@pytest.mark.parametrize("offset, value", [(0, "2.0 * {}"), (8, "2.0 * M2C_FIELD(&{}, f64 *, 8)")])
def test_a_doubles_words_at_offsets_of_one_symbol_are_one_double(name, between, offset, value):
    low = f"{name} + 0x{offset:X}" if offset else name
    source = draft(f"lui $at, %hi({name})\nlwc1 $f5, %lo({low})($at)\n{between}lwc1 $f4, %lo({name} + 0x{offset + 4:X})($at)\n"
                   "add.d $f0, $f4, $f4\n" + RETURN)
    assert value.format(name) in source and "M2C_BITWISE" not in source


def test_two_words_a_branch_keeps_apart_both_name_the_double():
    """m2c reads the double at the even register's word: named by its own address, that was half a double too far."""
    asm = ("lui $at, %hi(D_80100000)\nlwc1 $f5, %lo(D_80100000)($at)\nbeqzl $a0, .L80000040\n"
           "lwc1 $f4, %lo(D_80100004)($at)\njal g\nnop\n.L80000040:\nadd.d $f0, $f4, $f4\n")
    joined = m2c_fp64.join_words(asm)
    assert "beqzl $a0, .L80000040\nlwc1 $f4, %lo(D_80100000)($at)" in joined


def test_drafts_that_lost_a_constant_are_made_again():
    apart = "lui $at, 0xC000\nmtc1 $at, $f7\nnop\nnop\nmtc1 $zero, $f6\nc.le.d $f4, $f6\n"
    beside = "lui $at, 0xC000\nmtc1 $at, $f7\nmtc1 $zero, $f6\nc.le.d $f4, $f6\n"
    assert m2c_shared_hi.applies(apart, "mips-ido-c")
    assert not m2c_shared_hi.applies(beside, "mips-ido-c")


@pytest.mark.parametrize("value, stored", [("", "arg0"), ("lui $t0, 0x3FF0\nmtc1 $t0, $f13\nmtc1 $zero, $f12\n", "1.0"),
                                           ("add.d $f12, $f12, $f12\n", "arg0")])
def test_a_double_that_is_only_stored_stays_one_in_the_return_s_delay_slot_too(value, stored):
    source = draft(value + "lui $at, %hi(D_80100000)\nswc1 $f13, %lo(D_80100000)($at)\njr $ra\n"
                   "swc1 $f12, %lo(D_80100000 + 0x4)($at)\n")
    assert "extern f64 D_80100000;" in source and stored in source and "M2C_FIELD" not in source
