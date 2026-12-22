---
title: A collision step's triangle-test argument staged before a store, a float test as its negated opposite and a u16 run count (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 312-instruction N64 collision step, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. It moves a position towards a
goal at most 5 units a pass (`vec3Length`, then `5.0f / len`), looks the step's quad-tree cell up (the same lookup,
`splitRunTableByValue` and `func_800AE884` triangle loop as a matched neighbour that uses the same three globals), pushes
the point out of each triangle it hits (`mulMat3Vec3` into the triangle's frame, the frame's second row scaled by
`0.25f - t`), and repeats through two `goto` loops before writing the result back and returning the cell. The saved
best was an m2c draft at 5401 after 38 attempts.

The source change, and the measured result before and after (scores, the judge used):

A clean rewrite from the target with the twin's types (`f32 *` vectors, `u16 sp20[36]` triangle list, `s16` quadrant,
`f32 spB8[10]` frame) judged 1362 at the first compile. Four edits, each better alone (app judge, `fast_judge.py`):

| edit | alone | all four |
| :-- | --: | --: |
| `D_800F7794 + sp20[i] * 0x18` staged in a local set before `spE4 = 5.0f;` (the store before the call) | 565 | |
| `if (sp78[1] < 0.0f)` as `if (!(sp78[1] >= 0.0f))` (target `c.le.s zero, y; bc1t`) | 962 | |
| `u8 count = *p;` (passed to `splitRunTableByValue`, the loop bound) as `u16` (target `andi $s0, $s5, 0xFFFF`) | 1212 | |
| `sp98[k] += spA8[k];` as `sp98[k] = spA8[k] + sp98[k];` (three sites) | 1347 | 0 |

The staged argument was found by a grid over the call's setup (512 candidates, one worker): the target loads the
global and shifts the index before the `swc1` of `5.0f` and the outgoing stack arguments; written inline, the sum is
expanded with the call and comes after them. A block-scoped `s32 f_arg = ...;` at the loop body's top scores 0 as well.

decomp-repair #4590 (merged, not yet pinned) has the first three as JSON rules (`global_sum_argument_before_store`,
`float_literal_test_negated_opposite`, a second site of `byte_local_halfword_mask_u16`); with `compound_value_first`,
`prove_chain.py --max-judged 0` goes 1362 -> 565 -> 165 -> 15 -> 0 from the rewrite.

Failed experiments that would otherwise be repeated:

- A two-float array for the call's fifth and sixth arguments (`f32 spE4[2]`, `spE4, &spE4[1]`), m2c's guess: no better
  than two scalars (797 without the staged argument, 7 with it).
- The local set after `spE4 = 5.0f;` instead of before it: 797, no better than the inline sum.
- Before the rules, the library's default modules and all 999 rules on main did not propose the first three edits.

What is controlled evidence and what is one function:

One function; each edit's score alone and together is measured with the app's judge. That KMC GCC 2.7.2 emits a
float test as written and does not turn `y < 0.0f` into `!(y >= 0.0f)` is an observation from this function's
compare, not read in the compiler's source.
