---
title: IDO -O2 float code, register rows after a test: the wrapped value, the tested field and both arms' scale are one f32 local (draft 1661 -> 0)
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: observation
date: 2026-12-22
families: float_wrap_double_mirror_while, float_local_shared_by_scale_arms, call_sum_spilled_operand_inline, inferred_record_layout, join_store_into_leaves, unread_stack_scalars_drop, spilled_scalars_declared_last
---

What the function (or case) looked like and the exact compiler and flags:
A 121-instruction N64 hue/saturation/lightness to RGB conversion: wrap `hue * 3` into 0..3, four calls of a falloff
function, then two arms that scale the three results. It was listed under `-O1 -mips1` (saved best 9977), but the target has
`sdc1`, `bc1fl` and `bc1tl`: `-O2 -mips2`. The closest saved C there scored 1157 and only its register rows were left.

The tell in the target: `$f20` holds the promoted hue across the calls and then, after them, the promoted saturation
(`cvt.d.s $f20, $f18; c.le.d $f20, ...`); `$f12` holds the wrapped hue, then the scale factor in both arms. One register for
several unrelated values is one source variable.

The source change, and the measured result before and after (scores, `fast_judge.py`, then the app at 0):

| Edit, from a short plain C written with one local per value | Score |
| --- | --- |
| `while (h > 3.0) { h -= 3.0; }` on the f32 itself, `x = f(h) + f(h - 3.0);` | 1055 |
| the scale factor held in `h` in both arms | 1025 |
| `h = a[1]; if (h <= 0.5)`, the `else` arm reading `h` too | 1095 |
| the same with the `else` arm reading `a[1]` again | 85 |
| that and the scale factor in `h` | 40 |
| the parameters as records, `a->s`, `b->r`, not `a[1]`, `b[0]` | 0 |

At 40 two `mul.d` had their operands the other way round. With subscripts swapping them in the C did nothing (four spellings,
all 40; `h *= ...` 35). With record members the written order counts (0, 5, 35 and 40 for the four).

From m2c's draft the library now goes the whole way: 1661, 1317 (`float_wrap_double_mirror_while`), 968
(`float_local_shared_by_scale_arms`), 966 (`call_sum_spilled_operand_inline`), 936 (`inferred_record_layout` twice), 12
(`join_store_into_leaves`), 5 (`unread_stack_scalars_drop`), 0 (`spilled_scalars_declared_last`). `inferred_record_layout`, `join_store_into_leaves`
and `unread_stack_scalars_drop` were there already; the others, with `float_wrap_double_mirror_kept` for any other number of
later reads of the copy, are the rules of RetroReversing/decomp-repair#4427.

Failed experiments that would otherwise be repeated:
Keeping the f64 copy as the loops' variable (`d = (f64)(f32)(d - 3.0);`) stayed at 1157 in the spellings earlier agents tried. Dropping the
unread word of the hand-written C moves the stack slots (54 against 40): every declared scalar has a frame home, even one that stays
in a register. The chain's final C has the same number of words with every local used, so no unread word is needed: the value
stored last in each arm has a local.
A home map that lets unread locals follow the spilled ones ("locals below the deepest used home cost nothing") does
not hold here: the compiler's own slot for the first call's result lies below every declared local, so unread ones must go.

What is controlled evidence and what is one function:
One function, each edit judged alone and together. How IDO orders commutative operands is a hypothesis from these scores.
