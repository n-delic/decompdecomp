---
title: a float clamp pair's constant factor set before its variable operand, then multiplied in place (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-23
---

A 134-instruction N64 function computes two stick axes: one `sign * ratio * gain`, the other `0.5f * ratio`, then clamps
both. The target loads 0.5 into the second axis's register before the branch that picks `ratio`, and multiplies it by
`ratio` later (`mul.s $f6,$f6,$f8` in a delay slot). `wideAxis = 0.5f * ratio;` loads 0.5 late.

The source change: `wideAxis = 0.5f;` before the `if`/`else` that sets `ratio`, then `wideAxis *= ratio;` (saved best
530 -> 45). The draft's staged sign local (`var_ft0_2`) folded into the product's own variable (45 -> 10), and the
sign's `if` without braces (10 -> 0, judged by the app). A plain typed rewrite with a ternary for the sign is exact too.
The draft's clamp spelling (`var_fv0 = 1.0f, ...` in a comma) made no difference here.

Verified on one function. decomp-repair rules `constant_factor_before_variable_operand` and
`m2c_suffix_stage_into_product` (#4845).
