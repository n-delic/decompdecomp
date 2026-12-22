---
title: A reciprocal staged in its float local divides into the denominator's register (KMC GCC 2.7.2 -g)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-22
---

A 65-instruction N64 launch-velocity routine. With every instruction right, the rows left were registers from the
`1.0` load on: the target has `mtc1 $at, $f0; div.s $f2, $f0, $f2`, ours divided into a new register.

`t = 1.0f / (E);` written as `t = (E); t = 1.0f / t;` gives the target's registers. Measured with the app's judge:
75 -> 35 alone, 40 -> 0 after `local_into_float_parameter` (the second product, `to->y * 64.0f`, held in the
float parameter that is dead by then). The same function scores 1035 without -g.

One function; decomp-repair rule `float_reciprocal_staged_in_place`.
