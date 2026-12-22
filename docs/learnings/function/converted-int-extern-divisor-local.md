---
title: an int extern divided by a wide literal held in a local (lwc1; cvt.s.w, then mtc1 $sN; cvt.s.w)
kind: function
compiler: gcc-2.7.2-kmc
evidence: verified
date: 2026-12-22
---

A 41-instruction N64 draw setup that computes a scroll row, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2 -g`.

The target reads a word global with `lwc1` and converts it at once (`cvt.s.w`): it is an `s32`, not the `f32` m2c
typed. It also builds 0xBF443 in `$s0` before the `if` and converts it at run time (`mtc1 $s0; cvt.s.w`): the
literal is a local set before the branch (`s32 range = 0xBF443; if (..) { .. (f32) a / (f32) range .. }`).

Judged by the app, from the m2c draft under -g: 807. Retyping the extern alone 1087, the local alone 100, both 0.
The same source without -g is 160: only the epilogue differs (`jr ra; nop` in the target, so -g).

Failed: the local declared inside the `if` block, or assigned there before the call, is folded to a float constant
again (1087).

Controlled for this function only. decomp-repair rule `converted_int_extern_divisor_local` writes both as one child.
