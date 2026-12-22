---
title: KMC GCC 2.7.2 builds 0.0f arguments through the FPU; m2c writes them as integer 0
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: observation
date: 2026-12-22
---

An N64 pool reset (50 instructions) under gcc-2.7.2-kmc with `-g` added to its flags (its matched neighbours use `-g`).

Symptom: before a `jal`, `mtc1 $zero, $f0; nop; mfc1 $a1, $f0` and `addu $a2, $a1, $zero` in the delay slot. m2c's draft
passes `0, 0` to a callee it declares `s32 f();`, which compiles to `addu $a1, $zero, $zero`.

Fix: the caller declared float parameters (`void f(void *, f32, f32);` with `0.0f, 0.0f`), even though the callee's own
matched definition takes two `s32`. m2c's draft under `-g` went from 505 to 0 with this change alone (app judge). Without
`-g` the same source scored 260 (a missing `nop` and the epilogue order).

Failed: rewriting only the draft's cursor clear loop as an indexed `for` changes nothing (505).

Permuter: decomp-repair rule `gcc_prototype_float_zero_fpu_arguments` (#4607). `float_argument_prototype` does not offer
it because it does not follow a zero from `mtc1` to `mfc1`.

One function; controlled before/after on the same source.
