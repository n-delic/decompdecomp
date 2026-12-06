---
title: float param in place
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-06
---

A 42-instruction screen-bounds test (four f32 parameters, two compares of a scaled sum and difference against cached
half-extents, returns 1 or 0). KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`. The function was recorded under the same
flags without `-g`; the leading `nop` and the compare-delay `nop` pairs in the target are `-g` output, and under `-g` plain
C reached score 70 where the old profile's best stood at 290.

The remaining 70 was register allocation only: the second product (`tb = b * x`) landed in the register of `x`
(`mul.s $f12, $f2, $f12`), the target put it in the register of the argument it consumed (`mul.s $f4, $f4, $f12`) and every
temp-local spelling, operand order and split-compare form scored the same 70. Writing the product back into the
parameter, `b *= x;`, with the compares reading `b`, scored 0.

Before and after: 70 (every temp-local form) to 0 (`b *= x;`), judged by the app's judge under the `-g` profile.

Failed experiments: swapping the operands of the product, one combined `||` condition versus split ifs (the split
form scored 70, the combined 770), reading the parameter through a copy local first.

Evidence: one function; the permuter gained `float_param_in_place` in decomp-repair to propose the rewrite.
