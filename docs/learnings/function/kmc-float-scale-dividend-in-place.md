---
title: A float scale's dividend divided in place keeps the constant in $f0 (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 57-instruction N64 sound-speed leaf, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2` (the project's profile). It scales
a signed byte global by `1/40`, times the truncated sum of a three-factor float product (two table elements and a float
global) and a converted integer (`n * 0xCC6`). The saved best was m2c's one expression,
`temp = (s32) (((f32) G / 40.0f) * (f32) (s32) (((a[i][j] * b[i][k]) * g) + (f32) (n * 0xCC6)));`, at 115: every
instruction right, float registers only. The target loads 40.0 into `$f0`, converts into `$f6` and divides
`div.s $f6, $f6, $f0` after the first factor's `lwc1 $f2` and before the second's `lwc1 $f0`; then the last product
is `mul.s $f4, $f4, $f2` (in the global's register) and the sum `add.s $f0, $f0, $f4` (in the converted integer's).

Why (read in the `-dS` dump, `passes.py --sched-verbose`, and the `.lreg` table): sched1 boosts an insn whose
destination pseudo is set exactly once (`birthing_insn_p`, the 7f000001 priority). The div and both factor loads are
all boosted, and the div's greater hazard launches it first (it is emitted last of the three), so 40.0 lives across
both loads and, allocated last (2 refs over 38 insns), finds `$f0` taken: it gets `$f6`. With the quotient's variable
set twice the div is not boosted, the second factor's load follows it, and 40.0 and that load share `$f0`. Under
`-fno-schedule-insns` the one-expression form scored 50 with only the ties wrong, which pointed at sched1.
`p = g * p` does not tie to `g`: expand_binop puts the operand equal to the target first (`p * g`). Into a fresh
local, `r = g * p`, the product ties to the global's register.

The source change, and the measured result before and after (scores, the judge used):

Judged with the app's judge (`fast_judge.py`, then `compile_and_diff`: matched, recorded 0).
```c
f32 q, p, r;
q = D_80150B31;
q /= 40.0f;
p = a[i][j] * b[i][k];
r = g * p;
return (s32) (q * (f32) (s32) ((f32) (n * 0xCC6) + r));
```
- The in-place divide alone (the rest as one expression): 115 -> 50.
- The product staged (`p = a * b; r = g * p;`, `(f32) n + r`) with a plain quotient: 255.
- Together: 0. Also 0: `q = (f32) G; q = q / 40.0f;`.
- With the in-place divide: `r = p * g` 40, `r + (f32) n` 35, the product inline in the sum 50 or 160.
- decomp-repair rule `float_scale_dividend_in_place` (RetroReversing/decomp-repair#4068) writes both at once from
  the saved best and from the same expression in a `return` (each child 0).

Failed experiments that would otherwise be repeated:

- The divisor written into the quotient (`q = 40.0f; q = x / q;`, kmc-float-scale-divisor-and-product-ties.md): 20.
  Here the target ties the quotient to the converted value; the constant needs its own short quantity.
- The products or the quotient moved after the product statements (765 to 1375), or the sum stored to an `s32` first
  (255).
- `F * (a * b)` in one expression evaluates the global first (255 to 375).

What is controlled evidence and what is one function:

One function. The scheduling cause is read from the sched1 dump (ready lists and the boost) and the allocation from
the `.lreg` table of each candidate; the expand_binop operand swap is a hypothesis consistent with the dumps.
